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


@pytest.mark.parametrize("width", [1280, 375])
def test_people_link_form_refreshes_only_after_success(tmp_path: Path, width: int) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""(() => {
          const native = window.fetch;
          const contact = {name:'访客',person_id:2,is_user:false,accounts:[['qq','101']],
            first_seen:'2026-11-27',profile_sections:[],clues:[],affinity:null};
          const owner = {...contact,name:'主人',person_id:1,is_user:true};
          const duplicate = {platform:'forum',account_id:'303',owner_name:'另一位访客',
            direction:'incoming'};
          const newLink = {platform:'wechat',account_id:'202',owner_name:'合成联系人',
            direction:'outgoing'};
          let linked = false;
          const writes = window.linkWrites = [];
          window.fetch = (url, init) => {
            const target = new URL(url,location.href);
            const path = target.pathname;
            if (!path.startsWith('/api/people/')) return native(url,init);
            let status = 200, data;
            if (path.endsWith('/overview')) {
              data = {enabled:true,can_change_special:true,special:[owner],robots:[],others:[
                {...contact,account_count:linked ? 2 : 1,platform_count:linked ? 2 : 1}]};
            } else if (path.endsWith('/links')) {
              const method = init.method;
              const account = method === 'POST' ? JSON.parse(init.body) :
                Object.fromEntries(target.searchParams);
              writes.push({method,...account});
              if (writes.length === 1) { status=409; data={detail:'合成关联失败'}; }
              else { linked=method==='POST'; data={changed:true}; }
            } else if (path.endsWith('/1')) { data=owner; }
            else { data={...contact,links:[duplicate,duplicate,...(linked ? [newLink] : [])]}; }
            return Promise.resolve(new Response(JSON.stringify(data), {status,
              headers:{'Content-Type':'application/json'}}));
          };
        })()""",
        )
        browser.open("people", width, 800)
        until = monotonic() + 4
        while not browser.evaluate(
            "document.querySelectorAll('#people-sections button').length===2"
        ):
            assert monotonic() < until
            sleep(0.04)
        assert browser.evaluate("""(async () => {
          const dialog = document.querySelector('#editor-dialog');
          const wait = async predicate => {
            for(let attempt=0; attempt<100; attempt++) {
              if(predicate())return true;
              await new Promise(resolve=>setTimeout(resolve,20));
            }
            return false;
          };
          const inputs = () => [...dialog.querySelectorAll('form input')];
          const split = () => [...dialog.querySelectorAll('button')]
            .filter(button=>button.textContent==='拆分');
          const open = name => [...document.querySelectorAll('#people-sections button')]
            .find(button=>button.textContent===name).click();
          open('访客');
          if(!await wait(()=>inputs().length===2) || split().length) return false;
          const [platform,account] = inputs();
          platform.value=' wechat '; account.value=' 202 ';
          const submit = () => dialog.querySelector('form').requestSubmit();
          const listed = text =>
            document.querySelector('#people-sections').textContent.includes(text);
          const failed = () =>
            document.querySelector('#toasts').textContent.includes('合成关联失败');
          submit();
          if(!await wait(failed)||
            !dialog.open||platform.disabled||platform.value!==' wechat '||account.value!==' 202 '||
            split().length) return false;
          submit();
          if(!await wait(()=>split().length===1&&dialog.textContent.includes('wechat:202')&&
            listed('2 个账号')&&inputs().length===2))return false;
          split()[0].click();
          if(!await wait(()=>split().length===0&&!dialog.textContent.includes('wechat:202')&&
            listed('1 个账号')))return false;
          dialog.close(); open('主人');
          const ownerNotice = () => dialog.textContent.includes('主人账号只能通过验证码绑定');
          if(!await wait(ownerNotice))return false;
          return inputs().length===0&&split().length===0&&
            window.linkWrites.map(write=>`${write.method}:${write.platform}:${write.account_id}`)
              .join(',')==='POST:wechat:202,POST:wechat:202,DELETE:wechat:202';
        })()""")
