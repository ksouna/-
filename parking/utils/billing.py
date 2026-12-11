"""
计费模块（纯函数，不依赖 Django / 数据库）

规则（需求文档）：
    1. 免费 15 分钟：停车总时长不超过 15 分钟不收钱；
    2. 首小时 5 元（首段时长 60 分钟）；
    3. 之后 2 元/小时，按 15 分钟向上取整（即每个 15 分钟 0.5 元）；
    4. 单日封顶 30 元；
    5. 跨天按自然日分别计算，每天单独封顶后相加。

这里只做"数学计算"，规则参数由调用方从数据库 BillingRule 读出来传进来，
所以视图层没有任何写死的金额，改规则只需要改数据库/配置。
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0.00")


def _money(value) -> Decimal:
    """统一保留两位小数，四舍五入。"""
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _ceil_minutes(delta: timedelta) -> int:
    """时长向上取整到分钟：1 秒也算 1 分钟。"""
    seconds = max(delta.total_seconds(), 0)
    return int(-(-seconds // 60))


@dataclass
class BillingRuleData:
    """计费规则的数据载体，字段含义与 BillingRule 模型一致。"""

    free_minutes: int = 15
    unit_minutes: int = 15
    first_period_minutes: int = 60
    first_amount: Decimal = Decimal("5")
    hourly_amount: Decimal = Decimal("2")
    daily_cap: Decimal = Decimal("30")
    name: str = "默认计费规则"


@dataclass
class DayCharge:
    """某一天的费用明细，用于生成"计费明细文本"和前端展示。"""

    day: date
    minutes: int
    amount: Decimal
    text: str = ""


@dataclass
class BillingResult:
    """计费结果。"""

    amount: Decimal = ZERO
    duration_minutes: int = 0
    free: bool = False
    detail: str = ""
    days: list = field(default_factory=list)

    def as_dict(self):
        return {
            "amount": float(self.amount),
            "duration_minutes": self.duration_minutes,
            "free": self.free,
            "detail": self.detail,
            "days": [
                {"date": d.day.strftime("%Y-%m-%d"), "minutes": d.minutes, "amount": float(d.amount), "text": d.text}
                for d in self.days
            ],
        }


def _unit_price(rule: BillingRuleData) -> Decimal:
    """每个计费单位的价格：后续单价按小时折算到单位分钟（2 元/小时 -> 0.5 元/15 分钟）。"""
    if rule.unit_minutes <= 0:
        return ZERO
    return Decimal(rule.hourly_amount) * Decimal(rule.unit_minutes) / Decimal(60)


def charge_one_day(minutes: int, rule: BillingRuleData) -> Decimal:
    """
    计算"单日"内的费用（不含免费时长判断，免费在整体时长处判断）。

    例：90 分钟 -> 首 60 分钟 5 元 + 剩余 30 分钟按 15 分钟计 2 个单位 = 1 元，共 6 元。
    """
    if minutes <= 0:
        return ZERO

    first_period = max(rule.first_period_minutes, 0)
    first_amount = Decimal(rule.first_amount)

    if minutes <= first_period:
        fee = first_amount
    else:
        rest = minutes - first_period
        unit = max(rule.unit_minutes, 1)
        units = -(-rest // unit)  # 向上取整
        fee = first_amount + _unit_price(rule) * units

    if rule.daily_cap and Decimal(rule.daily_cap) > 0:
        fee = min(fee, Decimal(rule.daily_cap))
    return _money(fee)


def _split_by_day(entry_time: datetime, exit_time: datetime):
    """把一次停车按自然日切分，返回 [(日期, 该日分钟数), ...]。"""
    segments = []
    current = entry_time
    while current < exit_time:
        day_start = datetime.combine(current.date(), time.min)
        next_day = day_start + timedelta(days=1)
        segment_end = min(next_day, exit_time)
        minutes = _ceil_minutes(segment_end - current)
        if minutes > 0:
            segments.append((current.date(), minutes))
        current = segment_end
    return segments


def calculate_fee(entry_time: datetime, exit_time: datetime, rule: BillingRuleData = None) -> BillingResult:
    """
    计算停车费。入参是入场、出场时间与规则，返回 BillingResult（金额、时长、明细）。

    超出免费时长后，从入场时间开始完整计费（行业通行做法，明细里会写清楚）。
    """
    rule = rule or BillingRuleData()
    if entry_time is None or exit_time is None:
        raise ValueError("入场时间和出场时间都不能为空")
    if exit_time < entry_time:
        raise ValueError("出场时间不能早于入场时间")

    duration = _ceil_minutes(exit_time - entry_time)
    result = BillingResult(duration_minutes=duration)

    # 1) 免费时长
    if duration <= rule.free_minutes:
        result.free = True
        result.amount = ZERO
        result.detail = (
            f"停车 {duration} 分钟，未超过免费时长 {rule.free_minutes} 分钟，本次免费。"
        )
        return result

    # 2) 按自然日分别计费，每天单独封顶
    days = []
    total = ZERO
    for day, minutes in _split_by_day(entry_time, exit_time):
        amount = charge_one_day(minutes, rule)
        total += amount
        if minutes <= rule.first_period_minutes:
            text = f"{minutes} 分钟（首段 {rule.first_period_minutes} 分钟内）{amount} 元"
        else:
            rest = minutes - rule.first_period_minutes
            units = -(-rest // max(rule.unit_minutes, 1))
            text = (
                f"{minutes} 分钟：首 {rule.first_period_minutes} 分钟 {rule.first_amount} 元"
                f" + 超出 {rest} 分钟按 {rule.unit_minutes} 分钟计 {units} 个单位"
                f"（{_unit_price(rule)} 元/单位），小计 {amount} 元"
            )
            if rule.daily_cap and amount >= Decimal(rule.daily_cap):
                text += f"（已封顶 {rule.daily_cap} 元）"
        days.append(DayCharge(day=day, minutes=minutes, amount=amount, text=text))

    result.days = days
    result.amount = _money(total)
    result.free = False

    lines = [
        f"停车 {duration // 60} 小时 {duration % 60} 分钟（共 {duration} 分钟），"
        f"免费时长 {rule.free_minutes} 分钟已超出，开始计费。"
    ]
    for item in days:
        lines.append(f"{item.day:%Y-%m-%d}：{item.text}")
    lines.append(f"合计应收 {result.amount} 元（单日封顶 {rule.daily_cap} 元）。")
    result.detail = "\n".join(lines)
    return result


def format_money(value) -> str:
    return f"{_money(value):.2f}"
