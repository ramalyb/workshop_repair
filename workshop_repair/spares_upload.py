"""Upload the Spares for Repair lists of many part numbers from one Excel or CSV file."""

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from workshop_repair.kits import kit_info

COLUMNS = ["Part No", "Spare", "Installed Qty", "Type"]
TYPES = ("Standard", "Occasional")
ROLES = {"Workshop Supervisor", "Item Manager", "Stock Manager", "System Manager"}
LIMIT = 5000


def allowed():
	if not ROLES & set(frappe.get_roles()):
		frappe.throw(_("Only a Workshop Supervisor or Item Manager can upload spares lists"), frappe.PermissionError)


@frappe.whitelist()
def template(current=0):
	"""Excel file with the columns, and the lists already entered when current is set, ready to edit."""
	allowed()
	from frappe.utils.xlsxutils import make_xlsx

	rows = [COLUMNS]
	if cint(current):
		for r in frappe.db.sql("""select s.parent, s.spare, s.qty, s.spare_type from `tabRepair Item Spare` s
			where s.parenttype = 'Item' and s.parentfield = 'wr_spares' order by s.parent, s.idx""", as_dict=True):
			rows.append([r.parent, r.spare, flt(r.qty), r.spare_type])
	frappe.response["filename"] = "Spares List.xlsx"
	frappe.response["filecontent"] = make_xlsx(rows, "Spares List", column_widths=[22, 22, 14, 14]).getvalue()
	frappe.response["type"] = "binary"



def read(file_url):
	file = frappe.get_doc("File", {"file_url": file_url})
	name = (file.file_name or file_url).lower()
	if name.endswith(".xlsx"):
		from frappe.utils.xlsxutils import read_xlsx_file_from_attached_file

		rows = read_xlsx_file_from_attached_file(file_url=file_url)
	elif name.endswith(".csv"):
		from frappe.utils.csvutils import read_csv_content

		rows = read_csv_content(file.get_content())
	else:
		frappe.throw(_("Upload an Excel (.xlsx) or CSV file"))
	rows = [[cstr(c).strip() if c is not None else "" for c in r] for r in rows or [] if any(cstr(c).strip() for c in r if c is not None)]
	if not rows:
		frappe.throw(_("The file is empty"))
	head = [h.lower() for h in rows[0]]
	where = {}
	for col in COLUMNS:
		if col.lower() not in head:
			if col == "Type":
				continue
			frappe.throw(_("Column {0} is missing. Use the template's columns: {1}").format(col, ", ".join(COLUMNS)))
		where[col] = head.index(col.lower())
	if len(rows) - 1 > LIMIT:
		frappe.throw(_("Upload at most {0} rows at a time").format(LIMIT))
	get = lambda r, col: r[where[col]] if col in where and where[col] < len(r) else ""
	return [{"row": i, "part": get(r, "Part No"), "spare": get(r, "Spare"), "qty": get(r, "Installed Qty"), "type": get(r, "Type")} for i, r in enumerate(rows[1:], 2)]


def plan(file_url, replace):
	"""Check every row and work out what changes. Nothing is saved."""
	allowed()
	lines, seen, parts = read(file_url), set(), {}
	exists = lambda code: code and frappe.db.exists("Item", code)
	for line in lines:
		part, spare, problems = line["part"], line["spare"], []
		text = cstr(line["qty"]).replace(",", "")
		try:
			qty = float(text) if text else 0
		except ValueError:
			qty = None
		if not exists(part):
			problems.append(_("Part No {0} not found").format(part or "-"))
		if not exists(spare):
			problems.append(_("Spare {0} not found").format(spare or "-"))
		if part and part == spare:
			problems.append(_("A part cannot be its own spare"))
		if qty is None:
			problems.append(_("Installed Qty must be a number"))
		elif qty <= 0:
			problems.append(_("Installed Qty must be more than 0"))
		kind = line["type"].title() if line["type"] else ""
		if kind and kind not in TYPES:
			problems.append(_("Type must be Standard or Occasional"))
		if (part, spare) in seen:
			problems.append(_("Same spare twice for this part"))
		seen.add((part, spare))
		note = ""
		qty = flt(qty, 6) if qty else 0
		if not problems and kit_info(spare)[0] and qty != 1:
			qty, note = 1, _("Kit, counted as 1")
		line.update({"qty": qty, "type": kind, "error": "; ".join(problems), "note": note})
		if not problems:
			parts.setdefault(part, []).append(line)
	changes = []
	for part, new in parts.items():
		old = {r.spare: r for r in frappe.get_doc("Item", part).get("wr_spares") or []}
		for line in new:
			was = old.get(line["spare"])
			line["type"] = line["type"] or (was.spare_type if was else "Standard")
			line["action"] = "Add" if not was else "Same" if flt(was.qty) == line["qty"] and was.spare_type == line["type"] else "Update"
			if was and line["action"] == "Update":
				line["was"] = f"{flt(was.qty):g} {_(was.spare_type)}"
		if replace:
			listed = {line["spare"] for line in new}
			changes += [{"row": "", "part": part, "spare": s, "qty": flt(r.qty), "type": r.spare_type, "action": "Remove", "error": "", "note": ""} for s, r in old.items() if s not in listed]
	out = lines + changes
	count = lambda a: sum(1 for x in out if x.get("action") == a and not x["error"])
	return {"lines": out, "errors": sum(1 for x in out if x["error"]), "parts": len(parts),
		"add": count("Add"), "update": count("Update"), "remove": count("Remove"), "same": count("Same")}


@frappe.whitelist(methods=["POST"])
def check(file_url, replace=0):
	return plan(file_url, cint(replace))


@frappe.whitelist(methods=["POST"])
def upload(file_url, replace=0):
	result = plan(file_url, cint(replace))
	if result["errors"]:
		frappe.throw(_("Correct the {0} rows with errors first. Nothing was saved.").format(result["errors"]))
	by_part = {}
	for line in result["lines"]:
		by_part.setdefault(line["part"], []).append(line)
	saved = 0
	for part, lines in by_part.items():
		if all(x["action"] == "Same" for x in lines):
			continue
		doc = frappe.get_doc("Item", part)
		rows = {r.spare: r for r in doc.get("wr_spares") or []}
		for line in lines:
			if line["action"] == "Remove":
				doc.remove(rows[line["spare"]])
			elif line["action"] == "Update":
				rows[line["spare"]].update({"qty": line["qty"], "spare_type": line["type"]})
			elif line["action"] == "Add":
				doc.append("wr_spares", {"spare": line["spare"], "qty": line["qty"], "spare_type": line["type"]})
		doc.flags.ignore_permissions = True
		doc.save()
		saved += 1
	return {**result, "saved": saved}
