"""Only the owning Core restores interrupted historical jobs, before any idle admission."""

from pathlib import Path
from sqlite3 import Connection

import pytest

from aureus.common import AureusPaths, ManualClock, shutdown_logging
from aureus.core.runtime import open_core
from tests.core.test_runtime import IDENTITY, START


def _interrupted(conn: Connection) -> None:
    for key, state in (("ongoing", "running"), ("staging", "preparing")):
        conn.execute(
            """INSERT INTO memory_history_jobs
            (job_key,reference,mode,state,eligible,excluded,windows,created_at,updated_at)
            VALUES(?,?,'all',?,1,0,1,1,1)""",
            (key, key, state),
        )
        conn.execute(
            """INSERT INTO memory_history_windows
            (job_key,position,family,route,visibility,start_seq,end_seq,through_seq,
            refs,earlier,source_count)
            VALUES(?,0,'inbox','test','group',0,1,1,'[[1,"revision"]]','[]',1)""",
            (key,),
        )


@pytest.mark.asyncio
async def test_open_core_restores_paused_history(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "synthetic")
    paths.ensure_directories()
    paths.identity_file.write_text(IDENTITY, encoding="utf-8")
    paths.runtime_config_file.write_text("[qq]\nenabled = false\n", encoding="utf-8")
    clock = ManualClock(START)
    try:
        with open_core(paths, fake_organs=True, clock=clock, to_console=False) as core:
            assert core.memory is not None
            core.memory.run_queued_write("test.synthetic", _interrupted)
        with open_core(paths, fake_organs=True, clock=clock, to_console=False) as reopened:
            index = reopened.memory
            assert index
            [job] = index.history_jobs(lambda _: True)
            assert job.key == "ongoing" and job.state == "paused" and job.revision == 2
            assert await index.start_history("ongoing", 1, lambda _: True) == job
            assert not await index.ready_history(lambda _: True)
            with index.read_connection() as conn:
                assert not list(conn.execute("PRAGMA foreign_key_check"))
                assert not list(
                    conn.execute("SELECT 1 FROM memory_history_jobs WHERE state='preparing'")
                )
    finally:
        shutdown_logging()
