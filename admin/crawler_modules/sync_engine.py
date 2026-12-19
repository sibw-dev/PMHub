# -*- coding: utf-8 -*-
"""
sync_engine.py:
クローラーの開催回生成・タイトル整合検証・同期マージ・重複排除・クロール成否判定ロジック
"""

import difflib
import os
import re
import urllib.parse
from datetime import datetime

try:
    from admin.utils import (
        normalize_ministry_code,
        normalize_text,
    )
except ImportError:
    from utils import (
        normalize_ministry_code,
        normalize_text,
    )

from .fetcher import _resolve_crawler_attr
from .host_manager import _OTHER_MINISTRY_DOMAINS_MAP
from .filters import (
    COMMON_NAV_KEYWORDS,
    GENERIC_TITLE_KEYWORDS,
    is_generic_index_url,
    is_generic_material_name,
    is_generic_title_text,
    is_non_pdf_anchor_url,
    is_preliminary_notice_page,
    is_sns_pr_url,
)
from .extractors import (
    _resolve_meeting_date,
    clean_meeting_title,
)
from .parent_parser import (
    EXCLUDE_MATERIAL_NAMES,
    INVALID_DATE_PREFIXES,
    ORGANIZATION_DOC_KEYWORDS,
    _compile_subpage_pattern,
    _is_other_digital_council_url,
    _passes_rule_url_filters,
    extract_session_numbers,
    extract_years,
)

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
        rules = _resolve_crawler_attr('load_scraping_rules', lambda _d: {})(data)
    target_rule = _resolve_crawler_attr('get_rule_for_target', lambda _r, _t: _t.get('scrapingRule') or {})(rules, target) if rules else (target.get("scrapingRule") or {})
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

