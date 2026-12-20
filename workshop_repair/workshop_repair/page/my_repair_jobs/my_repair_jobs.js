frappe.pages["my-repair-jobs"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("My Jobs"), single_column: true });
	wrapper.my_jobs = new MyRepairJobs(page);
};
frappe.pages["my-repair-jobs"].on_page_show = function (wrapper) {
	wrapper.my_jobs && wrapper.my_jobs.show();
};

const API = "workshop_repair.technician.";
const h = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
const num = (v) => String(flt(v, 3));
const piece = (j) => [j.repair_type, j.item_code, j.valve_type && `${__("type")} ${j.valve_type}`, j.stage && `${__("compressor stage")} ${j.stage}`].filter(Boolean).join(", ");
const more = (d) => {
	const c = d.details;
	const machine = [c.compressor_make, c.compressor_model, c.compressor_tag_no].filter(Boolean).join(", ");
	return (machine ? `<br>${h(machine)}` : "") + (d.previous_job_no ? `<br>${__("Previous job no")}: <strong>${h(d.previous_job_no)}</strong>` : "");
};

class MyRepairJobs {
	constructor(page) {
		this.page = page;
		this.body = $('<div class="mj"></div>').appendTo(page.main);
		this.body.on("click", "[data-act]", (e) => {
			const el = e.currentTarget;
			this[el.dataset.act](el.dataset.arg, el);
		});
		page.set_secondary_action(__("Refresh"), () => this.show());
	}
	async call(method, args, type = "POST") {
		// One request at a time, so a double tap cannot log or finish twice
		if (this.busy) return;
		this.busy = true;
		this.body.find("button").prop("disabled", true);
		try {
			return (await frappe.call({ method: API + method, args, type })).message;
		} finally {
			this.busy = false;
			this.body.find("button").prop("disabled", false);
		}
	}
	async show() {
		clearInterval(this.timer);
		const job = frappe.get_route()[1];
		if (job) {
			const d = await this.call("job_detail", { job }, "GET");
			if (d) this.draw_job(d);
		} else {
			const d = await this.call("my_jobs", {}, "GET");
			if (d) this.draw_list(d);
		}
	}
	open(name) {
		frappe.set_route("my-repair-jobs", name);
	}
	back() {
		frappe.set_route("my-repair-jobs");
	}

	// ---- list

	draw_list(d) {
		if (!d.employee) {
			this.body.html(`<div class="mj-note">${__("Your user is not linked to an employee, so no jobs can be shown. Ask HR to set User ID on your employee record.")}</div>
				${d.supervisor ? `<button class="mj-btn" data-act="scan">${__("Scan material tag")}</button>` : ""}`);
			return;
		}
		const due = (j) => (j.due_date ? `${j.due_date < d.date ? __("Late, due") : __("Due")} ${frappe.datetime.str_to_user(j.due_date)}` : "");
		const card = (j) => `<button class="mj-card ${j.running ? "now" : ""}" data-act="open" data-arg="${h(j.name)}">
			<span class="mj-row"><span class="mj-no">${h(j.name)}</span><span class="${j.running ? "mj-working" : "mj-muted"}">${j.running ? __("Working now") : due(j)}</span></span>
			<span class="mj-task">${h(j.waiting ? __(j.status) : j.task)}</span><span class="mj-muted">${h(piece(j))}</span></button>`;
		const now = d.jobs.filter((j) => j.running), next = d.jobs.filter((j) => !j.running && !j.waiting), waiting = d.jobs.filter((j) => j.waiting);
		this.body.html(`<p class="mj-hello">${h(d.employee)}, ${frappe.datetime.str_to_user(d.date)}</p>
			<button class="mj-btn primary" data-act="scan">${__("Scan material tag")}</button><div style="height:14px"></div>
			${now.map(card).join("")}
			${next.length ? `<h2>${__("Next")}</h2>${next.map(card).join("")}` : ""}
			${waiting.length ? `<h2>${__("On hold")}</h2>${waiting.map(card).join("")}` : ""}
			${d.jobs.length ? "" : `<div class="mj-list"><div class="mj-line">${__("No jobs are assigned to you.")}</div></div>`}
			${d.today.tasks ? `<p class="mj-muted">${__("Today: {0} tasks, {1} hours", [d.today.tasks, flt(d.today.hours, 2)])}</p>` : ""}`);
	}
	scan() {
		const go = async (code) => {
			const job = await this.call("find", { code }, "GET");
			if (job) this.open(job);
		};
		const dialog = new frappe.ui.Dialog({
			title: __("Find a job"),
			fields: [{ fieldname: "code", label: __("Material job number, new or old"), fieldtype: "Data", reqd: 1 }],
			primary_action_label: __("Open"),
			primary_action: ({ code }) => {
				dialog.hide();
				go(code);
			},
			secondary_action_label: __("Use camera"),
			secondary_action: () => {
				dialog.hide();
				new frappe.ui.Scanner({ dialog: true, multiple: false, on_scan: (data) => go(data.decodedText || data.result?.text) });
			},
		});
		dialog.show();
	}

