#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
政策会議ウォッチ (PM-HUB) - 統合テストスイート (Comprehensive Test Suite Runner)

各レイヤーの検証実装は testing/suites/ 配下に分離されています:
- suites/syntax_and_links.py: L1 (構文・命名規約・リンク疎通) & L2 (UI/JS実行時検証)
- suites/data_integrity.py: L3 (会議品質・重複排除・SQLite/2系統JSON同期・25MiB上限)
- suites/crawler_integrity.py: L4 (管理API) & L5 (手動保護・ルール・ホスト分散・廃止管理)
"""

import argparse
import os
import subprocess
import sys
import time
from collections import defaultdict

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADMIN_DIR = os.path.join(PROJECT_ROOT, "admin")
TESTING_DIR = os.path.join(PROJECT_ROOT, "testing")
for p in (ADMIN_DIR, TESTING_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from utils import load_data_json, setup_win32_utf8
setup_win32_utf8()

from run_unit_tests import UNIT_TEST_REGISTRY, run_unit_tests
from suites import (  # noqa: F401 (re-exported for backward compatibility)
    DivBalanceChecker,
    _run_inprocess_or_fallback,
    check_active_filtering_and_closed_management,
    check_admin_server_api,
    check_crawler_regression,
    check_duplicate_meetings_quality,
    check_host_interleaving_and_junk_clean,
    check_js_runtime_crash,
    check_js_syntax,
    check_link_health,
    check_scraping_rules_quality,
    check_sqlite_and_split_export_sync,
    check_syntax_errors,
    get_added_urls_from_git,
    get_node_command,
    is_valid_test_url,
)

_SHARED_DATA_CACHE = None


def get_shared_data():
    """docs/data.json をセッション全体でキャッシュ共有し、重複ディスクI/OとJSONパースを削減"""
    global _SHARED_DATA_CACHE
    if _SHARED_DATA_CACHE is None:
        data_json_path = os.path.join(PROJECT_ROOT, "docs", "data.json")
        _SHARED_DATA_CACHE = load_data_json(data_json_path, cached=True)
    return _SHARED_DATA_CACHE


# ==============================================================================
# 差分解析 & レイヤー / 単体テスト連動判定機構
# ==============================================================================

def detect_changed_layers_and_unit_tests():
    """
    Git の作業ツリー差分および直近コミット差分から:
    1. 実行すべき統合テストレイヤー (L1〜L5)
    2. 変更された関数仕様に応じた連動単体テスト種類 (UNIT_TEST_REGISTRY キー)
    を精密判定する。
    """
    always_active = {"L1", "L3"}
    changed_files = set()
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True, text=True, cwd=PROJECT_ROOT, encoding='utf-8', errors='replace',
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                if len(line) >= 4:
                    f = line[3:].strip()
                    if " -> " in f:
                        f = f.split(" -> ")[1].strip()
                    changed_files.add(f.replace("\\", "/"))

        res_diff = subprocess.run(
            ["git", "diff", "--name-only", "HEAD"],
            capture_output=True, text=True, cwd=PROJECT_ROOT, encoding='utf-8', errors='replace',
        )
        if res_diff.returncode == 0:
            for line in res_diff.stdout.splitlines():
                if line.strip():
                    changed_files.add(line.strip().replace("\\", "/"))
    except Exception:
        return {"L1", "L2", "L3", "L4", "L5"}, set(UNIT_TEST_REGISTRY.keys()), changed_files

    if not changed_files:
        return {"L1", "L2", "L3", "L4", "L5"}, set(), changed_files

    active_layers = set(always_active)

    for f in changed_files:
        if "run_test_suite.py" in f or "testing/suites/" in f:
            return {"L1", "L2", "L3", "L4", "L5"}, detect_required_unit_tests(changed_files), changed_files

        if (
            (f.startswith("docs/") and not f.endswith("data.json"))
            or f.endswith(".html") or f.endswith(".js") or f.endswith(".css")
            or "app.test.js" in f or "test_js_runtime.js" in f or "admin/admin_dashboard" in f
        ):
            active_layers.add("L2")

        if (
            f.startswith("admin/server.py") or "test_admin_server.py" in f
            or "admin/pmm/" in f or "test_pmm" in f
            or "admin/db/" in f
            or "test_db_pipeline" in f
        ):
            active_layers.add("L4")

        if (
            f.startswith("admin/crawler.py")
            or f.startswith("admin/crawler_modules/")
            or f.startswith("admin/utils.py")
            or f.startswith("admin/manage_closed_councils.py")
            or f.startswith("admin/discover_councils.py")
            or f.startswith("admin/discovery_modules/")
            or f.startswith("admin/apply_report.py")
            or "admin/db/" in f
            or "test_crawler" in f or "test_waf" in f or "test_date" in f
            or "test_material" in f or "test_db_pipeline" in f or "scraping_rules" in f
        ):
            active_layers.add("L5")

    required_unit_keys = detect_required_unit_tests(changed_files)
    return active_layers, required_unit_keys, changed_files


def detect_required_unit_tests(changed_files):
    """
    関数の仕様修正が行われたファイルを検知し、実施すべき単体テスト種類を判定。
    データ・ドキュメント変更のみの場合は空セットを返す。
    """
    required_keys = set()
    if not changed_files:
        return required_keys

    unit_file_map = {
        "app.test.js": ["u_front"],
        "test_crawler_foundation.py": ["u_crawler_foundation"],
        "test_crawler_parent_table.py": ["u_parent_table"],
        "test_crawler_incremental.py": ["u_incremental"],
        "test_crawler_quality.py": ["u_quality_eval"],
        "test_waf_resilience.py": ["u_waf"],
        "test_date_and_id_parsing.py": ["u_date_parsing"],
        "test_material_extraction.py": ["u_material_extraction"],
        "test_db_pipeline.py": ["u_db_pipeline"],
        "test_pmm.py": ["u_pmm"],
        "test_discover_councils.py": ["u_discover"],
        "test_llm_discovery.py": ["u_llm_discovery"],
        "test_automation_report.py": ["u_automation_report"],
        "test_sync_from_json.py": ["u_sync_from_json"],
        "sync_from_json.py": ["u_sync_from_json"],
        "inspect_auto_crawled.py": ["u_sync_from_json"],
        "automation_report.py": ["u_automation_report"],
        "run_unit_tests.py": list(UNIT_TEST_REGISTRY.keys()),
    }
    for f in changed_files:
        for fname, keys in unit_file_map.items():
            if fname in f:
                required_keys.update(keys)

    if any(
        "admin/discover_councils.py" in f
        or "admin/discovery_modules/" in f
        or "discover_councils" in f
        or "admin/llm/" in f
        for f in changed_files
    ):
        required_keys.add("u_discover")
        required_keys.add("u_llm_discovery")

    if any("admin/pmm/" in f or "test_pmm.py" in f for f in changed_files):
        required_keys.add("u_pmm")

    if any("admin/db/" in f for f in changed_files):
        required_keys.add("u_db_pipeline")
        required_keys.add("u_sync_from_json")

    if any(f.endswith("docs/app.js") or f == "docs/app.js" for f in changed_files):
        required_keys.add("u_front")

    if any("admin/utils.py" in f for f in changed_files):
        required_keys.add("u_date_parsing")
        required_keys.add("u_quality_eval")

    if any("admin/crawler_modules/" in f for f in changed_files):
        for k in (
            "u_crawler_foundation", "u_parent_table", "u_incremental",
            "u_quality_eval", "u_waf", "u_date_parsing", "u_material_extraction",
        ):
            required_keys.add(k)

    if any("admin/crawler.py" in f for f in changed_files):
        try:
            diff_out = subprocess.check_output(
                ["git", "diff", "HEAD", "--", "admin/crawler.py"],
                cwd=PROJECT_ROOT, stderr=subprocess.DEVNULL, encoding='utf-8', errors='replace',
            )
            if not diff_out:
                diff_out = subprocess.check_output(
                    ["git", "diff", "--staged", "--", "admin/crawler.py"],
                    cwd=PROJECT_ROOT, stderr=subprocess.DEVNULL, encoding='utf-8', errors='replace',
                )
        except Exception:
            diff_out = ""

        matched = False
        if "extract_meetings_from_parent_table" in diff_out:
            required_keys.add("u_parent_table")
            matched = True
        if any(w in diff_out for w in ["is_waf_challenge", "_get_host_interval", "_rate_limit_host", "load_ministry_and_host_configs_from_db", "_build_other_ministry_domains_map"]):
            required_keys.add("u_waf")
            matched = True
        if any(w in diff_out for w in ["_filter_incremental_subpages", "_normalize_url_for_comparison", "run_meeting_crawler", "recent_years", "stop_event"]):
            required_keys.add("u_incremental")
            matched = True
        if any(w in diff_out for w in ["determine_crawl_result", "get_unconfirmed_meetings_count", "extract_actual_subpage_links", "clean_meeting_title", "is_preliminary_notice_page", "extract_title_stem", "is_title_inconsistent_with_council", "get_rule_for_target"]):
            required_keys.add("u_quality_eval")
            matched = True
        if any(w in diff_out for w in ["clean_html_for_dates", "_sort_subpage_urls_by_recency", "extract_page_title", "safe_emit_log", "COMMON_NAV_KEYWORDS", "ORGANIZATION_DOC_KEYWORDS", "normalize_text"]):
            required_keys.add("u_crawler_foundation")
            matched = True
        if any(w in diff_out for w in ["is_sns_pr_url", "is_non_pdf_anchor_url", "EXCLUDE_MATERIAL_NAMES", "is_generic_material_name", "recover_material_context", "GENERIC_MATERIAL_NAMES", "parse_txt_minutes"]):
            required_keys.add("u_material_extraction")
            matched = True
        if any(w in diff_out for w in ["sess_suffix", "new_meet_id", "_extract_date_from_url"]):
            required_keys.add("u_date_parsing")
            matched = True

        if not matched:
            for k in (
                "u_crawler_foundation", "u_parent_table", "u_incremental",
                "u_quality_eval", "u_waf", "u_date_parsing", "u_material_extraction",
            ):
                required_keys.add(k)

    return required_keys


# ==============================================================================
# メイン実行ルーチン
# ==============================================================================

def main():
    parser = argparse.ArgumentParser(description="PM-HUB Comprehensive Test Suite Runner")
    parser.add_argument("--url", nargs="+", help="Explicit URLs to verify")
    parser.add_argument("--all", action="store_true", help="Check all URLs in data.json")
    parser.add_argument("--skip-network", action="store_true", help="Skip network link health verification")
    parser.add_argument("--all-layers", action="store_true", help="Run all layers and all unit tests regardless of git changes")
    parser.add_argument("--layer", choices=["L1", "L2", "L3", "L4", "L5", "l1", "l2", "l3", "l4", "l5"], help="Run specific layer only")
    parser.add_argument("--include-unit", action="store_true", help="Force execute all unit tests in addition to test suite")
    parser.add_argument("--unit-only", action="store_true", help="Run unit tests only")
    parser.add_argument("--unit", choices=list(UNIT_TEST_REGISTRY.keys()), help="Run specific unit test only")
    args = parser.parse_args()

    print("==================================================")
    print(" 政策会議ウォッチ (PM-HUB) 統合テストスイート")
    print("==================================================")

    if args.unit_only or args.unit:
        target_unit_keys = [args.unit] if args.unit else list(UNIT_TEST_REGISTRY.keys())
        ok = run_unit_tests(target_unit_keys)
        sys.exit(0 if ok else 1)

    active_layers, required_unit_keys, changed_files = detect_changed_layers_and_unit_tests()

    if args.all_layers:
        active_layers = {"L1", "L2", "L3", "L4", "L5"}
        required_unit_keys = set(UNIT_TEST_REGISTRY.keys())
        print(f"  [実行モード] --all-layers 指定: 全層（L1〜L5: 統合10ケース）および全単体関数テスト（全{len(required_unit_keys)}種）を一括実行します")
    elif args.include_unit:
        required_unit_keys = set(UNIT_TEST_REGISTRY.keys())
        print(f"  [実行モード] --include-unit 指定: 全単体関数テスト（全{len(required_unit_keys)}種）を連動実行します")
    elif args.layer:
        target = args.layer.upper()
        active_layers = {"L1", "L3", target}
        print(f"  [実行モード] --layer {target} 指定: 常時ガード（L1, L3）および第{target}層を実行します")
    else:
        if changed_files:
            file_sample = ", ".join(list(changed_files)[:3]) + ("..." if len(changed_files) > 3 else "")
            print(f"  [実行モード] セレクティブ実行（検知差分 {len(changed_files)}件: {file_sample}）")
            skipped = {'L1', 'L2', 'L3', 'L4', 'L5'} - active_layers
            print(f"  [対象レイヤー] {', '.join(sorted(active_layers))} (スキップ: {', '.join(sorted(skipped)) or 'なし'})")
            if required_unit_keys:
                print(f"  [連動単体テスト] 関数仕様修正を検知: {len(required_unit_keys)} 種類連動実行 ({', '.join(sorted(required_unit_keys))})")
            else:
                print("  [単体関数検証] 関数仕様の変更なし: スキップ（平時実データ整合性特化）")
        else:
            print("  [実行モード] 変更差分なし: 全層（L1〜L5: 統合10ケース）を実行します（単体テストは仕様修正時限定）")

    suite_t0 = time.perf_counter()
    case_results = []
    layer_elapsed = defaultdict(float)

    def record_result(case_num, name, status, elapsed, layer):
        case_results.append((case_num, name, status, elapsed, layer))
        layer_elapsed[layer] += elapsed

    # 第1層 (L1)
    t_c1 = time.perf_counter()
    syntax_ok = check_syntax_errors()
    record_result(1, "コード文法・命名規約チェック (SyntaxError / 括弧 / DDL / Drop番号禁止)", "PASS" if syntax_ok else "FAIL", time.perf_counter() - t_c1, "L1")

    if args.skip_network:
        print("\n--------------------------------------------------")
        print(" [テスト 2/10] リンク疎通確認 (追加・変更 URL のみ対象) (L1: Network Health)")
        print("--------------------------------------------------")
        print("  [SKIP] --skip-network が指定されたため、ネットワーク疎通確認をスキップしました。")
        record_result(2, "リンク疎通確認", "SKIP", 0.0, "L1")
    else:
        t_c2 = time.perf_counter()
        links_ok = check_link_health(explicit_urls=args.url, check_all=args.all)
        record_result(2, "リンク疎通確認", "PASS" if links_ok else "FAIL", time.perf_counter() - t_c2, "L1")

    # 第2層 (L2)
    if "L2" in active_layers:
        t_c3 = time.perf_counter()
        runtime_ok = check_js_runtime_crash()
        record_result(3, "UI表示・JS実行時クラッシュ・TDZ・全画面描画検証", "PASS" if runtime_ok else "FAIL", time.perf_counter() - t_c3, "L2")
    else:
        print("\n--------------------------------------------------")
        print(" [第2層: フロントエンド層 (L2)] 変更対象外のためスキップ")
        print("--------------------------------------------------")
        record_result(3, "UI表示・JS実行時クラッシュ・TDZ・全画面描画検証", "SKIP", 0.0, "L2")

    # 第3層 (L3)
    shared_data = get_shared_data()
    t_c4 = time.perf_counter()
    dedup_ok = check_duplicate_meetings_quality(data=shared_data)
    record_result(4, "会議品質・回次整合性・重複排除・正規化検証", "PASS" if dedup_ok else "FAIL", time.perf_counter() - t_c4, "L3")

    t_c5 = time.perf_counter()
    db_sync_ok = check_sqlite_and_split_export_sync(data=shared_data)
    record_result(5, "SQLiteマスターDB整合性 & 2系統JSON完全同期・排他検証", "PASS" if db_sync_ok else "FAIL", time.perf_counter() - t_c5, "L3")

    # 第4層 (L4)
    if "L4" in active_layers:
        t_c6 = time.perf_counter()
        server_api_ok = check_admin_server_api()
        record_result(6, "管理サーバー API 単体・統合テスト", "PASS" if server_api_ok else "FAIL", time.perf_counter() - t_c6, "L4")
    else:
        print("\n--------------------------------------------------")
        print(" [第4層: 管理サーバー層 (L4)] 変更対象外のためスキップ")
        print("--------------------------------------------------")
        record_result(6, "管理サーバー API 単体・統合テスト", "SKIP", 0.0, "L4")

    # 第5層 (L5)
    if "L5" in active_layers:
        t_c7 = time.perf_counter()
        crawler_ok = check_crawler_regression()
        record_result(7, "クローラー手動データ保護・ルール駆動フィルタ回帰テスト", "PASS" if crawler_ok else "FAIL", time.perf_counter() - t_c7, "L5")

        t_c8 = time.perf_counter()
        rules_ok = check_scraping_rules_quality()
        record_result(8, "スクレイピングルール整合性検証", "PASS" if rules_ok else "FAIL", time.perf_counter() - t_c8, "L5")

        t_c9 = time.perf_counter()
        interleave_ok = check_host_interleaving_and_junk_clean(data=shared_data)
        record_result(9, "ホスト分散・ゴミデータ不変性検証", "PASS" if interleave_ok else "FAIL", time.perf_counter() - t_c9, "L5")

        t_c10 = time.perf_counter()
        active_ok = check_active_filtering_and_closed_management(data=shared_data)
        record_result(10, "アクティブ会議体フィルタリング・廃止管理・スラグ継承検証", "PASS" if active_ok else "FAIL", time.perf_counter() - t_c10, "L5")
    else:
        print("\n--------------------------------------------------")
        print(" [第5層: クローラー層 (L5)] 変更対象外のためスキップ")
        print("--------------------------------------------------")
        for cnum, ctitle in (
            (7, "クローラー手動データ保護・ルール駆動フィルタ回帰テスト"),
            (8, "スクレイピングルール整合性検証"),
            (9, "ホスト分散・ゴミデータ不変性検証"),
            (10, "アクティブ会議体フィルタリング・廃止管理・スラグ継承検証"),
        ):
            record_result(cnum, ctitle, "SKIP", 0.0, "L5")

    unit_ok = True
    if required_unit_keys:
        print("\n==================================================")
        print(" 【単体関数検証 (Unit Tests)】関数仕様修正を検知したため連動実行")
        print("==================================================")
        unit_ok = run_unit_tests(list(required_unit_keys))

    total_time = time.perf_counter() - suite_t0

    print("\n==================================================")
    print(" 政策会議ウォッチ (PM-HUB) テスト実行結果サマリー")
    print("==================================================")
    passed_count = sum(1 for _, _, st, _, _ in case_results if st == "PASS")
    skipped_count = sum(1 for _, _, st, _, _ in case_results if st == "SKIP")
    failed_count = sum(1 for _, _, st, _, _ in case_results if st == "FAIL")

    layer_names = {
        "L1": "第1層: コード構文・基本整合性",
        "L2": "第2層: UI & フロントエンド表示機能",
        "L3": "第3層: データ整合性・不変性保証",
        "L4": "第4層: 管理機能 & バックエンドAPI",
        "L5": "第5層: クローラー実データ整合性・保護検証",
    }

    for lyr in ("L1", "L2", "L3", "L4", "L5"):
        lyr_cases = [c for c in case_results if c[4] == lyr]
        if lyr not in active_layers:
            print(f"【{layer_names[lyr]} ({lyr})】: SKIP（変更対象外）")
        else:
            print(f"【{layer_names[lyr]} ({lyr})】: {layer_elapsed[lyr]:.2f}s")
            for cnum, cname, st, el, _ in lyr_cases:
                time_str = f"({el:.2f}s)" if st in ("PASS", "FAIL") else ""
                print(f"  - ケース{cnum}: {cname} {time_str} : {st}")

    if required_unit_keys:
        print(f"【単体関数検証 (Unit Tests)】: {'PASS' if unit_ok else 'FAIL'} (連動 {len(required_unit_keys)} 種類実施)")
    else:
        print("【単体関数検証 (Unit Tests)】: SKIP（関数仕様の変更なし / 平時実データ特化）")

    print("--------------------------------------------------")
    print(f" 総実行時間: {total_time:.2f}秒 | 統合ケース合格: {passed_count}/10件 | スキップ: {skipped_count}件 | 失敗: {failed_count}件")
    print("==================================================")

    if failed_count == 0 and unit_ok:
        print(" 【結果】実行されたテストスイートに完全合格しました。修正コードは正常です。")
        sys.exit(0)
    print(" 【結果】テストでエラーが検出されました。コードの再確認が必要です。")
    sys.exit(1)


if __name__ == "__main__":
    main()
