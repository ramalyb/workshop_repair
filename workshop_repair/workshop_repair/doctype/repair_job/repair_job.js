frappe.ui.form.on("Repair Job", {
	setup(frm) {
		frm.set_query("material", () => ({ filters: frm.doc.customer ? { customer: frm.doc.customer } : {} }));
		frm.set_query("spare", "spares", () => ({ filters: { disabled: 0, is_stock_item: 1 } }));
	},
	refresh(frm) {
		frm.fields_dict.spares.grid.update_docfield_property("installed_qty", "read_only", !frappe.user.has_role(["Workshop Supervisor", "System Manager"]));
		if (frm.is_new()) return;
		const d = frm.doc;
		const color = { Ready: "green", "Return Unrepaired": "red", Delivered: "gray", Cancelled: "gray" }[d.status];
		frm.page.set_indicator(__(d.status), color || (d.status.startsWith("Waiting") ? "orange" : "blue"));
		show_tasks(frm);
		show_reports(frm);
		const unpriced = (d.spares || []).filter((r) => flt(r.qty) && !flt(r.rate));
		if (unpriced.length && d.unit_price !== undefined) {
			frm.dashboard.set_headline_alert(__("No selling price, counted as zero: {0}", [unpriced.map((r) => frappe.utils.escape_html(r.spare_name || r.spare)).join(", ")]), "orange");
		}

		const extras = (d.spares || []).filter((r) => r.is_extra && !r.approved && flt(r.qty));
		const can_decide = frappe.user.has_role(["Sales User", "Workshop Supervisor", "Projects Manager", "System Manager"]);
		const closed = ["Delivered", "Cancelled", "Return Unrepaired"].includes(d.status);
		if (d.sales_order && extras.length && d.status === "Waiting for Customer") {
			if (frappe.model.can_create("Quotation")) {
				frm.add_custom_button(__("Extra Quotation"), () => void frappe.model.open_mapped_doc({ method: "workshop_repair.project.make_extra_quotation", frm })
				);
			}
			if (can_decide) {
				frm.add_custom_button(__("Customer Approved"), () =>
					ask(frm, "approve_extras", __("This raises the price of {0} on {1} by the extra spares. Continue?", [d.name, d.sales_order]))
				).addClass("btn-primary");
			}
		}
		const workshop = frappe.user.has_role(["Workshop Technician", "Workshop Supervisor", "System Manager"]);
		if (workshop && d.status !== "Delivered" && d.status !== "Cancelled" && d.customer_decision !== "Declined") {
			frm.add_custom_button(__("Pick Parts"), () => {
				if (frm.is_dirty()) frappe.msgprint(__("Save your changes first"));
				else workshop_repair.pick_parts(d.name, () => frm.reload_doc());
			});
		}
		if (d.sales_order && can_decide && !closed && (d.spares || []).some((r) => r.is_extra && !r.approved && !flt(r.qty) && flt(r.used_qty))) {
			frm.add_custom_button(__("Charge Unquoted Parts"), async () => {
				await frappe.call({ method: "workshop_repair.kits.charge_unquoted", type: "POST", args: { job: d.name }, freeze: true });
				frm.reload_doc();
			}, __("More"));
		}
		if (can_decide && !closed) {
			frm.add_custom_button(__("Customer Declined"), () =>
				ask(
					frm,
					"decline",
					d.sales_order
						? __("The job stops, and its price on {0} changes to the unrepaired charge. Continue?", [d.sales_order])
						: __("The job stops and the material goes back unrepaired. Continue?")
				)
			, __("More"));
		}
		if (d.status !== "Cancelled" && frappe.model.can_create("Stock Entry") && (d.spares || []).some((r) => flt(r.used_qty) > flt(r.issued_qty))) {
			frm.add_custom_button(__("Issue Used Spares"), () => void frappe.model.open_mapped_doc({ method: "workshop_repair.project.make_spares_issue", frm }), __("More"));
		}
		if (!closed && !d.sales_order && !d.receiving && frappe.model.can_delete("Repair Job")) {
			frm.add_custom_button(__("Cancel Job"), () => ask(frm, "cancel_job", __("Cancel {0} and its open tasks?", [d.name])), __("More"));
		}
		if (frappe.user.has_role(["Workshop Technician", "Workshop Supervisor", "System Manager"]) && !closed) {
			frm.add_custom_button(__("Open in My Jobs"), () => frappe.set_route("my-repair-jobs", d.name));
		}
	},
});

