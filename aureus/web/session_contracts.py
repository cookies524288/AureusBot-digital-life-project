"""Local control, account-linking and QQ status projections."""

from typing import Literal

from typing_extensions import TypedDict


class QQLinkPreview(TypedDict):
    """The browser must confirm the same challenge it reviewed."""

    account_id: str
    challenge_id: str
    command: str
    expires_in: int
    effect: Literal["legacy", "transfer", "manual", "new"]


class QQLinkConfirmation(TypedDict):
    """The confirmed QQ account."""

    account_id: str


class QQStatus(TypedDict):
    """Only the configured account and sanitized transport status are public."""

    enabled: bool
    account_id: str
    allowed_group_id: str | None
    connected: bool
    last_error: str | None


class QQUnavailable(TypedDict):
    """No QQ channel was attached to this application."""

    available: Literal[False]
    enabled: Literal[False]
    connected: Literal[False]
    last_error: None


class QzoneLimit(TypedDict):
    """Current allowance and pacing for a single action."""

    enabled: bool
    daily_limit: int
    remaining: int
    interval_seconds: int
    wait_seconds: int
    reason: str


class QzoneLimits(TypedDict):
    """Like and unlike share a single quota."""

    browse: QzoneLimit
    like: QzoneLimit
    comment: QzoneLimit
    post: QzoneLimit
    delete: QzoneLimit


class QzoneFeed(TypedDict):
    """The platform snapshot includes the integer flag stored in SQLite."""

    feed_id: str
    author_name: str
    content: str
    published_at: str | None
    first_seen_at: str
    liked_by_me: int


class QzoneAction(TypedDict):
    """A recorded attempt and its platform outcome."""

    action_kind: str
    outcome: str
    detail: str
    recorded_at: str


class QzoneSettings(TypedDict):
    """QQ Space status shared by live and unavailable snapshots."""

    enabled: bool
    connected: bool
    post_enabled: bool
    comment_enabled: bool
    browse_cooldown_seconds: int


class QzoneStatus(QzoneSettings):
    """Effective settings and committed activity on the attached platform."""

    checked_at: str
    limits: QzoneLimits
    feeds: list[QzoneFeed]
    actions: list[QzoneAction]


class QzoneUnavailable(QzoneSettings):
    """A platform without a snapshot only reports configuration and empty activity."""

    available: Literal[False]
    feeds: tuple[()]
    actions: tuple[()]


class RestartResponse(TypedDict):
    """Instance to wait for the next process to replace."""

    instance: str


class PowerResponse(TypedDict):
    """Effective maintenance state after the command."""

    maintenance_paused: bool
