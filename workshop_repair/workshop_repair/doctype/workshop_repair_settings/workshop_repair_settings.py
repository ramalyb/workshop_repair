import frappe
from frappe import _
from frappe.model.document import Document


class WorkshopRepairSettings(Document):
	def validate(self):
		self.project_prefix = (self.project_prefix or "").strip().strip("-")
		if self.customer_goods_warehouse and self.customer_goods_warehouse == self.spares_warehouse:
			frappe.throw(_("The Customer Goods Warehouse must be different from the Spares Warehouse"))
		for field in ("customer_goods_warehouse", "spares_warehouse"):
			if self.get(field) and frappe.db.get_value("Warehouse", self.get(field), "is_group"):
				frappe.throw(_("{0} is a group. Choose a warehouse inside it.").format(self.get(field)))

	def on_update(self):
		# The prefix is sent to the browser when the desk loads
		frappe.clear_cache()
