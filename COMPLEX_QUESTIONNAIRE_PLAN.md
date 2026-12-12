# Complex questionnaires from one upload: build plan

Status: pieces A (T237), B (T238), C (T239, rest in T242), D (T240) and E (T241) built on 2026-12-11. The C layouts, sample source and ZIP table were checked live on test survey 261207. Grouped rows and loop-item media matching followed in T243, so piece C is complete. Written 2026-12-11, after P#16126 (If You Care Brand Health Study 2026) was programmed with a lot of manual work.

**Goal:** a user uploads a complex questionnaire and its supporting files in the platform, and gets a Decipher survey that compiles, follows the quota file and the clarification log, and has passed automated tests. No manual XML edits.

**Benchmark:** P#16126. Its inputs are the questionnaire, the email instructions, the clarification log, `261216-quota.xls` and the campaign media zip. Its hand-finished survey is `deliverables/IYC_16126/IYC_16126_survey.xml`, with its quota file. Done means the same inputs uploaded through the platform give a survey that `engines/decipher_compare.py` scores as equal on questions, routing and quotas, and that passes the automated runs in Piece D. Then repeat on a second complex questionnaire, so the work is not tuned to one project.

**Test surveys only:** `selfserve/563/261233` (or `261207`). Every Decipher behaviour below was checked live on these during P#16126.

## What went wrong on P#16126

| Problem | Where |
|---|---|
| Questionnaire import timed out on 2 parts | questionnaire import |
| Review loop did not converge (59 → 43 → 42 → 77 findings, stopped at the cap) | plan review |
| Raw XML did not compile; the AI fix could not find the errors | `engines/decipher_repair.py` |
| No way to upload the quota file, clarification log or media zip; all applied by hand | none |
| Least fill not supported; Q11, Q26, Q27, block order and video were random | `engines/decipher_quota.py` |
| `group_rows` / `first_row` execs placed inside the question, so they run after the page is shown | `engines/decipher_markup.py:176-190` |
| `add_media` rebuilds the XML from the plan, wiping hand edits | media route |
| Live-respondent endpoint returns HTTP 500 (`TypeError: 'PartList' object is not iterable`) | `engines/decipher_exec.py:292` |
| ZIP lookup, sliders and grids had to be hand-built, although T228–T234 added ZIP lookups and dynamic styles | planner does not choose them |
| Browser testing of every branch was manual | live respondent runner not driven from the plan |

## Build order

| # | Piece | Builds on | Size |
|---|-------|-----------|------|
| A | Generation bug fixes | none | S |
| B | Project package upload: quota file, clarification log, media zip | A | L |
| C | Pattern library: least fill, block order, reporting quotas, complex layouts | B | L |
| D | Automated testing from the plan and quotas | C, live respondent runner (T228) | M |
| E | Generated outputs: client summary PDF and accuracy report | D | S |

A comes first: small, known causes, and it removes manual work at once. B unlocks most of C, because least fill and reporting quotas come from the quota file. Proposed task numbers T237 to T241. Each piece lands as its own commit with tests, a TASK.md entry and updates to ARCHITECTURE.md, README.md and TEST_PLAN.md.

---

## A. Generation bug fixes (T237, done)

Built as listed below, with two differences. Hand edits are not stored as patches: the stored XML is fingerprinted at programming time, automatic rebuilds keep a changed XML, and media goes into it directly. Of the compile errors, only "Data reference ... does not have data yet" is repaired automatically; the others do not say enough (Decipher gives no tag for "Extra unrecognized argument given: label") or need a code change, and stay with the AI fix.

- Place pre-question execs (`group_rows`, `first_row`, row order) before the question, not inside it (`decipher_markup.py:176-190`). Decipher reorders rows only when the question has `shuffle="rows"` and the exec runs before it.
- `add_media` changes the current XML instead of rebuilding from the plan. More generally, store hand edits as patches that are reapplied after a regenerate.
- Fix the live-respondent endpoint (`decipher_exec.py:292`).
- Teach `decipher_repair.py` the compile errors seen on P#16126:
  - "Data reference to X which does not have data yet": add a `<suspend/>` after the hidden question;
  - non-numeric row `value`;
  - unknown attributes (`label` on `goto`, `displayOnError`);
  - names starting with `_` in exec code;
  - `list(...)` in survey code when `list` is in `extraVariables`.
- Review loop: stop when a round repeats the previous round's findings, and keep the best round rather than the last.
- Questionnaire import: split long documents into smaller parts and retry a part that times out.

## B. Project package upload (T238, done)

One upload screen takes the questionnaire, the quota file (.xls/.xlsx), the clarification log, email instructions and a media zip. Files are recognised by content, not by name.

