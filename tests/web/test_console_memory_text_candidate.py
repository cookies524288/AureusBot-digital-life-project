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
const rows = () => [...document.querySelectorAll('[aria-label=文字记忆结果] .ui-preview-card')];
const row = value => rows().find(item => item.innerText.includes(value));
const dialog = () => document.querySelector('dialog[open]');
const search = () => document.querySelector('input[type=search]');
const scope = name => button(name)?.getAttribute('aria-pressed') === 'true';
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
if (!row('段落原文 00').querySelector('.ui-badge[data-type=paragraphs][data-tone=accent]') ||
    !row('事实原文').querySelector('.ui-badge[data-type=fact_claims][data-tone=ok]'))
  throw Error('Paragraph and fact badges lost their distinct tones');
await wait(() => document.activeElement === search(), '聚焦搜索');
if (document.documentElement.scrollWidth > innerWidth + 1) throw Error('文字目录横向溢出');
if (!scope('参与召回') || !text('当前 17 条') || !text('段落 16') || !text('事实 1'))
  throw Error('初始召回范围或命中计数');
fill(search(), '段落原文 00'); await wait(() => text('关键词尚未查询'), '草稿提示');
button('下一页').click(); await wait(() => text('第 2 / 2 页'), '下一页');
if (rows().length !== 5 || !text('关键词尚未查询')) throw Error('分页误用草稿');
button('全部').click();
await wait(() => scope('全部') && rows().length === 1 && ready() && text('第 1 / 1 页'),
  '更改范围时应用草稿并返回第一页');
const category = document.querySelector('select[aria-label=记忆类型]');
category.value = 'fact_claims'; category.dispatchEvent(new Event('change', {bubbles:true}));
await wait(() => text('没有符合条件的文字记忆') && text('当前 0 条'), '类型与范围组合');
button('重置').click();
await wait(() => ready() && !category.value && !search().value && scope('参与召回')
  && text('第 1 / 2 页'), '重置搜索、类型、范围和页码');
button('下一页').click(); await wait(() => text('第 2 / 2 页'), '下一页');
const jump = document.querySelector('[inputmode=numeric]');
fill(jump, '1'); await sleep(16); jump.form.requestSubmit(); await wait(ready, '页码回车');
row('段落原文 00').querySelector('[aria-label=编辑记忆]').click();
fill(await wait(() => dialog()?.querySelector('textarea'), '修正表单'), '真实接口修正');
await sleep(16); button('保存').click();
await wait(() => !dialog() && row('真实接口修正') && text('记忆已保存'), '真实保存回执');
row('真实接口修正').querySelector('button[aria-haspopup=dialog]').click();
(await wait(() => button('图谱'), '图谱入口')).click();
await wait(() => document.querySelector('[data-graph-query="合成段落"]'), '旧式首词预填回调');
row('事实原文').querySelector('[aria-label=编辑记忆]').click();
fill(await wait(() => dialog()?.querySelector('textarea'), '事实编辑'), '已编辑事实');
await sleep(16); button('保存').click();
await wait(() => !dialog() && row('已编辑事实'), '事实写入');
button('全部').click();
const toggle = () => row('已编辑事实')?.querySelector('[role=switch]');
const track = (await wait(() => scope('全部') && toggle(), '事实开关')).nextElementSibling;
const thumb = getComputedStyle(track, '::after');
if (parseFloat(getComputedStyle(track).borderRadius) < track.offsetHeight / 2 ||
    thumb.width !== thumb.height || thumb.borderRadius !== '50%') throw Error('Round switch');
track.click(); await wait(() => toggle() && !toggle().checked, '停用');
await wait(() => !toggle().disabled, '停用已保存');
button('未参与召回').click();
await wait(() => rows().length === 1 && toggle() && !toggle().checked && text('已停用'),
  '未参与召回');
toggle().click(); await wait(() => !rows().length && text('记忆已启用'), '启用后退出未召回列表');
button('参与召回').click(); await wait(() => toggle()?.checked && !toggle().disabled, '启用');
const remove = row('已编辑事实').querySelector('[aria-label=永久移除记忆]');
if (!remove.dataset.tooltip.includes('无法恢复') ||
    !toggle().closest('[data-tooltip]').dataset.tooltip.includes('保留正文'))
  throw Error('Missing permanent versus reversible tooltips');
