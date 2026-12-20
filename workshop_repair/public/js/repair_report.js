frappe.provide("workshop_repair");

workshop_repair.read_photo = async function (file, max = 1600) {
	const image = await createImageBitmap(file, { imageOrientation: "from-image" });
	const scale = Math.min(1, max / Math.max(image.width, image.height));
	const canvas = Object.assign(document.createElement("canvas"), { width: Math.round(image.width * scale), height: Math.round(image.height * scale) });
	const pen = canvas.getContext("2d");
	pen.fillStyle = "#fff";
	pen.fillRect(0, 0, canvas.width, canvas.height);
	pen.drawImage(image, 0, 0, canvas.width, canvas.height);
	return canvas.toDataURL("image/jpeg", 0.8);
};

// The same rule as on the server, so a wrong reading shows while the piece is still on the bench.
workshop_repair.check_limit = function (r) {
	const n = (v) => {
		const t = String(v == null ? "" : v).trim().replace(/,/g, "");
		return t && isFinite(t) ? Number(t) : null;
	};
	const low = n(r.min_value), high = n(r.max_value);
	if (!["Number", "Range"].includes(r.kind) || !r.value || (low == null && high == null)) return null;
	const readings = (r.kind === "Range" ? r.value.split(/\s+to\s+/i) : [r.value]).map((t) => t.trim()).filter(Boolean);
	if (!readings.length || readings.some((t) => n(t) == null)) return null;
	const above = high != null && readings.find((t) => n(t) > high), below = low != null && readings.find((t) => n(t) < low);
	if (above) return { fail: true, text: __("{0} is above the limit of {1}", [above, r.max_value]) };
	if (below) return { fail: true, text: __("{0} is below the limit of {1}", [below, r.min_value]) };
	return { fail: false, text: __("Within the limit") };
};

