"""Reads valve and compressor details from an item's description."""

import re

import frappe
from frappe import _
from frappe.utils import strip_html

NO = r"(?:numbers|number|nos|no|num|#)\s*\.?"
# Longest labels first, so "Compressor Model" is never read as "Model"
LABELS = (
	("compressor_serial_no", rf"(?:compressor|comp\.?)\s+(?:serial|s/?n|sr\.?)\s*(?:{NO})?"),
	("compressor_tag_no", rf"(?:compressor|comp\.?|equipment)\s+tag\s*(?:{NO})?"),
	("compressor_make", r"(?:compressor|comp\.?)\s+(?:make|manufacturer)"),
	("compressor_model", rf"(?:compressor|comp\.?)\s+model\s*(?:{NO})?"),
	("stage", rf"(?:compressor|comp\.?)\s+stage\s*(?:{NO})?"),
	(None, r"(?:compressor|comp\.?)\s+[a-z]+"),
	("hoerbiger_material_no", rf"hoerbiger\s+(?:material|mat\.?|part|item)\s*(?:{NO})?"),
	("oem_material_no", rf"oem\s+(?:material|mat\.?|part|item)?\s*(?:{NO})?"),
	("valve_type", r"(?:valve\s+)?type"),
	("stage", rf"stage\s*(?:{NO})?"),
	("compressor_tag_no", rf"tag\s*(?:{NO})?"),
)
PATTERN = re.compile("|".join(rf"(?P<l{i}>(?<![\w/-]){p}\s*:[\s:]*)" for i, (_f, p) in enumerate(LABELS)), re.I)
FIELDS = ("hoerbiger_material_no", "oem_material_no", "valve_type", "stage", "compressor_make", "compressor_model", "compressor_serial_no", "compressor_tag_no")
LISTS = {"stage": "Compressor Stage", "compressor_make": "Compressor Make", "compressor_model": "Compressor Model"}
EMPTY = {"", "-", "--", "na", "n/a", "n.a", "n.a.", "nil", "none", "tbc", "tba"}


