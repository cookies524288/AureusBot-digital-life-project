"""人际页浏览器验证；只使用本地合成接口与临时浏览器。"""

from pathlib import Path
from time import monotonic, sleep

import pytest

from tests.web.test_resource_browser import _open_browser

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("width", [1280, 375])
def test_people_search_detail_and_failed_write_preserve_state(tmp_path: Path, width: int) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""(() => {
          const native = window.fetch; const owner = {name:'主人', person_id:1, is_user:true,
            special:true, accounts:[['qq','one']], first_seen:'2026-11-27', profile_sections:[],
            clues:[], affinity:45, affinity_text:'45 / 100'};
          const human = {...owner, name:'访客', person_id:2, is_user:false, special:false,
            account_count:2, platform_count:2,
            profile_platforms:[{platform:'qq',summary:'合成画像甲'},{platform:null,summary:'合成画像乙'}]};
          const robot = {...human, name:'机器人', person_id:3, is_robot:true, robot_verified:true};
          window.fetch = (url, init) => {
            const path = new URL(url,location.href).pathname;
            if (!path.startsWith('/api/people/')) return native(url,init);
            const denied = path.endsWith('/special');
            const data = denied ? {detail:'拒绝修改'} : path.endsWith('/overview')
              ? {enabled:true,can_change_special:true,special:[owner],robots:[robot],others:[human]}
              : human;
            return Promise.resolve(new Response(JSON.stringify(data), {status:denied?409:200,
              headers:{'Content-Type':'application/json'}}));
          };
        })()""",
        )
        browser.open("people", width, 800)
        until = monotonic() + 4
        while not browser.evaluate(
            "document.querySelectorAll('#people-sections button').length===3"
        ):
            assert monotonic() < until, (
                width,
                browser.evaluate("""({url:location.href,ready:document.readyState,
                  query:document.querySelector('#people-search')?.value,
                  page:document.querySelector('.page.active')?.id,
                  people:document.querySelector('#people-sections')?.innerText,
                  dialog:document.querySelector('dialog[open]')?.id})"""),
            )
            sleep(0.04)
        for theme in ("light", "dark"):
            browser.evaluate(f"document.documentElement.dataset.theme='{theme}'")
            assert browser.evaluate("""(() => {
                  const page=document.querySelector('#page-people');
                  return page.closest('#pages') && page.getBoundingClientRect().width<=innerWidth &&
                         document.documentElement.scrollWidth<=innerWidth;
                })()""")
        assert browser.evaluate("""(async () => {
              const search=document.querySelector('#people-search'); search.value='访客';
              search.dispatchEvent(new Event('input'));
              const buttons=document.querySelectorAll('#people-sections button');
              if(buttons.length!==1 ||
                 !buttons[0].parentElement.textContent.includes('2 个账号 · 2 个平台'))return false;
              buttons[0].click();
              await new Promise(resolve=>setTimeout(resolve,60));
              const dialog=document.querySelector('#editor-dialog');
              const close=document.querySelector('#editor-close').getBoundingClientRect();
              const add=[...dialog.querySelectorAll('button')]
                    .find(node=>node.textContent==='加入特别关心');
              if(!add||close.top<0||close.right>innerWidth||
                 !dialog.textContent.includes('qq：合成画像甲')||
                 !dialog.textContent.includes('未知平台：合成画像乙'))return false;
              add.click();
              await new Promise(resolve=>setTimeout(resolve,60));
              return dialog.open && !add.disabled && add.textContent==='加入特别关心' &&
                     document.querySelector('#toasts').textContent.includes('拒绝修改');
            })()""")
