"""为交换页浏览器验证选择源码或同一只读构建产物，不触发构建。"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

import httpx
import pytest

from aureus.web import server as web_server
from aureus.web.console_assets import register_console_assets
from tests.web.test_console_memory_pictures import PictureService, _picture_service
from tests.web.test_console_model_editor_appearance import source_console


@contextmanager
def transfer_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[PictureService, str]]:
    selected = os.environ.get("AUREUS_TRANSFER_TEST_BUNDLE")
    expected = None
    if selected:
        bundle = Path(selected).resolve(strict=True)
        expected = (bundle / "index.html").read_bytes()
        monkeypatch.setattr(
            web_server,
            "register_console_assets",
            lambda app, _: register_console_assets(app, bundle),
        )
    with _picture_service(tmp_path, None) as service:
        if selected:
            assert expected is not None
            with httpx.Client(base_url=service.origin, trust_env=False) as client:
                response = client.get("/memory/transfer")
                response.raise_for_status()
                assert response.content == expected
            (tmp_path / "bundle-index.sha256").write_text(sha256(expected).hexdigest())
            yield service, service.origin
        else:
            with source_console(service.origin, tmp_path) as origin:
                yield service, origin
