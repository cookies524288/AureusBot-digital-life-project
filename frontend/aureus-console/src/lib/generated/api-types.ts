// 自动生成，请勿手改。运行 uv run python scripts/export_openapi.py 重新生成。
export interface components {
  schemas: {
    "AccountLinkChange": {
      "account_id": string;
      "platform": string;
    };
    "AccountRequest": {
      "id": string;
      "platform": string;
    };
    "ActiveProfileRevision": {
      "can_rollback": boolean;
      "id": number;
      "recorded_at": string;
      "summary": string;
    };
    "ActiveThemePackResponse": {
      "active_id": string;
      "fallback_reason": (string) | (null);
      "fallback_to_default": boolean;
      "pack": components["schemas"]["ThemePackMetadata"];
      "revision": string;
    };
    "ActorType": "me" | "user" | "person" | "system";
    "AppliedPlannerContext": {
      "limit": (number) | (null);
      "target": number;
    };
    "ArchiveCounts": {
      "episodes": number;
      "fact_claims": number;
      "messages": number;
      "other": number;
      "paragraphs": number;
      "relations": number;
    };
    "ArchiveImportResponse": {
      "added": number;
      "skipped": number;
    };
    "ArchivePreviewResponse": {
      "counts": components["schemas"]["ArchiveCounts"];
      "total": number;
      "version": number;
    };
    "ArchivedPicture": {
      "account_id": null;
      "attachment": null;
      "conversation": null;
      "conversation_kind": null;
      "digest": (string) | (null);
      "id": number;
      "index_status": null;
      "kind": "archive";
      "message_id": null;
      "platform": null;
      "position": null;
      "recipient_id": null;
      "source": components["schemas"]["MemorySource"];
      "status": components["schemas"]["MemoryStatus"];
      "temporary_group_id": null;
      "text": string;
      "timestamp": (string) | (null);
    };
    "BackfillProgress": {
      "done": number;
      "error": (string) | (null);
      "finished": boolean;
      "total": number;
    };
    "BackgroundStatusResponse": {
      "failed_jobs": number;
      "last_build_at": (string) | (null);
      "queue": components["schemas"]["JobCounts"];
      "queue_length": number;
      "read_models": Array<components["schemas"]["ReadModelStatus"]>;
      "read_models_summary": components["schemas"]["ReadModelSummary"];
      "running": Array<components["schemas"]["RunningJob"]>;
    };
    "Body_import_pack_api_theme_packs_import_post": {
      "file": Blob;
      "overwrite"?: boolean;
    };
    "Body_legacy_preview_api_webui_expression_legacy_import_preview_file_post": {
      "file": Blob;
    };
    "Body_upload_emoji_api_webui_emoji_upload_post": {
      "description": string;
      "file": Blob;
    };
    "BoundsPage": {
      "bounds": Array<components["schemas"]["VisibleBound"]>;
      "offset": number;
      "reference": string;
    };
    "BundleComponent": {
      "name": string;
      "reason"?: string;
      "status": "install" | "skip";
    };
    "BundleExportPreviewResponse": {
      "can_export": boolean;
      "components": Array<string>;
      "content_digest": string;
      "content_level": components["schemas"]["ContentLevel"];
      "counts": Record<string, number>;
      "excluded": Record<string, number>;
      "format_version": 1 | 2;
      "installation_id": string;
      "limitations": Array<string>;
      "preview_digest": string;
    };
    "BundleExportSelection": {
      "content_level"?: components["schemas"]["ContentLevel"];
      "include_images"?: boolean;
      "preview_digest"?: (string) | (null);
      "source_ids": Array<string>;
    };
    "BundleInstallResponse": {
      "added": number;
      "already_installed": boolean;
      "components": Array<components["schemas"]["BundleComponent"]>;
      "content_level": components["schemas"]["ContentLevel"];
      "counts": Record<string, number>;
      "format_version": 1 | 2;
      "installation_id": string;
      "name": string;
      "package_id": string;
      "restore_blocked": string;
      "status": "new" | "installed" | "uninstalled";
      "version": string;
    };
    "BundleInstallation": {
      "changed_at": string;
      "content_level": components["schemas"]["ContentLevel"];
      "installation_id": string;
      "installed": 0 | 1;
      "installed_at": string;
      "name": string;
      "package_id": string;
      "version": string;
    };
    "BundleListResponse": {
      "items": Array<components["schemas"]["BundleInstallation"]>;
      "next_offset": (number) | (null);
    };
    "BundlePreviewResponse": {
      "components": Array<components["schemas"]["BundleComponent"]>;
      "content_level": components["schemas"]["ContentLevel"];
      "counts": Record<string, number>;
      "format_version": 1 | 2;
      "installation_id": string;
      "name": string;
      "package_id": string;
      "restore_blocked": string;
      "status": "new" | "installed" | "uninstalled";
      "version": string;
    };
    "BundleSource": {
      "instance": string;
      "source_id": string;
    };
    "BundleSourcesResponse": {
      "items": Array<components["schemas"]["BundleSource"]>;
    };
    "BundleStateResponse": {
      "installed": boolean;
    };
    "CallStatus": "running" | "completed" | "failed" | "rejected" | "cancelled";
    "Calls": number;
    "CaptionOrigin": "direct" | "exact" | "legacy" | "catalog" | "labels" | "similar" | "handoff";
    "CatalogSettings": {
      "auto_update": boolean;
      "enabled": boolean;
    };
    "CatalogStatus": {
      "auto_update"?: boolean;
      "count"?: number;
      "enabled"?: boolean;
      "error"?: (string) | (null);
      "source"?: string;
      "updated_at"?: (string) | (null);
      "version"?: (string) | (null);
    };
    "ChangeAction": "disable" | "restore" | "unlink" | "remove";
    "ChangeCounts": {
      "exclusions"?: number;
      "history"?: number;
      "independent_targets"?: number;
      "links"?: number;
      "observations"?: number;
      "occurrences"?: number;
      "pending_links"?: number;
      "reinforcement"?: number;
      "shared_files"?: number;
      "surviving_occurrences"?: number;
      "surviving_owners"?: number;
      "vectors"?: number;
      "work"?: number;
    };
    "ChangeDetails": {
      "dependencies": Array<string>;
      "owner_kinds": Array<string>;
      "target_kinds": Array<string>;
    };
    "ChangePasswordRequest": {
      "new_password": string;
      "old_password": string;
    };
    "ChangeReceipt": {
      "counts": components["schemas"]["ChangeCounts"];
      "details": components["schemas"]["ChangeDetails"];
      "revision": string;
    };
    "ChangeTarget": "occurrence" | "asset_selection" | "observation" | "link";
    "ChatHistoryMessage": {
      "channel": string;
      "content": string;
      "delivery_key"?: string;
      "id": number;
      "message_key"?: string;
      "time": string;
      "who": components["schemas"]["ActorType"];
    };
    "CircuitBreakerSettings": {
      "cooldown_seconds": number;
      "enabled": boolean;
      "failure_threshold": number;
    };
    "CivilDate": string;
    "ClusterGrantAcknowledgement": Record<string, never>;
    "ClusterGrantDisabled": {
      "enabled": false;
    };
    "ClusterGrantSelection": {
      "enabled": true;
      "granted": boolean;
      "version": (string) | (null);
    };
    "ConfirmedMemory": {
      "entry_id": number;
      "kind": "live" | "history" | "summary" | "summary_delta";
      "removal_version": string;
    };
    "ContentLevel": "knowledge" | "full";
    "ControlHistory": {
      "revision": number;
    };
    "ConversationChoice": {
      "key": string;
      "label": string;
    };
    "CorrectionOperation": {
      "can_rollback": boolean;
      "created_at": string;
      "operation_id": string;
      "rolled_back_at": (string) | (null);
      "status": string;
    };
    "Count": number;
    "CrashSummary": {
      "exception_type": string;
      "location": string;
      "log_file": string;
      "task_name": string;
      "time": string;
    };
    "CurationOutcome": {
      "outcome": "exact" | "unused" | "duplicate" | "persona" | "stale_review" | "enriched";
    };
    "CurationReportsResponse": {
      "enabled": boolean;
      "items": Array<components["schemas"]["CurationRun"]>;
      "next_offset": (number) | (null);
      "total": number;
    };
    "CurationRun": {
      "disabled": number;
      "enriched": number;
      "items": Array<(components["schemas"]["CurationOutcome"]) | (components["schemas"]["JargonReviewOutcome"])>;
      "kind": string;
      "merged": number;
      "mode": string;
      "recorded_at": string;
      "reverified": number;
      "run_id": string;
      "scanned": number;
    };
    "EditRequest": {
      "expected_accounts"?: (Array<components["schemas"]["AccountRequest"]>) | (null);
      "expected_locks"?: (components["schemas"]["LocksRequest"]) | (null);
      "facts"?: (components["schemas"]["FactsRequest"]) | (null);
      "locks"?: (components["schemas"]["LocksRequest"]) | (null);
      "password"?: (string) | (null);
      "revoke_accounts"?: Array<components["schemas"]["AccountRequest"]>;
      "text"?: components["schemas"]["TextRequest"];
      "user"?: (components["schemas"]["UserRequest"]) | (null);
    };
    "EditableModel": {
      "context_window_tokens": (number) | (null);
      "enabled": boolean;
      "extra_params": Record<string, unknown>;
      "force_stream": boolean;
      "identifier": string;
      "kind": "llm" | "embedding" | "image_embedding" | "transcription" | "reranker";
      "max_tokens": (number) | (null);
      "name": string;
      "price_cache_in": (number) | (null);
      "price_in": (number) | (null);
      "price_out": (number) | (null);
      "price_periods": Array<components["schemas"]["PricePeriod"]>;
      "provider": string;
      "reasoning_levels": Array<"none" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max" | "default">;
      "send_temperature": boolean;
      "temperature": (number) | (null);
      "vision": boolean;
      "web_search": boolean;
    };
    "EditableModelsConfig": {
      "circuit_breaker": components["schemas"]["CircuitBreakerSettings"];
      "config_version": number;
      "models": Array<components["schemas"]["EditableModel"]>;
      "organs": Record<string, components["schemas"]["EditableOrgan"]>;
      "providers": Array<components["schemas"]["EditableProvider"]>;
    };
    "EditableOrgan": {
      "max_tokens": (number) | (null);
      "models": Array<string>;
      "reasoning_effort": ("none" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max" | "default") | (null);
      "strategy": "sequential";
      "temperature": (number) | (null);
    };
    "EditableProvider": {
      "api_key_env": (string) | (null);
      "api_key_ref": (string) | (null);
      "base_url": (string) | (null);
      "first_token_timeout_seconds"?: number;
      "max_retry": number;
      "name": string;
      "protocol": "openai" | "openai_responses" | "anthropic" | "gemini";
      "timeout_seconds": number;
    };
    "EffectiveProfile": {
      "aliases": Array<string>;
      "evidence": Array<number>;
      "summary": (string) | (null);
    };
    "EmbeddingProbeInput": {
      "input": (Array<string>) | (Array<components["schemas"]["ProbeEmbeddingImage"]>);
    };
    "EmojiBatch": {
      "emoji_ids": Array<number>;
    };
    "EmojiCapacity": {
      "active": number;
      "candidate_count": number;
      "limit": number;
      "vector_coverage": (components["schemas"]["EmojiVectorCoverage"]) | (Record<string, components["schemas"]["JsonValue"]>) | (null);
    };
    "EmojiCatalogCounts": {
      "banned": number;
      "known": number;
      "registered": number;
      "removed": number;
      "total": number;
      "unknown": number;
      "unregistered": number;
    };
    "EmojiCatalogItem": {
      "collected_at": (number) | (null);
      "collection_count": number;
      "content_tags": Array<string>;
      "description": string;
      "digest": (string) | (null);
      "emotion_tags": Array<string>;
      "entry_key": string;
      "has_file": boolean;
      "is_banned": boolean;
      "is_registered": boolean;
      "is_removed": boolean;
      "last_used_at": (number) | (null);
      "media_kind": "emoji";
      "media_type": (string) | (null);
      "review": components["schemas"]["EmojiReview-Output"];
      "source": (string) | (null);
      "tags": Array<string>;
      "text": string;
      "use_count": number;
    };
    "EmojiCatalogResponse": {
      "capacity": (components["schemas"]["EmojiCapacity"]) | (null);
      "counts": (components["schemas"]["EmojiCatalogCounts"]) | (null);
      "enabled": boolean;
      "items": Array<components["schemas"]["EmojiCatalogItem"]>;
      "next_offset": (number) | (null);
      "total": number;
    };
    "EmojiFields": {
      "description"?: (string) | (null);
      "emotion"?: (string) | (null);
      "is_banned"?: (boolean) | (null);
      "is_registered"?: (boolean) | (null);
    };
    "EmojiFileAccepted": {
      "existed": boolean;
      "filename": string;
      "id": number;
      "registered": boolean;
      "success": true;
    };
    "EmojiFileRejected": {
      "error": string;
      "filename": string;
      "success": false;
    };
    "EmojiFormat": "" | "png" | "jpeg" | "gif" | "webp";
    "EmojiIntegrityPreview": {
      "checked": number;
      "examples": Array<string>;
      "unavailable": number;
    };
    "EmojiMaterialPackage": {
      "format": "aureus.emoji.materials";
      "members": Array<components["schemas"]["_Member"]>;
      "version": 1;
    };
    "EmojiMaterialReport": {
      "added": number;
      "capacity_blocked": number;
      "digest": string;
      "members": Array<components["schemas"]["EmojiMaterialSummary"]>;
      "missing_description": number;
      "registered": number;
      "skipped": number;
    };
    "EmojiMaterialSummary": {
      "bytes": number;
      "description": string;
      "digest": string;
      "source_license": string;
    };
    "EmojiReplacementConfirm": {
      "expires": number;
      "incoming": string;
      "incoming_version": number;
      "outgoing": string;
      "outgoing_version": number;
      "token": string;
    };
    "EmojiReplacementOption": {
      "expires": number;
      "incoming": string;
      "incoming_description": string;
      "incoming_version": number;
      "outgoing": string;
      "outgoing_description": string;
      "outgoing_version": number;
      "token": string;
    };
    "EmojiReplacementOptionsResponse": {
      "has_next": boolean;
      "items": Array<components["schemas"]["EmojiReplacementOption"]>;
      "page_size": number;
      "suggestion_enabled": boolean;
    };
    "EmojiReview-Output": "unreviewed" | "approved" | "rejected";
    "EmojiReviewResult": {
      "is_registered": boolean;
      "reason"?: (string) | (null);
      "review": components["schemas"]["EmojiVerdict"];
    };
    "EmojiReviewUpdate": {
      "verdict": components["schemas"]["EmojiVerdict"];
    };
    "EmojiSuggestionResponse": {
      "item": (components["schemas"]["EmojiReplacementOption"]) | (null);
    };
    "EmojiTextVectors": {
      "content": components["schemas"]["EmojiVectorCount"];
      "emotion": components["schemas"]["EmojiVectorCount"];
    };
    "EmojiThumbnailCacheResponse": {
      "persistent": boolean;
      "total": number;
    };
    "EmojiUpdate": {
      "description"?: (string) | (null);
      "is_banned"?: (boolean) | (null);
      "is_registered"?: (boolean) | (null);
      "tags"?: (Array<string>) | (null);
    };
    "EmojiUploadResponse": {
      "created": boolean;
      "digest": string;
      "registered"?: boolean;
    };
    "EmojiVectorCount": {
      "eligible": number;
      "established": number;
    };
    "EmojiVectorCoverage": {
      "candidate_count": number;
      "image_vectors": components["schemas"]["EmojiVectorCount"];
      "routes": Array<components["schemas"]["IndexProgressItemResponse"]>;
      "sample_count": (number) | (null);
      "sendable_count": number;
      "text_vectors": components["schemas"]["EmojiTextVectors"];
    };
    "EmojiVerdict": "approved" | "rejected";
    "EvidenceSelection": {
      "original": string;
      "source": string;
    };
    "EvidenceText": {
      "observed_at": string;
      "text": string;
    };
    "ExperienceGroupResponse": {
      "key": string;
      "members": Array<components["schemas"]["ExperienceResponse"]>;
      "protected": boolean;
    };
    "ExperienceResponse": {
      "attribution": string;
      "kind": string;
      "observed_at": string;
      "occurred_at": (string) | (null);
      "reason": string;
      "source_label": string;
      "status": string;
      "text": string;
      "timeline_id": (number) | (null);
    };
    "ExportHistory": {
      "items": Array<components["schemas"]["ExportItem"]>;
      "pending": boolean;
    };
    "ExportItem": {
      "created_at": string;
      "expires_at": string;
      "filename": string;
      "id": string;
      "size": number;
    };
    "ExportOptions": {
      "logs": boolean;
      "plugins": boolean;
    };
    "ExportedExpression": {
      "checked": false;
      "content_list": string;
      "count": number;
      "create_time": null;
      "last_active_time": null;
      "modified_by": null;
      "situation": string;
      "style": string;
    };
    "ExportedJargon": {
      "content": string;
      "count": number;
      "created_by": "MANUAL";
      "is_complete": boolean;
      "is_global": false;
      "is_jargon": boolean;
      "meaning": string;
    };
    "ExpressionBackfillJob": {
      "id": string;
      "state": "running" | "writing" | "written" | "unchanged" | "failed" | "cancelled";
      "written": number;
    };
    "ExpressionBackfillStarted": {
      "id": string;
    };
    "ExpressionBackfillState": {
      "state": "running" | "writing" | "written" | "unchanged" | "failed" | "cancelled";
    };
    "ExpressionClusterDetail": {
      "limit": number;
      "members": Array<components["schemas"]["ExpressionClusterMember"]>;
      "next_offset": (number) | (null);
      "offset": number;
      "total": number;
    };
    "ExpressionClusterMember": {
      "detail": string;
      "text": string;
    };
    "ExpressionClusterSummary": {
      "count": number;
      "location": string;
      "number": number;
      "title": string;
    };
    "ExpressionClusters": {
      "items": Array<components["schemas"]["ExpressionClusterSummary"]>;
      "next_offset": (number) | (null);
      "total": number;
    };
    "ExpressionEmbeddingFingerprint": {
      "dimension"?: number;
      "hash": string;
    };
    "ExpressionExport": {
      "count": number;
      "exported_at": string;
      "expressions": Array<components["schemas"]["ExportedExpression"]>;
      "source_chat_name": string;
      "success": true;
      "type": "maibot.expression.export";
      "version": 1;
    };
    "ExpressionFields": {
      "chat_id"?: (string) | (null);
      "is_enabled"?: (boolean) | (null);
      "is_global"?: boolean;
      "situation"?: (string) | (null);
      "style"?: (string) | (null);
    };
    "ExpressionPackage": {
      "count": components["schemas"]["Count"];
      "exported_at": components["schemas"]["Text"];
      "expressions": Array<components["schemas"]["_Expression"]>;
      "source_chat_name": components["schemas"]["Text"];
      "success"?: true;
      "type": "maibot.expression.export";
      "version": 1;
    };
    "ExpressionQualityAction": "rescued" | "withdrawn";
    "ExpressionQualityPage": {
      "enabled": boolean;
      "items": Array<components["schemas"]["LabeledExpressionQualityRecord"]>;
      "sources": Array<components["schemas"]["ExpressionQualitySource"]>;
      "total": number;
    };
    "ExpressionQualityReason": "matched" | "mismatch" | "too_specific" | "no_route" | "blocked" | "failed" | "invalid";
    "ExpressionQualityReceipt": {
      "entry_key": string;
    };
    "ExpressionQualitySource": {
      "key": string;
      "label": string;
    };
    "ExpressionQualityStatus": "passed" | "rejected" | "error";
    "ExpressionRescuePreview": {
      "detail": string;
      "id": number;
      "scope": string;
      "text": string;
      "version": string;
    };
    "ExpressionReviewStatus": "pending" | "approved" | "rejected";
    "ExpressionRow": {
      "chat_id": string;
      "chat_name": string;
      "checked": boolean;
      "create_date": (number) | (null);
      "entry_key": string;
      "id": number;
      "is_enabled": boolean;
      "is_removed": boolean;
      "last_active_time": (number) | (number);
      "modified_by": null;
      "situation": string;
      "style": string;
    };
    "ExpressionStatistics": {
      "chat_count": number;
      "disabled_count": number;
      "recent_7days": number;
      "top_chats": Record<string, number>;
      "total": number;
    };
    "ExpressionVectorSpace": {
      "available": boolean;
      "eligible": number;
      "established": number;
      "space": string;
    };
    "ExpressionVectorSpaces": {
      "batch_limit": number;
      "items": Array<components["schemas"]["ExpressionVectorSpace"]>;
      "job": (components["schemas"]["ExpressionBackfillJob"]) | (null);
    };
    "ExtractText": {
      "kind": components["schemas"]["LanguageKind"];
      "text": string;
    };
    "FactOrigin": "person" | "summary" | "historical" | "legacy";
    "FactsRequest": {
      "alias_names"?: Array<string>;
      "birthday": string;
      "gender"?: ("男" | "女" | "其它") | (null);
      "name": string;
    };
    "FocusActivityResponse": {
      "kind": string;
      "summary": string;
      "timestamp": string;
    };
    "FocusMemoryItemResponse": {
      "content": string;
      "record_id": number;
      "scope": string;
      "source": string;
      "source_kind"?: "timeline" | "inbox";
      "why": string;
    };
    "GraphAcknowledgement": Record<string, never>;
    "GraphBatch": {
      "batch_id": string;
      "categories": Array<components["schemas"]["GraphCategory"]>;
      "instance": string;
    };
    "GraphCategory": "entities" | "relations" | "evidence";
    "GraphEndpoint": {
      "name": string;
      "source": string;
    };
    "GraphEntity": {
      "evidence": Array<string>;
      "kind": "entity";
      "name": string;
      "source": string;
    };
    "GraphGrantsResponse": {
      "enabled": boolean;
      "items": Array<components["schemas"]["GraphBatch"]>;
    };
    "GraphItem": (components["schemas"]["GraphEntity"]) | (components["schemas"]["GraphRelation"]);
    "GraphPageResponse": {
      "covered": boolean;
      "items": Array<components["schemas"]["GraphItem"]>;
      "next_offset": (number) | (null);
      "total": number;
    };
    "GraphRelation": {
      "confidence": (number) | (null);
      "evidence": Array<string>;
      "kind": "relation";
      "object": components["schemas"]["GraphEndpoint"];
      "predicate": string;
      "source": string;
      "subject": components["schemas"]["GraphEndpoint"];
    };
    "HTTPValidationError": {
      "detail"?: Array<components["schemas"]["ValidationError"]>;
    };
    "Handle": string;
    "HistoricalKind": "person_info" | "person_state" | "relation_edge" | "events" | "thread_item" | "person_profile_snapshots" | "person_profile_overrides" | "person_profile_alias_overrides" | "local_profile_aliases" | "local_profile_content";
    "HistoricalRecord": {
      "account"?: ([string, string]) | (null);
      "aliases"?: (Array<string>) | (null);
      "bundle_origin"?: (string) | (null);
      "due_at"?: components["schemas"]["JsonValue"];
      "event_type"?: (string) | (null);
      "evidence"?: components["schemas"]["JsonValue"];
      "expires_at"?: components["schemas"]["JsonValue"];
      "group_cardname"?: components["schemas"]["JsonValue"];
      "hardness"?: components["schemas"]["JsonValue"];
      "impression"?: (string) | (null);
      "instance": string;
      "kind": components["schemas"]["HistoricalKind"];
      "known_since"?: components["schemas"]["JsonValue"];
      "memory_points"?: components["schemas"]["JsonValue"];
      "name"?: (string) | (null);
      "name_reason"?: (string) | (null);
      "nickname"?: (string) | (null);
      "occurred_at"?: components["schemas"]["JsonValue"];
      "original"?: (Record<string, components["schemas"]["JsonValue"]>) | (null);
      "other_key"?: (string) | (null);
      "profile_version"?: (number) | (null);
      "relation_type"?: (string) | (null);
      "relationship_state"?: components["schemas"]["JsonValue"];
      "source_key": string;
      "subject_key"?: (string) | (null);
      "summary"?: (string) | (null);
      "weight"?: (number) | (number) | (null);
    };
    "HistoricalResource": {
      "actor_label": string;
      "entry_id": (number) | (null);
      "evidence": Array<components["schemas"]["ResourceEvidence"]>;
      "is_enabled": boolean;
      "is_recallable": boolean;
      "is_removed": boolean;
      "original_text": (string) | (null);
      "person_key": (string) | (null);
      "received_at": (string) | (null);
      "recorded_at": (string) | (null);
      "source": components["schemas"]["MemorySource"];
      "status": components["schemas"]["MemoryStatus"];
      "text": string;
      "time_precision": (string) | (null);
      "valid_from": (string) | (null);
      "valid_to": (string) | (null);
    };
    "HistoryJob": {
      "created_at": string;
      "excluded": number;
      "key": string;
      "mode": components["schemas"]["HistoryMode"];
      "outstanding": number;
      "processed": number;
      "revision": number;
      "state": components["schemas"]["HistoryState"];
      "updated_at": string;
      "windows": number;
    };
    "HistoryMode": "priority" | "selected" | "all";
    "HistoryPlan": {
      "bounds": Array<components["schemas"]["VisibleBound"]>;
      "eligible": number;
      "estimated_cost": (number) | (null);
      "excluded": number;
      "input_chars": number;
      "mode": components["schemas"]["HistoryMode"];
      "offset": number;
      "output_limit": (number) | (null);
      "reference": string;
      "total": number;
      "windows": number;
    };
    "HistoryState": "running" | "paused" | "cancelled" | "completed";
    "HistoryStatus": {
      "can_preview": boolean;
      "can_start": boolean;
      "conversations": Array<components["schemas"]["ConversationChoice"]>;
      "jobs": Array<components["schemas"]["HistoryJob"]>;
    };
    "IdentityChanges": {
      "changed": Array<components["schemas"]["IdentityLayer"]>;
    };
    "IdentityFacts": {
      "facts": components["schemas"]["PersonaFacts"];
      "user": components["schemas"]["PersonaUser"];
    };
    "IdentityHistoryResponse": {
      "behavior_style": Array<components["schemas"]["IdentityVersion"]>;
      "expression_style": Array<components["schemas"]["IdentityVersion"]>;
      "mutable": Array<components["schemas"]["IdentityVersion"]>;
    };
    "IdentityLayer": "facts" | "immutable" | "mutable" | "behavior_style" | "expression_style";
    "IdentityLayers": {
      "behavior_style": string;
      "expression_style": string;
      "facts": components["schemas"]["IdentityFacts"];
      "immutable": string;
      "mutable": string;
    };
    "IdentityLocks": {
      "behavior_style": boolean;
      "expression_style": boolean;
      "mutable": boolean;
    };
    "IdentitySettingsResponse": {
      "bot_pronoun": string;
      "history": components["schemas"]["IdentityHistoryResponse"];
      "layers": components["schemas"]["IdentityLayers"];
      "locks": components["schemas"]["IdentityLocks"];
      "owner_grants"?: Array<components["schemas"]["OwnerGrant"]>;
    };
    "IdentityVersion": {
      "content": string;
      "id": number;
      "source": string;
      "time": string;
    };
    "ImageAsset": {
      "digest": (string) | (null);
      "media_kind": string;
      "source": components["schemas"]["MemorySource"];
      "status": components["schemas"]["MemoryStatus"];
      "text": string;
    };
    "ImageAssetsResponse": {
      "enabled": boolean;
      "items": Array<components["schemas"]["ImageAsset"]>;
      "next_offset": (number) | (null);
      "total": number;
    };
    "ImageHistoryJob": {
      "attempts": components["schemas"]["ImageLimits"];
      "created_at": string;
      "deferred": number;
      "excluded": number;
      "failed": number;
      "key": string;
      "limits": components["schemas"]["ImageLimits"];
      "outstanding": number;
      "processed": number;
      "revision": number;
      "state": components["schemas"]["HistoryState"];
      "tier": components["schemas"]["ImageTier"];
      "updated_at": string;
    };
    "ImageHistoryPreview": {
      "assets": number;
      "blocked": Record<string, number>;
      "cost": (number) | (null);
      "disallowed": number;
      "duplicate": number;
      "eligible": number;
      "excluded": number;
      "limits": components["schemas"]["ImageLimits"];
      "processed": number;
      "reference": string;
      "requests": components["schemas"]["ImageLimits"];
      "reused": number;
      "stale": number;
      "tier": components["schemas"]["ImageTier"];
      "unavailable": number;
      "unresolved": number;
    };
    "ImageKind": "image" | "sticker";
    "ImageLimits": {
      "recognition"?: number;
      "summary"?: number;
      "vector"?: number;
    };
    "ImageMemoryApply": {
      "action": components["schemas"]["ChangeAction"];
      "counts": components["schemas"]["ImageMemoryCounts"];
      "destructive"?: boolean;
      "expected_revision": components["schemas"]["Handle"];
      "handles": Array<components["schemas"]["Handle"]>;
      "reference": components["schemas"]["Handle"];
      "target": components["schemas"]["ChangeTarget"];
    };
    "ImageMemoryChange": {
      "action": components["schemas"]["ChangeAction"];
      "expected_revision": components["schemas"]["Handle"];
      "handles": Array<components["schemas"]["Handle"]>;
      "target": components["schemas"]["ChangeTarget"];
    };
    "ImageMemoryCounts": {
      "exclusions": components["schemas"]["Calls"];
      "history": components["schemas"]["Calls"];
      "independent_targets": components["schemas"]["Calls"];
      "links": components["schemas"]["Calls"];
      "observations": components["schemas"]["Calls"];
      "occurrences": components["schemas"]["Calls"];
      "pending_links": components["schemas"]["Calls"];
      "reinforcement": components["schemas"]["Calls"];
      "shared_files": components["schemas"]["Calls"];
      "surviving_occurrences": components["schemas"]["Calls"];
      "surviving_owners": components["schemas"]["Calls"];
      "vectors": components["schemas"]["Calls"];
      "work": components["schemas"]["Calls"];
    };
    "ImageMemoryDetail": {
      "item": components["schemas"]["ImageMemoryItem"];
      "items": Array<components["schemas"]["ImageMemoryDetailRow"]>;
      "next_offset": (number) | (null);
      "revision": string;
      "section": components["schemas"]["Section"];
      "total": number;
    };
    "ImageMemoryDetailRow": {
      "confirmation": (string) | (null);
      "conversation": string;
      "handle": string;
      "kind": string;
      "observed_at": (string) | (null);
      "occurrence": string;
      "occurrence_state": components["schemas"]["ImageMemoryState"];
      "revision": string;
      "score": (number) | (null);
      "sender": (string) | (null);
      "source": components["schemas"]["Source"];
      "state": string;
      "superseded_by": (string) | (null);
      "target": (string) | (null);
      "text": string;
      "thumbnail": (string) | (null);
    };
    "ImageMemoryEdit": {
      "expected_revision": components["schemas"]["Handle"];
      "observation"?: (components["schemas"]["Handle"]) | (null);
      "occurrence": components["schemas"]["Handle"];
      "operation": "add" | "correct";
      "text": string;
    };
    "ImageMemoryEdited": {
      "handle": string;
      "revision": string;
      "status": "active";
    };
    "ImageMemoryHistorySelection": {
      "before_date"?: (components["schemas"]["CivilDate"]) | (null);
      "conversation"?: (components["schemas"]["Handle"]) | (null);
      "from_date"?: (components["schemas"]["CivilDate"]) | (null);
      "kinds": Array<components["schemas"]["ImageKind"]>;
      "limits": components["schemas"]["ImageMemoryLimits"];
      "mode": components["schemas"]["HistoryMode"];
      "owner"?: (components["schemas"]["Handle"]) | (null);
      "person"?: (components["schemas"]["PersonReference"]) | (null);
      "tier": components["schemas"]["ImageTier"];
    };
    "ImageMemoryHistoryStart": {
      "confirmed_count": number;
      "intent": "start_image_history";
      "limits": components["schemas"]["ImageMemoryLimits"];
      "reference": components["schemas"]["Handle"];
      "tier": components["schemas"]["ImageTier"];
    };
    "ImageMemoryItem": {
      "available": boolean;
      "conversation": string;
      "handle": string;
      "index_status": "ready" | "disabled" | "missing" | "stale";
      "kind": components["schemas"]["ImageKind"];
      "last_seen": (string) | (null);
      "links": number;
      "observations": number;
      "occurrences": number;
      "revision": string;
      "sender": (string) | (null);
      "source": components["schemas"]["Source"];
      "state": components["schemas"]["ImageMemoryState"];
      "text": string;
      "thumbnail": (string) | (null);
      "type": "asset" | "occurrence";
    };
    "ImageMemoryLimits": {
      "recognition": components["schemas"]["Calls"];
      "summary": components["schemas"]["Calls"];
      "vector": components["schemas"]["Calls"];
    };
    "ImageMemoryPage": {
      "conversations": Array<components["schemas"]["ConversationChoice"]>;
      "counts": components["schemas"]["ImageMemoryTotals"];
      "items": Array<components["schemas"]["ImageMemoryItem"]>;
      "next_offset": (number) | (null);
      "recall_enabled": boolean;
      "revision": string;
      "senders": Array<components["schemas"]["ConversationChoice"]>;
      "total": number;
      "write_enabled": boolean;
    };
    "ImageMemoryProgress": {
      "can_preview": boolean;
      "can_start": boolean;
      "conversations": Array<components["schemas"]["ConversationChoice"]>;
      "items": Array<components["schemas"]["ImageWorkEntry"]>;
      "jobs": Array<components["schemas"]["ImageHistoryJob"]>;
      "next_offset": (number) | (null);
      "oldest_due": (string) | (null);
      "owners": Array<components["schemas"]["ConversationChoice"]>;
      "routes": Record<string, boolean>;
      "stages": Record<string, number>;
      "total": number;
    };
    "ImageMemoryRetry": {
      "remaining": components["schemas"]["Calls"];
      "revision": number;
    };
    "ImageMemoryState": "pending" | "active" | "disabled";
    "ImageMemoryTotals": {
      "assets": number;
      "links": number;
      "observations": number;
      "occurrences": number;
    };
    "ImageTier": 1 | 2 | 3;
    "ImageWorkEntry": {
      "attempts": number;
      "cost": (number) | (null);
      "due_at": string;
      "job_key": (string) | (null);
      "key": string;
      "purpose": string;
      "reason": string;
      "remaining": number;
      "required_route": (string) | (null);
      "retryable": boolean;
      "revision": number;
      "route_ready": boolean;
      "stage": string;
      "state": string;
    };
    "Impact": {
      "counts": components["schemas"]["ChangeCounts"];
      "details": components["schemas"]["ChangeDetails"];
      "reference": string;
      "revision": string;
    };
    "ImportedInboxMessage": {
      "attachments": [];
      "components": [];
      "content": string;
      "id": number;
      "platform": null;
      "platform_message_id": null;
      "received_at": (string) | (null);
      "sender_id": null;
      "sender_name": string;
      "source": "imported";
      "source_reference": string;
      "timestamp": (string) | (null);
      "visibility": null;
    };
    "ImpulseKind": "thought" | "social_outreach" | "boredom_lobby" | "explore_interest" | "visit_qzone" | "reminisce";
    "InboxArchivePage": {
      "messages": Array<(components["schemas"]["LegacyInboxMessage"]) | (components["schemas"]["ImportedInboxMessage"])>;
      "next_before_id": (number) | (null);
      "next_before_source"?: "timeline";
    };
    "InboxArchiveResponse": {
      "archive": "timeline" | "imported";
      "name": string;
    };
    "InboxCatalogResponse": {
      "archives"?: Array<components["schemas"]["InboxArchiveResponse"]>;
      "conversations": Array<components["schemas"]["InboxConversationResponse"]>;
      "enabled": boolean;
    };
    "InboxCleanupPreview": {
      "conversation": components["schemas"]["InboxConversationKeyResponse"];
      "cutoff": string;
      "expires_at": string;
      "id": string;
      "image_vectors": number;
      "inbox_water": number;
      "originals": number;
      "read_water": number;
      "timeline_only": number;
      "timeline_water": number;
      "visibility": components["schemas"]["VisibilityScope"];
    };
    "InboxCleanupPreviewResponse": {
      "preview": (components["schemas"]["InboxCleanupPreview"]) | (null);
    };
    "InboxCleanupResponse": {
      "completed": boolean;
      "cutoff": string;
      "id": string;
      "image_vectors": number;
      "inbox_water": number;
      "originals": number;
      "read_water": number;
      "timeline_only": number;
      "timeline_water": number;
      "visibility": components["schemas"]["VisibilityScope"];
    };
    "InboxConversationKeyResponse": {
      "account_id": string;
      "kind": string;
      "platform": string;
      "recipient_id": string;
      "temporary_group_id": (string) | (null);
    };
    "InboxConversationResponse": {
      "avatar_message_id"?: (number) | (null);
      "conversation_affinity": number;
      "key": components["schemas"]["InboxConversationKeyResponse"];
      "last_message_id": number;
      "last_message_preview"?: (string) | (null);
      "last_timestamp": string;
      "name": string;
      "unread_count": number;
    };
    "InboxFileResponse": {
      "file_id": string;
    };
    "InboxImageDescriptionResponse": {
      "description": (string) | (null);
      "origin"?: components["schemas"]["MediaOrigin"];
      "reason": ("missing" | "failed") | (null);
      "source": ("vlm" | "emoji_catalog") | (null);
      "vlm_available"?: boolean;
    };
    "InboxOperationStatus": {
      "enabled": boolean;
      "reason"?: string;
    };
    "InboxPicture": {
      "account_id": string;
      "attachment": string;
      "conversation": string;
      "conversation_kind": string;
      "digest": (string) | (null);
      "id": (number) | (null);
      "index_status": "ready" | "disabled" | "retry" | "stale" | "missing";
      "kind": "inbox";
      "message_id": number;
      "origin"?: ("direct" | "exact" | "legacy") | (null);
      "platform": string;
      "position": number;
      "recipient_id": string;
      "source": null;
      "status": null;
      "temporary_group_id": (string) | (null);
      "text": string;
      "timestamp": string;
    };
    "InboxPokeResponse": {
      "accepted": boolean;
    };
    "InboxSentMediaResponse": {
      "availability": components["schemas"]["MediaAvailability"];
      "description": (string) | (null);
      "kind": "sticker" | "image";
      "origin": components["schemas"]["MediaOrigin"];
      "position": number;
    };
    "InboxTextResponse": {
      "message_id": string;
    };
    "InboxThreadMessageResponse": {
      "content": string;
      "id": number;
      "sender_group_level"?: (string) | (null);
      "sender_group_title"?: (string) | (null);
      "sent_media"?: Array<components["schemas"]["InboxSentMediaResponse"]>;
      "source": "inbox" | "timeline";
    } & Record<string, unknown>;
    "InboxThreadResponse": {
      "messages": Array<components["schemas"]["InboxThreadMessageResponse"]>;
      "next_before_id": (number) | (null);
      "next_before_source"?: ("timeline") | (null);
    };
    "IndexProgressItemResponse": {
      "eligible": (number) | (null);
      "established": (number) | (null);
      "kind": components["schemas"]["ProgressKind"];
      "route": (number) | (null);
      "state": components["schemas"]["ProgressState"];
    };
    "IndexProgressResponse": {
      "items": Array<components["schemas"]["IndexProgressItemResponse"]>;
    };
    "IndexedImage": {
      "account_id": string;
      "attachment": string;
      "conversation": string;
      "conversation_kind": string;
      "digest": (string) | (null);
      "id": number;
      "message_id": number;
      "origin"?: ("direct" | "exact" | "legacy") | (null);
      "platform": string;
      "position": number;
      "recipient_id": string;
      "temporary_group_id": (string) | (null);
      "text": (string) | (null);
      "timestamp": string;
    };
    "IndexedImagesResponse": {
      "enabled": boolean;
      "items": Array<components["schemas"]["IndexedImage"]>;
      "next_before": (number) | (null);
      "total": number;
    };
    "InstalledPluginStatus": {
      "compatible": boolean;
      "enabled": boolean;
      "error": (string) | (null);
      "manifest_version": string;
      "package_changed": boolean;
      "package_sha256": string;
      "source": "builtin" | "user";
      "trusted": boolean;
    };
    "InteractionResponse": {
      "days_since_bidirectional": (number) | (null);
      "neglect": number;
      "positive_judge_streak": number;
      "recent_reply_rate": (number) | (null);
      "reconciliation": boolean;
      "temperature": (number) | (null);
      "unanswered_outbound_streak": number;
    };
    "InvalidThemePack": {
      "directory": string;
      "errors": Array<string>;
      "id": string;
    };
    "JargonBatch": {
      "ids": Array<number>;
      "is_jargon": boolean;
    };
    "JargonClassification": {
      "entry_keys": Array<string>;
      "status": "confirmed" | "non_jargon";
    };
    "JargonClassificationResponse": {
      "changed": number;
      "status": components["schemas"]["JargonStatus"];
    };
    "JargonExport": {
      "count": number;
      "exported_at": string;
      "include_chat_info": false;
      "jargons": Array<components["schemas"]["ExportedJargon"]>;
      "success": true;
      "type": "maibot.jargon.export";
      "version": 1;
    };
    "JargonFields": {
      "content"?: (string) | (null);
      "created_by"?: ("AI" | "MANUAL") | (null);
      "is_enabled"?: (boolean) | (null);
      "is_global"?: (boolean) | (null);
      "is_jargon"?: (boolean) | (null);
      "meaning"?: (string) | (null);
      "session_id"?: (string) | (null);
      "session_ids"?: (Array<string>) | (null);
    };
    "JargonPackage": {
      "count": components["schemas"]["Count"];
      "exported_at": components["schemas"]["Text"];
      "include_chat_info"?: boolean;
      "jargons": Array<components["schemas"]["_Jargon"]>;
      "success"?: true;
      "type": "maibot.jargon.export";
      "version": 1;
    };
    "JargonReviewOutcome": {
      "evidence_count": number;
      "outcome": "passed" | "failed";
    };
    "JargonRow": {
      "chat_name": string;
      "chat_names": Array<string>;
      "content": string;
      "count": number;
      "created_by": "AI" | "MANUAL";
      "created_timestamp": (number) | (null);
      "entry_key": string;
      "id": number;
      "is_complete": boolean;
      "is_enabled": boolean;
      "is_global": boolean;
      "is_jargon": boolean;
      "is_legacy_empty_meaning": boolean;
      "is_removed": boolean;
      "jargon_status": components["schemas"]["JargonStatus"];
      "meaning": string;
      "session_id": string;
      "session_ids": Array<string>;
      "updated_timestamp": (number) | (null);
    };
    "JargonStatistics": {
      "chat_count": number;
      "complete_count": number;
      "confirmed_jargon": number;
      "confirmed_not_jargon": number;
      "disabled_count": number;
      "global_count": number;
      "manual_jargon": number;
      "pending": number;
      "top_chats": Record<string, number>;
      "total": number;
    };
    "JargonStatus": "candidate" | "confirmed" | "non_jargon";
    "JobCounts": {
      "cancelled": number;
      "failed": number;
      "queued": number;
      "running": number;
      "succeeded": number;
    };
    "JsonValue": unknown;
    "KeyChangeResponse": {
      "ok": boolean;
      "qq_reconnect_required"?: boolean;
      "restart_required": boolean;
    };
    "KeyCreatedResponse": {
      "id": string;
      "ok": boolean;
      "qq_reconnect_required"?: boolean;
      "restart_required": boolean;
    };
    "KeyMetadata": {
      "id": string;
      "kind": "password" | "api_key" | "other";
      "name": string;
    };
    "KeysResponse": {
      "entries": Array<components["schemas"]["KeyMetadata"]>;
      "names": Array<string>;
      "vault": "none" | "unreadable" | "ok";
    };
    "LabeledExpressionQualityRecord": {
      "actions": Array<[string, string]>;
      "detail": string;
      "id": number;
      "reason": components["schemas"]["ExpressionQualityReason"];
      "recorded_at": string;
      "scope": string;
      "source_label": string;
      "status": components["schemas"]["ExpressionQualityStatus"];
      "text": string;
    };
    "Lane": "new" | "historical";
    "LanguageBatch": {
      "chat_id"?: (string) | (null);
      "ids"?: (Array<number>) | (null);
      "include_chat_info"?: boolean;
      "is_global"?: boolean;
      "session_id"?: (string) | (null);
    };
    "LanguageCatalogEntry": {
      "cluster_display_version"?: string;
      "count": number;
      "created_at": (number) | (null);
      "created_by": ("AI" | "MANUAL") | (null);
      "detail": string;
      "entry_key": string;
      "evidence_ids": Array<number>;
      "example": string;
      "is_enabled": boolean;
      "is_removed": boolean;
      "jargon_status": (components["schemas"]["JargonStatus"]) | (null);
      "learning_source": (string) | (null);
      "original": ([string, string, string]) | (null);
      "package_source": (string) | (null);
      "pending_scope": boolean;
      "restricted_scope": (string) | (null);
      "review_status": (components["schemas"]["ExpressionReviewStatus"]) | (null);
      "scope_keys": Array<string>;
      "source_refs": Array<string>;
      "speakers": Array<string>;
      "text": string;
    };
    "LanguageExport": {
      "chat_id"?: (string) | (null);
      "ids"?: (Array<number>) | (null);
      "include_chat_info"?: boolean;
      "is_global"?: boolean;
    };
    "LanguageFields": {
      "detail": string;
      "example"?: string;
      "text": string;
    };
    "LanguageKind": "expression" | "jargon";
    "LanguagePackagePreview": {
      "can_recall": number;
      "can_save": number;
      "digest": string;
    };
    "LanguagePackageReceipt": {
      "added": number;
      "can_recall": (number) | (null);
      "skipped": number;
    };
    "LanguageProbeInput": {
      "messages": Array<components["schemas"]["ProbeMessage"]>;
      "reasoning_effort"?: "none" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max" | "default";
      "tools": Array<components["schemas"]["ProbeTool"]>;
    };
    "LastImpulseSnapshot": {
      "decided_at": string;
      "kind": components["schemas"]["ImpulseKind"];
      "label": string;
      "reason": string;
      "runner_up_kind": (components["schemas"]["ImpulseKind"]) | (null);
      "score": number;
    };
    "LearningBatch": {
      "entry_keys": Array<string>;
      "kind": components["schemas"]["LanguageKind"];
      "removed": boolean;
    };
    "LearningCatalogResponse": {
      "enabled": boolean;
      "items": Array<components["schemas"]["LanguageCatalogEntry"]>;
      "next_offset": (number) | (null);
      "total": number;
    };
    "LearningConversation": {
      "key": string;
      "label": string;
    };
    "LearningConversationsResponse": {
      "items": Array<components["schemas"]["LearningConversation"]>;
    };
    "LearningCreate": {
      "content": components["schemas"]["LanguageFields"];
      "kind": components["schemas"]["LanguageKind"];
    };
    "LearningCreateResponse": {
      "entry_key": string;
    };
    "LearningScopeResponse": {
      "after": Array<string>;
      "before": Array<string>;
      "confirmed": boolean;
    };
    "LearningScopeUpdate": {
      "confirm"?: boolean;
      "conversation_keys": Array<string>;
      "entry_key": string;
      "kind": components["schemas"]["LanguageKind"];
    };
    "LearningTextCandidate": {
      "description": string;
      "evidence": string;
      "title": string;
    };
    "LearningTextCandidates": {
      "candidates": Array<components["schemas"]["LearningTextCandidate"]>;
    };
    "LearningUpdate": {
      "content"?: (components["schemas"]["LanguageFields"]) | (null);
      "entry_key": string;
      "is_enabled"?: (boolean) | (null);
      "kind": components["schemas"]["LanguageKind"];
    };
    "LegacyBundleExportConflict": {
      "detail": string;
    };
    "LegacyConfirmation": {
      "db_path": string;
      "mappings": Array<components["schemas"]["LegacyMapping"]>;
    };
    "LegacyExpressionGroup": {
      "chat_type": null;
      "expression_count": number;
      "matched": boolean;
      "matched_chat_name": (string) | (null);
      "matched_session_id": (string) | (null);
      "matched_sessions": Array<components["schemas"]["LegacySession"]>;
      "old_chat_id": string;
      "platform": null;
      "target_id": null;
    };
    "LegacyExpressionImport": {
      "failed_count": number;
      "ignored_group_count": number;
      "imported_count": number;
      "message": string;
      "skipped_count": number;
      "success": true;
    };
    "LegacyExpressionPreview": {
      "db_path": string;
      "groups": Array<components["schemas"]["LegacyExpressionGroup"]>;
      "matched_count": number;
      "success": true;
      "total_count": number;
      "unmatched_count": number;
    };
    "LegacyInboxMessage": {
      "attachments": [];
      "components": [];
      "content": string;
      "direction": "incoming";
      "id": number;
      "mentioned": boolean;
      "platform": (string) | (null);
      "platform_message_id": (string) | (number) | (null);
      "quoted_message_id": (string) | (number) | (null);
      "sender_id": string;
      "sender_name": (string) | (null);
      "source": "timeline";
      "timestamp": string;
      "visibility": components["schemas"]["VisibilityScope"];
    };
    "LegacyLiveResource": {
      "_is_interest_change": boolean;
      "_source_fingerprint": null;
      "actor_label": string;
      "candidate_speaker": null;
      "evidence": Array<components["schemas"]["ResourceEvidence"]>;
      "first_person": null;
      "is_enabled": boolean;
      "is_recallable": boolean;
      "matched_by_name": boolean;
      "original_text": (string) | (null);
      "record_id": number;
      "recorded_at": (string) | (null);
      "relevance": (number) | (number);
      "requires_resource_recheck": boolean;
      "source": null;
      "sparse_score": number;
      "text": string;
      "time_precision": null;
    };
    "LegacyMapping": {
      "old_chat_id": string;
      "target_chat_id"?: (string) | (null);
      "target_chat_ids"?: Array<string>;
    };
    "LegacySession": {
      "chat_name": string;
      "session_id": string;
    };
    "LifecycleAction": "correct" | "enable" | "disable" | "freeze" | "unfreeze" | "protect" | "unprotect" | "remove" | "restore";
    "LifecycleOperation": {
      "action": string;
      "applied_at": string;
      "can_undo": boolean;
      "plan_id": string;
      "undone_at": (string) | (null);
    };
    "LifecyclePreview": {
      "action": components["schemas"]["LifecycleAction"];
      "source": string;
      "text"?: (string) | (null);
    };
    "LinkedPerson": {
      "accounts": Array<[string, string]>;
      "name": string;
      "person_id": number;
    };
    "ListedPlugin": {
      "backend_permissions": Array<string>;
      "backend_state": "none" | "unknown" | "starting" | "running" | "stopping" | "stopped" | "restarting" | "failed";
      "compatibility_error": (string) | (null);
      "compatible": boolean;
      "enabled": boolean;
      "manifest": components["schemas"]["PublicPluginManifest"];
      "manifest_version": string;
      "package_changed": boolean;
      "package_sha256": string;
      "readme": (string) | (null);
      "readme_error": (string) | (null);
      "source": "builtin" | "user";
      "trusted": boolean;
      "ui_compatible": boolean;
      "ui_error": (string) | (null);
    };
    "LiveCatalogResource": {
      "actor_label": string;
      "entry_id": number;
      "is_enabled": boolean;
      "is_recallable": boolean;
      "is_removed": boolean;
      "kind": "live";
      "labels": ["paragraphs" | "fact_claims" | "episodes"];
      "lived_episode"?: true;
      "original_text": (string) | (null);
      "record_id": number;
      "recorded_at": (string) | (null);
      "removal_version": string;
      "text": string;
    };
    "LiveImageExclusion": {
      "count": number;
      "reason": "current_turn" | "sender" | "stale" | "ineligible";
    };
    "LiveImageRecall": {
      "attempts": number;
      "elapsed_ms": number;
      "exact_candidates": number;
      "excluded": Array<components["schemas"]["LiveImageExclusion"]>;
      "fit_ms": number;
      "late": boolean;
      "planner": Array<string>;
      "planner_chars": number;
      "queries": number;
      "replyer": Array<string>;
      "replyer_chars": number;
      "reused": number;
      "status": "waiting" | "empty" | "ok" | "timeout" | "cancelled" | "failed" | "stale" | "budget" | "unavailable" | "disabled";
      "targets": number;
      "visual_candidates": number;
      "visual_status"?: "ready" | "stale" | "unavailable" | "cancelled";
    };
    "LiveMediaAttempt": {
      "caption_origins"?: Array<components["schemas"]["CaptionOrigin"]>;
      "dispatched": boolean;
      "high_detail_sent"?: number;
      "images_sent"?: number;
      "media_wait_ms"?: number;
      "model": string;
      "provider_ms"?: number;
      "skip_reason"?: components["schemas"]["MediaSkipReason"];
      "status": components["schemas"]["CallStatus"];
      "visual": boolean;
      "wait_outcome"?: components["schemas"]["MediaWaitOutcome"];
    };
    "LiveRoundBackground": {
      "cache_hit_count"?: number;
      "conversation": components["schemas"]["InboxConversationKeyResponse"];
      "duration_ms": (number) | (null);
      "image_count": number;
      "inference_count"?: number;
      "joined_count"?: number;
      "reason": string;
      "reason_code"?: "capacity";
      "round_id": number;
      "status": "running";
      "submission_sequence"?: number;
      "visibility": components["schemas"]["VisibilityScope"];
    };
    "LiveRoundCall": {
      "duration_ms": (number) | (null);
      "label": string;
      "media_attempts"?: Array<components["schemas"]["LiveMediaAttempt"]>;
      "model": string;
      "organ": string;
      "reason": string;
      "status": components["schemas"]["CallStatus"];
    };
    "LiveRoundResponse": {
      "active": boolean;
      "round": (components["schemas"]["LiveRoundSnapshot"]) | (null);
    };
    "LiveRoundSnapshot": {
      "background_images"?: components["schemas"]["LiveRoundBackground"];
      "background_only"?: true;
      "calls": Array<components["schemas"]["LiveRoundCall"]>;
      "conversation": (components["schemas"]["InboxConversationKeyResponse"]) | (null);
      "id": number;
      "image_recall"?: components["schemas"]["LiveImageRecall"];
      "image_submission_sequence"?: number;
      "stage_timings": components["schemas"]["LiveRoundTimings"];
      "started_at": (string) | (null);
      "suggestion": (components["schemas"]["LiveRoundSuggestion"]) | (null);
      "tools": Array<components["schemas"]["LiveRoundTool"]>;
      "total_end_to_end_ms"?: (number) | (null);
      "total_first_token_ms": (number) | (null);
    };
    "LiveRoundSuggestion": {
      "intent": string;
      "length": (string) | (null);
      "monologue": string;
      "reason": string;
      "should_reply": boolean;
    };
    "LiveRoundTimings": {
      "bookkeeping_ms"?: number;
      "channel_wait_ms"?: number;
      "context_ms"?: number;
      "debounce_ms"?: number;
      "expression_recall_ms"?: number;
      "first_delivery_ms"?: number;
      "gateway_wait_ms"?: number;
      "inbox_wait_ms"?: number;
      "last_delivery_ms"?: number;
      "media_wait_ms"?: number;
      "memory_recall_ms"?: number;
      "planner_ms"?: number;
      "replyer_ms"?: number;
      "split_ms"?: number;
    };
    "LiveRoundTool": {
      "action": string;
      "duration_ms": (number) | (null);
      "reason": string;
      "status": components["schemas"]["ToolStatus"];
    };
    "LocksRequest": {
      "behavior_style": boolean;
      "expression_style": boolean;
      "mutable": boolean;
    };
    "LoginRequest": {
      "password": string;
    };
    "LoginResponse": {
      "must_change_password": boolean;
    };
    "MarketplaceInstallResult": {
      "enabled": boolean;
      "manifest_version": string;
      "package_sha256": string;
      "plugin_id": string;
      "updated": boolean;
    };
    "MarketplacePackage": {
      "id": string;
      "installed": (components["schemas"]["InstalledPluginStatus"]) | (null);
      "latest_package_sha256": (string) | (null);
      "latest_version": (string) | (null);
      "name": string;
      "source": "official";
      "summary": string;
      "update_available": boolean;
      "versions": Array<components["schemas"]["MarketplaceRelease"]>;
    };
    "MarketplaceRelease": {
      "compatibility": components["schemas"]["PluginCompatibility"];
      "compatible": boolean;
      "download_url": string;
      "package_sha256": string;
      "permissions": components["schemas"]["MarketplaceScopes"];
      "size": (number) | (null);
      "version": string;
    };
    "MarketplaceResponse": {
      "configured": boolean;
      "plugins": Array<components["schemas"]["MarketplacePackage"]>;
    };
    "MarketplaceScopes": {
      "backend": Array<string>;
      "ui": Array<string>;
    };
    "MarketplaceUninstallResponse": {
      "plugin_id": string;
      "uninstalled": boolean;
    };
    "MediaAvailability": "ready" | "pending" | "unavailable";
    "MediaCatalogResponse": (components["schemas"]["EmojiCatalogResponse"]) | (components["schemas"]["ImageAssetsResponse"]);
    "MediaOrigin": "catalog" | "direct" | "exact" | "legacy" | "labels" | "none";
    "MediaSkipReason": "visual" | "disabled" | "serial" | "unavailable" | "unrelated" | "resolved" | "not_admitted" | "used" | "restart" | "deadline" | "failed";
    "MediaWaitOutcome": "waiting" | "ready" | "timed_out" | "skipped" | "invalidated" | "cancelled";
    "MemeImportResponse": {
      "imported": number;
    };
    "MemoCapacityReview": {
      "active_limit": number;
      "candidates": Array<components["schemas"]["MemoSummary"]>;
      "count": number;
      "saved_limit": number;
      "snapshot": string;
      "target_limit": number;
    };
    "MemoCreateBody": {
      "content": string;
    };
    "MemoListResponse": {
      "enabled": boolean;
      "items"?: Array<components["schemas"]["MemoSummary"]>;
      "max_items": number;
      "over_capacity": boolean;
    };
    "MemoSummary": {
      "content": string;
      "created_at": string;
      "id": number;
      "revision": number;
      "updated_at": string;
    };
    "MemoUpdateBody": {
      "content": string;
      "revision": number;
    };
    "MemoryBatch": {
      "removed": boolean;
      "targets": Array<components["schemas"]["MemoryTarget"]>;
    };
    "MemoryCatalogResponse": {
      "counts": Record<string, number>;
      "enabled": boolean;
      "has_legacy_removals"?: boolean;
      "items": (Array<(components["schemas"]["StoredCatalogResource"]) | (components["schemas"]["LiveCatalogResource"])>) | (Array<components["schemas"]["LegacyLiveResource"]>) | (Array<components["schemas"]["HistoricalResource"]>);
      "next_offset": (number) | (null);
      "total": number;
    };
    "MemoryChangeCount": {
      "changed": number;
    };
    "MemoryCorrectionsResponse": {
      "enabled": boolean;
      "items": Array<components["schemas"]["CorrectionOperation"]>;
      "next_offset": (number) | (null);
      "total": number;
    };
    "MemoryEventType": "profile_created" | "profile_updated" | "profile_snapshot" | "profile_override_set" | "person_merged" | "relation_frozen" | "delete_executed" | "delete_restored";
    "MemoryFlowItem": {
      "conversations": Array<string>;
      "event_type": components["schemas"]["MemoryEventType"];
      "recorded_at": (string) | (null);
      "source": (components["schemas"]["MemorySource"]) | (null);
      "summary": string;
    };
    "MemoryFlowResponse": {
      "conversations": Array<string>;
      "enabled": boolean;
      "end": (string) | (null);
      "items": Array<components["schemas"]["MemoryFlowItem"]>;
      "next_offset": (number) | (null);
      "production"?: components["schemas"]["MemoryProduction"];
      "start": (string) | (null);
      "total": number;
    };
    "MemoryHistoryResponse": {
      "items": Array<components["schemas"]["LifecycleOperation"]>;
      "total": number;
    };
    "MemoryInspectionCheck": {
      "count": number;
      "detail": string;
      "key": "disabled" | "removed" | "visibility_mismatch";
      "label": string;
    };
    "MemoryInspectionResponse": {
      "checked": number;
      "checks": Array<components["schemas"]["MemoryInspectionCheck"]>;
      "coverage": string;
    };
    "MemoryKind": "history" | "live";
    "MemoryOperationsResponse": {
      "enabled": boolean;
      "items": Array<components["schemas"]["MemoryRemovalOperation"]>;
      "next_offset": (number) | (null);
      "total": number;
    };
    "MemoryPlanResponse": {
      "plan_id": string;
      "source": components["schemas"]["MemorySource"];
      "state": components["schemas"]["MemoryState"];
      "status": "applied" | "undone";
    };
    "MemoryPreviewResponse": {
      "action": components["schemas"]["LifecycleAction"];
      "after_text": string;
      "before": components["schemas"]["MemoryState"];
      "before_text": string;
      "expires_at": string;
      "original_version": string;
      "plan_id": string;
      "source": components["schemas"]["MemorySource"];
      "state": components["schemas"]["MemoryState"];
    };
    "MemoryProduction": {
      "accepted_count": number;
      "completed_count": number;
      "last_success_at": (string) | (null);
      "oldest_eligible_at": (string) | (null);
      "paused_count": number;
      "pending_count": number;
    };
    "MemoryRemovalOperation": {
      "changed": number;
      "kind": "remove" | "restore" | "permanent";
      "occurred_at": string;
    };
    "MemoryRollbackResponse": {
      "rolled_back": boolean;
    };
    "MemorySource": {
      "instance": string;
      "key": Array<components["schemas"]["SourceValue"]>;
      "role": string;
      "table": string;
    };
    "MemoryState": {
      "edited_content": (string) | (null);
      "is_enabled": boolean;
      "is_frozen": boolean;
      "is_protected": boolean;
      "is_removed": boolean;
    };
    "MemoryStatus": "active" | "inactive" | "conflicted" | "superseded" | "retracted" | "deleted" | "missing";
    "MemoryTarget": {
      "entry_id": number;
      "kind": components["schemas"]["MemoryKind"];
    };
    "MemoryUpdate": {
      "entry_id": number;
      "is_enabled"?: (boolean) | (null);
      "kind": components["schemas"]["MemoryKind"];
      "text"?: (string) | (null);
    };
    "MemoryWorkReceipt": {
      "key": string;
      "revision": number;
      "state": components["schemas"]["State"];
    };
    "MemoryWorkResponse": {
      "accepted_count": number;
      "completed_count": number;
      "history"?: components["schemas"]["HistoryStatus"];
      "last_success_at": (string) | (null);
      "oldest_eligible_at": (string) | (null);
      "paused_count": number;
      "pending_count": number;
      "person_status": (string) | (null);
      "rows": Array<components["schemas"]["MemoryWorkRow"]>;
      "stages"?: components["schemas"]["StageCounts"];
      "status": string;
      "total": number;
    };
    "MemoryWorkRow": {
      "accepted_count": number;
      "attempts": number;
      "can_resume": boolean;
      "end": number;
      "field": string;
      "key": string;
      "lane": components["schemas"]["Lane"];
      "next_check": (string) | (null);
      "pending_count": number;
      "purpose": string;
      "reason": string;
      "revision": number;
      "scope": string;
      "stage": components["schemas"]["Stage"];
      "start": number;
      "state": components["schemas"]["State"];
      "updated_at": string;
    };
    "MidTermResponse": {
      "reflection_text": string;
      "rolling_text": string;
      "source_count": number;
      "state": "empty" | "pending" | "ready" | "stale" | "cleared" | "error";
      "updated_at": (string) | (null);
    };
    "ModelDefaults": {
      "context_window_tokens": (number) | (null);
      "enabled": boolean;
      "force_stream": boolean;
      "kind": "llm" | "embedding" | "image_embedding" | "transcription" | "reranker";
      "max_tokens": (number) | (null);
      "price_cache_in": (number) | (null);
      "price_in": (number) | (null);
      "price_out": (number) | (null);
      "price_periods": Array<components["schemas"]["PricePeriod"]>;
      "reasoning_levels": Array<"none" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max" | "default">;
      "send_temperature": boolean;
      "temperature": (number) | (null);
      "vision": boolean;
      "web_search": boolean;
    };
    "ModelEditorChoices": {
      "kinds": Array<"llm" | "embedding" | "image_embedding" | "transcription" | "reranker">;
      "protocols": Array<"openai" | "openai_responses" | "anthropic" | "gemini">;
      "reasoning_levels": Array<"none" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max" | "default">;
      "reasoning_off": components["schemas"]["ReasoningOffProtocols"];
      "strategies": Array<"sequential">;
    };
    "ModelEditorDefaults": {
      "models": components["schemas"]["ModelDefaults"];
      "organs": components["schemas"]["EditableOrgan"];
      "providers": components["schemas"]["ProviderDefaults"];
    };
    "ModelProbeCheck": {
      "capability": string;
      "error"?: string;
      "input": (components["schemas"]["LanguageProbeInput"]) | (components["schemas"]["EmbeddingProbeInput"]) | (components["schemas"]["TranscriptionProbeInput"]) | (components["schemas"]["RerankerProbeInput"]);
      "latency_ms"?: number;
      "reply": string;
      "sent": boolean;
    };
    "ModelProbeResponse": {
      "checks": Array<components["schemas"]["ModelProbeCheck"]>;
      "kind": "llm" | "embedding" | "image_embedding" | "transcription" | "reranker";
      "latency_ms": (number) | (null);
      "model": string;
      "provider": string;
    };
    "ModelsEditResponse": {
      "changed": boolean;
      "ok": boolean;
      "restart_required": boolean;
      "warnings": Array<string>;
    };
    "ModelsResponse": {
      "applied_organs"?: Array<string>;
      "applied_planner_context"?: components["schemas"]["AppliedPlannerContext"];
      "applied_vision_organs"?: Array<string>;
      "builtin_organs": Array<string>;
      "choices": components["schemas"]["ModelEditorChoices"];
      "config": components["schemas"]["EditableModelsConfig"];
      "defaults": components["schemas"]["ModelEditorDefaults"];
      "detected_context_windows": Record<string, number>;
      "eligible_models": Record<string, Array<string>>;
      "exists": boolean;
      "expression_rerank_enabled": boolean;
      "key_entries": Array<components["schemas"]["KeyMetadata"]>;
      "key_status": Record<string, boolean>;
      "language_curation_enabled": boolean;
      "local_expression_embedding"?: boolean;
      "organ_connections": Array<components["schemas"]["OrganConnection"]>;
      "planner_organ"?: string;
      "probe_capabilities": Record<string, Array<string>>;
      "warnings": Array<string>;
    };
    "Moderation": "off" | "mute" | "kick" | "kick_reject";
    "ModerationBody": {
      "expected": components["schemas"]["Moderation"];
      "level": components["schemas"]["Moderation"];
    };
    "MonitorIssueResponse": {
      "category": string;
      "count": number;
      "first_seen": string;
      "function": string;
      "impact": string;
      "key": string;
      "last_seen": string;
      "level": "error" | "warn";
      "module": string;
      "samples": Array<string>;
      "source": "model" | "channel" | "background" | "startup";
      "suggestion": string;
      "title": string;
    };
    "MonitorIssuesResponse": {
      "enabled": boolean;
      "items": Array<components["schemas"]["MonitorIssueResponse"]>;
      "log_readable": boolean;
      "truncated": boolean;
      "window": components["schemas"]["MonitorWindow"];
    };
    "MonitorWindow": {
      "from": string;
      "hours": number;
      "to": string;
    };
    "NoteBody": {
      "content": string;
      "expected_content"?: (string) | (null);
      "reason"?: string;
    };
    "OkResponse": {
      "ok": boolean;
    };
    "OpenPluginManager": {
      "kind": "open_plugins";
    };
    "OpenPluginRoute": {
      "kind": "open_route";
      "route": string;
    };
    "OrganConnection": {
      "kind": "call" | "return" | "relay";
      "label": string;
      "source": (string) | (null);
      "target": (string) | (null);
    };
    "OverviewResponse": {
      "background_images_running"?: boolean;
      "built_at": string;
      "current_task": string;
      "energy_level": (number) | (null);
      "energy_tier": string;
      "last_impulse"?: (components["schemas"]["LastImpulseSnapshot"]) | (null);
      "maintenance_paused": boolean;
      "memos"?: Array<components["schemas"]["MemoSummary"]>;
      "memos_enabled"?: boolean;
      "memos_max_items": number;
      "memos_over_capacity": boolean;
      "planner_ui_state"?: (components["schemas"]["PlannerUiState"]) | (null);
      "reply_reference": (components["schemas"]["ReplyReferenceResponse"]) | (null);
      "restart_required": boolean;
      "stale": boolean;
      "state_text": string;
      "subagents"?: (components["schemas"]["SubagentsSnapshot"]) | (null);
      "thinking": boolean;
      "thoughts"?: Array<components["schemas"]["ThoughtSummary"]>;
      "version": string;
      "vital_signs"?: (components["schemas"]["VitalSignsSnapshot"]) | (null);
      "working_memory_capacity": (number) | (null);
    };
    "OwnerConfirmation": {
      "challenge_id": string;
    };
    "OwnerGrant": {
      "id": string;
      "platform": string;
      "source": string;
    };
    "PackageInspection": {
      "groups": Array<"config" | "data" | "plugins" | "logs">;
      "id": string;
    };
    "PageSelection": {
      "offset": number;
      "reference": string;
    };
    "PendingImport": {
      "pending": true;
    };
    "PeopleOverviewCard": {
      "account_count": number;
      "accounts": Array<[string, string]>;
      "affinity": (number) | (null);
      "affinity_text": string;
      "first_seen": string;
      "is_robot": boolean;
      "is_user": boolean;
      "name": string;
      "person_id": number;
      "platform_count": number;
      "profile_summary": string;
      "robot_source": (string) | (null);
      "robot_verified": boolean;
      "special": boolean;
    };
    "PeopleOverviewResponse": {
      "can_change_special"?: boolean;
      "enabled": boolean;
      "others": Array<components["schemas"]["PeopleOverviewCard"]>;
      "robots": Array<components["schemas"]["PeopleOverviewCard"]>;
      "special": Array<components["schemas"]["PeopleOverviewCard"]>;
    };
    "PermanentRemoval": {
      "action": "permanently_remove";
      "confirmed_count": number;
      "targets": Array<components["schemas"]["ConfirmedMemory"]>;
    };
    "PersonChange": {
      "changed": boolean;
    };
    "PersonDetailResponse": {
      "accounts": Array<[string, string]>;
      "affinity": (number) | (null);
      "affinity_text": string;
      "clues": Array<string>;
      "first_seen": string;
      "is_robot": boolean;
      "is_user": boolean;
      "linked_persons": Array<components["schemas"]["LinkedPerson"]>;
      "links": Array<components["schemas"]["PersonLink"]>;
      "name": string;
      "person_id": number;
      "profile_platforms": Array<components["schemas"]["PlatformProfile"]>;
      "profile_refresh"?: (components["schemas"]["ProfileRefreshResponse"]) | (null);
      "profile_sections": Array<string>;
      "profile_summary": string;
      "robot_source": (string) | (null);
      "robot_verified": boolean;
      "social_ledger"?: components["schemas"]["SocialLedgerResponse"];
      "special": boolean;
    };
    "PersonLink": {
      "account_id": string;
      "direction": "outgoing" | "incoming";
      "owner_name": string;
      "owner_person_id": number;
      "platform": string;
    };
    "PersonLinkResponse": {
      "changed": boolean;
      "reason"?: string;
    };
    "PersonMarkResponse": {
      "changed": boolean;
      "reason": string;
    };
    "PersonReference": string;
    "PersonThreadResponse": {
      "id": number;
    };
    "PersonaFacts": {
      "alias_names": Array<string>;
      "birthday": string;
      "gender": string;
      "name": string;
    };
    "PersonaUser": {
      "accounts": Array<components["schemas"]["UserAccount"]>;
      "name": string;
    };
    "PicturesResponse": {
      "enabled": boolean;
      "items": Array<(components["schemas"]["ArchivedPicture"]) | (components["schemas"]["InboxPicture"])>;
      "next_offset": (number) | (null);
      "total": number;
    };
    "PlannerImageResponse": {
      "height"?: (number) | (null);
      "image_ref": string;
      "label": string;
      "mime": string;
      "position": number;
      "tier"?: ("high" | "thumbnail") | (null);
      "width"?: (number) | (null);
    };
    "PlannerToolGroup": {
      "mode": components["schemas"]["PlannerToolMode"];
      "tools": Array<components["schemas"]["PlannerToolResponse"]>;
    };
    "PlannerToolMode": "lobby" | "in_conversation" | "qq_group" | "qq_private" | "subagent";
    "PlannerToolResponse": {
      "description": string;
      "name": string;
      "parameters": components["schemas"]["RuntimeSchemaNode"];
    };
    "PlannerToolsResponse": {
      "planner_tool_groups": Array<components["schemas"]["PlannerToolGroup"]>;
      "tools": Array<components["schemas"]["PlannerToolResponse"]>;
    };
    "PlannerUiState": {
      "conversation_name": (string) | (null);
      "kind": (string) | (null);
      "mode": "lobby" | "in_conversation" | "idle";
      "platform": (string) | (null);
      "unread_total": number;
    };
    "PlatformProfile": {
      "platform": string;
      "summary": string;
    };
    "PluginActionItem": {
      "action": (components["schemas"]["OpenPluginRoute"]) | (components["schemas"]["OpenPluginManager"]) | (components["schemas"]["RefreshPluginStatus"]);
      "label": string;
    };
    "PluginActions": {
      "items": Array<components["schemas"]["PluginActionItem"]>;
      "type": "actions";
    };
    "PluginActivationResponse": {
      "description": components["schemas"]["PluginDescription"];
      "package_sha256": string;
    };
    "PluginBinding": {
      "binding": "incremental_updates";
      "label": string;
    };
    "PluginCommand": {
      "action": (components["schemas"]["OpenPluginRoute"]) | (components["schemas"]["OpenPluginManager"]) | (components["schemas"]["RefreshPluginStatus"]);
      "id": string;
      "label": string;
    };
    "PluginCompatibility": {
      "aureus": string;
    };
    "PluginDescription": {
      "commands": Array<components["schemas"]["PluginCommand"]>;
      "navigation": Array<components["schemas"]["PluginNavigation"]>;
      "panels": Array<components["schemas"]["PluginPanel"]>;
      "routes": Array<components["schemas"]["PluginRoute"]>;
      "schemaVersion": 1;
      "settings": Array<components["schemas"]["PluginSettings"]>;
    };
    "PluginFacts": {
      "items": Array<(components["schemas"]["PluginLiteral"]) | (components["schemas"]["PluginBinding"])>;
      "title": string;
      "type": "facts";
    };
    "PluginInterface": {
      "entry": string;
      "host": "declarative" | "react" | "iframe";
      "permissions": Array<"console.read">;
    };
    "PluginListResponse": {
      "errors": Array<components["schemas"]["PluginListingError"]>;
      "plugins": Array<components["schemas"]["ListedPlugin"]>;
    };
    "PluginListingError": {
      "id": string;
      "reason": string;
    };
    "PluginLiteral": {
      "label": string;
      "value": string;
    };
    "PluginNavigation": {
      "id": string;
      "label": string;
      "route": string;
    };
    "PluginPanel": {
      "id": string;
      "sections": Array<(components["schemas"]["PluginFacts"]) | (components["schemas"]["PluginText"]) | (components["schemas"]["PluginActions"])>;
      "slot": "plugins";
      "title": string;
    };
    "PluginRoute": {
      "id": string;
      "path": string;
      "sections": Array<(components["schemas"]["PluginFacts"]) | (components["schemas"]["PluginText"]) | (components["schemas"]["PluginActions"])>;
      "template": "resource" | "settings" | "status";
      "title": string;
    };
    "PluginSettings": {
      "id": string;
      "label": string;
      "sections": Array<(components["schemas"]["PluginFacts"]) | (components["schemas"]["PluginText"]) | (components["schemas"]["PluginActions"])>;
    };
    "PluginStateResponse": {
      "confirmed_at": string;
      "enabled": boolean;
      "manifest_version": string;
      "package_changed": boolean;
      "package_sha256": string;
      "plugin_id": string;
      "trusted": boolean;
    };
    "PluginText": {
      "text": string;
      "type": "text";
    };
    "PokeOperation": {
      "confirmed": true;
      "member"?: (number) | (null);
    };
    "PowerResponse": {
      "maintenance_paused": boolean;
    };
    "PrepareText": {
      "text": string;
    };
    "PreparedLearningText": {
      "chunks": Array<string>;
    };
    "PreviewBranches": {
      "graph": (number) | (null);
      "text": (number) | (null);
      "vector": null;
    };
    "PreviewCandidate": {
      "graph_rank": (number) | (null);
      "id": string;
      "rank": (number) | (null);
      "reason": "selected" | "count_limit" | "character_limit" | "zero_weight" | "duplicate" | "wrong_person" | "time" | "disabled" | "stale";
      "text_rank": (number) | (null);
    };
    "PreviewCoverage": {
      "complete": boolean;
      "revision": string;
    };
    "PreviewQuery": {
      "before_date"?: (components["schemas"]["CivilDate"]) | (null);
      "from_date"?: (components["schemas"]["CivilDate"]) | (null);
      "person"?: (components["schemas"]["PersonReference"]) | (null);
      "text": string;
    };
    "PricePeriod": {
      "end": string;
      "price_cache_in": number;
      "price_in": number;
      "price_out": number;
      "start": string;
    };
    "ProbeEmbeddingImage": {
      "image": string;
    };
    "ProbeImagePart": {
      "image_url": components["schemas"]["ProbeImageURL"];
      "type": "image_url";
    };
    "ProbeImageURL": {
      "url": string;
    };
    "ProbeMessage": {
      "content": (string) | (Array<(components["schemas"]["PromptTextPart"]) | (components["schemas"]["ProbeImagePart"])>);
      "role": "user";
    };
    "ProbeTool": {
      "function": components["schemas"]["PlannerToolResponse"];
      "type": "function";
    };
    "ProfileAliasUpdate": {
      "aliases": (Array<string>) | (null);
    };
    "ProfileAliasesResponse": {
      "effective_aliases": Array<string>;
      "local_aliases": (Array<string>) | (null);
      "original_aliases": Array<string>;
    };
    "ProfileCatalogEntry": {
      "can_edit_aliases": boolean;
      "entry_type": "profile";
      "id": number;
      "name": (string) | (null);
      "other_person_id": (number) | (null);
      "pending_reason": (string) | (null);
      "person_id": number;
      "record": components["schemas"]["HistoricalRecord"];
    };
    "ProfileCatalogResponse": {
      "enabled": boolean;
      "items": Array<components["schemas"]["ProfileCatalogEntry"]>;
      "next_offset": (number) | (null);
      "total": number;
    };
    "ProfileChange": {
      "applied_at": string;
      "can_undo": boolean;
      "id": string;
      "undone_at": (string) | (null);
    };
    "ProfileEdit": {
      "aliases"?: (Array<string>) | (null);
      "anchor"?: (number) | (null);
      "evidence"?: (Array<number>) | (null);
      "summary"?: (string) | (null);
    };
    "ProfileMaintenanceResponse": {
      "choices": Array<components["schemas"]["JsonValue"]>;
      "edit": components["schemas"]["ProfileOverrides"];
      "effective": components["schemas"]["EffectiveProfile"];
      "history": Array<components["schemas"]["ProfileChange"]>;
    };
    "ProfileOverrides": {
      "aliases": (Array<string>) | (null);
      "evidence": (Array<number>) | (null);
      "summary": (string) | (null);
    };
    "ProfilePreview": {
      "edit": components["schemas"]["ProfileEdit"];
      "source": string;
    };
    "ProfilePreviewResponse": {
      "after": components["schemas"]["EffectiveProfile"];
      "before": components["schemas"]["EffectiveProfile"];
      "choices": Array<components["schemas"]["JsonValue"]>;
      "plan_id": string;
      "version": string;
    };
    "ProfileRefreshResponse": {
      "current"?: components["schemas"]["ActiveProfileRevision"];
      "draft"?: components["schemas"]["ProfileRevision"];
      "pending"?: boolean;
    };
    "ProfileRevision": {
      "id": number;
      "recorded_at": string;
      "summary": string;
    };
    "ProgressKind": "expression" | "images" | "emoji_emotion" | "emoji_content" | "emoji_image" | "emoji_sample" | "knowledge" | "memory_semantic" | "memory_rerank";
    "ProgressState": "disabled" | "no_model" | "unavailable" | "on_demand" | "empty" | "missing" | "partial" | "complete";
    "PromptCatalogResponse": {
      "organs": Record<string, Array<string>>;
      "templates": Array<components["schemas"]["PromptTemplateResponse"]>;
    };
    "PromptImagePart": {
      "label": string;
      "type": "image";
    };
    "PromptMessageResponse": {
      "content": (string) | (Array<(components["schemas"]["PromptImagePart"]) | (components["schemas"]["PromptTextPart"])>);
      "role": string;
    };
    "PromptPreviewResponse": {
      "scenes": Array<components["schemas"]["PromptSceneResponse"]>;
    };
    "PromptSceneResponse": {
      "id": string;
      "label": string;
      "messages": Array<components["schemas"]["PromptMessageResponse"]>;
      "note": string;
    };
    "PromptTemplateResponse": {
      "customized": boolean;
      "editable": boolean;
      "key": string;
      "label": string;
      "source": string;
      "variables": Array<string>;
    };
    "PromptTextPart": {
      "text": string;
      "type": "text";
    };
    "PromptUpdate": {
      "source": string;
    };
    "ProviderCatalogResponse": {
      "models": Array<string>;
    };
    "ProviderDefaults": {
      "api_key_env": (string) | (null);
      "api_key_ref": (string) | (null);
      "base_url": (string) | (null);
      "first_token_timeout_seconds": number;
      "max_retry": number;
      "timeout_seconds": number;
    };
    "ProviderProbeResponse": {
      "latency_ms": number;
      "status": number;
    };
    "PseudoCliSnapshotResponse": {
      "active_scope": (string) | (null);
      "body_text": string;
      "full_screen_text": string;
      "has_newer": boolean;
      "has_older": boolean;
      "layers"?: Array<string>;
      "mode": "lobby" | "in_conversation" | "idle";
      "model_context_text": string;
      "page_index": number;
      "page_kind"?: ("lobby" | "conversation" | "qzone" | "idle") | (null);
      "pending_newer_count": number;
      "recall_dispatches"?: Array<components["schemas"]["RecallDispatchResponse"]>;
      "request_dispatched"?: boolean;
      "request_images"?: Array<components["schemas"]["PlannerImageResponse"]>;
      "request_source"?: string;
      "request_started_at"?: (string) | (null);
      "request_status"?: ("completed" | "failed" | "cancelled") | (null);
      "status_bar": string;
      "title_bar": string;
      "tools_by_category": Record<string, Array<components["schemas"]["PseudoCliToolResponse"]>>;
      "updated_at": string;
      "working_memory": components["schemas"]["PseudoCliWorkingMemoryResponse"];
    };
    "PseudoCliToolResponse": {
      "brief": string;
      "name": string;
    };
    "PseudoCliWorkingMemoryResponse": {
      "activities": Array<components["schemas"]["FocusActivityResponse"]>;
      "index_available"?: (boolean) | (null);
      "items": Array<components["schemas"]["FocusMemoryItemResponse"]>;
      "mid_term"?: (components["schemas"]["MidTermResponse"]) | (null);
      "monologues": Array<string>;
      "short_term"?: (components["schemas"]["ShortTermResponse"]) | (null);
      "summary": string;
    };
    "PublicPluginManifest": {
      "apiVersion": "1";
      "author"?: string;
      "category"?: string;
      "compatibility": components["schemas"]["PluginCompatibility"];
      "id": string;
      "license"?: string;
      "name": string;
      "repository"?: string;
      "summary"?: string;
      "ui": components["schemas"]["PluginInterface"];
      "version": string;
    };
    "Purpose": "live" | "history";
    "QQLinkConfirmation": {
      "account_id": string;
    };
    "QQLinkPreview": {
      "account_id": string;
      "challenge_id": string;
      "command": string;
      "effect": "legacy" | "transfer" | "manual" | "new";
      "expires_in": number;
    };
    "QQLinkRequest": {
      "account_id": string;
    };
    "QQStatus": {
      "account_id": string;
      "allowed_group_id": (string) | (null);
      "connected": boolean;
      "enabled": boolean;
      "last_error": (string) | (null);
    };
    "QQUnavailable": {
      "available": false;
      "connected": false;
      "enabled": false;
      "last_error": null;
    };
    "QualityOperation": {
      "action": components["schemas"]["ExpressionQualityAction"];
      "version"?: (string) | (null);
    };
    "QzoneAction": {
      "action_kind": string;
      "detail": string;
      "outcome": string;
      "recorded_at": string;
    };
    "QzoneFeed": {
      "author_name": string;
      "content": string;
      "feed_id": string;
      "first_seen_at": string;
      "liked_by_me": number;
      "published_at": (string) | (null);
    };
    "QzoneLimit": {
      "daily_limit": number;
      "enabled": boolean;
      "interval_seconds": number;
      "reason": string;
      "remaining": number;
      "wait_seconds": number;
    };
    "QzoneLimits": {
      "browse": components["schemas"]["QzoneLimit"];
      "comment": components["schemas"]["QzoneLimit"];
      "delete": components["schemas"]["QzoneLimit"];
      "like": components["schemas"]["QzoneLimit"];
      "post": components["schemas"]["QzoneLimit"];
    };
    "QzoneStatus": {
      "actions": Array<components["schemas"]["QzoneAction"]>;
      "browse_cooldown_seconds": number;
      "checked_at": string;
      "comment_enabled": boolean;
      "connected": boolean;
      "enabled": boolean;
      "feeds": Array<components["schemas"]["QzoneFeed"]>;
      "limits": components["schemas"]["QzoneLimits"];
      "post_enabled": boolean;
    };
    "QzoneUnavailable": {
      "actions": [];
      "available": false;
      "browse_cooldown_seconds": number;
      "comment_enabled": boolean;
      "connected": boolean;
      "enabled": boolean;
      "feeds": [];
      "post_enabled": boolean;
    };
    "Rating": "useful" | "not_useful";
    "ReadModelPending": {
      "detail": string;
    };
    "ReadModelResponse": {
      "built_at": string;
      "data": unknown;
      "stale": boolean;
      "version": number;
    };
    "ReadModelStatus": {
      "built_at": (string) | (null);
      "error": (string) | (null);
      "name": string;
      "stale": boolean;
      "status": string;
      "version": number;
    };
    "ReadModelSummary": {
      "built_at": (string) | (null);
      "count": number;
      "failed": number;
      "stale": boolean;
    };
    "ReasoningOffProtocols": {
      "anthropic": components["schemas"]["ReasoningOffSupport"];
      "gemini": components["schemas"]["ReasoningOffSupport"];
      "openai": components["schemas"]["ReasoningOffSupport"];
      "openai_responses": components["schemas"]["ReasoningOffSupport"];
    };
    "ReasoningOffSupport": {
      "hostname": string;
      "identifiers": Array<string>;
    };
    "RecallApplyResponse": {
      "ok": boolean;
      "restart_required": boolean;
      "saved": number;
    };
    "RecallCandidateResult": {
      "cases": Array<components["schemas"]["RecallCaseResult"]>;
      "empty_cases": number;
      "found_delta": number;
      "found_total": number;
      "is_running": boolean;
      "limit": number;
      "result_count_delta": number;
      "result_count_total": number;
    };
    "RecallCaseResult": {
      "found": Array<components["schemas"]["RecallMatch"]>;
      "missing": Array<string>;
      "result_count": number;
    };
    "RecallCompareResponse": {
      "coverage": string;
      "results": Array<components["schemas"]["RecallCandidateResult"]>;
      "revision": string;
      "running": number;
      "saved": number;
    };
    "RecallDispatchResponse": {
      "explicit": Array<string>;
      "natural": Array<string>;
      "sources": Array<string>;
      "task": "plan" | "reply";
    };
    "RecallFeedbackItem": {
      "key": string;
      "label": string;
      "rating": (components["schemas"]["Rating"]) | (null);
    };
    "RecallFeedbackUpdate": {
      "evidence_key": string;
      "rating": (components["schemas"]["Rating"]) | (null);
    };
    "RecallMatch": {
      "key": string;
      "rank": number;
    };
    "RecallPreview": {
      "branches": components["schemas"]["PreviewBranches"];
      "character_limit": number;
      "count_limit": number;
      "coverage": components["schemas"]["PreviewCoverage"];
      "projected_chars": number;
      "rejected": Array<components["schemas"]["PreviewCandidate"]>;
      "selected": Array<components["schemas"]["PreviewCandidate"]>;
      "state": "ready" | "disabled" | "no_terms" | "no_match";
      "terms": Array<string>;
    };
    "RecallRatingResponse": {
      "rating": (components["schemas"]["Rating"]) | (null);
    };
    "RecallSample": {
      "key": string;
      "text": string;
    };
    "RecallSamplesResponse": {
      "items": Array<components["schemas"]["RecallSample"]>;
      "total": number;
    };
    "RefreshPluginStatus": {
      "kind": "refresh_status";
    };
    "ReplyReferenceResponse": {
      "channel": unknown;
      "content": string;
      "time": string;
      "visibility": string;
    };
    "RerankerProbeInput": {
      "documents": Array<string>;
      "query": string;
      "top_n": number;
    };
    "ResourceEvidence": {
      "kind": string;
      "reference": string;
      "source": (components["schemas"]["MemorySource"]) | (null);
      "status": (components["schemas"]["MemoryStatus"]) | (null);
    };
    "ResourceRemoval": {
      "entry_keys": Array<string>;
      "removed": boolean;
    };
    "RestartResponse": {
      "instance": string;
    };
    "RestoreLockRequest": {
      "expected_locks"?: (components["schemas"]["LocksRequest"]) | (null);
      "layer": components["schemas"]["IdentityLayer"];
    };
    "RestoredLock": {
      "value": boolean;
    };
    "ResumeSummaryWork": {
      "reviewed": boolean;
      "revision": number;
    };
    "RobotChange": {
      "robot": boolean;
      "verified"?: boolean;
    };
    "RollbackBody": {
      "audit_id": number;
    };
    "RollbackRequest": {
      "layer": components["schemas"]["IdentityLayer"];
      "version_id": number;
    };
    "RunningJob": {
      "attempts": number;
      "id": number;
      "kind": string;
      "lease_until": (number) | (null);
      "priority": number;
    };
    "RuntimeConfigResponse": {
      "biochemical_sources": Record<string, string>;
      "chat_meme_glossary_count": number;
      "config": Record<string, unknown>;
      "exists": boolean;
      "no_default": Array<string>;
      "password_sections": Array<string>;
      "pending_runtime"?: Record<string, unknown>;
      "protected_resets"?: Array<string>;
      "readonly": Array<string>;
      "retention_warnings"?: Record<string, string>;
      "roleplay_mode"?: boolean;
      "schema": components["schemas"]["RuntimeSchemaNode"];
    };
    "RuntimeEditResponse": {
      "changed": Array<string>;
      "memos_removed"?: number;
      "ok": boolean;
      "restart_required": boolean;
    };
    "RuntimeFieldMetadata": {
      "choice_labels"?: (Record<string, string>) | (null);
      "depends_on"?: (string) | (null);
      "effect"?: "live" | "restart";
      "group"?: string;
      "hidden"?: boolean;
      "hint": string;
      "order"?: number;
      "readonly_reason"?: (string) | (null);
      "tab": string;
      "title": string;
    } & Record<string, unknown>;
    "RuntimeResetChange": {
      "after": unknown;
      "before": unknown;
      "key": string;
      "running": unknown;
    };
    "RuntimeResetPreview": {
      "changes": Array<components["schemas"]["RuntimeResetChange"]>;
      "memo_capacity"?: (components["schemas"]["MemoCapacityReview"]) | (null);
      "snapshot": string;
    };
    "RuntimeRestoreAllResponse": {
      "changed": Array<string>;
      "config": Record<string, unknown>;
      "memos_removed"?: number;
      "restart_required": boolean;
    };
    "RuntimeRestoreResponse": {
      "changed": boolean;
      "memos_removed"?: number;
      "restart_required": boolean;
      "value": unknown;
    };
    "RuntimeSchemaNode": {
      "$defs"?: Record<string, components["schemas"]["RuntimeSchemaNode"]>;
      "$ref"?: string;
      "anyOf"?: Array<components["schemas"]["RuntimeSchemaNode"]>;
      "const"?: (string) | (number) | (number);
      "default"?: unknown;
      "description"?: string;
      "enum"?: Array<(string) | (number) | (number)>;
      "exclusiveMaximum"?: (number) | (number);
      "exclusiveMinimum"?: (number) | (number);
      "maximum"?: (number) | (number);
      "minimum"?: (number) | (number);
      "properties"?: Record<string, components["schemas"]["RuntimeSchemaNode"]>;
      "required"?: Array<string>;
      "type"?: string;
      "x-aureus-meta"?: components["schemas"]["RuntimeFieldMetadata"];
    } & Record<string, unknown>;
    "Section": "occurrences" | "observations" | "links" | "similar";
    "Selection": {
      "before_date"?: (components["schemas"]["CivilDate"]) | (null);
      "conversation"?: (string) | (null);
      "from_date"?: (components["schemas"]["CivilDate"]) | (null);
      "mode": components["schemas"]["HistoryMode"];
      "person"?: (components["schemas"]["PersonReference"]) | (null);
    };
    "SessionLanguageDisable": {
      "scope": string;
    };
    "SessionLanguageDisabled": {
      "disabled_count": number;
      "expression_disabled_count": number;
      "jargon_disabled_count": number;
      "message": string;
      "scope": string;
      "success": true;
    };
    "SessionLearningBody": {
      "learning_enabled": boolean;
    };
    "SessionLearningUpdate": {
      "expected"?: (boolean) | (null);
      "learning_enabled": boolean;
    };
    "SessionNote": {
      "content": string;
      "created_at": string;
      "evidence_ref": string;
      "id": number;
      "reason": string;
      "scope_key": string;
      "source": string;
      "updated_at": string;
    };
    "SessionNoteAudit": {
      "action": string;
      "actor": string;
      "after_content": (string) | (null);
      "before_content": (string) | (null);
      "evidence_ref": string;
      "id": number;
      "note_id": (number) | (null);
      "reason": string;
      "recorded_at": string;
      "scope_key": string;
    };
    "SessionNoteReceipt": {
      "id": number;
    };
    "SessionSettingsResponse": {
      "audit": Array<components["schemas"]["SessionNoteAudit"]>;
      "enabled": boolean;
      "learning_enabled": boolean;
      "manual_prompt": string;
      "moderation": components["schemas"]["Moderation"];
      "notes": Array<components["schemas"]["SessionNote"]>;
      "notes_locked": boolean;
    };
    "SessionStatusResponse": {
      "bot_pronoun"?: string;
      "can_open_terminal"?: boolean;
      "incremental_updates"?: boolean;
      "last_crash"?: (components["schemas"]["CrashSummary"]) | (null);
      "must_change_password": boolean;
      "qq_link"?: boolean;
      "restart_instance"?: string;
    };
    "SettingsBody": {
      "enabled": boolean;
      "learning_enabled"?: boolean;
      "manual_prompt": string;
      "notes_locked": boolean;
    };
    "SettingsUpdate": {
      "enabled": boolean;
      "expected"?: (components["schemas"]["SettingsBody"]) | (null);
      "learning_enabled"?: boolean;
      "manual_prompt": string;
      "notes_locked": boolean;
    };
    "ShortTermResponse": {
      "activities": Array<components["schemas"]["FocusActivityResponse"]>;
      "as_of": string;
      "capacity": number;
      "groups": Array<components["schemas"]["ExperienceGroupResponse"]>;
      "has_older": boolean;
      "next_before": (string) | (null);
      "pending_groups": number;
      "retain": number;
      "source_count": number;
      "visible_groups": number;
    };
    "SimilarImage": {
      "account_id": string;
      "attachment": string;
      "conversation": string;
      "conversation_kind": string;
      "digest": (string) | (null);
      "id": number;
      "message_id": number;
      "origin"?: ("direct" | "exact" | "legacy") | (null);
      "platform": string;
      "position": number;
      "recipient_id": string;
      "score": number;
      "temporary_group_id": (string) | (null);
      "text": (string) | (null);
      "timestamp": string;
    };
    "SimilarImagesResponse": {
      "enabled": true;
      "items": Array<components["schemas"]["SimilarImage"]>;
      "next_before": null;
    };
    "SnowLumaStatus": {
      "console_url": (string) | (null);
      "enabled": boolean;
      "message": string;
      "restart_required": boolean;
      "running": boolean;
    };
    "SnowLumaSwitch": {
      "enabled": boolean;
    };
    "SocialEdge": {
      "evidence_ref": string;
      "person_a_id": number;
      "person_b_id": number;
      "relation_kind": "friendly" | "banter" | "conflict";
      "strength": number;
      "updated_at": string;
    };
    "SocialLedgerResponse": {
      "edges": Array<components["schemas"]["SocialEdge"]>;
      "interaction": components["schemas"]["InteractionResponse"];
      "open_threads": Array<components["schemas"]["TopicThread"]>;
    };
    "Source": "received" | "sent" | "forward" | "maibot" | "package";
    "SourceValue": (string) | (number) | (number) | (Record<string, string>);
    "SpecialChange": {
      "special": boolean;
    };
    "Stage": "pending" | "extracted" | "validated" | "deduplicated" | "committed";
    "StageCounts": {
      "accepted": number;
      "disabled": (number) | (null);
      "eligible": (number) | (null);
      "held": number;
      "recallable": (number) | (null);
      "rejected": number;
      "reserved": number;
    };
    "StartBackfill": {
      "space": string;
    };
    "StartHistory": {
      "confirmed_count": number;
      "reference": string;
    };
    "State": "pending" | "paused" | "committed" | "invalidated";
    "StoredCatalogResource": {
      "actor_label": string;
      "entry_id": (number) | (null);
      "evidence": Array<components["schemas"]["ResourceEvidence"]>;
      "is_enabled": boolean;
      "is_frozen"?: boolean;
      "is_protected"?: boolean;
      "is_recallable": boolean;
      "is_removed": boolean;
      "kind": "history" | "summary" | "summary_delta";
      "labels": ["paragraphs" | "fact_claims" | "episodes"];
      "original_text": (string) | (null);
      "person_key": (string) | (null);
      "received_at": (string) | (null);
      "recorded_at": (string) | (null);
      "removal_version": string;
      "source": components["schemas"]["MemorySource"];
      "status": components["schemas"]["MemoryStatus"];
      "text": string;
      "time_precision": (string) | (null);
      "valid_from": (string) | (null);
      "valid_to": (string) | (null);
    };
    "SubagentStatusItem": {
      "duration_ms": number;
      "finished_at": (string) | (null);
      "rounds": number;
      "started_at": string;
      "status": "running" | "completed" | "failed" | "timeout" | "cancelled";
      "task_id": string;
      "tool_calls": number;
    };
    "SubagentsSnapshot": {
      "active_count": number;
      "recent": Array<components["schemas"]["SubagentStatusItem"]>;
    };
    "SummaryFactDetail": {
      "actor_label": string;
      "entry_id": (number) | (null);
      "evidence": Array<components["schemas"]["ResourceEvidence"]>;
      "is_enabled": boolean;
      "is_recallable": boolean;
      "is_removed": boolean;
      "original_text": (string) | (null);
      "person_key": (string) | (null);
      "possible_duplicates": Array<number>;
      "received_at": (string) | (null);
      "recorded_at": (string) | (null);
      "source": components["schemas"]["MemorySource"];
      "source_id": string;
      "status": components["schemas"]["MemoryStatus"];
      "superseded_by": (number) | (null);
      "supports": Array<components["schemas"]["SupportGroup"]>;
      "text": string;
      "time_precision": (string) | (null);
      "valid_from": (string) | (null);
      "valid_to": (string) | (null);
    };
    "SupportGroup": {
      "evidence": Array<components["schemas"]["ResourceEvidence"]>;
      "observed_at": (string) | (null);
      "origin": components["schemas"]["FactOrigin"];
      "recorded_at": string;
      "status": components["schemas"]["MemoryStatus"];
    };
    "Text": string;
    "TextOperation": {
      "confirmed": true;
      "mention"?: (number) | (null);
      "quote"?: (number) | (null);
      "text": string;
    };
    "TextRequest": {
      "behavior_style"?: (string) | (null);
      "expression_style"?: (string) | (null);
      "immutable"?: (string) | (null);
      "mutable"?: (string) | (null);
    };
    "ThemeIcon": {
      "mode"?: "mask" | "image";
      "src": string;
    };
    "ThemePackActivation": {
      "pack_id": string;
    };
    "ThemePackCatalogResponse": {
      "active_id": string;
      "invalid_packs": Array<components["schemas"]["InvalidThemePack"]>;
      "packs": Array<components["schemas"]["ThemePackMetadata"]>;
    };
    "ThemePackMetadata": {
      "author": string;
      "description": string;
      "entry_css": Array<string>;
      "icons": Record<string, components["schemas"]["ThemeIcon"]>;
      "id": string;
      "modes": Array<"light" | "dark">;
      "motion_presets": Record<string, string>;
      "name": string;
      "schema_version": 1;
      "version": string;
    };
    "ThoughtKind": "follow_up" | "curiosity" | "share" | "personal";
    "ThoughtSummary": {
      "due_at": (string) | (null);
      "id": number;
      "kind": components["schemas"]["ThoughtKind"];
      "passion": number;
      "title": string;
    };
    "ThreadChange": {
      "record_id": number;
      "source_kind"?: "timeline" | "inbox";
      "topic": string;
      "ttl_days"?: (number) | (null);
    };
    "ThumbnailCacheStatistics": {
      "cache_dir": string;
      "coverage_percent": (number) | (number);
      "emoji_count": number;
      "success": true;
      "total_count": number;
      "total_size_mb": number;
    };
    "ThumbnailCleanup": {
      "cleaned_count": number;
      "kept_count": number;
      "message": string;
      "success": true;
    };
    "ThumbnailPreheat": {
      "failed_count": number;
      "generated_count": number;
      "message": string;
      "skipped_count": number;
      "success": true;
    };
    "TimelineContext": {
      "boundary_id": (number) | (null);
      "message_limit": number;
      "working_memory"?: boolean;
    };
    "TimelineItem": {
      "actor": components["schemas"]["ActorType"];
      "actor_id": string;
      "channel": string;
      "content": string;
      "event_type": string;
      "id": number;
      "metadata": Record<string, unknown>;
      "recall_feedback_available"?: boolean;
      "recall_feedback_reply_id"?: number;
      "round_id"?: number;
      "time": string;
      "visibility": components["schemas"]["VisibilityScope"];
    };
    "TimelineMonologue": {
      "content": string;
      "plan_id": number;
    };
    "TimelineOriginal": {
      "record": components["schemas"]["TimelineItem"];
    };
    "TimelinePage": {
      "background_images_running"?: boolean;
      "context": components["schemas"]["TimelineContext"];
      "has_more": boolean;
      "next_before_id": (number) | (null);
      "records": Array<components["schemas"]["TimelineItem"]>;
      "reply_monologues"?: Array<components["schemas"]["TimelineMonologue"]>;
      "since_id": number;
      "summary": Record<string, string>;
      "window_start": string;
    };
    "ToolStatus": "requested" | "completed" | "failed" | "rejected" | "not_run" | "cancelled";
    "TopicThread": {
      "created_at": string;
      "evidence_ref": string;
      "expires_at": string;
      "id": number;
      "person_id": number;
      "source_scope": string;
      "status": "open" | "fulfilled" | "expired" | "dismissed";
      "topic": string;
    };
    "TranscriptionProbeInput": {
      "file": string;
    };
    "TuningApply": {
      "candidate": components["schemas"]["_Limit"];
      "revision": string;
      "sample": components["schemas"]["TuningSample"];
    };
    "TuningCase": {
      "expected": Array<string>;
      "keywords": Array<string>;
    };
    "TuningSample": {
      "candidates": Array<components["schemas"]["_Limit"]>;
      "cases": Array<components["schemas"]["TuningCase"]>;
    };
    "TypingResponse": {
      "typing": boolean;
    };
    "UserAccount": {
      "id": string;
      "platform": string;
    };
    "UserRequest": {
      "accounts"?: Array<components["schemas"]["AccountRequest"]>;
      "name": string;
    };
    "ValidationError": {
      "ctx"?: Record<string, unknown>;
      "input"?: unknown;
      "loc": Array<(string) | (number)>;
      "msg": string;
      "type": string;
    };
    "VerifiedRobot": {
      "account_id": string;
      "platform": string;
      "verified": true;
    };
    "View": "assets" | "occurrences";
    "VisibilityScope": "private" | "user_only" | "group" | "public";
    "VisibleBound": {
      "conversation": string;
      "eligible": number;
      "end": number;
      "start": number;
    };
    "VitalSignsSnapshot": {
      "daily_quota"?: (number) | (null);
      "expression_pace"?: (number) | (null);
      "flow_high"?: boolean;
      "flow_level"?: (number) | (null);
      "global_boredom"?: (number) | (null);
      "global_boredom_high"?: boolean;
      "last_boredom_relief"?: (string) | (null);
      "month_remaining"?: (number) | (null);
      "optional_ceiling"?: (number) | (null);
    };
    "WorkbenchChat": {
      "account_id"?: string;
      "chat_id": string;
      "chat_name": string;
      "enable_learning": boolean;
      "expression_count": number;
      "is_group": boolean;
      "jargon_count": number;
      "learning_enabled"?: boolean;
      "platform": (string) | (null);
      "session_id": string;
      "settings_scope"?: string;
      "target_id"?: string;
      "use_expression": boolean;
    };
    "WorkbenchChats": {
      "data": Array<components["schemas"]["WorkbenchChat"]>;
      "success": true;
      "total": number;
    };
    "WorkbenchCluster": {
      "cluster_id": number;
      "embedding_profile_marker": string;
      "members": Array<components["schemas"]["WorkbenchMember"]>;
      "situation": string;
      "size": number;
    };
    "WorkbenchClusterList": {
      "clusters": Array<components["schemas"]["WorkbenchCluster"]>;
      "embedding_dimension": null;
      "embedding_model": null;
      "generated_at": null;
      "index_exists": boolean;
      "index_path": string;
      "limit": number;
      "next_offset": (number) | (null);
      "offset": number;
      "sample_count": number;
      "success": true;
      "total_clusters": number;
      "updated_at": null;
    };
    "WorkbenchClusterMembers": {
      "cluster": components["schemas"]["WorkbenchCluster"];
      "data": Array<components["schemas"]["WorkbenchMember"]>;
      "limit": number;
      "next_offset": (number) | (null);
      "offset": number;
      "success": true;
      "total_members": number;
    };
    "WorkbenchData_ExpressionRow_": {
      "data": components["schemas"]["ExpressionRow"];
      "success": true;
    };
    "WorkbenchData_ExpressionStatistics_": {
      "data": components["schemas"]["ExpressionStatistics"];
      "success": true;
    };
    "WorkbenchData_JargonRow_": {
      "data": components["schemas"]["JargonRow"];
      "success": true;
    };
    "WorkbenchData_JargonStatistics_": {
      "data": components["schemas"]["JargonStatistics"];
      "success": true;
    };
    "WorkbenchData_WorkbenchEmojiStatistics_": {
      "data": components["schemas"]["WorkbenchEmojiStatistics"];
      "success": true;
    };
    "WorkbenchData_WorkbenchEmojiVectors_": {
      "data": components["schemas"]["WorkbenchEmojiVectors"];
      "success": true;
    };
    "WorkbenchData_WorkbenchEmoji_": {
      "data": components["schemas"]["WorkbenchEmoji"];
      "success": true;
    };
    "WorkbenchDeletion": {
      "deleted_count": number;
      "message": string;
      "success": true;
    };
    "WorkbenchEmoji": {
      "description": string;
      "emoji_hash": string;
      "emotion": (string) | (null);
      "entry_key": string;
      "format": string;
      "full_path": string;
      "id": number;
      "is_banned": boolean;
      "is_registered": boolean;
      "is_removed": boolean;
      "last_used_time": (number) | (null);
      "query_count": number;
      "record_time": (number) | (number);
      "register_time": (number) | (null);
      "registration_block_reason": ("missing_description") | (null);
      "review": components["schemas"]["EmojiReview-Output"];
      "status": "discarded" | "adopted" | "known" | "unknown";
      "usage_count": number;
      "waiting_registration": boolean;
    };
    "WorkbenchEmojiBatchUpload": {
      "details": Array<(components["schemas"]["EmojiFileAccepted"]) | (components["schemas"]["EmojiFileRejected"])>;
      "failed": number;
      "message": string;
      "success": true;
      "total": number;
      "uploaded": number;
    };
    "WorkbenchEmojiDeletion": {
      "deleted_count": number;
      "failed_count": number;
      "failed_ids": Array<number>;
      "message": string;
      "success": true;
    };
    "WorkbenchEmojiReview": {
      "data": components["schemas"]["WorkbenchEmoji"];
      "is_registered": boolean;
      "message": string;
      "reason": (string) | (null);
      "success": true;
    };
    "WorkbenchEmojiStatistics": {
      "adopted": number;
      "banned": number;
      "candidate_count": number;
      "discarded": number;
      "formats": Record<string, number>;
      "known": number;
      "registered": number;
      "registration_limit": number;
      "removed": number;
      "review_auto_register": boolean;
      "top_used": [];
      "total": number;
      "unknown": number;
      "unregistered": number;
    };
    "WorkbenchEmojiUpload": {
      "created": boolean;
      "digest": string;
      "registered": boolean;
      "success": true;
    };
    "WorkbenchEmojiVectors": {
      "candidate_count": number;
      "vector_coverage": (components["schemas"]["EmojiVectorCoverage"]) | (null);
    };
    "WorkbenchGroups": {
      "data": [];
      "groups": [];
      "success": true;
    };
    "WorkbenchImport": {
      "failed_count": number;
      "imported_count": number;
      "message": string;
      "skipped_count": number;
      "success": true;
    };
    "WorkbenchJargonClassification": {
      "changed": number;
      "message": string;
      "success": true;
    };
    "WorkbenchMember": {
      "chat_id": (string) | (null);
      "chat_name": (string) | (null);
      "checked": boolean;
      "count": number;
      "id": number;
      "modified_by": ("ai" | "user") | (null);
      "situation": string;
      "style": string;
    };
    "WorkbenchPage_ExpressionRow_": {
      "data": Array<components["schemas"]["ExpressionRow"]>;
      "page": number;
      "page_size": number;
      "success": true;
      "total": number;
    };
    "WorkbenchPage_JargonRow_": {
      "data": Array<components["schemas"]["JargonRow"]>;
      "page": number;
      "page_size": number;
      "success": true;
      "total": number;
    };
    "WorkbenchPage_WorkbenchEmoji_": {
      "data": Array<components["schemas"]["WorkbenchEmoji"]>;
      "page": number;
      "page_size": number;
      "success": true;
      "total": number;
    };
    "WorkbenchRejection": {
      "detail": string;
    };
    "WorkbenchUpdate_ExpressionRow_": {
      "data": components["schemas"]["ExpressionRow"];
      "message": string;
      "success": true;
    };
    "WorkbenchUpdate_JargonRow_": {
      "data": components["schemas"]["JargonRow"];
      "message": string;
      "success": true;
    };
    "WorkbenchUpdate_WorkbenchEmoji_": {
      "data": components["schemas"]["WorkbenchEmoji"];
      "message": string;
      "success": true;
    };
    "WorkbenchVectorProgress": {
      "completed": number;
      "percent": number;
      "status": "disabled" | "unconfigured" | "waiting_profile" | "running" | "pending" | "completed";
      "total": number;
    };
    "WorkbenchVectorSpace": {
      "can_delete": false;
      "embedding_fingerprint": components["schemas"]["ExpressionEmbeddingFingerprint"];
      "last_used_at": null;
      "size_bytes": number;
      "space_id": string;
      "state": "syncing" | "active" | "saved";
      "vector_count": number;
    };
    "WorkbenchVectorSpaces": {
      "items": Array<components["schemas"]["WorkbenchVectorSpace"]>;
      "state": "syncing" | "failed" | "ready" | "empty";
      "success": true;
      "target_space_id"?: string;
    };
    "_Confirmation": {
      "password": string;
      "proposal_id": string;
    };
    "_ExportSelection": {
      "keys": Array<string>;
      "source_license": string;
    };
    "_Expression": {
      "aureus_source_chat_name"?: (components["schemas"]["Text"]) | (null);
      "checked"?: boolean;
      "content_list"?: components["schemas"]["Text"];
      "count"?: components["schemas"]["Count"];
      "create_time"?: (components["schemas"]["Text"]) | (null);
      "last_active_time"?: (components["schemas"]["Text"]) | (null);
      "modified_by"?: (components["schemas"]["Text"]) | (null);
      "situation": components["schemas"]["Text"];
      "style": components["schemas"]["Text"];
    };
    "_Jargon": {
      "aureus_jargon_source"?: (string) | (null);
      "aureus_jargon_status"?: ("candidate") | (null);
      "content": components["schemas"]["Text"];
      "count"?: components["schemas"]["Count"];
      "created_by"?: "manual" | "ai";
      "is_complete"?: boolean;
      "is_global"?: boolean;
      "is_jargon"?: boolean;
      "meaning"?: components["schemas"]["Text"];
      "targets"?: (Array<components["schemas"]["_Target"]>) | (null);
    };
    "_Limit": number;
    "_MarketplaceInstallRequest": {
      "package_sha256": string;
      "version": string;
    };
    "_MarketplaceUninstallRequest": {
      "package_sha256": string;
    };
    "_Member": {
      "description": string;
      "digest": string;
      "image": string;
      "source_license": string;
    };
    "_PluginActivation": {
      "manifest_version": string;
      "package_sha256": string;
      "source"?: "builtin" | "user";
    };
    "_PluginConfirmation": {
      "manifest_version": string;
      "package_sha256": string;
    };
    "_PluginEnabledRequest": {
      "enabled": boolean;
      "expected_package_sha256"?: (string) | (null);
    };
    "_Target": {
      "account_id"?: (components["schemas"]["Text"]) | (null);
      "count"?: components["schemas"]["Count"];
      "id": components["schemas"]["Text"];
      "platform": components["schemas"]["Text"];
      "scope"?: (components["schemas"]["Text"]) | (null);
      "type": "group" | "private";
    };
    "aureus__memory__emoji_types__EmojiReview": "unreviewed" | "approved" | "rejected";
    "aureus__web__learning_workbench_api__EmojiReview": {
      "verdict": "approved" | "rejected";
    };
  };
}

export interface ApiEndpoints {
  "GET /api/background/read-models/{name}": {
    path: {
      "name": string;
    };
    response: (components["schemas"]["ReadModelResponse"]) | (components["schemas"]["ReadModelPending"]);
    responseContent: "application/json";
  };
  "GET /api/background/status": {
    response: components["schemas"]["BackgroundStatusResponse"];
    responseContent: "application/json";
  };
  "GET /api/chat/typing": {
    response: components["schemas"]["TypingResponse"];
    responseContent: "application/json";
  };
  "GET /api/config": {
    response: components["schemas"]["RuntimeConfigResponse"];
    responseContent: "application/json";
  };
  "PUT /api/config": {
    body: {
      "changes": Record<string, unknown>;
      "confirm_retention"?: boolean;
      "expected"?: (Record<string, unknown>) | (null);
      "memo_capacity_snapshot"?: (string) | (null);
      "password"?: (string) | (null);
    };
    bodyContent: "application/json";
    response: components["schemas"]["RuntimeEditResponse"];
    responseContent: "application/json";
  };
  "POST /api/config/memos/preview": {
    body: {
      "max_items"?: (number) | (null);
      "restore_default"?: boolean;
    };
    bodyContent: "application/json";
    response: components["schemas"]["MemoCapacityReview"];
    responseContent: "application/json";
  };
  "POST /api/config/restore-default": {
    body: {
      "expected"?: (Record<string, unknown>) | (null);
      "field": string;
      "memo_capacity_snapshot"?: (string) | (null);
      "password"?: (string) | (null);
    };
    bodyContent: "application/json";
    response: components["schemas"]["RuntimeRestoreResponse"];
    responseContent: "application/json";
  };
  "POST /api/config/restore-defaults": {
    body: {
      "fields"?: (Array<string>) | (null);
      "memo_capacity_snapshot"?: (string) | (null);
      "password"?: (string) | (null);
      "protected"?: boolean;
      "snapshot": string;
    };
    bodyContent: "application/json";
    response: components["schemas"]["RuntimeRestoreAllResponse"];
    responseContent: "application/json";
  };
  "POST /api/config/restore-defaults/preview": {
    body: {
      "fields"?: (Array<string>) | (null);
      "password"?: (string) | (null);
      "protected"?: boolean;
    };
    bodyContent: "application/json";
    response: components["schemas"]["RuntimeResetPreview"];
    responseContent: "application/json";
  };
  "GET /api/config/timezones": {
    response: Array<string>;
    responseContent: "application/json";
  };
  "POST /api/crash/ack": {
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "GET /api/data-management/exports": {
    response: components["schemas"]["ExportHistory"];
    responseContent: "application/json";
  };
  "POST /api/data-management/exports": {
    body: components["schemas"]["ExportOptions"];
    bodyContent: "application/json";
    response: components["schemas"]["ExportItem"];
    responseContent: "application/json";
  };
  "GET /api/data-management/exports/{id}": {
    path: {
      "id": string;
    };
    response: Blob;
    responseContent: "application/zip";
  };
  "POST /api/data-management/import": {
    body: {
      "confirm": true;
      "groups": Array<"config" | "data" | "plugins" | "logs">;
      "id": string;
      "password": string;
    };
    bodyContent: "application/json";
    response: components["schemas"]["PendingImport"];
    responseContent: "application/json";
  };
  "POST /api/data-management/inspect": {
    body: Blob;
    bodyContent: "application/zip";
    response: components["schemas"]["PackageInspection"];
    responseContent: "application/json";
  };
  "GET /api/history": {
    query?: {
      "before_id"?: (number) | (null);
      "before_inbox_id"?: (number) | (null);
      "include_inbox"?: boolean;
      "limit"?: number;
      "replies_only"?: boolean;
      "since_id"?: (number) | (null);
    };
    response: Array<components["schemas"]["ChatHistoryMessage"]>;
    responseContent: "application/json";
  };
  "GET /api/inbox/conversations": {
    response: components["schemas"]["InboxCatalogResponse"];
    responseContent: "application/json";
  };
  "GET /api/inbox/conversations/avatar": {
    query: {
      "account_id": string;
      "kind": string;
      "platform": string;
      "recipient_id": string;
      "sender_id"?: (string) | (null);
      "temporary_group_id"?: (string) | (null);
    };
    response: Blob;
    responseContent: "image/gif" | "image/jpeg" | "image/png" | "image/webp";
  };
  "GET /api/inbox/history-cleanup": {
    query: {
      "account_id": string;
      "kind": string;
      "platform": string;
      "recipient_id": string;
      "temporary_group_id"?: (string) | (null);
    };
    response: components["schemas"]["InboxCleanupPreviewResponse"];
    responseContent: "application/json";
  };
  "POST /api/inbox/history-cleanup": {
    query: {
      "account_id": string;
      "kind": string;
      "platform": string;
      "recipient_id": string;
      "temporary_group_id"?: (string) | (null);
    };
    body: components["schemas"]["_Confirmation"];
    bodyContent: "application/json";
    response: components["schemas"]["InboxCleanupResponse"];
    responseContent: "application/json";
  };
  "GET /api/inbox/messages": {
    query: {
      "account_id": string;
      "before_id"?: (number) | (null);
      "before_source"?: "inbox" | "timeline";
      "kind": string;
      "limit"?: number;
      "page"?: (number) | (null);
      "platform": string;
      "recipient_id": string;
      "temporary_group_id"?: (string) | (null);
    };
    response: components["schemas"]["InboxThreadResponse"];
    responseContent: "application/json";
  };
  "GET /api/inbox/messages/{identifier}/avatar": {
    path: {
      "identifier": number;
    };
    query: {
      "account_id": string;
      "kind": string;
      "platform": string;
      "recipient_id": string;
      "temporary_group_id"?: (string) | (null);
    };
    response: Blob;
    responseContent: "image/gif" | "image/jpeg" | "image/png" | "image/webp";
  };
  "GET /api/inbox/messages/{identifier}/images/{position}": {
    path: {
      "identifier": number;
      "position": number;
    };
    query: {
      "account_id": string;
      "kind": string;
      "platform": string;
      "recipient_id": string;
      "temporary_group_id"?: (string) | (null);
      "view"?: "image" | "description";
    };
    response: (components["schemas"]["InboxImageDescriptionResponse"]) | (Blob);
    responseContent: "application/json" | "image/gif" | "image/jpeg" | "image/png" | "image/webp";
  };
  "GET /api/inbox/operations": {
    query: {
      "account_id": string;
      "kind": string;
      "platform": string;
      "recipient_id": string;
      "temporary_group_id"?: (string) | (null);
    };
    response: components["schemas"]["InboxOperationStatus"];
    responseContent: "application/json";
  };
  "POST /api/inbox/operations/file": {
    query: {
      "account_id": string;
      "confirmed": "yes";
      "kind": string;
      "name": string;
      "platform": string;
      "recipient_id": string;
      "temporary_group_id"?: (string) | (null);
    };
    response: components["schemas"]["InboxFileResponse"];
    responseContent: "application/json";
  };
  "POST /api/inbox/operations/poke": {
    query: {
      "account_id": string;
      "kind": string;
      "platform": string;
      "recipient_id": string;
      "temporary_group_id"?: (string) | (null);
    };
    body: components["schemas"]["PokeOperation"];
    bodyContent: "application/json";
    response: components["schemas"]["InboxPokeResponse"];
    responseContent: "application/json";
  };
  "POST /api/inbox/operations/text": {
    query: {
      "account_id": string;
      "kind": string;
      "platform": string;
      "recipient_id": string;
      "temporary_group_id"?: (string) | (null);
    };
    body: components["schemas"]["TextOperation"];
    bodyContent: "application/json";
    response: components["schemas"]["InboxTextResponse"];
    responseContent: "application/json";
  };
  "GET /api/inbox/typing": {
    query: {
      "account_id": string;
      "kind": string;
      "platform": string;
      "recipient_id": string;
      "temporary_group_id"?: (string) | (null);
    };
    response: components["schemas"]["TypingResponse"];
    responseContent: "application/json";
  };
  "GET /api/inbox/uncategorized": {
    query: {
      "before_id"?: (number) | (null);
      "limit"?: number;
      "page"?: (number) | (null);
      "source": "timeline" | "imported";
    };
    response: components["schemas"]["InboxArchivePage"];
    responseContent: "application/json";
  };
  "GET /api/keys": {
    response: components["schemas"]["KeysResponse"];
    responseContent: "application/json";
  };
  "POST /api/keys": {
    response: components["schemas"]["KeyCreatedResponse"];
    responseContent: "application/json";
  };
  "PUT /api/keys": {
    response: components["schemas"]["KeyChangeResponse"];
    responseContent: "application/json";
  };
  "POST /api/keys/remove": {
    response: components["schemas"]["KeyChangeResponse"];
    responseContent: "application/json";
  };
  "POST /api/keys/rename": {
    response: components["schemas"]["KeyChangeResponse"];
    responseContent: "application/json";
  };
  "POST /api/keys/update": {
    response: components["schemas"]["KeyChangeResponse"];
    responseContent: "application/json";
  };
  "GET /api/live-round": {
    query?: {
      "conversation"?: (string) | (null);
    };
    response: components["schemas"]["LiveRoundResponse"];
    responseContent: "application/json";
  };
  "POST /api/login": {
    body: components["schemas"]["LoginRequest"];
    bodyContent: "application/json";
    response: components["schemas"]["LoginResponse"];
    responseContent: "application/json";
  };
  "POST /api/logout": {
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "GET /api/marketplace": {
    response: components["schemas"]["MarketplaceResponse"];
    responseContent: "application/json";
  };
  "POST /api/marketplace/{plugin_id}/install": {
    path: {
      "plugin_id": string;
    };
    body: components["schemas"]["_MarketplaceInstallRequest"];
    bodyContent: "application/json";
    response: components["schemas"]["MarketplaceInstallResult"];
    responseContent: "application/json";
  };
  "POST /api/marketplace/{plugin_id}/uninstall": {
    path: {
      "plugin_id": string;
    };
    body: components["schemas"]["_MarketplaceUninstallRequest"];
    bodyContent: "application/json";
    response: components["schemas"]["MarketplaceUninstallResponse"];
    responseContent: "application/json";
  };
  "GET /api/memes/catalog": {
    response: components["schemas"]["CatalogStatus"];
    responseContent: "application/json";
  };
  "PUT /api/memes/catalog": {
    body: components["schemas"]["CatalogSettings"];
    bodyContent: "application/json";
    response: components["schemas"]["CatalogStatus"];
    responseContent: "application/json";
  };
  "POST /api/memes/catalog/update": {
    response: components["schemas"]["CatalogStatus"];
    responseContent: "application/json";
  };
  "POST /api/memes/import": {
    query: {
      "format": "json" | "csv";
    };
    response: components["schemas"]["MemeImportResponse"];
    responseContent: "application/json";
  };
  "GET /api/memos": {
    response: components["schemas"]["MemoListResponse"];
    responseContent: "application/json";
  };
  "POST /api/memos": {
    body: components["schemas"]["MemoCreateBody"];
    bodyContent: "application/json";
    response: components["schemas"]["MemoSummary"];
    responseContent: "application/json";
  };
  "DELETE /api/memos/{memo_id}": {
    path: {
      "memo_id": number;
    };
    query: {
      "revision": number;
    };
    response: void;
  };
  "PATCH /api/memos/{memo_id}": {
    path: {
      "memo_id": number;
    };
    body: components["schemas"]["MemoUpdateBody"];
    bodyContent: "application/json";
    response: components["schemas"]["MemoSummary"];
    responseContent: "application/json";
  };
  "GET /api/models": {
    response: components["schemas"]["ModelsResponse"];
    responseContent: "application/json";
  };
  "PUT /api/models": {
    response: components["schemas"]["ModelsEditResponse"];
    responseContent: "application/json";
  };
  "POST /api/models/catalog": {
    response: components["schemas"]["ProviderCatalogResponse"];
    responseContent: "application/json";
  };
  "POST /api/models/provider-test": {
    response: components["schemas"]["ProviderProbeResponse"];
    responseContent: "application/json";
  };
  "POST /api/models/test": {
    response: components["schemas"]["ModelProbeResponse"];
    responseContent: "application/json";
  };
  "GET /api/monitor/issues": {
    query?: {
      "hours"?: number;
      "level"?: ("") | ("error" | "warn");
      "limit"?: number;
      "source"?: ("") | ("model" | "channel" | "background" | "startup");
    };
    response: components["schemas"]["MonitorIssuesResponse"];
    responseContent: "application/json";
  };
  "GET /api/monitor/pseudo-cli": {
    query?: {
      "include_memory"?: boolean;
      "memory_before"?: (string) | (null);
    };
    response: components["schemas"]["PseudoCliSnapshotResponse"];
    responseContent: "application/json";
  };
  "GET /api/monitor/pseudo-cli/images/{image_ref}": {
    path: {
      "image_ref": string;
    };
    response: Blob;
    responseContent: "image/*";
  };
  "POST /api/open-config-folder": {
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "POST /api/open-plugins-folder": {
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "GET /api/organs/{organ}/index-progress": {
    path: {
      "organ": string;
    };
    response: components["schemas"]["IndexProgressResponse"];
    responseContent: "application/json";
  };
  "GET /api/organs/{organ}/planner-tools": {
    path: {
      "organ": string;
    };
    response: components["schemas"]["PlannerToolsResponse"];
    responseContent: "application/json";
  };
  "GET /api/organs/{organ}/prompt-preview": {
    path: {
      "organ": string;
    };
    response: components["schemas"]["PromptPreviewResponse"];
    responseContent: "application/json";
  };
  "GET /api/overview": {
    response: components["schemas"]["OverviewResponse"];
    responseContent: "application/json";
  };
  "POST /api/password": {
    body: components["schemas"]["ChangePasswordRequest"];
    bodyContent: "application/json";
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "GET /api/people/overview": {
    response: components["schemas"]["PeopleOverviewResponse"];
    responseContent: "application/json";
  };
  "POST /api/people/robots": {
    body: components["schemas"]["VerifiedRobot"];
    bodyContent: "application/json";
    response: components["schemas"]["PersonMarkResponse"];
    responseContent: "application/json";
  };
  "GET /api/people/{person_id}": {
    path: {
      "person_id": number;
    };
    response: components["schemas"]["PersonDetailResponse"];
    responseContent: "application/json";
  };
  "DELETE /api/people/{person_id}/links": {
    path: {
      "person_id": number;
    };
    query: {
      "account_id": string;
      "platform": string;
    };
    response: components["schemas"]["PersonLinkResponse"];
    responseContent: "application/json";
  };
  "POST /api/people/{person_id}/links": {
    path: {
      "person_id": number;
    };
    body: components["schemas"]["AccountLinkChange"];
    bodyContent: "application/json";
    response: components["schemas"]["PersonLinkResponse"];
    responseContent: "application/json";
  };
  "POST /api/people/{person_id}/profile-refresh/{version_id}/{action}": {
    path: {
      "action": "adopt" | "ignore" | "rollback";
      "person_id": number;
      "version_id": number;
    };
    response: components["schemas"]["PersonChange"];
    responseContent: "application/json";
  };
  "POST /api/people/{person_id}/robot": {
    path: {
      "person_id": number;
    };
    body: components["schemas"]["RobotChange"];
    bodyContent: "application/json";
    response: components["schemas"]["PersonMarkResponse"];
    responseContent: "application/json";
  };
  "POST /api/people/{person_id}/special": {
    path: {
      "person_id": number;
    };
    body: components["schemas"]["SpecialChange"];
    bodyContent: "application/json";
    response: components["schemas"]["PersonMarkResponse"];
    responseContent: "application/json";
  };
  "POST /api/people/{person_id}/threads": {
    path: {
      "person_id": number;
    };
    body: components["schemas"]["ThreadChange"];
    bodyContent: "application/json";
    response: components["schemas"]["PersonThreadResponse"];
    responseContent: "application/json";
  };
  "DELETE /api/people/{person_id}/threads/{thread_id}": {
    path: {
      "person_id": number;
      "thread_id": number;
    };
    query?: {
      "fulfilled"?: boolean;
    };
    response: components["schemas"]["PersonChange"];
    responseContent: "application/json";
  };
  "GET /api/plugins": {
    response: components["schemas"]["PluginListResponse"];
    responseContent: "application/json";
  };
  "POST /api/plugins/{plugin_id}/activate": {
    path: {
      "plugin_id": string;
    };
    body: components["schemas"]["_PluginActivation"];
    bodyContent: "application/json";
    response: components["schemas"]["PluginActivationResponse"];
    responseContent: "application/json";
  };
  "POST /api/plugins/{plugin_id}/confirm": {
    path: {
      "plugin_id": string;
    };
    body: components["schemas"]["_PluginConfirmation"];
    bodyContent: "application/json";
    response: components["schemas"]["PluginStateResponse"];
    responseContent: "application/json";
  };
  "POST /api/plugins/{plugin_id}/enabled": {
    path: {
      "plugin_id": string;
    };
    body: components["schemas"]["_PluginEnabledRequest"];
    bodyContent: "application/json";
    response: components["schemas"]["PluginStateResponse"];
    responseContent: "application/json";
  };
  "GET /api/plugins/{plugin_id}/readme-image": {
    path: {
      "plugin_id": string;
    };
    query: {
      "package_sha256": string;
      "path": string;
      "source": "builtin" | "user";
    };
    response: Blob;
    responseContent: "image/gif" | "image/jpeg" | "image/png" | "image/webp";
  };
  "POST /api/power/{action}": {
    path: {
      "action": string;
    };
    response: components["schemas"]["PowerResponse"];
    responseContent: "application/json";
  };
  "GET /api/prompts": {
    response: components["schemas"]["PromptCatalogResponse"];
    responseContent: "application/json";
  };
  "DELETE /api/prompts/{key}": {
    path: {
      "key": string;
    };
    response: components["schemas"]["PromptTemplateResponse"];
    responseContent: "application/json";
  };
  "PUT /api/prompts/{key}": {
    path: {
      "key": string;
    };
    body: components["schemas"]["PromptUpdate"];
    bodyContent: "application/json";
    response: components["schemas"]["PromptTemplateResponse"];
    responseContent: "application/json";
  };
  "DELETE /api/qq-link": {
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "POST /api/qq-link": {
    body: components["schemas"]["QQLinkRequest"];
    bodyContent: "application/json";
    response: components["schemas"]["QQLinkPreview"];
    responseContent: "application/json";
  };
  "POST /api/qq-link/confirm": {
    body?: (components["schemas"]["OwnerConfirmation"]) | (null);
    bodyContent: "application/json";
    response: components["schemas"]["QQLinkConfirmation"];
    responseContent: "application/json";
  };
  "GET /api/qq/status": {
    response: (components["schemas"]["QQStatus"]) | (components["schemas"]["QQUnavailable"]);
    responseContent: "application/json";
  };
  "GET /api/qzone/status": {
    response: (components["schemas"]["QzoneStatus"]) | (components["schemas"]["QzoneUnavailable"]);
    responseContent: "application/json";
  };
  "POST /api/resources/emoji": {
    response: components["schemas"]["EmojiUploadResponse"];
    responseContent: "application/json";
  };
  "PATCH /api/resources/emoji/batch": {
    body: components["schemas"]["ResourceRemoval"];
    bodyContent: "application/json";
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/emoji/integrity-preview": {
    response: components["schemas"]["EmojiIntegrityPreview"];
    responseContent: "application/json";
  };
  "POST /api/resources/emoji/materials/export": {
    body: components["schemas"]["_ExportSelection"];
    bodyContent: "application/json";
    response: components["schemas"]["EmojiMaterialPackage"];
    responseContent: "application/json";
  };
  "POST /api/resources/emoji/materials/import": {
    query?: {
      "confirmed"?: (string) | (null);
      "register"?: boolean;
    };
    response: components["schemas"]["EmojiMaterialReport"];
    responseContent: "application/json";
  };
  "POST /api/resources/emoji/replacement/confirm": {
    body: components["schemas"]["EmojiReplacementConfirm"];
    bodyContent: "application/json";
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/emoji/replacement/{incoming}": {
    path: {
      "incoming": string;
    };
    query?: {
      "offset"?: number;
    };
    response: components["schemas"]["EmojiReplacementOptionsResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/emoji/replacement/{incoming}/suggest": {
    path: {
      "incoming": string;
    };
    response: components["schemas"]["EmojiSuggestionResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/emoji/thumbnail-cache": {
    response: components["schemas"]["EmojiThumbnailCacheResponse"];
    responseContent: "application/json";
  };
  "PATCH /api/resources/emoji/{digest}": {
    path: {
      "digest": string;
    };
    body: components["schemas"]["EmojiUpdate"];
    bodyContent: "application/json";
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "PATCH /api/resources/emoji/{digest}/review": {
    path: {
      "digest": string;
    };
    body: components["schemas"]["EmojiReviewUpdate"];
    bodyContent: "application/json";
    response: components["schemas"]["EmojiReviewResult"];
    responseContent: "application/json";
  };
  "POST /api/resources/image-memory/changes/apply": {
    body: components["schemas"]["ImageMemoryApply"];
    bodyContent: "application/json";
    response: components["schemas"]["ChangeReceipt"];
    responseContent: "application/json";
  };
  "POST /api/resources/image-memory/changes/preview": {
    body: components["schemas"]["ImageMemoryChange"];
    bodyContent: "application/json";
    response: components["schemas"]["Impact"];
    responseContent: "application/json";
  };
  "POST /api/resources/image-memory/history/preview": {
    body: components["schemas"]["ImageMemoryHistorySelection"];
    bodyContent: "application/json";
    response: components["schemas"]["ImageHistoryPreview"];
    responseContent: "application/json";
  };
  "POST /api/resources/image-memory/history/start": {
    body: components["schemas"]["ImageMemoryHistoryStart"];
    bodyContent: "application/json";
    response: components["schemas"]["ImageHistoryJob"];
    responseContent: "application/json";
  };
  "POST /api/resources/image-memory/history/{key}/{action}": {
    path: {
      "action": "pause" | "resume" | "cancel";
      "key": string;
    };
    body: components["schemas"]["ControlHistory"];
    bodyContent: "application/json";
    response: components["schemas"]["ImageHistoryJob"];
    responseContent: "application/json";
  };
  "GET /api/resources/image-memory/items": {
    query?: {
      "availability"?: ("available" | "missing") | (null);
      "before_date"?: (components["schemas"]["CivilDate"]) | (null);
      "conversation"?: (components["schemas"]["Handle"]) | (null);
      "from_date"?: (components["schemas"]["CivilDate"]) | (null);
      "kind"?: (components["schemas"]["ImageKind"]) | (null);
      "limit"?: number;
      "offset"?: number;
      "q"?: string;
      "sender"?: (components["schemas"]["Handle"]) | (null);
      "source"?: (components["schemas"]["Source"]) | (null);
      "state"?: (components["schemas"]["ImageMemoryState"]) | (null);
      "view"?: components["schemas"]["View"];
    };
    response: components["schemas"]["ImageMemoryPage"];
    responseContent: "application/json";
  };
  "GET /api/resources/image-memory/items/{ref}": {
    path: {
      "ref": string;
    };
    query?: {
      "limit"?: number;
      "offset"?: number;
      "section"?: components["schemas"]["Section"];
    };
    response: components["schemas"]["ImageMemoryDetail"];
    responseContent: "application/json";
  };
  "POST /api/resources/image-memory/observations": {
    body: components["schemas"]["ImageMemoryEdit"];
    bodyContent: "application/json";
    response: components["schemas"]["ImageMemoryEdited"];
    responseContent: "application/json";
  };
  "GET /api/resources/image-memory/work": {
    query?: {
      "limit"?: number;
      "offset"?: number;
      "purpose"?: (components["schemas"]["Purpose"]) | (null);
      "state"?: ("pending" | "leased" | "done" | "deferred" | "stale" | "failed") | (null);
    };
    response: components["schemas"]["ImageMemoryProgress"];
    responseContent: "application/json";
  };
  "POST /api/resources/image-memory/work/{key}/resume": {
    path: {
      "key": string;
    };
    body: components["schemas"]["ImageMemoryRetry"];
    bodyContent: "application/json";
    response: components["schemas"]["ImageWorkEntry"];
    responseContent: "application/json";
  };
  "GET /api/resources/images": {
    query?: {
      "before"?: (number) | (null);
      "limit"?: number;
      "similar_to"?: (number) | (null);
    };
    response: (components["schemas"]["IndexedImagesResponse"]) | (components["schemas"]["SimilarImagesResponse"]);
    responseContent: "application/json";
  };
  "GET /api/resources/learning": {
    query?: {
      "authorized_conversation_key"?: string;
      "conversation_key"?: string;
      "jargon_status"?: (components["schemas"]["JargonStatus"]) | (null);
      "kind"?: components["schemas"]["LanguageKind"];
      "limit"?: number;
      "offset"?: number;
      "origin_conversation_key"?: string;
      "q"?: string;
      "recall"?: "" | "enabled" | "disabled";
      "removed"?: boolean;
      "shared"?: boolean;
    };
    response: components["schemas"]["LearningCatalogResponse"];
    responseContent: "application/json";
  };
  "PATCH /api/resources/learning": {
    body: components["schemas"]["LearningUpdate"];
    bodyContent: "application/json";
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/learning": {
    body: components["schemas"]["LearningCreate"];
    bodyContent: "application/json";
    response: components["schemas"]["LearningCreateResponse"];
    responseContent: "application/json";
  };
  "PATCH /api/resources/learning/batch": {
    body: components["schemas"]["LearningBatch"];
    bodyContent: "application/json";
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/learning/clusters": {
    query?: {
      "limit"?: number;
      "offset"?: number;
    };
    response: components["schemas"]["ExpressionClusters"];
    responseContent: "application/json";
  };
  "GET /api/resources/learning/clusters/detail": {
    query?: {
      "limit"?: number;
      "location"?: string;
      "offset"?: number;
    };
    response: components["schemas"]["ExpressionClusterDetail"];
    responseContent: "application/json";
  };
  "GET /api/resources/learning/clusters/grants": {
    query: {
      "entry_key": string;
    };
    response: (components["schemas"]["ClusterGrantDisabled"]) | (components["schemas"]["ClusterGrantSelection"]);
    responseContent: "application/json";
  };
  "PUT /api/resources/learning/clusters/grants": {
    response: components["schemas"]["ClusterGrantAcknowledgement"];
    responseContent: "application/json";
  };
  "PATCH /api/resources/learning/jargon/classification": {
    body: components["schemas"]["JargonClassification"];
    bodyContent: "application/json";
    response: components["schemas"]["JargonClassificationResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/learning/origins": {
    response: components["schemas"]["LearningConversationsResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/learning/package/{kind}": {
    path: {
      "kind": components["schemas"]["LanguageKind"];
    };
    response: (components["schemas"]["ExpressionPackage"]) | (components["schemas"]["JargonPackage"]);
    responseContent: "application/json";
  };
  "POST /api/resources/learning/package/{kind}": {
    path: {
      "kind": components["schemas"]["LanguageKind"];
    };
    query?: {
      "confirmed"?: (string) | (null);
    };
    response: (components["schemas"]["LanguagePackagePreview"]) | (components["schemas"]["LanguagePackageReceipt"]);
    responseContent: "application/json";
  };
  "GET /api/resources/learning/quality": {
    query?: {
      "end"?: (string) | (null);
      "limit"?: number;
      "offset"?: number;
      "scope"?: string;
      "start"?: (string) | (null);
      "status"?: (components["schemas"]["ExpressionQualityStatus"]) | (null);
    };
    response: components["schemas"]["ExpressionQualityPage"];
    responseContent: "application/json";
  };
  "POST /api/resources/learning/quality/{identifier}": {
    path: {
      "identifier": number;
    };
    body: components["schemas"]["QualityOperation"];
    bodyContent: "application/json";
    response: (components["schemas"]["ExpressionRescuePreview"]) | (components["schemas"]["ExpressionQualityReceipt"]);
    responseContent: "application/json";
  };
  "GET /api/resources/learning/scope": {
    response: components["schemas"]["LearningConversationsResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/learning/scope": {
    body: components["schemas"]["LearningScopeUpdate"];
    bodyContent: "application/json";
    response: components["schemas"]["LearningScopeResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/learning/vector-spaces": {
    response: components["schemas"]["ExpressionVectorSpaces"];
    responseContent: "application/json";
  };
  "POST /api/resources/learning/vector-spaces/backfill": {
    body: components["schemas"]["StartBackfill"];
    bodyContent: "application/json";
    response: components["schemas"]["ExpressionBackfillStarted"];
    responseContent: "application/json";
  };
  "DELETE /api/resources/learning/vector-spaces/backfill/{job}": {
    path: {
      "job": string;
    };
    response: components["schemas"]["ExpressionBackfillState"];
    responseContent: "application/json";
  };
  "GET /api/resources/media": {
    query?: {
      "format"?: components["schemas"]["EmojiFormat"];
      "kind"?: "emoji" | "image_assets";
      "limit"?: number;
      "offset"?: number;
      "q"?: string;
      "removed"?: boolean;
      "review"?: (components["schemas"]["aureus__memory__emoji_types__EmojiReview"]) | ("");
      "sort"?: "recent" | "most_used" | "most_collected" | "last_used";
      "status"?: "" | "registered" | "unregistered" | "known" | "unknown" | "banned";
    };
    response: components["schemas"]["MediaCatalogResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/media/{digest}": {
    path: {
      "digest": string;
    };
    query?: {
      "kind"?: "emoji" | "image_assets" | "image_memory";
    };
    response: Blob;
    responseContent: "image/bmp" | "image/gif" | "image/jpeg" | "image/png" | "image/tiff" | "image/webp";
  };
  "GET /api/resources/memory": {
    query?: {
      "category"?: "" | "messages" | "experiences" | "paragraphs" | "relations" | "fact_claims" | "episodes";
      "kind"?: "all" | "history" | "live";
      "limit"?: number;
      "offset"?: number;
      "q"?: string;
      "recall"?: "" | "enabled" | "disabled";
      "recoverable_only"?: boolean;
      "removed"?: boolean;
      "source_table"?: string;
      "status"?: "" | "active" | "inactive" | "conflicted" | "superseded" | "retracted" | "deleted" | "missing";
    };
    response: components["schemas"]["MemoryCatalogResponse"];
    responseContent: "application/json";
  };
  "PATCH /api/resources/memory": {
    body: components["schemas"]["MemoryUpdate"];
    bodyContent: "application/json";
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/backfill/preview": {
    body: (components["schemas"]["Selection"]) | (components["schemas"]["PageSelection"]);
    bodyContent: "application/json";
    response: (components["schemas"]["HistoryPlan"]) | (components["schemas"]["BoundsPage"]);
    responseContent: "application/json";
  };
  "POST /api/resources/memory/backfill/start": {
    body: components["schemas"]["StartHistory"];
    bodyContent: "application/json";
    response: components["schemas"]["HistoryJob"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/backfill/{id}/{action}": {
    path: {
      "action": "pause" | "resume" | "cancel";
      "id": string;
    };
    body: components["schemas"]["ControlHistory"];
    bodyContent: "application/json";
    response: components["schemas"]["HistoryJob"];
    responseContent: "application/json";
  };
  "PATCH /api/resources/memory/batch": {
    body: components["schemas"]["MemoryBatch"];
    bodyContent: "application/json";
    response: components["schemas"]["MemoryChangeCount"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/bundles": {
    query?: {
      "limit"?: number;
      "offset"?: number;
    };
    response: components["schemas"]["BundleListResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/bundles": {
    query?: {
      "mode"?: "merge" | "restore";
    };
    response: components["schemas"]["BundleInstallResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/bundles/export": {
    response: never;
  };
  "POST /api/resources/memory/bundles/export": {
    body: components["schemas"]["BundleExportSelection"];
    bodyContent: "application/json";
    response: Blob;
    responseContent: "application/zip";
  };
  "POST /api/resources/memory/bundles/export-preview": {
    body: components["schemas"]["BundleExportSelection"];
    bodyContent: "application/json";
    response: components["schemas"]["BundleExportPreviewResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/bundles/preview": {
    response: components["schemas"]["BundlePreviewResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/bundles/sources": {
    response: components["schemas"]["BundleSourcesResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/bundles/{installation_id}/download": {
    path: {
      "installation_id": string;
    };
    response: Blob;
    responseContent: "application/zip";
  };
  "POST /api/resources/memory/bundles/{installation_id}/{action}": {
    path: {
      "action": "uninstall" | "restore";
      "installation_id": string;
    };
    response: components["schemas"]["BundleStateResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/corrections": {
    query?: {
      "limit"?: number;
      "offset"?: number;
    };
    response: components["schemas"]["MemoryCorrectionsResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/corrections/{operation_id}/rollback": {
    path: {
      "operation_id": string;
    };
    response: components["schemas"]["MemoryRollbackResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/curation-reports": {
    query?: {
      "limit"?: number;
      "offset"?: number;
    };
    response: components["schemas"]["CurationReportsResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/facts/detail": {
    query: {
      "source": string;
    };
    response: components["schemas"]["SummaryFactDetail"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/facts/evidence": {
    body: components["schemas"]["EvidenceSelection"];
    bodyContent: "application/json";
    response: components["schemas"]["EvidenceText"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/flow": {
    query?: {
      "conversation"?: string;
      "end"?: (string) | (null);
      "event_type"?: (components["schemas"]["MemoryEventType"]) | (null);
      "hours"?: (number) | (null);
      "include_work"?: boolean;
      "key_only"?: boolean;
      "limit"?: number;
      "offset"?: number;
      "start"?: (string) | (null);
    };
    response: components["schemas"]["MemoryFlowResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/graph": {
    query?: {
      "limit"?: number;
      "neighbor_of"?: (string) | (null);
      "offset"?: number;
      "q"?: string;
    };
    response: components["schemas"]["GraphPageResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/graph/access": {
    response: components["schemas"]["GraphAcknowledgement"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/graph/detail": {
    query?: {
      "source"?: string;
    };
    response: components["schemas"]["GraphItem"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/graph/grants": {
    response: components["schemas"]["GraphGrantsResponse"];
    responseContent: "application/json";
  };
  "PUT /api/resources/memory/graph/grants/{batch_id}": {
    path: {
      "batch_id": string;
    };
    response: components["schemas"]["GraphAcknowledgement"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/inspection": {
    response: components["schemas"]["MemoryInspectionResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/maintenance/history": {
    query: {
      "limit"?: number;
      "offset"?: number;
      "source": string;
    };
    response: components["schemas"]["MemoryHistoryResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/maintenance/preview": {
    body: components["schemas"]["LifecyclePreview"];
    bodyContent: "application/json";
    response: components["schemas"]["MemoryPreviewResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/maintenance/{plan}/{operation}": {
    path: {
      "operation": string;
      "plan": string;
    };
    response: components["schemas"]["MemoryPlanResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/operations": {
    query?: {
      "limit"?: number;
      "offset"?: number;
    };
    response: components["schemas"]["MemoryOperationsResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/permanent-removal": {
    body: components["schemas"]["PermanentRemoval"];
    bodyContent: "application/json";
    response: components["schemas"]["MemoryChangeCount"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/recall-tuning/apply": {
    body: components["schemas"]["TuningApply"];
    bodyContent: "application/json";
    response: components["schemas"]["RecallApplyResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/recall-tuning/compare": {
    body: components["schemas"]["TuningSample"];
    bodyContent: "application/json";
    response: components["schemas"]["RecallCompareResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/recall-tuning/preview": {
    body: components["schemas"]["PreviewQuery"];
    bodyContent: "application/json";
    response: components["schemas"]["RecallPreview"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/recall-tuning/samples": {
    query?: {
      "limit"?: number;
      "offset"?: number;
      "q"?: string;
    };
    response: components["schemas"]["RecallSamplesResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/transfer": {
    response: Blob;
    responseContent: "application/x-ndjson";
  };
  "POST /api/resources/memory/transfer": {
    response: components["schemas"]["ArchiveImportResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/transfer/preview": {
    response: components["schemas"]["ArchivePreviewResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/memory/work": {
    query?: {
      "include_history"?: boolean;
      "include_stages"?: boolean;
      "limit"?: number;
      "offset"?: number;
      "state"?: (components["schemas"]["State"]) | (null);
    };
    response: components["schemas"]["MemoryWorkResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/memory/work/{key}/resume": {
    path: {
      "key": string;
    };
    body: components["schemas"]["ResumeSummaryWork"];
    bodyContent: "application/json";
    response: components["schemas"]["MemoryWorkReceipt"];
    responseContent: "application/json";
  };
  "GET /api/resources/pictures": {
    query?: {
      "availability"?: "" | "archived" | "reference";
      "limit"?: number;
      "offset"?: number;
      "q"?: string;
    };
    response: components["schemas"]["PicturesResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/profiles": {
    query?: {
      "include_versions"?: boolean;
      "limit"?: number;
      "offset"?: number;
      "q"?: string;
    };
    response: components["schemas"]["ProfileCatalogResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/profiles/maintenance": {
    query: {
      "source": string;
    };
    response: components["schemas"]["ProfileMaintenanceResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/profiles/maintenance/preview": {
    body: components["schemas"]["ProfilePreview"];
    bodyContent: "application/json";
    response: components["schemas"]["ProfilePreviewResponse"];
    responseContent: "application/json";
  };
  "POST /api/resources/profiles/maintenance/{plan}/{operation}": {
    path: {
      "operation": string;
      "plan": string;
    };
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "GET /api/resources/profiles/{profile_id}/aliases": {
    path: {
      "profile_id": number;
    };
    response: components["schemas"]["ProfileAliasesResponse"];
    responseContent: "application/json";
  };
  "PATCH /api/resources/profiles/{profile_id}/aliases": {
    path: {
      "profile_id": number;
    };
    body: components["schemas"]["ProfileAliasUpdate"];
    bodyContent: "application/json";
    response: components["schemas"]["ProfileAliasesResponse"];
    responseContent: "application/json";
  };
  "POST /api/restart": {
    response: components["schemas"]["RestartResponse"];
    responseContent: "application/json";
  };
  "PUT /api/sessions/{scope_key}/moderation": {
    path: {
      "scope_key": string;
    };
    body: components["schemas"]["ModerationBody"];
    bodyContent: "application/json";
    response: components["schemas"]["SessionSettingsResponse"];
    responseContent: "application/json";
  };
  "POST /api/sessions/{scope_key}/notes": {
    path: {
      "scope_key": string;
    };
    body: components["schemas"]["NoteBody"];
    bodyContent: "application/json";
    response: components["schemas"]["SessionNoteReceipt"];
    responseContent: "application/json";
  };
  "POST /api/sessions/{scope_key}/notes/rollback": {
    path: {
      "scope_key": string;
    };
    body: components["schemas"]["RollbackBody"];
    bodyContent: "application/json";
    response: components["schemas"]["SessionNoteReceipt"];
    responseContent: "application/json";
  };
  "DELETE /api/sessions/{scope_key}/notes/{note_id}": {
    path: {
      "note_id": number;
      "scope_key": string;
    };
    response: components["schemas"]["SessionNoteReceipt"];
    responseContent: "application/json";
  };
  "PUT /api/sessions/{scope_key}/notes/{note_id}": {
    path: {
      "note_id": number;
      "scope_key": string;
    };
    body: components["schemas"]["NoteBody"];
    bodyContent: "application/json";
    response: components["schemas"]["SessionNoteReceipt"];
    responseContent: "application/json";
  };
  "GET /api/sessions/{scope_key}/settings": {
    path: {
      "scope_key": string;
    };
    response: components["schemas"]["SessionSettingsResponse"];
    responseContent: "application/json";
  };
  "PATCH /api/sessions/{scope_key}/settings": {
    path: {
      "scope_key": string;
    };
    body: components["schemas"]["SessionLearningUpdate"];
    bodyContent: "application/json";
    response: components["schemas"]["SessionLearningBody"];
    responseContent: "application/json";
  };
  "PUT /api/sessions/{scope_key}/settings": {
    path: {
      "scope_key": string;
    };
    body: components["schemas"]["SettingsUpdate"];
    bodyContent: "application/json";
    response: components["schemas"]["SessionSettingsResponse"];
    responseContent: "application/json";
  };
  "GET /api/settings": {
    response: components["schemas"]["IdentitySettingsResponse"];
    responseContent: "application/json";
  };
  "PUT /api/settings": {
    body: components["schemas"]["EditRequest"];
    bodyContent: "application/json";
    response: components["schemas"]["IdentityChanges"];
    responseContent: "application/json";
  };
  "POST /api/settings/locks/restore-default": {
    body: components["schemas"]["RestoreLockRequest"];
    bodyContent: "application/json";
    response: components["schemas"]["RestoredLock"];
    responseContent: "application/json";
  };
  "POST /api/settings/rollback": {
    body: components["schemas"]["RollbackRequest"];
    bodyContent: "application/json";
    response: components["schemas"]["IdentityChanges"];
    responseContent: "application/json";
  };
  "POST /api/shutdown": {
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "GET /api/snowluma": {
    response: components["schemas"]["SnowLumaStatus"];
    responseContent: "application/json";
  };
  "PUT /api/snowluma": {
    body: components["schemas"]["SnowLumaSwitch"];
    bodyContent: "application/json";
    response: components["schemas"]["SnowLumaStatus"];
    responseContent: "application/json";
  };
  "GET /api/status": {
    response: components["schemas"]["SessionStatusResponse"];
    responseContent: "application/json";
  };
  "POST /api/terminal/open": {
    response: components["schemas"]["OkResponse"];
    responseContent: "application/json";
  };
  "GET /api/theme-packs": {
    response: components["schemas"]["ThemePackCatalogResponse"];
    responseContent: "application/json";
  };
  "GET /api/theme-packs/active": {
    response: components["schemas"]["ActiveThemePackResponse"];
    responseContent: "application/json";
  };
  "PUT /api/theme-packs/active": {
    body: components["schemas"]["ThemePackActivation"];
    bodyContent: "application/json";
    response: components["schemas"]["ActiveThemePackResponse"];
    responseContent: "application/json";
  };
  "POST /api/theme-packs/import": {
    body: components["schemas"]["Body_import_pack_api_theme_packs_import_post"];
    bodyContent: "multipart/form-data";
    response: components["schemas"]["ThemePackMetadata"];
    responseContent: "application/json";
  };
  "GET /api/theme-packs/template.zip": {
    response: Blob;
    responseContent: "application/zip";
  };
  "DELETE /api/theme-packs/{pack_id}": {
    path: {
      "pack_id": string;
    };
    response: void;
  };
  "GET /api/timeline": {
    query?: {
      "before_id"?: (string) | (null);
      "conversation"?: (string) | (null);
      "hours"?: string;
      "include_reply_monologues"?: boolean;
      "limit"?: string;
      "memory_record_id"?: (number) | (null);
      "since_id"?: (string) | (null);
      "types"?: string;
    };
    response: (components["schemas"]["TimelinePage"]) | (components["schemas"]["TimelineOriginal"]);
    responseContent: "application/json";
  };
  "GET /api/timeline/{reply_id}/recall-feedback": {
    path: {
      "reply_id": number;
    };
    response: Array<components["schemas"]["RecallFeedbackItem"]>;
    responseContent: "application/json";
  };
  "PATCH /api/timeline/{reply_id}/recall-feedback": {
    path: {
      "reply_id": number;
    };
    body: components["schemas"]["RecallFeedbackUpdate"];
    bodyContent: "application/json";
    response: components["schemas"]["RecallRatingResponse"];
    responseContent: "application/json";
  };
  "POST /api/webui/emoji/batch/delete": {
    body: components["schemas"]["EmojiBatch"];
    bodyContent: "application/json";
    response: components["schemas"]["WorkbenchEmojiDeletion"];
    responseContent: "application/json";
  };
  "POST /api/webui/emoji/batch/upload": {
    response: components["schemas"]["WorkbenchEmojiBatchUpload"];
    responseContent: "application/json";
  };
  "GET /api/webui/emoji/list": {
    query?: {
      "format"?: (string) | (null);
      "is_banned"?: (boolean) | (null);
      "is_registered"?: (boolean) | (null);
      "page"?: number;
      "page_size"?: number;
      "removed"?: boolean;
      "review"?: ("approved" | "rejected" | "unreviewed") | (null);
      "search"?: string;
      "sort_by"?: "recent" | "most_used" | "most_collected" | "last_used";
      "sort_order"?: "asc" | "desc";
      "status"?: (string) | (null);
    };
    response: components["schemas"]["WorkbenchPage_WorkbenchEmoji_"];
    responseContent: "application/json";
  };
  "GET /api/webui/emoji/stats/summary": {
    response: components["schemas"]["WorkbenchData_WorkbenchEmojiStatistics_"];
    responseContent: "application/json";
  };
  "GET /api/webui/emoji/stats/vector-coverage": {
    response: components["schemas"]["WorkbenchData_WorkbenchEmojiVectors_"];
    responseContent: "application/json";
  };
  "POST /api/webui/emoji/thumbnail-cache/cleanup": {
    response: components["schemas"]["ThumbnailCleanup"];
    responseContent: "application/json";
  };
  "DELETE /api/webui/emoji/thumbnail-cache/clear": {
    response: components["schemas"]["ThumbnailCleanup"];
    responseContent: "application/json";
  };
  "POST /api/webui/emoji/thumbnail-cache/preheat": {
    query?: {
      "limit"?: number;
    };
    response: components["schemas"]["ThumbnailPreheat"];
    responseContent: "application/json";
  };
  "GET /api/webui/emoji/thumbnail-cache/stats": {
    response: components["schemas"]["ThumbnailCacheStatistics"];
    responseContent: "application/json";
  };
  "POST /api/webui/emoji/upload": {
    body: components["schemas"]["Body_upload_emoji_api_webui_emoji_upload_post"];
    bodyContent: "multipart/form-data";
    response: components["schemas"]["WorkbenchEmojiUpload"];
    responseContent: "application/json";
  };
  "DELETE /api/webui/emoji/{identifier}": {
    path: {
      "identifier": number;
    };
    response: components["schemas"]["WorkbenchEmojiDeletion"];
    responseContent: "application/json";
  };
  "GET /api/webui/emoji/{identifier}": {
    path: {
      "identifier": number;
    };
    response: components["schemas"]["WorkbenchData_WorkbenchEmoji_"];
    responseContent: "application/json";
  };
  "PATCH /api/webui/emoji/{identifier}": {
    path: {
      "identifier": number;
    };
    body: components["schemas"]["EmojiFields"];
    bodyContent: "application/json";
    response: components["schemas"]["WorkbenchUpdate_WorkbenchEmoji_"];
    responseContent: "application/json";
  };
  "POST /api/webui/emoji/{identifier}/ban": {
    path: {
      "identifier": number;
    };
    response: components["schemas"]["WorkbenchUpdate_WorkbenchEmoji_"];
    responseContent: "application/json";
  };
  "POST /api/webui/emoji/{identifier}/register": {
    path: {
      "identifier": number;
    };
    response: components["schemas"]["WorkbenchUpdate_WorkbenchEmoji_"];
    responseContent: "application/json";
  };
  "PATCH /api/webui/emoji/{identifier}/review": {
    path: {
      "identifier": number;
    };
    body: components["schemas"]["aureus__web__learning_workbench_api__EmojiReview"];
    bodyContent: "application/json";
    response: components["schemas"]["WorkbenchEmojiReview"];
    responseContent: "application/json";
  };
  "GET /api/webui/emoji/{identifier}/thumbnail": {
    path: {
      "identifier": number;
    };
    query?: {
      "original"?: boolean;
    };
    response: (Blob) | (void);
    responseContent: "image/gif" | "image/jpeg" | "image/png" | "image/webp" | null;
  };
  "POST /api/webui/expression/": {
    body: components["schemas"]["ExpressionFields"];
    bodyContent: "application/json";
    response: components["schemas"]["WorkbenchUpdate_ExpressionRow_"];
    responseContent: "application/json";
  };
  "POST /api/webui/expression/batch/delete": {
    body: components["schemas"]["LanguageBatch"];
    bodyContent: "application/json";
    response: components["schemas"]["WorkbenchDeletion"];
    responseContent: "application/json";
  };
  "GET /api/webui/expression/chat-targets": {
    response: components["schemas"]["WorkbenchChats"];
    responseContent: "application/json";
  };
  "GET /api/webui/expression/chats": {
    response: components["schemas"]["WorkbenchChats"];
    responseContent: "application/json";
  };
  "POST /api/webui/expression/clear": {
    body: Record<string, string>;
    bodyContent: "application/json";
    response: never;
  };
  "GET /api/webui/expression/clusters": {
    query?: {
      "limit"?: number;
      "multi_only"?: boolean;
      "offset"?: number;
      "search"?: string;
    };
    response: components["schemas"]["WorkbenchClusterList"];
    responseContent: "application/json";
  };
  "GET /api/webui/expression/clusters/{cluster_id}/members": {
    path: {
      "cluster_id": number;
    };
    query: {
      "limit"?: number;
      "offset"?: number;
      "profile_marker": string;
    };
    response: components["schemas"]["WorkbenchClusterMembers"];
    responseContent: "application/json";
  };
  "POST /api/webui/expression/export": {
    body: components["schemas"]["LanguageExport"];
    bodyContent: "application/json";
    response: components["schemas"]["ExpressionExport"];
    responseContent: "application/json";
  };
  "GET /api/webui/expression/groups": {
    response: components["schemas"]["WorkbenchGroups"];
    responseContent: "application/json";
  };
  "POST /api/webui/expression/import": {
    response: components["schemas"]["WorkbenchImport"];
    responseContent: "application/json";
  };
  "POST /api/webui/expression/legacy-import/import": {
    body: components["schemas"]["LegacyConfirmation"];
    bodyContent: "application/json";
    response: components["schemas"]["LegacyExpressionImport"];
    responseContent: "application/json";
  };
  "POST /api/webui/expression/legacy-import/preview": {
    response: never;
  };
  "POST /api/webui/expression/legacy-import/preview-file": {
    body: components["schemas"]["Body_legacy_preview_api_webui_expression_legacy_import_preview_file_post"];
    bodyContent: "multipart/form-data";
    response: components["schemas"]["LegacyExpressionPreview"];
    responseContent: "application/json";
  };
  "GET /api/webui/expression/list": {
    query?: {
      "chat_id"?: string;
      "chat_ids"?: (Array<string>) | (null);
      "is_complete"?: (boolean) | (null);
      "is_global"?: (boolean) | (null);
      "is_jargon"?: (boolean) | (null);
      "jargon_status"?: (string) | (null);
      "page"?: number;
      "page_size"?: number;
      "removed"?: boolean;
      "search"?: string;
      "session_id"?: string;
      "session_ids"?: (Array<string>) | (null);
      "sort_by"?: "time" | "time_asc" | "created" | "created_asc";
    };
    response: components["schemas"]["WorkbenchPage_ExpressionRow_"];
    responseContent: "application/json";
  };
  "GET /api/webui/expression/runtime/vectors/spaces": {
    response: components["schemas"]["WorkbenchVectorSpaces"];
    responseContent: "application/json";
  };
  "GET /api/webui/expression/stats/summary": {
    response: components["schemas"]["WorkbenchData_ExpressionStatistics_"];
    responseContent: "application/json";
  };
  "GET /api/webui/expression/vector-build-progress": {
    response: components["schemas"]["WorkbenchVectorProgress"];
    responseContent: "application/json";
  };
  "DELETE /api/webui/expression/{identifier}": {
    path: {
      "identifier": number;
    };
    response: components["schemas"]["WorkbenchDeletion"];
    responseContent: "application/json";
  };
  "GET /api/webui/expression/{identifier}": {
    path: {
      "identifier": number;
    };
    response: components["schemas"]["WorkbenchData_ExpressionRow_"];
    responseContent: "application/json";
  };
  "PATCH /api/webui/expression/{identifier}": {
    path: {
      "identifier": number;
    };
    body: components["schemas"]["ExpressionFields"];
    bodyContent: "application/json";
    response: components["schemas"]["WorkbenchUpdate_ExpressionRow_"];
    responseContent: "application/json";
  };
  "POST /api/webui/jargon/": {
    body: components["schemas"]["JargonFields"];
    bodyContent: "application/json";
    response: components["schemas"]["WorkbenchUpdate_JargonRow_"];
    responseContent: "application/json";
  };
  "POST /api/webui/jargon/batch/delete": {
    body: components["schemas"]["LanguageBatch"];
    bodyContent: "application/json";
    response: components["schemas"]["WorkbenchDeletion"];
    responseContent: "application/json";
  };
  "POST /api/webui/jargon/batch/set-jargon": {
    body: components["schemas"]["JargonBatch"];
    bodyContent: "application/json";
    response: components["schemas"]["WorkbenchJargonClassification"];
    responseContent: "application/json";
  };
  "GET /api/webui/jargon/chat-targets": {
    response: components["schemas"]["WorkbenchChats"];
    responseContent: "application/json";
  };
  "GET /api/webui/jargon/chats": {
    response: components["schemas"]["WorkbenchChats"];
    responseContent: "application/json";
  };
  "POST /api/webui/jargon/clear": {
    body: Record<string, string>;
    bodyContent: "application/json";
    response: never;
  };
  "POST /api/webui/jargon/export": {
    body: components["schemas"]["LanguageExport"];
    bodyContent: "application/json";
    response: components["schemas"]["JargonExport"];
    responseContent: "application/json";
  };
  "GET /api/webui/jargon/groups": {
    response: components["schemas"]["WorkbenchGroups"];
    responseContent: "application/json";
  };
  "POST /api/webui/jargon/import": {
    response: components["schemas"]["WorkbenchImport"];
    responseContent: "application/json";
  };
  "GET /api/webui/jargon/list": {
    query?: {
      "chat_id"?: string;
      "chat_ids"?: (Array<string>) | (null);
      "is_complete"?: (boolean) | (null);
      "is_global"?: (boolean) | (null);
      "is_jargon"?: (boolean) | (null);
      "jargon_status"?: (string) | (null);
      "page"?: number;
      "page_size"?: number;
      "removed"?: boolean;
      "search"?: string;
      "session_id"?: string;
      "session_ids"?: (Array<string>) | (null);
      "sort_by"?: "time" | "time_asc" | "created" | "created_asc";
    };
    response: components["schemas"]["WorkbenchPage_JargonRow_"];
    responseContent: "application/json";
  };
  "GET /api/webui/jargon/stats/summary": {
    response: components["schemas"]["WorkbenchData_JargonStatistics_"];
    responseContent: "application/json";
  };
  "DELETE /api/webui/jargon/{identifier}": {
    path: {
      "identifier": number;
    };
    response: components["schemas"]["WorkbenchDeletion"];
    responseContent: "application/json";
  };
  "GET /api/webui/jargon/{identifier}": {
    path: {
      "identifier": number;
    };
    response: components["schemas"]["WorkbenchData_JargonRow_"];
    responseContent: "application/json";
  };
  "PATCH /api/webui/jargon/{identifier}": {
    path: {
      "identifier": number;
    };
    body: components["schemas"]["JargonFields"];
    bodyContent: "application/json";
    response: components["schemas"]["WorkbenchUpdate_JargonRow_"];
    responseContent: "application/json";
  };
  "POST /api/webui/learning/text/extract": {
    body: components["schemas"]["ExtractText"];
    bodyContent: "application/json";
    response: components["schemas"]["LearningTextCandidates"];
    responseContent: "application/json";
  };
  "POST /api/webui/learning/text/prepare": {
    body: components["schemas"]["PrepareText"];
    bodyContent: "application/json";
    response: components["schemas"]["PreparedLearningText"];
    responseContent: "application/json";
  };
  "POST /api/webui/session/disable-language": {
    body: components["schemas"]["SessionLanguageDisable"];
    bodyContent: "application/json";
    response: components["schemas"]["SessionLanguageDisabled"];
    responseContent: "application/json";
  };
  "GET /api/webui/workbench-ids/status": {
    response: components["schemas"]["BackfillProgress"];
    responseContent: "application/json";
  };
}
