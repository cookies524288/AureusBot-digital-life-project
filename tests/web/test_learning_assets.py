"""学习页由主控制台提供，旧工作台静态资源已经退役。"""

from pathlib import Path

from tests.web.config_rig import ConfigRig


def test_learning_uses_console_shell(tmp_path: Path) -> None:
    rig = ConfigRig(tmp_path)
    try:
        shell = rig.client.get("/overview")
        page = rig.client.get("/learning?tab=expression")
        assert shell.status_code == page.status_code == 200
        assert shell.content == page.content
        assert b"/console/assets/" in page.content
    finally:
        rig.close()


def test_old_learning_assets_are_gone_before_and_after_login(tmp_path: Path) -> None:
    paths = (
        "/learning-workbench/",
        "/learning-workbench/index.html",
        "/learning-workbench/workbench.js",
        "/learning-workbench/workbench.css",
        "/learning-workbench/assets/KaTeX_AMS-Regular-BQhdFMY1.woff2",
    )
    rig = ConfigRig(tmp_path)
    try:
        for path in paths:
            assert rig.client.get(path).status_code == 404, path
        rig.log_in()
        for path in paths:
            assert rig.client.get(path).status_code == 404, path
    finally:
        rig.close()
