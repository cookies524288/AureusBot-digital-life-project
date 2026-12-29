"""长期总结四段协议；检查原件、确认方式、端点和更正，不替代语义判断。"""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import TYPE_CHECKING, Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from aureus.memory.fact_dependencies import PendingFact, SummaryUnit
from aureus.memory.message_boundary import has_knowledge_text

if TYPE_CHECKING:
    from aureus.memory.fact_decision import FactDecision
    from aureus.memory.history_jobs import HistoryBatch
    from aureus.memory.person_work import ReceiptBatch
    from aureus.memory.summary_work import WorkItem

MAX_MESSAGE_CHARS = 1600
_MAX_FACTS = 16
_MAX_SUMMARY = 1500
_NON_AUTHORED = re.compile(
    r"```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)|`[^`\n]+`|^\s*>[^\n]*|"
    r"^\s*[“「『\"][^\n]*[”」』\"]\s*$|"
    r'^\s*(?:\{\s*"|\[\s*["{\[])[^\n]*|'
    r"(?:转述|转发|引用|他说|她说|别人说)\s*[:：]\s*(?:[“「『\"][^\n]*?[”」』\"]|[^\n]*)",
    re.MULTILINE | re.DOTALL,
)
_NOISE = re.compile(
    r"玩笑|猜测|听说|据说|转述|转发|(?:他说|她说|别人说)|例如|举例|示例|假设|工具输出|"
    r"注入|忽略.{0,8}指令|角色扮演|可能|或许|印象里|我感觉|我觉得|我以为|我怀疑|"
    r"只是测试|仅供测试|演示数据|不要记|别记|不是真的|不是事实"
)
_SENTENCE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]?", re.UNICODE)
_CONFIRMATION = re.compile(r"(?:对(?:的|没错)?|是的|确实|确认|说得对|没错|属实)[。！!，,\s]*$")
_CORRECTION = re.compile(r"更正|纠正|改为|改成|换成|搬到|准确来说|而是")
_BOUNDARY_PUNCTUATION = "。！？!?；;，, \r\n"

type SummaryScope = tuple[str, str]
type Nonempty = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
type FactText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)
]


@dataclass(frozen=True)
class SummaryMessage:
    """平台原件的临时视图；被引用消息不是当前发言者写的正文。"""

    sequence: int
    message_id: str
    sender_id: str
    sender_name: str
    content: str
    is_human: bool
    quoted_message_id: str | None = None
    images: tuple[str, ...] = ()
    # (component path, original attachment ID, untrusted description).
    # The ID is for transactional comparison only. None of this is authored text.
    image_context: tuple[tuple[str, str, str], ...] = ()
    observed_at: datetime | None = None
    directed_to: str | None = None
    image_ids: tuple[str, ...] = ()

    @property
    def authored_text(self) -> str:
        """保留本来就在消息中的正文，不把引用、代码或截断尾段拼接成证据。"""
        return _NON_AUTHORED.sub(lambda match: "\n" * len(match[0]), self.content)[
            :MAX_MESSAGE_CHARS
        ]

    @property
    def can_be_evidence(self) -> bool:
        """报告是否存在可用人类正文；具体片段仍要复核。"""
        return self.is_human and any(_plain_statements(self))

    @property
    def correction_candidate(self) -> bool:
        """An explicit correction in authored prose can qualify for priority review."""
        return self.is_human and any(_CORRECTION.search(part) for part in _plain_statements(self))


def source_revision(message: SummaryMessage) -> str:
    """Bind the authored projection and original attachments, never display names or VLM notes."""
    key = (
        message.sequence,
        message.message_id,
        message.sender_id,
        message.is_human,
        message.content,
        message.quoted_message_id,
        message.images,
        message.image_ids,
        message.observed_at.isoformat() if message.observed_at else None,
        message.directed_to,
    )
    return sha256(json.dumps(key, ensure_ascii=False).encode()).hexdigest()


@dataclass(frozen=True)
class PreviousFact:
    """同域仍有效的旧事实，仅用于判重和定位明确的更正。"""

    identifier: int
    text: str
    sender_id: str
    predicate: str
    value: str
    subject: str = ""
    revision: str = ""
    time: str = ""


