# -*- coding: utf-8 -*-
"""
news_portal.py:
省庁新着情報ポータルのURL解決・記事抽出・会議体名寄せ・未マッチ記事処理
"""

import os
import re
import unicodedata
import urllib.parse
from datetime import datetime, timedelta
from bs4 import BeautifulSoup

from utils import (
    get_rejected_identifiers,
    normalize_ministry_code,
    normalize_text,
    parse_japanese_date,
)

from .fetcher import _resolve_crawler_attr, fetch_url
from .filters import (
    is_generic_index_url,
    is_preliminary_notice_page,
)
from .parent_parser import (
    extract_clean_dates_from_html,
)

NEWS_MEETING_KEYWORDS = (
    "審議会", "検討会", "部会", "委員会", "懇談会", "ワーキング", "タスクフォース",
    "分科会", "研究会", "有識者会議",
    "推進会議", "検討会議", "検証会議", "連絡会議", "調整会議", "対策会議",
    "戦略会議", "関係府省庁会議", "関係閣僚会議", "専門家会合", "審査会合",
    "円卓会議", "調査会",
)

NEWS_NAV_EXCLUDES = (
    "トップページ", "目次", "プライバシーポリシー", "アクセシビリティ",
    "リンク集", "免責事項", "採用", "公募", "人事異動",
    "の委員について", "委員の任命", "委員の選任", "委員について",
)

RELATED_MINISTRIES = {
    "METI": ("ANRE", "SMEA", "JPO"),
    "ANRE": ("METI",),
    "SMEA": ("METI",),
    "JPO": ("METI",),
    "MEXT": ("ACA", "JSA"),
    "ACA": ("MEXT",),
    "JSA": ("MEXT",),
    "MAFF": ("RINYA", "JFA"),
    "RINYA": ("MAFF",),
    "JFA": ("MAFF",),
    "MOJ": ("ISA",),
    "ISA": ("MOJ",),
    "MOD": ("ATLA",),
    "ATLA": ("MOD",),
    "MLIT": ("JTA", "JMA", "JCG"),
    "JTA": ("MLIT",),
    "JMA": ("MLIT",),
    "JCG": ("MLIT",),
    "CAO": ("FSC", "CAA", "FSA", "PPC", "CFA", "JCRC"),
    "FSC": ("CAO",),
    "CAA": ("CAO",),
    "FSA": ("CAO",),
    "PPC": ("CAO",),
    "CFA": ("CAO",),
    "JCRC": ("CAO",),
    "MIC": ("FDMA",),
    "FDMA": ("MIC",),
    "NPA": ("NPSC",),
    "NPSC": ("NPA",),
    "MOF": ("NTA",),
    "NTA": ("MOF",),
}

DOMAIN_TO_MINISTRY = {
    "www.fsc.go.jp": "FSC", "fsc.go.jp": "FSC",
    "www.caa.go.jp": "CAA", "caa.go.jp": "CAA",
    "www.ppc.go.jp": "PPC", "ppc.go.jp": "PPC",
    "www.digital.go.jp": "DIGITAL", "digital.go.jp": "DIGITAL",
    "www.cfa.go.jp": "CFA", "cfa.go.jp": "CFA",
    "www.fsa.go.jp": "FSA", "fsa.go.jp": "FSA",
    "www.soumu.go.jp": "MIC", "soumu.go.jp": "MIC",
    "www.fdma.go.jp": "FDMA", "fdma.go.jp": "FDMA",
    "www.rinya.maff.go.jp": "RINYA", "rinya.maff.go.jp": "RINYA",
    "www.jfa.maff.go.jp": "JFA", "jfa.maff.go.jp": "JFA",
    "www.enecho.meti.go.jp": "ANRE", "enecho.meti.go.jp": "ANRE",
    "www.jpo.go.jp": "JPO", "jpo.go.jp": "JPO",
    "www.chusho.meti.go.jp": "SMEA", "chusho.meti.go.jp": "SMEA",
    "www.mlit.go.jp": "MLIT", "mlit.go.jp": "MLIT",
    "www.env.go.jp": "MOE", "env.go.jp": "MOE",
    "www.nra.go.jp": "NRA", "nra.go.jp": "NRA",
    "www.da.nra.go.jp": "NRA", "da.nra.go.jp": "NRA",
    "www.mod.go.jp": "MOD", "mod.go.jp": "MOD",
    "www.cas.go.jp": "CAS", "cas.go.jp": "CAS",
    "www.cao.go.jp": "CAO", "cao.go.jp": "CAO",
    "www5.cao.go.jp": "CAO", "www8.cao.go.jp": "CAO",
    "www.bousai.go.jp": "CAO", "bousai.go.jp": "CAO",
    "www.moj.go.jp": "MOJ", "moj.go.jp": "MOJ",
    "www.mof.go.jp": "MOF", "mof.go.jp": "MOF",
    "www.nta.go.jp": "NTA", "nta.go.jp": "NTA",
    "www.mext.go.jp": "MEXT", "mext.go.jp": "MEXT",
    "www.bunka.go.jp": "ACA", "bunka.go.jp": "ACA",
    "www.mhlw.go.jp": "MHLW", "mhlw.go.jp": "MHLW",
    "www.maff.go.jp": "MAFF", "maff.go.jp": "MAFF",
    "www.npa.go.jp": "NPA", "npa.go.jp": "NPA",
    "www.npsc.go.jp": "NPSC", "npsc.go.jp": "NPSC",
    "www.reconstruction.go.jp": "RA", "reconstruction.go.jp": "RA",
    "www.mofa.go.jp": "MOFA", "mofa.go.jp": "MOFA",
    "www.jftc.go.jp": "JFTC", "jftc.go.jp": "JFTC",
    "www.jma.go.jp": "JMA", "jma.go.jp": "JMA",
    "www.jcrc.go.jp": "JCRC", "jcrc.go.jp": "JCRC",
    "www.kaiho.mlit.go.jp": "JCG", "kaiho.mlit.go.jp": "JCG",
}

