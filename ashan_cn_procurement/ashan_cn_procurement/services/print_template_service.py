"""Central service layer for Print Template Studio and multi-DocType print rendering."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from ashan_cn_procurement.print_engine.excel_template_renderer import amount_to_chinese_upper
from ashan_cn_procurement.print_engine.schema_renderer import (
    PAPER_SIZE_PRESETS,
    PRINT_DOCTYPE_FIELD_CATALOG,
    PRINT_PAGE_BAND_FIELDS,
    build_blank_doctype_schema,
    get_factory_jizhong_slip_schema,
    get_factory_jizhong_summary_schema,
    get_factory_qifu_slip_schema,
    get_factory_qifu_summary_schema,
    get_factory_reimbursement_schema,
    normalize_schema,
    render_schema_template,
    xlsx_to_schema_json,
)
from ashan_cn_procurement.reimbursement.service import resolve_rr_expense_mode
from ashan_cn_procurement.services.authorization_service import (
    assert_company_access,
    assert_page_access,
    can_payroll_access,
    assert_payroll_access,
    get_allowed_companies,
)

FACTORY_REIM_CODE = "REIMBURSEMENT-CLASSIC"
FACTORY_SCHEMA_BUILDERS = {
    FACTORY_REIM_CODE: get_factory_reimbursement_schema,
    "PAYROLL-JZ-SUMMARY-A4": get_factory_jizhong_summary_schema,
    "PAYROLL-JZ-SLIP-DL": get_factory_jizhong_slip_schema,
    "PAYROLL-QF-SUMMARY-A4": get_factory_qifu_summary_schema,
    "PAYROLL-QF-SLIP-A4": get_factory_qifu_slip_schema,
}
FACTORY_PAYROLL_PRESETS = (
    {
        "code": "PAYROLL-JZ-SUMMARY-A4",
        "title": "吉众月度工资汇总表（A4横版翻页带标题）",
        "doctype": "Payroll Jizhong",
        "company_kw": "吉众",
        "is_default": 1,
        "builder": get_factory_jizhong_summary_schema,
    },
    {
        "code": "PAYROLL-JZ-SLIP-DL",
        "title": "吉众个人工资条（DL信封一页一人版）",
        "doctype": "Payroll Jizhong",
        "company_kw": "吉众",
        "is_default": 0,
        "builder": get_factory_jizhong_slip_schema,
    },
    {
        "code": "PAYROLL-QF-SUMMARY-A4",
        "title": "祺富月度薪资发放汇总表（A4横版翻页带标题）",
        "doctype": "Payroll Qifu",
        "company_kw": "祺富",
        "is_default": 1,
        "builder": get_factory_qifu_summary_schema,
    },
    {
        "code": "PAYROLL-QF-SLIP-A4",
        "title": "祺富员工薪资签领单（A4横版一页一人版）",
        "doctype": "Payroll Qifu",
        "company_kw": "祺富",
        "is_default": 0,
        "builder": get_factory_qifu_slip_schema,
    },
)
MAX_PRINT_TEMPLATE_VERSIONS = 20


def _assert_template_read() -> None:
    if not frappe.has_permission("Ashan Print Template", "read"):
        frappe.throw(_("您没有查看打印模板的权限。"), frappe.PermissionError)


def _assert_studio_access() -> None:
    """Template consumption does not grant access to the management surface."""
    assert_page_access("print-template-studio", "read")


def _active_layout(doc: Any) -> tuple[dict, bool]:
    """Recognize only the unchanged initial factory placeholder, never overwrite stored data."""
    schema = normalize_schema(doc.schema_json)
    if (doc.name == FACTORY_REIM_CODE and doc.target_doctype == "Reimbursement Request"
            and cint(doc.current_version) == 1 and len(schema["cols"]) == len(schema["rows"]) == 6
            and doc.factory_schema_json):
        old = normalize_schema({"version": 1, "orientation": "landscape", "pagination_mode": "fixed_page",
                                "cols": [{"px": 80}] * 6, "rows": [{"pt": 22.0}] * 6})
        if schema == normalize_schema(old) == normalize_schema(doc.factory_schema_json):
            return get_factory_reimbursement_schema(), True
    return schema, False


def _check_version_scope(doc: Any, version: Any) -> None:
    """An older revision can belong to a different company even under the same template ID."""
    if version.company:
        assert_company_access(version.company)
    if ((version.company or "") != (doc.company or "") or version.target_doctype != doc.target_doctype):
        frappe.throw(_("该历史版本与当前模板的公司或单据类型不一致。"), frappe.PermissionError)


def _assert_template_write(action_label: str = "编辑打印模板") -> None:
    _assert_studio_access()
    if not (
        frappe.has_permission("Ashan Print Template", "write")
        or frappe.has_permission("Ashan Print Template", "create")
    ):
        frappe.throw(_("仅系统管理员或财务主管有权{0}。").format(action_label), frappe.PermissionError)


def _assert_template_scope(doc: Any, target_doctype: str | None = None, company: str | None = None) -> None:
    """Validate that a selected template is compatible with the requested document scope."""
    if target_doctype and doc.target_doctype != target_doctype:
        frappe.throw(_("所选打印模板不适用于当前单据类型。"), frappe.PermissionError)

    template_company = (getattr(doc, "company", None) or "").strip()
    document_company = (company or "").strip()
    if template_company:
        assert_company_access(template_company)
        if not document_company or template_company != document_company:
            frappe.throw(_("所选打印模板不适用于当前公司。"), frappe.PermissionError)


def _template_scope_list_kwargs() -> dict[str, Any]:
    """Build explicit list filters so template catalogs respect company access."""
    allowed = get_allowed_companies()
    if allowed is None:
        return {}

    company_names = sorted(allowed) or ["__ASHAN_NO_COMPANY_ACCESS__"]
    return {
        "or_filters": [
            {"company": ["in", company_names]},
            {"company": ["is", "not set"]},
        ]
    }


def _get_user_display_name(user_id: str | None) -> str:
    uid = (user_id or "").strip() or frappe.session.user or "Administrator"
    return (frappe.db.get_value("User", uid, "full_name") or "").strip() or uid


def _compute_version_fingerprint(title: str, company: str, schema: dict[str, Any]) -> str:
    payload = json.dumps(
        {
            "title": (title or "").strip(),
            "company": (company or "").strip(),
            "schema": schema,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _summarize_schema_diff(
    prev_meta: dict[str, Any] | None,
    prev_schema: dict[str, Any] | None,
    next_meta: dict[str, Any],
    next_schema: dict[str, Any],
) -> str:
    """Produce a compact Chinese summary describing layout or metadata changes between revisions."""
    rows_n = next_schema.get("rows") or []
    cols_n = next_schema.get("cols") or []
    paper_n = next_schema.get("paper_size") or "A4"
    if not prev_schema:
        return f"初始创建 ({len(rows_n)}×{len(cols_n)} · {paper_n})"

    parts: list[str] = []
    if prev_meta:
        if (prev_meta.get("template_title") or "") != (next_meta.get("template_title") or ""):
            parts.append("修改名称")
        if (prev_meta.get("company") or "") != (next_meta.get("company") or ""):
            parts.append("变更适用公司")

    paper_p = prev_schema.get("paper_size") or "A4"
    if (
        paper_p != paper_n
        or prev_schema.get("paper_width_mm") != next_schema.get("paper_width_mm")
        or prev_schema.get("paper_height_mm") != next_schema.get("paper_height_mm")
    ):
        parts.append(f"纸张 {paper_p}→{paper_n}")

    ori_p = prev_schema.get("orientation") or "landscape"
    ori_n = next_schema.get("orientation") or "landscape"
    if ori_p != ori_n:
        ori_lbl = {"landscape": "横版", "portrait": "竖版"}
        parts.append(f"方向 {ori_lbl.get(ori_p, ori_p)}→{ori_lbl.get(ori_n, ori_n)}")

    mode_p = prev_schema.get("pagination_mode") or "expand"
    mode_n = next_schema.get("pagination_mode") or "expand"
    if mode_p != mode_n:
        mode_lbl = {"fixed_page": "固定行数", "expand": "顺延扩行", "card_per_page": "每页1人卡片"}
        parts.append(f"分页 {mode_lbl.get(mode_p, mode_p)}→{mode_lbl.get(mode_n, mode_n)}")

    if (prev_schema.get("margins_mm") or {}) != (next_schema.get("margins_mm") or {}):
        parts.append("页边距调整")

    if (prev_schema.get("header") or {}) != (next_schema.get("header") or {}) or (
        prev_schema.get("footer") or {}
    ) != (next_schema.get("footer") or {}):
        parts.append("页眉页脚调整")

    if (prev_schema.get("detail_band") or {}) != (next_schema.get("detail_band") or {}):
        parts.append("明细区范围调整")

    cols_p = prev_schema.get("cols") or []
    if len(cols_p) != len(cols_n):
        parts.append(f"列数 {len(cols_p)}→{len(cols_n)}")
    else:
        changed_cols = sum(1 for a, b in zip(cols_p, cols_n) if a != b)
        if changed_cols:
            parts.append(f"列宽调整({changed_cols}列)")

    rows_p = prev_schema.get("rows") or []
    if len(rows_p) != len(rows_n):
        parts.append(f"行数 {len(rows_p)}→{len(rows_n)}")
    else:
        changed_rows = sum(1 for a, b in zip(rows_p, rows_n) if a != b)
        if changed_rows:
            parts.append(f"行高/重复调整({changed_rows}行)")

    cells_p = {(c.get("r"), c.get("c")): c for c in (prev_schema.get("cells") or [])}
    cells_n = {(c.get("r"), c.get("c")): c for c in (next_schema.get("cells") or [])}
    all_keys = set(cells_p.keys()) | set(cells_n.keys())
    changed_cells = sum(1 for k in all_keys if cells_p.get(k) != cells_n.get(k))
    if changed_cells:
        parts.append(f"单元格改动({changed_cells}格)")

    text = " · ".join(parts) if parts else "格式保存"
    return text[:135]


def _serialize_template_payload(doc: Any, schema: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": doc.name,
        "template_code": doc.template_code,
        "template_title": doc.template_title,
        "target_doctype": doc.target_doctype,
        "company": doc.company or "",
        "is_default": cint(doc.is_default),
        "is_active": cint(doc.is_active),
        "pagination_mode": doc.pagination_mode or schema["pagination_mode"],
        "has_factory_backup": bool((doc.factory_schema_json or "").strip()),
        "current_version": max(1, cint(getattr(doc, "current_version", 1) or 1)),
        "last_change_summary": getattr(doc, "last_change_summary", "") or "",
        "modified": str(doc.modified or ""),
        "modified_by_name": _get_user_display_name(getattr(doc, "modified_by", None)),
        "remarks": doc.remarks or "",
        "schema": schema,
    }


def _assert_expected_modified(doc: Any, expected_modified: str | None) -> None:
    exp = (expected_modified or "").strip()
    if not exp:
        return
    cur = str(doc.modified or "").strip()
    if cur and exp != cur:
        mod_name = _get_user_display_name(getattr(doc, "modified_by", None))
        cur_ver = max(1, cint(getattr(doc, "current_version", 1) or 1))
        frappe.throw(
            _("该模板在您打开后已被【{0}】于 {1} 更新至 v{2}。为防止多人修改互相覆盖，请先刷新加载最新版。").format(
                mod_name, cur[:19], cur_ver
            )
        )


def _prune_old_versions(template_name: str, keep_limit: int = MAX_PRINT_TEMPLATE_VERSIONS) -> None:
    if not frappe.db.table_exists("Ashan Print Template Version"):
        return
    if not frappe.has_permission("Ashan Print Template Version", "delete"):
        return
    names = frappe.get_list(
        "Ashan Print Template Version",
        filters={"template": template_name},
        pluck="name",
        order_by="version_no desc, creation desc",
        limit=200,
    )
    for stale_name in names[keep_limit:]:
        frappe.delete_doc("Ashan Print Template Version", stale_name, delete_permanently=True)


def _insert_version_doc(
    *,
    template_name: str,
    version_no: int,
    source_action: str,
    template_title: str,
    target_doctype: str,
    company: str,
    schema: dict[str, Any],
    fingerprint: str,
    change_summary: str,
    change_note: str = "",
    modified_by_user: str | None = None,
    saved_at: Any = None,
) -> dict[str, Any] | None:
    if not frappe.db.table_exists("Ashan Print Template Version"):
        return None
    if not frappe.has_permission("Ashan Print Template Version", "create"):
        return None
    uid = (modified_by_user or "").strip() or frappe.session.user or "Administrator"
    vdoc = frappe.get_doc({
        "doctype": "Ashan Print Template Version",
        "template": template_name,
        "version_no": int(version_no),
        "source_action": source_action,
        "modified_by_user": uid,
        "modified_by_name": _get_user_display_name(uid),
        "saved_at": saved_at or now_datetime(),
        "template_title": (template_title or "").strip(),
        "target_doctype": target_doctype,
        "company": (company or "").strip(),
        "paper_size": schema.get("paper_size") or "A4",
        "orientation": schema.get("orientation") or "landscape",
        "pagination_mode": schema.get("pagination_mode") or "expand",
        "schema_hash": fingerprint,
        "change_summary": (change_summary or "")[:140],
        "change_note": (change_note or "").strip()[:500],
        "schema_json": json.dumps(schema, ensure_ascii=False),
    })
    vdoc.insert()
    _prune_old_versions(template_name)
    return {
        "name": vdoc.name,
        "version_no": vdoc.version_no,
        "source_action": vdoc.source_action,
        "modified_by_name": vdoc.modified_by_name,
        "saved_at": str(vdoc.saved_at)[:19],
        "change_summary": vdoc.change_summary,
    }


def _get_latest_version_meta(template_name: str) -> dict[str, Any] | None:
    if not frappe.db.table_exists("Ashan Print Template Version"):
        return None
    rows = frappe.get_list(
        "Ashan Print Template Version",
        filters={"template": template_name},
        fields=["name", "version_no", "schema_hash"],
        order_by="version_no desc, creation desc",
        limit=1,
    )
    return rows[0] if rows else None


def _ensure_baseline_version_exists(
    doc: Any,
    prev_meta: dict[str, Any] | None = None,
    prev_schema: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Seed v1 baseline snapshot for legacy pre-versioning templates before their first tracked write."""
    if not frappe.db.table_exists("Ashan Print Template Version"):
        return None
    latest = _get_latest_version_meta(doc.name)
    if latest:
        return latest
    base_meta = prev_meta or {
        "template_title": doc.template_title,
        "company": doc.company or "",
        "modified_by": getattr(doc, "modified_by", None) or getattr(doc, "owner", None),
        "modified": getattr(doc, "modified", None) or getattr(doc, "creation", None) or now_datetime(),
    }
    base_schema = prev_schema or normalize_schema(doc.schema_json)
    fp = _compute_version_fingerprint(
        base_meta.get("template_title") or doc.template_title,
        base_meta.get("company") or "",
        base_schema,
    )
    created = _insert_version_doc(
        template_name=doc.name,
        version_no=max(1, cint(getattr(doc, "current_version", 1) or 1)),
        source_action="初始基线",
        template_title=base_meta.get("template_title") or doc.template_title,
        target_doctype=doc.target_doctype,
        company=base_meta.get("company") or "",
        schema=base_schema,
        fingerprint=fp,
        change_summary=_summarize_schema_diff(None, None, base_meta, base_schema),
        modified_by_user=base_meta.get("modified_by"),
        saved_at=base_meta.get("modified"),
    )
    if created:
        return {"name": created["name"], "version_no": created["version_no"], "schema_hash": fp}
    return None


