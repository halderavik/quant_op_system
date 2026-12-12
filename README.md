# Survey Research Agent Studio

Local quantitative survey workspace: a persistent project chat, a right-hand artifact panel, and deterministic SPSS calculations. The original build specification follows the quick start.

## Quick start (tested on Windows 11, Python 3.12.10, Node 22)

From PowerShell, in two terminals. Do not chain commands with `&&`.

```powershell
cd backend
uv sync --all-groups
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 (the dev server listens on `localhost`, so `127.0.0.1` may refuse the connection). Copy `.env.example` to `backend/.env` and set `OPENAI_API_KEY`. Every agent uses OpenAI (`gpt-6.1-sol`) by default, including synthetic data, open-end coding and codeframe proposals. `ANTHROPIC_API_KEY` is optional: it serves any role you set to a Claude id (`claude-...`) and the backup model when OpenAI fails. Keys stay on the server. A named crosstab, a tab spec that is already saved, and registered statistics run without them. Building a tab spec calls the validator, and the spec is saved only after each table has a base in the data.

### Optional: Ad Hoc AutoCoder for open-end coding

Fully automatic open-end coding uses the Ad Hoc AutoCoder from the private repository `Dhyey-b3/adhoc_autocoder_project`. You need read access to that repository. It is not in `pyproject.toml`, because it pins `openai<3` and this backend runs openai 3.x. Install it into the backend environment without its pinned dependencies, plus its embedding library:

```powershell
cd backend
uv pip install --no-deps "adhoc-autocoder @ git+https://github.com/Dhyey-b3/adhoc_autocoder_project@32484bb2740e6488fd9dd6f14a429dbb16ed70f9"
uv pip install "sentence-transformers>=3.0,<6"
```

`uv sync` removes packages that are not in the lock file, so run these two commands again after any `uv sync`. Without the AutoCoder, a coding request with no codeframe says so. You can still propose a codeframe for review, or import one. It uses `OPENAI_API_KEY` with `MODEL_AUTOCODER` (default `gpt-5-mini`). `AUTOCODER_EMBEDDINGS=tfidf` avoids downloading the BGE embedding model, but candidate codes are matched less accurately. Only the question wording and the selected answers are sent to OpenAI. The AutoCoder sees row numbers, not respondent ids.

### Optional: connectors (Google Drive, Slack, Microsoft 365, custom MCP servers)

Open **Connectors** at the bottom left. The agents can then import a brief or data file from Drive, OneDrive, or SharePoint, and save decks and tab books there or post updates to Slack. Ask in chat, for example "Save the report deck to Google Drive" or "Post the key takeaways to #research". Read-only tool calls run at once. Anything that uploads, posts, or changes something outside Quant OS appears as an approval card in the chat, and runs only when you click Approve.

The ready-made connectors use each provider's hosted MCP server and sign in with OAuth. An admin registers an OAuth client once and puts its id and secret in `backend/.env`: `GOOGLE_MCP_CLIENT_ID`/`GOOGLE_MCP_CLIENT_SECRET`, `SLACK_MCP_CLIENT_ID`/`SLACK_MCP_CLIENT_SECRET`, or `MICROSOFT_TENANT_ID` with `MICROSOFT_MCP_CLIENT_ID`/`MICROSOFT_MCP_CLIENT_SECRET`. Each card lists the provider's setup steps and the redirect URI to register (`PUBLIC_BASE_URL` + `/api/connectors/oauth/callback`). Slack only accepts HTTPS redirect URIs, so set `PUBLIC_BASE_URL` to an HTTPS address that reaches the backend. Google's Drive server is in Developer Preview. Microsoft's hosted OneDrive and SharePoint server is in preview and needs a Copilot licence, and its card can point at another Microsoft 365 MCP server instead. A custom MCP server needs only its streamable HTTP URL and an optional token. Tokens are encrypted at rest with `CONNECTOR_SECRET_KEY`, or with a key generated in `data/connectors.key` when that is unset.

**Google Drive for any Google account.** Google's Drive MCP server only accepts Google Workspace accounts in its Developer Preview. The **Google Drive (any Google account)** card works with a personal Gmail account too. The backend serves its own small MCP server at `/api/builtin/google-drive/mcp`, which calls Google's standard Drive API with the signed-in user's token. Its tools are:
- **Read** (run at once): search files and folders, and download a file. Google Docs come back as `.docx`, Sheets as `.xlsx`, and Slides as `.pptx`, up to 25 MB.
- **Write** (wait for approval): create a folder, and upload a file.

Set it up in Google Cloud:
1. Enable the Google Drive API (`drive.googleapis.com`).
2. Configure the OAuth consent screen. Choose **External** in **Testing** and add each person who will connect as a test user; Workspace organisations can choose **Internal** instead.
3. Add the scopes `drive.readonly` and `drive.file`.
4. Create a **Web application** OAuth client with the redirect URI shown on the card.
5. Put its id and secret in `backend/.env` as `GOOGLE_DRIVE_CLIENT_ID` and `GOOGLE_DRIVE_CLIENT_SECRET`.

While the Google app stays in **Testing**, sign-in shows an unverified-app warning and has to be repeated every 7 days. The server accepts requests only for `localhost` and the host in `PUBLIC_BASE_URL`, and stores nothing.

To rehearse without real accounts, run the stand-in server, which offers Drive- and Slack-like tools, and add `http://127.0.0.1:8765/mcp` with token `demo-token` as a custom server:

```powershell
cd backend
.venv\Scripts\python.exe -m tests.mock_mcp_server --port 8765 --token demo-token
```

### Live quality: bot and fraud detection in a live Decipher survey

Open the **Live quality** tab in a project and tick **Add tracking when this survey is programmed in Decipher** (or ask in chat, for example "program this survey in Decipher with bot and fraud detection"). Programming then embeds a tracker script and a hidden results page in the survey XML. While people take the survey, the tracker sends behaviour (keystrokes, mouse, scrolling, focus), open-end text, page timing, and grid answers to the bot-detection API from the `bot_detection_live` project (`BOT_DETECTION_API_BASE`, default the deployed Cloud Run service). On the final page it runs the composite check and writes the respondent id, session id, verdict, score, and risk into hidden `QOS_*` questions, so they are in the Decipher data file too. The tab refreshes every 8 seconds with totals and one row per respondent: behaviour verdict, open-end quality and reasons, fraud signals, straight-lining, and speeding. Straight-lining and speeding are computed in Quant OS from the page and grid data the tracker records. The survey id in the detection service is the project name; once a survey is live in Decipher that id is kept, so renaming the project does not split its responses. **Quality dashboard** (bottom left) shows every tracked survey with live tiles, starts over time, open-end quality, reasons for flags, a filterable respondent table, and a CSV export. Switch to **All surveys** to see surveys from other tools that use the same detection service.

