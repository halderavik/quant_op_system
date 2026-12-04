# Implementation Task Checklist

**Rule:** Check an item only after code is implemented, manually exercised when appropriate, and relevant automated tests pass. Do not mark agent mocks as complete. For each completed phase add links or file paths to tests and working modules in the IDE's final progress summary.

## Phase P0 — Local foundation
- [x] T001 Initialize Python 3.12 FastAPI backend and `pyproject.toml` with version-pinned deps.
- [x] T002 Initialize React/Vite/TypeScript frontend, Tailwind, shadcn/ui and dev scripts.
- [x] T003 Add `.env.example` for `OPENAI_API_KEY`, SQLite/storage paths, model role IDs, CORS, sandbox settings; no real secrets.
- [x] T004 Implement `/api/health`, error conventions and config validation.
- [x] T005 Set up SQLAlchemy models, Alembic migration, local project directories.
- [x] T006 Add pytest, Ruff/type checks, Vitest and Playwright smoke harness.
- [x] T007 Add tested Windows/WSL2 and Linux startup instructions.

## P1 — Chat, orchestration, persistence, artifacts
- [x] T010 Implement project CRUD and project picker/sidebar.
- [x] T011 Implement conversation and messages persistence, SDK session ID reuse, history loading after restart.
- [x] T012 Implement chat streaming SSE and durable sequenced task events, stop/cancel UI.
- [x] T013 Implement `TaskContract` model, requirement extraction, router and status machine.
- [x] T014 Implement source-prioritized context resolver with dataset/artifact IDs.
- [x] T015 Implement orchestrator and specialist registration via Agents SDK.
- [x] T016 Implement ModelRouter with per-agent model settings, fallback and availability/error reporting.
- [x] T017 Implement immutable artifact versions, semantic patch endpoint, optimistic version guard, lineage/stale indicator.
- [x] T018 Implement right-hand artifact panel framework, collapse, resize, selection and common toolbar.
- [x] T019 Implement real file uploads, storage paths, previews, server-side download endpoint.
- [x] T020 Test two-turn memory, restart, simultaneous UI/chat edits and conflict path.

## P2 — SPSS + worker/sandbox
- [x] T030 Implement pyreadstat `.sav` and `.zsav` supported-file ingest and file hashing.
- [x] T031 Extract labels, value labels, user missing codes, types and candidate weights.
- [x] T032 Persist immutable original plus columnar optimized dataset copy and dictionary.
- [x] T033 Implement dataset metadata, limited preview, variable picker/search and dataset switch.
- [x] T034 Implement project-root file ACL and path traversal protection.
- [x] T035 Implement background worker process/job records, cancellation, time/memory caps.
- [x] T036 Implement isolated Docker job runner, no network/secrets, input RO/output RW.
- [x] T037 Implement explicitly downgraded subprocess fallback policy and warnings.
- [x] T038 Test malformed SAV, value labels, missing sentinel behavior, weight metadata and sandbox denial.

## P3 — Questionnaire
- [x] T050 Implement SOW/document text extraction (PDF/DOCX/TXT/MD) and study brief schema.
- [x] T051 Implement questionnaire generation agent and validated structured output.
- [x] T052 Implement questionnaire schema types, study objective coverage and routing expression AST.
- [x] T053 Build interactive modules/questions/options editor with add/edit/delete/reorder and autosave.
- [x] T054 Add flow graph validator: valid references, impossible/unreachable paths, loops, terminations.
- [x] T055 Implement chat-driven semantic questionnaire patch with version diff.
- [x] T056 Implement respondent path preview and instrument export (DOCX, MD, JSON).
- [x] T057 Test NPS, path-to-purchase, tracking, segmentation and custom questionnaire cases.

## P4 — Tab spec
- [x] T070 Implement canonical TabSpec schema and study defaults.
- [x] T071 Implement table coverage planner for single-select, multi-select, grids, numeric, open text exclusions and nets.
- [x] T072 Implement questionnaire-to-variable mapping with unresolved flags and mapping UI.
- [x] T073 Implement banners, categories, bases, weights, filters, derived vars, significance and nets schemas.
- [x] T074 Implement tab-spec agent and study-wide coverage validator.
- [x] T075 Build interactive editable tab-spec grid with sorting, copy, insert, delete, validation.
- [x] T076 Implement canonical XLSX format with required sheets, import and export round-trip.
- [x] T077 Implement external XLSX/CSV template detector and mapping review, mark unsupported entries.
- [x] T078 Test spec generated from questionnaire-only, dataset-only, both, and malformed spec.

