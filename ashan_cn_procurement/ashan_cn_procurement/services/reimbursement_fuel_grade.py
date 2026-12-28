# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt
"""成品油发票行识别（汽油 / 柴油 油号与升数）。

税局成品油发票的明细行形如：

    ItemName = "*汽油*95号汽油"   SpecMod = "95#"   MeaUnits = "升"
    Quantity = 500   UnPrice = 7.16906   Amount = 3584.53   TaxRate = 0.13

这些字段本身是正确的，但项目名称带着税收分类前缀（``*汽油*``），无法直接命中
物料档案；部分发票还把升数只落在数量列、单价与金额彼此可互相推导。本模块把一行
发票明细规范成可直接落单的成品油行：

* 品名 -> ``95号汽油``（物料档案可命中，无税收分类前缀）
* 规格 -> ``95#``
* 单位 -> ``升``
* 数量 -> 真实升数（优先发票数量，其次金额 ÷ 单价）
* 单价 / 不含税金额 / 税额 / 价税合计 -> 原样保留（发票口径）

模块只依赖标准库，便于脱离 Frappe 运行时直接单元测试；调用方负责权限与写库。
"""

from __future__ import annotations

import re
from typing import Any, Mapping

# 成品油关键字：命中即视为成品油行，需要按油号归并
FUEL_KEYWORDS = ("汽油", "柴油", "车用汽油", "车用柴油", "成品油", "燃料油", "乙醇汽油")

# 润滑油关键字：这些是机油/齿轮油一类的桶装辅料，虽含「柴油」「汽油」字样
# 但按升归并到车用油会污染油品台账，必须先行排除。
LUBRICANT_KEYWORDS = ("机油", "齿轮油", "润滑油", "液压油", "传动油", "防冻液", "刹车油")

# 规范油号 -> 展示用物料名。键为 (油品类别, 标号)
_CANONICAL_GRADES: dict[str, dict[str, str]] = {
    "汽油": {"89": "89# 汽油", "92": "92# 汽油", "95": "95# 汽油", "98": "98# 汽油"},
    "柴油": {"0": "0# 柴油", "-10": "-10# 柴油", "-20": "-20# 柴油", "-35": "-35# 柴油"},
}

# 展示用物料名：与既有物料档案口径一致。
# 生产库现役成品油物料为 `车用油-0#柴油`（货车费用/升/不维护库存），
# 汽油按同一规范派生 `车用油-92#汽油`、`车用油-95#汽油`；
# 负号标号用「负」字避免出现 `车用油--10#柴油` 这样的双连字符。
_ITEM_NAMES: dict[str, str] = {
    "89# 汽油": "车用油-89#汽油",
    "92# 汽油": "车用油-92#汽油",
    "95# 汽油": "车用油-95#汽油",
    "98# 汽油": "车用油-98#汽油",
    "0# 柴油": "车用油-0#柴油",
    "-10# 柴油": "车用油-负10#柴油",
    "-20# 柴油": "车用油-负20#柴油",
    "-35# 柴油": "车用油-负35#柴油",
}

# 升量单位：出现这些单位时，数量列本身就是升数
_LITER_UNITS = {"升", "公升", "l", "lt", "liter", "litre", "litter"}

# 形如 92 / 92# / 92号 / -10# / -10 号（避免命中 E10 等字母编码前缀或年份长数字）
_EXPLICIT_GRADE_RE = re.compile(r"(?<![A-Za-z0-9])(-?\d{1,2})\s*(?:#|号)")
_ANY_GRADE_RE = re.compile(r"(?<![A-Za-z0-9])(-?\d{1,2})(?!\d)")


def _clean_text(*values: Any) -> str:
    """合并多段文本并统一全角、去掉税收分类前缀与空白。"""
    parts = []
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        # 全角字符归一，避免“９５号”这类录入识别不到
        text = text.translate(
            str.maketrans(
                "０１２３４５６７８９＃－（）　",
                "0123456789#-() ",
            )
        )
        parts.append(text)
    merged = " ".join(parts)
    # 税收分类前缀形如 *汽油* / *其他化学制品* ，只保留业务名称
    merged = re.sub(r"\*[^*]{1,32}\*", " ", merged)
    return re.sub(r"\s+", " ", merged).strip()


