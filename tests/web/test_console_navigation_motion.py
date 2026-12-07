"""3.152 导航、品牌和二级弹层的真实浏览器交互。"""

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.browser_harness import Browser
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.settings_console_target import settings_console
from tests.web.test_console_browser import _console_browser, _console_service, _evaluate, _navigate
from tests.web.test_console_model_editor_appearance import click_element
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.fixture
def page(tmp_path: Path) -> Iterator[Browser]:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
        settings_console(service.origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "chrome", origin, 1440, 900) as browser,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        _navigate(browser, "/overview")
        _evaluate(browser, "await wait(() => heading('总览'), '总览就绪');")
        yield browser


def test_sidebar_brand_and_backdrop(page: Browser) -> None:
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=20, y=100)
    result = _evaluate(
        page,
        """
const nav = document.querySelector('.console-nav');
const mark = nav.querySelector('.shell-brand-link');
const label = nav.querySelector('.shell-brand .shell-label');
const backdrop = document.querySelector('.shell-backdrop');
const first = (node, property) => getComputedStyle(node)[property].split(', ')[0];
const token = name => getComputedStyle(nav).getPropertyValue(name).trim();
const normalize = document.createElement('span').style;
normalize.transitionDelay = token('--motion-nav-logo-delay');
normalize.transitionDuration = token('--motion-nav-logo-reveal');
normalize.transitionTimingFunction = token('--shell-ease');
const logo = {
  actual: [first(mark, 'transitionDelay'), first(mark, 'transitionDuration'),
    getComputedStyle(mark).transitionTimingFunction],
  expected: [normalize.transitionDelay, normalize.transitionDuration,
    normalize.transitionTimingFunction],
};
normalize.transitionDelay = token('--motion-nav-title-delay');
normalize.transitionDuration = token('--motion-nav-title-reveal');
const title = {
  actual: [first(label, 'transitionDelay'), ...new Set(getComputedStyle(label)
    .transitionDuration.split(', '))],
  expected: [normalize.transitionDelay, normalize.transitionDuration],
  initialFilter: getComputedStyle(label).filter,
};
// Opacity can round to 1 before the filter transition finishes.
await wait(() => {
  const style = getComputedStyle(label);
  return style.opacity === '1' && style.filter === 'blur(0px)';
}, '软件名渐显并清晰');
return {logo, title, entries:[...nav.querySelectorAll('.shell-label')].map(e=>e.textContent),
  backdrop:getComputedStyle(backdrop).backdropFilter,color:getComputedStyle(backdrop).backgroundColor,
  edge:getComputedStyle(nav,'::after').pointerEvents,filter:getComputedStyle(label).filter};
""",
    )
    assert isinstance(result, dict)
    assert not {"更多页面", "主题", "修改密码"}.intersection(result["entries"])
    assert result["logo"]["actual"] == result["logo"]["expected"]
    assert result["title"]["actual"] == result["title"]["expected"]
    assert result["title"]["initialFilter"] == "blur(5px)"
    assert result["filter"] == "blur(0px)"
    assert result["backdrop"] == "blur(2px)" and result["color"] == "rgba(0, 0, 0, 0)"
    assert result["edge"] == "none"
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=400, y=200)
    _evaluate(
        page,
        "await wait(() => getComputedStyle(document.querySelector('.shell-backdrop'))"
        ".backdropFilter "
        "=== 'blur(0px)', '背景复原');",
    )


