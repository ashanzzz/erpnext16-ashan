"""Server-side reimbursement domain services."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

import frappe
from frappe import _
from frappe.utils import flt


ACTIVE_RESERVATION_STATUSES = ("Draft", "Submitted")
NON_INVOICE_KEYWORDS = ("无发票", "无票", "暂无", "没有", "未开", "null", "none")
NON_INVOICE_EXACT = {"", "0", "无", "-", "--"}


def normalize_names(values: str | Iterable[str] | None) -> list[str]:
    """Return safe, de-duplicated document names from RPC input."""
    if isinstance(values, str):
        values = frappe.parse_json(values)
    if not isinstance(values, Iterable):
        return []
    return list(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))


def normalize_requested_amounts(values: str | dict | None) -> dict[str, float]:
    """Parse optional {source_key: requested_amount} map from RPC input."""
    if not values:
        return {}
    if isinstance(values, str):
        values = frappe.parse_json(values)
    if not isinstance(values, dict):
        return {}
    out: dict[str, float] = {}
    for key, raw_val in values.items():
        k = str(key or "").strip()
        val = flt(raw_val, 2)
        if k and val > 0:
            out[k] = val
    return out


def is_real_invoice_no(bill_no: str | None) -> bool:
    """Return True when bill_no represents a real tax invoice number rather than a placeholder."""
    val = (bill_no or "").strip()
    low = val.lower()
    if val in NON_INVOICE_EXACT or low in NON_INVOICE_EXACT:
        return False
    if set(val) == {"0"}:
        return False
    if any(k in low for k in NON_INVOICE_KEYWORDS):
        return False
    if val.startswith(("REIM-NOINV", "REIM-DRAFT", "HT-INV-")):
        return False
    return True


RR_EXPENSE_MODE_PROFILES: dict[str, dict] = {
    "报销": {
        "key": "报销",
        "label": "报销",
        "canonical_biz_mode": "报销",
        "channel_biz_mode": "现金报销",
        "is_direct_expense": False,
        "requires_payee": True,
        "print_key": "reimburse",
    },
    "现金": {
        "key": "现金",
        "label": "现金",
        "canonical_biz_mode": "现金",
        "channel_biz_mode": "现金报销",
        "is_direct_expense": True,
        "requires_payee": False,
        "print_key": "cash",
    },
    "电汇": {
        "key": "电汇",
        "label": "电汇",
        "canonical_biz_mode": "电汇申请",
        "channel_biz_mode": "电汇申请",
        "is_direct_expense": True,
        "requires_payee": False,
        "print_key": "wire",
    },
}

CASH_DIRECT_BIZ_MODES = ("现金", "cash", "现金支付", "现金直付")
WIRE_DIRECT_BIZ_MODES = ("电汇", "wire", "电汇申请", "电汇支付", "自办电汇")


def resolve_rr_expense_mode(raw_mode: str | None = None, title: str | None = None) -> str:
    """Resolve raw custom_biz_mode / UI mode to canonical 2-char label: 报销, 现金, or 电汇."""
    mode_val = (raw_mode or "").strip()
    low = mode_val.lower()
    if "电汇" in mode_val or low in WIRE_DIRECT_BIZ_MODES:
        return "电汇"
    if mode_val in CASH_DIRECT_BIZ_MODES or low in CASH_DIRECT_BIZ_MODES:
        return "现金"
    if not mode_val and "电汇" in (title or ""):
        return "电汇"
    return "报销"


def get_rr_expense_mode_profile(raw_mode: str | None = None, title: str | None = None) -> dict:
    """Return modular strategy profile dict for a Reimbursement Request expense mode."""
    return dict(RR_EXPENSE_MODE_PROFILES[resolve_rr_expense_mode(raw_mode, title)])


def resolve_valid_reimbursement_payee(payee_name: str | None, *, required: bool = False) -> str:
    """Validate payee_name against saved global Reimbursement Payee directory."""
    clean = " ".join(str(payee_name or "").split()).strip()
    if not clean:
        if required:
            frappe.throw(_("选择「报销」时必须先选择已保存的报销人。"))
        return ""

    if frappe.db.table_exists("Reimbursement Payee"):
        matched = (
            frappe.db.get_value("Reimbursement Payee", {"payee_name": clean}, "payee_name")
            or frappe.db.get_value("Reimbursement Payee", clean, "payee_name")
        )
        if not matched:
            frappe.throw(
                _("报销人【{0}】不在已保存的报销人名录中，请先在「报销人管理」中新增后再选择。").format(clean)
            )
        return str(matched).strip()
    return clean


INVOICE_TYPE_GROUP_WITH_INVOICE = "有票"
INVOICE_TYPE_GROUP_WITHOUT_INVOICE = "无票"
NO_INVOICE_TYPE_LABELS = ("无发票", "无票", "未开票")

# Purchase Invoice.custom_biz_mode -> fund rail it was recorded on. Values that
# carry no fund-rail meaning (常规采购/采购申请/月结补录) deliberately stay
# unconstrained so normal procurement invoices can be settled either way.
PI_FUND_RAIL_BY_BIZ_MODE: dict[str, str] = {
    "自办电汇": "电汇",
    "电汇申请": "电汇",
    "电汇": "电汇",
    "现金报销": "报销",
    "报销": "报销",
    "报销申请": "报销",
    "现金": "现金",
    "现金支付": "现金",
    "现金直付": "现金",
}

# 报销与现金同属「现金」资金轨（同一 channel 现金报销），仅与「电汇」互斥。
FUND_RAIL_FAMILY: dict[str, str] = {"报销": "现金", "现金": "现金", "电汇": "电汇"}


def _doctype_has_field(doctype: str, fieldname: str) -> bool:
    """Best-effort meta probe for optional custom fields."""
    try:
        return bool(frappe.get_meta(doctype).has_field(fieldname))
    except Exception:
        return False


def group_purchase_invoice_type(raw_type: str | None) -> str:
    """Bucket an authoritative invoice type into 有票 / 无票."""
    if (raw_type or "").strip() in NO_INVOICE_TYPE_LABELS:
        return INVOICE_TYPE_GROUP_WITHOUT_INVOICE
    return INVOICE_TYPE_GROUP_WITH_INVOICE


def assert_single_invoice_type_group(invoice_types: dict[str, str]) -> None:
    """Reject one settlement request that mixes 有票 with 无票 sources."""
    with_invoice = sorted(
        name
        for name, raw_type in (invoice_types or {}).items()
        if group_purchase_invoice_type(raw_type) == INVOICE_TYPE_GROUP_WITH_INVOICE
    )
    without_invoice = sorted(
        name
        for name, raw_type in (invoice_types or {}).items()
        if group_purchase_invoice_type(raw_type) == INVOICE_TYPE_GROUP_WITHOUT_INVOICE
    )
    if with_invoice and without_invoice:
        frappe.throw(
            _(
                "整算单据违规：同一张整算申请单内严禁同时混入【有发票】与【无发票】明细！"
                "有发票：{0}；无发票：{1}。请拆分为两张独立单据分别提交。"
            ).format("、".join(with_invoice), "、".join(without_invoice))
        )


def resolve_purchase_invoice_fund_rail(raw_biz_mode: str | None) -> str:
    """Return the fund rail recorded on a Purchase Invoice (电汇/报销/现金) or ''."""
    return PI_FUND_RAIL_BY_BIZ_MODE.get((raw_biz_mode or "").strip(), "")


def resolve_settlement_fund_rail(settlement_biz_mode: str | None) -> str:
    """Return the fund rail implied by a settlement 支出方式 (报销/现金/电汇)."""
    return FUND_RAIL_FAMILY.get(resolve_rr_expense_mode(settlement_biz_mode), "")


def assert_settlement_fund_rail_consistency(
    invoice_rails: dict[str, str],
    settlement_rail: str,
) -> None:
    """Block settling invoices on a different fund rail than the one they carry."""
    target_family = FUND_RAIL_FAMILY.get(settlement_rail, "")
    if not target_family:
        return
    conflicts = sorted(
        f"{name}（{rail}）"
        for name, rail in (invoice_rails or {}).items()
        if rail and FUND_RAIL_FAMILY.get(rail, "") != target_family
    )
    if conflicts:
        frappe.throw(
            _(
                "资金轨冲突：采购发票【{0}】已按原申请方式登记，与本次支出方式【{1}】不一致。"
                "请改用与发票一致的方式，或先在采购发票上修正业务模式后再整算。"
            ).format("、".join(conflicts), settlement_rail)
        )


def assert_settlement_sources_settleable(
    snapshot: dict[str, dict],
    settlement_biz_mode: str | None,
) -> None:
    """Reject unsettled, paid, mixed-type or fund-rail-conflicting settlement sources.

    Pure policy over an already-locked snapshot, so callers can run it inside a
    row-lock critical section without another database round trip.
    """
    if not snapshot:
        return

    not_submitted = sorted(
        name for name, row in snapshot.items() if int(row.get("docstatus") or 0) != 1
    )
    if not_submitted:
        frappe.throw(
            _("采购发票【{0}】尚未提交生效，不能生成整算单。").format("、".join(not_submitted))
        )

    paid = sorted(
        name for name, row in snapshot.items() if flt(row.get("outstanding_amount"), 2) <= 0.0001
    )
    if paid:
        frappe.throw(
            _(
                "采购发票【{0}】已付清（未付余额 ¥0.00），不能再生成整算单。"
                "请核对该发票的付款记录，或先作废相关付款单。"
            ).format("、".join(paid))
        )

    assert_single_invoice_type_group(
        {name: row.get("invoice_type") or "" for name, row in snapshot.items()}
    )
    assert_settlement_fund_rail_consistency(
        {name: row.get("fund_rail") or "" for name, row in snapshot.items()},
        resolve_settlement_fund_rail(settlement_biz_mode),
    )


def _classify_rr_biz_mode(custom_biz_mode: str | None, title: str | None = None) -> str:
    return resolve_rr_expense_mode(custom_biz_mode, title)


def _classify_rr_status(docstatus: int, outstanding_amount: float, payment_status: str | None = None) -> str:
    if int(docstatus or 0) == 0:
        return "草稿"
    if int(docstatus or 0) == 2:
        return "已作废"
    if flt(outstanding_amount) <= 0.01 or payment_status in ("Paid", "已付款", "已结清"):
        return "已结清"
    return "待结款"


def format_occupancy_summary_lines(occupancies: list[dict]) -> str:
    """Format concise human-readable occupancy lines for server validation errors."""
    if not occupancies:
        return "暂无占用记录"
    parts = []
    for occ in occupancies:
        parts.append(
            f"{occ['rr_name']}（{occ['biz_mode_label']}·{occ['status_label']}，"
            f"经办：{occ['owner_fullname']}，日期：{occ['posting_date']}，"
            f"占用 ¥{flt(occ['occupied_amount']):,.2f}）"
        )
    return "；".join(parts)


def get_purchase_invoices_quota_map(
    pi_names: Iterable[str],
    exclude_rr_name: str | None = None,
) -> dict[str, dict]:
    """Compute authoritative invoice quota, occupancy breakdown, and remaining amount per Purchase Invoice."""
    names = normalize_names(pi_names)
    if not names:
        return {}

    pi_rows = frappe.db.sql(
        """
        SELECT name, company, supplier, bill_no, bill_date, posting_date,
               grand_total, outstanding_amount, docstatus, custom_invoice_type
        FROM `tabPurchase Invoice`
        WHERE name IN %(names)s
        """,
        {"names": names},
        as_dict=True,
    )
    if not pi_rows:
        return {}

    pi_by_name = {row.name: row for row in pi_rows}
    bill_no_to_pi: dict[str, str] = {}
    real_bill_nos: list[str] = []
    for row in pi_rows:
        if int(row.docstatus or 0) < 2 and is_real_invoice_no(row.bill_no):
            bno = row.bill_no.strip()
            bill_no_to_pi.setdefault(bno, row.name)
            real_bill_nos.append(bno)
    real_bill_nos = list(dict.fromkeys(real_bill_nos))

    where_match = ["rii.source_pi IN %(pi_names)s"]
    params: dict = {"pi_names": list(pi_by_name.keys())}
    if real_bill_nos:
        where_match.append(
            "((rii.source_pi IS NULL OR rii.source_pi = '') AND TRIM(COALESCE(rii.invoice_no, '')) IN %(bill_nos)s)"
        )
        params["bill_nos"] = real_bill_nos

    exclude_clause = ""
    if exclude_rr_name:
        exclude_clause = "AND rr.name != %(exclude_rr)s"
        params["exclude_rr"] = exclude_rr_name

    claim_rows = frappe.db.sql(
        f"""
        SELECT
            rr.name AS rr_name,
            rr.company,
            rr.docstatus,
            rr.posting_date,
            rr.owner,
            rr.title,
            rr.total_amount AS rr_total_amount,
            rr.outstanding_amount AS rr_outstanding_amount,
            rr.paid_amount AS rr_paid_amount,
            rr.payment_status,
            rr.custom_biz_mode,
            rii.source_pi,
            rii.source_pi_item,
            rii.invoice_no,
            rii.amount
        FROM `tabReimbursement Invoice Item` rii
        INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
        WHERE rr.docstatus < 2
          {exclude_clause}
          AND ({" OR ".join(where_match)})
        ORDER BY rr.docstatus ASC, rr.posting_date DESC, rr.name DESC, rii.idx ASC
        """,
        params,
        as_dict=True,
    )

    owners = list({row.owner for row in claim_rows if row.owner})
    user_fullnames: dict[str, str] = {}
    if owners:
        for u in frappe.db.sql(
            "SELECT name, full_name FROM `tabUser` WHERE name IN %(owners)s",
            {"owners": owners},
            as_dict=True,
        ):
            user_fullnames[u.name] = u.full_name or u.name

    # Aggregate per (pi_name, rr_name) and per source_pi_item
    per_pi_rr: dict[str, dict[str, dict]] = defaultdict(dict)
    item_occupied: dict[str, float] = defaultdict(float)
    unitemized_occupied: dict[str, float] = defaultdict(float)

    for row in claim_rows:
        target_pi = (row.source_pi or "").strip()
        if not target_pi and is_real_invoice_no(row.invoice_no):
            target_pi = bill_no_to_pi.get((row.invoice_no or "").strip(), "")
        if not target_pi or target_pi not in pi_by_name:
            continue

        amt = flt(row.amount, 2)
        if row.source_pi_item:
            item_occupied[row.source_pi_item] = flt(item_occupied[row.source_pi_item] + amt, 2)
        else:
            unitemized_occupied[target_pi] = flt(unitemized_occupied[target_pi] + amt, 2)

        rr_map = per_pi_rr[target_pi]
        if row.rr_name not in rr_map:
            rr_map[row.rr_name] = {
                "rr_name": row.rr_name,
                "company": row.company,
                "docstatus": int(row.docstatus or 0),
                "posting_date": str(row.posting_date or ""),
                "owner": row.owner or "",
                "owner_fullname": user_fullnames.get(row.owner or "", row.owner or "-"),
                "title": row.title or "",
                "biz_mode_label": _classify_rr_biz_mode(row.custom_biz_mode, row.title),
                "status_label": _classify_rr_status(
                    int(row.docstatus or 0),
                    flt(row.rr_outstanding_amount),
                    row.payment_status,
                ),
                "rr_total_amount": flt(row.rr_total_amount, 2),
                "rr_outstanding_amount": flt(row.rr_outstanding_amount, 2),
                "occupied_amount": 0.0,
            }
        rr_map[row.rr_name]["occupied_amount"] = flt(rr_map[row.rr_name]["occupied_amount"] + amt, 2)

    snapshots: dict[str, dict] = {}
    for pi_name, pi in pi_by_name.items():
        occupancies = list(per_pi_rr.get(pi_name, {}).values())
        occupancies.sort(key=lambda o: (o["docstatus"], o["posting_date"], o["rr_name"]), reverse=False)
        occupied_amount = flt(sum(o["occupied_amount"] for o in occupancies), 2)

        unpaid_occupied_amount = 0.0
        for occ in occupancies:
            if occ["docstatus"] == 0:
                unpaid_occupied_amount += occ["occupied_amount"]
            elif occ["rr_total_amount"] > 0.0001:
                unpaid_ratio = min(1.0, max(0.0, occ["rr_outstanding_amount"] / occ["rr_total_amount"]))
                unpaid_occupied_amount += flt(occ["occupied_amount"] * unpaid_ratio, 2)

        grand_total = flt(pi.grand_total, 2)
        outstanding_amount = flt(pi.outstanding_amount, 2)
        remaining_by_total = max(0.0, flt(grand_total - occupied_amount, 2))
        remaining_by_outstanding = max(0.0, flt(outstanding_amount - unpaid_occupied_amount, 2))
        available_amount = (
            min(remaining_by_total, remaining_by_outstanding)
            if int(pi.docstatus or 0) == 1
            else 0.0
        )
        is_overclaimed = occupied_amount > grand_total + 0.01
        overclaimed_amount = max(0.0, flt(occupied_amount - grand_total, 2))

        snapshots[pi_name] = {
            "pi_name": pi_name,
            "bill_no": (pi.bill_no or "").strip(),
            "bill_date": str(pi.bill_date or ""),
            "posting_date": str(pi.posting_date or ""),
            "company": pi.company,
            "supplier": pi.supplier,
            "docstatus": int(pi.docstatus or 0),
            "custom_invoice_type": (
                getattr(pi, "custom_invoice_type", None)
                or ("无发票" if not (pi.bill_no or "").strip() else "普通发票")
            ),
            "grand_total": grand_total,
            "outstanding_amount": outstanding_amount,
            "occupied_amount": occupied_amount,
            "unpaid_occupied_amount": flt(unpaid_occupied_amount, 2),
            "available_amount": 0.0 if is_overclaimed else flt(available_amount, 2),
            "is_overclaimed": is_overclaimed,
            "overclaimed_amount": overclaimed_amount,
            "occupancies": occupancies,
            "item_occupied": item_occupied,
            "unitemized_occupied": flt(unitemized_occupied.get(pi_name, 0.0), 2),
        }
    return snapshots


def get_purchase_invoice_quota_snapshot(
    pi_name: str,
    exclude_rr_name: str | None = None,
) -> dict | None:
    """Return quota snapshot for one Purchase Invoice."""
    if not pi_name:
        return None
    return get_purchase_invoices_quota_map([pi_name], exclude_rr_name=exclude_rr_name).get(pi_name)


def get_bill_no_quota_snapshot(
    bill_no: str,
    exclude_rr_name: str | None = None,
) -> dict | None:
    """Resolve a real invoice number to its active Purchase Invoice quota snapshot (or unlinked RR claims)."""
    bno = (bill_no or "").strip()
    if not is_real_invoice_no(bno):
        return None
    pi_name = frappe.db.get_value(
        "Purchase Invoice",
        {"bill_no": bno, "docstatus": ["<", 2]},
        "name",
    )
    if pi_name:
        return get_purchase_invoice_quota_snapshot(pi_name, exclude_rr_name=exclude_rr_name)
    return None


def lock_purchase_invoices(pi_names: Iterable[str] | str | None) -> list[str]:
    """Row-lock the given Purchase Invoices and return their names.

    Settlement writes read the invoice's outstanding amount and the already
    claimed quota before inserting new claims. Without a lock two concurrent
    requests can both pass the check and over-claim the same invoice (TOCTOU).
    Locks are taken in sorted order so concurrent settlements cannot deadlock,
    and must be acquired BEFORE any quota/occupancy query in the same request.
    """
    names = sorted(normalize_names(pi_names))
    if not names:
        return []
    frappe.db.sql(
        "SELECT name FROM `tabPurchase Invoice` WHERE name IN %s ORDER BY name FOR UPDATE",
        (names,),
    )
    return names


def get_settlement_source_snapshot(
    company: str,
    pi_names: Iterable[str] | str | None,
) -> dict[str, dict]:
    """Return the authoritative settlement snapshot of the selected Purchase Invoices.

    Holds the data the settlement policy needs: docstatus, outstanding amount,
    authoritative invoice type (Tax Invoice > custom field > bill_no) and the
    fund rail recorded on the invoice. Call it inside :func:`lock_purchase_invoices`.
    """
    names = normalize_names(pi_names)
    if not names:
        return {}

    fields = ["name", "company", "docstatus", "outstanding_amount", "bill_no", "supplier"]
    if _doctype_has_field("Purchase Invoice", "custom_invoice_type"):
        fields.append("custom_invoice_type")
    if _doctype_has_field("Purchase Invoice", "custom_biz_mode"):
        fields.append("custom_biz_mode")

    rows = {
        row.name: row
        for row in frappe.get_all(
            "Purchase Invoice",
            filters={"name": ["in", names]},
            fields=fields,
            order_by="name ASC",
        )
    }

    snapshot: dict[str, dict] = {}
    for name in names:
        row = rows.get(name)
        if row is None:
            snapshot[name] = {
                "name": name,
                "company": "",
                "docstatus": 0,
                "outstanding_amount": 0.0,
                "invoice_type": "",
                "fund_rail": "",
                "missing": True,
            }
            continue
        # 只把解析发票类型所需的 4 个字段交给解析器，避免为每张发票加载完整单据
        # （每张 PI 的 get_doc 会连带加载明细与税费行，批量整算时是明显的 N+1）。
        pi_view = frappe._dict(
            name=name,
            bill_no=row.bill_no,
            supplier=row.supplier,
            custom_invoice_type=getattr(row, "custom_invoice_type", None) or "",
        )
        _tax_invoice_name, invoice_type = _resolve_linked_tax_invoice_and_type(
            pi_view, company or row.company
        )
        snapshot[name] = {
            "name": name,
            "company": row.company,
            "docstatus": int(row.docstatus or 0),
            "outstanding_amount": flt(row.outstanding_amount, 2),
            "invoice_type": invoice_type,
            "fund_rail": resolve_purchase_invoice_fund_rail(
                getattr(row, "custom_biz_mode", None)
            ),
            "missing": False,
        }
    return snapshot


def _build_quota_conflict_message(snapshot: dict, requested_amount: float | None = None) -> str:
    inv_label = snapshot.get("bill_no") or snapshot.get("pi_name") or "-"
    pi_name = snapshot.get("pi_name") or "-"
    occ_text = format_occupancy_summary_lines(snapshot.get("occupancies") or [])
    if snapshot.get("is_overclaimed"):
        return _(
            "发票【{0}】（{1}）当前已处于超额占用状态：发票总额 ¥{2:,.2f}，已占用 ¥{3:,.2f}（超额 ¥{4:,.2f}），"
            "请先核对并作废重复单据后再操作。已占用单据：{5}"
        ).format(
            inv_label,
            pi_name,
            flt(snapshot.get("grand_total")),
            flt(snapshot.get("occupied_amount")),
            flt(snapshot.get("overclaimed_amount")),
            occ_text,
        )
    return _(
        "发票【{0}】（{1}）报销/电汇额度不足：发票总额 ¥{2:,.2f}，已占用 ¥{3:,.2f}，剩余可用 ¥{4:,.2f}"
        "{5}。已占用单据：{6}"
    ).format(
        inv_label,
        pi_name,
        flt(snapshot.get("grand_total")),
        flt(snapshot.get("occupied_amount")),
        flt(snapshot.get("available_amount")),
        f"，本次申请 ¥{flt(requested_amount):,.2f}" if requested_amount is not None else "",
        occ_text,
    )


def validate_reimbursement_request_quotas(request) -> None:
    """Enforce single-quota invariant across all Reimbursement Requests (报销与电汇) on save/submit."""
    items = request.get("invoice_items") or []
    if not items:
        return

    # 1. Auto-link unlinked real invoice numbers to existing active Purchase Invoice
    for row in items:
        if not getattr(row, "source_pi", None) and is_real_invoice_no(getattr(row, "invoice_no", None)):
            bno = row.invoice_no.strip()
            existing_pi = frappe.db.get_value(
                "Purchase Invoice",
                {"bill_no": bno, "docstatus": ["<", 2]},
                ["name", "company", "docstatus"],
                as_dict=True,
            )
            if existing_pi:
                if existing_pi.company != request.company:
                    frappe.throw(
                        _("发票号【{0}】已在公司【{1}】采购发票【{2}】中登记，不能跨公司报销！").format(
                            bno, existing_pi.company, existing_pi.name
                        )
                    )
                if int(existing_pi.docstatus or 0) != 1:
                    frappe.throw(
                        _("发票号【{0}】对应采购发票【{1}】尚未正式提交生效，无法关联报销！").format(
                            bno, existing_pi.name
                        )
                    )
                row.source_pi = existing_pi.name

    # 2. Aggregate amounts per source_pi and per source_pi_item in this request
    pi_requested: dict[str, float] = defaultdict(float)
    item_requested: dict[str, float] = defaultdict(float)
    unlinked_invoice_nos: dict[str, float] = defaultdict(float)

    for row in items:
        amt = flt(row.amount, 2)
        if getattr(row, "source_pi", None):
            pi_requested[row.source_pi] = flt(pi_requested[row.source_pi] + amt, 2)
        elif is_real_invoice_no(getattr(row, "invoice_no", None)):
            unlinked_invoice_nos[row.invoice_no.strip()] = flt(
                unlinked_invoice_nos[row.invoice_no.strip()] + amt, 2
            )
        if getattr(row, "source_pi_item", None):
            item_requested[row.source_pi_item] = flt(item_requested[row.source_pi_item] + amt, 2)

    # 3. Validate each referenced Purchase Invoice against cumulative quota
    exclude_name = None if request.is_new() else request.name
    quota_map = get_purchase_invoices_quota_map(list(pi_requested.keys()), exclude_rr_name=exclude_name)

    for pi_name, req_amt in pi_requested.items():
        snapshot = quota_map.get(pi_name)
        if not snapshot:
            continue
        if int(snapshot["docstatus"]) == 2:
            frappe.throw(_("来源采购发票【{0}】已作废，无法继续报销或电汇。").format(pi_name))
        if int(snapshot["docstatus"]) == 0:
            # Draft PI paired with draft RR created inside manual reimbursement is allowed in draft mode only
            if int(request.docstatus or 0) == 1:
                frappe.throw(_("来源采购发票【{0}】尚未提交生效，不能提交整算单。").format(pi_name))
            continue

        allow_paid_backfill = bool(getattr(getattr(request, "flags", None), "allow_historical_paid_backfill", False))
        remaining_by_total = max(0.0, flt(snapshot["grand_total"] - snapshot["occupied_amount"], 2))
        effective_available = remaining_by_total if allow_paid_backfill else snapshot["available_amount"]
        if snapshot["is_overclaimed"] or req_amt > effective_available + 0.01:
            frappe.throw(_build_quota_conflict_message(snapshot, req_amt))

    # 4. Validate line-item level cumulative quota where source_pi_item is present
    if item_requested:
        pii_rows = frappe.db.sql(
            """
            SELECT name, parent, item_name, amount, custom_gross_amount, custom_tax_amount
            FROM `tabPurchase Invoice Item`
            WHERE name IN %(names)s
            """,
            {"names": list(item_requested.keys())},
            as_dict=True,
        )
        for pii in pii_rows:
            snapshot = quota_map.get(pii.parent) or {}
            other_item_occ = flt((snapshot.get("item_occupied") or {}).get(pii.name, 0.0), 2)
            item_cap = flt(_gross_amount(pii), 2)
            new_total = flt(other_item_occ + item_requested[pii.name], 2)
            if item_cap > 0 and new_total > item_cap + 0.01:
                frappe.throw(
                    _("采购发票【{0}】明细【{1}】累计报销/电汇金额（¥{2:,.2f}）超过明细总额（¥{3:,.2f}）。").format(
                        pii.parent, pii.item_name or pii.name, new_total, item_cap
                    )
                )

    # 5. Validate unlinked real invoice numbers (when no Purchase Invoice exists)
    if unlinked_invoice_nos:
        exclude_clause = "AND rr.name != %(exclude_rr)s" if exclude_name else ""
        params: dict = {"bill_nos": list(unlinked_invoice_nos.keys())}
        if exclude_name:
            params["exclude_rr"] = exclude_name
        existing_unlinked = frappe.db.sql(
            f"""
            SELECT rii.invoice_no, rr.name AS rr_name, rr.docstatus, rr.posting_date, rr.owner,
                   SUM(rii.amount) AS occupied_amount
            FROM `tabReimbursement Invoice Item` rii
            INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
            WHERE rr.docstatus < 2
              {exclude_clause}
              AND TRIM(COALESCE(rii.invoice_no, '')) IN %(bill_nos)s
            GROUP BY rii.invoice_no, rr.name
            """,
            params,
            as_dict=True,
        )
        if existing_unlinked:
            first = existing_unlinked[0]
            frappe.throw(
                _("发票号【{0}】已被整算单【{1}】占用（¥{2:,.2f}），禁止重复录入！").format(
                    first.invoice_no, first.rr_name, flt(first.occupied_amount)
                )
            )


def import_purchase_invoice_items(
    reimbursement_request_name: str,
    purchase_invoice_names: str | Iterable[str] | None = None,
    purchase_invoice_item_names: str | Iterable[str] | None = None,
    requested_amounts: str | dict | None = None,
) -> dict:
    """Import permitted, unpaid Purchase Invoice lines into a saved draft.

    The browser supplies source names and optional split amounts. Amounts,
    source snapshots, and reservations are recalculated on the server
    immediately before writing.
    """
    request = frappe.get_doc("Reimbursement Request", reimbursement_request_name)
    request.check_permission("write")
    if not request.company:
        frappe.throw(_("请先填写公司并保存报销申请草稿。"))

    candidates = get_purchase_invoice_item_candidates(
        request.company,
        purchase_invoice_names,
        purchase_invoice_item_names,
        {row.source_pi_item for row in request.get("invoice_items") if row.source_pi_item},
        requested_amounts=requested_amounts,
        exclude_rr_name=request.name,
    )
    for candidate in candidates:
        request.append("invoice_items", candidate["row"])

    request.save()
    return {
        "imported_count": len(candidates),
        "imported_amount": sum(flt(candidate["row"]["amount"]) for candidate in candidates),
        "imported_source_items": [candidate["source_pi_item"] for candidate in candidates],
    }


def get_purchase_invoice_item_candidates(
    company: str,
    purchase_invoice_names: str | Iterable[str] | None = None,
    purchase_invoice_item_names: str | Iterable[str] | None = None,
    existing_sources: set[str] | None = None,
    requested_amounts: str | dict | None = None,
    exclude_rr_name: str | None = None,
) -> list[dict]:
    """Return server-verified source snapshots without writing a reimbursement draft."""
    if not company:
        frappe.throw(_("请先填写公司。"))

    invoice_names = normalize_names(purchase_invoice_names)
    requested_item_names = set(normalize_names(purchase_invoice_item_names))
    amount_overrides = normalize_requested_amounts(requested_amounts)
    if not invoice_names and requested_item_names:
        invoice_names = frappe.get_all(
            "Purchase Invoice Item",
            filters={"name": ["in", requested_item_names]},
            pluck="parent",
        )
    invoice_names = list(dict.fromkeys(invoice_names))
    if not invoice_names:
        frappe.throw(_("请选择至少一张采购发票。"))

    permitted_invoices = frappe.get_list(
        "Purchase Invoice",
        filters={
            "name": ["in", invoice_names],
            "company": company,
            "docstatus": 1,
            "outstanding_amount": [">", 0],
        },
        fields=["name"],
        order_by="posting_date desc, name desc",
        page_length=len(invoice_names),
    )
    permitted_names = {row.name for row in permitted_invoices}
    unavailable = [name for name in invoice_names if name not in permitted_names]
    if unavailable:
        frappe.throw(_("所选采购发票不可导入、已付清、公司不一致或没有读取权限：{0}").format(", ".join(unavailable)))

    quota_map = get_purchase_invoices_quota_map(invoice_names, exclude_rr_name=exclude_rr_name)
    candidates = []
    for invoice_name in invoice_names:
        invoice = frappe.get_doc("Purchase Invoice", invoice_name)
        invoice.check_permission("read")
        snapshot = quota_map.get(invoice_name)
        if snapshot and snapshot["is_overclaimed"]:
            frappe.throw(_build_quota_conflict_message(snapshot))

        selected_items = [
            item for item in invoice.items
            if not requested_item_names or item.name in requested_item_names
        ]
        if requested_item_names and not selected_items:
            continue
        candidates.extend(
            _make_candidates(
                invoice,
                selected_items,
                existing_sources or set(),
                quota_snapshot=snapshot,
                requested_amounts=amount_overrides,
            )
        )

    if not candidates:
        frappe.throw(_("没有可新增的采购发票明细。可能已被其他报销/电汇单占满额度，或已导入当前单据。"))

    return candidates


def get_unpaid_purchase_invoice_picker_rows(
    company: str,
    filters: dict | str | None = None,
    mode: str = "invoice",
    reimbursement_request_name: str | None = None,
    excluded_purchase_invoice_item_names: str | Iterable[str] | None = None,
) -> list[dict]:
    """Return invoice or source-item rows for the single-screen picker with remaining quota."""
    if mode not in {"invoice", "item"}:
        frappe.throw(_("不支持的选单模式。"))

    filters = _normalize_filters(filters)
    filters["company"] = company
    invoice_rows, _total_count = _find_unpaid_purchase_invoices(filters)
    excluded_sources = set(normalize_names(excluded_purchase_invoice_item_names))
    excluded_sources.update(_get_request_source_items(reimbursement_request_name, company))

    quota_map = get_purchase_invoices_quota_map(
        [inv.name for inv in invoice_rows],
        exclude_rr_name=reimbursement_request_name,
    )

    picker_rows: list[dict] = []
    item_name_filter = (filters.get("item_name") or "").strip().lower()
    for invoice_row in invoice_rows:
        invoice = frappe.get_doc("Purchase Invoice", invoice_row.name)
        invoice.check_permission("read")
        snapshot = quota_map.get(invoice.name) or {}
        if snapshot.get("is_overclaimed"):
            # Show overclaimed invoices only when occupied > 0 so users can inspect, or exclude from import
            pass
        allocations = _allocate_invoice_remaining(invoice, quota_snapshot=snapshot)
        available_items = [
            item for item in invoice.items
            if flt(allocations.get(item.name)) > 0.0001 and item.name not in excluded_sources
        ]
        if not available_items:
            continue

        if mode == "item":
            for item in available_items:
                label = item.item_name or item.item_code or item.description or ""
                if item_name_filter and item_name_filter not in label.lower():
                    continue
                picker_rows.append(
                    _make_picker_item_row(invoice, item, allocations[item.name], snapshot)
                )
            continue

        source_item_amounts = {
            item.name: flt(allocations[item.name], 2) for item in available_items
        }
        item_summary = [
            item.item_name or item.item_code or item.description
            for item in available_items
            if item.item_name or item.item_code or item.description
        ]
        picker_rows.append(
            {
                "name": invoice.name,
                "posting_date": invoice.posting_date,
                "bill_no": invoice.bill_no,
                "bill_date": invoice.bill_date,
                "custom_invoice_type": invoice.custom_invoice_type,
                "supplier": invoice.supplier,
                "grand_total": flt(invoice.grand_total, 2),
                "outstanding_amount": flt(invoice.outstanding_amount, 2),
                "occupied_amount": flt(snapshot.get("occupied_amount", 0.0), 2),
                "available_amount": flt(sum(source_item_amounts.values()), 2),
                "is_overclaimed": bool(snapshot.get("is_overclaimed")),
                "occupancies": snapshot.get("occupancies") or [],
                "source_item_names": list(source_item_amounts),
                "source_item_amounts": source_item_amounts,
                "item_summary": "、".join(item_summary[:4]),
            }
        )
    return picker_rows


def search_unpaid_purchase_invoices(
    txt: str = "",
    start: int | str = 0,
    page_len: int | str = 20,
    filters: dict | str | None = None,
) -> list[tuple]:
    """Backward-compatible Frappe link search for the former native picker."""
    filters = _normalize_filters(filters)
    invoices, _ = _find_unpaid_purchase_invoices(filters, txt)
    start, page_len = max(int(start or 0), 0), min(max(int(page_len or 20), 1), 100)
    return [
        (
            row.name,
            row.bill_no or "",
            row.supplier or "",
            row.custom_invoice_type or "",
            row.bill_date or "",
            flt(row.outstanding_amount),
        )
        for row in invoices[start : start + page_len]
    ]


def _find_unpaid_purchase_invoices(filters: dict, txt: str = "") -> tuple[list, list]:
    """Find permission-scoped parent invoices and their display-only item rows."""
    company = filters.get("company")
    if not company:
        return [], []

    invoice_filters: list[list] = [
        ["company", "=", company],
        ["docstatus", "=", 1],
        ["outstanding_amount", ">", 0],
    ]
    _add_like_filter(invoice_filters, "bill_no", filters.get("bill_no"))
    _add_exact_filter(invoice_filters, "custom_invoice_type", filters.get("custom_invoice_type"))
    _add_like_filter(invoice_filters, "supplier", filters.get("supplier"))
    _add_range_filter(invoice_filters, "bill_date", filters.get("bill_date_from"), filters.get("bill_date_to"))
    _add_range_filter(
        invoice_filters,
        "outstanding_amount",
        filters.get("min_outstanding_amount"),
        filters.get("max_outstanding_amount"),
        minimum_operator=">",
    )
    or_filters = []
    if txt := txt.strip():
        search_text = f"%{txt}%"
        or_filters = [["name", "like", search_text], ["bill_no", "like", search_text], ["supplier", "like", search_text]]

    invoices = frappe.get_list(
        "Purchase Invoice",
        filters=invoice_filters,
        or_filters=or_filters,
        fields=["name", "bill_no", "bill_date", "custom_invoice_type", "supplier", "outstanding_amount"],
        order_by="bill_date desc, posting_date desc, name desc",
        page_length=100,
    )
    if not invoices:
        return [], []

    allowed_names = [row.name for row in invoices]
    item_filters: dict = {"parent": ["in", allowed_names], "parenttype": "Purchase Invoice"}
    if item_name := (filters.get("item_name") or "").strip():
        item_filters["item_name"] = ["like", f"%{item_name}%"]

    item_rows = frappe.get_all(
        "Purchase Invoice Item",
        filters=item_filters,
        fields=["parent", "item_name", "item_code", "description"],
        order_by="idx asc",
        page_length=1000,
    )
    if filters.get("item_name"):
        matched_names = {row.parent for row in item_rows}
        invoices = [row for row in invoices if row.name in matched_names]
    return invoices, item_rows


def _get_request_source_items(request_name: str | None, company: str) -> set[str]:
    """Return sources already present on the current saved reimbursement draft."""
    if not request_name:
        return set()

    request = frappe.get_doc("Reimbursement Request", request_name)
    request.check_permission("read")
    if request.company != company:
        frappe.throw(_("报销申请的公司与当前筛选公司不一致。"))
    return {row.source_pi_item for row in request.get("invoice_items") if row.source_pi_item}


def _make_picker_item_row(invoice, item, amount: float, snapshot: dict | None = None) -> dict:
    """Build the detailed-mode row with a server-calculated remaining quota snapshot."""
    snapshot = snapshot or {}
    item_occ = flt((snapshot.get("item_occupied") or {}).get(item.name, 0.0), 2)
    return {
        "name": item.name,
        "source_pi": invoice.name,
        "source_pi_item": item.name,
        "posting_date": invoice.posting_date,
        "bill_no": invoice.bill_no,
        "bill_date": invoice.bill_date,
        "custom_invoice_type": invoice.custom_invoice_type,
        "supplier": invoice.supplier,
        "item_code": item.item_code,
        "item_name": item.item_name,
        "description": item.description,
        "qty": flt(item.qty),
        "uom": item.uom,
        "grand_total": flt(invoice.grand_total, 2),
        "item_gross_amount": flt(_gross_amount(item), 2),
        "occupied_amount": flt(snapshot.get("occupied_amount", 0.0), 2),
        "item_occupied_amount": item_occ,
        "available_amount": flt(amount, 2),
        "is_overclaimed": bool(snapshot.get("is_overclaimed")),
        "occupancies": snapshot.get("occupancies") or [],
    }


def _normalize_filters(filters: dict | str | None) -> dict:
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)
    return filters if isinstance(filters, dict) else {}


def _add_like_filter(target: list[list], fieldname: str, value: str | None) -> None:
    if value := (value or "").strip():
        target.append([fieldname, "like", f"%{value}%"])


def _add_exact_filter(target: list[list], fieldname: str, value: str | None) -> None:
    if value := (value or "").strip():
        target.append([fieldname, "=", value])


def _add_range_filter(
    target: list[list],
    fieldname: str,
    minimum: str | float | None,
    maximum: str | float | None,
    minimum_operator: str = ">=",
) -> None:
    if minimum not in (None, "") and maximum not in (None, ""):
        target.append([fieldname, "between", [minimum, maximum]])
    elif minimum not in (None, ""):
        target.append([fieldname, minimum_operator, minimum])
    elif maximum not in (None, ""):
        target.append([fieldname, "<=", maximum])


def _reservation_key_for_row(request_name: str, row) -> str | None:
    if getattr(row, "source_pi_item", None):
        return f"{request_name}::{row.source_pi_item}"
    if getattr(row, "source_pi", None):
        return f"PI::{request_name}::{row.source_pi}"
    return None


def reserve_request_sources(request) -> None:
    """Create or sync durable partial-amount claims on Reimbursement Source Reservation."""
    if not frappe.db.exists("DocType", "Reimbursement Source Reservation"):
        return

    grouped: dict[str, dict] = {}
    for row in request.get("invoice_items") or []:
        key = _reservation_key_for_row(request.name, row)
        if not key:
            continue
        if key not in grouped:
            grouped[key] = {
                "source_pi": getattr(row, "source_pi", None),
                "source_pi_item": getattr(row, "source_pi_item", None),
                "amount": 0.0,
            }
        grouped[key]["amount"] = flt(grouped[key]["amount"] + flt(row.amount), 2)

    existing_rows = frappe.get_all(
        "Reimbursement Source Reservation",
        filters={
            "reimbursement_request": request.name,
            "status": ["in", ACTIVE_RESERVATION_STATUSES],
        },
        fields=["name", "active_source_key", "reserved_amount", "status"],
    )
    existing_by_key = {row.active_source_key: row for row in existing_rows if row.active_source_key}
    target_status = "Submitted" if int(request.docstatus or 0) == 1 else "Draft"

    for key, payload in grouped.items():
        if key in existing_by_key:
            res_row = existing_by_key[key]
            if abs(flt(res_row.reserved_amount) - payload["amount"]) > 0.001 or res_row.status != target_status:
                res_doc = frappe.get_doc("Reimbursement Source Reservation", res_row.name)
                res_doc.reserved_amount = payload["amount"]
                res_doc.status = target_status
                res_doc.save()
        else:
            reservation = frappe.get_doc(
                {
                    "doctype": "Reimbursement Source Reservation",
                    "reimbursement_request": request.name,
                    "source_purchase_invoice": payload["source_pi"],
                    "source_purchase_invoice_item": payload["source_pi_item"],
                    "reserved_amount": payload["amount"],
                    "status": target_status,
                }
            )
            reservation.insert()


def release_removed_reservations(request) -> None:
    """Release draft claims that no longer have a corresponding child row."""
    if not frappe.db.exists("DocType", "Reimbursement Source Reservation"):
        return

    active_keys = {
        key
        for row in (request.get("invoice_items") or [])
        if (key := _reservation_key_for_row(request.name, row))
    }
    reservations = frappe.get_all(
        "Reimbursement Source Reservation",
        filters={
            "reimbursement_request": request.name,
            "status": ["in", ACTIVE_RESERVATION_STATUSES],
        },
        fields=["name", "active_source_key"],
    )
    for row in reservations:
        if row.active_source_key not in active_keys:
            reservation = frappe.get_doc("Reimbursement Source Reservation", row.name)
            reservation.status = "Released"
            reservation.save()


def release_all_reservations(request) -> None:
    """Release all claims when a draft reimbursement request is deleted or submitted doc is cancelled."""
    if not frappe.db.exists("DocType", "Reimbursement Source Reservation"):
        return

    for name in frappe.get_all(
        "Reimbursement Source Reservation",
        filters={
            "reimbursement_request": request.name,
            "status": ["in", ACTIVE_RESERVATION_STATUSES],
        },
        pluck="name",
    ):
        reservation = frappe.get_doc("Reimbursement Source Reservation", name)
        reservation.status = "Released"
        reservation.save()


def release_reservations_for_purchase_invoices(pi_names: Iterable[str] | str | None) -> int:
    """Mark active reservations on these Purchase Invoices as ``Released``.

    Reservations are audit records (who claimed which source, when). Deleting
    them physically destroys that trail, so releasing is the only allowed exit.
    """
    names = normalize_names(pi_names)
    if not names or not frappe.db.exists("DocType", "Reimbursement Source Reservation"):
        return 0

    released = 0
    for name in frappe.get_all(
        "Reimbursement Source Reservation",
        filters={
            "source_purchase_invoice": ["in", names],
            "status": ["in", ACTIVE_RESERVATION_STATUSES],
        },
        pluck="name",
        order_by="name ASC",
    ):
        reservation = frappe.get_doc("Reimbursement Source Reservation", name)
        reservation.status = "Released"
        reservation.save()
        released += 1
    return released


def _make_candidates(
    invoice,
    items,
    existing_sources: set[str],
    quota_snapshot: dict | None = None,
    requested_amounts: dict[str, float] | None = None,
) -> list[dict]:
    """Return snapshots using remaining invoice & line quota, supporting partial split amounts."""
    allocations = _allocate_invoice_remaining(invoice, quota_snapshot=quota_snapshot)
    items = [
        item for item in items
        if item.name not in existing_sources and flt(allocations.get(item.name)) > 0.0001
    ]
    if not items:
        return []

    requested_amounts = requested_amounts or {}
    target_amounts: dict[str, float] = {}

    if invoice.name in requested_amounts:
        pi_req = flt(requested_amounts[invoice.name], 2)
        total_avail = flt(sum(flt(allocations[item.name]) for item in items), 2)
        if pi_req <= 0:
            frappe.throw(_("发票【{0}】本次报销/电汇金额必须大于 0。").format(invoice.bill_no or invoice.name))
        if pi_req > total_avail + 0.01:
            if quota_snapshot:
                frappe.throw(_build_quota_conflict_message(quota_snapshot, pi_req))
            frappe.throw(
                _("发票【{0}】本次申请金额 ¥{1:,.2f} 超过剩余可用额度 ¥{2:,.2f}。").format(
                    invoice.bill_no or invoice.name, pi_req, total_avail
                )
            )
        remaining_req = pi_req
        for idx, item in enumerate(items):
            if idx == len(items) - 1:
                target_amounts[item.name] = max(0.0, flt(remaining_req, 2))
            else:
                share = flt(allocations[item.name] / total_avail * pi_req, 2) if total_avail > 0 else 0.0
                share = min(share, remaining_req, flt(allocations[item.name], 2))
                target_amounts[item.name] = share
                remaining_req = flt(remaining_req - share, 2)
    else:
        for item in items:
            avail = flt(allocations[item.name], 2)
            if item.name in requested_amounts:
                req = flt(requested_amounts[item.name], 2)
                if req <= 0:
                    frappe.throw(_("明细【{0}】本次金额必须大于 0。").format(item.item_name or item.name))
                if req > avail + 0.01:
                    if quota_snapshot:
                        frappe.throw(_build_quota_conflict_message(quota_snapshot, req))
                    frappe.throw(
                        _("明细【{0}】本次金额 ¥{1:,.2f} 超过剩余可用额度 ¥{2:,.2f}。").format(
                            item.item_name or item.name, req, avail
                        )
                    )
                target_amounts[item.name] = req
            else:
                target_amounts[item.name] = avail

    candidates = []
    for item in items:
        amount = flt(target_amounts.get(item.name, 0.0), 2)
        if amount <= 0.0001:
            continue
        candidates.append(
            {
                "source_pi": invoice.name,
                "source_pi_item": item.name,
                "row": {
                    "item_name": item.item_name,
                    "description": getattr(item, "custom_spec_model", None) or item.description,
                    "custom_line_remark": getattr(item, "custom_line_remark", None) or "",
                    "qty": item.qty,
                    "uom": item.uom,
                    "rate": flt(amount / item.qty, 2) if flt(item.qty) else amount,
                    "amount": amount,
                    "invoice_no": invoice.bill_no,
                    "supplier": invoice.supplier,
                    "source_pi": invoice.name,
                    "source_pi_item": item.name,
                },
            }
        )
    return candidates


def _allocate_invoice_remaining(invoice, quota_snapshot: dict | None = None) -> dict[str, float]:
    """Allocate an invoice's remaining available quota across its items."""
    if quota_snapshot is None:
        quota_snapshot = get_purchase_invoice_quota_snapshot(invoice.name) or {}

    available = flt(quota_snapshot.get("available_amount", invoice.outstanding_amount), 2)
    if available <= 0.0001 or quota_snapshot.get("is_overclaimed"):
        return {}

    item_occupied = quota_snapshot.get("item_occupied") or {}
    source_items = [item for item in invoice.items if flt(_gross_amount(item)) > 0]
    if not source_items:
        return {}

    raw_capacities: dict[str, float] = {}
    for item in source_items:
        gross = flt(_gross_amount(item), 2)
        used = flt(item_occupied.get(item.name, 0.0), 2)
        cap = max(0.0, flt(gross - used, 2))
        if cap > 0.0001:
            raw_capacities[item.name] = cap

    positive_items = [item for item in source_items if item.name in raw_capacities]
    total_cap = flt(sum(raw_capacities.values()), 2)
    if not positive_items or total_cap <= 0.0001:
        return {}

    effective_total = min(available, total_cap)
    remaining = effective_total
    allocations: dict[str, float] = {}
    for index, item in enumerate(positive_items):
        if index == len(positive_items) - 1:
            amount = max(0.0, flt(remaining, 2))
        else:
            amount = flt(raw_capacities[item.name] / total_cap * effective_total, 2)
            amount = min(amount, raw_capacities[item.name], remaining)
        if amount > 0.0001:
            allocations[item.name] = amount
            remaining = flt(remaining - amount, 2)
    return allocations


