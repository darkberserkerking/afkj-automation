# -*- coding: utf-8 -*-
"""坐标归一化回归（v2.4.29）。

移除散落各处的 `cy / 1024.0` 硬编码后，必须守住：

  ① **兼容性**：未登记窗口时 ry(cy) == cy/1024，rx(cx) == cx/1280，
     标准 1280x1024 下所有原有判据结果不变
  ② **真实分母**：set_viewport 后按实际客户区高度/宽度计算
     （竖屏 1330 / 横屏 1438 / 4:3 横屏 1021 三种实测窗口）
  ③ **异常兜底**：分母为 0 / 负数 / NaN / inf / None / 非数字 → 回退基准值，
     绝不抛 ZeroDivisionError
  ④ **显式参数优先**：ry(cy, img_h) 覆盖登记值
"""
import math
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import afkj_norm as normalize

FAILED = []
PASSED = [0]


def check(name, cond, extra=''):
    ok = bool(cond)
    if not ok:
        FAILED.append(name)
    else:
        PASSED[0] += 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {extra}", flush=True)


# 清空本线程登记，回到「未登记」状态
local = normalize._local
for attr in ('w', 'h'):
    try:
        delattr(local, attr)
    except Exception:
        pass

# ── ① 兼容性：未登记 → 基准 1024/1280 ──────────────────────
check('1a 未登记时 get_viewport 返回基准值',
      normalize.get_viewport() == (1280.0, 1024.0),
      str(normalize.get_viewport()))
check('1b ry(1246) == 1246/1024（历史行为）',
      abs(normalize.ry(1246) - 1246 / 1024.0) < 1e-12,
      str(normalize.ry(1246)))
check('1c rx(533) == 533/1280（历史行为）',
      abs(normalize.rx(533) - 533 / 1280.0) < 1e-12,
      str(normalize.rx(533)))

# ── ② 真实窗口尺寸 ─────────────────────────────────────────
for w, h, cy, expect in (
    (745, 1330, 1246, 1246 / 1330),     # 竖屏实测
    (2559, 1438, 1348, 1348 / 1438),    # 横屏 16:9 实测
    (1278, 1021, 958, 958 / 1021),      # 横屏 4:3 实测
):
    normalize.set_viewport(w, h)
    check(f'2 登记 {w}x{h} 后 ry={cy}/{h}',
          abs(normalize.ry(cy) - expect) < 1e-9,
          f'{normalize.ry(cy):.5f} vs {expect:.5f}')
    check(f'2 登记 {w}x{h} 后 rx 用真实宽度',
          abs(normalize.rx(w / 2) - 0.5) < 1e-9)

# ── ③ 异常分母兜底 ─────────────────────────────────────────
# 先清空登记：此时 None（缺失）才应回退到基准 1024
for attr in ('w', 'h'):
    try:
        delattr(local, attr)
    except Exception:
        pass

for bad in (0, 0.0, -1, -1024, None, '', 'abc', float('nan'), float('inf')):
    ok = True
    err = ''
    try:
        v = normalize.ry(1000, bad)
        exp = 1000 / 1024.0
        ok = abs(v - exp) < 1e-12
        err = f'ry={v}'
    except Exception as e:
        ok = False
        err = repr(e)
    check(f'3 异常分母 {bad!r} → 回退 1024（不抛异常）', ok, err)

normalize.set_viewport(float('nan'), 0)
check('3y set_viewport 传入异常值后仍回退基准',
      normalize.get_viewport() == (1280.0, 1024.0),
      str(normalize.get_viewport()))

# None = 「未指定」→ 有登记值时用登记值（与异常值区分）
normalize.set_viewport(800, 800)
check('3z 显式传 None 时用登记值（缺失 ≠ 非法）',
      abs(normalize.ry(400, None) - 0.5) < 1e-12,
      str(normalize.ry(400, None)))

# ── ④ 显式参数优先于登记值 ─────────────────────────────────
normalize.set_viewport(100, 100)
check('4a ry(cy, img_h) 用显式 img_h',
      abs(normalize.ry(500, 1000) - 0.5) < 1e-12,
      str(normalize.ry(500, 1000)))
check('4b rx(cx, img_w) 用显式 img_w',
      abs(normalize.rx(250, 500) - 0.5) < 1e-12,
      str(normalize.rx(250, 500)))

# ── ⑤ 线程隔离 ─────────────────────────────────────────────
normalize.set_viewport(500, 500)
result = {}


def worker():
    result['before'] = normalize.get_viewport()   # 新线程未登记 → 基准
    normalize.set_viewport(1000, 800)
    result['after'] = normalize.get_viewport()


t = threading.Thread(target=worker)
t.start(); t.join()
check('5a 新线程未继承主线程登记值',
      result['before'] == (1280.0, 1024.0), str(result['before']))
check('5b 新线程登记独立生效',
      result['after'] == (1000.0, 800.0), str(result['after']))
check('5c 主线程登记未被子线程覆盖',
      normalize.get_viewport() == (500.0, 500.0),
      str(normalize.get_viewport()))

# ── ⑥ 源码约束：业务代码不再写死 1024/1280 分母 ────────────
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for rel in ('afk_bot/auto_farm/formation.py', 'tasks/arena.py',
            'tasks/base.py', 'tasks/daily_quest.py', 'tasks/home_task.py',
            'tasks/labyrinth.py', 'tasks/screen_registry.py',
            'tasks/season_equipment.py'):
    src = open(os.path.join(ROOT, rel), encoding='utf-8').read()
    code = '\n'.join(l for l in src.splitlines()
                     if not l.lstrip().startswith('#'))
    check(f'6 {rel} 无硬编码分母',
          '/ 1024.0' not in code and '/ 1280.0' not in code)

print('\n' + '=' * 56)
if FAILED:
    print(f'❌ 失败 {len(FAILED)} 项：')
    for n in FAILED:
        print('   -', n)
    sys.exit(1)
print(f'✅ 全部通过（{PASSED[0]}/{PASSED[0]}）')
