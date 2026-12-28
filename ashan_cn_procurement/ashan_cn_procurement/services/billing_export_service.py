# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

import io
import re
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

import frappe
from frappe.utils import flt, today
from ashan_cn_procurement.services.authorization_service import (
    assert_company_access,
    assert_page_access,
)
from ashan_cn_procurement.services.permission_query_service import assert_doctype_permission


# 统一 Ashan 工业级报表样式 Token
FONT_FAMILY = "Microsoft YaHei"
HEADER_FILL = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
SUBHEADER_FILL = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
TOTAL_FILL = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
HIGHLIGHT_FILL = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")

THIN_BORDER = Border(
    left=Side("thin", color="CBD5E1"),
    right=Side("thin", color="CBD5E1"),
    top=Side("thin", color="CBD5E1"),
    bottom=Side("thin", color="CBD5E1"),
)
DOUBLE_BOTTOM_BORDER = Border(
    left=Side("thin", color="CBD5E1"),
    right=Side("thin", color="CBD5E1"),
    top=Side("thin", color="CBD5E1"),
    bottom=Side("double", color="0F172A"),
)

CURRENCY_FORMAT = "¥#,##0.00"


def _style_header_row(ws, row_idx, max_col):
    for col in range(1, max_col + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.font = Font(name=FONT_FAMILY, size=11, bold=True, color="1E293B")
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER
    ws.row_dimensions[row_idx].height = 28


def _auto_fit_columns(ws, max_col):
    for col in range(1, max_col + 1):
        col_letter = get_column_letter(col)
        max_len = 0
        for row in range(1, ws.max_row + 1):
            val = ws.cell(row=row, column=col).value
            if val is not None:
                str_val = str(val)
                val_len = sum(2 if ord(c) > 127 else 1 for c in str_val)
                if val_len > max_len:
                    max_len = val_len
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 11), 48)


def _safe_sheet_title(raw_title, used_titles):
    """清理 Excel Sheet 非法字符并限制 31 字符内，防止重名冲突。"""
    cleaned = re.sub(r"[\\/*?:\[\]]", "_", str(raw_title or "账户")).strip() or "账户"
    base = cleaned[:31]
    candidate = base
    idx = 2
    while candidate in used_titles:
        suffix = f"_{idx}"
        candidate = f"{base[:31 - len(suffix)]}{suffix}"
        idx += 1
    used_titles.add(candidate)
    return candidate


