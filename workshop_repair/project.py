"""Actions behind the buttons on Project and Repair Job."""

import json

import frappe
from frappe import _
from frappe.model.naming import getseries
from frappe.utils import cint, flt, getdate, today

from workshop_repair.workshop_repair.doctype.repair_job.repair_job import (
	is_stock_item,
	issued_quantities,
	refresh_job,
	reserved_qty,
	stock_qty,
)


def ensure_job_no(project):
	job_no = frappe.db.get_value("Project", project, "wr_job_no", for_update=True)
	if job_no:
		return job_no
	prefix = frappe.db.get_single_value("Workshop Repair Settings", "job_prefix") or "JOB"
	while True:
		job_no = prefix + getseries(f"wr-{prefix}-", 2)
		if not frappe.db.exists("Project", {"wr_job_no": job_no}):
			break
	frappe.db.set_value("Project", project, "wr_job_no", job_no)
	return job_no


@frappe.whitelist()
def add_materials(project, repair_type, item_code=None, serials=None, untagged=0, due_date=None, technician=None):
	frappe.has_permission("Repair Job", "create", throw=True)
	project_doc = frappe.get_doc("Project", project)
	project_doc.check_permission("write")
	if not project_doc.customer:
		frappe.throw(_("Set the customer on the project first"))

	serials = [s.strip() for s in (serials or "").splitlines() if s.strip()]
	repeated = sorted({s for s in serials if serials.count(s) > 1})
	if repeated:
		frappe.throw(_("Entered twice: {0}").format(", ".join(repeated)))
	untagged = cint(untagged)
	if not serials and untagged < 1:
		frappe.throw(_("Enter the serial numbers, or how many have no serial"))
	if len(serials) + untagged > 100:
		frappe.throw(_("Add at most 100 materials at a time"))

	job_no = ensure_job_no(project)
	last = cint(frappe.db.sql("select max(job_index) from `tabRepair Job` where project=%s", project)[0][0])
	first_untagged = last + len(serials) + 1
	serials += [f"{job_no}-{first_untagged + i:02d}" for i in range(untagged)]

	names = []
	for serial in serials:
		key = {"serial_no": serial, "customer": project_doc.customer, "repair_type": repair_type}
		material = frappe.db.exists("Workshop Material", key)
		if not material:
			material = frappe.get_doc({"doctype": "Workshop Material", "item_code": item_code, **key}).insert().name
		elif item_code and frappe.db.get_value("Workshop Material", material, "item_code") != item_code:
			old = frappe.db.get_value("Workshop Material", material, "item_code")
			if old:
				frappe.throw(_("{0} is recorded with part no {1}, not {2}").format(serial, old, item_code))
			frappe.db.set_value("Workshop Material", material, "item_code", item_code)
			frappe.clear_document_cache("Workshop Material", material)
		names.append(frappe.get_doc({
			"doctype": "Repair Job", "project": project, "material": material,
			"due_date": due_date or None, "technician": technician or None,
		}).insert().name)
	return names


@frappe.whitelist()
def get_jobs(project):
	frappe.get_doc("Project", project).check_permission("read")
	# get_list applies user permissions; prices are hidden below for roles without access to them
	jobs = frappe.get_list(
		"Repair Job", filters={"project": project}, order_by="job_index", limit_page_length=0,
		fields=["name", "serial_no", "repair_type", "item_code", "status", "due_date", "technician_name", "unit_price", "order_price",
			"customer_decision", "quotation", "sales_order", "delivery_note", "sales_invoice", "profit"],
	)
	spares = {}
	for row in frappe.get_all("Repair Job Spare", {"parent": ["in", [j.name for j in jobs] or [""]]}, ["parent", "spare_name", "spare", "qty"], order_by="idx"):
		if flt(row.qty):
			spares.setdefault(row.parent, []).append(f"{row.spare_name or row.spare} x {flt(row.qty):g}")
	show_price = can_see_prices()
	for job in jobs:
		job.spares = spares.get(job.name, [])
		job.price = job.order_price if job.sales_order else job.unit_price
		if not show_price:
			job.price = job.unit_price = job.order_price = job.profit = None
	return {"jobs": jobs, "show_price": show_price, "currency": frappe.get_cached_value("Company", frappe.db.get_value("Project", project, "company"), "default_currency")}


def can_see_prices():
	return 1 in frappe.get_meta("Repair Job").get_permlevel_access("read")


# ---- sales documents


def project_jobs(project, statuses=None):
	frappe.has_permission("Repair Job", "read", throw=True)
	names = frappe.get_list("Repair Job", {"project": project, **({"status": ["in", statuses]} if statuses else {})}, pluck="name", order_by="job_index", limit_page_length=0)
	return [frappe.get_doc("Repair Job", n) for n in names]


