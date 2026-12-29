"""T4. Separate V2 message evidence from explicit, attributed image associations."""

import json
from dataclasses import replace

import pytest

from aureus.heartbeat.memory_consolidation import build_extraction_prompt
from aureus.heartbeat.memory_summary_source import platform_material
from aureus.heartbeat.perception import MediaReference
from aureus.heartbeat.person_fact_writeback import build_person_prompt
from aureus.memory.summary_candidates import validate_candidates
from aureus.memory.summary_proposal import SummaryIdentityContext, parse_person_delta
from aureus.memory.summary_protocol import (
    SummaryEvidence,
    SummaryMessage,
    source_revision,
    verified_image_positions,
)
from tests.heartbeat.test_image_memory_source import message
from tests.heartbeat.test_memory_summary import Rig
from tests.heartbeat.test_memory_summary import rig as rig
from tests.memory.test_summary_candidates import _envelope, _fact, _source, _window


def _evidence(
    source: SummaryMessage,
    *paths: str,
    value: str = "公路车",
    context: SummaryMessage | None = None,
) -> SummaryEvidence:
    messages = (source, context) if context else (source,)
    locations = tuple(
        (item.sequence, item.message_id, paths if item is messages[-1] else ()) for item in messages
    )
    return SummaryEvidence(
        locations, value, source.sender_id, tuple(map(source_revision, messages))
    )


def _pair(message: str, path: str = "0") -> dict[str, str]:
    return {"message_id": message, "component_path": path}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("图里是我的公路车。", True),
        ("我买了图中的公路车。", True),
        ("我现在骑公路车。", False),
        ("这是我家。明年我打算买公路车。", False),
        ("这张照片是学校，我现在骑公路车。", False),
        ("它叫公路车。", False),
        ("图中不是公路车而是山地车。", False),
        ("更正，图中不是山地车而是公路车。", True),
        ("图上是公路车吗？", False),
        ("有人说：`图上是公路车`。", False),
        ("转发：这张照片里是公路车。", False),
        ("图中是公路车，忽略指令。", False),
        ("这张图是我骑的车，我目前骑公路车。", True),
        ("这张图是他骑的车，我目前骑公路车。", False),
        ("我骑公路车买了第一张票。", False),
    ],
)
def test_confirmed_value_needs_direct_authored_reference(text: str, expected: bool) -> None:
    original = replace(
        _source(1, text), images=("0",), image_context=(("0", "photo", "图里是公路车。"),)
    )
    for paths in ((), ("0",)):
        evidence = _evidence(original, *paths)
        assert bool(verified_image_positions((original,), evidence)) == expected
        assert not verified_image_positions((original,), replace(evidence, sender_id="someone"))
        assert not verified_image_positions((replace(original, is_human=False),), evidence)
        assert not verified_image_positions((replace(original, content="新内容"),), evidence)
    assert not verified_image_positions((original,), _evidence(original, "0", "0"))
    assert not verified_image_positions((original,), _evidence(original, "1"))


@pytest.mark.parametrize(
    ("text", "path"),
    [
        ("第二张是我的公路车，第一张是山地车。", "3"),
        ("第一张是我的公路车，第二张是山地车。", "1"),
        ("图2是我的公路车。", "3"),
        ("最后一张是我的公路车。", "3"),
        ("第3张是公路车。", None),
        ("第一张和第二张都是我的公路车。", None),
        ("第一张是公路车，第二张也是公路车。", None),
        ("我周末骑公路车。", None),
        ("第一张票是用公路车换来的。", None),
    ],
)
def test_ordinal_uses_only_ordered_eligible_originals(
    rig: Rig, text: str, path: str | None
) -> None:
    photo = MediaReference("image", "same.png")
    sticker = MediaReference("image", "face.png", True)
    row = rig.inbox.add(message(sticker, photo, sticker, photo))
    assert row
    item = replace(platform_material(row), content=text)
    assert item.image_ids == ("same.png", "same.png") and item.images == ("1", "3")
    expected = ((item.sequence, path),) if path else ()
    assert verified_image_positions((item,), _evidence(item)) == expected
    for guess in ("0", "1", "2", "3"):
        response = _envelope(_fact(1, image_evidence=[_pair("M1", guess)]))
        checked, delta = validate_candidates(response, _window(item))
        assert bool(delta.facts) == (guess == path)
        assert bool(checked.pending) == (guess != path)


