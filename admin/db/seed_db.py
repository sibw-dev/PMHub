#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PMHub Database Seeder (seed_db.py)
==================================
Initializes SQLite database (admin/pmhub.db) from existing JSON datasets:
- docs/data.json
- docs/data_archive_*.json (or legacy docs/data_archive.json)
- admin/admin_data.json
- admin/rejected_councils.json

Preserves existing PMM local download statuses when re-seeding an existing DB.
"""

import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_ADMIN_DIR = str(Path(__file__).resolve().parent.parent)
if _ADMIN_DIR not in sys.path:
    sys.path.insert(0, _ADMIN_DIR)
from db.io_helpers import open_db, open_db_connection, resolve_archive_paths
from db.mappers import (
    council_dict_to_params,
    council_material_dict_to_params,
    crawl_status_dict_to_params,
    material_dict_to_params,
    meeting_dict_to_params,
    rejected_council_dict_to_params,
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = BASE_DIR / "admin" / "pmhub.db"
DEFAULT_SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
DEFAULT_PUBLIC_JSON = BASE_DIR / "docs" / "data.json"
DEFAULT_ARCHIVE_JSON = BASE_DIR / "docs" / "data_archive.json"
DEFAULT_ADMIN_JSON = BASE_DIR / "admin" / "admin_data.json"
DEFAULT_REJECTED_JSON = BASE_DIR / "admin" / "rejected_councils.json"


def init_db(db_path: Path, schema_path: Path) -> sqlite3.Connection:
    """Create tables from schema.sql and return open connection."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        try:
            db_path.unlink()
        except OSError:
            pass
    conn = open_db_connection(db_path, timeout=30.0, foreign_keys=True)
    with open(schema_path, "r", encoding="utf-8") as f:
        schema_sql = f.read()
    conn.executescript(schema_sql)
    return conn


def _capture_download_statuses(db_path: Path) -> Tuple[Dict[Tuple[str, str], tuple], Dict[Tuple[str, str], tuple]]:
    saved_mats: Dict[Tuple[str, str], tuple] = {}
    saved_c_mats: Dict[Tuple[str, str], tuple] = {}
    if not db_path.exists():
        return saved_mats, saved_c_mats
    try:
        with open_db(db_path, foreign_keys=False) as old_conn:
            m_cols = [r[1] for r in old_conn.execute("PRAGMA table_info(materials);").fetchall()]
            if "download_status" in m_cols:
                for row in old_conn.execute(
                    "SELECT meeting_id, url, local_path, download_status, file_size, downloaded_at "
                    "FROM materials WHERE download_status != 'pending';"
                ):
                    saved_mats[(row[0], row[1])] = (row[2], row[3], row[4], row[5])
            cm_cols = [r[1] for r in old_conn.execute("PRAGMA table_info(council_materials);").fetchall()]
            if "download_status" in cm_cols:
                for row in old_conn.execute(
                    "SELECT council_id, url, local_path, download_status, file_size, downloaded_at "
                    "FROM council_materials WHERE download_status != 'pending';"
                ):
                    saved_c_mats[(row[0], row[1])] = (row[2], row[3], row[4], row[5])
        if saved_mats or saved_c_mats:
            print(f"[INFO] Preserving existing download statuses: {len(saved_mats)} materials, {len(saved_c_mats)} council materials.")
    except (sqlite3.Error, OSError) as e_pres:
        print(f"[WARN] Failed to preserve previous download statuses from {db_path}: {e_pres}", file=sys.stderr)
    return saved_mats, saved_c_mats