remove.click();
(await wait(() => button('确认永久移除 1 条记忆'), '确认单条永久移除')).click();
await wait(() => !dialog() && !row('已编辑事实'), '永久移除');
const checks = rows().map(entry => entry.querySelector('input[type=checkbox]:not([role=switch])'));
const pick = checks[0];
const recall = rows()[0].querySelector('[role=switch]');
const label = pick.closest('label');
const batch = [...document.querySelectorAll('button')].find(node =>
  node.ariaLabel?.startsWith('永久移除所选'));
if (!batch.disabled || pick.checked || !pick.ariaLabel || !recall.checked ||
    !label.dataset.tooltip.includes('批量永久移除') || pick.offsetWidth !== pick.offsetHeight ||
    !pick.offsetWidth || label.offsetWidth < 36 || label.offsetHeight < 36)
  throw Error('Missing independent batch checkbox or hit target');
const geometry = () => [pick, recall.nextElementSibling, batch].flatMap(node => {
  const {x, y, width, height} = node.getBoundingClientRect();
  return [x, y, width, height];
});
const initial = geometry();
const stable = () => {
  if (dialog() || !recall.checked || geometry().some((v, i) => Math.abs(v - initial[i]) > 1))
    throw Error('Selection moved controls or triggered another action: ' + [initial, geometry()]);
};
label.click();
await wait(() => pick.checked && button('永久移除所选 1 条'), 'select through label');
stable();
for (const check of checks.slice(1, 10)) check.click();
await wait(() => button('永久移除所选 10 条'), 'two-digit selection');
stable();
for (const check of checks.slice(0, 10)) check.click();
await wait(() => batch.disabled && checks.every(check => !check.checked), 'clear selection');
stable();
for (const check of checks.slice(1, 3)) check.click();
(await wait(() => button('永久移除所选 2 条'), '批量选择')).click();
await wait(() => dialog()?.querySelectorAll('li').length === 2, '核对两条');
button('确认永久移除 2 条记忆').click();
await wait(() => !dialog() && text('当前 14 条'), '批量移除');
button('全部').click();
await wait(() => scope('全部') && text('当前 14 条') && !row('已编辑事实'), '不可恢复');
if (button('恢复旧版记录') || text('旧版停用')) throw Error('Unexpected legacy action');
if (document.documentElement.scrollWidth > innerWidth + 1) throw Error('窄屏溢出');
""",
        )
        assert (
            client.get("/api/resources/memory", params={"q": "真实接口修正"}).json()["total"] == 1
        )
        assert client.get("/api/resources/memory", params={"q": "已编辑事实"}).json()["total"] == 0


def test_legacy_restore_only_appears_after_a_reversible_request(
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
        endpoint = "/api/resources/memory"
        query = {"q": "段落原文 00"}
        page = client.get(endpoint, params=query).json()
        assert not page["has_legacy_removals"]
        item = page["items"][0]
        target = {"kind": item["kind"], "entry_id": item["entry_id"]}
        response = client.patch(
            f"{endpoint}/batch",
            json={"targets": [target], "removed": True},
            headers={"Origin": service.origin},
        )
        assert response.status_code == 200
        page = client.get(endpoint, params={"recall": "enabled"}).json()
        assert page["has_legacy_removals"] and page["total"] == 16
        assert page["counts"] == {"paragraphs": 15, "fact_claims": 1}
        assert not any(row["is_removed"] for row in page["items"])
        assert not client.get(endpoint, params={"category": "episodes"}).json()[
            "has_legacy_removals"
        ]
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            INPUT
            + """
(await wait(() => button('恢复旧版记录'), 'legacy recovery')).click();
await wait(() => scope('恢复旧版记录') && ready() &&
  text('旧版停用记录可恢复原有启停设置'), 'old record');
if (document.documentElement.scrollWidth > innerWidth + 1) throw Error('Legacy filter overflow');
if (rows()[0].querySelector('input[type=checkbox]')) throw Error('Unexpected legacy selection');
button('恢复').click();
(await wait(() => button('确认恢复'), 'restore confirmation')).click();
await wait(() => !dialog() && scope('全部') && !button('恢复旧版记录')
  && ready() && text('当前 17 条'), 'last recovery');
""",
        )
        page = client.get(endpoint, params=query).json()
        assert not page["has_legacy_removals"]
        assert page["items"][0]["is_recallable"]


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
await wait(ready, '首读');
if (memoryReads !== 1 || button('恢复旧版记录') || text('旧版停用'))
  throw Error('Unexpected compatibility request or control');
window.readCount = memoryReads;
row('段落原文 00').querySelector('[aria-label=编辑记忆]').click();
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
window.memoryDenied = false; document.querySelector('button[aria-label=重新读取]').click();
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
