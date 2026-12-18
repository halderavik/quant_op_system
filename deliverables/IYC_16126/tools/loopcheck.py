"""Check the Q2 and Q5 loops by hand on a live survey.

Q2: Continue with no brand must show an error; one brand is then enough. Q5: ticking
"I don't know" must pass without text. Screenshots go to the folder given.

Usage: python tools/loopcheck.py <survey url> <out folder>
"""
import asyncio, random, sys, pathlib
sys.path.insert(0, r"C:\Users\Avik Halder\b3_dev\Quant_Sys\backend")
from app.engines.request_check import Labels, Survey
from app.services.live_respondent import _browser, take_survey

from app.schemas.programming_request import ScriptedAnswer
XML = pathlib.Path(r"C:\Users\Avik Halder\b3_dev\Quant_Sys\deliverables\IYC_16126\IYC_16126_survey_fixed.xml").read_text(encoding="utf-8")
URL, OUT = sys.argv[1], pathlib.Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)


class Stop(Exception):
    pass


async def labels_on(page):
    return await page.evaluate("() => [...document.querySelectorAll('div.question')].map(q => q.id.replace('question_',''))")


async def main():
    # Respondent A from tools/drive.py (drive.py runs on import, so the answers are copied).
    a = lambda q, codes=None, value=None: ScriptedAnswer(question=q, codes=codes or [], value=value)
    PEOPLE = {"A": {"S1": a("S1", ["r2"]), "S2": a("S2", value="40"), "S3": a("S3", value="15213"), "S4": a("S4", ["r1"]),
                    "S7": a("S7", ["r6"]), "Q1": a("Q1", ["r1", "r2", "r8", "r10"]),
                    "Q7": a("Q7", ["r1", "r5", "r10", "r12", "r14", "r16", "r17"])}}
    survey = Survey(XML)
    labels = Labels({l: l for l in survey.questions}, {}, {})
    want = {"Q2"}

    async def watch(page, state):
        if set(l.split("_")[0] for l in await labels_on(page)) & want:
            raise Stop()

    async with _browser() as browser:
        ctx = await browser.new_context(viewport={"width": 1366, "height": 900})
        page = await ctx.new_page()
        await page.goto(URL, wait_until="networkidle", timeout=60000)
        results = {}
        try:
            await take_survey(page, survey, PEOPLE["A"], labels, rng=random.Random(3), watch=watch, max_pages=60)
        except Stop:
            pass
        first = (await labels_on(page))[0]
        await page.click("#btn_continue")
        await page.wait_for_load_state("networkidle")
        err = await page.evaluate("() => [...document.querySelectorAll('.error, .question-error, .error-message')].map(e => e.innerText.trim()).filter(Boolean)")
        await page.screenshot(path=str(OUT / f"Q2_empty_error_{first}.png"), full_page=True)
        results["Q2 empty"] = err
        await page.fill("input[type=text] >> nth=0", "Glad")
        await page.click("#btn_continue")
        await page.wait_for_load_state("networkidle")
        results["Q2 one brand moved on"] = (await labels_on(page)) != [first]

        want.clear(); want.add("Q5")
        try:
            await take_survey(page, survey, PEOPLE["A"], labels, rng=random.Random(3), watch=watch, max_pages=60)
        except Stop:
            pass
        q5 = (await labels_on(page))[0]
        await page.get_by_text("I don't know").first.click()
        await page.screenshot(path=str(OUT / f"Q5_dont_know_{q5}.png"), full_page=True)
        await page.click("#btn_continue")
        await page.wait_for_load_state("networkidle")
        results["Q5 I don't know moved on"] = (await labels_on(page)) != [q5]
        results["Q5 page"] = q5
        await ctx.close()
    for k, v in results.items():
        print(k, ":", v)


asyncio.run(main())
