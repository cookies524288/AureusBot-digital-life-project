"""Runner behavior with deterministic synthetic captures and no external browser."""

import json
import sys
from base64 import b64encode
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image

from scripts import audit_console
from tests.web import audit_pages, audit_probe, audit_scenarios
from tests.web.browser_harness import Browser


def _capture_page(
    root: Path,
    width: int,
    height: int,
    scale: float,
    dark: bool,
    capture: Callable[[Browser, str], None],
    smoke: bool | None = None,
) -> None:
    assert root.is_dir()
    image = BytesIO()
    Image.new("RGB", (4, 4), "white").save(image, format="PNG")
    browser = Mock(spec=Browser)
    browser.command.return_value = {"data": b64encode(image.getvalue())}
    browser.evaluate.side_effect = [
        [width, height, scale, "dark" if dark else "light"],
        ["empty"],
        "/models",
    ]
    capture(browser, "deep-models" if smoke is None else "models")


@pytest.mark.parametrize(("options", "fixed", "deep"), [((), 5, 3), (("--full",), 10, 10)])
def test_runner_matrix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    options: tuple[str, ...],
    fixed: int,
    deep: int,
) -> None:
    output = tmp_path / "run"
    monkeypatch.setattr(sys, "argv", ["audit_console.py", *options, "--output", str(output)])
    pages = Mock(side_effect=_capture_page)
    scenarios = Mock(side_effect=_capture_page)
    monkeypatch.setattr(audit_pages, "run_pages", pages)
    monkeypatch.setattr(audit_scenarios, "run_scenarios", scenarios)
    monkeypatch.setattr(audit_probe, "inspect_layout", lambda _: [])
    assert audit_console.main() == 0
    assert pages.call_count == fixed
    assert scenarios.call_count == deep
    assert len(list(output.glob("*/models.png"))) == fixed
    assert len(list(output.glob("*/deep-models.png"))) == deep
    assert (output / "small-light" / "deep-models.png").is_file()
    index = (output / "index.md").read_text(encoding="utf-8")
    assert f"共 {fixed} 组 | | {fixed + deep} | 0 | 0 | 0" in index
    assert "(small-light/report.json)" in index and "(small-light/sheet-1.png)" in index
    assert "models.png" not in index


@pytest.mark.parametrize(
    "options", [("--smoke",), ("--theme", "both"), ("--scope", "all"), ("--profile", "small")]
)
def test_full_rejects_partial_selection(
    monkeypatch: pytest.MonkeyPatch, options: tuple[str, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["audit_console.py", "--full", *options])
    with pytest.raises(SystemExit, match="2"):
        audit_console.main()
    assert "--full 不能与" in capsys.readouterr().err


def test_comparisons_preserve_reference_and_show_diffs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(audit_pages, "run_pages", _capture_page)
    monkeypatch.setattr(audit_probe, "inspect_layout", lambda _: [{"severity": "review"}])

    def run(name: str, *args: str) -> int:
        command = ["audit_console.py", "--smoke", "--output", str(tmp_path / name), *args]
        monkeypatch.setattr(sys, "argv", command)
        return audit_console.main()

    baseline = tmp_path / "baseline"
    baseline.mkdir()
    assert run("missing", "--reference", str(baseline)) == 1
    assert not list(baseline.iterdir())
    reference = baseline / "narrow-light" / "models.png"
    reference.parent.mkdir()
    Image.new("RGB", (4, 4), "black").save(reference)
    original = reference.read_bytes()
    assert run("diff", "--reference", str(baseline)) == 1
    actual = tmp_path / "diff" / "narrow-light"
    report = json.loads((actual / "report.json").read_text(encoding="utf-8"))
    assert report["review"] == 1 and report["defects"] == 0
    assert report["scenes"][0]["comparison"]["changed"] == 16
    assert report["scenes"][0]["regions"] == ["empty"]
    assert (actual / "diff" / "models.png").is_file() and (actual / "sheet-1.png").is_file()
    index = (actual.parent / "index.md").read_text(encoding="utf-8")
    assert "(narrow-light/models.png)" in index and "(narrow-light/diff/models.png)" in index
    assert "共 1 组 | | 1 | 1 | 0 | 1" in index
    assert reference.read_bytes() == original
    assert run("same", "--reference", str(tmp_path / "diff")) == 0
    with pytest.raises(SystemExit, match="2"):
        run("baseline")
    assert reference.read_bytes() == original


def test_runner_reports_failures_and_continues_other_themes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    command = ["audit_console.py", "--smoke", "--theme", "both", "--output", str(tmp_path / "run")]
    monkeypatch.setattr(sys, "argv", command)
    monkeypatch.setattr(audit_probe, "inspect_layout", lambda _: [{"severity": "error"}])
    monkeypatch.setattr(audit_pages, "run_pages", Mock(side_effect=[ValueError("broken"), None]))
    assert audit_console.main() == 1
    index = (tmp_path / "run" / "index.md").read_text(encoding="utf-8")
    assert "巡检失败" in index and "共 2 组 | | 0 | 2 | 0 | 0" in index
    assert "broken" not in index and "No captures" not in index
    for theme, expected in (("light", "ValueError: broken"), ("dark", "No captures")):
        directory = tmp_path / "run" / f"narrow-{theme}"
        report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
        assert expected in report["errors"][0]
    monkeypatch.setattr(audit_pages, "run_pages", _capture_page)
    assert not audit_console._audit(tmp_path, None, "small", "dark", "pages", True)
    report = json.loads((tmp_path / "small-dark" / "report.json").read_text(encoding="utf-8"))
    assert report["defects"] == 1 and not report["errors"]
    (tmp_path / "small-light").mkdir()
    index = audit_console.write_index(tmp_path).read_text(encoding="utf-8")
    assert "缺少报告" in index and "(small-dark/models.png)" in index
    assert "共 2 组 | | 1 | 1 | 1 | 0" in index
