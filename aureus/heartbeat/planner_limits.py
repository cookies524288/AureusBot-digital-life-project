"""Combine the applied model allowance with the running Planner settings (D488)."""

from collections.abc import Mapping

from aureus.common import HeartbeatConfig
from aureus.organs.context_window import ContextAllowance


def planner_limits(
    config: HeartbeatConfig,
    allowances: Mapping[str, ContextAllowance] | None,
    organ_id: str,
) -> tuple[int, int | None]:
    """Only known net input limits constrain an explicit target."""
    return effective_limits(
        config.planner_context_max_tokens,
        config.planner_input_limit_tokens,
        allowances.get(organ_id) if allowances else None,
    )


def effective_limits(
    target: int, manual: int | None, allowance: ContextAllowance | None
) -> tuple[int, int | None]:
    """Resolve current model bounds at dispatch, including for a delegated organ."""
    allowance = allowance or ContextAllowance()
    target = target or allowance.target
    limit = allowance.limit
    if manual is not None:
        limit = min(limit, manual) if limit is not None else manual
    return (min(target, limit) if limit is not None else target), limit
