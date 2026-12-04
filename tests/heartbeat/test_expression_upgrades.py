"""D299 表达升级的离线验收。"""

from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.quote_distance import QuoteReceipts


def test_quote_receipt_counts_only_success_and_separates_chat_kinds() -> None:
    receipts = QuoteReceipts()
    group = MessageRoute("bot", "group", "room", "100")
    private = MessageRoute("bot", "private", "room", "100")
    assert receipts.reserve(group)
    assert not receipts.reserve(group)
    receipts.settle(group, delivered=False)
    assert receipts.reserve(group)
    receipts.settle(group, delivered=True)
    assert not receipts.reserve(group)
    assert receipts.reserve(private)
    receipts.settle(private, delivered=True)
    assert not receipts.reserve(private)


def test_quote_lru_bounds_each_chat_kind(monkeypatch) -> None:
    monkeypatch.setattr(QuoteReceipts, "MAX_PER_KIND", 2)
    receipts = QuoteReceipts()
    for key in ("1", "2", "3"):
        route = MessageRoute("bot", "group", "room", key)
        assert receipts.reserve(route)
        receipts.settle(route, delivered=True)
    assert receipts.reserve(MessageRoute("bot", "group", "room", "1"))
    assert not receipts.reserve(MessageRoute("bot", "group", "room", "2"))
