"""Bounded source-only geometry matrix for memory home and transfer."""

import base64
import json
import os
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

import httpx
import pytest

from aureus.memory import MemoryEntry
from aureus.web import server as web_server
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_console_memory_text_candidate import _seed
from tests.web.test_timeline_api import GOOD

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
REFERENCE = "dc224ded"


@contextmanager
def source_console(api_origin: str, output: Path) -> Iterator[str]:
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    program = """
import {createServer} from 'vite';
const server=await createServer({configFile:false,root:process.env.ROOT,cacheDir:process.env.CACHE,
  esbuild:{jsx:'automatic'},server:{host:'127.0.0.1',port:Number(process.env.PORT),strictPort:true,
  proxy:Object.fromEntries(['/api','/legacy','/assets'].map(path=>[path,{target:process.env.API,ws:true}]))}});
await server.listen();console.log('SOURCE='+server.resolvedUrls.local[0]);
process.stdin.once('data',async()=>{await server.close();process.exit(0)});
"""
    process = subprocess.Popen(
        ["node", "--input-type=module", "-e", program],
        cwd=FRONTEND,
        env={
            **os.environ,
            "ROOT": str(FRONTEND),
            "CACHE": str(output / "vite-cache"),
            "PORT": str(port),
            "API": api_origin,
        },
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    try:
        assert process.stdout is not None
        line = process.stdout.readline()
        assert line.startswith("SOURCE="), line
        yield line.partition("=")[2].strip().rstrip("/")
    finally:
        if process.poll() is None:
            assert process.stdin is not None
            try:
                process.stdin.write("\n")
                process.stdin.flush()
                process.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                process.terminate()
                process.wait(timeout=5)
        for stream in (process.stdin, process.stdout):
            if stream is not None:
                with suppress(OSError):
                    stream.close()


def pin_legacy(monkeypatch: pytest.MonkeyPatch, output: Path) -> None:
    reference_dir = output / "reference"
    reference_dir.mkdir()
    root = Path(__file__).resolve().parents[2]
    html = subprocess.run(
        ["git", "show", f"{REFERENCE}:aureus/web/static/index.html"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    (reference_dir / "index.html").write_text(html, encoding="utf-8")
    for name in (
        "resource-management.js",
        "memory-graph.js",
        "memory-flow-transfer.js",
        "memory-bundles.js",
        "organ-graph.js",
        "inbox-retention.js",
        "timeline-live.js",
        "organ-tile.png",
        "ark-pixel.woff2",
        "aureus.ico",
    ):
        content = subprocess.run(
            ["git", "show", f"{REFERENCE}:aureus/web/static/{name}"],
            cwd=root,
            check=True,
            capture_output=True,
        ).stdout
        (reference_dir / name).write_bytes(content)
    monkeypatch.setattr(web_server, "INDEX_PAGE", reference_dir / "index.html")
    monkeypatch.setattr(web_server, "register_console_assets", lambda *_args, **_kwargs: None)


@pytest.mark.parametrize(
    ("width", "height", "theme"),
    [
        (1280, 800, "light"),
        (1280, 800, "dark"),
        (390, 844, "light"),
        (390, 844, "dark"),
    ],
)
def test_memory_home_transfer_geometry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, width: int, height: int, theme: str
) -> None:
    pin_legacy(monkeypatch, tmp_path)
    evidence = tmp_path / f"geometry-{width}-{theme}.json"
    with (
        _picture_service(tmp_path, None) as service,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        _seed(service)
        service.memory.index_more(20, lambda record: MemoryEntry("合成角色", record.content))
        assert client.post("/api/login", json={"password": GOOD}).is_success
        with (
            source_console(service.origin, tmp_path) as origin,
            _console_browser(tmp_path / "chrome", origin, width, height) as browser,
        ):
            browser.command(
                "Network.setCookie",
                url=origin,
                name=SESSION_COOKIE,
                value=client.cookies[SESSION_COOKIE],
            )
            browser.command(
                "Page.addScriptToEvaluateOnNewDocument",
                source=f"localStorage.setItem('aureus-theme',{json.dumps(theme)});",
            )
            _navigate(browser, "/legacy#memory", location="/legacy")
            _evaluate(
                browser,
                "await wait(()=>document.querySelector('#page-memory.active'),'legacy home');"
                "await wait(()=>document.querySelector('#memory-query-text .memory-card'),"
                "'legacy card');",
            )
            legacy_home = _evaluate(
                browser,
                """
await document.fonts.ready;
await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
const rect=node=>{const r=node.getBoundingClientRect();return [r.x,r.y,r.width,r.height]};
const style=node=>{const s=getComputedStyle(node);return {font:s.font,fontSize:s.fontSize,
 lineHeight:s.lineHeight,padding:s.padding,minHeight:s.minHeight,height:s.height,boxSizing:s.boxSizing}};
const chain=node=>{const rows=[];let current=node;while(current&&rows.length<8){
  rows.push({name:current.tagName,id:current.id,cls:current.className,rect:rect(current)});
  current=current.parentElement;}return rows};
return {page:rect(document.querySelector('#page-memory>.page-head')),
 tabs:rect(document.querySelector('.memory-main-tabs')),
 list:rect(document.querySelector('#memory-query-text .resource-list')),
 first:rect(document.querySelector('#memory-query-text .memory-card')),
 actionButtonStyle:style(document.querySelector('#memory-selection button')),
 chain:chain(document.querySelector('#memory-query-text .resource-list')),
 before:[...document.querySelector('#memory-query-text').children].map(node=>({name:node.tagName,cls:node.className,rect:rect(node)})),
 toolbarChildren:[...document.querySelector('.memory-query-toolbar').children].map(node=>({name:node.tagName,cls:node.className,rect:rect(node)}))};
""",
            )
            _navigate(browser, "/memory")
            _evaluate(
                browser,
                "await wait(()=>heading('长期记忆') && "
                "document.querySelector('.console-text-list article'),'source home');",
            )
            source_home = _evaluate(
                browser,
                """
await document.fonts.ready;
await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
const rect=node=>{const r=node.getBoundingClientRect();return [r.x,r.y,r.width,r.height]};
const style=node=>{const s=getComputedStyle(node);return {font:s.font,fontSize:s.fontSize,
 lineHeight:s.lineHeight,padding:s.padding,minHeight:s.minHeight,height:s.height,boxSizing:s.boxSizing}};
const chain=node=>{const rows=[];let current=node;while(current&&rows.length<8){
  rows.push({name:current.tagName,id:current.id,cls:current.className,rect:rect(current)});
  current=current.parentElement;}return rows};
return {page:rect(document.querySelector('.console-memory-home>.console-page-header')),
 tabs:rect(document.querySelector('.console-memory-home-tabs')),
 list:rect(document.querySelector('.console-text-list')),
 first:rect(document.querySelector('.console-text-list article')),
 actionButtonStyle:style(document.querySelector('.console-text-controls[role=group] button')),
 chain:chain(document.querySelector('.console-text-list')),
 before:[...document.querySelector('.console-text-memory').children].map(node=>({name:node.tagName,cls:node.className,rect:rect(node)})),
 toolbarChildren:[...document.querySelector('.console-text-toolbar').children].map(node=>({name:node.tagName,cls:node.className,rect:rect(node)}))};
""",
            )
            home_delta = {
                key: [round(source_home[key][i] - legacy_home[key][i], 2) for i in range(4)]
                for key in ("page", "tabs", "list", "first")
            }
            home_result = {
                "width": width,
                "theme": theme,
                "legacy": legacy_home,
                "source": source_home,
                "delta": home_delta,
            }
            evidence.write_text(
                json.dumps({"home": home_result}, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (tmp_path / f"home-{width}-{theme}-source.png").write_bytes(
                base64.b64decode(browser.command("Page.captureScreenshot")["data"])
            )
            print(f"home {width}/{theme}: {json.dumps(home_result, ensure_ascii=False)}")

            _navigate(browser, "/legacy#memory", location="/legacy")
            _evaluate(
                browser,
                "await wait(()=>document.querySelector('#page-memory.active'),'legacy home');"
                "document.querySelector('[data-memory-tab=transfer]').click();"
                "await wait(()=>{const panel=document.querySelector('#memory-panel-transfer');"
                "return !panel.classList.contains('hidden') && "
                "panel.querySelector('.memory-transfer-card')},"
                "'legacy transfer');",
            )
            legacy_transfer = _evaluate(
                browser,
                """
await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
const rect=node=>{const r=node.getBoundingClientRect();return [r.x,r.y,r.width,r.height]};
return {heading:rect(document.querySelector('#memory-panel-transfer .memory-section-head h3')),
 grid:rect(document.querySelector('.memory-transfer-grid')),
 cards:[...document.querySelectorAll('.memory-transfer-card')].map(rect)};
""",
            )
            _navigate(browser, "/memory/transfer")
            _evaluate(
                browser,
                "await wait(()=>[...document.querySelectorAll('.console-transfer-heading h3')]"
                ".some(node=>node.innerText==='导入导出') && "
                "document.querySelector('.console-transfer-grid'),'source transfer');",
            )
            source_transfer = _evaluate(
                browser,
                """
await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
const rect=node=>{const r=node.getBoundingClientRect();return [r.x,r.y,r.width,r.height]};
return {heading:rect(document.querySelector('.console-transfer-heading h3')),
 grid:rect(document.querySelector('.console-transfer-grid')),
 cards:[...document.querySelectorAll('.console-transfer-card')].map(rect)};
""",
            )
            transfer_result = {
                "width": width,
                "theme": theme,
                "legacy": legacy_transfer,
                "source": source_transfer,
            }
            evidence.write_text(
                json.dumps(
                    {"home": home_result, "transfer": transfer_result}, ensure_ascii=False, indent=2
                ),
                encoding="utf-8",
            )
            (tmp_path / f"transfer-{width}-{theme}-source.png").write_bytes(
                base64.b64decode(browser.command("Page.captureScreenshot")["data"])
            )
            print(f"transfer {width}/{theme}: {json.dumps(transfer_result, ensure_ascii=False)}")
