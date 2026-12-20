"""Inspection, leak test and final reports: data entry, approval, printing and the quotation attachment."""

import base64
import io
import json
import re

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, formatdate, now_datetime, today

from workshop_repair import limits

FINISHED = ("Completed", "Approved")
ITEM_FIELDS = ("section", "label", "kind", "options", "unit", "min_value", "max_value", "limit_text", "limit_label", "required", "edit_limit", "limit_optional", "limit_column", "carry", "in_group")
NA = ("n/a", "na", "-")


# ---- values


def number(value):
	try:
		return float(cstr(value).strip().replace(",", ""))
	except ValueError:
		return None


def key(row):
	return f"{cstr(row.get('section'))}|{cstr(row.get('label'))}"


def range_parts(value):
	return [number(v) for v in re.split(r"\s+to\s+", cstr(value).strip(), flags=re.I)]


def outcome_of(row):
	"""Pass, Fail or empty for one line."""
	value, kind = cstr(row.value).strip(), row.kind
	if not value:
		return None
	if kind == "Check":
		return {"Pass": "Pass", "Fail": "Fail"}.get(value)
	if value.lower() in NA:
		return None
	if kind == "Choice" and value in ("Not OK", "Indication found"):
		return "Fail"
	low, high = number(row.min_value), number(row.max_value)
	if kind in ("Number", "Range") and (low is not None or high is not None):
		numbers = range_parts(value) if kind == "Range" else [number(value)]
		if any(n is None for n in numbers):
			return None
		return "Pass" if all((low is None or n >= low) and (high is None or n <= high) for n in numbers) else "Fail"
	return None


def limit_text(row):
	if row.limit_text:
		return row.limit_text
	low, high = cstr(row.min_value).strip(), cstr(row.max_value).strip()
	if low and high:
		return f"{low} to {high}"
	return f"max {high}" if high else f"min {low}" if low else ""


def check_values(doc, finishing, section=None):
	"""Clean the values and work out every line's outcome and the overall result."""
	missing = []
	for row in doc.results:
		row.value = cstr(row.value).strip()
		if row.value and row.value.lower() not in NA:
			if row.kind == "Number" and number(row.value) is None:
				frappe.throw(_("{0}: enter a number or N/A").format(row.label))
			if row.kind == "Range" and (len(range_parts(row.value)) > 2 or None in range_parts(row.value)):
				frappe.throw(_("{0}: enter one value, or the lowest and highest like 15.62 to 15.65").format(row.label))
			if row.kind in ("Choice", "Ticks"):
				allowed = cstr(row.options).splitlines()
				for value in row.value.splitlines():
					if value not in allowed:
						frappe.throw(_("{0}: {1} is not one of the options").format(row.label, value))
			if row.kind == "Check" and row.value not in ("Pass", "Fail"):
				frappe.throw(_("{0}: choose passed, failed or N/A").format(row.label))
		for field in ("min_value", "max_value"):
			if cstr(row.get(field)).strip() and number(row.get(field)) is None:
				frappe.throw(_("{0}: the limit must be a number").format(row.label))
		row.outcome = outcome_of(row)
		if section and row.section != section:
			continue
		if row.required and not row.value:
			missing.append(row.label)
		elif finishing and row.required and not row.limit_optional and row.kind in ("Number", "Range") and row.edit_limit and row.value.lower() not in NA and number(row.max_value) is None and number(row.min_value) is None:
			missing.append(_("{0}: the limit is not set. Ask a supervisor to enter it on this report.").format(row.label))
	if finishing and missing:
		frappe.throw("<br>".join(frappe.utils.escape_html(m) for m in missing), title=_("Still to fill in"))
	outcomes = [r.outcome for r in doc.results if r.outcome]
	doc.result = "Fail" if "Fail" in outcomes else "Pass" if outcomes else None


# ---- status of a job's reports


