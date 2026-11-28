"""新学习工作台中可独立复验的旧产品合同；仅使用合成接口。"""

from pathlib import Path

import pytest

from tests.web.test_learning_workbench_browser import _open_browser
from tests.web.workbench_contracts import run_contract

pytestmark = pytest.mark.browser


def test_desktop_batch_upload_validates_labels_and_exposes_partial_failure(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        run_contract(
            browser,
            """
          const emoji=nodes('[role=tab]').find(tab=>tab.textContent.includes('表情'));
          emoji.dispatchEvent(new MouseEvent('mousedown',{button:0,bubbles:true}));
          (await wait(()=>button('上传'),'桌面上传')).click();
          const fileInput=await wait(()=>root().querySelector('[role=dialog] input[type=file]'),
            '文件选择器');
          const bytes=Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ'+
            'AAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg=='),ch=>ch.charCodeAt(0));
          const selection=new DataTransfer();
          for(const name of ['first.png','second.png'])
            selection.items.add(new File([bytes],name,{type:'image/png'}));
          fileInput.files=selection.files;
          fileInput.dispatchEvent(new Event('change',{bubbles:true}));
          (await wait(()=>find('.uppy-StatusBar-actionBtn--upload'),'进入编辑')).click();
          const choose=name=>nodes('[role=dialog] [role=button]').find(node=>
            node.textContent.includes(name));
          const submit=()=>nodes('[role=dialog] button')
            .find(node=>node.textContent.includes('上传全部'));
          await wait(()=>choose('first.png') && submit(),'批次编辑');
          check(submit().disabled && fixtureUploads.length===0,'预览不写且缺少标签不提交');
          for(const [name,tag] of [['first.png','开心'],['second.png','吃惊']]) {
            choose(name).click();
            await wait(()=>nodes('[role=dialog] img').some(image=>image.alt===name &&
              !image.closest('[role=button]')),'切换文件编辑器');
            const field=await wait(()=>find('input[placeholder="输入一个标签"]'),
              '填写每张图片的标签'); input(field,tag);
            await wait(()=>field.value===tag,'标签保留');
          }
          (await wait(()=>!submit().disabled && submit(),'允许提交')).click();
          await wait(()=>window.releaseUpload,'第一张等待回执');
          check(fixtureUploads.length===1 && !!find('[role=dialog] button:disabled'),
            '回执前不发送下一张'); releaseUpload();
          await wait(()=>fixtureUploads.length===2,'第二张按顺序上传');
          await wait(()=>root().textContent.includes('成功 1 个,失败 1 个'),'部分失败未伪报全成功');
          check(fixtureUploads.map(row=>row.slice(0,2).join(':')).join(',')===
            'first.png:开心,second.png:吃惊','标签与文件配对');
          check(fixtureUploads.every(row=>row[2]===bytes.length && row[3]===137 &&
            row[4]==='same-origin'),'回传原图和同源凭据');
        """,
            """(() => {
          const native=window.fetch;window.fixtureUploads=[];
          window.fetch=async (resource,options={})=>{
            if(new URL(resource,location.href).pathname!=='/api/webui/emoji/upload')
              return native(resource,options);
            const file=options.body.get('file');
            fixtureUploads.push([file.name,options.body.get('description'),file.size,
              new Uint8Array(await file.arrayBuffer())[0],options.credentials]);
            if(fixtureUploads.length===1)return new Promise(done=>{window.releaseUpload=
              ()=>done(Response.json({success:true}));});
            return Response.json({detail:'合成上传失败'},{status:503});
          };
        })()""",
            width=1280,
        )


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
