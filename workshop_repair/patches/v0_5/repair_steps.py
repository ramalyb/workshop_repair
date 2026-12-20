import frappe

from workshop_repair.install import create_report_templates, set_repair_steps


def execute():
	"""Workshop's own steps for valves and packings. Jobs already started keep their tasks."""
	create_report_templates()
	name = "Packing Final Report"
	if frappe.db.exists("Repair Report Template", name):
		doc = frappe.get_doc("Repair Report Template", name)
		for row in doc.get("items"):
			if row.section == "Results" and row.label in ("Gas passage leakage", "Coolant circuit leakage"):
				row.section = "Leakage"
			if row.label == "Gas passage leakage" and row.limit_text == "1 bar / 10 min" and not row.max_value:
				row.max_value = "1"
			if row.label == "Stack length" and not row.limit_text:
				row.limit_optional = 1
		doc.save(ignore_permissions=True)
	set_repair_steps(replace=True)
