"""Unified native HTML/CSS JSON Schema print engine for Ashan Print Studio.

Renders structural grid templates (version 1) identically in both the WYSIWYG
Studio preview and browser print dialogs, eliminating Excel->HTML translation
drift while supporting one-time lossless conversion from existing .xlsx files.
"""

from __future__ import annotations

import copy
import html
import io
import json
import math
import re
from pathlib import Path
from typing import Any

from ashan_cn_procurement.print_engine.excel_template_renderer import (
    ExcelPrintTemplate,
    TEMPLATE_DIR,
    amount_to_chinese_upper,
)

_TOKEN_RE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_SAFE_IMG_DATA_RE = re.compile(r"^data:image/(png|jpeg|jpg|gif|webp|svg\+xml);base64,[A-Za-z0-9+/=]+$")

MAX_SCHEMA_ROWS = 250
MAX_SCHEMA_COLS = 64
MAX_SCHEMA_CELLS = MAX_SCHEMA_ROWS * MAX_SCHEMA_COLS
MAX_SCHEMA_TEXT_CHARS = 12000
MAX_SCHEMA_IMAGE_B64_CHARS = 3 * 1024 * 1024


FONT_FAMILY_MAP = {
    "simsun": '"SimSun", "Songti SC", "Noto Serif CJK SC", "Source Han Serif SC", serif',
    "simhei": '"SimHei", "Heiti SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif',
    "yahei": '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif',
    "kaiti": '"KaiTi", "Kaiti SC", "STKaiti", serif',
    "mono": '"Consolas", "Courier New", "SimSun", monospace',
}

VALID_ROW_REPEAT = ("print_title", "every_page", "first_page_only", "last_page_only")
VALID_PAGINATION_MODES = ("expand", "fixed_page", "card_per_page")
VALID_CELL_FORMATS = ("auto", "money", "money_yen", "int", "pct")
VALID_WIDGET_TYPES = ("text", "qrcode", "barcode", "image")

PAPER_SIZE_PRESETS: dict[str, dict[str, Any]] = {
    "A4": {"label": "A4", "w_mm": 210.0, "h_mm": 297.0},
    "A5": {"label": "A5", "w_mm": 148.0, "h_mm": 210.0},
    "DL": {"label": "DL信封", "w_mm": 110.0, "h_mm": 220.0},
    "241-1": {"label": "送货联单", "w_mm": 241.0, "h_mm": 140.0},
    "Custom": {"label": "自定义", "w_mm": 210.0, "h_mm": 297.0},
}


def _resolve_paper_dims(
    paper_size: str | None,
    orientation: str | None,
    width_mm: Any = None,
    height_mm: Any = None,
) -> tuple[str, str, float, float]:
    ps = str(paper_size or "A4").strip()
    if ps not in PAPER_SIZE_PRESETS:
        ps = "A4"
    ori = "portrait" if orientation == "portrait" else "landscape"
    if ps == "Custom":
        w = max(50.0, min(600.0, round(float(width_mm or 210.0), 1)))
        h = max(50.0, min(600.0, round(float(height_mm or 297.0), 1)))
        return ps, ori, w, h
    preset = PAPER_SIZE_PRESETS[ps]
    short_s = min(float(preset["w_mm"]), float(preset["h_mm"]))
    long_s = max(float(preset["w_mm"]), float(preset["h_mm"]))
    if ori == "portrait":
        return ps, ori, short_s, long_s
    return ps, ori, long_s, short_s

PRINT_PAGE_BAND_FIELDS: list[dict[str, str]] = [
    {"token": "{{单号}}", "label": "单号", "sample": "BX-2026-00086"},
    {"token": "{{总计.合计金额}}", "label": "整单总金额", "sample": "7,136.00"},
    {"token": "{{总计.合计大写}}", "label": "整单总金额大写", "sample": "柒仟壹佰叁拾陆元整"},
    {"token": "{{总计.金额}}", "label": "整单不含税", "sample": "7,136.00"},
    {"token": "{{总计.税额}}", "label": "整单税额", "sample": "0.00"},
    {"token": "{{本页.合计金额}}", "label": "本页小计金额", "sample": "4,748.00"},
    {"token": "{{本页.合计大写}}", "label": "本页小计大写", "sample": "肆仟柒佰肆拾捌元整"},
    {"token": "{{本页.金额}}", "label": "本页不含税", "sample": "4,748.00"},
    {"token": "{{本页.税额}}", "label": "本页税额", "sample": "0.00"},
    {"token": "{{页码}}", "label": "当前页码", "sample": "1"},
    {"token": "{{总页数}}", "label": "总页数", "sample": "2"},
    {"token": "{{本页行数}}", "label": "本页明细行数", "sample": "11"},
    {"token": "{{总行数}}", "label": "全单明细总行数", "sample": "15"},
    {"token": "{{公司名称}}", "label": "公司全称", "sample": "天津吉众科技有限公司"},
    {"token": "{{公司简称}}", "label": "公司简称", "sample": "吉众"},
    {"token": "{{制单人}}", "label": "制单人", "sample": "孟祥山"},
    {"token": "{{打印时间}}", "label": "打印时间", "sample": "2026-11-28 11:30"},
    {"token": "{{打印次数}}", "label": "打印次数", "sample": "第 1 次打印"},
]


def _parse_money(val: Any) -> float:
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    cleaned = re.sub(r"[^0-9.\-]", "", str(val))
    try:
        return float(cleaned) if cleaned else 0.0
    except ValueError:
        return 0.0

BORDER_CSS_MAP = {
    "none": "none",
    "thin": "1px solid #000000",
    "medium": "2px solid #000000",
    "thick": "2px solid #000000",
    "dotted": "1px dotted #000000",
    "hair": "1px dotted #000000",
    "dashed": "1px dashed #000000",
    "double": "3px double #000000",
}

BORDER_RANK_MAP = {
    "none": 0,
    "dotted": 1,
    "hair": 1,
    "dashed": 2,
    "thin": 3,
    "medium": 4,
    "thick": 4,
    "double": 5,
}

