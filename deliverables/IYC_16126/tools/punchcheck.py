"""Compare answer codes in the questionnaire text with the survey XML."""
import re, sys
from lxml import etree
qre = open(sys.argv[1], encoding="utf-8").read().splitlines()
root = etree.parse(sys.argv[2]).getroot()
def norm(t): return re.sub(r"[^a-z0-9]+", " ", re.sub(r"<[^>]+>|\[[^\]]*\]|\(specify\)", " ", t.lower())).strip()
want, cur = {}, None
for line in qre:
    m = re.match(r"^([A-Z]{1,2}\d+[a-z]?)\.\s", line)
    if m: cur = m.group(1); want.setdefault(cur, {}); continue
    m = re.match(r"^(\d+)\t(.+)$", line)
    if cur and m: want[cur][norm(m.group(2))] = m.group(1)
def nodes(qid):
    out=[]
    for e in root.iter():
        if not isinstance(e.tag,str) or e.tag in ("exec","term","quota","loop","block","looprow","goto"): continue
        lab=e.get("label") or ""
        if lab==qid or lab.startswith(qid+"_["): out.append(e)
    return out
bad=0
for qid, opts in want.items():
    if not opts: continue
    ns=nodes(qid)
    if not ns: print(qid,"not in XML"); continue
    have={}
    for n in ns:
        for c in n:
            if isinstance(c.tag,str) and c.tag in ("row","col","choice","noanswer"):
                code=c.get("value") or re.sub(r"^[a-z]+","",c.get("label") or "")
                have[norm("".join(c.itertext()))]=(c.tag,code)
    for text,code in opts.items():
        hit=have.get(text)
        if hit is None:
            cand=[v for k,v in have.items() if k.startswith(text[:18]) or text.startswith(k[:18]) and k]
            hit=cand[0] if cand else None
        if hit is None: print(f"{qid}: '{text[:40]}' ({code}) not found"); bad+=1
        elif hit[1]!=code: print(f"{qid}: '{text[:40]}' questionnaire {code}, XML {hit[0]} {hit[1]}"); bad+=1
print("mismatches:",bad)
