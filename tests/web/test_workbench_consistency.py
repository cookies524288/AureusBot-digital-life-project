"""3.153 学习工作台图片、资源刷新和布局的真实浏览器合同。"""

import json
import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

import pytest

from tests.web.browser_harness import Browser
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate

pytestmark = pytest.mark.browser
ROOT = Path(__file__).resolve().parents[2] / "frontend" / "maibot-learning"


@contextmanager
def workbench_fixture(tmp_path: Path, entry: str, *, styled: bool = False) -> Iterator[Browser]:
    """将真实工作台组件装进临时入口，不构建或改动发布包。"""
    program = """
import {createServer} from 'vite';
import tailwindcss from '@tailwindcss/vite';
const entry = JSON.parse(process.env.WORKBENCH_ENTRY);
const styled = process.env.WORKBENCH_STYLED === 'true';
const server = await createServer({root:process.cwd(),configFile:false,base:'/',
 resolve:{alias:{'@':process.cwd()+'/src'}},esbuild:{jsx:'automatic'},
 cacheDir:process.env.WORKBENCH_CACHE,plugins:[...(styled ? [tailwindcss()] : []),
 {name:'workbench-fixture',
 configureServer(server){server.middlewares.use('/fixture.html',(req,res)=>{
 res.setHeader('Content-Type','text/html');
 res.end('<html><head><meta name="viewport" content="width=device-width,initial-scale=1">' +
 '</head><body><div id="root"></div>' +
 '<script type="module" src="/src/__audit_fixture.tsx"></script></body></html>')})},
 resolveId(id){if(id.endsWith('__audit_fixture.tsx'))
   return process.cwd()+'/src/__audit_fixture.tsx'},
 load(id){if(id.endsWith('/src/__audit_fixture.tsx')) return entry}}],
 server:{host:'127.0.0.1',port:0,strictPort:true}});
await server.listen();
// Prepare the synthetic entry and its dependency bundles before the browser starts.
const client = server.environments.client;
await client.transformRequest('/src/__audit_fixture.tsx');
await client.waitForRequestsIdle();
await Promise.all(client.depsOptimizer.metadata.depInfoList.map(dep => dep.processing));
console.log('WORKBENCH_ORIGIN='+server.resolvedUrls.local[0]);
process.stdin.once('data',async()=>{await server.close();process.exit(0)});
"""
    process = subprocess.Popen(
        ["node", "--input-type=module", "-e", program],
        cwd=ROOT,
        env={
            **os.environ,
            "WORKBENCH_CACHE": str(tmp_path / "vite"),
            "WORKBENCH_ENTRY": json.dumps(entry),
            "WORKBENCH_STYLED": str(styled).lower(),
        },
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    try:
        assert process.stdout is not None
        startup_output: list[str] = []
        for line in process.stdout:
            if line.startswith("WORKBENCH_ORIGIN="):
                origin = line.partition("=")[2].strip().rstrip("/")
                break
            startup_output.append(line)
        else:
            code = process.wait(timeout=10)
            raise AssertionError(
                f"Workbench fixture failed to start (exit {code}): {''.join(startup_output)}"
            )
        with _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser:
            _navigate(browser, "/fixture.html")
            yield browser
    finally:
        if process.poll() is None:
            assert process.stdin is not None
            with suppress(OSError):
                process.stdin.write("\n")
                process.stdin.flush()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)


BASE = """
import React from 'react';
import {createRoot} from 'react-dom/client';
"""


def test_thumbnail_request_owner_cancels_timers_and_object_urls(tmp_path: Path) -> None:
    entry = (
        BASE
        + """
import {EmojiThumbnail} from '/src/components/emoji-thumbnail';
window.pending = {}; window.revoked=[]; window.created=[]; window.calls={};
const svg = color => new Blob([`<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">
<rect width="10" height="10" fill="${color}"/></svg>`],{type:'image/svg+xml'});
const create = URL.createObjectURL.bind(URL), revoke = URL.revokeObjectURL.bind(URL);
URL.createObjectURL = blob => {const url=create(blob);window.created.push(url);return url};
URL.revokeObjectURL = url => {window.revoked.push(url);revoke(url)};
window.fetch = async url => {window.calls[url]=(window.calls[url]??0)+1;
 if(url==='/generating')return new Response('',{status:202});
 return await new Promise(resolve=>{window.pending[url]=color=>resolve(new Response(svg(color)))})};
function App(){const[src,setSrc]=React.useState('/a');
 const[visible,setVisible]=React.useState(true);
 return <><button onClick={()=>setSrc('/b')}>B</button>
 <button onClick={()=>setSrc('/generating')}>生成</button>
 <button onClick={()=>setVisible(false)}>卸载</button>
 {visible&&<EmojiThumbnail src={src} retryInterval={100}/>}</>}
createRoot(document.getElementById('root')).render(<App/>);
"""
    )
    with workbench_fixture(tmp_path, entry) as browser:
        _evaluate(
            browser,
            "await wait(()=>window.pending?.['/a'],'A请求');button('B').click();"
            " await wait(()=>window.pending['/b'],'B请求');window.pending['/b']('blue');"
            "await wait(()=>document.querySelector('img'),'B图片');",
        )
        url = browser.evaluate("document.querySelector('img').src")
        _evaluate(browser, "window.pending['/a']('red');await sleep(50);")
        assert browser.evaluate("document.querySelector('img').src") == url
        _evaluate(
            browser,
            "button('生成').click();await wait(()=>window.calls['/generating']===1,'生成请求');"
            "button('卸载').click();await sleep(160);",
        )
        assert browser.evaluate("window.calls['/generating']") == 1
        assert browser.evaluate("window.created.length === 1 && window.revoked.length === 1")


