# Testing, Evaluation and Acceptance Plan

## 1. Test strategy

A working feature requires a schema test, algorithm/tool test, API integration test, UI integration smoke test and a reference golden test where appropriate. LLM plausibility is not a substitute for deterministic statistical correctness. Use synthetic data with fixed seeds; avoid putting real respondent data into public test fixtures or trace exports.

## 2. Golden dataset pack to create

- `survey_small.sav`: 100 synthetic respondents, IDs, weight, gender, age, 5-point trust, NPS, satisfaction, single-select category, multi-response brand flags, purchase intent, 1+ OE fields. Include user-missing codes 98/99, absent data, weight zero, weighted/unweighted differences, nonrespondent skip paths.
- `survey_analysis.sav`: synthetic classification and continuous outcomes with known seeded regression/clustering structure; documented ground-truth calculations and predictable segment membership.
- `oe_truth.csv`: 30+ short synthetic responses with human-reviewed codes, multiple themes and mixed sentiment; exercise net deduplication and blank answers.
- `study_scope.md`: SOW prompting a multi-module survey with eligibility, routing, metrics and quotas.
- `tabspec_canonical.xlsx`: complete canonical workbook.
- `tabspec_external.xlsx`: one importable alternative style and one ambiguity requiring user confirmation.
- `expected_results.json`: reference bases, counts, weighted estimates, standard errors/p-values where valid, net frequencies and output expectations computed independently of implementation.

## 3. Unit test matrix

