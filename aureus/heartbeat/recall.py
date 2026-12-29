"""索引内容与召回格式（D80）。

结果块由 MaiBot 的 _build_replyer_memory_reference 移植并适配：
https://github.com/Mai-with-u/MaiBot/blob/edf42446f123149c57fc79765dd5a8b004b8524c/src/maisaka/builtin_tool/query_memory.py
原许可证 GPL-3.0；改用类型化命中、当地时间和称呼，增加无命中说明及整条裁剪。
去掉 MaiBot 的工具调用、语义后端、查询模式和状态依赖。
"""

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import tzinfo

from aureus.agenda import Finding, FindingStore
from aureus.common import MemoryConfig
from aureus.common.prompt_text import PromptTemplate, join_prompt
from aureus.heartbeat import events
from aureus.heartbeat.conversation_recall_status import source_id
from aureus.heartbeat.image_tool_handles import ImageHandles
from aureus.heartbeat.tool_result_store import MemorySpan, MemoryToolText
from aureus.memory import MemoryEntry, MemoryHit, MemoryIndex
from aureus.memory.index_store import IndexSources, interest_event_text
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineRecord

logger = logging.getLogger(__name__)
# D80 第 4 条：MaiBot 结果块上限；超过时只丢整条。
MAX_RECALL_CHARS = 900
_MEMORY_GUIDANCE = (
    "只供参考，不要原样念出来。自然使用已知细节，别重复追问。"
    "有疑问或变化时可澄清。不要透露其他会话的私密内容。"
)
REPLYER_MEMORY_REFERENCE_MARKER = PromptTemplate(
    "replyer_memory_reference",
    "按需记忆召回标题",
    "【长期记忆检索结果·内部参考】" + _MEMORY_GUIDANCE,
)
HEURISTIC_MEMORY_REFERENCE_MARKER = PromptTemplate(
    "heuristic_memory_reference",
    "启发式记忆召回标题",
    "【启发式记忆·内部参考】" + _MEMORY_GUIDANCE,
)
_RECALL_CUES = re.compile(r"还记得|记得|我说过|你说过|之前|上次|以前|最近")
_QUERY_WORD = re.compile(r"[^\W_]{2,20}")
_KNOW_PERSON = re.compile(r"(?:你还?|还)?认识\s*(.+)")


def impression_keywords(query: str) -> tuple[str, ...]:
    """Select bounded literal terms from a model's search impression without requiring a cue."""
    return tuple(dict.fromkeys(_QUERY_WORD.findall(query)))[:3]


def heuristic_keywords(messages: Sequence[TimelineRecord]) -> tuple[str, ...]:
    """按本轮明确的回忆提示提取若干检索词，沿用 D80 的词数与长度限制。"""
    newest = messages[-1].content
    if not _RECALL_CUES.search(newest):
        # Match a direct question, never a statement about meeting someone.
        question = newest.strip().rstrip("？?。！!")
        if question.endswith(("吗", "么")) or newest.rstrip().endswith(("？", "?")):
            asked = _KNOW_PERSON.fullmatch(question.removesuffix("吗").removesuffix("么"))
            if asked and _QUERY_WORD.fullmatch(asked[1]):
                return (asked[1],)
        return ()
    query = _RECALL_CUES.sub(" ", newest).rstrip("？?。！! ").removesuffix("吗").removesuffix("呢")
    return impression_keywords(query)


def _finding_entry(record: TimelineRecord, finding: Finding | None) -> MemoryEntry | None:
    """Keep legacy extracts but reject mismatched owner keys on new episodes."""
    if finding is None:
        return None
    data = record.metadata
    if data.get("lived_episode") == 1 and (
        finding.interest_id != data.get("interest_id")
        or finding.open_loop_id != data.get("open_loop_id")
    ):
        return None
    return MemoryEntry("我", "（网页资料）" + finding.text)


