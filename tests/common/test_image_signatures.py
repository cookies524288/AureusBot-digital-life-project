"""图片签名比对及其他媒体格式的识别回归。"""

import pytest

from aureus.channels.qq_rich import attachment_mime
from aureus.common.image_signatures import image_mime
from aureus.memory.emoji import emoji_media_type


@pytest.mark.parametrize(
    ("signature", "mime"),
    [
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"GIF87a", "image/gif"),
        (b"GIF89a", "image/gif"),
        (b"RIFF\x01\x00\x00\x00WEBP", "image/webp"),
    ],
)
def test_image_signatures_need_the_complete_header(signature: bytes, mime: str) -> None:
    assert image_mime(signature) == mime
    assert emoji_media_type(signature) == mime
    assert attachment_mime(signature, "attachment") == mime
    for size in range(len(signature)):
        truncated = signature[:size]
        assert image_mime(truncated) is None
        assert emoji_media_type(truncated) is None
        assert attachment_mime(truncated, "attachment") is None


@pytest.mark.parametrize(
    ("data", "mime"),
    [
        (b"RIFF\x01\x00\x00\x00WAVE", "audio/wav"),
        (b"ID3stream", "audio/mpeg"),
        (b"\x00\x00\x00\x18ftypmp42", "video/mp4"),
        (b"\x1aE\xdf\xa3webm", "video/webm"),
        (b"synthetic text", None),
    ],
)
def test_rich_attachments_still_recognize_audio_and_video(data: bytes, mime: str | None) -> None:
    assert image_mime(data) is None
    assert emoji_media_type(data) is None
    assert attachment_mime(data, "attachment") == mime
