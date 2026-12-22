"""对话所需的记忆预取、核验与表达召回。"""

import asyncio
import logging
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import tzinfo

from aureus.common import Clock, LanguageConfig, MemoryConfig, PeopleConfig
from aureus.heartbeat import conversation_identity, speaker_recall
from aureus.heartbeat.conversation_context import ConversationContext
from aureus.heartbeat.conversation_deps import ConversationCapabilities, OrganCall
from aureus.heartbeat.conversation_feedback import ConversationFeedback
from aureus.heartbeat.conversation_recall_status import RecallStatus
from aureus.heartbeat.conversation_round import (
    _PREFETCH_PROFILE_LIMIT,
    _DelegatedRecall,
    _Heard,
    _ReplyJob,
    _RoundRecall,
    _SummaryRecallChangedError,
)
from aureus.heartbeat.heuristic_recall import (
    HeuristicRecallPayload,
    HeuristicRecallPrefetch,
    HeuristicRecallResult,
    PersonProfileSummary,
    PrefetchKey,
    format_brief_profiles,
    format_heuristic_recall,
)
from aureus.heartbeat.inbox_projection import record_source_kind
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.language_runner import speaker_key
from aureus.heartbeat.memory_summary_source import summary_scope_for
from aureus.heartbeat.planner_continuation import (
    PlannerContinuation,
    RecallEvidence,
    visible_memory_keys,
)
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.pseudo_cli_context import DispatchStatus, PrepareContext
from aureus.heartbeat.recall import MAX_RECALL_CHARS, heuristic_keywords, impression_keywords
from aureus.heartbeat.session_notes import SessionSettingsStore
from aureus.memory import MemoryHit, MemoryIndex
from aureus.memory.language_matching import LanguageEntry
from aureus.organs import (
    CallPurpose,
    OrganCallCancelled,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    RerankRequest,
    RerankResponse,
)
from aureus.people import PeopleDirectory, Person, PersonRecallGroup
from aureus.safety import CallRejectedError
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope

logger = logging.getLogger(__name__)


