"""为正在运行的 Aureus 启动本机控制台开发预览。"""

import os
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from aureus.common.paths import HomePathError, resolve_startup_home
from aureus.web.runner import running_web_url

CONSOLE = Path(__file__).resolve().parents[1] / "frontend" / "aureus-console"


def main() -> int:
    """只传递已运行实例的端口，保留开发服务的退出码。"""
    try:
        address = running_web_url(resolve_startup_home())
    except HomePathError as error:
        raise SystemExit(str(error)) from error
    if not address:
        raise SystemExit("未发现运行中的控制台。请先启动 Aureus，并检查 AUREUS_HOME 是否一致。")
    npm = shutil.which("npm.cmd")
    if not npm or not (CONSOLE / "node_modules/vite/bin/vite.js").is_file():
        raise SystemExit("请先安装 Node.js，在 frontend/aureus-console 运行 npm ci。")
    print("实页预览中，发送消息和保存设置会写入真实数据。按 Ctrl+C 停止预览。", flush=True)
    return subprocess.run(
        [npm, "run", "live"],
        cwd=CONSOLE,
        env={**os.environ, "AUREUS_LIVE_PORT": str(urlsplit(address).port)},
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