def test_resource_refresh_updates_list_and_sibling_statistics(tmp_path: Path) -> None:
    entry = (
        BASE
        + """
import {QueryClient,QueryClientProvider,useQuery} from '@tanstack/react-query';
import {useDataList} from '/src/hooks/useDataList';
window.version=1;window.reads={list:0,stats:0,chats:0,groups:0};
const client=new QueryClient({defaultOptions:{queries:{retry:false}}});
function App(){const list=useDataList({domain:'expression',getId:x=>x.id,initialFilters:{},
 queryFn:async()=>{
   window.reads.list++;
 return {items:[{id:window.version}],total:1}}});
 const stats=useQuery({queryKey:['expression','stats'],queryFn:async()=>{
   window.reads.stats++;return window.version}});
 const chats=useQuery({queryKey:['expression','chats'],queryFn:async()=>{
   window.reads.chats++;return window.version}});
 const groups=useQuery({queryKey:['expression','groups'],queryFn:async()=>{
   window.reads.groups++;return window.version}});
 return <output>{[list.items[0]?.id,stats.data,chats.data,groups.data].join(',')}</output>}
createRoot(document.getElementById('root')).render(<QueryClientProvider client={client}>
  <App/></QueryClientProvider>);
"""
    )
    with workbench_fixture(tmp_path, entry) as browser:
        _evaluate(
            browser,
            "await wait(()=>document.querySelector('output')?.textContent==='1,1,1,1','初始资源');"
            "window.version=2;window.dispatchEvent(new Event('aureus-learning-refresh'));"
            "await wait(()=>document.querySelector('output')?.textContent==='2,2,2,2',"
            "'资源全部刷新');",
        )
        assert browser.evaluate("Object.values(window.reads).every(count=>count===2)")


def test_pending_expression_save_rejects_cancel(tmp_path: Path) -> None:
    entry = (
        BASE
        + """
import {ExpressionEditDialog} from '/src/routes/resource/expression/ExpressionDialogs';
const row={id:1,situation:'假情境',style:'假风格',chat_id:'fake'};
window.fetch=async()=>await new Promise(resolve=>{
 window.finish=()=>resolve(Response.json({success:true,data:{}}))});
function App(){const [open,setOpen]=React.useState(true);
 return <ExpressionEditDialog expression={row} open={open} onOpenChange={setOpen}
   chatList={[]} onSuccess={()=>setOpen(false)}/>}
createRoot(document.getElementById('root')).render(<App/>);
"""
    )
    with workbench_fixture(tmp_path, entry) as browser:
        _evaluate(
            browser,
            "(await wait(()=>button('保存'),'编辑框')).click();"
            "await wait(()=>window.finish,'保存请求');"
            "document.querySelector('[role=dialog] button:not([data-dialog-action])')?.focus();",
        )
        assert browser.evaluate(
            "[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='取消').disabled"
        )
        browser.command(
            "Input.dispatchKeyEvent",
            type="keyDown",
            key="Escape",
            code="Escape",
            windowsVirtualKeyCode=27,
        )
        assert browser.evaluate("!!document.querySelector('[role=dialog]')")
        _evaluate(
            browser,
            "window.finish();await wait(()=>!document.querySelector('[role=dialog]'),'保存完成');",
        )


