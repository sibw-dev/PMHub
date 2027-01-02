# -*- coding: utf-8 -*-
"""
PMHub Shared SQLite Row <-> JSON Dictionary Mappers (admin/db/mappers.py)
=========================================================================
Single source of truth for converting between SQLite rows (snake_case, 0/1 ints)
and public/admin JSON dictionaries (camelCase, booleans) across db_manager,
export_data, sync_from_json, and seed_db.
"""

import json
from typing import Any, Dict, List, Mapping, Optional, Tuple


def _get(row: Any, key: str, default: Any = None) -> Any:
    """Safely read a column from sqlite3.Row or dict."""
    if isinstance(row, Mapping):
        return row.get(key, default)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


def row_to_crawl_status_dict(row: Any) -> Dict[str, Any]:
    return {
        "lastAttempt": _get(row, "last_attempt") or "",
        "result": _get(row, "result") or "success",
        "resultReason": _get(row, "result_reason") or "",
        "extractionMethod": _get(row, "extraction_method") or "rule",
        "materialsCount": _get(row, "materials_count") or 0,
        "datesCount": _get(row, "dates_count") or 0,
        "failureReason": _get(row, "failure_reason") or "",
        "consecutiveFailures": _get(row, "consecutive_failures") or 0,
        "manualLockActive": bool(_get(row, "manual_lock_active")),
    }


def crawl_status_dict_to_params(cid: str, cs: Mapping[str, Any]) -> Tuple[Any, ...]:
    return (
        cid,
        cs.get("lastAttempt", ""),
        cs.get("result", ""),
        cs.get("resultReason", ""),
        cs.get("extractionMethod", ""),
        cs.get("materialsCount", 0),
        cs.get("datesCount", 0),
        cs.get("failureReason", ""),
        cs.get("consecutiveFailures", 0),
        1 if cs.get("manualLockActive") else 0,
    )


def row_to_council_material_dict(
    row: Any,
    include_pmm: bool = False,
    include_manual_lock: bool = True,
) -> Dict[str, Any]:
    item: Dict[str, Any] = {"name": _get(row, "name"), "url": _get(row, "url")}
    m_type = _get(row, "type")
    if m_type and str(m_type).upper() != "PDF":
        item["type"] = str(m_type).upper()
    if include_manual_lock and _get(row, "manual_lock"):
        item["manualLock"] = True
    if include_pmm:
        item["localPath"] = _get(row, "local_path")
        item["downloadStatus"] = _get(row, "download_status") or "pending"
        item["fileSize"] = _get(row, "file_size")
        item["downloadedAt"] = _get(row, "downloaded_at")
    return item


def council_material_dict_to_params(
    cid: str,
    mat: Mapping[str, Any],
    manual_lock: Optional[bool] = None,
) -> Tuple[Any, ...]:
    lock_flag = bool(mat.get("manualLock")) if manual_lock is None else bool(manual_lock)
    return (
        cid,
        mat.get("name", ""),
        mat.get("url", ""),
        mat.get("type", "PDF"),
        1 if lock_flag else 0,
    )


def row_to_council_dict(
    row: Any,
    council_materials: Optional[List[Dict[str, Any]]] = None,
    include_manual_lock: bool = True,
    include_crawl_meta: bool = True,
    force_newly_discovered: bool = False,
) -> Dict[str, Any]:
    c_dict: Dict[str, Any] = {
        "id": _get(row, "id"),
        "ministry": _get(row, "ministry"),
        "category": _get(row, "category"),
        "name": _get(row, "name"),
    }
    if _get(row, "official_url"):
        c_dict["officialUrl"] = _get(row, "official_url")
    if _get(row, "archive_url"):
        c_dict["archiveUrl"] = _get(row, "archive_url")
    if _get(row, "description"):
        c_dict["description"] = _get(row, "description")
    pyc = _get(row, "past_year_count")
    c_dict["pastYearCount"] = pyc if pyc is not None else 0
    if include_manual_lock and _get(row, "manual_lock"):
        c_dict["manualLock"] = True
    if _get(row, "is_closed"):
        c_dict["isClosed"] = True
        if _get(row, "closed_reason"):
            c_dict["closedReason"] = _get(row, "closed_reason")
    if _get(row, "is_newly_discovered") or force_newly_discovered:
        c_dict["isNewlyDiscovered"] = True
    if include_crawl_meta:
        if _get(row, "discovered_at"):
            c_dict["discoveredAt"] = _get(row, "discovered_at")
        if _get(row, "discovery_source"):
            c_dict["discoverySource"] = _get(row, "discovery_source")
    if council_materials:
        c_dict["materials"] = council_materials
    return c_dict


def council_dict_to_params(
    c: Mapping[str, Any],
    *,
    council_id: Optional[str] = None,
    default_category: str = "",
    manual_lock: Optional[bool] = None,
    discovered_at: Optional[str] = None,
    discovery_source: Optional[str] = None,
) -> Tuple[Any, ...]:
    cid = council_id or c.get("id", "")
    lock_flag = bool(c.get("manualLock")) if manual_lock is None else bool(manual_lock)
    disc_at = c.get("discoveredAt", "") if discovered_at is None else discovered_at
    disc_src = c.get("discoverySource", "") if discovery_source is None else discovery_source
    return (
        cid,
        c.get("ministry", ""),
        c.get("category", default_category) or default_category,
        c.get("name", ""),
        c.get("officialUrl", ""),
        c.get("archiveUrl", ""),
        c.get("description", ""),
        c.get("pastYearCount", 0),
        1 if c.get("isClosed") else 0,
        c.get("closedReason", ""),
        1 if lock_flag else 0,
        1 if c.get("isNewlyDiscovered") else 0,
        disc_at,
        disc_src,
    )


