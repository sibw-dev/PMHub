#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
政策会議ウォッチ (PM-HUB) - 審議会・会議体情報取得Engine (Information Retrieval Engine)
docs/data.json の会議体マスター (councils) およびスクレイピングルール (scrapingRules) を読み込み、
高速・高精度な階層クロールおよび資料データ取得を実行する専用Engine
"""

import sys
import os
import json
import shutil
import urllib.request
import urllib.parse
import urllib.error
import http.cookiejar
import ssl
import re
import time
import random
import threading
import concurrent.futures
import argparse
import subprocess
import unicodedata
import difflib
from datetime import datetime, timedelta
from bs4 import BeautifulSoup
from utils import (
    setup_win32_utf8, get_browser_headers, save_data_json_with_backup,
    decode_html_bytes, get_rejected_identifiers, normalize_japanese_numbers, load_data_json,
    parse_japanese_date, normalize_text, CJK_RADICAL_REPLACEMENTS, normalize_url_for_matching,
    normalize_ministry_code
)
setup_win32_utf8()

# -------------------------------------------------------------
# Drop 115: モジュール分割（責務分離 & ファサード互換保証）
# -------------------------------------------------------------
try:
    from admin.crawler_modules import (
        interleave_by_host_and_ministry,
        interleave_by_ministry,
        get_council_host,
        extract_host,
        _extract_council_host,
        _build_other_ministry_domains_map,
        MINISTRY_DOMAINS,
        _MATERIAL_DIR_PREFIX_MAP,
        is_sns_pr_url,
        is_non_pdf_anchor_url,
        is_generic_index_url,
        is_generic_material_name,
        is_generic_title_text,
        is_preliminary_notice_page,
        is_static_asset_url,
        _is_parent_or_nav_url,
        _SNS_PR_DOMAINS,
        _GENERIC_INDEX_URL_PATTERNS,
        _GENERIC_INDEX_TITLE_KEYWORDS,
        _GENERIC_INDEX_EXACT_TITLES,
        GENERIC_MATERIAL_NAMES,
        GENERIC_TITLE_KEYWORDS,
        GENERIC_EXACT_ONLY_KEYWORDS,
        COMMON_NAV_KEYWORDS,
        NAV_EXCLUDE_TEXTS,
        GOV_SUFFIX_REGEX,
        _FALLBACK_MINISTRY_EXCLUSIONS,
        _MINISTRY_EXCLUSIONS_MAP,
        _GENERIC_MATERIAL_NAMES,
        _GENERIC_TITLE_PATTERNS,
        DEFAULT_DATE_REGEX,
        clean_meeting_title,
        recover_material_context,
        parse_txt_minutes,
        extract_page_title,
        _extract_date_from_url,
        _resolve_meeting_date,
    )
except ImportError:
    from crawler_modules import (
        interleave_by_host_and_ministry,
        interleave_by_ministry,
        get_council_host,
        extract_host,
        _extract_council_host,
        _build_other_ministry_domains_map,
        MINISTRY_DOMAINS,
        _MATERIAL_DIR_PREFIX_MAP,
        is_sns_pr_url,
        is_non_pdf_anchor_url,
        is_generic_index_url,
        is_generic_material_name,
        is_generic_title_text,
        is_preliminary_notice_page,
        is_static_asset_url,
        _is_parent_or_nav_url,
        _SNS_PR_DOMAINS,
        _GENERIC_INDEX_URL_PATTERNS,
        _GENERIC_INDEX_TITLE_KEYWORDS,
        _GENERIC_INDEX_EXACT_TITLES,
        GENERIC_MATERIAL_NAMES,
        GENERIC_TITLE_KEYWORDS,
        GENERIC_EXACT_ONLY_KEYWORDS,
        COMMON_NAV_KEYWORDS,
        NAV_EXCLUDE_TEXTS,
        GOV_SUFFIX_REGEX,
        _FALLBACK_MINISTRY_EXCLUSIONS,
        _MINISTRY_EXCLUSIONS_MAP,
        _GENERIC_MATERIAL_NAMES,
        _GENERIC_TITLE_PATTERNS,
        DEFAULT_DATE_REGEX,
        clean_meeting_title,
        recover_material_context,
        parse_txt_minutes,
        extract_page_title,
        _extract_date_from_url,
        _resolve_meeting_date,
    )


# LLM (Gemini API) の遅延初期化キャッシュ
_gemini_model = None

def get_gemini_model():
    """
    LLMフォールバックが必要な場合にのみ初期化する（遅延ロード）。
    通常運用（Heuristicモード）時の起動時間を短縮し、依存警告を抑制する。
    """
    global _gemini_model
    if _gemini_model is not None:
        return _gemini_model
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return None
    try:
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", category=FutureWarning)
            import google.generativeai as genai
        genai.configure(api_key=api_key)
        _gemini_model = genai.GenerativeModel('gemini-3.8-flash')
        return _gemini_model
    except Exception as e:
        print(f"[WARN] Failed to initialize Gemini model (gemini-3.8-flash): {e}")
        return None


DATA_JSON_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "docs", "data.json"))
ADMIN_DATA_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), "admin_data.json"))
BACKUP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "backups"))
LOGS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "logs"))

# 無効な日付プレフィックス（旧クローラー残骸などスコアリング対象外の日付パターン）
INVALID_DATE_PREFIXES = ("1312",)


# 組織常設資料（設置要綱・委員名簿・運営規程等）のキーワード（CR-20: 会議体資料であり開催回ではない）
ORGANIZATION_DOC_KEYWORDS = frozenset({
    '設置要綱', '設置要領', '設置根拠', '設置要項', '運営規程', '運営要領', '委員名簿', '構成員名簿',
    '名簿', '根拠法令', '関係法令', '申し合わせ', '運営規律', '規約', '設置趣旨', '運営方針',
    '構成員', '審議会の構成', '委員会の構成', 'の構成', '機構図', '組織図'
})


# 配付資料として不適切な汎用ナビゲーション・UIテキスト（事前除外用定数）
EXCLUDE_MATERIAL_NAMES = frozenset({
    '本文へ移動します', 'フッターへ移動します', '閉じる', 'メニューを閉じる',
    'メニューを開く', 'このページの先頭へ', '前のページへ戻る', '前のページへ',
    '先頭へ戻る', 'ページトップへ', 'ページ先頭へ', 'PAGE TOP', 'Page Top',
    'pagetop', 'トップへ', 'トップ', 'HOME', 'Home', '戻る', '印刷', '印刷する',
    '全ページを印刷する', '印刷する(新しいウィンドウで表示)', 'コンテンツへスキップ',
    '標準', '拡大', '色変更・音声読み上げ・ルビ振り', '文字サイズ', '文字の大きさ',
    '別ウィンドウで開く', '新しいウィンドウで開く', '（別ウィンドウで開く）',
    'JavaScriptが無効です', 'JavaScriptを有効にしてください',
    '傍聴される皆様への留意事項', '傍聴留意事項', '傍聴申込', '傍聴申込書', '傍聴申込用紙', '傍聴申込様式',
    '上記の注意事項に同意し、傍聴を希望される方はこちらでお申込みください'
})


def is_intermediate_html_material(name, url):
    """配付資料が末端ドキュメントではなく中間HTMLコンテナ・事前告知ページであるかを判定する。"""
    if not url:
        return False
    u = url.lower()
    if u.endswith('.pdf') or '.pdf?' in u or '.pdf#' in u:
        return False
    if not (u.endswith('.html') or u.endswith('.htm') or '/' in u):
        return False

    clean_n = name.strip() if name else ""
    generic_names = {
        '会議資料', '配付資料', '配布資料', '資料一覧', '配付資料一覧', '配布資料一覧',
        '会議資料一覧', '提出資料 (HTML)', '配付資料 (HTML)', '提出資料', '会議資料ページ',
        '議事次第・配付資料 (HTML)', '配付資料一覧ページ (HTML)', '議事次第・配付資料',
        '会議資料等', '配付資料等', '配布資料等', '開催案内', '案内', '開催告知'
    }
    if clean_n in generic_names or '配付資料一覧ページ' in clean_n or '議事次第・配付資料' in clean_n:
        return True
    # URLパスに /material/ や /materials/ を含むHTMLページで、リンク名がジェネリック資料名の場合
    if ('/material/' in u or '/materials/' in u) and (clean_n in generic_names or clean_n in ('資料', '配付資料', '配布資料')):
        return True
    return False


# CJK_RADICAL_REPLACEMENTS および normalize_text は admin/utils.py に一元集約（CR-86 / DRY原則徹底）


# ---------------------------------------------------------------------------
# Drop 92 (Track [Config-DB] Phase 1): 省庁ドメイン・新着ポータル・ホスト設定のDB一元化
# ---------------------------------------------------------------------------
_FALLBACK_MINISTRY_DOMAINS = {
    "MHLW": ["mhlw.go.jp"],
    "METI": ["meti.go.jp"],
    "MAFF": ["maff.go.jp"],
    "MOJ": ["moj.go.jp"],
    "CAO": ["cao.go.jp", "scj.go.jp", "cas.go.jp", "kantei.go.jp"],
    "CAS": ["cas.go.jp", "kantei.go.jp", "cao.go.jp"],
    "NPA": ["npa.go.jp"],
    "FSA": ["fsa.go.jp"],
    "MIC": ["soumu.go.jp"],
    "MOF": ["mof.go.jp"],
    "MEXT": ["mext.go.jp"],
    "MLIT": ["mlit.go.jp"],
    "MOE": ["env.go.jp"],
    "MOD": ["mod.go.jp"],
    "DIGITAL": ["digital.go.jp"],
    "CFA": ["cfa.go.jp"],
}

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


_OTHER_MINISTRY_DOMAINS_MAP = {}
MINISTRY_NEWS_PORTALS = {}
HOST_MAX_COUNCILS_PER_RUN = dict(_FALLBACK_HOST_MAX_COUNCILS_PER_RUN)
HOST_MAX_SUBPAGES_PER_COUNCIL = dict(_FALLBACK_HOST_MAX_SUBPAGES_PER_COUNCIL)


def load_ministry_and_host_configs_from_db(db_path=None, data=None):
    """
    SQLite マスターDB (admin/pmhub.db -> admin_configs) またはロード済み data 辞書から
    省庁別ドメイン (MINISTRY_DOMAINS)、新着ポータル (MINISTRY_NEWS_PORTALS)、
    およびホスト別レートリミット (HOST_RATE_LIMITS) を動的にロード・同期する。
    """
    global MINISTRY_DOMAINS, _OTHER_MINISTRY_DOMAINS_MAP, MINISTRY_NEWS_PORTALS, _MINISTRY_EXCLUSIONS_MAP
    global HOST_RATE_LIMITS, _DEFAULT_HOST_INTERVAL, _MIN_HOST_INTERVAL

    ministries_cfg = {}
    crawler_cfg = {}

    if isinstance(data, dict):
        ministries_cfg = data.get("ministries") or {}
        crawler_cfg = data.get("crawlerConfig") or {}

    if not ministries_cfg or not crawler_cfg:
        target_db = db_path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "pmhub.db")
        if os.path.exists(target_db):
            try:
                import sqlite3
                conn = sqlite3.connect(target_db)
                cur = conn.cursor()
                rows = dict(cur.execute(
                    "SELECT key, value_json FROM admin_configs WHERE key IN ('ministries', 'crawlerConfig');"
                ).fetchall())
                conn.close()
                if not ministries_cfg and "ministries" in rows:
                    ministries_cfg = json.loads(rows["ministries"])
                if not crawler_cfg and "crawlerConfig" in rows:
                    crawler_cfg = json.loads(rows["crawlerConfig"])
            except Exception:
                pass

    new_domains = {}
    new_portals = {}
    if isinstance(ministries_cfg, dict) and ministries_cfg:
        for raw_code, m_info in ministries_cfg.items():
            if not isinstance(m_info, dict):
                continue
            code = normalize_ministry_code(raw_code)
            d_list = list(m_info.get("domains") or [])
            if not d_list and m_info.get("officialUrl"):
                host = urllib.parse.urlparse(m_info["officialUrl"]).netloc.lower()
                if host.startswith("www."):
                    host = host[4:]
                if host:
                    d_list.append(host)
            if d_list:
                new_domains[code] = d_list
            p_list = m_info.get("newsPortals")
            if isinstance(p_list, list) and p_list:
                new_portals[code] = p_list

    if not new_domains:
        new_domains = dict(_FALLBACK_MINISTRY_DOMAINS)

    MINISTRY_DOMAINS.clear()
    MINISTRY_DOMAINS.update(new_domains)
    _OTHER_MINISTRY_DOMAINS_MAP.clear()
    _OTHER_MINISTRY_DOMAINS_MAP.update(_build_other_ministry_domains_map(MINISTRY_DOMAINS))

    if new_portals:
        MINISTRY_NEWS_PORTALS.clear()
        MINISTRY_NEWS_PORTALS.update(new_portals)

    # Drop 96: 省庁別除外設定のロード
    new_exclusions = {k: dict(v) for k, v in _FALLBACK_MINISTRY_EXCLUSIONS.items()}
    if isinstance(ministries_cfg, dict):
        for raw_code, m_info in ministries_cfg.items():
            if not isinstance(m_info, dict):
                continue
            code = normalize_ministry_code(raw_code)
            u_pats = list(m_info.get("exclude_url_patterns") or [])
            t_kws = list(m_info.get("exclude_title_keywords") or [])
            if u_pats or t_kws:
                cur_ex = new_exclusions.setdefault(code, {})
                if u_pats:
                    cur_ex["exclude_url_patterns"] = u_pats
                if t_kws:
                    cur_ex["exclude_title_keywords"] = t_kws
    _MINISTRY_EXCLUSIONS_MAP.clear()
    _MINISTRY_EXCLUSIONS_MAP.update(new_exclusions)

    if isinstance(crawler_cfg, dict):
        def_interval = crawler_cfg.get("default_host_interval")
        if isinstance(def_interval, (int, float)) and def_interval >= 0.35:
            _DEFAULT_HOST_INTERVAL = float(def_interval)
            _MIN_HOST_INTERVAL = _DEFAULT_HOST_INTERVAL
        hr_limits = crawler_cfg.get("host_rate_limits")
        if isinstance(hr_limits, dict) and hr_limits:
            HOST_RATE_LIMITS.clear()
            for h_key, h_val in hr_limits.items():
                if isinstance(h_val, (int, float)) and h_val >= 0.35:
                    HOST_RATE_LIMITS[str(h_key).lower().strip()] = float(h_val)
        hm_councils = crawler_cfg.get("host_max_councils_per_run")
        if isinstance(hm_councils, dict) and hm_councils:
            HOST_MAX_COUNCILS_PER_RUN.clear()
            HOST_MAX_COUNCILS_PER_RUN.update(_FALLBACK_HOST_MAX_COUNCILS_PER_RUN)
            for h_key, h_val in hm_councils.items():
                if isinstance(h_val, int) and h_val >= 1:
                    HOST_MAX_COUNCILS_PER_RUN[str(h_key).lower().strip()] = int(h_val)
        hm_subpages = crawler_cfg.get("host_max_subpages_per_council")
        if isinstance(hm_subpages, dict) and hm_subpages:
            HOST_MAX_SUBPAGES_PER_COUNCIL.clear()
            HOST_MAX_SUBPAGES_PER_COUNCIL.update(_FALLBACK_HOST_MAX_SUBPAGES_PER_COUNCIL)
            for h_key, h_val in hm_subpages.items():
                if isinstance(h_val, int) and h_val >= 1:
                    HOST_MAX_SUBPAGES_PER_COUNCIL[str(h_key).lower().strip()] = int(h_val)

    # Drop 99: scraping_rules から material_dir_prefix_map をロード
    new_dir_prefix_map = {}
    if isinstance(data, dict) and isinstance(data.get("scrapingRules"), dict):
        for r_obj in data["scrapingRules"].values():
            if isinstance(r_obj, dict) and isinstance(r_obj.get("material_dir_prefix_map"), dict):
                new_dir_prefix_map.update(r_obj["material_dir_prefix_map"])
    if not new_dir_prefix_map:
        target_db = db_path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "pmhub.db")
        if os.path.exists(target_db):
            try:
                import sqlite3
                conn = sqlite3.connect(target_db)
                cur = conn.cursor()
                for (r_json,) in cur.execute("SELECT rule_json FROM scraping_rules WHERE rule_json LIKE '%material_dir_prefix_map%';"):
                    r_obj = json.loads(r_json)
                    if isinstance(r_obj.get("material_dir_prefix_map"), dict):
                        new_dir_prefix_map.update(r_obj["material_dir_prefix_map"])
                conn.close()
            except Exception:
                pass
    _MATERIAL_DIR_PREFIX_MAP.clear()
    _MATERIAL_DIR_PREFIX_MAP.update(new_dir_prefix_map)

    return MINISTRY_DOMAINS, MINISTRY_NEWS_PORTALS

# 429 Quota Exceeded 回避用のサーキットブレーカーフラグ
LLM_QUOTA_BLOCKED = False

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

def load_crawler_config():
    data = load_data_json(ADMIN_DATA_FILE) or load_data_json(DATA_JSON_FILE) or {}
    config = data.get("crawlerConfig", {})
    return bool(config.get("crawl_llm_mode", config.get("llm_mode", False)))  # デフォルトは高速・安全な Heuristic モード

def get_daily_crawled_council_ids(data, daily_window_days=7, ref_dt=None):
    """
    直近 daily_window_days 日以内に Daily クロール（--from-ministry-news）で
    実際に巡回・更新された会議体IDのセットを返す（Drop 149）。
    """
    if not isinstance(data, dict) or not daily_window_days:
        return set()
    try:
        window_days = int(daily_window_days)
    except (ValueError, TypeError):
        return set()
    if window_days <= 0:
        return set()

    base_dt = ref_dt or datetime.now()
    cutoff_str = (base_dt - timedelta(days=window_days)).strftime("%Y/%m/%d")
    daily_ids = set()

    crawler_cfg = data.get("crawlerConfig") or {}
    daily_map = crawler_cfg.get("dailyCouncilLastCrawlTime") or {}
    if isinstance(daily_map, dict):
        for cid, ts in daily_map.items():
            if not cid or not ts:
                continue
            d_part = str(ts).strip()[:10].replace("-", "/")
            if len(d_part) == 10 and d_part >= cutoff_str:
                daily_ids.add(cid)

    for c in data.get("councils", []):
        cid = c.get("id")
        c_st = c.get("crawlStatus")
        if cid and isinstance(c_st, dict) and c_st.get("extractionMethod") == "ministry_news":
            last_att = str(c_st.get("lastAttempt") or "").strip()[:10].replace("-", "/")
            if len(last_att) == 10 and last_att >= cutoff_str:
                daily_ids.add(cid)

    return daily_ids


def load_councils_from_data_json(
    recent_years=2,
    include_closed=False,
    resume=False,
    ministry=None,
    new_only=False,
    exclude_daily=None,
    exclude_weekly=None,
    daily_window_days=7,
    weekly_recent_years=2,
):
    """
    docs/data.json から登録済みの全会議体 (COUNCILS) を読み込む。
    - 却下済み会議体・非アクティブ会議体はクロール対象外
    - CR-24: 法改正等で廃止された会議体（isClosed: true）はデフォルトでスキップ（include_closed=True で全件対象）
    - CR-24 / Drop 149: 3階層クロール排他・直近開催年数フィルタリング:
      - Weekly（recent_years=2 等）: デフォルト exclude_daily=True で直近7日以内の Daily 対象会議体を除外
      - Monthly（recent_years=0）: デフォルト exclude_daily=True かつ exclude_weekly=True で
        Daily 対象および Weekly 対象（直近2年以内開催・新規0件）を除外し、2年超未開催の休眠会議体のみ対象
      - 全件モード（recent_years='all' / 'none'）: デフォルト exclude_daily=False, exclude_weekly=False
    - CR-27: resume=True の場合、既に今回の実行で巡回済みの会議体をスキップ
    - ministry: 指定された省庁コード（例: FSA, MOF）のみに絞り込み
    """
    councils = []
    
    # 却下済みIDセットの読み込み
    rejected_ids, _, _ = get_rejected_identifiers()
    print(f"[INFO] 却下済み会議体 {len(rejected_ids)} 件をクロール対象から除外します。")
    if ministry:
        print(f"[INFO] 省庁フィルタ: {ministry.upper()} のみ対象にします。")

    data = load_data_json(DATA_JSON_FILE)
    raw_councils = data.get("councils", [])
    scraping_rules = data.get("scrapingRules", {})
    meetings = data.get("meetings", [])

    # 会議体ごとの最新開催日（実在日付）を事前算出
    council_latest_date = {}
    for m in meetings:
        mcid = m.get("councilId")
        mdt = m.get("date", "")
        if mdt and mdt != "2099/01/01":
            if mcid not in council_latest_date or mdt > council_latest_date[mcid]:
                council_latest_date[mcid] = mdt

    # 3階層排他フラグ解決（Drop 149）
    recent_str = str(recent_years).strip().lower() if recent_years is not None else "all"
    is_all_mode = recent_str in ("all", "none")
    is_monthly_zero_mode = recent_str in ("0", "0.0", "monthly")

    if exclude_daily is None:
        exclude_daily = not is_all_mode
    else:
        exclude_daily = bool(exclude_daily)

    if exclude_weekly is None:
        exclude_weekly = is_monthly_zero_mode
    else:
        exclude_weekly = bool(exclude_weekly)

    daily_crawled_ids = get_daily_crawled_council_ids(data, daily_window_days=daily_window_days) if exclude_daily else set()

    weekly_cutoff_date = None
    if exclude_weekly:
        try:
            w_years = float(weekly_recent_years)
            if w_years > 0:
                w_cutoff_dt = datetime.now() - timedelta(days=int(w_years * 365.25))
                weekly_cutoff_date = w_cutoff_dt.strftime('%Y/%m/%d')
        except (ValueError, TypeError):
            weekly_cutoff_date = None

    # 直近開催年数の基準日（カットオフ日）の計算
    cutoff_date = None
    if not is_all_mode and not is_monthly_zero_mode:
        try:
            years_float = float(recent_years)
            if years_float > 0:
                cutoff_dt = datetime.now() - timedelta(days=int(years_float * 365.25))
                cutoff_date = cutoff_dt.strftime('%Y/%m/%d')
        except (ValueError, TypeError):
            cutoff_date = None

    last_crawl_time_str = data.get("lastCrawlTime", "")

    inactive_count = 0
    closed_count = 0
    warp_skip_count = 0
    daily_skip_count = 0
    weekly_skip_count = 0
    dormant_count = 0
    resumed_skip_count = 0

    for item in raw_councils:
        cid = item.get("id")
        if cid in rejected_ids:
            continue

        # 0. 省庁フィルタのチェック（カンマ区切り複数指定に対応）
        if ministry:
            allowed_ministries = {m.strip().upper() for m in ministry.split(',') if m.strip()}
            if item.get("ministry", "").upper() not in allowed_ministries:
                continue

        # 新着限定フィルタ
        if new_only and not item.get("isNewlyDiscovered"):
            continue

        rule = scraping_rules.get(cid, {}) if isinstance(scraping_rules, dict) else {}
        if not rule and isinstance(scraping_rules, dict):
            rule = get_rule_for_target(scraping_rules, item)

        # 1. 非アクティブフラグのチェック
        if (
            item.get("is_active") is False
            or item.get("isActive") is False
            or (isinstance(rule, dict) and (rule.get("is_active") is False or rule.get("isActive") is False))
        ):
            inactive_count += 1
            continue

        # 2. CR-24: 法改正等による廃止会議体（isClosed: true）のチェック
        is_closed = item.get("isClosed") is True or (isinstance(rule, dict) and rule.get("isClosed") is True)
        if is_closed and not include_closed:
            closed_count += 1
            continue

        # 2.1. Drop 150: 国立国会図書館 WARP 凍結アーカイブURLの通常巡回除外
        if not include_closed and is_warp_archive_url(item.get("officialUrl") or item.get("url") or ""):
            warp_skip_count += 1
            continue

        # 2.5. Drop 149: Daily クロール対象会議体（直近 daily_window_days 日以内巡回済）の除外
        if exclude_daily and cid in daily_crawled_ids:
            daily_skip_count += 1
            continue

        # 2.6. Drop 149: Monthly クロール時、Weekly クロール対象会議体（直近2年以内開催・新規0件）を除外
        if exclude_weekly and weekly_cutoff_date:
            latest_date = council_latest_date.get(cid)
            if not latest_date or latest_date >= weekly_cutoff_date:
                weekly_skip_count += 1
                continue

        # 3. CR-24: 直近開催年数フィルタリング
        if cutoff_date:
            latest_date = council_latest_date.get(cid)
            # 開催実績があるが、最新開催日が基準日より古い場合は休眠会議体としてスキップ
            if latest_date and latest_date < cutoff_date:
                dormant_count += 1
                continue
            # 開催実績がない（0件またはダミー日付のみ）会議体は新規探索のためスキップせず含める

        # 4. CR-27: レジューム時の巡回済みスキップチェック
        if resume and last_crawl_time_str:
            c_status = item.get("crawlStatus", {})
            c_last = c_status.get("lastCrawled", "") if isinstance(c_status, dict) else ""
            # lastCrawled が前回のクロール開始以降の日付・時刻であれば巡回済みと判定
            if c_last and c_last >= last_crawl_time_str[:10]:
                resumed_skip_count += 1
                continue

        if item.get("officialUrl") or item.get("archiveUrl"):
            councils.append({
                "id": cid,
                "ministry": item.get("ministry"),
                "name": item.get("name"),
                "url": (item.get("archiveUrl") or item.get("officialUrl", "")).strip(),
                "officialUrl": (item.get("officialUrl") or "").strip(),
                "archiveUrl": (item.get("archiveUrl") or "").strip(),
                "latestMeetingDate": council_latest_date.get(cid, "未開催/不明")
            })

    if inactive_count > 0:
        print(f"[INFO] 非アクティブ会議体 {inactive_count} 件をクロール対象から除外しました。")
    if closed_count > 0:
        print(f"[INFO] 法改正等廃止会議体（isClosed: true） {closed_count} 件をクロール対象から除外しました。")
    if warp_skip_count > 0:
        print(f"[INFO] 国立国会図書館WARPアーカイブ会議体 {warp_skip_count} 件を通常クロール対象から除外しました。")
    if daily_skip_count > 0:
        print(f"[INFO] Dailyクロール対象会議体（直近 {daily_window_days} 日以内巡回済） {daily_skip_count} 件をクロール対象から除外しました。")
    if weekly_skip_count > 0:
        print(f"[INFO] Weeklyクロール対象会議体（直近 {weekly_recent_years} 年以内開催・新規0件） {weekly_skip_count} 件をMonthlyクロール対象から除外しました（基準日: {weekly_cutoff_date} より前の休眠会議体のみ対象）。")
    if dormant_count > 0:
        print(f"[INFO] 直近 {recent_years} 年未開催の休眠会議体 {dormant_count} 件をクロール対象からスキップしました（基準日: {cutoff_date} 以降を対象）。")
    if resumed_skip_count > 0:
        print(f"[INFO] レジューム再開: 巡回済み会議体 {resumed_skip_count} 件をスキップしました。")

    return councils


def load_scraping_rules(data=None):
    """docs/data.json の scrapingRules キーからスクレイピングルールを読み込み、必要に応じて scrapingRuleTemplates および councils URL を展開・マージする"""
    if data is None:
        data = load_data_json(DATA_JSON_FILE)
    if data:
        try:
            templates = data.get("scrapingRuleTemplates", {})
            raw_rules = data.get("scrapingRules", {})
            councils_map = {
                c["id"]: c for c in data.get("councils", [])
                if isinstance(c, dict) and c.get("id")
            }
            resolved_rules = {}
            for cid, r in raw_rules.items():
                if not isinstance(r, dict):
                    continue
                # is_active / isActive が明示的に False の場合はスキップ
                if r.get("is_active") is False or r.get("isActive") is False:
                    continue
                if "template" in r and r["template"] in templates:
                    tpl_name = r["template"]
                    # テンプレートをベースに個別オーバーライドをマージ
                    merged = dict(templates[tpl_name])
                    merged.update(r)
                    merged.pop("template", None)
                else:
                    merged = dict(r)

                # ネストされた rules 辞書が存在する場合はトップレベルにフラット化
                if isinstance(merged.get("rules"), dict):
                    nested = merged.pop("rules")
                    for k, v in nested.items():
                        if k not in merged:
                            merged[k] = v

                # councils マスター (SSOT) から officialUrl / archiveUrl を自動補完
                c_obj = councils_map.get(cid)
                if c_obj:
                    if not merged.get("officialUrl") and c_obj.get("officialUrl"):
                        merged["officialUrl"] = c_obj["officialUrl"]
                    if not merged.get("archiveUrl") and c_obj.get("archiveUrl"):
                        merged["archiveUrl"] = c_obj["archiveUrl"]

                merged["_council_id"] = cid
                resolved_rules[cid] = merged
            return resolved_rules
        except Exception as e:
            print(f"[WARN] Failed to load scrapingRules from data.json: {e}", file=sys.stderr)
    return {}


def build_url_rule_index(rules):
    """
    CR-91: ルール辞書から正規化公式URLによる逆引きマップを構築する。
    """
    url_map = {}
    if not isinstance(rules, dict):
        return url_map
    for cid, r in rules.items():
        if not isinstance(r, dict):
            continue
        for url_field in ("officialUrl", "target_url", "url", "archiveUrl"):
            u = r.get(url_field)
            if u and isinstance(u, str):
                nu = normalize_url_for_matching(u)
                if nu and nu not in url_map:
                    url_map[nu] = r
    return url_map


def get_rule_for_target(rules, target, url_rule_index=None):
    """
    CR-91: 会議体 target に対する最適なスクレイピングルールを取得する。
    1. 会議体ID (target["id"]) による直接取得
    2. 1で見つからない場合、公式URL (target["url"] / target["officialUrl"]) の正規化照合による逆引き
    3. 2で見つからない場合、archiveUrl の正規化照合による逆引き
    4. 全て見つからない場合は標準フォールバックルールを返す
    """
    if not isinstance(target, dict):
        return {"rule_id": "rule-fallback-v1", "rules": {}}

    c_id = target.get("id")
    if c_id and c_id in rules:
        return rules[c_id]

    if url_rule_index is None:
        url_rule_index = build_url_rule_index(rules)

    # URL逆引きフォールバック
    for u in (target.get("url"), target.get("officialUrl"), target.get("archiveUrl")):
        if u and isinstance(u, str):
            nu = normalize_url_for_matching(u)
            if nu and nu in url_rule_index:
                inherited = dict(url_rule_index[nu])
                inherited["_inherited_from_url"] = u
                return inherited

    return {
        "rule_id": "rule-fallback-v1",
        "rules": {}
    }

_RATE_LIMIT_LOCK = threading.Lock()
_LAST_REQUEST_TIME_BY_HOST = {}
_DEFAULT_HOST_INTERVAL = 0.5  # 同一ホストへの最低アクセス間隔（秒）（AGENTS.md ルール9: 0.35秒以上のレートリミット遵守）
_MIN_HOST_INTERVAL = _DEFAULT_HOST_INTERVAL  # 後方互換用

# CR-49 / Drop 92: ドメイン別アクセス間隔テーブル（SQLite admin_configs.crawlerConfig から動的ロード）
HOST_RATE_LIMITS = dict(_FALLBACK_HOST_RATE_LIMITS)
load_ministry_and_host_configs_from_db()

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
    base_interval = _get_host_interval(host)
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

_SSL_CONTEXT = None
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

_SSL_FALLBACK_CONTEXT = None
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

_thread_local = threading.local()
_ACTIVE_LOG_HANDLES = []
_LOG_HANDLE_LOCK = threading.Lock()

_waf_blocked_ministries = set()
_waf_blocked_hosts = set()
_waf_host_consecutive_failures = {}
WAF_HOST_BLOCK_THRESHOLD = 3
_WAF_BLOCK_LOCK = threading.Lock()
_WARP_ARCHIVE_HOSTS = ("warp.ndl.go.jp", "warp.da.ndl.go.jp")

# HTTP効率化 & WAF202緩和用 同一巡回内HTMLキャッシュ・条件付きGETキャッシュ・ホスト別Cookieセッション
_RUN_HTML_CACHE = {}
_RUN_HTML_CACHE_MAX_SIZE = 2000
_RUN_HTML_CACHE_LOCK = threading.Lock()

HTTP_CONDITIONAL_CACHE_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), ".http_cache.json"))
_HTTP_CONDITIONAL_CACHE = {}
_HTTP_CONDITIONAL_CACHE_MAX_SIZE = 500
_HTTP_CONDITIONAL_CACHE_LOCK = threading.Lock()

_HOST_COOKIE_JARS = {}
_HOST_COOKIE_LOCK = threading.Lock()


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
                curl_html = _fetch_with_curl(url, timeout=timeout)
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
            curl_html = _fetch_with_curl(url, timeout=timeout)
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
                curl_html = _fetch_with_curl(url, timeout=timeout)
                if curl_html:
                    _thread_local.last_fetch_error = None
                    if use_cache and cache_key:
                        _store_run_html_cache(cache_key, curl_html)
                    return curl_html
                safe_emit_log(f"  -> 🔴 [FETCH ERROR (SSL FB)] {url}: {fb_e}")
                _thread_local.last_fetch_error = f"FETCH ERROR (SSL FB): {fb_e}"
                return None
        curl_html = _fetch_with_curl(url, timeout=timeout)
        if curl_html:
            _thread_local.last_fetch_error = None
            if use_cache and cache_key:
                _store_run_html_cache(cache_key, curl_html)
            return curl_html
        safe_emit_log(f"  -> 🔴 [FETCH ERROR] {url}: {e}")
        _thread_local.last_fetch_error = f"FETCH ERROR: {e}"
        return None
    except Exception as e:
        curl_html = _fetch_with_curl(url, timeout=timeout)
        if curl_html:
            _thread_local.last_fetch_error = None
            if use_cache and cache_key:
                _store_run_html_cache(cache_key, curl_html)
            return curl_html
        safe_emit_log(f"  -> 🔴 [FETCH ERROR] {url}: {e}")
        _thread_local.last_fetch_error = f"FETCH ERROR: {e}"
        return None

def parse_materials_from_html(html, base_url, pdf_selector=None):
    """HTMLから全配布資料（公開PDF、HTML議事録、および非公開資料）を抽出（ポータルやヘッダー・ナビノイズは事前除外）"""
    materials = []
    if not html:
        return materials

    # CR-114: .txt テキスト議事録の場合はテキストパーサーで直接資料化
    if base_url and base_url.lower().endswith('.txt'):
        parsed = parse_txt_minutes(html, base_url)
        return parsed.get("materials", [])
        
    soup = BeautifulSoup(html, 'html.parser')
    
    # 1. Base URL consideration
    base_tag = soup.find('base', href=True)
    if base_tag:
        base_url = urllib.parse.urljoin(base_url, base_tag['href'])
    
    # 2. 共通ヘッダー・フッター・ナビゲーション領域の事前完全除去（スキップリンク・UIノイズの根本遮断）
    for noise_tag in soup(['header', 'footer', 'nav', 'aside', 'script', 'style']):
        if noise_tag.name not in ('body', 'html', 'main', 'article'):
            noise_tag.extract()
    for noise_id in ['header_navskip', 'js_drawer', 'header', 'footer', 'local_nav', 'gnavi', 'topic_path_head', 'sub_contents']:
        el = soup.find(id=noise_id)
        if el and el.name not in ('body', 'html', 'main', 'article'):
            el.extract()

    seen_urls = set()

    # 3. リンク抽出 (PDF文書およびHTML議事録・要旨)
    for a_tag in soup.find_all('a', href=True):
        href = a_tag['href'].strip()
        if not href or href.startswith('#') or href.startswith('javascript:'):
            continue
            
        # ハッシュアンカー付きURLのアンカー部分を正規化・判定
        if '#' in href and any(h in href.lower() for h in ['#contents', '#block_', '#header', '#footer', '#skip', '#main', '#page']):
            continue

        abs_url = urllib.parse.urljoin(base_url, href).replace(' ', '%20')
        if abs_url == base_url or abs_url in seen_urls:
            continue
        if abs_url.startswith('javascript:') or is_sns_pr_url(abs_url) or is_non_pdf_anchor_url(abs_url):
            continue
        if is_generic_index_url(abs_url):
            continue

        raw_text = normalize_text(a_tag.get_text(" ", strip=True))
        clean_name = re.sub(r'[\[\［\（\(]PDF[／/形式\:：\s\d\.\,KBMBkbmb]+[\]\］\）\)]', '', raw_text, flags=re.IGNORECASE).strip()
        clean_name = re.sub(r'［PDF形式：\d+.*?］', '', clean_name).strip()
        clean_name = normalize_text(clean_name)
        
        # ジェネリック資料名（「PDF」「資料」等）の場合、親行・周辺テキストから本来の資料名をスマート復元（CR-110）
        if is_generic_material_name(clean_name):
            clean_name = recover_material_context(a_tag, initial_name=clean_name)

        parsed_path = urllib.parse.urlparse(abs_url).path
        filename = os.path.basename(parsed_path)
        if 'gijiroku' in filename.lower() and (is_generic_material_name(clean_name) or clean_name in ('資料', '配付資料', '配布資料')):
            clean_name = "議事録"
        elif not clean_name:
            clean_name = filename if filename else "配付資料"

        if clean_name in EXCLUDE_MATERIAL_NAMES or any(k in clean_name for k in ['移動します', '公式ポータル', '公式ページ', '公式情報ポータル', '審議会・検討会等一覧', '公式掲載資料・ページ']) or any(kw in clean_name for kw in ['傍聴される皆様への留意事項', '傍聴留意事項', '傍聴申込', '傍聴希望', '傍聴案内', 'お申込みください', 'お申込みは', '傍聴される皆様へ']):
            continue

        # A. PDFおよび各種文書ファイル（動的ダウンロードURLやテキスト内[PDF]表記も網羅）
        is_dynamic_pdf = any(k in href.lower() for k in ['attachedfile/download', 'attachedfile', 'fileid=']) or (('[pdf' in raw_text.lower() or '（pdf' in raw_text.lower()) and not href.lower().endswith(('.html', '.htm', '/')))
        if href.lower().endswith(('.pdf', '.docx', '.xlsx', '.doc', '.xls')) or '/pdf/' in href.lower() or is_dynamic_pdf:
            seen_urls.add(abs_url)
            materials.append({
                "name": clean_name,
                "url": abs_url,
                "type": "PDF",
                "isPrivate": False
            })
        # B. HTML形式の議事録・議事要旨
        elif any(k in href.lower() for k in ['gijiroku', 'gijiyoshi', 'giji_yoshi', 'proceedings']) or any(k in clean_name for k in ['議事録', '議事要旨', '議事次第・配布資料']):
            seen_urls.add(abs_url)
            doc_name = clean_name
            if 'gijiroku' in href.lower() and ('議事録' not in doc_name):
                doc_name = "議事録"
            elif 'gijiyoshi' in href.lower() and ('議事要旨' not in doc_name):
                doc_name = "議事要旨"
            materials.append({
                "name": doc_name,
                "url": abs_url,
                "type": "HTML",
                "isPrivate": False
            })

    return materials


def _sort_subpage_urls_by_recency(urls):
    """URL内の数字（回次・西暦・ファイル番号等）を元に最新と思われる順（降順）に並び替える"""
    def key_fn(u):
        nums = re.findall(r'\d+', u)
        if nums:
            last_num = int(nums[-1])
            max_num = max(int(n) for n in nums)
            return (last_num, max_num)
        return (-1, -1)
    return sorted(urls, key=key_fn, reverse=True)


def _normalize_url_for_comparison(u):
    """プロトコルや末尾スラッシュ・フラグメントの差異を吸収して比較用キーを生成"""
    if not u or not isinstance(u, str):
        return ""
    u_clean = u.split('#')[0].strip()
    parsed = urllib.parse.urlparse(u_clean)
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip('/')
    query = parsed.query
    return f"{netloc}{path}{'?' + query if query else ''}"

def _filter_incremental_subpages(candidate_urls, existing_urls, max_unvisited=50, max_recent=1, full_check=False):
    """
    候補サブページ群を、登録済み開催回URLと照合して差分フィルタリングする（CR-10, CR-23）。
    - 未登録サブページ: 最大 max_unvisited 件（デフォルト50件）まで巡回
    - 更新確認サブページ: 既登録のうち最新 max_recent 件（デフォルト1件: 後日掲載資料対応）を巡回
    - 既登録過去サブページ: スキップ（巡回しない。full_check=True の場合は全件再検査）

    戻り値:
        target_urls: 巡回対象URLのリスト（最新順、未登録＋更新確認）
        stats: {"unvisited": int, "recent_update": int, "skipped_known": int, "total_targets": int}
    """
    if not candidate_urls:
        return [], {"unvisited": 0, "recent_update": 0, "skipped_known": 0, "total_targets": 0}

    # full_check が有効な場合は、既登録サブページも全件再検査対象とする
    eff_max_recent = 999999 if full_check else max_recent

    # 既登録URLの正規化セット
    existing_set = set()
    if existing_urls:
        for eu in existing_urls:
            norm_eu = _normalize_url_for_comparison(eu)
            if norm_eu:
                existing_set.add(norm_eu)

    unvisited_selected = []
    recent_selected = []
    skipped_known = []

    # candidate_urls は最新順（降順）にソート済みであることを前提とする
    for u in candidate_urls:
        norm_u = _normalize_url_for_comparison(u)
        if not norm_u:
            continue

        if norm_u in existing_set:
            if len(recent_selected) < eff_max_recent:
                recent_selected.append(u)
            else:
                skipped_known.append(u)
        else:
            if len(unvisited_selected) < max_unvisited:
                unvisited_selected.append(u)

    combined = unvisited_selected + recent_selected
    target_urls = _sort_subpage_urls_by_recency(combined)

    stats = {
        "unvisited": len(unvisited_selected),
        "recent_update": len(recent_selected),
        "skipped_known": len(skipped_known),
        "total_targets": len(target_urls)
    }
    return target_urls, stats


def _build_known_meeting_urls(meetings, recent_zero_mat_days=90, council_id=None):
    """
    既登録開催回の URL マップを構築する（Drop 112 / Drop 150）。
    直近 recent_zero_mat_days 日以内（または開催日未確認）で配付資料が 0 件の開催回は
    後日資料が掲載されるため、再巡回保証として除外（既訪問スキップ対象外）とする。
    """
    urls_map = {}
    cutoff_zero_date = ""
    if recent_zero_mat_days and recent_zero_mat_days > 0:
        cutoff_zero_date = (datetime.now() - timedelta(days=int(recent_zero_mat_days))).strftime("%Y/%m/%d")

    for m in (meetings or []):
        cid = m.get("councilId")
        if not cid:
            continue
        if council_id is not None and cid != council_id:
            continue

        mats = m.get("materials") or []
        if len(mats) == 0:
            m_date = str(m.get("date") or "").replace("-", "/")
            is_unconf = bool(m.get("isDateUnconfirmed")) or not m_date or m_date == "2099/01/01"
            if is_unconf or (cutoff_zero_date and m_date >= cutoff_zero_date):
                continue

        bucket = urls_map.setdefault(cid, set())
        u = m.get("officialUrl")
        if u:
            bucket.add(u)
        sub_u = m.get("subpageUrl")
        if sub_u:
            bucket.add(sub_u)
        for mat in mats:
            mat_u = mat.get("url")
            if mat_u and not mat_u.lower().endswith('.pdf'):
                bucket.add(mat_u)
    return urls_map


# 会議開催・回次・資料を示すアンカーテキスト判定パターン（CR-14: 投機的類推を排除し実リンクの文脈から判定）
ROUND_OR_DATE_TEXT_PATTERN = re.compile(
    r'(?:第\s*[0-9０-９一二三四五六七八九十百]+\s*(?:回|期|部会|分科会|WG|ワーキンググループ|委員会|会合)|'
    r'配付資料|配布資料|議事次第|議事録|議事要旨|開催状況|資料一覧|'
    r'(?:令和|平成)\s*(?:\d+|元)\s*年\s*\d+\s*月\s*\d+\s*日|\d{4}\s*年\s*\d+\s*月\s*\d+\s*日|\d{4}[/-]\d+[/-]\d+)',
    re.IGNORECASE
)

# デフォルトのサブページURL正規表現パターン（CR-14 / CR-40: 実在リンク判定用）
DEFAULT_SUBPAGE_URL_REGEX = re.compile(
    r'(?:dai\d+|\d+kai|kaisai|gijisidai|gijiroku|newpage_\d+|shingi2|session|meeting|siryou|bunkakai|\d{3,4}\.html?$|r0?\d+_\d+|r\d+kai|h\d+_\d+|r0?\d+-\d+|02tsushin\d+_\d+|proceedings/(?:material|outline)/|councils/[^/]+/[0-9a-f]{8}-)',
    re.IGNORECASE
)


def _compile_subpage_pattern(rule):
    """スクレイピングルールの subpage_discovery_pattern を安全に正規表現へコンパイルする。"""
    custom_pattern = rule.get("subpage_discovery_pattern") if isinstance(rule, dict) else None
    if not custom_pattern or not isinstance(custom_pattern, str):
        return None
    # href=["'](pattern)["'] や href="pattern" のプレフィックス・サフィックスを除去して純粋なURL正規表現に正規化
    p = custom_pattern.strip()
    p = re.sub(r'^href\s*=\s*(?:\[\\?["\']\\?["\']\]|["\']|\[["\']\])\s*', '', p, flags=re.I)
    p = re.sub(r'\s*(?:\[\\?["\']\\?["\']\]|["\']|\[["\']\])$', '', p)
    if p.startswith('(') and p.endswith(')'):
        depth = 0
        balanced = True
        for ch in p[1:-1]:
            if ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
                if depth < 0:
                    balanced = False
                    break
        if balanced and depth == 0:
            p = p[1:-1]
    p = p.strip()
    if p.startswith('?:'):
        p = f"({p})"
    try:
        return re.compile(p, re.IGNORECASE)
    except Exception:
        return None


def _passes_rule_url_filters(candidate_url, materials, parent_url, rule, custom_re=None):
    """
    個別会議体ルールの strict_subpage_pattern / exclude_subpage_url_patterns / require_subpage_url_patterns に
    候補URL（または親URL直書き時の資料URL群）が適合するかを判定する。
    """
    if not isinstance(rule, dict):
        return True
    cand_raw = (candidate_url or "").strip()
    cand_lower = cand_raw.lower()

    exclude_sub_urls = rule.get("exclude_subpage_url_patterns") or []
    if exclude_sub_urls and cand_lower and any(pat.lower() in cand_lower for pat in exclude_sub_urls):
        return False

    require_sub_urls = rule.get("require_subpage_url_patterns") or []
    if require_sub_urls and (not cand_lower or not any(pat.lower() in cand_lower for pat in require_sub_urls)):
        return False

    strict_custom = bool(custom_re and rule.get("strict_subpage_pattern"))
    if strict_custom:
        parent_clean = (parent_url or "").split("#")[0].rstrip("/").lower()
        cand_clean = cand_raw.split("#")[0].rstrip("/").lower()
        is_parent = (not cand_clean) or (cand_clean == parent_clean)
        if not is_parent:
            if not custom_re.search(cand_raw):
                return False
        else:
            mat_urls = [m.get("url", "") for m in (materials or []) if isinstance(m, dict) and m.get("url")]
            if not mat_urls or not any(custom_re.search(mu) for mu in mat_urls):
                return False

    return True


def _is_other_digital_council_url(candidate_url, target_url):
    """デジタル庁の会議体配下探索時、他会議体トップや自会議体トップ(/councils/<slug>)を開催回として誤抽出しないための除外判定"""
    if not candidate_url or not target_url:
        return False
    try:
        pc = urllib.parse.urlparse(candidate_url)
        pt = urllib.parse.urlparse(target_url)
    except Exception:
        return False
    if "digital.go.jp" not in pc.netloc.lower() or "digital.go.jp" not in pt.netloc.lower():
        return False
    t_parts = [s for s in (pt.path or "").split("/") if s]
    c_parts = [s for s in (pc.path or "").split("/") if s]
    if len(t_parts) >= 2 and t_parts[0].lower() == "councils" and len(c_parts) >= 2 and c_parts[0].lower() == "councils":
        # /councils/<slug>（2階層）は会議体トップページであり個別開催回ではない
        if len(c_parts) == 2:
            return True
        # 自会議体スラグ以外の他会議体配下も除外
        if c_parts[1].lower() != t_parts[1].lower():
            return True
    return False


def extract_actual_subpage_links(html, target_url, rule=None, return_meta=False):
    """
    親会議体URLまたはarchiveUrlのHTML内に実在するリンク（<a>タグ）から、
    アンカーテキストおよびURLパターンに基づき開催回サブページを確実に抽出する（CR-14）。
    URLの類推生成や投機的アクセスは一切行わない。
    return_meta=True の場合、(candidates, meta_map) のタプルを返す。
    """
    if not html or not target_url:
        return ([], {}) if return_meta else []

    soup = BeautifulSoup(html, 'html.parser')
    base_tag = soup.find('base', href=True)
    page_base_url = urllib.parse.urljoin(target_url, base_tag['href']) if base_tag else target_url
    target_domain = urllib.parse.urlparse(target_url).netloc.lower()

    custom_re = _compile_subpage_pattern(rule)

    candidates = []
    meta_map = {}
    seen = set()

    # Drop 113: 内閣府(CAO) council.html の終了会議体(#done01)セクション除外ガード
    done_nodes = set()
    if 'cao.go.jp' in target_url or 'council.html' in target_url:
        h2_done = soup.find(id='done01')
        if h2_done:
            done_nodes = set(h2_done.find_all_next())

    for a in soup.find_all('a', href=True):
        if done_nodes and a in done_nodes:
            continue
        href = a['href'].strip()
        if not href or href.startswith('#') or href.startswith('javascript:') or href.startswith('mailto:') or 'abolition_list.html' in href:
            continue
        href_clean = href.lower().split('?')[0].split('#')[0]
        # Drop 112: 不要静的アセット（画像、CSS、JS、フォント、メディア等）を水際で除外
        if href_clean.endswith((
            '.pdf', '.zip', '.doc', '.docx', '.xls', '.xlsx', '.jtd',
            '.jpg', '.jpeg', '.png', '.gif', '.svg', '.webp', '.ico', '.bmp',
            '.css', '.js', '.json', '.xml', '.rss',
            '.woff', '.woff2', '.ttf', '.eot', '.otf',
            '.mp4', '.mp3', '.wav', '.mov', '.avi'
        )):
            continue

        abs_url = urllib.parse.urljoin(page_base_url, href).replace(' ', '%20')
        parsed = urllib.parse.urlparse(abs_url)
        if parsed.scheme not in ('http', 'https'):
            continue

        # 同一ドメインのみ（他省庁や外部リンクは除外）
        if parsed.netloc.lower() != target_domain:
            continue

        # 同一ページや基底URLそのものは除外
        abs_clean = abs_url.split('#')[0].rstrip('/')
        target_clean = target_url.split('#')[0].rstrip('/')
        if abs_clean in seen:
            continue

        text = a.get_text(' ', strip=True)
        t_clean = re.sub(r'\s+', ' ', text).strip()
        t_stripped = re.sub(r'^[0-9０-９一二三四五六七八九十]+[．.、\s]+', '', t_clean).strip()

        # 汎用インデックスURLや親ナビURL・デジタル庁他会議体トップURLの除外（省庁・会議体ルール連動）
        if is_generic_index_url(abs_url, t_clean, rule=rule) or _is_parent_or_nav_url(abs_url, target_url) or _is_other_digital_council_url(abs_url, target_url):
            continue

        # 固有開催回URL（日付8桁やdai\d+など）である場合は、アンカーテキストが「配付資料」「配布資料」「議事要旨」等の一般的名称であっても除外せず探索対象とする
        is_strong_meeting_url = bool(re.search(r'(?:\b(?:19|20)\d{6}\b|dai\d+|\d+kai|kaisai|session|meeting|r0?\d+-\d+|h\d+-\d+|02tsushin\d+_\d+|councils/[^/]+/[0-9a-f]{8}-)', href_clean, re.I))

        # CR-19 / CR-20: ナビゲーション・広報・組織常設資料の厳格除外
        if t_clean in NAV_EXCLUDE_TEXTS or t_stripped in NAV_EXCLUDE_TEXTS:
            continue
        if any(kw in t_clean for kw in COMMON_NAV_KEYWORDS) or any(kw in t_stripped for kw in COMMON_NAV_KEYWORDS):
            continue
        if any(kw in t_clean for kw in ORGANIZATION_DOC_KEYWORDS) or any(kw in t_stripped for kw in ORGANIZATION_DOC_KEYWORDS):
            continue
        # 年度別一覧・年度アーカイブリンクの除外（例: 令和8年度, 2026年度, 令和元年度/平成31年度 等）
        if re.search(r'^(?:令和|平成|\d{4})\s*(?:度|年度)(?:/(?:令和|平成|\d{4})\s*(?:度|年度))?$', t_clean):
            continue

        # 報告書公表ページ・活動状況等の組織常設資料（回次「第X回」を含まない単独報告書リンク）の除外
        if (any(k in t_clean for k in ['報告書', '活動状況', '視察概要', '論点整理', '提言']) or any(k in abs_url.lower() for k in ['/report/', '/tosin/', '/katsudou/'])) and not re.search(r'第\s*\d+\s*回', t_clean):
            continue
        if not is_strong_meeting_url and not (custom_re and (custom_re.search(href) or custom_re.search(abs_url))) and any(kw == t_clean for kw in GENERIC_TITLE_KEYWORDS):
            continue

        # 開催告知・事前案内単体ページの除外
        if is_preliminary_notice_page(abs_url, t_clean):
            continue

        # 非会議リンク（調査、問い合わせ、イベント、セミナー等）の厳格除外
        if any(kw in t_clean for kw in ['能力開発基本調査', '調査の実施について', '問い合わせ先', '情報配信サービス', 'イベント概要', 'セミナーのご案内', '労使関係セミナー', '公募情報']):
            continue

        # 「関連リンク」「リンク集」等のセクション配下に配置された他施策・他会議リンクの除外
        prev_h = a.find_previous(['h1', 'h2', 'h3', 'h4'])
        if prev_h:
            prev_h_text = normalize_text(prev_h.get_text(' ', strip=True))
            if any(k in prev_h_text for k in ['関連リンク', 'リンク集', 'おすすめリンク', '関連施策', '関連情報']):
                continue


        # 親ページテーブル内のリンクの除外ガード
        parent_tr = a.find_parent('tr')
        if parent_tr:
            parent_tbl = parent_tr.find_parent('table')
            if parent_tbl:
                tbl_rows = parent_tbl.find_all('tr')
                if len(tbl_rows) >= 2:
                    # ヘッダー行を特定（最初の th を含む行、または tbl_rows[0]）
                    hdr_row = None
                    for r in tbl_rows[:3]:
                        if r.find_all('th'):
                            hdr_row = r
                            break
                    if not hdr_row:
                        hdr_row = tbl_rows[0]
                    hdr_cells = [c.get_text(strip=True) for c in hdr_row.find_all(['th', 'td'])]

                    # 1. 列ヘッダー判定: 「開催案内」「案内」「傍聴」列に配置されたリンクは事前告知のため除外
                    parent_td = a.find_parent(['td', 'th'])
                    if parent_td and hdr_cells:
                        row_cells = parent_tr.find_all(['td', 'th'])
                        try:
                            cell_idx = row_cells.index(parent_td)
                            if cell_idx < len(hdr_cells):
                                col_hdr = hdr_cells[cell_idx]
                                if any(k in col_hdr for k in ['開催案内', '案内', '傍聴', '開催告知']) and not any(k in col_hdr for k in ['資料', '議事', '次第', '結果', '概要']):
                                    continue
                        except ValueError:
                            pass

                    # 2. 回数列が存在し回数がハイフン/空の行（公表資料等）はサブページ探索から除外
                    r_col_idx = None
                    for c_idx, c_txt in enumerate(hdr_cells):
                        if any(k in c_txt for k in ['回数', '回次', '開催回']) or c_txt == '回':
                            r_col_idx = c_idx
                            break
                    if r_col_idx is not None:
                        tr_cells = parent_tr.find_all(['td', 'th'])
                        if len(tr_cells) > r_col_idx:
                            r_cell_txt = tr_cells[r_col_idx].get_text(strip=True)
                            tbl_has_rounds = any(
                                re.search(r'第\s*\d+\s*回', normalize_japanese_numbers(r.get_text(' ', strip=True)))
                                for r in tbl_rows[1:]
                            )
                            if tbl_has_rounds and (not r_cell_txt or re.match(r'^[-―ー–\s・/]+$', r_cell_txt) or not re.search(r'\d+', r_cell_txt)):
                                # 回数が存在しない資料行のリンクはサブページ探索候補から除外
                                continue

        # 判定1: アンカーテキストに回次・開催・日付・資料キーワードが含まれるか
        is_subpage_by_text = bool(ROUND_OR_DATE_TEXT_PATTERN.search(t_clean))

        # 判定2: URLパターンに合致するか
        # ※アンカーテキストに会議要素がない場合、単なる数字HTML等の一般的URLは候補から除外
        is_subpage_by_url = False
        if custom_re:
            is_subpage_by_url = bool(custom_re.search(href) or custom_re.search(abs_url))
        elif DEFAULT_SUBPAGE_URL_REGEX.search(href):
            has_strong_url_kw = bool(re.search(r'(?:dai\d+|\d+kai|kaisai|gijisidai|gijiroku|session|meeting|bunkakai|r0?\d+_\d+|r\d+kai|h\d+_\d+|r0?\d+-\d+|02tsushin\d+_\d+|proceedings|councils/[^/]+/[0-9a-f]{8}-)', href, re.IGNORECASE))
            if is_subpage_by_text or has_strong_url_kw:
                is_subpage_by_url = True

        strict_custom = bool(custom_re and rule and rule.get("strict_subpage_pattern"))
        if is_subpage_by_url or (not strict_custom and (is_subpage_by_text or is_strong_meeting_url)):
            seen.add(abs_clean)
            candidates.append(abs_url)

            # 親ページ側のアンカーおよび行コンテナから開催日とコンテキストテキストを先行抽出
            parent_date = None
            context_text = t_clean
            anchor_dates = extract_clean_dates_from_html(t_clean)
            if anchor_dates:
                parent_date = anchor_dates[0]
            else:
                parent_container = a.find_parent(['tr', 'li', 'dd', 'p', 'div'])
                if parent_container:
                    c_text = parent_container.get_text(' ', strip=True)
                    if parent_container.name == 'dd':
                        prev_dt = parent_container.find_previous_sibling('dt')
                        if prev_dt:
                            c_text = f"{prev_dt.get_text(' ', strip=True)} {c_text}"
                    c_dates = extract_clean_dates_from_html(c_text)
                    if c_dates:
                        parent_date = c_dates[0]
                    # 親コンテナに回次や会議名が含まれていればコンテキストとして活用
                    if any(kw in c_text for kw in ['第', '回', '検討会', '委員会', '審議会', '懇談会']):
                        c_first_line = c_text.splitlines()[0] if '\n' in c_text else c_text[:80]
                        context_text = c_first_line.strip()

            meta_map[abs_url] = {
                "anchor_text": context_text,
                "parent_date": parent_date
            }

    if return_meta:
        return candidates, meta_map
    return candidates


def _prioritize_meeting_date(sub_html, norm_sub_dates, url_date=None, parent_date=None):
    """
    サブページの複数候補日付から実際の開催日を先頭([0])に優先配置する（Drop 151）。
    優先順位:
      (a) 本文の「日時」「開催日」「開催日時」ラベル直後の日付（YYYY/MM/DD正規化で先頭挿入）
      (b) URL内日付 (url_date) と一致する候補日付
      (c) 親ページ抽出日付 (parent_date) と一致する候補日付
      (d) いずれにも該当しない場合は元のリストをそのまま返す
    """
    dates = list(norm_sub_dates or [])

    def _to_ymd(val):
        if not val:
            return None
        norm = normalize_japanese_numbers(unicodedata.normalize("NFKC", str(val)))
        dt = parse_japanese_date(norm)
        if dt and 1990 <= dt.year <= datetime.now().year + 2:
            return dt.strftime("%Y/%m/%d")
        return None

    # (a) 明示的な「日時」「開催日」「開催日時」「実施日」ラベル直後の日付を最優先
    if sub_html:
        text_clean = clean_html_for_dates(sub_html)
        if "<" in text_clean:
            text_clean = BeautifulSoup(text_clean, "html.parser").get_text(" ", strip=True)
        text_clean = normalize_japanese_numbers(unicodedata.normalize("NFKC", text_clean))
        text_clean = re.sub(r'(\d{4}年)[（\(][^）\)\n]+[）\)]\s*(\d{1,2}月\d{1,2}日)', r'\1\2', text_clean)
        text_clean = re.sub(r'((?:令和|平成)(?:\d+|元)年)[（\(][^）\)\n]+[）\)]\s*(\d{1,2}月\d{1,2}日)', r'\1\2', text_clean)
        text_clean = re.sub(r'\s+', ' ', text_clean)
        label_pat = (
            r'(?:開催日時|実施日時|開催日|実施日|(?<![更新掲載公表作成発行修正])日時)'
            r'\s*[:：]?\s*'
            r'((?:(?:令和|平成|昭和)\s*(?:\d+|元)|(?:\d{4}))\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日'
            r'|\d{4}\s*[/-]\s*\d{1,2}\s*[/-]\s*\d{1,2})'
        )
        for m in re.finditer(label_pat, text_clean):
            ymd_a = _to_ymd(re.sub(r'\s+', '', m.group(1)))
            if ymd_a:
                return [ymd_a] + [d for d in dates if _to_ymd(d) != ymd_a]

    # (b) URL埋め込み日付との一致
    ymd_url = _to_ymd(url_date)
    if ymd_url:
        for idx, d in enumerate(dates):
            if _to_ymd(d) == ymd_url:
                return [d] + [x for i, x in enumerate(dates) if i != idx]

    # (c) 親ページ側で先行抽出した日付との一致
    ymd_parent = _to_ymd(parent_date)
    if ymd_parent:
        for idx, d in enumerate(dates):
            if _to_ymd(d) == ymd_parent:
                return [d] + [x for i, x in enumerate(dates) if i != idx]

    return dates


def _crawl_subpages(target_url, html, rule, quirk_note, pdf_pattern, existing_urls=None, recheck_recent=1, full_check=False):
    """サブページの深掘りクロールロジック（CR-14: 親ページ実リンク解析型・CR-23: 最新1件更新確認＆過去回再検査ゼロ化）"""
    subpage_meetings = []
    additional_materials = []
    all_extracted_dates = []

    # CR-14: 親ページHTML内の実在リンク（<a>タグ）から、アンカーテキストとURLパターンでサブページを確実に抽出
    filtered_subpages, subpage_meta = extract_actual_subpage_links(html, target_url, rule, return_meta=True)

    if filtered_subpages:
        # 最新と思われる順（降順）にソートして差分巡回フィルタを適用
        sorted_subpages = _sort_subpage_urls_by_recency(filtered_subpages)
        target_subpages, inc_stats = _filter_incremental_subpages(
            sorted_subpages,
            existing_urls,
            max_unvisited=50,
            max_recent=recheck_recent,
            full_check=full_check
        )
        sub_budget = _get_host_subpage_budget(target_url)
        if sub_budget and len(target_subpages) > sub_budget:
            print(f"   [WAF負荷抑制] 厳格ホスト上限により今回探索サブページを最新 {sub_budget} 件へ制限 (候補 {len(target_subpages)} 件)")
            target_subpages = target_subpages[:sub_budget]
        if inc_stats["skipped_known"] > 0 or inc_stats["unvisited"] > 0:
            print(f"   [差分巡回探索キュー ({quirk_note})] 探索対象候補: 計 {inc_stats['total_targets']} 件 (未訪問候補 {inc_stats['unvisited']} 件, 更新確認 {inc_stats['recent_update']} 件) / 既登録スキップ {inc_stats['skipped_known']} 件")
        else:
            print(f"   [2回目情報取得Engine ({quirk_note})] サブページ {len(target_subpages)} 件を深掘り巡回中...")

        subpage_breakdown = {
            "extracted": 0,
            "preliminary_notice": 0,
            "no_materials": 0,
            "fetch_failed": 0,
            "non_meeting": 0
        }
        for sub_url in target_subpages:
            parsed_url = urllib.parse.urlparse(sub_url)
            if parsed_url.scheme not in ('http', 'https'):
                continue
            if sub_url.lower().endswith('.pdf'):
                continue

            # Drop 112: fetch_url() 内部の _rate_limit_host() に一元化（二重スリープ遅延を撤廃）
            sub_html = fetch_url(sub_url, referer=target_url)
            if sub_html:
                sub_soup = BeautifulSoup(sub_html, 'html.parser')
                sub_title = extract_page_title(sub_soup, rule, fallback_url=sub_url)

                # 開催案内・事前告知ページの即時判定と破棄（AGENTS.md 第11条・第12条）
                sub_page_title = sub_soup.title.string.strip() if sub_soup.title and sub_soup.title.string else ""
                h_texts = [h.get_text(" ", strip=True) for h in sub_soup.find_all(['h1', 'h2'])]
                if (
                    is_preliminary_notice_page(sub_url, sub_title, check_generic=True) or
                    is_preliminary_notice_page(sub_url, sub_page_title, check_generic=False) or
                    any(is_preliminary_notice_page(sub_url, h, check_generic=False) for h in h_texts)
                ):
                    subpage_breakdown['preliminary_notice'] += 1
                    continue

                sub_materials = parse_materials_from_html(sub_html, sub_url, pdf_pattern)
                
                # 2段階配付資料自動探索: もしPDF資料が0件（または議事録のみ）の場合、ページ内の明示的リンクを探索
                has_pdf = any(m.get("type") == "PDF" for m in sub_materials)
                if not has_pdf:
                    companion_candidates = []
                    for a in sub_soup.find_all('a', href=True):
                        h_lower = a['href'].lower()
                        if any(k in h_lower for k in ['gijishidai', 'shiryo', 'siryou', 'haifu']) and not h_lower.endswith('.pdf'):
                            comp_abs = urllib.parse.urljoin(sub_url, a['href'])
                            if comp_abs != sub_url and not _is_parent_or_nav_url(comp_abs, target_url) and not is_generic_index_url(comp_abs):
                                companion_candidates.append(comp_abs)
                    
                    for comp_url in list(dict.fromkeys(companion_candidates))[:3]:
                        # Drop 112: fetch_url() 内部の _rate_limit_host() に一元化
                        comp_html = fetch_url(comp_url, referer=sub_url)
                        if comp_html:
                            comp_mats = parse_materials_from_html(comp_html, comp_url, pdf_pattern)
                            comp_pdfs = [cm for cm in comp_mats if cm.get("type") == "PDF"]
                            if comp_pdfs:
                                for cp in comp_pdfs:
                                    if not any(m.get("url") == cp.get("url") for m in sub_materials):
                                        sub_materials.append(cp)
                                # 自身が議事録ページであれば議事録としても保持
                                if 'gijiroku' in sub_url.lower() and not any(m.get("url") == sub_url for m in sub_materials):
                                    sub_materials.append({
                                        "name": "議事録",
                                        "url": sub_url,
                                        "type": "HTML",
                                        "isPrivate": False
                                    })
                                break

                # 3段階配付資料自動展開: 抽出された資料リストに「会議資料」「資料」等のHTMLページがある場合、そのリンク先を取得して内部の末端PDF資料を展開
                html_materials = [m for m in sub_materials if (m.get('url', '').endswith('.html') or m.get('url', '').endswith('.htm'))]
                for hm in html_materials[:5]:
                    hm_url = hm.get('url')
                    hm_name = hm.get('name', '')
                    if any(k in hm_name for k in ['会議資料', '配付資料', '配布資料', '資料一覧', '資料']) or re.search(r'\d+kai\.html$', hm_url):
                        time.sleep(0.35)
                        hm_html = fetch_url(hm_url, referer=sub_url)
                        if hm_html:
                            expanded_mats = parse_materials_from_html(hm_html, hm_url, pdf_pattern)
                            for em in expanded_mats:
                                if em.get('type') == 'PDF' and not any(m.get('url') == em.get('url') for m in sub_materials):
                                    sub_materials.append(em)

                raw_sub_dates = extract_clean_dates_from_html(sub_html, rule.get("date_regex", DEFAULT_DATE_REGEX))
                norm_sub_dates = [normalize_japanese_numbers(d) for d in raw_sub_dates]
                p_date = subpage_meta.get(sub_url, {}).get("parent_date") if subpage_meta else None
                url_date = _extract_date_from_url(sub_url) if sub_url else None
                norm_sub_dates = _prioritize_meeting_date(sub_html, norm_sub_dates, url_date=url_date, parent_date=p_date)
                # 親ページ側（リンク行・アンカー）から先行抽出した開催日をフォールバック適用
                if not norm_sub_dates and p_date:
                    norm_sub_dates.append(normalize_japanese_numbers(p_date))
                # CR-16: 本文および親リンクから日付が取れなかった場合、サブページURLから日付をフォールバック復元
                if not norm_sub_dates and url_date:
                    norm_sub_dates.append(url_date)
                all_extracted_dates.extend(norm_sub_dates)

                if not sub_materials:
                    subpage_breakdown['no_materials'] += 1
                else:
                    subpage_breakdown['extracted'] += 1
                subpage_meetings.append({
                    "subpageUrl": sub_url,
                    "name": sub_title,
                    "title": sub_title,
                    "pageTitle": sub_page_title,
                    "extractedMaterialsCount": len(sub_materials),
                    "materials": sub_materials,
                    "extractedDates": list(dict.fromkeys(norm_sub_dates))[:2]
                })
                additional_materials.extend(sub_materials)

        # Drop 133: 探索結果の内訳詳細ログ出力
        if target_subpages:
            detail_parts = []
            if subpage_breakdown["extracted"] > 0:
                detail_parts.append(f"開催回情報取得 {subpage_breakdown['extracted']} 件")
            if inc_stats.get("recent_update", 0) > 0:
                detail_parts.append(f"更新確認 {inc_stats['recent_update']} 件")
            if inc_stats.get("skipped_known", 0) > 0:
                detail_parts.append(f"既登録スキップ {inc_stats['skipped_known']} 件")

            non_meeting_parts = []
            if subpage_breakdown["preliminary_notice"] > 0:
                non_meeting_parts.append(f"事前告知除外 {subpage_breakdown['preliminary_notice']} 件")
            if subpage_breakdown["no_materials"] > 0:
                non_meeting_parts.append(f"配付資料なし {subpage_breakdown['no_materials']} 件")
            if subpage_breakdown["fetch_failed"] > 0:
                non_meeting_parts.append(f"取得失敗 {subpage_breakdown['fetch_failed']} 件")
            if subpage_breakdown["non_meeting"] > 0:
                non_meeting_parts.append(f"非対象URL {subpage_breakdown['non_meeting']} 件")

            non_meeting_total = sum(subpage_breakdown[k] for k in ["preliminary_notice", "no_materials", "fetch_failed", "non_meeting"])
            if non_meeting_total > 0:
                sub_detail = f" [{', '.join(non_meeting_parts)}]" if non_meeting_parts else ""
                detail_parts.append(f"非開催回リンク {non_meeting_total} 件{sub_detail}")

            print(f"   [差分巡回結果 ({quirk_note})] 探索対象: 計 {inc_stats['total_targets']} 件（{', '.join(detail_parts)}）")
    return subpage_meetings, additional_materials, all_extracted_dates


def _extract_meetings_from_parent_table(html, target_url, council_name, rule=None, pdf_pattern=None):
    """
    親ページ内のテーブル（<table>）を行（<tr>）単位で走査し、
    各開催回の「回次・開催日・配付資料リスト」を一体抽出する。
    """
    if not html:
        return []

    soup = BeautifulSoup(html, 'html.parser')
    base_tag = soup.find('base', href=True)
    page_base = urllib.parse.urljoin(target_url, base_tag['href']) if base_tag else target_url
    custom_re = _compile_subpage_pattern(rule)

    meetings = []
    tables = soup.find_all('table')

    for table in tables:
        rows = table.find_all('tr')
        if len(rows) < 2:
            continue

        # ヘッダー行の確認（回数、日時、開催日、資料、議題、議事、次第、年度等のキーワード）
        header_text = ' '.join(r.get_text(' ', strip=True) for r in rows[:2])
        is_candidate_table = any(k in header_text for k in ['回', '日', '資料', '議題', '議事', '次第', '年度', '開催'])
        if not is_candidate_table:
            continue

        # ヘッダー内の回数列インデックス特定およびテーブル全体の第X回存在判定
        header_cells = [c.get_text(strip=True) for c in rows[0].find_all(['th', 'td'])]
        round_col_idx = None
        for c_idx, c_txt in enumerate(header_cells):
            if any(k in c_txt for k in ['回数', '回次', '開催回']) or c_txt == '回':
                round_col_idx = c_idx
                break

        table_has_round_numbers = any(
            re.search(r'第\s*\d+\s*回', normalize_japanese_numbers(r.get_text(' ', strip=True)))
            for r in rows[1:]
        )

        for row in rows:
            cells = row.find_all(['td', 'th'])
            if len(cells) < 2:
                continue

            # 回数列が存在しテーブル内に第X回が存在する場合、回数セルが空またはハイフン等の行は公表資料行として除外
            if table_has_round_numbers and round_col_idx is not None and len(cells) > round_col_idx:
                round_cell_text = cells[round_col_idx].get_text(strip=True)
                if not round_cell_text or re.match(r'^[-―ー–\s・/]+$', round_cell_text) or not re.search(r'\d+', round_cell_text):
                    continue

            row_text = row.get_text(' ', strip=True)
            norm_text = normalize_japanese_numbers(row_text)
            clean_search_text = re.sub(r'[\s\u2000-\u200f]+', '', norm_text)

            # 1. 回次の抽出
            sess_match = re.search(r'第\s*(\d+)\s*回', norm_text) or re.search(r'第(\d+)回', clean_search_text)
            round_num = int(sess_match.group(1)) if sess_match else None

            # 2. 日付の抽出（空白・全角スペース混入に対応した clean_search_text から抽出、CR-54 元号略記対応、CR-100 ドット元号対応）
            date_matches = re.findall(r'(?:令和|平成)(?:\d+|元)年\d{1,2}月\d{1,2}日|\d{4}年\d{1,2}月\d{1,2}日|\d{4}[/-]\d{1,2}[/-]\d{1,2}|(?<![a-zA-Z\d])[RHSrhs]\s*(?:\d+|元)[./-]\d{1,2}[./-]\d{1,2}(?![a-zA-Z\d])|(?<![a-zA-Z\d])\d{1,2}\.\d{1,2}\.\d{1,2}(?![a-zA-Z\d])', clean_search_text)
            if not date_matches:
                date_matches = re.findall(r'(?:令和|平成)\s*(?:\d+|元)\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日|\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日|\d{4}[/-]\d{1,2}[/-]\d{1,2}|(?<![a-zA-Z\d])[RHSrhs]\s*(?:\d+|元)[./-]\d{1,2}[./-]\d{1,2}(?![a-zA-Z\d])|(?<![a-zA-Z\d])\d{1,2}\.\d{1,2}\.\d{1,2}(?![a-zA-Z\d])', norm_text)
            meet_date = None
            for d in date_matches:
                clean_d = re.sub(r'[\s\u2000-\u200f]+', '', d)
                val = validate_and_normalize_date(clean_d)
                if val:
                    dt = parse_japanese_date(val)
                    if dt:
                        meet_date = dt.strftime('%Y/%m/%d')
                        break

            # 回次も日付も取れない行はヘッダーや名簿等のためスキップ
            if not round_num and not meet_date:
                continue

            # テーブル内に正規回次（第X回）が存在するテーブルで、回次が取れない行（公表資料等）はスキップ
            if table_has_round_numbers and not round_num:
                continue

            # 3. 配付資料および個別URLの抽出
            row_materials = []
            candidate_html_pages = []
            row_official_url = target_url
            for a in row.find_all('a', href=True):
                # 列ヘッダー判定: 「開催案内」「案内」「傍聴」列に配置されたリンクは事前告知のため除外
                parent_cell = a.find_parent(['td', 'th'])
                if parent_cell and header_cells:
                    try:
                        cell_idx = cells.index(parent_cell)
                        if cell_idx < len(header_cells):
                            col_hdr = header_cells[cell_idx]
                            if any(k in col_hdr for k in ['開催案内', '案内', '傍聴', '開催告知']) and not any(k in col_hdr for k in ['資料', '議事', '次第', '結果', '概要']):
                                continue
                    except ValueError:
                        pass

                href = a['href'].strip()
                if not href or href.startswith('#') or href.startswith('javascript:'):
                    continue
                abs_url = urllib.parse.urljoin(page_base, href).replace(' ', '%20')
                if abs_url.startswith('javascript:') or is_sns_pr_url(abs_url) or is_non_pdf_anchor_url(abs_url):
                    continue
                if is_generic_index_url(abs_url) or _is_parent_or_nav_url(abs_url, target_url):
                    continue

                raw_mat_name = a.get_text(' ', strip=True)
                clean_mat_name = re.sub(r'[\（\(\［\[]PDF.*?[）\)\］\]]', '', raw_mat_name, flags=re.IGNORECASE).strip()
                clean_mat_name = re.sub(r'NEW\s*\d+月\d+日', '', clean_mat_name).strip()

                if is_generic_material_name(clean_mat_name):
                    clean_mat_name = recover_material_context(a, initial_name=clean_mat_name)

                fn = os.path.basename(urllib.parse.urlparse(abs_url).path)
                if 'gijiroku' in fn.lower() and (is_generic_material_name(clean_mat_name) or clean_mat_name in ('資料', '配付資料', '配布資料')):
                    clean_mat_name = "議事録"
                elif not clean_mat_name:
                    clean_mat_name = "配付資料"

                clean_mat_name = normalize_text(clean_mat_name)

                if clean_mat_name in EXCLUDE_MATERIAL_NAMES or any(k in clean_mat_name for k in ['移動します', '公式ポータル', '公式ページ', '公式情報ポータル', '審議会・検討会等一覧', '公式掲載資料・ページ']) or any(kw in clean_mat_name for kw in ['傍聴される皆様への留意事項', '傍聴留意事項', '傍聴申込', '傍聴希望', '傍聴案内', 'お申込みください', 'お申込みは', '傍聴される皆様へ']):
                    continue

                is_pdf = href.lower().endswith(('.pdf', '.docx', '.xlsx', '.doc', '.xls')) or '/pdf/' in href.lower()
                is_intermediate = is_intermediate_html_material(clean_mat_name, abs_url)
                fn_lower = fn.lower()
                is_pure_minutes = not is_intermediate and (
                    any(k in clean_mat_name for k in ['議事録', '議事要旨', '議事概要', '議事録（HTML）', '議事要旨（HTML）']) or
                    (any(k in fn_lower for k in ['gijiroku', 'gijiyoshi', 'proceedings']) and not is_generic_material_name(clean_mat_name))
                )

                if is_pdf:
                    row_materials.append({
                        "name": clean_mat_name,
                        "url": abs_url,
                        "type": "PDF"
                    })
                elif is_pure_minutes:
                    row_materials.append({
                        "name": clean_mat_name,
                        "url": abs_url,
                        "type": "HTML"
                    })
                elif href.endswith('.html') or href.endswith('.htm'):
                    candidate_html_pages.append({
                        "name": clean_mat_name,
                        "url": abs_url
                    })
                    if row_official_url == target_url:
                        row_official_url = abs_url

            # 4. 行内に直接 PDF がない場合、candidate_html_pages から展開
            if not any(m.get('type') == 'PDF' for m in row_materials) and candidate_html_pages:
                for cand in candidate_html_pages[:3]:
                    c_url = cand['url']
                    c_html = fetch_url(c_url, timeout=6)
                    if c_html:
                        sub_mats = parse_materials_from_html(c_html, c_url, pdf_pattern)
                        pdf_sub_mats = [sm for sm in sub_mats if sm.get('type') == 'PDF']
                        if pdf_sub_mats:
                            for psm in pdf_sub_mats:
                                if not any(rm['url'] == psm['url'] for rm in row_materials):
                                    row_materials.append(psm)
                        else:
                            # PDF がない場合、中間HTMLコンテナ・事前告知ページ（is_intermediate_html_material）は資料にフォールバック採用しない
                            cand_name = cand.get('name', '')
                            if not is_intermediate_html_material(cand_name, c_url):
                                if not any(rm['url'] == c_url for rm in row_materials):
                                    row_materials.append({
                                        "name": cand_name or "資料",
                                        "url": c_url,
                                        "type": "HTML"
                                    })

            # 資料も個別URLもない行はスキップ
            # 資料も個別URLもない行の判定:
            # テーブルに正規回次（第X回）が存在し、本行にも回次(round_num)がある正当な開催回であれば、
            # 配付資料がWeb未掲載（0件）であっても開催回として保持する（Drop 111: HIRAI Pitch等での他回資料重複フォールバック誤爆を防止）
            if not row_materials and row_official_url == target_url:
                if not (table_has_round_numbers and round_num):
                    continue

            if rule and not _passes_rule_url_filters(row_official_url, row_materials, target_url, rule, custom_re=custom_re):
                continue

            # Drop 124 Guard: 同一会合ディレクトリ（daiX/ 等）の複数行を1つの開催回へ統合
            # （親テーブル内で次第・要旨・概要が別行に分かれていても別会議として分割しない）
            d_key = None
            if row_official_url and row_official_url != target_url:
                parsed_u = urllib.parse.urlparse(row_official_url)
                d_path = os.path.dirname(parsed_u.path)
                if d_path and d_path not in ('/', '') and re.search(r'/(?:dai|round|kai|r0\d_dai)\d+', d_path, re.I):
                    d_key = d_path.rstrip('/')

            existing_meet = None
            if d_key:
                for em in meetings:
                    em_u = em.get("subpageUrl", "")
                    if em_u and em_u != target_url:
                        em_dpath = os.path.dirname(urllib.parse.urlparse(em_u).path).rstrip('/')
                        if em_dpath == d_key:
                            existing_meet = em
                            break

            if existing_meet:
                # 既に同一会合ディレクトリの開催回が存在する場合、配付資料をマージしてスキップ
                ex_mats = existing_meet.setdefault("materials", [])
                ex_urls = {m.get("url") for m in ex_mats if m.get("url")}
                for rm in row_materials:
                    if rm.get("url") not in ex_urls:
                        ex_mats.append(rm)
                        ex_urls.add(rm.get("url"))
                existing_meet["extractedMaterialsCount"] = len(ex_mats)
                continue

            # 会議名・タイトルの決定
            if round_num:
                meet_title = f"第{round_num}回 {council_name}"
            else:
                meet_title = f"{council_name}"

            meetings.append({
                "subpageUrl": row_official_url,
                "name": meet_title,
                "title": meet_title,
                "extractedMaterialsCount": len(row_materials),
                "materials": row_materials,
                "extractedDates": [meet_date] if meet_date else [],
                "isFromParentTable": True
            })

    return meetings


def _extract_meetings_from_parent_sections(html, target_url, council_name, rule=None, pdf_pattern=None):
    """
    親ページ内の見出し（<h2>, <h3>, <h4>）を行・ブロック単位で走査し、
    各開催回（第X回〜）の「回次・開催日・配付資料リスト」を一体抽出する。
    消防庁や内閣官房等の見出し直下に資料リストが並ぶ構造に対応。
    """
    if not html:
        return []

    soup = BeautifulSoup(html, 'html.parser')
    base_tag = soup.find('base', href=True)
    page_base = urllib.parse.urljoin(target_url, base_tag['href']) if base_tag else target_url
    custom_re = _compile_subpage_pattern(rule)

    # ノイズ要素（nav, aside, footer, header 等）を除去
    for tag in soup(['nav', 'aside', 'footer', 'script', 'style', 'header']):
        tag.decompose()
    for el in soup.find_all(id=re.compile(r'(side|nav|footer|header|menu|breadcrumb|popup|modal)', re.I)):
        if el.name not in ('body', 'html'):
            el.decompose()
    for el in soup.find_all(class_=re.compile(r'(side|nav|footer|header|menu|breadcrumb|related)', re.I)):
        if el.name not in ('body', 'html'):
            el.decompose()

    headings = soup.find_all(['h2', 'h3', 'h4'])
    meetings = []
    report_materials = []

    for h in headings:
        h_text = h.get_text(' ', strip=True)
        norm_h = normalize_japanese_numbers(h_text)

        # 報告書・とりまとめ見出しの検知
        if any(k in norm_h for k in ['報告書', '取りまとめ', 'とりまとめ']) and not re.search(r'第\s*\d+\s*回', norm_h):
            cur = h.next_sibling
            while cur:
                if getattr(cur, 'name', None) in ['h2', 'h3', 'h4']:
                    break
                if getattr(cur, 'name', None):
                    for a in cur.find_all('a', href=True):
                        href = a['href'].strip()
                        if href.endswith('.pdf'):
                            abs_url = urllib.parse.urljoin(page_base, href).replace(' ', '%20')
                            mat_name = normalize_text(a.get_text(' ', strip=True)) or '報告書'
                            report_materials.append({'name': mat_name, 'url': abs_url, 'type': 'PDF'})
                cur = cur.next_sibling
            continue

        sess_match = re.search(r'第\s*(\d+)\s*回', norm_h)
        if not sess_match:
            continue

        round_num = int(sess_match.group(1))

        # 日付抽出（元号・西暦対応）
        clean_search_text = re.sub(r'[\s\u2000-\u200f]+', '', norm_h)
        # CR-126: 行政サイト日付誤植補正（例: 令和元年11年15日 -> 令和元年11月15日）
        clean_search_text = re.sub(r'((?:令和|平成|昭和)(?:\d+|元)年)\s*(\d{1,2})年(\d{1,2}日)', r'\1\2月\3', clean_search_text)
        # CR-126: 複数日範囲表記の開始日抽出補正（例: 4月13～17日 -> 4月13日, 4月18～19日 -> 4月18日）
        clean_search_text = re.sub(r'(\d{1,2}月\d{1,2})\s*[～~ー―\-\u301C\uFF5E]\s*(?:\d{1,2}月)?\d{1,2}日', r'\1日', clean_search_text)
        date_matches = re.findall(r'(?:令和|平成)(?:\d+|元)年\d{1,2}月\d{1,2}日|\d{4}年\d{1,2}月\d{1,2}日|\d{4}[/-]\d{1,2}[/-]\d{1,2}', clean_search_text)

        meet_date = None
        for d in date_matches:
            val = validate_and_normalize_date(d)
            if val:
                dt = parse_japanese_date(val)
                if dt:
                    meet_date = dt.strftime('%Y/%m/%d')
                    break

        # 直下の資料探索
        mats = []
        candidate_html_pages = []
        cur = h.next_sibling
        while cur:
            if getattr(cur, 'name', None) in ['h2', 'h3', 'h4']:
                break
            if getattr(cur, 'name', None):
                for a in cur.find_all('a', href=True):
                    href = a['href'].strip()
                    if not href or href.startswith('#') or href.startswith('javascript:'):
                        continue
                    abs_url = urllib.parse.urljoin(page_base, href).replace(' ', '%20')
                    if abs_url.startswith('javascript:') or is_sns_pr_url(abs_url) or is_non_pdf_anchor_url(abs_url):
                        continue
                    if is_generic_index_url(abs_url) or _is_parent_or_nav_url(abs_url, target_url):
                        continue

                    raw_mat_name = a.get_text(' ', strip=True)
                    clean_mat_name = re.sub(r'[\（\(\［\[]PDF.*?[）\)\］\]]', '', raw_mat_name, flags=re.IGNORECASE).strip()
                    clean_mat_name = re.sub(r'NEW\s*\d+月\d+日', '', clean_mat_name).strip()

                    if is_generic_material_name(clean_mat_name):
                        clean_mat_name = recover_material_context(a, initial_name=clean_mat_name)

                    fn = os.path.basename(urllib.parse.urlparse(abs_url).path)
                    if 'gijiroku' in fn.lower() and (is_generic_material_name(clean_mat_name) or clean_mat_name in ('資料', '配付資料', '配布資料')):
                        clean_mat_name = "議事録"
                    elif not clean_mat_name:
                        clean_mat_name = "配付資料"

                    clean_mat_name = normalize_text(clean_mat_name)

                    if clean_mat_name in EXCLUDE_MATERIAL_NAMES or any(k in clean_mat_name for k in ['移動します', '公式ポータル', '公式ページ', '公式情報ポータル', '審議会・検討会等一覧', '公式掲載資料・ページ']) or any(kw in clean_mat_name for kw in ['傍聴される皆様への留意事項', '傍聴留意事項', '傍聴申込', '傍聴希望', '傍聴案内', 'お申込みください', 'お申込みは', '傍聴される皆様へ']):
                        continue

                    is_pdf = href.lower().endswith(('.pdf', '.docx', '.xlsx', '.doc', '.xls')) or '/pdf/' in href.lower()
                    is_intermediate = is_intermediate_html_material(clean_mat_name, abs_url)
                    fn_lower = fn.lower()
                    is_pure_minutes = not is_intermediate and (
                        any(k in clean_mat_name for k in ['議事録', '議事要旨', '議事概要', '議事録（HTML）', '議事要旨（HTML）']) or
                        (any(k in fn_lower for k in ['gijiroku', 'gijiyoshi', 'proceedings']) and not is_generic_material_name(clean_mat_name))
                    )

                    if is_pdf:
                        mats.append({
                            "name": clean_mat_name,
                            "url": abs_url,
                            "type": "PDF"
                        })
                    elif is_pure_minutes:
                        mats.append({
                            "name": clean_mat_name,
                            "url": abs_url,
                            "type": "HTML"
                        })
                    elif href.endswith('.html') or href.endswith('.htm'):
                        candidate_html_pages.append({
                            "name": clean_mat_name,
                            "url": abs_url
                        })
            cur = cur.next_sibling

        # 資料も日付もない場合はスキップ
        if not mats and not candidate_html_pages and not meet_date:
            continue

        # 直下にPDFがなくHTML候補がある場合
        if not any(m.get('type') == 'PDF' for m in mats) and candidate_html_pages:
            for cand in candidate_html_pages[:3]:
                c_url = cand['url']
                c_html = fetch_url(c_url, timeout=6)
                if c_html:
                    sub_mats = parse_materials_from_html(c_html, c_url, pdf_pattern)
                    pdf_sub_mats = [sm for sm in sub_mats if sm.get('type') == 'PDF']
                    if pdf_sub_mats:
                        for psm in pdf_sub_mats:
                            if not any(rm['url'] == psm['url'] for rm in mats):
                                mats.append(psm)
                    else:
                        cand_name = cand.get('name', '')
                        if not is_intermediate_html_material(cand_name, c_url):
                            if not any(rm['url'] == c_url for rm in mats):
                                mats.append({
                                    "name": cand_name or "資料",
                                    "url": c_url,
                                    "type": "HTML"
                                })

        if rule and not _passes_rule_url_filters(target_url, mats, target_url, rule, custom_re=custom_re):
            continue

        meet_title = f"第{round_num}回 {council_name}"
        meetings.append({
            "subpageUrl": target_url,
            "round_num": round_num,
            "name": meet_title,
            "title": meet_title,
            "extractedMaterialsCount": len(mats),
            "materials": mats,
            "extractedDates": [meet_date] if meet_date else [],
            "isFromParentSection": True
        })

    # 報告書資料があれば最終回に付与
    if report_materials and meetings:
        last_m = max(meetings, key=lambda m: m.get('round_num', 0))
        for rm in report_materials:
            if not any(m['url'] == rm['url'] for m in last_m['materials']):
                last_m['materials'].append(rm)
                last_m['extractedMaterialsCount'] = len(last_m['materials'])

    return meetings


def clean_html_for_dates(html_str):
    """ヘッダー・フッター・サイドバー・パンくず・スキップリンク等のノイズを除去して本文ブロックを抽出"""
    if not html_str:
        return ""
    try:
        soup = BeautifulSoup(html_str, 'html.parser')
        # 1. ノイズタグの除去
        for tag in soup(['nav', 'aside', 'footer', 'script', 'style', 'header']):
            tag.decompose()

        # 2. スキップリンク・ジャンプリンクの事前明示的除去
        for a_tag in soup.find_all('a', href=True):
            href = a_tag['href'].strip()
            aid = a_tag.get('id', '')
            acls = ' '.join(a_tag.get('class', []))
            if href.startswith('#') and any(k in href.lower() for k in ['content', 'main', 'skip', 'jump']):
                a_tag.decompose()
            elif any(k in aid.lower() for k in ['jump', 'skip', 'navskip']):
                a_tag.decompose()
            elif any(k in acls.lower() for k in ['jump', 'skip', 'navskip']):
                a_tag.decompose()

        # 3. ナビゲーション・フッター系ID/Class要素の除去
        for el in soup.find_all(id=re.compile(r'(side|nav|footer|header|menu|breadcrumb|popup|modal)', re.I)):
            if el.name not in ('body', 'html'):
                el.decompose()
        for el in soup.find_all(class_=re.compile(r'(side|nav|footer|header|menu|breadcrumb|popup|modal)', re.I)):
            if el.name not in ('body', 'html'):
                el.decompose()

        # 4. 本文ブロックコンテナの探索
        # main または article タグが存在すれば最優先
        main_tag = soup.find(['main', 'article'])
        if main_tag and len(main_tag.get_text(strip=True)) > 50:
            return str(main_tag)

        # 特定クラス（p-details 等の会議詳細コンテナ）が存在すれば優先
        detail_container = soup.find('div', class_=re.compile(r'(p-details|meeting-detail|kaigi-detail)', re.I))
        if detail_container and len(detail_container.get_text(strip=True)) > 50:
            return str(detail_container)

        block_tags = ['div', 'section']
        candidates = []
        # \b(main|content)\b に厳格マッチさせ、小さなパーツへの縮退を防止
        for tag_name in block_tags:
            for el in soup.find_all(tag_name, id=re.compile(r'\b(main|content)\b|^l-(main|content)', re.I)):
                candidates.append(el)
            for el in soup.find_all(tag_name, class_=re.compile(r'\b(main|content)\b|^l-(main|content)', re.I)):
                candidates.append(el)

        body_text_len = len(soup.body.get_text(strip=True)) if soup.body else 0
        if candidates:
            best_el = max(candidates, key=lambda el: len(el.get_text(strip=True)))
            best_len = len(best_el.get_text(strip=True))
            # 候補のテキストが極端に短くなく、かつbodyの重要部分を占めている場合のみ採用
            if best_len > 100 and (body_text_len == 0 or best_len >= body_text_len * 0.3):
                return str(best_el)

        return str(soup.body) if soup.body else str(soup)
    except Exception:
        return html_str

def validate_and_normalize_date(date_str):
    """
    抽出された日付文字列が実在する妥当な日付（1990年〜2035年、月1〜12、日1〜31）であるかを検証し、
    正規化された文字列または None を返す。
    """
    if not date_str or not isinstance(date_str, str):
        return None
    dt = parse_japanese_date(date_str)
    if not dt:
        return None
    max_year = datetime.now().year + 2
    if 1990 <= dt.year <= max_year and 1 <= dt.month <= 12 and 1 <= dt.day <= 31:
        return date_str.strip()
    return None

def extract_clean_dates_from_html(html_str, date_regex_pattern=r'(?<![\d\w\/\-])(?:(?:令和|平成)(?:\d+|元)年\d{1,2}月\d{1,2}日|\d{4}年\d{1,2}月\d{1,2}日|\d{4}[/-]\d{1,2}[/-]\d{1,2})(?![\d\w\/\-])'):
    """更新日・掲載日などのノイズや不正パターンを除去して会議開催日を抽出"""
    cleaned_html = clean_html_for_dates(html_str)
    # NFKC正規化（康煕部首・全角英数・記号の正規化）
    cleaned_html = unicodedata.normalize('NFKC', cleaned_html)
    # 全角数字を半角に正規化
    cleaned_html = normalize_japanese_numbers(cleaned_html)
    # CR-126: 行政サイト日付誤植補正（例: 令和元年11年15日 -> 令和元年11月15日）
    cleaned_html = re.sub(
        r'((?:令和|平成|昭和)\s*(?:\d+|元)\s*年|\b\d{4}\s*年)\s*(\d{1,2})\s*年\s*(\d{1,2})\s*日',
        r'\1\2月\3日',
        cleaned_html
    )
    # CR-126: 複数日範囲表記の開始日抽出補正（例: 4月13～17日 -> 4月13日, 4月18～19日 -> 4月18日）
    cleaned_html = re.sub(
        r'(\d{1,2})\s*月\s*(\d{1,2})\s*[～~ー―\-\u301C\uFF5E]\s*(?:\d{1,2}\s*月\s*)?\d{1,2}\s*日',
        r'\1月\2日',
        cleaned_html
    )
    # 和暦・西暦表記内の空白を除去 (例: 令和　８年　９月　７日 -> 令和8年9月7日)
    cleaned_html = re.sub(
        r'(?:(令和|平成)\s*(\d+|元)|\b(\d{4}))\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日',
        lambda m: f"{m.group(1)}{m.group(2)}年{m.group(4)}月{m.group(5)}日" if m.group(1) else f"{m.group(3)}年{m.group(4)}月{m.group(5)}日",
        cleaned_html
    )

    # 年号併記の括弧を除去 (例: 2026年（令和8年）3月24日 -> 2026年3月24日)
    cleaned_html = re.sub(r'(\d{4}年)[（\(][^）\)\n]+[）\)]\s*(\d{1,2}月\d{1,2}日)', r'\1\2', cleaned_html)
    cleaned_html = re.sub(r'((?:令和|平成)(?:\d+|元)年)[（\(][^）\)\n]+[）\)]\s*(\d{1,2}月\d{1,2}日)', r'\1\2', cleaned_html)
    raw_dates = re.findall(date_regex_pattern, cleaned_html)
    flat_raw_dates = []
    for item in raw_dates:
        if isinstance(item, tuple):
            non_empty = [s for s in item if s]
            if non_empty:
                flat_raw_dates.append(non_empty[0])
        elif isinstance(item, str):
            flat_raw_dates.append(item)
    
    # 優先判定: 「実施日」「開催日時」「開催日」に直結する日付文字列があれば最優先で抽出
    explicit_matches = re.findall(r'(?:実施日|開催日|開催日時)\s*[:：]?\s*((?:(?:令和|平成)(?:\d+|元)年|\d{4}年)\d{1,2}月\d{1,2}日|\d{4}[/-]\d{1,2}[/-]\d{1,2})', cleaned_html)
    valid_explicit = []
    if explicit_matches:
        for em in explicit_matches:
            em_str = em[0] if isinstance(em, tuple) else em
            vd = validate_and_normalize_date(normalize_japanese_numbers(em_str))
            if vd and vd not in valid_explicit:
                valid_explicit.append(vd)

    # 「更新日: 2024年X月X日」「掲載日: ...」などの直前ラベル付きの日付を除外
    filtered_dates = []
    for d in flat_raw_dates:
        # 直前ラベルに「更新日」「掲載日」「公表日」「作成日」「施行期日」「適用期日」等が含まれる場合は除外
        escaped_d = re.escape(d)
        if re.search(r'(?:更新日|最終更新|掲載日|公表日|作成日|ページID|copyright|施行期日|施行日|施行|適用期日|適用日|公布の日|公布日|施行予定|適用予定)[^。\n]{0,30}' + escaped_d, cleaned_html, re.I):
            continue
        valid_d = validate_and_normalize_date(d)
        if valid_d:
            filtered_dates.append(valid_d)

    # 明示的な開催日/実施日を最優先とし、残りの抽出日付を統合（順序保持・重複排除）
    combined_dates = []
    for vd in valid_explicit + filtered_dates:
        if vd not in combined_dates:
            combined_dates.append(vd)

    return combined_dates


def calculate_past_year_count(extracted_dates, ref_date=None):
    """抽出された日付から過去1年間の開催数を算出。トップページ等に日付がなければ ('-', False) を返す"""
    if ref_date is None:
        ref_date = datetime.now()
    if not extracted_dates:
        return "-", False
    
    parsed_dates = []
    for d_str in extracted_dates:
        dt = parse_japanese_date(d_str)
        if dt:
            parsed_dates.append(dt)
            
    if not parsed_dates:
        return "-", False
        
    one_year_ago = ref_date - timedelta(days=365)
    unique_past_year_dates = set([dt.strftime('%Y-%m-%d') for dt in parsed_dates if one_year_ago <= dt <= ref_date])
    return len(unique_past_year_dates), True

def discover_subpage_links(html, base_url):
    """トップページHTMLから会議の個別ページへの実在リンクを発見する（CR-14: 投機的類推排除）"""
    candidates = extract_actual_subpage_links(html, base_url)
    
    # 優先度ソート: 議事次第（gijishidai）、配付資料（shiryo）、ディレクトリトップ（index.html/末尾スラッシュ）を議事録単体より優先
    def subpage_priority(url):
        u_low = url.lower()
        if any(k in u_low for k in ['gijishidai', 'shiryo', 'siryou', 'haifu']):
            return 3
        if u_low.endswith('/') or u_low.endswith('/index.html') or 'dai' in u_low or 'kai' in u_low:
            return 2
        if 'gijiroku' in u_low:
            return 1
        return 0

    candidates.sort(key=subpage_priority, reverse=True)
    return candidates[:12]  # 最大12サブページを優先巡回

def extract_via_llm_single(url, html, target_name):
    """単一ページに対してLLM抽出を実行する"""
    global LLM_QUOTA_BLOCKED
    model = get_gemini_model()
    if not model or LLM_QUOTA_BLOCKED:
        return [], []
        
    soup = BeautifulSoup(html, 'html.parser')
    for script in soup(["script", "style"]):
        script.extract()
    body_text = soup.get_text(separator=' ', strip=True)
    body_text = re.sub(r'\s+', ' ', body_text)[:5000]
    
    prompt = f"""
