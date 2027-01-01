"""Reusable Excel (.xlsx) template print renderer with 100% layout fidelity.

Parses column widths, row heights, merged cell ranges, border weights, fonts,
text rotation, alignments, shrink-to-fit flags, print orientation, and footers
directly from a real ``.xlsx`` template, then outputs scoped CSS classes and
HTML (without inline ``style=`` attributes) for browser preview and printing.
"""

from __future__ import annotations

import html
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles.colors import COLOR_INDEX
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import range_boundaries

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
_TEMPLATE_CACHE: dict[tuple[str, int], "ExcelPrintTemplate"] = {}
_TOKEN_RE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
_EXCEL_HDR_FTR_CODE_RE = re.compile(r'&"[^"]*"|&\d+')
_OFFICE_THEME_PALETTE = {
    0: "#FFFFFF",
    1: "#000000",
    2: "#E7E6E6",
    3: "#44546A",
    4: "#4472C4",
    5: "#ED7D31",
    6: "#A5A5A5",
    7: "#FFC000",
    8: "#5B9BD5",
    9: "#70AD47",
}
_BORDER_RANK = {
    "none": 0,
    "hair": 1,
    "dotted": 2,
    "dashed": 3,
    "dashDot": 3,
    "dashDotDot": 3,
    "thin": 4,
    "mediumDashed": 5,
    "medium": 6,
    "double": 7,
    "thick": 8,
}


def print_amount(amount: Decimal | float | int | str | None) -> Decimal:
    """Normalize the printed RMB value once, without changing ledger or tax calculations."""
    try:
        text = str(amount if amount not in (None, "") else 0).strip()
        if "," in text and not re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", text):
            raise ValueError("打印金额的千分位分组无效。")
        value = Decimal(text.replace(",", ""))
        if not value.is_finite() or value.adjusted() >= 16:
            raise ValueError("打印金额不是有效数值或超出大写金额范围。")
        value = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError("打印金额格式无效。") from exc
    if value.adjusted() >= 16:
        raise ValueError("打印金额超出大写金额范围。")
    return value if value else Decimal("0.00")


def amount_to_chinese_upper(amount: Decimal | float | int | str) -> str:
    """Render four-digit groups separately so integer zeros cannot consume fractional digits."""
    value = print_amount(amount)
    if not value:
        return "零元整"
    digits = "零壹贰叁肆伍陆柒捌玖"
    yuan, cents = divmod(int(abs(value) * 100), 100)
    jiao, fen = divmod(cents, 10)
    groups = []
    while yuan:
        yuan, group = divmod(yuan, 10000)
        groups.append(group)
    parts = []
    skipped = False
    for index in reversed(range(len(groups))):
        group = groups[index]
        if not group:
            skipped = True
            continue
        if parts and (skipped or group < 1000):
            parts.append("零")
        skipped = False
        section = []
        for place in (3, 2, 1, 0):
            digit = group // 10 ** place % 10
            if digit:
                if section and section[-1] is None:
                    section[-1] = "零"
                section.append(digits[digit] + ("", "拾", "佰", "仟")[place])
            elif section and section[-1] is not None:
                section.append(None)
        parts.append("".join(word for word in section if word) + ("", "万", "亿", "万亿")[index])
    if parts:
        parts.append("元")
    if jiao:
        parts.append(digits[jiao] + "角")
    if fen:
        if not jiao and groups:
            parts.append("零")
        parts.append(digits[fen] + "分")
    if not cents:
        parts.append("整")
    return ("负" if value < 0 else "") + "".join(parts)


def _apply_tint(hex_color: str, tint: float | None) -> str:
    if not hex_color or not tint:
        return hex_color
    clean = hex_color.lstrip("#")
    if len(clean) != 6:
        return hex_color
    t = float(tint)
    vals = [int(clean[i : i + 2], 16) for i in (0, 2, 4)]
    out = []
    for c in vals:
        if t < 0:
            v = round(c * (1.0 + t))
        else:
            v = round(c * (1.0 - t) + 255.0 * t)
        out.append(max(0, min(255, v)))
    return f"#{out[0]:02X}{out[1]:02X}{out[2]:02X}"