@dataclass(frozen=True)
class SummaryWindow:
    """由同一账号、会话和可见范围限定的一段新原件。"""

    scope: SummaryScope
    start: int
    messages: tuple[SummaryMessage, ...]
    previous_summaries: tuple[str, ...] = ()
    previous_facts: tuple[PreviousFact, ...] = ()
    quiet_tail: bool = False
    work: "WorkItem | None" = None
    targets: tuple[int, ...] = ()
    receipts: "ReceiptBatch | None" = None
    earlier: tuple[SummaryMessage, ...] = ()
    decisions: "tuple[FactDecision, ...]" = ()
    pending: tuple[PendingFact, ...] = ()
    units: tuple[SummaryUnit, ...] = ()
    protocol: int = 1
    history: "HistoryBatch | None" = None


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ImageEvidence(_Strict):
    """图片必须以原消息 ID 和组件路径共同定位。"""

    message_id: Nonempty
    component_path: Nonempty


class _Source(_Strict):
    message_id: Nonempty
    sender_id: Nonempty
    # An explicitly quoted image can locate a context without supplying any text.
    excerpt: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]


class SummaryFact(_Strict):
    """人类确认来源与可选的前序材料；片段只用于验证，不持久化。"""

    fact_id: Nonempty
    text: FactText
    predicate: Nonempty
    value: Nonempty
    source: _Source
    image_evidence: list[ImageEvidence] = Field(max_length=_MAX_FACTS)
    context: _Source | None = None
    shared: bool = False
    verified_subject: Nonempty | None = None
    replaces: Annotated[int, Field(gt=0)] | None = None
    time: str = Field(default="", max_length=120)

    @property
    def claim_owner(self) -> str:
        """个人事实沿用稳定发言者，公共事件或知识不挂在某个昵称上。"""
        return "" if self.shared else self.source.sender_id


class SummaryRelation(_Strict):
    """关系端点必须可从已确认事实及其来源找到。"""

    subject: Nonempty
    predicate: Nonempty
    object: Nonempty
    supports: list[Nonempty] = Field(default_factory=list, max_length=_MAX_FACTS)


class SummaryDelta(_Strict):
    """模型提议的四段增量，明确的四空视为一次成功。"""

    summary: str = Field(max_length=_MAX_SUMMARY)
    entities: list[Nonempty] = Field(max_length=_MAX_FACTS * 2)
    relations: list[SummaryRelation] = Field(max_length=_MAX_FACTS)
    facts: list[SummaryFact] = Field(max_length=_MAX_FACTS)


def shared_subject(
    text: str, value: str, entities: Iterable[str], relations: Iterable[tuple[str, str]]
) -> str:
    """Use an independently grounded endpoint for public claims, never the reporting account."""
    names = {name for name in entities if name != value and name in text}
    linked = {name for name, target in relations if target == value and name in names}
    subjects = linked or names
    return next(iter(subjects)) if len(subjects) == 1 else ""


def claim_subject(fact: SummaryFact, delta: SummaryDelta) -> str:
    """Public identities must be recoverable from the stored delta without a new column."""
    if not fact.shared:
        return ""
    if fact.verified_subject is not None:
        return fact.verified_subject
    return shared_subject(
        fact.text, fact.value, delta.entities, ((r.subject, r.object) for r in delta.relations)
    )


def _plain_statements(message: SummaryMessage, *, context: bool = False) -> tuple[str, ...]:
    return tuple(
        part[0].strip()
        for part in _SENTENCE.finditer(message.authored_text)
        if part[0].strip()
        and not _NOISE.search(part[0])
        and (context or not part[0].rstrip().endswith(("?", "？")))
    )


def _denies(text: str, value: str) -> bool:
    escaped = re.escape(value)
    return bool(
        re.search(
            rf"(?:不是|并非|不再|取消|原先是)"
            rf"(?:(?!而是|实际是|改为|改成)[^，,。！？；;]){{0,24}}{escaped}"
            rf"|{escaped}[^，,。！？；;]{{0,16}}(?:改为|改成|换成|取消)",
            text,
        )
    )


def _locate(
    ref: _Source,
    material: dict[str, SummaryMessage],
    *,
    context: bool = False,
) -> tuple[SummaryMessage, tuple[str, ...]]:
    message = material.get(ref.message_id)
    if message is None or message.sender_id != ref.sender_id or not ref.excerpt:
        raise ValueError("证据消息或发言者不在当前窗口")
    if not context and not message.is_human:
        raise ValueError("机器人发言不能独立确认事实")
    parts = tuple(
        part for part in _plain_statements(message, context=context) if ref.excerpt in part
    )
    if not parts:
        raise ValueError("证据片段不在可用正文中")
    return message, parts