def _gross_amount(item) -> float:
    gross = flt(getattr(item, "custom_gross_amount", 0) or getattr(item, "custom_total_amount", 0))
    if gross > 0:
        return gross
    amt = flt(getattr(item, "amount", 0))
    tax = flt(getattr(item, "custom_tax_amount", 0))
    if tax > 0:
        return flt(amt + tax, 2)
    return amt


def _compute_explicit_je_paid_for_rr(rr_name: str) -> float:
    """Sum submitted Journal Entry payments explicitly linked to a Reimbursement Request."""
    je_rows = frappe.db.sql(
        """
        SELECT
            je.name AS je_name,
            COALESCE(je.cheque_no, '') AS cheque_no,
            COALESCE(je.total_debit, 0) AS total_debit,
            COALESCE(a.account_type, '') AS account_type,
            COALESCE(jea.debit_in_account_currency, 0) AS debit_amt,
            COALESCE(jea.credit_in_account_currency, 0) AS credit_amt,
            COALESCE(jea.reference_type, '') AS reference_type,
            COALESCE(jea.reference_name, '') AS reference_name
        FROM `tabJournal Entry` je
        INNER JOIN `tabJournal Entry Account` jea ON jea.parent = je.name
        LEFT JOIN `tabAccount` a ON a.name = jea.account
        WHERE je.docstatus = 1
          AND (
              je.cheque_no = %(rr)s
              OR (jea.reference_type = 'Reimbursement Request' AND jea.reference_name = %(rr)s)
          )
        ORDER BY je.name ASC, jea.idx ASC
        """,
        {"rr": rr_name},
        as_dict=True,
    )
    if not je_rows:
        return 0.0

    by_je: dict[str, list[dict]] = defaultdict(list)
    for row in je_rows:
        by_je[row.je_name].append(row)

    total = 0.0
    for rows in by_je.values():
        cheque_match = (rows[0].cheque_no or "").strip() == rr_name
        cash_bank_credit = sum(
            flt(r.credit_amt, 2)
            for r in rows
            if r.account_type in ("Cash", "Bank") and flt(r.credit_amt) > 0
        )
        if cheque_match:
            if cash_bank_credit > 0.0001:
                total += cash_bank_credit
            else:
                total += flt(rows[0].total_debit, 2)
        else:
            ref_sum = sum(
                max(flt(r.debit_amt, 2), flt(r.credit_amt, 2))
                for r in rows
                if r.reference_type == "Reimbursement Request" and r.reference_name == rr_name
            )
            total += ref_sum
    return flt(total, 2)


