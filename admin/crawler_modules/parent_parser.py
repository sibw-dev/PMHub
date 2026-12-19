# -*- coding: utf-8 -*-
"""
parent_parser.py:
クローラーの親テーブル・セクション・サブページリンク・日付・配付資料HTML抽出ロジック
"""

import os
import re
import unicodedata
import urllib.parse
from datetime import datetime, timedelta
from bs4 import BeautifulSoup

try:
    from admin.utils import (
        normalize_japanese_numbers,
        normalize_text,
        parse_japanese_date,
    )
except ImportError:
    from utils import (
        normalize_japanese_numbers,
        normalize_text,
        parse_japanese_date,
    )

from .fetcher import _resolve_crawler_attr, fetch_url
from .filters import (
    COMMON_NAV_KEYWORDS,
    GENERIC_TITLE_KEYWORDS,
    NAV_EXCLUDE_TEXTS,
    _is_parent_or_nav_url,
    is_generic_index_url,
    is_generic_material_name,
    is_non_pdf_anchor_url,
    is_preliminary_notice_page,
    is_sns_pr_url,
)
from .extractors import (
    parse_txt_minutes,
    recover_material_context,
)

INVALID_DATE_PREFIXES = ("1312",)

ORGANIZATION_DOC_KEYWORDS = frozenset({
    '設置要綱', '設置要領', '設置根拠', '設置要項', '運営規程', '運営要領', '委員名簿', '構成員名簿',
    '名簿', '根拠法令', '関係法令', '申し合わせ', '運営規律', '規約', '設置趣旨', '運営方針',
    '構成員', '審議会の構成', '委員会の構成', 'の構成', '機構図', '組織図'
})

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

ROUND_OR_DATE_TEXT_PATTERN = re.compile(
    r'(?:第\s*[0-9０-９一二三四五六七八九十百]+\s*(?:回|期|部会|分科会|WG|ワーキンググループ|委員会|会合)|'
    r'配付資料|配布資料|議事次第|議事録|議事要旨|開催状況|資料一覧|'
    r'(?:令和|平成)\s*(?:\d+|元)\s*年\s*\d+\s*月\s*\d+\s*日|\d{4}\s*年\s*\d+\s*月\s*\d+\s*日|\d{4}[/-]\d+[/-]\d+)',
    re.IGNORECASE
)

DEFAULT_SUBPAGE_URL_REGEX = re.compile(
    r'(?:dai\d+|\d+kai|kaisai|gijisidai|gijiroku|newpage_\d+|shingi2|session|meeting|siryou|bunkakai|\d{3,4}\.html?$|r0?\d+_\d+|r\d+kai|h\d+_\d+|r0?\d+-\d+|02tsushin\d+_\d+|proceedings/(?:material|outline)/|councils/[^/]+/[0-9a-f]{8}-)',
    re.IGNORECASE
)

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
                    c_html = _resolve_crawler_attr('fetch_url', fetch_url)(c_url, timeout=6)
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
                c_html = _resolve_crawler_attr('fetch_url', fetch_url)(c_url, timeout=6)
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

