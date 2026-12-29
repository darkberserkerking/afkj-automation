"""自动更新：从 GitHub Releases 检查并安装最新版。

设计
----
- **检查**：`GET /repos/{owner}/{repo}/releases/latest` → `tag_name`（如 `v2.2.20`）
- **比较**：语义化版本（`vX.Y.Z` → (X, Y, Z)），本地版本取自 `afk_bot.config.VERSION`
- **下载**：取 Release 附件里的 `*.exe`（没有则退回源码 zip 并明确报错）
- **安装**：Windows 上**运行中的 exe 无法自我覆盖** → 生成一个 .bat：
  等本进程 PID 退出 → 覆盖 exe → 启动新 exe → 自删。调用方随后 `sys.exit()` 即可。
- **鉴权**：私密仓库的 API 需要 Token。读取顺序：
  ① 参数 `token` ② 环境变量 `AFKJ_GH_TOKEN` ③ 配置 `update_token`
  无 Token 且仓库私密 → 抛出带明确指引的 `UpdateError`（**不静默失败**）

零第三方依赖：只用标准库 `urllib`（PyInstaller 打包无需额外 hook）。
"""
from __future__ import annotations

import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

OWNER: str = 'darkberserkerking'
REPO: str = 'afkj-automation'
API_LATEST: str = f'https://api.github.com/repos/{OWNER}/{REPO}/releases/latest'
REPO_URL: str = f'https://github.com/{OWNER}/{REPO}'
USER_AGENT: str = 'AFKJ-AutoUpdater'

VerTuple = Tuple[int, ...]


class UpdateError(RuntimeError):
    """检查/下载更新失败（消息面向用户，可直接展示）。"""


@dataclass
class UpdateInfo:
    tag: str                 # 'v2.2.20'
    name: str                # Release 标题
    notes: str               # Release 说明（正文）
    asset_url: str           # 下载地址
    asset_name: str          # 文件名
    size: int                # 字节数（0 = 未知）

    @property
    def version(self) -> VerTuple:
        return parse_version(self.tag)


def parse_version(text: str) -> VerTuple:
    """'v2.2.20' → (2, 2, 20)。容错：取前 3 段数字，缺失补 0。

    >>> parse_version('v2.2.20')
    (2, 2, 20)
    >>> parse_version('2.2')
    (2, 2, 0)
    """
    nums = re.findall(r'\d+', text or '')
    if not nums:
        raise UpdateError(f'无法解析版本号: {text!r}')
    parts = [int(n) for n in nums[:3]]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)  # type: ignore[return-value]


def is_newer(remote: str, local: str) -> bool:
    """远端版本是否比本地新。"""
    return parse_version(remote) > parse_version(local)


def token_file_candidates() -> list:
    """`github_token.txt` 的查找位置（exe 同目录 / 项目根 / 当前目录）。"""
    roots = []
    if is_frozen():
        roots.append(Path(sys.executable).resolve().parent)
    roots.append(Path(__file__).resolve().parent.parent)
    try:
        roots.append(Path.cwd())
    except Exception:
        pass
    out, seen = [], set()
    for r in roots:
        p = Path(r) / 'github_token.txt'
        if str(p) not in seen:
            seen.add(str(p))
            out.append(p)
    return out


def resolve_token(token: Optional[str] = None) -> str:
    """Token 读取顺序：参数 → 环境变量 `AFKJ_GH_TOKEN` → `github_token.txt`。

    不用配置文件：`afk_bot/config.py` 未暴露通用配置读取接口；且 Token 属
    本机凭据，独立小文件（或环境变量）更清晰、也便于 gitignore。
    """
    if token:
        return token
    env = os.environ.get('AFKJ_GH_TOKEN', '').strip()
    if env:
        return env
    for p in token_file_candidates():
        try:
            if p.is_file():
                for line in p.read_text(encoding='utf-8').splitlines():
                    t = line.strip()
                    if t and not t.startswith('#'):
                        return t
        except Exception:
            continue
    return ''



# v2.3.12：pythonw 下每次 subprocess 都会闪一个黑色命令行窗口 ✗
# 用户反馈「点上传时连续弹窗并闪烁」→ 所有 git 子进程一律隐藏控制台 ✓
_NO_WINDOW_FLAGS = 0x08000000 if sys.platform.startswith('win') else 0


def _quiet_kwargs() -> dict:
    """subprocess 静默参数：不弹控制台窗口 ✓"""
    kw = {}
    if sys.platform.startswith('win'):
        kw['creationflags'] = _NO_WINDOW_FLAGS
        try:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
            kw['startupinfo'] = si
        except Exception:
            pass
    return kw


def _headers(token: str) -> Dict[str, str]:
    h = {
        'Accept': 'application/vnd.github+json',
        'User-Agent': USER_AGENT,
        'X-GitHub-Api-Version': '2022-11-28',
    }
    if token:
        h['Authorization'] = f'Bearer {token}'
    return h


def _ssl_context():
    """构造 HTTPS 上下文：**Windows 系统证书库 + certifi 合并**（不是二选一）。

    v2.2.23：PyInstaller onefile 里 Python 自带证书链拿不到 → 曾报
    `[ASN1: NOT_ENOUGH_DATA]`，故显式加载 certifi CA。

    v2.3.33（真机 2026-11-05 23:36 截图报障）：
    `create_default_context(cafile=...)` 传了 cafile 会**跳过 Windows ROOT
    系统证书库**。本机到 api.github.com 的 TLS 链路经过一个中间 CA
    （代理/企业根证书），该 CA 只存在于系统证书库、不在 certifi 的 Mozilla
    bundle 里 → exe 检查更新报
    `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate (_ssl.c:1016)`。

    本机实测（2026-11-05，同一 URL / 同一 token）：
      cafile=certifi            → FAIL（报错文本与截图一致）
      create_default_context()  → OK（自动加载系统 ROOT）
      系统证书 + certifi 追加    → OK

    修法：先不传 cafile 建 context（加载系统默认证书），再
    `load_verify_locations(cafile=certifi)` **追加**，两者叠加 —— 既保留
    v2.2.23 的修复，又覆盖本机信任链；不降低证书校验强度。
    """
    import ssl
    # v2.3.54：三级构造（真机 2026-11-07 00:13 实锤——
    # create_default_context() 的 win32 分支把 Windows 证书库全量拼接后
    # 一次性 load，库内一张坏证书即整体炸 [ASN1: NOT_ENOUGH_DATA]；
    # exe 打包的 OpenSSL 与源码环境解析行为不同，仅 exe 中招）。
    # 三级均不降低校验强度（PROTOCOL_TLS_CLIENT 自带 check_hostname）。
    try:
        ctx = ssl.create_default_context()   # 首选：系统默认证书库
        _load_certifi(ctx)
        _diag(f'  ssl ctx tier1(默认) OK CAs={len(ctx.get_ca_certs())}')
        return ctx
    except Exception as _e:                              # noqa: BLE001
        _diag(f'  ssl ctx default FAIL: {type(_e).__name__}: {_e}')
    try:
        ctx = _ssl_context_windows_tolerant()  # 次选：逐证书容错加载
        _load_certifi(ctx)
        _diag(f'  ssl ctx tier2(容错) OK CAs={len(ctx.get_ca_certs())}')
        return ctx
    except Exception as _e:                              # noqa: BLE001
        _diag(f'  ssl ctx tolerant FAIL: {type(_e).__name__}: {_e}')
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # 兜底：仅 certifi
    _load_certifi(ctx)
    _diag(f'  ssl ctx tier3(仅certifi) CAs={len(ctx.get_ca_certs())}')
    return ctx


