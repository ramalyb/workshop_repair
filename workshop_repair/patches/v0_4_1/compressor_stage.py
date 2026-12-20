import frappe


def execute():
	"""The item's stage is the compressor's stage. Call the list that, so it is not mistaken for the repair stages."""
	if frappe.db.exists("DocType", "Workshop Stage") and not frappe.db.exists("DocType", "Compressor Stage"):
		frappe.rename_doc("DocType", "Workshop Stage", "Compressor Stage", force=True)
		frappe.clear_cache()