def memory_entry(
    record: TimelineRecord, *, people: PeopleDirectory | None, findings: FindingStore | None
) -> MemoryEntry | None:
    """决定 D80 要收的经历；人物和收获的读取错误由调用方处理。"""
    kind = record.event_type
    if kind == events.EVENT_MESSAGE:
        label = "某人"
        person_id = record.metadata.get("person_id")
        if record.actor_type is ActorType.ME:
            label = "我"
        elif record.actor_type is ActorType.USER:
            label = "用户"
        elif record.actor_type is ActorType.PERSON and people is not None:
            person = people.get(person_id) if type(person_id) is int else None
            if person is not None and person.name:
                label = person.name
        person_key = f"aureus:{person_id}" if type(person_id) is int else None
        return MemoryEntry(label, record.content, person_key)
    if kind == events.EVENT_EXPLORATION_RESULT:
        if record.metadata.get("outcome") != "found" or findings is None:
            return None
        finding_id = record.metadata.get("finding_id")
        finding = findings.get(finding_id) if type(finding_id) is int else None
        return _finding_entry(record, finding)
    if kind == events.EVENT_DIARY_WRITTEN:
        return MemoryEntry("日记", record.content)
    if kind == events.EVENT_INTEREST_CHANGED:
        return MemoryEntry("我", interest_event_text(record.content, record.metadata))
    if kind == events.EVENT_AGENDA_ADDED:
        return MemoryEntry("我", record.content)
    return None


def format_recall(
    keywords: Sequence[str],
    hits: Sequence[MemoryHit],
    timezone: tzinfo | None = None,
    *,
    heuristic: bool = False,
) -> str:
    """格式化受预算限制的召回参考。"""
    return format_recall_hits(keywords, hits, timezone, heuristic=heuristic)[0]


def format_recall_hits(
    keywords: Sequence[str],
    hits: Sequence[MemoryHit],
    timezone: tzinfo | None = None,
    *,
    heuristic: bool = False,
    max_chars: int = MAX_RECALL_CHARS,
    track_sources: bool = False,
    track_body: bool = False,
    image_handles: ImageHandles | None = None,
) -> tuple[str, Sequence[MemoryHit]]:
    """移植 MaiBot 的查询、命中数和编号行格式；从末尾删整条至字符预算内。"""
    query = f"查询：{'、'.join(keywords)}"
    hit_lines: list[str] = []
    spans: list[MemorySpan] = []
    offset = 0
    for index, hit in enumerate(hits, start=1):
        normalized_content = " ".join(hit.text.split())
        stamp = (
            hit.recorded_at.astimezone(timezone).strftime("%Y-%m-%d %H:%M")
            if hit.recorded_at is not None
            else "时间未记录"
        )
        if hit.time_precision:
            stamp += f"（{hit.time_precision}）"
        provenance = ""
        if hit.source is not None:
            digest = source_id(hit.source.encode())
            linked = sum(item.source is not None and item.status is None for item in hit.evidence)
            provenance = f" [来源 {hit.source.table}/{digest}，可追溯证据 {linked} 条]"
        actor = " ".join(hit.actor_label.split())[:48] or "说话人未记录"
        if hit.is_fact and hit.source is not None:
            actor = f"{actor} · {'共享记述' if hit.is_shared_fact else '来源记述'}"
        if hit.candidate_speaker:
            handles = "、".join(map(str, hit.candidate_speaker[1]))
            actor = f"候选记录 {handles} 的发言者 · {actor}"
        prefix = f"{index}. {stamp} {actor}："
        line = prefix + normalized_content + provenance
        if image_handles and track_sources and hit.recall_key:
            line += image_handles.suffix(hit)
        if (track_sources or track_body) and normalized_content and (key := hit.recall_key):
            start = offset + len(prefix)
            spans.append(MemorySpan(key, start, start + len(normalized_content)))
        hit_lines.append(line)
        offset += len(line) + 1
    while True:
        body = "\n".join(
            [query, f"命中：{len(hit_lines)} 条", *(hit_lines or ["没有找到相关的记忆。"])]
        )
        block = recall_reference(body, heuristic=heuristic)
        if len(block) <= max_chars:
            if spans and hit_lines:
                lines_length = sum(len(line) + 1 for line in hit_lines) - 1
                # Tool results are plain strings. Prompt headers remain editable templates.
                tracked = body if track_body else block
                header = len(tracked) - lines_length
                tracked = MemoryToolText(
                    tracked,
                    tuple(
                        MemorySpan(span.key, header + span.start, header + span.end)
                        for span in spans
                        if span.end <= lines_length
                    ),
                )
                block = recall_reference(tracked, heuristic=heuristic) if track_body else tracked
            return block, hits[: len(hit_lines)]
        if not hit_lines:
            return "", ()
        hit_lines.pop()


