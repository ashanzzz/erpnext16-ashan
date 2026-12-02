from __future__ import annotations

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"


def test_no_windmill_or_real_requests_imports():
    report_root = PKG / "business_center" / "reports"
    for path in report_root.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "import wmill" not in text
        assert "import requests" not in text
        assert "import urllib.request" not in text


def test_public_api_surface_is_registry_governed():
    """The whitelist surface is governed by .agents/architecture/api_registry.json.

    The guard `scripts/ai_architecture_guard.py` blocks unregistered new
    endpoints in every PR, so this test only verifies the registry exists and
    stays parseable instead of pinning a single allowed endpoint.
    """
    registry = json.loads((ROOT / ".agents" / "architecture" / "api_registry.json").read_text(encoding="utf-8"))
    endpoints = {entry["endpoint"] for entry in registry["apis"]}
    assert endpoints, "api_registry.json must register at least one endpoint"
    assert all(entry.startswith("ashan_cn_procurement.") for entry in endpoints)

