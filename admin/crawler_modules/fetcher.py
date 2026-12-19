# -*- coding: utf-8 -*-
"""
fetcher.py:
クローラーの HTTP 取得・WAF 遮断・SSL フォールバック・条件付きキャッシュ・レート制限・ログ管理
"""

import http.cookiejar
import json
import os
import random
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

try:
    from admin.utils import (
        decode_html_bytes,
        get_browser_headers,
        normalize_ministry_code,
    )
except ImportError:
    from utils import (
        decode_html_bytes,
        get_browser_headers,
        normalize_ministry_code,
    )

ADMIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGS_DIR = os.path.abspath(os.path.join(ADMIN_DIR, "logs"))
HTTP_CONDITIONAL_CACHE_PATH = os.path.abspath(os.path.join(ADMIN_DIR, ".http_cache.json"))


def _resolve_crawler_attr(name, default):
    """Resolve attribute from crawler facade if loaded so unittest.mock.patch('crawler.xxx') works seamlessly."""
    mod = sys.modules.get("crawler") or sys.modules.get("admin.crawler")
    if mod is not None and hasattr(mod, name):
        return getattr(mod, name)
    return default


def set_default_host_interval(value):
    """Update shared default/minimum host rate-limit interval in-place."""
    global _DEFAULT_HOST_INTERVAL, _MIN_HOST_INTERVAL
    _DEFAULT_HOST_INTERVAL = float(value)
    _MIN_HOST_INTERVAL = _DEFAULT_HOST_INTERVAL


_FALLBACK_HOST_RATE_LIMITS = {
    "www.cas.go.jp": 1.0,
    "cas.go.jp": 1.0,
    "www.kantei.go.jp": 1.0,
    "kantei.go.jp": 1.0,
    "www.meti.go.jp": 8.0,
    "meti.go.jp": 8.0,
    "www.chusho.meti.go.jp": 6.0,
    "chusho.meti.go.jp": 6.0,
    "www.enecho.meti.go.jp": 6.0,
    "enecho.meti.go.jp": 6.0,
    "www.egc.meti.go.jp": 6.0,
    "egc.meti.go.jp": 6.0,
}

_FALLBACK_HOST_MAX_COUNCILS_PER_RUN = {
    "www.meti.go.jp": 3,
    "www.chusho.meti.go.jp": 3,
    "www.enecho.meti.go.jp": 3,
    "www.egc.meti.go.jp": 2,
}

_FALLBACK_HOST_MAX_SUBPAGES_PER_COUNCIL = {
    "www.meti.go.jp": 2,
    "www.chusho.meti.go.jp": 2,
    "www.enecho.meti.go.jp": 2,
    "www.egc.meti.go.jp": 2,
}

HOST_MAX_COUNCILS_PER_RUN = dict(_FALLBACK_HOST_MAX_COUNCILS_PER_RUN)

HOST_MAX_SUBPAGES_PER_COUNCIL = dict(_FALLBACK_HOST_MAX_SUBPAGES_PER_COUNCIL)

_RATE_LIMIT_LOCK = threading.Lock()

_LAST_REQUEST_TIME_BY_HOST = {}

_DEFAULT_HOST_INTERVAL = 0.5  # 同一ホストへの最低アクセス間隔（秒）（AGENTS.md ルール9: 0.35秒以上のレートリミット遵守）

_MIN_HOST_INTERVAL = _DEFAULT_HOST_INTERVAL  # 後方互換用

HOST_RATE_LIMITS = dict(_FALLBACK_HOST_RATE_LIMITS)

_SSL_CONTEXT = None

_SSL_FALLBACK_CONTEXT = None

_thread_local = threading.local()

_ACTIVE_LOG_HANDLES = []

_LOG_HANDLE_LOCK = threading.Lock()

_waf_blocked_ministries = set()

_waf_blocked_hosts = set()

_waf_host_consecutive_failures = {}

WAF_HOST_BLOCK_THRESHOLD = 3

_WAF_BLOCK_LOCK = threading.Lock()

_WARP_ARCHIVE_HOSTS = ("warp.ndl.go.jp", "warp.da.ndl.go.jp")

_RUN_HTML_CACHE = {}

_RUN_HTML_CACHE_MAX_SIZE = 2000

_RUN_HTML_CACHE_LOCK = threading.Lock()

_HTTP_CONDITIONAL_CACHE = {}

_HTTP_CONDITIONAL_CACHE_MAX_SIZE = 500

_HTTP_CONDITIONAL_CACHE_LOCK = threading.Lock()

_HOST_COOKIE_JARS = {}

