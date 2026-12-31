"""在当前管理授权内比较派生事实召回，确认后只写显式查询默认条数（D235）。"""

import asyncio
import hmac
import json
import secrets
import sqlite3
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from aureus.common import ConfigError, RuntimeConfig
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat.memory_query import MemoryQueryRejectedError
from aureus.memory import MemoryIndex, MemorySource, SummaryScope
from aureus.memory.summary_store import SummaryVisibilityChangedError
from aureus.web import recall_contracts as contracts
from aureus.web.recall_preview import PreviewAccess, PreviewQuery, preview_recall

from .config_capacity import apply_saved_runtime
from .config_files import ConfigService
from .core_bridge import Bridge

_NO_STORE = {"Cache-Control": "no-store"}
_CHANGED = "本次比较已失效，请重新比较。"
_MISSING = "找不到本次样本的可用资料。"
_COVERAGE = "只比较本管理界面当前获准的会话派生事实；不含原始对话、普通经历、关系图或模型重排。"
type _Limit = Annotated[int, Field(ge=1, le=20)]


class TuningCase(BaseModel):
    """一次维护员给定的关键词查询及期望事实。"""

    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    keywords: list[Annotated[str, Field(min_length=2, max_length=20)]] = Field(
        min_length=1, max_length=3
    )
    expected: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(
        min_length=1, max_length=5
    )


class TuningSample(BaseModel):
    """限制每次比较的样本与候选，不存任务历史。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    cases: list[TuningCase] = Field(max_length=5)
    candidates: list[_Limit] = Field(min_length=1, max_length=3)


class TuningApply(BaseModel):
    """应用必须带上此前比较时的完整输入和该次比较的签名。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    sample: TuningSample
    candidate: _Limit
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


def _summary_key(key: str) -> MemorySource:
    """比较只接受管理目录中返回的规范会话事实键。"""
    try:
        source = MemorySource.decode(key)
        if (
            source.instance == "aureus"
            and source.role == "memory"
            and source.table == "summary_facts"
            and len(source.key) == 1
            and type(source.key[0]) is int
            and 0 < source.key[0] < 2**63
            and source.encode() == key
        ):
            return source
    except (TypeError, ValueError, RecursionError):
        pass
    raise HTTPException(404, _MISSING, headers=_NO_STORE)


def _results(sample: TuningSample, rankings: list[list[str]], running: int) -> list[dict[str, Any]]:
    results = []
    for limit in dict.fromkeys([running, *sample.candidates]):
        cases = []
        found_total = empty_cases = 0
        for case, ranking in zip(sample.cases, rankings, strict=True):
            ranks = {key: rank for rank, key in enumerate(ranking[:limit], start=1)}
            expected = tuple(dict.fromkeys(case.expected))
            found = [{"key": key, "rank": ranks[key]} for key in expected if key in ranks]
            cases.append(
                {
                    "result_count": len(ranks),
                    "found": found,
                    "missing": [key for key in expected if key not in ranks],
                }
            )
            found_total += len(found)
            empty_cases += not ranks
        results.append(
            {
                "limit": limit,
                "is_running": limit == running,
                "found_total": found_total,
                "empty_cases": empty_cases,
                "result_count_total": sum(case["result_count"] for case in cases),
                "cases": cases,
            }
        )
    baseline = next(item for item in results if item["is_running"])
    for result in results:
        result["found_delta"] = result["found_total"] - baseline["found_total"]
        result["result_count_delta"] = result["result_count_total"] - baseline["result_count_total"]
    return results


