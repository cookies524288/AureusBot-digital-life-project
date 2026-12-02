"""同一个设置/人设合同可选用开发源码或明确指定的已构建产物，不触发构建。"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

from aureus.web import server
from aureus.web.console_assets import register_console_assets
from tests.web.test_console_model_editor_appearance import source_console


@pytest.fixture(autouse=True)
def settings_bundle(monkeypatch: pytest.MonkeyPatch) -> None:
    bundle = os.environ.get("AUREUS_SETTINGS_TEST_BUNDLE")
    if bundle:
        root = Path(bundle).resolve(strict=True)
        assert (root / "index.html").is_file()
        monkeypatch.setattr(
            server,
            "register_console_assets",
            lambda app, _, *, default: register_console_assets(app, root, default=default),
        )


@contextmanager
def settings_console(origin: str, cache: Path) -> Iterator[str]:
    bundle = os.environ.get("AUREUS_SETTINGS_TEST_BUNDLE")
    if bundle:
        with httpx.Client(base_url=origin, trust_env=False) as client:
            assert client.get("/config").content == (Path(bundle) / "index.html").read_bytes()
        yield origin
    else:
        with source_console(origin, cache) as source:
            yield source