def test_shutdown_dialog_closes_only_on_background(page: Browser) -> None:
    selector = '.console-nav button[aria-label="关闭程序"]'
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=20, y=100)
    _evaluate(
        page,
        "await wait(() => document.querySelector('.console-nav')"
        ".getBoundingClientRect().width === 224, '导航稳定');",
    )
    click_element(page, selector)
    _evaluate(page, "await wait(() => document.querySelector('dialog:modal'), '关机确认');")
    padding = _evaluate(
        page,
        """
const dialog = document.querySelector('.ui-confirm-dialog');
await Promise.all(dialog.getAnimations().map(animation => animation.finished));
const rect = dialog.getBoundingClientRect();
return {x:rect.left+8,y:rect.top+8};
""",
    )
    assert isinstance(padding, dict)
    for event in ("mousePressed", "mouseReleased"):
        page.command("Input.dispatchMouseEvent", type=event, **padding, button="left", clickCount=1)
    assert page.evaluate("!!document.querySelector('.ui-confirm-dialog:modal')")
    click_element(page, ".ui-confirm-dialog h2")
    assert page.evaluate("!!document.querySelector('.ui-confirm-dialog:modal')")
    page.command(
        "Input.dispatchMouseEvent", type="mousePressed", x=500, y=20, button="left", clickCount=1
    )
    page.command(
        "Input.dispatchMouseEvent", type="mouseReleased", x=500, y=20, button="left", clickCount=1
    )
    _evaluate(page, "await wait(() => !document.querySelector('dialog:modal'), '点击背景取消');")
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=20, y=100)
    _evaluate(
        page,
        "await wait(() => document.querySelector('.console-nav')"
        ".getBoundingClientRect().width === 224, '导航再次稳定');",
    )
    click_element(page, selector)
    _evaluate(page, "await wait(() => document.querySelector('dialog:modal'), '重新打开确认框');")


def test_route_top_down_blur_and_reduced_motion(page: Browser) -> None:
    result = _evaluate(
        page,
        """
const viewport = document.querySelector('.console-route-viewport');
const route = viewport.querySelector('.console-route');
const skeleton = viewport.querySelector('.console-route-skeleton');
await wait(() => !route.inert, '总览内容出现');
link('/timeline').click();
await wait(() => location.pathname === '/timeline' && route.hasAttribute('data-route-waiting'), '等待时间线就绪');
await wait(() => !route.hasAttribute('data-route-waiting'), '内容原位入场开始');
const skeletonHidden = skeleton.hidden;
const rootsStatic = [viewport, route].every(node => !node.getAnimations().length
  && getComputedStyle(node).filter === 'none' && getComputedStyle(node).maskImage === 'none');
const blurs = [...document.querySelectorAll('svg[data-aureus-route-blur] feGaussianBlur')];
const hasVerticalBlur = blurs.some(fe => fe.stdDeviationY.baseVal > fe.stdDeviationX.baseVal
  && fe.stdDeviationX.baseVal > 0);
const effects = route.getAnimations({subtree: true}).map(animation => animation.effect);
const moduleDelays = effects
  .filter(effect => /url\\(["']?#aureus-route-blur-\\d+-module-/.test(effect.getKeyframes()[0]?.filter ?? ''))
  .map(effect => effect.getTiming().delay);
const contentDelays = effects
  .filter(effect => /url\\(["']?#aureus-route-blur-\\d+-content-/.test(effect.getKeyframes()[0]?.filter ?? ''))
  .map(effect => effect.getTiming().delay);
await wait(() => !route.inert && !document.querySelector('svg[data-aureus-route-blur]'),
  '动画结束后恢复交互并清理滤镜');
return {
  skeletonHidden,
  rootsStatic,
  hasVerticalBlur,
  moduleCount: moduleDelays.length,
  contentCount: contentDelays.length,
  minModuleDelay: Math.min(...moduleDelays),
  minContentDelay: Math.min(...contentDelays),
  contentWaveCount: new Set(contentDelays).size,
};
""",
    )
    assert isinstance(result, dict)
    assert result["skeletonHidden"]
    assert result["rootsStatic"]
    assert result["hasVerticalBlur"], result
    assert result["moduleCount"] > 0
    assert result["contentCount"] > 0
    assert result["minModuleDelay"] < result["minContentDelay"]
    assert result["contentWaveCount"] > 1
    page.command(
        "Emulation.setEmulatedMedia",
        features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
    )
    result = _evaluate(
        page,
        """
const viewport = document.querySelector('.console-route-viewport');
const route = viewport.querySelector('.console-route');
link('/overview').click();
await wait(() => location.pathname === '/overview' && heading('总览') && !route.inert, '总览出现');
return {
  animations: viewport.getAnimations({subtree: true}).length,
  blurPools: document.querySelectorAll('svg[data-aureus-route-blur]').length,
};
""",
    )
    assert result == {"animations": 0, "blurPools": 0}


