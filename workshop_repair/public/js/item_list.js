frappe.listview_settings.Item = frappe.listview_settings.Item || {};
(function () {
	const before = frappe.listview_settings.Item.onload;
	frappe.listview_settings.Item.onload = function (list) {
		before && before(list);
		if (frappe.user.has_role(["Workshop Supervisor", "Item Manager", "Stock Manager", "System Manager"]))
			list.page.add_inner_button(__("Upload Spares List"), () => frappe.set_route("upload-spares-list"));
	};
})();
