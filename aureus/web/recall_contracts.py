"""Recall feedback, tuning and curation summaries exposed by the console."""

from typing import Literal

from typing_extensions import TypedDict

type Rating = Literal["useful", "not_useful"]


class RecallRatingResponse(TypedDict):
    """The current rating, or null after withdrawal."""

    rating: Rating | None


class RecallFeedbackItem(RecallRatingResponse):
    """An evidence label bound to a delivered reply."""

    key: str
    label: str


class RecallSample(TypedDict):
    """A visible summary fact available for evaluation."""

    key: str
    text: str


class RecallSamplesResponse(TypedDict):
    """Authorized samples with the filtered total."""

    items: list[RecallSample]
    total: int


class RecallMatch(TypedDict):
    """The one-based rank of an expected fact."""

    key: str
    rank: int


class RecallCaseResult(TypedDict):
    """Matches and omissions for one sample query."""

    result_count: int
    found: list[RecallMatch]
    missing: list[str]


class RecallCandidateResult(TypedDict):
    """Results for a limit and differences from the running setting."""

    limit: int
    is_running: bool
    found_total: int
    empty_cases: int
    result_count_total: int
    cases: list[RecallCaseResult]
    found_delta: int
    result_count_delta: int


class RecallCompareResponse(TypedDict):
    """Comparison signed for a particular runtime configuration."""

    running: int
    saved: int
    revision: str
    coverage: str
    results: list[RecallCandidateResult]


class RecallApplyResponse(TypedDict):
    """Saved limit and whether a restart is required."""

    ok: bool
    saved: int
    restart_required: bool


class CurationOutcome(TypedDict):
    """A public decision stripped of private source material."""

    outcome: Literal["exact", "unused", "duplicate", "persona", "stale_review", "enriched"]


class JargonReviewOutcome(TypedDict):
    """A validated historical review count, available only for pass or fail."""

    outcome: Literal["passed", "failed"]
    evidence_count: int


class CurationRun(TypedDict):
    """Summary of a stored run with sanitized item outcomes."""

    run_id: str
    mode: str
    kind: str
    recorded_at: str
    scanned: int
    merged: int
    disabled: int
    enriched: int
    reverified: int
    items: list[CurationOutcome | JargonReviewOutcome]


class CurationReportsResponse(TypedDict):
    """Curation history ordered by recording time."""

    enabled: bool
    items: list[CurationRun]
    total: int
    next_offset: int | None
