"""从隔离构建的启动器提取纯渲染样本，用临时 Chrome 配置离线核验。"""

import argparse
import base64
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.append(str(HERE.parent / "3.66"))
from browser_ab import _chrome, _wait_until  # noqa: E402


def main() -> None:
    """采集各视口和偏好的渲染差异，不运行启动器或正式服务。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-File",
            str(ROOT / "tests/cli/launcher_page_samples.ps1"),
            "-LauncherAssembly",
            str(ROOT / "build/launcher-ui/Aureus.exe"),
        ],
        check=True,
        capture_output=True,
        encoding="utf-8",
    )
    samples = json.loads(result.stdout)
    metrics = []
    with (
        TemporaryDirectory(dir=ROOT / "build/launcher-ui", ignore_cleanup_errors=True) as profile,
        _chrome(args.chrome, Path(profile)) as browser,
    ):
        browser.evaluate("""document.body.style.margin='0';
          const frame = document.createElement('iframe');
          frame.setAttribute('sandbox', 'allow-same-origin');
          frame.style.cssText='position:fixed;inset:0;width:100%;height:100%;border:none';
          document.body.append(frame);""")
        for mode, markup in samples.items():
            browser.evaluate(f"frame.srcdoc = {json.dumps(markup)}; true")
            selector = f"!!frame.contentDocument?.querySelector('main.{mode}')"
            _wait_until(lambda probe=selector: browser.evaluate(probe), mode)
            for width, height in [(375, 812), (1280, 900)]:
                browser._command(
                    "Emulation.setDeviceMetricsOverride",
                    width=width,
                    height=height,
                    deviceScaleFactor=1,
                    mobile=False,
                )
                for theme in ["light", "dark"]:
                    motions = (
                        ["no-preference", "reduce"] if mode == "loading" else ["no-preference"]
                    )
                    for motion in motions:
                        browser._command(
                            "Emulation.setEmulatedMedia",
                            features=[
                                {"name": "prefers-color-scheme", "value": theme},
                                {"name": "prefers-reduced-motion", "value": motion},
                            ],
                        )
                        browser.evaluate(f"document.documentElement.style.colorScheme='{theme}'")
                        reading = browser.evaluate("""(async () => {
                            const win = frame.contentWindow, doc = frame.contentDocument;
                            await new Promise(done => win.requestAnimationFrame(done));
                            const box = doc.querySelector('main').getBoundingClientRect();
                            const style = win.getComputedStyle(doc.body);
                            const cycles = doc.getAnimations();
                            const phases = [0,750].map(time => {
                                for (const cycle of cycles){cycle.pause();cycle.currentTime=time;}
                                return [...doc.querySelectorAll('.segments i')].map(cell =>
                                    win.getComputedStyle(cell).backgroundColor);
                            });
                            return {width: win.innerWidth, height: win.innerHeight,
                                scrollWidth: doc.documentElement.scrollWidth,
                                offsetX:(box.left+box.right-win.innerWidth)/2,
                                offsetY:(box.top+box.bottom-win.innerHeight)/2,
                                background:style.backgroundColor, text:style.color,
                                animations:cycles.length,
                                progressChanges:phases[0].join()!=phases[1].join(),
                                differentColors:new Set(phases[1]).size,
                                externalRequests:win.performance.getEntriesByType('resource')
                                    .filter(entry => /^https?:/.test(entry.name)).length};
                        })()""")
                        animated = mode == "loading" and motion != "reduce"
                        assert reading["width"] == reading["scrollWidth"] == width, reading
                        assert max(abs(reading["offsetX"]), abs(reading["offsetY"])) <= 1, reading
                        assert reading["externalRequests"] == 0 and reading["height"] == height
                        assert reading["animations"] == (17 if animated else 0), reading
                        assert reading["progressChanges"] == animated, reading
                        if mode in {"ready", "loading"} and not animated:
                            assert reading["differentColors"] == 1
                        assert reading["background"] == (
                            "rgb(46, 52, 54)" if theme == "dark" else "rgb(253, 246, 227)"
                        )
                        metrics.append(dict(mode=mode, theme=theme, motion=motion, **reading))
                        if mode == "loading" or (width, theme) == (375, "dark"):
                            name = f"{mode}-{width}-{theme}-{motion}.png"
                            image = browser._command("Page.captureScreenshot", format="png")["data"]
                            (args.output / name).write_bytes(base64.b64decode(image))
        assert not browser.errors, browser.errors
        summary = dict(browser=browser.version, samples=metrics)
    (args.output / "metrics.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"{len(metrics)} synthetic renders passed")


if __name__ == "__main__":
    main()