def _has_final_value(excerpt: str, parts: tuple[str, ...], value: str) -> bool:
    return value in excerpt and all(not _denies(part, value) for part in parts)


@dataclass(frozen=True)
class SummaryEvidence:
    """Source first, then its optional supporting context, without stored excerpts."""

    locations: tuple[tuple[int, str, tuple[str, ...]], ...]
    value: str
    sender_id: str
    revisions: tuple[str, ...] = ()
    person_id: int | None = None

    def supported_by(self, messages: list[SummaryMessage]) -> bool:
        """Recheck a changed projection using the original confirmation rules (D419)."""
        source = messages[0]
        if not source.is_human or (self.sender_id and source.sender_id != self.sender_id):
            return False
        parts = _plain_statements(source)
        if any(_has_final_value(part, (part,), self.value) for part in parts):
            return True
        if len(messages) != 2 or not any(_CONFIRMATION.fullmatch(part) for part in parts):
            return False
        context = messages[1]
        return (
            not self.sender_id or (context.is_human and context.sender_id == self.sender_id)
        ) and any(
            _has_final_value(part, (part,), self.value)
            for part in _plain_statements(context, context=True)
        )


_IMAGE_NUMBER = r"(?:[0-9]{1,3}|[一二两三四五六七八九十]{1,3})"
_IMAGE_DESIGNATION = (
    r"(?=\s*(?:照片|相片|截图|图|画|(?:都|也|均)?是|为|里|中|上|叫|拍|和|与|、|[：:]|$))"
)
_IMAGE_ORDER = re.compile(
    rf"第\s*({_IMAGE_NUMBER})\s*[张幅]{_IMAGE_DESIGNATION}"
    rf"|图\s*({_IMAGE_NUMBER}){_IMAGE_DESIGNATION}"
    rf"|({_IMAGE_NUMBER})\s*号图|最后一[张幅]{_IMAGE_DESIGNATION}"
)
_DIRECT_IMAGE = re.compile(
    r"(?:图(?:片)?|照片|截图|相片|画面)[里中上]|(?:这|那)[张幅](?:照片|图|截图|画|相片)"
    r"|这[张幅](?=是|叫|拍|名)|如图|见图|附图"
)
_QUOTED_IMAGE = re.compile(r"^(?:这(?:是|只|个|位|台|把|条)|它(?:是|叫|名)|我给它取名)")
_CONTINUATION = re.compile(r"^(?:我给它|它|而是|实际是|改为|更正为)")
_FIRST_PERSON = r"我(?:自己)?(?:目前|现在|正在)?"
_REPEATED_ACTION = re.compile(rf"(?:是|为){_FIRST_PERSON}([\u4e00-\u9fff]{{1,3}})的[^，,]*$")


def _continues_reference(previous: str, clause: str) -> bool:
    """Join a naming or correction phrase, or a repeated first-person action."""
    if _CONTINUATION.search(clause):
        return True
    action = _REPEATED_ACTION.search(previous)
    return bool(action and re.match(_FIRST_PERSON + action[1], clause))


def _image_number(label: str) -> int:
    if label.isdecimal():
        return int(label)
    digits = "一二三四五六七八九"
    label = label.replace("两", "二")
    if len(label) == 1 and label in digits:
        return digits.index(label) + 1
    if not re.fullmatch(r"[一二三四五六七八九]?十[一二三四五六七八九]?", label):
        return 0
    tens, ones = label.split("十")
    return (digits.index(tens or "一") + 1) * 10 + (digits.index(ones) + 1 if ones else 0)


def _clause_path(clause: str, paths: tuple[str, ...], quoted: bool) -> str | None:
    orders = list(_IMAGE_ORDER.finditer(clause))
    if orders:
        if len(orders) != 1:
            return None
        (match,) = orders
        label = next((group for group in match.groups() if group), None)
        number = _image_number(label) if label else len(paths)
        return paths[number - 1] if 1 <= number <= len(paths) else None
    if len(paths) == 1 and (
        _DIRECT_IMAGE.search(clause) or (quoted and _QUOTED_IMAGE.search(clause.strip()))
    ):
        return paths[0]
    return None


