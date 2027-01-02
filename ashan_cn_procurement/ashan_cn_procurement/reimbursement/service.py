"""Server-side reimbursement domain services."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

import frappe
from frappe import _
from frappe.utils import cint, flt


ACTIVE_RESERVATION_STATUSES = ("Draft", "Submitted")
NON_INVOICE_KEYWORDS = ("无发票", "无票", "暂无", "没有", "未开", "null", "none")
# 精确占位值：这些文字/符号不代表任何真实发票号码，绝不能被当成有票。
NON_INVOICE_EXACT = {
    "",
    "0",
    "无",
    "-",
    "--",
    "n/a",
    "n.a.",
    "na",
    "nan",
    "null",
    "none",
    "未开票",
    "暂未收票",
}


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


INVOICE_TYPE_DEDICATED = "专用发票"
INVOICE_TYPE_GENERAL = "普通发票"
INVOICE_TYPE_NONE = "无发票"
VALID_INVOICE_TYPES = (INVOICE_TYPE_DEDICATED, INVOICE_TYPE_GENERAL, INVOICE_TYPE_NONE)

INVOICE_TYPE_GROUP_WITH_INVOICE = "有票"
INVOICE_TYPE_GROUP_WITHOUT_INVOICE = "无票"

# Display-only hints whose text carries no invoice evidence (占位词，不得当成有票)
PLACEHOLDER_INVOICE_LABELS = ("无发票", "无票", "未开票", "无需发票", "暂未收票", "暂无", "没有", "无", "-", "--")
PLACEHOLDER_INVOICE_WORDS = ("null", "none", "n/a", "n.a.", "na", "nan")

# Purchase Invoice.custom_biz_mode -> fund rail it was recorded on.
# Values that carry no fund-rail meaning (常规采购/采购申请/月结补录/空) stay
# unconstrained on purpose: the first settlement of such an invoice defines the
# rail, and every later settlement must stay on that same rail.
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


def _clean_invoice_text(raw_value) -> str:
    return " ".join(str(raw_value or "").split()).strip()


def normalize_invoice_type_label(raw_type) -> str:
    """Normalize any ERP / Tax invoice type text to 专用发票 / 普通发票 / 无发票.

    Returns ``""`` for text that cannot be classified, so an unknown label is
    never silently treated as 有票 by the callers.
    """
    text = _clean_invoice_text(raw_type)
    if not text:
        return ""
    if text in PLACEHOLDER_INVOICE_LABELS or text.lower() in PLACEHOLDER_INVOICE_WORDS:
        return INVOICE_TYPE_NONE
    if "专" in text:
        return INVOICE_TYPE_DEDICATED
    if "普" in text:
        return INVOICE_TYPE_GENERAL
    return ""


def resolve_authoritative_invoice_type(
    *,
    bill_no: str | None = None,
    custom_invoice_type: str | None = None,
    tax_invoice_type: str | None = None,
    tax_invoice_linked: bool = False,
) -> dict:
    """Return the authoritative 有票 / 无票 classification of one Purchase Invoice.

    Authority order: 税局发票类型 > Purchase Invoice.custom_invoice_type > 发票号码.
    Fail-closed: an empty / placeholder 发票号码 can never produce 有票 on its own,
    so neither a stale custom field nor a client-declared type can upgrade a 无票
    invoice into 有票.

    Returns ``{"label", "group", "reason", "declared_conflict"}`` where
    ``declared_conflict`` is True when an explicit 专票/普票 declaration exists but
    the invoice number is a placeholder (the declaration cannot be verified).
    """
    declared = normalize_invoice_type_label(custom_invoice_type)
    tax_type = normalize_invoice_type_label(tax_invoice_type)
    real_no = is_real_invoice_no(bill_no)

    if tax_invoice_linked and tax_type:
        if tax_type == INVOICE_TYPE_NONE:
            return {
                "label": INVOICE_TYPE_NONE,
                "group": INVOICE_TYPE_GROUP_WITHOUT_INVOICE,
                "reason": "税局发票标记为无发票",
                "declared_conflict": False,
            }
        return {
            "label": tax_type,
            "group": INVOICE_TYPE_GROUP_WITH_INVOICE,
            "reason": "税局发票类型",
            "declared_conflict": False,
        }

    if declared == INVOICE_TYPE_NONE:
        return {
            "label": INVOICE_TYPE_NONE,
            "group": INVOICE_TYPE_GROUP_WITHOUT_INVOICE,
            "reason": "采购发票标记为无发票",
            "declared_conflict": False,
        }

    if not real_no:
        return {
            "label": INVOICE_TYPE_NONE,
            "group": INVOICE_TYPE_GROUP_WITHOUT_INVOICE,
            "reason": "发票号码为空或占位值",
            "declared_conflict": bool(declared),
        }

    return {
        "label": declared or "",
        "group": INVOICE_TYPE_GROUP_WITH_INVOICE,
        "reason": f"有效发票号码 {(_clean_invoice_text(bill_no))}",
        "declared_conflict": False,
    }


def group_purchase_invoice_type(raw_type: str | None) -> str:
    """Bucket a stored invoice type label into 有票 / 无票, or ``""`` when unknown.

    Fail-closed: an empty / placeholder label is 无票, never 有票.
    """
    label = normalize_invoice_type_label(raw_type)
    if label == INVOICE_TYPE_NONE:
        return INVOICE_TYPE_GROUP_WITHOUT_INVOICE
    if label in (INVOICE_TYPE_DEDICATED, INVOICE_TYPE_GENERAL):
        return INVOICE_TYPE_GROUP_WITH_INVOICE
    return ""


def _resolve_invoice_group(name: str, row: dict) -> str:
    """Return the authoritative purity group of a settlement source row."""
    group = (row.get("invoice_group") or "").strip()
    if group in (INVOICE_TYPE_GROUP_WITH_INVOICE, INVOICE_TYPE_GROUP_WITHOUT_INVOICE):
        return group
    derived = group_purchase_invoice_type(row.get("invoice_type"))
    if derived:
        return derived
    frappe.throw(
        _(
            "采购发票【{0}】的发票类型无法判定（类型标记【{1}】，发票号码【{2}】），"
            "无法证明有票/无票纯度。请先补全发票类型或发票号码后再整算。"
        ).format(name, _clean_invoice_text(row.get("invoice_type")), _clean_invoice_text(row.get("bill_no")))
    )
    return ""


def assert_single_invoice_type_group(invoice_groups: dict[str, str]) -> None:
    """Reject one settlement request that mixes 有票 with 无票 sources.

    ``invoice_groups`` maps source name -> authoritative 有票 / 无票 group.
    """
    with_invoice: list[str] = []
    without_invoice: list[str] = []
    for name, group in (invoice_groups or {}).items():
        resolved = group if group in (
            INVOICE_TYPE_GROUP_WITH_INVOICE,
            INVOICE_TYPE_GROUP_WITHOUT_INVOICE,
        ) else group_purchase_invoice_type(group)
        if resolved == INVOICE_TYPE_GROUP_WITH_INVOICE:
            with_invoice.append(name)
        elif resolved == INVOICE_TYPE_GROUP_WITHOUT_INVOICE:
            without_invoice.append(name)
        else:
            frappe.throw(
                _("发票【{0}】的有票/无票归属无法判定，禁止参与整算。").format(name),
                title=_("发票类型无法判定"),
            )
    if with_invoice and without_invoice:
        frappe.throw(
            _(
                "整算单据违规：同一张整算申请单内严禁同时混入【有发票】与【无发票】明细！"
                "有发票：{0}；无发票：{1}。请拆分为两张独立单据分别提交。"
            ).format("、".join(sorted(with_invoice)), "、".join(sorted(without_invoice)))
        )


def assert_declared_invoice_type_matches_authoritative(
    source_name: str,
    declared_type: str | None,
    authoritative: dict,
) -> None:
    """Block a client-declared 有票/无票 claim that contradicts the authoritative source.

    专票 vs 普票 differences are cosmetic and simply defer to the authoritative
    label; only a purity-group contradiction is fatal.
    """
    declared_group = group_purchase_invoice_type(declared_type)
    authoritative_group = (
        (authoritative or {}).get("invoice_group") or (authoritative or {}).get("group") or ""
    )
    if not declared_group or not authoritative_group:
        return
    if declared_group == authoritative_group:
        return
    frappe.throw(
        _(
            "发票来源【{0}】类型冲突：本次声明为【{1}】，但系统权威判定为【{2}（{3}）】。"
            "客户端选择的发票类型不能覆盖采购发票/税局发票的权威来源，请勿伪造有票或无票。"
        ).format(
            source_name,
            _clean_invoice_text(declared_type),
            authoritative.get("label") or "-",
            authoritative.get("reason") or "-",
        ),
        title=_("发票类型冲突"),
    )


def resolve_purchase_invoice_fund_rail(raw_biz_mode: str | None) -> str:
    """Return the fund rail recorded on a Purchase Invoice (电汇/报销/现金) or ''."""
    return PI_FUND_RAIL_BY_BIZ_MODE.get((raw_biz_mode or "").strip(), "")


def resolve_settlement_fund_rail(settlement_biz_mode: str | None) -> str:
    """Return the fund rail implied by a settlement 支出方式 (报销/现金/电汇)."""
    return FUND_RAIL_FAMILY.get(resolve_rr_expense_mode(settlement_biz_mode), "")


def fund_rail_family(rail: str | None) -> str:
    """Collapse 报销/现金 to the shared 现金 family; keep 电汇 separate."""
    return FUND_RAIL_FAMILY.get((rail or "").strip(), "")


def compute_effective_fund_rail(
    own_rail: str | None,
    claimed_rails: Iterable[str] | None,
) -> dict:
    """Return ``{"rail", "conflict", "claimed_families"}`` for one Purchase Invoice.

    Pure: reports the conflict instead of raising, so read-only callers (quota
    display) never blow up on inconsistent history; the settlement policy raises
    through :func:`resolve_effective_invoice_fund_rail`.
    """
    own_family = fund_rail_family(own_rail)
    claimed_families = sorted(
        {fund_rail_family(rail) for rail in (claimed_rails or []) if fund_rail_family(rail)}
    )
    conflict = ""
    if len(claimed_families) > 1:
        conflict = "already_multi_rail"
    elif own_family and claimed_families and own_family != claimed_families[0]:
        conflict = "own_vs_claimed"
    return {
        "rail": own_family or (claimed_families[0] if claimed_families else ""),
        "conflict": conflict,
        "claimed_families": claimed_families,
    }


def resolve_effective_invoice_fund_rail(
    pi_name: str,
    own_rail: str | None,
    claimed_rails: Iterable[str] | None,
) -> str:
    """Return the single fund rail a Purchase Invoice is already bound to (or '').

    A Purchase Invoice is bound by its own ``custom_biz_mode`` and by every
    already-submitted settlement that claims it. Both must agree; any
    disagreement is a data-integrity error reported loudly instead of silently
    picking one side. Invoices with no rail evidence (普通采购 / 月结补录 / 空)
    stay unconstrained so the first settlement defines the rail and every later
    settlement must stay on it.
    """
    computed = compute_effective_fund_rail(own_rail, claimed_rails)
    if computed["conflict"] == "already_multi_rail":
        frappe.throw(
            _(
                "采购发票【{0}】已被不同资金轨重复整算（{1}），数据已不一致。"
                "请先核对并作废其中一条整算单后再继续。"
            ).format(pi_name, "、".join(computed["claimed_families"])),
            title=_("资金轨冲突"),
        )
    if computed["conflict"] == "own_vs_claimed":
        frappe.throw(
            _(
                "采购发票【{0}】业务登记的资金轨为【{1}】，但已有整算单按【{2}】轨结算过。"
                "同一张发票的资金轨必须严格一致，请先修正发票业务模式或作废冲突单据。"
            ).format(
                pi_name,
                fund_rail_family(own_rail),
                "、".join(computed["claimed_families"]),
            ),
            title=_("资金轨冲突"),
        )
    return computed["rail"]


def assert_settlement_fund_rail_consistency(
    invoice_rails: dict[str, str],
    settlement_rail: str,
) -> None:
    """Block settling invoices on a different fund rail than the one they carry."""
    target_family = fund_rail_family(settlement_rail)
    if not target_family:
        return
    conflicts = sorted(
        f"{name}（{rail}）"
        for name, rail in (invoice_rails or {}).items()
        if fund_rail_family(rail) and fund_rail_family(rail) != target_family
    )
    if conflicts:
        frappe.throw(
            _(
                "资金轨冲突：采购发票【{0}】已按原申请方式登记，与本次支出方式【{1}】不一致。"
                "同一张发票的资金轨一旦确定必须严格一致，禁止改用另一种方式分段结算。"
                "请改用与发票一致的方式，或先在采购发票上修正业务模式后再整算。"
            ).format("、".join(conflicts), settlement_rail)
        )


def assert_settlement_sources_settleable(
    snapshot: dict[str, dict],
    settlement_biz_mode: str | None,
    *,
    allow_paid_sources: bool = False,
) -> None:
    """Reject unsettled, paid, mixed-type or fund-rail-conflicting settlement sources.

    Pure policy over an already-locked snapshot, so callers can run it inside a
    row-lock critical section without another database round trip.
    ``allow_paid_sources`` is only for the historical 已付款补录 path, which
    deliberately records invoices that were already paid outside ERPNext.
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
        name
        for name, row in snapshot.items()
        if not allow_paid_sources and flt(row.get("outstanding_amount"), 2) <= 0.0001
    )
    if paid:
        frappe.throw(
            _(
                "采购发票【{0}】已付清（未付余额 ¥0.00），不能再生成整算单。"
                "部分付款的发票可以继续结算剩余金额，已全额付清或草稿付款的发票不允许占用额度；"
                "请核对该发票的付款记录，或先作废相关付款单。"
            ).format("、".join(paid))
        )

    assert_single_invoice_type_group(
        {
            name: _resolve_invoice_group(name, row) if not row.get("invoice_group") else row["invoice_group"]
            for name, row in snapshot.items()
        }
    )
    # 历史数据里已经出现「同一张发票被不同资金轨结算」时，必须大声报错，
    # 不能靠 effective rail 挑一边然后继续叠加第三条结算。
    for name, row in snapshot.items():
        if row.get("fund_rail_conflict"):
            resolve_effective_invoice_fund_rail(
                name, row.get("fund_rail") or "", row.get("claimed_fund_rails") or []
            )
    assert_settlement_fund_rail_consistency(
        {
            name: (row.get("effective_fund_rail") or row.get("fund_rail") or "")
            for name, row in snapshot.items()
        },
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


def lock_purchase_invoice_claim_rows(pi_names: Iterable[str] | str | None) -> list[str]:
    """Row-lock the claim rows that reference these Purchase Invoices.

    Needed in addition to :func:`lock_purchase_invoices`: a plain ``SELECT``
    after a ``FOR UPDATE`` still reads the transaction's REPEATABLE READ
    snapshot, so the occupancy aggregate could miss a claim committed by the
    transaction that released the invoice lock. A locking read always returns the
    latest committed rows, and the access path stays on the indexed
    ``source_pi`` column so only the matching rows are locked.
    """
    names = sorted(normalize_names(pi_names))
    if not names:
        return []
    frappe.db.sql(
        """
        SELECT name
        FROM `tabReimbursement Invoice Item`
        WHERE source_pi IN %s
        ORDER BY source_pi, name
        FOR UPDATE
        """,
        (names,),
    )
    return names


def _invoice_candidates(keys: set[tuple[str, str]], *, locked: bool = False) -> dict:
    """Find all active candidates, including invoices outside the current page (RR02)."""
    candidates = defaultdict(list)
    if not keys:
        return candidates
    lock_clause = "FOR UPDATE" if locked else ""
    rows = frappe.db.sql(
        f"""
        SELECT name, company, bill_no, docstatus FROM `tabPurchase Invoice`
        WHERE bill_no IN %(candidate_bills)s AND company IN %(candidate_companies)s
          AND docstatus < 2
        ORDER BY name {lock_clause}
        """,
        {"candidate_bills": sorted({bill for _, bill in keys}),
         "candidate_companies": sorted({company for company, _ in keys})},
        as_dict=True,
    )
    for row in rows:
        key = (row.company, (row.bill_no or "").strip())
        if key in keys:
            candidates[key].append(row)
    return candidates


def _require_finance_review() -> None:
    """Stop ambiguous writes without disclosing another company's documents."""
    frappe.throw(_("发票归属不明确，已暂停整算。请财务核对所属公司、发票号码和来源单据。"))


def _load_linked_tax_invoices(pi_rows: Iterable, *, conflicts: set[str] | None = None) -> dict[str, dict]:
    """Use a unique same-company link first, then a unique unassigned tax invoice."""
    by_name = {row["name"]: row for row in pi_rows if row and row.get("name")}
    if not by_name or not frappe.db.table_exists("Tax Invoice"):
        return {}
    fields = ["name", "invoice_no", "invoice_type", "matched_purchase_invoice", "company"]
    direct, by_number = defaultdict(list), defaultdict(list)
    for ti in frappe.get_all(
        "Tax Invoice", filters={"matched_purchase_invoice": ["in", list(by_name)]},
        fields=fields, order_by="name ASC",
    ):
        direct[ti.get("matched_purchase_invoice")].append(ti)
    pending = {(row.get("bill_no") or "").strip() for name, row in by_name.items()
               if name not in direct and is_real_invoice_no(row.get("bill_no"))}
    if pending:
        for ti in frappe.get_all(
            "Tax Invoice", filters={"invoice_no": ["in", sorted(pending)],
                                    "company": ["in", sorted({r["company"] for r in by_name.values()})]},
            fields=fields, order_by="name ASC",
        ):
            if not ti.get("matched_purchase_invoice"):
                by_number[(ti.get("company"), (ti.get("invoice_no") or "").strip())].append(ti)
    # Do not attach one unassigned tax invoice to two PIs sharing a bill number.
    fallback = _invoice_candidates(set(by_number))
    linked = {}
    for name, row in by_name.items():
        key = (row.get("company"), (row.get("bill_no") or "").strip())
        matches = direct.get(name) or by_number.get(key) or []
        if not matches:
            continue
        if (len(matches) != 1 or matches[0].get("company") != key[0]
                or (name not in direct and (len(fallback[key]) != 1 or fallback[key][0].name != name))):
            if conflicts is not None:
                conflicts.add(name)
            continue
        linked[name] = dict(matches[0])
    return linked


def get_purchase_invoices_quota_map(
    pi_names: Iterable[str],
    exclude_rr_name: str | None = None,
    *,
    locked: bool = False,
) -> dict[str, dict]:
    """Compute authoritative invoice quota, occupancy breakdown, and remaining amount per Purchase Invoice.

    ``locked=True`` is the only correct mode inside a settlement write path: the
    Purchase Invoice rows and their claim rows are read with locking reads, so
    the numbers are the latest committed ones instead of the transaction's
    REPEATABLE READ snapshot taken before the caller acquired the row locks.
    """
    names = normalize_names(pi_names)
    if not names:
        return {}

    has_biz_mode = _doctype_has_field("Purchase Invoice", "custom_biz_mode")
    biz_mode_col = "custom_biz_mode" if has_biz_mode else "'' AS custom_biz_mode"
    lock_clause = "FOR UPDATE" if locked else ""
    pi_rows = frappe.db.sql(
        f"""
        SELECT name, company, supplier, bill_no, bill_date, posting_date,
               grand_total, outstanding_amount, docstatus, custom_invoice_type,
               {biz_mode_col}
        FROM `tabPurchase Invoice`
        WHERE name IN %(names)s
        ORDER BY name
        {lock_clause}
        """,
        {"names": names},
        as_dict=True,
    )
    if not pi_rows:
        return {}

    pi_by_name = {row.name: row for row in pi_rows}
    if locked:
        # 锁定这些发票的占用明细行。锁定读永远返回最新已提交版本，因此绕开了
        # 事务早先建立的 REPEATABLE READ 一致性快照——这正是「先 FOR UPDATE
        # 再普通 SELECT」仍然读到旧额度的根因。
        lock_purchase_invoice_claim_rows(list(pi_by_name.keys()))
    review = set()
    linked_tax_invoices = _load_linked_tax_invoices(pi_rows, conflicts=review)
    requested = defaultdict(set)
    for row in pi_rows:
        if int(row.docstatus or 0) < 2 and is_real_invoice_no(row.bill_no):
            requested[(row.company, row.bill_no.strip())].add(row.name)
    real_bill_nos = sorted({number for _, number in requested})

    where_match = ["rii.source_pi IN %(pi_names)s"]
    params: dict = {"pi_names": list(pi_by_name.keys())}
    if real_bill_nos:
        where_match.append(
            "((rii.source_pi IS NULL OR rii.source_pi = '') AND rr.company IN %(companies)s "
            "AND TRIM(COALESCE(rii.invoice_no, '')) IN %(bill_nos)s)"
        )
        params["bill_nos"] = real_bill_nos
        params["companies"] = sorted({company for company, _ in requested})

    exclude_clause = ""
    if exclude_rr_name:
        exclude_clause = "AND rr.name != %(exclude_rr)s"
        params["exclude_rr"] = exclude_rr_name

    # The occupancy aggregate itself must be a locking read. A plain SELECT here
    # would be served from the transaction's REPEATABLE READ read view, i.e. from
    # the snapshot taken before the caller acquired the invoice locks, so a claim
    # committed by the transaction that just released the lock would be invisible
    # and the same quota could be claimed twice.
    claim_lock_clause = "FOR UPDATE" if locked else ""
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
        {claim_lock_clause}
        """,
        params,
        as_dict=True,
    )

    # Inspect every active candidate only when there is a number-only claim.
    legacy = {(r.company, (r.invoice_no or "").strip()) for r in claim_rows if not r.source_pi}
    candidates = _invoice_candidates(legacy.intersection(requested), locked=locked)
    matched_claims = []
    for row in claim_rows:
        target = (row.source_pi or "").strip()
        if not target:
            key = (row.company, (row.invoice_no or "").strip())
            if key not in requested:
                continue
            matches = candidates[key]
            if len(matches) != 1 or matches[0].docstatus != 1:
                review.update(requested[key])
                continue
            target = matches[0].name
        if target not in pi_by_name:
            continue
        source = pi_by_name[target]
        if (row.company != source.company or (is_real_invoice_no(row.invoice_no)
                and is_real_invoice_no(source.bill_no) and row.invoice_no.strip() != source.bill_no.strip())):
            review.add(target)
            continue
        matched_claims.append((target, row))

    owners = list({row.owner for _, row in matched_claims if row.owner})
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
    item_occupied = defaultdict(dict)
    unitemized_occupied: dict[str, float] = defaultdict(float)

    for target_pi, row in matched_claims:
        amt = flt(row.amount, 2)
        if row.source_pi_item:
            amounts = item_occupied[target_pi]
            amounts[row.source_pi_item] = flt(amounts.get(row.source_pi_item, 0.0) + amt, 2)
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

        tax_invoice = linked_tax_invoices.get(pi_name) or {}
        resolved_type = resolve_authoritative_invoice_type(
            bill_no=pi.bill_no,
            custom_invoice_type=getattr(pi, "custom_invoice_type", None),
            tax_invoice_type=tax_invoice.get("invoice_type"),
            tax_invoice_linked=bool(tax_invoice),
        )
        # 只有已提交的整算单才真正绑定资金轨；草稿可以反悔，提交时会被再次校验。
        claimed_rails = [
            occ["biz_mode_label"]
            for occ in occupancies
            if occ["docstatus"] == 1 and occ.get("biz_mode_label")
        ]
        rail_state = compute_effective_fund_rail(
            resolve_purchase_invoice_fund_rail(getattr(pi, "custom_biz_mode", None)),
            claimed_rails,
        )

        snapshots[pi_name] = {
            "pi_name": pi_name,
            "bill_no": (pi.bill_no or "").strip(),
            "bill_date": str(pi.bill_date or ""),
            "posting_date": str(pi.posting_date or ""),
            "company": pi.company,
            "supplier": pi.supplier,
            "docstatus": int(pi.docstatus or 0),
            # 展示用发票类型：一律来自权威解析（税局发票 > 采购发票类型 > 发票号码）
            "custom_invoice_type": resolved_type["label"],
            "invoice_type": resolved_type["label"],
            "invoice_group": resolved_type["group"],
            "invoice_type_reason": resolved_type["reason"],
            "invoice_type_declared_conflict": resolved_type["declared_conflict"],
            "tax_invoice": tax_invoice.get("name") or "",
            "fund_rail": resolve_purchase_invoice_fund_rail(getattr(pi, "custom_biz_mode", None)),
            "claimed_fund_rails": sorted(set(claimed_rails)),
            "effective_fund_rail": rail_state["rail"],
            "fund_rail_conflict": rail_state["conflict"],
            "grand_total": grand_total,
            "outstanding_amount": outstanding_amount,
            "occupied_amount": occupied_amount,
            "unpaid_occupied_amount": flt(unpaid_occupied_amount, 2),
            "requires_finance_review": pi_name in review,
            "available_amount": 0.0 if is_overclaimed or pi_name in review else flt(available_amount, 2),
            "is_overclaimed": is_overclaimed,
            "overclaimed_amount": overclaimed_amount,
            "occupancies": occupancies,
            "item_occupied": item_occupied[pi_name],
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
    *,
    company: str | None = None,
) -> dict | None:
    """A number alone is not a document identity. Require explicit company scope."""
    if not company or not is_real_invoice_no(bill_no):
        return None
    key = (company, bill_no.strip())
    matches = _invoice_candidates({key})[key]
    if len(matches) != 1 or matches[0].docstatus != 1:
        return None
    return get_purchase_invoice_quota_snapshot(matches[0].name, exclude_rr_name=exclude_rr_name)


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
    *,
    exclude_rr_name: str | None = None,
    locked: bool = True,
) -> dict[str, dict]:
    """Return the authoritative settlement snapshot of the selected Purchase Invoices.

    Holds everything the settlement policy needs: docstatus, outstanding amount,
    authoritative 有票/无票 group (税局发票 > custom_invoice_type > 发票号码) and
    the fund rail the invoice is already bound to (its own business mode plus
    every submitted settlement that claims it).

    ``locked=True`` (the default) is required for write paths: it takes the
    Purchase Invoice row locks and reads occupancy with locking reads, in one
    deterministic order, before any policy decision.
    """
    names = normalize_names(pi_names)
    if not names:
        return {}

    quota_map = get_purchase_invoices_quota_map(
        names, exclude_rr_name=exclude_rr_name, locked=locked
    )

    snapshot: dict[str, dict] = {}
    for name in names:
        row = quota_map.get(name)
        if not row:
            snapshot[name] = {
                "name": name,
                "pi_name": name,
                "company": "",
                "docstatus": 0,
                "outstanding_amount": 0.0,
                "invoice_type": "",
                "invoice_group": "",
                "fund_rail": "",
                "effective_fund_rail": "",
                "missing": True,
            }
            continue
        snapshot[name] = {
            "name": name,
            "pi_name": name,
            "bill_no": row.get("bill_no") or "",
            "company": row.get("company") or "",
            "docstatus": int(row.get("docstatus") or 0),
            "outstanding_amount": flt(row.get("outstanding_amount"), 2),
            "grand_total": flt(row.get("grand_total"), 2),
            "occupied_amount": flt(row.get("occupied_amount"), 2),
            "available_amount": flt(row.get("available_amount"), 2),
            "is_overclaimed": bool(row.get("is_overclaimed")),
            "requires_finance_review": bool(row.get("requires_finance_review")),
            "overclaimed_amount": flt(row.get("overclaimed_amount"), 2),
            "occupancies": list(row.get("occupancies") or []),
            "invoice_type": row.get("invoice_type") or "",
            "invoice_group": row.get("invoice_group") or "",
            "invoice_type_reason": row.get("invoice_type_reason") or "",
            "invoice_type_declared_conflict": bool(row.get("invoice_type_declared_conflict")),
            "tax_invoice": row.get("tax_invoice") or "",
            "fund_rail": row.get("fund_rail") or "",
            "claimed_fund_rails": list(row.get("claimed_fund_rails") or []),
            "effective_fund_rail": row.get("effective_fund_rail") or "",
            "fund_rail_conflict": row.get("fund_rail_conflict") or "",
            "missing": False,
        }
    return snapshot


def assert_single_company_sources(company: str, snapshot: dict[str, dict]) -> None:
    """Reject sources that do not exist / belong to another company than the settlement."""
    invalid = sorted(
        name
        for name, row in (snapshot or {}).items()
        if row.get("missing") or (company and row.get("company") != company)
    )
    if invalid:
        frappe.throw(
            _("所选采购发票不存在或不属于当前公司【{0}】：{1}").format(
                company, "、".join(invalid)
            )
        )
    if any(row.get("requires_finance_review") for row in (snapshot or {}).values()):
        _require_finance_review()


def prepare_settlement_sources(
    company: str,
    pi_names: Iterable[str] | str | None,
    settlement_biz_mode: str | None,
    *,
    exclude_rr_name: str | None = None,
    declared_types: dict[str, str] | None = None,
    allow_paid_sources: bool = False,
) -> dict[str, dict]:
    """The single backend gate every settlement entry point must pass.

    Ordering is deliberate and is the whole point of this function:

    1. take the Purchase Invoice row locks in a stable (sorted) order,
    2. read quota / occupancy with locking reads so the numbers are the latest
       committed ones rather than the transaction's REPEATABLE READ snapshot,
    3. resolve authoritative invoice type + fund rail per invoice,
    4. apply the settlement policy (纯度 / 资金轨 / 未提交 / 已付清).

    ``declared_types`` carries what the client claimed per source; a claim that
    contradicts the authoritative 有票/无票 group is rejected instead of being
    silently trusted.
    """
    snapshot = get_settlement_source_snapshot(
        company, pi_names, exclude_rr_name=exclude_rr_name, locked=True
    )
    assert_single_company_sources(company, snapshot)

    for name, declared in (declared_types or {}).items():
        row = snapshot.get(name)
        if row and declared:
            assert_declared_invoice_type_matches_authoritative(name, declared, row)

    # 声明了有票类型但发票号码仍是占位值时，证据不足，必须让用户先补全，不能默默当有票。
    unverifiable = sorted(
        name
        for name, row in snapshot.items()
        if row.get("invoice_type_declared_conflict")
    )
    if unverifiable:
        frappe.throw(
            _(
                "采购发票【{0}】标记为有票类型，但发票号码为空或占位值（{1}），无法证明已取得发票。"
                "请先补录真实发票号码，或在采购发票上改为无发票后再整算。"
            ).format(
                "、".join(unverifiable),
                "、".join(
                    sorted(
                        set(
                            (snapshot[name].get("bill_no") or "空").strip() or "空"
                            for name in unverifiable
                        )
                    )
                ),
            ),
            title=_("发票证据不足"),
        )

    assert_settlement_sources_settleable(
        snapshot, settlement_biz_mode, allow_paid_sources=allow_paid_sources
    )
    return snapshot


def get_purchase_invoice_submitted_payments(
    pi_names: Iterable[str] | str | None,
) -> dict[str, dict[str, list[dict]]]:
    """Return effective / draft payments of these Purchase Invoices, grouped by invoice.

    ``Payment Entry Reference`` is a child table and its own ``docstatus`` is
    always 0, so the parent ``Payment Entry.docstatus`` is the only source of
    truth for "this invoice has really been paid". Draft payments are returned
    separately because they are not effective yet and must not block settlement
    or deletion.
    """
    names = normalize_names(pi_names)
    if not names:
        return {"submitted": {}, "draft": {}}

    rows = frappe.db.sql(
        """
        SELECT per.reference_name AS purchase_invoice,
               pe.name AS payment_entry,
               pe.docstatus AS payment_docstatus,
               pe.posting_date AS posting_date,
               per.allocated_amount AS allocated_amount,
               pe.paid_amount AS paid_amount
        FROM `tabPayment Entry Reference` per
        INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
        WHERE per.reference_doctype = 'Purchase Invoice'
          AND per.reference_name IN %(pis)s
          AND pe.docstatus < 2
        ORDER BY per.reference_name, pe.name
        """,
        {"pis": names},
        as_dict=True,
    ) or []

    submitted: dict[str, list[dict]] = defaultdict(list)
    draft: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        target = submitted if int(row.get("payment_docstatus") or 0) == 1 else draft
        target[row.get("purchase_invoice")].append(dict(row))
    return {"submitted": dict(submitted), "draft": dict(draft)}


def assert_reimbursement_request_settlement_sources(request) -> None:
    """Last-line defense for every Reimbursement Request write.

    Runs on save/submit through the doctype controller, so it also covers the
    entries that never call :func:`prepare_settlement_sources` (手工录入、明细导入、
    Desk 直接建单、修订/替换). It re-derives the authoritative 有票/无票 group and
    fund rail from the linked Purchase Invoices instead of trusting any value
    carried on the request rows, and it takes the invoice row locks so the check
    cannot be raced by a concurrent settlement.
    """
    items = request.get("invoice_items") or []
    if not items:
        return

    source_pis = sorted(
        {
            (row.get("source_pi") or "").strip()
            for row in items
            if (row.get("source_pi") or "").strip()
        }
    )
    snapshot: dict[str, dict] = {}
    if source_pis:
        snapshot = get_settlement_source_snapshot(
            request.company,
            source_pis,
            exclude_rr_name=None if request.is_new() else request.name,
            locked=True,
        )
        assert_single_company_sources(request.company, snapshot)
        for name, row in snapshot.items():
            docstatus = int(row.get("docstatus") or 0)
            if docstatus == 2:
                frappe.throw(
                    _("来源采购发票【{0}】已作废，无法继续整算或提交。").format(name)
                )
            if docstatus == 0 and int(request.docstatus or 0) == 1:
                frappe.throw(
                    _("来源采购发票【{0}】尚未提交生效，不能提交整算单。").format(name)
                )
            if row.get("fund_rail_conflict"):
                # 数据已不一致（发票业务模式与既有整算单资金轨冲突），直接阻断并给出原因
                resolve_effective_invoice_fund_rail(
                    name, row.get("fund_rail"), row.get("claimed_fund_rails")
                )

    groups: dict[str, str] = {}
    for row in items:
        source_pi = (row.get("source_pi") or "").strip()
        if source_pi:
            bill = snapshot[source_pi].get("bill_no")
            number = row.get("invoice_no")
            if is_real_invoice_no(number) and is_real_invoice_no(bill) and number.strip() != bill.strip():
                _require_finance_review()
            group = snapshot[source_pi].get("invoice_group") or ""
            if group:
                groups[source_pi] = group
            continue
        # 尚未挂采购发票的行：真实发票号视为有票，占位号视为无票（fail-closed）
        label = "有票" if is_real_invoice_no(row.get("invoice_no")) else "无票"
        groups[f"第{row.get('idx') or '?'}行"] = label

    assert_single_invoice_type_group(groups)
    assert_settlement_fund_rail_consistency(
        {
            name: row.get("effective_fund_rail") or row.get("fund_rail") or ""
            for name, row in snapshot.items()
        },
        resolve_settlement_fund_rail(getattr(request, "custom_biz_mode", None)),
    )


def run_with_deadlock_retry(callback, *, attempts: int = 3, delay: float = 0.2):
    """Run a settlement lock acquisition, retrying InnoDB deadlocks cleanly.

    A deadlock aborts the whole transaction, so the retry first rolls it back to
    restore a usable connection. Only wrap work that performs no writes of its
    own (lock + authoritative read), otherwise the rollback would discard them.
    """
    import time

    for attempt in range(attempts):
        try:
            return callback()
        except frappe.QueryDeadlockError:
            frappe.db.rollback()
            if attempt >= attempts - 1:
                raise
            time.sleep(delay * (attempt + 1))
    return None


def _build_quota_conflict_message(snapshot: dict, requested_amount: float | None = None) -> str:
    if snapshot.get("requires_finance_review"):
        return _("发票归属不明确，已暂停整算。请财务核对所属公司、发票号码和来源单据。")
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

    if not request.company:
        _require_finance_review()
    # Resolve only the current request. Never backfill historical claims.
    pending = [(row, (request.company, row.invoice_no.strip())) for row in items
               if not row.get("source_pi") and is_real_invoice_no(row.get("invoice_no"))]
    candidates = _invoice_candidates({key for _, key in pending}, locked=True)
    missing = sorted({bill for _, (company, bill) in pending if not candidates[(company, bill)]})
    if missing and frappe.db.sql(
        """SELECT 1 FROM `tabPurchase Invoice`
           WHERE bill_no IN %(unresolved_bills)s AND docstatus < 2
           ORDER BY name LIMIT 1 FOR UPDATE""",
        {"unresolved_bills": missing},
    ):
        # Keep the pre-existing duplicate safeguard without revealing foreign records.
        _require_finance_review()
    for row, key in pending:
        matches = candidates[key]
        if not matches:
            # Preserve manual entry, but do not use a foreign invoice as its source.
            continue
        if len(matches) != 1 or matches[0].docstatus != 1:
            _require_finance_review()
        if not frappe.has_permission("Purchase Invoice", "read", doc=matches[0].name):
            _require_finance_review()
        row.source_pi = matches[0].name

    # 1.5 来源纯度 / 权威发票类型 / 资金轨（提交与保存的最后防线）。
    # 放在自动关联之后，这样真实发票号已经挂到采购发票上，判定才有权威来源。
    assert_reimbursement_request_settlement_sources(request)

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
    # 锁定读：占用额度必须在同一事务的锁定读下取得，否则会读到 REPEATABLE READ 旧快照。
    quota_map = get_purchase_invoices_quota_map(
        list(pi_requested.keys()), exclude_rr_name=exclude_name, locked=True
    )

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
        parents = {pii.name: pii.parent for pii in pii_rows}
        if any(row.get("source_pi_item") and (not row.get("source_pi")
               or parents.get(row.source_pi_item) != row.source_pi) for row in items):
            _require_finance_review()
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
        params: dict = {"bill_nos": list(unlinked_invoice_nos.keys()), "company": request.company}
        if exclude_name:
            params["exclude_rr"] = exclude_name
        existing_unlinked = frappe.db.sql(
            f"""
            SELECT rii.invoice_no, rr.name AS rr_name, rr.docstatus, rr.posting_date, rr.owner,
                   SUM(rii.amount) AS occupied_amount
            FROM `tabReimbursement Invoice Item` rii
            INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
            WHERE rr.docstatus < 2 AND rr.company = %(company)s
              {exclude_clause}
              AND TRIM(COALESCE(rii.invoice_no, '')) IN %(bill_nos)s
            GROUP BY rii.invoice_no, rr.name
            ORDER BY rii.invoice_no, rr.name LIMIT 1 FOR UPDATE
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
        locked=True,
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
    *,
    locked: bool = False,
) -> list[dict]:
    """Return server-verified source snapshots without writing a reimbursement draft.

    ``locked=True`` must be used inside a settlement write path: the invoice row
    locks are taken first and the remaining quota is read with locking reads.
    """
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

    quota_map = get_purchase_invoices_quota_map(
        invoice_names, exclude_rr_name=exclude_rr_name, locked=locked
    )
    candidates = []
    for invoice_name in invoice_names:
        invoice = frappe.get_doc("Purchase Invoice", invoice_name)
        invoice.check_permission("read")
        snapshot = quota_map.get(invoice_name)
        if snapshot and snapshot.get("requires_finance_review"):
            _require_finance_review()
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


