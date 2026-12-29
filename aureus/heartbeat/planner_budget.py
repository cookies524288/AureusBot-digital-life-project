"""Per-dispatch Planner input estimates and evidence-preserving reductions (D454)."""

import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import replace
from io import BytesIO
from string import Template

from PIL import Image

from aureus.attention.focus_memory import FocusContext
from aureus.common.prompt_text import PromptRuns, PromptText, render_prompt, render_prompt_runs
from aureus.heartbeat.dialogue_format import DialoguePage, DialogueText
from aureus.heartbeat.image_material import lines_in, repeated_images, with_ready_images
from aureus.heartbeat.inline_vision import reduce_vision, refresh_vision
from aureus.heartbeat.planner_arguments import normalize_tool_arguments
from aureus.heartbeat.planner_continuation import QueryBudget
from aureus.heartbeat.planner_focus import compact_focus, fragment_focus
from aureus.heartbeat.planner_slimming import estimate_tokens
from aureus.heartbeat.prompt_sources import _rewrite, distinct_request
from aureus.heartbeat.prompt_sources import _sections as _sections
from aureus.heartbeat.tool_result_store import (
    HistoryToolText,
    MemoryToolText,
    ToolResultStore,
)
from aureus.memory import MemoryHit
from aureus.organs import (
    OrganCallError,
    OrganRequest,
    PromptStore,
    ToolDefinition,
    ToolExchange,
    ToolResult,
)
from aureus.organs.context_window import ContextAllowance
from aureus.organs.llm_tools import encode_tool_history, encode_tools

logger = logging.getLogger(__name__)
_PATCH_SIDE = 32
_MAX_IMAGE_PATCHES = 1536


def _image_tokens(data: bytes) -> int:
    """Use a bounded patch estimate for planning only. No pixel decode or billing change."""
    with Image.open(BytesIO(data)) as image:
        columns = (image.width + _PATCH_SIDE - 1) // _PATCH_SIDE
        rows = (image.height + _PATCH_SIDE - 1) // _PATCH_SIDE
    return min(_MAX_IMAGE_PATCHES, columns * rows)


