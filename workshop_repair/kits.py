"""Kits and stock needs of a repair job.

A kit is always used and charged as a whole. A stocked kit leaves stock as one item.
A kit made from spares leaves stock as the spares inside it.
"""

import math

import frappe
from frappe import _
from frappe.utils import cint, flt

MADE = "Made from Spares"


def kit_info(item):
	"""(kit type or None, [(spare, name, qty)])"""
	doc = frappe.get_cached_doc("Item", item)
	if not cint(doc.get("wr_is_kit")):
		return None, []
	return doc.get("wr_kit_type") or "Stocked Kit", [(d.spare, d.spare_name or d.spare, flt(d.qty)) for d in doc.get("wr_kit_items") or []]


def components(item):
	"""Stock items that one unit of this spare takes from the store."""
	kind, contents = kit_info(item)
	if kind != MADE:
		return {item: 1} if cint(frappe.get_cached_value("Item", item, "is_stock_item")) else {}
	out = {}
	for spare, _name, qty in contents:
		if cint(frappe.get_cached_value("Item", spare, "is_stock_item")):
			out[spare] = out.get(spare, 0) + qty
	return out


def validate_item(doc, method=None):
	for row in doc.get("wr_spares") or []:
		if flt(row.qty) <= 0:
			frappe.throw(_("Spares for Repair row {0}: the installed quantity of {1} cannot be zero").format(row.idx, row.spare_name or row.spare))
	if not cint(doc.get("wr_is_kit")):
		return
	contents = doc.get("wr_kit_items") or []
	if doc.get("wr_kit_type") == MADE and not contents:
		frappe.throw(_("List the spares inside kit {0}").format(doc.name))
	for row in contents:
		if row.spare == doc.name:
			frappe.throw(_("Kit {0} cannot contain itself").format(doc.name))
		if flt(row.qty) <= 0:
			frappe.throw(_("Kit row {0}: enter a quantity").format(row.idx))
		if cint(frappe.get_cached_value("Item", row.spare, "wr_is_kit")):
			frappe.throw(_("Kit row {0}: {1} is a kit. A kit can only contain spares.").format(row.idx, row.spare))
	if doc.get("wr_kit_type") != MADE and not cint(doc.is_stock_item):
		frappe.throw(_("A stocked kit must be a stock item. Choose {0} if you put it together yourself.").format(_(MADE)))


def movements(job, docstatus=(1,)):
	"""Issued and returned stock quantities for a job: ({item: issued}, {item: returned})"""
	rows = frappe.db.sql(
		"""select item_code,
		sum(case when ifnull(s_warehouse,'')!='' and ifnull(t_warehouse,'')='' then transfer_qty else 0 end),
		sum(case when ifnull(t_warehouse,'')!='' and ifnull(s_warehouse,'')='' then transfer_qty else 0 end)
		from `tabStock Entry Detail` where wr_repair_job=%s and docstatus in %s group by item_code""",
		(job, tuple(docstatus)),
	)
	return {r[0]: flt(r[1]) for r in rows}, {r[0]: flt(r[2]) for r in rows}


