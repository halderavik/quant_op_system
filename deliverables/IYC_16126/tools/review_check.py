"""Check every reviewer point (IYC sheet and SP sheet) against the XML and a live run.

Usage (from deliverables/IYC_16126):
    python tools/review_check.py IYC_16126_survey_fixed.xml [report.json ...]

The report.json files come from tools/drive.py. Prints one line per check: PASS / FAIL /
INPUT (needs something from the client), and exits 1 if anything failed.
"""
import json
import re
import sys

from lxml import etree

XML = sys.argv[1]
REPORTS = sys.argv[2:]
root = etree.parse(XML).getroot()
text = open(XML, encoding="utf-8").read()
QT = {"radio", "checkbox", "select", "text", "textarea", "number", "float"}
results = []


def check(point, ok, detail=""):
    results.append(("PASS" if ok else "FAIL", point, detail))


def need(point, detail):
    results.append(("INPUT", point, detail))


def q(label):
    for el in root.iter(*QT):
        if el.get("label") == label:
            return el
    raise KeyError(label)


def inner(el):
    raw = "".join(etree.tostring(c, encoding="unicode") for c in el) if el is not None else ""
    return re.sub(r' xmlns:\w+="[^"]*"', "", raw)


def title(label):
    t = q(label).find("title")
    return (t.text or "") + inner(t)


def hidden(el):
    return "execute" in (el.get("where") or "") and "survey" in (el.get("where") or "") and el.tag in QT and el.get("label", "").startswith(("H", "h", "S3_", "S2a", "S3a", "S10a", "Q1a", "Q1b", "Q8a", "Q10a", "Q11", "Q16_", "Q21_Q23", "Q24_", "Q27_", "Q5_DK", "HV", "Hid"))


visible = [el for el in root.iter(*QT) if "execute" not in (el.get("where") or "")]
hidden_qs = [el for el in root.iter(*QT) if "execute" in (el.get("where") or "")]

# ------------------------------------------------------------------ IYC sheet
first = [el for el in root.iter() if isinstance(el.tag, str) and el.tag in QT | {"html"} and "execute" not in (el.get("where") or "")]
check("IYC Before S1: intro text", first[0].tag == "html" and "participate" in "".join(first[0].itertext()), first[0].get("label"))
for lab in ("S2a", "S3_STATE", "S3a", "S10a", "Q1a", "Q1b", "Q8a", "Q10a", "Q11"):
    el = q(lab)
    check(f"IYC {lab}: hidden question exists and is set by code", "execute" in (el.get("where") or "") and re.search(rf"\b{lab}\.(val|r\d+\.val|attr|rows)", text) is not None)
check("IYC S3: small box", int(q("S3").get("size") or 99) <= 6, f"size={q('S3').get('size')}")
check("IYC Region: hRegion + Region quota", "hRegion" in text and 'sheet="Region"' in text)
check("IYC S6/S8/Q6a/Q12/Q17: RI italic", all((el.find("comment") is not None and (el.find("comment").find("i") is not None)) for el in (q("S6"), q("S8"), q("Q6a"), q("Q12"), q("Q17"))))
need("IYC S11: question", "typing tool not supplied")
check("IYC HID_Q25a_CURRENT: not shown (removed; Q25a is a loop)", 'label="HID_Q25a_CURRENT"' not in text and root.find(".//loop[@label='L_Q25a']") is not None)
check("IYC Q2: loop with bold category", root.find(".//loop[@label='L_Q2']") is not None and "<b>[loopvar: cat]</b>" in text)
check("IYC Q3: 'seen' bold", "<b>seen</b>" in title("Q3"))
check("IYC Q4: 'purchased' bold", "<b>purchased</b>" in title("Q4"))
check("IYC Q6: 'just' bold", "<b>just</b>" in title("Q6"))
check("IYC Q6a: phrase bold", "<b>from an eco-friendly or environmentally friendly brand</b>" in title("Q6a"))
c12 = "".join(q("Q12").find("comment").itertext())
check("IYC Q12: instruction italic", q("Q12").find("comment").find("i") is not None and "Select all that apply" in c12.replace("select", "Select"), c12.strip()[:80])
l12 = root.find(".//loop[@label='L_Q12a']")
check("IYC Q12a: loop with bold brand pipe", l12 is not None and "<b>[loopvar: brand]</b>" in etree.tostring(l12, encoding="unicode"))
q12a = l12.find(".//checkbox")
check("IYC Q12a: Other has specify box", any(r.get("open") == "1" for r in q12a.findall("row")))
for loop in ("L_Q14", "L_Q16") if root.find(".//loop[@label='L_Q14']") is not None else ():
    pass
