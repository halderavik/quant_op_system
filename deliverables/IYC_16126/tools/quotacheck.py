import xlrd, sys, re, xml.etree.ElementTree as ET
sys.stdout.reconfigure(encoding="utf-8")
xmlp, xlsp = sys.argv[1], sys.argv[2]
root = ET.parse(xmlp).getroot()
labels = {}
order = {}
i = 0
for el in root.iter():
    i += 1
    if el.get("label") and el.tag not in ("row","col","choice","noanswer","looprow","loopvar","res","group"):
        labels[el.get("label")] = {c.get("label") for c in el if c.tag in ("row","col","choice","noanswer")}
        order.setdefault(el.get("label"), i)
b = xlrd.open_workbook(xlsp)
defs = {}
d = b.sheet_by_name("defines")
for r in range(d.nrows):
    v = d.row_values(r)
    if v[0]: defs[str(v[0]).strip()] = str(v[1]).strip()
probs = []
for name, cond in defs.items():
    if cond == "plus": continue
    for q, rest in re.findall(r"\b([A-Za-z_]\w*)((?:\.[rc]\w+)+)", cond):
        if q not in labels: probs.append(f"define {name}: {q} not in XML ({cond})"); continue
        for part in rest.split(".")[1:]:
            if part not in labels[q] and part not in ("any","count","val","ival"):
                probs.append(f"define {name}: {q}.{part} not a row/col of {q}")
calls = {el.get("sheet"): el for el in root.iter("quota")}
sheets = {s.name for s in b.sheets()} - {"defines"}
for s in sheets - set(calls): probs.append(f"sheet {s} never called by a <quota>")
for s in set(calls) - sheets: probs.append(f"<quota sheet={s}> has no sheet in quota.xls")
for s in b.sheets():
    if s.name == "defines": continue
    for r in range(s.nrows):
        for c in s.row_values(r):
            c = str(c).strip()
            if c and not c.startswith("#") and not re.fullmatch(r"inf|\d+(\.0)?", c) and c not in defs:
                probs.append(f"sheet {s.name}: marker {c} not in defines")
    # placement
    call = calls.get(s.name)
    if call is None: continue
    pos = None
    j = 0
    for el in root.iter():
        j += 1
        if el is call: pos = j
    used = set()
    for r in range(s.nrows):
        for c in s.row_values(r):
            c = str(c).strip()
            if c in defs and defs[c] != "plus":
                used |= set(re.findall(r"\b([A-Za-z_]\w*)\.[rc]\w+", defs[c]))
    for q in used:
        if q in order and order[q] > pos:
            probs.append(f"<quota sheet={s.name}> comes before {q}, which its markers read")
print("\n".join(sorted(set(probs))) or "no problems")
