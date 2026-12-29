"""T5. Off-loop exact, visual, text and reverse retrieval from synthetic sources.

Adapted from A_Memorix 2.0.0 test_image_memory_runtime.py (AGPL-3.0).
Use precomputed scores, no live embedding provider and current Aureus links.
"""

from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from sqlite3 import Connection

import pytest

from aureus.common.sqlite import open_connection
from aureus.heartbeat.image_memory_work import ImageMemoryWork
from aureus.memory.image_observations import add_observation, supersede_observation
from aureus.memory.image_occurrences import ImageWitness, invalidate_occurrence, record_occurrence
from aureus.memory.image_search import (
    Allows,
    ImageQuery,
    ImageSearchContext,
    ImageSearchLimits,
    VisualCandidates,
    VisualSearch,
    current_hit,
    search_images,
)
from aureus.memory.image_targets import ImageTarget, LinkAccess
from aureus.memory.recall_constraints import RecallConstraints
from tests.heartbeat.test_memory_summary import Rig
from tests.heartbeat.test_memory_summary import rig as rig
from tests.memory.test_image_links import _access, _publish
from tests.memory.test_image_links import worker as worker
from tests.memory.test_image_work import EVENT, NOW, ORIGINAL
from tests.memory.test_image_work import db as db

LIMITS = ImageSearchLimits(results=8)


def _picture(row: int, asset: str, position: int = 0) -> ImageWitness:
    return replace(
        ORIGINAL,
        location=replace(ORIGINAL.location, row_id=str(row), path=str(position)),
        observed_at=EVENT + timedelta(seconds=row),
        message_id=f"source-{row}",
        digest=sha256(asset.encode()).hexdigest(),
    )


def _context(db: Connection, visual: VisualSearch | None = None) -> ImageSearchContext:
    return ImageSearchContext(
        db,
        LinkAccess(lambda _: True, lambda *_: True, lambda *_: True, NOW),
        lambda _, scope: scope != "private",
        lambda *_: True,
        lambda _: False,
        visual,
    )


def _scores(*assets: tuple[str, float]) -> VisualSearch:
    def ready(
        conn: Connection,
        item: ImageWitness,
        limit: int,
        threshold: float,
        eligible: Callable[[str, float], bool],
        cancelled: Callable[[], bool],
        allows: Allows,
    ) -> VisualCandidates:
        results = []
        for asset, score in assets:
            digest = sha256(asset.encode()).hexdigest()
            if eligible(digest, score):
                results.append((digest, score))
        scores = sorted(results, key=lambda pair: -pair[1])[:limit]
        return VisualCandidates(
            "ready", tuple(scores), len(assets), len(scores), ("pair-revision",) * len(scores)
        )

    return ready


def test_exact_first_and_compatible_similarity(db: Connection) -> None:
    current = _picture(10, "same")
    duplicate = _picture(10, "same", 1)
    earlier = _picture(9, "same")
    replay = replace(_picture(8, "same"), message_id=earlier.message_id)
    for item in (current, duplicate, earlier, replay):
        record_occurrence(db, item, NOW)
    query = ImageQuery(pictures=(duplicate, current), incoming=(current, duplicate, earlier))
    ctx = _context(db)
    assert search_images(query, ctx, LIMITS).status == "empty"
    old = record_occurrence(db, _picture(1, "same"), NOW)
    private = replace(_picture(2, "same"), visibility="private")
    record_occurrence(db, private, NOW)
    similar = record_occurrence(db, _picture(3, "related"), NOW)
    before = db.total_changes
    exact = search_images(query, ctx, LIMITS)
    assert exact.status == "ok" and exact.queries == 1 and exact.visual_status is None
    [hit] = exact.hits
    assert hit.match_kind == "exact" and hit.similarity == 1
    assert hit.query == current and hit.aliases == (current.location, duplicate.location)
    [entry] = hit.encounters
    assert entry.ref == old and not entry.available and current_hit(hit, ctx)
    assert (
        hit
        == search_images(
            query, replace(ctx, visual=lambda *_: pytest.fail("encoded")), LIMITS
        ).hits[0]
    )
    ready = replace(ctx, visual=_scores(("related", 1.0), ("same", 1.0)))
    tool = replace(query, mode="by_message", include_similar=True)
    result = search_images(tool, ready, LIMITS)
    assert [h.match_kind for h in result.hits] == ["exact", "visual_similar"]
    assert result.hits[1].encounters[0].ref == similar
    assert (
        result.exact_candidates == result.visual_candidates == result.peak == 1
        and result.scanned == 2
    )
    assert search_images(tool, ready, replace(LIMITS, candidates=1)).hits == (hit,)
    assert search_images(tool, ready, replace(LIMITS, exact=False)).hits == result.hits[1:]
    assert db.total_changes == before
    invalidate_occurrence(db, old)
    assert not current_hit(hit, ctx)
    assert search_images(query, ctx, LIMITS).status == "empty"


