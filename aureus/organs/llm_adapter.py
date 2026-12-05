"""兼容原有大模型适配器导入路径。"""

from aureus.organs.embedding_organ import (
    EmbeddingOrgan as EmbeddingOrgan,
)
from aureus.organs.embedding_organ import (
    _embedding_image_data as _embedding_image_data,
)
from aureus.organs.embedding_organ import (
    _embedding_images as _embedding_images,
)
from aureus.organs.embedding_organ import (
    _read_embedding_batch as _read_embedding_batch,
)
from aureus.organs.embedding_organ import (
    _uses_image_embedding_data_uri as _uses_image_embedding_data_uri,
)
from aureus.organs.http_transport import (
    _SHARED_CLIENTS as _SHARED_CLIENTS,
)
from aureus.organs.http_transport import (
    _WARNED_EXTRA_PARAM_CONFLICTS as _WARNED_EXTRA_PARAM_CONFLICTS,
)
from aureus.organs.http_transport import (
    _WARNED_WEB_SEARCH_MODELS as _WARNED_WEB_SEARCH_MODELS,
)
from aureus.organs.http_transport import (
    ASSUMED_COMPLETION_TOKENS as ASSUMED_COMPLETION_TOKENS,
)
from aureus.organs.http_transport import (
    CALL_CANCELLED_REASON as CALL_CANCELLED_REASON,
)
from aureus.organs.http_transport import (
    EMPTY_REPLY_REASON as EMPTY_REPLY_REASON,
)
from aureus.organs.http_transport import (
    FAILURE_REASON_BY_ERROR_NAME as FAILURE_REASON_BY_ERROR_NAME,
)
from aureus.organs.http_transport import (
    LITELLM_PREFIX_BY_PROTOCOL as LITELLM_PREFIX_BY_PROTOCOL,
)
from aureus.organs.http_transport import (
    NATIVE_WEB_SEARCH_TOOL as NATIVE_WEB_SEARCH_TOOL,
)
from aureus.organs.http_transport import (
    NON_BODY_KWARGS as NON_BODY_KWARGS,
)
from aureus.organs.http_transport import (
    REASONING_ONLY_REASON as REASONING_ONLY_REASON,
)
from aureus.organs.http_transport import (
    REJECTED_BEFORE_PROCESSING_ERROR_NAMES as REJECTED_BEFORE_PROCESSING_ERROR_NAMES,
)
from aureus.organs.http_transport import (
    REJECTED_HTTP_STATUSES as REJECTED_HTTP_STATUSES,
)
from aureus.organs.http_transport import (
    RETRY_BACKOFF_SECONDS as RETRY_BACKOFF_SECONDS,
)
from aureus.organs.http_transport import (
    RETRYABLE_ERROR_NAMES as RETRYABLE_ERROR_NAMES,
)
from aureus.organs.http_transport import (
    CompletionFunction as CompletionFunction,
)
from aureus.organs.http_transport import (
    SleepFunction as SleepFunction,
)
from aureus.organs.http_transport import (
    TokenCounter as TokenCounter,
)
from aureus.organs.http_transport import (
    _byte_length as _byte_length,
)
from aureus.organs.http_transport import (
    _chat_headers as _chat_headers,
)
from aureus.organs.http_transport import (
    _chat_kwargs as _chat_kwargs,
)
from aureus.organs.http_transport import (
    _chat_message as _chat_message,
)
from aureus.organs.http_transport import (
    _chat_response as _chat_response,
)
from aureus.organs.http_transport import (
    _close_shared_clients_at_exit as _close_shared_clients_at_exit,
)
from aureus.organs.http_transport import (
    _direct_chat_stream as _direct_chat_stream,
)
from aureus.organs.http_transport import (
    _failure_reason as _failure_reason,
)
from aureus.organs.http_transport import (
    _FirstChunkTimeoutError as _FirstChunkTimeoutError,
)
from aureus.organs.http_transport import (
    _has_reasoning as _has_reasoning,
)
from aureus.organs.http_transport import (
    _http_status_reason as _http_status_reason,
)
from aureus.organs.http_transport import (
    _import_litellm as _import_litellm,
)
from aureus.organs.http_transport import (
    _load_litellm_completion as _load_litellm_completion,
)
from aureus.organs.http_transport import (
    _loopback_endpoint as _loopback_endpoint,
)
from aureus.organs.http_transport import (
    _merge_extra_params as _merge_extra_params,
)
from aureus.organs.http_transport import (
    _post_chat as _post_chat,
)
from aureus.organs.http_transport import (
    _post_embeddings as _post_embeddings,
)
from aureus.organs.http_transport import (
    _provider_arguments as _provider_arguments,
)
from aureus.organs.http_transport import (
    _read_completion as _read_completion,
)
from aureus.organs.http_transport import (
    _read_reasoning as _read_reasoning,
)
from aureus.organs.http_transport import (
    _read_stream as _read_stream,
)
from aureus.organs.http_transport import (
    _read_text as _read_text,
)
from aureus.organs.http_transport import (
    _rejected_before_processing as _rejected_before_processing,
)
from aureus.organs.http_transport import (
    _request_time as _request_time,
)
from aureus.organs.http_transport import (
    _retryable as _retryable,
)
from aureus.organs.http_transport import (
    _RouteFailureError as _RouteFailureError,
)
from aureus.organs.http_transport import (
    _send_chat as _send_chat,
)
from aureus.organs.http_transport import (
    _share_remote_client as _share_remote_client,
)
from aureus.organs.http_transport import (
    _shared_client as _shared_client,
)
from aureus.organs.http_transport import (
    _SharedClientEntry as _SharedClientEntry,
)
from aureus.organs.http_transport import (
    _stream_chunk as _stream_chunk,
)
from aureus.organs.http_transport import (
    _StreamProgress as _StreamProgress,
)
from aureus.organs.http_transport import (
    _tool_call_object as _tool_call_object,
)
from aureus.organs.http_transport import (
    _usage_object as _usage_object,
)
from aureus.organs.http_transport import (
    _warn_web_search_ignored as _warn_web_search_ignored,
)
from aureus.organs.http_transport import (
    close_shared_clients as close_shared_clients,
)
from aureus.organs.http_transport import (
    count_prompt_tokens as count_prompt_tokens,
)
from aureus.organs.http_transport import (
    local_chat_endpoint as local_chat_endpoint,
)
from aureus.organs.http_transport import (
    local_expression_endpoint as local_expression_endpoint,
)
from aureus.organs.http_transport import (
    order_routes as order_routes,
)
from aureus.organs.llm_organ import (
    _PREFIX_FINGERPRINT_KEY as _PREFIX_FINGERPRINT_KEY,
)
from aureus.organs.llm_organ import (
    EMPTY_SYSTEM_MESSAGE as EMPTY_SYSTEM_MESSAGE,
)
from aureus.organs.llm_organ import (
    LLMOrgan as LLMOrgan,
)
from aureus.organs.llm_organ import (
    _probe_audio as _probe_audio,
)
from aureus.organs.llm_organ import (
    _SpeechFile as _SpeechFile,
)
from aureus.organs.llm_organ import (
    assemble_image_messages as assemble_image_messages,
)
from aureus.organs.llm_organ import (
    assemble_messages as assemble_messages,
)
from aureus.organs.llm_organ import (
    conversational_routes as conversational_routes,
)
from aureus.organs.model_probe import (
    _MODEL_TEST_IMAGE_BASE64 as _MODEL_TEST_IMAGE_BASE64,
)
from aureus.organs.model_probe import (
    _MODEL_TEST_IMAGE_INSTRUCTION as _MODEL_TEST_IMAGE_INSTRUCTION,
)
from aureus.organs.model_probe import (
    _MODEL_TEST_IMAGE_URL as _MODEL_TEST_IMAGE_URL,
)
from aureus.organs.model_probe import (
    _MODEL_TEST_INPUT as _MODEL_TEST_INPUT,
)
from aureus.organs.model_probe import (
    _MODEL_TEST_MAX_TOKENS as _MODEL_TEST_MAX_TOKENS,
)
from aureus.organs.model_probe import (
    _MODEL_TEST_NO_IMAGE_INSTRUCTION as _MODEL_TEST_NO_IMAGE_INSTRUCTION,
)
from aureus.organs.model_probe import (
    _MODEL_TEST_PROMPT_FOOTER as _MODEL_TEST_PROMPT_FOOTER,
)
from aureus.organs.model_probe import (
    _MODEL_TEST_PROMPT_HEADER as _MODEL_TEST_PROMPT_HEADER,
)
from aureus.organs.model_probe import (
    _MODEL_TEST_TOOL_NAME as _MODEL_TEST_TOOL_NAME,
)
from aureus.organs.model_probe import (
    _RERANK_TEST_INPUT as _RERANK_TEST_INPUT,
)
from aureus.organs.model_probe import (
    MODEL_TEST_TOOL_MISSING_REASON as MODEL_TEST_TOOL_MISSING_REASON,
)
from aureus.organs.model_probe import (
    PROBE_FIRST_CHUNK_TIMEOUT_SECONDS as PROBE_FIRST_CHUNK_TIMEOUT_SECONDS,
)
from aureus.organs.model_probe import (
    ModelProbeError as ModelProbeError,
)
from aureus.organs.model_probe import (
    _model_test_prompt as _model_test_prompt,
)
from aureus.organs.model_probe import (
    _model_test_tool as _model_test_tool,
)
from aureus.organs.model_probe import (
    _probe_attempt as _probe_attempt,
)
from aureus.organs.model_probe import (
    _probe_reply as _probe_reply,
)
from aureus.organs.model_probe import (
    _probe_usage as _probe_usage,
)
from aureus.organs.model_probe import (
    model_probe_inputs as model_probe_inputs,
)
from aureus.organs.model_probe import (
    probe_model as probe_model,
)
from aureus.organs.reranker_organ import (
    RerankerOrgan as RerankerOrgan,
)
from aureus.organs.reranker_organ import (
    _read_rerank_scores as _read_rerank_scores,
)
from aureus.organs.reranker_organ import (
    _rerank_inputs as _rerank_inputs,
)
