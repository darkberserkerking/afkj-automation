# -*- coding: utf-8 -*-
"""坐标归一化：OCR 图像坐标 → 相对比例（v2.4.29）。

统一替代散落各处的 `cy / 1024.0` 硬编码。

分母优先级：
  1. 最近一次截图登记的**客户区真实高度**（`set_viewport()`，由
     ScreenCapture.snap / ocr_screen 调用）
  2. 显式传入的 img_h 参数
  3. 明确配置的基准高度 BASE_H（=1024，与历史行为一致）

合法性：分母必须 > 0 且有限；0 / 负数 / NaN / inf / 缺失一律回退 BASE_H，
因此任何异常输入都不会产生 ZeroDivisionError 或无意义比例。

**兼容性**：在标准 1280x1024 窗口下，`ry(cy) == cy / 1024.0`，
所有原有判据、阈值和测试结果完全不变。

线程局部存储：OCR 可能在后台线程执行，各线程独立登记自己的窗口尺寸。
"""
import math
import threading

# 基准分辨率（明确配置；历史写死的 1024/1280）
BASE_W: float = 1280.0
BASE_H: float = 1024.0

_local = threading.local()


def set_viewport(win_w, win_h) -> None:
    """登记最近一次截图的客户区尺寸（宽、高）。失败静默。"""
    try:
        _local.w = float(win_w)
        _local.h = float(win_h)
    except Exception:
        pass


def get_viewport() -> tuple:
    """返回当前线程登记的客户区尺寸，未登记时返回 (BASE_W, BASE_H)。"""
    try:
        return (_valid(getattr(_local, 'w', None), BASE_W),
                _valid(getattr(_local, 'h', None), BASE_H))
    except Exception:
        return (BASE_W, BASE_H)


def _valid(value, default: float) -> float:
    """只接受有限的正数，其余回退默认值。"""
    try:
        v = float(value)
        if math.isfinite(v) and v > 0:
            return v
    except Exception:
        pass
    return float(default)


def ry(cy, img_h=None) -> float:
    """相对 y = cy / 实际客户区高度（异常回退 1024）。"""
    h = _valid(img_h if img_h is not None
               else getattr(_local, 'h', None), BASE_H)
    try:
        return float(cy) / h
    except Exception:
        return 0.0


def rx(cx, img_w=None) -> float:
    """相对 x = cx / 实际客户区宽度（异常回退 1280）。"""
    w = _valid(img_w if img_w is not None
               else getattr(_local, 'w', None), BASE_W)
    try:
        return float(cx) / w
    except Exception:
        return 0.0
