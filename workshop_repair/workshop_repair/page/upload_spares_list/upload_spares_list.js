frappe.pages["upload-spares-list"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Upload Spares List"), single_column: true });
	new SparesUpload(page);
};

class SparesUpload {
	constructor(page) {
		this.page = page;
		this.body = $('<div class="su" style="max-width:980px"></div>').appendTo(page.main);
		this.body.on("click", "[data-do]", (e) => this[e.currentTarget.dataset.do](e.currentTarget));
		this.render();
	}
	render() {
		const esc = frappe.utils.escape_html;
		this.body.html(`
			<p>${__("Fill the Spares for Repair list of many part numbers at once. Columns: Part No, Spare, Installed Qty, Type (Standard or Occasional). Item codes must already exist. Installed Qty must be more than 0; kits count as 1.")}</p>
			<div style="display:flex;gap:10px;flex-wrap:wrap;margin:14px 0">
				<button class="btn btn-default" data-do="blank">${__("Download Empty Template")}</button>
				<button class="btn btn-default" data-do="current">${__("Download Current Lists")}</button>
			</div>
			<div class="frappe-card" style="padding:16px;margin-bottom:16px">
				<div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap">
					<button class="btn btn-default" data-do="choose">${this.file ? __("Choose Another File") : __("Choose File")}</button>
					<span>${this.file ? esc(this.file.file_name) : `<span class="text-muted">${__("Excel (.xlsx) or CSV")}</span>`}</span>
				</div>
				<label style="display:flex;gap:8px;align-items:flex-start;margin:14px 0 0;font-weight:400">
					<input type="checkbox" data-mode ${this.replace ? "checked" : ""} style="margin-top:3px">
					<span><strong>${__("Replace the whole list of each part number in the file")}</strong><br>
					<span class="text-muted">${__("Spares not in the file are removed from that part number. Leave unticked to only add and update.")}</span></span></label>
			</div>
			<div class="su-result"></div>`);
		this.body.find("[data-mode]").on("change", (e) => {
			this.replace = e.target.checked;
			if (this.file) this.check();
		});
		if (this.result) this.show(this.result);
	}
	blank() {
		window.open("/api/method/workshop_repair.spares_upload.template");
	}
	current() {
		window.open("/api/method/workshop_repair.spares_upload.template?current=1");
	}
	choose() {
		new frappe.ui.FileUploader({
			allow_multiple: false, make_attachments_public: false, restrictions: { allowed_file_types: [".xlsx", ".csv"] },
			on_success: (file) => {
				this.file = file;
				this.result = null;
				this.render();
				this.check();
			},
		});
	}
	async check() {
		const { message } = await frappe.call({ method: "workshop_repair.spares_upload.check", type: "POST", freeze: true, args: { file_url: this.file.file_url, replace: this.replace ? 1 : 0 } });
		this.result = message;
		this.show(message);
	}
	show(r, done) {
		const esc = frappe.utils.escape_html, box = this.body.find(".su-result");
		const label = { Add: __("Add"), Update: __("Update"), Remove: __("Remove"), Same: __("No change") };
		const order = (x) => (x.error ? 0 : { Remove: 1, Update: 2, Add: 3, Same: 4 }[x.action]);
		const lines = [...r.lines].sort((a, b) => order(a) - order(b));
		const changes = r.add + r.update + r.remove;
		const summary = done
			? `<div class="alert alert-success">${__("Saved {0} part numbers: {1} added, {2} updated, {3} removed.", [r.saved, r.add, r.update, r.remove])}</div>`
			: r.errors
				? `<div class="alert alert-danger">${__("{0} rows have errors. Correct the file and choose it again. Nothing is saved.", [r.errors])}</div>`
				: `<div class="alert alert-info">${__("{0} part numbers: {1} to add, {2} to update, {3} to remove, {4} unchanged.", [r.parts, r.add, r.update, r.remove, r.same])}</div>`;
		box.html(`${summary}
			${!done && !r.errors && changes ? `<button class="btn btn-primary" data-do="save" style="margin-bottom:14px">${__("Save {0} Changes", [changes])}</button>` : ""}
			<div style="overflow-x:auto"><table class="table table-bordered table-sm"><thead><tr><th>${__("Row")}</th><th>${__("Part No")}</th><th>${__("Spare")}</th><th style="text-align:right">${__("Installed Qty")}</th><th>${__("Type")}</th><th>${__("Result")}</th></tr></thead><tbody>
			${lines.slice(0, 1000).map((x) => `<tr><td>${x.row}</td><td>${esc(x.part || "")}</td><td>${esc(x.spare || "")}</td><td style="text-align:right">${esc(String(x.qty ?? ""))}</td><td>${esc(x.type ? __(x.type) : "")}</td>
				<td>${x.error ? `<span style="color:#B3261E;font-weight:600">${esc(x.error)}</span>` : `${label[x.action]}${x.was ? ` <span class="text-muted">(${__("was {0}", [esc(x.was)])})</span>` : ""}${x.note ? ` <span class="text-muted">${esc(x.note)}</span>` : ""}`}</td></tr>`).join("")}
			</tbody></table></div>${lines.length > 1000 ? `<p class="text-muted">${__("First 1000 rows shown")}</p>` : ""}`);
	}
	save() {
		const r = this.result;
		const go = async () => {
			const { message } = await frappe.call({ method: "workshop_repair.spares_upload.upload", type: "POST", freeze: true, freeze_message: __("Saving..."), args: { file_url: this.file.file_url, replace: this.replace ? 1 : 0 } });
			if (!message) return;
			this.result = null;
			this.show(message, true);
			this.file = null;
		};
		if (r.remove) frappe.confirm(__("{0} spares will be removed from their part numbers. Continue?", [r.remove]), go);
		else go();
	}
}
