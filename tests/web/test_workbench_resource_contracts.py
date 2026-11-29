"""新学习工作台中可独立复验的旧产品合同；仅使用合成接口。"""

from pathlib import Path

import pytest

from tests.web.test_learning_workbench_browser import Browser, _open_browser
from tests.web.workbench_contracts import run_contract

pytestmark = pytest.mark.browser


def _many_emoji_fixture() -> str:
    return """(() => {
      const native=window.fetch;
      const items=Array.from({length:36},(_,index)=>({
        id:index+1, emoji_hash:`synthetic-${index+1}`, full_path:'', format:'png',
        description:`合成表情 ${index+1}`, usage_count:0, query_count:0, record_time:1,
        register_time:null, last_used_time:null, emotion:null, is_registered:false,
        is_banned:false, status:'unknown', review:'unreviewed'}));
      window.fetch=async (resource,options={})=>{
        const url=new URL(resource,location.href);
        if(url.pathname!=='/api/webui/emoji/list') return native(resource,options);
        const page=Number(url.searchParams.get('page')||1);
        const pageSize=Number(url.searchParams.get('page_size')||24);
        const query=Object.fromEntries(url.searchParams);
        fixture.requests.push({path:'/emoji/list', page, query});
        const start=(page-1)*pageSize;
        return Response.json({success:true,total:items.length,page,page_size:pageSize,
          data:items.slice(start,start+pageSize)});
      };
    })()"""


