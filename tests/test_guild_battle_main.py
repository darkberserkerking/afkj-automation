# -*- coding: utf-8 -*-
"""结社战线主界面判定回归（v2.4.27）。

真机失败案例（2026-11-30 20:00:37~20:00:54）：
点过「扫荡」之后，连续 12 帧判「未知画面」→ 任务失败。而那 12 帧的候选是：

    扫荡关卡; 当前关卡; 32;30;31;34;35;36;33;
    奖励预览; 扫荡次数(639,788); 扫荡(694,954)

画面明明是结社战线主界面，**只是「结社战线」这四个字的标题没被 OCR 读出**。
旧 `_is_main` 硬要求标题，于是返回 False → 落到未知画面分支 → 超限失败。

修复：把「扫荡次数」「扫荡关卡」并入身份判据（主界面独有文字），
但仍**必须**同时看到「扫荡」或「挑战」按钮 ——
因为「扫荡」按钮女神试炼也有，单靠它会把别的玩法认成结社战线。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tasks.guild_battle import GuildBattleTask

FAILED = []
PASSED = [0]


def check(name, cond, extra=''):
    ok = bool(cond)
    if not ok:
        FAILED.append(name)
    else:
        PASSED[0] += 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {extra}", flush=True)


# 只需要 _is_main / _find_exact，二者都不依赖实例状态
T = GuildBattleTask.__new__(GuildBattleTask)


def is_main(items):
    return T._is_main(items, [it[2] for it in items])


# ── ① 真实失败案例：无标题但有「扫荡次数」+「扫荡」���────────
FAIL_ITEMS = [
    (354, 267, '扫荡关卡', 0.96, 240, 300),
    (503, 643, '当前关卡', 0.99, 600, 690),
    (515, 549, '32', 0.99, 540, 560),
    (531, 630, '140', 0.97, 620, 640),
    (627, 639, '奖励预览', 0.99, 600, 680),
    (788, 639, '扫荡次数', 0.99, 600, 680),
    (954, 694, '扫荡', 0.99, 660, 730),
]
check('1a 【核心】扫荡后无「结社战线」标题也能认出主界面（原失败场景）',
      is_main(FAIL_ITEMS) is True)

# 只去掉身份词 → 必须判否（说明修复靠的是身份词，不是碰巧）
NO_ID = [it for it in FAIL_ITEMS
         if it[2] not in ('扫荡次数', '扫荡关卡', '结社战线')]
check('1b 去掉身份词后判否（对照：证明是身份词在起作用）',
      is_main(NO_ID) is False, str([it[2] for it in NO_ID]))

# ── ② 原有行为不能被破坏 ───────────────────────────────────
TITLE_ITEMS = [
    (50, 640, '结社战线', 0.99, 500, 780),
    (954, 694, '扫荡', 0.99, 660, 730),
]
check('2a 标题 + 扫荡按钮 → 主界面（原有判据保留）',
      is_main(TITLE_ITEMS) is True)

TITLE_CHALLENGE = [
    (50, 640, '结社战线', 0.99, 500, 780),
    (940, 640, '挑战', 0.99, 600, 680),
]
check('2b 标题 + 挑战按钮 → 主界面', is_main(TITLE_CHALLENGE) is True)

# ── ③ 防误判：目录页卡片（有标题、无按钮）──────────────────
CARD_ITEMS = [
    (358, 641, '结社战线', 0.99, 600, 690),
    (500, 640, '公会玩法', 0.99, 600, 690),
]
check('3a 【防误判】公会玩法目录页的「结社战线」卡片 → 判否',
      is_main(CARD_ITEMS) is False)

# ── ④ 防误判：别的玩法的「扫荡」按钮 ───────────────────────
# 女神试炼也有「扫荡」，若无结社身份词就不能认成结社主界面
FEMALE_TRIAL = [
    (944, 694, '扫荡', 0.99, 660, 730),
    (520, 640, '女神试炼', 0.99, 560, 720),
    (600, 640, '扫荡剩余', 0.99, 560, 720),
]
check('4a 【防误判】女神试炼的「扫荡」不被认成结社主界面',
      is_main(FEMALE_TRIAL) is False)

# 「扫荡剩余」不能被当成「扫荡次数」的子串误命中（判据取的是精确短语）
check('4b 「扫荡剩余」不会让身份判据成立',
      is_main([(520, 640, '女神试炼', 0.99, 0, 0),
               (600, 640, '扫荡剩余', 0.99, 0, 0),
               (944, 694, '扫荡', 0.99, 0, 0)]) is False)

# ── ⑤ 有身份词但无按钮（加载中/动画）→ 判否 ────────────────
LOADING_ITEMS = [
    (788, 639, '扫荡次数', 0.99, 600, 680),
    (503, 643, '当前关卡', 0.99, 600, 690),
]
check('5a 只有身份词、按钮未渲染 → 判否（交由上层等待）',
      is_main(LOADING_ITEMS) is False)

# ── ⑥ 置信度不足不算 ──────────────────────────────────────
LOW_CONF = [
    (788, 639, '扫荡次数', 0.30, 600, 680),
    (954, 694, '扫荡', 0.30, 660, 730),
]
check('6a 置信度过低时不认（沿用 OCR_TARGET_CONF 门槛）',
      is_main(LOW_CONF) is False)

print('\n' + '=' * 56)
if FAILED:
    print(f'❌ 失败 {len(FAILED)} 项：')
    for n in FAILED:
        print('   -', n)
    sys.exit(1)
print(f'✅ 全部通过（{PASSED[0]}/{PASSED[0]}）')