def _load_certifi(ctx) -> None:
    """追加 CA bundle 到 ctx（v2.3.55：不依赖 import certifi + 留痕）。"""
    path = None
    try:
        import certifi
        path = certifi.where()
        if not os.path.isfile(path):
            path = None
    except Exception:                                    # noqa: BLE001
        path = None
    if path is None:
        # 打包后 certifi 的数据文件在 _MEIPASS/certifi/cacert.pem
        base = getattr(sys, '_MEIPASS', '')
        for cand in (os.path.join(base, 'certifi', 'cacert.pem'),
                     os.path.join(base, 'cacert.pem')):
            if os.path.isfile(cand):
                path = cand
                break
    if path is None:
        _diag('  CA bundle: NOT FOUND（exe 里没带证书包）')
        return
    try:
        ctx.load_verify_locations(cafile=path)
        _diag(f'  CA bundle: {os.path.basename(os.path.dirname(path))}'
              f'/{os.path.basename(path)} → ctx CAs={len(ctx.get_ca_certs())}')
    except Exception as _e:                              # noqa: BLE001
        _diag(f'  CA bundle FAIL: {path}: {type(_e).__name__}: {_e}')


def _ssl_context_windows_tolerant():
    """逐证书加载 Windows ROOT/CA 库，坏证书跳过不中断（v2.3.54）。

    CPython 的 create_default_context() win32 分支把整库拼成一份 cadata
    一次性 load —— 一张坏证书全盘皆输。这里逐张 load，解析失败的
    记数跳过；一无可读才抛（交由上层降级到仅 certifi）。
    """
    import base64
    import ssl
    from ssl import Purpose
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    loaded = failed = 0
    first_err = ''
    for storename in ('ROOT', 'CA'):
        try:
            store_certs = ssl.enum_certificates(storename)
        except Exception:                                # noqa: BLE001
            continue
        for cert, encoding, trust in store_certs:
            # 复刻 stdlib 信任过滤：CA 证书不会是 PKCS#7
            if encoding != 'x509_asn':
                continue
            if trust is not True and Purpose.SERVER_AUTH.oid not in trust:
                continue
            # v2.3.55：转成 PEM 文本再喂 —— exe 错配 OpenSSL 时
            # cadata=DER 路径全炸（0/81），PEM 路径（cafile 同源）
            # 历史上一直可用（v2.2.23 实证）
            pem = ('-----BEGIN CERTIFICATE-----\n'
                   + base64.encodebytes(cert).decode('ascii')
                   + '-----END CERTIFICATE-----\n')
            try:
                ctx.load_verify_locations(cadata=pem)
                loaded += 1
            except Exception as _e:                      # noqa: BLE001
                failed += 1
                if not first_err:
                    first_err = f'{type(_e).__name__}: {_e}'
    _diag(f'  win store certs: loaded={loaded} skipped={failed}'
          + (f' first_err={first_err}' if first_err else ''))
    if loaded == 0:
        raise RuntimeError('Windows 证书库一无可读')
    return ctx


_SSL_CTX = None


def _LOGGER_INFO(msg: str) -> None:
    """代理切换等信息（默认静默，调用方可覆盖；v2.3.49）。"""
    return


_DIAG_PATH_CACHE: Optional[str] = None


def _diag_candidates() -> List[str]:
    """诊断日志候选路径（按用户可发现性排序；v2.4.12 首选数据目录）。"""
    cands: List[str] = []
    try:
        from app_paths import data_path as _dp
        cands.append(_dp('afkj_net_diag.log'))
    except Exception:
        pass
    try:
        import tempfile
        cands.append(os.path.join(tempfile.gettempdir(), 'afkj_net_diag.log'))
    except Exception:
        pass
    try:
        cands.append(os.path.abspath('afkj_net_diag.log'))
    except Exception:
        pass
    return cands


def _diag_path() -> str:
    """返回**实际可写**的诊断日志路径（缓存；多路径兜底）。

    v2.3.52（真机 00:02）：v2.3.51 固定用 `%TEMP%`，用户报告该文件
    **根本不存在**（Windows「找不到文件」）—— 说明该路径在某环境写不进。
    改为按 数据目录 → %TEMP% → CWD 逐个探测，返回第一个可写者，
    错误提示里显示的就是**真实**路径（v2.4.12：首选 %LOCALAPPDATA% 数据目录）。

    `AFKJ_NET_DIAG_PATH` 环境变量仍优先（单元测试必须用它隔离）。
    """
    global _DIAG_PATH_CACHE
    env = os.environ.get('AFKJ_NET_DIAG_PATH', '').strip()
    if env:
        return env
    if _DIAG_PATH_CACHE:
        return _DIAG_PATH_CACHE
    for cand in _diag_candidates():
        try:
            with open(cand, 'a', encoding='utf-8'):
                pass
            _DIAG_PATH_CACHE = cand
            return cand
        except Exception:
            continue
    # 全都不行：返回第一个候选名（仅用于展示）
    return _diag_candidates()[0] if _diag_candidates() else 'afkj_net_diag.log'


def _diag(msg: str) -> None:
    """追加一行网络诊断（**失败不抛异常**，最好努力）。

    v2.3.50：用户点「检查更新」后，把该文件发来即可定位
    「到底试了哪些路径、各自什么错」——不用再猜。
    """
    try:
        path = _diag_path()
        # 超过 256KB 时截断重写，避免无限增长
        try:
            if os.path.isfile(path) and os.path.getsize(path) > 262144:
                with open(path, 'w', encoding='utf-8') as f:
                    f.write('[diag] rotated\n')
        except Exception:
            pass
        _ts = time.strftime('%Y-%m-%d %H:%M:%S')
        with open(path, 'a', encoding='utf-8') as f:
            f.write(f'[{_ts}] {msg}\n')
    except Exception:
        pass


# ── v2.3.49：本机代理探测 ────────────────────────────────────
# 用户双击 exe 不会继承命令行里的 HTTP(S)_PROXY，只能直连 → GitHub 常失败。
# 这里主动探测常见本地代理端口，命中则用它发请求（仅本机回环，不经外部服务）。
_LOCAL_PROXY_PORTS: Tuple[int, ...] = (
    # 常见代理软件默认端口（Clash / Clash Verge / V2RayN / SS / 其它）
    7890, 7897, 10809, 1080, 10808, 20171, 7891, 7892,
    7898, 10801, 2080, 2600, 10031, 9910,
    # web 服务常用端口（放后面，避免抢占优先级）
    8080, 8888, 8889,
)
_LOCAL_PROXY_CACHE: Optional[List[int]] = None
_LOCAL_PROXY_TTL: float = 0.0          # 缓存时间戳（60s 内不重复探测）
_PROBE_TIMEOUT: float = 0.25           # 单端口探测超时（秒）


