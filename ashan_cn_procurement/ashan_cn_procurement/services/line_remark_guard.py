# -*- coding: utf-8 -*-
"""Line remark guard and MR-originated remark immutability enforcement."""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _

REMARK_FIELD = "custom_line_remark"
FALLBACK_CHAIN = ("description", "item_name")


def _get_val(obj: Any, fieldname: str) -> str:
    """Safely extract and strip a field value from a dict or Frappe Document."""
    if obj is None:
        return ""
    val = obj.get(fieldname) if isinstance(obj, dict) else getattr(obj, fieldname, None)
    return (str(val) if val is not None else "").strip()


def _set_val(obj: Any, fieldname: str, value: Any) -> None:
    """Set a field value on a dict or Frappe Document."""
    if isinstance(obj, dict):
        obj[fieldname] = value
    elif hasattr(obj, "set"):
        obj.set(fieldname, value)
    else:
        setattr(obj, fieldname, value)


def _doc_remark(doc: Any) -> str:
    """Return document-level remark fallback for non-MR-originated lines."""
    for fieldname in ("remarks", "custom_备注", "custom_明细摘要"):
        value = _get_val(doc, fieldname)
        if value:
            return value
    return ""


def _get_cached_row(
    doctype: str,
    name: str,
    fields: tuple[str, ...],
    cache: dict[tuple[str, str], dict[str, Any]],
) -> dict[str, Any]:
    """Fetch and cache a minimal DB row dict to avoid repeated queries across lines."""
    key = (doctype, name)
    if key in cache:
        return cache[key]
    if not name or not frappe.db.exists(doctype, name):
        cache[key] = {}
        return cache[key]
    row = frappe.db.get_value(doctype, name, list(fields), as_dict=True) or {}
    cache[key] = dict(row)
    return cache[key]


