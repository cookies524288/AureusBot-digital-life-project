"""隔离浏览器内的资源列表：只预取数据，复用同一键，不预渲染。"""

from pathlib import Path

import pytest

from tests.web.test_learning_workbench_browser import _open_browser

pytestmark = pytest.mark.browser


def test_memory_pager_prefetch_cache_bounds_and_revocation(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.open("memory", 1280, 850)
        assert browser.evaluate("""(async () => {
          const wait = async predicate => {
            for(let index=0;index<160;index++) {if(predicate())return;
              await new Promise(done=>setTimeout(done,20));} throw Error('等待列表超时');
          };
          await wait(()=>document.getElementById('page-memory')?.classList.contains('active') &&
            typeof createPagedResource==='function' && state.loggedIn);
          const list=el('div'), requests=[]; document.body.append(list);
          let scope='a', deny=false;
          const pager=createPagedResource({el,list,measure:()=>1,cachePrefix:'synthetic',
            cacheKey:({offset,limit})=>`synthetic:${scope}:${offset}:${limit}`,
            request:async ({offset})=>{requests.push(scope+offset);return deny
              ? {ok:false,status:403} : {ok:true,data:{enabled:true,items:[scope+offset],total:4}}},
            render:value=>el('p',{text:value}),error:()=>{throw Error('预取不应弹错')}});
          await pager.show(); await wait(()=>requests.length===3);
          if(list.textContent!=='a0' || requests.join()!=='a0,a1,a2')return false;
          await pager.read(2); await wait(()=>requests.length===4);
          if(list.textContent!=='a2' || requests.join()!=='a0,a1,a2,a3')return false;
          scope='b'; await pager.reset(1,true); await wait(()=>requests.includes('b2'));
          if(list.textContent!=='b0')return false;
          deny=true; await pager.read(2); await wait(()=>!list.children.length);
          if(requests.some(key=>key.endsWith('4')))return false;
          pager.hide(); list.remove(); return !cacheRead('synthetic:b:0:1');
        })()""")


def test_memory_first_page_prefetch_is_reused_on_entry(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.open("overview", 1280, 850)
        assert browser.evaluate("""(async () => {
          const wait = async (predicate, label) => {
            for(let index=0;index<200;index++) {if(predicate())return;
              await new Promise(done=>setTimeout(done,20));} throw Error(label);
          };
          await wait(()=>typeof window.prefetchMemoryFirstPage==='function' &&
            !document.getElementById('app').classList.contains('hidden'),
            '登录后没有预热入口');
          const original = window.fetch;
          let firstPageReads = 0;
          window.fetch = (input, options) => {
            const url = new URL(input, location.href);
            if (url.pathname === '/api/resources/memory'
                && url.searchParams.get('offset') === '0') {
              firstPageReads += 1;
            }
            return original(input, options);
          };
          await prefetchMemoryFirstPage(true);
          if (firstPageReads !== 1) throw Error('预热请求数 ' + firstPageReads);
          await showPage('memory');
          const list = document.getElementById('memory-result');
          await wait(()=>list.children.length>0, '记忆列表没有渲染');
          if (firstPageReads !== 1) throw Error('进入页面又读取了默认第一页');
          return {rows:list.children.length, text:list.textContent.includes('合成记忆000')};
        })()""") == {"rows": 4, "text": True}
