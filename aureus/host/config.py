"""host 启动配置：只读数据根目录里的 ``[web]``，不碰密钥、身份或数据库。"""

import secrets
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

DEFAULT_WEB_PORT = 28976
DEFAULT_STARTUP_TIMEOUT_SECONDS = 30.0
LOOPBACK_HOST = "127.0.0.1"
ALL_INTERFACES_HOST = "0.0.0.0"


class HostConfigError(Exception):
    """host 配置无法读取或内容不合法；消息是中文。"""


@dataclass(frozen=True)
class HostConfig:
    """启动 host 和 worker 所需的配置。"""

    public_host: str
    public_port: int
    worker_command: tuple[str, ...]
    token: str
    startup_timeout: float
    allow_remote: bool = False
    web_enabled: bool = True

    @property
    def public_url(self) -> str:
        """浏览器实际使用的本机地址；监听 0.0.0.0 时仍从回环访问。"""
        return f"http://{LOOPBACK_HOST}:{self.public_port}"


def default_worker_command() -> tuple[str, ...]:
    """返回当前解释器启动 worker 模块的命令。"""
    return (sys.executable, "-X", "utf8", "-u", "-m", "aureus.cli.worker")


def load_host_config(
    home: Path,
    *,
    token: str | None = None,
    worker_command: Sequence[str] | None = None,
    startup_timeout: float = DEFAULT_STARTUP_TIMEOUT_SECONDS,
) -> HostConfig:
    """读取 ``<home>/config/aureus.toml`` 的 ``[web]`` 小节。

    其余小节完全不解析。这样 host 即使不认识新的模型、密钥或身份配置，也不会因为
    这些内容出错，更不会读取其中的私人信息。配置文件不存在时使用默认值。

    Args:
        home: 数据根目录。
        token: 本次 host 访问 worker 的一次性令牌；不给就生成。
        worker_command: 启动 worker 的命令前缀；不给就用当前解释器运行模块。
        startup_timeout: host 等待 worker 健康的最长秒数。

    Returns:
        校验过的 host 配置。

    Raises:
        HostConfigError: 配置文件不是合法 UTF-8/TOML，或 ``[web]`` 字段不合法。
    """
    web = _read_web_section(home / "config" / "aureus.toml")
    enabled = web.get("enabled", True)
    allow_remote = web.get("allow_remote", False)
    port = web.get("port", DEFAULT_WEB_PORT)
    if not isinstance(enabled, bool):
        raise HostConfigError("[web] enabled 必须是 true 或 false。")
    if not isinstance(allow_remote, bool):
        raise HostConfigError("[web] allow_remote 必须是 true 或 false。")
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise HostConfigError("[web] port 必须是 1024 到 65535 之间的整数。")
    if startup_timeout <= 0:
        raise HostConfigError("worker 启动等待时间必须大于 0。")
    command = tuple(worker_command) if worker_command is not None else default_worker_command()
    if not command:
        raise HostConfigError("worker 启动命令不能为空。")
    return HostConfig(
        public_host=ALL_INTERFACES_HOST if allow_remote else LOOPBACK_HOST,
        public_port=port,
        worker_command=command,
        token=token or secrets.token_urlsafe(32),
        startup_timeout=startup_timeout,
        allow_remote=allow_remote,
        web_enabled=enabled,
    )


def _read_web_section(path: Path) -> dict[str, object]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except UnicodeDecodeError as error:
        raise HostConfigError(f"{path} 不是 UTF-8 文本。") from error
    except tomllib.TOMLDecodeError as error:
        raise HostConfigError(f"{path} 不是合法的 TOML：{error}") from error
    except OSError as error:
        raise HostConfigError(f"无法读取 {path}：{error}") from error
    web = data.get("web", {})
    if not isinstance(web, dict):
        raise HostConfigError("[web] 必须是一个配置小节。")
    return web
