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
        _OTHER_MINISTRY_DOMAINS_MAP,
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
        LOGS_DIR,
        HTTP_CONDITIONAL_CACHE_PATH,
        _FALLBACK_HOST_RATE_LIMITS,
        _FALLBACK_HOST_MAX_COUNCILS_PER_RUN,
        _FALLBACK_HOST_MAX_SUBPAGES_PER_COUNCIL,
        HOST_RATE_LIMITS,
        HOST_MAX_COUNCILS_PER_RUN,
        HOST_MAX_SUBPAGES_PER_COUNCIL,
        _RATE_LIMIT_LOCK,
        _LAST_REQUEST_TIME_BY_HOST,
        _DEFAULT_HOST_INTERVAL,
        _MIN_HOST_INTERVAL,
        _SSL_CONTEXT,
        _SSL_FALLBACK_CONTEXT,
        _thread_local,
        _ACTIVE_LOG_HANDLES,
        _LOG_HANDLE_LOCK,
        _waf_blocked_ministries,
        _waf_blocked_hosts,
        _waf_host_consecutive_failures,
        WAF_HOST_BLOCK_THRESHOLD,
        _WAF_BLOCK_LOCK,
        _WARP_ARCHIVE_HOSTS,
        _RUN_HTML_CACHE,
        _RUN_HTML_CACHE_MAX_SIZE,
        _RUN_HTML_CACHE_LOCK,
        _HTTP_CONDITIONAL_CACHE,
        _HTTP_CONDITIONAL_CACHE_MAX_SIZE,
        _HTTP_CONDITIONAL_CACHE_LOCK,
        _HOST_COOKIE_JARS,
        _HOST_COOKIE_LOCK,
        _resolve_crawler_attr,
        set_default_host_interval,
        init_crawler_logfile,
        register_crawler_logfile,
        unregister_crawler_logfile,
        safe_emit_log,
        _get_host_interval,
        _get_host_subpage_budget,
        apply_host_rotation_budget,
        _rate_limit_host,
        _get_ssl_context,
        _get_ssl_fallback_context,
        is_waf_challenge,
        is_s3_or_cdn_not_found,
        is_warp_archive_url,
        _normalize_cache_url,
        _get_host_cookie_jar,
        _store_run_html_cache,
        _extract_valid_conditional_headers,
        reset_fetch_caches,
        load_http_conditional_cache,
        save_http_conditional_cache,
        _normalize_waf_host,
        reset_waf_blocked_ministries,
        is_host_waf_blocked,
        record_host_waf_challenge,
        clear_host_waf_failures,
        get_waf_blocked_hosts,
        _resolve_ministry_for_fetch,
        mark_ministry_waf_blocked,
        is_ministry_waf_blocked,
        get_waf_blocked_ministries,
        _fetch_with_curl,
        fetch_url,
        INVALID_DATE_PREFIXES,
        ORGANIZATION_DOC_KEYWORDS,
        EXCLUDE_MATERIAL_NAMES,
        ROUND_OR_DATE_TEXT_PATTERN,
        DEFAULT_SUBPAGE_URL_REGEX,
        is_intermediate_html_material,
        parse_materials_from_html,
        _sort_subpage_urls_by_recency,
        _normalize_url_for_comparison,
        _filter_incremental_subpages,
        _build_known_meeting_urls,
        _compile_subpage_pattern,
        _passes_rule_url_filters,
        _is_other_digital_council_url,
        extract_actual_subpage_links,
        _prioritize_meeting_date,
        _extract_meetings_from_parent_table,
        _extract_meetings_from_parent_sections,
        clean_html_for_dates,
        validate_and_normalize_date,
        extract_clean_dates_from_html,
        calculate_past_year_count,
        discover_subpage_links,
        extract_session_numbers,
        extract_years,
        _build_new_meeting,
        extract_title_stem,
        is_pure_session_or_date_title,
        is_title_inconsistent_with_council,
        sync_new_meetings_from_crawl,
        update_crawl_status,
        deduplicate_data_materials,
        get_unconfirmed_meetings_count,
        determine_crawl_result,
        resolve_news_portal_urls,
        extract_news_date_with_year,
        extract_news_items_from_html,
        match_council_from_news_item,
        _process_unmatched_news_items,
    )
