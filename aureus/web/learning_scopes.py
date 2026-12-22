"""Bind learning queries to current conversation permissions and session settings."""

import json
from collections.abc import Awaitable, Callable
from typing import Any

from aureus.common import Clock, LanguageConfig
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.session_notes import SessionSettingsStore, normalize_session_scope
from aureus.memory import EmojiStore, LanguageStore

from .learning_workbench_service import LearningWorkbench


def build_learning_workbench(
    *,
    resource_language: LanguageStore | None,
    resource_emojis: EmojiStore | None,
    clock: Clock,
    inbox_store: InboxStore | None,
    allows_inbox_conversation: Callable[[ConversationKey], bool] | None,
    session_settings: SessionSettingsStore | None,
    learning_language_config: LanguageConfig | None,
    emoji_coverage: Callable[[], Awaitable[dict[str, object] | None]] | None,
    invalidate: Callable[[str], None] | None,
) -> LearningWorkbench:
    """Resolve chat targets and jargon source names at read time."""

    def learning_targets() -> dict[str, dict[str, Any]]:
        language_config = learning_language_config
        recall = (
            resource_language is not None
            and language_config is not None
            and language_config.recall_enabled
        )
        targets = {
            json.dumps((platform, "local"), separators=(",", ":")): {
                "chat_name": name,
                "platform": platform,
                "is_group": False,
            }
            for platform, name in (("web", "网页私聊"), ("terminal", "本机终端"))
        }
        if inbox_store is not None and allows_inbox_conversation is not None:
            for conversation in inbox_store.list_conversations(visible_to_user=True):
                key = conversation.key
                if allows_inbox_conversation(key):
                    targets[key.language_scope_key()] = {
                        "chat_name": conversation.name,
                        "platform": key.platform,
                        "is_group": key.kind == "group",
                        "account_id": key.account_id,
                        "target_id": key.recipient_id,
                    }
        for scope, target in targets.items():
            if session_settings is not None:
                target["settings_scope"] = normalize_session_scope(scope)
                target["learning_enabled"] = session_settings.learning_enabled(scope)
            target["enable_learning"] = (
                resource_language is not None
                and resource_language.learning_source_allowed(scope)
                and (session_settings is None or target["learning_enabled"])
            )
            target["use_expression"] = recall
        return targets

    def learning_scopes() -> dict[str, str]:
        return {key: target["chat_name"] for key, target in learning_targets().items()}

    def jargon_scopes(scope_keys: set[str]) -> dict[str, str]:
        local_names = {'["web","local"]': "网页私聊", '["terminal","local"]': "本机终端"}
        names = {key: name for key, name in local_names.items() if key in scope_keys}
        if inbox_store is None or allows_inbox_conversation is None:
            return names
        keys = []
        for scope in scope_keys - local_names.keys():
            try:
                key = ConversationKey.from_scope_key(scope)
            except ValueError:
                continue
            if all(isinstance(item, str) for item in key.parameters()) and (
                key.language_scope_key() == scope and allows_inbox_conversation(key)
            ):
                keys.append(key)
        return names | inbox_store.visible_conversation_names(keys) if keys else names

    return LearningWorkbench(
        resource_language,
        resource_emojis,
        clock,
        learning_scopes,
        learning_targets,
        emoji_coverage,
        jargon_scopes=jargon_scopes,
        invalidate=invalidate,
    )
