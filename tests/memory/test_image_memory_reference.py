"""3.278 T1. Offline component contracts on synthetic inputs.

A_Memorix 2.0.0 (AGPL-3.0), core/storage/{metadata_image,metadata_schema}.py
and pytests/A_memorix_test/test_image_memory_runtime.py. MaiBot 1.4.8
(GPL-3.0), src/services/{image_writeback_journal,memory_flow_service}.py,
pytests/A_memorix_test/{test_image_writeback_journal,test_summary_importer_model_config}.py
and pytests/webui/test_memory_image_backfill.py. Adapt SQL and assertions
to fixed rows and clocks, Aureus V2 evidence and local package validation.
"""

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.heartbeat.inbox_queries import authored_text
from aureus.heartbeat.perception import MessageComponent, Perception, TrustLevel, VisibilityScope
from aureus.memory.bundle_images import canonical_image_semantics, validate_images
from aureus.memory.summary_proposal import SummaryIdentityContext
from aureus.memory.summary_protocol import (
    SummaryDelta,
    SummaryMessage,
    SummaryWindow,
    validate_delta,
)
from tests.memory.image_reference import (
    Component,
    Match,
    backfill_positions,
    build_chat_external_ref,
    build_image_embedding_fingerprint,
    build_package_external_ref,
    compensation_id,
    iter_message_image_components,
    recent_queries,
    search,
)


@pytest.mark.parametrize(
    ("filename", "count", "digest"),
    [
        ("media.md", 21, "37f4a453008fcf20e8ff604a49539dbd58f80922020b503019d242337d86f9c4"),
        ("vision.md", 9, "fa0c94f7e4060ed8e9601d52986601447d3d56fa25dbe036e54cb5088a8bb02e"),
    ],
)
def test_media_source_inventory(filename: str, count: int, digest: str) -> None:
    inventory = (Path(__file__).parent / "sources" / filename).read_text("utf-8")
    rows = re.findall(r"\| `([^`]+)` \| `([0-9a-f]{64})` \|", inventory)
    assert len(rows) == len(dict(rows)) == count
    assert hashlib.sha256(repr(rows).encode()).hexdigest() == digest
    assert re.findall(r"^\| (P\d+) \|", inventory, re.M) == [f"P{i}" for i in range(1, 7)]


def test_upstream_component_contracts() -> None:
    root = Path(__file__).parents[2]
    inventory = (Path(__file__).parent / "sources/images.md").read_text("utf-8")
    rows = re.findall(r"\| `([^`]+)` \| `([0-9a-f]{64})` \|", inventory)
    assert len(rows) == len(dict(rows)) == 29
    assert hashlib.sha256(repr(rows).encode()).hexdigest() == (
        "41ecb3fbc69f0d081cf0876d6171ced7b5097db6b4a35bd8d4aba7cee9a39483"
    )
    for part in ("移植对照", "组件对照"):
        section = inventory.split(f"## {part}\n")[1].split("\n## ")[0]
        assert re.findall(r"^\| (P\d+) \|", section, re.M) == [f"P{i}" for i in range(1, 14)]
    notices = (root / "THIRD_PARTY.md").read_text("utf-8")
    for path in ("image_reference.py", "test_image_memory_reference.py"):
        assert f"tests/memory/{path}" in notices

    # P1, P10 and P11. All three persistent tree shapes, no fallback to position zero.
    photo = Component("Image", binary_hash="a")
    text = Component("text", "水杯")
    nested = Component(
        "forward",
        forward_components=(
            Component("node", components=(text, photo)),
            Component("node", content=(Component("emoji"), Component("image", binary_hash="b"))),
        ),
    )
    tree = (text, nested, photo, Component("image", binary_hash="c"))
    assert [p for p, _ in iter_message_image_components(tree, include_emoji=True)] == [
        "1.0.1",
        "1.1.0",
        "1.1.1",
        "2",
        "3",
    ]
    assert recent_queries([("m0", (photo,)), ("m1", tree), ("m2", (text,))]) == [
        ("a", "chat:c:m1:1.0.1"),
        ("b", "chat:c:m1:1.1.1"),
        ("a", "chat:c:m1:2"),
    ]
    choices = dict(iter_message_image_components(tree))
    assert choices["1.1.1"].binary_hash == "b"
    assert not {"1.1.0", "1.0", "0"} & choices.keys()
    keys = {
        build_chat_external_ref(chat_id=c, message_id="m1", component_path="1.0.1")
        for c in ("c", "other")
    }
    keys.update(
        build_package_external_ref(installation_id=i, occurrence_id="m1") for i in ("c", "other")
    )
    assert len(keys) == 4

    # P6, P8. The constants come from the pinned upstream functions.
    changes = [("o1", " 水杯 "), ("o2", "茶杯")]
    assert (
        compensation_id(changes)
        == compensation_id(changes[::-1])
        == (
            "image_description_compensation_batch:"
            "31cb3d37581d6a6ec32d72c945ba1236accc31f906a0665cd3a9f2f78fe02ebe"
        )
    )
    fingerprint = build_image_embedding_fingerprint(
        model=" 测试模型 ",
        provider="fixture",
        dimension=3,
        preprocess_version="identity_v1",
        request_protocol_hash="p1",
    )
    assert fingerprint["hash"] == (
        "sha256:f15708e2cd2fc903295ba4d7494c30cecc2114e93488b1416acc6e4ce0c2e933"
    )


