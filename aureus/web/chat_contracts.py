"""HTTP chat recovery and the shared typing projection."""

from typing import NotRequired

from typing_extensions import TypedDict

from aureus.timeline import ActorType


class ChatHistoryMessage(TypedDict):
    """Message identity matches the corresponding live event when available."""

    id: int
    time: str
    who: ActorType
    channel: str
    content: str
    delivery_key: NotRequired[str]
    message_key: NotRequired[str]


class TypingResponse(TypedDict):
    """Whether the requested chat has a reply in progress."""

    typing: bool
