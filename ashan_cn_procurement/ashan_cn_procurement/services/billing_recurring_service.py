# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

import calendar
import re
import frappe
from frappe import _
from frappe.utils import flt, cint, getdate, today, strip_html
from ashan_cn_procurement.reimbursement.service import resolve_rr_expense_mode
from ashan_cn_procurement.services.authorization_service import (
    assert_company_access,
    can_access_page,
    can_view_confidential_expenses,
    get_allowed_companies,
)
from ashan_cn_procurement.services.permission_query_service import assert_doctype_permission

CONFIDENTIAL_EXPENSE_KEYWORDS = ("会计工资", "耐迪保密招待费")


def _assert_billing_page_access(action: str = "read") -> None:
    """Require access to either Qifu or Jizhong billing workbench."""
    if can_access_page("qifu-billing-workbench", action) or can_access_page("jizhong-billing-workbench", action):
        return
    frappe.throw(
        _("权限不足：当前账号不具备账单工作台的【{0}】权限。").format(action),
        frappe.PermissionError,
    )


def _is_confidential_billing_entry(
    *,
    ge=None,
    pe=None,
    je=None,
    linked_rr=None,
    rr_items=None,
    linked_pis=None,
    pi_info_map=None,
    voucher_remark: str = "",
) -> bool:
    """Return True when a ledger entry belongs to a confidential expense or restricted document."""
    if linked_rr and cint(linked_rr.get("custom_is_restricted_doc") or 0) == 1:
        return True
    for p_name in (linked_pis or ()):
        if cint((pi_info_map or {}).get(p_name, {}).get("custom_is_restricted_doc") or 0) == 1:
            return True

    texts = [str(voucher_remark or "")]
    if ge:
        texts.append(str(ge.get("remarks") or ""))
    if pe:
        texts.append(str(pe.get("remarks") or ""))
    if je:
        texts.append(str(je.get("title") or ""))
        texts.append(str(je.get("user_remark") or ""))
    if linked_rr:
        texts.append(str(linked_rr.get("title") or ""))
        texts.append(str(linked_rr.get("remarks") or ""))
    for it in (rr_items or ()):
        texts.append(str(it.get("item_name") or ""))
        texts.append(str(it.get("description") or ""))
        texts.append(str(it.get("custom_line_remark") or ""))

    combined = " ".join(texts)
    return any(kw in combined for kw in CONFIDENTIAL_EXPENSE_KEYWORDS)

DEFAULT_RECURRING_CONFIGS = [
    {
        "company": "天津吉众科技有限公司",
        "expense_name": "会计工资",
        "account_category": "无票支出",
        "category": "员工-会计工资",
        "default_amount": 2400.0,
        "day_of_month": 15,
        "payee": "会计",
        "auto_generate": 1,
        "is_active": 1,
        "remarks": "吉众每月固定无发票会计工资 (15日发放)"
    },
    {
        "company": "天津吉众科技有限公司",
        "expense_name": "五金归集-金普金",
        "account_category": "现金-孟祥山",
        "category": "五金归集供应商",
        "default_amount": 0.0,
        "day_of_month": 1,
        "payee": "",
        "supplier": "",
        "auto_generate": 0,
        "is_active": 1,
        "remarks": "金普金"
    },
    {
        "company": "天津祺富机械加工有限公司",
        "expense_name": "耐迪保密招待费",
        "account_category": "孟祥山大账",
        "category": "其他招待",
        "default_amount": 3200.0,
        "day_of_month": 20,
        "payee": "孟祥山",
        "auto_generate": 1,
        "is_active": 1,
        "remarks": "固定保密招待费支出，仅大账簿核算"
    },
    {
        "company": "天津祺富机械加工有限公司",
        "expense_name": "货车高速费月结",
        "account_category": "四大固定支出",
        "category": "货车耗材",
        "default_amount": 0.0,
        "day_of_month": 28,
        "payee": "孟祥山",
        "auto_generate": 0,
        "is_active": 1,
        "remarks": "货车高速费台账月结汇总"
    },
    {
        "company": "天津祺富机械加工有限公司",
        "expense_name": "中石化油卡充值",
        "account_category": "四大固定支出",
        "category": "油卡充值",
        "default_amount": 0.0,
        "day_of_month": 25,
        "payee": "孟祥山",
        "auto_generate": 0,
        "is_active": 1,
        "remarks": "车间卡+个人卡现金实际垫付出资"
    },
    {
        "company": "天津祺富机械加工有限公司",
        "expense_name": "轿车ETC通行费",
        "account_category": "四大固定支出",
        "category": "高速费",
        "default_amount": 0.0,
        "day_of_month": 28,
        "payee": "孟祥山",
        "auto_generate": 0,
        "is_active": 1,
        "remarks": "票根网数电发票月末合并总金额"
    }
]


def _resolve_account_category(preferred):
    """兼容新旧账簿科目下拉选项，确保与当前站点 DocType Meta 一致"""
    raw = str(preferred or "无票支出").strip()
    alias_map = {
        "现金-孟祥山": ["现金-孟祥山", "现金", "四大固定支出"],
        "现金": ["现金-孟祥山", "现金", "四大固定支出"],
        "无票支出": ["无票支出", "现金-无票", "无票", "四大固定支出"],
        "现金-无票": ["无票支出", "现金-无票", "无票", "四大固定支出"],
        "无票": ["无票支出", "现金-无票", "无票", "四大固定支出"],
        "现金-其他": ["现金-其他", "无票其他", "四大固定支出"],
        "无票其他": ["现金-其他", "无票其他", "四大固定支出"],
        "银行": ["银行", "银行-农行", "四大固定支出"],
        "银行-农行": ["银行", "银行-农行", "四大固定支出"],
    }
    try:
        field = frappe.get_meta("Ashan Recurring Expense Config").get_field("account_category")
        allowed = [o.strip() for o in str((field.options if field else "") or "").split("\n") if o.strip()]
    except Exception:
        allowed = []

    if not allowed or raw in allowed:
        return raw
    for candidate in alias_map.get(raw, []):
        if candidate in allowed:
            return candidate
    return allowed[0]


def ensure_default_recurring_configs(company=None):
    """确保常态固定支出默认底册就绪"""
    if not frappe.db.table_exists("Ashan Recurring Expense Config"):
        return

    for item in DEFAULT_RECURRING_CONFIGS:
        if company and item["company"] != company:
            continue
        doc_name = f"{item['company']}-{item['expense_name']}"
        if not frappe.db.exists("Ashan Recurring Expense Config", doc_name):
            try:
                doc = frappe.new_doc("Ashan Recurring Expense Config")
                doc.company = item["company"]
                doc.expense_name = item["expense_name"]
                doc.account_category = _resolve_account_category(item["account_category"])
                doc.category = item["category"]
                doc.default_amount = item["default_amount"]
                doc.day_of_month = item["day_of_month"]
                doc.payee = item["payee"]
                doc.auto_generate = item["auto_generate"]
                doc.is_active = item["is_active"]
                doc.remarks = item["remarks"]
                doc.insert()
            except Exception as e:
                frappe.log_error(f"Error seeding recurring config {doc_name}: {e}")


def _get_recurring_configs_raw(company=None):
    """Internal helper to fetch recurring configs for a company or allowed companies."""
    ensure_default_recurring_configs(company)

    allowed_companies = None if company else get_allowed_companies()
    if not frappe.db.table_exists("Ashan Recurring Expense Config"):
        if company:
            return [x for x in DEFAULT_RECURRING_CONFIGS if x["company"] == company]
        if allowed_companies is not None:
            return [x for x in DEFAULT_RECURRING_CONFIGS if x["company"] in allowed_companies]
        return DEFAULT_RECURRING_CONFIGS

    filters = {}
    if company:
        filters["company"] = company
    elif allowed_companies is not None:
        if not allowed_companies:
            return []
        filters["company"] = ["in", sorted(allowed_companies)]

    return frappe.get_all(
        "Ashan Recurring Expense Config",
        filters=filters,
        fields=[
            "name", "company", "expense_name", "account_category",
            "category", "default_amount", "day_of_month", "payee",
            "supplier", "auto_generate", "is_active", "remarks"
        ],
        order_by="company asc, day_of_month asc, expense_name asc"
    )


@frappe.whitelist(methods=["POST"])
def get_recurring_configs(company=None):
    """获取指定公司的常态固定支出配置清单"""
    _assert_billing_page_access("read")
    assert_doctype_permission("Purchase Invoice", "read")
    if company:
        assert_company_access(company)

    rows = _get_recurring_configs_raw(company=company)
    if not can_view_confidential_expenses():
        rows = [
            r for r in rows
            if not any(kw in str(r.get("expense_name") or "") for kw in CONFIDENTIAL_EXPENSE_KEYWORDS)
        ]
    return rows


@frappe.whitelist(methods=["POST"])
def save_recurring_config(data):
    """保存或更新常态固定支出配置"""
    _assert_billing_page_access("write")
    assert_doctype_permission("Purchase Invoice", "write")
    if isinstance(data, str):
        data = frappe.parse_json(data)

    company = str(data.get("company") or "").strip()
    expense_name = str(data.get("expense_name") or "").strip()
    if not company or not expense_name:
        frappe.throw(_("公司主体与支出项目名称为必填项！"))
    assert_company_access(company)

    doc_name = f"{company}-{expense_name}"
    if frappe.db.exists("Ashan Recurring Expense Config", doc_name):
        doc = frappe.get_doc("Ashan Recurring Expense Config", doc_name)
    else:
        doc = frappe.new_doc("Ashan Recurring Expense Config")
        doc.company = company
        doc.expense_name = expense_name

    doc.account_category = _resolve_account_category(data.get("account_category") or "现金-无票")
    doc.category = data.get("category") or "日常费用支出"
    doc.default_amount = flt(data.get("default_amount") or 0.0)
    doc.day_of_month = cint(data.get("day_of_month") or 15)
    doc.payee = data.get("payee") or "孟祥山"
    doc.supplier = data.get("supplier") or ""
    doc.auto_generate = 1 if cint(data.get("auto_generate")) else 0
    doc.is_active = 1 if cint(data.get("is_active")) else 0
    doc.remarks = data.get("remarks") or ""
    doc.save()
    return {"status": "ok", "name": doc.name}


@frappe.whitelist(methods=["POST"])
def auto_generate_monthly_recurring_expenses(period_month, company=None):
    """
    针对指定账期月份与公司，全自动录入常态固定支出报销单 (Reimbursement Request)。
    如果当月已有同名固定支出报销单，则安全跳过不重复创建。
    """
    _assert_billing_page_access("write")
    assert_doctype_permission("Purchase Invoice", "write")
    if company:
        assert_company_access(company)
    period = str(period_month or "").strip()
    if len(period) == 6 and period.isdigit():
        period = f"{period[:4]}-{period[4:]}"
    elif len(period) != 7 or "-" not in period:
        period = today()[:7]

    y, m = period.split("-")[:2]
    last_day = calendar.monthrange(int(y), int(m))[1]
    start_date = f"{period}-01"
    end_date = f"{period}-{last_day:02d}"

    configs = _get_recurring_configs_raw(company=company)
    results = []

    for cfg in configs:
        if cfg.get("category") == "五金归集供应商":
            continue
        if not cint(cfg.get("is_active")):
            continue
        if not cint(cfg.get("auto_generate")):
            continue
        amt = flt(cfg.get("default_amount"))
        if amt <= 0:
            continue

        c_name = cfg.get("company")
        exp_name = cfg.get("expense_name")

        # 检查当期是否已有该固定支出的报销单
        existing = frappe.get_all(
            "Reimbursement Request",
            filters={
                "company": c_name,
                "docstatus": ["!=", 2],
                "posting_date": ["between", [start_date, end_date]],
                "title": ["like", f"%{exp_name}%"]
            },
            fields=["name", "docstatus", "total_amount", "posting_date"]
        )

        if existing:
            results.append({
                "expense_name": exp_name,
                "status": "already_exists",
                "doc_name": existing[0].name,
                "amount": existing[0].total_amount,
                "message": f"{period} 已存在【{exp_name}】单据 ({existing[0].name})"
            })
            continue

        # 创建并提交报销单与配套会计总账凭证（日记账凭证）
        target_day = min(last_day, max(1, cint(cfg.get("day_of_month") or 15)))
        p_date = f"{period}-{target_day:02d}"

        try:
            paid_from_account = resolve_company_cash_bank_account(c_name, cfg.get("account_category"))
            if not paid_from_account:
                raise ValueError(f"公司【{c_name}】下未找到可用的现金/银行总账科目")
            expense_account = resolve_company_default_expense_account(c_name, cfg.get("category"))
            if not expense_account:
                raise ValueError(f"公司【{c_name}】下未找到可用的费用科目")

            rr = frappe.new_doc("Reimbursement Request")
            rr.company = c_name
            rr.posting_date = p_date
            rr.title = f"【固定支出】{period} {exp_name}"
            is_bank_direct = (paid_from_account.get("account_type") == "Bank") or ("银行" in str(paid_from_account.get("account_name") or ""))
            if frappe.get_meta("Reimbursement Request").has_field("custom_biz_mode"):
                rr.custom_biz_mode = "电汇申请" if is_bank_direct else "现金"
            if frappe.get_meta("Reimbursement Request").has_field("reimbursement_payee"):
                rr.reimbursement_payee = ""
            rr.total_amount = amt
            rr.paid_amount = amt
            rr.outstanding_amount = 0.0
            rr.payment_status = "已付款"

            inv_no = "无票" if ("无票" in str(paid_from_account.get("account_name") or "") or "无票" in str(cfg.get("account_category") or "")) else "0"
            cfg_remark = str(cfg.get("remarks") or "").strip()
            rr.append("invoice_items", {
                "item_name": cfg.get("category") or exp_name,
                "description": cfg_remark or f"{period} 常态固定支出 ({exp_name})",
                "qty": 1,
                "rate": amt,
                "amount": amt,
                "invoice_no": inv_no,
                "custom_line_remark": cfg_remark or f"{exp_name} - {paid_from_account['account_name']}",
                "supplier": cfg.get("supplier") or ""
            })
            rr.insert()
            rr.submit()

            je_name = create_billing_journal_entry(
                company=c_name,
                posting_date=p_date,
                paid_from_account=paid_from_account["account"],
                expense_account=expense_account["account"],
                amount=amt,
                rr_name=rr.name,
                remark_text=f"常态固定支出自动入账：{period} {exp_name}（{rr.name}）",
            )

            results.append({
                "expense_name": exp_name,
                "status": "created",
                "doc_name": rr.name,
                "journal_entry": je_name,
                "amount": amt,
                "message": f"成功自动录入并过账总账【{exp_name}】¥{amt:,.2f} ({rr.name} / {je_name})"
            })
        except Exception as e:
            frappe.log_error(f"Error auto generating recurring expense {exp_name}: {e}")
            results.append({
                "expense_name": exp_name,
                "status": "error",
                "error": str(e),
                "message": f"自动生成【{exp_name}】失败: {e}"
            })

    return {
        "period_month": period,
        "company": company,
        "results": results
    }


