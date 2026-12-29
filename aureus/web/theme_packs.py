"""D310 材质包验证、导入和已验证的资源快照。"""

import hashlib
import json
import re
import shutil
import stat
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from threading import RLock
from types import MappingProxyType
from typing import Literal, Self
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

import tinycss2
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from tinycss2 import ast

BUILTIN_THEME_PACK_ID = "builtin-warm-paper"
MAX_ZIP_BYTES = 20 * 1024 * 1024
MAX_PACK_BYTES = 40 * 1024 * 1024
MAX_PACK_FILES = 200

_IMAGE_SUFFIXES = frozenset({".png", ".webp", ".jpg", ".jpeg", ".gif", ".svg"})
ASSET_SUFFIXES = _IMAGE_SUFFIXES | {".json", ".css", ".woff2", ".woff", ".ttf", ".otf"}
_DEFAULT_CSS = ("tokens.css", "surfaces.css", "motion.css")
_PACK_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_PART = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*")
_WINDOWS_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])", re.IGNORECASE)
_DATA_IMAGE = re.compile(r"data:image/(?:png|jpeg|gif|webp);base64,[A-Za-z0-9+/]+={0,2}")
_MOTION_PRESETS = {
    "route-enter": {"blur-reveal", "slide-up", "fade", "instant"},
    "dialog-enter": {"blur-scale", "pop", "fade", "instant"},
    "drawer-enter": {"blur-slide", "slide", "fade", "instant"},
    "press": {"tactile-3d", "flat", "none"},
    "notice": {"fade-progress", "slide-progress", "instant"},
    "status-pulse": {"ring-ping", "soft-breath", "none"},
    "activity-blink": {"pixel-step", "smooth-fade", "none"},
    "flow-dash": {"march", "slow-march", "none"},
    "ambient-orbit": {"star-wave", "calm", "none"},
    "nav-expand": {"bezier-reveal", "snappy", "instant"},
    "card-hover": {"lift", "none"},
    "tab-switch": {"reveal", "instant"},
    "control-feedback": {"responsive", "instant"},
    "item-enter": {"rise", "fade", "instant"},
}
_ICON_NAMES = frozenset(
    [
        "folder",
        "minimize",
        "maximize",
        "restore",
        "close",
        "plus",
        "zap",
        "callDetail",
        "power",
        "refresh",
        "restart",
        "terminal",
        "home",
        "chat",
        "pulse",
        "timeline",
        "inbox",
        "people",
        "learning",
        "autoLearn",
        "memory",
        "prompt",
        "persona",
        "model",
        "organ",
        "sliders",
        "key",
        "theme",
        "logout",
        "more",
        "plugin",
        "password",
        "arrowRight",
        "save",
        "undo",
        "reset",
        "chevronLeft",
        "chevronUp",
        "arrowUp",
        "arrowDown",
        "play",
        "pause",
        "stop",
        "selectAll",
        "deselect",
        "batch",
        "archive",
        "history",
        "merge",
        "star",
        "starOff",
        "lock",
        "unlock",
        "link",
        "unlink",
        "ban",
        "graph",
        "image",
        "zoomOut",
        "zoomIn",
        "compare",
        "swap",
        "code",
        "broom",
        "package",
        "globe",
        "update",
        "robot",
        "robotOff",
        "folderPlus",
        "list",
        "login",
        "rename",
        "send",
        "settings",
        "search",
        "upload",
        "download",
        "check",
        "warning",
        "error",
        "info",
        "chevronDown",
        "chevronRight",
        "trash",
        "copy",
        "eye",
        "edit",
        "filter",
        "sparkle",
    ]
)


class ThemePackError(ValueError):
    """材质包无效或无法访问的可展示诊断。"""

    def __init__(self, *errors: str) -> None:
        super().__init__("；".join(errors))
        self.errors = errors


class ThemePackMissing(ThemePackError):  # noqa: N818
    """未找到指定材质包。"""


class ThemePackConflict(ThemePackError):  # noqa: N818
    """已有包或文件占据目标路径。"""