def row_to_material_dict(
    row: Any,
    include_pmm: bool = False,
    include_manual_lock: bool = True,
) -> Dict[str, Any]:
    item: Dict[str, Any] = {"name": _get(row, "name"), "url": _get(row, "url")}
    m_type = _get(row, "type")
    if m_type and str(m_type).upper() != "PDF":
        item["type"] = str(m_type).upper()
    if _get(row, "is_private"):
        item["isPrivate"] = True
    if include_manual_lock and _get(row, "manual_lock"):
        item["manualLock"] = True
    if include_pmm:
        item["localPath"] = _get(row, "local_path")
        item["downloadStatus"] = _get(row, "download_status") or "pending"
        item["fileSize"] = _get(row, "file_size")
        item["downloadedAt"] = _get(row, "downloaded_at")
    return item


def material_dict_to_params(
    mid: str,
    mat: Mapping[str, Any],
    manual_lock: Optional[bool] = None,
) -> Tuple[Any, ...]:
    lock_flag = bool(mat.get("manualLock")) if manual_lock is None else bool(manual_lock)
    return (
        mid,
        mat.get("name", ""),
        mat.get("url", ""),
        mat.get("type", "PDF"),
        1 if mat.get("isPrivate") else 0,
        1 if lock_flag else 0,
    )


def row_to_meeting_dict(
    row: Any,
    materials: Optional[List[Dict[str, Any]]] = None,
    include_manual_lock: bool = True,
    include_crawl_meta: bool = True,
) -> Dict[str, Any]:
    m_dict: Dict[str, Any] = {
        "id": _get(row, "id"),
        "councilId": _get(row, "council_id"),
        "name": _get(row, "name"),
        "date": _get(row, "date"),
    }
    if _get(row, "round") is not None:
        m_dict["round"] = _get(row, "round")
    if _get(row, "official_url"):
        m_dict["officialUrl"] = _get(row, "official_url")
    if _get(row, "summary"):
        m_dict["summary"] = _get(row, "summary")
    if include_manual_lock and _get(row, "manual_lock"):
        m_dict["manualLock"] = True
    tags_raw = _get(row, "tags_json")
    if tags_raw:
        try:
            tags = json.loads(tags_raw)
            if tags:
                m_dict["tags"] = tags
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    if _get(row, "is_date_unconfirmed"):
        m_dict["isDateUnconfirmed"] = True
    if _get(row, "is_newly_discovered"):
        m_dict["isNewlyDiscovered"] = True
    if include_crawl_meta:
        if _get(row, "discovered_at"):
            m_dict["discoveredAt"] = _get(row, "discovered_at")
        if _get(row, "last_updated_from_crawl"):
            m_dict["lastUpdatedFromCrawl"] = _get(row, "last_updated_from_crawl")
    m_dict["materials"] = list(materials) if materials is not None else []
    return m_dict


def meeting_dict_to_params(
    m: Mapping[str, Any],
    *,
    manual_lock: Optional[bool] = None,
    discovered_at: Optional[str] = None,
    last_updated_from_crawl: Optional[str] = None,
    infer_unconfirmed_from_2099: bool = True,
) -> Tuple[Any, ...]:
    tags = m.get("tags")
    tags_json = json.dumps(tags, ensure_ascii=False) if tags else None
    is_unconf = 1 if (
        m.get("isDateUnconfirmed")
        or (infer_unconfirmed_from_2099 and m.get("date") == "2099/01/01")
    ) else 0
    lock_flag = bool(m.get("manualLock")) if manual_lock is None else bool(manual_lock)
    disc_at = m.get("discoveredAt", "") if discovered_at is None else discovered_at
    last_upd = m.get("lastUpdatedFromCrawl", "") if last_updated_from_crawl is None else last_updated_from_crawl
    return (
        m.get("id", ""),
        m.get("councilId", ""),
        m.get("name", ""),
        m.get("date", ""),
        m.get("round"),
        m.get("officialUrl", ""),
        m.get("summary", ""),
        tags_json,
        is_unconf,
        1 if m.get("isNewlyDiscovered") else 0,
        disc_at,
        last_upd,
        1 if lock_flag else 0,
    )


def row_to_rejected_council_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": _get(row, "id"),
        "name": _get(row, "name"),
        "ministry": _get(row, "ministry") or "",
        "category": _get(row, "category") or "COUNCIL",
        "officialUrl": _get(row, "official_url") or "",
        "rejectedAt": _get(row, "rejected_at") or "",
        "reason": _get(row, "reason") or "",
    }


def rejected_council_dict_to_params(rc: Mapping[str, Any]) -> Tuple[Any, ...]:
    cid = str(rc.get("id", "")).strip()
    ministry = rc.get("ministry") or (cid.split("-")[0].upper() if "-" in cid else "")
    return (
        cid,
        rc.get("name", ""),
        ministry,
        rc.get("category") or "COUNCIL",
        rc.get("officialUrl") or rc.get("url") or "",
        rc.get("rejectedAt") or "",
        rc.get("reason") or "",
    )