| Component | Essential assertions |
|---|---|
| Variable metadata | SPSS exact names, value labels, missing, numerical/text type, original immutable |
| Questions | unique IDs, valid routing refs, branch reachability, exclusive option consistency, ordered modules |
| Spec schemas | unique table IDs, valid banner IDs and category code references, no unresolved variables allowed in execution |
| Weights | finite, zero, missing, invalid negative, effective base, weighted denominator |
| Single response | counts sum to eligible bases and percentages per exclusive category sum approximately to 100% when exhaustive |
| Multi-response | respondent counted once per option; distinct eligible base; percentages may exceed 100% |
| Net/subnet | union-of-ID count, no double counting of respondent in parent net |
| Derived variables | correct reverse coding/grouping/filter application, path injection blocked |
| Significance | reference outputs within tolerance; no misleading p-value when assumptions cannot be met |
| Regression | coefficient direction, fit metrics, seed, sample flow, missing handling, convergence warnings |
| Clustering | feature scaling, seed reproducibility, size totals, silhouette or fit criteria |
| OE | code IDs valid, blanks accounted, reviewer override applied, hierarchy and count reconciliation |
| Export | files exist, correct content type, XLSX readable in openpyxl, DOCX readable in python-docx |
| Artifacts | semantic edits create new revision, stale dependencies, compare-and-swap conflicts |
| Sandbox | no key exposure, blocked path traversal, timed-out job termination, no network by default |
| Quotas | quota.xls layout (defines, percentages of a total, nested cells, `inf`), quota calls after the last answer used and the screener, uncovered answers and short limits warned, limits saved and applied, synthetic cells from the plan (`test_decipher_quotas.py`, `test_quota_edit_synthetic.py`) |
| MaxDiff and conjoint | balanced generation, identical concepts never shown, Excel round trip, upload errors by row, loop XML over the design, exercise without a design is a to-do (`test_choice_designs.py`); logic test against the stored design (changed design, wrong order, positions stored, None, missing exercise, the API route), synthetic best/worst codes per version and the SPSS checks, preview tasks for version 1 (`test_choice_checks.py`) |
| Shared text | repeated labels and errors become resources placed before the questions, stable labels, single uses kept inline, the off switch kept by saves, request checks and parsers reading resolved text (`test_decipher_res.py`) |
| Languages | Decipher resource ids (shared rows translated once), language files with only current translations, outdated and missing counts, `otherLanguages` and the right-to-left style, translator sheet export and import (pipes kept, unknown rows, blanks, wrong columns), settings kept by saves, filling from the questionnaire translation, live helpers (`decLang` link, English left, translated exits) (`test_decipher_languages.py`, `languagesPanel.test.ts`); live on the test survey: taken in Spanish on desktop and phone |
| Question styles | each style's Decipher version and tag (slider and stars as a select), prefixed settings kept in the XML, choice labels in conditions, styles that do not fit dropped to the to-dos and warned, the wide-grid card-sort suggestion added once, request `uses` limited to known versions, a refused style removed with its settings (`test_decipher_styles.py`); live on the test survey: accepted, rendered, answered by random respondents, stored data checked |
| Reporting setup | unreferenced variables become virtual questions, referenced, link-read or screening ones stay hidden with the reason, the walker never asks a virtual and runs it after the interview, a broken virtual caught by the logic test, `alt` labels and SPSS length warnings, report-plan banners offered and added through the routes (`test_decipher_virtual.py`, `reportingPanel.test.ts`); live on the test survey: virtual computed in the data, label in the datamap |
| Live-edit safety | each block, warn and safe change on small XML pairs, renamed questions with references, repair then re-check, CDATA refusal, the live state kept, the upload gate refusing, repairing and overriding, a survey not live uploading unchanged (`test_live_edit_check.py`, `liveEditReport.test.ts`); on the test survey: read as testing (not live), and the check and repair run on its deployed XML |
| Decipher modules | autosuggest box and answer file, multiple choice boxes, a list the survey uses kept, autosuggest on a question without a list refused, long-list hints, the runner's answer from the list, lookup compiled with its file, the walker simulating the lookup (and saying it cannot without the file), bad lookup codes, routes for autosuggest and lookups including clashes and conflicting keys, lookups kept across an editor save (`test_decipher_modules.py`, `modulesPanel.test.ts`); live on the test survey: two random respondents through the autosuggest and ZIP questions, key, text and region checked in the data |
| Modules in the logic test and the data | region quota checked through the lookup (gaps only from ZIPs outside the table; a missing cell caught), autosuggest answers added to pulled data as codes, Other (specify) for unlisted text, the list's code for text typed in full, one column per answer for a multiple choice, and a field pull end to end (`test_decipher_modules.py`); live: the test survey's real SPSS file and JSON rows give `QCAR` codes next to the region |
| Project package | quota workbook read (defines, `#cells`, cross tables, `inf`), markers matched by code and wording with notes, unreadable conditions to confirm, bot checks left out, clarification log read with question ids, media placed by name or wording (answer level), placeholders for missing media, creatives matched to loop items by name, number or code with ties left unplaced, upload route recognising each file (`test_project_package.py`) |
| Quota patterns | least fill picking N with eligibility, the walker drawing least-fill cells, random pick N, device variables, quota-file selections creating or switching hidden variables, section order by gotos for every order, first-block table ordering the rotation, sample source read from `list` with a source per value, ZIP table filling a planned state variable and the quota file's REGION (`test_quota_patterns.py`) |
| Layouts | write-in grid with boxes in order on chosen rows, "I don't know" tick per item, bipolar slider scored to the first statement whatever the sides, non-pairs kept as a grid, creative per loop item from a hidden-variable loop, slider style on pairs settled as bipolar, row groups shuffled as wholes with each group's Other last (`test_decipher_layouts.py`) |
| Hidden values in the live check | the run tag on each link, the record found by it (the last match, not a longer tag), single, number and multi values compared, waiting for the record (`test_live_stored_values.py`); live on 261207: `hSEG` matched for three segments and a wrong expectation failed |
| Survey code the offline check did not model | `gt`/`lt` words, a noanswer screen-out, link values, one generated check per link value, a `.selected.value` copy (`test_walker_gaps.py`); stored surveys: not-simulated reasons 118 to 0; live on 261207: link market, noanswer screen-out, `gt` straight-line flag |
| Ranking | top-N counts ranked rows (`.any`, -1 when unranked), rank values, drop-downs without the rank sort, unranked items 0 in `LABEL_RANK`, the live runner ranking as scripted (`test_rank_variants.py`, `test_plan_tests.py`); live on 261207 at phone width: tap to rank, ranks and zeros in the data |
| Phone grids and long grids | the card-sort hint only past 10 rows, a row cap warning unless a card sort (`test_decipher_styles.py`); live at 375 px: plain grids stack as cards, a card sort shows one row at a time |
| Loops in the offline check | one copy per chosen item with the item piped in (with `&`), a copy answer overriding the loop answer, a screen-out in a loop, random order per respondent, checks on copies, a looped terminate labelled per pass (`test_walker_loops.py`); the logic test counting passes and catching a loop over every brand (`test_programming_gaps.py`); stored surveys walk with nothing unsimulated; live on 261207: 10 of 10 random respondents agreed with the offline replay |
| Dates | real dates and leap days, the format, ranges relative to today and fixed, month and year compared by month, date conditions in the walker and the logic test, typed text escaped as Decipher does (`test_dates.py`); live on 261207: a valid date stored, 31 February, 13 months ago and a future month refused, a 4-month-old date skipping a "last 3 months" question |
| Segment typing tool in the survey | exec reads answers by the ticked box; 60 random respondents typed by the survey exactly as the weights say; a skipped input leaves the segment blank; one generated respondent per segment passing (every grid row answered); an unreachable segment and a missing question as warnings; data columns and sheet rows matched to questions, with a hand mapping; client weights either way round; a segmentation's typing tool typing the same in the survey as `classify` (the Excel arithmetic); routes add, refuse unmatched names, and remove (`test_typing_tool.py`, `modulesPanel.test.ts`); live on 261207: one respondent per segment and five random ones, `hSEG` in the data matched the weights 8 of 8 |
| Generated tests and outputs | checks written from assignments, screen-outs and lookups; coverage finding every assigned value and reporting values no one can get; ranking drop-downs walked row by row; device given to the walker; "code unranked as 0" not prefilling a ranking; client summary PDF and accuracy report built and stored by the route (`test_plan_tests.py`) |
| Live respondents | answering radio (scripted, and defaults that avoid screen-out rows), checkboxes with Other boxes, grids, allocations; loop pages matched to their question; endings from the exit message; a screen-out and an error recorded and judged by the request expectations; unknown pages reported, not guessed; live results settling unsimulated checks and live failures counting; the route needs an uploaded survey (`test_live_respondent.py`) |
| Programming requests | custom validate written and passing, checks failing without the code, Decipher's built-in checks, order rules over every shuffle, piped text, grids by code, unknown names kept out, code outside the evaluator reported as not simulated, lint refusals (imports, files, dunders, f-strings, eval), CSS/attribute/JavaScript rules, the API (build, keep through rebuilds, remove, retries then left out, waiting for input, needs a model), chat detection, live colour comparison (`test_programming_requests.py`) |
| Reviewer standards | hidden questions on their own page and in questionnaire order, code after the hidden question it fills, no code reading a question on its own page, questionnaire punch codes on piped lists (per-row `cond`), bold and italic as markup with bold pipes, italic instructions with a full stop, no `optional="0"`/`atleast="1"`, resources only for long repeated labels, category headers as `<group>` with `shuffle="rows,groups"` and Other last, quota.xls wiring (missing sheet, undefined marker, missing row, call too early), a target left off a natural-fallout cell flagged, Word emphasis kept on import, a standard "Please" instruction on every visible question, loop rows tested as text (`'[loopvar: label]' in '12'`) flagged; a write-in per item built as a loop with `<noanswer>` (`test_decipher_layouts.py`), accepted and taken live on 261207 (first box required, boxes in order, skipped items not asked); the standards check (`review_standards.py`) finding each problem and passing a generated survey; live page problems (broken image, formatting as text, placeholder, fatal error) (`test_decipher_review_standards.py`); live on 261207: P#16126 fixed XML accepted, four respondents (two completes, two screen-outs) with one question per page and no page problems, hidden values read back from the data, group headers shuffling with Other last; full recheck on 16 Dec on 261233: all 72 reviewer points checked against the XML and every live page (`tools/review_check.py`), Q2/Q5 loops (empty Q2 error, Q5 "I don't know"), both Q16 orders, the boost with Main full on 261207, final XML identical on the delivered survey 2612100 (no data) |
| Programming to-dos | no false alarms, number-list rows, derived variables planned again, link variables kept, market tag on one option, specify-text pipes (`test_common_todos.py`) |