def templates_for(repair_type, **filters):
	order = {"Inspection": 0, "Testing": 1, "Final": 2}
	rows = frappe.get_all("Repair Report Template", {"repair_type": repair_type, "enabled": 1, **filters},
		["name", "stage", "required_for_delivery", "with_quotation", "creation"])
	return sorted(rows, key=lambda t: (order.get(t.stage, 9), t.name))


def open_failures(report, section=None):
	"""Failed lines that no supervisor has accepted."""
	filters = {"parent": report, "parenttype": "Repair Report", "outcome": "Fail", "accepted_by": ["is", "not set"]}
	if section:
		filters["section"] = section
	return frappe.get_all("Repair Report Result", filters, pluck="label", order_by="idx")


def step_problem(job, template, section=None):
	"""Why the task that needs this report cannot be finished yet, or None."""
	report = frappe.db.get_value("Repair Report", {"repair_job": job, "template": template}, ["name", "status"], as_dict=True)
	if report and report.status == "Approved":
		return None
	if section:
		lines = frappe.get_all("Repair Report Result", {"parent": report.name, "section": section, "required": 1}, ["label", "value"], order_by="idx") if report else []
		empty = [r.label for r in lines if not r.value]
		if empty or not lines:
			return {"failed": False, "message": _("Enter the readings first: {0}").format(", ".join(empty) or section)}
	elif not report or report.status not in FINISHED:
		return {"failed": False, "message": _("Complete the {0} first").format(template)}
	failed = open_failures(report.name, section)
	if failed:
		return {"failed": True, "message": _("Outside the limit: {0}. Test again, or ask a supervisor to accept the result.").format(", ".join(failed))}
	return None


def blocking_reports(job):
	"""Reports that keep a job from being Ready. A failed result counts until a supervisor accepts it."""
	out = []
	for template in templates_for(job.repair_type, required_for_delivery=1):
		if job.creation and frappe.utils.get_datetime(template.creation) > frappe.utils.get_datetime(job.creation):
			continue  # the job started before this report existed
		report = frappe.db.get_value("Repair Report", {"repair_job": job.name, "template": template.name}, ["name", "status", "result"], as_dict=True)
		failed = bool(report and report.status == "Completed" and open_failures(report.name))
		if report and (report.status == "Approved" or (report.status == "Completed" and not failed)):
			continue
		out.append({"template": template.name, "failed": failed})
	return out


def reports_of(job):
	"""Every report this job can have, with its status."""
	out = []
	done = {r.template: r for r in frappe.get_all("Repair Report", {"repair_job": job.name}, ["name", "template", "status", "result"])}
	for template in templates_for(job.repair_type):
		report = done.pop(template.name, None) or frappe._dict()
		out.append({"template": template.name, "stage": template.stage, "required": template.required_for_delivery, "name": report.name, "status": report.status or "Not Started", "result": report.result})
	for report in done.values():
		out.append({"template": report.template, "stage": "", "required": 0, "name": report.name, "status": report.status, "result": report.result})
	return out


# ---- entry


def get_job(name):
	from workshop_repair.technician import open_job

	return open_job(name)


def get_or_make(job, template):
	name = frappe.db.get_value("Repair Report", {"repair_job": job.name, "template": template})
	if name:
		return frappe.get_doc("Repair Report", name)
	form = frappe.get_cached_doc("Repair Report Template", template)
	if form.repair_type != job.repair_type:
		frappe.throw(_("{0} is not for {1}").format(template, job.repair_type))
	doc = frappe.new_doc("Repair Report")
	doc.update({"repair_job": job.name, "template": template, "status": "Draft"})
	previous = {}
	if job.item_code:
		last = frappe.get_all("Repair Report", {"template": template, "item_code": job.item_code, "status": ["in", FINISHED]}, pluck="name", order_by="modified desc", limit=1)
		if last:
			previous = {key(r): r for r in frappe.get_doc("Repair Report", last[0]).results}
	for item in form.get("items"):
		row = doc.append("results", {f: item.get(f) for f in ITEM_FIELDS})
		old = previous.get(key(row))
		if not row.carry or not old:
			continue
		if row.kind in ("Number", "Range"):
			limits.put(row, old)
		elif row.kind != "Choice" or old.value in cstr(row.options).splitlines():
			row.value = old.value
	limits.refresh(doc, job.item_code)
	return doc