def _probe_local_proxies(force: bool = False) -> List[int]:
    """探测本机存活的常见代理端口（仅 TCP 连通性，缓存 60s）。"""
    global _LOCAL_PROXY_CACHE, _LOCAL_PROXY_TTL
    now = time.time()
    if (not force and _LOCAL_PROXY_CACHE is not None
            and now - _LOCAL_PROXY_TTL < 60):
        return list(_LOCAL_PROXY_CACHE)
    import socket
    alive: List[int] = []
    for port in _LOCAL_PROXY_PORTS:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(_PROBE_TIMEOUT)
        try:
            if sock.connect_ex(('127.0.0.1', port)) == 0:
                alive.append(port)
        except Exception:                                  # noqa: BLE001
            pass
        finally:
            try:
                sock.close()
            except Exception:                              # noqa: BLE001
                pass
    _LOCAL_PROXY_CACHE = list(alive)
    _LOCAL_PROXY_TTL = now
    return alive


def _build_opener(proxy_map: Optional[Dict[str, str]]):
    """构造带本项目 SSL 上下文的 opener；proxy_map=None 表示用系统/环境变量。"""
    handlers: list = [urllib.request.HTTPSHandler(context=_SSL_CTX or _ssl_context())]
    if proxy_map is not None:
        handlers.append(urllib.request.ProxyHandler(proxy_map))
    return urllib.request.build_opener(*handlers)


def _net_fail_msg(attempts: List[str], ports, last_exc,
                  auth_failed: bool = False) -> str:
    """统一构造带内联诊断的失败消息（v2.3.53 收口，所有出口共用）。

    诊断直接内联进错误提示，不依赖日志文件能否写成（v2.3.52 教训：
    日志路径不可写时用户什么都看不到）。

    v2.4.11：auth_failed=True 表示出现过 401/403 且匿名回退也失败，
    必须报「Token 无效」而不是误导性的「无法连接 GitHub」。
    """
    head = ('检查更新失败：Token 无效或权限不足，匿名回退也失败'
            if auth_failed else '检查更新失败：无法连接 GitHub')
    return (
        head
        + f'｜已尝试：{"、".join(attempts) or "无"}'
        + f'｜探测端口：{ports or "无"}'
        + f'｜{_friendly_net_hint(last_exc)}'
        + f'｜诊断日志：{_diag_path()}')


def _default_fetch(url: str, token: str, timeout: float) -> bytes:
    """按优先级尝试：系统/环境代理 → 直连 → 本机探测到的代理。

    v2.3.49：用户双击 exe 不继承命令行代理变量，直连 GitHub 常失败；
    本函数让 exe 也能用上本机代理（只探回环端口，不经过外部服务）。
    """
    global _SSL_CTX
    _diag(f'--- check_update start | frozen={getattr(sys, "frozen", False)} '
          f'| timeout={timeout}s ---')
    try:
        if _SSL_CTX is None:
            _SSL_CTX = _ssl_context()
    except Exception as _e:                                # noqa: BLE001
        _diag(f'  SSL ctx FAIL: {type(_e).__name__}: {_e}')

    attempts: List[str] = []
    timing: List[str] = []
    last_exc: Optional[BaseException] = None
    auth_failed = False        # v2.4.11：401/403（含匿名回退失败）标记

    def _try(tag: str, opener) -> Optional[bytes]:
        nonlocal last_exc, auth_failed
        req = urllib.request.Request(url, headers=_headers(token))
        _t0 = time.time()
        try:
            with opener.open(req, timeout=timeout) as resp:
                _dt = time.time() - _t0
                timing.append(f'{tag}=OK({_dt:.2f}s)')
                _diag(f'  {tag}: OK {_dt:.2f}s')
                return resp.read()
        except Exception as e:                             # noqa: BLE001
            _dt = time.time() - _t0
            # v2.4.11：失效 Token 的 401/403 不得把本可用的匿名通道一起堵死。
            # 同一 opener 立即用无 Authorization 的请求重试；匿名成功即返回。
            if (isinstance(e, urllib.error.HTTPError)
                    and e.code in (401, 403) and token):
                auth_failed = True
                _diag(f'  {tag}: HTTP {e.code}（Token 无效），回退匿名重试')
                attempts.append(f'{tag}(HTTP{e.code}→匿名)')
                try:
                    _anon_req = urllib.request.Request(
                        url, headers=_headers(''))
                    with opener.open(_anon_req, timeout=timeout) as resp:
                        _t1 = time.time() - _t0
                        timing.append(f'{tag}=匿名OK({_t1:.2f}s)')
                        _diag(f'  {tag}: 匿名 OK {_t1:.2f}s')
                        return resp.read()
                except Exception as e2:                    # noqa: BLE001
                    _diag(f'  {tag}: 匿名 FAIL {type(e2).__name__} {e2}')
                    attempts.append(f'{tag}(匿名失败:{type(e2).__name__})')
                    timing.append(f'{tag}=匿名{type(e2).__name__}')
                    e = e2
            attempts.append(f'{tag}({type(e).__name__})')
            timing.append(f'{tag}={type(e).__name__}({_dt:.2f}s)')
            _diag(f'  {tag}: FAIL {type(e).__name__} ({_dt:.2f}s) {e}')
            last_exc = e
            return None

    try:
        _diag(f'  env proxy: {urllib.request.getproxies()}')
    except Exception as _e:                                # noqa: BLE001
        _diag(f'  env proxy FAIL: {type(_e).__name__}: {_e}')

    # v2.3.53：三级尝试整体兜底 —— `_build_opener(...)` 在 `_try` 的
    # 实参位置求值，位于 `_try` 保护网之外；`_ssl_context()` 若在此抛裸
    # SSL/OS 异常，会绕过下面的诊断 raise（真机 v2.3.52 复现：用户只看到
    # 笼统的「网络连接被中断」）。任何裸异常一律转成带内联诊断的
    # UpdateError，绝不外泄。
    ports: List[int] = []
    try:
        # ① 系统证书/环境变量代理（urllib 默认）
        got = _try('系统代理', _build_opener(None))
        if got is not None:
            _diag('--- OK via 系统代理 ---')
            return got

        # ② 直连
        got = _try('直连', _build_opener({}))
        if got is not None:
            _diag('--- OK via 直连 ---')
            return got

        # ③ 本机探测到的代理端口（探测本身失败也不中断）
        try:
            ports = _probe_local_proxies()
        except Exception as _e:                            # noqa: BLE001
            ports = []
            _diag(f'  probe FAIL: {type(_e).__name__}: {_e}')
        _diag(f'  probed local proxy ports: {ports or "无"}')
        for port in ports:
            proxy = f'http://127.0.0.1:{port}'
            got = _try(f'本地代理:{port}',
                       _build_opener({'http': proxy, 'https': proxy}))
            if got is not None:
                _LOGGER_INFO(f'检查更新：经本机代理 {port} 成功')
                _diag(f'--- OK via 本地代理 {port} ---')
                return got
    except UpdateError:
        raise                      # 已带诊断，透传
    except Exception as _e:                                    # noqa: BLE001
        # 裸异常（如 _ssl_context/_build_opener 抛错）→ 记录后统一走
        # 内联诊断出口，不给 `_fetch_with_retry` 二次包装的机会
        attempts.append(f'内部({type(_e).__name__})')
        timing.append(f'内部={type(_e).__name__}')
        _diag(f'  UNCAUGHT in tiers: {type(_e).__name__}: {_e}')
        last_exc = last_exc or _e

    _diag(f'--- ALL FAILED | {timing} ---')
    # 全部失败 → 异常消息**内联全部诊断**（不依赖日志文件能否写成）
    raise UpdateError(
        _net_fail_msg(attempts, ports, last_exc, auth_failed))


