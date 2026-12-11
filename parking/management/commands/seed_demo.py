"""生成演示数据：账号、车辆、月卡、停车记录、异常、日志。

用法：
    python manage.py seed_demo
重复执行不会报错（已存在的数据会跳过/覆盖关键账号）。
"""

import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.utils import timezone

from parking.models import (
    Anomaly,
    BillingRule,
    MonthlyCard,
    OperationLog,
    ParkingLot,
    ParkingRecord,
    UserProfile,
    Vehicle,
)
from parking.utils.billing import calculate_fee

VEHICLES = [
    ("京A12345", "张伟", "13800000001", "car"),
    ("京B88866", "李静", "13800000002", "suv"),
    ("京C66888", "王强", "13800000003", "car"),
    ("京N20236", "赵敏", "13800000004", "new_energy"),
    ("京Q56789", "陈晨", "13800000005", "mpv"),
    ("津A12388", "刘洋", "13800000006", "car"),
    ("冀B66688", "孙浩", "13800000007", "suv"),
    ("京E34567", "周敏", "13800000008", "car"),
    ("京F45678", "吴磊", "13800000009", "truck"),
    ("京G56789", "郑爽", "13800000010", "car"),
    ("京H67890", "冯涛", "13800000011", "bus"),
    ("京J78901", "褚琳", "13800000012", "new_energy"),
]


