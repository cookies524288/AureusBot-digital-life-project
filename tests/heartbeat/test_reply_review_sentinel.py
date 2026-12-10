"""严格解析和清理回复再审标记。"""

from aureus.heartbeat.conversation_delivery import _review_block, _strip_review_markers


def test_review_block_only_accepts_exact_outer_wrapper() -> None:
    sentinel = "reply_review_ab12"
    assert _review_block(f"  <{sentinel}>理由\\</{sentinel}>  ", sentinel) == "理由\\"
    assert _review_block(f"正文 <{sentinel}>理由</{sentinel}>", sentinel) is None
    assert _review_block("<reply_review_old>理由</reply_review_old>", sentinel) is None


def test_strip_review_markers_removes_fragment_and_keeps_other_text() -> None:
    text = "前文<reply_review_ab12>内部理由</reply_review_ab12>后文"
    assert _strip_review_markers(text, "reply_review_current") == "前文后文"


def test_strip_review_markers_removes_loose_tags_and_placeholder() -> None:
    text = "甲<reply_review_ab12>乙</reply_review_ab12>丙 {sentinel} reply_review 一般文字"
    assert _strip_review_markers(text, "reply_review_current") == "甲丙  reply_review 一般文字"


def test_strip_review_markers_removes_unclosed_tags() -> None:
    assert _strip_review_markers("保留<reply_review_ab12>理由", "") == "保留理由"
    assert _strip_review_markers("保留</reply_review_ab12>", "") == "保留"


def test_strip_review_markers_removes_nested_block_without_leaking_reason() -> None:
    text = (
        "前文<reply_review_a1>外层理由"
        "<reply_review_b2>内层理由</reply_review_b2>剩余内部理由"
        "</reply_review_a1>后文"
    )
    assert _strip_review_markers(text, "reply_review_current") == "前文后文"
