import pathlib
"""Apply the scripting/QA team's review fixes to the IYC 16126 Decipher XML.

Usage: python fix_iyc.py SOURCE.xml OUT.xml
"""

import re
import sys

from lxml import etree

SRC, OUT = sys.argv[1], sys.argv[2]
parser = etree.XMLParser(strip_cdata=False, remove_blank_text=False)
tree = etree.parse(SRC, parser)
root = tree.getroot()
QTAGS = {"radio", "checkbox", "select", "text", "textarea", "number", "float", "html"}
log: list[str] = []


def by_label(label, tags=QTAGS | {"loop", "quota", "block", "exec", "term", "goto"}):
    for el in root.iter():
        if isinstance(el.tag, str) and el.get("label") == label and el.tag in tags:
            return el
    raise KeyError(label)


def hidden(el) -> bool:
    return isinstance(el.tag, str) and el.tag in QTAGS and "execute" in (el.get("where") or "")


def new(tag, text=None, **attrs):
    el = etree.Element(tag, {k: v for k, v in attrs.items() if v is not None})
    if text is not None:
        el.text = text
    return el


def set_rich(el, markup):
    """Replace an element's content with inline markup such as 'a <b>b</b> c'."""
    for child in list(el):
        el.remove(child)
    frag = etree.fromstring(f"<x>{markup}</x>")
    el.text = frag.text
    for child in frag:
        el.append(child)


def indent_tail(el, like):
    el.tail = like.tail


# ---------------------------------------------------------------- 1. resources inline
res = {r.get("label"): "".join(r.itertext()) for r in root.iter("res")}
pipe = re.compile(r"\$\{res\.(\w+)\}")
for el in root.iter():
    if not isinstance(el.tag, str):
        continue
    if el.text and "${res." in el.text:
        el.text = pipe.sub(lambda m: res[m.group(1)], el.text)
    if el.tail and "${res." in el.tail:
        el.tail = pipe.sub(lambda m: res[m.group(1)], el.tail)
for r in list(root.iter("res")):
    r.getparent().remove(r)
log.append(f"Inlined and removed {len(res)} <res> tags (static text needs none).")

# ---------------------------------------------------------------- 2. redundant attributes
n_opt = n_atl = 0
for el in root.iter():
    if not isinstance(el.tag, str) or el.tag not in QTAGS:
        continue
    if el.get("optional") == "0":
        del el.attrib["optional"]
        n_opt += 1
    if el.tag == "checkbox":
        if el.get("atleast") == "0" and el.get("optional") == "1":
            del el.attrib["atleast"]
            n_atl += 1
        elif el.get("atleast") == "1" and el.get("optional") != "1":
            del el.attrib["atleast"]
            n_atl += 1
log.append(f'Removed {n_opt} optional="0" and {n_atl} redundant atleast attributes.')

# ---------------------------------------------------------------- 3. intro before S1
s1 = by_label("S1")
intro = new(
    "html",
    "Thank you for agreeing to participate in this study. This survey is for research purposes only. "
    "You will never be asked to buy anything, and no one will contact you as a result of your answers. "
    "This survey will take about 18-20 minutes to complete. To make sure we get the right mix of "
    "respondents, please answer the following questions…",
    label="S1_INTRO",
    where="survey",
)
s1.addprevious(intro)
indent_tail(intro, s1)
sus = new("suspend")
s1.addprevious(sus)
indent_tail(sus, s1)

# ---------------------------------------------------------------- 4. S3 box size
by_label("S3").set("size", "5")

# ---------------------------------------------------------------- 5. region marker from S3a
state = by_label("S3_STATE")
region = new("radio", label="hRegion", optional="1", where="execute,survey,report")
set_rich(region, "")
region.append(new("title", "Region from S3 ZIP code (S3a division)"))
for code, text in [(1, "West"), (2, "Midwest"), (3, "South"), (4, "Northeast")]:
    region.append(new("row", text, label=f"r{code}", value=str(code)))
state.addnext(region)
indent_tail(region, state)
fill = region.getnext()
while not (isinstance(fill.tag, str) and fill.tag == "exec"):
    fill = fill.getnext()
# Reason: Decipher refuses to read S3a on the page that sets it ("Data reference to S3a
# which does not have data yet"), so the region comes from the division just found.
fill.text += (
    "\nREGION_OF = {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3, 7: 3, 8: 4, 9: 4}"
    "\nfor d in DIVISION:"
    "\n    if st and st in DIVISION[d].split():"
    "\n        hRegion.val = hRegion.attr('r%d' % REGION_OF[d]).index"
)

# ---------------------------------------------------------------- 6. unused helper
helper = by_label("HID_Q25a_CURRENT")
prev = helper.getprevious()
while prev is not None and not isinstance(prev.tag, str):
    p2 = prev.getprevious()
    prev.getparent().remove(prev)
    prev = p2
helper.getparent().remove(helper)
log.append("Removed HID_Q25a_CURRENT: nothing in the survey reads it (reviewers saw it as an extra question after Q1).")

