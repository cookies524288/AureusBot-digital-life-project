"""仅按文件签名识别支持的图片格式。"""


def image_mime(data: bytes) -> str | None:
    """返回文件签名对应的媒体类型，签名缺失或不完整时返回 None。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None
