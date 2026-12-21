"""Server side of the My Jobs page. Prices are never sent to this page."""

import base64
import json

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_datetime, getdate, now_datetime, today

from workshop_repair import kits, reports
from workshop_repair.details import FIELDS
from workshop_repair.workshop_repair.doctype.repair_job.repair_job import CLOSED_TASK, refresh_job

ROLES = {"Workshop Technician", "Workshop Supervisor", "System Manager"}


def get_employee():
	return frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, ["name", "employee_name", "company"], as_dict=True)


def is_supervisor():
	return bool({"Workshop Supervisor", "System Manager"} & set(frappe.get_roles()))


def check_role():
	if not ROLES & set(frappe.get_roles()):
		frappe.throw(_("You need the Workshop Technician role"), frappe.PermissionError)


def open_job(name):
	"""The job, if this user may work on it."""
	check_role()
	job = frappe.get_doc("Repair Job", name)
	me = get_employee()
	mine = me and (job.technician == me.name or any(t.wr_technician == me.name for t in job.get_tasks()))
	if not mine and not is_supervisor():
		frappe.throw(_("Job {0} is not assigned to you").format(name), frappe.PermissionError)
	return job


def open_task(name):
	task = frappe.get_doc("Task", name)
	if not task.wr_repair_job:
		frappe.throw(_("This is not a repair task"))
	job = open_job(task.wr_repair_job)
	me = get_employee()
	if not me:
		frappe.throw(_("Your user is not linked to an active Employee. Ask HR to set User ID on your employee record."))
	if task.wr_technician and task.wr_technician != me.name and not is_supervisor():
		frappe.throw(_("This task is assigned to another technician"), frappe.PermissionError)
	return task, job, me


def task_label(task):
	return task.subject.split(": ", 1)[-1]


@frappe.whitelist()
def my_jobs():
	check_role()
	me = get_employee()
	if not me:
		return {"employee": None, "jobs": [], "supervisor": is_supervisor()}
	tasks = frappe.get_all(
		"Task", filters={"wr_technician": me.name, "wr_repair_job": ["is", "set"], "status": ["not in", CLOSED_TASK]},
		fields=["name", "subject", "wr_repair_job", "wr_stage", "wr_started_at"], order_by="wr_sequence")
	jobs = {}
	for task in tasks:
		entry = jobs.setdefault(task.wr_repair_job, {"task": task_label(task), "running": False})
		if task.wr_started_at:
			entry.update(task=task_label(task), running=True)
	details = frappe.get_all("Repair Job", {"name": ["in", list(jobs) or [""]], "status": ["not in", ["Delivered", "Cancelled", "Return Unrepaired"]]},
		["name", "status", "item_code", "valve_type", "stage", "compressor_tag_no", "repair_type", "due_date"])
	out = [{**d, **jobs[d.name], "waiting": d.status.startswith("Waiting")} for d in details]
	out.sort(key=lambda j: (not j["running"], j["waiting"], str(j["due_date"] or "9999"), j["name"]))
	done = frappe.db.sql("""select count(distinct d.task), sum(d.hours) from `tabTimesheet Detail` d join tabTimesheet t on t.name=d.parent
		where t.employee=%s and t.docstatus<2 and d.wr_repair_job is not null and date(d.from_time)=%s""", (me.name, today()))[0]
	return {"employee": me.employee_name, "jobs": out, "today": {"tasks": cint(done[0]), "hours": flt(done[1])}, "date": today()}