def _release_reservations_safely(names: Iterable[str], *, reason: str) -> dict:
    """Release reservations one by one, containing per-record failures in hooks.

    Cancel/delete hooks must not be aborted by one dirty historical reservation,
    so failures are logged and reported instead of raised.
    """
    released: list[str] = []
    failed: list[dict] = []
    for name in names:
        try:
            _release_reservation_row(name, reason=reason)
            released.append(name)
        except Exception as exc:
            failed.append({"reservation": name, "error": str(exc)})
            frappe.log_error(
                title=_("整算单预留释放失败"),
                message=f"{name}\n{frappe.get_traceback()}",
            )
    return {"released": released, "failed": failed}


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
    stale = [row.name for row in reservations if row.active_source_key not in active_keys]
    _release_reservations_safely(stale, reason=_("整算单明细已删除"))


def release_all_reservations(request) -> None:
    """Release all claims when a draft reimbursement request is deleted or submitted doc is cancelled."""
    if not frappe.db.exists("DocType", "Reimbursement Source Reservation"):
        return

    names = frappe.get_all(
        "Reimbursement Source Reservation",
        filters={
            "reimbursement_request": request.name,
            "status": ["in", ACTIVE_RESERVATION_STATUSES],
        },
        pluck="name",
        order_by="name ASC",
    )
    _release_reservations_safely(names, reason=_("整算单作废或删除"))