## P5 — Table engine
- [x] T090 Implement tested filter/derived variable AST evaluation and survey base selection.
- [x] T091 Implement unweighted/weighted bases and category count/percent algorithms.
- [x] T092 Implement single response, multiple response, net/subnet, means, Top/Bottom Box and batteries.
- [x] T093 Implement multiway banner segments and optional total; preserve denominator semantics.
- [x] T094 Implement p-value/significance adapters with method/assumption checks, optional multiplicity correction.
- [x] T095 Implement table run from plain-language request and from canonical XLSX spec.
- [x] T096 Implement mapped external spec run with status per table and no silent skips.
- [x] T097 Implement right-panel crosstab viewer and multi-table navigation/search.
- [x] T098 Implement high-quality XLSX tab book export, index and footnotes.
- [x] T099 Implement numerical validator for base totals, weighted count, percent bounds, nets and file integrity.
- [x] T100 Golden tests with known results for zero weight, missing, multiple-response overlap and small bases.

## P6 — Analysis agent
- [x] T110 Implement analysis method registry and typed `AnalysisPlan`/role requirement schema.
- [x] T111 Implement conversational/multi-field variable-role capture for required inputs.
- [x] T112 Implement descriptive/correlation/chi-square/t-test/ANOVA plugins.
- [x] T113 Implement linear and binary logistic regression with diagnostics and encoding.
- [x] T114 Implement PCA/EFA plus reliability diagnostics.
- [x] T115 Implement clustering/segmentation with configurable k/features/seed and profile tables.
- [x] T116 Implement key-driver analysis with explicit dependent/predictor setup and normalized importance definition.
- [x] T117 Implement correspondence analysis and at least basic model evaluation.
- [x] T118 Implement generic isolated custom method path with explicit unsupported-method handling.
- [x] T119 Build report composer binding numeric claims to real result keys and include provenance.
- [x] T120 Build report, charts, tables and script viewer/editable narrative sections and exports.
- [x] T121 Implement model validity/warning checks and explicit MaxDiff/conjoint prohibition.
- [x] T122 Test method adapters against reference stats with fixed seeds and tolerance thresholds.

## P7 — OE coding
- [x] T130 Implement OE column/ID/weight selection and substantive-response inventory.
- [x] T131 Implement supplied-codeframe parser and inductive codeframe proposal agent.
- [x] T132 Implement codeframe hierarchy editor, examples/exclusions, revision control and code ID guard.
- [x] T133 Implement LLM structured multi-label batch coding with checkpoint/retry/review flags.
- [x] T134 Implement sentiment with positive/negative/neutral/mixed/unclear definitions.
- [x] T135 Implement row-level human corrections and preserve initial vs final assignments.
- [x] T136 Implement deterministic per-code weighted/unweighted frequency and respondent net/subnet union.
- [x] T137 Build coded data editor/review queue and reporting tables.
- [x] T138 Export codeframe, assignments, frequency tables, and optionally re-readable SPSS output.
- [x] T139 Test invalid code IDs, overlapping nets, missing responses and fixed labeled fixture.

## P8 — General, validator and delivery
- [x] T150 Implement generic contextual task via sandbox with tool policy and real artifacts.
- [x] T151 Implement independent deterministic validation of schema, numeric claims, versions and export file hashes.
- [x] T152 Implement semantic validator for questionnaire method and analysis interpretation.
- [x] T153 Implement max-two repair attempts, transparent failure and partial result publication.
- [x] T154 Implement provenance/diagnostic viewer and storage-safe trace settings.
- [x] T155 Implement report/chart download affordances and all right-panel artifact types.
- [x] T156 Implement cross-artifact stale warnings for upstream revisions.
- [x] T157 Test full multi-agent journey from SOW through questionnaire/spec/SPSS tabs/report and OE.
- [x] T158 Run `TEST_PLAN.md`, fix high-severity bugs, verify restart/cancellation/download.
- [x] T159 Finalize local README and known-limits matrix. Remove placeholder controls and misleading states.