def recompute_reimbursement_payment_status(rr_names: str | Iterable[str] | None) -> list[str]:
    """Idempotently recompute paid_amount, outstanding_amount, and payment_status for Reimbursement Requests."""
    names = normalize_names([rr_names] if isinstance(rr_names, str) else rr_names)
    if not names:
        return []

    updated: list[str] = []
    for rr_name in names:
        rr_row = frappe.db.get_value(
            "Reimbursement Request",
            rr_name,
            ["name", "docstatus", "total_amount", "paid_amount", "outstanding_amount", "payment_status"],
            as_dict=True,
        )
        if not rr_row or int(rr_row.docstatus or 0) != 1:
            continue

        rr_items = frappe.db.sql(
            """
            SELECT source_pi, amount
            FROM `tabReimbursement Invoice Item`
            WHERE parent = %s
            ORDER BY idx ASC
            """,
            (rr_name,),
            as_dict=True,
        )
        pi_claims: dict[str, float] = defaultdict(float)
        for item in rr_items:
            pi_n = (item.source_pi or "").strip()
            if pi_n:
                pi_claims[pi_n] = flt(pi_claims[pi_n] + flt(item.amount, 2), 2)

        explicit_pe_non_pi = flt(
            frappe.db.sql(
                """
                SELECT COALESCE(SUM(per.allocated_amount), 0)
                FROM `tabPayment Entry Reference` per
                INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
                WHERE pe.docstatus = 1
                  AND per.reference_doctype = 'Reimbursement Request'
                  AND per.reference_name = %s
                """,
                (rr_name,),
            )[0][0]
            or 0.0,
            2,
        )
        explicit_pe_unlinked = flt(
            frappe.db.sql(
                """
                SELECT COALESCE(SUM(pe.paid_amount), 0)
                FROM `tabPayment Entry` pe
                WHERE pe.docstatus = 1
                  AND pe.reference_no = %s
                  AND NOT EXISTS (
                      SELECT 1 FROM `tabPayment Entry Reference` per2
                      WHERE per2.parent = pe.name
                  )
                """,
                (rr_name,),
            )[0][0]
            or 0.0,
            2,
        )

        explicit_pi_rows = frappe.db.sql(
            """
            SELECT per.reference_name AS pi_name, COALESCE(SUM(per.allocated_amount), 0) AS amt
            FROM `tabPayment Entry Reference` per
            INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
            WHERE pe.docstatus = 1
              AND per.reference_doctype = 'Purchase Invoice'
              AND pe.reference_no = %s
            GROUP BY per.reference_name
            """,
            (rr_name,),
            as_dict=True,
        )
        explicit_pe_pi_map = {row.pi_name: flt(row.amt, 2) for row in explicit_pi_rows if row.pi_name}
        explicit_pe_pi_total = flt(sum(explicit_pe_pi_map.values()), 2)

        je_paid = _compute_explicit_je_paid_for_rr(rr_name)

        unattributed_pi_paid_for_rr = 0.0
        for pi_name in pi_claims:
            pi_vals = frappe.db.get_value(
                "Purchase Invoice",
                pi_name,
                ["docstatus", "grand_total", "outstanding_amount"],
                as_dict=True,
            )
            if not pi_vals or int(pi_vals.docstatus or 0) != 1:
                continue
            pi_total_paid = max(0.0, flt(flt(pi_vals.grand_total, 2) - flt(pi_vals.outstanding_amount, 2), 2))
            if pi_total_paid <= 0.0001:
                continue

            claiming_rows = frappe.db.sql(
                """
                SELECT rr2.name AS rr_name, COALESCE(SUM(rii2.amount), 0) AS claim_amt
                FROM `tabReimbursement Invoice Item` rii2
                INNER JOIN `tabReimbursement Request` rr2 ON rr2.name = rii2.parent
                WHERE rii2.source_pi = %s AND rr2.docstatus = 1
                GROUP BY rr2.name, rr2.posting_date, rr2.creation
                ORDER BY rr2.posting_date ASC, rr2.creation ASC, rr2.name ASC
                """,
                (pi_name,),
                as_dict=True,
            )
            claiming_names = [row.rr_name for row in claiming_rows]
            explicit_on_pi_map: dict[str, float] = {}
            if claiming_names:
                for erow in frappe.db.sql(
                    """
                    SELECT pe.reference_no AS rr_name, COALESCE(SUM(per.allocated_amount), 0) AS amt
                    FROM `tabPayment Entry Reference` per
                    INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
                    WHERE pe.docstatus = 1
                      AND per.reference_doctype = 'Purchase Invoice'
                      AND per.reference_name = %(pi_name)s
                      AND pe.reference_no IN %(rr_names)s
                    GROUP BY pe.reference_no
                    """,
                    {"pi_name": pi_name, "rr_names": claiming_names},
                    as_dict=True,
                ):
                    explicit_on_pi_map[erow.rr_name] = flt(erow.amt, 2)

            total_explicit_on_pi = flt(sum(explicit_on_pi_map.values()), 2)
            unattributed_pi_paid = max(0.0, flt(pi_total_paid - total_explicit_on_pi, 2))
            for crow in claiming_rows:
                c_rr = crow.rr_name
                c_claim = flt(crow.claim_amt, 2)
                c_explicit = flt(explicit_on_pi_map.get(c_rr, 0.0), 2)
                c_need = max(0.0, flt(c_claim - c_explicit, 2))
                alloc = min(unattributed_pi_paid, c_need)
                unattributed_pi_paid = max(0.0, flt(unattributed_pi_paid - alloc, 2))
                if c_rr == rr_name:
                    unattributed_pi_paid_for_rr = flt(unattributed_pi_paid_for_rr + alloc, 2)
                    break

        rr_total = flt(rr_row.total_amount, 2)
        total_paid = flt(
            explicit_pe_non_pi
            + explicit_pe_unlinked
            + explicit_pe_pi_total
            + je_paid
            + unattributed_pi_paid_for_rr,
            2,
        )
        new_paid = min(rr_total, max(0.0, total_paid))
        new_outstanding = max(0.0, flt(rr_total - new_paid, 2))
        new_status = (
            "已付款"
            if new_outstanding <= 0.01 and new_paid > 0.0
            else ("部分付款" if new_paid > 0.01 else "未付款")
        )

        if (
            abs(flt(rr_row.paid_amount, 2) - new_paid) > 0.005
            or abs(flt(rr_row.outstanding_amount, 2) - new_outstanding) > 0.005
            or (rr_row.payment_status or "") != new_status
        ):
            frappe.db.set_value(
                "Reimbursement Request",
                rr_name,
                {
                    "paid_amount": new_paid,
                    "outstanding_amount": new_outstanding,
                    "payment_status": new_status,
                },
                update_modified=True,
            )
            updated.append(rr_name)

    return updated


