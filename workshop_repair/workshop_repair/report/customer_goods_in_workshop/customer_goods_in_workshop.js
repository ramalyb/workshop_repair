frappe.query_reports["Customer Goods in Workshop"] = {
	filters: [
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "project", label: __("Project"), fieldtype: "Link", options: "Project" },
		{ fieldname: "repair_type", label: __("Repair Type"), fieldtype: "Link", options: "Repair Type" },
		{ fieldname: "stage", label: __("Compressor Stage"), fieldtype: "Link", options: "Compressor Stage" },
		{ fieldname: "compressor_make", label: __("Compressor Make"), fieldtype: "Link", options: "Compressor Make" },
	],
};
