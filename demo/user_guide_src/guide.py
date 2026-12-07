"""Build the Quant OS user guide PDF from the annotated screenshots.

Usage:
    uv run --no-project --with reportlab --with svglib --with pillow python guide.py <annotated_dir> <output.pdf>

The screenshots come from capture.mjs and annotate.py. Each figure's numbered key
below must match the order of that shot's marks in shots.mjs.
"""

import sys
from pathlib import Path

from PIL import Image as PILImage
from reportlab.graphics import renderPDF
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Frame,
    Image,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from svglib.svglib import svg2rlg

SHOTS = Path(sys.argv[1])
OUT = Path(sys.argv[2])
ASSETS = Path(__file__).resolve().parent.parent / "capabilities_src"

pdfmetrics.registerFont(TTFont("Sans", "C:/Windows/Fonts/segoeui.ttf"))
pdfmetrics.registerFont(TTFont("Sans-Bold", "C:/Windows/Fonts/segoeuib.ttf"))
pdfmetrics.registerFont(TTFont("Mono", "C:/Windows/Fonts/consola.ttf"))
pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-Bold", italic="Sans", boldItalic="Sans-Bold")

NAVY = colors.HexColor("#0c1640")
BLUE = colors.HexColor("#1f6892")
TEAL = colors.HexColor("#0f5f58")
TEAL_SOFT = colors.HexColor("#e3f1ee")
BLUE_SOFT = colors.HexColor("#e8f0f6")
ORANGE = colors.HexColor("#e8590c")
INK = colors.HexColor("#1b1f24")
INK2 = colors.HexColor("#4a525b")
LINE = colors.HexColor("#d5dade")
SUNKEN = colors.HexColor("#f4f6f7")

PAGE_W, PAGE_H = letter
MARGIN = 0.75 * inch
CONTENT_W = PAGE_W - 2 * MARGIN

body = ParagraphStyle("body", fontName="Sans", fontSize=9.6, leading=13.8, textColor=INK, spaceAfter=5)
lead = ParagraphStyle("lead", parent=body, fontSize=11, leading=16, textColor=INK2, spaceAfter=8)
h1 = ParagraphStyle("h1", fontName="Sans-Bold", fontSize=20, leading=25, textColor=NAVY, spaceAfter=6)
h2 = ParagraphStyle("h2", fontName="Sans-Bold", fontSize=13, leading=17, textColor=NAVY, spaceBefore=10, spaceAfter=4)
kicker = ParagraphStyle("kicker", fontName="Sans-Bold", fontSize=8.5, leading=11, textColor=TEAL, spaceAfter=3)
bullet = ParagraphStyle("bullet", parent=body, leftIndent=12, bulletIndent=0, spaceAfter=2.5)
key_text = ParagraphStyle("key", parent=body, fontSize=9, leading=12.6, spaceAfter=0)
key_num = ParagraphStyle("keyn", fontName="Sans-Bold", fontSize=8.5, leading=10, textColor=colors.white, alignment=1)
prompt = ParagraphStyle("prompt", fontName="Mono", fontSize=8.6, leading=12, textColor=NAVY, spaceAfter=0)
small = ParagraphStyle("small", parent=body, fontSize=8.4, leading=11.5, textColor=INK2)


def logo(name: str, width: float):
    drawing = svg2rlg(str(ASSETS / name))
    scale = width / drawing.width
    drawing.scale(scale, scale)
    drawing.width *= scale
    drawing.height *= scale
    return drawing


FULL_LOGO = logo("logo_full.svg", 3.0 * inch)
MARK = logo("logo_mark.svg", 0.28 * inch)


def wordmark(canvas, text: str, x: float, y: float, size: float, spacing: float) -> None:
    canvas.setFont("Sans-Bold", size)
    canvas.setFillColor(NAVY)
    for char in text:
        canvas.drawString(x, y, char)
        x += pdfmetrics.stringWidth(char, "Sans-Bold", size) + spacing


def cover(canvas, _doc) -> None:
    canvas.saveState()
    renderPDF.draw(FULL_LOGO, canvas, MARGIN - 4, PAGE_H - 2.9 * inch)
    wordmark(canvas, "QUANT OS", MARGIN + 2, PAGE_H - 3.4 * inch, 20, 6.5)
    canvas.setFillColor(NAVY)
    canvas.setFont("Sans-Bold", 34)
    canvas.drawString(MARGIN, PAGE_H - 4.8 * inch, "Using Quant OS")
    canvas.setFont("Sans", 15)
    canvas.setFillColor(INK2)
    canvas.drawString(MARGIN, PAGE_H - 5.2 * inch, "A screen-by-screen guide to every part of the workspace,")
    canvas.drawString(MARGIN, PAGE_H - 5.48 * inch, "from the first brief to the client deck.")
    canvas.setFillColor(TEAL)
    canvas.rect(MARGIN, PAGE_H - 5.85 * inch, 1.1 * inch, 5, fill=1, stroke=0)
    canvas.setFillColor(BLUE)
    canvas.rect(MARGIN + 1.1 * inch, PAGE_H - 5.85 * inch, 0.45 * inch, 5, fill=1, stroke=0)
    canvas.setStrokeColor(LINE)
    canvas.line(MARGIN, 1.15 * inch, PAGE_W - MARGIN, 1.15 * inch)
    canvas.setFont("Sans-Bold", 10)
    canvas.setFillColor(NAVY)
    canvas.drawString(MARGIN, 0.85 * inch, "b3 Intelligence")
    canvas.setFont("Sans", 10)
    canvas.setFillColor(INK2)
    canvas.drawRightString(PAGE_W - MARGIN, 0.85 * inch, "User guide  ·  November 2026")
    canvas.restoreState()