def sync_reimbursements_for_purchase_invoice(pi_names: str | Iterable[str] | None) -> list[str]:
    """Recompute payment status for all submitted Reimbursement Requests referencing the given Purchase Invoices."""
    pis = normalize_names([pi_names] if isinstance(pi_names, str) else pi_names)
    if not pis:
        return []
    rr_names = frappe.db.sql_list(
        """
        SELECT DISTINCT rii.parent
        FROM `tabReimbursement Invoice Item` rii
        INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
        WHERE rii.source_pi IN %(pis)s AND rr.docstatus = 1
        """,
        {"pis": pis},
    )
    return recompute_reimbursement_payment_status(rr_names)


def sync_reimbursements_for_payment_entry(pe_doc, method: str | None = None) -> list[str]:
    """Doc event / service hook: recompute payment status on Reimbursement Requests linked to a Payment Entry."""
    if not pe_doc:
        return []

    candidate_rrs: set[str] = set()
    ref_no = (pe_doc.get("reference_no") or "").strip()
    if ref_no and frappe.db.exists("Reimbursement Request", ref_no):
        candidate_rrs.add(ref_no)

    pi_names: list[str] = []
    for ref in getattr(pe_doc, "references", []) or []:
        ref_dt = ref.get("reference_doctype")
        ref_nm = (ref.get("reference_name") or "").strip()
        if not ref_nm:
            continue
        if ref_dt == "Reimbursement Request":
            candidate_rrs.add(ref_nm)
        elif ref_dt == "Purchase Invoice":
            pi_names.append(ref_nm)

    if pi_names:
        for rr_n in frappe.db.sql_list(
            """
            SELECT DISTINCT rii.parent
            FROM `tabReimbursement Invoice Item` rii
            INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
            WHERE rii.source_pi IN %(pis)s AND rr.docstatus = 1
            """,
            {"pis": list(dict.fromkeys(pi_names))},
        ):
            candidate_rrs.add(rr_n)

    return recompute_reimbursement_payment_status(sorted(candidate_rrs))