PATH_PREFIX_TO_MINISTRY = (
    ("moj.go.jp", "/isa/", "ISA"),
    ("mext.go.jp", "/sports/", "JSA"),
    ("mod.go.jp", "/atla/", "ATLA"),
    ("mlit.go.jp", "/kankocho/", "JTA"),
)


def _extract_heading_year(text):
    """見出しテキストから西暦年（令和X年 / 20XX年）を抽出して整数で返す。"""
    if not text:
        return None
    norm = unicodedata.normalize("NFKC", str(text))
    m_w = re.search(r'令和\s*(\d+|元)\s*年', norm)
    if m_w:
        ry = 1 if m_w.group(1) == "元" else int(m_w.group(1))
        year = 2018 + ry
        if 2019 <= year <= 2050:
            return year
    m_y = re.search(r'(?<!\d)(20\d{2})\s*年', norm)
    if m_y:
        year = int(m_y.group(1))
        if 2000 <= year <= 2050:
            return year
    return None


def _parse_ref_date(ref_date):
    """ref_date（YYYY/MM/DD 文字列または datetime）を (year, month) タプルへ変換する。"""
    if not ref_date:
        return None
    if isinstance(ref_date, datetime):
        return (ref_date.year, ref_date.month)
    m = re.match(r'^(\d{4})[-/](\d{1,2})', str(ref_date).strip())
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1990 <= y <= 2100 and 1 <= mo <= 12:
            return (y, mo)
    return None


def _infer_year_from_url_for_month(item_url, month):
    """URL内の YYYYMM または YYMMDD スラグが指定月と一致する場合に西暦年を返す。"""
    if not item_url:
        return None
    path_only = urllib.parse.urlparse(item_url).path
    # 1. /YYYY/MM or /YYYY-MM or /YYYYMM
    for m_y in re.finditer(r'/(20\d{2})[-/]?(0[1-9]|1[0-2])(?:\D|$)', path_only):
        y, mo = int(m_y.group(1)), int(m_y.group(2))
        if mo == month and 2000 <= y <= 2050:
            return y
    # 2. YYMMDD (例: 251216.html, 241218.html)
    for m_yy in re.finditer(r'(?<!\d)(2\d)(0[1-9]|1[0-2])([0-3]\d)(?!\d)', path_only):
        yy, mo, dd = int(m_yy.group(1)), int(m_yy.group(2)), int(m_yy.group(3))
        year = 2000 + yy
        if mo == month and 1 <= dd <= 31 and 2018 <= year <= 2035:
            return year
    return None


def _find_preceding_heading_year(a_tag):
    """a タグの直近先行 h2/h3/h4 見出しから年（西暦）を取得する。"""
    for prev_h in a_tag.find_all_previous(["h2", "h3", "h4"], limit=15):
        yr = _extract_heading_year(prev_h.get_text(" ", strip=True))
        if yr:
            return yr
    return None


def _text_without_tag(container, target_tag):
    """container 内の target_tag 配下のテキストを除いた周辺テキストを返す。"""
    if container is target_tag:
        return ""
    target_desc = set(id(el) for el in target_tag.descendants)
    target_desc.add(id(target_tag))
    parts = []
    for s in container.strings:
        p = s.parent
        skip = False
        while p is not None and p is not container:
            if id(p) in target_desc:
                skip = True
                break
            p = p.parent
        if not skip:
            txt = str(s).strip()
            if txt:
                parts.append(txt)
    return " ".join(parts)