def _populate_account_ledger_sheet(ws, company, period, start_month, account_ledger):
    """按统一四柱守恒账簿格式填充单个资金账户 Sheet。"""
    acct_name = account_ledger.get("account_name") or account_ledger.get("account") or "资金账户"
    rows = account_ledger.get("rows") or []
    opening_bal = flt(account_ledger.get("opening_balance"))
    total_income = flt(account_ledger.get("total_income"))
    total_expense = flt(account_ledger.get("total_expense"))
    closing_bal = flt(account_ledger.get("closing_balance"))

    ws.views.sheetView[0].showGridLines = True
    headers = [
        "序号", "记账日期", "项目", "规格", "数量", "单位", "单价", "收入", "支出", "动态结余",
        "备注", "凭证类型", "整算单号", "整算类型", "付款凭证号", "对方公司", "发票号", "制单人",
    ]
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    title_cell = ws.cell(row=1, column=1, value=f"{company} · 【{acct_name}】明细账 ({period})")
    title_cell.font = Font(name=FONT_FAMILY, size=14, bold=True, color="0F172A")
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 36

    for col_idx, h in enumerate(headers, 1):
        ws.cell(row=2, column=col_idx, value=h)
    _style_header_row(ws, 2, len(headers))

    # 首行：上期结转 (期初)
    r_idx = 3
    opening_date = f"{start_month}-01"
    ws.cell(row=r_idx, column=1, value=0)
    ws.cell(row=r_idx, column=2, value=opening_date)
    ws.cell(row=r_idx, column=3, value="【上期结转 (期初余额)】")
    ws.cell(row=r_idx, column=4, value="-")
    ws.cell(row=r_idx, column=5, value=None)
    ws.cell(row=r_idx, column=6, value="")
    ws.cell(row=r_idx, column=7, value=None)
    ws.cell(row=r_idx, column=8, value="-")
    ws.cell(row=r_idx, column=9, value="-")
    c_op = ws.cell(row=r_idx, column=10, value=opening_bal)
    c_op.number_format = CURRENCY_FORMAT
    ws.cell(row=r_idx, column=11, value="会计总账科目期初结转")
    ws.cell(row=r_idx, column=12, value="期初结转")
    ws.cell(row=r_idx, column=13, value="-")
    ws.cell(row=r_idx, column=14, value="-")
    ws.cell(row=r_idx, column=15, value="-")
    ws.cell(row=r_idx, column=16, value="-")
    ws.cell(row=r_idx, column=17, value="-")
    ws.cell(row=r_idx, column=18, value="系统结转")

    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=r_idx, column=c)
        cell.font = Font(name=FONT_FAMILY, size=10, bold=True, color="475569")
        cell.fill = SUBHEADER_FILL
        cell.border = THIN_BORDER
        if c in (1, 2, 6, 12, 13, 14, 15, 17, 18):
            cell.alignment = Alignment(horizontal="center", vertical="center")
        elif c in (5, 7, 8, 9, 10):
            cell.alignment = Alignment(horizontal="right", vertical="center")
        else:
            cell.alignment = Alignment(horizontal="left", vertical="center")
    r_idx += 1

    # 数据行
    for idx, r in enumerate(rows, 1):
        is_hw = bool(r.get("is_highlight") or r.get("item_name") == "五金一批")
        is_folded = bool(r.get("is_bill_folded"))
        ws.cell(row=r_idx, column=1, value=r.get("seq") or idx)
        ws.cell(row=r_idx, column=2, value=str(r.get("posting_date") or r.get("date") or ""))
        ws.cell(row=r_idx, column=3, value=r.get("item_name_full") or r.get("item_name") or "-")
        ws.cell(row=r_idx, column=4, value=r.get("specification_full") or r.get("specification") or "-")

        qty_val = None if is_folded or r.get("qty") is None else flt(r.get("qty"))
        uom_val = "" if is_folded else (r.get("uom") or "")
        rate_val = None if is_folded or r.get("unit_price") is None else flt(r.get("unit_price"))
        ws.cell(row=r_idx, column=5, value=qty_val if (qty_val is not None and qty_val > 0) else None)
        ws.cell(row=r_idx, column=6, value=uom_val)
        c_rate = ws.cell(row=r_idx, column=7, value=rate_val if (rate_val is not None and rate_val > 0) else None)
        if rate_val is not None and rate_val > 0:
            c_rate.number_format = CURRENCY_FORMAT

        inc_val = flt(r.get("income")) if r.get("income") else None
        exp_val = flt(r.get("expense")) if r.get("expense") else None
        c_inc = ws.cell(row=r_idx, column=8, value=inc_val if inc_val else None)
        if inc_val:
            c_inc.number_format = CURRENCY_FORMAT
        c_exp = ws.cell(row=r_idx, column=9, value=exp_val if exp_val else None)
        if exp_val:
            c_exp.number_format = CURRENCY_FORMAT
        c_bal = ws.cell(row=r_idx, column=10, value=flt(r.get("balance")))
        c_bal.number_format = CURRENCY_FORMAT

        ws.cell(row=r_idx, column=11, value=r.get("remark_full") or r.get("remark") or "-")
        ws.cell(row=r_idx, column=12, value=r.get("voucher_type_label") or r.get("voucher_type") or "-")
        ws.cell(row=r_idx, column=13, value=r.get("settlement_no") or "-")
        ws.cell(row=r_idx, column=14, value=r.get("settlement_type") or "-")
        ws.cell(row=r_idx, column=15, value=r.get("payment_voucher_no_full") or r.get("payment_voucher_no") or r.get("voucher_no") or "-")
        ws.cell(row=r_idx, column=16, value=r.get("counterparty") or "-")
        ws.cell(row=r_idx, column=17, value=r.get("invoice_no") or "-")
        ws.cell(row=r_idx, column=18, value=r.get("creator") or "-")

        for c in range(1, len(headers) + 1):
            cell = ws.cell(row=r_idx, column=c)
            cell.font = Font(name=FONT_FAMILY, size=10, bold=is_hw)
            cell.border = THIN_BORDER
            if is_hw:
                cell.fill = HIGHLIGHT_FILL
            if c in (1, 2, 6, 12, 13, 14, 15, 17, 18):
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif c in (5, 7, 8, 9, 10):
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")
        r_idx += 1

    # 底部四柱守恒合计行
    ws.cell(row=r_idx, column=1, value="合计")
    ws.cell(row=r_idx, column=3, value=f"本期发生与期末结余（共 {len(rows)} 笔）")
    c_tot_inc = ws.cell(row=r_idx, column=8, value=total_income if total_income > 0 else 0.0)
    c_tot_inc.number_format = CURRENCY_FORMAT
    c_tot_exp = ws.cell(row=r_idx, column=9, value=total_expense)
    c_tot_exp.number_format = CURRENCY_FORMAT
    c_cls_bal = ws.cell(row=r_idx, column=10, value=closing_bal)
    c_cls_bal.number_format = CURRENCY_FORMAT
    ws.cell(
        row=r_idx,
        column=11,
        value=f"期初 ¥{opening_bal:,.2f} + 流入 ¥{total_income:,.2f} - 支出 ¥{total_expense:,.2f} = 期末 ¥{closing_bal:,.2f}",
    )

    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=r_idx, column=c)
        cell.font = Font(name=FONT_FAMILY, size=11, bold=True, color="0F172A")
        cell.fill = TOTAL_FILL
        cell.border = DOUBLE_BOTTOM_BORDER
        if c in (5, 7, 8, 9, 10):
            cell.alignment = Alignment(horizontal="right", vertical="center")
        elif c in (1, 2, 6, 12, 13, 14, 15, 17, 18):
            cell.alignment = Alignment(horizontal="center", vertical="center")
        else:
            cell.alignment = Alignment(horizontal="left", vertical="center")

    _auto_fit_columns(ws, len(headers))


