"""学习工作台编号：只查请求的键、入库即分配、键与目录查询一致（D208）。"""

from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection, write_transaction
from aureus.memory import (
    EmojiStore,
    LanguageContent,
    LanguageKind,
    LanguageProposal,
    LanguageSample,
    LanguageStore,
)
from aureus.memory.emoji import EmojiMaterial, ImportedEmoji
from aureus.memory.history import MemorySource
from aureus.memory.language import LanguagePackageRow
from aureus.memory.language_import import EXPRESSION_TABLE, ImportedLanguageRow, import_entry_key
from aureus.memory.language_online import save_online_term
from aureus.memory.learning_workbench_ids import identify, lookup
from aureus.timeline import TimelineDatabase

NOW = datetime(2026, 11, 29, tzinfo=UTC)


def _language(tmp_path: Path) -> tuple[Path, LanguageStore]:
    database = tmp_path / "shared.db"
    store = LanguageStore(database, clock=ManualClock(NOW))
    store.open()
    return database, store


def _png(color: str) -> bytes:
    with Image.new("RGB", (4, 4), color) as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        return buffer.getvalue()


def _emoji(tmp_path: Path) -> EmojiStore:
    store = EmojiStore(tmp_path / "shared.db", tmp_path / "media", ManualClock(NOW))
    store.open()
    return store


def _observe_jargon(store: LanguageStore, text: str) -> None:
    """黑话观察要攒够首次推断门槛的 4 条证据。"""
    store.observe(
        [
            LanguageSample(f"timeline:{number}", number, "person:1", f"{text} GO")
            for number in range(4)
        ],
        [LanguageProposal(LanguageKind.JARGON, text, "出发", (0, 1, 2, 3))],
    )


def test_lookup_and_identify_only_read_requested_keys(tmp_path: Path) -> None:
    database, _store = _language(tmp_path)
    with write_transaction(database, operation="test.ids") as connection:
        assigned = identify(connection, "expression", ("b", "a"))
        identify(connection, "jargon", ("a",))
        statements: list[str] = []
        connection.set_trace_callback(statements.append)
        assert identify(connection, "expression", ("a", "c"))["a"] == assigned["a"]
    assert set(assigned) == {"a", "b"}
    queries = [
        statement
        for statement in statements
        if "learning_workbench_ids" in statement and "SELECT" in statement.upper()
    ]
    # 只按这些键查询：没有 WHERE kind = ? 的整类读取。
    assert queries and all(
        "json_each" in statement or "entry_key = ?" in statement for statement in queries
    )
    with closing(open_connection(database, read_only=True)) as connection:
        assert lookup(connection, "expression", ["a", "missing"]) == {"a": assigned["a"]}
        assert lookup(connection, "jargon", ["a"]) != {"a": assigned["a"]}
        assert lookup(connection, "expression", []) == {}


def test_expression_observation_insert_assigns_workbench_id(tmp_path: Path) -> None:
    _database, store = _language(tmp_path)
    store.observe(
        [LanguageSample("timeline:1", 1, "person:1", "月兔冲线")],
        [LanguageProposal(LanguageKind.EXPRESSION, "月兔冲线", "庆祝", (1,))],
    )
    [entry] = store.entries(LanguageKind.EXPRESSION, include_disabled=True)
    assert store.workbench_ids(LanguageKind.EXPRESSION, [entry.entry_key])[entry.entry_key] > 0


def test_jargon_observation_insert_assigns_workbench_id(tmp_path: Path) -> None:
    _database, store = _language(tmp_path)
    _observe_jargon(store, "起飞")
    [entry] = store.entries(LanguageKind.JARGON, include_disabled=True)
    assert store.workbench_ids(LanguageKind.JARGON, [entry.entry_key])[entry.entry_key] > 0


def test_online_term_insert_assigns_workbench_id(tmp_path: Path) -> None:
    database, store = _language(tmp_path)
    with write_transaction(database, operation="test.online") as connection:
        term_id = save_online_term(
            connection,
            LanguageKind.EXPRESSION,
            "source",
            "在线说法",
            "情景",
            (("timeline:1", "在线"),),
        )
    assert term_id is not None
    assert (
        store.workbench_ids(LanguageKind.EXPRESSION, [f"online:{term_id}"])[f"online:{term_id}"] > 0
    )


def test_imported_row_insert_assigns_workbench_id(tmp_path: Path) -> None:
    database, store = _language(tmp_path)
    timeline = TimelineDatabase(database, ManualClock(NOW))
    timeline.open()
    timeline.close()
    store.publish(
        "合成实例",
        "manifest",
        {EXPRESSION_TABLE: 1},
        [ImportedLanguageRow(EXPRESSION_TABLE, "旧行", {}, "received", text="导入表达")],
    )
    key = import_entry_key(EXPRESSION_TABLE, "合成实例", "旧行")
    assert store.workbench_ids(LanguageKind.EXPRESSION, [key])[key] > 0


