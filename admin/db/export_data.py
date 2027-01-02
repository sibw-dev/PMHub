#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PMHub Database Exporter (export_data.py)
========================================
Exports data from SQLite database (admin/pmhub.db) into two separate JSON files:
1. docs/data.json: Slimmed down public dataset for Cloudflare Pages portal.
2. admin/admin_data.json: Crawler configurations, scraping rules, crawl statuses, and manual locks.

Deterministic output: Sorted keys and items to guarantee reproducible diffs.
"""

import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_ADMIN_DIR = str(Path(__file__).resolve().parent.parent)
if _ADMIN_DIR not in sys.path:
    sys.path.insert(0, _ADMIN_DIR)
from db.io_helpers import open_db, safe_write_json
from db.mappers import (
    row_to_council_dict,
    row_to_council_material_dict,
    row_to_crawl_status_dict,
    row_to_material_dict,
    row_to_meeting_dict,
    row_to_rejected_council_dict,
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = BASE_DIR / "admin" / "pmhub.db"
DEFAULT_PUBLIC_JSON = BASE_DIR / "docs" / "data.json"
DEFAULT_ARCHIVE_JSON = BASE_DIR / "docs" / "data_archive.json"
DEFAULT_ADMIN_JSON = BASE_DIR / "admin" / "admin_data.json"
DEFAULT_REJECTED_JSON = BASE_DIR / "admin" / "rejected_councils.json"
MAX_ARCHIVE_SHARD_BYTES = 10 * 1024 * 1024  # 10 MiB per archive shard


def _load_configs_and_rejected(cur: sqlite3.Cursor) -> Tuple[str, Dict[str, Any], List[Dict[str, Any]]]:
    meta_rows = cur.execute("SELECT key, value FROM metadata;").fetchall()
    metadata = {row["key"]: row["value"] for row in meta_rows}
    last_crawl_time = metadata.get("lastCrawlTime", "")

    configs: Dict[str, Any] = {}
    for r in cur.execute("SELECT key, value_json FROM admin_configs;").fetchall():
        try:
            configs[r["key"]] = json.loads(r["value_json"])
        except (json.JSONDecodeError, TypeError, ValueError):
            configs[r["key"]] = {}

    rejected_councils: List[Dict[str, Any]] = []
    try:
        r_rows = cur.execute(
            "SELECT id, name, ministry, category, official_url, rejected_at, reason "
            "FROM rejected_councils ORDER BY id ASC;"
        ).fetchall()
        rejected_councils = [row_to_rejected_council_dict(r) for r in r_rows]
    except sqlite3.Error as e_rej_load:
        print(f"[WARN] Failed to load rejected_councils from table: {e_rej_load}", file=sys.stderr)

    if not rejected_councils:
        rejected_councils = configs.get("rejectedCouncils", [])
    return last_crawl_time, configs, rejected_councils


def _load_councils_export(
    cur: sqlite3.Cursor,
) -> Tuple[List[Dict[str, Any]], List[str], List[str], Dict[str, Dict[str, str]]]:
    council_mats_map: Dict[str, List[Dict[str, Any]]] = {}
    council_mat_locks: List[str] = []
    for r in cur.execute(
        "SELECT council_id, name, url, type, manual_lock FROM council_materials ORDER BY id ASC;"
    ).fetchall():
        cid = r["council_id"]
        if r["manual_lock"]:
            council_mat_locks.append(f"{cid}:{r['url']}")
        council_mats_map.setdefault(cid, []).append(
            row_to_council_material_dict(r, include_pmm=False, include_manual_lock=False)
        )

    councils_with_new_meetings = {
        row["council_id"]
        for row in cur.execute("SELECT DISTINCT council_id FROM meetings WHERE is_newly_discovered = 1;").fetchall()
    }

    councils_public: List[Dict[str, Any]] = []
    council_locks: List[str] = []
    council_crawl_meta: Dict[str, Dict[str, str]] = {}
    for r in cur.execute(
        "SELECT id, ministry, category, name, official_url, archive_url, description, "
        "past_year_count, is_closed, closed_reason, manual_lock, "
        "is_newly_discovered, discovered_at, discovery_source "
        "FROM councils ORDER BY id ASC;"
    ).fetchall():
        cid = r["id"]
        if r["manual_lock"]:
            council_locks.append(cid)
        c_meta = {}
        if r["discovered_at"]:
            c_meta["discoveredAt"] = r["discovered_at"]
        if r["discovery_source"]:
            c_meta["discoverySource"] = r["discovery_source"]
        if c_meta:
            council_crawl_meta[cid] = c_meta
        councils_public.append(
            row_to_council_dict(
                r,
                council_materials=council_mats_map.get(cid, []),
                include_manual_lock=False,
                include_crawl_meta=False,
                force_newly_discovered=(cid in councils_with_new_meetings),
            )
        )
    return councils_public, council_locks, council_mat_locks, council_crawl_meta


def _load_meetings_export(
    cur: sqlite3.Cursor,
) -> Tuple[List[Dict[str, Any]], List[str], List[str], Dict[str, Dict[str, str]]]:
    mats_map: Dict[str, List[Dict[str, Any]]] = {}
    mat_locks: List[str] = []
    for r in cur.execute(
        "SELECT meeting_id, name, url, type, is_private, manual_lock FROM materials ORDER BY id ASC;"
    ).fetchall():
        mid = r["meeting_id"]
        if r["manual_lock"]:
            mat_locks.append(f"{mid}:{r['url']}")
        mats_map.setdefault(mid, []).append(
            row_to_material_dict(r, include_pmm=False, include_manual_lock=False)
        )

    meetings_public: List[Dict[str, Any]] = []
    meeting_locks: List[str] = []
    meeting_crawl_meta: Dict[str, Dict[str, str]] = {}
    for r in cur.execute(
        "SELECT id, council_id, name, date, round, official_url, summary, "
        "tags_json, is_date_unconfirmed, is_newly_discovered, "
        "discovered_at, last_updated_from_crawl, manual_lock "
        "FROM meetings ORDER BY date DESC, id ASC;"
    ).fetchall():
        mid = r["id"]
        if r["manual_lock"]:
            meeting_locks.append(mid)
        m_meta = {}
        if r["discovered_at"]:
            m_meta["discoveredAt"] = r["discovered_at"]
        if r["last_updated_from_crawl"]:
            m_meta["lastUpdatedFromCrawl"] = r["last_updated_from_crawl"]
        if m_meta:
            meeting_crawl_meta[mid] = m_meta
        meetings_public.append(
            row_to_meeting_dict(
                r,
                materials=mats_map.get(mid, []),
                include_manual_lock=False,
                include_crawl_meta=False,
            )
        )
    return meetings_public, meeting_locks, mat_locks, meeting_crawl_meta


def _split_and_shard_meetings(
    meetings_public: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[List[Dict[str, Any]]], List[str], int]:
    two_years_ago = (datetime.now() - timedelta(days=730)).strftime("%Y/%m/%d")
    meetings_active: List[Dict[str, Any]] = []
    meetings_archive: List[Dict[str, Any]] = []
    total_materials_count = 0

    for m_dict in meetings_public:
        total_materials_count += len(m_dict.get("materials", []))
        m_date = (m_dict.get("date") or "").replace("-", "/")
        if m_date >= two_years_ago:
            meetings_active.append(m_dict)
        else:
            meetings_archive.append(m_dict)

    archive_chunks: List[List[Dict[str, Any]]] = []
    if meetings_archive:
        base_overhead = len(b'{"meetings":[]}')
        current_chunk: List[Dict[str, Any]] = []
        current_bytes = base_overhead
        for m_dict in meetings_archive:
            item_bytes = len(json.dumps(m_dict, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            added_bytes = item_bytes + (1 if current_chunk else 0)
            if current_chunk and (current_bytes + added_bytes) > MAX_ARCHIVE_SHARD_BYTES:
                archive_chunks.append(current_chunk)
                current_chunk = [m_dict]
                current_bytes = base_overhead + item_bytes
            else:
                current_chunk.append(m_dict)
                current_bytes += added_bytes
        if current_chunk:
            archive_chunks.append(current_chunk)

    archive_files = [f"data_archive_{idx}.json" for idx in range(1, len(archive_chunks) + 1)]
    return meetings_active, meetings_archive, archive_chunks, archive_files, total_materials_count


def _write_archive_shards(
    archive_json_path: Path,
    archive_files: List[str],
    archive_chunks: List[List[Dict[str, Any]]],
) -> List[Tuple[str, float]]:
    archive_dir = archive_json_path.parent
    archive_shard_sizes: List[Tuple[str, float]] = []
    for shard_name, chunk in zip(archive_files, archive_chunks):
        shard_path = archive_dir / shard_name
        print(f"[INFO] Writing archive shard JSON to {shard_path} ({len(chunk)} meetings)...")
        safe_write_json(shard_path, {"meetings": chunk}, minify=True)
        archive_shard_sizes.append((shard_name, shard_path.stat().st_size / (1024 * 1024)))

    if archive_json_path.exists():
        try:
            archive_json_path.unlink()
            print(f"[INFO] Removed legacy single archive JSON: {archive_json_path}")
        except OSError as e_rm:
            print(f"[WARN] Failed to remove legacy archive JSON {archive_json_path}: {e_rm}", file=sys.stderr)

    expected_shards = set(archive_files)
    for old_shard in sorted(archive_dir.glob("data_archive_*.json")):
        if old_shard.name not in expected_shards:
            try:
                old_shard.unlink()
                print(f"[INFO] Removed surplus archive shard: {old_shard}")
            except OSError as e_rm:
                print(f"[WARN] Failed to remove surplus archive shard {old_shard}: {e_rm}", file=sys.stderr)
    return archive_shard_sizes


def export_data(
    db_path: Path = DEFAULT_DB_PATH,
    public_json_path: Path = DEFAULT_PUBLIC_JSON,
    archive_json_path: Optional[Path] = None,
    admin_json_path: Path = DEFAULT_ADMIN_JSON,
    rejected_json_path: Path = DEFAULT_REJECTED_JSON,
) -> bool:
    """Export SQLite database to public and admin JSON files."""
    start_time = time.time()
    if not db_path.exists():
        print(f"[ERROR] Database file not found: {db_path}", file=sys.stderr)
        return False

    if archive_json_path is None:
        archive_json_path = public_json_path.parent / "data_archive.json"

    print(f"[INFO] Exporting data from {db_path}...")
    with open_db(db_path, row_factory=sqlite3.Row) as conn:
        cur = conn.cursor()
        try:
            last_crawl_time, configs, rejected_councils = _load_configs_and_rejected(cur)
            councils_public, council_locks, council_mat_locks, council_crawl_meta = _load_councils_export(cur)

            crawl_statuses = {
                r["council_id"]: row_to_crawl_status_dict(r)
                for r in cur.execute(
                    "SELECT council_id, last_attempt, result, result_reason, extraction_method, "
                    "materials_count, dates_count, failure_reason, consecutive_failures, manual_lock_active "
                    "FROM crawl_statuses ORDER BY council_id ASC;"
                ).fetchall()
            }

            scraping_rules: Dict[str, Any] = {}
            for r in cur.execute("SELECT council_id, rule_json FROM scraping_rules ORDER BY council_id ASC;").fetchall():
                try:
                    scraping_rules[r["council_id"]] = json.loads(r["rule_json"])
                except (json.JSONDecodeError, TypeError, ValueError):
                    scraping_rules[r["council_id"]] = {}

            meetings_public, meeting_locks, mat_locks, meeting_crawl_meta = _load_meetings_export(cur)
            meetings_active, meetings_archive, archive_chunks, archive_files, total_materials_count = (
                _split_and_shard_meetings(meetings_public)
            )

            public_dataset = {
                "ministries": configs.get("ministries", {}),
                "councils": councils_public,
                "meetings": meetings_active,
                "categories": configs.get("categories", {}),
                "docTypes": configs.get("docTypes", {}),
                "initialWatchedCouncilIds": configs.get("initialWatchedCouncilIds", []),
                "lastCrawlTime": last_crawl_time,
                "hasArchive": bool(archive_files),
                "archiveFiles": archive_files,
                "totalMeetingsCount": len(meetings_public),
                "totalMaterialsCount": total_materials_count,
            }

            admin_dataset = {
                "lastCrawlTime": last_crawl_time,
                "scrapingRuleTemplates": configs.get("scrapingRuleTemplates", {}),
                "scrapingRules": scraping_rules,
                "crawlStatuses": crawl_statuses,
                "discoveryKeywords": configs.get("discoveryKeywords", []),
                "crawlerConfig": configs.get("crawlerConfig", {}),
                "rejectedCouncils": rejected_councils,
                "initialAlertKeywords": configs.get("initialAlertKeywords", []),
                "manualLocks": {
                    "councils": sorted(council_locks),
                    "meetings": sorted(meeting_locks),
                    "materials": sorted(mat_locks),
                    "councilMaterials": sorted(council_mat_locks),
                },
                "councilCrawlMeta": {k: council_crawl_meta[k] for k in sorted(council_crawl_meta.keys())},
                "meetingCrawlMeta": {k: meeting_crawl_meta[k] for k in sorted(meeting_crawl_meta.keys())},
            }

            print(f"[INFO] Writing public JSON to {public_json_path}...")
            safe_write_json(public_json_path, public_dataset)
            archive_shard_sizes = _write_archive_shards(archive_json_path, archive_files, archive_chunks)
            print(f"[INFO] Writing admin JSON to {admin_json_path}...")
            safe_write_json(admin_json_path, admin_dataset)
            print(f"[INFO] Writing rejected councils JSON to {rejected_json_path}...")
            safe_write_json(rejected_json_path, rejected_councils)

            elapsed = time.time() - start_time
            pub_size_mb = public_json_path.stat().st_size / (1024 * 1024)
            arc_size_mb = sum(sz for _, sz in archive_shard_sizes)
            adm_size_mb = admin_json_path.stat().st_size / (1024 * 1024)
            rej_size_kb = rejected_json_path.stat().st_size / 1024 if rejected_json_path.exists() else 0
            shard_detail = ", ".join(f"{name}: {sz:.2f} MB" for name, sz in archive_shard_sizes) or "none"

            print(f"[SUCCESS] Export completed successfully in {elapsed:.2f}s!")
            print(f"  Public JSON:   {pub_size_mb:.2f} MB ({len(councils_public)} councils, {len(meetings_active)} active meetings)")
            print(f"  Archive JSON:  {arc_size_mb:.2f} MB total across {len(archive_shard_sizes)} shards ({len(meetings_archive)} archived meetings) [{shard_detail}]")
            print(f"  Admin JSON:    {adm_size_mb:.2f} MB ({len(scraping_rules)} rules, {len(crawl_statuses)} statuses)")
            print(f"  Rejected JSON: {rej_size_kb:.2f} KB ({len(rejected_councils)} rejected councils)")
            return True

        except Exception as e:
            print(f"[ERROR] Export failed: {e}", file=sys.stderr)
            import traceback
            traceback.print_exc()
            return False


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="PMHub Database Exporter")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to SQLite database")
    parser.add_argument("--public-json", type=Path, default=DEFAULT_PUBLIC_JSON, help="Path to docs/data.json")
    parser.add_argument("--archive-json", type=Path, default=None, help="Path to legacy data_archive.json (output shards live in same directory)")
    parser.add_argument("--admin-json", type=Path, default=DEFAULT_ADMIN_JSON, help="Path to admin/admin_data.json")
    parser.add_argument("--rejected-json", type=Path, default=DEFAULT_REJECTED_JSON, help="Path to admin/rejected_councils.json")
    args = parser.parse_args()
    success = export_data(
        db_path=args.db,
        public_json_path=args.public_json,
        archive_json_path=args.archive_json,
        admin_json_path=args.admin_json,
        rejected_json_path=args.rejected_json,
    )
    sys.exit(0 if success else 1)