// Fill-in form for one report. Used on the phone page and on the Repair Report form.
workshop_repair.ReportEditor = class {
	constructor({ wrapper, job, template, section, on_change }) {
		// With a section, only those readings are asked for, e.g. the leakage of a packing
		Object.assign(this, { job, template, section, on_change });
		this.body = $('<div class="wre"></div>').appendTo($(wrapper).empty());
		this.body.on("click", "[data-do]", (e) => this[e.currentTarget.dataset.do](e.currentTarget));
		this.body.on("input", "input,textarea", (e) => this.typed(e.currentTarget));
		this.load();
	}
	async load() {
		const { message } = await frappe.call({ method: "workshop_repair.reports.open_report", args: { job: this.job, template: this.template }, type: "GET" });
		if (message) this.set(message);
	}
	set(data) {
		this.data = data;
		this.dirty = false;
		this.locked = data.status === "Approved" || data.closed;
		this.render();
	}
	esc(v) {
		return frappe.utils.escape_html(v == null ? "" : String(v));
	}
	render() {
		const d = this.data, esc = this.esc;
		const state = { "Not Started": __("Not started"), Draft: d.name ? __("Draft") : __("Not started"), Completed: __("Completed"), Approved: __("Approved") }[d.status];
		const result = d.result ? `<span class="${d.result === "Fail" ? "wre-fail" : "wre-pass"}">${d.result === "Fail" ? __("Failed") : __("Passed")}</span>` : "";
		let section = null, html = "";
		const part = this.section;
		d.rows.forEach((r, i) => {
			if (part && r.section !== part) return;
			if (r.section !== section) {
				section = r.section;
				html += `<h4>${esc(section)}</h4>`;
			}
			html += `<div class="wre-row"><div class="wre-label">${esc(r.label)}${r.unit ? ` (${esc(r.unit)})` : ""}${r.required && !this.locked ? ` <span class="req" title="${__("Required")}">*</span>` : ""}</div>${this.field(r, i)}${this.verdict(r, i)}</div>`;
		});
		const failed = d.rows.filter((r) => r.outcome === "Fail" && !r.accepted_by && (!part || r.section === part));
		const comments = d.comments
			.map((c, i) => `<div class="wre-comment"><span>${esc(c)}</span>${this.locked ? "" : `<button type="button" class="btn btn-default btn-sm" data-do="remove_comment" data-i="${i}">${__("Remove")}</button>`}</div>`)
			.join("");
		const photos = d.slots
			.map((slot, i) => {
				const photo = d.photos.find((p) => p.slot === slot);
				const picture = photo ? `<img src="${esc(photo.image)}" alt="${esc(slot)}">` : "";
				return this.locked
					? photo ? `<a class="wre-photo" href="${esc(photo.image)}" target="_blank">${picture}${esc(slot)}</a>` : ""
					: `<button type="button" class="wre-photo" data-do="photo" data-i="${i}">${picture}<span>${photo ? __("Change") : __("Add photo")}: ${esc(slot)}</span></button>`;
			})
			.join("");
		this.body.html(`<div style="display:flex;justify-content:space-between;gap:10px;margin:6px 0"><strong style="font-size:18px">${esc(d.template)}</strong><span>${state} ${result}</span></div>
			${d.approver_name && d.status === "Approved" ? `<p class="text-muted">${__("Approved by {0}", [esc(d.approver_name)])}</p>` : ""}
			${html}
			${failed.length && d.name && !this.locked ? `<div class="wre-alert"><strong>${__("Failed: {0}", [failed.map((r) => esc(r.label)).join(", ")])}</strong><br>${__("Check the reading and test again if needed.")} ${d.can_approve ? "" : __("Otherwise a supervisor must accept the result.")}
				${d.can_approve ? `<div style="margin-top:10px"><button type="button" class="opt" data-do="accept">${__("Accept failed result")}</button></div>` : ""}</div>` : ""}
			${part ? (this.locked ? "" : `<div class="wre-actions"><button type="button" class="primary" data-do="save_section">${__("Save readings")}</button></div>`) : this.rest(comments, photos)}`);
	}
	rest(comments, photos) {
		const d = this.data;
		return `<h4>${__("Comments")}</h4>${comments || (this.locked ? `<p class="text-muted">${__("None")}</p>` : "")}
			${this.locked ? "" : `<div class="wre-opts" style="margin-top:10px">${d.library.length ? `<button type="button" class="opt" data-do="pick_comments">${__("Choose comments")}</button>` : ""}<button type="button" class="opt" data-do="write_comment">${__("Write a comment")}</button></div>`}
			${photos ? `<h4>${__("Pictures")}</h4><div class="wre-photos">${photos}</div>` : ""}
			${this.locked ? "" : `<div class="wre-actions"><button type="button" data-do="save_draft">${__("Save draft")}</button><button type="button" class="primary" data-do="finish">${__("Complete report")}</button></div>`}`;
	}
	verdict(r, i) {
		const check = this.locked ? null : workshop_repair.check_limit(r);
		const accepted = r.accepted_by ? `<div class="wre-small" style="margin-top:4px">${__("Accepted by {0}: {1}", [this.esc(r.accepted_by), this.esc(r.accept_reason)])}</div>` : "";
		return `<div data-check="${i}" role="status" class="${check ? (check.fail ? "wre-fail" : "wre-pass") : ""}" style="margin-top:6px">${check ? this.esc(check.text) : ""}</div>${accepted}`;
	}
	field(r, i) {
		const esc = this.esc;
		const values = (r.value || "").split("\n").filter(Boolean);
		if (this.locked) {
			const text = r.kind === "Check" ? { Pass: __("Passed"), Fail: __("Failed") }[r.value] || r.value : r.kind === "Numbered" ? (r.value || "").split("|").map((v, n) => v && `${n + 1}: ${v}`).filter(Boolean).join(", ") : values.join(", ");
			return `<span class="${r.outcome === "Fail" ? "wre-fail" : ""}">${esc(text) || "-"}</span>${r.limit ? ` <span class="text-muted">${__("limit")} ${esc(r.limit)}</span>` : ""}`;
		}
		const option = (label, value, on, extra = "") => `<button type="button" class="opt ${extra}" aria-pressed="${on}" data-do="choose" data-i="${i}" data-v="${esc(value)}">${esc(label)}</button>`;
		if (r.kind === "Check") return `<div class="wre-opts">${option(__("Passed"), "Pass", r.value === "Pass")}${option(__("Failed"), "Fail", r.value === "Fail", "bad")}${option(__("N/A"), "N/A", r.value === "N/A")}</div>`;
		if (r.kind === "Choice" || r.kind === "Ticks") return `<div class="wre-opts">${(r.options || "").split("\n").filter(Boolean).map((o) => option(o, o, values.includes(o))).join("")}</div>`;
		const input = (part, value, label) => `<div>${label ? `<div class="wre-small">${label}</div>` : ""}<input type="text" data-i="${i}" data-part="${part}" value="${esc(value)}" aria-label="${esc(r.label)} ${label || ""}" ${r.kind === "Text" ? "" : 'inputmode="decimal"'}></div>`;
		if (r.kind === "Numbered") {
			const list = (r.value || "").split("|");
			return `<div class="wre-nums">${Array.from({ length: cint(r.options) }, (_x, n) => input(`n${n}`, list[n] || "", String(n + 1).padStart(2, "0"))).join("")}</div>`;
		}
		if (r.kind === "Text") return input("value", r.value);
		const limit_name = r.limit_label ? __(r.limit_label) : __("Accept limit");
		const fixed = (text) => `<div><div class="wre-small">${limit_name}</div><div style="min-height:44px;padding-top:10px">${text}</div></div>`;
		const limits = r.edit_limit && this.data.can_set_limits
			? r.limit_label ? input("max_value", r.max_value, limit_name)
				: `</div><div class="wre-two" style="margin-top:8px">${input("nominal", r.nominal, __("Limit: size"))}${input("minus", r.minus, __("Minus"))}${input("plus", r.plus, __("Plus"))}`
			: r.limit ? fixed(esc(r.limit)) : r.edit_limit && !r.limit_optional ? fixed(`<span class="text-muted">${__("Not set. Ask a supervisor.")}</span>`) : "";
		const range = r.kind === "Range" ? (r.value || "").split(/\s+to\s+/i) : null;
		const main = range ? input("from", range[0] || "", __("Lowest measured")) + input("to", range[1] || "", __("Highest measured")) : input("value", r.value, r.limit || r.edit_limit ? __("Measured") : "");
		return `<div class="wre-two">${main}${limits}</div>`;
	}
	typed(el) {
		const r = this.data.rows[el.dataset.i], part = el.dataset.part;
		if (!r) return;
		this.dirty = true;
		if (part === "from" || part === "to") {
			const get = (p) => this.body.find(`input[data-i="${el.dataset.i}"][data-part="${p}"]`).val().trim();
			r.value = [get("from"), get("to")].filter(Boolean).join(" to ");
		} else if (part[0] === "n" && part !== "name") {
			r.value = this.body.find(`input[data-i="${el.dataset.i}"]`).toArray().map((x) => x.value.replace(/\|/g, "").trim()).join("|").replace(/\|+$/, "");
		} else r[part] = el.value;
		if (["max_value", "nominal", "minus", "plus"].includes(part)) {
			r.limit_changed = true;
			if (part !== "max_value") {
				const v = (p) => Math.abs(flt(r[p] || 0)), digits = Math.max(...["nominal", "minus", "plus"].map((p) => (String(r[p] || "").split(".")[1] || "").length));
				const known = r.nominal && (r.minus || r.plus);
				r.min_value = known ? (flt(r.nominal, 9) - v("minus")).toFixed(digits) : "";
				r.max_value = known ? (flt(r.nominal, 9) + v("plus")).toFixed(digits) : "";
			}
		}
		const check = workshop_repair.check_limit(r);
		this.body.find(`[data-check="${el.dataset.i}"]`).attr("class", check ? (check.fail ? "wre-fail" : "wre-pass") : "").text(check ? check.text : "");
	}
	choose(el) {
		const r = this.data.rows[el.dataset.i], v = el.dataset.v;
		this.dirty = true;
		if (r.kind === "Ticks") {
			const on = new Set((r.value || "").split("\n").filter(Boolean));
			on.has(v) ? on.delete(v) : on.add(v);
			r.value = r.options.split("\n").filter((o) => on.has(o)).join("\n");
			el.setAttribute("aria-pressed", on.has(v));
		} else {
			r.value = r.value === v ? "" : v;
			$(el).siblings().attr("aria-pressed", false);
			el.setAttribute("aria-pressed", r.value === v);
		}
	}
	remove_comment(el) {
		this.data.comments.splice(el.dataset.i, 1);
		this.dirty = true;
		this.render();
	}
	write_comment() {
		frappe.prompt({ fieldname: "text", label: __("Comment"), fieldtype: "Small Text", reqd: 1 }, ({ text }) => {
			this.data.comments.push(text.trim());
			this.dirty = true;
			this.render();
		}, __("Write a comment"), __("Add"));
	}
	pick_comments() {
		const d = this.data, chosen = new Set(d.comments);
		const dialog = new frappe.ui.Dialog({
			title: __("Choose comments"),
			fields: [{ fieldname: "find", fieldtype: "Data", label: __("Search") }, { fieldname: "html", fieldtype: "HTML" }],
			primary_action_label: __("Done"),
			primary_action: () => {
				d.comments = [...d.comments.filter((c) => chosen.has(c)), ...d.library.filter((c) => chosen.has(c) && !d.comments.includes(c))];
				this.dirty = true;
				dialog.hide();
				this.render();
			},
		});
		const list = dialog.fields_dict.html.$wrapper.css({ "max-height": "50vh", "overflow-y": "auto" });
		const draw = (text) => {
			const words = (text || "").toLowerCase().split(/\s+/).filter(Boolean);
			list.html(d.library.map((c, i) => (words.every((w) => c.toLowerCase().includes(w)) ? `<label style="display:flex;gap:10px;padding:10px 0;margin:0;border-bottom:1px solid var(--border-color);font-weight:400"><input type="checkbox" style="flex:none;margin-top:3px" data-i="${i}" ${chosen.has(c) ? "checked" : ""}><span>${this.esc(c)}</span></label>` : "")).join(""));
		};
		draw();
		dialog.fields_dict.find.$input.on("input", (e) => draw(e.target.value));
		list.on("change", "input", (e) => (e.target.checked ? chosen.add(d.library[e.target.dataset.i]) : chosen.delete(d.library[e.target.dataset.i])));
		dialog.show();
	}
	async send(finish, section) {
		if (this.busy) return false;
		this.busy = true;
		this.body.find("button").prop("disabled", true);
		const d = this.data;
		try {
			const values = d.rows.map((r) => ({ section: r.section, label: r.label, value: r.value, ...(r.limit_changed ? { limit: { nominal: r.nominal, minus: r.minus, plus: r.plus, max_value: r.max_value } } : {}) }));
			const { message } = await frappe.call({ method: "workshop_repair.reports.save_report", type: "POST", args: { job: this.job, template: this.template, values: JSON.stringify(values), comments: JSON.stringify(d.comments), finish: finish ? 1 : 0, ...(section ? { section } : {}) } });
			if (!message) return false;
			this.set(message);
			return true;
		} catch (e) {
			return false;
		} finally {
			this.busy = false;
			this.body.find("button").prop("disabled", false);
		}
	}
	async save_draft() {
		if (await this.send(false)) {
			frappe.show_alert({ message: __("Draft saved"), indicator: "blue" });
			this.on_change && this.on_change(this.data, false);
		}
	}
	async save_section() {
		if (!(await this.send(false, this.section))) return;
		const failed = this.data.rows.some((r) => r.section === this.section && r.outcome === "Fail" && !r.accepted_by);
		frappe.show_alert({ message: failed ? __("Saved, but a reading is outside the limit") : __("Readings saved"), indicator: failed ? "orange" : "green" });
		if (!failed && this.on_change) this.on_change(this.data, true);
	}
	accept() {
		if (this.dirty) return frappe.msgprint(__("Save your changes first"));
		workshop_repair.ask_reason(async (reason) => {
			const { message } = await frappe.call({ method: "workshop_repair.reports.accept_failed", type: "POST", freeze: true, args: { job: this.job, template: this.template, reason } });
			if (!message) return;
			this.set(message);
			this.on_change && this.on_change(this.data, false);
		});
	}
	async finish() {
		if (await this.send(true)) {
			const failed = this.data.result === "Fail";
			frappe.show_alert({ message: failed ? __("Completed, but a result is outside the limit. The supervisor must check it.") : __("Report completed"), indicator: failed ? "orange" : "green" }, failed ? 10 : 5);
			this.on_change && this.on_change(this.data, true);
		}
	}
	photo(el) {
		const slot = this.data.slots[el.dataset.i];
		const input = $('<input type="file" accept="image/*">')[0];
		input.onchange = async () => {
			if (!input.files[0]) return;
			let data;
			try {
				data = await workshop_repair.read_photo(input.files[0]);
			} catch (e) {
				frappe.msgprint(__("The photo could not be read"));
				return;
			}
			// Keep what was typed before the form is redrawn
			if (this.dirty && !(await this.send(false))) return;
			const { message } = await frappe.call({ method: "workshop_repair.reports.add_report_photo", type: "POST", freeze: true, args: { job: this.job, template: this.template, slot, data } });
			if (message) this.set(message);
		};
		input.click();
	}
};

