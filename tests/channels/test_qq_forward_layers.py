"""D496 private forward projections and immutable source matching."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from aureus.channels.onebot import decode_message, read_message_segments
from aureus.channels.qq_rich import forward_layer
from aureus.common import ManualClock
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import (
    FORWARD_UNAVAILABLE,
    FORWARD_UNSUPPORTED,
    MAX_FORWARD_DEPTH,
    ForwardLayer,
    ForwardMediaSlot,
    MediaReference,
    MessageComponent,
    same_image_source,
    select_forward_layer,
)
from aureus.web.inbox_history import inbox_message
from tests.channels.test_qq_components import segment
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, event
from tests.web.test_timeline_api import NOW


def test_nested_cards_are_private_and_persist_in_order(tmp_path: Path) -> None:
    detail = {"resid": "UVEt//76AA==", "id": "wrong", "content": [{"message": "fake"}]}
    card = segment(
        "json", data=json.dumps({"app": "com.tencent.multimsg", "meta": {"detail": detail}})
    )
    xml = segment("xml", data='<msg serviceID="35" m_resid="opaque"><title>fake</title></msg>')
    inline = segment(
        "node",
        name="子作者",
        content=[segment("image", file="quoted"), segment("forward", id="native", resid="wrong")],
    )
    outer = segment(
        "forward",
        content=[
            segment(
                "node",
                name="作者",
                content=[
                    segment("at", qq=str(ACCOUNT)),
                    segment("reply", id="42"),
                    segment("other", data="hidden"),
                    card,
                    xml,
                    inline,
                ],
            )
        ],
    )
    message = decode_message(
        event(123, 3001, [segment("image", file="direct"), outer, xml], group=GROUP), str(ACCOUNT)
    )
    assert message is not None and not message.mentioned and not message.quoted_message_id
    assert message.content == "[合并转发] …[合并转发] …"
    _, original, reference = message.components
    assert reference.forward_id == "opaque" and reference.text == FORWARD_UNAVAILABLE
    assert original.text and original.text.startswith("作者：[提及他人][回复消息][不支持的内容]")
    assert "追加 3" in original.text
    assert original.attachment_indices == (1,)
    assert message.attachments[1].forward_sender == "子作者"
    assert original.forward_children == (
        ForwardLayer(FORWARD_UNAVAILABLE, "UVEt//76AA=="),
        ForwardLayer(FORWARD_UNAVAILABLE, "opaque"),
        ForwardLayer(
            "子作者：[图片·附件 2][嵌套合并转发 1，向 path 末尾追加 1 查看]",
            None,
            (ForwardLayer(FORWARD_UNAVAILABLE, "native"),),
            media_slots=(ForwardMediaSlot(len("子作者："), len("子作者：[图片·附件 2]"), 1),),
        ),
    )
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    row = store.archive(message, sender_name="", conversation_name="", notice=False)
    assert row is not None
    [reopened] = store.list_messages(row.conversation)
    assert reopened.perception.components == message.components
    assert reopened.perception.components[2].forward_id == "opaque"
    projection = inbox_message(reopened)
    card_view = projection["components"][2]
    assert card_view["kind"] == "forward" and card_view["text"] == FORWARD_UNAVAILABLE
    public = str(projection)
    for private in (
        "forward_id",
        "forward_children",
        "media_slots",
        "UVEt//76AA==",
        "opaque",
        "fake",
        "native",
        "子作者",
        "hidden",
    ):
        assert private not in public


@pytest.mark.parametrize(
    "raw",
    [
        '<msg serviceID="35" m_resid="bad">',
        '<msg serviceID="34" m_resid="bad"/>',
        '<msg serviceID="35" m_resid="https://example.invalid"/>',
        '<!DOCTYPE msg [<!ENTITY t "bad">]><msg serviceID="35" m_resid="&t;"/>',
        '<msg serviceID="35" m_resid="bad">' + ("x" * 32768) + "</msg>",
    ],
)
def test_malformed_or_untrusted_xml_never_supplies_a_ticket(raw: str) -> None:
    text, _, _, _, (component,) = read_message_segments([segment("xml", data=raw)], str(ACCOUNT))
    assert not component.forward_id and "bad" not in text


@pytest.mark.parametrize(
    "nodes", [[None], [{"message": [segment("unknown")]}], [{"message": " "}], 1]
)
def test_unsupported_nodes_are_distinct_from_empty_results(nodes: object) -> None:
    assert forward_layer(nodes, []).text == FORWARD_UNSUPPORTED
    assert forward_layer([], []).text == FORWARD_UNAVAILABLE


def test_depth_limit_and_reference_cycles_are_path_local() -> None:
    nodes: list[object] = []
    nodes.append(segment("node", content=[segment("forward", content=nodes)]))
    layer = forward_layer(nodes, [])
    for _ in range(MAX_FORWARD_DEPTH):
        (layer,) = layer.children
    assert not layer.children and "上限" in layer.text and "追加" not in layer.text
    child = ForwardLayer("引文", "child", (ForwardLayer(FORWARD_UNAVAILABLE, "root"),))
    card = MessageComponent(
        "forward", 0, text="引文", forward_id="root", forward_children=(child, child)
    )
    assert select_forward_layer(card, (2,)) == child
    for path in ((1, 1), (1,) * 6, (3,), (True,), (-1,)):
        assert isinstance(select_forward_layer(card, path), str)


def test_image_source_only_accepts_completion_of_pending_children() -> None:
    outer = segment(
        "forward",
        content=[
            segment(
                "node", content=[segment("forward", id="child"), segment("node", content="原文")]
            )
        ],
    )
    message = decode_message(event(123, 3001, [outer], group=GROUP), str(ACCOUNT))
    assert message is not None
    (card,) = message.components
    assert card.forward_children
    pending, fixed = card.forward_children
    quoted = MediaReference("image", "quoted", forward_sender="作者")
    resolved = replace(pending, text="作者：[图片·附件 1]")
    updated = replace(card, forward_children=(resolved, fixed), attachment_indices=(0,))
    current = replace(message, components=(updated,), attachments=(quoted,))
    assert same_image_source(current, message)
    assert not same_image_source(
        replace(current, attachments=(replace(quoted, forward_sender=""),)), message
    )
    for edit in (
        replace(updated, text="改写"),
        replace(updated, forward_children=(resolved, replace(fixed, text="改写"))),
        replace(updated, forward_children=(replace(resolved, forward_id="other"), fixed)),
    ):
        assert not same_image_source(replace(current, components=(edit,)), message)


@pytest.mark.parametrize("content", ["preview", [{"message": [segment("unknown")]}]])
def test_native_ticket_survives_a_display_only_preview(content: object) -> None:
    native = segment("forward", id="ticket", content=content)
    node = segment("node", id="123")
    outer = segment("forward", content=[segment("node", content=[native, node])])
    _, _, _, _, (root, parent) = read_message_segments([native, outer], str(ACCOUNT))
    assert root.forward_id == "ticket" and root.text == FORWARD_UNAVAILABLE
    assert parent.forward_children == (
        ForwardLayer(FORWARD_UNAVAILABLE, "ticket"),
        ForwardLayer(FORWARD_UNSUPPORTED),
    )
    assert forward_layer(content, []).text == FORWARD_UNSUPPORTED


@pytest.mark.parametrize(
    "card",
    [
        segment("xml", data='<msg serviceID="35" m_resid="secret"/>'),
        segment("json", app="com.tencent.multimsg", meta={"detail": {"resid": "secret"}}),
    ],
)
def test_nested_official_card_has_a_folded_preview(card: object) -> None:
    outer = segment("forward", content=[segment("node", content=[card])])
    text, *_ = read_message_segments([outer], str(ACCOUNT))
    assert text == "[合并转发] [转发]…"