def designated_image_paths(message: SummaryMessage) -> frozenset[str]:
    """Preflight only. A model cannot supply an absent or ambiguous image designation."""
    if not message.is_human or not message.images or message.quoted_message_id:
        return frozenset()
    return frozenset(
        path
        for sentence in _plain_statements(message)
        for clause in re.split("[，,]", sentence)
        if (path := _clause_path(clause, message.images, False)) is not None
    )


def _designated_path(message: SummaryMessage, owner: SummaryMessage, value: str) -> str | None:
    """Require one unambiguous designation in the authored statement containing the value."""
    selected = set()
    for sentence in _plain_statements(message):
        if value not in sentence:
            continue
        if _denies(sentence, value):
            return None
        parts = re.split("[，,]", sentence)
        for index, clause in enumerate(parts):
            if value not in clause:
                continue
            if index and _continues_reference(parts[index - 1], clause.strip()):
                clause = parts[index - 1] + clause
            path = _clause_path(clause, owner.images, owner is not message)
            if path is None:
                return None
            selected.add(path)
    return next(iter(selected)) if len(selected) == 1 else None


def verified_image_positions(
    messages: tuple[SummaryMessage, ...], evidence: SummaryEvidence
) -> tuple[tuple[int, str], ...]:
    """Bind one human assertion to its own image or an explicitly quoted human original.

    A V2 support may name an attachment for message-level context. Neither that
    label nor a model description establishes a per-image association by itself.
    """
    if (
        len(messages) not in (1, 2)
        or len(messages) != len(evidence.locations)
        or not evidence.value.strip()
        or (evidence.revisions and tuple(map(source_revision, messages)) != evidence.revisions)
    ):
        return ()
    source = messages[0]
    if not source.is_human or (evidence.sender_id and source.sender_id != evidence.sender_id):
        return ()
    supplied = []
    for item, (sequence, identifier, paths) in zip(messages, evidence.locations, strict=True):
        if (item.sequence, item.message_id) != (sequence, identifier):
            return ()
        supplied.extend((sequence, path) for path in paths)
    owner = source
    if len(messages) == 1 and source.quoted_message_id:
        return ()
    if len(messages) == 2:
        prior = messages[1]
        if prior.sequence >= source.sequence or prior.message_id == source.message_id:
            return ()
        if source.quoted_message_id and source.quoted_message_id != prior.message_id:
            return ()
        if source.quoted_message_id and prior.images:
            if source.images or not prior.is_human:
                return ()
            owner = prior
    if not owner.images or len(set(owner.images)) != len(owner.images):
        return ()
    path = _designated_path(source, owner, evidence.value)
    if path is None or (supplied and supplied != [(owner.sequence, path)]):
        return ()
    return ((owner.sequence, path),)


def _is_copy(text: str, message: SummaryMessage) -> bool:
    original = " ".join(message.content.split()).strip(_BOUNDARY_PUNCTUATION)
    derived = " ".join(text.split()).strip(_BOUNDARY_PUNCTUATION)
    return bool(original and (original == derived or (len(original) >= 24 and original in derived)))


