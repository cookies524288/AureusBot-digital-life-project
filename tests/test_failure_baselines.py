"""只读失败基线解析和比较，不运行产品。"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.test_failures import compare, parse

SHORT = r"""=================================== FAILURES ===================================
_ TestCase.test_run[x - y] _
tests\test_sample.py:17: in test_run
    execute()
aureus\sample.py:22: in execute
    raise ValueError('example')
E   ValueError: example
----------------------------- Captured stdout call -----------------------------
another.py:100: in elsewhere
FAILED tests/test_noise.py::test_noise
=========================== short test summary info ============================
FAILED tests/test_sample.py::TestCase::test_run[x - y] - ValueError: example
1 failed, 2 passed in 0.12s
"""
NODE = "tests/test_sample.py::TestCase::test_run[x - y]"


def test_summary_links_full_id_to_innermost_frame_excluding_capture():
    baseline = parse(SHORT)
    assert baseline.complete
    assert baseline.failures == {NODE: ("ValueError", "aureus/sample.py:22")}
    assert baseline.groups() == {
        "file": {"tests/test_sample.py": [NODE]},
        "exception": {"ValueError": [NODE]},
        "frame": {"aureus/sample.py:22": [NODE]},
    }


def test_plain_ids_compare_without_inventing_error_metadata():
    old = parse(f"{NODE}\ntests/test_old.py::test_old\n{NODE}")
    new = parse(SHORT.replace("1 failed", "FAILED tests/test_new.py::test_new\n2 failed"))
    assert old.complete and new.complete
    assert old.failures[NODE] == ("未知", "未知")
    assert compare(old, new) == {
        "added": ["tests/test_new.py::test_new"],
        "gone": ["tests/test_old.py::test_old"],
        "remaining": [NODE],
    }


def test_missing_footer_or_truncated_id_is_not_proof_of_absence():
    full = parse(SHORT)
    short = parse(SHORT.split("1 failed,")[0])
    ambiguous = parse(SHORT.replace(NODE, "tests/test_sample.py::test_run[cut..."))
    for incomplete in (short, ambiguous, parse("..F [100%]"), parse("")):
        assert not incomplete.complete
        assert compare(incomplete, full)["added"] is None
        assert compare(full, incomplete)["gone"] is None
    assert compare(short, full)["remaining"] == [NODE]
    assert not ambiguous.failures
    assert parse("2 passed in 0.05s").complete
    partial_list = parse(f"{NODE}\ntests/test_old.py::test_bad[cut...")
    assert list(partial_list.failures) == [NODE] and not partial_list.complete
    captured_only = SHORT.split("=== short test summary")[0] + "\n2 passed in 0.05s"
    assert not parse(captured_only).complete


def test_equal_function_names_use_trace_file_not_summary_order():
    text = "=== FAILURES ===\n"
    for module, line in (("second", 4), ("first", 6)):
        text += f"___ test_same ___\ntests/test_{module}.py:{line}: AssertionError\n"
    text += "=== short test summary info ===\n"
    for module in ("first", "second"):
        text += f"FAILED tests/test_{module}.py::test_same\n"
    baseline = parse(text + "2 failed in 0.03s")
    assert baseline.failures["tests/test_first.py::test_same"] == (
        "AssertionError",
        "tests/test_first.py:6",
    )
    assert baseline.failures["tests/test_second.py::test_same"][1] == "tests/test_second.py:4"


@pytest.mark.cli_integration
def test_cli_reads_only_named_files_and_reports_text_or_json(tmp_path):
    old, new = tmp_path / "ids.txt", tmp_path / "log.txt"
    old.write_text(NODE, encoding="utf-16")
    new.write_text(SHORT, encoding="utf-8-sig")
    script = Path(__file__).resolve().parents[1] / "scripts/test_failures.py"
    command = [sys.executable, "-X", "utf8", str(script), str(old), str(new)]
    data = json.loads(subprocess.check_output([*command, "--json"], cwd=tmp_path))
    assert data["ids"] == [NODE] and data["comparison"]["remaining"] == [NODE]
    assert NODE in subprocess.check_output(command, cwd=tmp_path).decode()
