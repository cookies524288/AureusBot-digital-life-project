"""Meme import receipts."""

from typing_extensions import TypedDict


class MemeImportResponse(TypedDict):
    """Number of imported JSON or CSV entries."""

    imported: int
