"""Contract tests for the read-only Ashan UI system workbench."""
from __future__ import annotations

import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ui_system_workbench.py"
SPEC = importlib.util.spec_from_file_location("ui_system_workbench", SCRIPT)
assert SPEC and SPEC.loader
workbench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(workbench)


class UiSystemWorkbenchTests(unittest.TestCase):
    def test_extracts_light_and_dark_root_tokens_but_ignores_component_scoped_vars(self):
        css = '''
        :root { --ashan-color-main: #123456; --ashan-space-1: 4px; }
        html[data-theme="dark"] { --ashan-color-main: #abcdef; }
        .local-component { --ashan-color-main: pink; }
        '''
        manifest = workbench.build_catalog(css, "AshanUI.formatMoney = function() {};", "Use AshanUI.formatMoney")
        token = next(item for item in manifest["tokens"] if item["name"] == "--ashan-color-main")
        self.assertEqual(token["modes"], {"light": "#123456", "dark": "#abcdef"})
        self.assertEqual(token["category"], "color")
        spacing = next(item for item in manifest["tokens"] if item["name"] == "--ashan-space-1")
        self.assertEqual(spacing["category"], "spacing")
        self.assertNotIn("--local-component", [item["name"] for item in manifest["tokens"]])
        self.assertEqual(manifest["documented_reuse"], ["formatMoney"])
        self.assertIn("formatMoney", manifest["detected_members"])

    def test_catalog_html_is_read_only_searchable_and_has_no_inline_style_attributes(self):
        manifest = workbench.build_catalog(
            ":root { --ashan-color-main: #123456; } html[data-theme=\"dark\"] { --ashan-color-main: #abcdef; }",
            "AshanUI.formatMoney = function() {}; AshanUI.formatDocStatus = function() {};",
            "AshanUI.formatMoney is canonical",
        )
        page = workbench.render_catalog_html(manifest)
        self.assertIn("只读索引", page)
        self.assertIn("catalog-search", page)
        self.assertIn("预览深色配色", page)
        self.assertIn("复制 AI 规范 JSON", page)
        self.assertNotRegex(page, re.compile(r"\\bstyle\\s*=", re.I))
        self.assertIn("--ashan-color-main: #abcdef", page)

    def test_embedded_manifest_escapes_script_terminators(self):
        payload = {"text": "</script><script>alert(1)</script>"}
        encoded = workbench._safe_json(payload)
        self.assertNotIn("</script>", encoded.lower())
        self.assertEqual(json.loads(encoded), payload)

    def test_page_spec_requires_simple_label_and_explicit_http_url(self):
        self.assertEqual(workbench.parse_page_spec("stock-ledger=https://erp.example/desk/stock"), ("stock-ledger", "https://erp.example/desk/stock"))
        for value in ("bad label=https://erp.example", "stock-ledger=javascript:alert(1)", "=https://erp.example"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                workbench.parse_page_spec(value)

    def test_viewport_parser_checks_ranges_and_format(self):
        self.assertEqual(workbench.parse_viewports("1366x768,1920x1080"), [(1366, 768), (1920, 1080)])
        for value in ("bad", "100x100", "1366x768,"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                workbench.parse_viewports(value)

    def test_audit_summary_only_returns_redacted_structural_metrics(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            data = {
                "page_label": "stock-ledger", "viewport": {"width": 1366, "height": 768},
                "navigation": {"status": "matched"},
                "dom": {
                    "elements": [{}, {}], "controls": [{}], "tables": [{}, {}],
                    "overflow": [{"truncated": True}, {"truncated": False}],
                    "viewport_scroll": {"horizontal_overflow": False},
                    "errors": [{"category": "type_error", "message": "sensitive value"}],
                    "http_errors": [{}], "network_failures": [],
                },
            }
            (folder / "ui-context.json").write_text(json.dumps(data), encoding="utf-8")
            result = workbench._audit_summary(folder)
            self.assertEqual(result["tables"], 2)
            self.assertEqual(result["truncated_candidates"], 1)
            self.assertEqual(result["browser_error_categories"], ["type_error"])
            self.assertNotIn("sensitive value", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
