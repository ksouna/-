"""表单：车辆档案、月卡（ModelForm 自带字段校验，Ajax 提交后返回字段级错误）。"""

import re
from datetime import date

from django import forms

from parking.models import MonthlyCard, Vehicle, is_valid_plate, normalize_plate

PHONE_REGEX = re.compile(r"^1[3-9]\d{9}$")


class VehicleForm(forms.ModelForm):
    """车辆新增/编辑共用表单。"""

    class Meta:
        model = Vehicle
        fields = ["plate_number", "owner_name", "phone", "car_type", "photo", "status", "remark"]
        widgets = {
            "plate_number": forms.TextInput(attrs={"class": "form-control", "placeholder": "如：京A12345"}),
            "owner_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "车主姓名"}),
            "phone": forms.TextInput(attrs={"class": "form-control", "placeholder": "11 位手机号"}),
            "car_type": forms.Select(attrs={"class": "form-select"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "remark": forms.TextInput(attrs={"class": "form-control", "placeholder": "选填"}),
        }

    def clean_plate_number(self):
        plate = normalize_plate(self.cleaned_data.get("plate_number"))
        if not is_valid_plate(plate):
            raise forms.ValidationError("车牌号格式不正确，例如：京A12345 / 粤B12345D")
        # 编辑时排除自己
        exists = Vehicle.objects.filter(plate_number=plate).exclude(pk=self.instance.pk).exists()
        if exists:
            raise forms.ValidationError("该车牌已登记，请勿重复添加")
        return plate

    def clean_owner_name(self):
        name = (self.cleaned_data.get("owner_name") or "").strip()
        if len(name) < 2:
            raise forms.ValidationError("车主姓名至少 2 个字")
        return name

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        if not PHONE_REGEX.match(phone):
            raise forms.ValidationError("请输入正确的 11 位手机号")
        return phone

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        # 没有上传新照片时保留原照片（cleaned_data 里是 False 表示"清除"）
        if photo is False:
            return self.instance.photo
        if photo and photo.size > 4 * 1024 * 1024:
            raise forms.ValidationError("图片不能超过 4MB")
        return photo


class MonthlyCardForm(forms.ModelForm):
    """月卡新增/编辑表单。"""

    class Meta:
        model = MonthlyCard
        fields = ["vehicle", "start_date", "end_date", "amount", "status", "remark"]
        widgets = {
            "vehicle": forms.Select(attrs={"class": "form-select"}),
            # type=date：浏览器自带日期选择控件
            "start_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "end_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "amount": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "remark": forms.TextInput(attrs={"class": "form-control", "placeholder": "选填"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vehicle"].queryset = Vehicle.objects.filter(status=Vehicle.STATUS_ACTIVE).order_by("plate_number")
        self.fields["vehicle"].empty_label = "请选择车辆"

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start_date")
        end = cleaned.get("end_date")
        # 字段级错误：挂到 end_date 上，前端会显示在到期日期输入框下面
        if start and end and end < start:
            self.add_error("end_date", "到期日期不能早于生效日期")
        vehicle = cleaned.get("vehicle")
        if vehicle and start and end:
            conflict = (
                MonthlyCard.objects.filter(
                    vehicle=vehicle,
                    status=MonthlyCard.STATUS_ACTIVE,
                    start_date__lte=end,
                    end_date__gte=start,
                )
                .exclude(pk=self.instance.pk)
                .exists()
            )
            if conflict:
                self.add_error("start_date", "该车辆在所选时间段内已有生效月卡")
        if start and start < date(2000, 1, 1):
            self.add_error("start_date", "生效日期不合法")
        return cleaned

    def save(self, commit=True):
        card = super().save(commit=False)
        card.plate_number = card.vehicle.plate_number
        if commit:
            card.save()
        return card
