"""QQ 发送前的动图规范化与线程安全缓存。"""

from collections import OrderedDict
from io import BytesIO
from math import isqrt
from threading import Lock

from PIL import Image, ImageChops, ImageSequence

MAX_QQ_GIF_BYTES = 1_000_000
MAX_QQ_GIF_DIMENSION = 400
MAX_QQ_GIF_FRAMES = 120
MIN_QQ_GIF_FRAME_MS = 20
FALLBACK_QQ_GIF_DIMENSION = 280
FALLBACK_QQ_GIF_FRAMES = 60
DEFAULT_CACHE_MAX_ITEMS = 128
DEFAULT_CACHE_MAX_BYTES = 32 * 1024 * 1024
_DEFAULT_FRAME_DURATION_MS = 100


def normalize_animated_for_qq(data: bytes) -> bytes:
    """将动态 WebP 或不合规 GIF 规范化为标准多帧 GIF；静态图与合规小 GIF 原样放行。"""
    if not data:
        raise ValueError("图片数据为空。")
    try:
        image = Image.open(BytesIO(data))
    except (OSError, SyntaxError, EOFError, Image.DecompressionBombError) as error:
        raise ValueError("图片损坏或无法识别。") from error

    with image:
        fmt = (image.format or "").upper()
        is_animated = (
            bool(getattr(image, "is_animated", False)) and getattr(image, "n_frames", 1) > 1
        )
        if fmt not in {"GIF", "WEBP"} or not is_animated:
            return data

        rgba_frames: list[Image.Image] = []
        raw_durations: list[int | None] = []
        try:
            for frame in ImageSequence.Iterator(image):
                # Pillow exposes the current WebP delay only after decoding that frame.
                rgba = frame.convert("RGBA")
                raw_duration = frame.info.get("duration")
                raw_durations.append(
                    int(raw_duration) if isinstance(raw_duration, (int, float)) else None
                )
                rgba.thumbnail(
                    (MAX_QQ_GIF_DIMENSION, MAX_QQ_GIF_DIMENSION), Image.Resampling.LANCZOS
                )
                rgba_frames.append(rgba)
        except (OSError, SyntaxError, EOFError, ValueError, Image.DecompressionBombError) as error:
            raise ValueError("动态图帧损坏或无法解码。") from error

        if len(rgba_frames) <= 1:
            return data

        compliant_gif = (
            fmt == "GIF"
            and len(data) <= MAX_QQ_GIF_BYTES
            and image.width <= MAX_QQ_GIF_DIMENSION
            and image.height <= MAX_QQ_GIF_DIMENSION
            and len(rgba_frames) <= MAX_QQ_GIF_FRAMES
            and image.info.get("loop") == 0
            and all(d is not None and d >= MIN_QQ_GIF_FRAME_MS for d in raw_durations)
        )
        if compliant_gif:
            return data

    durations = [
        max(MIN_QQ_GIF_FRAME_MS, d) if d is not None else _DEFAULT_FRAME_DURATION_MS
        for d in raw_durations
    ]
    encoded = _encode_gif(rgba_frames, durations, MAX_QQ_GIF_DIMENSION, MAX_QQ_GIF_FRAMES)
    if len(encoded) > MAX_QQ_GIF_BYTES:
        dimension = min(FALLBACK_QQ_GIF_DIMENSION, max(rgba_frames[0].size))
        encoded = _encode_gif(rgba_frames, durations, dimension, FALLBACK_QQ_GIF_FRAMES)
        while len(encoded) > MAX_QQ_GIF_BYTES:
            # Estimate the pixel budget from the last encoding. Each step strictly shrinks.
            dimension = isqrt(dimension * dimension * MAX_QQ_GIF_BYTES // len(encoded))
            if not dimension:
                raise ValueError("动画无法压缩到 QQ 发送大小限制内。")
            encoded = _encode_gif(rgba_frames, durations, dimension, FALLBACK_QQ_GIF_FRAMES)
    with Image.open(BytesIO(encoded)) as result:
        if not getattr(result, "is_animated", False):
            raise ValueError("动画缩放或编码后仅剩一帧，未发送静态图片。")
    return encoded


def _encode_gif(
    frames: list[Image.Image],
    durations: list[int],
    max_dimension: int,
    max_frames: int,
) -> bytes:
    """按帧数与尺寸上限抽帧缩放并编码为无限循环标准 GIF。"""
    if len(frames) > max_frames:
        total = len(frames)
        sampled_frames: list[Image.Image] = []
        sampled_durations: list[int] = []
        for index in range(max_frames):
            start = int(index * total / max_frames)
            end = max(start + 1, int((index + 1) * total / max_frames))
            # A fixed stride can sample only one phase of a repeating animation.
            # Keep the bucket's duration but prefer a frame that shows movement.
            chosen = start
            if sampled_frames:
                while chosen + 1 < end:
                    delta = ImageChops.difference(sampled_frames[-1], frames[chosen])
                    if delta.getbbox(alpha_only=False):
                        break
                    chosen += 1
            sampled_frames.append(frames[chosen])
            sampled_durations.append(max(MIN_QQ_GIF_FRAME_MS, sum(durations[start:end])))
    else:
        sampled_frames = frames
        sampled_durations = durations

    width, height = sampled_frames[0].size
    if width > max_dimension or height > max_dimension:
        scale = min(max_dimension / width, max_dimension / height)
        target_size = (max(1, round(width * scale)), max(1, round(height * scale)))
        prepared_frames = [
            frame.resize(target_size, Image.Resampling.LANCZOS) for frame in sampled_frames
        ]
    else:
        prepared_frames = sampled_frames

    buffer = BytesIO()
    prepared_frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=prepared_frames[1:],
        duration=sampled_durations,
        loop=0,
        disposal=2,
        optimize=True,
    )
    return buffer.getvalue()


class AnimatedMediaCache:
    """按缓存键保存动图规范化结果；原样放行条目仅存 None 哨兵避免重复占内存。"""

    def __init__(
        self,
        max_items: int = DEFAULT_CACHE_MAX_ITEMS,
        max_bytes: int = DEFAULT_CACHE_MAX_BYTES,
    ) -> None:
        self._max_items = max(0, max_items)
        self._max_bytes = max(0, max_bytes)
        self._lock = Lock()
        self._entries: OrderedDict[str, bytes | None] = OrderedDict()
        self._total_bytes = 0

    def prepare(self, key: str, data: bytes) -> bytes:
        """读取或计算指定缓存键的 QQ 合规图片字节。"""
        with self._lock:
            if key in self._entries:
                self._entries.move_to_end(key)
                cached = self._entries[key]
                return data if cached is None else cached

        normalized = normalize_animated_for_qq(data)
        stored: bytes | None = None if normalized is data else normalized
        stored_size = 0 if stored is None else len(stored)

        if self._max_items == 0 or stored_size > self._max_bytes:
            return normalized

        with self._lock:
            if key in self._entries:
                previous = self._entries.pop(key)
                if previous is not None:
                    self._total_bytes -= len(previous)
            self._entries[key] = stored
            self._entries.move_to_end(key)
            self._total_bytes += stored_size
            while len(self._entries) > self._max_items or self._total_bytes > self._max_bytes:
                _, evicted = self._entries.popitem(last=False)
                if evicted is not None:
                    self._total_bytes -= len(evicted)

        return normalized
