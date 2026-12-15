# -*- coding: utf-8 -*-
"""炼金/烹饪工坊倍数识别不到时的回归（v2.4.33）。

真机 2026-12-15 21:55（用户日志 + 厨房截图）：
    [成功] 已到达 厨房，开始消耗体力
    [警告] 倍数图标 x10/x5/x1 均未命中（模板+OCR），重试   ×130 次
    ... 22:49 仍无进展，手动停止（耗时 3358 秒）

双根因：
  ① 厨房的倍数按钮是**白底斜体 x1**，与炼金工坊模板的 masked NCC 只有
     0.633（x5=0.576/x10=0.404，阈值 0.72）；OCR 也读不出（斜体小字）
  ② auto 分支每轮末尾 `stall = 0`，倍数失败又 `stall += 1` → stall 永远=1
     → 永远到不了 _WORKSHOP_STALL_MAX(=8) → 无限空转 33 分钟

修复：
  · 认不出倍数时**不再 continue 重试**，按当前档位继续点「开始XX」
  · 删除 auto 分支末尾的无条件 `stall = 0`
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tests import fast_time  # noqa: E402
fast_time.install()

from tasks.home_task import HomeTask  # noqa: E402

FAILED, PASSED = [], []


def check(name, cond, extra=''):
    ok = bool(cond)
    (PASSED if ok else FAILED).append(name)
    print(f'[{"PASS" if ok else "FAIL"}] {name}  {extra}', flush=True)


def _it(cy, cx, text, conf=0.97):
    return (cy, cx, text, conf, cx - 30, cx + 30)


class _FakeBot:
    """只覆盖 _craft_loop 用到的接口。"""

    def __init__(self):
        self.clicks = []          # (x, y, label)
        self.ocr_calls = 0

    def _ocr_screen(self):
        self.ocr_calls += 1
        # 恒定含「开始烹饪」：制作等待循环里按钮一直在
        return [_it(893, 637, '开始烹饪'), _it(844, 516, '自动')]

    def template_match(self, name, **kw):
        if name == 'btn_workshop_auto_on.png':
            return (517, 843)      # 自动按钮命中
        return None                # 倍数三档全不命中

    def _click_abs(self, x, y):
        self.clicks.append((x, y, '_click_abs'))

    def click_at(self, x, y, label=''):
        self.clicks.append((x, y, label))

    def find_text(self, items, kw, min_conf=0.8):
        if kw in ('开始烹饪', '开始炼金'):
            return (637, 893)
        return None


def _make():
    logs = []
    t = HomeTask.__new__(HomeTask)
    t.bot = _FakeBot()
    t.options = {}
    t.log = logs.append
    t._sleep = lambda *a: None
    t.check_stop = lambda: False
    t._stop_result = lambda: 'stopped'
    t._auto_mode_is_on = lambda *a: True
    t._find_multiplier_by_ocr = lambda items: None
    # 第 1 轮未到体力耗尽；第 2 轮返回 0 → done（给循环一个真实出口）
    state = {'n': 0}

    def _stamina(items):
        state['n'] += 1
        return None if state['n'] == 1 else 0

    t._read_stamina = _stamina
    return t, logs


t, logs = _make()
r = t._craft_loop('开始烹饪')
check('1a 倍数识别不到不再卡死（循环能回到体力检查并结束）',
      r == 'done', f'result={r!r} ocr_calls={t.bot.ocr_calls}')
check('1b 打了「按当前档位继续」警告',
      any('按当前档位继续' in m for m in logs),
      str([m for m in logs if '倍数' in m][:2]))
check('1c 落到了五段：点了「开始烹饪」',
      any(c[2] == '工坊_开始' for c in t.bot.clicks),
      str(t.bot.clicks[:4]))
check('1d 不再出现「重试」字样',
      not any('重试' in m for m in logs),
      str([m for m in logs if '重试' in m][:2]))
check('1e 没有误点倍数（模板全失时）',
      not any(c[2] == '工坊_倍数' for c in t.bot.clicks),
      str(t.bot.clicks[:4]))

# ── ② 源码约束：防止 `stall = 0` 回潮导致再死循环 ─────────
src = open(os.path.join(ROOT, 'tasks/home_task.py'), encoding='utf-8').read()
check('2a auto 分支末尾的无条件 stall=0 已删除',
      '                continue\n            stall = 0\n\n            # 四段'
      not in src)
code_lines = [l for l in src.splitlines()
              if not l.lstrip().startswith('#')]
check('2b 倍数失败分支不再 continue 重试',
      '（模板+OCR），按当前档位继续' in src
      and not any('（模板+OCR），重试' in l for l in code_lines))

print('\n' + '=' * 56)
if FAILED:
    print(f'❌ 失败 {len(FAILED)} 项：')
    for n in FAILED:
        print('   -', n)
    sys.exit(1)
print(f'✅ 全部通过（{len(PASSED)}/{len(PASSED)}）')
