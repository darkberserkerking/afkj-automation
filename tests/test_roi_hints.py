# -*- coding: utf-8 -*-
"""v2.4.34 回归：真机表导出的高频稳定模板 ROI 收窄。

准入由 tools/roi_report.py --export-hints 把关：
样本≥50、位置跨度≤0.02、面积≤5%、置信中位≥0.9，仅模板侧自动生效，
OCR 全屏识别承担界面判据不受影响；未命中由 template_match 全屏兜底。
"""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from afk_bot.infra import input as inp            # noqa: E402
from afk_bot.infra import roi_hints               # noqa: E402

FAILED = []
PASSED = [0]


def check(name, cond, extra=''):
    ok = bool(cond)
    if not ok:
        FAILED.append(name)
    else:
        PASSED[0] += 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {extra}", flush=True)


# ── ① 导出结果与坐标换算 ────────────────────────────────────
EXPECTED = ('btn_formation_next.png',
            'btn_workshop_auto_on.png',
            'btn_workshop_x10.png')
check('1a 三个高频稳定模板已导出',
      all(k in roi_hints.TPL_ROI for k in EXPECTED),
      str(sorted(roi_hints.TPL_ROI)))
check('1b 仅导出模板侧（无 OCR 判据词）',
      all(k.endswith('.png') for k in roi_hints.TPL_ROI))
for name, roi in roi_hints.TPL_ROI.items():
    x0, y0, x1, y1 = roi
    check(f'1c {name} ROI 合法且够小',
          0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
          and (x1 - x0) * (y1 - y0) <= 0.05, str(roi))

r = roi_hints.get_tpl_roi('btn_workshop_auto_on.png', 483, 222, 1280, 1024)
x0, y0, x1, y1 = roi_hints.TPL_ROI['btn_workshop_auto_on.png']
check('2a 比例 ROI 正确换算为屏幕绝对 (x,y,w,h)',
      r == (int(483 + x0 * 1280), int(222 + y0 * 1024),
            int((x1 - x0) * 1280), int((y1 - y0) * 1024)), str(r))
check('2b 未知模板返回 None（走全屏）',
      roi_hints.get_tpl_roi('unknown_btn.png', 0, 0, 1280, 1024) is None)
check('2c 带路径的模板名也能命中',
      roi_hints.get_tpl_roi('C:/tpl/btn_formation_next.png', 0, 0, 1280, 1024)
      is not None)

# ── ② template_match 在 region=None 时自动使用 hints ───────
captured = []


class _StubScreen:
    def snap(self):
        from PIL import Image
        # 客户区黑图：足够走到 region 裁剪，随后即可捕获 hints 调用
        return (Image.new('RGB', (1280, 1024)),
                483, 222, 1280, 1024)


_orig = roi_hints.get_tpl_roi


def _spy(*a, **kw):
    captured.append(a)
    return _orig(*a, **kw)


roi_hints.get_tpl_roi = _spy
ctrl = inp.InputController(coord_system=None, screen_capture=_StubScreen(),
                           log_callback=lambda *a: None)
try:
    ctrl.template_match('btn_workshop_auto_on.png', threshold=0.8,
                        silent=True, scale_range=(1.0, 1.0, 0.1))
finally:
    roi_hints.get_tpl_roi = _orig
check('3a template_match 查询了 roi_hints',
      len(captured) == 1
      and os.path.basename(captured[0][0]) == 'btn_workshop_auto_on.png',
      str(captured))
check('3b 传入客户区原点与窗口尺寸',
      len(captured) == 1 and captured[0][1:] == (483, 222, 1280, 1024),
      str(captured))

print('\n' + '=' * 56)
if FAILED:
    print(f'❌ 失败 {len(FAILED)} 项：')
    for n in FAILED:
        print('   -', n)
    sys.exit(1)
print(f'✅ 全部通过（{PASSED[0]}/{PASSED[0]}）')
