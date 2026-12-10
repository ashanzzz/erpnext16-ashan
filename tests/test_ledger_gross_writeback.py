"""底账回写「价税合计」口径的回归测试。

历史缺陷：税局底账（Tax Invoice）回写采购发票/入库单行时，把
``custom_gross_rate / custom_gross_amount`` 写成 ``item.rate / item.amount``，
而这两个字段本身已经是**不含税**金额，结果是行的「价税合计」等于净额，
比真实票面少一道税。下游凡是按「价税合计」取数的认领、付款与打印全部跟着少算。

本测试不依赖 Frappe 运行环境：它从源码里提取 ``gross_from_ledger`` 纯函数，
用最小 ``flt`` 桩执行真实算术，因此可以在无 bench 的 CI 里跑。
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement" / "services" / "line_tax_normalize.py"


def _load_gross_from_ledger():
    source = SERVICE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    node = next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "gross_from_ledger"),
        None,
    )
    assert node is not None, "gross_from_ledger 必须存在：价税合计只能由它推导"

    def flt(value, precision=None):
        try:
            number = float(value or 0)
        except (TypeError, ValueError):
            number = 0.0
        if precision is None:
            return number
        return round(number, precision)

    namespace = {"flt": flt}
    module = ast.Module(body=[node], type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), str(SERVICE), "exec"), namespace)  # noqa: S102
    return namespace["gross_from_ledger"]


def test_gross_prefers_printed_ledger_line_total():
    """税票印出的价税合计优先：分位抹零时不以 净额×(1+税率) 覆盖票面。"""
    gross_from_ledger = _load_gross_from_ledger()
    # 500 本 × 含税 6.60 = 3,300.00；净额 2,920.35、税额 379.65
    assert gross_from_ledger(500, 2920.35, 379.65, 3300.00) == (3300.00, 6.6)
    # 票面抹零：净额 + 税额 = 3,299.99，但票面价税合计是 3,300.00
    assert gross_from_ledger(500, 2920.35, 379.64, 3300.00) == (3300.00, 6.6)


def test_gross_falls_back_to_net_plus_tax():
    """底账缺价税合计（比例分摊场景）时回退到「净额 + 税额」。"""
    gross_from_ledger = _load_gross_from_ledger()
    assert gross_from_ledger(100, 584.07, 75.93, 0.0) == (660.00, 6.6)
    assert gross_from_ledger(1, 100.0, 13.0, None) == (113.0, 113.0)


def test_zero_quantity_does_not_divide_by_zero():
    gross_from_ledger = _load_gross_from_ledger()
    gross_amount, gross_rate = gross_from_ledger(0, 100.0, 13.0, 113.0)
    assert gross_amount == 113.0
    assert gross_rate == 113.0


def test_service_no_longer_writes_net_amount_as_gross():
    """回写路径不得再把 rate/amount 当成价税合计写入。"""
    source = SERVICE.read_text(encoding="utf-8")
    assert '"custom_gross_rate": flt(item.rate)' not in source
    assert '"custom_gross_amount": flt(item.amount)' not in source
    assert '"custom_gross_rate": flt(pr_item.rate)' not in source
    assert '"custom_gross_amount": flt(pr_item.amount)' not in source