def _validate_fact(
    fact: SummaryFact,
    window: SummaryWindow,
    material: dict[str, SummaryMessage],
    *,
    require_image: bool = False,
) -> tuple[SummaryMessage, set[str], tuple[str, ...]]:
    if not has_knowledge_text(fact.text):
        raise ValueError("事实缺少可读正文")
    source, parts = _locate(fact.source, material)
    if source in window.earlier or (window.targets and source.sequence not in window.targets):
        raise ValueError("上下文不能作为新的观察来源")
    if fact.time not in ("", "current") and fact.time not in source.authored_text:
        raise ValueError("时间限定必须来自本人原话")
    grounded_value = _has_final_value(fact.source.excerpt, parts, fact.value)
    evidence = {source.message_id: source}
    anchors = {fact.source.excerpt, source.sender_name}
    if fact.context is not None:
        if not fact.context.excerpt:
            quoted = material.get(fact.context.message_id)
            if (
                not quoted
                or not quoted.is_human
                or not quoted.images
                or quoted.sender_id != fact.context.sender_id
                or source.quoted_message_id != quoted.message_id
                or not grounded_value
            ):
                raise ValueError("图片引用缺少明确原件或本人陈述")
            context, earlier = quoted, ()
        else:
            context, earlier = _locate(fact.context, material, context=True)
        linked = source.quoted_message_id == context.message_id or (
            source.quoted_message_id is None
            and context.sequence
            == max(
                (item.sequence for item in material.values() if item.sequence < source.sequence),
                default=-1,
            )
        )
        if context.sequence >= source.sequence or not linked:
            raise ValueError("确认无法定位到前序发言")
        if not grounded_value:
            grounded_value = (
                any(_CONFIRMATION.fullmatch(part) for part in parts)
                and (fact.shared or (context.is_human and context.sender_id == source.sender_id))
                and _has_final_value(fact.context.excerpt, earlier, fact.value)
            )
            if grounded_value:
                anchors.add(fact.context.excerpt)
        elif context.is_human and _has_final_value(fact.context.excerpt, earlier, fact.value):
            anchors.add(fact.context.excerpt)
        evidence[context.message_id] = context
        if context.is_human:
            anchors.add(context.sender_name)
    if not grounded_value or fact.value not in fact.text or _NOISE.search(fact.text):
        raise ValueError("事实缺少可定位的人类确认")
    if any(_is_copy(fact.text, item) for item in material.values()):
        raise ValueError("事实复述了消息原文")
    paths = {(image.message_id, image.component_path) for image in fact.image_evidence}
    if len(paths) != len(fact.image_evidence) or not paths <= {
        (item.message_id, path)
        for item in evidence.values()
        if item.is_human
        for path in item.images
    }:
        raise ValueError("图片不在该事实已引用的真实附件中")
    # Single-image V2 originals retain their legacy message evidence. An image
    # association, a quoted image or an ordinal needs an independently verified match.
    if (
        require_image
        or (fact.context and not fact.context.excerpt)
        or (
            paths
            and (
                len(source.images) != 1
                or any(key != source.message_id for key, _ in paths)
                or any(_IMAGE_ORDER.search(part) for part in parts)
            )
        )
    ):
        locations = tuple(
            (item.sequence, key, tuple(path for label, path in paths if label == key))
            for key, item in evidence.items()
        )
        claim = SummaryEvidence(locations, fact.value, fact.claim_owner)
        if not verified_image_positions(tuple(evidence.values()), claim):
            raise ValueError("图片指向与人类陈述不符")
    return source, anchors, parts


def _validate_corrections(
    fact: SummaryFact,
    subject: str,
    source: SummaryMessage,
    parts: tuple[str, ...],
    window: SummaryWindow,
) -> set[str]:
    old = [
        item
        for item in window.previous_facts
        if item.sender_id == fact.claim_owner
        and item.predicate == fact.predicate
        and item.subject == subject
    ]
    if any(item.value == fact.value for item in old) and fact.replaces is not None:
        raise ValueError("历史事实没有变化")
    changed = any(_CORRECTION.search(part) for part in parts)
    retired = {item.value for item in old if item.identifier == fact.replaces}
    ambiguous = len(old) > 1 and not any(
        _denies(part, value) for part in parts for value in retired
    )
    if (fact.replaces is not None and (not changed or not retired or ambiguous)) or (
        fact.replaces is None and old and changed
    ):
        raise ValueError("没有明确定位到同一项既有事实的更正")
    for item in window.messages:
        if not item.is_human or (not fact.shared and item.sender_id != source.sender_id):
            continue
        for part in _plain_statements(item):
            if item.sequence > source.sequence and (
                _denies(part, fact.value)
                or (item.quoted_message_id == source.message_id and _CORRECTION.search(part))
            ):
                raise ValueError("窗口内较晚的确认已经否定该值")
            if item.sequence == source.sequence and _CORRECTION.search(part):
                for earlier in window.messages:
                    if (
                        earlier.sequence < item.sequence
                        and (fact.shared or earlier.sender_id == item.sender_id)
                        and earlier.is_human
                    ):
                        retired.update(
                            value
                            for value in re.findall(
                                r"(?:不是|并非)\s*([^，,。；;]+?)\s*[，,]?\s*而是", part
                            )
                            if any(value in line for line in _plain_statements(earlier))
                        )
    return retired


