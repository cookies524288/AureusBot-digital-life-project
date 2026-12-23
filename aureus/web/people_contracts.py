"""People overview, permission-filtered detail and operator receipts."""

from typing import Literal, NotRequired

from typing_extensions import TypedDict

from aureus.people.social_ledger import SocialEdge, TopicThread


class LinkedPerson(TypedDict):
    """The contact and its own platform/account pairs."""

    person_id: int
    name: str
    accounts: list[tuple[str, str]]


class PersonCard(LinkedPerson):
    """Fields common to overview cards and individual details."""

    is_user: bool
    first_seen: str
    special: bool
    is_robot: bool
    robot_verified: bool
    robot_source: str | None
    affinity: float | None
    affinity_text: str
    profile_summary: str


class PeopleOverviewCard(PersonCard):
    """Totals include accounts on linked contacts."""

    account_count: int
    platform_count: int


class PeopleOverviewResponse(TypedDict):
    """An unavailable directory omits the attention control flag."""

    enabled: bool
    can_change_special: NotRequired[bool]
    special: list[PeopleOverviewCard]
    robots: list[PeopleOverviewCard]
    others: list[PeopleOverviewCard]


class PersonLink(TypedDict):
    """An account association relative to the selected person."""

    platform: str
    account_id: str
    owner_person_id: int
    owner_name: str
    direction: Literal["outgoing", "incoming"]


class PlatformProfile(TypedDict):
    """A nonempty profile section and its platform."""

    platform: str
    summary: str


class ProfileRevision(TypedDict):
    """Visible text and review identity of a profile version."""

    id: int
    summary: str
    recorded_at: str


class ActiveProfileRevision(ProfileRevision):
    """Only the active version offers rollback."""

    can_rollback: bool


class ProfileRefreshResponse(TypedDict):
    """Each field depends on current source visibility and review state."""

    current: NotRequired[ActiveProfileRevision]
    pending: NotRequired[bool]
    draft: NotRequired[ProfileRevision]


class InteractionResponse(TypedDict):
    """The ledger always returns all counters, including defaults."""

    unanswered_outbound_streak: int
    recent_reply_rate: float | None
    days_since_bidirectional: float | None
    temperature: float | None
    neglect: float
    positive_judge_streak: int
    reconciliation: bool


class SocialLedgerResponse(TypedDict):
    """Open topics and observations for linked contacts."""

    open_threads: list[TopicThread]
    interaction: InteractionResponse
    edges: list[SocialEdge]


class PersonDetailResponse(PersonCard):
    """The refresh and ledger fields depend on the services available."""

    profile_sections: list[str]
    profile_platforms: list[PlatformProfile]
    linked_persons: list[LinkedPerson]
    links: list[PersonLink]
    profile_refresh: NotRequired[ProfileRefreshResponse | None]
    clues: list[str]
    social_ledger: NotRequired[SocialLedgerResponse]


class PersonChange(TypedDict):
    """Result of a profile review or topic closure."""

    changed: bool


class PersonLinkResponse(PersonChange):
    """An idempotent link edit omits the reason."""

    reason: NotRequired[str]


class PersonMarkResponse(PersonChange):
    """Confirmed attention or robot mark with its display reason."""

    reason: str


class PersonThreadResponse(TypedDict):
    """Identifier of the new topic thread."""

    id: int
