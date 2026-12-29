"""Per-attempt D517 exposure and once-per-turn reinforcement accounting."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Self

from aureus.memory import MemoryHit
from aureus.organs import OrganRequest

from .conversation_recall_status import RecallStatus, source_id
from .image_material import ImageLine
from .planner_continuation import visible_memory_keys
from .tool_result_store import ImageToolText


@dataclass(frozen=True)
class DispatchEvidence:
    """The recall bodies retained in a fitted attempt, committed only on dispatch."""

    natural: tuple[str, ...]
    commit: Callable[[], None] | None
    explicit: tuple[str, ...] | None = None

    @classmethod
    def reply(
        cls,
        selected: Sequence[MemoryHit],
        explicit: Sequence[MemoryHit],
        commit: Callable[[], None],
        images: Sequence[ImageLine] = (),
        status: RecallStatus | None = None,
    ) -> Self:
        """Classify only complete bodies surviving this Replyer fit."""
        automatic_keys = []
        query_keys = []
        for hit in selected:
            if hit.recall_key:
                target = query_keys if hit in explicit else automatic_keys
                target.append(hit.recall_key)
        for line in images:
            (query_keys if line.explicit else automatic_keys).append(line.key)

        def issued() -> None:
            commit()
            if status is not None:
                status.image_replyer = tuple(source_id(line.key) for line in images)
                status.image_replyer_chars = len("\n".join(images))

        return cls(tuple(automatic_keys), issued, tuple(query_keys))


@dataclass
class RecallDispatches:
    """Accumulate only real sends, even when a later preparation invalidates the call."""

    status: RecallStatus | None
    remembered: set[str] | None
    issued: bool = False
    visible: tuple[str, ...] = ()
    shown: set[str] = field(default_factory=set)

    def send(self, request: OrganRequest, evidence: DispatchEvidence) -> None:
        """Record an actual send immediately, even before a failed route returns."""
        self.issued = True
        if evidence.commit is not None:
            evidence.commit()
        natural = evidence.natural
        explicit = evidence.explicit
        self.visible = visible_memory_keys(request) if explicit is None else explicit
        order = (*self.visible, *natural) if explicit is not None else (*natural, *self.visible)
        sources = tuple(dict.fromkeys(order))
        if self.remembered is not None:
            self.shown.update(set(sources).difference(self.remembered))
        task = request.context.get("task")
        if self.status is not None and task in ("plan", "reply"):
            if task == "plan" and request.tool_history:
                latest = request.tool_history[-1]
                # One dispatch per batch, including real transport retries. Older
                # results and page reads can still be visible on unrelated calls.
                if any(
                    call.name == "query_image_memory" and isinstance(result.content, ImageToolText)
                    for call, result in zip(latest.calls, latest.results, strict=True)
                ):
                    self.status.image_attempts += 1
            self.status.issued(task, sources, natural, self.visible)
