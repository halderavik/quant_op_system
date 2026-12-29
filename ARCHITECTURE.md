# Quant OS system architecture

Quant OS takes a survey study from a client brief to a client-ready deck. A researcher works in one browser workspace: a chat drives specialist agents, and every output (questionnaire, Decipher survey, tab spec, tables, analyses, codeframe, weight, report) is an editable, versioned artifact.

It runs as a **local single-user app**: a FastAPI backend and a Vite/React frontend on the researcher's machine. Outside services are called only from the backend, so no key reaches the browser.

**Ground rules the design follows:**
- **Numbers come from code, never from a model.** Crosstabs, significance, weights, statistics, code frequencies and every chart value are computed in Python. Models plan, draft, map and write words; a validator checks the words against the computed results.
- **The researcher can edit everything.** Chat edits and panel edits go through the same revision API, with optimistic locking.
- **Nothing outside the app changes without a click.** Decipher uploads, Prolific purchases and connector writes (Drive, Slack and so on) wait for an approval.

Related documents: [DATA_CONTRACTS.md](DATA_CONTRACTS.md) (schemas), [PRD.md](PRD.md) (product), [README.md](README.md) (setup and features), [demo/DEMO_PLAN.md](demo/DEMO_PLAN.md) (demo runbook).

---

## 1. System context

```mermaid
flowchart TB
    researcher(["Researcher"])
    respondent(["Survey respondent"])

    subgraph local["Researcher's machine"]
        ui["Frontend<br/>Vite + React<br/>localhost:5173"]
        api["Backend<br/>FastAPI<br/>localhost:8000"]
        db[("SQLite (WAL)<br/>data/studio.db")]
        files[("Project files<br/>uploads, Parquet, exports")]
        sessions[("Agent sessions<br/>data/sessions.db")]
        sandbox["Analysis sandbox<br/>Docker, no network"]
        autocoder["Ad Hoc AutoCoder<br/>local package"]
    end

    subgraph models["Model providers"]
        openai["OpenAI<br/>gpt-5.4-mini backup, AutoCoder<br/>Agents SDK, Responses API, web search"]
        anthropic["Anthropic Claude<br/>backup model only"]
    end

    subgraph field["Fieldwork services"]
        decipher["Decipher<br/>survey programming and hosting"]
        prolific["Prolific<br/>sample quotes and purchase"]
        bot["Bot-detection API<br/>Cloud Run"]
    end

    subgraph tools["Team tools via MCP"]
        drive["Google Drive"]
        slack["Slack"]
        m365["Microsoft 365"]
        custom["Custom MCP servers"]
    end

    researcher --> ui
    ui -- "/api proxy, SSE" --> api
    api --> db & files & sessions
    api --> sandbox
    api --> autocoder
    api --> openai
    api -. "when OpenAI fails" .-> anthropic
    autocoder --> openai
    api -- "upload XML (approval),<br/>pull data and quotas (read only)" --> decipher
    api -- "quote, launch, refresh" --> prolific
    api -- "read results" --> bot
    api -- "read freely, write after approval" --> tools
    respondent -- "takes survey" --> decipher
    decipher -- "tracker script sends behaviour" --> bot
```

| Boundary | What crosses it | Control |
|---|---|---|
| Browser to backend | Requests, task events (server-sent events) | Vite proxies `/api`; keys stay in `backend/.env` |
| Backend to model providers | Questionnaire text, variable labels, aggregated results, open-end batches | No respondent-level numbers are needed for any computed result |
| Backend to sandbox | A checked analysis script and the data it needs | `--network none`, no API keys, restricted imports and file access |
| Backend to Decipher, Prolific, MCP tools | Survey XML, sample orders, files and messages | Every write waits for an approval card or button |
| Decipher to backend | Respondent rows, quota state and SPSS files from Fieldwork pulls | Read-only GET calls, on **Pull now** or a schedule the researcher sets |
| Respondents to bot-detection API | Behaviour events from the survey page | Signed survey token; the API stores only allowed event types |

---

## 2. Backend layers

The backend is one FastAPI process. Requests enter through `api`, chat tasks run through the `agents` orchestrator, the work happens in `services`, and anything numeric happens in `engines`, which make no model calls.

```mermaid
flowchart TB
    subgraph api["api/ HTTP routes"]
        routes["routes.py<br/>projects, chat, tasks, artifacts, files, SSE"]
        r_lib["routes_library<br/>datasets, downloads"]
        r_more["routes_datasets, routes_sample, routes_live_quality, routes_field,<br/>routes_weighting, routes_todos, routes_tracking,<br/>routes_translation, routes_segmentation, routes_business,<br/>routes_connectors, routes_learning, routes_jobs"]
    end

    subgraph agents["agents/ model-facing logic"]
        orch["orchestrator.py<br/>task state machine"]
        router["router.py + intent.py<br/>request to intent contract"]
        resolver["variable_resolver.py<br/>plain words to columns"]
        sdk["sdk.py run_structured<br/>provider routing, backup, cache"]
        missing["missing_roles.py<br/>says what a request names that the data lacks"]
        specialists["specialists<br/>questionnaire, analysis planner and coder,<br/>coding, synthetic, cleaning, report planner and writer,<br/>weighting research, connector agent"]
    end

    subgraph services["services/ use cases"]
        svc["questionnaire_import, decipher_program, program_review,<br/>programmer_todos, logic_qa_run, xml_compare,<br/>quota_plan, quota_edit, choice_designs,<br/>sample_quote, synthetic_run, live_quality, field_monitor, decipher_data,<br/>cleaning_run, weighting_run, datasets, tabspec_run, execute, analysis_run,<br/>coding_run, autocode_run, report_plan_run, report_run,<br/>tracking, translation, segmentation_run, proposal_run, signoff, data_delivery"]
    end

    subgraph engines["engines/ deterministic code, no model calls"]
        eng["crosstab, significance, weighting, tabbook_excel,<br/>decipher_* (XML, quota, choice, repair, preview, tracking, compare), logic_qa, flow,<br/>choice_design, quota_targets, field_monitor, synthetic_sim, cleaning_*, coding_agg, analysis/*,<br/>segmentation, proposal, pii, report/* (compute, pptx_build), spss, charts"]
    end

    subgraph data["data access"]
        repos["repositories/<br/>projects, artifacts, datasets, tasks, files"]
        schemas["schemas/<br/>Pydantic contracts"]
        models_tbl["models/tables.py<br/>SQLAlchemy tables"]
    end

    learning["learning/<br/>capture corrections, distil lessons"]
    connectors["connectors/<br/>MCP client, OAuth, catalog,<br/>Drive server mounted in-process"]
    sandbox["sandbox/runner.py<br/>Docker or labelled subprocess"]

    routes --> orch
    r_more --> services
    r_lib --> repos
    orch --> router & resolver
    orch --> services
    services --> specialists
    specialists --> sdk
    services --> engines
    services --> repos
    services --> sandbox
    services --> connectors
    orch --> learning
    repos --> models_tbl
    services -.-> schemas
    engines -.-> schemas
```

| Folder | Role | Rule |
|---|---|---|
| `api/` | HTTP routes under `/api` | Thin: validate, call a service, commit |
| `agents/` | Intent routing, the orchestrator, and every model call | All model calls go through `sdk.run_structured` (or a provider client for web search) |
| `services/` | One module per use case, called by routes and the orchestrator | Commits before long model calls so the database isn't held open |
| `engines/` | Crosstabs, significance, raking, Decipher XML, SPSS, Excel, PPTX, simulation | No model calls, so every number can be reproduced |
| `repositories/` | Database reads and writes | Artifact edits check `expected_version` |
| `schemas/` | Pydantic contracts shared by API, agents and engines | See DATA_CONTRACTS.md |
| `learning/` | Turns researcher corrections into reusable rules | Rules are shown on the Learned rules page |
| `connectors/` | MCP client, OAuth, the connector catalog, and an in-process Drive server | Writes become approval cards |
| `sandbox/` | Runs generated analysis scripts | Docker with `--network none`, or a clearly labelled subprocess fallback |

---

## 3. A chat request, end to end

Every chat message becomes a **task**. The route returns at once, and the orchestrator runs the task in the background, streaming stage messages to the browser.

```mermaid
sequenceDiagram
    autonumber
    actor R as Researcher
    participant UI as Frontend
    participant API as routes.py
    participant O as Orchestrator
    participant RT as Router and resolver
    participant S as Service
    participant E as Engines
    participant M as Model (OpenAI)
    participant DB as SQLite and files

    R->>UI: Types a request
    UI->>API: POST /conversations/{id}/messages
    API->>DB: Save message, create task (queued)
    API-->>UI: task_id
    UI->>API: GET /tasks/{id}/events (SSE)
    API->>O: asyncio.create_task(run)
    O->>RT: Pick the intent
    Note over RT: Regex shortcuts first (weighting, redo, saved tab spec).<br/>Otherwise the router model returns an intent contract.
    RT->>M: Route and resolve plain-language variables
    alt A required choice is missing
        O-->>UI: clarification_needed, with the question
    else Ready
        O->>S: Dispatch the intent
        S->>M: Plan, draft or map (structured output)
        S->>E: Compute (tables, tests, weights, XML, deck)
        E-->>S: Results
        S->>DB: New artifact revision, files, dataset version
        S-->>O: Summary and validation
        O->>DB: Record the outcome for learning
        O->>S: Refresh the report plan if the study changed
        O-->>UI: completed, with a plain-words reply
    end
    UI->>API: Load the new artifact into its editor
```

