# -*- coding: utf-8 -*-
"""木材加工厂滑块段静默空转回归（v2.4.35）。

真机 2026-12-29 20:17:10 -> 21:35:14（78 分钟）：
    [成功] 已到达 木材加工厂，开始生产材料
    [信息] 木材加工厂：拖动滑块设定数量（目标 1万~3万）
    之后 78 分钟零日志，人工点停止才退出。

根因：_lumber_production 每轮在找到常驻「加工」按钮后无条件 stall=0，
      而读不到数量 / 找不到滑块分支只 stall+=1（上限 24），导致 stall
      永远在 0->1 之间，护栏失效；读不到数量时的微拖还没有日志。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tests import fast_time  # noqa: E402
fast_time.install()

from tasks.home_task import HomeTask, _WORKSHOP_STALL_MAX  # noqa: E402

FAILED, PASSED = [], []


def check(name, cond, extra=''):
    ok = bool(cond)
    (PASSED if ok else FAILED).append(name)
    print(f'[{"PASS" if ok else "FAIL"}] {name}  {extra}', flush=True)


def _it(cy, cx, text, conf=0.97):
    return (cy, cx, text, conf, cx - 30, cx + 30)


class _FakeBot:
    def __init__(self, items):
        self.items = items
        self.clicks = []
        self.drags = []

    def _ocr_screen(self):
        return self.items

    def find_text(self, items, kw, min_conf=0.8):
        if kw == '加工':
            return (637, 893)
        return None

    def drag_abs(self, x0, y0, x1, y1, **kw):
        self.drags.append((x0, y0, x1, y1))

    def click_at(self, x, y, label=''):
        self.clicks.append((x, y, label))


def _make(items, slider=(500, 800), popup_after=None):
    logs = []
    bot = _FakeBot(items)
    t = HomeTask.__new__(HomeTask)
    t.bot = bot
    t.options = {}
    t.log = logs.append
    t._sleep = lambda *a, **kw: None
    t.check_stop = lambda: False
    t._stop_result = lambda: 'stopped'
    t._read_stamina = lambda items: None
    t.dismiss_blink_popup = lambda items: (
        popup_after is not None and len(bot.clicks) >= popup_after)
    t._find_slider_pos = lambda: slider
    return t, logs, bot


# ── 1. 复现本次真机场景：加工常驻 + 一直读不到数量 + 滑块在 ───────
_t, _logs, _bot = _make([_it(893, 637, '加工')])
_res = _t._lumber_production()
check('1a 读不到数量时有界失败（不再无限空转）',
      _res == 'failed', f'result={_res}, rounds={len(_bot.drags)}')
check('1b 失败轮次 = _WORKSHOP_STALL_MAX*3',
      len(_bot.drags) == _WORKSHOP_STALL_MAX * 3,
      f'{len(_bot.drags)}')
check('1c 明确报错文案',
      any('[错误] 无法读取滑块数量' in m for m in _logs))
check('1d 微拖有日志（禁止静默）',
      any('[拖动] 滑块微拖触发刷新' in m for m in _logs))

# ── 2. 加工常驻 + 读到小数量 + 滑块消失 ─────────────────────────
_t, _logs, _bot = _make([_it(500, 650, '3000'), _it(893, 637, '加工')],
                        slider=None)
_res = _t._lumber_production()
check('2a 找不到滑块时有界失败',
      _res == 'failed', f'result={_res}')
check('2b 明确报错文案',
      any('[错误] 找不到滑块' in m for m in _logs))

# ── 3. 正常达标路径不受影响 ─────────────────────────────────────
_t, _logs, _bot = _make([_it(500, 650, '12345'), _it(893, 637, '加工')],
                        popup_after=1)
_res = _t._lumber_production()
check('3a 数量达标 → 点击加工',
      len(_bot.clicks) == 1 and _bot.clicks[0][2] == '加工厂_加工',
      repr(_bot.clicks))
check('3b 奖励弹窗关闭 → recycle',
      _res == 'recycle', f'result={_res}')
check('3c 无报错日志',
      not any('[错误]' in m for m in _logs))

print(f'\n结果：{len(PASSED)}/{len(PASSED) + len(FAILED)}')
if FAILED:
    print('✗ 失败：' + '、'.join(FAILED))
    sys.exit(1)
print('✓ 全部通过')
