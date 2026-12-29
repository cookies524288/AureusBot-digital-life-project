"""Pure, shared ordering for interactive requests and their prompt previews (D500)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from aureus.common.prompt_text import PromptText, join_prompt
from aureus.heartbeat.meme_lookup import MEME_HEADING

RECALL_HEADING = "【长期记忆】"


class Section(PromptText):
    """Keep the heading attached to surviving leaves across budget rewrites."""

    heading: str

    def __new__(cls, heading: str, parts: Sequence[str]) -> Section:
        """Skip the heading when no content remains."""
        bodies = [part for part in parts if part]
        visible = [heading, *bodies] if bodies else []
        section = cast(
            Section, super().__new__(cls, "\n\n".join(visible), parts=visible, separator="\n\n")
        )
        section.heading = heading
        return section


def interaction_material(
    *,
    memory: str = "",
    recall: Sequence[str] = (),
    memes: Sequence[str] = (),
    state: Sequence[str] = (),
    activity: Sequence[str] = (),
) -> str:
    """Attach memory and active context before perception, preserving individual leaves."""
    sections = (
        memory,
        Section(RECALL_HEADING, recall),
        Section(MEME_HEADING, memes),
        Section("【当前状态】", state),
        Section("【当前活动】", activity),
    )
    return join_prompt([item for item in sections if item])


def interaction_page(page: str) -> Section:
    """Keep one required page heading even when dialogue continues in native roles."""
    if not page:
        raise ValueError("当前页面缺少内容或状态")
    return Section("【当前页面信息】", [page])


def interaction_task(trigger: str, task: str) -> str:
    """Keep the reason separate from the operation being requested."""
    return join_prompt([Section("【本轮触发原因】", [trigger]), Section("【当前任务】", [task])])


def interaction_prompt(
    *,
    memory: str = "",
    recall: Sequence[str] = (),
    state: Sequence[str] = (),
    activity: Sequence[str] = (),
    page: str,
    trigger: str,
    task: str,
) -> str:
    """Assemble a single live page. Tool exchanges remain in their native role sequence."""
    material = interaction_material(memory=memory, recall=recall, state=state, activity=activity)
    sections = (material, interaction_page(page), interaction_task(trigger, task))
    return join_prompt([item for item in sections if item])
