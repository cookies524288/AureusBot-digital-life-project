"""隔离浏览器实际进入日志页，验证路由、请求节奏和卡片身份。"""

from pathlib import Path

import pytest

from tests.web.test_learning_workbench_browser import _open_browser

pytestmark = pytest.mark.browser

_FIXTURE = """(() => {
 const original = window.fetch;
 const set = window.setInterval;
 window.ticks = [];
 window.setInterval = (fn, ms, ...args) => {
   if (ms === 10000) {ticks.push(fn); return 0;}
   return set(fn,ms,...args);
 };
 window.queries = []; window.mode = 'ok';
 window.fetch = (input, options) => {
   const url = new URL(input,location.href);
   if (url.pathname !== '/api/monitor/issues') return original(input,options);
   queries.push(url.search); const count = queries.length;
   if (mode === 'fail') return Promise.resolve(Response.json({}, {status:503}));
   const rows = mode === 'empty' ? [] : [{key:'sample',title:'回复投递失败',level:'error',
     source:'channel',category:'投递失败',count,impact:'消息可能延迟',suggestion:'检查通道状态',
     first_seen:'2026-11-19T07:00:00Z',last_seen:'2026-11-19T12:00:00Z',samples:['不应渲染']}];
   return Promise.resolve(Response.json({enabled:true,log_readable:true,
     truncated:false,items:rows}));
 };
})()"""


def test_log_tab_refresh_filter_and_visibility(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=_FIXTURE)
        for width in (1280, 375):
            browser.open("monitor/logs", width=width, height=800)
            result = browser.evaluate("""(async () => {
              const wait = async predicate => {
                for(let i=0;i<150;i++){if(predicate())return;
                  await new Promise(resolve=>setTimeout(resolve,20));}
                throw Error('等待页面失败：'+document.querySelector('.page.active')?.id);
              };
              const id = key => document.getElementById(key);
              await wait(()=>id('monitor-log-list')?.firstElementChild);
              const list = id('monitor-log-list');
              const card = list.firstElementChild;
              const details = card.querySelector('details'); details.open = true;
              if(card.innerText.includes('不应渲染')) throw Error('显示原文');
              for(const theme of ['light','dark']) {
                document.documentElement.dataset.theme=theme;
                if(card.getBoundingClientRect().right > innerWidth || card.offsetWidth===0)
                  throw Error('卡片宽度错误');
              }
              const before = queries.length;
              ticks.forEach(fn=>fn()); await wait(()=>queries.length > before);
              await wait(()=>card.textContent.includes((before+1)+' 次'));
              if(list.firstElementChild!==card || !details.open) throw Error('刷新重建卡片');
              mode='fail'; id('monitor-reload').click();
              await wait(()=>id('monitor-log-status').textContent.includes('失败'));
              if(list.firstElementChild!==card) throw Error('失败时丢弃旧卡片');
              mode='empty'; id('monitor-hours').value='1';
              id('monitor-hours').dispatchEvent(new Event('change'));
              await wait(()=>id('monitor-log-status').textContent.includes('没有记录到问题'));
              if(list.children.length || !queries.at(-1).includes('hours=1'))
                throw Error('筛选错误');
              const size = queries.length;
              Object.defineProperty(document,'hidden',{value:true,configurable:true});
              ticks.forEach(fn=>fn()); delete document.hidden;
              id('monitor-status-tab').click(); ticks.forEach(fn=>fn());
              return {requests:queries.length === size, hash:location.hash,
                      selected:id('monitor-status-tab').getAttribute('aria-selected')};
            })()""")
            assert result == {"requests": True, "hash": "#monitor", "selected": "true"}
