# Decipher programmer gaps: build plan

Status: plan only, nothing built. Written 2026-12-06 after the programming-requests work (T227, commit cb94d75).

**Scope:** seven pieces of work Decipher programmers do today that Quant OS does not:
- multi-language surveys;
- dynamic question styles;
- live respondent checks;
- safe edits to a live survey;
- reporting setup;
- shared text;
- Decipher's built-in modules.

**Out of scope:** in-survey quality checks (point 5 of the review).

**Decipher facts to verify first.** Lines marked **(verify live)** describe Decipher behaviour that has not been checked on our account. The first step of each piece is a small upload to the test survey `selfserve/563/261233`, as was done for T227. Nothing is designed around a guess.

## Build order

| # | Piece | Builds on | Size |
|---|-------|-----------|------|
| A | Live respondent runner | Playwright (added in T227) | M |
| B | Shared text (`<res>`) | none | S |
| C | Multi-language surveys | B, A | L |
| D | Dynamic question styles | A, to check them | M |
| E | Reporting setup (virtual questions, datamap) | none | M |
| F | Safe edits to a live survey | Compare XML, the Decipher data API | M |
| G | Decipher modules (autosuggest lists, ZIP lookups and others) | D, A | M |

A comes first because every later piece needs a way to prove it works on the real survey. B comes before C because translations are much simpler when repeated text lives in one place. D, E and F are independent of each other and can run in parallel sessions once A is in. Each piece lands as its own commit with tests, a TASK.md entry (proposed T228 to T234) and updates to ARCHITECTURE.md, README.md and TEST_PLAN.md.

Every piece also has to keep three things working:
- the offline logic test (`engines/logic_qa.py`);
- the request checks (`engines/request_check.py`);
- XML comparison (`engines/decipher_compare.py`).

Each piece says what it changes in them.

---

## A. Live respondent runner (proposed T228)

**What programmers do.** They take the test survey themselves, path by path, before handing it over.

**Why it matters.** The offline walker reports "check on live survey" for three cases:
- questions inside loops;
- code outside its object model;
- pages that `?start-at` can't reach.

Today nobody checks those cases.

**Design**
- New `services/live_respondent.py`. It drives the uploaded survey from page 1 with Playwright, as one scripted respondent (`RequestCheck.answers`, or a path the logic test generated).
- On each page it finds the visible questions (`div.question.label_X` / `#question_X`) and answers them from the script by code:
  - radio and checkbox: click the input of row `rN` through page script, because the real inputs are hidden (`fir-hidden`);
  - text and number: fill;
  - select;
  - grid: row by column.
- Input names and values need mapping. **(verify live)** Read the names Decipher gives each input type on our compat level (153), and keep a table in the module.
- It records the same facts the offline walker gives:
  - questions asked;
  - error text shown;
  - rows shown and their order;
  - wording;
  - how the survey ended (terminate, complete, over-quota).
- `request_check._expect` is reused unchanged on that record, so one set of expectations serves both runners.
- A question the script gives no answer for gets a valid default (first allowed row; the minimum for a number).
- Limits:
  - a page cap (200) and a time cap per respondent;
  - a fixed number of respondents per run;
  - sequential runs only.
- Each check keeps a screenshot of the last page.
- Test-mode data: **(verify live)** confirm that runs started from the survey's test link are flagged as test data. Also look for a way to delete them, or at least filter them out of `decipher_data.rows`. Field reports must not count them.

**Where it shows up**
- On the Requests tab, **Check live** runs the request's logic checks this way as well as its style checks.
- A check that was not simulated offline becomes passed or failed.
- The Logic test tab gets **Run N live respondents**. It samples paths from the offline run, takes them live, and reports any difference between offline and live.

**Tests**
- Unit tests with a fake page object: answering each question type and reading errors.
- A recorded HTML fixture of each Decipher page type, from the test survey.
- The live run itself is manual, like T227. It is never part of `pytest`.

**Risks**
- Decipher page markup can change. Keep every selector in one table, and fail with "page not understood" instead of guessing.
- Runs are slow, about 2 to 5 seconds a page. Keep counts small and run in the background with progress.

---

## B. Shared text, `<res>` (proposed T229)

**What programmers do.** They put repeated text in resources and use them in questions:
- error messages;
- "Prefer not to answer";
- scale labels;
- brand names.

They write `<res label="X">` once and `${res.X}` wherever it's needed. This keeps wording consistent and gives translators one string instead of twenty.