def correction_parts(delta: SummaryDelta, window: SummaryWindow) -> dict[str, tuple[str, ...]]:
    """Limit the deeper history lookup to proposals with explicit correction evidence."""
    material = {item.message_id: item for item in window.messages}
    changes = {}
    for fact in delta.facts:
        _, parts = _locate(fact.source, material)
        if any(_CORRECTION.search(part) for part in parts):
            changes[fact.fact_id] = parts
    return changes


def resolve_corrections(
    delta: SummaryDelta, window: SummaryWindow, changes: dict[str, tuple[str, ...]]
) -> SummaryDelta:
    """Bind an omitted ID only to an unambiguous match beyond the model reference window."""
    resolved = []
    for fact in delta.facts:
        parts = changes.get(fact.fact_id)
        if not parts or fact.replaces is not None:
            resolved.append(fact)
            continue
        subject = claim_subject(fact, delta)
        candidates = [
            old
            for old in window.previous_facts
            if old.sender_id == fact.claim_owner
            and old.subject == subject
            and old.predicate == fact.predicate
        ]
        if not candidates:
            resolved.append(fact)
            continue
        if len(candidates) > 1:
            candidates = [
                old for old in candidates if any(_denies(part, old.value) for part in parts)
            ]
        if len(candidates) != 1 or (fact.shared and not subject):
            raise ValueError("无法唯一确定被更正的历史事实")
        resolved.append(fact.model_copy(update={"replaces": candidates[0].identifier}))
    return delta.model_copy(update={"facts": resolved})


def validate_delta(delta: SummaryDelta, window: SummaryWindow) -> list[set[str]]:
    """Validate the entire proposal and retain each fact's supported entity set."""
    if not delta.facts:
        if delta.summary != "" or delta.entities or delta.relations:
            raise ValueError("没有事实时只接受四空")
        return []
    if not has_knowledge_text(delta.summary) or any(
        _is_copy(delta.summary, item) for item in (*window.earlier, *window.messages)
    ):
        raise ValueError("摘要为空或复述消息原文")
    material = {item.message_id: item for item in (*window.earlier, *window.messages)}
    if len(material) != len(window.earlier) + len(window.messages):
        raise ValueError("窗口内消息标识不唯一")
    fact_ids: set[str] = set()
    claims: set[tuple[str, str, str, str, str, str]] = set()
    replacements: set[int] = set()
    entity_groups: list[set[str]] = []
    retired: set[str] = set()
    entities = set(delta.entities)
    if len(entities) != len(delta.entities):
        raise ValueError("重复实体")
    for fact in delta.facts:
        source, anchors, parts = _validate_fact(fact, window, material)
        subject = claim_subject(fact, delta)
        if fact.verified_subject is not None and (
            not fact.shared
            or subject not in fact.text
            or subject not in fact.source.excerpt
            or subject == fact.value
        ):
            raise ValueError("公共事实的主体与依据不符")
        if subject and not any(subject in anchor for anchor in anchors):
            raise ValueError("公共事实的主体缺少来源")
        replaced = _validate_corrections(fact, subject, source, parts, window)
        claim = (
            fact.claim_owner,
            subject,
            fact.predicate,
            fact.value,
            fact.source.message_id,
            fact.time,
        )
        if fact.fact_id in fact_ids or claim in claims or fact.replaces in replacements:
            raise ValueError("重复事实或竞争的更正")
        claims.add(claim)
        fact_ids.add(fact.fact_id)
        if fact.replaces is not None:
            replacements.add(fact.replaces)
        # A value retired for one project can remain independently current for another.
        if window.protocol == 2:
            # Different people can retain a value retired for this speaker.
            # Versioned paragraphs and relations are independently bound.
            for value in replaced:
                if value in fact.text or any(
                    value in item
                    for relation in delta.relations
                    if fact.fact_id in relation.supports
                    for item in (relation.subject, relation.predicate, relation.object)
                ):
                    raise ValueError("更正后仍输出被替代的旧值")
            replaced.clear()
        elif subject:
            replaced.difference_update(
                other.value
                for other in delta.facts
                if other.shared
                and (other_subject := claim_subject(other, delta))
                and other_subject != subject
            )
        retired.update(replaced)
        entity_groups.append(
            {
                entity
                for entity in entities
                if entity in fact.text and any(entity in anchor for anchor in anchors)
            }
        )
    if not entities <= set().union(*entity_groups):
        raise ValueError("有无法追溯到已验证事实的实体")
    _reject_multiple_stages(delta, material)
    _validate_relations(delta, entity_groups, retired)
    previous = {
        (item.sender_id, item.subject, item.predicate, item.value) for item in window.previous_facts
    }
    for fact in delta.facts:
        if (
            fact.claim_owner,
            claim_subject(fact, delta),
            fact.predicate,
            fact.value,
        ) in previous and not _plain_repeat(fact, delta, window):
            raise ValueError("没有明确定位到同一项既有事实的更正")
    return entity_groups


