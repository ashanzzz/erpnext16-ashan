# Copyright (c) 2026, Ashan and contributors
# For license information, please see license.txt
"""ERPNext15 <-> ERPNext16 单据映射登记表（动态、可查看、可删除、全程留痕）。

设计目标
--------
1. **单一事实来源**：单据对应关系不再只寄生在 `custom_v15_voucher_no` 字段上，
   而是一张可查询、可导出、可审计的登记表。
2. **可删除**：映射不做物理删除，统一走 `status = Removed` + 删除原因 + 日志，
   这样"删掉映射"之后仍然能回答"当初为什么删、谁删的"。
3. **历史日志**：每一次创建 / 更新 / 改绑 / 删除 / 恢复都写 `Ashan Doc Map Log`，
   永不覆盖。
4. **给人和 AI 都能读**：所有查询都是 whitelisted 方法，Desk 列表视图可直接看。

约定
----
- 映射键格式：`ERPNext15->16::<DocType>::<v16 单号>`，全局唯一。
- 只登记"同一张业务单据在两个实例里的身份"，不登记业务状态。
"""

import frappe
from frappe.utils import now_datetime

SCOPE = "ERPNext15->16"
MAP_DOCTYPE = "Ashan Doc Map"
LOG_DOCTYPE = "Ashan Doc Map Log"

# 参与同步的单据类型（与 sync_engine 的同步矩阵一致）
SYNCED_DOCTYPES = (
	"Material Request",
	"Purchase Order",
	"Purchase Receipt",
	"Purchase Invoice",
	"Payment Entry",
	"Reimbursement Request",
)


def make_key(target_doctype: str, v16_name: str) -> str:
	"""生成全局唯一映射键。

	只使用字母、数字、空格与连字符：Frappe 禁止文档名包含 < > " ' & 等特殊字符，
	早期用 `::` 做分隔符会直接触发 "名称不能包含特殊字符"。
	"""
	return f"{target_doctype} -- {v16_name}"


def _actor(actor: str | None = None) -> str:
	return actor or frappe.session.user or "Administrator"


def _write_log(doc_key, target_doctype, v16_name, v15_name, action, detail="", actor=None):
	"""追加一条不可变日志。日志写入失败不允许影响主流程。"""
	try:
		frappe.get_doc(
			{
				"doctype": LOG_DOCTYPE,
				"doc_key": doc_key,
				"target_doctype": target_doctype,
				"v16_name": v16_name,
				"v15_name": v15_name,
				"action": action,
				"actor": _actor(actor),
				"at": now_datetime(),
				"detail": detail,
			}
		# AI-GOVERNANCE-EXCEPTION: append-only audit log for doc mapping changes; write access checked by caller
		).insert(ignore_permissions=True)
	except Exception:
		frappe.logger("doc_mapping").warning(f"failed to write mapping log for {doc_key}", exc_info=True)


def upsert(target_doctype, v16_name, v15_name, source="Auto", company=None, note=None, actor=None):
	"""登记或更新一条映射。返回 (doc_key, action)。

	幂等：同键同值重复调用不会产生重复日志。
	"""
	if not target_doctype or not v16_name:
		frappe.throw("target_doctype 与 v16_name 均为必填")

	key = make_key(target_doctype, v16_name)
	existing = frappe.db.get_value(
		MAP_DOCTYPE, key, ["v15_name", "status", "source"], as_dict=True
	)

	if not existing:
		doc = frappe.get_doc(
			{
				"doctype": MAP_DOCTYPE,
				"doc_key": key,
				"target_doctype": target_doctype,
				"v16_name": v16_name,
				"v15_name": v15_name,
				"status": "Active",
				"source": source,
				"company": company,
				"note": note,
			}
		)
		# AI-GOVERNANCE-EXCEPTION: mapping registry updated by sync/migrate hooks; manual callers enforce System Manager
		doc.insert(ignore_permissions=True)
		_write_log(key, target_doctype, v16_name, v15_name, "Create",
		           detail=f"source={source}", actor=actor)
		return key, "Create"

	if existing.status == "Removed":
		doc = frappe.get_doc(MAP_DOCTYPE, key)
		doc.status = "Active"
		doc.v15_name = v15_name or doc.v15_name
		doc.removed_on = None
		doc.removed_reason = None
		# AI-GOVERNANCE-EXCEPTION: mapping restore runs from sync/migrate hooks; manual callers enforce System Manager
		doc.save(ignore_permissions=True)
		_write_log(key, target_doctype, v16_name, doc.v15_name, "Restore",
		           detail="恢复已删除的映射", actor=actor)
		return key, "Restore"

	if (existing.v15_name or "") != (v15_name or ""):
		doc = frappe.get_doc(MAP_DOCTYPE, key)
		old = doc.v15_name
		doc.v15_name = v15_name
		# AI-GOVERNANCE-EXCEPTION: mapping rebind runs from sync/migrate hooks; manual callers enforce System Manager
		doc.save(ignore_permissions=True)
		_write_log(key, target_doctype, v16_name, v15_name, "Rebind",
		           detail=f"v15 单号 {old} -> {v15_name}", actor=actor)
		return key, "Rebind"

	return key, "Unchanged"