def _strip_html_plain(text: str | None) -> str:
    import re

    cleaned = re.sub(r"<[^>]+>", " ", str(text or ""))
    return " ".join(cleaned.split()).strip()


def _resolve_linked_tax_invoice_and_type(pi_doc, company: str) -> tuple[str, str]:
    """Resolve matching Tax Invoice name and authoritative normalized invoice type for a Purchase Invoice."""
    from ashan_cn_procurement.business_center.reports.purchase_invoice_export import (
        _invoice_type as _normalize_pi_invoice_type,
        _is_reimbursement_bill_no,
    )

    ti_row = None
    if frappe.db.table_exists("Tax Invoice"):
        ti_row = frappe.db.get_value(
            "Tax Invoice",
            {"matched_purchase_invoice": pi_doc.name},
            ["name", "invoice_type"],
            as_dict=True,
        )
        if not ti_row and is_real_invoice_no(pi_doc.bill_no):
            ti_row = frappe.db.get_value(
                "Tax Invoice",
                {"invoice_no": (pi_doc.bill_no or "").strip(), "company": company},
                ["name", "invoice_type"],
                as_dict=True,
            )

    ti_name = (ti_row.get("name") if ti_row else "") or ""
    bill_no = (pi_doc.bill_no or "").strip()
    inv_type = _normalize_pi_invoice_type({
        "tax_invoice_type": ti_row.get("invoice_type") if ti_row else "",
        "custom_invoice_type": getattr(pi_doc, "custom_invoice_type", None) or "",
        "bill_no": bill_no,
        "supplier": getattr(pi_doc, "supplier", None) or "",
    })
    if not inv_type:
        inv_type = "无发票" if (_is_reimbursement_bill_no(bill_no) or not bill_no) else "专用发票"
    return ti_name, inv_type