def resolve_news_portal_urls(portal_def):
    """ポータルURLから最新年・月のサブページURLを自動解決（Drop 68 / Drop 170）"""
    url = portal_def["url"]
    ptype = portal_def.get("type", "news_feed")

    if ptype in ("news_feed", "mhlw_indexshingi", "rss", "jma_press_js"):
        return [url]

    html = _resolve_crawler_attr('fetch_url', fetch_url)(url, timeout=10)
    if not html:
        return [url]

    soup = BeautifulSoup(html, "html.parser")

    # meta refresh の自動追従 (MLIT 等)
    if ptype == "meta_refresh":
        meta_refresh = soup.find("meta", attrs={"http-equiv": re.compile(r"refresh", re.I)})
        if meta_refresh and "content" in meta_refresh.attrs:
            m = re.search(r"url=([^;]+)", meta_refresh["content"], re.I)
            if m:
                target_url = urllib.parse.urljoin(url, m.group(1).strip())
                return [target_url]
        return [url]

    # deep_portal: 現在年月ベースの動的年・月サブページ探索 (Drop 146)
    if ptype == "deep_portal":
        now = _resolve_crawler_attr('datetime', datetime).now()
        curr_ym = now.year * 100 + now.month
        curr_reiwa = now.year - 2018
        prev_month_dt = (now.replace(day=1) - timedelta(days=1))
        zenkaku_reiwa = str(curr_reiwa).translate(str.maketrans('0123456789', '０１２３４５６７８９'))
        dyn_tokens = [
            f"{now.year:04d}{now.month:02d}",
            f"{prev_month_dt.year:04d}{prev_month_dt.month:02d}",
            f"令和{curr_reiwa}",
            f"令和{zenkaku_reiwa}",
            f"r{curr_reiwa}_",
            f"/{now.year:04d}",
            f"{now.month}月",
        ]

        sub_pattern = portal_def.get("subpage_pattern")
        pattern_urls = []
        fallback_urls = []
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href or href.startswith(("javascript:", "#", "mailto:", "tel:")):
                continue
            text = normalize_text(a.get_text(" ", strip=True))
            full_url = urllib.parse.urljoin(url, href)
            if sub_pattern and re.search(sub_pattern, href):
                pattern_urls.append((full_url, text, href))
            elif any(k in text or k in href for k in dyn_tokens):
                fallback_urls.append((full_url, text, href))

        found_urls = pattern_urls if pattern_urls else fallback_urls

        if found_urls:
            def score_url(item):
                furl, txt, h = item
                # 1. FSA 令和N事務年度メニュー (例: r8_news_menu.html)
                m_r = re.search(r'\br(\d+)_news_menu', furl, re.I)
                if m_r:
                    return 300000 + int(m_r.group(1))
                # 2. YYYYMM (例: 202611.html)
                m_ym = re.search(r'(?<!\d)(20\d{2})(0[1-9]|1[0-2])(?!\d)', furl)
                if m_ym:
                    return int(m_ym.group(1)) * 100 + int(m_ym.group(2))
                # 3. 年次一覧インデックス (例: /2026/, index_2026.html, recent2026.html, news_2026_00002.html)
                m_year_idx = re.search(
                    r'(?:/(20\d{2})(?:/(?:index\.html?)?)?$|index_(20\d{2})\.html?|recent(20\d{2})\.html?|news_(20\d{2})_)',
                    furl.split('?')[0].split('#')[0],
                    re.I
                )
                if m_year_idx:
                    yr_s = next(g for g in m_year_idx.groups() if g)
                    return int(yr_s) * 100 + 99
                # 3b. 和暦年次ファイル (例: kako08.html -> 令和8年)
                m_kako = re.search(r'\bkako(\d{2})\.html?', furl, re.I)
                if m_kako:
                    return (2018 + int(m_kako.group(1))) * 100 + 99
                # 4. 年配下の個別記事 (例: /press/2026/261028_houdou)
                m_year_sub = re.search(r'/(20\d{2})/(\d{2})(0[1-9]|1[0-2])(\d{2})', furl)
                if m_year_sub:
                    return int(m_year_sub.group(1)) * 100 + int(m_year_sub.group(3))
                # 5. その他の年付きパス
                m_year_any = re.search(r'/(20\d{2})(?:/|$)', furl)
                if m_year_any:
                    return int(m_year_any.group(1)) * 100
                # 6. リンクテキストの月表記
                m_txt_m = re.search(r'(\d{1,2})月', txt)
                if m_txt_m:
                    m_num = int(m_txt_m.group(1))
                    if 1 <= m_num <= 12:
                        y_cand = now.year if m_num <= now.month else now.year - 1
                        return y_cand * 100 + m_num
                m_r_any = re.search(r'\br(\d+)(?:[/_.]|$)', furl, re.I)
                if m_r_any:
                    return (2018 + int(m_r_any.group(1))) * 100
                return 0

            sorted_urls = sorted(found_urls, key=score_url, reverse=True)
            unique = list(dict.fromkeys(u[0] for u in sorted_urls))
            top_url = unique[0] if unique else url
            top_score = score_url(sorted_urls[0])

            # FSA 等 (rN_news_menu): 通常は最新事務年度のみ（年度替わり直後の7月は前年度も確認）
            if sub_pattern and "news_menu" in sub_pattern:
                return unique[:2] if now.month == 7 else unique[:1]

            # NRA 等 (\d{6} 月次パターン): 当月アーカイブ未作成時はポータル自身も含める
            if sub_pattern and r"\d{6}" in sub_pattern and top_score < curr_ym:
                return [url] + [u for u in unique[:1] if u != url]

            # PPC 等 (\d{4} 年次パターン) および METI 等 (index_\d{4} パターン): 親ポータル自身＋最新年を返す
            if sub_pattern and (r"\d{4}" in sub_pattern or r"index_\d{4}" in sub_pattern) and top_url != url:
                return [url] + [u for u in unique[:1] if u != url]

            return unique[:2]

    return [url]

def extract_news_date_with_year(text, base_year="2026", ref_date=None, item_url="", heading_year=None):
    """ニューステキストから掲載日・開催日を抽出し YYYY/MM/DD へ正規化（Drop 134 / Drop 170）。
    優先順位:
      1. 完全年月日（2026年11月5日、令和8年11月5日等。改行・全角空白を正規化）
      2. 略式和暦（R08.12.23, H30.5.1 等）
      3. 月日のみ（11月5日、11/5 等）: heading_year -> URL内年スラグ -> ref_date ロールオーバー -> base_year
    """
    if not text:
        return ""
    flat_text = unicodedata.normalize("NFKC", re.sub(r'[\r\n\t]+', ' ', str(text)))

    # 1. 完全年月日パース
    p_dates = extract_clean_dates_from_html(flat_text)
    if p_dates and p_dates[0] != "2099/01/01":
        dt = parse_japanese_date(p_dates[0])
        if dt:
            return dt.strftime("%Y/%m/%d")

    # 2. 略式和暦 (例: R08.12.23, R8/12/23, H30.5.1)
    m_abbr = re.search(r'(?<![A-Za-z0-9])([RH])\s*(\d{1,2})[./-](\d{1,2})[./-](\d{1,2})(?![A-Za-z0-9])', flat_text)
    if m_abbr:
        era_ch, ey, mo, dd = m_abbr.group(1), int(m_abbr.group(2)), int(m_abbr.group(3)), int(m_abbr.group(4))
        yr = (2018 + ey) if era_ch == "R" else (1988 + ey)
        if 1 <= mo <= 12 and 1 <= dd <= 31:
            return f"{yr:04d}/{mo:02d}/{dd:02d}"

    # 3. 月日のみのパース (例: "11月5日", "11/5", "11-5")
    m = re.search(r'(?<!\d)(\d{1,2})月(\d{1,2})日', flat_text)
    if not m:
        m = re.search(r'(?<![\d\w\/\-])(\d{1,2})[/-](\d{1,2})(?![\d\w\/\-])', flat_text)
    if m:
        month = int(m.group(1))
        day = int(m.group(2))
        if 1 <= month <= 12 and 1 <= day <= 31:
            resolved_year = None
            if heading_year is not None:
                try:
                    hy = int(heading_year)
                    if 2000 <= hy <= 2050:
                        resolved_year = hy
                except Exception:
                    pass
            if resolved_year is None and item_url:
                resolved_year = _infer_year_from_url_for_month(item_url, month)
            if resolved_year is None:
                ref_ym = _parse_ref_date(ref_date)
                if ref_ym is not None:
                    ref_y, ref_m = ref_ym
                    if ref_m == 12 and month <= 2:
                        resolved_year = ref_y + 1
                    elif ref_m <= 2 and month == 12:
                        resolved_year = ref_y - 1
                    else:
                        resolved_year = ref_y
            if resolved_year is None:
                try:
                    resolved_year = int(base_year)
                except Exception:
                    resolved_year = datetime.now().year
            return f"{resolved_year:04d}/{month:02d}/{day:02d}"

    return ""


