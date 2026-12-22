"""用假数据压测网页读接口和后台写入，给出 3.119–3.125 的基线（D207）。

脚本只在 `--workdir` 下生成假数据根目录，组装真实的存储和网页应用，在同一进程里
运行：后台线程按心跳的频率写入收件箱、语言观察、表达索引和时间线，同时按真实前端
的并发方式请求学习页和平台会话。不发网络请求、不调模型、不读 `aureus_home/`。

用法：`uv run python scripts/bench_web_load.py --workdir E:/somewhere --duration 60`。
第二次运行同一个 `--workdir` 会沿用已有假数据，只重新压测。
分窗模式在上述命令中替换时长，并指定全新报告路径：
短测：`--duration 6 --window-seconds 2 --jsonl-report short.jsonl`。
24 小时：`--duration 86400 --window-seconds 60 --jsonl-report day.jsonl`。
"""

import argparse
import asyncio
import ctypes
import json
import logging
import math
import random
import sys
import time
import tracemalloc
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Iterator
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Lock
from typing import TextIO
from uuid import uuid4

import httpx
from fastapi import FastAPI
from PIL import Image

import aureus
from aureus.channels import WebChannel
from aureus.common import AureusPaths, Clock, SystemClock, WebConfig
from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    remove_write_timing_observer,
    write_transaction,
)
from aureus.common.statistics import linear_percentile
from aureus.heartbeat import (
    MessageRoute,
    Perception,
    TrustLevel,
    VisibilityScope,
)
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.live import LiveEventHub
from aureus.memory import (
    EmojiStore,
    ExpressionVectorIndex,
    LanguageKind,
    LanguageStore,
)
from aureus.memory.emoji import emoji_media_type
from aureus.memory.expression_ranking import fingerprint
from aureus.memory.language import LanguageEntry, LanguageSample
from aureus.memory.workbench_id_backfill import (
    EmojiWorkbenchIdSource,
    LanguageWorkbenchIdSource,
    WorkbenchIdBackfill,
)
from aureus.timeline import ActorType, TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SameLoopBridge, SessionStore, WebAuth
from aureus.web.app_context import (
    WebAppContext,
    WebCoreDeps,
    WebFeatureFlags,
    WebServiceDeps,
    WebStoreDeps,
)
from aureus.web.server import create_app_from_context

# 默认规模按 D207 的证据挑：足够复现写门闩排队，又不至于生成一整天。
DEFAULT_EXPRESSION_COUNT = 5000
DEFAULT_JARGON_COUNT = 1000
DEFAULT_EMOJI_COUNT = 2000
DEFAULT_INBOX_COUNT = 20000
DEFAULT_VECTOR_COUNT = 5000
DEFAULT_DURATION_SECONDS = 60.0
LOOP_PROBE_SECONDS = 0.1
DEFAULT_SERIAL_REQUESTS = 100
DEFAULT_SEED = 20261129
DEFAULT_WORKDIR = Path(__file__).resolve().parent.parent / ".bench"

# 后台写入的间隔（秒）；与心跳里的真实节奏同一量级。
INBOX_WRITE_INTERVAL = 0.1
LANGUAGE_OBSERVE_INTERVAL = 2.0
EXPRESSION_PUBLISH_INTERVAL = 30.0
TIMELINE_WRITE_INTERVAL = 5.0

# 压测期间每个接口的并发数；学习页正常只开一个标签，平台会话和缩略图会同时读。
LIST_CONCURRENCY = 1
THUMBNAIL_CONCURRENCY = 2
APPROVAL_PAUSE_SECONDS = 0.2

# 会话假数据：固定写成若干群，收件箱总条数由参数决定。
INBOX_CONVERSATION_COUNT = 30
INBOX_PLATFORM = "bench"
INBOX_ACCOUNT = "bench-account"
MESSAGE_PAGE_LIMIT = 50

VECTOR_DIMENSION = 32
INDEX_SPACE = "bench.expression"
INDEX_BATCH_SIZE = 20
# 直接写库的批次上限；短事务之间释放写门闩（D210 的同一原则）。
SEED_BATCH_SIZE = 200
# 审批和缩略图用的表情样本数。
TARGET_EMOJI_COUNT = 24

BENCH_PASSWORD = "-".join(("bench", "password", "123"))
BENCH_ORIGIN = "http://bench.local"
STATE_FILE_NAME = "bench-state.json"
LOG_FORMAT = "%(levelname)s %(name)s %(message)s"


@dataclass(frozen=True)
class Scale:
    """一次压测的假数据规模；全部由固定随机种子生成。"""

    expressions: int
    jargons: int
    emojis: int
    inbox_messages: int
    vectors: int
    seed: int


@dataclass
class RequestStats:
    """每个接口的耗时样本（毫秒）和非 2xx 计数。"""

    durations: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    failures: Counter[str] = field(default_factory=Counter)

    def add(self, name: str, milliseconds: float, status: int) -> None:
        """记录一次请求；2xx 以外只计数，不改变耗时样本。"""
        self.durations[name].append(milliseconds)
        if not 200 <= status < 300:
            self.failures[name] += 1


@dataclass
class WriteStats:
    """写事务的次数、最长等待和最长持有；回调来自工作线程。"""

    counts: Counter[str] = field(default_factory=Counter)
    failures: Counter[str] = field(default_factory=Counter)
    max_waited: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    max_queue_waited: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    max_held: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    max_held_sample: dict[str, dict[str, object]] = field(default_factory=dict)
    _lock: Lock = field(default_factory=Lock)

    def record(self, timing: WriteTiming) -> None:
        """收到一次写事务的耗时。"""
        with self._lock:
            self.counts[timing.operation] += 1
            if timing.result != "committed":
                self.failures[timing.operation] += 1
            self.max_waited[timing.operation] = max(
                self.max_waited[timing.operation], timing.waited_seconds
            )
            self.max_queue_waited[timing.operation] = max(
                self.max_queue_waited[timing.operation], timing.queue_waited_seconds
            )
            previous = self.max_held.get(timing.operation)
            if previous is None or timing.held_seconds > previous:
                self.max_held[timing.operation] = timing.held_seconds
                self.max_held_sample[timing.operation] = _write_sample(timing)