# ---------------------------------------------------------------- 7. stub punches from the questionnaire
RECODE = {
    # question: [(questionnaire code, Q7 row it is aware at, or None)]
    "Q9": [(1, "r1"), (2, "r2"), (3, "r12"), (4, "r14"), (5, "r7"), (6, "r20"), (7, None), (98, None), (99, None)],
    "Q10": [(1, "r1"), (2, "r19"), (3, "r8"), (4, "r9"), (5, "r17"), (6, "r18"), (7, "r7"), (8, "r20"), (9, "r21"), (10, None), (98, None), (99, None)],
    "Q12": [(1, "r1"), (2, "r14"), (3, "r12"), (4, "r2"), (5, "r18"), (6, "r8"), (7, "r19"), (8, "r10"), (9, "r5"), (10, "r9"), (11, "r7"), (12, "r17"), (99, None)],
}
for label, plan in RECODE.items():
    q = by_label(label)
    rows = [c for c in q if isinstance(c.tag, str) and c.tag == "row"]
    assert len(rows) == len(plan), (label, len(rows), len(plan))
    for row, (code, aware) in zip(rows, plan, strict=True):
        row.set("label", f"r{code}")
        if aware:
            row.set("cond", f"Q7.{aware}")
    q.attrib.pop("rowCond", None)
    cond = q.get("cond") or ""
    cond = re.sub(r"\s*and Q7\.any$", "", cond).replace("((Q1b.r1))", "Q1b.r1").replace("((Q1b.r2))", "Q1b.r2")
    if cond in ("", "Q7.any"):
        q.attrib.pop("cond", None)
    else:
        q.set("cond", cond)
    for c in list(q):
        if not isinstance(c.tag, str) and any(w in (c.text or "") for w in ("Q7.any", "ALWAYS SHOW PRIVATE LABEL", "to filter Field Day", "anchors Other (Specify)")):
            q.remove(c)
log.append("Q9, Q10, Q12: rows carry the questionnaire's own codes; awareness at Q7 is a row cond, and cond+rowCond are no longer used together.")

# ---------------------------------------------------------------- 8. Q12 RI, Q12a as a loop per brand
q12 = by_label("Q12")
q12.find("title").text = "Have you read, seen, or heard anything about these brands in the last 3 months?"
set_rich(q12.find("comment"), "<i>This could include advertising, news stories, social media posts, influencer content, in-store displays, word of mouth, etc. Select all that apply.</i>")
q12a = by_label("Q12a")
sources = [c for c in q12a if isinstance(c.tag, str) and c.tag == "col"]
brands = [(c.get("label"), "".join(c.itertext())) for c in q12 if isinstance(c.tag, str) and c.tag == "row" and c.get("label") != "r99"]
loop = new("loop", label="L_Q12a", vars="brand")
block = etree.SubElement(loop, "block", label="BLK_L_Q12a")
inner = etree.SubElement(block, "checkbox", label="Q12a_[loopvar: label]", shuffle="rows")
etree.SubElement(inner, "title")
set_rich(inner.find("title"), "Where did you read, see, or hear about <b>[loopvar: brand]</b>?")
set_rich(etree.SubElement(inner, "comment"), "<i>Select all that apply.</i>")
for col in sources:
    code = col.get("value") or col.get("label")[1:]
    row = etree.SubElement(inner, "row", label=f"r{code}")
    row.text = "".join(col.itertext())
    if code == "98":
        row.set("open", "1")
        row.set("openSize", "25")
        row.set("randomize", "0")
    if code == "99":
        row.set("exclusive", "1")
        row.set("randomize", "0")
etree.SubElement(block, "suspend")
for label, text in brands:
    lr = etree.SubElement(loop, "looprow", label=label[1:], cond=f"Q12.{label}")
    etree.SubElement(lr, "loopvar", name="brand").text = text
old98 = by_label("Q12a_98")
for gone in (old98,):
    nxt = gone.getnext()
    if isinstance(nxt.tag, str) and nxt.tag == "suspend":
        nxt.getparent().remove(nxt)
    gone.getparent().remove(gone)
q12a.addprevious(loop)
indent_tail(loop, q12a)
q12a.getparent().remove(q12a)
log.append("Q12a: asked in a loop for each brand chosen at Q12, brand piped in bold, Other (Specify) has its own box.")

# ---------------------------------------------------------------- 9. Q2 wording per the questionnaire
q2 = by_label("Q2")
q2.find("title").text = "Thinking about each of the following categories, what are the top brand names that come to mind for each?"
q2_rows = {c.get("label"): c for c in q2 if isinstance(c.tag, str) and c.tag == "row"}
set_rich(q2_rows["r1"], "<b>Cooking &amp; Baking Prep brands</b> (e.g., parchment paper, baking cups, baking pans, roasting bags, cheesecloth, etc.)")
set_rich(q2_rows["r2"], "<b>Food Prep &amp; Storage brands</b> (e.g., sandwich/snack bags, wax paper, aluminum foil, etc.)")
set_rich(q2_rows["r3"], "<b>Coffee Filter brands</b>")


# ---------------------------------------------------------------- 10. bold words from the questionnaire
def bold(label, phrase):
    title = by_label(label).find("title")
    text = title.text or ""
    at = text.find(phrase)
    assert at >= 0, (label, phrase)
    b = etree.Element("b")
    b.text = phrase
    b.tail = text[at + len(phrase):]
    title.text = text[:at]
    title.insert(0, b)