## Explicit final project acceptance
- [x] A01 Six agent capabilities are real, not sample text placeholders.
- [x] A02 Chat remembers project and artifact context after restart.
- [x] A03 Right side panel supports manual editing and preview/export of relevant artifacts.
- [x] A04 User can specify exact SPSS variable names and receive computed crosstab.
- [x] A05 Canonical Excel tabspec can be re-uploaded to regenerate matching tables.
- [x] A06 A supported external tabspec can be mapped, previewed and executed; unsupported fields flagged.
- [x] A07 Analysis asks for missing roles, then runs actual method and returns validated report.
- [x] A08 OE outputs include human-reviewable multi-label coding and respondent-level net frequencies.
- [x] A09 Validator blocks tampered numerical results.
- [x] A10 All delivered downloads exist, are nonempty and can be opened.
## Discovered During Work

- [x] T187 Recommend fraud respondents from an uploaded SPSS file, including open ends, and drop only the remove rows when the user asks to apply that recommendation. (2026-11-10)
- [x] T190 Keep code-like text columns (ZIP, state, region) out of open-end review, label each distinct verbatim once, review up to 5,000 distinct verbatims in parallel batches, and leave only a failed batch's rows in review. (2026-11-10)
- [x] T191 Review a respondent for weak open ends (placeholder, short, off-topic, low-effort) only when there are two of them or another flag. A single weak open end keeps the row and stays listed. (2026-11-11)
- [x] T192 Redesign the studio UI: a viewport-height layout where the projects rail, chat and workspace scroll on their own; an Outputs tab that lists every artifact by stage with type, version, run number, validation and stale badges and one-click downloads; a viewer toolbar with the same downloads; semantic color tokens with light, dark and system themes; focus rings, ARIA tabs and a keyboard-resizable splitter; and a phone layout that switches between chat and outputs. Tests: `frontend/src/outputs.test.ts`. (2026-11-12)
- [x] T193 Program rank questions with the Decipher rank sort style (uses="ranksort.7"), and give a "rank your top N" question N rank positions with an exact-count check, instead of a plain unique choice list with a warning. (2026-11-12)
- [x] T194 Set minRanks on ranksort questions (Decipher requires it), and when Decipher rejects a question style, re-upload with that style removed so the launch still succeeds. (2026-11-12)
- [x] T195 Price a weighted Prolific audience (such as 50/50 men and women): leave weightings out of the eligibility count, create the study as QUOTA, and show nested Prolific errors as plain sentences. (2026-11-12)
- [x] T196 Add a synthetic respondent generator: it walks the programmed Decipher survey (routing, terminates, quotas), drafts persona answer patterns with the model, draws every respondent in Python, checks the result, saves synthetic-data.sav, and loads it as a dataset the analysis agents use. (2026-11-12)
- [x] T198 Run multi-step analysis plans: treat "Don't know" and similar labeled codes as missing (and declare them missing in synthetic SPSS files), chain up to six methods with factor or component scores and segment labels passed on, run a method per subgroup with a comparison table, filter respondents, band a variable into a new column, and let the planner read multi-method requests instead of asking for one method's roles. (2026-11-12)
- [x] T199 Apply quant market research guardrails to analysis plans and results: test 4-8 segments with a 5% smallest-segment rule, rank driver importance by Johnson's relative weights, flag bases under 30/50, collinearity, KMO, weak loadings, sparse chi-square cells and unapplied weights, add Tukey, eta squared, Cohen's d and Cramer's V, and show quality checks in the viewer and workbook. (2026-11-12)
- [x] T200 Route open-end coding to the Ad Hoc AutoCoder (Dhyey-b3/adhoc_autocoder_project, pinned commit, installed outside the lock file): new `autocode_open_ends` route, used when no codeframe exists for the column or the user asks to auto-code. It saves a hierarchical codeframe artifact and a coding artifact with frequencies, the review queue, SRAS Excel/SPSS exports and the AutoCoder workbook. (2026-11-12)
- [x] T201 Learning step 1, capture: record question-level questionnaire edits (panel saves and chat-requested changes, with the request), analysis runs and follow-up corrections with their plans, report edits, downloads, and helpful/not-helpful ratings with a reason. Events go in a `learning_events` table with study tags (study type, objectives, insight type). There is a per-project opt-out and a `LEARNING_CAPTURE` switch. No respondent data is stored. (2026-11-12)
- [x] T202 Generate charts automatically. Analysis methods return number-only chart specs: driver importance, coefficient CIs, group means, chi-square row %, correlation and loading heatmaps, scree, segment sizes/means, k search, profile heatmaps and split comparisons. AI-written methods may return their own specs, which are checked before drawing. Single crosstabs and coded open ends get charts too. PNGs, a ZIP and a Charts workbook sheet are produced, with a gallery in the viewers. (2026-11-12)
- [x] T203 Report planner agent. It drafts a report plan from the objectives and questionnaire (rules plus a planner agent, with coverage of every question) and refreshes it quietly on questionnaire edits and Decipher programming. On new data it runs the cleaning agent, applies the removals, then maps the plan to the data with bases and low-base flags. The plan is editable in the panel. Executing it runs the cross-tab maths, the analysis agent and coding/AutoCoder per slide, writes number-checked headlines and takeaways, and builds a PPTX with native editable charts in story order. See REPORT_PLANNER_PLAN.md. (2026-11-13)
- [x] T204 Demo hardening (2026-11-13): report analyses run unattended with standard defaults and retry when the analyst asks; grid-wide correspondence and chi-square get a generated script; sandbox scripts write UTF-8; the report writer accepts numbers inside labels and ranges; report plans skip cleaning for synthetic data (Skip data cleaning option in the plan panel, or say so in chat); report plans map questionnaire grid names (Q10a1) to exported columns (Q10r1); a variable resolver maps plain-language roles to columns by label before asking; multi-line requests stay comments in analysis scripts; chains of custom methods (Kruskal-Wallis then Dunn) run as one script. Demo runbook in demo/DEMO_PLAN.md.
- [x] T197 Link synthetic answers within a respondent: the model names 2-4 traits with persona levels and per-question loadings, each respondent draws trait values that tilt related answers, and personas are matched to the quota cells they fit. (2026-11-12)
- [x] T189 Read SPSS string variables as text under pandas 3, count item nonresponse only on closed ends at least 80 percent of respondents answered, and keep string ids and captured panel fields out of the open-end checks. (2026-11-10)
- [x] T188 Price a Prolific audience with sample size and quotas, and publish the programmed Decipher survey only after the user confirms the total. (2026-11-10)
- [x] T186 Route each chat turn from the project snapshot, and fall back to keyword rules when that call cannot run. (2026-11-10)
- [x] T181 Upload programmed survey XML to Decipher when `DECIPHER_API_KEY` is set. (2026-11-10)
- [x] T183 Set `delphi="1"` on compat 153 surveys and keep programmer notes out of radio, checkbox, and textarea. (2026-11-10)
- [x] T184 Open a programmed survey at `/survey/{path}`, which is the respondent address Decipher serves. (2026-11-10)
- [x] T185 When Decipher rejects survey.xml, correct the structure it names and upload again without asking. (2026-11-10)

