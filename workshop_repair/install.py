import json

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

# Repair jobs show only on projects with the prefix from Workshop Repair Settings
SHOWN = "eval:!doc.__islocal && (doc.wr_job_no || (doc.name || '').toUpperCase().startsWith((frappe.boot.workshop_repair_prefix || '').toUpperCase()))"
ROLES = ("Workshop Technician", "Workshop Supervisor")


def job_field(insert_after, **kwargs):
	return {
		"fieldname": "wr_repair_job",
		"label": "Repair Job",
		"fieldtype": "Link",
		"options": "Repair Job",
		"insert_after": insert_after,
		"search_index": 1,
		**kwargs,
	}


def custom_fields():
	# From version 16 the Project form has tabs, so the repair jobs get their own
	tabs = bool(frappe.db.exists("DocField", {"parent": "Project", "fieldname": "tasks_tab"}))
	fields = {
		"Item": [
			{"fieldname": "wr_spares_section", "label": "Spares List", "fieldtype": "Section Break", "insert_after": "description", "collapsible": 1},
			{"fieldname": "wr_spares", "label": "Spares for Repair", "fieldtype": "Table", "options": "Repair Item Spare", "insert_after": "wr_spares_section",
				"description": "Kits and spares fitted in this part number, with the quantity installed in one piece. All are listed on every new repair job; Standard ones are quoted at the installed quantity."},
			{"fieldname": "wr_is_kit", "label": "Is a Repair Kit", "fieldtype": "Check", "insert_after": "wr_spares"},
			{"fieldname": "wr_kit_type", "label": "Kit Type", "fieldtype": "Select", "options": "Stocked Kit\nMade from Spares", "default": "Stocked Kit", "insert_after": "wr_is_kit", "depends_on": "wr_is_kit",
				"description": "Stocked Kit: bought and stocked as one item. Made from Spares: using it takes the spares inside from stock."},
			{"fieldname": "wr_kit_items", "label": "Spares in This Kit", "fieldtype": "Table", "options": "Repair Kit Item", "insert_after": "wr_kit_type", "depends_on": "wr_is_kit"},
		],
		"Project": [
			{"fieldname": "wr_section", "label": "Repair Jobs", "fieldtype": "Section Break", "insert_after": "wr_tab" if tabs else "sales_order", "collapsible": 0, "depends_on": SHOWN},
			{"fieldname": "wr_job_no", "label": "Job Number", "fieldtype": "Data", "insert_after": "wr_section", "no_copy": 1, "in_standard_filter": 1, "read_only": 1,
				"description": "Taken from the project ID when the first material is received. ASP-1234 gives 1234."},
			{"fieldname": "wr_jobs_html", "label": "Repair Jobs", "fieldtype": "HTML", "insert_after": "wr_job_no"},
		],
		"Task": [
			{**job_field("project"), "read_only": 1},
			{"fieldname": "wr_stage", "label": "Repair Stage", "fieldtype": "Select", "options": "\nInspection\nRepair\nTesting", "insert_after": "wr_repair_job", "depends_on": "wr_repair_job"},
			{"fieldname": "wr_sequence", "label": "Repair Sequence", "fieldtype": "Int", "insert_after": "wr_stage", "hidden": 1},
			{"fieldname": "wr_technician", "label": "Technician", "fieldtype": "Link", "options": "Employee", "ignore_user_permissions": 1, "insert_after": "wr_sequence", "depends_on": "wr_repair_job"},
			{"fieldname": "wr_started_at", "label": "Timer Started At", "fieldtype": "Datetime", "insert_after": "wr_technician", "read_only": 1, "no_copy": 1, "depends_on": "wr_started_at"},
			{"fieldname": "wr_report", "label": "Report to Complete", "fieldtype": "Link", "options": "Repair Report Template", "insert_after": "wr_started_at", "read_only": 1, "depends_on": "wr_report"},
			{"fieldname": "wr_report_section", "label": "Report Section", "fieldtype": "Data", "insert_after": "wr_report", "read_only": 1, "depends_on": "wr_report_section"},
			{"fieldname": "wr_skippable", "label": "Can Be Skipped", "fieldtype": "Check", "insert_after": "wr_report_section", "read_only": 1, "hidden": 1},
			{"fieldname": "wr_skip_reason", "label": "Reason for Skipping", "fieldtype": "Small Text", "insert_after": "wr_skippable", "read_only": 1, "no_copy": 1, "depends_on": "wr_skip_reason"},
			{"fieldname": "wr_on_receiving", "label": "Done by Receiving", "fieldtype": "Check", "insert_after": "wr_skip_reason", "read_only": 1, "hidden": 1},
		],
		"Quotation": [
			{"fieldname": "wr_project", "label": "Repair Project", "fieldtype": "Link", "options": "Project", "insert_after": "order_type", "read_only": 1},
			{"fieldname": "wr_is_extra", "label": "Extra Quotation for Occasional Spares", "fieldtype": "Check", "insert_after": "wr_project", "read_only": 1, "depends_on": "wr_is_extra", "no_copy": 1},
		],
		"Stock Entry": [
			{"fieldname": "wr_customer_goods", "label": "Customer Goods Movement", "fieldtype": "Check", "insert_after": "project", "read_only": 1, "no_copy": 1, "depends_on": "wr_customer_goods"},
			{"fieldname": "wr_delivery_note", "label": "For Delivery Note", "fieldtype": "Data", "insert_after": "wr_customer_goods", "read_only": 1, "no_copy": 1, "depends_on": "wr_delivery_note"},
		],
		"Stock Entry Detail": [job_field("project")],
		"Timesheet Detail": [job_field("task")],
	}
	if tabs:
		fields["Project"].insert(0, {"fieldname": "wr_tab", "label": "Repair Jobs", "fieldtype": "Tab Break", "insert_after": "tasks_html", "depends_on": SHOWN})
	for dt in ("Quotation Item", "Sales Order Item", "Delivery Note Item", "Sales Invoice Item", "Purchase Order Item", "Purchase Receipt Item", "Purchase Invoice Item"):
		fields[dt] = [job_field("item_name")]
	return fields


