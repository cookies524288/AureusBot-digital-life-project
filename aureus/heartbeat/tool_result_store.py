"""本轮 Planner 工具结果暂存（D297）。"""

import json
from dataclasses import dataclass
from typing import Literal, Self

READ_DEFAULT_CHARS = 1200
READ_MAX_CHARS = 4000


@dataclass(frozen=True)
class MemorySpan:
    """检索结果中一条记忆正文的字符区间。"""

    key: str
    start: int
    end: int


class PageToolText(str):
    """Display a viewed page in full before it becomes eligible for history compaction."""


class HistoryToolText(str):
    """Keep retrieved originals in the current tool exchange, including paged reads (D433)."""


class MemeToolText(HistoryToolText):
    """Protect dictionary page handles without retaining the lookup callback (D535)."""


type _ReceiptStatus = Literal["completed", "rejected", "failed", "cancelled"]


class ToolReceipt(str):
    """Attach a verified outcome to a tool response without replaying its body (D500)."""

    status: _ReceiptStatus
    detail: str

    def __new__(
        cls,
        text: str,
        status: _ReceiptStatus,
        *,
        detail: str | None = None,
    ) -> Self:
        """Keep the original response and provide only the verified detail to memory."""
        value = super().__new__(cls, text)
        value.status = status
        value.detail = text if detail is None else detail
        return value


class MemoryToolText(str):
    """随工具结果在进程内流转的正文来源；模型仍只收到字符串。"""

    spans: tuple[MemorySpan, ...]
    page_offset: int | None

    def __new__(cls, text: str, spans: tuple[MemorySpan, ...]):
        """创建带来源区间的字符串。"""
        value = super().__new__(cls, text)
        value.spans = spans
        value.page_offset = None
        return value

    def visible(self, text: str, start: int, end: int) -> str:
        """保留当前预览或分页仍可见的来源区间。"""
        # 预览和分页的 JSON 文本只用于传输，它们不再参与二次截取。
        page = MemoryToolText(
            text, tuple(span for span in self.spans if span.start < end and start < span.end)
        )
        page.page_offset = start
        return page


class ImageToolText(MemoryToolText):
    """A partial page must never expose just the assertion without its source or qualifier."""

    def visible(self, text: str, start: int, end: int) -> str:
        """Keep complete JSON items and preserve the original offsets for subsequent pages."""
        payload = json.loads(text)
        field = "preview" if "preview" in payload else "content"
        body = list(payload[field])
        spans = []
        for span in self.spans:
            if start <= span.start and span.end <= end:
                spans.append(span)
            elif start < span.end and span.start < end:
                left = max(start, span.start) - start
                right = min(end, span.end) - start
                body[left:right] = " " * (right - left)
                payload["read_complete_item"] = {
                    "offset": span.start,
                    "limit": span.end - span.start,
                }
        payload[field] = "".join(body)
        page = ImageToolText(json.dumps(payload, ensure_ascii=False), tuple(spans))
        page.page_offset = start
        return page


@dataclass(frozen=True)
class ReadToolResult:
    """一次按字符读取本轮工具结果的建议。"""

    result_id: str
    offset: int
    limit: int


class ToolResultStore:
    """仅在一次有界规划循环内保存超出预览阈值的结果。"""

    def __init__(self, preview_chars: int) -> None:
        self.preview_chars = preview_chars
        self._results: dict[str, str] = {}
        self._handles: dict[str, str] = {}
        self._pages: dict[str, ReadToolResult] = {}

    @property
    def has_results(self) -> bool:
        """Whether a resumed plan has any readable evidence."""
        return bool(self._results)

    def retain(self, content: str) -> str:
        """Keep one original in this plan's existing, bounded result store."""
        handle = f"result-{len(self._results) + 1}"
        self._results[handle] = content
        return handle

    def is_meme_result(self, result_id: str) -> bool:
        """Classify a page from its original, even when the offset is rejected."""
        return isinstance(self._results.get(result_id), MemeToolText)

    def preview(self, call_id: str, content: str) -> str:
        """保存大结果并给出可读预览及按需读取的信息。"""
        if len(content) <= self.preview_chars:
            return content
        handle = self.retain(content)
        self._handles[call_id] = handle
        if isinstance(content, PageToolText):
            return content
        preview = json.dumps(
            {
                "result_id": handle,
                "total_chars": len(content),
                "preview": content[: self.preview_chars],
            },
            ensure_ascii=False,
        )

        if isinstance(content, MemoryToolText):
            return content.visible(preview, 0, self.preview_chars)
        if isinstance(content, HistoryToolText):
            return HistoryToolText(preview)
        return preview

    def fragment(self, call_id: str, content: str, limit: int) -> str:
        """Page the original, including when the current value is already a preview."""
        handle = self._handles.get(call_id)
        if handle is None:
            handle = self.retain(
                content
                if isinstance(content, (MemoryToolText, HistoryToolText))
                else HistoryToolText(content)
            )
            self._handles[call_id] = handle
        return self.read(ReadToolResult(handle, 0, limit))

    def archive(self, call_id: str, content: str) -> str:
        """折叠大块结果，保留其句柄与总长度。"""
        if (handle := self._handles.get(call_id)) is None:
            return content
        return f"已归档；result_id={handle}，共 {len(self._results[handle])} 字，可按需阅读。"

    def shorter_page(self, call_id: str, value: str, limit: int) -> str:
        """Re-page only previously validated reads, at their original offsets."""
        if (request := self._pages.get(call_id)) is None or request.limit <= limit:
            return value
        return self.read(ReadToolResult(request.result_id, request.offset, limit))

    def read(self, request: ReadToolResult, *, call_id: str | None = None) -> str:
        """读取结果的任意一页；偏移从零开始。"""
        source = self._results.get(request.result_id)
        if source is None:
            return ToolReceipt("找不到本轮工具结果句柄 result_id。", "rejected")
        if request.offset >= len(source):
            return ToolReceipt(f"读取偏移超出结果范围（共 {len(source)} 字）。", "rejected")
        if call_id:
            self._pages[call_id] = request
        end = min(len(source), request.offset + request.limit)
        page = json.dumps(
            {
                "result_id": request.result_id,
                "offset": request.offset,
                "next_offset": end if end < len(source) else None,
                "total_chars": len(source),
                "content": source[request.offset : end],
            },
            ensure_ascii=False,
        )
        if isinstance(source, MemoryToolText):
            return source.visible(page, request.offset, end)
        if isinstance(source, HistoryToolText):
            return HistoryToolText(page)
        return page
