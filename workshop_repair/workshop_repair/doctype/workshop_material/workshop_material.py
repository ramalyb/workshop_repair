import frappe
from frappe import _
from frappe.model.document import Document

from workshop_repair.details import FIELDS, apply_compressor, read_item


class WorkshopMaterial(Document):
	def validate(self):
		if self.compressor_model and self.compressor_make:
			make = frappe.db.get_value("Compressor Model", self.compressor_model, "make")
			if make and make != self.compressor_make:
				frappe.throw(_("Model {0} belongs to {1}, not {2}").format(self.compressor_model, make, self.compressor_make))

	def on_update(self):
		# Open jobs show the current details. Delivered jobs keep what was true at the time.
		for job in frappe.get_all("Repair Job", {"material": self.name, "status": ["not in", ["Delivered", "Cancelled"]]}, pluck="name"):
			frappe.db.set_value("Repair Job", job, {f: self.get(f) for f in (*FIELDS, "item_code", "repair_type")})

	def fill_details(self, compressor=None):
		"""Fill empty fields from the item description. A chosen machine replaces the list of machines."""
		if not self.item_code:
			return False
		data = read_item(self.item_code)
		values = {k: v for k, v in data["values"].items() if not self.get(k)}
		apply_compressor(values, compressor, data["compressors"], data["values"])
		values = {k: v for k, v in values.items() if self.get(k) != v}
		self.update(values)
		return bool(values)

	def set_engraving(self, number, old_engraving=None):
		self.previous_job_no = self.engraved_job_no or old_engraving
		history = [n for n in (self.engraving_history or "").split(", ") if n]
		for value in (self.previous_job_no, number):
			if value and value not in history:
				history.append(value)
		self.engraved_job_no, self.engraving_history = number, ", ".join(history)

	def undo_engraving(self, number):
		"""Take back a number when its receiving is cancelled."""
		history = [n for n in (self.engraving_history or "").split(", ") if n and n != number]
		self.engraving_history = ", ".join(history)
		self.engraved_job_no = history[-1] if history else None
		self.previous_job_no = history[-2] if len(history) > 1 else None


def refresh_material(name, exclude=None):
	"""Recount repairs and set the status from the material's repair jobs."""
	if not name or not frappe.db.exists("Workshop Material", name):
		return
	jobs = frappe.get_all(
		"Repair Job",
		filters={"material": name, "status": ["!=", "Cancelled"], "name": ["!=", exclude or ""]},
		fields=["name", "status", "customer_decision"],
		order_by="creation desc, job_index desc",
	)
	status = "Not Received"
	working = [j for j in jobs if j.status != "Delivered"]
	if working:
		started = working[0].status != "Inspection" or frappe.db.exists("Task", {"wr_repair_job": working[0].name, "status": ["in", ["Working", "Completed"]], "wr_on_receiving": 0})
		status = "In Workshop" if started else "Received"
	elif jobs:
		status = "Rejected" if jobs[0].customer_decision == "Declined" else "Returned"
	frappe.db.set_value("Workshop Material", name, {
		"status": status,
		"repair_count": len([j for j in jobs if j.status == "Delivered" and j.customer_decision != "Declined"]),
		"last_repair_job": jobs[0].name if jobs else None,
	})
