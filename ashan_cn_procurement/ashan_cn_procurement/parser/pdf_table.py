"""Read a Chinese e-invoice detail table from the geometry the PDF itself printed.

The table layout differs per issuer template (A4 vs A5, column order, label wording), so
nothing here is hard-coded: the header row is located by its column labels, each value row
is aligned to those columns, and the result is only accepted when it reconciles with the
invoice totals. Callers keep their own fallback for the unreconciled case.
"""

import re

from ashan_cn_procurement.parser.common import clean_decimal

HEADER_LABELS = (
	("item_name", ("项目名称", "货物或应税劳务、服务名称", "货物或应税劳务名称")),
	("spec_model", ("规格型号",)),
	("unit", ("单位",)),
	("quantity", ("数量",)),
	("unit_price", ("单价",)),
	("amount", ("金额",)),
	("tax_rate_text", ("税率/征收率", "税率", "征收率")),
	("tax_amount", ("税额",)),
)

ROW_TOLERANCE = 4.0
MAX_COLUMN_SHIFT = 140.0
# 数字在单元格里右对齐，真实值可能比表头标签偏左几十磅；放弃匹配的代价必须高于这段偏移
UNMATCHED_CHUNK_PENALTY = -150.0
ZERO_TAX_LABELS = ("不征税", "免税", "零税率", "***", "**", "*", "—", "-")
SUMMARY_PREFIXES = ("合计", "价税合计", "备注")


def squash(text):
	"""Collapse every kind of whitespace so PDF labels compare equal across templates."""
	return re.sub(r"\s+", "", text or "")


def find_header(chunks):
	"""Locate the detail header row and read the column anchors off the page itself.

	Returns ``(header_y, columns)`` with columns as an ordered list of ``(key, label_x)``,
	or ``(None, [])`` when the page carries no recognisable detail header.
	"""
	labels = {}
	for chunk in chunks:
		label = squash(chunk["text"])
		if not label:
			continue
		for key, aliases in HEADER_LABELS:
			if key in labels:
				continue
			if any(label == squash(alias) or label.startswith(squash(alias)) for alias in aliases):
				labels[key] = chunk
				break

	if len(labels) < 4 or "item_name" not in labels or "amount" not in labels:
		return None, []

	header_y = max(chunk["y"] for chunk in labels.values())
	columns = sorted(
		[(key, chunk["x"]) for key, chunk in labels.items() if abs(chunk["y"] - header_y) <= ROW_TOLERANCE],
		key=lambda item: item[1],
	)
	return header_y, columns


def align_row(row_chunks, columns, max_shift=MAX_COLUMN_SHIFT):
	"""Assign the chunks of one visual row to the header columns they sit under.

	A monotonic alignment (columns and chunks keep their order, either side may skip) scores
	each candidate by the horizontal distance to the label anchor and picks the best global
	fit; a plain nearest-neighbour match would put 单价 under 数量 instead.
	"""
	count_chunks, count_columns = len(row_chunks), len(columns)
	best = [[float("-inf")] * (count_columns + 1) for _ in range(count_chunks + 1)]
	back = [[None] * (count_columns + 1) for _ in range(count_chunks + 1)]
	best[0][0] = 0.0

	for i in range(count_chunks + 1):
		for j in range(count_columns + 1):
			score = best[i][j]
			if score == float("-inf"):
				continue
			if i < count_chunks and best[i + 1][j] < score + UNMATCHED_CHUNK_PENALTY:
				best[i + 1][j] = score + UNMATCHED_CHUNK_PENALTY
				back[i + 1][j] = (i, j, None)
			if j < count_columns and best[i][j + 1] < score:
				best[i][j + 1] = score
				back[i][j + 1] = (i, j, None)
			if i < count_chunks and j < count_columns:
				shift = abs(row_chunks[i]["x"] - columns[j][1])
				if shift <= max_shift and best[i + 1][j + 1] < score - shift:
					best[i + 1][j + 1] = score - shift
					back[i + 1][j + 1] = (i, j, columns[j][0])

	cells = {}
	i, j = count_chunks, count_columns
	while i or j:
		step = back[i][j]
		if step is None:
			break
		prev_i, prev_j, key = step
		if key and prev_i < count_chunks:
			cells.setdefault(key, []).insert(0, row_chunks[prev_i]["text"].strip())
		i, j = prev_i, prev_j
	return {key: "".join(values).strip() for key, values in cells.items()}