**A survey programmed elsewhere.** To track a survey that wasn't programmed in Quant OS, upload its Decipher XML (`.xml`, or `.txt` holding the XML). Use **Upload a Decipher XML** in the Live quality tab, or attach the file in chat and ask, for example "Add our bot detection to this survey".

What gets added:
- the tracker script, as a `respview.client.js` style with `mode="after"`, so it adds to the survey's own page scripts instead of replacing them;
- the hidden results page;
- the privacy notice and the in-survey bot check, when the quality rules ask for them. The bot check only goes on a page break every respondent reaches: never inside a loop or a block with a condition.

Nothing else in the file changes. Removing the tracking gives back the original file byte for byte, so tracking that was added before is replaced, not doubled.

The result becomes the project's Decipher survey, so you can:
- download it from the Live quality tab or the Decipher output;
- preview it;
- upload it with **Upload to Decipher**.

That upload always creates a **new** Decipher test survey; the survey the XML came from is never replaced. Programming a questionnaire later in the same project doesn't reuse that test survey either.

The file is refused, with the reason, when it:
- isn't a `<survey>` XML;
- isn't well-formed;
- already uses `QOS_` labels.

**Quality rules.** Each project starts on default rules. Change them under **Quality rules** in the Live quality tab before the survey goes live:
- **Flagging rules** apply on the dashboard as soon as you save: the bot score threshold, the decisive bot signals (automated browser, scripted clicks, no mouse or keyboard, honeypot, open ends that appeared without typing), the speeder and straight-lining limits, which open-end reasons count as low quality, pasted answers, the fraud threshold, duplicates, and connections from cloud data centres.
- **In-survey rules** are written into the survey the next time you program it in Decipher:
  - By default a hidden check runs when page 2 is submitted. Respondents with an enabled decisive signal go to a Decipher termination (`QOS_EARLY`, `QOS_bot_term`). A score on its own never ends a survey.
  - A short privacy notice opens the first page.

**Flags in the data.** When you upload the Decipher data file (.sav) of a tracked survey, Quant OS matches each record's `QOS_SESSION` (or `QOS_RESPONDENT`) to its Live quality result and adds the scores and flags as `LQ_` variables, under the project's quality rules:
- `LQ_MATCHED`, `LQ_STATUS`, `LQ_VERDICT`, `LQ_BOT_SCORE`, `LQ_BOT_RISK`, `LQ_BOT_SIGNALS`;
- `LQ_SECONDS`, `LQ_PAGES`, `LQ_SEC_PER_PAGE`, `LQ_TEXT_QUALITY`, `LQ_FRAUD_SCORE`, `LQ_FRAUD_RISK`;
- one 0/1 variable per flag (`LQ_F_BOT`, `LQ_F_TEXT`, `LQ_F_PASTED`, `LQ_F_STRAIGHT`, `LQ_F_SPEEDER`, `LQ_F_FLATLINE`, `LQ_F_DUPLICATE`, `LQ_F_FRAUD`, `LQ_F_DATACENTRE`), plus `LQ_NFLAGS` and `LQ_FLAGS`.

If the bot-detection service can't be reached, the upload still succeeds and says no flags were added. **Flags in your data** in the Live quality tab adds them later, or refreshes them after a rules change; a refresh saves a new dataset version. `demo/BrewCo_live_quality_sample.sav` is a simulated example with humans, bots and fraudulent respondents.

To sign trackers so nobody can add fake sessions under a survey's name, set `BOT_DETECTION_TOKEN_SECRET` to the same value as the service's `TRACKING_TOKEN_SECRET`. Without it, surveys are not signed.

Linux uses the same commands in a shell that allows `&&` if you prefer one line, but each command above also works alone.

Tests:

```powershell
cd backend
uv run pytest
uv run ruff check app tests
```

```powershell
cd frontend
npm test
```

`docker compose --profile sandbox run --rm sandbox` only checks that the sandbox image can start. The API uses Docker for generated scripts when the `docker` CLI is on PATH, and otherwise a labelled subprocess fallback.

### Word questionnaires and Decipher programming

**Importing a questionnaire.** Attach a finished questionnaire (`.docx`, PDF, or text) and say "use this questionnaire". With no brief beside it, the file is imported exactly as written; say "use it as a reference" to draft a new one from it instead.

- **Reading the file.** The Word reader keeps automatic list numbers as punch codes, keeps the lines of a table cell apart, and marks red text.
- **Finding the questions.** Question ids are read from the text (S1, Q3a, CAT11_US), from a "QID" or "Q Name" table row, or from an id alone in a table cell (`| qAGE |`). A file numbered only 1., 2., 3. gets Q1, Q2, Q3, including questions without a question mark; numbering that starts again at 1 under a short heading takes the heading's letter ("Classification" gives C1, C2). Answer lists numbered from 1 are not taken as questions.
- **Copying it out.** The file is split at those ids, and each part is copied into the questionnaire in parallel. Programmer instructions are kept word for word as notes. When the model's answer for a long part can't be read, that part is split in two at a question and each half is read again, rather than failing the import. A condition written on a grid row ("SHOW IF Q2.2=3") is read as question Q2, row 2.
- **Checking it against the file.** Every question, answer, grid row, and note must appear in the file word for word. Every question in the file must be present, in the file's order, and punch codes must be the ones the file gives.
- **When it doesn't match.** Parts that don't match are copied again with the differences listed, up to two more times. If they still don't match, nothing is saved and the differences are shown.
- **Requirements.** The file needs question ids in one of the forms above; a questionnaire with none can only be used as a reference. Images, embedded spreadsheets, and Word comments are not read.

**Programming it.** Asking to program the survey in Decipher first works out the logic when the questionnaire only has written instructions. It saves that as a new questionnaire version, then builds the XML.