# ── v2.3.48：网络瞬断重试与可读提示 ─────────────────────────────
# 真机 23:05：检查更新报 `[ASN1: NOT_ENOUGH_DATA] not enough data (_ssl.c:4057)`。
# 实测排除证书问题（exe 内 cacert.pem 与源码 md5 一致、TLS 5/5 通），
# 属直连 api.github.com 时握手被中途截断的瞬时故障。
_NET_RETRY_TIMES: int = 2          # 额外重试次数（总计 1 + 2 次）
_NET_RETRY_WAIT: float = 1.0       # 首次重试等待；第 n 次等待 = n × 该值

_TRANSIENT_MARKS: Tuple[str, ...] = (
    'not_enough_data',      # TLS 握手数据不完整（本次报障）
    'not enough data',      # 同上（小写去下划线后的报错原文）
    'eof occurred',         # 连接被对端关闭
    'connection reset',
    'connection aborted',
    'remote end closed',
    'timed out',
    'timeout',
    'temporary failure',
    'network is unreachable',
    'getaddrinfo failed',
)


def _is_transient_net_error(exc: BaseException) -> bool:
    """判断是否为可重试的瞬时网络/TLS 错误。"""
    text: str = f'{type(exc).__name__}: {exc}'.lower()
    return any(k in text for k in _TRANSIENT_MARKS)


def _friendly_net_hint(exc: Optional[BaseException]) -> str:
    """把底层 SSL/网络异常翻译成用户可操作的中文提示。"""
    if exc is None:
        return '未获得响应，请重试'
    _raw = str(exc)
    if '已尝试' in _raw:
        # 已是 `_default_fetch` 拼好的完整诊断（含路径/端口/原因）→ 原样返回
        return _raw
    text: str = f'{type(exc).__name__}: {exc}'.lower()
    if isinstance(exc, ssl.SSLError):
        # v2.3.53：按「类型」兜底 —— 任意 SSLError 都是 TLS 层故障，
        # 不依赖报错文本进词表（真机：SSLV3_ALERT_HANDSHAKE_FAILURE
        # 不在词表 → 被原样吐给用户）
        return ('网络连接被中断（TLS 握手未完成）。常见于直连 GitHub 不稳定：'
                '请稍后重试；若已开代理，请确认代理对本程序生效'
                '（双击启动不继承命令行里的代理环境变量）')
    if 'not_enough_data' in text or ('asn1' in text and '_ssl' in text):
        return ('网络连接被中断（TLS 握手未完成）。常见于直连 GitHub 不稳定：'
                '请稍后重试；若已开代理，请确认代理对本程序生效'
                '（双击启动不继承命令行里的代理环境变量）')
    if 'certificate verify failed' in text:
        return '证书校验失败（可能被代理/防火墙拦截）。请检查网络代理设置后重试'
    if 'timed out' in text or 'timeout' in text:
        return '连接超时。请检查网络连接后重试'
    if any(k in text for k in ('eof occurred', 'connection reset',
                               'connection aborted', 'remote end closed')):
        return '连接被对端中断。请稍后重试（GitHub 直连偶发不稳定）'
    if 'getaddrinfo failed' in text or 'network is unreachable' in text:
        return '无法解析/连接 GitHub。请检查网络与 DNS 设置'
    return str(exc)


def check_latest(
    token: Optional[str] = None,
    timeout: float = 10.0,
    fetch: Optional[Callable[[str, str, float], bytes]] = None,
) -> Optional[UpdateInfo]:
    """检查最新 Release；有更新返回 UpdateInfo，已最新返回 None。

    Args:
        token: GitHub Token（私密仓库必需；公开仓库可省略）
        timeout: 网络超时（秒）
        fetch: 注入用（测试可传入假实现），签名 (url, token, timeout) -> bytes

    Raises:
        UpdateError: 网络/鉴权/数据异常（消息可直接展示给用户）
    """
    tok = resolve_token(token)
    _fetch = fetch or _default_fetch

    # v2.3.48：网络瞬断自动重试（HTTPError 不重试——401/403/404 有专门提示）
    def _fetch_with_retry() -> bytes:
        last_exc: Optional[BaseException] = None
        for attempt in range(_NET_RETRY_TIMES + 1):
            try:
                return _fetch(API_LATEST, tok, timeout)
            except urllib.error.HTTPError:
                raise                      # 交给外层按状态码处理
            except UpdateError:
                # v2.3.50：`_default_fetch` 已把所有路径试完并带上
                # 「已尝试：…」诊断 —— 直接透传，**不要**重试也不要
                # 再经 `_friendly_net_hint` 包装（否则诊断被覆盖，
                # 真机只看到笼统的「网络连接被中断」）。
                raise
            except Exception as e:         # noqa: BLE001
                last_exc = e
                if (attempt < _NET_RETRY_TIMES
                        and _is_transient_net_error(e)):
                    time.sleep(_NET_RETRY_WAIT * (attempt + 1))
                    continue
                raise UpdateError(
                    f'检查更新失败：{_friendly_net_hint(e)}'
                    f'｜诊断日志：{_diag_path()}') from e
        # 循环必然 return 或 raise；此行仅为类型完整
        raise UpdateError(
            f'检查更新失败：{_friendly_net_hint(last_exc)}'
            f'｜诊断日志：{_diag_path()}')

    try:
        raw = _fetch_with_retry()
    except UpdateError:
        raise
    except urllib.error.HTTPError as e:
        if e.code == 404:
            # v2.2.32：仓库已公开 → 前半句区分「没发 Release」与「Token 无权」
            hint = ('仓库未发布 Release，或 Token 无权读取私密仓库。'
                    + ('私密仓库需 Token：设环境变量 AFKJ_GH_TOKEN，'
                       '或在程序目录放 github_token.txt（一行 Token）'
                       if not tok else '请先在该仓库发布一个 Release'))
            raise UpdateError(f'检查更新失败：{hint}') from e
        if e.code in (401, 403):
            raise UpdateError('检查更新失败：Token 无效或无仓库读取权限') from e
        raise UpdateError(f'检查更新失败：HTTP {e.code}') from e
    except Exception as e:  # 网络不可达/超时/证书
        raise UpdateError(f'检查更新失败：{e}') from e

    try:
        data = json.loads(raw.decode('utf-8'))
    except Exception as e:
        raise UpdateError('检查更新失败：响应不是合法 JSON') from e

    tag = str(data.get('tag_name') or '').strip()
    if not tag:
        raise UpdateError('检查更新失败：Release 缺少 tag_name')

    # 选附件：优先 .exe；否则退回第一个可下载资源
    assets = data.get('assets') or []
    exe_assets = [a for a in assets
                  if str(a.get('name', '')).lower().endswith('.exe')]
    pick = (exe_assets or [a for a in assets
                           if a.get('browser_download_url')] or [None])[0]
    if not pick:
        raise UpdateError('检查更新失败：该 Release 没有可下载附件')

    from afk_bot.config import VERSION as _local  # 延迟导入
    if not is_newer(tag, _local):
        return None

    return UpdateInfo(
        tag=tag,
        name=str(data.get('name') or tag),
        notes=str(data.get('body') or ''),
        asset_url=str(pick.get('browser_download_url') or ''),
        asset_name=str(pick.get('name') or os.path.basename(
            str(pick.get('browser_download_url') or 'update.exe'))),
        size=int(pick.get('size') or 0),
    )


