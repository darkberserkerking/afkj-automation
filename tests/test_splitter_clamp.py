# -*- coding: utf-8 -*-
"""左右分栏拖拽回归（v2.4.32）。

真机 2026-12-07 11:19（用户截图）：拖动分割条后**日志栏整个消失**，
任务列表占满整个窗口。

根因：`_on_splitter_drag` 把 `winfo_width()`（**物理像素**）直接写进
`CTkFrame.configure(width=)`（**逻辑单位**，CTk 内部再乘缩放系数）。
本机 150% DPI → 实际渲染宽度是设定值的 1.5 倍 → 超出容器 → 右栏被挤出。

实测换算（total=1500 物理为例）：
  旧：configure(width=940) → 渲染 1410 → 右栏只剩 90px（日志几乎不可见）
  新：configure(width=627) → 渲染 940  → 右栏 560px ✓

同名先例：`_auto_wrap` / `_fit_label` 的 wraplength 也必须除以缩放
（v2.4.16 已踩过一次，本次是同一类错误的第二次）。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from afk_gui import App

FAILED, PASSED = [], []


def check(name, cond, extra=''):
    ok = bool(cond)
    (PASSED if ok else FAILED).append(name)
    print(f'[{"PASS" if ok else "FAIL"}] {name}  {extra}', flush=True)


SPACE_MD = 12          # 与 afk_gui 中一致
RIGHT_MIN = 240 + 4 + SPACE_MD

# ── ① 正常拖动：40%~70% 夹取 ───────────────────────────────
check('1a 中等拖动按增量变化',
      App._splitter_clamp(1000, 560, 0) == 560,
      str(App._splitter_clamp(1000, 560, 0)))
check('1b 拖太右 → 左栏封顶 70%',
      App._splitter_clamp(1000, 560, 900) == 700,
      str(App._splitter_clamp(1000, 560, 900)))
check('1c 拖太左 → 左栏保底 40%',
      App._splitter_clamp(1000, 560, -900) == 400,
      str(App._splitter_clamp(1000, 560, -900)))

# ── ② 右栏最小宽度保护 ────────────────────────────────────
w = App._splitter_clamp(1000, 560, 900)
check('2a 左栏 ≤ total - 日志最小宽度',
      w <= 1000 - RIGHT_MIN, f'{w} vs {1000 - RIGHT_MIN}')

# ── ③ 极窄窗口：优先保右栏（日志不能被挤没）──────────────
for total in (300, 260, 200, 120):
    w = App._splitter_clamp(total, 100, 500)
    right = total - w - 4 - SPACE_MD
    check(f'3 total={total} 时右栏仍有空间（或左栏退到 1px）',
          w >= 1 and (right > 0 or w == 1),
          f'左={w} 右={right}')

check('3z 窗口宽度为 0 时不崩',
      App._splitter_clamp(0, 500, 100) == 500,
      str(App._splitter_clamp(0, 500, 100)))
check('3y 结果永不为负',
      all(App._splitter_clamp(t, c, 9999) >= 1
          for t in (0, 1, 50, 100, 1000) for c in (0, 50, 500)))

# ── ④ 缩放换算：150% DPI 下不得溢出容器 ───────────────────
def rendered_width(logic_w: int, scale: float) -> int:
    """模拟 CTk 的行为：configure(width=逻辑) → 实际物理渲染宽。"""
    return int(round(logic_w * scale))


for scale in (1.0, 1.25, 1.5, 1.75, 2.0):
    total = int(1000 * scale)              # 同一窗口在不同 DPI 下的物理宽
    new_w = App._splitter_clamp(total, int(560 * scale), 200)
    logic_w = max(1, int(round(new_w / scale)))
    render = rendered_width(logic_w, scale)
    check(f'4 scale={scale} 渲染宽≈目标（不放大）',
          abs(render - new_w) <= 2, f'target={new_w} render={render}')
    check(f'4 scale={scale} 渲染宽不超容器',
          render <= total, f'render={render} total={total}')

# 旧实现（物理值直写）在同一场景下的两种失败形态 —— 证明回归能抓到
total, scale = 1500, 1.5

# ① 小幅拖动：右栏被压到几乎不可见（用户看到的就是「日志栏没了」）
new_w = App._splitter_clamp(total, 840, 100)
old_render = rendered_width(new_w, scale)
right_left = total - old_render - 4 - SPACE_MD
check('4y 对照：旧写法在 150% 下把右栏压到几乎不可见',
      right_left < 100, f'old_render={old_render} 右栏仅剩 {right_left}px')

# ② 拖到上限：直接超出容器，右栏彻底消失
new_w = App._splitter_clamp(total, 840, 300)
old_render = rendered_width(new_w, scale)
check('4z 对照：旧写法拖到上限时溢出容器（右栏彻底消失）',
      old_render > total, f'old_render={old_render} total={total}')

# 修复后同一场景：右栏始终保有最小宽度
for dx in (100, 300):
    new_w = App._splitter_clamp(total, 840, dx)
    logic_w = max(1, int(round(new_w / scale)))
    render = rendered_width(logic_w, scale)
    right_now = total - render - 4 - SPACE_MD
    check(f'4x 修复后 dx={dx} 右栏 ≥ 240px',
          right_now >= 240 - 2, f'右栏 {right_now}px')

# ── ⑤ 源码约束 ────────────────────────────────────────────
src = open(os.path.join(ROOT, 'afk_gui.py'), encoding='utf-8').read()
check('5a 定义了 _splitter_clamp', 'def _splitter_clamp' in src)
check('5b 拖动时除以缩放系数',
      'int(round(new_w / scale))' in src)
check('5c 不再把物理像素直接写进 configure(width=)',
      'self._left_col.configure(width=new_w)' not in src)
check('5d 用 cget(width) 比较（逻辑单位，与写入一致）',
      "self._left_col.cget('width')" in src)

print('\n' + '=' * 56)
if FAILED:
    print(f'❌ 失败 {len(FAILED)} 项：')
    for n in FAILED:
        print('   -', n)
    sys.exit(1)
print(f'✅ 全部通过（{len(PASSED)}/{len(PASSED)}）')