1. **Planning the logic.** Bases, piped rows (`rowCond`), number ranges (`verify`), totals (`amount`), minimum characters, select limits, no-answer boxes, row grouping, terminates, and hidden or derived variables (computed in an `exec`) are filled in. The survey-wide rules apply unless a question's notes say otherwise. Terminates are held as flags until the end of the screener when the rules say so. The planner also handles:
   - named groups used in bases ("BASE: PARENTS"), defined first as hidden variables;
   - piped text ("[INSERT S11]" becomes `${S11.selected.text}`);
   - autopunched answers (an `exec` before the question);
   - cross-question checks ("C2 cannot exceed C1") and one-time prompts before accepting an answer such as "Prefer not to answer" (`<validate>`);
   - several terminates on one question, each immediate or held as a flag;
   - several entry boxes filled in order, and drop-downs (`<select>`);
   - lists copied from another question ("[SHOW Q41 LIST]");
   - required answers unless a note says not to force one;
   - unnumbered rating scales coded with the positive end highest;
   - sums and range midpoints ("income midpoint from S5"), computed into a hidden `float`;
   - sections shown in random order ("ROTATE SECTIONS A, B, C"), as child blocks with `randomize="1"` inside a block with `randomizeChildren="1"`. Sections must be runs of consecutive questions in one module; otherwise the rotation is left as a warning;
   - alphabetical answer lists (`sortRows="asc,survey"`);
   - images and other stimulus, as `<img src="[rel name.png]">` in the question text, with a warning to upload each file;
   - rows or questions for one country, shown only when the country question has that country. When no question asks the country, the market comes from the survey link (`?country=US`): a hidden `HV_COUNTRY` question reads it, so "[US ONLY]" options and "Ask Japan sample only" questions work. A tag on one option limits that option, not the question;
   - text typed into an Other (specify) box: piped into later wording ("How satisfied are you with [OTHER BRAND]?" shows the brand typed at Q3), used as an answer label elsewhere, or left optional (`openOptional`);
   - wording that changes by market: a question or an answer worded differently for one market ("(including manga)" for Japan), chosen in the survey with `${...}`; and an answer shown first for one market whatever the shuffle ("English first in the US");
   - derived groups marked TERMINATE IMMEDIATELY end the interview as soon as the group is known, not at the end of the screener;
   - comparisons on one row of a number list ("print share of 51% or more" is `S9.r1 >= 51`);
   - loops: a block asked once per item ("FOR EACH BRAND SELECTED AT Q3 ASK Q4-Q6"), from a fixed list or from the answers chosen at an earlier question, as a `<loop>` with `<looprow>` items, the placeholder replaced by `[loopvar: item]`, and `randomizeChildren` when the order is randomized. Items repeated in the list are numbered by position;
   - autopunches that copy from another question: the only answer chosen there, 0 for every item not chosen, or rank 1 when only one item was chosen;
   - text checks: US ZIP codes (leading zeros kept), an exact number of digits, email addresses, and minimum and maximum characters; numbers that allow decimals (`<float>`); and how many items to rank ("RANK TOP 3");
   - counts of answers chosen across questions, and straight-lining flags that are 1 when every row of a grid got the same answer;
   - a value copied from whichever question was answered first ("CODE AGE BASED ON S1, T1 OR B1"), so later bases on that value work;
   - lists copied from the answers to an earlier question ("[INSERT PROVIDERS AWARE OF Q.47]"). The question's own extra answers (Not sure, None of these) are numbered after the copied list and always shown;
   - a "not shown to respondents" note on a table column hides that column's text, not the question.

   Values given out by least fill ("LEASTFILL INTO ONE OF 20 CREATIVES") use Decipher's quota system: one unlimited cell per value, so each respondent gets the least-filled one, optionally only for some respondents ("IF hTYPE = 3"). Values given out at random use `random.choice`. Variables the questionnaire leaves to the sample (panel source) stay as hidden questions with a to-do for the assignment. A derived variable whose logic fails the check is planned again before it is set aside.
2. **Checking the logic.** References to unknown questions or codes, and bases or terminates written in the notes but not programmed, are planned again with the problem stated.
3. **Building the XML.** It follows the house style: rows are named by punch code (`r98`, `r99`), scale columns are `c0`–`c10` or carry `value`, and the standard survey settings are applied, including `ss:disableBackButton` with the `ss`/`html` prefixes declared. Also:
   - a scale written high to low is labelled by code (`c5` has value 5);
   - a single-choice scale laid out across one table row in the Word file (`| 1=Very unlikely | … | 5=Very likely |`) is programmed as columns, and its terminates use those columns;
   - "(Please select one.)" or "Select all that apply." at the end of the wording goes in the `<comment>` under the question;
   - a ZIP code asked as a number is a 5-digit text box, so leading zeros are kept;
   - a variable written with a leading underscore ("_HID_FLAG") is named without it;
   - a condition on a question asked later in the survey would hide the question from everyone, so it is left off: the question is asked of everyone, with a to-do to confirm the base.
4. **Reviewing it.** A reviewer reads each question's instructions next to its XML and lists anything missing or wrong. Those questions are planned again and the XML rebuilt, for up to five rounds, re-reviewing only the questions that changed. A question that comes back unchanged twice is set aside.
5. **What stays open.** Anything still open, such as timers, custom layouts, sample-source logic and minimum quotas with no cap, becomes a to-do on the Decipher survey and a `PROGRAMMER TODO` comment in the XML. Notes that need no programming are not to-dos: bases that only mean "passed the screener", notes saying what not to do ("do not terminate non-owners"), Decipher defaults such as "answer every row", and notes for analysis after fieldwork.

**Quotas.** While the questions are planned, the sample and quota notes ("N=400, 50/50 gender, age nested within gender") become a quota plan: the overall total, the groups counted (conditions on answers or derived variables), and tables of cells with counts, percentages, or no limit. It is written to Decipher's `quota.xls` (a `defines` sheet and one sheet per check point). The survey checks each table right after the last answer it uses, and not before the end of the screener when screen-outs wait until then. quota.xls is uploaded with the survey and offered as a download. Programming warns when a table leaves answers that would be screened out at the quota check, or when the cells allow fewer completes than the total, and the Logic test counts completes that fit no cell. On the Overview tab, **Edit limits** changes the total and each cell; **Save limits** rebuilds the XML and quota.xls, and for a survey already in Decipher, **Apply limits in Decipher** sets them on the survey, live surveys included. Synthetic data follows the quota plan (nested tables on each question's totals) and uses its total as the sample size when none is asked for.

