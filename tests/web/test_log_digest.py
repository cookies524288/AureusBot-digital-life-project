"""用合成日志检验轮转、物理读取上限、错误隔离和隐私投影。"""

from pathlib import Path

from aureus.web.log_digest import MAX_BYTES, MAX_LINES, read_recent_problems


def line(text: str, severity: str = "WARNING") -> str:
    return (
        "2026-11-19 11:53:20.123 +0000 | "
        + severity.ljust(8)
        + " | aureus.channels.qq:send:90 | "
        + text
        + "\n"
    )


def test_digest_does_not_return_originals_and_groups_templates(tmp_path: Path) -> None:
    (tmp_path / "aureus.log").write_text(
        line("connection to https://fake.invalid/private/1")
        + line("connection to https://other.invalid/private/2")
        + line("private ignored", "INFO")
        + "traceback\n"
        + line("partial").rstrip(),
        encoding="utf-8",
    )
    problems, readable, truncated = read_recent_problems(tmp_path)
    assert readable and not truncated and len(problems) == 2
    first, second = problems
    assert first.key == second.key and first.title == "连接异常"
    assert first.module == "aureus.channels.qq" and first.function == "send"
    assert "private" not in repr(problems) and "invalid" not in repr(problems)


def test_digest_respects_shared_byte_and_line_caps_and_rotations(tmp_path: Path) -> None:
    active = tmp_path / "aureus.log"
    active.write_text(
        line("timeout") + "x" * MAX_BYTES + "\n" + line("connection"), encoding="utf-8"
    )
    (tmp_path / "aureus.2026-11-19.log").write_text(line("unauthorized"), encoding="utf-8")
    problems, readable, truncated = read_recent_problems(tmp_path)
    assert readable and truncated and [problem.title for problem in problems] == ["连接异常"]
    active.write_text(line("connection") + line("info", "INFO") * (MAX_LINES - 1), encoding="utf-8")
    problems, _, truncated = read_recent_problems(tmp_path)
    assert truncated and [problem.title for problem in problems] == ["连接异常"]
    active.write_text("", encoding="utf-8")
    problems, _, _ = read_recent_problems(tmp_path)
    assert [problem.title for problem in problems] == ["认证失败"]


def test_absent_or_damaged_log_has_no_readable_records(tmp_path: Path) -> None:
    assert read_recent_problems(tmp_path / "missing") == ([], False, False)
    (tmp_path / "aureus.log").write_bytes(b"bad\xff line\n")
    assert read_recent_problems(tmp_path) == ([], False, False)