def detect_fuel_type(text: str) -> str:
    """返回「汽油」「柴油」或空串。车用汽油/乙醇汽油统一归入汽油。"""
    if not text:
        return ""
    if "汽油" in text:
        return "汽油"
    if "柴油" in text:
        return "柴油"
    return ""


def is_fuel_line(item_name: Any = "", spec_model: Any = "") -> bool:
    """该行是否为成品油行。"""
    text = _clean_text(item_name, spec_model)
    if not text:
        return False
    # 机油/齿轮油等润滑油虽然带「柴油」「汽油」字样，但不属于成品油
    if any(keyword in text for keyword in LUBRICANT_KEYWORDS):
        return False
    return any(keyword in text for keyword in FUEL_KEYWORDS)


def _match_candidate_number(raw_num: str, valid_numbers: Mapping[str, Any] | set[str] | None) -> str:
    num = "0" if raw_num == "-0" else raw_num
    if not valid_numbers:
        return num
    if num in valid_numbers:
        return num
    if num.startswith("-") and num[1:] in valid_numbers:
        return num[1:]
    return ""


def _extract_grade_number(
    text: str,
    valid_numbers: Mapping[str, Any] | set[str] | None = None,
) -> str:
    """从文本里取标号，返回 '92' / '-10' 这样的字符串，取不到返回空串。

    跳过如 E10（乙醇比例前缀）等字母前缀编码，优先匹配带 ``#``/``号`` 的油号，
    并在提供 ``valid_numbers`` 时优先返回合法油号。
    """
    first_explicit = ""
    for match in _EXPLICIT_GRADE_RE.finditer(text):
        raw_num = match.group(1)
        if not first_explicit:
            first_explicit = "0" if raw_num == "-0" else raw_num
        matched = _match_candidate_number(raw_num, valid_numbers)
        if matched:
            return matched
    if first_explicit and not valid_numbers:
        return first_explicit

    first_any = ""
    for match in _ANY_GRADE_RE.finditer(text):
        raw_num = match.group(1)
        if not first_any:
            first_any = "0" if raw_num == "-0" else raw_num
        matched = _match_candidate_number(raw_num, valid_numbers)
        if matched:
            return matched
    return first_explicit or first_any


def resolve_fuel_grade(item_name: Any = "", spec_model: Any = "") -> str:
    """解析规范油号，如 ``95# 汽油``、``0# 柴油``；无法确定油品类别时返回空串。"""
    name_text = _clean_text(item_name)
    spec_text = _clean_text(spec_model)
    fuel_type = detect_fuel_type(spec_text) or detect_fuel_type(name_text)
    if not fuel_type:
        return ""
    # 规格列通常只写标号（如 95#），优先在规格里取；取不到再看品名
    table = _CANONICAL_GRADES[fuel_type]
    number = _extract_grade_number(spec_text, table) or _extract_grade_number(name_text, table)
    if number in table:
        return table[number]
    if fuel_type == "柴油":
        # 未写标号的柴油按 0# 处理，这是加油站默认发售标号
        return table["0"]
    return ""


def _to_float(value: Any) -> float:
    if value in (None, ""):
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _resolve_liters(unit: str, quantity: Any, unit_price: Any, amount: Any) -> float:
    """确定升数：只有发票单位是升时才直接采信数量；其他单位不猜密度。"""
    qty = _to_float(quantity)
    price = _to_float(unit_price)
    amt = _to_float(amount)
    if unit.strip().lower() in _LITER_UNITS or not unit.strip():
        if qty > 0:
            return round(qty, 4)
        if price > 0 and amt > 0:
            return round(amt / price, 4)
    # 公斤、桶等单位无法在没有密度/包装规格时安全换算成升。
    # 返回原数量仅供调用方保留原单位，不得标成升数。
    return qty if qty > 0 else 0.0