def parse(description):
	text = re.sub(r"(?i)<br\s*/?>|</?(?:p|div|li|tr|h\d)(?:\s[^>]*)?>", "\n", description or "")
	text = re.sub(r"(?i)</t[dh]>", " ", text)
	text = frappe.utils.cstr(strip_html(text))
	for code, char in (("&nbsp;", " "), ("\xa0", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&#39;", "'")):
		text = text.replace(code, char)
	out = {}
	# A value ends at the next line or the next known label, so one-line descriptions work too
	for line in text.splitlines():
		matches = list(PATTERN.finditer(line))
		for i, match in enumerate(matches):
			field = LABELS[int(match.lastgroup[1:])][0]
			end = matches[i + 1].start() if i + 1 < len(matches) else len(line)
			value = " ".join(line[match.end():end].split()).strip(" ,;|/")
			if field and field not in out and value.lower() not in EMPTY:
				out[field] = value[:140]
	if "stage" in out:
		number = re.fullmatch(r"(\d+)\s*(?:st|nd|rd|th)?", out["stage"], re.I)
		if number:
			out["stage"] = number[1].zfill(2)
	return out


def match_list(doctype, value):
	wanted = " ".join(value.lower().split())
	for name in frappe.get_all(doctype, pluck="name", limit_page_length=0):
		if " ".join(name.lower().split()) == wanted:
			return name


def split(value):
	return [v.strip() for v in re.split(r"[,;&\n]| and ", value or "") if v.strip()]


def compressors(details):
	"""Machines this part fits. Serial and tag are paired by position when the counts agree."""
	serials, tags = split(details.get("compressor_serial_no")), split(details.get("compressor_tag_no"))
	if serials and len(serials) == len(tags):
		return [f"{s} / {t}" for s, t in zip(serials, tags)]
	return serials + tags


def read_item(item_code):
	"""Details ready for the form: values, values missing from the dropdown lists, and the machines."""
	found = parse(frappe.db.get_value("Item", item_code, "description"))
	values, missing = dict(found), {}
	for field, doctype in LISTS.items():
		if field in found:
			name = match_list(doctype, found[field])
			values[field] = name
			if not name:
				missing[field] = found[field]
				del values[field]
	return {"values": values, "missing": missing, "compressors": compressors(found)}


def apply_compressor(values, compressor, machines, found):
	"""Keep only the chosen machine's serial and tag."""
	compressor = (compressor or "").strip()
	if not compressor:
		return
	if " / " in compressor:
		values["compressor_serial_no"], values["compressor_tag_no"] = [v.strip() for v in compressor.split(" / ", 1)]
	elif compressor in split(found.get("compressor_tag_no")):
		values["compressor_tag_no"] = compressor
	else:
		values["compressor_serial_no"] = compressor


@frappe.whitelist()
def item_details(item_code):
	frappe.has_permission("Workshop Material", "read", throw=True)
	return read_item(item_code)


@frappe.whitelist()
def compressor_options(item_code=None, txt=None, **kwargs):
	frappe.has_permission("Workshop Material", "read", throw=True)
	options = read_item(item_code)["compressors"] if item_code else []
	return [{"value": o, "label": o} for o in options if (txt or "").lower() in o.lower()]


# Compressor serial and tag numbers belong to one machine, so they are never copied to the part
PART_LABELS = {
	"hoerbiger_material_no": "Hoerbiger Material No", "oem_material_no": "OEM Material No", "valve_type": "Type", "stage": "Stage",
	"compressor_make": "Compressor Make", "compressor_model": "Compressor Model",
}


def compare_with_item(material):
	"""What the part's description lacks, and what it says differently."""
	found = parse(frappe.db.get_value("Item", material.item_code, "description"))
	same = lambda a, b: " ".join(str(a).lower().split()) == " ".join(str(b).lower().split())
	missing = {f: material.get(f) for f in PART_LABELS if material.get(f) and not found.get(f)}
	different = {f: {"item": found[f], "material": material.get(f)} for f in PART_LABELS if material.get(f) and found.get(f) and not same(found[f], material.get(f))}
	return missing, different


def add_lines(description, values):
	"""Add "Label: value" lines at the end and leave the existing text as it is."""
	description = (description or "").rstrip()
	if description and not re.search(r"<\w", description):
		description = "".join(f"<p>{line}</p>" for line in description.splitlines() if line.strip())
	lines = "".join(f"<p>{PART_LABELS[f]}: {frappe.utils.escape_html(v)}</p>" for f, v in values.items())
	if re.match(r'<div class="ql-editor', description) and description.endswith("</div>"):
		return description[: -len("</div>")] + lines + "</div>"
	return description + lines


@frappe.whitelist()
def preview_save_to_item(material):
	doc = frappe.get_doc("Workshop Material", material)
	doc.check_permission("read")
	if not doc.item_code:
		frappe.throw(_("Choose the Part No first"))
	missing, different = compare_with_item(doc)
	return {
		"item_code": doc.item_code,
		"add": [{"label": _(PART_LABELS[f]), "value": v} for f, v in missing.items()],
		"different": [{"label": _(PART_LABELS[f]), **v} for f, v in different.items()],
	}


@frappe.whitelist(methods=["POST"])
def save_to_item(material):
	"""Add details missing from the part's description, so the next pieces with this part number load them."""
	doc = frappe.get_doc("Workshop Material", material)
	doc.check_permission("read")
	if not doc.item_code:
		frappe.throw(_("Choose the Part No first"))
	item = frappe.get_doc("Item", doc.item_code)
	item.check_permission("write")
	missing, _different = compare_with_item(doc)
	if not missing:
		return 0
	item.description = add_lines(item.description, missing)
	item.save()
	return len(missing)


@frappe.whitelist(methods=["POST"])
def add_to_list(field, value, make=None):
	doctype = LISTS.get(field)
	if not doctype:
		frappe.throw(_("Unknown list"))
	value = " ".join((value or "").split())
	existing = match_list(doctype, value)
	if existing:
		return existing
	doc = frappe.new_doc(doctype)
	doc.set({"stage": "stage", "compressor_make": "make", "compressor_model": "model"}[field], value)
	if field == "compressor_model":
		doc.make = make
	return doc.insert().name


@frappe.whitelist()
def scan_items():
	"""Makes, models and stages used in item descriptions but not in the lists yet."""
	frappe.has_permission("Compressor Make", "create", throw=True)
	makes, models, stages = {}, {}, {}
	for description in frappe.get_all("Item", or_filters=[["description", "like", "%Compressor%:%"], ["description", "like", "%Stage%:%"]], pluck="description", limit_page_length=0):
		found = parse(description)
		make, model, stage = found.get("compressor_make"), found.get("compressor_model"), found.get("stage")
		if make:
			makes.setdefault(make.lower(), make)
		if make and model:
			models.setdefault(model.lower(), {"model": model, "make": makes[make.lower()]})
		if stage:
			stages.setdefault(stage.lower(), stage)
	new = lambda doctype, values: {k: v for k, v in values.items() if k not in {" ".join(n.lower().split()) for n in frappe.get_all(doctype, pluck="name", limit_page_length=0)}}
	return {
		"makes": sorted(new("Compressor Make", makes).values()),
		"models": sorted(new("Compressor Model", models).values(), key=lambda m: (m["make"], m["model"])),
		"stages": sorted(new("Compressor Stage", stages).values()),
	}


@frappe.whitelist(methods=["POST"])
def add_scanned(makes=None, models=None, stages=None):
	added = 0
	for make in frappe.parse_json(makes or "[]"):
		add_to_list("compressor_make", make)
		added += 1
	for stage in frappe.parse_json(stages or "[]"):
		add_to_list("stage", stage)
		added += 1
	for row in frappe.parse_json(models or "[]"):
		make = match_list("Compressor Make", row["make"])
		if make:
			add_to_list("compressor_model", row["model"], make)
			added += 1
	return added


@frappe.whitelist(methods=["POST"])
def fill_existing():
	"""Fill empty details on materials from their item descriptions."""
	frappe.has_permission("Workshop Material", "write", throw=True)
	changed = 0
	for name in frappe.get_all("Workshop Material", {"item_code": ["is", "set"]}, pluck="name", limit_page_length=0):
		doc = frappe.get_doc("Workshop Material", name)
		if doc.fill_details():
			doc.save()
			changed += 1
	return changed