## 4. Example deterministic invariants

For each single-response non-overlapping table column, sum of unweighted category counts plus excluded/missing counts equals eligible input base, subject to explicit `show_missing` policy. With valid nonnegative weights, weighted numerator is between 0 and weighted denominator for a proportion. All displayed percentages are within 0..100; allow rounding differences. For each net: weighted/unweighted net reach cannot exceed eligible base and cannot be lower than its largest included child category. For the same filter, a union of C1 and C2 with overlap has count `n(C1) + n(C2) - n(C1 intersection C2)`. OE row-level final assignments must join to a unique response row key. For clustering, segment assignment count equals model-valid N. For regression, all narrative coefficient/metric references resolve to result fields. Reported respondent base must match the analysis sample-flow object.

## 5. Agent evaluations (non-deterministic)

Maintain a gold prompt set with exact expected *structural* requirements and quality rubric, not exact model prose. Evaluate: objective coverage, bias/wording quality, skip logic validity, whole-study coverage, correct dataset mapping, clarification appropriateness, clear noncausal interpretation, OE code consistency, and validator ability to identify injected wrong numbers. Use at least 5 questionnaires across distinct study types and 10 crosstab/analysis prompts with different missing-detail patterns. On model changes rerun the suite. An expert human should review sample questionnaire and codeframe results before acceptance; automated rubric scores alone are insufficient.

