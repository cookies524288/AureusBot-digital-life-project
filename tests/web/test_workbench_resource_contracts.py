"""新学习工作台中可独立复验的旧产品合同；仅使用合成接口。"""

from pathlib import Path

from tests.web.test_learning_workbench_browser import _open_browser
from tests.web.workbench_contracts import run_contract


def test_emoji_access_denial_and_retry_use_same_applied_page(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        run_contract(
            browser,
            """
          const emoji=nodes('[role=tab]').find(tab=>tab.textContent.includes('表情'));
          emoji.dispatchEvent(new MouseEvent('mousedown',{button:0,bubbles:true}));
          await wait(()=>find('button[aria-label^="表情审批"]'),'手机表情卡');
          const search=find('input[aria-label^="搜索"]'); input(search,'合成筛选');
          await wait(()=>find('[data-mobile-emoji-grid]') && fixture.requests.some(row=>
            row.path==='/emoji/list' && row.search==='合成筛选'),'应用查询');
          window.denyList=true; input(search,'合成拒绝');
          await wait(()=>button('重试') && root().getElementById('root').innerText
            .includes('合成拒绝读取'),'显示真实拒绝');
          check(!find('[data-mobile-emoji-grid]') && !find('button[aria-label^="表情审批"]'),
            '未授权时不可操作旧卡片');
          const denied=window.listReads.at(-1); window.denyList=false; button('重试').click();
          await wait(()=>find('button[aria-label^="表情审批"]'),'重新授权显示卡片');
          check(window.listReads.at(-1)===denied,'同一已应用筛选和页码重试');
        """,
            """(() => {
          const native=window.fetch;window.listReads=[];
          window.fetch=(requested,options)=>{
            const url=new URL(requested,location.href);
            if(url.pathname==='/api/webui/emoji/list'){
              window.listReads.push(url.search);
              if(window.denyList)return Promise.resolve(Response.json({detail:'合成拒绝读取'},
                {status:403}));
            }
            return native(requested,options);
          };
        })()""",
        )
