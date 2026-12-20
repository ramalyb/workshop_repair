frappe.pages["workshop-board"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Workshop Board"), single_column: true });
	wrapper.board = new WorkshopBoard(page);
};
frappe.pages["workshop-board"].on_page_show = function (wrapper) {
	wrapper.board && wrapper.board.load();
};

const STAGES = ["Inspection", "Waiting for Customer", "Waiting for Spares", "Repair", "Testing", "Ready", "Return Unrepaired"];

class WorkshopBoard {
	constructor(page) {
		this.page = page;
		this.filter = "All";
		this.project = page.add_field({ fieldname: "project", label: __("Project"), fieldtype: "Link", options: "Project", change: () => this.load() });
		page.set_secondary_action(__("Refresh"), () => this.load());
		this.body = $('<div class="wb"></div>').appendTo(page.main);
		this.body.on("click", "[data-filter]", (e) => {
			this.filter = e.currentTarget.dataset.filter;
			this.render();
		});
	}
	async load() {
		const { message } = await frappe.call("workshop_repair.project.get_board", { project: this.project.get_value() || null });
		this.data = message;
		this.render();
	}
	render() {
		const { jobs, today } = this.data;
		const esc = frappe.utils.escape_html;
		const late = (j) => j.due_date && j.due_date < today && j.status !== "Ready";
		const hold = (j) => j.status.startsWith("Waiting");
		const tests = { All: () => true, Late: late, "On Hold": hold, Unassigned: (j) => !j.technician_name };
		const shown = jobs.filter(tests[this.filter]);
		const ready = jobs.filter((j) => j.status === "Ready").length;
		const card = (j) => {
			let flag = "";
			if (late(j)) flag = `<span class="wb-flag">${__("{0} days late", [frappe.datetime.get_day_diff(today, j.due_date)])}</span>`;
			else if (hold(j)) flag = `<span class="wb-flag hold">${__("On hold")}</span>`;
			let note = j.technician_name || __("Not assigned");
			if (j.status === "Waiting for Customer") note = j.extra_quotation ? __("Extra quotation made") : j.quotation ? __("Quotation made") : __("Needs quotation");
			return `<a class="wb-card" href="${frappe.utils.get_form_link("Repair Job", j.name)}"><span class="wb-no">${esc(j.name)}</span>
				<strong>${esc([j.repair_type, j.item_code].filter(Boolean).join(" "))}</strong>${j.stage || j.compressor_tag_no ? `<span>${esc([j.stage && `${__("Compressor Stage")} ${j.stage}`, j.compressor_tag_no].filter(Boolean).join(", "))}</span>` : ""}<span class="wb-muted">${esc(j.customer || "")}</span><span>${esc(note)}</span>
				${j.due_date ? `<span class="wb-muted">${__("Due {0}", [frappe.datetime.str_to_user(j.due_date)])}</span>` : ""}${flag}</a>`;
		};
		this.body.html(`<div class="wb-top"><div><div class="wb-title">${__("{0} jobs in the workshop", [jobs.length])}</div>
			<div class="wb-sub">${__("{0} late, {1} on hold, {2} ready to deliver", [jobs.filter(late).length, jobs.filter(hold).length, ready])}</div></div>
			<div class="wb-filters">${Object.keys(tests).map((f) => `<button type="button" data-filter="${f}" aria-pressed="${f === this.filter}">${__(f)}</button>`).join("")}</div></div>
			<div class="wb-scroll"><div class="wb-cols">${STAGES.map((s) => {
				const list = shown.filter((j) => j.status === s);
				return `<section class="wb-col ${s.startsWith("Waiting") ? "wait" : ""}"><h3><span>${s === "Return Unrepaired" ? __("Unrepaired") : __(s)}</span><span>${list.length}</span></h3>${list.map(card).join("")}</section>`;
			}).join("")}</div></div>`);
	}
}
