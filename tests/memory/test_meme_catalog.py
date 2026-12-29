"""公共梗库的版本、离线更新和启停回放。"""

import hashlib
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from aureus.common import ManualClock
from aureus.memory.meme_catalog import CatalogUpdateError, MemeCatalog
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.safety.permissions import ACTION_READ_WEB
from tests.plugins.helpers import CLOCK


def upstream(*titles: str) -> bytes:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE memes(title,usage,origin,summary,other)")
        db.executemany(
            "INSERT INTO memes VALUES (?,'测试用法','合成出处','','')", ((s,) for s in titles)
        )
        return db.serialize()


def release(data: bytes, requests: list[str]) -> httpx.MockTransport:
    sha = hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.github.com"
        requests.append(request.url.path)
        if request.url.path.endswith("/contents/data/memes.db"):
            return httpx.Response(200, json={"size": len(data), "sha": sha})
        assert request.url.path.endswith("/git/blobs/" + sha)
        return httpx.Response(200, content=data)

    return httpx.MockTransport(respond)


def test_catalog_activation_update_and_rollback(tmp_path: Path) -> None:
    catalog = MemeCatalog(tmp_path / "aureus.db")
    clock = ManualClock(CLOCK.now())
    calls: list[str] = []
    transport = release(upstream("月亮扳手", "扳手"), calls)
    assert not catalog.refresh(clock, automatic=True, transport=transport).enabled
    assert not calls and not catalog.db_path.exists()
    catalog.configure(True, True)
    first = catalog.refresh(clock, automatic=True, transport=transport)
    assert first.count == 2 and first.version and first.error is None
    assert catalog.lookup("你见过月亮扳手吗") == ("月亮扳手", "测试用法", "合成出处")
    assert catalog.lookup("月亮") is None
    catalog.refresh(clock, automatic=True, transport=transport)
    assert len(calls) == 2
    clock.advance(timedelta(days=1))
    catalog.refresh(clock, automatic=True, transport=transport)
    assert len(calls) == 3
    with pytest.raises(CatalogUpdateError):
        catalog.refresh(clock, transport=release(b"not sqlite", calls))
    assert catalog.status().version == first.version and catalog.status().error
    assert catalog.lookup("扳手")
    catalog.configure(False, False)
    assert catalog.lookup("扳手") is None
    assert catalog.status().count == 2
    with pytest.raises(PermissionError):
        catalog.refresh(clock, transport=transport)
    catalog.configure(True, False)
    assert catalog.lookup("扳手")
    catalog.refresh(clock, transport=release(upstream("星星"), calls))
    assert catalog.lookup("星星") and catalog.lookup("扳手") is None


def test_automatic_refresh_obeys_stop_before_metadata_and_blob(tmp_path: Path) -> None:
    catalog = MemeCatalog(tmp_path / "aureus.db")
    catalog.configure(True, True)
    clock = ManualClock(CLOCK.now())
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    permissions = PermissionChecker(stop)
    calls: list[str] = []

    def refresh(transport: httpx.MockTransport) -> None:
        catalog.refresh(
            clock,
            automatic=True,
            transport=transport,
            allowed=lambda: permissions.check(ACTION_READ_WEB).allowed,
        )

    transport = release(upstream("蓝扳手"), calls)
    stop.engage("暂停")
    refresh(transport)
    assert not calls and catalog.status().version is None
    stop.release()
    refresh(transport)
    assert len(calls) == 2 and catalog.lookup("蓝扳手")
    previous = catalog.status()
    clock.advance(timedelta(days=1))

    def pause_before_blob(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        stop.engage("暂停")
        return httpx.Response(200, json={"size": 1024, "sha": "a" * 40})

    refresh(httpx.MockTransport(pause_before_blob))
    assert len(calls) == 3 and catalog.status() == previous


def test_catalog_reads_checkpointed_wal_release(tmp_path: Path) -> None:
    upstream_path = tmp_path / "fixture.db"
    with closing(sqlite3.connect(upstream_path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE memes(title,usage,origin,summary,other)")
        db.execute("INSERT INTO memes VALUES ('测试','','','合成摘要','')")
        db.commit()
    catalog = MemeCatalog(tmp_path / "aureus.db")
    catalog.configure(True, False)
    catalog.refresh(CLOCK, transport=release(upstream_path.read_bytes(), []))
    assert catalog.lookup("测试") == ("测试", "合成摘要", "MaiBot-MemeWiki 公开词库")
