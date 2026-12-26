"""核心组装 core：启动和关闭流程（路线图 0.10，启动顺序见 15 号文档 7.6 节）。

顺序：单实例锁 → 读配置 → 设置日志 → 数据库迁移 → 解锁密钥库并补充日志过滤 →
明文密钥警告 → 读身份 → 打开时间线、身份版本历史（和 identity.toml 对一遍）、
账本、人物档案、反馈 → 注册器官、建安全网关 → 建生物状态和心跳。关闭时倒着来。

本模块没有放进 aureus.core 的 __init__ 导出：它要用心跳，心跳又要用 core 的生物模型，
导出会造成循环导入。要用时写 `from aureus.core.runtime import open_core`。
"""

import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from functools import partial
from time import monotonic

from loguru import logger

from aureus.actions.search import SearxngSearch
from aureus.actions.web import WebReader
from aureus.agenda import AgendaStore
from aureus.agenda.findings import FindingStore
from aureus.agenda.interests import InterestStore
from aureus.agenda.memos import MemoStore
from aureus.agenda.thoughts import ThoughtStore
from aureus.attention import WorkingMemory
from aureus.background import (
    PRIORITY_BACKGROUND,
    READ_MODEL_JOB_KIND,
    BackgroundScheduler,
    EmojiStatsReadModel,
    JobQueue,
    LanguageStatsReadModel,
    OverviewReadModel,
    ReadModelRegistry,
)
from aureus.body import Body, BodySampleStore
from aureus.channels import (
    QQ_CHANNEL_NAME,
    WEB_CHANNEL_NAME,
    WEB_USER_ID,
    QQChannel,
)
from aureus.channels.onebot_transport import OneBotError
from aureus.channels.qq_action_prepare import QQEmojiCallbacks
from aureus.channels.qq_desktop import DesktopError
from aureus.common import (
    AureusPaths,
    Clock,
    ConfigError,
    HeartbeatConfig,
    Settings,
    SystemClock,
    configure_logging,
    load_runtime_config,
    shutdown_logging,
)
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.common.logging_setup import hide_secrets
from aureus.common.sqlite import (
    ReadOnlyConnectionPool,
    register_read_pool,
    unregister_read_pool,
)
from aureus.common.vault import SecretVault
from aureus.common.web_identity import INTERNAL_ACCOUNTS
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.core.embedding_progress import EmbeddingProgress
from aureus.core.model_runtime import ModelRuntime
from aureus.core.snapshots import BYTES_PER_MEGABYTE, prune_snapshots
from aureus.feedback import FeedbackStore
from aureus.heartbeat import Heartbeat, Perception, registered_templates
from aureus.heartbeat.chat_assets import ApprovedAssets
from aureus.heartbeat.deps import (
    HeartbeatChannelDeps,
    HeartbeatConfigDeps,
    HeartbeatCoreDeps,
    HeartbeatDeps,
    HeartbeatMemoryDeps,
    HeartbeatSocialDeps,
)
from aureus.heartbeat.diary_runner import DiaryTracker
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.language_runner import (
    learning_evidence_available,
    learning_evidence_current,
    observed_original_current,
    previous_language_scope,
)
from aureus.heartbeat.maintainer_commands import accept_qq_command, match_command
from aureus.heartbeat.platform_directory import DirectoryUnavailableError
from aureus.heartbeat.public_gallery import PublicGallery
from aureus.heartbeat.qq_native_actions import QQNativePlatform
from aureus.heartbeat.qzone_operations import QzoneOperations
from aureus.heartbeat.qzone_platform import QzonePlatform
from aureus.heartbeat.session_notes import SessionSettingsStore
from aureus.heartbeat.style_guard import blocked_response
from aureus.heartbeat.typo_generator import ChineseTypoGenerator
from aureus.hormones import Hormones
from aureus.identity import Identity, IdentityHistory
from aureus.identity.service import IdentityService
from aureus.memory import (
    DiaryBook,
    EmojiStore,
    ExpressionVectorIndex,
    LanguageKind,
    LanguageStore,
    MemoryIndex,
)
from aureus.memory.meme_catalog import MemeCatalog
from aureus.memory.meme_wiki import MemeWiki
from aureus.memory.summary_work import discard_checkpoints
from aureus.memory.workbench_id_backfill import (
    EmojiMediaTypeSource,
    EmojiWorkbenchIdSource,
    LanguageWorkbenchIdSource,
    WorkbenchIdBackfill,
)
from aureus.mood import Mood
from aureus.organs import (
    FakePlanner,
    FakeReplyer,
    KeyResolver,
    OrganBus,
    PromptStore,
    load_models_config,
)
from aureus.organs.api_keys import warn_about_plaintext_keys
from aureus.people import AccountLink, AffinityBook, PeopleDirectory, PeopleError
from aureus.people.social_ledger import SocialLedger
from aureus.plugins import PluginBackendHost
from aureus.safety import EmergencyStop, Ledger, PermissionChecker, SafetyGateway
from aureus.safety.permissions import ACTION_READ_WEB
from aureus.timeline import TimelineDatabase