class PlannerBudget:
    """One estimate cache per plan. Neither tokens nor allowances carry to the next call."""

    def __init__(
        self,
        target: int = ContextAllowance.target,
        limit: int | None = None,
        *,
        prompts: PromptStore | None = None,
        background: tuple[str, ...] = (),
        current_jargon: str = "",
        screen: str = "",
        compact_screen: Callable[[], str] | None = None,
        bodies: tuple[str, ...] = (),
        targets: tuple[int, ...] = (),
        resolve_limits: Callable[[], tuple[int, int | None]] | None = None,
    ) -> None:
        self.target, self.limit = target, limit
        self._resolve_limits = resolve_limits
        self._prompts = prompts
        self._background = (*background, current_jargon) if current_jargon else background
        self._current_jargon = current_jargon
        self.screen = screen
        self._compact = compact_screen
        self._counts: dict[int, tuple[object, int]] = {}
        self._bodies = bodies
        self._targets = targets
        self._reduced_screen: str | None = None
        self._handles: dict[tuple[int, str], str] = {}
        self.brief = ""
        self.optional_recall = ""
        self.optional_memes: tuple[str, ...] = ()
        self.natural: tuple[MemoryHit, ...] = ()
        self.queries: QueryBudget | None = None
        self.ready_images: Callable[[], str] | None = None

    def set_screen(self, screen: str, compact: Callable[[], str]) -> None:
        """Discard reductions tied to a previous page after successful navigation."""
        self.screen = screen
        self._compact = compact
        self._reduced_screen = None

    def _count(self, key: object, measure: Callable[[], int]) -> int:
        previous = self._counts.get(id(key))
        if previous is not None and previous[0] is key:
            return previous[1]
        size = measure()
        self._counts[id(key)] = (key, size)
        return size

    def _overrides(self, request: OrganRequest) -> Mapping[str, Template]:
        layout = request.vision_layout
        if layout and layout.overrides is not None:
            return layout.overrides
        return self._prompts.snapshot() if self._prompts else {}

    def estimate(self, request: OrganRequest) -> int:
        """Serialize each immutable tool definition and exchange only once per loop."""
        layout = request.vision_layout
        overrides = self._overrides(request)

        def text_size(text: str) -> int:
            if overrides:
                return estimate_tokens(render_prompt(text, overrides))
            return self._count(text, lambda: estimate_tokens(text))

        def visual_size(data: bytes) -> int:
            return self._count(data, lambda: _image_tokens(data))

        size = text_size(request.system_context) + text_size(request.system_suffix)
        if layout:
            request = refresh_vision(request, overrides)
            assert request.vision_layout
            size += sum(estimate_tokens(text) for text in request.vision_layout.texts)
        else:
            size += text_size(request.prompt)
            size += sum(text_size(text) for _, text in request.preceding_messages)
        for tool in request.tools:
            size += self._count(
                tool,
                lambda tool=tool: estimate_tokens(
                    json.dumps(encode_tools((tool,)), ensure_ascii=False)
                ),
            )
        for step in request.tool_history:
            size += self._count(
                step,
                lambda step=step: estimate_tokens(
                    json.dumps(encode_tool_history((step,)), ensure_ascii=False)
                ),
            )
        size += sum(
            min(
                _MAX_IMAGE_PATCHES,
                ((image.width + _PATCH_SIDE - 1) // _PATCH_SIDE)
                * ((image.height + _PATCH_SIDE - 1) // _PATCH_SIDE),
            )
            if layout
            else visual_size(image.data) + estimate_tokens(image.source_label)
            for image in request.vision_images
        )
        return size + (visual_size(request.media_bytes) if request.media_bytes else 0)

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
        self,
        request: OrganRequest,
        store: ToolResultStore,
        *,
        previews: bool,
        hard: bool = False,
        preserve_latest_read: bool = False,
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
                        # The newly requested page can be the only copy of the evidence in view.
                        if hard and (history or not preserve_latest_read):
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

    @staticmethod
    def _revise(request: OrganRequest, changes: dict[int, str]) -> OrganRequest:
        """Keep Replyer role history intact when optional memory is compacted."""
        preceding = tuple(
            (role, revised)
            for role, text in request.preceding_messages
            if (revised := _rewrite(text, changes))
        )
        return replace(
            request, prompt=_rewrite(request.prompt, changes), preceding_messages=preceding
        )

    def _trim_background(self, request: OrganRequest, target: int) -> OrganRequest:
        optional = {id(item): "" for item in (*self._background, self.brief) if item}
        stripped = self._revise(request, optional)
        focus = next((part for part in self._background if isinstance(part, FocusContext)), None)
        if focus is not None:
            compact = compact_focus(focus, target - self.estimate(stripped))
            if compact:
                optional[id(focus)] = compact
                candidate = self._revise(request, optional)
                # Replacing a shared block can affect several positions in the assembled input.
                protected = focus.summary or (focus.rows and focus.retain)
                if protected or self.estimate(candidate) <= target:
                    stripped = candidate
                else:
                    optional[id(focus)] = ""

        if self._current_jargon:
            # Keep the original leaves for PlannerMaterial.select and the same protected focus.
            del optional[id(self._current_jargon)]
            preferred = self._revise(request, optional)
            if self.estimate(preferred) <= target:
                return preferred
            reduced = self._trim_dialogue(preferred)
            if self.estimate(reduced) <= target:
                return reduced
        return stripped

    def _trim_dialogue(self, request: OrganRequest) -> OrganRequest:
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
        if not request.preceding_messages:
            return request

        # Replyer history lives in native roles. Drop the oldest rows first, keeping
        # the page header and the omission notice outside the assistant role.
        target = min(self.target, self.limit or self.target)
        excess = self.estimate(request) - target
        overrides = self._overrides(request)
        preceding = []
        omitted = False
        for role, text in request.preceding_messages:
            previous = next(
                (
                    part
                    for part in _sections(text)
                    if isinstance(part, PromptText)
                    and part.template
                    and part.template.key == "dialogue_history"
                ),
                None,
            )
            if excess <= 0 or previous is None:
                preceding.append((role, text))
                continue
            replacement = "" if omitted else "【已略去较早的对话】"
            revised = _rewrite(text, {id(previous): replacement})
            excess -= estimate_tokens(render_prompt(text, overrides)) - estimate_tokens(revised)
            if revised:
                preceding.append(("user", revised))
            omitted = True
        return replace(request, preceding_messages=tuple(preceding)) if omitted else request

    def _retain(self, key: object, body: str, store: ToolResultStore) -> str:
        """Reuse each original's handle across calls in the same planning loop."""
        identity = (id(key), body)
        if identity not in self._handles:
            self._handles[identity] = store.retain(HistoryToolText(body))
        return self._handles[identity]

    def _fragment_focus(
        self, request: OrganRequest, store: ToolResultStore, limit: int
    ) -> OrganRequest:
        focus = next(
            (part for part in _sections(request.prompt) if isinstance(part, FocusContext)), None
        )
        if focus is None:
            return request
        if request.tool_history:
            request = self._compact_history(
                request, store, previews=True, hard=True, preserve_latest_read=True
            )
            if self.estimate(request) <= limit:
                return request
        base = replace(request, prompt=_rewrite(request.prompt, {id(focus): ""}))
        packed = fragment_focus(
            focus, limit - self.estimate(base), lambda key, body: self._retain(key, body, store)
        )
        return replace(request, prompt=_rewrite(request.prompt, {id(focus): packed}))

    def fit(
        self,
        request: OrganRequest,
        store: ToolResultStore | None,
        enable_reader: Callable[[], tuple[ToolDefinition, ...]] | None = None,
        *,
        without_new_media: Callable[[], OrganRequest] | None = None,
    ) -> OrganRequest:
        """Budget the fully assembled request without modifying any retained originals."""
        if self._resolve_limits:
            self.target, self.limit = self._resolve_limits()
        target = min(self.target, self.limit or self.target)

        if request.vision_layout:
            request = refresh_vision(request, self._overrides(request))

        def distinct(candidate: OrganRequest) -> OrganRequest:
            return refresh_vision(distinct_request(candidate, self.natural, self.queries))

        texts = (request.prompt, *(text for _, text in request.preceding_messages))
        lines = lines_in(texts)
        if self.ready_images and not lines and (block := self.ready_images()):
            request = with_ready_images(request, block)
            lines = lines_in((request.prompt,))
        duplicates = repeated_images(request, lines)
        if duplicates:
            request = self._revise(request, duplicates)
        if self.estimate(candidate := distinct(request)) <= target:
            return candidate

        for row in reversed(self.optional_memes):
            request = self._revise(request, {id(row): ""})
            if self.estimate(candidate := distinct(request)) <= target:
                return candidate

        for line in reversed(lines):
            request = self._revise(request, {id(duplicates.get(id(line), line)): ""})
            if self.estimate(candidate := distinct(request)) <= target:
                return candidate

        if self.optional_recall:
            # Drop optional Replyer material ahead of the protected page and focus.
            request = self._revise(request, {id(self.optional_recall): ""})
            if self.estimate(candidate := distinct(request)) <= target:
                return candidate

        if store and request.tool_history:
            request = self._compact_history(request, store, previews=False)
            if self.estimate(candidate := distinct(request)) <= target:
                return candidate
        if self._background or self.brief:
            request = self._trim_background(request, target)
            if self.estimate(candidate := distinct(request)) <= target:
                return candidate
        request = self._trim_dialogue(request)
        if self.estimate(candidate := distinct(request)) <= target:
            return candidate

        if store and enable_reader and request.tool_history:
            compacted = self._compact_history(request, store, previews=True)
            if compacted.tool_history != request.tool_history:
                request = replace(compacted, tools=enable_reader())

        estimate = self.estimate(candidate := distinct(request))
        while (
            self.limit
            and estimate > self.limit
            and candidate.vision_images
            and candidate.vision_layout
        ):
            reduced = reduce_vision(candidate)
            if reduced is candidate:
                break
            request = reduced
            estimate = self.estimate(candidate := distinct(request))
        if self.limit and estimate > self.limit:
            if store:
                if enable_reader:
                    request = replace(request, tools=enable_reader())
                    request = self._fragment_focus(request, store, self.limit)
                request = self._fragments(
                    request, store, self.limit, terminal=enable_reader is None
                )
                estimate = self.estimate(candidate := distinct(request))
            if estimate > self.limit and without_new_media is not None:
                # Newly available captions cannot displace a previously fitted original.
                return self.fit(without_new_media(), store, enable_reader)
            if estimate > self.limit:
                logger.warning(
                    "必要上下文超出输入上限，已停止调用。估计 %d，上限 %d。", estimate, self.limit
                )
                raise OrganCallError(request.organ_id, ["必要上下文超出安全输入上限。"])
        if estimate > self.target:
            logger.info(
                "保留必要指令、本轮来信和工具证据，规划输入估计 %d，超过目标 %d。",
                estimate,
                self.target,
            )
        return candidate

    def _fragments(
        self, request: OrganRequest, store: ToolResultStore, limit: int, *, terminal: bool
    ) -> OrganRequest:
        """Split only dynamic bodies. Keep the original system, rules and target list intact."""
        overrides = self._overrides(request)
        bodies = {
            id(value) for value in (*self._bodies, self.screen, self._reduced_screen) if value
        }
        candidates = [
            part
            for part in _sections(request.prompt)
            if len(part) > 200
            and (
                id(part) in bodies
                or isinstance(part, DialogueText)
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
            body = render_prompt_runs(part, overrides)
            head = body.clipped(0, 80)
            tail = body.clipped(-80, len(body))
            if terminal:
                instruction = "工具预算已用完，仅依据可见片段决定"
            else:
                handle = self._retain(part, body, store)
                instruction = f"调用 read_tool_result，result_id={handle}，offset=80 继续"
            targets = "、".join(map(str, self._targets))
            label = f"本轮可回复的 target_record_id：{targets}。" if targets else ""
            if isinstance(self.screen, DialoguePage):
                label = ""
            fragments[id(part)] = PromptRuns.combine(
                (
                    f"{label}【正文片段，共 {len(body)} 字，{instruction}】\n",
                    head,
                    "…\n【正文末尾】",
                    tail,
                )
            )
            request = replace(request, prompt=_rewrite(original, fragments))
        if self.estimate(request) > limit and request.tool_history:
            request = self._compact_history(request, store, previews=True, hard=True)
        return request
