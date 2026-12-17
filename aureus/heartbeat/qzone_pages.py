"""Navigate a QQ Zone visit using the page support offered by the connected peer."""

from collections.abc import Awaitable, Callable
from typing import Any, Literal

from aureus.heartbeat.qzone_threads import identifier

type FeedCall = Callable[[Literal["get_qzone_feeds"], dict[str, Any]], Awaitable[Any]]
_WINDOW_LIMIT = 50
_WINDOW_WARNING = "当前平台只支持查看最近 50 条动态。"


class QzonePages:
    """Keep page positions within one visit, independently of persistent read markers."""

    def __init__(self) -> None:
        self._first_window = False
        self._positions: dict[tuple[str, ...], int] = {}

    def clear(self) -> None:
        """Forget the previous visit's response shape and observed page positions."""
        self._first_window = False
        self._positions.clear()

    async def fetch(self, call: FeedCall, page: int, limit: int) -> dict[str, Any]:
        """Fetch once and expose only the rows in the requested range."""
        start = (page - 1) * limit
        # SnowLuma documents only page one as reliable for its key/html feed.
        if self._first_window and start >= _WINDOW_LIMIT:
            return {"feeds": [], "has_more": False, "warnings": [_WINDOW_WARNING]}
        count = min(start + limit, _WINDOW_LIMIT) if self._first_window else limit
        request_page = 1 if self._first_window else page
        raw = await call("get_qzone_feeds", {"page_num": request_page, "count": count})
        result = raw if isinstance(raw, dict) else {"feeds": raw}
        rows = result.get("feeds")
        if not isinstance(rows, list):
            raise ValueError("QQ 空间没有返回有效的动态列表")
        if any(isinstance(row, dict) and "key" in row and "html" in row for row in rows):
            self._first_window = True
        if self._first_window:
            if request_page != 1:
                return {"feeds": [], "warnings": ["请从第 1 页开始浏览空间动态。"]}
            visible = rows[start:count]
            if len(rows) >= _WINDOW_LIMIT and count == _WINDOW_LIMIT and result.get("has_more"):
                return {"feeds": visible, "has_more": False, "warnings": [_WINDOW_WARNING]}
            if len(rows) < count and result.get("has_more"):
                return {
                    "feeds": visible,
                    "has_more": False,
                    "warnings": ["平台未返回请求范围的全部动态。"],
                }
            return {**result, "feeds": visible}

        visible = rows[:limit]
        keys = tuple(
            identifier(row.get("tid", row.get("id"))) for row in visible if isinstance(row, dict)
        )
        if keys and all(keys):
            if self._positions.get(keys, start) < start:
                return {
                    "feeds": [],
                    "has_more": False,
                    "warnings": ["平台重复返回较新的页面，无法继续向前翻页。"],
                }
            self._positions[keys] = start
        return {**result, "feeds": visible}
