const WM_FIELDS = ["hoerbiger_material_no", "oem_material_no", "valve_type", "stage", "compressor_make", "compressor_model", "compressor_serial_no", "compressor_tag_no"];

frappe.ui.form.on("Workshop Material", {
	setup(frm) {
		frm.set_query("compressor_model", () => ({ filters: frm.doc.compressor_make ? { make: frm.doc.compressor_make } : {} }));
	},
	refresh(frm) {
		if (frm.doc.item_code && frm.perm[0]?.write) {
			frm.add_custom_button(__("Refresh from Description"), () => fill(frm, true));
			frm.add_custom_button(__("Choose Compressor"), () => choose(frm));
			if (frappe.model.can_write("Item")) frm.add_custom_button(__("Save to Part No"), () => save_to_part(frm));
		}
	},
	item_code(frm) {
		if (frm.doc.item_code) fill(frm, false);
	},
	compressor_make(frm) {
		if (!frm.doc.compressor_model) return;
		frappe.db.get_value("Compressor Model", frm.doc.compressor_model, "make").then((r) => {
			if (r.message?.make && frm.doc.compressor_make && r.message.make !== frm.doc.compressor_make) frm.set_value("compressor_model", null);
		});
	},
	compressor_model(frm) {
		if (!frm.doc.compressor_model || frm.doc.compressor_make) return;
		frappe.db.get_value("Compressor Model", frm.doc.compressor_model, "make").then((r) => r.message?.make && frm.set_value("compressor_make", r.message.make));
	},
});

async function fill(frm, replace) {
	const { values } = await workshop_repair.item_details(frm.doc.item_code);
	const changes = {};
	WM_FIELDS.forEach((f) => {
		// A machine already chosen from the list stays
		const machines = (values[f] || "").split(/[,;&]/).map((v) => v.trim());
		if (f.startsWith("compressor_") && machines.length > 1 && machines.includes(frm.doc[f])) return;
		if (values[f] && (replace || !frm.doc[f]) && frm.doc[f] !== values[f]) changes[f] = values[f];
	});
	// Make first, so choosing it does not clear the model
	if (changes.compressor_make) await frm.set_value("compressor_make", changes.compressor_make);
	await frm.set_value(changes);
	if (replace) {
		frappe.show_alert(Object.keys(changes).length ? { message: __("Details updated. Save to keep them."), indicator: "green" } : { message: __("Nothing to update"), indicator: "blue" });
	}
}

async function save_to_part(frm) {
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save this material first"));
		return;
	}
	const { message } = await frappe.call("workshop_repair.details.preview_save_to_item", { material: frm.doc.name });
	const esc = frappe.utils.escape_html;
	const part = esc(message.item_code);
	const kept = message.different.length
		? `<p style="margin-top:12px">${__("Part {0} already has a different value. These are not changed:", [part])}</p><ul>${message.different
				.map((d) => `<li>${d.label}: <b>${esc(d.item)}</b> (${__("this piece")}: ${esc(d.material)})</li>`)
				.join("")}</ul>`
		: "";
	if (!message.add.length) {
		frappe.msgprint({ title: __("Nothing to add"), message: kept || __("Part {0} already has all these details", [part]), indicator: "blue" });
		return;
	}
	const list = message.add.map((d) => `<li>${d.label}: <b>${esc(d.value)}</b></li>`).join("");
	frappe.confirm(`<p>${__("Add to the description of part {0}? Every new piece with this part number will load them.", [part])}</p><ul>${list}</ul>${kept}`, async () => {
		const r = await frappe.call({ method: "workshop_repair.details.save_to_item", type: "POST", args: { material: frm.doc.name }, freeze: true });
		frappe.show_alert({ message: __("{0} details added to part {1}", [r.message, part]), indicator: "green" });
	});
}

async function choose(frm) {
	const { compressors, values } = await workshop_repair.item_details(frm.doc.item_code);
	if (!compressors.length) {
		frappe.msgprint(__("The item description has no compressor serial or tag numbers"));
		return;
	}
	frappe.prompt({ fieldname: "compressor", label: __("This piece came from"), fieldtype: "Select", options: compressors.join("\n"), reqd: 1 }, ({ compressor }) => {
		if (compressor.includes(" / ")) {
			const [serial, tag] = compressor.split(" / ");
			frm.set_value({ compressor_serial_no: serial, compressor_tag_no: tag });
		} else {
			const is_tag = (values.compressor_tag_no || "").split(/[,;&]/).map((v) => v.trim()).includes(compressor);
			frm.set_value(is_tag ? "compressor_tag_no" : "compressor_serial_no", compressor);
		}
	}, __("Choose Compressor"));
}
