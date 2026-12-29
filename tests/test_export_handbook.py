"""测试开发手册链接检查，以及生成参考页的修复与只读漂移检查。"""

from pathlib import Path

import pytest

from scripts import export_handbook


def test_config_reference_keeps_chinese_metadata_and_file_only_notes() -> None:
    page = export_handbook._config()
    assert "[顶层字段](#顶层字段)" in page
    rows = [line for line in page.splitlines() if line.startswith("| `")]
    assert all(not row.endswith(" | — |") for row in rows)
    assert any("`log_level`" in row and "`DEBUG`（调试）" in row for row in rows)
    assert any("`config_version`" in row and "只读 / 重启" in row for row in rows)
    assert any("依赖 `heartbeat.thoughts_enabled`" in row for row in rows)
    assert any("`heartbeat.advance_biomodel`" in row and "不再生效" in row for row in rows)
    assert any("`pattern`" in row and "随父字段" in row and "正则表达式" in row for row in rows)


def test_timeline_reference_distinguishes_label_from_constant() -> None:
    page = export_handbook._events()
    assert "| 持久化名称 | Python 常量 |" in page
    assert "| `reply_delivered` | `EVENT_REPLY_DELIVERED` |" in page


def test_handbook_links_cover_files_directories_and_headings(tmp_path: Path) -> None:
    directory = tmp_path / "manual"
    directory.mkdir()
    (directory / "index.md").write_text(
        "[指南](guide.md#入口) [本页](#目录) [目录](../manual/) [外站](https://example.org/a#b)"
        " [邮箱](mailto:example@example.org)\n\n# 目录\n",
        encoding="utf-8",
    )
    (directory / "guide.md").write_text("# 入口\n", encoding="utf-8")
    assert export_handbook.handbook_link_errors(directory, root=tmp_path) == []

    (directory / "index.md").write_text(
        "[坏标题](guide.md#不存在) [缺页](missing.md) [越界](../../outside.md#标题)\n",
        encoding="utf-8",
    )
    assert export_handbook.handbook_link_errors(directory, root=tmp_path) == [
        "index.md 指向缺失标题：guide.md#不存在",
        "index.md 指向缺失路径：missing.md",
        "index.md 指向工作区外：../../outside.md#标题",
    ]


def test_inbox_image_reference_lists_both_views_under_one_200() -> None:
    path = "GET /api/inbox/messages/{identifier}/images/{position}"
    rows = [line for line in export_handbook._http().splitlines() if path in line]
    assert len(rows) == 1
    row = rows[0]
    assert "query `view`? `image / description`" in row
    assert row.count("200 ") == 1
    assert "`application/json` `InboxImageDescriptionResponse`" in row
    for mime in ("image/gif", "image/jpeg", "image/png", "image/webp"):
        assert f"`{mime}` `binary`" in row


def test_generate_repairs_missing_and_drifted_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 使用小篇幅声明聚焦命令的写入、只读校验与修复行为。
    for name in ("_config", "_http", "_events"):
        monkeypatch.setattr(export_handbook, name, lambda: "# 入口\n")
    (tmp_path / "index.md").write_text("[配置](config.md#入口)\n", encoding="utf-8")
    options = {"output_dir": tmp_path, "root": tmp_path}
    cfg = tmp_path / "config.md"
    assert export_handbook.main(["--check"], **options) == 1
    assert not cfg.exists()
    assert export_handbook.main([], **options) == 0
    assert export_handbook.main(["--check"], **options) == 0
    cfg.write_text("# 入口\n内容漂移\n", encoding="utf-8")
    assert export_handbook.main(["--check"], **options) == 1
    assert "内容漂移" in cfg.read_text(encoding="utf-8")
    cfg.unlink()
    assert export_handbook.main([], **options) == 0
    assert export_handbook.main(["--check"], **options) == 0