def serialize(doc, job):
	form = frappe.get_cached_doc("Repair Report Template", doc.template)
	return {
		"name": doc.name if not doc.is_new() else None, "job": job.name, "template": doc.template, "status": doc.status, "result": doc.result,
		"rows": [{**{f: r.get(f) for f in ITEM_FIELDS}, "value": r.value, "outcome": r.outcome, "limit": limit_text(r), "accepted_by": r.accepted_by, "accept_reason": r.accept_reason, **(limits.parts(r) if r.edit_limit else {})} for r in doc.results],
		"comments": [c.comment for c in doc.comments], "library": [c.comment for c in form.comments],
		"photos": [{"slot": p.slot, "image": p.image} for p in doc.photos], "slots": [s.strip() for s in cstr(form.photo_slots).splitlines() if s.strip()],
		"can_approve": can_approve(), "can_set_limits": limits.can_set_limits(), "prepared_by": doc.prepared_by, "approver_name": doc.approver_name, "closed": job.status in ("Delivered", "Cancelled"),
	}


@frappe.whitelist()
def open_report(job, template):
	job = get_job(job)
	doc = get_or_make(job, template)
	if doc.status == "Draft" and job.status not in ("Delivered", "Cancelled"):
		limits.refresh(doc, job.item_code)
		for row in doc.results:
			row.outcome = outcome_of(row)
	return serialize(doc, job)


def apply(doc, values, comments, item_code=None):
	limits.refresh(doc, item_code)
	by_key = {key(r): r for r in doc.results}
	for entry in frappe.parse_json(values or "[]"):
		row = by_key.get(key(entry))
		if not row:
			continue
		value = cstr(entry.get("value")).strip()[:2000]
		if value != cstr(row.value).strip():
			# A new reading needs its own decision
			row.update({"accepted_by": None, "accepted_on": None, "accept_reason": None})
		row.value = value
		if entry.get("limit"):
			limits.change(doc, row, entry["limit"], item_code)
	if comments is not None:
		doc.set("comments", [])
		for text in frappe.parse_json(comments)[:40]:
			if cstr(text).strip():
				doc.append("comments", {"comment": cstr(text).strip()[:1000]})


def editable(doc, job):
	if doc.status == "Approved":
		frappe.throw(_("This report is approved. A supervisor can reopen it."))
	if job.status in ("Delivered", "Cancelled"):
		frappe.throw(_("Job {0} is closed").format(job.name))


@frappe.whitelist(methods=["POST"])
def save_report(job, template, values=None, comments=None, finish=0, section=None):
	job = get_job(job)
	doc = get_or_make(job, template)
	editable(doc, job)
	apply(doc, values, comments, job.item_code)
	finish = cint(finish)
	check_values(doc, finish or bool(section), None if finish else section)
	doc.status = "Completed" if finish else "Draft"
	if finish:
		doc.report_date = today()
		doc.prepared_by = frappe.db.get_value("Employee", {"user_id": frappe.session.user}, "employee_name") or frappe.utils.get_fullname(frappe.session.user)
	doc.save(ignore_permissions=True)
	return serialize(doc, get_job(job.name))


@frappe.whitelist(methods=["POST"])
def add_report_photo(job, template, slot, data):
	from workshop_repair.technician import read_photo

	job = get_job(job)
	doc = get_or_make(job, template)
	editable(doc, job)
	slots = [s.strip() for s in cstr(frappe.get_cached_value("Repair Report Template", template, "photo_slots")).splitlines()]
	if slot not in slots:
		frappe.throw(_("Unknown photo"))
	if doc.is_new():
		doc.save(ignore_permissions=True)
	file = read_photo(data, f"{doc.name}-{slots.index(slot) + 1}", "Repair Report", doc.name)
	for row in [p for p in doc.photos if p.slot == slot]:
		doc.remove(row)
	doc.append("photos", {"slot": slot, "image": file.file_url})
	doc.save(ignore_permissions=True)
	return serialize(doc, job)


