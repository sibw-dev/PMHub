#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
政策会議ウォッチ (PM-HUB) - 審議会・会議体ディスカバリーエンジン (Council Discovery Engine)
省庁の審議会等一覧ページURL (councilsUrls) や新着ポータル (MINISTRY_NEWS_PORTALS) を巡回し、
そこに含まれるすべての会議体（本体、部会、分科会、検討会等）の個別のトップページURLを特定し、
独立した会議体レコードとして自動検出・登録する。
"""

import sys
import os
import json
import re
import urllib.parse
from datetime import datetime
from typing import Optional
from bs4 import BeautifulSoup
import concurrent.futures

from utils import (
    setup_win32_utf8, load_rejected_councils, load_data_json, normalize_url_for_matching,
)
setup_win32_utf8()

# -------------------------------------------------------------
# Drop 116 / R-7: モジュール分割（ディスカバリー責務分離 & ファサード互換保証）
# -------------------------------------------------------------
from discovery_modules import (
    normalize_ministry_code,
    infer_council_category,
    clean_council_name,
    get_core_council_name,
    extract_council_name_from_news_title,
    generate_council_slug_id,
    MINISTRY_CODE_NORMALIZATION,
    NOISE_PERSON_ROLES,
    NOISE_ACTION_PATTERNS,
    NOISE_INTERNATIONAL_AND_ORGS,
    NOISE_INTERNATIONAL_REGEX,
    NOISE_PORTAL_EXACT,
    PRESS_RELEASE_EXCLUSIVE_PATTERNS,
    PRESS_RELEASE_EXCLUSIVE_REGEX,
    is_single_press_or_notice_url,
    is_individual_meeting_subpage_url,
    is_non_council_noise,
    normalize_url,
    get_url_clean_key,
    get_max_seq,
    is_already_registered_or_rejected,
    fetch_page_and_final_url,
    resolve_parent_url_from_press_release,
    SUB_COUNCIL_KEYWORDS,
    is_suffix_duplicate_candidate,
    build_discovery_indexes,
    validate_and_resolve_news_candidate,
    allocate_council_record,
    persist_discovered_councils_and_sync,
)


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BASE_DIR)
DATA_JSON_PATH = os.path.join(PROJECT_ROOT, "docs", "data.json")
ADMIN_DATA_PATH = os.path.join(BASE_DIR, "admin_data.json")


def load_keywords():
    """docs/data.json または admin/admin_data.json からディスカバリーキーワード設定を読み込む"""
    if os.path.exists(ADMIN_DATA_PATH):
        try:
            with open(ADMIN_DATA_PATH, "r", encoding="utf-8") as f:
                kws = json.load(f).get("discoveryKeywords")
                if kws and isinstance(kws, dict):
                    return kws
        except Exception:
            pass
    data = load_data_json(DATA_JSON_PATH)
    if data and isinstance(data.get("discoveryKeywords"), dict) and data["discoveryKeywords"]:
        return data["discoveryKeywords"]
    return {
        "commonKeywords": ["審議会", "検討会", "委員会", "部会", "分科会", "懇談会", "ワーキンググループ", "ワーキング・グループ", "スタディグループ", "スタディ・グループ", "WG", "SG", "審査会", "研究会", "プロジェクトチーム", "タスクフォース", "有識者会議", "本部", "推進会議", "円卓会議", "会議"],
        "commonExcludeKeywords": ["過去", "名簿", "委員名簿", "議事録", "議事要旨", "資料一覧", "配付資料", "法令", "設置根拠", "傍聴", "更新履歴", "PDF", "Excel", "プライバシーポリシー"],
        "ministryAddKeywords": {},
        "ministryExcludeKeywords": {},
    }


def parse_data_json():
    """docs/data.json および admin/admin_data.json から MINISTRIES, COUNCILS, CATEGORIES, SCRAPING_RULES のデータを抽出する"""
    data = load_data_json(DATA_JSON_PATH)
    if not data:
        print(f"[ERROR] {DATA_JSON_PATH} の読み込みに失敗しました。", file=sys.stderr)
        return {}, [], {}, {}

    ministries = data.get("ministries", {})
    councils = data.get("councils", [])
    categories = data.get("categories", {})
    scraping_rules = data.get("scrapingRules", {})
    if not scraping_rules and os.path.exists(ADMIN_DATA_PATH):
        try:
            with open(ADMIN_DATA_PATH, "r", encoding="utf-8") as f:
                scraping_rules = json.load(f).get("scrapingRules", {})
        except Exception:
            pass
    return ministries, councils, categories, scraping_rules


def infer_scraping_rule_for_council(official_url: str, html: Optional[str] = None) -> dict:
    """
    会議体URLおよび（利用可能な場合は）HTML DOM 構造から最適なスクレイピングルールを自動推定する (Drop 152)。
    """
    u = (official_url or "").lower()
    if "mhlw.go.jp/stf/" in u:
        tpl = "tpl-mhlw-stf-subpage"
    elif "mof.go.jp" in u and "/proceedings" in u:
        tpl = "tpl-mof-proceedings-subpage"
    elif "digital.go.jp/councils/" in u or "cfa.go.jp/councils/" in u:
        tpl = "tpl-councils-uuid-subpage"
    elif "fsc.go.jp" in u:
        tpl = "tpl-fsc-kai-subpage"
    elif "nra.go.jp" in u:
        tpl = "tpl-nra-detail-subpage"
    elif "soumu.go.jp" in u:
        tpl = "tpl-mic-soumu-singi"
    else:
        tpl = "tpl-ministry-hybrid-kaisai"
        if html:
            try:
                soup = BeautifulSoup(html, "html.parser")
                table_pdf_rows = 0
                for tr in soup.find_all("tr"):
                    tr_txt = tr.get_text(" ", strip=True)
                    if re.search(r'第\s*\d+\s*回', tr_txt) and tr.find("a", href=re.compile(r'\.pdf(?:$|\?|#)', re.I)):
                        table_pdf_rows += 1
                subpage_links = sum(
                    1 for a in soup.find_all("a", href=True)
                    if re.search(r'(?:dai\d+|\d+kai|newpage_\d+|\d{2,3}/index\.html)', a["href"], re.I)
                )
                if table_pdf_rows >= 2 and subpage_links < table_pdf_rows:
                    tpl = "tpl-parent-table-direct"
                elif subpage_links >= 2:
                    tpl = "tpl-general-round-subpage"
            except Exception:
                pass
    return {"template": tpl, "manualLock": True}


def _run_llm_digest_discovery(
    emit, all_raw_news_items, existing_councils, categories_def,
    url_to_slug_map, existing_urls, existing_names, existing_core_names, councils_by_min,
    rejected_ids, rejected_names, rejected_urls, rejected_core_names, rejected_clean_keys,
    all_portal_urls, seen_in_this_run, seen_urls_in_this_run,
    discovered_list, category_counts, rule_cand_by_key, rule_cand_by_url,
    used_council_ids, next_seq, now_ts_slash, crawler_config, mock_llm_responder,
):
    """Drop 81: 決定論的1ファイル新着ダイジェスト生成および単一リクエスト LLM 判定を実行して候補を統合する。"""
    try:
        from llm.digest import build_discovery_digest
        from llm.client import LLMClient
        from llm.discovery_judge import judge_discovery_digest

        digest_doc = build_discovery_digest(
            raw_items=all_raw_news_items,
            existing_councils=existing_councils,
            rejected_ids=rejected_ids,
            rejected_names=rejected_names,
            rejected_urls=rejected_urls,
            rejected_clean_keys=rejected_clean_keys,
            save_file=True,
        )
        d_stats = digest_doc.get("stats", {})
        emit(
            f"\n[Digest] 省庁新着ダイジェスト生成完了: 原データ {d_stats.get('raw_count', 0)} 件 -> "
            f"候補 {d_stats.get('candidate_count', 0)} 件 (hash={digest_doc.get('digest_hash', '')[:12]})"
        )

        llm_enabled = bool(
            crawler_config.get("discovery_llm_mode", crawler_config.get("llm_mode", False))
        ) or (mock_llm_responder is not None)

        if not (llm_enabled and digest_doc.get("items")):
            return next_seq

        emit("[LLM-Assist] ダイジェスト1ファイル一括LLM判定を実行中...")
        llm_client = LLMClient(
            schedule_tier=crawler_config.get("schedule_tier", "daily"),
            budget_config=crawler_config.get("llm_budget"),
            mock_responder=mock_llm_responder,
        )
        judge_res = judge_discovery_digest(
            digest_doc=digest_doc,
            llm_client=llm_client,
            min_confidence=0.80,
        )
        j_stats = judge_res.get("stats", {})
        emit(
            f"[LLM-Assist] 判定完了 (status={judge_res.get('status')}): "
            f"API呼出 {j_stats.get('llm_calls', 0)} 回 (キャッシュ {j_stats.get('cache_hits', 0)} 回), "
            f"新規会議体候補 {j_stats.get('accepted_count', 0)} 件"
        )

        for llm_cand in judge_res.get("candidates", []):
            min_code = normalize_ministry_code(llm_cand.get("ministry", ""))
            cand_name = llm_cand.get("name", "").strip()
            orig_item_url = llm_cand.get("url", "").strip()
            raw_title = llm_cand.get("raw_title", "")
            if not min_code or not cand_name or not orig_item_url:
                continue

            key_pair = (min_code, get_core_council_name(cand_name))
            norm_orig = normalize_url(orig_item_url)
            matched_rule_cand = rule_cand_by_key.get(key_pair) or rule_cand_by_url.get(norm_orig)
            if matched_rule_cand is not None:
                matched_rule_cand["discoverySource"] = "both"
                continue

            if key_pair in seen_in_this_run:
                continue

            if is_already_registered_or_rejected(
                cand_name, orig_item_url, min_code,
                existing_names, existing_urls, existing_core_names, councils_by_min,
                rejected_names, rejected_urls, rejected_core_names, rejected_clean_keys,
            ):
                continue

            resolved = validate_and_resolve_news_candidate(
                cand_name, orig_item_url, min_code,
                existing_names=existing_names,
                existing_urls=existing_urls,
                existing_core_names=existing_core_names,
                councils_by_min=councils_by_min,
                rejected_names=rejected_names,
                rejected_urls=rejected_urls,
                rejected_core_names=rejected_core_names,
                rejected_clean_keys=rejected_clean_keys,
                all_portal_urls=all_portal_urls,
                seen_urls_in_this_run=seen_urls_in_this_run,
                discovered_list=discovered_list,
            )
            if not resolved:
                continue
            resolved_url, norm_resolved = resolved

            seen_in_this_run.add(key_pair)
            seen_urls_in_this_run.add(norm_resolved)

            category, is_def_cat = infer_council_category(f"{cand_name} {raw_title}", categories_def)
            if is_def_cat and llm_cand.get("category") in categories_def:
                category = llm_cand["category"]
            category_counts[category] = category_counts.get(category, 0) + 1

            council_item, next_seq, is_inherited = allocate_council_record(
                min_code, cand_name, category, resolved_url,
                url_to_slug_map, used_council_ids, next_seq,
                discovery_source="llm", discovered_at=now_ts_slash,
            )
            discovered_list.append(council_item)
            cat_label = categories_def.get(category, category)
            action_label = "LLMスラグID継承" if is_inherited else "LLM新規会議体検出"
            emit(f"      🤖 [{action_label}] [{cat_label}] {council_item['id']}: {cand_name} -> {resolved_url}", {
                "type": "council_discovered",
                "council": council_item,
            })
    except Exception as e:
        emit(f"[WARN] ダイジェスト生成・LLM判定中に警告が発生しました: {e}")

    return next_seq


def _discover_from_ministry_news(
    emit, target_ministry, ministries, existing_councils,
    categories_def, url_to_slug_map, existing_urls, existing_names,
    rejected_names, rejected_urls, rejected_clean_keys, common_keywords, next_seq,
    used_council_ids, all_portal_urls=None, rejected_ids=None,
    crawler_config=None, mock_llm_responder=None,
):
    if all_portal_urls is None:
        all_portal_urls = set()
    if rejected_ids is None:
        rejected_ids = set()
    if crawler_config is None:
        crawler_config = {}
    from crawler import (
        MINISTRY_NEWS_PORTALS, load_ministry_and_host_configs_from_db,
        resolve_news_portal_urls, extract_news_items_from_html, fetch_url,
        reset_waf_blocked_ministries, is_ministry_waf_blocked,
    )

    reset_waf_blocked_ministries()
    load_ministry_and_host_configs_from_db(data={"ministries": ministries, "crawlerConfig": crawler_config})
    portals_by_min = {
        normalize_ministry_code(k): (v.get("newsPortals") or MINISTRY_NEWS_PORTALS.get(normalize_ministry_code(k), []))
        for k, v in (ministries or {}).items()
        if isinstance(v, dict) and (v.get("newsPortals") or MINISTRY_NEWS_PORTALS.get(normalize_ministry_code(k)))
    }
    if not portals_by_min:
        portals_by_min = {normalize_ministry_code(k): v for k, v in MINISTRY_NEWS_PORTALS.items()}

    target_mins = [normalize_ministry_code(target_ministry)] if target_ministry else list(dict.fromkeys(portals_by_min.keys()))
    total_ministries = len(target_mins)
    emit(f"走査対象府省庁: {', '.join(target_mins)} (計 {total_ministries} 省庁)")

    councils_by_min = {}
    existing_core_names = set()
    for c in existing_councils:
        councils_by_min.setdefault(c.get("ministry", ""), []).append(c)
        if c.get("name"):
            core_k = get_core_council_name(c.get("name"))
            if core_k:
                existing_core_names.add(core_k)

    rejected_core_names = {get_core_council_name(rn) for rn in rejected_names if get_core_council_name(rn)}
    search_kws = common_keywords + ["会議", "有識者会議", "タスクフォース", "プロジェクトチーム", "協議会"]
    discovered_list = []
    seen_in_this_run = set()
    seen_urls_in_this_run = set()
    category_counts = {}
    all_raw_news_items = []
    rule_cand_by_key = {}
    rule_cand_by_url = {}
    now_ts_slash = datetime.now().strftime("%Y/%m/%d %H:%M")

    for current_min_idx, min_code in enumerate(target_mins, start=1):
        portal_defs = portals_by_min.get(min_code, [])
        if not portal_defs:
            continue

        min_name = ministries.get(min_code, {}).get("name", min_code)
        pct = int((current_min_idx / max(total_ministries, 1)) * 90)
        emit(f"\n[{current_min_idx}/{total_ministries}] {min_name} ({min_code}) 新着・報道発表ポータルを走査中...", {
            "type": "ministry_start",
            "progress": pct,
            "current": current_min_idx,
            "total": total_ministries,
            "ministry": min_code,
            "ministryName": min_name,
        })

        found_in_min = 0
        for pdef in portal_defs:
            if is_ministry_waf_blocked(min_code):
                emit(f"  ⏭️ [WAF SKIP] 省庁 {min_code} は WAF CHALLENGE BLOCKED により以降の新着ポータル走査をスキップします。")
                break
            for rurl in resolve_news_portal_urls(pdef):
                if is_ministry_waf_blocked(min_code):
                    break
                html = fetch_url(rurl, timeout=12, ministry=min_code)
                if not html:
                    continue
                for item in extract_news_items_from_html(html, rurl, min_code, pdef.get("type")):
                    raw_title = item.get("title", "")
                    orig_item_url = item.get("url", "")
                    all_raw_news_items.append({
                        "title": raw_title,
                        "url": orig_item_url,
                        "date": item.get("date", ""),
                        "ministry": min_code,
                    })
                    cand_name = extract_council_name_from_news_title(raw_title, search_kws)
                    if not cand_name or len(cand_name) < 4:
                        continue
                    if is_non_council_noise(cand_name, raw_title, orig_item_url):
                        continue
                    if is_already_registered_or_rejected(
                        cand_name, orig_item_url, min_code,
                        existing_names, existing_urls, existing_core_names, councils_by_min,
                        rejected_names, rejected_urls, rejected_core_names, rejected_clean_keys,
                    ):
                        continue

                    key_pair = (min_code, get_core_council_name(cand_name))
                    if key_pair in seen_in_this_run:
                        continue
                    seen_in_this_run.add(key_pair)

                    resolved = validate_and_resolve_news_candidate(
                        cand_name, orig_item_url, min_code,
                        existing_names=existing_names,
                        existing_urls=existing_urls,
                        existing_core_names=existing_core_names,
                        councils_by_min=councils_by_min,
                        rejected_names=rejected_names,
                        rejected_urls=rejected_urls,
                        rejected_core_names=rejected_core_names,
                        rejected_clean_keys=rejected_clean_keys,
                        all_portal_urls=all_portal_urls,
                        seen_urls_in_this_run=seen_urls_in_this_run,
                        discovered_list=discovered_list,
                    )
                    if not resolved:
                        continue
                    resolved_url, norm_resolved = resolved
                    seen_urls_in_this_run.add(norm_resolved)

                    category, _ = infer_council_category(f"{cand_name} {raw_title}", categories_def)
                    category_counts[category] = category_counts.get(category, 0) + 1

                    council_item, next_seq, is_inherited = allocate_council_record(
                        min_code, cand_name, category, resolved_url,
                        url_to_slug_map, used_council_ids, next_seq,
                        discovery_source="rule", discovered_at=now_ts_slash,
                    )
                    discovered_list.append(council_item)
                    rule_cand_by_key[key_pair] = council_item
                    rule_cand_by_url[norm_resolved] = council_item
                    rule_cand_by_url[normalize_url(orig_item_url)] = council_item
                    found_in_min += 1
                    cat_label = categories_def.get(category, category)
                    action_label = "既存スラグID継承" if is_inherited else "新規会議体検出"
                    emit(f"      ✨ [{action_label}] [{cat_label}] {council_item['id']}: {cand_name} -> {resolved_url}", {
                        "type": "council_discovered",
                        "council": council_item,
                    })

        emit(f"   -> 検出数: {found_in_min} 件")

    _run_llm_digest_discovery(
        emit, all_raw_news_items, existing_councils, categories_def,
        url_to_slug_map, existing_urls, existing_names, existing_core_names, councils_by_min,
        rejected_ids, rejected_names, rejected_urls, rejected_core_names, rejected_clean_keys,
        all_portal_urls, seen_in_this_run, seen_urls_in_this_run,
        discovered_list, category_counts, rule_cand_by_key, rule_cand_by_url,
        used_council_ids, next_seq, now_ts_slash, crawler_config, mock_llm_responder,
    )
    return discovered_list, category_counts


def _discover_normal_for_single_ministry(
    min_code, min_info, add_kw, exc_kw, common_keywords,
    categories_def, url_to_slug_map, existing_urls, existing_names, existing_core_names, councils_by_min,
    rejected_names, rejected_urls, rejected_core_names, rejected_clean_keys,
    resolved_url_cache,
):
    """1省庁分の通常審議会一覧巡回タスク (並列ワーカー対応・同一省庁内は直列かつディレイ遵守) (CR-190)"""
    councils_urls = min_info.get("councilsUrls", [])
    target_kw = common_keywords + add_kw
    discovered_in_min = []
    seen_in_min = set()

    for page_url in councils_urls:
        page_url = page_url.strip()
        if not page_url or not page_url.startswith("http") or "abolition_list.html" in page_url:
            continue

        html, final_page_url = fetch_page_and_final_url(page_url)
        if not html:
            continue

        soup = BeautifulSoup(html, "html.parser")
        done_nodes = set()
        if "cao.go.jp" in final_page_url or "council.html" in final_page_url:
            h2_done = soup.find(id="done01")
            if h2_done:
                done_nodes = set(h2_done.find_all_next())

        for a in soup.find_all("a", href=True):
            if done_nodes and a in done_nodes:
                continue

            href = a["href"].strip()
            if "abolition_list.html" in href:
                continue
            raw_text = a.get_text(separator=" ", strip=True)
            title_attr = a.get("title", "").strip()
            link_text = raw_text or title_attr

            if not link_text or len(link_text) < 3 or len(link_text) > 100:
                continue
            if href.startswith("#") or href.startswith("javascript:") or href.startswith("mailto:"):
                continue
            if not any(kw in link_text for kw in target_kw):
                continue
            if any(ex in link_text for ex in exc_kw):
                continue

            abs_url = urllib.parse.urljoin(final_page_url, href)
            if is_non_council_noise(link_text, "", abs_url) or is_single_press_or_notice_url(abs_url):
                continue

            is_meet_pat = bool(re.search(r'[(（]?第\s*[0-9０-９一-九]+\s*回[)）]?', link_text))
            cand_name = clean_council_name(link_text) if is_meet_pat else link_text.strip()
            if not cand_name or len(cand_name) < 4:
                continue
            if is_non_council_noise(cand_name, link_text, abs_url):
                continue
            if is_already_registered_or_rejected(
                cand_name, abs_url, min_code,
                existing_names, existing_urls, existing_core_names, councils_by_min,
                rejected_names, rejected_urls, rejected_core_names, rejected_clean_keys,
            ):
                continue

            core_k = get_core_council_name(cand_name)
            if core_k in seen_in_min:
                continue

            if abs_url in resolved_url_cache:
                final_council_url = resolved_url_cache[abs_url]
            else:
                _, final_council_url = fetch_page_and_final_url(abs_url)
                if not final_council_url:
                    final_council_url = abs_url
                resolved_url_cache[abs_url] = final_council_url

            if is_single_press_or_notice_url(final_council_url) or is_individual_meeting_subpage_url(final_council_url):
                continue
            if is_already_registered_or_rejected(
                cand_name, final_council_url, min_code,
                existing_names, existing_urls, existing_core_names, councils_by_min,
                rejected_names, rejected_urls, rejected_core_names, rejected_clean_keys,
            ):
                continue

            seen_in_min.add(core_k)
            category, is_default = infer_council_category(f"{cand_name} {link_text}", categories_def)
            discovered_in_min.append({
                "cand_name": cand_name,
                "link_text": link_text,
                "target_url_cand": final_council_url,
                "category": category,
                "is_default": is_default,
                "min_code": min_code,
            })

    return min_code, discovered_in_min


def _merge_normal_discovery_results(
    emit, ministries, results_by_min, categories_def,
    existing_urls, all_portal_urls, url_to_slug_map, used_council_ids, next_seq,
):
    """通常巡回の省庁別結果を統合し、重複排除・ID採番・カテゴリ統計を行う。"""
    discovered_list = []
    category_counts = {}
    unmatched_category_councils = []
    seen_urls_in_normal = set()

    for min_code, _min_info in sorted(ministries.items()):
        for item in results_by_min.get(min_code, []):
            cand_name = item["cand_name"]
            target_url_cand = item["target_url_cand"]
            category = item["category"]
            is_default = item["is_default"]

            norm_cand_url = normalize_url(target_url_cand)
            if (
                is_single_press_or_notice_url(target_url_cand)
                or is_individual_meeting_subpage_url(target_url_cand)
                or norm_cand_url in existing_urls
                or norm_cand_url in seen_urls_in_normal
                or norm_cand_url in all_portal_urls
            ):
                continue

            if is_suffix_duplicate_candidate(cand_name, min_code, discovered_list):
                continue

            seen_urls_in_normal.add(norm_cand_url)
            category_counts[category] = category_counts.get(category, 0) + 1

            council_item, next_seq, is_inherited = allocate_council_record(
                min_code, cand_name, category, target_url_cand,
                url_to_slug_map, used_council_ids, next_seq,
                discovery_source="rule",
            )
            if is_default:
                unmatched_category_councils.append({
                    "id": council_item["id"],
                    "name": cand_name,
                    "url": target_url_cand,
                    "ministry": min_code,
                    "appliedCategory": category,
                })

            discovered_list.append(council_item)
            cat_label = categories_def.get(category, category)
            action_label = "既存スラグID継承" if is_inherited else "新規会議体検出"
            emit(f"      ✨ [{action_label}] [{cat_label}] {council_item['id']}: {cand_name} -> {target_url_cand}", {
                "type": "council_discovered",
                "council": council_item,
            })

    return discovered_list, category_counts, unmatched_category_councils


def _emit_discovery_summary(emit, discovered_list, category_counts, categories_def, unmatched_category_councils):
    """ディスカバリー巡回完了時のサマリーレポートを出力する。"""
    emit("\n" + "=" * 70)
    emit(f"ディスカバリー巡回完了: 合計 {len(discovered_list)} 件の新規会議体レコードを作成しました。")
    emit("-" * 70)
    emit("【新規検出会議体のカテゴリー内訳】")
    if category_counts:
        for cat_id, cnt in sorted(category_counts.items(), key=lambda x: x[1], reverse=True):
            label = categories_def.get(cat_id, cat_id)
            emit(f"  - {label} ({cat_id}): {cnt} 件")
    else:
        emit("  - 新規検出なし")

    if unmatched_category_councils:
        emit("-" * 70)
        emit(f"⚠️ 【特定カテゴリーに該当せずデフォルト（COUNCIL/審議会）が適用された会議体: {len(unmatched_category_councils)}件】")
        for u in unmatched_category_councils:
            emit(f"  ・ [{u['ministry']}] {u['id']}: {u['name']} -> {u['url']}")
    elif discovered_list:
        emit("-" * 70)
        emit("  ✨ すべての新規会議体が特定の定義済みカテゴリーに分類されました。")
    emit("=" * 70)


def run_discovery(progress_callback=None, target_ministry=None, dry_run=False, mode="normal", mock_llm_responder=None, enable_llm=None, crawl_new=False):
    def emit(msg, data=None):
        print(msg)
        if progress_callback:
            try:
                progress_callback(msg, data)
            except Exception:
                pass

    emit("=" * 70)
    emit(f"【PM-HUB】省庁 審議会・会議体ディスカバリー巡回 開始 (モード: {'省庁新着検知' if mode == 'ministry_news' else '通常一覧巡回'})")
    if mode == "ministry_news":
        emit("（各府省庁トップページ・報道発表ポータルから新設された検討会・会議体を検知します）")
    else:
        emit("（審議会等ページにアクセスし、全会議体を個別の正規URLで独立検出します）")
    if target_ministry:
        emit(f"巡回対象省庁フィルター: {target_ministry.upper()}")
    if dry_run:
        emit("動作モード: DRY RUN（data.json への書き込みなし）")
    emit(f"実行時刻: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    emit("=" * 70)

    keywords_cfg = load_keywords()
    common_keywords = keywords_cfg.get("commonKeywords", [])
    common_excludes = keywords_cfg.get("commonExcludeKeywords", [])
    min_add_kw = keywords_cfg.get("ministryAddKeywords", {})
    min_exc_kw = keywords_cfg.get("ministryExcludeKeywords", {})

    ministries, existing_councils, categories_def, scraping_rules = parse_data_json()
    emit(f"登録済み省庁数: {len(ministries)} 組織, 既存会議体数: {len(existing_councils)} 件, カテゴリー定義数: {len(categories_def)} 種類\n")

    rejected_data = load_rejected_councils()
    idx = build_discovery_indexes(ministries, existing_councils, scraping_rules, rejected_data)
    emit(f"既存スラグID照合用URLインデックス: {len(idx['url_to_slug_map'])} 件を構築しました（スラグID自動継承）")
    emit(f"却下済み会議体除外リスト: {len(rejected_data)} 件をロードしました（巡回検出対象外として完全除外）")

    admin_data_cfg = load_data_json(ADMIN_DATA_PATH) or {}
    crawler_config = admin_data_cfg.get("crawlerConfig") or (load_data_json(DATA_JSON_PATH) or {}).get("crawlerConfig", {})
    if enable_llm is not None:
        crawler_config["discovery_llm_mode"] = bool(enable_llm)

    unmatched_category_councils = []
    if mode == "ministry_news":
        discovered_list, category_counts = _discover_from_ministry_news(
            emit, target_ministry, ministries, existing_councils,
            categories_def, idx["url_to_slug_map"], idx["existing_urls"], idx["existing_names"],
            idx["rejected_names"], idx["rejected_urls"], idx["rejected_clean_keys"],
            common_keywords, idx["next_seq"], idx["used_council_ids"],
            all_portal_urls=idx["all_portal_urls"], rejected_ids=idx["rejected_ids"],
            crawler_config=crawler_config, mock_llm_responder=mock_llm_responder,
        )
    else:
        tasks = [
            (min_code, min_info, min_add_kw.get(min_code, []), min_exc_kw.get(min_code, []) + common_excludes)
            for min_code, min_info in sorted(ministries.items())
            if (not target_ministry or min_code.upper() == target_ministry.upper())
            and min_info.get("hasCouncils", True)
            and min_info.get("councilsUrls")
        ]
        total_ministries = len(tasks)
        max_workers = min(6, len(tasks)) if tasks else 1
        emit(f"走査対象府省庁: {total_ministries} 省庁 (省庁間並列ワーカー + 事前フィルタ高速化)")
        emit(f"並列スレッド数: {max_workers} ワーカーで巡回開始...")

        resolved_url_cache = {}
        results_by_min = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_min = {
                executor.submit(
                    _discover_normal_for_single_ministry,
                    t[0], t[1], t[2], t[3], common_keywords,
                    categories_def, idx["url_to_slug_map"], idx["existing_urls"],
                    idx["existing_names"], idx["existing_core_names"], idx["councils_by_min"],
                    idx["rejected_names"], idx["rejected_urls"], idx["rejected_core_names"],
                    idx["rejected_clean_keys"], resolved_url_cache,
                ): t[0]
                for t in tasks
            }
            for completed_count, future in enumerate(concurrent.futures.as_completed(future_to_min), start=1):
                m_code = future_to_min[future]
                try:
                    m_code_ret, disc_items = future.result()
                    results_by_min[m_code_ret] = disc_items
                    m_name = ministries.get(m_code_ret, {}).get("name", m_code_ret)
                    pct = int((completed_count / max(total_ministries, 1)) * 90)
                    emit(f"   [{completed_count}/{total_ministries}] [{m_code_ret}] {m_name} 完了 (候補 {len(disc_items)} 件)", {
                        "type": "ministry_done",
                        "ministry": m_code_ret,
                        "progress": pct,
                    })
                except Exception as e:
                    emit(f"   [ERROR] [{m_code}] 巡回中にエラー発生: {e}")

        discovered_list, category_counts, unmatched_category_councils = _merge_normal_discovery_results(
            emit, ministries, results_by_min, categories_def,
            idx["existing_urls"], idx["all_portal_urls"],
            idx["url_to_slug_map"], idx["used_council_ids"], idx["next_seq"],
        )

    _emit_discovery_summary(emit, discovered_list, category_counts, categories_def, unmatched_category_councils)

    if dry_run:
        emit("\n[DRY RUN] dry-run モードのため、data.json への保存はスキップされました。")
        return discovered_list

    try:
        persist_discovered_councils_and_sync(
            DATA_JSON_PATH,
            discovered_list,
            rejected_ids=idx["rejected_ids"],
            rejected_urls=idx["rejected_urls"],
            rejected_clean_keys=idx["rejected_clean_keys"],
            rejected_names=idx["rejected_names"],
            all_portal_urls=idx["all_portal_urls"],
            infer_rule_fn=infer_scraping_rule_for_council,
            crawl_new=crawl_new,
        )
    except Exception as e:
        print(f"[ERROR] data.json の更新に失敗しました: {e}")
        import traceback
        traceback.print_exc()

    return discovered_list


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="PMHub 審議会・会議体ディスカバリーエンジン")
    parser.add_argument("--ministry", type=str, default=None, help="巡回対象の省庁コード（例: FSA, MOF, METI）")
    parser.add_argument("--dry-run", action="store_true", help="data.json を更新せず、検出結果の表示のみを行う")
    parser.add_argument("--mode", choices=["normal", "ministry_news"], default="normal", help="探索モード (normal: 審議会等一覧巡回, ministry_news: 省庁新着情報検知)")
    parser.add_argument("--from-ministry-news", dest="from_news", action="store_true", help="省庁新着情報・報道発表から新規会議体を検知")
    parser.add_argument("--llm", action="store_true", help="LLM判定モードを強制ON")
    parser.add_argument("--no-llm", action="store_true", help="LLM判定モードをOFF")
    parser.add_argument("--crawl-new", action="store_true", help="新規検出会議体の初回開催回・配付資料を連続取得する [Drop 152]")
    args = parser.parse_args()
    mode = "ministry_news" if args.from_news or args.mode == "ministry_news" else "normal"
    enable_llm = True if args.llm else (False if args.no_llm else None)
    run_discovery(target_ministry=args.ministry, dry_run=args.dry_run, mode=mode, enable_llm=enable_llm, crawl_new=args.crawl_new)
