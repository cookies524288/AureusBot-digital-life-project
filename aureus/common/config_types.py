"""运行配置共用常量、值类型和旧键处理。"""

from collections.abc import Mapping
from typing import Annotated, Literal

from pydantic import Field

# 当前软件认识的配置格式版本。以后改了配置格式就加一，并写迁移说明。
CONFIG_FORMAT_VERSION = 1

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]
DEFAULT_WEB_PORT = 28976
DEFAULT_WEB_INBOUND_QUEUE_LIMIT = 500
DEFAULT_EMOJI_REGISTRATION_LIMIT = 500
DEFAULT_THOUGHT_DEADLINE_SECONDS = 180.0
DEFAULT_QQ_INBOUND_EVENT_QUEUE_LIMIT = 2000
DEFAULT_QQ_INBOUND_EVENT_BACKPRESSURE_TIMEOUT_SECONDS = 60.0
QQEmojiID = Annotated[str, Field(pattern=r"^(?:0|[1-9][0-9]{0,9})$")]


class ConfigError(Exception):
    """配置文件或密钥有问题。消息是中文，说明是哪个文件的哪个字段。"""


def drop_legacy_keys(value: object, legacy_keys: tuple[str, ...]) -> object:
    """旧配置里已删除或已固定的键照常读取、静默丢弃，不报错（D107）。"""
    if isinstance(value, Mapping):
        return {key: item for key, item in value.items() if key not in legacy_keys}
    return value