def _write_sample(timing: WriteTiming) -> dict[str, object]:
    """只保留同一次写入的计时证据，不记录库路径。"""
    phases = timing.phases
    phases_ms = None
    if phases is not None:
        phases_ms = {
            name: None if value is None else value * 1000.0
            for name, value in (
                ("connection", phases.connection_seconds),
                ("begin", phases.begin_seconds),
                ("body", phases.body_seconds),
                ("transaction_exit", phases.transaction_exit_seconds),
                ("close", phases.close_seconds),
            )
        }
    return {
        "result": timing.result,
        "queued": timing.queued,
        "timing_scope": (
            "begin_to_transaction_exit" if timing.queued else "gate_acquired_to_release"
        ),
        "gate_wait_ms": timing.waited_seconds * 1000.0,
        "queue_wait_ms": timing.queue_waited_seconds * 1000.0,
        "writer_cpu_ms": (
            timing.writer_cpu_seconds * 1000.0 if timing.writer_cpu_seconds is not None else None
        ),
        "phases_ms": phases_ms,
        **(
            {
                "monotonic_started": timing.monotonic_started,
                "monotonic_ended": timing.monotonic_ended,
            }
            if timing.monotonic_started is not None and timing.monotonic_ended is not None
            else {}
        ),
    }


@dataclass
class BenchEnvironment:
    """压测用到的一组真实存储和网页应用。"""

    paths: AureusPaths
    clock: Clock
    timeline: TimelineDatabase
    sessions: SessionStore
    language: LanguageStore
    emojis: EmojiStore
    inbox: InboxStore
    index: ExpressionVectorIndex
    app: FastAPI
    emoji_count: int
    vector_entries: list[LanguageEntry]
    vector_values: list[tuple[float, ...]]
    first_conversation: ConversationKey


@dataclass(frozen=True)
class Endpoint:
    """一个压测接口：名字、并发数、单次请求动作。"""

    name: str
    concurrency: int
    request: Callable[[httpx.AsyncClient, int], Awaitable[int]]
    pause_seconds: float = 0.0


class _BenchHeartbeat:
    """网页通道只用到 submit；压测不真的进心跳。"""

    def submit(self, perception: Perception) -> bool:
        """收下感知表示成功，不改变任何状态。"""
        return True


