"""验证 QQ 表情 GIF 抽帧、解码限制和标签列表格式。"""

from io import BytesIO

import pytest
from PIL import Image

from aureus.heartbeat.emoji_recognition import (
    build_emoji_analysis_request,
    parse_emoji_tags,
    parse_grouped_tags,
    prepare_emoji_image,
)


def _animation(size: tuple[int, int], colors: list[tuple[int, int, int]]) -> bytes:
    frames = [Image.new("RGB", size, color) for color in colors]
    with BytesIO() as buffer:
        frames[0].save(buffer, "GIF", save_all=True, append_images=frames[1:])
        return buffer.getvalue()


def test_gif_sheet_skips_similar_frames_and_keeps_fifteen() -> None:
    colors = [(255, 0, 0), (254, 0, 0), *([(0, 0, 255), (255, 0, 0)] * 10)]
    kind, encoded, mime = prepare_emoji_image(_animation((4, 4), colors), "image/gif")
    assert (kind, mime) == ("GIF", "image/jpeg")
    with Image.open(BytesIO(encoded)) as sheet:
        assert sheet.size == (15 * 200, 200)
        assert sheet.getpixel((100, 100)) == (254, 0, 0)
        assert sheet.getpixel((300, 100)) == (0, 0, 254)
        assert sheet.getpixel((500, 100)) == (254, 0, 0)


@pytest.mark.parametrize(
    "limit,error",
    [
        ("frame_count", "帧数或总像素"),
        ("total_pixels", "帧数或总像素"),
        ("canvas", "画布"),
        ("frame_extent", "越出"),
        ("composition", "拼图过大"),
        ("trailer", "不完整"),
    ],
)
def test_gif_limits_reject_before_sending(limit: str, error: str) -> None:
    colors = [(255, 0, 0), (0, 0, 255)]
    if limit == "frame_count":
        data = _animation((4, 4), colors * 101)
    elif limit == "total_pixels":
        simple = _animation((4, 4), colors * 9)
        data = simple[:6] + (2000).to_bytes(2, "little") * 2 + simple[10:]
    elif limit == "composition":
        data = _animation((101, 1), colors)
    else:
        simple = _animation((4, 4), colors)
        if limit == "canvas":
            data = simple[:6] + (2001).to_bytes(2, "little") * 2 + simple[10:]
        elif limit == "frame_extent":
            frame_start = 13 + 3 * (2 << (simple[10] & 7))
            assert simple[frame_start] == 0x2C
            data = simple[: frame_start + 5] + (5).to_bytes(2, "little") + simple[frame_start + 7 :]
        else:
            data = _animation((4, 4), colors * 8)[:-1]
    with pytest.raises(ValueError, match=error):
        prepare_emoji_image(data, "image/gif")


@pytest.mark.parametrize(
    "suggestion", ["", "，,;", "```惊讶```", "标签：惊讶", "a" * 41, '["惊讶"]']
)
def test_invalid_emoji_labels_are_not_invented(suggestion: str) -> None:
    assert parse_emoji_tags(suggestion) == ()


def test_emoji_labels_accept_distinct_plain_tags_up_to_five() -> None:
    assert parse_emoji_tags(" 满意，Hi, hi\t庆祝、；迟疑; 打招呼\n第六项") == (
        "满意",
        "Hi",
        "庆祝",
        "迟疑",
        "打招呼",
    )


def test_grouped_tag_request_uses_machine_readable_emotion_and_content_axes() -> None:
    request = build_emoji_analysis_request("GIF")
    assert request.context == {"task": "emoji_grouped_tags"}
    assert '"emotion_tags":["惊讶"]' in request.prompt
    assert '"content_tags":["鼓掌"]' in request.prompt


def test_grouped_labels_are_separate_and_deduplicated() -> None:
    grouped = parse_grouped_tags('{"emotion_tags":["开心","开心"],"content_tags":["猫"]}')
    legacy = parse_grouped_tags("开心，猫")
    assert grouped is not None and grouped.emotion == ("开心",) and grouped.content == ("猫",)
    assert legacy is not None and legacy.emotion == () and legacy.content == ("开心", "猫")


@pytest.mark.parametrize(
    "suggestion",
    [
        '{"emotion_tags":"开心","content_tags":[]}',
        '{"emotion_tags":["开心"],"content_tags":[],"extra":1}',
        '{"emotion_tags":["标签：开心"],"content_tags":[]}',
        '{"emotion_tags":[3],"content_tags":[]}',
    ],
)
def test_invalid_grouped_labels_are_rejected(suggestion: str) -> None:
    assert parse_grouped_tags(suggestion) is None
