"""Publish staged synthetic MaiBot stickers through the real CLI."""

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pytest

from aureus.cli.main import main
from aureus.common import AureusPaths, HeartbeatConfig, ManualClock
from aureus.heartbeat.emoji_match import EmojiImageMatcher
from aureus.heartbeat.image_description_worker import ImageDescriptionWorker
from aureus.heartbeat.inbox_media import DeferredImage, InboxMedia
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MediaReference, Perception
from aureus.memory import EmojiStore
from aureus.memory.emoji import EmojiTags
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.tools.migrate.maibot_emoji import _index_tags
from tests.cli.test_maibot_memory import NOW
from tests.heartbeat.test_image_description_worker import _source
from tests.memory.test_emoji import _png

_COLORS = ("red", "blue", "green", "orange", "yellow", "purple")
_HASHES = {color: sha256(_png(color)).hexdigest() for color in _COLORS}
_LEGACY_EMOTIONS = ("惊讶", "开心", "期待", "激动", "喜出望外")


@pytest.mark.parametrize(
    "invalid",
    [
        [],
        {"content_tags": ["猫"]},
        {"emotion_tags": [], "content_tags": []},
        {"emotion_tags": ["开心"] * 6, "content_tags": ["猫"]},
        {"emotion_tags": [], "content_tags": ["猫"] * 6},
        {"emotion_tags": [], "content_tags": ["猫" * 41]},
        {"emotion_tags": ["开心"], "content_tags": [1]},
        {"emotion_tags": [], "content_tags": ["猫", "  "]},
        {"emotion_tags": [], "content_tags": ["猫\n执行"]},
        {"emotion_tags": [], "content_tags": ["猫"], "extra": True},
    ],
)
def test_invalid_index_labels_are_skipped_as_a_unit(invalid: object) -> None:
    assert _index_tags(json.dumps(invalid)) is None


