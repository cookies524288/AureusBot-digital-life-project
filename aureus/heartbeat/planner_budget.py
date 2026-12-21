"""Per-dispatch Planner input estimates and evidence-preserving reductions (D454)."""

import json
import logging
from collections.abc import Callable, Iterator
from dataclasses import replace

from aureus.attention.focus_memory import FocusContext
from aureus.common.prompt_text import PromptText, join_prompt, render_prompt
from aureus.heartbeat.planner_arguments import normalize_tool_arguments
from aureus.heartbeat.planner_slimming import estimate_tokens
from aureus.heartbeat.tool_result_store import (
    HistoryToolText,
    MemoryToolText,
    ToolResultStore,
)
from aureus.organs import (
    OrganCallError,
    OrganRequest,
    PromptStore,
    ToolDefinition,
    ToolExchange,
    ToolResult,
)
from aureus.organs.llm_tools import encode_tool_history, encode_tools

logger = logging.getLogger(__name__)


def _rewrite(text: str, replacements: dict[int, str]) -> str:
    """Replace only producer-selected sections, retaining other editable templates."""
    if id(text) in replacements:
        return replacements[id(text)]
    if not isinstance(text, PromptText) or not text.parts:
        return text
    return join_prompt([_rewrite(part, replacements) for part in text.parts], text.separator)


def _sections(text: str) -> Iterator[str]:
    if isinstance(text, PromptText) and text.parts:
        for part in text.parts:
            yield from _sections(part)
    elif text:
        yield text