# ---- approval


def approver_row():
	settings = frappe.get_cached_doc("Workshop Repair Settings")
	return next((a for a in settings.approvers if a.user == frappe.session.user), None)


def can_approve():
	if frappe.get_cached_doc("Workshop Repair Settings").approvers:
		return bool(approver_row())
	return bool({"Workshop Supervisor", "System Manager"} & set(frappe.get_roles()))


def accept(doc, reason):
	"""Record who let a failed result pass, and why. It stays in the system and is not printed."""
	if not cstr(reason).strip():
		frappe.throw(_("Write the reason for accepting the failed result"))
	for row in doc.results:
		if row.outcome == "Fail" and not row.accepted_by:
			row.update({"accepted_by": frappe.utils.get_fullname(frappe.session.user), "accepted_on": today(), "accept_reason": cstr(reason).strip()[:500]})


@frappe.whitelist(methods=["POST"])
def accept_failed(job, template, reason):
	if not can_approve():
		frappe.throw(_("You are not in the list of report approvers"), frappe.PermissionError)
	job = get_job(job)
	doc = get_or_make(job, template)
	editable(doc, job)
	if doc.is_new():
		frappe.throw(_("Save the report first"))
	accept(doc, reason)
	doc.save(ignore_permissions=True)
	return serialize(doc, job)


@frappe.whitelist(methods=["POST"])
def approve(reports, reason=None):
	if not can_approve():
		frappe.throw(_("You are not in the list of report approvers"), frappe.PermissionError)
	row, count, jobs = approver_row(), 0, []
	for name in frappe.parse_json(reports):
		doc = frappe.get_doc("Repair Report", name)
		if doc.status == "Approved":
			continue
		if doc.status != "Completed":
			frappe.throw(_("{0} is not completed yet").format(name))
		if any(r.outcome == "Fail" and not r.accepted_by for r in doc.results):
			accept(doc, reason)
		doc.update({
			"status": "Approved", "approved_by": frappe.session.user, "approved_on": today(), "approver_name": row.print_name if row else frappe.utils.get_fullname(frappe.session.user),
			"approver_title": row.designation if row else None, "header": json.dumps(header(frappe.get_doc("Repair Job", doc.repair_job), doc)),
		})
		doc.save(ignore_permissions=True)
		jobs.append(doc.repair_job)
		count += 1
	refresh_quotations(jobs)
	return count


@frappe.whitelist(methods=["POST"])
def reopen(report):
	if not can_approve():
		frappe.throw(_("You are not in the list of report approvers"), frappe.PermissionError)
	doc = frappe.get_doc("Repair Report", report)
	doc.update({"status": "Draft", "approved_by": None, "approved_on": None, "approver_name": None, "approver_title": None, "header": None})
	doc.save(ignore_permissions=True)


# ---- printing


def header(job, report=None):
	order = frappe.db.get_value("Sales Order", job.sales_order, "po_no") if job.sales_order else None
	parts = [f"{d.spare_name or d.spare} x {flt(d.used_qty):g}" for d in job.spares if flt(d.used_qty)]
	return {
		"project": job.project, "customer": job.customer, "po": order, "job": job.name, "previous": job.previous_job_no, "repair_type": job.repair_type, "item_code": job.item_code,
		"hoerbiger_material_no": job.hoerbiger_material_no, "oem_material_no": job.oem_material_no, "valve_type": job.valve_type, "stage": job.stage,
		"compressor_make": job.compressor_make, "compressor_model": job.compressor_model, "compressor_serial_no": job.compressor_serial_no, "compressor_tag_no": job.compressor_tag_no,
		"parts": parts, "repairs": cint(frappe.db.get_value("Workshop Material", job.material, "repair_count")),
	}