# ── v2.4.34：并发 Range 分块下载（大包提速）──────────────────────
# 真机 2026-12-11：单连接 256KB 流式下载 119MB 更新包，5 分钟仅 7%。
# CDN 支持 Range(206) 时改 6 线程 × 4MB 分块并发，失败块独立重试；
# 不支持 Range 或小包自动回退下方单连接续传，不动原子落盘语义。
_PARALLEL_MIN_SIZE = 8 * 1024 * 1024      # <8MB 不值得并发
_PARALLEL_CHUNK = 4 * 1024 * 1024         # 4MB/块（实测单请求稳定上限）
_PARALLEL_WORKERS = 6


def _probe_range_support(info, dl_openers, tok, timeout) -> bool:
    """探测 CDN 是否支持 Range(206)；不支持返回 False 走单连接续传。"""
    def _check(req, opener):
        try:
            with opener.open(req, timeout=timeout) as resp:
                return (getattr(resp, 'status', 200) == 206
                        and len(resp.read()) == 1)
        except Exception:                                  # noqa: BLE001
            return False

    for _tag, _opener in dl_openers:
        req = urllib.request.Request(
            info.asset_url, headers={**_headers(tok), 'Range': 'bytes=0-0'})
        if _check(req, _opener):
            return True
        if tok:                       # Token 失效 → 匿名回退（fail-open）
            anon = urllib.request.Request(
                info.asset_url,
                headers={**_headers(''), 'Range': 'bytes=0-0'})
            if _check(anon, _opener):
                return True
    return False


def _download_parallel(info, dest_tmp, dl_openers, tok, timeout, total,
                       progress, max_retries):
    """并发分块下载；成功返回 None，失败返回最后一个异常。"""
    import concurrent.futures
    import threading

    ranges = [(s, min(s + _PARALLEL_CHUNK, total) - 1)
              for s in range(0, total, _PARALLEL_CHUNK)]
    lock = threading.Lock()
    done_bytes = [0]
    t_start = time.time()
    last_err: List[Optional[Exception]] = [None]

    def _fetch_one(start, end):
        expect = end - start + 1
        for attempt in range(1, max(1, max_retries) + 1):
            if time.time() - t_start > 1800.0:
                raise UpdateError('并发下载超时（超过 30 分钟）')
            for _tag, _opener in dl_openers:
                hdrs = _headers(tok)
                hdrs['Range'] = f'bytes={start}-{end}'
                req = urllib.request.Request(info.asset_url, headers=hdrs)
                try:
                    with _opener.open(req, timeout=timeout) as resp:
                        if getattr(resp, 'status', 200) != 206:
                            raise UpdateError('服务端未返回 206')
                        data = resp.read()
                        if len(data) != expect:
                            raise UpdateError(
                                f'分块长度不符：{len(data)}/{expect}')
                    with lock:
                        fh.seek(start)
                        fh.write(data)
                        done_bytes[0] += len(data)
                        if progress:
                            try:
                                progress(done_bytes[0], total)
                            except Exception:
                                pass
                    return
                except urllib.error.HTTPError as e:
                    last_err[0] = e
                    _diag(f'  dl part {start}-{end} via {_tag}: '
                          f'HTTP {e.code}')
                    if e.code in (401, 403) and tok:
                        # 凭据失效 → 用匿名请求重试本块（fail-open）
                        anon = urllib.request.Request(
                            info.asset_url,
                            headers={**_headers(''),
                                     'Range': f'bytes={start}-{end}'})
                        try:
                            with _opener.open(anon, timeout=timeout) as resp:
                                if getattr(resp, 'status', 200) != 206:
                                    raise UpdateError('匿名未返回 206')
                                adata = resp.read()
                                if len(adata) != expect:
                                    raise UpdateError('匿名分块长度不符')
                            with lock:
                                fh.seek(start)
                                fh.write(adata)
                                done_bytes[0] += len(adata)
                                if progress:
                                    try:
                                        progress(done_bytes[0], total)
                                    except Exception:
                                        pass
                            return
                        except Exception as e2:             # noqa: BLE001
                            last_err[0] = e2
                            _diag(f'  dl part {start}-{end} 匿名 FAIL: '
                                  f'{type(e2).__name__}')
                except Exception as e:                      # noqa: BLE001
                    last_err[0] = e
                    _diag(f'  dl part {start}-{end} via {_tag}: '
                          f'FAIL {type(e).__name__}: {e}')
            time.sleep(min(2.0, 0.5 * attempt))
        raise UpdateError(f'分块 {start}-{end} 下载失败：{last_err[0]}')

    try:
        with open(dest_tmp, 'wb') as fh:
            with concurrent.futures.ThreadPoolExecutor(
                    max_workers=min(_PARALLEL_WORKERS, len(ranges))) as pool:
                futs = [pool.submit(_fetch_one, s, e) for s, e in ranges]
                for fut in concurrent.futures.as_completed(futs):
                    fut.result()
    except Exception as e:                                  # noqa: BLE001
        return e
    if dest_tmp.stat().st_size != total:
        return UpdateError(
            f'并发下载大小不符：{dest_tmp.stat().st_size}/{total}')
    _diag(f'  dl parallel OK: {len(ranges)} parts in '
          f'{time.time() - t_start:.1f}s')
    return None


