frappe.ui.form.on("Workshop Repair Settings", {
	setup(frm) {
		["customer_goods_warehouse", "spares_warehouse"].forEach((f) =>
			frm.set_query(f, () => ({ filters: { is_group: 0, ...(frm.doc.default_company ? { company: frm.doc.default_company } : {}) } }))
		);
	},
	refresh(frm) {
		frm.add_custom_button(__("Find Makes and Models in Items"), () => find_makes());
		frm.add_custom_button(__("Fill Details on Existing Materials"), async () => {
			const { message } = await frappe.call({ method: "workshop_repair.details.fill_existing", type: "POST", freeze: true });
			frappe.msgprint(__("{0} materials updated", [message || 0]));
		});
	},
});

async function find_makes() {
	const { message } = await frappe.call({ method: "workshop_repair.details.scan_items", freeze: true });
	const { makes, models, stages } = message;
	if (!makes.length && !models.length && !stages.length) {
		frappe.msgprint(__("Nothing new found in the item descriptions"));
		return;
	}
	const check = (fieldname, label, options) => ({ fieldname, label, fieldtype: "MultiCheck", columns: 2, options });
	const dialog = new frappe.ui.Dialog({
		title: __("Found in item descriptions"),
		size: "large",
		fields: [
			{ fieldtype: "HTML", options: `<p>${__("Untick spelling mistakes and duplicates before adding.")}</p>` },
			...(makes.length ? [check("makes", __("Compressor Makes"), makes.map((m) => ({ label: m, value: m, checked: 1 })))] : []),
			...(models.length ? [check("models", __("Compressor Models"), models.map((m, i) => ({ label: `${m.model} (${m.make})`, value: String(i), checked: 1 })))] : []),
			...(stages.length ? [check("stages", __("Stages"), stages.map((m) => ({ label: m, value: m, checked: 0 })))] : []),
		],
		primary_action_label: __("Add Ticked"),
		async primary_action() {
			const v = (f) => (dialog.fields_dict[f] ? dialog.fields_dict[f].get_checked_options() : []);
			const r = await frappe.call({
				method: "workshop_repair.details.add_scanned", type: "POST", freeze: true,
				args: { makes: JSON.stringify(v("makes")), stages: JSON.stringify(v("stages")), models: JSON.stringify(v("models").map((i) => models[i])) },
			});
			dialog.hide();
			frappe.show_alert({ message: __("{0} added", [r.message]), indicator: "green" });
		},
	});
	dialog.show();
}