_HOST_COOKIE_LOCK = threading.Lock()

def init_crawler_logfile():
    """admin/logs/ ディレクトリに日時付きログファイルと latest ログファイルを初期化してファイルオブジェクトを返す"""
    try:
        os.makedirs(LOGS_DIR, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_filename = f"crawler_{ts}.log"
        log_filepath = os.path.join(LOGS_DIR, log_filename)
        latest_filepath = os.path.join(LOGS_DIR, "crawler_latest.log")
        
        log_f = open(log_filepath, "a", encoding="utf-8")
        latest_f = open(latest_filepath, "w", encoding="utf-8")
        return log_f, latest_f, log_filepath, latest_filepath
    except Exception as e:
        print(f"[WARN] Failed to initialize log file: {e}", file=sys.stderr)
        return None, None, "", ""

def register_crawler_logfile(file_handle):
    """Drop 137: アクティブなクロールログファイルを登録し、fetch_url 等の全ログ透過性を保証する"""
    with _LOG_HANDLE_LOCK:
        if file_handle and file_handle not in _ACTIVE_LOG_HANDLES:
            _ACTIVE_LOG_HANDLES.append(file_handle)

def unregister_crawler_logfile(file_handle):
    """Drop 137: クロール完了時にログファイル登録を解除する"""
    with _LOG_HANDLE_LOCK:
        if file_handle in _ACTIVE_LOG_HANDLES:
            _ACTIVE_LOG_HANDLES.remove(file_handle)

def safe_emit_log(msg):
    """
    CR-18: stdout への出力時に OSError（BrokenPipe / [Errno 22] 等）や
    UnicodeEncodeError が発生しても上位に伝播させず、安全にフォールバック・抑制する。
    Drop 137: 登録されたアクティブなログファイル（crawler_*.log, crawler_latest.log）
    にもタイムスタンプ付きで自動書き込み・フラッシュを行い、ログ透過性を保証する。
    """
    try:
        print(msg)
    except (OSError, UnicodeEncodeError):
        try:
            enc = getattr(sys.stdout, 'encoding', None) or 'utf-8'
            sys.stdout.write(msg.encode(enc, errors='replace').decode(enc) + '\n')
            sys.stdout.flush()
        except Exception:
            pass

    with _LOG_HANDLE_LOCK:
        if _ACTIVE_LOG_HANDLES:
            now_ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            log_line = f"[{now_ts}] {msg}\n"
            for handle in list(_ACTIVE_LOG_HANDLES):
                try:
                    handle.write(log_line)
                    handle.flush()
                except Exception:
                    pass

def _get_host_interval(host):
    """ホストごとの適正アクセス間隔（秒）を取得する（CR-49: 完全一致および最長ドメインサフィックス優先）"""
    if not host:
        return _DEFAULT_HOST_INTERVAL
    if host in HOST_RATE_LIMITS:
        return HOST_RATE_LIMITS[host]
    for domain, interval in sorted(HOST_RATE_LIMITS.items(), key=lambda kv: len(kv[0]), reverse=True):
        if host.endswith('.' + domain):
            return interval
    return _DEFAULT_HOST_INTERVAL

def _get_host_subpage_budget(url_or_host):
    """WAF厳格ホストにおける1会議体あたり最大サブページ探索件数を取得する"""
    host = _normalize_waf_host(url_or_host)
    if not host or not HOST_MAX_SUBPAGES_PER_COUNCIL:
        return None
    if host in HOST_MAX_SUBPAGES_PER_COUNCIL:
        return HOST_MAX_SUBPAGES_PER_COUNCIL[host]
    for domain, limit in sorted(HOST_MAX_SUBPAGES_PER_COUNCIL.items(), key=lambda kv: len(kv[0]), reverse=True):
        if host.endswith('.' + domain):
            return limit
    return None

def apply_host_rotation_budget(targets, crawl_statuses=None, host_budgets=None):
    """
    WAF厳格ホストごとに1実行あたりの最大巡回会議体数を制限し、
    前回クロール時刻 (lastAttempt) が古い順（未巡回優先）で分割ローテーション選出する。
    """
    if not targets or not isinstance(host_budgets, dict) or not host_budgets:
        return list(targets or [])

    norm_budgets = {
        str(k).lower().strip(): int(v)
        for k, v in host_budgets.items()
        if k and isinstance(v, (int, float)) and int(v) >= 1
    }
    if not norm_budgets:
        return list(targets)

    statuses = crawl_statuses if isinstance(crawl_statuses, dict) else {}

    def _match_budget_key(target):
        host = _normalize_waf_host(target.get("url") or target.get("officialUrl") or "")
        if not host:
            return None
        if host in norm_budgets:
            return host
        for domain in sorted(norm_budgets.keys(), key=len, reverse=True):
            if host.endswith('.' + domain):
                return domain
        return None

    indices_by_bkey = {}
    unbudgeted_indices = set()
    for idx, t in enumerate(targets):
        bkey = _match_budget_key(t)
        if bkey is None:
            unbudgeted_indices.add(idx)
        else:
            indices_by_bkey.setdefault(bkey, []).append(idx)

    allowed_indices = set(unbudgeted_indices)
    for bkey, idx_list in indices_by_bkey.items():
        budget = norm_budgets[bkey]
        if len(idx_list) <= budget:
            allowed_indices.update(idx_list)
        else:
            ranked = sorted(
                idx_list,
                key=lambda i: (
                    str((statuses.get(targets[i].get("id"), {}) or {}).get("lastAttempt") or ""),
                    i,
                )
            )
            allowed_indices.update(ranked[:budget])

    return [t for idx, t in enumerate(targets) if idx in allowed_indices]

def _rate_limit_host(host):
    """
    同一ホストへの過密アクセス防止（CR-21, CR-26, CR-49: ランダムジッター付きスレッドセーフ動的レートリミット）。
    ロック内では予約時刻のみを更新し、実際の sleep はロック外で行うため、
    異なるホストへのアクセスは一切ブロックされず完全並行で実行される。
    """
    if not host:
        return
    sleep_needed = 0.0
    base_interval = _resolve_crawler_attr('_get_host_interval', _get_host_interval)(host)
    jitter = random.uniform(0.0, min(1.5, base_interval * 0.35))
    interval = max(_MIN_HOST_INTERVAL, base_interval + jitter)
    with _RATE_LIMIT_LOCK:
        now_t = time.time()
        last_t = _LAST_REQUEST_TIME_BY_HOST.get(host, 0.0)
        elapsed = now_t - last_t
        if elapsed < interval:
            sleep_needed = interval - elapsed
            _LAST_REQUEST_TIME_BY_HOST[host] = now_t + sleep_needed
        else:
            _LAST_REQUEST_TIME_BY_HOST[host] = now_t

    if sleep_needed > 0:
        time.sleep(sleep_needed)

def _get_ssl_context():
    global _SSL_CONTEXT
    if _SSL_CONTEXT is not None:
        return _SSL_CONTEXT
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    _SSL_CONTEXT = ctx
    return _SSL_CONTEXT

def _get_ssl_fallback_context():
    global _SSL_FALLBACK_CONTEXT
    if _SSL_FALLBACK_CONTEXT is not None:
        return _SSL_FALLBACK_CONTEXT
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    _SSL_FALLBACK_CONTEXT = ctx
    return _SSL_FALLBACK_CONTEXT

def is_waf_challenge(html_or_bytes, status_code=200):
    """AWS WAF / Cloudflare 等の JavaScript チャレンジ画面を検知する（CR-43）"""
    if not html_or_bytes:
        return False
    if status_code == 202:
        return True
    if isinstance(html_or_bytes, bytes):
        lower = html_or_bytes.lower()
        return (b'awswafcookie' in lower or b'aws-waf' in lower or
                b'challenge-error-text' in lower or b'challenge-running' in lower or
                b'cf-browser-verification' in lower)
    else:
        lower = html_or_bytes.lower()
        return ('awswafcookie' in lower or 'aws-waf' in lower or
                'challenge-error-text' in lower or 'challenge-running' in lower or
                'cf-browser-verification' in lower)

def is_s3_or_cdn_not_found(status_code, body_bytes=b"", body_text=""):
    """
    Drop 137: Amazon S3 / CloudFront 等がオブジェクト不存在時に 403 Forbidden を返すケース
    （擬似403）やエラーページを検知し、一時的なアクセス遮断ではなく恒久的な Not Found (404)
    として判定する。
    """
    if status_code not in (403, 404):
        return False
    check_targets = []
    if body_text:
        check_targets.append(body_text.lower())
    if body_bytes:
        try:
            check_targets.append(body_bytes.decode('utf-8', errors='replace').lower())
        except Exception:
            pass
    keywords = [
        "指定されたページまたはファイルは存在しません",
        "指定されたページは見つかりませんでした",
        "指定されたページは存在しません",
        "ページが見つかりません",
        "お探しのページは見つかりませんでした",
        "nosuchkey",
        "404 not found", "<title>404 not found",
        "<title>not found</title>",
    ]
    for text in check_targets:
        for kw in keywords:
            if kw in text:
                return True
    return False

def is_warp_archive_url(url):
    """Drop 150: 国立国会図書館 WARP 凍結アーカイブURLであるかを判定する"""
    if not url:
        return False
    try:
        host = urllib.parse.urlparse(str(url)).netloc.lower()
    except Exception:
        return False
    if not host:
        return False
    return any(host == wh or host.endswith("." + wh) for wh in _WARP_ARCHIVE_HOSTS)

def _normalize_cache_url(url):
    """キャッシュキー正規化のため URL 末尾の #anchor フラグメントを除去する"""
    if not url:
        return ""
    try:
        return urllib.parse.urldefrag(str(url))[0]
    except Exception:
        return str(url).split('#', 1)[0]

def _get_host_cookie_jar(host):
    """ホスト単位の CookieJar セッションを取得・生成する（スレッドセーフ）"""
    norm_host = _normalize_waf_host(host)
    if not norm_host:
        return None
    with _HOST_COOKIE_LOCK:
        jar = _HOST_COOKIE_JARS.get(norm_host)
        if jar is None:
            jar = http.cookiejar.CookieJar()
            _HOST_COOKIE_JARS[norm_host] = jar
        return jar

def _store_run_html_cache(cache_key, html):
    """同一巡回内の HTML キャッシュへ保存する（上限超過時は最古エントリを破棄）"""
    if not cache_key or not html:
        return
    with _RUN_HTML_CACHE_LOCK:
        if cache_key not in _RUN_HTML_CACHE and len(_RUN_HTML_CACHE) >= _RUN_HTML_CACHE_MAX_SIZE:
            try:
                oldest_key = next(iter(_RUN_HTML_CACHE))
                _RUN_HTML_CACHE.pop(oldest_key, None)
            except StopIteration:
                pass
        _RUN_HTML_CACHE[cache_key] = html

def _extract_valid_conditional_headers(resp_headers):
    """レスポンスヘッダーから妥当な ETag / Last-Modified を抽出する"""
    etag = ""
    last_mod = ""
    if resp_headers is None:
        return etag, last_mod
    try:
        raw_etag = resp_headers.get('ETag') or resp_headers.get('etag') or ''
    except Exception:
        raw_etag = ''
    if isinstance(raw_etag, str):
        cand = raw_etag.strip()
        if cand and not cand.lower().startswith(('text/', 'application/', 'multipart/', 'image/')):
            etag = cand
    try:
        raw_lm = resp_headers.get('Last-Modified') or resp_headers.get('last-modified') or ''
    except Exception:
        raw_lm = ''
    if isinstance(raw_lm, str):
        cand_lm = raw_lm.strip()
        if cand_lm and ('GMT' in cand_lm or ',' in cand_lm) and not cand_lm.lower().startswith(('text/', 'application/', 'multipart/', 'image/')):
            last_mod = cand_lm
    return etag, last_mod

def reset_fetch_caches():
    """同一巡回内の HTML キャッシュ・条件付き GET キャッシュ・ホスト Cookie セッションを初期化する"""
    with _RUN_HTML_CACHE_LOCK:
        _RUN_HTML_CACHE.clear()
    with _HTTP_CONDITIONAL_CACHE_LOCK:
        _HTTP_CONDITIONAL_CACHE.clear()
    with _HOST_COOKIE_LOCK:
        _HOST_COOKIE_JARS.clear()

def load_http_conditional_cache(cache_path=None):
    """前回の ETag / Last-Modified / HTML キャッシュをディスクからロードする"""
    target_path = cache_path or HTTP_CONDITIONAL_CACHE_PATH
    if not target_path or not os.path.exists(target_path):
        return 0
    try:
        with open(target_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        if not isinstance(payload, dict):
            return 0
        loaded = 0
        with _HTTP_CONDITIONAL_CACHE_LOCK:
            for k, v in payload.items():
                if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("html"), str):
                    if v.get("etag") or v.get("last_modified"):
                        _HTTP_CONDITIONAL_CACHE[k] = {
                            "etag": str(v.get("etag", "") or ""),
                            "last_modified": str(v.get("last_modified", "") or ""),
                            "html": v["html"],
                            "updated_at": float(v.get("updated_at", 0.0) or 0.0),
                        }
                        loaded += 1
        return loaded
    except Exception:
        return 0

def save_http_conditional_cache(cache_path=None):
    """条件付き GET キャッシュ（直近 500 件）をアトミック書き込みでディスク保存する"""
    target_path = cache_path or HTTP_CONDITIONAL_CACHE_PATH
    if not target_path:
        return False
    try:
        with _HTTP_CONDITIONAL_CACHE_LOCK:
            items = sorted(
                _HTTP_CONDITIONAL_CACHE.items(),
                key=lambda kv: float(kv[1].get("updated_at", 0.0)),
                reverse=True,
            )[:_HTTP_CONDITIONAL_CACHE_MAX_SIZE]
            snapshot = {k: v for k, v in items}
        if not snapshot:
            return True
        parent_dir = os.path.dirname(target_path)
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
        tmp_path = f"{target_path}.tmp.{os.getpid()}.{threading.get_ident()}"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, ensure_ascii=False)
        for attempt in range(5):
            try:
                os.replace(tmp_path, target_path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05)
        return True
    except Exception:
        return False