def register_recall_tuning_routes(
    app: FastAPI,
    require_inspection_access: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    active_session: Callable[[str], bool],
    memory: MemoryIndex | None,
    service: ConfigService | None,
    can_show_summary: Callable[[SummaryScope], bool],
    on_change: Callable[[str], None] | None = None,
    *,
    bridge: Bridge,
    preview_access: PreviewAccess,
) -> None:
    """复用检修登录及派生事实授权；确认只通过现有配置写入服务。

    on_change: 应用候选值成功后按分区名通知网页刷新（3.151）；为 None 时不通知。
    """
    path = "/api/resources/memory/recall-tuning"
    revision_key = secrets.token_bytes(32)

    def ready() -> tuple[MemoryIndex, ConfigService]:
        if memory is None or service is None:
            raise HTTPException(409, "长期记忆或设置服务当前未启用。", headers=_NO_STORE)
        return memory, service

    def require_origin(request: Request) -> None:
        if not same_origin(request):
            raise HTTPException(403, "请在当前网页上操作。", headers=_NO_STORE)

    @app.post(path + "/preview", response_model=contracts.RecallPreview)
    async def preview(
        query: PreviewQuery,
        request: Request,
        response: Response,
        token: Annotated[str, Depends(require_inspection_access)],
    ) -> contracts.RecallPreview:
        require_origin(request)
        index, config = ready()
        try:
            result = await asyncio.to_thread(
                preview_recall,
                index,
                config.runtime,
                query,
                can_show_summary,
                preview_access,
                token,
            )
        except MemoryQueryRejectedError as error:
            raise HTTPException(422, str(error), headers=_NO_STORE) from error
        except SummaryVisibilityChangedError as error:
            raise HTTPException(409, "资料或授权已变化，请重新预览。", headers=_NO_STORE) from error
        except (sqlite3.Error, OSError) as error:
            raise HTTPException(503, "暂时无法预览本地召回。", headers=_NO_STORE) from error
        if not await asyncio.to_thread(active_session, token):
            raise HTTPException(401, "请先登录。", headers=_NO_STORE)
        response.headers.update(_NO_STORE)
        return result

    @app.get(path + "/samples", response_model=contracts.RecallSamplesResponse)
    async def browse_samples(
        response: Response,
        token: Annotated[str, Depends(require_inspection_access)],
        q: Annotated[str, Query(max_length=100)] = "",
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=20)] = 12,
    ) -> dict[str, object]:
        index, _ = ready()
        try:
            rows, total, _ = await asyncio.to_thread(
                index.browse_text_resources,
                q.strip(),
                "fact_claims",
                "active",
                "enabled",
                offset,
                limit,
                can_show_summary=can_show_summary,
                summary_only=True,
            )
        except SummaryVisibilityChangedError:
            raise HTTPException(409, "资料的展示授权已变化，请刷新。", headers=_NO_STORE) from None
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "暂时无法读取调优样本。", headers=_NO_STORE) from None
        if not await asyncio.to_thread(active_session, token):
            raise HTTPException(401, "请先登录。", headers=_NO_STORE)
        response.headers.update(_NO_STORE)
        return {
            "items": [
                {"key": MemorySource(**row["source"]).encode(), "text": row["text"]} for row in rows
            ],
            "total": total,
        }

    def evaluate(
        index: MemoryIndex, config: ConfigService, token: str, sample: TuningSample
    ) -> tuple[int, RuntimeConfig, list[dict[str, Any]], dict[MemorySource, str], str]:
        if not sample.cases:
            raise HTTPException(422, "请至少选择一个查询样本。", headers=_NO_STORE)
        running = config.runtime.memory.query_default_limit
        try:
            saved = config.read_runtime()[1]
            compared = index.compare_summary_recall(
                [
                    (case.keywords, [_summary_key(key) for key in case.expected])
                    for case in sample.cases
                ],
                max(running, *sample.candidates),
                can_show_summary,
            )
        except ConfigError:
            raise HTTPException(422, "已保存的运行设置无效。", headers=_NO_STORE) from None
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "暂时无法比较检索参数。", headers=_NO_STORE) from None
        if not active_session(token):
            raise HTTPException(401, "请先登录。", headers=_NO_STORE)
        if compared is None:
            raise HTTPException(404, _MISSING, headers=_NO_STORE)
        rankings, versions = compared
        payload = json.dumps(
            [
                token,
                sample.model_dump(),
                running,
                saved.model_dump_json(),
                rankings,
                [(source.encode(), version) for source, version in versions.items()],
            ],
            ensure_ascii=True,
        ).encode("ascii")
        revision = hmac.digest(revision_key, payload, "sha256").hex()
        return running, saved, _results(sample, rankings, running), versions, revision

    @app.post(path + "/compare", response_model=contracts.RecallCompareResponse)
    async def compare_candidates(
        request: Request,
        response: Response,
        body: TuningSample,
        token: Annotated[str, Depends(require_inspection_access)],
    ) -> dict[str, object]:
        require_origin(request)
        index, config = ready()
        running, saved, results, _, revision = await asyncio.to_thread(
            evaluate, index, config, token, body
        )
        response.headers.update(_NO_STORE)
        return {
            "running": running,
            "saved": saved.memory.query_default_limit,
            "revision": revision,
            "coverage": _COVERAGE,
            "results": results,
        }

    @app.post(path + "/apply", response_model=contracts.RecallApplyResponse)
    async def apply_candidate(
        request: Request,
        response: Response,
        body: TuningApply,
        token: Annotated[str, Depends(require_inspection_access)],
    ) -> dict[str, object]:
        require_origin(request)
        index, config = ready()
        _, saved, _, versions, revision = await asyncio.to_thread(
            evaluate, index, config, token, body.sample
        )
        if body.candidate not in body.sample.candidates or not hmac.compare_digest(
            revision, body.revision
        ):
            raise HTTPException(409, _CHANGED, headers=_NO_STORE)

        def check_current(current: RuntimeConfig) -> None:
            if not active_session(token):
                raise HTTPException(401, "请先登录。", headers=_NO_STORE)
            if current != saved:
                raise HTTPException(409, _CHANGED, headers=_NO_STORE)
            if not index.confirm_summary_recall(versions, can_show_summary):
                raise HTTPException(404, _MISSING, headers=_NO_STORE)

        async def save() -> None:
            update = await asyncio.to_thread(
                config.write_runtime,
                {"memory": {"query_default_limit": body.candidate}},
                check_current=check_current,
            )
            try:
                await apply_saved_runtime(config, bridge, update)
            finally:
                if on_change is not None:
                    on_change("recall_tuning")

        async with config.write_lock:
            try:
                current = await asyncio.to_thread(
                    index.confirm_summary_recall, versions, can_show_summary
                )
                if not current:
                    raise HTTPException(404, _MISSING, headers=_NO_STORE)
                await wait_for_cleanup(asyncio.create_task(save()))
            except HTTPException:
                raise
            except ConfigError:
                raise HTTPException(422, "已保存的运行设置无效。", headers=_NO_STORE) from None
            except (sqlite3.Error, OSError):
                raise HTTPException(503, "暂时无法保存检索参数。", headers=_NO_STORE) from None
        response.headers.update(_NO_STORE)
        return {
            "ok": True,
            "saved": body.candidate,
            "restart_required": body.candidate != config.runtime.memory.query_default_limit,
        }
