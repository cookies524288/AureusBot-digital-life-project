"""在隔离数据库验证梗词典迁移。"""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command

from aureus.core.migrations import _alembic_config

_PREVIOUS = "0005_people_social_ledger"
_REVISION = "0006_curation_memes"


@pytest.mark.parametrize("existing", [False, True])
def test_migration_0006_upgrade_and_downgrade(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    existing: bool,
) -> None:
    database = tmp_path / "isolated.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    config = _alembic_config()
    if existing:
        command.upgrade(config, _PREVIOUS)
    command.upgrade(config, _REVISION)
    with closing(sqlite3.connect(database)) as conn, conn:
        conn.execute(
            "INSERT INTO meme_wiki_entries VALUES (1, '合成词语', '合成词语', '', '测试含义', '')"
        )
        assert conn.execute(
            "SELECT rowid FROM meme_wiki_fts WHERE meme_wiki_fts MATCH '合成词'"
        ).fetchall() == [(1,)]
        conn.execute("UPDATE meme_wiki_entries SET normalized_name = '新的词语' WHERE id = 1")
        assert not conn.execute(
            "SELECT rowid FROM meme_wiki_fts WHERE meme_wiki_fts MATCH '合成词'"
        ).fetchall()
        assert conn.execute(
            "SELECT rowid FROM meme_wiki_fts WHERE meme_wiki_fts MATCH '新的词'"
        ).fetchall() == [(1,)]
    command.downgrade(config, _PREVIOUS)
    with closing(sqlite3.connect(database)) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (_PREVIOUS,)
        assert not conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE name GLOB 'meme_wiki*'"
        ).fetchall()
        assert conn.execute("SELECT count(*) FROM person_threads").fetchone() == (0,)
    command.upgrade(config, _REVISION)
    with closing(sqlite3.connect(database)) as conn:
        assert conn.execute("SELECT count(*) FROM meme_wiki_entries").fetchone() == (0,)
