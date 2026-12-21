import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, getdate

from workshop_repair import kits, reports
from workshop_repair.details import FIELDS
from workshop_repair.workshop_repair.doctype.workshop_material.workshop_material import refresh_material

CLOSED_TASK = ("Completed", "Cancelled")


class RepairJob(Document):
	def autoname(self):
		from workshop_repair.project import ensure_job_no, next_index

		job_no = ensure_job_no(self.project)
		self.job_index = self.job_index or next_index(self.project)
		self.name = f"{job_no}-{self.job_index:02d}"

	def before_insert(self):
		if not self.flags.from_receiving:
			frappe.throw(_("Use Material Receiving to create repair jobs"))
		self.set_from_material()
		template = frappe.get_cached_doc("Repair Type", self.repair_type)
		self.labour_charge = self.labour_charge or template.labour_charge
		self.unrepaired_charge = self.unrepaired_charge or template.unrepaired_charge
		if not self.spares and self.item_code:
			# Every spare of the part number is listed with what is fitted. Standard ones are quoted at that quantity.
			for row in frappe.get_doc("Item", self.item_code).get("wr_spares") or []:
				installed = 1 if kits.kit_info(row.spare)[0] else flt(row.qty)
				self.append("spares", {"spare": row.spare, "spare_type": row.spare_type, "installed_qty": installed, "qty": installed if row.spare_type == "Standard" else 0})

	def set_from_material(self):
		material = frappe.get_cached_doc("Workshop Material", self.material)
		self.repair_type, self.item_code, self.previous_job_no = material.repair_type, material.item_code, material.previous_job_no
		self.update({field: material.get(field) for field in FIELDS})
		self.customer, self.company = frappe.db.get_value("Project", self.project, ["customer", "company"])
		if self.customer != material.customer:
			frappe.throw(_("Material {0} belongs to {1}, but the project is for {2}").format(material.engraved_job_no or material.name, material.customer, self.customer or _("no customer")))
		busy = frappe.db.get_value("Repair Job", {"material": self.material, "status": ["not in", ["Delivered", "Cancelled"]], "name": ["!=", self.name or ""]})
		if busy:
			frappe.throw(_("{0} {1} is still open on job {2}").format(self.repair_type, material.engraved_job_no or material.name, busy))

	def validate(self):
		self.check_installed()
		self.mark_unquoted_extras()
		self.lock_ordered_spares()
		self.set_links()
		self.set_prices()
		self.set_issued_qty()
		self.set_costs()
		self.set_status()

	def after_insert(self):
		self.create_tasks()

	def on_update(self):
		self.save_installed()
		before = self.get_doc_before_save()
		if before and before.technician != self.technician:
			for task in frappe.get_all("Task", {"wr_repair_job": self.name, "status": ["not in", CLOSED_TASK]}, ["name", "wr_technician", "wr_started_at"]):
				if not task.wr_started_at and task.wr_technician in (None, "", before.technician):
					frappe.db.set_value("Task", task.name, "wr_technician", self.technician)
		if before and before.status != self.status:
			# Change tracking is off because the timeline would show prices to technicians
			self.add_comment("Info", _("changed status from {0} to {1}").format(_(before.status), _(self.status)))
		refresh_material(self.material)

	def on_trash(self):
		for report in frappe.get_all("Repair Report", {"repair_job": self.name}, pluck="name"):
			frappe.delete_doc("Repair Report", report, ignore_permissions=True, force=True, flags=frappe._dict(from_job=True))
		for task in frappe.get_all("Task", {"wr_repair_job": self.name}, pluck="name"):
			frappe.delete_doc("Task", task, ignore_permissions=True)
		refresh_material(self.material, exclude=self.name)

	# ---- tasks

	def create_tasks(self):
		project_end = frappe.db.get_value("Project", self.project, "expected_end_date")
		end = self.due_date if self.due_date and (not project_end or getdate(self.due_date) <= getdate(project_end)) else None
		for i, row in enumerate(frappe.get_cached_doc("Repair Type", self.repair_type).tasks, 1):
			frappe.get_doc({
				"doctype": "Task",
				"subject": f"{self.name}: {row.task_name}",
				"project": self.project,
				"company": self.company,
				"exp_end_date": end,
				"expected_time": row.expected_hours,
				"wr_repair_job": self.name,
				"wr_stage": row.stage,
				"wr_sequence": i,
				"wr_technician": self.technician,
				"wr_report": row.report,
				"wr_report_section": row.report_section,
				"wr_skippable": row.skippable,
				"wr_on_receiving": row.on_receiving,
				**({"status": "Completed", "completed_on": getdate(), "completed_by": frappe.session.user} if row.on_receiving else {}),
			}).insert(ignore_permissions=True)

	def get_tasks(self):
		return frappe.get_all(
			"Task",
			filters={"wr_repair_job": self.name},
			fields=["name", "subject", "status", "wr_stage", "wr_sequence", "wr_technician", "wr_started_at", "wr_report", "wr_report_section", "wr_skippable", "wr_skip_reason", "wr_on_receiving"],
			order_by="wr_sequence, creation",
		) if self.name else []

	# ---- prices

	def check_installed(self):
		"""Installed quantities are kept per part number, so only a supervisor may change them."""
		before = self.get_doc_before_save()
		old = {d.name: flt(d.installed_qty) for d in before.spares} if before else {}
		listed = {r.spare: flt(r.qty) for r in frappe.get_doc("Item", self.item_code).get("wr_spares") or []} if self.item_code else {}
		self.flags.installed_changes = []
		for row in self.spares:
			if kits.kit_info(row.spare)[0] and flt(row.installed_qty) > 1:
				row.installed_qty = 1
			if row.name not in old and not flt(row.installed_qty):
				# A new row takes what is fitted from the part number's list
				row.installed_qty = 1 if listed.get(row.spare) and kits.kit_info(row.spare)[0] else listed.get(row.spare, 0)
			if row.name in old and old[row.name] > 0 and flt(row.installed_qty) <= 0:
				frappe.throw(_("Row {0}: the installed quantity of {1} cannot be zero").format(row.idx, row.spare_name or row.spare))
			if flt(row.installed_qty) <= 0:
				# A spare that is not on the part number's list yet: at least what is quoted or used
				row.installed_qty = 1 if kits.kit_info(row.spare)[0] else max(1, flt(row.qty), flt(row.used_qty))
				if row.name not in old:
					continue
			was = old[row.name] if row.name in old else listed.get(row.spare, 0)
			if flt(row.installed_qty) != was and not self.flags.from_receiving:
				if not can_change_installed():
					frappe.throw(_("Row {0}: only a Workshop Supervisor can change the installed quantity of {1}").format(row.idx, row.spare_name or row.spare))
				if flt(row.installed_qty) > 0:
					self.flags.installed_changes.append(row)
		over = []
		for spare in dict.fromkeys(r.spare for r in self.spares):
			rows = [r for r in self.spares if r.spare == spare]
			installed = max(flt(r.installed_qty) for r in rows)
			if not installed:
				continue
			for label, qty in ((_("Quoted"), sum(flt(r.qty) for r in rows if not r.is_extra or r.approved)), (_("Used"), sum(flt(r.used_qty) for r in rows))):
				if qty > installed:
					over.append(_("{0}: {1} {2}, but only {3} installed").format(rows[0].spare_name or spare, label, f"{qty:g}", f"{installed:g}"))
		if over:
			if frappe.db.get_single_value("Workshop Repair Settings", "over_installed") == "Block":
				frappe.throw("<br>".join(map(frappe.utils.escape_html, over)), title=_("More than installed"))
			frappe.msgprint([frappe.utils.escape_html(m) for m in over], title=_("More than installed"), indicator="orange", as_list=True)

	def save_installed(self):
		"""Keep a supervisor's installed quantity on the part number for the next piece."""
		changes = self.flags.installed_changes or []
		if not changes or not self.item_code:
			return
		item = frappe.get_doc("Item", self.item_code)
		for row in changes:
			listed = next((r for r in item.get("wr_spares") if r.spare == row.spare), None)
			if listed:
				listed.qty = row.installed_qty
			else:
				item.append("wr_spares", {"spare": row.spare, "qty": row.installed_qty, "spare_type": row.spare_type or "Occasional"})
		item.flags.ignore_permissions = True
		item.save()
		self.flags.installed_changes = []

	def mark_unquoted_extras(self):
		"""A listed spare used after the order without being quoted is an extra the customer must approve."""
		if not self.sales_order:
			return
		for row in self.spares:
			if not flt(row.qty) and flt(row.used_qty) and not row.is_extra:
				row.is_extra, row.approved = 1, 0

	def lock_ordered_spares(self):
		"""What the customer ordered stays fixed. Anything new is an extra that needs approval."""
		before = self.get_doc_before_save()
		if not before or not before.sales_order:
			return
		old = {d.name: d for d in before.spares}
		for row in self.spares:
			prev = old.pop(row.name, None)
			if not prev:
				row.is_extra, row.approved = 1, 0
			elif (not prev.is_extra or prev.approved) and (prev.spare != row.spare or flt(prev.qty) != flt(row.qty) or flt(prev.rate) != flt(row.rate)):
				frappe.throw(_("Row {0}: {1} is already on the sales order. Add a new row for extra spares.").format(row.idx, prev.spare))
		for prev in old.values():
			if not prev.is_extra or prev.approved:
				frappe.throw(_("{0} is already on the sales order and cannot be removed").format(prev.spare))

	def set_prices(self):
		for row in self.spares:
			if not row.spare_name:
				row.spare_name = frappe.get_cached_value("Item", row.spare, "item_name")
			ordered = self.sales_order and (not row.is_extra or row.approved)
			if not flt(row.rate) and not ordered:
				row.rate = get_spare_price(row.spare)
			row.amount = flt(row.qty) * flt(row.rate)
		self.spares_total = sum(flt(d.amount) for d in self.spares)
		self.unit_price = flt(self.labour_charge) + self.spares_total

	def pending_extras(self):
		return [d for d in self.spares if d.is_extra and not d.approved and flt(d.qty)]

	# ---- links, stock and cost

	def set_links(self):
		exclude = self.flags.exclude_doc
		self.quotation = find_document("Quotation", self.name, exclude, "p.docstatus<2 and p.status!='Lost' and ifnull(p.wr_is_extra,0)=0")
		self.extra_quotation = find_document("Quotation", self.name, exclude, "p.docstatus<2 and p.status!='Lost' and p.wr_is_extra=1")
		self.sales_order = find_document("Sales Order", self.name, exclude, "p.docstatus=1")
		for doctype, field in (("Delivery Note", "delivery_note"), ("Sales Invoice", "sales_invoice")):
			self.set(field, find_document(doctype, self.name, exclude, "p.docstatus=1 and p.is_return=0 and " + not_returned(doctype)))
		self.order_price = flt(frappe.db.get_value("Sales Order Item", {"parent": self.sales_order, "wr_repair_job": self.name}, "base_rate")) if self.sales_order else 0

	def set_issued_qty(self):
		done, _left = kits.allocate(self)
		for i, row in enumerate(self.spares):
			row.issued_qty = done.get(i, 0)

	def set_costs(self):
		def total(query):
			return flt(frappe.db.sql(query, self.name)[0][0])

		self.labour_cost = total("select sum(base_costing_amount) from `tabTimesheet Detail` where docstatus<2 and wr_repair_job=%s")
		self.spares_cost = total("""select sum(case when ifnull(d.s_warehouse,'')!='' and ifnull(d.t_warehouse,'')='' then d.amount
			when ifnull(d.t_warehouse,'')!='' and ifnull(d.s_warehouse,'')='' then -d.amount else 0 end)
			from `tabStock Entry Detail` d where d.docstatus=1 and d.wr_repair_job=%s""")
		self.other_cost = total("""select sum(d.base_net_amount) from `tabPurchase Invoice Item` d join `tabItem` i on i.name=d.item_code
			where d.docstatus=1 and i.is_stock_item=0 and d.wr_repair_job=%s""")
		self.total_cost = self.labour_cost + self.spares_cost + self.other_cost
		self.profit = (flt(self.order_price) or flt(self.unit_price)) - self.total_cost

	# ---- status

	def set_status(self):
		if self.sales_order and self.customer_decision == "Approved" and self.pending_extras():
			self.customer_decision = "Pending"
		self.status = self.get_status()

	def get_status(self):
		if self.status == "Cancelled":
			return "Cancelled"
		if self.delivery_note:
			return "Delivered"
		if self.customer_decision == "Declined":
			return "Return Unrepaired"
		if self.inspection_result == "Pending":
			return "Inspection"
		if self.customer_decision != "Approved":
			return "Waiting for Customer"
		open_tasks = [t for t in self.get_tasks() if t.status not in CLOSED_TASK]
		if not open_tasks:
			# Required reports must be complete before the piece can leave
			return "Testing" if reports.blocking_reports(self) else "Ready"
		if self.missing_spares():
			return "Waiting for Spares"
		return "Testing" if open_tasks[0].wr_stage == "Testing" else "Repair"

	def missing_spares(self):
		return [item for item, qty in kits.needs(self, waiting=True).items() if available_qty(item, self.name, self.company) < qty]

	def has_work(self):
		"""True once anything happened that cancelling the receiving would lose."""
		if self.status not in ("Inspection", "Cancelled") or self.inspection_result != "Pending" or any(flt(d.used_qty) for d in self.spares):
			return True
		if any((t.status in ("Working", "Completed") or t.wr_started_at or t.wr_skip_reason) and not t.wr_on_receiving for t in self.get_tasks()):
			return True
		if frappe.db.exists("Repair Report", {"repair_job": self.name}):
			return True
		return any(
			frappe.db.sql(f"select 1 from `tab{dt}` where wr_repair_job=%s and docstatus<2 limit 1", self.name)
			for dt in ("Quotation Item", "Sales Order Item", "Delivery Note Item", "Sales Invoice Item", "Purchase Order Item", "Purchase Receipt Item",
				"Purchase Invoice Item", "Stock Entry Detail", "Timesheet Detail")
		)

	def customer_description(self, extras=None, delivery=False):
		"""Printed under the item on quotations, orders, delivery notes and invoices."""
		esc = frappe.utils.escape_html
		title = _("{0} repair").format(esc(self.repair_type))
		if extras:
			title = _("Extra spares for {0}").format(title)
		lines = [f"<div><strong>{esc(self.name)}: {title}</strong></div>"]
		if self.item_code:
			lines.append(f"<div>{_('Part no')} {esc(self.item_code)}</div>")
		if delivery:
			details = [(_("Previous job no"), self.previous_job_no), (_("Type"), self.valve_type), (_("Compressor Stage"), self.stage),
				(_("Compressor"), " ".join(v for v in (self.compressor_make, self.compressor_model) if v)),
				(_("Compressor serial no"), self.compressor_serial_no), (_("Compressor tag no"), self.compressor_tag_no)]
			lines += [f"<div>{label}: {esc(value)}</div>" for label, value in details if value]
		if not extras and self.customer_decision == "Declined":
			lines.append(f"<div>{_('Returned unrepaired')}</div>")
			return "".join(lines)
		rows = extras or [d for d in self.spares if flt(d.qty) and (not d.is_extra or d.approved)]
		if rows:
			lines.append(f"<div>{_('Included spares:')}</div><ul>")
			lines += [f"<li>{esc(d.spare_name or d.spare)} ({esc(d.spare)}) x {flt(d.qty):g}</li>" for d in rows]
			lines.append("</ul>")
		return "".join(lines)


