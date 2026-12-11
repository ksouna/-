"""
视图层：页面 + Ajax 接口

约定：
    - 所有接口返回 {"status": bool, "data": ..., "error": ...}
    - 表单校验失败额外返回 {"errors": {"字段": ["消息"]}}
    - 业务错误一律 HTTP 200 + status=false，不抛 500
"""

import io
import random
from datetime import date, datetime, timedelta
from functools import wraps

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from PIL import Image, ImageDraw, ImageFont

from django.conf import settings

from parking import services
from parking.forms import MonthlyCardForm, VehicleForm
from parking.helpers import api_fail, api_ok, excel_response, form_errors, paginate, request_params
from parking.models import (
    Anomaly,
    BillingRule,
    MonthlyCard,
    OperationLog,
    ParkingLot,
    ParkingRecord,
    UserProfile,
    Vehicle,
    is_valid_plate,
    normalize_plate,
)
from parking.utils import plate as plate_utils


# --------------------------------------------------------------------------------------
# 权限辅助
# --------------------------------------------------------------------------------------
def is_admin_user(user):
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    profile = getattr(user, "profile", None)
    return bool(profile and profile.role == UserProfile.ROLE_ADMIN)


def admin_required(view_func):
    """管理员接口装饰器：非管理员返回统一 JSON，不跳转（Ajax 友好）。"""

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return api_fail("登录已失效，请重新登录", code="unauthorized")
        if not is_admin_user(request.user):
            return api_fail("只有管理员可以执行该操作", code="forbidden")
        return view_func(request, *args, **kwargs)

    return wrapper


def client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "")


# --------------------------------------------------------------------------------------
# 登录 / 验证码
# --------------------------------------------------------------------------------------
CAPTCHA_CHARS = "ABCDEFGHJKLMNPQRSTUVWXY3456789"