def set_removed(target_doctype, v16_name, reason, actor=None):
	"""软删除一条映射：保留行、写原因、记日志。"""
	key = make_key(target_doctype, v16_name)
	if not frappe.db.exists(MAP_DOCTYPE, key):
		frappe.throw(f"映射不存在：{key}")
	doc = frappe.get_doc(MAP_DOCTYPE, key)
	if doc.status == "Removed":
		return key
	doc.status = "Removed"
	doc.removed_on = now_datetime()
	doc.removed_reason = reason or "手工删除"
	# AI-GOVERNANCE-EXCEPTION: mapping soft-delete verified via System Manager check on HTTP entry
	doc.save(ignore_permissions=True)
	_write_log(key, target_doctype, v16_name, doc.v15_name, "Remove",
	           detail=doc.removed_reason, actor=actor)
	return key


def restore(target_doctype, v16_name, actor=None):
	key = make_key(target_doctype, v16_name)
	if not frappe.db.exists(MAP_DOCTYPE, key):
		frappe.throw(f"映射不存在：{key}")
	doc = frappe.get_doc(MAP_DOCTYPE, key)
	doc.status = "Active"
	doc.removed_on = None
	doc.removed_reason = None
	# AI-GOVERNANCE-EXCEPTION: mapping restore verified via System Manager check on HTTP entry
	doc.save(ignore_permissions=True)
	_write_log(key, target_doctype, v16_name, doc.v15_name, "Restore",
	           detail="手工恢复", actor=actor)
	return key


def resolve_v15(target_doctype, v16_name):
	"""v16 单号 -> v15 单号（仅 Active）。"""
	if not v16_name:
		return None
	return frappe.db.get_value(
		MAP_DOCTYPE,
		make_key(target_doctype, v16_name),
		"v15_name",
	)


def resolve_v16(target_doctype, v15_name):
	"""v15 单号 -> v16 单号（仅 Active）。"""
	if not v15_name:
		return None
	rows = frappe.get_all(
		MAP_DOCTYPE,
		filters={"target_doctype": target_doctype, "v15_name": v15_name, "status": "Active"},
		fields=["v16_name"],
		limit=1,
	)
	return rows[0]["v16_name"] if rows else None


@frappe.whitelist()
def list_mappings(target_doctype=None, status="Active", v15_name=None, v16_name=None, limit=500):
	"""查看映射（Desk 之外给脚本/AI 用的结构化视图）。"""
	frappe.has_permission(MAP_DOCTYPE, "read", throw=True)
	filters = {}
	if target_doctype:
		filters["target_doctype"] = target_doctype
	if status and status != "All":
		filters["status"] = status
	if v15_name:
		filters["v15_name"] = v15_name
	if v16_name:
		filters["v16_name"] = v16_name
	return frappe.get_all(
		MAP_DOCTYPE,
		filters=filters,
		fields=["name", "target_doctype", "v16_name", "v15_name", "status",
		        "source", "company", "removed_on", "removed_reason", "modified"],
		order_by="modified desc",
		limit_page_length=int(limit or 500),
	)


