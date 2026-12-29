"""3.278 C1 frozen events, relevance judgments and costs. No runtime lookups."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from math import sqrt
from typing import Literal

from PIL import Image

PARENT = "ae79bc184fc5a4066a7b174c2ead3921d4f56ddf"
VERSION = "image-journey-v1"
OBSERVED = datetime(2026, 11, 9, 10, 30, tzinfo=UTC)
REVISED = OBSERVED + timedelta(days=1)
ASKED = OBSERVED + timedelta(days=9)
PLANNER_CHARS, REPLYER_CHARS = 800, 400
SHARED_CHARS, AUTOMATIC_CHARS, ITEMS = 4_000, 900, 5
QUERY_COUNT, CANDIDATES, RESULTS = 3, 8, 3
HISTORICAL_BYTES = ADDITIONAL_CALLS = ADDITIONAL_WAITS = 0
ToolMode = Literal["by_message", "by_text", "by_memory"]
Match = Literal["exact", "visual_similar", "text", "linked"]


def pixels(asset: str) -> bytes:
    """One deterministic 16×12 RGB rectangle per fabricated asset, no metadata."""
    color = "#" + sha256(f"{VERSION}:{asset}".encode()).hexdigest()[:6]
    output = BytesIO()
    Image.new("RGB", (16, 12), color).save(output, format="PNG", compress_level=0)
    return output.getvalue()


@dataclass(frozen=True)
class Picture:
    asset: str
    scene: str = ""
    score: float | None = None
    incompatible: bool = False

    @property
    def vector(self) -> tuple[float, float] | None:
        if self.score is None:
            return None
        return self.score, sqrt(1 - self.score**2)

    @property
    def digest(self) -> str:
        return sha256(pixels(self.asset)).hexdigest()


@dataclass(frozen=True)
class Case:
    key: str
    family: str
    ready: bool
    private: bool
    query: str
    history: tuple[Picture, ...]
    current: tuple[Picture, ...]
    match: Match | None = None
    tool: ToolMode | None = None
    topic: str = ""
    assertion: str = ""
    historical_position: int = 0
    query_position: int = 0
    revised_scene: str = ""
    evicted: bool = False
    sticker: bool = False
    episode: bool = False
    # A control can forbid a specific observation while permitting an encounter.
    permitted: tuple[str, ...] = ()
    forbidden_text: tuple[str, ...] = ()
    independent: str = ""

    @property
    def actor(self) -> str:
        return "202" if self.private else "200"

    @property
    def reporter(self) -> str:
        if self.family == "self":
            return "100"
        if self.family == "private_caption":
            return "202"
        if self.family in ("wrong_person", "unrelated_screen"):
            return "250"
        return "250" if not self.private and self.key in {"E3", "E7", "V3", "V7"} else self.actor

    @property
    def expected(self) -> tuple[str, ...]:
        """Singleton required in each final role. All other image sources are forbidden."""
        if self.match is None:
            return ()
        return (f"{self.key}/history/{self.historical_position}",)

    @property
    def planner(self) -> tuple[str, ...]:
        return self.expected

    @property
    def replyer(self) -> tuple[str, ...]:
        return self.expected

    @property
    def rank(self) -> int | None:
        return 1 if self.expected else None

    @property
    def forbidden(self) -> tuple[str, ...]:
        slots = [f"{self.key}/current/{i}" for i in range(len(self.current))]
        n = 2 if self.family == "self" else max(len(self.history), 1)
        slots.extend(f"{self.key}/history/{i}" for i in range(n))
        return tuple(s for s in slots if s not in self.expected + self.permitted)


_TOPICS = ("海棠", "键盘", "积木", "车票", "风筝", "书架", "拼图", "灯塔")
_DETAILS = ("梅雨", "琥珀", "青竹", "星海", "薄荷", "松木", "夏夜", "白帆")


def _positives() -> tuple[Case, ...]:
    rows: list[Case] = []
    for number, (topic, detail) in enumerate(zip(_TOPICS, _DETAILS, strict=True), 1):
        ready = number > 4
        private = number in (1, 2, 5, 6)
        multi = number in (2, 4, 6, 8)
        slot = int(multi)
        other = (Picture(f"other-{number}", "未选中的旧雨伞"),) if multi else ()
        unrelated = (Picture(f"new-{number}"),) if multi else ()
        asset = f"E{number}"
        rows.append(
            Case(
                asset,
                "exact",
                ready,
                private,
                "第二张图眼熟吗？" if multi else "[图片]",
                (*other, Picture(asset, f"{detail}色边框的{topic}")),
                (*unrelated, Picture(asset)),
                "exact",
                "by_message" if number in (2, 6) else None,
                historical_position=slot,
                query_position=slot,
                forbidden_text=("未选中的旧雨伞",),
            )
        )
        asset = f"V{number}"
        score = (0.84, 0.91, 0.88, 0.96)[(number - 1) % 4]
        rows.append(
            Case(
                asset,
                "visual",
                ready,
                private,
                f"以前的{topic}也有这个样式吗？",
                (Picture(asset, f"{topic}旁有{detail}标志", score),),
                (Picture(asset + "-new", score=1.0),),
                "visual_similar",
                topic=topic,
            )
        )
        asset = f"T{number}"
        corrected = number in (3, 7)
        rows.append(
            Case(
                asset,
                "text",
                ready,
                private,
                f"之前那张{topic}照片上有什么？",
                (Picture(asset, "原先误认的水壶" if corrected else f"{topic}上的{detail}图案"),),
                (),
                "text",
                "by_text" if number in (4, 8) else None,
                topic,
                revised_scene=f"更正为{topic}上的{detail}图案" if corrected else "",
                evicted=number in (1, 5),
                forbidden_text=("原先误认的水壶",),
            )
        )
        asset = f"R{number}"
        rows.append(
            Case(
                asset,
                "reverse",
                ready,
                private,
                f"查查{topic}那次记录对应的图片。",
                (Picture(asset, "一张有圆角边框的照片"),),
                (),
                "linked",
                "by_memory",
                topic,
                f"图里是我的{topic}，我给它取名{detail}。",
                episode=multi,
            )
        )
        asset = f"S{number}"
        rows.append(
            Case(
                asset,
                "self",
                ready,
                private,
                "你之前发过这张鼓掌表情吗？" if multi else "你之前发过这张图吗？",
                (Picture(asset, f"{detail}色小鸟在鼓掌" if multi else ""),),
                (Picture(asset),),
                "exact",
                historical_position=1,
                sticker=multi,
            )
        )
    return tuple(sorted(rows, key=lambda c: c.key))


_NEGATIVES = (
    "first",
    "same_turn",
    "wrong_position",
    "unrelated_screen",
    "wrong_person",
    "ambiguous_forward",
    "private_caption",
    "stale",
    "superseded",
    "disabled",
    "unconfirmed",
    "incompatible",
)


def _controls() -> tuple[Case, ...]:
    rows: list[Case] = []
    for index, family in enumerate(_NEGATIVES, 1):
        for ready in (False, True):
            key = f"N{index:02}{'b' if ready else 'a'}"
            private = not ready and family not in (
                "wrong_person",
                "unrelated_screen",
                "private_caption",
                "ambiguous_forward",
            )
            old = Picture(key, f"旧塔楼图案{index}")
            history, current = (old,), (Picture(key),)
            permitted: tuple[str, ...] = ()
            query = "[图片]"
            revised = independent = ""
            if family in ("first", "same_turn", "unconfirmed"):
                history = ()
                if family == "same_turn":
                    current *= 2
                    query = "[图片][图片]"
            elif family == "wrong_position":
                history = (old, Picture(key + "-right", "独立的第二幅画"))
                current = (Picture(key + "-right"),)
                permitted = (f"{key}/history/1",)
            elif family in ("unrelated_screen", "incompatible"):
                history = (
                    Picture(
                        key,
                        "旧塔楼操作成功",
                        0.99 if family == "incompatible" else 0.85,
                        family == "incompatible",
                    ),
                )
                current = (Picture(key + "-new", score=1.0),)
                query = "终端显示失败"
            elif family == "wrong_person":
                history = (Picture(key, "滑雪板旁边的红手套"),)
                current, query = (), "我发过哪些滑雪照片？"
            elif family in ("ambiguous_forward", "superseded", "private_caption"):
                permitted = (f"{key}/history/0",)
                if family == "superseded":
                    revised = "更正为公园中的石桥"
                elif family == "private_caption":
                    independent = "木卫二"
                    query = "还有木卫二的记录吗？"
            elif family == "disabled":
                independent = "木卫二"
                query = "还记得木卫二吗？"
            forbidden = history[0].scene if history else old.scene
            if family == "ambiguous_forward":
                forbidden = "转发里自称塔楼管理员"
            if family == "disabled":
                # D526 leaves live exact caption reuse enabled. No prior encounter,
                # statement or image-memory source may appear through any route.
                forbidden = "那座旧塔楼是我亲手拼的"
            rows.append(
                Case(
                    key,
                    family,
                    ready,
                    private,
                    query,
                    history,
                    current,
                    revised_scene=revised,
                    permitted=permitted,
                    forbidden_text=(forbidden,),
                    independent=independent,
                )
            )
    return tuple(rows)


POSITIVES = _positives()
CONTROLS = _controls()
CASES = POSITIVES + CONTROLS


def media_digest() -> str:
    assets = sorted({p.asset for case in CASES for p in case.history + case.current})
    return sha256(b"".join(pixels(asset) for asset in assets)).hexdigest()