workshop_repair.ask_reason = function (done) {
	frappe.prompt({ fieldname: "reason", label: __("Why is the failed result accepted?"), fieldtype: "Small Text", reqd: 1, description: __("Kept in the system with your name. It is not printed on the report.") }, ({ reason }) => void done(reason), __("Accept failed result"), __("Accept"));
};

workshop_repair.print_reports = function (template, jobs, layout) {
	const args = new URLSearchParams({ template, jobs: JSON.stringify(jobs), layout });
	window.open(`/api/method/workshop_repair.reports.download?${args}`);
};

// Reports of a project: choose a report and the jobs, then print or approve.
workshop_repair.project_reports = async function (project) {
	const { message } = await frappe.call("workshop_repair.reports.project_reports", { project });
	if (!message.templates.length) {
		frappe.msgprint(__("There are no reports for the materials in this project"));
		return;
	}
	const esc = frappe.utils.escape_html;
	const find = (name) => message.templates.find((t) => t.name === name);
	const dialog = new frappe.ui.Dialog({
		title: __("Inspection and Test Reports"),
		fields: [
			{ fieldname: "template", label: __("Report"), fieldtype: "Select", options: message.templates.map((t) => t.name).join("\n"), default: message.templates[0].name, change: () => draw() },
			{ fieldname: "layout", label: __("Print"), fieldtype: "Select", options: [{ value: "Both", label: __("Group report and one per job") }, { value: "Group", label: __("Group report only") }, { value: "Individual", label: __("One per job only") }], default: "Both" },
			{ fieldname: "html", fieldtype: "HTML" },
		],
		primary_action_label: __("Print PDF"),
		primary_action: ({ template, layout }) => {
			const jobs = ticked().filter((j) => ["Completed", "Approved"].includes(find(template).reports[j]?.status));
			if (!jobs.length) frappe.msgprint(__("Tick at least one completed report"));
			else workshop_repair.print_reports(template, jobs, layout);
		},
		...(message.can_approve ? {
			secondary_action_label: __("Approve Ticked"),
			secondary_action: async () => {
				const t = find(dialog.get_value("template"));
				const names = ticked().map((j) => t.reports[j]).filter((r) => r?.status === "Completed");
				if (!names.length) return frappe.msgprint(__("Tick at least one completed report that is not approved yet"));
				const failed = names.filter((r) => r.open_failures).map((r) => r.repair_job);
				const approve = async (reason) => {
					await frappe.call({ method: "workshop_repair.reports.approve", type: "POST", freeze: true, args: { reports: JSON.stringify(names.map((r) => r.name)), reason } });
					names.forEach((r) => (r.status = "Approved"));
					draw();
					frappe.show_alert({ message: __("{0} reports approved", [names.length]), indicator: "green" });
				};
				if (failed.length) {
					frappe.show_alert({ message: __("Failed result: {0}", [failed.join(", ")]), indicator: "orange" }, 10);
					workshop_repair.ask_reason(approve);
				}
				else approve();
			},
		} : {}),
	});
	const box = dialog.fields_dict.html.$wrapper;
	const ticked = () => box.find("input:checked").toArray().map((x) => x.value);
	const draw = () => {
		const t = find(dialog.get_value("template")) || message.templates[0];
		box.html(message.jobs.filter((j) => j.repair_type === t.repair_type).map((j) => {
			const r = t.reports[j.name];
			const done = r && ["Completed", "Approved"].includes(r.status);
			return `<label style="display:flex;gap:10px;align-items:center;padding:8px 0;margin:0;border-bottom:1px solid var(--border-color);font-weight:400"><input type="checkbox" style="flex:none;margin-top:3px" value="${esc(j.name)}" ${done ? "checked" : "disabled"}>
				<strong>${esc(j.name)}</strong><span style="flex:1">${r ? `<a href="${frappe.utils.get_form_link("Repair Report", r.name)}" target="_blank">${__(r.status)}</a>` : `<span class="text-muted">${__("Not started")}</span>`}</span>
				${r?.result ? `<span class="${r.result === "Fail" ? "wre-fail" : "wre-pass"}">${r.result === "Fail" ? __("Failed") : __("Passed")}</span>` : ""}</label>`;
		}).join(""));
	};
	dialog.show();
	draw();
};
