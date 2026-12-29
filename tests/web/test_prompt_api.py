"""D90 目录、权限、持久化与真实 LLM 适配器的离线消息对照。"""

import json
import tomllib
from collections.abc import Iterator
from datetime import UTC
from pathlib import Path

import pytest

from aureus.actions.web import WebPage
from aureus.common import (
    AttentionDriftConfig,
    HeartbeatConfig,
    JudgeConfig,
    LanguageConfig,
    RuntimeConfig,
)
from aureus.common.config import ConfigError
from aureus.common.time_format import format_local_time
from aureus.heartbeat import ReplyLength, build_prompt_scenes, registered_templates
from aureus.heartbeat.context import (
    PlanReview,
    PlanSections,
    ReplyWorkingContext,
    build_contact_context,
    build_diary_prompt,
    build_exploration_prompt,
    build_identity_context,
    build_initiative_plan_prompt,
    build_initiative_reply_prompt,
    build_judgment_instruction,
    build_plan_prompt,
    build_plan_static_instructions,
    build_reply_request,
    build_system_context,
    replyer_system_context,
)
from aureus.heartbeat.language_requests import build_expression_quality
from aureus.heartbeat.persona_growth import MaterialLine, build_prompt
from aureus.heartbeat.planner_tools import PlannerToolOptions, planner_tools
from aureus.identity import Identity
from aureus.organs import (
    BUILTIN_ORGANS,
    LLMOrgan,
    OrganRequest,
    PromptStore,
    PromptTemplate,
    assemble_messages,
    join_prompt,
    organ_tasks,
)
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.organs.test_llm_adapter import FakeCompletion, make_config, make_response
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import NOW

IDENTITY = Identity.model_validate(
    {
        "facts": {"name": "测试助手", "birthday": "2000-01-01"},
        "user": {"name": "测试用户"},
        "persona": {
            "immutable": "温和。",
            "behavior_style": "先听完。",
            "expression_style": "说短句。",
        },
    }
)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[ConfigRig]:
    """真实登录和端点，假运行环境。"""
    item = ConfigRig(tmp_path, prompt_identity=IDENTITY)
    item.log_in()
    yield item
    item.close()


def test_preview_notes_match_each_source() -> None:
    scenes = build_prompt_scenes(
        "sample",
        {"reply", "persona_review", "image_description", "language_learning"},
        IDENTITY,
        NOW,
    )
    for scene in scenes:
        if scene.image_label:
            assert "文字占位" in scene.note
        elif scene.task in {"reply", "persona_review"}:
            assert "当前身份或人设" in scene.note
        else:
            assert "不读取聊天记录" in scene.note


def test_emoji_preview_routes_follow_active_selection_mode() -> None:
    semantic = RuntimeConfig(heartbeat=HeartbeatConfig(qq_emoji_visual_enabled=False))
    assert organ_tasks(semantic)["emoji"] == semantic.heartbeat.reply_organ
    assert organ_tasks(semantic, {"emoji", semantic.heartbeat.reply_organ})["emoji"] == "emoji"
    default = RuntimeConfig()  # 默认启用视觉选择（fa88456），不再走文本语义路由
    assert "emoji" not in organ_tasks(default, {"emoji"})
    visual = RuntimeConfig(heartbeat=HeartbeatConfig(qq_emoji_visual_enabled=True))
    assert "emoji" not in organ_tasks(visual, {"emoji"})
    assert organ_tasks(visual)["emoji_visual_selection"] == "vlm"
    disabled = RuntimeConfig(heartbeat=HeartbeatConfig(qq_emoji_selection_enabled=False))
    assert "emoji" not in organ_tasks(disabled, {"emoji"})
    assert "emoji_visual_selection" not in organ_tasks(disabled)


