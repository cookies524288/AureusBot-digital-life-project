"""Build and validate the foreground reply tool without retaining turn-specific offers."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import AfterValidator, Field

from aureus.heartbeat.planning import Plan, parse_plan_data
from aureus.heartbeat.subagent_tools import _Arguments, _ToolArguments
from aureus.timeline import VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_round import _ReplyJob


class _ReplyArguments(_ToolArguments):
    monologue: str | None = Field(
        default=None,
        description="写清想表达什么。若依赖图片或表情包，带上来信编号和可见要点，省略隐私和推理。",
    )
    reply_reference: str | None = Field(
        default=None, min_length=1, max_length=300, description="旧版回复参考字段。"
    )
    intent: str | None = Field(
        default=None, min_length=1, max_length=300, description="简短回复方向。"
    )
    reason: str | None = Field(
        default=None, max_length=120, description="一句可展示的行动依据，不写推理过程。"
    )
    length: Literal["短", "中", "长"] | None = Field(
        default=None, description="建议篇幅：短、中、长；也接受 short、medium、long。"
    )


def reply_motives(job: _ReplyJob) -> tuple[str, ...]:
    """Only the private window entered for this offer can name its source (D478)."""
    key = job.history_route
    if (
        not job.lobby_motives
        or not job.navigation_opened
        or job.has_inbound_source
        or job.subagent_callback_text
        or (job.round_trace and job.round_trace.is_timed_recheck)
        or (key and (key.kind != "private" or key.temporary_group_id is not None))
    ):
        return ()
    if job.viewer_is_user and job.history_visibility is VisibilityScope.USER_ONLY:
        return job.lobby_motives
    if key and job.history_visibility is VisibilityScope.PRIVATE and "topic" in job.lobby_motives:
        return ("topic",)
    return ()


def motive_field(lobby_motives: tuple[str, ...]) -> dict[str, Any]:
    """Expose the same single-choice enum to the model and the validator."""
    extras: dict[str, Any] = {}
    # Keep the source list local to this foreground call, outside reusable delegate options.
    offers = tuple(name for name in ("finding", "reflection", "topic") if name in lobby_motives)
    if offers:

        def offered_motive(value: str) -> str:
            if value not in offers:
                raise ValueError("请从当轮可用的素材中选择一项。")
            return value

        extras["motive"] = (
            Annotated[str, AfterValidator(offered_motive)],
            Field(
                # Omission means no selection. Do not advertise null outside the enum.
                default_factory=lambda: None,
                description="仅当本次文字回复实际采用该素材时选择一项，普通问候请省略。",
                json_schema_extra={"enum": list(offers)},
            ),
        )
    return extras


def reply_plan(arguments: _Arguments, *, viewport_enabled: bool) -> Plan | None:
    """Reject non-text selections before returning the validated plan."""
    data = arguments.model_dump(exclude_none=True)
    monologue = data.pop("monologue", "")
    data.pop("reply_reference", None)
    data.pop("intent", None)
    motive = data.pop("motive", None)
    if motive and data.get("reply_mode", "text") != "text":
        return None
    after_reply = data.pop("after_reply", "stop")
    if viewport_enabled and data.get("reply_mode", "text") == "text":
        after_reply = "continue"
    elif after_reply == "continue" and data.get("followup_seconds"):
        return None
    mention_target = data.pop("mention_target", False)
    mention_user_id = data.pop("mention_user_id", None)
    if (mention_target or mention_user_id) and (
        (mention_target and mention_user_id)
        or data.get("reply_mode", "text") != "text"
        or data.get("select_emoji")
    ):
        return None
    plan = parse_plan_data({"reply": True, **data}, allow_empty_intent=True)
    if plan is None:
        return None
    if len(data.get("resolve", ())) != len(plan.resolutions):
        return None
    return replace(
        plan,
        monologue=monologue,
        motive=motive,
        thought_id=data.get("thought_id"),
        target_record_id=data.get("target_record_id"),
        followup_seconds=data.get("followup_seconds", 0),
        after_reply=after_reply,
        reply_mode=data.get("reply_mode", "text"),
        mention_target=mention_target,
        mention_user_id=mention_user_id,
    )
