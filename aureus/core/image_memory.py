"""Bind the live Inbox to Memory only after assembling the QQ permission filter."""

import json
from hashlib import sha256
from sqlite3 import Connection

from aureus.channels.qq_native import allows_route
from aureus.common.config import RuntimeConfig
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.image_history import ImageHistory
from aureus.heartbeat.image_memory_source import ImageMemorySource
from aureus.heartbeat.image_memory_work import ImageMemoryWork
from aureus.heartbeat.image_recall import ImageRecall
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.memory.image_acquisition import (
    acquisition_policy,
    revoke_acquisition,
    start_acquisition,
)
from aureus.memory.image_occurrences import grant_revision
from aureus.people import PeopleDirectory


def wire_image_memory(
    heartbeat: Heartbeat,
    runtime: RuntimeConfig,
    writer: DatabaseWriteQueue,
    people: PeopleDirectory,
    store: InboxStore | None,
    archive: InboxMediaArchive | None,
    test_group: str | None,
) -> None:
    """Use the same QQ deployment and session grants as the current Inbox."""
    qq, memory = runtime.qq, runtime.memory
    common = (
        qq.enabled,
        qq.account_id,
        qq.allowed_group_id,
        test_group,
        memory.enabled,
        memory.image_write_enabled,
    )
    paid = (
        memory.image_paid_compensation_enabled
        and memory.image_local_compensation_enabled
        and memory.consolidation_enabled
        and memory.consolidation_extract_enabled
        and not runtime.heartbeat.roleplay_mode
    )
    policy = {
        "global": sha256(json.dumps(common).encode()).hexdigest(),
        "sent": str(int(memory.image_self_enabled)),
        "sticker": str(int(memory.image_stickers_enabled)),
        "forward": str(int(memory.image_forwards_enabled)),
        "local": str(int(memory.image_local_compensation_enabled)),
        "paid": str(int(paid)),
    }
    settings = heartbeat.session_settings
    assert settings
    with settings.read_connection() as conn:
        previous, revisions = acquisition_policy(conn)
    ImageHistory.recover_interrupted(settings, heartbeat._clock)
    if not previous and not (store and memory.enabled):
        return
    if previous != policy:
        revisions = writer.submit(
            "memory.image_policy",
            WritePriority.BACKGROUND,
            lambda conn: start_acquisition(conn, policy),
        ).result()
    if not store or heartbeat._memory.index is None:
        return

    def permitted(conn: Connection, key: ConversationKey) -> bool:
        # Restricted deployments may admit the owner in a private chat. The
        # corresponding account lookup must use this transaction's snapshot.
        def owner(account: str) -> bool:
            person = people.find("qq", account, connection=conn)
            return bool(person and person.is_user)

        return (
            key.platform == "qq"
            and heartbeat._session_enabled(key)
            and allows_route(key, qq.account_id, test_group, qq.allowed_group_id, owner)
        )

    media = heartbeat._conversation.inbox_media.media
    assert media is not None
    source = ImageMemorySource(
        store,
        lambda key: heartbeat._platform_route_allowed(key) and heartbeat._session_enabled(key),
        lambda key: heartbeat._session_learning_enabled(key.language_scope_key()),
        grant_revision=lambda conn, key: (
            f"{revisions['global']}:{grant_revision(conn, key.language_scope_key())}"
        ),
        producer_revisions=revisions,
        route_in_transaction=permitted,
        files=media.files,
        assets=media.assets,
        emoji_store=media.emoji_store,
        import_root=heartbeat._memory.index._bundle_attachment_root,
    )
    heartbeat.image_memory = ImageMemoryWork(
        source, memory, heartbeat._clock, heartbeat._platform_summary_source
    )
    heartbeat.image_memory.attach(archive)
    if heartbeat._inbox_image_index is not None:
        heartbeat._inbox_image_index.vector_space.source = source
        heartbeat._memory.index.image_vector_compatible = (
            heartbeat._inbox_image_index.vector_space.compatible
        )
    heartbeat.image_history = ImageHistory.for_heartbeat(heartbeat, heartbeat.image_memory)
    if heartbeat._platform_summary_source:
        recall = heartbeat._conversation.recall
        recall.images = ImageRecall(
            source, memory, heartbeat._memory.index, heartbeat._clock, heartbeat._inbox_image_index
        )
        recall.heuristic_prefetch.images = recall.images
    settings.on_revoke = revoke_acquisition
    if heartbeat._memory_consolidator:
        heartbeat._memory_consolidator.image_source = source
        heartbeat._memory_consolidator.image_history = heartbeat.image_history