def _resolve_color(color_obj: Any, default: str = "#000000") -> str:
    if not color_obj:
        return default
    c_type = getattr(color_obj, "type", None)
    rgb = getattr(color_obj, "rgb", None)
    tint = getattr(color_obj, "tint", None)
    if c_type == "rgb" and isinstance(rgb, str):
        clean = rgb.strip()
        if len(clean) == 8:
            if clean.upper() == "00000000":
                return default
            return _apply_tint(f"#{clean[2:]}", tint)
        if len(clean) == 6:
            return _apply_tint(f"#{clean}", tint)
    if c_type == "indexed":
        idx = getattr(color_obj, "indexed", None)
        if isinstance(idx, int) and 0 <= idx < len(COLOR_INDEX):
            hex_val = COLOR_INDEX[idx]
            if isinstance(hex_val, str) and len(hex_val) == 8 and hex_val.upper() != "00000000":
                return _apply_tint(f"#{hex_val[2:]}", tint)
    if c_type == "theme":
        t_idx = getattr(color_obj, "theme", None)
        base_hex = _OFFICE_THEME_PALETTE.get(t_idx)
        if base_hex:
            return _apply_tint(base_hex, tint)
    return default


def _resolve_fill(fill_obj: Any) -> str:
    if not fill_obj or getattr(fill_obj, "fill_type", None) != "solid":
        return ""
    fg = getattr(fill_obj, "fgColor", None) or getattr(fill_obj, "start_color", None)
    resolved = _resolve_color(fg, "")
    if resolved.upper() in ("", "#FFFFFF"):
        return ""
    return resolved


def _pick_strongest_side(sides: Any) -> Any:
    best_side = None
    best_rank = -1
    for side in sides:
        st_name = getattr(side, "style", None) or "none"
        rank = _BORDER_RANK.get(st_name, 4 if st_name != "none" else 0)
        if rank > best_rank:
            best_rank = rank
            best_side = side
    return best_side


def _border_rule(side_obj: Any) -> str:
    if not side_obj:
        return "none"
    b_val = getattr(side_obj, "style", None)
    if not b_val:
        return "none"
    color = _resolve_color(getattr(side_obj, "color", None), "#000000")
    if b_val in ("medium", "thick"):
        return f"2px solid {color}"
    if b_val == "double":
        return f"3px double {color}"
    if b_val in ("dotted", "hair"):
        return f"1px dotted {color}"
    if b_val in ("dashed", "mediumDashed", "dashDot", "dashDotDot"):
        return f"1px dashed {color}"
    return f"1px solid {color}"


def _font_family_css(name: str | None) -> str:
    raw = (name or "").strip()
    if not raw or "宋体" in raw or "simsun" in raw.lower() or "song" in raw.lower():
        return '"SimSun", "Songti SC", "Noto Serif CJK SC", "Source Han Serif SC", serif'
    safe = raw.replace('"', "")
    return f'"{safe}", "SimSun", serif'


def _strip_excel_footer_codes(raw_text: str | None) -> str:
    if not raw_text:
        return ""
    cleaned = _EXCEL_HDR_FTR_CODE_RE.sub("", raw_text)
    cleaned = cleaned.replace("&P", "{{页码}}").replace("&N", "{{总页数}}")
    cleaned = cleaned.replace("&D &T", "{{打印时间}}").replace("&D", "{{打印日期}}").replace("&T", "{{打印时间点}}")
    return cleaned.strip()