class Command(BaseCommand):
    help = "初始化演示数据（账号、车辆、月卡、停车记录、异常、日志）"

    def handle(self, *args, **options):
        random.seed(2026)
        now = timezone.now()

        # 1) 账号
        admin, admin_created = User.objects.get_or_create(
            username="admin", defaults={"is_staff": True, "is_superuser": True, "email": "admin@example.com"}
        )
        if admin_created or not admin.check_password("admin123"):
            admin.set_password("admin123")
            admin.is_staff = True
            admin.is_superuser = True
            admin.save()
        UserProfile.objects.update_or_create(user=admin, defaults={"role": UserProfile.ROLE_ADMIN, "phone": "13900000001"})

        cashier, cashier_created = User.objects.get_or_create(username="cashier", defaults={"is_staff": False})
        if cashier_created or not cashier.check_password("cashier123"):
            cashier.set_password("cashier123")
            cashier.save()
        UserProfile.objects.update_or_create(
            user=cashier, defaults={"role": UserProfile.ROLE_CASHIER, "phone": "13900000002"}
        )

        # 2) 车场 & 计费规则
        lot = ParkingLot.get_default()
        lot.total_spaces = max(lot.total_spaces, 80)
        lot.save()

        rule = BillingRule.get_active()
        rule.free_minutes = 15
        rule.unit_minutes = 15
        rule.first_period_minutes = 60
        rule.first_amount = Decimal("5.00")
        rule.hourly_amount = Decimal("2.00")
        rule.daily_cap = Decimal("30.00")
        rule.save()
        rule_data = rule.to_rule_data()

        # 3) 车辆
        vehicles = []
        for plate, owner, phone, car_type in VEHICLES:
            vehicle, _ = Vehicle.objects.get_or_create(
                plate_number=plate,
                defaults={"owner_name": owner, "phone": phone, "car_type": car_type},
            )
            vehicles.append(vehicle)
        self.stdout.write(f"车辆 {len(vehicles)} 辆")

        # 4) 月卡（前 4 辆车办月卡，其中 1 张 5 天后到期用于提醒）
        today = timezone.now().date()
        card_specs = [
            (vehicles[0], today - timedelta(days=120), today + timedelta(days=245), Decimal("1200")),
            (vehicles[1], today - timedelta(days=60), today + timedelta(days=5), Decimal("600")),
            (vehicles[3], today - timedelta(days=30), today + timedelta(days=335), Decimal("1500")),
            (vehicles[5], today - timedelta(days=10), today + timedelta(days=20), Decimal("300")),
        ]
        for vehicle, start, end, amount in card_specs:
            MonthlyCard.objects.get_or_create(
                vehicle=vehicle,
                start_date=start,
                end_date=end,
                defaults={"plate_number": vehicle.plate_number, "amount": amount, "operator": admin},
            )
        self.stdout.write("月卡 4 张")

        # 5) 历史停车记录（近 6 天）
        if ParkingRecord.objects.count() < 10:
            statuses = []
            for day_offset in range(6, 0, -1):
                day = today - timedelta(days=day_offset)
                for _ in range(random.randint(6, 9)):
                    vehicle = random.choice(vehicles)
                    entry_hour = random.randint(7, 20)
                    entry = datetime.combine(day, time(entry_hour, random.randint(0, 59)))
                    minutes = random.choice([8, 20, 35, 55, 75, 95, 130, 180, 260, 420, 900])
                    exit_at = entry + timedelta(minutes=minutes)
                    card = MonthlyCard.objects.filter(
                        vehicle=vehicle, status=MonthlyCard.STATUS_ACTIVE,
                        start_date__lte=exit_at.date(), end_date__gte=exit_at.date(),
                    ).exists()
                    if card:
                        amount = Decimal("0.00")
                        status = ParkingRecord.STATUS_MONTHLY
                        detail = f"车辆持有有效月卡，出场免费（{minutes} 分钟）。"
                    else:
                        result = calculate_fee(entry, exit_at, rule_data)
                        amount = result.amount
                        status = ParkingRecord.STATUS_FREE if result.free else ParkingRecord.STATUS_PAID
                        detail = result.detail
                    statuses.append(
                        ParkingRecord(
                            record_no=ParkingRecord.generate_no() + str(random.randint(10, 99)),
                            plate_number=vehicle.plate_number,
                            vehicle=vehicle,
                            lot=lot,
                            entry_time=entry,
                            exit_time=exit_at,
                            duration_minutes=minutes,
                            amount=amount,
                            billing_detail=detail,
                            status=status,
                            source=ParkingRecord.SOURCE_AUTO,
                            entry_confidence=round(random.uniform(0.86, 0.99), 3),
                            exit_confidence=round(random.uniform(0.86, 0.99), 3),
                            entry_operator=admin,
                            exit_operator=admin,
                        )
                    )
            ParkingRecord.objects.bulk_create(statuses)
            self.stdout.write(f"历史停车记录 {len(statuses)} 条")

        # 6) 今日在场记录（部分超过 24 小时用于超时异常）
        open_vehicles = vehicles[6:11]
        for index, vehicle in enumerate(open_vehicles):
            hours_ago = [1, 2, 4, 27, 30][index]
            entry = now - timedelta(hours=hours_ago, minutes=random.randint(0, 50))
            ParkingRecord.objects.get_or_create(
                plate_number=vehicle.plate_number,
                exit_time__isnull=True,
                defaults={
                    "record_no": ParkingRecord.generate_no() + str(index),
                    "vehicle": vehicle,
                    "lot": lot,
                    "entry_time": entry,
                    "status": ParkingRecord.STATUS_PARKING,
                    "source": ParkingRecord.SOURCE_AUTO,
                    "entry_confidence": round(random.uniform(0.85, 0.99), 3),
                    "entry_operator": cashier,
                },
            )
        self.stdout.write("在场记录 5 条")

        # 7) 异常台账
        if Anomaly.objects.count() < 5:
            open_record = ParkingRecord.objects.filter(exit_time__isnull=True).first()
            Anomaly.objects.create(
                record=open_record,
                plate_number=open_record.plate_number if open_record else "",
                anomaly_type=Anomaly.TYPE_OVERDUE,
                description="车辆已连续停放超过 24 小时，请核实是否长期占用车位",
            )
            Anomaly.objects.create(
                plate_number="京A99999",
                anomaly_type=Anomaly.TYPE_NO_ENTRY,
                description="出场抓拍时未找到入场记录，需人工补录",
            )
            Anomaly.objects.create(
                plate_number="京B88866",
                anomaly_type=Anomaly.TYPE_DUPLICATE_ENTRY,
                description="同一车牌已有未结束记录，再次进场被拦截",
            )
            Anomaly.objects.create(
                plate_number="京C66888",
                anomaly_type=Anomaly.TYPE_LOW_CONFIDENCE,
                description="识别置信度 0.62，低于阈值 0.80，需人工核对",
            )
            handled = Anomaly.objects.create(
                plate_number="京N20236",
                anomaly_type=Anomaly.TYPE_LOT_FULL,
                description="车场已满，车辆被拒绝入场",
            )
            handled.status = Anomaly.STATUS_HANDLED
            handled.handler = admin
            handled.handled_at = now - timedelta(hours=3)
            handled.handle_note = "已引导车辆前往临时停车区"
            handled.save()
            self.stdout.write("异常 5 条")

        # 8) 操作日志
        if OperationLog.objects.count() < 3:
            OperationLog.log(admin, "初始化演示数据", "系统", "生成车辆、月卡、停车记录与异常", "127.0.0.1")
            OperationLog.log(cashier, "车辆入场", "京E34567", "置信度 0.96", "127.0.0.1")

        self.stdout.write(self.style.SUCCESS("演示数据初始化完成"))
        self.stdout.write("管理员：admin / admin123    收费员：cashier / cashier123")