## 6. End-to-end test scripts

### E2E-1 Questionnaire and revision
Create project; upload `study_scope.md`; request complete instrument; verify structured artifact + editor; manually change Q5 option; ask chat to change skip; verify both changes remain and version increments; export DOCX; restart app, retrieve latest version.

### E2E-2 Whole-study tab spec
From active questionnaire generate spec; verify every eligible question represented or explicitly excluded; edit a banner; export XLSX; re-import and compare normalized JSON. With dataset attached, map variables and verify mapping report.

### E2E-3 Weighted crosstab
Upload `survey_small.sav`; request trust by gender using weight; compare exact stored weighted percentage, weighted/unweighted bases, net values with `expected_results.json`; open right-panel tab viewer, export table Excel; verify filename and contents.

### E2E-4 External tab spec
Upload supported noncanonical format; preview detected mapping; approve; run tables and validate; then upload ambiguous format, ensure execution is blocked until mapping is resolved. Every skipped table must appear in exception log.

### E2E-5 Advanced analysis
Request logistic regression without dependent variable; system requests missing roles. Supply dependent and predictors, filter/weight; execute and verify numerical output and actual code, report and charts. Request MaxDiff analysis: system states out of scope without silently running alternative.

### E2E-6 Coding
Select OE variable, produce/edit frame; run code batches; correct one row in UI; verify aggregates change and net counts are deduplicated; export workbook, codeframe and report; reload and preserve reviewer correction.

### E2E-7 Validator failure
Manually inject incorrect percentage into a report draft and broken route into questionnaire; validation must reject, show exact discrepancy and repair using actual computation or explicit user edit. It must not claim a successful final report.

### E2E-8 Context and general task
After questionnaire and tabs exist, request “Make a chart from the latest Q5 table and put it in a short report.” Confirm source is the latest project table, report references exact figures, sandbox/log outputs exist and artifact is viewable.

### E2E-9 Programming quotas, markets and exercises (real models, Decipher test survey)
Upload a Word questionnaire with a total, a 50/50 gender quota, age nested within gender, a Japan-only question, a US-only option, an Other (specify) brand piped later, a MaxDiff and a conjoint. Import it exactly and program it. Check: the quota plan and quota.xls; `HV_COUNTRY` read from the link with its link values; the Japan-only base and the US-only option (and the question itself asked in every market); the pipe from the specify box; both exercises with their setup. Generate both designs and upload one design file through the Designs tab, including a file that must be refused. Upload the survey and quota.xls to the Decipher test survey and read the limits back; edit and apply limits. Run the logic test and synthetic data (quotas from the plan). Take the survey in a browser as a Japan and a US respondent through every MaxDiff and conjoint screen, and read the stored record back from Decipher. Delete the project.

### E2E-10 Decipher AI fix and survey media (real models, Decipher test survey)
Upload a survey with a broken condition: the AI fix must correct it and Decipher must accept it, with the fix listed as `AI fix: …`. Upload one that needs a file Decipher names (quota.xls missing): the **Fix with AI** box must take a note and the file and the survey must be accepted. On the Media tab, add a PNG to a question, a logo beside one answer, an MP3 to an instruction, a YouTube link and a hosted MP4 link; a video file and a WAV must be refused with a reason. Upload and take the survey as a respondent: every image loads and every player plays.

### E2E-11 Rating reasons become rules
Rate an agent output thumbs up with a reason that names a practice, and another thumbs down with what to change. Both prompts must appear; Skip must send a rating alone. Run rule distillation: each reason becomes a project rule on the Learned rules page; a bare thumbs up teaches nothing.

## 7. UI quality criteria

No horizontal overlap at a typical 1440px desktop width; right panel can be resized; keyboard navigation works for chat and grid editing; panel supports visible saved/unsaved/conflict states; a result that cannot be edited does not show a misleading edit button; every action has corresponding effect; numeric cell tooltips indicate weighted/unweighted bases and table notes; long tables virtualized; errors are concise and actionable.

## 8. Sign-off requirements

Pass all essential deterministic tests, backend/API integration, smoke E2Es and a manually reviewed scenario for each agent. Log known missing adapters or limitations explicitly. Never count “LLM produced reasonable sounding table” as a successful crosstab test. `TASK.md` acceptance A01–A10 must be verified with artifacts and test output.
