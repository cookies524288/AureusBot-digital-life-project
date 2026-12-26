"""QQ cache identifiers shared by message decoding and verified Inbox references."""

import re

# OneBot also accepts URLs and paths. Neither is a platform cache identifier.
_MEDIA_ID = re.compile(r"[A-Za-z0-9_{}@+=-][A-Za-z0-9_{}@.+=-]{0,255}")
_IMAGE_FILENAME = re.compile(r"[\w{}@+=()（）-][\w{}@.+=()（） -]*\.(?:png|jpe?g|gif|webp)", re.I)


def media_file_id(value: object) -> str | None:
    """Accept only platform cache identifiers."""
    return value if isinstance(value, str) and _MEDIA_ID.fullmatch(value) else None


def image_file_id(value: object) -> str | None:
    """SnowLuma can use the original image basename as its cache identifier."""
    if isinstance(value, str) and len(value) <= 256 and _IMAGE_FILENAME.fullmatch(value):
        return value
    return media_file_id(value)