def _release_reservation_row(name: str, *, reason: str = "") -> None:
    """Flip one reservation to ``Released`` with an audit comment, without link validation.

    ``frappe.db.set_value`` is used on purpose: a reservation whose Purchase
    Invoice / Reimbursement Request was removed long ago still carries dangling
    links, and a full ``doc.save()`` would fail link validation — turning an
    unrelated delete or cancel flow into a hard error. The audit reason is
    written as a comment on the reservation so the release stays traceable.
    """
    frappe.db.set_value(
        "Reimbursement Source Reservation", name, {"status": "Released"}
    )
    try:
        reservation = frappe.get_doc("Reimbursement Source Reservation", name)
        reservation.add_comment(
            "Info",
            _("【释放审计】预留已释放（原因：{0}；经办：{1}）").format(
                reason or "未注明", frappe.session.user
            ),
        )
    except Exception:
        # 状态已经释放成功；审计备注写失败不能回滚业务，但必须留下可追溯的错误日志。
        frappe.log_error(
            title=_("预留释放审计备注写入失败"),
            message=frappe.get_traceback(),
        )


def release_reservations_for_purchase_invoices(
    pi_names: Iterable[str] | str | None,
    *,
    reason: str = "",
) -> dict:
    """Mark active reservations of these Purchase Invoices as ``Released``.

    Reservations are audit records (who claimed which source, when); deleting
    them physically destroys that trail, so releasing is the only allowed exit.
    Returns ``{"released": [...], "failed": [{"reservation", "error"}]}`` so the
    caller can surface partial failures instead of swallowing them.
    """
    names = normalize_names(pi_names)
    result: dict = {"released": [], "failed": []}
    if not names or not frappe.db.exists("DocType", "Reimbursement Source Reservation"):
        return result

    for name in frappe.get_all(
        "Reimbursement Source Reservation",
        filters={
            "source_purchase_invoice": ["in", names],
            "status": ["in", ACTIVE_RESERVATION_STATUSES],
        },
        pluck="name",
        order_by="name ASC",
    ):
        try:
            _release_reservation_row(name, reason=reason)
            result["released"].append(name)
        except Exception as exc:
            result["failed"].append({"reservation": name, "error": str(exc)})
            frappe.log_error(
                title=_("采购发票预留释放失败"),
                message=f"{name}\n{frappe.get_traceback()}",
            )
    return result