NON_FORMAL_SUPPLIERS = frozenset({"其他供应商", "其它供应商", "个人报销", "个人", "系统汇总", "-", ""})


def get_registered_supplier_set():
    """Return a normalized set of formal Supplier identifiers/names from Supplier master."""
    rows = frappe.get_all("Supplier", fields=["name", "supplier_name"], order_by="name asc")
    registered = set()
    for row in rows:
        for key in ("name", "supplier_name"):
            val = (row.get(key) or "").strip()
            if val and val not in NON_FORMAL_SUPPLIERS:
                registered.add(val)
    return registered


def is_registered_supplier(name, registered_set):
    """Return True only when counterparty matches a formal Supplier record."""
    clean = str(name or "").strip()
    if not clean or clean in NON_FORMAL_SUPPLIERS:
        return False
    return clean in (registered_set or set())


def sanitize_spec_text(spec_raw, item_name):
    """Normalize specification text, strip HTML/invoice-tag noise, and avoid repeating item_name."""
    import re

    spec = str(spec_raw or "").strip()
    if spec and "<" in spec and ">" in spec:
        spec = re.sub(r"<[^>]+>", " ", spec)
    if spec:
        spec = re.sub(r"[（(]\s*发票号[:：][^）)]*[）)]", "", spec)
        spec = " ".join(spec.split()).strip()
    iname = str(item_name or "").strip()
    if not spec or spec in ("-", "--", "无") or spec == iname:
        return "-"
    return spec


def resolve_pi_item_and_spec_map(pi_names):
    """Batch extract item_name and non-redundant specification summaries per Purchase Invoice."""
    clean_pis = sorted({str(p).strip() for p in (pi_names or []) if p})
    if not clean_pis:
        return {}
    items = frappe.get_all(
        "Purchase Invoice Item",
        filters={"parent": ["in", clean_pis]},
        fields=["parent", "item_name", "description"],
        order_by="parent asc, idx asc",
    )
    grouped = {}
    for it in items:
        parent = it.get("parent")
        if not parent:
            continue
        iname = (it.get("item_name") or "").strip()
        spec = sanitize_spec_text(it.get("description"), iname)
        entry = grouped.setdefault(parent, {"items": [], "specs": []})
        if iname and iname not in entry["items"]:
            entry["items"].append(iname)
        if spec != "-" and spec not in entry["specs"]:
            entry["specs"].append(spec)

    out = {}
    for parent, entry in grouped.items():
        it_list = entry["items"]
        sp_list = entry["specs"]
        item_disp = (
            it_list[0] if len(it_list) == 1
            else (f"{it_list[0]} 等{len(it_list)}项" if it_list else "")
        )
        spec_disp = (
            sp_list[0] if len(sp_list) == 1
            else (f"{sp_list[0]} 等{len(sp_list)}项" if sp_list else "-")
        )
        out[parent] = {
            "item_name": item_disp,
            "item_name_full": "、".join(it_list) if it_list else item_disp,
            "item_parts": it_list,
            "specification": spec_disp,
            "specification_full": "、".join(sp_list) if sp_list else "-",
            "spec_parts": sp_list,
        }
    return out


def build_tax_invoice_seller_lookup(ti_names=None, pi_names=None, invoice_nos=None):
    """Batch query Tax Invoice seller_name indexed by name, matched_purchase_invoice, and invoice_no."""
    clean_ti = sorted({str(x).strip() for x in (ti_names or []) if x})
    clean_pi = sorted({str(x).strip() for x in (pi_names or []) if x})
    clean_inv = sorted({
        str(x).strip()
        for raw in (invoice_nos or [])
        for x in str(raw or "").split(",")
        if str(x).strip() not in ("", "-", "无票", "0", "00", "000")
    })

    by_name = {}
    by_pi = {}
    by_inv_no = {}
    fields = ["name", "seller_name", "invoice_no", "matched_purchase_invoice"]

    rows = []
    if clean_ti:
        rows.extend(frappe.get_all("Tax Invoice", filters={"name": ["in", clean_ti]}, fields=fields, order_by="modified asc"))
    if clean_pi:
        rows.extend(frappe.get_all("Tax Invoice", filters={"matched_purchase_invoice": ["in", clean_pi]}, fields=fields, order_by="modified asc"))
    if clean_inv:
        rows.extend(frappe.get_all("Tax Invoice", filters={"invoice_no": ["in", clean_inv]}, fields=fields, order_by="modified asc"))

    for ti in rows:
        if ti.get("name"):
            by_name[ti["name"]] = ti
        if ti.get("matched_purchase_invoice"):
            by_pi[ti["matched_purchase_invoice"]] = ti
        inv = (ti.get("invoice_no") or "").strip()
        if inv:
            by_inv_no[inv] = ti

    return {"by_name": by_name, "by_pi": by_pi, "by_inv_no": by_inv_no}


def resolve_tax_invoice_seller(lookup, ti_name=None, pi_names=None, invoice_no=None):
    """Resolve real Tax Invoice.seller_name via direct link, matched PI, or invoice number."""
    if not lookup:
        return ""
    if ti_name and ti_name in lookup["by_name"]:
        seller = (lookup["by_name"][ti_name].get("seller_name") or "").strip()
        if seller:
            return seller
    sellers = []
    for p in (pi_names or []):
        ti = lookup["by_pi"].get(p)
        s = (ti.get("seller_name") or "").strip() if ti else ""
        if s and s not in sellers:
            sellers.append(s)
    if not sellers and invoice_no:
        for inv in str(invoice_no).split(","):
            clean_inv = inv.strip()
            if not clean_inv or clean_inv in ("-", "无票", "0", "00", "000"):
                continue
            ti = lookup["by_inv_no"].get(clean_inv)
            s = (ti.get("seller_name") or "").strip() if ti else ""
            if s and s not in sellers:
                sellers.append(s)
    return "、".join(sellers)


def resolve_counterparty_info(tax_seller=None, fallback_supplier=None, registered_set=None):
    """Resolve expense counterparty (Tax Invoice seller first, doc supplier fallback) and directory match."""
    t_seller = str(tax_seller or "").strip()
    d_supplier = str(fallback_supplier or "").strip()
    cp = ""
    if t_seller and t_seller != "-":
        cp = t_seller
    elif d_supplier and d_supplier != "-":
        cp = d_supplier

    if not cp:
        return "-", False
    if "、" in cp:
        parts = [p.strip() for p in cp.split("、") if p.strip()]
        is_reg = bool(parts) and all(is_registered_supplier(p, registered_set) for p in parts)
        return cp, is_reg
    return cp, is_registered_supplier(cp, registered_set)


def get_paid_purchase_invoice_set(pi_names):
    """Return the subset of submitted Purchase Invoices whose outstanding amount is settled."""
    clean_pis = sorted({str(p).strip() for p in (pi_names or []) if p})
    if not clean_pis:
        return set()
    rows = frappe.get_all(
        "Purchase Invoice",
        filters={
            "name": ["in", clean_pis],
            "docstatus": 1,
            "outstanding_amount": ["<=", 0.01],
        },
        pluck="name",
    )
    return {str(name) for name in rows}


def get_paid_reimbursement_names(company, rr_names):
    """Return Reimbursement Request names directly referenced by submitted Pay Payment Entries."""
    clean_rrs = sorted({str(r).strip() for r in (rr_names or []) if r})
    if not company or not clean_rrs:
        return set()
    rows = frappe.get_all(
        "Payment Entry",
        filters={
            "company": company,
            "docstatus": 1,
            "payment_type": "Pay",
            "reference_no": ["in", clean_rrs],
        },
        pluck="reference_no",
    )
    return {str(r).strip() for r in rows if str(r or "").strip()}


def is_reimbursement_paid_for_billing(
    rr,
    paid_rr_names=None,
    source_pi=None,
    paid_pi_names=None,
    rr_items=None,
):
    """Return whether a Reimbursement Request (or item) is settled for billing inclusion."""
    if not rr:
        return False
    if rr.get("payment_status") in ("已付款", "Paid"):
        return True
    total_amt = flt(rr.get("total_amount"))
    paid_amt = flt(rr.get("paid_amount"))
    if total_amt > 0 and paid_amt >= total_amt - 0.01:
        return True
    if rr.get("name") in (paid_rr_names or set()):
        return True
    if source_pi and source_pi in (paid_pi_names or set()):
        return True
    if rr_items and paid_pi_names:
        if any(it.get("source_pi") and it.get("source_pi") in paid_pi_names for it in rr_items):
            return True
    return False


def build_folded_rr_summary(rr, child_entries, registered_set=None):
    """Build single-row folded display metadata from a Reimbursement Request and its child rows."""
    rr_title = str((rr or {}).get("title") or "").strip() or str((rr or {}).get("name") or "-")
    total_amt = sum(flt(c.get("amount")) for c in (child_entries or []))

    suppliers = []
    for c in (child_entries or []):
        cp = str(c.get("counterparty") or "").strip()
        if cp and cp != "-" and cp not in suppliers:
            suppliers.append(cp)

    if len(suppliers) == 1:
        counterparty = suppliers[0]
        is_reg = is_registered_supplier(counterparty, registered_set)
    elif len(suppliers) > 1:
        counterparty = "多家公司"
        is_reg = all(is_registered_supplier(s, registered_set) for s in suppliers)
    else:
        counterparty = "-"
        is_reg = False

    valid_invs = []
    has_no_inv = False
    for c in (child_entries or []):
        inv = str(c.get("invoice_no") or "").strip()
        if inv in ("无票", "无发票"):
            has_no_inv = True
        elif inv and inv not in ("-", "0", "00", "000") and inv not in valid_invs:
            valid_invs.append(inv)

    if len(valid_invs) == 1 and not has_no_inv:
        invoice_no = valid_invs[0]
    elif len(valid_invs) >= 1 and (len(valid_invs) > 1 or has_no_inv):
        invoice_no = "多张发票"
    elif has_no_inv:
        invoice_no = "无票"
    else:
        invoice_no = "-"

    folded_items = [
        {
            "item_name": c.get("item_name_full") or c.get("item_name") or "-",
            "specification": c.get("specification_full") or c.get("specification") or "-",
            "qty": c.get("qty"),
            "uom": c.get("uom") or "",
            "unit_price": c.get("unit_price"),
            "amount": flt(c.get("amount")),
            "counterparty": c.get("counterparty") or "-",
            "invoice_no": c.get("invoice_no") or "-",
            "remark": c.get("remark") or "-",
            "payment_voucher_type": c.get("payment_voucher_type") or "",
            "payment_voucher_no": c.get("payment_voucher_no") or "-",
        }
        for c in (child_entries or [])
    ]

    return {
        "title": rr_title,
        "amount": total_amt,
        "counterparty": counterparty,
        "is_registered_supplier": is_reg,
        "invoice_no": invoice_no,
        "folded_items": folded_items,
        "folded_item_count": len(folded_items),
    }


def normalize_period_month(period_month):
    """将 YYYYMM 或 YYYY-MM 规范化为 YYYY-MM。"""
    p = str(period_month or "").strip()
    if len(p) == 6 and p.isdigit():
        return f"{p[:4]}-{p[4:]}"
    if len(p) == 7 and "-" in p:
        return p
    return today()[:7]


def normalize_period_range(period_month=None, end_month=None):
    """
    解析单月或跨月区间（支持 period_month='YYYY-MM~YYYY-MM' 或 start/end 双参），
    返回 (start_month, end_month, start_date, end_date, is_range, period_label)。
    """
    raw = str(period_month or "").strip()
    if "~" in raw and not end_month:
        parts = [p.strip() for p in raw.split("~", 1)]
        start_p = normalize_period_month(parts[0])
        end_p = normalize_period_month(parts[1] if len(parts) > 1 and parts[1] else parts[0])
    else:
        start_p = normalize_period_month(raw)
        end_p = normalize_period_month(end_month) if end_month else start_p

    if end_p < start_p:
        start_p, end_p = end_p, start_p

    ey, em = end_p.split("-")[:2]
    last_day = calendar.monthrange(int(ey), int(em))[1]
    start_date = f"{start_p}-01"
    end_date = f"{end_p}-{last_day:02d}"
    is_range = start_p != end_p
    period_label = f"{start_p}~{end_p}" if is_range else start_p
    return start_p, end_p, start_date, end_date, is_range, period_label


BILLING_VOUCHER_TYPE_LABELS = {
    "Reimbursement Request": "整算单",
    "Purchase Invoice": "采购发票",
    "Payment Entry": "收付款单",
    "Journal Entry": "日记账凭证",
    "Contra Entry": "内部互转",
    "Cash Entry": "日记账凭证",
    "Bank Entry": "日记账凭证",
    "Sales Invoice": "销售发票",
    "Hardware Summary": "五金汇总",
}


def voucher_type_label(voucher_type):
    """将凭证英文类型映射为标准中文标签。"""
    vt = str(voucher_type or "").strip()
    return BILLING_VOUCHER_TYPE_LABELS.get(vt, vt or "-")


