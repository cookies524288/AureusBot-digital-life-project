import logging
import textwrap
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import AureusPaths, ManualClock
from aureus.common.logging_setup import LOG_FILE_NAME
from aureus.core.runtime import open_core


def test_migrations_keep_existing_application_loggers_enabled(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_text(
        textwrap.dedent(
            """\
            [facts]
            name = "测试助手"
            birthday = "2008-01-01"

            [user]
            name = "测试用户"

            [persona]
            immutable = "仅用于迁移日志回归测试。"
            """
        ),
        encoding="utf-8",
    )
    application_logger = logging.getLogger("aureus.heartbeat.main_loop")
    monkeypatch.setattr(application_logger, "disabled", False)

    with open_core(
        paths,
        fake_organs=True,
        clock=ManualClock(datetime(2026, 11, 17, 8, 0, tzinfo=UTC)),
        to_console=False,
    ):
        assert not application_logger.disabled
        caplog.set_level(logging.ERROR, logger=application_logger.name)
        root_logger = logging.getLogger()
        root_logger.addHandler(caplog.handler)
        try:
            application_logger.error("合成迁移日志诊断")
        finally:
            root_logger.removeHandler(caplog.handler)

    assert any(
        record.name == application_logger.name and record.message == "合成迁移日志诊断"
        for record in caplog.records
    )


def _write_identity(paths: AureusPaths) -> None:
    paths.ensure_directories()
    paths.identity_file.write_text(
        textwrap.dedent(
            """\
            [facts]
            name = "测试助手"
            birthday = "2008-01-01"

            [user]
            name = "测试用户"

            [persona]
            immutable = "仅用于迁移日志测试。"
            """
        ),
        encoding="utf-8",
    )


def test_migration_logs_are_structured_and_include_duration(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    _write_identity(paths)
    with open_core(
        paths,
        fake_organs=True,
        clock=ManualClock(datetime(2026, 11, 17, 8, 0, tzinfo=UTC)),
        to_console=False,
    ):
        pass
    text = (paths.log_dir / LOG_FILE_NAME).read_text(encoding="utf-8")
    assert "迁移开始 role=worker" in text
    assert "迁移完成 role=worker" in text
    assert "elapsed_ms=" in text
    assert "schema_version=" in text


def test_migration_failure_log_has_error_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")

    def fail(*_args, **_kwargs) -> None:
        raise RuntimeError("合成迁移失败")

    monkeypatch.setattr("aureus.core.migrations.prepare_database", fail)
    with (
        pytest.raises(RuntimeError, match="合成迁移失败"),
        open_core(
            paths,
            fake_organs=True,
            clock=ManualClock(datetime(2026, 11, 17, 8, 0, tzinfo=UTC)),
            to_console=False,
        ),
    ):
        pass
    text = (paths.log_dir / LOG_FILE_NAME).read_text(encoding="utf-8")
    assert "迁移失败 role=worker" in text
    assert "elapsed_ms=" in text
    assert "error_type=RuntimeError" in text
    assert "合成迁移失败" not in text
