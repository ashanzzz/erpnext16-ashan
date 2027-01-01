# -*- coding: utf-8 -*-
"""Backend integration tests for Reimbursement Request combined print with Tax Invoice PDFs."""

from __future__ import annotations

import base64
import io
from pathlib import Path
import uuid

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import nowdate
from PIL import Image
from pypdf import PdfReader, PdfWriter


def _make_blank_pdf_bytes(num_pages: int = 1, width: float = 595.3, height: float = 396.9) -> bytes:
    """Create a valid in-memory PDF with the requested page count."""
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=width, height=height)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_sample_png_b64(num_pages: int = 1) -> list[str]:
    """Create minimal valid PNG data URLs representing browser-rendered voucher sheets."""
    out: list[str] = []
    for idx in range(num_pages):
        color = (255, 255, 255) if idx % 2 == 0 else (248, 250, 252)
        img = Image.new("RGB", (1120, 760), color=color)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        out.append("data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii"))
    return out


def _pick_company() -> str:
    """Pick an existing Company for test setup."""
    preferred = "天津祺富机械加工有限公司"
    if frappe.db.exists("Company", preferred):
        return preferred
    company = frappe.db.get_value("Company", {}, "name", order_by="name asc")
    if not company:
        raise RuntimeError("测试环境缺少 Company 基础数据")
    return company


def _pick_test_item() -> tuple[str, str]:
    """Pick an existing enabled non-stock item suitable for expense reimbursements."""
    if frappe.db.exists("Item", "员工餐费"):
        item_name = frappe.db.get_value("Item", "员工餐费", "item_name") or "员工餐费"
        return "员工餐费", item_name
    row = frappe.db.get_value(
        "Item",
        {"disabled": 0, "is_stock_item": 0},
        ["name", "item_name"],
        as_dict=True,
        order_by="name asc",
    )
    if row:
        return row["name"], row.get("item_name") or row["name"]
    any_row = frappe.db.get_value(
        "Item",
        {"disabled": 0},
        ["name", "item_name"],
        as_dict=True,
        order_by="name asc",
    )
    if not any_row:
        raise RuntimeError("测试环境缺少 Item 基础数据")
    return any_row["name"], any_row.get("item_name") or any_row["name"]


def _create_tax_invoice_with_pdf(
    company: str,
    inv_no: str,
    *,
    num_pages: int = 1,
    seller_name: str = "测试销方科技有限公司",
    pdf_removed: int = 0,
    business_status: str = "待录入",
    write_file_to_disk: bool = True,
    override_pdf_url: str | None = None,
    created_files: list[Path] | None = None,
) -> str:
    """Create a test Tax Invoice document and optional private PDF file on disk."""
    pdf_url = override_pdf_url or f"/private/files/_test_rr_print_{inv_no}.pdf"
    if write_file_to_disk and override_pdf_url is None:
        private_dir = Path(frappe.get_site_path("private", "files"))
        private_dir.mkdir(parents=True, exist_ok=True)
        dest = private_dir / f"_test_rr_print_{inv_no}.pdf"
        dest.write_bytes(_make_blank_pdf_bytes(num_pages=num_pages))
        if created_files is not None:
            created_files.append(dest)

    ti = frappe.new_doc("Tax Invoice")
    ti.invoice_no = inv_no
    ti.issue_date = nowdate()
    ti.invoice_type = "普通发票"
    ti.company = company
    ti.seller_name = seller_name
    ti.seller_tax_id = "91120116MA0000001X"
    ti.buyer_name = company
    ti.buyer_tax_id = "91120116MA0000002Y"
    ti.amount_without_tax = 100.0
    ti.tax_amount = 0.0
    ti.invoice_grand_total = 100.0
    ti.payable_total = 100.0
    ti.parse_status = "已解析"
    ti.business_status = business_status
    ti.match_status = "未匹配"
    ti.invoice_pdf = pdf_url
    ti.pdf_removed = pdf_removed
    ti.append("items", {
        "line_type": "普通",
        "item_name": "测试通行费",
        "amount": 100.0,
        "line_total": 100.0,
    })
    ti.insert()
    return ti.name


