"""官方只读插件的后端示例：只使用宿主提供的 storage/schedule。

它不读取数据库、身份或密钥，也不直接调用器官；所有访问都经过
``PluginContext``，用于验证官方插件在 worker 进程内的最小生命周期。
"""

from __future__ import annotations

from typing import Any

_context: Any = None


def activate(context: Any) -> None:
    """记录启动状态，并注册一个低频维护任务。"""
    global _context
    _context = context
    context.storage.set("status", "active")

    def tick() -> None:
        ticks = context.storage.get("ticks") or 0
        context.storage.set("ticks", int(ticks) + 1)

    context.schedule.every(3600, tick, name="welcome-hourly-tick")


def deactivate() -> None:
    """正常停用时留下可观察的状态；不清理用户数据。"""
    if _context is not None:
        _context.storage.set("status", "stopped")
