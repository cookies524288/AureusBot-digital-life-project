"""Private sources for one unified lobby opportunity (D478)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.people.social_ledger import TopicThread

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat


@dataclass(frozen=True)
class LobbyMotive:
    """Keep exact source identities out of the Planner UI and diagnostic previews."""

    target: ConversationKey = field(repr=False)
    finding_id: int | None = None
    reflection_id: int | None = None
    followup_threads: tuple[TopicThread, ...] = field(default=(), repr=False)


async def eligible_motive(
    host: Heartbeat, target: Perception, person_id: int | None
) -> LobbyMotive | None:
    """Apply contact gates before opening private sources for this destination."""
    from aureus.heartbeat.heartbeat_idle_tasks import _reflection_to_share, authorize_contact
    from aureus.heartbeat.social_observer import social_scope

    key = social_scope(target)
    if (
        key.kind == "group"
        or not host._navigation.directory.includes(key)
        or not host._navigation._can_browse(key.platform)
        or host._reply_outbox.has_pending(target)
    ):
        return None
    permit = await authorize_contact(host, target, person_id)
    if permit is None:
        return None
    now = host._clock.now()
    finding = reflection = None
    if target.trust is TrustLevel.VERIFIED_USER:
        if host._initiative.config.share_findings_independently:
            finding = await asyncio.to_thread(host._exploration.finding_to_share, now)
        reflection = await _reflection_to_share(host, now)
    threads = ()
    if person_id is not None and host._affinity is not None and host._social_ledger is not None:
        affinity = await asyncio.to_thread(host._affinity.current, person_id)
        threads = await host._proactive.urgent_threads(now, person_id, target, affinity)
    if not (finding or reflection or threads) or not permit.current():
        return None
    return LobbyMotive(
        key, finding.id if finding else None, reflection.id if reflection else None, threads
    )