- [x] T182 Write and run a sandbox script for an analysis the registry does not implement, and ask in chat when a required choice is missing. (2026-11-10)
- [x] T179 The analysis agent writes a data-aware plan, runs that plan in the sandbox, and offers the plan, script, and workbook for download. (2026-11-09)
- [x] T180 A reply to an analysis question continues that segmentation instead of looking for a questionnaire. (2026-11-10)
- [x] T181 Run the segmentation procedure the plan names, including PAM with Gower distance, instead of stopping at the original method list. (2026-11-10)
- [x] T178 Run k-means on the variables that share a base, and name variables left out because they are empty or sit on a smaller base. (2026-11-09)
- [x] T177 Route “build tab-specs” and “build the cross-tab spec” to tab-spec authoring, and treat “build it” after the missing-spec reply as that same request. (2026-11-09)
- [x] T176 The validator authors the tab spec from the dataset profile, and a spec is saved only after a dry-run shows each table has a base. (2026-11-09)
- [x] T175 Write the saved-spec crosstab as an example-style workbook the panel can open, one banner per table, instead of a single document too large to load. (2026-11-09)
- [x] T174 Run cross-tabs from the latest saved tab spec when chat asks for the tables it just specified, instead of asking for row_variable and banner_variable. (2026-11-08)
- [x] T173 Let the user download the open tab spec as an Excel plan styled like the example workbook. (2026-11-08)
- [x] T172 Export and generate tab specs in the analyst workbook style, and test significance only within a banner group. (2026-11-08)
- [x] T171 Rename the sidebar title to SRAS (Survey Research Agent Studio). (2026-11-08)
- [x] T170 Preview a programmed Decipher survey from its XML, one question at a time, so the respondent path matches the file. (2026-11-08)
- [x] T169 When a questionnaire is drafted or revised, the validator checks every show-if, skip, route, and option code, corrects logic errors, and does not store a draft that still fails. (2026-11-08)
- [x] T168 Reject show-if and skip conditions that name a missing question, a punch label, or a hidden variable, and say which question and comparison failed. (2026-11-08)
- [x] T167 Show each long task’s real stages in the chat, and restyle the artifact panel as a document. (2026-11-08)
- [x] T166 Download a finished questionnaire as DOCX or PDF, and program it as Decipher XML. (2026-11-08)
- [x] T165 Apply chat requests to add, change, or remove questions to the current questionnaire across follow-up turns. (2026-11-08)
- [x] T164 Keep the chat open until a questionnaire draft finishes, show that draft in the side panel, and release the SQLite write lock during the model call. (2026-11-08)
- [x] T163 Route a pasted study brief to questionnaire generation before analysis, coding, or an SPSS upload request. (2026-11-07)
- [x] T162 Type questionnaire routing values for strict structured output, and include uploaded DOCX paragraphs and tables when drafting. (2026-11-07)
- [x] T161 Align questionnaire, crosstab, and coding exports with the example deliverables. (2026-11-07)