for label, phrase in [
    ("Q3", "seen"),
    ("Q4", "purchased"),
    ("Q6", "just"),
    ("Q6a", "from an eco-friendly or environmentally friendly brand"),
    ("Q9", "parchment baking paper or sheets"),
    ("Q10", "sandwich or snack bags"),
    ("Q14_[loopvar: label]", "the first time"),
    ("Q15_[loopvar: label]", "used before"),
    ("Q17", "typically purchase"),
    ("Q17a", "grocery stores or supermarkets"),
    ("Q30", "If You Care"),
    ("Q33", "If You Care"),
    ("Q35", "If You Care"),
]:
    bold(label, phrase)

# Piped text in bold, wherever a loop or pipe inserts it into a title.
n_pipe = 0
for title in list(root.iter("title")):
    markup = etree.tostring(title, encoding=str, with_tail=False)
    inner_xml = markup[markup.index(">") + 1 : markup.rindex("<")]
    if "[loopvar: item]" in inner_xml and "<b>[loopvar: item]</b>" not in inner_xml:
        inner_xml = re.sub(r'\sxmlns(:\w+)?="[^"]*"', "", inner_xml)
        set_rich(title, inner_xml.replace("[loopvar: item]", "<b>[loopvar: item]</b>"))
        n_pipe += 1
log.append(f"Bolded the questionnaire's bold words and {n_pipe} piped inserts.")

# ---------------------------------------------------------------- 11. respondent instructions in italics, ending in a full stop
n_ri = 0
for comment in root.iter("comment"):
    if comment.find("i") is not None:
        continue
    text = "".join(comment.itertext()).strip()
    if not text:
        continue
    if text[-1] not in ".?!":
        text += "."
    set_rich(comment, f"<i>{etree.Element('x').text or ''}{text.replace('&', '&amp;').replace('<', '&lt;')}</i>")
    n_ri += 1
log.append(f"{n_ri} respondent instructions set in italics with a closing full stop, as the questionnaire shows them.")

# ---------------------------------------------------------------- 12. images on rows, not stacked in the question text
for label, names in [("Q3", None), ("Q4", None)]:
    q = by_label(label)
    title = q.find("title")
    imgs = [c for c in title if c.tag == "img"]
    for child in list(title):
        if child.tag in ("img", "br"):
            title.remove(child)  # Reason: a removed child's tail is whitespace here
    if len(title):
        title[-1].tail = (title[-1].tail or "").rstrip()
    for c in list(q):
        if not isinstance(c.tag, str) and ("Product names are displayed" in (c.text or "") or "brand-scrubbed product image instead" in (c.text or "")):
            q.remove(c)
    rows = [c for c in q if isinstance(c.tag, str) and c.tag == "row"]
    for row, img in zip(rows, imgs, strict=False):
        brand = "".join(row.itertext())
        row.set("alt", brand)
        for child in list(row):
            row.remove(child)
        row.text = None
        row.append(etree.Element("img", src=img.get("src"), alt="Product image"))
q33 = by_label("Q33")
title = q33.find("title")
for child in list(title):
    if child.tag in ("img", "br"):
        title.remove(child)
if len(title):
    title[-1].tail = (title[-1].tail or "").rstrip()
q33.insert(list(q33).index(title) + 1, etree.Comment(" PROGRAMMER TODO: add each product's website image to its row once IYC supplies the files "))
log.append("Q3/Q4: masked images moved onto the rows (brand name kept as the row alt for reports only). Q33: broken image list removed from the question text.")

# ---------------------------------------------------------------- 13. category headers (Q17, Q33)
GROUPS = {
    "Q17": [("Grocery", [1]), ("Club", [2, 3, 4]), ("National Retailers", [5, 6]),
            ("Natural/Specialty", [7, 8, 9, 10, 11, 25, 26, 12]), ("Online/eCommerce", [13, 14, 15, 16, 17, 18]),
            ("Dollar Stores", [19, 20, 21]), ("Drug Stores", [22, 23, 24])],
    "Q33": [("Baking", [1, 2, 3, 4, 5, 6, 7]), ("Cooking", [8, 9]), ("Wraps", [10, 11, 12, 13]),
            ("Coffee/Tea Filters", [14, 15, 16, 17]), ("Household", [18, 19, 20, 21]), ("Trash Bags", [22, 23])],
}
for label, groups in GROUPS.items():
    q = by_label(label)
    rows = {c.get("label"): c for c in q if isinstance(c.tag, str) and c.tag == "row"}
    first = next(iter(rows.values()))
    for index, (name, codes) in enumerate(groups, start=1):
        g = etree.Element("group", label=f"g{index}")
        g.text = name
        first.addprevious(g)
        for code in codes:
            rows[f"r{code}"].set("groups", f"g{index}")
    # Reason: Decipher refuses a list where some rows have a group and others none, so
    # Other (Specify) gets its own group at the end.
    other = etree.Element("group", label=f"g{len(groups) + 1}")
    other.text = "Other"
    first.addprevious(other)
    rows["r98"].set("groups", other.get("label"))
    for c in list(q):
        if not isinstance(c.tag, str) and "Code 12 has randomize" in (c.text or ""):
            q.remove(c)