def extract_news_items_from_html(html, page_url, ministry_code, ptype, since_date=None):
    """HTMLまたはRSS/RDFフィード・JMA静的JSから会議関連のニュース記事を抽出（Drop 68 / 133 / 134 / 170）"""
    now_dt = _resolve_crawler_attr('datetime', datetime).now()
    ref_date_val = since_date if (since_date and re.match(r'^\d{4}[-/]\d{1,2}', str(since_date).strip())) else now_dt

    if ptype == "jma_press_js":
        jma_items = []
        seen_jma_urls = set()
        pat = re.compile(
            r"array\[num\+\+\]\s*=\s*\[\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'(\d+)'\s*,\s*'(\d+)'\s*,\s*'(\d+)'\s*,\s*'((?:\\'|[^'])*)'\s*\]"
        )
        for m in pat.finditer(html or ""):
            rel_url, ry_s, mo_s, dd_s, raw_title = m.group(2), m.group(3), m.group(4), m.group(5), m.group(6)
            title = normalize_text(raw_title.replace(r"\'", "'"))
            if not title or not rel_url:
                continue
            if not (any(kw in title for kw in NEWS_MEETING_KEYWORDS) or any(re.search(p, title) for p in [r'第\s*\d+\s*回', r'開催', r'配付資料', r'議事録', r'議事次第'])):
                continue
            if any(nav in title for nav in NEWS_NAV_EXCLUDES):
                continue
            ry, mo, dd = int(ry_s), int(mo_s), int(dd_s)
            if not (1 <= mo <= 12 and 1 <= dd <= 31):
                continue
            year = 2018 + ry
            item_date = f"{year:04d}/{mo:02d}/{dd:02d}"
            if since_date and item_date < since_date:
                continue
            full_url = urllib.parse.urljoin(page_url, rel_url.strip())
            if full_url in seen_jma_urls:
                continue
            seen_jma_urls.add(full_url)
            jma_items.append({
                "title": title,
                "url": full_url,
                "date": item_date,
                "is_shingi_index": False,
                "ministry": ministry_code,
            })
        return jma_items

    if ptype == "rss":
        import xml.etree.ElementTree as ET
        import email.utils as _email_utils

        rss_base_year = since_date[:4] if (since_date and len(since_date) >= 4 and since_date[:4].isdigit()) else str(now_dt.year)
        rss_items = []
        seen_rss_urls = set()

        def _parse_rss_date(raw_dt_str, item_url=""):
            s = str(raw_dt_str or "").strip()
            if not s:
                return ""
            iso_m = re.match(r'^(\d{4})[-/](\d{1,2})[-/](\d{1,2})', s)
            if iso_m:
                return f"{int(iso_m.group(1)):04d}/{int(iso_m.group(2)):02d}/{int(iso_m.group(3)):02d}"
            try:
                dt_obj = _email_utils.parsedate_to_datetime(s)
                if dt_obj:
                    return dt_obj.strftime("%Y/%m/%d")
            except Exception:
                pass
            return extract_news_date_with_year(s, rss_base_year, ref_date=ref_date_val, item_url=item_url)

        entries = []
        try:
            root = ET.fromstring((html or "").strip())
            for elem in root.iter():
                local = elem.tag.rsplit("}", 1)[-1].lower()
                if local in ("item", "entry"):
                    title_txt = ""
                    link_href = ""
                    date_raw = ""
                    for ch in elem:
                        c_tag = ch.tag.rsplit("}", 1)[-1].lower()
                        if c_tag == "title" and not title_txt:
                            title_txt = (ch.text or "").strip()
                        elif c_tag == "link" and not link_href:
                            link_href = (ch.text or "").strip() or (ch.attrib.get("href") or "").strip()
                        elif c_tag in ("date", "pubdate", "updated", "published") and not date_raw:
                            date_raw = (ch.text or "").strip()
                    if title_txt and link_href:
                        entries.append((title_txt, link_href, date_raw))
        except Exception:
            for m_item in re.finditer(r'<(?:item|entry)\b[^>]*>(.*?)</(?:item|entry)>', html or "", re.S | re.I):
                blk = m_item.group(1)
                tm = re.search(r'<title[^>]*>(.*?)</title>', blk, re.S | re.I)
                lm = re.search(r'<link[^>]*href=["\']([^"\']+)["\']|<link[^>]*>(.*?)</link>', blk, re.S | re.I)
                dm = re.search(r'<(?:dc:date|pubDate|updated|published)[^>]*>(.*?)</(?:dc:date|pubDate|updated|published)>', blk, re.S | re.I)
                t_val = re.sub(r'<[^>]+>', '', tm.group(1)).strip() if tm else ""
                l_val = (lm.group(1) or lm.group(2) or "").strip() if lm else ""
                d_val = dm.group(1).strip() if dm else ""
                if t_val and l_val:
                    entries.append((t_val, l_val, d_val))

        for raw_title, raw_link, raw_date in entries:
            text = normalize_text(raw_title)
            if not text or not raw_link:
                continue
            if not (any(kw in text for kw in NEWS_MEETING_KEYWORDS) or any(re.search(p, text) for p in [r'第\s*\d+\s*回', r'開催', r'配付資料', r'議事録', r'議事次第'])):
                continue
            if any(nav in text for nav in NEWS_NAV_EXCLUDES):
                continue
            full_url = urllib.parse.urljoin(page_url, raw_link)
            if full_url in seen_rss_urls:
                continue
            item_date = _parse_rss_date(raw_date, item_url=full_url) or extract_news_date_with_year(
                text, rss_base_year, ref_date=ref_date_val, item_url=full_url
            )
            if since_date and (not item_date or item_date < since_date):
                continue
            seen_rss_urls.add(full_url)
            rss_items.append({
                "title": text,
                "url": full_url,
                "date": item_date,
                "is_shingi_index": False,
                "ministry": ministry_code
            })
        return rss_items

    soup = BeautifulSoup(html, "html.parser")
    items = []

    # 基準年の解決（since_date 優先、なければ URL 中の年、なければ現在年）
    if since_date and len(since_date) >= 4 and since_date[:4].isdigit():
        base_year = since_date[:4]
    else:
        url_year_m = re.search(r'/(20\d{2})[/-]?', page_url)
        if url_year_m:
            base_year = url_year_m.group(1)
        else:
            base_year = str(now_dt.year)

    # 1. 厚労省 indexshingi.html の NEW マーカー検知
    if ptype == "mhlw_indexshingi":
        for em in soup.find_all(lambda tag: tag.name in ['em', 'span'] and 'new' in tag.get_text().strip().lower()):
            parent = em.find_parent(['li', 'tr', 'div', 'p'])
            if not parent:
                continue
            a = parent.find('a', href=True)
            if not a:
                continue
            link_url = urllib.parse.urljoin(page_url, a['href'])
            link_text = normalize_text(a.get_text())
            time_tag = parent.find('time')
            date_str = ""
            if time_tag and time_tag.get('datetime'):
                raw_dt = time_tag['datetime'][:10].replace('-', '/')
                dt = parse_japanese_date(raw_dt)
                date_str = dt.strftime("%Y/%m/%d") if dt else raw_dt
            if not date_str:
                h_year = _find_preceding_heading_year(a)
                date_str = extract_news_date_with_year(
                    parent.get_text(' ', strip=True), base_year,
                    ref_date=ref_date_val, item_url=link_url, heading_year=h_year
                )
            if since_date:
                if not date_str or date_str < since_date:
                    continue
            items.append({
                "title": link_text,
                "url": link_url,
                "date": date_str,
                "is_shingi_index": True,
                "ministry": ministry_code
            })
        return items

    # 2. 一般ニュース・新着フィード
    for a in soup.find_all("a", href=True):
        if a.find_parent(["header", "footer", "nav"]):
            continue
        text = normalize_text(a.get_text())
        href = a["href"].strip()
        if not text or not href:
            continue
        if href.startswith(("javascript:", "#", "mailto:", "tel:")):
            continue

        full_url = urllib.parse.urljoin(page_url, href)

        if any(kw in text for kw in NEWS_MEETING_KEYWORDS) or any(re.search(p, text) for p in [r'第\s*\d+\s*回', r'開催', r'配付資料', r'議事録', r'議事次第']):
            if any(nav in text for nav in NEWS_NAV_EXCLUDES):
                continue

            item_date = ""
            heading_year_cached = False
            heading_year = None

            def _get_heading_year():
                nonlocal heading_year_cached, heading_year
                if not heading_year_cached:
                    heading_year = _find_preceding_heading_year(a)
                    heading_year_cached = True
                return heading_year

            def _parse_date_candidate(cand_text):
                if not cand_text:
                    return ""
                # 完全年月日 / 略式和暦を先に検査し、年欠落（月日のみ）のときだけ見出し年を取得
                flat_c = unicodedata.normalize("NFKC", re.sub(r'[\r\n\t]+', ' ', str(cand_text)))
                full_d = extract_news_date_with_year(flat_c, base_year, ref_date=None, item_url="", heading_year=None)
                if not full_d:
                    return ""
                has_explicit_year = bool(
                    re.search(r'(?:(?:令和|平成)(?:\d+|元)年|\d{4}年|\d{4}[/-]\d{1,2}[/-]\d{1,2}|(?<![A-Za-z0-9])[RH]\s*\d{1,2}[./-]\d{1,2}[./-]\d{1,2})', flat_c)
                )
                if has_explicit_year:
                    return full_d
                return extract_news_date_with_year(
                    flat_c, base_year,
                    ref_date=ref_date_val, item_url=full_url, heading_year=_get_heading_year()
                )

            # Step A-0: a タグ自身の中の <time datetime="..."> を最優先（DIGITAL/CFA/RA カード型）
            self_time = a.find('time', attrs={'datetime': True})
            if self_time and self_time.get('datetime'):
                raw_dt = self_time['datetime'][:10].replace('-', '/')
                dt = parse_japanese_date(raw_dt)
                item_date = dt.strftime("%Y/%m/%d") if dt else raw_dt

            # Step A-1: a が <dd> 内にある場合、同一 <dl> の直前兄弟 <dt> / dd.date を最優先検査（METI/CAS/FDMA/JSA 対応）
            if not item_date:
                dd_parent = a.find_parent('dd')
                if dd_parent is not None:
                    for sib in dd_parent.find_previous_siblings(['dt', 'dd'], limit=6):
                        sib_classes = [c.lower() for c in (sib.get('class') or [])]
                        if sib.name == 'dd' and not any('date' in c for c in sib_classes):
                            continue
                        sib_time = sib.find('time', attrs={'datetime': True})
                        if sib_time and sib_time.get('datetime'):
                            raw_dt = sib_time['datetime'][:10].replace('-', '/')
                            dt = parse_japanese_date(raw_dt)
                            item_date = dt.strftime("%Y/%m/%d") if dt else raw_dt
                            if item_date:
                                break
                        cand_d = _parse_date_candidate(sib.get_text(' ', strip=True))
                        if cand_d:
                            item_date = cand_d
                            break
                        if sib.name == 'dt':
                            break

            # Step A-2: 親コンテナチェーン検査（リンク自身テキストを除外した掲載日を優先）
            if not item_date:
                for parent in a.find_parents(['p', 'li', 'tr', 'dd', 'dl', 'div', 'article'], limit=4):
                    if parent.name in ('div', 'dl', 'article') and len(parent.find_all('a', href=True)) > 3:
                        break
                    time_tag = parent.find('time', attrs={'datetime': True})
                    if time_tag and time_tag.get('datetime'):
                        raw_dt = time_tag['datetime'][:10].replace('-', '/')
                        dt = parse_japanese_date(raw_dt)
                        item_date = dt.strftime("%Y/%m/%d") if dt else raw_dt
                        if item_date:
                            break
                    surrounding_txt = _text_without_tag(parent, a)
                    if surrounding_txt:
                        item_date = _parse_date_candidate(surrounding_txt)
                        if item_date:
                            break

            # Step B: 先行見出し・日付要素フォールバック（MHLW h2/h3/dt, MOE summary, MAFF/RINYA/JFA p.list_item_date, JSA dd.article-date, MIC h2.recent_list 等）
            if not item_date:
                a_li = a.find_parent('li')
                for prev_el in a.find_all_previous(
                    lambda tag: (
                        tag.name in ('h2', 'h3', 'h4', 'summary', 'time')
                        or (tag.name == 'dt' and bool(tag.get_text(strip=True)))
                        or (tag.name in ('p', 'div', 'span', 'dd') and any('date' in c.lower() for c in (tag.get('class') or [])))
                    ),
                    limit=20
                ):
                    prev_li = prev_el.find_parent('li')
                    if prev_li is not None and prev_li != a_li:
                        continue
                    if prev_el.name == 'time' and prev_el.get('datetime'):
                        raw_dt = prev_el['datetime'][:10].replace('-', '/')
                        dt = parse_japanese_date(raw_dt)
                        cand_date = dt.strftime("%Y/%m/%d") if dt else raw_dt
                    else:
                        cand_date = _parse_date_candidate(prev_el.get_text(' ', strip=True))
                    if cand_date:
                        item_date = cand_date
                        break
                    if prev_el.name in ('h2', 'h3'):
                        break

            # Step C: リンクテキスト自身からの日付抽出フォールバック（JFTC/NRA 等）
            if not item_date:
                item_date = _parse_date_candidate(text)

            # 日付フィルタリング（前回クロール日 - 1日 以前の古い告知、および日付未特定の常設目次リンクをスキップ）
            if since_date:
                if not item_date or item_date < since_date:
                    continue

            items.append({
                "title": text,
                "url": full_url,
                "date": item_date,
                "is_shingi_index": False,
                "ministry": ministry_code
            })

    return items