**Quota file parser.**
- Reads the `defines` sheet, the tables, `#cells:N=` least-fill tables, `inf` limits and crosses into `content['quota_sheets']`.
- Maps each define's condition to questions and rows in the plan (`S1_r98` → `S1.r4`, `Q1a_QTA_rK` → `not Q1a.rK`).
- A marker it cannot map goes on a "please confirm" list. It is never guessed.
- Notes cells that refer to elements the questionnaire lacks (for example honeypot cells) and leaves them out, with the reason.

**Clarification log parser.**
- Each row becomes a proposed plan change tied to its question ("Q11: IYC-bought categories first", "S3: terminate PR/VI/GU", "Q18: unranked coded 0 in DP").
- The user accepts or rejects each change, and the planner applies the accepted ones before programming.

**Media zip.**
- Files are matched to questions by file name and by the questionnaire's references.
- Static folder: PNG, JPG, GIF, SVG, MP3. Video needs a hosted link (MP4, YouTube, Vimeo). Until one is given, a still frame is shown.
- Anything missing gets a labelled placeholder ("AD CREATIVE NOT YET SUPPLIED") and goes on the missing-inputs list.

## C. Pattern library (T239, T242 and T243, done)

Tested Decipher building blocks the planner selects; the model fills parameters instead of writing raw code. Each pattern was proven on 261233/261207 during P#16126.

**Least-fill selection** (Q11, Q26, Q27 style).
- Pick N items from an eligible set, optionally with a priority stage first.
- Builds:
  - a hidden checkbox of eligible items;
  - the `<quota sheet=… cond="Hid.any"/>` call;
  - a `<suspend/>`;
  - an exec that reads `'/Sheet/marker' in p.markers`.
- Rules:
  - `#cells:N` gives the N least-filled eligible cells, or all of them if fewer are eligible. A plain table gives one.
  - A table with no eligible cell screens the respondent out, so every call needs a `cond`.
  - Counts are per sheet.
  - `hasMarker()` does not see the `/Sheet/marker` form.

**Block order** by least fill or random. Setting `.order` on a block is ignored, so use `goto` (forward and back) with a stored order variable.

**Reporting quotas from screener data.** Device from `device.smartphone/tablet/desktop`, region from the ZIP division, sample source from the `list` value. Each hidden question is followed by a `<suspend/>`.

**Layouts.**
- Multi-brand write-in grid: rows = items chosen earlier, columns = Brand 1–N, filled in order.
- Write-in with an "I don't know" tick per item, in one question, because the error page shows only questions that have errors.
  - The tick fills and locks the box.
  - A following exec codes the answer into a hidden DK variable and clears the text.
  - Match on words: Decipher stores a typed apostrophe as `&#39;`.
- Bipolar slider:
  - `<select uses="sliderpoints.3">`, the only version allowed at compat 153;
  - random pair order and random sides;
  - no `${}` in row text, which crashes the page; sides are swapped by a script;
  - a hidden number question stores the score oriented to Statement A.
- Grouped rows randomised as groups, with an anchored "Other" per group.
- Creative kept on screen through a loop of questions.

**Existing modules.** Make the planner choose the ZIP lookup, sliders and autosuggest from T228–T234 when the questionnaire calls for them. On P#16126 it did not. Why (T242):
- Slider: the planner set `style: slider` on the Q37a statement-pair grid, and the style check cleared it. `settle()` now turns that into a bipolar slider.
- ZIP lookup: the questionnaire has no ZIP table, so the planner made placeholder state variables. A ZIP table in the package now becomes the lookup and replaces the placeholder; its Region column fills the quota file's REGION.
- Autosuggest: nothing in P#16126 asked for type-to-search, so none was expected.

## D. Automated testing (T240, done)

- Generate checks from the plan, the accepted clarification-log changes and the quota sheets. For example:
  - "IYC bought in coffee only → Q11 has coffee";
  - "IYC not aware → Q27 shows 3 competitors";
  - "ZIP 00901 → terminate".
- Run them offline (`logic_qa.py`, `request_check.py`), then compile on the test survey and run scripted respondents with the live respondent runner.
- Read each complete's data back. Check hidden variables, quota markers and scored variables, such as Q37a_A against the orientation.
- Cover both sides of every random or least-fill branch (A→B and B→A, video A and B, both slider orientations) by running enough respondents or by forcing them.
- Remind the user to reset test data before launch, because test completes count toward least-fill quotas.

## E. Generated outputs (T241, done)

- **Client summary PDF:** test link, files, what was programmed by question, quotas, testing, what is not done yet (missing inputs) and points to confirm. It does not say how the work was done and has no internal notes.
- **Internal accuracy report:** check table, fixes, Decipher rules, test results.
- Both are built from the plan, quota mapping and test results, not written by hand.

## Cross-cutting

- Never send questionnaire content anywhere except the test survey and the model the app already uses.
- Live testing only on the designated test surveys.
- Every new Decipher rule goes into the pattern it belongs to and into `decipher_repair.py`, so the same compile error is not hit twice.
