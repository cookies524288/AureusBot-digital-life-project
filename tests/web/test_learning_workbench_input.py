"""在隔离 Chromium 中通过键盘和合成文件验收工作台。"""

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.web.test_learning_workbench_browser import WORKBENCH_RESPONSES, Browser, _open_browser

pytestmark = pytest.mark.browser


@pytest.fixture
def workbench(tmp_path: Path) -> Iterator[Browser]:
    with _open_browser(tmp_path) as browser:
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=WORKBENCH_RESPONSES)
        browser.open("learning", 1280, 900)
        browser.evaluate("""(async () => {
          window.root = () => document.querySelector('#learning-workbench-host')?.shadowRoot;
          window.findButton = text => [...root().querySelectorAll('button')]
            .find(node => node.getClientRects().length && node.textContent.trim() === text);
          window.until = async predicate => {
            for (let attempt = 0; attempt < 100; attempt++) {
              if (predicate()) return true;
              await new Promise(resolve => setTimeout(resolve, 25));
            }
            throw Error('未等到状态: ' + predicate);
          };
          await until(() => root()?.textContent.includes('合成表达 1'));
        })()""")
        yield browser


def press(browser: Browser, key: str, code: int) -> None:
    for action in ("keyDown", "keyUp"):
        browser.command(
            "Input.dispatchKeyEvent",
            type=action,
            key=key,
            code=key,
            text="\r" if key == "Enter" and action == "keyDown" else "",
            windowsVirtualKeyCode=code,
            nativeVirtualKeyCode=code,
        )


def test_keyboard_tabs_and_upload_dialog_focus(workbench: Browser) -> None:
    workbench.evaluate("root().querySelector('[role=tab][aria-selected=true]').focus()")
    for expected in ("黑话", "表情包"):
        press(workbench, "ArrowRight", 39)
        assert workbench.evaluate(
            f"until(() => root().querySelector('[role=tab][aria-selected=true]')"
            f"?.textContent === '{expected}' && root().activeElement?.textContent === '{expected}')"
        )
    workbench.evaluate("findButton('上传').focus()")
    press(workbench, "Enter", 13)
    assert workbench.evaluate("until(() => root().querySelector('[role=dialog]'))")
    press(workbench, "Tab", 9)
    assert workbench.evaluate("!!root().activeElement?.closest('[role=dialog]')")
    press(workbench, "Escape", 27)
    assert workbench.evaluate("until(() => !root().querySelector('[role=dialog]'))")
    assert workbench.evaluate("until(() => root().activeElement === findButton('上传'))")


def test_upload_accepts_synthetic_drop_without_posting(workbench: Browser) -> None:
    assert workbench.evaluate("""(async () => {
      const tab = [...root().querySelectorAll('[role=tab]')].find(n => n.textContent === '表情包');
      tab.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, button:0}));
      await until(() => findButton('上传'));
      findButton('上传').click();
      await until(() => root().querySelector('.uppy-Dashboard-inner'));
      const drop = root().querySelector('.uppy-Dashboard-inner');
      const dataTransfer = new DataTransfer();
      const png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8'
        + '/x8AAwMCAO+jRZkAAAAASUVORK5CYII=';
      const bytes = Uint8Array.from(atob(png), c => c.charCodeAt(0));
      dataTransfer.items.add(new File([bytes], 'fixture.png', {type:'image/png'}));
      for (const type of ['dragenter', 'dragover', 'drop'])
        drop.dispatchEvent(new DragEvent(type, {bubbles:true, cancelable:true, dataTransfer}));
      await until(() => root().querySelector('.uppy-Dashboard-Item-name')
        ?.textContent.includes('fixture.png'));
      return !fixture.requests.some(item => item.method !== 'GET');
    })()""")


def test_batch_delete_requires_confirmation(workbench: Browser) -> None:
    assert workbench.evaluate("!findButton('批量删除')")
    workbench.evaluate("root().querySelector('[aria-label=\"选择表达方式：合成情境 1\"]').click()")
    for cancel in (True, False):
        workbench.evaluate("findButton('批量删除').click()")
        assert workbench.evaluate("until(() => root().querySelector('[role=alertdialog]'))")
        assert workbench.evaluate("!fixture.requests.some(x => x.path.endsWith('/batch/delete'))")
        if cancel:
            press(workbench, "Escape", 27)
            assert workbench.evaluate("until(() => !root().querySelector('[role=alertdialog]'))")
        else:
            workbench.evaluate("""[...root().querySelectorAll('[role=alertdialog] button')]
              .find(node => node.textContent.includes('删除')).click()""")
    assert workbench.evaluate("""(async () => {
      await until(() => fixture.requests.some(x => x.path.endsWith('/batch/delete')));
      return fixture.requests.filter(x => x.path.endsWith('/batch/delete'))
        .map(x => [x.method, x.body.ids]);
    })()""") == [["POST", [1]]]
