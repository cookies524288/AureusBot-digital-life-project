"""Fixed owner identities shared by channels and directory reconciliation."""

WEB_CHANNEL_NAME = "web"
WEB_USER_ID = "local"
TERMINAL_CHANNEL_NAME = "terminal"
TERMINAL_USER_ID = "local"
INTERNAL_ACCOUNTS = (
    (TERMINAL_CHANNEL_NAME, TERMINAL_USER_ID),
    (WEB_CHANNEL_NAME, WEB_USER_ID),
)
