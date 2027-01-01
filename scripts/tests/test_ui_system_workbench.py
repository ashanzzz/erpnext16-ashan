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

    def test_catalog_includes_facade_methods_without_promoting_nested_callbacks(self):
        js = """window.AshanUI = Object.assign(window.AshanUI || {}, {
    visible: function () {
        return { nested: function () {} };
    },
    internal: function () {}
});
const other = {
    unrelated: function () {}
};"""
        catalog = workbench.build_catalog("", js, "AshanUI.visible AshanUI.nested AshanUI.unrelated")
        self.assertEqual(catalog["documented_reuse"], ["visible"])
        self.assertEqual(catalog["detected_members"], ["internal", "visible"])

    def test_print_sites_are_sorted_private_and_exclude_tests(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "view.js").write_text(
                '// window.print()\nAshanUI.openPrintSchemaPreview({doc_name: "PRIVATE"});\n'
                'window.open("/printview?name=PRIVATE");win.print();', encoding="utf-8")
            (root / "a.py").write_text(
                'raise RuntimeError()\nws.print_area = "PRIVATE"\nrender_schema_template(s, rows)', encoding="utf-8")
            (root / "tests").mkdir()
            (root / "tests" / "demo.js").write_text('window.print()', encoding="utf-8")
            sites = workbench.source_inventory(root)["print_sites"]
            self.assertEqual([site["kind"] for site in sites], [
                "print_area", "render_schema_template", "schema_preview", "browser", "frappe_printview",
            ])
            self.assertEqual([site["line"] for site in sites], [2, 3, 2, 3, 3])
            self.assertNotIn("PRIVATE", json.dumps(sites))

    def test_inventory_reads_metadata_without_executing_source_or_copying_records(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "demo"
            module = root / "demo"
            page = module / "page" / "example" / "example.json"
            page.parent.mkdir(parents=True)
            page.write_text(json.dumps({"doctype": "Page", "name": "example", "owner": "private",
                                        "roles": [{"role": "Operator"}]}), encoding="utf-8")
            (root / "hooks.py").write_text('raise RuntimeError()\ndoctype_js = {"A": "a.js"}', encoding="utf-8")
            (root / "api.py").write_text(
                '@frappe.whitelist(methods=["POST"])\ndef apply(): pass\n'
                '@frappe.whitelist()\ndef read(): pass\n', encoding="utf-8")
            inventory = workbench.source_inventory(root)
            self.assertEqual(inventory["surfaces"][0]["roles"], ["Operator"])
            self.assertEqual(inventory["hooks"]["doctype_js"], {"A": "a.js"})
            self.assertEqual([api["methods"] for api in inventory["rpc"]], [["POST"], None])
            self.assertNotIn("private", json.dumps(inventory))

    def test_current_inventory_covers_all_desk_metadata_and_canonical_kit(self):
        root = workbench.CSS_PATH.parents[2]
        inventory = workbench.source_inventory(root, tracked_only=True)
        for kind in ("page", "doctype", "report", "workspace", "workspace_sidebar"):
            expected = {f.relative_to(root).as_posix() for f in (root / root.name / kind).rglob("*.json")}
            self.assertTrue(expected)
            self.assertTrue(expected <= {row["path"] for row in inventory["surfaces"]})
        catalog = workbench.build_catalog("", workbench.JS_PATH.read_text(encoding="utf-8"),
                                         workbench.REUSE_PATH.read_text(encoding="utf-8"))
        self.assertIn("renderPeriodSelector", catalog["documented_reuse"])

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