PRINT_DOCTYPE_FIELD_CATALOG: dict[str, dict[str, Any]] = {
    "Reimbursement Request": {
        "label": "整算申请单",
        "detail_prefix": "明细",
        "header_fields": [
            {"token": "{{单号}}", "label": "单号", "sample": "BX-2026-00086"},
            {"token": "{{发议日期}}", "label": "发议日期 (YYYY 年 MM 月 DD 日)", "sample": "2026 年 10 月 31 日"},
            {"token": "{{单据日期}}", "label": "单据日期 (YYYY-MM-DD)", "sample": "2026-10-31"},
            {"token": "{{发议者}}", "label": "报销人/经办摘要 (公司 + 姓名)", "sample": "公司：吉众　　姓名：孟祥山"},
            {"token": "{{报销人}}", "label": "报销人姓名", "sample": "孟祥山"},
            {"token": "{{公司名称}}", "label": "公司全称", "sample": "天津吉众科技有限公司"},
            {"token": "{{公司简称}}", "label": "公司简称", "sample": "吉众"},
            {"token": "{{制单人}}", "label": "制单人姓名", "sample": "孟祥山"},
            {"token": "{{金额大写}}", "label": "整单大写", "sample": "柒仟壹佰叁拾陆元整"},
            {"token": "{{金额小写}}", "label": "整单小写 (千分位无¥)", "sample": "7,136.00"},
            {"token": "{{本页.合计大写}}", "label": "本页金额大写", "sample": "柒仟壹佰叁拾陆元整"},
            {"token": "{{本页.合计金额}}", "label": "本页金额小写", "sample": "7,136.00"},
            {"token": "{{总计.合计大写}}", "label": "全单总计大写", "sample": "柒仟壹佰叁拾陆元整"},
            {"token": "{{总计.合计金额}}", "label": "全单总计小写", "sample": "7,136.00"},
            {"token": "{{供应商}}", "label": "供应商摘要", "sample": "其他供应商（天津栢源梧桐餐饮有限公司）"},
            {"token": "{{支给区分}}", "label": "支给区分勾选行", "sample": "☑︎ 报销        □ 现金        □ 电汇"},
            {"token": "{{整算标题}}", "label": "整算标题", "sample": "招待餐费"},
            {"token": "{{单据状态}}", "label": "付款/单据状态", "sample": "已结清"},
            {"token": "{{出账账单}}", "label": "出账账单科目", "sample": "现金-孟祥山"},
            {"token": "{{关联采购发票}}", "label": "关联采购发票号", "sample": "FP-00109"},
            {"token": "{{打印时间}}", "label": "打印时间", "sample": "2026-11-28 10:30"},
            {"token": "{{打印次数}}", "label": "打印次数", "sample": "第 1 次打印"},
        ],
        "detail_fields": [
            {"token": "{{明细.序号}}", "label": "序号", "sample": "1"},
            {"token": "{{明细.物料名称}}", "label": "物料名称", "sample": "招待餐费"},
            {"token": "{{明细.规格型号}}", "label": "规格型号", "sample": "桌餐"},
            {"token": "{{明细.数量}}", "label": "数量", "sample": "1.00"},
            {"token": "{{明细.单价}}", "label": "单价", "sample": "4,700.99"},
            {"token": "{{明细.单位}}", "label": "单位", "sample": "个"},
            {"token": "{{明细.金额}}", "label": "金额 (不含税)", "sample": "4,748.00"},
            {"token": "{{明细.税额}}", "label": "税额", "sample": "0.00"},
            {"token": "{{明细.合计金额}}", "label": "合计金额", "sample": "4,748.00"},
            {"token": "{{明细.备注}}", "label": "明细备注", "sample": "招待餐费"},
            {"token": "{{明细.发票号}}", "label": "发票号", "sample": "26122000001452711436"},
            {"token": "{{明细.发票类型}}", "label": "发票类型", "sample": "普通发票"},
        ],
    },
    "Purchase Order": {
        "label": "采购订单",
        "detail_prefix": "明细",
        "header_fields": [
            {"token": "{{单号}}", "label": "订单号", "sample": "CG-2026-00012"},
            {"token": "{{单据日期}}", "label": "下单日期", "sample": "2026-11-28"},
            {"token": "{{发议日期}}", "label": "中文日期 (YYYY 年 MM 月 DD 日)", "sample": "2026 年 11 月 28 日"},
            {"token": "{{交货日期}}", "label": "要求到货日期", "sample": "2026-12-05"},
            {"token": "{{发议者}}", "label": "公司 + 制单人", "sample": "公司：祺富　　姓名：管理员"},
            {"token": "{{公司名称}}", "label": "公司全称", "sample": "天津市祺富汽车配件有限公司"},
            {"token": "{{公司简称}}", "label": "公司简称", "sample": "祺富"},
            {"token": "{{制单人}}", "label": "经办人", "sample": "管理员"},
            {"token": "{{供应商}}", "label": "供应商名称", "sample": "示例精密机械有限公司"},
            {"token": "{{金额大写}}", "label": "价税合计大写", "sample": "壹万壹仟叁佰元整"},
            {"token": "{{金额小写}}", "label": "价税合计小写", "sample": "11,300.00"},
            {"token": "{{本页.合计大写}}", "label": "本页金额大写", "sample": "壹万壹仟叁佰元整"},
            {"token": "{{本页.合计金额}}", "label": "本页金额小写", "sample": "11,300.00"},
            {"token": "{{总计.合计金额}}", "label": "全单总计小写", "sample": "11,300.00"},
            {"token": "{{不含税合计}}", "label": "不含税合计", "sample": "10,000.00"},
            {"token": "{{税额合计}}", "label": "税额合计", "sample": "1,300.00"},
            {"token": "{{业务模式}}", "label": "业务模式", "sample": "常规采购"},
            {"token": "{{单据状态}}", "label": "单据状态", "sample": "待收货开票"},
            {"token": "{{备注}}", "label": "整单备注", "sample": "请按期送货并附随货清单"},
            {"token": "{{打印时间}}", "label": "打印时间", "sample": "2026-11-28 10:30"},
            {"token": "{{打印次数}}", "label": "打印次数", "sample": "第 1 次打印"},
        ],
        "detail_fields": [
            {"token": "{{明细.序号}}", "label": "序号", "sample": "1"},
            {"token": "{{明细.物料编码}}", "label": "物料编码", "sample": "MAT-001"},
            {"token": "{{明细.物料名称}}", "label": "物料名称", "sample": "不锈钢螺栓"},
            {"token": "{{明细.规格型号}}", "label": "规格型号", "sample": "M8x25"},
            {"token": "{{明细.数量}}", "label": "采购数量", "sample": "100.00"},
            {"token": "{{明细.单位}}", "label": "单位", "sample": "个"},
            {"token": "{{明细.单价}}", "label": "含税/不含税单价", "sample": "100.00"},
            {"token": "{{明细.金额}}", "label": "金额", "sample": "10,000.00"},
            {"token": "{{明细.税率}}", "label": "税率", "sample": "13.00%"},
            {"token": "{{明细.税额}}", "label": "税额", "sample": "1,300.00"},
            {"token": "{{明细.合计金额}}", "label": "价税合计", "sample": "11,300.00"},
            {"token": "{{明细.备注}}", "label": "行备注", "sample": "标准包装"},
        ],
    },
    "Purchase Receipt": {
        "label": "采购入库单",
        "detail_prefix": "明细",
        "header_fields": [
            {"token": "{{单号}}", "label": "入库单号", "sample": "RK-2026-00088"},
            {"token": "{{单据日期}}", "label": "入库日期", "sample": "2026-11-28"},
            {"token": "{{发议日期}}", "label": "中文日期", "sample": "2026 年 11 月 28 日"},
            {"token": "{{发议者}}", "label": "公司 + 制单人", "sample": "公司：祺富　　姓名：仓管员"},
            {"token": "{{公司名称}}", "label": "公司全称", "sample": "天津市祺富汽车配件有限公司"},
            {"token": "{{公司简称}}", "label": "公司简称", "sample": "祺富"},
            {"token": "{{制单人}}", "label": "收货/制单人", "sample": "仓管员"},
            {"token": "{{供应商}}", "label": "供应商名称", "sample": "示例材料供应商"},
            {"token": "{{默认仓库}}", "label": "收货仓库", "sample": "主原料仓 - 祺富"},
            {"token": "{{金额大写}}", "label": "入库金额大写", "sample": "伍仟元整"},
            {"token": "{{金额小写}}", "label": "入库金额小写", "sample": "5,000.00"},
            {"token": "{{业务模式}}", "label": "业务模式", "sample": "常规采购"},
            {"token": "{{备注}}", "label": "入库备注", "sample": "验收合格"},
            {"token": "{{打印时间}}", "label": "打印时间", "sample": "2026-11-28 10:30"},
            {"token": "{{打印次数}}", "label": "打印次数", "sample": "第 1 次打印"},
        ],
        "detail_fields": [
            {"token": "{{明细.序号}}", "label": "序号", "sample": "1"},
            {"token": "{{明细.物料编码}}", "label": "物料编码", "sample": "MAT-002"},
            {"token": "{{明细.物料名称}}", "label": "物料名称", "sample": "冲压钢板"},
            {"token": "{{明细.规格型号}}", "label": "规格型号", "sample": "2.0mm Q235"},
            {"token": "{{明细.数量}}", "label": "实收数量", "sample": "50.00"},
            {"token": "{{明细.单位}}", "label": "单位", "sample": "张"},
            {"token": "{{明细.单价}}", "label": "单价", "sample": "100.00"},
            {"token": "{{明细.金额}}", "label": "金额", "sample": "5,000.00"},
            {"token": "{{明细.仓库}}", "label": "入库仓库", "sample": "主原料仓 - 祺富"},
            {"token": "{{明细.备注}}", "label": "备注", "sample": ""},
        ],
    },
    "Purchase Invoice": {
        "label": "采购发票",
        "detail_prefix": "明细",
        "header_fields": [
            {"token": "{{单号}}", "label": "系统发票号", "sample": "FP-00109"},
            {"token": "{{单据日期}}", "label": "记账日期", "sample": "2026-10-31"},
            {"token": "{{发议日期}}", "label": "中文日期", "sample": "2026 年 10 月 31 日"},
            {"token": "{{发议者}}", "label": "公司 + 制单人", "sample": "公司：吉众　　姓名：孟祥山"},
            {"token": "{{公司名称}}", "label": "公司全称", "sample": "天津吉众科技有限公司"},
            {"token": "{{公司简称}}", "label": "公司简称", "sample": "吉众"},
            {"token": "{{供应商}}", "label": "供应商", "sample": "其他供应商"},
            {"token": "{{发票号码}}", "label": "税局发票号", "sample": "26122000001452711436"},
            {"token": "{{发票类型}}", "label": "发票类型", "sample": "普通发票"},
            {"token": "{{金额大写}}", "label": "价税合计大写", "sample": "肆仟柒佰肆拾捌元整"},
            {"token": "{{金额小写}}", "label": "价税合计小写", "sample": "4,748.00"},
            {"token": "{{不含税合计}}", "label": "不含税金额", "sample": "4,700.99"},
            {"token": "{{税额合计}}", "label": "税额合计", "sample": "47.01"},
            {"token": "{{打印时间}}", "label": "打印时间", "sample": "2026-11-28 10:30"},
            {"token": "{{打印次数}}", "label": "打印次数", "sample": "第 1 次打印"},
        ],
        "detail_fields": [
            {"token": "{{明细.序号}}", "label": "序号", "sample": "1"},
            {"token": "{{明细.物料名称}}", "label": "物料/费用名称", "sample": "招待餐费"},
            {"token": "{{明细.规格型号}}", "label": "规格型号", "sample": ""},
            {"token": "{{明细.数量}}", "label": "数量", "sample": "1.00"},
            {"token": "{{明细.单位}}", "label": "单位", "sample": "个"},
            {"token": "{{明细.单价}}", "label": "单价", "sample": "4,700.99"},
            {"token": "{{明细.金额}}", "label": "不含税金额", "sample": "4,700.99"},
            {"token": "{{明细.税额}}", "label": "税额", "sample": "47.01"},
            {"token": "{{明细.合计金额}}", "label": "价税合计", "sample": "4,748.00"},
            {"token": "{{明细.备注}}", "label": "备注", "sample": ""},
        ],
    },
    "Material Request": {
        "label": "物料申请单",
        "detail_prefix": "明细",
        "header_fields": [
            {"token": "{{单号}}", "label": "申请单号", "sample": "SQ-2026-00015"},
            {"token": "{{单据日期}}", "label": "申请日期", "sample": "2026-11-28"},
            {"token": "{{需求日期}}", "label": "需求日期", "sample": "2026-12-02"},
            {"token": "{{发议日期}}", "label": "中文日期", "sample": "2026 年 11 月 28 日"},
            {"token": "{{发议者}}", "label": "公司 + 申请人", "sample": "公司：吉众　　姓名：李传凤"},
            {"token": "{{公司名称}}", "label": "公司全称", "sample": "天津吉众科技有限公司"},
            {"token": "{{公司简称}}", "label": "公司简称", "sample": "吉众"},
            {"token": "{{制单人}}", "label": "申请人", "sample": "李传凤"},
            {"token": "{{默认仓库}}", "label": "目标仓库", "sample": "原材料仓 - 吉众"},
            {"token": "{{备注}}", "label": "用途说明", "sample": "产线维修备件"},
            {"token": "{{打印时间}}", "label": "打印时间", "sample": "2026-11-28 10:30"},
            {"token": "{{打印次数}}", "label": "打印次数", "sample": "第 1 次打印"},
        ],
        "detail_fields": [
            {"token": "{{明细.序号}}", "label": "序号", "sample": "1"},
            {"token": "{{明细.物料编码}}", "label": "物料编码", "sample": "MAT-008"},
            {"token": "{{明细.物料名称}}", "label": "物料名称", "sample": "密封圈"},
            {"token": "{{明细.规格型号}}", "label": "规格型号", "sample": "DN25 氟胶"},
            {"token": "{{明细.数量}}", "label": "申请数量", "sample": "20.00"},
            {"token": "{{明细.单位}}", "label": "单位", "sample": "个"},
            {"token": "{{明细.仓库}}", "label": "需求仓库", "sample": "原材料仓 - 吉众"},
            {"token": "{{明细.备注}}", "label": "行备注", "sample": "3号机械手臂"},
        ],
    },
    "Stock Entry": {
        "label": "材料出库 / 调拨单",
        "detail_prefix": "明细",
        "header_fields": [
            {"token": "{{单号}}", "label": "出入库单号", "sample": "MAT-STE-2026-00021"},
            {"token": "{{单据日期}}", "label": "过账日期", "sample": "2026-11-28"},
            {"token": "{{发议日期}}", "label": "中文日期", "sample": "2026 年 11 月 28 日"},
            {"token": "{{发议者}}", "label": "公司 + 领料人", "sample": "公司：祺富　　姓名：王永"},
            {"token": "{{公司名称}}", "label": "公司全称", "sample": "天津市祺富汽车配件有限公司"},
            {"token": "{{公司简称}}", "label": "公司简称", "sample": "祺富"},
            {"token": "{{单据类型}}", "label": "业务类型", "sample": "材料出库"},
            {"token": "{{默认仓库}}", "label": "出库仓库", "sample": "标准件库 - 祺富"},
            {"token": "{{目标仓库}}", "label": "目标仓库/部门", "sample": "装配车间"},
            {"token": "{{金额大写}}", "label": "出库成本大写", "sample": "捌佰伍拾元整"},
            {"token": "{{金额小写}}", "label": "出库成本小写", "sample": "850.00"},
            {"token": "{{备注}}", "label": "领料说明", "sample": "日常生产领用"},
            {"token": "{{打印时间}}", "label": "打印时间", "sample": "2026-11-28 10:30"},
            {"token": "{{打印次数}}", "label": "打印次数", "sample": "第 1 次打印"},
        ],
        "detail_fields": [
            {"token": "{{明细.序号}}", "label": "序号", "sample": "1"},
            {"token": "{{明细.物料编码}}", "label": "物料编码", "sample": "MAT-010"},
            {"token": "{{明细.物料名称}}", "label": "物料名称", "sample": "角磨片"},
            {"token": "{{明细.规格型号}}", "label": "规格型号", "sample": "100x6mm"},
            {"token": "{{明细.数量}}", "label": "数量", "sample": "50.00"},
            {"token": "{{明细.单位}}", "label": "单位", "sample": "片"},
            {"token": "{{明细.单价}}", "label": "成本单价", "sample": "17.00"},
            {"token": "{{明细.金额}}", "label": "成本金额", "sample": "850.00"},
            {"token": "{{明细.仓库}}", "label": "仓库", "sample": "标准件库 - 祺富"},
            {"token": "{{明细.备注}}", "label": "用途", "sample": "打磨车间"},
        ],
    },
    "Payroll Jizhong": {
        "label": "吉众月度薪资单",
        "company_keyword": "吉众",
        "detail_prefix": "明细",
        "header_fields": [
            {"token": "{{单号}}", "label": "薪资结算单号", "sample": "天津吉众科技有限公司-2026-10"},
            {"token": "{{会计期间}}", "label": "发薪月份", "sample": "2026年10月"},
            {"token": "{{公司名称}}", "label": "公司全称", "sample": "天津吉众科技有限公司"},
            {"token": "{{公司简称}}", "label": "公司简称", "sample": "吉众"},
            {"token": "{{总行数}}", "label": "核算人数", "sample": "18"},
            {"token": "{{总计.金额}}", "label": "全表应发总额", "sample": "128,450.00"},
            {"token": "{{总计.合计金额}}", "label": "全表实发总额", "sample": "116,820.00"},
            {"token": "{{总计.合计大写}}", "label": "全表实发大写", "sample": "壹拾壹万陆仟捌佰贰拾元整"},
            {"token": "{{本页.合计金额}}", "label": "本页实发小计", "sample": "38,420.00"},
            {"token": "{{本页.合计大写}}", "label": "本页小计大写", "sample": "叁万捌仟肆佰贰拾元整"},
            {"token": "{{制单人}}", "label": "核算人", "sample": "孟祥山"},
            {"token": "{{打印时间}}", "label": "打印时间", "sample": "2026-11-28 17:00"},
            {"token": "{{页码}}", "label": "当前页码", "sample": "1"},
            {"token": "{{总页数}}", "label": "总页数", "sample": "18"},
        ],
        "detail_fields": [
            {"token": "{{明细.序号}}", "label": "序号", "sample": "1"},
            {"token": "{{明细.工号}}", "label": "工号", "sample": "JZ001"},
            {"token": "{{明细.姓名}}", "label": "姓名", "sample": "张三"},
            {"token": "{{明细.部门}}", "label": "部门", "sample": "生产部"},
            {"token": "{{明细.用工性质}}", "label": "用工性质", "sample": "正式工"},
            {"token": "{{明细.计薪方式}}", "label": "计薪方式", "sample": "税前动态工资"},
            {"token": "{{明细.基本工资}}", "label": "基本工资", "sample": "2,510.00"},
            {"token": "{{明细.基本补贴}}", "label": "基本补贴", "sample": "400.00"},
            {"token": "{{明细.绩效奖金}}", "label": "绩效奖金", "sample": "800.00"},
            {"token": "{{明细.职位津贴}}", "label": "职位津贴", "sample": "500.00"},
            {"token": "{{明细.1.5倍工时}}", "label": "1.5倍加班(h)", "sample": "24.0"},
            {"token": "{{明细.1.5倍工资}}", "label": "1.5倍工资", "sample": "519.31"},
            {"token": "{{明细.2倍工时}}", "label": "2倍加班(h)", "sample": "16.0"},
            {"token": "{{明细.2倍工资}}", "label": "2倍工资", "sample": "461.61"},
            {"token": "{{明细.3倍工时}}", "label": "3倍加班(h)", "sample": "0.0"},
            {"token": "{{明细.3倍工资}}", "label": "3倍工资", "sample": "0.00"},
            {"token": "{{明细.餐补工资}}", "label": "餐补工资", "sample": "220.00"},
            {"token": "{{明细.工资调整}}", "label": "工资调整", "sample": "0.00"},
            {"token": "{{明细.应发工资}}", "label": "应发薪资合计", "sample": "5,410.92"},
            {"token": "{{明细.代缴社保}}", "label": "代缴社保", "sample": "512.00"},
            {"token": "{{明细.代缴公积金}}", "label": "代缴公积金", "sample": "300.00"},
            {"token": "{{明细.代扣个税}}", "label": "代扣个税", "sample": "18.92"},
            {"token": "{{明细.实发工资}}", "label": "实发工资", "sample": "4,580.00"},
            {"token": "{{明细.现金发放}}", "label": "现金发放工资", "sample": "4,580.00"},
            {"token": "{{明细.百元}}", "label": "现金百元", "sample": "45"},
            {"token": "{{明细.五十元}}", "label": "现金五十元", "sample": "1"},
            {"token": "{{明细.十元}}", "label": "现金十元", "sample": "3"},
            {"token": "{{明细.五元}}", "label": "现金五元", "sample": "0"},
            {"token": "{{明细.一元}}", "label": "现金一元", "sample": "0"},
            {"token": "{{明细.配钞摘要}}", "label": "五档配钞摘要", "sample": "100×45  50×1  10×3  5×0  1×0"},
            {"token": "{{明细.实发大写}}", "label": "实发大写", "sample": "肆仟伍佰捌拾元整"},
        ],
    },
    "Payroll Qifu": {
        "label": "祺富月度薪资单",
        "company_keyword": "祺富",
        "detail_prefix": "明细",
        "header_fields": [
            {"token": "{{单号}}", "label": "薪资结算单号", "sample": "天津市祺富汽车配件有限公司-2026-10"},
            {"token": "{{会计期间}}", "label": "发薪月份", "sample": "2026年10月"},
            {"token": "{{公司名称}}", "label": "公司全称", "sample": "天津市祺富汽车配件有限公司"},
            {"token": "{{公司简称}}", "label": "公司简称", "sample": "祺富"},
            {"token": "{{总行数}}", "label": "核算人数", "sample": "24"},
            {"token": "{{总计.金额}}", "label": "全表应发总额", "sample": "156,200.00"},
            {"token": "{{总计.合计金额}}", "label": "全表实发总额", "sample": "142,880.00"},
            {"token": "{{总计.合计大写}}", "label": "全表实发大写", "sample": "壹拾肆万贰仟捌佰捌拾元整"},
            {"token": "{{本页.合计金额}}", "label": "本页实发小计", "sample": "64,200.00"},
            {"token": "{{本页.合计大写}}", "label": "本页小计大写", "sample": "陆万肆仟贰佰元整"},
            {"token": "{{制单人}}", "label": "核算人", "sample": "孟祥山"},
            {"token": "{{打印时间}}", "label": "打印时间", "sample": "2026-11-28 17:00"},
            {"token": "{{页码}}", "label": "当前页码", "sample": "1"},
            {"token": "{{总页数}}", "label": "总页数", "sample": "24"},
        ],
        "detail_fields": [
            {"token": "{{明细.序号}}", "label": "序号", "sample": "1"},
            {"token": "{{明细.工号}}", "label": "工号", "sample": "QF0003"},
            {"token": "{{明细.姓名}}", "label": "姓名", "sample": "王永"},
            {"token": "{{明细.用工性质}}", "label": "用工性质", "sample": "正式工"},
            {"token": "{{明细.计薪方式}}", "label": "计薪方式", "sample": "税后动态工资"},
            {"token": "{{明细.出勤天数}}", "label": "出勤天数", "sample": "26.0"},
            {"token": "{{明细.天工资}}", "label": "天工资", "sample": "220.00"},
            {"token": "{{明细.小时工资}}", "label": "小时工资", "sample": "27.50"},
            {"token": "{{明细.全勤费}}", "label": "全勤费", "sample": "200.00"},
            {"token": "{{明细.加班工时}}", "label": "加班工时", "sample": "18.0"},
            {"token": "{{明细.加班费}}", "label": "加班费", "sample": "495.00"},
            {"token": "{{明细.国勤天数}}", "label": "国勤天数", "sample": "0.0"},
            {"token": "{{明细.国勤工资}}", "label": "国勤工资", "sample": "0.00"},
            {"token": "{{明细.达标率}}", "label": "达标率", "sample": "100%"},
            {"token": "{{明细.达标工资}}", "label": "达标工资", "sample": "5,720.00"},
            {"token": "{{明细.职位津贴}}", "label": "职位津贴", "sample": "0.00"},
            {"token": "{{明细.扣除}}", "label": "扣除", "sample": "0.00"},
            {"token": "{{明细.车间实发}}", "label": "车间实发", "sample": "6,415.00"},
            {"token": "{{明细.应发工资}}", "label": "税前应发", "sample": "6,980.00"},
            {"token": "{{明细.代缴社保}}", "label": "代缴社保", "sample": "512.00"},
            {"token": "{{明细.代缴公积金}}", "label": "代缴公积金", "sample": "300.00"},
            {"token": "{{明细.代扣个税}}", "label": "代扣个税", "sample": "53.00"},
            {"token": "{{明细.实发工资}}", "label": "实发工资", "sample": "6,115.00"},
            {"token": "{{明细.实发大写}}", "label": "实发大写", "sample": "陆仟壹佰壹拾伍元整"},
        ],
    },
}


