"""状态接口和首页提示：上次异常退出的摘要、确认，以及页面脚本行为。"""

from datetime import UTC, datetime
from pathlib import Path

from aureus.common import AureusPaths, ManualClock
from aureus.core.crash_report import crash_summary_path, write_crash_summary
from tests.web.config_rig import ConfigRig
from tests.web.test_page_script import run_page_script

NOW = datetime(2026, 11, 29, 3, 4, 5, tzinfo=UTC)


class SyntheticError(RuntimeError):
    """测试用异常；消息里放合成的聊天内容，确认接口不返回它。"""


def synthetic_exception() -> SyntheticError:
    try:
        try:
            raise LookupError("内层合成聊天 用户ID=987654")
        except LookupError as inner:
            raise SyntheticError("外层聊天正文 你好") from inner
    except SyntheticError as error:
        return error


def make_rig(tmp_path: Path) -> ConfigRig:
    summary_path = crash_summary_path(AureusPaths(tmp_path).log_dir)
    return ConfigRig(tmp_path, crash_summary_path=summary_path)


def write_summary(rig: ConfigRig) -> Path:
    path = crash_summary_path(rig.paths.log_dir)
    write_crash_summary(
        path,
        clock=ManualClock(NOW),
        exception=synthetic_exception(),
        task_name="aureus-heartbeat",
        log_file=rig.paths.log_dir / "aureus.log",
    )
    return path


def test_status_reports_last_crash(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    try:
        write_summary(rig)
        rig.log_in()

        response = rig.client.get("/api/status")

        assert response.status_code == 200
        crash = response.json()["last_crash"]
        assert crash["time"] == NOW.isoformat()
        assert crash["exception_type"] == "SyntheticError"
        assert crash["location"].startswith("test_status_last_crash.py:")
        assert crash["task_name"] == "aureus-heartbeat"
        assert crash["log_file"] == str(rig.paths.log_dir / "aureus.log")
        assert "聊天正文" not in str(crash) and "987654" not in str(crash)
    finally:
        rig.close()


def test_ack_last_crash(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    try:
        path = write_summary(rig)
        origin = {"Origin": "http://testserver"}

        assert rig.client.post("/api/crash/ack", headers=origin).status_code == 401
        rig.log_in()
        assert rig.client.post("/api/crash/ack").status_code == 403
        assert rig.client.post("/api/crash/ack", headers=origin).status_code == 200

        assert not path.exists()
        assert (rig.paths.log_dir / "last-crash.acknowledged.json").exists()
        assert "last_crash" not in rig.client.get("/api/status").json()
    finally:
        rig.close()


def test_home_shows_last_crash_and_acknowledges() -> None:
    html = (Path(__file__).resolve().parents[2] / "aureus/web/static/index.html").read_text(
        encoding="utf-8"
    )
    assert 'id="ov-last-crash"' in html
    run_page_script(
        r"""
        let acknowledged = 0;
        api = async (path, method) => {
          assert.equal(path, '/api/crash/ack');
          assert.equal(method, 'POST');
          acknowledged++;
          return {ok:true, status:200, data:{ok:true}};
        };
        showLastCrash({
          time:'2026-11-29T03:04:05Z', exception_type:'SyntheticError',
          location:'crash.py:1', task_name:'aureus-web', log_file:'C:/logs/aureus.log',
        });
        const box = $('ov-last-crash');
        assert.equal(box.classList.contains('hidden'), false);
        assert.match(box.children[0].textContent, /SyntheticError/);
        assert.match(box.children[0].textContent, /已自动重启/);
        assert.equal(box.children[1].attributes.href, '#monitor/logs');
        await box.children[2].listeners.click[0]();
        assert.equal(acknowledged, 1);
        assert.equal(box.classList.contains('hidden'), true);
        showLastCrash(null);
        assert.equal(box.children.length, 0);
        """
    )
