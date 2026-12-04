"""在隔离数据库验证梗词典迁移。"""

import json
import sqlite3
from contextlib import closing
from io import StringIO
from pathlib import Path

import pytest
from alembic import command

from aureus.core.migrations import _alembic_config
from aureus.memory.meme_wiki import MemeWiki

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


@pytest.fixture
def wiki(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MemeWiki:
    path = tmp_path / "isolated-wiki.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), _REVISION)
    store = MemeWiki(path)
    store.initialize()
    return store


def test_meme_wiki_import_json_csv_and_fts_lookup(wiki: MemeWiki) -> None:
    material: list[dict[str, str | list[str]]] = [
        {"name": f"合成星图{number:04d}号", "meaning": "合成释义"} for number in range(1200)
    ]
    material[1025].update(aliases=["别名丁"], origin="合成资料")
    assert wiki.import_entries(StringIO(json.dumps(material, ensure_ascii=False)), "json") == 1200
    exact = wiki.lookup("合成星图1025号")
    assert exact is not None and exact.source == "合成资料"
    assert wiki.lookup("别名丁") == exact
    assert wiki.lookup("星图1025") == exact
    assert (
        wiki.import_entries(
            StringIO("name,meaning,aliases\n合成星图1025号,修订内容,旧称|乙称\n"), "csv"
        )
        == 1
    )
    revised = wiki.lookup("乙称")
    assert revised is not None and revised.usage == "修订内容"
    assert wiki.lookup("别名丁") is None
    assert wiki.lookup("什么是电子榨菜？") is not None
    with pytest.raises(ValueError):
        wiki.import_entries(
            StringIO('[{"name":"不会留下","meaning":"合成"},{"name":"坏行"}]'), "json"
        )
    assert wiki.lookup("不会留下") is None


@pytest.mark.parametrize(
    ("payload", "error"),
    [
        ("name,meaning,meaning\n合成词,有效释义,被覆盖的释义\n", "CSV 表头不能有重复列名"),
        ("name,origin\n合成词,测试出处\n", "CSV 表头必须包含 name 和 meaning"),
        ("name,meaning,extra\n合成词,有效释义,未知值\n", "梗库字段只允许"),
        ("", "梗库没有词条"),
        ("name,meaning\n", "梗库没有词条"),
    ],
)
def test_meme_wiki_rejects_invalid_csv_header_without_overwriting(
    wiki: MemeWiki, payload: str, error: str
) -> None:
    assert wiki.import_entries(StringIO("name,meaning\n合成词,原释义\n"), "csv") == 1
    original = wiki.lookup("合成词")
    assert original is not None and original.usage == "原释义"

    with pytest.raises(ValueError, match=error):
        wiki.import_entries(StringIO(payload), "csv")

    assert wiki.lookup("合成词") == original


def test_meme_wiki_rolls_back_csv_when_a_later_row_is_invalid(wiki: MemeWiki) -> None:
    assert wiki.import_entries(StringIO("name,meaning\n合成词,原释义\n"), "csv") == 1
    original = wiki.lookup("合成词")
    assert original is not None and original.usage == "原释义"

    with pytest.raises(ValueError, match="meaning 无效"):
        wiki.import_entries(StringIO("name,meaning\n合成词,修订释义\n不完整词,\n"), "csv")

    assert wiki.lookup("合成词") == original
    assert wiki.lookup("不完整词") is None


def test_meme_wiki_missing_returns_honest_not_found(wiki: MemeWiki) -> None:
    assert wiki.lookup("不存在的合成词") is None
