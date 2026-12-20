import frappe
from frappe import _
from frappe.model.document import Document


class RepairReport(Document):
	def autoname(self):
		self.name = f"{self.repair_job}-{frappe.get_cached_value('Repair Report Template', self.template, 'code')}"

	def validate(self):
		self.project, self.customer, self.item_code = frappe.db.get_value("Repair Job", self.repair_job, ["project", "customer", "item_code"])
		other = frappe.db.exists("Repair Report", {"repair_job": self.repair_job, "template": self.template, "name": ["!=", self.name]})
		if other:
			frappe.throw(_("{0} already exists").format(other))

	def on_update(self):
		from workshop_repair.workshop_repair.doctype.repair_job.repair_job import refresh_job

		refresh_job(self.repair_job)

	def on_trash(self):
		if self.status == "Approved" and not self.flags.from_job:
			frappe.throw(_("An approved report cannot be deleted. Reopen it first."))
