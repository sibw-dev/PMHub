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
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

_ADMIN_DIR = str(Path(__file__).resolve().parent.parent)
if _ADMIN_DIR not in sys.path:
    sys.path.insert(0, _ADMIN_DIR)
from db.io_helpers import open_db, safe_write_json

# Paths
BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = BASE_DIR / "admin" / "pmhub.db"
DEFAULT_PUBLIC_JSON = BASE_DIR / "docs" / "data.json"
DEFAULT_ARCHIVE_JSON = BASE_DIR / "docs" / "data_archive.json"
DEFAULT_ADMIN_JSON = BASE_DIR / "admin" / "admin_data.json"
DEFAULT_REJECTED_JSON = BASE_DIR / "admin" / "rejected_councils.json"
MAX_ARCHIVE_SHARD_BYTES = 10 * 1024 * 1024  # 10 MiB per archive shard (well under Cloudflare Pages 25 MiB limit)


def export_data(
    db_path: Path = DEFAULT_DB_PATH,
    public_json_path: Path = DEFAULT_PUBLIC_JSON,
    archive_json_path: Optional[Path] = None,
    admin_json_path: Path = DEFAULT_ADMIN_JSON,
    rejected_json_path: Path = DEFAULT_REJECTED_JSON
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
            # 1. Metadata
            meta_rows = cur.execute("SELECT key, value FROM metadata;").fetchall()
            metadata = {row["key"]: row["value"] for row in meta_rows}
            last_crawl_time = metadata.get("lastCrawlTime", "")

            # 2. Master & Admin Configurations
            config_rows = cur.execute("SELECT key, value_json FROM admin_configs;").fetchall()
            configs = {}
            for r in config_rows:
                try:
                    configs[r["key"]] = json.loads(r["value_json"])
                except Exception:
                    configs[r["key"]] = {}

            ministries = configs.get("ministries", {})
            categories = configs.get("categories", {})
            doc_types = configs.get("docTypes", {})
            templates = configs.get("scrapingRuleTemplates", {})
            discovery_keywords = configs.get("discoveryKeywords", [])
            crawler_config = configs.get("crawlerConfig", {})
            initial_alert_keywords = configs.get("initialAlertKeywords", [])
            initial_watched_council_ids = configs.get("initialWatchedCouncilIds", [])

            # Fetch rejected councils from dedicated table (Drop 80 SSOT)
            rejected_councils = []
            try:
                r_rows = cur.execute("""
                    SELECT id, name, ministry, category, official_url, rejected_at, reason
                    FROM rejected_councils
                    ORDER BY id ASC;
                """).fetchall()
                for r in r_rows:
                    rejected_councils.append({
                        "id": r["id"],
                        "name": r["name"],
                        "ministry": r["ministry"] or "",
                        "category": r["category"] or "COUNCIL",
                        "officialUrl": r["official_url"] or "",
                        "rejectedAt": r["rejected_at"] or "",
                        "reason": r["reason"] or ""
                    })
            except Exception as e_rej_load:
                print(f"[WARN] Failed to load rejected_councils from table: {e_rej_load}", file=sys.stderr)

            if not rejected_councils:
                rejected_councils = configs.get("rejectedCouncils", [])

            # 3. Councils & Council Materials
            c_mat_rows = cur.execute("""
                SELECT council_id, name, url, type, manual_lock
                FROM council_materials
                ORDER BY id ASC;
            """).fetchall()

            council_mats_map = {}
            council_mat_locks = []
            for r in c_mat_rows:
                cid = r["council_id"]
                mat_item = {"name": r["name"], "url": r["url"]}
                if r["type"] and r["type"].upper() != "PDF":
                    mat_item["type"] = r["type"].upper()
                if r["manual_lock"]:
                    council_mat_locks.append(f"{cid}:{r['url']}")
                council_mats_map.setdefault(cid, []).append(mat_item)

            c_rows = cur.execute("""
                SELECT id, ministry, category, name, official_url, archive_url, description,
                       past_year_count, is_closed, closed_reason, manual_lock,
                       is_newly_discovered, discovered_at, discovery_source
                FROM councils
                ORDER BY id ASC;
            """).fetchall()

            # 最新クロールで新着開催回が追加された会議体IDセット (Drop 76 / 要件1)
            new_c_rows = cur.execute("SELECT DISTINCT council_id FROM meetings WHERE is_newly_discovered = 1;").fetchall()
            councils_with_new_meetings = {row["council_id"] for row in new_c_rows}

            councils_public = []
            council_locks = []
            council_crawl_meta = {}
            for r in c_rows:
                cid = r["id"]
                c_dict = {
                    "id": cid,
                    "ministry": r["ministry"],
                    "category": r["category"],
                    "name": r["name"]
                }
                if r["manual_lock"]:
                    council_locks.append(cid)
                if r["official_url"]:
                    c_dict["officialUrl"] = r["official_url"]
                if r["archive_url"]:
                    c_dict["archiveUrl"] = r["archive_url"]
                if r["description"]:
                    c_dict["description"] = r["description"]
            
                c_dict["pastYearCount"] = r["past_year_count"] if r["past_year_count"] is not None else 0

                # Council materials
                mats = council_mats_map.get(cid, [])
                if mats:
                    c_dict["materials"] = mats

                if r["is_closed"]:
                    c_dict["isClosed"] = True
                    if r["closed_reason"]:
                        c_dict["closedReason"] = r["closed_reason"]

                if r["is_newly_discovered"] or cid in councils_with_new_meetings:
                    c_dict["isNewlyDiscovered"] = True

                c_meta = {}
                if r["discovered_at"]:
                    c_meta["discoveredAt"] = r["discovered_at"]
                if r["discovery_source"]:
                    c_meta["discoverySource"] = r["discovery_source"]
                if c_meta:
                    council_crawl_meta[cid] = c_meta

                councils_public.append(c_dict)

            # 4. Crawl Statuses
            cs_rows = cur.execute("""
                SELECT council_id, last_attempt, result, result_reason, extraction_method,
                       materials_count, dates_count, failure_reason, consecutive_failures, manual_lock_active
                FROM crawl_statuses
                ORDER BY council_id ASC;
            """).fetchall()

            crawl_statuses = {}
            for r in cs_rows:
                cid = r["council_id"]
                crawl_statuses[cid] = {
                    "lastAttempt": r["last_attempt"] or "",
                    "result": r["result"] or "success",
                    "resultReason": r["result_reason"] or "",
                    "extractionMethod": r["extraction_method"] or "rule",
                    "materialsCount": r["materials_count"] or 0,
                    "datesCount": r["dates_count"] or 0,
                    "failureReason": r["failure_reason"] or "",
                    "consecutiveFailures": r["consecutive_failures"] or 0,
                    "manualLockActive": bool(r["manual_lock_active"])
                }

            # 5. Scraping Rules
            rule_rows = cur.execute("""
                SELECT council_id, rule_json
                FROM scraping_rules
                ORDER BY council_id ASC;
            """).fetchall()

            scraping_rules = {}
            for r in rule_rows:
                cid = r["council_id"]
                try:
                    scraping_rules[cid] = json.loads(r["rule_json"])
                except Exception:
                    scraping_rules[cid] = {}

            # 6. Meetings & Materials
            mat_rows = cur.execute("""
                SELECT meeting_id, name, url, type, is_private, manual_lock
                FROM materials
                ORDER BY id ASC;
            """).fetchall()

            mats_map = {}
            mat_locks = []
            for r in mat_rows:
                mid = r["meeting_id"]
                mat_item = {"name": r["name"], "url": r["url"]}
                if r["type"] and r["type"].upper() != "PDF":
                    mat_item["type"] = r["type"].upper()
                if r["is_private"]:
                    mat_item["isPrivate"] = True
                if r["manual_lock"]:
                    mat_locks.append(f"{mid}:{r['url']}")
                mats_map.setdefault(mid, []).append(mat_item)

            m_rows = cur.execute("""
                SELECT id, council_id, name, date, round, official_url, summary,
                       tags_json, is_date_unconfirmed, is_newly_discovered,
                       discovered_at, last_updated_from_crawl, manual_lock
                FROM meetings
                ORDER BY date DESC, id ASC;
            """).fetchall()

            meetings_public = []
            meeting_locks = []
            meeting_crawl_meta = {}
            for r in m_rows:
                mid = r["id"]
                m_dict = {
                    "id": mid,
                    "councilId": r["council_id"],
                    "name": r["name"],
                    "date": r["date"]
                }
                if r["manual_lock"]:
                    meeting_locks.append(mid)
                if r["round"] is not None:
                    m_dict["round"] = r["round"]
                if r["official_url"]:
                    m_dict["officialUrl"] = r["official_url"]
                if r["summary"]:
                    m_dict["summary"] = r["summary"]

                if r["tags_json"]:
                    try:
                        tags = json.loads(r["tags_json"])
                        if tags:
                            m_dict["tags"] = tags
                    except Exception:
                        pass

                if r["is_date_unconfirmed"]:
                    m_dict["isDateUnconfirmed"] = True
                if r["is_newly_discovered"]:
                    m_dict["isNewlyDiscovered"] = True

                m_meta = {}
                if r["discovered_at"]:
                    m_meta["discoveredAt"] = r["discovered_at"]
                if r["last_updated_from_crawl"]:
                    m_meta["lastUpdatedFromCrawl"] = r["last_updated_from_crawl"]
                if m_meta:
                    meeting_crawl_meta[mid] = m_meta

                m_dict["materials"] = mats_map.get(mid, [])
                meetings_public.append(m_dict)

            # --- Split Meetings: Active (last 2 years) vs Archive ---
            two_years_ago = (datetime.now() - timedelta(days=730)).strftime("%Y/%m/%d")
            meetings_active = []
            meetings_archive = []
            total_materials_count = 0

            for m_dict in meetings_public:
                total_materials_count += len(m_dict.get("materials", []))
                m_date = (m_dict.get("date") or "").replace("-", "/")
                if m_date >= two_years_ago:
                    meetings_active.append(m_dict)
                else:
                    meetings_archive.append(m_dict)

            total_meetings_count = len(meetings_public)

            # --- Shard Archive Dataset (docs/data_archive_1.json, data_archive_2.json, ...) ---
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

            # --- Build Public Dataset (docs/data.json) ---
            public_dataset = {
                "ministries": ministries,
                "councils": councils_public,
                "meetings": meetings_active,
                "categories": categories,
                "docTypes": doc_types,
                "initialWatchedCouncilIds": initial_watched_council_ids,
                "lastCrawlTime": last_crawl_time,
                "hasArchive": bool(archive_files),
                "archiveFiles": archive_files,
                "totalMeetingsCount": total_meetings_count,
                "totalMaterialsCount": total_materials_count
            }

            # --- Build Admin Dataset (admin/admin_data.json) ---
            admin_dataset = {
                "lastCrawlTime": last_crawl_time,
                "scrapingRuleTemplates": templates,
                "scrapingRules": scraping_rules,
                "crawlStatuses": crawl_statuses,
                "discoveryKeywords": discovery_keywords,
                "crawlerConfig": crawler_config,
                "rejectedCouncils": rejected_councils,
                "initialAlertKeywords": initial_alert_keywords,
                "manualLocks": {
                    "councils": sorted(council_locks),
                    "meetings": sorted(meeting_locks),
                    "materials": sorted(mat_locks),
                    "councilMaterials": sorted(council_mat_locks)
                },
                "councilCrawlMeta": {k: council_crawl_meta[k] for k in sorted(council_crawl_meta.keys())},
                "meetingCrawlMeta": {k: meeting_crawl_meta[k] for k in sorted(meeting_crawl_meta.keys())}
            }

            print(f"[INFO] Writing public JSON to {public_json_path}...")
            safe_write_json(public_json_path, public_dataset)

            archive_dir = archive_json_path.parent
            archive_shard_sizes = []
            for shard_name, chunk in zip(archive_files, archive_chunks):
                shard_path = archive_dir / shard_name
                print(f"[INFO] Writing archive shard JSON to {shard_path} ({len(chunk)} meetings)...")
                safe_write_json(shard_path, {"meetings": chunk}, minify=True)
                archive_shard_sizes.append((shard_name, shard_path.stat().st_size / (1024 * 1024)))

            # Remove legacy single archive file and any leftover surplus shards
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

            print(f"[INFO] Writing admin JSON to {admin_json_path}...")
            safe_write_json(admin_json_path, admin_dataset)

            print(f"[INFO] Writing rejected councils JSON to {rejected_json_path}...")
            safe_write_json(rejected_json_path, rejected_councils)

            elapsed = time.time() - start_time
            pub_size_mb = public_json_path.stat().st_size / (1024 * 1024)
            arc_size_mb = sum(sz for _, sz in archive_shard_sizes)
            adm_size_mb = admin_json_path.stat().st_size / (1024 * 1024)

            print(f"[SUCCESS] Export completed successfully in {elapsed:.2f}s!")
            rej_size_kb = rejected_json_path.stat().st_size / 1024 if rejected_json_path.exists() else 0
            print(f"  Public JSON:   {pub_size_mb:.2f} MB ({len(councils_public)} councils, {len(meetings_active)} active meetings)")
            shard_detail = ", ".join(f"{name}: {sz:.2f} MB" for name, sz in archive_shard_sizes) or "none"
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
    parser.add_argument("--archive-json", type=Path, default=None, help="Path to docs/data_archive.json")
    parser.add_argument("--admin-json", type=Path, default=DEFAULT_ADMIN_JSON, help="Path to admin/admin_data.json")
    parser.add_argument("--rejected-json", type=Path, default=DEFAULT_REJECTED_JSON, help="Path to admin/rejected_councils.json")
    args = parser.parse_args()

    success = export_data(
        db_path=args.db,
        public_json_path=args.public_json,
        archive_json_path=args.archive_json,
        admin_json_path=args.admin_json,
        rejected_json_path=args.rejected_json
    )
    sys.exit(0 if success else 1)
