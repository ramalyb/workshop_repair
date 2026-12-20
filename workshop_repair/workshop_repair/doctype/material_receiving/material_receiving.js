const MR = "workshop_repair.workshop_repair.doctype.material_receiving.material_receiving.";

frappe.ui.form.on("Material Receiving", {
	setup(frm) {
		frm.set_query("project", () => ({ query: MR + "repair_projects" }));
		frm.set_query("previous_job", "items", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			return { query: MR + "previous_jobs", filters: { customer: doc.customer, item_code: row.item_code || "", repair_type: row.repair_type || "" } };
		});
		const field = frm.fields_dict.items.grid.get_field("compressor");
		field.get_query = (doc, cdt, cdn) => ({ query: "workshop_repair.details.compressor_options", params: { item_code: (locals[cdt]?.[cdn] || {}).item_code || "" } });
	},
	onload(frm) {
		if (frm.is_new() && frm.doc.project) frm.trigger("project");
		if (frm.is_new() && (frm.doc.items || []).length === 1 && !frm.doc.items[0].repair_type) frm.clear_table("items");
	},
	refresh(frm) {
		if (frm.doc.docstatus === 0) {
			frm.add_custom_button(__("Add Pieces"), () => add_pieces(frm)).addClass("btn-primary");
			if (!frm.doc.items?.length) frm.set_intro(__("Choose the project, then use Add Pieces. Job numbers to engrave are given when you submit."));
		}
		if (frm.doc.docstatus === 1) {
			const numbers = frm.doc.items.map((r) => r.engraved_job_no);
			frm.set_intro(__("Engrave: {0}", [numbers.length > 1 ? `${numbers[0]} ${__("to")} ${numbers[numbers.length - 1]}` : numbers[0]]), "blue");
			frm.add_custom_button(__("Open Project"), () => frappe.set_route("Form", "Project", frm.doc.project));
		}
	},
	async project(frm) {
		if (!frm.doc.project) return;
		const { message } = await frappe.db.get_value("Project", frm.doc.project, ["customer", "company"]);
		await frm.set_value({ customer: message?.customer, company: message?.company });
		if (!message?.customer) frappe.msgprint(__("Set the customer on project {0} first", [frm.doc.project]));
	},
});

frappe.ui.form.on("Material Receiving Item", {
	async item_code(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.item_code) return;
		const { compressors } = await workshop_repair.item_details(row.item_code);
		if (compressors.length === 1) frappe.model.set_value(cdt, cdn, "compressor", compressors[0]);
		else if (row.compressor && !compressors.includes(row.compressor)) frappe.model.set_value(cdt, cdn, "compressor", "");
	},
	async previous_job(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.previous_job) {
			frappe.model.set_value(cdt, cdn, "previous_summary", "");
			return;
		}
		const { message } = await frappe.call(MR + "get_summary", { job: row.previous_job });
		await frappe.model.set_value(cdt, cdn, { previous_summary: message.summary, repair_type: row.repair_type || message.repair_type });
		if (!row.item_code && message.item_code) frappe.model.set_value(cdt, cdn, "item_code", message.item_code);
		frappe.show_alert({ message: frappe.utils.escape_html(message.summary).replace(/\n/g, "<br>"), indicator: "blue" }, 10);
	},
});

function add_pieces(frm) {
	if (!frm.doc.project) {
		frappe.msgprint(__("Choose the project first"));
		return;
	}
	const dialog = new frappe.ui.Dialog({
		title: __("Add Pieces"),
		fields: [
			{ fieldname: "repair_type", label: __("Repair Type"), fieldtype: "Link", options: "Repair Type", reqd: 1 },
			{ fieldname: "item_code", label: __("Part No"), fieldtype: "Link", options: "Item", description: __("Leave empty if unknown") },
			{ fieldname: "qty", label: __("How many pieces"), fieldtype: "Int", default: 1, reqd: 1 },
		],
		primary_action_label: __("Add"),
		async primary_action({ repair_type, item_code, qty }) {
			if (qty < 1 || (frm.doc.items || []).length + qty > 100) {
				frappe.msgprint(__("Receive between 1 and 100 pieces at a time"));
				return;
			}
			dialog.hide();
			const compressors = item_code ? (await workshop_repair.item_details(item_code)).compressors : [];
			for (let i = 0; i < qty; i++) {
				Object.assign(frm.add_child("items"), { repair_type, item_code, compressor: compressors.length === 1 ? compressors[0] : "" });
			}
			frm.refresh_field("items");
			frm.set_intro("");
			frm.dirty();
			if (compressors.length > 1) frappe.show_alert({ message: __("This part fits {0} compressors. Choose one on each row.", [compressors.length]), indicator: "orange" }, 8);
		},
	});
	dialog.show();
}
