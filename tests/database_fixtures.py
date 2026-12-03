"""测试夹具共用数据库初始化。"""

from aureus.common import AureusPaths, Clock
from aureus.core.migrations import prepare_database


def prepare_test_database(paths: AureusPaths, clock: Clock) -> None:
    """在测试绕过 open_core 直接打开 store 前，把合成库建到当前迁移头。"""
    prepare_database(paths, clock)