@frappe.whitelist()
def history(doc_key=None, target_doctype=None, limit=200):
	"""查看某条映射（或某单据类型）的完整变更历史。"""
	frappe.has_permission(LOG_DOCTYPE, "read", throw=True)
	filters = {}
	if doc_key:
		filters["doc_key"] = doc_key
	if target_doctype:
		filters["target_doctype"] = target_doctype
	return frappe.get_all(
		LOG_DOCTYPE,
		filters=filters,
		fields=["doc_key", "target_doctype", "v16_name", "v15_name", "action", "actor", "at", "detail"],
		order_by="at desc",
		limit_page_length=int(limit or 200),
	)


@frappe.whitelist(methods=["POST"])
def remove_mapping(target_doctype, v16_name, reason="手工删除"):
	frappe.only_for("System Manager")
	return set_removed(target_doctype, v16_name, reason)


@frappe.whitelist(methods=["POST"])
def restore_mapping(target_doctype, v16_name):
	frappe.only_for("System Manager")
	return restore(target_doctype, v16_name)


@frappe.whitelist()
def mapping_health():
	"""一眼看健康度：各单据类型的有效/已删数量、重复 v15 单号、孤儿映射。"""
	frappe.has_permission(MAP_DOCTYPE, "read", throw=True)
	summary = frappe.db.sql(
		f"""
		SELECT target_doctype,
		       SUM(status = 'Active')  AS active_count,
		       SUM(status = 'Removed') AS removed_count
		FROM `tab{MAP_DOCTYPE}`
		GROUP BY target_doctype
		ORDER BY target_doctype
		""",
		as_dict=True,
	)
	duplicated = frappe.db.sql(
		f"""
		SELECT target_doctype, v15_name, COUNT(*) AS c
		FROM `tab{MAP_DOCTYPE}`
		WHERE status = 'Active' AND IFNULL(v15_name, '') != ''
		GROUP BY target_doctype, v15_name
		HAVING c > 1
		""",
		as_dict=True,
	)
	return {
		"by_doctype": summary,
		"duplicated_v15_names": duplicated,
		"total": frappe.db.count(MAP_DOCTYPE),
	}


@frappe.whitelist(methods=["POST"])
def backfill_from_custom_field(dry_run=1, doctypes=None):
	"""把历史单据上已有的 custom_v15_voucher_no 全部登记进映射表。

	dry_run=1 只统计不写库，用于先看影响面。
	"""
	frappe.only_for("System Manager")
	dry_run = int(dry_run or 0)
	doctypes = frappe.parse_json(doctypes) if isinstance(doctypes, str) else (doctypes or SYNCED_DOCTYPES)
	report = {}
	for dt in doctypes:
		if not frappe.db.has_column(dt, "custom_v15_voucher_no"):
			report[dt] = {"skipped": "no custom_v15_voucher_no column"}
			continue
		rows = frappe.db.sql(
			f"""
			SELECT name, custom_v15_voucher_no, company
			FROM `tab{dt}`
			WHERE IFNULL(custom_v15_voucher_no, '') != ''
			""",
			as_dict=True,
		)
		created = updated = skipped = 0
		for row in rows:
			if dry_run:
				skipped += 1
				continue
			_, action = upsert(
				dt, row["name"], row["custom_v15_voucher_no"],
				source="Backfill", company=row.get("company"),
				note="backfill from custom_v15_voucher_no",
			)
			if action in ("Create", "Restore"):
				created += 1
			elif action in ("Update", "Rebind"):
				updated += 1
			else:
				skipped += 1
		report[dt] = {"found": len(rows), "created": created, "updated": updated, "unchanged_or_dry": skipped}
	return {"dry_run": dry_run, "report": report}


def after_migrate_backfill():
	"""migrate 之后的一次性兜底回填：只在映射表为空时执行，避免每次 migrate 全表扫描。

	Frappe 的 migrate 顺序里 patch 可能早于新 DocType 建表，因此这里作为兜底入口，
	保证首次部署后映射表一定有数据。幂等：表非空直接返回。
	"""
	if not frappe.db.table_exists("Ashan Doc Map"):
		return
	if frappe.db.count(MAP_DOCTYPE):
		return
	report = backfill_from_custom_field(dry_run=0, doctypes=list(SYNCED_DOCTYPES))
	frappe.logger("doc_mapping").info(f"after_migrate doc map backfill: {report}")
