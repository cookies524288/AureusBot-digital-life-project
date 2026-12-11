"""用合成文件和临时库验证学习语料的选包、写入回执及完整性预览。"""

import json
from hashlib import sha256
from pathlib import Path

import httpx
import pytest

from aureus.common import ManualClock
from aureus.memory import EmojiStore
from aureus.memory.emoji import EmojiMaterial
from aureus.memory.emoji_package import make_emoji_package
from aureus.memory.language import LanguageKind, LanguageStore
from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_memory_transfer import _download, _payload
from tests.web.test_emoji_materials import _png
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser
ROUTE = "/memory/transfer"
MONITOR = r"""
const corpusFetch = window.fetch;
window.corpusCalls = [];
window.corpusHold = '';
window.corpusNoReceipt = false;
window.corpusUnavailableStats = false;
window.fetch = async (input, options) => {
  const url = new URL(input, location.origin);
  const corpusPath = /\/(package\/(expression|jargon)|materials\/import|integrity-preview)$/;
  if (!corpusPath.test(url.pathname)) return corpusFetch(input, options);
  const call = {path:url.pathname, register:url.searchParams.get('register'),
    confirmed:url.searchParams.has('confirmed'), method:options?.method ?? 'GET',
    file:options?.body?.name};
  corpusCalls.push(call);
  const response = await corpusFetch(input, options);
  if (corpusHold === call.file) {
    window.corpusHold = '';
    await new Promise(resolve => { window.corpusRelease = resolve; });
  }
  if (call.confirmed && corpusNoReceipt && response.ok)
    return Response.json({}, {status:200});
  if (call.confirmed && corpusUnavailableStats && response.ok && call.path.includes('/package/'))
    return Response.json({...await response.json(), can_recall:null});
  return response;
};
"""
UPLOAD = """
const field = () => document.querySelector('dialog[open] input[type=file]');
const select = (name, payload) => {
  const data = new DataTransfer();
  data.items.add(new File([Uint8Array.from(atob(payload), item => item.charCodeAt(0))], name));
  field().files = data.files;
  field().dispatchEvent(new Event('change', {bubbles:true}));
};
const writes = () => corpusCalls.filter(call => call.confirmed);
const preview = () => button('预检').click();
const cancel = () => button('取消').click();
const closeCompleted = () => button('关闭').click();
"""


def _language_package(kind: LanguageKind, label: str) -> bytes:
    package = {
        "type": f"maibot.{kind}.export",
        "version": 1,
        "exported_at": NOW.isoformat(),
        "count": 1,
    }
    if kind == LanguageKind.EXPRESSION:
        package["source_chat_name"] = "合成会话"
        package["expressions"] = [
            {"style": label, "situation": "合成情境", "checked": False, "count": 2}
        ]
    else:
        package["jargons"] = [
            {
                "content": label,
                "meaning": "合成释义",
                "count": 3,
                "is_jargon": True,
                "is_complete": True,
                "is_global": True,
            }
        ]
    return json.dumps(package, ensure_ascii=False).encode()