**MaxDiff and conjoint.** A MaxDiff (best-worst over a list of items) or choice-based conjoint question is recognised on import, with its items or attributes and levels, items or concepts per screen, screens, and None option. Its design is made on the **Designs** tab: **Generate design** (MaxDiff shows every item equally often in each version; conjoint balances each attribute's levels and never shows two identical concepts) or **Upload design (.xlsx)**. An upload is checked against the question (codes, levels, numbering, equal tasks per version) and explained row by row. The layout is in `docs/examples/maxdiff-design-example.xlsx` and `docs/examples/cbc-design-example.xlsx`, also linked on the tab. The survey gives each respondent a random design version and loops over its screens: MaxDiff as a Most/Least grid showing that screen's items (the same item can't be both), conjoint as a choice between concepts written from the design, plus None. Decipher stores the version (`vQ10`) and each screen's answers (`Q10_1best`, `Q20_3`). Scoring MaxDiff and estimating conjoint utilities is not built.

**Reviewing and editing the logic.** Each question in the questionnaire panel has Edit logic. It sets who sees the question (conditions on earlier questions or derived variables, joined by all or any), which answers terminate and whether immediately or as a flag, anchored and exclusive answers, randomized or A-Z order, required answers, number ranges and totals, minimum characters, and which rows show from an earlier question. A condition that uses grid rows, counts, or nested logic is changed in chat instead. Show in the file opens the part of the Word file the question was read from, with the question's wording marked. Questionnaires imported before this change have no stored file text until they are imported again.

**Finishing the survey.** The Decipher survey output has these tabs:
- **Overview:** Upload to Decipher, Keep XML only, Download XML and quota.xls, Preview survey, and the quota sheets with **Edit limits**.
- **Package:** upload the client's files together: the quota workbook (Decipher's quota.xls, .xlsx or .csv), the clarification log, a zip of images and videos, and the questionnaire. The quota tables are matched to the questions and programmed as they are, with anything unreadable listed to confirm; clarifications can be accepted, rejected or built; images are placed on their questions, and missing ones get a labelled placeholder. A ZIP code table becomes the ZIP lookup and fills the region or state it names. Creatives whose names point to one loop item ("Creator_51s.mp4" for "Creator video A (51 sec)") are shown on that item's questions. **Test and write them** produces a client summary PDF and an internal accuracy report from the plan and the generated tests.
- **To-dos:** what programming couldn't do, grouped by question, saying whether the planner left it or the reviewer found it. **Fix with AI** plans the chosen questions again with the to-dos as the problem, rebuilds the XML and has the reviewer check those questions; whatever it still finds stays on the list, and the chosen to-dos count as instructions from then on. Only question to-dos can be fixed this way. **Plan again** re-plans every question with the latest planner, reviewer and learned rules, for a questionnaire planned before an improvement: to-dos marked done stay done, changes asked for with Fix with AI stay instructions, and logic changed with Edit logic is planned again from the notes (`POST /api/projects/{id}/decipher/replan`). **Mark done** is for what was handled in Decipher or isn't needed; it removes the XML comment, and **Reopen** brings it back. Nothing is uploaded.
- **Requests:** ask the programmer for a special case in your own words, such as "At Q12, show 'Please pick up to 3 brands' if they choose more than 3, unless Other is one of them", "Always show Beta right after Alpha at Q13", or "Make the page background light grey and the Continue button dark blue". The programmer first writes checks from your words (scripted respondents and what must happen to each), then builds the request: with the planner's logic where it fits, and with custom Decipher code (exec, validate, attributes, piped text, CSS) where it doesn't. Then it tests the build against those checks and fixes what fails, up to three times. Each request shows its checks with Passed or Failed, its custom code, and anything it needs from you first (a file, a definition). The code stays in the survey through every rebuild, and the checks run again each time you open the tab. Custom code never runs in Quant OS: the checks evaluate it with a safe reader, and only Decipher runs it. **Check live**, once the survey is uploaded, takes each check's scripted respondent through the real test survey in a browser from the first page (so loops and code the offline checks can't run are tested too), and for look-and-feel requests opens the pages at desktop and phone size and reads the styles. Screenshots are kept. JavaScript is used only when you ask for behaviour CSS can't give, and is marked for review. You can also ask in chat once the survey is programmed, or click **Build** on a to-do. **Remove** takes a request and its code out.
- **Shared text:** wording repeated across the survey (an error message, "Prefer not to answer", a scale or brand list) is written once in the XML as a Decipher resource, so it is changed or translated in one place. It can be turned off on the Languages tab.
- **Languages:** the Decipher viewer's Languages tab adds the languages the survey also runs in. Export a sheet for translators in Decipher's own layout and import it back, use the project's questionnaire translation, or let AI draft what is missing for review. Translations go up as Decipher language files with every upload, a translation of wording that has since changed is never shown, and **Check live** takes the survey in that language on a desktop and a phone to find text still in English or pages too wide for a phone.
- **Question styles:** buttons, sliders, star ratings and card sorts are programmed when the questionnaire asks for them ("show as buttons", "slider", "card sort"), in Decipher versions this survey's compatibility level accepts. A grid too wide for phones gets a to-do suggesting a card sort.
- **Reporting setup:** the Reporting tab turns derived variables nothing in the survey uses into Decipher virtual questions (computed at download time, so they can be added after launch), offers the report plan's banners (age bands, nets) as virtual questions, and sets short reporting labels for the data file. The logic test runs every virtual question's code before upload.
- **Safe edits to a live survey:** before an update goes to a survey that is collecting data, the upload checks it against the live survey. Edits that would damage collected data (a question or answer removed, a question renamed, a code reused for a different answer) stop the upload; the box offers to repair them as a survey programmer would (keep the old question or answer, switched off; keep the old label and codes) or to upload anyway, and lists what respondents will see change, for the client.
- **Type-and-pick lists and lookups:** the Modules tab makes a long list (car models, cities, hundreds of brands) a box that suggests answers as the respondent types, and adds lookup tables: upload a CSV of ZIP code and region, and the survey sets a hidden region variable that quotas and conditions can use. A list that other questions use stays a full list, since the typed box stores text.
  The logic test simulates lookups, so region quotas are checked before launch, and pulled data has each type-and-pick question as a normal coded question (plus the text typed), ready for the tab plan.