**Design**
- `compile_decipher` collects repeated strings after the questions are built:
  - every custom error message (validations, confirm codes, T227 requests);
  - any option or instruction text used three or more times.
- It emits one `<res>` per string near the top, after `<samplesources>`, and replaces each use with `${res.LABEL}`.
- Labels are stable, derived from a short slug of the text with a numeric suffix if needed, so rebuilds do not rename them.
- Option labels inside `<row>` take `${res.X}` too. **(verify live)** Confirm that `${res.X}` resolves in a row label, a `<title>` and `error()` text on compat 153.
- Off switch: a questionnaire setting `use_resources` (on by default) for teams that don't want them.

**Keep working**
- `request_check._wording` and `decipher_preview` resolve `${res.X}` from the `<res>` elements before comparing text.
- `decipher_compare` resolves resources on both sides before scoring.

**Tests**
- Resources emitted and used.
- Labels stable over a rebuild.
- Preview and request checks see the resolved text.
- A live upload of a survey that uses `<res>` in a title, a row and an error.

---

## C. Multi-language surveys (proposed T230)

**What programmers do.** For a multi-country study they:
- set the survey's languages;
- export every string for translators;
- import the translations back;
- check that nothing is missing or still in English;
- check layout in long languages (German) and in right-to-left scripts;
- route each respondent to their language from the sample link.

**Decipher facts to settle first (verify live)**
- The survey attributes for languages. Expected: `otherLanguages="..."` on `<survey>`, with the default language in `language`.
- How a respondent's language is chosen. Expected: a link variable, usually `decLang`.
- How translations are stored: Decipher's translation file format and where it lives in the survey directory.
- Whether the API's file upload (`_upload_file` in `services/decipher_launch.py`, already used for quota files and media) can place translation files.
- Whether `<res>` text is translated through the same file.

Write these up in ARCHITECTURE.md before building on them.

**Design**
- **Schema.**
  - `Questionnaire.languages: list[SurveyLanguage]`, each with a code, Decipher's language name and a `link_value`.
  - `Questionnaire.translations: SkipJsonSchema[dict[lang, dict[key, str]]]`, kept by saves that leave it out, as media and requests are.
  - Keys are stable string ids built from the XML: question label plus part (`Q12.title`, `Q12.r3`, `res.errMax`, and so on).
  - The existing market-based `text_variants` and `option_texts` stay for wording that changes by market inside one language. They are not translations.
- **Export.** A **Languages** tab (new, in DecipherViewer) gives an XLSX with columns key, English, and one column per language, plus a context column with the question text and type. Rows already translated are marked, so a second round sends only what changed. If Decipher has its own format, it can also be exported.
- **Import.** Upload the filled XLSX:
  - match by key;
  - report missing keys, extra keys and strings identical to English (likely untranslated);
  - report broken `${...}` placeholders: a translation that drops a pipe is an error, not a warning.
- **AI draft translation (optional).** A model fills empty cells, marked "machine, needs review". It never overwrites a human translation. The project's existing LLM settings decide whether it is offered.
- **Compile.** Add the language attributes and write the translation files as Decipher expects. Upload them with the XML.
- **Checks.**
  - The live runner (A) takes one respondent per language through the survey with `decLang` set.
  - It checks that every page's text is in that language: no English string from the source left, except brand names.
  - It runs the T227 style check for overflow at phone size on long-language pages.

**Keep working**
- The offline logic test is language-independent. It uses codes, not text, so no change.
- Request checks of kind `text` take an optional language.

**Tests**
- Key generation is stable over a rebuild.
- An export and import round trip.
- Missing, untranslated and broken-placeholder reports.
- Compile output for two languages.
- Manual live check: upload a two-language survey and take it in both languages.

**Risks**
- This is the piece most likely to hit a Decipher detail we haven't seen. Hence verify first, and keep the file format behind one module (`engines/decipher_languages.py`).

---

## D. Dynamic question styles (proposed T231)

**What programmers do.** They choose the respondent-facing style of a question:
- button select instead of radio buttons;
- sliders for ratings and numbers;
- card sort for many-item grids on phones;
- drag-and-drop ranking;
- star ratings.

They set the style's options, such as columns, slider labels and snapping.

**Decipher facts (verify live).** Dynamic questions are set with `uses="name.version"` on the question, plus that style's own settings (prefixed attributes). For each style below, confirm on the test survey:
- the current version string;
- the settings used;
- that the data comes out with the same layout as the plain question.