def _find_company_by_keyword(keyword: str) -> str:
    if not keyword or not frappe.db.table_exists("Company"):
        return ""
    allowed = get_allowed_companies()
    for comp in sorted(allowed or ()):
        if keyword in comp:
            return comp
    found = frappe.get_list(
        "Company",
        filters={"name": ["like", f"%{keyword}%"]},
        pluck="name",
        order_by="name asc",
        limit=1,
    )
    return found[0] if found else ""


def _assert_payroll_doctype_company(target_doctype: str, company: str | None) -> None:
    comp = (company or "").strip()
    if target_doctype in ("Payroll Jizhong", "Payroll Qifu") and not comp:
        frappe.throw(_("薪资打印模板必须明确绑定所属公司。"), frappe.ValidationError)
    if target_doctype == "Payroll Jizhong":
        if comp and "吉众" not in comp:
            frappe.throw(_("【吉众月度薪资单】模板仅允许绑定吉众主体，严禁跨公司混用。"), frappe.ValidationError)
        if comp:
            assert_payroll_access("read", company=comp)
    elif target_doctype == "Payroll Qifu":
        if comp and "祺富" not in comp:
            frappe.throw(_("【祺富月度薪资单】模板仅允许绑定祺富主体，严禁跨公司混用。"), frappe.ValidationError)
        if comp:
            assert_payroll_access("read", company=comp)


def _seed_factory_payroll_templates() -> None:
    if not frappe.has_permission("Ashan Print Template", "create"):
        return
    for spec in FACTORY_PAYROLL_PRESETS:
        code = spec["code"]
        if frappe.db.exists("Ashan Print Template", code):
            continue
        comp = _find_company_by_keyword(spec["company_kw"])
        schema = spec["builder"]()
        schema_txt = json.dumps(schema, ensure_ascii=False)
        doc = frappe.get_doc({
            "doctype": "Ashan Print Template",
            "template_code": code,
            "template_title": spec["title"],
            "target_doctype": spec["doctype"],
            "company": comp,
            "is_default": spec["is_default"],
            "is_active": 1,
            "pagination_mode": schema["pagination_mode"],
            "paper_size": schema["paper_size"],
            "orientation": schema["orientation"],
            "current_version": 1,
            "last_change_summary": _summarize_schema_diff(None, None, {"template_title": spec["title"]}, schema),
            "schema_json": schema_txt,
            "factory_schema_json": schema_txt,
            "remarks": "由系统按公司物理隔离预设生成，支持在打印模板中心调整列宽/标题行/字体/尺寸，并可一键恢复出厂设置。",
        })
        doc.insert()
        _insert_version_doc(
            template_name=doc.name,
            version_no=1,
            source_action="初始基线",
            template_title=doc.template_title,
            target_doctype=doc.target_doctype,
            company=comp,
            schema=schema,
            fingerprint=_compute_version_fingerprint(doc.template_title, comp, schema),
            change_summary=doc.last_change_summary or "初始创建",
        )


def ensure_factory_print_templates() -> None:
    """Idempotently ensure and upgrade canonical factory print templates in DB."""
    if not frappe.db.table_exists("Ashan Print Template"):
        return

    schema = get_factory_reimbursement_schema()
    schema_txt = json.dumps(schema, ensure_ascii=False)

    if frappe.db.exists("Ashan Print Template", FACTORY_REIM_CODE):
        if frappe.has_permission("Ashan Print Template", "write", FACTORY_REIM_CODE):
            doc = frappe.get_doc("Ashan Print Template", FACTORY_REIM_CODE)
            cur_schema = normalize_schema(doc.schema_json) if (doc.schema_json or "").strip() else {}
            old_factory = normalize_schema(doc.factory_schema_json) if (doc.factory_schema_json or "").strip() else {}
            has_new_subtotal = any("{{本页.合计金额}}" in (c.get("text") or "") for c in cur_schema.get("cells") or [])
            old_factory_has_payee_label = any((c.get("text") or "").strip() == "报 销 人" for c in old_factory.get("cells") or [])
            need_factory_refresh = (
                not any("{{本页.合计金额}}" in (c.get("text") or "") for c in old_factory.get("cells") or [])
                or not old_factory_has_payee_label
            )
            if need_factory_refresh:
                _ensure_baseline_version_exists(doc)
                doc.factory_schema_json = schema_txt
                if (not has_new_subtotal and (cur_schema.get("pagination_mode") == "expand" or cur_schema == old_factory)) or cur_schema == old_factory:
                    doc.schema_json = schema_txt
                    doc.pagination_mode = schema["pagination_mode"]
                else:
                    changed_cell = False
                    for cell in cur_schema.get("cells") or []:
                        if str(cell.get("text") or "").strip() == "发 议 者":
                            cell["text"] = "报 销 人"
                            changed_cell = True
                    if changed_cell:
                        doc.schema_json = json.dumps(normalize_schema(cur_schema), ensure_ascii=False)
                doc.save()
            else:
                _ensure_baseline_version_exists(doc)
        _seed_factory_payroll_templates()
        return

    if not frappe.has_permission("Ashan Print Template", "create"):
        return

    doc = frappe.get_doc({
        "doctype": "Ashan Print Template",
        "template_code": FACTORY_REIM_CODE,
        "template_title": "整算单（17列等宽经典黑白版）",
        "target_doctype": "Reimbursement Request",
        "company": "",
        "is_default": 1,
        "is_active": 1,
        "pagination_mode": schema["pagination_mode"],
        "paper_size": schema["paper_size"],
        "orientation": schema["orientation"],
        "current_version": 1,
        "last_change_summary": _summarize_schema_diff(None, None, {"template_title": "整算单（17列等宽经典黑白版）"}, schema),
        "schema_json": schema_txt,
        "factory_schema_json": schema_txt,
        "remarks": "由系统 17 列等宽纯黑白宋体整算单母版无损初始化，默认每页 11 行智能分页与本页金额独立合计，支持可视化调整及一键恢复出厂设置。",
    })
    doc.insert()
    _insert_version_doc(
        template_name=doc.name,
        version_no=1,
        source_action="初始基线",
        template_title=doc.template_title,
        target_doctype=doc.target_doctype,
        company=doc.company or "",
        schema=schema,
        fingerprint=_compute_version_fingerprint(doc.template_title, doc.company or "", schema),
        change_summary=doc.last_change_summary or "初始创建",
    )
    _seed_factory_payroll_templates()


