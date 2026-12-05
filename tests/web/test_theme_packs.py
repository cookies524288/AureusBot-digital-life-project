"""D310 材质包 API 合同，使用临时目录和合成材质。"""

import io
import json
import zipfile
from pathlib import Path

from aureus.common import AureusPaths
from aureus.web.config_files import ConfigService
from tests.web.test_timeline_api import Rig

DEFAULT = "builtin-warm-paper"
ORIGIN = {"Origin": "http://testserver"}
API = "/api/theme-packs"


def archive(pack_id: str) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as bundle:
        bundle.writestr(
            "pack.json",
            json.dumps(
                {
                    "schema_version": 1,
                    "id": pack_id,
                    "name": pack_id,
                    "version": "1.0.0",
                    "modes": ["light"],
                }
            ),
        )
        bundle.writestr("tokens.css", ":root { --mat-card-bg: transparent; }")
        bundle.writestr("icons/sample.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')
    return output.getvalue()


def test_theme_pack_management_and_public_assets(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    settings = ConfigService(paths)
    rig = Rig(tmp_path, config_files=settings)
    client = rig.client
    try:
        assert client.get(f"{API}/active").json()["active_id"] == DEFAULT
        assert client.get(API).status_code == 401
        assert client.get("/themes/synthetic-paper/tokens.css").status_code == 403
        rig.log_in()
        zip_file = {"file": ("theme.zip", archive("synthetic-paper"), "application/zip")}
        uploaded = client.post(f"{API}/import", files=zip_file, headers=ORIGIN)
        assert uploaded.status_code == 200, uploaded.text
        asset = uploaded.json()["entry_css"][0]
        assert client.get(asset).status_code == 200
        assert client.post(f"{API}/import", files=zip_file, headers=ORIGIN).status_code == 409
        assert (
            client.post(
                f"{API}/import", files=zip_file, data={"overwrite": "true"}, headers=ORIGIN
            ).status_code
            == 200
        )
        assert client.put(f"{API}/active", json={"pack_id": "synthetic-paper"}).status_code == 403
        active = client.put(f"{API}/active", json={"pack_id": "synthetic-paper"}, headers=ORIGIN)
        assert active.status_code == 200, active.text
        assert settings.read_runtime()[1].web.theme_pack == "synthetic-paper"
        assert not settings.restart_required

        cookies = dict(client.cookies)
        client.cookies.clear()
        assert client.get(f"{API}/active").json() == active.json()
        response = client.get(asset)
        assert response.headers["Cache-Control"] == "private, no-cache"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"
        assert client.head(asset).headers["Content-Length"] == str(len(response.content))
        svg = client.get("/themes/synthetic-paper/icons/sample.svg")
        assert svg.headers["Content-Security-Policy"] == "sandbox; default-src 'none'"

        (paths.themes_dir / "synthetic-paper" / "pack.json").write_text("{}", encoding="utf-8")
        fallback = client.get(f"{API}/active").json()
        assert fallback["fallback_to_default"] and fallback["fallback_reason"]
        assert fallback["pack"]["id"] == DEFAULT
        assert str(tmp_path) not in fallback["fallback_reason"]
        client.cookies.update(cookies)
        assert client.get(API).json()["invalid_packs"][0]["id"] == "synthetic-paper"
        assert client.delete(f"{API}/synthetic-paper", headers=ORIGIN).status_code == 204
        assert settings.read_runtime()[1].web.theme_pack == DEFAULT
        assert client.delete(f"{API}/{DEFAULT}", headers=ORIGIN).status_code == 400
        template = client.get(f"{API}/template.zip")
        assert template.status_code == 200
        imported = client.post(
            f"{API}/import",
            headers=ORIGIN,
            files={
                "file": ("template.zip", template.content, "application/zip"),
            },
        )
        assert imported.status_code == 200, imported.text
    finally:
        rig.close()
