"""English labels and hints for safety and speech-rule settings."""

TRANSLATIONS = {
    "section.safety": "Model-call safety limits and protections.",
    "safety.monthly_token_limit.title": "Monthly token limit",
    "safety.monthly_token_limit.hint": (
        "Maximum model-token allowance per month. New model calls pause when it is exhausted."
    ),
    "safety.runaway_guard_enabled.title": "Runaway protection",
    "safety.runaway_guard_enabled.hint": (
        "Pause new calls when calls are too frequent or failures occur consecutively."
    ),
    "safety.max_calls_per_minute.title": "Calls per-minute limit",
    "safety.max_calls_per_minute.hint": (
        "Maximum model calls allowed in one minute. Leave unset for no limit."
    ),
    "safety.model_test_calls_per_minute.title": "Model tests per-minute limit",
    "safety.model_test_calls_per_minute.hint": (
        "Maximum model tests allowed in one minute. Leave unset for no limit."
    ),
    "safety.max_consecutive_failures.title": "Consecutive failure limit",
    "safety.max_consecutive_failures.hint": "Pause calls after this many consecutive failures.",
    "safety.failure_pause_seconds.title": "Failure pause (seconds)",
    "safety.failure_pause_seconds.hint": (
        "How long to wait before allowing another attempt after failure protection is triggered."
    ),
    "safety.max_concurrent_organ_calls.title": "Concurrent organ-call limit",
    "safety.max_concurrent_organ_calls.hint": (
        "Maximum number of organ calls allowed at once; range 1–8. Takes effect after restart."
    ),
    "section.speech_rules": (
        "Maintainer-configured speech rules selected globally or for specific sessions."
    ),
    "speech_rules.groups.title": "Speech-rule groups",
    "speech_rules.groups.hint": (
        "The Replier receives enabled instructions. Casual groups also allow "
        "formatting and customer-service phrase cleanup. Review bindings before "
        "removing or renaming a group."
    ),
    "speech_rules.active.title": "Global rule group",
    "speech_rules.active.hint": "Enter the default group name; leave blank to select none.",
    "speech_rules.bindings.title": "Session bindings",
    "speech_rules.bindings.hint": (
        "A session binding takes precedence over the global group. Qzone has its own "
        "binding."
    ),
}
