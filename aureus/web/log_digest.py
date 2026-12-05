"""观察页日志摘要：只读有限的完整尾行，原文不离开分类边界（D168）。"""

import hashlib
import heapq
import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from aureus.common.logging_setup import LOG_FILE_NAME, redact_text

logger = logging.getLogger(__name__)
MAX_BYTES = 512 * 1024
MAX_LINES = 2000
SOURCE_HELP = {
    "model": ("模型回复可能延迟或缺失", "检查器官绑定、服务商状态、密钥和预算。"),
    "channel": ("消息或附件可能无法送达", "检查通道连接、投递状态和附件可用性。"),
    "background": ("后台工作可能延迟", "检查相关任务的运行状态和资源占用。"),
    "startup": ("服务可能不可用", "检查端口占用、启动器状态和重复进程。"),
}
_MODULES = {
    "channel": ("channels.qq", "channels.onebot_transport", "heartbeat.inbox_media"),
    "model": (
        "organs.llm_adapter",
        "organs.http_transport",
        "organs.llm_organ",
        "organs.embedding_organ",
        "organs.reranker_organ",
        "organs.model_probe",
        "safety.gateway",
        "safety.ledger",
    ),
    "startup": ("core.runtime", "web.runner", "cli.launcher", "cli.main"),
    "background": ("heartbeat.main_loop", "heartbeat.language_runner", "heartbeat.emoji_selection"),
}
_FUNCTIONS = frozenset(
    {
        "run",
        "start",
        "serve",
        "connect",
        "send",
        "call",
        "_reader",
        "_build_indexes",
        "_build_emoji_batch",
        "_collect_indexing_error",
        "prebuild_image_cache",
        "record_with_retry",
    }
)
_CATEGORIES = (
    (("database is locked", "数据库锁"), "数据库被锁", "检查是否有长事务或重复进程。"),
    (("timeout", "timed out", "超时"), "请求超时", "检查网络和超时设置。"),
    (("unauthorized", "认证失败"), "认证失败", "检查密钥、账号授权和配置。"),
    (("connection", "连接", "重连"), "连接异常", "检查网络、服务端口和通道状态。"),
    (("附件",), "附件处理异常", "检查附件读取权限和文件状态。"),
    (("索引", "表情", "学习维护", "语言学习"), "后台维护异常", "检查索引或学习任务状态。"),
    (("address already in use", "端口", "附着"), "服务端口异常", "检查端口占用和重复进程。"),
)
_VARIABLE = re.compile(
    r'https?://\S+|[a-z]:[\\/][^\s]+|["“][^"”\n]{8,}["”]|\b[\da-f]{8}[-\da-f]{8,}\b|\d+',
    re.I,
)


@dataclass(frozen=True)
class Problem:
    """只含安全显示字段和不可逆的分组键。"""

    key: str
    time: datetime
    level: str
    source: str
    category: str
    title: str
    module: str = ""
    function: str = ""
    suggestion: str = ""


def group_key(*parts: str) -> str:
    """序列化分组依据，不向页面暴露内部标识、路径或任意文本。"""
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def diagnose(message: str) -> tuple[str, str]:
    """只返回固定类别与建议。"""
    lowered = message.lower()
    for markers, category, suggestion in _CATEGORIES:
        if any(marker in lowered for marker in markers):
            return category, suggestion
    return "其他问题", ""


def _parse(line: bytes) -> tuple[bool, Problem | None]:
    parts = line.decode("utf-8", errors="replace").split(" | ", 3)
    if len(parts) != 4:
        return False, None
    stamp, severity, location, message = parts
    try:
        moment = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S.%f %z")
        module, function, number = location.rsplit(":", 2)
    except ValueError:
        return False, None
    if not number.isdecimal():
        return False, None
    level = {"WARNING": "warn", "ERROR": "error", "CRITICAL": "error"}.get(severity.strip())
    if level is None:
        return True, None
    message = redact_text(message)
    category, suggestion = diagnose(message)
    source = next(
        (name for name, modules in _MODULES.items() if module.removeprefix("aureus.") in modules),
        None,
    )
    safe_module = module if source and module.startswith("aureus.") else ""
    if source is None:
        source = (
            "channel"
            if module.startswith("aureus.channels.")
            else "model"
            if module.startswith(("aureus.organs.", "aureus.safety."))
            else "startup"
            if module.startswith(("aureus.cli.", "aureus.core.", "aureus.web."))
            else "background"
        )
    key = group_key("log", source, module, category, _VARIABLE.sub("#", message))
    return True, Problem(
        key,
        moment,
        level,
        source,
        category,
        category,
        safe_module,
        function if safe_module and function in _FUNCTIONS else "",
        suggestion,
    )


def read_recent_problems(log_dir: Path) -> tuple[list[Problem], bool, bool]:
    """读当前文件和最新两个轮转的尾部，共享字节和行预算，不跟随符号链接。"""
    problems: list[Problem] = []
    readable = truncated = False
    remaining_bytes, remaining_lines = MAX_BYTES, MAX_LINES
    try:
        with os.scandir(log_dir) as entries:
            rotations = heapq.nlargest(
                2,
                (
                    (entry.stat(follow_symlinks=False).st_mtime_ns, entry.name)
                    for entry in entries
                    if (
                        entry.name.startswith("aureus.log.")
                        or (entry.name.startswith("aureus.") and entry.name.endswith(".log"))
                    )
                    and entry.name != LOG_FILE_NAME
                    and entry.is_file(follow_symlinks=False)
                ),
            )
        for name in (LOG_FILE_NAME, *(name for _, name in rotations)):
            path = log_dir / name
            if path.is_symlink() or not path.is_file():
                continue
            with path.open("rb") as stream:
                size = stream.seek(0, os.SEEK_END)
                offset = max(0, size - remaining_bytes)
                stream.seek(offset)
                data = stream.read(size - offset)
            remaining_bytes -= len(data)
            lines = data.split(b"\n")[:-1]
            if offset:
                lines = lines[1:]
                truncated = True
            if len(lines) > remaining_lines:
                truncated = True
            selected = lines[-remaining_lines:] if remaining_lines else []
            for line in selected:
                valid, problem = _parse(line.rstrip(b"\r"))
                readable |= valid
                if problem:
                    problems.append(problem)
            remaining_lines -= len(selected)
    except FileNotFoundError:
        pass
    except OSError:
        logger.warning("观察页未能读取诊断日志。")
    return problems, readable, truncated