def get_user_fullname_map(owners):
    """批量将系统账号映射为真实中文姓名。"""
    clean_owners = sorted({str(o).strip() for o in (owners or []) if o})
    if not clean_owners:
        return {}
    rows = frappe.get_all(
        "User",
        filters={"name": ["in", clean_owners]},
        fields=["name", "full_name"],
    )
    out = {}
    for row in rows:
        name = row.get("name")
        full_name = (row.get("full_name") or "").strip()
        if name == "Administrator" or not full_name:
            out[name] = "系统管理员" if name == "Administrator" else str(name).split("@")[0]
        elif "@" in full_name and "." in full_name:
            out[name] = full_name.split("@")[0]
        else:
            out[name] = full_name
    return out


def get_company_billing_accounts(company):
    """动态扫描指定公司下所有启用中的现金与银行叶子科目，严格按科目名称字母序排列。"""
    rows = frappe.get_all(
        "Account",
        filters={
            "company": company,
            "account_type": ["in", ["Cash", "Bank"]],
            "is_group": 0,
            "disabled": 0,
        },
        fields=["name", "account_name", "account_type", "parent_account"],
        order_by="account_name asc, name asc",
    )
    accounts = [
        {
            "account": row.get("name"),
            "account_name": (row.get("account_name") or row.get("name") or "").strip(),
            "account_type": row.get("account_type") or "Cash",
            "parent_account": row.get("parent_account") or "",
        }
        for row in rows
        if row.get("name")
    ]
    accounts.sort(key=lambda a: (a["account_name"], a["account"]))
    return accounts


def get_company_expense_accounts(company):
    """动态扫描指定公司下所有启用中的费用叶子科目，按科目名称字母序排列。"""
    rows = frappe.get_all(
        "Account",
        filters={
            "company": company,
            "root_type": "Expense",
            "is_group": 0,
            "disabled": 0,
        },
        fields=["name", "account_name", "account_type"],
        order_by="account_name asc, name asc",
    )
    accounts = [
        {
            "account": row.get("name"),
            "account_name": (row.get("account_name") or row.get("name") or "").strip(),
            "account_type": row.get("account_type") or "",
        }
        for row in rows
        if row.get("name")
    ]
    accounts.sort(key=lambda a: (a["account_name"], a["account"]))
    return accounts


def get_company_income_contra_accounts(company):
    """动态扫描指定公司下可用于外部收入贷方的真实叶子科目（Income / Receivable / Liability / Temporary）。"""
    rows = frappe.get_all(
        "Account",
        filters={
            "company": company,
            "is_group": 0,
            "disabled": 0,
        },
        fields=["name", "account_name", "account_type", "root_type"],
        order_by="account_name asc, name asc",
    )
    accounts = []
    for row in rows:
        name = (row.get("name") or "").strip()
        if not name:
            continue
        acc_type = (row.get("account_type") or "").strip()
        root_type = (row.get("root_type") or "").strip()
        if acc_type in ("Cash", "Bank"):
            continue
        if root_type in ("Income", "Liability") or acc_type in ("Receivable", "Temporary"):
            accounts.append({
                "account": name,
                "account_name": (row.get("account_name") or name).strip(),
                "account_type": acc_type,
                "root_type": root_type,
            })

    def _sort_key(item):
        if item["root_type"] == "Income":
            prio = 0
        elif item["account_type"] == "Receivable":
            prio = 1
        elif item["root_type"] == "Liability":
            prio = 2
        else:
            prio = 3
        return (prio, item["account_name"], item["account"])

    accounts.sort(key=_sort_key)
    return accounts


def _assert_billing_period_unlocked(company, posting_date):
    """校验记账日期所属账期是否已核定封账；已核定月份禁止新增记账或互转/收入。"""
    p_date = str(posting_date or today())[:10]
    period = normalize_period_month(p_date[:7])
    closing_name = f"INV-CLOSE-{company}-{period}"
    if frappe.db.exists("Monthly Invoice Closing", closing_name):
        status = frappe.db.get_value("Monthly Invoice Closing", closing_name, "status")
        if status == "已核定":
            frappe.throw(_("账期【{0}】已核定封账，禁止新增记账或资金互转/收入。").format(period))


def resolve_company_cash_bank_account(company, preferred=None):
    """将前端/配置传入的科目或简称解析为公司下真实存在的现金/银行叶子科目。"""
    accounts = get_company_billing_accounts(company)
    if not accounts:
        return None
    target = str(preferred or "").strip()
    if target:
        for acc in accounts:
            if acc["account"] == target or acc["account_name"] == target:
                return acc
        alias_keywords = [target]
        if "孟祥山" in target:
            alias_keywords.append("孟祥山")
        elif "无票" in target:
            alias_keywords.append("无票")
        elif "其他" in target:
            alias_keywords.append("其他")
        elif "农行" in target or "银行" in target:
            alias_keywords.extend(["农行", "银行"])
        elif "现金" in target:
            alias_keywords.append("现金")
        for kw in alias_keywords:
            for acc in accounts:
                if kw in acc["account_name"] or kw in acc["account"]:
                    return acc
        if "银行" in target:
            for acc in accounts:
                if acc["account_type"] == "Bank":
                    return acc
        if "现金" in target:
            for acc in accounts:
                if acc["account_type"] == "Cash":
                    return acc
    return accounts[0]


def resolve_company_default_expense_account(company, preferred=None):
    """将费用科目名称解析为公司下真实存在的费用叶子科目。"""
    accounts = get_company_expense_accounts(company)
    if not accounts:
        return None
    target = str(preferred or "").strip()
    if target:
        for acc in accounts:
            if acc["account"] == target or acc["account_name"] == target:
                return acc
        for acc in accounts:
            if target in acc["account_name"] or target in acc["account"]:
                return acc
    for default_kw in ("杂项费用", "Miscellaneous Expenses", "行政费用", "Administrative Expenses"):
        for acc in accounts:
            if default_kw in acc["account_name"] or default_kw in acc["account"]:
                return acc
    return accounts[0]


def create_billing_journal_entry(
    company,
    posting_date,
    paid_from_account,
    expense_account,
    amount,
    rr_name="",
    remark_text="",
):
    """创建并过账标准日记账凭证，由 ERPNext 原生生成总账分录。"""
    amt = flt(amount, 2)
    if amt <= 0:
        frappe.throw(_("凭证金额必须大于 0。"))
    assert_company_access(company)

    paid_from_company, paid_from_type, paid_from_group = frappe.db.get_value(
        "Account", paid_from_account, ["company", "account_type", "is_group"]
    ) or (None, None, 1)
    if paid_from_company != company or cint(paid_from_group) or paid_from_type not in ("Cash", "Bank"):
        frappe.throw(_("所选付款账户不属于当前公司或不是有效的现金/银行叶子科目。"))

    exp_company, exp_group = frappe.db.get_value(
        "Account", expense_account, ["company", "is_group"]
    ) or (None, 1)
    if exp_company != company or cint(exp_group):
        frappe.throw(_("所选费用科目不属于当前公司或不是有效的叶子科目。"))

    je = frappe.new_doc("Journal Entry")
    je.voucher_type = "Journal Entry"
    je.company = company
    je.posting_date = str(posting_date or today())
    if rr_name:
        je.cheque_no = rr_name
        je.cheque_date = je.posting_date
    je.user_remark = str(remark_text or rr_name or "工作台快捷记账").strip()
    je.append("accounts", {
        "account": expense_account,
        "debit_in_account_currency": amt,
        "credit_in_account_currency": 0.0,
        "user_remark": je.user_remark,
    })
    je.append("accounts", {
        "account": paid_from_account,
        "debit_in_account_currency": 0.0,
        "credit_in_account_currency": amt,
        "user_remark": je.user_remark,
    })
    je.insert()
    je.submit()
    return je.name


def format_payment_ratio_label(paid_amt, total_amt):
    """计算部分付款比例标签，如 50%款；全额付清返回空字符串。"""
    paid = flt(paid_amt)
    total = flt(total_amt)
    if total <= 0.01 or paid <= 0.0 or paid >= total - 0.01:
        return ""
    pct = (paid / total) * 100.0
    if abs(pct - round(pct)) < 0.05:
        pct_str = str(int(round(pct)))
    else:
        pct_str = f"{pct:.1f}".rstrip("0").rstrip(".")
    return f"{pct_str}%款"


_SYSTEM_BILLING_REMARK_PREFIXES = (
    "整算付款出账（",
    "整算付款出账(",
    "报销整算单快捷付款：",
    "报销整算单快捷付款:",
    "自办电汇付款",
    "采购发票对公电汇结算",
    "对公电汇_",
    "无票供应商自动开票",
    "原票销方：",
    "原票销方:",
    "常态固定支出自动入账：",
)
_ERPNEXT_DEFAULT_PE_REMARK_RE = re.compile(r"^Amount\b.*\bpaid\b", re.I)


def _meta_has_field(doctype, fieldname):
    try:
        return bool(frappe.get_meta(doctype).has_field(fieldname))
    except Exception:
        return False


def _clean_business_remark(raw_val, *, filter_system=True):
    """Normalize remark text and strip auto-generated payment/invoice boilerplate when requested."""
    text = str(raw_val or "").strip()
    if not text:
        return ""
    if "<" in text and ">" in text:
        text = strip_html(text).strip()
    text = re.sub(r"\s+", " ", text).strip()
    if text in ("", "-", "无备注"):
        return ""
    if filter_system:
        if text.lower() == "no remarks":
            return ""
        if any(text.startswith(prefix) for prefix in _SYSTEM_BILLING_REMARK_PREFIXES):
            return ""
        if _ERPNEXT_DEFAULT_PE_REMARK_RE.match(text):
            return ""
    return text


def _extract_doc_item_remark(row, extra_spec=""):
    """Extract business remark from a procurement item row (custom_line_remark first, then non-redundant description)."""
    if not row:
        return ""
    line_remark = _clean_business_remark(row.get("custom_line_remark"), filter_system=False)
    if line_remark:
        return line_remark

    raw_desc = _clean_business_remark(row.get("description"), filter_system=False)
    if not raw_desc:
        return ""
    item_name = str(row.get("item_name") or "").strip()
    item_code = str(row.get("item_code") or "").strip()
    spec_model = str(row.get("custom_spec_model") or extra_spec or "").strip()
    if raw_desc in (item_name, item_code, spec_model):
        return ""
    if raw_desc.startswith(("规格:", "规格：", "规格型号:", "规格型号：")):
        return ""
    return raw_desc


