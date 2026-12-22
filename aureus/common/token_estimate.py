"""Shared prompt estimate for planning and working-memory compaction."""

ASCII_CHARS_PER_TOKEN = 4


def estimate_tokens(text: str) -> int:
    """Charge one token per four ASCII characters and 1.5 per other character."""
    ascii_count = (
        str.__len__(text) if str.isascii(text) else len(str.encode(text, "ascii", "ignore"))
    )
    weight = ascii_count + (len(text) - ascii_count) * 6
    return (weight + ASCII_CHARS_PER_TOKEN - 1) // ASCII_CHARS_PER_TOKEN
