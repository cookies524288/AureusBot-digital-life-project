"""在隔离资源服务器的真实工作台中运行单项交互合同。"""

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tests.web.test_resource_browser import Browser


def run_contract(
    browser: "Browser", script: str, fixture: str = "", *, width: int = 390, height: int = 740
) -> None:
    from tests.web.test_learning_workbench_browser import WORKBENCH_RESPONSES

    init = browser.command(
        "Page.addScriptToEvaluateOnNewDocument", source=WORKBENCH_RESPONSES + ";" + fixture
    )
    try:
        browser.open("learning", width, height)
        assert browser.evaluate(
            """(async () => {
          const root=()=>document.getElementById('learning-workbench-host')?.shadowRoot;
          const visible=node=>node.getClientRects().length>0;
          const nodes=selector=>[...(root()?.querySelectorAll(selector)||[])].filter(visible);
          const find=selector=>nodes(selector)[0];
          const button=label=>nodes('button').find(node=>node.textContent.trim()===label);
          const wait=async (predicate,label)=>{for(let turn=0;turn<160;turn++){
            const value=predicate(); if(value)return value;
            await new Promise(done=>setTimeout(done,20));}
            throw Error(label+' '+root()?.getElementById('root')?.innerText.slice(0,400));};
          const check=(condition,label)=>{if(!condition)throw Error(label)};
          const input=(node,value)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,
            'value').set.call(node,value);node.dispatchEvent(new Event('input',{bubbles:true}));};
          const contractTab=async label=>{
            const trigger=await wait(()=>nodes('[role=tab]').find(item=>
              item.textContent.trim()===label),label);
            trigger.dispatchEvent(new MouseEvent('mousedown',{button:0,bubbles:true}));
            await wait(()=>nodes('[role=tab][aria-selected=true]').some(item=>
              item.textContent.trim()===label),label+'未激活');};
          const contractSelectOption=async (label,choice)=>{
            const selector=`button[aria-label="${label}"]:not(:disabled)`;
            const trigger=await wait(()=>find(selector),label);
            trigger.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
            (await wait(()=>nodes('[role=option]').find(item=>item.textContent.trim()===choice),
              choice)).click();};
          const more=async label=>{
            const trigger=await wait(()=>find('[aria-label="更多操作"]'),'更多操作');
            trigger.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0}));
            (await wait(()=>nodes('[role=menuitem]').find(item=>item.textContent.includes(label)),
              label)).click();};
          await wait(()=>find('[role=tab]'),'工作台就绪');
        """
            + script
            + """;return true;})()"""
        )
    finally:
        browser.command("Page.removeScriptToEvaluateOnNewDocument", identifier=init["identifier"])