class ConversationRecall:
    """对话所需的记忆预取、核验与表达召回。"""

    def __init__(
        self,
        *,
        call: OrganCall,
        clock: Clock,
        language_config: LanguageConfig,
        memory: MemoryIndex | None,
        memory_config: MemoryConfig,
        people: PeopleDirectory | None,
        people_config: PeopleConfig,
        session_settings: SessionSettingsStore | None,
        heuristic_prefetch: HeuristicRecallPrefetch,
        context: ConversationContext,
        feedback: ConversationFeedback,
        capabilities: ConversationCapabilities,
    ) -> None:
        self._call = call
        self._clock = clock
        self._language_config = language_config
        self._memory = memory
        self._memory_config = memory_config
        self._people = people
        self._people_config = people_config
        self._session_settings = session_settings
        self.heuristic_prefetch = heuristic_prefetch
        self._context = context
        self._feedback = feedback
        self._capabilities = capabilities
        self.status = RecallStatus()

    def describe_recall(self) -> str:
        """Render the in-memory foreground status without reading any source records."""
        return f"记忆召回：{self.status.describe()}。"

    def begin_turn(self) -> None:
        """Clear previous counts before any new turn can be interrupted."""
        self.status = RecallStatus(phase="本轮尚未发出规划请求")
        if self._memory is None:
            self.status.automatic = "未连接记忆索引"
        elif not self._memory_config.enabled:
            self.status.automatic = "记忆索引已关闭"
        elif not self._memory_config.recall_enabled:
            self.status.automatic = "回复记忆检索已关闭"
        elif not self._memory_config.heuristic_recall_enabled:
            self.status.automatic = "自动召回已关闭"

    @property
    def natural_recall_chars(self) -> int:
        """D401 gives recalled material its own budget, separate from working context."""
        return min(MAX_RECALL_CHARS, self._memory_config.max_recall_chars)

    async def plan_material(
        self, job: _ReplyJob, recall: _RoundRecall, timezone: tzinfo | None
    ) -> tuple[str, Sequence[MemoryHit]]:
        """格式化规划首屏，返回通过事实复核与字符预算的记忆。"""
        if (heuristic := recall.heuristic) is None:
            return "", ()
        try:
            facts = await self._verified_memory(job.summary_scope, heuristic.facts)
        except Exception as error:
            logger.warning("启发式事实复核失败，原因类型：%s", type(error).__name__)
            facts = ()
        # A revoked paragraph selected for display must cancel this round at
        # _require_current_recall. Only discard stale profile suggestions here.
        current = await self._verified_profiles(heuristic.memories)
        words = heuristic.words
        if job.recall_key and speaker_recall.mixed_questions(job.messages, job.recall_key):
            words = speaker_recall.shared_terms(job.messages, job.recall_key) or ("按发言者检索",)
        text, memories, shown_facts = format_heuristic_recall(
            words,
            HeuristicRecallPayload(tuple(current), (), tuple(facts)),
            timezone,
            self.natural_recall_chars,
        )
        recall.automatic = (words, memories) if memories else None
        status = self.status
        status.candidates = len(heuristic.memories) + len(heuristic.facts) + len(heuristic.profiles)
        status.eligible = len(current) + len(facts)
        status.automatic_failed = heuristic.lookup == "failed"
        if heuristic.lookup == "completed":
            status.automatic = "自动召回没有匹配"
        return text, (*memories, *shown_facts)

    async def brief_profiles(self, job: _ReplyJob, recall: _RoundRecall, used: int) -> str:
        """Recheck the original speakers and keep their briefs when the page changes."""
        key, heuristic = job.recall_key, recall.heuristic
        self.status.eligible_profiles = 0
        if not (heuristic and heuristic.profiles and key):
            return ""
        profiles = await self._verified_briefs(key, heuristic.profiles)
        self.status.eligible_profiles = len(profiles)
        block, shown = format_brief_profiles(
            profiles, self.natural_recall_chars - used - (2 if used else 0)
        )
        if shown:
            batch = RecallEvidence(job.session_scope, job.summary_scope, (), (key, shown))
            if batch not in recall.retained:
                recall.retained = (*recall.retained, batch)
        return block

    async def call_with_recall(
        self,
        request: OrganRequest,
        call: OrganCall,
        natural: set[str],
        remembered: set[str] | None,
        *,
        status: RecallStatus | None = None,
        clipped: set[str] | None = None,
        prepare_context: PrepareContext | None = None,
        on_dispatch: Callable[[], None] | None = None,
    ) -> OrganResponse:
        """按真实规划请求记账，工具预览与分页只计露出正文的来源。"""
        visible = visible_memory_keys(request)
        shown = natural.union(visible).difference(remembered) if remembered is not None else set()
        publish = prepare_context(request) if prepare_context else None
        outcome: DispatchStatus = "failed"
        sent = False
        try:
            response = await call(request)
            sent = True
            outcome = "completed"
            return response
        except (OrganCallCancelled, OrganCallError) as error:
            sent = bool(error.attempts)
            if isinstance(error, OrganCallCancelled):
                outcome = "cancelled"
            raise
        except CallRejectedError as rejection:
            sent = rejection.sent
            raise
        finally:
            if sent and on_dispatch is not None:
                on_dispatch()
            if sent and publish is not None:
                publish(outcome)
            if status is not None:
                status.phase = "" if sent else "规划请求未发出"
                status.query_visible = len(visible) if sent else 0
                status.query_pending = False
                status.previewed = bool(clipped and clipped.difference(visible))
            if (
                sent
                and shown
                and remembered is not None
                and self._memory is not None
                and self._memory_config.reinforcement_enabled
            ):
                await self._memory.reinforce_recall(shown)
                remembered.update(shown)

    def prefetch_recall(self, batch: Sequence[_Heard]) -> None:
        """在入队时启动检索；调用方不等待 SQLite 或嵌入器。"""
        last = batch[-1]
        key = last.recall_key()
        profiles = self._can_recall_profiles()
        if not (profiles or self._can_recall()) or not self._route_allowed_for_recall(key):
            return
        target = last.perception
        summary_scope = summary_scope_for(
            target.channel,
            target.sender_id,
            target.trust,
            target.visibility,
            key[0].language_scope_key() if target.route else None,
        )
        legacy_user_extractions = (
            target.channel == "terminal"
            and last.is_user
            and target.visibility is VisibilityScope.USER_ONLY
        )

        async def load(
            words: tuple[str, ...], records: tuple[TimelineRecord, ...]
        ) -> HeuristicRecallPayload:
            impression = (
                await self.heuristic_prefetch.impression(
                    key,
                    records,
                    self._memory_config,
                    lambda: (
                        self._capabilities.has_fast_model
                        and self._capabilities.impression_allowed()
                        and self._route_allowed_for_recall(key)
                    ),
                    self._call,
                )
                if self._can_recall()
                and self._memory_config.heuristic_recall_enabled
                and not speaker_recall.mixed_questions(records, key)
                else None
            )
            return await self._load_heuristic(
                words,
                records,
                key,
                tuple(record.id for record in records if record_source_kind(record) == "timeline"),
                summary_scope,
                legacy_user_extractions,
                impression=impression,
            )

        self.heuristic_prefetch.start(
            key,
            [heard.record for heard in batch],
            load,
            with_profiles=profiles
            and any(
                heard.record.actor_type in (ActorType.PERSON, ActorType.USER) for heard in batch
            ),
            with_impression=(
                self._capabilities.has_fast_model
                and self._memory_config.heuristic_impression_enabled
                and self._capabilities.impression_allowed()
            ),
        )

    def _route_allowed_for_recall(self, key: PrefetchKey) -> bool:
        return key[0].kind == "local" or self._context._route_allowed(key[0])

    def _can_recall_profiles(self) -> bool:
        return bool(
            self._people is not None
            and self._people_config.history_in_reply_enabled
            and self._memory_config.heuristic_recall_enabled
            and self._memory_config.heuristic_profile_max_results
        )

    def _profile_summaries(
        self, records: Sequence[TimelineRecord], key: PrefetchKey
    ) -> tuple[PersonProfileSummary, ...]:
        if self._people is None:
            return ()
        summaries: list[PersonProfileSummary] = []
        seen: set[int] = set()
        route = key[0]
        if route.platform == "qq" and route.kind == "group" and len(records) > 1:
            accounts = set(self._people.user_accounts())
            records = sorted(
                records, key=lambda item: (route.platform, item.actor_id) not in accounts
            )
        for record in records:
            person_id = conversation_identity._person_id_of(record)
            proactive = conversation_identity._is_proactive_entry(record)
            account_id = conversation_identity._profile_account_of(record)
            if (
                (not proactive and record.actor_type not in (ActorType.PERSON, ActorType.USER))
                or not account_id
                or record.visibility is not key[1]
                or person_id is None
                or person_id in seen
                or record.metadata.get("channel") != key[0].platform
            ):
                continue
            try:
                result = self._profile_group_for_account(key[0], account_id)
            except Exception as error:
                logger.warning("启发式画像读取失败，原因类型：%s", type(error).__name__)
                continue
            if result is None:
                continue
            matches = (
                conversation_identity._profile_proactive_target(record, route, result[0])
                if proactive
                else conversation_identity._profile_speaker(record, route, result[0])
            )
            if not matches:
                continue
            person, group = result
            name = " ".join(person.name.split()).replace("【", "［").replace("】", "］")[:48]
            summary = PersonProfileSummary(
                person_id,
                account_id,
                name or "联系人",
                group.platforms,
                group.common.get("relationship_state", ""),
                self._memory_config.heuristic_profile_chars,
            )
            if not summary.text:
                continue
            summaries.append(summary)
            seen.update(group.person_ids)
            if len(summaries) >= min(
                _PREFETCH_PROFILE_LIMIT, self._memory_config.heuristic_profile_max_results
            ):
                break
        return tuple(summaries)

    def _profile_group_for_account(
        self, route: ConversationKey, account_id: str
    ) -> tuple[Person, PersonRecallGroup] | None:
        if self._people is None:
            return None
        return self._people.recall_group_for_account(
            route.platform,
            account_id,
            use_local_aliases=self._people_config.profile_alias_maintenance_in_reply_enabled,
            use_local_content=self._people_config.profile_content_maintenance_in_reply_enabled,
        )

    async def _verified_briefs(
        self, key: PrefetchKey, profiles: tuple[PersonProfileSummary, ...]
    ) -> tuple[PersonProfileSummary, ...]:
        if (
            not profiles
            or not self._can_recall_profiles()
            or not self._route_allowed_for_recall(key)
        ):
            return ()
        current = await asyncio.to_thread(self._current_profile_summaries, key, profiles)
        return current if self._route_allowed_for_recall(key) else ()

    def _current_profile_summaries(
        self, key: PrefetchKey, profiles: tuple[PersonProfileSummary, ...]
    ) -> tuple[PersonProfileSummary, ...]:
        """消费前复核已预取的账号和平台原件；绝不借机加入新材料。"""
        verified: list[PersonProfileSummary] = []
        seen: set[int] = set()
        for profile in profiles:
            if profile.person_id in seen:
                continue
            try:
                current = self._profile_group_for_account(key[0], profile.account_id)
            except sqlite3.Error as error:
                logger.warning("启发式画像归属复核失败，原因类型：%s", type(error).__name__)
                continue
            if current is None or current[0].id != profile.person_id:
                continue
            _, group = current
            summary = profile.current(group)
            if summary.text:
                seen.update(group.person_ids)
                verified.append(summary)
        return tuple(verified)

    async def _load_heuristic(
        self,
        words: tuple[str, ...],
        records: tuple[TimelineRecord, ...],
        key: PrefetchKey,
        exclude_ids: tuple[int, ...],
        summary_scope: tuple[str, str] | None,
        legacy_user_extractions: bool,
        *,
        impression: str | None = None,
    ) -> HeuristicRecallPayload:
        if not self._route_allowed_for_recall(key):
            return HeuristicRecallPayload()

        async def memory() -> HeuristicRecallPayload:
            questions = speaker_recall.mixed_questions(records, key)
            if (
                not (words or impression or questions)
                or not self._can_recall()
                or not (
                    self._memory_config.heuristic_recall_enabled
                    or questions
                    or conversation_identity._self_recall(records[-1].content)
                )
            ):
                return HeuristicRecallPayload()
            person_id = conversation_identity._person_id_of(records[-1])
            if (
                not questions
                and conversation_identity._self_recall(records[-1].content)
                and any(record.actor_id != records[-1].actor_id for record in records)
            ):
                return HeuristicRecallPayload()
            shared = speaker_recall.shared_terms(records, key) if questions else words
            hits = await self._search_memory(
                shared,
                self._memory_config.heuristic_max_results,
                exclude_ids,
                person_id,
                "" if questions else records[-1].content,
                summary_scope,
                legacy_user_extractions,
                fact_only=None,
                semantic=impression is not None and not questions,
                query=None if questions else impression,
                named_profiles=True,
                questions=questions,
            )
            return HeuristicRecallPayload.from_search(hits)

        async def profiles() -> tuple[PersonProfileSummary, ...]:
            return (
                await asyncio.to_thread(self._profile_summaries, records, key)
                if self._can_recall_profiles()
                else ()
            )

        payload, summaries = await asyncio.gather(memory(), profiles())
        return replace(payload, profiles=summaries)

    def _can_recall(self) -> bool:
        return (
            self._memory is not None
            and self._memory_config.enabled
            and self._memory_config.recall_enabled
        )

    def _can_recall_language(self) -> bool:
        return self._capabilities._language is not None and self._language_config.recall_enabled

    async def _jargon_reference(self, job: _ReplyJob, selected: list[LanguageEntry]) -> str:
        if self._capabilities._language is None or not self._can_recall_language():
            return ""
        texts = [
            record.content
            for record in reversed([*job.history, *job.messages])
            if record.actor_type in (ActorType.USER, ActorType.PERSON)
        ]
        try:
            return await asyncio.to_thread(
                self._capabilities._language.jargon_reference,
                texts,
                conversation_key=job.language_scope_key,
                selected_entries=selected,
            )
        except sqlite3.Error:
            logger.exception("读取黑话参考失败")
            return ""

    async def _expression_reference(
        self, job: _ReplyJob, plan: Plan, recall: _RoundRecall, selected_keys: list[str]
    ) -> str:
        if self._capabilities._language is None or not self._can_recall_language():
            return ""
        local_groups: dict[LanguageEntry, str] = {}
        if self._capabilities.expression_recall is not None:
            vector_reference = await self._capabilities.expression_recall.reference(
                plan,
                job.language_scope_key,
                recheck=lambda: self._require_current_recall(job, recall),
                selected_keys=selected_keys,
                selected_entries=recall.expressions,
                local_groups=local_groups,
                context_hint="\n".join(
                    entry.text
                    for entry in self._feedback._recent_monologues(plan, job.session_scope)
                ),
                energy_tier=job.strategy.effective_tier,
                model_preference=job.strategy.model_preference,
            )
            if vector_reference is not None:
                return vector_reference
        topic = "\n".join(record.content for record in job.messages)
        intent = " ".join((plan.monologue or plan.intent, *plan.expression_focus))
        try:
            return await asyncio.to_thread(
                self._capabilities._language.expression_reference,
                topic,
                intent,
                plan.expression_avoid,
                speaker_key(job.messages[-1]),
                clustered=self._language_config.expression_clusters_enabled,
                local_groups=local_groups,
                conversation_key=job.language_scope_key,
                selected_keys=selected_keys,
                selected_entries=recall.expressions,
            )
        except sqlite3.Error:
            logger.exception("读取习得表达参考失败")
            return ""

    async def _heuristic_for_plan(
        self, job: _ReplyJob, originals: Sequence[TimelineRecord]
    ) -> HeuristicRecallResult | None:
        if not originals:
            return None
        key = job.recall_key
        origins = tuple(sorted({(record.id, record_source_kind(record)) for record in originals}))
        ids = tuple(identifier for identifier, _ in origins)
        words = heuristic_keywords(originals)
        if key is not None:
            if not self._route_allowed_for_recall(key):
                self.heuristic_prefetch.cancel(key)
                return None
            started = self.heuristic_prefetch.has(key, ids, origins=origins)
            result = self.heuristic_prefetch.take_ready(key, ids) if started else None
            if result is None and started:
                if self.heuristic_prefetch.has(key, ids):
                    self.heuristic_prefetch.cancel(key)
                else:
                    return HeuristicRecallResult(
                        words, (), (), ids, self._clock.now(), lookup="failed"
                    )
            if result is None:
                self.heuristic_prefetch.cancel(key)
            if not self._route_allowed_for_recall(key):
                return None
            if result is not None:
                excluded = set(job.history_ids)
                memories = tuple(hit for hit in result.memories if hit.record_id not in excluded)
                facts = tuple(hit for hit in result.facts if hit.record_id not in excluded)
                return replace(result, memories=memories, facts=facts)
        if not words and not (
            key is not None
            and (self._can_recall_profiles() or speaker_recall.mixed_questions(originals, key))
        ):
            return None
        if key is None:
            if (
                not words
                or job.target_builder is not None
                or not self._can_recall()
                or not (
                    self._memory_config.heuristic_recall_enabled
                    or conversation_identity._self_recall(originals[-1].content)
                )
            ):
                return None
            hits = await self._retrieve(
                job,
                words,
                self._memory_config.heuristic_max_results,
                fact_only=None,
                semantic=False,
            )
            return HeuristicRecallPayload.from_search(hits).result(words, ids, self._clock.now())
        payload = await self._load_heuristic(
            words,
            tuple(originals),
            key,
            job.history_ids,
            job.summary_scope,
            job.legacy_user_extractions,
        )
        return payload.result(words, ids, self._clock.now())

    async def _retrieve(
        self,
        job: _ReplyJob,
        words: tuple[str, ...],
        limit: int,
        *,
        fact_only: bool | None = None,
        semantic: bool = True,
        explicit: bool = False,
    ) -> list[MemoryHit] | None:
        return await self._search_memory(
            words,
            limit,
            job.history_ids,
            job.person_id,
            job.messages[-1].content,
            job.summary_scope,
            job.legacy_user_extractions,
            fact_only=fact_only,
            semantic=semantic,
            named_profiles=not explicit,
        )

    def _named_profiles(self, words: tuple[str, ...]) -> list[MemoryHit]:
        """Look up topic names without treating the subjects as speakers."""
        if self._people is None or self._memory is None:
            return []
        names = self._people.unique_profile_names(words)
        return self._memory.search_named_profiles(names)[
            : self._memory_config.heuristic_profile_max_results
        ]

    async def _search_memory(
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
        """后台读取有上限的检索结果，保留查询失败与无命中的区别。"""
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
        """精排使用已融合的候选；可选调用失败时维持原序。"""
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
        """在后台为当前嵌入空间补建一批资料。"""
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

    async def _verified_profiles(self, hits: Sequence[MemoryHit]) -> Sequence[MemoryHit]:
        if not any(hit.requires_profile_recheck for hit in hits):
            return hits
        if self._memory is None:
            return [hit for hit in hits if not hit.requires_profile_recheck]
        current = await asyncio.to_thread(self._memory.recheck_profile_hits, hits)
        names = [hit.actor_label for hit in current if hit.matched_by_name]
        if not names:
            return current
        owners = (
            await asyncio.to_thread(self._people.unique_profile_names, names)
            if self._people is not None and self._can_recall_profiles()
            else {}
        )
        return [
            hit
            for hit in current
            if not hit.matched_by_name
            or (hit.source is not None and hit.source.key == (owners.get(hit.actor_label),))
        ]

    async def _verified_memory(
        self, scope: tuple[str, str] | None, hits: Sequence[MemoryHit]
    ) -> Sequence[MemoryHit]:
        if any(hit.first_person for hit in hits):
            hits = await asyncio.to_thread(speaker_recall.current_personal_hits, self._people, hits)
        if any(hit.requires_resource_recheck for hit in hits):
            if self._memory is None:
                hits = [hit for hit in hits if not hit.requires_resource_recheck]
            else:
                hits = await asyncio.to_thread(self._memory.recheck_resource_hits, hits)
        if any(hit.requires_summary_recheck for hit in hits):
            if self._memory is None:
                hits = [hit for hit in hits if not hit.requires_summary_recheck]
            else:
                hits = await asyncio.to_thread(self._memory.recheck_summary_hits, hits, scope)
        return await self._verified_profiles(hits)

    async def _require_sources(
        self, session: str, scope: tuple[str, str] | None, hits: Sequence[MemoryHit]
    ) -> None:
        if self._session_settings is not None and not self._session_settings.enabled(session):
            raise _SummaryRecallChangedError("来源会话已静音")
        if len(await self._verified_memory(scope, hits)) != len(hits):
            raise _SummaryRecallChangedError("已选记忆来源已变化或不可用")

    async def invalid_chat_sources(
        self, history_ids: set[int], local_ids: set[int]
    ) -> tuple[set[int], set[int]]:
        """Check one union of retained IDs per callback batch or dispatch boundary."""
        hidden: set[int] = set()
        if local_ids:
            timeline = self._context.chat_history.timeline
            cleared = await timeline.async_read(timeline.cleared_chat_ids, min(local_ids))
            hidden = local_ids.intersection(cleared)
        missing: set[int] = set()
        if history_ids:
            # D433 can hide individual rows without moving the global revision.
            inbox = self._context.inbox_store
            rows = await asyncio.to_thread(inbox.get_messages_by_ids, history_ids) if inbox else {}
            missing = history_ids.difference(rows)
        return missing, hidden

    async def invalid_delegations(self, sources: dict[str, _DelegatedRecall]) -> set[str]:
        """Share the exclusion cursor and chat lookup across one status or callback snapshot."""
        missing, hidden = await self.invalid_chat_sources(
            {i for source in sources.values() for i in source.history_ids},
            {i for source in sources.values() for i in source.local_ids},
        )
        revision = None
        if any(source.working_revision is not None for source in sources.values()):
            revision = await self._context.working_revision()
        invalid: set[str] = set()
        for key, source in sources.items():
            if (
                not missing.isdisjoint(source.history_ids)
                or not hidden.isdisjoint(source.local_ids)
                or (source.working_revision is not None and source.working_revision != revision)
            ):
                invalid.add(key)
            elif source.recall or source.jargon:
                evidence = replace(
                    source, history_ids=set(), local_ids=set(), working_revision=None
                )
                try:
                    await self.require_continuation(evidence)
                except _SummaryRecallChangedError:
                    invalid.add(key)
        return invalid

    async def require_continuation(
        self,
        continuation: PlannerContinuation | _DelegatedRecall | None,
        current: _RoundRecall | None = None,
    ) -> None:
        """Validate retained tool results even on screens without a current chat."""
        batches = continuation.recall if continuation else ()
        jargon = continuation.jargon if continuation else ()
        history_ids = set(continuation.history_ids) if continuation else set()
        local_ids = set(continuation.local_ids) if continuation else set()
        if current is not None:
            batches = (*batches, *current.retained)
            jargon = (*jargon, *current.jargon)
            history_ids.update(current.history_ids)
            local_ids.update(current.local_ids)
            if current.reply_profile is not None:
                profile = current.reply_profile
                if profile.rendered != await self._context.reply_people_history(
                    profile.record, profile.person_id, profile.route, profile.limit
                ):
                    raise _SummaryRecallChangedError("回复对象的资料来源已变化")
        topics = dict.fromkeys(topic for batch in batches for topic in batch.topics)
        hint = current.social_hint if current else None
        if topics or hint:
            ledger = self._context._social_ledger
            if ledger is None or not await asyncio.to_thread(
                ledger.social_current, tuple(topics), hint
            ):
                raise _SummaryRecallChangedError("话题或关系来源已变化")
        if (history_ids or local_ids) and any(
            await self.invalid_chat_sources(history_ids, local_ids)
        ):
            raise _SummaryRecallChangedError("引用的聊天记录已不可用")
        for batch in batches:
            if batch.reflection_id is not None:
                tracker = self._context.reflections
                if tracker is None or not await tracker.snapshot_current(batch.reflection_id):
                    raise _SummaryRecallChangedError("自主反思来源已变化")
            await self._require_sources(batch.session, batch.scope, batch.hits)
            if batch.briefs:
                key, shown = batch.briefs
                if await self._verified_briefs(key, shown) != shown:
                    raise _SummaryRecallChangedError("人物简略画像来源已变化")
        expressions = current.expressions if current is not None else []
        if jargon or expressions:
            language = self._capabilities._language
            if language is None or not self._can_recall_language():
                raise _SummaryRecallChangedError("习得语言召回已不可用")
            try:
                if jargon and not await asyncio.to_thread(language.jargon_current, jargon):
                    raise _SummaryRecallChangedError("黑话来源已变化")
                if (
                    expressions
                    and await asyncio.to_thread(language.current_expressions, expressions)
                    != expressions
                ):
                    raise _SummaryRecallChangedError("表达方式来源已变化")
            except sqlite3.Error as error:
                logger.warning("习得语言来源核验失败，原因类型：%s", type(error).__name__)
                raise _SummaryRecallChangedError("习得语言来源核验失败") from error
        if (
            current is None
            and continuation
            and continuation.working_revision is not None
            and continuation.working_revision != await self._context.working_revision()
        ):
            raise _SummaryRecallChangedError("工作记忆来源已变化")

    async def _require_current_recall(self, job: _ReplyJob, recall: _RoundRecall) -> None:
        if job.reflection_id is not None:
            proof = RecallEvidence(
                job.session_scope, job.summary_scope, (), reflection_id=job.reflection_id
            )
            if proof not in recall.retained:
                recall.retained = (*recall.retained, proof)
        await self._require_sources(job.session_scope, job.summary_scope, recall.seen)
        await self.require_continuation(job.planner_continuation, recall)
        revision = job.original_revision()
        if revision is not None and revision != await self._context.working_revision():
            raise _SummaryRecallChangedError("工作记忆来源已变化")
        if not self._context.history_current(job.round_trace):
            raise _SummaryRecallChangedError("会话记录或读取权限已变化")
