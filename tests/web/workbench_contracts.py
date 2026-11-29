"""在隔离资源服务器的真实工作台中运行单项交互合同。"""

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
