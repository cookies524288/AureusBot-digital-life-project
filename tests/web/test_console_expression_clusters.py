"""Exercise the signed-in cluster workbench with an unindexed synthetic corpus."""

import base64
from pathlib import Path

import httpx
import pytest

from aureus.common import ManualClock
from aureus.memory import LanguageContent, LanguageKind, LanguageStore
from aureus.web.server import SESSION_COOKIE
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.settings_console_target import settings_console
from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser


def _expressions(tmp_path: Path) -> LanguageStore:
    language = LanguageStore(tmp_path / "synthetic-console.db", clock=ManualClock(NOW))
    language.open()
    for situation, styles in (
        ("道别时约好下次再见", ["明天见！", "那我们下次再聊", "回头见呀"]),
        ("回应朋友的好消息", ["太好啦！", "恭喜你呀"]),
        ("对方询问今天的天气", ["今天是个大晴天。"]),
        ("问候久未见面的朋友", ["好久不见，最近还好吗？"]),
        ("邀请朋友共进晚餐", ["今晚一起吃饭吗？"]),
        ("确认对方是否到家", ["到家了吗？"]),
        ("感谢朋友帮忙", ["多亏有你！"]),
        ("安慰失落的朋友", ["别着急，慢慢来。"]),
        ("讨论周末安排", ["周末要不要出去走走？"]),
        ("提醒对方早些休息", ["早点睡吧，晚安！"]),
        ("较长情景" + "x" * 120, ["y" * 70]),
    ):
        for style in styles:
            language.add_entry(LanguageKind.EXPRESSION, LanguageContent(style, situation))
    for number in range(40):
        language.add_entry(
            LanguageKind.EXPRESSION, LanguageContent(f"例句 {number}", f"分页情景 {number}")
        )
    return language


@pytest.mark.parametrize(("width", "height", "theme"), [(1440, 960, "light"), (375, 844, "dark")])
def test_console_expression_clusters(tmp_path: Path, width: int, height: int, theme: str) -> None:
    language = _expressions(tmp_path)
    with (
        _console_service(tmp_path, ready_password=True, resource_language=language) as service,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
        settings_console(service.origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "chrome", origin, width, height) as browser,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        _set_motion_preference(browser, reduced=True)
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=f"localStorage.setItem('aureus-theme', '{theme}');",
        )
        _navigate(browser, "/learning?tab=expression&expressionView=clusters", location="/learning")
        _evaluate(
            browser,
            f"""
await wait(() => text('51 个簇') && text('明天见！') && text('回头见呀'), '初始情景和说法');
await wait(() => document.documentElement.dataset.theme === '{theme}', '主题生效');
await document.fonts.ready;
const list = document.querySelector('nav[aria-label="表达方式簇列表"]');
const details = document.querySelector('ul[aria-label="簇内表达"]');
const left = list.getBoundingClientRect();
const right = details.getBoundingClientRect();
if (innerWidth < 500 ? left.bottom > right.top : left.right > right.left)
  throw Error('情景列表与成员布局不匹配');
if (list.scrollWidth > list.clientWidth || document.documentElement.scrollWidth > innerWidth)
  throw Error('表达方式簇超过可用宽度');
if (list.scrollHeight <= list.clientHeight) throw Error('情景目录不能独立滚动');
for (const row of list.querySelectorAll('button')) {{
  if (row.scrollHeight > row.clientHeight + 1) throw Error('多行情景溢出');
}}
if (text('展示授权') || /[a-f0-9]{{12}}/i.test(list.innerText))
  throw Error('列表包含旧展示授权或内部标记');
""",
        )
        screenshot = tmp_path / f"clusters-{width}.png"
        screenshot.write_bytes(base64.b64decode(browser.command("Page.captureScreenshot")["data"]))
        print(f"Cluster preview {screenshot}")
        _evaluate(
            browser,
            """
const rows = document.querySelectorAll('nav[aria-label="表达方式簇列表"] button');
rows[rows.length - 1].focus();
await wait(() => rows[0].parentElement.scrollTop > 0, '滚动到末条情景');
rows[1].focus();
if (document.activeElement !== rows[1]) throw Error('情景无法聚焦');
""",
        )
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event,
                key=" ",
                code="Space",
                windowsVirtualKeyCode=32,
            )
        target = _evaluate(
            browser,
            """
await wait(() => text('太好啦！') && location.search.includes('expressionClusterSelection'),
  '键盘切换情景');
return location.pathname + location.search;
""",
        )
        _navigate(browser, f"{target}&expressionMemberPage=999", location="/learning")
        _evaluate(
            browser,
            """
const rows = () => [...document.querySelectorAll('nav[aria-label="表达方式簇列表"] button')];
const selected = () => rows().find(node => node.hasAttribute('aria-current'));
const multi = () => [...document.querySelectorAll('label')]
  .find(node => node.innerText.includes('仅看多条')).querySelector('input');
await wait(() => text('太好啦！') && selected()?.innerText.includes('好消息'),
  '纠正过期的成员页码');
const search = document.querySelector('input[aria-label="搜索表达方式簇"]');
const filter = value => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(search, value);
  search.dispatchEvent(new Event('input', {bubbles:true}));
};
const member = [...document.querySelectorAll('ul[aria-label="簇内表达"] > li')]
  .find(node => node.innerText.includes('太好啦！'));
const view = member?.querySelector('button:enabled[aria-label^="查看表达 "]');
if (!view?.getClientRects().length) throw Error('所选成员缺少查看表达按钮');
view.click();
await wait(() => {
  const [situation, style] = document.querySelectorAll('dialog[open] textarea');
  return situation?.value === '回应朋友的好消息' && style?.value === '太好啦！';
}, '打开当前成员的原表达');
button('取消').click();
await wait(() => !document.querySelector('dialog[open]'), '关闭表达详情');
button('下一页').click();
await wait(() => rows().length === 1 && text('第 2 / 2 页'), '情景翻页');
multi().click();
await wait(() => rows().length === 2 && text('2 个簇') && text('明天见！'), '只看多条并重置页码');
if (/expressionCluster(Page|Selection)|expressionMemberPage/.test(location.search))
  throw Error('筛选后仍保留旧页或旧选择');
const searches = [];
const upstream = window.fetch;
window.fetch = (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.origin);
  if (url.pathname === '/api/webui/expression/clusters')
    searches.push(url.searchParams.get('search'));
  return upstream(input, options);
};
filter('恭');
await wait(() => !rows().length && !text('明天见！'), '输入时隐藏旧成员');
filter('恭喜');
await wait(() => rows().length === 1 && text('太好啦！') && !text('明天见！'), '搜索说法');
window.fetch = upstream;
if (searches.length !== 1 || searches[0] !== '恭喜') throw Error('连续输入重复查询');
filter('较长情景');
await wait(() => text('没有匹配的表达方式簇') && !text('太好啦！'), '筛选空状态');
multi().click();
await wait(() => text('yyyyyyyyyy'), '搜索单条情景');
const details = document.querySelector('ul[aria-label="簇内表达"]');
if (details.scrollWidth > details.clientWidth || document.documentElement.scrollWidth > innerWidth)
  throw Error('长说法未换行');
""",
        )
        keys = [entry.entry_key for entry in language.expression_pool()]
        assert language.set_removed(LanguageKind.EXPRESSION, keys, True)
        _evaluate(
            browser,
            """
document.querySelector('button[aria-label="刷新表达方式簇"]').click();
await wait(() => text('暂无可用表达') && !text('yyyyyyyyyy'), '刷新后隐藏已移除的表达');
""",
        )
