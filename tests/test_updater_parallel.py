# -*- coding: utf-8 -*-
"""v2.4.34 并发 Range 分块下载回归。

覆盖：
  P1 CDN 支持 206 时走并发分块，拼回完整文件 + 原子落盘
  P2 单块首轮失败 → 独立重试成功
  P3 401 带失效 token → 匿名回退（fail-open）
  P4 不支持 Range(200) → 回退单连接续传
"""
import os
import sys
import tempfile
import threading
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pathlib import Path

from afk_bot import updater as U

FAILED = []
PASSED = [0]


def check(name, cond, extra=''):
    ok = bool(cond)
    (PASSED.__setitem__(0, PASSED[0] + 1) if ok else FAILED.append(name))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {extra}", flush=True)


class _Resp:
    def __init__(self, data, status=206):
        self._data = data
        self.status = status
        self._pos = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=None):
        if n is None:
            out, self._pos = self._data[self._pos:], len(self._data)
            return out
        out = self._data[self._pos:self._pos + n]
        self._pos += len(out)
        return out


class _RangeOpener:
    """按 Range 头返回对应字节切片；可注入首轮失败与 401。"""

    def __init__(self, payload, fail_first_range=None, auth_401=False,
                 no_range=False):
        self.payload = payload
        self.fail_first_range = fail_first_range
        self.auth_401 = auth_401
        self.no_range = no_range
        self.lock = threading.Lock()
        self.ranges = []
        self.failed = set()

    def open(self, req, timeout=None):
        hdrs = getattr(req, 'headers', {}) or {}
        has_auth = any(str(k).lower() == 'authorization' for k in hdrs)
        rng = hdrs.get('Range') or hdrs.get('range') or ''
        with self.lock:
            self.ranges.append((rng, has_auth))
        if self.auth_401 and has_auth:
            raise urllib.error.HTTPError(req.full_url, 401, 'Unauthorized',
                                         {}, None)
        if self.no_range:
            return _Resp(self.payload, status=200)
        if not rng.startswith('bytes='):
            return _Resp(self.payload, status=200)
        spec = rng[6:]
        start, _, end = spec.partition('-')
        s = int(start)
        e = int(end) if end else len(self.payload) - 1
        key = (s, e)
        with self.lock:
            if (self.fail_first_range and key == self.fail_first_range
                    and key not in self.failed):
                self.failed.add(key)
                raise ConnectionResetError('injected block failure')
        return _Resp(self.payload[s:e + 1], status=206)


def _info(payload, name='x.exe'):
    return U.UpdateInfo(
        tag='v9.9.9', name='v9.9.9', notes='',
        asset_url='https://example/x.exe', asset_name=name, size=len(payload))


_orig_min = U._PARALLEL_MIN_SIZE
_orig_chunk = U._PARALLEL_CHUNK
_orig_workers = U._PARALLEL_WORKERS
_orig_bo = U._build_opener
_orig_pp = U._probe_local_proxies
U._PARALLEL_MIN_SIZE = 8
U._PARALLEL_CHUNK = 4
U._PARALLEL_WORKERS = 4
U._probe_local_proxies = lambda: []
_payload = bytes(range(256)) * 4          # 1024 B → 256 块
_diag = os.path.join(tempfile.gettempdir(), 'afkj_parallel_test.log')
os.environ['AFKJ_NET_DIAG_PATH'] = _diag

try:
    print('── P1 并发分块成功 ──')
    op1 = _RangeOpener(_payload)
    U._build_opener = lambda pm: op1
    d1 = Path(tempfile.mkdtemp(prefix='afkj_par1_'))
    got1 = U.download_asset(_info(_payload), dest_dir=d1, timeout=5)
    check('P1a 文件内容完全一致', got1.read_bytes() == _payload)
    check('P1b 发出多个 Range 分块请求',
          sum(1 for r, _ in op1.ranges if r.startswith('bytes=')) > 10,
          f'请求数={len(op1.ranges)}')
    check('P1c .temp 已清除', not (d1 / 'x.exe.temp').exists())

    print('\n── P2 单块首轮失败 → 独立重试 ──')
    op2 = _RangeOpener(_payload, fail_first_range=(0, 3))
    U._build_opener = lambda pm: op2
    d2 = Path(tempfile.mkdtemp(prefix='afkj_par2_'))
    got2 = U.download_asset(_info(_payload), dest_dir=d2, timeout=5)
    check('P2a 失败块重试后内容完整', got2.read_bytes() == _payload)
    check('P2b 仅失败块被重发',
          sum(1 for r, _ in op2.ranges if r == 'bytes=0-3') == 2)

    print('\n── P3 401 失效 token → 匿名回退 ──')
    op3 = _RangeOpener(_payload, auth_401=True)
    U._build_opener = lambda pm: op3
    d3 = Path(tempfile.mkdtemp(prefix='afkj_par3_'))
    got3 = U.download_asset(_info(_payload), dest_dir=d3,
                            token='bad_token', timeout=5)
    check('P3a 匿名回退后内容完整', got3.read_bytes() == _payload)
    check('P3b 确有匿名请求',
          any(not auth for _, auth in op3.ranges))

    print('\n── P4 不支持 Range(200) → 回退单连接 ──')
    op4 = _RangeOpener(_payload, no_range=True)
    U._build_opener = lambda pm: op4
    d4 = Path(tempfile.mkdtemp(prefix='afkj_par4_'))
    got4 = U.download_asset(_info(_payload), dest_dir=d4, timeout=5)
    check('P4a 回退单连接内容完整', got4.read_bytes() == _payload)
    check('P4b 探测未误走并发分块',
          not U._probe_range_support(_info(_payload), [('t', op4)], '', 5))
finally:
    U._PARALLEL_MIN_SIZE = _orig_min
    U._PARALLEL_CHUNK = _orig_chunk
    U._PARALLEL_WORKERS = _orig_workers
    U._build_opener = _orig_bo
    U._probe_local_proxies = _orig_pp
    os.environ.pop('AFKJ_NET_DIAG_PATH', None)

print('\n' + '=' * 56)
if FAILED:
    print(f'❌ 失败 {len(FAILED)} 项：')
    for n in FAILED:
        print('   -', n)
    sys.exit(1)
print(f'✅ 全部通过（{PASSED[0]}/{PASSED[0]}）')