def _normalize_waf_host(url_or_host):
    """URL またはホスト文字列から正規化ホスト名 (netloc) を抽出する"""
    if not url_or_host:
        return ""
    s = str(url_or_host).strip()
    if "://" in s:
        try:
            return urllib.parse.urlparse(s).netloc.lower()
        except Exception:
            return ""
    return s.split("/")[0].lower()

def reset_waf_blocked_ministries():
    """クロール開始時に WAF CHALLENGE BLOCKED による省庁・ホスト遮断状態およびフェッチキャッシュを初期化する"""
    with _WAF_BLOCK_LOCK:
        _waf_blocked_ministries.clear()
        _waf_blocked_hosts.clear()
        _waf_host_consecutive_failures.clear()
    reset_fetch_caches()

def is_host_waf_blocked(url_or_host):
    """Drop 150: 指定ホストが WAF CHALLENGE BLOCKED により遮断済みか判定する"""
    host = _normalize_waf_host(url_or_host)
    if not host:
        return False
    with _WAF_BLOCK_LOCK:
        return host in _waf_blocked_hosts

def record_host_waf_challenge(url_or_host, threshold=None):
    """Drop 150: ホスト単位で WAF 連続失敗をカウントし、閾値到達時のみ該当ホストを遮断する"""
    host = _normalize_waf_host(url_or_host)
    if not host:
        return False
    eff_threshold = WAF_HOST_BLOCK_THRESHOLD if threshold is None else max(1, int(threshold))
    newly_blocked = False
    count = 0
    with _WAF_BLOCK_LOCK:
        count = _waf_host_consecutive_failures.get(host, 0) + 1
        _waf_host_consecutive_failures[host] = count
        if count >= eff_threshold and host not in _waf_blocked_hosts:
            _waf_blocked_hosts.add(host)
            newly_blocked = True
        is_blocked = host in _waf_blocked_hosts
    if newly_blocked:
        safe_emit_log(
            f"  -> 🚫 [WAF HOST BLOCK] ホスト {host} で連続 {count} 回 [WAF CHALLENGE BLOCKED] を検知したため、"
            f"以降の同一ホストへのアクセスを停止します。"
        )
    return is_blocked