def test_brand_partial_reveal_and_quick_hover_reset(page: Browser) -> None:
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=20, y=100)
    _evaluate(page, "await sleep(100);")
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=500, y=100)
    _evaluate(
        page,
        """
await wait(() => document.querySelector('.console-nav').getBoundingClientRect().width === 56,
  '快速移出收起');
await wait(() => getComputedStyle(document.querySelector('.shell-brand .shell-label'))
  .opacity === '0',
  '文字复位');
""",
    )
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=20, y=100)
    result = _evaluate(
        page,
        """
const label = document.querySelector('.shell-brand .shell-label');
await wait(() => Number(getComputedStyle(label).opacity) > .05, '文字开始淡入');
const style = getComputedStyle(label);
return {opacity:Number(style.opacity),filter:style.filter,transform:style.transform};
""",
    )
    assert isinstance(result, dict)
    assert 0 < result["opacity"] < 1
    assert result["filter"] not in {"none", "blur(0px)", "blur(5px)"}
    assert result["transform"] != "none"


@pytest.mark.parametrize("width,height,theme", [(1280, 800, "light"), (375, 812, "dark")])
def test_platform_gesture_and_settings_heading(
    tmp_path: Path, width: int, height: int, theme: str
) -> None:
    from tests.web.test_console_browser import _form, _wait_head
    from tests.web.test_inbox_candidate_browser import app_fixture, open_settings

    with (
        app_fixture(tmp_path) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, width, height) as browser,
    ):
        _navigate(browser, "/inbox")
        _form(browser, GOOD)
        _wait_head(browser, "平台桌面")
        _evaluate(
            browser,
            "await wait(() => document.querySelector('[aria-label=\"进入 QQ 会话\"]'), 'QQ 图标');",
        )
        assert not browser.evaluate(
            "!!document.querySelector('.inbox-settings-button') || "
            "[...document.querySelectorAll('button')].some(b=>"
            "b.textContent.trim()==='打开 QQ 设置')"
        )
        open_settings(browser, width)
        _navigate(browser, "/config")
        _wait_head(browser, "设置")
        browser.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
        assert (
            browser.evaluate(
                "getComputedStyle(document.querySelector('.full-config-head-row')).backgroundColor"
            )
            == "rgba(0, 0, 0, 0)"
        )


