"""启动后分批补齐升级前资料的学习工作台编号（D208 第三条）。"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from threading import Lock
from typing import Protocol

from aureus.memory.emoji import EmojiStore
from aureus.memory.language import LanguageKind, LanguageStore
from aureus.memory.learning_workbench_ids import mark_backfill_finished

logger = logging.getLogger(__name__)

# 每批一个短写事务，批与批之间释放写门闩（D208 第三条）。
WORKBENCH_ID_BATCH_SIZE = 200


@dataclass(frozen=True)
class BackfillProgress:
    """整理任务的只读进度快照。"""

    done: int
    total: int
    finished: bool
    error: str | None


class WorkbenchIdSource(Protocol):
    """一类资料的缺编号查询与分批补齐入口。"""

    kind: str

    def missing_workbench_keys(self) -> list[str]:
        """只读列出缺少编号的条目键。"""
        ...

    def assign_workbench_ids(self, keys: Sequence[str]) -> None:
        """用一个写事务补齐这批条目的编号。"""
        ...


class LanguageWorkbenchIdSource:
    """一类语言资料（表达或黑话）的编号整理入口。"""

    def __init__(self, store: LanguageStore, kind: LanguageKind) -> None:
        self._store = store
        self._kind = kind
        self.kind = kind.value

    def missing_workbench_keys(self) -> list[str]:
        """只读列出这一类语言资料缺少编号的条目键。"""
        return self._store.missing_workbench_keys(self._kind)

    def assign_workbench_ids(self, keys: Sequence[str]) -> None:
        """用一个写事务补齐这一类语言资料的编号。"""
        self._store.assign_workbench_ids(self._kind, keys)


class EmojiWorkbenchIdSource:
    """表情目录的编号整理入口。"""

    kind = "emoji"

    def __init__(self, store: EmojiStore) -> None:
        self._store = store

    def missing_workbench_keys(self) -> list[str]:
        """只读列出表情目录缺少编号的条目键。"""
        return self._store.missing_workbench_keys()

    def assign_workbench_ids(self, keys: Sequence[str]) -> None:
        """用一个写事务补齐表情目录的编号。"""
        self._store.assign_workbench_ids(keys)


class EmojiMediaTypeSource:
    """表情格式列的启动整理入口（D211 第一条）。"""

    kind = "emoji_media_type"

    def __init__(self, store: EmojiStore) -> None:
        self._store = store

    def missing_workbench_keys(self) -> list[str]:
        """只读列出还没有格式列的表情内容指纹。"""
        return self._store.missing_media_type_digests()

    def assign_workbench_ids(self, keys: Sequence[str]) -> None:
        """用一个写事务写回这批表情的格式。"""
        self._store.assign_media_types(keys)


class WorkbenchIdBackfill:
    """启动后分批补齐升级前资料的工作台编号（D208 第三条）。"""

    def __init__(self, sources: Sequence[WorkbenchIdSource]) -> None:
        self._sources = tuple(sources)
        self._lock = Lock()
        self._done = 0
        self._total = 0
        self._finished = False
        self._error: str | None = None

    def run(self) -> None:
        """在工作线程里调用；异常记录进 progress.error 后重新抛出。"""
        counts: dict[str, int] = {}
        try:
            scanned = [(source, source.missing_workbench_keys()) for source in self._sources]
            total = sum(len(keys) for _, keys in scanned)
            with self._lock:
                self._total = total
            for source, keys in scanned:
                counts[source.kind] = len(keys)
                for start in range(0, len(keys), WORKBENCH_ID_BATCH_SIZE):
                    batch = keys[start : start + WORKBENCH_ID_BATCH_SIZE]
                    source.assign_workbench_ids(batch)
                    with self._lock:
                        self._done += len(batch)
        except BaseException as error:
            message = f"整理学习工作台编号失败：{error}"
            with self._lock:
                self._error = message
            logger.exception("整理学习工作台编号失败")
            raise
        with self._lock:
            self._finished = True
        mark_backfill_finished()
        logger.info(
            "学习工作台编号整理完成：%s",
            "，".join(f"{kind} {count} 条" for kind, count in counts.items()) or "没有资料",
        )

    def progress(self) -> BackfillProgress:
        """返回线程安全的进度快照。"""
        with self._lock:
            return BackfillProgress(self._done, self._total, self._finished, self._error)
