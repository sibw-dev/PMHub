#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SQLiteマスターDB・自動エクスポート・可逆性・PMMダウンロード状態保護 単体テストスイート (test_db_pipeline.py)
- db_manager の CRUD 操作・自動エクスポート・DB非存在時の自動シード復元・連鎖削除検証
- Git 保護 (.gitignore) および seed_db <-> export_data の完全可逆性 (Lossless Reversibility) 検証
- PMM ダウンロードステータス (download_status, local_path, file_size) の再シード・上書き保護検証
"""

import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ADMIN_DIR = PROJECT_ROOT / "admin"
for p in (str(PROJECT_ROOT), str(ADMIN_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from db.db_manager import (
    ensure_database,
    load_data_from_db,
    save_data_to_db,
    update_materials_download_batch,
    update_council_materials_download_batch
)
from db.export_data import export_data
from db.seed_db import seed_db
from utils import add_to_rejected_councils

SCHEMA_PATH = ADMIN_DIR / "db" / "schema.sql"
GITIGNORE_PATH = PROJECT_ROOT / ".gitignore"


class TestDbPipeline(unittest.TestCase):
    """クローラー & 管理サーバーの DB 接続パイプライン・可逆性・PMM 保護の整合性検証"""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="pmhub_test_db_pipeline_")
        self.temp_path = Path(self.temp_dir)
        self.db_path = self.temp_path / "pmhub_test.db"
        self.public_json = self.temp_path / "data.json"
        self.admin_json = self.temp_path / "admin_data.json"
        self.rejected_json = self.temp_path / "rejected_councils.json"

        self.fixture_public = {
            "ministries": [{"id": "test", "name": "テスト省"}],
            "categories": ["審議会等"],
            "docTypes": ["議事次第", "配付資料", "議事録"],
            "lastCrawlTime": "2026-10-23T00:00:00",
            "councils": [
                {
                    "id": "test-c1",
                    "ministry": "test",
                    "category": "審議会等",
                    "name": "テスト審議会1",
                    "officialUrl": "https://example.com/c1",
                    "pastYearCount": 2,
                    "manualLock": False,
                    "materials": [
                        {"name": "設置要領", "url": "https://example.com/council_mat.pdf", "type": "PDF"}
                    ]
                },
                {
                    "id": "test-c2",
                    "ministry": "test",
                    "category": "審議会等",
                    "name": "テスト審議会2",
                    "officialUrl": "https://example.com/c2",
                    "pastYearCount": 0,
                    "manualLock": False
                }
            ],
            "meetings": [
                {
                    "id": "test-c1-20260101-001",
                    "councilId": "test-c1",
                    "name": "第1回 テスト会合",
                    "date": "2026/01/01",
                    "round": 1,
                    "officialUrl": "https://example.com/c1-01",
                    "manualLock": False,
                    "materials": [
                        {"name": "議事次第", "url": "https://example.com/c1-01.pdf", "type": "PDF"}
                    ]
                }
            ]
        }
        self.fixture_admin = {
            "scrapingRuleTemplates": {},
            "scrapingRules": {
                "test-c1": {
                    "officialUrl": "https://example.com/c1",
                    "subpage_discovery_pattern": "",
                    "date_regex": ""
                }
            },
            "crawlerConfig": {"max_workers": 2},
            "discoveryKeywords": ["審議会"],
            "rejectedCouncils": [],
            "crawlStatuses": {
                "test-c1": {
                    "lastCrawl": "2026-10-23T00:00:00",
                    "status": "success",
                    "meetingCount": 1
                }
            },
            "manualLocks": {"councils": [], "meetings": [], "materials": []}
        }

        with open(self.public_json, "w", encoding="utf-8") as f:
            json.dump(self.fixture_public, f, ensure_ascii=False, indent=2)
        with open(self.admin_json, "w", encoding="utf-8") as f:
            json.dump(self.fixture_admin, f, ensure_ascii=False, indent=2)
        with open(self.rejected_json, "w", encoding="utf-8") as f:
            json.dump([], f, ensure_ascii=False, indent=2)

        ensure_database(
            db_path=self.db_path,
            public_json_path=self.public_json,
            admin_json_path=self.admin_json,
            schema_path=SCHEMA_PATH
        )

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_gitignore_contains_db(self):
        """admin/pmhub.db および SQLite 一時ファイルが .gitignore に登録されていること"""
        self.assertTrue(GITIGNORE_PATH.exists(), f".gitignore not found: {GITIGNORE_PATH}")
        with open(GITIGNORE_PATH, "r", encoding="utf-8") as f:
            content = f.read()

        self.assertIn("admin/pmhub.db", content, "admin/pmhub.db must be in .gitignore")
        self.assertIn("*.db", content, "*.db must be in .gitignore")
        self.assertIn("*.sqlite", content, "*.sqlite must be in .gitignore")

    def test_db_manager_crud_and_auto_export(self):
        """db_manager の CRUD と自動エクスポートが正しく連動すること"""
        data = load_data_from_db(self.db_path)
        self.assertIn("councils", data)
        self.assertIn("meetings", data)
        self.assertGreater(len(data["councils"]), 0)

        test_cid = "test-new_council"
        new_council = {
            "id": test_cid,
            "ministry": "test",
            "category": "審議会等",
            "name": "新規テスト会議体",
            "officialUrl": "https://example.com/test_new",
            "pastYearCount": 1,
            "manualLock": True
        }
        data["councils"].append(new_council)

        success = save_data_to_db(data, db_path=self.db_path, run_export=False)
        self.assertTrue(success)

        conn = sqlite3.connect(str(self.db_path))
        cur = conn.cursor()
        row = cur.execute("SELECT name, manual_lock FROM councils WHERE id = ?;", (test_cid,)).fetchone()
        conn.close()

        self.assertIsNotNone(row)
        self.assertEqual(row[0], "新規テスト会議体")
        self.assertEqual(row[1], 1)

    def test_crawler_save_pipeline_syncs_db(self):
        """クローラー保存時に DB と JSON が同時に同期・自動エクスポートされること"""
        data = load_data_from_db(self.db_path)
        orig_count = len(data["meetings"])

        new_meeting = {
            "id": "test-c1-20261011-002",
            "councilId": "test-c1",
            "name": "第2回 テスト会合",
            "date": "2026/10/11",
            "round": 2,
            "officialUrl": "https://example.com/test-002",
            "isNewlyDiscovered": True,
            "materials": [
                {"name": "議事次第", "url": "https://example.com/test_02.pdf", "type": "PDF"}
            ]
        }
        data["meetings"].append(new_meeting)

        success = save_data_to_db(data, db_path=self.db_path, run_export=False)
        self.assertTrue(success)

        export_success = export_data(
            db_path=self.db_path,
            public_json_path=self.public_json,
            admin_json_path=self.admin_json
        )
        self.assertTrue(export_success)

        with open(self.public_json, "r", encoding="utf-8") as f:
            exported_public = json.load(f)

        m_ids = [m["id"] for m in exported_public["meetings"]]
        self.assertIn("test-c1-20261011-002", m_ids)
        self.assertEqual(len(exported_public["meetings"]), orig_count + 1)

    def test_db_nonexistent_auto_recovery(self):
        """DB が削除されても JSON から自動シード復元できること（フェイルセーフ）"""
        if self.db_path.exists():
            os.remove(self.db_path)

        self.assertFalse(self.db_path.exists())
        recovered = ensure_database(
            db_path=self.db_path,
            public_json_path=self.public_json,
            admin_json_path=self.admin_json,
            schema_path=SCHEMA_PATH
        )
        self.assertTrue(recovered)
        self.assertTrue(self.db_path.exists())

        data = load_data_from_db(self.db_path)
        self.assertGreater(len(data.get("councils", [])), 0)

    def test_reject_and_purge_council_cascade_integrity(self):
        """会議体却下・削除時の子テーブル連鎖削除 & 孤立レコードゼロ検証"""
        conn = sqlite3.connect(str(self.db_path))
        conn.execute("PRAGMA foreign_keys = ON;")
        cur = conn.cursor()

        m_cnt = cur.execute("SELECT COUNT(*) FROM meetings WHERE council_id = 'test-c1';").fetchone()[0]
        mat_cnt = cur.execute("SELECT COUNT(*) FROM materials WHERE meeting_id LIKE 'test-c1%';").fetchone()[0]
        self.assertEqual(m_cnt, 1)
        self.assertEqual(mat_cnt, 1)

        add_success = add_to_rejected_councils(
            target_id="test-c1",
            council={"name": "テスト審議会1", "ministry": "TEST", "officialUrl": "https://example.com/c1"},
            reason="テスト用却下理由",
            rejected_file=str(self.rejected_json),
            db_path=str(self.db_path)
        )
        self.assertTrue(add_success)

        cur.execute("DELETE FROM councils WHERE id = 'test-c1';")
        conn.commit()

        post_c = cur.execute("SELECT COUNT(*) FROM councils WHERE id = 'test-c1';").fetchone()[0]
        post_m = cur.execute("SELECT COUNT(*) FROM meetings WHERE council_id = 'test-c1';").fetchone()[0]
        post_mat = cur.execute("SELECT COUNT(*) FROM materials WHERE meeting_id LIKE 'test-c1%';").fetchone()[0]
        post_rule = cur.execute("SELECT COUNT(*) FROM scraping_rules WHERE council_id = 'test-c1';").fetchone()[0]
        post_rej = cur.execute("SELECT COUNT(*) FROM rejected_councils WHERE id = 'test-c1';").fetchone()[0]
        conn.close()

        self.assertEqual(post_c, 0)
        self.assertEqual(post_m, 0)
        self.assertEqual(post_mat, 0)
        self.assertEqual(post_rule, 0)
        self.assertEqual(post_rej, 1)

        export_success = export_data(
            db_path=self.db_path,
            public_json_path=self.public_json,
            admin_json_path=self.admin_json,
            rejected_json_path=self.rejected_json
        )
        self.assertTrue(export_success)

        with open(self.public_json, "r", encoding="utf-8") as f:
            pub = json.load(f)
        with open(self.admin_json, "r", encoding="utf-8") as f:
            adm = json.load(f)

        self.assertNotIn("test-c1", [c["id"] for c in pub["councils"]])
        self.assertNotIn("test-c1-20260101-001", [m["id"] for m in pub["meetings"]])
        self.assertIn("test-c1", [r["id"] for r in adm["rejectedCouncils"]])

    def test_bidirectional_lossless_reversibility(self):
        """seed_db -> export_data がビット単位で100%同一のJSON出力を保つこと（インプロセス高速検証）"""
        fixture_rej = [
            {
                "id": "test-rej1",
                "name": "却下テスト会議体1",
                "ministry": "TEST",
                "category": "COUNCIL",
                "officialUrl": "https://example.com/rej1",
                "rejectedAt": "2026-10-24",
                "reason": "テスト用却下理由"
            }
        ]
        with open(self.rejected_json, "w", encoding="utf-8") as f:
            json.dump(fixture_rej, f, ensure_ascii=False, indent=2)

        self.assertTrue(seed_db(
            db_path=self.db_path,
            schema_path=SCHEMA_PATH,
            public_json_path=self.public_json,
            admin_json_path=self.admin_json,
            rejected_json_path=self.rejected_json
        ))
        self.assertTrue(export_data(
            db_path=self.db_path,
            public_json_path=self.public_json,
            admin_json_path=self.admin_json,
            rejected_json_path=self.rejected_json
        ))

        hash_pub_before = hashlib.sha256(self.public_json.read_bytes()).hexdigest()
        hash_adm_before = hashlib.sha256(self.admin_json.read_bytes()).hexdigest()
        hash_rej_before = hashlib.sha256(self.rejected_json.read_bytes()).hexdigest()

        self.assertTrue(seed_db(
            db_path=self.db_path,
            schema_path=SCHEMA_PATH,
            public_json_path=self.public_json,
            admin_json_path=self.admin_json,
            rejected_json_path=self.rejected_json
        ))
        self.assertTrue(export_data(
            db_path=self.db_path,
            public_json_path=self.public_json,
            admin_json_path=self.admin_json,
            rejected_json_path=self.rejected_json
        ))

        hash_pub_after = hashlib.sha256(self.public_json.read_bytes()).hexdigest()
        hash_adm_after = hashlib.sha256(self.admin_json.read_bytes()).hexdigest()
        hash_rej_after = hashlib.sha256(self.rejected_json.read_bytes()).hexdigest()

        self.assertEqual(hash_pub_before, hash_pub_after, "Public JSON must remain bitwise identical after re-export")
        self.assertEqual(hash_adm_before, hash_adm_after, "Admin JSON must remain bitwise identical after re-export")
        self.assertEqual(hash_rej_before, hash_rej_after, "Rejected councils JSON must remain bitwise identical after re-export")

    def test_seed_db_and_save_data_preserve_download_status(self):
        """seed_db() および save_data_to_db() がローカル資料の download_status, local_path, file_size を保持すること"""
        update_materials_download_batch([
            {
                "meeting_id": "test-c1-20260101-001",
                "url": "https://example.com/c1-01.pdf",
                "local_path": "テスト省/テスト審議会1/20260101_001/議事次第.pdf",
                "download_status": "downloaded",
                "file_size": 10240,
                "downloaded_at": "2026-10-24 12:00:00"
            }
        ], db_path=self.db_path)

        update_council_materials_download_batch([
            {
                "council_id": "test-c1",
                "url": "https://example.com/council_mat.pdf",
                "local_path": "テスト省/テスト審議会1/00_会議体資料/設置要領.pdf",
                "download_status": "downloaded",
                "file_size": 20480,
                "downloaded_at": "2026-10-24 12:00:00"
            }
        ], db_path=self.db_path)

        # 1. Re-run seed_db()
        reseed_success = seed_db(
            db_path=self.db_path,
            schema_path=SCHEMA_PATH,
            public_json_path=self.public_json,
            admin_json_path=self.admin_json,
            rejected_json_path=self.rejected_json
        )
        self.assertTrue(reseed_success)

        conn = sqlite3.connect(str(self.db_path))
        m_row = conn.execute("SELECT download_status, local_path, file_size FROM materials WHERE url = 'https://example.com/c1-01.pdf';").fetchone()
        self.assertEqual(m_row[0], "downloaded")
        self.assertEqual(m_row[1], "テスト省/テスト審議会1/20260101_001/議事次第.pdf")
        self.assertEqual(m_row[2], 10240)

        cm_row = conn.execute("SELECT download_status, local_path, file_size FROM council_materials WHERE url = 'https://example.com/council_mat.pdf';").fetchone()
        self.assertEqual(cm_row[0], "downloaded")
        self.assertEqual(cm_row[1], "テスト省/テスト審議会1/00_会議体資料/設置要領.pdf")
        self.assertEqual(cm_row[2], 20480)
        conn.close()

        # 2. Run save_data_to_db() (in-place update without CASCADE DELETE)
        updated_data = json.loads(json.dumps(self.fixture_public))
        updated_data["meetings"][0]["name"] = "第1回 テスト会合 (タイトル更新)"
        save_success = save_data_to_db(updated_data, db_path=self.db_path, run_export=False)
        self.assertTrue(save_success)

        conn = sqlite3.connect(str(self.db_path))
        m_row2 = conn.execute("SELECT download_status, local_path, file_size FROM materials WHERE url = 'https://example.com/c1-01.pdf';").fetchone()
        self.assertEqual(m_row2[0], "downloaded")
        self.assertEqual(m_row2[2], 10240)

        cm_row2 = conn.execute("SELECT download_status, local_path, file_size FROM council_materials WHERE url = 'https://example.com/council_mat.pdf';").fetchone()
        self.assertEqual(cm_row2[0], "downloaded")
        self.assertEqual(cm_row2[2], 20480)
        conn.close()

    def test_io_helpers_archive_resolution_and_atomic_write(self):
        """io_helpers のシャード解決・読込・アトミックJSON保存・open_db FK設定を検証"""
        from db.io_helpers import (
            load_archive_meetings,
            open_db,
            resolve_archive_paths,
            safe_write_json,
        )

        # 1. safe_write_json (minify=True / False)
        pretty_path = self.temp_path / "pretty.json"
        mini_path = self.temp_path / "mini.json"
        sample = {"a": 1, "b": "テスト"}
        self.assertTrue(safe_write_json(pretty_path, sample, minify=False))
        self.assertTrue(safe_write_json(mini_path, sample, minify=True))
        self.assertIn("\n", pretty_path.read_text(encoding="utf-8"))
        self.assertNotIn("\n", mini_path.read_text(encoding="utf-8"))
        self.assertEqual(json.loads(mini_path.read_text(encoding="utf-8")), sample)

        # 2. resolve_archive_paths & numeric sort (data_archive_2 before data_archive_10)
        shard_dir = self.temp_path / "shards"
        shard_dir.mkdir()
        pub_path = shard_dir / "data.json"
        s2 = shard_dir / "data_archive_2.json"
        s10 = shard_dir / "data_archive_10.json"
        safe_write_json(s10, {"meetings": [{"id": "m10"}]}, minify=True)
        safe_write_json(s2, {"meetings": [{"id": "m2"}]}, minify=True)
        self.assertEqual(resolve_archive_paths({}, pub_path), [s2, s10])
        self.assertEqual([m["id"] for m in load_archive_meetings({}, pub_path)], ["m2", "m10"])

        # 3. explicit archiveFiles priority
        self.assertEqual(
            resolve_archive_paths({"archiveFiles": ["data_archive_10.json", "data_archive_2.json"]}, pub_path),
            [s10, s2],
        )

        # 4. legacy single-file fallback
        legacy_dir = self.temp_path / "legacy"
        legacy_dir.mkdir()
        legacy_pub = legacy_dir / "data.json"
        legacy_arc = legacy_dir / "data_archive.json"
        safe_write_json(legacy_arc, {"meetings": [{"id": "m_legacy"}]})
        self.assertEqual(resolve_archive_paths({}, legacy_pub, legacy_arc), [legacy_arc])
        self.assertEqual([m["id"] for m in load_archive_meetings({}, legacy_pub, legacy_arc)], ["m_legacy"])

        # 5. open_db enables PRAGMA foreign_keys = ON
        test_db = self.temp_path / "io_helper_test.db"
        with open_db(test_db, row_factory=sqlite3.Row) as conn:
            fk_val = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
            self.assertEqual(fk_val, 1)

    def test_toggle_manual_lock_in_db_differential_and_pmm_safe(self):
        """toggle_manual_lock_in_db が差分更新のみ行い PMM 状態と他行を破壊しないこと"""
        from db.db_manager import toggle_manual_lock_in_db

        # 対象資料に PMM ダウンロード情報を付与
        self.assertTrue(update_materials_download_batch([
            {
                "meeting_id": "test-c1-20260101-001",
                "url": "https://example.com/c1-01.pdf",
                "local_path": "local_docs/test/c1/20260101/doc.pdf",
                "download_status": "downloaded",
                "file_size": 2048,
                "downloaded_at": "2026-12-20 00:00:00",
            }
        ], db_path=self.db_path))

        # 1. council の manual_lock を True -> False に切り替え（他会議体は不変）
        self.assertTrue(toggle_manual_lock_in_db("test-c1", "council", True, db_path=self.db_path, run_export=False))
        conn = sqlite3.connect(str(self.db_path))
        c1_lock = conn.execute("SELECT manual_lock FROM councils WHERE id = 'test-c1';").fetchone()[0]
        c2_lock = conn.execute("SELECT manual_lock FROM councils WHERE id = 'test-c2';").fetchone()[0]
        conn.close()
        self.assertEqual(c1_lock, 1)
        self.assertEqual(c2_lock, 0)

        self.assertTrue(toggle_manual_lock_in_db("test-c1", "council", False, db_path=self.db_path, run_export=False))
        conn = sqlite3.connect(str(self.db_path))
        c1_lock_after = conn.execute("SELECT manual_lock FROM councils WHERE id = 'test-c1';").fetchone()[0]
        conn.close()
        self.assertEqual(c1_lock_after, 0)

        # 2. meeting の manual_lock を True に切り替えると配下 materials に連動し PMM 列は保持される
        self.assertTrue(toggle_manual_lock_in_db("test-c1-20260101-001", "meeting", True, db_path=self.db_path, run_export=False))
        conn = sqlite3.connect(str(self.db_path))
        m_lock = conn.execute("SELECT manual_lock FROM meetings WHERE id = 'test-c1-20260101-001';").fetchone()[0]
        mat_row = conn.execute(
            "SELECT manual_lock, download_status, local_path, file_size FROM materials WHERE meeting_id = 'test-c1-20260101-001';"
        ).fetchone()
        conn.close()
        self.assertEqual(m_lock, 1)
        self.assertEqual(mat_row, (1, "downloaded", "local_docs/test/c1/20260101/doc.pdf", 2048))

        # 3. 存在しない ID は False、不正な target_type は ValueError
        self.assertFalse(toggle_manual_lock_in_db("non-existent-id", "council", True, db_path=self.db_path, run_export=False))
        self.assertFalse(toggle_manual_lock_in_db("non-existent-id", "meeting", True, db_path=self.db_path, run_export=False))
        with self.assertRaises(ValueError):
            toggle_manual_lock_in_db("test-c1", "invalid_type", True, db_path=self.db_path, run_export=False)

    def test_mappers_roundtrip_and_no_raw_sqlite_connect(self):
        """RF-2 / RF-6: mappers.py 双方向変換の完全性と admin/db 配下での生 sqlite3.connect 排除検証"""
        import re
        from db import mappers

        # 1. crawl_statuses
        cs_in = {
            "lastAttempt": "2027/01/02 10:00",
            "result": "success",
            "resultReason": "ok",
            "extractionMethod": "rule",
            "materialsCount": 3,
            "datesCount": 2,
            "failureReason": "",
            "consecutiveFailures": 0,
            "manualLockActive": True,
        }
        cs_p = mappers.crawl_status_dict_to_params("fsa-test", cs_in)
        cs_row = {
            "last_attempt": cs_p[1], "result": cs_p[2], "result_reason": cs_p[3],
            "extraction_method": cs_p[4], "materials_count": cs_p[5], "dates_count": cs_p[6],
            "failure_reason": cs_p[7], "consecutive_failures": cs_p[8], "manual_lock_active": cs_p[9],
        }
        self.assertEqual(mappers.row_to_crawl_status_dict(cs_row), cs_in)

        # 2. councils
        c_in = {
            "id": "fsa-test", "ministry": "FSA", "category": "COUNCIL", "name": "テスト会議体",
            "officialUrl": "https://www.fsa.go.jp/singi/test/", "pastYearCount": 4,
            "manualLock": True, "isNewlyDiscovered": True,
            "discoveredAt": "2027/01/02", "discoverySource": "rule",
        }
        c_p = mappers.council_dict_to_params(c_in)
        c_row = {
            "id": c_p[0], "ministry": c_p[1], "category": c_p[2], "name": c_p[3],
            "official_url": c_p[4], "archive_url": c_p[5], "description": c_p[6],
            "past_year_count": c_p[7], "is_closed": c_p[8], "closed_reason": c_p[9],
            "manual_lock": c_p[10], "is_newly_discovered": c_p[11],
            "discovered_at": c_p[12], "discovery_source": c_p[13],
        }
        self.assertEqual(mappers.row_to_council_dict(c_row), c_in)

        # 3. meetings & materials (PMM付き)
        m_in = {
            "id": "fsa-test-20270102-001", "councilId": "fsa-test", "name": "第1回", "date": "2027/01/02",
            "round": 1, "officialUrl": "https://www.fsa.go.jp/singi/test/001.html",
            "summary": "要約", "tags": ["AI"], "manualLock": True, "materials": [],
        }
        m_p = mappers.meeting_dict_to_params(m_in)
        m_row = {
            "id": m_p[0], "council_id": m_p[1], "name": m_p[2], "date": m_p[3],
            "round": m_p[4], "official_url": m_p[5], "summary": m_p[6],
            "tags_json": m_p[7], "is_date_unconfirmed": m_p[8], "is_newly_discovered": m_p[9],
            "discovered_at": m_p[10], "last_updated_from_crawl": m_p[11], "manual_lock": m_p[12],
        }
        self.assertEqual(mappers.row_to_meeting_dict(m_row), m_in)

        mat_row = {
            "name": "資料1", "url": "https://www.fsa.go.jp/a.pdf", "type": "HTML",
            "is_private": 1, "manual_lock": 1, "local_path": "local_docs/a.pdf",
            "download_status": "downloaded", "file_size": 123, "downloaded_at": "2027-01-02",
        }
        self.assertEqual(
            mappers.row_to_material_dict(mat_row, include_pmm=True),
            {
                "name": "資料1", "url": "https://www.fsa.go.jp/a.pdf", "type": "HTML",
                "isPrivate": True, "manualLock": True, "localPath": "local_docs/a.pdf",
                "downloadStatus": "downloaded", "fileSize": 123, "downloadedAt": "2027-01-02",
            },
        )

        # 4. rejected_councils
        rc_in = {
            "id": "fsa-rej", "name": "却下会議", "ministry": "FSA", "category": "COUNCIL",
            "officialUrl": "https://www.fsa.go.jp/rej/", "rejectedAt": "2027-01-02", "reason": "noise",
        }
        rc_p = mappers.rejected_council_dict_to_params(rc_in)
        rc_row = {
            "id": rc_p[0], "name": rc_p[1], "ministry": rc_p[2], "category": rc_p[3],
            "official_url": rc_p[4], "rejected_at": rc_p[5], "reason": rc_p[6],
        }
        self.assertEqual(mappers.row_to_rejected_council_dict(rc_row), rc_in)

        # 5. admin/ 全域で io_helpers.py 以外に生の sqlite3.connect( が残っていないこと
        admin_dir = Path(__file__).resolve().parent.parent / "admin"
        offenders = []
        for py_path in sorted(admin_dir.rglob("*.py")):
            if py_path.name == "io_helpers.py" or "__pycache__" in py_path.parts:
                continue
            txt = py_path.read_text(encoding="utf-8")
            if re.search(r'\bsqlite3\.connect\s*\(', txt):
                offenders.append(str(py_path.relative_to(admin_dir)))
        self.assertEqual(offenders, [], f"Raw sqlite3.connect found outside io_helpers.py: {offenders}")


if __name__ == "__main__":
    unittest.main()