@frappe.whitelist()
def job_detail(job):
	doc = open_job(job)
	me = get_employee()
	hours = dict(frappe.db.sql("select task, sum(hours) from `tabTimesheet Detail` where docstatus<2 and wr_repair_job=%s group by task", job))
	tasks = []
	for t in doc.get_tasks():
		if t.status == "Cancelled" and not t.wr_skip_reason:
			continue
		tasks.append({"name": t.name, "label": task_label(t), "stage": t.wr_stage, "done": t.status in CLOSED_TASK, "skipped": t.wr_skip_reason, "skippable": bool(t.wr_skippable), "report": t.wr_report, "section": t.wr_report_section, "hours": flt(hours.get(t.name)),
			"seconds": max(0, (now_datetime() - get_datetime(t.wr_started_at)).total_seconds()) if t.wr_started_at else None})
	current = next((t for t in tasks if not t["done"]), None)
	if current and current["report"]:
		current["problem"] = reports.step_problem(doc.name, current["report"], current["section"])
	occasional = []
	if doc.item_code:
		occasional = [{"spare": r.spare, "spare_name": r.spare_name, "qty": r.qty} for r in frappe.get_doc("Item", doc.item_code).get("wr_spares") or [] if r.spare_type == "Occasional"]
	return {
		"name": doc.name, "previous_job_no": doc.previous_job_no, "details": {f: doc.get(f) for f in FIELDS}, "repair_type": doc.repair_type, "item_code": doc.item_code, "status": doc.status, "due_date": doc.due_date,
		"previous_repairs": cint(frappe.db.get_value("Workshop Material", doc.material, "repair_count")),
		"inspection_result": doc.inspection_result, "rejection_reason": doc.rejection_reason, "tasks": tasks, "current": current, "occasional": occasional,
		"last_inspection_task": bool(current and current["stage"] == "Inspection" and len([t for t in tasks if t["stage"] == "Inspection" and not t["done"]]) == 1),
		"can_work": bool(current and (doc.status in ("Repair", "Testing") or (doc.status == "Inspection" and current["stage"] == "Inspection"))),
		"can_reject": doc.status in ("Repair", "Testing"),
		"pick_mode": kits.pick_mode(doc), "reports": reports.reports_of(doc), "blocking": [r["template"] for r in reports.blocking_reports(doc)],
		"spares": [{"row": d.name, "kit": bool(kits.kit_info(d.spare)[0]), "spare": d.spare, "name": d.spare_name or d.spare, "qty": d.qty, "used": d.used_qty, "installed": d.installed_qty} for d in doc.spares if flt(d.qty) or flt(d.used_qty) or flt(d.issued_qty)],
		"photos": frappe.get_all("File", {"attached_to_doctype": "Repair Job", "attached_to_name": doc.name}, pluck="file_url", order_by="creation desc", limit=12),
		"employee": bool(me),
	}


# ---- timer


def log_time(task, employee=None):
	"""Move the running timer into the technician's draft timesheet for that day."""
	started = get_datetime(task.wr_started_at)
	frappe.db.set_value("Task", task.name, "wr_started_at", None)
	task.wr_started_at = None
	now = now_datetime()
	employee = employee or (frappe.db.get_value("Employee", task.wr_technician, ["name", "company"], as_dict=True) if task.wr_technician else None)
	if not employee:
		return
	# Time already on a timesheet is not counted twice
	for log in frappe.db.sql("""select d.from_time, d.to_time from `tabTimesheet Detail` d join tabTimesheet t on t.name=d.parent
		where t.employee=%s and t.docstatus<2 and d.to_time>%s and d.from_time<%s order by d.from_time""", (employee.name, started, now), as_dict=True):
		if log.from_time > started:
			now = log.from_time
			break
		started = max(started, log.to_time)
	hours = min(int((now - started).total_seconds() / 36) / 100, 24)
	if hours <= 0:
		return
	sheet = None
	for name in frappe.get_all("Timesheet", {"employee": employee.name, "docstatus": 0, "start_date": getdate(started)}, pluck="name"):
		if frappe.db.exists("Timesheet Detail", {"parent": name, "wr_repair_job": ["is", "set"]}):
			sheet = frappe.get_doc("Timesheet", name)
	if not sheet:
		sheet = frappe.new_doc("Timesheet")
		sheet.update({"employee": employee.name, "company": employee.company})
	sheet.append("time_logs", {
		"activity_type": frappe.db.get_single_value("Workshop Repair Settings", "activity_type"),
		"from_time": started, "hours": hours, "to_time": add_to_date(started, hours=hours),
		"project": task.project, "task": task.name, "wr_repair_job": task.wr_repair_job, "is_billable": 0,
	})
	sheet.flags.ignore_permissions = True
	sheet.save()


def start_timer(task, me):
	for name in frappe.get_all("Task", {"wr_technician": me.name, "wr_started_at": ["is", "set"], "name": ["!=", task.name]}, pluck="name"):
		log_time(frappe.get_doc("Task", name), me)
	last_end = frappe.db.sql("""select max(d.to_time) from `tabTimesheet Detail` d join tabTimesheet t on t.name=d.parent
		where t.employee=%s and t.docstatus<2 and date(d.to_time)=%s""", (me.name, today()))[0][0]
	start = now_datetime().replace(microsecond=0)
	if last_end and get_datetime(last_end) > start and (get_datetime(last_end) - start).total_seconds() < 60:
		start = get_datetime(last_end)
	task.reload()
	task.wr_started_at = start
	task.wr_technician = me.name
	task.status = "Working"
	task.save(ignore_permissions=True)