def ensure_reimbursement_request_for_purchase_invoices(
    company: str,
    pi_amounts: dict[str, float],
    *,
    posting_date: str,
    biz_mode: str = "电汇申请",
    title: str | None = None,
    allow_already_paid_backfill: bool = False,
    allow_permission_bridge: bool = False,
) -> str | None:
    """Return an existing matching Reimbursement Request or create/submit one for Purchase Invoices."""
    clean_map: dict[str, float] = {}
    for raw_pi, raw_amt in (pi_amounts or {}).items():
        pi_name = str(raw_pi or "").strip()
        amt = flt(raw_amt, 2)
        if pi_name and amt > 0.0001:
            clean_map[pi_name] = amt
    if not clean_map or not frappe.db.exists("DocType", "Reimbursement Request"):
        return None

    pi_names = list(clean_map.keys())
    # Serialize quota claims on these invoices before reading occupancy.
    lock_purchase_invoices(pi_names)
    quota_map = get_purchase_invoices_quota_map(pi_names)

    # 1. Reuse an existing submitted RR when it already covers all selected Purchase Invoices.
    existing_rrs = frappe.db.sql(
        """
        SELECT DISTINCT rr.name, rr.outstanding_amount
        FROM `tabReimbursement Invoice Item` rii
        INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
        WHERE rr.docstatus = 1
          AND rr.company = %(company)s
          AND rii.source_pi IN %(pis)s
        ORDER BY rr.posting_date DESC, rr.name DESC
        """,
        {"company": company, "pis": pi_names},
        as_dict=True,
    )
    if len(existing_rrs) == 1:
        only_rr = existing_rrs[0]
        if allow_already_paid_backfill or flt(only_rr.outstanding_amount) > 0.01:
            all_covered = all(
                flt((quota_map.get(p) or {}).get("occupied_amount"), 2) >= flt(clean_map[p], 2) - 0.02
                for p in pi_names
            )
            if all_covered:
                return only_rr.name

    # 2. Allocate claimable amounts against each PI's remaining quota.
    alloc_map: dict[str, float] = {}
    for pi_name, req_amt in clean_map.items():
        snap = quota_map.get(pi_name) or {}
        if not snap or int(snap.get("docstatus") or 0) != 1 or snap.get("is_overclaimed"):
            continue
        if allow_already_paid_backfill:
            cap = max(0.0, flt(flt(snap.get("grand_total"), 2) - flt(snap.get("occupied_amount"), 2), 2))
        else:
            cap = flt(snap.get("available_amount"), 2)
        if cap <= 0.01:
            continue
        if allow_already_paid_backfill and abs(req_amt - cap) <= 0.02:
            alloc_map[pi_name] = cap
        else:
            alloc_map[pi_name] = min(req_amt, cap)

    if not alloc_map:
        if len(existing_rrs) == 1:
            return existing_rrs[0].name
        return None

    rr_meta = frappe.get_meta("Reimbursement Request")
    rii_meta = frappe.get_meta("Reimbursement Invoice Item")
    eff_date = str(posting_date or "")[:10]

    rr = frappe.new_doc("Reimbursement Request")
    rr.company = company
    rr.posting_date = eff_date

    first_pi = frappe.get_doc("Purchase Invoice", next(iter(alloc_map.keys())))
    if rr_meta.has_field("applicant"):
        rr.applicant = first_pi.owner or frappe.session.user
    if rr_meta.has_field("supplier"):
        rr.supplier = first_pi.supplier
    if rr_meta.has_field("custom_biz_mode"):
        rr.custom_biz_mode = biz_mode
    if rr_meta.has_field("reimbursement_payee"):
        rr.reimbursement_payee = ""
    if rr_meta.has_field("custom_payment_method"):
        rr.custom_payment_method = "电汇"

    if title:
        rr.title = title
    elif len(alloc_map) == 1:
        rr.title = f"电汇整算_{first_pi.supplier}_{first_pi.bill_no or first_pi.name}"
    else:
        rr.title = f"电汇整算_{first_pi.supplier}_合并{len(alloc_map)}张发票"

    for pi_name, claim_amt in alloc_map.items():
        pi_doc = first_pi if pi_name == first_pi.name else frappe.get_doc("Purchase Invoice", pi_name)
        snap = dict(quota_map.get(pi_name) or {})
        if allow_already_paid_backfill:
            snap["available_amount"] = claim_amt
            snap["is_overclaimed"] = False

        candidates = _make_candidates(
            pi_doc,
            list(pi_doc.items),
            set(),
            quota_snapshot=snap,
            requested_amounts={pi_doc.name: claim_amt},
        )
        pii_by_name = {it.name: it for it in pi_doc.items}
        ti_name, resolved_inv_type = _resolve_linked_tax_invoice_and_type(pi_doc, company)

        for cand in candidates:
            row_data = dict(cand["row"])
            pii = pii_by_name.get(cand["source_pi_item"])
            row_data["description"] = _strip_html_plain(row_data.get("description"))
            if rii_meta.has_field("invoice_type"):
                row_data["invoice_type"] = resolved_inv_type
            if rii_meta.has_field("invoice_date"):
                row_data["invoice_date"] = str(pi_doc.bill_date or eff_date)[:10]
            if rii_meta.has_field("source_tax_invoice") and ti_name:
                row_data["source_tax_invoice"] = ti_name
            if pii:
                if rii_meta.has_field("custom_line_remark"):
                    row_data["custom_line_remark"] = _strip_html_plain(
                        getattr(pii, "custom_line_remark", None) or getattr(pi_doc, "remarks", None)
                    )
                if rii_meta.has_field("tax_rate"):
                    row_data["tax_rate"] = flt(getattr(pii, "custom_tax_rate", None) or getattr(pii, "tax_rate", None) or 0)
                if rii_meta.has_field("tax_amount"):
                    row_data["tax_amount"] = flt(getattr(pii, "custom_tax_amount", None) or 0, 2)
            rr.append("invoice_items", row_data)

    if not rr.get("invoice_items"):
        return None

    if allow_already_paid_backfill:
        rr.flags.allow_historical_paid_backfill = True
    if allow_permission_bridge:
        # AI-GOVERNANCE-EXCEPTION: caller already validated Payment Entry submit permission and company scope
        rr.flags.ignore_permissions = True

    rr.insert()
    rr.submit()
    if allow_already_paid_backfill:
        recompute_reimbursement_payment_status([rr.name])
    return rr.name


