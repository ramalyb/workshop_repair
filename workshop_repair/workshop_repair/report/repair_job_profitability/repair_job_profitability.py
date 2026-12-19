import frappe
from frappe import _
from frappe.utils import flt


def execute(filters=None):
	filters = frappe._dict(filters or {})
	conditions = {"status": ["!=", "Cancelled"]}
	for field in ("project", "customer", "repair_type", "status"):
		if filters.get(field):
			conditions[field] = filters[field]
	if filters.get("from_date"):
		conditions["creation"] = [">=", filters.from_date]
	jobs = frappe.get_list(
		"Repair Job", filters=conditions, order_by="project desc, job_index", limit_page_length=0,
		fields=["name", "project", "customer", "serial_no", "repair_type", "status", "order_price", "unit_price", "labour_cost", "spares_cost", "other_cost", "total_cost", "profit", "sales_invoice"],
	)
	for job in jobs:
		job.price = flt(job.order_price) or flt(job.unit_price)
		job.margin = job.profit / job.price * 100 if job.price else 0
	link = lambda field, label, options, width=120: {"fieldname": field, "label": label, "fieldtype": "Link", "options": options, "width": width}
	money = lambda field, label: {"fieldname": field, "label": label, "fieldtype": "Currency", "width": 110}
	columns = [
		link("name", _("Job"), "Repair Job", 110), link("project", _("Project"), "Project", 110), link("customer", _("Customer"), "Customer", 150),
		{"fieldname": "serial_no", "label": _("Serial / Tag No"), "fieldtype": "Data", "width": 110}, link("repair_type", _("Repair Type"), "Repair Type", 100),
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 140}, money("price", _("Price")), money("labour_cost", _("Labour")),
		money("spares_cost", _("Spares")), money("other_cost", _("Other")), money("total_cost", _("Total Cost")), money("profit", _("Profit")),
		{"fieldname": "margin", "label": _("Margin %"), "fieldtype": "Percent", "width": 90, "disable_total": 1}, link("sales_invoice", _("Invoice"), "Sales Invoice", 140),
	]
	return columns, jobs
