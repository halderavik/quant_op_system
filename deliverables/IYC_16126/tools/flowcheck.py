import sys, re
from lxml import etree
sys.stdout.reconfigure(encoding="utf-8")
root = etree.parse(sys.argv[1]).getroot()
Q = {"radio","checkbox","select","text","textarea","number","float"}
seq = [e for e in root.iter() if isinstance(e.tag, str)]
pos = {}
for i, e in enumerate(seq):
    if e.tag in Q and e.get("label"):
        pos.setdefault(e.get("label"), i)
hidden = {l for l, i in pos.items() if "execute" in (seq[i].get("where") or "")}
probs = []
# first use of each hidden question must come after it
for i, e in enumerate(seq):
    blob = " ".join(v for k, v in e.attrib.items() if k in ("cond", "rowCond", "colCond")) + (" " + (e.text or "") if e.tag in ("exec",) else "")
    for h in hidden:
        if re.search(rf"\b{re.escape(h)}\b", blob) and pos[h] > i and e.get("when") != "init":
            probs.append(f"{e.tag} {e.get('label') or ''} at {i} uses {h} defined later at {pos[h]}")
# hidden question sharing a page with a visible question
page = []
def flush():
    vis = [e.get("label") for e in page if e.tag in Q and "execute" not in (e.get("where") or "")]
    hid = [e.get("label") for e in page if e.tag in Q and "execute" in (e.get("where") or "")]
    if vis and hid:
        probs.append(f"page shares hidden {hid} with visible {vis}")
for e in seq:
    if e.tag == "suspend":
        flush(); page.clear()
    elif e.tag in Q and e.getparent().tag not in Q:
        page.append(e)
flush()
print("\n".join(probs) or "flow ok")