def _populate_hardware_sheet(ws, company, period, rows, total_amt):
    """填充吉众「五金」汇总明细表。"""
    ws.views.sheetView[0].showGridLines = True
    headers = ["序号", "记账日期", "零配件/五金名称", "规格", "数量", "单价", "金额合计", "对方公司", "发票号", "整算单号", "整算类型", "付款凭证号", "备注说明"]
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    t_cell = ws.cell(row=1, column=1, value=f"{company} · 五金明细 ({period})")
    t_cell.font = Font(name=FONT_FAMILY, size=14, bold=True)
    t_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 36

    for i, h in enumerate(headers, 1):
        ws.cell(row=2, column=i, value=h)
    _style_header_row(ws, 2, len(headers))

    r_idx = 3
    for idx, r in enumerate(rows, 1):
        ws.cell(row=r_idx, column=1, value=idx)
        ws.cell(row=r_idx, column=2, value=str(r.get("posting_date") or r.get("date") or ""))
        ws.cell(row=r_idx, column=3, value=r.get("item_name_full") or r.get("name") or "")
        ws.cell(row=r_idx, column=4, value=r.get("specification_full") or r.get("specification") or "-")
        ws.cell(row=r_idx, column=5, value=flt(r.get("qty") or 1))

        c_prc = ws.cell(row=r_idx, column=6, value=flt(r.get("unit_price")))
        c_prc.number_format = CURRENCY_FORMAT

        c_amt = ws.cell(row=r_idx, column=7, value=flt(r.get("total_amount")))
        c_amt.number_format = CURRENCY_FORMAT

        ws.cell(row=r_idx, column=8, value=r.get("counterparty") or "-")
        ws.cell(row=r_idx, column=9, value=r.get("invoice_no") or "-")
        ws.cell(row=r_idx, column=10, value=r.get("settlement_no") or "-")
        ws.cell(row=r_idx, column=11, value=r.get("settlement_type") or "-")
        ws.cell(row=r_idx, column=12, value=r.get("payment_voucher_no_full") or r.get("payment_voucher_no") or r.get("voucher_no") or "-")
        ws.cell(row=r_idx, column=13, value=r.get("remark_full") or r.get("remark") or r.get("note") or "-")

        for c in range(1, len(headers) + 1):
            cell = ws.cell(row=r_idx, column=c)
            cell.font = Font(name=FONT_FAMILY, size=10)
            cell.border = THIN_BORDER
            if c in (1, 2, 9, 10, 11, 12):
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif c in (5, 6, 7):
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")
        r_idx += 1

    ws.cell(row=r_idx, column=1, value="合计")
    ws.cell(row=r_idx, column=3, value=f"五金总计 (共 {len(rows)} 项)")
    c_tot = ws.cell(row=r_idx, column=7, value=flt(total_amt))
    c_tot.number_format = CURRENCY_FORMAT

    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=r_idx, column=c)
        cell.font = Font(name=FONT_FAMILY, size=11, bold=True)
        cell.fill = TOTAL_FILL
        cell.border = DOUBLE_BOTTOM_BORDER
        if c in (5, 6, 7):
            cell.alignment = Alignment(horizontal="right", vertical="center")
        elif c in (1, 2, 9, 10, 11, 12):
            cell.alignment = Alignment(horizontal="center", vertical="center")
        else:
            cell.alignment = Alignment(horizontal="left", vertical="center")

    _auto_fit_columns(ws, len(headers))