q17_exec = by_label("Q17").getprevious()
while not (isinstance(q17_exec.tag, str) and q17_exec.tag == "exec"):
    q17_exec = q17_exec.getprevious()
q33_exec = etree.Element("exec")
q33_exec.text = (
    "q33_groups = [['r1', 'r2', 'r3', 'r4', 'r5', 'r6', 'r7'], ['r8', 'r9'], ['r10', 'r11', 'r12', 'r13'],"
    " ['r14', 'r15', 'r16', 'r17'], ['r18', 'r19', 'r20', 'r21'], ['r22', 'r23']]\n"
    "random.shuffle(q33_groups)\n"
    "q33_index = {}\n"
    "for q33_row in Q33.rows:\n"
    "    q33_index[q33_row.label] = q33_row.index\n"
    "q33_order = []\n"
    "for q33_group in q33_groups:\n"
    "    q33_members = q33_group[:]\n"
    "    random.shuffle(q33_members)\n"
    "    for q33_label in q33_members:\n"
    "        q33_order.append(q33_index[q33_label])\n"
    "q33_order.append(q33_index['r98'])\n"
    "Q33.rows.order = q33_order"
)
q33.addprevious(q33_exec)
indent_tail(q33_exec, q33)
log.append("Q17 and Q33: category headers as <group> elements; Q33 now keeps its categories together like Q17.")

# ---------------------------------------------------------------- 14. Q19 / Q20 lists
q19 = by_label("Q19_[loopvar: label]")
for c in list(q19):
    if not isinstance(c.tag, str) and "PROGRAMMER TODO" in (c.text or ""):
        q19.remove(c)
r2 = [c for c in q19 if isinstance(c.tag, str) and c.get("label") == "r2"][0]
r2.set("cond", "'[loopvar: label]' in ('1', '3',)")
pl = [c for c in q19 if isinstance(c.tag, str) and c.get("label") == "r22"][0]
other = etree.Element("row", label="r98", open="1", openSize="25", randomize="0")
other.text = "Other (Specify)"
pl.addnext(other)
indent_tail(other, pl)
q20 = by_label("Q20_[loopvar: label]")
for c in list(q20):
    if not isinstance(c.tag, str) and "PROGRAMMER TODO" in (c.text or ""):
        q20.remove(c)
for c in q20:
    if isinstance(c.tag, str) and c.get("label") in ("r22", "r98"):
        c.set("randomize", "0")
log.append("Q19: Other (Specify) added, Beyond Gourmet only for cooking/baking and coffee filters. Q20: Private Label and Other (Specify) anchored at the end.")


# ---------------------------------------------------------------- 15. hidden questions in questionnaire order
def chunk(first_label, last):
    """Siblings from the element labelled first_label (with its leading comments) through `last`."""
    first = by_label(first_label)
    start = first
    p = start.getprevious()
    while p is not None and not isinstance(p.tag, str):
        start = p
        p = p.getprevious()
    if isinstance(start.tag, str) is False and start.getprevious() is not None:
        pass
    items, node = [], start
    while True:
        items.append(node)
        if node is last:
            break
        node = node.getnext()
        assert node is not None, first_label
    return items


def next_tag(el, tag):
    node = el.getnext()
    while not (isinstance(node.tag, str) and node.tag == tag):
        node = node.getnext()
    return node


def move_before(items, target):
    anchor_tail = target.tail
    for item in items:
        target.addprevious(item)
        item.tail = anchor_tail


def drop_suspends(items):
    return [i for i in items if not (isinstance(i.tag, str) and i.tag == "suspend")]


# Q16 order split: just before the Q14-Q16 loop.
q16 = chunk("quota_Assign_Q16_ORDER", next_tag(by_label("Q16_ORDER"), "suspend"))
move_before(drop_suspends(q16), by_label("L_Q16"))
# Q37a orientation: just before Q37a.
for n in (1, 2, 3):
    items = chunk(f"Q37a_ORIENTATION_r{n}", by_label(f"Q37a_ORIENTATION_r{n}"))
    move_before(items, by_label("Q37a", {"select"}))
