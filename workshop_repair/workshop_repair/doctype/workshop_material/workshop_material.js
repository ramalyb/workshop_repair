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
	after_save(frm) {
		show_parts(frm);
	},
	onload_post_render(frm) {
		show_parts(frm);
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

async function show_parts(frm) {
	const wrapper = frm.get_field("parts_html").$wrapper.empty();
	if (frm.is_new()) return;
	const name = frm.doc.name;
	const { message } = await frappe.call("workshop_repair.kits.material_parts", { material: name });
	if (frm.doc.name !== name) return;
	const esc = frappe.utils.escape_html;
	const num = (v) => String(flt(v, 3));
	const rows = message.parts.map((p) => `<tr><td>${esc(p.spare)}</td><td>${esc(p.name)}${p.kit ? ` <span class="indicator-pill blue">${__("Kit")}</span>` : ""}${
		p.contents.length ? `<div class="text-muted">${p.contents.map((c) => `${esc(c.name)} x ${num(c.qty)}`).join(", ")}</div>` : ""
	}</td><td>${__(p.type)}</td><td class="text-right">${num(p.qty)}</td><td class="text-right">${p.stock == null ? "" : num(p.stock)}</td></tr>`);
	const visits = message.visits.map((v) => `<tr><td><a href="${frappe.utils.get_form_link("Repair Job", v.name)}">${esc(v.name)}</a></td><td>${v.received_on ? frappe.datetime.str_to_user(v.received_on) : ""}</td>
		<td>${__(v.status)}</td><td>${v.used.map(esc).join("<br>")}</td></tr>`);
	wrapper.html(`${rows.length ? `<div style="overflow-x:auto"><table class="table table-bordered"><thead><tr><th>${__("Part No")}</th><th>${__("Kit or Spare")}</th><th>${__("Type")}</th><th class="text-right">${__("Usual Qty")}</th>
		<th class="text-right">${__("In Stock")}</th></tr></thead><tbody>${rows.join("")}</tbody></table></div>` : `<p class="text-muted">${__("No kits or spares are linked to this part number. Add them on the Item under Spares for Repair.")}</p>`}
		${visits.length ? `<h5>${__("Parts used at each visit")}</h5><div style="overflow-x:auto"><table class="table table-bordered"><thead><tr><th>${__("Job")}</th><th>${__("Received")}</th><th>${__("Status")}</th><th>${__("Parts Used")}</th></tr></thead><tbody>${visits.join("")}</tbody></table></div>` : ""}`);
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
