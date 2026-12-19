frappe.listview_settings["Repair Job"] = {
	get_indicator(doc) {
		const colors = { Ready: "green", "Return Unrepaired": "red", Delivered: "gray", Cancelled: "gray" };
		return [__(doc.status), colors[doc.status] || (doc.status.startsWith("Waiting") ? "orange" : "blue"), `status,=,${doc.status}`];
	},
};