@pytest.mark.parametrize(
    "score", [0.719, 0.72, 0.799, 0.80, 0.899, 0.90, 1.0, float("inf"), float("nan")]
)
def test_inclusive_thresholds_without_caption_transfer(db: Connection, score: float) -> None:
    current = _picture(3, "query")
    candidate = record_occurrence(db, _picture(1, "previous"), NOW)
    add_observation(
        db,
        candidate,
        "model_description",
        "unconfirmed",
        "vlm_direct",
        "v1",
        NOW,
        text="旧画面里的暖黄色落地灯",
    )
    ctx = _context(db, _scores(("previous", score)))
    query = ImageQuery(pictures=(current,), keywords=("图片",))
    before = db.total_changes
    assert bool(search_images(query, ctx, LIMITS).hits) == (0.90 <= score <= 1)
    assert bool(search_images(replace(query, keywords=("落地灯",)), ctx, LIMITS).hits) == (
        0.80 <= score <= 1
    )
    assert bool(search_images(replace(query, actor_id="p"), ctx, LIMITS).hits) == (
        0.80 <= score <= 1
    )
    tool = replace(query, mode="by_message")
    assert bool(search_images(tool, ctx, LIMITS).hits) == (0.90 <= score <= 1)
    assert bool(search_images(replace(tool, include_similar=True), ctx, LIMITS).hits) == (
        0.72 <= score <= 1
    )
    assert not search_images(replace(tool, include_similar=False), ctx, LIMITS).hits
    assert db.total_changes == before


def test_disabled_stale_cancelled_and_unavailable(db: Connection) -> None:
    query = ImageQuery(pictures=(_picture(8, "new"),))
    ctx = _context(db)
    assert search_images(query, ctx, replace(LIMITS, enabled=False)).status == "disabled"
    assert search_images(query, ctx, replace(LIMITS, results=0)).status == "budget"
    assert search_images(query, replace(ctx, cancelled=lambda: True), LIMITS).status == "timeout"
    for candidates in (
        VisualCandidates("stale"),
        VisualCandidates("unavailable"),
        VisualCandidates("cancelled"),
    ):
        result = search_images(query, replace(ctx, visual=lambda *_, data=candidates: data), LIMITS)
        assert result.status == (
            "timeout" if candidates.status == "cancelled" else candidates.status
        )
    with pytest.raises(RuntimeError, match="provider metadata"):
        search_images(query, replace(ctx, visual=_broken), LIMITS)


def _broken(*_: object) -> VisualCandidates:
    raise RuntimeError("provider metadata")


def test_query_digest_cannot_upgrade_binding(db: Connection) -> None:
    original = _picture(1, "bound")
    record_occurrence(db, original, NOW)
    fresh = replace(_picture(2, "bound"), digest=None)
    ctx = replace(_context(db), ready_digest=lambda *_: original.digest)
    [hit] = search_images(ImageQuery(pictures=(fresh,)), ctx, LIMITS).hits
    assert hit.query == fresh and current_hit(hit, ctx)
    assert not current_hit(hit, replace(ctx, ready_digest=lambda *_: None))


def test_visual_keeps_only_corroborated_occurrences_and_rechecks_vector_pair(
    db: Connection,
) -> None:
    verified = record_occurrence(db, _picture(1, "near"), NOW)
    other = record_occurrence(db, replace(_picture(2, "near"), speaker_id="other"), NOW)
    add_observation(db, verified, "manual", "confirmed", "local", "1", NOW, text="车库里的老钟")
    add_observation(db, other, "manual", "confirmed", "local", "2", NOW, text="不相关的个人信息")
    query = ImageQuery(pictures=(_picture(5, "fresh"),), keywords=("车库",))
    ctx = replace(
        _context(db, _scores(("near", 0.80))),
        visual_current=lambda _, item, digest, revision, _allows: (
            item == query.pictures[0]
            and digest == verified.witness.digest
            and revision == "pair-revision"
        ),
    )
    [hit] = search_images(query, ctx, LIMITS).hits
    [entry] = hit.encounters
    assert entry.ref == verified and current_hit(hit, ctx)
    assert not current_hit(hit, replace(ctx, visual_current=lambda *_: False))
    [high] = search_images(query, replace(ctx, visual=_scores(("near", 0.99))), LIMITS).hits
    assert [note.text for row in high.encounters for note in row.observations] == ["车库里的老钟"]


def test_cross_query_digests_do_not_bypass_exact_or_sticker_controls(db: Connection) -> None:
    for i, name in enumerate(("first", "second", "third"), 1):
        record_occurrence(db, _picture(i, name), NOW)
    first, second, third = (
        _picture(4, name, i) for i, name in enumerate(("first", "second", "third"))
    )
    ctx = _context(db, _scores(("second", 1.0), ("third", 1.0), ("first", 1.0)))
    query = ImageQuery(pictures=(first, second, third))
    result = search_images(query, ctx, replace(LIMITS, queries=2, exact=False))
    assert result.queries == 2 and not result.hits
    sticker = ImageQuery(pictures=(replace(first, kind="sticker"),))
    assert not search_images(sticker, ctx, LIMITS).hits
    assert search_images(replace(sticker, direct=True), ctx, LIMITS).hits[0].digest == first.digest