def test_failed_original_image_can_switch_to_next_row(tmp_path: Path) -> None:
    entry = (
        BASE
        + """
import {EmojiDetailDialog} from '/src/routes/resource/emoji/EmojiDialogs';
function App(){const [id,setId]=React.useState(1);window.switchEmoji=()=>setId(2);
 const emoji={id,status:'known',usage_count:0,format:'png',description:'图'+id};
 return <EmojiDetailDialog emoji={emoji} open onOpenChange={()=>{}}/>}
createRoot(document.getElementById('root')).render(<App/>);
"""
    )
    with workbench_fixture(tmp_path, entry) as browser:
        _evaluate(
            browser,
            "await wait(()=>document.querySelector('[aria-label=原图加载失败]'),'失败占位');"
            "window.switchEmoji();",
        )
        _evaluate(
            browser,
            "await wait(()=>document.querySelector('[role=dialog]')?.textContent.includes('图2'),"
            "'第二张详情');"
            "await wait(()=>document.querySelector('[aria-label=原图加载失败]'),'第二张请求完成');",
        )
        assert browser.evaluate(
            "performance.getEntriesByType('resource')"
            ".some(r=>r.name.includes('/2/thumbnail?original=true'))"
        )


def test_workbench_pixel_math_and_card_controls_use_shared_layout(tmp_path: Path) -> None:
    entry = (
        BASE
        + """
import '/src/index.css';import '/src/styles/controls.css';
import {EmojiList} from '/src/routes/resource/emoji/EmojiList';
import {MarkdownRenderer} from '/src/components/markdown-renderer';
import {QueryClient,QueryClientProvider} from '@tanstack/react-query';
const host=document.createElement('section');
host.dataset.font='pixel';
Object.assign(host.style,{display:'block',width:'360px'});document.body.append(host);
const shadow=host.attachShadow({mode:'open'}),root=document.createElement('div');root.id='root';

const shared=document.createElement('link');shared.rel='stylesheet';
shared.href='/src/host.css';
shadow.append(root);window.auditHost=host;
const styles=document.querySelectorAll('style');
styles.forEach(style=>shadow.append(style.cloneNode(true)));shadow.append(shared);
const custom=document.createElement('style');
custom.textContent=`:host{--font:'Ark Pixel';--text:#405258;
--bg:#fdf6e3;--surface:#fffaeb;--text-2:#566b72;--background:44 87% 94%;
--foreground:196 16% 30%;--muted:44 54% 89%;--muted-foreground:196 14% 40%}`;
shadow.prepend(custom);
const emoji={id:1,format:'png',description:'长说明'.repeat(100),status:'known',review:'approved',
 waiting_registration:true,registration_block_reason:'missing_description',usage_count:999999999};
createRoot(root).render(<QueryClientProvider client={new QueryClient()}>
 <EmojiList emojiList={[emoji]} columns={1} selectedIds={new Set()} onToggleSelect={()=>{}}
 onEdit={()=>{}} onDelete={()=>{}} onRegister={()=>{}} onBan={()=>{}} onRestore={()=>{}}
 onViewDetail={()=>{}} onApproved={()=>{}} renderThumbnail={()=><div data-picture='true'/>}/>
 <MarkdownRenderer content={'普通文字 <span style="font-family:serif">原始内容</span> $x^2$'}/>
 </QueryClientProvider>);
"""
    )
    with workbench_fixture(tmp_path, entry, styled=True) as browser:
        browser.command(
            "Emulation.setDeviceMetricsOverride",
            width=375,
            height=812,
            deviceScaleFactor=1,
            mobile=True,
        )
        result = _evaluate(
            browser,
            """
const shadow=await wait(()=>window.auditHost?.shadowRoot,'影子树');
await wait(()=>shadow.querySelector('.katex-html'),'公式');await sleep(150);
const buttons=[...shadow.querySelectorAll('button[data-dashboard-button]')];
const sizes=buttons.map(b=>[b.getBoundingClientRect().width,b.getBoundingClientRect().height]);
const image=shadow.querySelector('button[title=详情]').getBoundingClientRect();
const toolbar=shadow.querySelector('[role=toolbar]').getBoundingClientRect();
const math=shadow.querySelector('.katex-html .mord');
const raw=[...shadow.querySelectorAll('.workbench-markdown span')]
 .find(n=>n.textContent==='原始内容');
return {sizes,below:toolbar.top>=image.bottom,
 math:getComputedStyle(math).fontFamily,
 raw:getComputedStyle(raw).fontFamily,mathml:!!shadow.querySelector('math[xmlns]')};
""",
        )
        assert isinstance(result, dict)
        assert all(width >= 44 and height >= 44 for width, height in result["sizes"]), result
        assert result["below"] and result["mathml"]
        assert "Ark Pixel" in result["math"] and "Ark Pixel" in result["raw"]
        browser.evaluate(
            "window.auditHost.dataset.font='system';window.auditHost.style.setProperty('--font','system-ui')"
        )
        font = browser.evaluate(
            "getComputedStyle(window.auditHost.shadowRoot.querySelector('.workbench-markdown')).fontFamily"
        )
        assert isinstance(font, str)
        assert "Ark Pixel" not in font