def allocate(job, docstatus=(1,)):
	"""Spread what was issued over the job's rows.

	Returns ({row index: issued units}, {stock item: issued but not covering a full row}).
	Loose parts returned from an opened kit are leftovers, so the kit still counts as issued.
	"""
	issued, returned = movements(job.name, docstatus)
	out = {}
	made = [(i, r, components(r.spare)) for i, r in enumerate(job.spares) if kit_info(r.spare)[0] == MADE]
	loose = [(i, r) for i, r in enumerate(job.spares) if kit_info(r.spare)[0] != MADE]
	for i, row, parts in made:
		if not parts:
			out[i] = max(flt(row.used_qty), flt(row.qty))
			continue
		limit = max(flt(row.used_qty), flt(row.qty))
		kits = min(limit, math.floor(min(issued.get(p, 0) / q for p, q in parts.items()) + 1e-6))
		back = min(kits, math.floor(min(returned.get(p, 0) / q for p, q in parts.items()) + 1e-6))
		for part, qty in parts.items():
			issued[part] = issued.get(part, 0) - kits * qty
			returned[part] = returned.get(part, 0) - back * qty
			returned[part] -= min(returned[part], (kits - back) * qty)
		out[i] = kits - back
	left = {item: qty - returned.get(item, 0) for item, qty in issued.items()}
	for i, row in loose:
		take = min(max(left.get(row.spare, 0), 0), max(flt(row.used_qty), flt(row.qty)))
		out[i] = take
		left[row.spare] = left.get(row.spare, 0) - take
	last = {row.spare: i for i, row in loose}
	for item, qty in list(left.items()):
		if qty > 0 and item in last:
			out[last[item]] += qty
			left[item] = 0
	return out, {item: qty for item, qty in left.items() if qty > 0}


def needs(job, used_only=False, docstatus=(1,), waiting=False):
	"""Stock items still to be issued for this job: {item: qty}

	waiting: only what the technician still has to fit, so a part already used never puts the job on hold.
	"""
	done, spare_stock = allocate(job, docstatus)
	out = {}
	for i, row in enumerate(job.spares):
		wanted = flt(row.used_qty) if used_only else max(flt(row.qty), flt(row.used_qty))
		for item, qty in components(row.spare).items():
			missing = (flt(row.qty) - max(flt(row.used_qty), done.get(i, 0)) if waiting else wanted - done.get(i, 0)) * qty
			if missing > 0:
				out[item] = out.get(item, 0) + missing
	for item, qty in spare_stock.items():
		if item in out:
			out[item] -= qty
	return {item: flt(qty, 6) for item, qty in out.items() if flt(qty, 6) > 0}


# ---- related parts and picking


def related_parts(item_code):
	"""Kits and spares linked to a part number."""
	if not item_code:
		return []
	out = []
	for row in frappe.get_cached_doc("Item", item_code).get("wr_spares") or []:
		kind, contents = kit_info(row.spare)
		out.append({"spare": row.spare, "name": row.spare_name or row.spare, "type": row.spare_type, "qty": flt(row.qty), "kit": kind,
			"contents": [{"spare": s, "name": n, "qty": q} for s, n, q in contents]})
	return out


def in_stock(spare, job=None, company=None):
	"""Complete units available, counting a home-made kit by its scarcest part."""
	from workshop_repair.workshop_repair.doctype.repair_job.repair_job import available_qty, stock_qty

	parts = components(spare)
	if not parts:
		return None
	units = min((available_qty(p, job, company) if job else stock_qty(p, company)) / q for p, q in parts.items())
	return math.floor(units + 1e-6) if kit_info(spare)[0] else flt(units)


@frappe.whitelist()
def material_parts(material):
	"""Related parts and the parts used at every visit, for the Workshop Material page."""
	doc = frappe.get_doc("Workshop Material", material)
	doc.check_permission("read")
	company = frappe.db.get_value("Repair Job", {"material": material}, "company") or frappe.db.get_single_value("Workshop Repair Settings", "default_company")
	parts = related_parts(doc.item_code)
	for part in parts:
		part["stock"] = in_stock(part["spare"], company=company)
	visits = []
	for job in frappe.get_list("Repair Job", {"material": material}, ["name", "status", "received_on"], order_by="creation desc"):
		rows = frappe.get_all("Repair Job Spare", {"parent": job.name, "used_qty": [">", 0]}, ["spare", "spare_name", "used_qty"], order_by="idx")
		visits.append({**job, "used": [f"{r.spare_name or r.spare} x {flt(r.used_qty):g}" for r in rows]})
	return {"parts": parts, "visits": visits}


def pick_mode(job):
	"""need: choose what to quote. used: record what was used. None: closed for picking."""
	if not job.sales_order and not job.quotation and job.status in ("Inspection", "Waiting for Customer"):
		return "need"
	if job.sales_order and job.status in ("Waiting for Customer", "Waiting for Spares", "Repair", "Testing", "Ready"):
		return "used"


