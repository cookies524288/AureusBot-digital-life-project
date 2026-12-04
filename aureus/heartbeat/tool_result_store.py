"""本轮 Planner 工具结果暂存（D297）。"""

import json
from dataclasses import dataclass

READ_DEFAULT_CHARS = 1200
READ_MAX_CHARS = 4000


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

    def preview(self, call_id: str, content: str) -> str:
        """保存大结果并给出可读预览及按需读取的信息。"""
        if len(content) <= self.preview_chars:
            return content
        handle = f"result-{len(self._results) + 1}"
        self._results[handle] = content
        self._handles[call_id] = handle
        return json.dumps(
            {
                "result_id": handle,
                "total_chars": len(content),
                "preview": content[: self.preview_chars],
            },
            ensure_ascii=False,
        )

    def archive(self, call_id: str, content: str) -> str:
        """折叠大块结果，保留其句柄与总长度。"""
        if (handle := self._handles.get(call_id)) is None:
            return content
        return f"已归档；result_id={handle}，共 {len(self._results[handle])} 字，可按需阅读。"

    def read(self, request: ReadToolResult) -> str:
        """读取结果的任意一页；偏移从零开始。"""
        source = self._results.get(request.result_id)
        if source is None:
            return "找不到本轮工具结果句柄 result_id。"
        if request.offset >= len(source):
            return f"读取偏移超出结果范围（共 {len(source)} 字）。"
        end = min(len(source), request.offset + request.limit)
        return json.dumps(
            {
                "result_id": request.result_id,
                "offset": request.offset,
                "next_offset": end if end < len(source) else None,
                "total_chars": len(source),
                "content": source[request.offset : end],
            },
            ensure_ascii=False,
        )
