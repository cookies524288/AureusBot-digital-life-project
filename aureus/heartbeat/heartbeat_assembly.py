"""Assemble heartbeat collaborators without starting work or copying shared state."""

import asyncio
from collections.abc import Callable
from datetime import timedelta
from functools import partial

from aureus.attention import PeopleAttention, WorkingMemory
from aureus.attention.focus_memory import FocusMemory
from aureus.common import (
    AttentionDriftConfig,
    BudgetCalendar,
    DiaryConfig,
    HeartbeatConfig,
    LanguageConfig,
    PersonaGrowthConfig,
)
from aureus.heartbeat.conversation_context import ConversationContext
from aureus.heartbeat.conversation_deps import (
    ConversationChannelDeps,
    ConversationCoreDeps,
    ConversationDeps,
    ConversationMemoryDeps,
    ConversationSocialDeps,
    OrganCall,
)
from aureus.heartbeat.cortisol import CortisolTiming
from aureus.heartbeat.deps import (
    HeartbeatChannelDeps,
    HeartbeatConfigDeps,
    HeartbeatCoreDeps,
    HeartbeatDeps,
    HeartbeatMemoryDeps,
    HeartbeatSocialDeps,
)
from aureus.heartbeat.empathy import EmpathyFocus
from aureus.heartbeat.history_retention import HistoryRetention
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.initiative_runner import InitiativeTracker
from aureus.heartbeat.language_curation import LanguageCuration
from aureus.heartbeat.language_maintenance import LanguageMaintenance
from aureus.heartbeat.memory_consolidation import MemoryConsolidator
from aureus.heartbeat.memory_summary_source import PlatformSummarySource, person_for_claim
from aureus.heartbeat.persona_growth_runner import PersonaGrowthTracker
from aureus.heartbeat.platform_history import PlatformHistory
from aureus.heartbeat.proactive_coordinator import InitiativeReplyDeps, ProactiveCoordinator
from aureus.heartbeat.profile_memory_coordinator import ProfileMemoryCoordinator
from aureus.heartbeat.profile_refresh import ProfileRefresh
from aureus.heartbeat.recall import MemoryTracker
from aureus.heartbeat.reflection_runtime import ReflectionTracker
from aureus.heartbeat.social_observer import SocialObserver
from aureus.heartbeat.subagent import SubagentWeb
from aureus.identity import Identity
from aureus.organs.context_window import ContextAllowance


def build_attention(
    core: HeartbeatCoreDeps,
    social: HeartbeatSocialDeps,
    channels: HeartbeatChannelDeps,
    config: HeartbeatConfig,
    call: OrganCall,
) -> tuple[SocialObserver | None, PeopleAttention | None, InboxAttention | None]:
    """Use one attention policy for the people directory and the platform inbox."""
    people = social.people
    inbox = channels.inbox_store
    observer = (
        SocialObserver(social.social_ledger, core.clock, call, inbox=inbox, people=people)
        if social.social_ledger is not None
        else None
    )
    enabled = config.inbox_attention_enabled and not config.roleplay_mode
    attention = (
        PeopleAttention(people, core.timeline, special_enabled=enabled)
        if people is not None
        else None
    )
    if inbox is None:
        return observer, attention, None
    platform = InboxAttention(
        inbox,
        core.timeline,
        people,
        ((account.platform, account.id) for account in core.identity.user.accounts),
        enabled=enabled,
        read_limit=config.inbox_read_limit,
        stale_message_seconds=config.inbox_stale_message_seconds,
        clock=core.clock,
        residence_seconds=config.inbox_residence_seconds,
        mention_pull_enabled=config.mention_pull_enabled,
        idle_before_reading_seconds=config.inbox_idle_before_reading_seconds,
        people_attention=attention,
    )
    return observer, attention, platform


def build_language(
    core: HeartbeatCoreDeps,
    memory: HeartbeatMemoryDeps,
    social: HeartbeatSocialDeps,
    channels: HeartbeatChannelDeps,
    config: LanguageConfig,
    current_identity: Callable[[], Identity],
    call: OrganCall,
    persona_lock: asyncio.Lock,
) -> tuple[LanguageCuration | None, LanguageMaintenance | None]:
    """Keep curation on the same persona lock and live identity as the heartbeat."""
    language = memory.language
    if language is None:
        return None, None
    curation = LanguageCuration(
        language,
        memory.expression_index,
        core.clock,
        config,
        current_identity,
        call,
        persona_lock=persona_lock,
        timeline=core.timeline,
        inbox=channels.inbox_store,
        robot=social.people.robots.is_robot_account if social.people is not None else None,
        emoji=memory.emoji_store,
    )
    maintenance = LanguageMaintenance(
        language,
        core.clock,
        config.cleanup_enabled,
        timedelta(hours=config.cleanup_interval_hours),
        config.cleanup_batch_limit,
        curation,
    )
    return curation, maintenance


