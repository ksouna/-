"""
车牌识别模块

封装 hyperlpr3（ONNX 预训练模型，CPU 推理，不做任何训练）。
视图层只调用 recognize()，不关心底层用的是哪个模型。

使用前提：本机用户目录下已有模型权重（首次导入会自动下载到 ~/.hyperlpr3/20230229/onnx）。
断网也能用，因为权重已经在本地；如果环境里没有 hyperlpr3，会返回 ok=False，
前端会提示"识别不可用"，可以走人工录入车牌完成业务。
"""

import io
import threading
import time

from django.conf import settings

# 单例缓存：模型加载比较慢（几百毫秒到几秒），只初始化一次
_catcher = None
_init_error = None
_lock = threading.Lock()


def _load_catcher():
    """懒加载 hyperlpr3，返回 (catcher, error)。"""
    global _catcher, _init_error
    if _catcher is not None:
        return _catcher, None
    if _init_error is not None:
        return None, _init_error
    with _lock:
        if _catcher is not None:
            return _catcher, None
        if _init_error is not None:
            return None, _init_error
        try:
            from hyperlpr3 import LicensePlateCatcher  # noqa: WPS433  (延迟导入，避免启动就加载模型)

            _catcher = LicensePlateCatcher()
            return _catcher, None
        except Exception as exc:  # 依赖缺失、模型下载失败等
            _init_error = f"{type(exc).__name__}: {exc}"
            return None, _init_error


def engine_status():
    """返回引擎状态，供接口/页面显示（避免用户以为是代码坏了）。"""
    catcher, error = _load_catcher()
    return {
        "available": catcher is not None,
        "engine": "hyperlpr3 (ONNX CPU)" if catcher is not None else "不可用",
        "error": error or "",
        "threshold": settings.PLATE_RECOGNIZE_THRESHOLD,
    }


def _decode_image(image):
    """把 bytes / 文件对象 / 路径统一转成 OpenCV 的 BGR 图像。"""
    import cv2
    import numpy as np

    if isinstance(image, (bytes, bytearray)):
        array = np.frombuffer(image, dtype=np.uint8)
        frame = cv2.imdecode(array, cv2.IMREAD_COLOR)
    elif hasattr(image, "read"):
        data = image.read()
        array = np.frombuffer(data, dtype=np.uint8)
        frame = cv2.imdecode(array, cv2.IMREAD_COLOR)
    elif isinstance(image, str):
        frame = cv2.imread(image)
    else:
        frame = image  # 已经是 numpy 数组
    return frame


def recognize(image):
    """
    识别一张车头照片中的车牌。

    返回字典：
        ok           是否识别成功
        plate        车牌号（失败为 ""）
        confidence   识别置信度 0~1
        box          车牌框 [x1, y1, x2, y2]
        plate_type   车牌类型编号（hyperlpr3 定义，仅展示用）
        elapsed_ms   识别耗时（毫秒）
        engine       识别引擎名称
        error        失败原因
    """
    started = time.perf_counter()
    result = {
        "ok": False,
        "plate": "",
        "confidence": 0.0,
        "box": None,
        "plate_type": None,
        "elapsed_ms": 0,
        "engine": "hyperlpr3 (ONNX CPU)",
        "error": "",
    }

    catcher, error = _load_catcher()
    if catcher is None:
        result["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        result["engine"] = "不可用"
        result["error"] = f"识别引擎不可用：{error}"
        return result

    frame = _decode_image(image)
    if frame is None:
        result["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        result["error"] = "图片读取失败，请重新抓拍"
        return result

    try:
        plates = catcher(frame) or []
    except Exception as exc:
        result["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        result["error"] = f"识别过程出错：{type(exc).__name__}: {exc}"
        return result

    if not plates:
        result["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        result["error"] = "未检测到车牌"
        return result

    # hyperlpr3 返回 [车牌号, 置信度, 类型, [x1,y1,x2,y2]]，取置信度最高的一条
    best = max(plates, key=lambda item: float(item[1]))
    plate_code = str(best[0]).upper().replace(" ", "")
    confidence = round(float(best[1]), 4)
    box = best[3] if len(best) > 3 else None
    if isinstance(box, (list, tuple)):
        box = [int(v) for v in box]

    result.update(
        {
            "ok": True,
            "plate": plate_code,
            "confidence": confidence,
            "box": box,
            "plate_type": best[2] if len(best) > 2 else None,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }
    )
    if confidence < settings.PLATE_RECOGNIZE_THRESHOLD:
        result["error"] = "识别置信度偏低，请人工核对车牌"
    return result


def bytes_from_django_file(uploaded_file):
    """Django UploadedFile -> bytes，方便重复使用（保存图片 + 识别）。"""
    if hasattr(uploaded_file, "seek"):
        uploaded_file.seek(0)
    data = uploaded_file.read()
    if hasattr(uploaded_file, "seek"):
        uploaded_file.seek(0)
    return data
