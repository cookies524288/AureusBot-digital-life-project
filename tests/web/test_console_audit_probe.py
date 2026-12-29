"""Synthetic checks for the visual audit rules."""

from pathlib import Path

import pytest
from PIL import Image

from tests.web.audit_probe import compare_images, contact_sheet, inspect_layout
from tests.web.test_console_browser import _console_browser


@pytest.mark.browser
def test_probe_distinguishes_geometry_from_intentional_clipping(tmp_path: Path) -> None:
    with _console_browser(tmp_path / "chrome", "about:blank", 800, 600) as browser:
        browser.evaluate(
            """document.body.innerHTML = `
              <style>
                button { width: 95px; height: 30px; }
                .cut { overflow: hidden; width: 35px; white-space: nowrap; }
              </style>
              <div class="cut" style="text-overflow:ellipsis">Truncated by design</div>
              <div class="cut" style="text-overflow:ellipsis"><span>Long title</span></div>
              <div class="cut" style="overflow:auto"><button>Scroll</button></div>
              <div style="height:24px;overflow:auto"><button>Row</button></div>
              <button>Footer</button>
              <div class="cut" hidden>Not displayed</div>
              <div class="cut" style="clip-path:inset(50%);width:1px">Screen reader</div>
              <div class="cut" style="clip-path:inset(50%);width:1px"><span>Column</span></div>
              <input size=5 value="Input scrolls horizontally">
              <button><span>Child</span></button>
              <button disabled>Disabled</button>
              <button id="covered">Trigger</button>
              <div class="ui-picker" data-variant="select" style="position:relative">
                <input>
                <div class="ui-picker-panel" style="position:absolute;inset:0">
                  <input type="search"><div role="listbox"></div>
                </div>
              </div>
              <div popover style="inset:0;margin:0;width:600px;height:100px">Popup</div>
            `; document.querySelector('[popover]').showPopover()"""
        )
        assert inspect_layout(browser) == []
        browser.evaluate(
            """document.querySelector('[popover]').hidePopover();
            document.body.innerHTML += `
              <div style="width:840px">Wide</div>
              <div class="cut">sensitive-synthetic-message</div>
              <div class="cut"><button>Clipped</button></div>
              <div class="cut"><span>Nested clipping example</span></div>
              <div style="height:0;overflow:auto"><input></div>
              <button style="position:fixed;right:-30px;top:120px">Outside</button>
              <button>Left</button><button style="margin-left:-12px">Right</button>
              <div style="position:relative">
                <button>Blocked</button>
                <div style="position:absolute;inset:0;background:red"></div>
              </div>
              <div role="menu" style="position:fixed;left:770px;width:100px">Menu</div>
            `"""
        )
        items = inspect_layout(browser)
        assert "sensitive-synthetic-message" not in str(items)
        assert {item["rule"]: item["severity"] for item in items} == {
            "page-overflow": "error",
            "text-overflow": "review",
            "control-overlap": "review",
            "control-clipped": "review",
            "control-bounds": "review",
            "text-clipped": "review",
            "text-bounds": "review",
            "collapsed-scroll-region": "error",
            "covered-control": "review",
            "overlay-bounds": "review",
        }
        assert all(item["target"] and item["evidence"] for item in items)


@pytest.mark.browser
def test_probe_checks_the_closed_selection_without_recording_its_value(tmp_path: Path) -> None:
    with _console_browser(tmp_path / "chrome", "about:blank", 800, 600) as browser:
        browser.evaluate(
            """document.body.innerHTML = `
              <style>
                select { appearance:base-select; width:72px; white-space:nowrap; overflow:clip; }
              </style>
              <select><option>Short</option><option>sensitive-synthetic-selection</option></select>
              <select style="text-overflow:ellipsis"><option>Intentional ellipsis</option></select>
              <select multiple><option selected>Scrollable list</option></select>
              <select style="position:absolute;top:900px"><option>Outside scene</option></select>
            `"""
        )
        assert inspect_layout(browser) == []
        browser.evaluate("document.querySelector('select').selectedIndex = 1")
        (finding,) = inspect_layout(browser)
        assert finding["rule"] == "select-overflow"
        assert finding["severity"] == "review"
        assert "sensitive-synthetic-selection" not in str(finding)