def test_organ_name_in_flow_and_drawer(tmp_path: Path) -> None:
    from tests.web.test_console_browser import _form
    from tests.web.test_console_organs_candidate import _service

    with (
        _service(tmp_path, None) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        _navigate(browser, "/organs")
        _form(browser, GOOD)
        name = _evaluate(
            browser,
            """
const node = await wait(() => document.querySelector('button[data-organ=replyer]'), '回复器节点');
node.click();
const drawer = await wait(() => document.querySelector('dialog.organ-dialog:modal'), '器官详情');
return [node.getAttribute('aria-label'), drawer.querySelector('h2').textContent.trim()];
""",
        )
        assert name == ["REPLYER", "REPLYER"]


def test_learning_alert_dialog_backdrop_cancels(tmp_path: Path) -> None:
    """用原工作台组件和真实 Radix 弹层验证取消状态回传。"""
    import os
    import subprocess
    from contextlib import suppress

    root = Path(__file__).resolve().parents[2] / "frontend" / "maibot-learning"
    program = """
import { createServer } from 'vite';
import { fileURLToPath } from 'node:url';
const entry = `import React from 'react';
import {createRoot} from 'react-dom/client';
import {AlertDialog,AlertDialogTrigger,AlertDialogContent,AlertDialogTitle,
 AlertDialogDescription,AlertDialogCancel} from '/src/components/ui/alert-dialog';
function App(){const [open,setOpen]=React.useState(false);return <AlertDialog open={open}
 onOpenChange={setOpen}><AlertDialogTrigger>打开确认</AlertDialogTrigger><AlertDialogContent
 style={{position:'fixed',left:300,top:200,width:400,padding:30,background:'white',zIndex:20}}>
 <AlertDialogTitle>合成确认</AlertDialogTitle><AlertDialogDescription>合成资料</AlertDialogDescription>
 <AlertDialogCancel>取消</AlertDialogCancel></AlertDialogContent></AlertDialog>}
createRoot(document.getElementById('root')).render(<App/>);`;
const server = await createServer({root:process.cwd(),configFile:false,base:'/',
 resolve:{alias:{'@':process.cwd()+'/src'}},esbuild:{jsx:'automatic'},cacheDir:process.env.ALERT_CACHE,
 plugins:[{name:'synthetic-alert-page',configureServer(server){server.middlewares.use('/synthetic-alert.html',
 (req,res)=>{res.setHeader('Content-Type','text/html');res.end(`<html><head><style>
 [data-state][aria-hidden=true]{position:fixed;inset:0;background:#aaa;z-index:10}
 </style></head><body><div id="root"></div><script type="module" src="/@vite/client"></script>
 <script type="module" src="/src/__alert_fixture.tsx"></script></body></html>`)})},
 resolveId(id){if(id.endsWith('__alert_fixture.tsx'))
   return process.cwd()+'/src/__alert_fixture.tsx'},
 load(id){if(id.endsWith('/src/__alert_fixture.tsx'))return entry}}],
 server:{host:'127.0.0.1',port:Number(process.env.ALERT_PORT),strictPort:false}});
await server.listen();console.log('ALERT_ORIGIN='+server.resolvedUrls.local[0]);
process.stdin.once('data',async()=>{await server.close();process.exit(0)});
"""
    process = subprocess.Popen(
        ["node", "--input-type=module", "-e", program],
        cwd=root,
        env={**os.environ, "ALERT_CACHE": str(tmp_path / "vite-cache"), "ALERT_PORT": "5173"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    try:
        assert process.stdout is not None
        startup_output: list[str] = []
        while True:
            line = process.stdout.readline()
            assert line, "合成学习弹层服务启动失败\n" + "".join(startup_output)
            if line.startswith("ALERT_ORIGIN="):
                origin = line.partition("=")[2].strip().rstrip("/")
                break
            startup_output.append(line)
        with _console_browser(tmp_path / "browser", origin, 1280, 800) as browser:
            _navigate(browser, "/synthetic-alert.html")
            _evaluate(
                browser,
                "(await wait(() => button('打开确认'), '合成入口')).click();"
                " await wait(() => document.querySelector('[role=alertdialog]'), '确认弹层');",
            )
            click_element(browser, "[role=alertdialog] h2")
            assert browser.evaluate("!!document.querySelector('[role=alertdialog]')")
            for event in ("mousePressed", "mouseReleased"):
                browser.command(
                    "Input.dispatchMouseEvent", type=event, x=20, y=20, button="left", clickCount=1
                )
            _evaluate(
                browser,
                "await wait(() => !document.querySelector('[role=alertdialog]'), '遮罩取消');",
            )
            _evaluate(
                browser,
                "await wait(() => document.activeElement.textContent === '打开确认', "
                "'焦点返回入口');",
            )
    finally:
        if process.poll() is None:
            assert process.stdin is not None
            with suppress(OSError):
                process.stdin.write("\n")
                process.stdin.flush()
            process.wait(timeout=10)