def _build_upstream_remark_context(all_linked_pis, rr_items_map, pe_po_refs=None):
    """Batch-load PI -> PR -> PO -> MR item and header remarks without N+1 queries."""
    pi_names = set(all_linked_pis or [])
    for items in (rr_items_map or {}).values():
        for it in items:
            if it.get("source_pi"):
                pi_names.add(str(it.get("source_pi")).strip())
    pi_names_list = sorted({p for p in pi_names if p})

    pi_items_by_parent = {}
    pi_items_by_name = {}
    pr_item_ids = set()
    pr_doc_names = set()
    po_item_ids = set()
    po_doc_names = set(po for pos in (pe_po_refs or {}).values() for po in pos if po)

    if pi_names_list:
        pii_fields = [
            "name", "parent", "item_code", "item_name", "description",
            "qty", "uom", "rate", "amount", "net_amount",
            "purchase_receipt", "pr_detail", "purchase_order", "po_detail",
        ]
        if _meta_has_field("Purchase Invoice Item", "custom_line_remark"):
            pii_fields.append("custom_line_remark")
        if _meta_has_field("Purchase Invoice Item", "custom_spec_model"):
            pii_fields.append("custom_spec_model")
        for pii in frappe.get_all(
            "Purchase Invoice Item",
            filters={"parent": ["in", pi_names_list]},
            fields=pii_fields,
            order_by="parent asc, idx asc",
        ):
            pi_items_by_parent.setdefault(pii.parent, []).append(pii)
            pi_items_by_name[pii.name] = pii
            if pii.get("pr_detail"):
                pr_item_ids.add(pii.pr_detail)
            if pii.get("purchase_receipt"):
                pr_doc_names.add(pii.purchase_receipt)
            if pii.get("po_detail"):
                po_item_ids.add(pii.po_detail)
            if pii.get("purchase_order"):
                po_doc_names.add(pii.purchase_order)

    pri_by_name = {}
    pri_by_parent_item = {}
    pr_header_remarks = {}
    mr_item_ids = set()
    mr_doc_names = set()
    if pr_item_ids or pr_doc_names:
        pri_fields = [
            "name", "parent", "item_code", "item_name", "description",
            "purchase_order", "purchase_order_item",
            "material_request", "material_request_item",
        ]
        if _meta_has_field("Purchase Receipt Item", "custom_line_remark"):
            pri_fields.append("custom_line_remark")
        if _meta_has_field("Purchase Receipt Item", "custom_spec_model"):
            pri_fields.append("custom_spec_model")
        pri_filters = (
            {"parent": ["in", sorted(pr_doc_names)]}
            if pr_doc_names
            else {"name": ["in", sorted(pr_item_ids)]}
        )
        for pri in frappe.get_all(
            "Purchase Receipt Item",
            filters=pri_filters,
            fields=pri_fields,
            order_by="parent asc, idx asc",
        ):
            pri_by_name[pri.name] = pri
            if pri.get("item_code"):
                pri_by_parent_item.setdefault((pri.parent, pri.item_code), pri)
            if pri.get("purchase_order_item"):
                po_item_ids.add(pri.purchase_order_item)
            if pri.get("purchase_order"):
                po_doc_names.add(pri.purchase_order)
            if pri.get("material_request_item"):
                mr_item_ids.add(pri.material_request_item)
            if pri.get("material_request"):
                mr_doc_names.add(pri.material_request)
        if pr_doc_names and _meta_has_field("Purchase Receipt", "remarks"):
            for pr_doc in frappe.get_all(
                "Purchase Receipt",
                filters={"name": ["in", sorted(pr_doc_names)]},
                fields=["name", "remarks"],
            ):
                rem = _clean_business_remark(pr_doc.get("remarks"), filter_system=True)
                if rem:
                    pr_header_remarks[pr_doc.name] = rem

    poi_by_name = {}
    poi_by_parent = {}
    poi_by_parent_item = {}
    po_header_remarks = {}
    if po_item_ids or po_doc_names:
        poi_fields = [
            "name", "parent", "item_code", "item_name", "description",
            "material_request", "material_request_item",
        ]
        if _meta_has_field("Purchase Order Item", "custom_line_remark"):
            poi_fields.append("custom_line_remark")
        if _meta_has_field("Purchase Order Item", "custom_spec_model"):
            poi_fields.append("custom_spec_model")
        poi_rows = []
        if po_doc_names:
            poi_rows.extend(frappe.get_all(
                "Purchase Order Item",
                filters={"parent": ["in", sorted(po_doc_names)]},
                fields=poi_fields,
                order_by="parent asc, idx asc",
            ))
        remaining_po_items = sorted(i for i in po_item_ids if i not in {r.name for r in poi_rows})
        if remaining_po_items:
            poi_rows.extend(frappe.get_all(
                "Purchase Order Item",
                filters={"name": ["in", remaining_po_items]},
                fields=poi_fields,
                order_by="parent asc, idx asc",
            ))
        for poi in poi_rows:
            poi_by_name[poi.name] = poi
            poi_by_parent.setdefault(poi.parent, []).append(poi)
            if poi.get("item_code"):
                poi_by_parent_item.setdefault((poi.parent, poi.item_code), poi)
            if poi.get("material_request_item"):
                mr_item_ids.add(poi.material_request_item)
            if poi.get("material_request"):
                mr_doc_names.add(poi.material_request)
        if po_doc_names and _meta_has_field("Purchase Order", "remarks"):
            for po_doc in frappe.get_all(
                "Purchase Order",
                filters={"name": ["in", sorted(po_doc_names)]},
                fields=["name", "remarks"],
            ):
                rem = _clean_business_remark(po_doc.get("remarks"), filter_system=True)
                if rem:
                    po_header_remarks[po_doc.name] = rem

    mri_by_name = {}
    mri_by_parent_item = {}
    mr_header_remarks = {}
    if mr_item_ids or mr_doc_names:
        mri_fields = ["name", "parent", "item_code", "item_name", "description"]
        if _meta_has_field("Material Request Item", "custom_line_remark"):
            mri_fields.append("custom_line_remark")
        if _meta_has_field("Material Request Item", "custom_spec_model"):
            mri_fields.append("custom_spec_model")
        mri_rows = []
        if mr_doc_names:
            mri_rows.extend(frappe.get_all(
                "Material Request Item",
                filters={"parent": ["in", sorted(mr_doc_names)]},
                fields=mri_fields,
                order_by="parent asc, idx asc",
            ))
        remaining_mr_items = sorted(i for i in mr_item_ids if i not in {r.name for r in mri_rows})
        if remaining_mr_items:
            mri_rows.extend(frappe.get_all(
                "Material Request Item",
                filters={"name": ["in", remaining_mr_items]},
                fields=mri_fields,
                order_by="parent asc, idx asc",
            ))
        for mri in mri_rows:
            mri_by_name[mri.name] = mri
            if mri.get("item_code"):
                mri_by_parent_item.setdefault((mri.parent, mri.item_code), mri)
        if mr_doc_names and _meta_has_field("Material Request", "remarks"):
            for mr_doc in frappe.get_all(
                "Material Request",
                filters={"name": ["in", sorted(mr_doc_names)]},
                fields=["name", "remarks"],
            ):
                rem = _clean_business_remark(mr_doc.get("remarks"), filter_system=True)
                if rem:
                    mr_header_remarks[mr_doc.name] = rem

    return {
        "pi_items_by_parent": pi_items_by_parent,
        "pi_items_by_name": pi_items_by_name,
        "pri_by_name": pri_by_name,
        "pri_by_parent_item": pri_by_parent_item,
        "pr_header_remarks": pr_header_remarks,
        "poi_by_name": poi_by_name,
        "poi_by_parent": poi_by_parent,
        "poi_by_parent_item": poi_by_parent_item,
        "po_header_remarks": po_header_remarks,
        "mri_by_name": mri_by_name,
        "mri_by_parent_item": mri_by_parent_item,
        "mr_header_remarks": mr_header_remarks,
    }


def _resolve_chain_remark_from_poi(ctx, poi):
    """Resolve remark from Purchase Order Item -> Material Request Item."""
    if not poi:
        return ""
    rem = _extract_doc_item_remark(poi)
    if rem:
        return rem
    mri = ctx["mri_by_name"].get(poi.get("material_request_item"))
    if not mri and poi.get("material_request") and poi.get("item_code"):
        mri = ctx["mri_by_parent_item"].get((poi.get("material_request"), poi.get("item_code")))
    return _extract_doc_item_remark(mri) if mri else ""


def _resolve_chain_remark_from_pri(ctx, pri):
    """Resolve remark from Purchase Receipt Item -> Purchase Order Item -> Material Request Item."""
    if not pri:
        return ""
    rem = _extract_doc_item_remark(pri)
    if rem:
        return rem
    poi = ctx["poi_by_name"].get(pri.get("purchase_order_item"))
    if not poi and pri.get("purchase_order") and pri.get("item_code"):
        poi = ctx["poi_by_parent_item"].get((pri.get("purchase_order"), pri.get("item_code")))
    if poi:
        rem = _resolve_chain_remark_from_poi(ctx, poi)
        if rem:
            return rem
    mri = ctx["mri_by_name"].get(pri.get("material_request_item"))
    if not mri and pri.get("material_request") and pri.get("item_code"):
        mri = ctx["mri_by_parent_item"].get((pri.get("material_request"), pri.get("item_code")))
    return _extract_doc_item_remark(mri) if mri else ""


def _resolve_chain_remark_from_pii(ctx, pii):
    """Resolve remark from Purchase Invoice Item -> Purchase Receipt Item -> Purchase Order Item -> Material Request Item."""
    if not pii:
        return ""
    rem = _extract_doc_item_remark(pii)
    if rem:
        return rem
    pri = ctx["pri_by_name"].get(pii.get("pr_detail"))
    if not pri and pii.get("purchase_receipt") and pii.get("item_code"):
        pri = ctx["pri_by_parent_item"].get((pii.get("purchase_receipt"), pii.get("item_code")))
    if pri:
        rem = _resolve_chain_remark_from_pri(ctx, pri)
        if rem:
            return rem
    poi = ctx["poi_by_name"].get(pii.get("po_detail"))
    if not poi and pii.get("purchase_order") and pii.get("item_code"):
        poi = ctx["poi_by_parent_item"].get((pii.get("purchase_order"), pii.get("item_code")))
    return _resolve_chain_remark_from_poi(ctx, poi) if poi else ""


def _resolve_rr_item_own_remark(rr_doc, rr_item):
    """Extract business remark from a Reimbursement Invoice Item (handling legacy recurring expense rows safely)."""
    if not rr_item:
        return ""
    line_rem = _clean_business_remark(rr_item.get("custom_line_remark"), filter_system=False)
    rr_title = str((rr_doc or {}).get("title") or "")
    if rr_title.startswith("【固定支出】"):
        desc_rem = _clean_business_remark(rr_item.get("description"), filter_system=False)
        if desc_rem and (not line_rem or " - " in line_rem):
            return desc_rem
    return line_rem


def _resolve_row_business_remark(
    ctx,
    *,
    linked_rr=None,
    rr_items=None,
    linked_pis=None,
    linked_pos=None,
    pi_info_map=None,
):
    """Resolve deduplicated business remarks along RR -> PI -> PR -> PO -> MR for a ledger entry."""
    rr_items = rr_items or []
    linked_pis = linked_pis or []
    linked_pos = linked_pos or []
    pi_info_map = pi_info_map or {}

    by_pii_name = {}
    by_pi_item_name = {}
    by_pi_name = {}
    for it in rr_items:
        spii = str(it.get("source_pi_item") or "").strip()
        spi = str(it.get("source_pi") or "").strip()
        iname = str(it.get("item_name") or "").strip()
        if spii:
            by_pii_name[spii] = it
        if spi and iname:
            by_pi_item_name.setdefault((spi, iname), []).append(it)
        if spi:
            by_pi_name.setdefault(spi, []).append(it)

    unique_remarks = []

    def _add_rem(val):
        clean = _clean_business_remark(val, filter_system=False)
        if clean and clean not in unique_remarks:
            unique_remarks.append(clean)

    # 1. Primary path: payment references Purchase Invoices
    if linked_pis:
        for pi_name in linked_pis:
            pi_items = ctx["pi_items_by_parent"].get(pi_name, [])
            if pi_items:
                for pii in pi_items:
                    matched_rr_it = by_pii_name.get(pii.name)
                    if not matched_rr_it and pii.get("item_name"):
                        cand_list = by_pi_item_name.get((pi_name, str(pii.get("item_name")).strip()))
                        if cand_list:
                            matched_rr_it = cand_list[0]
                    if not matched_rr_it:
                        pi_rr_list = by_pi_name.get(pi_name) or []
                        if len(pi_rr_list) == 1:
                            matched_rr_it = pi_rr_list[0]
                    rem = _resolve_rr_item_own_remark(linked_rr, matched_rr_it)
                    if not rem:
                        rem = _resolve_chain_remark_from_pii(ctx, pii)
                    _add_rem(rem)
            else:
                for it in by_pi_name.get(pi_name, []):
                    _add_rem(_resolve_rr_item_own_remark(linked_rr, it))

    # 2. Reimbursement Request without linked_pis on the voucher (e.g., Journal Entry / cash direct)
    if not unique_remarks and rr_items:
        for it in rr_items:
            rem = _resolve_rr_item_own_remark(linked_rr, it)
            if not rem and it.get("source_pi_item"):
                pii = ctx["pi_items_by_name"].get(it.get("source_pi_item"))
                rem = _resolve_chain_remark_from_pii(ctx, pii)
            elif not rem and it.get("source_pi"):
                for pii in ctx["pi_items_by_parent"].get(it.get("source_pi"), []):
                    if not it.get("item_name") or str(pii.get("item_name") or "").strip() == str(it.get("item_name")).strip():
                        rem = _resolve_chain_remark_from_pii(ctx, pii)
                        if rem:
                            break
            _add_rem(rem)

    # 3. Direct Purchase Order payment (advance payment without Purchase Invoice)
    if not unique_remarks and linked_pos:
        for po_name in linked_pos:
            for poi in ctx["poi_by_parent"].get(po_name, []):
                _add_rem(_resolve_chain_remark_from_poi(ctx, poi))

    # 4. Header-level non-system fallback along RR -> PI -> PR -> PO -> MR
    if not unique_remarks:
        if linked_rr and linked_rr.get("remarks"):
            _add_rem(_clean_business_remark(linked_rr.get("remarks"), filter_system=True))
        if not unique_remarks:
            for pi_name in linked_pis:
                _add_rem(_clean_business_remark(pi_info_map.get(pi_name, {}).get("remarks"), filter_system=True))
                for pii in ctx["pi_items_by_parent"].get(pi_name, []):
                    if pii.get("purchase_receipt"):
                        _add_rem(ctx["pr_header_remarks"].get(pii.get("purchase_receipt")))
                    if pii.get("purchase_order"):
                        _add_rem(ctx["po_header_remarks"].get(pii.get("purchase_order")))
        if not unique_remarks:
            for po_name in linked_pos:
                _add_rem(ctx["po_header_remarks"].get(po_name))

    return "、".join(unique_remarks)


def append_payment_ratio_remark(remark, ratio_label):
    """将部分付款比例标签（如 50%款）规范拼接至备注栏。"""
    base = str(remark or "").strip()
    ratio = str(ratio_label or "").strip()
    if not ratio:
        return base or "-"
    if not base or base == "-":
        return ratio
    if ratio in base:
        return base
    return f"{base}（{ratio}）"


def _allocate_line_amounts(total_amount, weights):
    """Allocate total_amount proportionally across item weights, absorbing rounding delta on the final item."""
    count = len(weights or [])
    target = flt(total_amount, 2)
    if count <= 0:
        return []
    if count == 1:
        return [target]

    clean_weights = [max(0.0, flt(w)) for w in weights]
    weight_sum = sum(clean_weights)
    if weight_sum > 0:
        if abs(target - weight_sum) < 0.01:
            allocated = [flt(w, 2) for w in clean_weights[:-1]]
        else:
            allocated = [flt(target * w / weight_sum, 2) for w in clean_weights[:-1]]
    else:
        even = flt(target / count, 2)
        allocated = [even for _ in range(count - 1)]
    last_amt = flt(target - sum(allocated), 2)
    allocated.append(last_amt)
    return allocated


def _match_pii_for_rr_item(ctx, pi_name, rr_item, rr_idx=0, rr_total=0, pi_items=None):
    """Find matching Purchase Invoice Item for a Reimbursement Invoice Item without cross-contaminating specs/remarks."""
    pi_items = pi_items or ctx["pi_items_by_parent"].get(pi_name, [])
    spii = str(rr_item.get("source_pi_item") or "").strip()
    if spii:
        for pii in pi_items:
            if pii.name == spii:
                return pii
        if spii in ctx["pi_items_by_name"]:
            return ctx["pi_items_by_name"][spii]

    iname = str(rr_item.get("item_name") or "").strip()
    ramt = flt(rr_item.get("amount"))
    if rr_total > 0 and len(pi_items) == rr_total and 0 <= rr_idx < len(pi_items):
        cand = pi_items[rr_idx]
        if not iname or str(cand.get("item_name") or "").strip() == iname:
            return cand

    exact_matches = [
        pii for pii in pi_items
        if (not iname or str(pii.get("item_name") or "").strip() == iname)
        and (ramt <= 0 or abs(flt(pii.get("amount")) - ramt) < 0.02)
    ]
    if exact_matches:
        return exact_matches[0]

    name_matches = [pii for pii in pi_items if iname and str(pii.get("item_name") or "").strip() == iname]
    return name_matches[0] if len(name_matches) == 1 else None


