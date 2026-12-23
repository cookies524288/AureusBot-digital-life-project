"""Graph display, detail and permission response shapes."""

from typing import Literal

from pydantic import BaseModel, ConfigDict
from typing_extensions import TypedDict

from aureus.memory.graph_access import GraphBatch


class GraphAcknowledgement(BaseModel):
    """The access probe and grant update both send an empty JSON object."""

    model_config = ConfigDict(extra="forbid")


class GraphEndpoint(TypedDict):
    """The reduced node embedded in a visible relation."""

    source: str
    name: str


class GraphEntity(GraphEndpoint):
    """An entity plus its authorized evidence keys."""

    kind: Literal["entity"]
    evidence: list[str]


class GraphRelation(TypedDict):
    """A visible predicate and both endpoint labels."""

    kind: Literal["relation"]
    source: str
    predicate: str
    subject: GraphEndpoint
    object: GraphEndpoint
    confidence: float | None
    evidence: list[str]


type GraphItem = GraphEntity | GraphRelation


class GraphPageResponse(TypedDict):
    """Graph results for a single authorization revision."""

    covered: bool
    items: list[GraphItem]
    total: int
    next_offset: int | None


class GraphGrantsResponse(TypedDict):
    """Published batches and their selected display categories."""

    enabled: bool
    items: list[GraphBatch]