_SECONDS_PER_MINUTE = 60


@dataclass(frozen=True)
class Core:
    """组装好的核心：各个部件都在这里，心跳还没有开始跳（调用方决定什么时候 run）。"""

    paths: AureusPaths
    settings: Settings
    identity: Identity
    timeline: TimelineDatabase
    ledger: Ledger
    gateway: SafetyGateway
    heartbeat: Heartbeat
    people: PeopleDirectory
    identity_history: IdentityHistory
    feedback: FeedbackStore | None = None  # [feedback] enabled 关闭时为 None
    models: ModelRuntime | None = None
    qq: QQChannel | None = None
    qq_link: AccountLink | None = None
    inbox_store: InboxStore | None = None
    language: LanguageStore | None = None
    memory: MemoryIndex | None = None
    inbox_images: InboxImageIndex | None = None
    emoji_store: EmojiStore | None = None
    embedding_progress: EmbeddingProgress | None = None
    affinity: AffinityBook | None = None
    workbench_id_backfill: WorkbenchIdBackfill | None = None
    background: BackgroundScheduler | None = None
    read_models: ReadModelRegistry | None = None
    plugin_backends: PluginBackendHost | None = None
    memos: MemoStore | None = None
    write_queue: DatabaseWriteQueue | None = None


def open_people(
    paths: AureusPaths, clock: Clock, identity: Identity, stack: ExitStack
) -> PeopleDirectory:
    """打开人物档案，登记用户和用户的账号（1.8，05 号文档）。

    用户的账号来自 identity.toml，再加上本机终端和登录后的网页：终端只有本机能用，
    网页要密码登录（D63 第 8 条），所以都默认就是用户。
    账号已经登记在别人名下时报配置错误，不悄悄换主人。
    """
    people, _ = _open_owner(paths, clock, identity, stack, history=None)
    return people


def _open_owner(
    paths: AureusPaths,
    clock: Clock,
    identity: Identity,
    stack: ExitStack,
    *,
    history: IdentityHistory | None,
) -> tuple[PeopleDirectory, Identity]:
    """Commit cold registration and startup identity versions together (D455)."""
    people = PeopleDirectory(paths.database_file, clock)
    people.open()
    stack.callback(people.close)
    accounts = [(account.platform, account.id) for account in identity.user.accounts]
    try:
        if history is None:
            people.ensure_user(identity.user.name, accounts, internal=INTERNAL_ACCOUNTS)
        else:
            with history.edit_transaction() as conn:
                people.sync_user(conn, identity.user.name, accounts, internal=INTERNAL_ACCOUNTS)
                identity = history.stage_file(conn, identity, edited=())
    except PeopleError as error:
        raise ConfigError(f"身份配置里用户的账号有问题：{error}") from None
    return people, identity


