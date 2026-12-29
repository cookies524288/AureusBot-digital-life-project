"""Exercise the actual Windows shell against a synthetic local console."""

import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise
from pathlib import Path
from threading import Thread

import pytest

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop adapter"),
    pytest.mark.cli_integration,
]

ROOT = Path(__file__).resolve().parents[2]
PAGE = b"""<!doctype html><script>
const states = [];
if (window.__AUREUS_DESKTOP__ === true) {
  chrome.webview.addEventListener('message', e => states.push(e.data));
  chrome.webview.postMessage('ready');
}
</script>"""


class ConsolePage(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE)


def test_desktop_window_and_origin_boundary(tmp_path: Path) -> None:
    launcher = tmp_path / "Aureus.exe"
    fixture = tmp_path / "DesktopWindowFixture.exe"
    sdk = tmp_path / "scripts/webview2"
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            ROOT / "scripts/build-launcher.ps1",
            launcher,
        ],
        check=True,
    )
    subprocess.run(
        [
            compiler,
            "/nologo",
            "/platform:x64",
            "/codepage:65001",
            f"/out:{fixture}",
            f"/win32manifest:{ROOT / 'scripts/WindowsLauncher.manifest'}",
            "/reference:System.Drawing.dll",
            "/reference:System.Windows.Forms.dll",
            f"/reference:{sdk}/Microsoft.Web.WebView2.Core.dll",
            f"/reference:{sdk}/Microsoft.Web.WebView2.WinForms.dll",
            Path(__file__).with_name("desktop_webview_fixture.cs"),
        ],
        check=True,
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), ConsolePage) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            subprocess.run(
                [fixture, launcher, f"http://127.0.0.1:{server.server_port}/"],
                cwd=tmp_path,
                env={
                    **os.environ,
                    "AUREUS_HOME": str(tmp_path / "home"),
                    "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": (
                        "--disable-background-networking --disable-component-update "
                        '--host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"'
                    ),
                },
                timeout=45,
                check=True,
                stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except subprocess.CalledProcessError as error:
            # 仅夹具自身抛出的断言含可公开的检查说明，其他异常只报告类型。
            for line, frame in pairwise(error.stderr.splitlines()):
                kind = line.partition(b":")[0]
                if re.fullmatch(rb"[\w.]+Exception", kind):
                    assertion = kind == b"System.InvalidOperationException"
                    local = b"DesktopWindowFixture." in frame
                    diagnosis = line if assertion and local else kind
                    error.add_note(diagnosis.decode("ascii", "replace"))
            raise
        finally:
            server.shutdown()
            thread.join()
    assert (tmp_path / "home/cache/webview2").is_dir()
