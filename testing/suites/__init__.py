# -*- coding: utf-8 -*-
"""
testing.suites package
PMHub 統合テストスイート 各レイヤー検証モジュール群 (R-7)
- syntax_and_links: L1 (構文・命名規約・リンク疎通) & L2 (UI/JS実行時検証)
- data_integrity: L3 (会議品質・重複排除・SQLite/2系統JSON完全同期・25MiB上限)
- crawler_integrity: L4 (管理サーバーAPI) & L5 (手動保護・ルール・ホスト分散・廃止管理)
"""

from .syntax_and_links import (
    DivBalanceChecker,
    get_node_command,
    check_js_syntax,
    check_syntax_errors,
    is_valid_test_url,
    get_added_urls_from_git,
    check_link_health,
    check_js_runtime_crash,
)
from .data_integrity import (
    check_duplicate_meetings_quality,
    check_sqlite_and_split_export_sync,
)
from .crawler_integrity import (
    _run_inprocess_or_fallback,
    check_admin_server_api,
    check_crawler_regression,
    check_scraping_rules_quality,
    check_host_interleaving_and_junk_clean,
    check_active_filtering_and_closed_management,
)

__all__ = [
    "DivBalanceChecker",
    "get_node_command",
    "check_js_syntax",
    "check_syntax_errors",
    "is_valid_test_url",
    "get_added_urls_from_git",
    "check_link_health",
    "check_js_runtime_crash",
    "check_duplicate_meetings_quality",
    "check_sqlite_and_split_export_sync",
    "_run_inprocess_or_fallback",
    "check_admin_server_api",
    "check_crawler_regression",
    "check_scraping_rules_quality",
    "check_host_interleaving_and_junk_clean",
    "check_active_filtering_and_closed_management",
]