def inner(canvas, doc) -> None:
    canvas.saveState()
    renderPDF.draw(MARK, canvas, MARGIN, PAGE_H - 0.66 * inch)
    wordmark(canvas, "QUANT OS", MARGIN + 0.4 * inch, PAGE_H - 0.58 * inch, 9, 2.4)
    canvas.setFont("Sans", 8.5)
    canvas.setFillColor(INK2)
    canvas.drawRightString(PAGE_W - MARGIN, PAGE_H - 0.58 * inch, "User guide")
    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.6)
    canvas.line(MARGIN, PAGE_H - 0.76 * inch, PAGE_W - MARGIN, PAGE_H - 0.76 * inch)
    canvas.line(MARGIN, 0.66 * inch, PAGE_W - MARGIN, 0.66 * inch)
    canvas.drawString(MARGIN, 0.46 * inch, "b3 Intelligence")
    canvas.drawRightString(PAGE_W - MARGIN, 0.46 * inch, str(doc.page))
    canvas.restoreState()


def bullets(items: list[str]) -> list[Paragraph]:
    return [Paragraph(text, bullet, bulletText="•") for text in items]


def steps(items: list[str]) -> list[Paragraph]:
    return [Paragraph(text, bullet, bulletText=f"{i}.") for i, text in enumerate(items, start=1)]


def prompts(lines: list[str]) -> Table:
    """Example chat prompts in a shaded box."""
    rows = [[Paragraph(line.replace("&", "&amp;").replace("<", "&lt;"), prompt)] for line in lines]
    table = Table(rows, colWidths=[CONTENT_W])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), BLUE_SOFT),
                ("LINEBEFORE", (0, 0), (0, -1), 3, BLUE),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def tip(text: str) -> Table:
    table = Table([[Paragraph(text, ParagraphStyle("t", parent=body, spaceAfter=0))]], colWidths=[CONTENT_W])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), TEAL_SOFT),
                ("LINEBEFORE", (0, 0), (0, -1), 3, TEAL),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return table