def clear_host_waf_failures(url_or_host):
    """Drop 150: 通信成功時に該当ホストの連続 WAF 失敗カウントをリセットする"""
    host = _normalize_waf_host(url_or_host)
    if not host:
        return
    with _WAF_BLOCK_LOCK:
        _waf_host_consecutive_failures.pop(host, None)

def get_waf_blocked_hosts():
    """Drop 150: 現在 WAF 遮断中のホスト一覧を返す"""
    with _WAF_BLOCK_LOCK:
        return sorted(_waf_blocked_hosts)

def _resolve_ministry_for_fetch(url=None, ministry=None):
    """fetch_url 呼び出し元コンテキストから対象省庁コードを解決する"""
    raw = ministry or getattr(_thread_local, 'current_ministry', None)
    if not raw:
        return ""
    return normalize_ministry_code(raw)

def mark_ministry_waf_blocked(ministry_code):
    """WAF CHALLENGE BLOCKED が発生した省庁を記録し、以降の同省庁アクセスを遮断する"""
    if not ministry_code:
        return
    norm_min = normalize_ministry_code(ministry_code)
    if not norm_min:
        return
    with _WAF_BLOCK_LOCK:
        newly_blocked = norm_min not in _waf_blocked_ministries
        _waf_blocked_ministries.add(norm_min)
    if newly_blocked:
        safe_emit_log(
            f"  -> 🚫 [WAF MINISTRY BLOCK] 省庁 {norm_min} で [WAF CHALLENGE BLOCKED] を検知したため、"
            f"以降は同一省庁へのアクセスを停止します。"
        )