def require_current(task, job):
	current = next((t for t in job.get_tasks() if t.status not in CLOSED_TASK), None)
	if not current or current.name != task.name:
		frappe.throw(_("Finish the earlier tasks first"))
	if job.status not in ("Inspection", "Repair", "Testing") or (job.status == "Inspection" and task.wr_stage != "Inspection"):
		frappe.throw(_("Job {0} cannot be worked on now. Its status is {1}.").format(job.name, _(job.status)))


@frappe.whitelist(methods=["POST"])
def start(task):
	task, job, me = open_task(task)
	require_current(task, job)
	if not task.wr_started_at:
		start_timer(task, me)
	return job_detail(job.name)


@frappe.whitelist(methods=["POST"])
def pause(task):
	task, job, me = open_task(task)
	if task.wr_started_at:
		log_time(task, me)
	return job_detail(job.name)


def complete(task, me):
	if task.wr_started_at:
		log_time(task, me)
	task = frappe.get_doc("Task", task.name)
	task.wr_technician = task.wr_technician or me.name
	task.status = "Completed"
	task.completed_on = today()
	task.completed_by = frappe.session.user
	task.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def finish(task):
	task, job, me = open_task(task)
	require_current(task, job)
	open_tasks = [t for t in job.get_tasks() if t.status not in CLOSED_TASK]
	if task.wr_stage == "Inspection" and len([t for t in open_tasks if t.wr_stage == "Inspection"]) == 1 and job.inspection_result == "Pending":
		frappe.throw(_("Record the inspection result to finish this task"))
	check_step_report(task, job)
	was_running = bool(task.wr_started_at)
	complete(task, me)
	return go_on(job, open_tasks, was_running, me)


def check_step_report(task, job):
	problem = task.wr_report and reports.step_problem(job.name, task.wr_report, task.wr_report_section)
	if problem:
		frappe.throw(problem["message"], title=task_label(task))


def go_on(job, open_tasks, was_running, me):
	"""Carry the timer over to the next task."""
	job.reload()
	if was_running and len(open_tasks) > 1 and job.status in ("Inspection", "Repair", "Testing"):
		following = frappe.get_doc("Task", open_tasks[1].name)
		if following.wr_technician in (None, "", me.name):
			start_timer(following, me)
	return job_detail(job.name)


@frappe.whitelist(methods=["POST"])
def skip(task, reason):
	task, job, me = open_task(task)
	require_current(task, job)
	if not task.wr_skippable:
		frappe.throw(_("{0} cannot be skipped").format(task_label(task)))
	if not (reason or "").strip():
		frappe.throw(_("Write why this task is not needed"))
	open_tasks = [t for t in job.get_tasks() if t.status not in CLOSED_TASK]
	if task.wr_stage == "Inspection" and len([t for t in open_tasks if t.wr_stage == "Inspection"]) == 1 and job.inspection_result == "Pending":
		frappe.throw(_("Record the inspection result to finish this task"))
	was_running = bool(task.wr_started_at)
	if was_running:
		log_time(task, me)
	task = frappe.get_doc("Task", task.name)
	task.wr_technician = task.wr_technician or me.name
	task.wr_skip_reason = reason.strip()[:500]
	task.status = "Cancelled"
	task.save(ignore_permissions=True)
	return go_on(job, open_tasks, was_running, me)


# ---- inspection, spares, photos


