from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SERVICE = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement" / "services" / "print_template_service.py"
PAGE = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement" / "ashan_cn_procurement" / "page" / "print_template_studio" / "print_template_studio.js"

def function_source(name: str) -> str:
    source = SERVICE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)
    return ast.get_source_segment(source, fn) or ""

class PrintTemplateReadContracts(unittest.TestCase):
    def test_bootstrap_and_preview_read_paths_do_not_seed_templates(self):
        self.assertNotIn("ensure_factory_print_templates()", function_source("get_print_studio_bootstrap"))
        self.assertNotIn("ensure_factory_print_templates()", function_source("get_print_preview_payload"))

    def test_selected_template_read_endpoints_enforce_document_permission(self):
        for name in ("get_print_template_versions", "preview_print_template_version", "export_print_template_json"):
            with self.subTest(name=name):
                self.assertIn('doc.check_permission("read")', function_source(name))

    def test_ui_has_clear_primary_actions_and_keyboard_progressive_disclosure(self):
        source = PAGE.read_text(encoding="utf-8")
        self.assertIn('id="pts-btn-save"', source)
        self.assertIn('class="pts-action-disclosure"', source)
        self.assertIn('class="pts-tools-disclosure"', source)
        self.assertIn('更多操作', source)
        self.assertIn('格式与表格工具', source)
        self.assertIn('aria-hidden', source)
        self.assertIn('ArrowLeft', source)
        self.assertIn('ArrowRight', source)

if __name__ == "__main__":
    unittest.main()