def _seed_councils(
    cur: sqlite3.Cursor,
    public_data: Dict[str, Any],
    admin_data: Dict[str, Any],
) -> None:
    councils = public_data.get("councils", [])
    crawl_statuses_from_admin = admin_data.get("crawlStatuses", {})
    manual_locks = admin_data.get("manualLocks", {})
    locked_councils = set(manual_locks.get("councils", []))
    locked_council_materials = set(manual_locks.get("councilMaterials", []))
    council_crawl_meta = admin_data.get("councilCrawlMeta", {})

    c_rows, c_mat_rows, cs_rows = [], [], []
    for c in councils:
        cid = c.get("id")
        if not cid:
            continue
        c_meta = council_crawl_meta.get(cid, {})
        c_rows.append(council_dict_to_params(
            c,
            manual_lock=(cid in locked_councils or bool(c.get("manualLock"))),
            discovered_at=c_meta.get("discoveredAt") or c.get("discoveredAt") or "",
            discovery_source=c_meta.get("discoverySource") or c.get("discoverySource") or "",
        ))
        for mat in c.get("materials", []):
            m_url = mat.get("url")
            if not m_url:
                continue
            c_mat_rows.append(council_material_dict_to_params(
                cid, mat,
                manual_lock=(f"{cid}:{m_url}" in locked_council_materials or bool(mat.get("manualLock"))),
            ))
        cs = crawl_statuses_from_admin.get(cid) or c.get("crawlStatus")
        if cs:
            cs_rows.append(crawl_status_dict_to_params(cid, cs))

    cur.executemany(
        "INSERT OR REPLACE INTO councils ("
        "id, ministry, category, name, official_url, archive_url, description, "
        "past_year_count, is_closed, closed_reason, manual_lock, "
        "is_newly_discovered, discovered_at, discovery_source"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
        c_rows,
    )
    cur.executemany(
        "INSERT OR IGNORE INTO council_materials (council_id, name, url, type, manual_lock) "
        "VALUES (?, ?, ?, ?, ?);",
        c_mat_rows,
    )
    cur.executemany(
        "INSERT OR REPLACE INTO crawl_statuses ("
        "council_id, last_attempt, result, result_reason, extraction_method, "
        "materials_count, dates_count, failure_reason, consecutive_failures, manual_lock_active"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
        cs_rows,
    )


def _seed_meetings_and_materials(
    cur: sqlite3.Cursor,
    public_data: Dict[str, Any],
    admin_data: Dict[str, Any],
    public_json_path: Path,
    archive_json_path: Path,
) -> None:
    manual_locks = admin_data.get("manualLocks", {})
    locked_meetings = set(manual_locks.get("meetings", []))
    locked_materials = set(manual_locks.get("materials", []))
    meeting_crawl_meta = admin_data.get("meetingCrawlMeta", {})

    meetings = list(public_data.get("meetings", []))
    for arc_path in resolve_archive_paths(public_data, public_json_path, archive_json_path):
        if not arc_path.exists():
            continue
        try:
            with open(arc_path, "r", encoding="utf-8") as f:
                archived_meetings = json.load(f).get("meetings", [])
                meetings.extend(archived_meetings)
                print(f"[INFO] Loaded {len(archived_meetings)} archived meetings from {arc_path}")
        except (OSError, json.JSONDecodeError, ValueError) as e_arc:
            print(f"[WARN] Failed to read archive JSON ({arc_path}): {e_arc}", file=sys.stderr)

    m_rows, mat_rows = [], []
    for m in meetings:
        mid, cid = m.get("id"), m.get("councilId")
        if not mid or not cid:
            continue
        m_meta = meeting_crawl_meta.get(mid, {})
        m_rows.append(meeting_dict_to_params(
            m,
            manual_lock=(mid in locked_meetings or bool(m.get("manualLock"))),
            discovered_at=m_meta.get("discoveredAt") or m.get("discoveredAt") or "",
            last_updated_from_crawl=m_meta.get("lastUpdatedFromCrawl") or m.get("lastUpdatedFromCrawl") or "",
        ))
        for mat in m.get("materials", []):
            mat_url = mat.get("url")
            if not mat_url:
                continue
            mat_rows.append(material_dict_to_params(
                mid, mat,
                manual_lock=(f"{mid}:{mat_url}" in locked_materials or bool(mat.get("manualLock"))),
            ))

    cur.executemany(
        "INSERT OR REPLACE INTO meetings ("
        "id, council_id, name, date, round, official_url, summary, "
        "tags_json, is_date_unconfirmed, is_newly_discovered, "
        "discovered_at, last_updated_from_crawl, manual_lock"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
        m_rows,
    )
    cur.executemany(
        "INSERT OR IGNORE INTO materials (meeting_id, name, url, type, is_private, manual_lock) "
        "VALUES (?, ?, ?, ?, ?, ?);",
        mat_rows,
    )


