"""正式内置包在 worker 宿主中调度公共词库更新。"""

from pathlib import Path
from threading import Event

from aureus.common import AureusPaths
from tests.plugins.helpers import make_host


def test_builtin_catalog_schedules_worker_check(tmp_path: Path) -> None:
    triggered = Event()
    host = make_host(AureusPaths(tmp_path))
    host.bind_catalog_refresh(triggered.set)
    try:
        host.start()
        assert triggered.wait(5)
        assert host.wait_until_settled()
        status = host.status_for("meme-wiki")
        assert status and status.state == "running"
        host.disable("meme-wiki")
        status = host.status_for("meme-wiki")
        assert status and status.state == "stopped"
    finally:
        host.close()
