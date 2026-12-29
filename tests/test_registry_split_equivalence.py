# -*- coding: utf-8 -*-
"""v2.4.34 界面注册表等价拆分回归。

build_default_registry 由 491 行单体拆为 6 个按域 helper；
顺序即判据优先级（同 priority 按注册序），任何调换都会造成跨任务判据撞车。
本测试锁死：49 条规则的完整指纹（含 priority/desc/sid/layer/判据字节码）不变。
"""
import hashlib
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tasks.screen_registry import (             # noqa: E402
    build_default_registry,
    _register_labyrinth_domain,
    _register_goddess_domain,
    _register_nav_primary,
    _register_result_and_equip,
    _register_nav_extra,
    _register_push_map,
)

BASELINE_SHA = '8ac7d76618bb69dd0f8ee507e289a93f98c13771982376e25b579d11e3bdcbed'
HELPERS = (_register_labyrinth_domain, _register_goddess_domain,
           _register_nav_primary, _register_result_and_equip,
           _register_nav_extra, _register_push_map)


def _fp_code(c):
    consts = []
    for x in c.co_consts:
        consts.append(_fp_code(x) if isinstance(x, types.CodeType) else repr(x))
    return (c.co_code.hex(), tuple(c.co_names),
            tuple(c.co_varnames), tuple(consts))


def _fp_reg(reg):
    h = hashlib.sha256()
    for p, desc_txt, sid, fn, layer in reg._rules:
        h.update(repr((p, desc_txt, sid, layer, fn.__name__,
                       _fp_code(fn.__code__))).encode('utf-8'))
    return h.hexdigest()


def check(name, cond, extra=''):
    ok = bool(cond)
    if not ok:
        FAILED.append(name)
    else:
        PASSED[0] += 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {extra}", flush=True)


FAILED = []
PASSED = [0]
reg = build_default_registry()

check('1 注册表规则数 49 未变', len(reg._rules) == 49, len(reg._rules))
check('2 完整判据指纹与拆分前一致',
      _fp_reg(reg) == BASELINE_SHA, _fp_reg(reg))

# 逐个 helper 独立调用，按序拼接后必须与整体注册表一致
from tasks.screen_registry import ScreenRegistry            # noqa: E402
part = ScreenRegistry()
for fn in HELPERS:
    fn(part)
check('3 6 个 helper 按序拼接与 build_default_registry 等价',
      _fp_reg(part) == BASELINE_SHA)

# 关键优先级次序（撞词防护）
sids = reg.screens()
check('4 season.forge_dialog 早于 season.equip_class',
      sids.index('season.forge_dialog') < sids.index('season.equip_class'))
check('5 labyrinth.final_settle 早于 labyrinth.boss_cleared',
      sids.index('labyrinth.final_settle') < sids.index('labyrinth.boss_cleared'))
check('6 labyrinth.push_map 排在迷宫/女神/导航具体判据之后',
      sids.index('labyrinth.push_map') > sids.index('labyrinth.door')
      and sids.index('labyrinth.push_map') > sids.index('nav.activity')
      and sids.index('labyrinth.push_map') > sids.index('goddess.battle_prep'))

print('\n' + '=' * 56)
if FAILED:
    print(f'❌ 失败 {len(FAILED)} 项：')
    for n in FAILED:
        print('   -', n)
    sys.exit(1)
print(f'✅ 全部通过（{PASSED[0]}/{PASSED[0]}）')
