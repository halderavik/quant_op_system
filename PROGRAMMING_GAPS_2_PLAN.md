# Survey programming gaps, round 2: build plan

Status: built and checked live on 261207 as T245–T250 (2026-12-12; see TASK.md), not committed. Written 2026-12-12 after the typing tool (T244, commit 6b86594). Changes from the plan, from live checks: Decipher stacks grids as cards on phones already, so piece D adds no style, and "maximum 10 rows" warns with two fixes (card sort, or split) instead of paging rows automatically; compat 153 has no date picker, so piece F checks typed dates; the walker's loop copies feed the live/offline comparison directly.

**Scope:** six gaps left after T228–T244.
- **Formats:** ranking, mobile layouts and dates.
- **Checking:** loops in the offline check, hidden values in the live check, and survey code the offline check doesn't model.

**Evidence.** I read the open to-dos in the 30 questionnaires saved locally (latest version of each):
- 50 to-dos are about mobile layout. Most are "Use mobile vertical cards; maximum 10 rows" or the build's own "wide grid, consider a card sort" hint.
- 11 are about ranking. Most ask for tap-to-rank rather than drag only. Others ask for rank values stored as 1, 2, 3 and for 0 for unranked items.
- None of the 30 has a date question.
- None uses a `loop` question type: loops come from `ProgrammingSpec.loop`, as in P#16126.

**Rules for every piece** (as in the earlier plans):
- Each Decipher behaviour marked **(verify live)** is checked with a small upload to test survey 261207 or 261233 before anything is designed around it.
- No new packages without asking.
- Each piece lands with:
  - tests;
  - a TASK.md entry (proposed T245–T250);
  - updates to ARCHITECTURE.md, README.md and TEST_PLAN.md.
- Each piece keeps the following working, and says what it changes in them:
  - the offline logic test (`engines/logic_qa.py`);
  - the request walker (`engines/request_check.py`);
  - the live runner (`services/live_respondent.py`);
  - XML comparison.

## Correction to the gap list

Item 1 said ranks are drop-downs only. That is wrong. `decipher_questions._rank` already builds a `<select>` with `uses="ranksort.7"`, `unique="none,cols"` and `minRanks`. "Top N" ranks also get optional rows and an exact-count check. The README line saying "ranks do not attach a visual rank-sort style" is about the preview, and is out of date. The real rank gaps are below.

## Build order

| # | Piece | Builds on | Size |
|---|-------|-----------|------|
| A | Hidden values in the live check (item 5) | the live runner, `decipher_data` | S |
| B | Survey code the offline check doesn't model (item 6) | none | S–M |
| C | Ranking: tap-to-rank, rank values, unranked as 0 (item 1) | A, to check stored values | M |
| D | Mobile layouts: vertical cards and stacked grids (item 2) | A | M |
| E | Loops in the offline check (item 4) | B | L |
| F | Dates (item 3) | A | S |

A comes first because C, D and F all need to prove what Decipher stores, and today that takes a manual data pull. B is small and makes E easier. C and D clear most of the open to-dos. F is last because no saved questionnaire has a date question.

---

## A. Hidden values in the live check (item 5, proposed T245)

**Gap.** The live runner reads only what is on the page. A check that expects a hidden variable comes back "not simulated" (a segment, a lookup value, a least-fill assignment, a computed total). It also stopped the respondent early when that was the only expectation (seen on 261207 in T244). The data had to be pulled and compared by hand.

**Design**
- Tag each live respondent so their record can be found.
  - The runner opens the survey with an extra link variable, `qos_run=<random id>`.
  - The compiler declares it as a `<var>` on the open sample source **only in test uploads**. A flag on `compile_decipher` keeps it out of the client survey.
  - **(verify live)** Decipher records an undeclared link variable in the data, or rejects it. If it is recorded, no declaration is needed.
- After the run, `live_respondent` pulls the rows through `DecipherDataClient.rows` and finds each respondent by `qos_run`. It then judges each `value` expectation against that row:
  - single choice: the code;
  - multiple choice: `Xr1`… 1/0;
  - number: the number.
- If the row isn't there yet (Decipher can lag), retry for up to 30 seconds. After that, report "not found in data" rather than failing.
- Remove the "stops early" behaviour: a respondent with only `value` expectations still answers to the end.