	// ---- job

	draw_job(d) {
		clearInterval(this.timer);
		this.d = d;
		const cur = d.current && d.tasks.find((t) => t.name === d.current.name), running = cur && cur.seconds != null;
		this.ticked = Date.now();
		const hours = (t) => (t.skipped ? __("Skipped") : t.done ? (t.hours ? this.clock(t.hours * 3600) : __("Done")) : cur === t && (running || t.hours) ? `<span class="mj-clock">${this.clock(t.hours * 3600 + (t.seconds || 0))}</span>` : "");
		const need_result = d.last_inspection_task && d.inspection_result === "Pending";
		let actions = "";
		if (cur && d.can_work) {
			const problem = d.current.problem;
			const finish = problem
				? `<button class="mj-btn primary" data-act="report" data-arg="${h(d.current.report)}" data-section="${h(d.current.section || "")}">${problem.failed ? __("Test again") : d.current.section ? __("Enter readings") : __("Fill in report")}</button>`
				: need_result
				? `<button class="mj-btn primary" data-act="inspection">${__("Record result")}</button>`
				: `<button class="mj-btn primary" data-act="finish">${__("Finish task")}</button>`;
			actions = `<div class="mj-pair"><button class="mj-btn" data-act="${running ? "pause" : "start"}">${running ? __("Pause") : __("Start")}</button>${finish}</div>${problem && problem.failed ? `<div class="mj-note">${h(problem.message)}</div>` : ""}${
				d.current.skippable ? `<div class="mj-pair"><button class="mj-btn" data-act="skip">${__("Skip, not needed")}</button></div>` : ""}`;
		} else if (d.status.startsWith("Waiting")) {
			actions = `<div class="mj-note">${d.status === "Waiting for Customer" ? __("On hold until the customer approves.") : __("On hold until the spares arrive.")}</div>`;
		} else if (!cur && d.blocking.length) {
			actions = `<div class="mj-note">${__("All tasks are done. Before delivery, complete: {0}", [d.blocking.map(h).join(", ")])}</div>`;
		} else if (d.status === "Ready") {
			actions = `<div class="mj-list" style="margin-top:12px"><div class="mj-line"><strong>${__("All tasks done. Ready to deliver.")}</strong></div></div>`;
		}
		const spares = d.spares
			.map((s) => {
				const over = s.used > s.qty;
				return `<div class="mj-line" style="min-height:66px"><span class="mj-grow"><strong>${h(s.name)}</strong>${s.kit ? ` <span class="mj-muted">${__("kit")}</span>` : ""}<br><span class="${over ? "mj-over" : "mj-muted"}">${
					over ? (s.qty ? __("{0} more than quoted ({1})", [num(s.used - s.qty), num(s.qty)]) : __("Not quoted")) : __("Quoted {0}", [num(s.qty)])
				}</span></span>
				${d.pick_mode === "need" ? `<span class="mj-qty">${num(s.qty)}</span>` : `<button class="mj-step" data-act="less" data-arg="${h(s.row)}" aria-label="${__("Use one less")}">&minus;</button><span class="mj-qty">${num(s.used)}</span>
				<button class="mj-step" data-act="more" data-arg="${h(s.row)}" aria-label="${__("Use one more")}">+</button>`}</div>`;
			})
			.join("");
		this.body.html(`<button class="mj-back" data-act="back">&lsaquo; ${__("My jobs")}</button>
			<div class="mj-row"><span class="mj-no big">${h(d.name)}</span><span class="mj-muted">${d.due_date ? __("Due {0}", [frappe.datetime.str_to_user(d.due_date)]) : ""}</span></div>
			<p style="margin:10px 0 14px">${h(piece({ ...d, ...d.details }))}${more(d)}<br>
			<span class="mj-muted">${d.previous_repairs ? __("Repaired {0} times before", [d.previous_repairs]) : __("First repair on record")}</span></p>
			<div class="mj-list">${d.tasks
				.map((t) => `<div class="mj-line"><span class="mj-dot ${t.done ? "done" : t === cur ? "cur" : ""}" aria-hidden="true">${t.skipped ? "&ndash;" : t.done ? "&#10003;" : ""}</span>
				<span class="mj-grow" style="font-weight:${t === cur ? 600 : 400}">${h(t.label)}${t.skipped ? `<br><span class="mj-muted">${h(t.skipped)}</span>` : ""}</span><span class="mj-muted">${hours(t)}</span></div>`)
				.join("")}</div>${actions}
			${d.rejection_reason ? `<div class="mj-note">${__("Rejected")}: ${h(d.rejection_reason)}</div>` : ""}
			${spares ? `<h2>${d.pick_mode === "need" ? __("Parts needed") : __("Parts used")}</h2><div class="mj-list">${spares}</div>` : ""}
			${d.pick_mode ? `<div class="mj-pair"><button class="mj-btn" data-act="pick">${__("Pick parts")}</button></div>` : ""}
			${d.reports.length ? `<h2>${__("Reports")}</h2><div class="mj-list">${d.reports.map((r) => `<div class="mj-line"><span class="mj-grow"><strong>${h(r.template)}</strong><br><span class="${r.result === "Fail" ? "mj-over" : "mj-muted"}">${__(r.status)}${r.result ? `, ${r.result === "Fail" ? __("failed") : __("passed")}` : ""}${
				r.required && !["Completed", "Approved"].includes(r.status) ? `, ${__("needed before delivery")}` : ""}</span></span><button class="btn btn-default" style="min-height:44px" data-act="report" data-arg="${h(r.template)}">${["Completed", "Approved"].includes(r.status) ? __("View") : __("Fill in")}</button></div>`).join("")}</div>` : ""}
			<div class="mj-pair"><button class="mj-btn" data-act="photo">${__("Add photo")}</button><button class="mj-btn" data-act="problem">${__("Report problem")}</button></div>
			${d.can_reject ? `<div class="mj-pair"><button class="mj-btn" data-act="inspection" data-arg="reject">${__("Reject, needs major part")}</button></div>` : ""}
			<div class="mj-photos">${d.photos.map((p) => `<a href="${h(p)}" target="_blank"><img src="${h(p)}" alt="${__("Job photo")}"></a>`).join("")}</div>`);
		if (running) {
			this.timer = setInterval(() => this.body.find(".mj-clock").text(this.clock(cur.hours * 3600 + cur.seconds + (Date.now() - this.ticked) / 1000)), 15000);
		}
	}
	clock(seconds) {
		const m = Math.floor(seconds / 60);
		return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`;
	}
	async act(method, args) {
		const d = await this.call(method, args);
		if (d) this.draw_job(d);
	}
	start() {
		return this.act("start", { task: this.d.current.name });
	}
	pause() {
		return this.act("pause", { task: this.d.current.name });
	}
	finish() {
		return this.act("finish", { task: this.d.current.name });
	}
	skip() {
		frappe.prompt({ fieldname: "reason", label: __("Why is {0} not needed?", [this.d.current.label]), fieldtype: "Small Text", reqd: 1 }, ({ reason }) => void this.act("skip", { task: this.d.current.name, reason }), __("Skip task"), __("Skip"));
	}
	report(template, el) {
		const section = (el && el.dataset.section) || null;
		clearInterval(this.timer);
		this.body.html(`<button class="mj-back" data-act="leave_report">&lsaquo; ${h(this.d.name)}</button><div class="mj-editor"></div>`);
		this.editor = new workshop_repair.ReportEditor({ wrapper: this.body.find(".mj-editor"), job: this.d.name, template, section, on_change: (_data, finished) => finished && this.show() });
	}
	leave_report() {
		if (this.editor && this.editor.dirty) frappe.confirm(__("Leave without saving this report?"), () => this.show());
		else this.show();
	}
	pick() {
		workshop_repair.pick_parts(this.d.name, () => this.show());
	}
	less(row) {
		return this.use(row, -1);
	}
	more(row) {
		return this.use(row, 1);
	}
	use(row, step) {
		const line = this.d.spares.find((s) => s.row === row);
		const qty = Math.max(0, flt(line.used) + step);
		if (qty !== line.used) return this.act("set_used", { job: this.d.name, row, qty });
	}
	problem() {
		frappe.prompt({ fieldname: "text", label: __("What is the problem?"), fieldtype: "Small Text", reqd: 1 }, async ({ text }) => {
			await this.call("report_problem", { job: this.d.name, text });
			frappe.show_alert({ message: __("Saved on the job for the supervisor"), indicator: "green" });
		}, __("Report problem"), __("Save"));
	}
	photo() {
		const input = $('<input type="file" accept="image/*" capture="environment">')[0];
		input.onchange = async () => {
			if (!input.files[0]) return;
			try {
				const data = await workshop_repair.read_photo(input.files[0]);
				await this.act("add_photo", { job: this.d.name, data });
			} catch (e) {
				if (!e.responseJSON && !e.status) frappe.msgprint(__("The photo could not be read"));
			}
		};
		input.click();
	}

	// ---- inspection

	inspection(mode) {
		clearInterval(this.timer);
		const late = mode === "reject";
		this.ins = { late, result: late ? "Rejected" : null, reason: "", spares: [] };
		this.draw_inspection();
	}
	draw_inspection() {
		const d = this.d, s = this.ins, rejected = s.result === "Rejected";
		const pick = (r) => `<button class="mj-btn ${s.result === r ? "on" : ""}" aria-pressed="${s.result === r}" data-act="result" data-arg="${r}">${__(r)}</button>`;
		const left = d.occasional.filter((o) => !s.spares.some((x) => x.spare === o.spare));
		this.body.html(`<button class="mj-back" data-act="show">&lsaquo; ${h(d.name)}</button>
			<div class="mj-row"><span class="mj-no big">${h(d.name)}</span><strong>${__("Inspection")}</strong></div>
			<p style="margin:10px 0 0">${h(piece({ ...d, ...d.details }))}</p>
			${s.late ? "" : `<h2>${__("Result")}</h2><div class="mj-pair" style="margin-top:0">${pick("Repairable")}${pick("Rejected")}</div>`}
			${rejected ? `<h2><label for="mj-reason" style="margin:0;font-weight:600">${__("Reason")}</label></h2><textarea id="mj-reason">${h(s.reason)}</textarea>
				<h2>${__("Occasional spares needed")}</h2><div class="mj-list">
				${s.spares.map((x, i) => `<div class="mj-line"><span class="mj-grow"><strong>${h(x.spare_name || x.spare)}</strong>${x.spare_name ? `<br><span class="mj-muted">${h(x.spare)}</span>` : ""}</span>
					<button class="mj-step" data-act="spare_less" data-arg="${i}" aria-label="${__("One less")}">&minus;</button><span class="mj-qty">${num(x.qty)}</span>
					<button class="mj-step" data-act="spare_more" data-arg="${i}" aria-label="${__("One more")}">+</button></div>`).join("")}
				${left.map((o) => `<div class="mj-line"><span class="mj-grow">${h(o.spare_name || o.spare)}<br><span class="mj-muted">${h(o.spare)}</span></span>
					<button class="btn btn-default" style="min-height:44px" data-act="spare_add" data-arg="${h(o.spare)}">${__("Add")}</button></div>`).join("")}
				<div class="mj-line"><button class="mj-back" data-act="spare_other">${__("Add another spare")}</button></div></div>
				<div class="mj-note">${__("This job goes on hold until the customer approves the spares. Other jobs continue.")}</div>` : ""}
			<div class="mj-pair"><button class="mj-btn primary" data-act="send">${__("Send to supervisor")}</button></div>`);
	}
	keep() {
		const box = this.body.find("#mj-reason");
		if (box.length) this.ins.reason = box.val();
	}
	result(r) {
		this.keep();
		this.ins.result = r;
		this.draw_inspection();
	}
	spare_add(spare) {
		this.keep();
		const o = this.d.occasional.find((x) => x.spare === spare);
		this.ins.spares.push({ ...o, qty: flt(o.qty) || 1 });
		this.draw_inspection();
	}
	spare_more(i) {
		this.keep();
		this.ins.spares[i].qty += 1;
		this.draw_inspection();
	}
	spare_less(i) {
		this.keep();
		this.ins.spares[i].qty -= 1;
		if (this.ins.spares[i].qty <= 0) this.ins.spares.splice(i, 1);
		this.draw_inspection();
	}
	spare_other() {
		this.keep();
		const dialog = new frappe.ui.Dialog({
			title: __("Add spare"),
			fields: [
				{
					fieldname: "spare", label: __("Part no or name"), fieldtype: "Autocomplete", reqd: 1, options: [],
					get_query: () => ({ query: API + "search_spares" }),
				},
				{ fieldname: "qty", label: __("Quantity"), fieldtype: "Float", default: 1, reqd: 1 },
			],
			primary_action_label: __("Add"),
			primary_action: ({ spare, qty }) => {
				if (flt(qty) <= 0) return frappe.msgprint(__("Enter a quantity above zero"));
				const known = this.ins.spares.find((x) => x.spare === spare);
				if (known) known.qty += flt(qty);
				else this.ins.spares.push({ spare, qty: flt(qty) });
				dialog.hide();
				this.draw_inspection();
			},
		});
		dialog.show();
	}
	async send() {
		this.keep();
		const s = this.ins;
		if (!s.result) return frappe.msgprint(__("Choose Repairable or Rejected"));
		if (s.result === "Rejected" && !s.reason.trim()) return frappe.msgprint(__("Write the reason for rejection"));
		if (s.result === "Rejected" && !s.spares.length) return frappe.msgprint(__("Add at least one occasional spare"));
		const d = await this.call("inspect", { job: this.d.name, result: s.result, reason: s.reason, spares: JSON.stringify(s.spares.map(({ spare, qty }) => ({ spare, qty }))) });
		if (!d) return;
		frappe.show_alert({ message: __("Inspection saved"), indicator: "green" });
		this.draw_job(d);
	}
}
