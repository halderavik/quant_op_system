# User guide source

Builds `demo/Quant_OS_User_Guide.pdf`: a screen-by-screen guide with numbered highlights.

| File | What it does |
|---|---|
| `shots.mjs` | Every screenshot: which project to open, the clicks to reach the screen, and the controls to highlight (numbered in order). |
| `capture.mjs` | Opens the app in a headless browser, takes each screenshot, and records the highlight boxes. Before each shot it hides every project except the demo ones, and any row that names a client study. |
| `annotate.py` | Draws the numbered orange highlights. |
| `guide.py` | Lays out the PDF. Each figure's numbered key must match the order of that shot's marks in `shots.mjs`. Uses the logos in `../capabilities_src`. |

## Rebuild

Start the backend (port 8000) and frontend (port 5173), then from this folder:

```powershell
$out = "$env:TEMP\quant_os_guide"
$env:GUIDE_REFERENCE = "$out\brewco_edited.xml"   # an edited copy of the guide project's XML, for Compare XML
node capture.mjs "$out\raw"
uv run --no-project --with pillow python annotate.py "$out\raw" "$out\annotated"
uv run --no-project --with reportlab --with svglib --with pillow python guide.py "$out\annotated" ..\Quant_OS_User_Guide.pdf
```

`node capture.mjs <dir> <shot id> ...` re-takes only the named shots.

## Projects it uses

- **Demo – Backup**: the full BrewCo study.
- **User guide – BrewCo**: the BrewCo questionnaire imported from Word and programmed. It shows the programming logic, **Show in the file**, and the To-dos, Logic test and Compare XML tabs. Don't upload it to Decipher.
- **BrewCo Live Quality Check**: Live quality, the Quality dashboard, and Fieldwork (its test survey's data pulled from Decipher, with targets and two quota cells set).
- **Weighting check**: the Weighting tab.
- **Tracker check W1 – Wave 2**: Study tools (tracking, languages, segments).
- **Business tools check**: the Project tab (an accepted proposal, a signed-off questionnaire, and a delivery of a dataset with made-up personal details).

Never add a client project to `SAFE_PROJECTS` in `capture.mjs`, and add any new client name to the filter there.
