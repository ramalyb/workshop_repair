import frappe
from frappe import _
from frappe.model.document import Document


class RepairReportTemplate(Document):
	def validate(self):
		self.code = (self.code or "").strip().upper()
		other = frappe.db.get_value("Repair Report Template", {"code": self.code, "name": ["!=", self.name]})
		if other:
			frappe.throw(_("Short Code {0} is already used by {1}").format(self.code, other))
		seen = set()
		for row in self.get("items"):
			name = (row.section or "", row.label)
			if name in seen:
				frappe.throw(_("Row {0}: {1} is already in this section").format(row.idx, row.label))
			seen.add(name)
			if row.kind in ("Choice", "Ticks") and not (row.options or "").strip():
				frappe.throw(_("Row {0}: enter the options, one per line").format(row.idx))
			if row.kind == "Numbered" and not 0 < frappe.utils.cint(row.options) <= 40:
				frappe.throw(_("Row {0}: enter how many values, from 1 to 40").format(row.idx))
