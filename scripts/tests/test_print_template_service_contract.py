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

    def test_studio_load_is_synthetic_until_an_explicit_scoped_request(self):
        body, _ = _function_body(SERVICE_PATH, 'get_print_studio_bootstrap')
        self.assertNotIn('list_sample_documents(', body)
        self.assertIn('"sample_docs": samples', body)
        catalog, _ = _function_body(SERVICE_PATH, 'list_sample_documents')
        self.assertIn('assert_company_access(scope)', catalog)
        self.assertIn('allowed = {scope}', catalog)
        self.assertIn('"company": comp_txt', catalog)
        self.assertIn('_assert_payroll_doctype_company(dt, scope)', catalog)

    def test_real_previews_require_print_in_addition_to_read(self):
        for fn in ('_build_standard_doctype_context', '_build_payroll_context', 'render_doctype_voucher'):
            source, _ = _function_body(SERVICE_PATH, fn)
            self.assertIn('"print",', source)
        for fn in ('preview_print_template_version', 'rollback_print_template_version'):
            source, _ = _function_body(SERVICE_PATH, fn)
            self.assertIn('_check_version_scope(doc,', source)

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



if __name__ == '__main__':
    unittest.main()
