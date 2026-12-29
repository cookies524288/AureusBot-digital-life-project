"""Check D363 attachment snapshots through the normal transfer and read paths."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from threading import Event

import pytest

from aureus.common import AureusPaths, ManualClock
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.core import portability
from aureus.core.portability import PortabilityError, export_data, import_data
from aureus.heartbeat import MediaReference, MessageRoute, Perception, TrustLevel, VisibilityScope
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import InboxMessage, InboxStore
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery

CLOCK = ManualClock(datetime(2026, 12, 23, tzinfo=UTC))
FIRST = b"\x89PNG\r\n\x1a\nfirst"
SECOND = b"\x89PNG\r\n\x1a\nother"


def _archive(paths: AureusPaths, capacity: int = 2) -> InboxMediaArchive:
    return InboxMediaArchive(
        paths.database_file,
        paths.inbox_media_dir,
        CLOCK,
        max_bytes=len(FIRST),
        total_bytes=capacity * len(FIRST),
        retention_days=1,
    )


def _save(store: InboxStore, archive: InboxMediaArchive, key: str, data: bytes) -> InboxMessage:
    attachment = MediaReference("image", f"file-{key}")
    row = store.add(
        Perception(
            "qq",
            "sender",
            "picture",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", key),
            attachments=(attachment,),
        )
    )
    assert row is not None
    archive.save(row, attachment, data, "image/png")
    return row


def _check_originals(paths: AureusPaths, expected: list[tuple[InboxMessage, bytes, bool]]) -> None:
    # Archive.read updates availability, so check the unmodified snapshot first.
    with closing(sqlite3.connect(paths.database_file)) as database:
        links = database.execute(
            "SELECT message_id, digest, mime, size, available FROM inbox_media_links "
            "JOIN inbox_media_assets USING(digest) ORDER BY message_id"
        ).fetchall()
    assert links == [
        (row.id, sha256(data).hexdigest(), "image/png", len(data), available)
        for row, data, available in expected
    ]
    store = InboxStore(paths.database_file, CLOCK)
    archive = _archive(paths)
    for row, data, available in expected:
        restored = store.get_visible_message(row.conversation, row.id)
        assert restored is not None
        original = archive.read(restored, restored.perception.attachments[0])
        assert original == ((data, "image/png") if available else None)


def test_export_restores_shared_original_and_keeps_evicted_links(tmp_path: Path) -> None:
    source = AureusPaths(tmp_path / "source")
    source.ensure_directories()
    store = InboxStore(source.database_file, CLOCK)
    media = _archive(source, capacity=1)
    old = _save(store, media, "old", FIRST)
    first = _save(store, media, "first", SECOND)
    second = _save(store, media, "second", SECOND)
    result = export_data(source, tmp_path / "control.zip", CLOCK)
    restored = AureusPaths(tmp_path / "restored")
    import_data(restored, result.archive, CLOCK)
    _check_originals(restored, [(old, FIRST, False), (first, SECOND, True), (second, SECOND, True)])
    assert list(restored.inbox_media_dir.iterdir()) == [
        restored.inbox_media_dir / sha256(SECOND).hexdigest()
    ]


def test_restore_automatic_backup_to_third_home(tmp_path: Path) -> None:
    source = AureusPaths(tmp_path / "source")
    target = AureusPaths(tmp_path / "target")
    for paths, label in ((source, "new"), (target, "original")):
        paths.ensure_directories()
        paths.identity_file.write_text(f"[facts]\nname = '{label}'\n", encoding="utf-8")
        with closing(TimelineDatabase(paths.database_file, CLOCK)) as timeline:
            timeline.open()
            timeline.append("test", label, ActorType.ME)
    identity = target.identity_file.read_bytes()
    with closing(TimelineDatabase(target.database_file, CLOCK)) as timeline:
        timeline.open()
        rows = timeline.query(TimelineQuery())
    assert [row.content for row in rows] == ["original"]
    store = InboxStore(target.database_file, CLOCK)
    media = _archive(target, capacity=1)
    evicted = _save(store, media, "evicted", FIRST)
    available = _save(store, media, "available", SECOND)
    source_package = export_data(source, tmp_path / "new.zip", CLOCK)
    result = import_data(target, source_package.archive, CLOCK, force=True)
    assert result.backup is not None
    assert target.identity_file.read_bytes() == source.identity_file.read_bytes()
    with closing(TimelineDatabase(target.database_file, CLOCK)) as timeline:
        timeline.open()
        assert [row.content for row in timeline.query(TimelineQuery())] == ["new"]

    restored = AureusPaths(tmp_path / "restored")
    import_data(restored, result.backup, CLOCK)
    assert restored.identity_file.read_bytes() == identity
    with closing(TimelineDatabase(restored.database_file, CLOCK)) as timeline:
        timeline.open()
        assert timeline.query(TimelineQuery()) == rows
    _check_originals(restored, [(evicted, FIRST, False), (available, SECOND, True)])
    assert list(restored.inbox_media_dir.iterdir()) == [
        restored.inbox_media_dir / sha256(SECOND).hexdigest()
    ]


def test_export_skips_staged_original_while_save_is_in_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = AureusPaths(tmp_path / "source")
    source.ensure_directories()
    store = InboxStore(source.database_file, CLOCK)
    media = _archive(source)
    first = _save(store, media, "first", FIRST)
    staged, resume = Event(), Event()
    replace = Path.replace

    def pause_replace(path: Path, target: Path) -> Path:
        if target == source.inbox_media_dir / sha256(SECOND).hexdigest():
            assert path.read_bytes() == SECOND
            staged.set()
            assert resume.wait(timeout=10)
        return replace(path, target)

    with monkeypatch.context() as paused, ThreadPoolExecutor(max_workers=1) as executor:
        paused.setattr(Path, "replace", pause_replace)
        pending = executor.submit(_save, store, media, "second", SECOND)
        try:
            assert staged.wait(timeout=10)
            result = export_data(source, tmp_path / "staged.zip", CLOCK)
        finally:
            resume.set()
        second = pending.result(timeout=10)

    restored = AureusPaths(tmp_path / "restored")
    import_data(restored, result.archive, CLOCK)
    _check_originals(restored, [(first, FIRST, True)])
    assert list(restored.inbox_media_dir.iterdir()) == [
        restored.inbox_media_dir / sha256(FIRST).hexdigest()
    ]
    _check_originals(source, [(first, FIRST, True), (second, SECOND, True)])


@pytest.mark.parametrize("capacity", [1, 2])
def test_save_after_selection_is_consistent_with_database_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capacity: int
) -> None:
    source = AureusPaths(tmp_path / "source")
    source.ensure_directories()
    store = InboxStore(source.database_file, CLOCK)
    media = _archive(source, capacity)
    first = _save(store, media, "first", FIRST)
    selected, resume = Event(), Event()
    select = portability.exportable_paths

    def pause_after_selection(
        paths: AureusPaths, *, include_logs: bool, include_plugins: bool
    ) -> list[Path]:
        files = select(paths, include_logs=include_logs, include_plugins=include_plugins)
        selected.set()
        assert resume.wait(timeout=10)
        return files

    with monkeypatch.context() as paused, ThreadPoolExecutor(max_workers=1) as executor:
        paused.setattr(portability, "exportable_paths", pause_after_selection)
        pending = executor.submit(export_data, source, tmp_path / "concurrent.zip", CLOCK)
        try:
            assert selected.wait(timeout=10)
            second = _save(store, media, "second", SECOND)
        finally:
            resume.set()
        result = pending.result(timeout=10)

    restored = AureusPaths(tmp_path / "restored")
    import_data(restored, result.archive, CLOCK)
    expected = [(first, FIRST, capacity == 2), (second, SECOND, True)]
    _check_originals(restored, expected)
    again = export_data(restored, tmp_path / "second.zip", CLOCK)
    reopened = AureusPaths(tmp_path / "reopened")
    import_data(reopened, again.archive, CLOCK)
    _check_originals(reopened, expected)


def test_eviction_after_database_copy_aborts_before_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = AureusPaths(tmp_path / "source")
    source.ensure_directories()
    store = InboxStore(source.database_file, CLOCK)
    media = _archive(source, capacity=1)
    first = _save(store, media, "first", FIRST)
    destination = tmp_path / "evicted.zip"
    copied, resume = Event(), Event()
    snapshot = InboxMediaFiles.snapshot

    def pause_media(
        files: InboxMediaFiles, database: sqlite3.Connection
    ) -> dict[Path, bytes | None]:
        copied.set()
        assert resume.wait(timeout=10)
        return snapshot(files, database)

    monkeypatch.setattr(InboxMediaFiles, "snapshot", pause_media)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(export_data, source, destination, CLOCK)
        try:
            assert copied.wait(timeout=10)
            second = _save(store, media, "second", SECOND)
        finally:
            resume.set()
        with pytest.raises(PortabilityError, match="原件缺失") as error:
            pending.result(timeout=10)
        assert isinstance(error.value.__cause__, ValueError)
    assert not destination.exists()
    assert not list(source.data_dir.glob(".export-*"))
    _check_originals(source, [(first, FIRST, False), (second, SECOND, True)])


@pytest.mark.parametrize("fault", ["missing", "digest", "size", "mime"])
def test_invalid_available_original_prevents_publication_and_replacement(
    tmp_path: Path, fault: str
) -> None:
    source = AureusPaths(tmp_path / "source")
    source.ensure_directories()
    store = InboxStore(source.database_file, CLOCK)
    _save(store, _archive(source), "first", FIRST)
    original = source.inbox_media_dir / sha256(FIRST).hexdigest()
    if fault == "missing":
        original.unlink()
    elif fault == "digest":
        original.write_bytes(SECOND)
    elif fault == "size":
        original.write_bytes(FIRST[:-1])
    else:
        with closing(sqlite3.connect(source.database_file)) as database, database:
            database.execute("UPDATE inbox_media_assets SET mime='image/jpeg'")

    destination = tmp_path / "bad.zip"
    with pytest.raises(PortabilityError, match="原件"):
        export_data(source, destination, CLOCK)
    assert not destination.exists()
    assert not list(source.data_dir.glob(".export-*"))
    replacement = AureusPaths(tmp_path / "replacement")
    replacement.ensure_directories()
    InboxStore(replacement.database_file, CLOCK)
    package = export_data(replacement, tmp_path / "new.zip", CLOCK)
    with pytest.raises(PortabilityError, match="原件"):
        import_data(source, package.archive, CLOCK, force=True)
    assert not list(source.snapshots_dir.glob("before-import-*.zip"))
    assert not list(source.data_dir.glob(".import-*"))
    with closing(sqlite3.connect(source.database_file)) as database:
        assert database.execute("SELECT available FROM inbox_media_assets").fetchall() == [(1,)]