def on_document(doctype, job):
	"""True when the job is already on a draft or submitted document of this type."""
	return bool(frappe.db.sql(
		f"""select 1 from `tab{doctype} Item` c join `tab{doctype}` p on p.name=c.parent
		where c.wr_repair_job=%s and p.docstatus=0 {"and p.is_return=0" if doctype in ("Delivery Note", "Sales Invoice") else ""} limit 1""", job))


def service_row(job, rate, conversion_rate, extras=None):
	item = frappe.get_cached_value("Repair Type", job.repair_type, "service_item")
	if not item:
		frappe.throw(_("Set the Service Item on Repair Type {0} first").format(frappe.utils.get_link_to_form("Repair Type", job.repair_type)))
	if is_stock_item(item):
		frappe.throw(_("Service Item {0} must not be a stock item").format(item))
	name, uom = frappe.get_cached_value("Item", item, ["item_name", "stock_uom"])
	rate = flt(rate) / (flt(conversion_rate) or 1)
	return {
		"item_code": item, "item_name": name, "uom": uom, "stock_uom": uom, "conversion_factor": 1, "qty": 1,
		"price_list_rate": rate, "rate": rate, "description": job.customer_description(extras), "wr_repair_job": job.name,
	}


def new_quotation(project, jobs, extra=False):
	frappe.has_permission("Quotation", "create", throw=True)
	doc = frappe.new_doc("Quotation")
	doc.update({
		"quotation_to": "Customer", "party_name": jobs[0].customer, "company": jobs[0].company, "order_type": "Maintenance",
		"wr_project": project, "wr_is_extra": cint(extra), "ignore_pricing_rule": 1,
	})
	doc.run_method("set_missing_values")
	unpriced = []
	for job in jobs:
		extras = job.pending_extras() if extra else None
		rate = sum(flt(d.amount) for d in extras) if extra else job.unit_price
		unpriced += [f"{job.name}: {d.spare_name or d.spare}" for d in extras or job.spares if flt(d.qty) and not flt(d.rate)]
		doc.append("items", service_row(job, rate, doc.conversion_rate, extras))
	doc.run_method("calculate_taxes_and_totals")
	if unpriced:
		frappe.msgprint([frappe.utils.escape_html(d) for d in unpriced], title=_("Quoted at zero: these spares have no selling price"), indicator="orange", as_list=True)
	return doc


@frappe.whitelist()
def make_quotation(source_name, target_doc=None):
	jobs = [j for j in project_jobs(source_name, ["Waiting for Customer"]) if not j.quotation and not j.sales_order]
	if not jobs:
		frappe.throw(_("No inspected jobs are waiting for a quotation"))
	return new_quotation(source_name, jobs)


@frappe.whitelist()
def make_extra_quotation(source_name, target_doc=None):
	job = frappe.get_doc("Repair Job", source_name)
	job.check_permission("read")
	if not job.sales_order or not job.pending_extras():
		frappe.throw(_("This job has no extra spares waiting for approval"))
	if job.extra_quotation and frappe.db.get_value("Quotation", job.extra_quotation, "docstatus") == 0:
		frappe.throw(_("Draft {0} already exists for these spares").format(job.extra_quotation))
	return new_quotation(job.project, [job], extra=True)


@frappe.whitelist()
def make_delivery_note(source_name, target_doc=None):
	from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note as from_order

	frappe.has_permission("Delivery Note", "create", throw=True)
	jobs = [j for j in project_jobs(source_name, ["Ready", "Return Unrepaired"]) if not on_document("Delivery Note", j.name)]
	if not jobs:
		frappe.throw(_("No jobs are ready to deliver"))
	doc = None
	for order in dict.fromkeys(j.sales_order for j in jobs if j.sales_order):
		doc = from_order(order, doc)
	return keep_jobs(doc, jobs, "Delivery Note", source_name)


@frappe.whitelist()
def make_sales_invoice(source_name, target_doc=None):
	from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice as from_delivery

	frappe.has_permission("Sales Invoice", "create", throw=True)
	jobs = [j for j in project_jobs(source_name, ["Delivered"]) if not j.sales_invoice and not on_document("Sales Invoice", j.name)]
	if not jobs:
		frappe.throw(_("No delivered jobs are waiting for an invoice"))
	doc = None
	for note in dict.fromkeys(j.delivery_note for j in jobs):
		doc = from_delivery(note, doc)
	return keep_jobs(doc, jobs, "Sales Invoice", source_name)


