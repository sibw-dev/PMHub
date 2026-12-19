#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
政策会議ウォッチ (PM-HUB) - 管理サーバー (admin/server.py) 自動単体・統合テスト
各 API エンドポイントの疎通、レスポンス構造、ステータスコード、エラーハンドリングを検証する。
"""

import os
import sys
import json
import time
import unittest
import threading
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer

TESTING_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(TESTING_DIR)
ADMIN_DIR = os.path.join(PROJECT_ROOT, "admin")

if ADMIN_DIR not in sys.path:
    sys.path.insert(0, ADMIN_DIR)

import server


class QuietHandler(server.CustomHandler):
    def log_message(self, format, *args):
        # テスト実行時の HTTP アクセスログ出力を抑制
        pass


class TestAdminServer(unittest.TestCase):
    server = None
    server_thread = None
    base_url = None

    @classmethod
    def setUpClass(cls):
        ThreadingHTTPServer.allow_reuse_address = True
        # ポート 0 で空きポートを自動取得
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"

        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        time.sleep(0.05)  # 起動待機

    @classmethod
    def tearDownClass(cls):
        if cls.server:
            cls.server.shutdown()
            cls.server.server_close()

    def _request(self, path, method="GET", data=None, headers=None):
        url = f"{self.base_url}{path}"
        req_headers = headers or {}
        body = None
        if data is not None:
            if isinstance(data, (dict, list)):
                body = json.dumps(data).encode("utf-8")
                req_headers["Content-Type"] = "application/json"
            elif isinstance(data, (str, bytes)):
                body = data if isinstance(data, bytes) else data.encode("utf-8")

        req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as res:
                content = res.read().decode("utf-8")
                return res.status, res.headers, content
        except urllib.error.HTTPError as e:
            content = e.read().decode("utf-8") if e.fp else ""
            return e.code, e.headers, content

    def test_cors_options(self):
        """OPTIONS リクエストで CORS ヘッダーが正しく返却されること"""
        status, headers, _ = self._request("/api/discovery-keywords", method="OPTIONS")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
        self.assertIn("POST", headers.get("Access-Control-Allow-Methods", ""))

    def test_get_discovery_keywords(self):
        """GET /api/discovery-keywords が 200 とキーワード構造を返すこと"""
        status, _, body = self._request("/api/discovery-keywords")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIsInstance(data, dict)
        self.assertIn("commonKeywords", data)
        self.assertIsInstance(data["commonKeywords"], list)

    def test_get_crawler_config(self):
        """GET /api/get-crawler-config が 200 と設定オブジェクトを返すこと"""
        status, _, body = self._request("/api/get-crawler-config")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIsInstance(data, dict)

    def test_get_crawler_status(self):
        """GET /api/crawler-status が 200 とステータス構造を返すこと"""
        status, _, body = self._request("/api/crawler-status")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIsInstance(data, dict)
        self.assertIn("running", data)
        self.assertIn("progress", data)
        self.assertIn("logs", data)
        self.assertIn("latest_log_id", data)

    def test_get_discovery_status(self):
        """GET /api/discovery-status が 200 とディスカバリーステータスを返すこと"""
        status, _, body = self._request("/api/discovery-status")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIsInstance(data, dict)
        self.assertIn("running", data)
        self.assertIn("progress", data)
        self.assertIn("logs", data)

    def test_get_rejected_councils(self):
        """GET /api/rejected-councils が 200 と却下リスト配列を返すこと"""
        status, _, body = self._request("/api/rejected-councils")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIsInstance(data, list)

    def test_get_new_meetings(self):
        """GET /api/new-meetings が 200 と新着会議カウント構造を返すこと"""
        status, _, body = self._request("/api/new-meetings")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIsInstance(data, dict)
        self.assertIn("count", data)
        self.assertIn("meetings", data)
        self.assertIsInstance(data["meetings"], list)

    def test_get_backups(self):
        """GET /api/backups が 200 とバックアップ配列構造を返すこと"""
        status, _, body = self._request("/api/backups")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIsInstance(data, dict)
        self.assertIn("backups", data)
        self.assertIsInstance(data["backups"], list)

    def test_get_unconfirmed_meetings(self):
        """GET /api/unconfirmed-meetings が 200 OK で count と meetings 配列を返すこと"""
        status, _, body = self._request("/api/unconfirmed-meetings")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIsInstance(data, dict)
        self.assertIn("count", data)
        self.assertIn("meetings", data)
        self.assertIsInstance(data["meetings"], list)

    def test_404_not_found(self):
        """未定義エンドポイントへの GET が 404 を返すこと"""
        status, _, _ = self._request("/api/non-existent-endpoint-xyz-999")
        self.assertEqual(status, 404)

    def test_post_reject_council_missing_id(self):
        """POST /api/reject-council に ID 欠落でリクエストした場合に 500 エラーを返すこと"""
        status, _, body = self._request("/api/reject-council", method="POST", data={})
        self.assertEqual(status, 500)
        data = json.loads(body)
        self.assertEqual(data.get("status"), "error")
        self.assertIn("Council ID is required", data.get("message", ""))

    def test_post_malformed_json_body(self):
        """POST リクエストに不正な JSON 文字列を送信した場合に 500 エラーを返すこと"""
        status, _, body = self._request(
            "/api/save-crawler-config",
            method="POST",
            data="{invalid_json: true",
            headers={"Content-Type": "application/json"}
        )
        self.assertEqual(status, 500)
        data = json.loads(body)
        self.assertEqual(data.get("status"), "error")
        self.assertIn("Invalid JSON payload", data.get("message", ""))

    def test_post_run_crawler_with_options(self):
        """POST /api/run-crawler がオプション付きペイロードを受け取り正しく起動すること (Drop 69)"""
        from unittest.mock import patch
        with patch.object(server, "_crawler_worker", return_value=None):
            server.crawler_state["running"] = False
            payload = {
                "mode": "ministry_news",
                "ministry": "MHLW",
                "recent_years": "2",
                "recheck_recent": 1,
                "full_check": False,
                "include_closed": False
            }
            status, _, body = self._request("/api/run-crawler", method="POST", data=payload)
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertEqual(data.get("status"), "started")
            self.assertIn("省庁新着検知", data.get("message", ""))
            self.assertEqual(data.get("options", {}).get("mode"), "ministry_news")
            self.assertEqual(data.get("options", {}).get("ministry"), "MHLW")
            server.crawler_state["running"] = False

    def test_get_admin_data(self):
        """GET /api/admin-data が 200 OK で DB マスター由来の完全データを返すこと (Drop 71)"""
        status, _, body = self._request("/api/admin-data")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIsInstance(data, dict)
        self.assertIn("councils", data)
        self.assertIn("meetings", data)
        self.assertIn("ministries", data)
        self.assertIn("categories", data)
        self.assertIn("scrapingRules", data)

    def test_get_materials_status(self):
        """GET /api/materials/status が 200 OK でローカル保存統計を返すこと (Drop 71)"""
        status, _, body = self._request("/api/materials/status")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data.get("status"), "success")
        self.assertIn("summary", data)
        summary = data["summary"]
        self.assertTrue("downloadedCount" in summary or "downloaded_count" in summary)
        self.assertTrue("pendingCount" in summary or "pending_count" in summary)

    def test_get_materials_view_security(self):
        """GET /api/materials/view のパストラバーサル防止セキュリティ検証 (Drop 71)"""
        # 不正なトラバーサルパス
        status, _, body = self._request("/api/materials/view?path=../../windows/system32/cmd.exe")
        self.assertIn(status, [400, 403, 404])
        # 存在しないパス
        status_404, _, _ = self._request("/api/materials/view?path=non_existent_file.pdf")
        self.assertEqual(status_404, 404)

    def test_post_materials_download(self):
        """POST /api/materials/download がバックグラウンド保存タスクを安全に起動すること (Drop 71)"""
        from unittest.mock import patch
        with patch.object(server, "download_materials", return_value={"downloaded": 0, "failed": 0}):
            status, _, body = self._request("/api/materials/download", method="POST", data={})
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertEqual(data.get("status"), "started")
            self.assertIn("Local materials download", data.get("message", ""))

    def test_post_materials_sync_status(self):
        """POST /api/materials/sync-status がローカル格納状況を安全に同期すること (Drop 72)"""
        from unittest.mock import patch
        mock_stats = {"matched": 10, "pending": 2, "total": 12, "total_size_bytes": 1024}
        with patch.object(server, "sync_local_materials_status", return_value=mock_stats):
            status, _, body = self._request("/api/materials/sync-status", method="POST", data={})
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertEqual(data.get("status"), "success")
            self.assertIn("stats", data)
            self.assertIn("summary", data)


    def test_create_server_port_fallback(self):
        """Drop 138: ポート競合時に次の一意な空きポートへ自動フォールバックすること"""
        import socket
        # 一時的なソケットでポートを占有
        s1 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s1.bind(("127.0.0.1", 0))
        occupied_port = s1.getsockname()[1]

        try:
            httpd, bound_port = server.create_server(
                start_port=occupied_port,
                max_tries=5,
                host="127.0.0.1",
                handler_class=QuietHandler
            )
            self.assertNotEqual(bound_port, occupied_port)
            self.assertGreater(bound_port, occupied_port)
            httpd.server_close()
        finally:
            s1.close()

    def test_route_dispatch_tables_integrity(self):
        """GET_ROUTES / POST_ROUTES が全て呼び出し可能なハンドラに紐付き、期待ルートを網羅していること"""
        expected_get = {
            "/docs/data.json", "/data.json", "/api/admin-data", "/api/materials/status",
            "/api/materials/view", "/api/discovery-keywords", "/api/discovered-councils",
            "/api/verification-report", "/api/rejected-councils", "/api/get-crawler-config",
            "/api/discovery-status", "/api/crawler-status", "/api/unconfirmed-meetings",
            "/api/new-meetings", "/api/backups",
        }
        expected_post = {
            "/api/materials/download", "/api/materials/sync-status",
            "/api/save-ministry-updates", "/api/save-verification-report",
            "/api/save-discovery-keywords", "/api/save-crawler-config",
            "/api/save-rejected-councils", "/api/reject-council",
            "/api/revert-rejected-council", "/api/run-discovery",
            "/api/run-crawler", "/api/stop-crawler",
            "/api/toggle-manual-lock", "/api/rollback-data",
        }
        self.assertEqual(set(server.CustomHandler.GET_ROUTES.keys()), expected_get)
        self.assertEqual(set(server.CustomHandler.POST_ROUTES.keys()), expected_post)
        for route, handler in server.CustomHandler.GET_ROUTES.items():
            self.assertTrue(callable(handler), f"GET route {route} handler is not callable")
        for route, handler in server.CustomHandler.POST_ROUTES.items():
            self.assertTrue(callable(handler), f"POST route {route} handler is not callable")

    def test_post_toggle_manual_lock_uses_db_helper(self):
        """POST /api/toggle-manual-lock が DB 差分更新ヘルパー経由で処理されキャッシュをクリアすること"""
        from unittest.mock import patch
        with patch.object(server, "toggle_manual_lock_in_db", return_value=True) as mock_toggle, \
             patch.object(server, "clear_data_json_cache") as mock_clear:
            status, _, body = self._request(
                "/api/toggle-manual-lock",
                method="POST",
                data={"id": "cao-test", "type": "council", "manualLock": True},
            )
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertEqual(data.get("status"), "ok")
            mock_toggle.assert_called_once_with(
                target_id="cao-test",
                target_type="council",
                lock_value=True,
                db_path=server.DEFAULT_DB_PATH,
                run_export=True,
            )
            mock_clear.assert_called_once_with(server.DATA_JSON_FILE)

    def test_root_portal_and_docs_assets_resolution(self):
        """ルートパス基準の公開ポータル資産が / および /docs/index.html 経由で 200 解決され、未存在パスは 404 になること"""
        for path in (
            "/",
            "/docs/index.html",
            "/styles.css?v=20261209",
            "/app.js?v=20261209",
            "/vendor/chartjs/chart.umd.min.js",
            "/vendor/THIRD_PARTY_LICENSES.txt",
        ):
            status, _, body = self._request(path)
            self.assertEqual(status, 200, f"Expected 200 OK for {path}, got {status}")
            if path in ("/", "/docs/index.html"):
                self.assertIn("政策会議ウォッチ", body)

        status_404, _, _ = self._request("/nonexistent-asset-xyz.css")
        self.assertEqual(status_404, 404)


if __name__ == "__main__":
    unittest.main()

