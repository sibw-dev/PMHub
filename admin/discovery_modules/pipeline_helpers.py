# -*- coding: utf-8 -*-
"""
pipeline_helpers.py:
新規会議体ディスカバリーパイプラインの共通ヘルパー群 (R-7)
- SUB_COUNCIL_KEYWORDS / is_suffix_duplicate_candidate: 同一省庁内サフィックス重複判定 (Check 14)
- build_discovery_indexes: ポータルURL・スラグ継承マップ・却下/既存セットの一括構築
- validate_and_resolve_news_candidate: 新着ニュース候補の親URL逆引きと重複・単発URL遮断 (Drop 107)
- allocate_council_record: 既存スラグID継承・新規ID採番・会議体辞書生成
- persist_discovered_councils_and_sync: data.json保存・scrapingRules連動・SQLite差分同期・初回クロール
"""

import json
import re
import sqlite3
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from utils import (
    load_data_json,
    normalize_url_for_matching,
    save_data_json_with_backup,
)
from .name_cleaner import (
    clean_council_name,
    generate_council_slug_id,
    get_core_council_name,
)
from .noise_filters import (
    get_max_seq,
    get_url_clean_key,
    is_already_registered_or_rejected,
    is_individual_meeting_subpage_url,
    is_single_press_or_notice_url,
    normalize_url,
)
from .parent_resolver import resolve_parent_url_from_press_release

SUB_COUNCIL_KEYWORDS = (
    '部会', '分科会', '小委員会', '委員会', 'ワーキンググループ',
    '検討会', '研究会', '審査会', '専門家会合', 'タスクフォース',
)


def is_suffix_duplicate_candidate(
    cand_name: str,
    min_code: str,
    existing_items: Iterable[Dict[str, Any]],
    extra_names: Iterable[str] = (),
) -> bool:
    """同一省庁内における完全一致または短縮サフィックス重複を判定する (Check 14)。"""
    norm_min = (min_code or "").upper()
    candidates = [re.sub(r'\s+', '', cand_name or "")]
    for ex_name in extra_names:
        norm_ex = re.sub(r'\s+', '', ex_name or "")
        if norm_ex and norm_ex not in candidates:
            candidates.append(norm_ex)

    n1 = candidates[0]
    for ex_c in existing_items:
        if ex_c.get("ministry", "").upper() != norm_min:
            continue
        n2 = re.sub(r'\s+', '', ex_c.get("name", ""))
        if any(c == n2 for c in candidates if c):
            return True
        for c_str in candidates:
            if len(c_str) >= 4 and len(n2) >= 4:
                if any(k in c_str for k in SUB_COUNCIL_KEYWORDS) and any(k in n2 for k in SUB_COUNCIL_KEYWORDS):
                    if (n2.endswith(c_str) and not n2.startswith(c_str)) or (c_str.endswith(n2) and not c_str.startswith(n2)):
                        return True
        if not n1:
            continue
    return False