def normalize_fuel_line(
    *,
    item_name: Any = "",
    spec_model: Any = "",
    unit: Any = "",
    quantity: Any = None,
    unit_price: Any = None,
    amount: Any = None,
    tax_amount: Any = None,
    line_total: Any = None,
) -> dict[str, Any] | None:
    """把一行发票明细规范成成品油行；不是成品油返回 ``None``。

    返回的字段可直接喂给建单逻辑：``item_name`` / ``spec_model`` / ``uom`` /
    ``quantity`` / ``unit_price`` / ``amount`` / ``tax_amount`` / ``line_total``。
    """
    if not is_fuel_line(item_name, spec_model):
        return None

    grade = resolve_fuel_grade(item_name, spec_model)
    fuel_type = detect_fuel_type(_clean_text(spec_model)) or detect_fuel_type(
        _clean_text(item_name)
    )

    cleaned_name = _clean_text(item_name)
    if grade:
        display_name = _ITEM_NAMES.get(grade, grade)
        spec = grade.split(" ")[0]
    else:
        # 认得出是成品油但认不出标号：保留发票原文，避免错误归并到某个标号
        display_name = cleaned_name or f"成品油-{fuel_type}"
        spec = _clean_text(spec_model)

    source_unit = str(unit or "").strip()
    liters = _resolve_liters(source_unit, quantity, unit_price, amount)
    is_liter_unit = source_unit.lower() in _LITER_UNITS or not source_unit
    if is_liter_unit:
        normalized_unit = "升"
        normalized_quantity = liters
        normalized_name = display_name
        normalized_spec = spec
    else:
        # 未知单位不做没有密度/包装凭据的换算，也不改物料名称或规格，
        # 以发票原始字段落行，避免把 150 公斤伪装为 150 升。
        normalized_unit = source_unit or "升"
        normalized_quantity = _to_float(quantity)
        normalized_name = display_name
        normalized_spec = spec

    return {
        "is_fuel": True,
        "unit_mismatch": not is_liter_unit,
        "fuel_type": fuel_type,
        "fuel_grade": grade,
        "item_name": normalized_name,
        "spec_model": normalized_spec,
        "uom": normalized_unit,
        "quantity": normalized_quantity,
        "unit_price": _to_float(unit_price) or (
            round(_to_float(amount) / normalized_quantity, 6) if normalized_quantity > 0 else 0.0
        ),
        "amount": _to_float(amount),
        "tax_amount": _to_float(tax_amount),
        "line_total": _to_float(line_total) if line_total not in (None, "") else (
            _to_float(amount) + _to_float(tax_amount)
        ),
        "original_item_name": cleaned_name,
    }


def normalize_fuel_mapping(row: Mapping[str, Any]) -> dict[str, Any] | None:
    """按常见字段名（发票明细字典）取值的便捷封装。"""
    if not isinstance(row, Mapping):
        return None
    return normalize_fuel_line(
        item_name=row.get("item_name") or row.get("item"),
        spec_model=row.get("spec_model") or row.get("spec") or row.get("description"),
        unit=row.get("unit") or row.get("uom"),
        quantity=row.get("quantity", row.get("qty")),
        unit_price=row.get("unit_price", row.get("rate")),
        amount=row.get("amount"),
        tax_amount=row.get("tax_amount"),
        line_total=row.get("line_total"),
    )


def parse_tax_rate_percent(tax_rate_text: Any = "", fallback_rate: Any = None) -> float | None:
    """Parse VAT rate text like '13%' or '免税' into a percentage float, or None if missing."""
    if fallback_rate not in (None, ""):
        num = _to_float(fallback_rate)
        if num > 0:
            return round(num, 2)
    raw = str(tax_rate_text or "").strip()
    if not raw:
        return None
    if raw in ("免税", "不征税", "0", "0%"):
        return 0.0
    cleaned = raw.rstrip("%").strip()
    try:
        val = float(cleaned)
    except ValueError:
        return None
    return round(val, 2) if val >= 0 else None

from ashan_cn_procurement.reimbursement.consolidation import (  # noqa: E402, F401
    consolidate_fuel_invoice_items,
    consolidate_tax_invoice_items,
    strip_tax_category_prefix,
)
