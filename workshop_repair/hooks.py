app_name = "workshop_repair"
app_title = "Workshop Repair"
app_publisher = "Workshop Repair Contributors"
app_description = "Workshop repair jobs, technician tasks and spares on top of ERPNext Projects"
app_email = "dev@example.com"
app_license = "mit"
required_apps = ["erpnext"]

app_include_js = ["/assets/workshop_repair/js/workshop_details.js", "/assets/workshop_repair/js/repair_report.js"]

extend_bootinfo = "workshop_repair.events.boot"

app_include_css = "/assets/workshop_repair/css/workshop.css"

doctype_js = {"Project": "public/js/project.js", "Quotation": "public/js/quotation.js"}
doctype_list_js = {"Item": "public/js/item_list.js"}

override_doctype_dashboards = {"Project": "workshop_repair.events.project_dashboard"}

jinja = {"methods": ["workshop_repair.events.material_qr", "workshop_repair.reports.repair_report_html"]}

_sales = {
	"on_update": "workshop_repair.events.sync_jobs",
	"on_submit": "workshop_repair.events.sync_jobs",
	"on_cancel": "workshop_repair.events.sync_jobs",
	"on_trash": "workshop_repair.events.sync_jobs_after_delete",
}

doc_events = {
	"Item": {"validate": "workshop_repair.kits.validate_item"},
	"Project": {"validate": "workshop_repair.events.project_validate"},
	"Task": {"on_update": "workshop_repair.events.task_on_update"},
	"Quotation": {**_sales, "on_submit": ["workshop_repair.events.sync_jobs", "workshop_repair.reports.quotation_on_submit"]},
	"Sales Order": {
		**_sales,
		"validate": "workshop_repair.events.sales_order_validate",
		"on_submit": "workshop_repair.events.sales_order_on_submit",
		"on_cancel": "workshop_repair.events.sales_order_on_cancel",
	},
	"Delivery Note": {
		**_sales,
		"validate": "workshop_repair.events.one_job_once",
		"on_submit": ["workshop_repair.goods.delivery_note_on_submit", "workshop_repair.events.sync_jobs"],
		"on_cancel": ["workshop_repair.goods.delivery_note_on_cancel", "workshop_repair.events.sync_jobs"],
	},
	"Sales Invoice": {**_sales, "validate": "workshop_repair.events.one_job_once"},
	"Stock Entry": {**_sales, "before_cancel": "workshop_repair.goods.stock_entry_before_cancel"},
	"Purchase Receipt": _sales,
	"Purchase Invoice": _sales,
	"Timesheet": _sales,
}

scheduler_events = {"hourly": ["workshop_repair.events.refresh_waiting_jobs"]}

after_install = "workshop_repair.install.after_install"
after_migrate = "workshop_repair.install.after_migrate"
before_uninstall = "workshop_repair.install.before_uninstall"