- **Logic test:** 200 to 2,000 simulated respondents (400 by default) take the XML the way Decipher would, and their answers are checked against the questionnaire's own bases, terminates and derived groups. It shows the share whose path matched, each problem with the answers that caused it (including completes that fit no quota cell), and how many saw each question in the questionnaire and in the XML. Loops and select-all grids are listed as not checked. Nothing is sent to Decipher. **Run live respondents** (1 to 20) takes the uploaded test survey in a browser with random answers, loops included, and checks that the offline walk takes the same path and ends the same way for each one, with a screenshot of each last page.
- **Generated tests** (on the Logic test tab): respondents written from the plan check each least-fill or random value, each screen-out answer and each ZIP that screens out, offline or on the test survey, and 200 random respondents report where anyone got stuck and any assigned value nobody got. Reset the survey's data before launch: test completes count toward least-fill quotas.
- **Designs:** each MaxDiff and conjoint question's design, with Generate, Upload, Download design, and the example files.
- **Compare XML:** choose or paste another survey XML, such as a programmer's finished version, to line up each question side by side with the changed lines marked and the checks that differ. The other file is used for that comparison only and isn't saved.

`demo/Quant_OS_for_Decipher_Programmers.pdf` explains to programmers what to expect from a Word import, what Fix with AI can and can't do, and the quickest way to close each to-do.

**Learning to read questionnaires.** Questionnaires lay out questions, codes, and instructions in many different ways. When a part of a file fails the word-for-word check and the retry reads it correctly, the first mistake is written as a general reading rule (for example "copy inline piping directives inside an option exactly"). Changes people make to wording, types, answer lists, grid rows, or notes before programming become reading rules too. The importer receives the reading rules whose examples resemble the part of the file it is reading, so each questionnaire it reads improves the next. Reading rules never relax the rule to copy the file's words exactly.

**Learned rules page.** The Learned rules button in the sidebar lists every rule, both reading the file and programming logic. It shows the example the rule came from, what was read or planned against what was correct, and how often the rule was confirmed. A wrong rule can be switched off there.

**Learning from corrections.** After import, the questionnaire panel shows each question's planned logic in plain words, with to-dos to review. When the survey is programmed in Decipher, the approved questionnaire is compared with what the system planned. Each change to the logic is written as a general rule (for example "ASK BRANDS AWARE IN <question> means piping rows from that question's Yes column") and stored in `programming_lessons`. A rule seen again gains support. Later plans and reviews receive the rules whose example instructions resemble the notes being planned, plus the most-confirmed ones. Ticking off a to-do is not a correction. Projects with `learning_opt_out` teach nothing. `GET /api/learning/programming-lessons` lists the rules, and `PATCH /api/learning/programming-lessons/{id}` with `{"status": "disabled"}` switches one off. Only questionnaire instructions and logic are stored, never respondent data.

`app/engines/decipher_compare.py` scores a generated survey against a reference XML question by question: type, rows, columns, show-if, row piping, range, total, and shuffle.

**Ratings with a reason.** The thumbs up and thumbs down on an output both ask why: "What worked well?" or "What should be different?" (Skip sends the rating alone). At the next chat task, a reason is written up as a rule for the agent that made the output: a thumbs-down reason becomes a rule to change, and a thumbs-up reason becomes a rule to keep doing that, when it names a practice. Rules start in their project and are listed on the Learned rules page.

**Measuring quality.** `python scripts/benchmark.py` (from `backend/`) imports, plans, and scores each survey listed in `benchmarks.local.json` against its programmer-built XML. The reference can be a whole survey or a survey body copied out of Decipher without its `<survey>` element; shared lists (`<insert source=…>`) are expanded, and text kept in a resource file (`${res.…}`) is not scored because it isn't in the XML. It saves the run to `benchmark_results/` and compares it with the previous run, and fails when a survey drops more than 2 points. A survey that fails is reported and the others still run. Each run also keeps the XML it built (`xml/`) and lists every check it missed and every open to-do, so a low score can be traced. Use `--config` and `--results` to keep a second set of surveys apart, for example `benchmarks.gbk.local.json`. Copy `benchmarks.example.json` to start the list. Both the list and the results (`benchmark_results*/`) stay out of git because they hold client files. On 25 November 2026 a set of 10 Word questionnaires matched their programmers' XML at 89.2% on average. Most of what's left is the programmer departing from the file (98/99 recodes, typo fixes in conditions, unrequested shuffles, a newer version of the file), so 100% against a reference is not the goal. The Progress tab of the Learned rules page charts import retries and the corrections people make before programming, over time.

**Long tasks.** Imports and plans report progress ("Read 3 of 7 parts of the file"). Cancel stops a task at its next step. Model answers are kept for 14 days under `storage/cache/model_calls`, so sending the same request again reuses the parts that already finished. Set `MODEL_CALL_CACHE=false` to turn this off.

**When the request was read the wrong way.** Under the latest reply, "Done as: ... · Not this?" offers the other likely readings, such as editing the current questionnaire or just answering. Choosing one runs the same message again that way.

### Datasets: which data tables, analysis and reports use

A project can hold several datasets: synthetic respondents, Decipher pulls, uploaded `.sav` files, and the cleaned or weighted versions made from them. The **dataset menu** under the project name lists them newest first, each with where it came from (**Synthetic**, **Decipher pull**, **Uploaded**), its row count and when it was made. The one chosen there is used for crosstabs, tab books, analysis and reports; only a dataset of that project can be chosen.

- **Report plan:** the plan shows which dataset it was fitted to. When the project has since switched to another one, it says so; **Update with data** refits it, and **Generate report** refits it first.
- **Synthetic data in a deck:** when the report's data is synthetic, the title slide's subtitle, the approach slide and every chart's base note say so, so a slide copied out of the deck still does.
- **A request the data can't answer:** when a crosstab or analysis names something that isn't in the data, the reply says which part couldn't be matched. When the question was asked once per item in a loop, it names the columns that exist (`Q10_1`, `Q10_2`…). With no dataset at all, it says how to add one.