@pytest.mark.parametrize(
    ("enabled", "assigned"),
    [
        (False, None),
        (True, "judge"),
    ],
)
def test_expression_quality_preview_uses_runtime_builder_and_fixed_route(
    tmp_path: Path, enabled: bool, assigned: str | None
) -> None:
    runtime = RuntimeConfig(language=LanguageConfig(expression_quality_enabled=enabled))
    rig = ConfigRig(tmp_path, prompt_identity=IDENTITY, runtime=runtime)
    try:
        rig.log_in()
        catalog = rig.client.get("/api/prompts").json()
        assert any(item["key"] == "expression_quality" for item in catalog["templates"])
        assert {
            name for name, keys in catalog["organs"].items() if "expression_quality" in keys
        } == ({assigned} if assigned else set())
        response = rig.client.get(f"/api/organs/{assigned or 'judge'}/prompt-preview")
        assert response.status_code == 200
        previews = [
            scene for scene in response.json()["scenes"] if scene["id"] == "expression_quality"
        ]
        if assigned is None:
            assert not previews
            return
        [preview] = previews
        [scene] = build_prompt_scenes(assigned, {"expression_quality"}, IDENTITY, NOW)
        assert scene.request == build_expression_quality(assigned, "〔使用情境〕", "〔候选说法〕")
        assert json.loads(preview["messages"][1]["content"]) == {
            "situation": "〔使用情境〕",
            "style": "〔候选说法〕",
        }
    finally:
        rig.close()


def test_prompt_access_and_catalog(rig: ConfigRig, tmp_path: Path) -> None:
    listing = rig.client.get("/api/prompts").json()
    assert set(listing["organs"]) == set(BUILTIN_ORGANS)
    assert set().union(*map(set, listing["organs"].values())) | {"expression_quality"} == {
        template["key"] for template in listing["templates"]
    }
    # 表达质检默认开启（fa88456），固定走 judge 器官。
    quality_organs = {
        name for name, keys in listing["organs"].items() if "expression_quality" in keys
    }
    assert quality_organs == {"judge"}
    assert rig.client.get("/api/organs/missing/prompt-preview").status_code == 404
    assert rig.client.delete("/api/prompts/missing").status_code == 404
    assert rig.client.put("/api/prompts/plan_format", json={"source": "改格式"}).status_code == 422
    rig.client.cookies.clear()
    assert rig.client.get("/api/prompts").status_code == 401
    assert rig.client.delete("/api/prompts/reply_instruction").status_code == 401
    locked = ConfigRig(tmp_path / "locked", password_set=False, prompt_identity=IDENTITY)
    try:
        locked.log_in("admin")
        assert locked.client.get("/api/organs/planner/prompt-preview").status_code == 403
        assert (
            locked.client.put("/api/prompts/reply_instruction", json={"source": "测试"}).status_code
            == 403
        )
    finally:
        locked.close()