# Q34 helpers: just before the Q34 loop.
items = chunk("HID_Q34_CURRENT", by_label("HID_Q34_CURRENT"))
move_before(items, by_label("L_Q34"))
items = chunk("HID_Q34Items", next_tag(by_label("HID_Q34Items"), "exec"))
move_before(items, by_label("L_Q34"))
# Creator video split: just before the Block B activations it chooses.
items = chunk("quota_QTA_Video_Display", next_tag(by_label("HV_CreatorVideo"), "exec"))
move_before(drop_suspends(items), by_label("HID_BlockBActivations"))
# Block order: hidden question right after its least-fill quota, before the first goto.
bo = chunk("HV_BlockOrder", by_label("HV_BlockOrder"))
quota_fb = by_label("quota_FIRST_BLOCK_LF")
fb_exec = next_tag(quota_fb, "exec")
move_before(bo, fb_exec)
# Brand lists: just before the questions that show them.
items = chunk("Q21_Q23_BRANDS", next_tag(by_label("Q21_Q23_BRANDS"), "exec"))
move_before(items, by_label("Q21"))
items = chunk("Q24_CORE_BRAND", next_tag(by_label("Q24_BRANDS"), "exec"))
move_before(drop_suspends(items), by_label("L_Q24"))
items = chunk("Q25a_BRANDS", next_tag(by_label("Q25a_BRANDS"), "exec"))
move_before(items, by_label("L_Q25a"))
# Category assignment (Q11): after Q10a, as the questionnaire orders it.
q11_items = chunk("Q11", next_tag(by_label("quota_Hid_Q11_2_Quota"), "exec"))
q25_items = chunk("Q25_BRANDS", next_tag(by_label("Q25_BRANDS"), "exec"))
q26_items = chunk("Q26_BRANDS", next_tag(by_label("quota_Q26_LF_3"), "exec"))
q27_items = chunk("Q27_BRANDS", next_tag(by_label("quota_Hid_Q27_QTA_3"), "exec"))
q10a_exec = next_tag(by_label("Q10a"), "exec")
after_q10a = q10a_exec.getnext()
move_before(q11_items, after_q10a)
move_before(q25_items, by_label("L_Q25"))
move_before(q26_items, by_label("L_Q26"))
move_before(q27_items, by_label("Q27"))
log.append("Hidden questions moved to where the questionnaire uses them: Q11 after Q10a; brand lists before Q21, Q24, Q25, Q25a, Q26, Q27; Q16, Q34, Q37a, video and block-order helpers before their questions.")

# ---------------------------------------------------------------- 16. page breaks around hidden logic
SIDE = {"exec", "quota", "term"}


def significant(el):
    return isinstance(el.tag, str)


def runs_of(container):
    """Runs of hidden questions with the code, quotas and terms that go with them."""
    kids = [k for k in container if significant(k)]
    runs, i = [], 0
    while i < len(kids):
        if not hidden(kids[i]):
            i += 1
            continue
        names, j = set(), i
        while j < len(kids):
            k = kids[j]
            if hidden(k):
                names.add(k.get("label"))
            elif k.tag == "exec" and k.get("when") != "init" and any(n in (k.text or "") for n in names):
                pass
            elif k.tag in {"quota", "term"}:
                pass
            else:
                break
            j += 1
        runs.append((kids[i - 1] if i else None, kids[i], kids[j - 1], kids[j] if j < len(kids) else None))
        i = j
    return runs


def isolate(container):
    added = 0
    for child in [k for k in container if significant(k) and k.tag in {"block", "loop"}]:
        added += isolate(child)
    for before, first, last, after in runs_of(container):
        if before is not None and before.tag != "suspend":
            s = etree.Element("suspend")
            first.addprevious(s)
            s.tail = first.tail
            added += 1
        if (after is not None and after.tag != "suspend") or (after is None and container.tag == "block"):
            s = etree.Element("suspend")
            last.addnext(s)
            s.tail = last.tail
            added += 1
    return added


# A quota that hands out least-fill markers needs a page break before the code reading p.markers.
for q in root.iter("quota"):
    nxt = q.getnext()
    while nxt is not None and not significant(nxt):
        nxt = nxt.getnext()
    if nxt is not None and nxt.tag == "exec" and "p.markers" in (nxt.text or ""):
        s = etree.Element("suspend")
        q.addnext(s)
        s.tail = q.tail
added = isolate(root)


def reads(code, name):
    """True when the code reads the question's answers (not just sets them)."""
    code = re.sub(rf"\b{name}(?:\.\w+|\.attr\([^)]*\)|\[[^\]]*\])*\.val\s*=(?!=)", " ", code)
    code = re.sub(rf"\b{name}(?:\.\w+|\.attr\([^)]*\)|\.rows\[[^\]]*\])*\.index\b", " ", code)
    return re.search(rf"\b{name}\b", code) is not None


def split_reads(container):
    """Code that reads a question on its own page goes to the next page.

    Decipher refuses it: "Data reference to X which does not have data yet".
    """
    moved = 0
    for child in [k for k in container if significant(k) and k.tag in {"block", "loop"}]:
        moved += split_reads(child)
    page = []
    for k in [k for k in container if significant(k)]:
        if k.tag == "suspend":
            page = []
        elif k.tag in QTAGS:
            page.append(k.get("label"))
        elif k.tag == "exec" and k.get("when") != "init":
            if any(reads(k.text or "", name) for name in page):
                s = etree.Element("suspend")
                k.addprevious(s)
                s.tail = k.tail
                page = []
                moved += 1
    return moved


added += split_reads(root)
log.append(f"Added {added} page breaks so every hidden question and its code sit on their own page, never with a visible question.")

# ---------------------------------------------------------------- 17. drop doubled page breaks
for parent in root.iter():
    if not isinstance(parent.tag, str):
        continue
    last = None
    for child in list(parent):
        if not significant(child):
            continue
        if child.tag == "suspend" and last is not None and last.tag == "suspend":
            parent.remove(child)
            continue
        last = child

