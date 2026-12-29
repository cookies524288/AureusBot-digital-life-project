"""Exercise an extracted Windows build from its own interpreter without starting Aureus."""

import asyncio
import hashlib
import json
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi import FastAPI

from aureus.cli import host, worker
from aureus.common import AureusPaths, ManualClock
from aureus.core.migrations import current_version, prepare_database, target_version
from aureus.identity import IdentityService
from aureus.web.console_assets import register_console_assets


async def _console(console: Path) -> None:
    manifest = json.loads((console / "build-manifest.json").read_text(encoding="utf-8"))
    for name, expected in manifest["files"].items():
        if hashlib.sha256((console / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Damaged console asset: {name}")
    app = FastAPI()
    register_console_assets(app, console)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        for path in ("/", "/plugins", "/console/source.zip", "/console/notices.txt"):
            response = await client.get(path)
            response.raise_for_status()
            if not response.content:
                raise ValueError(f"Empty response: {path}")
    print(f"Verified {len(manifest['files'])} assets and offline console routes.")


def main() -> None:
    """Require a blank disposable home and an isolated interpreter search path."""
    runtime = Path(sys.executable).parent
    root = runtime.parent
    if not sys.flags.isolated or any(not Path(p).is_relative_to(runtime) for p in sys.path):
        raise RuntimeError("Imported from outside the distribution.")
    for module in (host, worker, httpx):
        if not module.__file__ or not Path(module.__file__).is_relative_to(runtime):
            raise RuntimeError(f"Unexpected module origin: {module.__name__}")
    for name in ("Aureus.exe", "runtime/pythonw.exe", "scripts/webview2/WebView2Loader.dll"):
        if not (root / name).is_file():
            raise ValueError(f"Missing desktop file: {name}")
    paths = AureusPaths(root / "aureus_home")
    paths.home.mkdir()
    paths.config_dir.mkdir()
    shutil.copyfile(root / "config/identity.example.toml", paths.identity_file)
    IdentityService(paths).load_identity()
    clock = ManualClock(datetime(2026, 1, 1, tzinfo=UTC))
    result = prepare_database(paths, clock)
    if not result.fresh or current_version(paths) != target_version():
        raise RuntimeError("Fresh database migration failed.")
    print(f"Verified isolated interpreter, host, worker and migration to {result.to_version}.")
    asyncio.run(_console(Path(host.__file__).parents[1] / "web/static/console"))


if __name__ == "__main__":
    main()
