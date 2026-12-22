"""Assemble heartbeat collaborators without starting work or copying shared state."""

import asyncio
from collections.abc import Callable
from datetime import timedelta

from aureus.attention import PeopleAttention
from aureus.attention.focus_memory import FocusMemory
from aureus.common import AttentionDriftConfig, HeartbeatConfig, LanguageConfig
from aureus.heartbeat.conversation_deps import (
    ConversationChannelDeps,
    ConversationCoreDeps,
    ConversationDeps,
    ConversationMemoryDeps,
    ConversationSocialDeps,
    OrganCall,
)
from aureus.heartbeat.deps import (
    HeartbeatChannelDeps,
    HeartbeatCoreDeps,
    HeartbeatDeps,
    HeartbeatMemoryDeps,
    HeartbeatSocialDeps,
)
from aureus.heartbeat.empathy import EmpathyFocus
from aureus.heartbeat.history_retention import HistoryRetention
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.language_curation import LanguageCuration
from aureus.heartbeat.language_maintenance import LanguageMaintenance
from aureus.heartbeat.platform_history import PlatformHistory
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
        robot=social.people.is_robot_account if social.people is not None else None,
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