**Tests**
- Unit:
  - the row lookup by run id;
  - judging a value from a row, for single, multiple and number values;
  - the flag keeps `qos_run` out of non-test builds.
- Live: rerun the T244 typing check. The three per-segment checks should pass live with no manual pull.

---

## B. Survey code the offline check doesn't model (item 6, proposed T246)

**Gap.** Some survey code makes the walker raise `NotSimulated`. Each such check is reported as "check on live survey".

**Found in passing in T244:** the compiler's own "first answered" computation uses `Q.selected.value`. `PartView` has no `value` attribute, so that code is never simulated.

**Design**
1. **Measure first.** Run the walker over the benchmark projects' compiled XML (the 30 saved questionnaires) and count `NotSimulated` reasons. Fix them in order of count. Write the counts into the TASK entry.
2. Likely fixes, confirmed by the count:
   - `part.value`: the row's `value` attribute, else its index;
   - `.val` on a checkbox grid row: the list of ticked column indexes, as Decipher returns it **(verify live)**;
   - `.selected` on a grid row;
   - `cols` and `choices` attributes;
   - `len()` on a question's `rows`.
3. Every fix gets a test that runs the same snippet in the interpreter and compares the result with the value recorded from a live Decipher page. Capture those values once with a small exec on 261207 that writes them into a hidden text question, then read them through piece A.

**Done when** the benchmark's not-simulated count drops, and the compiler emits no code the walker can't simulate.

---

## C. Ranking (item 1, proposed T247)

**Gaps, from the to-dos**
1. Tap-to-rank instead of drag only. 5 of the 11 rank to-dos ask for this, often with "an accessible alternative".
2. Rank values stored as 1, 2, 3. A review finding said the rank choices had no explicit values.
3. Unranked items stored as 0 ("zero_unselected autofill").
4. "Store Q15r1 through Q15r7 as each item's rank." This is probably already true; confirm through A.

**Facts to check first**
- **(verify live)** Does `ranksort.7` at compat 153 accept a click or tap on an item to give it the next rank? Decipher's rank sort documentation describes both drag and click modes. Check on a phone-sized browser in the Browser pane.
- **(verify live)** What does the data hold for a ranked item with and without `value=` on the choices, and for an unranked item?

**Design**
- Add `QuestionStyle.kind = "tap_rank"`, or a rank option on the existing style:
  - If `ranksort` supports click mode, use it with that setting.
  - If it doesn't, fall back to a drop-down per item (the select grid without `uses`). That is the accessible alternative the notes ask for, and the runner and walker already support it (`select_grid`).
- Always write `value="1"`… on the rank choices, so the data is the rank number whatever the label.
- Unranked as 0: add an exec after the question that sets each unranked row to 0, when the plan says so (`ProgrammingSpec.unranked_zero`). Decipher can't store 0 in a select with no 0 choice. **(verify live)** If so, add a hidden 0 choice, or keep the zeros in a hidden number list `Q15_RANK` and say which one in the TASK entry.
- Update the planner prompt and `style_problem`, so "tap-to-rank", "not drag-only" and "accessible ranking" notes become the style instead of to-dos.

**Tests**
- Compiler output for each variant.
- The walker and the logic test rank the same way.
- Live: one respondent per variant. Check the stored ranks and the zeros through A, and take a screenshot at phone width.

---

## D. Mobile layouts (item 2, proposed T248)

**Gaps, from the to-dos.**
- "Use mobile vertical cards; maximum 10 rows" (and "without horizontal scrolling").
- The build's own "wide grid for phones, consider a card sort" hint, which nobody acts on.

**Facts to check first**
- **(verify live)** How does a plain radio grid render at phone width on our theme and compat?
  - Decipher's responsive layout may already stack a grid row by row on small screens. If it does, "vertical cards" needs no style, and the to-do can be closed with a note.
- **(verify live)** Do `atmtable.6` or `cardsort.8` show one row per card at phone width only, or on every device?

**Design**
- New style kind `mobile_cards`: each grid row is a card with its scale as buttons, stacked down the page. Built from whichever the live check shows works:
  - the plain grid (if it already stacks);
  - `atmtable` with its mobile setting;
  - `cardsort`.
