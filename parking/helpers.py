"""接口公共辅助函数：统一响应格式、分页、表单错误、Excel 下载。"""

import json

from django.core.paginator import Paginator
from django.http import HttpResponse, JsonResponse


def api_ok(data=None, message="操作成功"):
    """成功响应：{"status": true, "data": ..., "error": null}"""
    return JsonResponse({"status": True, "data": data, "error": None, "message": message})


def api_fail(error, errors=None, data=None, code=None):
    """业务失败：HTTP 200 + status=false（需求要求前端不能拿到 500）。"""
    return JsonResponse(
        {
            "status": False,
            "data": data,
            "error": error,
            "errors": errors or {},
            "code": code or "",
        }
    )


def request_params(request):
    """同时兼容表单提交和 JSON 提交。"""
    if request.content_type and "application/json" in request.content_type:
        try:
            return json.loads(request.body.decode("utf-8") or "{}")
        except Exception:
            return {}
    return request.POST


def form_errors(form):
    """把 Django 表单错误整理成 {"字段": ["消息"]}。"""
    return {field: [str(msg) for msg in msgs] for field, msgs in form.errors.items()}


def paginate(queryset, request, serializer, page_size=10):
    """分页并序列化，返回前端表格需要的结构。"""
    try:
        page_number = int(request.GET.get("page", 1))
    except (TypeError, ValueError):
        page_number = 1
    try:
        page_size = int(request.GET.get("page_size", page_size))
    except (TypeError, ValueError):
        page_size = 10
    page_size = max(1, min(page_size, 100))

    paginator = Paginator(queryset, page_size)
    page = paginator.get_page(page_number)
    return {
        "list": [serializer(obj) for obj in page.object_list],
        "total": paginator.count,
        "page": page.number,
        "pages": paginator.num_pages,
        "page_size": page_size,
        "has_next": page.has_next(),
        "has_prev": page.has_previous(),
    }


def excel_response(workbook, filename):
    """把 openpyxl 工作簿直接返回给浏览器下载。"""
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    # 中文文件名用 filename*=UTF-8'' 编码，避免乱码
    response["Content-Disposition"] = f"attachment; filename*=UTF-8''{filename}"
    workbook.save(response)
    return response
