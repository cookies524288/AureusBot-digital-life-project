"""D478 checks the target before opening any private motive."""

from datetime import timedelta
from pathlib import Path

import pytest

from aureus.agenda.findings import FindingStore
from aureus.heartbeat.events import EVENT_NIGHTLY_REFLECTION
from aureus.heartbeat.lobby_motives import eligible_motive
from aureus.heartbeat.perception import TrustLevel
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_inbox_attention import _no_names
from tests.heartbeat.test_judging_flow import NOW
from tests.heartbeat.test_proactive_entry_identity import (
    FRIEND_KEY,
    GROUP_KEY,
    OWNER_KEY,
    _append_inbox,
    _make_env,
)


@pytest.mark.asyncio
async def test_sources_require_private_owner_and_live_permission(tmp_path: Path) -> None:
    env = _make_env(tmp_path)
    heart = env.heartbeat
    heart._navigation.register_qq(OWNER_KEY.account_id, _no_names, _no_names)
    findings = FindingStore(env.db_path, env.clock)
    findings.open()
    heart._exploration.findings = findings
    try:
        finding = findings.add(1, "private finding", "title", "https://example.com")
        note = env.timeline.append(
            EVENT_NIGHTLY_REFLECTION,
            "private reflection",
            ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
        )
        for key in (FRIEND_KEY, GROUP_KEY, OWNER_KEY):
            owner = key == OWNER_KEY
            row = _append_inbox(
                env,
                key,
                "synthetic",
                message_id="original",
                timestamp=NOW - timedelta(hours=2),
                trust=TrustLevel.VERIFIED_USER if owner else TrustLevel.VERIFIED_CONTACT,
                visibility=VisibilityScope.GROUP if key == GROUP_KEY else VisibilityScope.PRIVATE,
            )
            env.inbox.mark_read([row.id])
            if not owner:
                assert await eligible_motive(heart, row.perception, env.friend_id) is None
                continue
            topic = await env.social.add_thread(
                env.owner_id, "private topic", "timeline:1", key.language_scope_key(), ttl_days=1
            )
            motive = await eligible_motive(heart, row.perception, env.owner_id)
            assert motive and motive.target == OWNER_KEY
            assert (motive.finding_id, motive.reflection_id) == (finding.id, note.id)
            assert [item.id for item in motive.followup_threads] == [topic]
            assert "private" not in repr(motive)
            heart.set_inbox_route_filter(lambda _: False)
            assert await eligible_motive(heart, row.perception, env.owner_id) is None
        assert not env.organs.requests and not env.sent
    finally:
        await heart.shut_down()
        findings.close()
        env.close_sync()