**Task statuses:**

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    running --> clarification_needed: a choice is missing
    clarification_needed --> queued: the researcher answers
    running --> validating
    validating --> completed
    validating --> completed_with_warnings
    running --> failed
    validating --> failed
    queued --> cancelled
    running --> cancelled: Stop
    completed --> [*]
    completed_with_warnings --> [*]
    failed --> [*]
    cancelled --> [*]
```

A finished task can be redone as a different intent ("Run tables", "Run as analysis"); the redo creates a new task from the original request.

---

## 4. Intents and what serves them

The router returns one of these intents. Each maps to one service and produces one artifact type.

```mermaid
flowchart LR
    subgraph design["Design"]
        i1["create_questionnaire<br/>revise_questionnaire"] --> a1["questionnaire"]
        i2["program_decipher"] --> a2["decipher_survey"]
    end
    subgraph fieldwork["Fieldwork"]
        i3["buy_sample"] --> a3["sample_purchase"]
        i4["generate_synthetic"] --> a4["synthetic_data + dataset"]
        i5["clean_data<br/>apply_cleaning"] --> a5["cleaning + dataset"]
        i6["build_weight"] --> a6["weighting + dataset"]
    end
    subgraph analysis["Analysis"]
        i7["run_crosstab"] --> a7["crosstab"]
        i8["build_tabspec<br/>run_saved_tabspec"] --> a8["tabspec, crosstab tab book"]
        i9["run_analysis<br/>run_sandbox_task"] --> a9["analysis, chart"]
        i10["propose_codeframe<br/>import_codeframe"] --> a10["codeframe"]
        i11["code_open_ends<br/>autocode_open_ends"] --> a11["coding"]
    end
    subgraph reporting["Reporting and delivery"]
        i12["report_plan"] --> a12["report_plan"]
        i13["run_report"] --> a13["report (PPTX)"]
        i14["use_connector"] --> a14["approval card"]
    end
    i15["general_task"] --> a15["note"]
```

---

## 5. The study lifecycle

How the artifacts feed each other over a study. Solid arrows are data flow; dotted arrows are the report plan quietly updating as the study changes.

```mermaid
flowchart TB
    brief["Brief or client Word file"] --> q["Questionnaire<br/>drafted or imported as written"]
    q --> logic["Programming logic<br/>planned, edited, learned"]
    logic --> xml["Decipher XML and quota.xls<br/>reviewed, repaired"]
    designs["MaxDiff and conjoint designs<br/>generated or uploaded"] --> xml
    xml -- "Upload to Decipher (approval)" --> dsurvey["Decipher survey"]
    q --> quote["Prolific quote"]
    quote -- "Confirm (approval)" --> sample["Real fieldwork"]
    xml --> synth["Synthetic respondents<br/>personas, planned quotas, simulated in code"]
    dsurvey --> live["Live quality<br/>bot and fraud verdicts"]
    dsurvey -- "pull (read only)" --> field["Fieldwork<br/>quotas, incidence, length, drop-off"]
    field --> data
    sample --> data
    synth --> data["Dataset<br/>Parquet snapshot, versioned"]
    data --> clean["Cleaning<br/>keep, review, remove"]
    clean --> data
    data --> weight["Weighting<br/>census targets, rim weight"]
    weight --> data
    data --> tabs["Crosstabs and tab book<br/>significance letters"]
    data --> stats["Advanced analysis<br/>driver, segmentation, tests"]
    data --> oe["Open ends<br/>codeframe and coding"]
    tabs & stats & oe --> plan["Report plan"]
    q -.-> plan
    data -.-> plan
    plan --> deck["Client deck (PPTX)<br/>native charts, validated text"]
    deck -- "Save or post (approval)" --> team["Drive, Slack, SharePoint"]
