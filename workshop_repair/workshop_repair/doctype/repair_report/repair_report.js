frappe.ui.form.on("Repair Report", {
	refresh(frm) {
		if (frm.is_new()) return;
		const d = frm.doc;
		frm.disable_save();
		const colors = { Draft: "orange", Completed: "blue", Approved: "green" };
		frm.page.set_indicator(d.result === "Fail" ? `${__(d.status)}, ${__("Failed")}` : __(d.status), d.result === "Fail" && d.status !== "Approved" ? "red" : colors[d.status]);
		frm.add_custom_button(__("Open Job"), () => frappe.set_route("Form", "Repair Job", d.repair_job));
		if (d.status !== "Draft") frm.add_custom_button(__("Print PDF"), () => workshop_repair.print_reports(d.template, [d.repair_job], "Individual"));
		const workshop = frappe.user.has_role(["Workshop Technician", "Workshop Supervisor", "System Manager"]);
		const wrapper = frm.get_field("editor").$wrapper;
		if (!workshop) {
			wrapper.html(`<p class="text-muted">${__("Use Print to see this report.")}</p>`);
			return;
		}
		const editor = new workshop_repair.ReportEditor({ wrapper, job: d.repair_job, template: d.template, on_change: () => frm.reload_doc() });
		const load = editor.set.bind(editor);
		editor.set = (data) => {
			load(data);
			if (!data.can_approve || frm.doc.name !== d.name) return;
			frm.remove_custom_button(__("Approve"));
			frm.remove_custom_button(__("Reopen"));
			const call = (method, args) => frappe.call({ method: `workshop_repair.reports.${method}`, type: "POST", args, freeze: true }).then(() => frm.reload_doc());
			if (data.status === "Completed") {
				frm.add_custom_button(__("Approve"), () => {
					const go = (reason) => void call("approve", { reports: JSON.stringify([d.name]), reason });
					if (data.rows.some((r) => r.outcome === "Fail" && !r.accepted_by)) workshop_repair.ask_reason(go);
					else go();
				}).addClass("btn-primary");
			} else if (data.status === "Approved") frm.add_custom_button(__("Reopen"), () => void call("reopen", { report: d.name }));
		};
	},
});