def sync_reimbursements_for_journal_entry(je_doc, method: str | None = None) -> list[str]:
    """Doc event / service hook: recompute payment status on Reimbursement Requests linked to a Journal Entry."""
    if not je_doc:
        return []

    candidate_rrs: set[str] = set()
    cheque_no = (je_doc.get("cheque_no") or "").strip()
    if cheque_no and frappe.db.exists("Reimbursement Request", cheque_no):
        candidate_rrs.add(cheque_no)

    pi_names: list[str] = []
    for acc_row in getattr(je_doc, "accounts", []) or []:
        ref_type = acc_row.get("reference_type")
        ref_name = (acc_row.get("reference_name") or "").strip()
        if not ref_name:
            continue
        if ref_type == "Reimbursement Request":
            candidate_rrs.add(ref_name)
        elif ref_type == "Purchase Invoice":
            pi_names.append(ref_name)

    if pi_names:
        for rr_n in frappe.db.sql_list(
            """
            SELECT DISTINCT rii.parent
            FROM `tabReimbursement Invoice Item` rii
            INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
            WHERE rii.source_pi IN %(pis)s AND rr.docstatus = 1
            """,
            {"pis": list(dict.fromkeys(pi_names))},
        ):
            candidate_rrs.add(rr_n)

    return recompute_reimbursement_payment_status(sorted(candidate_rrs))