def test_search_excludes_current_occurrence_and_expands_real_memory() -> None:
    # P3, P9–P11. Use the active and supersession predicates before grouping by asset.
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE image_occurrences(occurrence_id PRIMARY KEY, asset_id, status);
            INSERT INTO image_occurrences VALUES
                ('here','a','active'),('prior','b','active'),('stale','c','deleted');
            CREATE TABLE image_observations(observation_id PRIMARY KEY, occurrence_id,
                text, source_kind, version, superseded_by);
            INSERT INTO image_observations VALUES
                ('old','prior','旧说明','model_description',1,'edit'),
                ('edit','prior','已修正说明','manual',2,'');
            CREATE TABLE image_memory_links(occurrence_id, target_type, target_id, status,
                UNIQUE(occurrence_id,target_type,target_id));
            INSERT INTO image_memory_links VALUES ('prior','paragraph','p','active');
            CREATE TABLE paragraphs(hash PRIMARY KEY, content, is_deleted);
            INSERT INTO paragraphs VALUES ('p','水杯参加了展览。',0);
        """)
        visible = db.execute(
            "SELECT asset_id,occurrence_id FROM image_occurrences "
            "WHERE status='active' AND occurrence_id!=?",
            ("here",),
        ).fetchall()
        scores = [("a", 1.0), ("c", 0.92), ("b", 0.72)]
        assert search("a", set(dict(visible)), scores) == [Match("b", "visual_similar", 0.72)]
        assert visible == [("b", "prior")]
        assert db.execute(
            "SELECT content FROM paragraphs JOIN image_memory_links ON hash=target_id "
            "WHERE occurrence_id=? AND status='active' AND target_type='paragraph' "
            "AND is_deleted=0",
            (visible[0][1],),
        ).fetchall() == [("水杯参加了展览。",)]
        db.execute("UPDATE image_memory_links SET status='invalid' WHERE target_id='p'")
        assert db.execute("SELECT 1 FROM image_memory_links WHERE status='active'").fetchall() == []
        # Backfill's duplicate predicate deliberately also finds superseded rows.
        assert db.execute(
            "SELECT observation_id FROM image_observations "
            "WHERE occurrence_id=? AND source_kind=? AND text=?",
            ("prior", "model_description", "旧说明"),
        ).fetchall() == [("old",)]
        assert db.execute(
            "SELECT text,version FROM image_observations "
            "WHERE occurrence_id=? AND superseded_by=''",
            ("prior",),
        ).fetchall() == [("已修正说明", 2)]
    scores = [("a", 0.97), ("b", 1.0), ("c", 0.719), ("d", 0.72)]
    hits = search("a", {"a", "b", "c", "d"}, scores)
    assert hits == [
        Match("a", "exact_hash", 1),
        Match("b", "visual_similar", 1),
        Match("d", "visual_similar", 0.72),
    ]
    assert search("a", {"a", "b"}, scores, candidate_limit=1) == hits[:1]
    assert [hit.tool_line(i) for i, hit in enumerate(hits, 1)] == [
        "1. 同一图片，相似度 1.000",
        "2. 相似图片，相似度 1.000",
        "3. 相似图片，相似度 0.720",
    ]


def test_unfinished_job_survives_reopen_and_completed_job_is_not_replayed(tmp_path: Path) -> None:
    # P5–P6. Journal key, capped lease takeover and completion predicates on one test DB.
    path = tmp_path / "jobs.db"
    insert = "INSERT OR IGNORE INTO jobs(session_id,message_id) VALUES (?,?)"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""
            CREATE TABLE jobs(session_id, message_id, status DEFAULT 'pending',
                lease_token DEFAULT '', lease_until DEFAULT 0, attempt_count DEFAULT 0,
                PRIMARY KEY(session_id,message_id))
        """)
        db.executemany(insert, [("c", "m"), ("other", "m"), ("c", "m")])
    claim = """
        UPDATE jobs SET status='running',lease_token=?,lease_until=?,attempt_count=attempt_count+1
        WHERE session_id='c' AND message_id='m' AND attempt_count < 2
        AND (status IN ('pending','failed') OR (status='running' AND lease_until<=?))
    """
    done = """
        UPDATE jobs SET status='done', lease_token='', lease_until=0
        WHERE session_id='c' AND message_id='m' AND lease_token=? AND status='running'
    """
    with closing(sqlite3.connect(path)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM jobs").fetchone() == (2,)
        assert db.execute(claim, ("first", 120, 0)).rowcount == 1
        assert db.execute(claim, ("early", 239, 119)).rowcount == 0
        assert db.execute(claim, ("next", 240, 120)).rowcount == 1
        assert db.execute(done, ("first",)).rowcount == 0
        assert db.execute(claim, ("extra", 360, 240)).rowcount == 0
        assert db.execute(done, ("next",)).rowcount == 1
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(insert, ("c", "m"))
        assert db.execute("SELECT session_id FROM jobs WHERE status='pending'").fetchall() == [
            ("other",)
        ]


def test_summary_prompt_image_evidence_contract() -> None:
    # P4 and P7. Compare the top-level native text filter with both current Aureus owners.
    parts = (
        MessageComponent("text", 0, "我买了图里的水杯。"),
        MessageComponent("image", 1, "茶杯", attachment_index=0),
        MessageComponent("forward", 2, "转发内容"),
    )
    source = Perception(
        "qq",
        "s",
        "我买了图里的水杯。[图片] 转发内容",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        components=parts,
    )
    explicit = " ".join((part.text or "").strip() for part in parts if part.kind == "text")
    assert authored_text(source) == explicit == "我买了图里的水杯。"
    message = SummaryMessage(
        1,
        "m",
        "s",
        "林青",
        explicit,
        True,
        images=("0",),
        image_context=(("0", "attachment", "茶杯"),),
    )
    window = SummaryWindow(("qq", "c"), 0, (message,))
    prompt = json.loads(SummaryIdentityContext(window).render())
    assert prompt["image_evidence_catalog"] == [{"message_id": "M1", "component_path": "0"}]
    assert prompt["image_context"][0]["can_be_evidence"] is False
    assert "茶杯" not in str(prompt["messages"])

    def check(value: str, *pairs: tuple[str, str]) -> None:
        delta = SummaryDelta.model_validate(
            {
                "summary": "林青买了杯子。",
                "entities": [],
                "relations": [],
                "facts": [
                    {
                        "fact_id": "f",
                        "text": f"林青购买了{value}。",
                        "predicate": "购买",
                        "value": value,
                        "source": {"message_id": "m", "sender_id": "s", "excerpt": explicit},
                        "image_evidence": [
                            {"message_id": key, "component_path": p} for key, p in pairs
                        ],
                    }
                ],
            }
        )
        validate_delta(delta, window)

    check("水杯", ("m", "0"))
    for pairs in [(("m", "1"),), (("other", "0"),), (("m", "0"), ("m", "0"))]:
        with pytest.raises(ValueError, match="图片"):
            check("水杯", *pairs)
    with pytest.raises(ValueError, match="人类确认"):
        check("茶杯", ("m", "0"))


def test_preview_and_pure_image_bundle_without_phantom_occurrence(tmp_path: Path) -> None:
    # P2, P12 and P13. Preview good and broken siblings before exercising the actual owners.
    with BytesIO() as buffer:
        Image.new("RGB", (3, 2), (20, 30, 40)).save(buffer, format="PNG")
        good = buffer.getvalue()
    images = (good, b"", b"broken")
    written: list[int] = []
    assert backfill_positions(images, preview=True, written=written) == [
        "ready",
        "missing_file",
        "invalid_image",
    ]
    assert not written
    assert backfill_positions(images, preview=False, written=written) == [
        "processed",
        "missing_file",
        "invalid_image",
    ]
    assert written == [0]
    digest = hashlib.sha256(good).hexdigest()
    files = InboxMediaFiles(tmp_path, 10000)
    assert files.read(digest, "image/png", len(good)) is None
    files.path(digest).write_bytes(good)
    assert files.read(digest, "image/png", len(good)) == good
    corrupt = good[:-1] + bytes([good[-1] ^ 1])
    files.path(digest).write_bytes(corrupt)
    assert files.read(digest, "image/png", len(good)) is None

    member = f"images/assets/{digest}.png"
    records = {
        "assets": [
            {
                "asset_id": "a",
                "content_hash": digest,
                "member": member,
                "width": 3,
                "height": 2,
                "mime_type": "image/png",
                "byte_size": len(good),
            }
        ],
        "occurrences": [{"asset_id": "a", "occurrence_id": "old", "component_path": "1.2"}],
        "observations": [
            {
                "observation_id": "v",
                "occurrence_id": "old",
                "text": "水杯",
                "source_kind": "model_description",
                "confirm_status": "unconfirmed",
            }
        ],
        "links": [],
    }
    validate_images(records, {member: good})
    canonical = canonical_image_semantics(records)
    assert canonical["occurrences"] == [{"asset_hash": digest, "component_path": "1.2"}]
    assert canonical["observations"][0]["confirm_status"] == "unconfirmed"
    with pytest.raises(ValueError, match="摘要"):
        validate_images(records, {member: corrupt})
    with pytest.raises(ValueError, match="出现记录"):
        validate_images({**records, "occurrences": []}, {member: good})
    with pytest.raises(ValueError, match="不属于包"):
        validate_images(
            {**records, "links": [{"link_id": "l", "occurrence_id": "absent"}]}, {member: good}
        )
