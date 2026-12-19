#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
政策会議ウォッチ (PM-HUB) - クロール回帰テストスイート (test_crawler_regression.py)

手動で追加・更新された会議体 (COUNCILS)、開催回 (MEETINGS)、配付資料 (MATERIALS) について、
クローラーの処理 (deduplicate_data_materials, update_crawl_status, apply_report) を
実行した場合にも、手動登録データが上書き・破損・削除されず完全同一に保護されるかを自動検証する。
"""

import sys
import os
import json
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADMIN_DIR = os.path.join(PROJECT_ROOT, "admin")
sys.path.insert(0, ADMIN_DIR)
from utils import setup_win32_utf8
setup_win32_utf8()

from crawler import (
    deduplicate_data_materials,
    sync_new_meetings_from_crawl,
    extract_actual_subpage_links,
    _extract_meetings_from_parent_table,
    _compile_subpage_pattern,
)
from apply_report import apply_report


class TestCrawlerManualLockProtection(unittest.TestCase):

    def test_deduplicate_materials_respects_meeting_manual_lock(self):
        """manualLock: true の開催回は deduplicate_data_materials による資料削除・移動から保護されること"""
        mock_data = {
            "councils": [
                {"id": "test-council_1", "name": "テスト会議体", "url": "https://example.com/portal"}
            ],
            "meetings": [
                {
                    "id": "test-council_1-20260101-001",
                    "councilId": "test-council_1",
                    "name": "第1回 テスト会議",
                    "date": "2026/01/01",
                    "manualLock": True,
                    "materials": [
                        {"name": "報道発表特別資料", "url": "https://example.com/shared.pdf", "manualLock": True},
                        {"name": "通常資料", "url": "https://example.com/doc1.pdf"}
                    ]
                },
                {
                    "id": "test-council_1-20260201-002",
                    "councilId": "test-council_1",
                    "name": "第2回 テスト会議",
                    "date": "2026/02/01",
                    "manualLock": False,
                    "materials": [
                        {"name": "重複資料", "url": "https://example.com/shared.pdf"}
                    ]
                }
            ]
        }

        deduplicate_data_materials(mock_data)

        m1 = mock_data["meetings"][0]
        self.assertEqual(len(m1["materials"]), 2, "manualLock: true の会議資料は削除されてはいけない")
        self.assertEqual(m1["materials"][0]["url"], "https://example.com/shared.pdf")
        self.assertEqual(m1["materials"][1]["url"], "https://example.com/doc1.pdf")

    def test_deduplicate_materials_respects_material_manual_lock(self):
        """material 単体に manualLock: true が設定されている場合も重複排除から除外されること"""
        mock_data = {
            "councils": [
                {"id": "test-council_2", "name": "テスト会議体2", "url": "https://example.com/portal"}
            ],
            "meetings": [
                {
                    "id": "test-council_2-20260101-001",
                    "councilId": "test-council_2",
                    "name": "第1回 テスト会議",
                    "date": "2026/01/01",
                    "manualLock": False,
                    "materials": [
                        {"name": "手動保護資料", "url": "https://example.com/shared2.pdf", "manualLock": True}
                    ]
                },
                {
                    "id": "test-council_2-20260201-002",
                    "councilId": "test-council_2",
                    "name": "第2回 テスト会議",
                    "date": "2026/02/01",
                    "manualLock": False,
                    "materials": [
                        {"name": "通常資料", "url": "https://example.com/shared2.pdf"}
                    ]
                }
            ]
        }

        deduplicate_data_materials(mock_data)

        m2_1 = mock_data["meetings"][0]
        self.assertEqual(len(m2_1["materials"]), 1)
        self.assertEqual(m2_1["materials"][0]["name"], "手動保護資料")

    def test_apply_report_skips_locked_council_and_meeting(self):
        """apply_report は manualLock: true の会議体および開催回を JSON および SQLite DB 双方で保護すること"""
        import tempfile
        import sqlite3
        from pathlib import Path
        try:
            from db.db_manager import ensure_database
        except ImportError:
            from admin.db.db_manager import ensure_database

        temp_dir = tempfile.mkdtemp(prefix="pmhub_test_apply_")
        t_path = Path(temp_dir)
        data_path = str(t_path / "data.json")
        admin_path = str(t_path / "admin_data.json")
        db_path = str(t_path / "test.db")
        schema_path = os.path.join(ADMIN_DIR, "db", "schema.sql")

        temp_data = {
            "councils": [
                {
                    "id": "test-locked_council",
                    "ministry": "TEST",
                    "category": "審議会等",
                    "name": "手動保護会議体",
                    "officialUrl": "https://example.com/manual-url",
                    "manualLock": True
                },
                {
                    "id": "test-unlocked_council",
                    "ministry": "TEST",
                    "category": "審議会等",
                    "name": "非保護会議体",
                    "officialUrl": "https://example.com/old-url",
                    "manualLock": False
                }
            ],
            "meetings": [
                {
                    "id": "test-locked_council-20260101-001",
                    "councilId": "test-locked_council",
                    "name": "第1回 テスト会合",
                    "date": "2026/01/01",
                    "officialUrl": "https://example.com/manual-meeting",
                    "manualLock": True,
                    "materials": []
                }
            ]
        }

        with open(data_path, "w", encoding="utf-8") as df:
            json.dump(temp_data, df, ensure_ascii=False, indent=2)
        with open(admin_path, "w", encoding="utf-8") as af:
            json.dump({}, af, ensure_ascii=False, indent=2)

        ensure_database(db_path=Path(db_path), public_json_path=Path(data_path), admin_json_path=Path(admin_path), schema_path=Path(schema_path))

        report_data = {
            "_format": "pmhub-verification-report-v2",
            "corrections": [
                {
                    "action": "update_field",
                    "target": "COUNCILS",
                    "targetId": "test-locked_council",
                    "field": "officialUrl",
                    "newValue": "https://example.com/overwritten"
                },
                {
                    "action": "update_field",
                    "target": "COUNCILS",
                    "targetId": "test-unlocked_council",
                    "field": "officialUrl",
                    "newValue": "https://example.com/new-url"
                },
                {
                    "action": "update_field",
                    "target": "MEETINGS",
                    "targetId": "test-locked_council-20260101-001",
                    "field": "officialUrl",
                    "newValue": "https://example.com/overwritten-meeting"
                }
            ]
        }

        report_path = str(t_path / "report.json")
        with open(report_path, "w", encoding="utf-8") as rf:
            json.dump(report_data, rf, ensure_ascii=False, indent=2)

        try:
            apply_report(report_path, data_json_path=data_path, db_path=db_path)

            with open(data_path, "r", encoding="utf-8") as res_f:
                updated = json.load(res_f)

            lc = next(c for c in updated["councils"] if c["id"] == "test-locked_council")
            self.assertEqual(lc["officialUrl"], "https://example.com/manual-url", "locked council の URL は保護されるべき")

            uc = next(c for c in updated["councils"] if c["id"] == "test-unlocked_council")
            self.assertEqual(uc["officialUrl"], "https://example.com/new-url", "unlocked council は更新されるべき")

            lm = next(m for m in updated["meetings"] if m["id"] == "test-locked_council-20260101-001")
            self.assertEqual(lm["officialUrl"], "https://example.com/manual-meeting", "locked meeting の URL は保護されるべき")

            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            db_lc = cur.execute("SELECT official_url, manual_lock FROM councils WHERE id = 'test-locked_council';").fetchone()
            self.assertEqual(db_lc[0], "https://example.com/manual-url", "DB 内の locked council URL が保護されていること")
            self.assertEqual(db_lc[1], 1)

            db_uc = cur.execute("SELECT official_url, manual_lock FROM councils WHERE id = 'test-unlocked_council';").fetchone()
            self.assertEqual(db_uc[0], "https://example.com/new-url", "DB 内の unlocked council URL が更新されていること")
            self.assertEqual(db_uc[1], 0)

            db_lm = cur.execute("SELECT official_url, manual_lock FROM meetings WHERE id = 'test-locked_council-20260101-001';").fetchone()
            self.assertEqual(db_lm[0], "https://example.com/manual-meeting", "DB 内の locked meeting URL が保護されていること")
            self.assertEqual(db_lm[1], 1)
            conn.close()

        finally:
            import shutil
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_sync_new_meetings_adds_unregistered_session_and_preserves_locked(self):
        """新規開催回が発見された場合に正しく追加され、既存のロック済み開催回が破壊されないこと"""
        mock_data = {
            "councils": [
                {
                    "id": "moj-test_council",
                    "name": "法務省テスト検討会",
                    "ministry": "MOJ",
                    "officialUrl": "https://example.com/portal",
                    "pastYearCount": 1,
                    "manualLock": True
                }
            ],
            "meetings": [
                {
                    "id": "moj-test_council-20260324-001",
                    "councilId": "moj-test_council",
                    "name": "第1回 法務省テスト検討会",
                    "date": "2026/03/24",
                    "officialUrl": "https://example.com/session1.html",
                    "manualLock": True,
                    "materials": [
                        {"name": "第1回 議事次第", "url": "https://example.com/mat1.pdf", "type": "PDF", "manualLock": True}
                    ]
                }
            ]
        }

        mock_scraped_item = {
            "councilId": "moj-test_council",
            "subpageMeetings": [
                {
                    "subpageUrl": "https://example.com/session1.html",
                    "name": "第1回 法務省テスト検討会",
                    "materials": [{"name": "第1回 議事次第", "url": "https://example.com/mat1.pdf", "type": "PDF"}],
                    "extractedDates": ["2026/03/24"]
                },
                {
                    "subpageUrl": "https://example.com/session2.html",
                    "name": "第2回 法務省テスト検討会",
                    "materials": [
                        {"name": "第2回 議事次第 (PDF)", "url": "https://example.com/mat2-1.pdf", "type": "PDF"},
                        {"name": "第2回 配布資料 (PDF)", "url": "https://example.com/mat2-2.pdf", "type": "PDF"}
                    ],
                    "extractedDates": ["2026/04/15"]
                }
            ]
        }

        target = mock_data["councils"][0]
        added = sync_new_meetings_from_crawl(mock_data, target, mock_scraped_item)

        self.assertEqual(added, 1, "新規開催回（第2回）の1件のみが追加されること")
        self.assertEqual(len(mock_data["meetings"]), 2, "合計会議数が2件になること")

        m1 = next(m for m in mock_data["meetings"] if m["officialUrl"] == "https://example.com/session1.html")
        self.assertTrue(m1.get("manualLock"), "既存会議の manualLock が維持されていること")
        self.assertEqual(len(m1["materials"]), 1)

        m2 = next(m for m in mock_data["meetings"] if m["officialUrl"] == "https://example.com/session2.html")
        self.assertEqual(m2["date"], "2026/04/15")
        self.assertEqual(len(m2["materials"]), 2)
        self.assertEqual(m2["materials"][0]["url"], "https://example.com/mat2-1.pdf")
        self.assertEqual(target["pastYearCount"], 2, "pastYearCount が更新されていること")

    def test_sync_new_meetings_upgrades_parent_url_when_specific_page_discovered(self):
        """開催前で親URLのままだった既存開催回に、開催後に個別資料ページが発見された場合、自動昇格・資料更新されること"""
        mock_data = {
            "councils": [
                {
                    "id": "mhlw-test_kaigo",
                    "name": "社会保障審議会 介護給付費分科会",
                    "ministry": "MHLW",
                    "officialUrl": "https://www.mhlw.go.jp/stf/shingi/shingi-hosho_126698_00022.html",
                    "pastYearCount": 1,
                    "manualLock": True
                }
            ],
            "meetings": [
                {
                    "id": "mhlw-test_kaigo-20260828-263",
                    "councilId": "mhlw-test_kaigo",
                    "name": "第263回 社会保障審議会 介護給付費分科会",
                    "date": "2026/08/28",
                    "officialUrl": "https://www.mhlw.go.jp/stf/shingi/shingi-hosho_126698_00022.html",
                    "materials": []
                }
            ]
        }

        mock_scraped_item = {
            "subpageMeetings": [
                {
                    "subpageUrl": "https://www.mhlw.go.jp/stf/newpage_75439.html",
                    "name": "第263回社会保障審議会介護給付費分科会（web会議）資料",
                    "extractedDates": ["令和8年8月28日"],
                    "materials": [
                        {"name": "議事次第", "url": "https://www.mhlw.go.jp/content/001743312.pdf", "type": "PDF"},
                        {"name": "資料1", "url": "https://www.mhlw.go.jp/content/001743314.pdf", "type": "PDF"}
                    ]
                }
            ]
        }

        target = mock_data["councils"][0]
        added = sync_new_meetings_from_crawl(mock_data, target, mock_scraped_item)

        self.assertEqual(added, 1, "既存開催回（第263回）が資料ページURLへ自動昇格・更新されること")
        self.assertEqual(len(mock_data["meetings"]), 1, "開催回総数は1件のまま（重複追加されないこと）")

        m263 = mock_data["meetings"][0]
        self.assertEqual(m263["officialUrl"], "https://www.mhlw.go.jp/stf/newpage_75439.html", "officialUrl が個別資料ページURLに更新されていること")
        self.assertEqual(len(m263["materials"]), 2, "資料2件が同期されていること")
        self.assertEqual(m263["materials"][0]["url"], "https://www.mhlw.go.jp/content/001743312.pdf")

    def test_rule_driven_subpage_filtering(self):
        """スクレイピングルールによる汎用サブページ除外・必須判定が正しく動作すること"""
        mock_data = {
            "councils": [
                {
                    "id": "test-rule_council",
                    "name": "テストルール会議体",
                    "officialUrl": "https://example.com/parent_portal",
                    "ministry": "TEST"
                }
            ],
            "meetings": [],
            "scrapingRules": {
                "test-rule_council": {
                    "disallow_self_url": True,
                    "exclude_subpage_url_patterns": ["/sub_excluded/", "bridge_wg"],
                    "exclude_subpage_title_keywords": ["ワーキンググループ", "tax commission"],
                    "require_subpage_url_patterns": ["singi"]
                }
            }
        }

        mock_scraped = {
            "subpageMeetings": [
                {
                    "subpageUrl": "https://example.com/parent_portal",
                    "name": "第1回 テストルール会議体",
                    "materials": [{"name": "資料1", "url": "https://example.com/p1.pdf"}]
                },
                {
                    "subpageUrl": "https://example.com/singi/sub_excluded/m01.html",
                    "name": "第2回 テストルール会議体",
                    "materials": [{"name": "資料2", "url": "https://example.com/p2.pdf"}]
                },
                {
                    "subpageUrl": "https://example.com/singi/valid_wg.html",
                    "name": "第1回 テストルール会議体 ワーキンググループ",
                    "materials": [{"name": "資料3", "url": "https://example.com/p3.pdf"}]
                },
                {
                    "subpageUrl": "https://example.com/news/m04.html",
                    "name": "第3回 テストルール会議体",
                    "materials": [{"name": "資料4", "url": "https://example.com/p4.pdf"}]
                },
                {
                    "subpageUrl": "https://example.com/singi/m05.html",
                    "name": "第4回 テストルール会議体",
                    "extractedDates": ["令和8年5月10日"],
                    "materials": [{"name": "資料5", "url": "https://example.com/p5.pdf"}]
                }
            ]
        }

        target = mock_data["councils"][0]
        added = sync_new_meetings_from_crawl(mock_data, target, mock_scraped)

        self.assertEqual(added, 1, "フィルタを通過した1件のみが追加されること")
        self.assertEqual(len(mock_data["meetings"]), 1)
        self.assertEqual(mock_data["meetings"][0]["name"], "第4回 テストルール会議体")
        self.assertEqual(mock_data["meetings"][0]["officialUrl"], "https://example.com/singi/m05.html")

    def test_zero_council_id_hardcodes_in_crawler(self):
        """crawler.py 内に特定会議体IDのハードコード分岐が一切存在しないこと"""
        import re
        crawler_path = os.path.join(ADMIN_DIR, "crawler.py")
        with open(crawler_path, "r", encoding="utf-8") as f:
            crawler_code = f.read()

        prohibited_councils = [
            "cao-zei_cho", "cao-cstp", "fsa-code_followup",
            "fsa-japan_stewardship", "fsa-stewardship_h28",
            "fsa-stewardship_r01", "fsa-stewardship_r06"
        ]
        for cid in prohibited_councils:
            self.assertNotIn(
                cid, crawler_code,
                f"crawler.py に特定会議体ID '{cid}' がハードコードされています。scraping_rules へ移行してください。"
            )

        pattern = r'''council_id\s*(?:==|in)\s*['"\(\[]'''
        matches = re.findall(pattern, crawler_code)
        self.assertEqual(
            len(matches), 0,
            f"crawler.py に council_id の直接ハードコード分岐が検出されました: {matches}"
        )

    def test_hybrid_generic_index_filtering(self):
        """is_generic_index_url / is_generic_title_text が汎用・省庁別・会議体別設定をハイブリッド適用すること"""
        from crawler import is_generic_index_url, is_generic_title_text

        self.assertTrue(is_generic_index_url("https://example.com/press/index.html"))
        self.assertTrue(is_generic_index_url("https://example.com/sitemap.html"))
        self.assertTrue(is_generic_index_url("https://example.com/other", title="会議開催予定"))
        self.assertTrue(is_generic_title_text("トップページ"))
        self.assertTrue(is_generic_title_text("会議資料詳細"))

        self.assertTrue(is_generic_index_url("https://digital.go.jp/en/something.html", ministry="DIGITAL"))
        self.assertTrue(is_generic_title_text("有識者会議｜デジタル庁", ministry="DIGITAL"))
        self.assertTrue(is_generic_index_url("https://www.fsa.go.jp/strategic_priorities/index.html", ministry="FSA"))
        self.assertTrue(is_generic_title_text("令和8事務年度金融行政方針", ministry="FSA"))
        self.assertTrue(is_generic_title_text("食の安全、を科学する", ministry="FSC"))

        self.assertFalse(is_generic_title_text("食の安全、を科学する", ministry="MOF"))

        rule = {
            "exclude_subpage_url_patterns": ["custom_special_sub/"],
            "exclude_subpage_title_keywords": ["ディスカッション特別セッション"]
        }
        self.assertTrue(is_generic_index_url("https://example.com/custom_special_sub/p1.html", rule=rule))
        self.assertTrue(is_generic_title_text("ディスカッション特別セッション", rule=rule))
        self.assertFalse(is_generic_title_text("第1回 正常な会議タイトル", rule=rule))

    def test_generic_constants_purity(self):
        """crawler_modules/filters.py の汎用定数内に特定省庁・特定会議体パターンが混入していないこと"""
        import re
        crawler_path = os.path.join(ADMIN_DIR, "crawler_modules", "filters.py")
        with open(crawler_path, "r", encoding="utf-8") as f:
            crawler_code = f.read()

        m_nav = re.search(r'COMMON_NAV_KEYWORDS = frozenset\(\{([^}]+)\}\)', crawler_code)
        self.assertIsNotNone(m_nav, "COMMON_NAV_KEYWORDS definition not found")
        nav_str = m_nav.group(1)
        for prohibited in ['外務省後援名義', '赤れんが棟', '法務省の個人情報保護', '法制審議会開催予定表', '能力開発基本調査', '労使関係セミナー', '監査監督機関国際フォーラム', 'IFIAR']:
            self.assertNotIn(prohibited, nav_str, f"COMMON_NAV_KEYWORDS に特定省庁/会議体語句 '{prohibited}' が残存しています")

        m_title = re.search(r'_GENERIC_INDEX_TITLE_KEYWORDS = frozenset\(\{([^}]+)\}\)', crawler_code)
        self.assertIsNotNone(m_title, "_GENERIC_INDEX_TITLE_KEYWORDS definition not found")
        title_str = m_title.group(1)
        for prohibited in ['有識者会議｜警察庁', '食の安全、を科学する', '｜デジタル庁', 'Digital Agency', '金融行政方針', 'The Tax Commission', 'Tax Commission']:
            self.assertNotIn(prohibited, title_str, f"_GENERIC_INDEX_TITLE_KEYWORDS に特定省庁/会議体語句 '{prohibited}' が残存しています")

        m_url = re.search(r"_GENERIC_INDEX_URL_PATTERNS = re\.compile\(\s*r'(.*?)',\s*re\.IGNORECASE\s*\)", crawler_code, re.DOTALL)
        self.assertIsNotNone(m_url, "_GENERIC_INDEX_URL_PATTERNS definition not found")
        url_str = m_url.group(1)
        for prohibited in ['zeicho', 'fiscal_system_council', 'fsc.go.jp/senmon', 'kanbou_library', '14th_congress', 'da.nra.go.jp', 'digital.go.jp', 'strategic_priorities']:
            self.assertNotIn(prohibited, url_str, f"_GENERIC_INDEX_URL_PATTERNS に特定URLパターン '{prohibited}' が残存しています")

        for const_name in ['GENERIC_TITLE_KEYWORDS', 'GENERIC_EXACT_ONLY_KEYWORDS', 'NAV_EXCLUDE_TEXTS']:
            m_const = re.search(rf'{const_name} = frozenset\(\{{([^}}]+)\}}\)', crawler_code)
            self.assertIsNotNone(m_const, f"{const_name} definition not found")
            const_str = m_const.group(1)
            for prohibited in ['総務省の紹介', '令和３年改正個人情報保護法', '原子力規制委員会', '後援名義等の使用許可申請', '赤れんが棟', '法務省の個人情報保護', '法制審議会開催予定表', '能力開発基本調査', '労使関係セミナー', '監査監督機関国際フォーラム', 'IFIAR']:
                self.assertNotIn(prohibited, const_str, f"{const_name} に特定省庁/会議体語句 '{prohibited}' が残存しています")

    def test_rule_driven_material_context_and_watched_ids(self):
        """recover_material_context のルール駆動補完および docs/app.js 初期ウォッチIDのDB一元化検証"""
        from bs4 import BeautifulSoup
        from crawler import recover_material_context

        soup1 = BeautifulSoup('<a href="/councils/kanjikai_dai1/siryou1.pdf">配布資料</a>', 'html.parser')
        self.assertEqual(recover_material_context(soup1.find('a'), initial_name="配布資料"), "幹事会 配布資料")

        soup2 = BeautifulSoup('<a href="/councils/startup_wg/siryou2.pdf">資料</a>', 'html.parser')
        self.assertEqual(recover_material_context(soup2.find('a'), initial_name="資料"), "スタートアップ育成WG 資料")

        custom_rule = {"material_dir_prefix_map": {"custom_tf": "特別タスクフォース"}}
        soup3 = BeautifulSoup('<a href="/meetings/custom_tf_01/doc.pdf">配付資料</a>', 'html.parser')
        self.assertEqual(recover_material_context(soup3.find('a'), initial_name="配付資料", rule=custom_rule), "特別タスクフォース 配付資料")

        app_js_path = os.path.join(os.path.dirname(ADMIN_DIR), "docs", "app.js")
        with open(app_js_path, "r", encoding="utf-8") as f:
            app_js_code = f.read()
        self.assertNotIn("meti-sangyo_kozo", app_js_code, "docs/app.js に廃止済み旧会議体ID 'meti-sangyo_kozo' がハードコードされています")
        self.assertIn("INITIAL_WATCHED_COUNCIL_IDS", app_js_code, "docs/app.js が INITIAL_WATCHED_COUNCIL_IDS を参照していません")

    def test_period_reset_round_allowed_and_past_period_blocked(self):
        """Drop 146: 最新活動期リセット開催回のみ新規許可・年識別子自動付与し過去期掘り返しを遮断すること"""
        council_a = {
            "id": "test-period_reset_wg",
            "ministry": "TEST",
            "name": "テスト開示ワーキング・グループ",
            "officialUrl": "https://example.com/wg/index.html"
        }
        council_b = {
            "id": "test-fiscal_term_wg",
            "ministry": "TEST",
            "name": "テストデジタル研究会",
            "officialUrl": "https://example.com/df/index.html"
        }
        mock_data = {
            "councils": [council_a, council_b],
            "meetings": [
                # council_a: 2022年に第7回、直近期は2026/09/04の第6回、さらに2008年に第1回（かなり古い過去期）
                {
                    "id": "test-period_reset_wg-20260904-006",
                    "councilId": "test-period_reset_wg",
                    "name": "第6回 テスト開示ワーキング・グループ",
                    "date": "2026/09/04",
                    "officialUrl": "https://example.com/wg/shiryou/20260904.html",
                    "materials": [{"name": "資料1", "url": "https://example.com/wg/20260904/01.pdf"}]
                },
                {
                    "id": "test-period_reset_wg-20220324-007",
                    "councilId": "test-period_reset_wg",
                    "name": "金融審議会「テスト開示ワーキング・グループ」(第7回)",
                    "date": "2022/03/24",
                    "officialUrl": "https://example.com/wg/old/20220324.html",
                    "materials": [{"name": "資料1", "url": "https://example.com/wg/20220324/01.pdf"}]
                },
                {
                    "id": "test-period_reset_wg-20190510-004",
                    "councilId": "test-period_reset_wg",
                    "name": "第4回 テスト開示ワーキング・グループ",
                    "date": "2019/05/10",
                    "officialUrl": "https://example.com/wg/old/20190510.html",
                    "materials": [{"name": "資料1", "url": "https://example.com/wg/20190510/01.pdf"}]
                },
                # council_b: 2021年に第1回
                {
                    "id": "test-fiscal_term_wg-20210719-001",
                    "councilId": "test-fiscal_term_wg",
                    "name": "「テストデジタル研究会」(第1回)",
                    "date": "2021/07/19",
                    "officialUrl": "https://example.com/df/old/20210719.html",
                    "materials": [{"name": "資料1", "url": "https://example.com/df/20210719/01.pdf"}]
                },
            ],
            "scrapingRules": {}
        }

        scraped_a = {
            "subpageMeetings": [
                # ① 新期（2026/11/18 第7回・タイトルに年表記なし） -> 許可され (2026年) が自動付与
                {
                    "subpageUrl": "https://example.com/wg/shiryou/20261118.html",
                    "name": "金融審議会「テスト開示ワーキング・グループ」(第7回)",
                    "title": "金融審議会「テスト開示ワーキング・グループ」(第7回)",
                    "extractedDates": ["令和8年11月18日"],
                    "materials": [{"name": "議事次第", "url": "https://example.com/wg/20261118/01.pdf"}]
                },
                # ③ 過去期同回次（2018/04/09 第4回、2019年第4回より過去） -> 掘り返しブロック
                {
                    "subpageUrl": "https://example.com/wg/old/20180409.html",
                    "name": "金融審議会「テスト開示ワーキング・グループ」(第4回)",
                    "title": "金融審議会「テスト開示ワーキング・グループ」(第4回)",
                    "extractedDates": ["平成30年4月9日"],
                    "materials": [{"name": "資料", "url": "https://example.com/wg/20180409/01.pdf"}]
                },
                # ③ 最新活動期（2026/09/04）より1年超古い未登録過去期（2008年第1回） -> ブロック
                {
                    "subpageUrl": "https://example.com/wg/old/20080115.html",
                    "name": "金融審議会「テスト開示ワーキング・グループ」(第1回)",
                    "title": "金融審議会「テスト開示ワーキング・グループ」(第1回)",
                    "extractedDates": ["平成20年1月15日"],
                    "materials": [{"name": "資料", "url": "https://example.com/wg/20080115/01.pdf"}]
                },
            ]
        }
        # 注: council_a には既存第1回を入れておく（過去期掘り返し遮断検証用）
        mock_data["meetings"].append({
            "id": "test-period_reset_wg-20250826-001",
            "councilId": "test-period_reset_wg",
            "name": "第1回 テスト開示ワーキング・グループ",
            "date": "2025/08/26",
            "officialUrl": "https://example.com/wg/shiryou/20250826.html",
            "materials": [{"name": "資料1", "url": "https://example.com/wg/20250826/01.pdf"}]
        })

        added_a = sync_new_meetings_from_crawl(mock_data, council_a, scraped_a)
        self.assertEqual(added_a, 1, "新期第7回のみ追加され、2018年/2008年の過去期は遮断されること")
        added_7 = next(m for m in mock_data["meetings"] if m.get("officialUrl") == "https://example.com/wg/shiryou/20261118.html")
        self.assertEqual(added_7["date"], "2026/11/18")
        self.assertIn("(2026年)", added_7["name"], "年表記のない別期同回次には (2026年) が自動付与されること")

        # ④ 同一サブページ再実行の冪等性検証
        added_a_again = sync_new_meetings_from_crawl(mock_data, council_a, scraped_a)
        self.assertEqual(added_a_again, 0, "再実行時は重複追加 0 件で冪等であること")

        # ② タイトルにすでに「令和8事務年度」がある場合は (2026年) が二重付与されないこと
        scraped_b = {
            "subpageMeetings": [
                {
                    "subpageUrl": "https://example.com/df_2026/shiryou/20261020.html",
                    "name": "「テストデジタル研究会」(令和8事務年度第1回)",
                    "title": "「テストデジタル研究会」(令和8事務年度第1回)",
                    "extractedDates": ["令和8年10月20日"],
                    "materials": [{"name": "資料", "url": "https://example.com/df_2026/01.pdf"}]
                }
            ]
        }
        added_b = sync_new_meetings_from_crawl(mock_data, council_b, scraped_b)
        self.assertEqual(added_b, 1)
        added_df = next(m for m in mock_data["meetings"] if m.get("officialUrl") == "https://example.com/df_2026/shiryou/20261020.html")
        self.assertIn("令和8事務年度", added_df["name"])
        self.assertNotIn("(2026年)", added_df["name"])

    def test_compile_subpage_pattern_repairs_broken_noncapturing_prefix(self):
        """Drop 147: 先頭 ?: 欠損などの不正正規表現を _compile_subpage_pattern が安全に自動修復すること"""
        broken_patterns = [
            r"?:02ryutsu01_|denki_tsusin/02ryutsu01_",
            r"?:/b_menu/shingi/tosho/\d+/index\.html",
            r'href="(?:advisory\d+/advisory\d+\.html)"',
        ]
        samples = [
            "https://www.soumu.go.jp/main_sosiki/joho_tsusin/policyreports/joho_tsusin/denki_tsusin/02ryutsu01_123.html",
            "https://www.mext.go.jp/b_menu/shingi/tosho/142/index.html",
            "https://www.cas.go.jp/jp/seisaku/digital_gyozaikaikaku/advisory1/advisory1.html",
        ]
        for pat, url in zip(broken_patterns, samples):
            compiled = _compile_subpage_pattern({"subpage_discovery_pattern": pat})
            self.assertIsNotNone(compiled, f"Failed to compile/repair: {pat}")
            self.assertRegex(url, compiled)

    def test_strict_subpage_pattern_three_layer_isolation(self):
        """Drop 147: strict_subpage_pattern=True 時に全3層でパターン外URL・他WG混入が遮断されること"""
        parent_url = "https://www8.cao.go.jp/kisei-kaikaku/kisei/meeting/meeting.html"
        rule_gx = {
            "subpage_discovery_pattern": r"kisei-kaikaku/kisei/meeting/wg/(?:\d{4}_\d+)?gx/.*\.html",
            "strict_subpage_pattern": True,
            "extract_from_parent_table": True,
        }
        portal_html = """
        <html><body><table>
          <tr><td>第3回</td><td>2026年5月26日</td><td><a href="wg/2501_05gx/260526/gx03_agenda.html">資料</a></td></tr>
          <tr><td>第28回</td><td>2026年6月29日</td><td><a href="committee/260629/agenda.html">資料</a></td></tr>
          <tr><td>過去</td><td>2021年7月29日</td><td><a href="wg/toushi/20210729/agenda.html">資料</a></td></tr>
        </table></body></html>
        """
        links = extract_actual_subpage_links(portal_html, parent_url, rule=rule_gx)
        self.assertEqual(links, ["https://www8.cao.go.jp/kisei-kaikaku/kisei/meeting/wg/2501_05gx/260526/gx03_agenda.html"])

        rows = _extract_meetings_from_parent_table(portal_html, parent_url, "GX・サステナビリティサブWG", rule=rule_gx)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["subpageUrl"], "https://www8.cao.go.jp/kisei-kaikaku/kisei/meeting/wg/2501_05gx/260526/gx03_agenda.html")

        # 第3層 (sync_new_meetings_from_crawl): 親ポータルフォールバックは保有資料がstrictパターン一致時のみ許可
        kousou_parent = "https://www.cas.go.jp/jp/seisakukaigi/titeki2/tyousakai/kousou/index.html"
        rule_chiiki = {
            "subpage_discovery_pattern": r"(?:chiiki_kachi_wg/dai\d+/gijis(?:h)?idai\.html|chiiki_kachi_wg/pdf/.*\.pdf)",
            "strict_subpage_pattern": True,
        }
        mock_data = {
            "councils": [{"id": "cas-chiiki_test", "ministry": "CAS", "name": "地域価値ワーキンググループ", "url": kousou_parent + "#chiiki"}],
            "meetings": [],
        }
        target = {"id": "cas-chiiki_test", "ministry": "CAS", "name": "地域価値ワーキンググループ", "url": kousou_parent + "#chiiki", "scrapingRule": rule_chiiki}
        scraped = {
            "councilId": "cas-chiiki_test",
            "extractedDates": [],
            "subpageMeetings": [
                {
                    "name": "第10回 地域価値ワーキンググループ",
                    "round": 10,
                    "extractedDates": ["2026/05/13"],
                    "subpageUrl": "https://www.cas.go.jp/jp/seisakukaigi/titeki2/kokusai_hyoujun/gijisidai/dai10/index.html",
                    "materials": [{"name": "資料", "url": "https://www.cas.go.jp/jp/seisakukaigi/titeki2/kokusai_hyoujun/gijisidai/dai10/s1.pdf"}],
                },
                {
                    "name": "2020年 地域価値ワーキンググループ報告書",
                    "round": None,
                    "extractedDates": ["2020/05/14"],
                    "subpageUrl": kousou_parent,
                    "materials": [{"name": "報告書", "url": "https://www.cas.go.jp/jp/seisakukaigi/titeki2/tyousakai/kousou/chiiki_kachi_wg/pdf/houkokusho.pdf"}],
                },
                {
                    "name": "2026年 誤配分資料",
                    "round": None,
                    "extractedDates": ["2026/02/27"],
                    "subpageUrl": kousou_parent,
                    "materials": [{"name": "議事録", "url": "https://www.cas.go.jp/jp/seisakukaigi/titeki2/tyousakai/kousou/2026/dai2/gijiroku.pdf"}],
                },
            ],
        }
        added = sync_new_meetings_from_crawl(mock_data, target, scraped)
        self.assertEqual(added, 1)
        self.assertEqual(len(mock_data["meetings"]), 1)
        self.assertIn("chiiki_kachi_wg/pdf/houkokusho.pdf", mock_data["meetings"][0]["materials"][0]["url"])

    def test_sync_shared_portal_sibling_existing_url_guard(self):
        """Drop 147: 同一親ポータル共有の兄弟会議体が既に保有する個別サブページURLの重複取得が阻止されること"""
        portal = "https://www.cas.go.jp/jp/seisakukaigi/titeki2/tyousakai/kousou/index.html"
        owned_url = "https://www.cas.go.jp/jp/seisakukaigi/titeki2/tyousakai/kousou/2026/dai4/gijishidai.html"
        sib_b_own_url = "https://www.cas.go.jp/jp/seisakukaigi/titeki2/tyousakai/kousou/create_japan_wg2026/dai1/gijishidai.html"
        mock_data = {
            "councils": [
                {"id": "cas-sib_a", "ministry": "CAS", "name": "構想委員会", "url": portal},
                {"id": "cas-sib_b", "ministry": "CAS", "name": "Create Japan WG", "url": portal + "#create_japan"},
            ],
            "meetings": [
                {
                    "id": "cas-sib_a-20260525-004",
                    "councilId": "cas-sib_a",
                    "name": "第4回 構想委員会",
                    "date": "2026/05/25",
                    "officialUrl": owned_url,
                    "manualLock": True,
                    "materials": [{"name": "議事次第", "url": "https://www.cas.go.jp/jp/seisakukaigi/titeki2/tyousakai/kousou/2026/dai4/s1.pdf"}],
                }
            ],
        }
        target_b = {"id": "cas-sib_b", "ministry": "CAS", "name": "Create Japan WG", "url": portal + "#create_japan", "scrapingRule": {}}
        scraped_b = {
            "councilId": "cas-sib_b",
            "extractedDates": [],
            "subpageMeetings": [
                {
                    "name": "第4回 Create Japan WG",
                    "round": 4,
                    "extractedDates": ["2026/05/25"],
                    "subpageUrl": owned_url,
                    "materials": [{"name": "資料", "url": "https://www.cas.go.jp/jp/seisakukaigi/titeki2/tyousakai/kousou/2026/dai4/s1.pdf"}],
                },
                {
                    "name": "第1回 Create Japan WG",
                    "round": 1,
                    "extractedDates": ["2026/06/10"],
                    "subpageUrl": sib_b_own_url,
                    "materials": [{"name": "資料", "url": "https://www.cas.go.jp/jp/seisakukaigi/titeki2/tyousakai/kousou/create_japan_wg2026/dai1/s1.pdf"}],
                },
            ],
        }
        added_b = sync_new_meetings_from_crawl(mock_data, target_b, scraped_b)
        self.assertEqual(added_b, 1)
        b_urls = [m["officialUrl"] for m in mock_data["meetings"] if m["councilId"] == "cas-sib_b"]
        self.assertEqual(b_urls, [sib_b_own_url])


def run_tests():
    print("==================================================")
    print(" クロールデータ保護・回帰テスト (test_crawler_regression.py)")
    print("==================================================")
    suite = unittest.TestLoader().loadTestsFromTestCase(TestCrawlerManualLockProtection)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    if result.wasSuccessful():
        print("\n[PASS] すべてのクロール回帰テストに合格しました。手動登録データは完全に保護されています。")
        return True
    else:
        print("\n[FAIL] クロール回帰テストで不一致・不合格が検出されました。")
        return False


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