def merge_recall_results(
    recalls: Sequence[tuple[Sequence[str], Sequence[MemoryHit]]],
) -> tuple[tuple[str, ...], tuple[MemoryHit, ...]]:
    """按查询顺序稳定去重，保留首次命中的完整来源。"""
    keywords: list[str] = []
    seen_keywords: set[str] = set()
    hits: list[MemoryHit] = []
    seen_hits: set[str] = set()
    for query_words, query_hits in recalls:
        for word in query_words:
            if word not in seen_keywords:
                seen_keywords.add(word)
                keywords.append(word)
        for hit in query_hits:
            if (identity := hit.recall_key) is not None:
                if identity in seen_hits:
                    continue
                seen_hits.add(identity)
            hits.append(hit)

    return tuple(keywords), tuple(hits)


@dataclass(frozen=True)
class ReplyMaterial:
    """Carry source identities separately from localized and editable headers."""

    text: str
    words: tuple[str, ...]
    hits: Sequence[MemoryHit]
    explicit: Sequence[MemoryHit]
    automatic: str = ""


def reply_recall(
    query: tuple[tuple[str, ...], Sequence[MemoryHit]] | None,
    automatic: tuple[tuple[str, ...], Sequence[MemoryHit]] | None,
    timezone: tzinfo | None,
    *,
    explicit_chars: int,
    natural_chars: int,
) -> ReplyMaterial:
    """Fit each allowance, keeping explicit selections first and natural memories distinct."""
    text = ""
    words: tuple[str, ...] = ()
    shown: Sequence[MemoryHit] = ()
    if query is not None:
        words, explicit = query
        text, shown = format_recall_hits(
            words, explicit, timezone, max_chars=explicit_chars, track_body=True
        )
        if explicit and not shown:
            text = "空间不足，未放入完整条目。"
    if automatic is None:
        return ReplyMaterial(text, words, shown, shown)

    keywords, memories = automatic
    used = {hit.recall_key for hit in shown if hit.recall_key}
    remaining = [hit for hit in memories if hit.recall_key not in used]
    if not remaining:
        return ReplyMaterial(text, words, shown, shown)
    natural, selected = format_recall_hits(
        keywords, remaining, timezone, heuristic=True, max_chars=natural_chars, track_body=True
    )
    if not selected:
        return ReplyMaterial(text, words, shown, shown)
    text = join_prompt([text, natural]) if shown else natural
    return ReplyMaterial(
        text, tuple(dict.fromkeys((*words, *keywords))), (*shown, *selected), shown, natural
    )


def recall_reference(body: str, *, heuristic: bool = False) -> str:
    """在同一召回标题下放入查询结果或预览占位。"""
    marker = HEURISTIC_MEMORY_REFERENCE_MARKER if heuristic else REPLYER_MEMORY_REFERENCE_MARKER
    return join_prompt([marker.fill(), body], "\n")


class MemoryTracker:
    """每拍推进索引；首次失败后停止索引，已收内容仍可查（D78、D80）。"""

    def __init__(
        self,
        index: MemoryIndex | None,
        config: MemoryConfig,
        people: PeopleDirectory | None,
        findings: FindingStore | None,
    ) -> None:
        self.index, self.config = index, config
        self.people, self.findings = people, findings
        self.failed = False

    async def index_more(self) -> None:
        """仅开关开启且尚未失败时索引，异常只记一次。"""
        if self.index is None or not self.config.enabled or self.failed:
            return

        def findings(records: Sequence[TimelineRecord]) -> dict[int, MemoryEntry]:
            if self.findings is None:
                return {}
            items = self.findings.get_many(row.metadata["finding_id"] for row in records)
            return {
                row.id: entry
                for row in records
                if (entry := _finding_entry(row, items.get(row.metadata["finding_id"])))
            }

        try:
            await self.index.async_index_more(
                self.config.index_batch,
                IndexSources(
                    lambda record: memory_entry(record, people=None, findings=None), findings
                ),
            )
        except Exception:
            self.failed = True
            logger.exception("记忆索引失败，本次运行停止索引")
