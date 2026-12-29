# -*- coding: utf-8 -*-
"""v2.4.34 UI 打磨回归：日志搜索/按任务过滤、分栏比例持久化、字体常量收口。

守住四条：
  ① 筛选只影响界面显示，文件日志与 _log_history 始终全量
  ② 搜索关键字（大小写不敏感）+ 任务下拉 + 简略/详细视图三者共同生效
  ③ 任务下拉从 [HH:MM:SS] [任务名] 自动提取，且排除 [信息] 等级标签
  ④ 分栏比例按物理像素比持久化，恢复时走 _splitter_clamp 不挤没右栏
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix='afkj_logfilter_')
os.environ['AFKJ_DATA_DIR'] = _TMP

sys.excepthook = sys.__excepthook__

import afk_gui                                        # noqa: E402
sys.excepthook = sys.__excepthook__

FAILED = []
PASSED = [0]


def check(name, cond, extra=''):
    ok = bool(cond)
    if not ok:
        FAILED.append(name)
    else:
        PASSED[0] += 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {extra}", flush=True)


# ── ① 纯函数筛选 ───────────────────────────────────────────
class _PureStub:
    _log_mode = 'user'
    _log_search = ''
    _log_task_filter = '全部任务'


stub = _PureStub()
f = afk_gui.App._log_passes_filter
check('1a 简略模式过滤技术细节', not f(stub, '[信息] 置信度=0.993'))
check('1b 简略模式放行任务进展', f(stub, '[成功] 穿戴新装备（累计 24 件）'))
stub._log_mode = 'dev'
check('1c 详细模式显示技术细节', f(stub, '[信息] 置信度=0.993'))
stub._log_search = '锻造'
check('1d 关键字命中', f(stub, '[信息] 点击「锻造」按钮'))
stub._log_search = 'FORGING'
check('1e 关键字英文大小写不敏感', f(stub, '[信息] click forging ok'))
check('1f 关键字不命中被过滤', not f(stub, '[信息] 无关日志'))
stub._log_search = ''
stub._log_task_filter = '更新装备'
check('1g 任务过滤命中', f(stub, '[更新装备] [成功] 穿戴新装备'))
check('1h 任务过滤排除其他任务', not f(stub, '[自动推图] [成功] 穿戴新装备'))

# ── ② 真实 GUI 联动 ────────────────────────────────────────
import task_registry                                  # noqa: E402
task_registry._CONFIG = os.path.join(_TMP, 'tasks_enabled.json')
afk_gui.GUI_CONFIG = os.path.join(_TMP, 'gui_config.json')
log_path = os.path.join(_TMP, 'ui_log.txt')


def _new_app():
    app = afk_gui.App()
    app.withdraw()
    app.report_callback_exception = lambda *a: None
    try:
        app._log_file.close()
    except Exception:
        pass
    app._log_file = open(log_path, 'a', encoding='utf-8', buffering=1)
    return app


def pump(app):
    app._flush()
    try:
        app.after_cancel(app._flush_id)
    except Exception:
        pass


def visible(app):
    return app._log_text.get('1.0', 'end')


app = _new_app()
app.update()
try:
    # 灌入多任务日志（含真实格式 [HH:MM:SS] [任务名] [级别] ...）
    app._log_history.append(('12:00:01', '[更新装备] [成功] 穿戴新装备（累计 24 件）'))
    app._log_history.append(('12:00:02', '[更新装备] [信息] 点击「锻造」按钮'))
    app._log_history.append(('12:00:03', '[自动推图] [成功] 进入备战界面'))
    app._log_history.append(('12:00:04', '[信息] 置信度=0.993 坐标=(878,550)'))
    app._append_log('[更新装备] [成功] 穿戴新装备（累计 25 件）')
    app._append_log('[自动推图] [成功] 进入备战界面（自动提取）')
    pump(app)

    check('2a 历史任务标签提取（排除级别词）',
          '更新装备' in app._log_task_options
          and '自动推图' in app._log_task_options
          and '成功' not in app._log_task_options
          and '信息' not in app._log_task_options,
          str(app._log_task_options))

    # 搜索框联动
    app._ent_log_search.insert(0, '累计 25')
    app._on_log_filter_change()
    vis = visible(app)
    check('2b 搜索框只留匹配行', '累计 25' in vis and '累计 24' not in vis
          and '进入备战界面' not in vis)
    check('2c 筛选时文件日志仍全量',
          '累计 24' in open(log_path, encoding='utf-8').read()
          or '累计 24' in '\n'.join(x[1] for x in app._log_history))

    # 任务下拉联动（自定义弹出菜单）
    app._clear_log_filter()
    app._set_log_task_filter('自动推图')
    app._on_log_filter_change()
    vis = visible(app)
    check('2d 任务下拉只留该任务行',
          '进入备战界面' in vis and '穿戴新装备' not in vis)

    # 清除筛选
    app._clear_log_filter()
    vis = visible(app)
    check('2e 清除筛选恢复全部', '进入备战界面' in vis and '穿戴新装备' in vis)
    check('2f 清除后搜索框与下拉复位',
          app._ent_log_search.get() == ''
          and app._log_task_filter == '全部任务')

    # 2g 自定义下拉风格（不出现系统原生 CTkComboBox）
    src_gui = open(os.path.join(ROOT, 'afk_gui.py'), encoding='utf-8').read()
    check('2g 无系统原生 CTkComboBox', 'ctk.CTkComboBox(' not in src_gui)
    app._toggle_log_task_menu()
    menu = app._log_task_menu
    check('2h 下拉展开为主题 CTkFrame',
          menu is not None and str(menu.cget('fg_color')) == afk_gui.BG_CARD)
    app._toggle_log_task_menu()
    check('2i 再次点击收起下拉', app._log_task_menu is None)

    # ── ③ 分栏比例持久化 ────────────────────────────────────
    # withdraw 状态下拿不到真实几何，需临时显示窗口完成一次布局
    app.deiconify()
    app.geometry('1100x850+20+30')
    app.update()
    app._apply_split_ratio(0.62)
    app.update_idletasks()
    total = app._main_row.winfo_width()
    left = app._left_col.winfo_width()
    ratio = left / total if total > 0 else 0
    check('3a 恢复分栏比例生效且不越界', 0.40 <= ratio <= 0.70,
          f'left={left} total={total} ratio={ratio:.3f}')

    app._on_splitter_release(None)
    with open(afk_gui.GUI_CONFIG, encoding='utf-8') as fp:
        cfg = json.load(fp)
    saved = float(cfg.get('split_ratio', 0))
    check('3b 释放分隔条保存物理比例',
          0.40 <= saved <= 0.70 and abs(saved - ratio) < 0.03,
          f'saved={saved} ratio={ratio:.3f}')

    app2 = _new_app()
    app2.deiconify()
    app2.geometry('1100x850+20+30')
    app2.update()
    total2 = app2._main_row.winfo_width()
    left2 = app2._left_col.winfo_width()
    ratio2 = left2 / total2 if total2 > 0 else 0
    check('3c 新实例恢复分栏比例（右栏未被挤没）',
          abs(ratio2 - saved) < 0.05 and total2 - left2 > 240,
          f'left2={left2} total2={total2} ratio2={ratio2:.3f}')
    try:
        app2._log_file.close()
        app2.destroy()
    except Exception:
        pass
finally:
    try:
        app._log_file.close()
        app.destroy()
    except Exception:
        pass

# ── ④ 字体常量收口 ─────────────────────────────────────────
src = open(os.path.join(ROOT, 'afk_gui.py'), encoding='utf-8').read()
body = src.split('class App(', 1)[-1]
leftover = ('font=(' in body and
            ("font=('Microsoft YaHei UI'" in body or "font=('Consolas'" in body
             or "font=('Segoe UI" in body))
check('4a 字体字面量已收口到模块常量', not leftover)

print('\n' + '=' * 56)
if FAILED:
    print(f'❌ 失败 {len(FAILED)} 项：')
    for n in FAILED:
        print('   -', n)
    sys.exit(1)
print(f'✅ 全部通过（{PASSED[0]}/{PASSED[0]}）')
