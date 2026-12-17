"""MaiBot 062d45c 缩略图服务（GPL-3.0），使用宿主内容地址和数据目录。"""

import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from PIL import Image

logger = logging.getLogger(__name__)

# 未命中时最多两个线程后台生成；同一张只排队一次（D211 第三条）。
THUMBNAIL_WORKERS = 2

_DIGEST = re.compile(r"[a-f0-9]{64}")
_SIZE = (200, 200)
_QUALITY = 80
_MAX_CACHE_BYTES = 64 * 1024 * 1024
_MAX_THUMBNAIL_BYTES = 256 * 1024
_MAX_FRAME_PIXELS = 4_000_000


class EmojiThumbnailCache:
    """只持久化目录原件的可再生 WebP；清理不接触原件。"""

    def __init__(self, root: Path, digests: Callable[[], set[str]]) -> None:
        self._root = root
        self._directory = root / "emoji_thumbnails"
        self._digests = digests
        self._lock = Lock()
        self._pending: set[str] = set()
        self._executor: ThreadPoolExecutor | None = None
        self._closed = False

    def _usable_directory(self) -> Path:
        directory = self._directory
        if (
            directory.is_symlink()
            or directory.is_junction()
            or not directory.resolve().is_relative_to(self._root.resolve())
        ):
            raise OSError("缩略图缓存目录不可用。")
        return directory

    def _files(self) -> dict[str, tuple[Path, int]]:
        return {
            path.stem: (path, path.stat().st_size)
            for path in self._usable_directory().glob("*.webp")
            if _DIGEST.fullmatch(path.stem) and not path.is_symlink() and path.is_file()
        }

    @staticmethod
    def _cached_bytes(path: Path) -> bytes | None:
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as stream:
            data = stream.read(_MAX_THUMBNAIL_BYTES + 1)
        if 0 < len(data) <= _MAX_THUMBNAIL_BYTES and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return data
        return None

    def cached(self, digest: str) -> bytes | None:
        """只读已持久化缩略图；不接收也不读取原图字节。"""
        if not _DIGEST.fullmatch(digest):
            raise ValueError("表情编号无效。")
        with self._lock:
            return self._cached_bytes(self._usable_directory() / f"{digest}.webp")

    def evict(self, digest: str) -> None:
        """Remove one derived file without invalidating a concurrent renderer's inventory."""
        if not _DIGEST.fullmatch(digest):
            raise ValueError("表情编号无效。")
        with self._lock:
            path = self._usable_directory() / f"{digest}.webp"
            if path.is_symlink():
                raise OSError("缩略图缓存文件不可用。")
            path.unlink(missing_ok=True)

    @staticmethod
    def _is_thumbnail(path: Path) -> bool:
        """只读文件头和大小确认缓存文件可用，不算内容哈希。"""
        if path.is_symlink() or not path.is_file():
            return False
        try:
            if not 0 < path.stat().st_size <= _MAX_THUMBNAIL_BYTES:
                return False
            with path.open("rb") as stream:
                header = stream.read(12)
        except OSError:
            return False
        return header[:4] == b"RIFF" and header[8:12] == b"WEBP"

    def cached_path(self, digest: str) -> Path | None:
        """命中缓存时返回缓存文件路径，供路由直接发文件；外部删掉即视为未命中。"""
        if not _DIGEST.fullmatch(digest):
            raise ValueError("表情编号无效。")
        with self._lock:
            path = self._usable_directory() / f"{digest}.webp"
            return path if self._is_thumbnail(path) else None

    def schedule(self, digest: str, source: Callable[[], bytes | None]) -> None:
        """未命中时提交后台生成；同一表情正在生成时不重复提交（D211 第三条）。"""
        if not _DIGEST.fullmatch(digest):
            raise ValueError("表情编号无效。")
        with self._lock:
            if self._closed:
                raise RuntimeError("缩略图缓存已经关闭。")
            if digest in self._pending:
                return
            self._pending.add(digest)
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=THUMBNAIL_WORKERS, thread_name_prefix="aureus-thumbnail"
                )
            self._executor.submit(self._generate, digest, source)

    def _generate(self, digest: str, source: Callable[[], bytes | None]) -> None:
        """后台生成一张；失败只记指纹前 12 位和异常类型，下次请求重新提交。"""
        try:
            data = source()
            if data is None:
                raise ValueError("找不到可用的表情原件")
            self.render(digest, data)
        except Exception as error:
            logger.warning("表情缩略图生成失败：%s（%s）", digest[:12], type(error).__name__)
        finally:
            with self._lock:
                self._pending.discard(digest)

    def close(self) -> None:
        """关停后台池，不等待正在生成的图片，避免卡住网页关停（D211 第三条）。"""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            executor = self._executor
            self._executor = None
            self._pending.clear()
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    def render(self, digest: str, source: bytes) -> tuple[bytes, bool]:
        """沿用原版首帧、模式转换、Lanczos 和 WebP 参数。

        图片处理在锁外进行；锁只保护缓存文件的检查和写入，避免后台生成期间
        挡住其它表情的命中读取（3.123）。
        """
        if not _DIGEST.fullmatch(digest):
            raise ValueError("表情编号无效。")
        with self._lock:
            directory = self._usable_directory()
            path = directory / f"{digest}.webp"
            cached = self._cached_bytes(path)
            if cached is not None:
                return cached, False
        with Image.open(BytesIO(source)) as image, BytesIO() as output:
            if image.width * image.height > _MAX_FRAME_PIXELS:
                raise ValueError("表情尺寸过大，不能生成缩略图。")
            image.seek(0)
            mode = "RGBA" if image.mode in ("P", "PA", "LA", "RGBA") else "RGB"
            with image.convert(mode) as thumbnail:
                thumbnail.thumbnail(_SIZE, Image.Resampling.LANCZOS)
                thumbnail.save(output, "WEBP", quality=_QUALITY, method=6)
            data = output.getvalue()
        with self._lock:
            directory = self._usable_directory()
            cached = self._cached_bytes(path)
            if cached is not None:
                return cached, False
            files = self._files()
            size = sum(length for _, length in files.values()) + len(data)
            for _, (old, length) in sorted(
                files.items(), key=lambda item: item[1][0].stat().st_mtime_ns
            ):
                if size <= _MAX_CACHE_BYTES:
                    break
                old.unlink(missing_ok=True)
                size -= length
            directory.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=directory, delete=False) as stream:
                temporary = Path(stream.name)
                try:
                    stream.write(data)
                    stream.close()
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
        return data, True

    def statistics(self) -> dict[str, int | float | str]:
        """统计真实缓存文件及当前未移除资源的覆盖率。"""
        with self._lock:
            files = self._files()
            valid = self._digests()
            return {
                "cache_dir": self._directory.name,
                "total_count": len(files),
                "total_size_mb": sum(length for _, length in files.values()) / (1024 * 1024),
                "emoji_count": len(valid),
                "coverage_percent": round(100 * len(files.keys() & valid) / len(valid), 1)
                if valid
                else 0,
            }

    def cleanup(self, *, clear: bool = False) -> tuple[int, int]:
        """按目录原件保留缩略图，清空时仅删受管派生文件。

        Windows 上正在发送的文件可能删不掉；删失败的留在缓存里并计入保留数，
        不把没删掉的算成已清理（3.123 的坑）。
        """
        with self._lock:
            files = self._files()
            valid = set() if clear else self._digests()
            removed = 0
            for digest in files.keys() - valid:
                try:
                    files[digest][0].unlink(missing_ok=True)
                except OSError:
                    continue
                removed += 1
            return removed, len(files) - removed