def conversation_dependencies(
    deps: HeartbeatDeps,
    *,
    call: OrganCall,
    attention_drift: AttentionDriftConfig,
    context_allowances: dict[str, ContextAllowance],
    empathy_focus: EmpathyFocus,
    focus_memory: FocusMemory,
    language_config: LanguageConfig,
) -> ConversationDeps:
    """Bind the live route limits and the heartbeat's existing memory owners."""
    core, options, social = deps.core, deps.options, deps.social
    inbox = deps.channels.inbox_store
    return ConversationDeps(
        core=ConversationCoreDeps(
            clock=core.clock,
            timeline=core.timeline,
            config=options.config,
            call=call,
            timezone=core.timezone,
            attention_drift=attention_drift,
            style_guard=options.style_guard,
            speech_rules=options.speech_rules,
            subagent_web=SubagentWeb(core.permissions, social.search, social.reader),
            prompts=core.prompts,
            context_allowances=context_allowances,
        ),
        social=ConversationSocialDeps(
            judge=options.judge,
            hormones=core.hormones,
            affinity=social.affinity,
            empathy=options.empathy,
            empathy_focus=empathy_focus,
            agenda=social.agenda,
            people=social.people,
            people_config=options.people_config,
            social_ledger=social.social_ledger,
            session_settings=deps.channels.session_settings,
        ),
        memory=ConversationMemoryDeps(
            memory=deps.memory.memory,
            memory_config=options.memory_config,
            language=deps.memory.language,
            language_config=language_config,
            expression_index=deps.memory.expression_index,
            working_memory=deps.memory.working_memory,
            focus_memory=focus_memory,
        ),
        channels=ConversationChannelDeps(
            emoji_store=deps.memory.emoji_store,
            vision=options.vision,
            platform_history=(
                PlatformHistory(inbox, core.timeline.platform_history, core.clock)
                if inbox
                else None
            ),
            history_retention=(
                HistoryRetention(inbox, core.timeline.platform_history, core.clock, core.timezone)
                if inbox is not None
                else None
            ),
            inbox_store=inbox,
        ),
    )


def build_evidence(
    core: HeartbeatCoreDeps,
    social: HeartbeatSocialDeps,
    channels: HeartbeatChannelDeps,
    tracker: MemoryTracker,
    *,
    roleplay: bool,
    web_enabled: Callable[[], bool],
) -> tuple[MemoryConsolidator | None, PlatformSummarySource | None, ProfileMemoryCoordinator]:
    """Share the same evidence checks with read-only recall and consolidation (D445)."""
    memory, config = tracker.index, tracker.config
    people = social.people
    consolidator = (
        MemoryConsolidator(memory, config, core.clock, core.timeline)
        if memory is not None and config.enabled and config.consolidation_enabled and not roleplay
        else None
    )
    source = None
    if memory is not None and not roleplay:
        source = PlatformSummarySource(
            channels.inbox_store, memory, core.timeline, clock=core.clock
        )
        source.web_enabled = web_enabled
        if consolidator is not None:
            consolidator.source = source
        memory.summary_evidence = source.check_evidence
        memory.summary_scope_allowed = source.allows_scope
        if people is not None:
            memory.summary_person_for_claim = partial(person_for_claim, people)
            memory.summary_person_accounts = lambda conn, person_id: tuple(
                account for _, account in people.accounts_of(person_id, connection=conn)
            )
            people.profile_refresh_visible = ProfileRefresh(memory, core.clock).visible
    profile = ProfileMemoryCoordinator(
        core.clock,
        memory,
        enabled=people is not None and config.auto_correction_enabled and not roleplay,
    )
    return consolidator, source, profile


def build_persona_growth(
    core: HeartbeatCoreDeps,
    memory: HeartbeatMemoryDeps,
    social: HeartbeatSocialDeps,
    options: HeartbeatConfigDeps,
) -> PersonaGrowthTracker | None:
    """Keep the diary and affinity readers tied to the configured stores."""
    if core.identity_history is None:
        return None
    return PersonaGrowthTracker(
        core.timeline,
        core.identity_history,
        options.persona_growth or PersonaGrowthConfig(),
        social.calendar or BudgetCalendar(core.timezone),
        options.has_persona_organ,
        core.clock,
        affinity=social.affinity.current if social.affinity is not None else None,
        diary_config=memory.diary.config
        if memory.diary is not None
        else DiaryConfig(enabled=False),
    )


def link_reflection(
    reflection: ReflectionTracker,
    context: ConversationContext,
    working_memory: WorkingMemory | None,
    focus_memory: FocusMemory,
) -> None:
    """Let all memory views read the latest reflection from the same tracker."""
    context.reflections = reflection
    if working_memory is not None:
        working_memory.note_nightly_reflection(reflection.context)
    focus_memory.set_nightly_reflection(reflection.context)


def build_proactive(
    core: HeartbeatCoreDeps,
    social: HeartbeatSocialDeps,
    options: HeartbeatConfigDeps,
    tracker: InitiativeTracker,
    calendar: BudgetCalendar,
    attention_drift: AttentionDriftConfig,
    reply: InitiativeReplyDeps,
    context_allowances: dict[str, ContextAllowance],
) -> tuple[CortisolTiming | None, ProactiveCoordinator]:
    """Reuse the contact tracker, timing gate, reply path and current route limits."""
    config = options.cortisol
    cortisol = (
        CortisolTiming(config, calendar.timezone, core.feedback)
        if config is not None and config.enabled and tracker.config.enabled
        else None
    )
    coordinator = ProactiveCoordinator(
        tracker,
        options.config,
        core.timezone,
        attention_drift,
        reply=reply,
        context_allowances=context_allowances,
        people=social.people,
        agenda=social.agenda,
        ledger=social.social_ledger,
        affinity=social.affinity,
        cortisol=cortisol,
    )
    return cortisol, coordinator
