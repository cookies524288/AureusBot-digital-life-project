"""心跳：在真实回复前取表达参考，后台增量补建派生索引（D101）。

查询语句和选择器协议移植自 MaiBot 1.3.15 的 maisaka_expression_selector.py
（GPL-3.0，见 THIRD_PARTY.md）；器官接线、权限与失效使用 Aureus 的实现。
"""

import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from contextvars import copy_context
from dataclasses import dataclass
from math import sumprod
from typing import Literal
from uuid import uuid4

from aureus.body import EnergyTier
from aureus.common import LanguageConfig
from aureus.heartbeat.planning import Plan, first_json_object
from aureus.heartbeat.round_trace import CURRENT_TRACE
from aureus.memory import ExpressionVectorIndex, LanguageStore
from aureus.memory.expression_index import (
    EXPRESSION_BACKFILL_BATCH,
    ExpressionIndexBuild,
    ExpressionIndexConflictError,
)
from aureus.memory.expression_ranking import (
    MIN_INDEXED_EXPRESSIONS,
    Vector,
    distinct_expressions,
    embedding_text,
    fingerprint,
    format_vector_expressions,
    rank_expressions,
    usage_labels,
)
from aureus.memory.language_matching import LanguageEntry, expression_usage
from aureus.organs import (
    LOCAL_EXPRESSION_EMBEDDING,
    CallPurpose,
    ModelPreference,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    RerankRequest,
    RerankResponse,
)
from aureus.safety import CallRejectedError

logger = logging.getLogger(__name__)
_MAX_SELECTED_EXPRESSIONS = 5
EXPRESSION_MAINTENANCE_BATCH = 25


@dataclass
class ExpressionBackfillRun:
    """本次人工操作；只有原登录可查结果，写入数来自已提交的批次。"""

    id: str
    owner: str
    space: str
    state: Literal["running", "writing", "written", "unchanged", "failed", "cancelled"] = "running"
    written: int = 0


def _query_text(plan: Plan | None) -> str:
    if plan is None:
        return ""
    parts = []
    if plan.expression_intent_lines:
        parts.append("表达选择意图：\n" + "\n".join(plan.expression_intent_lines))
    if plan.monologue:
        parts.append(f"本次回复的内心独白：\n{plan.monologue}")
    elif plan.reason:
        parts.append(f"Planner 推理：\n{plan.reason}")
    return " ".join("\n\n".join(parts).split())


def _select_from_reranked(
    scored: Sequence[tuple[LanguageEntry, float]],
    vectors_by_key: dict[str, Vector],
    *,
    min_score: float,
    max_similarity: float,
    limit: int = _MAX_SELECTED_EXPRESSIONS,
) -> tuple[list[LanguageEntry], int]:
    """按分数阈值与轻量向量余弦去重直接从重排序结果中选出 0–5 条（D336）。"""
    chosen: list[LanguageEntry] = []
    chosen_vectors: list[Vector] = []
    dedup_skipped = 0
    for entry, score in scored:
        if score < min_score:
            continue
        vec = vectors_by_key.get(entry.entry_key)
        if vec is not None and any(
            sumprod(vec, prior) > max_similarity for prior in chosen_vectors
        ):
            dedup_skipped += 1
            continue
        chosen.append(entry)
        if vec is not None:
            chosen_vectors.append(vec)
        if len(chosen) >= limit:
            break
    return chosen, dedup_skipped