def _make_candidates(
    invoice,
    items,
    existing_sources: set[str],
    quota_snapshot: dict | None = None,
    requested_amounts: dict[str, float] | None = None,
) -> list[dict]:
    """Return snapshots using remaining invoice & line quota, supporting partial split amounts."""
    allocations = _allocate_invoice_remaining(invoice, quota_snapshot=quota_snapshot)
    free_item_names = {
        item.name
        for item in items
        if item.name not in existing_sources and cint(getattr(item, "is_free_item", 0)) == 1
    }
    items = [
        item for item in items
        if item.name not in existing_sources and (flt(allocations.get(item.name)) > 0.0001 or item.name in free_item_names)
    ]
    if not items:
        return []

    requested_amounts = requested_amounts or {}
    target_amounts: dict[str, float] = {}

    if invoice.name in requested_amounts:
        pi_req = flt(requested_amounts[invoice.name], 2)
        paid_items = [item for item in items if item.name not in free_item_names]
        total_avail = flt(sum(flt(allocations[item.name]) for item in paid_items), 2)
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
        for idx, item in enumerate(paid_items):
            if idx == len(paid_items) - 1:
                target_amounts[item.name] = max(0.0, flt(remaining_req, 2))
            else:
                share = flt(allocations[item.name] / total_avail * pi_req, 2) if total_avail > 0 else 0.0
                share = min(share, remaining_req, flt(allocations[item.name], 2))
                target_amounts[item.name] = share
                remaining_req = flt(remaining_req - share, 2)
        for item in items:
            if item.name in free_item_names:
                target_amounts[item.name] = 0.0
    else:
        for item in items:
            if item.name in free_item_names:
                target_amounts[item.name] = 0.0
                continue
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
        is_free = item.name in free_item_names
        amount = 0.0 if is_free else flt(target_amounts.get(item.name, 0.0), 2)
        if not is_free and amount <= 0.0001:
            continue
        candidates.append(
            {
                "source_pi": invoice.name,
                "source_pi_item": item.name,
                "row": {
                    "item_name": item.item_name,
                    "description": getattr(item, "custom_spec_model", None) or item.description,
                    "custom_line_remark": getattr(item, "custom_line_remark", None) or ("随单赠品（全额折让）" if is_free else ""),
                    "qty": item.qty,
                    "uom": item.uom,
                    "rate": 0.0 if is_free else (flt(amount / item.qty, 9) if flt(item.qty) else flt(amount, 9)),
                    "amount": amount,
                    "is_free_item": 1 if is_free else 0,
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
    """Resolve the linked Tax Invoice name and the authoritative 有票/无票 label.

    Thin adapter over :func:`resolve_authoritative_invoice_type` so there is
    exactly one invoice-type rule in the app; it accepts a Purchase Invoice row
    or a ``frappe._dict`` view with just ``name`` / ``bill_no`` / ``supplier`` /
    ``custom_invoice_type``.
    """
    pi_name = (getattr(pi_doc, "name", None) or "").strip()
    bill_no = (getattr(pi_doc, "bill_no", None) or "").strip()
    tax_invoice = find_linked_tax_invoice(
        pi_name, bill_no, company or (getattr(pi_doc, "company", None) or "")
    )
    resolved = resolve_authoritative_invoice_type(
        bill_no=bill_no,
        custom_invoice_type=getattr(pi_doc, "custom_invoice_type", None),
        tax_invoice_type=(tax_invoice or {}).get("invoice_type"),
        tax_invoice_linked=bool(tax_invoice),
    )
    return (tax_invoice or {}).get("name") or "", resolved["label"]


def find_linked_tax_invoice(
    pi_name: str | None,
    bill_no: str | None,
    company: str | None,
) -> dict | None:
    """Resolve one invoice with the same precedence as the batched quota lookup."""
    if not company or not pi_name:
        return None
    rows = [{"name": pi_name, "company": company, "bill_no": bill_no}]
    conflicts = set()
    result = _load_linked_tax_invoices(rows, conflicts=conflicts)
    if conflicts:
        _require_finance_review()
    return result.get(pi_name)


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
    # 资金轨 / 权威发票类型 / 未提交 / 已付清 与额度占用必须在同一个锁定临界区内
    # 判定：先按稳定顺序加采购发票行锁，再用锁定读取最新已提交的占用额度。
    run_with_deadlock_retry(
        lambda: prepare_settlement_sources(
            company,
            pi_names,
            biz_mode,
            allow_paid_sources=allow_already_paid_backfill,
        )
    )
    quota_map = get_purchase_invoices_quota_map(pi_names, locked=True)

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