@pytest.mark.browser
def test_probe_distinguishes_lost_button_depth_from_scrollable_edges(tmp_path: Path) -> None:
    with _console_browser(tmp_path / "chrome", "about:blank", 800, 600) as browser:
        browser.evaluate(
            """document.body.innerHTML = `
              <style>
                div { overflow: auto; height: 30px; margin-bottom: 8px; }
                button { display: block; width: 250px; height: 30px; }
                .ui-btn { box-shadow: 0 2px black, inset 0 1px white, 0 3px 1px #333; }
              </style>
              <div style="padding-bottom:2px"><button class="ui-btn">Fits</button></div>
              <div style="padding-bottom:2px;padding-top:.4px">
                <button class="ui-btn">Rounding</button></div>
              <div><button class="ui-btn" style="box-shadow:none">Flat</button></div>
              <div><button class="ui-btn" style="box-shadow:0 3px inset">Inset</button></div>
              <div><button class="ui-btn" style="box-shadow:0 3px transparent">Clear</button></div>
              <div><button class="ui-btn" style="box-shadow:0 3px 1px black">Soft</button></div>
              <div><button class="ui-btn" style="position:fixed;right:0">Fixed</button></div>
              <div style="width:30px;overflow:hidden"><button disabled>Inactive</button></div>
              <div style="overflow:hidden"><section style="height:30px;overflow:auto">
                <button class="ui-btn">Scrollable</button><br>
              </section></div>
            `"""
        )
        assert inspect_layout(browser) == []
        browser.evaluate(
            """document.body.innerHTML += `
              <div><button class="ui-btn">sensitive-synthetic-label</button></div>
              <div style="width:30px;overflow:hidden">
                <button disabled class="ui-btn">Disabled</button></div>
              <div style="overflow:clip;padding-bottom:1px">
                <button class="ui-btn">Cut</button></div>
              <div id="feed"><section style="height:25px"></section>
                <button class="ui-btn">Last</button></div>
            `; document.querySelector('#feed').scrollTop = 10"""
        )
        assert len(inspect_layout(browser)) == 3
        browser.evaluate("document.querySelector('#feed').scrollTop = 25")
        items = inspect_layout(browser)
        assert "sensitive-synthetic-label" not in str(items)
        assert [(item["rule"], item["severity"]) for item in items] == [
            ("button-shadow-clipped", "review")
        ] * 4


def test_pixel_diff_marks_only_changed_pixels(tmp_path: Path) -> None:
    actual = tmp_path / "actual.png"
    approved = tmp_path / "approved.png"
    diff = tmp_path / "diff" / "scene.png"
    image = Image.new("RGBA", (4, 3), "white")
    image.save(approved)
    original = approved.read_bytes()
    image.convert("RGB").save(actual)
    assert compare_images(actual, approved, diff)["changed"] == 0
    assert not diff.exists()
    image.putpixel((0, 0), (254, 255, 255, 255))
    image.putpixel((0, 1), (255, 255, 255, 254))
    image.save(actual)
    assert compare_images(actual, approved, diff)["changed"] == 2
    with Image.open(diff) as marked:
        assert marked.getpixel((0, 0)) == marked.getpixel((0, 1)) != marked.getpixel((1, 0))
    Image.new("RGB", (3, 4), "white").save(actual)
    assert compare_images(actual, approved, diff)["changed"] == 6
    assert approved.read_bytes() == original
    sheet = tmp_path / "summary.png"
    contact_sheet([approved, actual, diff], sheet)
    with Image.open(sheet) as overview:
        assert overview.width > overview.height
