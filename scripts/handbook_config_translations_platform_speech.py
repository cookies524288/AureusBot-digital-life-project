"""English labels and hints for safety and speech-rule settings."""

TRANSLATIONS = {
    "section.safety": "Model-call safety limits and protections.",
    "safety.monthly_token_limit.title": "Site-wide monthly token limit",
    "safety.monthly_token_limit.hint": (
        "Count input and output tokens. New calls stop at the limit. In-flight calls can cause "
        "an overrun. Estimated costs do not cap the actual bill."
    ),
    "safety.runaway_guard_enabled.title": "Runaway protection",
    "safety.runaway_guard_enabled.hint": (
        "Disabling rate and failure protection preserves monthly and concurrency limits."
    ),
    "safety.max_calls_per_minute.title": "Calls per minute per organ",
    "safety.max_calls_per_minute.hint": (
        "Each organ has its own rolling one-minute window. Leave unset for no limit."
    ),
    "safety.model_test_calls_per_minute.title": "Model tests per-minute limit",
    "safety.model_test_calls_per_minute.hint": (
        "Model tests share a separate rate limit and still consume the global budget. "
        "Leave unset for no rate limit."
    ),
    "safety.max_consecutive_failures.title": "Consecutive failure limit",
    "safety.max_consecutive_failures.hint": (
        "Pause only the failing organ. A success clears its streak. Tests are exempt."
    ),
    "safety.failure_pause_seconds.title": "Failure pause (seconds)",
    "safety.failure_pause_seconds.hint": (
        "How long the affected organ must wait before calling again."
    ),
    "safety.max_concurrent_organ_calls.title": "Concurrent organ-call limit",
    "safety.max_concurrent_organ_calls.hint": (
        "All organs share 1–8 concurrent slots. Model tests have separate slots."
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
        "A session binding takes precedence over the global group. Qzone has its own binding."
    ),
}
