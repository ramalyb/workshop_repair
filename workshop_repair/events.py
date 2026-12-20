import base64
import io

import frappe
from frappe import _
from frappe.utils import cint, flt

from workshop_repair.workshop_repair.doctype.repair_job.repair_job import CLOSED_TASK, refresh_job


def jobs_in(doc):
	rows = doc.get("time_logs") if doc.doctype == "Timesheet" else doc.get("items")
	return {row.get("wr_repair_job") for row in rows or [] if row.get("wr_repair_job")}


def sync_jobs(doc, method=None, exclude=None):
	"""Keep the repair jobs' document links, cost and status in step with ERPNext documents."""
	if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch:
		return
	jobs = jobs_in(doc)
	before = doc.get_doc_before_save()
	if before:
		jobs |= jobs_in(before)
	for job in sorted(jobs):
		refresh_job(job, exclude=exclude)


def sync_jobs_after_delete(doc, method=None):
	sync_jobs(doc, exclude=doc.name)


def project_validate(doc, method=None):
	job_no = (doc.get("wr_job_no") or "").strip() or None
	doc.wr_job_no = job_no
	if job_no and frappe.db.exists("Project", {"wr_job_no": job_no, "name": ["!=", doc.name]}):
		frappe.throw(_("Job Number {0} is already used by another project").format(job_no))
	if not job_no or not frappe.db.exists("Repair Job", {"project": doc.name}):
		return
	before = doc.get_doc_before_save()
	if before and (before.get("wr_job_no") != job_no or before.customer != doc.customer):
		frappe.throw(_("The job number and customer cannot change after materials are added"))


def task_on_update(doc, method=None):
	if not doc.get("wr_repair_job") or frappe.flags.in_migrate:
		return
	if doc.status in CLOSED_TASK and doc.wr_started_at:
		from workshop_repair.technician import log_time

		log_time(doc)
	refresh_job(doc.wr_repair_job)


def sales_order_validate(doc, method=None):
	quotes = {row.get("prevdoc_docname") for row in doc.items if row.get("prevdoc_docname")}
	if quotes and frappe.db.exists("Quotation", {"name": ["in", list(quotes)], "wr_is_extra": 1}):
		frappe.throw(_("This is an extra quotation. Open the repair job and use Customer Approved, which updates the existing sales order."))
	projects = set()
	for job in sorted(jobs_in(doc)):
		other = frappe.db.sql("""select p.name from `tabSales Order Item` c join `tabSales Order` p on p.name=c.parent
			where c.wr_repair_job=%s and p.docstatus=1 and p.name!=%s limit 1""", (job, doc.name))
		if other:
			frappe.throw(_("Job {0} is already on {1}").format(job, other[0][0]))
		projects.add(frappe.db.get_value("Repair Job", job, "project"))
	if len(projects) == 1 and not doc.project:
		doc.project = projects.pop()


def sales_order_on_submit(doc, method=None):
	for job in sorted(jobs_in(doc)):
		refresh_job(job, customer_decision="Approved")


def sales_order_on_cancel(doc, method=None):
	for name in sorted(jobs_in(doc)):
		for row in frappe.get_all("Repair Job Spare", {"parent": name}, pluck="name"):
			frappe.db.set_value("Repair Job Spare", row, {"is_extra": 0, "approved": 0})
		refresh_job(name, customer_decision="Pending")


def one_job_once(doc, method=None):
	if cint(doc.get("is_return")):
		return
	seen = set()
	for row in doc.items:
		job = row.get("wr_repair_job")
		if not job:
			continue
		if job in seen:
			frappe.throw(_("Job {0} is on this document twice").format(job))
		seen.add(job)
		status, linked = frappe.db.get_value("Repair Job", job, ["status", "delivery_note" if doc.doctype == "Delivery Note" else "sales_invoice"])
		if linked and linked != doc.name:
			if doc.doctype == "Delivery Note":
				frappe.throw(_("Job {0} was already delivered with {1}").format(job, linked))
			frappe.msgprint(_("Job {0} is already on invoice {1}").format(job, linked), indicator="orange", alert=True)
		if doc.doctype == "Delivery Note":
			if doc.is_new():
				row.description = frappe.get_doc("Repair Job", job).customer_description(delivery=True)
			if status not in ("Ready", "Return Unrepaired", "Delivered"):
				frappe.throw(_("Job {0} is not ready to deliver. Its status is {1}.").format(job, _(status)))
			if doc.docstatus == 1 and frappe.db.sql("select 1 from `tabRepair Job Spare` s join tabItem i on i.name=s.spare where s.parent=%s and i.is_stock_item=1 and s.used_qty>s.issued_qty limit 1", job):
				frappe.msgprint(_("Job {0}: some used spares are not issued from stock yet").format(job), indicator="orange", title=_("Spares"))


def refresh_waiting_jobs():
	"""Stock can arrive without naming a job, so look again every hour."""
	for job in frappe.get_all("Repair Job", {"status": ["in", ["Waiting for Spares", "Repair", "Testing"]]}, pluck="name"):
		before = frappe.db.get_value("Repair Job", job, "status")
		doc = frappe.get_doc("Repair Job", job)
		if doc.get_status() != before:
			refresh_job(job)
			frappe.db.commit()


def project_dashboard(data):
	data.setdefault("transactions", []).insert(0, {"label": _("Workshop"), "items": ["Material Receiving", "Repair Job"]})
	return data


def boot(bootinfo):
	bootinfo.workshop_repair_prefix = frappe.db.get_single_value("Workshop Repair Settings", "project_prefix") or ""


def material_qr(value):
	import pyqrcode

	buffer = io.BytesIO()
	pyqrcode.create(str(value)).svg(buffer, scale=4, quiet_zone=1)
	return "data:image/svg+xml;base64," + base64.b64encode(buffer.getvalue()).decode()