def figure(shot: str, title: str, keys: list[str], crop: float = 1.0, width: float = CONTENT_W) -> KeepTogether:
    """A screenshot with its numbered key. ``crop`` keeps the top fraction of a tall shot."""
    path = SHOTS / f"{shot}.png"
    with PILImage.open(path) as image:
        w, h = image.size
        if crop < 1.0:
            cropped = SHOTS / f"{shot}__crop.png"
            image.crop((0, 0, w, int(h * crop))).save(cropped)
            path, h = cropped, int(h * crop)
    # Reason: a tall screenshot plus its key must fit one page, or the key is stranded.
    max_height = (5.9 if keys else 7.4) * inch - 0.16 * inch * len(keys)
    if width * h / w > max_height:
        width = max_height * w / h
    picture = Image(str(path), width=width, height=width * h / w)
    framed = Table([[picture]], colWidths=[width])
    framed.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    parts = [Paragraph(title, ParagraphStyle("ft", parent=h2, fontSize=11.5, spaceBefore=6)), framed, Spacer(1, 6)]
    if keys:
        rows = [[Paragraph(str(i), key_num), Paragraph(text, key_text)] for i, text in enumerate(keys, start=1)]
        table = Table(rows, colWidths=[0.24 * inch, CONTENT_W - 0.34 * inch])
        style = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (0, -1), 0),
            ("RIGHTPADDING", (0, 0), (0, -1), 0),
            ("LEFTPADDING", (1, 0), (1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 1.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
        ]
        for i in range(len(rows)):
            style.append(("BACKGROUND", (0, i), (0, i), ORANGE))
        table.setStyle(TableStyle(style))
        parts.append(table)
    parts.append(Spacer(1, 10))
    return KeepTogether(parts)


def chapter(number: str, title: str, intro: str) -> list:
    return [
        CondPageBreak(4 * inch),
        Paragraph(f"PART {number}", kicker),
        Paragraph(title, h1),
        Paragraph(intro, lead),
    ]


story: list = [NextPageTemplate("inner"), PageBreak()]

# ---------------------------------------------------------------- contents
story += [
    Paragraph("CONTENTS", kicker),
    Paragraph("What's in this guide", h1),
    Paragraph(
        "Quant OS is a research workspace. You ask for things in plain words in a project's chat, specialist agents "
        "do the work, and every result appears as an output you can open, edit and download. This guide walks "
        "through each screen. The numbered orange marks on each screenshot match the numbered notes under it.",
        lead,
    ),
    *bullets(
        [
            "<b>Part 1, Getting around:</b> projects, the chat, the workspace and its outputs, themes.",
            "<b>Part 2, Survey design:</b> the questionnaire, programming logic, survey preview, and the Decipher survey with its To-dos, Requests, Logic test, Languages, Reporting, Modules and Compare XML tabs.",
            "<b>Part 3, Fieldwork and data:</b> Prolific sample, synthetic respondents, live bot and fraud detection, the Quality dashboard, Fieldwork (data pulled from Decipher, quotas, incidence, length and drop-off), and data cleaning.",
            "<b>Part 4, Tables and weighting:</b> crosstabs, the tab spec, the tab book, and weighting to census targets.",
            "<b>Part 5, Analysis and reporting:</b> advanced analysis, open-end coding, the report plan and the client deck.",
            "<b>Part 6, Study tools:</b> tracking waves, questionnaire languages, and segmentation.",
            "<b>Part 7, Project and client:</b> the proposal, client sign-off, and data deliveries with personal details removed.",
            "<b>Part 8, Around the app:</b> connectors to Drive, Slack and Microsoft 365, learned rules, and feedback.",
            "<b>Part 9, Quick reference:</b> example requests, and what always waits for your approval.",
        ]
    ),
    Spacer(1, 8),
    tip(
        "<b>Three rules hold everywhere.</b> Every number is computed in code, not written by a language model. "
        "Everything a model drafts can be edited by you. And anything that spends money, changes Decipher, or "
        "sends something outside Quant OS waits for you to approve it."
    ),
    Paragraph(
        "The screenshots use the BrewCo coffee machine demo study. Other projects are hidden from the project list.",
        small,
    ),
]

# ---------------------------------------------------------------- part 1
story += chapter(
    "1",
    "Getting around",
    "The screen has three parts: your projects on the left, the project's chat in the middle, and the workspace "
    "on the right where results appear.",
)
story += [
    figure(
        "home",
        "The workspace at a glance",
        [
            "<b>Projects.</b> Each study is a project. Click one to open it; its chat, data and outputs come with it.",
            "<b>Message box.</b> Ask for anything in plain words, such as a questionnaire, a table, an analysis or a deck. Press Enter to send, or Shift+Enter for a new line.",
            "<b>Attach file.</b> Add a brief, a Word or PDF questionnaire, an SPSS (.sav) dataset, an Excel tab spec or a codeframe. A .sav becomes the project's active dataset.",
            "<b>Workspace tabs.</b> <b>Outputs</b> lists everything made in the project; <b>Viewer</b> shows the one you opened; <b>Live quality</b>, <b>Fieldwork</b>, <b>Weighting</b>, <b>Study tools</b> and <b>Project</b> are working panels.",
            "<b>Outputs.</b> Every result, grouped by stage. Click a card to open it.",
        ],
    ),
    figure(
        "rail",
        "The projects panel",
        [
            "<b>New project.</b> Type a name and press + to create a project.",
            "<b>Hide projects panel</b> gives the chat and workspace more room. <b>Show projects panel</b>, at the top left of the chat, brings it back.",
            "<b>Dataset menu.</b> The dataset that tables, analysis and reports use, with where it came from (Synthetic, Decipher pull or Uploaded), its rows and variables. Choose another one here; uploading a .sav, a Decipher pull, cleaning or weighting adds one.",
            "<b>Variables.</b> Search the dataset's variables by name or label, to find the right one for a request.",
            "<b>Quality dashboard:</b> live bot and fraud results across all your tracked surveys (Part 3).",
            "<b>Connectors:</b> Google Drive, Slack, Microsoft 365 or any MCP server (Part 7). The badge shows how many are on.",
            "<b>Learned rules:</b> what Quant OS has learned from corrections (Part 7).",
            "<b>Theme:</b> switch between light, dark and your system setting.",
        ],
    ),
    figure(
        "chat",
        "The chat",
        [
            "<b>Your request.</b> Requests and replies stay in the project, so you can scroll back through the study.",
            "<b>Done as.</b> How Quant OS read your request, such as Tables, Analysis or Connected tool. While a task runs, its stage messages appear here, with <b>Stop</b> beside Send.",
            "<b>Not this?</b> If the request was read the wrong way, pick another reading here. The same message runs again that way, so you don't retype it.",
            "<b>Another reading,</b> for example importing a questionnaire as written instead of using it as a reference.",
            "<b>Send.</b> If you stop a long task and send the same request again, it reuses the parts that already finished.",
        ],
    ),
    figure(
        "outputs",
        "Outputs",
        [
            "<b>Filter outputs</b> by name or type.",
            "<b>Groups by stage:</b> Survey design, Fieldwork and data, Analysis and reporting.",
            "<b>Downloads</b> on each card: Word and PDF for questionnaires, XML for surveys, SPSS for data, Excel for tables, PowerPoint for decks.",
            "<b>Badges.</b> <b>Passed</b> means the output passed its checks; <b>Latest</b> marks the newest of several runs; <b>Stale</b> means something it was built from has changed since, so build it again before it goes to a client.",
            "<b>Analysis and reporting</b> holds tables, analyses, codeframes, the report plan and the deck.",
        ],
        crop=0.75,
    ),
    figure(
        "dark",
        "Dark theme",
        ["<b>Theme</b> cycles between light, dark and your system setting. The logo and charts adapt."],
        crop=0.7,
    ),
]

# ---------------------------------------------------------------- part 2
story += chapter(
    "2",
    "Survey design",
    "Start from a brief, or from a questionnaire the client has already written. Either way the questionnaire is "
    "yours to edit, and programming turns its written instructions into Decipher logic.",
)
story += [
    Paragraph("Start a questionnaire", h2),
    *steps(
        [
            "<b>From a brief:</b> paste the brief into the chat, or attach it. The questionnaire agent drafts screeners, the brand funnel, grids, NPS and open ends, mapped to each objective. A validator checks every skip and terminate before the draft is saved.",
            "<b>From a client's file:</b> attach the Word, PDF or text questionnaire and type <i>Use this questionnaire</i>. It's imported exactly as written: every question, answer and instruction is checked word for word against the file. Each question needs an id: S1 or Q3a in the text, a \"QID\" or \"Q Name\" table row, an id alone in a table cell, or plain 1., 2., 3. numbering.",
        ]
    ),
    Spacer(1, 4),
    figure(
        "questionnaire",
        "The questionnaire editor",
        [
            "<b>Preview survey:</b> take the survey as a respondent, with routing, before anything is programmed.",
            "<b>Program in Decipher:</b> plan the logic and build the survey XML (next pages). Nothing is uploaded yet.",
            "<b>Download</b> as Word or PDF. Programming notes are kept separate from the respondent text.",
            "<b>Helpful / Not helpful.</b> Rate any output; each asks why (what worked well, or what should be different). Your reason becomes a learned rule, so Quant OS keeps what you liked and changes what you didn't.",
            "<b>Save</b> your edits as a new version. Outputs built on the old version are marked Stale.",
            "<b>Add question.</b>",
            "<b>Question wording</b> and the respondent instruction, editable in place.",
            "<b>Programmer notes:</b> the written programming instructions (base, randomization, terminates) that programming turns into logic.",
            "<b>Move up, Move down, Delete question, Add option.</b> You can also edit by chat, for example <i>Add a question after the NPS question asking…</i>",
        ],
    ),
]
GUIDE_SHOTS_PART2 = [
    (
        "g_logic",
        "Programming logic and the source file",
        [
            "<b>Programming logic</b> for each question, in plain words: who sees it, which rows show, ranges, terminates and rotations.",
            "<b>Edit logic</b> opens the logic in a form, so you never edit XML. Corrections you make here are learned for next time.",
            "<b>Show in the file</b> opens the passage of the Word file this question came from, with its wording highlighted.",
            "<b>Items that need a programmer's decision:</b> instructions programming couldn't express. They become to-dos on the Decipher survey.",
        ],
    ),
    (
        "g_logic_edit",
        "Edit logic",
        [
            "<b>The logic form:</b> who sees the question, rows piped from an earlier answer, ranges, terminates and randomization.",
            "<b>Done editing</b> returns to the plain-words summary. Press Save on the questionnaire to keep the change.",
        ],
    ),
    (
        "g_preview",
        "Preview the survey",
        [
            "<b>One screen at a time,</b> as a respondent sees it. Answers drive the routing, so screeners and bases can be checked.",
            "<b>Next</b> moves on; screen-outs show where the respondent would leave.",
        ],
    ),
]

DECIPHER_INTRO = [
    Paragraph("The Decipher survey", h2),
    Paragraph(
        "<b>Program in Decipher</b> (or typing <i>Program this questionnaire in Decipher</i>) plans the logic from the "
        "programmer notes and builds the XML in our programmers' house style. A reviewer then reads each "
        "question's instructions next to its XML, and the planner fixes what's missing. This repeats until "
        "nothing is left or nothing more changes. It takes a few minutes on a full questionnaire.",
        body,
    ),
]
GUIDE_SHOTS_DECIPHER = [
    (
        "g_decipher",
        "Overview: upload only when you say so",
        [
            "<b>Survey tabs:</b> Overview, To-dos, Logic test, Designs and Compare XML.",
            "<b>Upload to Decipher</b> creates or updates a test survey in the company Decipher account. Nothing is sent until you press it. An update to a live survey is checked against it first. If Decipher rejects the file, the part it names is repaired, then fixed with AI, and tried again.",
            "<b>Keep XML only</b> keeps the XML without uploading.",
            "<b>Download XML</b> to import it into Decipher yourself, and <b>Preview survey</b> to click through the built survey. When the survey has quotas, <b>Download quota.xls</b> sits beside it.",
        ],
    ),
    (
        "g_todos",
        "To-dos: what programming couldn't do on its own",
        [
            "<b>Open and Done.</b> Each to-do is grouped by question, and says whether the planner left it or the reviewer found it.",
            "<b>Search</b> to-dos by question or text.",
            "<b>Fix with AI</b> plans that question again with the to-do as the problem, rebuilds the XML, and has the reviewer check the fix. Anything still found stays on the list. The to-do you chose counts as an instruction from then on.",
            "<b>Mark done</b> for what you handled in Decipher or don't need. It leaves the XML comments and moves to Done, where <b>Reopen</b> brings it back.",
            "<b>Select several</b> to fix or mark them together. Every change rebuilds the XML; nothing is uploaded.",
        ],
    ),
    (
        "g_logic_test",
        "Logic test: hundreds of test respondents in seconds",
        [
            "<b>Respondents:</b> how many to simulate, from 200 to 2,000.",
            "<b>Run logic test.</b> Each simulated respondent takes the XML the way Decipher would. Then the same answers are checked against the questionnaire's own bases, terminates and derived groups.",
            "<b>The result:</b> the share of respondents whose path through the XML matched the questionnaire. If any didn't, the problems are listed under it: which question went wrong, how many respondents it affects, and an example of the answers that caused it.",
            "<b>Screened out</b> in the XML and by the questionnaire's rules, plus the versions tested. Most simulated respondents are steered past the screener, so the whole survey gets tested; the rest test the screen-outs.",
            "<b>How many saw each question</b> in the questionnaire and in the XML, side by side.",
        ],
    ),
    (
        "g_compare",
        "Compare XML: against a hand-edited or reference survey",
        [
            "<b>Choose file,</b> or paste XML, then <b>Compare</b>. The reference is used for this comparison only and isn't saved.",
            "<b>Match:</b> the share of checks that agree, overall and by area (questions, wording, logic, behaviour).",
            "<b>Filter</b> to differences, questions only in the reference, or only in ours.",
            "<b>Side by side:</b> each question's XML from both files, with changed lines highlighted, and the checks that failed.",
        ],
    ),
]

# ---------------------------------------------------------------- part 3
PART3 = chapter(
    "3",
    "Fieldwork and data",
    "Price real sample or generate test data, watch respondents and fieldwork progress while the survey is in field, and clean the data "
    "before it's analysed.",
) + [
    figure(
        "prolific",
        "Prolific sample quote",
        [
            "<b>The quote:</b> total cost including fees, reward per person, eligible participants and your balance.",
            "<b>Audience:</b> who can take part.",
            "<b>Quotas:</b> the cells and how many completes each needs, with their weights.",
            "<b>Change the sample size,</b> length or reward.",
            "<b>Recalculate</b> the price. Nothing is bought until a person confirms the total with <b>Launch sample</b>.",
        ],
    ),
    prompts(["Price a Prolific sample: 600 US adults, 50/50 men and women, age bands 18-34, 35-49, 50-65, 12 minutes."]),
    Spacer(1, 6),
    figure(
        "synthetic",
        "Synthetic respondents",
        [
            "<b>SPSS .sav download.</b> The data also becomes the project's active dataset, listed as Synthetic in the dataset menu, so tables and analysis work straight away.",
            "<b>Completes, screen-outs, incidence and variables.</b> Respondents walk the programmed survey's routing, terminates and quotas, and each loop once per item (Q10_1, Q10_2…).",
            "<b>Personas</b> and the traits that link answers, such as people who like a brand rating it higher everywhere. Quotas show target against achieved; when the survey has programmed quotas, they are used and the total sets the sample size.",
        ],
        crop=0.8,
    ),
    prompts(["Generate 600 synthetic respondents from the Decipher survey, 50/50 men and women, age bands at a third each."]),
    Spacer(1, 6),
    figure(
        "live_setup",
        "Live quality: set up bot and fraud detection",
        [
            "<b>Add tracking when this survey is programmed in Decipher.</b> A tracker is added to the XML that reads typing, mouse and touch behaviour, timing, open-end quality, and device and network signals.",
            "<b>Upload a Decipher XML</b> for a survey programmed outside Quant OS. The tracking is added; nothing else changes.",
            "<b>Share this survey link</b> with respondents, or copy it into a QR code.",
            "<b>Edit rules:</b> what counts as a bot, a speeder, a straight-liner, a poor open end or fraud, and whether to end the survey early for a clear bot signal.",
        ],
        crop=0.85,
    ),
    figure(
        "live_results",
        "Live quality: results as people take the survey",
        [
            "<b>Started,</b> in survey and checked. The tab refreshes every few seconds.",
            "<b>Flagged:</b> respondents with at least one flag.",
            "<b>Bot-like</b> and the other flag counts: low-quality text, straight-liners, speeders, duplicates.",
            "<b>Each respondent's verdict</b> (Looks human, Needs review or Bot-like) and the reasons. Open a row for the details. Verdicts are also written into the Decipher data file as hidden questions, and added as LQ_ variables when the data is uploaded.",
        ],
    ),
    figure(
        "quality_dashboard",
        "The Quality dashboard",
        [
            "<b>Find a survey</b> among every tracked survey.",
            "<b>All surveys</b> or just this project's.",
            "<b>Starts over time</b>, clean against flagged.",
            "<b>Why respondents were flagged.</b>",
            "<b>Export CSV</b> of every respondent's verdict and scores. <b>Pause</b> stops the live refresh.",
        ],
    ),
    figure(
        "field_pull",
        "Fieldwork: pull data straight from Decipher",
        [
            "<b>Decipher survey path.</b> Filled in for a survey this project uploaded. Enter the path of a survey programmed elsewhere to monitor it too.",
            "<b>Pull automatically:</b> off, every 15 or 30 minutes, hourly, every 4 hours or once a day. Pulls only read from Decipher; nothing there changes.",
            "<b>Check after:</b> how many completes trigger the first-completes check (50 by default).",
            "<b>Load completes as the project dataset.</b> When the number of completes changes, the SPSS file becomes the active dataset, with Live quality flags added. A cleaned or weighted version you're working on is never replaced.",
            "<b>Pull now</b> runs a pull straight away.",
            "<b>Last pull:</b> when, what came back, and any error Decipher returned.",
        ],
        crop=0.43,
    ),
    figure(
        "field_status",
        "Fieldwork: how the survey is doing",
        [
            "<b>First-completes check.</b> Runs once, automatically, when the survey reaches the chosen number of completes, and is kept for the record.",
            "<b>Completes</b> against the target, with starts, terminates and over-quotas.",
            "<b>Incidence</b> against what the study was costed on. Completes and over-quotas count as qualified.",
            "<b>Interview length:</b> the median, the middle half, and the length costed.",
            "<b>Drop-off:</b> the share of starts who stopped part-way.",
            "<b>Checks on the latest pull:</b> length or incidence far from costed, high drop-off or one question causing it, a question nobody answered, everyone giving the same answer, and quota cells over target or empty.",
        ],
        crop=0.62,
    ),
    figure(
        "field_detail",
        "Fieldwork: quotas, drop-off and targets",
        [
            "<b>Quota fill:</b> Decipher's own quota cells, and cells you define on answers, each against its target.",
            "<b>Add cell:</b> a name, a variable, the codes that count, and a target, such as Q1 code 1 with a target of 300.",
            "<b>Where people stop:</b> the question each drop-out was on when they left, as Decipher records it.",
            "<b>Completes by day.</b>",
            "<b>Targets</b> come from the proposal (completes, incidence and length). Enter your own to override them.",
        ],
    ),
    figure(
        "cleaning",
        "Data cleaning",
        [
            "<b>Remove:</b> respondents with clear quality problems.",
            "<b>Review:</b> respondents a person should look at.",
            "<b>Keep.</b>",
            "<b>Rules</b> that ran, and why any didn't (for example, no duration variable). Each respondent's flags are in the workbook.",
            "<b>Excel</b> download. Removals are applied to a new copy of the dataset; the original is never changed.",
        ],
        crop=0.75,
    ),
    prompts(["Check the data for speeders, straight-liners and bad open ends"]),
]

# ---------------------------------------------------------------- part 4
PART4 = chapter(
    "4",
    "Tables and weighting",
    "From a single crosstab to the full tab book, weighted to the population when you choose.",
) + [
    prompts(
        [
            "Run a crosstab of likelihood to recommend BrewCo by gender",
            "Build the tab spec from the questionnaire with banners: total, gender, age band, region",
            "Run the saved tab spec",
        ]
    ),
    Spacer(1, 6),
    figure(
        "crosstab",
        "A crosstab",
        [
            "<b>Excel</b> with percentages, bases and significance letters. Uppercase letters are significant at 95%, lowercase at 90%. Percentages are tested with a z-test, means with a Welch t-test, and weighted tables use the effective base.",
            "<b>Chart image</b> download.",
            "<b>Charts</b> drawn from the table.",
        ],
        crop=0.7,
    ),
    figure(
        "tabspec",
        "The tab spec",
        [
            "<b>Sort by title.</b>",
            "<b>Insert table.</b> Each row also has Copy, Insert and Delete.",
            "<b>Every cell is editable:</b> section, variables, title, type, base, rows and nets, banner and notes. The spec is dry-run, so every table has a base.",
            "<b>Excel</b> in the analyst workbook format. An existing Excel tab spec can be attached and imported.",
            "<b>Save.</b>",
        ],
        crop=0.75,
    ),
    figure(
        "tabbook",
        "The tab book",
        [
            "<b>Search tables</b> and jump to one.",
            "<b>Excel</b> download of the full tab book, with a cover note that states the tests and weight used.",
        ],
        crop=0.7,
    ),
    figure(
        "weighting",
        "Weighting to census targets",
        [
            "<b>Who the survey represents,</b> taken from the questionnaire's sample notes.",
            "<b>Variables to weight on,</b> suggested from the questionnaire. Tick the ones to use.",
            "<b>Research census targets:</b> an agent searches official statistics and maps them onto your answer codes. Every figure shows its source and arithmetic.",
            "<b>Enter targets myself</b> to type your own.",
            "<b>Target %</b> is editable. The total turns red until a variable adds up to 100.",
            "<b>Build (or Rebuild) weight:</b> a rim weight, capped between 0.3 and 3, with its efficiency and effective base. Crosstabs, tab books and the deck then use it; type <i>unweighted</i> in a request to turn it off for one table.",
        ],
    ),
]

# ---------------------------------------------------------------- part 5
PART5 = chapter(
    "5",
    "Analysis and reporting",
    "Advanced analysis with research guardrails, open-end coding, and a client deck that plans itself as the study takes shape.",
) + [
    prompts(
        [
            "Run a key driver analysis of likelihood to recommend BrewCo on the ten BrewCo image attributes",
            "Segment respondents on their BrewCo image ratings, then profile the segments by gender and region",
            "Test whether likelihood to recommend differs across regions using a Kruskal-Wallis test",
        ]
    ),
    Spacer(1, 6),
    figure(
        "analysis",
        "An analysis",
        [
            "<b>Workbook</b> with every computed table, plus the <b>Plan</b>.",
            "<b>Script:</b> the Python that produced the numbers. A method that isn't built in is written on demand and run in a sandbox with no network or keys.",
            "<b>Charts</b>, each downloadable as an image.",
            "<b>The chart</b> with its caption and method.",
            "<b>Quality checks:</b> base size, collinearity, explained variance and other research guardrails, with pass or flag.",
        ],
    ),
    figure(
        "codeframe",
        "A codeframe",
        [
            "<b>Add code.</b>",
            "<b>Label</b> and definition of each code.",
            "<b>Examples</b> to include and exclude, which guide the coding.",
            "<b>Parent net,</b> to build nets and subnets.",
        ],
        crop=0.75,
    ),
    prompts(["Auto-code the open ends for the reason behind the recommendation score"]),
    Spacer(1, 6),
    figure(
        "coding",
        "Coded open ends",
        [
            "<b>Summary:</b> how many codes and nets, and how many responses are in the review queue.",
            "<b>Workbooks</b> to download.",
            "<b>Charts</b> of nets and top codes. Below them, the review queue: search a response and change its codes. The initial and final codes are both kept.",
        ],
        crop=0.75,
    ),
    figure(
        "report_plan",
        "The report plan",
        [
            "<b>Stage:</b> drafted from the questionnaire, then fitted to the data, with the sample, weight and cleaning facts, and which dataset it was fitted to. If the project has since switched dataset, a note says so; Update with data or Generate report refits it.",
            "<b>Skip data cleaning,</b> ticked by default for synthetic data.",
            "<b>Update with data</b> fits each slide to the real variables and bases.",
            "<b>Generate report</b> builds the deck.",
            "<b>Objectives the deck must answer.</b> Below them every slide is listed: its questions, banner, statistic and base. Rename, reorder, remove (and restore) or add slides, then Save.",
        ],
        crop=0.75,
    ),
    figure(
        "report",
        "The client deck",
        [
            "<b>PowerPoint</b> download. Charts are native PowerPoint charts, so Edit Data works on each one. A deck from synthetic data says so on the title slide, the approach slide and every chart's base note.",
            "<b>The slides,</b> listed with their headlines and bullets. Headlines are written only from computed results; a sentence quoting a number the slide didn't compute is dropped.",
        ],
        crop=0.75,
    ),
]

# ---------------------------------------------------------------- part 6
PART6 = chapter(
    "6",
    "Study tools",
    "The Study tools tab holds three tools: tracking waves, questionnaire languages and segmentation.",
) + [
    figure(
        "tracking",
        "Tracking",
        [
            "<b>Waves in this study.</b> Click a wave to open it.",
            "<b>Start the next wave.</b> It's a new project with this wave's questionnaire (with its programming logic already planned), tab spec, weighting setup and report plan. Data and XML aren't copied.",
            "<b>Changes since the previous wave:</b> added, removed and changed questions, flagging any change that breaks the trend (new or reworded answers, a changed base, or wording that moved too far).",
            "<b>Trend tables:</b> tick variables every wave has, then <b>Trend</b>.",
            "<b>The trend:</b> each wave side by side, tested against the wave before it at 95%. Arrows mark significant changes.",
        ],
    ),
    figure(
        "languages",
        "Languages",
        [
            "<b>Language and market,</b> such as German (Germany), plus notes for the translator.",
            "<b>Add and translate.</b> What respondents see is translated; brand names and piping are kept as written, and programmer notes stay in English.",
            "<b>Each language</b> with how much is translated, and its status: Draft, Signed off, or Needs review.",
            "<b>Export</b> as Word, PDF, or its own survey XML (never uploaded).",
            "<b>Sign off</b> with the reviewer's name, once every line is translated against the current questionnaire.",
            "<b>Each line side by side.</b> Edit any translation and Save. If the questionnaire changes later, only the changed lines are translated again and the language goes back to review.",
        ],
    ),
    figure(
        "segments",
        "Segments",
        [
            "<b>Segmentation variables:</b> attitude, need or behaviour ratings from the active data.",
            "<b>How many segments</b> to compare, for example 3 to 6.",
            "<b>Compare solutions.</b>",
            "<b>The recommendation:</b> the best-separated solution whose segments are all at least 5% of the sample and that comes back the same on a different 80% of it. <b>Use</b> picks another.",
            "<b>Segment names,</b> drafted from what sets each one apart. Rename them, then <b>Save names</b>.",
            "<b>Typing tool (Excel):</b> enter a respondent's answers and it names their segment, using formulas a client can keep.",
            "<b>Add segments to the data</b> as a new variable with the names as labels, ready for banners and the deck.",
        ],
    ),
]

# ---------------------------------------------------------------- part 7: project and client
PART7_PROJECT = chapter(
    "7",
    "Project and client",
    "The Project tab holds the business side of a study: the proposal, the client's sign-off at each stage, and "
    "every delivery of respondent data.",
) + [
    figure(
        "proj_proposal",
        "Proposal: inputs",
        [
            "<b>Filled in from the project.</b> A small note shows where each value came from: the brief, the questionnaire, the Prolific quote, or the questionnaire's languages.",
            "<b>The study:</b> markets, completes per market, incidence, interview length, questions and sample cost per complete. Change anything.",
            "<b>Deliverables:</b> questionnaire design, programming, weighting, tab book, report, how many open ends to code, and how many waves.",
            "<b>Rate card:</b> the hourly rate for each role and the translation price per word.",
            "<b>Word document:</b> the proposal ready to send.",
            "<b>Client accepted</b> with the client's name locks the proposal and sets the project up from it: objectives, audience, markets, sample, interview length, incidence and milestone dates.",
        ],
    ),
    figure(
        "proj_proposal_result",
        "Proposal: price and timeline",
        [
            "<b>Price:</b> the research and data team (hours at the rate card), sample, translation for each market after the first, and contingency.",
            "<b>Hours by task,</b> so every line of the price can be checked.",
            "<b>Timeline</b> in business days, skipping weekends. Fieldwork length follows the completes and incidence.",
            "<b>Client steps:</b> the client's reviews of the questionnaire, test link and report. A late decision moves every date after it.",
            "<b>Assumptions</b> behind the hours, fieldwork speed and contingency, as they appear in the Word document.",
        ],
    ),
    figure(
        "proj_signoff",
        "Client sign-off",
        [
            "<b>State of each stage:</b> not requested, waiting for the client, signed off, changes requested, or signed off on an older version (a newer one was saved since).",
            "<b>Reviewer, due date and a message</b> for the request.",
            "<b>Ask for sign-off</b> on the current version. Sign-off is always on a specific version; if a newer version is saved while waiting, the decision has to wait for a new request.",
            "<b>Comments,</b> each kept with the version it was made on and, optionally, the question or slide it's about.",
            "<b>Add a comment.</b> When the client decides, record <b>Approved</b> or <b>Changes requested</b> with their name.",
            "<b>The other stages</b> (test link, tab spec, report) open when their output exists. Earlier rounds stay listed under each stage.",
        ],
    ),
    figure(
        "proj_delivery",
        "Data delivery",
        [
            "<b>Always removed:</b> names, emails, phone numbers, addresses, IP addresses, coordinates, dates of birth and government ids.",
            "<b>Ids that could link back to a person</b> (panel and respondent ids, user agents). Removed unless you tick Keep, for a recipient who needs to match records.",
            "<b>Redacted inside text answers:</b> emails, phone numbers, IP and web addresses are replaced with markers such as [email removed].",
            "<b>Who receives it,</b> why, your name, and SPSS or CSV.",
            "<b>Deliver data</b> writes a fresh file; the dataset itself is never changed.",
            "<b>Delivery log:</b> every delivery with its recipient, purpose, dataset version, what was removed, and the file's SHA-256 fingerprint. Connectors refuse to send respondent-level files that didn't come from here, and each send of a delivered file is added to its entry.",
        ],
    ),
]

# ---------------------------------------------------------------- part 8
PART7 = chapter(
    "8",
    "Around the app",
    "Connectors to the team's tools, the rules Quant OS has learned, and how to tell it what to do better.",
) + [
    figure(
        "connectors",
        "Connectors",
        [
            "<b>Needs admin setup:</b> an IT admin registers the app once with the provider.",
            "<b>Setup steps</b> for the admin, and <b>Server settings</b>.",
            "<b>Connected</b> connectors are ready to use.",
            "<b>Test</b> the connection, and see its tools: those that only read run straight away; those that upload or post are marked Needs approval.",
            "<b>Try in chat:</b> example requests for each connector. Any MCP server can also be added by its URL.",
        ],
    ),
    prompts(["Save the report deck to Google Drive in the Reports folder", "Post the key takeaways to #research"]),
    Paragraph(
        "A request that uploads or posts shows an approval card in the chat with the exact file or message. Nothing "
        "happens until you press Approve.",
        small,
    ),
    Spacer(1, 6),
    figure(
        "learned_rules",
        "Learned rules",
        [
            "<b>Rules</b> learned from corrections: the importer's own fixes when it misreads a file, changes people make to wording or logic before programming, and the reasons given with a thumbs up or down.",
            "<b>Progress:</b> re-reads and corrections per 10 questions over time. Lower is better.",
            "<b>Search</b> and filter rules by kind.",
            "<b>Learned from:</b> the example the rule came from, what was read or planned, and what was correct.",
            "<b>Switch off</b> a rule that is wrong. A project can also opt out of learning.",
        ],
    ),
    figure("learned_progress", "Learned rules: Progress", [], crop=0.85),
]

# ---------------------------------------------------------------- part 8
PART8 = chapter(
    "9",
    "Quick reference",
    "Example requests for each stage, and what always waits for a person.",
) + [
    Paragraph("Example requests", h2),
    prompts(
        [
            "Draft a questionnaire from this brief                    (attach or paste the brief)",
            "Use this questionnaire                                    (attach a Word, PDF or text file)",
            "Add a question after Q18 asking purchase intent on a 5-point scale",
            "Program this questionnaire in Decipher",
            "Price a Prolific sample: 600 US adults, 12 minutes",
            "Generate 600 synthetic respondents from the Decipher survey",
            "Check the data for speeders, straight-liners and bad open ends",
            "Run a crosstab of Q18 by S6",
            "Build the tab spec from the questionnaire with banners: total, gender, region",
            "Run a key driver analysis of Q18 on Q10r1 to Q10r10",
            "Auto-code the open ends in Q27",
            "Update the report plan with the data",
            "Generate the report",
            "Save the report deck to Google Drive",
        ]
    ),
    Spacer(1, 8),
    Paragraph("What always waits for your approval", h2),
    *bullets(
        [
            "Buying sample: <b>Launch sample</b> on the Prolific quote.",
            "Uploading to Decipher: <b>Upload to Decipher</b> on the survey. An update to a live survey is checked first, and a change that would damage collected data waits for <b>Repair and upload</b> or <b>Upload anyway</b>.",
            "Anything a connector uploads, posts or changes: <b>Approve</b> on the card in the chat.",
            "Respondent data leaving the project: only through <b>Deliver data</b> on the Project tab, which removes personal details and logs who receives it.",
        ]
    ),
    Paragraph("Good to know", h2),
    *bullets(
        [
            "<b>Edits make versions.</b> Saving makes a new version, and outputs built on the old one are marked Stale.",
            "<b>Plain words or question numbers.</b> Requests can name questions by meaning (\"likelihood to recommend\") or by number (Q18). If it's unclear which you mean, it asks.",
            "<b>Your data stays protected.</b> Models see the questionnaire, variable labels and aggregated results, not respondent rows.",
            "<b>What isn't built:</b> scoring MaxDiff and conjoint data is refused rather than approximated (designing and programming them is built), and quota minimums with no cap are left as programmer to-dos.",
        ]
    ),
]


QUOTAS_AND_DESIGNS = [
    Paragraph("Quotas, designs, media, languages and more", h2),
    *bullets(
        [
            "<b>Quotas</b> come from the questionnaire's sample and quota notes (\"N=400, 50/50 men and women, age nested within gender\"). They are programmed into Decipher's quota.xls and uploaded with the survey. The <b>Overview</b> tab shows the quota sheets and who counts in each group, and warns when a table would screen people out at the quota check.",
            "<b>Edit limits</b> on the Overview tab changes the total and each cell. <b>Save limits</b> rebuilds the XML and quota.xls; for a survey already in Decipher, <b>Apply limits in Decipher</b> sets them on the survey, live surveys included.",
            "<b>MaxDiff and conjoint</b> questions are recognised on import. The <b>Designs</b> tab makes each one's design: <b>Generate design</b>, or <b>Upload design (.xlsx)</b> in the layout of the example files linked there (also in docs/examples). Each respondent gets a random design version. Scoring the results is not built.",
            "<b>Images, audio and video</b> (the <b>Media</b> tab): pick a question and where the media go (the question text, the instruction, or beside one answer or grid column), then upload a PNG, JPG, GIF, SVG or MP3, or paste a video link (YouTube, Vimeo, or a hosted MP4). Decipher takes no video files. The XML is rebuilt, and the files go to the survey's folder when it is uploaded.",
            "<b>Fix with AI</b> (Overview tab) appears when Decipher still rejects the survey. It lists Decipher's errors and what the AI needs; add a note or the missing file (such as a library or quota file) and press <b>Fix with AI and upload again</b>.",
            "<b>Special requests</b> (the <b>Requests</b> tab): write what the notes can't express in your own words (\"Error if more than 3 brands at Q12 unless Other is picked\"). It is turned into test respondents first, then built, and stays on the list with whether its checks pass. <b>Check live</b> runs the same respondents on the uploaded survey.",
            "<b>Run live respondents</b> (Logic test tab) sends test respondents through the survey uploaded to Decipher and compares their paths and endings with the simulation, loops included.",
            "<b>Look and feel:</b> write it in the programmer notes (\"SHOW AS BUTTONS\", \"SLIDER 0-10\", \"STAR RATING\", \"CARD SORT\") and the question is built in that Decipher style. The data stays as for the plain question.",
            "<b>Languages</b> (the <b>Languages</b> tab): add each market's language to the same Decipher survey. Fill it from a translator sheet (Decipher's own layout, downloadable there), from the questionnaire's translation, or as an AI draft to review. <b>Check live</b> shows each language on desktop and phone and flags text still in English.",
            "<b>Reporting</b> (the <b>Reporting</b> tab): report-only variables built as Decipher virtual questions, which can be added after launch, the report plan's banners offered as variables, and short labels for the data file, with a warning when a label is too long for SPSS.",
            "<b>Modules</b> (the <b>Modules</b> tab): make a long list (brands, cities) a type-and-pick box, and upload a lookup table (ZIP code to region) to fill a hidden question usable in quotas and conditions. Type-and-pick answers come back with the pulled data as coded questions.",
            "<b>Updating a live survey:</b> upload as usual. The new version is checked against the live one; a change that would damage collected data (a question or answer removed, a code reused) opens a report with <b>Repair and upload</b>, <b>Upload anyway</b> or <b>Cancel</b>. Every live update is kept in a change log.",
            "<b>Markets from the survey link:</b> when parts of the survey are for one market (\"[US ONLY]\", \"Ask Japan sample only\") and no question asks the country, the market comes from the link, such as ?country=US.",
        ]
    ),
    prompts(["Program the survey in Decipher.", "Generate 400 synthetic respondents (quotas follow the programmed quota plan)."]),
]


def assemble() -> list:
    """Insert the screens that need the guide project only when they were captured."""
    parts = list(story)
    for shot, title, keys in GUIDE_SHOTS_PART2:
        if (SHOTS / f"{shot}.png").exists():
            # The logic screen is captured tall; its highlights are all in the top part.
            parts.append(figure(shot, title, keys, crop=0.74 if shot == "g_logic" else 1.0))
    parts += DECIPHER_INTRO
    for shot, title, keys in GUIDE_SHOTS_DECIPHER:
        if (SHOTS / f"{shot}.png").exists():
            parts.append(figure(shot, title, keys))
    parts += QUOTAS_AND_DESIGNS
    return parts + PART3 + PART4 + PART5 + PART6 + PART7_PROJECT + PART7 + PART8


def build() -> None:
    doc = BaseDocTemplate(
        str(OUT),
        pagesize=letter,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=0.98 * inch,
        bottomMargin=0.9 * inch,
        title="Quant OS: User guide",
        author="b3 Intelligence",
        subject="How to use every part of Quant OS",
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="cover", frames=[frame], onPage=cover), PageTemplate(id="inner", frames=[frame], onPage=inner)])
    doc.build(assemble())
    print("built", OUT)


build()
