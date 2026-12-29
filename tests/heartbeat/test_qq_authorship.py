"""Verify QQ component boundaries across profile facts and language learning."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from aureus.channels.onebot import read_message_segments
from aureus.common import ManualClock
from aureus.core import runtime
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.language_runner import learning_evidence_current
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.memory import LanguageKind, parse_delta
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_judging_flow import NOW
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig
from tests.test_exploration_runtime import _paths
from tests.test_language_runtime import enable_learning

_OTHER = "我住在晴桂巷。"
_COMMENT = "我住在海棠路。"
_IMAGE = {"type": "image", "data": {"file": "a.png"}}
_FORWARD = {
    "type": "forward",
    "data": {
        "content": [
            {
                "sender": {"nickname": "小乙"},
                "content": [{"type": "text", "data": {"text": _OTHER}}, _IMAGE],
            }
        ]
    },
}
_CARD = {"type": "json", "data": {"data": json.dumps({"title": _OTHER})}}


def _message(identifier: str, segments: list[object]) -> Perception:
    body, _, _, attachments, components = read_message_segments(segments, "100")
    return Perception(
        "qq",
        "200",
        body,
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        source_message_id=identifier,
        route=MessageRoute("100", "group", "300", identifier),
        attachments=attachments,
        components=components,
    )


@pytest.mark.parametrize("segment", [_FORWARD, _CARD])
@pytest.mark.parametrize("comment", ["", _COMMENT])
def test_summary_uses_only_the_authors_own_comment(rig: Rig, segment: object, comment: str) -> None:
    source = _message(
        "m1",
        [
            segment,
            {"type": "at", "data": {"qq": "123"}},
            {"type": "text", "data": {"text": comment}},
        ],
    )
    row = rig.inbox.add(source, sender_name="阿青")
    assert row is not None
    assert _OTHER in (row.perception.components[0].text or "")
    assert (_OTHER in row.perception.content) is (segment == _CARD)
    rig.add("m2", "上下文")
    window = rig.window()
    with pytest.raises(ValueError, match="证据片段"):
        parse_delta(_answer("晴桂巷", _OTHER), window)
    assert window.messages[0].content == comment
    if comment:
        delta = parse_delta(_answer("海棠路", _COMMENT), window)
        assert rig.index.commit_summary(window, delta, rig.source.check_window)
        assert rig.index.summary_reference(rig.scope)[2][0].value == "海棠路"


def test_forward_attachment_cannot_be_cited_as_original_media(rig: Rig) -> None:
    source = _message("m1", [_FORWARD, {"type": "text", "data": {"text": _COMMENT}}, _IMAGE])
    assert rig.inbox.add(source, sender_name="阿青")
    rig.add("m2", "上下文")
    window = rig.window()
    assert window.messages[0].images == ("1",)
    with pytest.raises(ValueError, match="图片"):
        parse_delta(_answer("海棠路", _COMMENT, image=("m1", "0")), window)
    delta = parse_delta(_answer("海棠路", _COMMENT, image=("m1", "1")), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    assert rig.index.summary_reference(rig.scope)[2]


def test_legacy_mixed_fact_requires_value_in_the_actual_comment(rig: Rig) -> None:
    source = _message("m1", [_FORWARD, {"type": "text", "data": {"text": _COMMENT}}])
    assert rig.inbox.add(source, sender_name="阿青")
    rig.add("m2", "上下文")
    window = rig.window()
    # Reproduce the old projection without modifying the original.
    old = replace(
        window,
        messages=(replace(window.messages[0], content=_OTHER + source.content), window.messages[1]),
    )
    delta = parse_delta(_answer("晴桂巷", _OTHER), old)
    assert rig.index.commit_summary(old, delta, lambda *_: True)
    assert rig.index.summary_reference(rig.scope)[1:] == ((), ())


def test_mixed_comment_can_support_a_later_confirmation(rig: Rig) -> None:
    source = _message("m1", [_FORWARD, {"type": "text", "data": {"text": _COMMENT}}])
    assert rig.inbox.add(source, sender_name="阿青")
    rig.add("m2", "没错。")
    window = rig.window()
    proposal = json.loads(_answer("海棠路", "没错。", message="m2"))
    proposal["facts"][0]["context"] = {
        "message_id": "m1",
        "sender_id": "200",
        "excerpt": _COMMENT,
    }
    delta = parse_delta(json.dumps(proposal), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    assert rig.index.summary_reference(rig.scope)[2][0].value == "海棠路"


@pytest.mark.asyncio
@pytest.mark.parametrize("focus", [False, True])
async def test_inbox_learning_counts_only_authored_text(tmp_path: Path, focus: bool) -> None:
    paths = _paths(tmp_path)
    paths.runtime_config_file.write_text(
        f"[heartbeat]\nfocus_working_memory_enabled = {str(focus).lower()}\n"
        '[qq]\nenabled = true\naccount_id = "100"\nendpoint = "ws://127.0.0.1:1"\n',
        encoding="utf-8",
    )
    with runtime.open_core(
        paths, clock=ManualClock(NOW), fake_organs=True, to_console=False
    ) as core:
        heart, store, inbox = core.heartbeat, core.language, core.inbox_store
        assert store and inbox
        scope = ConversationKey("qq", "100", "group", "300").language_scope_key()
        await enable_learning(heart, scope)
        heart.wake_up()
        try:
            for i, segment in enumerate((_FORWARD, _CARD, _FORWARD, _CARD)):
                source = _message(
                    str(i),
                    [segment] if i < 2 else [segment, {"type": "text", "data": {"text": _COMMENT}}],
                )
                row = inbox.add(source)
                assert row is not None
                heart._submit_inbox([row])
            await heart._take_in_perceptions()
            for kind in LanguageKind:
                samples = heart._language_learners[scope, kind].pending.snapshot()
                assert [s.content for s in samples] == [_COMMENT] * 2
            samples = await heart._language_learners[scope, LanguageKind.JARGON].batch(store)
            assert core.memory is not None
            with core.memory.read_connection() as conn:
                assert not learning_evidence_current(scope, "inbox:1", 1, conn)
            store.observe(samples, ())
            assert store.merge_frequency_terms(scope, samples) == 1
            assert store.frequency_terms(scope) == (("我住在海棠路", 2, 2),)
        finally:
            await heart.shut_down()
