#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
政策会議ウォッチ (PM-HUB) - 共通ユーティリティ (admin/utils.py)

プロジェクト内の各 Python スクリプトから共通利用するユーティリティ関数を定義する。
"""

import sys
import os
import io
import json
import re
import shutil
import urllib.parse
from datetime import datetime
import functools
import unicodedata
from pathlib import Path


# パス定義
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BASE_DIR)
DEFAULT_DATA_JSON_PATH = os.path.join(PROJECT_ROOT, "docs", "data.json")
DEFAULT_BACKUP_DIR = os.path.join(BASE_DIR, "backups")
DEFAULT_REJECTED_COUNCILS_PATH = os.path.join(BASE_DIR, "rejected_councils.json")
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "pmhub.db")


def setup_win32_utf8():
    """
    Windows ターミナルでの日本語ログ文字化けを防止する。
    chcp 65001 で UTF-8 コードページに設定し、stdout/stderr を UTF-8 として再構成する。
    Windows 以外の環境では何もしない。
    """
    if sys.platform != "win32":
        return
    os.system("chcp 65001 > NUL 2>&1")
    try:
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        else:
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
            sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
    except Exception:
        pass


def get_browser_headers():
    """
    AGENTS.md §10 準拠の標準ブラウザヘッダー（最新 Chrome 相当）を取得する。
    行政機関サイト等の WAF/CDN によるアクセス遮断（403 Forbidden）を回避するため、
    カスタム Bot 名を含めず、標準ブラウザと同一のヘッダーおよび Sec-Ch-Ua 等を設定する。
    """
    return {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
        'Accept-Language': 'ja,en-US;q=0.9,en;q=0.8',
        'Sec-Ch-Ua': '"Chromium";v="130", "Not?A_Brand";v="99", "Google Chrome";v="130"',
        'Sec-Ch-Ua-Mobile': '?0',
        'Sec-Ch-Ua-Platform': '"Windows"',
        'Sec-Fetch-Dest': 'document',
        'Sec-Fetch-Mode': 'navigate',
        'Sec-Fetch-Site': 'none',
        'Sec-Fetch-User': '?1',
        'Upgrade-Insecure-Requests': '1'
    }


# CJK部首補助（U+2E80〜U+2EF3）の中でNFKCで通常漢字に分解されない文字のマッピングテーブル
CJK_RADICAL_REPLACEMENTS = {
    '\u2ea0': '民',  # CJK RADICAL CIVILIAN -> 民
    '\u2e81': '人',  # CJK RADICAL PERSON -> 人
    '\u2e84': 'ノ',
    '\u2e85': '亻',
    '\u2e88': '刀',
    '\u2e8c': '小',
    '\u2e90': '山',
    '\u2e97': '心',
    '\u2e98': '手',
    '\u2e9d': '日',
    '\u2ea1': '水',
    '\u2ea2': '火',
    '\u2ea3': '犬',
    '\u2ea4': '王',
    '\u2ea7': '礻',
    '\u2ea8': '糸',
    '\u2eae': '肉',
    '\u2eb1': '艸',
    '\u2eb2': '艹',
    '\u2eb3': '衤',
    '\u2eb6': '言',
    '\u2eb7': '貝',
    '\u2ebb': '車',
    '\u2ec1': '金',
    '\u2ec2': '長',
    '\u2ec5': '門',
    '\u2ecb': '雨',
    '\u2ece': '青',
    '\u2ed0': '食',
    '\u2ed1': '長',  # CJK RADICAL C-SIMPLIFIED LONG -> 長
    '\u2ed4': '首',
    '\u2ed6': '高',
    '\u2edd': '鬼',
}


def normalize_text(text):
    """康煕部首（U+2F00〜U+2FD5）、CJK部首補助、全角英数・特殊異体字を標準文字へ NFKC 正規化する（CR-46）"""
    if not text:
        return ""
    text_str = str(text)
    for bad, good in CJK_RADICAL_REPLACEMENTS.items():
        if bad in text_str:
            text_str = text_str.replace(bad, good)
    # NFKC 正規化により、康煕部首（⾦, ⽊, ⽔, ⾼, ⼩ 等）が標準漢字に変換され、全角英数が半角英数になる
    normalized = unicodedata.normalize('NFKC', text_str)
    # 連続空白を単一スペースに正規化し、前後の空白を除去
    return re.sub(r'[\s\u3000]+', ' ', normalized).strip()


_ZEN_TO_HAN_DIGITS_TABLE = str.maketrans('０１２３４５６７８９', '0123456789')


def normalize_japanese_numbers(text):
    """
    全角数字を半角数字に正規化する。
    None や空文字の場合は空文字列を返す。
    """
    if not text:
        return ""
    return str(text).translate(_ZEN_TO_HAN_DIGITS_TABLE)


# 和暦・西暦日付パース用事前コンパイル正規表現
_RE_REIWA_DATE = re.compile(r'(?<!\d)令和(\d+|元)年(\d{1,2})月(\d{1,2})日(?!\d)')
_RE_HEISEI_DATE = re.compile(r'(?<!\d)平成(\d+|元)年(\d{1,2})月(\d{1,2})日(?!\d)')
_RE_SEIREKI_DATE = re.compile(r'(?<!\d)(\d{4})年(\d{1,2})月(\d{1,2})日(?!\d)')
_RE_SLASH_DATE = re.compile(r'(?<![\d\w])(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?![\d\w])')
# CR-54: 元号アルファベット略記（例: R3.12.6, H30.11.28, H22.12.14, R06/05/20 等）
_RE_GENGOU_SHORT_DATE = re.compile(r'(?<![a-zA-Z\d])([RHSrhs])\s*(\d+|元)[./-](\d{1,2})[./-](\d{1,2})(?![a-zA-Z\d])')
# CR-100: 元号省略ドット日付（例: 08.8.13, 08.2.27, 07.12.18, 18.3.7 等の防衛省等独自略記）
_RE_DOT_DATE = re.compile(r'(?<![a-zA-Z\d])(\d{1,2})\.(\d{1,2})\.(\d{1,2})(?![a-zA-Z\d])')


@functools.lru_cache(maxsize=2048)
def parse_japanese_date(date_str):
    """
    和暦・西暦文字列を datetime オブジェクトに変換（元年対応・元号アルファベット略記対応・厳格検証）。
    結果は lru_cache でキャッシュされ、頻出日付のパースを高速化する。
    """
    if not date_str:
        return None
    date_str = unicodedata.normalize('NFKC', str(date_str))
    date_str = normalize_japanese_numbers(date_str).strip()
    # CR-126: 行政サイト日付誤植補正（例: 令和元年11年15日 -> 令和元年11月15日）
    date_str = re.sub(
        r'((?:令和|平成|昭和)\s*(?:\d+|元)\s*年|\b\d{4}\s*年)\s*(\d{1,2})\s*年\s*(\d{1,2})\s*日',
        r'\1\2月\3日',
        date_str
    )
    # CR-126: 複数日範囲表記の開始日抽出補正（例: 4月13～17日 -> 4月13日, 4月18～19日 -> 4月18日）
    date_str = re.sub(
        r'(\d{1,2})\s*月\s*(\d{1,2})\s*[～~ー―\-\u301C\uFF5E]\s*(?:\d{1,2}\s*月\s*)?\d{1,2}\s*日',
        r'\1月\2日',
        date_str
    )
    date_str = re.sub(
        r'(?:(令和|平成)\s*(\d+|元)|\b(\d{4}))\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日',
        lambda m: f"{m.group(1)}{m.group(2)}年{m.group(4)}月{m.group(5)}日" if m.group(1) else f"{m.group(3)}年{m.group(4)}月{m.group(5)}日",
        date_str
    )

    m_reiwa = _RE_REIWA_DATE.search(date_str)
    if m_reiwa:
        try:
            yr_num = 1 if m_reiwa.group(1) == '元' else int(m_reiwa.group(1))
            year = 2018 + yr_num
            month = int(m_reiwa.group(2))
            day = int(m_reiwa.group(3))
            return datetime(year, month, day)
        except (ValueError, TypeError, IndexError):
            pass
    m_heisei = _RE_HEISEI_DATE.search(date_str)
    if m_heisei:
        try:
            yr_num = 1 if m_heisei.group(1) == '元' else int(m_heisei.group(1))
            year = 1988 + yr_num
            month = int(m_heisei.group(2))
            day = int(m_heisei.group(3))
            return datetime(year, month, day)
        except (ValueError, TypeError, IndexError):
            pass
    m_seireki = _RE_SEIREKI_DATE.search(date_str)
    if m_seireki:
        try:
            year = int(m_seireki.group(1))
            month = int(m_seireki.group(2))
            day = int(m_seireki.group(3))
            return datetime(year, month, day)
        except (ValueError, TypeError, IndexError):
            pass
    m_slash = _RE_SLASH_DATE.search(date_str)
    if m_slash:
        try:
            year = int(m_slash.group(1))
            month = int(m_slash.group(2))
            day = int(m_slash.group(3))
            return datetime(year, month, day)
        except (ValueError, TypeError, IndexError):
            pass
    m_gengou_short = _RE_GENGOU_SHORT_DATE.search(date_str)
    if m_gengou_short:
        try:
            era = m_gengou_short.group(1).upper()
            yr_val = m_gengou_short.group(2)
            yr_num = 1 if yr_val == '元' else int(yr_val)
            if era == 'R':
                year = 2018 + yr_num
            elif era == 'H':
                year = 1988 + yr_num
            elif era == 'S':
                year = 1925 + yr_num
            else:
                year = None
            if year:
                month = int(m_gengou_short.group(3))
                day = int(m_gengou_short.group(4))
                return datetime(year, month, day)
        except (ValueError, TypeError, IndexError):
            pass
    m_dot = _RE_DOT_DATE.search(date_str)
    if m_dot:
        try:
            yr_val = int(m_dot.group(1))
            month = int(m_dot.group(2))
            day = int(m_dot.group(3))
            if 1 <= yr_val <= 15:
                year = 2018 + yr_val
            elif 16 <= yr_val <= 31:
                year = 1988 + yr_val
            else:
                year = None
            if year and 1 <= month <= 12 and 1 <= day <= 31:
                return datetime(year, month, day)
        except (ValueError, TypeError, IndexError):
            pass
    return None



_RE_COUNCIL_ID = re.compile(r'^[a-z0-9]+-[a-z0-9_]+$')
_RE_MEETING_ID = re.compile(r'^[a-z0-9]+-[a-z0-9_]+-\d{8}-(\d{3,4}|[a-z]\d{2,3})$')


def validate_council_id(council_id):
    """
    AGENTS.md §3-1 準拠の会議体ID形式（{ministry}-{slug}、ハイフン厳格1個・2セグメント）を検証する。
    """
    if not council_id or not isinstance(council_id, str):
        return False
    return council_id.count('-') == 1 and bool(_RE_COUNCIL_ID.match(council_id))


def validate_meeting_id(meeting_id):
    """
    AGENTS.md §3-2 準拠の開催回ID形式（{councilId}-{YYYYMMDD}-{round/session}、ハイフン厳格3個・4セグメント）を検証する。
    """
    if not meeting_id or not isinstance(meeting_id, str):
        return False
    return meeting_id.count('-') == 3 and bool(_RE_MEETING_ID.match(meeting_id))


_DATA_JSON_CACHE = {}


def clear_data_json_cache(target_file=None):
    """load_data_json のメモリキャッシュをクリアする。"""
    global _DATA_JSON_CACHE
    if target_file is None:
        _DATA_JSON_CACHE.clear()
    else:
        abs_path = os.path.abspath(target_file)
        _DATA_JSON_CACHE.pop(abs_path, None)


DEFAULT_ADMIN_DATA_JSON_PATH = os.path.join(BASE_DIR, "admin_data.json")


def load_data_json(target_file=DEFAULT_DATA_JSON_PATH, cached=False):
    """
    docs/data.json を安全に読み込み、辞書オブジェクトを返す。
    cached=True の場合、mtime（ファイル最終更新日時）連動のインメモリキャッシュを返し、再パースをスキップする。
    ファイルが存在しないかエラーの場合は空辞書 {} を返す。
    Drop 62: admin/admin_data.json が存在する場合、管理用キー（scrapingRules, scrapingRuleTemplates,
    discoveryKeywords, crawlerConfig, rejectedCouncils, initialAlertKeywords, crawlStatuses）を透過的にマージして
    既存テストおよびバックエンドコードの後方互換性を完全に維持する。
    """
    if not os.path.exists(target_file):
        return {}

    abs_path = os.path.abspath(target_file)
    try:
        mtime = os.path.getmtime(abs_path)
    except OSError:
        mtime = 0

    admin_path = os.path.abspath(DEFAULT_ADMIN_DATA_JSON_PATH)
    admin_mtime = 0
    if os.path.exists(admin_path):
        try:
            admin_mtime = os.path.getmtime(admin_path)
        except OSError:
            admin_mtime = 0

    db_path = os.path.join(BASE_DIR, "pmhub.db")
    db_mtime = 0
    if os.path.exists(db_path):
        try:
            db_mtime = os.path.getmtime(db_path)
        except OSError:
            db_mtime = 0

    cache_key = (abs_path, mtime, admin_mtime, db_mtime)

    if cached and abs_path in _DATA_JSON_CACHE:
        cached_meta, cached_data = _DATA_JSON_CACHE[abs_path]
        if cached_meta == cache_key:
            return cached_data

    # Drop 63 & CR-167: メインデータかつ SQLite DB が存在する場合は JSON パースを行わず DB から最優先ロード
    is_main_data_json = (abs_path == os.path.abspath(DEFAULT_DATA_JSON_PATH))
    if is_main_data_json and os.path.exists(db_path):
        try:
            from db.db_manager import load_data_from_db
            db_data = load_data_from_db(Path(db_path))
            if db_data and "councils" in db_data:
                if cached:
                    _DATA_JSON_CACHE[abs_path] = (cache_key, db_data)
                return db_data
        except Exception as e_db:
            print(f"[WARN] Failed to load data from SQLite DB ({e_db}), falling back to JSON files.", file=sys.stderr)

    try:
        with open(abs_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            data_dict = data if isinstance(data, dict) else {}

        # DB 不在時の JSON フォールバックでもシャード分割されたアーカイブ開催回を補完
        if is_main_data_json and isinstance(data_dict, dict):
            try:
                from db.io_helpers import load_archive_meetings
                archived_meetings = load_archive_meetings(data_dict, Path(abs_path))
                if archived_meetings:
                    existing_meetings = data_dict.setdefault("meetings", [])
                    existing_ids = {m.get("id") for m in existing_meetings if isinstance(m, dict) and m.get("id")}
                    for am in archived_meetings:
                        am_id = am.get("id") if isinstance(am, dict) else None
                        if am_id and am_id not in existing_ids:
                            existing_meetings.append(am)
                            existing_ids.add(am_id)
            except Exception as e_arc:
                print(f"[WARN] Failed to merge archived meetings in load_data_json ({e_arc}).", file=sys.stderr)

        # admin_data.json が存在し、読み込み対象が data.json の場合は管理情報をマージ
        if is_main_data_json and os.path.exists(admin_path):
            try:
                with open(admin_path, "r", encoding="utf-8") as af:
                    admin_dict = json.load(af)
                    if isinstance(admin_dict, dict):
                        merge_keys = [
                            "scrapingRuleTemplates",
                            "scrapingRules",
                            "discoveryKeywords",
                            "crawlerConfig",
                            "rejectedCouncils",
                            "initialAlertKeywords"
                        ]
                        for k in merge_keys:
                            if k in admin_dict and k not in data_dict:
                                data_dict[k] = admin_dict[k]

                        crawl_statuses = admin_dict.get("crawlStatuses", {})
                        if crawl_statuses and "councils" in data_dict:
                            for c in data_dict["councils"]:
                                cid = c.get("id")
                                if cid and "crawlStatus" not in c and cid in crawl_statuses:
                                    c["crawlStatus"] = crawl_statuses[cid]

                        manual_locks = admin_dict.get("manualLocks", {})
                        if manual_locks:
                            locked_councils = set(manual_locks.get("councils", []))
                            locked_meetings = set(manual_locks.get("meetings", []))
                            locked_materials = set(manual_locks.get("materials", []))
                            locked_council_materials = set(manual_locks.get("councilMaterials", []))

                            council_crawl_meta = admin_dict.get("councilCrawlMeta", {})
                            meeting_crawl_meta = admin_dict.get("meetingCrawlMeta", {})

                            for c in data_dict.get("councils", []):
                                cid = c.get("id")
                                if cid in locked_councils:
                                    c["manualLock"] = True
                                c_meta = council_crawl_meta.get(cid, {})
                                if "discoveredAt" in c_meta and "discoveredAt" not in c:
                                    c["discoveredAt"] = c_meta["discoveredAt"]
                                if "discoverySource" in c_meta and "discoverySource" not in c:
                                    c["discoverySource"] = c_meta["discoverySource"]
                                for mat in c.get("materials", []):
                                    if f"{cid}:{mat.get('url')}" in locked_council_materials:
                                        mat["manualLock"] = True

                            for m in data_dict.get("meetings", []):
                                mid = m.get("id")
                                if mid in locked_meetings:
                                    m["manualLock"] = True
                                m_meta = meeting_crawl_meta.get(mid, {})
                                if "discoveredAt" in m_meta and "discoveredAt" not in m:
                                    m["discoveredAt"] = m_meta["discoveredAt"]
                                if "lastUpdatedFromCrawl" in m_meta and "lastUpdatedFromCrawl" not in m:
                                    m["lastUpdatedFromCrawl"] = m_meta["lastUpdatedFromCrawl"]
                                for mat in m.get("materials", []):
                                    if f"{mid}:{mat.get('url')}" in locked_materials:
                                        mat["manualLock"] = True
            except Exception as e_admin:
                print(f"[WARN] Failed to merge admin_data.json: {e_admin}", file=sys.stderr)

        if cached:
            _DATA_JSON_CACHE[abs_path] = (cache_key, data_dict)
        return data_dict
    except Exception as e:
        print(f"[WARN] Failed to load {target_file}: {e}", file=sys.stderr)
        return {}


def save_data_json_with_backup(data, target_file=DEFAULT_DATA_JSON_PATH, backup_dir=DEFAULT_BACKUP_DIR, max_backups=30, create_backup=True, sync_db=True, db_path=None):
    """
    docs/data.json をアトミックに安全保存する。
    Drop 63: target_file がメインの docs/data.json かつ sync_db=True の場合、
    SQLite マスターDB (admin/pmhub.db) に直接トランザクション同期し、
    自動エクスポートパイプラインによって docs/data.json と admin/admin_data.json を同時最新化する。
    書き込みは一時ファイル (.tmp) または DB エクスポートで行い、ファイル破損（0バイト化）を防止する。
    """
    tmp_file = f"{target_file}.tmp"
    abs_target = os.path.abspath(target_file)
    is_main_data_json = (abs_target == os.path.abspath(DEFAULT_DATA_JSON_PATH))

    try:
        if create_backup:
            os.makedirs(backup_dir, exist_ok=True)
            if os.path.exists(target_file):
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                backup_path = os.path.join(backup_dir, f"data_{ts}.json")
                shutil.copy2(target_file, backup_path)
                
                # 過去 max_backups 世代を超える古いバックアップの自動整理
                b_files = sorted([os.path.join(backup_dir, f) for f in os.listdir(backup_dir) if f.startswith("data_") and f.endswith(".json")])
                if len(b_files) > max_backups:
                    for old_f in b_files[:-max_backups]:
                        try:
                            os.remove(old_f)
                        except OSError:
                            pass

        # Drop 63 & Drop 94: メインデータの場合は SQLite マスターDBへ同期し自動エクスポート
        if is_main_data_json and sync_db and not db_path:
            try:
                from db.db_manager import save_data_to_db
                db_success = save_data_to_db(data, run_export=True)
                if db_success:
                    clear_data_json_cache(target_file)
                    return True
            except Exception as e_db:
                print(f"[WARN] DB sync failed in save_data_json_with_backup ({e_db}), falling back to direct JSON save.", file=sys.stderr)
        elif db_path and sync_db:
            try:
                from db.db_manager import save_data_to_db
                save_data_to_db(data, db_path=Path(db_path), run_export=False)
            except Exception as e_db:
                print(f"[WARN] Custom DB save failed in save_data_json_with_backup ({e_db})", file=sys.stderr)
            if is_main_data_json:
                # Custom DB fixture was used without a custom target JSON file:
                # Strictly protect production docs/data.json from being overwritten!
                return True

        # フォールバックまたは非メインファイル向けアトミック保存
        target_dir = os.path.dirname(abs_target)
        os.makedirs(target_dir, exist_ok=True)
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, target_file)
        clear_data_json_cache(target_file)
        return True
    except Exception as e:
        print(f"[ERROR] Failed to save data.json with backup: {e}", file=sys.stderr)
        if os.path.exists(tmp_file):
            try:
                os.remove(tmp_file)
            except OSError:
                pass
        return False


# HTML デコード用文字コード別名マッピングおよびフォールバック候補
_SJIS_ALIASES = frozenset({'shift_jis', 'shift-jis', 'sjis', 'x-sjis'})
_EUCJP_ALIASES = frozenset({'euc-jp', 'eucjp'})
_UTF8_ALIASES = frozenset({'utf-8', 'utf8'})
_DEFAULT_FALLBACK_ENCODINGS = ('utf-8', 'cp932', 'euc-jp')


def _resolve_charset_alias(raw_enc):
    """charset 文字列から Python 標準エンコーディング名を解決する"""
    if not raw_enc:
        return None
    c = raw_enc.strip('\'"').lower()
    if c in _SJIS_ALIASES:
        return 'cp932'
    elif c in _EUCJP_ALIASES:
        return 'euc-jp'
    elif c in _UTF8_ALIASES:
        return 'utf-8'
    return None


def decode_html_bytes(content_bytes, content_type_header=""):
    """
    HTTPヘッダー、metaタグ、各種エンコーディング（UTF-8, CP932/Shift_JIS, EUC-JP）を
    正確に自動判別してデコードし、文字化けを完全排除する。
    """
    if not content_bytes:
        return ""
    
    encoding = None
    # 1. Content-Type ヘッダーの charset 判定
    if content_type_header:
        m = re.search(r'charset=([\'"]?[\w\-]+[\'"]?)', content_type_header, re.I)
        if m:
            encoding = _resolve_charset_alias(m.group(1))

    # 2. HTMLの先頭2048バイトから <meta charset="..."> または <meta http-equiv=... charset=...> を抽出
    head_sample = content_bytes[:2048].decode('ascii', errors='ignore')
    m_meta = re.search(r'<meta[^>]+charset=[\'"]?([\w\-]+)', head_sample, re.I)
    if not m_meta:
        m_meta = re.search(r'content=[\'"][^"\']*charset=([\w\-]+)', head_sample, re.I)
        
    if m_meta and not encoding:
        encoding = _resolve_charset_alias(m_meta.group(1))

    # 3. 試行デコード（検出されたエンコーディング最優先 -> UTF-8 -> CP932 -> EUC-JP）
    encodings_to_try = []
    if encoding:
        encodings_to_try.append(encoding)
    encodings_to_try.extend(_DEFAULT_FALLBACK_ENCODINGS)
    
    # 重複除去
    seen = set()
    unique_encs = []
    for e in encodings_to_try:
        if e not in seen:
            seen.add(e)
            unique_encs.append(e)

    for enc in unique_encs:
        try:
            decoded = content_bytes.decode(enc)
            # 文字化け特有の不正バイトや置換文字の混入チェック
            if '\ufffd' not in decoded:
                return decoded
        except (UnicodeDecodeError, LookupError):
            continue

    # 4. chardet による推測（インストールされている場合）
    try:
        import chardet
        detected = chardet.detect(content_bytes[:4096])
        if detected and detected.get('encoding'):
            return content_bytes.decode(detected['encoding'], errors='replace')
    except Exception:
        pass

    return content_bytes.decode('utf-8', errors='replace')


def load_rejected_councils(rejected_file=DEFAULT_REJECTED_COUNCILS_PATH, db_path=DEFAULT_DB_PATH):
    """
    却下済み会議体のリストを返す（Drop 80: SQLite DB 優先、フォールバックで JSON 参照）。
    """
    if os.path.exists(db_path):
        try:
            from db.db_manager import load_rejected_councils_from_db
            res = load_rejected_councils_from_db(Path(db_path))
            if res:
                return res
        except Exception as e_db:
            print(f"[WARN] Failed to load rejected councils from DB, falling back to JSON: {e_db}", file=sys.stderr)

    if os.path.exists(rejected_file):
        try:
            with open(rejected_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception as e:
            print(f"[WARN] Failed to load {rejected_file}: {e}", file=sys.stderr)
    return []


def save_rejected_councils(rejected_data, rejected_file=DEFAULT_REJECTED_COUNCILS_PATH, db_path=DEFAULT_DB_PATH):
    """
    却下済み会議体リストを保存する（Drop 80: SQLite DB 優先 & export_data 連動、フォールバックで JSON 保存）。
    """
    if os.path.exists(db_path):
        try:
            from db.db_manager import save_rejected_councils_to_db
            return save_rejected_councils_to_db(rejected_data, Path(db_path), export=True)
        except Exception as e_db:
            print(f"[WARN] Failed to save rejected councils to DB, falling back to JSON: {e_db}", file=sys.stderr)

    tmp_file = f"{rejected_file}.tmp"
    try:
        target_dir = os.path.dirname(os.path.abspath(rejected_file))
        os.makedirs(target_dir, exist_ok=True)
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(rejected_data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, rejected_file)
        return True
    except Exception as e:
        print(f"[ERROR] Failed to save {rejected_file}: {e}", file=sys.stderr)
        if os.path.exists(tmp_file):
            try:
                os.remove(tmp_file)
            except OSError:
                pass
        return False


def get_rejected_identifiers(rejected_file=DEFAULT_REJECTED_COUNCILS_PATH, db_path=DEFAULT_DB_PATH):
    """
    却下済み会議体から (ids_set, names_set, urls_set) のタプルを取得する（Drop 80: SQLite B-tree 高速取得）。
    URLは末尾スラッシュを除去した正規化形式で保持する。
    """
    if os.path.exists(db_path):
        try:
            from db.db_manager import get_rejected_identifiers_from_db
            ids, names, urls = get_rejected_identifiers_from_db(Path(db_path))
            if ids or names or urls:
                return ids, names, urls
        except Exception as e_db:
            print(f"[WARN] Failed to get rejected identifiers from DB: {e_db}", file=sys.stderr)

    rej_list = load_rejected_councils(rejected_file, db_path)
    rej_ids = set()
    rej_names = set()
    rej_urls = set()
    for rc in rej_list:
        if rc.get("id"):
            rej_ids.add(rc.get("id").strip())
        if rc.get("name"):
            rej_names.add(rc.get("name").strip())
        if rc.get("officialUrl"):
            rej_urls.add(rc.get("officialUrl").strip().rstrip("/"))
    return rej_ids, rej_names, rej_urls


def add_to_rejected_councils(target_id, council=None, reason="Admin rejected council", rejected_at=None, rejected_file=DEFAULT_REJECTED_COUNCILS_PATH, db_path=DEFAULT_DB_PATH):
    """
    会議体を重複なく安全に却下リストへ追加・保存する共通関数（Drop 80: SQLite DB ACID トランザクション対応）。
    追加された場合は True、既に存在していたか無効なIDの場合は False を返す。
    """
    if not target_id:
        return False
    target_id = target_id.strip()

    c_obj = council or {}
    rej_item = {
        "id": target_id,
        "name": c_obj.get("name") if c_obj.get("name") else target_id,
        "ministry": c_obj.get("ministry") or (target_id.split("-")[0].upper() if "-" in target_id else ""),
        "category": c_obj.get("category", "COUNCIL") or "COUNCIL",
        "officialUrl": c_obj.get("officialUrl") or c_obj.get("url") or "",
        "rejectedAt": rejected_at or datetime.now().strftime("%Y-%m-%d"),
        "reason": reason or "Admin rejected council"
    }

    if os.path.exists(db_path):
        try:
            from db.db_manager import add_rejected_council_to_db, get_rejected_identifiers_from_db
            rej_ids, _, _ = get_rejected_identifiers_from_db(Path(db_path))
            if target_id in rej_ids:
                return False
            return add_rejected_council_to_db(rej_item, Path(db_path), export=True)
        except Exception as e_db:
            print(f"[WARN] Failed to add rejected council to DB: {e_db}", file=sys.stderr)

    rejected_list = load_rejected_councils(rejected_file, db_path)
    if not any(rc.get("id") == target_id for rc in rejected_list):
        rejected_list.append(rej_item)
        return save_rejected_councils(rejected_list, rejected_file, db_path)
    return False


def normalize_url_for_matching(url):
    """
    CR-91 / CR-92: 会議体URLの照合・逆引き用の正規化を行う。
    - 前後空白の除去
    - http:// -> https:// への統一
    - スキーム・ホスト部の小文字化
    - フラグメント (#...) の除去
    - パス末尾のインデックスファイル（index.html, index.htm, index.shtml, index.php）の除去
    - パス末尾の連続スラッシュの除去
    - クエリパラメータのキー順ソート
    """
    if not url or not isinstance(url, str):
        return ""
    u = url.strip().split('#')[0].strip()
    if not u:
        return ""
    try:
        parsed = urllib.parse.urlsplit(u)
        scheme = parsed.scheme.lower()
        if scheme in ('http', 'https'):
            scheme = 'https'
        netloc = parsed.netloc.lower()
        path = parsed.path
        # パス末尾のインデックスファイル除去
        path = re.sub(r'/index\.(?:html?|shtml|php)$', '/', path, flags=re.IGNORECASE)
        # パス末尾のスラッシュ正規化（末尾スラッシュ除去）
        path = re.sub(r'/+$', '', path)
        query = parsed.query
        if query:
            q_pairs = sorted(urllib.parse.parse_qsl(query, keep_blank_values=True))
            query = urllib.parse.urlencode(q_pairs)
            return urllib.parse.urlunsplit((scheme, netloc, path, query, ''))
        return urllib.parse.urlunsplit((scheme, netloc, path, '', ''))
    except Exception:
        return u.rstrip('/')



# 省庁コードの旧表記・別名正規化マップ (Drop 92: ENV -> MOE 等の一元正規化)
MINISTRY_CODE_NORMALIZATION = {
    "ENV": "MOE",
}


def normalize_ministry_code(code):
    """省庁コードを標準コードへ正規化する（例: 'ENV' / 'env' -> 'MOE'）"""
    if not code:
        return ""
    c = str(code).upper().strip()
    return MINISTRY_CODE_NORMALIZATION.get(c, c)


def is_kangxi_or_supplement(ch):
    """康煕部首（U+2F00〜U+2FD5）またはCJK部首補助（U+2E80〜U+2EF3）であるかを判定"""
    cp = ord(ch)
    return (0x2F00 <= cp <= 0x2FD5) or (0x2E80 <= cp <= 0x2EF3)


def count_kangxi_chars(text):
    """テキスト内に含まれる康煕部首・部首補助文字の数を集計"""
    if not text or not isinstance(text, str):
        return 0
    return sum(1 for ch in text if is_kangxi_or_supplement(ch))


def scan_dataset_kangxi_stats(data):
    """データセット全体の康煕部首の出現統計を集計"""
    stats = {
        "councils": 0,
        "meetings": 0,
        "materials": 0,
        "total": 0,
        "unique_chars": set(),
    }

    for c in data.get("councils", []):
        for field in ["name", "description"]:
            val = c.get(field, "")
            cnt = count_kangxi_chars(val)
            if cnt:
                stats["councils"] += cnt
                for ch in val:
                    if is_kangxi_or_supplement(ch):
                        stats["unique_chars"].add(ch)

    for m in data.get("meetings", []):
        for field in ["name", "summary"]:
            val = m.get(field, "")
            cnt = count_kangxi_chars(val)
            if cnt:
                stats["meetings"] += cnt
                for ch in val:
                    if is_kangxi_or_supplement(ch):
                        stats["unique_chars"].add(ch)
        for t in m.get("tags", []):
            cnt = count_kangxi_chars(t)
            if cnt:
                stats["meetings"] += cnt
                for ch in t:
                    if is_kangxi_or_supplement(ch):
                        stats["unique_chars"].add(ch)
        for a in m.get("agenda", []):
            cnt = count_kangxi_chars(a)
            if cnt:
                stats["meetings"] += cnt
                for ch in a:
                    if is_kangxi_or_supplement(ch):
                        stats["unique_chars"].add(ch)

        for mat in m.get("materials", []):
            val = mat.get("name", "")
            cnt = count_kangxi_chars(val)
            if cnt:
                stats["materials"] += cnt
                for ch in val:
                    if is_kangxi_or_supplement(ch):
                        stats["unique_chars"].add(ch)

    stats["total"] = stats["councils"] + stats["meetings"] + stats["materials"]
    return stats