def _build_organ_bus(
    paths: AureusPaths,
    heartbeat: HeartbeatConfig,
    resolver: KeyResolver,
    *,
    fake_organs: bool,
    clock: Clock,
) -> ModelRuntime:
    """注册器官。假器官模式不读 models.toml、不调用任何模型，不花钱。"""
    bus = OrganBus()
    models = ModelRuntime(
        bus,
        resolver,
        fake_organs=fake_organs,
        fake_reply_organ=heartbeat.reply_organ,
        fake_plan_organ=heartbeat.plan_organ,
        prompts=PromptStore(paths.home / "prompts.toml", registered_templates()),
        clock=clock,
        thought_deadline_seconds=heartbeat.thought_deadline_seconds,
        planner_subagent_organ=heartbeat.planner_subagent_organ,
    )
    if fake_organs:
        if heartbeat.plan_organ != heartbeat.reply_organ:
            bus.register(FakeReplyer(organ_id=heartbeat.reply_organ))
        bus.register(FakePlanner(organ_id=heartbeat.plan_organ))
        models.available_organs = frozenset(bus.list_organs())
        return models
    models_config = load_models_config(paths)
    models.apply(models.prepare(models_config))
    # 启动时就报错，而不是等用户说第一句话才发现器官不存在。
    if not bus.is_registered(heartbeat.reply_organ):
        raise ConfigError(
            f"心跳要用的回复器官 {heartbeat.reply_organ} 没有在 models.toml 里配置"
            f"（缺少 [organs.{heartbeat.reply_organ}]）。"
        )
    if not bus.is_registered(heartbeat.plan_organ):
        raise ConfigError(
            f"心跳要用的规划器官 {heartbeat.plan_organ} 没有在 models.toml 里配置"
            f"（缺少 [organs.{heartbeat.plan_organ}]）。"
        )
    return models


