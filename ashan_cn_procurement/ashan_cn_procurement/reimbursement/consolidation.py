"""Pure-Python fuel and tax-invoice discount consolidation helpers."""

from __future__ import annotations

import re
from typing import Any, Mapping

from ashan_cn_procurement.services.reimbursement_fuel_grade import (
    _ITEM_NAMES,
    _clean_text,
    _to_float,
    normalize_fuel_line,
    parse_tax_rate_percent,
)

def consolidate_fuel_invoice_items(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Consolidate fuel invoice rows (including negative discount lines) by canonical grade.

    Same-grade fuel lines on a single invoice (e.g. two 95# rows, or 0# diesel +
    0# discount row) are merged into one row in first-appearance order:
    - quantity = sum(quantities)
    - amount = round(sum(amounts), 2)          # total - discount
    - tax_amount = round(sum(tax_amounts), 2)
    - line_total = round(sum(line_totals), 2)
    - unit_price = exact invoice unit_price for a single positive row,
                   or round(amount / quantity, 6) when merged/discounted.
    Non-fuel rows are preserved in place with ``is_fuel = False``.
    """
    parsed_entries: list[dict[str, Any]] = []
    seen_grades_by_type: dict[str, list[str]] = {}
    last_resolved_fuel: dict[str, Any] | None = None

    for idx, raw in enumerate(rows or (), 1):
        source_key = str(raw.get("source_key") or raw.get("name") or raw.get("idx") or idx).strip()
        qty_raw = _to_float(raw.get("quantity", raw.get("qty")))
        price_raw = _to_float(raw.get("unit_price", raw.get("rate")))
        amt_raw = _to_float(raw.get("amount"))
        tax_amt_raw = _to_float(raw.get("tax_amount"))
        line_tot_raw = (
            _to_float(raw.get("line_total"))
            if raw.get("line_total") not in (None, "")
            else (amt_raw + tax_amt_raw)
        )
        is_discount = qty_raw <= 0.0 and price_raw <= 0.0 and (amt_raw < 0.0 or line_tot_raw < 0.0)

        fuel_line = normalize_fuel_line(
            item_name=raw.get("item_name") or raw.get("item"),
            spec_model=raw.get("spec_model") or raw.get("spec") or raw.get("description"),
            unit=raw.get("unit") or raw.get("uom"),
            quantity=qty_raw,
            unit_price=price_raw,
            amount=amt_raw,
            tax_amount=tax_amt_raw,
            line_total=line_tot_raw,
        )

        if fuel_line and is_discount and qty_raw == 0.0:
            # Zero-quantity discount lines typically omit unit/spec; do not flag unit mismatch.
            fuel_line["unit_mismatch"] = False

        if fuel_line and not fuel_line.get("fuel_grade") and is_discount:
            f_type = fuel_line.get("fuel_type") or ""
            inferred_grade = ""
            if last_resolved_fuel and last_resolved_fuel.get("fuel_type") == f_type:
                inferred_grade = last_resolved_fuel.get("fuel_grade") or ""
            elif len(set(seen_grades_by_type.get(f_type) or [])) == 1:
                inferred_grade = seen_grades_by_type[f_type][0]
            if inferred_grade:
                fuel_line["fuel_grade"] = inferred_grade
                fuel_line["item_name"] = _ITEM_NAMES.get(inferred_grade, inferred_grade)
                fuel_line["spec_model"] = inferred_grade.split(" ", 1)[0]

        if not fuel_line and is_discount and last_resolved_fuel:
            cleaned_cur = _clean_text(raw.get("item_name") or raw.get("item"))
            if cleaned_cur and cleaned_cur == last_resolved_fuel.get("original_item_name"):
                inferred_grade = last_resolved_fuel.get("fuel_grade") or ""
                if inferred_grade:
                    fuel_line = {
                        "is_fuel": True,
                        "unit_mismatch": False,
                        "fuel_type": last_resolved_fuel.get("fuel_type") or "",
                        "fuel_grade": inferred_grade,
                        "item_name": _ITEM_NAMES.get(inferred_grade, inferred_grade),
                        "spec_model": inferred_grade.split(" ", 1)[0],
                        "uom": "升",
                        "quantity": 0.0,
                        "unit_price": 0.0,
                        "amount": amt_raw,
                        "tax_amount": tax_amt_raw,
                        "line_total": line_tot_raw,
                        "original_item_name": cleaned_cur,
                    }

        entry = {
            "source_key": source_key,
            "raw": raw,
            "fuel_line": fuel_line,
            "is_discount": is_discount,
        }
        parsed_entries.append(entry)

        if fuel_line and fuel_line.get("fuel_grade") and not is_discount:
            f_type = fuel_line.get("fuel_type") or ""
            seen_grades_by_type.setdefault(f_type, []).append(fuel_line["fuel_grade"])
            last_resolved_fuel = fuel_line

    output: list[dict[str, Any]] = []
    fuel_groups: dict[tuple[str, str], dict[str, Any]] = {}

    for entry in parsed_entries:
        fuel_line = entry["fuel_line"]
        if not fuel_line:
            output.append({"is_fuel": False, "source_key": entry["source_key"], "raw": entry["raw"]})
            continue

        grade = (fuel_line.get("fuel_grade") or "").strip()
        group_key = (
            (fuel_line.get("fuel_type") or "", grade)
            if grade
            else ("__UNRESOLVED__", entry["source_key"])
        )
        if group_key not in fuel_groups:
            group_rec = {
                "is_fuel": True,
                "group_key": group_key,
                "members": [],
            }
            fuel_groups[group_key] = group_rec
            output.append(group_rec)
        fuel_groups[group_key]["members"].append(entry)

    final_output: list[dict[str, Any]] = []
    for item in output:
        if not item.get("is_fuel"):
            final_output.append(item)
            continue

        members = item["members"]
        primary = next((m for m in members if not m["is_discount"]), members[0])
        base_fl = dict(primary["fuel_line"])

        total_qty = round(sum(m["fuel_line"]["quantity"] for m in members), 4)
        total_amt = round(sum(m["fuel_line"]["amount"] for m in members), 2)
        total_tax = round(sum(m["fuel_line"]["tax_amount"] for m in members), 2)
        total_line = round(sum(m["fuel_line"]["line_total"] for m in members), 2)

        if len(members) == 1 and base_fl.get("unit_price", 0.0) > 0:
            effective_price = round(float(base_fl["unit_price"]), 6)
        elif total_qty > 0:
            effective_price = round(total_amt / total_qty, 6)
        else:
            effective_price = 0.0

        rate_candidates = [
            parse_tax_rate_percent(m["raw"].get("tax_rate_text"), m["raw"].get("tax_rate"))
            for m in members
            if not m["is_discount"]
        ]
        if not rate_candidates:
            rate_candidates = [
                parse_tax_rate_percent(m["raw"].get("tax_rate_text"), m["raw"].get("tax_rate"))
                for m in members
            ]
        explicit_rates = {r for r in rate_candidates if r is not None}
        if len(explicit_rates) == 1:
            tax_rate = next(iter(explicit_rates))
        elif total_amt > 0 and total_tax > 0:
            tax_rate = round(total_tax / total_amt * 100.0, 2)
        else:
            tax_rate = 0.0

        base_fl.update({
            "unit_mismatch": any(m["fuel_line"].get("unit_mismatch") for m in members),
            "quantity": total_qty,
            "unit_price": effective_price,
            "amount": total_amt,
            "tax_amount": total_tax,
            "line_total": total_line,
            "tax_rate": tax_rate,
        })

        final_output.append({
            "is_fuel": True,
            "source_key": "+".join(m["source_key"] for m in members),
            "source_keys": [m["source_key"] for m in members],
            "source_count": len(members),
            "has_discount": any(m["is_discount"] for m in members),
            "raw": primary["raw"],
            "fuel_line": base_fl,
        })

    return final_output


def _allocate_weighted_cents(
    target_cents: int,
    weights: list[float],
    caps_cents: list[int],
) -> list[int]:
    """Allocate integer cents proportionally by weights within per-item capacities."""
    n = len(weights)
    if n == 0 or target_cents <= 0:
        return [0] * n

    max_cap = sum(max(0, c) for c in caps_cents)
    effective_target = min(target_cents, max_cap)
    if effective_target <= 0:
        return [0] * n

    safe_weights = [max(0.0, float(w)) if caps_cents[i] > 0 else 0.0 for i, w in enumerate(weights)]
    weight_sum = sum(safe_weights)
    if weight_sum <= 0:
        safe_weights = [float(max(0, c)) for c in caps_cents]
        weight_sum = sum(safe_weights)
    if weight_sum <= 0:
        return [0] * n

    allocs = []
    for i in range(n):
        cap_i = max(0, caps_cents[i])
        share = int((effective_target * safe_weights[i]) // weight_sum)
        allocs.append(min(cap_i, max(0, share)))

    leftover = effective_target - sum(allocs)
    if leftover > 0:
        order = sorted(range(n), key=lambda i: (-safe_weights[i], -caps_cents[i], i))
        idx_cursor = 0
        # Guard against zero-capacity loops while assigning rounding remainder to largest items
        while leftover > 0 and idx_cursor < len(order) * (leftover + 1):
            i = order[idx_cursor % n]
            if allocs[i] < caps_cents[i]:
                allocs[i] += 1
                leftover -= 1
            idx_cursor += 1
            if idx_cursor % n == 0 and all(allocs[k] >= caps_cents[k] for k in range(n)):
                break

    return allocs


def strip_tax_category_prefix(text: Any) -> str:
    """Return display-friendly item name without leading *分类* prefix."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    stripped = re.sub(r"\*[^*]{1,32}\*", " ", raw)
    return re.sub(r"\s+", " ", stripped).strip()


def consolidate_tax_invoice_items(
    rows: list[Mapping[str, Any]],
    invoice_payable_total: float | None = None,
) -> list[dict[str, Any]]:
    """Consolidate both fuel rows and non-fuel discount rows on a positive tax invoice.

    Matching priority for each negative non-fuel discount row:
    1. Same normalized item name + same tax rate (preferring nearest preceding positive row)
    2. Single active positive row (or unique positive row with the same tax rate)
    3. Pro-rata deduction by line_total across remaining same-tax-rate positive rows

    If a discounted line settles to net <= 0.00 (100% offset), it is kept as a free-gift
    row (``is_free_item = True``) with original positive quantity and zero amounts so
    zero-cost stock receipt & invoice matching stay aligned.
    """
    entries = consolidate_fuel_invoice_items(rows)
    is_red_invoice = invoice_payable_total is not None and _to_float(invoice_payable_total) < -1e-9

    normalized_out: list[dict[str, Any]] = []
    pos_nodes: list[dict[str, Any]] = []
    discount_nodes: list[dict[str, Any]] = []

    for idx, entry in enumerate(entries):
        if entry.get("is_fuel"):
            normalized_out.append(entry)
            continue

        raw = entry.get("raw") or {}
        source_key = str(entry.get("source_key") or idx + 1).strip()
        qty = _to_float(raw.get("quantity", raw.get("qty")))
        unit_price = _to_float(raw.get("unit_price", raw.get("rate")))
        amt = round(_to_float(raw.get("amount")), 2)
        tax_amt = round(_to_float(raw.get("tax_amount")), 2)
        line_tot = (
            round(_to_float(raw.get("line_total")), 2)
            if raw.get("line_total") not in (None, "")
            else round(amt + tax_amt, 2)
        )
        explicit_tax_rate = parse_tax_rate_percent(raw.get("tax_rate_text"), raw.get("tax_rate"))
        if explicit_tax_rate is not None:
            tax_rate = round(explicit_tax_rate, 2)
        elif abs(amt) > 0 and abs(tax_amt) > 0:
            tax_rate = round(abs(tax_amt) / abs(amt) * 100.0, 2)
        else:
            tax_rate = 0.0

        norm_name = _clean_text(raw.get("item_name") or raw.get("item"))
        is_discount_row = (not is_red_invoice) and (amt < -1e-9 or line_tot < -1e-9)

        node = {
            "order_idx": idx,
            "source_key": source_key,
            "source_keys": [source_key],
            "raw": raw,
            "norm_name": norm_name,
            "display_name": strip_tax_category_prefix(raw.get("item_name") or raw.get("item")),
            "qty": qty if qty > 0 else 1.0,
            "orig_qty": qty,
            "orig_unit_price": unit_price,
            "orig_amount": amt,
            "orig_tax": tax_amt,
            "orig_total": line_tot,
            "amount": amt,
            "tax_amount": tax_amt,
            "line_total": line_tot,
            "tax_rate": tax_rate,
            "has_explicit_tax_rate": explicit_tax_rate is not None or abs(tax_amt) > 0,
            "is_discount_row": is_discount_row,
            "has_discount": False,
            "is_prorated": False,
            "discount_amount": 0.0,
            "discount_tax": 0.0,
            "discount_total": 0.0,
            "unabsorbed": False,
        }
        normalized_out.append(node)
        if is_discount_row:
            discount_nodes.append(node)
        elif amt > 1e-9 or line_tot > 1e-9 or (qty > 0 and amt >= 0):
            pos_nodes.append(node)

    if not discount_nodes or not pos_nodes or is_red_invoice:
        return [
            e if e.get("is_fuel") else _format_non_fuel_entry(e)
            for e in normalized_out
        ]

    def _same_tax(p: dict[str, Any], d: dict[str, Any]) -> bool:
        return (not d["has_explicit_tax_rate"]) or abs(p["tax_rate"] - d["tax_rate"]) < 0.05

    def _deduct_from_node(p: dict[str, Any], take_amt_cents: int, take_tax_cents: int, *, prorated: bool) -> tuple[int, int]:
        cap_amt_cents = max(0, int(round(p["amount"] * 100)))
        cap_tax_cents = max(0, int(round(p["tax_amount"] * 100)))
        applied_amt_cents = min(cap_amt_cents, max(0, take_amt_cents))
        applied_tax_cents = min(cap_tax_cents, max(0, take_tax_cents))
        if applied_amt_cents == 0 and applied_tax_cents == 0:
            return 0, 0
        p["amount"] = round((cap_amt_cents - applied_amt_cents) / 100.0, 2)
        p["tax_amount"] = round((cap_tax_cents - applied_tax_cents) / 100.0, 2)
        p["line_total"] = round(p["amount"] + p["tax_amount"], 2)
        p["has_discount"] = True
        if prorated:
            p["is_prorated"] = True
        applied_tot_cents = applied_amt_cents + applied_tax_cents
        p["discount_amount"] = round(p["discount_amount"] + applied_amt_cents / 100.0, 2)
        p["discount_tax"] = round(p["discount_tax"] + applied_tax_cents / 100.0, 2)
        p["discount_total"] = round(p["discount_total"] + applied_tot_cents / 100.0, 2)
        return applied_amt_cents, applied_tax_cents

    for d in discount_nodes:
        rem_amt_cents = max(0, int(round(abs(d["orig_amount"]) * 100)))
        rem_tax_cents = max(0, int(round(abs(d["orig_tax"]) * 100)))
        rem_tot_cents = rem_amt_cents + rem_tax_cents

        def _active_pool() -> list[dict[str, Any]]:
            return [p for p in pos_nodes if int(round(p["amount"] * 100)) + int(round(p["tax_amount"] * 100)) > 0]

        def _apply_pool_absorption(pool: list[dict[str, Any]], *, prorate_flag: bool) -> None:
            nonlocal rem_amt_cents, rem_tax_cents, rem_tot_cents
            if not pool or (rem_amt_cents <= 0 and rem_tax_cents <= 0):
                return
            weights = [p["line_total"] for p in pool]
            amt_caps = [max(0, int(round(p["amount"] * 100))) for p in pool]
            tax_caps = [max(0, int(round(p["tax_amount"] * 100))) for p in pool]
            amt_alloc = _allocate_weighted_cents(rem_amt_cents, weights, amt_caps)
            tax_alloc = _allocate_weighted_cents(rem_tax_cents, weights, tax_caps)
            for p_item, a_c, t_c in zip(pool, amt_alloc, tax_alloc):
                if a_c <= 0 and t_c <= 0:
                    continue
                used_a, used_t = _deduct_from_node(p_item, a_c, t_c, prorated=prorate_flag)
                if used_a > 0 or used_t > 0:
                    p_item["source_keys"].append(d["source_key"])
                rem_amt_cents -= used_a
                rem_tax_cents -= used_t
            rem_tot_cents = rem_amt_cents + rem_tax_cents

        # Tier 1: Same normalized item name + same tax rate (nearest preceding single match first)
        active = _active_pool()
        name_tax_matches = [p for p in active if d["norm_name"] and p["norm_name"] == d["norm_name"] and _same_tax(p, d)]
        if name_tax_matches:
            single_preceding = [
                p for p in name_tax_matches
                if p["order_idx"] < d["order_idx"]
                and int(round(p["amount"] * 100)) >= rem_amt_cents
                and int(round(p["tax_amount"] * 100)) >= rem_tax_cents
            ]
            exact_full = [
                p for p in single_preceding
                if abs((int(round(p["amount"] * 100)) + int(round(p["tax_amount"] * 100))) - rem_tot_cents) <= 1
            ]
            chosen_single = (
                max(exact_full, key=lambda x: x["order_idx"])
                if exact_full
                else (
                    max(single_preceding, key=lambda x: x["order_idx"])
                    if single_preceding
                    else next(
                        (
                            p for p in name_tax_matches
                            if int(round(p["amount"] * 100)) >= rem_amt_cents
                            and int(round(p["tax_amount"] * 100)) >= rem_tax_cents
                        ),
                        None,
                    )
                )
            )
            if chosen_single is not None:
                used_a, used_t = _deduct_from_node(chosen_single, rem_amt_cents, rem_tax_cents, prorated=False)
                chosen_single["source_keys"].append(d["source_key"])
                rem_amt_cents -= used_a
                rem_tax_cents -= used_t
                rem_tot_cents = rem_amt_cents + rem_tax_cents
            else:
                ordered_matches = sorted(
                    name_tax_matches,
                    key=lambda p: (0 if p["order_idx"] < d["order_idx"] else 1, -p["order_idx"] if p["order_idx"] < d["order_idx"] else p["order_idx"]),
                )
                for p_item in ordered_matches:
                    if rem_amt_cents <= 0 and rem_tax_cents <= 0:
                        break
                    used_a, used_t = _deduct_from_node(p_item, rem_amt_cents, rem_tax_cents, prorated=False)
                    if used_a > 0 or used_t > 0:
                        p_item["source_keys"].append(d["source_key"])
                    rem_amt_cents -= used_a
                    rem_tax_cents -= used_t
                rem_tot_cents = rem_amt_cents + rem_tax_cents

        # Tier 2: Single active positive row (or unique same-tax-rate row)
        if rem_amt_cents > 0 or rem_tax_cents > 0:
            active = _active_pool()
            tax_pool = [p for p in active if _same_tax(p, d)]
            single_target = active[0] if len(active) == 1 else (tax_pool[0] if len(tax_pool) == 1 else None)
            if single_target is not None:
                used_a, used_t = _deduct_from_node(single_target, rem_amt_cents, rem_tax_cents, prorated=False)
                if used_a > 0 or used_t > 0:
                    single_target["source_keys"].append(d["source_key"])
                rem_amt_cents -= used_a
                rem_tax_cents -= used_t
                rem_tot_cents = rem_amt_cents + rem_tax_cents

        # Tier 3: Cross-item pro-rata deduction within the same tax rate (fallback to all remaining active rows)
        if rem_amt_cents > 0 or rem_tax_cents > 0:
            active = _active_pool()
            tax_pool = [p for p in active if _same_tax(p, d)]
            _apply_pool_absorption(tax_pool or active, prorate_flag=True)

        if rem_amt_cents > 0 or rem_tax_cents > 0:
            d["unabsorbed"] = True
            d["amount"] = round(-rem_amt_cents / 100.0, 2)
            d["tax_amount"] = round(-rem_tax_cents / 100.0, 2)
            d["line_total"] = round(d["amount"] + d["tax_amount"], 2)

    final_rows: list[dict[str, Any]] = []
    for entry in normalized_out:
        if entry.get("is_fuel"):
            final_rows.append(entry)
            continue
        if entry.get("is_discount_row"):
            if entry.get("unabsorbed"):
                final_rows.append(_format_non_fuel_entry(entry))
            continue
        final_rows.append(_format_non_fuel_entry(entry))
    return final_rows


def _format_non_fuel_entry(node: dict[str, Any]) -> dict[str, Any]:
    """Convert internal accumulator node into clean consolidated non-fuel tax entry."""
    has_discount = bool(node.get("has_discount"))
    is_prorated = bool(node.get("is_prorated"))
    qty = node.get("qty") or 1.0
    amt = round(float(node.get("amount") or 0.0), 2)
    tax_amt = round(float(node.get("tax_amount") or 0.0), 2)
    line_tot = round(amt + tax_amt, 2)
    is_free = has_discount and not node.get("is_discount_row") and abs(amt) < 0.01 and abs(tax_amt) < 0.01 and abs(line_tot) < 0.01

    if is_free:
        amt = 0.0
        tax_amt = 0.0
        line_tot = 0.0
        unit_price = 0.0
        tax_rate = 0.0
        remark_hint = "随单赠品（全额折让）"
    else:
        if has_discount and qty > 0:
            unit_price = round(amt / qty, 9)
        elif node.get("orig_unit_price", 0.0) > 0:
            unit_price = round(float(node["orig_unit_price"]), 9)
        elif qty > 0 and amt > 0:
            unit_price = round(amt / qty, 9)
        else:
            unit_price = 0.0
        tax_rate = float(node.get("tax_rate") or 0.0)
        if has_discount:
            disc_tot = round(float(node.get("discount_total") or 0.0), 2)
            remark_hint = f"已按同税率分摊优惠 ¥{disc_tot:,.2f}" if is_prorated else f"已抵扣优惠 ¥{disc_tot:,.2f}"
        else:
            remark_hint = ""

    return {
        "is_fuel": False,
        "source_key": "+".join(node.get("source_keys") or [node["source_key"]]),
        "source_keys": list(node.get("source_keys") or [node["source_key"]]),
        "raw": node["raw"],
        "display_name": node.get("display_name") or "",
        "norm_item_name": node.get("norm_name") or "",
        "quantity": qty,
        "unit_price": unit_price,
        "amount": amt,
        "tax_rate": tax_rate,
        "tax_amount": tax_amt,
        "line_total": line_tot,
        "is_free_item": is_free,
        "has_discount": has_discount,
        "is_prorated_discount": is_prorated,
        "discount_amount": round(float(node.get("discount_amount") or 0.0), 2),
        "discount_tax": round(float(node.get("discount_tax") or 0.0), 2),
        "discount_total": round(float(node.get("discount_total") or 0.0), 2),
        "remark_hint": remark_hint,
        "is_discount_unabsorbed": bool(node.get("unabsorbed")),
    }