def parts_for_picking(job):
	parts = related_parts(job.item_code)
	known = {p["spare"] for p in parts}
	for row in job.spares:
		if row.spare not in known:
			known.add(row.spare)
			kind, contents = kit_info(row.spare)
			parts.append({"spare": row.spare, "name": row.spare_name or row.spare, "type": row.spare_type, "qty": 1, "kit": kind,
				"contents": [{"spare": s, "name": n, "qty": q} for s, n, q in contents]})
	for part in parts:
		rows = [r for r in job.spares if r.spare == part["spare"]]
		part["quoted"] = sum(flt(r.qty) for r in rows)
		part["used"] = sum(flt(r.used_qty) for r in rows)
		part["issued"] = sum(flt(r.issued_qty) for r in rows)
		part["installed"] = max([flt(r.installed_qty) for r in rows] or [1 if part["kit"] else part["qty"]])
		part["stock"] = in_stock(part["spare"], job.name, job.company)
	return parts


@frappe.whitelist()
def get_parts(job):
	from workshop_repair.technician import open_job

	doc = open_job(job)
	return {"mode": pick_mode(doc), "parts": parts_for_picking(doc), "item_code": doc.item_code}


@frappe.whitelist(methods=["POST"])
def pick(job, parts):
	"""parts: [{spare, qty}]. Sets the needed quantity before quoting, or the used quantity afterwards."""
	from workshop_repair.technician import open_job

	doc = open_job(job)
	mode = pick_mode(doc)
	if not mode:
		frappe.throw(_("Parts cannot be picked now. The job's status is {0}.").format(_(doc.status)))
	allowed = {p["spare"]: p for p in parts_for_picking(doc)}
	for entry in frappe.parse_json(parts):
		spare, qty = entry.get("spare"), flt(entry.get("qty"))
		part = allowed.get(spare)
		if not part:
			frappe.throw(_("{0} is not linked to this part number").format(spare))
		if qty < 0 or qty > 9999:
			frappe.throw(_("Check the quantity of {0}").format(part["name"]))
		if part["kit"] and qty != int(qty):
			frappe.throw(_("{0} is a kit. Use the entire kit.").format(part["name"]))
		rows = [r for r in doc.spares if r.spare == spare]
		if mode == "need":
			for extra in rows[1:]:
				doc.remove(extra)
			if rows and (qty or flt(rows[0].installed_qty)):
				rows[0].qty = qty
			elif rows:
				doc.remove(rows[0])
			elif qty:
				doc.append("spares", {"spare": spare, "spare_type": part["type"], "qty": qty})
			continue
		if qty < part["issued"]:
			frappe.throw(_("{0}: {1} already issued from stock. Ask the store to receive the rest back.").format(part["name"], f"{part['issued']:g}"))
		if not rows and qty:
			# Used but never quoted: recorded at zero until a supervisor charges it
			rows = [doc.append("spares", {"spare": spare, "spare_type": part["type"], "qty": 0})]
		for row in rows[:-1]:
			row.used_qty = min(qty, max(flt(row.qty), flt(row.issued_qty)))
			qty -= row.used_qty
		if rows:
			rows[-1].used_qty = qty
	doc.save(ignore_permissions=True)
	return doc.name


@frappe.whitelist(methods=["POST"])
def charge_unquoted(job):
	"""Turn parts used without a quote into extras the customer must approve."""
	from workshop_repair.project import check_sales_permission

	doc = frappe.get_doc("Repair Job", job)
	check_sales_permission(doc)
	rows = [r for r in doc.spares if r.is_extra and not r.approved and not flt(r.qty) and flt(r.used_qty)]
	if not doc.sales_order or not rows:
		frappe.throw(_("There are no unquoted parts on this job"))
	for row in rows:
		row.qty = row.used_qty
	doc.save(ignore_permissions=True)
	return doc.status
