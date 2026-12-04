"""同源网页会话的本地梗库导入接口。"""

import asyncio
import csv
from collections.abc import Awaitable, Callable
from io import StringIO
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request

from aureus.memory.meme_wiki import MemeWiki

_MAX_BYTES = 16 * 1024 * 1024


def register_meme_wiki_routes(
    app: FastAPI,
    wiki: MemeWiki,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
) -> None:
    """接收维护者直接上传的 JSON 或 CSV。"""

    @app.post("/api/memes/import")
    async def import_memes(
        request: Request,
        format: Literal["json", "csv"],
        _token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, int]:
        if not same_origin(request):
            raise HTTPException(403, "请从当前网页导入梗库。")
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > _MAX_BYTES:
                raise HTTPException(413, "梗库文件最大为 16 MiB。")
            data.extend(chunk)
        try:
            entries = StringIO(data.decode("utf-8-sig"), newline="")
            count = await asyncio.to_thread(wiki.import_entries, entries, format)
        except (ValueError, csv.Error) as error:
            raise HTTPException(422, str(error)) from error
        return {"imported": count}