INLINE = {"title", "comment", "row", "col", "choice", "group", "loopvar", "noanswer", "html"}
inline_nodes = [e for e in root.iter() if isinstance(e.tag, str) and e.tag in INLINE]
inside = {id(d) for e in inline_nodes for d in e.iterdescendants()}
for el in inline_nodes:
    if el.text is not None and not el.text.strip():
        el.text = None
    if len(el) and el[-1].tail is not None:
        el[-1].tail = el[-1].tail.rstrip() or None
    if el.text:
        el.text = el.text.lstrip()
saved = [(d, d.text, d.tail) for e in inline_nodes for d in [e, *e.iterdescendants()]]
for el in root.iter():
    if isinstance(el.tag, str) and id(el) not in inside:
        if el.tail is not None and not el.tail.strip():
            el.tail = None
        if len(el) and el.tag not in INLINE and el.text is not None and not el.text.strip():
            el.text = None
etree.indent(root, space="  ")
for d, text, tail in saved:
    d.text = text
    if id(d) in inside:
        d.tail = tail
# ---------------------------------------------------------------- 19. supplied media
# The questionnaire carries the masked product images (Q3-Q5), the IYC unbranded image
# (Q6) and the three static ads (Block B); they replace the placeholders.
ADS = {
    "ad1_placeholder.png": "ad1_paid_social_dress.jpg",
    "ad2_placeholder.png": "ad2_social_parchment.png",
    "ad3_placeholder.png": "ad3_social_coffee_filters.png",
}
for var in root.iter("loopvar"):
    if (var.text or "").strip() in ADS:
        var.text = ADS[var.text.strip()]
for label in ("Q3", "Q4"):
    for img in by_label(label).iter("img"):
        img.set("style", "max-width:240px;max-height:160px;height:auto;")
for img in root.iter("img"):
    if "Current_If_You_Care_branded_pack_family_" in (img.get("src") or ""):
        # Reason: the pack image is not supplied yet; testers see this text, not a broken icon.
        img.set("alt", "If You Care pack family image (file not supplied yet)")
log.append("Block B static ads and Q3-Q6 product images now use the images embedded in the questionnaire.")

# ---------------------------------------------------------------- 20. category order (Q17, Q33)
# Group headers show in their written order unless the groups are shuffled too; the
# questionnaire asks for the categories in random order, with Other last.
for label in ("Q17", "Q33"):
    q = by_label(label, {"checkbox"})
    q.set("shuffle", "rows,groups")
    groups = [g for g in q if isinstance(g.tag, str) and g.tag == "group"]
    groups[-1].set("randomize", "0")
log.append("Q17 and Q33: categories shuffle as whole groups; Other stays last.")

# ---------------------------------------------------------------- 21. If You Care boost after Main fills
# Q10a: Main (N=1,200) first; once Main is full, If You Care buyers (Q8a=1) count as
# the boost (N=300) and everyone else is over quota. Checked live on 261207: a full
# cell jumps to the quota's overquota label with an OQ marker, which removeMarker clears.
sample = by_label("quota_Sample", {"quota"})
sample.set("overquota", "Q10a_FULL")
parent = sample.getparent()
at = list(parent).index(sample)
gate = etree.fromstring(
    '<radio label="Q10a_FULL" optional="1" where="execute,survey,report">'
    "<title>Main sample full when this respondent qualified</title>"
    '<row label="r1">Yes</row></radio>'
)
code = etree.Element("exec")
code.text = (
    "\nif 'OQ' in p.markers:"
    "\n    Q10a_FULL.val = Q10a_FULL.r1.index"
    "\n    setMarker('main_full')"
    "\n    if Q8a.r1:"
    "\n        Q10a.val = Q10a.r2.index"
    "\n        setMarker('iyc_boost')"
    "\n        for m in [m for m in p.markers if m == 'OQ' or m.startswith('OQ ')]:"
    "\n            removeMarker(m)\n"
)
# Reason: Decipher counts a sheet once per respondent, so the boost has a sheet of its
# own: buyers count there, and a non-buyer fills a 0 cell, over quota at once. Its cells
# and call read markers: answers set by code after the jump are not yet seen by the
# quotas that follow (traced live on 261207), markers are.
boost = etree.Element("quota", label="quota_Boost", sheet="Boost")
boost.set("cond", "hasMarker('main_full')")
total = etree.Element("quota", label="quota_Total", sheet="Total")
items = [etree.Element("suspend"), gate, etree.Element("suspend"), code, etree.Element("suspend"), boost, total]
for offset, item in enumerate(items, start=1):
    parent.insert(at + offset, item)
for el in root.iter(etree.Comment):
    if "assign Q10a" in (el.text or "") or "Assign code 1 to qualified main-sample" in (el.text or ""):
        el.getparent().remove(el)
log.append("Q10a: Main until its 1,200 fill; then If You Care buyers count as the boost and others are over quota.")

# ---------------------------------------------------------------- 22. respondent instructions on every question
# Client standard (SP review): every question has an instruction, and it starts with "Please".
import sys as _sys
_sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "backend"))
from app.engines.decipher_markup import please  # noqa: E402

def standard_ri(q):
    cols = q.find("col") is not None
    if q.tag == "radio":
        return "Please select one answer per row." if cols else "Please select one."
    if q.tag == "checkbox":
        return "Please select all that apply for each row." if cols else "Please select all that apply."
    if q.tag == "select":
        if q.get("minRanks"):
            return "Please rank your top %s." % {"1": "one", "2": "two", "3": "three"}.get(q.get("minRanks"), q.get("minRanks"))
        return "Please select one."
    if q.tag in ("number", "float"):
        return "Please enter a number."
    return "Please type your answer."