class ExpressionRecall:
    """每次回复重读实时候选；后台缺项补建不阻塞第一次普通回复。"""

    def __init__(
        self,
        language: LanguageStore,
        index: ExpressionVectorIndex,
        config: LanguageConfig,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
    ) -> None:
        self._language, self._index, self._config, self._call = language, index, config, call
        self.space: str | None = None
        self.has_reranker = False
        self._missing_reranker_logged = False
        self._backfill: asyncio.Task[None] | None = None
        self._maintenance: asyncio.Task[None] | None = None
        self._auto_building = False
        self._auto_build: ExpressionIndexBuild | None = None
        self._scope_provider: Callable[[], frozenset[str]] | None = None
        self.maintenance_run: ExpressionBackfillRun | None = None

    async def close(self) -> None:
        """关闭运行时，取消尚未提交的补建；已进入事务则等待实际结果。"""
        if self._backfill is not None:
            self._backfill.cancel()
            with suppress(asyncio.CancelledError):
                await self._backfill
        if self._maintenance is not None:
            if self.maintenance_run is not None and self.maintenance_run.state == "running":
                self.cancel_maintenance(self.maintenance_run)
            with suppress(asyncio.CancelledError):
                await self._maintenance
        await self._cancel_auto_build()

    def _candidates(self, scope: str | None, avoid: tuple[str, ...]) -> list[LanguageEntry]:
        return distinct_expressions(self._language.expression_candidates(scope), avoid)

    async def reference(
        self,
        plan: Plan | None,
        scope: str | None,
        *,
        recheck: Callable[[], Awaitable[None]] | None = None,
        selected_keys: list[str] | None = None,
        selected_entries: list[LanguageEntry] | None = None,
        local_groups: dict[LanguageEntry, str] | None = None,
        context_hint: str = "",
        energy_tier: EnergyTier | None = None,
        model_preference: ModelPreference = ModelPreference.PREFERRED,
    ) -> str | None:
        """无可用向量结果时返回 None，调用方继续使用原有普通表达。"""
        space = self.space
        if space is None:
            return None
        avoid = plan.expression_avoid if plan is not None else ()
        query = _query_text(plan)
        if context_hint.strip():
            query = " ".join((query + " 内心独白：" + context_hint).split())
        try:
            entries = await asyncio.to_thread(self._candidates, scope, avoid)
            indexed = await asyncio.to_thread(self._index.indexed, space, entries) if query else []
            if self.space != space:
                return None
            if len(indexed) < MIN_INDEXED_EXPRESSIONS:
                # Use already indexed situations for ordinary recall without embedding the query.
                if local_groups is not None and self._config.expression_clusters_enabled:
                    labels = usage_labels(indexed)
                    local_groups.update(
                        (item.entry, labels[expression_usage(item.entry)]) for item in indexed
                    )
                return None
            if recheck is not None:
                await recheck()
            (vector,) = await self._embed(space, (query,))
            if not vector or self.space != space:
                return None
            if any(len(item.vector) != len(vector) for item in indexed):
                await asyncio.to_thread(self._index.discard_incompatible, space, len(vector))
                return None
            rerank_enabled = self._config.expression_rerank_enabled
            use_reranker = rerank_enabled and self.has_reranker
            vector_limit = self._config.expression_vector_candidates
            pool_size = self._config.expression_rerank_pool_size if use_reranker else vector_limit
            vectors_by_key = {item.entry.entry_key: item.vector for item in indexed}
            usage_draws: dict[str, LanguageEntry] | None = (
                {} if self._config.expression_clusters_enabled else None
            )
            ordered = await asyncio.to_thread(
                rank_expressions,
                indexed,
                vector,
                pool_size,
                rerank_pool=use_reranker,
                usage_draws=usage_draws,
            )
            current = {entry.entry_key: fingerprint(entry) for entry in entries}
            if (
                self.space != space
                or sum(
                    current.get(item.entry.entry_key) == fingerprint(item.entry) for item in indexed
                )
                < MIN_INDEXED_EXPRESSIONS
            ):
                return None
            eligible = [
                entry for entry in ordered if current.get(entry.entry_key) == fingerprint(entry)
            ]
            if not eligible:
                return ""
            if recheck is not None:
                await recheck()
            eligible = await asyncio.to_thread(self._language.current_expressions, eligible)
            if self.space != space:
                return None
            if not eligible:
                return ""
            reranked_scored: list[tuple[LanguageEntry, float]] | None = None
            if use_reranker:
                try:
                    reranked_scored = await self._rerank(query, eligible, model_preference)
                except (CallRejectedError, OrganCallError, ValueError) as error:
                    logger.warning(
                        "表达重排序未采用（%s：%s），使用原向量候选", type(error).__name__, error
                    )
                    # MMR 的排列依赖候选上限。不同上限可能产生不同的前缀（D293）。
                    if vector_limit != pool_size:
                        ordered = await asyncio.to_thread(
                            rank_expressions, indexed, vector, vector_limit, usage_draws=usage_draws
                        )
                    eligible = ordered
                if recheck is not None:
                    await recheck()
                current_entries = await asyncio.to_thread(
                    self._language.current_expressions, eligible
                )
                if self.space != space:
                    return None
                if reranked_scored is not None:
                    current_keys = {entry.entry_key for entry in current_entries}
                    reranked_scored = [
                        (entry, score)
                        for entry, score in reranked_scored
                        if entry.entry_key in current_keys
                    ]
                else:
                    eligible = current_entries
            elif rerank_enabled and not self._missing_reranker_logged:
                logger.warning("表达重排序器官未配置，使用原向量候选")
                self._missing_reranker_logged = True
            if reranked_scored is not None:
                if not reranked_scored:
                    return ""
                if not self._config.expression_selector_enabled:
                    chosen, dedup_skipped = _select_from_reranked(
                        reranked_scored,
                        vectors_by_key,
                        min_score=self._config.expression_rerank_min_score,
                        max_similarity=self._config.expression_rerank_dedup_similarity,
                    )
                    logger.info(
                        "表达重排序直选：候选=%d，最高分=%.4f，阈值=%.4f，去重跳过=%d，入选=%d",
                        len(reranked_scored),
                        max(score for _, score in reranked_scored),
                        self._config.expression_rerank_min_score,
                        dedup_skipped,
                        len(chosen),
                    )
                else:
                    chosen = await self._select(query, [entry for entry, _ in reranked_scored])
            else:
                if not eligible:
                    return ""
                chosen = await self._select(query, eligible)
            valid = await asyncio.to_thread(self._language.current_expressions, chosen)
            if self.space != space:
                return None
            # 选择为空时返回空字符串，本轮不注入表达块；None 只表示向量路线不可用。
            reference = format_vector_expressions(valid)
            if reference and selected_keys is not None:
                selected_keys.extend(entry.entry_key for entry in valid)
            if reference and selected_entries is not None:
                selected_entries.extend(valid)
            return reference
        except (CallRejectedError, OrganCallError, ValueError, sqlite3.Error) as error:
            logger.warning("表达向量查询未采用（%s），使用普通候选", type(error).__name__)
            return None

    def backfill(self, scope: str | None) -> None:
        """只启动一个补建任务，在对应回复调用之后处理当前合规材料。"""
        if self.space is not None and not self.build_busy:
            context = copy_context()
            context.run(CURRENT_TRACE.set, None)
            self._backfill = asyncio.create_task(
                self._build(self.space, scope), name="aureus-expression-index", context=context
            )

    @property
    def build_busy(self) -> bool:
        """当前运行时仍有向量构建任务在途，或后台自动构建正在写这一批。"""
        return (
            self._auto_build is not None
            or self._auto_building
            or any(
                task is not None and not task.done() for task in (self._backfill, self._maintenance)
            )
        )

    @property
    def _other_build_busy(self) -> bool:
        """自动构建自身之外，是否还有按需或人工补建在途。"""
        return any(
            task is not None and not task.done() for task in (self._backfill, self._maintenance)
        )

    def start_maintenance(
        self,
        owner: str,
        space: str,
        scopes: frozenset[str],
        allows: Callable[[], Awaitable[bool]],
    ) -> ExpressionBackfillRun | None:
        """复用当前本地路线和写入器，在原授权内补建一小批缺项。"""
        if self.space != space or self.build_busy:
            return None
        run = ExpressionBackfillRun(uuid4().hex, owner, space)
        self.maintenance_run = run
        self._maintenance = asyncio.create_task(
            self._maintain(run, scopes, allows), name="aureus-expression-maintenance"
        )
        return run

    def cancel_maintenance(self, run: ExpressionBackfillRun) -> bool:
        """提交前可取消；已交给 SQLite 的事务不报告成已取消。"""
        if run is not self.maintenance_run or run.state != "running" or self._maintenance is None:
            return False
        run.state = "cancelled"
        self._maintenance.cancel()
        return True

    async def _maintain(
        self,
        run: ExpressionBackfillRun,
        scopes: frozenset[str],
        allows: Callable[[], Awaitable[bool]],
    ) -> None:
        try:
            entries = await asyncio.to_thread(self._index.candidates, self._language, scopes)
            missing = await asyncio.to_thread(self._index.missing, run.space, entries)
            batch = missing[:EXPRESSION_MAINTENANCE_BATCH]
            if not await allows() or run.state != "running" or self.space != run.space:
                run.state = "cancelled"
                return
            if not batch:
                run.state = "unchanged"
                return
            vectors = await self._embed(
                run.space, tuple(map(embedding_text, batch)), purpose=CallPurpose.OPTIONAL
            )
            current = {
                entry.entry_key: fingerprint(entry)
                for entry in await asyncio.to_thread(self._index.candidates, self._language, scopes)
            }
            if not await allows() or run.state != "running" or self.space != run.space:
                run.state = "cancelled"
                return
            valid = [
                (entry, vector)
                for entry, vector in zip(batch, vectors, strict=True)
                if current.get(entry.entry_key) == fingerprint(entry)
            ]
            if not valid:
                run.state = "unchanged"
                return
            retained, retained_vectors = zip(*valid, strict=True)
            run.state = "writing"
            await asyncio.to_thread(self._index.publish, run.space, retained, retained_vectors)
            run.written = len(retained)
            run.state = "written"
        except asyncio.CancelledError:
            run.state = "cancelled"
            raise
        except Exception as error:
            if run.state != "cancelled":
                run.state = "failed"
                logger.warning("人工表达向量补建失败（%s）", type(error).__name__)

    async def build_authorized_batch(self, limit: int) -> tuple[bool, bool]:
        """心跳自动构建：为全局语料补一批缺项（D125、D170）。

        Returns:
            （是否还有缺项，本批是否写入过）。按需补建或人工维护在途时让出这一轮。
        """
        space = self.space
        if space is None:
            await self._cancel_auto_build()
            return False, False
        if self._auto_building or self._other_build_busy:
            return True, False
        self._auto_building = True
        try:
            if self._auto_build is not None and self._auto_build.space != space:
                await self._cancel_auto_build()
            entries = await asyncio.to_thread(self._candidates, None, ())
            if self._auto_build is None:
                self._auto_build = await asyncio.to_thread(self._index.begin_rebuild, space)
            build = self._auto_build
            missing = await asyncio.to_thread(self._index.missing, space, entries, build)
            batch = missing[:limit]
            if not batch:
                return False, await self._commit_auto_build()
            valid = {entry.entry_key: fingerprint(entry) for entry in entries}
            batch = [entry for entry in batch if valid.get(entry.entry_key) == fingerprint(entry)]
            if not batch:
                return True, False
            vectors = await self._embed(
                space,
                tuple(map(embedding_text, batch)),
                purpose=CallPurpose.OPTIONAL,
            )
            current_marks = await self._authorized_fingerprints()
            retained = [
                (entry, vector)
                for entry, vector in zip(batch, vectors, strict=True)
                if current_marks.get(entry.entry_key) == fingerprint(entry)
            ]
            if not retained or self.space != space:
                if self.space != space:
                    await self._cancel_auto_build()
                    return False, False
                return True, False
            retained_entries, retained_vectors = zip(*retained, strict=True)
            await asyncio.to_thread(build.stage, retained_entries, retained_vectors)
            more = len(missing) > len(batch) or len(retained) < len(batch)
            if more:
                return True, True
            return False, await self._commit_auto_build()
        except asyncio.CancelledError:
            await self._cancel_auto_build()
            raise
        except ExpressionIndexConflictError as error:
            await self._cancel_auto_build()
            logger.warning("表达向量自动补建冲突（%s），保留上一完整版本", type(error).__name__)
            return False, False
        except BaseException:
            await self._cancel_auto_build()
            raise
        finally:
            self._auto_building = False

    async def _commit_auto_build(self) -> bool:
        build = self._auto_build
        if build is None:
            return False
        committed = await asyncio.to_thread(build.commit)
        self._auto_build = None
        return committed

    async def _cancel_auto_build(self) -> None:
        build, self._auto_build = self._auto_build, None
        if build is not None:
            await asyncio.to_thread(build.cancel)

    def set_scope_provider(self, provider: Callable[[], frozenset[str]]) -> None:
        """由心跳提供当前可见、已授权的来源范围（D125）。"""
        self._scope_provider = provider

    def authorized_scopes(self) -> frozenset[str]:
        """当前可供维护页面标记和授权展示的来源范围。

        心跳提供范围时以它为准；独立使用时退回语言库里的来源过滤器。
        """
        if self._scope_provider is not None:
            return self._scope_provider()
        pool = self._language.expression_pool()
        scopes = {scope for entry in pool for scope in entry.scope_keys}
        scopes.update(entry.learning_source for entry in pool if entry.learning_source)
        scopes.update(entry.restricted_scope for entry in pool if entry.restricted_scope)
        return frozenset(scope for scope in scopes if self._language.learning_source_allowed(scope))

    async def _authorized_fingerprints(self) -> dict[str, str]:
        entries = await asyncio.to_thread(self._candidates, None, ())
        return {entry.entry_key: fingerprint(entry) for entry in entries}

    async def _publish_missing(
        self,
        space: str,
        entries: Sequence[LanguageEntry],
        limit: int,
        *,
        purpose: CallPurpose,
        current: Callable[[], Awaitable[dict[str, str]]],
    ) -> tuple[bool, bool]:
        """嵌入并发布一批指纹仍有效的缺项；返回（是否还有缺项，本批是否写入）。"""
        missing = await asyncio.to_thread(self._index.missing, space, entries)
        batch = missing[:limit]
        if not batch:
            return False, False
        valid = {entry.entry_key: fingerprint(entry) for entry in entries}
        batch = [entry for entry in batch if valid.get(entry.entry_key) == fingerprint(entry)]
        if not batch:
            return True, False
        vectors = await self._embed(space, tuple(map(embedding_text, batch)), purpose=purpose)
        current_marks = await current()
        retained = [
            (entry, vector)
            for entry, vector in zip(batch, vectors, strict=True)
            if current_marks.get(entry.entry_key) == fingerprint(entry)
        ]
        if not retained or self.space != space:
            return True, False
        retained_entries, retained_vectors = zip(*retained, strict=True)
        await asyncio.to_thread(self._index.publish, space, retained_entries, retained_vectors)
        return len(retained) < len(missing), True

    async def _build(self, space: str, scope: str | None) -> None:
        try:
            entries = await asyncio.to_thread(self._candidates, scope, ())
            await self._publish_missing(
                space,
                entries,
                EXPRESSION_BACKFILL_BATCH,
                purpose=CallPurpose.USER_REPLY,
                current=lambda: self._current_fingerprints(scope, ()),
            )
        except (
            CallRejectedError,
            ExpressionIndexConflictError,
            OrganCallError,
            ValueError,
            sqlite3.Error,
        ) as error:
            logger.warning("表达向量补建未完成（%s），普通回复不受影响", type(error).__name__)

    async def _current_fingerprints(
        self, scope: str | None, avoid: tuple[str, ...]
    ) -> dict[str, str]:
        return {
            entry.entry_key: fingerprint(entry)
            for entry in await asyncio.to_thread(self._candidates, scope, avoid)
        }

    async def _embed(
        self, space: str, inputs: tuple[str, ...], *, purpose: CallPurpose = CallPurpose.USER_REPLY
    ) -> tuple[tuple[float, ...], ...]:
        response = await self._call(
            OrganRequest(
                LOCAL_EXPRESSION_EMBEDDING,
                "",
                purpose=purpose,
                embedding_inputs=inputs,
                embedding_space=space,
            )
        )
        if response.metadata.get("embedding_space") != space or len(response.embeddings) != len(
            inputs
        ):
            raise ValueError("表达嵌入返回的空间或数量不符。")
        return response.embeddings

    async def _rerank(
        self, query: str, candidates: Sequence[LanguageEntry], preference: ModelPreference
    ) -> list[tuple[LanguageEntry, float]]:
        request = RerankRequest(
            query,
            tuple(map(embedding_text, candidates)),
            min(len(candidates), self._config.expression_rerank_top_k),
            preference=preference,
        )
        response = await self._call(request.to_organ_request())
        ranking = RerankResponse.from_organ_response(response)
        return [(candidates[result.index], result.score) for result in ranking.scores]

    async def _select(self, query: str, ordered: Sequence[LanguageEntry]) -> list[LanguageEntry]:
        """按 MaiBot 协议让快速模型挑 0–5 条。

        没有配置 fast_model、安全网关拒绝或调用失败时退回向量前 5 条；
        与 MaiBot 的整池注入有意不同，避免把 40–50 条候选塞进提示词（D119）。
        """
        organ = self._config.expression_selector_organ
        candidates = "\n".join(
            f"{number}: 情景={entry.detail} | 风格={entry.text}"
            for number, entry in enumerate(ordered, 1)
        )
        prompt = (
            "你只负责根据下方参考，为这一次可见回复挑选最合适的表达方式。\n"
            f"请只从下面候选中选择 0 到 {_MAX_SELECTED_EXPRESSIONS} 条最适合当前语境的表达方式。\n"
            "优先考虑自然、贴合上下文、不生硬、不模板化。\n"
            "如果没有明显合适的，就返回空数组。\n"
            '严格只输出 JSON，对象格式为 {"selected_ids":[1,2]}。\n\n'
            f"匹配依据：\n{query}\n\n候选表达方式：\n{candidates}"
        )
        try:
            response = await self._call(
                OrganRequest(
                    organ,
                    prompt,
                    context={"task": "expression_selection"},
                    purpose=CallPurpose.USER_REPLY,
                )
            )
        except (CallRejectedError, OrganCallError, ValueError):
            return list(ordered[:_MAX_SELECTED_EXPRESSIONS])
        values = (first_json_object(response.suggestion) or {}).get("selected_ids")
        if not isinstance(values, list):
            return []
        ids = dict.fromkeys(
            value for value in values if type(value) is int and 1 <= value <= len(ordered)
        )
        return [ordered[value - 1] for value in list(ids)[:_MAX_SELECTED_EXPRESSIONS]]