def _extract_qty_uom_rate(row, fallback_pii=None, item_uom_map=None):
    """Extract qty, uom, and tax-inclusive unit price from an RR or PI item row."""
    if not row:
        return None, "", None
    qty_raw = flt(row.get("qty"))
    qty_val = qty_raw if qty_raw > 0 else None
    uom_val = (
        (row.get("uom") or "").strip()
        or ((fallback_pii.get("uom") or "").strip() if fallback_pii else "")
        or (item_uom_map or {}).get(str(row.get("item_name") or "").strip(), "")
        or ""
    )
    amt_val = flt(row.get("amount")) or flt(row.get("net_amount"))
    rate_raw = flt(row.get("rate"))
    if qty_val and qty_val > 0:
        if amt_val > 0 and abs(rate_raw * qty_val - amt_val) > 0.05:
            unit_price = flt(amt_val / qty_val, 2)
        elif rate_raw > 0:
            unit_price = rate_raw
        elif amt_val > 0:
            unit_price = flt(amt_val / qty_val, 2)
        else:
            unit_price = None
    else:
        unit_price = rate_raw if rate_raw > 0 else None
    return qty_val, uom_val, unit_price


def _build_voucher_item_breakdowns(
    ctx,
    *,
    linked_pis,
    linked_rr,
    rr_items,
    pi_info_map,
    expense_val,
    allow_rr_direct_split=False,
    item_uom_map=None,
):
    """Expand a payment/journal voucher into per-item breakdown rows while preserving exact total amount."""
    if not expense_val:
        return []

    raw_items = []
    if linked_pis:
        rr_by_pi = {}
        for r_it in (rr_items or []):
            spi = str(r_it.get("source_pi") or "").strip()
            if spi:
                rr_by_pi.setdefault(spi, []).append(r_it)

        for pi_name in linked_pis:
            p_info = pi_info_map.get(pi_name, {})
            pi_items = ctx["pi_items_by_parent"].get(pi_name, [])
            rr_for_pi = rr_by_pi.get(pi_name, [])
            pi_bno = (p_info.get("bill_no") or "").strip()
            pi_sup = (p_info.get("supplier") or "").strip()

            if rr_for_pi:
                for r_idx, r_it in enumerate(rr_for_pi):
                    matched_pii = _match_pii_for_rr_item(
                        ctx, pi_name, r_it, rr_idx=r_idx, rr_total=len(rr_for_pi), pi_items=pi_items
                    )
                    iname = str(r_it.get("item_name") or (matched_pii.get("item_name") if matched_pii else "") or "").strip()
                    spec = sanitize_spec_text(r_it.get("description"), iname)
                    rem = _resolve_rr_item_own_remark(linked_rr, r_it)
                    if not rem and matched_pii:
                        rem = _resolve_chain_remark_from_pii(ctx, matched_pii)
                    base_amt = flt(r_it.get("amount")) or (flt(matched_pii.get("amount")) if matched_pii else 0.0)
                    qty_val, uom_val, unit_price = _extract_qty_uom_rate(
                        r_it, fallback_pii=matched_pii, item_uom_map=item_uom_map
                    )
                    raw_items.append({
                        "pi_name": pi_name,
                        "item_name": iname,
                        "specification": spec,
                        "qty": qty_val,
                        "uom": uom_val,
                        "unit_price": unit_price,
                        "remark": rem,
                        "base_amount": base_amt,
                        "bill_no": (r_it.get("invoice_no") or "").strip() or pi_bno,
                        "supplier": (r_it.get("supplier") or "").strip() or pi_sup,
                        "source_tax_invoice": (r_it.get("source_tax_invoice") or "").strip(),
                    })
            elif pi_items:
                rr_by_pii_name = {
                    str(r.get("source_pi_item") or "").strip(): r
                    for r in rr_for_pi
                    if r.get("source_pi_item")
                }
                single_rr = rr_for_pi[0] if len(rr_for_pi) == 1 else None
                for pii in pi_items:
                    matched_r = rr_by_pii_name.get(pii.name)
                    iname = str(pii.get("item_name") or "").strip()
                    spec = sanitize_spec_text(pii.get("description"), iname)
                    rem = _resolve_rr_item_own_remark(linked_rr, matched_r) if matched_r else ""
                    if not rem:
                        rem = _resolve_chain_remark_from_pii(ctx, pii)
                    if not rem and single_rr:
                        rem = _resolve_rr_item_own_remark(linked_rr, single_rr)
                    base_amt = flt(pii.get("amount")) or flt(pii.get("net_amount"))
                    qty_val, uom_val, unit_price = _extract_qty_uom_rate(
                        pii, fallback_pii=None, item_uom_map=item_uom_map
                    )
                    raw_items.append({
                        "pi_name": pi_name,
                        "item_name": iname,
                        "specification": spec,
                        "qty": qty_val,
                        "uom": uom_val,
                        "unit_price": unit_price,
                        "remark": rem,
                        "base_amount": base_amt,
                        "bill_no": ((matched_r.get("invoice_no") or "").strip() if matched_r else "") or pi_bno,
                        "supplier": ((matched_r.get("supplier") or "").strip() if matched_r else "") or pi_sup,
                        "source_tax_invoice": ((matched_r.get("source_tax_invoice") or "").strip() if matched_r else ""),
                    })
    elif allow_rr_direct_split and rr_items and len(rr_items) > 1:
        for r_it in rr_items:
            iname = str(r_it.get("item_name") or "").strip()
            spec = sanitize_spec_text(r_it.get("description"), iname)
            rem = _resolve_rr_item_own_remark(linked_rr, r_it)
            if not rem and r_it.get("source_pi_item") and r_it.get("source_pi_item") in ctx["pi_items_by_name"]:
                rem = _resolve_chain_remark_from_pii(ctx, ctx["pi_items_by_name"][r_it.get("source_pi_item")])
            qty_val, uom_val, unit_price = _extract_qty_uom_rate(
                r_it, fallback_pii=None, item_uom_map=item_uom_map
            )
            raw_items.append({
                "pi_name": (r_it.get("source_pi") or "").strip(),
                "item_name": iname,
                "specification": spec,
                "qty": qty_val,
                "uom": uom_val,
                "unit_price": unit_price,
                "remark": rem,
                "base_amount": flt(r_it.get("amount")),
                "bill_no": (r_it.get("invoice_no") or "").strip(),
                "supplier": (r_it.get("supplier") or "").strip(),
                "source_tax_invoice": (r_it.get("source_tax_invoice") or "").strip(),
            })

    if not raw_items:
        return []

    allocations = _allocate_line_amounts(expense_val, [it["base_amount"] for it in raw_items])
    for it, amt in zip(raw_items, allocations):
        it["allocated_amount"] = amt
    return raw_items
    lbl = str(ratio_label or "").strip()
    base = str(remark or "").strip()
    if not lbl:
        return base or "-"
    if not base or base == "-":
        return lbl
    if lbl in base:
        return base
    return f"{base}（{lbl}）"


def _matches_hardware_supplier(supplier_name, active_rules):
    """判断供应商是否命中已启用的五金归集供应商规则。"""
    sup = str(supplier_name or "").strip()
    if not sup or not active_rules:
        return False
    sup_lower = sup.lower()
    for rule in active_rules:
        target_sup = str(rule.get("supplier") or "").strip()
        keyword = str(rule.get("remarks") or "").strip()
        if not keyword:
            exp_name = str(rule.get("expense_name") or "").strip()
            keyword = exp_name[5:].strip() if exp_name.startswith("五金归集-") else exp_name
        if target_sup and sup == target_sup:
            return True
        if keyword and keyword.lower() in sup_lower:
            return True
    return False


