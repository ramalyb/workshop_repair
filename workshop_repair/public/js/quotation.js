frappe.ui.form.on("Quotation", {
	refresh(frm) {
		const jobs = (frm.doc.items || []).filter((r) => r.wr_repair_job);
		if (!jobs.length || frm.is_new() || frm.doc.docstatus === 2) return;
		select_report_in_email();
		frm.add_custom_button(__("Attach Inspection Reports"), async () => {
			const { message } = await frappe.call({ method: "workshop_repair.reports.attach_reports", type: "POST", args: { quotation: frm.doc.name }, freeze: true, freeze_message: __("Making the PDF...") });
			const lines = [];
			if (message.file) lines.push(__("Attached: {0}", [frappe.utils.escape_html(message.file)]));
			if (message.missing.length) lines.push(__("No finished report: {0}", [message.missing.join(", ")]));
			if (message.pending.length) lines.push(__("Not approved yet: {0}", [message.pending.join(", ")]));
			frappe.msgprint({ title: __("Inspection Reports"), message: lines.join("<br>") || __("Nothing to attach"), indicator: message.missing.length || message.pending.length ? "orange" : "green" });
			frm.reload_doc();
		});
	},
});

// The email window lists attached files unticked. Tick the inspection report for the user.
function select_report_in_email() {
	const Composer = frappe.views.CommunicationComposer;
	if (!Composer || Composer.prototype.wr_patched) return;
	Composer.prototype.wr_patched = true;
	const original = Composer.prototype.setup_attach;
	Composer.prototype.setup_attach = function (...args) {
		const result = original.apply(this, args);
		if (this.frm?.doctype === "Quotation") {
			(this.frm.get_docinfo().attachments || []).filter((f) => (f.file_name || "").startsWith("Inspection Report")).forEach((f) => {
				const box = $(this.dialog.fields_dict.select_attachments.wrapper).find(`input[data-file-name="${f.name}"]`);
				if (box.length) box.prop("checked", true);
				else this.render_attachment_rows(f);
			});
		}
		return result;
	};
}
