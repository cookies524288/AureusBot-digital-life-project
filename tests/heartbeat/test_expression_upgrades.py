"""D299 表达升级的离线验收。"""

from aureus.common.config import SpeechRule, SpeechRuleGroup, SpeechRulesConfig
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.quote_distance import QuoteReceipts
from aureus.heartbeat.speech_rules import fact_anomaly, speech_rule_group, speech_rules_text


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


def test_speech_groups_choose_session_override_and_filter_disabled_rules() -> None:
    config = SpeechRulesConfig(
        groups=(
            SpeechRuleGroup(name="闲聊", rules=(SpeechRule(text="短句"),)),
            SpeechRuleGroup(
                name="技术",
                casual=False,
                rules=(SpeechRule(text="解释步骤"), SpeechRule(text="写长篇", enabled=False)),
            ),
        ),
        active="闲聊",
        bindings={"session": "技术"},
    )
    assert "短句" in speech_rules_text(speech_rule_group(config, None))
    group = speech_rule_group(config, "session")
    assert group is not None and not group.casual
    assert speech_rules_text(group).endswith("解释步骤")
    assert "写长篇" not in speech_rules_text(group)
    assert fact_anomaly("还记得我们一起读书吗") == "提及可能未证实的私人事实"
