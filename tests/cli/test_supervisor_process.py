"""用实际 C# 监管循环和合成子进程验证连续崩溃与恢复（D205）。"""

import os
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit

import httpx
import pytest

from tests.cli.test_launcher_page import Page

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="启动器使用 Windows .NET Framework"),
    pytest.mark.cli_integration,
]

ROOT = Path(__file__).resolve().parents[2]


def compile_fixture(
    root: Path, *, fixture_source: Path | None = None, child_main: str = "SupervisorChild"
) -> Path:
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    fixture = fixture_source or Path(__file__).with_name("supervisor_process_fixture.cs")
    scripts = ROOT / "scripts"
    launcher = root / "AureusSupervisorFixture.exe"
    child = root / ".venv/Scripts/pythonw.exe"
    child.parent.mkdir(parents=True)

    shared = [
        str(compiler),
        "/nologo",
        "/target:winexe",
        "/codepage:65001",
        "/reference:System.Drawing.dll",
        "/reference:System.Windows.Forms.dll",
        "/reference:System.Web.Extensions.dll",
    ]
    icon = ROOT / "assets/logo/aureus-rounded.ico"
    shell = ROOT / "aureus/web/static/startup-shell.html"
    for arguments in (
        [f"/out:{child}", f"/main:{child_main}", str(fixture)],
        [
            f"/out:{launcher}",
            "/main:WindowsLauncher",
            "/reference:System.Management.dll",
            f"/resource:{icon},Aureus.Tray.ico",
            f"/resource:{shell},Aureus.Startup.html",
            str(fixture),
            str(Path(__file__).with_name("desktop_window_fixture.cs")),
            str(scripts / "LauncherWindow.cs"),
            *(
                str(scripts / f"{name}.cs")
                for name in (
                    "WindowsLauncher",
                    "LauncherControl",
                    "LauncherPage",
                    "SupervisorPolicy",
                )
            ),
        ],
    ):
        result = subprocess.run(
            [*shared, *arguments],
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert result.returncode == 0, (result.stdout + result.stderr).decode(errors="replace")
    return launcher


def test_attached_desktop_handles_second_launch_until_owner_exits(tmp_path: Path) -> None:
    launcher = compile_fixture(tmp_path)
    owner = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdin.read()"],
        stdin=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    (tmp_path / "fixture-owner.txt").write_text(str(owner.pid), encoding="utf-8")
    process = subprocess.Popen(
        [str(launcher)], cwd=tmp_path, creationflags=subprocess.CREATE_NO_WINDOW
    )
    try:
        visits = tmp_path / "fixture-navigations.txt"
        openings = tmp_path / "fixture-openings.txt"
        deadline = monotonic() + 10
        while not visits.exists():
            assert process.poll() is None and monotonic() < deadline
            sleep(0.025)
        subprocess.run(
            [str(launcher)],
            cwd=tmp_path,
            timeout=10,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        while len(openings.read_text().splitlines()) < 2:
            assert process.poll() is None and monotonic() < deadline
            sleep(0.025)
        assert visits.read_text().splitlines() == ["http://127.0.0.1:38415/"]
        assert not (tmp_path / "fixture-error.txt").exists()
        assert owner.stdin
        owner.stdin.close()
        assert owner.wait(timeout=5) == 0
        assert process.wait(timeout=5) == 0
    finally:
        for child in (process, owner):
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)


def test_launcher_stops_after_five_crashes_and_retry_recovers(tmp_path: Path) -> None:
    launcher = compile_fixture(tmp_path)
    process = subprocess.Popen(
        [str(launcher), "--fake"], cwd=tmp_path, creationflags=subprocess.CREATE_NO_WINDOW
    )
    status_path = tmp_path / "fixture-status-url.txt"
    openings = tmp_path / "fixture-openings.txt"
    error_path = tmp_path / "fixture-error.txt"

    def url() -> str:
        assert not error_path.exists(), error_path.read_text(encoding="utf-8")
        assert process.poll() is None
        value = status_path.read_text(encoding="utf-8") if status_path.exists() else ""
        parsed = urlsplit(value)
        if (
            parsed.scheme == "http"
            and parsed.hostname == "127.0.0.1"
            and parsed.path.startswith("/start/")
        ):
            return value
        return ""

    try:
        with httpx.Client(trust_env=False, timeout=2) as client:

            def page_in(mode: str, needle: str = "") -> Page:
                deadline = monotonic() + 15
                while monotonic() < deadline:
                    if address := url():
                        response = client.get(address)
                        response.raise_for_status()
                        page = Page(response.text)
                        if ("main", {"class": mode}) in page.elements and needle in "".join(
                            page.text
                        ):
                            return page
                    sleep(0.025)
                pytest.fail(f"启动器未进入预期状态：{mode} {needle}")

            def release(generation: int) -> float:
                deadline = monotonic() + 15
                while monotonic() < deadline:
                    if (address := url()) and client.get(address + "?state").text.startswith(
                        "ready\nhttp://127.0.0.1:"
                    ):
                        assert (
                            client.get(address + "?state").text == "ready\nhttp://127.0.0.1:12345/"
                        )
                        break
                    sleep(0.025)
                else:
                    pytest.fail("启动器未进入就绪状态")
                args = (tmp_path / f"child-{generation}.started").read_text().split()
                expected = [
                    "-m",
                    "aureus.cli.host",
                    "--tray",
                    "--owner-pid",
                    str(process.pid),
                    "--fake",
                ]
                assert args == expected + (["--restarted"] if generation > 1 else [])
                released = monotonic()
                (tmp_path / f"child-{generation}.exit").touch()
                return released

            def reopen_during_countdown(generation: int) -> None:
                address = url()
                assert openings.read_text(encoding="utf-8").splitlines() == [address]
                activation = subprocess.run(
                    [str(launcher), "--fake"],
                    cwd=tmp_path,
                    timeout=5,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                assert activation.returncode == 0
                deadline = monotonic() + 2
                while openings.read_text(encoding="utf-8").splitlines() == [address]:
                    assert monotonic() < deadline, "二次打开收到回执但未打开状态页"
                    sleep(0.025)
                assert openings.read_text(encoding="utf-8").splitlines() == [address, address]
                page_in("waiting", f"SyntheticFault{generation}")
                assert not (tmp_path / f"child-{generation + 1}.started").exists()

            released = release(1)
            for generation, delay in enumerate((1, 2, 4, 8), start=1):
                page = page_in("waiting", f"SyntheticFault{generation}")
                details = "".join(page.text)
                assert f"{delay} 秒后自动重启" in details
                assert "fixture.py:42" in details and "supervisor-test" in details
                assert "synthetic.log" in details
                if delay == 8:
                    reopen_during_countdown(generation)
                restarted = release(generation + 1)
                assert restarted - released >= delay
                released = restarted

            page = page_in("crashloop", "SyntheticFault5")
            assert "连续崩溃，已停止自动重启" in "".join(page.text)
            deadline = monotonic() + 17
            while monotonic() < deadline:
                page_in("crashloop", "SyntheticFault5")
                assert not (tmp_path / "child-6.started").exists()
                sleep(0.25)
            [retry] = [
                attrs["href"]
                for tag, attrs in page.elements
                if tag == "a" and "/action/retry/" in (attrs.get("href") or "")
            ]
            assert retry
            retry_url = urlsplit(retry)
            assert retry_url.scheme == "http" and retry_url.netloc == urlsplit(url()).netloc
            assert client.get(retry).status_code == 303

            release(6)
            page = page_in("waiting", "SyntheticFault6")
            assert "1 秒后自动重启" in "".join(page.text)
            release(7)
            assert process.wait(timeout=10) == 0
            assert len(list(tmp_path.glob("child-*.started"))) == 7
            original, reopened = openings.read_text(encoding="utf-8").splitlines()
            assert original == reopened
            visits = (tmp_path / "fixture-navigations.txt").read_text().splitlines()
            assert visits == ["http://127.0.0.1:12345/", "status", "status"] * 6 + [
                "http://127.0.0.1:12345/"
            ]
            assert not error_path.exists()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
