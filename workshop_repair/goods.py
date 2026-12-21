"""Moves customers' pieces in and out of the Customer Goods Warehouse, always at zero value."""

import frappe
from frappe import _
from frappe.utils import cint


def goods_warehouse(company):
	warehouse = frappe.db.get_single_value("Workshop Repair Settings", "customer_goods_warehouse")
	if not warehouse:
		frappe.throw(_("Set the Customer Goods Warehouse in {0} first").format(frappe.utils.get_link_to_form("Workshop Repair Settings", "Workshop Repair Settings")))
	if frappe.get_cached_value("Warehouse", warehouse, "company") != company:
		frappe.throw(_("Customer Goods Warehouse {0} does not belong to {1}").format(warehouse, company))
	return warehouse


def serials_enabled():
	"""Version 16 can switch serial numbers off for the whole site. Then only quantities are tracked in stock."""
	field = "enable_serial_and_batch_no_for_item"
	if not frappe.get_meta("Stock Settings").has_field(field):
		return 1
	return cint(frappe.db.get_single_value("Stock Settings", field))


def goods_item(repair_type):
	"""The stock item that stands for customers' pieces of this type. Created once, on first use."""
	item = frappe.db.get_value("Repair Type", repair_type, "customer_item")
	if item:
		flags = frappe.get_cached_value("Item", item, ["is_stock_item", "has_serial_no", "has_batch_no"], as_dict=True)
		if not flags.is_stock_item or flags.has_batch_no:
			frappe.throw(_("Customer Goods Item {0} must be a stock item without batches").format(item))
		return item
	name = f"Customer {repair_type}"
	existing = frappe.db.get_value("Item", name, ["item_group", "is_stock_item"], as_dict=True)
	if existing and existing.item_group == "Customer Goods" and existing.is_stock_item:
		frappe.db.set_value("Repair Type", repair_type, "customer_item", name)
		return name
	if existing:
		frappe.throw(_("Item {0} already exists. Set it as Customer Goods Item on Repair Type {1} if it is meant for customers' pieces.").format(name, repair_type))
	if not frappe.db.exists("Item Group", "Customer Goods"):
		root = frappe.db.get_value("Item Group", {"parent_item_group": ["in", ["", None]], "is_group": 1}) or "All Item Groups"
		frappe.get_doc({"doctype": "Item Group", "item_group_name": "Customer Goods", "parent_item_group": root}).insert(ignore_permissions=True)
	doc = frappe.get_doc({
		"doctype": "Item", "item_code": name, "item_name": name, "item_group": "Customer Goods", "stock_uom": goods_uom(),
		"description": _("Belongs to the customer. Kept at zero value while it is being repaired."),
		"is_stock_item": 1, "has_serial_no": serials_enabled(), "is_sales_item": 0, "is_purchase_item": 0, "include_item_in_manufacturing": 0,
	})
	doc.flags.ignore_mandatory = True
	doc.insert(ignore_permissions=True)
	frappe.db.set_value("Repair Type", repair_type, "customer_item", doc.name)
	frappe.clear_document_cache("Repair Type", repair_type)
	return doc.name


def goods_uom():
	"""The unit set in Workshop Repair Settings, else the site's default stock unit."""
	uom = frappe.db.get_single_value("Workshop Repair Settings", "goods_uom") or frappe.db.get_single_value("Stock Settings", "stock_uom")
	if not uom or not frappe.db.exists("UOM", uom):
		uom = next((u for u in ("Nos", "Nos.", "Unit", "Pcs", "PCS", "EA") if frappe.db.exists("UOM", u)), None)
	if not uom:
		frappe.throw(_("Set the Customer Goods UOM in Workshop Repair Settings"))
	return uom


def move(rows, direction, company, project, date, remarks, delivery_note=None):
	"""rows: (item, engraved number, warehouse). Returns the submitted Stock Entry."""
	purpose = "Material Receipt" if direction == "in" else "Material Issue"
	entry = frappe.new_doc("Stock Entry")
	entry.update({
		"stock_entry_type": purpose, "purpose": purpose, "company": company, "project": project, "remarks": remarks, "wr_delivery_note": delivery_note, "wr_customer_goods": 1,
	})
	if date and str(date) != frappe.utils.today():
		entry.update({"set_posting_time": 1, "posting_date": date, "posting_time": "23:59:00" if direction == "out" else "00:00:01"})
	grouped = {}
	for item, number, warehouse in rows:
		grouped.setdefault((item, warehouse), []).append(number)
	for (item, warehouse), numbers in grouped.items():
		serials, uom = frappe.get_cached_value("Item", item, ["has_serial_no", "stock_uom"])
		entry.append("items", {
			"item_code": item, "qty": len(numbers), "t_warehouse" if direction == "in" else "s_warehouse": warehouse,
			"uom": uom, "stock_uom": uom, "conversion_factor": 1, "use_serial_batch_fields": 1, "serial_no": "\n".join(numbers) if serials else None,
			"basic_rate": 0, "allow_zero_valuation_rate": 1, "project": project,
		})
	entry.flags.ignore_permissions = True
	entry.insert()
	entry.submit()
	return entry.name


def cancel_entry(name):
	entry = frappe.get_doc("Stock Entry", name)
	if entry.docstatus == 1:
		entry.flags.ignore_permissions = True
		entry.flags.from_workshop = True
		entry.cancel()


# ---- document events


def delivery_note_on_submit(doc, method=None):
	names = [r.get("wr_repair_job") for r in doc.items if r.get("wr_repair_job")]
	jobs = frappe.get_all("Repair Job", {"name": ["in", names or [""]], "receiving": ["is", "set"]}, ["name", "goods_item", "goods_warehouse", "project"])
	if not jobs:
		return
	direction = "in" if doc.is_return else "out"
	if doc.is_return:
		# Only pieces whose goods really left with the original delivery note come back
		left = frappe.db.exists("Stock Entry", {"wr_delivery_note": doc.return_against, "docstatus": 1})
		if not left:
			return
	move([(j.goods_item, j.name, j.goods_warehouse) for j in jobs], direction, doc.company, jobs[0].project, doc.posting_date,
		_("Customer goods for {0}").format(doc.name), doc.name)


def delivery_note_on_cancel(doc, method=None):
	for name in frappe.get_all("Stock Entry", {"wr_delivery_note": doc.name, "docstatus": 1}, pluck="name"):
		cancel_entry(name)


def stock_entry_before_cancel(doc, method=None):
	if doc.get("wr_customer_goods") and not doc.flags.from_workshop:
		frappe.throw(_("This entry was made by Material Receiving or a Delivery Note. Cancel that document instead."))