def test_fts_rechecks_current_correction_and_filters_subject(db: Connection) -> None:
    old = record_occurrence(db, _picture(1, "book"), NOW)
    stale = add_observation(
        db, old, "model_description", "unconfirmed", "vlm_direct", "v1", NOW, text="绿色漫画书"
    )
    assert stale
    ctx = _context(db)
    query = ImageQuery(mode="by_text", text="漫画书")
    [hit] = search_images(query, ctx, LIMITS).hits
    assert hit.match_kind == "text" and current_hit(hit, ctx)
    assert not search_images(query, replace(ctx, caption_current=lambda *_: False), LIMITS).hits
    changed = add_observation(
        db, old, "manual", "confirmed", "console", "2", NOW, text="实际是蓝色笔记本"
    )
    assert changed
    supersede_observation(db, stale, changed)
    assert not current_hit(hit, ctx) and not search_images(query, ctx, LIMITS).hits
    query = replace(query, text="笔记本")
    assert not search_images(replace(query, speaker_id="other"), ctx, LIMITS).hits
    assert not search_images(replace(query, text="", speaker_id="p"), ctx, LIMITS).hits
    found = search_images(query, ctx, LIMITS)
    assert found.hits[0].encounters[0].observations[0].text == "实际是蓝色笔记本"
    time = old.witness.observed_at
    assert time
    for bounds, expected in [
        (RecallConstraints(before=time), False),
        (RecallConstraints(since=time), True),
    ]:
        access = replace(ctx.access, constraints=bounds)
        assert bool(search_images(query, replace(ctx, access=access), LIMITS).hits) == expected


def test_query_selection_top_k_and_sticker_control(db: Connection) -> None:
    items = []
    for row, asset in enumerate(["tool", "new", "new", "new", "old", "extra"], 1):
        item = _picture(row, asset)
        if asset == "extra":
            item = replace(item, kind="sticker")
        record_occurrence(db, item, NOW)
        items.append(
            replace(
                item,
                location=replace(item.location, row_id=str(row + 10)),
                message_id="q" + item.message_id,
            )
        )
    ctx = _context(db)
    query = ImageQuery(pictures=tuple(items), preferred=items[0].location)
    result = search_images(query, ctx, replace(LIMITS, candidates=2, queries=3))
    assert result.queries == 3 and result.truncated
    assert [h.query for h in result.hits] == [items[0], items[4]]
    result = search_images(
        replace(query, direct=True), ctx, replace(LIMITS, candidates=2, queries=4)
    )
    assert [h.query for h in result.hits] == [items[0], items[5], items[4], items[3]]
    assert len(result.hits[-1].encounters) == 2


def test_repeated_text_copies_cannot_exhaust_distinct_asset_budget(db: Connection) -> None:
    first = _picture(1, "unique")
    entries = [first, *(_picture(row, "repeat") for row in range(2, 14))]
    for picture in entries:
        ref = record_occurrence(db, picture, NOW)
        add_observation(db, ref, "manual", "confirmed", "local", "1", NOW, text="银色风铃")
    query = ImageQuery(mode="by_text", keywords=("风铃",))
    result = search_images(query, _context(db), replace(LIMITS, candidates=2))
    assert [hit.digest for hit in result.hits] == [entries[-1].digest, first.digest]
    assert len(result.hits[0].encounters) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_reverse_and_ready_v2_do_not_reinforce(rig: Rig, worker: ImageMemoryWork) -> None:
    _publish(rig, worker, "m1")
    batch = rig.index.knowledge_missing("text")
    assert batch
    await rig.index.publish_knowledge_vectors("text", batch, [(1.0, 0.0)] * len(batch))
    with closing(open_connection(rig.path, read_only=True)) as conn:
        ctx = replace(_context(conn), access=_access(rig, worker), index=rig.index)
        query = ImageQuery(mode="by_memory", target=ImageTarget("fact", "1"))
        [hit] = search_images(query, ctx, LIMITS).hits
        assert hit.match_kind == "linked" and current_hit(hit, ctx)
        [entry] = hit.encounters
        [link] = entry.targets
        [report] = entry.observations
        assert (
            report.support_key == link.support_key
            and report.reporter == "200"
            and report.confirmation == "reported"
        )
        assert "云杉路" in report.text and report.kind == "user_statement"
        plain = ImageQuery(mode="by_text", keywords=("云杉路",))
        assert search_images(plain, ctx, LIMITS).hits
        paraphrase = replace(plain, keywords=("住所",))
        assert not search_images(paraphrase, ctx, LIMITS).hits
        assert search_images(paraphrase, replace(ctx, vector=("text", (1.0, 0.0))), LIMITS).hits
        assert not search_images(
            paraphrase, replace(ctx, vector=("other", (1.0, 0.0))), LIMITS
        ).hits
        assert not conn.execute("SELECT 1 FROM memory_reinforcement").fetchone()
        rig.inbox.mark_recalled(rig.key, "m1")
        assert not current_hit(hit, ctx)
        assert not search_images(query, ctx, LIMITS).hits
