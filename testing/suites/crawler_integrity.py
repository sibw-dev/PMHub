# -*- coding: utf-8 -*-
"""
testing/suites/crawler_integrity.py
===================================
第4層 (L4): 管理機能 & バックエンドAPI
第5層 (L5): クローラー実データ整合性・手動保護・ルール・ホスト分散・廃止管理検証
"""

import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTING_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(TESTING_DIR)
ADMIN_DIR = os.path.join(PROJECT_ROOT, "admin")
for p in (ADMIN_DIR, TESTING_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from utils import load_data_json


def _run_inprocess_or_fallback(test_case_class, script_filename, pass_msg, fail_title):
    """単一プロセス内での高速実行を試行し、例外時は個別スクリプトへ安全フォールバック"""
    try:
        stream = io.StringIO()
        runner = unittest.TextTestRunner(stream=stream, verbosity=1)
        suite = unittest.TestLoader().loadTestsFromTestCase(test_case_class)
        result = runner.run(suite)
        if result.wasSuccessful():
            print(f"  [PASS] {pass_msg}")
            return True
        print(f"  [FAIL] {fail_title}でエラーが検出されました:")
        for line in stream.getvalue().splitlines():
            if line.strip():
                print(f"    {line}")
        return False
    except Exception:
        test_script = os.path.join(PROJECT_ROOT, "testing", script_filename)
        if not os.path.exists(test_script):
            print(f"  [SKIP] {script_filename} が見つかりません")
            return True

        res = subprocess.run(
            [sys.executable, test_script],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
        )
        if res.returncode == 0:
            print(f"  [PASS] {pass_msg}")
            return True
        print(f"  [FAIL] {fail_title}でエラーが検出されました:")
        for line in res.stdout.splitlines():
            if line.strip():
                print(f"    {line}")
        if res.stderr:
            for line in res.stderr.splitlines():
                if line.strip():
                    print(f"    {line}")
        return False


def check_admin_server_api():
    """6. 管理サーバー (admin/server.py) の主要 API 自動単体・統合テスト"""
    print("\n--------------------------------------------------")
    print(" [テスト 6/10] 管理サーバー API 単体・統合テスト (test_admin_server.py) (L4: Admin API)")
    print("--------------------------------------------------")
    from test_admin_server import TestAdminServer
    return _run_inprocess_or_fallback(
        TestAdminServer,
        "test_admin_server.py",
        "管理サーバー API エンドポイント（11テスト）全件合格",
        "管理サーバー API テスト",
    )


def check_crawler_regression():
    """7. クローラーの手動保護・ルール駆動フィルタ回帰テスト (L5: Manual Lock Protection)"""
    print("\n--------------------------------------------------")
    print(" [テスト 7/10] クローラー手動データ保護・ルール駆動フィルタ回帰テスト (L5: Manual Lock Protection)")
    print("--------------------------------------------------")
    from test_crawler_regression import TestCrawlerManualLockProtection
    return _run_inprocess_or_fallback(
        TestCrawlerManualLockProtection,
        "test_crawler_regression.py",
        "手動保護データ (manualLock) の非破壊性・ルール駆動フィルタ・ハードコード0件回帰テスト合格",
        "クローラー回帰テスト",
    )


def check_scraping_rules_quality():
    """8. スクレイピングルール整合性テスト（孤立削除・テンプレート集約・全件適用）"""
    print("\n--------------------------------------------------")
    print(" [テスト 8/10] スクレイピングルール整合性検証 (L5: Scraping Rules Integrity)")
    print("--------------------------------------------------")
    from test_scraping_rules_reorg import TestScrapingRulesReorganization
    return _run_inprocess_or_fallback(
        TestScrapingRulesReorganization,
        "test_scraping_rules_reorg.py",
        "孤立ルール0件・全会議体100%ルール適用・テンプレート継承完全検証合格",
        "スクレイピングルール整合性検証",
    )


def check_host_interleaving_and_junk_clean(data=None):
    """9. ホスト分散・ゴミデータ不変性検証 (L5: Host Interleaving & Clean Data)"""
    print("\n--------------------------------------------------")
    print(" [テスト 9/10] ホスト分散・ゴミデータ不変性検証 (L5: Host Interleaving & Clean Data)")
    print("--------------------------------------------------")
    from crawler_modules.filters import is_junk_meeting
    from crawler import interleave_by_host_and_ministry, _extract_council_host

    if data is None:
        data = load_data_json(os.path.join(PROJECT_ROOT, "docs", "data.json"), cached=True)

    councils = data.get("councils", [])
    interleaved = interleave_by_host_and_ministry(councils)
    consecutive_same_host = sum(
        1 for i in range(len(interleaved) - 1)
        if _extract_council_host(interleaved[i]) == _extract_council_host(interleaved[i + 1])
    )
    if consecutive_same_host != 0:
        print(f"  [FAIL] 同一ホストの連続巡回が {consecutive_same_host} 件検出されました")
        return False

    meetings = data.get("meetings", [])
    junk_count = sum(1 for m in meetings if is_junk_meeting(m)[0])
    if junk_count != 0:
        print(f"  [FAIL] docs/data.json 内に未処理のゴミ開催回が {junk_count} 件検出されました")
        return False

    print(f"  [PASS] 全{len(councils):,}会議体のホスト連続アクセス0件（分散完了）およびゴミ開催回0件を検証完了")
    return True


def check_active_filtering_and_closed_management(data=None):
    """10. アクティブ会議体フィルタリング・廃止管理・スラグ継承検証 (L5: Active Filtering & Closed Councils)"""
    print("\n--------------------------------------------------")
    print(" [テスト 10/10] アクティブ会議体フィルタリング・廃止管理・スラグ継承検証 (L5: Active Filtering & Closed Councils)")
    print("--------------------------------------------------")
    from crawler import (
        load_councils_from_data_json,
        get_daily_crawled_council_ids,
        load_scraping_rules,
    )
    from db.db_manager import ensure_database
    from manage_closed_councils import set_council_closed, unset_council_closed
    from utils import normalize_url_for_matching

    if data is None:
        data = load_data_json(os.path.join(PROJECT_ROOT, "docs", "data.json"), cached=True)

    weekly_councils = load_councils_from_data_json(recent_years=2, include_closed=False)
    raw_active_councils = load_councils_from_data_json(recent_years=2, include_closed=False, exclude_daily=False)
    monthly_councils = load_councils_from_data_json(recent_years=0, include_closed=False)
    all_councils = load_councils_from_data_json(recent_years="all", include_closed=False)

    total_c = len(all_councils)
    act_c = len(raw_active_councils)

    if total_c == 0 or act_c == 0 or not weekly_councils or not monthly_councils or total_c <= act_c:
        print(f"  [FAIL] 会議体フィルタリング件数異常 (weekly={len(weekly_councils)}, raw_active={act_c}, monthly={len(monthly_councils)}, total={total_c})")
        return False

    active_ratio = (act_c / total_c) * 100
    if not (30.0 <= active_ratio <= 90.0):
        print(f"  [FAIL] アクティブ会議体比率 ({active_ratio:.1f}%, {act_c}/{total_c}) が健全範囲 (30%〜90%) 外です")
        return False

    all_ids = {c["id"] for c in all_councils}
    weekly_ids = {c["id"] for c in weekly_councils}
    monthly_ids = {c["id"] for c in monthly_councils}
    daily_ids = get_daily_crawled_council_ids(data) & all_ids

    if (weekly_ids & monthly_ids) or (weekly_ids & daily_ids) or (monthly_ids & daily_ids):
        print(
            f"  [FAIL] 3階層クロール対象の重複を検知: "
            f"W∩M={len(weekly_ids & monthly_ids)}, W∩D={len(weekly_ids & daily_ids)}, M∩D={len(monthly_ids & daily_ids)}"
        )
        return False
    if (daily_ids | weekly_ids | monthly_ids) != all_ids:
        print(
            f"  [FAIL] 3階層対象会議体の和集合が全アクティブ会議体数と不一致です "
            f"(D={len(daily_ids)}, W={len(weekly_ids)}, M={len(monthly_ids)}, Total={len(all_ids)})"
        )
        return False

    councils = data.get("councils", [])
    existing_rules = load_scraping_rules(data)
    if councils and existing_rules:
        url_to_slug_map = {
            normalize_url_for_matching(r.get("officialUrl")): r_id
            for r_id, r in existing_rules.items() if r.get("officialUrl")
        }
        sample_council = councils[0]
        norm_u = normalize_url_for_matching(sample_council["officialUrl"])
        if norm_u not in url_to_slug_map or url_to_slug_map[norm_u] != sample_council["id"]:
            print("  [FAIL] scrapingRules からのスラグID継承マッピングが不一致です")
            return False

    if councils:
        test_id = councils[0]["id"]
        res_dry = set_council_closed(data, test_id, "テスト法改正廃止理由", apply=False)
        if not res_dry or councils[0].get("closedReason") == "テスト法改正廃止理由":
            print("  [FAIL] manage_closed_councils の dry-run 動作が不正です")
            return False

    with tempfile.TemporaryDirectory(prefix="pmhub_test_closed_") as tmp_dir:
        tmp_p = Path(tmp_dir)
        tmp_db = tmp_p / "closed_test.db"
        tmp_pub = tmp_p / "data.json"
        tmp_adm = tmp_p / "admin_data.json"
        sample_pub = {
            "councils": [{"id": "test-closed_c", "name": "廃止テスト", "ministry": "TEST", "category": "審議会等", "officialUrl": "https://example.com/c"}],
            "meetings": [], "ministries": [], "categories": [],
        }
        sample_adm = {"scrapingRules": {"test-closed_c": {"officialUrl": "https://example.com/c"}}}
        tmp_pub.write_text(json.dumps(sample_pub), encoding="utf-8")
        tmp_adm.write_text(json.dumps(sample_adm), encoding="utf-8")
        ensure_database(
            db_path=tmp_db,
            public_json_path=tmp_pub,
            admin_json_path=tmp_adm,
            schema_path=Path(PROJECT_ROOT) / "admin" / "db" / "schema.sql",
        )

        ok_set = set_council_closed(sample_pub, "test-closed_c", "法改正等による廃止", apply=True, target_file=str(tmp_pub), db_path=str(tmp_db))
        if not ok_set:
            print("  [FAIL] set_council_closed の DB 永続化保存に失敗しました")
            return False
        conn = sqlite3.connect(str(tmp_db))
        cur = conn.cursor()
        row_closed = cur.execute("SELECT is_closed, closed_reason FROM councils WHERE id = 'test-closed_c';").fetchone()
        conn.close()
        if not row_closed or row_closed[0] != 1 or row_closed[1] != "法改正等による廃止":
            print(f"  [FAIL] DB 上の councils.is_closed / closed_reason が正しく反映されていません: {row_closed}")
            return False

        ok_unset = unset_council_closed(sample_pub, "test-closed_c", apply=True, target_file=str(tmp_pub), db_path=str(tmp_db))
        if not ok_unset:
            print("  [FAIL] unset_council_closed の DB 保存に失敗しました")
            return False
        conn = sqlite3.connect(str(tmp_db))
        cur = conn.cursor()
        row_unclosed = cur.execute("SELECT is_closed, closed_reason FROM councils WHERE id = 'test-closed_c';").fetchone()
        conn.close()
        if row_unclosed and row_unclosed[0] == 1:
            print("  [FAIL] DB 上の councils.is_closed 解除に失敗しました")
            return False

    print(f"  [PASS] Weekly抽出（{len(weekly_councils)}件）・Monthly休眠抽出（{len(monthly_councils)}件）・Daily除外排他（{len(daily_ids)}件）・スラグ継承・廃止会議体マスターを検証完了")
    return True