```

### Study tools and the logic test

The **Study tools** workspace tab holds three tools. The Decipher viewer has a fourth, the **Logic test** tab.

- **Shared text** (`engines/decipher_res.py`): at the end of the build, an error message used by two or more validates and an answer label used by three or more rows, columns or choices is written once as `<res label="err_..."|"txt_...">` after the sample sources, and each use becomes `error(res.LABEL)` or `${res.LABEL}`. Labels come from the text, so rebuilds keep them. Checked live on selfserve/563/261233: Decipher accepts both forms and shows the text. Everything in Quant OS that reads wording resolves resources first (`resolve_resources`: request checks, preview, synthetic data, logic test, XML comparison, field monitor, program review). `Questionnaire.use_resources` (default on, a programmer setting kept by saves that leave it out) turns it off.
- **Languages** (`engines/decipher_languages.py`, `services/survey_languages.py`, `api/routes_languages.py`): `Questionnaire.languages` (Decipher names) and `translations` (language, then Decipher resource id, to text, the original it was made from, and human or machine) are programmer settings kept by saves that leave them out. The build sets `otherLanguages` (and the documented right-to-left style for RTL languages) and `compile_decipher` writes one `LANGUAGE.xml` per language (`DecipherProgram.language_files`, `<t id="Q1,title" o="original">text</t>`) from translations whose original matches the built text; the rest are counted in a warning. Both upload paths send the files before survey.xml; Decipher applies them at once. Resource ids follow Decipher's Language Manager (`general,name`, `samplesources,0,exit:COND,cdata`, `RES,cdata`, `Q,title`, `Q,comment`, `Q,ROW,cdata`, `HTML,cdata`, `LOOP,ROW,VAR,cdata`; a row that is only `${res.X}` has none). Routes under `/projects/{id}/decipher/languages`: GET state, PUT languages or `use_resources` (save and rebuild), `{lang}/sheet` GET (xlate-layout XLSX) and POST (import, placeholder check), `{lang}/draft` (AI, missing and outdated only), `{lang}/from-translation` (the project's questionnaire translation, matched by text), `{lang}/live` (desktop, phone and an English phone pass through the live respondent runner's `watch` hook, with the translated exit messages for reading the ending).
- **Question styles** (`engines/decipher_styles.py`): `ProgrammingSpec.style` maps to Decipher dynamic questions in versions that work at `compat="153"` (`STYLE_VERSIONS`: atm1d.11, atmtable.6, cardsort.8, sliderpoints.3, slidernumber.6, starrating.5, ranksort.7; raise them with compat). `style_problem` says when a style does not fit; `spec_issues` reports it as `(style)` so `settle` drops it into the to-dos, and `apply_style` (called by every question builder) warns and builds the plain layout. `uses_select` builds a single choice with a slider or stars as a `<select>` like a drop-down (`punch_maps` then gives choice labels). Style settings are written with registered namespaces (`STYLE_NAMESPACES`) because Decipher reads the literal prefix. `settle` also adds a card-sort suggestion to grids wider than 7 columns or longer than 10 rows. The data layout does not change, so the logic test and the live runner need nothing per style.
- **Reporting setup** (`engines/decipher_virtual.py`, `services/reporting_setup.py`, `api/routes_reporting.py`): after requests are applied, `apply_virtuals` moves the exec of each `virtual` derived variable into a `<virtual>` element of its question (dropping `where`), unless another element mentions its label or it is link-read, assigned or screens out (a build warning says which). `is_virtual` makes request checks, the preview, comparison and similarity treat it as never shown; `walk(..., virtuals=True)` runs its code after the interview, and `virtual_issues` (logic test) does so for 25 random respondents (`random_answers` from the XML). `_report_labels` writes `Question.report_label` as `alt` (Decipher's datamap title) and adds `datamap_issues` (SPSS label lengths) as warnings. `virtual_suggestions` turns tabspec banners over a survey question's codes into virtual derived variables (several values when columns share codes).
- **Live-edit safety** (`engines/live_edit_check.py`, `services/live_edit.py`): before an upload to a survey that already has a Decipher path, `_live_gate` (in `services/decipher_program.py`) reads the deployed survey.xml and respondent counts (`live_status`); the survey is live when its `state` is live or closed. The build keeps the live state (`keep_state`, since the compiler writes testing), and `check_live_edit` sorts the differences: block (question, answer or loop iteration removed, renamed question, type change, a stored value moved, an answer code that now means something else, a quota sheet dropped), warn (wording, conditions, new questions, answers placed among earlier ones, a virtual removed) and safe (answers at the end, new hidden or virtual questions, CSS). `upload ?live_edit=check|repair|override`: check refuses blocked changes with 409 `live_edit_blocked`; repair keeps removed questions and answers switched off (`cond="0"`), restores old labels (references follow) and stored values, then re-checks; override uploads as built. A code with a new meaning cannot be repaired. The record (mode, respondents, repairs, overridden, change log) is stored as `live_edit` on the survey artifact. `GET /decipher/live-check` previews the report for the upload box (`LiveEditReport.tsx`).
- **Decipher modules** (`engines/decipher_modules.py`, `services/survey_modules.py`, routes in `api/routes_reporting.py`): `ProgrammingSpec.autosuggest` turns a single or multiple choice list into `<text uses="autosuggest.4" autosuggest:filename="LABEL_list.dat" autosuggest:uniqueKey="uniqueKey" autosuggest:answerKey="answerKey">` with cols c1 (key) and c2 (answer); a multiple choice gets one row per allowed answer and a validate. `apply_autosuggest` runs after virtuals and before resources; it keeps the list (with a warning) when anything else in the survey mentions the question, because the data becomes text (`LABELc1` code, `LABELc2` typed text). `long_list_hints` suggests it for lists over 100 answers. `Questionnaire.lookups` (a programmer field) holds `LookupTable`s (key → value code); `with_lookups` adds each as a derived variable after its text question, and `emit_derived` writes an init exec `lookup_X = File("lookup_x.dat", "key")` plus an exec that sets the hidden question from the row index. Both files go to `DecipherProgram.data_files` and are uploaded to the survey root before survey.xml. The offline walker reads the same files (`Survey(xml, files)`, `File()` in the interpreter), so quotas on the looked-up value are simulated; the live runner types into the autosuggest combobox (`downshift-N-input`, suggestions `downshift-N-item-K` drawn outside the question) and waits for the key to fill. Verified live at compat 153: autosuggest.4 accepted; picking from the list stored the key and text; ZIP 94105 and 10001 set the region in the data download.
- **Modules in the logic test and the data** (`engines/logic_qa.py`, `services/autosuggest_data.py`, `services/field_monitor.py`): `run_logic_qa` adds the lookups as derived variables, draws a typed answer to a lookup question from its table (one in ten not in it), keeps that text, and `derived_value` looks it up, so quotas on a looked-up value are checked like any other; it passes the survey's data files on to the virtual-question check. Decipher's SPSS download leaves text questions out (checked live), so a field pull that imports data adds each autosuggest question back from the JSON rows, matched by `uuid`: `Q` with the list's codes (or `Qr1`… 1/0 per answer for a multiple choice), the Other (specify) code for text not in the list, the list's code for an answer typed in full without being picked, and `Q_TEXT` with what was typed. `LookupTable` keys are normalised on validation (no spaces, upper case, first `digits` characters).
- **Live respondents** (`services/live_respondent.py`, `POST /projects/{id}/decipher/live-respondents`, Playwright with headless Chromium): respondents take the uploaded test survey from its first page, so loops, code the offline walker cannot run, and pages a direct link cannot reach are checked too.
  - Each page's `div.question` elements are matched to the uploaded XML (a loop page's label, such as `L1_2`, to its `L1_[loopvar: ...]` question) and answered by setting inputs from page script. Decipher names inputs `ans{N}.{col}.{row}` by the 0-based position of the XML's `<row>` and `<col>`; a radio question's value is the row position, a radio grid's the column position; an Other box is an `oe...` input whose `data-cell` is `LABEL_rowlabel`; errors are in `.question-error-text` (all checked live on selfserve/563/261233).
  - A question with no script gets a valid answer: never a row a `term` condition names or an exclusive or terminating row, numbers inside `verify="range(...)"`, an allocation's whole `amount` on one row, and text in the format its validate wants (ZIP, email, date, digits).
  - The end page says "Survey Completed - Thank You" for both a complete and a screen-out; only the exit message differs (a complete adds "Your efforts are greatly appreciated!"), so `ending_of` reads `.exit-message-text`. Over-quota pages are read by their wording.
  - **Random respondents** (1 to 20, from the Logic test tab) answer at random, and each one's answers are replayed through the offline walker (`request_check.walk`); any difference in the questions asked (loop pages included, except passes of a random-order loop) or in how the survey ended is reported, with a screenshot of the last page. Runs from the test link are Decipher test records.
  - A page the runner does not understand (a question not in the XML, an input not on the page, a page cap of 200) is reported as a problem, never guessed.
- **Stored values in live runs** (`live_respondent.run_live_checks`): a respondent whose check expects a hidden value gets `qos_run=<tag>` on its link; Decipher keeps the whole link in the record's `url`, so the record is found through the data API afterwards (`data_reader`, up to 30 s) and the value checked there.
- **Dates** (`engines/decipher_dates.py`): Decipher (compat 153) has no date picker or date verifier, so a date is a text box with a validate for a real date in `date_format` and inside `date_min`/`date_max` (fixed, or relative to today through `datetime.date.today()`); conditions on a date compare YYYYMMDD numbers, in the survey, the walker and the logic test.
- **Generated tests** (`engines/plan_tests.py`, `services/plan_testing.py`, `POST /projects/{id}/decipher/plan-tests` and `.../plan-tests/live`): scripted respondents written from the plan, not by a model (one per value of an assigned variable whose values hang on one question, one per screen-out answer of a question asked of all, one per lookup value that screens out), run through `request_check`; and a coverage run of random respondents kept inside each question's rules, with devices rotated and least-fill cells drawn at random, that reports where respondents got stuck and assigned values no one got. The live run takes the same checks through the uploaded test survey; test completes count toward least-fill quotas, so the report says to reset data before launch.
- **Lists from the notes** (`engines/decipher_lists.py`): `with_lists` runs at build and logic-test time and fills in what the questionnaire keeps in a table or a note instead of the question: one list per loop item (a `1=Category` table, or "Q9 (PARCHMENT)"), "assign up to N" with a first choice, brands as columns on least fill, ✓ tables (boxes that are not offered), half the sample reversed, and wording that follows an earlier answer. It never replaces a list the file gives or a person typed, and the stored questionnaire is not changed. Quota tables with no limit only count, so their `<quota>` is called just for the people who fit a cell. The build fails on three things that stop a live Decipher survey: a row condition reading a row its source lacks, braces inside `${...}`, and values that are not numbers.
- **Layouts** (`engines/decipher_layouts.py`): a write-in per item (`boxes`, `box_label`, `row_condition`) is one text question, a grid of Brand 1–N boxes filled in order; a noanswer code becomes an "I don't know" tick per item that fills and locks the box, coded into a hidden `_DK` checkbox. A grid of statement pairs with `bipolar` is a `sliderpoints.3` slider with the statements at each end, sides swapped at random by a hidden `_SIDE` checkbox and a page script when `random_sides`, and a hidden `_A` number stores the score oriented to the first statement. Media placed `loop_item` goes into a `media` loopvar and shows on every question in the loop; the package media matcher places zip files on loop items by their names. Rows kept together on a shuffled question are shuffled as whole groups by `shuffle_groups` before the question, with each group's anchored Other last in its group. All of this was checked live on test survey 261207.
- **Package outputs** (`engines/package_report.py`, `POST /projects/{id}/package/outputs`): a client summary PDF (fpdf2, DejaVu fonts) and an internal accuracy report in Markdown, both built from the plan, the quota-file mapping and the generated tests.
- **Logic test** (`engines/logic_qa.py`, `POST /projects/{id}/decipher/qa`):
  - Simulated respondents (400 by default) take the stored survey XML the way Decipher would: its `cond` attributes, gotos and `term` elements decide the path.
  - The same answers are then read against the questionnaire's own logic: bases, option and rule terminates (immediate, or held to the end of the screener), and derived groups marked TERMINATE. That logic is evaluated independently of the XML compiler.
  - Random answers rarely pass several screeners in a row, so 85% of respondents re-draw an answer that would screen them out (trying everyday values for a number with no range); the rest keep it, so screen-outs are tested too.
  - "Written base with no programmed logic" ignores bases that only mean "passed the screener" ("all eligible respondents", "respondents passing S1").
  - The first disagreement for each respondent is reported with the answers that caused it. Kinds: the XML skips or shows a question wrongly, a terminate is missing, or an extra terminate fires.
  - Derived variables are worked out from their definitions and given to both sides; the XML's exec code is not run. Select-all grids are not simulated cell by cell, so logic that uses them is listed as not checked.
  - Respondents who complete but fit no cell of a quota table are reported as "Fits no quota cell": Decipher would screen them out at the quota check.
  - Nothing is sent to Decipher.

### MaxDiff and conjoint

- **Questions**: `maxdiff` (items are the options) and `conjoint` (attributes and levels in `programming.choice`) question types. The importer and planner recognise them and fill `ChoiceSetup` (items or concepts per task, tasks, versions, column labels, attributes, None option).
- **Designs** (`engines/choice_design.py`, `services/choice_designs.py`, `/projects/{id}/choice-designs`): one `choice_design` artifact per exercise, generated or uploaded, with an Excel copy. MaxDiff generation keeps every item equally often within a version and spreads pairs and screen positions; conjoint generation balances each attribute's levels within a version, repeats a level in a task only when the attribute has fewer levels than concepts, and never shows identical concepts. Uploads are .xlsx in the layout of the example files (`docs/examples/maxdiff-design-example.xlsx`, `docs/examples/cbc-design-example.xlsx`, also `GET /choice-designs/example/{maxdiff|conjoint}`): a `Design` sheet (Version, Task, Item 1..k; or Version, Task, Concept, one column per attribute holding level numbers) and an `Items` or `Attributes` sheet. Uploads are checked (codes, levels, numbering, equal tasks per version, a task or concept given twice, values outside the header's columns, a MaxDiff task showing every item, and an `Items` or `Attributes` sheet whose text contradicts the question) with row-level messages. Generating or uploading rebuilds the XML; nothing is uploaded to Decipher.
- **Programming** (`engines/decipher_choice.py`): the design goes into an `<exec when="init">`, a hidden `v<label>` question gives each respondent a random version (then a page break), and a `<loop>` asks one task per pass: MaxDiff as a Most/Least grid (`adim="cols"`, `unique="1"`) whose rows show only when the version puts them in that task, in the design's order (an exec sets `rows.order` after `shuffle="rows"`, as `first_row` does), with the item codes as row values when they are not 1..n; conjoint as a single choice between concepts written from the design by an init function, plus None (value 99) when the question offers it. A design that no longer fits its question (items, attributes or levels changed) is a warning, and the exercise is partial. Media go on the question each task asks: beside a MaxDiff item, or under the wording (conjoint levels are text only). Checked on a live Decipher test survey. An exercise without a design is a programmer to-do. Analysis of MaxDiff and conjoint data is still out of scope.
- **Checks** (`engines/choice_xml.py` reads an exercise back out of the XML with `ast.literal_eval` and patterns, never executing it): the logic test (`engines/logic_qa_choice.py`, designs from `services/choice_designs.designs_for`) compares every version and task with the stored design and reports `design_differs` (regenerated or uploaded after programming), `design_question`, `versions` (not all reachable at random, or not stored 1..V), `tasks`, MaxDiff `task_items` (other items or order), `best_worst`, `stored_codes` (positions stored, not codes), conjoint `concepts`, `levels` and `none_option`, and `exercise_missing`; the simulated walk draws a version and answers each task from that version's items, so exercise bases are compared like any question. Synthetic data (`synthetic_survey.task_view`, `synthetic_draw._maxdiff`) stores `v<label>`, `<label>_<t>best`/`worst` as item codes with item-text value labels, and the concept number or 99; `check_file` adds `best_differs_from_worst`. The studio preview shows one screen per task for design version 1, with a note that respondents get a random version, and hides the version question.

### Quotas

- **Planning** (`services/quota_plan.py`): while the questions are planned, one model call reads the sample notes and any note about quotas or sample size, with the catalog of questions and codes, and returns a `QuotaPlan` on the questionnaire: the overall total, markers (a group and the condition on answers or derived variables that puts a respondent in it) and tables (cells of one or more nested markers, each with a count, a percentage or no limit). The plan is checked against the planned questionnaire and corrected once; a table that still fails is left out and listed as a quota to-do, as is anything the plan cannot express (least-fill assignment, URL variables, minimums with no cap). Chat revisions and panel saves keep the plan; the drafting schema leaves it out.
- **Programming** (`engines/decipher_quota.py`): the plan becomes Decipher's `quota.xls` (Excel 97, written with xlwt): a `defines` sheet of markers and conditions, and quota sheets in Decipher's table layout (`# = Gender`, `# 400 = Gender` for percentages, `#` columns for nested cells, `inf` for no limit). The overall total is a `qual` plus marker in the last sheet checked. Each table is called with `<quota label sheet>` right after the last answer it uses, and never before the end of the screener when screen-outs wait until then, so nobody screened out is counted. Warnings cover answers no cell covers (those respondents would be screened out) and limits that add up to less than the total.
- **Client quota file** (`engines/quota_file.py`, `services/project_package.py`, `/projects/{id}/package`): an uploaded Decipher quota workbook (.xls through xlrd, .xlsx through openpyxl, or .csv) is read into defines and tables, its marker conditions are matched to the questionnaire by code and wording, and the matched tables replace quota planning. Least-fill tables over hidden variables create or switch those variables (`engines/quota_patterns.py`); what cannot be matched is listed to confirm. A sample-source table becomes a hidden variable read from Decipher's `list` value, with a sample source for each list value; the list values are listed to confirm. A ZIP code table in the package (`package_files.zip_table`) becomes the ZIP lookup: each column fills the variable it names (a planned "state from ZIP" placeholder, or the quota file's REGION with its define labels). Least fill with `pick` writes `#cells:N` on its own `Assign_` sheet, reads markers from `p.markers` after a `<suspend/>`, and a rotation ordered by an assigned variable is written as gotos to block labels.
- **Upload**: `quota.xls` is uploaded before `survey.xml` (which reads it), in the same approved upload, and kept as a download next to the XML. The Decipher viewer shows the quota sheets and who counts in each group.
- **Editing limits** (`services/quota_edit.py`, `/projects/{id}/decipher/quotas`): **Edit limits** in the viewer changes the total and each cell's count or percentage (percentage tables must add to 100). **Save limits** stores a new questionnaire version and rebuilds the XML and quota.xls without uploading. For a survey already in Decipher, **Apply limits in Decipher** sets the saved limits through Decipher's quota editor (`PUT surveys/{path}/quota/edit` with `{"limits": {...}}`), which works on live surveys too: counts by marker path (`/Screener/Male/Young`), percentage cells as percentages with their table total (`Screener/0`).
- **Synthetic data** (`engines/quota_targets.py`): when the questionnaire has a quota plan, the synthetic generator uses it instead of the model's reading of the sample notes. Each table dimension that reads one question becomes that question's cells (codes, or a number range), percentages and counts become shares, open cells share what the total leaves, and the plan's total is the sample size when the request and quote give none. Nested tables are matched on each question's totals, not cell by cell; tables on derived variables are left out with a note.
- **Tracking** (`services/tracking.py`, `/projects/{id}/tracking…`):
  - A wave is a project. `study_context.tracking` links it into a series (`series`, `wave`, `label`, `previous_project_id`).
  - **Next wave** copies the questionnaire (with its planned logic), tab spec, weighting setup and report plan. It does not copy data, XML or outputs.
  - **Wave changes** compares the two questionnaires question by question and marks what breaks trend comparability: type, wording below 85% similar, added, removed or reworded answers, grid rows, and the base.
  - **Trend tables** read every wave's active dataset and test each wave against the one before it at 95%: an unpooled z-test for percentages and a Welch t-test for means. They use the effective base when a wave has a project weight.