def build_discovery_indexes(
    ministries: Dict[str, Any],
    existing_councils: List[Dict[str, Any]],
    scraping_rules: Dict[str, Any],
    rejected_data: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """ディスカバリー実行に必要な各種インデックス・除外セットを一括構築する。"""
    all_portal_urls: Set[str] = set()
    for min_info in ministries.values():
        for u in min_info.get("councilsUrls", []):
            if u:
                all_portal_urls.add(normalize_url_for_matching(u))
                all_portal_urls.add(normalize_url(u))

    url_to_slug_map: Dict[str, str] = {}
    for c in existing_councils:
        cid = c.get("id")
        if not cid:
            continue
        for u in (c.get("officialUrl"), c.get("url"), c.get("archiveUrl")):
            if u and isinstance(u, str):
                nu = normalize_url_for_matching(u)
                if nu and nu not in url_to_slug_map and nu not in all_portal_urls:
                    url_to_slug_map[nu] = cid

    for cid, r in scraping_rules.items():
        if not isinstance(r, dict):
            continue
        for u in (r.get("officialUrl"), r.get("target_url"), r.get("url"), r.get("archiveUrl")):
            if u and isinstance(u, str):
                nu = normalize_url_for_matching(u)
                if nu and nu not in url_to_slug_map and nu not in all_portal_urls:
                    url_to_slug_map[nu] = cid

    rejected_ids: Set[str] = set()
    rejected_urls: Set[str] = set()
    rejected_clean_keys: Set[str] = set()
    rejected_names: Set[str] = set()
    rejected_core_names: Set[str] = set()
    for rc in rejected_data:
        if rc.get("id"):
            rejected_ids.add(rc.get("id").strip())
        if rc.get("officialUrl"):
            rejected_urls.add(normalize_url(rc.get("officialUrl")))
            clean_k = get_url_clean_key(rc.get("officialUrl"))
            if clean_k:
                rejected_clean_keys.add(clean_k)
        if rc.get("name"):
            n_raw = rc.get("name").strip()
            rejected_names.add(n_raw)
            n_clean = clean_council_name(n_raw)
            if n_clean:
                rejected_names.add(n_clean)
            c_core = get_core_council_name(n_raw)
            if c_core:
                rejected_core_names.add(c_core)

    existing_urls = {
        normalize_url(c.get("officialUrl", ""))
        for c in existing_councils
        if c.get("officialUrl")
    }
    existing_names = {
        c.get("name", "").strip()
        for c in existing_councils
        if c.get("name")
    }
    existing_core_names = {
        get_core_council_name(c.get("name"))
        for c in existing_councils
        if c.get("name") and get_core_council_name(c.get("name"))
    }
    councils_by_min: Dict[str, List[Dict[str, Any]]] = {}
    for c in existing_councils:
        councils_by_min.setdefault(c.get("ministry", "").upper(), []).append(c)

    return {
        "all_portal_urls": all_portal_urls,
        "url_to_slug_map": url_to_slug_map,
        "rejected_ids": rejected_ids,
        "rejected_urls": rejected_urls,
        "rejected_clean_keys": rejected_clean_keys,
        "rejected_names": rejected_names,
        "rejected_core_names": rejected_core_names,
        "existing_urls": existing_urls,
        "existing_names": existing_names,
        "existing_core_names": existing_core_names,
        "councils_by_min": councils_by_min,
        "next_seq": get_max_seq(existing_councils) + 1,
        "used_council_ids": {c.get("id") for c in existing_councils if c.get("id")},
    }


def validate_and_resolve_news_candidate(
    cand_name: str,
    orig_item_url: str,
    min_code: str,
    *,
    existing_names: Set[str],
    existing_urls: Set[str],
    existing_core_names: Set[str],
    councils_by_min: Dict[str, List[Dict[str, Any]]],
    rejected_names: Set[str],
    rejected_urls: Set[str],
    rejected_core_names: Set[str],
    rejected_clean_keys: Set[str],
    all_portal_urls: Set[str],
    seen_urls_in_this_run: Set[str],
    discovered_list: List[Dict[str, Any]],
) -> Optional[Tuple[str, str]]:
    """
    ニュース候補から常設親ページURLを逆引きし、単発URL/既存/却下/サフィックス重複ガードを通過した場合に
    (resolved_url, norm_resolved) を返す。除外対象なら None を返す。
    """
    resolved_url = resolve_parent_url_from_press_release(orig_item_url, cand_name, min_code)
    norm_resolved = normalize_url(resolved_url)
    clean_res = get_url_clean_key(resolved_url)

    # 逆引きURLが単発報道発表URLまたは個別開催回サブページのままの場合は登録を遮断 (Drop 107)
    if (
        is_single_press_or_notice_url(resolved_url)
        or is_individual_meeting_subpage_url(resolved_url)
        or (is_single_press_or_notice_url(orig_item_url) and resolved_url == orig_item_url)
    ):
        return None

    # 逆引きURLが一覧ポータルまたは既に登録/検出/却下済みならスキップ (Drop 107)
    if (
        norm_resolved in existing_urls
        or norm_resolved in all_portal_urls
        or norm_resolved in seen_urls_in_this_run
        or (clean_res and clean_res in rejected_clean_keys)
    ):
        return None

    if is_already_registered_or_rejected(
        cand_name, resolved_url, min_code,
        existing_names, existing_urls, existing_core_names, councils_by_min,
        rejected_names, rejected_urls, rejected_core_names, rejected_clean_keys,
    ):
        return None

    if is_suffix_duplicate_candidate(cand_name, min_code, discovered_list):
        return None

    return resolved_url, norm_resolved


def allocate_council_record(
    min_code: str,
    cand_name: str,
    category: str,
    official_url: str,
    url_to_slug_map: Dict[str, str],
    used_council_ids: Set[str],
    next_seq: int,
    *,
    discovery_source: str = "rule",
    discovered_at: Optional[str] = None,
) -> Tuple[Dict[str, Any], int, bool]:
    """既存スラグID継承または新規連番採番を行い、(council_item, next_seq, is_inherited) を返す。"""
    norm_item_url = normalize_url_for_matching(official_url)
    inherited_slug = url_to_slug_map.get(norm_item_url)
    if inherited_slug and inherited_slug not in used_council_ids:
        council_id = inherited_slug
        is_inherited = True
    else:
        council_id, next_seq = generate_council_slug_id(
            min_code, official_url, used_council_ids, next_seq
        )
        is_inherited = False

    used_council_ids.add(council_id)
    ts = discovered_at or datetime.now().strftime("%Y/%m/%d %H:%M")
    council_item = {
        "id": council_id,
        "name": cand_name,
        "ministry": min_code,
        "category": category,
        "officialUrl": official_url,
        "isNew": True,
        "isNewlyDiscovered": True,
        "discoveredAt": ts,
        "discoverySource": discovery_source,
    }
    return council_item, next_seq, is_inherited


def persist_discovered_councils_and_sync(
    data_json_path: str,
    discovered_list: List[Dict[str, Any]],
    *,
    rejected_ids: Set[str],
    rejected_urls: Set[str],
    rejected_clean_keys: Set[str],
    rejected_names: Set[str],
    all_portal_urls: Set[str],
    infer_rule_fn: Callable[[str], Dict[str, Any]],
    crawl_new: bool = False,
) -> int:
    """
    検出された会議体リストを data.json へマージ保存し、scrapingRules 自動連動・孤立パージ・
    SQLite マスターDB 差分同期・2系統エクスポート（および任意の --crawl-new）を実行する。
    """
    data = load_data_json(data_json_path)
    if not data:
        return 0

    existing_councils = data.get("councils", [])
    existing_dict = {c.get("id"): c for c in existing_councils if c.get("id")}

    filtered_existing_dict: Dict[str, Dict[str, Any]] = {}
    for cid, c in existing_dict.items():
        c_url = normalize_url(c.get("officialUrl", ""))
        c_clean_k = get_url_clean_key(c.get("officialUrl", ""))
        c_name = c.get("name", "").strip()
        c_clean_name = clean_council_name(c_name)
        if (
            cid in rejected_ids
            or c_url in rejected_urls
            or (c_clean_k and c_clean_k in rejected_clean_keys)
            or c_name in rejected_names
            or (c_clean_name and c_clean_name in rejected_names)
        ):
            continue
        filtered_existing_dict[cid] = c

    saved_urls = {
        normalize_url(c.get("officialUrl", ""))
        for c in filtered_existing_dict.values()
        if c.get("officialUrl")
    }
    saved_names_by_min: Dict[str, List[Dict[str, Any]]] = {}
    for c in filtered_existing_dict.values():
        saved_names_by_min.setdefault(c.get("ministry", "").upper(), []).append(c)

    added_count = 0
    for new_c in discovered_list:
        cid = new_c.get("id")
        norm_u = normalize_url(new_c.get("officialUrl", ""))
        clean_k = get_url_clean_key(new_c.get("officialUrl", ""))
        raw_n = new_c.get("name", "").strip()
        clean_n = clean_council_name(raw_n)
        m_code = new_c.get("ministry", "").upper()

        if (
            cid in rejected_ids
            or norm_u in rejected_urls
            or (clean_k and clean_k in rejected_clean_keys)
            or raw_n in rejected_names
            or (clean_n and clean_n in rejected_names)
        ):
            continue

        if cid in filtered_existing_dict:
            ex_rec = filtered_existing_dict[cid]
            new_c.pop("status", None)
            new_c["isNewlyDiscovered"] = bool(ex_rec.get("isNewlyDiscovered", False))
            if ex_rec.get("discoveredAt"):
                new_c["discoveredAt"] = ex_rec["discoveredAt"]
            else:
                new_c.pop("discoveredAt", None)
            if ex_rec.get("discoverySource"):
                new_c["discoverySource"] = ex_rec["discoverySource"]
            else:
                new_c.pop("discoverySource", None)
            new_c["manualLock"] = ex_rec.get("manualLock", False)
            new_c["pastYearCount"] = ex_rec.get("pastYearCount", 0)
            filtered_existing_dict[cid] = new_c
            continue

        if norm_u in saved_urls or norm_u in all_portal_urls:
            continue

        if is_suffix_duplicate_candidate(
            raw_n, m_code, saved_names_by_min.get(m_code, []), extra_names=(clean_n,)
        ):
            continue

        new_c.pop("status", None)
        new_c["isNewlyDiscovered"] = True
        new_c["discoveredAt"] = new_c.get("discoveredAt") or datetime.now().strftime("%Y/%m/%d %H:%M")
        new_c["discoverySource"] = new_c.get("discoverySource") or "rule"
        filtered_existing_dict[cid] = new_c
        saved_urls.add(norm_u)
        saved_names_by_min.setdefault(m_code, []).append(new_c)
        added_count += 1

    data["councils"] = list(filtered_existing_dict.values())
    if "discoveredCouncils" in data:
        del data["discoveredCouncils"]

    scraping_rules_in_data = data.setdefault("scrapingRules", {})
    new_rules_count = 0
    newly_added_rules: Dict[str, Dict[str, Any]] = {}
    for cid, c_obj in filtered_existing_dict.items():
        if cid and cid not in scraping_rules_in_data:
            inferred_rule = infer_rule_fn(c_obj.get("officialUrl", ""))
            scraping_rules_in_data[cid] = inferred_rule
            newly_added_rules[cid] = inferred_rule
            new_rules_count += 1

    orphan_count = 0
    for r_cid in list(scraping_rules_in_data.keys()):
        if r_cid not in filtered_existing_dict:
            del scraping_rules_in_data[r_cid]
            orphan_count += 1

    if new_rules_count > 0:
        print(f"新規会議体 {new_rules_count} 件に scrapingRules を自動連動登録しました。")
    if orphan_count > 0:
        print(f"孤立 scrapingRules {orphan_count} 件をパージしました。")

    if not save_data_json_with_backup(data):
        print("[WARN] data.json の保存に失敗しました。")
        return 0

    print(f"結果を data.json の councils に保存しました（新規追加: {added_count} 件）。")

    from db.sync_from_json import sync_database, DEFAULT_DB_PATH
    from db.seed_db import seed_db
    from db.export_data import export_data

    if DEFAULT_DB_PATH.exists():
        print("[DB SYNC] SQLite マスターDB (admin/pmhub.db) への非破壊差分同期を実行中...")
        sync_database(dry_run=False, verbose=False)
        if newly_added_rules:
            conn_rule = sqlite3.connect(str(DEFAULT_DB_PATH))
            try:
                with conn_rule:
                    for r_cid, r_def in newly_added_rules.items():
                        conn_rule.execute(
                            """
                            INSERT INTO scraping_rules (council_id, rule_json, updated_at)
                            VALUES (?, ?, CURRENT_TIMESTAMP)
                            ON CONFLICT(council_id) DO NOTHING
                            """,
                            (r_cid, json.dumps(r_def, ensure_ascii=False)),
                        )
            finally:
                conn_rule.close()
    else:
        print("[DB SYNC] 初回SQLite マスターDB構築を実行中...")
        seed_db()

    print("[DB SYNC] 2系統 JSON への決定論的エクスポートを実行中...")
    export_data()
    print("[DB SYNC] SQLite マスターDB & 2系統 JSON の完全同期が完了しました。")

    if crawl_new and added_count > 0:
        print(f"\n[CRAWL-NEW] 新規追加 {added_count} 会議体の初回開催回・配付資料クロールを実行中...")
        import crawler as crawler_mod
        crawler_mod.run_meeting_crawler(
            workers=2,
            recent_years="all",
            new_only=True,
            skip_download=True,
            enable_llm=False,
        )

    return added_count