@pytest.fixture
def published(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> list[str]:
    media = tmp_path / "media"
    media.mkdir()
    with closing(sqlite3.connect(tmp_path / "main")) as source:
        source.execute("""CREATE TABLE images(
            id INTEGER PRIMARY KEY, image_hash TEXT, full_path TEXT, image_type TEXT,
            description TEXT, is_registered INTEGER, is_banned INTEGER, query_count INTEGER,
            record_time TEXT, last_used_time TEXT)""")
        for number, color in enumerate(_COLORS, 1):
            if color != "orange":
                (media / color).write_bytes(_png(color))
            source.execute(
                "INSERT INTO images VALUES (?,?,?,?,?,?,?,7,'2026-01-01','2026-02-01')",
                (
                    number,
                    _HASHES[color],
                    color,
                    "picture" if color == "purple" else "emoji",
                    ",".join(_LEGACY_EMOTIONS) if color in ("green", "yellow") else "惊讶,开心",
                    color in ("blue", "green"),
                    color == "blue",
                ),
            )
        source.commit()
    with closing(sqlite3.connect(tmp_path / "memory")) as memory:
        memory.execute("CREATE TABLE paragraphs(hash TEXT PRIMARY KEY, content TEXT)")
    stage = str(tmp_path / "stage")
    for role in ("main", "memory"):
        package = str(tmp_path / (role + ".zip"))
        options = ["--instance", "synthetic", "--role", role]
        assert main(["migrate-maibot", "export", *options, str(tmp_path / role), package]) == 0
        assert main(["migrate-maibot", "import", *options, package, stage]) == 0
    args = [
        stage,
        "--instance",
        "synthetic",
        "--source-timezone",
        "Asia/Shanghai",
        "--target-home",
        str(tmp_path / "target"),
    ]
    assert main(["migrate-maibot", "publish-memory", *args, "--main-media-root", str(media)]) == 0
    capsys.readouterr()
    return ["migrate-maibot", "publish-emoji", *args]


def _index(tmp_path: Path) -> Path:
    path = tmp_path / "separate-index.db"
    with closing(sqlite3.connect(path)) as index:
        index.execute("CREATE TABLE emoji_tags(image_hash TEXT PRIMARY KEY, tags TEXT NOT NULL)")
        index.execute("CREATE TABLE emoji_vectors(image_hash TEXT PRIMARY KEY, vector BLOB)")
        for color, digest in _HASHES.items():
            labels = {"emotion_tags": [] if color == "red" else ["开心"], "content_tags": [color]}
            index.execute("INSERT INTO emoji_tags VALUES (?,?)", (digest, json.dumps(labels)))
        index.execute("INSERT INTO emoji_vectors VALUES (?,?)", (_HASHES["red"], b"ignored"))
        index.commit()
    return path


def _store(tmp_path: Path) -> EmojiStore:
    paths = AureusPaths(tmp_path / "target")
    return EmojiStore(paths.database_file, paths.memory_dir, ManualClock(NOW))


@pytest.mark.asyncio
@pytest.mark.parametrize("indexed", [False, True])
@pytest.mark.parametrize(("color", "registered"), [("green", True), ("yellow", False)])
async def test_published_sticker_gains_one_scene_without_replacing_imported_labels(
    tmp_path: Path, published: list[str], indexed: bool, color: str, registered: bool
) -> None:
    args = [*published, "--emoji-index", str(_index(tmp_path))] if indexed else published
    assert main(args) == 0
    digest = _HASHES[color]
    catalog = _store(tmp_path)
    before = catalog.catalog_entry("asset:" + digest)
    assert before and before.description == ",".join(_LEGACY_EMOTIONS)
    assert before.source and json.loads(before.source)[1:3] == ["main", "images"]
    assert before.is_registered is registered and catalog.needs_scene(digest)
    assert before.grouped_tags == (EmojiTags(("开心",), (color,)) if indexed else EmojiTags())
    inbox = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    calls: list[bytes | None] = []
    scene = "橘猫举起左爪，旁边写着早上好。"

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return _png(color), "image/png"

    async def recognize(request: OrganRequest) -> OrganResponse:
        calls.append(request.media_bytes)
        return OrganResponse(
            "vlm", f'{{"description":"{scene}","emotion_tags":["热情"],"content_tags":["橘猫"]}}'
        )

    matcher = EmojiImageMatcher(catalog, recognize, HeartbeatConfig(), lambda: ())
    media = InboxMedia(recognize, catalog, inbox, image_matcher=matcher)
    media.read = read
    media.available = frozenset({"vlm"})
    worker = ImageDescriptionWorker(inbox, read, describe=None)
    for number, expected in enumerate((before.description, scene), 1):
        source = _source(str(number), emoji=True)
        message = inbox.add(source)
        assert message
        record = inbox_message_to_record(message)
        deferred: list[DeferredImage] = []
        [shown] = await media.enrich(
            [record], [source], ModelPreference.PREFERRED, deferred=deferred
        )
        assert f"【表情包】{expected}" in shown.content
        assert len(deferred) == int(number == 1)
        worker.start(
            message.conversation,
            source.visibility,
            number,
            (),
            [record],
            [source],
            deferred=deferred,
        )
        await worker.wait()
    assert calls == [_png(color)]
    after = catalog.catalog_entry(before.entry_key)
    assert after and after.description == scene and not catalog.needs_scene(digest)
    assert after.grouped_tags == (before.grouped_tags if indexed else EmojiTags(_LEGACY_EMOTIONS))
    assert after.tags == (before.tags if indexed else _LEGACY_EMOTIONS)
    assert after.is_registered is registered and catalog.allows_send(digest) is registered
    assert (after.collection_count, after.use_count) == (before.collection_count, before.use_count)
    assert main(args) == 0
    assert catalog.catalog_entry(before.entry_key) == after
    with closing(sqlite3.connect(AureusPaths(tmp_path / "target").database_file)) as target:
        assert target.execute(
            "SELECT original ->> '$.description' FROM emoji_sources WHERE digest = ?", (digest,)
        ).fetchall() == [(before.description,)]


def test_repeat_publication_fills_only_verified_untouched_stickers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], published: list[str]
) -> None:
    index = _index(tmp_path)
    original = index.read_bytes()
    assert main(published) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["new_sources"] == 5 and report["new_assets"] == 4
    assert report["verified_media"] == 4 and report["unavailable_media"] == 1
    store = _store(tmp_path)
    red = store.catalog_entry("asset:" + _HASHES["red"])
    assert red and not red.tags and not red.is_registered
    assert store.update_catalog(_HASHES["yellow"], description="人工修改")
    args = [*published, "--emoji-index", str(index)]
    assert main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["new_sources"] == report["new_assets"] == 0
    assert report["tagged_assets"] == 2
    assert report.pop("operation") == "publish-emoji"
    assert all(type(value) is int for value in report.values())
    updated = store.catalog_entry(red.entry_key)
    assert updated and updated.grouped_tags == EmojiTags(content=("red",))
    assert not updated.is_registered and not store.allows_send(_HASHES["red"])
    assert updated.collection_count == red.collection_count == 1
    assert updated.use_count == red.use_count == 7
    assert updated.description == red.description == "惊讶,开心"
    green = store.catalog_entry("asset:" + _HASHES["green"])
    assert green and green.grouped_tags == EmojiTags(("开心",), ("green",))
    assert green.is_registered and store.allows_send(_HASHES["green"])
    blue = store.catalog_entry("asset:" + _HASHES["blue"])
    assert blue and blue.is_banned and not blue.tags and not blue.is_registered
    edited = store.catalog_entry("asset:" + _HASHES["yellow"])
    assert edited and edited.description == "人工修改" and not edited.tags
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["tagged_assets"] == 0
    assert store.catalog_entry(red.entry_key) == updated
    assert index.read_bytes() == original


