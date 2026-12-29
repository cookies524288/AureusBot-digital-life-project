"""host 静态外壳与启动/错误页；不启动真实核心。"""

import ast
from dataclasses import dataclass
from pathlib import Path

from fastapi.testclient import TestClient

from aureus.host.app import create_host_app
from aureus.host.supervisor import WorkerHealth

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class FakeSupervisor:
    health: WorkerHealth
    worker_url: str | None = None
    token: str = "synthetic-token"


def static_tree(tmp_path: Path) -> Path:
    root = tmp_path / "static"
    console = root / "console"
    assets = console / "assets"
    assets.mkdir(parents=True)
    (console / "index.html").write_text("<p>新壳</p>", encoding="utf-8")
    (assets / "index-ABCDEF12.js").write_text("export {}", encoding="utf-8")
    (root / "memory-graph.js").write_text("shared()", encoding="utf-8")
    (root / "ark-pixel.woff2").write_bytes(b"font")
    (root / "organ-tile.png").write_bytes(b"tile")
    (root / "aureus.ico").write_bytes(b"icon")
    workbench = root / "learning-workbench"
    workbench.mkdir()
    (workbench / "index.html").write_text("<p>学习台</p>", encoding="utf-8")
    return root


def test_host_static_and_legacy_redirect(tmp_path: Path) -> None:
    root = static_tree(tmp_path)
    app = create_host_app(
        FakeSupervisor(WorkerHealth("starting")),
        static_root=root,
        loading_refresh_seconds=1,
    )
    with TestClient(app) as client:
        loading = client.get("/")
        assert loading.status_code == 200
        assert "正在启动 Aureus" not in loading.text
        assert "数据库迁移完成后" not in loading.text
        assert "startup-shell" in loading.text
        theme = (ROOT / "aureus/web/static/startup-theme.html").read_text(encoding="utf-8")
        assert theme in loading.text.partition("</head>")[0]
        assert "55%" in loading.text and "aureus-startup-pending" in loading.text
        assert client.get("/api/health").json()["state"] == "starting"
        assert loading.headers["cache-control"] == "no-store"
        assert client.get("/overview").text == loading.text
        assert client.get("/api/status").status_code == 503

        legacy = client.get("/legacy", follow_redirects=False)
        assert legacy.status_code == 307
        assert legacy.headers["location"] == "/"
        assert legacy.headers["cache-control"] == "no-store"
        assert client.get("/assets/memory-graph.js").status_code == 404
        assert client.head("/assets/memory-graph.js").status_code == 404
        assert client.get("/assets/ark-pixel.woff2").content == b"font"
        assert client.get("/assets/organ-tile.png").content == b"tile"
        assert client.get("/assets/organ-graph.js").status_code == 404
        assert client.get("/favicon.ico").content == b"icon"
        assert client.get("/learning-workbench/index.html").status_code == 404

        asset = client.get("/console/assets/index-ABCDEF12.js")
        assert asset.status_code == 200
        assert asset.headers["cache-control"] == "private, max-age=31536000, immutable"

    ready = create_host_app(
        FakeSupervisor(WorkerHealth("ready", version="1.0")),
        static_root=root,
    )
    with TestClient(ready) as client:
        assert client.get("/").text == "<p>新壳</p>"
        assert client.get("/overview").text == "<p>新壳</p>"
        assert client.get("/learning?tab=expression").text == "<p>新壳</p>"
        assert client.get("/learning-workbench/index.html").status_code == 404

    failed = create_host_app(
        FakeSupervisor(WorkerHealth("failed", error="数据库迁移失败：合成 <错误>")),
        static_root=root,
    )
    with TestClient(failed) as client:
        page = client.get("/")
        assert "核心启动失败" in page.text
        assert "数据库迁移失败：合成 &lt;错误&gt;" in page.text
        assert 'http-equiv="refresh"' not in page.text


def test_worker_restarting_page_has_refresh(tmp_path: Path) -> None:
    root = static_tree(tmp_path)
    app = create_host_app(
        FakeSupervisor(WorkerHealth("restarting", error="核心异常退出，1 秒后重启。")),
        static_root=root,
        loading_refresh_seconds=2,
    )
    with TestClient(app) as client:
        page = client.get("/")
        assert "核心正在重启" in page.text
        assert 'http-equiv="refresh" content="2"' in page.text


def test_host_stays_available_while_worker_restarts(tmp_path: Path) -> None:
    root = static_tree(tmp_path)
    supervisor = FakeSupervisor(WorkerHealth("ready"))
    app = create_host_app(supervisor, static_root=root)
    with TestClient(app) as client:
        supervisor.health = WorkerHealth("restarting", error="1 秒后重启。")
        page = client.get("/")
        assert page.status_code == 200
        assert "核心正在重启" in page.text
        supervisor.health = WorkerHealth("ready", version="next")
        assert client.get("/").text == "<p>新壳</p>"


def test_scheduler_only_in_worker() -> None:
    forbidden = ("aureus.core", "aureus.background", "aureus.identity", "aureus.web.session")
    imports: set[str] = set()
    for source in (ROOT / "aureus" / "host").glob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)
    assert not any(
        name == prefix or name.startswith(prefix + ".") for name in imports for prefix in forbidden
    )
    assert "sqlite3" not in imports


def test_host_crash_job_cleanup() -> None:
    launcher = (ROOT / "scripts" / "WindowsLauncher.cs").read_text(encoding="utf-8")
    assert "-m aureus.cli.host --tray --owner-pid" in launcher
    assert "job.Assign(started)" in launcher
    assert "KillProcessTree(started)" in launcher