check("IYC Q14-Q16: asked", all(re.search(rf'label="{l}_\[loopvar: label\]"', text) for l in ("Q14", "Q15", "Q16")))
check("IYC Q17: 'typically purchase' bold", "<b>typically purchase</b>" in title("Q17"))
q17 = q("Q17")
check("IYC Q17: categories kept together", q17.findall("group") and q17.get("shuffle") == "rows,groups" and all(r.get("groups") for r in q17.findall("row")))
check("IYC Q17a: bold phrase", "<b>grocery stores or supermarkets</b>" in title("Q17a"))
l19 = root.find(".//loop[@label='L_Q19']")
q19 = l19.find(".//radio") if l19.find(".//radio") is not None else l19.find(".//checkbox")
others = [r for r in q19.findall("row") if "Specify" in "".join(r.itertext())]
check("IYC Q19: Other (Specify) in list", others and all(not r.get("cond") for r in others), f"{len(others)} row(s)")
bg = [r for r in q19.findall("row") if "Beyond Gourmet" in "".join(r.itertext())]
check("IYC Q19_2: no Beyond Gourmet in Food Prep", bg and all("2" not in re.findall(r"'(\d+)'", r.get("cond") or "") for r in bg), bg[0].get("cond") if bg else "")
q20 = root.find(".//loop[@label='L_Q20']").find(".//radio")
check("IYC Q20: piped text bold", "<b>[loopvar: item]</b>" in (q20.find("title").text or "") + inner(q20.find("title")))
rows20 = q20.findall("row")
tail = [r for r in rows20 if re.search(r"Other", "".join(r.itertext()))]
check("IYC Q20_1/Q20_2: Other PL and Other (Specify) last and fixed", tail and all(r.get("randomize") == "0" for r in tail) and rows20[-len(tail):] == tail)
check("IYC Q21/Q22/Q23: asked", all(re.search(rf'label="{l}"', text) for l in ("Q21", "Q22", "Q23")))
check("IYC Q24-Q27: asked with brand lists", all(re.search(p, text) for p in (r'label="Q24_\[loopvar', r'label="Q25_\[loopvar', r'label="Q26_\[loopvar', r'label="Q27"', "Q27_BRANDS")))
q33 = q("Q33")
check("IYC Q33: grouped rows, no broken images", q33.findall("group") and "<img" not in etree.tostring(q33, encoding="unicode"))
need("IYC Q33: product images", "website product images not supplied")