added_ri = prefixed = 0
for q in root.iter("radio", "checkbox", "select", "text", "textarea", "number", "float"):
    if "execute" in (q.get("where") or ""):
        continue
    comment = q.find("comment")
    if comment is None:
        comment = etree.Element("comment")
        italic = etree.SubElement(comment, "i")
        italic.text = standard_ri(q)
        title = q.find("title")
        q.insert(list(q).index(title) + 1 if title is not None else 0, comment)
        added_ri += 1
        continue
    for node in [comment, *comment.iter("i")]:
        if node.text and node.text.strip():
            new_text = please(node.text)
            if new_text != node.text:
                node.text = new_text
                prefixed += 1
log.append(f"Respondent instructions: {added_ri} standard ones added; {prefixed} now start with Please.")

# ---------------------------------------------------------------- 23. creator videos on Q31
# Client (log 12/06): play the video at Q31 with "Press play to watch the video" above it,
# height capped near 70% of the screen, Next hidden until it ends; Q31a-c show a still.
# Decipher refuses video files in a survey's static folder ("File not allowed in static
# directory", 261207), so the video must come from a hosted link (YouTube, Vimeo or a
# public MP4 URL). Fill VIDEO_URLS when the client sends the links; until then Q31 shows
# the still without the "Press play" line, which would point at nothing.
VIDEO_URLS = {"Q_4a": "", "Q_4b": ""}  # 51s video A, 31s video B (files in video_source/)
PLAYER = (
    '<div id="iyc-player" data-src="[loopvar: video]"></div>'
    "<script>(function(){"
    "var box=document.getElementById('iyc-player');var src=box.getAttribute('data-src')||'';"
    "if(src==='none'||!src){box.style.display='none';return;}"
    "box.innerHTML='<p><b>Press play to watch the video.</b></p>"
    "<video controls playsinline preload=\"auto\" style=\"display:block;max-width:100%;max-height:70vh;\" src=\"'+src+'\"></video>';"
    "document.querySelectorAll('img').forEach(function(i){if(/_still\\./.test(i.src)){i.style.display='none';}});"
    "var btn=document.getElementById('btn_continue');if(btn){btn.style.visibility='hidden';}"
    "box.querySelector('video').addEventListener('ended',function(){if(btn){btn.style.visibility='visible';}});"
    "})();</script>"
)
have_videos = all(VIDEO_URLS.values())
for loop in root.iter("loop"):
    names = (loop.get("vars") or "").split(",")
    if "media" not in names or not any(r.get("label") in VIDEO_URLS for r in loop.iter("looprow")):
        continue
    for row in loop.iter("looprow"):
        for intro in row.iter("loopvar"):
            if intro.get("name") == "intro" and "Press play" in (intro.text or ""):
                intro.text = ""
    if not have_videos:
        continue
    loop.set("vars", ",".join([*names, "video"]))
    for row in loop.iter("looprow"):
        var = etree.SubElement(row, "loopvar", name="video")
        var.text = VIDEO_URLS.get(row.get("label")) or "none"
    q31 = next(q for q in loop.iter("radio") if q.get("label", "").startswith("Q31_"))
    html = etree.Element("html", label="Q31_player_[loopvar: label]", where="survey")
    html.text = etree.CDATA(PLAYER)
    q31.getparent().insert(list(q31.getparent()).index(q31), html)
log.append("Creator videos: player on Q31 added." if have_videos else
           "Creator videos: still frames until the client sends hosted video links; 'Press play' line removed.")

# ---------------------------------------------------------------- 25. SP review: helper labels, loop conds, cond+rowCond
import re as _re
qs_by = {q.get("label"): q for q in root.iter("radio", "checkbox", "select", "text", "textarea", "number", "float")}
brand = {r.get("label"): (r.text or "").strip() for r in qs_by["Q7"].findall("row")}
named = 0
for q in qs_by.values():
    for r in q.findall("row"):
        m = _re.fullmatch(r"\s*Brand code (\d+)\s*", r.text or "")
        if m and brand.get("r" + m.group(1)):
            r.text = brand["r" + m.group(1)]
            named += 1
# Q24_CORE_BRAND: rows in label order (the code picks a random aware brand, so order is free).
core = qs_by["Q24_CORE_BRAND"]
rows = core.findall("row")
first = list(core).index(rows[0])
for r in rows:
    core.remove(r)
for offset, r in enumerate(sorted(rows, key=lambda r: int(r.get("label")[1:]))):
    core.insert(first + offset, r)
# Loop rows: "'[loopvar: label]' in '12'" matches text, so label 1 would also match '12' past 9 items.
loop_cond = _re.compile(r"'\[loopvar: label\]' in '(\d+)'")
recoded = 0
for el in root.iter():
    cond = el.get("cond") if isinstance(el.tag, str) else None
    if cond and loop_cond.search(cond):
        el.set("cond", loop_cond.sub(lambda m: "'[loopvar: label]' in (%s,)" % ", ".join(repr(c) for c in m.group(1)), cond))
        recoded += 1