@contextmanager
def open_environment(workdir: Path, scale: Scale) -> Iterator[BenchEnvironment]:
    """在 workdir 下准备假数据，组装真实存储和网页应用；退出时关闭连接。"""
    paths = AureusPaths(workdir.resolve())
    state_file = paths.home / STATE_FILE_NAME
    reuse = state_file.exists()
    emoji_count = _read_bench_state(state_file, scale) if reuse else scale.emojis
    if reuse:
        if not paths.database_file.exists():
            raise RuntimeError(
                f"{state_file} 还在，但 {paths.database_file} 不见了；请换一个 --workdir。"
            )
    else:
        _require_empty_database(paths.database_file)
    paths.ensure_directories()
    clock = SystemClock()
    with ExitStack() as stack:
        timeline = TimelineDatabase(paths.database_file, clock)
        timeline.open()
        stack.callback(timeline.close)
        sessions = SessionStore(paths.database_file, clock, WebConfig().session_days)
        sessions.open()
        stack.callback(sessions.close)
        language = LanguageStore(paths.database_file)
        language.open()
        emojis = EmojiStore(paths.database_file, paths.memory_dir, clock)
        emojis.open()
        stack.callback(emojis.thumbnails.close)
        index = ExpressionVectorIndex(paths.database_file)
        inbox = InboxStore(paths.database_file, clock)

        first_conversation = _conversation_key(0)
        if reuse:
            print(f"沿用 {paths.home} 里的假数据。", flush=True)
        else:
            emoji_count = _seed(paths, clock, language, scale)
            state_file.write_text(
                json.dumps(
                    {"seeded": True, "scale": asdict(scale), "emoji_count": emoji_count},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
                newline="\n",
            )

        # 直接写入的假数据没有工作台编号，先按启动整理任务补齐（不计入压测），
        # 让读接口在真实状态下只读查询（D208）。
        WorkbenchIdBackfill(
            [
                *(LanguageWorkbenchIdSource(language, kind) for kind in LanguageKind),
                EmojiWorkbenchIdSource(emojis),
            ]
        ).run()
        vector_entries, vector_values = _load_vectors(language, scale)
        app = _build_app(paths, clock, timeline, sessions, language, emojis, inbox)
        yield BenchEnvironment(
            paths,
            clock,
            timeline,
            sessions,
            language,
            emojis,
            inbox,
            index,
            app,
            emoji_count,
            vector_entries,
            vector_values,
            first_conversation,
        )


def _require_empty_database(database: Path) -> None:
    """目录里已有数据却没有记录文件时拒绝覆盖，避免删掉来历不明的内容。"""
    if database.exists():
        raise RuntimeError(
            f"{database} 已存在，但没有 {STATE_FILE_NAME}。请换一个 --workdir，"
            "或确认里面的数据可以删除后手动清掉。"
        )


def _read_bench_state(state_file: Path, scale: Scale) -> int:
    """仅复用与请求规模完全相同、且可核实来源的合成数据目录。"""
    invalid = f"{state_file} 初始化标记缺失或与本次规模不符；请另选一个 --workdir。"
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise RuntimeError(invalid) from error
    if not isinstance(state, dict) or set(state) != {"seeded", "scale", "emoji_count"}:
        raise RuntimeError(invalid)
    if state["seeded"] is not True:
        raise RuntimeError(invalid)
    saved_scale = state["scale"]
    expected_scale = asdict(scale)
    if not isinstance(saved_scale, dict) or set(saved_scale) != set(expected_scale):
        raise RuntimeError(invalid)
    if any(
        type(saved_scale[name]) is not int or saved_scale[name] != value
        for name, value in expected_scale.items()
    ):
        raise RuntimeError(invalid)
    emoji_count = state["emoji_count"]
    if type(emoji_count) is not int or emoji_count < 2 or emoji_count != scale.emojis:
        raise RuntimeError(invalid)
    return emoji_count


def _conversation_key(index: int) -> ConversationKey:
    """第 index 个假群聊的完整会话键。"""
    return ConversationKey(INBOX_PLATFORM, INBOX_ACCOUNT, "group", f"bench-group-{index}")


def _seed(paths: AureusPaths, clock: Clock, language: LanguageStore, scale: Scale) -> int:
    """生成语言、表情、收件箱和向量假数据，返回表情张数。

    基础行直接按 200 行一批写入数据库，是为了让基准生成时间可控、可重复；工作台
    编号随后由启动整理任务补齐（D208），列表读取本身不写库。
    """
    print(f"生成假数据：表达 {scale.expressions}、黑话 {scale.jargons}…", flush=True)
    _seed_language(paths.database_file, scale)
    print(f"生成表情 {scale.emojis} 张…", flush=True)
    _seed_emojis(paths.database_file, paths.memory_dir, clock, scale)
    print(f"生成收件箱 {scale.inbox_messages} 条…", flush=True)
    _seed_inbox(paths.database_file, clock, scale)
    print(f"生成表达索引向量 {scale.vectors} 条…", flush=True)
    _seed_vectors(paths.database_file, language, scale)
    return scale.emojis


def _seed_language(database: Path, scale: Scale) -> None:
    """直接写入合成表达和黑话；编号由启动整理任务随后补齐。"""
    next_id = 1
    for count, kind, label in (
        (scale.expressions, LanguageKind.EXPRESSION, "合成表达"),
        (scale.jargons, LanguageKind.JARGON, "合成黑话"),
    ):
        for start in range(0, count, SEED_BATCH_SIZE):
            rows = [
                (next_id + number, kind.value, f"{label} {number}", f"合成释义 {number}", "")
                for number in range(start, min(start + SEED_BATCH_SIZE, count))
            ]
            with write_transaction(database, operation="bench.seed_language") as connection:
                connection.executemany(
                    """INSERT INTO language_manual (id, kind, text, detail, example)
                       VALUES (?, ?, ?, ?, ?)""",
                    rows,
                )
        next_id += count


def _seed_emojis(database: Path, memory_dir: Path, clock: Clock, scale: Scale) -> None:
    """直接写入表情目录和原件文件；缩略图在压测开始前按目标集预热。"""
    randomizer = random.Random(scale.seed)
    attachments = memory_dir / "attachments"
    attachments.mkdir(parents=True, exist_ok=True)
    collected = clock.now().timestamp()
    for start in range(0, scale.emojis, SEED_BATCH_SIZE):
        rows = []
        files = []
        for number in range(start, min(start + SEED_BATCH_SIZE, scale.emojis)):
            color = (
                randomizer.randrange(256),
                randomizer.randrange(256),
                randomizer.randrange(256),
            )
            data = _emoji_image(number, color)
            digest = sha256(data).hexdigest()
            files.append((digest, data))
            rows.append(
                (
                    digest,
                    f"合成表情 {number}",
                    "[]",
                    int(number < 500),
                    0,
                    1,
                    number % 5,
                    collected + number,
                    None,
                    "[]",
                    json.dumps([f"合成组 {number % 10}"], ensure_ascii=False),
                    emoji_media_type(data),
                )
            )
        for digest, data in files:
            (attachments / digest).write_bytes(data)
        with write_transaction(database, operation="bench.seed_emoji") as connection:
            connection.executemany(
                """INSERT INTO emoji_assets (digest, description, tags, is_registered,
                       is_banned, collection_count, use_count, first_collected_at,
                       last_used_at, emotion_tags, content_tags, media_type)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )


def _emoji_image(number: int, color: tuple[int, int, int]) -> bytes:
    """生成一张 24×24 的小图：偶数 PNG、奇数 GIF，像素里带序号保证不重复。"""
    is_png = number % 2 == 0
    pixel = (number % 256, (number // 256) % 256, color[2], 255)
    with (
        Image.new("RGBA", (24, 24), (*color, 255))
        if is_png
        else Image.new("RGB", (24, 24), color) as image,
        BytesIO() as output,
    ):
        image.putpixel((0, 0), pixel)
        image.save(output, "PNG" if is_png else "GIF")
        return output.getvalue()


def _seed_inbox(database: Path, clock: Clock, scale: Scale) -> None:
    """直接写入合成群和消息；序号由显式 id 推进，后台写入接着往后编号。"""
    conversations = [
        (
            INBOX_PLATFORM,
            INBOX_ACCOUNT,
            "group",
            f"bench-group-{number}",
            "",
            f"合成群 {number}",
        )
        for number in range(INBOX_CONVERSATION_COUNT)
    ]
    with write_transaction(database, operation="bench.seed_inbox") as connection:
        connection.executemany(
            """INSERT INTO inbox_conversations
                   (platform, account_id, kind, recipient_id, temporary_group_id, name)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (platform, account_id, kind, recipient_id, temporary_group_id)
               DO UPDATE SET name = excluded.name""",
            conversations,
        )
        identifiers = {
            row["recipient_id"]: row["id"]
            for row in connection.execute(
                """SELECT id, recipient_id FROM inbox_conversations
                   WHERE platform = ? AND account_id = ?""",
                (INBOX_PLATFORM, INBOX_ACCOUNT),
            )
        }

    stamp = clock.now().isoformat()
    for start in range(0, scale.inbox_messages, SEED_BATCH_SIZE):
        rows = []
        for number in range(start, min(start + SEED_BATCH_SIZE, scale.inbox_messages)):
            conversation = number % INBOX_CONVERSATION_COUNT
            key = _conversation_key(conversation)
            rows.append(
                (
                    number + 1,
                    identifiers[key.recipient_id],
                    f"bench-message-{number}",
                    f"bench-sender-{number % 97}",
                    f"合成用户 {number % 97}",
                    f"合成消息 {number}",
                    VisibilityScope.USER_ONLY.value,
                    TrustLevel.VERIFIED_CONTACT.value,
                    0,
                    None,
                    None,
                    f"bench-source-{number}",
                    stamp,
                    stamp,
                    "[]",
                    "incoming",
                    "[]",
                )
            )
        with write_transaction(database, operation="bench.seed_inbox") as connection:
            connection.executemany(
                """INSERT INTO inbox_messages (id, conversation_id, message_id, sender_id,
                       sender_name, content, visibility, trust, mentioned, quoted_message_id,
                       source_timestamp, source_message_id, timestamp, received_at,
                       attachments, direction, components)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )


def _vector_values(seed: int, count: int) -> list[tuple[float, ...]]:
    """固定种子生成单位范围附近的正向量；真实模型不需要参与。"""
    randomizer = random.Random(seed)
    return [
        tuple(randomizer.uniform(-1.0, 1.0) for _ in range(VECTOR_DIMENSION)) for _ in range(count)
    ]


def _seed_vectors(database: Path, language: LanguageStore, scale: Scale) -> None:
    """直接写入向量初始快照；分簇留给后台的真实发布路径计算。"""
    entries = _expression_entries(language, scale.vectors)
    values = _vector_values(scale.seed, len(entries))
    for start in range(0, len(entries), SEED_BATCH_SIZE):
        rows = [
            (
                INDEX_SPACE,
                entry.entry_key,
                fingerprint(entry),
                json.dumps(values[start + offset]),
                VECTOR_DIMENSION,
                0,
            )
            for offset, entry in enumerate(entries[start : start + SEED_BATCH_SIZE])
        ]
        with write_transaction(database, operation="bench.seed_vectors") as connection:
            connection.executemany(
                """INSERT INTO expression_runtime_vectors
                       (space, entry_key, fingerprint, vector, dimension, cluster)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT (space, entry_key) DO UPDATE SET
                       fingerprint = excluded.fingerprint, vector = excluded.vector,
                       dimension = excluded.dimension, cluster = excluded.cluster""",
                rows,
            )


def _load_vectors(
    language: LanguageStore, scale: Scale
) -> tuple[list[LanguageEntry], list[tuple[float, ...]]]:
    """读取后台发布用的表达和向量；没有表达时返回空表。"""
    entries = _expression_entries(language, scale.vectors)
    return entries, _vector_values(scale.seed, len(entries))


def _expression_entries(language: LanguageStore, limit: int) -> list[LanguageEntry]:
    """取前 limit 条表达；数量不足时用现有全部。"""
    return language.entries(LanguageKind.EXPRESSION)[:limit]


def _build_app(
    paths: AureusPaths,
    clock: Clock,
    timeline: TimelineDatabase,
    sessions: SessionStore,
    language: LanguageStore,
    emojis: EmojiStore,
    inbox: InboxStore,
) -> FastAPI:
    """按真实依赖组装网页应用；登录用脚本自己的密码文件。"""
    config = WebConfig()
    passwords = PasswordStore(paths.web_password_file)
    passwords.set_password(BENCH_PASSWORD)
    auth = WebAuth(passwords, sessions, LoginLimiter(config, clock))
    channel = WebChannel(_BenchHeartbeat())
    return create_app_from_context(
        WebAppContext(
            core=WebCoreDeps(
                config=config,
                auth=auth,
                clock=clock,
                bridge=SameLoopBridge(),
                live_hub=LiveEventHub(),
                channel=channel,
            ),
            stores=WebStoreDeps(
                timeline_db=timeline,
                session_store=sessions,
                inbox_store=inbox,
                resource_language=language,
                resource_emojis=emojis,
                resource_database=paths.database_file,
            ),
            services=WebServiceDeps(allows_inbox_conversation=lambda _key: True),
            flags=WebFeatureFlags.from_config(config),
        )
    )


async def resolve_emoji_targets(client: httpx.AsyncClient, count: int) -> list[tuple[int, str]]:
    """用一次真实的列表读取取审批和缩略图要用的少量表情。

    编号已经在启动整理任务里补齐，这次读取只按编号取前几条，发生在计时开始前。
    """
    response = await client.get(
        "/api/webui/emoji/list", params={"page": 1, "page_size": count, "sort_by": "recent"}
    )
    if response.status_code != 200:
        raise RuntimeError(f"读取压测表情失败：status={response.status_code} {response.text}")
    targets = [(int(item["id"]), str(item["emoji_hash"])) for item in response.json()["data"]]
    if len(targets) < 2:
        raise RuntimeError(f"假数据里的表情不足 2 张（只有 {len(targets)} 张）。")
    return targets


def prewarm_hit_thumbnails(emojis: EmojiStore, targets: list[tuple[int, str]]) -> None:
    """把命中组的缩略图在计时开始前生成好；未命中组由压测请求自己走冷路径。"""
    for _identifier, digest in targets[: max(1, len(targets) // 2)]:
        if emojis.thumbnails.cached(digest) is not None:
            continue
        data = emojis.read_catalog_media(digest)
        if data is None:
            raise RuntimeError(f"假表情缺少原件：{digest}")
        emojis.thumbnails.render(digest, data)


def _endpoints(
    environment: BenchEnvironment, emoji_targets: list[tuple[int, str]]
) -> list[Endpoint]:
    """真实前端会同时做的读请求，以及一张表情的审批。"""
    emoji_count = len(emoji_targets)
    hit_targets = emoji_targets[: max(1, emoji_count // 2)]
    cold_targets = emoji_targets[max(1, emoji_count // 2) :] or hit_targets
    approval_requests = 0

    def list_request(
        kind: str, page_size: int, **filters: str
    ) -> Callable[[httpx.AsyncClient, int], Awaitable[int]]:
        async def request(client: httpx.AsyncClient, _worker: int) -> int:
            response = await client.get(
                f"/api/webui/{kind}/list", params={"page": 1, "page_size": page_size, **filters}
            )
            return response.status_code

        return request

    async def emoji_stats(client: httpx.AsyncClient, _worker: int) -> int:
        response = await client.get("/api/webui/emoji/stats/summary")
        return response.status_code

    async def approval(client: httpx.AsyncClient, worker: int) -> int:
        nonlocal approval_requests
        request_number = approval_requests
        approval_requests += 1
        identifier = emoji_targets[(worker + request_number) % emoji_count][0]
        verdict = "approved" if request_number // emoji_count % 2 == 0 else "rejected"
        response = await client.patch(
            f"/api/webui/emoji/{identifier}/review", json={"verdict": verdict}
        )
        return response.status_code

    async def thumbnail_hit(client: httpx.AsyncClient, worker: int) -> int:
        identifier = hit_targets[worker % len(hit_targets)][0]
        response = await client.get(f"/api/webui/emoji/{identifier}/thumbnail")
        return response.status_code

    async def thumbnail_cold(client: httpx.AsyncClient, worker: int) -> int:
        identifier, digest = cold_targets[worker % len(cold_targets)]
        await asyncio.to_thread(environment.emojis.thumbnails.evict, digest)
        response = await client.get(f"/api/webui/emoji/{identifier}/thumbnail")
        return response.status_code

    async def conversations(client: httpx.AsyncClient, _worker: int) -> int:
        response = await client.get("/api/inbox/conversations")
        return response.status_code

    async def messages(client: httpx.AsyncClient, worker: int) -> int:
        key = environment.first_conversation
        response = await client.get(
            "/api/inbox/messages",
            params={
                "platform": key.platform,
                "account_id": key.account_id,
                "kind": key.kind,
                "recipient_id": key.recipient_id,
                "page": worker % 5 + 1,
                "limit": MESSAGE_PAGE_LIMIT,
            },
        )
        return response.status_code

    endpoints = [
        Endpoint(f"{kind}_list_{size}", LIST_CONCURRENCY, list_request(kind, size))
        for kind in ("expression", "jargon")
        for size in (24, 48, 96)
    ]
    endpoints.extend(
        Endpoint(f"emoji_list_{size}", LIST_CONCURRENCY, list_request("emoji", size))
        for size in (24, 48, 96)
    )
    endpoints.extend(
        Endpoint(
            f"emoji_list_format_{size}", LIST_CONCURRENCY, list_request("emoji", size, format="png")
        )
        for size in (24, 48, 96)
    )
    endpoints.extend(
        [
            Endpoint("emoji_stats", 1, emoji_stats),
            Endpoint("emoji_review", 1, approval, pause_seconds=APPROVAL_PAUSE_SECONDS),
            Endpoint("thumbnail_hit", THUMBNAIL_CONCURRENCY, thumbnail_hit),
            Endpoint("thumbnail_cold", THUMBNAIL_CONCURRENCY, thumbnail_cold),
            Endpoint("inbox_conversations", 1, conversations),
            Endpoint("inbox_messages", 1, messages),
        ]
    )
    return endpoints


async def _request_worker(
    client: httpx.AsyncClient,
    endpoint: Endpoint,
    worker: int,
    deadline: float,
    stop: asyncio.Event,
    stats: RequestStats,
    windows: "WindowReport | None" = None,
) -> None:
    """一直请求到 deadline；单次失败按非 2xx 计数，不中断这一轮。"""
    while not stop.is_set() and time.perf_counter() < deadline:
        started = time.perf_counter()
        status = await endpoint.request(client, worker)
        finished = time.perf_counter()
        stats.add(endpoint.name, (finished - started) * 1000.0, status)
        if windows is not None:
            windows.record_request(endpoint.name, started, finished)
        if endpoint.pause_seconds:
            await asyncio.sleep(endpoint.pause_seconds)


async def _sleep_until_stop(stop: asyncio.Event, seconds: float) -> None:
    """等待下一次写入间隔；收到停止信号时立即返回。"""
    with suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)


async def _background_writer(
    stop: asyncio.Event, interval: float, action: Callable[[], object]
) -> None:
    """按固定间隔在线程里执行一次同步写入，收到停止信号后退出。"""
    while not stop.is_set():
        await _sleep_until_stop(stop, interval)
        if stop.is_set():
            return
        await asyncio.to_thread(action)


def _inbox_writer(inbox: InboxStore) -> Callable[[], object]:
    """每 100 毫秒写入一条收件箱消息，模拟心跳处理来信。"""
    run_id = uuid4().hex
    counter = Counter()

    def write() -> object:
        counter["messages"] += 1
        number = counter["messages"]
        key = _conversation_key(number % INBOX_CONVERSATION_COUNT)
        return inbox.add(
            Perception(
                channel=INBOX_PLATFORM,
                sender_id="bench-background-sender",
                content=f"后台合成消息 {number}",
                visibility=VisibilityScope.USER_ONLY,
                trust=TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute(
                    account_id=key.account_id,
                    kind=key.kind,
                    recipient_id=key.recipient_id,
                    message_id=f"bench-background-{run_id}-{number}",
                ),
            ),
            sender_name="后台合成用户",
            conversation_name=f"合成群 {number % INBOX_CONVERSATION_COUNT}",
        )

    return write


def _language_writer(language: LanguageStore) -> Callable[[], object]:
    """每 2 秒写一次语言观察。"""
    run_id = uuid4().hex
    counter = Counter()

    def write() -> object:
        counter["samples"] += 1
        number = counter["samples"]
        return language.observe(
            [
                LanguageSample(
                    source_key=f"bench-observation-{run_id}-{number}",
                    record_id=number,
                    speaker="后台合成用户",
                    content=f"后台合成观察 {number}",
                )
            ],
            [],
        )

    return write


def _publish_writer(
    index: ExpressionVectorIndex,
    entries: list[LanguageEntry],
    values: list[tuple[float, ...]],
) -> Callable[[], object]:
    """每 30 秒发布一小批表达向量；整张快照比对仍是当前代码的真实开销。"""
    cursor = Counter()

    def write() -> object:
        if not entries:
            return None
        start = cursor["offset"] % len(entries)
        cursor["offset"] += INDEX_BATCH_SIZE
        batch_entries = entries[start : start + INDEX_BATCH_SIZE]
        batch_values = [
            (values[(start + offset)][0] + 0.01, *values[(start + offset)][1:])
            for offset in range(len(batch_entries))
        ]
        return index.publish(INDEX_SPACE, batch_entries, batch_values)

    return write


def _timeline_writer(timeline: TimelineDatabase) -> Callable[[], object]:
    """每 5 秒追加一条时间线记录。"""
    counter = Counter()

    def write() -> object:
        counter["records"] += 1
        return timeline.append(
            "bench.background_write",
            f"后台合成时间线 {counter['records']}",
            ActorType.SYSTEM,
        )

    return write


if sys.platform == "win32":
    from ctypes import wintypes

    class _ProcessMemoryCounters(ctypes.Structure):
        """Windows PROCESS_MEMORY_COUNTERS, using pointer-sized byte counts."""

        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.GetCurrentProcess.restype = wintypes.HANDLE
    _memory_info = _kernel.K32GetProcessMemoryInfo
    _memory_info.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_ProcessMemoryCounters),
        wintypes.DWORD,
    ]
    _memory_info.restype = wintypes.BOOL


def _sidecar_size(database: Path, suffix: str) -> int:
    """Measure SQLite sidecars without opening the database or triggering a checkpoint."""
    try:
        return database.with_name(database.name + suffix).stat().st_size
    except FileNotFoundError:
        # SQLite can remove either file as the last connection closes.
        return 0


def _resident_bytes() -> int | None:
    """Sample the current process working set at the window boundary on Windows."""
    if sys.platform != "win32":
        return None
    counters = _ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    if not _memory_info(_kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return counters.WorkingSetSize


@dataclass
class _LoopDelay:
    """当窗事件循环回调次数和最迟一次的相对时间。"""

    count: int = 0
    max_ms: float | None = None
    due_ms: float | None = None
    observed_ms: float | None = None

    @property
    def interval(self) -> tuple[float, float] | None:
        if self.due_ms is None or self.observed_ms is None:
            return None
        return self.due_ms, self.observed_ms


@dataclass
class WindowReport:
    """每个窗口只保留当窗样本，报告刷盘后复用采样容器。"""

    stream: TextIO
    seconds: int
    scale: Scale
    expected_windows: int
    number: int = 0
    _origin: float = field(init=False)
    _timer: asyncio.TimerHandle | None = field(default=None, init=False)
    _peaks: dict[str, tuple[float, float]] = field(default_factory=dict, init=False)
    _delay: _LoopDelay = field(default_factory=_LoopDelay, init=False)

    def start(self, origin: float) -> None:
        """请求与调度诊断共用负载起点，不在换窗时重置。"""
        self._origin = origin
        self._schedule_probe(origin)

    def _schedule_probe(self, now: float) -> None:
        self._timer = asyncio.get_running_loop().call_later(
            LOOP_PROBE_SECONDS, self._observe_loop, now + LOOP_PROBE_SECONDS
        )

    def _observe_loop(self, due: float) -> None:
        observed = time.perf_counter()
        delay_ms = max(0.0, observed - due) * 1000.0
        self._delay.count += 1
        if self._delay.max_ms is None or delay_ms > self._delay.max_ms:
            self._delay.max_ms = delay_ms
            self._delay.due_ms = (due - self._origin) * 1000.0
            self._delay.observed_ms = (observed - self._origin) * 1000.0
        self._schedule_probe(observed)

    def stop(self) -> None:
        """停止本轮的调度探针。"""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def record_request(self, name: str, started: float, finished: float) -> None:
        """在请求完成时归窗，保留首个最长请求的完整起止点。"""
        peak = self._peaks.get(name)
        if peak is None or finished - started > peak[1] - peak[0]:
            self._peaks[name] = (started, finished)

    def write(
        self,
        environment: BenchEnvironment,
        endpoints: list[Endpoint],
        stats: RequestStats,
        writes: WriteStats,
        elapsed: float,
        no_writers: bool,
    ) -> None:
        """每窗单独验收，缺样或请求失败则保留证据并退出。"""
        self.number += 1
        missing = [item.name for item in endpoints if not stats.durations.get(item.name)]
        with writes._lock:
            payload = report_payload(
                stats, writes, scale=self.scale, duration=elapsed, no_writers=no_writers
            )
            writes.counts.clear()
            writes.failures.clear()
            writes.max_waited.clear()
            writes.max_queue_waited.clear()
            writes.max_held.clear()
            writes.max_held_sample.clear()
        report_writes = payload["writes"]
        if not isinstance(report_writes, dict):
            raise RuntimeError("压测报告 writes 字段不是对象")
        for operation in report_writes.values():
            if not isinstance(operation, dict):
                continue
            sample = operation["max_held_sample"]
            write_start = sample.pop("monotonic_started", None)
            write_end = sample.pop("monotonic_ended", None)
            if not isinstance(write_start, (float, int)) or not isinstance(write_end, (float, int)):
                sample["interval_ms"] = None
                sample["time_overlap_only_not_causality"] = None
                continue
            write_start = (write_start - self._origin) * 1000
            write_end = (write_end - self._origin) * 1000
            sample["interval_ms"] = [write_start, write_end]
            overlaps: dict[str, object] = {}
            for name, (request_start, request_end) in self._peaks.items():
                request_start_ms = (request_start - self._origin) * 1000
                request_end_ms = (request_end - self._origin) * 1000
                overlap = min(write_end, request_end_ms) - max(write_start, request_start_ms)
                if overlap > 0:
                    overlaps[name] = {
                        "interval_ms": [request_start_ms, request_end_ms],
                        "overlap_ms": overlap,
                    }
            loop_interval = self._delay.interval
            if loop_interval is not None:
                overlap = min(write_end, loop_interval[1]) - max(write_start, loop_interval[0])
                if overlap > 0:
                    overlaps["loop_delay"] = {
                        "interval_ms": list(loop_interval),
                        "overlap_ms": overlap,
                    }
            sample["time_overlap_only_not_causality"] = overlaps
        payload.update(
            window=self.number,
            expected_windows=self.expected_windows,
            window_seconds=self.seconds,
            peak_requests={
                name: {
                    "start_ms": (started - self._origin) * 1000.0,
                    "end_ms": (finished - self._origin) * 1000.0,
                }
                for name, (started, finished) in self._peaks.items()
            },
            loop_delay=asdict(self._delay),
            missing_endpoints=missing,
            active_tasks=len(asyncio.all_tasks()),
            python_heap_bytes=tracemalloc.get_traced_memory()[0],
            resident_bytes=_resident_bytes(),
            database_bytes=environment.paths.database_file.stat().st_size,
            wal_bytes=_sidecar_size(environment.paths.database_file, "-wal"),
            shm_bytes=_sidecar_size(environment.paths.database_file, "-shm"),
            ok=bool(endpoints) and not missing and not stats.failures,
        )
        self.stream.write(json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n")
        self.stream.flush()
        if not payload["ok"]:
            raise RuntimeError(f"第 {self.number} 窗缺样 {missing}，请求失败 {stats.failures}")
        stats.durations.clear()
        stats.failures.clear()
        self._peaks.clear()
        self._delay = _LoopDelay()


async def run_bench(
    environment: BenchEnvironment,
    duration: float,
    *,
    no_writers: bool = False,
    windows: WindowReport | None = None,
) -> tuple[RequestStats, WriteStats]:
    """同时跑请求和后台写入，收集两张表的数据。"""
    stats = RequestStats()
    write_stats = WriteStats()
    observing = False
    try:
        transport = httpx.ASGITransport(app=environment.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url=BENCH_ORIGIN,
            headers={"Origin": BENCH_ORIGIN},
        ) as client:
            login = await client.post("/api/login", json={"password": BENCH_PASSWORD})
            if login.status_code != 200:
                raise RuntimeError(f"压测登录失败：status={login.status_code} {login.text}")

            # 目标解析和缩略图预热属于准备工作，不计入耗时表和写事务表。
            targets = await resolve_emoji_targets(
                client, min(TARGET_EMOJI_COUNT, environment.emoji_count)
            )
            if not environment.emojis.catalog_format_counts().get("png"):
                raise RuntimeError("假数据没有 PNG 格式记录；请换一个 --workdir 重新生成。")
            await asyncio.to_thread(prewarm_hit_thumbnails, environment.emojis, targets)
            endpoints = _endpoints(environment, targets)
            add_write_timing_observer(write_stats.record)
            observing = True

            start = time.perf_counter()
            if windows is not None:
                windows.start(start)
            deadline = start + duration
            stop = asyncio.Event()
            background = []
            if not no_writers:
                background = [
                    (INBOX_WRITE_INTERVAL, _inbox_writer(environment.inbox)),
                    (LANGUAGE_OBSERVE_INTERVAL, _language_writer(environment.language)),
                    (
                        EXPRESSION_PUBLISH_INTERVAL,
                        _publish_writer(
                            environment.index,
                            environment.vector_entries,
                            environment.vector_values,
                        ),
                    ),
                    (TIMELINE_WRITE_INTERVAL, _timeline_writer(environment.timeline)),
                ]
            async with asyncio.TaskGroup() as group:
                for endpoint in endpoints:
                    for worker in range(endpoint.concurrency):
                        group.create_task(
                            _request_worker(
                                client, endpoint, worker, deadline, stop, stats, windows
                            )
                        )
                for interval, action in background:
                    group.create_task(_background_writer(stop, interval, action))
                previous = start
                if windows is not None:
                    for offset in range(windows.seconds, int(duration), windows.seconds):
                        await asyncio.sleep(start + offset - time.perf_counter())
                        now = time.perf_counter()
                        windows.write(
                            environment, endpoints, stats, write_stats, now - previous, no_writers
                        )
                        previous = now
                await asyncio.sleep(deadline - time.perf_counter())
                # 让在途请求自己跑完，避免取消把最后一条误记成 500；写门闩上限保证不会无限等。
                stop.set()
            if windows is not None:
                windows.write(
                    environment,
                    endpoints,
                    stats,
                    write_stats,
                    time.perf_counter() - previous,
                    no_writers,
                )
    finally:
        if windows is not None:
            windows.stop()
        if observing:
            remove_write_timing_observer(write_stats.record)
    return stats, write_stats


async def run_serial_list(
    environment: BenchEnvironment, requests_per_endpoint: int
) -> RequestStats:
    """逐个列表接口串行请求，测量单用户延迟；不跑后台写入和其它端点。"""
    stats = RequestStats()
    transport = httpx.ASGITransport(app=environment.app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url=BENCH_ORIGIN,
        headers={"Origin": BENCH_ORIGIN},
    ) as client:
        login = await client.post("/api/login", json={"password": BENCH_PASSWORD})
        if login.status_code != 200:
            raise RuntimeError(f"串行压测登录失败：status={login.status_code} {login.text}")
        targets = await resolve_emoji_targets(
            client, min(TARGET_EMOJI_COUNT, environment.emoji_count)
        )
        endpoints = [
            endpoint
            for endpoint in _endpoints(environment, targets)
            if endpoint.name.startswith(("expression_list_", "jargon_list_", "emoji_list_"))
        ]
        for endpoint in endpoints:
            for _ in range(requests_per_endpoint):
                started = time.perf_counter()
                status = await endpoint.request(client, 0)
                stats.add(endpoint.name, (time.perf_counter() - started) * 1000.0, status)
    return stats


def print_request_report(stats: RequestStats) -> None:
    """打印请求耗时表。"""
    print()
    print("请求耗时（毫秒）")
    print(f"{'接口':<28}{'请求数':>8}{'p50':>10}{'p95':>10}{'最大':>10}{'非2xx':>8}")
    for name in stats.durations:
        samples = stats.durations[name]
        print(
            f"{name:<28}{len(samples):>8}{linear_percentile(samples, 0.5):>10.1f}"
            f"{linear_percentile(samples, 0.95):>10.1f}{max(samples):>10.1f}"
            f"{stats.failures[name]:>8}"
        )


def print_write_report(write_stats: WriteStats) -> None:
    """打印写事务表。"""
    print()
    print("写事务（毫秒）")
    print(f"{'操作名':<44}{'次数':>8}{'最长等待':>12}{'最长持有':>12}")
    for operation in sorted(write_stats.counts, key=lambda name: -write_stats.max_held[name]):
        print(
            f"{operation:<44}{write_stats.counts[operation]:>8}"
            f"{write_stats.max_waited[operation] * 1000.0:>12.1f}"
            f"{write_stats.max_held[operation] * 1000.0:>12.1f}"
        )


def print_report(stats: RequestStats, write_stats: WriteStats) -> None:
    """打印请求耗时和写事务两张表。"""
    print_request_report(stats)
    print_write_report(write_stats)


def report_payload(
    stats: RequestStats,
    write_stats: WriteStats,
    *,
    scale: Scale,
    duration: float,
    no_writers: bool,
) -> dict[str, object]:
    """把一次压测结果整理成可序列化报告，供发布门禁读取。"""
    endpoints = {
        name: {
            "count": len(samples),
            "p50_ms": linear_percentile(samples, 0.5),
            "p95_ms": linear_percentile(samples, 0.95),
            "p99_ms": linear_percentile(samples, 0.99),
            "max_ms": max(samples),
            "non_2xx": stats.failures[name],
        }
        for name, samples in stats.durations.items()
    }
    writes = {
        operation: {
            "count": write_stats.counts[operation],
            "failed_count": write_stats.failures[operation],
            "max_wait_ms": write_stats.max_waited[operation] * 1000.0,
            "max_queue_wait_ms": write_stats.max_queue_waited[operation] * 1000.0,
            "max_held_ms": write_stats.max_held[operation] * 1000.0,
            "max_held_sample": write_stats.max_held_sample[operation],
        }
        for operation in sorted(write_stats.counts)
    }
    return {
        "aureus_package": str(Path(aureus.__file__).resolve()),
        "scale": asdict(scale),
        "duration_seconds": duration,
        "no_writers": no_writers,
        "endpoints": endpoints,
        "writes": writes,
        "totals": {
            "requests": sum(len(samples) for samples in stats.durations.values()),
            "non_2xx": sum(stats.failures.values()),
        },
    }


def parse_args(arguments: list[str] | None = None) -> argparse.Namespace:
    """解析压测参数；默认值就是任务单里的基线规模。"""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--workdir", type=Path, default=DEFAULT_WORKDIR, help="假数据根目录，默认项目下 .bench/"
    )
    parser.add_argument("--duration", type=float, default=DEFAULT_DURATION_SECONDS, help="压测秒数")
    parser.add_argument("--no-writers", action="store_true", help="不运行后台写入，保留请求负载")
    parser.add_argument(
        "--expressions", type=int, default=DEFAULT_EXPRESSION_COUNT, help="合成表达条数"
    )
    parser.add_argument("--jargons", type=int, default=DEFAULT_JARGON_COUNT, help="合成黑话条数")
    parser.add_argument(
        "--emojis", type=int, default=DEFAULT_EMOJI_COUNT, help="合成表情张数（至少 2）"
    )
    parser.add_argument(
        "--inbox",
        dest="inbox_messages",
        type=int,
        default=DEFAULT_INBOX_COUNT,
        help="收件箱合成消息条数",
    )
    parser.add_argument(
        "--vectors", type=int, default=DEFAULT_VECTOR_COUNT, help="表达索引向量条数"
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="随机种子")
    parser.add_argument(
        "--serial",
        action="store_true",
        help="单用户串行列表模式：逐个列表接口请求，不跑后台写入和其它端点",
    )
    parser.add_argument(
        "--serial-requests",
        type=int,
        default=DEFAULT_SERIAL_REQUESTS,
        help="串行模式每个列表接口的请求次数",
    )
    parser.add_argument(
        "--json-report",
        type=Path,
        default=None,
        help="把本次压测结果另存为 JSON，供发布门禁读取",
    )
    parser.add_argument("--window-seconds", type=int, help="耐久采样窗口秒数，须整除压测时长")
    parser.add_argument("--jsonl-report", type=Path, help="每窗追加一行的全新报告路径")
    return parser.parse_args(arguments)


def main(arguments: list[str] | None = None) -> int:
    """生成假数据并压测；数据只在 --workdir，不碰真实数据根目录。"""
    args = parse_args(arguments)
    if not math.isfinite(args.duration) or args.duration <= 0:
        raise ValueError("--duration 必须大于 0")
    if args.expressions < 1 or args.jargons < 1 or args.emojis < 2:
        raise ValueError("--expressions、--jargons 至少 1，--emojis 至少 2")
    if args.inbox_messages < 1 or args.vectors < 1:
        raise ValueError("--inbox、--vectors 至少 1")
    if args.serial_requests < 1:
        raise ValueError("--serial-requests 必须大于 0")
    logging.basicConfig(level=logging.ERROR, format=LOG_FORMAT)
    scale = Scale(
        args.expressions,
        args.jargons,
        args.emojis,
        args.inbox_messages,
        min(args.vectors, args.expressions),
        args.seed,
    )
    if args.window_seconds is not None or args.jsonl_report is not None:
        if args.serial or args.json_report or not args.jsonl_report or not args.window_seconds:
            raise ValueError(
                "分窗模式须同时指定 --window-seconds 和 --jsonl-report，不能混用其他模式"
            )
        if args.window_seconds < 1 or args.duration % args.window_seconds:
            raise ValueError("--window-seconds 必须为整除压测时长的正整数")
        args.jsonl_report.parent.mkdir(parents=True, exist_ok=True)
        with args.jsonl_report.open("x", encoding="utf-8", newline="\n") as stream:
            windows = WindowReport(
                stream, args.window_seconds, scale, int(args.duration / args.window_seconds)
            )
            with open_environment(args.workdir, scale) as environment:
                tracemalloc.start()
                try:
                    asyncio.run(
                        run_bench(
                            environment, args.duration, no_writers=args.no_writers, windows=windows
                        )
                    )
                finally:
                    tracemalloc.stop()
        return 0
    with open_environment(args.workdir, scale) as environment:
        if args.serial:
            print(
                f"串行列表压测：每个接口 {args.serial_requests} 次，"
                f"workdir={environment.paths.home}。",
                flush=True,
            )
            serial_stats = asyncio.run(run_serial_list(environment, args.serial_requests))
            print_request_report(serial_stats)
            if args.json_report is not None:
                args.json_report.parent.mkdir(parents=True, exist_ok=True)
                payload = report_payload(
                    serial_stats,
                    WriteStats(),
                    scale=scale,
                    duration=0.0,
                    no_writers=True,
                )
                payload["serial"] = True
                payload["requests_per_endpoint"] = args.serial_requests
                args.json_report.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                    newline="\n",
                )
            return 0
        print(
            f"压测 {args.duration:.0f} 秒，workdir={environment.paths.home}，"
            f"表情 {environment.emoji_count} 张。",
            flush=True,
        )
        stats, write_stats = asyncio.run(
            run_bench(environment, args.duration, no_writers=args.no_writers)
        )
    print_report(stats, write_stats)
    if args.json_report is not None:
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        payload = report_payload(
            stats,
            write_stats,
            scale=scale,
            duration=args.duration,
            no_writers=args.no_writers,
        )
        args.json_report.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
            newline="\n",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
