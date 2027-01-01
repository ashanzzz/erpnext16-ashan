from __future__ import annotations

import ast
import unittest
from pathlib import Path

SERVICE_PATH = Path(__file__).resolve().parents[2] / 'ashan_cn_procurement' / 'ashan_cn_procurement' / 'services' / 'print_template_service.py'


def _function_body(path: Path, function_name: str) -> tuple[str, ast.FunctionDef]:
    source = path.read_text(encoding='utf-8')
    tree = ast.parse(source, str(path))
    fn = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == function_name
    )
    return ast.get_source_segment(source, fn) or '', fn


class TestPrintTemplateServiceContract(unittest.TestCase):
    def test_explicit_missing_bootstrap_template_never_silently_falls_back(self):
        body, _ = _function_body(SERVICE_PATH, 'get_print_studio_bootstrap')

        self.assertIn('picked_name = (template_name or "").strip()', body)
        self.assertRegex(
            body,
            r'if\s+picked_name\s*:\s*[\s\S]*?if\s+not\s+frappe\.db\.exists\("Ashan Print Template",\s*picked_name\)\s*:\s*[\s\S]*?frappe\.throw\(',
            'An explicitly requested missing template must fail instead of selecting another template or a starter draft.',
        )

    def test_read_endpoints_do_not_seed_or_upgrade_factory_templates(self):
        for function_name in ('get_print_studio_bootstrap', 'get_print_preview_payload'):
            with self.subTest(function_name=function_name):
                body, _ = _function_body(SERVICE_PATH, function_name)
                self.assertNotIn(
                    'ensure_factory_print_templates()',
                    body,
                    f'{function_name} must remain read-only; template seeding/upgrades belong to migration/setup.',
                )

    def test_template_boundary_requires_read_and_company_scope(self):
        """Renderer checks standard document read permission before exposing its fields."""
        body, _ = _function_body(SERVICE_PATH, '_build_standard_doctype_context')
        self.assertIn('frappe.has_permission(target_doctype, "read", doc)', body)
        self.assertIn('assert_company_access(doc.company)', body)

    def test_reimbursement_preview_reuses_permission_checked_read_path(self):
        """The Studio preview must authorize its source reimbursement before assembling detail data."""
        body, _ = _function_body(SERVICE_PATH, 'render_doctype_voucher')
        self.assertIn('frappe.has_permission("Reimbursement Request", "read", rr)', body)
        self.assertIn('assert_company_access(rr.company)', body)
        self.assertLess(body.index('frappe.has_permission("Reimbursement Request", "read", rr)'), body.index('_assemble_reimbursement_detail_dict(rr)'))


    def test_unsaved_schema_preview_validates_selected_template_and_company(self):
        body, _ = _function_body(SERVICE_PATH, 'preview_print_schema')
        self.assertIn('template_name', body)
        self.assertIn('company', body)
        self.assertIn('template_doc.check_permission("read")', body)
        self.assertIn('_assert_template_scope(template_doc, target_doctype=dt, company=comp or None)', body)
        self.assertIn('company_hint=comp or None', body)

    def test_document_preview_rejects_company_mismatch_with_requested_template_scope(self):
        body, _ = _function_body(SERVICE_PATH, 'render_doctype_voucher')
        self.assertIn('company_hint', body)
        self.assertIn('company != expected_company', body)
        self.assertIn('rr.company != expected_company', body)
        self.assertIn('frappe.PermissionError', body)


    def test_version_listing_and_preview_authorize_template_doc_before_exposing_history(self):
        listing, _ = _function_body(SERVICE_PATH, 'get_print_template_versions')
        preview, _ = _function_body(SERVICE_PATH, 'preview_print_template_version')
        for name, body in [('listing', listing), ('preview', preview)]:
            with self.subTest(endpoint=name):
                self.assertIn('doc.check_permission("read")', body)
                self.assertIn('assert_company_access(doc.company)', body)
                self.assertLess(body.index('doc.check_permission("read")'), body.index('frappe.get_list(') if name == 'listing' else body.index('ver = frappe.get_doc'))


    def test_sample_document_catalog_is_explicitly_read_only(self):
        body, _ = _function_body(SERVICE_PATH, 'list_sample_documents')
        self.assertIn('frappe.get_list(', body)
        self.assertNotIn('frappe.get_all(', body)
        self.assertNotIn('ignore_permissions', body)
        self.assertIn('get_allowed_companies()', body)

    def test_unsaved_preview_uses_authorized_template_company_for_data_render(self):
        body, _ = _function_body(SERVICE_PATH, 'preview_print_schema')
        self.assertIn('company_hint=comp or None', body)
        self.assertIn('_assert_template_scope(template_doc, target_doctype=dt, company=comp or None)', body)


    def test_document_print_endpoint_checks_permissions_before_detail_reads(self):
        service = Path(__file__).resolve().parents[2] / 'ashan_cn_procurement' / 'ashan_cn_procurement' / 'services' / 'reimbursement_picker_service.py'
        source = service.read_text(encoding='utf-8-sig')
        tree = ast.parse(source, str(service))
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'record_reimbursement_print')
        body = ast.get_source_segment(source, function) or ''
        self.assertIn('frappe.has_permission("Reimbursement Request", "print", rr)', body)
        self.assertIn('frappe.has_permission("Reimbursement Request", "read", rr)', body)
        self.assertLess(body.index('frappe.has_permission("Reimbursement Request", "read", rr)'), body.index('_assemble_reimbursement_detail_dict(rr)'))

    def test_company_scoped_template_bootstrap_filters_preview_samples_to_template_company(self):
        body, _ = _function_body(SERVICE_PATH, 'get_print_studio_bootstrap')
        self.assertIn('samples = list_sample_documents(effective_dt).get("docs", [])', body)
        self.assertIn('if active_doc and active_doc.company:', body)
        self.assertIn('row.get("company") == active_doc.company', body)



    def test_print_doctype_allowlist_excludes_unsupported_doctypes(self):
        service = Path(__file__).resolve().parents[2] / 'ashan_cn_procurement' / 'ashan_cn_procurement' / 'print_engine' / 'schema_renderer.py'
        source = service.read_text(encoding='utf-8-sig')
        tree = ast.parse(source, str(service))
        assignment = next(node for node in ast.walk(tree) if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == 'PRINT_DOCTYPE_FIELD_CATALOG')
        catalog = ast.literal_eval(assignment.value)
        self.assertNotIn('User', catalog)
        self.assertIn('Purchase Invoice', catalog)
        self.assertIn('Payroll Jizhong', catalog)


    def test_payroll_preview_requires_explicit_authorized_company(self):
        body, _ = _function_body(SERVICE_PATH, 'preview_print_schema')
        self.assertIn('if dt in ("Payroll Jizhong", "Payroll Qifu") and not comp:', body)
        self.assertIn('_assert_payroll_doctype_company(dt, comp)', body)


    def test_version_rollback_checks_version_owner_before_loading_snapshot(self):
        body, _ = _function_body(SERVICE_PATH, 'rollback_print_template_version')
        self.assertLess(body.index('frappe.db.get_value("Ashan Print Template Version", vname, "template")'), body.index('target_ver = frappe.get_doc("Ashan Print Template Version", vname)'))
        self.assertLess(body.index('if version_template != doc.name:'), body.index('target_ver = frappe.get_doc("Ashan Print Template Version", vname)'))


    def test_print_schema_renderer_has_bounded_complexity_before_expanding_cells(self):
        renderer = Path(__file__).resolve().parents[2] / "ashan_cn_procurement" / "ashan_cn_procurement" / "print_engine" / "schema_renderer.py"
        source = renderer.read_text(encoding="utf-8-sig")
        for limit in ("MAX_SCHEMA_ROWS", "MAX_SCHEMA_COLS", "MAX_SCHEMA_CELLS", "MAX_SCHEMA_TEXT_CHARS", "MAX_SCHEMA_IMAGE_B64_CHARS"):
            with self.subTest(limit=limit):
                self.assertIn(limit, source)
        start = source.index("def normalize_schema(")
        end = source.index("\ndef ", start + 8)
        body = source[start:end]
        self.assertLess(body.index("len(raw_cols)"), body.index("occupied: set[tuple[int, int]]"))
        self.assertLess(body.index("len(raw_rows)"), body.index("occupied: set[tuple[int, int]]"))


    def test_template_export_requires_read_permission_and_company_scope(self):
        body, _ = _function_body(SERVICE_PATH, 'export_print_template_json')
        self.assertIn('_assert_template_read()', body)
        self.assertIn('assert_company_access(doc.company)', body)

    def test_set_default_requires_write_permission_and_company_scope(self):
        body, _ = _function_body(SERVICE_PATH, 'set_default_print_template')
        self.assertIn('_assert_template_write(', body)
        self.assertIn('doc.check_permission("write")', body)
        self.assertIn('assert_company_access(doc.company)', body)


    def test_payroll_templates_cannot_be_global_or_fall_back_across_companies(self):
        helper, _ = _function_body(SERVICE_PATH, '_assert_payroll_doctype_company')
        resolver, _ = _function_body(SERVICE_PATH, 'resolve_active_print_template')
        self.assertIn('target_doctype in ("Payroll Jizhong", "Payroll Qifu") and not comp', helper)
        self.assertIn('if target_doctype in ("Payroll Jizhong", "Payroll Qifu") and not row_comp:', resolver)


    def test_xlsx_parser_returns_only_bounded_geometry_before_allocating_schema_cells(self):
        renderer = Path(__file__).resolve().parents[2] / "ashan_cn_procurement" / "ashan_cn_procurement" / "print_engine" / "schema_renderer.py"
        source = renderer.read_text(encoding="utf-8-sig")
        body = _function_body(renderer, 'xlsx_to_schema_json')[0]
        self.assertIn('MAX_SCHEMA_ROWS', body)
        self.assertIn('MAX_SCHEMA_COLS', body)
        self.assertIn('MAX_SCHEMA_CELLS', body)
        self.assertLess(body.index('len(tpl.col_pcts)'), body.index('cells = []'))
        self.assertLess(body.index('row_count > MAX_SCHEMA_ROWS'), body.index('cells = []'))


    def test_preview_passes_selected_template_into_render_context(self):
        body, _ = _function_body(SERVICE_PATH, 'preview_print_schema')
        self.assertIn('template_name=tname or None', body)


    def test_normalize_schema_rejects_oversized_dimensions_and_cell_payloads(self):
        renderer = Path(__file__).resolve().parents[2] / "ashan_cn_procurement" / "ashan_cn_procurement" / "print_engine" / "schema_renderer.py"
        source = renderer.read_text(encoding="utf-8-sig")
        tree = ast.parse(source, str(renderer))
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "normalize_schema")
        body = ast.get_source_segment(source, fn) or ""
        self.assertIn("MAX_SCHEMA_ROWS", body)
        self.assertIn("MAX_SCHEMA_COLS", body)
        self.assertIn("MAX_SCHEMA_CELLS", body)
        self.assertIn("MAX_SCHEMA_TEXT_CHARS", source)
        self.assertLess(body.index("len(raw_cols)"), body.index("occupied: set"))
        self.assertLess(body.index("len(raw_rows)"), body.index("occupied: set"))
        self.assertIn("len(text_value) > MAX_SCHEMA_TEXT_CHARS", body)