def image(url, width=900):
	"""A File's picture as data, so private photos also appear in PDFs. Only pictures belonging to this app are read."""
	if not url:
		return ""
	name = frappe.db.get_value("File", {"file_url": url, "attached_to_doctype": ["in", ["Repair Report", "Workshop Repair Settings", "Workshop Approver"]]}) or frappe.db.get_value("File", {"file_url": url, "is_private": 0})
	if not name:
		return ""
	try:
		from PIL import Image, ImageOps

		picture = ImageOps.exif_transpose(Image.open(frappe.get_doc("File", name).get_full_path()))
		picture.thumbnail((width, width))
		kind = "PNG" if picture.mode in ("RGBA", "LA", "P") else "JPEG"
		buffer = io.BytesIO()
		(picture.convert("RGBA") if kind == "PNG" else picture.convert("RGB")).save(buffer, kind, **({"quality": 80} if kind == "JPEG" else {}))
		return f"data:image/{kind.lower()};base64,{base64.b64encode(buffer.getvalue()).decode()}"
	except Exception:
		frappe.log_error(title="Repair report picture")
		return ""


def branding():
	settings = frappe.get_cached_doc("Workshop Repair Settings")
	return {"logo": image(settings.report_logo, 600), "principal": image(settings.principal_logo, 500), "tagline": settings.report_tagline, "stamp": image(settings.report_stamp, 400),
		"signatures": {a.user: image(a.signature, 400) for a in settings.approvers}}


def show(row):
	"""Printed form of a value."""
	value = cstr(row.value)
	if row.kind == "Check":
		return {"Pass": "✓", "Fail": "✗"}.get(value, value)
	if row.kind == "Numbered":
		return ", ".join(f"{i:02d}: {v}" for i, v in enumerate(value.split("|"), 1) if v)
	return ", ".join(value.splitlines())


def context(doc):
	job = frappe.get_doc("Repair Job", doc.repair_job)
	sections = []
	for row in doc.results:
		if not sections or sections[-1]["title"] != row.section:
			sections.append({"title": row.section, "rows": []})
		numbers = row.value.split("|") if row.kind == "Numbered" and row.value else []
		sections[-1]["rows"].append({"label": row.label, "kind": row.kind, "unit": row.unit, "value": show(row), "ticked": cstr(row.value).splitlines(), "options": cstr(row.options).splitlines(),
			"limit": limit_text(row), "limit_label": row.limit_label, "outcome": row.outcome, "numbers": numbers, "in_group": row.in_group, "limit_column": row.limit_column})
	tests = []
	form = frappe.get_cached_doc("Repair Report Template", doc.template)
	if form.stage == "Final":
		for name in frappe.get_all("Repair Report", {"repair_job": job.name, "status": ["in", FINISHED], "template": ["in", [t.name for t in templates_for(job.repair_type, stage="Testing")] or [""]]}, pluck="name"):
			test = frappe.get_doc("Repair Report", name)
			tests += [{"label": r.label, "value": show(r), "unit": r.unit, "limit": limit_text(r), "outcome": r.outcome, "by": test.prepared_by} for r in test.results if r.kind in ("Number", "Range")]
	return frappe._dict(doc=doc, form=form, head=frappe._dict(json.loads(doc.header) if doc.header else header(job, doc)), sections=sections, tests=tests,
		photos=[{"slot": p.slot, "src": image(p.image)} for p in doc.photos], date=formatdate(doc.report_date) if doc.report_date else "", approved_on=formatdate(doc.approved_on) if doc.approved_on else "")


def render(template, **values):
	return frappe.render_template(f"workshop_repair/templates/includes/{template}.html", values)


def individual_html(names, brand=None):
	brand = brand or branding()
	return "".join(render("repair_report", r=context(frappe.get_doc("Repair Report", name)), brand=brand, first=i == 0) for i, name in enumerate(names))