def test_invalid_attention_drift_prompt_override_fails_startup(tmp_path: Path) -> None:
    path = tmp_path / "prompts.toml"
    path.write_text('attention_drift = "无变量模板"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="注意力漂移风格"):
        PromptStore(path, registered_templates())


@pytest.mark.parametrize("enabled,roleplay", [(True, False), (True, True), (False, False)])
def test_preview_meme_lookup_uses_synthetic_evidence_only_when_available(
    tmp_path: Path, enabled: bool, roleplay: bool
) -> None:
    runtime = RuntimeConfig(
        heartbeat=HeartbeatConfig(
            roleplay_mode=roleplay,
            chat_meme_lookup_enabled=enabled,
            chat_meme_glossary={"合成非示例词": "合成非示例来源"},
        )
    )
    rig = ConfigRig(tmp_path, prompt_identity=IDENTITY, runtime=runtime)
    try:
        rig.log_in()
        eligible = enabled and not roleplay
        for organ, example in (("planner", "plan_context"), ("replyer", "reply_context")):
            response = rig.client.get(f"/api/organs/{organ}/prompt-preview")
            assert response.status_code == 200
            assert "合成非示例" not in response.text
            scenes = {item["id"]: item["messages"] for item in response.json()["scenes"]}
            for name, messages in scenes.items():
                text = "\n".join(message["content"] for message in messages)
                active = eligible and name == example
                assert text.count("没有查询依据时") == int(active)
                assert ("query_meme" in text) is (active and organ == "planner")
                assert ("【梗百科·本轮查询】" in text) is (active and organ == "replyer")
                assert ("星轨饼" in text) is (active and organ == "replyer")
                assert "星轨饼" not in messages[0]["content"]
    finally:
        rig.close()


@pytest.mark.parametrize("enabled,roleplay", [(True, False), (True, True), (False, False)])
def test_planner_preview_follows_judgment_settings(
    tmp_path: Path, enabled: bool, roleplay: bool
) -> None:
    runtime = RuntimeConfig(
        judge=JudgeConfig(enabled=enabled, context_messages=0),
        heartbeat=HeartbeatConfig(roleplay_mode=roleplay),
    )
    rig = ConfigRig(tmp_path, prompt_identity=IDENTITY, runtime=runtime)
    try:
        rig.log_in()
        response = rig.client.get("/api/organs/planner/prompt-preview")
        assert response.status_code == 200
        scenes = {scene["id"]: scene["messages"] for scene in response.json()["scenes"]}
        system_text = scenes["plan"][0]["content"]
        prompt = scenes["plan"][1]["content"]
        assert ("记录序号 〔当前消息记录号〕" in prompt) is enabled
        assert (build_judgment_instruction(0, not roleplay) in system_text) is enabled
        assert ("toward_me" in system_text) is enabled
        assert "toward_me" not in scenes["initiative_plan"][0]["content"]
        assert "toward_me" not in scenes["plan_review"][0]["content"]
        judge = rig.client.get("/api/organs/judge/prompt-preview").json()
        assert all(not scene["id"].startswith("judge") for scene in judge["scenes"])
        catalog = rig.client.get("/api/prompts").json()
        assert "plan_judgment" in catalog["organs"]["planner"]
        assert "plan_judgment" not in catalog["organs"]["judge"]
        template = next(item for item in catalog["templates"] if item["key"] == "plan_judgment")
        assert not template["editable"]
    finally:
        rig.close()


@pytest.mark.parametrize(
    "organ,tasks",
    [("planner", {"plan", "initiative_plan"}), ("replyer", {"reply", "initiative_reply"})],
)
def test_conversation_previews_keep_contact_at_end_of_system(
    organ: str, tasks: set[str], tmp_path: Path
) -> None:
    store = PromptStore(tmp_path / "prompts.toml", registered_templates())
    assert "identity_user" not in store.templates
    scenes = build_prompt_scenes(organ, tasks, IDENTITY, NOW)
    assert {scene.task for scene in scenes} == tasks
    for scene in scenes:
        contact = scene.key.endswith("_contact")
        suffix = build_contact_context(IDENTITY, "〔联系人账号〕" if contact else None)
        assert scene.request.system_suffix == suffix
        if contact:
            assert suffix not in scene.request.system_context
            assert "contact_notice" in scene.template_keys()
        else:
            assert suffix == ""
            assert "contact_notice" not in scene.template_keys()
            assert "identity_user" not in scene.template_keys()
        messages = assemble_messages(scene.request, store)
        if contact:
            assert messages[0]["content"].endswith(suffix)
            assert all(suffix not in entry["content"] for entry in messages[1:])
        else:
            assert "称呼对方" not in messages[0]["content"]
        assert "〔当前时间〕" not in messages[0]["content"]
        assert "【当前时间】〔当前时间〕" in messages[1]["content"]


def test_retired_judge_override_preserves_active_customizations(tmp_path: Path) -> None:
    path = tmp_path / "prompts.toml"
    path.write_text('judge_task = "旧指令"\nplan_task = "新规划要求"\n', encoding="utf-8")
    store = PromptStore(path, registered_templates())
    assert set(store.snapshot()) == {"plan_task"}
    store.write("plan_task", "修改规划要求")
    assert tomllib.loads(path.read_text(encoding="utf-8")) == {
        "judge_task": "旧指令",
        "plan_task": "修改规划要求",
    }
    plan = build_prompt_scenes("planner", {"plan"}, IDENTITY, NOW)[0]
    prompt = assemble_messages(plan.request, store)[0]["content"]
    assert "旧指令" not in prompt and "修改规划要求" in prompt and "toward_me" in prompt


def test_restore_each_editable_template_keeps_other_overrides(rig: ConfigRig) -> None:
    client = rig.client
    originals = {
        item["key"]: item
        for item in client.get("/api/prompts").json()["templates"]
        if item["editable"]
    }
    assert originals
    overrides = {key: "离线样本。" + item["source"] for key, item in originals.items()}
    for key, source in overrides.items():
        saved = client.put(f"/api/prompts/{key}", json={"source": source})
        assert saved.status_code == 200 and saved.json()["customized"], key
    path = rig.paths.home / "prompts.toml"
    assert tomllib.loads(path.read_text(encoding="utf-8")) == overrides
    for key, original in originals.items():
        restored = client.delete(f"/api/prompts/{key}")
        assert restored.status_code == 200 and restored.json() == original, (key, restored.text)
        del overrides[key]
        assert (
            tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        ) == overrides
        reloaded = PromptStore(path, registered_templates()).snapshot()
        assert {name: template.template for name, template in reloaded.items()} == overrides


def _record(sequence: int, actor: str, content: str) -> TimelineRecord:
    return TimelineRecord(
        id=sequence,
        timestamp=NOW,
        actor_type=ActorType.PERSON,
        actor_id=actor,
        event_type="message",
        content=content,
        visibility=VisibilityScope.PUBLIC,
    )


def _request(name: str, prompt: str, system: str) -> OrganRequest:
    return OrganRequest(name, prompt, system_context=system)


@pytest.mark.asyncio
async def test_every_organ_and_call_role_matches_captured_messages(rig: ConfigRig) -> None:
    user = IDENTITY.user.name
    incoming = [_record(2, "当前说话人", "当前材料")]
    full = build_system_context(IDENTITY, NOW, None, UTC)
    planner = build_identity_context(IDENTITY, NOW, UTC, include_contact=False)
    reply = build_identity_context(
        IDENTITY, NOW, UTC, include_behavior_style=False, include_contact=False
    )
    suffix = build_contact_context(IDENTITY)
    current_time = f"【当前时间】{format_local_time(NOW, UTC)}"
    exploration, exploration_system = build_exploration_prompt(
        "探索材料", WebPage("https://example.test/", "页面标题样本", "网页正文样本", False)
    )
    # 这里传入普通运行材料，使用正式构造函数及适配器；预览来自真实网页端点。
    plan_judgment = build_judgment_instruction(5, True)
    plan_tools = planner_tools(PlannerToolOptions(), slimming=True)
    plan_system = join_prompt(
        [
            planner,
            build_plan_static_instructions(tools=plan_tools, judgment_instruction=plan_judgment),
        ]
    )
    cases = {
        "plan": OrganRequest(
            "planner",
            build_plan_prompt(
                [],
                incoming,
                user,
                UTC,
                include_instructions=False,
                review=PlanReview(judgment_instruction=plan_judgment),
                material=PlanSections(state=(current_time,)),
            ),
            system_context=plan_system,
            system_suffix=suffix,
        ),
        "initiative_first": OrganRequest(
            "planner",
            build_initiative_plan_prompt(
                [], user, ["主动原因样本"], UTC, material=PlanSections(state=(current_time,))
            ),
            system_context=planner,
            system_suffix=suffix,
        ),
        "reply": build_reply_request(
            "replyer",
            [],
            incoming,
            user,
            UTC,
            system_context=reply,
            system_suffix=suffix,
            working=ReplyWorkingContext(state=(current_time,)),
        ),
        "initiative_reply_first": OrganRequest(
            "replyer",
            build_initiative_reply_prompt(
                [],
                user,
                UTC,
                "意图样本",
                with_splits=True,
                material=PlanSections(state=(current_time,), trigger="主动触发样本"),
            ),
            system_context=replyer_system_context(reply, AttentionDriftConfig()),
            system_suffix=suffix,
        ),
        "exploration": _request("summarizer", exploration, exploration_system),
        "diary": _request("summarizer", build_diary_prompt("当天经历样本", 300), full),
        "persona_review": _request(
            "summarizer", build_prompt([MaterialLine(1, "引用经历样本")], IDENTITY), full
        ),
    }
    replacements = {
        "〔当前时间〕": format_local_time(NOW, UTC),
        "〔当前年龄〕": str(NOW.year - 2000),
        "〔当前消息〕": f"[{NOW:%m-%d %H:%M}] 当前说话人：当前材料",
        "〔当前消息记录号〕": str(incoming[0].id),
        "〔主动联系原因〕": "主动原因样本",
        "〔主动联系触发原因〕": "主动触发样本",
        "〔规划意图〕": "意图样本",
        "〔探索主题〕": "探索材料",
        "〔网页地址〕": "https://example.test/",
        "〔网页标题〕": "页面标题样本",
        "〔网页正文〕": "网页正文样本",
        "〔当天经历〕": "当天经历样本",
        "〔日记字数上限〕": "300",
        "〔可引用经历〕": "[1] 引用经历样本",
    }
    completion = FakeCompletion(*(make_response("模拟输出") for _ in cases))
    active_organs = {request.organ_id for request in cases.values()}
    previews = {
        organ: {
            scene["id"]: scene["messages"]
            for scene in rig.client.get(f"/api/organs/{organ}/prompt-preview").json()["scenes"]
        }
        for organ in active_organs
    }
    assert not completion.calls
    routes = make_config().routes_for("replyer")
    for key, request in cases.items():
        adapter = LLMOrgan(
            request.organ_id,
            routes,
            rig.models.key_resolver,
            completion,
            prompts=rig.models.prompts,
        )
        await adapter.process(request)
        expected = []
        for message in previews[request.organ_id][key]:
            content = message["content"]
            values = (
                replacements
                if key != "reply"
                else {
                    **replacements,
                    "〔发言者〕": "当前说话人",
                    "〔当前消息〕": "当前材料",
                }
            )
            for marker, value in values.items():
                content = content.replace(marker, value)
            assert "〔" not in content
            expected.append({"role": message["role"], "content": content})
        assert completion.calls[-1]["messages"] == expected

    planned = previews["replyer"]["reply_planned"]
    assert "〔记忆召回：查询词、命中数、时间、说话人和记录〕" in planned[1]["content"]
    assert "〔当前消息〕" in planned[-2]["content"]
    assert "〔回复长度〕" in planned[-1]["content"]
    assert (
        ReplyLength.SHORT.describe() in previews["replyer"]["initiative_reply_first"][1]["content"]
    )
    assert "先听完。" not in planned[0]["content"]
    assert "不得" not in previews["replyer"]["reply"][0]["content"]
    assert "不要向对方透露" in previews["replyer"]["reply_contact"][0]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_planner_preview_and_captured_schema_follow_available_tools(
    rig: ConfigRig, enabled: bool
) -> None:
    scene = "plan_context" if enabled else "plan"
    preview = rig.client.get("/api/organs/planner/prompt-preview")
    assert preview.status_code == 200
    [messages] = [item["messages"] for item in preview.json()["scenes"] if item["id"] == scene]
    options = PlannerToolOptions(
        agenda=enabled, interests=enabled, recall=enabled, expressions=enabled
    )
    tools = planner_tools(options, slimming=True)
    judgment = build_judgment_instruction(5, True)
    prompt = build_plan_prompt(
        [],
        [_record(2, "当前说话人", "当前材料")],
        IDENTITY.user.name,
        UTC,
        include_instructions=False,
        options=options,
        review=PlanReview(judgment_instruction=judgment),
    )
    instructions = build_plan_static_instructions(
        options=options,
        judgment_instruction=judgment,
        tools=tools,
    )
    completion = FakeCompletion(make_response("模拟输出"))
    adapter = LLMOrgan(
        "planner",
        make_config().routes_for("replyer"),
        rig.models.key_resolver,
        completion,
        prompts=rig.models.prompts,
    )
    await adapter.process(
        OrganRequest(
            "planner",
            prompt,
            system_context=join_prompt(
                [build_identity_context(IDENTITY, NOW, UTC, include_contact=False), instructions]
            ),
            system_suffix=build_contact_context(IDENTITY),
            tools=tuple(tool.definition(with_judgment=True) for tool in tools),
        )
    )

    [captured] = completion.calls
    schemas = {
        tool["function"]["name"]: tool["function"]["parameters"] for tool in captured["tools"]
    }
    core = {"reply", "stop", "tool_search", "read_tool_result"}
    assert set(schemas) == (core | {"query_memory"} if enabled else core)
    assert set(schemas["reply"]["required"]) == {"monologue"}
    assert "addressed_to_me" not in schemas["reply"]["properties"]
    assert not schemas["reply"]["additionalProperties"]
    assert set(schemas["stop"]["properties"]) == {"monologue", "judgment"}
    assert "judgment" in schemas["reply"]["properties"]
    assert "judgment" not in schemas["tool_search"]["properties"]
    if enabled:
        assert set(schemas["query_memory"]["required"]) == {"monologue"}
        assert {"keywords", "kind", "local_date"} <= schemas["query_memory"]["properties"].keys()
        assert schemas["query_memory"]["properties"]["keywords"]["minItems"] == 1
        assert schemas["query_memory"]["properties"]["keywords"]["maxItems"] == 3
    for text in (messages[0]["content"], captured["messages"][0]["content"]):
        assert "toward_me" in text
        assert "发言必须通过reply工具" in text
        assert "先判断对方是否在对你说话，再考虑是否回复以及说话的方式。" in text
        assert "同时传入是否在对你说话的判断" not in text
        for name in schemas:
            assert f"- {name}：" in text
        for field in ("commit", "resolve", "interest", "expression_intent"):
            assert (field in schemas["reply"]["properties"]) is enabled
            assert (field in text) is enabled
        assert ("query_memory" in text) is enabled


@pytest.mark.asyncio
async def test_save_invalid_reset_restart_and_upgrade_share_the_live_default(
    rig: ConfigRig,
) -> None:
    path = rig.paths.home / "prompts.toml"
    identity_bytes = IDENTITY.model_dump_json().encode()
    rig.paths.identity_file.write_bytes(identity_bytes)
    instruction = "reply_instruction"
    default = next(
        item.default.template for item in registered_templates() if item.key == instruction
    )
    client = rig.client
    request = build_reply_request(
        "replyer",
        [],
        [_record(1, "成员", "模型输入样本")],
        IDENTITY.user.name,
        UTC,
        system_context="",
    )
    fake = FakeCompletion(*(make_response("收到。") for _ in range(3)))
    organ = LLMOrgan(
        "replyer",
        make_config().routes_for("replyer"),
        rig.models.key_resolver,
        fake,
        prompts=rig.models.prompts,
    )

    assert (
        client.put("/api/prompts/reply_length", json={"source": "短一点 $length。"}).status_code
        == 200
    )
    saved = client.put(f"/api/prompts/{instruction}", json={"source": "简短一点，保留 $$。"})
    assert saved.json()["customized"]
    await organ.process(request)
    assert "简短一点，保留 $。" in fake.calls[-1]["messages"][0]["content"]
    assert "简短一点，保留 $。" in client.get("/api/organs/replyer/prompt-preview").text

    before = path.read_bytes()
    for invalid in ["$unknown", "${unterminated", "${request.__class__}", "$!"]:
        assert (
            client.put(f"/api/prompts/{instruction}", json={"source": invalid}).status_code == 422
        )
    assert (
        client.put("/api/prompts/reply_length", json={"source": "没有长度变量"}).status_code == 422
    )
    assert path.read_bytes() == before
    await organ.process(request)
    assert "简短一点，保留 $。" in fake.calls[-1]["messages"][0]["content"]
    restarted = PromptStore(path, registered_templates())
    assert "简短一点，保留 $。" in assemble_messages(request, restarted)[0]["content"]

    deleted = client.delete(f"/api/prompts/{instruction}").json()
    assert deleted["source"] == default and not deleted["customized"]
    assert tomllib.loads(path.read_text(encoding="utf-8")) == {"reply_length": "短一点 $length。"}
    await organ.process(request)
    assert default in fake.calls[-1]["messages"][0]["content"]
    scenes = client.get("/api/organs/replyer/prompt-preview").json()["scenes"]
    reply = next(scene for scene in scenes if scene["id"] == "reply")
    assert default in reply["messages"][0]["content"]
    restarted = PromptStore(path, registered_templates())
    assert default in assemble_messages(request, restarted)[0]["content"]

    updated = PromptTemplate(instruction, "发言要求", "升级后维护的默认文字。")
    installed = tuple(
        updated if item.key == instruction else item for item in registered_templates()
    )
    upgraded = PromptStore(path, installed)
    assert (
        assemble_messages(OrganRequest("replyer", updated.fill()), upgraded)[1]["content"]
        == updated.default.template
    )
    assert upgraded.snapshot()["reply_length"].template == "短一点 $length。"
    assert rig.paths.identity_file.read_bytes() == identity_bytes
    assert json.loads(IDENTITY.model_dump_json())["facts"]["name"] == "测试助手"