### Weighting: census targets and a rim weight

Open the **Weighting** tab (beside Live quality), or ask in chat, for example "propose census weighting targets for US adults 18 to 65".

1. **Pick the variables.** The tab suggests one age, one gender, and one region question from the dataset, with each answer's sample share. Add or remove variables as needed.
2. **Research the targets.** "Research census targets" asks the research model to search official statistics (a national census, a statistics office, or the American Community Survey) with web search. It then maps the figures onto the survey's own answer codes, merging codes where the published figures can't separate them. Every target lists its sources. A reference whose URL did not come back from the search is marked "Not confirmed, check it". `MODEL_RESEARCH` picks the model (default `gpt-6.1-sol`, which uses OpenAI web search and `OPENAI_API_KEY`; a Claude id such as `claude-opus-5-5` uses Claude web search and `ANTHROPIC_API_KEY`); `RESEARCH_MAX_SEARCHES` limits the searches per run (default 8). It usually takes one to two minutes.
3. **Accept or change them.** Type over any target, or choose "Enter targets myself" to start from blanks. Each variable's targets must add up to 100%. Answers with no published figure, such as "prefer not to say", can be left out; those respondents keep their own share.
4. **Build the weight.** Raking adjusts each respondent's weight one variable at a time until every target is met, keeping weights between the caps (0.3 to 3 by default, relative to an average of 1). The result shows efficiency, effective base, design effect, the weight range, and target against weighted share for every category. If the caps stop a target from being reached, it says by how much.

Building writes a new dataset version with a `QOS_WEIGHT` column and makes it the project weight. From then on, crosstabs, tab books, tab specs, and reports are weighted, with significance tested on the effective base. Untick "Use QOS_WEIGHT" in the tab, or say "unweighted" in a request, for unweighted tables. A weight named in the request or in a saved tab spec takes precedence. Planned analyses (regression, segmentation, and so on) do not use the weight yet. If the dataset changes after the weight is built, for example when cleaning drops respondents, the tab asks you to rebuild it.

### Fieldwork: data straight from Decipher

Open the **Fieldwork** tab (beside Live quality). It pulls the project's Decipher survey, or any survey whose path you enter (such as `selfserve/123/456789`), using `DECIPHER_API_KEY`. Every call only reads; nothing in Decipher changes.

- **When it pulls:** on **Pull now**, or on a schedule (off, every 15 or 30 minutes, hourly, every 4 hours, or daily). Scheduled pulls run inside the backend, so only while it's running.
- **What it shows,** worked out in code from every respondent, partials included:
  - completes against the target, with starts, terminates and over-quotas;
  - incidence: completes and over-quotas as a share of everyone who passed or was stopped by the screener;
  - median interview length and the middle half, from Decipher's `qtime`;
  - drop-off rate, and where people stop: the question Decipher records each partial was on (`_v2_last_<label>`), or the question after their last answer;
  - quota fill for Decipher's own quota cells, and for cells you define on answers (a variable, the codes that count, and a target);
  - completes by day.
- **Targets** come from the project's proposal (completes per market × markets, incidence, interview length). Enter your own on the tab to override them.
- **Checks** on every pull: length over 120% or under 60% of costed, incidence under 80% of costed, drop-off over 20%, one question holding a quarter or more of drop-outs, a question no complete answered, one coded answer given by everyone, and quota cells over target or still empty.
- **First-completes check:** runs once, automatically, on the first pull that reaches the chosen number of completes (50 by default) and stays on the tab.
- **Data:** when the number of completes changes, the completes are downloaded as SPSS and loaded like an uploaded .sav, with the Live quality `LQ_` flags added. The pull becomes the active dataset only when the active one is an earlier pull, so a cleaned or weighted version is never replaced. A manual pull also updates the report plan's data stage; scheduled pulls don't.

### Study tools: tracking waves, languages, segments

Open the **Study tools** tab.
- **Tracking:** **Next wave** makes a new project with the questionnaire (and its planned logic), tab spec, weighting setup and report plan, but no data. **Wave changes** marks the questionnaire changes that break trend comparability: type, wording, answers, grid rows and base. **Trend tables** test each wave against the one before at 95%, weighted when a wave has a project weight.
- **Languages:** translates what respondents see, keeping brand names, codes and piping as written. A reviewer edits and signs off each language; when the questionnaire changes, only the changed text is translated again and the language needs review. Each language exports to Word or PDF, or builds as its own survey XML.
- **Segments:** compares K-means solutions on separation, stability and smallest segment, recommends one, names the segments from what sets them apart, adds `SEG_<k>` to the data as a new dataset version, and gives an Excel typing tool that classifies new respondents from a few questions. **Program in survey** puts the same typing tool into the Decipher survey as a hidden segment question (`hSEG`), so quotas and routing can use each respondent's segment while they take it; a client's own weights sheet (one column per segment and a Constant row) can be added in the Modules tab instead.

### Project tab: proposal, client sign-off, data delivery

Open the **Project** tab.
- **Proposal:** pre-filled from the brief, questionnaire and Prolific quote. A rate card turns it into tasks, hours, a price and a timeline. It exports to Word, and **Client accepted** locks it and writes the study plan (sample, length, incidence, markets, milestones) into the project. Fieldwork uses the proposal's numbers as its targets.
- **Client sign-off:** requests, comments and decisions for the questionnaire, test link, tab spec and report, each tied to the version reviewed. A newer version after sign-off shows that it needs signing off again.
- **Data delivery:** scans the data for personal details, then writes an SPSS or CSV file with direct identifiers removed, linkage ids dropped unless kept on purpose, and text answers redacted. Each delivery is logged with its recipient, purpose, what was removed and the file's SHA-256. Connectors only send respondent-level files that came from a delivery.

## Known limits

