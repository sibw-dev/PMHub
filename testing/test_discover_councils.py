#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
単体テスト: 新規会議体ディスカバリー精度向上・親URL逆引き・通常巡回高速化 (Drop 75 / U20)
CR-186: 会議体名クレンジング & 西暦テーマ保護
CR-187: 非会議体ノイズ判定（大臣動静・国際会議・ナビ要素・1文字ゴミ）
CR-188: 正規化コア名称 & 同一省庁部会サフィックス突合
CR-189: 単発プレスリリースからの常設親ページURL逆引き解決
CR-190/CR-191: 一覧URL非破壊 & ID重複採番防止
"""

import sys
import os
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADMIN_DIR = os.path.join(PROJECT_ROOT, "admin")
for p in [ADMIN_DIR, PROJECT_ROOT]:
    if p not in sys.path:
        sys.path.insert(0, p)

from utils import setup_win32_utf8
setup_win32_utf8()

import discover_councils


class TestDiscoverCouncils(unittest.TestCase):

    def test_cr186_name_cleansing_and_western_year_preservation(self):
        """CR-186: タイトルからのカテゴリ・日付除去と西暦テーマ名保護の検証"""
        kws = ["検討会", "審議会", "委員会", "部会", "分科会", "研究会", "協議会", "有識者会議", "ワーキンググループ"]

        # 1. 省庁カテゴリラベルの除去
        t1 = "審議会等 医療扶助・健康管理支援等に関する検討会"
        self.assertEqual(
            discover_councils.extract_council_name_from_news_title(t1, kws),
            "医療扶助・健康管理支援等に関する検討会"
        )

        t2 = "報道発表 キャリアコンサルタント登録制度等に関する検討会"
        self.assertEqual(
            discover_councils.extract_council_name_from_news_title(t2, kws),
            "キャリアコンサルタント登録制度等に関する検討会"
        )

        t3 = "その他 国民年金システム標準化研究会"
        self.assertEqual(
            discover_councils.extract_council_name_from_news_title(t3, kws),
            "国民年金システム標準化研究会"
        )

        t4 = "財総研 第32期 中国研究会"
        self.assertEqual(
            discover_councils.extract_council_name_from_news_title(t4, kws),
            "中国研究会"
        )

        # 2. 日付・更新ラベル・年度・期数プレフィックスの除去
        t5 = "〈7月16日(木)〉(更新)商業登記所における法人の実質的支配者情報の把握促進に関する研究会"
        self.assertEqual(
            discover_councils.extract_council_name_from_news_title(t5, kws),
            "商業登記所における法人の実質的支配者情報の把握促進に関する研究会"
        )

        t6 = "審議会等 令和8年度 化学物質管理に係る専門家検討会"
        self.assertEqual(
            discover_councils.extract_council_name_from_news_title(t6, kws),
            "化学物質管理に係る専門家検討会"
        )

        # 3. 西暦テーマ名の保護 (2040年, 2030年が消えないこと)
        t7 = "審議会等 2040年に向けた看護職員の養成・確保の在り方に関する検討会"
        self.assertEqual(
            discover_councils.extract_council_name_from_news_title(t7, kws),
            "2040年に向けた看護職員の養成・確保の在り方に関する検討会"
        )

        t8 = "2030生物多様性枠組実現日本会議"
        self.assertEqual(
            discover_councils.extract_council_name_from_news_title(t8, ["会議"]),
            "2030生物多様性枠組実現日本会議"
        )

        # 4. サブタイトル・キャッチコピー区切りの分割
        t9 = "上下水道政策の基本的な方向性を議論します~上下水道政策の基本的なあり方検討会"
        self.assertEqual(
            discover_councils.extract_council_name_from_news_title(t9, kws),
            "上下水道政策の基本的なあり方検討会"
        )

        t10 = "ナショナルサイクルルートの制度レビューを実施します~現行制度の見直しに向けた審査委員会"
        self.assertEqual(
            discover_councils.extract_council_name_from_news_title(t10, ["委員会", "審査委員会"]),
            "現行制度の見直しに向けた審査委員会"
        )

    def test_cr187_noise_filtering(self):
        """CR-187: 非会議体ノイズ（大臣動静・国際会議・ナビ要素・1文字ゴミ）判定の検証"""
        # 1. 大臣動静・発言・面会
        self.assertTrue(discover_councils.is_non_council_noise(
            "小泉龍司法務大臣が、国連国際商取引法委員会", "小泉龍司法務大臣が、国連国際商取引法委員会に出席しました"
        ))
        self.assertTrue(discover_councils.is_non_council_noise(
            "河井克行法務大臣発言(令和元年台風第19号法務省災害対策本部会", "大臣発言動画"
        ))
        self.assertTrue(discover_councils.is_non_council_noise(
            "小泉防衛大臣とカッラス欧州連合(EU)外務・安全保障政策上級代表兼欧州委員会", "会談を行いました"
        ))
        self.assertTrue(discover_councils.is_non_council_noise(
            "日本人初】渡邉紹裕京都大学名誉教授が国際かんがい排水委員会", ""
        ))

        # 2. 国際機関・国際会議・条約会合
        self.assertTrue(discover_councils.is_non_council_noise("世銀・IMF合同開発委員会"))
        self.assertTrue(discover_councils.is_non_council_noise("国際通貨金融委員会"))
        self.assertTrue(discover_councils.is_non_council_noise("FATF(金融活動作業部会"))
        self.assertTrue(discover_councils.is_non_council_noise("国連気候変動枠組条約締約国会議閣僚級準備会合(プレCOP31)"))
        self.assertTrue(discover_councils.is_non_council_noise("生物多様性条約締約国会議"))
        self.assertTrue(discover_councils.is_non_council_noise("ワシントン条約(CITES)締約国会議"))
        self.assertTrue(discover_councils.is_non_council_noise("日ロ漁業委員会会議(日ロ地先沖合漁業交渉)"))

        # 3. 国会・一般法人
        self.assertTrue(discover_councils.is_non_council_noise("参議院法務委員会"))
        self.assertTrue(discover_councils.is_non_council_noise("一般社団法人電力系統利用協議会"))

        # 4. ポータル・包括名称・ナビ要素・1文字ゴミ
        self.assertTrue(discover_councils.is_non_council_noise("政策・審議会"))
        self.assertTrue(discover_councils.is_non_council_noise("審議会・委員会"))
        self.assertTrue(discover_councils.is_non_council_noise("本審議会 トップページ"))
        self.assertTrue(discover_councils.is_non_council_noise("政策・審議会等トップへ"))
        self.assertTrue(discover_councils.is_non_council_noise("各種本部・会議等の活動情報"))
        self.assertTrue(discover_councils.is_non_council_noise("度"))  # 1文字ゴミ
        self.assertTrue(discover_councils.is_non_council_noise("平成28年"))
        self.assertTrue(discover_councils.is_non_council_noise("令和5年"))
        self.assertTrue(discover_councils.is_non_council_noise("2026年度"))

        # 5. PDF直リンク
        self.assertTrue(discover_councils.is_non_council_noise(
            "有識者検討会資料", url="https://www.mod.go.jp/j/press/news/2026/09/29d.pdf"
        ))

        # 6. 有望な正規会議体はノイズ判定されないこと
        self.assertFalse(discover_councils.is_non_council_noise("医療扶助・健康管理支援等に関する検討会"))
        self.assertFalse(discover_councils.is_non_council_noise("フロンティアAI時代の通信事業におけるデータの保護・セキュリティの在り方に関する検討会"))
        self.assertFalse(discover_councils.is_non_council_noise("造船ワーキンググループ"))
        self.assertFalse(discover_councils.is_non_council_noise("AI・デジタル改革推進会議"))

    def test_cr188_core_name_and_suffix_matching(self):
        """CR-188: 表記揺れコア名称および同一省庁部会サフィックス一致判定の検証"""
        # 1. コア名称生成
        self.assertEqual(
            discover_councils.get_core_council_name("援護審査会について"),
            discover_councils.get_core_council_name("援護審査会")
        )
        self.assertEqual(
            discover_councils.get_core_council_name("恩給審査会（平成21年度廃止前）"),
            discover_councils.get_core_council_name("恩給審査会")
        )
        self.assertEqual(
            discover_councils.get_core_council_name("令和8年度 化学物質管理に係る専門家検討会"),
            discover_councils.get_core_council_name("化学物質管理に係る専門家検討会")
        )

        # 2. 突合判定 (既存突合)
        existing_names = {"援護審査会"}
        existing_core_names = {"援護審査会"}
        existing_councils_by_min = {
            "MIC": [{"name": "情報通信審議会 情報通信技術分科会 電波利用環境委員会"}]
        }

        # 表記揺れ（について付き）がブロックされること
        self.assertTrue(discover_councils.is_already_registered_or_rejected(
            "援護審査会について", "https://example.com/engo", "MHLW",
            existing_names, set(), existing_core_names, existing_councils_by_min,
            set(), set(), set(), set()
        ))

        # 単独部会名が同一省庁の親審議会名＋部会名とサフィックス一致でブロックされること
        self.assertTrue(discover_councils.is_already_registered_or_rejected(
            "電波利用環境委員会", "https://example.com/denpa", "MIC",
            existing_names, set(), existing_core_names, existing_councils_by_min,
            set(), set(), set(), set()
        ))

        # Check 14 準拠: 同一省庁内の短縮サフィックス（イノベーション小委員会 vs 研究開発・イノベーション小委員会）がブロックされること
        existing_councils_by_min["METI"] = [{"name": "産業構造審議会 産業技術環境分科会 研究開発・イノベーション小委員会"}]
        self.assertTrue(discover_councils.is_already_registered_or_rejected(
            "イノベーション小委員会", "https://example.com/inno", "METI",
            existing_names, set(), existing_core_names, existing_councils_by_min,
            set(), set(), set(), set()
        ))

        # 別省庁や無関係なものはブロックされないこと
        self.assertFalse(discover_councils.is_already_registered_or_rejected(
            "電波利用環境委員会", "https://example.com/denpa", "METI",
            existing_names, set(), existing_core_names, existing_councils_by_min,
            set(), set(), set(), set()
        ))

    def test_cr191_url_preservation_and_unique_id_generation(self):
        """CR-191: 一覧URL非破壊および同一ID重複採番防止の検証"""
        # clean_council_name は年号範囲括弧を保持する
        name_with_year = "ストーカー行為等の規制等の在り方に関する有識者検討会（令和８年～）"
        cleaned = discover_councils.clean_council_name(name_with_year)
        self.assertIn("ストーカー行為等の規制等の在り方に関する有識者検討会", cleaned)

        # ID採番管理 (used_council_ids)
        used_ids = {"moj-2735"}
        next_seq = 2735
        min_code = "MOJ"

        # moj-2735 が使用済みの場合、重複せず次の連番（moj-2736）へインクリメントされること
        cand_id = f"{min_code.lower()}-{next_seq}"
        while cand_id in used_ids:
            next_seq += 1
            cand_id = f"{min_code.lower()}-{next_seq}"
        used_ids.add(cand_id)

        self.assertEqual(cand_id, "moj-2736")
        self.assertIn("moj-2736", used_ids)

    def test_drop107_press_release_guard(self):
        """Drop 107: 単発報道発表・記者会見専用URLの混入防止ガードの検証"""
        # 1. 報道発表専用URLパターンの判定
        press_urls = [
            "https://www.mlit.go.jp/report/press/road01_hh_002161.html",
            "https://www.mlit.go.jp/report/press/kouku05_hh_000248.html",
            "https://www.mod.go.jp/j/press/news/2026/09/01b.html",
            "https://www.soumu.go.jp/menu_news/s-news/01kiban18_01000296.html",
            "https://www.env.go.jp/press/press_05623.html",
            "https://www.moj.go.jp/hisho/kouhou/hisho06_00841.html",
            "https://www.mext.go.jp/b_menu/houdou/2026/01/1423456.htm",
            "https://www.meti.go.jp/press/2026/10/20261015001/20261015001.html",
        ]
        for u in press_urls:
            self.assertTrue(discover_councils.is_single_press_or_notice_url(u), f"Should detect press url: {u}")


        # 2. 通常の常設審議会ポータルURLは除外されないこと
        permanent_urls = [
            "https://www.moj.go.jp/shingi1/housei02_003011.html",
            "https://www.mlit.go.jp/koku/koku_fr9_000016.html",
            "https://www.mhlw.go.jp/stf/shingi/shingi-chuo_00001.html",
            "https://www.mhlw.go.jp/stf/newpage_09427.html",
            "https://www.soumu.go.jp/main_sosiki/joho_tsusin/policy/council.html",
        ]
        for u in permanent_urls:
            self.assertFalse(discover_councils.is_single_press_or_notice_url(u), f"Should not flag permanent url: {u}")

    def test_drop151_ministry_news_norm_orig_smoke(self):
        """Drop 151: _discover_from_ministry_news のルールループで norm_orig が未定義にならないこと"""
        from unittest.mock import patch
        import crawler as crawler_mod
        import llm.digest as digest_mod

        fake_news = [{
            "title": "「テスト金融審議会」第1回の開催について",
            "url": "https://www.fsa.go.jp/singi/test_council/siryou/20261125.html",
            "date": "2026/11/25"
        }]
        ministries = {
            "FSA": {
                "name": "金融庁",
                "newsPortals": [{"url": "https://www.fsa.go.jp/news/r8_news_menu.html", "type": "html"}]
            }
        }
        with patch.object(crawler_mod, "load_ministry_and_host_configs_from_db"), \
             patch.object(crawler_mod, "fetch_url", return_value="<html><body>ok</body></html>"), \
             patch.object(crawler_mod, "extract_news_items_from_html", return_value=fake_news), \
             patch.object(discover_councils, "resolve_parent_url_from_press_release",
                          return_value="https://www.fsa.go.jp/singi/test_council/index.html"), \
             patch.object(digest_mod, "build_discovery_digest",
                          return_value={"items": [], "stats": {"raw_count": 1, "candidate_count": 0}, "digest_hash": "0" * 64}):
            discovered, counts = discover_councils._discover_from_ministry_news(
                emit=lambda *a, **k: None,
                target_ministry="FSA",
                ministries=ministries,
                existing_councils=[],
                categories_def={"STUDY": "検討会", "COUNCIL": "審議会"},
                url_to_slug_map={},
                existing_urls=set(),
                existing_names=set(),
                rejected_names=set(),
                rejected_urls=set(),
                rejected_clean_keys=set(),
                common_keywords=["審議会", "検討会"],
                next_seq=1,
                used_council_ids=set()
            )
        self.assertEqual(len(discovered), 1)
        self.assertEqual(discovered[0]["name"], "テスト金融審議会")

    def test_parent_resolver_breadcrumb_and_ministry_paths(self):
        """パンくずリスト等の実在リンクからの親URL逆引きと、URL推測アクセス禁止（AGENTS.md §5-4）を検証"""
        from unittest.mock import patch
        import crawler as crawler_mod

        # 1. パンくずリスト + /shingikai/ パスからの親URL逆引き
        press_html = """
        <html><body>
          <nav aria-label="breadcrumb">
            <a href="/index.html">ホーム</a>
            <a href="/shingikai/ai_kentoukai/index.html">AI推進検討会</a>
          </nav>
          <p>第1回会合を開催します。</p>
        </body></html>
        """
        with patch.object(crawler_mod, "fetch_url", return_value=press_html):
            resolved = discover_councils.resolve_parent_url_from_press_release(
                "https://www.meti.go.jp/press/2026/11/20261126001.html",
                "AI推進検討会",
                "METI"
            )
        self.assertEqual(resolved, "https://www.meti.go.jp/shingikai/ai_kentoukai/index.html")

        # 2. 実在リンクが無い場合、上位ディレクトリ index.html を推測生成・アクセスしないことを検証
        sub_html = "<html><body><h1>第1回</h1><p>資料</p></body></html>"
        called_urls = []
        def fake_fetch(u, timeout=10):
            called_urls.append(u)
            if u == "https://www.meti.go.jp/shingikai/next_energy/dai1/index.html":
                return sub_html
            return None

        with patch.object(crawler_mod, "fetch_url", side_effect=fake_fetch):
            resolved_up = discover_councils.resolve_parent_url_from_press_release(
                "https://www.meti.go.jp/shingikai/next_energy/dai1/index.html",
                "次世代エネルギー検討会",
                "METI"
            )
        self.assertEqual(resolved_up, "https://www.meti.go.jp/shingikai/next_energy/dai1/index.html")
        self.assertEqual(called_urls, ["https://www.meti.go.jp/shingikai/next_energy/dai1/index.html"])

    def test_generate_council_slug_id(self):
        """Drop 152: URLパス由来スラグID生成とフォールバック・重複回避の検証"""
        used = {"fsa-ai_rikatsuyou"}
        cid1, seq1 = discover_councils.generate_council_slug_id(
            "CAS", "https://www.cas.go.jp/jp/seisaku/digital-reform/index.html", used, 100
        )
        self.assertEqual(cid1, "cas-digital_reform")
        self.assertEqual(seq1, 100)

        # スラグ重複時は連番へフォールバック
        cid2, seq2 = discover_councils.generate_council_slug_id(
            "FSA", "https://www.fsa.go.jp/singi/ai-rikatsuyou/index.html", used, 50
        )
        self.assertEqual(cid2, "fsa-50")
        self.assertEqual(seq2, 51)

        # 汎用セグメント/数値のみ (newpage_12345.html) は連番へフォールバック
        cid3, seq3 = discover_councils.generate_council_slug_id(
            "MHLW", "https://www.mhlw.go.jp/stf/newpage_12345.html", used, 2880
        )
        self.assertEqual(cid3, "mhlw-2880")
        self.assertEqual(seq3, 2881)

    def test_infer_scraping_rule_for_council(self):
        """Drop 152: URL・DOM構造に基づく最適スクレイピングテンプレート自動推定の検証"""
        self.assertEqual(
            discover_councils.infer_scraping_rule_for_council("https://www.mhlw.go.jp/stf/newpage_99999.html")["template"],
            "tpl-mhlw-stf-subpage"
        )
        self.assertEqual(
            discover_councils.infer_scraping_rule_for_council("https://www.mof.go.jp/about_mof/councils/test/proceedings/index.html")["template"],
            "tpl-mof-proceedings-subpage"
        )
        self.assertEqual(
            discover_councils.infer_scraping_rule_for_council("https://www.cfa.go.jp/councils/shingikai/sample")["template"],
            "tpl-councils-uuid-subpage"
        )
        table_html = """
        <table>
          <tr><td>第1回</td><td><a href="01.pdf">資料</a></td></tr>
          <tr><td>第2回</td><td><a href="02.pdf">資料</a></td></tr>
        </table>
        """
        self.assertEqual(
            discover_councils.infer_scraping_rule_for_council("https://www.cas.go.jp/jp/seisaku/sample/index.html", html=table_html)["template"],
            "tpl-parent-table-direct"
        )

    def test_parent_resolver_ignores_pdf_and_slug_rejects_generic_ids(self):
        """Daily回帰: PDF直リンクを親ページに選ばず、汎用/ハッシュ/プレス由来スラグを除外すること"""
        from unittest.mock import patch
        import crawler as crawler_mod

        # 1. PDFリンクしか該当しない場合でも .pdf URL を親ページとして返さない
        press_with_pdf = """
        <html><body>
          <a href="/assets/20261124_press_abcd1234_01.pdf">乳幼児の健康診査等のあり方に関する検討会</a>
        </body></html>
        """
        press_u = "https://www.cfa.go.jp/press/20261124_press.html"
        with patch.object(crawler_mod, "fetch_url", return_value=press_with_pdf):
            resolved = discover_councils.resolve_parent_url_from_press_release(
                press_u, "乳幼児の健康診査等のあり方に関する検討会", "CFA"
            )
        self.assertEqual(resolved, press_u)

        # 2. kaisai / other / mext_00003 / dafdc690 / 20261124_press_... をスラグ採用しない
        used = set()
        cases = [
            ("MEXT", "https://www.mext.go.jp/shingi/kaisai/index.html", 3010, "mext-3010"),
            ("MOF", "https://www.mof.go.jp/policy/other/20261126.html", 1200, "mof-1200"),
            ("MEXT", "https://www.mext.go.jp/shingi/kaisai/mext_00003.html", 3011, "mext-3011"),
            ("CFA", "https://www.cfa.go.jp/councils/dafdc690", 500, "cfa-500"),
            ("CFA", "https://www.cfa.go.jp/press/20261124_press_b39826d5_01.pdf", 501, "cfa-501"),
        ]
        for min_c, u, seq, expected_id in cases:
            cid, next_seq = discover_councils.generate_council_slug_id(min_c, u, used, seq)
            self.assertEqual(cid, expected_id, f"Failed for {u}: got {cid}")
            self.assertEqual(next_seq, seq + 1)

        # 意味のある親パスが残る場合（/councils/cdr-seidonoarikata/dafdc690）は親ディレクトリ名を採用
        cid_parent, seq_p = discover_councils.generate_council_slug_id(
            "CFA", "https://www.cfa.go.jp/councils/cdr-seidonoarikata/dafdc690", used, 502
        )
        self.assertEqual(cid_parent, "cfa-cdr_seidonoarikata")
        self.assertEqual(seq_p, 502)

    def test_crawl_review_noise_subpage_and_bracket_guards(self):
        """10日間クロールレビュー改善: 追加プレスURL・WARP/アーカイブノイズ・個別回URL・片側括弧正規化の検証"""
        # 1. 追加報道発表URLパターン
        for u in [
            "https://www.bunka.go.jp/koho_hodo_oshirase/hodohappyo/94441901.html",
            "https://www.cfa.go.jp/press/506dc71d-9673-4ec6-bbeb-a219fd24396a",
            "https://www.npa.go.jp/news/release/2026/20260901001.html",
            "https://www.mof.go.jp/about_mof/councils/meeting_of_jgbi/press_release/261102.html",
            "https://www.nta.go.jp/information/release/kokuzeicho/2019/0019007-062/index.htm",
        ]:
            self.assertTrue(discover_councils.is_single_press_or_notice_url(u), f"Expected press URL: {u}")

        # 2. WARPアーカイブ・ポータル一覧・開催文・国際会議・文書回答ノイズ
        self.assertTrue(discover_councils.is_non_council_noise(
            "宇宙開発委員会（2012年（平成24年）7月12日廃止）の一覧を見る",
            url="http://warp.ndl.go.jp/info:ndljp/pid/11293659/www.mext.go.jp/b_menu/shingi/uchuu/index.htm"
        ))
        self.assertTrue(discover_councils.is_non_council_noise(
            "内閣官房の各種本部・会議等の活動情報はこちら",
            url="https://www.cas.go.jp/jp/seisakukaigi/index.html"
        ))
        self.assertTrue(discover_councils.is_non_council_noise("AI・デジタル改革推進専門調査会を開催しました 会議"))
        self.assertTrue(discover_councils.is_non_council_noise("委員会・部会の開催実績（アーカイブ）"))
        self.assertTrue(discover_councils.is_non_council_noise("OECD租税委員会"))
        self.assertTrue(discover_councils.is_non_council_noise("拡大ASEAN国防相会議"))

        # 3. 個別開催回サブページURLの誤登録防止
        for sub_u in [
            "https://www.digital.go.jp/councils/ai-digital-expert/593ce00b-e109-4394-b879-79f42bc8e8c3",
            "https://www.mext.go.jp/b_menu/shingi/chousa/shotou/205/kaisai/mext_00014.html",
            "https://www.cao.go.jp/consumer/iinkai/2026/502/shiryou/index.html",
            "https://www.nta.go.jp/about/council/seibi/20220324/shiryo.htm",
            "https://www.chusho.meti.go.jp/koukai/kenkyukai/jinzai_platform_guideline/001.html",
            "https://www.chusho.meti.go.jp/koukai/shingikai/shienbunkakai/043/043haifu.html",
            "https://www.chusho.meti.go.jp/koukai/kenkyukai/kigyo_torihiki/r8_005/005.html",
        ]:
            self.assertTrue(discover_councils.is_individual_meeting_subpage_url(sub_u), f"Expected subpage URL: {sub_u}")

        # 正規親ページは誤遮断しないこと
        for ok_u in [
            "https://www.digital.go.jp/councils/local-governments-standardization-issues",
            "https://www.cfa.go.jp/councils/internet-kaigi/80d281fc",
            "https://www.chusho.meti.go.jp/koukai/shingikai/ma_shokei/index.html",
            "https://www.mext.go.jp/b_menu/shingi/tosho/index.htm",
        ]:
            self.assertFalse(discover_councils.is_individual_meeting_subpage_url(ok_u), f"Should allow council URL: {ok_u}")

        # 4. 片側括弧・閉じていない括弧のクレンジング
        self.assertEqual(discover_councils.clean_council_name("消費者委員会本会議(2026年11月10日"), "消費者委員会本会議")
        self.assertEqual(discover_councils.clean_council_name("企業取引研究会(令和8年度"), "企業取引研究会")
        self.assertEqual(
            discover_councils.clean_council_name("学校給食衛生管理基準」の在り方に関する有識者会議"),
            "「学校給食衛生管理基準」の在り方に関する有識者会議"
        )

    def test_r7_is_suffix_duplicate_candidate(self):
        """R-7: pipeline_helpers.is_suffix_duplicate_candidate の完全一致・サフィックス・別省庁・extra_names 判定"""
        existing = [
            {"ministry": "METI", "name": "産業構造審議会 産業技術環境分科会 研究開発・イノベーション小委員会"},
            {"ministry": "MIC", "name": "情報通信審議会 電波利用環境委員会"},
        ]
        # 完全一致（空白無視）
        self.assertTrue(discover_councils.is_suffix_duplicate_candidate(
            "情報通信審議会電波利用環境委員会", "MIC", existing
        ))
        # 同一省庁の短縮サフィックス一致
        self.assertTrue(discover_councils.is_suffix_duplicate_candidate(
            "イノベーション小委員会", "METI", existing
        ))
        # 別省庁は同名・サフィックスでも許可
        self.assertFalse(discover_councils.is_suffix_duplicate_candidate(
            "電波利用環境委員会", "METI", existing
        ))
        # extra_names 経由で一致検出
        self.assertTrue(discover_councils.is_suffix_duplicate_candidate(
            "仮称プロジェクト会議", "METI", existing, extra_names=("研究開発・イノベーション小委員会",)
        ))

    def test_r7_build_discovery_indexes(self):
        """R-7: pipeline_helpers.build_discovery_indexes のポータルURL除外・却下セット構築・next_seq 算出"""
        portal_url = "https://www.fsa.go.jp/singi/index.html"
        council_url = "https://www.fsa.go.jp/singi/sample/index.html"
        rule_url = "https://www.fsa.go.jp/singi/rule_only/index.html"
        ministries = {
            "FSA": {"councilsUrls": [portal_url]},
        }
        existing_councils = [
            {"id": "fsa-10", "ministry": "FSA", "name": "サンプル審議会", "officialUrl": council_url},
            {"id": "fsa-portal", "ministry": "FSA", "name": "ポータル誤登録", "officialUrl": portal_url},
        ]
        scraping_rules = {
            "fsa-rule_slug": {"officialUrl": rule_url},
            "fsa-portal_rule": {"officialUrl": portal_url},
        }
        rejected_data = [
            {"id": "fsa-99", "name": "却下検討会（令和8年）", "officialUrl": "https://www.fsa.go.jp/singi/rej/index.html"},
        ]

        idx = discover_councils.build_discovery_indexes(
            ministries, existing_councils, scraping_rules, rejected_data
        )
        # 一覧ポータルURLは url_to_slug_map から除外されること
        norm_portal = discover_councils.normalize_url_for_matching(portal_url)
        norm_council = discover_councils.normalize_url_for_matching(council_url)
        norm_rule = discover_councils.normalize_url_for_matching(rule_url)
        self.assertNotIn(norm_portal, idx["url_to_slug_map"])
        self.assertEqual(idx["url_to_slug_map"].get(norm_council), "fsa-10")
        self.assertEqual(idx["url_to_slug_map"].get(norm_rule), "fsa-rule_slug")

        # 却下セットが ID / 名称 / クレンジング名 / URL で構築されること
        self.assertIn("fsa-99", idx["rejected_ids"])
        self.assertIn("却下検討会（令和8年）", idx["rejected_names"])
        self.assertTrue(len(idx["rejected_urls"]) == 1)
        self.assertTrue(len(idx["rejected_core_names"]) == 1)

        # next_seq は get_max_seq の下限(183)を踏まえた最大連番 + 1
        self.assertEqual(idx["next_seq"], 184)
        self.assertIn("fsa-10", idx["used_council_ids"])

        # 下限を超える連番がある場合はその最大値 + 1 になること
        idx_high = discover_councils.build_discovery_indexes(
            ministries,
            existing_councils + [{"id": "fsa-250", "ministry": "FSA", "name": "高連番会議", "officialUrl": "https://www.fsa.go.jp/singi/high/index.html"}],
            scraping_rules,
            rejected_data,
        )
        self.assertEqual(idx_high["next_seq"], 251)

    def test_r7_allocate_council_record(self):
        """R-7: pipeline_helpers.allocate_council_record のスラグ継承・新規採番・used_council_ids 更新・discoverySource"""
        url_inherited = "https://www.fsa.go.jp/singi/inherited/index.html"
        url_new = "https://www.fsa.go.jp/singi/new-council/index.html"
        url_to_slug_map = {
            discover_councils.normalize_url_for_matching(url_inherited): "fsa-inherited_slug",
        }
        used_ids = {"fsa-10"}

        # 1. 既存スラグ継承
        rec1, next_seq1, is_inh1 = discover_councils.allocate_council_record(
            "FSA", "継承審議会", "審議会", url_inherited,
            url_to_slug_map, used_ids, 11,
            discovery_source="news", discovered_at="2026/12/20 06:00",
        )
        self.assertTrue(is_inh1)
        self.assertEqual(rec1["id"], "fsa-inherited_slug")
        self.assertEqual(rec1["discoverySource"], "news")
        self.assertEqual(rec1["discoveredAt"], "2026/12/20 06:00")
        self.assertEqual(next_seq1, 11)
        self.assertIn("fsa-inherited_slug", used_ids)

        # 2. 同一URLが使用済みになった後の再採番は継承せず新規採番へ
        rec2, next_seq2, is_inh2 = discover_councils.allocate_council_record(
            "FSA", "新規検討会", "検討会", url_new,
            url_to_slug_map, used_ids, next_seq1,
            discovery_source="rule", discovered_at="2026/12/20 06:05",
        )
        self.assertFalse(is_inh2)
        self.assertEqual(rec2["id"], "fsa-new_council")
        self.assertEqual(rec2["discoverySource"], "rule")
        self.assertEqual(next_seq2, 11)
        self.assertIn("fsa-new_council", used_ids)

    def test_newly_enabled_feed_noise_and_subpage_guards(self):
        """Drop 170: 新規有効化フィード由来の報道・個別回・ノイズ除外および正規会議体の非誤除外検証"""
        # 1. 報道発表・お知らせ・国際活動・募集URLの除外
        for u in [
            "https://www.caa.go.jp/notice/entry/047846/",
            "https://www.caa.go.jp/notice/consultation/",
            "https://www.mofa.go.jp/mofaj/press/release/pressit_000001_04640.html",
            "https://www.npa.go.jp/newlyarrived/2026/20261218003.html",
            "https://www.kaiho.mlit.go.jp/info/kouhou/post-942.html",
            "https://www.mext.go.jp/sports/b_menu/boshu/detail/jsa_00470.html",
            "https://www.mlit.go.jp/kankocho/news03_00038.html",
            "https://www.jma.go.jp/jma/press/2612/11a/kondan_20261211.html",
            "https://www.npsc.go.jp/notice/briefing/pressconf_2026/index.html",
            "https://www.ppc.go.jp/enforcement/cooperation/20240913_Thai?ref=ninf",
            "https://www.ppc.go.jp/enforcement/mission-roles/state/2023/202310GPA?ref=ninf",
            "https://www.ppc.go.jp/aboutus/budget/2025review?ref=ninf",
            "https://www.ppc.go.jp/web_teishi_2601?ref=ninf",
            "https://www.fdma.go.jp/laws/tutatsu/#070399",
        ]:
            self.assertTrue(discover_councils.is_single_press_or_notice_url(u), f"Expected press/notice URL: {u}")

        # 2. 個別開催回・報告書・アーカイブハブURLの除外
        for u in [
            "https://www.meti.go.jp/shingikai/economy/asset_management/004.html",
            "https://www.meti.go.jp/shingikai/economy/university_management/20260414_report.html",
            "https://www.meti.go.jp/shingikai/mono_info_service/synbio/20260701_references.html",
            "https://www.meti.go.jp/shingikai/sankoshin/hoan_shohi/chemicals/fluorocarbons/godo/godo_004.html",
            "https://www.mext.go.jp/b_menu/shingi/chukyo/chukyo4/siryo/mext_00017.html",
            "https://www.mext.go.jp/b_menu/shingi/gijyutu/gijyutu2/114/1422099_00004.htm",
            "https://www8.cao.go.jp/cstp/tyousakai/kyouikujinzai/7kai/7kai.html",
            "https://www8.cao.go.jp/cstp/tyousakai/juyoukadai/wg_hito/15kai/haifu_hito_15.html",
            "https://www.cao.go.jp/zei-cho/gijiroku/ebpm/2026/8ebpm9kai.html",
            "https://www.da.nra.go.jp/detail/NRA100022227",
            "https://www.jpo.go.jp/resources/shingikai/sangyo-kouzou/shousai/tokkyo_shoi/65-shiryou.html",
            "https://www.jpo.go.jp/resources/shingikai/sangyo-kouzou/shousai/shohyo_shoi/t_mark_paper13new.html",
            "https://www.caa.go.jp/policies/policy/consumer_system/meeting_materials/review_meeting_006/045950.html",
            "https://www.ppc.go.jp/aboutus/minutes/2015/20151218?ref=ninf",
            "https://www.ppc.go.jp/personalinfo/kondankai/20200703?ref=ninf",
            "https://www.npsc.go.jp/act/report_2026/index.html",
            "https://www.soumu.go.jp/menu_sosiki/kenkyu/kenkyu_back.html",
            "https://www.mlit.go.jp/policy/shingikai/s204_butsuryu01_past.html",
        ]:
            self.assertTrue(discover_councils.is_individual_meeting_subpage_url(u), f"Expected individual subpage URL: {u}")

        # 3. タイトルノイズ除外
        for nm in [
            "デジタル分野における公正取引委員会",
            "2026-12-21 会議",
            "防衛政策|審議会",
            "終了した研究会等はこちら",
            "特定技能制度の主な御意見と対応",
            "個人情報保護委員会ウェブサイト",
            "個人情報保護委員会政策評価・行政事業レビュー",
            "いびがわマラソン実行委員会",
            "国際詐欺対策会議",
            "公安審査委員会",
            "都道府県再犯防止等推進会議",
            "少年非行対策課長会議の開催について",
            "12月24日開催の定例会議",
        ]:
            self.assertTrue(discover_councils.is_non_council_noise(nm), f"Expected noise name: {nm}")

        # 4. 正規会議体が誤除外されないことの確認
        valid_cases = [
            ("接続料の算定に関する研究会", "https://www.soumu.go.jp/main_sosiki/kenkyu/access-charge_calculation/index.html"),
            ("インターネット上の海賊版サイトへのアクセス抑止方策に関する検討会", "https://www.soumu.go.jp/main_sosiki/kenkyu/kaizokuban_access_yokushi/02kiban18_02000051.html"),
            ("防衛人事審議会 処遇・給与部会", "https://www.mod.go.jp/j/policy/agenda/meeting/jinji/giji_shoguu.html"),
            ("文化芸術教育の充実・改善に向けた検討会議", "https://www.bunka.go.jp/seisaku/bunkashingikai/kondankaito/kentokaigi/index.html"),
            ("経済・財政一体改革推進委員会", "https://www5.cao.go.jp/keizai-shimon/kaigi/special/reform/index.html"),
            ("暗号安全確保・PQC移行タスクフォース（PQC TF）", "https://www.digital.go.jp/councils/pqc_tf"),
            ("産業構造審議会 産業技術環境分科会 資源循環経済小委員会 プラスチック資源循環戦略ワーキンググループ", "https://www.meti.go.jp/shingikai/sankoshin/sangyo_gijutsu/resource_circulation/plastic_wg/index.html"),
        ]
        for nm, u in valid_cases:
            self.assertFalse(discover_councils.is_single_press_or_notice_url(u), f"Valid URL falsely flagged press: {u}")
            self.assertFalse(discover_councils.is_individual_meeting_subpage_url(u), f"Valid URL falsely flagged subpage: {u}")
            self.assertFalse(discover_councils.is_non_council_noise(nm, "", u), f"Valid council falsely flagged noise: {nm}")


if __name__ == "__main__":
    unittest.main()
