#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
クローラー基盤の重大バグ修正・誤判定防止・正規化 単体テストスイート (test_crawler_foundation.py)
- CR-1: clean_html_for_dates のスキップリンク誤認識遮断と本文保護
- CR-2: _sort_subpage_urls_by_recency および _is_parent_or_nav_url による最新優先・親一覧除外
- CR-4: GENERIC_TITLE_KEYWORDS 拡充と extract_page_title の汎用小見出しスキップ
- CR-18〜CR-20: safe_emit_log 例外保護、共通ナビ・組織常設資料除外ガード
- CR-46: normalize_text の康煕部首・CJK部首補助・全角英数正規化
"""

import unittest
import sys
import os
import io
from bs4 import BeautifulSoup

# admin モジュールへのパスを追加
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "admin")))
from utils import setup_win32_utf8
setup_win32_utf8()

from crawler import (
    is_preliminary_notice_page,
    clean_html_for_dates,
    extract_clean_dates_from_html,
    _sort_subpage_urls_by_recency,
    _is_parent_or_nav_url,
    extract_page_title,
    GENERIC_TITLE_KEYWORDS,
    safe_emit_log,
    extract_actual_subpage_links,
    normalize_text,
    clean_meeting_title,
    is_generic_title_text,
    is_generic_index_url
)


class TestCrawlerFoundation(unittest.TestCase):
    """クローラー基盤改善・正規化・ナビ除外ロジックの単体テスト"""

    def test_cr1_clean_html_for_dates_preserves_body_with_skiplinks(self):
        """CR-1: スキップリンクが存在しても本文が破棄されず、日付が正常に抽出されること"""
        sample_html = """
        <!DOCTYPE html>
        <html>
        <head><title>総務省｜地方制度調査会</title></head>
        <body>
            <a id="jumpToContents" href="#contents">本文へ移動</a>
            <a id="jumpToNavi" href="#navi">ナビゲーションへ移動</a>
            <div id="header">
                <h1>総務省ポータル</h1>
            </div>
            <div id="main_contents" class="contentsBody">
                <h2>第33次地方制度調査会総会</h2>
                <p>開催日: 2026年9月17日（木曜日）</p>
                <p>次回開催予定: 2026年10月20日</p>
                <p>過去開催: 令和5年12月21日</p>
            </div>
            <div id="footer">
                <p>Copyright © Ministry of Internal Affairs and Communications</p>
            </div>
        </body>
        </html>
        """
        cleaned = clean_html_for_dates(sample_html)
        self.assertNotIn("jumpToContents", cleaned)
        self.assertIn("第33次地方制度調査会総会", cleaned)

        # 日付抽出テスト
        dates = extract_clean_dates_from_html(sample_html)
        self.assertIn("2026年9月17日", dates)
        self.assertIn("2026年10月20日", dates)
        self.assertIn("令和5年12月21日", dates)

    def test_cr2_sort_subpage_urls_by_recency(self):
        """CR-2: URL 内の数字（回次・年度・番号）を元に降順（最新優先）でソートされること"""
        urls = [
            "https://www.meti.go.jp/shingikai/energy/001.html",
            "https://www.meti.go.jp/shingikai/energy/025.html",
            "https://www.meti.go.jp/shingikai/energy/003.html",
            "https://www.meti.go.jp/shingikai/energy/010.html",
        ]
        sorted_urls = _sort_subpage_urls_by_recency(urls)
        expected = [
            "https://www.meti.go.jp/shingikai/energy/025.html",
            "https://www.meti.go.jp/shingikai/energy/010.html",
            "https://www.meti.go.jp/shingikai/energy/003.html",
            "https://www.meti.go.jp/shingikai/energy/001.html",
        ]
        self.assertEqual(sorted_urls, expected)

    def test_cr2_is_parent_or_nav_url(self):
        """CR-2: ターゲットURLの上位一覧や親インデックスが除外判定されること"""
        target_url = "https://www.meti.go.jp/shingikai/energy_environment/plastic_bottle/index.html"

        # 親ディレクトリのインデックスや共通トップは除外対象
        self.assertTrue(_is_parent_or_nav_url("https://www.meti.go.jp/shingikai/index.html", target_url))
        self.assertTrue(_is_parent_or_nav_url("https://www.meti.go.jp/shingikai/energy_environment/index.html", target_url))
        self.assertTrue(_is_parent_or_nav_url(target_url, target_url))

        # 個別開催回（サブページ）は除外されないこと
        self.assertFalse(_is_parent_or_nav_url("https://www.meti.go.jp/shingikai/energy_environment/plastic_bottle/001.html", target_url))
        self.assertFalse(_is_parent_or_nav_url("https://www.meti.go.jp/shingikai/energy_environment/plastic_bottle/002.html", target_url))

    def test_cr4_extract_page_title_skips_generic_subheadings(self):
        """CR-4: <h3>開催日</h3> などの小見出しをスキップし、本物の会議名見出しタグを取得できること"""
        sample_html = """
        <!DOCTYPE html>
        <html>
        <head><title>プラスチック製容器包装検討会 開催日</title></head>
        <body>
            <div id="contents">
                <h3>開催日</h3>
                <p>2026年9月1日</p>
                <h2>第1回 プラスチック製容器包装に関する検討会</h2>
                <h3>配付資料一覧</h3>
                <ul>
                    <li><a href="shiryo1.pdf">資料1</a></li>
                </ul>
            </div>
        </body>
        </html>
        """
        soup = BeautifulSoup(sample_html, 'html.parser')
        title = extract_page_title(soup)
        self.assertEqual(title, "第1回 プラスチック製容器包装に関する検討会")

    def test_cr4_generic_title_keywords_expansion(self):
        """CR-4: GENERIC_TITLE_KEYWORDS に小見出しキーワードが含まれていること"""
        required_keywords = ['開催日', '開催日時', '開催期間', '議事次第等', '資料一覧', '配付資料等', '配布資料等']
        for kw in required_keywords:
            self.assertIn(kw, GENERIC_TITLE_KEYWORDS)

    def test_cr18_emit_stdout_safety(self):
        """CR-18: stdout が OSError や UnicodeEncodeError を投げても safe_emit_log() が例外を上位へ伝播させないこと"""
        class BrokenStdout(io.StringIO):
            def write(self, s):
                raise OSError(22, "Invalid argument")

        orig_stdout = sys.stdout
        try:
            sys.stdout = BrokenStdout()
            safe_emit_log("テスト出力 📦 絵文字含む")
        finally:
            sys.stdout = orig_stdout

    def test_cr19_common_nav_exclusion(self):
        """CR-19: 共通ナビ・広報リンク（施策紹介、オンライン利用率引上げ等）がサブページ候補から確実に除外されること"""
        html = """
        <html><body>
          <a href="/shisaku/123.html">施策紹介</a>
          <a href="/online/456.html">オンライン利用率引上げ</a>
          <a href="/links/789.html">関連リンク</a>
          <a href="/pr/pamphlet.html">パンフレット</a>
          <a href="/meeting/session/001.html">第1回 委員会</a>
        </body></html>
        """
        base_url = "https://www.mhlw.go.jp/stf/shingi/test.html"
        candidates = extract_actual_subpage_links(html, base_url)

        self.assertNotIn("https://www.mhlw.go.jp/shisaku/123.html", candidates)
        self.assertNotIn("https://www.mhlw.go.jp/online/456.html", candidates)
        self.assertNotIn("https://www.mhlw.go.jp/links/789.html", candidates)
        self.assertNotIn("https://www.mhlw.go.jp/pr/pamphlet.html", candidates)
        self.assertIn("https://www.mhlw.go.jp/meeting/session/001.html", candidates)

    def test_cr20_organization_doc_exclusion(self):
        """CR-20: 組織常設資料（設置要綱、委員名簿等）が開催回サブページとして抽出されないこと"""
        html = """
        <html><body>
          <a href="/about/youkou.html">設置要綱</a>
          <a href="/about/meibo.html">委員名簿</a>
          <a href="/about/kitei.html">運営規程</a>
          <a href="/meeting/dai2kai.html">第2回 会議</a>
        </body></html>
        """
        base_url = "https://www.cas.go.jp/jp/seisaku/test/index.html"
        candidates = extract_actual_subpage_links(html, base_url)

        self.assertNotIn("https://www.cas.go.jp/about/youkou.html", candidates)
        self.assertNotIn("https://www.cas.go.jp/about/meibo.html", candidates)
        self.assertNotIn("https://www.cas.go.jp/about/kitei.html", candidates)
        self.assertIn("https://www.cas.go.jp/meeting/dai2kai.html", candidates)

    def test_cr46_normalize_text_kangxi_and_supplements(self):
        """CR-46: 康煕部首およびCJK部首補助・全角英数が通常の標準文字へ正しく変換されること"""
        kangxi_samples = {
            '⼈⼯知能': '人工知能',
            '⽂化審議会': '文化審議会',
            '１２⽉２７⽇': '12月27日',
            '⾷品安全': '食品安全',
            '地域課題解決⽀援': '地域課題解決支援',
            '在り⽅': '在り方',
            '⾒直し': '見直し',
            '動物⽤医薬品': '動物用医薬品',
            '再⽣医療': '再生医療',
            '⾻⼦': '骨子',
            '意⾒募集': '意見募集',
            '中期⽬標': '中期目標',
        }
        for bad_str, expected in kangxi_samples.items():
            normalized = normalize_text(bad_str)
            self.assertEqual(normalized, expected, f"康煕部首 '{bad_str}' が '{expected}' に正規化されませんでした (結果: '{normalized}')")

        cjk_supp = '国⺠の健康の増進'
        self.assertEqual(normalize_text(cjk_supp), '国民の健康の増進')

        fullwidth_samples = {
            'ＡＩ戦略本部': 'AI戦略本部',
            'ＷＧ第１回': 'WG第1回',
            '（ＰＤＦ／１００ＫＢ）': '(PDF/100KB)',
        }
        for bad_str, expected in fullwidth_samples.items():
            self.assertEqual(normalize_text(bad_str), expected)

    def test_notice_and_correction_page_exclusion(self):
        """資料訂正告知および単独報告書公表ページの除外判定検証"""
        # 訂正告知・正誤表（除外されるべき）
        self.assertTrue(is_preliminary_notice_page(
            "https://www.mof.go.jp/sample/material/20260212164807.html",
            "「関税・外国為替等審議会 外国為替等分科会 資料(令和7年12月12日開催)」を一部訂正しました"
        ))
        self.assertTrue(is_preliminary_notice_page(
            "https://www.example.go.jp/notice.html",
            "配付資料の一部訂正について"
        ))
        # 報告書公表の報道発表（回次なし・除外されるべき）
        self.assertTrue(is_preliminary_notice_page(
            "https://www.fsa.go.jp/news/22/singi/20101217-6.html",
            "「「金融庁・開示制度ワーキング・グループ報告」～ 英文開示の範囲拡大について ～ 」の公表について"
        ))
        # 正規の開催回（除外されてはならない）
        self.assertFalse(is_preliminary_notice_page(
            "https://www.cao.go.jp/sample/014/index.html",
            "第14回 人工知能(AI)技術の利用と消費者問題に関する専門調査会"
        ))

    def test_agenda_title_extraction_and_generic_index_exclusion(self):
        """Drop 146: 「議事次第」末尾除去・単独汎用見出しスキップ・_index.html 除外の検証"""
        fsa_html = """
        <html><head><title>金融審議会「ディスクロージャーワーキング・グループ」（第７回）議事次第：金融庁</title></head>
        <body><h1>金融審議会「ディスクロージャーワーキング・グループ」(第7回)議事次第</h1></body></html>
        """
        soup = BeautifulSoup(fsa_html, "html.parser")
        extracted = extract_page_title(soup, fallback_url="")
        self.assertEqual(extracted, "金融審議会「ディスクロージャーワーキング・グループ」(第7回)")
        self.assertEqual(
            clean_meeting_title("金融審議会「ディスクロージャーワーキング・グループ」(第7回)議事次第"),
            "金融審議会「ディスクロージャーワーキング・グループ」(第7回)"
        )

        # 単独の「議事次第」等を含む見出しは汎用タイトルとしてスキップされること
        skip_html = """
        <html><head><title>第1回 テスト研究会：金融庁</title></head>
        <body><h2>議事次第</h2><h3>資料一覧</h3><p>本文</p></body></html>
        """
        soup_skip = BeautifulSoup(skip_html, "html.parser")
        self.assertEqual(extract_page_title(soup_skip, fallback_url=""), "第1回 テスト研究会")

        for generic_kw in ("議事次第", "配付資料", "配布資料"):
            self.assertTrue(is_generic_title_text(generic_kw), f"'{generic_kw}' は汎用タイトル判定されること")

        self.assertTrue(is_generic_index_url("https://www.fsa.go.jp/singi/singi_kinyu/dai1/dai1_index.html"))
        self.assertTrue(is_generic_index_url("https://www.fsa.go.jp/singi/singi_kinyu/dai2/dai2_index.htm"))
        self.assertFalse(is_generic_index_url("https://www.fsa.go.jp/singi/singi_kinyu/disclosure_wg/shiryou/20261118.html"))

    def test_gnavi_ref_and_ppc_revision_exclusion(self):
        """Drop 157: グローバルナビ ?ref=gnavi URL および PPC 改正個人情報保護法特集ページの除外検証"""
        self.assertTrue(is_generic_index_url("https://www.ppc.go.jp/personalinfo/legal/r8kaiseihogohou?ref=gnavi"))
        self.assertTrue(is_generic_index_url("https://www.ppc.go.jp/news/r3kaiseihou_feature?ref=gnavi"))
        self.assertTrue(is_generic_index_url(
            "https://www.ppc.go.jp/personalinfo/legal/r8kaiseihogohou/",
            title="令和8年 改正個人情報保護法について",
            ministry="PPC"
        ))
        self.assertTrue(is_generic_index_url(
            "https://www.ppc.go.jp/news/r3kaiseihou_feature/",
            title="改正個人情報保護法について",
            ministry="PPC"
        ))
        self.assertFalse(is_generic_index_url(
            "https://www.ppc.go.jp/files/pdf/260916_gijishidai.html",
            title="第5回 生成AIと個人情報保護に関する専門委員会",
            ministry="PPC"
        ))

    def test_no_crawler_module_shadowing(self):
        """crawler.py に crawler_modules 全7サブモジュールの重複定義が無いこと"""
        import ast
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        crawler_src = (root / "admin" / "crawler.py").read_text(encoding="utf-8")
        c_tree = ast.parse(crawler_src)
        c_names = set()
        for node in c_tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                c_names.add(node.name)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        c_names.add(target.id)

        mod_names = set()
        for mod_file in (
            "filters.py", "extractors.py", "host_manager.py",
            "fetcher.py", "parent_parser.py", "date_parser.py",
            "session.py", "sync_engine.py", "news_portal.py",
        ):
            m_src = (root / "admin" / "crawler_modules" / mod_file).read_text(encoding="utf-8")
            m_tree = ast.parse(m_src)
            for node in m_tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    mod_names.add(node.name)
                elif isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            mod_names.add(target.id)

        overlaps = sorted(c_names & mod_names)
        self.assertEqual(overlaps, [], f"Shadowed definitions found in admin/crawler.py: {overlaps}")

    def test_shared_mutable_config_dicts_identity(self):
        """crawler が参照する共有辞書が crawler_modules 側と同一オブジェクトであること"""
        import crawler as crawler_mod
        filters_mod = sys.modules[crawler_mod.is_generic_index_url.__module__]
        extractors_mod = sys.modules[crawler_mod.recover_material_context.__module__]
        host_mod = sys.modules[crawler_mod._build_other_ministry_domains_map.__module__]
        fetcher_mod = sys.modules[crawler_mod.fetch_url.__module__]
        self.assertIs(crawler_mod.MINISTRY_DOMAINS, filters_mod.MINISTRY_DOMAINS)
        self.assertIs(crawler_mod._MINISTRY_EXCLUSIONS_MAP, filters_mod._MINISTRY_EXCLUSIONS_MAP)
        self.assertIs(crawler_mod._MATERIAL_DIR_PREFIX_MAP, extractors_mod._MATERIAL_DIR_PREFIX_MAP)
        self.assertIs(crawler_mod._OTHER_MINISTRY_DOMAINS_MAP, host_mod._OTHER_MINISTRY_DOMAINS_MAP)
        self.assertIs(crawler_mod.HOST_RATE_LIMITS, fetcher_mod.HOST_RATE_LIMITS)
        self.assertIs(crawler_mod._LAST_REQUEST_TIME_BY_HOST, fetcher_mod._LAST_REQUEST_TIME_BY_HOST)
        self.assertIs(crawler_mod._RUN_HTML_CACHE, fetcher_mod._RUN_HTML_CACHE)

    def test_merged_drifted_functions(self):
        """統合済み3関数の最新仕様が crawler_modules 経由で正常動作すること"""
        import crawler as crawler_mod
        other_map = crawler_mod._build_other_ministry_domains_map({
            "A": ["a.go.jp"],
            "B": ["b.go.jp"],
        })
        self.assertIsInstance(other_map, dict)
        self.assertEqual(other_map["A"], ("b.go.jp",))
        self.assertEqual(other_map["B"], ("a.go.jp",))

        self.assertEqual(
            crawler_mod._extract_date_from_url("https://example.go.jp/kai20200731.html"),
            "2020/07/31",
        )
        self.assertFalse(
            crawler_mod.is_preliminary_notice_page(
                "https://example.go.jp/index.html",
                "第1回 資料を一部訂正しました",
                check_generic=False,
            )
        )
        self.assertTrue(
            crawler_mod.is_preliminary_notice_page(
                "https://example.go.jp/index.html",
                "資料を一部訂正しました",
                check_generic=False,
            )
        )

    def test_no_internal_dual_import_boilerplate(self):
        """admin/ および testing/ に内部モジュールの二重 import (try/except ImportError) が残っていないこと"""
        import ast
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        internal_prefixes = ("admin.", "utils", "crawler", "discovery", "db.", "io_helpers", "llm.", "tools.")
        offenders = []
        for sub in ("admin", "testing"):
            for py_path in sorted((root / sub).rglob("*.py")):
                tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Try):
                        for h in node.handlers:
                            if h.type and ast.unparse(h.type) in (
                                "ImportError", "ModuleNotFoundError", "(ImportError, ModuleNotFoundError)"
                            ):
                                seg = ast.unparse(node)
                                if any(k in seg for k in internal_prefixes):
                                    offenders.append(f"{py_path.relative_to(root)}:{node.lineno}")
        self.assertEqual(offenders, [], f"Internal dual-import fallbacks found: {offenders}")

    def test_migrated_legacy_helpers(self):
        """R-8 移設後の utils.scan_dataset_kangxi_stats と crawler_modules.filters.is_junk_meeting が動作すること"""
        from utils import scan_dataset_kangxi_stats
        from crawler_modules.filters import is_junk_meeting
        stats = scan_dataset_kangxi_stats({"councils": [{"name": "⾦融審議会"}], "meetings": []})
        self.assertEqual(stats["councils"], 1)
        self.assertEqual(stats["total"], 1)
        is_junk, _ = is_junk_meeting({"name": "委員名簿", "councilId": "fsa-test", "date": "2026/01/01"})
        self.assertTrue(is_junk)
        is_junk_ok, _ = is_junk_meeting({"name": "第1回 テスト会議", "councilId": "fsa-test", "date": "2026/01/01"})
        self.assertFalse(is_junk_ok)

    def test_date_parser_and_session_extracted_modules(self):
        """RF-4: 分離された date_parser.py および session.py が単独で動作し互換再エクスポートされること"""
        from crawler_modules import date_parser, parent_parser, session
        self.assertIs(parent_parser.extract_clean_dates_from_html, date_parser.extract_clean_dates_from_html)
        self.assertIs(parent_parser.validate_and_normalize_date, date_parser.validate_and_normalize_date)
        self.assertIs(parent_parser.extract_session_numbers, date_parser.extract_session_numbers)
        self.assertEqual(date_parser.validate_and_normalize_date("2026/12/01"), "2026/12/01")
        self.assertIsNone(date_parser.validate_and_normalize_date("2099/01/01"))
        self.assertIn(12, date_parser.extract_session_numbers("第１２回 会議資料"))
        dates = date_parser.extract_clean_dates_from_html(
            "<main><p>更新日: 2024年1月1日</p><p>開催日: 令和8年12月15日</p></main>"
        )
        self.assertEqual(dates, ["令和8年12月15日"])

        mock_data = {
            "councils": [
                {"id": "c-old", "isNewlyDiscovered": True, "discoveredAt": "2026/12/01 00:00"},
                {"id": "c-keep", "isNewlyDiscovered": True, "discoveredAt": "2026/12/20 00:00"},
            ],
            "meetings": [
                {"id": "m-old", "councilId": "c-old", "isNewlyDiscovered": True},
                {"id": "m-other", "councilId": "c-other", "isNewlyDiscovered": True},
            ],
        }
        rm, rc = session.reset_newly_discovered_flags(
            mock_data,
            db_path="nonexistent_test.db",
            partial_cids={"c-old", "c-keep"},
            prev_last_crawl="2026/12/10 00:00",
        )
        self.assertEqual((rm, rc), (1, 1))
        self.assertFalse(mock_data["councils"][0]["isNewlyDiscovered"])
        self.assertTrue(mock_data["councils"][1]["isNewlyDiscovered"])
        self.assertFalse(mock_data["meetings"][0]["isNewlyDiscovered"])
        self.assertTrue(mock_data["meetings"][1]["isNewlyDiscovered"])

    def test_ministry_registry_ssot_and_dynamic_domain_map(self):
        """RF-1: ministry_registry の動的ドメイン逆引き（外局優先・パス判定）および共通キーワード SSoT 検証"""
        import ministry_registry as mr
        from crawler_modules import news_portal
        from discovery_modules import noise_filters, pipeline_helpers

        # キーワードの単一ソース参照同一性
        self.assertIs(news_portal.NEWS_MEETING_KEYWORDS, mr.NEWS_MEETING_KEYWORDS)
        self.assertIs(news_portal.NEWS_NAV_EXCLUDES, mr.NEWS_NAV_EXCLUDES)
        self.assertIs(news_portal.DOMAIN_TO_MINISTRY, mr.DOMAIN_TO_MINISTRY)
        self.assertIs(noise_filters.SUB_COUNCIL_KEYWORDS, mr.SUB_COUNCIL_KEYWORDS)
        self.assertIs(pipeline_helpers.SUB_COUNCIL_KEYWORDS, mr.SUB_COUNCIL_KEYWORDS)

        # 動的マップ構築: 共有ドメインは親省庁、固有サブドメインは外局へ解決
        built = mr.build_domain_to_ministry_map({
            "METI": {"domains": ["meti.go.jp"]},
            "ANRE": {"domains": ["enecho.meti.go.jp", "meti.go.jp"]},
            "NEWAG": {"domains": ["newag.example.go.jp"]},
        })
        self.assertEqual(built["meti.go.jp"], "METI")
        self.assertEqual(built["www.enecho.meti.go.jp"], "ANRE")
        self.assertEqual(built["newag.example.go.jp"], "NEWAG")
        self.assertEqual(built["www.newag.example.go.jp"], "NEWAG")

        # パスプレフィックス優先解決
        self.assertEqual(mr.infer_ministry_from_url("https://www.moj.go.jp/isa/12_00231.html", "MOJ"), "ISA")
        self.assertEqual(mr.infer_ministry_from_url("https://www.mext.go.jp/sports/b_menu/news/index.htm", "MEXT"), "JSA")
        self.assertEqual(mr.infer_ministry_from_url("https://www.mod.go.jp/atla/houdou.html", "MOD"), "ATLA")
        self.assertEqual(mr.infer_ministry_from_url("https://www.mlit.go.jp/kankocho/news.html", "MLIT"), "JTA")
        self.assertEqual(mr.infer_ministry_from_url("https://www.chusho.meti.go.jp/koukai/001.html", "METI"), "SMEA")

    def test_parallel_link_health_check_and_cache(self):
        """RF-5: check_link_health のホスト別直列×異ホスト並列ワーカーとキャッシュ動作をオフライン検証"""
        import tempfile
        from pathlib import Path
        from unittest.mock import MagicMock, patch
        import suites.syntax_and_links as sl

        fake_resp = MagicMock()
        fake_resp.status = 200
        fake_resp.__enter__.return_value = fake_resp
        fake_resp.__exit__.return_value = False

        with tempfile.TemporaryDirectory() as tmpdir:
            fake_root = Path(tmpdir)
            (fake_root / "testing").mkdir()
            urls = [
                "https://host-a.example.go.jp/1.html",
                "https://host-a.example.go.jp/2.html",
                "https://host-b.example.go.jp/1.html",
            ]
            with patch.object(sl, "PROJECT_ROOT", str(fake_root)), \
                 patch("urllib.request.urlopen", return_value=fake_resp) as mock_open, \
                 patch("time.sleep"):
                ok1 = sl.check_link_health(explicit_urls=urls)
                self.assertTrue(ok1)
                self.assertEqual(mock_open.call_count, 3)

                # 2回目はキャッシュヒットにより実通信 0 回
                mock_open.reset_mock()
                ok2 = sl.check_link_health(explicit_urls=urls)
                self.assertTrue(ok2)
                self.assertEqual(mock_open.call_count, 0)


if __name__ == "__main__":
    unittest.main()
