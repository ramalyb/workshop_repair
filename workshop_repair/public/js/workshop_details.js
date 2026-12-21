frappe.provide("workshop_repair");

// Reads an item's description and offers to add values that are missing from the dropdown lists.
workshop_repair.item_details = async function (item_code) {
	const { message } = await frappe.call("workshop_repair.details.item_details", { item_code });
	const data = message || { values: {}, missing: {}, compressors: [] };
	const names = { stage: __("Compressor Stage"), compressor_make: __("Compressor Make"), compressor_model: __("Compressor Model") };
	const missing = Object.keys(names).filter((f) => data.missing[f]);
	if (!missing.length) return data;
	const list = missing.map((f) => `<li>${names[f]}: <b>${frappe.utils.escape_html(data.missing[f])}</b></li>`).join("");
	if (!frappe.model.can_create("Compressor Make")) {
		frappe.msgprint({ title: __("Not in the list"), message: `${__("Ask a supervisor to add:")}<ul>${list}</ul>`, indicator: "orange" });
		return data;
	}
	const yes = await new Promise((resolve) =>
		frappe.confirm(`${__("These are in the item description but not in the list. Add them?")}<ul>${list}</ul>`, () => resolve(true), () => resolve(false))
	);
	if (yes) {
		for (const field of missing) {
			const make = data.values.compressor_make;
			if (field === "compressor_model" && !make) continue;
			const r = await frappe.call({ method: "workshop_repair.details.add_to_list", type: "POST", args: { field, value: data.missing[field], make } });
			if (r.message) data.values[field] = r.message;
		}
	}
	return data;
};

workshop_repair.is_repair_project = function (name) {
	return (name || "").toUpperCase().startsWith((frappe.boot.workshop_repair_prefix || "").toUpperCase());
};

// Choose kits and spares linked to the part number. Works on the desk form and on the phone page.
workshop_repair.pick_parts = async function (job, done) {
	const { message } = await frappe.call("workshop_repair.kits.get_parts", { job });
	const { mode, parts, item_code } = message;
	const esc = frappe.utils.escape_html;
	if (!mode) {
		frappe.msgprint(__("Parts cannot be picked at this stage"));
		return;
	}
	if (!parts.length) {
		frappe.msgprint(item_code ? __("No kits or spares are linked to part {0} yet. Add them on the Item under Spares for Repair.", [esc(item_code)]) : __("This material has no Part No"));
		return;
	}
	const need = mode === "need";
	const num = (v) => String(flt(v, 3));
	const value = {};
	parts.forEach((p) => (value[p.spare] = need ? p.quoted : p.used));
	const row = (p, i) => {
		const stock = p.stock == null ? "" : p.stock > 0 ? __("{0} in stock", [num(p.stock)]) : `<span style="color:#B4481E">${__("Not in stock")}</span>`;
		const info = [p.kit ? __("Kit") : "", __(p.type), p.installed ? __("{0} installed", [num(p.installed)]) : "", need ? "" : p.quoted ? __("Quoted {0}", [num(p.quoted)]) : __("Not quoted"), stock].filter(Boolean).join(" · ");
		const inside = p.kit && p.contents.length ? `<details style="margin-top:4px"><summary>${__("What is inside")}</summary>${p.contents.map((c) => `<div>${esc(c.name)} (${esc(c.spare)}) x ${num(c.qty)}</div>`).join("")}</details>` : "";
		return `<div class="wr-pick-row">
			<div class="wr-pick-name"><strong>${esc(p.name)}</strong> <span class="text-muted">${esc(p.spare)}</span><div class="text-muted">${info}</div>${inside}</div>
			<button type="button" class="wr-pick-btn" data-i="${i}" data-step="-1" aria-label="${__("One less")}">&minus;</button>
			<strong class="wr-pick-qty" data-qty="${i}">${num(value[p.spare])}</strong>
			<button type="button" class="wr-pick-btn" data-i="${i}" data-step="1" aria-label="${__("One more")}">+</button></div>`;
	};
	const dialog = new frappe.ui.Dialog({
		title: need ? __("Parts needed for {0}", [job]) : __("Parts used on {0}", [job]),
		size: "large",
		fields: [{ fieldname: "html", fieldtype: "HTML" }],
		primary_action_label: __("Save"),
		async primary_action() {
			const r = await frappe.call({
				method: "workshop_repair.kits.pick", type: "POST", freeze: true,
				args: { job, parts: JSON.stringify(parts.filter((p) => value[p.spare] !== (need ? p.quoted : p.used)).map((p) => ({ spare: p.spare, qty: value[p.spare] }))) },
			});
			if (!r.message) return;
			dialog.hide();
			done && done();
		},
	});
	const note = need
		? __("These go into the quotation. If any part of a kit is needed, pick the entire kit.")
		: __("If any part of a kit is used, pick the entire kit. Parts that were not quoted are recorded, and the price changes only if the customer approves.");
	const body = dialog.fields_dict.html.$wrapper.html(`<p class="text-muted wr-pick-note">${note}</p><div class="wr-pick">${parts.map(row).join("")}</div>`);
	body.on("click", "[data-step]", (e) => {
		const { i, step } = e.currentTarget.dataset;
		const p = parts[i];
		value[p.spare] = Math.max(need ? 0 : p.issued, flt(value[p.spare]) + cint(step));
		body.find(`[data-qty="${i}"]`).text(num(value[p.spare])).css("color", p.installed && value[p.spare] > p.installed ? "#B3261E" : "");
	});
	dialog.show();
};