- **Languages** (`services/translation.py`, `/projects/{id}/translations…`):
  - One `translation` artifact per language holds keyed segments of what respondents see: the title, wording, instructions, answers and grid rows. Programmer notes stay in the source language.
  - The model translates missing segments, and segments whose source text changed; brand names, codes, placeholders and HTML are kept as written. A reviewer can edit any segment.
  - Sign-off needs every segment translated against the current questionnaire. A later questionnaire change moves the language to "needs review".
  - Each language exports to Word or PDF, or builds as its own survey XML, which is not uploaded. One Decipher survey holding several languages is not generated.
- **Segments** (`engines/segmentation.py`, `services/segmentation_run.py`, `/projects/{id}/segmentation…`):
  - K-means runs on standardized variables for each segment count in a range. Each solution is scored on silhouette, Calinski-Harabasz, stability, and smallest segment share. Stability is the adjusted Rand agreement with a solution fitted on a different 80% of the sample and a different seed.
  - The recommended solution is the best-separated one with segments of at least 5% and stability of at least 0.6.
  - Profiles show each segment's three most distinctive variables. Segment names start from those variables and are editable.
  - The typing tool is a multinomial logistic regression on the fewest variables whose holdout accuracy is within five points of using all of them. It downloads as an Excel scorer built from formulas.
  - **In the survey** (`engines/typing_tool.py`, `services/survey_modules.py`, `POST /projects/{id}/decipher/typing-tools/from-segmentation` and `.../from-weights`, `DELETE .../typing-tools/{name}`): `Questionnaire.typing_tools` holds `TypingTool`s; `with_typing_tools` adds each as a derived variable after the last question it reads, and `emit_derived` writes one exec that lists the input numbers (chained `x if Q.r1.c1 else …` tests on the ticked box, `(1 if Q7.r2 else 0)` for a tick, `.val` for a number), scores each segment in a fixed order and sets `SEG.val` to the index of the highest. `score` repeats those sums in the same order for the walker, the logic test (`derived_value`) and `classify`. `from_segmentation` takes the chosen solution's coefficients and names; `from_weights` reads a client sheet in either orientation; `match_inputs` matches Q5r1, Q5_1, Q7_r3 to questions and rows. `typing_checks` finds answers that land in each segment (coordinate search over each input's codes) for the generated tests and the build's unreachable-segment warning; their scripted answers fill rows the tool does not read, because a live grid needs every row.
  - **Add segments to the data** saves `SEG_<k>` with value labels as a new dataset version.

### Project tab: proposal, client sign-off, data delivery

