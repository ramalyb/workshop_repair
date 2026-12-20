"""Limits for measured values. A supervisor sets them once and they are kept per part number."""

import re
from decimal import Decimal, InvalidOperation

import frappe
from frappe import _
from frappe.utils import cstr

TOLERANCE = re.compile(r"^(-?[\d.]+) \(-([\d.]+)/\+([\d.]+)\)$")


def can_set_limits():
	from workshop_repair.reports import can_approve

	return bool({"Workshop Supervisor", "System Manager"} & set(frappe.get_roles())) or can_approve()


def decimal(value, label):
	try:
		out = Decimal(cstr(value).strip().replace(",", ""))
	except InvalidOperation:
		out = None
	if out is None or not out.is_finite() or abs(out) > 10**9:
		frappe.throw(_("{0}: the limit must be a number").format(label))
	return out


def plain(value):
	return format(value, "f")


def parts(row):
	"""Nominal, minus and plus for the entry boxes."""
	match = TOLERANCE.match(cstr(row.limit_text))
	if match:
		return {"nominal": match[1], "minus": match[2], "plus": match[3]}
	low, high = cstr(row.min_value).strip(), cstr(row.max_value).strip()
	if low and high:
		return {"nominal": low, "minus": "0", "plus": plain(decimal(high, row.label) - decimal(low, row.label))}
	return {"nominal": "", "minus": "", "plus": ""}


def work_out(row, entry):
	"""min_value, max_value and limit_text from what the supervisor typed."""
	get = lambda name: cstr(entry.get(name)).strip()[:30]
	if row.limit_label:
		return {"min_value": "", "max_value": plain(decimal(get("max_value"), row.label)) if get("max_value") else "", "limit_text": ""}
	if not any(get(n) for n in ("nominal", "minus", "plus")):
		return {"min_value": "", "max_value": "", "limit_text": ""}
	if not get("nominal") or not (get("minus") or get("plus")):
		frappe.throw(_("{0}: enter the size and the tolerance, like 15.62 with -0.0 and +0.03").format(row.label))
	nominal, minus, plus = decimal(get("nominal"), row.label), abs(decimal(get("minus") or "0", row.label)), abs(decimal(get("plus") or "0", row.label))
	return {"min_value": plain(nominal - minus), "max_value": plain(nominal + plus), "limit_text": f"{plain(nominal)} (-{plain(minus)}/+{plain(plus)})"}


def where(item_code, template, row):
	return {"item_code": item_code, "template": template, "section": cstr(row.section), "label": row.label}


def put(row, values):
	if any(cstr(row.get(f)) != cstr(values.get(f)) for f in ("min_value", "max_value", "limit_text")):
		row.update({f: cstr(values.get(f)) for f in ("min_value", "max_value", "limit_text")})
		row.update({"accepted_by": None, "accepted_on": None, "accept_reason": None})


def refresh(doc, item_code):
	"""Use the limits now kept for the part, so every piece in a batch gets them."""
	if not item_code:
		return
	for row in doc.results:
		if row.edit_limit:
			saved = frappe.db.get_value("Part Limit", where(item_code, doc.template, row), ["min_value", "max_value", "limit_text"], as_dict=True)
			if saved:
				put(row, saved)


def change(doc, row, entry, item_code):
	if not row.edit_limit:
		return
	if not can_set_limits():
		frappe.throw(_("Only a supervisor can change a limit"), frappe.PermissionError)
	values = work_out(row, entry)
	put(row, values)
	if not item_code:
		return
	name = frappe.db.get_value("Part Limit", where(item_code, doc.template, row))
	saved = frappe.get_doc("Part Limit", name) if name else frappe.new_doc("Part Limit")
	saved.update({**where(item_code, doc.template, row), **values, "unit": row.unit})
	saved.save(ignore_permissions=True)
