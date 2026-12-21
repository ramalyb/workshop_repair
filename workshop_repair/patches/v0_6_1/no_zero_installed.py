import frappe


def execute():
	"""Installed quantities cannot be zero. Old empty ones become 1, or what was quoted or used."""
	frappe.db.sql("update `tabRepair Item Spare` set qty = 1 where parenttype = 'Item' and ifnull(qty, 0) <= 0")
	frappe.db.sql("""update `tabRepair Job Spare` set installed_qty = greatest(1, ifnull(qty, 0), ifnull(used_qty, 0))
		where ifnull(installed_qty, 0) <= 0""")
