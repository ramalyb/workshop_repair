import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, cstr, flt, formatdate, getdate

from workshop_repair import goods
from workshop_repair.project import check_repair_project, ensure_job_no, next_index

OPEN = ["not in", ["Delivered", "Cancelled"]]


class MaterialReceiving(Document):
	def before_insert(self):
		self.stock_entry = None
		for row in self.items:
			row.update({"engraved_job_no": None, "material": None, "repair_job": None, "is_new_material": 0})

	def validate(self):
		self.customer, self.company = frappe.db.get_value("Project", self.project, ["customer", "company"])
		check_repair_project(self.project)
		if not self.customer:
			frappe.throw(_("Set the customer on project {0} first").format(self.project))
		if getdate(self.receiving_date) > getdate():
			frappe.throw(_("Received On cannot be in the future"))
		if len(self.items) > 100:
			frappe.throw(_("Receive at most 100 pieces at a time"))
		self.total_qty = len(self.items)
		seen = {}
		for row in self.items:
			row.old_engraving = cstr(row.old_engraving).strip()
			if not row.previous_job:
				row.previous_summary = None
				continue
			row.old_engraving = None
			job = frappe.db.get_value("Repair Job", row.previous_job, ["material", "customer", "repair_type", "item_code"], as_dict=True)
			if job.customer != self.customer:
				frappe.throw(_("Row {0}: {1} belongs to {2}").format(row.idx, row.previous_job, job.customer))
			if job.repair_type != row.repair_type:
				frappe.throw(_("Row {0}: {1} is a {2}").format(row.idx, row.previous_job, job.repair_type))
			if row.item_code and job.item_code and row.item_code != job.item_code:
				frappe.throw(_("Row {0}: {1} has part no {2}, not {3}").format(row.idx, row.previous_job, job.item_code, row.item_code))
			row.item_code = row.item_code or job.item_code
			if job.material in seen:
				frappe.throw(_("Rows {0} and {1} are the same piece").format(seen[job.material], row.idx))
			seen[job.material] = row.idx
			busy = frappe.db.get_value("Repair Job", {"material": job.material, "status": OPEN})
			if busy:
				frappe.throw(_("Row {0}: {1} is still in the workshop on job {2}").format(row.idx, row.previous_job, busy))
			row.previous_summary = job_summary(row.previous_job)

	def before_submit(self):
		goods.goods_warehouse(self.company)

	def on_submit(self):
		warehouse = goods.goods_warehouse(self.company)
		job_no = ensure_job_no(self.project)
		index = next_index(self.project)
		keep = self.numbers_to_keep(job_no)
		moves = []
		for row in self.items:
			if row.idx in keep:
				number, position = keep[row.idx]
			else:
				number, position = f"{job_no}-{index:02d}", index
				index += 1
			material = self.get_material(row, number)
			item = goods.goods_item(row.repair_type)
			job = frappe.get_doc({
				"doctype": "Repair Job", "project": self.project, "material": material.name, "job_index": position, "due_date": self.due_date,
				"technician": self.technician, "receiving": self.name, "received_on": self.receiving_date, "goods_warehouse": warehouse, "goods_item": item,
			})
			job.flags.from_receiving = True
			job.insert(ignore_permissions=True)
			if row.photo:
				attach(row.photo, job.name)
			row.db_set({"engraved_job_no": job.name, "material": material.name, "repair_job": job.name, "is_new_material": cint(not row.previous_job)}, update_modified=False)
			moves.append((item, job.name, warehouse))
		entry = goods.move(moves, "in", self.company, self.project, self.receiving_date, _("Customer goods received with {0}").format(self.name))
		self.db_set("stock_entry", entry)

	def numbers_to_keep(self, job_no):
		"""An amended receiving keeps the numbers already engraved, as long as they are free."""
		if not self.amended_from:
			return {}
		out = {}
		old = frappe.get_all("Material Receiving Item", {"parent": self.amended_from}, ["name", "idx", "engraved_job_no", "repair_type", "item_code"], order_by="idx")
		if frappe.db.get_value("Material Receiving", self.amended_from, "project") != self.project:
			return {}
		rows = {r.idx: r for r in self.items}
		for was in old:
			number, row = was.engraved_job_no, rows.get(was.idx)
			if row and number and row.repair_type == was.repair_type and number.startswith(f"{job_no}-") and not frappe.db.exists("Repair Job", number):
				out[row.idx] = (number, cint(number.rsplit("-", 1)[1]))
		return out

	def get_material(self, row, number):
		if row.previous_job:
			doc = frappe.get_doc("Workshop Material", frappe.db.get_value("Repair Job", row.previous_job, "material"))
			doc.item_code = doc.item_code or row.item_code
		else:
			doc = frappe.new_doc("Workshop Material")
			doc.update({"customer": self.customer, "repair_type": row.repair_type, "item_code": row.item_code})
		doc.set_engraving(number, row.old_engraving)
		doc.fill_details(row.compressor)
		doc.photo = row.photo or doc.photo
		doc.save(ignore_permissions=True)
		return doc

	def on_cancel(self):
		for row in self.items:
			if row.repair_job and frappe.db.exists("Repair Job", row.repair_job):
				job = frappe.get_doc("Repair Job", row.repair_job)
				if job.has_work():
					frappe.throw(_("Job {0} already has work, spares or documents, so this receiving cannot be cancelled").format(job.name))
		goods.cancel_entry(self.stock_entry)
		for row in self.items:
			job, material = row.repair_job, row.material
			# The number stays on the cancelled row, so an amended receiving can use it again
			row.db_set({"repair_job": None, "material": None}, update_modified=False)
			if job and frappe.db.exists("Repair Job", job):
				frappe.delete_doc("Repair Job", job, ignore_permissions=True, force=True)
			if not material or not frappe.db.exists("Workshop Material", material):
				continue
			if row.is_new_material and not frappe.db.exists("Repair Job", {"material": material}):
				frappe.delete_doc("Workshop Material", material, ignore_permissions=True, force=True)
			else:
				doc = frappe.get_doc("Workshop Material", material)
				doc.undo_engraving(job)
				doc.save(ignore_permissions=True)