以下の官公庁会議（{target_name}）のウェブページの内容から、配付資料のリストと開催日を抽出してください。
URL: {url}

必ず以下のJSONスキーマに従って出力してください。Markdownコードブロックは含めないでください。
{{
  "materials": [
    {{"name": "資料名", "url": "資料のURL"}}
  ],
  "extractedDates": [
    "2023-12-01", "2024-01-15" (日付の配列、YYYY-MM-DD形式、和暦は西暦に変換)
  ]
}}

本文:
{body_text}
"""
    try:
        response = model.generate_content(prompt)
        result_text = response.text.strip()
        if result_text.startswith("```json"): result_text = result_text[7:]
        if result_text.startswith("```"): result_text = result_text[3:]
        if result_text.endswith("```"): result_text = result_text[:-3]
        
        data = json.loads(result_text.strip())
        materials = data.get("materials", [])
        
        for m in materials:
            if m.get("url") and not m["url"].startswith("http"):
                m["url"] = urllib.parse.urljoin(url, m["url"])
                
        return materials, data.get("extractedDates", [])
    except Exception as e:
        err_str = str(e)
        if "429" in err_str or "quota" in err_str.lower():
            LLM_QUOTA_BLOCKED = True
            print(f"[WARN] Gemini API クォータ制限 (429) を検知しました。以降の巡回は高速 Heuristic ルール抽出モードで安全に継続します。")
        else:
            print(f"[WARN] LLM Extraction failed for {url}: {e}")
        return [], []

def extract_via_llm(target_url, html, target_name):
    """LLM抽出（トップページ + サブページ巡回）"""
    global LLM_QUOTA_BLOCKED
    model = get_gemini_model()
    if not model or LLM_QUOTA_BLOCKED:
        return [], []
    
    # Step 1: トップページ抽出
    all_materials, all_dates = extract_via_llm_single(target_url, html, target_name)
    
    # Step 2: サブページ発見・巡回
    if not LLM_QUOTA_BLOCKED:
        subpage_urls = discover_subpage_links(html, target_url)
        if subpage_urls:
            print(f"   [LLM Subpage Crawl] {len(subpage_urls)} 件のサブページを巡回中...")
            for sub_url in subpage_urls:
                if LLM_QUOTA_BLOCKED:
                    break
                sub_html = fetch_url(sub_url, referer=target_url)
                if sub_html:
                    sub_materials, sub_dates = extract_via_llm_single(sub_url, sub_html, target_name)
                    all_materials.extend(sub_materials)
                    all_dates.extend(sub_dates)
    
    # 重複排除
    seen_urls = set()
    unique_materials = []
    for m in all_materials:
        key = m.get("url", m.get("name", ""))
        if key not in seen_urls:
            seen_urls.add(key)
            unique_materials.append(m)
    
    unique_dates = list(dict.fromkeys(all_dates))
    return unique_materials, unique_dates

def get_unconfirmed_meetings_count(data):
    """docs/data.json の meetings 内で開催日未確定（2099/01/01 または isDateUnconfirmed: True）の開催回件数を集計"""
    if not data or not isinstance(data, dict):
        return 0
    count = 0
    for m in data.get("meetings", []):
        d = str(m.get("date", "")).strip()
        if d.startswith("2099") or m.get("isDateUnconfirmed"):
            count += 1
    return count

def determine_crawl_result(unique_materials, norm_date_matches, subpage_meetings=None, page_title=""):
    """
    抽出された配付資料、開催日、開催回データ、ページタイトルの品質を総合評価し、
    クロール成否（success / partial / failed）およびその理由（resultReason）を判定する。
    """
    materials = unique_materials or []
    dates = norm_date_matches or []
    subpages = subpage_meetings or []
    title = (page_title or "").strip()

    has_materials = len(materials) > 0
    has_pdf = any(m.get("type") == "PDF" or str(m.get("url", "")).lower().endswith(".pdf") for m in materials)

    # 正常な実在開催日（2099ダミーや無効プレフィックス 1312 を除く）
    valid_dates = [
        d for d in dates
        if d and not str(d).startswith("2099") and not str(d).startswith("1312")
    ]
    has_valid_dates = len(valid_dates) > 0
    has_subpages = len(subpages) > 0
    clean_title = clean_meeting_title(title)
    is_generic_title = is_generic_title_text(clean_title) if clean_title else False

    # 1. サブページ開催回または親テーブル開催回が抽出されている場合
    if has_subpages:
        sub_with_mats = any(len(s.get("materials", [])) > 0 for s in subpages)
        sub_with_dates = any(len(s.get("extractedDates", [])) > 0 for s in subpages)
        if sub_with_mats and (sub_with_dates or has_valid_dates):
            return "success", f"開催回 {len(subpages)} 件を検出（資料・日付完備）"
        elif sub_with_mats:
            return "success", f"開催回 {len(subpages)} 件を検出（資料完備）"
        else:
            return "partial", f"開催回 {len(subpages)} 件を検出したが資料が0件"

    # 2. トップページ単独での抽出
    if has_materials and has_valid_dates:
        if is_generic_title:
            return "partial", f"資料 {len(materials)} 件・開催日 {len(valid_dates)} 件を検出したがタイトルが汎用見出し（{title}）"
        if has_pdf:
            return "success", f"PDF配付資料 {len(materials)} 件・開催日 {len(valid_dates)} 件を正常取得"
        else:
            return "success", f"配付資料 {len(materials)} 件・開催日 {len(valid_dates)} 件を正常取得"

    if has_materials and not has_valid_dates:
        reason = "開催日未取得（資料のみ検出）"
        if dates and any(str(d).startswith("2099") for d in dates):
            reason = "開催日が未確定（2099/01/01ダミー）かつ資料のみ検出"
        return "partial", reason

    if not has_materials and has_valid_dates:
        return "partial", f"開催日のみ検出（資料0件: {valid_dates[0]}）"

    return "failed", "配付資料・開催日・個別開催回のいずれも検出できませんでした"

def execute_rule_retrieval(target, html, rule_item, use_llm=False, recheck_recent=1, full_check=False):
    """多段情報取得Engine (高速Heuristicルール優先 → 未抽出時LLMフォールバック)"""
    global LLM_QUOTA_BLOCKED
    rule = rule_item.get("rules") if (isinstance(rule_item, dict) and isinstance(rule_item.get("rules"), dict)) else (rule_item if isinstance(rule_item, dict) else {})
    quirk_note = rule_item.get("ministryQuirk", "標準抽出ルール") if isinstance(rule_item, dict) else "標準抽出ルール"
    
    title_match = re.search(r'<title>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
    page_title = title_match.group(1).strip() if title_match else target["name"]

    unique_materials = []
    norm_date_matches = []
    subpage_meetings = []
    extraction_method = "none"
    
    # Stage 1: 高速・網羅的な Heuristic ルール抽出 (scrapingRules 準拠)
    pdf_pattern = rule.get("pdf_selector", r'href=["\']([^"\']+\.pdf)["\']')
    top_materials = parse_materials_from_html(html, target["url"], pdf_pattern)
    
    # ディープクロールは常に実行（スマート差分探索エンジンによりサブページを深掘りして配付資料を収集）
    all_extracted_dates = []
    existing_urls = target.get("existing_meeting_urls")
    new_meetings, new_materials, new_dates = _crawl_subpages(
        target["url"], html, rule, quirk_note, pdf_pattern, existing_urls=existing_urls,
        recheck_recent=recheck_recent, full_check=full_check
    )
    subpage_meetings.extend(new_meetings)
    top_materials.extend(new_materials)
    all_extracted_dates.extend(new_dates)

    # 親ページテーブル解析の実行（テーブル構造から各開催回の回次・日付・資料を直接抽出）
    table_meetings = _extract_meetings_from_parent_table(html, target["url"], target["name"], rule, pdf_pattern)
    if table_meetings:
        print(f"   [親ページテーブル解析] 親ページ内から {len(table_meetings)} 件の開催回を検出しました。")
        subpage_meetings.extend(table_meetings)
        for tm in table_meetings:
            top_materials.extend(tm.get("materials", []))
            all_extracted_dates.extend(tm.get("extractedDates", []))

    # 親ページセクション解析の実行（h2/h3等の見出し構造から各開催回の回次・日付・資料を直接抽出）
    section_meetings = _extract_meetings_from_parent_sections(html, target["url"], target["name"], rule, pdf_pattern)
    if section_meetings:
        # 既にテーブルから抽出された回次と重複しないものだけを追加
        existing_rounds = set()
        for tm in table_meetings:
            sess = extract_session_numbers(tm.get("name", ""))
            existing_rounds.update(sess)
        filtered_sections = []
        for sm in section_meetings:
            s_sess = extract_session_numbers(sm.get("name", ""))
            if not s_sess or not any(s in existing_rounds for s in s_sess):
                filtered_sections.append(sm)
        if filtered_sections:
            print(f"   [親ページセクション解析] 親ページ見出し構造から {len(filtered_sections)} 件の開催回を検出しました。")
            subpage_meetings.extend(filtered_sections)
            for sm in filtered_sections:
                top_materials.extend(sm.get("materials", []))
                all_extracted_dates.extend(sm.get("extractedDates", []))


    seen_keys = set()
    for m in top_materials:
        key = m["url"] if m["url"] != "#" else m["name"]
        if key not in seen_keys:
            seen_keys.add(key)
            unique_materials.append(m)

    raw_date_matches = extract_clean_dates_from_html(html, rule.get("date_regex", DEFAULT_DATE_REGEX))
    top_norm_dates = [normalize_japanese_numbers(d) for d in raw_date_matches]
    all_extracted_dates.extend(top_norm_dates)
    norm_date_matches = list(dict.fromkeys(all_extracted_dates))
    
    if unique_materials or norm_date_matches or subpage_meetings:
        extraction_method = "rule"
    else:
        # Stage 2: ルールで0件の場合のみ LLM (Gemini API) フォールバックを試行
        if use_llm and not LLM_QUOTA_BLOCKED and get_gemini_model():
            print(f"   [Stage 2 Fallback] ルール未検出 → LLM Extraction (Gemini API: gemini-3.8-flash) を試行...")
            materials, dates = extract_via_llm(target["url"], html, target["name"])
            if materials or dates:
                unique_materials = materials
                norm_date_matches = dates
                extraction_method = "llm"
                print(f"   [Stage 2 OK] LLMフォールバック抽出成功: 資料 {len(materials)} 件, 日付 {len(dates)} 件")
            else:
                extraction_method = "none"

    past_year_count, has_top_page_dates = calculate_past_year_count(norm_date_matches)

    # 抽出結果の判定（CR-12: determine_crawl_result による品質・成否の精緻化）
    crawl_result, result_reason = determine_crawl_result(
        unique_materials, norm_date_matches, subpage_meetings, page_title
    )

    scraped_item = {
        "councilId": target["id"],
        "councilName": target["name"],
        "ministry": target["ministry"],
        "officialUrl": target["url"],
        "scrapedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "ruleApplied": rule_item.get("rule_id", "rule-default"),
        "extractionMethod": extraction_method,
        "crawlResult": crawl_result,
        "resultReason": result_reason,
        "ministryQuirk": quirk_note,
        "pageTitle": page_title,
        "pastYearCount": past_year_count,
        "hasTopPageDates": has_top_page_dates,
        "totalExtractedMaterials": len(unique_materials),
        "materials": unique_materials,
        "extractedDates": list(dict.fromkeys(norm_date_matches))[:5],
        "subpageMeetings": subpage_meetings
    }
    return scraped_item


def _build_new_meeting(target, sub, clean_materials_list, sess_nums, meet_date, is_date_unconfirmed, existing_c_meets, added_count, existing_meeting_ids, council_parent_url, is_new_period_same_round=False):
    """
    新規開催回（meeting）オブジェクトを生成して返す。
    4セグメントID生成、重複ID回避、タイトル正規化、公式URL解決を実施。
    """
    council_id = target["id"]
    council_name = target["name"]
    ministry = target.get("ministry", "")
    sub_title = sub.get("title", "").strip()

    # 会議IDの生成（4セグメント統一形式: {council_id}-{YYYYMMDD}-{回次3〜4桁またはs00〜s999}）
    clean_d = meet_date.replace("/", "").replace("-", "")
    if sess_nums:
        min_s = sorted(sess_nums)[0]
        sess_suffix = f"{min_s:04d}" if min_s >= 1000 else f"{min_s:03d}"
    else:
        seq = len(existing_c_meets) + added_count + 1
        sess_suffix = f"s{seq:03d}" if seq >= 100 else f"s{seq:02d}"
    new_meet_id = f"{council_id}-{clean_d}-{sess_suffix}"

    # 重複ID回避（規約外アンダースコア _2 ではなく、臨時会合体系 s01.. で一意化）
    if new_meet_id in existing_meeting_ids:
        alt_seq = 1
        while f"{council_id}-{clean_d}-s{alt_seq:02d}" in existing_meeting_ids:
            alt_seq += 1
        new_meet_id = f"{council_id}-{clean_d}-s{alt_seq:02d}"

    # タイトルの正規化
    formatted_title = sub_title
    # 開催案内プレフィックス/サフィックスのクリーンアップ
    if formatted_title:
        formatted_title = re.sub(r'「(.*?)」を開催します.*$', r'\1', formatted_title)
        formatted_title = re.sub(r'を開催します.*$', '', formatted_title)
        formatted_title = re.sub(r'（開催案内）$', '', formatted_title)
        formatted_title = re.sub(r'\(開催案内\)$', '', formatted_title)
        formatted_title = re.sub(r'の開催について$', '', formatted_title)
        formatted_title = re.sub(r'[（\(](?:令和|平成)(?:\d+|元)年度.*?[）\)]$', '', formatted_title)
        formatted_title = formatted_title.strip()
        formatted_title = clean_meeting_title(formatted_title)

    is_generic = not formatted_title or formatted_title.startswith("http") or any(kw == formatted_title for kw in GENERIC_TITLE_KEYWORDS)
    if is_generic:
        if sess_nums:
            formatted_title = f"第{sorted(sess_nums)[0]}回 {council_name}"
        else:
            date_label = "開催日不明" if is_date_unconfirmed else meet_date
            formatted_title = f"{council_name} ({date_label})"
    elif council_name not in formatted_title and sess_nums:
        formatted_title = f"第{sorted(sess_nums)[0]}回 {council_name}"

    if is_new_period_same_round and not is_date_unconfirmed and meet_date and len(meet_date) >= 4:
        has_term_marker = bool(re.search(
            r'(?:20\d\d|19\d\d)年度?|(?:令和|平成)[0-9０-９元]+(?:事務)?年度?|(?:令和|平成)[0-9０-９元]+年|第\d+期',
            normalize_text(formatted_title)
        ))
        if not has_term_marker:
            formatted_title = f"{formatted_title} ({meet_date[:4]}年)"

    if is_date_unconfirmed and "開催日不明" not in formatted_title:
        formatted_title = f"{formatted_title} (開催日不明)"

    # 汎用報道URLや資料未掲載の場合は親の会議体URLを設定
    resolved_meet_url = sub.get("subpageUrl")
    if not resolved_meet_url or is_generic_index_url(resolved_meet_url, sub_title):
        resolved_meet_url = council_parent_url

    new_meeting_obj = {
        "id": new_meet_id,
        "councilId": council_id,
        "name": formatted_title,
        "date": meet_date,
        "officialUrl": resolved_meet_url,
        "materials": clean_materials_list,
        "isNewlyDiscovered": True,
        "discoveredAt": datetime.now().strftime("%Y/%m/%d %H:%M")
    }
    if is_date_unconfirmed:
        new_meeting_obj["isDateUnconfirmed"] = True

    return new_meeting_obj


def extract_title_stem(title):
    """
    開催回タイトルから回次・元号・西暦・開催日等の変動要素を除去し、核となる幹文字列（Stem）を抽出する（Drop 75）。
    """
    if not title:
        return ""
    t = normalize_text(title)
    # 1. 回次表記の除去: 第X回, (第X回), （第X回）等
    t = re.sub(r'[\(（]?\s*第\s*\d+\s*回\s*[\)）]?', '', t)
    # 2. 元号・西暦表記の除去: 令和X年(度), 平成X年(度), 2026年(度)等
    t = re.sub(r'令和\s*\d+\s*年(?:度)?|平成\s*\d+\s*年(?:度)?|\d{4}\s*年(?:度)?', '', t)
    # 3. 日付・状態括弧表記の除去: （2026年10月開催）, （非公開）, （開催日不明）等
    t = re.sub(r'[\(（][^\)）]*(?:開催|非公開|不明)[^\)）]*[\)）]', '', t)
    # 4. 先頭の箇条書き番号の除去: 1., 1　等
    t = re.sub(r'^[0-9０-９一二三四五六七八九十]+[．.、\s]+', '', t)
    # 5. 空白・区切り記号の正規化除去
    t = re.sub(r'[\s\u3000・_／/]', '', t)
    return t.strip()


def is_pure_session_or_date_title(title):
    """
    タイトルが「回次」および「元号・西暦・日付」などの開催回構成要素のみで構成されているかを判定する（区分Bバイパス用）。
    例: '第10回', '第10回（2026年10月1日）', '平成24年第7回（2013年2月6日）', '令和8年10月1日', '第1回（持ち回り開催）'
    非会議ノイズ（お知らせ・受賞・答申等）は名詞文言が残るため False となる。
    """
    if not title:
        return False
    t = normalize_text(title)
    # 1. 回次を除去: 第X回, 第X次, 第X回合同会議等
    t = re.sub(r'[\(（]?\s*第\s*[0-9０-９一二三四五六七八九十百千]+\s*(?:回|次)(?:合同会議)?\s*[\)）]?', '', t)
    # 2. 元号・西暦年を除去: 令和X年(度), 平成X年(度), 昭和X年(度), 2026年(度)
    t = re.sub(r'(?:令和|平成|昭和)\s*[0-9０-９一二三四五六七八九十元]+\s*年(?:度)?', '', t)
    t = re.sub(r'\d{4}\s*年(?:度)?', '', t)
    # 3. 日付・年月・括弧内日付を除去: 2013年2月6日, 2月6日, 2026/10/01 等
    t = re.sub(r'\d{4}[/\-.]\d{1,2}[/\-.]\d{1,2}', '', t)
    t = re.sub(r'[\(（]?\s*\d{1,2}\s*月\s*\d{1,2}\s*日(?:\s*開催)?\s*[\)）]?', '', t)
    t = re.sub(r'[\(（]?\s*\d{1,2}\s*月\s*[\)）]?', '', t)
    # 4. 開催種別・補助表記: （持ち回り開催）, （書面開催）, （非公開）, （公開）, 議事次第等
    t = re.sub(r'[\(（]?\s*(?:開催|持ち回り開催|持ち回り|書面開催|書面|非公開|公開|議事次第|配付資料|資料)\s*[\)）]?', '', t)
    # 5. 空白・各種記号を除去
    t = re.sub(r'[\s\u3000・_／/（）\(\)\-~〜:：,，.．]', '', t)
    return len(t.strip()) == 0


def is_title_inconsistent_with_council(candidate_title, council_name, existing_titles, threshold=0.40):
    """
    開催回タイトル幹（Stem）と親会議体名および既存開催回群との類似度検証（Drop 75改定）。
    1. タイトルが純粋な回次・日付表記（区分B: 第10回、平成24年第7回等）である場合は正当な会合リンクとして許可（バイパス）。
    2. 会議体名幹との類似度が閾値未満の場合は異質タイトル（ノイズ）として除外（親会議体名ガード）。
    3. 既存開催回群が既に存在する場合、既存開催回幹群との最大類似度が閾値未満の場合も除外。
    """
    if not candidate_title:
        return True

    # 純粋な回次・日付表記リンク（区分B）は正当な開催回のため安全に許可
    if is_pure_session_or_date_title(candidate_title):
        return False

    cand_stem = extract_title_stem(candidate_title)
    if not cand_stem:
        return True

    council_stem = extract_title_stem(council_name)
    if council_stem:
        if cand_stem == council_stem:
            c_sim = 1.0
        else:
            c_sim = difflib.SequenceMatcher(None, cand_stem, council_stem).ratio()

        # 会議体名と比較して閾値（0.40）未満なら除外
        if c_sim < threshold:
            return True

    # 既存開催回群との検証（既存開催回がある場合）
    if existing_titles:
        existing_stems = [extract_title_stem(t) for t in existing_titles if extract_title_stem(t)]
        if existing_stems:
            if cand_stem == council_stem or any(cand_stem == s for s in existing_stems):
                return False
            max_sim_existing = max(difflib.SequenceMatcher(None, cand_stem, s).ratio() for s in existing_stems)
            if max_sim_existing < threshold:
                return True

    return False


def sync_new_meetings_from_crawl(data, target, scraped_item):
    """
    クロール時に検出されたサブページ（個別開催回）から、
    1. 未登録の新規開催回を自動検知して docs/data.json の meetings 配列に追加する。
    2. 開催前・未掲載で親URLのままだった既存会議に、新たに個別資料ページが公開された場合は officialUrl と資料を自動昇格・更新する。
    ※ 既存の手動作成済み会議（manualLock: true かつ個別資料登録済み）は保護する。
    """
    if not scraped_item:
        return 0

    subpages = scraped_item.get("subpageMeetings", [])
    if not subpages:
        return 0

    council_id = target["id"]
    council_name = target["name"]
    council_parent_url = target.get("officialUrl") or target.get("url", "")
    ministry = target["ministry"]
    meetings = data.setdefault("meetings", [])
    rules = data.get("scrapingRules", {})
    if rules and isinstance(data.get("scrapingRuleTemplates"), dict) and data.get("scrapingRuleTemplates"):
        rules = load_scraping_rules(data)
    target_rule = get_rule_for_target(rules, target) if rules else (target.get("scrapingRule") or {})
    custom_re = _compile_subpage_pattern(target_rule)

    existing_c_meets = [m for m in meetings if m.get("councilId") == council_id]
    existing_urls = {m.get("officialUrl", "").rstrip("/"): m for m in existing_c_meets if m.get("officialUrl")}
    existing_names = {m.get("name", ""): m for m in existing_c_meets if m.get("name")}
    existing_meeting_ids = {m.get("id") for m in meetings if m.get("id")}

    # 共通親ポータルURLを共有する兄弟会議体間で、個別開催回URLの重複誤配分を防ぐ排他セットを構築
    council_parent_base = council_parent_url.split("#")[0].rstrip("/") if council_parent_url else ""
    sibling_existing_urls = set()
    if council_parent_base:
        sibling_council_ids = {
            c.get("id") for c in data.get("councils", [])
            if isinstance(c, dict) and c.get("id") and c.get("id") != council_id
            and (c.get("officialUrl") or c.get("url") or "").split("#")[0].rstrip("/") == council_parent_base
        }
        if sibling_council_ids:
            for m in meetings:
                if m.get("councilId") in sibling_council_ids:
                    m_u = (m.get("officialUrl") or "").rstrip("/")
                    if m_u and m_u.split("#")[0].rstrip("/") != council_parent_base:
                        sibling_existing_urls.add(m_u)

    existing_sessions = set()
    latest_council_dt = None
    for m in existing_c_meets:
        sess = extract_session_numbers(m.get("name", "") + " " + m.get("officialUrl", "") + " " + m.get("id", ""))
        existing_sessions.update(sess)
        ex_d = m.get("date", "")
        if ex_d and ex_d != "2099/01/01" and not m.get("isDateUnconfirmed"):
            try:
                dt = datetime.strptime(ex_d, "%Y/%m/%d")
                if latest_council_dt is None or dt > latest_council_dt:
                    latest_council_dt = dt
            except Exception:
                pass

    added_count = 0
    merged_count = 0
    duplicate_skip_count = 0
    for sub in subpages:
        is_new_period_same_round = False
        sub_url = sub.get("subpageUrl", "").rstrip("/")
        sub_title = (sub.get("name") or sub.get("title") or "").strip()
        sub_mats = sub.get("materials", [])
        sub_dates = sub.get("extractedDates", [])

        # Drop 122 Guard: PDFや文書ファイルの直リンクを開催回ページとして登録しない
        if sub_url.lower().endswith(('.pdf', '.zip', '.doc', '.docx', '.xls', '.xlsx')):
            continue

        # 汎用インデックスURL等は会議ページとして登録しない（Drop 96: 省庁・会議体設定連動）
        if is_generic_index_url(sub_url, sub_title, ministry=ministry, rule=target_rule):
            continue

        # 事前開催案内ページ（事前告知・傍聴案内等）は会議ページとして登録しない（AGENTS.md 第11条・第12条）
        sub_page_title = sub.get("pageTitle", "")
        if is_preliminary_notice_page(sub_url, sub_title) or (sub_page_title and is_preliminary_notice_page(sub_url, sub_page_title, check_generic=False)):
            continue

        # CR-19 / CR-20: 共通ナビ・広報リンク・組織常設資料およびジェネリックタイトルの登録遮断ガード
        sub_title_clean = re.sub(r'\s*\([^\)]*開催日不明[^\)]*\)$', '', sub_title).strip()
        sub_title_clean = re.sub(r'^[0-9０-９一二三四五六七八九十]+[．.、\s]+', '', sub_title_clean).strip()
        if any(kw in sub_title for kw in COMMON_NAV_KEYWORDS) or any(kw in sub_title_clean for kw in COMMON_NAV_KEYWORDS):
            continue
        if any(kw in sub_title for kw in ORGANIZATION_DOC_KEYWORDS) or any(kw in sub_title_clean for kw in ORGANIZATION_DOC_KEYWORDS):
            continue
        if is_generic_title_text(sub_title, ministry=ministry, rule=target_rule) or is_generic_title_text(sub_title_clean, ministry=ministry, rule=target_rule):
            continue
        # Drop 75: 既存の開催回タイトル幹（Stem）との類似度検証ガード
        # 既存開催回タイトル群および親会議体名と全く異なる異質タイトルは開催回として認識しない
        if is_title_inconsistent_with_council(sub_title, council_name, [m.get("name", "") for m in existing_c_meets]):
            continue


        # 会議体スクレイピングルール固有のサブページ除外・必須フィルタリング（Drop 95 / Drop 147）
        if target_rule.get("disallow_self_url") and council_parent_url:
            if sub_url.rstrip('/').lower() == council_parent_url.rstrip('/').lower():
                continue

        if _is_other_digital_council_url(sub_url, council_parent_url):
            continue

        if not _passes_rule_url_filters(sub_url, sub_mats, council_parent_url, target_rule, custom_re=custom_re):
            continue

        exclude_sub_titles = target_rule.get("exclude_subpage_title_keywords") or []
        if any(kw.lower() in sub_title.lower() or (sub_page_title and kw.lower() in sub_page_title.lower()) for kw in exclude_sub_titles):
            continue

        # 共通親ポータルを共有する他会議体へ既に登録済みの個別開催回URLの重複登録を遮断（Drop 147）
        if sub_url and sub_url in sibling_existing_urls and sub_url not in existing_urls:
            duplicate_skip_count += 1
            continue

        # 他省庁URLの誤混入ガード（例: MHLW会議体にMETIのURLが混入するのを防止）
        ministry_code = normalize_ministry_code(ministry or "")
        if ministry_code:
            parsed_sub = urllib.parse.urlparse(sub_url)
            sub_host = parsed_sub.netloc.lower()
            if "example.com" not in sub_host and "localhost" not in sub_host:
                other_ministry_domains = _OTHER_MINISTRY_DOMAINS_MAP.get(ministry_code, ())
                if any(other_d in sub_host for other_d in other_ministry_domains):
                    continue

        # 開催回番号の抽出
        sess_nums = extract_session_numbers(sub_title + " " + sub_url)

        # 資料配列の構築（配付資料の名称属性は 'name' で厳格統一）
        clean_materials_list = []
        seen_mat_urls = set()
        for mat in sub_mats:
            mat_name = (mat.get("name") or mat.get("title") or "").strip()
            mat_url = mat.get("url", "").strip()
            mat_type = mat.get("type", "PDF")
            if not mat_url or mat_url == "#" or mat_url == sub_url:
                continue
            if mat_url.startswith("javascript:") or is_sns_pr_url(mat_url) or is_non_pdf_anchor_url(mat_url):
                continue
            clean_name = normalize_text(mat_name)
            if clean_name in EXCLUDE_MATERIAL_NAMES or any(k in clean_name for k in ['移動します', '公式ポータル', '公式ページ', '公式情報ポータル', '審議会・検討会等一覧', '公式掲載資料・ページ']) or any(kw in clean_name for kw in ['傍聴される皆様への留意事項', '傍聴留意事項', '傍聴申込', '傍聴希望', '傍聴案内', 'お申込みください', 'お申込みは', '傍聴される皆様へ']):
                continue
            if mat_url in seen_mat_urls:
                continue
            seen_mat_urls.add(mat_url)
            
            # ジェネリック資料名（「PDF」「資料」等）の場合はファイル名等を活用してフォールバック（CR-112）
            final_mat_name = clean_name
            fn = os.path.basename(urllib.parse.urlparse(mat_url).path)
            if 'gijiroku' in fn.lower() and (is_generic_material_name(final_mat_name) or final_mat_name in ('資料', '配付資料', '配布資料')):
                final_mat_name = "議事録"
            elif is_generic_material_name(final_mat_name):
                if fn and not is_generic_material_name(fn):
                    final_mat_name = f"{sub_title} 資料 ({fn})" if sub_title else fn
                else:
                    final_mat_name = f"{sub_title} 配付資料" if sub_title else "配付資料"

            mat_item = {
                "name": final_mat_name if final_mat_name else os.path.basename(mat_url),
                "url": mat_url
            }
            if mat_type and mat_type not in ("PDF", "pdf"):
                mat_item["type"] = mat_type
            if mat.get("isPrivate"):
                mat_item["isPrivate"] = True
            clean_materials_list.append(mat_item)

        # 開催日解決（期またぎ同一回次番号の判定でも利用するため先行解決）
        meet_date, is_date_unconfirmed = _resolve_meeting_date(sub_dates, sub_title, sub_url)
        try:
            new_dt = datetime.strptime(meet_date, "%Y/%m/%d") if (not is_date_unconfirmed and meet_date) else None
        except Exception:
            new_dt = None

        # --- A. 既存会議の自動昇格・更新（資料未掲載・親URLだった会議が開催日後に個別資料ページを検出した場合） ---
        if sess_nums and any(s in existing_sessions for s in sess_nums):
            matched_existing = []
            has_newer_or_equal_same_round = False

            for m in existing_c_meets:
                m_sess = extract_session_numbers(m.get("name", "") + " " + m.get("officialUrl", "") + " " + m.get("id", ""))
                if not any(s in m_sess for s in sess_nums):
                    continue
                ex_url = m.get("officialUrl", "").rstrip("/")
                ex_date_str = m.get("date", "")
                ex_unconfirmed = m.get("isDateUnconfirmed") or not ex_date_str or ex_date_str == "2099/01/01"
                is_same_period = False
                if sub_url and ex_url == sub_url:
                    is_same_period = True
                elif ex_url == council_parent_url.rstrip("/") or is_generic_index_url(ex_url):
                    is_same_period = True
                elif is_date_unconfirmed or ex_unconfirmed or not new_dt:
                    is_same_period = True
                else:
                    try:
                        ex_dt = datetime.strptime(ex_date_str, "%Y/%m/%d")
                        if abs((new_dt - ex_dt).days) <= 365:
                            is_same_period = True
                        elif ex_dt >= new_dt:
                            has_newer_or_equal_same_round = True
                    except Exception:
                        is_same_period = True
                if is_same_period:
                    matched_existing.append(m)

            if matched_existing:
                for ex_m in matched_existing:
                    curr_url = ex_m.get("officialUrl", "").rstrip("/")
                    curr_mats = ex_m.get("materials", [])
                    
                    is_parent_or_generic = (curr_url == council_parent_url.rstrip("/") or is_generic_index_url(curr_url))
                    has_no_mats = len(curr_mats) == 0
                    has_new_valid_subpage = (sub_url and not is_generic_index_url(sub_url, sub_title) and sub_url != council_parent_url.rstrip("/"))

                    can_upgrade_url = (is_parent_or_generic and has_new_valid_subpage)
                    can_update_mats = (has_no_mats and clean_materials_list)

                    if (can_upgrade_url or can_update_mats) and clean_materials_list:
                        if can_upgrade_url:
                            ex_m["officialUrl"] = sub.get("subpageUrl")
                        ex_m["materials"] = clean_materials_list
                        ex_m["lastUpdatedFromCrawl"] = datetime.now().strftime("%Y/%m/%d %H:%M")
                        print(f"  [✨ 資料ページ自動更新] [{ex_m.get('date')}] {ex_m.get('name')} (URL: {sub_url}, 資料: {len(clean_materials_list)}件)")
                        added_count += 1
                    elif curr_url == sub_url and clean_materials_list:
                        ex_mats = ex_m.setdefault("materials", [])
                        ex_mat_urls = {mat.get("url") for mat in ex_mats if mat.get("url")}
                        has_ex_merged = False
                        for new_mat in clean_materials_list:
                            if new_mat.get("url") not in ex_mat_urls:
                                ex_mats.append(new_mat)
                                ex_mat_urls.add(new_mat.get("url"))
                                merged_count += 1
                                has_ex_merged = True
                        if has_ex_merged:
                            ex_m["lastUpdatedFromCrawl"] = datetime.now().strftime("%Y/%m/%d %H:%M")
                continue
            else:
                can_add_new_period = (
                    new_dt is not None
                    and not is_date_unconfirmed
                    and not has_newer_or_equal_same_round
                    and (latest_council_dt is None or (latest_council_dt - new_dt).days <= 365)
                    and bool(sub_url)
                    and sub_url != council_parent_url.rstrip("/")
                )
                if not can_add_new_period:
                    duplicate_skip_count += 1
                    continue
                is_new_period_same_round = True

        # CR-URL-DEDUP: 既にURLまたはタイトルが完全一致している場合は重複追加を完全遮断
        # ※親URLと同じURL（親テーブル抽出等）の場合はURL一致スキップをパスし、回次・日付チェックへ進む
        is_parent_url = (sub_url == council_parent_url.rstrip("/"))
        if sub_url and not is_parent_url and sub_url in existing_urls:
            # 既存開催回に未登録の配付資料があればマージ
            target_ex_m = existing_urls[sub_url]
            has_merged = False
            if clean_materials_list:
                ex_mats = target_ex_m.setdefault("materials", [])
                ex_mat_urls = {m.get("url") for m in ex_mats if m.get("url")}
                for new_mat in clean_materials_list:
                    if new_mat.get("url") not in ex_mat_urls:
                        ex_mats.append(new_mat)
                        ex_mat_urls.add(new_mat.get("url"))
                        has_merged = True
            if has_merged:
                target_ex_m["lastUpdatedFromCrawl"] = datetime.now().strftime("%Y/%m/%d %H:%M")
                merged_count += 1
            else:
                duplicate_skip_count += 1
            continue
        if sub_title and not is_new_period_same_round and sub_title in existing_names:
            continue

        # --- B. 新規開催回の追加 ---

        # 親URLと同一かつ配付資料0件の新規開催回（開催予告のみ・抽出失敗）を登録しない
        if is_parent_url and not clean_materials_list:
            continue

        # 開催日未確認（2099/01/01）の場合の厳格ガード（Case 4 準拠: 2099プレースホルダー日付の新規開催回を自動登録しない）
        if is_date_unconfirmed:
            print(f"  ⏭️ [日付未確認スキップ] {sub_title} ({sub_url}): 開催日を特定できないため新規登録を見送りました。")
            continue

        # 配付資料0件の場合の厳格ガード（AGENTS.md 第11条・第12条: 資料なし非会議ページの誤登録遮断）
        if not clean_materials_list:
            # 会議名キーワード（第X回、部会、分科会、委員会、検討会、有識者会議、審議会、協議会、WG等）が一切ない場合は除外
            has_meeting_keyword = bool(re.search(
                r'(?:第\s*[0-9０-９一二三四五六七八九十百]+\s*回|部会|分科会|委員会|検討会|有識者会議|審議会|協議会|ワーキンググループ|WG|小委員会|懇談会|会議)',
                sub_title
            ))
            if not has_meeting_keyword:
                continue
            # タイトルに調査・セミナー等の非会議キーワードがある場合も除外
            if any(kw in sub_title for kw in ['調査', 'アンケート', 'セミナー', '公募', '意見募集', '問い合わせ先', '情報配信サービス']):
                continue

        # 同一会議体・同一日付の重複チェック（同日重複の自動防止・親URL昇格・資料マージ）
        if not is_date_unconfirmed:
            same_date_meets = [m for m in existing_c_meets if m.get("date") == meet_date]
            if same_date_meets:
                # 既に同一日付の会議が存在する場合、資料マージおよび親URLからの個別URL自動昇格を実施
                has_merged = False
                has_valid_sub = bool(sub_url and not is_generic_index_url(sub_url, sub_title) and sub_url != council_parent_url.rstrip("/"))
                for ex_m in same_date_meets:
                    ex_changed = False
                    if not ex_m.get("manualLock") and has_valid_sub and clean_materials_list:
                        ex_curr_url = (ex_m.get("officialUrl") or "").rstrip("/")
                        if ex_curr_url == council_parent_url.rstrip("/") or is_generic_index_url(ex_curr_url):
                            ex_m["officialUrl"] = sub.get("subpageUrl")
                            ex_changed = True
                    ex_mats = ex_m.setdefault("materials", [])
                    ex_mat_urls = {mat.get("url") for mat in ex_mats if mat.get("url")}
                    for new_mat in clean_materials_list:
                        if new_mat.get("url") not in ex_mat_urls:
                            ex_mats.append(new_mat)
                            ex_mat_urls.add(new_mat.get("url"))
                            ex_changed = True
                    if ex_changed:
                        ex_m["lastUpdatedFromCrawl"] = datetime.now().strftime("%Y/%m/%d %H:%M")
                        has_merged = True
                if has_merged:
                    merged_count += 1
                else:
                    duplicate_skip_count += 1
                continue
        new_meeting = _build_new_meeting(
            target=target,
            sub=sub,
            clean_materials_list=clean_materials_list,
            sess_nums=sess_nums,
            meet_date=meet_date,
            is_date_unconfirmed=is_date_unconfirmed,
            existing_c_meets=existing_c_meets,
            added_count=added_count,
            existing_meeting_ids=existing_meeting_ids,
            council_parent_url=council_parent_url,
            is_new_period_same_round=is_new_period_same_round
        )

        # 二重防御ガード: 生成された officialUrl が親URL以外で既に同一会議体内に存在する場合は追加遮断
        resolved_new_url = (new_meeting.get("officialUrl") or "").rstrip("/")
        if resolved_new_url and resolved_new_url != council_parent_url.rstrip("/") and resolved_new_url in existing_urls:
            target_ex_m = existing_urls[resolved_new_url]
            has_merged = False
            if clean_materials_list:
                ex_mats = target_ex_m.setdefault("materials", [])
                ex_mat_urls = {m.get("url") for m in ex_mats if m.get("url")}
                for new_mat in clean_materials_list:
                    if new_mat.get("url") not in ex_mat_urls:
                        ex_mats.append(new_mat)
                        ex_mat_urls.add(new_mat.get("url"))
                        has_merged = True
            if has_merged:
                target_ex_m["lastUpdatedFromCrawl"] = datetime.now().strftime("%Y/%m/%d %H:%M")
                merged_count += 1
            else:
                duplicate_skip_count += 1
            continue

        meetings.append(new_meeting)
        existing_c_meets.append(new_meeting)
        existing_meeting_ids.add(new_meeting["id"])
        existing_urls[sub_url] = new_meeting
        meet_name = new_meeting.get("name") or ""
        existing_names[meet_name] = new_meeting
        for s in sess_nums:
            existing_sessions.add(s)
        if not is_date_unconfirmed and new_dt is not None:
            if latest_council_dt is None or new_dt > latest_council_dt:
                latest_council_dt = new_dt
        added_count += 1
        log_prefix = "⚠️ [開催日不明(2099/01/01)]" if is_date_unconfirmed else "✨ [新規開催回自動追加]"
        print(f"  {log_prefix} [{meet_date}] {meet_name} (ID: {new_meeting['id']}, 資料: {len(clean_materials_list)}件)")

    if added_count > 0:
        # 日付降順に再ソート
        meetings.sort(key=lambda x: x.get("date", ""), reverse=True)
        # 会議体の pastYearCount を更新
        for c in data.get("councils", []):
            if c.get("id") == council_id:
                c_meets = [m for m in meetings if m.get("councilId") == council_id]
                c["pastYearCount"] = len(c_meets)
                c["isNewlyDiscovered"] = True
                break

    if added_count > 0 or merged_count > 0 or duplicate_skip_count > 0:
        log_parts = []
        if added_count > 0:
            log_parts.append(f"新規追加 {added_count} 件")
        if merged_count > 0:
            log_parts.append(f"既存回へ資料マージ {merged_count} 件")
        if duplicate_skip_count > 0:
            log_parts.append(f"既登録スキップ {duplicate_skip_count} 件")
        print(f"   [開催回反映結果] {', '.join(log_parts)} (重複なし)")
    return added_count


def update_crawl_status(data, council_id, scraped_item, failure_reason=None):
    """data.json の councils 配列内の該当会議体に crawlStatus を記録する。
    manualLock: true が設定された会議体はクロールステータスのみ更新し、
    officialUrl / name / description 等のコアフィールドを上書きしない。"""
    for council in data.get("councils", []):
        if council.get("id") == council_id:
            is_locked = council.get("manualLock", False)
            if is_locked:
                print(f"  [\U0001F512 LOCKED] {council_id}: manualLock が設定されています。crawlStatus のみ更新します（コアフィールドは保護済み）。")

            prev_status = council.get("crawlStatus", {})
            prev_failures = prev_status.get("consecutiveFailures", 0)

            if scraped_item is None:
                # fetch自体が失敗（ホスト単位WAFサーキットブレーカーによる事前スキップ時は連続失敗回数およびlastAttemptを維持し次回優先ローテーション）
                is_waf_skip = str(failure_reason or "").startswith("WAF Blocked Skip")
                council["crawlStatus"] = {
                    "lastAttempt": prev_status.get("lastAttempt", "") if is_waf_skip else datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "result": "failed",
                    "resultReason": failure_reason or "Fetch failed",
                    "extractionMethod": "none",
                    "materialsCount": 0,
                    "datesCount": 0,
                    "failureReason": failure_reason or "Fetch failed",
                    "consecutiveFailures": prev_failures if is_waf_skip else (prev_failures + 1),
                    "manualLockActive": is_locked
                }
            else:
                result = scraped_item.get("crawlResult", "failed")
                result_reason = scraped_item.get("resultReason", "")
                council["crawlStatus"] = {
                    "lastAttempt": scraped_item.get("scrapedAt", ""),
                    "result": result,
                    "resultReason": result_reason,
                    "extractionMethod": scraped_item.get("extractionMethod", "none"),
                    "materialsCount": scraped_item.get("totalExtractedMaterials", 0),
                    "datesCount": len(scraped_item.get("extractedDates", [])),
                    "failureReason": "" if result != "failed" else (result_reason or "Both LLM and rule extraction returned 0 results"),
                    "consecutiveFailures": 0 if result != "failed" else prev_failures + 1,
                    "manualLockActive": is_locked
                }
            break

def extract_session_numbers(text):
    if not text:
        return set()
    t_norm = normalize_japanese_numbers(normalize_text(str(text)))
    nums = set()
    matches = re.findall(r'第\s*(\d+)\s*回', t_norm)
    for m in matches:
        nums.add(int(m))
    matches_dai = re.findall(r'dai\s*(\d+)', t_norm, re.IGNORECASE)
    for m in matches_dai:
        nums.add(int(m))
    matches_slash = re.findall(r'[/_](\d{1,3})(?:[_.]|pdf|giji)', t_norm, re.IGNORECASE)
    for m in matches_slash:
        nums.add(int(m))
    return nums

def extract_years(text):
    if not text:
        return set()
    t_norm = normalize_text(str(text))
    years = set()
    reiwa = re.findall(r'令和([元\d]+)年', t_norm)
    for r in reiwa:
        val = 1 if r == '元' else int(r)
        years.add(2018 + val)
    heisei = re.findall(r'平成([元\d]+)年', text)
    for h in heisei:
        val = 1 if h == '元' else int(h)
        years.add(1988 + val)
    western = re.findall(r'20\d\d', text)
    for w in western:
        years.add(int(w))
    r_file = re.findall(r'[/_]r0?(\d+)', text, re.IGNORECASE)
    for rf in r_file:
        years.add(2018 + int(rf))
    h_file = re.findall(r'[/_]h0?(\d+)', text, re.IGNORECASE)
    for hf in h_file:
        years.add(1988 + int(hf))
    return years

def deduplicate_data_materials(data):
    """docs/data.json の会議（MEETINGS）に紐づく資料リンクの重複を排除し、正確な回へ一意に再配分する"""
    from collections import defaultdict
    meetings = data.get("meetings", [])
    councils = {c["id"]: c for c in data.get("councils", [])}

    council_meetings = defaultdict(list)
    for m in meetings:
        c_id = m.get("councilId")
        if c_id:
            council_meetings[c_id].append(m)

    removed_cross_dup = 0
    removed_portal = 0

    for c_id, m_list in council_meetings.items():
        c_info = councils.get(c_id, {})
        c_url = (c_info.get("officialUrl") or c_info.get("url", "")).strip()

        # 1. ポータル・公式ページ・一覧ページの資料リンクを除外、同一回内重複排除、および各種ノイズ排除
        for m in m_list:
            # manualLock: true の会議はそのまま保護（重複排除・移動対象外）
            if m.get("manualLock", False):
                continue
            clean_mats = []
            seen_in_meeting = set()
            for mat in m.get("materials", []):
                # manualLock: true の個別資料も保護
                if mat.get("manualLock", False):
                    clean_mats.append(mat)
                    continue
                url = mat.get("url", "").strip()
                name = mat.get("name", "").strip()
                if (c_url and url == c_url) or any(k in name for k in ["公式ポータル", "公式ページ", "公式情報ポータル", "審議会・検討会等一覧", "公式掲載資料・ページ"]):
                    removed_portal += 1
                    continue
                if url.startswith("javascript:") or is_sns_pr_url(url) or is_non_pdf_anchor_url(url):
                    removed_portal += 1
                    continue
                if name in EXCLUDE_MATERIAL_NAMES or any(k in name for k in ['移動します', '公式ポータル', '公式ページ', '公式情報ポータル', '審議会・検討会等一覧', '公式掲載資料・ページ']) or any(kw in name for kw in ['傍聴される皆様への留意事項', '傍聴留意事項', '傍聴申込', '傍聴希望', '傍聴案内', 'お申込みください', 'お申込みは', '傍聴される皆様へ']):
                    removed_portal += 1
                    continue
                if url in seen_in_meeting:
                    removed_portal += 1
                    continue
                seen_in_meeting.add(url)
                clean_mats.append(mat)
            m["materials"] = clean_mats

        # 2. 会議体内の複数開催回に重複して紐づいている同一資料URLの解消
        url_to_instances = defaultdict(list)
        for m in m_list:
            # manualLock: true の会議はそのまま保護（重複排除・移動対象外）
            if m.get("manualLock", False):
                continue
            for mat in m.get("materials", []):
                url = mat.get("url", "").strip()
                if url and url != "#":
                    # manualLock: true の個別資料も除外
                    if mat.get("manualLock", False):
                        continue
                    url_to_instances[url].append((m, mat))

        for url, insts in url_to_instances.items():
            if len(insts) <= 1:
                continue

            scored_candidates = []
            for m, mat in insts:
                score = 0
                m_name = m.get("name") or m.get("title", "")
                m_id = m.get("id", "")
                mat_name = mat.get("name", "")

                m_sessions = extract_session_numbers(m_name + " " + m_id)
                mat_sessions = extract_session_numbers(mat_name + " " + url)

                common_sessions = m_sessions.intersection(mat_sessions)
                if common_sessions:
                    score += 100 * len(common_sessions)

                m_years = extract_years(m.get("date", "") + " " + m_name)
                mat_years = extract_years(mat_name + " " + url)
                common_years = m_years.intersection(mat_years)
                if common_years:
                    score += 10 * len(common_years)

                if re.search(r'第\d+回', m_name):
                    score += 5

                m_date = m.get("date", "")
                if m_date and not m_date.startswith(INVALID_DATE_PREFIXES):
                    score += 2

                scored_candidates.append((score, m, mat))

            scored_candidates.sort(key=lambda x: x[0], reverse=True)
            best_m = scored_candidates[0][1]

            for score, m, mat in scored_candidates:
                if m["id"] != best_m["id"]:
                    m["materials"] = [x for x in m["materials"] if x.get("url") != url]
                    removed_cross_dup += 1

    if removed_cross_dup > 0 or removed_portal > 0:
        print(f"[重複排除] 会議間重複資料 {removed_cross_dup} 件、ポータルリンク {removed_portal} 件を自動整理しました。")


def run_meeting_crawler(
    progress_callback=None,
    stop_event=None,
    workers=4,
    recent_years=2,
    recheck_recent=1,
    full_check=False,
    include_closed=False,
    resume=False,
    ministry=None,
    skip_download=False,
    new_only=False,
    enable_llm=None,
    exclude_daily=None,
    exclude_weekly=None,
    daily_window_days=7,
    weekly_recent_years=2,
):
    """
    審議会・会議体情報取得Engine（Drop 17 高速化・直近アクティブ重点化・Drop 149 3階層排他対応）
    - CR-23: 確定済み過去回の再検査ゼロ化 & 最新1件更新確認（recheck_recent, full_check）
    - CR-24: 直近開催年数フィルタリング（recent_years）& 廃止会議体スキップ（include_closed）
    - Drop 149: Daily / Weekly / Monthly 階層間の対象会議体重複除外（exclude_daily, exclude_weekly）
    - CR-26: ホスト単位マルチスレッド並行巡回エンジン（workers）
    - CR-27: 中断耐性と安全チェックポイント保存（SIGINT/停止時即時保存 & resume 再開）
    """
    global CRAWL_TARGETS
    
    log_f, latest_f, log_filepath, latest_filepath = init_crawler_logfile()
    register_crawler_logfile(log_f)
    register_crawler_logfile(latest_f)
    emit_lock = threading.Lock()
    data_lock = threading.Lock()

    def emit(msg, payload=None):
        with emit_lock:
            safe_emit_log(msg)
        if progress_callback:
            try:
                progress_callback(msg, payload)
            except Exception as pe:
                try:
                    print(f"[WARN] progress_callback error: {pe}", file=sys.stderr)
                except Exception:
                    pass

    try:
        dynamic_targets = load_councils_from_data_json(
            recent_years=recent_years,
            include_closed=include_closed,
            resume=resume,
            ministry=ministry,
            new_only=new_only,
            exclude_daily=exclude_daily,
            exclude_weekly=exclude_weekly,
            daily_window_days=daily_window_days,
            weekly_recent_years=weekly_recent_years,
        )
        if dynamic_targets:
            CRAWL_TARGETS = interleave_by_host_and_ministry(dynamic_targets)
            emit(f"[INFO] docs/data.json から {len(CRAWL_TARGETS)} 件の会議体を動的に読み込み、同一ホスト名・省庁連続アクセス防止のためホスト分散インターリーブ巡回順に並び替えました。")
        else:
            CRAWL_TARGETS = []
            emit(f"[INFO] クロール対象の会議体が見つかりませんでした。")
            return {"success": 0, "partial": 0, "failed": 0, "fetch_error": 0, "new_meetings": 0, "log_file": log_filepath}

        use_llm = bool(enable_llm) if enable_llm is not None else load_crawler_config()
        now_str = datetime.now().strftime("%Y/%m/%d %H:%M")
        recent_str = str(recent_years).strip().lower() if recent_years is not None else "all"
        is_all_mode = recent_str in ("all", "none")
        is_monthly_zero_mode = recent_str in ("0", "0.0", "monthly")
        eff_exclude_daily = (not is_all_mode) if exclude_daily is None else bool(exclude_daily)
        eff_exclude_weekly = is_monthly_zero_mode if exclude_weekly is None else bool(exclude_weekly)
        emit("=" * 65)
        emit(" 政策会議ウォッチ (PM-HUB) クローラー [Drop 17 高速化エンジン]")
        emit("=" * 65)
        emit(f"抽出モード: {'LLM抽出 (Gemini API) + フォールバック' if use_llm else '既存ルール (Heuristic)'}")
        emit(f"並行ワーカー数: {workers} スレッド (ホスト単位レートリミット: 0.5s)")
        if is_monthly_zero_mode:
            emit(f"巡回階層・範囲: Monthly (2年超未開催の休眠会議体のみ / Daily除外={'ON' if eff_exclude_daily else 'OFF'}, Weekly除外={'ON' if eff_exclude_weekly else 'OFF'})")
        elif is_all_mode:
            emit(f"巡回階層・範囲: 全期間全件 (Daily除外={'ON' if eff_exclude_daily else 'OFF'}, Weekly除外={'ON' if eff_exclude_weekly else 'OFF'})")
        else:
            emit(f"直近開催年数絞り込み: {recent_years} 年以内 (新規0件含む / Daily除外={'ON' if eff_exclude_daily else 'OFF'}, Weekly除外={'ON' if eff_exclude_weekly else 'OFF'})")
        emit(f"開催回再検査設定: {'全件再検査 (--full-check)' if full_check else f'最新 {recheck_recent} 件のみ更新確認 (過去回ゼロ化)'}")
        emit(f"取得実行時刻: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        emit(f"対象会議体数: {len(CRAWL_TARGETS)} 件")
        if log_filepath:
            emit(f"ログファイル出力先: {log_filepath}\n")

        # data.json を読み込み（ステータス更新用）
        data = load_data_json(DATA_JSON_FILE)

        # WAF厳格ホストの分割ローテーション上限適用（設定が存在する場合のみ古い順に選出）
        crawler_cfg_rot = data.get("crawlerConfig") if isinstance(data, dict) else None
        host_budgets = crawler_cfg_rot.get("host_max_councils_per_run") if isinstance(crawler_cfg_rot, dict) else None
        if isinstance(host_budgets, dict) and host_budgets:
            rotated_targets = apply_host_rotation_budget(
                CRAWL_TARGETS,
                crawl_statuses=(data.get("crawlStatus") or {}),
                host_budgets=host_budgets,
            )
            if len(rotated_targets) < len(CRAWL_TARGETS):
                deferred_cnt = len(CRAWL_TARGETS) - len(rotated_targets)
                CRAWL_TARGETS = rotated_targets
                emit(f"[WAF分割ローテーション] WAF厳格ホストの上限設定に基づき {len(CRAWL_TARGETS)} 件を今回対象とし、{deferred_cnt} 件を次回巡回へ繰り越しました。")

        # Drop 76 (要件3) & Drop 81 & Drop 138 & Drop 149: 前回のクロールで付与された新着フラグをリセット
        # (ただし前回クロール時刻より後にディスカバリーで新規追加された会議体は保護。部分クロール・階層限定クロール時は対象会議体のみリセット)
        prev_last_crawl = str(data.get("lastCrawlTime") or "").replace("-", "/")
        is_partial_crawl = bool(ministry or resume or new_only or eff_exclude_daily or eff_exclude_weekly or not is_all_mode)
        partial_cids = {t.get("id") for t in CRAWL_TARGETS if t.get("id")} if is_partial_crawl else None
        reset_m_cnt = 0
        for m in data.get("meetings", []):
            if m.get("isNewlyDiscovered"):
                if partial_cids is not None and m.get("councilId") not in partial_cids:
                    continue
                m["isNewlyDiscovered"] = False
                reset_m_cnt += 1
        reset_c_cnt = 0
        for c in data.get("councils", []):
            if c.get("isNewlyDiscovered"):
                if partial_cids is not None and c.get("id") not in partial_cids:
                    continue
                disc_at = str(c.get("discoveredAt") or "").replace("-", "/")
                if prev_last_crawl and disc_at and disc_at > prev_last_crawl:
                    continue
                c["isNewlyDiscovered"] = False
                reset_c_cnt += 1
        if reset_m_cnt > 0 or reset_c_cnt > 0:
            emit(f"[新着リセット] 前回クロールの新着フラグをリセットしました (開催回: {reset_m_cnt}件, 会議体: {reset_c_cnt}件)")
        try:
            import sqlite3
            db_path = os.path.join(os.path.dirname(__file__), "pmhub.db")
            if os.path.exists(db_path):
                conn = sqlite3.connect(db_path)
                with conn:
                    if partial_cids is not None:
                        if partial_cids:
                            placeholders = ",".join("?" for _ in partial_cids)
                            cid_params = tuple(partial_cids)
                            conn.execute(
                                f"UPDATE meetings SET is_newly_discovered = 0 WHERE is_newly_discovered = 1 AND council_id IN ({placeholders});",
                                cid_params
                            )
                            if prev_last_crawl:
                                conn.execute(
                                    f"UPDATE councils SET is_newly_discovered = 0 WHERE is_newly_discovered = 1 AND id IN ({placeholders}) AND (discovered_at IS NULL OR discovered_at = '' OR REPLACE(discovered_at, '-', '/') <= ?);",
                                    cid_params + (prev_last_crawl,)
                                )
                            else:
                                conn.execute(
                                    f"UPDATE councils SET is_newly_discovered = 0 WHERE is_newly_discovered = 1 AND id IN ({placeholders});",
                                    cid_params
                                )
                    else:
                        conn.execute("UPDATE meetings SET is_newly_discovered = 0 WHERE is_newly_discovered = 1;")
                        if prev_last_crawl:
                            conn.execute(
                                "UPDATE councils SET is_newly_discovered = 0 WHERE is_newly_discovered = 1 AND (discovered_at IS NULL OR discovered_at = '' OR REPLACE(discovered_at, '-', '/') <= ?);",
                                (prev_last_crawl,)
                            )
                        else:
                            conn.execute("UPDATE councils SET is_newly_discovered = 0 WHERE is_newly_discovered = 1;")
                conn.close()
        except Exception:
            pass

        # クロール開始時に lastCrawlTime を即時更新・バックアップ保存
        data["lastCrawlTime"] = now_str
        save_data_json_with_backup(data)

        reset_waf_blocked_ministries()
        load_http_conditional_cache()
        rules = load_scraping_rules()
        url_rule_index = build_url_rule_index(rules)
        results = []
        stats = {
            "success": 0,
            "partial": 0,
            "failed": 0,
            "fetch_error": 0,
            "waf_skipped": 0,
            "waf_blocked_ministries": [],
            "waf_blocked_hosts": [],
            "new_meetings": 0,
            "stopped": False,
            "processed_councils": 0,
            "newly_added_list": [],
            "log_file": log_filepath
        }

        # 会議体ごとの既登録開催回URL（officialUrl）マップを事前構築（スマート差分探索エンジン用 / 資料0件再巡回保証付き）
        councils_meeting_urls = _build_known_meeting_urls(data.get("meetings", []))
        llm_fallback_queue = []
        target_by_id = {t["id"]: t for t in CRAWL_TARGETS if t.get("id")}
        latest_date_by_cid = {}
        for m in data.get("meetings", []):
            mcid = m.get("councilId")
            md = m.get("date", "")
            if mcid and md and md != "2099/01/01" and not m.get("isDateUnconfirmed"):
                if mcid not in latest_date_by_cid or md > latest_date_by_cid[mcid]:
                    latest_date_by_cid[mcid] = md

        total_councils = len(CRAWL_TARGETS)
        processed_counter = 0
        checkpoint_interval = 25  # 25件ごとにチェックポイント安全保存

        def process_target(idx, target):
            nonlocal processed_counter
            if stop_event and stop_event.is_set():
                return None

            pct = int((idx / max(total_councils, 1)) * 90)
            c_name = target.get("name", target.get("id"))
            c_min = target.get("ministry", "")
            norm_min = normalize_ministry_code(c_min) if c_min else ""

            target_host = _normalize_waf_host(target.get("url", ""))
            host_blocked = bool(target_host and is_host_waf_blocked(target_host))
            min_blocked = bool(norm_min and is_ministry_waf_blocked(norm_min))
            if host_blocked or min_blocked:
                skip_reason = f"WAF Blocked Skip (Host {target_host})" if host_blocked else f"WAF Blocked Skip (Ministry {norm_min})"
                skip_label = f"ホスト {target_host}" if host_blocked else f"省庁 {norm_min}"
                emit(f"▶ [{idx}/{total_councils}] [{c_min}] ⏭️ [WAF SKIP] {c_name}: {skip_label} で既に [WAF CHALLENGE BLOCKED] が発生しているためアクセスをスキップします。")
                with data_lock:
                    stats["processed_councils"] += 1
                    stats["waf_skipped"] += 1
                    update_crawl_status(data, target["id"], None, skip_reason)
                    processed_counter += 1
                    if processed_counter % checkpoint_interval == 0:
                        save_data_json_with_backup(data, create_backup=False)
                emit("-" * 65)
                return None

            emit(f"▶ [{idx}/{total_councils}] [{c_min}] HTTP GET: {c_name} ({target['url']})...", {
                "type": "council_start",
                "council_id": target["id"],
                "council_name": c_name,
                "ministry": c_min,
                "progress": pct,
                "current": idx,
                "total": total_councils,
                "log_file": log_filepath
            })

            prev_min = getattr(_thread_local, "current_ministry", None)
            _thread_local.current_ministry = norm_min or None
            try:
                html = fetch_url(target["url"], ministry=norm_min or None)
                
                if html:
                    c_id = target["id"]
                    target["existing_meeting_urls"] = councils_meeting_urls.get(c_id, set())
                    rule_obj = get_rule_for_target(rules, target, url_rule_index)
                    if rule_obj.get("_inherited_from_url"):
                        inherited_from = rule_obj.get("_council_id", "url_match")
                        emit(f"  ℹ️ [URL RULE INHERITED] 会議体ID {c_id} に対し、URL照合から既存探索ルール ({inherited_from}) を自動適用しました。")

                    item = execute_rule_retrieval(
                        target, html, rule_obj, use_llm=use_llm,
                        recheck_recent=recheck_recent, full_check=full_check
                    )

                    cr = item.get("crawlResult", "failed")
                    status_icon = {"success": "🟢", "partial": "🟡", "failed": "🔴"}.get(cr, "⚪")
                    emit(f"  -> {status_icon} [{cr.upper()}] タイトル: {item['pageTitle']}")
                    if item.get("resultReason"):
                        emit(f"  -> 判定理由: {item['resultReason']}")
                    emit(f"  -> 資料: {item['totalExtractedMaterials']} 件, 日付: {item['extractedDates']}, 抽出方法: {item['extractionMethod']}")

                    with data_lock:
                        stats["processed_councils"] += 1
                        stats[cr] = stats.get(cr, 0) + 1
                        results.append(item)
                        update_crawl_status(data, target["id"], item)
                        new_added = sync_new_meetings_from_crawl(data, target, item)
                        if new_added > 0:
                            stats["new_meetings"] += new_added
                            emit(f"  -> 📦 新規会議 {new_added} 件を data.json の meetings に自動追加・同期しました。", {
                                "type": "new_meeting_added",
                                "council_id": target["id"],
                                "council_name": c_name,
                                "new_added": new_added
                            })
                        elif use_llm:
                            try:
                                try:
                                    from llm.crawl_fallback import compute_crawl_anomaly_score, build_compact_dom_snippet
                                except ImportError:
                                    from admin.llm.crawl_fallback import compute_crawl_anomaly_score, build_compact_dom_snippet
                                anomaly = compute_crawl_anomaly_score(
                                    target, item, html=html, existing_latest_date=latest_date_by_cid.get(c_id, "")
                                )
                                if anomaly.get("needs_fallback"):
                                    llm_fallback_queue.append({
                                        "council_id": c_id,
                                        "name": c_name,
                                        "url": target.get("url", ""),
                                        "existing_latest_date": latest_date_by_cid.get(c_id, ""),
                                        "score": anomaly["score"],
                                        "reasons": anomaly["reasons"],
                                        "snippet": build_compact_dom_snippet(html, target.get("url", "")),
                                    })
                            except Exception:
                                pass

                        processed_counter += 1
                        # チェックポイント保存（25件ごと、または新規会議追加時）
                        if processed_counter % checkpoint_interval == 0 or new_added > 0:
                            data["lastCrawlTime"] = datetime.now().strftime("%Y/%m/%d %H:%M")
                            save_data_json_with_backup(data, create_backup=False)

                    return item
                else:
                    fetch_err = getattr(_thread_local, 'last_fetch_error', None) or 'Network fetch failed'
                    emit(f"  -> 🔴 [FETCH ERROR] ネットワーク取得失敗: {c_name} ({fetch_err})")
                    with data_lock:
                        stats["processed_councils"] += 1
                        stats["fetch_error"] += 1
                        update_crawl_status(data, target["id"], None, fetch_err)
                        processed_counter += 1
                        if processed_counter % checkpoint_interval == 0:
                            save_data_json_with_backup(data, create_backup=False)
                    return None
            except Exception as council_err:
                emit(f"  -> 🔴 [UNEXPECTED ERROR] 会議体巡回中に予期せぬ例外が発生しました ({c_name}): {council_err}")
                with data_lock:
                    stats["processed_councils"] += 1
                    stats["failed"] += 1
                    try:
                        update_crawl_status(data, target["id"], None, f"Unexpected error: {council_err}")
                    except Exception as status_err:
                        emit(f"  -> [WARN] update_crawl_status 記録失敗: {status_err}")
                    processed_counter += 1
                return None
            finally:
                _thread_local.current_ministry = prev_min
                emit("-" * 65)

        # 巡回実行ディスパッチ（直列 or ホスト単位マルチスレッド並行）
        if workers <= 1:
            for idx, target in enumerate(CRAWL_TARGETS, 1):
                if stop_event and stop_event.is_set():
                    emit(f"\n🛑 [STOP] ユーザーまたはシステムによる停止要求を受信しました。処理を安全に中断します（処理済み: {processed_counter}/{total_councils} 件）。")
                    stats["stopped"] = True
                    break
                process_target(idx, target)
                if idx < total_councils and not (stop_event and stop_event.is_set()):
                    time.sleep(0.35)
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
                future_map = {}
                for idx, target in enumerate(CRAWL_TARGETS, 1):
                    if stop_event and stop_event.is_set():
                        stats["stopped"] = True
                        break
                    future = executor.submit(process_target, idx, target)
                    future_map[future] = target

                for future in concurrent.futures.as_completed(future_map):
                    if stop_event and stop_event.is_set():
                        stats["stopped"] = True
                        for f in future_map:
                            f.cancel()
                        break
                    try:
                        future.result()
                    except Exception as e:
                        emit(f"[ERROR] Worker thread unhandled exception: {e}", file=sys.stderr)

        # Drop 153 (Track [LLM-Assist] フェーズ2): 異常スコア高会議体のバッチLLM構造補完
        if use_llm and llm_fallback_queue and not stats.get("stopped"):
            try:
                try:
                    from llm.client import LLMClient
                    from llm.crawl_fallback import run_batched_llm_crawl_fallback
                except ImportError:
                    from admin.llm.client import LLMClient
                    from admin.llm.crawl_fallback import run_batched_llm_crawl_fallback
                tier = "monthly" if (recent_years in (0, "0", "all", "none")) else "weekly"
                emit(f"\n[LLM-Assist フェーズ2] 異常スコア閾値超過 {len(llm_fallback_queue)} 会議体のバッチLLM構造補完を実行中 (tier={tier})...")
                fb_res = run_batched_llm_crawl_fallback(
                    llm_fallback_queue,
                    llm_client=LLMClient(schedule_tier=tier),
                    batch_size=5,
                )
                fb_stats = fb_res.get("stats", {})
                stats["llm_fallback"] = fb_stats
                for fb_cid, fb_item in (fb_res.get("results_by_council") or {}).items():
                    fb_target = target_by_id.get(fb_cid)
                    if not fb_target:
                        continue
                    fb_added = sync_new_meetings_from_crawl(data, fb_target, fb_item)
                    update_crawl_status(data, fb_cid, fb_item)
                    if fb_added > 0:
                        stats["new_meetings"] += fb_added
                        emit(f"  🤖 [LLMバッチ補完] [{fb_cid}] {fb_target.get('name')}: +{fb_added} 開催回")
                emit(f"[LLM-Assist] バッチ補完完了 (status={fb_stats.get('status')}, resolved={fb_stats.get('resolved_councils')}件, calls={fb_stats.get('llm_calls')}, cache_hits={fb_stats.get('cache_hits')})")
            except Exception as e_fb:
                emit(f"[WARN] バッチLLM補完処理中に警告が発生しました: {e_fb}")

        # サマリー表示
        emit(f"\n{'='*65}")
        if stats.get("stopped"):
            emit(f" 🛑 クロール中断サマリー (途中停止・進捗安全保存済み)")
        else:
            emit(f" クロール結果サマリー (完了)")
        emit(f"{'='*65}")
        emit(f"  処理会議体数:          {stats['processed_councils']} / {total_councils} 件")
        emit(f"  🟢 成功 (success):     {stats['success']} 件")
        emit(f"  🟡 部分成功 (partial):    {stats['partial']} 件")
        emit(f"  🔴 失敗 (failed):      {stats['failed']} 件")
        emit(f"  🔴 取得エラー:         {stats['fetch_error']} 件")
        stats["waf_blocked_ministries"] = get_waf_blocked_ministries()
        stats["waf_blocked_hosts"] = get_waf_blocked_hosts()
        if stats.get("waf_skipped", 0) > 0 or stats["waf_blocked_hosts"] or stats["waf_blocked_ministries"]:
            blocked_parts = stats["waf_blocked_hosts"] or stats["waf_blocked_ministries"]
            blocked_str = ", ".join(blocked_parts) if blocked_parts else "-"
            emit(f"  ⏭️  WAFホストスキップ:   {stats.get('waf_skipped', 0)} 件 (遮断: {blocked_str})")
        emit(f"  📦 新規追加会議:       {stats['new_meetings']} 件")
        total_unconfirmed = get_unconfirmed_meetings_count(data)
        stats["unconfirmed_meetings"] = total_unconfirmed
        if total_unconfirmed > 0:
            emit(f"  ⚠️  開催日未確定 (2099/01/01): {total_unconfirmed} 件 (要確認・修正推奨)")
        if log_filepath:
            emit(f"  📄 ログファイル:       {log_filepath}")
        emit(f"{'='*65}")

        # 全体データに対して資料リンクの重複排除・正規化を実施
        deduplicate_data_materials(data)

        # data.json にクロールステータスと最終タイムスタンプを安全保存（バックアップ付き）
        now_str = datetime.now().strftime("%Y/%m/%d %H:%M")
        data["lastCrawlTime"] = now_str
        if save_data_json_with_backup(data):
            emit(f"[更新成功] SQLite マスターDB (admin/pmhub.db) および 2系統 JSON (docs/data.json, admin/admin_data.json) にクロール結果・ステータスと lastCrawlTime ({now_str}) を安全に保存・自動エクスポートしました。")
        else:
            emit(f"[WARN] data.json 更新失敗")

        # Drop 71: 新規・更新配付資料のローカル自動保存 (PMM 連動)
        if not stats.get("stopped") and not skip_download and stats.get("new_meetings", 0) > 0:
            new_m_ids = [m["id"] for m in data.get("meetings", []) if m.get("isNewlyDiscovered")]
            if new_m_ids:
                try:
                    emit(f"[PMM] 新規・更新された開催回（{len(new_m_ids)}件）の配付資料をローカル (local_docs/) へ自動保存中...")
                    from admin.pmm.downloader import download_materials
                    dl_stats = download_materials(meeting_ids=new_m_ids)
                    emit(f"[PMM] ローカル保存完了: {dl_stats.get('downloaded', 0)} 件取得, {dl_stats.get('skipped', 0)} 件既存, {dl_stats.get('failed', 0)} 件失敗")
                except Exception as e_pmm:
                    emit(f"[PMM WARN] ローカル自動保存中に軽微な警告が発生しました: {e_pmm}")

        # 新規追加された会議リストを抽出してイベントに添付
        newly_added = [m for m in data.get("meetings", []) if m.get("isNewlyDiscovered")]
        stats["newly_added_list"] = newly_added[:20]

        finish_type = "crawl_stopped" if stats.get("stopped") else "crawl_completed"
        emit(f"処理終了: SQLite マスターDBおよび 2系統 JSON を更新しました。", {
            "type": finish_type,
            "progress": 100,
            "stats": stats,
            "newly_added_count": len(newly_added),
            "lastCrawlTime": now_str,
            "log_file": log_filepath,
            "stopped": stats.get("stopped", False)
        })
        
        return stats
    finally:
        save_http_conditional_cache()
        unregister_crawler_logfile(log_f)
        unregister_crawler_logfile(latest_f)
        if log_f:
            try: log_f.close()
            except OSError: pass
        if latest_f:
            try: latest_f.close()
            except OSError: pass


def resolve_news_portal_urls(portal_def):
    """ポータルURLから最新年・月のサブページURLを自動解決（Drop 68）"""
    url = portal_def["url"]
    ptype = portal_def.get("type", "news_feed")

    if ptype in ("news_feed", "mhlw_indexshingi", "rss"):
        return [url]

    html = fetch_url(url, timeout=10)
    if not html:
        return [url]

    soup = BeautifulSoup(html, "html.parser")

    # meta refresh の自動追従 (MLIT 等)
    if ptype == "meta_refresh":
        meta_refresh = soup.find("meta", attrs={"http-equiv": re.compile(r"refresh", re.I)})
        if meta_refresh and "content" in meta_refresh.attrs:
            m = re.search(r"url=([^;]+)", meta_refresh["content"], re.I)
            if m:
                target_url = urllib.parse.urljoin(url, m.group(1).strip())
                return [target_url]
        return [url]

    # deep_portal: 現在年月ベースの動的年・月サブページ探索 (Drop 146)
    if ptype == "deep_portal":
        now = datetime.now()
        curr_ym = now.year * 100 + now.month
        curr_reiwa = now.year - 2018
        prev_month_dt = (now.replace(day=1) - timedelta(days=1))
        zenkaku_reiwa = str(curr_reiwa).translate(str.maketrans('0123456789', '０１２３４５６７８９'))
        dyn_tokens = [
            f"{now.year:04d}{now.month:02d}",
            f"{prev_month_dt.year:04d}{prev_month_dt.month:02d}",
            f"令和{curr_reiwa}",
            f"令和{zenkaku_reiwa}",
            f"r{curr_reiwa}_",
            f"/{now.year:04d}",
            f"{now.month}月",
        ]

        sub_pattern = portal_def.get("subpage_pattern")
        pattern_urls = []
        fallback_urls = []
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href or href.startswith(("javascript:", "#", "mailto:", "tel:")):
                continue
            text = normalize_text(a.get_text(" ", strip=True))
            full_url = urllib.parse.urljoin(url, href)
            if sub_pattern and re.search(sub_pattern, href):
                pattern_urls.append((full_url, text, href))
            elif any(k in text or k in href for k in dyn_tokens):
                fallback_urls.append((full_url, text, href))

        found_urls = pattern_urls if pattern_urls else fallback_urls

        if found_urls:
            def score_url(item):
                furl, txt, h = item
                # 1. FSA 令和N事務年度メニュー (例: r8_news_menu.html)
                m_r = re.search(r'\br(\d+)_news_menu', furl, re.I)
                if m_r:
                    return 300000 + int(m_r.group(1))
                # 2. YYYYMM (例: 202611.html)
                m_ym = re.search(r'(?<!\d)(20\d{2})(0[1-9]|1[0-2])(?!\d)', furl)
                if m_ym:
                    return int(m_ym.group(1)) * 100 + int(m_ym.group(2))
                # 3. 年次一覧インデックス (末尾が /2026 や /2026/ や /2026/index.html)
                m_year_idx = re.search(r'/(20\d{2})(?:/(?:index\.html?)?)?$', furl.split('?')[0].split('#')[0])
                if m_year_idx:
                    return int(m_year_idx.group(1)) * 100 + 99
                # 4. 年配下の個別記事 (例: /press/2026/261028_houdou)
                m_year_sub = re.search(r'/(20\d{2})/(\d{2})(0[1-9]|1[0-2])(\d{2})', furl)
                if m_year_sub:
                    return int(m_year_sub.group(1)) * 100 + int(m_year_sub.group(3))
                # 5. その他の年付きパス
                m_year_any = re.search(r'/(20\d{2})(?:/|$)', furl)
                if m_year_any:
                    return int(m_year_any.group(1)) * 100
                # 6. リンクテキストの月表記
                m_txt_m = re.search(r'(\d{1,2})月', txt)
                if m_txt_m:
                    m_num = int(m_txt_m.group(1))
                    if 1 <= m_num <= 12:
                        y_cand = now.year if m_num <= now.month else now.year - 1
                        return y_cand * 100 + m_num
                m_r_any = re.search(r'\br(\d+)(?:[/_.]|$)', furl, re.I)
                if m_r_any:
                    return (2018 + int(m_r_any.group(1))) * 100
                return 0

            sorted_urls = sorted(found_urls, key=score_url, reverse=True)
            unique = list(dict.fromkeys(u[0] for u in sorted_urls))
            top_url = unique[0] if unique else url
            top_score = score_url(sorted_urls[0])

            # FSA 等 (rN_news_menu): 通常は最新事務年度のみ（年度替わり直後の7月は前年度も確認）
            if sub_pattern and "news_menu" in sub_pattern:
                return unique[:2] if now.month == 7 else unique[:1]

            # NRA 等 (\d{6} 月次パターン): 当月アーカイブ未作成時はポータル自身も含める
            if sub_pattern and r"\d{6}" in sub_pattern and top_score < curr_ym:
                return [url] + [u for u in unique[:1] if u != url]

            # PPC 等 (\d{4} 年次パターン): ポータル自身にも速報があるため親ポータル＋最新年を返す
            if sub_pattern and r"\d{4}" in sub_pattern and top_url != url:
                return [url] + [u for u in unique[:1] if u != url]

            return unique[:2]

    return [url]


def extract_news_date_with_year(text, base_year="2026"):
    """ニューステキストから掲載日・開催日を抽出し YYYY/MM/DD へ正規化（Drop 134）。
    完全な年月日（2026年11月5日、令和8年11月5日等）を優先し、
    月日のみ（11月5日、11/5等）の場合は base_year を補完して YYYY/MM/DD を返す。
    """
    if not text:
        return ""
    # 1. 完全年月日パース
    p_dates = extract_clean_dates_from_html(text)
    if p_dates and p_dates[0] != "2099/01/01":
        dt = parse_japanese_date(p_dates[0])
        if dt:
            return dt.strftime("%Y/%m/%d")

    # 2. 月日のみのパース (例: "11月5日", "11/5", "11-5")
    m = re.search(r'(?<!\d)(\d{1,2})月(\d{1,2})日', text)
    if not m:
        m = re.search(r'(?<![\d\w\/\-])(\d{1,2})[/-](\d{1,2})(?![\d\w\/\-])', text)
    if m:
        month = int(m.group(1))
        day = int(m.group(2))
        if 1 <= month <= 12 and 1 <= day <= 31:
            try:
                by = int(base_year)
            except Exception:
                by = datetime.now().year
            return f"{by:04d}/{month:02d}/{day:02d}"

    return ""


def extract_news_items_from_html(html, page_url, ministry_code, ptype, since_date=None):
    """HTMLまたはRSS/RDFフィードから会議関連のニュース記事を抽出（Drop 68 / Drop 133 / Drop 134）"""
    if ptype == "rss":
        import xml.etree.ElementTree as ET
        import email.utils as _email_utils

        rss_keywords = ["審議会", "検討会", "部会", "委員会", "懇談会", "ワーキング", "タスクフォース", "分科会", "研究会", "有識者会議"]
        rss_nav_excludes = ["トップページ", "目次", "プライバシーポリシー", "アクセシビリティ", "リンク集", "免責事項", "採用", "公募", "人事異動", "の委員について", "委員の任命", "委員の選任", "委員について"]
        rss_base_year = since_date[:4] if (since_date and len(since_date) >= 4 and since_date[:4].isdigit()) else str(datetime.now().year)
        rss_items = []
        seen_rss_urls = set()

        def _parse_rss_date(raw_dt_str):
            s = str(raw_dt_str or "").strip()
            if not s:
                return ""
            iso_m = re.match(r'^(\d{4})[-/](\d{1,2})[-/](\d{1,2})', s)
            if iso_m:
                return f"{int(iso_m.group(1)):04d}/{int(iso_m.group(2)):02d}/{int(iso_m.group(3)):02d}"
            try:
                dt_obj = _email_utils.parsedate_to_datetime(s)
                if dt_obj:
                    return dt_obj.strftime("%Y/%m/%d")
            except Exception:
                pass
            return extract_news_date_with_year(s, rss_base_year)

        entries = []
        try:
            root = ET.fromstring((html or "").strip())
            for elem in root.iter():
                local = elem.tag.rsplit("}", 1)[-1].lower()
                if local in ("item", "entry"):
                    title_txt = ""
                    link_href = ""
                    date_raw = ""
                    for ch in elem:
                        c_tag = ch.tag.rsplit("}", 1)[-1].lower()
                        if c_tag == "title" and not title_txt:
                            title_txt = (ch.text or "").strip()
                        elif c_tag == "link" and not link_href:
                            link_href = (ch.text or "").strip() or (ch.attrib.get("href") or "").strip()
                        elif c_tag in ("date", "pubdate", "updated", "published") and not date_raw:
                            date_raw = (ch.text or "").strip()
                    if title_txt and link_href:
                        entries.append((title_txt, link_href, date_raw))
        except Exception:
            for m_item in re.finditer(r'<(?:item|entry)\b[^>]*>(.*?)</(?:item|entry)>', html or "", re.S | re.I):
                blk = m_item.group(1)
                tm = re.search(r'<title[^>]*>(.*?)</title>', blk, re.S | re.I)
                lm = re.search(r'<link[^>]*href=["\']([^"\']+)["\']|<link[^>]*>(.*?)</link>', blk, re.S | re.I)
                dm = re.search(r'<(?:dc:date|pubDate|updated|published)[^>]*>(.*?)</(?:dc:date|pubDate|updated|published)>', blk, re.S | re.I)
                t_val = re.sub(r'<[^>]+>', '', tm.group(1)).strip() if tm else ""
                l_val = (lm.group(1) or lm.group(2) or "").strip() if lm else ""
                d_val = dm.group(1).strip() if dm else ""
                if t_val and l_val:
                    entries.append((t_val, l_val, d_val))

        for raw_title, raw_link, raw_date in entries:
            text = normalize_text(raw_title)
            if not text or not raw_link:
                continue
            if not (any(kw in text for kw in rss_keywords) or any(re.search(p, text) for p in [r'第\s*\d+\s*回', r'開催', r'配付資料', r'議事録', r'議事次第'])):
                continue
            if any(nav in text for nav in rss_nav_excludes):
                continue
            full_url = urllib.parse.urljoin(page_url, raw_link)
            if full_url in seen_rss_urls:
                continue
            item_date = _parse_rss_date(raw_date) or extract_news_date_with_year(text, rss_base_year)
            if since_date and (not item_date or item_date < since_date):
                continue
            seen_rss_urls.add(full_url)
            rss_items.append({
                "title": text,
                "url": full_url,
                "date": item_date,
                "is_shingi_index": False,
                "ministry": ministry_code
            })
        return rss_items

    soup = BeautifulSoup(html, "html.parser")
    items = []

    # 基準年の解決（since_date 優先、なければ URL 中の年、なければ現在年）
    base_year = "2026"
    if since_date and len(since_date) >= 4 and since_date[:4].isdigit():
        base_year = since_date[:4]
    else:
        url_year_m = re.search(r'/(20\d{2})[/-]?', page_url)
        if url_year_m:
            base_year = url_year_m.group(1)
        else:
            base_year = str(datetime.now().year)

    # 1. 厚労省 indexshingi.html の NEW マーカー検知
    if ptype == "mhlw_indexshingi":
        for em in soup.find_all(lambda tag: tag.name in ['em', 'span'] and 'new' in tag.get_text().strip().lower()):
            parent = em.find_parent(['li', 'tr', 'div', 'p'])
            if not parent:
                continue
            a = parent.find('a', href=True)
            if not a:
                continue
            link_url = urllib.parse.urljoin(page_url, a['href'])
            link_text = normalize_text(a.get_text())
            time_tag = parent.find('time')
            date_str = ""
            if time_tag and time_tag.get('datetime'):
                raw_dt = time_tag['datetime'][:10].replace('-', '/')
                dt = parse_japanese_date(raw_dt)
                date_str = dt.strftime("%Y/%m/%d") if dt else raw_dt
            if not date_str:
                date_str = extract_news_date_with_year(parent.get_text(' ', strip=True), base_year)
            if since_date:
                if not date_str or date_str < since_date:
                    continue
            items.append({
                "title": link_text,
                "url": link_url,
                "date": date_str,
                "is_shingi_index": True,
                "ministry": ministry_code
            })
        return items

    # 2. 一般ニュース・新着フィード
    keywords = ["審議会", "検討会", "部会", "委員会", "懇談会", "ワーキング", "タスクフォース", "分科会", "研究会", "有識者会議"]
    for a in soup.find_all("a", href=True):
        if a.find_parent(["header", "footer", "nav"]):
            continue
        text = normalize_text(a.get_text())
        href = a["href"].strip()
        if not text or not href:
            continue
        if href.startswith(("javascript:", "#", "mailto:", "tel:")):
            continue

        full_url = urllib.parse.urljoin(page_url, href)

        if any(kw in text for kw in keywords) or any(re.search(p, text) for p in [r'第\s*\d+\s*回', r'開催', r'配付資料', r'議事録', r'議事次第']):
            if any(nav in text for nav in ["トップページ", "目次", "プライバシーポリシー", "アクセシビリティ", "リンク集", "免責事項", "採用", "公募", "人事異動", "の委員について", "委員の任命", "委員の選任", "委員について"]):
                continue

            # Drop 133 / Drop 134 / Drop 146: 親コンテナチェーン・先行見出し・日付要素からの掲載日・開催日パース
            item_date = ""
            for parent in a.find_parents(['p', 'li', 'tr', 'dd', 'dl', 'div', 'article'], limit=4):
                if parent.name in ('div', 'dl', 'article') and len(parent.find_all('a', href=True)) > 3:
                    break
                time_tag = parent.find('time')
                if time_tag and time_tag.get('datetime'):
                    raw_dt = time_tag['datetime'][:10].replace('-', '/')
                    dt = parse_japanese_date(raw_dt)
                    item_date = dt.strftime("%Y/%m/%d") if dt else raw_dt
                    if item_date:
                        break
                item_date = extract_news_date_with_year(parent.get_text(' ', strip=True), base_year)
                if item_date:
                    break

            # 先行見出し・日付要素フォールバック（MHLW h2/h3/dt, MOE summary, MAFF/RINYA/JFA p.list_item_date 等）
            if not item_date:
                for prev_el in a.find_all_previous(
                    lambda tag: (
                        tag.name in ('h2', 'h3', 'h4', 'dt', 'summary')
                        or (tag.name in ('p', 'div', 'span') and any('date' in c.lower() for c in (tag.get('class') or [])))
                    ),
                    limit=10
                ):
                    if prev_el.find_parent('li') is not None:
                        continue
                    cand_date = extract_news_date_with_year(prev_el.get_text(' ', strip=True), base_year)
                    if cand_date:
                        item_date = cand_date
                        break
                    if prev_el.name in ('h2', 'h3'):
                        break

            # リンクテキスト自身からの日付抽出フォールバック
            if not item_date:
                item_date = extract_news_date_with_year(text, base_year)

            # 日付フィルタリング（前回クロール日 - 1日 以前の古い告知、および日付未特定の常設目次リンクをスキップ）
            if since_date:
                if not item_date or item_date < since_date:
                    continue

            items.append({
                "title": text,
                "url": full_url,
                "date": item_date,
                "is_shingi_index": False,
                "ministry": ministry_code
            })

    return items


def match_council_from_news_item(item, councils_by_url, councils_by_min):
    """ニュース項目から登録済み会議体（councils）を高精度名寄せマッチング（Drop 68 / Drop 129 ドメイン逆引き対応）"""
    url = item.get("url", "").rstrip("/")
    title = item.get("title", "")
    min_code = item.get("ministry", "")

    # Drop 129: URLドメインから真の省庁コードを逆引き推定（内閣府ポータル等から外局・他省庁へのリンク対応）
    domain_to_min = {
        'www.fsc.go.jp': 'FSC', 'fsc.go.jp': 'FSC',
        'www.caa.go.jp': 'CAA', 'caa.go.jp': 'CAA',
        'www.ppc.go.jp': 'PPC', 'ppc.go.jp': 'PPC',
        'www.digital.go.jp': 'DIGITAL', 'digital.go.jp': 'DIGITAL',
        'www.cfa.go.jp': 'CFA', 'cfa.go.jp': 'CFA',
        'www.fsa.go.jp': 'FSA', 'fsa.go.jp': 'FSA',
        'www.soumu.go.jp': 'MIC', 'soumu.go.jp': 'MIC',
        'www.fdma.go.jp': 'FDMA', 'fdma.go.jp': 'FDMA',
        'www.rinya.maff.go.jp': 'RINYA', 'rinya.maff.go.jp': 'RINYA',
        'www.jfa.maff.go.jp': 'JFA', 'jfa.maff.go.jp': 'JFA',
        'www.enecho.meti.go.jp': 'METI', 'enecho.meti.go.jp': 'METI',
        'www.jpo.go.jp': 'METI', 'jpo.go.jp': 'METI',
        'www.chusho.meti.go.jp': 'METI', 'chusho.meti.go.jp': 'METI',
        'www.mlit.go.jp': 'MLIT', 'mlit.go.jp': 'MLIT',
        'www.env.go.jp': 'MOE', 'env.go.jp': 'MOE',
        'www.nra.go.jp': 'NRA', 'nra.go.jp': 'NRA',
        'www.mod.go.jp': 'MOD', 'mod.go.jp': 'MOD',
        'www.cas.go.jp': 'CAS', 'cas.go.jp': 'CAS',
        'www.cao.go.jp': 'CAO', 'cao.go.jp': 'CAO',
        'www.moj.go.jp': 'MOJ', 'moj.go.jp': 'MOJ',
        'www.mof.go.jp': 'MOF', 'mof.go.jp': 'MOF',
        'www.mext.go.jp': 'MEXT', 'mext.go.jp': 'MEXT',
        'www.mhlw.go.jp': 'MHLW', 'mhlw.go.jp': 'MHLW',
        'www.maff.go.jp': 'MAFF', 'maff.go.jp': 'MAFF'
    }
    parsed_u = urllib.parse.urlparse(url)
    inferred_min = domain_to_min.get(parsed_u.netloc.lower(), min_code)
    if inferred_min:
        min_code = inferred_min

    # 1. URL完全一致
    if url in councils_by_url:
        return councils_by_url[url], "URL_EXACT"

    norm_title = normalize_text(title)
    clean_norm_title = norm_title.replace(" ", "").replace("　", "")
    no_round_title = re.sub(r'第\d+回', '', clean_norm_title)
    cand_councils = councils_by_min.get(min_code, [])
    # 非廃止（isClosed != True）を優先し、同一条件では名称長降順
    cand_councils = sorted(
        cand_councils,
        key=lambda c: (not bool(c.get("isClosed")), len(c.get("name", ""))),
        reverse=True
    )

    # 2. 固有URLディレクトリ一致（他会議体の親ディレクトリになっていない固有サブディレクトリを最長一致優先）
    all_c_dirs = []
    for c in cand_councils:
        c_url = c.get("officialUrl", "")
        if not c_url:
            continue
        parsed_c = urllib.parse.urlparse(c_url)
        if parsed_c.netloc == parsed_u.netloc:
            dir_c = posixpath_dir = os.path.dirname(parsed_c.path).rstrip("/")
            if dir_c and len(dir_c) > 10:
                all_c_dirs.append((c, dir_c))

    generic_root_dirs = {"/singi", "/shingi", "/shingikai", "/news", "/seisaku", "/policy", "/committee"}
    specific_dir_matches = []
    broad_dir_matches = []
    for c, dir_c in all_c_dirs:
        if dir_c.lower() in generic_root_dirs:
            continue
        if dir_c + "/" in parsed_u.path or parsed_u.path.rstrip("/") == dir_c:
            # 他の会議体がこの dir_c を親としてサブディレクトリを持っていないか判定
            has_child_dir = any(
                other_dir != dir_c and other_dir.startswith(dir_c + "/")
                for _, other_dir in all_c_dirs
            )
            score_tuple = (not bool(c.get("isClosed")), len(dir_c), len(c.get("name", "")))
            if not has_child_dir:
                specific_dir_matches.append((score_tuple, c))
            else:
                broad_dir_matches.append((score_tuple, c))

    if specific_dir_matches:
        specific_dir_matches.sort(key=lambda x: x[0], reverse=True)
        return specific_dir_matches[0][1], "URL_PATH_MATCH"

    # 3. 鉤括弧名・完全一致（部分一致より完全一致を最優先）
    brackets = re.findall(r'[「『【]([^」』】]+)[」』】]', norm_title)
    for b in brackets:
        b_clean = normalize_text(b).replace(" ", "").replace("　", "")
        for c in cand_councils:
            c_clean = normalize_text(c.get("name", "")).replace(" ", "").replace("　", "")
            if c_clean and c_clean == b_clean:
                return c, "BRACKET_NAME"

    # 4. 会議体名部分一致（空白・回次除去・非廃止優先・最長一致）
    for c in cand_councils:
        c_clean = normalize_text(c.get("name", "")).replace(" ", "").replace("　", "")
        if len(c_clean) >= 4 and (c_clean in clean_norm_title or c_clean in no_round_title):
            return c, "TEXT_CONTAINS"

    # 5. 鉤括弧名・部分一致フォールバック（名称長が近いものを優先）
    partial_bracket_matches = []
    for b in brackets:
        b_clean = normalize_text(b).replace(" ", "").replace("　", "")
        for c in cand_councils:
            c_clean = normalize_text(c.get("name", "")).replace(" ", "").replace("　", "")
            if c_clean and (c_clean in b_clean or b_clean in c_clean):
                score = (not bool(c.get("isClosed")), -abs(len(c_clean) - len(b_clean)), len(c_clean))
                partial_bracket_matches.append((score, c))
    if partial_bracket_matches:
        partial_bracket_matches.sort(key=lambda x: x[0], reverse=True)
        return partial_bracket_matches[0][1], "BRACKET_NAME"

    # 6. URLパス・ディレクトリ一致（広域親ディレクトリの最終フォールバック）
    if broad_dir_matches:
        broad_dir_matches.sort(key=lambda x: x[0], reverse=True)
        return broad_dir_matches[0][1], "URL_PATH_MATCH"

    return None, None


def _process_unmatched_news_items(
    data, unmatched_items, rules, councils_by_min, councils_by_url, detected_councils_to_crawl, emit
):
    """
    Daily 走査で既存会議体にマッチしなかった会議系ニュースを処理する (Drop 152 / A-2)。
    1. コア名称一致の既存会議体があれば、URL移転（年次・期替わり新URL）を安全に自動追跡する。
    2. 完全に未知の新設会議体であれば、親ページ逆引き・スラグID採番・最適ルール推定の上で即時登録し、
       同回内のピンポイント巡回（detected_councils_to_crawl）へ追加する。
    """
    if not unmatched_items:
        return 0, 0

    try:
        from discovery_modules import (
            extract_council_name_from_news_title,
            get_core_council_name,
            clean_council_name,
            infer_council_category,
            generate_council_slug_id,
            is_non_council_noise,
            is_single_press_or_notice_url,
            is_individual_meeting_subpage_url,
            normalize_url,
            get_url_clean_key,
            get_max_seq,
            resolve_parent_url_from_press_release,
        )
        from discover_councils import infer_scraping_rule_for_council
    except ImportError:
        from admin.discovery_modules import (
            extract_council_name_from_news_title,
            get_core_council_name,
            clean_council_name,
            infer_council_category,
            generate_council_slug_id,
            is_non_council_noise,
            is_single_press_or_notice_url,
            is_individual_meeting_subpage_url,
            normalize_url,
            get_url_clean_key,
            get_max_seq,
            resolve_parent_url_from_press_release,
        )
        from admin.discover_councils import infer_scraping_rule_for_council

    rejected_ids, rejected_names_raw, rejected_urls_raw = get_rejected_identifiers()
    rejected_names = set(rejected_names_raw or ())
    for rn in list(rejected_names):
        cn = clean_council_name(rn)
        if cn:
            rejected_names.add(cn)
    rejected_urls = {normalize_url(u) for u in (rejected_urls_raw or ()) if u}
    rejected_clean_keys = {get_url_clean_key(u) for u in (rejected_urls_raw or ()) if u and get_url_clean_key(u)}

    all_portal_urls = set()
    for m_info in (data.get("ministries") or {}).values():
        if isinstance(m_info, dict):
            for pu in (m_info.get("councilsUrls") or []):
                if pu:
                    all_portal_urls.add(normalize_url(pu))
            for np_def in (m_info.get("newsPortals") or []):
                if isinstance(np_def, dict) and np_def.get("url"):
                    all_portal_urls.add(normalize_url(np_def["url"]))

    councils_list = data.setdefault("councils", [])
    existing_urls = {normalize_url(c.get("officialUrl", "")) for c in councils_list if c.get("officialUrl")}
    used_ids = {c.get("id") for c in councils_list if c.get("id")}
    next_seq = get_max_seq(councils_list) + 1
    scraping_rules = data.setdefault("scrapingRules", {})
    categories_def = data.get("categories") or {}
    search_kws = [
        "審議会", "検討会", "委員会", "部会", "分科会", "懇談会", "ワーキンググループ",
        "ワーキング・グループ", "スタディグループ", "スタディ・グループ", "WG", "SG",
        "審査会", "研究会", "プロジェクトチーム", "タスクフォース", "有識者会議",
        "本部", "推進会議", "円卓会議", "会議", "協議会"
    ]
    sub_keywords = ("部会", "分科会", "小委員会", "委員会", "ワーキンググループ", "検討会", "研究会", "審査会", "専門家会合", "タスクフォース")
    now_ts = datetime.now().strftime("%Y/%m/%d %H:%M")

    added_councils = 0
    migrated_urls = 0
    seen_core_pairs = set()

    for item in unmatched_items:
        raw_title = (item.get("title") or "").strip()
        item_url = (item.get("url") or "").strip()
        min_code = normalize_ministry_code(item.get("ministry", ""))
        if not raw_title or not item_url or not min_code:
            continue

        cand_name = extract_council_name_from_news_title(raw_title, search_kws)
        if not cand_name or len(cand_name) < 4:
            continue
        if is_non_council_noise(cand_name, raw_title, item_url):
            continue

        cand_core = get_core_council_name(cand_name)
        if not cand_core or (min_code, cand_core) in seen_core_pairs:
            continue
        seen_core_pairs.add((min_code, cand_core))

        clean_cand = clean_council_name(cand_name)
        if cand_name in rejected_names or (clean_cand and clean_cand in rejected_names):
            continue
        if normalize_url(item_url) in rejected_urls:
            continue

        resolved_url = resolve_parent_url_from_press_release(item_url, cand_name, min_code)
        if is_single_press_or_notice_url(resolved_url) or is_individual_meeting_subpage_url(resolved_url) or (is_single_press_or_notice_url(item_url) and resolved_url == item_url):
            continue
        if is_non_council_noise(cand_name, raw_title, resolved_url) or (
            resolved_url == item_url and is_preliminary_notice_page(resolved_url, raw_title, check_generic=False)
        ):
            continue

        norm_res = normalize_url(resolved_url)
        clean_res_key = get_url_clean_key(resolved_url)
        if (
            not norm_res
            or norm_res in all_portal_urls
            or norm_res in rejected_urls
            or (clean_res_key and clean_res_key in rejected_clean_keys)
            or is_generic_index_url(resolved_url, cand_name, ministry=min_code)
        ):
            continue

        # 1. 既存会議体とのコア名称一致チェック（年度切替 URL 移転の自動追跡）
        same_min_councils = councils_by_min.get(min_code, [])
        matched_core_c = next(
            (c for c in same_min_councils if not c.get("isClosed") and get_core_council_name(c.get("name", "")) == cand_core),
            None
        )
        if matched_core_c is not None:
            old_url = (matched_core_c.get("officialUrl") or "").strip()
            if normalize_url(old_url) != norm_res and norm_res not in existing_urls:
                cid_m = matched_core_c["id"]
                if matched_core_c.get("manualLock"):
                    emit(f"  ℹ️ [URL移転候補 (manualLock保護)] [{cid_m}] {matched_core_c.get('name')} -> {resolved_url}")
                else:
                    if old_url and not matched_core_c.get("archiveUrl"):
                        matched_core_c["archiveUrl"] = old_url
                    matched_core_c["officialUrl"] = resolved_url
                    existing_urls.add(norm_res)
                    councils_by_url[resolved_url.rstrip("/")] = matched_core_c
                    if cid_m not in detected_councils_to_crawl:
                        detected_councils_to_crawl[cid_m] = (matched_core_c, f"URL_MIGRATION ({raw_title})", item.get("date", ""))
                    migrated_urls += 1
                    emit(f"  🔄 [URL移転自動追跡] [{cid_m}] {matched_core_c.get('name')}: {old_url} -> {resolved_url}")
            continue

        # 2. 新規 URL・サフィックス重複ガード
        if norm_res in existing_urls:
            continue
        n1 = re.sub(r'\s+', '', cand_name)
        is_suffix_dup = False
        for ex_c in same_min_councils:
            n2 = re.sub(r'\s+', '', ex_c.get("name", ""))
            if not n2:
                continue
            if n1 == n2:
                is_suffix_dup = True
                break
            if len(n1) >= 4 and len(n2) >= 4 and any(k in n1 for k in sub_keywords) and any(k in n2 for k in sub_keywords):
                if (n2.endswith(n1) and not n2.startswith(n1)) or (n1.endswith(n2) and not n1.startswith(n2)):
                    is_suffix_dup = True
                    break
        if is_suffix_dup:
            continue

        # 3. 純粋新規会議体として登録し、同一実行内で初回クロールを実行
        council_id, next_seq = generate_council_slug_id(min_code, resolved_url, used_ids, next_seq)
        if council_id in rejected_ids:
            continue
        used_ids.add(council_id)
        category, _ = infer_council_category(f"{cand_name} {raw_title}", categories_def)
        new_c = {
            "id": council_id,
            "name": cand_name,
            "ministry": min_code,
            "category": category,
            "officialUrl": resolved_url,
            "isNew": True,
            "isNewlyDiscovered": True,
            "discoveredAt": now_ts,
            "discoverySource": "ministry_news"
        }
        councils_list.append(new_c)
        councils_by_min.setdefault(min_code, []).append(new_c)
        councils_by_url[resolved_url.rstrip("/")] = new_c
        existing_urls.add(norm_res)

        inferred_rule = infer_scraping_rule_for_council(resolved_url)
        scraping_rules[council_id] = inferred_rule
        if isinstance(rules, dict):
            rules[council_id] = inferred_rule

        detected_councils_to_crawl[council_id] = (new_c, f"NEW_COUNCIL_DISCOVERY ({raw_title})", item.get("date", ""))
        added_councils += 1
        emit(f"  ✨ [Daily未マッチ新規会議体登録] [{min_code}] {council_id}: {cand_name} -> {resolved_url}")

    return added_councils, migrated_urls


def run_ministry_news_discovery(progress_callback=None, stop_event=None, ministry=None, skip_download=False):
    """
    各府省庁トップページおよび新着情報一覧から最近開催された会議を検知し、
    開催回・配付資料を取得する（Drop 68: --from-ministry-news オプション）
    """
    log_f, latest_f, log_filepath, latest_filepath = init_crawler_logfile()
    emit_lock = threading.Lock()

    register_crawler_logfile(log_f)
    register_crawler_logfile(latest_f)
    def emit(msg, payload=None):
        with emit_lock:
            safe_emit_log(msg)
        if progress_callback:
            try: progress_callback(msg, payload)
            except Exception: pass

    try:
        emit("=" * 65)
        emit(" 政策会議ウォッチ (PM-HUB) 省庁新着お知らせ会議検知ディスカバリー [Drop 68]")
        emit("=" * 65)

        data = load_data_json(DATA_JSON_FILE)

        # Drop 76 (要件3) & Drop 81 & Drop 138: 前回のクロールで付与された新着フラグをリセット
        prev_last_crawl = str(data.get("lastCrawlTime") or "").replace("-", "/")
        target_mins = {x.strip().upper() for x in ministry.split(",") if x.strip()} if ministry else None
        partial_cids = {c.get("id") for c in data.get("councils", []) if c.get("id") and c.get("ministry", "").upper() in target_mins} if target_mins else None
        reset_m_cnt = 0
        for m in data.get("meetings", []):
            if m.get("isNewlyDiscovered"):
                if partial_cids is not None and m.get("councilId") not in partial_cids:
                    continue
                m["isNewlyDiscovered"] = False
                reset_m_cnt += 1
        reset_c_cnt = 0
        for c in data.get("councils", []):
            if c.get("isNewlyDiscovered"):
                if partial_cids is not None and c.get("id") not in partial_cids:
                    continue
                disc_at = str(c.get("discoveredAt") or "").replace("-", "/")
                if prev_last_crawl and disc_at and disc_at > prev_last_crawl:
                    continue
                c["isNewlyDiscovered"] = False
                reset_c_cnt += 1
        if reset_m_cnt > 0 or reset_c_cnt > 0:
            emit(f"[新着リセット] 前回クロールの新着フラグをリセットしました (開催回: {reset_m_cnt}件, 会議体: {reset_c_cnt}件)")
        try:
            import sqlite3
            db_path = os.path.join(os.path.dirname(__file__), "pmhub.db")
            if os.path.exists(db_path):
                conn = sqlite3.connect(db_path)
                with conn:
                    if partial_cids is not None:
                        if partial_cids:
                            placeholders = ",".join("?" for _ in partial_cids)
                            cid_params = tuple(partial_cids)
                            conn.execute(
                                f"UPDATE meetings SET is_newly_discovered = 0 WHERE is_newly_discovered = 1 AND council_id IN ({placeholders});",
                                cid_params
                            )
                            if prev_last_crawl:
                                conn.execute(
                                    f"UPDATE councils SET is_newly_discovered = 0 WHERE is_newly_discovered = 1 AND id IN ({placeholders}) AND (discovered_at IS NULL OR discovered_at = '' OR REPLACE(discovered_at, '-', '/') <= ?);",
                                    cid_params + (prev_last_crawl,)
                                )
                            else:
                                conn.execute(
                                    f"UPDATE councils SET is_newly_discovered = 0 WHERE is_newly_discovered = 1 AND id IN ({placeholders});",
                                    cid_params
                                )
                    else:
                        conn.execute("UPDATE meetings SET is_newly_discovered = 0 WHERE is_newly_discovered = 1;")
                        if prev_last_crawl:
                            conn.execute(
                                "UPDATE councils SET is_newly_discovered = 0 WHERE is_newly_discovered = 1 AND (discovered_at IS NULL OR discovered_at = '' OR REPLACE(discovered_at, '-', '/') <= ?);",
                                (prev_last_crawl,)
                            )
                        else:
                            conn.execute("UPDATE councils SET is_newly_discovered = 0 WHERE is_newly_discovered = 1;")
                conn.close()
        except Exception:
            pass

        reset_waf_blocked_ministries()
        load_http_conditional_cache()
        councils = data.get("councils", [])
        # Drop 133 / Drop 149: 省庁および Daily 対象会議体の最終走査日時を crawlerConfig から取得
        crawler_cfg = data.setdefault("crawlerConfig", {})
        ministry_last_crawl = crawler_cfg.setdefault("ministryLastCrawlTime", {})
        daily_council_last_crawl = crawler_cfg.get("dailyCouncilLastCrawlTime")
        if not isinstance(daily_council_last_crawl, dict):
            daily_council_last_crawl = {}
        crawler_cfg["dailyCouncilLastCrawlTime"] = daily_council_last_crawl
        rules = load_scraping_rules(data)
        meetings = data.get("meetings", [])
        load_ministry_and_host_configs_from_db(data=data)

        # 会議体インデックス構築
        councils_by_min = {}
        councils_by_url = {}
        for c in councils:
            m = normalize_ministry_code(c.get("ministry", ""))
            councils_by_min.setdefault(m, []).append(c)
            if c.get("officialUrl"):
                councils_by_url[c.get("officialUrl").rstrip("/")] = c

        # 走査対象省庁の決定
        target_mins = [normalize_ministry_code(ministry)] if ministry else list(MINISTRY_NEWS_PORTALS.keys())
        emit(f"[INFO] 対象省庁: {', '.join(target_mins)} (計 {len(target_mins)} 省庁)")

        detected_councils_to_crawl = {}  # council_id -> (council, reason, date_hint)
        direct_meetings_to_add = []     # (council, subpage_item)
        unmatched_news_items = []       # 未マッチ会議関連ニュース（新設・URL移転候補）

        for min_code in target_mins:
            if stop_event and stop_event.is_set():
                emit("[INFO] 停止シグナルを検知したため走査を中断します。")
                break

            portal_defs = MINISTRY_NEWS_PORTALS.get(min_code, [])
            if not portal_defs:
                continue

            # Drop 133: 前回クロール日 - 1日 を探索基準日（since_date）として算出
            last_ts = ministry_last_crawl.get(min_code)
            since_date = None
            if last_ts:
                try:
                    base_str = last_ts.split()[0].replace("-", "/")
                    base_dt = datetime.strptime(base_str, "%Y/%m/%d")
                    since_date = (base_dt - timedelta(days=1)).strftime("%Y/%m/%d")
                except Exception:
                    since_date = None
            if not since_date:
                since_date = (datetime.now() - timedelta(days=3)).strftime("%Y/%m/%d")

            since_note = f" (探索基準日: {since_date} 以降)" if since_date else ""
            emit(f"\n--- [{min_code}] 新着情報・報道発表ポータル走査開始{since_note} ---")
            prev_min = getattr(_thread_local, "current_ministry", None)
            _thread_local.current_ministry = min_code
            try:
                for pdef in portal_defs:
                    if is_ministry_waf_blocked(min_code):
                        emit(f"  ⏭️ [WAF SKIP] 省庁 {min_code} は WAF CHALLENGE BLOCKED により以降の新着ポータル走査をスキップします。")
                        break
                    resolved_urls = resolve_news_portal_urls(pdef)
                    for rurl in resolved_urls:
                        if (min_code and is_ministry_waf_blocked(min_code)) or is_host_waf_blocked(rurl):
                            break
                        emit(f"  走査中: {rurl} ({pdef.get('type')})")
                        html = fetch_url(rurl, timeout=12, ministry=min_code)
                        if not html:
                            emit(f"    [WARN] フェッチ失敗: {rurl}")
                            continue

                        items = extract_news_items_from_html(html, rurl, min_code, pdef.get("type"), since_date=since_date)
                        emit(f"    -> 会議関連お知らせ {len(items)} 件を検出")

                        for item in items:
                            if is_ministry_waf_blocked(min_code):
                                break
                            matched_c, mtype = match_council_from_news_item(item, councils_by_url, councils_by_min)
                            if not matched_c:
                                unmatched_news_items.append(dict(item, ministry=min_code))
                                continue

                            cid = matched_c["id"]
                            item_url = item["url"]
                            item_title = item["title"]

                            # 1. 厚労省 indexshingi または親ページの場合はピンポイントクロール
                            if item.get("is_shingi_index") or item_url.rstrip("/") == matched_c.get("officialUrl", "").rstrip("/"):
                                if cid not in detected_councils_to_crawl:
                                    detected_councils_to_crawl[cid] = (matched_c, f"{mtype} ({item_title})", item.get("date", ""))
                                continue

                            # 2. 記事URLがPDF直リンクまたは末端配付資料ページか確認
                            if item_url.lower().endswith(".pdf"):
                                dates = [item["date"]] if item.get("date") else extract_clean_dates_from_html(item_title)
                                if dates and dates[0] != "2099/01/01":
                                    direct_meetings_to_add.append((matched_c, {
                                        "subpageUrl": item_url,
                                        "name": item_title,
                                        "title": item_title,
                                        "materials": [{"name": item_title, "url": item_url, "type": "pdf"}],
                                        "extractedDates": dates,
                                        "pageTitle": item_title
                                    }))
                            else:
                                # 記事ページをフェッチして配付資料が含まれるか確認
                                art_html = fetch_url(item_url, timeout=10, ministry=min_code, referer=rurl)
                                if art_html:
                                    mats = parse_materials_from_html(art_html, item_url)
                                    art_soup = BeautifulSoup(art_html, "html.parser")
                                    p_title = extract_page_title(art_soup, fallback_url="")
                                    if not p_title:
                                        h_tag = art_soup.find(["h1", "h2", "h3"]) or art_soup.title
                                        p_title = h_tag.get_text(strip=True) if h_tag else item_title
                                    art_dates = extract_clean_dates_from_html(art_html)
                                    clean_t = clean_meeting_title(p_title)
                                    if is_generic_title_text(clean_t) or clean_t == matched_c["name"]:
                                        fallback_t = re.sub(r'の?(?:配[付布]資料|資料|議事録|議事次第)?(?:を?[公掲]開(?:しました)?)?$', '', item_title).strip()
                                        fallback_t = re.sub(r'の?開催について$', '', fallback_t).strip()
                                        clean_t = clean_meeting_title(fallback_t)

                                    
                                    # Drop 75: 既存開催回タイトル幹との類似度検証
                                    existing_meets_for_c = [m for m in meetings if m.get("councilId") == cid]
                                    if is_title_inconsistent_with_council(clean_t, matched_c["name"], [m.get("name", "") for m in existing_meets_for_c]):
                                        if cid not in detected_councils_to_crawl:
                                            detected_councils_to_crawl[cid] = (matched_c, f"{mtype} (タイトル不整合・親ページ巡回誘導: {item_title})", "")
                                        continue
                                    # 日付が存在し、資料がある場合（かつ事前案内のみでない場合）は直接追加
                                    if mats and art_dates and not is_preliminary_notice_page(item_url, clean_t):
                                        direct_meetings_to_add.append((matched_c, {
                                            "subpageUrl": item_url,
                                            "name": clean_t,
                                            "title": clean_t,
                                            "materials": mats,
                                            "extractedDates": art_dates,
                                            "pageTitle": clean_t
                                        }))
                                    else:
                                        # 事前案内または資料0件の場合は親会議体をピンポイントクロール対象に追加
                                        if cid not in detected_councils_to_crawl:
                                            detected_councils_to_crawl[cid] = (matched_c, f"{mtype} (事前告知誘導: {item_title})", "")
            finally:
                _thread_local.current_ministry = prev_min

        unmatched_added_c, unmatched_migrated_c = _process_unmatched_news_items(
            data, unmatched_news_items, rules, councils_by_min, councils_by_url, detected_councils_to_crawl, emit
        )

        emit(f"\n[検知結果サマリー]")
        if unmatched_added_c > 0 or unmatched_migrated_c > 0:
            emit(f"  ・未マッチ検知 新設会議体: {unmatched_added_c} 件 / URL移転追跡: {unmatched_migrated_c} 件")
        emit(f"  ・直接資料抽出対象: {len(direct_meetings_to_add)} 件")
        emit(f"  ・ピンポイント巡回対象会議体: {len(detected_councils_to_crawl)} 件")

        run_start_ts = datetime.now().strftime("%Y/%m/%d %H:%M")
        new_meetings_total = 0
        daily_crawled_cids = set()

        # 直接資料抽出ミーティングの反映（親ページ未巡回のため Weekly 除外対象 daily_crawled_cids には含めない: Drop 150）
        for matched_c, sub_item in direct_meetings_to_add:
            m_cid = matched_c.get("id")
            if m_cid:
                update_crawl_status(data, m_cid, {
                    "scrapedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "crawlResult": "success",
                    "resultReason": "省庁新着ポータルから直接抽出",
                    "extractionMethod": "ministry_news_direct",
                    "totalExtractedMaterials": len(sub_item.get("materials", [])),
                    "extractedDates": sub_item.get("extractedDates", [])
                })
            scraped_mock = {
                "subpageMeetings": [sub_item],
                "materials": sub_item.get("materials", [])
            }
            c_target = dict(matched_c)
            c_target.setdefault("url", matched_c.get("officialUrl", ""))
            added = sync_new_meetings_from_crawl(data, c_target, scraped_mock)
            if added > 0:
                emit(f"  ✨ [直接追加] [{matched_c['id']}] {matched_c['name']}: {sub_item.get('name')[:40]} (+{added}回)")
                new_meetings_total += added

        # ピンポイント巡回会議体のクロール実行
        rule_url_index = build_url_rule_index(rules)
        for cid, (c_obj, reason, d_hint) in detected_councils_to_crawl.items():
            if stop_event and stop_event.is_set():
                break

            c_min = normalize_ministry_code(c_obj.get("ministry", "")) if c_obj.get("ministry") else ""
            target_url = c_obj.get("officialUrl")
            if not target_url:
                continue
            is_new_discovery = str(reason or "").startswith("NEW_COUNCIL_DISCOVERY")
            added = 0
            if (c_min and is_ministry_waf_blocked(c_min)) or is_host_waf_blocked(target_url):
                emit(f"\n⏭️ [WAF SKIP] [{cid}] {c_obj['name']}: WAF CHALLENGE BLOCKED 発生済みのためアクセスをスキップします。")
            else:
                emit(f"\n>>> ピンポイントクロール実行: [{cid}] {c_obj['name']} (契機: {reason})")

                prev_min = getattr(_thread_local, "current_ministry", None)
                _thread_local.current_ministry = c_min or None
                try:
                    html = fetch_url(target_url, timeout=12, ministry=c_min or None)
                    if not html:
                        emit(f"  [WARN] フェッチ失敗: {target_url}")
                    else:
                        c_target = dict(c_obj)
                        c_target.setdefault("url", c_obj.get("officialUrl", ""))
                        c_target["existing_meeting_urls"] = _build_known_meeting_urls(
                            data.get("meetings", []), council_id=cid
                        ).get(cid, set())

                        rule_item = get_rule_for_target(rules, c_target, rule_url_index)
                        scraped_item = execute_rule_retrieval(c_target, html, rule_item, use_llm=False, recheck_recent=1)
                        if scraped_item:
                            daily_crawled_cids.add(cid)
                            update_crawl_status(data, cid, scraped_item)
                            added = sync_new_meetings_from_crawl(data, c_target, scraped_item)
                            if added > 0:
                                emit(f"  ✨ [ピンポイント追加] [{cid}] {c_obj['name']}: +{added} 開催回")
                                new_meetings_total += added
                finally:
                    _thread_local.current_ministry = prev_min

            if is_new_discovery and added == 0 and not any(m.get("councilId") == cid for m in data.get("meetings", [])):
                data["councils"] = [c for c in (data.get("councils") or []) if c.get("id") != cid]
                if isinstance(data.get("scrapingRules"), dict):
                    data["scrapingRules"].pop(cid, None)
                if isinstance(data.get("crawlStatus"), dict):
                    data["crawlStatus"].pop(cid, None)
                daily_crawled_cids.discard(cid)
                emit(f"  ⏭️ [Daily未マッチ候補見送り (開催回0件)] [{cid}] {c_obj['name']}")

        # 重複排除 & 保存
        deduplicate_data_materials(data)
        now_str = datetime.now().strftime("%Y/%m/%d %H:%M")
        data["lastCrawlTime"] = now_str
        # Drop 133: 今回走査した省庁の最終走査日時を記録
        for min_code in target_mins:
            ministry_last_crawl[min_code] = now_str
        crawler_cfg["ministryLastCrawlTime"] = ministry_last_crawl
        # Drop 149: 今回 Daily クロールで巡回・抽出した会議体ごとの最新クロール日時を上書き記録
        for d_cid in daily_crawled_cids:
            daily_council_last_crawl[d_cid] = now_str
        crawler_cfg["dailyCouncilLastCrawlTime"] = daily_council_last_crawl
        if daily_crawled_cids:
            emit(f"[Daily対象記録] 今回巡回・更新した会議体 {len(daily_crawled_cids)} 件の最新クロール日時を記録しました。")
        save_success = save_data_json_with_backup(data)

        # Drop 71 / Drop 150: 新規・資料追記更新された配付資料のローカル自動保存 (PMM 連動)
        if not skip_download:
            target_pmm_ids = list(dict.fromkeys(
                m["id"] for m in data.get("meetings", [])
                if m.get("id") and (
                    m.get("isNewlyDiscovered")
                    or (m.get("lastUpdatedFromCrawl") and str(m.get("lastUpdatedFromCrawl")) >= run_start_ts)
                )
            ))
            if new_meetings_total > 0 or target_pmm_ids:
                try:
                    emit(f"[PMM] 新規・更新された開催回（{len(target_pmm_ids)}件）の配付資料をローカル (local_docs/) へ自動保存中...")
                    from admin.pmm.downloader import download_materials
                    if target_pmm_ids:
                        dl_stats = download_materials(meeting_ids=target_pmm_ids)
                        emit(f"[PMM] ローカル保存完了: {dl_stats.get('downloaded', 0)} 件取得, {dl_stats.get('skipped', 0)} 件既存, {dl_stats.get('failed', 0)} 件失敗")
                except Exception as e_pmm:
                    emit(f"[PMM WARN] ローカル自動保存中に軽微な警告が発生しました: {e_pmm}")

        emit("\n" + "=" * 65)
        emit(f" [Drop 68 検知完了] 新規追加開催回: {new_meetings_total} 件")
        emit(f" SQLite マスターDB および 2系統JSON 保存: {'成功' if save_success else '失敗'}")
        emit("=" * 65)

        return {"new_meetings": new_meetings_total, "log_file": log_filepath}
    finally:
        save_http_conditional_cache()
        unregister_crawler_logfile(log_f)
        unregister_crawler_logfile(latest_f)
        if log_f:
            try: log_f.close()
            except OSError: pass
        if latest_f:
            try: latest_f.close()
            except OSError: pass


def main():
    import traceback
    
    parser = argparse.ArgumentParser(description="政策会議ウォッチ (PM-HUB) クローラー [Drop 17 / Drop 68 / Drop 149]")
    parser.add_argument("--workers", type=int, default=4, help="並行ワーカー数（デフォルト: 4。1で直列実行）")
    parser.add_argument("--recent-years", default="2", help="最終開催日の年数絞り込み（デフォルト: 2 [Weekly]。0 で2年超休眠のみ [Monthly]、all で全期間全件）")
    parser.add_argument("--recheck-recent", type=int, default=1, help="再検査する直近開催回数（デフォルト: 1。0 で完全ゼロ化）")
    parser.add_argument("--full-check", action="store_true", help="すべての登録済み開催回を再検査する")
    parser.add_argument("--include-closed", action="store_true", help="法改正等で廃止された会議体も含めて巡回する")
    parser.add_argument("--resume", action="store_true", help="中断されたクロールを続きから再開する")
    parser.add_argument("--ministry", type=str, default=None, help="巡回対象の省庁コード（例: FSA, MOF, METI）")
    parser.add_argument("--from-ministry-news", "--from-news", dest="from_ministry_news", action="store_true", help="各府省庁トップページおよび新着情報一覧から最近開催された会議を検知し、開催回情報を取得する [Drop 68]")
    parser.add_argument("--skip-download", action="store_true", help="クロール完了時の配付資料ローカル自動保存 (PMM) をスキップする [Drop 71]")
    parser.add_argument("--new-only", action="store_true", help="新着（isNewlyDiscovered: true）の会議体のみを対象にクロール")
    parser.add_argument("--exclude-daily", action="store_true", help="直近のDailyクロール対象会議体を除外する [Drop 149]")
    parser.add_argument("--include-daily", action="store_true", help="Dailyクロール対象会議体の除外を無効化して含める [Drop 149]")
    parser.add_argument("--exclude-weekly", action="store_true", help="Weeklyクロール対象会議体（直近2年以内開催・新規0件）を除外する [Drop 149]")
    parser.add_argument("--include-weekly", action="store_true", help="Weeklyクロール対象会議体の除外を無効化して含める [Drop 149]")
    parser.add_argument("--daily-window-days", type=int, default=7, help="Dailyクロール対象とみなす直近日数（デフォルト: 7日） [Drop 149]")
    parser.add_argument("--llm", action="store_true", help="LLMフォールバックモードを強制ON")
    parser.add_argument("--no-llm", action="store_true", help="LLMフォールバックモードをOFF")
    args = parser.parse_args()

    cli_stop_event = threading.Event()
    
    try:
        if args.from_ministry_news:
            run_ministry_news_discovery(
                stop_event=cli_stop_event,
                ministry=args.ministry,
                skip_download=args.skip_download
            )
        else:
            enable_llm = True if args.llm else (False if args.no_llm else None)
            exclude_daily = False if args.include_daily else (True if args.exclude_daily else None)
            exclude_weekly = False if args.include_weekly else (True if args.exclude_weekly else None)
            run_meeting_crawler(
                stop_event=cli_stop_event,
                workers=args.workers,
                recent_years=args.recent_years,
                recheck_recent=args.recheck_recent,
                full_check=args.full_check,
                include_closed=args.include_closed,
                resume=args.resume,
                ministry=args.ministry,
                skip_download=args.skip_download,
                new_only=args.new_only,
                enable_llm=enable_llm,
                exclude_daily=exclude_daily,
                exclude_weekly=exclude_weekly,
                daily_window_days=args.daily_window_days,
            )
    except KeyboardInterrupt:
        print("\n\n[INFO] キーボード割り込み (Ctrl+C) を検知しました。停止シグナルを発行します...")
        cli_stop_event.set()
    except Exception as e:
        print(f"\n\n[FATAL CRASH] クローラー実行中に未処理の例外が発生しました: {e}", file=sys.stderr)
        traceback.print_exc()
        try:
            with open("admin/logs/crawler_crash.log", "a", encoding="utf-8") as cf:
                cf.write(f"[{datetime.now()}] FATAL CRASH: {e}\n")
                traceback.print_exc(file=cf)
        except OSError:
            pass
        sys.exit(1)

if __name__ == "__main__":
    main()
