"""Decode the field-labelled tables from the current extraction request in scripted organs."""

import json
from typing import Any


def summary_inputs(raw: str) -> dict[str, Any]:
    payload = json.loads(raw)
    for name, columns in (
        (
            "messages",
            [
                "message_id",
                "sender_id",
                "sender_name",
                "role",
                "can_be_evidence",
                "content",
                "quoted_message_id",
                "observed_at",
                "directed_to",
            ],
        ),
        ("previous_facts", ["id", "subject", "predicate", "value", "time"]),
    ):
        if payload[name]:
            fields, *rows = payload[name]
            assert fields == columns and rows
            payload[name] = [dict(zip(fields, row, strict=True)) for row in rows]
    return payload