except ImportError:
    from crawler_modules import (
        interleave_by_host_and_ministry,
        interleave_by_ministry,
        get_council_host,
        extract_host,
        _extract_council_host,
        _build_other_ministry_domains_map,
        _OTHER_MINISTRY_DOMAINS_MAP,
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
        LOGS_DIR,
        HTTP_CONDITIONAL_CACHE_PATH,
        _FALLBACK_HOST_RATE_LIMITS,
        _FALLBACK_HOST_MAX_COUNCILS_PER_RUN,
        _FALLBACK_HOST_MAX_SUBPAGES_PER_COUNCIL,
        HOST_RATE_LIMITS,
        HOST_MAX_COUNCILS_PER_RUN,
        HOST_MAX_SUBPAGES_PER_COUNCIL,
        _RATE_LIMIT_LOCK,
        _LAST_REQUEST_TIME_BY_HOST,
        _DEFAULT_HOST_INTERVAL,
        _MIN_HOST_INTERVAL,
        _SSL_CONTEXT,
        _SSL_FALLBACK_CONTEXT,
        _thread_local,
        _ACTIVE_LOG_HANDLES,
        _LOG_HANDLE_LOCK,
        _waf_blocked_ministries,
        _waf_blocked_hosts,
        _waf_host_consecutive_failures,
        WAF_HOST_BLOCK_THRESHOLD,
        _WAF_BLOCK_LOCK,
        _WARP_ARCHIVE_HOSTS,
        _RUN_HTML_CACHE,
        _RUN_HTML_CACHE_MAX_SIZE,
        _RUN_HTML_CACHE_LOCK,
        _HTTP_CONDITIONAL_CACHE,
        _HTTP_CONDITIONAL_CACHE_MAX_SIZE,
        _HTTP_CONDITIONAL_CACHE_LOCK,
        _HOST_COOKIE_JARS,
        _HOST_COOKIE_LOCK,
        _resolve_crawler_attr,
        set_default_host_interval,
        init_crawler_logfile,
        register_crawler_logfile,
        unregister_crawler_logfile,
        safe_emit_log,
        _get_host_interval,
        _get_host_subpage_budget,
        apply_host_rotation_budget,
        _rate_limit_host,
        _get_ssl_context,
        _get_ssl_fallback_context,
        is_waf_challenge,
        is_s3_or_cdn_not_found,
        is_warp_archive_url,
        _normalize_cache_url,
        _get_host_cookie_jar,
        _store_run_html_cache,
        _extract_valid_conditional_headers,
        reset_fetch_caches,
        load_http_conditional_cache,
        save_http_conditional_cache,
        _normalize_waf_host,
        reset_waf_blocked_ministries,
        is_host_waf_blocked,
        record_host_waf_challenge,
        clear_host_waf_failures,
        get_waf_blocked_hosts,
        _resolve_ministry_for_fetch,
        mark_ministry_waf_blocked,
        is_ministry_waf_blocked,
        get_waf_blocked_ministries,
        _fetch_with_curl,
        fetch_url,
        INVALID_DATE_PREFIXES,
        ORGANIZATION_DOC_KEYWORDS,
        EXCLUDE_MATERIAL_NAMES,
        ROUND_OR_DATE_TEXT_PATTERN,
        DEFAULT_SUBPAGE_URL_REGEX,
        is_intermediate_html_material,
        parse_materials_from_html,
        _sort_subpage_urls_by_recency,
        _normalize_url_for_comparison,
        _filter_incremental_subpages,
        _build_known_meeting_urls,
        _compile_subpage_pattern,
        _passes_rule_url_filters,
        _is_other_digital_council_url,
        extract_actual_subpage_links,
        _prioritize_meeting_date,
        _extract_meetings_from_parent_table,
        _extract_meetings_from_parent_sections,
        clean_html_for_dates,
        validate_and_normalize_date,
        extract_clean_dates_from_html,
        calculate_past_year_count,
        discover_subpage_links,
        extract_session_numbers,
        extract_years,
        _build_new_meeting,
        extract_title_stem,
        is_pure_session_or_date_title,
        is_title_inconsistent_with_council,
        sync_new_meetings_from_crawl,
        update_crawl_status,
        deduplicate_data_materials,
        get_unconfirmed_meetings_count,
        determine_crawl_result,
        resolve_news_portal_urls,
        extract_news_date_with_year,
        extract_news_items_from_html,
        match_council_from_news_item,
        _process_unmatched_news_items,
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


MINISTRY_NEWS_PORTALS = {}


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
            set_default_host_interval(_DEFAULT_HOST_INTERVAL)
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


load_ministry_and_host_configs_from_db()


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
