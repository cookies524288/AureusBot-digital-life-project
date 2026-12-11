"""官方梗百科在 worker 启动时检查更新，到期且获准时由宿主同步。"""

from aureus.plugins.sdk import PluginContext


def activate(context: PluginContext) -> None:
    """每小时检查每日更新是否到期；宿主在停用时取消定时任务。"""
    context.refresh_meme_catalog_if_due()
    context.schedule.every(3600, context.refresh_meme_catalog_if_due, name="meme-catalog-check")
