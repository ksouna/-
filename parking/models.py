"""
智慧停车管理系统 —— 数据模型

共 8 张业务表（需求要求至少 7 张）：
    ParkingLot    车场（总车位、地址）
    Vehicle       车辆档案
    MonthlyCard   月卡
    BillingRule   计费规则
    ParkingRecord 停车记录
    Anomaly       异常台账
    OperationLog  操作日志
    UserProfile   用户角色（配合 Django 自带的 auth_user 使用）
"""

import re
from datetime import datetime

from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone

# 中国车牌：省份简称
PROVINCE_CHARS = "京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领"
# 普通车牌 7 位（省+字母+5 位），新能源 8 位（省+字母+6 位），末位允许"挂学警港澳"
PLATE_PATTERN = (
    r"^[" + PROVINCE_CHARS + r"][A-HJ-NP-Z][A-HJ-NP-Z0-9]{4,5}[A-HJ-NP-Z0-9挂学警港澳]$"
)
PLATE_REGEX = re.compile(PLATE_PATTERN)


def normalize_plate(value: str) -> str:
    """把用户输入的车牌统一成大写、去掉空格和常见分隔符。"""
    if not value:
        return ""
    cleaned = re.sub(r"[\s\-·.]", "", str(value)).upper()
    return cleaned


def is_valid_plate(value: str) -> bool:
    """校验车牌是否符合中国车牌格式（供表单、接口、前端一起使用）。"""
    return bool(PLATE_REGEX.match(normalize_plate(value)))


class UserProfile(models.Model):
    """用户角色表：管理员可以配置车位/规则，收费员只能做进出场等业务。"""

    ROLE_ADMIN = "admin"
    ROLE_CASHIER = "cashier"
    ROLE_CHOICES = [
        (ROLE_ADMIN, "管理员"),
        (ROLE_CASHIER, "收费员"),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile", verbose_name="用户")
    role = models.CharField("角色", max_length=16, choices=ROLE_CHOICES, default=ROLE_CASHIER)
    phone = models.CharField("联系电话", max_length=20, blank=True, default="")
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "用户角色"
        verbose_name_plural = verbose_name
        db_table = "parking_user_profile"

    def __str__(self):
        return f"{self.user.username}({self.get_role_display()})"

    @property
    def is_admin(self):
        return self.role == self.ROLE_ADMIN or self.user.is_superuser


class ParkingLot(models.Model):
    """车场信息：总车位用于判断是否已满、计算占用率。"""

    name = models.CharField("车场名称", max_length=64)
    total_spaces = models.PositiveIntegerField("总车位数", default=80)
    address = models.CharField("地址", max_length=128, blank=True, default="")
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "停车场"
        verbose_name_plural = verbose_name
        db_table = "parking_lot"

    def __str__(self):
        return self.name

    @classmethod
    def get_default(cls):
        """取第一个车场；没有就按配置创建，保证系统开箱可用。"""
        lot = cls.objects.first()
        if lot:
            return lot
        return cls.objects.create(
            name=settings.DEFAULT_LOT_NAME,
            total_spaces=settings.DEFAULT_LOT_TOTAL_SPACES,
            address=settings.DEFAULT_LOT_ADDRESS,
        )


class Vehicle(models.Model):
    """车辆档案。"""

    CAR_TYPES = [
        ("car", "小型轿车"),
        ("suv", "SUV"),
        ("mpv", "MPV"),
        ("truck", "货车"),
        ("bus", "客车"),
        ("new_energy", "新能源"),
    ]
    STATUS_ACTIVE = "active"
    STATUS_DISABLED = "disabled"
    STATUS_CHOICES = [(STATUS_ACTIVE, "正常"), (STATUS_DISABLED, "停用")]

    plate_number = models.CharField("车牌号", max_length=16, unique=True, db_index=True)
    owner_name = models.CharField("车主姓名", max_length=32)
    phone = models.CharField("手机号", max_length=20)
    car_type = models.CharField("车型", max_length=16, choices=CAR_TYPES, default="car")
    photo = models.ImageField("车辆照片", upload_to="vehicles/%Y%m%d", blank=True, null=True)
    status = models.CharField("状态", max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    remark = models.CharField("备注", max_length=128, blank=True, default="")
    created_at = models.DateTimeField("登记时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "车辆档案"
        verbose_name_plural = verbose_name
        db_table = "parking_vehicle"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.plate_number} - {self.owner_name}"

    def save(self, *args, **kwargs):
        # 入库前统一大写，避免"京A12345"和"京a12345"被当成两辆车
        self.plate_number = normalize_plate(self.plate_number)
        super().save(*args, **kwargs)

    def active_monthly_card(self, at=None):
        """返回当前时间有效的月卡（没有则 None）。月卡是"有效期内出场免费"的依据。"""
        at = at or timezone.now()
        return self.monthly_cards.filter(
            status=MonthlyCard.STATUS_ACTIVE,
            start_date__lte=at.date(),
            end_date__gte=at.date(),
        ).first()

    @property
    def has_active_card(self):
        return self.active_monthly_card() is not None

    @property
    def car_type_label(self):
        return self.get_car_type_display()


class MonthlyCard(models.Model):
    """月卡：关联车辆，记录有效期、金额、状态。"""

    STATUS_ACTIVE = "active"
    STATUS_EXPIRED = "expired"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "生效中"),
        (STATUS_EXPIRED, "已过期"),
        (STATUS_CANCELLED, "已作废"),
    ]

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="monthly_cards", verbose_name="车辆")
    plate_number = models.CharField("车牌号", max_length=16, db_index=True)  # 冗余一份，查询/导入统计方便
    start_date = models.DateField("生效日期")
    end_date = models.DateField("到期日期")
    amount = models.DecimalField("金额(元)", max_digits=8, decimal_places=2, default=0)
    status = models.CharField("状态", max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    remark = models.CharField("备注", max_length=128, blank=True, default="")
    operator = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="monthly_cards", verbose_name="经办人"
    )
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "月卡"
        verbose_name_plural = verbose_name
        db_table = "parking_monthly_card"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.plate_number} {self.start_date}~{self.end_date}"

    def save(self, *args, **kwargs):
        self.plate_number = normalize_plate(self.plate_number)
        super().save(*args, **kwargs)

    @property
    def is_valid_now(self):
        today = timezone.now().date()
        return self.status == self.STATUS_ACTIVE and self.start_date <= today <= self.end_date

    @property
    def status_label(self):
        """状态展示：生效中但已过期的记录直接显示"已过期"，避免误读。"""
        if self.status == self.STATUS_ACTIVE and self.end_date < timezone.now().date():
            return "已过期"
        return self.get_status_display()

    @property
    def days_left(self):
        return (self.end_date - timezone.now().date()).days