- **Proposal** (`engines/proposal.py`, `services/proposal_run.py`, `/projects/{id}/proposal…`):
  - Inputs are pre-filled from the project: objectives and audience from the brief, question count and interview length from the questionnaire, completes and cost per complete from the Prolific quote, and markets from the questionnaire's languages.
  - A rate card turns them into tasks and hours (scaled by questions, markets, open ends and waves). Fieldwork days scale with completes and incidence. The timeline is in business days and includes the client review steps.
  - The price adds the team, sample, translation per word and contingency.
  - The proposal exports to Word. **Client accepted** locks it and writes `study_context.plan` (sample, interview length, incidence, markets, total, milestones), plus the objectives, audience and market.
- **Client sign-off** (`services/signoff.py`, `/projects/{id}/signoff…`):
  - There are four stages, each tied to an output: questionnaire, test link (the Decipher survey), tab spec and report.
  - A request, each comment (optionally about a question or slide) and the decision all record the version they apply to. States: not built, not requested, pending, changed while waiting, signed off, signed off on an older version, changes requested.
  - Deciding on a request whose version has since changed is refused (409).
  - The history is one versioned `signoff` artifact.
- **Data delivery** (`engines/pii.py`, `services/data_delivery.py`, `/projects/{id}/deliveries…`):
  - The scan finds direct identifiers (email, names, phone, address, IP, coordinates, date of birth, government ids) and linkage ids (panel and respondent ids, user agents, sessions) by variable name, or by label for text variables. It also finds emails, phone numbers, IP and web addresses inside text answers.
  - A delivery always drops direct identifiers. It drops linkage ids unless kept on purpose, and redacts text answers. It writes SPSS (with labels) or CSV, and appends to a versioned `data_delivery` log: recipient, purpose, dataset version, what was removed, and the SHA-256.
  - Connectors refuse to send respondent-level files (data files, cleaning and coding outputs) that didn't come from a delivery, and record each send of a delivered file on its log entry.

---

## 6. Data model

SQLite (WAL mode) holds the records; files hold the content. Respondent data is stored as Parquet snapshots, and each change (cleaning, weighting, synthetic data) writes a new dataset version and makes it active.

`projects.active_dataset_id` names the dataset that crosstabs, tab books, analysis and reports use. `services/datasets.py` lists a project's datasets with their source, worked out from the stored file name: `synthetic-data.sav` is **Synthetic**, `decipher-…` is a **Decipher pull**, anything else is **Uploaded**. The dataset menu under the project name calls `GET /projects/{id}/datasets` and `PUT /projects/{id}/datasets/active`; a dataset from another project is refused. A Decipher pull becomes active only when there is none yet or the active one is an earlier pull. The report plan stores the `dataset_id` it was fitted to, so the editor can warn when the active dataset has changed, and `report_run` labels a deck from synthetic data on its title slide, approach slide and every chart's base note.

```mermaid
erDiagram
    projects ||--o{ conversations : has
    conversations ||--o{ messages : has
    projects ||--o{ tasks : runs
    tasks ||--o{ task_events : streams
    projects ||--o{ artifacts : owns
    artifacts ||--o{ artifact_revisions : "versioned by"
    projects ||--o{ files : stores
    projects ||--o{ datasets : "has versions of"
    files ||--o| datasets : "parsed into"
    projects ||--o{ jobs : "sandbox and long jobs"
    projects ||--o{ learning_events : records
    projects ||--o{ connector_actions : "proposes"
    connector_accounts ||--o{ connector_actions : "carried out by"

    projects {
        string id
        string name
        string active_dataset_id
        string default_weight_variable
    }
    artifacts {
        string id
        string type
        string name
    }
    artifact_revisions {
        int version
        int parent_version
        string content_schema
        json content
        string created_by
    }
    datasets {
        string id
        int version
        string parquet_relpath
        json variables
        json weight_candidates
    }
    tasks {
        string status
        json contract
        json validation
    }
    programming_lessons {
        string stage
        string rule
        string status
        int support
    }
```

**Artifact types:** `questionnaire`, `decipher_survey`, `sample_purchase`, `synthetic_data`, `cleaning`, `weighting`, `tabspec`, `crosstab`, `analysis`, `chart`, `codeframe`, `coding`, `report_plan`, `report`, `spec_review`, `translation`, `segmentation`, `proposal`, `signoff`, `data_delivery`, `choice_design` (one per MaxDiff or conjoint question), `note`.

**Deleting a project** (`DELETE /projects/{id}?confirm=true`) removes its files and every row that points at it: conversations, tasks, artifacts and revisions, datasets, jobs, connector actions, learning events, revision provenance, and stored model calls (which hold prompt text).

**State kept as files:** the Fieldwork monitor (settings, latest snapshot, first-completes check, pull history) is `field/monitor.json` in the project's storage, with the latest pulled rows beside it. A pull's SPSS file is stored like an upload and registered as a dataset.

**Concurrent edits:** chat and the editors both write through the revision API with `expected_version`. A mismatch returns HTTP 409, and the editor reloads the newer version.

---

## 7. Models and providers

Each agent role reads its model id from the environment. To keep costs down, roles default to Claude Sonnet 5.5 (`claude-sonnet-5-5`), and open-end coding and synthetic respondents to Claude Haiku 5.5 (`claude-haiku-5-5`), served by the Anthropic Messages API. `gpt-6.1-sol` is not used. A role set to an OpenAI id is served by the OpenAI Agents SDK; the cross-provider backup is `gpt-5.4-mini`.

```mermaid
flowchart LR
    call["run_structured(role, prompt, output_type)"] --> cache{"Same call<br/>already answered?"}
    cache -- yes --> saved["Saved answer<br/>retried imports and plans resume"]
    cache -- no --> pick["model_for(role)<br/>MODEL_* in backend/.env"]
    pick --> prov{"Provider"}
    prov -- "gpt-* (default)" --> oa["OpenAI Agents SDK<br/>structured output"]
    prov -- "claude-*" --> an["Anthropic Messages API<br/>JSON schema, validated in code"]
    oa -- "credit, rate limit, outage" --> backup["Retry once on the other provider<br/>reply says so"]
    an -- "credit, rate limit, outage" --> backup
    oa --> out["Pydantic result"]
    an --> out
    backup --> out
```

| Role | Used for | Session memory |
|---|---|---|
| `orchestrator` | Routing a request to an intent | Conversation session |
| `questionnaire` | Drafting, importing and planning logic | Conversation session |
| `validator` | Program review and checks | Conversation session |
| `tabspec`, `analysis` | Tab specs, analysis plans and scripts | Conversation session |
| `coding` | Codeframe proposals, open-end coding, cleaning open ends | **None**: each batch carries the codeframe (ids, labels, definitions) and its own rows |
| `synthetic` | Personas, quotas and answer profiles | **None**: each slice stands alone |
| `research` | Census targets: OpenAI web search, one search per variable in parallel, then mapping to answer codes | None |
| `general` | Everything else | Conversation session |
| AutoCoder | Ad Hoc AutoCoder (`MODEL_AUTOCODER`, `gpt-5.4-mini`) | Its own |

Conversation sessions (OpenAI models) are bounded by `agents/session_memory.BoundedSession`: each call replays the latest 12 user turns, fewer when they exceed 60,000 characters, and always starts at a user turn. Earlier requests are sent as one short summary (up to 4,000 characters, newest kept). A session with more than 200 stored items folds its oldest turns into a stored summary (`agent_session_summaries` in `sessions.db`), so neither the cost of a turn nor the file grows with the length of the conversation. Cached calls draw learned rules repeatably for the same prompt, so a retried import or translation gets the same instructions and hits the cache.

---

## 8. Integrations

### Word questionnaires

`engines/docx_questionnaire.py` renders the Word file as text (tables as `| cell |` rows, red text marked) and finds the question ids: written ids (S1, Q3a, CAT11_US), "QID" or "Q Name" table rows, an id alone in a one-cell row, or plain 1., 2., 3. numbering, which is rewritten as Q1, Q2 (a restart at 1 under a short heading takes its initial, so "Classification" gives C1). `services/questionnaire_import.py` splits the text at those ids, has the model copy each part (`SectionImport`), and checks every word against the file (`check_exact`). A part whose model answer fails schema validation is split in half at a question and read again. `schemas/expression.Comparison` reads a grid row written into a reference ("Q2.2", "Q2.r2") as question plus row.

### Decipher

```mermaid
sequenceDiagram
    actor R as Researcher
    participant Q as Quant OS
    participant D as Decipher
    R->>Q: Program this questionnaire in Decipher
    Q->>Q: Plan logic, build XML, review against the questionnaire, repair
    Q-->>R: XML, preview, logic panel, "Nothing has been sent yet"
    opt Media added on the Media tab
        R->>Q: Image, MP3 file, or video link for a question place
        Q->>Q: Rebuild XML: img tags, players in CDATA
    end
    R->>Q: Upload to Decipher (approval)
    Q->>D: Create a new test survey
    alt Decipher rejects the XML
        D-->>Q: Error
        Q->>Q: Repair from the error with fixed rules, then with AI edits (at most two)
        Q->>D: Upload again
    end
    opt Still rejected
        R->>Q: Fix with AI: note and files
        Q->>Q: AI edits from the errors, note and files
        Q->>D: Attached files, then survey.xml
    end
    D-->>Q: Survey path and links
    Note over Q,D: A live survey is never replaced. Uploaded XML always creates a new test survey.
```