def check_emoji_list_retry(browser: "Browser", *, status: int, page: int) -> None:
    """核对真实浏览器发出的原参数重试及高页迟到隔离。"""
    case = json.dumps({"status": status, "targetPage": page})
    run_contract(
        browser,
        f"const {{status,targetPage}}={case};"
        """
      const search=()=>find('[aria-label="搜索表情包"]');
      const card=label=>find(`[data-mobile-emoji-tile][aria-label="${label}"]`);
      const approval=()=>find('button[aria-label^="表情审批"]');
      const pager=()=>find('[aria-label="数据分页"]');
      const currentPage=()=>pager()?.querySelector('[aria-current="page"]')?.textContent;
      const enabled=label=>find(`button[aria-label="${label}"]:not(:disabled)`);
      const reads=fixture.listReads;
      const error=status===403?'合成拒绝读取':'合成列表错误';
      const originalSearch='合成筛选';
      await contractTab('表情包');
      await wait(()=>card('合成表情 1'),'手机表情卡');
      if(status===503){
        (await wait(()=>find('[aria-label="筛选与排序"]'),'打开筛选')).click();
        await contractSelectOption('格式','PNG (1)');
        await contractSelectOption('排序字段','使用次数');
        (await wait(()=>button('倒序'),'切换正序')).click();
        (await wait(()=>button('完成'),'关闭筛选')).click();
      }
      input(search(),originalSearch);
      await wait(()=>reads.some(read=>read.query.search===originalSearch && read.query.page==='1'),
        '应用搜索');
      const jump=await wait(()=>find('[aria-label="跳转页码"]'),'页码跳转');
      jump.value=targetPage;
      jump.form.requestSubmit();
      const current=()=>currentPage()===String(targetPage) && card(`合成表情 ${targetPage}`);
      await wait(()=>current() && approval(),'目标页卡片可以操作');
      const applied=reads.findLast(read=>Number(read.query.page)===targetPage &&
        read.query.search===originalSearch);
      check(applied?.query.page_size==='24' && applied.query.status==='adopted' &&
        applied.query.sort_by===(status===503?'most_used':'recent') &&
        applied.query.sort_order===(status===503?'asc':'desc') &&
        applied.query.format===(status===503?'png':undefined) &&
        applied.method==='GET' && applied.credentials==='same-origin','当前页验证已应用参数');
      const sameRequest=request=>request.raw===applied.raw && request.method===applied.method &&
        request.credentials===applied.credentials;
      const failCurrent=async()=>{
        fixture.listFailure={status,error,raw:applied.raw};
        const at=reads.length;
        (await wait(()=>button('刷新'),'刷新当前页')).click();
        const retry=await wait(()=>root().getElementById('root').innerText.includes(error) &&
          button('重试'),'错误原因与重试');
        check(reads[at]?.denied && sameRequest(reads[at]),'失败的是已应用参数的当前页');
        check(!find('[data-mobile-emoji-grid]') && !approval() && !pager(),
          '错误隐藏旧卡、审批和旧总页数，不显示可操作分页');
        fixture.listFailure=null;
        return retry;
      };
      const retryPage=async retry=>{
        const at=reads.length;
        retry.click();
        const request=await wait(()=>reads[at],'点击重试后的首个请求');
        check(sameRequest(request),`重试沿用原页和完整参数：${applied.raw} → ${request.raw}`);
      };
      await retryPage(await failCurrent());
      await wait(()=>current() && approval() && enabled('上一页') && enabled('下一页'),
        '同一页恢复卡片和双向分页');
      check(search().value===originalSearch,'重试保留已应用搜索');
      if(status===503){
        const retry=await failCurrent();
        fixture.holdList=applied.raw;
        await retryPage(retry);
        const release=await wait(()=>fixture.releaseList,'第二次高页重试仍在途');
        input(search(),'新条件');
        await wait(()=>reads.some(read=>read.query.search==='新条件' && read.query.page==='1') &&
          card('合成表情 1') && currentPage()==='1','新搜索从第一页读取');
        await release();
        await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
        check(card('合成表情 1') && !card(`合成表情 ${targetPage}`) && currentPage()==='1' &&
          search().value==='新条件','迟到高页不能改新查询的卡片、页码和输入');
      }
    """,
        """(() => {
      const native=window.fetch;
      fixture.listReads=[];
      Object.defineProperty(navigator,'connection',{value:{saveData:true},configurable:true});
      window.fetch=(input,options)=>{
        const url=new URL(input,location.href);
        if(url.pathname!=='/api/webui/emoji/list')return native(input,options);
        const query=Object.fromEntries(url.searchParams);
        const fail=fixture.listFailure;
        const denied=Boolean(fail && url.search===fail.raw);
        fixture.listReads.push({raw:url.search,query,denied,
          method:options.method,credentials:options.credentials});
        if(denied)return Promise.resolve(Response.json({detail:fail.error},{status:fail.status}));
        if(url.search===fixture.holdList){
          const response=native(input,{...options,signal:undefined});
          return new Promise(resolve=>{fixture.releaseList=async()=>resolve(await response);});
        }
        return native(input,options);
      };
    })()""",
    )