def is_ministry_waf_blocked(ministry_code):
    """指定省庁が現在のクロール実行中に WAF CHALLENGE BLOCKED で遮断済みか判定する"""
    if not ministry_code:
        return False
    norm_min = normalize_ministry_code(ministry_code)
    if not norm_min:
        return False
    with _WAF_BLOCK_LOCK:
        return norm_min in _waf_blocked_ministries

def get_waf_blocked_ministries():
    """現在 WAF 遮断中の省庁コード一覧を返す"""
    with _WAF_BLOCK_LOCK:
        return sorted(_waf_blocked_ministries)

def _fetch_with_curl(url, timeout=12):
    """curl.exe を使用して WAF/Cloudflare 保護サイト等から HTML をフォールバック取得する"""
    try:
        curl_bin = shutil.which('curl') or shutil.which('curl.exe') or 'curl'
        cmd = [
            curl_bin, '-s', '-L',
            '-A', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
            '-H', 'Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
            '-H', 'Accept-Language: ja,en-US;q=0.9,en;q=0.8',
            '-H', 'Upgrade-Insecure-Requests: 1',
            '-H', 'Sec-Fetch-Dest: document',
            '-H', 'Sec-Fetch-Mode: navigate',
            '-H', 'Sec-Fetch-Site: none',
            '-H', 'Sec-Fetch-User: ?1',
            '--max-time', str(timeout),
            url
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout + 3)
        if res.returncode == 0 and res.stdout:
            # 正常なHTMLか判定（Cloudflare / AWS WAF challenge ページ等を除外）
            if b'<html' in res.stdout.lower() and not is_waf_challenge(res.stdout):
                return decode_html_bytes(res.stdout, 'text/html; charset=utf-8')
    except Exception as e:
        safe_emit_log(f"  -> 🔴 [CURL FALLBACK ERROR] {url}: {e}")
    return None

