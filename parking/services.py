"""
业务服务层：进场、出场、补录、超时扫描等核心逻辑。

视图只负责取参数、做权限判断和返回 JSON，真正的规则都在这里，
方便单元测试，也避免视图里写死计费/容量判断。
"""

import os
import uuid
from datetime import datetime, timedelta

from django.conf import settings
from django.core.files.storage import default_storage
from django.utils import timezone

from parking.models import Anomaly, BillingRule, MonthlyCard, ParkingLot, ParkingRecord, Vehicle
from parking.utils.billing import calculate_fee


def save_upload(uploaded_file, subdir):
    """
    保存上传的抓拍/照片，返回相对 MEDIA_ROOT 的路径（给 ImageField 用）。
    文件名用 uuid，避免中文名和重名问题。
    """
    ext = os.path.splitext(uploaded_file.name or "")[1].lower() or ".jpg"
    if ext not in (".jpg", ".jpeg", ".png", ".bmp", ".webp"):
        ext = ".jpg"
    relative = f"{subdir}/{datetime.now():%Y%m%d}/{uuid.uuid4().hex}{ext}"
    return default_storage.save(relative, uploaded_file)


def media_url(path):
    """ImageField 路径 -> 可访问 URL（没有图片返回空字符串）。"""
    if not path:
        return ""
    try:
        return default_storage.url(str(path))
    except Exception:
        return ""


def create_anomaly(record, plate, anomaly_type, description):
    """生成异常；相同记录+类型已有待处理异常时不重复生成。"""
    pending = Anomaly.objects.filter(anomaly_type=anomaly_type, status=Anomaly.STATUS_PENDING)
    if record:
        pending = pending.filter(record=record)
    else:
        pending = pending.filter(plate_number=plate, created_at__gte=timezone.now() - timedelta(minutes=10))
    if pending.exists():
        return pending.first()
    return Anomaly.objects.create(
        record=record, plate_number=plate, anomaly_type=anomaly_type, description=description
    )


def record_to_dict(record):
    """停车记录序列化（列表/接口共用）。"""
    return {
        "id": record.id,
        "record_no": record.record_no,
        "plate_number": record.plate_number,
        "owner_name": record.vehicle.owner_name if record.vehicle else "",
        "status": record.status,
        "status_label": record.status_label,
        "entry_time": record.entry_time.strftime("%Y-%m-%d %H:%M") if record.entry_time else "",
        "exit_time": record.exit_time.strftime("%Y-%m-%d %H:%M") if record.exit_time else "",
        "duration_minutes": record.duration_minutes,
        "duration_text": record.duration_text,
        "amount": float(record.amount or 0),
        "billing_detail": record.billing_detail,
        "source": record.source,
        "source_label": record.get_source_display(),
        "entry_image": media_url(record.entry_image),
        "exit_image": media_url(record.exit_image),
        "entry_confidence": round(record.entry_confidence or 0, 4),
        "exit_confidence": round(record.exit_confidence or 0, 4),
        "entry_operator": record.entry_operator.username if record.entry_operator else "",
        "exit_operator": record.exit_operator.username if record.exit_operator else "",
        "remark": record.remark,
    }


def find_open_record(plate):
    """查找该车牌尚未结束的在场记录。"""
    return (
        ParkingRecord.objects.filter(
            plate_number=plate, exit_time__isnull=True, status=ParkingRecord.STATUS_PARKING
        )
        .order_by("-entry_time")
        .first()
    )


def occupied_count():
    """在场车辆数（等于已占用的车位数）。"""
    return ParkingRecord.objects.filter(
        exit_time__isnull=True, status=ParkingRecord.STATUS_PARKING
    ).count()


