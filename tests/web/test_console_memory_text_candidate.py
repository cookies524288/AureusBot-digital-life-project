"""文字子视图候选独立构建，使用合成资料和真实维护接口。"""

import json
import subprocess
from pathlib import Path

import httpx
import pytest

from aureus.heartbeat.live import LiveEvent
from aureus.memory.history import HistoricalMemory, MemoryEvidence, MemorySource
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_memory_pictures import PictureService, _picture_service
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser
CONSOLE = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
FIXTURE = "/__pictures/src/routes/memory/text-fixture.html"
FACT = MemorySource("synthetic", "memory", "fact_claims", (1,))
INPUT = """
const fill = (field, value) => {
  const prototype = field instanceof HTMLTextAreaElement
    ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(prototype, 'value').set.call(field, value);
  field.dispatchEvent(new Event('input', {bubbles:true}));
};
const rows = () => [...document.querySelectorAll('[data-memory-id]')];
const row = value => rows().find(item => item.innerText.includes(value));
const dialog = () => document.querySelector('dialog[open]');
const search = () => document.querySelector('input[type=search]');
const checkbox = name => [...document.querySelectorAll('label')]
  .find(label => label.innerText.includes(name)).querySelector('input[type=checkbox]');
const ready = () => heading('文字记忆') && row('段落原文 00');
"""
COUNT_READS = """
window.memoryReads = 0;
window.memoryDenied = false;
const originalFetch = window.fetch;
window.fetch = (input, init) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (url.pathname === '/api/resources/memory' && (init?.method ?? 'GET') === 'GET') {
    memoryReads++;
    if (memoryDenied) return Promise.resolve(Response.json({detail:'合成文字撤权'}, {status:403}));
  }
  return originalFetch(input, init);
};
"""


def _seed(service: PictureService) -> None:
    service.memory.publish(
        [
            HistoricalMemory(
                MemorySource("synthetic", "memory", "paragraphs", (index,)),
                f"段落原文 {index:02}",
                actor_label=f"合成段落 {index:02}",
                recorded_at=NOW.replace(year=2027) if index == 0 else NOW,
            )
            for index in range(16)
        ]
        + [
            HistoricalMemory(
                FACT,
                "事实原文",
                actor_label="合成事实",
                recorded_at=NOW.replace(year=2027),
                evidence=(MemoryEvidence("synthetic", "合成证据"),),
            ),
            HistoricalMemory(
                MemorySource("synthetic", "memory", "relations", (1,)),
                "关系原文",
                actor_label="合成关系",
                recorded_at=NOW.replace(year=2027),
            ),
        ]
    )


@pytest.fixture(scope="module")
def text_assets(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("text-assets")
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({base:'/__pictures/',build:"
            f"{{outDir:{json.dumps(output.as_posix())},"
            "rollupOptions:{input:'src/routes/memory/text-fixture.html'}}});",
        ],
        cwd=CONSOLE,
        check=True,
        timeout=30,
    )
    return output


@pytest.mark.parametrize("width", [375, 1280])
def test_text_candidate_real_edit_lifecycle_and_graph_callback(
    tmp_path: Path, text_assets: Path, width: int
) -> None:
    with (
        _picture_service(tmp_path, text_assets) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        _seed(service)
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            INPUT
            + """
await wait(ready, '文字目录');
await wait(() => document.activeElement === search(), '聚焦搜索');
button('下一页').click(); await wait(() => text('第 2 / 5 页'), '下一页');
const jump = document.querySelector('[inputmode=numeric]');
fill(jump, '1'); await sleep(16); jump.form.requestSubmit(); await wait(ready, '页码回车');
row('段落原文 00').querySelector('button').click();
(await wait(() => button('修正'), '普通详情')).click();
fill(await wait(() => dialog()?.querySelector('textarea'), '修正表单'), '真实接口修正');
await sleep(16); button('保存修正').click();
await wait(() => !dialog() && row('真实接口修正') && text('已保存 1 条'), '真实保存回执');
row('真实接口修正').querySelector('button').click();
(await wait(() => button('图谱'), '图谱入口')).click();
await wait(() => document.querySelector('[data-graph-query="合成段落"]'), '旧式首词预填回调');
row('事实原文').querySelector('button').click();
(await wait(() => button('修正正文'), '事实检修')).click();
fill(await wait(() => dialog()?.querySelector('textarea'), '检修草稿'), '已检修事实');
await sleep(16); button('生成预览').click();
await wait(() => button('确认修正正文') && dialog().innerText.includes('原件版本'), '原件预览');
button('确认修正正文').click();
await wait(() => row('已检修事实') && button('撤销本次操作'), '检修回执');
button('撤销本次操作').click();
await wait(() => row('事实原文') && dialog()?.innerText.includes('已撤销'), '真实撤销');
button('关闭').click(); await wait(() => !dialog(), '关闭检修');
row('关系原文').querySelector('button').click();
(await wait(() => button('冻结关系'), '关系检修')).click();
(await wait(() => button('生成预览'), '冻结表单')).click();
(await wait(() => button('确认冻结关系'), '冻结预览')).click();
await wait(() => button('撤销本次操作'), '冻结回执');
button('返回详情').click(); await wait(() => button('解除冻结'), '冻结后状态');
if (button('移除') || button('停用召回')) throw Error('冻结关系还允许移除或停用');
button('关闭').click();
if (document.documentElement.scrollWidth > innerWidth + 1) throw Error('窄屏溢出');
""",
        )
        assert (
            client.get("/api/resources/memory", params={"q": "真实接口修正"}).json()["total"] == 1
        )
        assert client.get("/api/resources/memory", params={"q": "事实原文"}).json()["total"] == 1


def test_text_candidate_live_permissions_and_off_page_reads(
    tmp_path: Path, text_assets: Path
) -> None:
    with (
        _picture_service(tmp_path, text_assets) as service,
        _console_browser(tmp_path / "chrome", service.origin, 375, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        _seed(service)
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=COUNT_READS)
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            INPUT
            + """
await wait(ready, '首读'); window.readCount = memoryReads;
row('段落原文 00').querySelector('button').click();
(await wait(() => button('修正'), '修正详情')).click();
fill(await wait(() => dialog()?.querySelector('textarea'), '草稿'), '不丢草稿');
""",
        )
        service.live.publish(LiveEvent("resources", {"resource": "memory"}))
        _evaluate(
            browser,
            INPUT
            + """
await wait(() => memoryReads > readCount, '活动页后台刷新');
if (dialog()?.querySelector('textarea')?.value !== '不丢草稿') throw Error('后台刷新丢草稿');
window.memoryDenied = true;
""",
        )
        service.live.publish(LiveEvent("resync"))
        _evaluate(
            browser,
            INPUT
            + """
await wait(() => text('合成文字撤权') && !dialog() && !rows().length, '403清资料');
window.readCount = memoryReads;
""",
        )
        service.live.publish(LiveEvent("resync"))
        _evaluate(
            browser,
            """
await sleep(400); if (memoryReads !== readCount) throw Error('403自动重读');
window.memoryDenied = false; button('重新读取').click();
"""
            + INPUT
            + """
await wait(ready, '手动恢复'); button('离开文字').click();
await wait(() => !heading('文字记忆'), '卸载'); window.readCount = memoryReads;
""",
        )
        service.live.publish(LiveEvent("resources", {"resource": "memory"}))
        _evaluate(
            browser,
            """
await sleep(400); if (memoryReads !== readCount) throw Error('离页仍读取');
button('进入文字').click();
"""
            + INPUT
            + "await wait(() => ready() && memoryReads > readCount, '重入失效缓存');",
        )
