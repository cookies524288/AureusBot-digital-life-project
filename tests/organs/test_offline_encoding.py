"""D391：随包分词表的换行兼容、完整性及异常清理。"""

import os
from pathlib import Path

import pytest

from aureus.organs import _offline_encoding


def test_bundled_tables_accept_crlf_and_lf_without_writing_source(tmp_path: Path) -> None:
    normalized = tmp_path / "normalized"
    windows = tmp_path / "windows"
    checked = tmp_path / "checked"
    for directory in (normalized, windows, checked):
        directory.mkdir()
    _offline_encoding._prepare_cache(_offline_encoding._bundled_directory(), normalized)
    assert len(list(normalized.iterdir())) == 3
    for table in normalized.iterdir():
        (windows / table.name).write_bytes(table.read_bytes().replace(b"\n", b"\r\n"))
    _offline_encoding._prepare_cache(windows, checked)
    for table in normalized.iterdir():
        assert (checked / table.name).read_bytes() == table.read_bytes()
        assert (windows / table.name).read_bytes() == table.read_bytes().replace(b"\n", b"\r\n")


@pytest.mark.parametrize("missing", [True, False])
def test_invalid_table_fails_before_loading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: bool
) -> None:
    import tiktoken

    if not missing:
        (tmp_path / "9b5ad71b2ce5302211f9c61530b329a4922fc6a4").write_bytes(b"corrupt\r\n")
    monkeypatch.setattr(_offline_encoding, "_bundled_directory", lambda: tmp_path)
    monkeypatch.setattr(tiktoken, "get_encoding", lambda name: pytest.fail(name))
    with (
        pytest.raises(FileNotFoundError if missing else ValueError, match="cl100k_base"),
        _offline_encoding.offline_encoding(),
    ):
        pytest.fail("非法分词表不能进入 LiteLLM 导入阶段")


def test_failed_load_restores_environment_and_removes_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tiktoken

    directories: list[Path] = []

    def fail_load(name: str) -> None:
        directory = Path(os.environ["TIKTOKEN_CACHE_DIR"])
        assert directory.is_dir()
        assert os.environ["CUSTOM_TIKTOKEN_CACHE_DIR"] == str(directory)
        assert os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] == "True"
        directories.append(directory)
        raise RuntimeError(name)

    monkeypatch.delenv("TIKTOKEN_CACHE_DIR", raising=False)
    monkeypatch.setenv("CUSTOM_TIKTOKEN_CACHE_DIR", "original")
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "False")
    monkeypatch.setattr(tiktoken, "get_encoding", fail_load)
    with pytest.raises(RuntimeError, match="cl100k_base"), _offline_encoding.offline_encoding():
        pytest.fail("加载失败时不能导入 LiteLLM")
    assert not directories[0].exists()
    assert "TIKTOKEN_CACHE_DIR" not in os.environ
    assert os.environ["CUSTOM_TIKTOKEN_CACHE_DIR"] == "original"
    assert os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] == "False"