def handle_entry(plate, confidence, image_path, operator, source=ParkingRecord.SOURCE_AUTO,
                 entry_time=None, remark=""):
    """
    进场处理：
        1. 已有未结束记录 -> 60 秒内幂等返回 / 超过 60 秒记"重复入场"异常
        2. 车位已满 -> 拒绝入场并记"车位已满"异常
        3. 正常 -> 建一条在场记录
    """
    now = entry_time or timezone.now()
    vehicle = Vehicle.objects.filter(plate_number=plate).first()
    open_record = find_open_record(plate)

    if open_record:
        elapsed = (now - open_record.entry_time).total_seconds()
        if elapsed <= settings.ENTRY_IDEMPOTENT_SECONDS:
            return {
                "ok": True,
                "idempotent": True,
                "record": open_record,
                "message": f"{settings.ENTRY_IDEMPOTENT_SECONDS} 秒内重复请求，已忽略（幂等），"
                           f"该车 {open_record.entry_time:%H:%M} 已在场",
            }
        create_anomaly(
            open_record,
            plate,
            Anomaly.TYPE_DUPLICATE_ENTRY,
            f"车辆 {plate} 进场时已存在未结束记录（{open_record.entry_time:%Y-%m-%d %H:%M} 入场）",
        )
        return {
            "ok": False,
            "code": "duplicate_entry",
            "message": f"该车牌已有在场记录（{open_record.entry_time:%Y-%m-%d %H:%M} 入场），"
                       f"本次不重复建单，已记录“重复入场”异常",
            "record": open_record,
        }

    lot = ParkingLot.get_default()
    occupied = occupied_count()
    if occupied >= lot.total_spaces:
        create_anomaly(
            None,
            plate,
            Anomaly.TYPE_LOT_FULL,
            f"{lot.name} 已满（{occupied}/{lot.total_spaces}），车辆 {plate} 被拒绝入场",
        )
        return {
            "ok": False,
            "code": "lot_full",
            "message": f"车位已满（{occupied}/{lot.total_spaces}），已拒绝入场并记录异常",
        }

    if vehicle and vehicle.status == Vehicle.STATUS_DISABLED:
        return {"ok": False, "code": "vehicle_disabled", "message": f"车辆 {plate} 已停用，禁止入场"}

    record = ParkingRecord.objects.create(
        record_no=ParkingRecord.generate_no(),
        plate_number=plate,
        vehicle=vehicle,
        lot=lot,
        entry_time=now,
        status=ParkingRecord.STATUS_PARKING,
        source=source,
        entry_image=image_path or None,
        entry_confidence=confidence or 0,
        entry_operator=operator,
        remark=remark,
    )
    return {
        "ok": True,
        "record": record,
        "message": f"车辆 {plate} 入场成功，剩余车位 {max(lot.total_spaces - occupied - 1, 0)} 个",
    }


