"""D306：用户手动放入个人工作目录 Gallery 的公开图片。"""

import os
import stat
from pathlib import Path, PureWindowsPath

from aureus.memory.bundle_images import IMAGE_LIMIT_BYTES, inspect_image

_SUPPORTED_SUFFIXES = {"png", "jpg", "jpeg", "gif", "webp", "bmp", "tif", "tiff"}
_MAX_CATALOG_ENTRIES = 20


class PublicGallery:
    """仅从图库的直接子文件列出和读取配图。"""

    def __init__(self, work_directory: str) -> None:
        self.directory = Path(work_directory) / "Gallery"
        if not self.directory.is_absolute() or self.directory.resolve() != self.directory:
            raise ValueError("公开图库路径必须位于所选本机工作目录内")
        self.directory.mkdir(parents=True, exist_ok=True)

    def read(self, name: str) -> bytes:
        """按文件名在发送时重新核验路径、文件身份和图片编码。"""
        if not name or PureWindowsPath(name).name != name or ":" in name or "\x00" in name:
            raise ValueError("图库素材编号必须是直接文件名")
        path = self.directory / name
        if path.suffix.lower()[1:] not in _SUPPORTED_SUFFIXES:
            raise ValueError("图库素材必须是图片")
        try:
            if path.resolve(strict=True) != path:
                raise ValueError("图库不接受链接素材")
            info = path.lstat()
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_size > IMAGE_LIMIT_BYTES
            ):
                raise ValueError("图库素材不是可发布的普通图片")
            with path.open("rb") as source:
                if (
                    not os.path.samestat(info, os.fstat(source.fileno()))
                    or path.resolve(strict=True) != path
                ):
                    raise ValueError("图库素材已变化")
                data = source.read(IMAGE_LIMIT_BYTES + 1)
            _, suffixes, _, _ = inspect_image(data)
            if path.suffix.lower()[1:] not in suffixes:
                raise ValueError("图库图片编码与扩展名不符")
            return data
        except FileNotFoundError as error:
            raise ValueError("图库素材已移除") from error

    def names(self) -> list[str]:
        """当前可用的公开素材编号。"""
        if not self.directory.is_dir() or self.directory.resolve() != self.directory:
            return []
        result = []
        for item in sorted(self.directory.iterdir()):
            try:
                self.read(item.name)
            except ValueError:
                continue
            result.append(item.name)
            if len(result) == _MAX_CATALOG_ENTRIES:
                break
        return result