def group_html(template, names, brand=None, first=True):
	form = frappe.get_cached_doc("Repair Report Template", template)
	reports = [context(frappe.get_doc("Repair Report", n)) for n in names]
	for report in reports:
		report.cells = {f"{s['title']}|{r['label']}": r for s in report.sections for r in s["rows"] if r["in_group"]}
	lines = []
	for report in reports:
		for name, cell in report.cells.items():
			if name not in [line["key"] for line in lines]:
				lines.append({"key": name, "section": name.split("|", 1)[0], "label": cell["label"], "unit": cell["unit"], "limit_column": cell["limit_column"], "limit_label": cell["limit_label"]})
	# A row nobody filled in only makes the group report longer; each job's own report still shows it
	lines = [line for line in lines if any(r.cells.get(line["key"], {}).get("value") for r in reports)]
	for line in lines:
		limits = {r.cells[line["key"]]["limit"] for r in reports if line["key"] in r.cells}
		line["limit"] = limits.pop() if len(limits) == 1 else ""
	same = lambda field: ", ".join(dict.fromkeys(v.strip() for r in reports for v in cstr(r.head.get(field)).split(",") if v.strip()))
	approved = all(r.doc.status == "Approved" for r in reports) and len({r.doc.approved_by for r in reports}) == 1
	columns = form.group_layout == "Jobs in Columns"
	size = 5 if columns else 18
	chunks = [reports[i:i + size] for i in range(0, len(reports), size)]
	return render("repair_report_group", form=form, chunks=chunks, reports=reports, lines=lines, same=same, approved=approved, brand=brand or branding(), columns=columns, first=first,
		date=formatdate(max((r.doc.report_date for r in reports if r.doc.report_date), default=today())))


def repair_report_html(name):
	"""Used by the print format."""
	frappe.has_permission("Repair Report", "read", name, throw=True)
	return individual_html([name])


def make_pdf(html):
	from frappe.utils.pdf import get_pdf

	page = f"<!DOCTYPE html><html><head><meta charset='utf-8'></head><body><div class='print-format'>{html}</div></body></html>"
	return get_pdf(page, {"page-size": "A4", "margin-top": "8mm", "margin-bottom": "8mm", "margin-left": "8mm", "margin-right": "8mm"})


def finished_reports(jobs, template):
	rows = frappe.get_list("Repair Report", {"repair_job": ["in", list(jobs) or [""]], "template": template, "status": ["in", FINISHED]}, ["name", "repair_job", "status"], order_by="repair_job", limit_page_length=0)
	return rows


@frappe.whitelist()
def download(template, jobs, layout="Both"):
	names = [r.name for r in finished_reports(frappe.parse_json(jobs), template)]
	if not names:
		frappe.throw(_("No finished {0} for these jobs").format(template))
	brand = branding()
	html = group_html(template, names, brand) if layout in ("Group", "Both") else ""
	if layout in ("Individual", "Both"):
		html += individual_html(names, brand) if not html else "<div style='page-break-before:always'></div>" + individual_html(names, brand)
	project = frappe.db.get_value("Repair Report", names[0], "project")
	frappe.local.response.filename = f"{project} {template}.pdf"
	frappe.local.response.filecontent = make_pdf(html)
	frappe.local.response.type = "pdf"


@frappe.whitelist()
def project_reports(project):
	"""For the project's report dialog."""
	frappe.get_doc("Project", project).check_permission("read")
	jobs = frappe.get_list("Repair Job", {"project": project, "status": ["!=", "Cancelled"]}, ["name", "repair_type", "status"], order_by="job_index", limit_page_length=0)
	reports = {}
	for r in frappe.get_list("Repair Report", {"project": project}, ["name", "repair_job", "template", "status", "result"], limit_page_length=0):
		r.open_failures = len(open_failures(r.name)) if r.result == "Fail" and r.status != "Approved" else 0
		reports.setdefault(r.template, {})[r.repair_job] = r
	templates = [t.name for kind in dict.fromkeys(j.repair_type for j in jobs) for t in templates_for(kind)]
	return {"jobs": jobs, "templates": [{"name": t, "repair_type": frappe.get_cached_value("Repair Report Template", t, "repair_type"), "reports": reports.get(t, {})} for t in templates], "can_approve": can_approve()}


