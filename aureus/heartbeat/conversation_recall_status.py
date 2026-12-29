"""Aggregate recall outcomes for the current foreground turn (D401)."""

from collections import Counter
from dataclasses import dataclass, field, replace
from hashlib import sha256
from typing import Literal

from aureus.heartbeat.tool_result_store import MemoryToolText
from aureus.memory.image_search import ImageSearchResult


def source_id(key: str) -> str:
    """Use the same digest as the prompt label, without account or source details."""
    return sha256(key.encode()).hexdigest()[:12]


@dataclass(frozen=True)
class RecallDispatch:
    """Complete source spans submitted in a single fitted main request."""

    task: Literal["plan", "reply"]
    sources: tuple[str, ...]
    natural: tuple[str, ...]
    explicit: tuple[str, ...]


@dataclass
class RecallStatus:
    """Keep counts, reason labels and opaque per-dispatch IDs for this foreground turn."""

    phase: str = "等待对话"
    automatic: str = "本轮未触发自动召回"
    automatic_failed: bool = False
    candidates: int = 0
    eligible: int = 0
    selected: int = 0
    referenced: int = 0
    facts: int = 0
    eligible_profiles: int = 0
    profiles: int = 0
    queries: int = 0
    query_candidates: int = 0
    query_eligible: int = 0
    query_selected: int = 0
    query_visible: int = 0
    query_failed: bool = False
    query_pending: bool = False
    previewed: bool = False
    image_status: str = ""
    image_queries: int = 0
    image_exact_candidates: int = 0
    image_visual_candidates: int = 0
    image_targets: int = 0
    image_excluded: tuple[tuple[str, int], ...] = ()
    image_elapsed_ms: int = 0
    image_fit_ms: int = 0
    image_visual_status: str = ""
    image_late: bool = False
    image_reused: int = 0
    image_attempts: int = 0
    image_planner: tuple[str, ...] = ()
    image_replyer: tuple[str, ...] = ()
    image_planner_chars: int = 0
    image_replyer_chars: int = 0
    _prefetched: ImageSearchResult | None = field(default=None, repr=False)
    dispatches: list[RecallDispatch] = field(default_factory=list)

    def observe_images(self, result: ImageSearchResult, *, explicit: bool = False) -> None:
        """Replace one automatic window, but add distinct explicit searches exactly once."""
        previous = self._prefetched
        if not explicit:
            clean = replace(result, hits=())
            if previous == clean:
                return
            self._prefetched = clean
        counts = Counter(dict(self.image_excluded))
        if not explicit and previous:
            counts.subtract(dict(previous.excluded))
            self.image_queries -= previous.queries
            self.image_exact_candidates -= previous.exact_candidates
            self.image_visual_candidates -= previous.visual_candidates
            self.image_targets -= previous.targets
            self.image_elapsed_ms -= previous.elapsed_ms
            self.image_reused -= previous.reused
        counts.update(dict(result.excluded))
        self.image_excluded = tuple(sorted((+counts).items()))
        self.image_status = result.status
        self.image_queries += result.queries
        self.image_exact_candidates += result.exact_candidates
        self.image_visual_candidates += result.visual_candidates
        self.image_targets += result.targets
        self.image_elapsed_ms += result.elapsed_ms
        self.image_reused += result.reused
        self.image_visual_status = result.visual_status or self.image_visual_status
        self.image_late |= result.late

    def issued(
        self,
        task: Literal["plan", "reply"],
        sources: tuple[str, ...],
        natural: tuple[str, ...],
        explicit: tuple[str, ...],
    ) -> None:
        """Called only after transport admission. No feedback, message text or source keys."""
        # A superseded Planner snapshot must not gain evidence from a later request
        # that may no longer be visible. Replies attach to the last admitted Planner.
        if task == "plan":
            self.dispatches = list(self.dispatches)
        self.dispatches.append(
            RecallDispatch(
                task,
                tuple(map(source_id, sources)),
                tuple(map(source_id, natural)),
                tuple(map(source_id, explicit)),
            )
        )

    def record_query(
        self, candidates: int, eligible: int, selected: int, content: str, preview_chars: int
    ) -> set[str]:
        """Return clipped sources to the active tool loop without retaining identifiers here."""
        self.query_candidates += candidates
        self.query_eligible += eligible
        self.query_selected += selected
        self.query_pending |= bool(selected)
        if isinstance(content, MemoryToolText):
            return {span.key for span in content.spans if span.start >= preview_chars}
        return set()

    def describe(self) -> str:
        """Distinguish a verified candidate from content actually sent to the planner."""
        if self.phase:
            return self.phase
        included = self.selected + self.profiles
        eligible = self.eligible + self.eligible_profiles
        if self.candidates:
            automatic = f"自动召回候选 {self.candidates} 条，已送入规划器 {included} 条"
            if self.facts or self.profiles:
                automatic += f"（事实 {self.facts} 条，简略画像 {self.profiles} 条）"
            if self.automatic_failed:
                automatic += "，部分查询失败，请检查记忆索引"
        elif self.automatic_failed:
            automatic = "自动召回查询失败，请检查记忆索引"
        else:
            automatic = self.automatic
        parts = [automatic]
        if self.referenced:
            parts.append(f"另有 {self.referenced} 条与已显示内容重复，仅保留引用")
        if self.queries:
            if self.queries > 1:
                parts.append(
                    f"主动查询 {self.queries} 次，候选共 {self.query_candidates} 条，"
                    f"当前去重可见 {self.query_visible} 条"
                )
            else:
                parts.append(
                    f"主动查询 1 次，候选 {self.query_candidates} 条，可见 {self.query_visible} 条"
                )
            if self.query_failed:
                parts.append("查询失败，请检查记忆索引")
            elif not self.query_candidates:
                parts.append("主动查询没有匹配")
            if self.query_pending:
                parts.append("最新结果尚未送入规划器")
            elif self.previewed:
                parts.append("工具预览仅显示部分结果，可分页查看")
        elif self.query_visible:
            parts.append(f"先前查询结果可见 {self.query_visible} 条")
        if eligible < self.candidates or self.query_eligible < self.query_candidates:
            parts.append("部分来源已变化或不在当前范围")
        if included + self.referenced < eligible or self.query_selected < self.query_eligible:
            parts.append("空间不足，仅保留完整条目")
        return "，".join(parts)