def _infer_ministry_from_url(url, fallback_min_code=""):
    """URL のドメインおよびパスプレフィックスから真の省庁・外局コードを推定する。"""
    parsed_u = urllib.parse.urlparse(url)
    host = parsed_u.netloc.lower()
    path_l = parsed_u.path.lower()
    for dom_suffix, prefix, agency_code in PATH_PREFIX_TO_MINISTRY:
        if (host == dom_suffix or host.endswith("." + dom_suffix)) and path_l.startswith(prefix):
            return agency_code
    return DOMAIN_TO_MINISTRY.get(host, fallback_min_code)


def _match_council_in_list(parsed_u, norm_title, clean_norm_title, no_round_title, cand_councils):
    """単一省庁の会議体リストに対して名寄せマッチングを行う。"""
    if not cand_councils:
        return None, None

    # 非廃止（isClosed != True）を優先し、同一条件では名称長降順
    cand_councils = sorted(
        cand_councils,
        key=lambda c: (not bool(c.get("isClosed")), len(c.get("name", ""))),
        reverse=True
    )

    # 2. 固有URLディレクトリ一致（他会議体の親ディレクトリになっていない固有サブディレクトリを最長一致優先）
    all_c_dirs = []
    for c in cand_councils:
        c_url = c.get("officialUrl", "")
        if not c_url:
            continue
        parsed_c = urllib.parse.urlparse(c_url)
        if parsed_c.netloc == parsed_u.netloc:
            dir_c = os.path.dirname(parsed_c.path).rstrip("/")
            if dir_c and len(dir_c) > 10:
                all_c_dirs.append((c, dir_c))

    generic_root_dirs = {"/singi", "/shingi", "/shingikai", "/news", "/seisaku", "/policy", "/committee"}
    specific_dir_matches = []
    broad_dir_matches = []
    for c, dir_c in all_c_dirs:
        if dir_c.lower() in generic_root_dirs:
            continue
        if dir_c + "/" in parsed_u.path or parsed_u.path.rstrip("/") == dir_c:
            has_child_dir = any(
                other_dir != dir_c and other_dir.startswith(dir_c + "/")
                for _, other_dir in all_c_dirs
            )
            score_tuple = (not bool(c.get("isClosed")), len(dir_c), len(c.get("name", "")))
            if not has_child_dir:
                specific_dir_matches.append((score_tuple, c))
            else:
                broad_dir_matches.append((score_tuple, c))

    if specific_dir_matches:
        specific_dir_matches.sort(key=lambda x: x[0], reverse=True)
        return specific_dir_matches[0][1], "URL_PATH_MATCH"

    # 3. 鉤括弧名・完全一致（部分一致より完全一致を最優先）
    brackets = re.findall(r'[「『【]([^」』】]+)[」』】]', norm_title)
    for b in brackets:
        b_clean = normalize_text(b).replace(" ", "").replace("　", "")
        for c in cand_councils:
            c_clean = normalize_text(c.get("name", "")).replace(" ", "").replace("　", "")
            if c_clean and c_clean == b_clean:
                return c, "BRACKET_NAME"

    # 4. 会議体名部分一致（空白・回次除去・非廃止優先・最長一致）
    for c in cand_councils:
        c_clean = normalize_text(c.get("name", "")).replace(" ", "").replace("　", "")
        if len(c_clean) >= 4 and (c_clean in clean_norm_title or c_clean in no_round_title):
            return c, "TEXT_CONTAINS"

    # 5. 鉤括弧名・部分一致フォールバック（名称長が近いものを優先）
    partial_bracket_matches = []
    for b in brackets:
        b_clean = normalize_text(b).replace(" ", "").replace("　", "")
        for c in cand_councils:
            c_clean = normalize_text(c.get("name", "")).replace(" ", "").replace("　", "")
            if c_clean and (c_clean in b_clean or b_clean in c_clean):
                score = (not bool(c.get("isClosed")), -abs(len(c_clean) - len(b_clean)), len(c_clean))
                partial_bracket_matches.append((score, c))
    if partial_bracket_matches:
        partial_bracket_matches.sort(key=lambda x: x[0], reverse=True)
        return partial_bracket_matches[0][1], "BRACKET_NAME"

    # 6. URLパス・ディレクトリ一致（広域親ディレクトリの最終フォールバック）
    if broad_dir_matches:
        broad_dir_matches.sort(key=lambda x: x[0], reverse=True)
        return broad_dir_matches[0][1], "URL_PATH_MATCH"

    return None, None


