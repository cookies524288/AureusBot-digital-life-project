"""Editable prompt templates and organ assignments."""

from typing_extensions import TypedDict


class PromptTemplateResponse(TypedDict):
    """Effective template source and its substitution variables."""

    key: str
    label: str
    source: str
    variables: list[str]
    customized: bool
    editable: bool


class PromptCatalogResponse(TypedDict):
    """Configured organs may add their own names to the built-in set."""

    organs: dict[str, list[str]]
    templates: list[PromptTemplateResponse]