def download_asset(
    info: UpdateInfo,
    dest_dir: Optional[Path] = None,
    token: Optional[str] = None,
    timeout: float = 60.0,
    progress: Optional[Callable[[int, int], None]] = None,
    fetch: Optional[Callable[[str, str, float], bytes]] = None,
    max_retries: int = 4,
) -> Path:
    """下载更新包到临时目录，返回文件路径。

    Args:
        progress: 可选回调 (已下载字节, 总字节)；总字节未知时为 0
    """
    tok = resolve_token(token)
    dest_dir = Path(dest_dir or tempfile.mkdtemp(prefix='afkj_upd_'))
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / (info.asset_name or 'afkj_update.exe')
    # v2.4.2：先写 temp，成功后原子改名 —— 中断绝不留半截成品
    dest_tmp = dest.with_name(dest.name + '.temp')

    # 注入的假 fetch（单测用）：一次拿全量
    if fetch is not None:
        try:
            data = fetch(info.asset_url, tok, timeout)
        except urllib.error.HTTPError as e:
            raise UpdateError(f'下载失败：HTTP {e.code}') from e
        except Exception as e:
            raise UpdateError(f'下载失败：{e}') from e
        if not data:
            raise UpdateError('下载失败：空文件')
        if progress:
            try:
                progress(len(data), len(data))
            except Exception:
                pass
        dest_tmp.write_bytes(data)
        os.replace(dest_tmp, dest)
        return dest

    # 真实下载：**流式分块 + 断点续传重试**（v2.3.2）
    # ────────────────────────────────────────────────────────────────
    # 真机 2026-11-04 13:17 失败：ssl UNEXPECTED_EOF_WHILE_READING
    #   "occurred in violation of protocol" = **代理/CDN 中途断流** ✗
    #   旧实现只下**一次** → 136MB 断在 20% 就整包失败 ✗
    # 现在：失败后用 **HTTP Range 续传**重试（CDN 支持 206 ✓），
    #   最多 max_retries 次；每次都有停滞看门狗，绝不挂死 ✓
    global _SSL_CTX
    if _SSL_CTX is None:
        _SSL_CTX = _ssl_context()
    total = info.size or 0
    # v2.4.2：同版本完整包已存在 → 幂等跳过（AUTO-MAS 式 UpdatePack 缓存）
    if dest.exists() and (not total or dest.stat().st_size == total):
        _diag(f'  update pack already complete: {dest}')
        return dest
    stall_limit = 20.0        # 连续多少秒没收到新数据 → 判定卡死
    total_limit = 1800.0      # 单次下载总时长上限（30 分钟）
    last_err: Optional[Exception] = None

    # v2.4.1：下载也走多通道回退（此前只有 API 走三级，下载裸用默认
    # opener → 真机 2026-11-07 00:51 实锤：系统代理 127.0.0.1:80 对
    # objects.githubusercontent.com 的 CONNECT 隧道回 502 且不落直连
    # → 下载必败）。每项独立 try 保护，任一通则用之。
    dl_openers = []
    for _tag, _pm in (('系统代理', None), ('直连', {})):
        try:
            dl_openers.append((_tag, _build_opener(_pm)))
        except Exception as _e:                          # noqa: BLE001
            _diag(f'  dl opener {_tag} FAIL: {type(_e).__name__}: {_e}')
    try:
        for _p in _probe_local_proxies():
            _proxy = f'http://127.0.0.1:{_p}'
            dl_openers.append(
                (f'本地代理:{_p}',
                 _build_opener({'http': _proxy, 'https': _proxy})))
    except Exception as _e:                              # noqa: BLE001
        _diag(f'  dl probe FAIL: {type(_e).__name__}: {_e}')
    if not dl_openers:      # 全部构造失败 → 保底裸 opener，别没得用
        dl_openers.append(('默认', urllib.request.build_opener()))

    # v2.4.34：大包且 CDN 支持 Range(206) → 并发分块加速
    if total >= _PARALLEL_MIN_SIZE and _probe_range_support(
            info, dl_openers, tok, timeout):
        _diag(f'  dl parallel mode: {total:,} B')
        _perr = _download_parallel(
            info, dest_tmp, dl_openers, tok, timeout, total,
            progress, max_retries)
        if _perr is None:
            os.replace(dest_tmp, dest)
            _diag(f'  dl rename → {dest.name} OK')
            return dest
        _diag(f'  dl parallel FAIL → fallback sequential: {_perr}')
        dest_tmp.unlink(missing_ok=True)

    for attempt in range(1, max(1, max_retries) + 1):
        have = dest_tmp.stat().st_size if dest_tmp.exists() else 0
        if total and have >= total:
            # temp 已完整（上轮下完但没来得及改名）→ 补 rename
            os.replace(dest_tmp, dest)
            break
        headers = _headers(tok)
        if have > 0:
            headers['Range'] = f'bytes={have}-'
        req = urllib.request.Request(info.asset_url, headers=headers)
        done = have
        t_start = time.time()
        t_last = t_start
        last_size = done
        try:
            # 依次尝试各通道（502/拒连/瞬断 → 换下一个；Range 续传
            # 由 `have` 驱动，换通道也能续）
            _resp = None
            _used = ''
            for _tag, _opener in dl_openers:
                try:
                    _resp = _opener.open(req, timeout=timeout)
                    _used = _tag
                    break
                except Exception as _e:                  # noqa: BLE001
                    last_err = _e
                    _diag(f'  dl {_tag}: FAIL '
                          f'{type(_e).__name__}: {_e}')
            if _resp is None:
                raise UpdateError(
                    f'所有下载通道均失败（{last_err}）')
            _diag(f'  dl via {_used} OK（第 {attempt} 轮）')
            with _resp as resp, \
                    open(dest_tmp, 'ab' if have > 0 else 'wb') as fh:
                # 没拿 206（服务器不支持 Range）→ 清空重下
                if have > 0 and getattr(resp, 'status', 200) != 206:
                    fh.close()
                    dest_tmp.unlink(missing_ok=True)
                    done = 0
                    fh = open(dest_tmp, 'wb')
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    now = time.time()
                    if done != last_size:
                        last_size = done
                        t_last = now
                    elif now - t_last > stall_limit:
                        raise UpdateError(
                            f'下载停滞：{stall_limit:.0f}s 无新数据'
                            f'（{done}/{total}）')
                    if now - t_start > total_limit:
                        raise UpdateError(
                            f'下载超时：超过 {total_limit / 60:.0f} 分钟'
                            f'（{done}/{total}）')
                    if progress:
                        try:
                            progress(done, total)
                        except Exception:
                            pass
            if total and done < total:
                # 断流：文件虽然关掉了但不完整 → temp 保留，
                # 下一轮 Range 续传（v2.4.2：绝不动最终路径）
                raise UpdateError(
                    f'连接中断（已下 {done}/{total} 字节）')
            # 下载完整 → 原子改名（Windows 上 replace 可覆盖旧文件）
            os.replace(dest_tmp, dest)
            _diag(f'  dl rename → {dest.name} OK')
            last_err = None
            break
        except Exception as e:
            last_err = e
            if attempt >= max_retries:
                break
            time.sleep(min(3.0, 1.0 * attempt))   # 退避后再试

    if last_err is not None:
        raise UpdateError(f'下载失败（已重试 {max_retries} 次）：{last_err}')
    if not dest.exists() or dest.stat().st_size == 0:
        raise UpdateError('下载失败：空文件')
    if total and dest.stat().st_size != total:
        raise UpdateError(
            f'下载不完整：{dest.stat().st_size}/{total} 字节')

    return dest


