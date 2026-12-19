import frappe
from frappe import _
from frappe.model.document import Document


class WorkshopMaterial(Document):
	def validate(self):
		self.serial_no = (self.serial_no or "").strip()
		duplicate = frappe.db.exists(
			"Workshop Material",
			{"serial_no": self.serial_no, "customer": self.customer, "repair_type": self.repair_type, "name": ["!=", self.name]},
		)
		if duplicate:
			frappe.throw(_("{0} {1} of {2} already exists as {3}").format(self.repair_type, self.serial_no, self.customer, duplicate))


def refresh_material(name, exclude=None):
	"""Recount repairs and set the status from the material's repair jobs."""
	if not name or not frappe.db.exists("Workshop Material", name):
		return
	jobs = frappe.get_all(
		"Repair Job",
		filters={"material": name, "status": ["!=", "Cancelled"], "name": ["!=", exclude or ""]},
		fields=["name", "status", "customer_decision"],
		order_by="creation desc",
	)
	status = "Returned"
	if any(j.status != "Delivered" for j in jobs):
		status = "In Workshop"
	elif jobs and jobs[0].customer_decision == "Declined":
		status = "Rejected"
	frappe.db.set_value("Workshop Material", name, {
		"status": status,
		"repair_count": len([j for j in jobs if j.status == "Delivered" and j.customer_decision != "Declined"]),
		"last_repair_job": jobs[0].name if jobs else None,
	})