def rows_below(chunks, header_y):
	"""Group chunks into visual rows below the header, top-down, with a small y tolerance."""
	rows = []
	for chunk in sorted([c for c in chunks if c["y"] < header_y - ROW_TOLERANCE], key=lambda c: -c["y"]):
		if rows and abs(rows[-1]["y"] - chunk["y"]) <= ROW_TOLERANCE:
			rows[-1]["chunks"].append(chunk)
		else:
			rows.append({"y": chunk["y"], "chunks": [chunk]})
	for row in rows:
		row["chunks"].sort(key=lambda c: c["x"])
	return rows


def cell_number(text):
	value = squash(text).replace(",", "").replace("¥", "").replace("￥", "")
	if not re.fullmatch(r"-?\d+(?:\.\d+)?", value):
		return None
	return clean_decimal(value)


def cell_tax(cells):
	"""Read the tax cell: a number, or an explicit 不征税/免税 label which means zero tax.

	On 不征税 invoices the label is printed in the 税额 cell, but depending on the template
	it can sit closer to the 税率/征收率 anchor, so both cells are consulted.
	"""
	raw = cells.get("tax_amount", "")
	value = cell_number(raw)
	if value is not None:
		return value, ""
	for candidate in (raw, cells.get("tax_rate_text", "")):
		label = squash(candidate)
		if label and any(label.startswith(item) for item in ZERO_TAX_LABELS):
			return 0.0, label
	return None, ""


def extract_detail_rows(positioned_pages, amount_without_tax, tax_amount, grand_total):
	"""Return reconciling detail rows, or an empty list when the page cannot be trusted."""
	items = []

	for chunks in positioned_pages:
		header_y, columns = find_header(chunks)
		if not columns:
			continue

		rows = []
		for row in rows_below(chunks, header_y):
			text = squash("".join(chunk["text"] for chunk in row["chunks"]))
			if text.startswith(SUMMARY_PREFIXES) or "价税合计" in text:
				break
			rows.append(row)

		aligned = [align_row(row["chunks"], columns) for row in rows]

		def row_is_money(cells):
			line_tax, _label = cell_tax(cells)
			return cell_number(cells.get("amount", "")) is not None or line_tax is not None

		data_rows = [index for index, cells in enumerate(aligned) if row_is_money(cells)]
		if not data_rows:
			continue

		for position, index in enumerate(data_rows):
			cells = aligned[index]
			# 名称换行时，续行紧跟在数字行下面：整行没有金额/税额，整行文本都属于名称
			name_parts = [cells.get("item_name", "")]
			following = data_rows[position + 1] if position + 1 < len(data_rows) else len(aligned)
			for extra in range(index + 1, following):
				if row_is_money(aligned[extra]):
					continue
				continuation = "".join(chunk["text"].strip() for chunk in rows[extra]["chunks"])
				if continuation:
					name_parts.append(continuation)
			item_name = "".join(part for part in name_parts if part).strip()

			amount = cell_number(cells.get("amount", ""))
			line_tax, zero_tax_label = cell_tax(cells)
			if amount is None or line_tax is None:
				return []

			items.append({
				"line_type": "普通",
				"item_name": item_name or "发票项目明细（待核对）",
				"spec_model": cells.get("spec_model") or None,
				"unit": cells.get("unit") or None,
				"quantity": cell_number(cells.get("quantity", "")),
				"unit_price": cell_number(cells.get("unit_price", "")),
				"amount": amount,
				"tax_rate_text": cells.get("tax_rate_text") or zero_tax_label,
				"tax_amount": line_tax,
				"line_total": round(amount + line_tax, 2),
				"plate_number": None,
				"vehicle_type": None,
				"passage_start": None,
				"passage_end": None,
				"source_note": "PDF 版面逐行提取并通过金额自校验",
			})

	if not items:
		return []

	parsed_amount = round(sum(item["amount"] for item in items), 2)
	parsed_tax = round(sum(item["tax_amount"] for item in items), 2)
	parsed_total = round(sum(item["line_total"] for item in items), 2)
	if (
		abs(parsed_amount - amount_without_tax) > 0.05
		or abs(parsed_tax - tax_amount) > 0.05
		or abs(parsed_total - grand_total) > 0.05
	):
		return []

	return items


def find_drawer(positioned_pages):
	"""Read 开票人 from its own cell so the invoice number can never be mistaken for a name."""
	for chunks in positioned_pages:
		for chunk in chunks:
			if not squash(chunk["text"]).startswith("开票人"):
				continue
			same_line = [
				other for other in chunks
				if other is not chunk
				and abs(other["y"] - chunk["y"]) <= ROW_TOLERANCE
				and other["x"] > chunk["x"]
				and other["text"].strip()
			]
			if same_line:
				return sorted(same_line, key=lambda item: item["x"])[0]["text"].strip()
	return ""
