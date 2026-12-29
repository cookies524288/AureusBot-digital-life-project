"""以隔离源码服务对照模型编辑器，不构建或改动静态发布文件。"""

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Thread
from time import monotonic
from typing import Any

import pytest

from tests.web.browser_harness import Browser
from tests.web.test_console_browser import (
    _BROWSER_PORTS,
    _console_browser,
    _evaluate,
    _navigate,
)
from tests.web.test_console_models_candidate import CONTROLS, models_service

pytestmark = pytest.mark.browser
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
DIAGNOSTIC_LIMIT = 4096


@contextmanager
def source_console(origin: str, output: Path) -> Iterator[str]:
    program = """
import {createServer} from 'vite';
// Vite must acquire and keep its own listener when other fixtures start concurrently.
const port = Number(process.env.MODEL_SOURCE_PORT_START);
const server = await createServer({configFile:false, root:process.env.MODEL_SOURCE_ROOT,
  cacheDir:process.env.MODEL_SOURCE_CACHE, esbuild:{jsx:'automatic'},
  server:{host:'127.0.0.1',port,strictPort:false,proxy:Object.fromEntries(
     ['/api','/assets','/ws'].map(path=>[path,{target:process.env.MODEL_API_ORIGIN,ws:true}]))}});
await server.listen();
if (server.httpServer.address().port >= Number(process.env.MODEL_SOURCE_PORT_STOP))
  throw Error('No available console test port in the browser range');
// Finish Vite's cold transforms before the browser measures the page's first read.
const client = server.environments.client;
await client.transformRequest('/src/main.tsx');
await client.waitForRequestsIdle();
await Promise.all(client.depsOptimizer.metadata.depInfoList.map(dep => dep.processing));
console.log('MODEL_SOURCE_ORIGIN=' + server.resolvedUrls.local[0]);
process.stdin.once('data',async()=>{await server.close();process.exit(0)});
"""
    process = subprocess.Popen(
        ["node", "--input-type=module", "-e", program],
        cwd=FRONTEND,
        env={
            **os.environ,
            "MODEL_SOURCE_ROOT": str(FRONTEND),
            "MODEL_SOURCE_CACHE": str(output / "vite-cache"),
            "MODEL_API_ORIGIN": origin,
            "MODEL_SOURCE_PORT_START": str(_BROWSER_PORTS.start),
            "MODEL_SOURCE_PORT_STOP": str(_BROWSER_PORTS.stop),
        },
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    diagnostics = ""
    assert process.stdout is not None and process.stdin is not None
    stream = process.stdout

    def drain_output() -> None:
        nonlocal diagnostics
        with stream:
            while chunk := stream.read(DIAGNOSTIC_LIMIT):
                diagnostics = (diagnostics + chunk)[-DIAGNOSTIC_LIMIT:]

    reader = Thread(target=drain_output, daemon=True)
    try:
        while line := stream.readline(DIAGNOSTIC_LIMIT):
            if line.startswith("MODEL_SOURCE_ORIGIN="):
                reader.start()
                yield line.partition("=")[2].strip().rstrip("/")
                break
            diagnostics = (diagnostics + line)[-DIAGNOSTIC_LIMIT:]
        else:
            code = process.wait(timeout=10)
            raise AssertionError(f"隔离源码服务启动失败（退出码 {code}）：{diagnostics}")
    finally:
        deadline = monotonic() + 10
        try:
            if process.poll() is None:
                try:
                    os.write(process.stdin.fileno(), b"\n")
                except OSError as error:
                    process.wait(timeout=10)
                    reader.join(timeout=max(0, deadline - monotonic()))
                    error.add_note(f"source exit={process.returncode}: {diagnostics}")
                    raise
                process.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            process.terminate()
            process.wait(timeout=5)
            raise
        finally:
            if reader.ident is None:
                stream.close()
            process.stdin.close()
        if reader.ident is not None:
            reader.join(timeout=max(0, deadline - monotonic()))
            if reader.is_alive():
                raise TimeoutError("隔离源码服务输出管道未关闭")
        if reader.ident is not None and process.returncode != 0:
            raise AssertionError(
                f"隔离源码服务异常退出（退出码 {process.returncode}）：{diagnostics}"
            )


def _simulate_source(monkeypatch: pytest.MonkeyPatch, program: str) -> None:
    popen = subprocess.Popen

    def launch(command: list[str], **options: Any) -> subprocess.Popen[str]:
        return popen([sys.executable, "-u", "-c", program], **options)

    monkeypatch.setattr(subprocess, "Popen", launch)


def test_source_console_drains_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _simulate_source(
        monkeypatch,
        "import pathlib, sys\n"
        "print('MODEL_SOURCE_ORIGIN=http://localhost/')\n"
        "print('x' * 2_000_000, file=sys.stderr)\n"
        "assert sys.stdin.readline() == '\\n'\n"
        f"pathlib.Path({str(tmp_path / 'closed')!r}).touch()",
    )
    with source_console("http://localhost", tmp_path) as origin:
        assert origin == "http://localhost"
    assert (tmp_path / "closed").exists()


@pytest.mark.parametrize("ready", [False, True])
def test_source_console_reports_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ready: bool
) -> None:
    _simulate_source(
        monkeypatch,
        ("print('MODEL_SOURCE_ORIGIN=http://localhost/')\ninput()\n" if ready else "")
        + "print('x' * 10000 + 'fixture-error')\nraise SystemExit(7)",
    )
    with (
        pytest.raises(AssertionError, match="fixture-error") as failure,
        source_console("http://localhost", tmp_path),
    ):
        assert ready
    assert "7" in str(failure.value)
    assert len(str(failure.value)) < 5000