def _substitute_tokens(template_str: str, context: dict[str, Any], row_item: dict[str, Any] | None = None, detail_prefix: str = "明细") -> str:
    if not template_str:
        return ""

    def repl(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        if row_item is not None:
            for pfx in (f"{detail_prefix}.", "item.", "明细."):
                if key.startswith(pfx):
                    sub_key = key[len(pfx):].strip()
                    val = row_item.get(sub_key)
                    return "" if val is None else str(val)
        val = context.get(key)
        return "" if val is None else str(val)

    return _TOKEN_RE.sub(repl, template_str)


class ExcelPrintTemplate:
    """Compiled in-memory representation of an Excel print template."""

    def __init__(self, xlsx_path: Path):
        self.xlsx_path = xlsx_path
        wb = openpyxl.load_workbook(xlsx_path, data_only=True)
        ws = wb.active
        self.sheet_name = ws.title

        # Parse Print Area bounds (fallback to used sheet range)
        min_c, min_r, max_c, max_r = 1, 1, ws.max_column, ws.max_row
        if ws.print_area:
            area_str = str(ws.print_area).split(",")[0].strip()
            if "!" in area_str:
                area_str = area_str.split("!", 1)[1]
            try:
                min_c, min_r, max_c, max_r = range_boundaries(area_str.replace("$", ""))
            except Exception:
                pass
        self.min_col, self.min_row, self.max_col, self.max_row = min_c, min_r, max_c, max_r

        # Page setup & margins
        self.orientation = "landscape" if str(ws.page_setup.orientation or "").lower() == "landscape" else "portrait"
        self.paper_size = "A4"
        margin_left_in = float(ws.page_margins.left if ws.page_margins.left is not None else 0.3)
        margin_right_in = float(ws.page_margins.right if ws.page_margins.right is not None else 0.3)
        margin_top_in = float(ws.page_margins.top if ws.page_margins.top is not None else 0.3)
        margin_bottom_in = float(ws.page_margins.bottom if ws.page_margins.bottom is not None else 0.4)
        self.margin_top_mm = round(margin_top_in * 25.4, 1)
        self.margin_bottom_mm = round(margin_bottom_in * 25.4, 1)
        self.margin_left_mm = round(margin_left_in * 25.4, 1)
        self.margin_right_mm = round(margin_right_in * 25.4, 1)

        # Odd footer
        self.footer_left = _strip_excel_footer_codes(getattr(ws.oddFooter.left, "text", ""))
        self.footer_center = _strip_excel_footer_codes(getattr(ws.oddFooter.center, "text", ""))
        self.footer_right = _strip_excel_footer_codes(getattr(ws.oddFooter.right, "text", ""))

        # Expand OOXML column range dimensions (<col min=".." max=".." width="..">)
        col_dim_by_idx: dict[int, Any] = {}
        sorted_dims = sorted(
            ws.column_dimensions.values(),
            key=lambda d: -((getattr(d, "max", None) or getattr(d, "min", None) or 1) - (getattr(d, "min", None) or 1)),
        )
        for dim in sorted_dims:
            c_start = int(getattr(dim, "min", None) or 1)
            c_end = int(getattr(dim, "max", None) or c_start)
            if c_end < min_c or c_start > max_c:
                continue
            for c_idx in range(max(min_c, c_start), min(max_c, c_end) + 1):
                col_dim_by_idx[c_idx] = dim

        # Detect MDW (8px for 宋体 11pt CJK Normal style, 7px for Calibri)
        base_font = wb._fonts[0] if getattr(wb, "_fonts", None) else None
        base_font_name = str(getattr(base_font, "name", "") or "").lower()
        mdw = 8.0 if any(k in base_font_name for k in ("宋体", "simsun", "黑体", "simhei", "微软雅黑", "yahei", "等线", "dengxian")) else 7.5
        default_col_w = float(getattr(ws.sheet_format, "defaultColWidth", None) or 8.38)

        # Column widths -> exact OOXML pixel width & proportional percentages (100.0000%)
        col_pixels: list[tuple[int, float]] = []
        for c in range(min_c, max_c + 1):
            c_dim = col_dim_by_idx.get(c)
            if c_dim and getattr(c_dim, "hidden", False):
                continue
            w_chars = float(c_dim.width) if (c_dim and c_dim.width is not None) else default_col_w
            px = max(6.0, w_chars * mdw + 5.0) if w_chars >= 1.0 else max(4.0, w_chars * (mdw + 5.0))
            col_pixels.append((c, px))

        total_px = sum(px for _, px in col_pixels) or 1.0
        self.total_excel_px = total_px
        self.col_pcts: list[tuple[int, float]] = []
        accum_pct = 0.0
        for idx, (c, px) in enumerate(col_pixels):
            if idx == len(col_pixels) - 1:
                pct = round(max(0.5, 100.0 - accum_pct), 4)
            else:
                pct = round(px / total_px * 100.0, 4)
                accum_pct += pct
            self.col_pcts.append((c, pct))
        self.visible_cols = [c for c, _ in self.col_pcts]

        # Row heights (in pt, respecting defaultRowHeight and fitToPage aspect ratio)
        default_row_h = float(getattr(ws.sheet_format, "defaultRowHeight", None) or 18.0)
        raw_row_heights: dict[int, float] = {}
        for r in range(min_r, max_r + 1):
            r_dim = ws.row_dimensions.get(r)
            raw_row_heights[r] = float(r_dim.height) if (r_dim and r_dim.height is not None) else default_row_h

        page_w_pt = (297.0 if self.orientation == "landscape" else 210.0) * 72.0 / 25.4
        page_h_pt = (210.0 if self.orientation == "landscape" else 297.0) * 72.0 / 25.4
        printable_w_pt = max(200.0, page_w_pt - (margin_left_in + margin_right_in) * 72.0)
        printable_h_pt = max(180.0, page_h_pt - (margin_top_in + margin_bottom_in) * 72.0 - 26.0)
        natural_w_pt = total_px * 0.75
        fit_to_page = bool(getattr(ws.sheet_properties.pageSetUpPr, "fitToPage", False))
        fit_w = getattr(ws.page_setup, "fitToWidth", None)
        fit_h = getattr(ws.page_setup, "fitToHeight", None)

        row_scale = 1.0
        if (fit_to_page and fit_w in (None, 1)) or natural_w_pt > printable_w_pt:
            row_scale = min(1.0, printable_w_pt / max(1.0, natural_w_pt))
        total_raw_h_pt = sum(raw_row_heights.values()) or 1.0
        if (fit_to_page and fit_h == 1) or (total_raw_h_pt * row_scale > printable_h_pt):
            row_scale = min(row_scale, printable_h_pt / total_raw_h_pt)
        self.row_scale = round(max(0.68, min(1.0, row_scale)), 4)
        self.row_heights: dict[int, float] = {
            r: round(h * self.row_scale, 2) for r, h in raw_row_heights.items()
        }

        # Merge decomposition
        self.merge_origins: dict[tuple[int, int], tuple[int, int, int, int]] = {}
        self.merge_covered: set[tuple[int, int]] = set()
        for rng in ws.merged_cells.ranges:
            r1, c1, r2, c2 = rng.min_row, rng.min_col, rng.max_row, rng.max_col
            if r2 < min_r or r1 > max_r or c2 < min_c or c1 > max_c:
                continue
            cr1, cc1 = max(r1, min_r), max(c1, min_c)
            cr2, cc2 = min(r2, max_r), min(c2, max_c)
            vis_cols_in_box = [c for c in self.visible_cols if cc1 <= c <= cc2]
            if not vis_cols_in_box:
                continue
            self.merge_origins[(cr1, cc1)] = (cr2 - cr1 + 1, len(vis_cols_in_box), cr2, cc2)
            for rr in range(cr1, cr2 + 1):
                for cc in range(cc1, cc2 + 1):
                    if (rr, cc) != (cr1, cc1):
                        self.merge_covered.add((rr, cc))

        # Pre-extract cell descriptors and detect detail repeat band
        self.style_table: list[tuple[str, str]] = []
        self.style_index_map: dict[tuple[str, ...], str] = {}
        self.rows_meta: dict[int, list[dict[str, Any]]] = {}
        self.detail_template_row: int | None = None
        self.detail_block_end_row: int | None = None

        for r in range(min_r, max_r + 1):
            row_cells: list[dict[str, Any]] = []
            row_has_detail_token = False
            for c in self.visible_cols:
                if (r, c) in self.merge_covered:
                    continue
                span_r, span_c, max_cell_r, max_cell_c = self.merge_origins.get((r, c), (1, 1, r, c))
                cell = ws.cell(r, c)
                raw_val = "" if cell.value is None else str(cell.value)
                if "{{" in raw_val and ("明细." in raw_val or "item." in raw_val):
                    row_has_detail_token = True

                b_top = _border_rule(
                    _pick_strongest_side(
                        ws.cell(r, cc).border.top for cc in range(c, max_cell_c + 1) if ws.cell(r, cc).border
                    )
                )
                b_bottom = _border_rule(
                    _pick_strongest_side(
                        ws.cell(max_cell_r, cc).border.bottom for cc in range(c, max_cell_c + 1) if ws.cell(max_cell_r, cc).border
                    )
                )
                b_left = _border_rule(
                    _pick_strongest_side(
                        ws.cell(rr, c).border.left for rr in range(r, max_cell_r + 1) if ws.cell(rr, c).border
                    )
                )
                b_right = _border_rule(
                    _pick_strongest_side(
                        ws.cell(rr, max_cell_c).border.right for rr in range(r, max_cell_r + 1) if ws.cell(rr, max_cell_c).border
                    )
                )

                font = cell.font
                f_fam = _font_family_css(getattr(font, "name", None))
                f_size = float(getattr(font, "size", None) or 10.0)
                f_bold = "700" if getattr(font, "bold", False) else "400"
                f_color = _resolve_color(getattr(font, "color", None), "#000000")
                fill_hex = _resolve_fill(cell.fill)

                align = cell.alignment
                horiz = (getattr(align, "horizontal", None) or "").lower()
                vert = (getattr(align, "vertical", None) or "center").lower()
                text_rot = int(getattr(align, "text_rotation", 0) or 0)
                shrink = bool(getattr(align, "shrink_to_fit", False))
                wrap = bool(getattr(align, "wrap_text", False))

                is_vertical = text_rot == 255
                h_css = horiz if horiz in ("left", "center", "right") else "left"
                v_css = {"center": "middle", "top": "top", "bottom": "bottom"}.get(vert, "middle")

                css_sig = (
                    f_fam,
                    f"{f_size:g}pt",
                    f_bold,
                    f_color,
                    fill_hex,
                    b_top,
                    b_right,
                    b_bottom,
                    b_left,
                    h_css,
                    v_css,
                    "1" if is_vertical else "0",
                    "1" if wrap else "0",
                    "1" if (not wrap and not is_vertical and "   " in raw_val) else "0",
                )
                style_cls = self.style_index_map.get(css_sig)
                if not style_cls:
                    style_cls = f"xpt-s{len(self.style_table) + 1}"
                    self.style_index_map[css_sig] = style_cls
                    rules = [
                        f"font-family: {f_fam};",
                        f"font-size: {f_size:g}pt;",
                        f"font-weight: {f_bold};",
                        f"color: {f_color};",
                        f"text-align: {h_css};",
                        f"vertical-align: {v_css};",
                        f"border-top: {b_top};",
                        f"border-right: {b_right};",
                        f"border-bottom: {b_bottom};",
                        f"border-left: {b_left};",
                        "box-sizing: border-box;",
                        "overflow: hidden;",
                    ]
                    if fill_hex:
                        rules.append(f"background-color: {fill_hex};")
                    if is_vertical:
                        rules.append("writing-mode: vertical-lr; text-orientation: upright; letter-spacing: 2px; padding: 2px 0; white-space: nowrap;")
                    elif wrap:
                        rules.append("padding: 1px 3px; white-space: normal; word-break: break-word; line-height: 1.18;")
                    elif "   " in raw_val:
                        rules.append("padding: 0 2px; white-space: pre;")
                    else:
                        rules.append("padding: 0 2px; white-space: nowrap;")
                    if f_size >= 11:
                        rules.append("font-variant-numeric: tabular-nums;")
                    self.style_table.append((style_cls, " ".join(rules)))

                is_header_cell = bool(fill_hex or (getattr(font, "bold", False) and h_css == "center"))
                row_cells.append({
                    "r": r,
                    "c": c,
                    "span_r": span_r,
                    "span_c": span_c,
                    "max_r": max_cell_r,
                    "max_c": max_cell_c,
                    "raw": raw_val,
                    "style_cls": style_cls,
                    "is_header": is_header_cell,
                    "use_fit": bool(shrink and not wrap and not is_vertical),
                    "use_multi_fit": bool(shrink and wrap and not is_vertical),
                    "is_vertical": is_vertical,
                })

            self.rows_meta[r] = row_cells
            if row_has_detail_token and self.detail_template_row is None:
                self.detail_template_row = r

        # Detect contiguous blank rows matching detail template's span signature
        if self.detail_template_row is not None:
            tpl_sig = [(cell["c"], cell["span_c"]) for cell in self.rows_meta[self.detail_template_row]]
            end_r = self.detail_template_row
            for cand_r in range(self.detail_template_row + 1, max_r + 1):
                cand_cells = self.rows_meta.get(cand_r, [])
                cand_sig = [(cell["c"], cell["span_c"]) for cell in cand_cells]
                cand_non_empty = any((cell["raw"] or "").strip() for cell in cand_cells)
                if cand_sig == tpl_sig and not cand_non_empty:
                    end_r = cand_r
                else:
                    break
            self.detail_block_end_row = end_r

    @classmethod
    def load(cls, template_name_or_path: str | Path) -> "ExcelPrintTemplate":
        p = Path(template_name_or_path)
        if not p.is_file():
            fname = f"{template_name_or_path}.xlsx" if not str(template_name_or_path).endswith(".xlsx") else str(template_name_or_path)
            p = TEMPLATE_DIR / fname
        if not p.is_file():
            raise FileNotFoundError(f"Excel print template not found: {p}")
        resolved = str(p.resolve())
        mtime_ns = p.stat().st_mtime_ns
        cache_key = (resolved, mtime_ns)
        cached = _TEMPLATE_CACHE.get(cache_key)
        if cached is not None:
            return cached
        # Evict stale entries for same path
        for k in [k for k in _TEMPLATE_CACHE if k[0] == resolved]:
            _TEMPLATE_CACHE.pop(k, None)
        tpl = cls(p)
        _TEMPLATE_CACHE[cache_key] = tpl
        return tpl

    def _render_cell_html(
        self,
        cell: dict[str, Any],
        text_val: str,
        *,
        rowspan_override: int | None = None,
        style_cls_override: str | None = None,
    ) -> str:
        tag = "th" if cell["is_header"] else "td"
        rs = rowspan_override if rowspan_override is not None else cell["span_r"]
        cs = cell["span_c"]
        rs_attr = f' rowspan="{rs}"' if rs > 1 else ""
        cs_attr = f' colspan="{cs}"' if cs > 1 else ""
        s_cls = style_cls_override or cell["style_cls"]
        escaped = html.escape(text_val)

        if cell["use_fit"] and text_val:
            extra_cls = " ashan-fit-cell"
            if not cell["is_vertical"] and ("  " in text_val):
                extra_cls += " xpt-pre"
            inner = f'<span class="ashan-fit-txt">{escaped}</span>'
        elif cell["use_multi_fit"] and text_val:
            extra_cls = ""
            inner = f'<div class="ashan-fit-multiline">{escaped}</div>'
        else:
            extra_cls = " xpt-pre" if (not cell["is_vertical"] and "  " in text_val) else ""
            inner = escaped
        return f'<{tag} class="{s_cls}{extra_cls}"{rs_attr}{cs_attr}>{inner}</{tag}>'

    def render(
        self,
        context: dict[str, Any] | None = None,
        detail_rows: list[dict[str, Any]] | None = None,
        detail_prefix: str = "明细",
        scope_id: str = "reim",
        watermark_html: str = "",
        total_pages: int = 1,
    ) -> dict[str, Any]:
        ctx = dict(context or {})
        items = list(detail_rows or [])
        scope_cls = f"xpt-scope-{re.sub(r'[^a-zA-Z0-9_-]', '', scope_id) or 'sheet'}"

        # Compute expansion if item count exceeds template fixed detail rows
        tpl_start = self.detail_template_row
        tpl_end = self.detail_block_end_row
        extra_rows = 0
        slot_count = 0
        if tpl_start is not None and tpl_end is not None:
            slot_count = tpl_end - tpl_start + 1
            if len(items) > slot_count:
                extra_rows = len(items) - slot_count

        # Build scoped CSS (no inline style= attributes anywhere)
        css_parts = [
            f"@page {{ size: {self.paper_size} {self.orientation}; margin: {self.margin_top_mm}mm {self.margin_right_mm}mm {self.margin_bottom_mm}mm {self.margin_left_mm}mm; }}",
            f".{scope_cls} {{ position: relative; width: 100%; background: #ffffff; color: #000000; font-variant-emoji: text; }}",
            f".{scope_cls} table.xpt-grid {{ width: 100%; border-collapse: collapse; table-layout: fixed; margin: 0; border: none; }}",
            f".{scope_cls} .xpt-pre {{ white-space: pre !important; }}",
            f"@media print {{ .{scope_cls}.ashan-reim-voucher-sheet {{ border: none; padding: 0; margin: 0; max-width: none; width: 100%; }} }}",
        ]
        for c, pct in self.col_pcts:
            css_parts.append(f".{scope_cls} col.xpt-c{c} {{ width: {pct}%; }}")

        used_row_heights_emitted: set[str] = set()
        for r in range(self.min_row, self.max_row + 1):
            h_pt = self.row_heights.get(r, 18.0)
            rk = f"xpt-r{r}"
            if rk not in used_row_heights_emitted:
                used_row_heights_emitted.add(rk)
                css_parts.append(
                    f".{scope_cls} tr.{rk} {{ height: {h_pt:.2f}pt; }} "
                    f".{scope_cls} tr.{rk} > th:not([rowspan]), .{scope_cls} tr.{rk} > td:not([rowspan]) {{ height: {h_pt:.2f}pt; }}"
                )
        for cls_name, rule_str in self.style_table:
            css_parts.append(f".{scope_cls} .{cls_name} {{ {rule_str} }}")

        # Build HTML table rows
        col_group_html = "<colgroup>" + "".join(f'<col class="xpt-c{c}">' for c, _ in self.col_pcts) + "</colgroup>"
        tr_html_list: list[str] = []

        for r in range(self.min_row, self.max_row + 1):
            # Inside detail template block?
            if tpl_start is not None and tpl_end is not None and tpl_start <= r <= tpl_end:
                if r > tpl_start:
                    continue
                total_detail_rows = max(slot_count, len(items))
                tpl_row_cells = self.rows_meta[tpl_start]
                last_template_cells = self.rows_meta[tpl_end]
                for idx in range(total_detail_rows):
                    item_data = items[idx] if idx < len(items) else {}
                    is_first_data = idx == 0
                    is_last_data = idx == total_detail_rows - 1
                    style_src = last_template_cells if is_last_data else (tpl_row_cells if is_first_data else self.rows_meta[min(tpl_start + 1, tpl_end)])
                    row_cls = f"xpt-r{tpl_start}"
                    tds = []
                    for c_idx, cell in enumerate(tpl_row_cells):
                        txt = _substitute_tokens(cell["raw"], ctx, row_item=item_data, detail_prefix=detail_prefix) if item_data else ""
                        s_cls_ovr = style_src[c_idx]["style_cls"] if c_idx < len(style_src) else cell["style_cls"]
                        tds.append(self._render_cell_html(cell, txt, rowspan_override=1, style_cls_override=s_cls_ovr))
                    tr_html_list.append(f'<tr class="{row_cls}">{"".join(tds)}</tr>')
                continue

            row_cells = self.rows_meta.get(r, [])
            tds = []
            for cell in row_cells:
                rs_override = None
                if tpl_start is not None and tpl_end is not None and cell["span_r"] > 1 and cell["max_r"] == tpl_end and extra_rows > 0:
                    rs_override = cell["span_r"] + extra_rows
                txt = _substitute_tokens(cell["raw"], ctx, row_item=None, detail_prefix=detail_prefix)
                tds.append(self._render_cell_html(cell, txt, rowspan_override=rs_override))
            tr_html_list.append(f'<tr class="xpt-r{r}">{"".join(tds)}</tr>')

        table_html = f'<table class="xpt-grid">{col_group_html}<tbody>{"".join(tr_html_list)}</tbody></table>'

        # Render 3-column Excel page footer cleanly
        ctx_footer = dict(ctx)
        ctx_footer.setdefault("页码", "1")
        ctx_footer.setdefault("总页数", str(max(1, int(total_pages or 1))))
        f_left = _substitute_tokens(self.footer_left, ctx_footer)
        f_center = _substitute_tokens(self.footer_center, ctx_footer)
        f_right = _substitute_tokens(self.footer_right, ctx_footer)
        footer_html = (
            '<div class="ashan-voucher-footer-meta">'
            f'<span class="ashan-voucher-footer-left">{html.escape(f_left)}</span>'
            f'<span class="ashan-voucher-footer-center">{html.escape(f_center)}</span>'
            f'<span class="ashan-voucher-footer-right">{html.escape(f_right)}</span>'
            "</div>"
        )

        sheet_html = f'<div class="ashan-reim-voucher-sheet {scope_cls}">{watermark_html}{table_html}{footer_html}</div>'
        return {
            "html": sheet_html,
            "css": "\n".join(css_parts),
            "paper_size": self.paper_size,
            "orientation": self.orientation,
            "scope_class": scope_cls,
            "template_meta": {
                "template_name": self.xlsx_path.name,
                "sheet": self.sheet_name,
                "cols": len(self.visible_cols),
                "rows": (self.max_row - self.min_row + 1) + extra_rows,
                "detail_slots": slot_count,
                "actual_items": len(items),
            },
        }


def render_excel_print_template(
    template_name_or_path: str | Path,
    context: dict[str, Any] | None = None,
    detail_rows: list[dict[str, Any]] | None = None,
    detail_prefix: str = "明细",
    scope_id: str = "sheet",
    watermark_html: str = "",
    total_pages: int = 1,
) -> dict[str, Any]:
    """Load/cached-compile an .xlsx template and render bound print HTML + scoped CSS."""
    tpl = ExcelPrintTemplate.load(template_name_or_path)
    return tpl.render(
        context=context,
        detail_rows=detail_rows,
        detail_prefix=detail_prefix,
        scope_id=scope_id,
        watermark_html=watermark_html,
        total_pages=total_pages,
    )
