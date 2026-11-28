"""已发布学习工作台：提前填相邻页、命中缓存、键盘预取、离开后中止。"""

from pathlib import Path

import pytest

from tests.web.test_learning_workbench_browser import WORKBENCH_RESPONSES, _open_browser

pytestmark = pytest.mark.browser


def test_neighbor_and_focus_prefetch_share_queries_and_abort(tmp_path: Path) -> None:
    holding = """
    const original = window.fetch;
    window.fetch = (input, options) => {
      const url = new URL(input,location.href);
      if (window.holdTarget && url.pathname.endsWith('/expression/list') &&
          url.searchParams.get('page')===window.holdTarget) {
        window.heldSignal = options.signal;
        return new Promise((_, reject) => options.signal.addEventListener('abort',
          () => reject(new DOMException('cancelled','AbortError'))));
      }
      return original(input,options);
    };
    """
    with _open_browser(tmp_path) as browser:
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=WORKBENCH_RESPONSES + ";(() => {" + holding + "})()",
        )
        browser.open("learning", width=1440, height=900)
        assert browser.evaluate("""(async () => {
          const wait = async (predicate, label) => {for(let turn=0;turn<180;turn++){
            if(predicate()) return; await new Promise(done=>setTimeout(done,20));}
            throw Error(label+' '+JSON.stringify(window.fixture?.requests.slice(-12)));};
          const numbers=()=>window.fixture?.requests.filter(row=>row.path==='/expression/list')
            .map(row=>row.page)||[];
          await wait(()=>numbers().includes(3),'未提前取第二、三页');
          const shadow=document.getElementById('learning-workbench-host').shadowRoot;
          const button=label=>[...shadow.querySelectorAll('[aria-label]')].find(node=>
            node.getAttribute('aria-label')===label && node.getClientRects().length);
          if(numbers().filter(page=>page===2).length!==1 || numbers().includes(4))return false;
          button('第 2 页').click();
          await wait(()=>button('第 2 页')?.getAttribute('aria-current')==='page','未换页');
          await wait(()=>numbers().includes(4),'未预取新相邻页');
          if(numbers().filter(page=>page===2).length!==1)return false;
          const labels=[...shadow.querySelectorAll('button[aria-label^="第 "]')]
            .filter(node=>node.getClientRects().length);
          const last=labels.at(-1); window.holdTarget=last.textContent.trim();
          if(Number(holdTarget)<=4)throw Error('合成列表页数不足');
          last.focus(); await wait(()=>window.heldSignal,'键盘聚焦未预取');
          await showPage('overview');
          await wait(()=>heldSignal.aborted,'离开后未取消');
          PAGES.learning.endSession();
          if(shadow.querySelector('#root'))throw Error('会话结束后旧工作台仍挂载');
          window.holdTarget=null;
          const entered=numbers().filter(page=>page===1).length;
          await showPage('learning');
          await wait(()=>numbers().filter(page=>page===1).length>entered,'新会话未重新读取');
          return true;
        })()""")
