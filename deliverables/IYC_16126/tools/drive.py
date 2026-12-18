"""Take the uploaded IYC survey as scripted respondents and record every page."""
import asyncio, json, random, sys, pathlib
sys.path.insert(0, r"C:\Users\Avik Halder\b3_dev\Quant_Sys\backend")
from app.engines.request_check import Labels, Survey
from app.schemas.programming_request import ScriptedAnswer, Cell
from app.services.live_respondent import _browser, take_survey, exit_messages

XML = pathlib.Path(r"C:\Users\Avik Halder\b3_dev\Quant_Sys\deliverables\IYC_16126\IYC_16126_survey_fixed.xml").read_text(encoding="utf-8")
OUT = pathlib.Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
URL = sys.argv[1]
SHOT = set(sys.argv[3].split(",")) if len(sys.argv) > 3 else set()

PAGE = """() => [...document.querySelectorAll('div.question')].map(q => ({
  label: q.id.replace('question_',''),
  title: (q.querySelector('.question-text')||{}).innerHTML || '',
  instr: (q.querySelector('.instruction-text')||{}).innerHTML || '',
  text: q.innerText.slice(0, 4000),
  html: q.innerHTML.slice(0, 20000),
  inputs: q.querySelectorAll('input[type=text],textarea').length,
}))"""

def a(q, codes=None, value=None):
    return ScriptedAnswer(question=q, codes=codes or [], value=value)

PEOPLE = {
 "A": {"S1": a("S1", ["r2"]), "S2": a("S2", value="40"), "S3": a("S3", value="15213"), "S4": a("S4", ["r1"]),
       "S7": a("S7", ["r6"]), "Q1": a("Q1", ["r1", "r2", "r8", "r10"]), "Q7": a("Q7", ["r1", "r5", "r10", "r12", "r14", "r16", "r17"]), "Q17": a("Q17", ["r1", "r5"])},
 "B": {"S1": a("S1", ["r1"]), "S2": a("S2", value="30"), "S3": a("S3", value="90210"), "S4": a("S4", ["r2"]),
       "S7": a("S7", ["r8"]), "Q1": a("Q1", ["r1", "r5", "r9"]), "Q7": a("Q7", ["r5", "r8", "r10", "r14", "r18"]),
       "Q8": ScriptedAnswer(question="Q8", cells=[Cell(row="r5", value="c3"), Cell(row="r8", value="c2"), Cell(row="r14", value="c1"), Cell(row="r18", value="c2"), Cell(row="r10", value="c3")]),
       "Q18": ScriptedAnswer(question="Q18", cells=[Cell(row="r5", value="1"), Cell(row="r8", value="2"), Cell(row="r14", value="3")])},
    "C": {"S1": a("S1", ["r2"]), "S2": a("S2", value="35"), "S3": a("S3", value="00901")},
    "D": {"S1": a("S1", ["r1"]), "S2": a("S2", value="19"), "S3": a("S3", value="10001")},
}

async def main():
    survey = Survey(XML)
    labels = Labels({l: l for l in survey.questions}, {}, {})
    report = {}
    async with _browser() as browser:
        for name in sys.argv[4].split(",") if len(sys.argv) > 4 else PEOPLE:
            pages = []
            async def watch(page, state):
                info = await page.evaluate(PAGE)
                pages.append(info)
                labs = [i["label"] for i in info]
                if SHOT & set(l.split("_")[0] for l in labs) or SHOT & set(labs) or len(pages) == 1:
                    await page.screenshot(path=str(OUT / f"{name}_{len(pages):03d}_{'-'.join(labs)[:40]}.png"), full_page=True)
                # A creator video hides Continue until it ends; record that, then end it.
                video = await page.evaluate("""() => { const v = document.querySelector('video'); const b = document.getElementById('btn_continue');
                    if (!v) return null; const hidden = b && getComputedStyle(b).visibility === 'hidden';
                    v.dispatchEvent(new Event('ended')); return {src: v.getAttribute('src'), continue_hidden: hidden}; }""")
                if video:
                    info.append({"label": "_video", "video": video})
            ctx = await browser.new_context(viewport={"width": 1366, "height": 900})
            page = await ctx.new_page()
            await page.goto(URL, wait_until="networkidle", timeout=60000)
            live = await take_survey(page, survey, PEOPLE[name], labels, rng=random.Random(3), watch=watch, max_pages=400)
            last = await page.evaluate("() => document.body.innerText.slice(0, 1500)")
            await page.screenshot(path=str(OUT / f"{name}_end.png"), full_page=True)
            await ctx.close()
            report[name] = {"ending": live.ending, "problem": live.problem, "errors": live.run.errors,
                            "asked": live.run.asked, "pages": pages, "last": last}
            print(name, live.ending, live.problem, live.run.errors, len(pages), "pages")
    (OUT / "report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")

asyncio.run(main())