def build_company_account_ledgers(
    company,
    start_p,
    end_p,
    start_date,
    end_date,
    enable_hardware_summary=False,
):
    """
    基于公司全量启用中的现金/银行叶子科目与会计总账分录构建各账户四柱明细账。
    所有账户统一严格读取会计总账分录（按真实实付/实收金额入账），并穿透整算单（报销单）
    与采购发票补全项目、规格、发票号、对方公司及部分付款比例（如 50%款）。
    """
    accounts = get_company_billing_accounts(company)
    expense_accounts = get_company_expense_accounts(company)
    income_contra_accounts = get_company_income_contra_accounts(company)
    company_all_account_names = set(frappe.get_all("Account", filters={"company": company}, pluck="name"))
    company_abbr = (frappe.db.get_value("Company", company, "abbr") or "").strip()
    if not accounts:
        return {
            "accounts": [],
            "expense_accounts": expense_accounts,
            "income_contra_accounts": income_contra_accounts,
            "hardware_rows": [],
            "hardware_total": 0.0,
            "hardware_count": 0,
            "excluded_unlinked_expenses": [],
            "excluded_unlinked_count": 0,
            "excluded_unlinked_amount": 0.0,
        }

    acct_names_tuple = tuple(a["account"] for a in accounts)

    # 1. 各账户期初结存（汇总起始日期之前所有已过账总账分录）
    opening_rows = frappe.db.sql(
        """
        SELECT account, COALESCE(SUM(debit - credit), 0.0) AS bal
        FROM `tabGL Entry`
        WHERE company = %s
          AND account IN %s
          AND posting_date < %s
          AND is_cancelled = 0
          AND docstatus = 1
        GROUP BY account
        """,
        (company, acct_names_tuple, start_date),
        as_dict=True,
    )
    opening_map = {r["account"]: flt(r.get("bal")) for r in opening_rows}

    # 2. 本期全部总账分录（含借方流入与贷方支出）
    gl_entries = frappe.db.sql(
        """
        SELECT name, posting_date, account, party_type, party, debit, credit,
               voucher_type, voucher_no, against, remarks, owner
        FROM `tabGL Entry`
        WHERE company = %s
          AND account IN %s
          AND posting_date BETWEEN %s AND %s
          AND (debit > 0 OR credit > 0)
          AND is_cancelled = 0
          AND docstatus = 1
        ORDER BY posting_date asc, name asc
        """,
        (company, acct_names_tuple, start_date, end_date),
        as_dict=True,
    )

    # 3. 批量穿透付款单、日记账凭证、采购发票与整算单（报销单）
    pe_names = sorted({
        ge["voucher_no"]
        for ge in gl_entries
        if ge.get("voucher_type") == "Payment Entry" and ge.get("voucher_no")
    })
    je_names = sorted({
        ge["voucher_no"]
        for ge in gl_entries
        if ge.get("voucher_type") == "Journal Entry" and ge.get("voucher_no")
    })

    pe_map = {}
    pe_pi_refs = {}
    pe_po_refs = {}
    if pe_names:
        for pe in frappe.get_all(
            "Payment Entry",
            filters={"name": ["in", pe_names]},
            fields=[
                "name", "party", "party_name", "payment_type", "paid_from", "paid_to",
                "reference_no", "remarks", "owner", "paid_amount",
            ],
        ):
            pe_map[pe.name] = pe
        for per in frappe.get_all(
            "Payment Entry Reference",
            filters={"parent": ["in", pe_names], "reference_doctype": ["in", ["Purchase Invoice", "Purchase Order"]]},
            fields=["parent", "reference_doctype", "reference_name", "total_amount", "allocated_amount"],
            order_by="idx asc",
        ):
            if per.reference_doctype == "Purchase Invoice":
                pe_pi_refs.setdefault(per.parent, []).append(per.reference_name)
            elif per.reference_doctype == "Purchase Order":
                pe_po_refs.setdefault(per.parent, []).append(per.reference_name)

    je_map = {}
    je_accounts_map = {}
    je_pi_refs = {}
    if je_names:
        for je in frappe.get_all(
            "Journal Entry",
            filters={"name": ["in", je_names]},
            fields=["name", "title", "user_remark", "cheque_no", "owner", "pay_to_recd_from", "voucher_type"],
        ):
            je_map[je.name] = je
        for jea in frappe.get_all(
            "Journal Entry Account",
            filters={"parent": ["in", je_names]},
            fields=["parent", "account", "party_type", "party", "debit", "credit", "reference_type", "reference_name", "user_remark"],
            order_by="idx asc",
        ):
            je_accounts_map.setdefault(jea.parent, []).append(jea)
            if jea.get("reference_type") == "Purchase Invoice" and jea.get("reference_name"):
                je_pi_refs.setdefault(jea.parent, []).append(jea.get("reference_name"))

    all_linked_pis = sorted({
        pi
        for pis_list in list(pe_pi_refs.values()) + list(je_pi_refs.values())
        for pi in pis_list
        if pi
    })
    pi_to_rr_names = {}
    if all_linked_pis:
        for rii in frappe.get_all(
            "Reimbursement Invoice Item",
            filters={"source_pi": ["in", all_linked_pis]},
            fields=["parent", "source_pi"],
            order_by="parent asc, idx asc",
        ):
            if rii.parent and rii.source_pi:
                pi_to_rr_names.setdefault(rii.source_pi, set()).add(rii.parent)

    candidate_rrs = set()
    for pe in pe_map.values():
        ref_no = (pe.get("reference_no") or "").strip()
        if ref_no:
            candidate_rrs.add(ref_no)
    for je in je_map.values():
        chk = (je.get("cheque_no") or "").strip()
        if chk:
            candidate_rrs.add(chk)
    for je_rows in je_accounts_map.values():
        for row in je_rows:
            if row.get("reference_type") == "Reimbursement Request" and row.get("reference_name"):
                candidate_rrs.add(row.get("reference_name").strip())
    for rr_set in pi_to_rr_names.values():
        candidate_rrs.update(rr_set)

    has_collapse_field = _meta_has_field("Reimbursement Request", "custom_collapse_in_bill")
    has_fold_remark_field = _meta_has_field("Reimbursement Request", "custom_fold_remark")
    rr_fields = [
        "name", "posting_date", "title", "total_amount", "paid_amount",
        "outstanding_amount", "payment_status", "owner",
    ]
    if has_collapse_field:
        rr_fields.append("custom_collapse_in_bill")
    if has_fold_remark_field:
        rr_fields.append("custom_fold_remark")
    if _meta_has_field("Reimbursement Request", "custom_biz_mode"):
        rr_fields.append("custom_biz_mode")
    if _meta_has_field("Reimbursement Request", "remarks"):
        rr_fields.append("remarks")
    if _meta_has_field("Reimbursement Request", "custom_is_restricted_doc"):
        rr_fields.append("custom_is_restricted_doc")

    rr_map = {}
    rr_items_map = {}
    if candidate_rrs:
        for r in frappe.get_all(
            "Reimbursement Request",
            filters={"name": ["in", sorted(candidate_rrs)], "company": company, "docstatus": 1},
            fields=rr_fields,
        ):
            rr_map[r.name] = r
        if rr_map:
            rii_fields = [
                "name", "parent", "source_pi", "source_pi_item", "source_tax_invoice", "supplier",
                "invoice_no", "item_name", "description", "qty", "uom", "rate", "amount", "custom_line_remark",
            ]
            for item in frappe.get_all(
                "Reimbursement Invoice Item",
                filters={"parent": ["in", list(rr_map.keys())]},
                fields=rii_fields,
                order_by="parent asc, idx asc",
            ):
                rr_items_map.setdefault(item.parent, []).append(item)

    pi_info_map = {}
    if all_linked_pis:
        pi_fields = ["name", "supplier", "bill_no", "grand_total", "outstanding_amount", "remarks"]
        if _meta_has_field("Purchase Invoice", "custom_is_restricted_doc"):
            pi_fields.append("custom_is_restricted_doc")
        for p in frappe.get_all(
            "Purchase Invoice",
            filters={"name": ["in", all_linked_pis]},
            fields=pi_fields,
        ):
            pi_info_map[p.name] = p

    upstream_remark_ctx = _build_upstream_remark_context(all_linked_pis, rr_items_map, pe_po_refs=pe_po_refs)

    all_item_names = sorted({
        str(it.get("item_name") or "").strip()
        for items in rr_items_map.values()
        for it in items
        if (it.get("item_name") or "").strip()
    } | {
        str(pii.get("item_name") or "").strip()
        for pii in upstream_remark_ctx.get("pi_items_by_name", {}).values()
        if (pii.get("item_name") or "").strip()
    })
    item_uom_map = {}
    if all_item_names:
        for im in frappe.get_all(
            "Item",
            filters={"item_name": ["in", all_item_names]},
            fields=["name", "item_name", "stock_uom"],
        ):
            if im.get("stock_uom"):
                if im.get("item_name"):
                    item_uom_map.setdefault(im["item_name"].strip(), im["stock_uom"].strip())
                item_uom_map.setdefault(im["name"].strip(), im["stock_uom"].strip())

    pi_item_spec_map = resolve_pi_item_and_spec_map(all_linked_pis)
    rr_ti_names = sorted({
        it.source_tax_invoice
        for items in rr_items_map.values()
        for it in items
        if it.source_tax_invoice
    })
    all_inv_nos = (
        [it.invoice_no for items in rr_items_map.values() for it in items if it.invoice_no]
        + [p.get("bill_no") for p in pi_info_map.values() if p.get("bill_no")]
    )
    tax_lookup = build_tax_invoice_seller_lookup(
        ti_names=rr_ti_names,
        pi_names=all_linked_pis,
        invoice_nos=all_inv_nos,
    )
    registered_suppliers = get_registered_supplier_set()

    all_owners = (
        [ge.get("owner") for ge in gl_entries]
        + [pe.get("owner") for pe in pe_map.values()]
        + [je.get("owner") for je in je_map.values()]
        + [r.get("owner") for r in rr_map.values()]
    )
    user_map = get_user_fullname_map(all_owners)

    include_confidential = bool(can_view_confidential_expenses())

    active_hw_rules = []
    if enable_hardware_summary:
        all_cfgs = _get_recurring_configs_raw(company=company) or []
        active_hw_rules = [
            c for c in all_cfgs
            if c.get("category") == "五金归集供应商" and cint(c.get("is_active"))
        ]

    def _resolve_linked_rr(vtype, vno, pe_obj, je_obj, linked_pi_list):
        if pe_obj:
            ref = (pe_obj.get("reference_no") or "").strip()
            if ref in rr_map:
                return rr_map[ref]
        if je_obj:
            chk = (je_obj.get("cheque_no") or "").strip()
            if chk in rr_map:
                return rr_map[chk]
            for row in je_accounts_map.get(vno, []):
                if row.get("reference_type") == "Reimbursement Request":
                    rn = (row.get("reference_name") or "").strip()
                    if rn in rr_map:
                        return rr_map[rn]
        matched = set()
        for p in (linked_pi_list or []):
            for rn in pi_to_rr_names.get(p, ()):
                if rn in rr_map:
                    matched.add(rn)
        if len(matched) == 1:
            return rr_map[next(iter(matched))]
        return None

    # 预先统计每个（账户, 整算单, 记账日）对应的付款凭证笔数，用于多发票整算单部分付款识别
    batch_pe_counts = {}
    for ge in gl_entries:
        if flt(ge.get("credit")) <= 0:
            continue
        vtype = ge.get("voucher_type") or ""
        vno = ge.get("voucher_no") or ge.get("name")
        pe_obj = pe_map.get(vno) if vtype == "Payment Entry" else None
        je_obj = je_map.get(vno) if vtype == "Journal Entry" else None
        lpis = (
            pe_pi_refs.get(vno, []) if pe_obj
            else (je_pi_refs.get(vno, []) if je_obj else [])
        )
        lrr = _resolve_linked_rr(vtype, vno, pe_obj, je_obj, lpis)
        if lrr:
            bkey = (ge["account"], lrr.name, str(ge.get("posting_date") or ""))
            batch_pe_counts[bkey] = batch_pe_counts.get(bkey, 0) + 1

    # 4. 逐账户装配标准四柱台账（严格以整算单为支出根据，仅豁免 2026-07 原始建账凭证及内部资金互转）
    ORIGINAL_BILL_CUTOFF_DATE = "2026-07-31"
    acct_names_set = set(acct_names_tuple)
    account_ledgers = []
    hardware_rows = []
    excluded_unlinked_expenses = []

    for acc in accounts:
        acct = acc["account"]
        acct_name = acc["account_name"]
        acct_type = acc["account_type"]
        opening_bal = opening_map.get(acct, 0.0)

        rows = []
        folded_groups = {}
        acct_hw_by_month = {}

        for ge in gl_entries:
            if ge.get("account") != acct:
                continue
            debit_amt = flt(ge.get("debit"))
            credit_amt = flt(ge.get("credit"))
            income_val = debit_amt if debit_amt > 0 else None
            expense_val = credit_amt if credit_amt > 0 else None
            if not income_val and not expense_val:
                continue

            vtype = ge.get("voucher_type") or "Journal Entry"
            vno = ge.get("voucher_no") or ge.get("name")
            pe = pe_map.get(vno) if vtype == "Payment Entry" else None
            je = je_map.get(vno) if vtype == "Journal Entry" else None
            linked_pis = (
                pe_pi_refs.get(vno, []) if pe
                else (je_pi_refs.get(vno, []) if je else [])
            )
            linked_pos = pe_po_refs.get(vno, []) if pe else []
            p_date = str(ge.get("posting_date") or "")

            voucher_remark = _clean_business_remark(
                (pe.get("remarks") if pe else None)
                or (je.get("user_remark") if je else None)
                or ge.get("remarks"),
                filter_system=True,
            )

            linked_rr = _resolve_linked_rr(vtype, vno, pe, je, linked_pis) if expense_val else None
            rr_items = rr_items_map.get(linked_rr.name, []) if linked_rr else []

            if not include_confidential and _is_confidential_billing_entry(
                ge=ge,
                pe=pe,
                je=je,
                linked_rr=linked_rr,
                rr_items=rr_items,
                linked_pis=linked_pis,
                pi_info_map=pi_info_map,
                voucher_remark=voucher_remark,
            ):
                continue

            is_internal_transfer = bool(
                (
                    vtype == "Payment Entry"
                    and pe
                    and pe.get("payment_type") == "Internal Transfer"
                    and (pe.get("paid_from") or "") in acct_names_set
                    and (pe.get("paid_to") or "") in acct_names_set
                )
                or (
                    vtype == "Journal Entry"
                    and je_accounts_map.get(vno)
                    and all((r.get("account") or "").strip() in acct_names_set for r in je_accounts_map.get(vno, []))
                )
            )
            is_original_bill_entry = bool(vtype == "Journal Entry" and p_date and p_date <= ORIGINAL_BILL_CUTOFF_DATE)
            if expense_val and not linked_rr and not is_original_bill_entry and not is_internal_transfer:
                excluded_unlinked_expenses.append({
                    "account": acct,
                    "account_name": acct_name,
                    "posting_date": p_date,
                    "voucher_type": vtype,
                    "voucher_no": vno,
                    "amount": flt(expense_val, 2),
                    "remark": voucher_remark or "-",
                })
                continue

            bill_nos = []
            pi_suppliers = []
            item_parts = []
            spec_parts = []
            if rr_items:
                for it in rr_items:
                    iname = (it.get("item_name") or "").strip()
                    if iname and iname not in item_parts:
                        item_parts.append(iname)
                    sp = sanitize_spec_text(it.get("description"), iname)
                    if sp != "-" and sp not in spec_parts:
                        spec_parts.append(sp)
                    rbno = (it.get("invoice_no") or "").strip()
                    if rbno and rbno not in ("0", "00", "000") and rbno not in bill_nos:
                        bill_nos.append(rbno)
                    rsup = (it.get("supplier") or "").strip()
                    if rsup and rsup not in pi_suppliers:
                        pi_suppliers.append(rsup)

            for p in linked_pis:
                p_info = pi_info_map.get(p, {})
                bno = (p_info.get("bill_no") or "").strip()
                if bno and bno not in ("0", "00", "000", "无票") and bno not in bill_nos:
                    bill_nos.append(bno)
                psup = (p_info.get("supplier") or "").strip()
                if psup and psup not in pi_suppliers:
                    pi_suppliers.append(psup)
                if not rr_items:
                    p_meta = pi_item_spec_map.get(p, {})
                    raw_parts = p_meta.get("item_parts")
                    if raw_parts is None:
                        raw_parts = str(p_meta.get("item_name_full") or p_meta.get("item_name") or "").split("、")
                    for part in raw_parts:
                        clean_part = str(part or "").strip()
                        if clean_part and clean_part not in item_parts:
                            item_parts.append(clean_part)
                    raw_specs = p_meta.get("spec_parts")
                    if raw_specs is None:
                        raw_specs = str(p_meta.get("specification_full") or p_meta.get("specification") or "").split("、")
                    for sp in raw_specs:
                        clean_sp = str(sp or "").strip()
                        if clean_sp and clean_sp != "-" and clean_sp not in spec_parts:
                            spec_parts.append(clean_sp)

            has_upstream_doc = bool(linked_rr or linked_pis or linked_pos)
            upstream_remark = _resolve_row_business_remark(
                upstream_remark_ctx,
                linked_rr=linked_rr,
                rr_items=rr_items,
                linked_pis=linked_pis,
                linked_pos=linked_pos,
                pi_info_map=pi_info_map,
            )
            clean_remark = upstream_remark if has_upstream_doc else voucher_remark

            inv_text = ", ".join(bill_nos) if bill_nos else "-"
            pe_party = ((pe.get("party_name") or pe.get("party")) if pe else None) or ""
            gl_party = (ge.get("party") or "").strip() if ge.get("party_type") in ("Supplier", "Customer", "Employee") else ""
            je_contra_accounts = []
            je_account_set = set()
            je_customer_party = ""
            if je:
                for jea in je_accounts_map.get(vno, []):
                    ca = (jea.get("account") or "").strip()
                    if ca:
                        je_account_set.add(ca)
                        if ca != acct:
                            je_contra_accounts.append(ca.rsplit(" - ", 1)[0])
                    if not je_customer_party and jea.get("party_type") == "Customer" and jea.get("party"):
                        je_customer_party = str(jea.get("party")).strip()

            je_title = str(je.get("title") or "").strip() if je else ""
            je_pay_to = str(je.get("pay_to_recd_from") or "").strip() if je else ""
            has_explicit_je_title = bool(
                je
                and je_title
                and je_title not in je_account_set
                and je_title not in company_all_account_names
                and (not company_abbr or not je_title.endswith(f" - {company_abbr}"))
                and je_title != je_pay_to
            )

            if item_parts:
                item_title = item_parts[0] if len(item_parts) == 1 else f"{item_parts[0]} 等{len(item_parts)}项"
                item_full = "、".join(item_parts)
            elif linked_rr and linked_rr.get("title"):
                item_title = str(linked_rr.get("title")).strip()
                item_full = item_title
            elif has_explicit_je_title:
                item_title = je_title
                item_full = je_title
            elif je and (je.get("user_remark") or je.get("title")):
                item_title = str(je.get("user_remark") or je.get("title")).strip()
                item_full = item_title
            else:
                contra_hint = "、".join(je_contra_accounts) if je_contra_accounts else ""
                item_title = clean_remark or voucher_remark or contra_hint or ge.get("against") or pe_party or ("资金流入" if income_val else "资金支出")
                item_full = item_title

            if spec_parts:
                spec_text = spec_parts[0] if len(spec_parts) == 1 else f"{spec_parts[0]} 等{len(spec_parts)}项"
                spec_full = "、".join(spec_parts)
            else:
                spec_text = "-"
                spec_full = "-"

            if is_internal_transfer:
                transfer_targets = []
                if vtype == "Payment Entry" and pe:
                    other_acct = (pe.get("paid_to") if expense_val else pe.get("paid_from")) or ""
                    if other_acct:
                        transfer_targets = [other_acct.rsplit(" - ", 1)[0]]
                elif je_contra_accounts:
                    transfer_targets = list(dict.fromkeys(je_contra_accounts))
                if transfer_targets:
                    prefix = "转至 " if expense_val else "来自 "
                    counterparty = prefix + "、".join(transfer_targets)
                else:
                    counterparty = "-"
                is_reg = True
                tax_seller = ""
                fallback_supplier = ""
            elif income_val:
                cust_name = (
                    (gl_party if ge.get("party_type") == "Customer" else "")
                    or je_customer_party
                    or (pe_party if pe and pe.get("payment_type") == "Receive" else "")
                ).strip()
                counterparty = cust_name or "-"
                is_reg = True
                tax_seller = ""
                fallback_supplier = ""
            else:
                ti_names_for_row = [it.get("source_tax_invoice") for it in rr_items if it.get("source_tax_invoice")]
                ti_direct_seller = ""
                for tn in ti_names_for_row:
                    s_name = (tax_lookup.get("by_name", {}).get(tn, {}).get("seller_name") or "").strip()
                    if s_name:
                        ti_direct_seller = s_name
                        break
                tax_seller = ti_direct_seller or resolve_tax_invoice_seller(
                    tax_lookup,
                    pi_names=linked_pis,
                    invoice_no=inv_text,
                )
                fallback_supplier = pe_party or ("、".join(pi_suppliers) if pi_suppliers else "") or gl_party
                counterparty, is_reg = resolve_counterparty_info(tax_seller, fallback_supplier, registered_suppliers)

            creator_owner = (
                (pe.get("owner") if pe else None)
                or (je.get("owner") if je else None)
                or ge.get("owner")
            )
            creator_name = user_map.get(creator_owner, "-")

            # 部分付款比例识别：以整算单为主凭证，若单笔实付小于整算单/发票总额，自动标注「XX%款」
            ratio_label = ""
            if expense_val:
                pi_total_sum = sum(flt(pi_info_map.get(p, {}).get("grand_total")) for p in linked_pis)
                rr_total = flt(linked_rr.get("total_amount")) if linked_rr else 0.0
                if linked_rr and not linked_pis and rr_total > 0:
                    ratio_label = format_payment_ratio_label(expense_val, rr_total)
                elif pi_total_sum > 0 and expense_val < pi_total_sum - 0.01:
                    if linked_rr and rr_total > 0 and batch_pe_counts.get((acct, linked_rr.name, p_date), 0) == 1:
                        ratio_label = format_payment_ratio_label(expense_val, rr_total)
                    else:
                        ratio_label = format_payment_ratio_label(expense_val, pi_total_sum)

            fallback_base = (
                "-"
                if (has_upstream_doc or has_explicit_je_title)
                else ("对应科目：" + "、".join(je_contra_accounts) if je_contra_accounts else "-")
            )
            display_remark = append_payment_ratio_remark(
                clean_remark or fallback_base,
                ratio_label,
            )

            settlement_no = linked_rr.name if linked_rr else "-"
            settlement_type = (
                resolve_rr_expense_mode(linked_rr.get("custom_biz_mode"), linked_rr.get("title"))
                if linked_rr
                else "-"
            )
            row_voucher_type = "Reimbursement Request" if linked_rr else vtype
            if linked_rr:
                row_voucher_type_label = "整算单"
            elif is_internal_transfer:
                row_voucher_type_label = "内部互转"
            else:
                row_voucher_type_label = voucher_type_label(vtype)
            pv_item = {"voucher_type": vtype, "voucher_no": vno} if (vno and vno != "-") else None

            allow_direct_split = bool(
                linked_rr and not linked_pis
                and batch_pe_counts.get((acct, linked_rr.name, p_date), 0) == 1
            )
            breakdown_items = _build_voucher_item_breakdowns(
                upstream_remark_ctx,
                linked_pis=linked_pis,
                linked_rr=linked_rr,
                rr_items=rr_items,
                pi_info_map=pi_info_map,
                expense_val=expense_val,
                allow_rr_direct_split=allow_direct_split,
                item_uom_map=item_uom_map,
            )

            if breakdown_items:
                entry_specs = []
                is_multi_split = len(breakdown_items) > 1
                for b_it in breakdown_items:
                    b_iname = b_it["item_name"] or item_title
                    b_spec = b_it["specification"] or "-"
                    b_pi = b_it.get("pi_name") or ""
                    b_inv = (b_it.get("bill_no") or "").strip() or (inv_text if not is_multi_split else "-")
                    if b_inv in ("0", "00", "000"):
                        b_inv = "-"
                    b_tn = (b_it.get("source_tax_invoice") or "").strip()
                    b_tax_seller = (
                        (tax_lookup.get("by_name", {}).get(b_tn, {}).get("seller_name") or "").strip()
                        if b_tn
                        else ""
                    ) or resolve_tax_invoice_seller(
                        tax_lookup,
                        pi_names=[b_pi] if b_pi else linked_pis,
                        invoice_no=b_inv,
                    ) or (tax_seller if not is_multi_split else "")
                    b_fallback_sup = pe_party or (b_it.get("supplier") or "").strip() or fallback_supplier
                    b_cp, b_is_reg = resolve_counterparty_info(b_tax_seller, b_fallback_sup, registered_suppliers)
                    b_raw_rem = b_it.get("remark") or clean_remark or fallback_base
                    b_disp_rem = append_payment_ratio_remark(b_raw_rem, ratio_label)
                    entry_specs.append({
                        "item_title": b_iname,
                        "item_full": b_iname,
                        "spec_text": b_spec,
                        "spec_full": b_spec,
                        "qty": b_it.get("qty"),
                        "uom": b_it.get("uom") or "",
                        "unit_price": b_it.get("unit_price"),
                        "income_val": None,
                        "expense_val": b_it["allocated_amount"],
                        "display_remark": b_disp_rem,
                        "counterparty": b_cp,
                        "is_reg": b_is_reg,
                        "tax_seller": b_tax_seller,
                        "fallback_supplier": b_fallback_sup,
                        "inv_text": b_inv,
                    })
            else:
                single_qty, single_uom, single_unit_price = (
                    _extract_qty_uom_rate(rr_items[0], fallback_pii=None, item_uom_map=item_uom_map)
                    if len(rr_items) == 1 and expense_val
                    else (None, "", None)
                )
                entry_specs = [{
                    "item_title": item_title,
                    "item_full": item_full,
                    "spec_text": spec_text,
                    "spec_full": spec_full,
                    "qty": single_qty,
                    "uom": single_uom,
                    "unit_price": single_unit_price,
                    "income_val": income_val,
                    "expense_val": expense_val,
                    "display_remark": display_remark,
                    "counterparty": counterparty,
                    "is_reg": is_reg,
                    "tax_seller": tax_seller if not income_val else "",
                    "fallback_supplier": fallback_supplier if not income_val else "",
                    "inv_text": inv_text,
                }]

            for b_idx, es in enumerate(entry_specs):
                es_item_title = es["item_title"]
                es_item_full = es["item_full"]
                es_spec_text = es["spec_text"]
                es_spec_full = es["spec_full"]
                es_qty = es.get("qty")
                es_uom = es.get("uom") or ""
                es_unit_price = es.get("unit_price")
                es_income = es["income_val"]
                es_expense = es["expense_val"]
                es_remark = es["display_remark"]
                es_counterparty = es["counterparty"]
                es_is_reg = es["is_reg"]
                es_tax_seller = es["tax_seller"]
                es_fallback_sup = es["fallback_supplier"]
                es_inv_text = es["inv_text"]

                # 1) 若关联整算单开启了账单折叠，按整算单聚合该账户下的实付分录并记录最早锚点
                if linked_rr and cint(linked_rr.get("custom_collapse_in_bill")):
                    grp = folded_groups.setdefault(
                        linked_rr.name,
                        {
                            "rr": linked_rr,
                            "posting_date": p_date,
                            "min_posting_date": p_date,
                            "min_pv_no": vno if (vno and vno != "-") else "",
                            "children": [],
                            "creator": creator_name,
                            "payment_vouchers": [],
                        },
                    )
                    if p_date and (not grp["min_posting_date"] or p_date < grp["min_posting_date"]):
                        grp["min_posting_date"] = p_date
                        grp["posting_date"] = p_date
                        grp["min_pv_no"] = vno if (vno and vno != "-") else ""
                    elif p_date == grp["min_posting_date"] and vno and vno != "-":
                        if not grp["min_pv_no"] or vno < grp["min_pv_no"]:
                            grp["min_pv_no"] = vno
                    if pv_item and not any(x["voucher_no"] == vno for x in grp["payment_vouchers"]):
                        grp["payment_vouchers"].append(pv_item)
                    grp["children"].append({
                        "item_name": es_item_title,
                        "item_name_full": es_item_full,
                        "specification": es_spec_text,
                        "specification_full": es_spec_full,
                        "qty": es_qty,
                        "uom": es_uom,
                        "unit_price": es_unit_price,
                        "amount": es_expense,
                        "counterparty": es_counterparty,
                        "is_registered_supplier": es_is_reg,
                        "invoice_no": es_inv_text,
                        "remark": es_remark,
                        "remark_full": es_remark,
                        "payment_voucher_type": vtype,
                        "payment_voucher_no": vno,
                    })
                    continue

                # 2) 吉众专属：未折叠的现金账户有票五金供应商自动归入「五金」页签并按月合并为「五金一批」
                if (
                    enable_hardware_summary
                    and es_expense
                    and acct_type == "Cash"
                    and es_inv_text not in ("-", "无票")
                    and any(
                        _matches_hardware_supplier(s, active_hw_rules)
                        for s in (es_tax_seller, es_fallback_sup, es_counterparty)
                        if s and s != "-"
                    )
                ):
                    hw_row = {
                        "name": es_item_title,
                        "unit": es_uom or "个",
                        "uom": es_uom,
                        "qty": es_qty if es_qty is not None else 1,
                        "unit_price": es_unit_price if es_unit_price is not None else es_expense,
                        "total_amount": es_expense,
                        "note": f"{p_date} {es_remark} (凭证:{vno})",
                        "date": p_date,
                        "posting_date": p_date,
                        "item_name": es_item_title,
                        "item_name_full": es_item_full,
                        "specification": es_spec_text,
                        "specification_full": es_spec_full,
                        "income": None,
                        "expense": es_expense,
                        "balance": None,
                        "remark": es_remark,
                        "remark_full": es_remark,
                        "supplier": es_counterparty if es_counterparty != "-" else es_fallback_sup,
                        "counterparty": es_counterparty,
                        "is_registered_supplier": es_is_reg,
                        "voucher_type": row_voucher_type,
                        "voucher_type_label": row_voucher_type_label,
                        "voucher_no": vno,
                        "settlement_no": settlement_no,
                        "settlement_type": settlement_type,
                        "payment_voucher_type": vtype,
                        "payment_voucher_no": vno,
                        "payment_voucher_no_full": vno,
                        "payment_vouchers": [pv_item] if pv_item else [],
                        "invoice_no": es_inv_text,
                        "creator": creator_name,
                        "is_bill_folded": False,
                        "folded_rr_name": linked_rr.name if linked_rr else "",
                        "_sort_date": p_date,
                        "_sort_vno": vno,
                        "_sort_seq": b_idx,
                    }
                    hardware_rows.append(hw_row)
                    mk = p_date[:7] or start_p
                    acct_hw_by_month.setdefault(mk, []).append(hw_row)
                    continue

                rows.append({
                    "date": p_date,
                    "posting_date": p_date,
                    "summary": es_item_title,
                    "item_name": es_item_title,
                    "item_name_full": es_item_full,
                    "specification": es_spec_text,
                    "specification_full": es_spec_full,
                    "qty": es_qty,
                    "uom": es_uom,
                    "unit_price": es_unit_price,
                    "debit": es_income,
                    "credit": es_expense,
                    "income": es_income,
                    "expense": es_expense,
                    "balance": 0.0,
                    "remark": es_remark,
                    "remark_full": es_remark,
                    "note": f"{es_remark} (凭证:{vno})",
                    "voucher_type": row_voucher_type,
                    "voucher_type_label": row_voucher_type_label,
                    "voucher_no": vno,
                    "settlement_no": settlement_no,
                    "settlement_type": settlement_type,
                    "payment_voucher_type": vtype,
                    "payment_voucher_no": vno,
                    "payment_voucher_no_full": vno,
                    "payment_vouchers": [pv_item] if pv_item else [],
                    "counterparty": es_counterparty,
                    "is_registered_supplier": es_is_reg,
                    "invoice_no": es_inv_text,
                    "creator": creator_name,
                    "is_bill_folded": False,
                    "folded_rr_name": linked_rr.name if linked_rr else "",
                    "payment_ratio_label": ratio_label,
                    "_sort_date": p_date,
                    "_sort_vno": vno,
                    "_sort_seq": b_idx,
                })

        # 合并开启折叠的整算单行，项目列直接展示整算单标题，数量/单位/单价留空，备注列留空（仅部分付款时标注比例）
        for rr_name, grp in folded_groups.items():
            rr_doc = grp["rr"]
            folded = build_folded_rr_summary(rr_doc, grp["children"], registered_suppliers)
            actual_paid = folded["amount"]
            rr_total = flt(rr_doc.get("total_amount"))
            ratio_label = format_payment_ratio_label(actual_paid, rr_total)
            # 折叠行在项目列直接展示整算单标题，备注列保持留空（"-"，仅部分付款时标注比例）
            folded_remark = append_payment_ratio_remark("-", ratio_label)
            p_date = grp.get("min_posting_date") or grp["posting_date"] or str(rr_doc.get("posting_date") or start_date)
            pv_list = grp.get("payment_vouchers") or []
            pv_nos = [pv["voucher_no"] for pv in pv_list if pv.get("voucher_no")]
            pv_disp = pv_nos[0] if len(pv_nos) == 1 else (f"{pv_nos[0]} 等{len(pv_nos)}笔" if pv_nos else "-")
            pv_full = "、".join(pv_nos) if pv_nos else "-"
            settlement_type = resolve_rr_expense_mode(rr_doc.get("custom_biz_mode"), rr_doc.get("title"))
            anchor_vno = grp.get("min_pv_no") or (min(pv_nos) if pv_nos else rr_name)
            rows.append({
                "date": p_date,
                "posting_date": p_date,
                "summary": folded["title"],
                "item_name": folded["title"],
                "item_name_full": folded["title"],
                "specification": "-",
                "specification_full": "-",
                "qty": None,
                "uom": "",
                "unit_price": None,
                "debit": None,
                "credit": actual_paid,
                "income": None,
                "expense": actual_paid,
                "balance": 0.0,
                "remark": folded_remark,
                "remark_full": folded_remark,
                "fold_remark": "",
                "note": folded_remark,
                "voucher_type": "Reimbursement Request",
                "voucher_type_label": "整算单",
                "voucher_no": rr_name,
                "settlement_no": rr_name,
                "settlement_type": settlement_type,
                "payment_voucher_type": pv_list[0]["voucher_type"] if pv_list else "",
                "payment_voucher_no": pv_disp,
                "payment_voucher_no_full": pv_full,
                "payment_vouchers": pv_list,
                "counterparty": folded["counterparty"],
                "is_registered_supplier": folded["is_registered_supplier"],
                "invoice_no": folded["invoice_no"],
                "creator": user_map.get(rr_doc.get("owner"), grp.get("creator") or "-"),
                "is_bill_folded": True,
                "folded_rr_name": rr_name,
                "folded_item_count": folded["folded_item_count"],
                "folded_items": folded["folded_items"],
                "payment_ratio_label": ratio_label,
                "_sort_date": p_date,
                "_sort_vno": anchor_vno,
                "_sort_seq": 0,
            })

        # 回填未折叠整算单关联行数，供前端判定是否显示折叠按钮
        rr_counts = {}
        for row in rows:
            rn = row.get("folded_rr_name")
            if rn and not row.get("is_bill_folded"):
                rr_counts[rn] = rr_counts.get(rn, 0) + 1
        for row in rows:
            rn = row.get("folded_rr_name")
            if rn and not row.get("is_bill_folded"):
                row["folded_item_count"] = rr_counts.get(rn, 1)

        # 吉众专属：将命中五金规则的分录按月合并为「五金一批」写回对应现金账户
        if acct_hw_by_month:
            for mk in sorted(acct_hw_by_month.keys()):
                m_rows = acct_hw_by_month[mk]
                my, mm = mk.split("-")[:2]
                m_last_day = calendar.monthrange(int(my), int(mm))[1]
                m_end_date = f"{mk}-{m_last_day:02d}"
                tot_hw = sum(flt(r["total_amount"]) for r in m_rows)
                hw_remark = f"{int(my)}年{int(mm)}月五金，详见五金明细"
                rows.append({
                    "date": m_end_date,
                    "posting_date": m_end_date,
                    "summary": "五金一批",
                    "item_name": "五金一批",
                    "item_name_full": "五金一批",
                    "specification": "-",
                    "specification_full": "-",
                    "qty": None,
                    "uom": "",
                    "unit_price": None,
                    "debit": None,
                    "credit": tot_hw,
                    "income": None,
                    "expense": tot_hw,
                    "balance": 0.0,
                    "remark": hw_remark,
                    "note": hw_remark,
                    "voucher_type": "Hardware Summary",
                    "voucher_type_label": voucher_type_label("Hardware Summary"),
                    "voucher_no": "-",
                    "settlement_no": "-",
                    "settlement_type": "-",
                    "payment_voucher_type": "",
                    "payment_voucher_no": "-",
                    "payment_voucher_no_full": "-",
                    "payment_vouchers": [],
                    "counterparty": "-",
                    "is_registered_supplier": True,
                    "invoice_no": "-",
                    "creator": "系统汇总",
                    "is_highlight": True,
                    "is_hardware_summary": True,
                })

        rows.sort(key=lambda r: (
            str(r.get("_sort_date") or r.get("posting_date") or ""),
            0 if r.get("income") else 1,
            str(r.get("_sort_vno") or r.get("voucher_no") or ""),
            int(r.get("_sort_seq") or 0),
        ))
        curr_bal = opening_bal
        for idx, row in enumerate(rows, 1):
            row.pop("_sort_date", None)
            row.pop("_sort_vno", None)
            row.pop("_sort_seq", None)
            row["seq"] = idx
            curr_bal += flt(row.get("income") or 0.0) - flt(row.get("expense") or 0.0)
            row["balance"] = curr_bal

        total_income = sum(flt(r.get("income") or 0.0) for r in rows)
        total_expense = sum(flt(r.get("expense") or 0.0) for r in rows)
        expense_count = sum(1 for r in rows if flt(r.get("expense") or 0.0) > 0)
        income_count = sum(1 for r in rows if flt(r.get("income") or 0.0) > 0)

        account_ledgers.append({
            "account": acct,
            "account_name": acct_name,
            "account_type": acct_type,
            "opening_balance": opening_bal,
            "total_income": total_income,
            "total_expense": total_expense,
            "closing_balance": curr_bal,
            "row_count": len(rows),
            "expense_count": expense_count,
            "income_count": income_count,
            "rows": rows,
        })

    if hardware_rows:
        hardware_rows.sort(key=lambda r: (
            str(r.get("_sort_date") or r.get("posting_date") or ""),
            str(r.get("_sort_vno") or r.get("voucher_no") or ""),
            int(r.get("_sort_seq") or 0),
        ))
        for idx, hr in enumerate(hardware_rows, 1):
            hr.pop("_sort_date", None)
            hr.pop("_sort_vno", None)
            hr.pop("_sort_seq", None)
            hr["seq"] = idx

    return {
        "accounts": account_ledgers,
        "expense_accounts": expense_accounts,
        "income_contra_accounts": income_contra_accounts,
        "hardware_rows": hardware_rows,
        "hardware_total": sum(flt(r.get("total_amount")) for r in hardware_rows),
        "hardware_count": len(hardware_rows),
        "excluded_unlinked_expenses": excluded_unlinked_expenses,
        "excluded_unlinked_count": len(excluded_unlinked_expenses),
        "excluded_unlinked_amount": flt(sum(flt(x.get("amount")) for x in excluded_unlinked_expenses), 2),
    }


