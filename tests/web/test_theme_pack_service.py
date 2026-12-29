"""使用合成主题验证声明式材质资源服务。"""

import json
import re
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from aureus.web import theme_packs
from aureus.web.theme_packs import (
    BUILTIN_THEME_PACK_ID,
    ThemePackConflict,
    ThemePackError,
    ThemePackMissing,
    ThemePackService,
)


def _files(pack_id: str = "demo", **fields: object) -> dict[str, bytes]:
    manifest = {
        "schema_version": 1,
        "id": pack_id,
        "name": "合成材质",
        "version": "1.0.0",
        "modes": ["light"],
        **fields,
    }
    return {"pack.json": json.dumps(manifest).encode()}


def _zip(files: dict[str, bytes], prefix: str = "") -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for path, content in files.items():
            archive.writestr(prefix + path, content)
    return buffer.getvalue()


def test_template_roundtrip_and_builtin(tmp_path: Path) -> None:
    service = ThemePackService(tmp_path / "themes")
    packs, invalid = service.scan()
    assert [pack.manifest.id for pack in packs] == [BUILTIN_THEME_PACK_ID]
    assert not invalid
    pack = service.install(service.template_zip())
    entries = pack.manifest.entry_css
    assert entries is not None
    assert entries == ["tokens.css", "surfaces.css", "motion.css"]
    assert pack.public_metadata()["entry_css"] == [
        f"/themes/{pack.manifest.id}/{name}" for name in entries
    ]
    assert pack.asset("textures/organ-tile.png")
    assert pack.asset("README.md") is None
    assert (tmp_path / "themes" / pack.manifest.id / "README.md").is_file()
    assert service.load(pack.manifest.id).revision == pack.revision


def test_manual_changes_use_a_new_validated_snapshot(tmp_path: Path) -> None:
    service = ThemePackService(tmp_path)
    console = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
    registry = (console / "src/ui/icons/registry.ts").read_text(encoding="utf-8")
    names = re.findall(r"^  (\w+): 'M", registry, re.MULTILINE)
    assert set(names) == theme_packs._ICON_NAMES
    assert {"upload", "download", "autoLearn", "sparkle"} <= set(names)
    files = _files(icons={name: {"src": "icons/home.svg"} for name in names})
    files["tokens.css"] = b":root { --gold: #f0bf00; }"
    files["motion.css"] = b"@keyframes sample { from { opacity: .8 } to { opacity: 1 } }"
    files["icons/home.svg"] = (
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M0 0h8v8H0z"/></svg>'
    )
    initial = service.install(_zip(files, "sample/"))
    path = tmp_path / "demo/tokens.css"
    path.write_text(":root { --gold: #704220 }", encoding="utf-8")
    current = service.load("demo")
    assert initial.revision != current.revision
    assert initial.asset("tokens.css") == files["tokens.css"]
    assert current.asset("tokens.css") == path.read_bytes()
    assert current.asset("../tokens.css") is None
    assert current.public_metadata()["icons"] == {
        name: {"src": "/themes/demo/icons/home.svg", "mode": "mask"} for name in names
    }


def test_conflict_invalid_replacement_and_delete(tmp_path: Path) -> None:
    service = ThemePackService(tmp_path)
    original = service.install(_zip(_files()))
    with pytest.raises(ThemePackConflict):
        service.install(_zip(_files(name="另一份")))
    with pytest.raises(ThemePackError):
        service.install(_zip(_files(modes=["invalid"])), overwrite=True)
    assert service.load("demo").revision == original.revision
    changed = service.install(_zip(_files(name="另一份")), overwrite=True)
    assert service.load("demo").revision == changed.revision != original.revision
    with pytest.raises(ThemePackError, match="不能删除内置"):
        service.delete(BUILTIN_THEME_PACK_ID)
    service.delete("demo")
    with pytest.raises(ThemePackMissing):
        service.load("demo")


def test_invalid_manual_package_is_displayed_without_a_local_path(tmp_path: Path) -> None:
    path = tmp_path / "broken"
    path.mkdir()
    (path / "pack.json").write_bytes(_files("wrong-id")["pack.json"])
    packs, invalid = ThemePackService(tmp_path).scan()
    assert len(packs) == len(invalid) == 1
    assert invalid[0].id == invalid[0].directory == "broken"
    assert "目录名" in invalid[0].errors[0]
    assert str(tmp_path) not in invalid[0].errors[0]


@pytest.mark.parametrize(
    "fields",
    [
        {"schema_version": 2},
        {"modes": []},
        {"motion_presets": {"notice": "unknown"}},
        {"motion_presets": {"card-hover": "unknown"}},
        {"icons": {"unknown": {"src": "icon.png"}}},
        {"entry_css": ["not-included.css"]},
    ],
)
def test_unsupported_manifest_fields(tmp_path: Path, fields: dict[str, object]) -> None:
    with pytest.raises(ThemePackError):
        ThemePackService(tmp_path).install(_zip(_files("demo", **fields)))


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("extra.mjs", b""),
        ("document.html", b""),
        ("docs/README.md", b""),
        ("../outside.css", b""),
        ("assets/title .css", b""),
        ("assets/aux.svg", b""),
        ("tokens.css", b'@import "https://example.invalid/sheet.css";'),
        ("tokens.css", b':root { --image: url("https://example.invalid/image.png"); }'),
        ("tokens.css", b":root { height: expression(0); }"),
        ("tokens.css", b"@layer example { :root { --gold: tan } }"),
        ("icons/image.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>'),
        ("icons/image.svg", b'<svg xmlns="http://www.w3.org/2000/svg" onload=""/>'),
        ("icons/image.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>'),
    ],
)
def test_unapproved_files_and_declarations_are_rejected(
    tmp_path: Path, name: str, content: bytes
) -> None:
    service = ThemePackService(tmp_path)
    with pytest.raises(ThemePackError):
        service.install(_zip({**_files(), name: content}))
    assert not (tmp_path / "demo").exists()


def test_limits_before_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service = ThemePackService(tmp_path)
    content = _zip({**_files(), "image.png": b"data"})
    monkeypatch.setattr(theme_packs, "MAX_PACK_FILES", 1)
    with pytest.raises(ThemePackError, match="200"):
        service.install(content)
    monkeypatch.setattr(theme_packs, "MAX_PACK_FILES", 200)
    monkeypatch.setattr(theme_packs, "MAX_PACK_BYTES", 3)
    with pytest.raises(ThemePackError, match="40 MiB"):
        service.install(content)
    monkeypatch.setattr(theme_packs, "MAX_ZIP_BYTES", 3)
    with pytest.raises(ThemePackError, match="20 MiB"):
        service.install(content)


def test_extended_motion_presets_are_accepted(tmp_path: Path) -> None:
    """3.187 新增的四个动效槽位允许外部材质包声明合法预设。"""
    presets = {
        "card-hover": "lift",
        "tab-switch": "reveal",
        "control-feedback": "responsive",
        "item-enter": "rise",
    }
    pack = ThemePackService(tmp_path).install(_zip(_files("demo", motion_presets=presets)))
    assert pack.manifest.motion_presets == presets