class ThemeIcon(BaseModel):
    """声明式图标的本地路径和渲染模式。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    src: str
    mode: Literal["mask", "image"] = "mask"


class ThemeManifest(BaseModel):
    """主题包发布清单。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1]
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")
    name: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=40)
    author: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=1000)
    modes: list[Literal["light", "dark"]] = Field(min_length=1, max_length=2)
    entry_css: list[str] | None = None
    motion_presets: dict[str, str] = Field(default_factory=dict)
    icons: dict[str, ThemeIcon] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_choices(self) -> Self:
        """验证预设名称和唯一性。"""
        if len(set(self.modes)) != len(self.modes):
            raise ValueError("modes 不允许重复")
        if self.entry_css is not None and len(set(self.entry_css)) != len(self.entry_css):
            raise ValueError("entry_css 不允许重复")
        if any(
            preset not in _MOTION_PRESETS.get(slot, ())
            for slot, preset in self.motion_presets.items()
        ):
            raise ValueError("motion_presets 含未知槽位或预设")
        if not self.icons.keys() <= _ICON_NAMES:
            raise ValueError("icons 含未知语义名称")
        return self


@dataclass(frozen=True, slots=True)
class InvalidThemePack:
    """可展示的目录和错误信息。"""

    id: str
    directory: str
    errors: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ThemePack:
    """和验证结果对应的内容快照。"""

    manifest: ThemeManifest
    revision: str
    _files: Mapping[str, bytes]

    def asset(self, name: str) -> bytes | None:
        """返回经过同一次校验的原始字节。"""
        if _suffix(name) not in ASSET_SUFFIXES:
            return None
        return self._files.get(name)

    def public_metadata(self) -> dict[str, object]:
        """只公开清单和本站资源 URL。"""
        root = f"/themes/{self.manifest.id}/"
        return {
            **self.manifest.model_dump(),
            "entry_css": [root + name for name in self.manifest.entry_css or []],
            "icons": {
                name: {"src": root + icon.src, "mode": icon.mode}
                for name, icon in self.manifest.icons.items()
            },
        }


_BUILTIN = ThemePack(
    ThemeManifest(
        schema_version=1,
        id=BUILTIN_THEME_PACK_ID,
        name="暖纸像素手作",
        version="1.0.0",
        modes=["light", "dark"],
        entry_css=[],
    ),
    BUILTIN_THEME_PACK_ID,
    MappingProxyType({}),
)


def builtin_theme_pack() -> ThemePack:
    """返回无需读取数据目录的内置材质包。"""
    return _BUILTIN


def _suffix(name: str) -> str:
    return PurePosixPath(name).suffix.lower()


def _valid_path(name: str) -> bool:
    return all(
        _PART.fullmatch(part)
        and not part.endswith(".")
        and not _WINDOWS_DEVICE.fullmatch(part.split(".", 1)[0])
        for part in name.split("/")
    )


def _file_allowed(name: str) -> bool:
    return name == "README.md" or (_valid_path(name) and _suffix(name) in ASSET_SUFFIXES)


