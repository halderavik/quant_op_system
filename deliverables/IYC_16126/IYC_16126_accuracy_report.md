# P#16126 If You Care Brand Health Study 2026: accuracy report for the Quant OS pipeline

**Input:** `QRE_v3_-_IYC_Brand_Health_Research_2026_12.7.26 (1).docx`, the email instructions, the clarification log (`P#16126 __ If You Care Brand Health Study 2026 __ Internal.xlsx`), the quota file (`261216-quota.xls`) and the campaign media zip.
**Pipeline:** Quant OS project "IYC Brand Health Study 2026 (P#16126)". Steps run: import the questionnaire, plan, review (5 rounds), then program in Decipher.
**Test surveys:** `selfserve/563/261233` holds the final survey and quota.xls. `selfserve/563/261207` was used only for small throwaway tests (it now holds a 2-question test survey). No client project was touched, and the hand-programmed client survey 261216 was not opened.
**Survey link (testing):** https://selfserve.decipherinc.com/survey/selfserve/563/261233?list=0
**Files in this folder:**
- `IYC_16126_survey.xml`: the final XML (app revision 35, Decipher version 36). It compiles on 261233.
- `IYC_16126_quota.xls`: the quota workbook uploaded with it (22 sheets), with the quota file's least-fill tables and reporting cells.
- `media/`: the static files the XML uses. These are the Busy Philipps photo, a still frame from each creator video, and 3 placeholders for the static ads that have not been supplied.
- `IYC_16126_pipeline_raw.xml`: the XML exactly as the pipeline produced it.
- `IYC_16126_pipeline_warnings.txt`: the 208 warnings the pipeline raised.

**Result:** The raw pipeline XML did not compile. With the fixes below it compiles, and scripted respondents completed it to "Survey Completed". The data of each complete was read back to check the hidden variables and quota markers:
- **Run A:** Female, 40, ZIP 15213 (PA), IYC aware and bought in coffee filters. Block A ran first, then creator video A.
- **Run B:** Male, 30, ZIP 90210 (CA), IYC not aware. Block B ran first, then video B.
- **Partial run C:** checked the final Q5 code.
- **Earlier run:** a respondent with ZIP 00901 (Puerto Rico) was terminated at S3. The survey is still not ready for a client, because of the missing inputs at the end of this report.

## Check table

| Question | What was checked | Result |
|---|---|---|
| S1–S10 | Screener wording, routing, terms | ✅ Pass. The S3 placeholder text is gone. |
| S3 / S3a / S3_STATE | ZIP → state and division; PR/VI/GU terminate (clarification log) | ✅ A ZIP3 table sets the state and division. 00901 terminated; 15213 set PA. |
| Q1 / Q1a | Item list, category roll-up | ✅ Pass |
| Q2 | Unaided awareness per category, 3 boxes each | ✅ One grid: categories bought (Q1a) as rows in random order, Brand 1–3 as columns. Each row needs at least one brand, filled in order. Data: Q2r{category}c{1-3}. |
| Q3 / Q4 | Masked-image recognition, then purchase | ⚠️ Logic passes. Row labels still show brand names, because the masked product images were not supplied. |
| Q5 | Write-in brand per product, I don't know per product | ✅ One question: each product seen at Q3 has its image, a text box and an "I don't know" tick under it. Ticking fills the box with "I don't know" and locks it. After the page, Q5_DK records the product and the text is cleared. The error page keeps all products and ticks. Run C: product 4 ticked → Q5_DKr4 = 1, text blank. |
| Q6 / Q6a | Free association; products bought at Q1 | ✅ Pass |
| Q7 | v3 codes (21), None anchored and terminating | ✅ Pass |
| Q8 | Brand × category ✓ grid; PaperChef not under Food Prep; Q1a columns | ✅ Columns follow Q1a, and cells for categories a brand isn't sold in are hidden. A validation also rejects them: PaperChef under Food Prep was refused in the run. |
| Q8a / Q9 / Q10 | Brand lists keyed to awareness | ✅ Pass |
| Q10a | Category vs boost sample | ⚠️ Everyone counts as Category consumers (main sample only, per the clarification log). The boost rule is still to come. |
| Q11 | Up to 2 categories, IYC-bought first, then least fill | ✅ Least fill, using the quota file's three tables:
- Hid_Q11_Quota picks up to 2 of the IYC-bought categories.
- Hid_Q11_1_Quota or Hid_Q11_2_Quota fills the slots left from the other Q1a categories.

