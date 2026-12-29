# -*- coding: utf-8 -*-
"""真机命中统计导出的高频稳定模板 ROI（勿手改）。

由 tools/roi_report.py --export-hints 生成；数据来源：
`%LOCALAPPDATA%\\AFKJ自动化工具\\hit_stats.jsonl`。
生成时间：2026-12-29 12:53:06
准入：样本≥50、rx/ry 跨度≤0.02、面积≤5%、置信中位≥0.9；
比例化使用，未命中由 input.template_match 全屏兜底。
"""
import os

TPL_ROI = {
    'btn_formation_next.png': (0.622, 0.465, 0.752, 0.607),
    'btn_workshop_auto_on.png': (0.327, 0.798, 0.471, 0.958),
    'btn_workshop_x10.png': (0.529, 0.8, 0.673, 0.96),
}


def get_tpl_roi(name, origin_l, origin_t, win_w, win_h):
    """把比例 ROI 换算成屏幕绝对 (x, y, w, h)；无建议时返回 None。"""
    r = TPL_ROI.get(os.path.basename(str(name)))
    if not r or not win_w or not win_h:
        return None
    x0, y0, x1, y1 = r
    return (int(origin_l + x0 * win_w), int(origin_t + y0 * win_h),
            int((x1 - x0) * win_w), int((y1 - y0) * win_h))
