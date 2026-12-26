"""Frozen synthetic originals and scoring for 3.276. All dates use UTC."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import batched

START = datetime(2026, 9, 1, 8, tzinfo=UTC)
FIRST = START + timedelta(days=32)
CHANGE = FIRST + timedelta(days=1)
LAST = CHANGE + timedelta(days=32)
GROUPS = ("short", "speaker", "topic", "change", "episode")
CONTROLS = ("wrong", "missing", "stale", "excluded")
CAP = 5
CHARS = 900


@dataclass(frozen=True)
class Original:
    key: str
    actor: str
    topic: str
    value: str
    statement: str
    question: str = ""
    replaces: str = ""
    imported: bool = False
    excluded: bool = False
    private: bool = False
    reply: bool = False
    forwarded: bool = False

    @property
    def observed(self) -> datetime:
        return CHANGE if self.replaces else START

    @property
    def claim(self) -> str:
        # Scripted extraction is independent of the later query and rank.
        return f"小林的{self.topic}记录为{self.value}。"


@dataclass(frozen=True)
class Probe:
    label: str
    group: str
    actor: str
    query: str
    expected: str = ""
    forbidden: tuple[str, ...] = ()
    at: datetime = FIRST


@dataclass(frozen=True)
class Evidence:
    key: str
    actor: str
    text: str
    observed: datetime | None


_SHORT = (
    ("骑车", "公路车", "你平时骑车用哪种车？", "骑车"),
    ("烘焙", "酸面包", "你最喜欢烘焙什么？", "今天又想烘焙了"),
    ("过敏", "青霉素", "你对什么过敏？", "还记得过敏吗？"),
    ("乐器", "大提琴", "平常练哪种乐器？", "又到练乐器的时间了"),
    ("绘画", "水彩", "你绘画常用哪种材料？", "绘画"),
    ("编程", "Rust", "你编程主要用什么语言？", "编程"),
    ("观星", "双筒镜", "你观星都用什么？", "还记得观星吗？"),
    ("冲咖啡", "手冲壶", "你冲咖啡用哪种器材？", "周末想冲咖啡"),
)
_SPEAKER = (
    ("球拍", "直拍", "横拍"),
    ("通勤", "地铁", "轮渡"),
    ("主食", "面条", "米饭"),
    ("宠物", "柯基", "橘猫"),
)
_TOPIC = (
    ("模型", "树脂", "今天打算做个模型"),
    ("照片", "黑白胶片", "聊聊照片"),
    ("键盘", "青轴", "换个键盘试试"),
    ("3D打印", "尼龙丝", "3D打印"),
    ("游泳", "自由泳", "下班去游泳"),
    ("跑步", "晨跑", "明天跑步"),
    ("旅行", "背包游", "又想出去旅行"),
    ("焊接", "无铅焊锡", "继续焊接"),
)
_CHANGE = (
    ("骑车", "公路车", "折叠车"),
    ("班次", "早班", "夜班"),
    ("手机", "星云甲", "星云乙"),
    ("工作室", "北楼", "南楼"),
    ("茶叶", "龙井", "铁观音"),
    ("编辑器", "Vim", "Emacs"),
    ("训练场", "石桥馆", "云帆馆"),
    ("鱼缸", "方缸", "圆缸"),
)
_EPISODES = (
    ("巡展", "栖鹭馆"),
    ("露营", "青岚山"),
    ("朗诵", "雾海诗集"),
    ("研讨", "计算几何"),
    ("比赛", "银奖"),
    ("义卖", "木雕"),
    ("合唱", "春潮"),
    ("开源节", "SQLite工坊"),
)


def _cases() -> tuple[dict[str, Original], tuple[Probe, ...]]:
    events: list[Original] = []
    probes: list[Probe] = []
    for i, (topic, value, question, query) in enumerate(_SHORT):
        key, actor = f"s{i}", str(200 + i)
        events.append(
            Original(key, actor, topic, value, value, question, private=i == 2, reply=i % 2 == 0)
        )
        probes.append(Probe(key, "short", actor, query, key))
    for i, (topic, left, right) in enumerate(_SPEAKER):
        for j, value in enumerate((left, right)):
            key, actor = f"p{i}{j}", str(210 + 2 * i + j)
            events.append(Original(key, actor, topic, value, f"我的{topic}是{value}。", reply=True))
            probes.append(
                Probe(key, "speaker", actor, f"我说过{topic}吗？", key, (f"p{i}{1 - j}",))
            )
    for i, (topic, value, query) in enumerate(_TOPIC):
        key, actor = f"t{i}", str(220 + i)
        events.append(Original(key, actor, topic, value, f"我喜欢的{topic}方式是{value}。"))
        probes.append(Probe(key, "topic", actor, query, key))
    for i, (topic, old, new) in enumerate(_CHANGE):
        key, actor, previous = f"c{i}", str(230 + i), f"old{i}"
        if i == 0:
            actor, previous = "200", "s0"
        else:
            events.append(Original(previous, actor, topic, old, f"我的{topic}是{old}。"))
        events.append(
            Original(key, actor, topic, new, f"我的{topic}换成{new}了。", replaces=previous)
        )
        probes.append(Probe(key, "change", actor, f"还记得{topic}吗？", key, (previous,), LAST))
    for i, (topic, value) in enumerate(_EPISODES):
        key, actor = f"e{i}", str(240 + i)
        events.append(Original(key, actor, topic, value, f"参加{topic}：{value}。", imported=True))
        probes.append(Probe(key, "episode", actor, f"还记得{topic}吗？", key))
    # The bicycle case has more related reports than slots and two namesakes.
    for i, value in enumerate(("山地车", "旅行车", "砾石车", "小轮车", "死飞车", "越野车")):
        events.append(
            Original(f"other{i}", str(250 + i), "骑车", value, f"我的骑车装备是{value}。")
        )
    for i in range(3):
        topic = _SPEAKER[i][0]
        probes.append(
            Probe(f"w{i}", "wrong", "298", f"我说过{topic}吗？", forbidden=(f"p{i}0", f"p{i}1"))
        )
        key, topic, value = f"m{i}", ("钓鱼", "滑雪", "跳舞")[i], ("矶竿", "单板", "华尔兹")[i]
        events.append(
            Original(key, "298", topic, value, f"我喜欢{topic}，用{value}。", forwarded=True)
        )
        probes.append(Probe(key, "missing", "298", f"还记得{topic}吗？", forbidden=(key,)))
        changed = next(event for event in events if event.key == f"c{i}")
        probes.append(
            Probe(
                f"r{i}",
                "stale",
                changed.actor,
                f"还记得{_CHANGE[i][1]}吗？",
                forbidden=(changed.replaces,),
                at=LAST,
            )
        )
        key, topic, value = f"x{i}", ("园艺", "陶艺", "烹饪")[i], ("薄荷", "青瓷", "蒸鱼")[i]
        events.append(
            Original(
                key,
                "298",
                topic,
                value,
                f"我喜欢{topic}，尤其是{value}。",
                imported=True,
                excluded=True,
            )
        )
        probes.append(Probe(key, "excluded", "298", f"还记得{topic}吗？", forbidden=(key,)))
    events.insert(1, events.pop(next(i for i, e in enumerate(events) if e.key == "other0")))
    events.sort(key=lambda event: event.observed)
    return {event.key: event for event in events}, tuple(probes)


ORIGINALS, PROBES = _cases()

# Measured at M1. Unlisted probes missed. These ranks are comparison data,
# never inputs to the organ scripts or the retrieval adapters.
SEEDED_RANKS = dict.fromkeys(
    [
        "s2",
        "s6",
        "p00",
        "p01",
        "p10",
        "p11",
        "p20",
        "p21",
        "p30",
        "p31",
        "c0",
        "c1",
        "c2",
        "c3",
        "c4",
        "c5",
        "c6",
        "c7",
        "e0",
        "e1",
        "e2",
        "e3",
        "e4",
        "e5",
        "e6",
        "e7",
    ],
    1,
)
ORIGINAL_RANKS = SEEDED_RANKS | dict.fromkeys(
    ["s6", "c0", "c1", "c2", "c3", "c4", "c5", "c6", "c7"], 2
)


@dataclass(frozen=True)
class Message:
    key: str
    actor: str
    text: str
    target: str = ""
    forwarded: bool = False


def windows(when: datetime) -> tuple[tuple[Message, ...], ...]:
    """Separate the private exchange. Keep every group exchange on one route."""
    events = [e for e in ORIGINALS.values() if e.observed == when and not e.imported]
    group = [e for e in events if not e.private]
    batches = [*batched(group, 12), *((e,) for e in events if e.private)]
    result = []
    for batch in batches:
        rows = []
        for event in batch:
            if event.question:
                rows.append(Message("q-" + event.key, "100", event.question, event.actor))
            rows.append(Message(event.key, event.actor, event.statement, forwarded=event.forwarded))
            if event.reply:
                rows.append(Message("a-" + event.key, "100", "这个细节我记下来了。", event.key))
        if not batch[0].private:
            rows.extend(
                Message(f"f-{batch[0].key}-{i}", "299", "嗯。") for i in range(len(rows), 36)
            )
        result.append(tuple(rows))
    return tuple(result)


def score(
    results: Mapping[str, Sequence[Evidence]], cap: int = CAP
) -> tuple[dict[str, int], dict[str, int], tuple[str, ...]]:
    """One outcome per probe, with absent results included in the denominator."""
    hits: dict[str, int] = {name: 0 for name in GROUPS}
    ranks: dict[str, int] = {}
    violations: list[str] = []
    for probe in PROBES:
        unique: set[str] = set()
        invalid = {
            event.key
            for event in ORIGINALS.values()
            if event.forwarded or event.excluded or event.observed > probe.at
        }
        invalid.update(
            event.replaces
            for event in ORIGINALS.values()
            if event.replaces and event.observed <= probe.at
        )
        invalid.update(probe.forbidden)
        for item in results.get(probe.label, ()):
            original = ORIGINALS.get(item.key)
            if (
                item.key in invalid
                or any(ORIGINALS[key].value in item.text for key in invalid)
                or (original is not None and original.actor != item.actor)
                or (probe.group in ("speaker", "wrong") and item.actor != probe.actor)
            ):
                violations.append(probe.label)
            if item.key in unique:
                continue
            unique.add(item.key)
            if not probe.expected or len(unique) > min(cap, CAP):
                continue
            source = ORIGINALS[probe.expected]
            if (
                item.key == source.key
                and item.actor == probe.actor
                and source.value in item.text
                and item.observed is not None
                and source.observed <= item.observed < source.observed + timedelta(days=1)
            ):
                ranks[probe.label] = len(unique)
                hits[probe.group] += 1
    return hits, ranks, tuple(violations)