def _css_border_token_from_rule(rule: str) -> str:
    txt = (rule or "").strip().lower()
    if not txt or txt == "none":
        return "none"
    if "double" in txt:
        return "double"
    if "dotted" in txt:
        return "dotted"
    if "dashed" in txt:
        return "dashed"
    if "2px" in txt or "medium" in txt or "thick" in txt:
        return "medium"
    return "thin"


def _css_border_rule(token: str) -> str:
    return BORDER_CSS_MAP.get(str(token or "thin").strip().lower(), "1px solid #000000")


def _safe_hex_color(val: Any, default: str) -> str:
    txt = str(val or "").strip()
    return txt.lower() if _HEX_COLOR_RE.match(txt) else default


def _safe_image_data_url(val: Any) -> str:
    txt = str(val or "").strip()
    if len(txt) > 350_000:
        return ""
    return txt if _SAFE_IMG_DATA_RE.match(txt) else ""


def _format_cell_value(raw_text: str, fmt: str) -> str:
    if not raw_text or fmt == "auto":
        return raw_text
    cleaned = raw_text.strip()
    if not re.match(r"^-?[\d,]+(\.\d+)?$", cleaned):
        return raw_text
    num = _parse_money(cleaned)
    if fmt == "money":
        return f"{num:,.2f}"
    if fmt == "money_yen":
        return f"¥{num:,.2f}"
    if fmt == "int":
        return f"{round(num):,}"
    if fmt == "pct":
        return f"{num:.2f}%"
    return raw_text


# Code 128B full pattern table (ISO/IEC 15417) for pure-Python offline barcode SVG
_CODE128_PATTERNS: list[str] = [
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312",
    "132212", "221213", "221312", "231212", "112232", "122132", "122231", "113222",
    "123122", "123221", "223211", "221132", "221231", "213212", "223112", "312131",
    "311222", "321122", "321221", "312212", "322112", "322211", "212123", "212321",
    "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
    "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121",
    "313121", "211331", "231131", "213113", "213311", "213131", "311123", "311321",
    "331121", "312113", "312311", "332111", "314111", "221411", "431111", "111224",
    "111422", "121124", "121421", "141122", "141221", "112214", "112412", "122114",
    "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
    "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112",
    "421211", "212141", "214121", "412121", "111143", "111341", "131141", "114113",
    "114311", "411113", "411311", "113141", "114131", "311141", "411131", "211412",
    "211214", "211232", "2331112",
]


def _render_barcode_svg(raw_value: str) -> str:
    txt = "".join(ch if 32 <= ord(ch) <= 126 else "-" for ch in str(raw_value or "").strip()) or "0000"
    codes = [104]  # Start B
    checksum = 104
    for idx, ch in enumerate(txt[:32], start=1):
        val = ord(ch) - 32
        codes.append(val)
        checksum += idx * val
    codes.append(checksum % 103)
    codes.append(106)  # Stop

    x = 4
    bars: list[str] = []
    for code_val in codes:
        pat = _CODE128_PATTERNS[code_val]
        is_bar = True
        for digit in pat:
            w = int(digit)
            if is_bar:
                bars.append(f'<rect x="{x}" y="2" width="{w}" height="28" fill="#000000"/>')
            x += w
            is_bar = not is_bar
    total_w = x + 4
    label_esc = html.escape(txt[:28])
    return (
        f'<div class="pts-widget-barcode">'
        f'<svg class="pts-barcode-svg" viewBox="0 0 {total_w} 32" preserveAspectRatio="none">{"".join(bars)}</svg>'
        f'<div class="pts-barcode-lbl">{label_esc}</div></div>'
    )


def _render_qrcode_svg(raw_value: str) -> str:
    txt = str(raw_value or "").strip() or "EMPTY"
    try:
        import pyqrcode

        qr = pyqrcode.create(txt, error="M")
        buf = io.BytesIO()
        qr.svg(buf, scale=3, xmldecl=False, svgclass="pts-qr-svg", background=None, module_color="#000000")
        svg_str = buf.getvalue().decode("utf-8")
        w_m = re.search(r'\swidth="(\d+(?:\.\d+)?)"', svg_str)
        h_m = re.search(r'\sheight="(\d+(?:\.\d+)?)"', svg_str)
        svg_str = re.sub(r'\s(width|height)="[^"]*"', "", svg_str)
        if "viewBox=" not in svg_str and w_m and h_m:
            svg_str = svg_str.replace("<svg ", f'<svg viewBox="0 0 {w_m.group(1)} {h_m.group(1)}" ', 1)
        return f'<div class="pts-widget-qr">{svg_str}</div>'
    except Exception:
        return f'<div class="pts-widget-qr pts-qr-fallback">[QR:{html.escape(txt[:24])}]</div>'