class BillingRule(models.Model):
    """计费规则（数据库配置，界面可改，视图不写死）。"""

    name = models.CharField("规则名称", max_length=64, default="默认计费规则")
    free_minutes = models.PositiveIntegerField("免费时长(分钟)", default=15)
    unit_minutes = models.PositiveIntegerField("计费单位(分钟)", default=15)
    first_period_minutes = models.PositiveIntegerField("首段时长(分钟)", default=60)
    first_amount = models.DecimalField("首段金额(元)", max_digits=8, decimal_places=2, default=5)
    hourly_amount = models.DecimalField("后续每小时(元)", max_digits=8, decimal_places=2, default=2)
    daily_cap = models.DecimalField("单日封顶(元)", max_digits=8, decimal_places=2, default=30)
    is_active = models.BooleanField("启用", default=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "计费规则"
        verbose_name_plural = verbose_name
        db_table = "parking_billing_rule"

    def __str__(self):
        return self.name

    @classmethod
    def get_active(cls):
        """取启用的规则，没有就建一条默认规则（5 元首小时 + 2 元/小时 + 30 元封顶）。"""
        rule = cls.objects.filter(is_active=True).order_by("-id").first()
        if rule:
            return rule
        return cls.objects.create(name="默认计费规则")

    def to_rule_data(self):
        """转换成 billing.py 里的纯数据对象，让计费函数不依赖 ORM。"""
        from parking.utils.billing import BillingRuleData

        return BillingRuleData(
            free_minutes=self.free_minutes,
            unit_minutes=self.unit_minutes,
            first_period_minutes=self.first_period_minutes,
            first_amount=self.first_amount,
            hourly_amount=self.hourly_amount,
            daily_cap=self.daily_cap,
        )


class ParkingRecord(models.Model):
    """停车记录：一次进出场（或在场的未结束记录）。"""

    STATUS_PARKING = "parking"
    STATUS_PAID = "paid"
    STATUS_FREE = "free"
    STATUS_MONTHLY = "monthly"
    STATUS_ABNORMAL = "abnormal"
    STATUS_CHOICES = [
        (STATUS_PARKING, "在场"),
        (STATUS_PAID, "已收费"),
        (STATUS_FREE, "免费"),
        (STATUS_MONTHLY, "月卡"),
        (STATUS_ABNORMAL, "异常"),
    ]

    SOURCE_AUTO = "auto"
    SOURCE_MANUAL = "manual"
    SOURCE_CHOICES = [(SOURCE_AUTO, "自动识别"), (SOURCE_MANUAL, "人工录入")]

    record_no = models.CharField("记录编号", max_length=32, unique=True, db_index=True)
    plate_number = models.CharField("车牌号", max_length=16, db_index=True)
    vehicle = models.ForeignKey(
        Vehicle, on_delete=models.SET_NULL, null=True, blank=True, related_name="records", verbose_name="关联车辆"
    )
    lot = models.ForeignKey(ParkingLot, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="车场")

    entry_time = models.DateTimeField("入场时间", db_index=True)
    exit_time = models.DateTimeField("出场时间", null=True, blank=True, db_index=True)
    duration_minutes = models.PositiveIntegerField("停车时长(分钟)", default=0)
    amount = models.DecimalField("应收金额(元)", max_digits=8, decimal_places=2, default=0)
    billing_detail = models.TextField("计费明细", blank=True, default="")

    status = models.CharField("状态", max_length=16, choices=STATUS_CHOICES, default=STATUS_PARKING, db_index=True)
    source = models.CharField("来源", max_length=16, choices=SOURCE_CHOICES, default=SOURCE_AUTO)

    entry_image = models.ImageField("入场抓拍", upload_to="records/entry/%Y%m%d", blank=True, null=True)
    exit_image = models.ImageField("出场抓拍", upload_to="records/exit/%Y%m%d", blank=True, null=True)
    entry_confidence = models.FloatField("入场识别置信度", default=0)
    exit_confidence = models.FloatField("出场识别置信度", default=0)

    entry_operator = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="entry_records", verbose_name="入场操作员"
    )
    exit_operator = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="exit_records", verbose_name="出场操作员"
    )
    remark = models.CharField("备注", max_length=255, blank=True, default="")
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        verbose_name = "停车记录"
        verbose_name_plural = verbose_name
        db_table = "parking_record"
        ordering = ["-entry_time", "-id"]

    def __str__(self):
        return f"{self.record_no} {self.plate_number}"

    @staticmethod
    def generate_no():
        """记录编号：P + 年月日时分秒 + 3 位随机数，人眼可读且不重复。"""
        import random

        return "P" + datetime.now().strftime("%Y%m%d%H%M%S") + f"{random.randint(100, 999)}"

    @property
    def duration_text(self):
        """把分钟数格式化成"1 小时 25 分钟"，列表里更好读。"""
        minutes = self.duration_minutes or 0
        if minutes <= 0 and self.exit_time and self.entry_time:
            minutes = int((self.exit_time - self.entry_time).total_seconds() // 60)
        return f"{minutes // 60} 小时 {minutes % 60} 分钟"

    @property
    def status_label(self):
        return self.get_status_display()

    @property
    def is_open(self):
        return self.exit_time is None and self.status == self.STATUS_PARKING


class Anomaly(models.Model):
    """异常台账：无入场记录、重复入场、超时未出场、识别低置信、车位已满。"""

    TYPE_NO_ENTRY = "no_entry"
    TYPE_DUPLICATE_ENTRY = "duplicate_entry"
    TYPE_OVERDUE = "overdue"
    TYPE_LOW_CONFIDENCE = "low_confidence"
    TYPE_LOT_FULL = "lot_full"
    TYPE_CHOICES = [
        (TYPE_NO_ENTRY, "无入场记录"),
        (TYPE_DUPLICATE_ENTRY, "重复入场"),
        (TYPE_OVERDUE, "超时未出场"),
        (TYPE_LOW_CONFIDENCE, "识别低置信"),
        (TYPE_LOT_FULL, "车位已满"),
    ]

    STATUS_PENDING = "pending"
    STATUS_HANDLED = "handled"
    STATUS_CHOICES = [(STATUS_PENDING, "待处理"), (STATUS_HANDLED, "已处理")]

    record = models.ForeignKey(
        ParkingRecord, on_delete=models.SET_NULL, null=True, blank=True, related_name="anomalies", verbose_name="关联记录"
    )
    plate_number = models.CharField("车牌号", max_length=16, blank=True, default="", db_index=True)
    anomaly_type = models.CharField("异常类型", max_length=32, choices=TYPE_CHOICES, db_index=True)
    description = models.CharField("说明", max_length=255, blank=True, default="")
    status = models.CharField("状态", max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    handler = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="handled_anomalies", verbose_name="处理人"
    )
    handled_at = models.DateTimeField("处理时间", null=True, blank=True)
    handle_note = models.CharField("处理说明", max_length=255, blank=True, default="")
    created_at = models.DateTimeField("发生时间", auto_now_add=True)

    class Meta:
        verbose_name = "异常"
        verbose_name_plural = verbose_name
        db_table = "parking_anomaly"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.plate_number} {self.get_anomaly_type_display()}"

    @property
    def type_label(self):
        return self.get_anomaly_type_display()

    @property
    def status_label(self):
        return self.get_status_display()


class OperationLog(models.Model):
    """操作日志：补录、改价、作废、导入等关键操作留痕。"""

    operator = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="operation_logs", verbose_name="操作人"
    )
    action = models.CharField("动作", max_length=64)
    target = models.CharField("对象", max_length=64, blank=True, default="")
    detail = models.TextField("明细", blank=True, default="")
    ip = models.CharField("IP", max_length=45, blank=True, default="")
    created_at = models.DateTimeField("操作时间", auto_now_add=True)

    class Meta:
        verbose_name = "操作日志"
        verbose_name_plural = verbose_name
        db_table = "parking_operation_log"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.operator} {self.action} {self.created_at:%Y-%m-%d %H:%M}"

    @classmethod
    def log(cls, operator, action, target="", detail="", ip=""):
        """统一记录入口，失败也不能影响主业务流程。"""
        try:
            return cls.objects.create(operator=operator, action=action, target=target, detail=detail, ip=ip)
        except Exception:  # pragma: no cover - 日志失败不应该阻断业务
            return None
