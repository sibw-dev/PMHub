# -*- coding: utf-8 -*-
"""
admin/ministry_registry.py:
省庁ドメイン逆引き・外局パス優先解決・共有ドメイン関連省庁・共通会議キーワードの
単一情報源（SSoT）。admin_configs.ministries のドメイン設定から動的に同期される。
"""

import urllib.parse
from typing import Dict, Mapping, Optional, Sequence, Tuple

NEWS_MEETING_KEYWORDS: Tuple[str, ...] = (
    "審議会", "検討会", "部会", "委員会", "懇談会", "ワーキング", "タスクフォース",
    "分科会", "研究会", "有識者会議",
    "推進会議", "検討会議", "検証会議", "連絡会議", "調整会議", "対策会議",
    "戦略会議", "関係府省庁会議", "関係閣僚会議", "専門家会合", "審査会合",
    "円卓会議", "調査会",
)

NEWS_NAV_EXCLUDES: Tuple[str, ...] = (
    "トップページ", "目次", "プライバシーポリシー", "アクセシビリティ",
    "リンク集", "免責事項", "採用", "公募", "人事異動",
    "の委員について", "委員の任命", "委員の選任", "委員について",
)

SUB_COUNCIL_KEYWORDS: Tuple[str, ...] = (
    "部会", "分科会", "小委員会", "委員会", "ワーキンググループ",
    "検討会", "研究会", "審査会", "専門家会合", "タスクフォース",
)

RELATED_MINISTRIES: Dict[str, Tuple[str, ...]] = {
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

# DB 未ロード時のデフォルト逆引きマップ（外局固有サブドメインを含む）
DEFAULT_DOMAIN_TO_MINISTRY: Dict[str, str] = {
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

# 共有オブジェクト同一性を維持するためのミュータブル逆引きマップ
DOMAIN_TO_MINISTRY: Dict[str, str] = dict(DEFAULT_DOMAIN_TO_MINISTRY)

PATH_PREFIX_TO_MINISTRY: Tuple[Tuple[str, str, str], ...] = (
    ("moj.go.jp", "/isa/", "ISA"),
    ("mext.go.jp", "/sports/", "JSA"),
    ("mod.go.jp", "/atla/", "ATLA"),
    ("mlit.go.jp", "/kankocho/", "JTA"),
)

# 複数省庁・外局の domains に共有記載される親省庁ベースドメイン
_PARENT_DOMAINS: Dict[str, str] = {
    "cao.go.jp": "CAO",
    "cas.go.jp": "CAS",
    "meti.go.jp": "METI",
    "mext.go.jp": "MEXT",
    "maff.go.jp": "MAFF",
    "moj.go.jp": "MOJ",
    "mof.go.jp": "MOF",
    "mod.go.jp": "MOD",
    "mlit.go.jp": "MLIT",
    "soumu.go.jp": "MIC",
    "npa.go.jp": "NPA",
}


def build_domain_to_ministry_map(
    ministries_cfg: Optional[Mapping[str, object]],
) -> Dict[str, str]:
    """
    admin_configs.ministries 辞書からホスト名 -> 省庁コード逆引きマップを動的構築する。
    固有サブドメインを持つ外局（例: enecho.meti.go.jp -> ANRE）を親省庁より優先し、
    複数省庁に共有記載されたドメインは親省庁コードへ解決する。
    """
    result = dict(DEFAULT_DOMAIN_TO_MINISTRY)
    if not isinstance(ministries_cfg, Mapping) or not ministries_cfg:
        return result

    # ドメイン -> 登録省庁コード集合を収集
    domain_owners: Dict[str, list] = {}
    for raw_code, m_info in ministries_cfg.items():
        if not isinstance(m_info, Mapping):
            continue
        code = str(raw_code).strip().upper()
        domains: Sequence[str] = m_info.get("domains") or ()  # type: ignore[assignment]
        for dom in domains:
            d = str(dom).strip().lower().lstrip(".")
            if d.startswith("www."):
                d = d[4:]
            if not d:
                continue
            owners = domain_owners.setdefault(d, [])
            if code not in owners:
                owners.append(code)

    for dom, owners in domain_owners.items():
        if dom in _PARENT_DOMAINS:
            chosen = _PARENT_DOMAINS[dom]
        elif len(owners) == 1:
            chosen = owners[0]
        else:
            # 複数登録時: デフォルト定義があれば優先、なければサブドメイン先頭一致でない先頭を採用
            chosen = DEFAULT_DOMAIN_TO_MINISTRY.get(dom) or owners[0]
        result[dom] = chosen
        if not dom.startswith(("www", "da.")):
            result[f"www.{dom}"] = chosen
    return result


def sync_domain_map_from_ministries(
    ministries_cfg: Optional[Mapping[str, object]],
) -> Dict[str, str]:
    """DOMAIN_TO_MINISTRY をインプレース更新し、他モジュールからの参照同一性を維持する。"""
    updated = build_domain_to_ministry_map(ministries_cfg)
    DOMAIN_TO_MINISTRY.clear()
    DOMAIN_TO_MINISTRY.update(updated)
    return DOMAIN_TO_MINISTRY


def infer_ministry_from_url(
    url: str,
    fallback_min_code: str = "",
    domain_map: Optional[Mapping[str, str]] = None,
) -> str:
    """URL のパスプレフィックスおよびドメインから真の省庁・外局コードを推定する。"""
    if not url:
        return fallback_min_code
    parsed_u = urllib.parse.urlparse(url)
    host = parsed_u.netloc.lower()
    path_l = parsed_u.path.lower()
    for dom_suffix, prefix, agency_code in PATH_PREFIX_TO_MINISTRY:
        if (host == dom_suffix or host.endswith("." + dom_suffix)) and path_l.startswith(prefix):
            return agency_code
    lookup = domain_map if domain_map is not None else DOMAIN_TO_MINISTRY
    if host in lookup:
        return lookup[host]
    bare_host = host[4:] if host.startswith("www.") else host
    if bare_host in lookup:
        return lookup[bare_host]
    return fallback_min_code