def seed_db(
    db_path: Path = DEFAULT_DB_PATH,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
    public_json_path: Path = DEFAULT_PUBLIC_JSON,
    archive_json_path: Optional[Path] = None,
    admin_json_path: Path = DEFAULT_ADMIN_JSON,
    rejected_json_path: Path = DEFAULT_REJECTED_JSON,
) -> bool:
    """Seed pmhub.db from public and admin JSON files."""
    start_time = time.time()
    print(f"[INFO] Seeding database at {db_path}...")
    if not public_json_path.exists():
        print(f"[ERROR] Public JSON file not found: {public_json_path}", file=sys.stderr)
        return False
    if archive_json_path is None:
        archive_json_path = public_json_path.parent / "data_archive.json"

    with open(public_json_path, "r", encoding="utf-8") as f:
        public_data = json.load(f)

    admin_data: Dict[str, Any] = {}
    if admin_json_path.exists():
        print(f"[INFO] Found admin JSON at {admin_json_path}")
        with open(admin_json_path, "r", encoding="utf-8") as f:
            admin_data = json.load(f)
    else:
        print("[INFO] Admin JSON not found; falling back to keys in public JSON (initial migration mode).")

    saved_mats_status, saved_c_mats_status = _capture_download_statuses(db_path)
    conn = init_db(db_path, schema_path)
    cur = conn.cursor()

    try:
        last_crawl_time = public_data.get("lastCrawlTime") or admin_data.get("lastCrawlTime", "")
        if last_crawl_time:
            cur.execute("INSERT OR REPLACE INTO metadata (key, value) VALUES ('lastCrawlTime', ?);", (last_crawl_time,))

        rejected_councils_list: List[Dict[str, Any]] = []
        if rejected_json_path.exists():
            try:
                with open(rejected_json_path, "r", encoding="utf-8") as rf:
                    rejected_councils_list = json.load(rf)
            except (OSError, json.JSONDecodeError, ValueError) as e_rej:
                print(f"[WARN] Failed to load {rejected_json_path}: {e_rej}", file=sys.stderr)
        if not rejected_councils_list:
            rejected_councils_list = admin_data.get("rejectedCouncils") or public_data.get("rejectedCouncils", [])

        configs_to_store = {
            "ministries": public_data.get("ministries", {}),
            "categories": public_data.get("categories", {}),
            "docTypes": public_data.get("docTypes", {}),
            "scrapingRuleTemplates": admin_data.get("scrapingRuleTemplates") or public_data.get("scrapingRuleTemplates", {}),
            "discoveryKeywords": admin_data.get("discoveryKeywords") or public_data.get("discoveryKeywords", []),
            "crawlerConfig": admin_data.get("crawlerConfig") or public_data.get("crawlerConfig", {}),
            "rejectedCouncils": rejected_councils_list,
            "initialAlertKeywords": admin_data.get("initialAlertKeywords") or public_data.get("initialAlertKeywords", []),
            "initialWatchedCouncilIds": public_data.get("initialWatchedCouncilIds") or admin_data.get("initialWatchedCouncilIds", []),
        }
        cur.executemany(
            "INSERT OR REPLACE INTO admin_configs (key, value_json) VALUES (?, ?);",
            [(k, json.dumps(v, ensure_ascii=False)) for k, v in configs_to_store.items()],
        )

        _seed_councils(cur, public_data, admin_data)

        scraping_rules = admin_data.get("scrapingRules") or public_data.get("scrapingRules", {})
        cur.executemany(
            "INSERT OR REPLACE INTO scraping_rules (council_id, rule_json) VALUES (?, ?);",
            [(cid, json.dumps(rule, ensure_ascii=False)) for cid, rule in scraping_rules.items()],
        )

        _seed_meetings_and_materials(cur, public_data, admin_data, public_json_path, archive_json_path)

        rej_rows = [
            rejected_council_dict_to_params(item)
            for item in rejected_councils_list
            if str(item.get("id", "")).strip()
        ]
        cur.executemany(
            "INSERT OR REPLACE INTO rejected_councils (id, name, ministry, category, official_url, rejected_at, reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?);",
            rej_rows,
        )

        if saved_mats_status:
            cur.executemany(
                "UPDATE materials SET local_path = ?, download_status = ?, file_size = ?, downloaded_at = ? "
                "WHERE meeting_id = ? AND url = ?;",
                [(v[0], v[1], v[2], v[3], k[0], k[1]) for k, v in saved_mats_status.items()],
            )
            print(f"[INFO] Restored {len(saved_mats_status)} material download statuses from previous database.")
        if saved_c_mats_status:
            cur.executemany(
                "UPDATE council_materials SET local_path = ?, download_status = ?, file_size = ?, downloaded_at = ? "
                "WHERE council_id = ? AND url = ?;",
                [(v[0], v[1], v[2], v[3], k[0], k[1]) for k, v in saved_c_mats_status.items()],
            )
            print(f"[INFO] Restored {len(saved_c_mats_status)} council material download statuses from previous database.")

        conn.commit()

        if not saved_mats_status and not saved_c_mats_status:
            local_docs_dir = BASE_DIR / "local_docs"
            if local_docs_dir.exists() and any(f for f in local_docs_dir.iterdir() if not f.name.startswith(".")):
                conn.close()
                try:
                    from pmm.downloader import sync_local_materials_status
                    print("[INFO] Fresh database seeded and local_docs exists. Synchronizing local material status...", file=sys.stderr)
                    sync_local_materials_status(output_base=local_docs_dir, db_path=db_path)
                except Exception as e_sync:
                    print(f"[WARN] Auto-sync of local materials failed: {e_sync}", file=sys.stderr)
                return True

        c_cnt = cur.execute("SELECT COUNT(*) FROM councils;").fetchone()[0]
        m_cnt = cur.execute("SELECT COUNT(*) FROM meetings;").fetchone()[0]
        mat_cnt = cur.execute("SELECT COUNT(*) FROM materials;").fetchone()[0]
        r_cnt = cur.execute("SELECT COUNT(*) FROM scraping_rules;").fetchone()[0]
        rej_cnt = cur.execute("SELECT COUNT(*) FROM rejected_councils;").fetchone()[0]
        print(f"[SUCCESS] Database seeded successfully in {time.time() - start_time:.2f}s!")
        print(f"  Councils: {c_cnt}\n  Meetings: {m_cnt}\n  Materials: {mat_cnt}\n  Scraping Rules: {r_cnt}\n  Rejected Councils: {rej_cnt}")
        return True
    except Exception as e:
        conn.rollback()
        print(f"[ERROR] Seeding failed: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return False
    finally:
        conn.close()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="PMHub Database Seeder")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to SQLite database")
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA_PATH, help="Path to schema.sql")
    parser.add_argument("--public-json", type=Path, default=DEFAULT_PUBLIC_JSON, help="Path to docs/data.json")
    parser.add_argument("--archive-json", type=Path, default=None, help="Path to legacy data_archive.json (auto-detects shards if omitted)")
    parser.add_argument("--admin-json", type=Path, default=DEFAULT_ADMIN_JSON, help="Path to admin/admin_data.json")
    parser.add_argument("--rejected-json", type=Path, default=DEFAULT_REJECTED_JSON, help="Path to admin/rejected_councils.json")
    args = parser.parse_args()
    success = seed_db(
        db_path=args.db,
        schema_path=args.schema,
        public_json_path=args.public_json,
        archive_json_path=args.archive_json,
        admin_json_path=args.admin_json,
        rejected_json_path=args.rejected_json,
    )
    sys.exit(0 if success else 1)