# ---- quotation

PREFIX = "Inspection Report"


def quotation_jobs(doc):
	return [r.wr_repair_job for r in doc.items if r.get("wr_repair_job")]


def quotation_gaps(jobs):
	"""(jobs without a finished inspection report, jobs whose report is not approved)"""
	missing, pending = [], []
	for job in jobs:
		for template in templates_for(frappe.db.get_value("Repair Job", job, "repair_type"), with_quotation=1):
			status = frappe.db.get_value("Repair Report", {"repair_job": job, "template": template.name}, "status")
			if status not in FINISHED:
				missing.append(job)
			elif status != "Approved":
				pending.append(job)
	return missing, pending


def attach_to_quotation(doc):
	html, brand = "", branding()
	jobs = quotation_jobs(doc)
	for template in frappe.get_all("Repair Report Template", {"with_quotation": 1, "enabled": 1}, pluck="name", order_by="name"):
		names = frappe.get_all("Repair Report", {"repair_job": ["in", jobs or [""]], "template": template, "status": ["in", FINISHED]}, pluck="name", order_by="repair_job")
		if len(names) > 1:
			html += ("<div style='page-break-before:always'></div>" if html else "") + group_html(template, names, brand)
		if names:
			html += ("<div style='page-break-before:always'></div>" if html else "") + individual_html(names, brand)
	if not html:
		return None
	content = make_pdf(html)
	revision = ""
	for old in frappe.get_all("File", {"attached_to_doctype": "Quotation", "attached_to_name": doc.name, "file_name": ["like", f"{PREFIX}%"]}, ["name", "file_name"]):
		last = re.search(r" Rev (\d+)\b", old.file_name)
		revision = f" Rev {cint(last.group(1)) + 1 if last else 1}"
		frappe.delete_doc("File", old.name, ignore_permissions=True, force=True)
	file = frappe.get_doc({"doctype": "File", "file_name": f"{PREFIX} {doc.name}{revision}.pdf", "content": content, "is_private": 1, "attached_to_doctype": "Quotation", "attached_to_name": doc.name})
	return file.insert(ignore_permissions=True).file_name


def refresh_quotations(jobs):
	"""After approval, replace the unapproved PDF on submitted quotations with the approved one."""
	names = set(frappe.get_all("Quotation Item", {"wr_repair_job": ["in", jobs or [""]], "docstatus": 1}, pluck="parent"))
	for name in names:
		if frappe.db.exists("File", {"attached_to_doctype": "Quotation", "attached_to_name": name, "file_name": ["like", f"{PREFIX}%"]}):
			safely_attach(frappe.get_doc("Quotation", name))


@frappe.whitelist(methods=["POST"])
def attach_reports(quotation):
	doc = frappe.get_doc("Quotation", quotation)
	doc.check_permission("write")
	name = attach_to_quotation(doc)
	missing, pending = quotation_gaps(quotation_jobs(doc))
	return {"file": name, "missing": missing, "pending": pending}


def quotation_on_submit(doc, method=None):
	if quotation_jobs(doc):
		safely_attach(doc)


def safely_attach(doc):
	point = "wr_reports"
	frappe.db.savepoint(point)
	try:
		attach_to_quotation(doc)
	except Exception:
		# A printing problem must not stop the quotation
		frappe.db.rollback(save_point=point)
		frappe.log_error(title="Inspection report for quotation")
		frappe.msgprint(_("The inspection report could not be attached. Use Attach Inspection Reports to try again."), indicator="orange", alert=True)


def warn_about_gaps(jobs):
	missing, pending = quotation_gaps(jobs)
	if missing:
		frappe.msgprint(_("No finished inspection report yet: {0}").format(", ".join(missing)), title=_("Inspection Reports"), indicator="orange")
	if pending:
		frappe.msgprint(_("Inspection report not approved yet: {0}").format(", ".join(pending)), title=_("Inspection Reports"), indicator="orange")
