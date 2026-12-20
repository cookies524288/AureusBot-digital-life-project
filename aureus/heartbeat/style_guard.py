"""零 Token 出站语气守卫。"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from aureus.common.config import StyleGuardConfig
from aureus.organs import OrganRequest, OrganResponse

_PROTECTED_SEGMENT = re.compile(
    r"```|`[^`]+`|https?://|"
    r"(?m:^[ \t]*(?:[$>] |(?:uv|git|pip|npm|python|curl|cd|sudo|docker)\s+))"
)
_POLICY_FAILURE = "上游模型返回英文风控报错，已拦截。"
_CODE = re.compile(r"(```[\s\S]*?```|`[^`]*`|https?://[^\s<>]+)")
_BULLET = re.compile(r"(?m)^\s*(?:[-*+] |\d+[.)] )")
_HEADING = re.compile(r"(?m)^\s{0,3}#{1,6}\s+")
_SERVICE = re.compile(
    r"(?:希望以上信息对您有帮助|如有任何问题，欢迎随时联系我|请问还有什么可以帮您)", re.I
)


@dataclass(frozen=True)
class StyleGuardResult:
    """可发送的正文及命中规则。"""

    text: str
    hits: tuple[str, ...] = ()
    blocked: bool = False


def _protected_replace(text: str, pattern: re.Pattern[str], replacement: str, count: int) -> str:
    chunks = _CODE.split(text)
    for index in range(0, len(chunks), 2):
        if not count:
            break
        chunks[index], matches = pattern.subn(replacement, chunks[index], count=count)
        count -= matches
    return "".join(chunks)


def protected_from_cleanup(text: str) -> bool:
    """代码、命令或网址出现时保留该段。"""
    return _PROTECTED_SEGMENT.search(text) is not None


def clean_markdown(text: str, *, casual: bool = True) -> str:
    """仅清理日常闲聊中的展示符号，代码和网址保持原样。"""
    if not casual or _PROTECTED_SEGMENT.search(text):
        return text
    text = _BULLET.sub("", _HEADING.sub("", text))
    return re.sub(r"\*\*([^*\n]+)\*\*", r"\1", text).strip()


def policy_error(text: str, patterns: tuple[str, ...]) -> bool:
    """识别上游英文拒答句，不匹配中文自由回答。"""
    return any(re.search(pattern, text) for pattern in patterns)


def blocked_response(
    config: StyleGuardConfig, request: OrganRequest, response: OrganResponse
) -> str | None:
    """用真实请求类型和结果判定是否应计为风控故障。"""
    if (
        request.context.get("task") in ("reply", "initiative_reply")
        and config.intercept_model_errors
        and policy_error(response.suggestion, config.policy_error_patterns)
    ):
        return _POLICY_FAILURE
    return None


def apply_style_guard(
    text: str,
    config: StyleGuardConfig,
    *,
    casual: bool = True,
    on_hit: Callable[[str], None] | None = None,
) -> StyleGuardResult:
    """按规则替换并执行纯净化，整句被清空时返回阻断结果。"""
    if not config.enabled:
        return StyleGuardResult(
            text,
            blocked=config.intercept_model_errors
            and policy_error(text, config.policy_error_patterns),
        )
    hits: list[str] = []
    output = text
    for rule in config.rules:
        if not rule.enabled:
            continue
        compiled = re.compile(rule.pattern)
        before = output
        output = _protected_replace(output, compiled, rule.replacement, config.max_replace_per_rule)
        if output != before:
            hits.append(rule.name)
            if on_hit is not None:
                on_hit(rule.name)
    if config.strip_markdown_in_casual_chat:
        output = clean_markdown(output, casual=casual)
    if config.clean_ai_tropes and casual and not _PROTECTED_SEGMENT.search(output):
        output = _SERVICE.sub("", output).strip()
    blocked = config.intercept_model_errors and policy_error(output, config.policy_error_patterns)
    return StyleGuardResult(output, tuple(hits), blocked or not output.strip())