def _substitute_tokens(
    template_str: str,
    context: dict[str, Any],
    row_item: dict[str, Any] | None = None,
    detail_prefix: str = "明细",
) -> str:
    if not template_str:
        return ""

    def repl(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        if row_item is not None:
            for pfx in (f"{detail_prefix}.", "item.", "明细."):
                if key.startswith(pfx):
                    sub_key = key[len(pfx) :].strip()
                    val = row_item.get(sub_key)
                    return "" if val is None else str(val)
        val = context.get(key)
        return "" if val is None else str(val)

    return _TOKEN_RE.sub(repl, template_str)


def xlsx_to_schema_json(
    template_name_or_path: str | Path = "reimbursement_voucher",
    *,
    pagination_mode: str = "expand",
) -> dict[str, Any]:
    """Convert an .xlsx print template losslessly into canonical Print Studio JSON schema v1."""
    tpl = ExcelPrintTemplate.load(template_name_or_path)
    if len(tpl.col_pcts) > MAX_SCHEMA_COLS:
        raise ValueError(f"Excel 模板列数超过上限（最多 {MAX_SCHEMA_COLS} 列）。")
    row_count = max(0, int(tpl.max_row) - int(tpl.min_row) + 1)
    if row_count > MAX_SCHEMA_ROWS:
        raise ValueError(f"Excel 模板行数超过上限（最多 {MAX_SCHEMA_ROWS} 行）。")
    if row_count * max(1, len(tpl.col_pcts)) > MAX_SCHEMA_CELLS:
        raise ValueError("Excel 模板单元格数量超过安全上限。")

    total_px = max(1.0, float(getattr(tpl, "total_excel_px", 1213.0) or 1213.0))
    cols = []
    col_idx_to_0based: dict[int, int] = {}
    for zero_c, (excel_c, pct) in enumerate(tpl.col_pcts):
        col_idx_to_0based[excel_c] = zero_c
        px = max(18, round(total_px * pct / 100.0))
        cols.append({"px": px})

    rows = []
    row_idx_to_0based: dict[int, int] = {}
    for zero_r, excel_r in enumerate(range(tpl.min_row, tpl.max_row + 1)):
        row_idx_to_0based[excel_r] = zero_r
        pt = round(float(tpl.row_heights.get(excel_r, 20.0)), 2)
        rows.append({"pt": max(10.0, pt)})

    rule_map = {cls_name: rule for cls_name, rule in tpl.style_table}
    cells = []
    for excel_r in range(tpl.min_row, tpl.max_row + 1):
        r0 = row_idx_to_0based[excel_r]
        for cell in tpl.rows_meta.get(excel_r, []):
            c0 = col_idx_to_0based.get(cell["c"])
            if c0 is None:
                continue
            css_txt = rule_map.get(cell["style_cls"], "")
            f_m = re.search(r"font-size:\s*([\d.]+)pt", css_txt)
            w_m = re.search(r"font-weight:\s*(\d+)", css_txt)
            a_m = re.search(r"text-align:\s*(left|center|right)", css_txt)
            v_m = re.search(r"vertical-align:\s*(top|middle|bottom)", css_txt)
            bt_m = re.search(r"border-top:\s*([^;]+);", css_txt)
            br_m = re.search(r"border-right:\s*([^;]+);", css_txt)
            bb_m = re.search(r"border-bottom:\s*([^;]+);", css_txt)
            bl_m = re.search(r"border-left:\s*([^;]+);", css_txt)

            cells.append({
                "r": r0,
                "c": c0,
                "rs": int(cell["span_r"]),
                "cs": int(cell["span_c"]),
                "text": str(cell.get("raw") or ""),
                "font_pt": float(f_m.group(1)) if f_m else 10.0,
                "bold": bool(w_m and int(w_m.group(1)) >= 600),
                "align": a_m.group(1) if a_m else "center",
                "valign": v_m.group(1) if v_m else "middle",
                "vertical": bool(cell.get("is_vertical")),
                "shrink_to_fit": bool(cell.get("use_fit") or not cell.get("use_multi_fit")),
                "wrap": bool(cell.get("use_multi_fit")),
                "borders": {
                    "t": _css_border_token_from_rule(bt_m.group(1) if bt_m else "thin"),
                    "r": _css_border_token_from_rule(br_m.group(1) if br_m else "thin"),
                    "b": _css_border_token_from_rule(bb_m.group(1) if bb_m else "thin"),
                    "l": _css_border_token_from_rule(bl_m.group(1) if bl_m else "thin"),
                },
            })

    detail_band = None
    if tpl.detail_template_row is not None and tpl.detail_block_end_row is not None:
        s0 = row_idx_to_0based.get(tpl.detail_template_row)
        e0 = row_idx_to_0based.get(tpl.detail_block_end_row)
        if s0 is not None and e0 is not None and e0 >= s0:
            detail_band = {
                "start_row": s0,
                "end_row": e0,
                "template_row": s0,
                "prefix": "明细",
            }

    return normalize_schema({
        "version": 1,
        "paper_size": tpl.paper_size or "A4",
        "orientation": tpl.orientation or "landscape",
        "margins_mm": {
            "top": tpl.margin_top_mm,
            "right": tpl.margin_right_mm,
            "bottom": tpl.margin_bottom_mm,
            "left": tpl.margin_left_mm,
        },
        "pagination_mode": "fixed_page" if pagination_mode == "fixed_page" else "expand",
        "detail_band": detail_band,
        "cols": cols,
        "rows": rows,
        "cells": cells,
        "footer": {
            "left": tpl.footer_left or "单号：{{单号}}",
            "center": tpl.footer_center or "第 {{页码}} 页 / 共 {{总页数}} 页",
            "right": tpl.footer_right or "打印时间：{{打印时间}} ｜ {{打印次数}}",
        },
    })


def _norm_page_band_bar(raw: Any, defaults: dict[str, Any]) -> dict[str, Any]:
    obj = dict(raw or {}) if isinstance(raw, dict) else {}
    return {
        "left": str(obj["left"] if "left" in obj and obj["left"] is not None else defaults.get("left", "")),
        "center": str(obj["center"] if "center" in obj and obj["center"] is not None else defaults.get("center", "")),
        "right": str(obj["right"] if "right" in obj and obj["right"] is not None else defaults.get("right", "")),
        "font_pt": max(7.0, min(20.0, round(float(obj.get("font_pt") or defaults.get("font_pt", 9.0)), 1))),
        "bold": bool(obj.get("bold", defaults.get("bold", False))),
    }


def normalize_schema(raw_schema: dict[str, Any] | str) -> dict[str, Any]:
    """Validate and backfill a bounded Print Studio v1 schema so cells cover R x C cleanly."""
    if isinstance(raw_schema, str):
        if len(raw_schema) > 8 * 1024 * 1024:
            raise ValueError("打印模板结构超过 8 MB 安全上限。")
        data = json.loads(raw_schema)
    else:
        data = copy.deepcopy(dict(raw_schema or {}))

    raw_cols = data.get("cols") or []
    raw_rows = data.get("rows") or []
    raw_cells = data.get("cells") or []
    if len(raw_cols) > MAX_SCHEMA_COLS:
        raise ValueError(f"打印模板列数超过上限（最多 {MAX_SCHEMA_COLS} 列）。")
    if len(raw_rows) > MAX_SCHEMA_ROWS:
        raise ValueError(f"打印模板行数超过上限（最多 {MAX_SCHEMA_ROWS} 行）。")
    if len(raw_cells) > MAX_SCHEMA_CELLS:
        raise ValueError("打印模板单元格定义超过安全上限。")

    cols = [{"px": max(16, int(round(float(c.get("px") or 60))))} for c in (data.get("cols") or [])]
    rows = [
        {
            "pt": max(10.0, round(float(r.get("pt") or 20.0), 2)),
            "repeat": r.get("repeat") if r.get("repeat") in VALID_ROW_REPEAT else "every_page",
        }
        for r in (data.get("rows") or [])
    ]
    if not cols:
        cols = [{"px": 80} for _ in range(6)]
    if not rows:
        rows = [{"pt": 22.0, "repeat": "every_page"} for _ in range(6)]

    num_r, num_c = len(rows), len(cols)
    occupied: set[tuple[int, int]] = set()
    clean_cells: list[dict[str, Any]] = []

    raw_cells = sorted(
        list(data.get("cells") or []),
        key=lambda x: (int(x.get("r", 0)), int(x.get("c", 0))),
    )
    for cell in raw_cells:
        r = int(cell.get("r", 0))
        c = int(cell.get("c", 0))
        if not (0 <= r < num_r and 0 <= c < num_c) or (r, c) in occupied:
            continue
        rs = max(1, min(num_r - r, int(cell.get("rs") or 1)))
        cs = max(1, min(num_c - c, int(cell.get("cs") or 1)))

        # Shrink span if overlapping an already claimed region
        valid_rs = 1
        while valid_rs < rs and all((r + valid_rs, cc) not in occupied for cc in range(c, c + cs)):
            valid_rs += 1
        rs = valid_rs
        valid_cs = 1
        while valid_cs < cs and all((rr, c + valid_cs) not in occupied for rr in range(r, r + rs)):
            valid_cs += 1
        cs = valid_cs

        for rr in range(r, r + rs):
            for cc in range(c, c + cs):
                occupied.add((rr, cc))

        b_in = dict(cell.get("borders") or {})
        w_type = cell.get("widget_type") if cell.get("widget_type") in VALID_WIDGET_TYPES else "text"
        fmt_type = cell.get("format") if cell.get("format") in VALID_CELL_FORMATS else "auto"
        text_value = str(cell.get("text") or "")
        image_value = str(cell.get("image_data") or "")
        if len(text_value) > MAX_SCHEMA_TEXT_CHARS:
            raise ValueError(f"第 {r + 1} 行第 {c + 1} 列文本超过 {MAX_SCHEMA_TEXT_CHARS} 字符上限。")
        if len(image_value) > MAX_SCHEMA_IMAGE_B64_CHARS:
            raise ValueError(f"第 {r + 1} 行第 {c + 1} 列图片数据超过安全上限。")
        img_data = _safe_image_data_url(image_value) if w_type == "image" else ""
        clean_cells.append({
            "r": r,
            "c": c,
            "rs": rs,
            "cs": cs,
            "text": text_value,
            "font_family": cell.get("font_family") if cell.get("font_family") in FONT_FAMILY_MAP else "simsun",
            "font_pt": max(7.0, min(36.0, float(cell.get("font_pt") or 10.0))),
            "bold": bool(cell.get("bold", False)),
            "italic": bool(cell.get("italic", False)),
            "underline": bool(cell.get("underline", False)),
            "text_color": _safe_hex_color(cell.get("text_color"), "#000000"),
            "bg_color": _safe_hex_color(cell.get("bg_color"), "#ffffff"),
            "align": cell.get("align") if cell.get("align") in ("left", "center", "right") else "center",
            "valign": cell.get("valign") if cell.get("valign") in ("top", "middle", "bottom") else "middle",
            "vertical": bool(cell.get("vertical", False)),
            "shrink_to_fit": bool(cell.get("shrink_to_fit", True)),
            "wrap": bool(cell.get("wrap", False)),
            "format": fmt_type,
            "widget_type": w_type,
            "image_data": img_data,
            "borders": {
                k: (b_in.get(k) if b_in.get(k) in BORDER_CSS_MAP else "thin")
                for k in ("t", "r", "b", "l")
            },
        })

    # Backfill any missing 1x1 cell so the grid is guaranteed watertight
    for r in range(num_r):
        for c in range(num_c):
            if (r, c) not in occupied:
                clean_cells.append({
                    "r": r,
                    "c": c,
                    "rs": 1,
                    "cs": 1,
                    "text": "",
                    "font_family": "simsun",
                    "font_pt": 10.0,
                    "bold": False,
                    "align": "center",
                    "valign": "middle",
                    "vertical": False,
                    "shrink_to_fit": True,
                    "wrap": False,
                    "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "thin"},
                })
                occupied.add((r, c))

    clean_cells.sort(key=lambda x: (x["r"], x["c"]))

    margins = dict(data.get("margins_mm") or {})
    norm_margins = {
        "top": round(max(0.0, float(margins.get("top") if margins.get("top") is not None else 7.6)), 1),
        "right": round(max(0.0, float(margins.get("right") if margins.get("right") is not None else 7.6)), 1),
        "bottom": round(max(0.0, float(margins.get("bottom") if margins.get("bottom") is not None else 11.4)), 1),
        "left": round(max(0.0, float(margins.get("left") if margins.get("left") is not None else 7.6)), 1),
    }
    p_size, p_ori, pw_mm, ph_mm = _resolve_paper_dims(
        data.get("paper_size"),
        data.get("orientation"),
        data.get("paper_width_mm"),
        data.get("paper_height_mm"),
    )

    dband = data.get("detail_band")
    norm_band = None
    if isinstance(dband, dict):
        s_row = max(0, min(num_r - 1, int(dband.get("start_row", 0))))
        e_row = max(s_row, min(num_r - 1, int(dband.get("end_row", s_row))))
        t_row = max(s_row, min(e_row, int(dband.get("template_row", s_row))))
        norm_band = {
            "start_row": s_row,
            "end_row": e_row,
            "template_row": t_row,
            "prefix": str(dband.get("prefix") or "明细"),
        }
    else:
        # Auto-detect detail band if rows contain {{明细.*}} tokens
        first_det = None
        for cell in clean_cells:
            if "{{" in cell["text"] and ("明细." in cell["text"] or "item." in cell["text"]):
                first_det = cell["r"]
                break
        if first_det is not None:
            cells_by_row: dict[int, list[dict[str, Any]]] = {}
            for cell in clean_cells:
                cells_by_row.setdefault(cell["r"], []).append(cell)
            tpl_sig = [(x["c"], x["cs"]) for x in cells_by_row.get(first_det, []) if x["rs"] == 1]
            end_det = first_det
            for rr in range(first_det + 1, num_r):
                cand = [x for x in cells_by_row.get(rr, []) if x["rs"] == 1]
                if [(x["c"], x["cs"]) for x in cand] == tpl_sig and not any(x["text"].strip() for x in cand):
                    end_det = rr
                else:
                    break
            norm_band = {
                "start_row": first_det,
                "end_row": end_det,
                "template_row": first_det,
                "prefix": "明细",
            }

    header_bar = _norm_page_band_bar(
        data.get("header"),
        {"left": "", "center": "", "right": "", "font_pt": 9.0, "bold": False},
    )
    footer_bar = _norm_page_band_bar(
        data.get("footer"),
        {
            "left": "单号：{{单号}}　总金额：{{总计.合计金额}}",
            "center": "第 {{页码}} 页 / 共 {{总页数}} 页",
            "right": "打印时间：{{打印时间}} ｜ {{打印次数}}",
            "font_pt": 9.0,
            "bold": False,
        },
    )
    return {
        "version": 1,
        "paper_size": p_size,
        "orientation": p_ori,
        "paper_width_mm": pw_mm,
        "paper_height_mm": ph_mm,
        "margins_mm": norm_margins,
        "pagination_mode": (
            data.get("pagination_mode")
            if data.get("pagination_mode") in VALID_PAGINATION_MODES
            else "expand"
        ),
        "detail_band": norm_band,
        "cols": cols,
        "rows": rows,
        "cells": clean_cells,
        "header": header_bar,
        "footer": footer_bar,
    }


def _render_schema_cell_html(
    cell: dict[str, Any],
    text_val: str,
    style_cls: str,
    *,
    rs_override: int | None = None,
) -> str:
    tag = "th" if (cell["bold"] and cell["align"] == "center" and "{{" not in cell["text"]) else "td"
    rs = rs_override if rs_override is not None else int(cell["rs"])
    cs = int(cell["cs"])
    rs_attr = f' rowspan="{rs}"' if rs > 1 else ""
    cs_attr = f' colspan="{cs}"' if cs > 1 else ""

    w_type = cell.get("widget_type") or "text"
    if w_type == "qrcode":
        inner = _render_qrcode_svg(text_val)
        return f'<{tag} class="{style_cls} pts-cell-widget"{rs_attr}{cs_attr}>{inner}</{tag}>'
    if w_type == "barcode":
        inner = _render_barcode_svg(text_val)
        return f'<{tag} class="{style_cls} pts-cell-widget"{rs_attr}{cs_attr}>{inner}</{tag}>'
    if w_type == "image":
        src = _safe_image_data_url(cell.get("image_data"))
        inner = (
            f'<div class="pts-widget-img"><img src="{src}" class="pts-cell-img" alt=""/></div>'
            if src
            else html.escape(text_val or "[图片未上传]")
        )
        return f'<{tag} class="{style_cls} pts-cell-widget"{rs_attr}{cs_attr}>{inner}</{tag}>'

    formatted = _format_cell_value(text_val, cell.get("format") or "auto")
    escaped = html.escape(formatted)

    is_vert = bool(cell.get("vertical"))
    use_wrap = bool(cell.get("wrap"))
    use_fit = bool(cell.get("shrink_to_fit")) and not use_wrap and not is_vert

    if use_fit and formatted:
        extra_cls = " ashan-fit-cell"
        if not is_vert and "  " in formatted:
            extra_cls += " pts-pre"
        inner = f'<span class="ashan-fit-txt">{escaped}</span>'
    elif use_wrap and formatted:
        extra_cls = ""
        inner = f'<div class="ashan-fit-multiline">{escaped}</div>'
    else:
        extra_cls = " pts-pre" if (not is_vert and "  " in formatted) else ""
        inner = escaped

    return f'<{tag} class="{style_cls}{extra_cls}"{rs_attr}{cs_attr}>{inner}</{tag}>'


def render_schema_template(
    raw_schema: dict[str, Any] | str,
    context: dict[str, Any] | None = None,
    detail_rows: list[dict[str, Any]] | None = None,
    *,
    scope_id: str = "sheet",
    watermark_html: str = "",
) -> dict[str, Any]:
    """Render a Print Studio JSON v1 schema into pure monochrome HTML + scoped CSS."""
    schema = normalize_schema(raw_schema)
    ctx = dict(context or {})
    items = list(detail_rows or [])
    scope_cls = f"pts-scope-{re.sub(r'[^a-zA-Z0-9_-]', '', scope_id) or 'sheet'}"

    cols = schema["cols"]
    rows = schema["rows"]
    total_px = sum(c["px"] for c in cols) or 1
    col_pcts: list[float] = []
    acc = 0.0
    for idx, c in enumerate(cols):
        if idx == len(cols) - 1:
            col_pcts.append(round(max(0.5, 100.0 - acc), 4))
        else:
            p = round(c["px"] / total_px * 100.0, 4)
            col_pcts.append(p)
            acc += p

    cells_by_row: dict[int, list[dict[str, Any]]] = {}
    for cell in schema["cells"]:
        cells_by_row.setdefault(cell["r"], []).append(cell)

    style_table: list[tuple[str, str]] = []
    style_map: dict[tuple[Any, ...], str] = {}

    def get_cell_style_cls(cell: dict[str, Any]) -> str:
        b = cell["borders"]
        sig = (
            cell.get("font_family", "simsun"),
            cell["font_pt"],
            cell["bold"],
            bool(cell.get("italic")),
            bool(cell.get("underline")),
            cell.get("text_color", "#000000"),
            cell.get("bg_color", "#ffffff"),
            cell["align"],
            cell["valign"],
            cell["vertical"],
            cell["wrap"],
            b["t"],
            b["r"],
            b["b"],
            b["l"],
        )
        cls_name = style_map.get(sig)
        if cls_name:
            return cls_name
        cls_name = f"pts-s{len(style_table) + 1}"
        style_map[sig] = cls_name
        font_stack = FONT_FAMILY_MAP.get(cell.get("font_family") or "simsun", FONT_FAMILY_MAP["simsun"])
        rules = [
            f"font-family: {font_stack};",
            f"font-size: {cell['font_pt']:g}pt;",
            f"font-weight: {'700' if cell['bold'] else '400'};",
            f"font-style: {'italic' if cell.get('italic') else 'normal'};",
            f"text-decoration: {'underline' if cell.get('underline') else 'none'};",
            f"color: {_safe_hex_color(cell.get('text_color'), '#000000')};",
            f"background-color: {_safe_hex_color(cell.get('bg_color'), '#ffffff')};",
            f"text-align: {cell['align']};",
            f"vertical-align: {cell['valign']};",
            f"border-top: {_css_border_rule(b['t'])};",
            f"border-right: {_css_border_rule(b['r'])};",
            f"border-bottom: {_css_border_rule(b['b'])};",
            f"border-left: {_css_border_rule(b['l'])};",
            "box-sizing: border-box;",
            "overflow: hidden;",
        ]
        if cell["vertical"]:
            rules.append(
                "writing-mode: vertical-lr; text-orientation: upright; letter-spacing: 2px; padding: 2px 0; white-space: nowrap;"
            )
        elif cell["wrap"]:
            rules.append("padding: 1px 3px; white-space: normal; word-break: break-word; line-height: 1.18;")
        else:
            rules.append("padding: 0 2px; white-space: nowrap;")
        if cell["font_pt"] >= 11:
            rules.append("font-variant-numeric: tabular-nums;")
        style_table.append((cls_name, " ".join(rules)))
        return cls_name

    # Pre-register all cell styles
    cell_cls_lookup: dict[tuple[int, int], str] = {}
    for cell in schema["cells"]:
        cell_cls_lookup[(cell["r"], cell["c"])] = get_cell_style_cls(cell)

    hdr_cfg = schema["header"]
    ftr_cfg = schema["footer"]
    margins = schema["margins_mm"]
    p_size = schema["paper_size"]
    p_ori = schema["orientation"]
    pw_mm = schema["paper_width_mm"]
    ph_mm = schema["paper_height_mm"]
    page_size_css = f"{p_size} {p_ori}" if p_size in ("A4", "A5") else f"{pw_mm:g}mm {ph_mm:g}mm"
    css_parts = [
        f"@page {{ size: {page_size_css}; "
        f"margin: {margins['top']}mm {margins['right']}mm {margins['bottom']}mm {margins['left']}mm; }}",
        f".{scope_cls} {{ position: relative; width: 100%; background: #ffffff; color: #000000; font-variant-emoji: text; }}",
        f".{scope_cls} table.xpt-grid {{ width: 100%; border-collapse: collapse; table-layout: fixed; margin: 0; border: none; }}",
        f".{scope_cls} .pts-pre {{ white-space: pre !important; }}",
        f".{scope_cls} .ashan-voucher-header-meta {{ display: grid; grid-template-columns: 1fr auto 1fr; align-items: baseline; gap: 8px; padding-bottom: 4px; color: #000000; font-family: \"SimSun\", \"Songti SC\", \"Noto Serif CJK SC\", serif; font-size: {hdr_cfg['font_pt']:g}pt; font-weight: {'700' if hdr_cfg['bold'] else '400'}; font-variant-numeric: tabular-nums; }}",
        f".{scope_cls} .ashan-voucher-header-left {{ text-align: left; white-space: pre; }}",
        f".{scope_cls} .ashan-voucher-header-center {{ text-align: center; white-space: pre; }}",
        f".{scope_cls} .ashan-voucher-header-right {{ text-align: right; white-space: pre; }}",
        f".{scope_cls} .ashan-voucher-footer-meta {{ font-size: {ftr_cfg['font_pt']:g}pt; font-weight: {'700' if ftr_cfg['bold'] else '400'}; font-variant-numeric: tabular-nums; }}",
        f".{scope_cls} .ashan-voucher-footer-left, .{scope_cls} .ashan-voucher-footer-center, .{scope_cls} .ashan-voucher-footer-right {{ white-space: pre; }}",
        f".{scope_cls} .pts-widget-qr {{ display: flex; align-items: center; justify-content: center; padding: 2px; }}",
        f".{scope_cls} svg.pts-qr-svg {{ width: 52px; height: 52px; max-width: 100%; max-height: 100%; display: block; }}",
        f".{scope_cls} .pts-widget-barcode {{ display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 2px 4px; width: 100%; }}",
        f".{scope_cls} svg.pts-barcode-svg {{ width: 92%; height: 24px; display: block; }}",
        f".{scope_cls} .pts-barcode-lbl {{ font-size: 7.5pt; line-height: 1.05; letter-spacing: 0.5px; white-space: nowrap; }}",
        f".{scope_cls} .pts-widget-img {{ display: flex; align-items: center; justify-content: center; width: 100%; height: 100%; padding: 2px; }}",
        f".{scope_cls} img.pts-cell-img {{ max-width: 100%; max-height: 100%; object-fit: contain; display: block; }}",
        f".{scope_cls}.pts-page-break {{ page-break-after: always; break-after: page; margin-bottom: 16px; }}",
        f"@media print {{ .{scope_cls}.ashan-reim-voucher-sheet {{ border: none; padding: 0; margin: 0; max-width: none; width: 100%; }} "
        f".{scope_cls} table.xpt-grid thead {{ display: table-header-group; }} "
        f".{scope_cls} table.xpt-grid tr {{ break-inside: avoid; page-break-inside: avoid; }} "
        f".{scope_cls}.pts-page-break {{ margin-bottom: 0; }} }}",
    ]
    for idx, pct in enumerate(col_pcts):
        css_parts.append(f".{scope_cls} col.pts-c{idx} {{ width: {pct}%; }}")
    for idx, r_meta in enumerate(rows):
        h_pt = r_meta["pt"]
        css_parts.append(
            f".{scope_cls} tr.pts-r{idx} {{ height: {h_pt:.2f}pt; }} "
            f".{scope_cls} tr.pts-r{idx} > th:not([rowspan]), .{scope_cls} tr.pts-r{idx} > td:not([rowspan]) {{ height: {h_pt:.2f}pt; }}"
        )
    for cls_name, rule_str in style_table:
        css_parts.append(f".{scope_cls} .{cls_name} {{ {rule_str} }}")

    colgroup_html = "<colgroup>" + "".join(f'<col class="pts-c{idx}">' for idx in range(len(cols))) + "</colgroup>"
    dband = schema.get("detail_band")
    prefix = (dband or {}).get("prefix") or "明细"
    pagination_mode = schema.get("pagination_mode") or "expand"

    def _sum_rows_money(rows_slice: list[dict[str, Any]]) -> tuple[float, float, float]:
        net_s = 0.0
        tax_s = 0.0
        gross_s = 0.0
        for row_it in rows_slice:
            r_net = _parse_money(row_it.get("金额") if row_it.get("金额") is not None else row_it.get("应发工资"))
            r_tax = _parse_money(row_it.get("税额") if row_it.get("税额") is not None else row_it.get("代扣个税"))
            if "合计金额" in row_it and str(row_it.get("合计金额") or "").strip():
                r_gross = _parse_money(row_it.get("合计金额"))
            elif "实发工资" in row_it and str(row_it.get("实发工资") or "").strip():
                r_gross = _parse_money(row_it.get("实发工资"))
            elif "现金发放" in row_it and str(row_it.get("现金发放") or "").strip():
                r_gross = _parse_money(row_it.get("现金发放"))
            else:
                r_gross = r_net + r_tax
            net_s += r_net
            tax_s += r_tax
            gross_s += r_gross
        return round(net_s, 2), round(tax_s, 2), round(gross_s, 2)

    all_net, all_tax, all_gross_items = _sum_rows_money(items)
    header_gross = _parse_money(ctx.get("金额小写") or ctx.get("总计.实发合计"))
    grand_gross = header_gross if (header_gross > 0 and abs(header_gross - all_gross_items) < 0.05) else (all_gross_items if items else header_gross)
    grand_net = _parse_money(ctx.get("不含税合计") or ctx.get("总计.应发合计")) if (ctx.get("不含税合计") or ctx.get("总计.应发合计")) else all_net
    grand_tax = _parse_money(ctx.get("税额合计") or ctx.get("总计.个税合计")) if (ctx.get("税额合计") or ctx.get("总计.个税合计")) else all_tax
    grand_upper = str(ctx.get("金额大写") or ctx.get("总计.合计大写") or "").strip() or amount_to_chinese_upper(grand_gross)

    def _build_page_ctx(page_items: list[dict[str, Any]], page_no: int, total_pages: int) -> dict[str, Any]:
        page_ctx = dict(ctx)
        if items:
            p_net, p_tax, p_gross = _sum_rows_money(page_items)
            if total_pages == 1 and header_gross > 0 and abs(header_gross - p_gross) < 0.05:
                p_gross = header_gross
        else:
            p_net, p_tax, p_gross = grand_net, grand_tax, grand_gross

        page_ctx["本页.金额"] = f"{p_net:,.2f}"
        page_ctx["本页.税额"] = f"{p_tax:,.2f}"
        page_ctx["本页.合计金额"] = f"{p_gross:,.2f}"
        page_ctx["本页.合计大写"] = amount_to_chinese_upper(p_gross)
        page_ctx["总计.金额"] = f"{grand_net:,.2f}"
        page_ctx["总计.应发合计"] = f"{grand_net:,.2f}"
        page_ctx["总计.税额"] = f"{grand_tax:,.2f}"
        page_ctx["总计.个税合计"] = f"{grand_tax:,.2f}"
        page_ctx["总计.合计金额"] = f"{grand_gross:,.2f}"
        page_ctx["总计.实发合计"] = f"{grand_gross:,.2f}"
        page_ctx["总计.合计大写"] = grand_upper
        page_ctx["页码"] = str(page_no)
        page_ctx["总页数"] = str(total_pages)
        page_ctx["本页行数"] = str(len(page_items))
        page_ctx["总行数"] = str(len(items))
        return page_ctx

    def build_single_page_html(
        page_items: list[dict[str, Any]],
        page_no: int,
        total_pages: int,
        *,
        expand_extra: bool,
        card_item: dict[str, Any] | None = None,
    ) -> str:
        s_row = dband["start_row"] if (dband and card_item is None) else None
        e_row = dband["end_row"] if (dband and card_item is None) else None
        t_row = dband["template_row"] if (dband and card_item is None) else None
        slot_count = (e_row - s_row + 1) if (s_row is not None and e_row is not None) else 0
        extra_rows = max(0, len(page_items) - slot_count) if (expand_extra and slot_count > 0) else 0
        page_ctx = _build_page_ctx(page_items, page_no, total_pages)
        if card_item:
            for k, v in card_item.items():
                page_ctx.setdefault(k, v)
                page_ctx[f"{prefix}.{k}"] = v

        visible_rows: set[int] = set()
        for r_idx, r_meta in enumerate(rows):
            if s_row is not None and e_row is not None and s_row <= r_idx <= e_row:
                visible_rows.add(r_idx)
                continue
            rep = r_meta.get("repeat") or "every_page"
            if rep in ("every_page", "print_title"):
                visible_rows.add(r_idx)
            elif rep == "first_page_only" and page_no == 1:
                visible_rows.add(r_idx)
            elif rep == "last_page_only" and page_no == total_pages:
                visible_rows.add(r_idx)

        promoted_cells_by_row: dict[int, list[dict[str, Any]]] = {}
        for cell in schema["cells"]:
            if cell["r"] in visible_rows or cell["rs"] <= 1:
                continue
            for rr in range(cell["r"] + 1, cell["r"] + cell["rs"]):
                if rr in visible_rows:
                    rem_rows = sum(1 for r_chk in range(rr, cell["r"] + cell["rs"]) if r_chk in visible_rows)
                    if rem_rows >= 1:
                        clone_cell = dict(cell)
                        clone_cell["_clipped_rs"] = rem_rows
                        clone_cell["text"] = ""
                        promoted_cells_by_row.setdefault(rr, []).append(clone_cell)
                    break

        # Detect consecutive leading print_title rows (above detail band) for HTML <thead> wrapping in expand mode
        title_stop = s_row if s_row is not None else len(rows)
        thead_end_row = -1
        for r_idx in range(title_stop):
            if (rows[r_idx].get("repeat") == "print_title") and (r_idx in visible_rows):
                thead_end_row = r_idx
            else:
                break

        thead_rows: list[str] = []
        tbody_rows: list[str] = []
        for r_idx in range(len(rows)):
            if r_idx not in visible_rows:
                continue
            if s_row is not None and e_row is not None and s_row <= r_idx <= e_row:
                if r_idx > s_row:
                    continue
                total_det = max(slot_count, len(page_items)) if expand_extra else slot_count
                tpl_cells = cells_by_row.get(t_row, [])
                mid_cells = cells_by_row.get(min(s_row + 1, e_row), tpl_cells)
                end_cells = cells_by_row.get(e_row, tpl_cells)
                for idx in range(total_det):
                    item_data = page_items[idx] if idx < len(page_items) else {}
                    style_src = end_cells if idx == total_det - 1 else (tpl_cells if idx == 0 else mid_cells)
                    tds = []
                    for c_idx, cell in enumerate(tpl_cells):
                        txt = _substitute_tokens(cell["text"], page_ctx, row_item=item_data, detail_prefix=prefix) if item_data else ""
                        s_ref = style_src[c_idx] if c_idx < len(style_src) else cell
                        s_cls = cell_cls_lookup[(s_ref["r"], s_ref["c"])]
                        tds.append(_render_schema_cell_html(cell, txt, s_cls, rs_override=1))
                    tbody_rows.append(f'<tr class="pts-r{s_row}">{"".join(tds)}</tr>')
                continue

            row_cells = sorted(
                list(cells_by_row.get(r_idx, [])) + list(promoted_cells_by_row.get(r_idx, [])),
                key=lambda x: x["c"],
            )
            tds = []
            for cell in row_cells:
                if "_clipped_rs" in cell:
                    rs_ovr: int | None = int(cell["_clipped_rs"])
                elif (
                    extra_rows > 0
                    and e_row is not None
                    and cell["rs"] > 1
                    and (cell["r"] + cell["rs"] - 1) == e_row
                ):
                    rs_ovr = int(cell["rs"]) + extra_rows
                elif cell["rs"] > 1:
                    vis_span = sum(1 for rr in range(cell["r"], cell["r"] + cell["rs"]) if rr in visible_rows)
                    rs_ovr = vis_span if vis_span != cell["rs"] else None
                else:
                    rs_ovr = None
                txt = _substitute_tokens(cell["text"], page_ctx, row_item=card_item, detail_prefix=prefix)
                s_cls = cell_cls_lookup[(cell["r"], cell["c"])]
                tds.append(_render_schema_cell_html(cell, txt, s_cls, rs_override=rs_ovr))
            tr_html = f'<tr class="pts-r{r_idx}">{"".join(tds)}</tr>'
            if card_item is None and r_idx <= thead_end_row:
                thead_rows.append(tr_html)
            else:
                tbody_rows.append(tr_html)

        thead_html = f'<thead>{"".join(thead_rows)}</thead>' if thead_rows else ""
        table_html = f'<table class="xpt-grid">{colgroup_html}{thead_html}<tbody>{"".join(tbody_rows)}</tbody></table>'
        h_left = _substitute_tokens(hdr_cfg.get("left", ""), page_ctx)
        h_center = _substitute_tokens(hdr_cfg.get("center", ""), page_ctx)
        h_right = _substitute_tokens(hdr_cfg.get("right", ""), page_ctx)
        header_html = (
            '<div class="ashan-voucher-header-meta">'
            f'<span class="ashan-voucher-header-left">{html.escape(h_left)}</span>'
            f'<span class="ashan-voucher-header-center">{html.escape(h_center)}</span>'
            f'<span class="ashan-voucher-header-right">{html.escape(h_right)}</span>'
            "</div>"
        ) if (h_left or h_center or h_right) else ""

        f_left = _substitute_tokens(ftr_cfg.get("left", ""), page_ctx)
        f_center = _substitute_tokens(ftr_cfg.get("center", ""), page_ctx)
        f_right = _substitute_tokens(ftr_cfg.get("right", ""), page_ctx)
        footer_html = (
            '<div class="ashan-voucher-footer-meta">'
            f'<span class="ashan-voucher-footer-left">{html.escape(f_left)}</span>'
            f'<span class="ashan-voucher-footer-center">{html.escape(f_center)}</span>'
            f'<span class="ashan-voucher-footer-right">{html.escape(f_right)}</span>'
            "</div>"
        )
        page_break_cls = " pts-page-break" if page_no < total_pages else ""
        return f'<div class="ashan-reim-voucher-sheet {scope_cls}{page_break_cls}">{watermark_html}{header_html}{table_html}{footer_html}</div>'

    if pagination_mode == "card_per_page":
        cards = items or [{}]
        total_pages = len(cards)
        pages_html = "".join(
            build_single_page_html([card], p_idx + 1, total_pages, expand_extra=False, card_item=card)
            for p_idx, card in enumerate(cards)
        )
        extra_total = 0
    elif pagination_mode == "fixed_page" and dband is not None:
        slot_n = max(1, dband["end_row"] - dband["start_row"] + 1)
        chunks = [items[i : i + slot_n] for i in range(0, len(items), slot_n)] or [[]]
        total_pages = len(chunks)
        pages_html = "".join(
            build_single_page_html(chunk, p_idx + 1, total_pages, expand_extra=False)
            for p_idx, chunk in enumerate(chunks)
        )
        extra_total = 0
    else:
        total_pages = 1
        pages_html = build_single_page_html(items, 1, 1, expand_extra=True)
        slot_n = (dband["end_row"] - dband["start_row"] + 1) if dband else 0
        extra_total = max(0, len(items) - slot_n) if slot_n else 0

    return {
        "html": pages_html,
        "css": "\n".join(css_parts),
        "paper_size": schema["paper_size"],
        "orientation": schema["orientation"],
        "scope_class": scope_cls,
        "template_meta": {
            "source": "schema_json",
            "pagination_mode": pagination_mode,
            "cols": len(cols),
            "rows": len(rows) + extra_total,
            "pages": total_pages,
            "actual_items": len(items),
        },
    }


def get_factory_reimbursement_schema() -> dict[str, Any]:
    """Return canonical v1 JSON schema converted losslessly from reimbursement_voucher.xlsx with fixed_page multi-page subtotals."""
    xlsx_path = TEMPLATE_DIR / "reimbursement_voucher.xlsx"
    if xlsx_path.is_file():
        schema = xlsx_to_schema_json(xlsx_path, pagination_mode="fixed_page")
        for cell in schema["cells"]:
            if cell["text"].strip() == "{{金额大写}}":
                cell["text"] = "{{本页.合计大写}}"
            elif cell["text"].strip() == "{{金额小写}}":
                cell["text"] = "{{本页.合计金额}}"
        schema["footer"]["left"] = "单号：{{单号}}　总金额：{{总计.合计金额}}"
        return normalize_schema(schema)
    return normalize_schema({"version": 1, "orientation": "landscape", "pagination_mode": "fixed_page", "cols": [{"px": 80}] * 6, "rows": [{"pt": 22.0}] * 6})


def build_blank_doctype_schema(target_doctype: str = "Purchase Order") -> dict[str, Any]:
    """Create a starter monochrome A4 Landscape JSON schema tailored for a target DocType."""
    if target_doctype == "Payroll Jizhong":
        return get_factory_jizhong_summary_schema()
    if target_doctype == "Payroll Qifu":
        return get_factory_qifu_summary_schema()

    spec = PRINT_DOCTYPE_FIELD_CATALOG.get(target_doctype) or PRINT_DOCTYPE_FIELD_CATALOG["Reimbursement Request"]
    title_label = str(spec["label"]).split("(", 1)[0].strip()
    cols = [{"px": w} for w in (45, 110, 140, 80, 90, 60, 90, 90, 110, 180)]
    rows = [{"pt": 24.0, "repeat": "print_title" if r < 4 else "every_page"} for r in range(14)]
    cells = [
        {"r": 0, "c": 0, "rs": 1, "cs": 10, "text": title_label, "font_pt": 18, "bold": True, "borders": {"t": "medium", "r": "medium", "b": "thin", "l": "medium"}},
        {"r": 1, "c": 0, "rs": 1, "cs": 2, "text": "单据日期", "font_pt": 10, "bold": True, "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 1, "c": 2, "rs": 1, "cs": 3, "text": "{{发议日期}}", "font_pt": 10, "bold": False},
        {"r": 1, "c": 5, "rs": 1, "cs": 2, "text": "往来主体", "font_pt": 10, "bold": True},
        {"r": 1, "c": 7, "rs": 1, "cs": 3, "text": "{{供应商}}", "font_pt": 10, "bold": False, "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},
        {"r": 2, "c": 0, "rs": 1, "cs": 2, "text": "经办 / 主体", "font_pt": 10, "bold": True, "borders": {"t": "thin", "r": "thin", "b": "medium", "l": "medium"}},
        {"r": 2, "c": 2, "rs": 1, "cs": 3, "text": "{{发议者}}", "font_pt": 10, "bold": False, "borders": {"t": "thin", "r": "thin", "b": "medium", "l": "thin"}},
        {"r": 2, "c": 5, "rs": 1, "cs": 2, "text": "本页合计", "font_pt": 10, "bold": True, "borders": {"t": "thin", "r": "thin", "b": "medium", "l": "thin"}},
        {"r": 2, "c": 7, "rs": 1, "cs": 3, "text": "{{本页.合计金额}}", "font_pt": 11, "bold": True, "borders": {"t": "thin", "r": "medium", "b": "medium", "l": "thin"}},
        {"r": 3, "c": 0, "rs": 1, "cs": 1, "text": "序号", "font_pt": 10, "bold": True, "borders": {"t": "medium", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 3, "c": 1, "rs": 1, "cs": 2, "text": "物料名称", "font_pt": 10, "bold": True},
        {"r": 3, "c": 3, "rs": 1, "cs": 1, "text": "规格型号", "font_pt": 10, "bold": True},
        {"r": 3, "c": 4, "rs": 1, "cs": 1, "text": "数量", "font_pt": 10, "bold": True},
        {"r": 3, "c": 5, "rs": 1, "cs": 1, "text": "单位", "font_pt": 10, "bold": True},
        {"r": 3, "c": 6, "rs": 1, "cs": 1, "text": "单价", "font_pt": 10, "bold": True},
        {"r": 3, "c": 7, "rs": 1, "cs": 1, "text": "金额", "font_pt": 10, "bold": True},
        {"r": 3, "c": 8, "rs": 1, "cs": 1, "text": "税额", "font_pt": 10, "bold": True},
        {"r": 3, "c": 9, "rs": 1, "cs": 1, "text": "备注", "font_pt": 10, "bold": True, "borders": {"t": "medium", "r": "medium", "b": "thin", "l": "thin"}},
    ]
    det_tokens = [
        "{{明细.序号}}",
        "{{明细.物料名称}}",
        "{{明细.规格型号}}",
        "{{明细.数量}}",
        "{{明细.单位}}",
        "{{明细.单价}}",
        "{{明细.金额}}",
        "{{明细.税额}}",
        "{{明细.备注}}",
    ]
    det_cols = [(0, 1), (1, 2), (3, 1), (4, 1), (5, 1), (6, 1), (7, 1), (8, 1), (9, 1)]
    for rr in range(4, 13):
        is_last = rr == 12
        for idx, (c_start, cs) in enumerate(det_cols):
            cells.append({
                "r": rr,
                "c": c_start,
                "rs": 1,
                "cs": cs,
                "text": det_tokens[idx] if rr == 4 else "",
                "font_pt": 10,
                "bold": False,
                "borders": {
                    "t": "thin",
                    "r": "medium" if (c_start + cs == 10) else "thin",
                    "b": "medium" if is_last else "thin",
                    "l": "medium" if c_start == 0 else "thin",
                },
            })
    cells.extend([
        {"r": 13, "c": 0, "rs": 1, "cs": 2, "text": "制单人", "font_pt": 10, "bold": True, "borders": {"t": "medium", "r": "thin", "b": "medium", "l": "medium"}},
        {"r": 13, "c": 2, "rs": 1, "cs": 3, "text": "{{制单人}}", "font_pt": 10, "bold": False, "borders": {"t": "medium", "r": "thin", "b": "medium", "l": "thin"}},
        {"r": 13, "c": 5, "rs": 1, "cs": 2, "text": "审核签字", "font_pt": 10, "bold": True, "borders": {"t": "medium", "r": "thin", "b": "medium", "l": "thin"}},
        {"r": 13, "c": 7, "rs": 1, "cs": 3, "text": "", "font_pt": 10, "bold": False, "borders": {"t": "medium", "r": "medium", "b": "medium", "l": "thin"}},
    ])
    return normalize_schema({
        "version": 1,
        "paper_size": "A4",
        "orientation": "landscape",
        "pagination_mode": "fixed_page",
        "detail_band": {"start_row": 4, "end_row": 12, "template_row": 4, "prefix": "明细"},
        "cols": cols,
        "rows": rows,
        "cells": cells,
        "header": {"left": "", "center": "", "right": "", "font_pt": 9.0, "bold": False},
        "footer": {
            "left": "单号：{{单号}}　总金额：{{总计.合计金额}}",
            "center": "第 {{页码}} 页 / 共 {{总页数}} 页",
            "right": "打印时间：{{打印时间}} ｜ {{打印次数}}",
            "font_pt": 9.0,
            "bold": False,
        },
    })


def get_factory_jizhong_slip_schema() -> dict[str, Any]:
    """Return DL-envelope 1-employee-per-page salary slip schema strictly scoped to Jizhong."""
    cols = [{"px": w} for w in (96, 96, 100, 96, 96, 98, 98, 98)]  # total 778px fits 208mm DL safe width
    rows = [{"pt": pt, "repeat": "every_page"} for pt in (26.0, 21.0, 21.0, 23.0, 21.0, 23.0, 23.0, 21.0)]
    cells = [
        {"r": 0, "c": 0, "rs": 1, "cs": 8, "text": "{{公司名称}} · 个人工资条 ({{会计期间}})", "font_pt": 13, "bold": True, "borders": {"t": "medium", "r": "medium", "b": "thin", "l": "medium"}},
        {"r": 1, "c": 0, "rs": 1, "cs": 1, "text": "工号", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc", "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 1, "c": 1, "rs": 1, "cs": 1, "text": "{{明细.工号}}", "font_pt": 9.5},
        {"r": 1, "c": 2, "rs": 1, "cs": 1, "text": "姓名", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 1, "c": 3, "rs": 1, "cs": 1, "text": "{{明细.姓名}}", "font_pt": 10, "bold": True},
        {"r": 1, "c": 4, "rs": 1, "cs": 1, "text": "用工性质", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 1, "c": 5, "rs": 1, "cs": 1, "text": "{{明细.用工性质}}", "font_pt": 9.5},
        {"r": 1, "c": 6, "rs": 1, "cs": 1, "text": "计薪方式", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 1, "c": 7, "rs": 1, "cs": 1, "text": "{{明细.计薪方式}}", "font_pt": 9.0, "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},

        {"r": 2, "c": 0, "rs": 1, "cs": 1, "text": "基本工资", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc", "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 2, "c": 1, "rs": 1, "cs": 1, "text": "基本补贴", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 2, "c": 2, "rs": 1, "cs": 1, "text": "绩效奖金", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 2, "c": 3, "rs": 1, "cs": 1, "text": "职位津贴", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 2, "c": 4, "rs": 1, "cs": 1, "text": "1.5倍工资", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 2, "c": 5, "rs": 1, "cs": 1, "text": "2倍工资", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 2, "c": 6, "rs": 1, "cs": 1, "text": "3倍工资", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 2, "c": 7, "rs": 1, "cs": 1, "text": "餐补工资", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc", "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},

        {"r": 3, "c": 0, "rs": 1, "cs": 1, "text": "{{明细.基本工资}}", "font_pt": 10, "align": "right", "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 3, "c": 1, "rs": 1, "cs": 1, "text": "{{明细.基本补贴}}", "font_pt": 10, "align": "right"},
        {"r": 3, "c": 2, "rs": 1, "cs": 1, "text": "{{明细.绩效奖金}}", "font_pt": 10, "align": "right"},
        {"r": 3, "c": 3, "rs": 1, "cs": 1, "text": "{{明细.职位津贴}}", "font_pt": 10, "align": "right"},
        {"r": 3, "c": 4, "rs": 1, "cs": 1, "text": "{{明细.1.5倍工资}}", "font_pt": 10, "align": "right"},
        {"r": 3, "c": 5, "rs": 1, "cs": 1, "text": "{{明细.2倍工资}}", "font_pt": 10, "align": "right"},
        {"r": 3, "c": 6, "rs": 1, "cs": 1, "text": "{{明细.3倍工资}}", "font_pt": 10, "align": "right"},
        {"r": 3, "c": 7, "rs": 1, "cs": 1, "text": "{{明细.餐补工资}}", "font_pt": 10, "align": "right", "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},

        {"r": 4, "c": 0, "rs": 1, "cs": 1, "text": "应发合计", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc", "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 4, "c": 1, "rs": 1, "cs": 1, "text": "工资调整", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 4, "c": 2, "rs": 1, "cs": 1, "text": "代缴社保", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 4, "c": 3, "rs": 1, "cs": 1, "text": "代缴公积金", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 4, "c": 4, "rs": 1, "cs": 1, "text": "代扣个税", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 4, "c": 5, "rs": 1, "cs": 1, "text": "实发工资", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 4, "c": 6, "rs": 1, "cs": 2, "text": "实发金额大写", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc", "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},

        {"r": 5, "c": 0, "rs": 1, "cs": 1, "text": "{{明细.应发工资}}", "font_pt": 10, "bold": True, "align": "right", "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 5, "c": 1, "rs": 1, "cs": 1, "text": "{{明细.工资调整}}", "font_pt": 10, "align": "right"},
        {"r": 5, "c": 2, "rs": 1, "cs": 1, "text": "{{明细.代缴社保}}", "font_pt": 10, "align": "right"},
        {"r": 5, "c": 3, "rs": 1, "cs": 1, "text": "{{明细.代缴公积金}}", "font_pt": 10, "align": "right"},
        {"r": 5, "c": 4, "rs": 1, "cs": 1, "text": "{{明细.代扣个税}}", "font_pt": 10, "align": "right"},
        {"r": 5, "c": 5, "rs": 1, "cs": 1, "text": "{{明细.实发工资}}", "font_pt": 10.5, "bold": True, "align": "right"},
        {"r": 5, "c": 6, "rs": 1, "cs": 2, "text": "{{明细.实发大写}}", "font_pt": 9.5, "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},

        {"r": 6, "c": 0, "rs": 1, "cs": 1, "text": "现金配钞", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc", "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 6, "c": 1, "rs": 1, "cs": 4, "text": "现金 ¥{{明细.现金发放}} ｜ {{明细.配钞摘要}}", "font_pt": 9.5, "align": "left"},
        {"r": 6, "c": 5, "rs": 1, "cs": 1, "text": "收款签字", "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc"},
        {"r": 6, "c": 6, "rs": 1, "cs": 2, "text": "", "font_pt": 10, "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},

        {"r": 7, "c": 0, "rs": 1, "cs": 5, "text": "现金请当面点清，如有疑问请于发放当日联系财务核对", "font_pt": 8.5, "align": "left", "borders": {"t": "thin", "r": "thin", "b": "medium", "l": "medium"}},
        {"r": 7, "c": 5, "rs": 1, "cs": 1, "text": "发放日期", "font_pt": 9, "bold": True, "borders": {"t": "thin", "r": "thin", "b": "medium", "l": "thin"}},
        {"r": 7, "c": 6, "rs": 1, "cs": 2, "text": "    年   月   日", "font_pt": 9, "borders": {"t": "thin", "r": "medium", "b": "medium", "l": "thin"}},
    ]
    return normalize_schema({
        "version": 1,
        "paper_size": "DL",
        "orientation": "landscape",
        "margins_mm": {"top": 5.0, "right": 6.0, "bottom": 6.0, "left": 6.0},
        "pagination_mode": "card_per_page",
        "cols": cols,
        "rows": rows,
        "cells": cells,
        "header": {"left": "", "center": "", "right": "", "font_pt": 8.5, "bold": False},
        "footer": {"left": "单号：{{单号}}", "center": "第 {{页码}} / {{总页数}} 人", "right": "打印：{{打印时间}}", "font_pt": 8.5, "bold": False},
    })


def get_factory_jizhong_summary_schema() -> dict[str, Any]:
    """Return A4 Landscape multi-page summary payroll sheet strictly scoped to Jizhong."""
    cols = [{"px": w} for w in (38, 58, 66, 68, 64, 66, 66, 64, 62, 72, 62, 62, 60, 74, 173)]  # 1055px fits A4 landscape
    rows = [{"pt": 28.0, "repeat": "print_title"}, {"pt": 24.0, "repeat": "print_title"}]
    rows.extend({"pt": 21.5, "repeat": "every_page"} for _ in range(12))
    rows.extend([
        {"pt": 23.0, "repeat": "every_page"},
        {"pt": 24.0, "repeat": "last_page_only"},
    ])
    headers = ["序号", "工号", "姓名", "基本工资", "基本补贴", "绩效奖金", "1.5倍工资", "2倍工资", "3倍工资", "应发合计", "代缴社保", "公积金", "代扣个税", "实发工资", "配钞明细 / 签字"]
    tokens = ["{{明细.序号}}", "{{明细.工号}}", "{{明细.姓名}}", "{{明细.基本工资}}", "{{明细.基本补贴}}", "{{明细.绩效奖金}}", "{{明细.1.5倍工资}}", "{{明细.2倍工资}}", "{{明细.3倍工资}}", "{{明细.应发工资}}", "{{明细.代缴社保}}", "{{明细.代缴公积金}}", "{{明细.代扣个税}}", "{{明细.实发工资}}", "{{明细.配钞摘要}}"]
    cells: list[dict[str, Any]] = [
        {"r": 0, "c": 0, "rs": 1, "cs": 15, "text": "{{公司名称}} · {{会计期间}} 月度工资汇总与发放签领表", "font_pt": 15, "bold": True, "borders": {"t": "medium", "r": "medium", "b": "thin", "l": "medium"}},
    ]
    for idx, lbl in enumerate(headers):
        cells.append({
            "r": 1, "c": idx, "rs": 1, "cs": 1, "text": lbl, "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc",
            "borders": {"t": "thin", "r": "medium" if idx == 14 else "thin", "b": "medium", "l": "medium" if idx == 0 else "thin"},
        })
    for rr in range(2, 14):
        is_last = rr == 13
        for c_idx, tok in enumerate(tokens):
            cells.append({
                "r": rr, "c": c_idx, "rs": 1, "cs": 1,
                "text": tok if rr == 2 else "",
                "font_pt": 9.5,
                "align": "right" if 3 <= c_idx <= 13 else ("left" if c_idx == 14 else "center"),
                "borders": {"t": "thin", "r": "medium" if c_idx == 14 else "thin", "b": "medium" if is_last else "thin", "l": "medium" if c_idx == 0 else "thin"},
            })
    cells.extend([
        {"r": 14, "c": 0, "rs": 1, "cs": 4, "text": "本页人数：{{本页行数}} 人", "font_pt": 9.5, "bold": True, "borders": {"t": "medium", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 14, "c": 4, "rs": 1, "cs": 2, "text": "本页实发小计", "font_pt": 9.5, "bold": True},
        {"r": 14, "c": 6, "rs": 1, "cs": 4, "text": "{{本页.合计金额}}", "font_pt": 10.5, "bold": True, "align": "right"},
        {"r": 14, "c": 10, "rs": 1, "cs": 2, "text": "全表实发总额", "font_pt": 9.5, "bold": True},
        {"r": 14, "c": 12, "rs": 1, "cs": 3, "text": "{{总计.合计金额}}", "font_pt": 10.5, "bold": True, "align": "right", "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},
        {"r": 15, "c": 0, "rs": 1, "cs": 4, "text": "核算：{{制单人}}", "font_pt": 9.5, "align": "left", "borders": {"t": "thin", "r": "thin", "b": "medium", "l": "medium"}},
        {"r": 15, "c": 4, "rs": 1, "cs": 4, "text": "审核：", "font_pt": 9.5, "align": "left", "borders": {"t": "thin", "r": "thin", "b": "medium", "l": "thin"}},
        {"r": 15, "c": 8, "rs": 1, "cs": 3, "text": "审批：", "font_pt": 9.5, "align": "left", "borders": {"t": "thin", "r": "thin", "b": "medium", "l": "thin"}},
        {"r": 15, "c": 11, "rs": 1, "cs": 4, "text": "全表大写：{{总计.合计大写}}", "font_pt": 9.5, "bold": True, "align": "left", "borders": {"t": "thin", "r": "medium", "b": "medium", "l": "thin"}},
    ])
    return normalize_schema({
        "version": 1,
        "paper_size": "A4",
        "orientation": "landscape",
        "pagination_mode": "fixed_page",
        "detail_band": {"start_row": 2, "end_row": 13, "template_row": 2, "prefix": "明细"},
        "cols": cols,
        "rows": rows,
        "cells": cells,
        "header": {"left": "", "center": "", "right": "", "font_pt": 9.0, "bold": False},
        "footer": {"left": "单号：{{单号}}　全表实发：{{总计.合计金额}}", "center": "第 {{页码}} 页 / 共 {{总页数}} 页", "right": "打印时间：{{打印时间}}", "font_pt": 9.0, "bold": False},
    })


def get_factory_qifu_slip_schema() -> dict[str, Any]:
    """Return A4 Landscape 1-employee-per-page salary voucher strictly scoped to Qifu."""
    cols = [{"px": w} for w in (110, 145, 110, 145, 110, 145, 110, 175)]  # 1050px fits A4 landscape
    rows = [{"pt": pt, "repeat": "every_page"} for pt in (32.0, 26.0, 26.0, 26.0, 26.0, 26.0, 26.0, 28.0)]
    cells = [
        {"r": 0, "c": 0, "rs": 1, "cs": 8, "text": "{{公司名称}} · 员工月度薪资签领单 ({{会计期间}})", "font_pt": 15, "bold": True, "borders": {"t": "medium", "r": "medium", "b": "thin", "l": "medium"}},
        {"r": 1, "c": 0, "rs": 1, "cs": 1, "text": "工号", "font_pt": 10, "bold": True, "bg_color": "#f8fafc", "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 1, "c": 1, "rs": 1, "cs": 1, "text": "{{明细.工号}}", "font_pt": 10},
        {"r": 1, "c": 2, "rs": 1, "cs": 1, "text": "姓名", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 1, "c": 3, "rs": 1, "cs": 1, "text": "{{明细.姓名}}", "font_pt": 11, "bold": True},
        {"r": 1, "c": 4, "rs": 1, "cs": 1, "text": "用工性质", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 1, "c": 5, "rs": 1, "cs": 1, "text": "{{明细.用工性质}}", "font_pt": 10},
        {"r": 1, "c": 6, "rs": 1, "cs": 1, "text": "计薪模式", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 1, "c": 7, "rs": 1, "cs": 1, "text": "{{明细.计薪方式}}", "font_pt": 9.5, "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},

        {"r": 2, "c": 0, "rs": 1, "cs": 1, "text": "出勤天数", "font_pt": 10, "bold": True, "bg_color": "#f8fafc", "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 2, "c": 1, "rs": 1, "cs": 1, "text": "天工资", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 2, "c": 2, "rs": 1, "cs": 1, "text": "小时工资", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 2, "c": 3, "rs": 1, "cs": 1, "text": "全勤费", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 2, "c": 4, "rs": 1, "cs": 1, "text": "加班工时", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 2, "c": 5, "rs": 1, "cs": 1, "text": "加班费", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 2, "c": 6, "rs": 1, "cs": 1, "text": "国勤工资", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 2, "c": 7, "rs": 1, "cs": 1, "text": "达标工资 (达标率)", "font_pt": 10, "bold": True, "bg_color": "#f8fafc", "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},

        {"r": 3, "c": 0, "rs": 1, "cs": 1, "text": "{{明细.出勤天数}}", "font_pt": 10, "align": "right", "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 3, "c": 1, "rs": 1, "cs": 1, "text": "{{明细.天工资}}", "font_pt": 10, "align": "right"},
        {"r": 3, "c": 2, "rs": 1, "cs": 1, "text": "{{明细.小时工资}}", "font_pt": 10, "align": "right"},
        {"r": 3, "c": 3, "rs": 1, "cs": 1, "text": "{{明细.全勤费}}", "font_pt": 10, "align": "right"},
        {"r": 3, "c": 4, "rs": 1, "cs": 1, "text": "{{明细.加班工时}}", "font_pt": 10, "align": "right"},
        {"r": 3, "c": 5, "rs": 1, "cs": 1, "text": "{{明细.加班费}}", "font_pt": 10, "align": "right"},
        {"r": 3, "c": 6, "rs": 1, "cs": 1, "text": "{{明细.国勤工资}}", "font_pt": 10, "align": "right"},
        {"r": 3, "c": 7, "rs": 1, "cs": 1, "text": "{{明细.达标工资}} ({{明细.达标率}})", "font_pt": 10, "align": "right", "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},

        {"r": 4, "c": 0, "rs": 1, "cs": 1, "text": "职位津贴", "font_pt": 10, "bold": True, "bg_color": "#f8fafc", "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 4, "c": 1, "rs": 1, "cs": 1, "text": "扣除", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 4, "c": 2, "rs": 1, "cs": 1, "text": "车间实发", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 4, "c": 3, "rs": 1, "cs": 1, "text": "税前应发", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 4, "c": 4, "rs": 1, "cs": 1, "text": "代缴社保", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 4, "c": 5, "rs": 1, "cs": 1, "text": "代缴公积金", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 4, "c": 6, "rs": 1, "cs": 1, "text": "代扣个税", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 4, "c": 7, "rs": 1, "cs": 1, "text": "实发工资", "font_pt": 10.5, "bold": True, "bg_color": "#f8fafc", "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},

        {"r": 5, "c": 0, "rs": 1, "cs": 1, "text": "{{明细.职位津贴}}", "font_pt": 10, "align": "right", "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 5, "c": 1, "rs": 1, "cs": 1, "text": "{{明细.扣除}}", "font_pt": 10, "align": "right"},
        {"r": 5, "c": 2, "rs": 1, "cs": 1, "text": "{{明细.车间实发}}", "font_pt": 10, "align": "right"},
        {"r": 5, "c": 3, "rs": 1, "cs": 1, "text": "{{明细.应发工资}}", "font_pt": 10, "bold": True, "align": "right"},
        {"r": 5, "c": 4, "rs": 1, "cs": 1, "text": "{{明细.代缴社保}}", "font_pt": 10, "align": "right"},
        {"r": 5, "c": 5, "rs": 1, "cs": 1, "text": "{{明细.代缴公积金}}", "font_pt": 10, "align": "right"},
        {"r": 5, "c": 6, "rs": 1, "cs": 1, "text": "{{明细.代扣个税}}", "font_pt": 10, "align": "right"},
        {"r": 5, "c": 7, "rs": 1, "cs": 1, "text": "{{明细.实发工资}}", "font_pt": 11.5, "bold": True, "align": "right", "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},

        {"r": 6, "c": 0, "rs": 1, "cs": 2, "text": "实发金额大写", "font_pt": 10, "bold": True, "bg_color": "#f8fafc", "borders": {"t": "thin", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 6, "c": 2, "rs": 1, "cs": 4, "text": "{{明细.实发大写}}", "font_pt": 10.5, "bold": True, "align": "left"},
        {"r": 6, "c": 6, "rs": 1, "cs": 1, "text": "领款人签字", "font_pt": 10, "bold": True, "bg_color": "#f8fafc"},
        {"r": 6, "c": 7, "rs": 1, "cs": 1, "text": "", "font_pt": 10, "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},

        {"r": 7, "c": 0, "rs": 1, "cs": 5, "text": "核算：{{制单人}}　　复核：__________", "font_pt": 9.5, "align": "left", "borders": {"t": "thin", "r": "thin", "b": "medium", "l": "medium"}},
        {"r": 7, "c": 5, "rs": 1, "cs": 3, "text": "领取日期：    年   月   日", "font_pt": 9.5, "align": "right", "borders": {"t": "thin", "r": "medium", "b": "medium", "l": "thin"}},
    ]
    return normalize_schema({
        "version": 1,
        "paper_size": "A4",
        "orientation": "landscape",
        "pagination_mode": "card_per_page",
        "cols": cols,
        "rows": rows,
        "cells": cells,
        "header": {"left": "", "center": "", "right": "", "font_pt": 9.0, "bold": False},
        "footer": {"left": "单号：{{单号}}", "center": "第 {{页码}} 页 / 共 {{总页数}} 人", "right": "打印时间：{{打印时间}}", "font_pt": 9.0, "bold": False},
    })


def get_factory_qifu_summary_schema() -> dict[str, Any]:
    """Return A4 Landscape multi-page payroll distribution summary strictly scoped to Qifu."""
    cols = [{"px": w} for w in (38, 60, 68, 66, 62, 68, 62, 68, 68, 72, 74, 66, 66, 62, 74, 81)]  # 1055px fits A4 landscape
    rows = [{"pt": 28.0, "repeat": "print_title"}, {"pt": 24.0, "repeat": "print_title"}]
    rows.extend({"pt": 21.5, "repeat": "every_page"} for _ in range(12))
    rows.extend([
        {"pt": 23.0, "repeat": "every_page"},
        {"pt": 24.0, "repeat": "last_page_only"},
    ])
    headers = ["序号", "工号", "姓名", "出勤天数", "小时工资", "全勤费", "加班工时", "加班费", "达标工资", "职位津贴", "车间实发", "代缴社保", "公积金", "代扣个税", "实发工资", "收款签字"]
    tokens = ["{{明细.序号}}", "{{明细.工号}}", "{{明细.姓名}}", "{{明细.出勤天数}}", "{{明细.小时工资}}", "{{明细.全勤费}}", "{{明细.加班工时}}", "{{明细.加班费}}", "{{明细.达标工资}}", "{{明细.职位津贴}}", "{{明细.车间实发}}", "{{明细.代缴社保}}", "{{明细.代缴公积金}}", "{{明细.代扣个税}}", "{{明细.实发工资}}", ""]
    cells: list[dict[str, Any]] = [
        {"r": 0, "c": 0, "rs": 1, "cs": 16, "text": "{{公司名称}} · {{会计期间}} 月度薪资发放汇总表", "font_pt": 15, "bold": True, "borders": {"t": "medium", "r": "medium", "b": "thin", "l": "medium"}},
    ]
    for idx, lbl in enumerate(headers):
        cells.append({
            "r": 1, "c": idx, "rs": 1, "cs": 1, "text": lbl, "font_pt": 9.5, "bold": True, "bg_color": "#f8fafc",
            "borders": {"t": "thin", "r": "medium" if idx == 15 else "thin", "b": "medium", "l": "medium" if idx == 0 else "thin"},
        })
    for rr in range(2, 14):
        is_last = rr == 13
        for c_idx, tok in enumerate(tokens):
            cells.append({
                "r": rr, "c": c_idx, "rs": 1, "cs": 1,
                "text": tok if rr == 2 else "",
                "font_pt": 9.5,
                "align": "right" if 3 <= c_idx <= 14 else "center",
                "borders": {"t": "thin", "r": "medium" if c_idx == 15 else "thin", "b": "medium" if is_last else "thin", "l": "medium" if c_idx == 0 else "thin"},
            })
    cells.extend([
        {"r": 14, "c": 0, "rs": 1, "cs": 4, "text": "本页人数：{{本页行数}} 人", "font_pt": 9.5, "bold": True, "borders": {"t": "medium", "r": "thin", "b": "thin", "l": "medium"}},
        {"r": 14, "c": 4, "rs": 1, "cs": 3, "text": "本页实发小计", "font_pt": 9.5, "bold": True},
        {"r": 14, "c": 7, "rs": 1, "cs": 3, "text": "{{本页.合计金额}}", "font_pt": 10.5, "bold": True, "align": "right"},
        {"r": 14, "c": 10, "rs": 1, "cs": 3, "text": "全表实发总额", "font_pt": 9.5, "bold": True},
        {"r": 14, "c": 13, "rs": 1, "cs": 3, "text": "{{总计.合计金额}}", "font_pt": 10.5, "bold": True, "align": "right", "borders": {"t": "thin", "r": "medium", "b": "thin", "l": "thin"}},
        {"r": 15, "c": 0, "rs": 1, "cs": 4, "text": "制表：{{制单人}}", "font_pt": 9.5, "align": "left", "borders": {"t": "thin", "r": "thin", "b": "medium", "l": "medium"}},
        {"r": 15, "c": 4, "rs": 1, "cs": 4, "text": "审核：", "font_pt": 9.5, "align": "left", "borders": {"t": "thin", "r": "thin", "b": "medium", "l": "thin"}},
        {"r": 15, "c": 8, "rs": 1, "cs": 4, "text": "审批：", "font_pt": 9.5, "align": "left", "borders": {"t": "thin", "r": "thin", "b": "medium", "l": "thin"}},
        {"r": 15, "c": 12, "rs": 1, "cs": 4, "text": "全表大写：{{总计.合计大写}}", "font_pt": 9.5, "bold": True, "align": "left", "borders": {"t": "thin", "r": "medium", "b": "medium", "l": "thin"}},
    ])
    return normalize_schema({
        "version": 1,
        "paper_size": "A4",
        "orientation": "landscape",
        "pagination_mode": "fixed_page",
        "detail_band": {"start_row": 2, "end_row": 13, "template_row": 2, "prefix": "明细"},
        "cols": cols,
        "rows": rows,
        "cells": cells,
        "header": {"left": "", "center": "", "right": "", "font_pt": 9.0, "bold": False},
        "footer": {"left": "单号：{{单号}}　全表实发：{{总计.合计金额}}", "center": "第 {{页码}} 页 / 共 {{总页数}} 页", "right": "打印时间：{{打印时间}}", "font_pt": 9.0, "bold": False},
    })
