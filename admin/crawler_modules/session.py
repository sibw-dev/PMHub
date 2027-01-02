# -*- coding: utf-8 -*-
"""
session.py:
クローラー実行セッション管理（ログハンドル・キャッシュ・WAF遮断状態のライフサイクル）および
前回クロールの新着フラグリセット共通処理（RF-4）
"""

import os
import sqlite3
import sys
import threading

from .fetcher import (
    _resolve_crawler_attr,
    init_crawler_logfile,
    load_http_conditional_cache,
    register_crawler_logfile,
    reset_waf_blocked_ministries,
    safe_emit_log,
    save_http_conditional_cache,
    unregister_crawler_logfile,
)


def reset_newly_discovered_flags(
    data,
    emit=None,
    db_path=None,
    partial_cids=None,
    prev_last_crawl="",
):
    """前回クロールで付与された新着フラグをメモリおよび SQLite マスターDB でリセットする。"""
    prev_ts = str(prev_last_crawl or "").replace("-", "/")
    reset_m_cnt = 0
    for m in data.get("meetings", []):
        if m.get("isNewlyDiscovered"):
            if partial_cids is not None and m.get("councilId") not in partial_cids:
                continue
            m["isNewlyDiscovered"] = False
            reset_m_cnt += 1

    reset_c_cnt = 0
    for c in data.get("councils", []):
        if c.get("isNewlyDiscovered"):
            if partial_cids is not None and c.get("id") not in partial_cids:
                continue
            disc_at = str(c.get("discoveredAt") or "").replace("-", "/")
            if prev_ts and disc_at and disc_at > prev_ts:
                continue
            c["isNewlyDiscovered"] = False
            reset_c_cnt += 1

    if emit and (reset_m_cnt > 0 or reset_c_cnt > 0):
        emit(
            f"[新着リセット] 前回クロールの新着フラグをリセットしました "
            f"(開催回: {reset_m_cnt}件, 会議体: {reset_c_cnt}件)"
        )

    target_db = db_path or os.path.join(os.path.dirname(os.path.dirname(__file__)), "pmhub.db")
    try:
        if os.path.exists(target_db):
            from db.io_helpers import open_db_connection
            conn = open_db_connection(target_db)
            try:
                with conn:
                    if partial_cids is not None:
                        if partial_cids:
                            placeholders = ",".join("?" for _ in partial_cids)
                            cid_params = tuple(partial_cids)
                            conn.execute(
                                f"UPDATE meetings SET is_newly_discovered = 0 "
                                f"WHERE is_newly_discovered = 1 AND council_id IN ({placeholders});",
                                cid_params,
                            )
                            if prev_ts:
                                conn.execute(
                                    f"UPDATE councils SET is_newly_discovered = 0 "
                                    f"WHERE is_newly_discovered = 1 AND id IN ({placeholders}) "
                                    f"AND (discovered_at IS NULL OR discovered_at = '' "
                                    f"OR REPLACE(discovered_at, '-', '/') <= ?);",
                                    cid_params + (prev_ts,),
                                )
                            else:
                                conn.execute(
                                    f"UPDATE councils SET is_newly_discovered = 0 "
                                    f"WHERE is_newly_discovered = 1 AND id IN ({placeholders});",
                                    cid_params,
                                )
                    else:
                        conn.execute(
                            "UPDATE meetings SET is_newly_discovered = 0 WHERE is_newly_discovered = 1;"
                        )
                        if prev_ts:
                            conn.execute(
                                "UPDATE councils SET is_newly_discovered = 0 "
                                "WHERE is_newly_discovered = 1 "
                                "AND (discovered_at IS NULL OR discovered_at = '' "
                                "OR REPLACE(discovered_at, '-', '/') <= ?);",
                                (prev_ts,),
                            )
                        else:
                            conn.execute(
                                "UPDATE councils SET is_newly_discovered = 0 WHERE is_newly_discovered = 1;"
                            )
            finally:
                conn.close()
    except sqlite3.Error as e_rst:
        if emit:
            emit(f"[WARN] 新着フラグリセットDB更新をスキップ: {e_rst}")

    return reset_m_cnt, reset_c_cnt


class CrawlSession:
    """クロール実行ごとのログ出力・WAF遮断状態・条件付きキャッシュのライフサイクルを管理する。"""

    def __init__(self, progress_callback=None, reset_state_on_start=True):
        self.progress_callback = progress_callback
        self.reset_state_on_start = reset_state_on_start
        self.log_f = None
        self.latest_f = None
        self.log_filepath = None
        self.latest_filepath = None
        self._emit_lock = threading.Lock()
        self._closed = False

    def emit(self, msg, payload=None):
        with self._emit_lock:
            safe_emit_log(msg)
        if self.progress_callback:
            try:
                self.progress_callback(msg, payload)
            except Exception as pe:
                try:
                    print(f"[WARN] progress_callback error: {pe}", file=sys.stderr)
                except OSError:
                    pass

    def prepare_caches(self):
        reset_waf_blocked_ministries()
        load_http_conditional_cache()

    def __enter__(self):
        init_fn = _resolve_crawler_attr('init_crawler_logfile', init_crawler_logfile)
        self.log_f, self.latest_f, self.log_filepath, self.latest_filepath = init_fn()
        register_crawler_logfile(self.log_f)
        register_crawler_logfile(self.latest_f)
        self._closed = False
        if self.reset_state_on_start:
            self.prepare_caches()
        return self

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            save_http_conditional_cache()
        finally:
            unregister_crawler_logfile(self.log_f)
            unregister_crawler_logfile(self.latest_f)
            for fh in (self.log_f, self.latest_f):
                if fh:
                    try:
                        fh.close()
                    except OSError:
                        pass

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False