def resolve_active_print_template(
    target_doctype: str,
    company: str | None = None,
    template_name: str | None = None,
) -> dict[str, Any] | None:
    """Resolve the active Ashan Print Template record + normalized schema for a DocType."""
    if not frappe.db.table_exists("Ashan Print Template"):
        return None
    if not frappe.has_permission("Ashan Print Template", "read"):
        return None

    candidate_names: list[str] = []
    if template_name and frappe.db.exists("Ashan Print Template", template_name):
        candidate_names.append(template_name)

    all_active = frappe.get_list(
        "Ashan Print Template",
        filters={"target_doctype": target_doctype, "is_active": 1},
        fields=["name", "company", "is_default", "template_title", "modified"],
        order_by="is_default desc, modified desc",
        limit=20,
        **_template_scope_list_kwargs(),
    )
    comp = (company or "").strip()
    if comp:
        for row in all_active:
            if (row.get("company") or "").strip() == comp and cint(row.get("is_default")) == 1:
                candidate_names.append(row["name"])
    for row in all_active:
        if target_doctype in ("Payroll Jizhong", "Payroll Qifu"):
            continue
        if not (row.get("company") or "").strip() and cint(row.get("is_default")) == 1:
            candidate_names.append(row["name"])
    for row in all_active:
        row_comp = (row.get("company") or "").strip()
        if target_doctype in ("Payroll Jizhong", "Payroll Qifu") and not row_comp:
            continue
        if not row_comp or row_comp == comp:
            candidate_names.append(row["name"])

    for cname in candidate_names:
        if not cname:
            continue
        doc = frappe.get_doc("Ashan Print Template", cname)
        doc.check_permission("read")
        if not cint(doc.is_active):
            continue
        if doc.target_doctype != target_doctype:
            continue
        if target_doctype in ("Payroll Jizhong", "Payroll Qifu") and not doc.company:
            if template_name == cname:
                frappe.throw(_("薪资模板尚未绑定公司。"), frappe.PermissionError)
            continue
        if template_name == cname:
            _assert_template_scope(doc, target_doctype=target_doctype, company=comp)
        elif doc.company and doc.company != comp:
            continue
        schema, _recovered = _active_layout(doc)
        return {
            "name": doc.name,
            "template_code": doc.template_code,
            "template_title": doc.template_title,
            "target_doctype": doc.target_doctype,
            "company": doc.company or "",
            "is_default": cint(doc.is_default),
            "pagination_mode": doc.pagination_mode or schema["pagination_mode"],
            "schema": schema,
        }
    return None


