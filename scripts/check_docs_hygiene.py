"""核心工程文档防膨胀检查门禁（D311）。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

HANDOFF_MAX_LINES = 120
ROADMAP_MAX_LINES = 420
DECISIONS_MAX_ACTIVE_ENTRIES = 130

_DATE_LOG_LINE = re.compile(r"^20\d{2}-\d{2}-\d{2}\b")
_DECISION_HEADING = re.compile(r"^###\s+D\d+\b")


def check_docs_hygiene(root: Path = PROJECT_ROOT) -> list[str]:
    """检查核心文档是否符合 D311 防膨胀与换行约定，返回错误列表。"""
    errors: list[str] = []
    docs = root / "docs"

    handoff = docs / "handoff.md"
    if not handoff.is_file():
        errors.append("缺少 docs/handoff.md。")
    else:
        lines = handoff.read_text(encoding="utf-8").splitlines()
        if len(lines) > HANDOFF_MAX_LINES:
            errors.append(
                f"docs/handoff.md 当前 {len(lines)} 行，超过上限 {HANDOFF_MAX_LINES} 行；"
                "请重写为精简当前态，不要只追加历史流水账。"
            )

    roadmap = docs / "08-roadmap.md"
    if not roadmap.is_file():
        errors.append("缺少 docs/08-roadmap.md。")
    else:
        lines = roadmap.read_text(encoding="utf-8").splitlines()
        if len(lines) > ROADMAP_MAX_LINES:
            errors.append(
                f"docs/08-roadmap.md 当前 {len(lines)} 行，超过上限 {ROADMAP_MAX_LINES} 行；"
                "请清理过程流水账并浓缩为阶段里程碑表。"
            )
        for lineno, line in enumerate(lines, 1):
            if _DATE_LOG_LINE.match(line):
                errors.append(
                    f"docs/08-roadmap.md:{lineno} 发现以日期开头的非表格流水账段落，"
                    "请移至任务单或 git 历史。"
                )

    decisions = docs / "10-decisions.md"
    archive = docs / "decisions-archive-d1-d200.md"
    if not archive.is_file():
        errors.append("缺少归档卷 docs/decisions-archive-d1-d200.md。")
    if not decisions.is_file():
        errors.append("缺少 docs/10-decisions.md。")
    else:
        raw = decisions.read_bytes()
        lf_only = raw.count(b"\n") - raw.count(b"\r\n")
        if lf_only > 0:
            errors.append(
                f"docs/10-decisions.md 存在 {lf_only} 处非 CRLF 换行，请保持全文件 CRLF。"
            )
        lines = raw.decode("utf-8").splitlines()
        active_count = sum(1 for line in lines if _DECISION_HEADING.match(line))
        if active_count > DECISIONS_MAX_ACTIVE_ENTRIES:
            errors.append(
                f"docs/10-decisions.md 当前包含 {active_count} 条活跃决策，"
                f"超过上限 {DECISIONS_MAX_ACTIVE_ENTRIES} 条；请按每百条归档一卷。"
            )

    return errors


def main() -> int:
    """运行文档防膨胀检查并输出结果。"""
    errors = check_docs_hygiene()
    if errors:
        for err in errors:
            print(f"[docs-hygiene] {err}", file=sys.stderr)
        return 1
    print("[docs-hygiene] 全部核心文档检查通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
