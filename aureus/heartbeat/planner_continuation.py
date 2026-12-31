"""心跳执行动作后跨窗口延续同一次规划的历史与预算。"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import tzinfo
from typing import TYPE_CHECKING

from aureus.attention.experience import FocusChangedError
from aureus.heartbeat.heuristic_recall import PersonProfileSummary, PrefetchKey
from aureus.heartbeat.image_tool_handles import ImageHandles
from aureus.heartbeat.media_context import MediaWitness
from aureus.heartbeat.recall import format_recall_hits
from aureus.heartbeat.tool_result_store import MemoryToolText, ToolResultStore
from aureus.memory import MemoryHit, SummaryScope
from aureus.memory.image_search import ImageHit
from aureus.memory.language_matching import LanguageEntry
from aureus.organs import OrganRequest, ToolExchange
from aureus.people.social_ledger import TopicThread

if TYPE_CHECKING:
    from aureus.heartbeat.media_wait import MediaWaitBudget
    from aureus.heartbeat.meme_lookup import MemeSource

_SummaryRecallChangedError = FocusChangedError


@dataclass(frozen=True)
class RecallEvidence:
    """Keep selected sources with the conversation in which they were shown."""

    session: str
    scope: SummaryScope | None
    hits: tuple[MemoryHit, ...]
    image_hits: tuple[ImageHit, ...] = field(default=(), repr=False, kw_only=True)
    reflection_id: int | None = field(default=None, kw_only=True)
    topics: tuple[TopicThread, ...] = field(default=(), repr=False, kw_only=True)
    briefs: tuple[PrefetchKey, tuple[PersonProfileSummary, ...]] | None = field(
        default=None, repr=False
    )


def visible_memory_keys(request: OrganRequest) -> tuple[str, ...]:
    """Use the same surviving text spans for source checks and reinforcement."""
    return tuple(
        dict.fromkeys(
            span.key
            for exchange in request.tool_history
            for result in exchange.results
            if isinstance(result.content, MemoryToolText)
            for span in result.content.spans
        )
    )


@dataclass
class QueryBudget:
    """One D172 explicit evidence allowance per tool loop, including resumed screens."""

    used: int = 0
    sources: dict[str, RecallEvidence] = field(default_factory=dict, repr=False)
    image_handles: ImageHandles = field(default_factory=ImageHandles, repr=False)

    def render(
        self,
        words: tuple[str, ...],
        hits: Sequence[MemoryHit],
        timezone: tzinfo | None,
        limit: int,
        session: str,
        scope: SummaryScope | None,
        *,
        invalidated: bool,
        image_handles: ImageHandles | None = None,
    ) -> tuple[str, int]:
        """Reserve complete entries once. Paging reuses the original reservation."""
        separator = 2 if self.used else 0
        remaining = max(0, limit - self.used - separator)
        fresh = [hit for hit in hits if hit.recall_key not in self.sources]
        content, shown = format_recall_hits(
            words,
            fresh,
            timezone,
            max_chars=remaining,
            track_sources=True,
            image_handles=image_handles,
        )
        if invalidated or (hits and not shown):
            if invalidated:
                note = "来源已变化或不在当前范围。"
            else:
                note = "空间不足，未放入完整条目。" if fresh else "与先前查询重复，请参阅先前结果。"
            content = MemoryToolText(note if len(note) <= remaining else "", ())
        if content:
            self.used += separator + len(content)
        for hit in shown:
            if key := hit.recall_key:
                self.sources[key] = RecallEvidence(session, scope, (hit,))
        return content, len(shown) + len(hits) - len(fresh)

    def visible(
        self,
        request: OrganRequest,
        previous: tuple[RecallEvidence, ...] = (),
        *,
        inherited: tuple[RecallEvidence, ...] = (),
    ) -> tuple[RecallEvidence, ...]:
        """Batch newly exposed body spans by the original session and authorization scope."""
        checked = (*inherited, *previous)
        groups: dict[tuple[str, SummaryScope | None], list[MemoryHit]] = {}
        images = []
        for key in visible_memory_keys(request):
            source = self.sources.get(key)
            if source is None:
                continue
            if source.image_hits:
                if source not in checked and source not in images:
                    images.append(source)
                continue
            origin = (source.session, source.scope)
            hit = source.hits[0]
            if not any(
                (item.session, item.scope) == origin and hit in item.hits for item in checked
            ):
                groups.setdefault(origin, []).append(hit)
        return (
            *previous,
            *images,
            *(
                RecallEvidence(session, scope, tuple(hits))
                for (session, scope), hits in groups.items()
            ),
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
    queries: QueryBudget = field(
        default_factory=QueryBudget, repr=False, compare=False, kw_only=True
    )
    remembered: set[str] = field(default_factory=set, compare=False)
    recall: tuple[RecallEvidence, ...] = field(default=(), repr=False)
    jargon: tuple[LanguageEntry, ...] = field(default=(), repr=False)
    working_revision: int | None = None
    history_ids: frozenset[int] = field(default=frozenset(), repr=False)
    tool_seconds: float = 0.0
    local_ids: frozenset[int] = field(default=frozenset(), repr=False)
    media: frozenset[MediaWitness] = field(default=frozenset(), repr=False, kw_only=True)
    media_wait: "MediaWaitBudget | None" = field(
        default=None, repr=False, compare=False, kw_only=True
    )
    reply_delivered: bool = field(default=False, kw_only=True)
    # 送达后的首次复查仅属于原会话。跨窗口延续的访问资格由 reply_delivered 单独保留。
    reviewing_reply: bool = field(default=False, kw_only=True)
    meme_sources: tuple["MemeSource", ...] = field(default=(), repr=False, kw_only=True)

    def can_resume(self, max_rounds: int, max_calls: int, budget_seconds: float = 0) -> bool:
        """判断已执行动作后是否还有下一次决策的额度。"""
        return (
            self.terminal_wait is None
            and self.rounds < max_rounds
            and self.calls < max_calls
            and (budget_seconds <= 0 or self.tool_seconds < budget_seconds)
        )

    def at_screen(self, screen: str) -> tuple[ToolExchange, ...]:
        """将实际进入的新画面附到上一步动作的工具回执。"""
        if not self.history:
            return ()
        last = self.history[-1]
        result = last.results[-1]
        content = result.content
        if self.reviewing_reply:
            content = (
                "回复已送达。检查新消息、是否需要撤回和其他待办，不要重复回复。"
                f"无事时单独调用 stop。\n{content}"
            )
        return (
            *self.history[:-1],
            replace(
                last,
                results=(
                    *last.results[:-1],
                    replace(result, content=f"{content}\n{screen}" if screen else content),
                ),
            ),
        )