def _sample_context_for_doctype(target_doctype: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    spec = PRINT_DOCTYPE_FIELD_CATALOG.get(target_doctype) or PRINT_DOCTYPE_FIELD_CATALOG["Reimbursement Request"]
    ctx: dict[str, Any] = {}
    for item in spec["header_fields"]:
        key = item["token"].strip("{}").strip()
        ctx[key] = item["sample"]
    detail_row: dict[str, Any] = {}
    for item in spec["detail_fields"]:
        key = item["token"].strip("{}").strip()
        sub = key.split(".", 1)[1] if "." in key else key
        detail_row[sub] = item["sample"]
    if target_doctype in ("Payroll Jizhong", "Payroll Qifu"):
        # This preview has exactly one employee. Keep the two company-specific datasets separate.
        ctx["总计.应发合计"] = detail_row["应发工资"]
        ctx["总计.实发合计"] = detail_row["实发工资"]
        ctx["总计.合计大写"] = detail_row["实发大写"]
    return ctx, [detail_row]


def _build_reimbursement_context_from_detail(
    detail_dict: dict[str, Any],
    *,
    just_printed: bool = False,
    printed_at_override: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    docstatus = cint(detail_dict.get("docstatus") or 0)
    date_parts = str(detail_dict.get("posting_date") or "").split("-")
    y = date_parts[0] if len(date_parts) > 0 and date_parts[0] else "____"
    m = date_parts[1] if len(date_parts) > 1 and date_parts[1] else "__"
    d = date_parts[2] if len(date_parts) > 2 and date_parts[2] else "__"

    company_short = (detail_dict.get("company_abbr") or "").strip() or (detail_dict.get("company") or "-")
    owner_display = detail_dict.get("owner_fullname") or detail_dict.get("owner") or "-"

    total_amt = flt(detail_dict.get("total_amount") or 0, 2)
    raw_biz = str(detail_dict.get("custom_biz_mode") or "").strip()
    title_str = str(detail_dict.get("title") or "").strip()
    exp_mode = resolve_rr_expense_mode(raw_biz, title_str)
    is_reimburse_mode = exp_mode == "报销"
    is_cash_mode = exp_mode == "现金"
    is_wire_mode = exp_mode == "电汇"
    payee_display = (detail_dict.get("reimbursement_payee") or "").strip() if is_reimburse_mode else ""
    row4_summary = (
        f"公司：{company_short}　　姓名：{payee_display or owner_display}"
        if is_reimburse_mode
        else f"公司：{company_short}　　经办：{owner_display}"
    )
    accounts_used = ((detail_dict.get("flow_trace") or {}).get("payment_summary") or {}).get("accounts_used") or []
    downstream_pe = [
        n for n in (detail_dict.get("linked_downstream") or [])
        if n and n.get("doctype") == "Payment Entry"
    ]
    acc_str = "、".join([str(a) for a in accounts_used if a] + [str(p.get("account_name")) for p in downstream_pe if p.get("account_name")])

    payees: list[str] = []
    pi_names: list[str] = []
    flat_items: list[dict[str, Any]] = []
    seq = 0
    for inv in detail_dict.get("invoices") or []:
        if inv.get("source_pi") and inv["source_pi"] not in pi_names:
            pi_names.append(inv["source_pi"])
        supp = (inv.get("supplier") or "").strip()
        seller = (inv.get("tax_seller_name") or "").strip()
        lbl = f"{supp}（{seller}）" if (supp == "其他供应商" and seller) else supp
        if lbl and lbl not in payees:
            payees.append(lbl)
        inv_no = inv.get("invoice_no") or "无发票"
        inv_type = inv.get("invoice_type") or "-"
        for it in inv.get("items") or []:
            seq += 1
            net = flt(it.get("amount") or 0, 2)
            tax = flt(it.get("tax_amount") or 0, 2)
            gross = flt(it.get("line_total") if it.get("line_total") is not None else (net + tax), 2)
            flat_items.append({
                "序号": str(seq),
                "物料名称": it.get("item_name") or "-",
                "规格型号": "" if (it.get("spec") in (None, "", "-")) else str(it.get("spec")),
                "数量": f"{flt(it.get('qty') or 0):.2f}",
                "单价": f"{flt(it.get('rate') or 0):,.2f}",
                "单位": it.get("uom") or "个",
                "金额": f"{net:,.2f}",
                "税额": f"{tax:,.2f}",
                "合计金额": f"{gross:,.2f}",
                "备注": "" if (it.get("remarks") in (None, "", "-")) else str(it.get("remarks")),
                "发票号": inv_no,
                "发票类型": inv_type,
            })

    cur_cnt = max(0, cint(detail_dict.get("print_count") or 0))
    if docstatus == 0:
        print_cnt_text = "草稿预览（不计正式次数）"
        watermark_html = '<div class="ashan-voucher-watermark">草稿 · 仅供核对</div>'
    elif docstatus == 2:
        print_cnt_text = "已作废底稿（不计正式次数）"
        watermark_html = '<div class="ashan-voucher-watermark is-cancelled">已作废</div>'
    else:
        disp_cnt = max(1, cur_cnt) if just_printed else (cur_cnt + 1)
        print_cnt_text = f"第 {disp_cnt} 次打印（补打）" if disp_cnt > 1 else "第 1 次打印"
        watermark_html = ""

    out_amt = flt(detail_dict.get("outstanding_amount") or 0, 2)
    status_text = "草稿" if docstatus == 0 else ("已作废" if docstatus == 2 else ("已结清" if out_amt <= 0.0001 else "待结款"))
    printed_at_str = printed_at_override or detail_dict.get("last_printed_at") or str(now_datetime())[:16]

    context = {
        "单号": detail_dict.get("rr_name") or "-",
        "单据日期": str(detail_dict.get("posting_date") or "-"),
        "发议日期": f"{y} 年 {m} 月 {d} 日",
        "发议者": row4_summary,
        "报销人": payee_display if is_reimburse_mode else "-",
        "公司名称": detail_dict.get("company") or "-",
        "公司简称": company_short,
        "制单人": owner_display,
        "金额大写": amount_to_chinese_upper(total_amt),
        "金额小写": f"{total_amt:,.2f}",
        "供应商": "、".join(payees) if payees else "-",
        "支给区分": f"{'☑\uFE0E' if is_reimburse_mode else '□'} 报销          {'☑\uFE0E' if is_cash_mode else '□'} 现金          {'☑\uFE0E' if is_wire_mode else '□'} 电汇",
        "整算标题": detail_dict.get("title") or "整算申请",
        "单据状态": status_text,
        "出账账单": acc_str or "-",
        "关联采购发票": "、".join(pi_names) if pi_names else "-",
        "打印时间": printed_at_str,
        "打印次数": print_cnt_text,
    }
    return context, flat_items, watermark_html


def _build_standard_doctype_context(target_doctype: str, doc_name: str) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    if not frappe.db.exists(target_doctype, doc_name):
        frappe.throw(_("单据 {0} {1} 不存在。").format(target_doctype, doc_name))

    doc = frappe.get_doc(target_doctype, doc_name)
    if getattr(doc, "company", None):
        assert_company_access(doc.company)
    if not frappe.has_permission(target_doctype, "read", doc) or not frappe.has_permission(target_doctype, "print", doc):
        frappe.throw(_("您没有查看该单据的权限。"), frappe.PermissionError)

    comp = getattr(doc, "company", "") or ""
    comp_abbr = (frappe.db.get_value("Company", comp, "abbr") or "").strip() if comp else ""
    comp_short = comp_abbr or comp or "-"
    owner_full = frappe.db.get_value("User", doc.owner, "full_name") or doc.owner or "-"

    raw_date = str(
        getattr(doc, "posting_date", None)
        or getattr(doc, "transaction_date", None)
        or getattr(doc, "schedule_date", None)
        or str(doc.creation or "")[:10]
    )[:10]
    d_parts = raw_date.split("-")
    y = d_parts[0] if len(d_parts) > 0 and d_parts[0] else "____"
    m = d_parts[1] if len(d_parts) > 1 and d_parts[1] else "__"
    d = d_parts[2] if len(d_parts) > 2 and d_parts[2] else "__"

    docstatus = cint(getattr(doc, "docstatus", 0))
    watermark_html = ""
    if docstatus == 0:
        watermark_html = '<div class="ashan-voucher-watermark">草稿 · 仅供核对</div>'
    elif docstatus == 2:
        watermark_html = '<div class="ashan-voucher-watermark is-cancelled">已作废</div>'

    def first_amount(source, fields, fallback=None):
        for field in fields:
            value = getattr(source, field, None)
            if value is not None and value != "":
                return flt(value, 2)
        return fallback

    grand_total = first_amount(doc, ("grand_total", "total_outgoing_value", "total_amount"))
    net_total = first_amount(doc, ("net_total", "total"), grand_total)
    tax_total = first_amount(doc, ("total_taxes_and_charges",))
    rows_out: list[dict[str, Any]] = []
    for idx, it in enumerate(getattr(doc, "items", None) or [], start=1):
        net_line = flt(getattr(it, "amount", 0), 2)
        tax_line = first_amount(it, ("custom_tax_amount", "tax_amount"), 0)
        gross_line = first_amount(it, ("custom_amount_after_tax",), flt(net_line + tax_line, 2))
        rows_out.append({
            "序号": str(idx),
            "物料编码": getattr(it, "item_code", "") or "",
            "物料名称": getattr(it, "item_name", None) or getattr(it, "item_code", "") or "-",
            "规格型号": getattr(it, "description", "") or "",
            "数量": f"{flt(getattr(it, 'qty', 0)):.2f}",
            "单位": getattr(it, "uom", None) or getattr(it, "stock_uom", None) or "个",
            "单价": f"{flt(getattr(it, 'rate', 0) or getattr(it, 'basic_rate', 0)):,.2f}",
            "金额": f"{net_line:,.2f}",
            "税率": f"{flt(getattr(it, 'custom_tax_rate', 0)):.2f}%",
            "税额": f"{tax_line:,.2f}",
            "合计金额": f"{gross_line:,.2f}",
            "仓库": getattr(it, "warehouse", None) or getattr(it, "s_warehouse", None) or getattr(it, "t_warehouse", None) or "",
            "备注": getattr(it, "custom_line_remark", None) or "",
        })

    if grand_total is None:
        grand_total = flt(sum(flt(row["合计金额"].replace(",", "")) for row in rows_out), 2)
    if net_total is None:
        net_total = flt(sum(flt(row["金额"].replace(",", "")) for row in rows_out), 2)
    if tax_total is None:
        tax_total = flt(grand_total - net_total, 2) if grand_total >= net_total else 0
    ctx = {
        "单号": doc.name,
        "单据日期": raw_date,
        "交货日期": str(getattr(doc, "schedule_date", None) or "")[:10],
        "需求日期": str(getattr(doc, "schedule_date", None) or "")[:10],
        "发议日期": f"{y} 年 {m} 月 {d} 日",
        "发议者": f"公司：{comp_short}　　姓名：{owner_full}",
        "公司名称": comp or "-",
        "公司简称": comp_short,
        "制单人": owner_full,
        "供应商": getattr(doc, "supplier_name", None) or getattr(doc, "supplier", None) or "-",
        "发票号码": getattr(doc, "bill_no", "") or "",
        "发票类型": getattr(doc, "custom_invoice_type", "") or "",
        "金额大写": amount_to_chinese_upper(grand_total),
        "金额小写": f"{grand_total:,.2f}",
        "不含税合计": f"{net_total:,.2f}",
        "税额合计": f"{tax_total:,.2f}",
        "业务模式": getattr(doc, "custom_biz_mode", "") or getattr(doc, "purpose", "") or "-",
        "单据类型": getattr(doc, "stock_entry_type", None) or getattr(doc, "purpose", None) or target_doctype,
        "单据状态": getattr(doc, "status", None) or ("已提交" if docstatus == 1 else ("草稿" if docstatus == 0 else "已作废")),
        "默认仓库": getattr(doc, "set_warehouse", None) or getattr(doc, "from_warehouse", None) or "-",
        "目标仓库": getattr(doc, "to_warehouse", None) or "-",
        "备注": getattr(doc, "remarks", "") or "",
        "打印时间": str(now_datetime())[:16],
        "打印次数": "打印预览",
    }
    return ctx, rows_out, watermark_html


def _build_payroll_context(target_doctype: str, doc_name: str) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """Assemble strict company-isolated payroll data from Ashan Monthly Payroll Settlement."""
    if not frappe.db.exists("Ashan Monthly Payroll Settlement", doc_name):
        frappe.throw(_("薪资结算单 {0} 不存在。").format(doc_name))

    doc = frappe.get_doc("Ashan Monthly Payroll Settlement", doc_name)
    assert_company_access(doc.company)
    _assert_payroll_doctype_company(target_doctype, doc.company)
    if not frappe.has_permission("Ashan Monthly Payroll Settlement", "read", doc) or not frappe.has_permission("Ashan Monthly Payroll Settlement", "print", doc):
        frappe.throw(_("您没有查看该薪资结算单的权限。"), frappe.PermissionError)

    comp = doc.company or ""
    comp_abbr = (frappe.db.get_value("Company", comp, "abbr") or "").strip() if comp else ""
    comp_short = comp_abbr or ("吉众" if "吉众" in comp else ("祺富" if "祺富" in comp else comp))
    period = str(doc.period_month or "")
    p_parts = period.split("-")
    period_label = f"{p_parts[0]}年{p_parts[1]}月" if len(p_parts) == 2 else period

    locked = cint(getattr(doc, "locked", 0))
    watermark_html = "" if locked == 1 else '<div class="ashan-voucher-watermark">未封账 · 仅供核对</div>'
    owner_full = _get_user_display_name(getattr(doc, "modified_by", None) or getattr(doc, "owner", None))

    raw_items = list(getattr(doc, "items", None) or [])
    if target_doctype == "Payroll Qifu":
        raw_items.sort(key=lambda r: (cint(getattr(r, "source_row_number", 0)) or 999999, str(getattr(r, "employee_no", "") or "")))
    else:
        raw_items.sort(key=lambda r: (cint(getattr(r, "idx", 0)), str(getattr(r, "employee_no", "") or "")))

    rows_out: list[dict[str, Any]] = []
    tot_gross = 0.0
    tot_net = 0.0
    tot_tax = 0.0
    for seq, it in enumerate(raw_items, start=1):
        gross = flt(getattr(it, "gross_salary", 0), 2)
        tax = flt(getattr(it, "tax_amount", 0), 2)
        net = flt(getattr(it, "net_salary", 0), 2)
        cash = flt(getattr(it, "cash_pay", None) if getattr(it, "cash_pay", None) is not None else net, 2)
        tot_gross += gross
        tot_net += net
        tot_tax += tax

        if target_doctype == "Payroll Jizhong":
            b100 = cint(getattr(it, "bills_100", 0))
            b50 = cint(getattr(it, "bills_50", 0))
            b10 = cint(getattr(it, "bills_10", 0))
            b5 = cint(getattr(it, "bills_5", 0))
            b1 = cint(getattr(it, "bills_1", 0))
            basic_amt = flt(getattr(it, "salary_basic_hours", 0) or getattr(it, "base_salary", 0), 2)
            basic_sub = flt(getattr(it, "salary_basic_subsidy", 0) or getattr(it, "house_rent_allowance", 0), 2)
            perf_amt = flt(getattr(it, "salary_performance", 0) or getattr(it, "performance_salary", 0), 2)
            post_amt = flt(getattr(it, "salary_post_allowance", 0) or getattr(it, "post_allowance", 0), 2)
            rows_out.append({
                "序号": str(seq),
                "工号": getattr(it, "employee_no", "") or "",
                "姓名": getattr(it, "employee_name", "") or "",
                "部门": getattr(it, "department", "") or "",
                "用工性质": getattr(it, "employee_type", "") or "",
                "计薪方式": getattr(it, "salary_mode", "") or "",
                "基本工资": f"{basic_amt:,.2f}",
                "基本补贴": f"{basic_sub:,.2f}",
                "绩效奖金": f"{perf_amt:,.2f}",
                "职位津贴": f"{post_amt:,.2f}",
                "1.5倍工时": f"{flt(getattr(it, 'overtime_regular_1_5', 0)):.1f}",
                "1.5倍工资": f"{flt(getattr(it, 'salary_overtime_1_5', 0)):,.2f}",
                "2倍工时": f"{flt(getattr(it, 'overtime_weekend_2_0', 0)):.1f}",
                "2倍工资": f"{flt(getattr(it, 'salary_overtime_2_0', 0)):,.2f}",
                "3倍工时": f"{flt(getattr(it, 'overtime_holiday_3_0', 0)):.1f}",
                "3倍工资": f"{flt(getattr(it, 'salary_overtime_3_0', 0)):,.2f}",
                "餐补工资": f"{flt(getattr(it, 'salary_meal_subsidy', 0)):,.2f}",
                "工资调整": f"{flt(getattr(it, 'salary_adjustment', 0)):,.2f}",
                "应发工资": f"{gross:,.2f}",
                "代缴社保": f"{flt(getattr(it, 'ss_person_total', 0)):,.2f}",
                "代缴公积金": f"{flt(getattr(it, 'hf_person_total', 0)):,.2f}",
                "代扣个税": f"{tax:,.2f}",
                "实发工资": f"{net:,.2f}",
                "现金发放": f"{cash:,.2f}",
                "百元": str(b100),
                "五十元": str(b50),
                "十元": str(b10),
                "五元": str(b5),
                "一元": str(b1),
                "配钞摘要": f"100×{b100}  50×{b50}  10×{b10}  5×{b5}  1×{b1}",
                "实发大写": amount_to_chinese_upper(net),
                "金额": f"{gross:,.2f}",
                "税额": f"{tax:,.2f}",
            })
        else:
            shop_paid = flt(getattr(it, "source_paid_salary", 0) or getattr(it, "fixed_salary", 0) or net, 2)
            rows_out.append({
                "序号": str(seq),
                "工号": getattr(it, "employee_no", "") or "",
                "姓名": getattr(it, "employee_name", "") or "",
                "用工性质": getattr(it, "employee_type", "") or "",
                "计薪方式": getattr(it, "salary_mode", "") or "",
                "出勤天数": f"{flt(getattr(it, 'attendance_days', 0)):.1f}",
                "天工资": f"{flt(getattr(it, 'day_salary', 0)):,.2f}",
                "小时工资": f"{flt(getattr(it, 'hour_salary', 0)):,.2f}",
                "全勤费": f"{flt(getattr(it, 'full_attendance', 0)):,.2f}",
                "加班工时": f"{flt(getattr(it, 'overtime_hours', 0)):.1f}",
                "加班费": f"{flt(getattr(it, 'overtime_salary', 0)):,.2f}",
                "国勤天数": f"{flt(getattr(it, 'national_days', 0)):.1f}",
                "国勤工资": f"{flt(getattr(it, 'national_salary', 0)):,.2f}",
                "达标率": str(getattr(it, "target_rate", "") or "100%"),
                "达标工资": f"{flt(getattr(it, 'target_salary', 0)):,.2f}",
                "职位津贴": f"{flt(getattr(it, 'post_allowance', 0)):,.2f}",
                "扣除": f"{flt(getattr(it, 'deduction', 0)):,.2f}",
                "车间实发": f"{shop_paid:,.2f}",
                "应发工资": f"{gross:,.2f}",
                "代缴社保": f"{flt(getattr(it, 'ss_person_total', 0)):,.2f}",
                "代缴公积金": f"{flt(getattr(it, 'hf_person_total', 0)):,.2f}",
                "代扣个税": f"{tax:,.2f}",
                "实发工资": f"{net:,.2f}",
                "实发大写": amount_to_chinese_upper(net),
                "金额": f"{gross:,.2f}",
                "税额": f"{tax:,.2f}",
            })

    ctx = {
        "单号": doc.name,
        "会计期间": period_label,
        "单据日期": period,
        "公司名称": comp or "-",
        "公司简称": comp_short,
        "制单人": owner_full,
        "单据状态": getattr(doc, "workflow_stage", None) or doc.status or "草稿",
        "金额大写": amount_to_chinese_upper(tot_net),
        "金额小写": f"{tot_net:,.2f}",
        "不含税合计": f"{tot_gross:,.2f}",
        "税额合计": f"{tot_tax:,.2f}",
        "打印时间": str(now_datetime())[:16],
        "打印次数": "正式打印" if locked else "核对打印",
    }
    return ctx, rows_out, watermark_html


def render_doctype_voucher(
    target_doctype: str,
    doc_name: str | None = None,
    *,
    template_name: str | None = None,
    schema_override: dict[str, Any] | None = None,
    detail_dict: dict[str, Any] | None = None,
    just_printed: bool = False,
    printed_at_override: str | None = None,
    company_hint: str | None = None,
) -> dict[str, Any]:
    """Unified entry: bind document context to active Print Studio JSON schema (never Excel->HTML drift)."""
    watermark_html = ""
    expected_company = (company_hint or "").strip()
    if expected_company:
        assert_company_access(expected_company)
        _assert_payroll_doctype_company(target_doctype, expected_company)
    if detail_dict is not None and target_doctype == "Reimbursement Request":
        ctx, flat_items, watermark_html = _build_reimbursement_context_from_detail(
            detail_dict,
            just_printed=just_printed,
            printed_at_override=printed_at_override,
        )
        company = detail_dict.get("company")
        doc_key = detail_dict.get("rr_name") or "rr"
    elif doc_name:
        if target_doctype == "Reimbursement Request":
            from ashan_cn_procurement.services.reimbursement_picker_service import (
                _assemble_reimbursement_detail_dict,
            )

            rr = frappe.get_doc("Reimbursement Request", doc_name)
            assert_company_access(rr.company)
            if not frappe.has_permission("Reimbursement Request", "read", rr) or not frappe.has_permission("Reimbursement Request", "print", rr):
                frappe.throw(_("您没有查看该整算单的权限。"), frappe.PermissionError)
            if expected_company and rr.company != expected_company:
                frappe.throw(_("当前模板或预览公司与所选整算单所属公司不一致。"), frappe.PermissionError)
            detail = _assemble_reimbursement_detail_dict(rr)
            ctx, flat_items, watermark_html = _build_reimbursement_context_from_detail(
                detail,
                just_printed=just_printed,
                printed_at_override=printed_at_override,
            )
            company = rr.company
            doc_key = rr.name
        elif target_doctype in ("Payroll Jizhong", "Payroll Qifu"):
            ctx, flat_items, watermark_html = _build_payroll_context(target_doctype, doc_name)
            company = ctx.get("公司名称")
            doc_key = doc_name
        else:
            ctx, flat_items, watermark_html = _build_standard_doctype_context(target_doctype, doc_name)
            company = ctx.get("公司名称")
            doc_key = doc_name
        if expected_company and company != expected_company:
            frappe.throw(_("当前模板或预览公司与所选单据所属公司不一致。"), frappe.PermissionError)
    else:
        ctx, flat_items = _sample_context_for_doctype(target_doctype)
        company = company_hint or None
        doc_key = f"sample-{target_doctype}"

    if schema_override is not None:
        schema = normalize_schema(schema_override)
    else:
        resolved = resolve_active_print_template(target_doctype, company=company, template_name=template_name)
        if resolved:
            schema = resolved["schema"]
        elif target_doctype in FACTORY_SCHEMA_BUILDERS and template_name in FACTORY_SCHEMA_BUILDERS:
            schema = FACTORY_SCHEMA_BUILDERS[template_name]()
        elif target_doctype == "Reimbursement Request":
            schema = get_factory_reimbursement_schema()
        else:
            schema = build_blank_doctype_schema(target_doctype)

    return render_schema_template(
        schema,
        context=ctx,
        detail_rows=flat_items,
        scope_id=f"{re.sub(r'[^a-zA-Z0-9_-]', '', str(doc_key)) or 'doc'}",
        watermark_html=watermark_html,
    )


@frappe.whitelist()
def get_print_studio_bootstrap(
    template_name: str | None = None,
    target_doctype: str | None = None,
) -> dict[str, Any]:
    """Load template catalog, active schema, field catalog, sample docs, and capabilities."""
    _assert_studio_access()
    _assert_template_read()

    dt_filter = (target_doctype or "").strip()
    if dt_filter and dt_filter not in PRINT_DOCTYPE_FIELD_CATALOG:
        frappe.throw(_("不支持的打印单据类型。"))
    filters: dict[str, Any] = {}
    if dt_filter:
        filters["target_doctype"] = dt_filter

    template_fields = [
        "name",
        "template_code",
        "template_title",
        "target_doctype",
        "company",
        "is_default",
        "is_active",
        "pagination_mode",
        "paper_size",
        "orientation",
        "current_version",
        "last_change_summary",
        "modified",
        "modified_by",
    ]
    templates = frappe.get_list(
        "Ashan Print Template",
        filters=filters,
        fields=template_fields,
        order_by="is_default desc, modified desc",
        limit=100,
        **_template_scope_list_kwargs(),
    )
    if not templates and dt_filter:
        all_templates = frappe.get_list(
            "Ashan Print Template",
            fields=template_fields,
            order_by="is_default desc, modified desc",
            limit=100,
            **_template_scope_list_kwargs(),
        )
    else:
        all_templates = templates
    display_names = {}

    def display_name(uid):
        if uid not in display_names:
            display_names[uid] = _get_user_display_name(uid)
        return display_names[uid]

    for row in all_templates:
        row["current_version"] = max(1, cint(row.get("current_version") or 1))
        row["modified_by_name"] = display_name(row.get("modified_by"))
        row["modified_str"] = str(row.get("modified") or "")[:19]

    global_templates = frappe.get_list(
        "Ashan Print Template",
        fields=template_fields,
        order_by="target_doctype asc, is_default desc, modified desc",
        limit=201,
        **_template_scope_list_kwargs(),
    )
    catalog_truncated = len(global_templates) > 200
    global_templates = global_templates[:200]
    for row in global_templates:
        row["current_version"] = max(1, cint(row.get("current_version") or 1))
        row["modified_by_name"] = display_name(row.get("modified_by"))
        row["modified_str"] = str(row.get("modified") or "")[:19]

    active_doc = None
    picked_name = (template_name or "").strip()
    if picked_name:
        if not frappe.db.exists("Ashan Print Template", picked_name):
            frappe.throw(_("所选打印模板不存在。"))
        active_doc = frappe.get_doc("Ashan Print Template", picked_name)
        active_doc.check_permission("read")
        _assert_template_scope(
            active_doc,
            target_doctype=dt_filter or None,
            company=(active_doc.company or None),
        )
    elif templates:
        active_doc = frappe.get_doc("Ashan Print Template", templates[0]["name"])
    elif all_templates and not dt_filter:
        active_doc = frappe.get_doc("Ashan Print Template", all_templates[0]["name"])

    if active_doc:
        active_doc.check_permission("read")
        if active_doc.company:
            assert_company_access(active_doc.company)
        layout, recovered = _active_layout(active_doc)
        active_payload = _serialize_template_payload(active_doc, layout)
        active_payload["factory_preview"] = recovered
        effective_dt = active_doc.target_doctype
    else:
        effective_dt = dt_filter or "Reimbursement Request"
        starter = (
            get_factory_reimbursement_schema()
            if effective_dt == "Reimbursement Request"
            else build_blank_doctype_schema(effective_dt)
        )
        active_payload = {
            "name": "",
            "template_code": "",
            "template_title": f"{effective_dt} 默认草稿",
            "target_doctype": effective_dt,
            "company": "",
            "is_default": 0,
            "is_active": 1,
            "pagination_mode": starter["pagination_mode"],
            "has_factory_backup": False,
            "current_version": 0,
            "last_change_summary": "",
            "modified": "",
            "modified_by_name": "",
            "remarks": "",
            "schema": starter,
        }

    # No payroll or supplier listing is read until the operator explicitly requests it.
    samples = []
    allowed_scope = get_allowed_companies()
    allowed_companies_list = (
        sorted(allowed_scope)
        if allowed_scope is not None
        else (
            frappe.get_list("Company", pluck="name", order_by="name asc", limit=50)
            if frappe.db.table_exists("Company")
            else []
        )
    )
    return {
        "templates": all_templates,
        "all_templates": global_templates,
        "catalog_truncated": catalog_truncated,
        "active_template": active_payload,
        "field_catalog": PRINT_DOCTYPE_FIELD_CATALOG,
        "band_fields": PRINT_PAGE_BAND_FIELDS,
        "paper_presets": PAPER_SIZE_PRESETS,
        "sample_docs": samples,
        "allowed_companies": allowed_companies_list,
        "capabilities": {
            "can_edit": bool(frappe.has_permission("Ashan Print Template", "write")),
            "can_create": bool(frappe.has_permission("Ashan Print Template", "create")),
            "can_delete": bool(frappe.has_permission("Ashan Print Template", "delete")),
        },
    }


@frappe.whitelist()
def list_sample_documents(target_doctype: str = "Reimbursement Request", company: str | None = None) -> dict[str, Any]:
    """Return recent permitted documents of target_doctype for live WYSIWYG Studio preview."""
    _assert_studio_access()
    _assert_template_read()
    dt = (target_doctype or "").strip()
    if dt not in PRINT_DOCTYPE_FIELD_CATALOG:
        return {"has_access": False, "docs": []}

    allowed = get_allowed_companies()
    scope = (company or "").strip()
    if scope:
        assert_company_access(scope)
        allowed = {scope}
    if dt in ("Payroll Jizhong", "Payroll Qifu"):
        if not scope or not can_payroll_access("read") or not frappe.has_permission("Ashan Monthly Payroll Settlement", "print"):
            return {"has_access": False, "docs": []}
        _assert_payroll_doctype_company(dt, scope)
        if not frappe.has_permission("Ashan Monthly Payroll Settlement", "read"):
            return {"has_access": False, "docs": []}
        kw = "吉众" if dt == "Payroll Jizhong" else "祺富"
        if allowed is not None:
            comp_matches = sorted(c for c in allowed if kw in c)
            if not comp_matches:
                return {"has_access": False, "docs": []}
            p_filters: dict[str, Any] = {"company": ["in", comp_matches]}
        else:
            p_filters = {"company": ["like", f"%{kw}%"]}
        rows = frappe.get_list(
            "Ashan Monthly Payroll Settlement",
            filters=p_filters,
            fields=["name", "company", "period_month", "total_employees", "total_net_salary", "modified"],
            order_by="period_month desc, modified desc",
            limit=25,
        )
        return {
            "has_access": True,
            "docs": [
                {
                    "name": row["name"],
                    "company": row.get("company"),
                    "label": f"{row['period_month']} | {cint(row.get('total_employees'))}人 · ¥{flt(row.get('total_net_salary')):,.2f} ({row.get('company') or '-'})",
                }
                for row in rows
            ],
        }

    if not frappe.has_permission(dt, "read") or not frappe.has_permission(dt, "print"):
        return {"has_access": False, "docs": []}

    filters: dict[str, Any] = {}
    if allowed is not None:
        if not allowed:
            return {"has_access": False, "docs": []}
        filters["company"] = ["in", sorted(allowed)]

    extra_fields = ["name", "company", "modified", "docstatus"]
    if dt == "Reimbursement Request":
        extra_fields.extend(["title", "posting_date", "total_amount"])
    elif dt in ("Purchase Order", "Purchase Receipt", "Purchase Invoice"):
        extra_fields.extend(["supplier_name", "grand_total"])
    elif dt == "Material Request":
        extra_fields.extend(["transaction_date", "material_request_type"])

    rows = frappe.get_list(
        dt,
        filters=filters,
        fields=extra_fields,
        order_by="modified desc",
        limit=25,
    )
    out = []
    for row in rows:
        sub = (
            row.get("title")
            or row.get("supplier_name")
            or row.get("material_request_type")
            or str(row.get("posting_date") or row.get("transaction_date") or "")
        )
        amt = row.get("total_amount") if row.get("total_amount") is not None else row.get("grand_total")
        amt_txt = f" · ¥{flt(amt):,.2f}" if amt is not None else ""
        comp_txt = row.get("company") or ""
        out.append({
            "name": row["name"],
            "company": comp_txt,
            "label": f"{row['name']} | {sub}{amt_txt}" + (f" ({comp_txt})" if comp_txt else ""),
        })
    return {"has_access": True, "docs": out}


@frappe.whitelist(methods=["POST"])
def preview_print_schema(
    schema_json: str,
    target_doctype: str = "Reimbursement Request",
    doc_name: str | None = None,
    template_name: str | None = None,
    company: str | None = None,
) -> dict[str, Any]:
    """Render a draft Studio schema for an authorized company/template and optional permitted document."""
    _assert_studio_access()
    _assert_template_read()
    dt = (target_doctype or "Reimbursement Request").strip()
    if dt not in PRINT_DOCTYPE_FIELD_CATALOG:
        frappe.throw(_("不支持的单据类型：{0}").format(dt))

    comp = (company or "").strip()
    if dt in ("Payroll Jizhong", "Payroll Qifu") and not comp:
        frappe.throw(_("薪资模板预览必须明确指定所属公司。"), frappe.PermissionError)
    if comp:
        assert_company_access(comp)
    _assert_payroll_doctype_company(dt, comp)

    tname = (template_name or "").strip()
    if tname:
        if not frappe.db.exists("Ashan Print Template", tname):
            frappe.throw(_("所选打印模板不存在。"))
        template_doc = frappe.get_doc("Ashan Print Template", tname)
        template_doc.check_permission("read")
        _assert_template_scope(template_doc, target_doctype=dt, company=comp or None)

    schema = normalize_schema(schema_json)
    dname = (doc_name or "").strip() or None
    rendered = render_doctype_voucher(dt, dname, schema_override=schema, template_name=tname or None, company_hint=comp or None)
    rendered.update({"template_name": tname, "target_doctype": dt, "company": comp})
    return rendered


@frappe.whitelist(methods=["POST"])
def save_print_template(
    template_title: str,
    target_doctype: str,
    schema_json: str,
    template_name: str | None = None,
    template_code: str | None = None,
    company: str | None = None,
    is_default: int | bool = 0,
    is_active: int | bool = 1,
    remarks: str | None = None,
    change_note: str | None = None,
    expected_modified: str | None = None,
    source_action: str = "保存修改",
) -> dict[str, Any]:
    """Save an existing or new Ashan Print Template record and capture a deduplicated version snapshot."""
    _assert_studio_access()
    comp = (company or "").strip()
    if comp:
        assert_company_access(comp)
    _assert_payroll_doctype_company(target_doctype, comp)

    schema = normalize_schema(schema_json)
    schema_txt = json.dumps(schema, ensure_ascii=False)
    tname = (template_name or "").strip()
    clean_note = (change_note or "").strip()
    new_fp = _compute_version_fingerprint(template_title, comp, schema)
    version_created = False

    if tname and not frappe.db.exists("Ashan Print Template", tname):
        frappe.throw(_("所选打印模板不存在，请刷新后重试。"))
    if tname:
        if not frappe.has_permission("Ashan Print Template", "write", tname):
            frappe.throw(_("您没有修改该打印模板的权限。"), frappe.PermissionError)
        doc = frappe.get_doc("Ashan Print Template", tname)
        if doc.company:
            assert_company_access(doc.company)
        _assert_expected_modified(doc, expected_modified)

        prev_meta = {
            "template_title": doc.template_title,
            "company": doc.company or "",
            "modified_by": getattr(doc, "modified_by", None) or getattr(doc, "owner", None),
            "modified": doc.modified,
        }
        prev_schema = normalize_schema(doc.schema_json)
        latest = _ensure_baseline_version_exists(doc, prev_meta, prev_schema)
        latest_ver_no = cint(latest["version_no"]) if latest else max(1, cint(doc.current_version or 1))
        latest_hash = (latest or {}).get("schema_hash") or ""

        has_substantive_change = (new_fp != latest_hash)
        next_meta = {"template_title": template_title, "company": comp}
        diff_summary = (
            _summarize_schema_diff(prev_meta, prev_schema, next_meta, schema)
            if has_substantive_change
            else (doc.last_change_summary or "未修改")
        )
        next_ver_no = latest_ver_no + 1 if has_substantive_change else latest_ver_no

        doc.template_title = template_title
        doc.target_doctype = target_doctype
        doc.company = comp
        doc.is_default = cint(is_default)
        doc.is_active = cint(is_active)
        doc.schema_json = schema_txt
        doc.current_version = next_ver_no
        doc.last_change_summary = diff_summary
        if remarks is not None:
            doc.remarks = remarks
        doc.save()

        if has_substantive_change:
            valid_action = source_action if source_action in ("保存修改", "导入覆盖", "恢复出厂", "回滚版本") else "保存修改"
            _insert_version_doc(
                template_name=doc.name,
                version_no=next_ver_no,
                source_action=valid_action,
                template_title=doc.template_title,
                target_doctype=doc.target_doctype,
                company=comp,
                schema=schema,
                fingerprint=new_fp,
                change_summary=diff_summary,
                change_note=clean_note,
            )
            version_created = True
    else:
        if not frappe.has_permission("Ashan Print Template", "create"):
            frappe.throw(_("您没有新建打印模板的权限。"), frappe.PermissionError)
        init_summary = _summarize_schema_diff(None, None, {"template_title": template_title, "company": comp}, schema)
        doc = frappe.get_doc({
            "doctype": "Ashan Print Template",
            "template_code": (template_code or "").strip(),
            "template_title": template_title,
            "target_doctype": target_doctype,
            "company": comp,
            "is_default": cint(is_default),
            "is_active": cint(is_active),
            "current_version": 1,
            "last_change_summary": init_summary,
            "schema_json": schema_txt,
            "factory_schema_json": schema_txt,
            "remarks": remarks or "",
        })
        doc.insert()
        _insert_version_doc(
            template_name=doc.name,
            version_no=1,
            source_action="新建模板",
            template_title=doc.template_title,
            target_doctype=doc.target_doctype,
            company=comp,
            schema=schema,
            fingerprint=new_fp,
            change_summary=init_summary,
            change_note=clean_note,
        )
        version_created = True

    doc.reload()
    return {
        "success": True,
        "version_created": version_created,
        "template": _serialize_template_payload(doc, normalize_schema(doc.schema_json)),
        "message": (
            _("打印模板【{0}】已保存为 v{1} 并即时生效。").format(doc.template_title, cint(doc.current_version or 1))
            if version_created
            else _("打印模板【{0}】配置已更新（画布与上次相同，未重复生成版本号）。").format(doc.template_title)
        ),
    }


@frappe.whitelist(methods=["POST"])
def duplicate_print_template(
    target_doctype: str,
    new_title: str,
    schema_json: str,
    company: str | None = None,
) -> dict[str, Any]:
    """Save current canvas as a brand-new named Ashan Print Template."""
    if not frappe.has_permission("Ashan Print Template", "create"):
        frappe.throw(_("您没有复制新建打印模板的权限。"), frappe.PermissionError)
    return save_print_template(
        template_title=(new_title or "").strip() or "自定义打印模板",
        target_doctype=target_doctype,
        schema_json=schema_json,
        company=company,
        is_default=0,
        is_active=1,
    )


@frappe.whitelist(methods=["POST"])
def set_default_print_template(template_name: str) -> dict[str, Any]:
    """Promote an active Ashan Print Template as the default for its target_doctype/company."""
    _assert_template_write("设置默认打印模板")
    if not template_name or not frappe.db.exists("Ashan Print Template", template_name):
        frappe.throw(_("打印模板 {0} 不存在。").format(template_name))
    doc = frappe.get_doc("Ashan Print Template", template_name)
    doc.check_permission("write")
    if doc.company:
        assert_company_access(doc.company)
    _assert_payroll_doctype_company(doc.target_doctype, doc.company)
    doc.is_active = 1
    doc.is_default = 1
    doc.save()
    return {"success": True, "name": doc.name, "message": _("已将【{0}】设为默认打印模板。").format(doc.template_title)}


@frappe.whitelist(methods=["POST"])
def reset_print_template_factory(
    template_name: str,
    expected_modified: str | None = None,
) -> dict[str, Any]:
    """Restore factory snapshot JSON on an existing Ashan Print Template as a new traceable revision."""
    _assert_template_write("恢复出厂默认格式")
    if not template_name or not frappe.db.exists("Ashan Print Template", template_name):
        frappe.throw(_("打印模板 {0} 不存在。").format(template_name))
    doc = frappe.get_doc("Ashan Print Template", template_name)
    doc.check_permission("write")
    if doc.company:
        assert_company_access(doc.company)
    _assert_expected_modified(doc, expected_modified)

    prev_meta = {
        "template_title": doc.template_title,
        "company": doc.company or "",
        "modified_by": getattr(doc, "modified_by", None) or getattr(doc, "owner", None),
        "modified": doc.modified,
    }
    prev_schema = normalize_schema(doc.schema_json)
    latest = _ensure_baseline_version_exists(doc, prev_meta, prev_schema)
    latest_ver_no = cint(latest["version_no"]) if latest else max(1, cint(doc.current_version or 1))

    if doc.name in FACTORY_SCHEMA_BUILDERS:
        restored = FACTORY_SCHEMA_BUILDERS[doc.name]()
    elif (doc.factory_schema_json or "").strip():
        restored = normalize_schema(doc.factory_schema_json)
    else:
        restored = build_blank_doctype_schema(doc.target_doctype)

    next_meta = {"template_title": doc.template_title, "company": doc.company or ""}
    next_ver_no = latest_ver_no + 1
    diff_summary = "恢复出厂默认 · " + _summarize_schema_diff(prev_meta, prev_schema, next_meta, restored)
    new_fp = _compute_version_fingerprint(doc.template_title, doc.company or "", restored)

    doc.schema_json = json.dumps(restored, ensure_ascii=False)
    doc.current_version = next_ver_no
    doc.last_change_summary = diff_summary[:135]
    doc.save()

    _insert_version_doc(
        template_name=doc.name,
        version_no=next_ver_no,
        source_action="恢复出厂",
        template_title=doc.template_title,
        target_doctype=doc.target_doctype,
        company=doc.company or "",
        schema=restored,
        fingerprint=new_fp,
        change_summary=diff_summary[:135],
        change_note="恢复出厂默认布局",
    )
    doc.reload()
    return {
        "success": True,
        "schema": normalize_schema(doc.schema_json),
        "template": _serialize_template_payload(doc, normalize_schema(doc.schema_json)),
        "message": _("模板【{0}】已恢复出厂默认排版（已存为 v{1}，原修改仍保留在历史版本中）。").format(
            doc.template_title, next_ver_no
        ),
    }


@frappe.whitelist()
def get_print_template_versions(template_name: str) -> dict[str, Any]:
    """Return bounded historical revisions (newest first, up to 20) for a print template."""
    _assert_studio_access()
    _assert_template_read()
    tname = (template_name or "").strip()
    if not tname or not frappe.db.exists("Ashan Print Template", tname):
        frappe.throw(_("打印模板不存在。"))
    doc = frappe.get_doc("Ashan Print Template", tname)
    doc.check_permission("read")
    if doc.company:
        assert_company_access(doc.company)

    cur_ver = max(1, cint(getattr(doc, "current_version", 1) or 1))
    versions: list[dict[str, Any]] = []
    if frappe.db.table_exists("Ashan Print Template Version"):
        rows = frappe.get_list(
            "Ashan Print Template Version",
            filters={"template": doc.name, "target_doctype": doc.target_doctype,
                     "company": doc.company or ["is", "not set"]},
            fields=[
                "name",
                "version_no",
                "source_action",
                "modified_by_user",
                "modified_by_name",
                "saved_at",
                "template_title",
                "paper_size",
                "orientation",
                "pagination_mode",
                "change_summary",
                "change_note",
            ],
            order_by="version_no desc, creation desc",
            limit=MAX_PRINT_TEMPLATE_VERSIONS + 5,
        )
        for row in rows:
            versions.append({
                "name": row["name"],
                "version_no": cint(row["version_no"]),
                "source_action": row.get("source_action") or "保存修改",
                "modified_by_user": row.get("modified_by_user") or "",
                "modified_by_name": row.get("modified_by_name") or row.get("modified_by_user") or "-",
                "saved_at": str(row.get("saved_at") or "")[:19],
                "template_title": row.get("template_title") or doc.template_title,
                "paper_size": row.get("paper_size") or "A4",
                "orientation": row.get("orientation") or "landscape",
                "pagination_mode": row.get("pagination_mode") or "expand",
                "change_summary": row.get("change_summary") or "-",
                "change_note": row.get("change_note") or "",
                "is_current": cint(row["version_no"]) == cur_ver,
            })

    if not versions:
        schema = normalize_schema(doc.schema_json)
        versions.append({
            "name": "__virtual_current__",
            "version_no": cur_ver,
            "source_action": "初始基线",
            "modified_by_user": doc.modified_by or doc.owner or "",
            "modified_by_name": _get_user_display_name(doc.modified_by or doc.owner),
            "saved_at": str(doc.modified or doc.creation or "")[:19],
            "template_title": doc.template_title,
            "paper_size": schema.get("paper_size") or "A4",
            "orientation": schema.get("orientation") or "landscape",
            "pagination_mode": schema.get("pagination_mode") or "expand",
            "change_summary": doc.last_change_summary or "初始基线",
            "change_note": "",
            "is_current": True,
        })

    return {
        "template": doc.name,
        "template_title": doc.template_title,
        "target_doctype": doc.target_doctype,
        "current_version": cur_ver,
        "max_keep": MAX_PRINT_TEMPLATE_VERSIONS,
        "has_factory_backup": bool((doc.factory_schema_json or "").strip()),
        "versions": versions,
    }


@frappe.whitelist(methods=["POST"])
def preview_print_template_version(
    template_name: str,
    version_name: str,
    doc_name: str | None = None,
) -> dict[str, Any]:
    """Render one stored historical print template snapshot using a real sample document."""
    _assert_studio_access()
    _assert_template_read()
    tname = (template_name or "").strip()
    vname = (version_name or "").strip()
    if not tname or not frappe.db.exists("Ashan Print Template", tname):
        frappe.throw(_("打印模板不存在。"))
    doc = frappe.get_doc("Ashan Print Template", tname)
    doc.check_permission("read")
    if doc.company:
        assert_company_access(doc.company)

    if doc_name:
        _assert_payroll_doctype_company(doc.target_doctype, doc.company)
    if vname != "__virtual_current__":
        if not vname or not frappe.db.exists("Ashan Print Template Version", vname):
            frappe.throw(_("所选历史版本不存在或已被清理。"))
        version_template = frappe.db.get_value("Ashan Print Template Version", vname, "template")
        if version_template != doc.name:
            frappe.throw(_("历史版本与当前模板不匹配。"), frappe.PermissionError)

    if vname == "__virtual_current__":
        schema = normalize_schema(doc.schema_json)
        ver_info = {
            "name": "__virtual_current__",
            "version_no": max(1, cint(getattr(doc, "current_version", 1) or 1)),
            "modified_by_name": _get_user_display_name(doc.modified_by or doc.owner),
            "saved_at": str(doc.modified or "")[:19],
            "change_summary": doc.last_change_summary or "初始基线",
        }
    else:
        ver = frappe.get_doc("Ashan Print Template Version", vname)
        ver.check_permission("read")
        _check_version_scope(doc, ver)
        if ver.template != doc.name:
            frappe.throw(_("历史版本与当前模板不匹配。"))
        schema = normalize_schema(ver.schema_json)
        ver_info = {
            "name": ver.name,
            "version_no": cint(ver.version_no),
            "modified_by_name": ver.modified_by_name,
            "saved_at": str(ver.saved_at)[:19],
            "change_summary": ver.change_summary or "",
        }

    rendered = render_doctype_voucher(
        doc.target_doctype,
        (doc_name or "").strip() or None,
        schema_override=schema,
        company_hint=doc.company or None,
    )
    rendered["version_info"] = ver_info
    return rendered


@frappe.whitelist(methods=["POST"])
def rollback_print_template_version(
    template_name: str,
    version_name: str,
    change_note: str | None = None,
    expected_modified: str | None = None,
) -> dict[str, Any]:
    """Non-destructive forward rollback: promote an older snapshot as a brand-new v(N+1) revision."""
    _assert_template_write("回滚打印模板版本")
    tname = (template_name or "").strip()
    vname = (version_name or "").strip()
    if not tname or not frappe.db.exists("Ashan Print Template", tname):
        frappe.throw(_("打印模板 {0} 不存在。").format(tname))
    doc = frappe.get_doc("Ashan Print Template", tname)
    doc.check_permission("write")
    if doc.company:
        assert_company_access(doc.company)

    if not vname or not frappe.db.exists("Ashan Print Template Version", vname):
        frappe.throw(_("所选历史版本不存在。"))
    version_template = frappe.db.get_value("Ashan Print Template Version", vname, "template")
    if version_template != doc.name:
        frappe.throw(_("所选版本不属于当前模板。"), frappe.PermissionError)
    _assert_expected_modified(doc, expected_modified)
    target_ver = frappe.get_doc("Ashan Print Template Version", vname)
    target_ver.check_permission("read")
    _check_version_scope(doc, target_ver)

    prev_meta = {
        "template_title": doc.template_title,
        "company": doc.company or "",
        "modified_by": getattr(doc, "modified_by", None) or getattr(doc, "owner", None),
        "modified": doc.modified,
    }
    prev_schema = normalize_schema(doc.schema_json)
    latest = _ensure_baseline_version_exists(doc, prev_meta, prev_schema)
    latest_ver_no = cint(latest["version_no"]) if latest else max(1, cint(doc.current_version or 1))

    restored_schema = normalize_schema(target_ver.schema_json)
    next_meta = {"template_title": doc.template_title, "company": doc.company or ""}
    next_ver_no = latest_ver_no + 1
    raw_diff = _summarize_schema_diff(prev_meta, prev_schema, next_meta, restored_schema)
    diff_summary = f"从 v{target_ver.version_no} 回滚 · {raw_diff}"[:135]
    new_fp = _compute_version_fingerprint(doc.template_title, doc.company or "", restored_schema)
    note_txt = (change_note or "").strip() or f"回滚至 v{target_ver.version_no}"

    doc.schema_json = json.dumps(restored_schema, ensure_ascii=False)
    doc.current_version = next_ver_no
    doc.last_change_summary = diff_summary
    doc.save()

    _insert_version_doc(
        template_name=doc.name,
        version_no=next_ver_no,
        source_action="回滚版本",
        template_title=doc.template_title,
        target_doctype=doc.target_doctype,
        company=doc.company or "",
        schema=restored_schema,
        fingerprint=new_fp,
        change_summary=diff_summary,
        change_note=note_txt,
    )
    doc.reload()
    return {
        "success": True,
        "rolled_back_from": cint(target_ver.version_no),
        "new_version": next_ver_no,
        "template": _serialize_template_payload(doc, normalize_schema(doc.schema_json)),
        "message": _("已基于 v{0} 生成最新生效版本 v{1}，原有 v{2} 及所有修改历史均已保留。").format(
            cint(target_ver.version_no), next_ver_no, latest_ver_no
        ),
    }


@frappe.whitelist(methods=["POST"])
def delete_print_template(template_name: str) -> dict[str, Any]:
    """Delete a custom non-factory Ashan Print Template and its linked version snapshots."""
    _assert_studio_access()
    if not frappe.has_permission("Ashan Print Template", "delete", template_name):
        frappe.throw(_("您没有删除打印模板的权限。"), frappe.PermissionError)
    tname = (template_name or "").strip()
    if not tname or not frappe.db.exists("Ashan Print Template", tname):
        frappe.throw(_("打印模板不存在。"))
    if tname in FACTORY_SCHEMA_BUILDERS:
        frappe.throw(_("系统核心出厂母版【{0}】禁止删除，您可使用“恢复出厂”或“另存为新模板”。").format(tname))
    doc = frappe.get_doc("Ashan Print Template", tname)
    doc.check_permission("read")
    if doc.company:
        assert_company_access(doc.company)

    if frappe.db.table_exists("Ashan Print Template Version"):
        if not frappe.has_permission("Ashan Print Template Version", "delete"):
            frappe.throw(_("您没有删除打印模板历史版本的权限。"), frappe.PermissionError)
        ver_names = frappe.get_list(
            "Ashan Print Template Version",
            filters={"template": tname},
            pluck="name",
            order_by="version_no desc",
            limit=200,
        )
        for ver_name in ver_names:
            frappe.delete_doc("Ashan Print Template Version", ver_name, delete_permanently=True)

    frappe.delete_doc("Ashan Print Template", tname)
    return {"success": True, "deleted": tname}


@frappe.whitelist(methods=["POST"])
def import_xlsx_to_print_schema(
    file_b64: str,
    target_doctype: str = "Reimbursement Request",
    pagination_mode: str = "expand",
) -> dict[str, Any]:
    """Convert an uploaded .xlsx template into a native Print Studio JSON v1 schema."""
    _assert_template_write("导入 Excel 模板")
    if not file_b64 or not file_b64.strip():
        frappe.throw(_("请先选择要导入的 .xlsx 文件。"))

    raw_b64 = file_b64.split(",", 1)[1] if "," in file_b64 else file_b64
    try:
        binary = base64.b64decode(raw_b64)
    except Exception:
        frappe.throw(_("上传的 .xlsx 文件内容编码无效。"))
    if len(binary) > 5 * 1024 * 1024:
        frappe.throw(_("导入文件不能超过 5MB。"))

    fd, tmp_path = tempfile.mkstemp(suffix=".xlsx")
    try:
        os.close(fd)
        with open(tmp_path, "wb") as fp:
            fp.write(binary)
        schema = xlsx_to_schema_json(tmp_path, pagination_mode=pagination_mode)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    return {
        "success": True,
        "target_doctype": target_doctype,
        "schema": schema,
        "message": _("已无损导入 .xlsx 网格（{0} 列 × {1} 行），请检查并按需微调后保存。").format(
            len(schema["cols"]), len(schema["rows"])
        ),
    }


@frappe.whitelist(methods=["POST"])
def toggle_print_template_active(template_name: str, is_active: int | bool = 1) -> dict[str, Any]:
    """Enable or disable a non-factory print template with permission and company validation."""
    _assert_template_write("停用或启用打印模板")
    tname = (template_name or "").strip()
    if not tname or not frappe.db.exists("Ashan Print Template", tname):
        frappe.throw(_("打印模板不存在。"))
    doc = frappe.get_doc("Ashan Print Template", tname)
    doc.check_permission("write")
    if doc.company:
        assert_company_access(doc.company)
    next_active = 1 if cint(is_active) else 0
    if not next_active and cint(doc.is_default) == 1:
        frappe.throw(_("当前模板是默认模板，请先将其他模板设为默认后再停用。"))
    doc.is_active = next_active
    doc.save()
    return {
        "success": True,
        "name": doc.name,
        "is_active": cint(doc.is_active),
        "message": _("已将模板【{0}】设为{1}。").format(doc.template_title, "启用" if next_active else "停用"),
    }


@frappe.whitelist()
def export_print_template_json(template_name: str) -> dict[str, Any]:
    """Export one print template schema and metadata as a portable JSON bundle."""
    _assert_studio_access()
    _assert_template_read()
    tname = (template_name or "").strip()
    if not tname or not frappe.db.exists("Ashan Print Template", tname):
        frappe.throw(_("打印模板不存在。"))
    doc = frappe.get_doc("Ashan Print Template", tname)
    doc.check_permission("read")
    if doc.company:
        assert_company_access(doc.company)
    return {
        "format": "ashan_print_template_v1",
        "template_title": doc.template_title,
        "target_doctype": doc.target_doctype,
        "company": doc.company or "",
        "pagination_mode": doc.pagination_mode or "expand",
        "paper_size": doc.paper_size or "A4",
        "orientation": doc.orientation or "landscape",
        "remarks": doc.remarks or "",
        "schema": normalize_schema(doc.schema_json),
    }


@frappe.whitelist(methods=["POST"])
def import_print_template_json(backup_json: str, new_title: str | None = None) -> dict[str, Any]:
    """Import an exported print template JSON backup into a brand-new named template."""
    _assert_studio_access()
    if not frappe.has_permission("Ashan Print Template", "create"):
        frappe.throw(_("您没有导入创建打印模板的权限。"), frappe.PermissionError)
    try:
        data = json.loads(backup_json or "{}")
    except Exception as exc:
        frappe.throw(_("模板 JSON 备份文件解析失败：{0}").format(exc))
    if not isinstance(data, dict) or not data.get("schema"):
        frappe.throw(_("JSON 文件缺少有效模板结构 schema。"))

    dt = str(data.get("target_doctype") or "Reimbursement Request").strip()
    if dt not in PRINT_DOCTYPE_FIELD_CATALOG:
        frappe.throw(_("不支持的单据类型：{0}").format(dt))
    comp = str(data.get("company") or "").strip()
    if comp:
        assert_company_access(comp)
    _assert_payroll_doctype_company(dt, comp)

    title = (new_title or "").strip() or f"{str(data.get('template_title') or '导入模板').strip()} (导入)"
    schema = normalize_schema(data["schema"])
    return save_print_template(
        template_title=title,
        target_doctype=dt,
        schema_json=json.dumps(schema, ensure_ascii=False),
        company=comp,
        is_default=0,
        is_active=1,
        change_note="JSON 备份导入创建",
    )


@frappe.whitelist(methods=["POST"])
def get_print_preview_payload(
    target_doctype: str,
    doc_name: str | None = None,
    template_name: str | None = None,
    company: str | None = None,
) -> dict[str, Any]:
    """Unified runtime preview API for Reimbursement, Payroll (Jizhong/Qifu isolated), and ERP DocTypes."""
    _assert_template_read()

    dt = (target_doctype or "").strip()
    if dt not in PRINT_DOCTYPE_FIELD_CATALOG:
        frappe.throw(_("不支持的打印单据类型：{0}").format(dt))

    comp = (company or "").strip()
    if comp:
        assert_company_access(comp)
    _assert_payroll_doctype_company(dt, comp)

    t_rows = frappe.get_list(
        "Ashan Print Template",
        filters={"target_doctype": dt, "is_active": 1},
        fields=["name", "template_title", "company", "is_default", "pagination_mode", "paper_size", "orientation"],
        order_by="is_default desc, modified desc",
        limit=50,
        **_template_scope_list_kwargs(),
    )
    eligible = [
        row
        for row in t_rows
        if (not (row.get("company") or "").strip() and dt not in ("Payroll Jizhong", "Payroll Qifu")) or (comp and row.get("company") == comp)
    ]

    picked = (template_name or "").strip()
    if picked:
        if not frappe.db.exists("Ashan Print Template", picked):
            frappe.throw(_("所选打印模板不存在。"))
        picked_doc = frappe.get_doc("Ashan Print Template", picked)
        picked_doc.check_permission("read")
        if not cint(picked_doc.is_active):
            frappe.throw(_("所选打印模板已停用。"))
        _assert_template_scope(picked_doc, target_doctype=dt, company=comp or None)
    elif eligible:
        picked = next((r["name"] for r in eligible if comp and r.company == comp and cint(r.is_default)),
                      eligible[0]["name"])

    rendered = render_doctype_voucher(
        dt,
        (doc_name or "").strip() or None,
        template_name=picked or None,
        company_hint=comp or None,
    )
    picked_meta = next((r for r in eligible if r["name"] == picked), None)
    rendered.update({
        "template_name": picked,
        "template_title": (picked_meta or {}).get("template_title") or PRINT_DOCTYPE_FIELD_CATALOG[dt]["label"],
        "target_doctype": dt,
        "doc_name": (doc_name or "").strip(),
        "company": comp,
        "templates": eligible,
        "can_edit_print_template": bool(
            frappe.has_permission("Ashan Print Template", "write")
            or frappe.has_permission("Ashan Print Template", "create")
        ),
    })
    return rendered