- [x] T160 Route coding jobs to Claude Sonnet and pin fast flagship model ids in `backend/.env`. OpenAI roles use GPT-6.1 Sol. Keys stay server-side. (2026-11-07)

- 2026-11-07: Banner value labels from SPSS are dictionaries. Building a one-table spec must call `.items()` on that dictionary. A bare `or {}.items()` iterated the keys and crashed chat crosstabs.
- 2026-11-07: Parquet snapshots need their parent directory created before `DataFrame.to_parquet`.
- 2026-11-07: Brand X live check on `example/one_project` (965 rows). Questionnaire structured output is rejected because `Expr.value` has no JSON schema type. Follow-up answers do not resume a prior analysis. Rim weights and PowerPoint are stored as notes. An empty chi-square leaves the task queued. The chat transcript can cover the Send button after a long conversation.
- 2026-11-07: T035, T053, T075, T097, T120, T131, T132, T137, T150, T154, and T158 are implemented. Job rows are written by the sandbox runner. Questionnaire and tab-spec edits change structure. The crosstab panel searches a book. Report prose is editable and unclaimed numbers are rejected. Codeframes can be imported or proposed, then reviewed. Chart requests record a sandbox job. Provenance is on the artifact panel and traces default off. Verification: `uv run pytest` 49 passed, `uv run ruff check app tests` clean, `npm test` 14 passed, `npm run test:e2e` 1 passed. Restart, cancel, and download are covered by the API tests. The Playwright run checks the project shell.
- [ ] Future (deferred 2026-11-12): Developer Mode for external MCP/API integrations with developer routing profiles, sandbox testing and admin approval. Plan and open decisions in DEVELOPER_MODE_PLAN.md. Not scheduled.
- [x] T205 Connectors (2026-11-16): a Connectors panel with ready-made Google Drive, Slack, and Microsoft 365 MCP connectors (OAuth with PKCE, setup steps, editable server URL and scopes), plus custom MCP servers by URL and token. Tokens are encrypted at rest. A connector agent (route `use_connector`) imports briefs and data files into the project and plans uploads and posts; read-only tools run at once, and anything that changes something outside Quant OS waits for Approve on a chat card. A stand-in MCP server (`tests/mock_mcp_server.py`) covers tests and rehearsals. Real Drive, Slack, and Microsoft sign-in is not yet tested against live accounts.
- [x] T206 Live quality (2026-11-16): a Live quality tab per project shows bot and fraud results while people take the Decipher survey. Turning it on makes Decipher programming embed a tracker (respview.client.js) that sends behaviour, open ends, page timing, and grid answers to the deployed bot-detection API (halderavik/bot_detection_live on Cloud Run), runs composite-analyze then analyze on a final hidden page, and stores the respondent id, session id, verdict, score, and risk in hidden QOS_* questions. Quant OS reads the summary and detailed reports, and computes straight-lining and speeders from page and grid data the tracker records (the deployed API never runs its own grid and timing analyses). Demo survey "BrewCo Live Quality Check" is at selfserve/563/261144 with tracking id QOS-BrewCoLiveQualityCheck-bdfd95.
- [x] T207 Quality dashboard (2026-11-16): tracking ids are the project name (kept once fielded, with an option to switch after a rename); a full-screen Quality dashboard in Quant OS replaces the external bot-detection frontend: survey list (Quant OS projects or all), live tiles, starts over time, open-end quality histogram, flag breakdown, filterable respondent table with details, and CSV export.
- [x] T208 Learning phase 1, measure before learning (2026-11-30): every revision an agent writes stores its provenance (`revision_provenance`: agent names, roles, model ids, instruction hashes, learned-rule ids, and a `policy_key`; no prompt text). `app/learning/reward.py` scores each agent draft by correction cost (field-level edit share with partial credit for rewording, chat follow-ups, not-helpful ratings; downloads and helpful ratings mark it kept; drafts nobody reacted to are unobserved and left out of averages). `app/learning/replay.py` replays past programming plans that went on to Decipher under a policy (current rules, no rules, model overrides), never showing a case the rules learned from its own project, and scores logic corrections still needed against the accepted version; runs can be compared case by case. API: /learning/episodes, /learning/correction-cost, /artifacts/{id}/correction-cost, /artifacts/{id}/provenance, /learning/replay-cases, /learning/replay-runs (+ /compare). Not yet: a UI for these, links from on-demand exports (questionnaire DOCX, tab spec Excel) to their artifact, and replay suites beyond programming.
- [x] T209 Learning phase 2, rules for every agent (2026-11-30): `app/learning/rules.py` writes corrections to agent drafts (panel and chat edits, follow-ups that redo the same analysis, "not helpful" ratings with a reason) into one general rule each for the agent concerned (questionnaire, analysis, cleaning, coding, codeframe, report plan, report, translation, sample), at the start of the project's next chat task. Content requests and one-offs are skipped; reworded duplicates confirm the known rule. Scope widens by evidence only: the source project, then the same study type at 2 projects, then every project at 3; rules judged specific to one client or survey never leave their project. Each agent call gets up to 8 fitting rules through `run_structured`, recorded in provenance. Attribution (`rule_stats`) compares correction cost with and without each rule (learned and programming), and retires learned rules that add 10+ points of cost over 5+ drafts each way. A follow-up now counts as a correction only when it redoes the same analysis (an explicit redo or mostly the same variables); edit share ignores unset-vs-empty noise and compares plain lists as sequences; correction cost takes 0.6 s instead of 15 s. Learned rules dialog: new Other agents tab (status, scope, attribution, switch off/on) and a correction cost table on Progress. API: /learning/rules (+ PATCH), /learning/rules/distill, /learning/attribution/refresh; programming lessons now carry attribution.
- [x] T210 Learning phase 3, bandits (2026-11-30): `app/learning/bandits.py`. Relevant learned rules are shown by Thompson sampling against the agent's record without them (Beta posteriors over 1 - correction cost; a new rule's prior sits slightly above the baseline, worth 4 drafts, so it is usually shown and evidence moves it); held-back rules are recorded in provenance. Listed candidate models per role (MODEL_CANDIDATES, empty = off) are chosen by one Thompson draw per task and recorded as decisions; arm statistics live in `bandit_arms` (GET /learning/bandits). Analysis settings (cleaning thresholds, significance, weighting) are deliberately not explored, so methods stay consistent between studies. LEARNING_BANDITS turns it off.
- [x] T211 Learning phase 4, fine-tuning data (2026-11-30): with LEARNING_STORE_PROMPTS=true (off by default), calls of brief-level agents (questionnaire, report plan, report writer, translation, sample) are kept in `call_records` with emails and phone numbers masked, linked to the revision they produced; projects that opted out of learning are never kept. `app/learning/datasets.py` turns reviewed drafts into SFT examples (kept or corrected versions) and DPO pairs (final preferred over draft) in OpenAI formats, only when the saved artifact has the model output's shape and an automatic grader (questionnaire flow check) does not score the person's version lower. GET /learning/datasets (readiness per agent, 50 recommended) and /learning/datasets/{stage}?kind=sft|dpo (download). Progress tab shows model choices and training data. Nothing is uploaded; starting a fine-tuning job is left to a person.
- [x] T212 Fairer rule retirement (2026-11-30): episodes carry the rules the bandit held back; attribution compares against those held-back drafts once there are 5 (randomised baseline), otherwise against all drafts of the same kind without the rule. Learned rules are retired when the posterior probability that they cost more than 5 points per draft reaches 0.9 (`bandits.prob_worse`, computed from CDF differences), replacing the fixed +0.10 over 5 drafts, which was under one standard error. Rule cards say how sure the system is that a costly rule really hurts. Documented in `docs/learning/` (guide and maths paper).
- [x] T214 Program quotas in Decipher (2026-12-01): the programming step turns the sample and quota notes into a checked quota plan (markers with conditions, tables with counts, percentages or no limit, nested cells, overall total; `services/quota_plan.py`); the survey gets `quota.xls` (Excel 97, xlwt) and a `<quota>` call after the last answer each table uses and after the screener's held screen-outs (`engines/decipher_quota.py`); quota.xls is uploaded before survey.xml and offered as a download; unprogrammable quotas become quota to-dos; the logic test reports completes that fit no quota cell. Checked against a live Decipher test survey: limits, nested cells and conditions read back as written.
- [x] T222 Ask why on every rating (2026-12-03): thumbs up now asks "What worked well?" and thumbs down "What should be different?" (Send, or Skip to rate without a reason). Reasons with either rating go to the rule writer; a thumbs-up reason is marked as praise and becomes a rule to keep doing that when it names a practice. Checked in the app and with the real rule writer: a thumbs-up reason on a report became "Lead the summary with the key number" (test rule switched off, throwaway project deleted).
- [x] T223 Learn from ratings of the Decipher survey (2026-12-04): a reason given with a thumbs up or down on the programmed survey now becomes a programming lesson (`lessons.learn_from_ratings`) instead of being dropped, because the survey is not an agent rule stage. Survey-wide lessons get a lift in the lesson ranking so the planner sees them with every batch of questions. A rating with no reason still teaches nothing; if no model can write the lesson, the rating stays pending.
- [x] T224 Rename and delete a project (2026-12-04): a pencil beside the project name in the header renames it in place, and a bin opens a confirmation that names the project and says the deletion cannot be undone; after deleting, the project list opens. The existing `PATCH /api/projects/{id}` and `DELETE ...?confirm=true` endpoints were reused; project names are now trimmed, never blank and at most 200 characters on create and rename (`ProjectName` in `schemas/project.py`). Tests: `tests/test_project_manage.py` (rename, validation, confirmation, delete removes artifacts, conversations, files, learning events and the project folder but not another project's) and `src/projects.test.ts`. Checked in the app on throwaway projects (rename, blank name refused, delete back to the list).
- [x] T221 Images, audio and video in the Decipher survey (2026-12-03): the Media tab places a file or link in a question's text, its instruction, or beside an answer or grid column. Images are `<img>` tags, and players are written in CDATA. Files are uploaded to the static folder before survey.xml, and the studio preview shows the media. Findings from a live Decipher test survey (selfserve/563/261233): the static folder takes only PNG, JPG, GIF, SVG and MP3 (WebP, WAV, OGG, M4A and every video format are refused), and `<video>`, `<audio>` and `<iframe>` tags in a title are refused but play from CDATA. Video is therefore link only. Checked live: a pack image in the question, a logo beside an answer, a YouTube player, a hosted MP4 beside an answer and an MP3 in the instruction all loaded and played for a respondent. A refused media file no longer starts the AI fix.
- [x] T220 Fix rejected Decipher XML with AI (2026-12-03): after the fixed repair rules, a model proposes find-and-replace edits from Decipher's errors (applied only when unique and well-formed), up to two more uploads; the rejected survey keeps `launch_errors` and `ai_needs`, and the Overview's **Fix with AI** box takes a note and files (text read by the model, files optionally put in the survey folder) and uploads again (`POST /decipher/ai-fix`). Tests with a mock Decipher and a stubbed model. Checked live on a new Decipher test survey (selfserve/563/261233): a broken condition was fixed automatically and accepted; a missing quota.xls was supplied through the box (note plus file) and accepted. The model call runs on the server's event loop, because the provider clients are tied to it (a second fix in one process failed before).
- [x] T219 Next programmer to-dos and Plan again (2026-12-01): least-fill assignment of a derived value through Decipher's quota system (one unlimited cell per value, optional condition) and random assignment; question and answer wording that changes by market, and answers shown first per market (`first_row` after the shuffle); TERMINATE IMMEDIATELY on derived groups (survey and logic test). All checked on the live Decipher test survey (Japan, US and under-18 respondents, stored values and quota counts). **Plan again** on the To-dos tab re-plans a whole questionnaire with the latest rules, keeping to-dos marked done; run on the 10 projects with to-dos, open to-dos went from 354 to 300 (large imported studies roughly halved; smaller AI-drafted studies gained to-dos: quota notes now read by the quota planner, detailed loop instructions, mobile layout and storage-naming notes; counts vary by about a fifth between runs because planning and review use a model). The reviewer now finds questions asked inside a loop (it reported them missing).
- [x] T218 End-to-end test of the new programming features (2026-12-01): a Word study with quotas, markets, a piped specify brand, MaxDiff and conjoint was imported, programmed, designed, uploaded to a Decipher test survey, edited (limits applied), logic-tested, used for synthetic data, and taken page by page in a browser as Japan and US respondents. Fixed on the way: the derived-variable planner overwrote the link market and dropped its link values; the reviewer left stale to-dos on exercises without designs (it no longer reviews MaxDiff and conjoint); the quota planner did not see number screen-outs and listed market notes as quota to-dos; the Designs tab size boxes kept old sizes; a market tag on one option was read as a base for the whole question (a new check drops that base). Documents updated (README, ARCHITECTURE, DATA_CONTRACTS, PRD, AGENT_GUIDELINES, TEST_PLAN, demo/DEMO_PLAN.md, and the Capabilities, User Guide and Decipher Programmers PDFs with their sources; the guide's Decipher survey screenshot was re-taken to show the Designs tab).
- [x] T217 MaxDiff and conjoint programming (2026-12-01): `maxdiff` and `conjoint` question types with their setup; design generation (balanced MaxDiff, level-balanced conjoint with no identical concepts) and .xlsx upload with checks; example design files (`docs/examples/`, and downloads in the new Designs tab of the Decipher viewer); programmed as Decipher loops over the design with a random version per respondent (checked on a live Decipher test survey). Scoring MaxDiff and estimating conjoint utilities is not built.
- [x] T216 Close the most common programmer to-dos (2026-12-01), counted across the 354 open to-dos of 11 programmed questionnaires: no false alarms for bases that only mean "passed the screener", for "do not terminate" notes, for terminates carried out by a derived group, or for planner notes that need no programming (Decipher defaults, analysis notes, section markers); a number list compared on one row (S9 row 1 >= 51) is accepted instead of read as an answer code, and derived variables whose logic fails are planned again before they are settled; pipes can show the text typed into an Other (specify) box (Q3r98oe), specify boxes can be optional (openOptional), and an option can be labelled with another question's specify text; a market variable read from the survey link (?country=US, `link_variable` on a derived variable) is planned when parts of the survey are per market, so "[US] only" options and "Japan sample only" bases program (checked on a live Decipher test survey).
- [x] T215 Quota follow-ups (2026-12-01): synthetic data follows the programmed quota plan (per-question cells and shares, the plan total as the default sample size, nested tables matched on each question's totals; `engines/quota_targets.py`), and the Decipher viewer edits quota limits: save rebuilds the XML and quota.xls, and **Apply limits in Decipher** sets them through Decipher's quota editor, live surveys included (`services/quota_edit.py`; checked on the live test survey). Deleting a project now also deletes its revision provenance, learning events, connector actions and stored model calls; on PostgreSQL the delete used to fail on the provenance foreign key.
- [x] T213 Learning engineering gaps from the maths paper (2026-12-01): conversation sessions are bounded (latest 12 turns within 60,000 characters, a 4,000-character summary of earlier requests, old turns folded away past 200 items; `agents/session_memory.py`); programming-lesson pairs beyond 60 go in further rule-writer calls instead of being dropped; ratings respect the project opt-out; each chat task and each background report refresh has its own trace scope (`provenance.trace_scope`); pending corrections use an indexed `learning_events.distilled_at` column (migration 008, backfilled from the old JSON flag) and are read only up to the batch; the rule similarity search reads ids and text with a size filter; cached calls draw rules repeatably so retries hit the cache; translation and report-plan graders for fine-tuning data. End-to-end recheck on a throwaway PostgreSQL database with real model calls (34 checks): fixed a regression where the background report refresh lost the project's learned rules in its new trace scope (`rules.load_task_policy`), and the rating bar now says when a rating is not kept because the project is excluded from learning.