def after_install():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)
	after_migrate()
	create_defaults()


def after_migrate():
	create_custom_fields(custom_fields(), ignore_validate=True)
	set_goods_uom()


def set_goods_uom():
	"""Show the unit in use in the settings, so it can be changed there."""
	if not frappe.get_meta("Workshop Repair Settings").has_field("goods_uom"):
		return
	if frappe.db.get_single_value("Workshop Repair Settings", "goods_uom"):
		return
	from workshop_repair.goods import goods_uom

	try:
		frappe.db.set_single_value("Workshop Repair Settings", "goods_uom", goods_uom())
	except frappe.ValidationError:
		frappe.clear_messages()


def create_defaults():
	"""Starting values only. Everything here can be edited afterwards."""
	if not frappe.db.exists("Activity Type", "Repair"):
		frappe.get_doc({"doctype": "Activity Type", "activity_type": "Repair"}).insert(ignore_permissions=True)

	templates = {
		"Valve": [(t[0], t[1]) for t in repair_steps("Valve")],
		"Packing": [(t[0], t[1]) for t in repair_steps("Packing")],
		"Piston Rod": [("Clean", "Inspection"), ("Inspect and measure", "Inspection"), ("Grind", "Repair"), ("Polish", "Repair"), ("Final measurement", "Testing")],
	}
	for name, tasks in templates.items():
		if not frappe.db.exists("Repair Type", name):
			frappe.get_doc({
				"doctype": "Repair Type",
				"repair_type": name,
				"tasks": [{"task_name": t, "stage": s} for t, s in tasks],
			}).insert(ignore_permissions=True)

	create_lists()
	create_report_templates()
	set_repair_steps()
	settings = frappe.get_single("Workshop Repair Settings")
	if not settings.activity_type:
		settings.project_prefix = settings.project_prefix or "ASP"
		settings.activity_type = "Repair"
		settings.default_company = frappe.db.get_single_value("Global Defaults", "default_company")
		settings.price_list = frappe.db.get_single_value("Selling Settings", "selling_price_list")
		settings.flags.ignore_mandatory = True
		settings.save(ignore_permissions=True)
	set_goods_uom()


def repair_steps(repair_type):
	"""(task, repair stage, options) in working order."""
	valve, skip = repair_type == "Valve", {"skippable": 1}
	steps = [
		("Receiving", "Inspection", {"on_receiving": 1}),
		("Dismantling", "Inspection", {}),
		("De-Greasing", "Inspection", {}),
		("Sand Blasting", "Inspection", skip),
		("Crack Testing", "Inspection", skip),
		("Pre-Inspection", "Inspection", {"report": f"{repair_type} Inspection Report"}),
		("Xylan Coating", "Repair", skip),
		("Machining", "Repair", skip),
		("Final Assembly", "Repair", {}),
		# A packing's leakage is part of its final report
		("Leakage Testing", "Testing", {"report": "Valve Leak Test Report"} if valve else {"report": "Packing Final Report", "report_section": "Leakage"}),
		("Final Inspection", "Testing", {"report": f"{repair_type} Final Report"}),
		("Oil Dipping", "Testing", skip),
		("Packaging", "Testing", {}),
	]
	return [s for s in steps if valve or s[0] != "Xylan Coating"]


def set_repair_steps(replace=False):
	"""Put the steps on the repair types. Without replace, only types that still have exactly these steps get their report links."""
	for name in ("Valve", "Packing"):
		if not frappe.db.exists("Repair Type", name):
			continue
		doc, steps = frappe.get_doc("Repair Type", name), repair_steps(name)
		if not replace and [t.task_name for t in doc.tasks] != [s[0] for s in steps]:
			continue
		hours = {t.task_name: t.expected_hours for t in doc.tasks}
		doc.set("tasks", [])
		for task, stage, options in steps:
			if options.get("report") and not frappe.db.exists("Repair Report Template", options["report"]):
				options = {}
			doc.append("tasks", {"task_name": task, "stage": stage, "expected_hours": hours.get(task), **options})
		doc.save(ignore_permissions=True)


def create_report_templates():
	"""Starting forms only. An existing template is never overwritten."""
	with open(frappe.get_app_path("workshop_repair", "report_templates.json"), encoding="utf-8") as source:
		templates = json.load(source)
	for data in templates:
		if frappe.db.exists("Repair Report Template", data["template"]) or not frappe.db.exists("Repair Type", data["repair_type"]):
			continue
		doc = {k: v for k, v in data.items() if k not in ("template", "comments")}
		frappe.get_doc({"doctype": "Repair Report Template", "template_name": data["template"], "enabled": 1, "comments": [{"comment": c} for c in data["comments"]], **doc}).insert(ignore_permissions=True)


def create_lists():
	for i in range(1, 7):
		if not frappe.db.exists("Compressor Stage", f"{i:02d}"):
			frappe.get_doc({"doctype": "Compressor Stage", "stage": f"{i:02d}"}).insert(ignore_permissions=True)


def before_uninstall():
	for dt, fields in custom_fields().items():
		for df in fields:
			name = frappe.db.exists("Custom Field", {"dt": dt, "fieldname": df["fieldname"]})
			if name:
				frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)
