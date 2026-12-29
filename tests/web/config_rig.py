"""配置接口共用的临时目录、真登录和假心跳，不读用户配置。"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from aureus.agenda.memos import MemoStore
from aureus.channels import QQAvatars, QQDesktop, WebChannel
from aureus.common import AureusPaths, ManualClock, RuntimeConfig, WebConfig
from aureus.core.model_runtime import ModelRuntime
from aureus.core.snowluma import SnowLuma
from aureus.heartbeat import registered_templates
from aureus.heartbeat.history_retention import HistoryRetention
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media import AttachmentReader
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.live import LiveEventHub
from aureus.identity import Identity
from aureus.memory import EmojiStore
from aureus.organs import KeyResolver, OrganBus, PromptStore, ToolDefinition
from aureus.people import PeopleDirectory
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.api_contracts import PlannerToolMode
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.config_files import ConfigService
from tests.database_fixtures import prepare_test_database
from tests.web.app_builder import build_web_app
from tests.web.test_timeline_api import FAST_HASHER, GOOD, NOW, FakeHeartbeat


class ConfigRig:
    def __init__(
        self,
        tmp_path: Path,
        *,
        password_set: bool = True,
        clock: ManualClock | None = None,
        prompt_identity: Identity | None = None,
        inbox_store: InboxStore | None = None,
        people_directory: PeopleDirectory | None = None,
        resource_images: InboxImageIndex | None = None,
        inbox_retention: HistoryRetention | None = None,
        allows_inbox_conversation: Callable[[ConversationKey], bool] | None = None,
        read_inbox_attachment: AttachmentReader | None = None,
        qq_desktop: QQDesktop | None = None,
        qq_avatars: QQAvatars | None = None,
        allows_qq_delivery: Callable[[], bool] | None = None,
        qq_status: Callable[[], dict[str, bool | str | None]] | None = None,
        snowluma: SnowLuma | None = None,
        emoji_store: EmojiStore | None = None,
        memos: MemoStore | None = None,
        live_hub: LiveEventHub | None = None,
        runtime: RuntimeConfig | None = None,
        planner_tool_definitions: (
            Callable[[PlannerToolMode], tuple[ToolDefinition, ...]] | None
        ) = None,
        crash_summary_path: Path | None = None,
    ) -> None:
        self.paths = AureusPaths(tmp_path)
        self.paths.ensure_directories()
        self.clock = clock or ManualClock(NOW)
        prepare_test_database(self.paths, self.clock)
        config = WebConfig(login_max_failures=3)
        passwords = PasswordStore(self.paths.web_password_file, FAST_HASHER)
        if password_set:
            passwords.set_password(GOOD)
        self.sessions = SessionStore(self.paths.database_file, self.clock, config.session_days)
        self.sessions.open()
        self.timeline = TimelineDatabase(self.paths.database_file, self.clock)
        self.timeline.open()
        self.auth = WebAuth(passwords, self.sessions, LoginLimiter(config, self.clock))
        self.heartbeat = FakeHeartbeat()
        self.service = ConfigService(self.paths, runtime)
        self.models = ModelRuntime(
            OrganBus(),
            KeyResolver(self.paths.env_file, environ={}),
            fake_organs=True,
            thought_deadline_seconds=self.service.runtime.heartbeat.thought_deadline_seconds,
            prompts=PromptStore(self.paths.home / "prompts.toml", registered_templates())
            if prompt_identity is not None
            else None,
        )

        def read_identity() -> Identity:
            assert prompt_identity is not None
            return prompt_identity

        self.app = build_web_app(
            config=config,
            auth=self.auth,
            channel=WebChannel(self.heartbeat),
            heartbeat=self.heartbeat,
            clock=self.clock,
            live_hub=live_hub,
            stores=WebStoreDeps(
                session_store=self.sessions,
                timeline_db=self.timeline,
                inbox_store=inbox_store,
                people_directory=people_directory,
                memos=memos,
                resource_emojis=emoji_store,
                resource_images=resource_images,
                resource_database=self.paths.database_file,
                crash_summary_path=crash_summary_path,
            ),
            services=WebServiceDeps(
                config_service=self.service,
                model_runtime=self.models,
                prompt_identity=read_identity if prompt_identity is not None else None,
                planner_tool_definitions=planner_tool_definitions,
                inbox_retention=inbox_retention,
                allows_inbox_conversation=allows_inbox_conversation,
                read_inbox_attachment=read_inbox_attachment,
                qq_desktop=qq_desktop,
                qq_avatars=qq_avatars,
                allows_qq_delivery=allows_qq_delivery,
                qq_status=qq_status,
                snowluma=snowluma,
            ),
        )
        self.client = TestClient(self.app, client=("127.0.0.1", 50000))

    def log_in(self, password: str = GOOD) -> None:
        assert self.client.post("/api/login", json={"password": password}).status_code == 200

    def reviewed_reset(
        self, *, protected: bool = False, fields: list[str] | None = None
    ) -> dict[str, Any]:
        scope = {"fields": fields, "protected": protected}
        result = self.client.post("/api/config/restore-defaults/preview", json=scope)
        assert result.status_code == 200, result.text
        return {**scope, "snapshot": result.json()["snapshot"], "password": GOOD}

    def reviewed_field(self, key: str) -> dict[str, Any]:
        current = self.client.get("/api/config").json()["config"]
        section, _, field = key.rpartition(".")
        value = (current[section] if section else current)[field]
        return {"field": key, "password": GOOD, "expected": {key: value}}

    def close(self) -> None:
        self.sessions.close()
        self.timeline.close()