@contextmanager
def open_core(
    paths: AureusPaths,
    *,
    fake_organs: bool = False,
    qq_test_group: str | None = None,
    clock: Clock | None = None,
    to_console: bool = True,
) -> Iterator[Core]:
    """启动核心，退出 with 块时关闭。

    Args:
        paths: 数据根目录的路径集合。
        fake_organs: 用假器官代替真实模型（不花钱，用来试运行和测试）。
        qq_test_group: 本次进程允许收发消息的 QQ 群号，缺省沿用普通路由。
        clock: 时钟；不给就用真实时钟。
        to_console: 日志是否同时输出到终端。

    Yields:
        组装好的核心。

    Raises:
        ConfigError: 配置有问题。
        VaultError: 密钥库存在但打不开（不回退到明文 .env，D36）。
        SingleInstanceLockError: 另一个实例正在运行。
        IdentityError: 身份配置读不了。
    """
    the_clock = clock or SystemClock()
    paths.ensure_directories()
    with ExitStack() as stack, ExitStack() as pending_writes:
        identity_service = IdentityService(paths)
        stack.enter_context(identity_service.acquire_lock())
        runtime_config = load_runtime_config(paths)
        # 迁移也要留下结构化日志，所以先设置日志；此时还没解锁密钥，启动日志不含密钥。
        configure_logging(paths.log_dir, runtime_config.log_level, to_console=to_console)
        stack.callback(shutdown_logging)
        from aureus.core.migrations import current_version, prepare_database

        migration_started = monotonic()
        logger.info("迁移开始 role=worker")
        try:
            prepare_database(
                paths,
                the_clock,
                max_snapshot_bytes=(
                    runtime_config.snapshots.max_total_megabytes * BYTES_PER_MEGABYTE
                ),
            )
        except BaseException as error:
            logger.error(
                "迁移失败 role=worker elapsed_ms={} error_type={}",
                int((monotonic() - migration_started) * 1000),
                type(error).__name__,
            )
            raise
        # Alembic 的 fileConfig 会替换标准库根处理器；迁移后恢复项目日志桥接。
        configure_logging(paths.log_dir, runtime_config.log_level, to_console=to_console)
        logger.info(
            "迁移完成 role=worker elapsed_ms={} schema_version={}",
            int((monotonic() - migration_started) * 1000),
            current_version(paths),
        )
        settings = Settings(paths=paths, runtime=runtime_config)
        resolver = KeyResolver(
            paths.env_file, vault=SecretVault(paths.vault_file, paths.master_key_file)
        )
        hidden = resolver.all_secret_values()
        hide_secrets(hidden)
        warn_about_plaintext_keys(resolver)
        prune_snapshots(
            paths.snapshots_dir, settings.runtime.snapshots.max_total_megabytes * BYTES_PER_MEGABYTE
        )

        from_file = identity_service.load_identity()

        MemeWiki(paths.database_file).initialize()
        write_queue = DatabaseWriteQueue(paths.database_file)
        pending_writes.callback(write_queue.close)
        shared_read_pool = ReadOnlyConnectionPool(paths.database_file, max_connections=8)
        shared_read_pool.open()
        register_read_pool(paths.database_file, shared_read_pool)
        stack.callback(shared_read_pool.close)
        stack.callback(unregister_read_pool, paths.database_file, shared_read_pool)
        timeline = TimelineDatabase(paths.database_file, the_clock, write_queue=write_queue)
        timeline.open()
        stack.callback(timeline.close)
        # 人设后三层以数据库里的最新版本为准；identity.toml 改过的层在这里记成一次用户修改（D62）。
        identity_history = IdentityHistory(paths.database_file, the_clock)
        identity_history.open()
        stack.callback(identity_history.close)
        people, identity = _open_owner(paths, the_clock, from_file, stack, history=identity_history)
        runtime = settings.runtime
        calendar = runtime.time.build_calendar()
        ledger = Ledger(paths.database_file, the_clock, calendar=calendar)
        ledger.open()
        stack.callback(ledger.close)
        # 身体信号样本（D64）：启动时清掉超过保留期限的行；样本只是读数，不是经历。
        # 扮演模式（D65）是对照组：不创建身体，也不记样本。
        roleplay = runtime.heartbeat.roleplay_mode
        samples: BodySampleStore | None = None
        if not roleplay:
            samples = BodySampleStore(paths.database_file, the_clock)
            samples.open()
            stack.callback(samples.close)
            removed = samples.prune(runtime.body.sample_retention_days)
            if removed:
                logger.info("清理了 {} 行过期的身体信号样本", removed)
        # Disabling feedback removes the outcome input to confidence and mood.
        feedback: FeedbackStore | None = None
        if runtime.feedback.enabled:
            feedback = FeedbackStore(paths.database_file, runtime.feedback, the_clock)
            feedback.open()
            stack.callback(feedback.close)

        heartbeat_config = runtime.heartbeat
        if heartbeat_config.advance_biomodel is not None:
            logger.warning(
                "配置里的 [heartbeat] advance_biomodel 已不起作用（旧的生物模型在 D69 删除），"
                "请从配置里删掉它"
            )
        models = _build_organ_bus(
            paths, heartbeat_config, resolver, fake_organs=fake_organs, clock=the_clock
        )
        bus = models.bus
        # 网关和心跳共用同一个权限检查器，两边看到的急停状态一致（D54）。
        emergency_stop = EmergencyStop(paths.halt_file, the_clock)
        permissions = PermissionChecker(emergency_stop)
        # 身体和账本用同一个日历，每日额度和每月上限的边界一致（D55、D56）。
        body: Body | None = None
        if not roleplay:
            body = Body(
                runtime.body,
                runtime.safety.monthly_token_limit,
                ledger,
                the_clock,
                calendar,
                timeline=timeline,
            )
        else:
            logger.warning("扮演模式已开启：身体信号全部关闭，只在提示词里写「你有精力和心情」。")
        gateway = SafetyGateway(
            bus,
            ledger,
            timeline,
            the_clock,
            runtime.safety,
            permissions,
            energy_gate=body,
            response_check=lambda request, response: blocked_response(
                runtime.style_guard, request, response
            ),
        )
        # 激素（D69）：关掉开关或扮演模式（D65，对照组只有提示词）时不创建。
        hormones = Hormones(runtime.hormones) if runtime.hormones.enabled and not roleplay else None
        # 好感（D71）：扮演模式是对照组，和激素一样不创建；关掉时不记变化、不进上下文。
        # 日程（D74）：记下答应的事、到期提醒、兑现记账；扮演模式是对照组，不创建。
        agenda: AgendaStore | None = None
        if runtime.agenda.enabled and not roleplay:
            agenda = AgendaStore(paths.database_file, the_clock, runtime.agenda)
            agenda.open()
            stack.callback(agenda.close)
        # 心情（D73）：扮演模式是对照组，不创建；关掉时不算心情、不进上下文。
        mood = Mood(runtime.mood) if runtime.mood.enabled and not roleplay else None
        affinity: AffinityBook | None = None
        if runtime.people.affinity_enabled and not roleplay:
            affinity = AffinityBook(
                paths.database_file,
                the_clock,
                runtime.people,
                calendar,
                min_confidence=runtime.hormones.min_confidence,
            )
            affinity.open()
            stack.callback(affinity.close)
        interests = InterestStore(paths.database_file, the_clock, runtime.interests)
        findings = FindingStore(paths.database_file, the_clock)
        for store in (interests, findings):
            store.open()
            stack.callback(store.close)
        try:
            added, removed = interests.sync_seeds(identity.persona.interests)
            logger.info("起始兴趣同步：加入 {} 条，结束 {} 条", added, removed)
        except Exception:
            logger.exception("起始兴趣同步失败，继续启动")
        exploration = runtime.exploration
        persona_growth = runtime.persona_growth
        memory: MemoryIndex | None = None
        if runtime.memory.enabled:
            try:
                memory = MemoryIndex(
                    paths.database_file,
                    timeline,
                    the_clock,
                    config=runtime.memory,
                    bundle_attachment_root=paths.memory_dir,
                    write_queue=write_queue,
                    profile_summaries=(
                        partial(
                            people.profile_recall.recall_profile_summaries,
                            use_local_content=runtime.people.profile_content_maintenance_in_reply_enabled,
                        )
                        if runtime.people.history_in_reply_enabled
                        else None
                    ),
                )
                memory.open()
                stack.callback(memory.close)
                memory.recover_interrupted_history()
            except sqlite3.Error:
                memory = None
                logger.exception("记忆索引打不开，本次运行关闭记忆")
        summary_disabled = (
            roleplay
            or not runtime.memory.enabled
            or not runtime.memory.consolidation_enabled
            or not runtime.memory.consolidation_extract_enabled
        )
        if summary_disabled or not runtime.memory.person_fact_writeback_enabled:
            # Migration creates the queue even when no MemoryIndex is assembled.
            write_queue.submit(
                "memory.disabled_summary_work",
                WritePriority.BACKGROUND,
                lambda conn: discard_checkpoints(
                    conn,
                    lambda _: False,
                    the_clock.now(),
                    "disabled",
                    purpose=None if summary_disabled else "person",
                ),
            ).result()
        if roleplay:
            exploration = exploration.model_copy(update={"enabled": False})
            persona_growth = persona_growth.model_copy(update={"enabled": False})
        language: LanguageStore | None = None
        try:
            language = LanguageStore(
                paths.database_file,
                old_source_scope=partial(previous_language_scope, timeline),
                clock=the_clock,
                write_queue=write_queue,
            )
            language.open()
        except sqlite3.Error:
            language = None
            logger.exception("习得语言库打不开，本次运行关闭语言学习与召回")
        try:
            ExpressionVectorIndex.recover_interrupted_builds(paths.database_file)
        except sqlite3.Error:
            logger.exception("表达向量索引暂存恢复失败，本次运行使用普通表达候选")
        expression_index = None
        expression_enabled = not roleplay and runtime.language.recall_enabled
        if expression_enabled and language is not None:
            try:
                expression_index = ExpressionVectorIndex(paths.database_file)
            except sqlite3.Error:
                logger.exception("表达向量索引打不开，本次运行使用普通表达候选")
        inbox_store = (
            InboxStore(paths.database_file, the_clock, write_queue=write_queue)
            if runtime.qq.enabled
            else None
        )
        if language is not None:
            language.learning_evidence_available = partial(
                learning_evidence_available, timeline, inbox_store
            )
            language.learning_evidence_current = learning_evidence_current
            language.observed_original_current = partial(observed_original_current, timeline)
            language.learning_input_current = partial(
                learning_evidence_current,
                robot_sender=people.robots.is_robot_account,
            )
        emoji_store = EmojiStore(
            paths.database_file,
            paths.memory_dir,
            the_clock,
            registration_limit=heartbeat_config.qq_emoji_registration_limit,
            review_auto_register=heartbeat_config.qq_emoji_review_auto_register,
            write_queue=write_queue,
        )
        emoji_store.open()
        backfill_sources = [
            *(
                [LanguageWorkbenchIdSource(language, kind) for kind in LanguageKind]
                if language is not None
                else []
            ),
            EmojiWorkbenchIdSource(emoji_store),
            EmojiMediaTypeSource(emoji_store),
        ]
        workbench_id_backfill = WorkbenchIdBackfill(backfill_sources)
        diary = DiaryTracker(
            timeline=timeline,
            calendar=calendar,
            book=DiaryBook(paths.diary_dir),
            config=runtime.diary,
            people=people,
            findings=findings,
            has_organ=runtime.diary.organ in models.available_organs,
        )
        memo_store = MemoStore(
            paths.database_file,
            the_clock,
            enabled=runtime.heartbeat.memos_enabled and not roleplay,
            max_items=runtime.heartbeat.memos_max_items,
        )
        heartbeat = Heartbeat.from_deps(
            HeartbeatDeps(
                core=HeartbeatCoreDeps(
                    clock=the_clock,
                    timeline=timeline,
                    organs=gateway,
                    serial_organ_calls=runtime.safety.max_concurrent_organ_calls == 1,
                    identity=identity,
                    permissions=permissions,
                    emergency_stop=emergency_stop,
                    timezone=calendar.timezone,
                    body=body,
                    identity_history=identity_history,
                    samples=samples,
                    feedback=feedback,
                    hormones=hormones,
                    mood=mood,
                    prompts=models.prompts,
                ),
                memory=HeartbeatMemoryDeps(
                    memory=memory,
                    emoji_store=emoji_store,
                    language=language,
                    expression_index=expression_index,
                    diary=diary,
                    working_memory=WorkingMemory(timeline, runtime.heartbeat),
                ),
                social=HeartbeatSocialDeps(
                    people=people,
                    affinity=affinity,
                    agenda=agenda,
                    calendar=calendar,
                    interests=interests,
                    findings=findings,
                    thoughts=ThoughtStore(
                        paths.database_file,
                        the_clock,
                        enabled=runtime.heartbeat.thoughts_enabled and not roleplay,
                        max_active=runtime.heartbeat.thoughts_max_active,
                        decay_hours=runtime.heartbeat.thoughts_decay_hours,
                    ),
                    memos=memo_store,
                    search=SearxngSearch(
                        exploration.search_endpoint, exploration.fetch_timeout_seconds
                    )
                    if exploration.search_provider == "searxng"
                    and (not fake_organs)
                    and (not roleplay)
                    else None,
                    reader=WebReader(exploration),
                    social_ledger=SocialLedger(
                        paths.database_file, the_clock, runtime.people, people, write_queue
                    )
                    if runtime.people.social_ledger_enabled and (not roleplay)
                    else None,
                ),
                channels=HeartbeatChannelDeps(
                    inbox_store=inbox_store,
                    session_settings=SessionSettingsStore(
                        paths.database_file, the_clock, heartbeat_config, write_queue, timeline
                    ),
                    web_inbound_queue_limit=runtime.web.inbound_queue_limit,
                ),
                options=HeartbeatConfigDeps(
                    config=heartbeat_config,
                    indexing=runtime.indexing,
                    vision=runtime.vision,
                    people_config=runtime.people,
                    judge=runtime.judge,
                    empathy=runtime.empathy,
                    initiative=None if roleplay else runtime.initiative,
                    cortisol=runtime.cortisol,
                    exploration=exploration,
                    has_exploration_organ=exploration.organ in models.available_organs,
                    memory_config=runtime.memory,
                    language_config=runtime.language,
                    persona_growth=persona_growth,
                    has_persona_organ=persona_growth.organ in models.available_organs,
                    attention_drift=runtime.attention_drift,
                    style_guard=runtime.style_guard,
                    speech_rules=runtime.speech_rules,
                    typo_generator=ChineseTypoGenerator.from_dictionaries(
                        runtime.chinese_typo, paths.data_dir / "cache"
                    )
                    if runtime.chinese_typo.enabled
                    else None,
                ),
            )
        )

        def update_organs(available: frozenset[str]) -> None:
            heartbeat.update_available_organs(
                available,
                expression_space=models.local_expression_space,
                text_spaces=models.embedding_spaces.text,
                image_spaces=models.embedding_spaces.image,
                vision_organs=models.vision_organs,
                context_allowances=models.context_allowances,
            )

        models.on_reload = update_organs
        update_organs(models.available_organs)
        qq = None
        qq_link = None
        inbox_images = None
        gallery = (
            PublicGallery(runtime.qzone.bot_work_directory)
            if runtime.qzone.bot_work_directory
            else None
        )
        if runtime.qq.enabled:
            if runtime.qq.token_key and resolver.get(runtime.qq.token_key) is None:
                raise ConfigError("QQ 通道配置的密钥未设置")
            link = qq_link = AccountLink(
                people,
                the_clock,
                (WEB_CHANNEL_NAME, WEB_USER_ID),
                QQ_CHANNEL_NAME,
                runtime.qq.account_id,
            )

            def is_qq_owner(account: str) -> bool:
                person = people.find(QQ_CHANNEL_NAME, account)
                return person is not None and person.is_user

            def consume_qq_command(perception: Perception) -> bool:
                assert perception.route is not None
                # Consume even embedded link challenges before parsing dictionary arguments.
                if link.receive(
                    perception.sender_id,
                    perception.content,
                    is_direct=(
                        perception.route.kind == "private"
                        and perception.route.temporary_group_id is None
                    ),
                ):
                    return True
                return match_command(perception) is not None and not accept_qq_command(
                    heartbeat, perception
                )

            qq = QQChannel(
                runtime.qq,
                (lambda: resolver.get(runtime.qq.token_key)) if runtime.qq.token_key else None,
                heartbeat,
                is_qq_owner,
                consume_qq_command,
                test_group=qq_test_group,
                inbox_store=inbox_store,
                on_inbox_message=heartbeat.on_inbox_message,
                on_social_notice=heartbeat.on_social_notice,
                clock=the_clock,
                emoji=QQEmojiCallbacks(
                    read=emoji_store.read_sendable,
                    allows_asset=emoji_store.allows_send,
                    record_use=emoji_store.record_use,
                    allows_delivery=heartbeat.allows_emoji_delivery,
                ),
                bot_names=heartbeat.bot_names,
            )
            if heartbeat.session_settings is not None:
                qq.moderation = heartbeat.session_settings.moderation
            qq.archive_command = lambda source: match_command(source) is not None
            if runtime.qq.inbox_media_enabled:
                qq.attachments.archive = InboxMediaArchive(
                    paths.database_file,
                    paths.data_dir / "media" / "inbox",
                    the_clock,
                    max_bytes=runtime.qq.inbox_media_max_bytes,
                    total_bytes=runtime.qq.inbox_media_total_megabytes * BYTES_PER_MEGABYTE,
                    retention_days=runtime.qq.media_retention_days,
                )
            qzone = QzonePlatform(
                paths.database_file,
                runtime.qzone,
                runtime.qq,
                timeline,
                the_clock,
                calendar,
                permissions,
                people,
                QzoneOperations(
                    connected=lambda: qq.qzone.connected,
                    space=qq.qzone.call,
                    profile_like=qq.send_profile_like,
                    platform_errors=(OneBotError,),
                ),
                gallery=gallery,
            )
            heartbeat.attach_qzone(qzone)
            heartbeat.set_inbox_route_filter(
                qq.allows_inbox_conversation, resolve_forward=qq.read_merged_forward
            )
            heartbeat._navigation.register_qq(
                runtime.qq.account_id,
                qq.list_available_groups,
                qq.list_available_friends,
            )
            heartbeat._navigation.qq_native = QQNativePlatform(
                qq.send_native_action,
                qq.verify_group_member,
                qq.is_friend,
                heartbeat._navigation.open_private,
                (OneBotError, DesktopError, DirectoryUnavailableError),
                qzone.profile_like_receipt,
                qq.is_group_admin,
                qq.moderation,
            )
            heartbeat.enable_qq_actions(runtime.qq.chat_actions_enabled)
            heartbeat.set_chat_group_reader(qq.list_groups, is_owner=is_qq_owner)
            assets = None
            if heartbeat_config.chat_assets_enabled:
                assets = ApprovedAssets(paths.chat_assets_dir)
                heartbeat.set_chat_asset_names(assets.names)
                qq.set_asset_reader(assets.read, assets.allows)
            media_files = (
                InboxMediaFiles(paths.inbox_media_dir, runtime.qq.inbox_media_max_bytes)
                if runtime.qq.inbox_media_enabled
                else None
            )
            inbox_images = InboxImageIndex(
                paths.database_file,
                gateway.call,
                lambda: "image_embedding" in models.available_organs,
                clock=the_clock,
                allows=qq.allows_inbox_conversation,
                files=media_files,
                spaces=lambda: models.embedding_spaces.image,
                image_max_side=runtime.vision.image_max_side,
                image_compression_threshold_mb=runtime.vision.image_compression_threshold_mb,
            )
            heartbeat.set_inbox_image_indexer(inbox_images)
            heartbeat.set_inbox_attachment_reader(
                qq.read_inbox_attachment,
                files=media_files,
                assets=assets,
            )
            heartbeat.attach_channel(
                QQ_CHANNEL_NAME, qq.show, can_quote=qq.can_quote_reply, confirms_delivery=True
            )
        else:
            # 没有 QQ 时，旧库里留下的平台来源也不再算已授权；本机来源不受影响。
            heartbeat.set_inbox_route_filter(lambda _conversation: False)
        embedding_progress = EmbeddingProgress(
            models,
            expression_enabled=expression_enabled,
            language=language,
            expression_index=expression_index,
            emoji_selector=heartbeat.emoji_selector,
            emoji_store=emoji_store,
            memory=memory,
            memory_config=runtime.memory,
            inbox=inbox_store,
            images=inbox_images,
            allows_conversation=qq.allows_inbox_conversation if qq is not None else None,
        )
        background: BackgroundScheduler | None = None
        read_models: ReadModelRegistry | None = None
        if runtime.background.enabled:
            background_pool = ReadOnlyConnectionPool(paths.database_file, max_connections=3)
            background_pool.open()
            stack.callback(background_pool.close)
            background_jobs = JobQueue(paths.database_file, the_clock)
            registry = ReadModelRegistry(
                paths.database_file,
                the_clock,
                background_jobs,
                read_pool=background_pool,
            )
            registry.register(EmojiStatsReadModel())
            if language is not None:
                registry.register(LanguageStatsReadModel())
            registry.register(OverviewReadModel())
            scheduler = BackgroundScheduler(
                background_jobs,
                the_clock,
                refresh_interval_seconds=(
                    runtime.background.interval_minutes * _SECONDS_PER_MINUTE
                ),
            )
            scheduler.register_handler(READ_MODEL_JOB_KIND, registry.handle_job)
            timeline.add_append_listener(lambda _record: registry.mark_dirty("overview"))
            scheduler.start(
                initial=lambda: registry.request_all(priority=PRIORITY_BACKGROUND),
                periodic=lambda: registry.request_all(priority=PRIORITY_BACKGROUND),
                after_job=registry.flush_dirty,
            )
            stack.callback(scheduler.stop)
            background = scheduler
            read_models = registry
        plugin_backends = PluginBackendHost(paths, gateway, clock=the_clock)
        plugin_backends.bind_catalog_refresh(
            partial(
                MemeCatalog(paths.database_file).refresh,
                the_clock,
                automatic=True,
                allowed=lambda: permissions.check(ACTION_READ_WEB).allowed,
            )
        )
        stack.callback(plugin_backends.close)
        logger.info(
            "核心已组装：数据根目录 {}，{}器官", paths.home, "假" if fake_organs else "真实"
        )
        yield Core(
            paths,
            settings,
            identity,
            timeline,
            ledger,
            gateway,
            heartbeat,
            people,
            identity_history,
            feedback,
            models,
            qq,
            qq_link,
            inbox_store,
            language,
            memory,
            inbox_images,
            emoji_store,
            embedding_progress,
            affinity,
            workbench_id_backfill,
            background,
            read_models,
            plugin_backends,
            memo_store,
            write_queue=write_queue,
        )
