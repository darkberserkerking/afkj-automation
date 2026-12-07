# -*- coding: utf-8 -*-
"""竖屏窄窗口的就绪判定回归（v2.4.30）。

真机 2026-12-07 10:04（用户截图）：
    游戏窗口约 380×630，画面完全正常（英雄堂界面，有文字/按钮/英雄卡）
    但启动任务报「画面不可用（未渲染 / 已最小化 / 非游戏窗口）」，
    随后 30s 只刷「等待画面就绪…」，用户手动停止。

根因：`is_game_ready(bot, min_w=800, min_h=600)` 硬编码宽度门槛，
竖屏窄窗口宽度 380 < 800 → 永远返回 False。

修复：门槛降为 240×320 —— 仍能挡住 0 尺寸/极小占位窗口，
加载页由 `_still_loading()` 的正向 OCR 判据兜底，不依赖尺寸。
"""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import tasks.game_launcher as gl

FAILED, PASSED = [], [0]


def check(name, cond, extra=''):
    ok = bool(cond)
    (PASSED if ok else FAILED).append(name)
    print(f'[{"PASS" if ok else "FAIL"}] {name}  {extra}', flush=True)


# 用 fake win32gui 模拟不同客户区尺寸（沿用 test_game_control_dryrun 的手法）
_real_wg = sys.modules.get('win32gui')
_st = {'iconic': False, 'client': (0, 0, 1280, 1024), 'rect': (0, 0, 1280, 1024)}
_fake = types.ModuleType('win32gui')
_fake.IsIconic = lambda h: _st['iconic']
_fake.GetClientRect = lambda h: _st['client']
_fake.GetWindowRect = lambda h: _st['rect']
_fake.GetWindowText = lambda h: 'AFK Journey'
_fake.EnumWindows = lambda cb, p: cb(12345, p)
_fake.IsWindowVisible = lambda h: True
_fake.GetClassName = lambda h: 'UnityWndClass'
sys.modules['win32gui'] = _fake

try:
    # ── ① 真机报障场景 ─────────────────────────────────────
    _st['client'] = (0, 0, 380, 630)
    _st['rect'] = (0, 0, 380, 630)
    check('1a 【核心】竖屏窄窗口 380×630 判就绪（旧 800 门槛会 False）',
          gl.is_game_ready(None) is True)

    # ── ② 已有实测窗口不受影响 ────────────────────────────
    for w, h in ((745, 1330), (2559, 1438), (1278, 1021), (1280, 1024)):
        _st['client'] = (0, 0, w, h)
        _st['rect'] = (0, 0, w, h)
        check(f'2 {w}×{h} 判就绪', gl.is_game_ready(None) is True)

    # ── ③ 极小/0 尺寸仍挡住 ───────────────────────────────
    for w, h in ((0, 0), (100, 100), (200, 300)):
        _st['client'] = (0, 0, w, h)
        _st['rect'] = (0, 0, w, h)
        check(f'3 {w}×{h} 过小 → 未就绪', gl.is_game_ready(None) is False)

    # ── ④ 最小化仍挡住（v2.2.5 教训不能被本次放宽破坏）───
    _st['client'] = (0, 0, 1280, 1024)
    _st['rect'] = (0, 0, 1280, 1024)
    _st['iconic'] = True
    check('4a 最小化窗口 GetClientRect 仍报还原尺寸 → 未就绪',
          gl.is_game_ready(None) is False)
    _st['iconic'] = False

    # ── ⑤ GetClientRect 异常时退回窗口矩形 ────────────────
    _st['client'] = (0, 0, 0, 0)
    _st['rect'] = (0, 0, 500, 700)
    check('5a 客户区读数 0 → 退回窗口矩形仍判就绪',
          gl.is_game_ready(None) is True)

    # ── ⑥ 显式参数仍生效（接口兼容）───────────────────────
    _st['client'] = (0, 0, 380, 630)
    check('6a 显式提高门槛时按调用方参数判定',
          gl.is_game_ready(None, min_w=800, min_h=600) is False)
    check('6b 显式低门槛时通过',
          gl.is_game_ready(None, min_w=300, min_h=400) is True)
finally:
    if _real_wg is not None:
        sys.modules['win32gui'] = _real_wg
    else:
        sys.modules.pop('win32gui', None)

# ── ⑦ 源码约束 ─────────────────────────────────────────────
src = open(os.path.join(ROOT, 'tasks/game_launcher.py'), encoding='utf-8').read()
check('7a 旧 800×600 默认门槛已移除',
      'min_w: int = 800' not in src and 'min_h: int = 600' not in src)
check('7b IsIconic 判据仍在（未因放宽门槛被误删）', 'IsIconic(hwnd)' in src)

print('\n' + '=' * 56)
if FAILED:
    print(f'❌ 失败 {len(FAILED)} 项：')
    for n in FAILED:
        print('   -', n)
    sys.exit(1)
print(f'✅ 全部通过（{len(PASSED) - 1}/{len(PASSED) - 1}）')
