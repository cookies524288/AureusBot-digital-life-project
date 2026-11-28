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