class TestPrintOutput(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sys
        from unittest.mock import patch

        with patch.object(sys, "path", [str(SERVICE_PATH.parents[2]), *sys.path]):
            from ashan_cn_procurement.print_engine import excel_template_renderer, schema_renderer
        cls.excel = excel_template_renderer
        cls.schema = schema_renderer

    def test_upper_amount_uses_the_same_printed_cents(self):
        cases = {
            "0": "零元整", "0.05": "伍分", "1.01": "壹元零壹分", "1.05": "壹元零伍分",
            "-101.01": "负壹佰零壹元零壹分", "10000": "壹万元整", "100000001.10": "壹亿零壹元壹角",
            "100010001.05": "壹亿零壹万零壹元零伍分", "1000000000000": "壹万亿元整",
            "2.675": "贰元陆角捌分", "-0.004": "零元整",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(self.excel.amount_to_chinese_upper(value), expected)
        self.assertEqual(self.schema._format_cell_value("2.675", "money"), "2.68")
        self.assertEqual(self.schema._format_cell_value("-0.004", "money_yen"), "¥0.00")
        for value in ("1e18", "Infinity", "NaN", "invalid", "1,2", "1,,234"):
            with self.assertRaises(ValueError):
                self.excel.amount_to_chinese_upper(value)

    def test_missing_workbook_uses_the_same_factory_and_each_line_once(self):
        import tempfile
        from unittest.mock import patch

        import runpy
        import shutil

        factory = runpy.run_path(str(SERVICE_PATH.parents[3] / "scripts/generate_reim_excel_template.py"))
        folder_source = self.schema.TEMPLATE_DIR
        with tempfile.TemporaryDirectory() as folder, patch.object(self.schema, "TEMPLATE_DIR", Path(folder)):
            with self.assertRaises(ValueError):
                self.schema.get_factory_reimbursement_schema()
            shutil.copyfile(folder_source / "reimbursement_voucher.json", Path(folder) / "reimbursement_voucher.json")
            schema = self.schema.get_factory_reimbursement_schema()
            self.assertEqual((len(schema["cols"]), len(schema["rows"])), (17, 22))
            factory["build_reimbursement_workbook"]().save(Path(folder) / "reimbursement_voucher.xlsx")
            self.assertEqual(schema, self.schema.get_factory_reimbursement_schema())
            for n, pages in ((0, 1), (1, 1), (11, 1), (12, 2), (22, 2), (23, 3)):
                lines = [{"物料名称": f"LINE-{j:04}", "合计金额": "1.05"} for j in range(n)]
                result = self.schema.render_schema_template(schema, {}, lines)
                self.assertEqual(result["template_meta"]["pages"], pages)
                self.assertEqual(result["html"].count("LINE-"), n)
                self.assertEqual([result["html"].index(r["物料名称"]) for r in lines],
                                 sorted(result["html"].index(r["物料名称"]) for r in lines))

    def test_custom_print_dimensions_reach_pdf_assembly(self):
        schema = self.schema.get_factory_reimbursement_schema()
        schema.update(paper_size="Custom", paper_width_mm=238.5, paper_height_mm=172.0)
        result = self.schema.render_schema_template(schema)
        self.assertEqual((result["paper_width_mm"], result["paper_height_mm"]), (238.5, 172.0))
        self.assertEqual(result["margins_mm"], schema["margins_mm"])

    def test_authoritative_header_is_never_replaced_or_allocated_to_a_line(self):
        schema = self.schema.get_factory_reimbursement_schema()
        schema["footer"]["left"] = "{{金额小写}}|{{金额大写}}|{{总计.合计金额}}|{{总计.合计大写}}|{{本页.合计金额}}"
        rows = [{"金额": 10, "合计金额": 0}] + [{"金额": 10} for _ in range(11)]
        for header, display, upper in [(0, "0.00", "零元整"), ("113.05", "113.05", "壹佰壹拾叁元零伍分"),
                                       ("-1.01", "-1.01", "负壹元零壹分")]:
            result = self.schema.render_schema_template(schema, {"金额小写": header, "金额大写": "stale"}, rows)
            for subtotal in ("100.00", "10.00"):
                self.assertIn(f"{display}|{upper}|{display}|{upper}|{subtotal}", result["html"])
            self.assertNotIn("stale", result["html"])


if __name__ == '__main__':
    unittest.main()
