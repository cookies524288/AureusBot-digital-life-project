"""Channel operations used by the QQ Zone platform and profile likes."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

type SpaceOperation = Literal[
    "get_qzone_feeds",
    "get_qzone_msg_list",
    "get_qzone_msg_detail",
    "like_qzone",
    "unlike_qzone",
    "send_qzone_msg",
    "comment_qzone",
    "delete_qzone_msg",
]


@dataclass(frozen=True)
class QzoneOperations:
    """Keep the live connection check with the operations on that QQ transport."""

    connected: Callable[[], bool]
    space: Callable[[SpaceOperation, dict[str, Any]], Awaitable[Any]]
    profile_like: Callable[[str, int], Awaitable[None]]
    platform_errors: tuple[type[Exception], ...]