def keep_jobs(doc, jobs, doctype, project):
	"""Keep only the rows of these jobs, and add jobs that never had a sales order."""
	wanted = {j.name: j for j in jobs}
	if not doc:
		doc = frappe.new_doc(doctype)
		doc.update({"customer": jobs[0].customer, "company": jobs[0].company})
		doc.run_method("set_missing_values")
	doc.set("items", [row for row in doc.items if row.get("wr_repair_job") in wanted])
	present = {row.wr_repair_job for row in doc.items}
	for name, job in wanted.items():
		if name not in present and doctype == "Delivery Note" and not job.sales_order:
			doc.append("items", service_row(job, job.unrepaired_charge if job.customer_decision == "Declined" else job.unit_price, doc.conversion_rate))
	if not doc.items:
		frappe.throw(_("Nothing is left to add from the linked documents"))
	cost_center = frappe.db.get_single_value("Workshop Repair Settings", "cost_center")
	doc.project = project
	for idx, row in enumerate(doc.items, 1):
		row.idx = idx
		row.project = project
		if cost_center and frappe.get_cached_value("Cost Center", cost_center, "company") == doc.company:
			row.cost_center = cost_center
	doc.run_method("calculate_taxes_and_totals")
	return doc


# ---- spares


@frappe.whitelist()
def make_spares_issue(source_name, target_doc=None):
	"""Material Issue for spares marked as used but not yet taken from stock. Accepts a project or a repair job."""
	frappe.has_permission("Stock Entry", "create", throw=True)
	if frappe.db.exists("Repair Job", source_name):
		job = frappe.get_doc("Repair Job", source_name)
		job.check_permission("read")
		jobs, project = [job], job.project
	else:
		jobs, project = project_jobs(source_name), source_name
	settings = frappe.get_cached_doc("Workshop Repair Settings")
	if not settings.spares_warehouse:
		frappe.throw(_("Set the Spares Warehouse in Workshop Repair Settings first"))
	doc = frappe.new_doc("Stock Entry")
	doc.update({"stock_entry_type": "Material Issue", "purpose": "Material Issue", "company": frappe.db.get_value("Project", project, "company"),
		"project": project, "from_warehouse": settings.spares_warehouse})
	for job in jobs:
		taken = issued_quantities(job.name, docstatus=(0, 1))
		used = {}
		for row in job.spares:
			used[row.spare] = used.get(row.spare, 0) + flt(row.used_qty)
		for spare, qty in used.items():
			qty -= taken.get(spare, 0)
			if qty > 0 and is_stock_item(spare):
				name, uom = frappe.get_cached_value("Item", spare, ["item_name", "stock_uom"])
				doc.append("items", {"item_code": spare, "item_name": name, "s_warehouse": settings.spares_warehouse, "qty": qty, "transfer_qty": qty,
					"uom": uom, "stock_uom": uom, "conversion_factor": 1, "project": project, "cost_center": settings.cost_center, "wr_repair_job": job.name})
	if not doc.items:
		frappe.throw(_("All used spares are already issued from stock"))
	return doc


@frappe.whitelist()
def make_purchase_order(source_name, target_doc=None):
	"""Draft order for approved spares that are neither in stock nor already ordered for the job."""
	frappe.has_permission("Purchase Order", "create", throw=True)
	settings = frappe.get_cached_doc("Workshop Repair Settings")
	doc = frappe.new_doc("Purchase Order")
	doc.update({"company": frappe.db.get_value("Project", source_name, "company"), "project": source_name, "schedule_date": today()})
	free, reserved = {}, {}
	for job in project_jobs(source_name, ["Waiting for Spares", "Repair", "Testing"]):
		needed = {}
		for row in job.spares:
			needed[row.spare] = needed.get(row.spare, 0) + max(flt(row.qty), flt(row.used_qty)) - flt(row.issued_qty)
		for spare, qty in needed.items():
			if qty <= 0 or not is_stock_item(spare):
				continue
			if spare not in free:
				reserved[spare] = reserved_qty(spare)
				free[spare] = max(stock_qty(spare, doc.company) - sum(reserved[spare].values()), 0)
			qty -= reserved[spare].get(job.name, 0)
			qty -= flt(frappe.db.sql("select sum((qty-received_qty)*conversion_factor) from `tabPurchase Order Item` where docstatus<2 and item_code=%s and wr_repair_job=%s", (spare, job.name))[0][0])
			from_stock = max(min(free[spare], qty), 0)
			free[spare] -= from_stock
			qty -= from_stock
			if qty > 0:
				item = frappe.get_cached_doc("Item", spare)
				due = job.due_date if job.due_date and getdate(job.due_date) >= getdate() else today()
				doc.append("items", {"item_code": spare, "item_name": item.item_name, "description": item.description or item.item_name, "qty": qty,
					"uom": item.stock_uom, "stock_uom": item.stock_uom, "conversion_factor": 1, "schedule_date": due, "rate": item.last_purchase_rate,
					"warehouse": settings.spares_warehouse, "project": source_name, "wr_repair_job": job.name})
	if not doc.items:
		frappe.throw(_("Nothing to buy: all approved spares are in stock, issued or already ordered"))
	return doc