| Style | Applies to | Expected `uses` (verify live) |
|-------|-----------|------------------|
| Button select | single, multi, grid rows | `atm1d` |
| Slider (points) | rating, single grid | `sliderpoints` |
| Slider (number) | numeric | `slidernumber` |
| Card sort | grid, multi grid | `cardsort` |
| Rank sort (drag) | rank | `ranksort` |
| Star rating | rating | `starrating` |

**Design**
- **Schema.** `ProgrammingSpec.style: QuestionStyle | None`, holding a kind from the table and a small typed set of options per kind (columns, labels at the ends, snap, and so on). Unknown settings are not allowed. Each kind lists the question types it fits, and the planner may only pick a kind that fits.
- **Planner.** The planner prompt learns the cues: "slider", "drag and drop", "card sort", "buttons", "stars". It sets `style`. Wording like "use a mobile-friendly layout" becomes a to-do with a suggestion, not a silent choice.
- **Default suggestions.** A grid wider than 7 columns or longer than 10 rows, on a survey with phones allowed, gets a to-do suggesting card sort. Nothing changes until the researcher accepts.
- **Compile.** `decipher_questions` adds `uses` and the settings. The question's rows, columns and data layout do not change.
- **Requests.** T227's attribute allow-list currently refuses unknown names. Allow `uses` with only the versions in the table, so "make Q5 a slider" can go through a request too.
- **Checks.**
  - Offline logic is unchanged, because the data layout is the same.
  - The live runner (A) must answer each style. Inputs differ: sliders have no clickable rows. Add an answering adapter per style, and test each style live once.

**Tests**
- Compile output per style.
- The planner picks only fitting styles.
- Allow-list checks.
- The live runner answers each style (fixtures from the test survey).

---

## E. Reporting setup: virtual questions and the datamap (proposed T232)

**What programmers do.** They add variables that exist only for reporting:
- age bands from exact age;
- nets of brands;
- region from state;
- top-2-box.

These are Decipher virtual questions, computed at report time, so they can be added or fixed after data comes in without re-fielding. Programmers also tidy the datamap (variable labels and value labels) so the SPSS file and crosstabs come out clean.

**What exists**
- `DerivedVariable` already makes hidden variables computed during the survey. They are stored with the data and needed for routing and quotas.
- Virtual questions are for variables nothing in the survey depends on.

**Design**
- **Schema.** `DerivedVariable.virtual: bool`. When true and nothing in the survey references the variable (no cond, quota, pipe or terminate uses it), it compiles as a virtual question instead of a hidden one.
  - **(verify live)** The expected form is a question with its rows and a `<virtual>` element holding Python that sets the value, using the same object model.
  - Before compiling, a check confirms nothing references it. If something does, it stays hidden, with a note saying why.
- **Suggestions from the analysis side.** Quant OS already plans reports (`REPORT_PLANNER_PLAN.md`, tabspec). When a tabspec defines a banner or net that isn't a variable in the survey, offer it as a virtual question. This is where most virtual questions come from in practice.
- **Datamap tidy.**
  - Every question and row gets a clean reporting label. `Question.reporting` and `variable_names` exist; use them for Decipher's alternate-label attribute **(verify live which attribute the datamap reads)**, so the data download shows short labels without changing respondent wording.
  - A check lists variables whose reporting label is missing or longer than SPSS allows.
- **Adding after launch.** A virtual question can be added to a live survey safely. F's edit check marks it as safe.

**Keep working**
- The logic test ignores virtual questions (they are never asked). It also runs their Python through `decipher_exec.Interpreter` on each simulated respondent, so a broken virtual is caught before upload.
- `decipher_compare` treats them as hidden.

**Tests**
- Virtual compiled only when unreferenced.
- The interpreter runs virtual code over simulated data.
- Datamap label checks.
- A live upload, then a data pull through `decipher_data` showing the virtual variable.

---

## F. Safe edits to a live survey (proposed T233)

**What programmers do.** Once a survey has data they follow rules, because breaking them corrupts the data already collected:
- never rename a question or row label;
- never reuse a code for a different answer;
- hide rows instead of deleting them;
- add new rows with new codes;
- check that quota cells still match;
- tell the client what changed for respondents mid-field.

**What exists**
- `decipher_compare` scores two XMLs.
- `decipher_data` reads respondent rows and quotas.
- The launch flow uploads straight to the survey path.

