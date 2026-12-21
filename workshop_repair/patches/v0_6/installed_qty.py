import frappe
from frappe.utils import flt

from workshop_repair.kits import kit_info


def execute():
	"""Fill the installed quantity on spares of existing jobs from their part number's list."""
	rows = frappe.db.sql("""select s.name, s.spare, j.item_code from `tabRepair Job Spare` s join `tabRepair Job` j on j.name = s.parent
		where ifnull(s.installed_qty, 0) = 0 and ifnull(j.item_code, '') != ''""", as_dict=True)
	listed = {}
	for row in rows:
		if row.item_code not in listed:
			listed[row.item_code] = {r.spare: flt(r.qty) for r in frappe.get_all("Repair Item Spare", {"parent": row.item_code, "parenttype": "Item"}, ["spare", "qty"])}
		qty = 1 if kit_info(row.spare)[0] else listed[row.item_code].get(row.spare)
		if qty:
			frappe.db.set_value("Repair Job Spare", row.name, "installed_qty", qty, update_modified=False)