def test_desktop_emoji_card_density_changes_geometry(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        run_contract(
            browser,
            """
          const emoji=nodes('[role=tab]').find(tab=>tab.textContent.includes('表情'));
          emoji.dispatchEvent(new MouseEvent('mousedown',{button:0,bubbles:true}));
          const card=()=>find('article button[aria-label^="查看表情包"]');
          const width=()=>card().getBoundingClientRect().width;
          await wait(()=>card(),'桌面表情卡片');
          const middle=width();
          const small=await wait(()=>find('[aria-label="小卡片"]'),'小卡片按钮');
          small.click();
          await wait(()=>width()<middle,'小卡片缩小');
          const smallWidth=width();
          const large=await wait(()=>find('[aria-label="大卡片"]'),'大卡片按钮');
          large.click();
          await wait(()=>width()>middle,'大卡片放大');
          check(smallWidth<middle && middle<width(),'桌面密度改变实际卡片宽度');
          check(find('[aria-label="大卡片"]').getAttribute('aria-pressed')==='true',
            '大卡片保持选中');
        """,
            width=1280,
        )


def test_mobile_emoji_resize_keeps_page_and_does_not_requery(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        check_mobile_emoji_resize(browser, before=900, after=740)


def check_mobile_emoji_resize(browser: Browser, *, before: int, after: int) -> None:
    run_contract(
        browser,
        """
          await contractTab('表情包');
          const pageTwo=await wait(()=>find('[aria-label="第 2 页"]'),'第二页按钮');
          pageTwo.click();
          await wait(()=>find('[aria-label="第 2 页"][aria-current="page"]') &&
            find('[aria-label="合成表情 25"]'),'第二页表情');
          const cards=nodes('[data-mobile-emoji-tile]');
          const boxes=cards.slice(0,4).map(item=>item.getBoundingClientRect());
          check(boxes.length===4 && boxes[0].top===boxes[2].top && boxes[3].top>boxes[0].top,
            '第二页是三列网格');
          window.cardsBeforeResize=cards.map(item=>item.ariaLabel).join('|');
          window.layoutBeforeResize=boxes.map(box=>box.left+':'+box.width).join('|');
          await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
          window.readsBeforeResize=JSON.stringify(fixture.requests.filter(
            row=>row.path==='/emoji/list'));
        """,
        _many_emoji_fixture(),
        height=before,
    )
    browser.resize(390, after)
    assert (
        browser.evaluate(
            """(async () => {
          await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
          const root=document.getElementById('learning-workbench-host')?.shadowRoot;
          const page=root?.querySelector('[aria-label="第 2 页"][aria-current="page"]');
          const cards=[...root.querySelectorAll('[data-mobile-emoji-tile]')];
          const boxes=cards.slice(0,4).map(item=>item.getBoundingClientRect());
          const layout=boxes.map(box=>box.left+':'+box.width).join('|');
          const reads=JSON.stringify(fixture.requests.filter(row=>row.path==='/emoji/list'));
          if(!page || cards.map(item=>item.ariaLabel).join('|')!==window.cardsBeforeResize)
            throw Error('缩高后没有保留第二页和原卡片');
          if(layout!==window.layoutBeforeResize || boxes[3].top<=boxes[0].top)
            throw Error('同宽缩高后改变了三列布局');
          if(reads!==window.readsBeforeResize) throw Error('缩高后重新请求了列表');
          const next=root.querySelector('[aria-label="下一页"]');
          next.scrollIntoView({block:'nearest'});
          await new Promise(done=>requestAnimationFrame(done));
          const footer=next.getBoundingClientRect();
          if(footer.bottom>innerHeight || footer.right>innerWidth)
            throw Error('缩高后无法到达分页栏');
          return true;
        })()"""
        )
        is True
    )


def test_desktop_batch_upload_validates_labels_and_retries_only_failed_file(tmp_path: Path) -> None:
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
          for(const name of ['first.png','copy.png','second.png'])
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
          const labels=[['first.png','开心'],['copy.png','轻松'],['second.png','吃惊']];
          for(const [name,tag] of labels) {
            check(submit().disabled,'其余任一张缺标签时不可上传');
            choose(name).click();
            await wait(()=>nodes('[role=dialog] img').some(image=>image.alt===name &&
              !image.closest('[role=button]')),'切换文件编辑器');
            const field=await wait(()=>find('input[placeholder="输入一个标签"]'),
              '填写每张图片的标签'); input(field,tag);
            await wait(()=>field.value===tag,'标签保留');
          }
          (await wait(()=>!submit().disabled && submit(),'允许提交')).click();
          await wait(()=>window.releaseUpload,'第一张等待回执');
          const receipt=name=>choose(name)?.querySelector('[role=status]')?.textContent;
          check(fixtureUploads.length===1 && receipt('first.png')==='上传中',
            '回执前不发送下一张'); releaseUpload();
          const retry=await wait(()=>button('重试失败文件 (1)'),'只允许重试一张失败文件');
          check(receipt('first.png')==='上传成功' && receipt('copy.png')==='重复文件' &&
            receipt('second.png')==='上传失败：合成上传失败','逐文件回执');
          check(fixtureUploads.map(row=>row.slice(0,2).join(':')).join(',')===
            'first.png:开心,copy.png:轻松,second.png:吃惊','逐文件按序上传、标签与文件配对');
          check(fixtureUploads.every(row=>row[2]===bytes.length && row[3]===137 &&
            row[4]==='same-origin'),'回传原图和同源凭据');
          retry.click();
          const finished=await wait(()=>button('完成'),'重试后可关闭');
          check(fixtureUploads.map(row=>row[0]).join(',')==='first.png,copy.png,second.png,second.png',
            '已成功和重复的文件均不重发');
          check(receipt('second.png')==='上传成功' && receipt('copy.png')==='重复文件',
            '失败文件更新结果，其他回执不变');
          finished.click();
          await wait(()=>!find('[role=dialog]'),'关闭上传回执');
        """,
            """(() => {
          const native=window.fetch;window.fixtureUploads=[];
          window.fetch=async (resource,options={})=>{
            if(new URL(resource,location.href).pathname!=='/api/webui/emoji/upload')
              return native(resource,options);
            const file=options.body.get('file');
            fixtureUploads.push([file.name,options.body.get('description'),file.size,
              new Uint8Array(await file.arrayBuffer())[0],options.credentials]);
            const receipt=()=>Response.json({success:true,digest:'synthetic',
              created:file.name!=='copy.png',registered:false});
            if(fixtureUploads.length===1)return new Promise(done=>{window.releaseUpload=
              ()=>done(receipt());});
            if(fixtureUploads.length===3)return Response.json({detail:'合成上传失败'},{status:503});
            return receipt();
          };
        })()""",
            width=1280,
        )


def test_mobile_single_upload_keeps_registration_separate(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        run_contract(
            browser,
            """
          const emoji=nodes('[role=tab]').find(tab=>tab.textContent.includes('表情'));
          emoji.dispatchEvent(new MouseEvent('mousedown',{button:0,bubbles:true}));
          (await wait(()=>find('button[aria-label="新增表情包"]'),'手机新增表情入口')).click();
          const fileInput=await wait(()=>root().querySelector('[role=dialog] input[type=file]'),
            '文件选择器');
          const bytes=Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ'+
            'AAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg=='),ch=>ch.charCodeAt(0));
          const selection=new DataTransfer();
          selection.items.add(new File([bytes],'mobile.png',{type:'image/png'}));
          fileInput.files=selection.files;
          fileInput.dispatchEvent(new Event('change',{bubbles:true}));
          (await wait(()=>find('.uppy-StatusBar-actionBtn--upload'),'进入编辑')).click();
          const field=await wait(()=>find('input[placeholder="输入一个标签"]'),'单图标签');
          const upload=await wait(()=>nodes('[role=dialog] button').find(node=>
            node.textContent.trim()==='上传'),'单图上传');
          check(upload.disabled && fixtureUploads.length===0,'未填标签不写入');
          check(find('[role=dialog]').textContent.includes('上传不会自动登记'),'解释登记边界');
          input(field,'开心');
          await wait(()=>!upload.disabled,'可提交'); upload.click();
          await wait(()=>find('[role=dialog] [role=status]')?.textContent==='上传成功','单图回执');
          check(JSON.stringify(fixtureUploads)==='[["file","description"]]',
            '只发上传表单，不附带登记指令');
          check(fixture.requests.every(row=>/^(GET|HEAD)$/.test(row.method)),
            '不会接着请求登记或审核');
        """,
            """(() => {
          const native=window.fetch;window.fixtureUploads=[];
          window.fetch=(resource,options={})=>{
            if(new URL(resource,location.href).pathname!=='/api/webui/emoji/upload')
              return native(resource,options);
            fixtureUploads.push([...options.body.keys()]);
            return Promise.resolve(Response.json({success:true,digest:'synthetic',
              created:true,registered:false}));
          };
        })()""",
        )


def test_desktop_emoji_review_filter_uses_independent_query(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        run_contract(
            browser,
            """
          const emoji=nodes('[role=tab]').find(tab=>tab.textContent.includes('表情'));
          emoji.dispatchEvent(new MouseEvent('mousedown',{button:0,bubbles:true}));
          const statusAll=await wait(()=>nodes('[aria-label="表情包状态"] button')
            .find(node=>node.textContent.includes('全部')),'状态筛选');
          statusAll.click();
          await wait(()=>find('[aria-label="审批状态"]'),'审批筛选');
          const approved=nodes('[aria-label="审批状态"] button')
            .find(node=>node.textContent.trim()==='已通过');
          check(approved,'缺少已通过筛选'); approved.click();
          await wait(()=>fixture.requests.some(row=>row.path==='/emoji/list' &&
            row.query.review==='approved'),'审批筛选请求');
          check(fixture.requests.filter(row=>row.path==='/emoji/list').at(-1).query.review==='approved',
            '审批筛选使用独立 review 参数');
        """,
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
          await wait(()=>fixture.requests.some(row=>row.path==='/emoji/list' &&
            row.page===1 && row.search==='合成筛选'),'应用查询');
          const pageTwo=()=>find('[aria-label="第 2 页"]');
          (await wait(pageTwo,'第二页按钮')).click();
          const secondPage=()=>pageTwo()?.getAttribute('aria-current')==='page' &&
            find('[data-mobile-emoji-tile][aria-label="合成表情 2"]');
          await wait(secondPage,'筛选后的第二页卡片');
          const reads=window.listReads;
          const applied=reads.findLast(row=>row.query.get('page')==='2');
          check(applied.query.get('search')==='合成筛选' &&
            applied.query.get('page_size')==='24' && applied.query.get('status')==='adopted' &&
            applied.query.get('sort_by')==='recent' && applied.query.get('sort_order')==='desc' &&
            applied.method==='GET' && applied.credentials==='same-origin','第二页应用参数');

          window.denyList=true;
          const refreshAt=reads.length;
          (await wait(()=>button('刷新'),'刷新当前页')).click();
          const retry=await wait(()=>root().getElementById('root').innerText
            .includes('合成拒绝读取') && button('重试'),'显示真实拒绝');
          const denied=reads[refreshAt];
          check(denied.denied && denied.raw===applied.raw && denied.method===applied.method &&
            denied.credentials===applied.credentials,'当前页以原参数收到 403');
          check(!find('[data-mobile-emoji-grid]') && !find('button[aria-label^="表情审批"]'),
            '未授权时不可操作旧卡片');

          window.denyList=false;
          const retryAt=reads.length;
          retry.click();
          await wait(()=>reads[retryAt],'点击重试后发出请求');
          const retried=reads[retryAt];
          check(retried.raw===denied.raw && retried.method===denied.method &&
            retried.credentials===denied.credentials,
            `同一已应用筛选和页码重试：${denied.raw} → ${retried.raw}`);
          await wait(()=>secondPage() && find('button[aria-label^="表情审批"]'),
            '重新授权在第二页显示卡片和审批');
        """,
            """(() => {
          const native=window.fetch;window.listReads=[];
          window.fetch=(requested,options)=>{
            const url=new URL(requested,location.href);
            if(url.pathname==='/api/webui/emoji/list'){
              const denied=window.denyList && url.searchParams.get('page')==='2';
              window.listReads.push({raw:url.search,query:url.searchParams,denied,
                method:options.method,credentials:options.credentials});
              if(denied)return Promise.resolve(Response.json({detail:'合成拒绝读取'},
                {status:403}));
            }
            return native(requested,options);
          };
        })()""",
        )