def click_element(browser: Browser, selector: str) -> None:
    expression = (
        f"(() => {{const r=document.querySelector({json.dumps(selector)})?.getBoundingClientRect();"
        "return r && {x:r.x+r.width/2,y:r.y+r.height/2}})()"
    )
    point = browser.evaluate(expression)
    assert isinstance(point, dict)
    browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
    browser.command(
        "Input.dispatchMouseEvent", type="mousePressed", **point, button="left", clickCount=1
    )
    browser.command(
        "Input.dispatchMouseEvent", type="mouseReleased", **point, button="left", clickCount=1
    )


@pytest.mark.parametrize("default_enabled", [True, False])
def test_model_editor_preserves_enabled_on_save_readback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, default_enabled: bool
) -> None:
    """弹窗不编辑启用状态：已有值不变，新模型采用 API 提供的默认值。"""
    with models_service(tmp_path, None, monkeypatch) as (api_origin, rig, trace):
        rig.paths.models_config_file.write_text(
            '[[providers]]\nname="fixture-provider"\nprotocol="openai"\n'
            'base_url="https://fixture.invalid/v1"\n\n[[models]]\n'
            'name="fixture-row"\nprovider="fixture-provider"\nidentifier="manual-model"\n'
            "enabled=false\n",
            encoding="utf-8",
        )
        view_models = rig.service.view_models

        def view_with_default() -> dict:
            data = view_models()
            data["defaults"]["models"]["enabled"] = default_enabled
            return data

        monkeypatch.setattr(rig.service, "view_models", view_with_default)
        rig.log_in()
        with (
            source_console(api_origin, tmp_path) as origin,
            _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
        ):
            browser.command("Network.enable")
            cookie = rig.client.cookies.get("aureus_session")
            assert isinstance(cookie, str)
            browser.command("Network.setCookie", name="aureus_session", value=cookie, url=origin)
            _navigate(browser, "/models")
            _evaluate(
                browser,
                CONTROLS
                + """
await invoke('编辑');
await wait(dialog, '编辑停用模型');
change(field('模型标识符'), 'renamed-identifier');
""",
            )
            reads = trace.reads
            _evaluate(
                browser,
                CONTROLS
                + """
await press('保存模型');
await wait(() => !dialog() && text('模型已保存。'), '模型保存读回');
check(!document.querySelector('[aria-label="启用模型 fixture-row"]').checked, '读回停用状态');
""",
            )
            assert trace.reads > reads
            assert trace.writes == 1
            edited = rig.service.read_models()[1].models[0]
            assert (edited.identifier, edited.enabled) == ("renamed-identifier", False)

            _evaluate(
                browser,
                CONTROLS
                + """
await press('添加模型');
await wait(dialog, '新增模型');
change(field('模型名称'), 'fixture-new');
change(field('模型标识符'), 'new-identifier');
""",
            )
            reads = trace.reads
            _evaluate(
                browser,
                CONTROLS
                + f"""
await press('保存模型');
await wait(() => !dialog() && text('模型已添加。'), '新增模型保存读回');
check(document.querySelector(
  '[aria-label="启用模型 fixture-new"]').checked === {json.dumps(default_enabled)},
  '读回新增模型的启用默认值');
""",
            )
            assert trace.reads > reads
            assert trace.writes == 2
            saved = {model.name: model.enabled for model in rig.service.read_models()[1].models}
            assert saved == {"fixture-row": False, "fixture-new": default_enabled}