Media (`engines/decipher_media.py`, `services/survey_media.py`) are placed after the survey is built. Images are `<img>` tags; video, audio and YouTube or Vimeo frames are HTML in CDATA, because Decipher refuses those tags inside a title but plays them from CDATA. Files go to the static folder before survey.xml, and a file Decipher refuses is reported without an AI fix, since editing the XML cannot change it. The repair re-serialises the XML, so `restore_players` puts players back into CDATA afterwards.

Some programming conventions are applied in code, not left to the planner:

- **House rules** (`services/special_options.py`) run after every planning pass:
  - On select-all questions, None, Don't know, Not sure and Prefer not to answer are exclusive and anchored.
  - Write-in answers ("specify", "self-describe", "____") get a text box.
  - Other (specify) is not exclusive unless the question's notes say it is.
- **Piped rows** (`row_condition`) are matched to the source question's rows by wording, ignoring case, punctuation and small differences. `rowCond="Q1[row]"` therefore lines up even when the two lists use different codes.
  - A piped row the source doesn't have is reported as a warning.
  - When the source is a select-all, the question also gets `Q1.any` as its base.
- **"Not" bases on a select-all** ("ask if Q5 ≠ 99") are written as `(Q5.any and not Q5.r99)`, so respondents who never saw Q5 are not included.
- **Anchored rows** keep `randomize="0"` both when rows shuffle and when they are sorted A–Z.
- **Copied lists:**
  - A question whose own answers are only None, Don't know or Other gets the source list first, followed by its own answers.
  - The source comes from the plan, or from a note such as "[Same list as X]", "[PIPE IN … from X]" or "[SHOW X LIST]".
  - When the source is a grid, its rows are copied, numbered by position.
- **Scale columns:** a Don't know or N/A point coded apart from the scale (97, 98, or 9 after a 5-point scale) is labelled by its code (`c97`), and only the scale points are numbered. A scale written high to low is labelled by code (`c5` has value 5), as in our programmers' recent surveys.
- **Horizontal scales** (`decipher_expr.horizontal_scale`): a single choice of 3–12 answers whose Word excerpt lays every answer across one table row is programmed as `<col>`s, and its terminates and conditions use the column labels.
- **Instructions in the wording** (`decipher_markup.split_instruction`): a trailing "(Please select one.)" or "Select all that apply." becomes the `<comment>` when the question has no instruction of its own.
- **ZIP codes** asked as a number become a `zip5` text box, so leading zeros survive.
- **Labels** (`decipher_expr.safe_label`): a leading underscore is dropped ("_HID_FLAG" is `HID_FLAG`); only a leading digit gets the `Q_` prefix. The importer renames such derived variables, and every reference to them, when it merges the file's parts.
- **Conditions on a later question** (`decipher_markup.later_refs`): a show-if that names a question asked after this one would never be true, so it is left off and the question gets a to-do to confirm its base.
- **Always-shown extras:** when a question copies another's list with `rowCond`, its own None / Not sure answers that the source lacks are added as `or row.label in [...]`, so they always show. Their codes follow the copied list when the file didn't give codes.
- **Column notes:** a "not shown to respondents" note that sits in a table header (a row with four or more cells) hides that column, not the question.
- **Grids with repeated codes** (either/or pairs coded 1, 2 each) get position-numbered columns and a warning, so the XML stays valid.
- **Derived variables:**
  - A variable computed after another derived variable is emitted right behind it.
  - A variable whose conditions fail the logic check keeps its codes; only the conditions become a to-do.
  - A **first** variable (`compute.kind = "first"`) takes the answer of the first source question answered, such as age from S1, T1 or B1.
  - A **count** variable (`compute.kind = "count"`) counts the answers chosen across its source questions, or the number rows above zero. A base such as "ask if 2 or more routes" then compares it with `>= 2`.
  - When a fix needs a variable the questionnaire only describes in words, the planner may define it during a fix round (`merge_derived`). A fix never replaces a variable that already has values.
  - A derived variable whose logic fails the check is planned again with the problems listed, before `settle()` sets it aside; earlier, its conditions were dropped and every base that used it failed with it.
  - **Number lists:** a comparison on one row of a numeric or allocation question ("print share of 51% or more" is `S9` row 1 `>= 51`) compares the typed number; the checker only asks that the row exists.
- **Markets from the survey link** (`DerivedVariable.link_variable`, `DerivedValue.link_values`, planned by `programming_spec._plan_links`):
  - When parts of the survey are per market ("[US ONLY]", "Ask Japan sample only") and no question asks the country, the planner defines one variable, `HV_COUNTRY`, read from the link (`?country=US`).
  - The compiler declares `<var name="country"/>` on the participant source and sets the hidden question with an exec inside it, case-insensitive, followed by a page break (Decipher refuses a reference to a hidden question on the same page).
  - Bases and option conditions then use it like any other group. The derived-variable planner never re-plans a link variable, so its link values stay.
  - A market tag on one option ("Target [US ONLY]") limits that option, not the question. The checker flags a question whose base is the same market as one of its option conditions, and `settle()` drops that base; the planner and the reviewer are told the same.
- **Other (specify) text** (`Pipe.option`, `ProgrammingSpec.open_optional`, `ProgrammingSpec.open_labels`):
  - A pipe can show the text typed into an option's specify box: `[OTHER BRAND]` from Q3 code 98 becomes `${Q3.r98.open}`. The planner's `Q3r98oe` is read as source Q3, option 98.
  - Codes in `open_optional` get `openOptional="1"`.
  - An option in `open_labels` is shown with the text typed at another question's specify box, or its own label when nothing was typed.
- **Assignment** (`DerivedVariable.assign`, `assign_when`): `least_fill` adds a quota sheet `Assign_<label>` with one `plus` marker and an `inf` cell per value, called with `<quota cond=...>` where the variable is computed; the hidden question, with its exec inside it and a page break after, reads `hasMarker(...)`. The sheets are merged into quota.xls (`decipher._with_assignments`). `random` sets `random.choice(<label>.rows).index`. Checked on a live Decipher test survey (quota counts by cell, stored values).
- **Wording by condition** (`ProgrammingSpec.text_variants`, `option_texts`): the title or row text becomes `${"other wording" if (cond) else "wording"}`; wording that pipes an answer keeps one version, with a warning. **First answers** (`first_options`): an exec inside the question moves the row to the top after the shuffle (`first_row`, in the init library beside `group_rows`).
- **Immediate derived terminates** (`DerivedValue.terminate_immediately`): the `<term>` follows the hidden question instead of waiting for the end of the screener; the logic test treats it the same way.
- **Fewer false to-dos:** written bases that only mean "passed the screener" ("all qualified respondents", "respondents passing S1") need no logic; "do not terminate" notes are not read as terminates; a terminate carried out by a derived group (an age band marked TERMINATE) counts; and planner to-dos that need no programming (Decipher defaults such as "answer every row", analysis-only notes, section markers) are dropped (`programming_spec.needs_work`).

More instructions the planner can now express, and the compiler builds:

- **Loops** (`programming.loop` on the first question of a repeated block):
  - Settings: `questions` (the other ids in the block); `items` (a fixed list) or `source` (loop over the answers chosen there); `placeholder` (such as "[INSERT CATEGORY]"); and `randomize`.
  - The compiler builds `<loop vars="item">` with a `<block>` of the questions, with the placeholder replaced by `[loopvar: item]`. It adds one `<looprow>` per item, each with `cond="Q3.r1"` when the items come from a source; None, Don't know and Other at the source are left out.
  - A `type: loop` header keeps its own label. Decipher stores each looped question once per item, so the warning names the per-item labels for later conditions.
- **Autopunch kinds** (`autofill.mode`):
  - `only_selected` copies the single answer chosen at `source`;
  - `zero_unselected` fills 0 in number rows not chosen at `source`;
  - `rank_one` ranks the only qualifying item first.

  Rows are matched by answer code.
- **Text checks:** `max_chars`; `text_format` of `zip5` (5 digits, leading zeros kept), `digits` (with `digits`) or `email`. These are skipped when the box is left empty, for example by a no-answer box. **Decimals:** `decimals` turns a number into Decipher's `<float>`.
- **Rank positions:** `rank_positions`, plus "RANK 1,2,3" or "rank 1-3" read from the notes.
- **Straight-lining flags:** `compute.kind = "straightline"` sets 1 when every row of a grid or number list got the same answer.
- The logic checker refuses a loop or autopunch that points at an unknown question, so the planner can fix it; anything still failing becomes a to-do.

The review loop (`services/program_review.py`) keeps fixing the XML until it carries out every instruction it can:

