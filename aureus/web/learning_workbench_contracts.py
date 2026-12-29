"""Response shapes for the learning workbench and its legacy import flow."""

from typing import Literal, NotRequired

from typing_extensions import TypedDict

from aureus.memory.language_matching import JargonStatus, LanguageAuthor


class WorkbenchData[T](TypedDict):
    """One read result in the console data envelope."""

    success: Literal[True]
    data: T


class WorkbenchPage[T](TypedDict):
    """A filtered page with its full matching count."""

    success: Literal[True]
    total: int
    page: int
    page_size: int
    data: list[T]


class WorkbenchUpdate[T](TypedDict):
    """A successful edit with the resulting entry."""

    success: Literal[True]
    message: str
    data: T


class WorkbenchReceipt(TypedDict):
    """A completed operation with a display message."""

    success: Literal[True]
    message: str


class WorkbenchRejection(TypedDict):
    """Explanation from an operation that always rejects requests."""

    detail: str


class WorkbenchLanguageRow(TypedDict):
    """Stable identity and state shared by expressions and jargon."""

    id: int
    entry_key: str
    is_enabled: bool
    is_removed: bool
    chat_name: str


class ExpressionRow(WorkbenchLanguageRow):
    """Current expression and visible source metadata."""

    chat_id: str
    situation: str
    style: str
    last_active_time: float | int
    create_date: float | None
    checked: bool
    modified_by: None


class JargonRow(WorkbenchLanguageRow):
    """Origin keys survive even if their display labels are unavailable."""

    content: str
    meaning: str
    session_id: str
    session_ids: list[str]
    chat_names: list[str]
    count: int
    is_jargon: bool
    jargon_status: JargonStatus
    is_complete: bool
    is_legacy_empty_meaning: bool
    is_global: bool
    created_by: LanguageAuthor
    created_timestamp: float | None
    updated_timestamp: float | None


class WorkbenchChat(TypedDict):
    """Inbox and session settings add fields only when connected."""

    chat_id: str
    session_id: str
    chat_name: str
    platform: str | None
    is_group: bool
    account_id: NotRequired[str]
    target_id: NotRequired[str]
    settings_scope: NotRequired[str]
    learning_enabled: NotRequired[bool]
    enable_learning: bool
    use_expression: bool
    expression_count: int
    jargon_count: int


class WorkbenchChats(TypedDict):
    """Visible chat targets under both supported route names."""

    success: Literal[True]
    total: int
    data: list[WorkbenchChat]


class WorkbenchGroups(TypedDict):
    """The retired group selector retains both empty arrays."""

    success: Literal[True]
    data: tuple[()]
    groups: tuple[()]


class LanguageStatistics(TypedDict):
    """Aggregate counts with source identifiers as dynamic keys."""

    total: int
    chat_count: int
    top_chats: dict[str, int]
    disabled_count: int


class ExpressionStatistics(LanguageStatistics):
    """Recently created expressions with known timestamps."""

    recent_7days: int


class JargonStatistics(LanguageStatistics):
    """Classification, scope and completeness counts."""

    confirmed_jargon: int
    confirmed_not_jargon: int
    pending: int
    manual_jargon: int
    global_count: int
    complete_count: int


class WorkbenchDeletion(WorkbenchReceipt):
    """Entries moved to the recycle bin."""

    deleted_count: int


class WorkbenchExport(TypedDict):
    """Shared header of selected-entry downloads."""

    success: Literal[True]
    version: Literal[1]
    exported_at: str
    count: int


class ExportedExpression(TypedDict):
    """Selected expressions retain the legacy empty timestamp fields."""

    situation: str
    style: str
    content_list: str
    count: int
    last_active_time: None
    create_time: None
    checked: Literal[False]
    modified_by: None


class ExpressionExport(WorkbenchExport):
    """Selected expression rows exported from the shared catalog."""

    type: Literal["maibot.expression.export"]
    source_chat_name: str
    expressions: list[ExportedExpression]


class ExportedJargon(TypedDict):
    """Workbench exports retain the uppercase author spelling."""

    content: str
    meaning: str
    count: int
    is_jargon: bool
    is_complete: bool
    is_global: Literal[False]
    created_by: Literal["MANUAL"]


class JargonExport(WorkbenchExport):
    """Selected jargon rows without private chat metadata."""

    type: Literal["maibot.jargon.export"]
    include_chat_info: Literal[False]
    jargons: list[ExportedJargon]


class WorkbenchImport(WorkbenchReceipt):
    """Counts after committing the selected records."""

    imported_count: int
    skipped_count: int
    failed_count: int


class SessionLanguageDisabled(WorkbenchReceipt):
    """Per-kind counts for the selected session."""

    scope: str
    expression_disabled_count: int
    jargon_disabled_count: int
    disabled_count: int


class LegacySession(TypedDict):
    """An authorized target matching an old chat."""

    session_id: str
    chat_name: str


class LegacyExpressionGroup(TypedDict):
    """Source mapping for one chat in the uploaded database."""

    old_chat_id: str
    expression_count: int
    platform: None
    target_id: None
    chat_type: None
    matched_session_id: str | None
    matched_chat_name: str | None
    matched: bool
    matched_sessions: list[LegacySession]


class LegacyExpressionPreview(TypedDict):
    """A session-bound upload handle and its matching statistics."""

    success: Literal[True]
    db_path: str
    total_count: int
    matched_count: int
    unmatched_count: int
    groups: list[LegacyExpressionGroup]


class LegacyExpressionImport(WorkbenchImport):
    """A confirmed import also counts unselected source groups."""

    ignored_group_count: int


class WorkbenchJargonClassification(WorkbenchReceipt):
    """Number of entries updated by the batch operation."""

    changed: int
