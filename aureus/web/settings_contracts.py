"""Persona settings responses, including stored defaults and historical text."""

from typing import NotRequired

from typing_extensions import TypedDict

from aureus.identity import IdentityLayer, UserAccount


class PersonaFacts(TypedDict):
    """Unlike an edit request, stored facts always include aliases and free-form gender."""

    name: str
    alias_names: list[str]
    gender: str
    birthday: str


class PersonaUser(TypedDict):
    """Configured user identity and associated accounts."""

    name: str
    accounts: list[UserAccount]


class IdentityFacts(TypedDict):
    """Identity data protected by password confirmation."""

    facts: PersonaFacts
    user: PersonaUser


class IdentityLayers(TypedDict):
    """Current content of all five persona layers."""

    facts: IdentityFacts
    immutable: str
    mutable: str
    behavior_style: str
    expression_style: str


class OwnerGrant(TypedDict):
    """Origin of a current or legacy account grant."""

    platform: str
    id: str
    source: str


class IdentityVersion(TypedDict):
    """One historical version available for rollback."""

    id: int
    source: str
    time: str
    content: str


class IdentityHistoryResponse(TypedDict):
    """Versions for each independently editable persona layer."""

    mutable: list[IdentityVersion]
    behavior_style: list[IdentityVersion]
    expression_style: list[IdentityVersion]


class IdentityLocks(TypedDict):
    """Effective lock state including all default values."""

    mutable: bool
    behavior_style: bool
    expression_style: bool


class IdentitySettingsResponse(TypedDict):
    """Persona editor data, with grants when a People directory is connected."""

    layers: IdentityLayers
    locks: IdentityLocks
    bot_pronoun: str
    owner_grants: NotRequired[list[OwnerGrant]]
    history: IdentityHistoryResponse


class IdentityChanges(TypedDict):
    """Layers changed by a write or rollback."""

    changed: list[IdentityLayer]


class RestoredLock(TypedDict):
    """Effective lock value after restoring its default."""

    value: bool