- "Maximum 10 rows": when a grid has more than 10 rows, split it across pages of 10. It stays one question in the data. **(verify live)** Use Decipher's row paging if compat 153 has it; otherwise use two questions with a virtual question that joins them for reporting (piece E of the first gaps plan built virtual questions).
- The planner turns "mobile vertical cards", "no horizontal scrolling", "stacked" and "one row at a time" into this style. The compiler applies it, so these notes stop being to-dos.
- The "wide grid" hint becomes a one-click fix in the Decipher panel (set the style), not just a to-do.

**Tests**
- Planner mapping of the note texts, from the 50 real to-dos stripped to their wording.
- Compiler output.
- Live:
  - screenshots at 375 px and 1280 px wide;
  - stored values unchanged against the plain grid (through A).

---

## E. Loops in the offline check (item 4, proposed T249)

**Gap.**
- `request_check.Survey._flatten` keeps questions inside a `<loop>` out of the steps, and `logic_qa` adds them to `skipped`.
- So nothing inside a loop is checked offline: routing, piping, conditions or terminates. Loops matter: P#16126's activation loop is where most of its manual work went.
- The live runner does follow loops, but only on the uploaded survey.

**Design**
- **Walker.** Expand each `<loop>` into one copy of its steps per iteration:
  - Read the `looprow`s (label and `loopvar` values) and the loop's `cond`.
  - Read the rows each iteration's `cond` allows, and any exec that sets the loop order (`randomize`, or an order taken from another question).
  - In each copy, replace `[loopvar: name]` in labels, conditions and wording, as Decipher does. The labels become `Q31_1`, `Q31_2`…, which is how the data and the live runner already name them.
  - Answers are kept per expanded label.
  - **(verify live)** Check how Decipher names a looped question with an underscore in its own label, and how `loopvar` pipes into a row `cond`. Two small loops on 261207 settle both.
- **Logic test.** Treat each expanded question as its own question with the same plan. The questionnaire side applies the question's display logic once per item, with the item's code as the loop variable. Stop adding looped questions to `skipped`.
- **Request checks.** `ScriptedAnswer.question` may name a loop copy (`Q31_2`). An answer given for `Q31` applies to every pass (the live runner already does this).
- **Synthetic data** already writes `Q10_1`…; check that the expanded names match.

**Tests**
- Walker tests on loops:
  - a fixed list;
  - a list picked from an earlier question;
  - a random order;
  - a condition per iteration;
  - a terminate inside a loop;
  - piping `[loopvar: label]` into the wording.
- The P#16126 survey walked end to end with its activation loop checked.
- Logic-test agreement on the loop projects in the benchmark.
- Live runner and offline walker agree on 10 respondents on 261207.

**Size.** Large: the walker, the logic test and the coverage run all change. Split it into two commits:
1. walker and request checks;
2. logic test and coverage.

---

## F. Dates (item 3, proposed T250)

**Gap.** A date is a text box with a YYYY-MM-DD format check. There is no calendar, and nothing stops a date that doesn't exist (2026-02-31) or a date outside a range. No saved questionnaire has a date question today, so this piece is small and last.

**Facts to check first**
- **(verify live)** Does compat 153 offer a date-picker dynamic question, and what does it store? If not, does `verify="date(...)"` on a `<text>` work, and in which formats?

**Design**
- Use the picker if one exists. Otherwise keep the text box and replace the format check with a real one: the day must exist in that month, and the date must be inside the plan's range (`min_value`/`max_value` read as dates, such as "in the last 12 months").
- Allow month and year only ("MM/YYYY"), a common screener format, as `ProgrammingSpec.date_format`.
- Teach the walker and the logic test the same check. Range conditions on dates ("purchased in the last 3 months") then compare correctly.

**Tests**
- Validation of real and impossible dates.
- Range conditions.
- Month/year format.
- Live: one valid and one invalid date. The stored value is read through A.

---

## Not in this plan
- MaxDiff scoring and conjoint estimation (analysis, not programming).
- Typing tools that use distance to segment centres.
- In-survey quality terminates (speeders, attention checks), which the first gaps plan also left out.