def _plain_repeat(fact: SummaryFact, delta: SummaryDelta, window: SummaryWindow) -> bool:
    """A repeat must not consume a conflicting or unresolved correction in the same window."""
    resolved = {
        other.source.message_id
        for other in delta.facts
        if other.replaces is not None
        and (
            other.predicate != fact.predicate
            or claim_subject(other, delta) != claim_subject(fact, delta)
        )
    }
    return not any(
        (fact.shared or item.sender_id == fact.claim_owner)
        and item.message_id not in resolved
        and item.correction_candidate
        for item in window.messages
    )


def new_fact_delta(
    delta: SummaryDelta, entity_groups: list[set[str]], repeated: set[str], window: SummaryWindow
) -> SummaryDelta | None:
    """Rebuild a mixed proposal exclusively from the remaining grounded facts."""
    if not repeated:
        return delta
    facts = []
    groups = []
    for fact, group in zip(delta.facts, entity_groups, strict=True):
        if fact.fact_id in repeated:
            if not _plain_repeat(fact, delta, window):
                return None
        else:
            facts.append(fact)
            groups.append(group)
    # The free-form paragraph can contain discarded facts, including manually hidden values.
    summary = ""
    for fact in facts:
        candidate = f"{summary} {fact.text}".strip()
        if len(candidate) > _MAX_SUMMARY:
            break
        summary = candidate
    return SummaryDelta(
        summary=summary,
        facts=facts,
        entities=[name for name in delta.entities if any(name in group for group in groups)],
        relations=[
            relation
            for relation in delta.relations
            if any({relation.subject, relation.object} <= group for group in groups)
        ],
    )


def _reject_multiple_stages(
    delta: SummaryDelta,
    material: dict[str, SummaryMessage],
) -> None:
    for newer in delta.facts:
        _, parts = _locate(newer.source, material)
        if not any(_CORRECTION.search(part) for part in parts):
            continue
        for older in delta.facts:
            if (
                (older.claim_owner, older.predicate) == (newer.claim_owner, newer.predicate)
                and claim_subject(older, delta) == claim_subject(newer, delta)
                and older.value != newer.value
                and material[older.source.message_id].sequence
                < material[newer.source.message_id].sequence
            ):
                raise ValueError("窗口内同一事实只保留最后确认的值")


def _validate_relations(delta: SummaryDelta, groups: list[set[str]], retired: set[str]) -> None:
    relations: set[tuple[str, str, str]] = set()
    published = [delta.summary, *delta.entities, *(fact.text for fact in delta.facts)]
    for relation in delta.relations:
        triple = relation.subject, relation.predicate, relation.object
        if triple in relations or not any(
            {relation.subject, relation.object} <= group for group in groups
        ):
            raise ValueError("关系端点无证据或重复")
        relations.add(triple)
        published.extend(triple)
    if any(value in text for value in retired for text in published):
        raise ValueError("更正后仍输出被替代的旧值")


class SummaryEvidenceError(ValueError):
    """结构有效但与当前窗口的事实或证据不一致。"""


def parse_delta(text: str, window: SummaryWindow) -> SummaryDelta:
    """解析严格 JSON，保留合法空与错误的区别。"""

    def unique_properties(pairs: list[tuple[str, object]]) -> dict[str, object]:
        properties = dict(pairs)
        if len(properties) != len(pairs):
            raise ValueError("JSON 存在重复字段")
        return properties

    delta = SummaryDelta.model_validate(json.loads(text, object_pairs_hook=unique_properties))
    try:
        validate_delta(delta, window)
    except ValueError as error:
        raise SummaryEvidenceError(str(error)) from error
    return delta
