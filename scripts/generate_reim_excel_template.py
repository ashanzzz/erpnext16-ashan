"""Generate the canonical & editable 17-column (A..Q) Reimbursement Excel template."""

import json
import sys
from pathlib import Path
import openpyxl
from openpyxl.styles import Alignment, Border, Font, Side


CANONICAL_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[1]
    / "ashan_cn_procurement"
    / "ashan_cn_procurement"
    / "print_engine"
    / "templates"
    / "reimbursement_voucher.xlsx"
)
USER_EDITABLE_PATH = Path(__file__).resolve().parents[1] / "docs" / "templates" / "整算单打印模板_可编辑版.xlsx"


def build_reimbursement_workbook() -> openpyxl.Workbook:
    """Create the equal-signatory 17-col (A..Q) A4 Landscape monochrome SimSun Excel template."""
    wb = openpyxl.Workbook()
    if getattr(wb, "_fonts", None):
        wb._fonts[0].name = "宋体"
        wb._fonts[0].size = 11
    ws = wb.active
    ws.title = "整算单"
    ws.views.sheetView[0].showGridLines = True

    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.page_margins.left = 0.3
    ws.page_margins.right = 0.3
    ws.page_margins.top = 0.3
    ws.page_margins.bottom = 0.45
    ws.page_margins.header = 0.5
    ws.page_margins.footer = 0.2
    ws.oddFooter.left.text = '&"宋体,Regular"&9单号：{{单号}}'
    ws.oddFooter.center.text = '&"宋体,Regular"&9第 &P 页 / 共 &N 页'
    ws.oddFooter.right.text = '&"宋体,Regular"&9打印时间：{{打印时间}} ｜ {{打印次数}}'

    # Exact 17-column (A..Q) pixel-locked width vector (MDW=8 -> 1213px total):
    # - All 4 vertical labels (A摘要/明细, G发议部门, K决裁) = exact 45px (width=5.0)
    # - Top-right 6 signatories (H:I, J, K:L, M:N, O:P, Q) = exact 120px EACH
    # - Decision 3 signatories (L:M, N:O, P:Q) = exact 145px EACH
    col_widths = {
        "A": 5.0,      # 45px: 摘要 / 明细
        "B": 11.0,     # 93px: 物料名称
        "C": 8.0,      # 69px
        "D": 11.0,     # 93px (C:D = 162px 规格型号)
        "E": 7.875,    # 68px: 数量
        "F": 9.375,    # 80px: 单价
        "G": 5.0,      # 45px: 发议部门 / 单位
        "H": 6.875,    # 60px: 金额
        "I": 6.875,    # 60px: 税额 (H:I = 120px 担当)
        "J": 14.375,   # 120px: 主任 / 合计金额
        "K": 5.0,      # 45px: 决裁
        "L": 8.75,     # 75px (K:L = 120px 代理)
        "M": 8.125,    # 70px (L:M = 145px 经 理)
        "N": 5.625,    # 50px (M:N = 120px 科 长)
        "O": 11.25,    # 95px (N:O = 145px 部 长)
        "P": 2.5,      # 25px (O:P = 120px 副经理)
        "Q": 14.375,   # 120px: 部署长 / 发票类型 (P:Q = 145px 总经理)
    }
    for col, w in col_widths.items():
        ws.column_dimensions[col].width = w
    ws.sheet_format.defaultColWidth = 9.0
    ws.sheet_format.defaultRowHeight = 23.25
    ws.sheet_format.customHeight = True

    black_thin = Side("thin", color="000000")
    black_med = Side("medium", color="000000")

    # Monochrome Pure Black (#000000) SimSun Hierarchy (no colored/tinted backgrounds)
    f_main_title = Font(name="宋体", size=18, bold=True, color="000000")
    f_subj_title = Font(name="宋体", size=11, bold=True, color="000000")
    f_other_head = Font(name="宋体", size=10, bold=True, color="000000")
    f_normal = Font(name="宋体", size=10, bold=False, color="000000")

    al_cc = Alignment(horizontal="center", vertical="center", shrink_to_fit=True)
    al_vert = Alignment(horizontal="center", vertical="center", text_rotation=255, shrink_to_fit=True)

    # Uniform 23.25pt Row Heights across Rows 1..22
    for r in range(1, 23):
        ws.row_dimensions[r].height = 23.25

    def style_rng(c1: int, r1: int, c2: int, r2: int, *, font=f_normal, align=al_cc) -> None:
        for row in ws.iter_rows(min_row=r1, max_row=r2, min_col=c1, max_col=c2):
            for cell in row:
                cell.font = font
                cell.alignment = align

    # Area 1 (Rows 1..4)
    ws.merge_cells("A1:F2")
    ws["A1"] = "整   算   单"
    style_rng(1, 1, 6, 2, font=f_main_title, align=al_cc)

    ws.merge_cells("A3:B3")
    ws["A3"] = "发议日期"
    style_rng(1, 3, 2, 3, font=f_other_head, align=al_cc)
    ws.merge_cells("C3:F3")
    ws["C3"] = "{{发议日期}}"
    style_rng(3, 3, 6, 3, font=f_normal, align=al_cc)

    ws.merge_cells("A4:B4")
    ws["A4"] = "报 销 人"
    style_rng(1, 4, 2, 4, font=f_other_head, align=al_cc)
    ws.merge_cells("C4:F4")
    ws["C4"] = "{{发议者}}"
    style_rng(3, 4, 6, 4, font=f_normal, align=al_cc)

    ws.merge_cells("G1:G4")
    ws["G1"] = "发议部门"
    style_rng(7, 1, 7, 4, font=f_other_head, align=al_vert)

    # 6 equal-width signatories (120px each), Row 4 date cell left completely blank
    for c1, c2, lbl in [
        (8, 9, "担当"), (10, 10, "主任"), (11, 12, "代理"),
        (13, 14, "科 长"), (15, 16, "副经理"), (17, 17, "部署长"),
    ]:
        if c2 > c1:
            ws.merge_cells(start_row=1, start_column=c1, end_row=1, end_column=c2)
            ws.merge_cells(start_row=2, start_column=c1, end_row=3, end_column=c2)
            ws.merge_cells(start_row=4, start_column=c1, end_row=4, end_column=c2)
        else:
            ws.merge_cells(start_row=2, start_column=c1, end_row=3, end_column=c2)
        ws.cell(1, c1, lbl)
        ws.cell(4, c1, "")
        style_rng(c1, 1, c2, 1, font=f_other_head, align=al_cc)
        style_rng(c1, 2, c2, 4, font=f_normal, align=al_cc)

    # Area 2 (Rows 5..9)
    ws.merge_cells("A5:A9")
    ws["A5"] = "摘要"
    style_rng(1, 5, 1, 9, font=f_other_head, align=al_vert)

    ws.merge_cells("B5:B6")
    ws["B5"] = "金 额"
    style_rng(2, 5, 2, 6, font=f_other_head, align=al_cc)

    ws["C5"] = "大 写"
    style_rng(3, 5, 3, 5, font=f_other_head, align=al_cc)
    ws.merge_cells("D5:J5")
    ws["D5"] = "{{金额大写}}"
    style_rng(4, 5, 10, 5, font=f_other_head, align=al_cc)

    ws["C6"] = "小 写"
    style_rng(3, 6, 3, 6, font=f_other_head, align=al_cc)
    ws.merge_cells("D6:J6")
    ws["D6"] = "{{金额小写}}"
    style_rng(4, 6, 10, 6, font=f_subj_title, align=al_cc)

    ws["B7"] = "供应商"
    style_rng(2, 7, 2, 7, font=f_other_head, align=al_cc)
    ws.merge_cells("C7:J7")
    ws["C7"] = "{{供应商}}"
    style_rng(3, 7, 10, 7, font=f_normal, align=al_cc)

    ws["B8"] = "支给区分"
    style_rng(2, 8, 2, 8, font=f_other_head, align=al_cc)
    ws.merge_cells("C8:J8")
    ws["C8"] = "{{支给区分}}"
    style_rng(3, 8, 10, 8, font=f_normal, align=al_cc)

    # 决裁 (col K = 45px matching A & G) + 3 equal-width deciders (145px each), Row 8 left blank
    ws.merge_cells("K5:K8")
    ws["K5"] = "决裁"
    style_rng(11, 5, 11, 8, font=f_other_head, align=al_vert)

    for c1, c2, lbl in [(12, 13, "经 理"), (14, 15, "部 长"), (16, 17, "总经理")]:
        ws.merge_cells(start_row=5, start_column=c1, end_row=5, end_column=c2)
        ws.merge_cells(start_row=6, start_column=c1, end_row=7, end_column=c2)
        ws.merge_cells(start_row=8, start_column=c1, end_row=8, end_column=c2)
        ws.cell(5, c1, lbl)
        ws.cell(8, c1, "")
        style_rng(c1, 5, c2, 5, font=f_other_head, align=al_cc)
        style_rng(c1, 6, c2, 8, font=f_normal, align=al_cc)

    ws["B9"] = "整算标题"
    style_rng(2, 9, 2, 9, font=f_other_head, align=al_cc)
    ws.merge_cells("C9:Q9")
    ws["C9"] = "{{整算标题}}"
    style_rng(3, 9, 17, 9, font=f_subj_title, align=al_cc)

    # Area 3: Detail Grid (Rows 10..21: Header + 11 Repeating Detail Rows)
    ws.merge_cells("A10:A21")
    ws["A10"] = "明细"
    style_rng(1, 10, 1, 21, font=f_other_head, align=al_vert)

    detail_spans = [
        (2, 2, "物料名称", "{{明细.物料名称}}"),
        (3, 4, "规格型号", "{{明细.规格型号}}"),
        (5, 5, "数量", "{{明细.数量}}"),
        (6, 6, "单价", "{{明细.单价}}"),
        (7, 7, "单位", "{{明细.单位}}"),
        (8, 8, "金额", "{{明细.金额}}"),
        (9, 9, "税额", "{{明细.税额}}"),
        (10, 10, "合计金额", "{{明细.合计金额}}"),
        (11, 13, "备注", "{{明细.备注}}"),
        (14, 16, "发票号", "{{明细.发票号}}"),
        (17, 17, "发票类型", "{{明细.发票类型}}"),
    ]
    for c1, c2, title, _ in detail_spans:
        if c2 > c1:
            ws.merge_cells(start_row=10, start_column=c1, end_row=10, end_column=c2)
        ws.cell(10, c1, title)
        style_rng(c1, 10, c2, 10, font=f_other_head, align=al_cc)

    for r in range(11, 22):
        for c1, c2, _, tok in detail_spans:
            if c2 > c1:
                ws.merge_cells(start_row=r, start_column=c1, end_row=r, end_column=c2)
            if r == 11:
                ws.cell(r, c1, tok)
            style_rng(c1, r, c2, r, font=f_normal, align=al_cc)

    # Row 22: 7-block Cashier Bar aligned on A..Q
    ws.merge_cells("A22:B22")
    ws["A22"] = "出纳确认"
    style_rng(1, 22, 2, 22, font=f_other_head, align=al_cc)

    ws.merge_cells("C22:D22")
    ws["C22"] = "报销人"
    style_rng(3, 22, 4, 22, font=f_other_head, align=al_cc)

    ws.merge_cells("E22:F22")
    ws["E22"] = ""
    style_rng(5, 22, 6, 22, font=f_normal, align=al_cc)

    ws.merge_cells("G22:I22")
    ws["G22"] = "报销人"
    style_rng(7, 22, 9, 22, font=f_other_head, align=al_cc)

    ws.merge_cells("J22:K22")
    ws["J22"] = ""
    style_rng(10, 22, 11, 22, font=f_normal, align=al_cc)

    ws.merge_cells("L22:M22")
    ws["L22"] = "领款日期"
    style_rng(12, 22, 13, 22, font=f_other_head, align=al_cc)

    ws.merge_cells("N22:Q22")
    ws["N22"] = "　　年　   月　   日"
    style_rng(14, 22, 17, 22, font=f_normal, align=al_cc)

    # Borders across A1:Q22 (clean thin interior grid + medium outer & section borders)
    for r in range(1, 23):
        for c in range(1, 18):
            top = black_med if r in (1, 5, 10, 22) else black_thin
            bottom = black_med if r in (4, 9, 21, 22) else black_thin
            if c == 1 and r in range(5, 22):
                top = black_med if r in (5, 10) else black_thin
                bottom = black_med if r in (9, 21) else black_thin
            left = black_med if c == 1 else black_thin
            right = black_med if c == 17 else black_thin
            ws.cell(r, c).border = Border(left=left, right=right, top=top, bottom=bottom)

    ws.print_area = "A1:Q22"
    return wb


def main() -> None:
    """Save canonical print_engine template and editable workspace Excel template."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ashan_cn_procurement"))
    from ashan_cn_procurement.print_engine.schema_renderer import get_factory_reimbursement_schema

    wb = build_reimbursement_workbook()
    for path in (CANONICAL_TEMPLATE_PATH, USER_EDITABLE_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(path)
        print(f"Saved Excel print template: {path}")
    # Include a data-free, reproducible factory layout in clean installs, without committing Excel files.
    schema = get_factory_reimbursement_schema()
    snapshot = CANONICAL_TEMPLATE_PATH.with_suffix(".json")
    output = json.dumps(schema, ensure_ascii=False, separators=(",", ":")).replace("},{", "},\n{")
    snapshot.write_text(output + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
