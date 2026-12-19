frappe.query_reports["Repair Job Profitability"] = {
	filters: [
		{ fieldname: "project", label: __("Project"), fieldtype: "Link", options: "Project" },
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "repair_type", label: __("Repair Type"), fieldtype: "Link", options: "Repair Type" },
		{ fieldname: "from_date", label: __("Created From"), fieldtype: "Date" },
	],
};
