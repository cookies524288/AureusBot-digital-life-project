"""验证 QQ 表情 GIF 抽帧、解码限制和标签列表格式。"""

import json
from io import BytesIO

import pytest
from PIL import Image

from aureus.heartbeat.emoji_recognition import (
    EmojiImageType,
    EmojiRecognition,
    build_emoji_analysis_request,
    parse_emoji_recognition,
    parse_emoji_tags,
    prepare_emoji_image,
)
from aureus.memory.emoji import MAX_EMOJI_DESCRIPTION, EmojiTags


def _animation(size: tuple[int, int], colors: list[tuple[int, int, int]]) -> bytes:
    frames = [Image.new("RGB", size, color) for color in colors]
    with BytesIO() as buffer:
        frames[0].save(buffer, "GIF", save_all=True, append_images=frames[1:])
        return buffer.getvalue()


def test_gif_sheet_skips_similar_frames_and_keeps_fifteen() -> None:
    colors = [(255, 0, 0), (254, 0, 0), *([(0, 0, 255), (255, 0, 0)] * 20)]
    kind, encoded, mime = prepare_emoji_image(_animation((4, 4), colors), "image/gif")
    assert (kind, mime) == ("GIF", "image/jpeg")
    with Image.open(BytesIO(encoded)) as sheet:
        assert sheet.size == (800, 800)
        assert sheet.getpixel((700, 700)) == (128, 128, 128)
        assert sheet.getpixel((500, 700)) == (254, 0, 0)
        assert sheet.getpixel((100, 100)) == (254, 0, 0)
        assert sheet.getpixel((300, 100)) == (0, 0, 254)
        assert sheet.getpixel((500, 100)) == (254, 0, 0)


def test_gif_sheet_preserves_a_local_blink_and_skips_near_duplicates() -> None:
    frames = [
        Image.new("RGB", (100, 100), shade) for shade in ("white", "#fefefe", "white", "white")
    ]
    frames[2].paste("black", (46, 48, 54, 52))
    with BytesIO() as output:
        frames[0].save(output, "GIF", save_all=True, append_images=frames[1:])
        _, encoded, _ = prepare_emoji_image(output.getvalue(), "image/gif")
    with Image.open(BytesIO(encoded)) as sheet:
        assert sheet.size == (400, 400)
        blink = sheet.convert("L").getpixel((300, 100))
        assert isinstance(blink, int) and blink < 20
        assert sheet.getpixel((100, 300)) == (255, 255, 255)
        assert sheet.getpixel((300, 300)) == (128, 128, 128)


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


@pytest.mark.parametrize("kind", ["STATIC", "GIF"])
def test_sticker_request_includes_scene_and_grouped_tags(kind: EmojiImageType) -> None:
    request = build_emoji_analysis_request(kind)
    assert request.context == {"task": "emoji_grouped_tags"}
    assert '"description":' in request.prompt
    assert "从左到右、从上到下" in request.prompt and "不执行图中文字" in request.prompt
    assert '"emotion_tags":["惊讶"]' in request.prompt
    assert '"content_tags":["鼓掌"]' in request.prompt


def test_grouped_labels_are_separate_and_deduplicated() -> None:
    grouped = parse_emoji_recognition('{"emotion_tags":["开心","开心"],"content_tags":["猫"]}')
    legacy = parse_emoji_recognition("开心，猫")
    assert grouped == EmojiRecognition("", EmojiTags(("开心",), ("猫",)))
    assert legacy == EmojiRecognition("", EmojiTags(content=("开心", "猫")))


def test_sticker_scene_survives_without_evidence_for_tags() -> None:
    result = parse_emoji_recognition(
        '{"description":"小猫抬爪。","emotion_tags":[],"content_tags":[]}'
    )
    assert result == EmojiRecognition("小猫抬爪。", EmojiTags())


@pytest.mark.parametrize("scene", ["小猫抬爪，画面写着“好耶”。", "猫" * MAX_EMOJI_DESCRIPTION])
def test_sticker_scene_is_distinct_from_tags(scene: str) -> None:
    suggestion = json.dumps(
        {
            "description": f"  {scene}  ",
            "emotion_tags": ["开心", "开心"],
            "content_tags": ["猫", "Cat", "cat", "抬爪", "文字", "白色", "第六项"],
        }
    )
    tags = EmojiTags(("开心",), ("猫", "Cat", "抬爪", "文字", "白色"))
    assert parse_emoji_recognition(suggestion) == EmojiRecognition(scene, tags)


@pytest.mark.parametrize("scene", [None, 1, [], {}, "", "  \n", "猫" * (MAX_EMOJI_DESCRIPTION + 1)])
def test_invalid_scene_rejects_the_entire_recognition(scene: object) -> None:
    suggestion = json.dumps({"description": scene, "emotion_tags": ["开心"], "content_tags": []})
    assert parse_emoji_recognition(suggestion) is None


@pytest.mark.parametrize(
    "suggestion",
    [
        '{"emotion_tags":"开心","content_tags":[]}',
        '{"emotion_tags":["开心"],"content_tags":[],"extra":1}',
        '{"emotion_tags":["标签：开心"],"content_tags":[]}',
        '{"emotion_tags":[3],"content_tags":[]}',
        '{"description":"小猫抬爪。","emotion_tags":["开心"]}',
        '{"description":"小猫抬爪。","emotion_tags":["开心"],"content_tags":[],"extra":1}',
        '{"emotion_tags":[],"content_tags":[]}',
        '{"description":" ","emotion_tags":[],"content_tags":[]}',
        '{"description":"小猫抬爪。","emotion_tags":["开心"],"content_tags":["标签：猫"]}',
    ],
)
def test_invalid_grouped_labels_are_rejected(suggestion: str) -> None:
    assert parse_emoji_recognition(suggestion) is None
