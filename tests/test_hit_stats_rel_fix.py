# -*- coding: utf-8 -*-
"""v2.4.34 回归：OCR 命中 rel 负值根因修复 + 脏历史行过滤。

真机 hit_stats.jsonl 曾有 1701 条负 rel（全是 ocr），
原因是 ocr_engine._record_hit 的 pos 是客户区图像坐标，
却被 record_ocr 默认减去了窗口在屏幕上的原点 _WIN。
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_TMP = tempfile.mkdtemp(prefix='afkj_relfix_')
os.environ['AFKJ_DATA_DIR'] = _TMP

from afk_bot.infra import hit_stats, ocr_engine   # noqa: E402

FAILED = []
PASSED = [0]


def check(name, cond, extra=''):
    ok = bool(cond)
    if not ok:
        FAILED.append(name)
    else:
        PASSED[0] += 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {extra}", flush=True)


# ── ① 显式 origin=0/0 后 OCR rel 合法 ───────────────────────
hit_stats.set_task('relfix#1')
hit_stats.set_window(1280, 1024, 483, 222)   # 模拟真机窗口屏幕偏移
hit_stats.record_ocr('一键采用', (285, 973), 1.0, origin_l=0, origin_t=0)
rows = [json.loads(l) for l in open(hit_stats._path(), encoding='utf-8')]
r = rows[-1]
check('1a OCR 传 origin=0/0 时 rel 在 [0,1]',
      0 <= r['rel'][0] <= 1 and 0 <= r['rel'][1] <= 1, str(r['rel']))
check('1b rel 与客户区位置一致',
      abs(r['rel'][0] - 285 / 1280) < 0.001
      and abs(r['rel'][1] - 973 / 1024) < 0.001, str(r['rel']))

# ── ② 旧负 rel 脏行不污染 aggregate ─────────────────────────
dirty = os.path.join(_TMP, 'dirty.jsonl')
with open(dirty, 'w', encoding='utf-8') as f:
    for rel in ([-0.1547, 0.7334], [1.2, 0.5], [0.5, -0.1]):
        f.write(json.dumps({
            'ts': '2026-12-11T01:19:28', 'ver': '', 'task': 'auto_farm#1',
            'win': [1280, 1024], 'kind': 'ocr', 'target': '通关阵容',
            'score': 1.0, 'pos': [285, 973], 'rel': rel,
        }, ensure_ascii=False) + '\n')
    f.write(json.dumps({
        'ts': '2026-12-29T12:00:00', 'ver': '', 'task': 'auto_farm#1',
        'win': [1280, 1024], 'kind': 'ocr', 'target': '通关阵容',
        'score': 1.0, 'pos': [285, 973], 'rel': [0.2227, 0.9502],
    }, ensure_ascii=False) + '\n')
agg = hit_stats.aggregate(dirty)
check('2a 越界 rel 全部过滤，仅剩 1 个有效聚合组', len(agg) == 1, len(agg))
if agg:
    a = agg[0]
    check('2b 有效样本数 = 1 且建议 ROI 全为正',
          a['count'] == 1 and all(0 <= x <= 1 for x in a['roi_ratio'])
          and a['area'] > 0, str(a['roi_ratio']))

# ── ③ ocr_engine._record_hit 显式传 origin_l=0, origin_t=0 ──
calls = []
_orig_rec = hit_stats.record_ocr
hit_stats.record_ocr = lambda *a, **kw: calls.append((a, kw))
try:
    eng = ocr_engine.TextMatcher() if hasattr(ocr_engine, 'TextMatcher') else None
    # 直接取任意带 _record_hit 的类实例（兼容不同版本类名）
    if eng is None:
        cls = next((v for v in vars(ocr_engine).values()
                    if isinstance(v, type) and hasattr(v, '_record_hit')), None)
        eng = cls.__new__(cls) if cls else None   # _record_hit 不依赖实例属性
    if eng is not None:
        eng._record_hit('一键采用', (285, 973))
finally:
    hit_stats.record_ocr = _orig_rec
check('3a _record_hit 传 origin_l=0, origin_t=0',
      bool(calls) and calls[-1][1].get('origin_l') == 0
      and calls[-1][1].get('origin_t') == 0, str(calls[-1][1] if calls else None))

hit_stats.set_task(None)
print('\n' + '=' * 56)
if FAILED:
    print(f'❌ 失败 {len(FAILED)} 项：')
    for n in FAILED:
        print('   -', n)
    sys.exit(1)
print(f'✅ 全部通过（{PASSED[0]}/{PASSED[0]}）')