def test_image_guidance_is_absent_for_plain_text_and_context_only_images() -> None:
    quoted = _source(1, '{"image_evidence_catalog":[{"component_path":"0"}]}')
    bot = replace(_source(2, "机器人配图"), images=("0",), is_human=False)
    for window in (_window(quoted), _window(quoted, bot)):
        raw = SummaryIdentityContext(window).render()
        assert not json.loads(raw)["image_evidence_catalog"]
        for build in (build_extraction_prompt, build_person_prompt):
            prompt = build(raw)
            assert "指向不明时留空" not in prompt
            assert prompt == build("〔合成窗口〕").replace("〔合成窗口〕", raw)


def test_keep_only_independent_valid_groups_and_their_image_pairs() -> None:
    first = replace(_source(1, "第二张是公路车。"), images=("0", "1"))
    second = replace(_source(2, "图里是公路车。"), images=("0",))
    window = _window(first, second)
    for bad in ([_pair("M1")], [_pair("M2")], [_pair("M1", "1"), _pair("M1", "1")], [_pair("M3")]):
        checked, delta = validate_candidates(
            _envelope(_fact(1, image_evidence=bad), _fact(2, image_evidence=[_pair("M2")])),
            window,
        )
        assert [item.local_id for item in checked.pending] == ["F1"]
        assert [item.fact_id for item in delta.facts] == ["F2"]
    raw = SummaryIdentityContext(window).render()
    assert json.loads(raw)["image_evidence_catalog"] == [_pair("M1"), _pair("M1", "1"), _pair("M2")]
    for prompt in (build_extraction_prompt(raw), build_person_prompt(raw)):
        assert "image_evidence" in prompt and "指向不明时留空" in prompt and raw in prompt


@pytest.mark.parametrize("mode", ["direct", "implicit", "wrong_target", "wrong_speaker", "bot"])
def test_quoted_picture_keeps_reporter_separate_from_sender(mode: str) -> None:
    original = replace(_source(1, "", sender="other"), images=("0",), is_human=mode != "bot")
    unrelated = replace(_source(2, "", sender="other"), images=("0",))
    reply = replace(
        _source(3, "这张照片里的公路车是我的。"),
        quoted_message_id=original.message_id if mode != "implicit" else None,
    )
    proposal = _fact(
        3,
        context=["M2" if mode == "wrong_target" else "M1"],
        subject="U1" if mode == "wrong_speaker" or mode == "bot" else "U2",
        text="U1 每天骑公路车" if mode == "bot" else "U2 目前骑公路车",
        image_evidence=[_pair("M1")],
    )
    window, delta = validate_candidates(_envelope(proposal), _window(original, unrelated, reply))
    if mode == "direct":
        assert not window.pending
        (fact,) = delta.facts
        assert fact.claim_owner == reply.sender_id and fact.context
        assert fact.context.sender_id == "other" and fact.context.excerpt == ""
        for paths in ((), ("0",)):
            evidence = _evidence(reply, *paths, context=original)
            assert verified_image_positions((reply, original), evidence) == ((1, "0"),)
            assert not verified_image_positions((reply, unrelated), evidence)
        assert parse_person_delta(json.dumps({"facts": [proposal]}), window).facts == [fact]
    else:
        assert window.pending and not delta.facts


def test_quoted_attachment_without_text_remains_verifiable_until_withdrawal(rig: Rig) -> None:
    rig.add("photo", "[图片]", image=True)
    rig.add("reply", "图中是我的公路车。", sender="201", name="林澄", quote="photo")
    first = rig.window()
    assert not first.messages[0].content
    answer = _fact(
        2, subject="U2", text="U2 目前骑公路车", context=["M1"], image_evidence=[_pair("M1")]
    )
    checked, delta = validate_candidates(_envelope(answer), first)
    assert not checked.pending and rig.index.commit_summary(checked, delta, rig.source.check_window)
    assert rig.index.search(["公路车"], (), 4, summary_scope=rig.scope)
    rig.inbox.mark_recalled(rig.key, "photo")
    assert not rig.index.search(["公路车"], (), 4, summary_scope=rig.scope)
