# -*- coding: utf-8 -*-
"""任务级「无有效进展」看门狗回归（v2.4.35）。

目标：任何任务连续无实质进展（无点击/成功/警告等日志）超过阈值时，
      必须自动发现、明确报错、判 failed，且不得污染全局人工停止信号，
      调度器继续执行后续任务 —— 杜绝「卡一小时无报错」。
"""
import os
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tests import fast_time  # noqa: E402
fast_time.install()

import tasks.scheduler as S  # noqa: E402
from task_registry import TaskInstance  # noqa: E402
from tasks.base import BaseTask, WATCHDOG_DEFAULT_LIMIT, _TaskStopProxy  # noqa: E402
from tasks.scheduler import TaskScheduler  # noqa: E402

FAILED, PASSED = [], []


def check(name, cond, extra=''):
    ok = bool(cond)
    (PASSED if ok else FAILED).append(name)
    print(f'[{"PASS" if ok else "FAIL"}] {name}  {extra}', flush=True)


class _StubTask(BaseTask):
    label = '桩任务'
    task_id = 'stub'

    def run(self):
        return 'done'


def _stub(stop=None, **kw):
    ctx = {'logger': lambda m: None, 'stop_event': stop, 'inst_id': 'stub#1'}
    ctx.update(kw)
    return _StubTask(ctx)


# ── 1. 私有停止信号与进展记账 ───────────────────────────────────
_g = threading.Event()
_l = threading.Event()
_p = _TaskStopProxy(_g, _l)
_p.set()
check('1a 看门狗置位不污染全局停止', not _g.is_set() and _p.is_set())
_l.clear()
_g.set()
check('1b 全局停止仍可穿透代理', _p.is_set())

_t = _stub()
check('1c 默认看门狗阈值', _t._watchdog_limit == WATCHDOG_DEFAULT_LIMIT,
      str(_t._watchdog_limit))
check('1d ctx 可覆盖阈值', _stub(watchdog_limit=7)._watchdog_limit == 7.0)

_t = _stub(watchdog_limit=1.0)
_t._progress_at -= 2.0
_t._sleep(0.1)
check('1e _sleep 触发看门狗并报错', _t._watchdog_tripped
      and _t._stop.is_set())

# ── 2. 心跳 / 重复日志不算进展 ──────────────────────────────────
logs = []
_t = _stub(watchdog_limit=0.2)
_t._logger = logs.append
_t._progress_at -= 1.0
_t.log_state('unknown', '[信息] 玩法循环 | unknown')
check('2a 状态心跳不刷新进展（看门狗仍触发）',
      _t._check_watchdog() and _t._watchdog_tripped)

_t = _stub(watchdog_limit=0.2)
_t._logger = lambda m: None
_t._progress_at -= 1.0
_t.log('[信息] 重复日志')
_check = _t._progress_at
_t.log('[信息] 重复日志')
check('2b 重复日志不刷新进展', _t._progress_at == _check)

_t = _stub(watchdog_limit=0.2)
_t._logger = lambda m: None
_t._progress_at -= 1.0
_t.log('[点击] 开始锻造')
check('2c 实质动作刷新进展', not _t._check_watchdog()
      and not _t._watchdog_tripped)

# ── 3. 调度器级行为分叉 ─────────────────────────────────────────
class _SilentHangTask(BaseTask):
    label = '静默卡死任务'
    task_id = 'hang'
    watchdog_limit = 0.2

    def run(self):
        while not self.check_stop():
            self._sleep(0.05)
        return self._stop_result()


class _HeartbeatOnlyTask(BaseTask):
    label = '心跳刷屏任务'
    task_id = 'heartbeat'
    watchdog_limit = 0.2

    def run(self):
        for _ in range(40):
            if self.check_stop():
                return self._stop_result()
            self.log_state('unknown', '[信息] 玩法循环 | unknown')
            self._sleep(0.05)
        return 'done'


class _HealthyTask(BaseTask):
    label = '正常任务'
    task_id = 'healthy'
    watchdog_limit = 0.2

    def run(self):
        for i in range(6):
            self.log(f'[点击] 步骤 {i}')
            self._sleep(0.05)
        return 'done'


def _run_sched(tasks, poll=0.02):
    saved_classes = S.TASK_CLASSES
    saved_poll = S.WATCHDOG_POLL_SEC
    saved_registry = S.TaskRegistry.get_by_id
    S.TASK_CLASSES = {t.task_id: t for t in tasks}
    S.WATCHDOG_POLL_SEC = poll
    S.TaskRegistry.get_by_id = staticmethod(lambda cid: None)
    logs = []
    try:
        sched = TaskScheduler(bot=object(), logger=logs.append)
        sched._navigate_to_next = lambda inst: None
        for i, t in enumerate(tasks):
            sched.add(TaskInstance(f'{t.task_id}#{i}', t.task_id))
        stop = threading.Event()
        res = sched.run_all(stop_event=stop)
        return res, logs, stop
    finally:
        S.TASK_CLASSES = saved_classes
        S.WATCHDOG_POLL_SEC = saved_poll
        S.TaskRegistry.get_by_id = saved_registry


res, logs, stop = _run_sched([_SilentHangTask, _HealthyTask])
check('3a 静默卡死 → failed（非 stopped）',
      res.get('hang#0') == 'failed', repr(res))
check('3b 明确报错「看门狗触发」',
      any('看门狗触发' in m for m in logs))
check('3c 调度层明示非人工停止',
      any('看门狗判定任务失败（非人工停止）' in m for m in logs))
check('3d 全局停止信号未污染', not stop.is_set())
check('3e 后续任务继续执行', res.get('healthy#1') == 'done', repr(res))

res, logs, _ = _run_sched([_HeartbeatOnlyTask])
check('3f 状态心跳刷屏仍能被看门狗捕获',
      res.get('heartbeat#0') == 'failed', repr(res))

res, logs, _ = _run_sched([_HealthyTask])
check('3g 正常任务不被误杀',
      res.get('healthy#0') == 'done' and not any('看门狗' in m for m in logs),
      repr(res))

print(f'\n结果：{len(PASSED)}/{len(PASSED) + len(FAILED)}')
if FAILED:
    print('✗ 失败：' + '、'.join(FAILED))
    sys.exit(1)
print('✓ 全部通过')
