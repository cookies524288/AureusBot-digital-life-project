"""Render QQ names in model inputs without changing account identity."""


def normalize_qq_name(value: object) -> str:
    """Keep a platform name on one line and ignore non-text values."""
    return " ".join(value.split()) if isinstance(value, str) else ""


def qq_sender_label(name: object, card: object = None) -> str:
    """Display a distinct group card as an alias of the primary sender name."""
    primary, alias = normalize_qq_name(name), normalize_qq_name(card)
    if primary and alias and alias != primary:
        return f"{primary}（群名片：{alias}）"
    return primary or alias
