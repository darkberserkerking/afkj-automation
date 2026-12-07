# -*- coding: utf-8 -*-
"""胜利界面「幻灵挑战」漏检回归（v2.4.28）。

用户 2026-12-07 报障日志：
    [结果] 战斗胜利
    逐次战斗模式，点击"挑战"按钮
    未找到挑战按钮，重试 #0 ... #4
    未找到挑战按钮，判定当前挑战已通关，返回目录切换关卡/玩法

旧判据（formation.py::click_challenge_btn）：
    ① 含「挑战」且**不含「幻灵」** → 立即采用
    ② 「幻灵挑战」只在 `cy/1024 >= 0.85`（最底部）才作为兜底

两个漏洞：
  A. 「幻灵挑战」被排除出首选。胜利界面按钮若不在最底部（如 cy=800，
     ry=0.78）→ 兜底也不成立 → 5 次全落空 → 误判已通关。
  B. 任何含「挑战」但不含「幻灵」的文本都会被立即采用，包括「挑战次数」
     这类标签 → 点错位置 → 等备战超时。

修复：统一收集含「挑战」的候选（排除明显的标签词），按 y 降序取最靠下者，
只需高于 `_CHALLENGE_BTN_MIN_RY`（0.30）即可 —— 备战界面顶部标题
cy=120/ry=0.117 仍被挡住。

同时覆盖「挑战」「幻灵挑战」「再次挑战」「继续挑战」四种文案。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))

import fast_time                                      # noqa: E402
fast_time.CLOCK.install()

from afk_bot.auto_farm.formation import FormationManager  # noqa: E402

_PASS, _FAIL = [], []


def check(name, cond, detail=''):
    (_PASS if cond else _FAIL).append(name)
    print(f'[{"PASS" if cond else "FAIL"}] {name}'
          + (f'  {detail}' if detail else ''))


def _it(cy, cx, text, conf=0.98):
    return (cy, cx, text, conf, cx - 40, cx + 40)


READY = [_it(200, 640, '通关阵容', 0.98)]


class _Screen:
    def __init__(self, frames):
        self.frames = list(frames)
        self.hits = 0

    def ocr_screen(self, img=None, no_cache=False):
        f = self.frames[min(self.hits, len(self.frames) - 1)]
        self.hits += 1
        return f


class _Input:
    def __init__(self):
        self.clicked = []

    def click_at(self, x, y, label=''):
        self.clicked.append((x, y, label))
        return True


class _Det:
    def detect_phase(self):
        return 'result'


def _mk(frames):
    scr, inp = _Screen(frames), _Input()
    logs = []
    mgr = FormationManager(
        screen_capture=scr, recognizer=None, input_controller=inp,
        detector=_Det(), log_callback=lambda m: logs.append(m), config={},
        stop_check=lambda: False, pause_check=lambda: True,
        battle_mode='manual',
    )
    mgr._should_stop = lambda: False
    return mgr, inp, logs


print('=' * 66)
print('胜利界面挑战按钮兼容验证（v2.4.28）')
print('=' * 66)

# ── ① 报障场景：胜利界面「幻灵挑战」在中部（ry=0.78）────────
mid = [_it(800, 875, '幻灵挑战', 0.99)]
m, inp, logs = _mk([mid] + [READY] * 30)
r = m.click_challenge_btn('victory', 'huanling')
check('1a 【核心】中部「幻灵挑战」被命中（旧逻辑只认底部会漏）',
      len(inp.clicked) == 1 and inp.clicked[0][:2] == (875, 800),
      f'clicked={inp.clicked[:2]} r={r!r}')
check('1b 且成功进入备战', r is True, f'r={r!r}')

# ── ② 「挑战次数」标签不得被当成按钮 ──────────────────────
label = [_it(900, 300, '挑战次数：3', 0.99)]
m, inp, logs = _mk([label] * 40)
r = m.click_challenge_btn('victory', 'normal')
check('2a 「挑战次数」标签不被点击', not inp.clicked, str(inp.clicked[:2]))
check('2b 判为 mode_completed（而非误点后超时）', r == 'mode_completed',
      f'r={r!r}')

# ── ③ 标签 + 真按钮同帧：必须选按钮 ───────────────────────
mixed = [_it(950, 300, '今日挑战次数：2', 0.99),
         _it(800, 875, '幻灵挑战', 0.99)]
m, inp, logs = _mk([mixed] + [READY] * 30)
r = m.click_challenge_btn('victory', 'huanling')
check('3a 【防误点】选「幻灵挑战」而非更高处的「挑战次数」',
      len(inp.clicked) == 1 and inp.clicked[0][:2] == (875, 800),
      f'clicked={inp.clicked[:2]}')

# ── ④ 四种文案兼容 ────────────────────────────────────────
for text in ('挑战', '幻灵挑战', '再次挑战', '继续挑战'):
    frame = [_it(820, 700, text, 0.99)]
    m, inp, _ = _mk([frame] + [READY] * 30)
    r = m.click_challenge_btn('victory', 'huanling')
    check(f'4 兼容文案「{text}」', r is True and len(inp.clicked) == 1,
          f'r={r!r} clicked={inp.clicked[:1]}')

# ── ⑤ 顶部标题 + 底部按钮：仍选底部 ───────────────────────
both = [_it(120, 640, '幻灵挑战', 0.99),      # 备战界面顶部标题
        _it(930, 640, '挑战', 0.99)]          # 真正的底部按钮
m, inp, _ = _mk([both] + [READY] * 30)
r = m.click_challenge_btn('victory', 'normal')
check('5a 顶部标题 + 底部按钮 → 点底部',
      len(inp.clicked) == 1 and inp.clicked[0][1] == 930,
      str(inp.clicked[:2]))

# ── ⑥ 只有顶部标题 → 不点（防旧坑复发）─────────────────────
m, inp, _ = _mk([[_it(120, 640, '幻灵挑战', 0.99)]] * 40)
r = m.click_challenge_btn('victory', 'huanling')
check('6a 只有顶部标题时不点击', not inp.clicked, str(inp.clicked[:2]))
check('6b 判 mode_completed', r == 'mode_completed', f'r={r!r}')

# ── ⑦ 低置信度不命中 ──────────────────────────────────────
m, inp, _ = _mk([[_it(800, 875, '幻灵挑战', 0.30)]] * 40)
r = m.click_challenge_btn('victory', 'huanling')
check('7a conf=0.30 时不点击（门槛 0.5）', not inp.clicked, str(inp.clicked[:2]))

# ── ⑧ 失败日志带候选（可诊断性）────────────────────────────
m, inp, logs = _mk([[_it(400, 300, '挑战奖励', 0.99)]] * 40)
r = m.click_challenge_btn('victory', 'normal')
warns = [m for m in logs if '未找到挑战按钮，重试' in m]
check('8a 失败时打了候选（不再只有"未找到"四个字）',
      bool(warns) and '候选=' in warns[0], str(warns[:1]))

print()
print(f'══ 胜利界面挑战按钮：通过 {len(_PASS)}/{len(_PASS)+len(_FAIL)} ══')
if _FAIL:
    print('失败项：', _FAIL)
sys.exit(0 if not _FAIL else 1)
