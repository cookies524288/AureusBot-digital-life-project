import logging
import textwrap
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import AureusPaths, ManualClock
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