def attach(url, job):
	source = frappe.db.get_value("File", {"file_url": url}, ["file_name", "is_private"], as_dict=True)
	if source:
		frappe.get_doc({"doctype": "File", "file_url": url, "file_name": source.file_name, "is_private": source.is_private,
			"attached_to_doctype": "Repair Job", "attached_to_name": job}).insert(ignore_permissions=True)


def job_summary(name):
	job = frappe.get_doc("Repair Job", name)
	lines = [_("{0}: {1}").format(job.name, _(job.status))]
	if job.delivery_note:
		lines[0] += " " + formatdate(frappe.db.get_value("Delivery Note", job.delivery_note, "posting_date"))
	spares = [f"{d.spare_name or d.spare} x {flt(d.used_qty or d.qty):g}" for d in job.spares if flt(d.used_qty or d.qty)]
	if spares:
		lines.append(_("Spares: {0}").format(", ".join(spares)))
	if job.rejection_reason:
		lines.append(_("Rejected: {0}").format(job.rejection_reason))
	count = frappe.db.get_value("Workshop Material", job.material, "repair_count")
	lines.append(_("Completed repairs: {0}").format(cint(count)))
	return "\n".join(lines)


@frappe.whitelist()
def get_summary(job):
	frappe.has_permission("Repair Job", "read", job, throw=True)
	return {"summary": job_summary(job), "item_code": frappe.db.get_value("Repair Job", job, "item_code"), "repair_type": frappe.db.get_value("Repair Job", job, "repair_type")}


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def previous_jobs(doctype, txt, searchfield, start, page_len, filters):
	"""The customer's earlier jobs for this part, newest first, without pieces that are still here."""
	frappe.has_permission("Repair Job", "read", throw=True)
	filters = frappe._dict(filters or {})
	conditions, values = "", {"txt": f"%{txt}%", "customer": filters.customer, "start": cint(start), "page_len": cint(page_len)}
	for field in ("item_code", "repair_type"):
		if filters.get(field):
			conditions += f" and (j.{field}=%({field})s or ifnull(j.{field},'')='')"
			values[field] = filters[field]
	return frappe.db.sql(f"""select j.name, concat_ws(', ', j.repair_type, j.item_code, j.hoerbiger_material_no, j.compressor_tag_no), j.status
		from `tabRepair Job` j join `tabWorkshop Material` m on m.name=j.material
		where j.customer=%(customer)s and j.status='Delivered' {conditions}
		and not exists (select 1 from `tabRepair Job` o where o.material=j.material and o.status not in ('Delivered','Cancelled'))
		and (j.name like %(txt)s or m.engraving_history like %(txt)s or j.item_code like %(txt)s or m.hoerbiger_material_no like %(txt)s
			or m.oem_material_no like %(txt)s or m.compressor_tag_no like %(txt)s)
		order by j.creation desc limit %(page_len)s offset %(start)s""", values)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def repair_projects(doctype, txt, searchfield, start, page_len, filters):
	from workshop_repair.project import project_prefix

	prefix = project_prefix().replace("%", r"\%").replace("_", r"\_")
	return frappe.get_list("Project", filters=[["name", "like", f"{prefix}%"], ["status", "=", "Open"]],
		or_filters=[["name", "like", f"%{txt}%"], ["project_name", "like", f"%{txt}%"], ["customer", "like", f"%{txt}%"]],
		fields=["name", "project_name", "customer"], order_by="creation desc", limit_start=cint(start), limit_page_length=cint(page_len), as_list=True)
