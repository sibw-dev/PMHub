# -*- coding: utf-8 -*-
"""
date_parser.py:
HTML本文・テキストからの会議開催日・回次・年号抽出および正規化・妥当性検証ロジック（RF-4）
"""

import re
import unicodedata
from datetime import datetime, timedelta
from bs4 import BeautifulSoup

from utils import (
    normalize_japanese_numbers,
    normalize_text,
    parse_japanese_date,
)

INVALID_DATE_PREFIXES = ("1312",)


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
        main_tag = soup.find(['main', 'article'])
        if main_tag and len(main_tag.get_text(strip=True)) > 50:
            return str(main_tag)

        detail_container = soup.find('div', class_=re.compile(r'(p-details|meeting-detail|kaigi-detail)', re.I))
        if detail_container and len(detail_container.get_text(strip=True)) > 50:
            return str(detail_container)

        block_tags = ['div', 'section']
        candidates = []
        for tag_name in block_tags:
            for el in soup.find_all(tag_name, id=re.compile(r'\b(main|content)\b|^l-(main|content)', re.I)):
                candidates.append(el)
            for el in soup.find_all(tag_name, class_=re.compile(r'\b(main|content)\b|^l-(main|content)', re.I)):
                candidates.append(el)

        body_text_len = len(soup.body.get_text(strip=True)) if soup.body else 0
        if candidates:
            best_el = max(candidates, key=lambda el: len(el.get_text(strip=True)))
            best_len = len(best_el.get_text(strip=True))
            if best_len > 100 and (body_text_len == 0 or best_len >= body_text_len * 0.3):
                return str(best_el)

        return str(soup.body) if soup.body else str(soup)
    except (ValueError, TypeError, AttributeError):
        return html_str


def validate_and_normalize_date(date_str):
    """
    抽出された日付文字列が実在する妥当な日付（1990年〜現在年+2、月1〜12、日1〜31）であるかを検証し、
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


def extract_clean_dates_from_html(
    html_str,
    date_regex_pattern=r'(?<![\d\w\/\-])(?:(?:令和|平成)(?:\d+|元)年\d{1,2}月\d{1,2}日|\d{4}年\d{1,2}月\d{1,2}日|\d{4}[/-]\d{1,2}[/-]\d{1,2})(?![\d\w\/\-])',
):
    """更新日・掲載日などのノイズや不正パターンを除去して会議開催日を抽出"""
    cleaned_html = clean_html_for_dates(html_str)
    cleaned_html = unicodedata.normalize('NFKC', cleaned_html)
    cleaned_html = normalize_japanese_numbers(cleaned_html)
    # CR-126: 行政サイト日付誤植補正（例: 令和元年11年15日 -> 令和元年11月15日）
    cleaned_html = re.sub(
        r'((?:令和|平成|昭和)\s*(?:\d+|元)\s*年|\b\d{4}\s*年)\s*(\d{1,2})\s*年\s*(\d{1,2})\s*日',
        r'\1\2月\3日',
        cleaned_html
    )
    # CR-126: 複数日範囲表記の開始日抽出補正（例: 4月13～17日 -> 4月13日）
    cleaned_html = re.sub(
        r'(\d{1,2})\s*月\s*(\d{1,2})\s*[～~ー―\-\u301C\uFF5E]\s*(?:\d{1,2}\s*月\s*)?\d{1,2}\s*日',
        r'\1月\2日',
        cleaned_html
    )
    # 和暦・西暦表記内の空白を除去
    cleaned_html = re.sub(
        r'(?:(令和|平成)\s*(\d+|元)|\b(\d{4}))\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日',
        lambda m: f"{m.group(1)}{m.group(2)}年{m.group(4)}月{m.group(5)}日" if m.group(1) else f"{m.group(3)}年{m.group(4)}月{m.group(5)}日",
        cleaned_html
    )

    # 年号併記の括弧を除去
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

    explicit_matches = re.findall(
        r'(?:実施日|開催日|開催日時)\s*[:：]?\s*((?:(?:令和|平成)(?:\d+|元)年|\d{4}年)\d{1,2}月\d{1,2}日|\d{4}[/-]\d{1,2}[/-]\d{1,2})',
        cleaned_html
    )
    valid_explicit = []
    for em in explicit_matches:
        em_str = em[0] if isinstance(em, tuple) else em
        vd = validate_and_normalize_date(normalize_japanese_numbers(em_str))
        if vd and vd not in valid_explicit:
            valid_explicit.append(vd)

    filtered_dates = []
    for d in flat_raw_dates:
        escaped_d = re.escape(d)
        if re.search(
            r'(?:更新日|最終更新|掲載日|公表日|作成日|ページID|copyright|施行期日|施行日|施行|適用期日|適用日|公布の日|公布日|施行予定|適用予定)[^。\n]{0,30}' + escaped_d,
            cleaned_html,
            re.I
        ):
            continue
        valid_d = validate_and_normalize_date(d)
        if valid_d:
            filtered_dates.append(valid_d)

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
    unique_past_year_dates = {dt.strftime('%Y-%m-%d') for dt in parsed_dates if one_year_ago <= dt <= ref_date}
    return len(unique_past_year_dates), True


def extract_session_numbers(text):
    if not text:
        return set()
    t_norm = normalize_japanese_numbers(normalize_text(str(text)))
    nums = set()
    for m in re.findall(r'第\s*(\d+)\s*回', t_norm):
        nums.add(int(m))
    for m in re.findall(r'dai\s*(\d+)', t_norm, re.IGNORECASE):
        nums.add(int(m))
    for m in re.findall(r'[/_](\d{1,3})(?:[_.]|pdf|giji)', t_norm, re.IGNORECASE):
        nums.add(int(m))
    return nums


def extract_years(text):
    if not text:
        return set()
    t_norm = normalize_text(str(text))
    years = set()
    for r in re.findall(r'令和([元\d]+)年', t_norm):
        val = 1 if r == '元' else int(r)
        years.add(2018 + val)
    for h in re.findall(r'平成([元\d]+)年', text):
        val = 1 if h == '元' else int(h)
        years.add(1988 + val)
    for w in re.findall(r'20\d\d', text):
        years.add(int(w))
    for rf in re.findall(r'[/_]r0?(\d+)', text, re.IGNORECASE):
        years.add(2018 + int(rf))
    for hf in re.findall(r'[/_]h0?(\d+)', text, re.IGNORECASE):
        years.add(1988 + int(hf))
    return years