def _text(name: str, content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ThemePackError(f"{name} 必须使用 UTF-8 编码。") from None


def _local_reference(url: str, name: str, pack_id: str, files: Mapping[str, bytes]) -> str | None:
    """解析到同一份快照内的文件，或允许明确的站内静态资源目录。"""
    if _DATA_IMAGE.fullmatch(url):
        return None
    if url.startswith("/assets/") and _valid_path(url.removeprefix("/assets/")):
        return None
    prefix = f"/themes/{pack_id}/"
    if url.startswith(prefix):
        target = url.removeprefix(prefix)
    elif not url.startswith("/"):
        base = PurePosixPath(name).parent
        parts = [] if str(base) == "." else list(base.parts)
        for part in url.split("/"):
            if part == ".":
                continue
            if part == ".." and parts:
                parts.pop()
            elif _valid_path(part):
                parts.append(part)
            else:
                raise ThemePackError(f"{name} 含无效的资源引用。")
        target = "/".join(parts)
    else:
        raise ThemePackError(f"{name} 只能引用包内或站内静态资源。")
    if not _valid_path(target) or _suffix(target) not in ASSET_SUFFIXES or target not in files:
        raise ThemePackError(f"{name} 引用的包内资源无效或缺失。")
    return target


def _css_tokens(tokens: list[ast.Node], check_url: Callable[[str], None]) -> None:
    """按浏览器 CSS 语法读出函数和 URL 后验证，不按源字符串猜测。"""
    for token in tokens:
        if isinstance(token, ast.ParseError):
            raise ThemePackError("CSS 语法有误。")
        if isinstance(token, ast.URLToken):
            check_url(token.value)
        elif isinstance(token, ast.FunctionBlock):
            if token.lower_name in {"expression", "-moz-binding"}:
                raise ThemePackError("CSS 含不允许的函数。")
            if token.lower_name in {"url", "src"}:
                arguments = [
                    item for item in token.arguments if item.type not in {"comment", "whitespace"}
                ]
                if len(arguments) != 1 or not isinstance(arguments[0], ast.StringToken):
                    raise ThemePackError("CSS URL 必须是明确的静态资源引用。")
                check_url(arguments[0].value)
            else:
                if token.lower_name in {"image", "image-set", "-webkit-image-set"}:
                    for item in token.arguments:
                        if isinstance(item, ast.StringToken):
                            check_url(item.value)
                _css_tokens(token.arguments, check_url)
        elif isinstance(
            token, (ast.ParenthesesBlock, ast.SquareBracketsBlock, ast.CurlyBracketsBlock)
        ):
            _css_tokens(token.content, check_url)
        elif isinstance(token, ast.StringToken) and token.value.lower().startswith("javascript:"):
            raise ThemePackError("CSS 含不允许的资源协议。")


def _css_rules(
    rules: Sequence[ast.Node], check_url: Callable[[str], None], check_import: Callable[[str], None]
) -> None:
    for rule in rules:
        if isinstance(rule, ast.Declaration):
            if rule.lower_name in {"behavior", "-moz-binding"}:
                raise ThemePackError("CSS 含不允许的属性。")
            _css_tokens(rule.value, check_url)
        elif isinstance(rule, ast.AtRule):
            if rule.lower_at_keyword == "import":
                if any(
                    (isinstance(token, ast.IdentToken) and token.lower_value == "layer")
                    or (isinstance(token, ast.FunctionBlock) and token.lower_name == "layer")
                    for token in rule.prelude
                ):
                    raise ThemePackError("材质包不可声明 CSS 层。")
                first = next(
                    (
                        token
                        for token in rule.prelude
                        if token.type not in {"comment", "whitespace"}
                    ),
                    None,
                )
                if isinstance(first, (ast.StringToken, ast.URLToken)):
                    check_import(first.value)
                else:
                    _css_tokens(rule.prelude, check_import)
                    if not (isinstance(first, ast.FunctionBlock) and first.lower_name == "url"):
                        raise ThemePackError("CSS @import 必须引用包内 CSS 文件。")
            elif rule.lower_at_keyword not in {
                "media",
                "supports",
                "container",
                "font-face",
                "keyframes",
                "-webkit-keyframes",
                "property",
                "starting-style",
                "scope",
                "charset",
            }:
                raise ThemePackError("CSS 含不允许的规则。")
            _css_tokens(rule.prelude, check_url)
            if rule.content is not None:
                _css_rules(tinycss2.parse_blocks_contents(rule.content), check_url, check_import)
        elif isinstance(rule, ast.QualifiedRule):
            _css_tokens(rule.prelude, check_url)
            _css_rules(tinycss2.parse_blocks_contents(rule.content), check_url, check_import)
        elif isinstance(rule, ast.ParseError):
            raise ThemePackError("CSS 语法有误。")


def _check_css(name: str, text: str, pack_id: str, files: Mapping[str, bytes]) -> None:
    def check_url(url: str) -> None:
        _local_reference(url, name, pack_id, files)

    def check_import(url: str) -> None:
        target = _local_reference(url, name, pack_id, files)
        if target is None or _suffix(target) != ".css":
            raise ThemePackError("CSS @import 必须引用包内 CSS 文件。")

    _css_rules(tinycss2.parse_stylesheet(text), check_url, check_import)


_SVG_NS = "{http://www.w3.org/2000/svg}"
_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_SVG_TAGS = frozenset(
    [
        "svg",
        "g",
        "defs",
        "title",
        "desc",
        "path",
        "rect",
        "circle",
        "ellipse",
        "line",
        "polyline",
        "polygon",
        "use",
        "symbol",
        "clipPath",
        "mask",
        "pattern",
        "linearGradient",
        "radialGradient",
        "stop",
    ]
)
_SVG_ATTRS = frozenset(
    [
        "id",
        "class",
        "x",
        "y",
        "x1",
        "x2",
        "y1",
        "y2",
        "cx",
        "cy",
        "r",
        "rx",
        "ry",
        "fx",
        "fy",
        "fr",
        "width",
        "height",
        "viewBox",
        "preserveAspectRatio",
        "d",
        "points",
        "pathLength",
        "transform",
        "fill",
        "fill-opacity",
        "fill-rule",
        "stroke",
        "stroke-width",
        "stroke-opacity",
        "stroke-linecap",
        "stroke-linejoin",
        "stroke-miterlimit",
        "stroke-dasharray",
        "stroke-dashoffset",
        "clip-path",
        "clip-rule",
        "clipPathUnits",
        "mask",
        "maskUnits",
        "maskContentUnits",
        "opacity",
        "color",
        "display",
        "visibility",
        "vector-effect",
        "paint-order",
        "shape-rendering",
        "gradientUnits",
        "gradientTransform",
        "spreadMethod",
        "offset",
        "stop-color",
        "stop-opacity",
        "patternUnits",
        "patternContentUnits",
        "patternTransform",
        "version",
        "role",
        "aria-label",
        "aria-hidden",
        "focusable",
    ]
)


def _fragment(url: str) -> None:
    if not re.fullmatch(r"#[A-Za-z0-9_.-]+", url):
        raise ThemePackError("SVG 仅允许引用当前图像内的元素。")


def _check_svg(text: str) -> None:
    body = re.sub(r"^<\?xml\s+[^?]*\?>", "", text, count=1)
    if "<!DOCTYPE" in body or "<?" in body:
        raise ThemePackError("SVG 禁止文档类型和处理指令。")
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError:
        raise ThemePackError("SVG 语法有误。") from None
    if root.tag not in {"svg", _SVG_NS + "svg"}:
        raise ThemePackError("SVG 根元素必须是 svg。")
    for element in root.iter():
        if element.tag.removeprefix(_SVG_NS) not in _SVG_TAGS:
            raise ThemePackError("SVG 含非静态或不支持的元素。")
        for attribute, value in element.attrib.items():
            if attribute in {"href", _XLINK_HREF}:
                _fragment(value)
            elif attribute == "style":
                _css_rules(tinycss2.parse_declaration_list(value), _fragment, _fragment)
            elif attribute in _SVG_ATTRS:
                _css_tokens(tinycss2.parse_component_value_list(value), _fragment)
            else:
                raise ThemePackError("SVG 含不允许的属性。")


def _validated_pack(files: dict[str, bytes], directory: str | None = None) -> ThemePack:
    if "pack.json" not in files:
        raise ThemePackError("材质包缺少根目录的 pack.json。")
    try:
        manifest = ThemeManifest.model_validate_json(files["pack.json"])
    except ValidationError as error:
        fields = {str(item["loc"][0]) for item in error.errors() if item["loc"]}
        known_fields = "、".join(sorted(fields & ThemeManifest.model_fields.keys()))
        raise ThemePackError(
            f"pack.json 格式无效{f'，请检查 {known_fields}' if known_fields else ''}。"
        ) from None
    if manifest.id == BUILTIN_THEME_PACK_ID or not _valid_path(manifest.id):
        raise ThemePackError("材质包 ID 已保留或不适用于文件夹名称。")
    if directory is not None and directory != manifest.id:
        raise ThemePackError("pack.json 的 id 必须与目录名一致。")
    if manifest.entry_css is None:
        manifest.entry_css = [name for name in _DEFAULT_CSS if name in files]
    if any(_suffix(name) != ".css" or name not in files for name in manifest.entry_css):
        raise ThemePackError("entry_css 必须引用包内已有的 CSS 文件。")
    if any(
        _suffix(icon.src) not in _IMAGE_SUFFIXES or icon.src not in files
        for icon in manifest.icons.values()
    ):
        raise ThemePackError("icons 必须引用包内已有的图片文件。")

    errors: list[str] = []
    digest = hashlib.sha256()
    for name, content in sorted(files.items()):
        digest.update(name.encode("ascii") + b"\0" + hashlib.sha256(content).digest())
        try:
            if _suffix(name) == ".css":
                _check_css(name, _text(name, content), manifest.id, files)
            elif _suffix(name) == ".svg":
                _check_svg(_text(name, content))
        except ThemePackError as error:
            errors.extend(f"{name}：{message}" for message in error.errors)
        except RecursionError:
            errors.append(f"{name}：结构嵌套过深。")
    if errors:
        raise ThemePackError(*errors)
    return ThemePack(manifest, digest.hexdigest(), MappingProxyType(files))


def _linked(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _read_directory(directory: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    folded_names: set[str] = set()
    remaining = MAX_PACK_BYTES
    pending = [directory]
    while pending:
        for path in pending.pop().iterdir():
            name = path.relative_to(directory).as_posix()
            if _linked(path) or not _valid_path(name):
                raise ThemePackError("材质包含链接或不允许的文件名。")
            folded = name.casefold()
            if folded in folded_names:
                raise ThemePackError("材质包含在 Windows 下重名的路径。")
            folded_names.add(folded)
            if path.is_dir():
                pending.append(path)
                continue
            if not path.is_file() or not _file_allowed(name):
                raise ThemePackError("材质包含不允许的文件类型。")
            if len(files) >= MAX_PACK_FILES:
                raise ThemePackError("材质包文件数超过 200。")
            with path.open("rb") as stream:
                data = stream.read(remaining + 1)
            remaining -= len(data)
            if remaining < 0:
                raise ThemePackError("材质包总大小超过 40 MiB。")
            files[name] = data
    return files


def _zip_members(archive: ZipFile) -> dict[str, ZipInfo]:
    files: dict[str, ZipInfo] = {}
    seen: set[str] = set()
    size = 0
    for info in archive.infolist():
        name = info.filename.rstrip("/") if info.is_dir() else info.filename
        kind = stat.S_IFMT(info.external_attr >> 16)
        expected = stat.S_IFDIR if info.is_dir() else stat.S_IFREG
        if (
            kind not in {0, expected}
            or info.orig_filename != info.filename
            or not _valid_path(name)
            or name.casefold() in seen
            or info.flag_bits & 1
        ):
            raise ThemePackError("ZIP 含不允许的路径、文件类型、重名或加密成员。")
        seen.add(name.casefold())
        if info.is_dir():
            continue
        size += info.file_size
        if len(files) >= MAX_PACK_FILES or size > MAX_PACK_BYTES:
            raise ThemePackError("ZIP 解压后超过 200 个文件或 40 MiB。")
        files[name] = info
    if "pack.json" not in files:
        roots = {name.partition("/")[0] for name in files}
        if len(roots) == 1 and f"{next(iter(roots))}/pack.json" in files:
            files = {name.partition("/")[2]: info for name, info in files.items()}
    if "pack.json" not in files:
        raise ThemePackError("ZIP 必须在根目录或唯一顶层目录内包含 pack.json。")
    if any(not _file_allowed(name) for name in files):
        raise ThemePackError("ZIP 含不允许的文件类型。")
    for name in files:
        if any(str(parent) in files for parent in PurePosixPath(name).parents):
            raise ThemePackError("ZIP 成员同时用作文件和目录。")
    return files


def _read_zip(content: bytes) -> dict[str, bytes]:
    if len(content) > MAX_ZIP_BYTES:
        raise ThemePackError("ZIP 压缩包超过 20 MiB。")
    try:
        with ZipFile(BytesIO(content)) as archive:
            files: dict[str, bytes] = {}
            remaining = MAX_PACK_BYTES
            for name, info in _zip_members(archive).items():
                with archive.open(info) as stream:
                    files[name] = stream.read(remaining + 1)
                remaining -= len(files[name])
                if remaining < 0:
                    raise ThemePackError("ZIP 解压后超过 40 MiB。")
            return files
    except (BadZipFile, RuntimeError, NotImplementedError, ValueError, OSError) as error:
        if isinstance(error, ThemePackError):
            raise
        raise ThemePackError("ZIP 文件损坏或使用了不支持的压缩格式。") from None


class ThemePackService:
    """目录与上传包共用同一套验证，操作期间只发布完整快照。"""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._lock = RLock()

    def _directory(self, pack_id: str) -> Path:
        if not _PACK_ID.fullmatch(pack_id) or not _valid_path(pack_id):
            raise ThemePackError("材质包 ID 无效。")
        if _linked(self._root):
            raise ThemePackError("材质包根目录不能是链接。")
        return self._root / pack_id

    def load(self, pack_id: str) -> ThemePack:
        """从当前目录读取并验证一次快照。"""
        if pack_id == BUILTIN_THEME_PACK_ID:
            return _BUILTIN
        with self._lock:
            path = self._directory(pack_id)
            if _linked(path):
                raise ThemePackError("材质包目录不能是链接。")
            if not path.exists():
                raise ThemePackMissing("材质包不存在。")
            if not path.is_dir():
                raise ThemePackError("材质包必须放在目录内。")
            try:
                return _validated_pack(_read_directory(path), pack_id)
            except OSError:
                raise ThemePackError("无法读取材质包目录或文件。") from None

    def scan(self) -> tuple[list[ThemePack], list[InvalidThemePack]]:
        """列出有效包，同时保留无效目录的诊断。"""
        with self._lock:
            packs = [_BUILTIN]
            invalid: list[InvalidThemePack] = []
            if _linked(self._root):
                raise ThemePackError("材质包根目录不能是链接。")
            if not self._root.exists():
                return packs, invalid
            for path in sorted(self._root.iterdir()):
                if path.name.startswith(".") or not (path.is_dir() or _linked(path)):
                    continue
                try:
                    if path.name == BUILTIN_THEME_PACK_ID:
                        raise ThemePackError("目录名与内置材质包冲突。")
                    packs.append(self.load(path.name))
                except ThemePackError as error:
                    invalid.append(InvalidThemePack(path.name, path.name, error.errors))
            return packs, invalid

    def install(self, content: bytes, *, overwrite: bool = False) -> ThemePack:
        """验证后在同盘发布完整目录。"""
        files = _read_zip(content)
        pack = _validated_pack(files)
        with self._lock:
            target = self._directory(pack.manifest.id)
            if _linked(target) or (target.exists() and not target.is_dir()):
                raise ThemePackConflict("目标目录被链接或同名文件占用。")
            if target.exists() and not overwrite:
                raise ThemePackConflict("已有同名材质包。")
            self._root.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=".staging-", dir=self._root) as temporary:
                staging = Path(temporary)
                fresh = staging / "new"
                fresh.mkdir()
                for name, data in files.items():
                    path = fresh / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                previous = staging / "old"
                if target.exists():
                    target.rename(previous)
                try:
                    fresh.rename(target)
                except OSError:
                    if previous.exists():
                        previous.rename(target)
                    raise
            return pack

    def delete(self, pack_id: str) -> None:
        """移除指定用户包。"""
        if pack_id == BUILTIN_THEME_PACK_ID:
            raise ThemePackError("不能删除内置材质包。")
        with self._lock:
            path = self._directory(pack_id)
            if _linked(path):
                raise ThemePackError("不能删除指向别处的链接。")
            if not path.is_dir():
                raise ThemePackMissing("材质包不存在。")
            if path.resolve().parent != self._root.resolve():
                raise ThemePackError("材质包目录越界。")
            shutil.rmtree(path)

    def template_zip(self) -> bytes:
        """生成可直接导入的默认示例。"""
        manifest = ThemeManifest(
            schema_version=1,
            id="warm-paper-template",
            name="暖纸材质模板",
            version="1.0.0",
            modes=["light", "dark"],
            entry_css=list(_DEFAULT_CSS),
        )
        output = BytesIO()
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr(
                "pack.json", json.dumps(manifest.model_dump(), ensure_ascii=False, indent=2)
            )
            archive.writestr(
                "tokens.css",
                "/* 在这里调整亮色和暗色的设计变量。 */\n:root {}\n:root[data-theme='dark'] {}\n",
            )
            archive.writestr(
                "surfaces.css",
                "/* 可将示例贴图换成自己的九宫格材质。 */\n"
                ':root { --mat-organ-tile-image: url("textures/organ-tile.png"); }\n',
            )
            archive.writestr("motion.css", "/* 在这里调整动效变量或定义关键帧。 */\n:root {}\n")
            archive.writestr(
                "README.md",
                "# 暖纸材质模板\n\n"
                "修改 pack.json 的标识和名称后即可重新打包。资源使用包内相对路径。\n",
            )
            archive.write(
                Path(__file__).with_name("static") / "organ-tile.png", "textures/organ-tile.png"
            )
        return output.getvalue()