@frappe.whitelist(methods=["POST"])
def inspect(job, result, reason=None, spares=None):
	doc = open_job(job)
	me = get_employee()
	if result not in ("Repairable", "Rejected"):
		frappe.throw(_("Choose Repairable or Rejected"))
	if doc.status not in ("Inspection", "Repair", "Testing"):
		frappe.throw(_("Job {0} cannot be inspected now. Its status is {1}.").format(job, _(doc.status)))
	if doc.status != "Inspection" and result != "Rejected":
		frappe.throw(_("This job already passed inspection"))
	if not me:
		frappe.throw(_("Your user is not linked to an active Employee"))
	if doc.status == "Inspection":
		waiting = [t for t in doc.get_tasks() if t.wr_stage == "Inspection" and t.status not in CLOSED_TASK]
		if len(waiting) > 1:
			frappe.throw(_("Finish the earlier tasks first"))
		if waiting:
			check_step_report(waiting[0], doc)
	spares = json.loads(spares) if isinstance(spares, str) else spares or []
	if result == "Rejected":
		if not (reason or "").strip():
			frappe.throw(_("Write the reason for rejection"))
		if not spares:
			frappe.throw(_("Add at least one occasional spare"))
		for row in spares:
			if flt(row.get("qty")) <= 0 or not frappe.db.exists("Item", row.get("spare")):
				frappe.throw(_("Check the spare {0} and its quantity").format(row.get("spare") or ""))
			listed = None if doc.sales_order else next((d for d in doc.spares if d.spare == row["spare"] and not flt(d.qty) and not d.is_extra), None)
			if listed:
				listed.qty = flt(row["qty"])
			else:
				doc.append("spares", {"spare": row["spare"], "qty": flt(row["qty"]), "spare_type": "Occasional"})
		doc.rejection_reason = reason.strip()
	for task in doc.get_tasks():
		if task.wr_started_at:
			log_time(frappe.get_doc("Task", task.name), me)
	doc.inspection_result = result
	doc.inspected_on = now_datetime()
	if not doc.sales_order or result == "Rejected":
		doc.customer_decision = "Pending"
	doc.save(ignore_permissions=True)
	for task in doc.get_tasks():
		if task.wr_stage == "Inspection" and task.status not in CLOSED_TASK:
			complete(frappe.get_doc("Task", task.name), me)
	return job_detail(job)


@frappe.whitelist(methods=["POST"])
def set_used(job, row, qty):
	doc = open_job(job)
	if doc.status in ("Delivered", "Cancelled"):
		frappe.throw(_("Job {0} is closed").format(job))
	line = next((d for d in doc.spares if d.name == row), None)
	if not line:
		frappe.throw(_("Spare not found. Refresh the page."))
	qty = flt(qty)
	if qty < 0 or qty > 9999:
		frappe.throw(_("Check the quantity"))
	if kits.kit_info(line.spare)[0] and qty != int(qty):
		frappe.throw(_("{0} is a kit. Use the entire kit.").format(line.spare_name or line.spare))
	if qty < flt(line.issued_qty):
		frappe.throw(_("{0} are already issued from stock. Ask the store to receive the rest back.").format(f"{flt(line.issued_qty):g}"))
	line.used_qty = qty
	doc.save(ignore_permissions=True)
	return job_detail(job)


def read_photo(data, name, doctype, docname):
	from frappe.utils.file_manager import save_file

	header, _sep, body = (data or "").partition(",")
	if header != "data:image/jpeg;base64" or len(body) > 8_000_000:
		frappe.throw(_("The photo could not be read"))
	content = base64.b64decode(body, validate=True)
	if not content.startswith(b"\xff\xd8"):
		frappe.throw(_("The photo could not be read"))
	return save_file(f"{name}-{now_datetime():%Y%m%d-%H%M%S}.jpg", content, doctype, docname, is_private=1)


@frappe.whitelist(methods=["POST"])
def add_photo(job, data):
	doc = open_job(job)
	read_photo(data, doc.name, "Repair Job", doc.name)
	return job_detail(job)


@frappe.whitelist(methods=["POST"])
def report_problem(job, text):
	doc = open_job(job)
	if not (text or "").strip():
		frappe.throw(_("Describe the problem"))
	doc.add_comment("Comment", frappe.utils.escape_html(text.strip()))


@frappe.whitelist()
def search_spares(txt=""):
	check_role()
	like = f"%{txt}%"
	return frappe.get_all("Item", filters={"disabled": 0, "has_variants": 0, "is_stock_item": 1}, or_filters={"name": ["like", like], "item_name": ["like", like]}, fields=["name as value", "item_name as description"], limit=15)


@frappe.whitelist()
def find(code):
	"""Open job for an engraved number (new or old) or a material tag."""
	check_role()
	code = (code or "").strip()
	if not code:
		frappe.throw(_("Enter a number"))
	if frappe.db.get_value("Repair Job", code, "status") not in (None, "Delivered", "Cancelled"):
		return code
	found = frappe.get_all("Workshop Material", or_filters=[["name", "=", code], ["engraving_history", "like", f"%{code}%"]], fields=["name", "engraving_history"])
	# Old engravings count too, but only as a whole number
	materials = [m.name for m in found if m.name == code or code in (m.engraving_history or "").split(", ")]
	jobs = frappe.get_all("Repair Job", {"material": ["in", materials or [""]], "status": ["not in", ["Delivered", "Cancelled"]]}, pluck="name", order_by="creation desc")
	if not jobs:
		frappe.throw(_("No open job found for {0}").format(code))
	return jobs[0]
