"""Offline context estimation, active model bindings and running limits (D488)."""

import json
from importlib.machinery import ModuleSpec
from pathlib import Path

import pytest
from pydantic import ValidationError

from aureus.common import AureusPaths, ConfigError, HeartbeatConfig, ManualClock
from aureus.core.runtime import open_core
from aureus.heartbeat.planner_limits import planner_limits
from aureus.heartbeat.subagent import SubagentConfig
from aureus.organs import FakeReplyer, ModelsConfig, context_window
from aureus.organs.context_window import (
    ContextAllowance,
    context_allowance,
    detected_context_windows,
)
from aureus.organs.model_config import ModelConfig
from tests.core.test_runtime import IDENTITY, START


def test_catalog_resolves_only_known_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "model_prices_and_context_window_backup.json"
    directory.write_text(
        json.dumps(
            {
                "a": {"mode": "chat", "max_input_tokens": 64000, "max_output_tokens": 2000},
                "gemini/b": {"mode": "chat", "max_input_tokens": 8000},
                "c": {"mode": "chat", "max_output_tokens": 9000, "max_tokens": 9000},
                "e": {"mode": "embedding", "max_input_tokens": 65536},
            }
        ),
        encoding="utf-8",
    )
    spec = ModuleSpec("litellm", loader=None, origin=str(tmp_path / "__init__.py"))
    monkeypatch.setattr(context_window, "find_spec", lambda _: spec)
    context_window._catalog.cache_clear()
    try:
        config = ModelsConfig.model_validate(
            {
                "providers": [
                    {"name": "p", "protocol": "openai_responses"},
                    {"name": "q", "protocol": "gemini"},
                ],
                "models": [
                    {"name": "first", "identifier": "openai/responses/a", "provider": "p"},
                    {"name": "other", "identifier": "b", "provider": "q"},
                    {"name": "output", "identifier": "c", "provider": "p"},
                    {"name": "unknown", "identifier": "a-custom", "provider": "p"},
                    {"name": "nonchat", "identifier": "e", "provider": "p"},
                ],
                "organs": {
                    "planner": {"models": ["first", "other"]},
                    "mixed": {"models": ["output", "first"]},
                    "utils": {"models": ["unknown"]},
                },
            }
        )
        assert detected_context_windows(config) == {"first": 64000, "other": 8000}
        assert context_allowance(config.eligible_routes("planner")) == ContextAllowance(7000, 7000)
        assert context_allowance(config.eligible_routes("mixed")) == ContextAllowance(12000, 59904)
        assert context_allowance(config.eligible_routes("utils")) == ContextAllowance(12000, None)
    finally:
        context_window._catalog.cache_clear()


def test_model_window_restrictions_and_effective_output() -> None:
    with pytest.raises(ValidationError, match="llm"):
        ModelConfig(
            name="test", provider="p", identifier="m", kind="embedding", context_window_tokens=2000
        )
    with pytest.raises(ValidationError, match="输出上限"):
        ModelConfig(
            name="test", provider="p", identifier="m", context_window_tokens=2000, max_tokens=2000
        )
    config = ModelsConfig.model_validate(
        {
            "providers": [{"name": "p", "protocol": "openai"}],
            "models": [
                {
                    "name": "a",
                    "identifier": "a",
                    "provider": "p",
                    "context_window_tokens": 8000,
                    "extra_params": {"max_tokens": 1500},
                },
                {
                    "name": "b",
                    "identifier": "b",
                    "provider": "p",
                    "context_window_tokens": 8000,
                    "max_tokens": 1700,
                    "extra_params": {"max_tokens": 9000},
                },
                {
                    "name": "c",
                    "identifier": "c",
                    "provider": "p",
                    "context_window_tokens": 8000,
                    "extra_params": {"max_tokens": 9000},
                },
            ],
            "organs": {
                "planner": {"models": ["a"]},
                "utils": {"models": ["b"]},
                "delegate": {"models": ["a", "b"], "max_tokens": 2000},
                "impossible": {"models": ["c"]},
            },
        }
    )
    assert context_allowance(config.eligible_routes("planner")).limit == 6500
    assert context_allowance(config.eligible_routes("utils")).limit == 6300
    assert context_allowance(config.eligible_routes("delegate")).limit == 6000
    with pytest.raises(ConfigError, match="输出上限"):
        context_allowance(config.eligible_routes("impossible"))


def test_manual_planner_limits_and_unknown_routes() -> None:
    auto = HeartbeatConfig()
    assert auto.planner_context_max_tokens == 0
    assert planner_limits(auto, {}, "planner") == (12000, None)
    manual = HeartbeatConfig(planner_context_max_tokens=24000, planner_input_limit_tokens=20000)
    assert planner_limits(manual, {}, "planner") == (20000, 20000)
    route = {"planner": ContextAllowance(12000, 18000)}
    assert planner_limits(auto, route, "planner") == (12000, 18000)
    assert planner_limits(manual, route, "planner") == (18000, 18000)
    assert planner_limits(HeartbeatConfig(planner_context_max_tokens=3000), route, "planner") == (
        3000,
        18000,
    )
    assert SubagentConfig("custom", 1, 1, 10, 400, 300, 7000, 8000).context_limits() == (7000, 8000)


def test_apply_refreshes_shared_limits_and_respects_disabled_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path)
    paths.ensure_directories()
    paths.identity_file.write_text(IDENTITY, encoding="utf-8")
    paths.runtime_config_file.write_text(
        '[heartbeat]\nplanner_subagent_organ = "delegate"\n', encoding="utf-8"
    )
    # Exercise startup's actual config loader without constructing network adapters.
    monkeypatch.setattr(
        "aureus.core.model_runtime.LLMOrgan", lambda name, *_args, **_kwargs: FakeReplyer(name)
    )
    paths.models_config_file.write_text(
        '[[providers]]\nname = "p"\nprotocol = "openai"\n'
        '[[models]]\nname = "m"\nidentifier = "custom"\nprovider = "p"\n'
        'context_window_tokens = 64000\n[organs.planner]\nmodels = ["m"]\n'
        "[organs.replyer]\nmodels = []\n[organs.delegate]\nmodels = []\n",
        encoding="utf-8",
    )
    with open_core(paths, fake_organs=False, clock=ManualClock(START), to_console=False) as core:
        runtime = core.models
        assert runtime is not None
        heart = core.heartbeat
        active = heart._context_allowances
        assert active == {"planner": ContextAllowance(59904, 59904)}
        planning = heart._conversation.planning
        delegate = planning._subagent.config
        assert delegate.context_limits() == (12000, None)
        for enabled, size in [(False, 30000), (True, 6000), (False, 30000)]:
            prepared = runtime.prepare(
                ModelsConfig.model_validate(
                    {
                        "providers": [{"name": "p", "protocol": "openai"}],
                        "models": [
                            {
                                "name": "large",
                                "identifier": "custom",
                                "provider": "p",
                                "context_window_tokens": 32000,
                            },
                            {
                                "name": "small",
                                "identifier": "other",
                                "provider": "p",
                                "context_window_tokens": 8000,
                                "enabled": enabled,
                            },
                        ],
                        "organs": {
                            "planner": {"models": ["large", "small"], "max_tokens": 2000},
                            "delegate": {"models": ["small"]},
                        },
                    }
                )
            )
            assert active == runtime.context_allowances
            runtime.apply(prepared)
            assert active is planning._context_allowances is heart._idle._context_allowances
            assert active is heart._proactive._context_allowances
            assert planner_limits(heart._config, active, "planner") == (size, size)
            assert delegate.context_limits() == ((7000, 7000) if enabled else (12000, None))
