#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
admin/_bootstrap.py
===================
Canonical path bootstrap helper ensuring ``admin/`` is registered on ``sys.path``
so all PMHub modules can use single ``admin/``-rooted imports without
``try: from admin.xxx except ImportError: from xxx`` dual-import boilerplate.
"""

from pathlib import Path
import sys

ADMIN_DIR = Path(__file__).resolve().parent
REPO_ROOT = ADMIN_DIR.parent


def ensure_admin_paths() -> Path:
    """Register ``admin/`` (and repository root if needed) on ``sys.path``."""
    admin_str = str(ADMIN_DIR)
    if admin_str not in sys.path:
        sys.path.insert(0, admin_str)
    return ADMIN_DIR