# cond that only repeats the rowCond: Decipher skips a question whose rows are all hidden.
dropped = []
for q in qs_by.values():
    cond, row = q.get("cond"), q.get("rowCond")
    if cond and row:
        m = _re.fullmatch(r"(\w+)\[row\](\.c\d+)?", row)
        if m and cond == f"{m.group(1)}{m.group(2) or ''}.any":
            del q.attrib["cond"]
            dropped.append(q.get("label"))
log.append(f"SP review: {named} helper rows named; Q24_CORE_BRAND in label order; {recoded} loop row conditions as lists; cond dropped where it repeated rowCond: {dropped}.")

# ---------------------------------------------------------------- 26. SP review: Q2 and Q5 as loops
# The SP standards want a loop, not a text grid with a validate (Q2) or rows with a
# per-row script (Q5). One screen per category / per product seen.
def _swap_in_loop(old, xml):
    new = etree.fromstring(xml)
    new.tail = old.tail
    old.getparent().replace(old, new)
    return new

q2 = by_label("Q2")
cats = []
for r in q2.findall("row"):
    b = r.find("b")
    name = "".join(b.itertext()).strip()
    rest = ((b.tail or "") + "".join(etree.tostring(x, encoding="unicode") for x in b.itersiblings())).strip()
    cats.append((r.get("label")[1:], name, (" " + rest) if rest else ""))
esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
rows2 = "".join(
    f'<looprow label="{n}" cond="Q1a.r{n}"><loopvar name="cat">{esc(name)}</loopvar>'
    f'<loopvar name="examples">{esc(ex)}</loopvar></looprow>'
    for n, name, ex in cats
)
_swap_in_loop(q2, f"""<loop label="L_Q2" vars="cat,examples" randomizeChildren="1">
      <block label="BLK_L_Q2">
        <text label="Q2_[loopvar: label]" optional="1" size="22">
          <title>Thinking about <b>[loopvar: cat]</b>[loopvar: examples], what are the top brand names that come to mind?</title>
          <comment><i>Please name up to 3 brands.</i></comment>
          <row label="r1">Brand 1</row>
          <row label="r2">Brand 2</row>
          <row label="r3">Brand 3</row>
          <validate>v = [(r.val or '').strip() for r in Q2_[loopvar: label].rows]
if not v[0]:
    error("Please name at least one brand.", row=Q2_[loopvar: label].r1)
elif v[2] and not v[1]:
    error("Please fill in the boxes in order.", row=Q2_[loopvar: label].r2)</validate>
        </text>
        <suspend/>
      </block>
      {rows2}
    </loop>""")

q5 = by_label("Q5")
products = []
for r in q5.findall("row"):
    img = r.find("img")
    products.append((r.get("label")[1:], img.get("alt"), img.get("src")[len("[rel "):-1]))
rows5 = "".join(
    f'<looprow label="{n}" cond="Q3.r{n}.c1"><loopvar name="product">{esc(alt)}</loopvar>'
    f'<loopvar name="image">{esc(src)}</loopvar></looprow>'
    for n, alt, src in products
)
_swap_in_loop(q5, f"""<loop label="L_Q5" vars="product,image">
      <block label="BLK_L_Q5">
        <text label="Q5_[loopvar: label]" size="40">
          <title>For the products you have seen before, please write in what you believe the brand name is for the product.<br/>
            <img src="[rel [loopvar: image]]" alt="[loopvar: product]" style="max-width:220px;max-height:180px;height:auto;"/>
          </title>
          <comment><i>Please type your answer.</i></comment>
          <noanswer label="r99">I don't know</noanswer>
        </text>
        <suspend/>
      </block>
      {rows5}
    </loop>""")

# Q5_DK and its exec only served the old per-row "I don't know" script; noanswer replaces them.
dk = by_label("Q5_DK")
for el in list(root.iter("exec")):
    if "Q5_DK" in (el.text or ""):
        el.getparent().remove(el)
for c in list(root.iter(etree.Comment)):
    if (c.text or "").strip().startswith("Q5_DK:"):
        c.getparent().remove(c)
dk.getparent().remove(dk)
log.append(f"Q2 as a loop over {len(cats)} categories; Q5 as a loop over {len(products)} products with I don't know as noanswer; Q5_DK removed.")

# ---------------------------------------------------------------- 24. generator to-do notes out
# The generator's "PROGRAMMER TODO" notes were written before these fixes and many are now
# wrong (Q29 control outlet, Q10a assignment, Q18 rank values). What is still open is in
# IYC_16126_review_response.xlsx; the questionnaire's own programming notes stay.
todos = [c for c in root.iter(etree.Comment) if "PROGRAMMER TODO" in (c.text or "")]
for c in todos:
    parent = c.getparent()
    if c.tail and c.tail.strip():
        prev = c.getprevious()
        if prev is not None:
            prev.tail = (prev.tail or "") + c.tail
        else:
            parent.text = (parent.text or "") + c.tail
    parent.remove(c)
log.append(f"Removed {len(todos)} out-of-date generator to-do notes.")

tree.write(OUT, encoding="UTF-8", xml_declaration=True)
print("\n".join(log))