def _apply_billing(record, exit_time, vehicle, operator, image_path, confidence, source, remark=""):
    """结算一条记录：月卡免费 / 按规则计费，然后写回记录。"""
    card = vehicle.active_monthly_card(exit_time) if vehicle else None
    billing_payload = None
    if card:
        amount = 0
        status = ParkingRecord.STATUS_MONTHLY
        detail = (
            f"车辆 {record.plate_number} 持有有效月卡（{card.start_date:%Y-%m-%d} 至 {card.end_date:%Y-%m-%d}），"
            f"有效期内出场免费。"
        )
    else:
        rule = BillingRule.get_active().to_rule_data()
        result = calculate_fee(record.entry_time, exit_time, rule)
        amount = result.amount
        status = ParkingRecord.STATUS_FREE if result.free else ParkingRecord.STATUS_PAID
        detail = result.detail
        billing_payload = result.as_dict()

    duration = max(int((exit_time - record.entry_time).total_seconds() // 60), 0)
    record.exit_time = exit_time
    record.duration_minutes = duration
    record.amount = amount
    record.billing_detail = detail
    record.status = status
    record.source = source if source == ParkingRecord.SOURCE_MANUAL else record.source
    if image_path:
        record.exit_image = image_path
    if confidence:
        record.exit_confidence = confidence
    record.exit_operator = operator
    if remark:
        record.remark = (record.remark + "；" if record.remark else "") + remark
    record.save()
    return billing_payload


def handle_exit(plate, confidence, image_path, operator, source=ParkingRecord.SOURCE_AUTO,
                exit_time=None, manual_entry_time=None, remark=""):
    """
    出场处理：
        1. 没有未结束记录 -> 记"无入场记录"异常，提示人工补录入场时间
        2. 有记录 -> 月卡免费或按规则计费，写回出场信息
    """
    now = exit_time or timezone.now()
    record = find_open_record(plate)
    if record is None:
        create_anomaly(
            None,
            plate,
            Anomaly.TYPE_NO_ENTRY,
            f"车辆 {plate} 出场时未找到入场记录，需人工补录",
        )
        return {
            "ok": False,
            "code": "no_entry",
            "message": "未找到该车牌的入场记录，已记录“无入场记录”异常，请补录入场时间后结算",
        }

    if manual_entry_time:
        if manual_entry_time >= now:
            return {"ok": False, "code": "invalid_entry_time", "message": "补录的入场时间必须早于出场时间"}
        record.entry_time = manual_entry_time

    vehicle = record.vehicle or Vehicle.objects.filter(plate_number=plate).first()
    if vehicle is None:
        vehicle = Vehicle.objects.filter(plate_number=plate).first()
    record.vehicle = vehicle
    billing = _apply_billing(record, now, vehicle, operator, image_path, confidence, source, remark)
    return {
        "ok": True,
        "record": record,
        "billing": billing,
        "message": f"车辆 {plate} 出场成功，停车 {record.duration_text}，"
                   f"应收 {float(record.amount):.2f} 元",
    }


def settle_manual(plate, entry_time, exit_time, operator, image_path=None, confidence=0.0, remark=""):
    """
    人工结算（用于"无入场记录"或识别失败的情况）：
        没有在场记录就人工建一条（标记人工录入），再按规则结清。
    """
    now = timezone.now()
    exit_time = exit_time or now
    record = find_open_record(plate)
    if record is None:
        vehicle = Vehicle.objects.filter(plate_number=plate).first()
        record = ParkingRecord.objects.create(
            record_no=ParkingRecord.generate_no(),
            plate_number=plate,
            vehicle=vehicle,
            lot=ParkingLot.get_default(),
            entry_time=entry_time,
            status=ParkingRecord.STATUS_PARKING,
            source=ParkingRecord.SOURCE_MANUAL,
            entry_confidence=confidence or 0,
            entry_operator=operator,
            remark="人工补录入场时间",
        )
    else:
        record.entry_time = entry_time
        record.source = ParkingRecord.SOURCE_MANUAL
    _apply_billing(
        record,
        exit_time,
        record.vehicle or Vehicle.objects.filter(plate_number=plate).first(),
        operator,
        image_path,
        confidence,
        ParkingRecord.SOURCE_MANUAL,
        remark or "人工补录结算",
    )
    return record


def scan_overdue():
    """扫描在场超过 24 小时仍未出场的车辆，生成"超时未出场"异常。"""
    threshold = timezone.now() - timedelta(hours=settings.OVERDUE_HOURS)
    records = ParkingRecord.objects.filter(
        exit_time__isnull=True, status=ParkingRecord.STATUS_PARKING, entry_time__lt=threshold
    )
    created = 0
    for record in records:
        before = Anomaly.objects.filter(
            record=record, anomaly_type=Anomaly.TYPE_OVERDUE, status=Anomaly.STATUS_PENDING
        ).exists()
        if not before:
            Anomaly.objects.create(
                record=record,
                plate_number=record.plate_number,
                anomaly_type=Anomaly.TYPE_OVERDUE,
                description=f"车辆 {record.plate_number} 已连续停放超过 {settings.OVERDUE_HOURS} 小时，"
                            f"入场时间 {record.entry_time:%Y-%m-%d %H:%M}",
            )
            created += 1
    return created


def monthly_card_reminders(days=7):
    """月卡到期提醒：返回 days 天内到期且仍生效的月卡。"""
    today = timezone.now().date()
    return MonthlyCard.objects.filter(
        status=MonthlyCard.STATUS_ACTIVE, end_date__gte=today, end_date__lte=today + timedelta(days=days)
    ).select_related("vehicle").order_by("end_date")
