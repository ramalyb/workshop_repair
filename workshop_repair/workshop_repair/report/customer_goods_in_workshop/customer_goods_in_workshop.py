import frappe
from frappe import _
from frappe.utils import date_diff, today


def execute(filters=None):
	conditions = {"receiving": ["is", "set"], "status": ["not in", ["Delivered", "Cancelled"]]}
	for field in ("customer", "project", "repair_type", "stage", "compressor_make"):
		if (filters or {}).get(field):
			conditions[field] = filters[field]
	jobs = frappe.get_list("Repair Job", filters=conditions, order_by="received_on asc, name asc", limit_page_length=0, fields=[
		"name", "previous_job_no", "customer", "project", "repair_type", "item_code", "hoerbiger_material_no", "valve_type", "stage", "compressor_make",
		"compressor_model", "compressor_tag_no", "received_on", "status", "goods_warehouse"])
	for job in jobs:
		job.days = date_diff(today(), job.received_on)
	link = lambda field, label, options, width=110: {"fieldname": field, "label": label, "fieldtype": "Link", "options": options, "width": width}
	data = lambda field, label, width=110: {"fieldname": field, "label": label, "fieldtype": "Data", "width": width}
	return [
		link("name", _("Material Job No"), "Repair Job", 120), data("previous_job_no", _("Previous Job No"), 120), link("customer", _("Customer"), "Customer", 150),
		link("project", _("Project"), "Project"), link("repair_type", _("Type of Material"), "Repair Type"), link("item_code", _("Part No"), "Item"),
		data("hoerbiger_material_no", _("Hoerbiger Material No"), 140), data("valve_type", _("Type"), 80), data("stage", _("Compressor Stage"), 70), data("compressor_make", _("Compressor Make"), 130),
		data("compressor_model", _("Compressor Model"), 130), data("compressor_tag_no", _("Compressor Tag No"), 130),
		{"fieldname": "received_on", "label": _("Received On"), "fieldtype": "Date", "width": 100}, {"fieldname": "days", "label": _("Days Here"), "fieldtype": "Int", "width": 80},
		data("status", _("Status"), 140), link("goods_warehouse", _("Warehouse"), "Warehouse", 140),
	], jobs