def test_package_row_insert_assigns_workbench_id(tmp_path: Path) -> None:
    _database, store = _language(tmp_path)
    package = LanguagePackageRow(LanguageContent("包表达", "包情景"), 1, "合成来源", "{}")
    assert store.save_package(LanguageKind.EXPRESSION, [package]) == 1
    key = f"package:{package.digest}"
    assert store.workbench_ids(LanguageKind.EXPRESSION, [key])[key] > 0


def test_manual_entry_insert_assigns_workbench_id(tmp_path: Path) -> None:
    _database, store = _language(tmp_path)
    key = store.add_entry(LanguageKind.EXPRESSION, LanguageContent("手写表达", "场景"))
    assert store.workbench_ids(LanguageKind.EXPRESSION, [key])[key] > 0


def test_emoji_upload_insert_assigns_workbench_id(tmp_path: Path) -> None:
    store = _emoji(tmp_path)
    digest, created = store.upload(_png("red"), registration_description="上传表情")
    assert created
    assert store.workbench_ids((f"asset:{digest}",))[f"asset:{digest}"] > 0


def test_emoji_collect_insert_assigns_workbench_id(tmp_path: Path) -> None:
    store = _emoji(tmp_path)
    record = store.collect(_png("green"))
    assert store.workbench_ids((record.entry_key,))[record.entry_key] > 0


def test_emoji_material_import_insert_assigns_workbench_id(tmp_path: Path) -> None:
    store = _emoji(tmp_path)
    data = _png("blue")
    digest = sha256(data).hexdigest()
    store.import_materials(
        [EmojiMaterial(digest, data, "素材表情", "synthetic-license")],
        confirmed=True,
        register=False,
    )
    assert store.workbench_ids((f"asset:{digest}",))[f"asset:{digest}"] > 0


def test_import_records_assigns_asset_and_source_only_keys(tmp_path: Path) -> None:
    store = _emoji(tmp_path)
    data = _png("navy")
    digest = sha256(data).hexdigest()
    source = MemorySource("synthetic", "main", "emoji", ("one",))
    orphan = MemorySource("synthetic", "main", "emoji", ("two",))
    store.import_records(
        [
            ImportedEmoji(source, digest, "迁入表情", False, False, 1, 0, 0, None, "{}"),
            ImportedEmoji(orphan, None, "没有原图", False, False, 1, 0, 0, None, "{}"),
        ]
    )
    keys = (f"asset:{digest}", f"source:{orphan.encode()}")
    assert set(store.workbench_ids(keys)) == set(keys)


def test_insert_key_matches_catalog_key(tmp_path: Path) -> None:
    database, language = _language(tmp_path)
    language.observe(
        [LanguageSample("timeline:1", 1, "person:1", "月兔冲线")],
        [LanguageProposal(LanguageKind.EXPRESSION, "月兔冲线", "庆祝", (1,))],
    )
    _observe_jargon(language, "起飞")
    timeline = TimelineDatabase(database, ManualClock(NOW))
    timeline.open()
    timeline.close()
    language.publish(
        "合成实例",
        "manifest",
        {EXPRESSION_TABLE: 1},
        [ImportedLanguageRow(EXPRESSION_TABLE, "旧行", {}, "received", text="导入表达")],
    )
    language.save_package(
        LanguageKind.EXPRESSION,
        [LanguagePackageRow(LanguageContent("包表达", "包情景"), 1, "合成来源", "{}")],
    )
    language.add_entry(LanguageKind.EXPRESSION, LanguageContent("手写表达", "场景"))
    assert language.missing_workbench_keys(LanguageKind.EXPRESSION) == []
    assert language.missing_workbench_keys(LanguageKind.JARGON) == []

    emojis = _emoji(tmp_path)
    emojis.upload(_png("red"), registration_description="上传表情")
    emojis.collect(_png("green"))
    data = _png("blue")
    emojis.import_materials(
        [EmojiMaterial(sha256(data).hexdigest(), data, "素材表情", "synthetic-license")],
        confirmed=True,
        register=False,
    )
    orphan = MemorySource("synthetic", "main", "emoji", ("two",))
    emojis.import_records(
        [ImportedEmoji(orphan, None, "没有原图", False, False, 1, 0, 0, None, "{}")]
    )
    assert emojis.missing_workbench_keys() == []