def refresh_job(name, exclude=None, **values):
	if not name or not frappe.db.exists("Repair Job", name):
		return
	job = frappe.get_doc("Repair Job", name)
	job.update(values)
	job.flags.exclude_doc = exclude
	job.flags.ignore_links = True
	job.save(ignore_permissions=True)
	return job


def find_document(doctype, job, exclude, condition):
	row = frappe.db.sql(
		f"""select p.name from `tab{doctype} Item` c join `tab{doctype}` p on p.name=c.parent
		where c.wr_repair_job=%s and p.name!=%s and {condition} order by p.creation desc limit 1""",
		(job, exclude or ""),
	)
	return row[0][0] if row else None


def not_returned(doctype):
	return f"""not exists (select 1 from `tab{doctype}` r join `tab{doctype} Item` ri on ri.parent=r.name
		where r.docstatus=1 and r.is_return=1 and r.return_against=p.name and ri.wr_repair_job=c.wr_repair_job)"""


def issued_quantities(job, docstatus=(1,)):
	"""Net quantity issued per spare. A material receipt against the job counts as a return."""
	rows = frappe.db.sql(
		"""select item_code, sum(case when ifnull(s_warehouse,'')!='' and ifnull(t_warehouse,'')='' then transfer_qty
		when ifnull(t_warehouse,'')!='' and ifnull(s_warehouse,'')='' then -transfer_qty else 0 end)
		from `tabStock Entry Detail` where wr_repair_job=%s and docstatus in %s group by item_code""",
		(job, tuple(docstatus)),
	)
	return {item: flt(qty) for item, qty in rows}


