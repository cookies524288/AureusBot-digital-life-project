"""策展报告只向已登录的本机维护者提供结构化摘要。"""

import json
from pathlib import Path

from aureus.common.sqlite import write_transaction
from aureus.heartbeat.language_curation import CURATION_REPORT_ITEM_LIMIT
from tests.web.config_rig import ConfigRig

_PATH = "/api/resources/memory/curation-reports"


def test_curation_reports_auth_pagination_and_private_fields(tmp_path: Path) -> None:
    rig = ConfigRig(tmp_path)
    try:
        assert rig.client.get(_PATH).status_code == 401
        rig.log_in()
        assert rig.client.get(_PATH, headers={"Origin": "http://elsewhere"}).status_code == 403
        assert rig.client.get(_PATH).json() == {
            "enabled": True,
            "items": [],
            "total": 0,
            "next_offset": None,
        }
        private = {
            "key": "合成会话的来源键",
            "keep": "合成会话的保留项",
            "description": "合成原文和视觉描述",
            "future_field": "合成待授权字段",
        }
        with write_transaction(rig.paths.database_file, operation="test.curation") as conn:
            for run_id, kind, mode, counts, items in (
                (
                    "a",
                    "expression",
                    "report",
                    (5, 1, 2, 0, 0),
                    [
                        {**private, "reason": "duplicate"},
                        {**private, "reason": "persona"},
                        {**private, "reason": "stale_review"},
                        {**private, "reason": "未识别的合成文本"},
                    ],
                ),
                (
                    "b",
                    "jargon",
                    "apply",
                    (2, 0, 0, 0, 2),
                    [
                        {**private, "passed": "True", "evidence_count": "2"},
                        {**private, "passed": "False", "evidence_count": "1"},
                        {**private, "passed": "True", "evidence_count": "合成原文"},
                    ],
                ),
                (
                    "c",
                    "emoji",
                    "report",
                    (3, 1, 1, 1, 0),
                    [{**private, "reason": "enriched"}]
                    + [{**private, "reason": "duplicate"}] * CURATION_REPORT_ITEM_LIMIT,
                ),
            ):
                conn.execute(
                    "INSERT INTO curation_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (run_id, mode, kind, *counts, json.dumps(items), rig.clock.now().isoformat()),
                )
        page = rig.client.get(_PATH, params={"limit": 2}, headers={"Origin": "http://testserver"})
        assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
        data = page.json()
        assert data["total"] == 3 and data["next_offset"] == 2
        emoji, jargon = data["items"]
        assert emoji["kind"] == "emoji" and emoji["enriched"] == 1
        assert emoji["items"] == [{"outcome": "enriched"}] + [{"outcome": "duplicate"}] * (
            CURATION_REPORT_ITEM_LIMIT - 1
        )
        assert jargon == {
            "run_id": "b",
            "kind": "jargon",
            "mode": "apply",
            "recorded_at": rig.clock.now().isoformat(),
            "scanned": 2,
            "merged": 0,
            "disabled": 0,
            "enriched": 0,
            "reverified": 2,
            "items": [
                {"outcome": "passed", "evidence_count": 2},
                {"outcome": "failed", "evidence_count": 1},
            ],
        }
        last = rig.client.get(_PATH, params={"offset": 2, "limit": 2})
        assert last.status_code == 200
        assert last.json()["next_offset"] is None
        [expression] = last.json()["items"]
        assert expression["kind"] == "expression" and expression["disabled"] == 2
        assert expression["items"] == [
            {"outcome": "duplicate"},
            {"outcome": "persona"},
            {"outcome": "stale_review"},
        ]
        for response in (page, last):
            assert all(value not in response.text for value in private.values())
            assert "未识别的合成文本" not in response.text
        assert rig.client.get(_PATH, params={"limit": 101}).status_code == 422
    finally:
        rig.close()
