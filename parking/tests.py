"""计费规则单元测试（纯函数，不需要数据库）。

运行：python manage.py test parking
"""

from datetime import datetime
from decimal import Decimal

from django.test import SimpleTestCase

from parking.utils.billing import BillingRuleData, calculate_fee, charge_one_day


class BillingTests(SimpleTestCase):
    def setUp(self):
        self.rule = BillingRuleData(
            free_minutes=15,
            unit_minutes=15,
            first_period_minutes=60,
            first_amount=Decimal("5"),
            hourly_amount=Decimal("2"),
            daily_cap=Decimal("30"),
        )

    def calc(self, entry, exit_):
        return calculate_fee(entry, exit_, self.rule)

    def test_free_within_15_minutes(self):
        result = self.calc(datetime(2026, 5, 1, 8, 0), datetime(2026, 5, 1, 8, 10))
        self.assertTrue(result.free)
        self.assertEqual(result.amount, Decimal("0.00"))

    def test_exactly_15_minutes_is_free(self):
        result = self.calc(datetime(2026, 5, 1, 8, 0), datetime(2026, 5, 1, 8, 15))
        self.assertTrue(result.free)

    def test_16_minutes_charge_first_hour(self):
        result = self.calc(datetime(2026, 5, 1, 8, 0), datetime(2026, 5, 1, 8, 16))
        self.assertFalse(result.free)
        self.assertEqual(result.amount, Decimal("5.00"))

    def test_first_hour_is_five(self):
        result = self.calc(datetime(2026, 5, 1, 8, 0), datetime(2026, 5, 1, 9, 0))
        self.assertEqual(result.amount, Decimal("5.00"))

    def test_61_minutes_rounds_up_one_unit(self):
        # 超出 1 分钟也要按 15 分钟一个单位收费：5 + 0.5 = 5.5
        result = self.calc(datetime(2026, 5, 1, 8, 0), datetime(2026, 5, 1, 9, 1))
        self.assertEqual(result.amount, Decimal("5.50"))

    def test_90_minutes_is_six(self):
        result = self.calc(datetime(2026, 5, 1, 8, 0), datetime(2026, 5, 1, 9, 30))
        self.assertEqual(result.amount, Decimal("6.00"))
        self.assertIn("合计应收 6.00 元", result.detail)

    def test_eight_hours(self):
        # 480 分钟：5 + ceil(420/15)=28 个单位 * 0.5 = 14，共 19
        result = self.calc(datetime(2026, 5, 1, 8, 0), datetime(2026, 5, 1, 16, 0))
        self.assertEqual(result.amount, Decimal("19.00"))

    def test_daily_cap(self):
        # 16 小时：本应 5 + 30 = 35，封顶 30
        result = self.calc(datetime(2026, 5, 1, 6, 0), datetime(2026, 5, 1, 22, 0))
        self.assertEqual(result.amount, Decimal("30.00"))

    def test_cross_day_split_by_natural_day(self):
        # 23:00 入场，次日 01:00 出场：两天各 60 分钟，各 5 元
        result = self.calc(datetime(2026, 5, 1, 23, 0), datetime(2026, 5, 2, 1, 0))
        self.assertEqual(len(result.days), 2)
        self.assertEqual(result.amount, Decimal("10.00"))

    def test_cross_day_each_day_capped(self):
        # 第一天 15 小时 -> 封顶 30 元；第二天 5 小时 -> 5 + 16 个单位 * 0.5 = 13 元
        result = self.calc(datetime(2026, 5, 1, 9, 0), datetime(2026, 5, 2, 5, 0))
        self.assertEqual(result.amount, Decimal("43.00"))

    def test_charge_one_day(self):
        self.assertEqual(charge_one_day(0, self.rule), Decimal("0.00"))
        self.assertEqual(charge_one_day(30, self.rule), Decimal("5.00"))
        self.assertEqual(charge_one_day(120, self.rule), Decimal("7.00"))
        self.assertEqual(charge_one_day(24 * 60, self.rule), Decimal("30.00"))

    def test_invalid_time_range(self):
        with self.assertRaises(ValueError):
            self.calc(datetime(2026, 5, 1, 10, 0), datetime(2026, 5, 1, 9, 0))