- Unweighted crosstabs use a two-tailed unpooled z-test within each banner group, not against Total and not across groups. Uppercase letters are 95% and lowercase letters are 90%. A column below the table minimum base is marked `.`. Newly generated plans use 20 as that minimum and flag bases of 20–29 as `*low base`. Mean rows use a Welch t-test. Weighted tables test the weighted percentages and means against each column's effective base (sum of weights squared over the sum of squared weights), and the tab book's base line shows the unweighted, weighted, and effective bases. The tab book's cover note states the settings the tables were actually tested with.
- Tab specs export as an analyst plan with Overview, Banner specs, Table plan, Derived variables, and Not tabbed. Chat asks the validator to write that plan from the dataset profile. A column with no data, a text field, and an admin field stay on Not tabbed. A multiple-response table records the punch code that is in the data. A base that matches nobody is saved as All. The spec is not stored when a table would still be empty after two corrections. Download Excel on the tab spec writes that workbook, with the same navy headers, column widths, and orange low-base rows as the example plan. The editor shows those table-plan columns. An older nine-sheet workbook still imports. A base cell that is not `All` or a code comparison blocks that table until it is confirmed. Asking chat to generate cross-tabs from that spec runs the latest saved plan against the active dataset and writes a workbook in the example crosstab layout: a table of contents and one stacked sheet, each question crossed by one banner. The panel lists those tables and loads the one you select. A named `row by banner` request still runs one table. Open ends and unconfirmed bases are recorded as exceptions and the other tables still run.
- Questionnaire DOCX and PDF exports keep programming notes in blue, separate from respondent text. Coding workbooks write numeric punches on `Coded_Data` and formula counts on `Codeframe_{variable}`.
- Survey media: the survey panel's **Media** tab adds an image, audio or video to a question, in its text, its instruction, or beside one answer or grid column, before or after the words, with a description and an optional largest width. Files can be PNG, JPG, GIF, SVG or MP3, which are the only types Decipher's static folder takes. Video comes from a link: YouTube, Vimeo, or a hosted MP4 or WebM. Adding or removing media rebuilds the XML. Files go to the survey's static folder when it is uploaded and are referred to as `[rel file]`. Players (video, audio, YouTube or Vimeo frames) are written in CDATA, because Decipher refuses those tags in question text (`/api/projects/{id}/media`, `/media/link`).
- Decipher programming compiles the saved questionnaire into importable survey XML, with quotas in quota.xls. The survey preview treats a loop as one step (synthetic data asks it once per item, named `Q10_1`, `Q10_2`… as Decipher stores them), a rank is Decipher's rank sort (tap or drag; plain drop-downs when the notes ask, and a hidden `LABEL_RANK` list with 0 for unranked items when they ask for zeros), and a date is a text box checked for a real date in the plan's format and range (Decipher has no date picker). When `DECIPHER_API_KEY` is set, programming prepares the XML and shows where it would go (a new survey, or a new version of the survey on that path). Nothing is sent until Upload to Decipher is pressed or the chat answers yes. Then the XML is uploaded to `https://selfserve.decipherinc.com/api/v1`: the first upload creates a survey, and a later one replaces `survey.xml` on the same path. The open link is `https://selfserve.decipherinc.com/survey/{path}`. If Decipher rejects the file, the programmer corrects the structure Decipher named and uploads again: a required survey attribute, a tag that cannot sit inside its parent, or an attribute Decipher names on a tag. Question text, option codes, and routing stay as written. When those fixed rules cannot help and an AI model is set up, the model reads Decipher's errors and proposes small find-and-replace edits to the XML (each applied only when its text occurs once and the XML stays well-formed), and the survey is uploaded again, at most twice. If Decipher still refuses, the error is reported, the XML already corrected is kept, and the Overview shows a **Fix with AI** box: Decipher's errors, what the AI asked for, a note box, and files (a missing file Decipher named, a library, a spec). Text files and the note go to the model; with the box ticked, the files are also put in the survey folder before survey.xml (`POST /api/projects/{id}/decipher/ai-fix`). The key is sent as `x-apikey` and stays on the server. A blank key still only saves the XML for download. Live surveys are not overwritten. Preview survey walks that XML one question at a time, including the `cond`, `term`, and `goto` logic in the file. Programmer notes are XML comments, not `note` elements, and the survey sets `delphi="1"`. A condition this preview cannot read stops the walk instead of being guessed, and `<validate>` Python is not executed.
- A Prolific sample price uses `PROLIFIC_API_KEY` from the server. The panel shows the audience, planned quota cells, eligibility, reward, total, and balance. The model does not type the price. Publishing locks that total only after the user confirms it, and only when the Decipher survey URL exists, the balance covers the new total, and screen-out pay is accepted. Pause, resume, and stop stay on that panel. Other panel vendors are not connected.
- Unknown Excel tab-spec layouts are previewed and blocked when the mapping is ambiguous.
- MaxDiff and conjoint are designed and programmed, but their analysis (scores, utilities) is refused. The logic test checks each exercise's XML against its stored design (every version and task), synthetic data answers each task as Decipher stores it (version, best and worst item codes, concept or 99), and the studio preview shows design version 1's tasks.
- Renaming and deleting a project: the pencil beside the project name renames it in place (Enter saves, Esc cancels). The name is trimmed, may not be blank and is at most 200 characters (`PATCH /api/projects/{id}` with `{"name": ...}`). The bin beside it asks first, naming the project and saying it cannot be undone; then the project list opens again. Deleting (`DELETE /api/projects/{id}?confirm=true`) removes its chat, files, artifacts and their versions, datasets, learning records, provenance, connector actions, and stored model calls. Rules already learned across projects are kept. Renaming does not change the survey id of a live-tracked survey.
- Questionnaire drafting, importing, Decipher logic planning, and the program review use the models set in `MODEL_QUESTIONNAIRE` and `MODEL_VALIDATOR`. When a provider fails (no credit, rate limit, outage), the call is retried once on the other provider's backup model (`MODEL_BACKUP_OPENAI`, `MODEL_BACKUP_ANTHROPIC`) and the reply says so; `MODEL_BACKUP_ENABLED=false` turns this off. Claude calls stream, send a JSON schema with nested conditions unrolled to two levels (or put it in the instructions when Claude cannot compile a large schema), validate the answer in code, and fall back to another Claude model on a refusal. Routing and analysis still call the OpenAI Agents SDK. An uploaded DOCX, PDF, TXT, or Markdown file in the project is included as study material, and Word tables are part of that text. Open-end classification and codeframe proposals call Claude only when `MODEL_CODING` starts with `claude`. Coding and synthetic-data calls never share conversation history, whichever provider serves them: each coding batch carries the codeframe (every code's id, label and definition) and its own rows. Numeric results do not use a model.
- While a task is running, the chat keeps the user’s message on screen and lists the real stage messages (for example “Drafting the instrument”), with a clock on the current stage. The open artifact stays in the panel and shows that same stage.
- The questionnaire editor adds, deletes, and reorders questions and options, and autosaves through the revision API. The tab-spec grid sorts, copies, inserts, and deletes rows. A duplicate table id or an unknown banner is blocked.
- Asking for a chart of the latest table runs a generated script in the sandbox and records a job. The chat does not accept arbitrary Python inside the API process.
- Chat routing reads the saved artifacts, the active dataset's variable names, and the previous turn, then asks the orchestrator model which specialist should run. A Decipher request, a pasted study brief, and MaxDiff or conjoint do not use that call. Pricing or buying a panel sample, including a later “launch it” on that quote, is the sample specialist. A pasted brief that also mentions sample stays a questionnaire. When the route call cannot run, keyword rules choose the specialist.
- An analysis request starts with a plan. The analysis model reads the dataset profile (names, labels, missing counts, and value labels) and writes one step or several, such as imputation, a top-2 box, the segmentation procedure the data needs, a segment profile, and a summary. K-means, PAM with Gower distance, hierarchical clustering, DBSCAN, a Gaussian mixture, and spectral clustering all run. A procedure the registry does not implement is written as a Python script, checked, and run in the sandbox. If a required choice is missing, chat asks before that script runs. A failed script is rewritten once. A `compute` function stored on the plan still runs. MaxDiff and conjoint are refused. That plan runs as `analysis.py` in the sandbox. The results panel downloads the plan, the script, and the workbook. The model does not see respondent rows and does not type the statistics. The default `python:3.12-slim` image has no scientific libraries, so those jobs use the app interpreter with the API key removed.
- A codeframe can be imported from CSV, JSON, or a simple workbook, or proposed from sample responses. Without an API key the proposal uses keyword themes and is stored for review. Coding still accepts only ids on the approved frame.
- Asking which respondents look like fraud runs the data-cleaning specialist. It checks speeding when a duration field exists, straight-lining and patterned grids, checkbox flatlines, exact and near-duplicate interviews, duplicate ids, attention checks, item nonresponse, age outside 0–120, and open-end gibberish, duplicates, and very short explanations. Counts are computed in Python. The model sees only open ends those rules left undecided, and only when a coding-model key is set. Without that key the recommendation still finishes and those rows stay in review. The original SPSS file is not changed. The panel shows the counts and the workbook. A later request to apply the removals writes a new dataset copy, drops only the remove rows, and leaves review rows and the uploaded file in place.
- Job traces are off unless the project `store_traces` setting is turned on. Prompt text is then kept on the job row.
- Docker Desktop that is installed but not running is treated as unavailable. Those jobs use the labelled subprocess fallback.
- Playwright is `npm run test:e2e`. It starts the Vite app and checks the project shell.
- The validator checks schemas, bases, claim bindings, and export files. It authors the executable tab spec and does not edit computed cells. It does not ask a model to repair numbers. A narrative number that is not one of the computed claims is rejected.