def fetch_url(url, timeout=12, max_retries=1, retry_count=0, ministry=None, referer=None, use_cache=True):
    parsed_url = urllib.parse.urlparse(url)
    if parsed_url.scheme not in ("http", "https"):
        safe_emit_log(f"[ERROR] Invalid scheme: {url}")
        _thread_local.last_fetch_error = f"Invalid scheme: {url}"
        return None

    host = parsed_url.netloc.lower()
    if host and is_host_waf_blocked(host):
        _thread_local.last_fetch_error = f"WAF Blocked Skip (Host {host}): {url}"
        return None

    min_code = _resolve_ministry_for_fetch(url=url, ministry=ministry)
    if min_code and is_ministry_waf_blocked(min_code):
        _thread_local.last_fetch_error = f"WAF Blocked Skip (Ministry {min_code}): {url}"
        return None

    cache_key = _normalize_cache_url(url)
    # 対策1: 同一巡回内のHTMLキャッシュ（#anchor フラグメントを除去した同一親URLを再フェッチしない）
    if use_cache and retry_count == 0 and cache_key:
        with _RUN_HTML_CACHE_LOCK:
            cached_run_html = _RUN_HTML_CACHE.get(cache_key)
        if cached_run_html is not None:
            _thread_local.last_fetch_error = None
            return cached_run_html

    # CR-21, CR-26, CR-49: 同一ホストへの過密アクセス防止（ランダムジッター付きスレッドセーフ動的レートリミット）
    _rate_limit_host(host)

    headers = get_browser_headers()
    headers["Connection"] = "keep-alive"

    # 対策4: サブページ遷移時の自然な Referer / Sec-Fetch-Site 付与
    if referer:
        clean_ref = _normalize_cache_url(referer)
        if clean_ref:
            headers["Referer"] = clean_ref
            try:
                ref_parsed = urllib.parse.urlparse(clean_ref)
                if (ref_parsed.scheme, ref_parsed.netloc.lower()) == (parsed_url.scheme, host):
                    headers["Sec-Fetch-Site"] = "same-origin"
                else:
                    headers["Sec-Fetch-Site"] = "cross-site"
            except Exception:
                pass

    # 対策2: 条件付き GET ヘッダー（If-None-Match / If-Modified-Since）の付与
    if use_cache and cache_key:
        with _HTTP_CONDITIONAL_CACHE_LOCK:
            cond_entry = _HTTP_CONDITIONAL_CACHE.get(cache_key)
        if cond_entry and cond_entry.get("html"):
            if cond_entry.get("etag"):
                headers["If-None-Match"] = cond_entry["etag"]
            if cond_entry.get("last_modified"):
                headers["If-Modified-Since"] = cond_entry["last_modified"]

    req = urllib.request.Request(url, headers=headers)
    # 対策4: 同一ホスト内の Cookie セッション維持
    cookie_jar = _get_host_cookie_jar(host) if host else None
    if cookie_jar is not None:
        with _HOST_COOKIE_LOCK:
            try:
                cookie_jar.add_cookie_header(req)
            except Exception:
                pass

    ctx = _get_ssl_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as response:
            if cookie_jar is not None:
                with _HOST_COOKIE_LOCK:
                    try:
                        cookie_jar.extract_cookies(response, req)
                    except Exception:
                        pass
            resp_headers = getattr(response, 'headers', None)
            content_type = resp_headers.get('Content-Type', '') if resp_headers else ''
            raw_bytes = response.read()
            html = decode_html_bytes(raw_bytes, content_type)
            resp_status = getattr(response, 'status', 200)
            if is_waf_challenge(html, resp_status):
                # 対策5: HTTP 202 (AWS WAF Challenge) 検知時は待機リトライ・curlフォールバックを行わず即時サーキットブレーカー停止
                if resp_status == 202:
                    safe_emit_log(
                        f"  -> 🔴 [WAF 202 CIRCUIT BREAKER] {url}: HTTP 202 WAFチャレンジを検知したため即時停止し、"
                        f"ホスト({host})への後続アクセスを遮断します"
                    )
                    _thread_local.last_fetch_error = f"WAF 202 Challenge: {url}"
                    if host:
                        record_host_waf_challenge(host, threshold=1)
                    return None
                # HTTP 202 以外の JS チャレンジ画面検知時の curl フォールバック試行
                curl_html = _resolve_crawler_attr('_fetch_with_curl', _fetch_with_curl)(url, timeout=timeout)
                if curl_html:
                    safe_emit_log(f"  -> 🟢 [WAF CURL FALLBACK] {url}: curl.exe による WAF チャレンジ突破に成功しました")
                    clear_host_waf_failures(host)
                    _thread_local.last_fetch_error = None
                    if use_cache and cache_key:
                        _store_run_html_cache(cache_key, curl_html)
                    return curl_html
                safe_emit_log(f"  -> 🔴 [WAF CHALLENGE BLOCKED] {url}: AWS/Cloudflare WAF challenge screen detected (Status: {resp_status})")
                _thread_local.last_fetch_error = f"WAF Challenge Blocked (Status {resp_status}): {url}"
                if host:
                    record_host_waf_challenge(host)
                return None

            clear_host_waf_failures(host)
            _thread_local.last_fetch_error = None
            if use_cache and cache_key and html:
                _store_run_html_cache(cache_key, html)
                etag, last_mod = _extract_valid_conditional_headers(resp_headers)
                if etag or last_mod:
                    with _HTTP_CONDITIONAL_CACHE_LOCK:
                        _HTTP_CONDITIONAL_CACHE[cache_key] = {
                            "etag": etag,
                            "last_modified": last_mod,
                            "html": html,
                            "updated_at": time.time(),
                        }
            return html
    except urllib.error.HTTPError as e:
        # 対策2: HTTP 304 Not Modified の処理（キャッシュ済みHTMLを再利用）
        if e.code == 304:
            if use_cache and cache_key:
                with _HTTP_CONDITIONAL_CACHE_LOCK:
                    cond_entry = _HTTP_CONDITIONAL_CACHE.get(cache_key)
                    cached_html = cond_entry.get("html") if cond_entry else None
                    if cond_entry:
                        cond_entry["updated_at"] = time.time()
                if cached_html:
                    _store_run_html_cache(cache_key, cached_html)
                    clear_host_waf_failures(host)
                    _thread_local.last_fetch_error = None
                    return cached_html
            if retry_count < max_retries:
                return fetch_url(
                    url, timeout=timeout, max_retries=max_retries, retry_count=retry_count + 1,
                    ministry=min_code, referer=referer, use_cache=False
                )

        err_body = b""
        try:
            err_body = e.read()
        except Exception:
            pass

        # Drop 137: Amazon S3 擬似403 の即時判定（不要な2.5秒リトライおよび curl フォールバックを即座にバイパス）
        if is_s3_or_cdn_not_found(e.code, body_bytes=err_body):
            safe_emit_log(f"  -> 🔴 [HTTP ERROR 404 (S3 403)] {url}: ページが存在しません (S3/CloudFront AccessDenied/NoSuchKey)")
            _thread_local.last_fetch_error = f"HTTP 404 (S3 403 Not Found): {url}"
            return None

        # CR-48: 403/429 でのクールダウンリトライ
        if e.code in (403, 429) and retry_count < max_retries and ('.go.jp' in host):
            safe_emit_log(f"  -> ⚠️ [HTTP {e.code}] {url}: 一時遮断検知。待機(2.5s)後に自動リトライします...")
            time.sleep(2.5)
            retry_res = fetch_url(
                url, timeout=timeout, max_retries=max_retries, retry_count=retry_count + 1,
                ministry=min_code, referer=referer, use_cache=use_cache
            )
            if retry_res:
                _thread_local.last_fetch_error = None
                return retry_res
        # WAF/Cloudflare (403) 等での curl.exe フォールバック
        if e.code in (403, 429, 503):
            curl_html = _resolve_crawler_attr('_fetch_with_curl', _fetch_with_curl)(url, timeout=timeout)
            if curl_html:
                _thread_local.last_fetch_error = None
                if use_cache and cache_key:
                    _store_run_html_cache(cache_key, curl_html)
                return curl_html
        safe_emit_log(f"  -> 🔴 [HTTP ERROR {e.code}] {url}: {e.reason}")
        _thread_local.last_fetch_error = f"HTTP {e.code} {e.reason}: {url}"
        return None
    except (ssl.SSLCertVerificationError, urllib.error.URLError) as e:
        # 行政ドメインでのSSL証明書検証エラー時のみフォールバック試行
        if ".go.jp" in host or "warp.da.ndl.go.jp" in host or "cao.go.jp" in host:
            try:
                fb_ctx = _get_ssl_fallback_context()
                with urllib.request.urlopen(req, timeout=timeout, context=fb_ctx) as response:
                    if cookie_jar is not None:
                        with _HOST_COOKIE_LOCK:
                            try:
                                cookie_jar.extract_cookies(response, req)
                            except Exception:
                                pass
                    resp_headers = getattr(response, 'headers', None)
                    content_type = resp_headers.get('Content-Type', '') if resp_headers else ''
                    raw_bytes = response.read()
                    html = decode_html_bytes(raw_bytes, content_type)
                    resp_status = getattr(response, 'status', 200)
                    if is_waf_challenge(html, resp_status):
                        if resp_status == 202:
                            safe_emit_log(
                                f"  -> 🔴 [WAF 202 CIRCUIT BREAKER] {url}: HTTP 202 WAFチャレンジを検知したため即時停止し、"
                                f"ホスト({host})への後続アクセスを遮断します"
                            )
                            _thread_local.last_fetch_error = f"WAF 202 Challenge: {url}"
                            if host:
                                record_host_waf_challenge(host, threshold=1)
                            return None
                        _thread_local.last_fetch_error = f"WAF Challenge Blocked (Status {resp_status}): {url}"
                        if host:
                            record_host_waf_challenge(host)
                        return None
                    clear_host_waf_failures(host)
                    _thread_local.last_fetch_error = None
                    if use_cache and cache_key and html:
                        _store_run_html_cache(cache_key, html)
                    return html
            except Exception as fb_e:
                curl_html = _resolve_crawler_attr('_fetch_with_curl', _fetch_with_curl)(url, timeout=timeout)
                if curl_html:
                    _thread_local.last_fetch_error = None
                    if use_cache and cache_key:
                        _store_run_html_cache(cache_key, curl_html)
                    return curl_html
                safe_emit_log(f"  -> 🔴 [FETCH ERROR (SSL FB)] {url}: {fb_e}")
                _thread_local.last_fetch_error = f"FETCH ERROR (SSL FB): {fb_e}"
                return None
        curl_html = _resolve_crawler_attr('_fetch_with_curl', _fetch_with_curl)(url, timeout=timeout)
        if curl_html:
            _thread_local.last_fetch_error = None
            if use_cache and cache_key:
                _store_run_html_cache(cache_key, curl_html)
            return curl_html
        safe_emit_log(f"  -> 🔴 [FETCH ERROR] {url}: {e}")
        _thread_local.last_fetch_error = f"FETCH ERROR: {e}"
        return None
    except Exception as e:
        curl_html = _resolve_crawler_attr('_fetch_with_curl', _fetch_with_curl)(url, timeout=timeout)
        if curl_html:
            _thread_local.last_fetch_error = None
            if use_cache and cache_key:
                _store_run_html_cache(cache_key, curl_html)
            return curl_html
        safe_emit_log(f"  -> 🔴 [FETCH ERROR] {url}: {e}")
        _thread_local.last_fetch_error = f"FETCH ERROR: {e}"
        return None