def match_council_from_news_item(item, councils_by_url, councils_by_min):
    """ニュース項目から登録済み会議体（councils）を高精度名寄せマッチング（Drop 68 / 129 / 170）"""
    url = item.get("url", "").rstrip("/")
    title = item.get("title", "")
    orig_min_code = item.get("ministry", "")

    parsed_u = urllib.parse.urlparse(url)
    min_code = _infer_ministry_from_url(url, orig_min_code) or orig_min_code

    # 1. URL完全一致
    if url in councils_by_url:
        return councils_by_url[url], "URL_EXACT"

    norm_title = normalize_text(title)
    clean_norm_title = norm_title.replace(" ", "").replace("　", "")
    no_round_title = re.sub(r'第\d+回', '', clean_norm_title)

    # 優先検索対象: URL推定省庁 -> 元ポータル省庁 -> 親子省庁・外局の共有ドメイン関連省庁
    search_order = []
    for code in (min_code, orig_min_code):
        if code and code not in search_order:
            search_order.append(code)
    for base_code in list(search_order):
        for rel_code in RELATED_MINISTRIES.get(base_code, ()):
            if rel_code not in search_order:
                search_order.append(rel_code)

    for cand_min in search_order:
        matched_c, reason = _match_council_in_list(
            parsed_u, norm_title, clean_norm_title, no_round_title,
            councils_by_min.get(cand_min, [])
        )
        if matched_c is not None:
            return matched_c, reason

    return None, None