Run A (IYC in coffee only): coffee from the first table, cooking from the second. Run B (no IYC): two categories from Hid_Q11_2_Quota. |
| Q12 / Q12a | Simply Done; search split; Don't remember | ✅ Don't remember is exclusive and anchored, and Other has a follow-up text question. |
| Q13 | Purchase frequency | ✅ Pass |
| Q14–Q16 | Per Q11 category, lowercase pipe with examples (clarification log) | ✅ Looped for both assigned categories with the right pipe text. |
| Q16 | 1–5 for half, 5–1 for the other half | ✅ The earlier run saw 1–5. Runs A and B were assigned 5–1 by the Q16 quota (the screens were not checked by eye; the same code showed 5–1 on test survey 261207). |
| Q17 | Retailer groups randomized together; Gelson's and Bristol Farms | ✅ Groups stay together, and "Other Natural/Specialty" stays last in its group. |
| Q17a | ACI = 1, Hy-Vee, Giant rows by state | ✅ For PA: The GIANT Company and Giant Eagle shown, Giant Food hidden. |
| Q18 | Rank 3 | ✅ Pass. Unranked brands are blank; data processing codes them 0 (clarification log). |
| Q19 | Top 2 per category, per-category brand list | ✅ Pass |
| Q20 | Aware brands plus Private Label | ✅ Pass |
| Q21–Q23 | Core aware brands, separate screens, same order | ✅ Pass |
| Q24 | Describe a random aware core brand | ✅ The pick is limited to aware brands. |
| Q25 / Q25a | Consideration per category, aware brands in the category plus PL | ✅ Pass for all three categories and both products. |
| Q26 | IYC if aware plus up to 3 aware category competitors (least fill), plus None | ✅ Q26_LF_1/2/3_Quota (#cells:3) pick the competitors per assigned category. IYC is added when aware.
- Run A, cooking: 5 aware competitors, so least fill picked PaperChef, Field Day and Full Circle. Coffee: all 3.
- Run B: no aware cooking brands, so cooking was skipped. Coffee: Chemex and Melitta. |
| Q27 | IYC plus 2 core competitors (3 without IYC), Q11 categories first, then least fill, plus None | ✅ When the Q11 categories have enough aware competitors, least fill picks among them. Otherwise they all go in, and least fill picks the rest from the other aware core brands (Hid_Q27_QTA_1/2/3).
- Run A: IYC + Reynolds + PaperChef.
- Run B (IYC not aware): Melitta and Chemex directly, plus Glad by least fill. |
| Q28 / Q28a / Q29 | Text-only statements; earned media before images | ✅ Pass |
| Block A / Block B order | A→B or B→A by least fill (FIRST_BLOCK_LF), recorded in HV_BlockOrder | ✅ Least fill sets HV_BlockOrder, and `goto` elements run the blocks in that order. Run A went A→B→Q32; run B went B→A→Q32. |
| Creator video | Video A or B by least fill (QTA_Video_Display) | ✅ Run A saw video A, run B saw video B. |
| Q30–Q30f | Busy Philipps photo kept on screen, full width, max 70% height | ✅ The photo loads from the static folder at 70% of the screen height. |
| Q31–Q31c | Each activation looped in random order, creative kept on screen, "Press play" for videos | ✅ Ads 2, 1, 3 and one video ran in random order, with the creative on every page. The ads are placeholders, and the video shows a still until a hosted link is added. |
| Q32 | After both blocks | ✅ Pass |
| Q33 | IYC products bought | ✅ Pass. Product images are not supplied. |
| Q34 / Q34a / Q34b | Competitors per category; better/worse pipe | ✅ The pipe reads, for example, "Compared to Beyond Gourmet, how does If You Care perform for Coffee Filters?" |
| Q35 / Q36 | Packaging ratings | ✅ Pass. The pack image is not supplied. |
| Q37 / Q37a | Attitudes; 0–10 bipolar sliders, random pair order and random sides, stored 10 = Statement A | ✅ Q37a is a 0–10 slider (`sliderpoints.3`), NEUTRAL in the middle, one per pair, pairs shuffled. Q37a_ORIENTATION_r1–r3 decide which statement is on the left (a script swaps the two ends). Q37a keeps the raw position. Q37a_A stores the score: 10 − position when A is on the left, the position when B is on the left. Run A (all A-left, position 2) stored 8, 8, 8. Run B (pairs 1 and 3 B-left) stored 2, 8, 2. The S11 typing tool is still out of scope. |
| D1–D6 | Demographics, then completion | ✅ Reached "Survey Completed". |
| Quotas | The quota file's tables | ✅ quota.xls has 22 sheets: the least-fill tables above, plus Device, Gender, Age, Age×Gender, Region and Income cells. Each is also crossed by sample source, along with Category, Not category shopper (limit 1000), IYC parchment and IYC sandwich buyers. Every sheet with a condition is called only when the respondent fits one of its cells, so nobody is screened out by a reporting table. In runs A and B every expected marker was set, e.g. /Region/Region_r4, /SampleSrc/hSample_r9/S2a_r4/S1_r2, /Demos/HidDevices_r2. |

## What the pipeline got wrong, and what was fixed by hand

**Pipeline run**
- The first import timed out on 2 parts. A retry produced 72 questions, 27 derived variables and 1009 text pieces.
- The review loop did not converge. Findings went 59 → 43 → 42 → 77 and stopped at the 5-round cap.
- Programming finished with 208 warnings. Decipher rejected the raw XML, and the app's AI fix could not find the errors.

**Round 1 fixes (compile and crash fixes)**
1. Removed non-numeric row `value` attributes.
2. Moved 13 fill execs after the hidden questions they fill. Removed a wrong Q18 zero-fill.
3. Added a `<suspend/>` before loop L_Q2.
4. Relabelled Q8, Q9, Q10 and Q8a rows to the Q7 codes. Set `grouping="cols"` on Q8.
5. Assigned Q10a (main sample).
6. Relabelled Q12a rows.
7. Changed the Q18 validation to `row.any`.
8. Added the Q19 per-category brand lists.
9. Fixed the Q34b crash on "[INSERT: better / worse]".

**Round 2 fixes (from the clarification log and quota file)**
10. ZIP lookup for state and division, the S3 PR/VI/GU terminate, and the Giant rows at Q17a.
11. Q8: Q1a column filter, a validation for the category grid, and JavaScript that hides the cells a brand isn't sold in.
12. Q11 assignment, and Q14–Q16 looped per assigned category with the lowercase pipes.
13. Q16 order split. The pipeline's exec placement did not work. Decipher only reorders rows when the question has `shuffle="rows"` and an exec sets `rows.order` before the question.
14. Q17 grouping. The pipeline placed `group_rows` inside the question, where it runs only after the page has been shown, so the groups were never kept together. It now runs before the question.
15. Q20, Q25 and Q25a row filters by awareness and category. Q24 picks only aware brands.
16. Q26 and Q27: brand columns with a None column, chosen per the clarification log. Their column filters first crashed, because they looked up rows that don't exist; they now use a membership test.
17. Block order randomized between Blocks A and B. All three static ads now take part in Block B. The Busy photo is on Q30–Q30f, and each activation's creative is on Q31–Q31c.
18. Q12a: exclusive and anchored rows plus an Other text question. Q31a: Don't remember added. Q34: competitor rows per category. Q5: one box per product. Q2: per-category title, and one brand is enough.

19. Least fill from the quota file for Q11, Q26, Q27, block order and creator video, plus the reporting quota cells (new hidden variables hSample, HidDevices, Hid_Q11_First, Hid_Q26_1/2/3, Hid_Q27 and Hid_Q27_N).
20. Q2 as one grid, Q5 as one question with an "I don't know" per product, and Q37a as bipolar sliders with stored scores.

**Decipher rules learned (the pipeline should follow these)**
- `list` is in the survey's `extraVariables`, so `list(...)` inside survey code fails with "'str' object is not callable". Use slicing (`x[:]`) instead.
- `onLoad` takes neither statements nor `[loopvar]`.
- An exec inside a question runs after the page has been shown. Reordering needs `shuffle="rows"` and an exec before the question.
- `colCond` and `rowCond` must not call `.attr()` with a label the question may not have.
- Least fill: a `#cells:N=` table gives the N least-filled cells the respondent qualifies for. If fewer qualify, it gives all of them. A plain table gives one. The picks appear in `p.markers` as `/Sheet/marker`. A table the respondent fits no cell of screens them out, so every least-fill `<quota>` needs a `cond`. Each sheet counts only its own cells.
- A block's `.order` cannot be set. Use `goto` (forward and backward both work) to run blocks in a chosen order.
- `sliderpoints` works only on `<select>`, and only at version 3 or lower under compat 153. A `${...}` in a slider row crashes the page; swap the text with a script instead.
- Decipher stores typed apostrophes as `&#39;`. When comparing text in survey code, match on words, not on the apostrophe.
- When a page has an error, Decipher shows only the questions with errors. Keep paired inputs (a text box and its I don't know tick) in one question.
- A hidden question read on the survey's first page needs a `<suspend/>` before the code that reads it.

## Gaps

**Missing inputs**
- Static ads 1–3: they are placeholders reading "AD CREATIVE NOT YET SUPPLIED".
- Both creator videos need hosted links (MP4, YouTube or Vimeo), because Decipher's static folder does not take video. The XML shows a still frame for each until then.
- Q3–Q5 masked product images, Q33 product images and the Q35 pack image.
- The Q10a boost sample rule.
- The typing tool (S11) is out of scope. Q37a now stores its inputs.
- Confirm how the `list=` link value maps to sample source (hSample). It is set as list 8/9/10/14/18 → that row, and list 0 (the test link) → TestSet. A respondent with any other list value is left blank and skips the sample-source tables.

**Not yet programmed, or programmed differently from the quota file**
- The quota file's HoneyPot_QT table (HidLF_HT QText1–5) is left out: the questionnaire has no honeypot questions.
- The quota file's IF_YOU_CARE_BOOST_QUOTA (300) is already the If_You_Care_Boost cell on the Sample sheet. It stays empty until the Q10a boost rule arrives.
- The Overall total is 1,500 (1,200 main + 300 boost), not the quota file's 1,200.
- In the quota file, IYC sits in the Q26/Q27 least-fill cells with limit "inf:9". Here IYC is always added when aware and is not a least-fill cell, per the clarification log ("IYC plus up to 3 competitors").
- Least fill counts completes in each sheet separately, as the quota file's own layout does. So the Q11 second-stage tables do not count categories assigned in the first stage.
- Region uses S3a (ZIP division) because the survey has no separate REGION question: West = divisions 1–2, Midwest 3–4, South 5–7, Northeast 8–9.

**App bugs found**
- The live-respondent endpoint returns HTTP 500, with `TypeError: 'PartList' object is not iterable` at `backend/app/engines/decipher_exec.py:292`.
- The pipeline places `group_rows` and `first_row` execs inside the question (`backend/app/engines/decipher_markup.py:176-190`). Decipher runs them after the page is shown, so the grouping never applies.
- The app's `add_media` route rebuilds the XML from the plan, which would wipe hand edits. The media was therefore registered directly in a new artifact revision.
