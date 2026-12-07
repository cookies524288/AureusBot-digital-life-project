"""身体 Body：读真实来源，算出身体信号（04 号文档，D56）。

信号有精力、疲劳、压力、睡眠、社交需求（D76）。身体只读：账本和时钟是它的来源，
它不写任何状态。同时它是安全网关的「精力闸门」：每日额度花完后，可选的调用被拒绝，
回应用户的不受影响。
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from aureus.body.energy import UNLIMITED_READING, EnergyReading, compute_energy
from aureus.body.signals import (
    CircadianReading,
    FatigueReading,
    GlobalBoredomReading,
    SleepReading,
    SocialBatteryReading,
    SocialNeedReading,
    StressReading,
    compute_circadian_vitality,
    compute_fatigue,
    compute_global_boredom,
    compute_sleep,
    compute_social_battery,
    compute_social_need,
    compute_stress,
)
from aureus.common import BodyConfig, BudgetCalendar, Clock
from aureus.organs import CallPurpose
from aureus.safety import Ledger

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BodyReading:
    """某一刻全部身体信号的读数。"""

    energy: EnergyReading
    fatigue: FatigueReading
    stress: StressReading
    sleep: SleepReading
    social_need: SocialNeedReading = field(default_factory=lambda: SocialNeedReading(enabled=False))
    social_battery: SocialBatteryReading = field(default_factory=SocialBatteryReading)
    circadian: CircadianReading = field(default_factory=CircadianReading)
    boredom: GlobalBoredomReading = field(default_factory=GlobalBoredomReading)


class Body:
    """身体：此刻的各项身体信号读数。"""

    def __init__(
        self,
        config: BodyConfig,
        monthly_token_limit: int | None,
        ledger: Ledger,
        clock: Clock,
        calendar: BudgetCalendar,
    ) -> None:
        """创建身体。账本要由调用方先打开。

        Args:
            config: 各信号的开关和参数。
            monthly_token_limit: 月度 token 上限（[safety] 的 monthly_token_limit），None 表示不限。
            ledger: 用量的来源。
            clock: 时钟，所有时间都从它取。
            calendar: 一天和一个月的边界，必须和账本用同一个。
        """
        self._config = config
        self._monthly_token_limit = monthly_token_limit
        self._ledger = ledger
        self._clock = clock
        self._calendar = calendar
        self._started_at = clock.now()

    @property
    def config(self) -> BodyConfig:
        """身体配置（心跳按它决定要不要攒消息、夜里要不要放慢）。"""
        return self._config

    def read(
        self,
        last_conversation_at: datetime | None = None,
        *,
        social_deliveries: Sequence[tuple[datetime, bool]] = (),
        last_stimulation_at: datetime | None = None,
    ) -> BodyReading:
        """读全部信号。

        Args:
            last_conversation_at: 上一次和用户有效对话的时刻，由心跳提供（D76）。
            social_deliveries: 十二小时内成功投递的对话轮次，含时间与群聊标记（D338）。
            last_stimulation_at: 上一次从时间线确认的有效活动时刻（D338）。

        Raises:
            Exception: 账本读不了时原样抛出，理由同 read_energy。
        """
        now = self._clock.now()
        local_now = now.astimezone(self._calendar.timezone)
        sleep = compute_sleep(local_now.hour, self._config)
        circadian = compute_circadian_vitality(local_now, self._config)
        return BodyReading(
            energy=self.read_energy(),
            fatigue=self.read_fatigue(),
            stress=self.read_stress(),
            sleep=sleep,
            social_need=compute_social_need(last_conversation_at, now, self._config),
            social_battery=compute_social_battery(
                social_deliveries, now, self._config, night=sleep.night
            ),
            circadian=circadian,
            boredom=compute_global_boredom(
                now, last_stimulation_at, self._started_at, circadian.vitality, self._config
            ),
        )

    def read_fatigue(self) -> FatigueReading:
        """读疲劳：最近一个窗口里每次调用的时间，按半衰期折算成有效负荷（账本，D190）。"""
        now = self._clock.now()
        if not self._config.fatigue_enabled:
            return compute_fatigue((), now, self._config)
        window = timedelta(minutes=self._config.fatigue_window_minutes)
        call_times = self._ledger.call_times_since(now - window)
        return compute_fatigue(call_times, now, self._config)

    def read_boredom(self, last_stimulation_at: datetime | None) -> GlobalBoredomReading:
        """单独重算无聊值，避免重复查询其他身体信号的账本。"""
        now = self._clock.now()
        circadian = compute_circadian_vitality(
            now.astimezone(self._calendar.timezone), self._config
        )
        return compute_global_boredom(
            now, last_stimulation_at, self._started_at, circadian.vitality, self._config
        )

    def read_stress(self) -> StressReading:
        """读压力：最近的调用成败（账本，D153）。"""
        if not self._config.stress_enabled:
            return compute_stress([], self._config)
        entries = self._ledger.latest_entries(self._config.stress_window_calls)
        outcomes = [(entry.succeeded, entry.failure_reason) for entry in entries]
        return compute_stress(outcomes, self._config)

    def read_sleep(self) -> SleepReading:
        """读睡眠：现在是不是夜间（当地时间，和预算日历用同一个时区）。"""
        local_now = self._clock.now().astimezone(self._calendar.timezone)
        return compute_sleep(local_now.hour, self._config)

    def read_energy(self) -> EnergyReading:
        """读此刻的精力。

        Raises:
            Exception: 账本读不了时原样抛出；调用方决定怎么办（网关当作不允许，
                显示的地方当作读不到）。
        """
        if not self._config.energy_enabled or self._monthly_token_limit is None:
            return UNLIMITED_READING
        now = self._clock.now()
        return compute_energy(
            monthly_limit=self._monthly_token_limit,
            used_this_month=self._ledger.tokens_used_in_month(now),
            used_today=self._ledger.tokens_used_in_day(now),
            days_left_in_month=self._calendar.days_left_in_month(now),
            config=self._config,
        )

    def refusal_reason(self, purpose: CallPurpose) -> str | None:
        """这次调用按精力该不该拒绝；该拒绝时返回原因，放行返回 None。

        回应用户的调用不看每日额度：用户开口就该有回应，花多了由月度上限兜底，
        后面每天的额度会自动变小。可选的调用（探索、闲聊）用到每日额度扣掉留给用户那份
        就停，推到明天。
        """
        if purpose is CallPurpose.USER_REPLY:
            return None
        reading = self.read_energy()
        if not reading.limited:
            return None
        assert reading.used_today is not None and reading.optional_ceiling is not None
        if reading.used_today >= reading.optional_ceiling:
            return (
                f"精力{reading.tier.value}：今天已用 {reading.used_today} token，"
                f"可选的调用最多用 {reading.optional_ceiling}"
                f"（今日额度 {reading.daily_quota}，其余留给回应用户），明天再说"
            )
        return None