function ask(frm, method, message) {
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save your changes first"));
		return;
	}
	frappe.confirm(message, async () => {
		await frappe.call({ method: `workshop_repair.project.${method}`, args: { job: frm.doc.name }, type: "POST", freeze: true });
		frm.reload_doc();
	});
}

async function show_reports(frm) {
	const name = frm.doc.name;
	const { message } = await frappe.call("workshop_repair.project.get_job_reports", { job: name });
	if (frm.doc.name !== name || !message) return;
	const esc = frappe.utils.escape_html;
	const wrapper = frm.get_field("reports_html").$wrapper.empty();
	if (!message.length) return;
	const workshop = frappe.user.has_role(["Workshop Technician", "Workshop Supervisor", "System Manager"]);
	wrapper.html(`<div style="overflow-x:auto"><table class="table table-bordered wr-compact"><thead><tr><th>${__("Report")}</th><th>${__("Status")}</th><th>${__("Result")}</th><th></th></tr></thead><tbody>${message
		.map((r, i) => `<tr><td>${r.name ? `<a href="${frappe.utils.get_form_link("Repair Report", r.name)}">${esc(r.template)}</a>` : esc(r.template)}${r.required ? ` <span class="text-muted">${__("needed before delivery")}</span>` : ""}</td>
		<td>${__(r.status)}</td><td>${r.result ? `<span class="${r.result === "Fail" ? "wre-fail" : "wre-pass"}">${r.result === "Fail" ? __("Failed") : __("Passed")}</span>` : ""}</td>
		<td>${workshop && !r.name ? `<button class="btn btn-xs btn-default" data-fill="${i}">${__("Fill in")}</button>` : ""}</td></tr>`)
		.join("")}</tbody></table></div>`);
	wrapper.off("click").on("click", "[data-fill]", (e) => {
		const template = message[e.currentTarget.dataset.fill].template;
		const dialog = new frappe.ui.Dialog({ title: `${name}: ${template}`, size: "large", fields: [{ fieldname: "html", fieldtype: "HTML" }] });
		dialog.show();
		new workshop_repair.ReportEditor({ wrapper: dialog.fields_dict.html.$wrapper, job: name, template, on_change: (_d, finished) => {
			if (finished) dialog.hide();
			frm.reload_doc();
		} });
	});
}

async function show_tasks(frm) {
	const name = frm.doc.name;
	const { message: tasks } = await frappe.call("workshop_repair.project.get_tasks", { job: name });
	if (frm.doc.name !== name) return;
	const esc = frappe.utils.escape_html;
	const rows = (tasks || [])
		.map(
			(t) => `<tr><td><a href="${frappe.utils.get_form_link("Task", t.name)}">${esc(t.subject.split(": ").slice(1).join(": ") || t.subject)}</a></td>
			<td>${__(t.wr_stage || "")}</td><td>${esc(t.technician_name || "")}</td><td>${t.wr_skip_reason ? `${__("Skipped")}: ${esc(t.wr_skip_reason)}` : __(t.wr_started_at ? "Working now" : t.status)}</td>
			<td class="text-right">${t.hours ? format_number(t.hours, null, 2) : ""}</td></tr>`
		)
		.join("");
	frm.get_field("tasks_html").$wrapper.html(`<div style="overflow-x:auto"><table class="table table-bordered wr-compact"><thead><tr><th style="width:30%">${__("Task")}</th><th style="width:14%">${__("Repair Stage")}</th>
		<th style="width:28%">${__("Technician")}</th><th style="width:20%">${__("Status")}</th><th class="text-right" style="width:8%">${__("Hours")}</th></tr></thead><tbody>${rows}</tbody></table></div>`);
}