def is_stock_item(item):
	return cint(frappe.get_cached_value("Item", item, "is_stock_item"))


def stock_qty(item, company=None):
	warehouse = frappe.db.get_single_value("Workshop Repair Settings", "spares_warehouse")
	if warehouse:
		return flt(frappe.db.get_value("Bin", {"item_code": item, "warehouse": warehouse}, "actual_qty"))
	return flt(frappe.db.sql(
		"select sum(b.actual_qty) from tabBin b join tabWarehouse w on w.name=b.warehouse where b.item_code=%s and (w.company=%s or %s is null)",
		(item, company, company))[0][0])


def reserved_qty(item):
	"""Spares received on a purchase for a specific open job stay reserved for that job until issued."""
	rows = frappe.db.sql(
		"""select x.job, sum(x.qty) from (
			select d.wr_repair_job as job, d.stock_qty as qty from `tabPurchase Receipt Item` d where d.docstatus=1 and d.item_code=%(item)s
			union all
			select d.wr_repair_job, d.stock_qty from `tabPurchase Invoice Item` d join `tabPurchase Invoice` p on p.name=d.parent
			where d.docstatus=1 and p.update_stock=1 and d.item_code=%(item)s
		) x join `tabRepair Job` j on j.name=x.job where j.status not in ('Delivered', 'Cancelled') group by x.job""",
		{"item": item},
	)
	out = {}
	for job, qty in rows:
		left = flt(qty) - issued_quantities(job).get(item, 0)
		if left > 0:
			out[job] = left
	return out


