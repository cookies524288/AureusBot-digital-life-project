"""Render QQ names in model inputs without changing account identity."""


def normalize_qq_name(value: object) -> str:
    """Keep a platform name on one line and ignore non-text values."""
    return " ".join(value.split()) if isinstance(value, str) else ""


def qq_sender_label(
    name: object, card: object = None, *, account: str = "", name_limit: int | None = None
) -> str:
    """Display a distinct group card as an alias of the primary sender name."""
    primary, alias = normalize_qq_name(name), normalize_qq_name(card)
    if primary == alias:
        alias = ""
    if name_limit is not None:
        primary = primary[:name_limit]
        # Keep the entire primary when possible and fit a complete alias annotation.
        room = name_limit - len(primary) - len("（群名片：）") if primary else name_limit
        alias = alias[: max(room, 0)]
    label = (
        f"{primary}（群名片：{alias}）"
        if primary and alias and alias != primary
        else primary or alias
    )
    if not account:
        return label
    return f"{label}（账号 {account}）" if label and label != account else f"账号 {account}"
