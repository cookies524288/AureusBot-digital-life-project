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
def workbench_fixture(tmp_path: Path, entry: str) -> Iterator[Browser]:
    """将真实工作台组件装进临时入口，不构建或改动发布包。"""
    program = """
import {createServer} from 'vite';
const entry = JSON.parse(process.env.WORKBENCH_ENTRY);
const server = await createServer({root:process.cwd(),configFile:false,base:'/',
 resolve:{alias:{'@':process.cwd()+'/src'}},esbuild:{jsx:'automatic'},
 cacheDir:process.env.WORKBENCH_CACHE,plugins:[{name:'workbench-fixture',
 configureServer(server){server.middlewares.use('/fixture.html',(req,res)=>{
 res.setHeader('Content-Type','text/html');res.end('<html><body><div id="root"></div><script type="module" src="/src/__audit_fixture.tsx"></script></body></html>')})},
 resolveId(id){if(id.endsWith('__audit_fixture.tsx')) return process.cwd()+'/src/__audit_fixture.tsx'},
 load(id){if(id.endsWith('/src/__audit_fixture.tsx')) return entry}}],
 server:{host:'127.0.0.1',port:0,strictPort:true}});
await server.listen();console.log('WORKBENCH_ORIGIN='+server.resolvedUrls.local[0]);
process.stdin.once('data',async()=>{await server.close();process.exit(0)});
"""
    process = subprocess.Popen(
        ["node", "--input-type=module", "-e", program],
        cwd=ROOT,
        env={**os.environ, "WORKBENCH_CACHE": str(tmp_path / "vite"), "WORKBENCH_ENTRY": json.dumps(entry)},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8",
    )
    try:
        assert process.stdout is not None
        while True:
            line = process.stdout.readline()
            assert line, "学习工作台合成入口启动失败"
            if line.startswith("WORKBENCH_ORIGIN="):
                origin = line.partition("=")[2].strip().rstrip("/")
                break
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
    entry = BASE + """
import {EmojiThumbnail} from '/src/components/emoji-thumbnail';
window.pending = {}; window.revoked=[]; window.created=[]; window.calls={};
const svg = color => new Blob([`<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10" fill="${color}"/></svg>`],{type:'image/svg+xml'});
const create = URL.createObjectURL.bind(URL), revoke = URL.revokeObjectURL.bind(URL);
URL.createObjectURL = blob => {const url=create(blob);window.created.push(url);return url};
URL.revokeObjectURL = url => {window.revoked.push(url);revoke(url)};
window.fetch = async url => {window.calls[url]=(window.calls[url]??0)+1;
 if(url==='/generating')return new Response('',{status:202});
 return await new Promise(resolve=>{window.pending[url]=color=>resolve(new Response(svg(color)))})};
function App(){const[src,setSrc]=React.useState('/a');const[visible,setVisible]=React.useState(true);
 return <><button onClick={()=>setSrc('/b')}>B</button><button onClick={()=>setSrc('/generating')}>生成</button><button onClick={()=>setVisible(false)}>卸载</button>
 {visible&&<EmojiThumbnail src={src} retryInterval={100}/>}</>}
createRoot(document.getElementById('root')).render(<App/>);
"""
    with workbench_fixture(tmp_path, entry) as browser:
        _evaluate(browser, "await wait(()=>window.pending?.['/a'],'A请求');button('B').click(); await wait(()=>window.pending['/b'],'B请求');window.pending['/b']('blue');await wait(()=>document.querySelector('img'),'B图片');")
        url = browser.evaluate("document.querySelector('img').src")
        _evaluate(browser, "window.pending['/a']('red');await sleep(50);")
        assert browser.evaluate("document.querySelector('img').src") == url
        _evaluate(browser, "button('生成').click();await wait(()=>window.calls['/generating']===1,'生成请求');button('卸载').click();await sleep(160);")
        assert browser.evaluate("window.calls['/generating']") == 1
        assert browser.evaluate("window.created.length === 1 && window.revoked.length === 1")


def test_resource_refresh_updates_list_and_sibling_statistics(tmp_path: Path) -> None:
    entry = BASE + """
import {QueryClient,QueryClientProvider,useQuery} from '@tanstack/react-query';
import {useDataList} from '/src/hooks/useDataList';
window.version=1;window.reads={list:0,stats:0,chats:0,groups:0};
const client=new QueryClient({defaultOptions:{queries:{retry:false}}});
function App(){const list=useDataList({domain:'expression',getId:x=>x.id,initialFilters:{},queryFn:async()=>{window.reads.list++;return {items:[{id:window.version}],total:1}}});
 const stats=useQuery({queryKey:['expression','stats'],queryFn:async()=>{window.reads.stats++;return window.version}});
 const chats=useQuery({queryKey:['expression','chats'],queryFn:async()=>{window.reads.chats++;return window.version}});
 const groups=useQuery({queryKey:['expression','groups'],queryFn:async()=>{window.reads.groups++;return window.version}});
 return <output>{[list.items[0]?.id,stats.data,chats.data,groups.data].join(',')}</output>}
createRoot(document.getElementById('root')).render(<QueryClientProvider client={client}><App/></QueryClientProvider>);
"""
    with workbench_fixture(tmp_path, entry) as browser:
        _evaluate(browser, "await wait(()=>document.querySelector('output')?.textContent==='1,1,1,1','初始资源');window.version=2;window.dispatchEvent(new Event('aureus-learning-refresh'));await wait(()=>document.querySelector('output')?.textContent==='2,2,2,2','资源全部刷新');")
        assert browser.evaluate("Object.values(window.reads).every(count=>count===2)")