**Design**
- **Knowing a survey is live.** Before an upload to a path that already has a survey, read its respondent count through `decipher_data`. Count non-test records with a status. More than zero means it is live. Cache the result on the decipher_survey artifact with a timestamp.
- **Edit check** (new `engines/live_edit_check.py`). Diff the live XML (`decipher_data.survey_xml`) against the new build, per question label:
  - **Breaks data (block):**
    - a question label removed or renamed;
    - a row or column removed;
    - a row code now meaning a different text;
    - a question's type changed;
    - a loop's iterations changed.
  - **Changes the experience (warn, list for the client):**
    - wording changed;
    - a new condition;
    - a new question in an earlier part of the survey;
    - quota limits changed;
    - new rows.
  - **Safe:**
    - new virtual questions;
    - new hidden variables at the end;
    - style and CSS changes;
    - new rows at the end with new codes.
- **Repairs offered for blocked changes:**
  - a removed row becomes `cond="0"`, kept in the data;
  - a renamed label keeps the old label with new wording;
  - a recoded row gets a new code.
  - These are applied as a "live edit" layer at compile time, the same mechanism as T227's `apply_custom`, so the questionnaire can stay clean.
- **Upload flow.** For a live survey, the upload button first shows the edit report. Blocked items must be repaired or explicitly overridden by the person; the override is recorded. Warnings come with a change log the researcher can send.
- **Quota carry-over.** Quota marker and cell labels must not change on a live survey. Limits may change; `set_quota_limits` exists.

**Tests**
- Each break, warn and safe case from small XML pairs.
- Each repair is applied and passes the check again.
- The upload is refused without an override when the survey is live (fake data client).
- A manual live run: field a few test completes on the test survey, then try a breaking edit.

---

## G. Decipher modules: autosuggest lists, ZIP lookups and others (proposed T234)

**What programmers do.**
- Autosuggest text boxes over long lists: car models, cities, 500 brands.
- Lists loaded from a file instead of 500 `<row>`s.
- ZIP or postcode to region lookups for quotas.
- Occasionally other built-in modules.

**Decipher facts (verify live first).** Read the module catalogue available on our account. Confirm the form for each module we adopt:
- the expected `<logic label=... uses="..."/>` form, and how a question refers to it;
- autosuggest as a dynamic question with a data file;
- how list files are uploaded and referenced.

Build only the modules confirmed.

**Design**
- **Long lists.** A question with more than about 100 options, or one that says "type to search", gets the autosuggest style (D's mechanism). The list is written as a data file and uploaded with `_upload_file`, and the codes are kept so the data layout is a normal coded question.
- **ZIP lookup.** `text_format="zip5"` already exists. Add `ProgrammingSpec.lookup` naming a lookup table (region, state, DMA). The project attaches the table as a CSV of ZIP to value. Compile a hidden variable from it, through Decipher's module if one exists or a resource file plus an exec if not, so quotas can use region directly.
- **Checks.** The offline walker reads the same lookup table, so quotas on region are simulated. The live runner (A) types a ZIP and checks the hidden value through the data pull.

**Tests**
- Data file generation.
- The lookup compiled and simulated.
- A live check of one autosuggest question and one ZIP lookup.

---

## Cross-cutting

- **Requests (T227).** Once D, E and G exist, the builder prompt should prefer these first-class fields to custom code. For example, "make Q5 a slider" sets `style` instead of writing attributes. Add these to the planner-first step in `build_request`.
- **Learning.** Each piece adds lesson types (rated programming lessons, T-earlier). For example, a researcher who always turns wide grids into card sort.
- **Docs per piece:** ARCHITECTURE.md (with the verified Decipher facts), README.md (researcher-facing), TASK.md, TEST_PLAN.md.
- **Rules unchanged:**
  - `uv run ruff check` and `uv run pytest -q` must pass;
  - offline checks are preferred to model calls;
  - live runs are manual and only on the test survey;
  - no new packages without asking. None should be needed: Playwright, httpx and openpyxl (all already dependencies) cover all of this.

## Suggested sessions

- **A first, alone.** Everything else uses it.
- **Then, in parallel, in separate worktrees:**
  - B followed by C;
  - D;
  - E;
  - F.

  They touch different modules. Shared edits are small: `ProgrammingSpec` fields, `decipher_questions.py` for D and G, and the DecipherViewer tab list. Merge them one at a time.
- **G after D.**