class PlannerBudget:
    """One estimate cache per plan. Neither tokens nor allowances carry to the next call."""

    def __init__(
        self,
        target: int,
        limit: int | None,
        *,
        prompts: PromptStore | None = None,
        background: tuple[str, ...] = (),
        screen: str = "",
        compact_screen: Callable[[], str] | None = None,
        bodies: tuple[str, ...] = (),
        targets: tuple[int, ...] = (),
    ) -> None:
        self.target, self.limit = target, limit
        self._prompts = prompts
        self._background = background
        self.screen = screen
        self._compact = compact_screen
        self._counts: dict[int, tuple[object, int]] = {}
        self._bodies = bodies
        self._targets = targets
        self._reduced_screen: str | None = None
        self._handles: dict[tuple[int, str], str] = {}
        self.brief = ""

    def _count(self, key: object, encode: Callable[[], str]) -> int:
        previous = self._counts.get(id(key))
        if previous is not None and previous[0] is key:
            return previous[1]
        size = estimate_tokens(encode())
        self._counts[id(key)] = (key, size)
        return size

    def estimate(self, request: OrganRequest) -> int:
        """Serialize each immutable tool definition and exchange only once per loop."""
        overrides = self._prompts.snapshot() if self._prompts else {}

        def text_size(text: str) -> int:
            if overrides:
                return estimate_tokens(render_prompt(text, overrides))
            return self._count(text, lambda: text)

        size = sum(
            text_size(text)
            for text in (request.system_context, request.system_suffix, request.prompt)
        )
        size += sum(text_size(text) for _, text in request.preceding_messages)
        for tool in request.tools:
            size += self._count(
                tool, lambda tool=tool: json.dumps(encode_tools((tool,)), ensure_ascii=False)
            )
        for step in request.tool_history:
            size += self._count(
                step, lambda step=step: json.dumps(encode_tool_history((step,)), ensure_ascii=False)
            )
        # Match the adapter's conservative attachment charge when provider usage is unknown.
        size += sum(
            len(image.data) + estimate_tokens(image.source_label) for image in request.vision_images
        )
        return size + len(request.media_bytes or b"")

    @staticmethod
    def _forward_part(text: str, offset: int, length: int) -> str:
        """Keep both quote boundaries and the original forward cursor on every page."""
        opening, _, rest = text.partition("\n")
        body, marker, ending = rest.rpartition("\n── 合并转发结束")
        if not marker or len(body) <= length:
            return text
        return HistoryToolText(
            f"{opening}\n{body[:length]}{marker}{ending.splitlines()[0]}\n"
            f"继续读取请用 offset={offset + length}"
        )

    def _compact_history(
        self, request: OrganRequest, store: ToolResultStore, *, previews: bool, hard: bool = False
    ) -> OrganRequest:
        """Keep tool call/result pairs. Preserve the latest evidence for the decision."""
        history: list[ToolExchange] = []
        seen: set[tuple[str, str]] = set()
        for step in reversed(request.tool_history):
            results: list[ToolResult] = []
            for call, result in zip(step.calls, step.results, strict=True):
                value = result.content
                if not previews:
                    if (
                        self.screen
                        and value.endswith("\n" + self.screen)
                        and self.screen in request.prompt
                    ):
                        value = value.removesuffix("\n" + self.screen) + "\n见当前页面。"
                    elif (
                        len(value) > 100
                        and (call.name, value) in seen
                        and not isinstance(value, (HistoryToolText, MemoryToolText))
                    ):
                        value = "与后续工具结果相同。"
                    seen.add((call.name, result.content))
                elif len(value) > 200:
                    if call.name == "read_merged_forward":
                        if hard and isinstance(value, HistoryToolText):
                            arguments = normalize_tool_arguments(call.name, call.arguments)
                            value = self._forward_part(value, arguments.get("offset", 0), 100)
                    elif call.name == "read_tool_result":
                        if hard:
                            value = store.shorter_page(result.call_id, value, 100)
                    elif history:
                        value = store.fragment(result.call_id, value, 48)
                    elif hard or len(value) > store.preview_chars + 200:
                        value = store.fragment(
                            result.call_id, value, 100 if hard else store.preview_chars
                        )
                results.append(
                    result if value is result.content else replace(result, content=value)
                )
            history.append(
                step if tuple(results) == step.results else replace(step, results=tuple(results))
            )
        return replace(request, tool_history=tuple(reversed(history)))

    def _trim_background(self, request: OrganRequest, target: int) -> OrganRequest:
        optional = {id(item): "" for item in (*self._background, self.brief) if item}
        stripped = replace(request, prompt=_rewrite(request.prompt, optional))
        focus = next((part for part in self._background if isinstance(part, FocusContext)), None)
        if focus is None:
            return stripped
        compact = focus.compact(target - self.estimate(stripped), estimate_tokens)
        if not compact:
            return stripped
        optional[id(focus)] = compact
        candidate = replace(request, prompt=_rewrite(request.prompt, optional))
        # Replacing a shared block can affect several positions in the assembled input.
        return candidate if self.estimate(candidate) <= target else stripped

    def fit(
        self,
        request: OrganRequest,
        store: ToolResultStore | None,
        enable_reader: Callable[[], tuple[ToolDefinition, ...]] | None = None,
    ) -> OrganRequest:
        """Budget the fully assembled request without modifying any retained originals."""
        target = min(self.target, self.limit or self.target)
        if self.estimate(request) <= target:
            return request

        if store and request.tool_history:
            request = self._compact_history(request, store, previews=False)
            if self.estimate(request) <= target:
                return request
        substitutions: dict[int, str] = {}
        if self.screen and self._compact:
            if self._reduced_screen is None:
                self._reduced_screen = self._compact()
            substitutions[id(self.screen)] = self._reduced_screen
        for part in _sections(request.prompt):
            if (
                isinstance(part, PromptText)
                and part.template
                and part.template.key in {"dialogue_history", "initiative_history"}
            ):
                substitutions[id(part)] = "【已略去较早的对话】"
        if substitutions:
            request = replace(request, prompt=_rewrite(request.prompt, substitutions))
            if self.estimate(request) <= target:
                return request

        if self._background or self.brief:
            request = self._trim_background(request, target)
            if self.estimate(request) <= target:
                return request

        if store and enable_reader and request.tool_history:
            compacted = self._compact_history(request, store, previews=True)
            if compacted.tool_history != request.tool_history:
                request = replace(compacted, tools=enable_reader())

        estimate = self.estimate(request)
        if self.limit and estimate > self.limit:
            if store:
                if enable_reader:
                    request = replace(request, tools=enable_reader())
                request = self._fragments(
                    request, store, self.limit, terminal=enable_reader is None
                )
                estimate = self.estimate(request)
            if estimate > self.limit:
                logger.warning(
                    "必要规划指令超出输入上限，已停止调用。估计 %d，上限 %d。", estimate, self.limit
                )
                raise OrganCallError(request.organ_id, ["必要规划材料超出安全输入上限。"])
        if estimate > self.target:
            logger.info(
                "保留必要指令、本轮来信和工具证据，规划输入估计 %d，超过目标 %d。",
                estimate,
                self.target,
            )
        return request

    def _fragments(
        self, request: OrganRequest, store: ToolResultStore, limit: int, *, terminal: bool
    ) -> OrganRequest:
        """Split only dynamic bodies. Keep the original system, rules and target list intact."""
        overrides = self._prompts.snapshot() if self._prompts else {}
        bodies = {
            id(value) for value in (*self._bodies, self.screen, self._reduced_screen) if value
        }
        candidates = [
            part
            for part in _sections(request.prompt)
            if len(part) > 200
            and (
                id(part) in bodies
                or (
                    isinstance(part, PromptText)
                    and part.template
                    and part.template.key == "new_messages"
                )
            )
        ]
        fragments: dict[int, str] = {}
        original = request.prompt
        for part in sorted(candidates, key=len, reverse=True):
            if self.estimate(request) <= limit:
                break
            body = render_prompt(part, overrides)
            key = (id(part), body)
            if terminal:
                instruction = "工具预算已用完，仅依据可见片段决定"
            else:
                if key not in self._handles:
                    self._handles[key] = store.retain(HistoryToolText(body))
                instruction = (
                    f"调用 read_tool_result，result_id={self._handles[key]}，offset=80 继续"
                )
            targets = "、".join(map(str, self._targets))
            label = (
                f"本轮可回复的 target_record_id：{targets}。" if targets and not self.screen else ""
            )
            fragments[id(part)] = (
                f"{label}【正文片段，共 {len(body)} 字，{instruction}】\n"
                f"{body[:80]}…\n【正文末尾】{body[-80:]}"
            )
            request = replace(request, prompt=_rewrite(original, fragments))
        if self.estimate(request) > limit and request.tool_history:
            request = self._compact_history(request, store, previews=True, hard=True)
        return request