def available_qty(item, job, company=None):
	reserved = reserved_qty(item)
	return reserved.get(job, 0) + max(stock_qty(item, company) - sum(reserved.values()), 0)


def get_spare_price(item):
	settings = frappe.get_cached_doc("Workshop Repair Settings")
	price_list = settings.price_list or frappe.db.get_single_value("Selling Settings", "selling_price_list")
	today = frappe.utils.today()
	price = frappe.db.sql(
		"""select price_list_rate from `tabItem Price` where item_code=%s and price_list=%s and selling=1 and ifnull(customer,'')=''
		and (valid_from is null or valid_from<=%s) and (valid_upto is null or valid_upto>=%s) order by valid_from desc limit 1""",
		(item, price_list, today, today),
	)
	if price:
		return flt(price[0][0])
	kind, contents = kits.kit_info(item)
	if kind == kits.MADE:
		return flt(sum(get_spare_price(spare) * qty for spare, _name, qty in contents), 2)
	cost = flt(frappe.db.sql("select max(valuation_rate) from tabBin where item_code=%s and actual_qty>0", item)[0][0])
	if not cost:
		cost = flt(frappe.db.get_value("Item", item, "last_purchase_rate"))
	return flt(cost * (1 + flt(settings.spares_markup) / 100), 2)


def can_change_installed():
	return bool({"Workshop Supervisor", "System Manager"} & set(frappe.get_roles()))
