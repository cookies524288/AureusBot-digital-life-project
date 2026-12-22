"""Retrieve and rank candidate memories before dispatch and adoption checks."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import replace

from aureus.common import MemoryConfig
from aureus.heartbeat import conversation_identity, speaker_recall
from aureus.heartbeat.conversation_deps import ConversationCapabilities, OrganCall
from aureus.heartbeat.recall import impression_keywords
from aureus.memory import MemoryHit, MemoryIndex
from aureus.organs import CallPurpose, OrganCallError, OrganRequest, RerankRequest, RerankResponse
from aureus.people import PeopleDirectory
from aureus.safety import CallRejectedError
from aureus.timeline import TimelineRecord

logger = logging.getLogger(__name__)


class ConversationMemorySearch:
    """Share live embedding and ranking capabilities across search and indexing."""

    def __init__(
        self,
        *,
        memory: MemoryIndex | None,
        memory_config: MemoryConfig,
        people: PeopleDirectory | None,
        capabilities: ConversationCapabilities,
        call: OrganCall,
        can_recall_profiles: Callable[[], bool],
    ) -> None:
        self._memory = memory
        self._memory_config = memory_config
        self._people = people
        self._capabilities = capabilities
        self._call = call
        self._can_recall_profiles = can_recall_profiles

    def _named_profiles(self, words: tuple[str, ...]) -> list[MemoryHit]:
        """Look up topic names without treating the subjects as speakers."""
        if self._people is None or self._memory is None:
            return []
        names = self._people.profile_recall.unique_profile_names(words)
        return self._memory.search_named_profiles(names)[
            : self._memory_config.heuristic_profile_max_results
        ]

    async def search_memory(
        self,
        words: tuple[str, ...],
        limit: int,
        history_ids: tuple[int, ...],
        person_id: int | None,
        newest: str,
        summary_scope: tuple[str, str] | None,
        legacy_user_extractions: bool,
        *,
        fact_only: bool | None = None,
        semantic: bool = True,
        query: str | None = None,
        named_profiles: bool = False,
        questions: Sequence[TimelineRecord] = (),
    ) -> list[MemoryHit] | None:
        """Return bounded candidates, distinguishing failure from an empty result."""
        if self._memory is None:
            return None
        try:
            person_keys = None
            # D373 widens the unsorted pool before applying retention and the round cap.
            pool_size = limit * 3
            personal = []
            if questions and self._people is not None:
                personal = await asyncio.to_thread(
                    speaker_recall.candidate_facts,
                    questions,
                    self._people,
                    self._memory,
                    history_ids,
                    pool_size,
                    summary_scope,
                )
            if questions and (not words or not self._memory_config.heuristic_recall_enabled):
                return await asyncio.to_thread(
                    self._memory.fuse_recall,
                    speaker_recall.merge_candidates(personal, []),
                    [],
                    [],
                    limit,
                )
            if conversation_identity._self_recall(newest):
                if person_id is None or self._people is None:
                    return []
                person_keys = await asyncio.to_thread(self._people.memory_person_keys, person_id)
                words = speaker_recall.personal_terms(words)
            names = (
                words
                if named_profiles
                and person_keys is None
                and not fact_only
                and self._can_recall_profiles()
                else ()
            )
            literal = (
                tuple(dict.fromkeys((*words, *impression_keywords(query)))) if query else words
            )
            sparse_search = asyncio.to_thread(
                self._memory.search,
                literal,
                history_ids,
                pool_size,
                apply_retention=False,
                person_key=person_keys,
                include_user_extractions=legacy_user_extractions,
                summary_scope=summary_scope,
                fact_only=fact_only,
            )
            if query is not None:
                words = (*words, query)
            sparse, vector, graph = await asyncio.gather(
                sparse_search,
                self._vector_recall(
                    (query,) if query else words,
                    pool_size,
                    fact_only,
                    summary_scope,
                    legacy_user_extractions,
                    person_keys,
                    enabled=semantic,
                ),
                self._graph_recall(
                    words,
                    pool_size,
                    fact_only,
                    summary_scope,
                    person_keys,
                ),
            )
            if person_keys is not None and person_id is not None:
                # Carry the identity constraint across fusion, prefetch and navigation.
                for pool in (sparse, vector, graph):
                    pool[:] = [replace(hit, first_person=(person_id, person_keys)) for hit in pool]
            if names:
                sparse.extend(await asyncio.to_thread(self._named_profiles, names))
            if personal:
                sparse = speaker_recall.merge_candidates(personal, sparse)
            rerank = (
                semantic
                and self._capabilities.has_memory_reranker
                and self._memory_config.rerank_enabled
            )
            if rerank:
                candidates = await asyncio.to_thread(
                    self._memory.fuse_recall,
                    sparse,
                    vector,
                    graph,
                    pool_size,
                    apply_retention=False,
                )
                if len(candidates) > 1:
                    ranked = await self._rerank_knowledge(query or " ".join(words), candidates)
                    if ranked is not None:
                        return (await asyncio.to_thread(self._memory.rank_recalled, ranked))[:limit]
            return await asyncio.to_thread(self._memory.fuse_recall, sparse, vector, graph, limit)
        except Exception as error:
            logger.warning("记忆检索失败，原因类型：%s", type(error).__name__)
            return None

    async def _rerank_knowledge(self, query: str, hits: list[MemoryHit]) -> list[MemoryHit] | None:
        """Rerank fused candidates and preserve their order on optional call failure."""
        if not query.strip():
            return None
        try:
            request = RerankRequest(query, tuple(hit.text for hit in hits), len(hits))
            response = RerankResponse.from_organ_response(
                await self._call(request.to_organ_request())
            )
            indices = tuple(score.index for score in response.scores)
            if len(set(indices)) != len(indices) or any(
                not 0 <= index < len(hits) for index in indices
            ):
                raise ValueError("记忆精排返回不合法的条目位置")
        except (CallRejectedError, OrganCallError, ValueError) as error:
            logger.warning("记忆精排未完成，原因类型：%s", type(error).__name__)
            return None
        selected = set(indices)
        return [
            *(hits[index] for index in indices),
            *(hit for index, hit in enumerate(hits) if index not in selected),
        ]

    async def _graph_recall(
        self,
        words: tuple[str, ...],
        limit: int,
        fact_only: bool | None,
        summary_scope: tuple[str, str] | None,
        person_keys: tuple[str, ...] | None,
    ) -> list[MemoryHit]:
        if (
            self._memory is None
            or fact_only
            or person_keys is not None
            or not self._memory_config.graph_recall_enabled
        ):
            return []
        try:
            return await asyncio.to_thread(
                self._memory.search_graph_recall,
                words,
                limit,
                summary_scope=summary_scope,
            )
        except sqlite3.Error as error:
            logger.warning("关系图召回失败，原因类型：%s", type(error).__name__)
            return []

    async def _embed_knowledge(
        self,
        space: str,
        inputs: tuple[str, ...],
    ) -> tuple[tuple[float, ...], ...]:
        response = await self._call(
            OrganRequest(
                "text_embedding",
                "",
                purpose=CallPurpose.OPTIONAL,
                embedding_space=space,
                embedding_inputs=inputs,
            )
        )
        if response.metadata.get("embedding_space") != space or len(response.embeddings) != len(
            inputs
        ):
            raise ValueError("知识嵌入返回的空间或数量不符")
        return response.embeddings

    async def build_knowledge_batch(self, limit: int | None = None) -> tuple[bool, bool]:
        """Build one background batch for the currently selected embedding space."""
        index, space = self._memory, self._capabilities.knowledge_space
        if index is None or space is None:
            return False, False
        missing = await asyncio.to_thread(index.knowledge_missing, space)
        size = self._memory_config.knowledge_vector_backfill_batch
        if limit is not None:
            size = min(size, limit)
        batch = missing[:size]
        if not batch:
            return False, False
        vectors = await self._embed_knowledge(space, tuple(item.memory.text for item in batch))
        if self._capabilities.knowledge_space != space:
            return False, False
        await index.publish_knowledge_vectors(space, batch, vectors)
        return len(missing) > size, True

    async def _vector_recall(
        self,
        words: tuple[str, ...],
        limit: int,
        fact_only: bool | None,
        summary_scope: tuple[str, str] | None,
        legacy_user_extractions: bool,
        person_keys: tuple[str, ...] | None,
        *,
        enabled: bool = True,
    ) -> list[MemoryHit]:
        index, space = self._memory, self._capabilities.knowledge_space
        if (
            not enabled
            or index is None
            or space is None
            or not words
            or not self._memory_config.knowledge_vector_enabled
        ):
            return []
        try:
            (query,) = await self._embed_knowledge(space, (" ".join(words),))
            if self._capabilities.knowledge_space != space:
                return []
            return await asyncio.to_thread(
                index.search_knowledge_vectors,
                space,
                query,
                limit,
                summary_scope=summary_scope,
                fact_only=fact_only,
                include_user_extractions=legacy_user_extractions,
                person_keys=person_keys,
            )
        except (CallRejectedError, OrganCallError, ValueError, sqlite3.Error) as error:
            logger.warning("知识向量召回失败，原因类型：%s", type(error).__name__)
            return []