def _build_dynamic_billing_workbook(data, include_hardware=False):
    """根据动态扫描到的全部资金账户构建标准多 Sheet 工作簿。"""
    period = data.get("period_month") or today()[:7]
    start_month = data.get("start_month") or period[:7]
    company = data.get("company") or ""
    accounts = data.get("accounts") or []

    wb = openpyxl.Workbook()
    used_titles = set()

    if accounts:
        for idx, acc in enumerate(accounts):
            title = _safe_sheet_title(acc.get("account_name") or acc.get("account"), used_titles)
            ws = wb.active if idx == 0 else wb.create_sheet(title=title)
            ws.title = title
            _populate_account_ledger_sheet(ws, company, period, start_month, acc)
    else:
        ws = wb.active
        ws.title = _safe_sheet_title("暂无账户", used_titles)
        ws.cell(row=1, column=1, value=f"{company} 当前未启用现金或银行科目")

    if include_hardware:
        hw_title = _safe_sheet_title("五金", used_titles)
        ws_hw = wb.create_sheet(title=hw_title)
        _populate_hardware_sheet(
            ws_hw,
            company,
            period,
            data.get("hardware_rows") or [],
            (data.get("summary") or {}).get("hardware_total", 0.0),
        )

    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return out.getvalue(), period


@frappe.whitelist(methods=["GET", "POST"])
def export_qifu_billing_excel(period_month=None, end_month=None):
    """动态按天津祺富机械加工有限公司全部现金/银行科目分 Sheet 导出 .xlsx。"""
    assert_page_access("qifu-billing-workbench", "export")
    assert_company_access("天津祺富机械加工有限公司")
    assert_doctype_permission("Purchase Invoice", "read")
    from ashan_cn_procurement.ashan_cn_procurement.page.qifu_billing_workbench.qifu_billing_workbench import (
        get_qifu_billing_data,
    )

    data = get_qifu_billing_data(period_month=period_month, end_month=end_month)
    content, period = _build_dynamic_billing_workbook(data, include_hardware=False)
    frappe.response["filename"] = f"{period}_祺富机械_账单明细.xlsx"
    frappe.response["filecontent"] = content
    frappe.response["type"] = "binary"


@frappe.whitelist(methods=["GET", "POST"])
def export_jizhong_billing_excel(period_month=None, mode="single_month", end_month=None):
    """动态按天津吉众科技有限公司全部现金/银行科目及五金分 Sheet 导出 .xlsx。"""
    assert_page_access("jizhong-billing-workbench", "export")
    assert_company_access("天津吉众科技有限公司")
    assert_doctype_permission("Purchase Invoice", "read")
    from ashan_cn_procurement.ashan_cn_procurement.page.jizhong_billing_workbench.jizhong_billing_workbench import (
        get_jizhong_billing_data,
    )

    data = get_jizhong_billing_data(period_month=period_month, end_month=end_month)
    content, period = _build_dynamic_billing_workbook(data, include_hardware=True)
    if mode == "all":
        suffix = "全量大账簿"
    elif data.get("is_range"):
        suffix = "区间汇总账单"
    else:
        suffix = "单月账单"
    frappe.response["filename"] = f"{period}_吉众科技_{suffix}.xlsx"
    frappe.response["filecontent"] = content
    frappe.response["type"] = "binary"