def create_quick_billing_voucher(
    company,
    posting_date,
    item_name,
    amount,
    paid_from_account=None,
    expense_account=None,
    account_category=None,
    category=None,
    invoice_no=None,
    remarks=None,
    specification=None,
):
    """就地快捷记账通用服务：创建并过账报销单与配套日记账凭证，真实写入会计总账。"""
    amt = flt(amount, 2)
    if amt <= 0:
        frappe.throw(_("支出金额必须大于 0！"))

    assert_company_access(company)
    p_date = str(posting_date or today())
    _assert_billing_period_unlocked(company, p_date)
    spec_val = (specification or "").strip()
    remark_val = (remarks or "").strip()

    cash_acc = resolve_company_cash_bank_account(company, paid_from_account or account_category)
    if not cash_acc:
        frappe.throw(_("公司【{0}】下未找到可用的现金或银行账户科目。").format(company))

    exp_acc = resolve_company_default_expense_account(company, expense_account or category)
    if not exp_acc:
        frappe.throw(_("公司【{0}】下未找到可用的费用科目。").format(company))

    acc_label = cash_acc["account_name"]
    inv = (invoice_no or "").strip() or ("无票" if "无票" in acc_label else "0")

    rr = frappe.new_doc("Reimbursement Request")
    rr.company = company
    rr.posting_date = p_date
    rr.title = f"【快捷记账】{p_date} {item_name} [{acc_label}] ¥{amt:,.2f}"
    is_bank_direct = (cash_acc.get("account_type") == "Bank") or ("银行" in str(acc_label or ""))
    if frappe.get_meta("Reimbursement Request").has_field("custom_biz_mode"):
        rr.custom_biz_mode = "电汇申请" if is_bank_direct else "现金"
    if frappe.get_meta("Reimbursement Request").has_field("reimbursement_payee"):
        rr.reimbursement_payee = ""
    rr.total_amount = amt
    rr.paid_amount = amt
    rr.outstanding_amount = 0.0
    rr.payment_status = "已付款"
    rr.append("invoice_items", {
        "item_name": item_name,
        "description": spec_val,
        "qty": 1,
        "rate": amt,
        "amount": amt,
        "invoice_no": inv,
        "custom_line_remark": remark_val or f"{item_name} [{acc_label}]",
    })
    rr.insert()
    rr.submit()

    je_remark = remark_val or f"{item_name} [{acc_label}]（{rr.name}）"
    je_name = create_billing_journal_entry(
        company=company,
        posting_date=p_date,
        paid_from_account=cash_acc["account"],
        expense_account=exp_acc["account"],
        amount=amt,
        rr_name=rr.name,
        remark_text=je_remark,
    )

    return {
        "status": "ok",
        "doc_name": rr.name,
        "journal_entry": je_name,
        "paid_from_account": cash_acc["account"],
        "expense_account": exp_acc["account"],
        "amount": amt,
        "message": f"成功录单并过账会计总账：{rr.name}（{je_name}）",
    }