def resolve_mr_origin_remark(
    row: Any,
    cache: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> tuple[str | None, str | None, str]:
    """Trace whether a child row originates from a Material Request Item and return (mr, mri, remark)."""
    if row is None:
        return None, None, ""
    if cache is None:
        cache = {}

    mr_name = _get_val(row, "material_request") or None
    mri_name = _get_val(row, "material_request_item") or None
    po_item = _get_val(row, "purchase_order_item") or _get_val(row, "po_detail") or None
    pr_item = _get_val(row, "pr_detail") or _get_val(row, "purchase_receipt_item") or None
    pi_item = _get_val(row, "source_pi_item") or _get_val(row, "purchase_invoice_item") or None

    if not mri_name and pi_item:
        pi_row = _get_cached_row(
            "Purchase Invoice Item",
            pi_item,
            ("material_request", "material_request_item", "pr_detail", "po_detail"),
            cache,
        )
        mr_name = mr_name or (pi_row.get("material_request") or None)
        mri_name = mri_name or (pi_row.get("material_request_item") or None)
        pr_item = pr_item or (pi_row.get("pr_detail") or None)
        po_item = po_item or (pi_row.get("po_detail") or None)

    if not mri_name and pr_item:
        pr_row = _get_cached_row(
            "Purchase Receipt Item",
            pr_item,
            ("material_request", "material_request_item", "purchase_order_item"),
            cache,
        )
        mr_name = mr_name or (pr_row.get("material_request") or None)
        mri_name = mri_name or (pr_row.get("material_request_item") or None)
        po_item = po_item or (pr_row.get("purchase_order_item") or None)

    if not mri_name and po_item:
        po_row = _get_cached_row(
            "Purchase Order Item",
            po_item,
            ("material_request", "material_request_item"),
            cache,
        )
        mr_name = mr_name or (po_row.get("material_request") or None)
        mri_name = mri_name or (po_row.get("material_request_item") or None)

    if not mri_name:
        return None, None, ""

    mri_row = _get_cached_row(
        "Material Request Item",
        mri_name,
        ("parent", "custom_line_remark", "description"),
        cache,
    )
    if not mri_row:
        return mr_name, mri_name, ""

    mr_name = mri_row.get("parent") or mr_name
    expected_remark = (mri_row.get(REMARK_FIELD) or mri_row.get("description") or "").strip()
    return mr_name, mri_name, expected_remark


def assert_mr_origin_remark_unchanged(
    row: Any,
    incoming_remark: str | None = None,
    cache: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> tuple[str | None, str | None, str]:
    """Ensure MR-originated row remarks cannot be modified or cleared."""
    mr_name, mri_name, expected_remark = resolve_mr_origin_remark(row, cache=cache)
    if not mri_name or not expected_remark:
        return mr_name, mri_name, expected_remark

    # Backfill missing MR link fields on PO/PR/PI rows when resolved via PO/PR chain.
    if isinstance(row, dict):
        if mr_name and not _get_val(row, "material_request"):
            row["material_request"] = mr_name
        if not _get_val(row, "material_request_item"):
            row["material_request_item"] = mri_name
    else:
        row_meta = frappe.get_meta(row.doctype) if getattr(row, "doctype", None) else None
        if row_meta:
            if mr_name and row_meta.has_field("material_request") and not _get_val(row, "material_request"):
                _set_val(row, "material_request", mr_name)
            if row_meta.has_field("material_request_item") and not _get_val(row, "material_request_item"):
                _set_val(row, "material_request_item", mri_name)

    candidate = (
        incoming_remark.strip()
        if incoming_remark is not None
        else _get_val(row, REMARK_FIELD)
    )
    if candidate != expected_remark:
        item_label = _get_val(row, "item_code") or _get_val(row, "item_name") or "-"
        idx = row.get("idx") if isinstance(row, dict) else getattr(row, "idx", None)
        frappe.throw(
            _("第 {0} 行【{1}】源自购买申请 {2}，备注已锁定为「{3}」，禁止修改或清空！").format(
                idx or "?", item_label, mr_name or mri_name, expected_remark
            ),
            title=_("来源备注不可修改"),
        )
    return mr_name, mri_name, expected_remark


def _get_target_rows(doc: Any) -> list[Any]:
    """Return child rows for both standard items tables and Reimbursement Request invoice_items."""
    if doc.doctype == "Reimbursement Request":
        return list(doc.get("invoice_items") or [])
    return list(doc.get("items") or [])


def resolve_source_pi_remark(
    row: Any,
    cache: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> tuple[str | None, str | None, str]:
    """Resolve locked remark from linked Purchase Invoice Item (including upstream MR remark)."""
    if row is None:
        return None, None, ""
    if cache is None:
        cache = {}

    source_pi = _get_val(row, "source_pi") or None
    source_pi_item = _get_val(row, "source_pi_item") or _get_val(row, "purchase_invoice_item") or None
    if not source_pi and not source_pi_item:
        return None, None, ""

    mr_name, mri_name, expected_mr_remark = resolve_mr_origin_remark(row, cache=cache)
    if source_pi_item:
        pi_row = _get_cached_row(
            "Purchase Invoice Item",
            source_pi_item,
            ("parent", REMARK_FIELD, "material_request", "material_request_item"),
            cache,
        )
        source_pi = source_pi or (pi_row.get("parent") or None)
        expected_pi_remark = (pi_row.get(REMARK_FIELD) or "").strip()
        expected = expected_mr_remark or expected_pi_remark
        if mr_name and not _get_val(row, "material_request") and hasattr(row, "doctype"):
            row_meta = frappe.get_meta(row.doctype)
            if row_meta.has_field("material_request"):
                _set_val(row, "material_request", mr_name)
        return source_pi, source_pi_item, expected

    # Fallback when only source_pi is specified on the row: match unambiguously if possible.
    item_name = _get_val(row, "item_name")
    pi_items = frappe.get_all(
        "Purchase Invoice Item",
        filters={"parent": source_pi},
        fields=["name", "item_name", REMARK_FIELD],
        order_by="idx asc",
    ) or []
    matched = [
        p_it for p_it in pi_items
        if (not item_name or (p_it.get("item_name") or "").strip() == item_name)
    ]
    if len(matched) == 1:
        pi_row = matched[0]
        return source_pi, pi_row.get("name"), (pi_row.get(REMARK_FIELD) or "").strip()
    if len(pi_items) == 1:
        pi_row = pi_items[0]
        return source_pi, pi_row.get("name"), (pi_row.get(REMARK_FIELD) or "").strip()
    distinct_remarks = {(p_it.get(REMARK_FIELD) or "").strip() for p_it in matched if (p_it.get(REMARK_FIELD) or "").strip()}
    if len(distinct_remarks) == 1:
        return source_pi, None, next(iter(distinct_remarks))
    return source_pi, None, expected_mr_remark or ""


def assert_source_pi_remark_unchanged(
    row: Any,
    incoming_remark: str | None = None,
    cache: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> tuple[str | None, str | None, str]:
    """Ensure Reimbursement Request rows linked to a Purchase Invoice cannot alter its line remark."""
    source_pi, source_pi_item, expected_remark = resolve_source_pi_remark(row, cache=cache)
    if not source_pi and not source_pi_item:
        return None, None, ""

    if isinstance(row, dict):
        if source_pi and not _get_val(row, "source_pi"):
            row["source_pi"] = source_pi
        if source_pi_item and not _get_val(row, "source_pi_item"):
            row["source_pi_item"] = source_pi_item
    elif getattr(row, "doctype", None):
        row_meta = frappe.get_meta(row.doctype)
        if source_pi and row_meta.has_field("source_pi") and not _get_val(row, "source_pi"):
            _set_val(row, "source_pi", source_pi)
        if source_pi_item and row_meta.has_field("source_pi_item") and not _get_val(row, "source_pi_item"):
            _set_val(row, "source_pi_item", source_pi_item)

    if not expected_remark:
        return source_pi, source_pi_item, ""

    candidate = (
        incoming_remark.strip()
        if incoming_remark is not None
        else _get_val(row, REMARK_FIELD)
    )
    if candidate != expected_remark:
        item_label = _get_val(row, "item_code") or _get_val(row, "item_name") or "-"
        idx = row.get("idx") if isinstance(row, dict) else getattr(row, "idx", None)
        frappe.throw(
            _("第 {0} 行【{1}】关联采购发票 {2}，备注已锁定为「{3}」，禁止修改或清空！").format(
                idx or "?", item_label, source_pi or source_pi_item, expected_remark
            ),
            title=_("来源备注不可修改"),
        )
    return source_pi, source_pi_item, expected_remark


def enforce_reimbursement_source_pi_remarks(
    doc: Any,
    cache: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> None:
    """Validate every Reimbursement Request row linked to a Purchase Invoice retains its locked remark."""
    if cache is None:
        cache = {}
    for row in _get_target_rows(doc):
        assert_mr_origin_remark_unchanged(row, cache=cache)
        assert_source_pi_remark_unchanged(row, cache=cache)


def ensure_line_remarks(doc: Any, method: str | None = None) -> None:
    """Enforce non-empty remarks and strict immutability for MR-originated rows."""
    rows = _get_target_rows(doc)
    if not rows:
        return

    meta = frappe.get_meta(doc.doctype)
    if not meta.has_field(REMARK_FIELD):
        child_meta = None
        for row in rows:
            if getattr(row, "doctype", None):
                child_meta = frappe.get_meta(row.doctype)
                break
        if not child_meta or not child_meta.has_field(REMARK_FIELD):
            return

    cache: dict[tuple[str, str], dict[str, Any]] = {}
    doc_level = _doc_remark(doc)
    enforce_mr_lock = doc.doctype != "Material Request"
    if doc.doctype == "Reimbursement Request":
        enforce_reimbursement_source_pi_remarks(doc, cache=cache)

    for row in rows:
        if enforce_mr_lock:
            _mr_name, mri_name, expected_remark = assert_mr_origin_remark_unchanged(row, cache=cache)
            if mri_name and expected_remark:
                continue
            if doc.doctype == "Reimbursement Request":
                source_pi, _pi_item_name, pi_remark = assert_source_pi_remark_unchanged(row, cache=cache)
                if source_pi and pi_remark:
                    continue

        current = _get_val(row, REMARK_FIELD)
        if current:
            continue

        replacement = ""
        for fieldname in FALLBACK_CHAIN:
            candidate = _get_val(row, fieldname)
            if candidate:
                replacement = candidate
                break
        if not replacement:
            replacement = doc_level

        if not replacement:
            frappe.throw(
                _("第 {0} 行【{1}】没有备注，且无法从规格型号/物料名称推断。备注是必填项，请补全后再保存。").format(
                    row.get("idx") or "?", row.get("item_code") or row.get("item_name") or "-"
                ),
                title=_("备注不能为空"),
            )

        _set_val(row, REMARK_FIELD, replacement)
