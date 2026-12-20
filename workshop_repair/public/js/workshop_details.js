frappe.provide("workshop_repair");

// Reads an item's description and offers to add values that are missing from the dropdown lists.
workshop_repair.item_details = async function (item_code) {
	const { message } = await frappe.call("workshop_repair.details.item_details", { item_code });
	const data = message || { values: {}, missing: {}, compressors: [] };
	const names = { stage: __("Stage"), compressor_make: __("Compressor Make"), compressor_model: __("Compressor Model") };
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