def captcha_view(request):
    """生成 4 位图片验证码，验证码明文存在 session，点击可刷新。"""
    code = "".join(random.choices(CAPTCHA_CHARS, k=4))
    request.session["captcha_code"] = code
    request.session["captcha_at"] = timezone.now().timestamp()

    width, height = 120, 44
    image = Image.new("RGB", (width, height), "#f2f5f9")
    draw = ImageDraw.Draw(image)
    # 干扰线
    for _ in range(6):
        draw.line(
            [
                (random.randint(0, width), random.randint(0, height)),
                (random.randint(0, width), random.randint(0, height)),
            ],
            fill=(random.randint(120, 200), random.randint(120, 200), random.randint(120, 200)),
            width=1,
        )
    try:
        font = ImageFont.truetype("arial.ttf", 30)
    except Exception:
        font = ImageFont.load_default()
    for index, char in enumerate(code):
        draw.text(
            (12 + index * 26, random.randint(3, 9)),
            char,
            font=font,
            fill=(random.randint(15, 80), random.randint(60, 130), random.randint(120, 190)),
        )
    # 干扰点
    for _ in range(80):
        draw.point((random.randint(0, width), random.randint(0, height)), fill=(150, 170, 200))

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    response = HttpResponse(buffer.getvalue(), content_type="image/png")
    response["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return response


def login_view(request):
    """用户名 + 密码 + 图片验证码登录。"""
    if request.user.is_authenticated:
        return redirect("parking:dashboard")

    next_url = request.GET.get("next") or request.POST.get("next") or reverse("parking:dashboard")
    if not next_url.startswith("/"):
        next_url = reverse("parking:dashboard")

    errors = {}
    username = ""

    if request.method == "POST":
        username = (request.POST.get("username") or "").strip()
        password = request.POST.get("password") or ""
        captcha = (request.POST.get("captcha") or "").strip().upper()
        expected = (request.session.get("captcha_code") or "").upper()

        if not username:
            errors["username"] = "请输入用户名"
        if not password:
            errors["password"] = "请输入密码"
        if not captcha:
            errors["captcha"] = "请输入验证码"
        elif captcha != expected:
            errors["captcha"] = "验证码错误，请重新输入"

        if not errors:
            user = authenticate(request, username=username, password=password)
            if user is None:
                errors["username"] = "用户名或密码错误"
            elif not user.is_active:
                errors["username"] = "该账号已被禁用"
            else:
                login(request, user)
                # 登录后清掉验证码，防止重复使用
                request.session.pop("captcha_code", None)
                if not getattr(user, "profile", None):
                    UserProfile.objects.create(
                        user=user,
                        role=UserProfile.ROLE_ADMIN if user.is_superuser else UserProfile.ROLE_CASHIER,
                    )
                OperationLog.log(user, "登录系统", user.username, f"IP: {client_ip(request)}", client_ip(request))
                return redirect(next_url)

    return render(
        request,
        "parking/login.html",
        {"errors": errors, "username": username, "next": next_url},
    )


def logout_view(request):
    if request.user.is_authenticated:
        OperationLog.log(request.user, "退出登录", request.user.username, "", client_ip(request))
    logout(request)
    return redirect("parking:login")


# --------------------------------------------------------------------------------------
# 页面
# --------------------------------------------------------------------------------------
@login_required
def dashboard_page(request):
    return render(request, "parking/dashboard.html", {"page": "dashboard"})


@login_required
def vehicles_page(request):
    return render(
        request,
        "parking/vehicles.html",
        {"page": "vehicles", "car_types": Vehicle.CAR_TYPES, "status_choices": Vehicle.STATUS_CHOICES},
    )


@login_required
def monthly_cards_page(request):
    return render(
        request,
        "parking/monthly_cards.html",
        {
            "page": "cards",
            "vehicles": Vehicle.objects.filter(status=Vehicle.STATUS_ACTIVE).order_by("plate_number"),
            "status_choices": MonthlyCard.STATUS_CHOICES,
        },
    )


@login_required
def entry_page(request):
    return render(
        request,
        "parking/entry.html",
        {
            "page": "entry",
            "vehicles": Vehicle.objects.order_by("plate_number")[:50],
            "threshold": settings.PLATE_RECOGNIZE_THRESHOLD,
            "idempotent": settings.ENTRY_IDEMPOTENT_SECONDS,
        },
    )


@login_required
def exit_page(request):
    return render(
        request,
        "parking/exit.html",
        {
            "page": "exit",
            "threshold": settings.PLATE_RECOGNIZE_THRESHOLD,
            "rule": BillingRule.get_active(),
        },
    )


@login_required
def records_page(request):
    return render(
        request,
        "parking/records.html",
        {"page": "records", "status_choices": ParkingRecord.STATUS_CHOICES},
    )


@login_required
def anomalies_page(request):
    services.scan_overdue()
    return render(
        request,
        "parking/anomalies.html",
        {"page": "anomalies", "type_choices": Anomaly.TYPE_CHOICES, "status_choices": Anomaly.STATUS_CHOICES},
    )


@login_required
def logs_page(request):
    if not is_admin_user(request.user):
        return redirect("parking:dashboard")
    return render(request, "parking/logs.html", {"page": "logs"})


@login_required
def settings_page(request):
    """车位与计费规则配置（管理员）。"""
    if not is_admin_user(request.user):
        return redirect("parking:dashboard")
    return render(
        request,
        "parking/settings.html",
        {"page": "settings", "rule": BillingRule.get_active(), "lot": ParkingLot.get_default()},
    )


# --------------------------------------------------------------------------------------
# 车辆档案 API
# --------------------------------------------------------------------------------------
def _vehicle_to_dict(vehicle):
    return {
        "id": vehicle.id,
        "plate_number": vehicle.plate_number,
        "owner_name": vehicle.owner_name,
        "phone": vehicle.phone,
        "car_type": vehicle.car_type,
        "car_type_label": vehicle.car_type_label,
        "status": vehicle.status,
        "status_label": vehicle.get_status_display(),
        "photo": services.media_url(vehicle.photo),
        "remark": vehicle.remark,
        "has_card": vehicle.has_active_card,
        "created_at": vehicle.created_at.strftime("%Y-%m-%d %H:%M"),
    }


@login_required
def api_vehicle_list(request):
    keyword = (request.GET.get("q") or "").strip()
    queryset = Vehicle.objects.all()
    if keyword:
        queryset = queryset.filter(
            Q(plate_number__icontains=keyword)
            | Q(owner_name__icontains=keyword)
            | Q(phone__icontains=keyword)
        )
    return api_ok(paginate(queryset, request, _vehicle_to_dict))


@login_required
def api_vehicle_save(request):
    if request.method != "POST":
        return api_fail("请求方式不正确")
    pk = request.POST.get("id")
    instance = get_object_or_404(Vehicle, pk=pk) if pk else None

    form = VehicleForm(request.POST, request.FILES, instance=instance)
    if not form.is_valid():
        return api_fail("请检查表单填写", errors=form_errors(form))

    vehicle = form.save()
    OperationLog.log(
        request.user,
        "新增车辆" if instance is None else "编辑车辆",
        vehicle.plate_number,
        f"车主：{vehicle.owner_name}，手机：{vehicle.phone}",
        client_ip(request),
    )
    return api_ok(_vehicle_to_dict(vehicle), "保存成功")


@login_required
def api_vehicle_delete(request, pk):
    if request.method != "POST":
        return api_fail("请求方式不正确")
    vehicle = get_object_or_404(Vehicle, pk=pk)
    plate = vehicle.plate_number
    open_record = services.find_open_record(plate)
    if open_record:
        return api_fail(f"车辆 {plate} 当前在场，不能删除档案")
    vehicle.delete()
    OperationLog.log(request.user, "删除车辆", plate, "", client_ip(request))
    return api_ok({"id": pk}, f"车辆 {plate} 已删除")


# --------------------------------------------------------------------------------------
# 月卡 API
# --------------------------------------------------------------------------------------
def _card_to_dict(card):
    return {
        "id": card.id,
        "vehicle_id": card.vehicle_id,
        "plate_number": card.plate_number,
        "owner_name": card.vehicle.owner_name if card.vehicle else "",
        "start_date": card.start_date.strftime("%Y-%m-%d"),
        "end_date": card.end_date.strftime("%Y-%m-%d"),
        "amount": float(card.amount),
        "status": card.status,
        "status_label": card.status_label,
        "is_valid": card.is_valid_now,
        "days_left": card.days_left,
        "remark": card.remark,
        "created_at": card.created_at.strftime("%Y-%m-%d %H:%M"),
    }


@login_required
def api_card_list(request):
    keyword = (request.GET.get("q") or "").strip()
    status = request.GET.get("status") or ""
    queryset = MonthlyCard.objects.select_related("vehicle").all()
    if keyword:
        queryset = queryset.filter(Q(plate_number__icontains=keyword) | Q(vehicle__owner_name__icontains=keyword))
    if status:
        queryset = queryset.filter(status=status)
    return api_ok(paginate(queryset, request, _card_to_dict))


@login_required
def api_card_save(request):
    if request.method != "POST":
        return api_fail("请求方式不正确")
    pk = request.POST.get("id")
    instance = get_object_or_404(MonthlyCard, pk=pk) if pk else None

    form = MonthlyCardForm(request.POST, instance=instance)
    if not form.is_valid():
        return api_fail("请检查表单填写", errors=form_errors(form))

    card = form.save(commit=False)
    card.plate_number = card.vehicle.plate_number
    card.operator = request.user
    card.save()
    OperationLog.log(
        request.user,
        "编辑月卡" if instance else "新增月卡",
        card.plate_number,
        f"{card.start_date}~{card.end_date}，{card.amount} 元",
        client_ip(request),
    )
    return api_ok(_card_to_dict(card), "保存成功")


@login_required
def api_card_delete(request, pk):
    if request.method != "POST":
        return api_fail("请求方式不正确")
    card = get_object_or_404(MonthlyCard, pk=pk)
    plate = card.plate_number
    card.delete()
    OperationLog.log(request.user, "删除月卡", plate, f"{card.start_date}~{card.end_date}", client_ip(request))
    return api_ok({"id": pk}, "月卡已删除")


@login_required
def api_card_import(request):
    """Excel 批量导入月卡：已存在有效月卡的车辆跳过并统计。"""
    if request.method != "POST":
        return api_fail("请求方式不正确")
    uploaded = request.FILES.get("file")
    if not uploaded:
        return api_fail("请选择要导入的 Excel 文件（.xlsx）")
    if not uploaded.name.lower().endswith(".xlsx"):
        return api_fail("只支持 .xlsx 格式", errors={"file": ["请上传 .xlsx 文件"]})

    try:
        workbook = load_workbook(uploaded, data_only=True)
    except Exception as exc:
        return api_fail(f"文件解析失败：{exc}")

    sheet = workbook.active
    today = timezone.now().date()
    imported, skipped, failed = 0, 0, []
    created_vehicles = 0

    def parse_date(value):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
                try:
                    return datetime.strptime(value.strip(), fmt).date()
                except ValueError:
                    continue
        return None

    # 第一行是表头，从第二行开始读
    for row_index, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
        if not row or all(cell in (None, "") for cell in row):
            continue
        plate = normalize_plate(row[0] if len(row) > 0 else "")
        start_date = parse_date(row[1] if len(row) > 1 else None)
        end_date = parse_date(row[2] if len(row) > 2 else None)
        amount = row[3] if len(row) > 3 else 0
        remark = str(row[4]) if len(row) > 4 and row[4] else ""

        if not is_valid_plate(plate):
            failed.append(f"第 {row_index} 行：车牌“{row[0] if row else ''}”格式不正确")
            continue
        if not start_date or not end_date:
            failed.append(f"第 {row_index} 行：生效/到期日期无法识别（格式 2026-01-01）")
            continue
        if end_date < start_date:
            failed.append(f"第 {row_index} 行：到期日期早于生效日期")
            continue

        try:
            amount_value = round(float(amount or 0), 2)
        except (TypeError, ValueError):
            failed.append(f"第 {row_index} 行：金额“{amount}”不是数字")
            continue

        vehicle = Vehicle.objects.filter(plate_number=plate).first()
        if vehicle is None:
            vehicle = Vehicle.objects.create(
                plate_number=plate,
                owner_name="批量导入",
                phone="",
                car_type="car",
                remark="月卡导入时自动创建",
            )
            created_vehicles += 1

        exists = MonthlyCard.objects.filter(
            vehicle=vehicle, status=MonthlyCard.STATUS_ACTIVE, end_date__gte=today, start_date__lte=end_date
        ).exists()
        if exists:
            skipped += 1
            continue

        MonthlyCard.objects.create(
            vehicle=vehicle,
            plate_number=plate,
            start_date=start_date,
            end_date=end_date,
            amount=amount_value,
            status=MonthlyCard.STATUS_ACTIVE,
            remark=remark,
            operator=request.user,
        )
        imported += 1

    OperationLog.log(
        request.user,
        "Excel 导入月卡",
        uploaded.name,
        f"成功 {imported}，跳过 {skipped}，失败 {len(failed)}，新建车辆 {created_vehicles}",
        client_ip(request),
    )
    return api_ok(
        {
            "imported": imported,
            "skipped": skipped,
            "failed": failed,
            "created_vehicles": created_vehicles,
            "total": imported + skipped + len(failed),
        },
        f"导入完成：成功 {imported} 条，跳过 {skipped} 条，失败 {len(failed)} 条",
    )


def build_monthly_card_template():
    """生成月卡导入模板（前端点“下载模板”）。"""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "月卡导入"
    sheet.append(["车牌号", "生效日期", "到期日期", "金额(元)", "备注"])
    sheet.append(["京A12345", "2026-01-01", "2026-12-31", 1200, "示例数据，可删除"])
    for column, width in zip("ABCDE", [16, 16, 16, 12, 26]):
        sheet.column_dimensions[column].width = width
    return excel_response(workbook, "月卡导入模板.xlsx")


# --------------------------------------------------------------------------------------
# 进场 / 出场 API
# --------------------------------------------------------------------------------------
MAX_UPLOAD_SIZE = 8 * 1024 * 1024


def _prepare_image(request):
    """
    读取上传图片并保存，返回 (image_path, image_url, error_response)。
    """
    uploaded = request.FILES.get("image")
    if not uploaded:
        return "", "", None
    if uploaded.size > MAX_UPLOAD_SIZE:
        return "", "", api_fail("图片不能超过 8MB")
    path = services.save_upload(uploaded, request.POST.get("subdir") or "captures")
    return path, services.media_url(path), None


def _recognize(request, image_path):
    """识别上传的图片；没有图片就返回空结果。"""
    uploaded = request.FILES.get("image")
    if not uploaded:
        return {}
    uploaded.seek(0)
    data = plate_utils.bytes_from_django_file(uploaded)
    return plate_utils.recognize(data)


@login_required
def api_entry(request):
    """
    入场识别接口。
        参数：image（抓拍图）/ plate（人工确认的车牌，可选）
        返回：车牌、置信度、车牌框、耗时、抓拍图 URL、记录信息
    """
    if request.method != "POST":
        return api_fail("请求方式不正确")

    uploaded = request.FILES.get("image")
    manual_plate = normalize_plate(request.POST.get("plate") or "")
    if not uploaded and not manual_plate:
        return api_fail("请先抓拍/上传图片，或手工输入车牌")

    image_path, image_url, error = _prepare_image(request)
    if error:
        return error

    reco = _recognize(request, image_path)
    payload = {
        "image_url": image_url,
        "plate": manual_plate or reco.get("plate", ""),
        "confidence": reco.get("confidence", 0),
        "box": reco.get("box"),
        "elapsed_ms": reco.get("elapsed_ms", 0),
        "detect_error": reco.get("error", ""),
    }

    # 1) 人工确认车牌：直接以人工车牌为准
    if manual_plate:
        if not is_valid_plate(manual_plate):
            return api_fail("车牌格式不正确", errors={"plate": ["请按 京A12345 的格式填写"]}, data=payload, code="plate_invalid")
        result = services.handle_entry(
            manual_plate,
            reco.get("confidence", 0),
            image_path,
            request.user,
            source=ParkingRecord.SOURCE_MANUAL,
            remark="人工确认车牌",
        )
        payload.update({"record": services.record_to_dict(result["record"]) if result.get("record") else None})
        if not result.get("ok"):
            return api_fail(result["message"], data=payload, code=result.get("code"))
        OperationLog.log(request.user, "车辆入场", manual_plate, "人工确认车牌", client_ip(request))
        return api_ok(payload, result["message"])

    # 2) 识别失败 / 低置信：提示人工确认，同时记录异常
    if not reco.get("ok"):
        return api_fail(
            reco.get("error") or "车牌识别失败，请人工输入车牌",
            data=payload,
            code="recognize_failed",
        )
    detected = normalize_plate(reco.get("plate"))
    if not is_valid_plate(detected):
        return api_fail("识别结果格式异常，请人工确认车牌", data=payload, code="recognize_failed")
    if reco.get("confidence", 0) < settings.PLATE_RECOGNIZE_THRESHOLD:
        services.create_anomaly(
            None,
            detected,
            Anomaly.TYPE_LOW_CONFIDENCE,
            f"入场识别置信度 {reco.get('confidence')}，低于阈值 {settings.PLATE_RECOGNIZE_THRESHOLD}，车牌 {detected}",
        )
        payload["record"] = None
        return api_fail("识别置信度偏低，请人工核对车牌后确认", data=payload, code="low_confidence")

    result = services.handle_entry(
        detected,
        reco.get("confidence", 0),
        image_path,
        request.user,
        source=ParkingRecord.SOURCE_AUTO,
    )
    payload.update({"record": services.record_to_dict(result["record"]) if result.get("record") else None})
    if not result.get("ok"):
        return api_fail(result["message"], data=payload, code=result.get("code"))
    if not result.get("idempotent"):
        OperationLog.log(request.user, "车辆入场", detected, f"置信度 {reco.get('confidence')}", client_ip(request))
    return api_ok(payload, result["message"])


@login_required
def api_exit(request):
    """出场识别接口：识别 -> 配对入场记录 -> 计费。"""
    if request.method != "POST":
        return api_fail("请求方式不正确")

    uploaded = request.FILES.get("image")
    manual_plate = normalize_plate(request.POST.get("plate") or "")
    if not uploaded and not manual_plate:
        return api_fail("请先抓拍/上传图片，或手工输入车牌")

    image_path, image_url, error = _prepare_image(request)
    if error:
        return error
    reco = _recognize(request, image_path)
    payload = {
        "image_url": image_url,
        "plate": manual_plate or reco.get("plate", ""),
        "confidence": reco.get("confidence", 0),
        "box": reco.get("box"),
        "elapsed_ms": reco.get("elapsed_ms", 0),
        "detect_error": reco.get("error", ""),
    }

    if manual_plate:
        if not is_valid_plate(manual_plate):
            return api_fail("车牌格式不正确", errors={"plate": ["请按 京A12345 的格式填写"]}, data=payload, code="plate_invalid")
        plate = manual_plate
        source = ParkingRecord.SOURCE_MANUAL
    else:
        if not reco.get("ok"):
            return api_fail(reco.get("error") or "车牌识别失败，请人工输入车牌", data=payload, code="recognize_failed")
        plate = normalize_plate(reco.get("plate"))
        if not is_valid_plate(plate):
            return api_fail("识别结果格式异常，请人工确认车牌", data=payload, code="recognize_failed")
        if reco.get("confidence", 0) < settings.PLATE_RECOGNIZE_THRESHOLD:
            services.create_anomaly(
                None,
                plate,
                Anomaly.TYPE_LOW_CONFIDENCE,
                f"出场识别置信度 {reco.get('confidence')}，低于阈值 {settings.PLATE_RECOGNIZE_THRESHOLD}，车牌 {plate}",
            )
            return api_fail("识别置信度偏低，请人工核对车牌后确认", data=payload, code="low_confidence")
        source = ParkingRecord.SOURCE_AUTO

    result = services.handle_exit(
        plate,
        reco.get("confidence", 0),
        image_path,
        request.user,
        source=source,
        remark="人工确认车牌" if manual_plate else "",
    )
    payload["plate"] = plate
    if not result.get("ok"):
        # no_entry 时前端会弹出"补录入场时间"对话框
        return api_fail(result["message"], data=payload, code=result.get("code"))

    record = result["record"]
    payload.update(
        {
            "record": services.record_to_dict(record),
            "billing": result.get("billing"),
            "amount": float(record.amount),
            "duration_text": record.duration_text,
            "status_label": record.status_label,
            "billing_detail": record.billing_detail,
        }
    )
    OperationLog.log(
        request.user,
        "车辆出场",
        plate,
        f"时长 {record.duration_text}，金额 {record.amount} 元",
        client_ip(request),
    )
    return api_ok(payload, result["message"])


@login_required
def api_exit_settle(request):
    """无入场记录 / 识别失败时，人工补录入场时间后结算。"""
    if request.method != "POST":
        return api_fail("请求方式不正确")
    params = request_params(request)
    plate = normalize_plate(params.get("plate") or "")
    entry_time_raw = params.get("entry_time") or ""
    exit_time_raw = params.get("exit_time") or ""
    remark = (params.get("remark") or "").strip()

    errors = {}
    if not is_valid_plate(plate):
        errors["plate"] = ["车牌格式不正确"]
    entry_time = None
    if not entry_time_raw:
        errors["entry_time"] = ["请选择入场时间"]
    else:
        try:
            entry_time = datetime.strptime(entry_time_raw.replace("T", " "), "%Y-%m-%d %H:%M")
        except ValueError:
            errors["entry_time"] = ["时间格式应为 2026-01-01 08:30"]
    exit_time = None
    if exit_time_raw:
        try:
            exit_time = datetime.strptime(exit_time_raw.replace("T", " "), "%Y-%m-%d %H:%M")
        except ValueError:
            errors["exit_time"] = ["时间格式应为 2026-01-01 08:30"]
    if errors:
        return api_fail("请检查填写内容", errors=errors)

    now = timezone.now()
    exit_time = exit_time or now
    if entry_time >= exit_time:
        return api_fail("入场时间必须早于出场时间", errors={"entry_time": ["入场时间必须早于出场时间"]})
    if entry_time < now - timedelta(days=30):
        return api_fail("入场时间太久远（超过 30 天），请核对", errors={"entry_time": ["入场时间不能超过 30 天前"]})

    image_path = ""
    uploaded = request.FILES.get("image")
    if uploaded:
        if uploaded.size > MAX_UPLOAD_SIZE:
            return api_fail("图片不能超过 8MB")
        image_path = services.save_upload(uploaded, "captures/exit")

    record = services.settle_manual(
        plate,
        entry_time,
        exit_time,
        request.user,
        image_path=image_path,
        remark=remark or "人工补录结算",
    )
    OperationLog.log(
        request.user,
        "人工补录结算",
        plate,
        f"入场 {entry_time:%Y-%m-%d %H:%M}，出场 {exit_time:%Y-%m-%d %H:%M}，金额 {record.amount} 元",
        client_ip(request),
    )
    return api_ok(
        {
            "record": services.record_to_dict(record),
            "amount": float(record.amount),
            "billing_detail": record.billing_detail,
            "status_label": record.status_label,
            "duration_text": record.duration_text,
        },
        f"已为 {plate} 完成补录结算，应收 {float(record.amount):.2f} 元",
    )


@login_required
def api_engine_status(request):
    """识别引擎状态，前端用来提示"是否可自动识别"。"""
    return api_ok(plate_utils.engine_status())


# --------------------------------------------------------------------------------------
# 停车记录 API / 导出
# --------------------------------------------------------------------------------------
def filter_records(request):
    """记录筛选：车牌、状态、日期区间（按入场时间）。"""
    queryset = ParkingRecord.objects.select_related("vehicle", "entry_operator", "exit_operator").all()
    keyword = (request.GET.get("q") or "").strip()
    status = request.GET.get("status") or ""
    date_from = request.GET.get("date_from") or ""
    date_to = request.GET.get("date_to") or ""
    if keyword:
        queryset = queryset.filter(Q(plate_number__icontains=keyword) | Q(record_no__icontains=keyword))
    if status:
        queryset = queryset.filter(status=status)
    if date_from:
        try:
            queryset = queryset.filter(entry_time__date__gte=datetime.strptime(date_from, "%Y-%m-%d").date())
        except ValueError:
            pass
    if date_to:
        try:
            queryset = queryset.filter(entry_time__date__lte=datetime.strptime(date_to, "%Y-%m-%d").date())
        except ValueError:
            pass
    if request.GET.get("date"):
        # 看板图表联动的快捷参数：/api/records/?date=2026-01-01
        try:
            day = datetime.strptime(request.GET["date"], "%Y-%m-%d").date()
            queryset = queryset.filter(entry_time__date=day)
        except ValueError:
            pass
    return queryset


@login_required
def api_record_list(request):
    queryset = filter_records(request)
    return api_ok(paginate(queryset, request, services.record_to_dict))


@login_required
def records_export(request):
    """按当前筛选条件导出 Excel。"""
    queryset = filter_records(request)[:5000]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "停车记录"
    headers = [
        "记录编号", "车牌号", "车主", "入场时间", "出场时间", "时长(分钟)",
        "状态", "应收金额(元)", "计费明细", "来源", "入场操作员", "出场操作员",
    ]
    sheet.append(headers)
    for record in queryset:
        sheet.append(
            [
                record.record_no,
                record.plate_number,
                record.vehicle.owner_name if record.vehicle else "",
                record.entry_time.strftime("%Y-%m-%d %H:%M") if record.entry_time else "",
                record.exit_time.strftime("%Y-%m-%d %H:%M") if record.exit_time else "",
                record.duration_minutes,
                record.status_label,
                float(record.amount or 0),
                record.billing_detail,
                record.get_source_display(),
                record.entry_operator.username if record.entry_operator else "",
                record.exit_operator.username if record.exit_operator else "",
            ]
        )
    for column, width in zip("ABCDEFGHIJKL", [20, 14, 12, 18, 18, 12, 10, 14, 46, 12, 12, 12]):
        sheet.column_dimensions[column].width = width
    filename = f"停车记录_{timezone.now():%Y%m%d_%H%M%S}.xlsx"
    OperationLog.log(request.user, "导出停车记录", filename, f"共 {queryset.count()} 条", client_ip(request))
    return excel_response(workbook, filename)


# --------------------------------------------------------------------------------------
# 看板 API
# --------------------------------------------------------------------------------------
@login_required
def api_dashboard(request):
    """看板数据：全部来自数据库真实聚合。"""
    services.scan_overdue()
    now = timezone.now()
    today = now.date()
    lot = ParkingLot.get_default()

    entries_today = ParkingRecord.objects.filter(entry_time__date=today).count()
    exits_today = ParkingRecord.objects.filter(exit_time__date=today).count()
    on_site = services.occupied_count()
    income_today = (
        ParkingRecord.objects.filter(exit_time__date=today, status=ParkingRecord.STATUS_PAID).aggregate(
            total=Sum("amount")
        )["total"]
        or 0
    )
    pending_anomalies = Anomaly.objects.filter(status=Anomaly.STATUS_PENDING).count()

    # 近 7 日收入趋势
    trend = []
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        total = (
            ParkingRecord.objects.filter(exit_time__date=day, status=ParkingRecord.STATUS_PAID).aggregate(
                total=Sum("amount")
            )["total"]
            or 0
        )
        trend.append({"date": day.strftime("%m-%d"), "full_date": day.strftime("%Y-%m-%d"), "amount": float(total)})

    # 车型分布
    car_types = list(Vehicle.objects.values("car_type").annotate(count=Count("id")).order_by("-count"))
    type_map = dict(Vehicle.CAR_TYPES)
    car_type_data = [{"name": type_map.get(item["car_type"], item["car_type"]), "value": item["count"]} for item in car_types]

    # 24 小时进场分布（今日）
    hourly = [0] * 24
    for record in ParkingRecord.objects.filter(entry_time__date=today).values("entry_time"):
        hourly[record["entry_time"].hour] += 1

    recent_records = [services.record_to_dict(r) for r in ParkingRecord.objects.select_related("vehicle")[:6]]
    pending_list = [
        {
            "id": item.id,
            "plate_number": item.plate_number,
            "type_label": item.type_label,
            "created_at": item.created_at.strftime("%m-%d %H:%M"),
        }
        for item in Anomaly.objects.filter(status=Anomaly.STATUS_PENDING)[:5]
    ]
    expiring = [
        {"plate_number": card.plate_number, "end_date": card.end_date.strftime("%Y-%m-%d"), "days_left": card.days_left}
        for card in services.monthly_card_reminders(7)
    ]

    return api_ok(
        {
            "metrics": {
                "entries_today": entries_today,
                "exits_today": exits_today,
                "on_site": on_site,
                "total_spaces": lot.total_spaces,
                "occupancy": round(on_site / lot.total_spaces * 100, 1) if lot.total_spaces else 0,
                "income_today": float(income_today),
                "pending_anomalies": pending_anomalies,
            },
            "trend": trend,
            "car_types": car_type_data,
            "hourly": hourly,
            "recent_records": recent_records,
            "pending_anomalies": pending_list,
            "expiring_cards": expiring,
            "lot_name": lot.name,
            "updated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        }
    )


# --------------------------------------------------------------------------------------
# 异常 API
# --------------------------------------------------------------------------------------
def _anomaly_to_dict(item):
    return {
        "id": item.id,
        "plate_number": item.plate_number,
        "type": item.anomaly_type,
        "type_label": item.type_label,
        "description": item.description,
        "status": item.status,
        "status_label": item.status_label,
        "record_no": item.record.record_no if item.record else "",
        "handler": item.handler.username if item.handler else "",
        "handled_at": item.handled_at.strftime("%Y-%m-%d %H:%M") if item.handled_at else "",
        "handle_note": item.handle_note,
        "created_at": item.created_at.strftime("%Y-%m-%d %H:%M"),
    }


@login_required
def api_anomaly_list(request):
    services.scan_overdue()
    queryset = Anomaly.objects.select_related("record", "handler").all()
    keyword = (request.GET.get("q") or "").strip()
    anomaly_type = request.GET.get("type") or ""
    status = request.GET.get("status") or ""
    if keyword:
        queryset = queryset.filter(Q(plate_number__icontains=keyword) | Q(description__icontains=keyword))
    if anomaly_type:
        queryset = queryset.filter(anomaly_type=anomaly_type)
    if status:
        queryset = queryset.filter(status=status)
    return api_ok(
        {
            **paginate(queryset, request, _anomaly_to_dict, page_size=10),
            "pending_total": Anomaly.objects.filter(status=Anomaly.STATUS_PENDING).count(),
        }
    )


@login_required
def api_anomaly_handle(request, pk):
    if request.method != "POST":
        return api_fail("请求方式不正确")
    anomaly = get_object_or_404(Anomaly, pk=pk)
    if anomaly.status == Anomaly.STATUS_HANDLED:
        return api_fail("该异常已经处理过了")
    note = (request_params(request).get("note") or "").strip()
    anomaly.status = Anomaly.STATUS_HANDLED
    anomaly.handler = request.user
    anomaly.handled_at = timezone.now()
    anomaly.handle_note = note
    anomaly.save()
    OperationLog.log(request.user, "处理异常", anomaly.plate_number, f"{anomaly.type_label}：{note}", client_ip(request))
    return api_ok(_anomaly_to_dict(anomaly), "异常已标记处理")


# --------------------------------------------------------------------------------------
# 计费规则 / 车场设置 API（管理员）
# --------------------------------------------------------------------------------------
@admin_required
def api_rule_update(request):
    if request.method != "POST":
        return api_fail("请求方式不正确")
    params = request_params(request)
    rule = BillingRule.get_active()
    errors = {}

    def read_int(name, label, minimum=0, maximum=100000):
        raw = params.get(name)
        try:
            value = int(raw)
        except (TypeError, ValueError):
            errors[name] = [f"{label}必须是整数"]
            return None
        if value < minimum or value > maximum:
            errors[name] = [f"{label}需在 {minimum}~{maximum} 之间"]
            return None
        return value

    free_minutes = read_int("free_minutes", "免费时长", 0, 1440)
    unit_minutes = read_int("unit_minutes", "计费单位", 1, 1440)
    first_period_minutes = read_int("first_period_minutes", "首段时长", 1, 1440)
    try:
        first_amount = float(params.get("first_amount"))
        hourly_amount = float(params.get("hourly_amount"))
        daily_cap = float(params.get("daily_cap"))
    except (TypeError, ValueError):
        return api_fail("金额必须填写数字", errors={"first_amount": ["请填写数字"]})
    if first_amount < 0 or hourly_amount < 0 or daily_cap < 0:
        return api_fail("金额不能为负数")
    if errors:
        return api_fail("请检查填写内容", errors=errors)

    rule.free_minutes = free_minutes
    rule.unit_minutes = unit_minutes
    rule.first_period_minutes = first_period_minutes
    rule.first_amount = first_amount
    rule.hourly_amount = hourly_amount
    rule.daily_cap = daily_cap
    rule.save()
    OperationLog.log(
        request.user,
        "修改计费规则",
        rule.name,
        f"免费{free_minutes}分钟，首{first_period_minutes}分钟{first_amount}元，"
        f"之后{hourly_amount}元/小时，日封顶{daily_cap}元",
        client_ip(request),
    )
    return api_ok(
        {
            "free_minutes": rule.free_minutes,
            "unit_minutes": rule.unit_minutes,
            "first_period_minutes": rule.first_period_minutes,
            "first_amount": float(rule.first_amount),
            "hourly_amount": float(rule.hourly_amount),
            "daily_cap": float(rule.daily_cap),
        },
        "计费规则已保存",
    )


@admin_required
def api_lot_update(request):
    if request.method != "POST":
        return api_fail("请求方式不正确")
    params = request_params(request)
    lot = ParkingLot.get_default()
    try:
        total_spaces = int(params.get("total_spaces"))
    except (TypeError, ValueError):
        return api_fail("总车位数必须是整数", errors={"total_spaces": ["请填写整数"]})
    if total_spaces < 1 or total_spaces > 10000:
        return api_fail("总车位数需在 1~10000 之间", errors={"total_spaces": ["范围 1~10000"]})
    occupied = services.occupied_count()
    if total_spaces < occupied:
        return api_fail(f"当前在场 {occupied} 辆，总车位数不能小于在场车辆数", errors={"total_spaces": ["数值过小"]})

    lot.total_spaces = total_spaces
    lot.name = (params.get("name") or lot.name).strip()[:64]
    lot.address = (params.get("address") or "").strip()[:128]
    lot.save()
    OperationLog.log(request.user, "修改车场设置", lot.name, f"总车位 {total_spaces}", client_ip(request))
    return api_ok({"name": lot.name, "total_spaces": lot.total_spaces, "address": lot.address}, "车场设置已保存")


# --------------------------------------------------------------------------------------
# 操作日志 API
# --------------------------------------------------------------------------------------
@login_required
def api_log_list(request):
    if not is_admin_user(request.user):
        return api_fail("只有管理员可以查看操作日志")
    queryset = OperationLog.objects.select_related("operator").all()
    keyword = (request.GET.get("q") or "").strip()
    if keyword:
        queryset = queryset.filter(
            Q(action__icontains=keyword) | Q(target__icontains=keyword) | Q(operator__username__icontains=keyword)
        )

    def serialize(item):
        return {
            "id": item.id,
            "operator": item.operator.username if item.operator else "系统",
            "action": item.action,
            "target": item.target,
            "detail": item.detail,
            "ip": item.ip,
            "created_at": item.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        }

    return api_ok(paginate(queryset, request, serialize, page_size=15))
