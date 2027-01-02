# -*- coding: utf-8 -*-
"""
testing/suites/syntax_and_links.py
==================================
第1層 (L1): コード構文・命名規約・ネットワークリンク疎通確認
第2層 (L2): UI表示・JavaScript 実行時クラッシュ・TDZ・全画面描画検証
"""

import ast
import json
import os
import re
import shutil
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from pathlib import Path

TESTING_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(TESTING_DIR)
ADMIN_DIR = os.path.join(PROJECT_ROOT, "admin")
for p in (ADMIN_DIR, TESTING_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from utils import get_browser_headers


class DivBalanceChecker(HTMLParser):
    """HTML 内の <div> タグの対応関係とネストバランスを検証（コメント・スクリプト内文字列を安全に除外）"""

    def __init__(self):
        super().__init__()
        self.open_count = 0
        self.close_count = 0
        self.depth = 0
        self.underflow = False

    def handle_starttag(self, tag, attrs):
        if tag.lower() == 'div':
            self.open_count += 1
            self.depth += 1

    def handle_endtag(self, tag):
        if tag.lower() == 'div':
            self.close_count += 1
            self.depth -= 1
            if self.depth < 0:
                self.underflow = True


def get_node_command():
    """Node.js 実行バイナリのパスを安全かつ汎用的に解決する"""
    cmd = shutil.which("node")
    if cmd:
        return cmd
    candidates = [
        r"C:\Program Files\nodejs\node.exe",
        r"C:\Program Files (x86)\nodejs\node.exe",
        r"D:\Programs\nodejs\node.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\node\node.exe"),
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return "node"


def check_js_syntax(code, file_path=""):
    """JS の文法エラーを精密検証"""
    node_cmd = get_node_command()
    if node_cmd:
        try:
            if file_path and os.path.isfile(file_path):
                res = subprocess.run(
                    [node_cmd, "--check", file_path],
                    capture_output=True, text=True, encoding='utf-8', errors='replace',
                )
            else:
                res = subprocess.run(
                    [node_cmd, "--check"],
                    input=code, capture_output=True, text=True, encoding='utf-8', errors='replace',
                )
            if res.returncode == 0:
                return True, "Node.js Syntax OK"
            err_msg = res.stderr.strip().splitlines()[0] if res.stderr else "Node.js Syntax error"
            return False, f"Node.js SyntaxError: {err_msg}"
        except Exception:
            pass

    pattern = r"//.*|/\*[\s\S]*?\*/|'(?:\\.|[\s\S])*?'|\"(?:\\.|[\s\S])*?\"|`(?:\\.|[\s\S])*?`"
    cleaned_code = re.sub(pattern, '', code)

    parens = cleaned_code.count('(') - cleaned_code.count(')')
    curlies = cleaned_code.count('{') - cleaned_code.count('}')
    squares = cleaned_code.count('[') - cleaned_code.count(']')

    if parens != 0 or curlies != 0 or squares != 0:
        return False, f"JavaScript 括弧の数不一致 (小括弧:{parens}, 中括弧:{curlies}, 角括弧:{squares})"

    bracket_stack = []
    line_no = 1
    col_no = 1
    for char in cleaned_code:
        if char == '\n':
            line_no += 1
            col_no = 1
            continue
        if char in '({[':
            bracket_stack.append((char, line_no, col_no))
        elif char in ')}]':
            if not bracket_stack:
                return False, f"対応する開き括弧がない閉じ括弧 '{char}' ({line_no}行目)"
            top_char, top_line, _top_col = bracket_stack.pop()
            expected = {'}': '{', ']': '[', ')': '('}[char]
            if top_char != expected:
                return False, f"括弧ペア不一致: '{top_char}' ({top_line}行目) に対し '{char}' ({line_no}行目)"
        col_no += 1

    return True, "JavaScript Syntax OK"


def check_syntax_errors():
    """1. JS/Python/HTML/JSON ファイルの文法・タグ構造エラー・Pythonファイル名規約を自動確認"""
    print("--------------------------------------------------")
    print(" [テスト 1/10] コードの文法エラー (SyntaxError)・ファイル命名規約 自動検証")
    print("--------------------------------------------------")

    discovered_files = set()
    patterns = [
        ("docs", "*.js"),
        ("docs/js", "*.js"),
        ("docs", "*.html"),
        ("admin", "*.py"),
        ("admin", "*.js"),
        ("admin/js", "*.js"),
        ("admin", "*.html"),
        ("admin/crawler_modules", "*.py"),
        ("admin/discovery_modules", "*.py"),
        ("admin/db", "*.py"),
        ("admin/llm", "*.py"),
        ("admin/pmm", "*.py"),
        ("admin/tools", "*.py"),
        ("testing", "*.py"),
        ("testing/suites", "*.py"),
        ("testing", "*.js"),
    ]
    for sub, pat in patterns:
        base = os.path.join(PROJECT_ROOT, sub)
        if os.path.exists(base):
            for p in Path(base).glob(pat):
                if p.is_file() and not p.name.startswith("."):
                    discovered_files.add(str(p.resolve()))

    files_to_check = sorted(discovered_files)
    errors_found = 0

    for file_path in files_to_check:
        rel_path = os.path.relpath(file_path, PROJECT_ROOT)
        fname = os.path.basename(file_path)

        if fname.endswith(".py") and re.search(r"drop\d+", fname, re.IGNORECASE):
            print(f"  [FAIL] {rel_path} : Python ファイル名に Drop 番号 ('{fname}') を含めることは禁止されています（機能・責務ベースの名称にしてください）")
            errors_found += 1

        if not os.path.exists(file_path):
            print(f"  [FAIL] ファイルが存在しません: {rel_path}")
            errors_found += 1
            continue

        with open(file_path, "r", encoding="utf-8") as f:
            code = f.read()

        if file_path.endswith(".py"):
            try:
                ast.parse(code, filename=rel_path)
                print(f"  [PASS] {rel_path} : Python Syntax OK")
            except SyntaxError as e:
                print(f"  [FAIL] {rel_path} : Python SyntaxError on line {e.lineno}: {e.msg}")
                errors_found += 1
        elif file_path.endswith(".js"):
            ok, msg = check_js_syntax(code, file_path)
            if ok:
                print(f"  [PASS] {rel_path} : {msg}")
            else:
                print(f"  [FAIL] {rel_path} : {msg}")
                errors_found += 1
        elif file_path.endswith(".html"):
            checker = DivBalanceChecker()
            try:
                checker.feed(code)
                if checker.open_count == checker.close_count and not checker.underflow:
                    print(f"  [PASS] {rel_path} : HTML Structure & Div tag balance OK (div count: {checker.open_count})")
                else:
                    err_detail = "premature </div> tag" if checker.underflow else f"open: {checker.open_count}, close: {checker.close_count}"
                    print(f"  [FAIL] {rel_path} : HTML <div> tag mismatch ({err_detail})")
                    errors_found += 1
            except Exception as e:
                print(f"  [FAIL] {rel_path} : HTML parse error: {e}")
                errors_found += 1

            inline_scripts = re.findall(r'<script(?![^>]*src=)>([\s\S]*?)</script>', code, re.IGNORECASE)
            for idx, sc in enumerate(inline_scripts):
                if sc.strip():
                    ok, msg = check_js_syntax(sc, f"{rel_path} <script #{idx+1}>")
                    if ok:
                        print(f"  [PASS] {rel_path} <script #{idx+1}> : {msg}")
                    else:
                        print(f"  [FAIL] {rel_path} <script #{idx+1}> : {msg}")
                        errors_found += 1

    json_files = [
        os.path.join(PROJECT_ROOT, "docs", "data.json"),
        os.path.join(PROJECT_ROOT, "admin", "admin_data.json"),
        os.path.join(PROJECT_ROOT, "admin", "rejected_councils.json"),
    ]
    for jpath in json_files:
        if os.path.exists(jpath):
            try:
                with open(jpath, "r", encoding="utf-8") as jf:
                    json.load(jf)
                print(f"  [PASS] {os.path.relpath(jpath, PROJECT_ROOT)} : JSON Syntax OK")
            except Exception as je:
                print(f"  [FAIL] {os.path.relpath(jpath, PROJECT_ROOT)} : JSON Error: {je}")
                errors_found += 1

    schema_path = os.path.join(PROJECT_ROOT, "admin", "db", "schema.sql")
    if os.path.exists(schema_path):
        try:
            with open(schema_path, "r", encoding="utf-8") as sf:
                sql_script = sf.read()
            test_conn = sqlite3.connect(":memory:")
            test_conn.executescript(sql_script)
            test_conn.close()
            print(f"  [PASS] {os.path.relpath(schema_path, PROJECT_ROOT)} : SQL DDL Syntax OK")
        except Exception as se:
            print(f"  [FAIL] {os.path.relpath(schema_path, PROJECT_ROOT)} : SQL DDL Error: {se}")
            errors_found += 1

    return errors_found == 0


def is_valid_test_url(u):
    """URLが実在するWebアドレスかを判定"""
    if not u or not u.startswith(('http://', 'https://')):
        return False
    if any(d in u for d in ['pm-hub.gov.example', 'example.com', 'googleapis.com']):
        return False
    regex_chars = ['\\', '.*', '(?:', '[^', r'\d', r'\b', '|', '(?=']
    if any(p in u for p in regex_chars):
        return False
    return True


def get_added_urls_from_git():
    """新規追加・変更された URL を動的に抽出"""
    current_json_path = os.path.join(PROJECT_ROOT, "docs", "data.json")
    if not os.path.exists(current_json_path):
        return []

    def extract_urls_from_text(text):
        return {
            u for u in re.findall(r"https?://[^\s\x22\x27,]+", text)
            if is_valid_test_url(u)
        }

    try:
        with open(current_json_path, "r", encoding="utf-8") as f:
            curr_text = f.read()
        curr_urls = extract_urls_from_text(curr_text)

        status_out = subprocess.check_output(
            ["git", "status", "--porcelain", "docs/data.json"],
            cwd=PROJECT_ROOT, stderr=subprocess.DEVNULL, encoding='utf-8', errors='replace',
        ).strip()
        base_rev = "HEAD" if status_out else "HEAD~1"

        base_text = subprocess.check_output(
            ["git", "show", f"{base_rev}:docs/data.json"],
            cwd=PROJECT_ROOT, stderr=subprocess.DEVNULL, encoding='utf-8', errors='replace',
        )
        base_urls = extract_urls_from_text(base_text)
        return sorted(curr_urls - base_urls)
    except Exception:
        pass

    added_urls = set()
    for cmd in (
        ["git", "diff", "HEAD", "--", "docs/data.json"],
        ["git", "diff", "--staged", "--", "docs/data.json"],
    ):
        try:
            output = subprocess.check_output(
                cmd, cwd=PROJECT_ROOT, stderr=subprocess.DEVNULL, encoding='utf-8', errors='replace',
            )
            for line in output.splitlines():
                if line.startswith("+") and not line.startswith("+++"):
                    for u in re.findall(r"https?://[^\s\x22\x27,]+", line):
                        if is_valid_test_url(u):
                            added_urls.add(u)
        except Exception:
            pass

    return sorted(added_urls)


def check_link_health(explicit_urls=None, check_all=False):
    """2. 追加・変更された URL のみのリンク疎通確認"""
    print("\n--------------------------------------------------")
    print(" [テスト 2/10] リンク疎通確認 (追加・変更 URL のみ対象)")
    print("--------------------------------------------------")

    target_urls = []
    if explicit_urls:
        target_urls = [u for u in explicit_urls if is_valid_test_url(u)]
    elif check_all:
        data_json_path = os.path.join(PROJECT_ROOT, "docs", "data.json")
        if os.path.exists(data_json_path):
            with open(data_json_path, "r", encoding="utf-8") as f:
                content = f.read()
            raw_urls = re.findall(r"https?://[^\s\x22\x27,]+", content)
            target_urls = [u for u in raw_urls if is_valid_test_url(u)]
    else:
        target_urls = get_added_urls_from_git()

    unique_urls = list(dict.fromkeys(target_urls))
    if not unique_urls:
        print("  [SKIP] 変更・追加された新規 URL は検出されませんでした (既存 URL の検証はスキップします)")
        return True

    print(f"  検出された追加・変更 URL (計 {len(unique_urls)} 件) の疎通確認を実行中 (ドメイン別直列・異ホスト並列)...")
    headers = get_browser_headers()
    broken_links = 0
    state_lock = threading.Lock()

    cache_path = os.path.join(PROJECT_ROOT, "testing", ".url_cache.json")
    url_cache = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as cf:
                url_cache = json.load(cf)
        except (OSError, json.JSONDecodeError, ValueError):
            url_cache = {}

    now_ts = time.time()
    domain_queues = defaultdict(list)
    for url in unique_urls:
        parsed_url = urllib.parse.urlparse(url)
        if parsed_url.scheme not in ('http', 'https'):
            print(f"  [FAIL 無効なスキーム] {url}")
            broken_links += 1
            continue
        cached_entry = url_cache.get(url)
        if isinstance(cached_entry, dict) and (now_ts - cached_entry.get("t", 0) < 86400):
            continue
        domain_queues[parsed_url.netloc.lower()].append(url)

    def _check_domain_queue(urls_for_host):
        last_req_ts = 0.0
        local_broken = 0
        local_updates = {}
        logs = []
        for target_url in urls_for_host:
            elapsed = time.time() - last_req_ts
            if last_req_ts > 0 and elapsed < 0.35:
                time.sleep(0.35 - elapsed)
            last_req_ts = time.time()
            try:
                req = urllib.request.Request(target_url, headers=headers)
                with urllib.request.urlopen(req, timeout=10) as resp:
                    if resp.status in (200, 301, 302, 202):
                        logs.append(f"  [200 OK] {target_url}")
                        local_updates[target_url] = {"t": time.time(), "status": resp.status}
                    else:
                        logs.append(f"  [WARN {resp.status}] {target_url}")
            except urllib.error.HTTPError as e:
                if e.code in (403, 401):
                    logs.append(f"  [PASS (Bot Protected {e.code})] {target_url}")
                    local_updates[target_url] = {"t": time.time(), "status": e.code}
                else:
                    logs.append(f"  [FAIL リンク切れ ({e.code})] {target_url}")
                    local_broken += 1
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                ssl_fallback_ok = False
                if "CERTIFICATE_VERIFY_FAILED" in str(e):
                    try:
                        ctx = ssl._create_unverified_context()
                        req = urllib.request.Request(target_url, headers=headers)
                        with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
                            if resp.status in (200, 301, 302, 202):
                                logs.append(f"  [200 OK (SSL検証フォールバック)] {target_url}")
                                local_updates[target_url] = {"t": time.time(), "status": resp.status}
                                ssl_fallback_ok = True
                    except (urllib.error.URLError, OSError, TimeoutError):
                        pass
                if not ssl_fallback_ok:
                    logs.append(f"  [FAIL 接続失敗 ({e})] {target_url}")
                    local_broken += 1
        return local_broken, local_updates, logs

    if domain_queues:
        worker_count = min(6, len(domain_queues))
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures = [executor.submit(_check_domain_queue, q) for q in domain_queues.values()]
            for fut in as_completed(futures):
                loc_broken, loc_updates, logs = fut.result()
                with state_lock:
                    for line in logs:
                        print(line)
                    broken_links += loc_broken
                    url_cache.update(loc_updates)

    try:
        with open(cache_path, "w", encoding="utf-8") as cf:
            json.dump(url_cache, cf)
    except OSError:
        pass

    print(f"\n  検証結果: 追加・変更 URL {len(unique_urls)} 件中 リンク切れ {broken_links} 件")
    return broken_links == 0


def check_js_runtime_crash():
    """3. UI表示・JavaScript 実行時クラッシュ・TDZ・全画面描画検証（公開ポータル＆管理ダッシュボード）"""
    print("\n--------------------------------------------------")
    print(" [テスト 3/10] UI表示・JS実行時クラッシュ・TDZ・全画面描画検証 (L2: UI & JS Runtime)")
    print("--------------------------------------------------")
    try:
        node_cmd = get_node_command()
        test_script = os.path.join(PROJECT_ROOT, "testing", "test_js_runtime.js")
        if not os.path.exists(test_script):
            print("  [SKIP] test_js_runtime.js が見つかりません")
            return True

        res = subprocess.run(
            [node_cmd, test_script],
            cwd=PROJECT_ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace',
        )
        if res.returncode == 0:
            print("  [PASS] 公開ポータル＆管理コンソールのDOM構造・管理画面非露出・JS実行時クラッシュ0件・全画面描画成功")
            return True
        print("  [FAIL] UI表示またはJavaScript実行時にエラーが検知されました:")
        for line in res.stdout.splitlines():
            if line.strip():
                print(f"    {line}")
        if res.stderr:
            for line in res.stderr.splitlines():
                if line.strip():
                    print(f"    {line}")
        return False
    except Exception as e:
        print(f"  [FAIL] JS実行時検証エラー: {e}")
        return False