def test_console_corpus_packages_confirm_exact_selection_and_unknown_receipt(
    tmp_path: Path, built_console: None
) -> None:
    store = LanguageStore(tmp_path / "language.db")
    store.open()
    old = _payload(_language_package(LanguageKind.EXPRESSION, "合成旧选项"))
    new = _payload(_language_package(LanguageKind.EXPRESSION, "合成新选项"))
    jargon = _payload(_language_package(LanguageKind.JARGON, "合成黑话"))
    with (
        _console_service(tmp_path, ready_password=True, resource_language=store) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 844) as browser,
    ):
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MONITOR)
        _navigate(browser, ROUTE, location="/auth")
        _form(browser, GOOD)
        _evaluate(
            browser,
            UPLOAD
            + f"const old = {old}; const current = {new};"
            + """
await wait(() => heading('导入导出') && document.querySelector('summary'), '导入导出页');
[...document.querySelectorAll('summary')].at(-1).click();
await wait(() => button('导入表达方式'), '语料入口');
if (corpusCalls.length) throw Error('语料打开后抢跑');
button('导入表达方式').click();
await wait(() => field(), '打开表达方式表单');
window.corpusHold = '旧.json'; select('旧.json', old); preview();
await wait(() => window.corpusRelease, '真实旧预检延迟');
const releaseOld = corpusRelease; window.corpusRelease = null;
window.corpusHold = '新.json'; select('新.json', current); preview();
await wait(() => window.corpusRelease, '真实新预检延迟');
releaseOld(); await sleep(50);
if (button('确认导入')) throw Error('旧响应解锁新文件');
cancel(); corpusRelease();
await wait(() => !field(), '取消预检');
if (writes().length) throw Error('预检与取消不得写库');
button('导入表达方式').click();
await wait(() => field(), '重开');
select('坏.json', btoa('not JSON')); preview();
await wait(() => text('预检失败'), '真实非法包');
select('确认.json', current); preview();
await wait(() => text('可导入保存 1 条') && button('确认导入'), '真实预检摘要');
""",
        )
        assert not store.entries(LanguageKind.EXPRESSION, include_disabled=True)
        _evaluate(
            browser,
            UPLOAD
            + """
window.corpusRelease = null; window.corpusHold = '确认.json'; button('确认导入').click();
await wait(() => text('正在导入') && window.corpusRelease, '已发送但未收到回执');
document.querySelector('dialog').dispatchEvent(new Event('cancel', {cancelable:true}));
if (button('取消') || !field().disabled || !field().closest('dialog').open)
  throw Error('写入已发送不能假称取消');
corpusRelease();
await wait(() => text('导入完成：新增 1 条') && !button('确认导入'), '真实表达回执');
if (writes().length !== 1 || writes()[0].file !== '确认.json') throw Error('确认文件');
closeCompleted();
""",
        )
        assert len(store.entries(LanguageKind.EXPRESSION, include_disabled=True)) == 1
        _evaluate(
            browser,
            UPLOAD
            + f"const jargon = {jargon};"
            + """
button('导入黑话').click(); await wait(() => field(), '黑话表单');
select('黑话.json', jargon); preview();
await wait(() => text('可参与召回 1 条') && button('确认导入'), '黑话预检');
window.corpusUnavailableStats = true; button('确认导入').click();
await wait(
  () => text('导入完成：新增 1 条，跳过 0 条。') && text('复用资格暂时无法统计。'),
  '写入成功且统计不可用'
);
if (writes().length !== 2) throw Error('统计失败不得重发');
window.corpusUnavailableStats = false; closeCompleted();
button('导入黑话').click(); await wait(() => field(), '再次选择黑话包');
select('重复.json', jargon); preview();
await wait(() => text('可参与召回 1 条') && button('确认导入'), '重复包预检');
window.corpusNoReceipt = true; button('确认导入').click();
await wait(() => text('无法确认是否已导入'), '已写但回执不可验证');
if (button('确认导入') || !button('预检') || text('导入完成')) throw Error('错误确认状态');
await sleep(100);
if (writes().length !== 3) throw Error('自动补发');
window.corpusNoReceipt = false; cancel();
""",
        )
        assert len(store.entries(LanguageKind.JARGON)) == 1
        downloads = tmp_path / "downloads"
        downloads.mkdir()
        browser.command(
            "Browser.setDownloadBehavior", behavior="allow", downloadPath=str(downloads)
        )
        for kind, name in [("expression", "表达方式"), ("jargon", "黑话")]:
            _evaluate(browser, f"button('导出{name}').click();")
            package = json.loads(_download(downloads / f"aureus-{kind}.json"))
            assert package["type"] == f"maibot.{kind}.export"
        service.sessions.revoke_all()
        _evaluate(
            browser,
            """
button('导出黑话').click(); await wait(() => heading('登录 Aureus'), '导出真实 401');
if (new URLSearchParams(location.search).get('next') !== '/memory/transfer') throw Error('回跳');
""",
        )
        _form(browser, GOOD)
        _evaluate(browser, "await wait(() => heading('导入导出'), '重登回检修');")


def test_console_corpus_emoji_register_option_and_read_only_integrity(
    tmp_path: Path, built_console: None
) -> None:
    clock = ManualClock(NOW)
    media_root = tmp_path / "media"
    store = EmojiStore(tmp_path / "emoji.db", media_root, clock)
    store.open()
    image = _png("blue")
    digest = sha256(image).hexdigest()
    media = EmojiMaterial(digest, image, "合成蓝莓", "合成 CC0")
    package = _payload(make_emoji_package([media]))
    with (
        _console_service(tmp_path, ready_password=True, resource_emojis=store) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MONITOR)
        _navigate(browser, ROUTE, location="/auth")
        _form(browser, GOOD)
        _evaluate(
            browser,
            UPLOAD
            + f"const material = {package};"
            + """
await wait(() => heading('导入导出') && document.querySelector('summary'), '导入导出页');
[...document.querySelectorAll('summary')].at(-1).click();
await wait(() => button('导入素材集'), '手机语料页');
if (corpusCalls.length || document.documentElement.scrollWidth > innerWidth)
  throw Error('手机布局');
button('导入素材集').click(); await wait(() => field(), '素材表单');
const form = field().closest('dialog');
if (form.scrollWidth > form.clientWidth) throw Error('素材选择表单横向溢出');
select('表情.json', material); window.corpusHold = '表情.json'; preview();
await wait(() => window.corpusRelease, '未登记预检延迟');
document.querySelector('dialog input[type=checkbox]').click();
corpusRelease(); await sleep(60);
if (button('确认导入') || !button('预检')) throw Error('旧登记选项仍能确认');
preview(); await wait(() => text('登记 1 张') && button('确认导入'), '登记预检');
if (!text('合成蓝莓') || !text('合成 CC0') || writes().length) throw Error('素材摘要');
""",
        )
        assert store.read_media(digest) is None
        _evaluate(
            browser,
            UPLOAD
            + """
button('确认导入').click();
await wait(() => text('导入完成：新增 1 张，登记 1 张'), '真实登记回执');
if (writes().length !== 1 || writes()[0].register !== 'true') throw Error('登记确认选择');
closeCompleted();
""",
        )
        assert store.read_media(digest) == image
        original = media_root / "attachments" / digest
        original.unlink()
        _evaluate(
            browser,
            """
button('完整性预览').click();
await wait(() => text('检查 1 条，原图不可用 1 条') && text('此预览不修改原件或登记'), '缺失原件');
if (corpusCalls.filter(call => call.path.endsWith('integrity-preview')).length !== 1)
  throw Error('完整性预览不能自动查询');
""",
        )
        assert not original.exists()
        assert store.browse("", 0, 10)[0].is_registered
        assert client.post("/api/resources/emoji/integrity-preview").status_code == 401