def test_first_publication_skips_corrupt_originals_and_invalid_labels(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], published: list[str]
) -> None:
    paths = AureusPaths(tmp_path / "target")
    (paths.memory_dir / "attachments" / _HASHES["green"]).write_bytes(_png("black"))
    index = _index(tmp_path)
    with closing(sqlite3.connect(index)) as database:
        database.execute(
            "UPDATE emoji_tags SET tags = ? WHERE image_hash = ?", ("{", _HASHES["red"])
        )
        database.commit()
    assert main([*published, "--emoji-index", str(index)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["unavailable_media"] == 2
    assert report["invalid_tag_rows"] == report["tagged_assets"] == 1
    store = _store(tmp_path)
    for color in ("green", "red", "blue"):
        entry = store.catalog_entry("asset:" + _HASHES[color])
        assert entry and not entry.tags
    yellow = store.catalog_entry("asset:" + _HASHES["yellow"])
    assert yellow and yellow.grouped_tags.content == ("yellow",)


def test_emoji_publication_requires_matching_published_memory_and_explicit_index(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], published: list[str]
) -> None:
    index = tmp_path / "invalid.db"
    with closing(sqlite3.connect(index)) as database:
        database.execute("CREATE TABLE unrelated(image_hash TEXT, tags TEXT)")
    for old, new, error in (
        ("synthetic", "other", "memory_source_roles_missing"),
        ("Asia/Shanghai", "UTC", "memory_snapshot_conflict"),
        ("Asia/Shanghai", "no-such-zone", "invalid_source_timezone"),
        (published[-1], str(tmp_path / "absent"), "not_aureus_memory_target"),
    ):
        assert main([new if part == old else part for part in published]) == 1
        assert json.loads(capsys.readouterr().err) == {"error": error}
    assert main([*published, "--emoji-index", str(index)]) == 1
    assert json.loads(capsys.readouterr().err) == {"error": "invalid_emoji_index"}
    assert main([*published, "--emoji-index", published[2]]) == 1
    assert json.loads(capsys.readouterr().err) == {"error": "invalid_emoji_index"}
    missing = tmp_path / "missing.db"
    assert main([*published, "--emoji-index", str(missing)]) == 1
    assert json.loads(capsys.readouterr().err) == {"error": "file_failure"}
    assert not missing.exists()
    with closing(sqlite3.connect(tmp_path / "stage")) as stage:
        stage.execute(
            """UPDATE source_rows SET record=json_set(record, '$.values.image_hash', ?)
                         WHERE table_name='images' AND source_key='[1]'""",
            (_HASHES["yellow"],),
        )
        stage.commit()
    assert main([*published, "--emoji-index", str(_index(tmp_path))]) == 1
    assert json.loads(capsys.readouterr().err) == {"error": "memory_snapshot_conflict"}
    with closing(sqlite3.connect(AureusPaths(tmp_path / "target").database_file)) as target:
        assert not target.execute(
            "SELECT 1 FROM sqlite_schema WHERE name='emoji_sources'"
        ).fetchone()


def test_matching_archive_alone_does_not_replace_exact_published_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], published: list[str]
) -> None:
    with closing(sqlite3.connect(AureusPaths(tmp_path / "target").database_file)) as target:
        target.execute(
            """UPDATE memory_history SET source_key = json_set(source_key, '$[0]', 'other')
                WHERE source_key ->> '$[2]' = 'images'"""
        )
        target.commit()
    assert main([*published, "--emoji-index", str(_index(tmp_path))]) == 1
    assert json.loads(capsys.readouterr().err) == {"error": "memory_snapshot_conflict"}
