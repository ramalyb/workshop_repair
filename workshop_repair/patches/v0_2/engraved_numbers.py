import frappe

from workshop_repair.install import after_migrate, create_lists
from workshop_repair.workshop_repair.doctype.workshop_material.workshop_material import refresh_material


def execute():
	"""Version 0.1 kept the piece's number in serial_no. It is now the engraved job number."""
	after_migrate()  # fields added by later versions are used below
	if frappe.db.has_column("Workshop Material", "serial_no"):
		frappe.db.sql("""update `tabWorkshop Material` set engraved_job_no=serial_no, engraving_history=serial_no
			where ifnull(engraved_job_no,'')='' and ifnull(serial_no,'')!=''""")
	if frappe.db.get_single_value("Workshop Repair Settings", "project_prefix") is None or not frappe.db.sql(
		"select 1 from tabSingles where doctype='Workshop Repair Settings' and field='project_prefix'"
	):
		frappe.db.set_single_value("Workshop Repair Settings", "project_prefix", "ASP")
	create_lists()
	for name in frappe.get_all("Workshop Material", pluck="name"):
		refresh_material(name)
