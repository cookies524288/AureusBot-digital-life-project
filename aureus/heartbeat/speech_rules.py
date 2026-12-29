"""按场景选择维护者配置的发言规则（D299）。"""

import re

from aureus.common.config import SpeechRuleGroup, SpeechRulesConfig

FACT_BOUNDARY = (
    "【私聊事实边界】只沿用聊天和记忆中确认过的事实。"
    "没有信息就自然询问或略过，不替对方编造纪念日、偏好或共同经历。"
    "用日常说话的方式回应，避免长篇小说式动作描写。"
)
_ACTION = re.compile(r"[（(][^）)\n]{30,}[）)]|\*[^*\n]{40,}\*")
_UNVERIFIED = re.compile(r"(?:你最喜欢的|我们(?:的)?纪念日|还记得我们一起)")


def speech_rule_group(config: SpeechRulesConfig, session: str | None) -> SpeechRuleGroup | None:
    """优先使用会话绑定，其次使用全局组。"""
    name = config.bindings.get(session, config.active) if session else config.active
    return next((group for group in config.groups if group.name == name), None)


def speech_rules_text(group: SpeechRuleGroup | None) -> str:
    """仅将有效规则写入给 Replyer 的提示词。"""
    rules = [rule.text for rule in group.rules if rule.enabled] if group is not None else []
    return "\n".join(("【当前发言规则】", *rules)) if rules else ""


def fact_anomaly(text: str) -> str:
    """只记录可疑类别，由回顾时结合事实判断。"""
    if _UNVERIFIED.search(text):
        return "提及可能未证实的私人事实"
    if len(text) > 400 and _ACTION.search(text):
        return "长篇小说式动作描写"
    return ""