# ---- customer decision


def set_order_rate(job, base_rate):
	"""Change the job's price on its submitted sales order, through ERPNext's own Update Items."""
	from erpnext.controllers.accounts_controller import update_child_qty_rate

	order = frappe.get_doc("Sales Order", job.sales_order)
	order.check_permission("write")
	rows = []
	for row in order.items:
		rate = row.rate
		if row.wr_repair_job == job.name:
			rate = flt(base_rate) / (flt(order.conversion_rate) or 1)
		rows.append({"docname": row.name, "name": row.name, "idx": row.idx, "item_code": row.item_code, "qty": row.qty, "rate": rate, "uom": row.uom,
			"conversion_factor": row.conversion_factor, "description": row.description, "delivery_date": str(row.delivery_date or order.delivery_date or "")})
	update_child_qty_rate("Sales Order", json.dumps(rows), order.name)


def set_order_description(job):
	name = frappe.db.get_value("Sales Order Item", {"parent": job.sales_order, "wr_repair_job": job.name})
	frappe.db.set_value("Sales Order Item", name, "description", job.customer_description())


def check_sales_permission(job):
	job.check_permission("write")
	if not can_see_prices():
		frappe.throw(_("Only sales or a supervisor can record the customer's decision"), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def approve_extras(job):
	job = frappe.get_doc("Repair Job", job)
	check_sales_permission(job)
	extras = job.pending_extras()
	if not job.sales_order or not extras:
		frappe.throw(_("This job has no extra spares waiting for approval"))
	set_order_rate(job, flt(job.order_price) + sum(flt(d.amount) for d in extras))
	job.reload()
	for row in job.spares:
		if row.is_extra:
			row.approved = 1
	job.customer_decision = "Approved"
	job.save(ignore_permissions=True)
	set_order_description(job)
	return job.status


@frappe.whitelist(methods=["POST"])
def decline(job):
	"""The customer does not want the repair. The material goes back as it is."""
	job = frappe.get_doc("Repair Job", job)
	check_sales_permission(job)
	if job.status in ("Delivered", "Cancelled", "Return Unrepaired"):
		frappe.throw(_("Job {0} is already {1}").format(job.name, _(job.status)))
	if job.sales_order:
		set_order_rate(job, job.unrepaired_charge)
		job.reload()
	job.customer_decision = "Declined"
	job.save(ignore_permissions=True)
	if job.sales_order:
		set_order_description(job)
	return job.status


@frappe.whitelist(methods=["POST"])
def cancel_job(job):
	job = frappe.get_doc("Repair Job", job)
	job.check_permission("delete")
	if job.sales_order or job.delivery_note:
		frappe.throw(_("Cancel the linked sales documents first"))
	for task in job.get_tasks():
		if task.status not in ("Completed", "Cancelled"):
			doc = frappe.get_doc("Task", task.name)
			doc.status = "Cancelled"
			doc.save(ignore_permissions=True)
	refresh_job(job.name, status="Cancelled")


# ---- board


@frappe.whitelist()
def get_board(project=None):
	filters = {"status": ["not in", ["Delivered", "Cancelled"]]}
	if project:
		filters["project"] = project
	jobs = frappe.get_list("Repair Job", filters=filters, order_by="due_date asc, name asc", limit_page_length=0,
		fields=["name", "project", "customer", "serial_no", "repair_type", "status", "technician_name", "due_date", "extra_quotation", "quotation", "inspection_result"])
	return {"jobs": jobs, "today": today()}


@frappe.whitelist()
def get_tasks(job):
	doc = frappe.get_doc("Repair Job", job)
	doc.check_permission("read")
	tasks = doc.get_tasks()
	hours = dict(frappe.db.sql("select task, sum(hours) from `tabTimesheet Detail` where docstatus<2 and wr_repair_job=%s group by task", job))
	names = dict(frappe.get_all("Employee", {"name": ["in", [t.wr_technician for t in tasks if t.wr_technician] or [""]]}, ["name", "employee_name"], as_list=True))
	for t in tasks:
		t.hours, t.technician_name = flt(hours.get(t.name)), names.get(t.wr_technician)
	return tasks