@dataclass
class SourceUpdateInfo:
    """源码模式的更新信息（基于 git 提交，不需要 Release/Token）。"""
    local: str      # 本地 HEAD 短 hash
    remote: str     # 远端 main 短 hash
    behind: int     # 落后提交数


GIT_TIMEOUT: float = 30.0


def repo_root() -> Path:
    """项目根目录（源码模式）。"""
    return Path(__file__).resolve().parent.parent


def _git(args: List[str], cwd: Path, timeout: float = GIT_TIMEOUT):
    """执行 git 命令 → (returncode, 输出)。找不到 git 时抛 UpdateError。"""
    try:
        p = subprocess.run(
            ['git'] + args, cwd=str(cwd), capture_output=True,
            timeout=timeout,
            encoding='utf-8', errors='replace',
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        return p.returncode, (p.stdout or '') + (p.stderr or '')
    except FileNotFoundError:
        raise UpdateError('未找到 git（源码模式更新需要安装 Git）') from None
    except subprocess.TimeoutExpired:
        raise UpdateError('git 操作超时（检查网络/代理）') from None


def check_source(timeout: float = 20.0) -> Optional[SourceUpdateInfo]:
    """**源码模式**：比较本地 HEAD 与 GitHub 上的 origin/main。

    Returns:
        None = 已是最新；否则 SourceUpdateInfo
    Raises:
        UpdateError: 非 git 仓库 / 无 git / 网络失败
    """
    root = repo_root()
    if not (root / '.git').exists():
        raise UpdateError('当前不是 git 仓库（源码模式更新需在项目目录内运行）')
    rc, out = _git(['rev-parse', '--short', 'HEAD'], root)
    if rc != 0:
        raise UpdateError(f'读取本地版本失败：{out.strip()[:120]}')
    local = out.strip()
    rc, out = _git(['fetch', '--quiet', 'origin', 'main'], root, timeout)
    if rc != 0:
        raise UpdateError(f'拉取远端失败：{out.strip()[:160]}')
    rc, out = _git(['rev-parse', '--short', 'origin/main'], root)
    if rc != 0:
        raise UpdateError('读取远端版本失败')
    remote = out.strip()
    if remote == local:
        return None
    rc, out = _git(['rev-list', '--count', 'HEAD..origin/main'], root)
    try:
        behind = int(out.strip() or 0)
    except ValueError:
        behind = 0
    if behind <= 0:
        return None
    return SourceUpdateInfo(local=local, remote=remote, behind=behind)


def git_pull(timeout: float = 90.0) -> str:
    """**源码模式**更新：git pull --ff-only（要求工作区干净，绝不覆盖本地改动）。

    Returns:
        一句话结果（成功）
    Raises:
        UpdateError: 有本地改动 / 冲突 / 网络失败
    """
    root = repo_root()
    rc, out = _git(['status', '--porcelain'], root)
    if rc != 0:
        raise UpdateError('读取 git 状态失败')
    if out.strip():
        raise UpdateError('本地有未提交改动，已中止更新（先 commit 或 stash）')
    rc, out = _git(['pull', '--ff-only'], root, timeout)
    if rc != 0:
        raise UpdateError(f'git pull 失败：{out.strip()[:200]}')
    return out.strip() or '已是最新'


def is_frozen() -> bool:
    """是否以打包后的 exe 运行。"""
    return bool(getattr(sys, 'frozen', False))


def current_exe() -> Path:
    """当前可执行文件路径（打包 = exe 本体；源码 = python.exe）。"""
    return Path(sys.executable if is_frozen() else sys.argv[0]).resolve()


# ── 替换脚本（v2.4.15：整模板纯 ASCII）────────────────────────
# 历史坑（按时间序）：
#  v2.3.4  ① "The batch file cannot be found" → 自删太早，cmd 读不到后续行
#          ② "Failed to load Python DLL ...\_MEI407882\python311.dll"
#             → 覆盖/启动太快，新旧 PyInstaller 解包目录互相踩
#          修法：等进程退出后**多等 3 秒**；用 copy /y 不跨盘 move；
#                自删用 (goto) 2>nul & del "%~f0" 先让 cmd 停读本文件
#  v2.4.15 ③ 中文注释与 emoji ⚠️ 让脚本在真机报错（实测复现）：
#            cmd 执行 chcp 65001 后**仍按启动时代码页（GBK）解析后续行**，
#            UTF-8 的中文字节被 GBK 误解 → rem 行断在字符中间，
#            "真机" 被当成命令 → "'真机' 不是内部或外部命令" 黑窗闪一下。
#            故本模板**保持纯 ASCII**（同 tools/launch_source.bat 的约定），
#            错误提示也用英文，路径由 %NEW%/%OLD% 变量展开（中文路径照常显示）。
#            ⚠ 以后改这里：不要引入任何非 ASCII 字符，否则真机复现。
#          另外原文里的 `\_MEI407882` 是无效转义（Python 3.12+ 报
#          SyntaxWarning，未来版本会直接报错），注释里一律写成双反斜杠。
_BAT_TEMPLATE = """@echo off
rem ==================================================================
rem  AFKJ update applier
rem  v2.3.4 base / ascii-only v2.4.15 / parent-wait+retry v2.4.18
rem  Kept ASCII on purpose: cmd parses .bat with the code page active
rem  at launch, so non-ASCII here breaks the rem lines on GBK systems.
rem  Real-machine bugs fixed so far:
rem    1) "The batch file cannot be found" -> self-delete too early
rem    2) "Failed to load Python DLL ...\\\\_MEI407882\\\\python311.dll"
rem       -> copy/start too fast, old and new _MEI dirs collided
rem    3) v2.4.18 "The process cannot access the file because it is
rem       being used by another process" -> a single `copy` ran 3s after
rem       the GUI pid vanished, but the PyInstaller **onefile parent
rem       bootloader** was still deleting _MEI and still mapped the exe.
rem       Fix: also wait for the parent pid, then retry copy up to 60x
rem       (this additionally covers antivirus / indexer holding a handle).
rem    4) delays use `ping -n N 127.0.0.1` instead of `timeout /t N`:
rem       timeout aborts immediately when stdin is redirected, and on
rem       machines whose PATH carries GNU coreutils it resolves to the
rem       wrong binary. ping is shipped with Windows and reads no stdin.
rem ==================================================================
chcp 65001 >nul
setlocal
set "PID={pid}"
set "PPID={ppid}"
set "NEW={new_exe}"
set "OLD={old_exe}"

rem ---- 1) wait for the app process to exit (max 120s) ----
set "N1=0"
:wait_app
tasklist /FI "PID eq %PID%" /NH /FO CSV 2>nul | find "%PID%" >nul
if errorlevel 1 goto wait_parent
ping -n 2 127.0.0.1 >nul
set /a N1=N1+1
if %N1% GEQ 120 goto wait_parent
goto wait_app

rem ---- 2) onefile parent bootloader: still deleting _MEI, still maps exe ----
:wait_parent
if "%PPID%"=="0" goto settle
set "N2=0"
:wait_par
tasklist /FI "PID eq %PPID%" /NH /FO CSV 2>nul | find "%PPID%" >nul
if errorlevel 1 goto settle
ping -n 2 127.0.0.1 >nul
set /a N2=N2+1
if %N2% GEQ 60 goto settle
goto wait_par

:settle
ping -n 3 127.0.0.1 >nul

rem ---- 3) copy with retry: handles may linger (antivirus, indexer) ----
set "TRY=0"
:retry_copy
copy /y "%NEW%" "%OLD%" >nul 2>&1
if not errorlevel 1 goto copy_ok
set /a TRY=TRY+1
if %TRY% GEQ 60 goto copy_fail
ping -n 2 127.0.0.1 >nul
goto retry_copy

:copy_fail
echo [AFKJ] Copy failed after 60 attempts: the old exe is still locked.
echo   from: %NEW%
echo   to  : %OLD%
echo Close the app and any antivirus scan window, then copy the file
echo above manually, or download the release again.
pause
exit /b 1

:copy_ok
del /f /q "%NEW%" >nul 2>&1

rem ---- 4) start the new build ----
rem   IMPORTANT: give it a dedicated TEMP root so PyInstaller unpacks
rem   into a brand-new dir instead of reusing the just-exited _MEI dir.
set "NEWTEMP=%TEMP%\\afkj_run_%RANDOM%"
mkdir "%NEWTEMP%" 2>nul
set "TEMP=%NEWTEMP%"
set "TMP=%NEWTEMP%"
start "" "%OLD%"
ping -n 3 127.0.0.1 >nul

rem ---- 5) self-delete: must (goto) first so cmd stops reading this file,
rem    otherwise "The batch file cannot be found" is printed.
(goto) 2>nul & del "%~f0"
"""


def build_updater_script(new_exe: Path, old_exe: Path,
                         pid: Optional[int] = None,
                         ppid: Optional[int] = None) -> str:
    """生成"等进程退出→覆盖→重启→自删"的 .bat 文本（便于单测）。

    Args:
        pid: 应用进程 PID（默认当前进程）
        ppid: PyInstaller onefile 的**父 bootloader** PID。打包运行时必须
            传 `os.getppid()`：子进程退出后父进程仍要删除 `_MEI` 解包
            目录，期间 exe 映像仍被映射 → 此时 copy 会报
            "file is being used by another process"（真机 v2.4.11 实测）。
            传 0 或 None 表示不等待父进程（源码模式/单测）。
    """
    return _BAT_TEMPLATE.format(
        pid=int(pid if pid is not None else os.getpid()),
        ppid=int(ppid or 0),
        new_exe=str(new_exe),
        old_exe=str(old_exe),
    )


def launch_updater(new_exe: Path, old_exe: Optional[Path] = None,
                   pid: Optional[int] = None) -> Path:
    """启动替换脚本并返回脚本路径。**调用方随后应立即退出进程。**

    Raises:
        UpdateError: 源码模式且未显式指定 old_exe（见下）

    v2.4.15 加固：源码模式下 `current_exe()` 取的是 `sys.argv[0]`，
    也就是 **afk_gui.py 本身**（实测：`python afk_gui.py` 启动时为
    `...\\afkj-automation\\afk_gui.py`）。若在此处误调而不传 old_exe，
    脚本会执行 `copy /y <新exe> afk_gui.py` —— **把源码覆盖成 130MB
    二进制**，且不可恢复。GUI 与 `main()` 虽各自判过 frozen，但那是
    调用方自觉；这里补一道函数级闸门。显式传 old_exe 者视为自担风险
    （测试/工具需要这么用）。
    """
    if old_exe is None and not is_frozen():
        raise UpdateError(
            '自动替换仅对打包后的 exe 生效；源码模式请用 git pull 更新'
            '（或重启程序在界面点「立即更新」）')
    old = Path(old_exe or current_exe())
    # v2.4.18：onefile 的父 bootloader 在子进程退出后还要删 _MEI 目录，
    # 期间 exe 仍被映射 —— 必须一并等它，否则 copy 报"文件被占用"。
    # 源码模式下 getppid() 是 shell/IDE（可能永不退出），故只认 frozen。
    _ppid = 0
    if is_frozen():
        try:
            _ppid = int(os.getppid())
        except Exception:
            _ppid = 0
    script = new_exe.parent / 'afkj_apply_update.bat'
    script.write_text(build_updater_script(new_exe, old, pid, _ppid),
                      encoding='utf-8')
    if sys.platform.startswith('win'):
        subprocess.Popen(
            ['cmd', '/c', 'start', '', str(script)],
            close_fds=True,
            creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0),
        )
    return script