## Build specification

# Survey Research Agent Studio — AI-IDE Build Specification

The markdown files below are the product specification. The runnable app is `backend/` and `frontend/`.

## Files and reading order

1. **PRD.md** — Product behavior, user journeys, functional/nonfunctional requirements, boundaries and done criteria.
2. **ARCHITECTURE.md** — Technology stack, agents, state machine, persistent chat memory, storage, sandbox, APIs, model routing.
3. **DATA_CONTRACTS.md** — Canonical data schemas and statistical semantics for questionnaire, table specification, tables, analysis and OE coding.
4. **AGENT_GUIDELINES.md** — Specialized agent contracts, tool boundaries, conversation/validation rules.
5. **PLANNING.md** — Implementation phases, dependency order, risks and evidence of completion.
6. **TASK.md** — Granular build checklist and final acceptance criteria.
7. **TEST_PLAN.md** — Golden datasets, correctness checks, agent evaluations and full workflows.

## Suggested instruction to paste into AI coding IDE

> Build the complete local Survey Research Agent Studio according to the seven Markdown specifications in this folder. Read README.md, PRD.md, ARCHITECTURE.md, DATA_CONTRACTS.md, AGENT_GUIDELINES.md, TEST_PLAN.md, and TASK.md before implementation. Work phase-by-phase (P0–P8), prioritizing runnable end-to-end flows over placeholder UIs. Use Python FastAPI, React/Vite/TypeScript, SQLite, OpenAI Agents SDK and OpenAI Responses API. Implement actual SPSS-based calculations in deterministic Python rather than asking an LLM for numbers. Use a clean minimal UI with a central persistent chat and right-hand editable artifact panel. Implement each phase, test it, fix defects, and only then check TASK.md items. Do not claim unsupported survey methodologies, arbitrary tab-spec imports, statistical methods, or sandbox execution work when they do not. Use my local OPENAI_API_KEY in backend .env; never expose it to the browser. Avoid production/cloud infrastructure. Start coding P0 and P1 immediately and continue through the phases.

## Core design decisions

- **Single local integrated application**, not microservices.
- **One persistent project chat** in which questionnaire, tab spec, computed tabs, model results and coding are linked by versioned references.
- **LLMs specialize in planning, wording, interpreting and classifying; numerical statistics are calculated by Python.**
- **Questionnaires, tab specs, codeframes and report narrative are editable** through both chat and the right-side workspace.
- **Validator must pass** before the system announces a task successfully completed.
- **MaxDiff and conjoint excluded** from the advanced analysis system.
- **Unknown external Excel tab specs:** try to normalize and ask the user to confirm ambiguous mappings; do not invent behavior.
- **Model routing configurable**, with capable flagship reasoning model for difficult methods and a capable bulk model for OE classification. Actual model access is probed at startup.

## Scope notes

This is not a deployed app, nor does it include a supplied OpenAI key. The coding IDE will create the project source, install dependencies, generate local test data, implement APIs and UI, and produce runnable exports. SPSS support and some complex inferential methods may require method-specific assumptions; validation and explicit warnings are mandatory.

## Documentation references

Official docs used for technology choices (verify versions during build):
- https://developers.openai.com/api/docs/models
- https://openai.github.io/openai-agents-python/
- https://openai.github.io/openai-agents-python/sessions/
- https://developers.openai.com/api/docs/guides/structured-outputs
