"""Audit console screenshots and layout on synthetic loopback fixtures."""

import argparse
import json
import sys
import tempfile
import traceback
from base64 import b64decode
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tests.web.browser_harness import Browser

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

PROFILES = {
    "narrow": (390, 844, 1, "light"),
    "normal": (1280, 800, 1.25, "dark"),
    "small": (640, 480, 1, "light"),
    "large": (1600, 1000, 1.5, "light"),
    "hidpi": (960, 640, 2, "dark"),
}
DEEP_PROFILES = ("narrow", "normal", "small")


def write_index(output: Path, groups: list[str] | None = None) -> Path:
    """Link run evidence without copying exceptions or rendered content into Markdown."""
    if groups is None:
        groups = [
            f"{profile}-{theme}"
            for profile in PROFILES
            for theme in ("light", "dark")
            if (output / f"{profile}-{theme}").is_dir()
        ]
    rows = [
        "| 分组与报告 | 图集 | 截图 | 异常 | 布局缺陷 | 复核提示 | 需查看的截图 |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    scenes = errors = defects = review = 0
    for group in groups:
        folder = output / group
        report = folder / "report.json"
        if not report.is_file():
            rows.append(f"| {group} | **缺少报告** | 0 | 1 | — | — | — |")
            errors += 1
            continue
        data = json.loads(report.read_text(encoding="utf-8"))
        sheets = " ".join(
            f"[{i}]({group}/{sheet.name})"
            for i, sheet in enumerate(sorted(folder.glob("sheet-*.png")), 1)
        )
        flagged = []
        for scene in data["scenes"]:
            name = scene["name"]
            changed = scene.get("comparison", {}).get("changed")
            if scene["findings"] or scene.get("failed") or changed:
                flagged.append(f"[{name}]({group}/{name}.png)")
                if changed:
                    flagged.append(f"[差异]({group}/diff/{name}.png)")
        count = len(data["scenes"])
        failures = len(data["errors"])
        scenes += count
        errors += failures
        defects += data["defects"]
        review += data["review"]
        rows.append(
            f"| [{group}]({group}/report.json) {data['width']}×{data['height']} "
            f"@{data['scale']}× | {sheets or '—'} | {count} | {failures} | "
            f"{data['defects']} | {data['review']} | {' '.join(flagged) or '—'} |"
        )
    title = "巡检失败" if errors or defects or not scenes else "巡检结果"
    rows.append(f"| 共 {len(groups)} 组 | | {scenes} | {errors} | {defects} | {review} | |")
    index = output / "index.md"
    index.write_text(f"# {title}\n\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return index


def _audit(
    output: Path, reference: Path | None, profile: str, theme: str, scope: str, smoke: bool
) -> bool:
    import pytest

    from tests.web.audit_probe import compare_images, contact_sheet, inspect_layout

    width, height, scale, _ = PROFILES[profile]
    target = output / f"{profile}-{theme}"
    target.mkdir()
    records: list[dict[str, object]] = []
    errors: list[str] = []
    images: list[Path] = []
    severity: list[str] = []

    def capture(browser: "Browser", name: str) -> None:
        image = target / f"{name}.png"
        if image.exists():
            raise ValueError(f"Duplicate scene: {name}")
        metrics = browser.evaluate("""(async () => {
          await document.fonts.ready;
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          return [innerWidth,innerHeight,devicePixelRatio,document.documentElement.dataset.theme];
        })()""")
        if metrics != [width, height, scale, theme]:
            raise ValueError(f"{name}: unexpected viewport or theme {metrics}")
        shot = browser.command("Page.captureScreenshot", format="png")
        image.write_bytes(b64decode(shot["data"]))
        images.append(image)
        findings = inspect_layout(browser)
        regions = browser.evaluate("""(() => {
          const root = document.querySelector('dialog:modal') || document;
          const selector = '.ui-empty,.ui-region-feedback:not([data-phase=idle])';
          return [...root.querySelectorAll(selector)]
            .filter(node => node.getClientRects().length && !node.closest('[inert]'))
            .map(node => node.dataset.phase || (node.role === 'alert' ? 'error' : 'empty'));
        })()""")
        record: dict[str, object] = {
            "name": name,
            "path": browser.evaluate("location.pathname"),
            "regions": regions,
            "findings": findings,
        }
        records.append(record)
        previous_errors = len(errors)
        if (
            not name.startswith("deep-")
            and isinstance(regions, list)
            and {"error", "pending", "uncertain"}.intersection(regions)
        ):
            errors.append(f"Unexpected feedback on {name}: {regions}")
        severity.extend(str(item["severity"]) for item in findings)
        if reference:
            approved = reference / target.name / image.name
            if not approved.is_file():
                errors.append(f"Missing reference: {approved}")
            else:
                comparison = compare_images(image, approved, target / "diff" / image.name)
                record["comparison"] = comparison
                if comparison["changed"]:
                    errors.append(f"Changed screenshot: {name} ({comparison['changed']} px)")
        if len(errors) > previous_errors:
            record["failed"] = True

    for suite in ("pages", "deep"):
        if scope not in ("all", "full", suite):
            continue
        if scope == "all" and suite == "deep" and (smoke or profile not in DEEP_PROFILES):
            continue
        print(f"{target.name} {suite}", flush=True)
        start_count = len(records)
        try:
            with tempfile.TemporaryDirectory(dir=output) as scratch:
                params = (Path(scratch), width, height, scale, theme == "dark", capture)
                if suite == "pages":
                    from tests.web.audit_pages import run_pages

                    run_pages(*params, smoke)
                else:
                    from tests.web.audit_scenarios import run_scenarios

                    run_scenarios(*params)
            if len(records) == start_count:
                errors.append(f"No captures for {suite}")
        except (Exception, pytest.skip.Exception):
            errors.append(traceback.format_exc())
    for start in range(0, len(images), 16):
        contact_sheet(images[start : start + 16], target / f"sheet-{start // 16 + 1}.png")
    report = {
        "width": width,
        "height": height,
        "scale": scale,
        "theme": theme,
        "scenes": records,
        "errors": errors,
        "defects": severity.count("error"),
        "review": severity.count("review"),
    }
    (target / "report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(
        f"{target.name}: {len(records)} scenes, {report['defects']} defects, "
        f"{report['review']} review, {len(errors)} errors",
        flush=True,
    )
    return bool(records) and not errors and not report["defects"]


def main() -> int:
    """Collect fresh evidence and return nonzero on defects, missing data or differences."""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--scope",
        choices=("all", "pages", "deep"),
        help="默认巡检所有固定页，并在 narrow、normal 和 small 下运行深层交互。",
    )
    parser.add_argument("--profile", choices=PROFILES, help="只运行指定尺寸和像素倍率。")
    parser.add_argument("--theme", choices=("light", "dark", "both"), help="覆盖尺寸预设的主题。")
    parser.add_argument("--smoke", action="store_true", help="只检查七个页面，默认使用 narrow。")
    parser.add_argument(
        "--full", action="store_true", help="五种尺寸、双主题的全部固定页和深层交互。"
    )
    parser.add_argument("--output", type=Path, help="新建的输出目录，默认位于 build/ui-audit 下。")
    parser.add_argument("--reference", type=Path, help="逐像素比对已审核的同配置截图目录。")
    args = parser.parse_args()
    if args.full:
        if args.smoke or args.theme or args.scope or args.profile:
            parser.error("--full 不能与 --smoke、--theme、--scope 或 --profile 同时使用")
        args.scope = "full"
        args.theme = "both"
    if args.smoke and args.scope == "deep":
        parser.error("--smoke requires the fixed page suite")
    if args.reference and not args.reference.is_dir():
        parser.error("Reference directory does not exist")
    if args.output:
        output = args.output
        if output.exists():
            parser.error("Output directory must be new")
        output.mkdir(parents=True)
    else:
        parent = ROOT / "build" / "ui-audit"
        parent.mkdir(parents=True, exist_ok=True)
        output = Path(tempfile.mkdtemp(dir=parent, prefix="run-"))
    print(output, flush=True)
    profiles = list(PROFILES)
    if args.profile:
        profiles = [args.profile]
    elif args.smoke:
        profiles = ["narrow"]
    elif args.scope == "deep":
        profiles = list(DEEP_PROFILES)
    matrix = []
    for profile in profiles:
        themes = ["light", "dark"] if args.theme == "both" else [args.theme or PROFILES[profile][3]]
        matrix.extend((profile, theme) for theme in themes)
    success = True
    try:
        for profile, theme in matrix:
            success &= _audit(
                output, args.reference, profile, theme, args.scope or "all", args.smoke
            )
    finally:
        print(write_index(output, [f"{profile}-{theme}" for profile, theme in matrix]), flush=True)
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