1. Round 1 reviews every question. Each round also adds problems found without the reviewer: logic `settle()` set aside as a to-do (an unknown variable, a code the list lacks) and questions that make the XML fail its check.
2. Only the questions with findings are planned again, and the XML is rebuilt.
3. Later rounds re-review only the questions that changed. Findings on questions that didn't change are carried forward without another review.
4. The loop stops when nothing is left, when no question changed, or after 5 rounds. A question that comes back unchanged twice is not retried.
5. Whatever is still open becomes a `PROGRAMMER TODO` in the XML and a warning.

The Decipher survey viewer has these tabs: **Overview** (upload, downloads of the XML and quota.xls, the quota sheets with **Edit limits**, and coverage), **To-dos**, **Requests**, **Logic test**, **Designs** (MaxDiff and conjoint designs), **Media** and **Compare XML**.

- **To-dos** (`services/programmer_todos.py`, `GET|POST /projects/{id}/decipher/todos[/mark|/fix]`):
  - The list is every `unresolved` line on a question or derived variable. Its id is a hash of the owner and the text.
  - **Mark done** moves a to-do to `done_todos`, so it leaves the XML comments. **Reopen** moves it back.
  - **Fix with AI** plans the chosen questions again with their to-dos as problems, then has the reviewer check those questions. Whatever is still found stays a to-do, and to-dos that weren't chosen are kept. The chosen to-dos are saved in `programming.requested` and shown to the reviewer as "requested by the person", so from then on they count as instructions rather than as going beyond the questionnaire.
  - **Plan again** (`POST /projects/{id}/decipher/replan`, `programmer_todos.replan_all`) runs the whole plan and review loop again on the current questionnaire. To-dos marked done stay done and the same text is not reopened (questions, derived variables and quotas); `requested` changes stay instructions.
  - Each action saves a new questionnaire version and rebuilds the XML without uploading. XML programmed elsewhere and uploaded here is never replaced.
