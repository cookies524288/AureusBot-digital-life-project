"""T1. Includes test adaptations from MaiBot 1.4.8 (GPL-3.0),
pytests/A_memorix_test/test_memory_flow_service.py and A_Memorix 2.0.0
(AGPL-3.0), pytests/A_memorix_test/test_sparse_warmup_backend.py.
"""

import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import asdict, replace
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import pytest

from tests.memory.v2_cases import (
    CAP,
    CHANGE,
    CHARS,
    CONTROLS,
    GROUPS,
    ORIGINAL_RANKS,
    ORIGINALS,
    PROBES,
    SEEDED_RANKS,
    START,
    Evidence,
    score,
    windows,
)
from tests.memory.v2_reference import (
    NATIVE,
    can_trigger,
    match_query,
    normalize_summary_facts,
    parse_fact_items,
    reference,
    tokenize,
)


def test_reference_contracts() -> None:
    inventory = Path(__file__).parents[2] / "docs/tasks/evidence/3.276-maibot.md"
    rows = re.findall(r"\| `([^`]+)` \| `([0-9a-f]{64})` \|", inventory.read_text("utf-8"))
    assert len(rows) == len(dict(rows)) == 43
    assert sha256(repr(rows).encode()).hexdigest() == (
        "d9d0de6412fee647d601460c4bc776ba84240e1cf5e6a35c51df4a6c7703206a"
    )
    assert (NATIVE.enabled, NATIVE.summary, NATIVE.window) == (False, 36, 20)
    assert (NATIVE.limit, NATIVE.chars, NATIVE.ttl) == (3, CHARS, 300)
    assert can_trigger(0, 0, 20, 0)
    assert not can_trigger(20, 0, 80, 179)
    assert not can_trigger(20, 0, 79, 180)
    assert can_trigger(20, 0, 80, 180)
    parsed = parse_fact_items(
        json.dumps([{"fact": t} for t in ("他喜欢猫", "他喜欢猫", "好", "", "他会弹吉他")])
    )
    assert [row["fact"] for row in parsed] == ["他喜欢猫", "他会弹吉他"]
    with pytest.raises(ValueError, match="repeated"):
        normalize_summary_facts([{"fact_id": "f", "text": "x"}] * 2)
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE VIRTUAL TABLE docs USING fts5(tokens)")
        conn.execute(
            "INSERT INTO docs VALUES (?)",
            (" ".join(tokenize("唐未负责校准温湿度计，并且只喝无糖姜茶。")),),
        )
        query = "SELECT rowid FROM docs WHERE docs MATCH ? ORDER BY bm25(docs)"
        args = (match_query("温湿度计 姜茶"),)
        assert conn.execute(query, args).fetchall() == [(1,)]
        conn.execute("DELETE FROM docs WHERE rowid=1")
        assert not conn.execute(query, args).fetchall()


def test_replay_denominators() -> None:
    def encode(value: object) -> object:
        if isinstance(value, datetime):
            return value.isoformat()
        raise TypeError(type(value))

    data = [
        [asdict(e) for e in ORIGINALS.values()],
        [asdict(p) for p in PROBES],
        *[[[asdict(m) for m in w] for w in windows(t)] for t in (START, CHANGE)],
        CAP,
        CHARS,
    ]
    assert sha256(json.dumps(data, default=encode, sort_keys=True).encode()).hexdigest() == (
        "96b852dc10a4f21ed6792a3a721a17bf94787d6c591fe787bfb556a1318742c0"
    )
    assert len({p.label for p in PROBES}) == len(PROBES) == 52
    assert Counter(p.group for p in PROBES) == {
        **dict.fromkeys(GROUPS, 8),
        **dict.fromkeys(CONTROLS, 3),
    }
    assert len({p.expected for p in PROBES if p.expected}) == 40
    assert all(p.forbidden and not p.expected for p in PROBES if p.group in CONTROLS)
    assert sum(score({})[0].values()) == 0
    for ranks in (SEEDED_RANKS, ORIGINAL_RANKS):
        assert [
            sum(p.label in ranks and ranks[p.label] <= CAP for p in PROBES if p.group == g)
            for g in GROUPS
        ] == [2, 8, 0, 8, 8]
    item = Evidence("s0", "200", "公路车", START)
    assert score({"s0": [item, item]})[1] == {"s0": 1}
    assert score({"s0": [replace(item, observed=CHANGE)]})[1] == {}
    assert score({"s0": [replace(item, actor="250")]})[1:] == ({}, ("s0",))
    assert score({"s0": [replace(item, key="x1")]})[2] == ("s0",)
    assert score({"e1": [replace(item, key="m1")]})[2] == ("e1",)
    assert score({"c3": [item]})[2] == ("c3",)
    others = [replace(item, key=str(i)) for i in range(5)]
    assert not score({"s0": [*others, item]})[1]
    assert score({"s0": [*others[:3], item]}, cap=3)[1] == {}


@pytest.mark.parametrize("seeded", [True, False])
@pytest.mark.parametrize("enabled,limit", [(NATIVE.enabled, NATIVE.limit), (True, 3), (True, CAP)])
def test_component_comparison(seeded: bool, enabled: bool, limit: int) -> None:
    results, usage = reference(seeded=seeded, enabled=enabled, limit=limit)
    hits, ranks, violations = score(results, cap=limit)
    print(seeded, enabled, limit, usage, hits, ranks, Counter(violations))
    assert set(results) == {p.label for p in PROBES}
    assert (usage.person, usage.summary, usage.written) == ((0, 0, 0) if seeded else (12, 5, 45))
    assert usage.impressions == (51 if enabled else 0)
    expected = [7, 8, 8, 8 if seeded else 7, 0] if enabled else [0] * 5
    assert list(hits.values()) == expected
    assert len(violations) == (25 if enabled and not seeded else 0)
    assert not results["s2"]
    assert all(not results[f"e{i}"] for i in range(8))
