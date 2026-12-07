# -*- coding: utf-8 -*-
"""炼金工坊倍数按钮 OCR 兜底回归（v2.4.31）。

真机 2026-12-07 10:41（用户日志）：
    [点击] 「自动」为关闭状态，切换为自动
    [警告] 倍数图标 x10/x5/x1 均未命中，重试     ← 24s 间隔重复，最终手动停止

同一画面的实测证据：
  · 模板三档在**静态截图**上全部命中（0.98+，阈值 0.72）→ 不是模板过期
  · OCR 能读到 `xl`（即 x1，conf 0.840 @758,847），位置与模板命中点
    (759,846) 一致 → 说明模板是在动画/半透明期间掉分

修复：模板三档全失时用 OCR 兜底，并把 OCR 常见的 `l`↔`1` 混读归一化。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tasks.home_task import HomeTask

FAILED, PASSED = [], []


def check(name, cond, extra=''):
    ok = bool(cond)
    (PASSED if ok else FAILED).append(name)
    print(f'[{"PASS" if ok else "FAIL"}] {name}  {extra}', flush=True)


T = HomeTask.__new__(HomeTask)


def it(cy, cx, text, conf=0.85):
    return (cy, cx, text, conf, cx - 30, cx + 30)


# ── ① 文字归一化：OCR 的 l/1 混读 ──────────────────────────
for raw, expect in (('xl', 'x1'), ('x1', 'x1'), ('XL', 'x1'),
                    ('x5', 'x5'), ('x10', 'x10'), ('X 10', 'x10'),
                    ('x l', 'x1'), ('', ''), (None, '')):
    got = T._norm_multiplier_text(raw)
    check(f'1 归一化 {raw!r} → {expect!r}', got == expect, f'got={got!r}')

# ── ② 真机数据：xl 能当 x1 用 ─────────────────────────────
real = [it(846, 517, '自动', 0.99), it(847, 758, 'xl', 0.84)]
pos = T._find_multiplier_by_ocr(real)
check('2a 真机帧「xl(0.84)」被识别为倍数按钮',
      pos is not None and abs(pos[0] - 758) <= 1 and abs(pos[1] - 847) <= 1,
      str(pos))

# ── ③ 取最靠下的（倍数在底部按钮行）────────────────────────
multi = [it(200, 300, 'x1', 0.9), it(846, 758, 'x1', 0.9)]
pos = T._find_multiplier_by_ocr(multi)
check('3a 多个候选取最靠下的', pos == (758, 846), str(pos))

# ── ④ 置信度过低 / 无关文本 → None ─────────────────────────
check('4a conf<0.5 不采用',
      T._find_multiplier_by_ocr([it(846, 758, 'x1', 0.30)]) is None)
check('4b 无倍数文本 → None',
      T._find_multiplier_by_ocr([it(846, 758, '开始炼金', 0.99)]) is None)
check('4c 空列表不崩', T._find_multiplier_by_ocr([]) is None)
check('4d None 不崩', T._find_multiplier_by_ocr(None) is None)
check('4e 畸形元组被跳过',
      T._find_multiplier_by_ocr([('x1',), (846, 758)]) is None)

# ── ⑤ x5 / x10 同样可用 ───────────────────────────────────
check('5a x5 可定位',
      T._find_multiplier_by_ocr([it(846, 760, 'x5', 0.9)]) == (760, 846))
check('5b x10 可定位',
      T._find_multiplier_by_ocr([it(846, 760, 'x10', 0.9)]) == (760, 846))

# ── ⑥ 源码约束 ────────────────────────────────────────────
src = open(os.path.join(ROOT, 'tasks/home_task.py'), encoding='utf-8').read()
check('6a 模板失败分支调用了 OCR 兜底',
      '_find_multiplier_by_ocr(items)' in src)
check('6b 警告文案区分模板与 OCR（便于下次诊断）',
      '模板+OCR' in src)
check('6c OCR 兜底用 click_at（图像坐标），不与 _click_abs 混用',
      "self.bot.click_at(ocr_pos[0], ocr_pos[1]" in src)

print('\n' + '=' * 56)
if FAILED:
    print(f'❌ 失败 {len(FAILED)} 项：')
    for n in FAILED:
        print('   -', n)
    sys.exit(1)
print(f'✅ 全部通过（{len(PASSED)}/{len(PASSED)}）')
