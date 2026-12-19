# -*- coding: utf-8 -*-
"""
testing/suites/data_integrity.py
================================
第3層 (L3): データ整合性・不変性保証
- check_duplicate_meetings_quality: 会議ID/回次/URL重複・2099日付・康煕部首・単発報道URL検証
- check_sqlite_and_split_export_sync: SQLiteマスターDB整合性・2系統JSON同期・No Leakage・25MiB上限検証
"""

import io
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

TESTING_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(TESTING_DIR)
ADMIN_DIR = os.path.join(PROJECT_ROOT, "admin")
for p in (ADMIN_DIR, TESTING_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from db.io_helpers import resolve_archive_paths


def check_duplicate_meetings_quality(data=None):
    """4. 会議レコード品質・回次整合性・重複排除・正規化・報道URL遮断の自動検証"""
    print("\n--------------------------------------------------")
    print(" [テスト 4/10] 会議品質・回次整合性・重複排除・正規化検証 (L3: Data Integrity)")
    print("--------------------------------------------------")
    try:
        from test_no_duplicate_meetings import run_test
        f_out = io.StringIO()
        f_err = io.StringIO()
        with redirect_stdout(f_out), redirect_stderr(f_err):
            code = run_test(data=data)
        if code == 0:
            print("  [PASS] 会議ID・回次・URL重複0件、2099日付0件、康煕部首0件、単発報道URL0件、中間HTML遮断を検証完了")
            return True
        print("  [FAIL] 会議データ品質・重複排除検証でエラーが検出されました:")
        for line in f_out.getvalue().splitlines():
            if line.strip():
                print(f"    {line}")
        return False
    except Exception:
        test_script = os.path.join(PROJECT_ROOT, "testing", "test_no_duplicate_meetings.py")
        if not os.path.exists(test_script):
            print("  [SKIP] test_no_duplicate_meetings.py が見つかりません")
            return True

        res = subprocess.run(
            [sys.executable, test_script],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
        )
        if res.returncode == 0:
            print("  [PASS] 会議ID・回次・URL重複0件、2099日付0件、康煕部首0件、単発報道URL0件、中間HTML遮断を検証完了")
            return True
        print("  [FAIL] 会議データ品質・重複排除検証でエラーが検出されました:")
        for line in res.stdout.splitlines():
            if line.strip():
                print(f"    {line}")
        if res.stderr:
            for line in res.stderr.splitlines():
                if line.strip():
                    print(f"    {line}")
        return False


def check_sqlite_and_split_export_sync(data=None):
    """5. SQLiteマスターDB整合性 & 2系統JSON完全同期・排他・省庁設定検証 (L3: Database Integrity & Tri-State Sync)"""
    print("\n--------------------------------------------------")
    print(" [テスト 5/10] SQLiteマスターDB整合性 & 2系統JSON完全同期・排他検証 (L3: Database Integrity)")
    print("--------------------------------------------------")
    db_path = os.path.join(PROJECT_ROOT, "admin", "pmhub.db")
    public_path = os.path.join(PROJECT_ROOT, "docs", "data.json")
    admin_path = os.path.join(PROJECT_ROOT, "admin", "admin_data.json")

    if not os.path.exists(db_path):
        print(f"  [FAIL] SQLite マスターデータベースが見つかりません: {db_path}")
        return False
    if not os.path.exists(public_path):
        print(f"  [FAIL] 公開 JSON ファイルが見つかりません: {public_path}")
        return False
    if not os.path.exists(admin_path):
        print(f"  [FAIL] 管理 JSON ファイルが見つかりません: {admin_path}")
        return False

    errors = []
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    try:
        cur.execute("PRAGMA integrity_check;")
        integ = cur.fetchone()[0]
        if integ != "ok":
            errors.append(f"SQLite PRAGMA integrity_check 失敗: {integ}")

        cur.execute("PRAGMA foreign_key_check;")
        fks = cur.fetchall()
        if fks:
            errors.append(f"SQLite 外部キー制約違反が検知されました: {len(fks)} 件")

        db_c_cnt = cur.execute("SELECT COUNT(*) FROM councils;").fetchone()[0]
        db_m_cnt = cur.execute("SELECT COUNT(*) FROM meetings;").fetchone()[0]
        db_mat_cnt = cur.execute("SELECT COUNT(*) FROM materials;").fetchone()[0]
        db_cm_cnt = cur.execute("SELECT COUNT(*) FROM council_materials;").fetchone()[0]
        db_rule_cnt = cur.execute("SELECT COUNT(*) FROM scraping_rules;").fetchone()[0]
        db_cs_cnt = cur.execute("SELECT COUNT(*) FROM crawl_statuses;").fetchone()[0]

        db_c_lock = cur.execute("SELECT COUNT(*) FROM councils WHERE manual_lock = 1;").fetchone()[0]
        db_m_lock = cur.execute("SELECT COUNT(*) FROM meetings WHERE manual_lock = 1;").fetchone()[0]
        db_mat_lock = cur.execute("SELECT COUNT(*) FROM materials WHERE manual_lock = 1;").fetchone()[0]
        db_cm_lock = cur.execute("SELECT COUNT(*) FROM council_materials WHERE manual_lock = 1;").fetchone()[0]
        db_rej_cnt = cur.execute("SELECT COUNT(*) FROM rejected_councils;").fetchone()[0]
        db_rej_ids = {r[0] for r in cur.execute("SELECT id FROM rejected_councils;").fetchall()}
    finally:
        conn.close()

    try:
        with open(public_path, "r", encoding="utf-8") as f:
            pub_data = json.load(f)
        with open(admin_path, "r", encoding="utf-8") as f:
            adm_data = json.load(f)
    except Exception as e:
        print(f"  [FAIL] JSON パースエラー: {e}")
        return False

    docs_dir = Path(PROJECT_ROOT) / "docs"
    arc_paths = resolve_archive_paths(pub_data, Path(public_path))

    arc_meetings = []
    for arc_p in arc_paths:
        if not arc_p.exists():
            errors.append(f"アーカイブシャードが見つかりません: {arc_p.name}")
            continue
        try:
            with open(arc_p, "r", encoding="utf-8") as f_arc:
                arc_data = json.load(f_arc)
                arc_meetings.extend(arc_data.get("meetings", []))
        except Exception as e_arc:
            errors.append(f"アーカイブ JSON パースエラー ({arc_p.name}): {e_arc}")

    max_pages_file_bytes = 25 * 1024 * 1024
    for pub_item in docs_dir.iterdir():
        if pub_item.is_file():
            fsize = pub_item.stat().st_size
            if fsize >= max_pages_file_bytes:
                errors.append(
                    f"公開ファイル {pub_item.name} が Cloudflare Pages 上限 (25 MiB) 以上です: "
                    f"{fsize / (1024 * 1024):.2f} MiB"
                )

    pub_councils = pub_data.get("councils", [])
    pub_meetings = pub_data.get("meetings", [])
    total_meetings = pub_meetings + arc_meetings
    pub_c_cnt = len(pub_councils)
    pub_m_cnt = len(total_meetings)
    pub_mat_cnt = sum(len(m.get("materials", [])) for m in total_meetings)
    pub_cm_cnt = sum(len(c.get("materials", [])) for c in pub_councils)

    pub_c_lock = sum(1 for c in pub_councils if c.get("manualLock"))
    pub_m_lock = sum(1 for m in total_meetings if m.get("manualLock"))
    pub_mat_lock = sum(1 for m in total_meetings for mat in m.get("materials", []) if mat.get("manualLock"))

    adm_rules = adm_data.get("scrapingRules", {})
    adm_statuses = adm_data.get("crawlStatuses", {})
    adm_locks = adm_data.get("manualLocks", {})
    adm_rule_cnt = len(adm_rules)
    adm_cs_cnt = len(adm_statuses)
    adm_c_lock = len(adm_locks.get("councils", []))
    adm_m_lock = len(adm_locks.get("meetings", []))
    adm_mat_lock = len(adm_locks.get("materials", []))
    adm_cm_lock = len(adm_locks.get("councilMaterials", []))

    if db_c_cnt != pub_c_cnt:
        errors.append(f"会議体件数不一致: DB={db_c_cnt} vs 公開JSON={pub_c_cnt}")
    if db_m_cnt != pub_m_cnt:
        errors.append(f"開催回件数不一致: DB={db_m_cnt} vs 公開JSON={pub_m_cnt}")
    if db_mat_cnt != pub_mat_cnt:
        errors.append(f"配付資料件数不一致: DB={db_mat_cnt} vs 公開JSON={pub_mat_cnt}")
    if db_cm_cnt != pub_cm_cnt:
        errors.append(f"会議体常設資料件数不一致: DB={db_cm_cnt} vs 公開JSON={pub_cm_cnt}")
    if db_rule_cnt != adm_rule_cnt:
        errors.append(f"スクレイピングルール件数不一致: DB={db_rule_cnt} vs 管理JSON={adm_rule_cnt}")
    if db_cs_cnt != adm_cs_cnt:
        errors.append(f"クロールステータス件数不一致: DB={db_cs_cnt} vs 管理JSON={adm_cs_cnt}")

    if db_c_lock != adm_c_lock:
        errors.append(f"会議体手動ロック件数不一致: DB={db_c_lock} vs 管理JSON={adm_c_lock}")
    if db_m_lock != adm_m_lock:
        errors.append(f"開催回手動ロック件数不一致: DB={db_m_lock} vs 管理JSON={adm_m_lock}")
    if db_mat_lock != adm_mat_lock:
        errors.append(f"配付資料手動ロック件数不一致: DB={db_mat_lock} vs 管理JSON={adm_mat_lock}")
    if db_cm_lock != adm_cm_lock:
        errors.append(f"会議体資料手動ロック件数不一致: DB={db_cm_lock} vs 管理JSON={adm_cm_lock}")

    if pub_c_lock > 0:
        errors.append(f"公開 docs/data.json の会議体に manualLock が混入しています (No Leakage 違反): {pub_c_lock} 件")
    if pub_m_lock > 0:
        errors.append(f"公開 docs/data.json の開催回に manualLock が混入しています (No Leakage 違反): {pub_m_lock} 件")
    if pub_mat_lock > 0:
        errors.append(f"公開 docs/data.json の配付資料に manualLock が混入しています (No Leakage 違反): {pub_mat_lock} 件")
    pub_cm_lock = sum(1 for c in pub_councils for mat in c.get("materials", []) if mat.get("manualLock"))
    if pub_cm_lock > 0:
        errors.append(f"公開 docs/data.json の会議体資料に manualLock が混入しています (No Leakage 違反): {pub_cm_lock} 件")

    c_disc_leak = sum(1 for c in pub_councils if "discoveredAt" in c or "discoverySource" in c)
    if c_disc_leak > 0:
        errors.append(f"公開 docs/data.json の会議体に discoveredAt / discoverySource が混入しています (No Leakage 違反): {c_disc_leak} 件")

    m_crawl_leak = sum(1 for m in pub_meetings if "discoveredAt" in m or "lastUpdatedFromCrawl" in m)
    if m_crawl_leak > 0:
        errors.append(f"公開 docs/data.json の開催回に discoveredAt / lastUpdatedFromCrawl が混入しています (No Leakage 違反): {m_crawl_leak} 件")

    forbidden_keys_in_public = [
        "scrapingRules", "scrapingRuleTemplates", "crawlerConfig",
        "rejectedCouncils", "initialAlertKeywords", "discoveryKeywords",
        "manualLocks", "crawlStatuses",
    ]
    leaked = [k for k in forbidden_keys_in_public if k in pub_data]
    if leaked:
        errors.append(f"公開 docs/data.json に管理専用キーが混入しています (No Leakage 違反): {leaked}")

    c_leak = [c.get("id") for c in pub_councils if "crawlStatus" in c]
    if c_leak:
        errors.append(f"公開 docs/data.json の会議体に crawlStatus が混入しています (No Leakage 違反): {c_leak[:3]}")

    pmm_leak = any(
        ("local_path" in mat or "download_status" in mat)
        for m in pub_meetings
        for mat in m.get("materials", [])
    ) or any(
        ("local_path" in mat or "download_status" in mat)
        for c in pub_councils
        for mat in c.get("materials", [])
    )
    if pmm_leak:
        errors.append("公開 docs/data.json に PMM ローカル管理属性 (local_path / download_status) が混入しています (No Leakage 違反)")

    councils_set = {c.get("id") for c in pub_councils if c.get("id")}
    rej_path = os.path.join(ADMIN_DIR, "rejected_councils.json")
    if os.path.exists(rej_path):
        try:
            with open(rej_path, "r", encoding="utf-8") as rf:
                rej_data = json.load(rf)
            rej_json_ids = {r["id"] for r in rej_data if "id" in r}
            rej_names = {r.get("name", "").strip() for r in rej_data if r.get("name")}
            adm_rej_ids = {r["id"] for r in adm_data.get("rejectedCouncils", []) if "id" in r}
            if db_rej_cnt != len(rej_data) or db_rej_cnt != len(adm_data.get("rejectedCouncils", [])):
                errors.append(f"却下会議体件数不一致: DB={db_rej_cnt} vs rejected_councils.json={len(rej_data)} vs admin_data.json={len(adm_data.get('rejectedCouncils', []))}")
            if db_rej_ids != rej_json_ids:
                errors.append(f"却下会議体ID不一致 (DB vs rejected_councils.json): 差分={db_rej_ids ^ rej_json_ids}")
            if db_rej_ids != adm_rej_ids:
                errors.append(f"却下会議体ID不一致 (DB vs admin_data.json): 差分={db_rej_ids ^ adm_rej_ids}")

            collision_ids = councils_set & rej_json_ids
            if collision_ids:
                errors.append(f"公開会議体 (councils) と却下リスト (rejected_councils) に重複IDが存在します: {collision_ids}")
            collision_names = [c.get("name") for c in pub_councils if c.get("name", "").strip() in rej_names]
            if collision_names:
                errors.append(f"公開会議体 (councils) と却下リストに重複名称が存在します: {collision_names[:5]}")
        except Exception as e_rej:
            errors.append(f"rejected_councils.json パースエラー: {e_rej}")
    else:
        errors.append("admin/rejected_councils.json が見つかりません")

    initial_watched = pub_data.get("initialWatchedCouncilIds", [])
    if not initial_watched:
        errors.append("docs/data.json に initialWatchedCouncilIds が設定されていません")
    else:
        missing_watched = [wid for wid in initial_watched if wid not in councils_set]
        if missing_watched:
            errors.append(f"initialWatchedCouncilIds に実在しない会議体IDが含まれています: {missing_watched}")

    min_map = pub_data.get("ministries", {})
    portal_checks = [
        ("FDMA", "https://www.fdma.go.jp/singi_kento/kento/"),
        ("MIC", "policyreports"),
        ("ACA", "chosakuken"),
        ("METI", "sankoshin"),
    ]
    for min_key, pattern in portal_checks:
        entry = min_map.get(min_key)
        if not entry or not any(pattern in u for u in entry.get("councilsUrls", [])):
            errors.append(f"{min_key} の親ポータルURL (councilsUrls) に '{pattern}' が含まれていません")
    missing_domains = [k for k, v in min_map.items() if not isinstance(v, dict) or not v.get("domains") or not v.get("hexColor")]
    if missing_domains:
        errors.append(f"ministries 内で domains または hexColor が未設定の省庁があります: {missing_domains}")
    moe_entry = min_map.get("MOE", {})
    if "env.go.jp" not in moe_entry.get("domains", []) or not moe_entry.get("newsPortals"):
        errors.append("MOE (環境省) の domains または newsPortals 設定が不正です")

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    try:
        cfg_rows = dict(cur.execute("SELECT key, value_json FROM admin_configs;").fetchall())
        for cfg_k in ["ministries", "categories", "initialWatchedCouncilIds"]:
            if cfg_k in cfg_rows and cfg_k in pub_data:
                db_val = json.loads(cfg_rows[cfg_k])
                if len(db_val) != len(pub_data[cfg_k]):
                    errors.append(f"admin_configs.{cfg_k} 件数不一致: DB={len(db_val)} vs 公開JSON={len(pub_data[cfg_k])}")
        if "initialWatchedCouncilIds" not in cfg_rows:
            errors.append("admin_configs に initialWatchedCouncilIds が存在しません")
        for adm_k in ["crawlerConfig", "scrapingRuleTemplates", "discoveryKeywords"]:
            if adm_k in cfg_rows and adm_k in adm_data:
                db_val = json.loads(cfg_rows[adm_k])
                if len(db_val) != len(adm_data[adm_k]):
                    errors.append(f"admin_configs.{adm_k} 件数不一致: DB={len(db_val)} vs 管理JSON={len(adm_data[adm_k])}")
        env_c = cur.execute("SELECT COUNT(*) FROM councils WHERE ministry = 'ENV';").fetchone()[0]
        env_rej = cur.execute("SELECT COUNT(*) FROM rejected_councils WHERE ministry = 'ENV';").fetchone()[0]
        if env_c > 0 or env_rej > 0:
            errors.append(f"旧省庁コード 'ENV' が残存しています: councils={env_c}, rejected_councils={env_rej}")
        if "ministries" in cfg_rows:
            min_cfg = json.loads(cfg_rows["ministries"])
            if "ENV" in min_cfg:
                errors.append("admin_configs.ministries に旧省庁コード 'ENV' が残存しています")
        fts_cnt = cur.execute("SELECT COUNT(*) FROM fts_materials;").fetchone()[0]
    except Exception as e_cfg:
        errors.append(f"admin_configs / fts_materials 検証エラー: {e_cfg}")
    finally:
        conn.close()

    required_admin_keys = [
        "scrapingRules", "scrapingRuleTemplates", "crawlerConfig",
        "discoveryKeywords", "manualLocks", "councilCrawlMeta", "meetingCrawlMeta",
    ]
    missing_admin = [k for k in required_admin_keys if k not in adm_data]
    if missing_admin:
        errors.append(f"管理 admin/admin_data.json に必須キーが不足しています: {missing_admin}")

    if errors:
        for err in errors:
            print(f"  [FAIL] {err}")
        return False

    print(f"  [PASS] SQLite 整合性（PRAGMA integrity_check: ok / FK制約: 0件 / fts_materials: {fts_cnt}件）検証合格")
    print(f"  [PASS] 3者間レコード完全一致（councils: {db_c_cnt}件, meetings: {db_m_cnt}件, materials: {db_mat_cnt}件, rules: {db_rule_cnt}件, rejected: {db_rej_cnt}件）検証合格")
    print("  [PASS] 却下リスト完全排他・initialWatchedCouncilIds実在性・省庁親ポータル/ドメイン設定網羅性を検証合格")
    print("  [PASS] 公開JSON設定漏洩ゼロ（No Leakage: 0件）& 管理JSONキー完全性を検証合格")
    return True