def main(argv: Optional[list] = None) -> int:
    """命令行入口：`python -m afk_bot.updater [--check|--update]`。"""
    args = list(sys.argv[1:] if argv is None else argv)
    update = '--update' in args

    # v2.2.23：**源码模式**走 git（不需要 Release/Token，也不再拉 136MB exe）
    if not is_frozen():
        try:
            info = check_source()
            if info is None:
                print(f'已是最新（源码 {repo_root().name}）')
                return 0
            print(f'远端有新提交：本地 {info.local} → 远端 {info.remote}'
                  f'（落后 {info.behind} 个提交）')
            if not update:
                print('（加 --update 执行 git pull）')
                return 0
            print(git_pull()[-400:])
            print('✅ 已更新，请重启程序生效')
            return 0
        except UpdateError as e:
            print(str(e))
            return 1

    try:
        info = check_latest()
        if info is None:
            from afk_bot.config import VERSION
            print(f'已是最新版（{VERSION}）')
            return 0
        print(f'发现新版本：{info.tag}（{info.asset_name} '
              f'{info.size / 1048576:.1f} MB）')
        if info.notes:
            print('--- 更新说明 ---')
            print(info.notes[:800])
        if not update:
            print('（加 --update 执行下载并安装）')
            return 0
        if not is_frozen():
            print('提示：当前以源码方式运行，建议直接 git pull；'
                  '自动替换仅对打包后的 exe 生效。')
            return 2
        path = download_asset(info)
        print(f'已下载：{path}')
        script = launch_updater(path)
        print(f'即将退出以便替换文件（脚本：{script}）')
        return 0
    except UpdateError as e:
        print(str(e))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