def _process_unmatched_news_items(
    data, unmatched_items, rules, councils_by_min, councils_by_url, detected_councils_to_crawl, emit
):
    """
    Daily 走査で既存会議体にマッチしなかった会議系ニュースを処理する (Drop 152 / A-2)。
    1. コア名称一致の既存会議体があれば、URL移転（年次・期替わり新URL）を安全に自動追跡する。
    2. 完全に未知の新設会議体であれば、親ページ逆引き・スラグID採番・最適ルール推定の上で即時登録し、
       同回内のピンポイント巡回（detected_councils_to_crawl）へ追加する。
    """
    if not unmatched_items:
        return 0, 0

    from discovery_modules import (
        extract_council_name_from_news_title,
        get_core_council_name,
        clean_council_name,
        infer_council_category,
        generate_council_slug_id,
        is_non_council_noise,
        is_single_press_or_notice_url,
        is_individual_meeting_subpage_url,
        normalize_url,
        get_url_clean_key,
        get_max_seq,
        resolve_parent_url_from_press_release,
    )
    from discover_councils import infer_scraping_rule_for_council

    rejected_ids, rejected_names_raw, rejected_urls_raw = _resolve_crawler_attr('get_rejected_identifiers', get_rejected_identifiers)()
    rejected_names = set(rejected_names_raw or ())
    for rn in list(rejected_names):
        cn = clean_council_name(rn)
        if cn:
            rejected_names.add(cn)
    rejected_urls = {normalize_url(u) for u in (rejected_urls_raw or ()) if u}
    rejected_clean_keys = {get_url_clean_key(u) for u in (rejected_urls_raw or ()) if u and get_url_clean_key(u)}

    all_portal_urls = set()
    for m_info in (data.get("ministries") or {}).values():
        if isinstance(m_info, dict):
            for pu in (m_info.get("councilsUrls") or []):
                if pu:
                    all_portal_urls.add(normalize_url(pu))
            for np_def in (m_info.get("newsPortals") or []):
                if isinstance(np_def, dict) and np_def.get("url"):
                    all_portal_urls.add(normalize_url(np_def["url"]))

    councils_list = data.setdefault("councils", [])
    existing_urls = {normalize_url(c.get("officialUrl", "")) for c in councils_list if c.get("officialUrl")}
    used_ids = {c.get("id") for c in councils_list if c.get("id")}
    next_seq = get_max_seq(councils_list) + 1
    scraping_rules = data.setdefault("scrapingRules", {})
    categories_def = data.get("categories") or {}
    search_kws = [
        "審議会", "検討会", "委員会", "部会", "分科会", "懇談会", "ワーキンググループ",
        "ワーキング・グループ", "スタディグループ", "スタディ・グループ", "WG", "SG",
        "審査会", "研究会", "プロジェクトチーム", "タスクフォース", "有識者会議",
        "本部", "推進会議", "円卓会議", "会議", "協議会"
    ]
    sub_keywords = ("部会", "分科会", "小委員会", "委員会", "ワーキンググループ", "検討会", "研究会", "審査会", "専門家会合", "タスクフォース")
    now_ts = datetime.now().strftime("%Y/%m/%d %H:%M")

    added_councils = 0
    migrated_urls = 0
    seen_core_pairs = set()

    for item in unmatched_items:
        raw_title = (item.get("title") or "").strip()
        item_url = (item.get("url") or "").strip()
        min_code = normalize_ministry_code(item.get("ministry", ""))
        if not raw_title or not item_url or not min_code:
            continue

        cand_name = extract_council_name_from_news_title(raw_title, search_kws)
        if not cand_name or len(cand_name) < 4:
            continue
        if is_non_council_noise(cand_name, raw_title, item_url):
            continue

        cand_core = get_core_council_name(cand_name)
        if not cand_core or (min_code, cand_core) in seen_core_pairs:
            continue
        seen_core_pairs.add((min_code, cand_core))

        clean_cand = clean_council_name(cand_name)
        if cand_name in rejected_names or (clean_cand and clean_cand in rejected_names):
            continue
        if normalize_url(item_url) in rejected_urls:
            continue

        resolved_url = resolve_parent_url_from_press_release(item_url, cand_name, min_code)
        if is_single_press_or_notice_url(resolved_url) or is_individual_meeting_subpage_url(resolved_url) or (is_single_press_or_notice_url(item_url) and resolved_url == item_url):
            continue
        if is_non_council_noise(cand_name, raw_title, resolved_url) or (
            resolved_url == item_url and is_preliminary_notice_page(resolved_url, raw_title, check_generic=False)
        ):
            continue

        norm_res = normalize_url(resolved_url)
        clean_res_key = get_url_clean_key(resolved_url)
        if (
            not norm_res
            or norm_res in all_portal_urls
            or norm_res in rejected_urls
            or (clean_res_key and clean_res_key in rejected_clean_keys)
            or is_generic_index_url(resolved_url, cand_name, ministry=min_code)
        ):
            continue

        # 1. 既存会議体とのコア名称一致チェック（年度切替 URL 移転の自動追跡）
        same_min_councils = councils_by_min.get(min_code, [])
        matched_core_c = next(
            (c for c in same_min_councils if not c.get("isClosed") and get_core_council_name(c.get("name", "")) == cand_core),
            None
        )
        if matched_core_c is not None:
            old_url = (matched_core_c.get("officialUrl") or "").strip()
            if normalize_url(old_url) != norm_res and norm_res not in existing_urls:
                cid_m = matched_core_c["id"]
                if matched_core_c.get("manualLock"):
                    emit(f"  ℹ️ [URL移転候補 (manualLock保護)] [{cid_m}] {matched_core_c.get('name')} -> {resolved_url}")
                else:
                    if old_url and not matched_core_c.get("archiveUrl"):
                        matched_core_c["archiveUrl"] = old_url
                    matched_core_c["officialUrl"] = resolved_url
                    existing_urls.add(norm_res)
                    councils_by_url[resolved_url.rstrip("/")] = matched_core_c
                    if cid_m not in detected_councils_to_crawl:
                        detected_councils_to_crawl[cid_m] = (matched_core_c, f"URL_MIGRATION ({raw_title})", item.get("date", ""))
                    migrated_urls += 1
                    emit(f"  🔄 [URL移転自動追跡] [{cid_m}] {matched_core_c.get('name')}: {old_url} -> {resolved_url}")
            continue

        # 2. 新規 URL・サフィックス重複ガード
        if norm_res in existing_urls:
            continue
        n1 = re.sub(r'\s+', '', cand_name)
        is_suffix_dup = False
        for ex_c in same_min_councils:
            n2 = re.sub(r'\s+', '', ex_c.get("name", ""))
            if not n2:
                continue
            if n1 == n2:
                is_suffix_dup = True
                break
            if len(n1) >= 4 and len(n2) >= 4 and any(k in n1 for k in sub_keywords) and any(k in n2 for k in sub_keywords):
                if (n2.endswith(n1) and not n2.startswith(n1)) or (n1.endswith(n2) and not n1.startswith(n2)):
                    is_suffix_dup = True
                    break
        if is_suffix_dup:
            continue

        # 3. 純粋新規会議体として登録し、同一実行内で初回クロールを実行
        council_id, next_seq = generate_council_slug_id(min_code, resolved_url, used_ids, next_seq)
        if council_id in rejected_ids:
            continue
        used_ids.add(council_id)
        category, _ = infer_council_category(f"{cand_name} {raw_title}", categories_def)
        new_c = {
            "id": council_id,
            "name": cand_name,
            "ministry": min_code,
            "category": category,
            "officialUrl": resolved_url,
            "isNew": True,
            "isNewlyDiscovered": True,
            "discoveredAt": now_ts,
            "discoverySource": "ministry_news"
        }
        councils_list.append(new_c)
        councils_by_min.setdefault(min_code, []).append(new_c)
        councils_by_url[resolved_url.rstrip("/")] = new_c
        existing_urls.add(norm_res)

        inferred_rule = infer_scraping_rule_for_council(resolved_url)
        scraping_rules[council_id] = inferred_rule
        if isinstance(rules, dict):
            rules[council_id] = inferred_rule

        detected_councils_to_crawl[council_id] = (new_c, f"NEW_COUNCIL_DISCOVERY ({raw_title})", item.get("date", ""))
        added_councils += 1
        emit(f"  ✨ [Daily未マッチ新規会議体登録] [{min_code}] {council_id}: {cand_name} -> {resolved_url}")

    return added_councils, migrated_urls

