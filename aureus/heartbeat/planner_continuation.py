"""心跳执行动作后跨窗口延续同一次规划的历史与预算。"""

from dataclasses import dataclass, field, replace

from aureus.heartbeat.heuristic_recall import PersonProfileSummary, PrefetchKey
from aureus.heartbeat.tool_result_store import ToolResultStore
from aureus.memory import MemoryHit, SummaryScope
from aureus.memory.language_matching import LanguageEntry
from aureus.organs import ToolExchange


class _SummaryRecallChangedError(Exception):
    """Abort planning when an already used source is no longer current."""


@dataclass(frozen=True)
class RecallEvidence:
    """Keep selected sources with the conversation in which they were shown."""

    session: str
    scope: SummaryScope | None
    hits: tuple[MemoryHit, ...]
    reflection_id: int | None = field(default=None, kw_only=True)
    briefs: tuple[PrefetchKey, tuple[PersonProfileSummary, ...]] | None = field(
        default=None, repr=False
    )


@dataclass(frozen=True)
class PlannerContinuation:
    """仅在前台动作被采用后，交给目的窗口继续决策。"""

    history: tuple[ToolExchange, ...] = ()
    rounds: int = 0
    calls: int = 0
    retries: int = 0
    used_ids: frozenset[str] = frozenset()
    result_store: ToolResultStore | None = None
    call_counts: tuple[tuple[tuple[str, str], int], ...] = ()
    terminal_wait: int | None = None
    remembered: set[str] = field(default_factory=set, compare=False)
    recall: tuple[RecallEvidence, ...] = field(default=(), repr=False)
    jargon: tuple[LanguageEntry, ...] = field(default=(), repr=False)
    working_revision: int | None = None
    history_ids: frozenset[int] = field(default=frozenset(), repr=False)
    tool_seconds: float = 0.0
    local_ids: frozenset[int] = field(default=frozenset(), repr=False)

    def can_resume(self, max_rounds: int, max_calls: int) -> bool:
        """判断已执行动作后是否还有下一次决策的额度。"""
        return self.terminal_wait is None and self.rounds < max_rounds and self.calls < max_calls

    def at_screen(self, screen: str) -> tuple[ToolExchange, ...]:
        """将实际进入的新画面附到上一步动作的工具回执。"""
        if not self.history:
            return ()
        last = self.history[-1]
        result = last.results[-1]
        return (
            *self.history[:-1],
            replace(
                last,
                results=(
                    *last.results[:-1],
                    replace(result, content=f"{result.content}\n{screen}"),
                ),
            ),
        )
