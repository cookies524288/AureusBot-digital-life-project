"""Use authored text and confirmed participants for D517 natural queries."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from aureus.common import Clock, MemoryConfig
from aureus.heartbeat.conversation_identity import _person_id_of, _self_recall
from aureus.heartbeat.heuristic_recall import HeuristicRecallPrefetch
from aureus.heartbeat.inbox_projection import record_source_kind
from aureus.heartbeat.inbox_queries import authored_text
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import Perception
from aureus.heartbeat.recall_impressions import OrganCall, OriginalCheck, PrefetchKey
from aureus.memory import sparse
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineRecord

_RECENT = 20

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_deps import ConversationCapabilities
    from aureus.heartbeat.conversation_round import _Heard


@dataclass(frozen=True)
class RecallTopics:
    """Own the same arrival window and gate for prefetch and immediate lookup."""

    config: MemoryConfig
    clock: Clock
    prefetch: HeuristicRecallPrefetch
    capabilities: "ConversationCapabilities"
    can_recall: Callable[[], bool]
    allows: Callable[[PrefetchKey], bool]
    current: Callable[[PrefetchKey, Sequence[TimelineRecord]], bool]

    @property
    def enabled(self) -> bool:
        """Ordinary association can be disabled independently of explicit cues."""
        return (
            self.can_recall()
            and self.config.heuristic_recall_enabled
            and self.config.heuristic_topic_enabled
        )

    def observe_message(self, heard: "_Heard") -> None:
        """Called only on initial admission, never on requeue or viewport refresh."""
        key = heard.recall_key()
        if (
            self.can_recall()
            and self.config.heuristic_recall_enabled
            and (self.config.heuristic_impression_enabled or self.config.heuristic_topic_enabled)
            and self.allows(key)
        ):
            self.prefetch.observe_messages(
                key,
                (authored_record(heard.record, heard.perception),),
                self.clock.now(),
                limit=self.config.heuristic_impression_window,
            )

    def extractor(
        self, key: PrefetchKey | None
    ) -> Callable[[Sequence[TimelineRecord]], tuple[str, ...]]:
        """Freeze recent originals before entering a tokenizer worker."""
        if key is None or not (recent := self.prefetch.recent(key)):
            return topic_keywords
        return partial(topic_keywords, recent=recent, current=partial(self.current, key))

    async def impression(
        self,
        key: PrefetchKey,
        records: Sequence[TimelineRecord],
        words: tuple[str, ...],
        call: OrganCall,
        *,
        background: bool,
    ) -> str | None:
        """Only a background lookup may await newly generated query text."""
        if not self.can_recall() or not self.config.heuristic_recall_enabled:
            return None
        return await self.prefetch.impression(
            key,
            records,
            self.config,
            lambda: (
                self.capabilities.has_fast_model
                and self.capabilities.impression_allowed()
                and self.allows(key)
            ),
            call,
            words=words,
            current=partial(self.current, key),
            observe=False,
            wait=background,
        )


def authored_record(record: TimelineRecord, source: Perception) -> TimelineRecord:
    """Remove displayed forwards, attachment placeholders and untrusted quoted text."""
    mentions = tuple(
        part.target_name
        for part in source.components
        if part.kind == "at"
        and part.target_account_id
        and part.target_name
        and not part.all_members
    )
    text = authored_text(source)
    if text == record.content and mentions == record.metadata.get("recall_mentions", ()):
        return record
    return record.model_copy(
        update={"content": text, "metadata": dict(record.metadata, recall_mentions=mentions)}
    )


def topic_keywords(
    records: Sequence[TimelineRecord],
    *,
    recent: Sequence[TimelineRecord] = (),
    current: OriginalCheck | None = None,
) -> tuple[str, ...]:
    """Prefer newest terms, then their quoted thread and relevant participants.

    Tokenization is always run in a worker thread. Names can supply search
    terms but are never used to bind a first-person claim.
    """
    newest = records[-1]
    if (
        newest.actor_type not in (ActorType.USER, ActorType.PERSON)
        or newest.event_type != "message"
        or newest.metadata.get("qq_social_notice")
        or not newest.content.strip()
    ):
        return ()
    origins = {(row.id, record_source_kind(row)) for row in records}
    previous = tuple(row for row in recent if (row.id, record_source_kind(row)) not in origins)
    earlier = (*previous, *records[:-1])[-_RECENT:]
    names = tuple(
        name
        for row in records[-_RECENT:]
        for name in (row.metadata.get("sender_name"), row.metadata.get("person_name"))
        if name
    )
    terms = sparse.topic_terms(newest.content, names=names)
    if not terms or _self_recall(newest.content):
        return terms
    selected = dict.fromkeys(terms)
    for name in newest.metadata.get("recall_mentions", ()):
        if 2 <= len(name) <= 20 and name.isalnum():
            selected[name] = None
    quote = newest.metadata.get("quoted_message_id")
    for row in reversed(earlier):
        if (
            len(selected) >= 3
            or row.actor_type not in (ActorType.USER, ActorType.PERSON)
            or row.metadata.get("qq_social_notice")
            or _self_recall(row.content)
        ):
            continue
        quoted = quote and row.metadata.get("message_id") == quote
        if (quoted or any(word in row.content for word in terms)) and (
            not current or current((row,))
        ):
            selected.update(dict.fromkeys(sparse.topic_terms(row.content, names=names)))
            break
    return tuple(selected)[:3]


def current_originals(
    key: PrefetchKey,
    people: PeopleDirectory | None,
    store: InboxStore | None,
    records: Sequence[TimelineRecord],
) -> bool:
    """Recheck mutable originals and account assignment before and after a call."""
    route, scope = key
    if people is not None:
        accounts = tuple(
            dict.fromkeys(row.actor_id for row in records if _person_id_of(row) is not None)
        )
        bindings = people.account_bindings(route.platform, accounts)
        if any(account not in bindings for account in accounts) or any(
            _person_id_of(row) is not None and bindings[row.actor_id][0] != _person_id_of(row)
            for row in records
        ):
            return False
    inbox = [row for row in records if record_source_kind(row) == "inbox"]
    if not inbox:
        # Timeline originals are append-only. A clear invalidates the conversation epoch.
        return True
    if store is None:
        return False
    live = store.get_messages_by_ids(row.id for row in inbox)
    for row in inbox:
        message = live.get(row.id)
        if (
            message is None
            or message.direction != "incoming"
            or message.conversation != route
            or message.perception.visibility != scope
            or message.perception.sender_id != row.actor_id
            or message.perception.quoted_message_id != row.metadata.get("quoted_message_id")
            or message.perception.trust != row.metadata.get("trust")
            or authored_record(row, message.perception) != row
        ):
            return False
    return True