- **Requests** (special cases asked of the programmer; `services/programming_requests.py`, `GET|POST /projects/{id}/decipher/requests`, `DELETE .../requests/{rid}`, `POST .../requests/{rid}/live`):
  - A request is the researcher's own words, from the Requests tab, from chat (`questionnaire_route.is_programming_request` sends a special case for an already programmed survey to `run_request` instead of rewriting the questionnaire), or from to-dos (**Build** / **Build as request**). It is kept on the questionnaire (`Questionnaire.requests`, `schemas/programming_request.py`) and carried over by saves that leave it out, like media.
  - **Checks first.** A tester (validator role) reads the request and the questionnaire, never the XML, and writes 2-6 scripted respondents (answers by question id and option code) with what must happen: asked or skipped, an error (with its words), a screen-out or a complete, a hidden value, piped wording, rows shown or hidden, and order rules held over every shuffle. A look-and-feel request also gets style checks (selector, computed property, expected value, desktop or phone). What only the researcher can give goes to `needs`, and the request waits.
  - **Planner fields, then custom code.** When the request is about questions, the planner plans them again with the request as an instruction (as Fix with AI) and the checks run. If they don't all pass, a builder (questionnaire role) writes `CustomCode`: `exec` (before, inside or after a question, or survey init), `validate`, `attrs` (an allow-list; never label, name or where), `pipe` (a placeholder in the wording becomes `${expr}`), `style` (survey CSS in `respview.client.css`) or `script` (JavaScript on one question, only when asked; flagged for review). Code is linted (`decipher_exec.lint`: no imports, file or network names, eval, dunders or f-strings, and unknown names are refused; CSS and JavaScript have their own refusals in `decipher_custom.code_problems`), written into the XML after a `CUSTOM (Rxxxx)` comment (`decipher_custom.apply_custom`, called at the end of `compile_decipher`), the XML check runs, and the checks run again. Failures go back to the builder, up to 3 rounds; a request that still fails keeps no code.
  - **Running checks** (`engines/request_check.py`): each scripted respondent walks the XML as Decipher would (conds, blocks, gotos, terms, init and inline execs, validates, Decipher's own atleast/atmost/exactly/range/amount/exclusive checks, row conds, `rowCond`, disabled rows, `shuffle="rows"` with anchored rows, `rows.order`, `${...}` wording), 12 random draws per check. Exec and validate code goes through `decipher_exec.Interpreter`, which walks the parsed code itself and never calls Python's exec or eval; a question object model gives `.val`, `.ival`, `.any`, `.count`, `.selected`, `.rN`, `.rN.cM`, `.open`, `.rows`, `.rows.order`, `row.disabled`, `p`, `random`, `re`, `datetime.date.today()`, `error()`, and Decipher's `gt`/`lt`/`ge`/`le` words. Loops are expanded into one copy of the body per looprow (`[loopvar: ...]` filled in, copies named `Q4_1`, `QuestionDef.loop_base` pointing to the looped question; random-order loops shuffle passes per respondent). `<noanswer>` boxes, row `value`s and link values (`list`, sample-source `<var>`s, `RequestCheck.link`) are modelled, and typed text is escaped as Decipher does before code reads it (`/` is `&#47;`). Code outside that model is reported as not simulated (status **Check on live survey**) rather than guessed.
  - **Every build:** the code is part of the questionnaire, so rebuilds, Plan again and Fix with AI keep it; the listing runs every request's checks again on the current build. **Remove** takes the request and its code out (planner changes made for it stay).
  - **Check live** also takes each check's scripted respondent through the uploaded survey (live respondents, below); a live pass settles a check the offline walk could not simulate, and a live failure fails the request (`live_checks`).
  - **Live look-and-feel check** (`services/live_style_check.py`, Playwright with headless Chromium): once the survey is uploaded with the request in it, each style check opens the first page or the question's page (`?start-at=LABEL` in test mode) at desktop or phone size, reads the computed style and keeps a screenshot in the project's files. Decipher skips a question opened directly when its base or rows depend on earlier answers; that check is reported as not reachable. Checked live on selfserve/563/261233: Decipher's theme CSS loads after `respview.client.css`, so rules need specific selectors (`body.survey-page`, `#question_LABEL`, `.question-text`, `.survey-buttons .button.continue`) or `!important`; `ss:questionClassNames` lands on the question's `div.question`.
- **Compare XML** (`services/xml_compare.py`, `POST /projects/{id}/decipher/compare`):
  - Lines up each question of the generated XML with a pasted or chosen reference XML, using the benchmark's `compare_questionnaire` checks. A reference may be a survey body without its `<survey>` element; `<insert source=…>` lists are expanded, and text held in a resource file (`${res.…}`) is not scored.
  - Shows both XMLs as written, side by side, with a line diff.
  - The reference is used for that one comparison and is never stored.

### Live quality (bot and fraud detection)

When **Add tracking** is on, programming injects `assets/live_quality_tracker.js` into the survey XML with a signed survey token. Respondents' browsers send behaviour events (keystrokes, mouse, focus, page timing, grid answers, open-end text) to the bot-detection API. Quant OS reads that API's verdicts, applies the project's quality rules, and shows the **Live quality** tab and dashboard. The tracker never blocks the survey; ending the survey on a clear bot signal is an opt-in rule.

When the Decipher export is uploaded, `services/quality_merge.py` joins each record's `QOS_SESSION` (falling back to `QOS_RESPONDENT`) to the Live quality rows and writes the verdict, scores and one 0/1 variable per flag as `LQ_*` columns in the same dataset. **Refresh flags** (`POST /projects/{id}/live-quality/merge`) re-applies the current rules as a new dataset version. An unreachable service never fails the upload.

### Fieldwork (Decipher data pull and field monitor)

The **Fieldwork** tab pulls a survey's data from Decipher on a schedule (off, 15 or 30 minutes, hourly, every 4 hours, daily) or on **Pull now**. Every call is a read; nothing in Decipher changes.

| Call | Used for |
|---|---|
| `GET surveys/{path}/data?format=json&cond=everything` | Every respondent, partials included, with `status`, `qtime`, `markers` and `date` |
| `GET surveys/{path}/quota` | Quota cells (markers) and stopped cells. A survey without quotas answers 400 "No quotas defined", read as none |
| `GET surveys/{path}/files/survey.xml` | Question order, for a survey programmed outside the project |
| `GET surveys/{path}/data?format=spss16&cond=qualified` | The completes as SPSS, loaded as a dataset when the count changes |

- `services/decipher_data.py` is the client; `engines/field_monitor.py` works everything out in code from the rows: counts by status (1 terminated, 2 overquota, 3 complete, 4 partial), incidence ((completes + overquotas) / screened), median interview length and quartiles, drop-off by question (Decipher's `_v2_last_<label>` marker on each partial, or the question after the last answered one), quota fill (Decipher cells counted from each complete's markers, plus cells the researcher defines on answers), and completes by day.
- Targets come from the latest proposal (completes × markets, incidence, length) and can be overridden on the tab.
- Checks: length over 120% or under 60% of costed, incidence under 80% of costed, drop-off over 20%, one question holding a quarter or more of drop-outs, a question no complete answered, one coded answer given by everyone, quota cells over target or still empty. The **first-completes check** runs once, automatically, on the first pull at or above the chosen count (default 50) and is kept for the record.
- Pulled SPSS goes through the same path as an upload (`ingest_spss`, Live quality `LQ_*` merge). It becomes the active dataset only when the active one is an earlier pull, so cleaned or weighted versions are never replaced. A manual pull also queues the report plan's data stage; scheduled pulls don't.
- State lives in `field/monitor.json` in the project's storage; the latest rows are kept beside it so a changed target or cell is worked out again without another pull. `services/field_monitor.run_schedule` runs in the app's lifespan and checks once a minute for due monitors.

### Prolific

Quotes are free and run live. Launching a study spends money and recruits people, so it needs an explicit confirmation.

### Connectors (Model Context Protocol)

The connector agent picks tools from connected MCP servers: Google Drive (official server, or the Drive API server mounted inside this backend), Slack, Microsoft 365, or any custom server added by URL. Read-only tools run at once. A tool that uploads, posts or changes something becomes a `connector_action` shown as an approval card, and runs only when the researcher clicks **Approve**.

---

## 9. Statistics that matter for trust

| Area | Method | Where |
|---|---|---|
| Significance letters | Unpooled two-proportion z-test within each banner group; Welch t-test for means; uppercase 95%, lowercase 90%; columns at or under the minimum base get "." | `engines/significance.py` |
| Weighted significance | Weighted percentages and means, tested on each column's effective base, (Σw)²/Σw²; weighted SD with an n/(n−1) correction | `engines/crosstab_rows.py` |
| Tab book cover note | Written from the settings actually used, so the note and the letters agree | `engines/tabbook_excel.py` |
| Weighting | Rim weighting (raking) with weight caps (default 0.3–3); respondents with no category keep their own share; efficiency, effective base and design effect reported | `engines/weighting.py` |
| Census targets | Model web search; each reference checked against pages the search opened; targets show their arithmetic and stay editable | `agents/weighting_research.py`, `services/weighting_run.py` |
| Synthetic data | The model writes personas and answer patterns; Python draws every respondent, walks routing and enforces quotas. Loops are expanded once per item (`Q10_1`, `Q10_2`…, with the item's condition), Live quality `QOS_*` elements are left blank, and a terminate whose condition can't be read never fires | `engines/synthetic_sim.py`, `engines/synthetic_survey.py` |
| Report text | Sentences that quote a number not in the computed results are dropped | `agents/report_writer.py`, validator |

---

## 10. Learning from corrections

```mermaid
flowchart LR
    plan["Agent output<br/>planned logic, extraction"] --> edit["Researcher correction<br/>Edit logic, panel edit"]
    edit --> diff["learning/diff.py<br/>what changed"]
    diff --> event[("learning_events")]
    event --> distil["learning/lessons.py<br/>one general rule per correction"]
    distil --> lesson[("programming_lessons")]
    lesson --> next["Later projects<br/>rules added to the planning prompt"]
    lesson --> page["Learned rules page<br/>Progress tab, Stop"]
```

**Measuring (phase 1).** Every system revision stores what produced it in `revision_provenance` (agents, models, instruction hashes, rule ids, `policy_key`), collected per task by `learning/provenance.py` from `run_structured` and `lessons_block`. `learning/reward.py` turns history into a correction cost per agent draft: how much of it people changed, plus follow-ups and ratings, with downloads marking it kept. `learning/replay.py` reruns past programming plans under a policy and counts the logic corrections still needed against what people accepted, so a change to rules, prompts, or models is checked on real work before it ships.

```mermaid
flowchart LR
    call["run_structured<br/>lessons_block"] --> trace["Task trace"]
    trace --> prov[("revision_provenance<br/>policy_key")]
    prov --> cost["reward.py<br/>correction cost per draft"]
    events[("learning_events")] --> cost
    cost --> groups["Cost by type, agent, policy"]
    cost --> cases["Replay cases<br/>input, draft, accepted"]
    cases --> replay["replay.py<br/>rerun under a policy"]
    replay --> compare["Compare runs<br/>before a change ships"]
```

**Rules for every agent (phase 2).** At the start of each chat task, `learning/rules.py` writes the project's new corrections (edits to agent drafts, follow-ups that redo an analysis, ratings with a reason: a thumbs down says what to change, a thumbs up what to keep doing) into rules in `learned_rules`, then loads the active rules that apply to the project. `run_structured` adds the ones that fit each call for that agent. A rule applies to its source project first, to the same study type once two projects back it, and everywhere once three do; client- or survey-specific rules stay put. `rule_stats` holds each rule's attribution. Drafts where the bandit held a relevant rule back become the comparison group once there are 5 of them (a randomised test); before that, drafts of the same kind without the rule are used. A learned rule is retired when the bandit's posteriors are 90% sure it costs more than 5 points per draft (`bandits.prob_worse`), so retirement needs more evidence when samples are small.

```mermaid
flowchart LR
    events[("learning_events<br/>edits, redo, ratings")] --> writer["Rule writer<br/>next chat task"]
    writer --> rules[("learned_rules<br/>project → study type → house")]
    rules --> pool["Task rule pool<br/>for this project"]
    pool --> call["run_structured<br/>fitting rules per agent call"]
    call --> prov[("revision_provenance")]
    prov --> stats[("rule_stats<br/>cost with vs without")]
    stats --> retire["Retire rules that hurt"]
    retire --> rules
```

**Choosing and fine-tuning (phases 3 and 4).** `learning/bandits.py` shows each relevant rule by Thompson sampling against the agent's record without it, and, for roles with `MODEL_CANDIDATES`, picks the model once per task; both choices are recorded in provenance and scored by correction cost (`bandit_arms`). Analysis settings are never explored. With `LEARNING_STORE_PROMPTS`, brief-level agents' calls are kept masked in `call_records`; `learning/datasets.py` turns reviewed drafts into SFT and DPO files, filtered by shape and by automatic graders, for a person to download and upload.

```mermaid
flowchart LR
    stats[("rule_stats<br/>bandit_arms")] --> ts["Thompson draw<br/>rules shown, model per role"]
    ts --> call["run_structured"]
    call --> prov[("revision_provenance<br/>decisions, held back")]
    call -->|LEARNING_STORE_PROMPTS| calls[("call_records<br/>masked")]
    prov --> cost["Correction cost"]
    cost --> stats
    calls --> data["datasets.py<br/>SFT and DPO, graded"]
    cost --> data
    data --> file["JSONL download<br/>person uploads"]
```

---

## 11. Running it

| Process | Command | Port |
|---|---|---|
| Backend | `cd backend; .venv\Scripts\python.exe -m uvicorn app.main:app --port 8000` | 8000 |
| Frontend | `cd frontend; npm run dev` | 5173 |
| Connector stand-in (demo only) | `cd backend; .venv\Scripts\python.exe -m tests.mock_mcp_server --port 8765 --token demo-token` | 8765 |

The backend also runs the Fieldwork schedule: once a minute it pulls any monitor whose schedule is due, so scheduled pulls happen only while it is running.

Configuration lives in `backend/.env` (copy `.env.example`). Only `OPENAI_API_KEY` is required; Decipher, Prolific, Anthropic, bot-detection and connector credentials each turn on their own feature.

---

## 12. Known limits

- **Weighted advanced analyses:** driver analysis, segmentation and the tests in planned analyses run unweighted. Crosstabs, tab books and the deck use the project weight.
- **Complex survey designs:** stratified or clustered standard errors are out of scope; weighted tests use the effective base.
- **MaxDiff and conjoint** are designed and programmed, but analysing their data (MaxDiff scores, conjoint utilities) raises `unsupported_method` rather than being approximated. Synthetic best/worst and concept picks are random (weighted, never best = worst), not drawn from a utility model.
- **Quotas** are programmed as quota.xls. Minimums with no cap, quotas on sample or URL variables other than the market, and limits that change over time stay as quota to-dos. Synthetic data matches nested quotas on each question's totals, not cell by cell. Loops are programmed (see the Logic test limit below).
- **Fieldwork:** scheduled pulls run only while the backend is running, and pull every respondent each time rather than only new ones. Decipher's quota response doesn't always carry cell limits, so targets for Decipher cells may need entering on the tab. The first-completes check shows in the app only; it isn't sent to Slack or email. Some surveys that Decipher can't export (it answers HTTP 500) show that error rather than data.
- **Logic test:** it simulates the XML locally rather than driving Decipher's own test link, doesn't run exec code, doesn't simulate select-all grids cell by cell, and doesn't go inside loops (looped questions are listed as not checked; the survey preview also treats a loop as one step). Synthetic data does expand loops.
- **Languages:** each language builds as its own survey XML; a single Decipher survey holding several languages is not generated.
- **Segmentation** is K-means on complete cases, unweighted.
- **Sandbox fallback:** without Docker, generated scripts run in a labelled subprocess, which is not a secure sandbox.
- **External workbooks:** detection maps a small set of headers and blocks ambiguous significance columns; it doesn't parse every vendor layout.
- **Single user:** the app is local; there is no authentication or multi-user locking beyond `expected_version`.