def _submit_custom_billing_je(
    *,
    company,
    posting_date,
    voucher_type,
    item_title,
    debit_row,
    credit_row,
    remark_val="",
):
    """创建并过账纯金额账单日记账凭证（内部互转 / 外部收入共用，不生成整算单）。"""
    je = frappe.new_doc("Journal Entry")
    je.voucher_type = voucher_type
    je.company = company
    je.posting_date = str(posting_date or today())
    je.title = item_title
    je.user_remark = remark_val or ""
    if remark_val:
        debit_row["user_remark"] = remark_val
        credit_row["user_remark"] = remark_val
    je.append("accounts", debit_row)
    je.append("accounts", credit_row)
    je.insert()
    je.submit()
    return je.name


def create_billing_transfer_voucher(
    company,
    posting_date,
    paid_from_account,
    paid_to_account,
    item_name,
    amount,
    remarks=None,
):
    """账单账户内部互转服务：在同公司两个启用中的现金/银行科目之间直接过账 Contra Journal Entry。"""
    assert_doctype_permission("Journal Entry", "write")
    assert_company_access(company)

    item_title = str(item_name or "").strip()
    if not item_title:
        frappe.throw(_("请填写互转项目名称！"))
    amt = flt(amount, 2)
    if amt <= 0:
        frappe.throw(_("互转金额必须大于 0！"))

    p_date = str(posting_date or today())
    _assert_billing_period_unlocked(company, p_date)

    from_acc = resolve_company_cash_bank_account(company, paid_from_account) if paid_from_account else None
    to_acc = resolve_company_cash_bank_account(company, paid_to_account) if paid_to_account else None
    if not from_acc:
        frappe.throw(_("请选择有效的转出账户！"))
    if not to_acc:
        frappe.throw(_("请选择有效的转入账户！"))
    if from_acc["account"] == to_acc["account"]:
        frappe.throw(_("转出账户与转入账户不能相同！"))

    remark_val = str(remarks or "").strip()
    je_name = _submit_custom_billing_je(
        company=company,
        posting_date=p_date,
        voucher_type="Contra Entry",
        item_title=item_title,
        debit_row={
            "account": to_acc["account"],
            "debit_in_account_currency": amt,
            "credit_in_account_currency": 0.0,
        },
        credit_row={
            "account": from_acc["account"],
            "debit_in_account_currency": 0.0,
            "credit_in_account_currency": amt,
        },
        remark_val=remark_val,
    )
    return {
        "status": "ok",
        "entry_mode": "internal_transfer",
        "doc_name": je_name,
        "journal_entry": je_name,
        "paid_from_account": from_acc["account"],
        "paid_to_account": to_acc["account"],
        "amount": amt,
        "message": f"成功记账内部互转：{je_name}（{from_acc['account_name']} -> {to_acc['account_name']}）",
    }


def create_billing_income_voucher(
    company,
    posting_date,
    paid_to_account,
    contra_account,
    item_name,
    amount,
    party=None,
    remarks=None,
):
    """账单外部收入记账服务：借记现金/银行收款账户，贷记公司真实收入/应收/借款科目。"""
    assert_doctype_permission("Journal Entry", "write")
    assert_company_access(company)

    item_title = str(item_name or "").strip()
    if not item_title:
        frappe.throw(_("请填写收入项目名称！"))
    amt = flt(amount, 2)
    if amt <= 0:
        frappe.throw(_("收入金额必须大于 0！"))

    p_date = str(posting_date or today())
    _assert_billing_period_unlocked(company, p_date)

    to_acc = resolve_company_cash_bank_account(company, paid_to_account) if paid_to_account else None
    if not to_acc:
        frappe.throw(_("请选择有效的收款账户！"))

    contra_target = str(contra_account or "").strip()
    valid_contras = get_company_income_contra_accounts(company)
    matched_contra = next(
        (
            c for c in valid_contras
            if c["account"] == contra_target or c["account_name"] == contra_target
        ),
        None,
    )
    if not matched_contra:
        frappe.throw(_("请选择本公司有效的收入来源科目！"))

    party_name = str(party or "").strip()
    credit_row = {
        "account": matched_contra["account"],
        "debit_in_account_currency": 0.0,
        "credit_in_account_currency": amt,
    }
    if matched_contra.get("account_type") == "Receivable":
        if not party_name or not frappe.db.exists("Customer", party_name):
            frappe.throw(_("所选贷方科目为应收账款，请选择有效的客户！"))
        credit_row["party_type"] = "Customer"
        credit_row["party"] = party_name

    remark_val = str(remarks or "").strip()
    je_name = _submit_custom_billing_je(
        company=company,
        posting_date=p_date,
        voucher_type="Journal Entry",
        item_title=item_title,
        debit_row={
            "account": to_acc["account"],
            "debit_in_account_currency": amt,
            "credit_in_account_currency": 0.0,
        },
        credit_row=credit_row,
        remark_val=remark_val,
    )
    return {
        "status": "ok",
        "entry_mode": "external_income",
        "doc_name": je_name,
        "journal_entry": je_name,
        "paid_to_account": to_acc["account"],
        "contra_account": matched_contra["account"],
        "amount": amt,
        "message": f"成功记账外部收入：{je_name}（{to_acc['account_name']}）",
    }