def run_print_with_invoices_tests() -> dict:
    """Execute end-to-end tests for all-or-nothing combined reimbursement & Tax Invoice PDF printing."""
    from ashan_cn_procurement.services.reimbursement_picker_service import (
        _build_merged_voucher_and_invoice_pdf,
        _inspect_reimbursement_invoice_pdf_bundle,
        create_manual_multi_invoice_reimbursement,
        get_reimbursement_detail_for_edit,
        record_reimbursement_print,
    )

    frappe.set_user("Administrator")
    company = _pick_company()
    item_code, item_name = _pick_test_item()
    uid = uuid.uuid4().hex[:8].upper()

    prev_in_test = bool(getattr(frappe.flags, "in_test", False))
    prev_attr_in_test = bool(getattr(frappe, "in_test", False))
    frappe.flags.in_test = True
    frappe.in_test = True

    sp_name = f"test_rr_print_with_inv_{uid}"
    frappe.db.savepoint(sp_name)
    created_files: list[Path] = []
    temp_users: list[str] = []

    try:
        # ------------------------------------------------------------------
        # Case 1: Draft RR with 2 valid Tax Invoice PDFs (1 page + 2 pages)
        # ------------------------------------------------------------------
        inv1 = f"TP{uid}01"
        inv2 = f"TP{uid}02"
        _create_tax_invoice_with_pdf(company, inv1, num_pages=1, seller_name="销方一", created_files=created_files)
        _create_tax_invoice_with_pdf(company, inv2, num_pages=2, seller_name="销方二", created_files=created_files)

        r_draft = create_manual_multi_invoice_reimbursement(
            company=company,
            posting_date=nowdate(),
            title=f"测试连同发票打印-草稿全齐-{uid}",
            expense_mode="现金",
            auto_receive_stock=0,
            is_draft=1,
            invoices=frappe.as_json([
                {
                    "invoice_type": "普通发票",
                    "supplier": "其他供应商",
                    "invoice_no": inv1,
                    "items": [{"item_code": item_code, "item_name": item_name, "qty": 1, "rate": 100, "amount": 100, "line_total": 100}],
                },
                {
                    "invoice_type": "普通发票",
                    "supplier": "其他供应商",
                    "invoice_no": inv2,
                    "items": [{"item_code": item_code, "item_name": item_name, "qty": 1, "rate": 100, "amount": 100, "line_total": 100}],
                },
            ]),
        )
        rr_draft = r_draft["rr_name"]
        detail_draft = get_reimbursement_detail_for_edit(rr_draft)
        bundle_draft = detail_draft.get("invoice_print_bundle") or {}
        assert bundle_draft.get("has_real_invoices") is True, bundle_draft
        assert bundle_draft.get("real_invoice_count") == 2, bundle_draft
        assert bundle_draft.get("ready_invoice_count") == 2, bundle_draft
        assert bundle_draft.get("missing_invoice_count") == 0, bundle_draft
        assert bundle_draft.get("can_print_with_invoices") is True, bundle_draft
        assert all(i.get("has_pdf") is True and i.get("pdf_status") == "ready" for i in detail_draft.get("invoices") or [])

        res_draft = record_reimbursement_print(
            rr_name=rr_draft,
            include_invoices=1,
            voucher_pages_b64=_make_sample_png_b64(num_pages=1),
        )
        assert res_draft.get("success") is True, res_draft
        assert res_draft.get("counted") is False, res_draft
        assert int(res_draft.get("print_count") or 0) == 0, res_draft
        assert res_draft.get("invoice_pdf_count") == 2, res_draft
        assert res_draft.get("merged_page_count") == 4, res_draft
        pdf_bytes = base64.b64decode(res_draft["merged_pdf_b64"])
        assert pdf_bytes.startswith(b"%PDF-"), "Merged output must be a valid PDF"
        reader = PdfReader(io.BytesIO(pdf_bytes))
        assert len(reader.pages) == 4, f"Expected 4 pages (1 voucher + 1 + 2 invoices), got {len(reader.pages)}"

        # ------------------------------------------------------------------
        # Case 2: Submitted RR -> increments print_count + writes Access Log & Comment
        # ------------------------------------------------------------------
        inv3 = f"TP{uid}03"
        _create_tax_invoice_with_pdf(company, inv3, num_pages=1, seller_name="销方三", created_files=created_files)
        r_sub = create_manual_multi_invoice_reimbursement(
            company=company,
            posting_date=nowdate(),
            title=f"测试连同发票打印-正式单-{uid}",
            expense_mode="现金",
            auto_receive_stock=0,
            is_draft=0,
            invoices=frappe.as_json([
                {
                    "invoice_type": "普通发票",
                    "supplier": "其他供应商",
                    "invoice_no": inv3,
                    "items": [{"item_code": item_code, "item_name": item_name, "qty": 1, "rate": 100, "amount": 100, "line_total": 100}],
                },
            ]),
        )
        rr_sub = r_sub["rr_name"]
        try:
            record_reimbursement_print(rr_name=rr_sub, include_invoices=1,
                                       voucher_pages_b64=_make_sample_png_b64(num_pages=2))
        except frappe.ValidationError as exc:
            assert "页数" in str(exc)
        else:
            raise AssertionError("Unexpected second voucher page was accepted")
        assert int(frappe.db.get_value("Reimbursement Request", rr_sub, "print_count") or 0) == 0
        res_sub = record_reimbursement_print(
            rr_name=rr_sub,
            include_invoices=1,
            voucher_pages_b64=_make_sample_png_b64(num_pages=1),
        )
        assert res_sub.get("counted") is True, res_sub
        assert int(res_sub.get("print_count") or 0) == 1, res_sub
        assert res_sub.get("merged_page_count") == 2, res_sub
        assert int(frappe.db.get_value("Reimbursement Request", rr_sub, "print_count") or 0) == 1
        assert frappe.db.exists(
            "Access Log",
            {"export_from": "Reimbursement Request", "reference_document": rr_sub, "method": "PrintWithInvoices"},
        ), "Expected Access Log with method=PrintWithInvoices"

        # ------------------------------------------------------------------
        # Case 3: Missing 1 invoice Tax Invoice -> strict block + NO print_count change
        # ------------------------------------------------------------------
        inv_ready3 = f"TP{uid}04"
        inv_missing = f"TP{uid}M1"
        _create_tax_invoice_with_pdf(company, inv_ready3, num_pages=1, seller_name="销方四", created_files=created_files)
        r_partial_missing = create_manual_multi_invoice_reimbursement(
            company=company,
            posting_date=nowdate(),
            title=f"测试缺一禁止打印-{uid}",
            expense_mode="现金",
            auto_receive_stock=0,
            is_draft=0,
            invoices=frappe.as_json([
                {
                    "invoice_type": "普通发票",
                    "supplier": "其他供应商",
                    "invoice_no": inv_ready3,
                    "items": [{"item_code": item_code, "item_name": item_name, "qty": 1, "rate": 100, "amount": 100, "line_total": 100}],
                },
                {
                    "invoice_type": "普通发票",
                    "supplier": "其他供应商",
                    "invoice_no": inv_missing,
                    "items": [{"item_code": item_code, "item_name": item_name, "qty": 1, "rate": 100, "amount": 100, "line_total": 100}],
                },
            ]),
        )
        rr_missing = r_partial_missing["rr_name"]
        detail_missing = get_reimbursement_detail_for_edit(rr_missing)
        b_missing = detail_missing.get("invoice_print_bundle") or {}
        assert b_missing.get("has_real_invoices") is True, b_missing
        assert b_missing.get("ready_invoice_count") == 1, b_missing
        assert b_missing.get("missing_invoice_count") == 1, b_missing
        assert b_missing.get("can_print_with_invoices") is False, b_missing

        blocked_missing = False
        try:
            record_reimbursement_print(
                rr_name=rr_missing,
                include_invoices=1,
                voucher_pages_b64=_make_sample_png_b64(num_pages=1),
            )
        except frappe.ValidationError:
            blocked_missing = True
        assert blocked_missing, "Expected ValidationError when one Tax Invoice PDF is missing"
        assert int(frappe.db.get_value("Reimbursement Request", rr_missing, "print_count") or 0) == 0

        # ------------------------------------------------------------------
        # Case 4a: pdf_removed=1 -> blocked without incrementing print_count
        # Case 4b: missing disk file -> blocked without incrementing print_count
        # ------------------------------------------------------------------
        inv_removed = f"TP{uid}R1"
        _create_tax_invoice_with_pdf(
            company,
            inv_removed,
            num_pages=1,
            pdf_removed=1,
            created_files=created_files,
        )
        r_removed = create_manual_multi_invoice_reimbursement(
            company=company,
            posting_date=nowdate(),
            title=f"测试附件已清理拦截-{uid}",
            expense_mode="现金",
            auto_receive_stock=0,
            is_draft=0,
            invoices=frappe.as_json([
                {
                    "invoice_type": "普通发票",
                    "supplier": "其他供应商",
                    "invoice_no": inv_removed,
                    "items": [{"item_code": item_code, "item_name": item_name, "qty": 1, "rate": 100, "amount": 100, "line_total": 100}],
                },
            ]),
        )
        rr_removed = r_removed["rr_name"]
        b_removed = get_reimbursement_detail_for_edit(rr_removed).get("invoice_print_bundle") or {}
        assert b_removed.get("can_print_with_invoices") is False, b_removed
        assert "清理" in (b_removed.get("missing_invoices") or [{}])[0].get("reason", ""), b_removed

        blocked_removed = False
        try:
            record_reimbursement_print(
                rr_name=rr_removed,
                include_invoices=1,
                voucher_pages_b64=_make_sample_png_b64(num_pages=1),
            )
        except frappe.ValidationError:
            blocked_removed = True
        assert blocked_removed, "Expected ValidationError when pdf_removed=1"
        assert int(frappe.db.get_value("Reimbursement Request", rr_removed, "print_count") or 0) == 0

        inv_ghost_file = f"TP{uid}G1"
        _create_tax_invoice_with_pdf(
            company,
            inv_ghost_file,
            write_file_to_disk=False,
            override_pdf_url=f"/private/files/_nonexistent_{uid}.pdf",
        )
        r_ghost = create_manual_multi_invoice_reimbursement(
            company=company,
            posting_date=nowdate(),
            title=f"测试磁盘缺文件拦截-{uid}",
            expense_mode="现金",
            auto_receive_stock=0,
            is_draft=0,
            invoices=frappe.as_json([
                {
                    "invoice_type": "普通发票",
                    "supplier": "其他供应商",
                    "invoice_no": inv_ghost_file,
                    "items": [{"item_code": item_code, "item_name": item_name, "qty": 1, "rate": 100, "amount": 100, "line_total": 100}],
                },
            ]),
        )
        rr_ghost = r_ghost["rr_name"]
        b_ghost = get_reimbursement_detail_for_edit(rr_ghost).get("invoice_print_bundle") or {}
        assert b_ghost.get("can_print_with_invoices") is False, b_ghost
        blocked_ghost = False
        try:
            record_reimbursement_print(
                rr_name=rr_ghost,
                include_invoices=1,
                voucher_pages_b64=_make_sample_png_b64(num_pages=1),
            )
        except frappe.ValidationError:
            blocked_ghost = True
        assert blocked_ghost, "Expected ValidationError when Tax Invoice PDF is absent on disk"
        assert int(frappe.db.get_value("Reimbursement Request", rr_ghost, "print_count") or 0) == 0

        # ------------------------------------------------------------------
        # Case 5: Pure 无发票 RR -> has_real_invoices=False & blocked
        # ------------------------------------------------------------------
        r_no_inv = create_manual_multi_invoice_reimbursement(
            company=company,
            posting_date=nowdate(),
            title=f"测试纯无发票拦截-{uid}",
            expense_mode="现金",
            auto_receive_stock=0,
            is_draft=0,
            invoices=frappe.as_json([
                {
                    "invoice_type": "无发票",
                    "supplier": "无票供应商",
                    "invoice_no": "0",
                    "items": [{"item_code": item_code, "item_name": item_name, "qty": 1, "rate": 80, "amount": 80, "line_total": 80}],
                },
            ]),
        )
        rr_no_inv = r_no_inv["rr_name"]
        b_no_inv = get_reimbursement_detail_for_edit(rr_no_inv).get("invoice_print_bundle") or {}
        assert b_no_inv.get("has_real_invoices") is False, b_no_inv
        assert b_no_inv.get("no_invoice_count") == 1, b_no_inv
        assert b_no_inv.get("can_print_with_invoices") is False, b_no_inv

        blocked_no_inv = False
        try:
            record_reimbursement_print(
                rr_name=rr_no_inv,
                include_invoices=1,
                voucher_pages_b64=_make_sample_png_b64(num_pages=1),
            )
        except frappe.ValidationError:
            blocked_no_inv = True
        assert blocked_no_inv, "Expected ValidationError for pure 无发票 RR"
        assert int(frappe.db.get_value("Reimbursement Request", rr_no_inv, "print_count") or 0) == 0

        # ------------------------------------------------------------------
        # Case 6: Legacy mixed 无发票 + 1 ready Tax Invoice bundle inspection
        # ------------------------------------------------------------------
        inv_mixed = f"TP{uid}M2"
        _create_tax_invoice_with_pdf(company, inv_mixed, num_pages=2, seller_name="销方混合", created_files=created_files)
        rr_sub_doc = frappe.get_doc("Reimbursement Request", rr_sub)
        mixed_cards = [
            {"invoice_no": "0", "invoice_type": "无发票", "supplier": "无票供应商"},
            {"invoice_no": inv_mixed, "invoice_type": "普通发票", "supplier": "其他供应商"},
        ]
        b_mixed, mixed_pdfs = _inspect_reimbursement_invoice_pdf_bundle(rr_sub_doc, mixed_cards)
        assert b_mixed.get("has_real_invoices") is True, b_mixed
        assert b_mixed.get("real_invoice_count") == 1, b_mixed
        assert b_mixed.get("no_invoice_count") == 1, b_mixed
        assert b_mixed.get("ready_invoice_count") == 1, b_mixed
        assert b_mixed.get("missing_invoice_count") == 0, b_mixed
        assert b_mixed.get("can_print_with_invoices") is True, b_mixed
        assert mixed_cards[0].get("is_no_invoice") is True, mixed_cards[0]
        assert mixed_cards[1].get("has_pdf") is True, mixed_cards[1]
        assert len(mixed_pdfs) == 1, mixed_pdfs

        png_raw_mixed = base64.b64decode(_make_sample_png_b64(num_pages=1)[0].split(",", 1)[1])
        merged_mixed_bytes, merged_mixed_pages = _build_merged_voucher_and_invoice_pdf([png_raw_mixed], mixed_pdfs)
        assert merged_mixed_pages == 3, f"Expected 1 voucher + 2 invoice pages = 3, got {merged_mixed_pages}"
        assert len(PdfReader(io.BytesIO(merged_mixed_bytes)).pages) == 3

        # ------------------------------------------------------------------
        # Case 7: Duplicate Tax Invoice references deduplicated cleanly
        # ------------------------------------------------------------------
        dup_cards = [
            {"invoice_no": inv2, "invoice_type": "普通发票", "supplier": "销方二-卡片1", "tax_invoice_no": inv2},
            {"invoice_no": inv2, "invoice_type": "普通发票", "supplier": "销方二-卡片2", "tax_invoice_no": inv2},
        ]
        dup_bundle, dup_pdfs = _inspect_reimbursement_invoice_pdf_bundle(rr_sub_doc, dup_cards)
        assert dup_bundle.get("real_invoice_count") == 2, dup_bundle
        assert dup_bundle.get("ready_invoice_count") == 2, dup_bundle
        assert dup_bundle.get("can_print_with_invoices") is True, dup_bundle
        assert len(dup_pdfs) == 1, f"Duplicate Tax Invoice PDF should be deduplicated to 1, got {len(dup_pdfs)}"

        png_raw = base64.b64decode(_make_sample_png_b64(num_pages=1)[0].split(",", 1)[1])
        merged_dup_bytes, merged_dup_pages = _build_merged_voucher_and_invoice_pdf([png_raw], dup_pdfs)
        assert merged_dup_pages == 3, f"Expected 1 voucher + 2 deduplicated invoice pages = 3, got {merged_dup_pages}"
        assert len(PdfReader(io.BytesIO(merged_dup_bytes)).pages) == 3

        # ------------------------------------------------------------------
        # Case 8: User without Tax Invoice read permission -> PermissionError
        # ------------------------------------------------------------------
        test_user_email = f"test_rr_no_ti_{uid.lower()}@example.com"
        temp_user = frappe.get_doc({
            "doctype": "User",
            "email": test_user_email,
            "first_name": "测试无税票权限",
            "enabled": 1,
            "user_type": "System User",
            "send_welcome_email": 0,
            "roles": [{"role": "Accounts User"}],
        })
        temp_user.insert()
        temp_users.append(test_user_email)
        frappe.get_doc({
            "doctype": "User Permission",
            "user": test_user_email,
            "allow": "Company",
            "for_value": company,
        }).insert()
        frappe.clear_cache(user=test_user_email)

        frappe.set_user(test_user_email)
        assert not frappe.has_permission("Tax Invoice", "read"), "Test user must lack Tax Invoice read permission"
        detail_perm = get_reimbursement_detail_for_edit(rr_sub)
        b_perm = detail_perm.get("invoice_print_bundle") or {}
        assert b_perm.get("permission_denied") is True, b_perm
        assert b_perm.get("can_print_with_invoices") is False, b_perm

        perm_blocked = False
        try:
            record_reimbursement_print(
                rr_name=rr_sub,
                include_invoices=1,
                voucher_pages_b64=_make_sample_png_b64(num_pages=1),
            )
        except frappe.PermissionError:
            perm_blocked = True
        assert perm_blocked, "Expected PermissionError when user lacks Tax Invoice read permission"

        perm_blocked_only = False
        try:
            record_reimbursement_print(
                rr_name=rr_sub,
                invoices_only=1,
            )
        except frappe.PermissionError:
            perm_blocked_only = True
        assert perm_blocked_only, "Expected PermissionError for invoices_only when user lacks Tax Invoice read permission"
        frappe.set_user("Administrator")
        assert int(frappe.db.get_value("Reimbursement Request", rr_sub, "print_count") or 0) == 1

        # ------------------------------------------------------------------
        # Case 9: invoices_only=1 (单独打印整算内发票集合，不计入整算单打印次数)
        # ------------------------------------------------------------------
        res_only_draft = record_reimbursement_print(rr_name=rr_draft, invoices_only=1)
        assert res_only_draft.get("success") is True, res_only_draft
        assert res_only_draft.get("invoices_only") is True, res_only_draft
        assert res_only_draft.get("include_invoices") is False, res_only_draft
        assert res_only_draft.get("counted") is False, res_only_draft
        assert int(res_only_draft.get("print_count") or 0) == 0, res_only_draft
        assert res_only_draft.get("invoice_pdf_count") == 2, res_only_draft
        assert res_only_draft.get("merged_page_count") == 3, res_only_draft
        only_draft_bytes = base64.b64decode(res_only_draft["merged_pdf_b64"])
        assert only_draft_bytes.startswith(b"%PDF-")
        assert len(PdfReader(io.BytesIO(only_draft_bytes)).pages) == 3

        res_only_sub = record_reimbursement_print(rr_name=rr_sub, invoices_only=1)
        assert res_only_sub.get("invoices_only") is True, res_only_sub
        assert res_only_sub.get("counted") is False, "invoices_only must NOT increment voucher print_count"
        assert int(res_only_sub.get("print_count") or 0) == 1, res_only_sub
        assert int(frappe.db.get_value("Reimbursement Request", rr_sub, "print_count") or 0) == 1
        assert res_only_sub.get("invoice_pdf_count") == 1, res_only_sub
        assert res_only_sub.get("merged_page_count") == 1, res_only_sub
        only_sub_bytes = base64.b64decode(res_only_sub["merged_pdf_b64"])
        assert len(PdfReader(io.BytesIO(only_sub_bytes)).pages) == 1
        assert frappe.db.exists(
            "Access Log",
            {"export_from": "Reimbursement Request", "reference_document": rr_sub, "method": "PrintInvoicesOnly"},
        ), "Expected Access Log with method=PrintInvoicesOnly"

        for blocked_rr in (rr_missing, rr_removed, rr_ghost, rr_no_inv):
            was_blocked = False
            try:
                record_reimbursement_print(rr_name=blocked_rr, invoices_only=1)
            except frappe.ValidationError:
                was_blocked = True
            assert was_blocked, f"Expected invoices_only ValidationError on {blocked_rr}"

        return {"passed": True, "tested_cases": 13}
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point=sp_name)
        frappe.flags.in_test = prev_in_test
        frappe.in_test = prev_attr_in_test
        for u in temp_users:
            try:
                frappe.clear_cache(user=u)
            except Exception:
                pass
        for path in created_files:
            try:
                if path.exists():
                    path.unlink()
            except OSError:
                pass

    def test_merged_invoice_image_page_dimensions_match_orientation(self):
        """Image invoice pages in combined output must match portrait/landscape orientation."""
        service = APP_ROOT / "services" / "reimbursement_picker_service.py"
        tree = ast.parse(service.read_text(encoding="utf-8-sig"), filename=str(service))
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_build_merged_voucher_and_invoice_pdf")
        assignments = [node for node in ast.walk(function) if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "image_page_w_mm" for t in node.targets)]
        self.assertEqual(len(assignments), 1)
        conditional = [node for node in ast.walk(function) if isinstance(node, ast.If) and isinstance(node.test, ast.Compare) and isinstance(node.test.left, ast.Name) and node.test.left.id == "orientation"]
        self.assertTrue(conditional, "Raster invoice pages must orient from the selected template rather than their source aspect ratio")


    def test_voucher_print_requires_print_permission_even_when_tax_invoice_access_is_available(self):
        """A user may not use the invoice-bundle print endpoint without parent-document print access."""
        service = APP_ROOT / "services" / "reimbursement_picker_service.py"
        tree = ast.parse(service.read_text(encoding="utf-8-sig"), filename=str(service))
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "record_reimbursement_print")
        names = {node.func.attr for node in ast.walk(function) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
        self.assertIn("has_permission", names)
        source = ast.get_source_segment(service.read_text(encoding="utf-8-sig"), function) or ""
        self.assertIn('frappe.has_permission("Reimbursement Request", "print", rr)', source)
        self.assertIn('frappe.has_permission("Reimbursement Request", "read", rr)', source)



class TestReimbursementPrintWithInvoices(FrappeTestCase):
    """FrappeTestCase wrapper for combined reimbursement + Tax Invoice PDF printing."""

    def test_custom_voucher_pages_and_original_invoice_dimensions(self):
        from tempfile import TemporaryDirectory
        from ashan_cn_procurement.services.reimbursement_picker_service import _build_merged_voucher_and_invoice_pdf

        with TemporaryDirectory() as folder:
            original = Path(folder) / "invoice.pdf"
            original.write_bytes(_make_blank_pdf_bytes(num_pages=2))
            raw = base64.b64decode(_make_sample_png_b64()[0].split(",", 1)[1])
            args = dict(paper_size="Custom", paper_width_mm=238.5, paper_height_mm=172.0,
                        margins_mm={"left": 5.0, "right": 12.0}, expected_pages=1)
            sources = [{"pdf_path": original}]
            with self.assertRaises(frappe.ValidationError):
                _build_merged_voucher_and_invoice_pdf([raw, raw], sources, **args)
            with self.assertRaises(frappe.ValidationError):
                _build_merged_voucher_and_invoice_pdf([raw], sources, **dict(args, expected_pages=2))
            data, count = _build_merged_voucher_and_invoice_pdf([raw], sources, **args)
            pdf = PdfReader(io.BytesIO(data))
            self.assertEqual((count, len(pdf.pages)), (3, 3))
            for axis, expected in (("width", 238.5), ("height", 172.0)):
                self.assertAlmostEqual(float(getattr(pdf.pages[0].mediabox, axis)) * 25.4 / 72, expected, delta=0.1)
            for page in pdf.pages[1:]:
                self.assertAlmostEqual(float(page.mediabox.width), 595.3, places=1)
                self.assertAlmostEqual(float(page.mediabox.height), 396.9, places=1)

    def test_print_with_invoices_bundle_and_guards(self):
        result = run_print_with_invoices_tests()
        self.assertTrue(result["passed"])
