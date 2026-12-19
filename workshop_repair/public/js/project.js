frappe.ui.form.on("Project", {
	refresh(frm) {
		if (frm.is_new()) {
			frm.get_field("wr_jobs_html").$wrapper.empty();
			return;
		}
		if (!frappe.model.can_read("Repair Job")) return;
		if (frappe.model.can_create("Repair Job")) {
			frm.add_custom_button(__("Add Materials"), () => add_materials(frm), __("Repair Jobs"));
		}
		load_jobs(frm);
	},
});

const COLORS = {
	Inspection: "blue",
	"Waiting for Customer": "orange",
	"Waiting for Spares": "orange",
	Repair: "blue",
	Testing: "blue",
	Ready: "green",
	"Return Unrepaired": "red",
	Delivered: "gray",
	Cancelled: "gray",
};

async function load_jobs(frm) {
	const name = frm.doc.name;
	const { message } = await frappe.call("workshop_repair.project.get_jobs", { project: name });
	if (frm.doc.name !== name || !message) return;
	const { jobs, show_price, currency } = message;
	const wrapper = frm.get_field("wr_jobs_html").$wrapper.empty();
	if (!jobs.length) {
		wrapper.html(`<p class="text-muted">${__("No materials yet. Use Repair Jobs > Add Materials.")}</p>`);
		return;
	}
	const esc = frappe.utils.escape_html;
	const money = (v) => format_currency(v, currency);
	const link = (doctype, n) => (n ? `<a href="${frappe.utils.get_form_link(doctype, n)}">${esc(n)}</a>` : "");
	const live = jobs.filter((j) => j.status !== "Cancelled");
	const sum = (list) => list.reduce((t, j) => t + flt(j.price), 0);
	const delivered = live.filter((j) => j.status === "Delivered");
	const to_invoice = delivered.filter((j) => !j.sales_invoice);
	const facts = [__("{0} of {1} delivered", [delivered.length, live.length])];
	if (show_price) {
		facts.push(__("{0} invoiced", [money(sum(delivered.filter((j) => j.sales_invoice)))]));
		facts.push(__("{0} delivered, not invoiced", [money(sum(to_invoice))]));
	}
	const rows = jobs
		.map(
			(j) => `<tr>
			<td style="white-space:nowrap">${link("Repair Job", j.name)}</td>
			<td>${esc(j.serial_no || "")}</td>
			<td style="white-space:nowrap"><span class="indicator-pill ${COLORS[j.status] || "gray"}">${__(j.status)}</span></td>
			<td>${esc(j.technician_name || "")}</td>
			<td style="white-space:nowrap">${j.spares.map(esc).join("<br>")}</td>
			${show_price ? `<td class="text-right" style="white-space:nowrap">${money(j.price)}</td>` : ""}
			<td>${link("Delivery Note", j.delivery_note)}</td>
			<td>${link("Sales Invoice", j.sales_invoice)}</td></tr>`
		)
		.join("");
	wrapper.html(`<p>${facts.join(" &nbsp;·&nbsp; ")}</p>
		<div style="overflow-x:auto"><table class="table table-bordered" style="min-width:760px"><thead><tr>
		<th>${__("Job")}</th><th>${__("Serial / Tag")}</th><th>${__("Status")}</th><th>${__("Technician")}</th><th>${__("Spares")}</th>
		${show_price ? `<th class="text-right">${__("Unit Price")}</th>` : ""}<th>${__("Delivery")}</th><th>${__("Invoice")}</th>
		</tr></thead><tbody>${rows}</tbody></table></div>`);

	const count = (test) => jobs.filter(test).length;
	const make = (doctype, label, method, n) => {
		if (n && frappe.model.can_create(doctype)) {
			frm.add_custom_button(
				`${label} (${n})`,
				() => void frappe.model.open_mapped_doc({ method: `workshop_repair.project.${method}`, source_name: frm.doc.name }),
				__("Repair Jobs")
			);
		}
	};
	make("Quotation", __("Quotation"), "make_quotation", count((j) => j.status === "Waiting for Customer" && !j.quotation && !j.sales_order));
	make("Delivery Note", __("Deliver Ready Jobs"), "make_delivery_note", count((j) => ["Ready", "Return Unrepaired"].includes(j.status)));
	make("Sales Invoice", __("Invoice Delivered Jobs"), "make_sales_invoice", to_invoice.length);
	const active = count((j) => ["Waiting for Spares", "Repair", "Testing", "Ready"].includes(j.status));
	make("Purchase Order", __("Order Missing Spares"), "make_purchase_order", count((j) => j.status === "Waiting for Spares"));
	if (active && frappe.model.can_create("Stock Entry")) {
		frm.add_custom_button(
			__("Issue Used Spares"),
			() => void frappe.model.open_mapped_doc({ method: "workshop_repair.project.make_spares_issue", source_name: frm.doc.name }),
			__("Repair Jobs")
		);
	}
}

function add_materials(frm) {
	if (!frm.doc.customer) {
		frappe.msgprint(__("Set the customer on the project first"));
		return;
	}
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save the project first"));
		return;
	}
	const dialog = new frappe.ui.Dialog({
		title: __("Add Materials"),
		fields: [
			{ fieldname: "repair_type", label: __("Repair Type"), fieldtype: "Link", options: "Repair Type", reqd: 1 },
			{ fieldname: "item_code", label: __("Part No"), fieldtype: "Link", options: "Item", description: __("Fills the standard spares, e.g. 153643") },
			{ fieldname: "col", fieldtype: "Column Break" },
			{ fieldname: "due_date", label: __("Due Date"), fieldtype: "Date" },
			{ fieldname: "technician", label: __("Technician"), fieldtype: "Link", options: "Employee", ignore_user_permissions: 1 },
			{ fieldname: "sec", fieldtype: "Section Break" },
			{ fieldname: "serials", label: __("Serial or Tag Numbers"), fieldtype: "Small Text", description: __("One per line. Each line becomes one job.") },
			{ fieldname: "untagged", label: __("Materials without a serial"), fieldtype: "Int", default: 0, description: __("Their job number is used as the tag.") },
		],
		primary_action_label: __("Create Jobs"),
		async primary_action(values) {
			const { message } = await frappe.call({
				method: "workshop_repair.project.add_materials",
				args: { project: frm.doc.name, ...values },
				freeze: true,
				freeze_message: __("Creating jobs..."),
			});
			if (!message) return;
			dialog.hide();
			frappe.show_alert({ message: __("{0} jobs created", [message.length]), indicator: "green" });
			frm.reload_doc();
		},
	});
	dialog.show();
}