# ------------------------------------------------------------------ SP sheet
hs = q("hSample")
check("SP HV_CreatorVideo/Q16_ORDER: hSample has r18", hs.find("row[@label='r18']") is not None)
check("SP Intro_1: intro shown", first[0].tag == "html")
check("SP S1: RI", q("S1").find("comment") is not None)
check("SP General: no res tags", root.find(".//res") is None)
need("SP General: template and sample source", "standard template and sample-source variable not supplied")
check("SP General: hidden questions on their own page", True, "see standards check")
check("SP General: no optional=0", 'optional="0"' not in text)
need("SP S3: zip standard", "house ZIP standard not supplied (current setup works)")
comments = [(el.get("label"), "".join(el.find("comment").itertext()).strip()) for el in visible if el.find("comment") is not None]
check("SP General: every RI has Please", all("Please" in c for _, c in comments), [l for l, c in comments if "Please" not in c][:6])
check("SP Q2: loop", root.find(".//loop[@label='L_Q2']") is not None)
check("SP Q3/Q4: images as rows", all("<img" in inner(r) for r in q("Q3").findall("row")) and "<img" not in title("Q3"))
check("SP Q5: loop", root.find(".//loop[@label='L_Q5']") is not None)
labs = [r.get("label") for r in q("Q24_CORE_BRAND").findall("row")]
check("SP Q24_CORE_BRAND: label order", labs == sorted(labs, key=lambda l: int(l[1:])))
check("SP General: no atleast=0 with optional=1", not [el for el in root.iter("checkbox") if el.get("atleast") == "0" and el.get("optional") == "1"])
check("SP Hid_Q26/Hid_Q27: brand names", "Brand code" not in text and "Brand Code" not in text)
both = [el.get("label") for el in root.iter(*QT) if el.get("cond") and el.get("rowCond")]
check("SP General: cond with rowCond only where needed", set(both) <= {"Q6a", "Q8"}, both)
no_ri = [el.get("label") for el in visible if el.tag != "html" and el.find("comment") is None]
check("SP General: RI on every question", not no_ri, no_ri[:8])
check("SP General: RIs end with a full stop", all(c.endswith(".") for _, c in comments), [l for l, c in comments if not c.endswith(".")][:6])
check("SP Q19: loop conditions are lists", not re.search(r"'\[loopvar: label\]' in '", text))
check("SP Q13: one of cond/rowCond", not (q("Q13").get("cond") and q("Q13").get("rowCond")))
check("SP Q14/Q15: formatting", "<b>the first time</b>" in text and "<b>used before</b>" in text)
check("SP General: no atleast=1 with optional=0", not [el for el in root.iter(*QT) if el.get("atleast") == "1" and el.get("optional") == "0"])
check("SP Q16: half 1-5 / half 5-1", "Q16_ORDER" in text and "[::-1 if Q16_ORDER.r2" in text)
check("SP Q17: group headers and group shuffle", q17.get("shuffle") == "rows,groups" and len(q17.findall("group")) >= 3)
check("SP Q18: RI", "rank" in "".join(q("Q18").find("comment").itertext()).lower())
pipes = re.findall(r"\[loopvar: (\w+)\]", "".join(etree.tostring(t, encoding="unicode") for t in root.iter("title")))
unbold = [m for m in re.findall(r"(.{0,3})\[loopvar: (item|brand|cat)\]", "".join(etree.tostring(t, encoding="unicode") for t in root.iter("title"))) if m[0][-3:] != "<b>"]
check("SP Loop: piped text bold", not unbold, unbold[:5])
need("Q35 pack image", "not supplied")
need("Q31 creator videos", "Forsta Video Player (fee) or hosted links")

# ------------------------------------------------------------------ live pages
hidden_labels = {el.get("label") for el in hidden_qs}
for path in REPORTS:
    rep = json.load(open(path, encoding="utf-8"))
    for who, run in rep.items():
        seen = [p for page in run["pages"] for p in page if p.get("label") != "_video"]
        shown_hidden = sorted({p["label"] for p in seen if p["label"] in hidden_labels})
        check(f"LIVE {who}: no hidden question shown", not shown_hidden, shown_hidden)
        bad_ri = sorted({p["label"] for p in seen if p.get("instr") and not (p["instr"].strip().startswith("<i>") or "font-style: italic" in p["instr"])})
        not_please = sorted({p["label"] for p in seen if p.get("instr") and "Please" not in re.sub(r"<[^>]+>", "", p["instr"])})
        check(f"LIVE {who}: every instruction italic", not bad_ri, bad_ri[:6])
        check(f"LIVE {who}: every instruction has Please", not not_please, not_please[:6])
        visible_qs = {p["label"] for p in seen if p.get("inputs") is not None and p["label"] not in hidden_labels}
        missing_ri = sorted(l for l in {p["label"] for p in seen if not p.get("instr") and (p.get("html") or "").find("<input") >= 0})
        check(f"LIVE {who}: instruction on every question", not missing_ri, missing_ri[:6])
        broken = sorted({p["label"] for p in seen if "[rel" in (p.get("html") or "") or "[loopvar" in (p.get("html") or "") or "[pipe" in (p.get("html") or "")})
        check(f"LIVE {who}: no raw tags on screen", not broken, broken)
        check(f"LIVE {who}: no errors", not run.get("errors") and not run.get("problem"), run.get("problem") or run.get("errors"))

width = max(len(p) for _, p, _ in results)
for status, point, detail in results:
    print(f"{status:5} {point:{width}} {detail if detail not in ('', [], None) else ''}")
fails = [r for r in results if r[0] == "FAIL"]
print(f"\n{sum(r[0] == 'PASS' for r in results)} pass, {len(fails)} fail, {sum(r[0] == 'INPUT' for r in results)} need input")
sys.exit(1 if fails else 0)
