"""R66: follow synthetic imports from preview through display and shared replies."""

from pathlib import Path

import pytest

from aureus.web.expression_cluster_grants import ExpressionClusterDisplay
from tests.web.test_learning_workbench_api import _client


@pytest.mark.parametrize("attributed", [True, False])
def test_import_attribution_and_display_do_not_restrict_shared_replies(
    tmp_path: Path, attributed: bool
) -> None:
    client, service, scopes = _client(tmp_path)
    language = service.language
    assert language is not None
    origin = "source-a" if attributed else ""
    with client:
        text = "/api/webui/learning/text"
        [chunk] = client.post(text + "/prepare", json={"text": "合成比赛结果"}).json()["chunks"]
        [candidate] = client.post(
            text + "/extract", json={"kind": "expression", "text": chunk}
        ).json()["candidates"]
        assert not language.expression_pool()
        expression = {
            **({"chat_id": origin} if attributed else {"is_global": True}),
            "expressions": [
                {
                    "situation": candidate["title"],
                    "style": candidate["description"],
                    "count": 1,
                    "checked": True,
                }
            ],
        }
        jargon = {
            "is_global": not attributed,
            "target_session_ids": [origin] if attributed else [],
            "conflict_strategy": "skip",
            "jargons": [
                {
                    "content": "合成梗",
                    "meaning": "比赛完成",
                    "is_jargon": True,
                    "is_complete": True,
                    "is_global": not attributed,
                    "created_by": "MANUAL",
                }
            ],
        }
        for kind, payload in (("expression", expression), ("jargon", jargon)):
            path = f"/api/webui/{kind}"
            for count in (1, 0):
                response = client.post(path + "/import", json=payload)
                assert response.is_success, response.text
                assert response.json()["imported_count"] == count
            [row] = client.get(path + "/list").json()["data"]
            assert row["chat_id" if kind == "expression" else "session_id"] == origin
        assert "合成梗" in language.jargon_reference(["合成梗"], conversation_key="source-b")
        [entry] = language.expression_pool()
        key = entry.entry_key
        display = ExpressionClusterDisplay(tmp_path / "shared.db", language)
        allowed = frozenset(scopes)
        version, granted = display.selection(key, allowed)
        assert version is not None and not granted
        assert display.set_grant(key, version, allowed, lambda: True)
        assert display.access(allowed) == {key: version}
        assert display.set_grant(key, None, allowed, lambda: True)
        assert not display.access(allowed)
        assert candidate["description"] in language.expression_reference(
            "庆祝", "庆祝", (), "fixture", conversation_key="source-b"
        )
