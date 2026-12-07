"""Build "Quant OS for Decipher programmers": what programming handles, its limits, and how to fix issues.

Usage:
    uv run --no-project --with reportlab --with svglib --with pillow python build.py <annotated_dir> <output.pdf>

<annotated_dir> holds the annotated screenshots made for the user guide (see
../user_guide_src/README.md). Each figure's numbered key must match the order of
that shot's marks in ../user_guide_src/shots.mjs.

Figures: survey letters and job numbers only. Never name a client.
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
AMBER = colors.HexColor("#8a5a00")
AMBER_SOFT = colors.HexColor("#fbf1dc")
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
cell = ParagraphStyle("cell", parent=body, fontSize=8.8, leading=12, spaceAfter=0)
cell_head = ParagraphStyle("cellh", parent=cell, fontName="Sans-Bold", textColor=colors.white)
cell_bold = ParagraphStyle("cellb", parent=cell, fontName="Sans-Bold", textColor=NAVY)
key_text = ParagraphStyle("key", parent=body, fontSize=9, leading=12.6, spaceAfter=0)
key_num = ParagraphStyle("keyn", fontName="Sans-Bold", fontSize=8.5, leading=10, textColor=colors.white, alignment=1)
code = ParagraphStyle("code", fontName="Mono", fontSize=8.4, leading=11.5, textColor=NAVY, spaceAfter=0)
small = ParagraphStyle("small", parent=body, fontSize=8.4, leading=11.5, textColor=INK2)
tile_num = ParagraphStyle("tn", fontName="Sans-Bold", fontSize=21, leading=24, textColor=TEAL)
tile_text = ParagraphStyle("tt", parent=body, fontSize=8.6, leading=11.6, textColor=INK2, spaceAfter=0)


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
    canvas.setFont("Sans-Bold", 32)
    canvas.drawString(MARGIN, PAGE_H - 4.8 * inch, "Quant OS for")
    canvas.drawString(MARGIN, PAGE_H - 5.3 * inch, "Decipher programmers")
    canvas.setFont("Sans", 14)
    canvas.setFillColor(INK2)
    canvas.drawString(MARGIN, PAGE_H - 5.75 * inch, "What it programs from a Word questionnaire, where it stops,")
    canvas.drawString(MARGIN, PAGE_H - 6.02 * inch, "and how to finish the job quickly.")
    canvas.setFillColor(TEAL)
    canvas.rect(MARGIN, PAGE_H - 6.4 * inch, 1.1 * inch, 5, fill=1, stroke=0)
    canvas.setFillColor(BLUE)
    canvas.rect(MARGIN + 1.1 * inch, PAGE_H - 6.4 * inch, 0.45 * inch, 5, fill=1, stroke=0)
    canvas.setStrokeColor(LINE)
    canvas.line(MARGIN, 1.15 * inch, PAGE_W - MARGIN, 1.15 * inch)
    canvas.setFont("Sans-Bold", 10)
    canvas.setFillColor(NAVY)
    canvas.drawString(MARGIN, 0.85 * inch, "b3 Intelligence")
    canvas.setFont("Sans", 10)
    canvas.setFillColor(INK2)
    canvas.drawRightString(PAGE_W - MARGIN, 0.85 * inch, "Programmer guide  ·  November 2026")
    canvas.restoreState()


def inner(canvas, doc) -> None:
    canvas.saveState()
    renderPDF.draw(MARK, canvas, MARGIN, PAGE_H - 0.66 * inch)
    wordmark(canvas, "QUANT OS", MARGIN + 0.4 * inch, PAGE_H - 0.58 * inch, 9, 2.4)
    canvas.setFont("Sans", 8.5)
    canvas.setFillColor(INK2)
    canvas.drawRightString(PAGE_W - MARGIN, PAGE_H - 0.58 * inch, "For Decipher programmers")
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


def boxed(text: str, background, rule) -> Table:
    table = Table([[Paragraph(text, ParagraphStyle("bx", parent=body, spaceAfter=0))]], colWidths=[CONTENT_W])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), background),
                ("LINEBEFORE", (0, 0), (0, -1), 3, rule),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return table


def tip(text: str) -> Table:
    return boxed(text, TEAL_SOFT, TEAL)


def caution(text: str) -> Table:
    return boxed(text, AMBER_SOFT, AMBER)


def snippet(lines: list[str]) -> Table:
    rows = [[Paragraph(line.replace("&", "&amp;").replace("<", "&lt;").replace(" ", "&nbsp;"), code)] for line in lines]
    table = Table(rows, colWidths=[CONTENT_W])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), BLUE_SOFT),
                ("LINEBEFORE", (0, 0), (0, -1), 3, BLUE),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
            ]
        )
    )
    return table


def grid(head: list[str], rows: list[list[str]], widths: list[float], first_bold: bool = True) -> Table:
    """A table with a navy header row and light row stripes."""
    data = [[Paragraph(text, cell_head) for text in head]]
    for row in rows:
        data.append([Paragraph(text, cell_bold if first_bold and i == 0 else cell) for i, text in enumerate(row)])
    table = Table(data, colWidths=[w * CONTENT_W for w in widths], repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, 1), (-1, -1), 0.5, LINE),
    ]
    for i in range(2, len(data), 2):
        style.append(("BACKGROUND", (0, i), (-1, i), SUNKEN))
    table.setStyle(TableStyle(style))
    return table


def tiles(items: list[tuple[str, str]]) -> Table:
    """Headline numbers in a row of tiles."""
    width = CONTENT_W / len(items)
    row = [[Paragraph(number, tile_num), Spacer(1, 3), Paragraph(text, tile_text)] for number, text in items]
    table = Table([row], colWidths=[width] * len(items))
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (-1, -1), SUNKEN),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]
    for i in range(1, len(items)):
        style.append(("LINEBEFORE", (i, 0), (i, 0), 2, colors.white))
    table.setStyle(TableStyle(style))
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
    max_height = (5.6 if keys else 7.2) * inch - 0.18 * inch * len(keys)
    if width * h / w > max_height:
        width = max_height * w / h
    picture = Image(str(path), width=width, height=width * h / w)
    framed = Table([[picture]], colWidths=[width])
    framed.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.6, LINE),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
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


def chapter(number: str, title: str, intro: str, new_page: bool = True) -> list:
    return [
        PageBreak() if new_page else CondPageBreak(4 * inch),
        Paragraph(f"PART {number}", kicker),
        Paragraph(title, h1),
        Paragraph(intro, lead),
    ]


story: list = [NextPageTemplate("inner"), PageBreak()]

# ---------------------------------------------------------------- at a glance
story += [
    Paragraph("AT A GLANCE", kicker),
    Paragraph("A first draft you can trust, and a short list of what's left", h1),
    Paragraph(
        "Quant OS reads a client's Word questionnaire exactly as written and programs it in Decipher in our house "
        "style. It doesn't replace the programmer. It does most of the repetitive build, checks "
        "its own work, and hands you a precise list of what it couldn't do, instead of guessing. This guide is "
        "for the people who finish the job: what you can rely on, where it stops, and the quickest way to close "
        "each gap.",
        lead,
    ),
    tiles(
        [
            ("14", "client questionnaires used to build and test the programming"),
            ("82–90%", "of checks match the XML our programmers built by hand for the same surveys"),
            ("100%", "of benchmark XML files are valid Decipher XML"),
            ("880 → 670", "open to-dos across the 10 benchmark surveys, and falling with each release"),
        ]
    ),
    Spacer(1, 12),
    Paragraph("Five promises you can rely on", h2),
    *bullets(
        [
            "<b>Your wording is never rewritten.</b> The import is checked word for word against the Word file. "
            "Programming changes logic only, never question text or answer codes.",
            "<b>No silent guesses.</b> An instruction it can't carry out becomes a to-do on the survey and a "
            "<font name='Mono'>PROGRAMMER TODO</font> comment in the XML, next to the question it belongs to.",
            "<b>Nothing reaches Decipher until you press Upload.</b> Uploads create or update a test survey. An "
            "update to a live survey is checked against it first: a change that would damage data already "
            "collected is stopped, repaired, or uploaded only when you override it.",
            "<b>The XML is ours.</b> House style, readable, and yours to edit. Download it, change it in the "
            "Decipher editor, and bring it back to compare.",
            "<b>It gets better from your corrections.</b> Fixes you make to the logic are learned as rules for the "
            "next questionnaire, and every rule can be switched off.",
        ]
    ),
    Spacer(1, 6),
    Paragraph("In this guide", h2),
    *bullets(
        [
            "<b>Part 1.</b> What happens when you upload a Word questionnaire, and what the file needs.",
            "<b>Part 2.</b> What it programs: every instruction type it understands, with the XML it writes.",
            "<b>Part 3.</b> How it checks its own work, and how accurate it is.",
            "<b>Part 4.</b> What it can't do yet. An honest list.",
            "<b>Part 5.</b> Fix with AI: what it can fix, and when to use something else.",
            "<b>Part 6.</b> Your workflow: from to-do list to a finished test survey.",
            "<b>Part 7.</b> Quick reference: each kind of issue, and where to fix it.",
        ]
    ),
]

# ---------------------------------------------------------------- part 1
story += chapter(
    "1",
    "Uploading a Word questionnaire",
    "Attach the client's .docx in a project's chat and type <i>Use this questionnaire</i>. Quant OS imports it as "
    "written, then you press <b>Program in Decipher</b>. Here's what happens at each step.",
)
story += [
    grid(
        ["Step", "What happens", "What you see"],
        [
            [
                "1. Import",
                "The file is split at question ids and each part is transcribed into questions, answers with their "
                "codes, grids and programmer notes. Every piece of text is then checked against the file. A part that "
                "doesn't match is sent back with the differences listed; if it still doesn't match, the import stops "
                "and says so.",
                "The questionnaire editor, with respondent text and programmer notes kept apart. <b>Show in the file</b> "
                "on any question opens the passage it came from.",
            ],
            [
                "2. Plan",
                "A planner reads each question's programmer notes, and the survey-wide notes, and turns them into "
                "logic: who sees it, which rows show, checks, terminates, autopunches, loops and hidden variables. "
                "House rules (anchoring None and Other, exclusive answers, other-specify boxes) are applied in code.",
                "<b>Programming logic</b> on each question in plain words, editable with <b>Edit logic</b>.",
            ],
            [
                "3. Build",
                "The XML is written in code, not by a language model, in our house style: compat 153, the standard "
                "survey settings, autosave, labels, styles and comments.",
                "The Decipher survey output, with Download XML and Preview survey.",
            ],
            [
                "4. Review",
                "A reviewer reads each question's instructions next to its XML and lists what's missing or wrong. The "
                "planner fixes those questions and the XML is rebuilt. This repeats, up to five rounds, rechecking "
                "only what changed, until nothing is left or nothing more changes.",
                "Takes a few minutes on a full questionnaire.",
            ],
            [
                "5. Hand over",
                "Anything still open becomes a to-do, with who left it (planner or reviewer) and why.",
                "The <b>To-dos</b> tab, and <font name='Mono'>PROGRAMMER TODO</font> comments in the XML.",
            ],
        ],
        [0.13, 0.52, 0.35],
    ),
    Spacer(1, 10),
    Paragraph("What the Word file needs", h2),
    *bullets(
        [
            "<b>A question id at the start of each question:</b> S1., Q12a., CAT11_US, C3_DEAT, a table cell "
            "labelled QID, Q#, Q Name or Question number (\"| Q Name | SURVLANG_CA |\"), or an id alone in a table "
            "cell (\"| qAGE |\"). Plain Word numbering works too: 1., 2., 3. become Q1, Q2, Q3, and numbering that "
            "starts again at 1 under a heading takes the heading's letter (\"Classification\" gives C1, C2). Ids are "
            "how the file is split and how notes such as \"ASK IF S3=1\" are tied to questions. A file with fewer "
            "than five ids isn't treated as a questionnaire.",
            "<b>Answer codes as you want them programmed.</b> Codes are kept exactly as written, including 98, 99 "
            "and gaps in the sequence.",
            "<b>Programmer notes in the usual places:</b> in capitals, brackets or a separate instruction line next "
            "to the question (\"[RANDOMIZE]\", \"TERMINATE IF CODE 3\", \"SHOW ONLY BRANDS SELECTED AT Q3\"). "
            "Survey-wide notes at the top, such as rotating sections or a terminate-at-end rule, are read too.",
            "<b>Accept or reject tracked changes first.</b> The import reads the document's text as it stands.",
        ]
    ),
    Spacer(1, 4),
    caution(
        "<b>Not read from the Word file:</b> images (logos, concept boards, shelf shots), embedded Excel objects "
        "such as quota sheets, and Word comments. If an instruction lives only there, add it to the question's "
        "programmer notes in the editor, or handle it in Decipher."
    ),
    Spacer(1, 8),
    figure(
        "questionnaire",
        "The imported questionnaire",
        [
            "<b>Preview survey:</b> take the survey as a respondent, with routing, before anything is programmed.",
            "<b>Program in Decipher</b> plans the logic and builds the XML. Nothing is uploaded.",
            "<b>Download</b> as Word or PDF, with programmer notes kept apart from respondent text.",
            "<b>Helpful / Not helpful:</b> each asks why. Your reason is learned as a rule: what to keep, or what to change.",
            "<b>Save</b> your edits as a new version.",
            "<b>Add question.</b>",
            "<b>Question wording</b> as imported, editable in place.",
            "<b>Programmer notes:</b> the instructions programming reads. Edit them here if the file was unclear.",
            "<b>Move, delete, add option.</b>",
        ],
    ),
    figure(
        "g_logic",
        "Programming logic, and the passage it came from",
        [
            "<b>Programming logic</b> per question, in plain words: base, rows shown, ranges, terminates, rotation.",
            "<b>Edit logic</b> opens a form, so you correct the logic without touching XML. Corrections are learned.",
            "<b>Show in the file</b> highlights the question's wording in the original Word document.",
            "<b>Items that need a programmer's decision:</b> instructions the planner couldn't express. These become to-dos.",
        ],
        crop=0.74,
    ),
]

# ---------------------------------------------------------------- part 2
story += chapter(
    "2",
    "What it programs",
    "Everything below is planned from the programmer notes and written to XML by code, so the same instruction "
    "always gives the same XML. If a note asks for something on this list and the result is wrong, that's a "
    "planning mistake that Fix with AI or Edit logic will usually correct in one go.",
)
story += [
    grid(
        ["Area", "What it handles", "Typical notes it understands"],
        [
            [
                "Question types",
                "Single and multi select, grids, numbers (whole or with decimals), number lists with totals, "
                "single-line and essay text, ranking, dropdowns, hidden questions, display text",
                "\"SELECT ALL THAT APPLY\", \"DROPDOWN 18-99\", \"ALLOW 1 DECIMAL\"",
            ],
            [
                "Who sees it",
                "Conditions on any earlier answers, with and, or and not; bases from derived groups; a condition on "
                "a grid row (\"Q2.2=3\"). A condition on a question asked later is left off, with a to-do, rather "
                "than hiding the question from everyone",
                "\"ASK IF S3=1 OR 2\", \"ASK THOSE AWARE OF 2+ BRANDS\"",
            ],
            [
                "Rows and columns",
                "Rows piped from earlier answers (chosen, not chosen, rated top two), per-answer conditions, "
                "lists copied from earlier questions, randomizing rows and columns, anchors, keep-together groups, "
                "same order as another question, alphabetical order. A copied list keeps the question's own None and "
                "Not sure, always shown. A scale laid out across one table row is programmed as columns, and a scale "
                "written high to low is labelled by code (c5 = 5)",
                "\"SHOW BRANDS SELECTED AT Q3\", \"[INSERT PROVIDERS AWARE OF Q.47]\", \"RANDOMIZE, KEEP 98 AND 99 AT "
                "BOTTOM\", \"SAME ORDER AS Q5\"",
            ],
            [
                "Checks",
                "Ranges, totals, minimum and maximum answers, minimum and maximum characters, US ZIP codes "
                "(a 5-digit text box, leading zeros kept, even when the file asks for a number), exact digit counts, email, rank how many, custom checks, soft checks that "
                "ask the respondent to confirm, no-answer codes",
                "\"MUST SUM TO 100%\", \"RANGE 0-7\", \"5 DIGITS\", \"RANK TOP 3\", \"MIN 10 CHARACTERS\"",
            ],
            [
                "Exclusive and other",
                "Exclusive answers, other-specify boxes, None and Don't know anchored (house rules, applied in code)",
                "\"EXCLUSIVE\", \"OTHER (SPECIFY)\"",
            ],
            [
                "Terminates",
                "Terminate on an answer or a condition, immediately or at the end of the screener",
                "\"TERMINATE IF CODE 3\", \"TERMINATE AT END OF SCREENER\"",
            ],
            [
                "Autopunch",
                "Fixed codes, copying the only answer chosen at another question, zero for every item not chosen, "
                "and rank 1 when only one item was chosen",
                "\"IF ONLY ONE SELECTED AT CAT2, AUTOPUNCH\", \"AUTOPUNCH 0 FOR ITEMS NOT SELECTED\"",
            ],
            [
                "Piping",
                "Earlier answers and list items inserted into wording",
                "\"[INSERT BRAND FROM Q4]\"",
            ],
            [
                "Loops",
                "A block of questions asked once per item, from a fixed list or from the answers chosen at an earlier "
                "question, with the placeholder replaced and the order randomized if asked",
                "\"FOR EACH BRAND SELECTED AT Q3 ASK Q4-Q6\", \"[INSERT CATEGORY]\", \"RANDOMIZE ORDER\"",
            ],
            [
                "Section rotation",
                "Runs of questions shown as whole sections in random order",
                "\"ROTATE SECTIONS A, B AND C\"",
            ],
            [
                "Hidden variables",
                "Groups from conditions (segments, aware counts), sums, range midpoints, counts of answers chosen, "
                "straight-lining flags on grids, and the first answer given across questions (age from S1, T1 or "
                "B1). A name written with a leading underscore keeps its name without it",
                "\"HIDDEN: HEAVY USER = 3+ TIMES\", \"FLAG_SL: SAME ANSWER TO EVERY ATTRIBUTE\"",
            ],
            [
                "Look and feel",
                "Decipher dynamic questions: buttons (with buttons per row) on choices and grids, sliders on a "
                "rating or a number with its range, star ratings, card sorts on grids. Built in the newest "
                "versions that work at compat 153 (atm1d.11, atmtable.6, cardsort.8, sliderpoints.3, "
                "slidernumber.6, starrating.5). The data layout stays that of the plain question. A grid too wide "
                "for a phone gets a to-do suggesting a card sort",
                "\"SHOW AS BUTTONS, 3 PER ROW\", \"SLIDER 0-10\", \"STAR RATING\", \"CARD SORT\"",
            ],
            [
                "Long lists and lookups",
                "A long list as an autosuggest box (autosuggest.4) with its answer file; the data holds the code "
                "and the typed text, so a list other questions use stays a list. Lookup tables (ZIP code to "
                "region) uploaded on the Modules tab become a hidden question set filled with "
                "<font name='Mono'>File()</font>, usable in quotas and conditions",
                "\"TYPE TO SEARCH\", \"AUTOSUGGEST\"; a ZIP-to-region CSV",
            ],
            [
                "Shared text",
                "Error messages used twice or more and answer labels used three times or more are written once "
                "as <font name='Mono'>&lt;res&gt;</font> and reused",
                "Automatic; can be switched off",
            ],
            [
                "Languages",
                "Decipher's languages added to the same survey (<font name='Mono'>otherLanguages</font>, one "
                "LANGUAGE.xml per language, uploaded with the survey), from a translator sheet in Decipher's "
                "xlate layout, the questionnaire's translation, or an AI draft for review",
                "The Languages tab",
            ],
            [
                "Reporting",
                "Report-only variables as virtual questions (computed at download, so they can be added after "
                "launch), the report plan's banners offered as virtual questions, and short reporting labels "
                "written as <font name='Mono'>alt</font>, with SPSS label-length warnings",
                "The Reporting tab",
            ],
            [
                "Special requests",
                "A request in your own words is turned into test respondents first, then built with the "
                "planner's fields or with custom Decipher code (exec, validate, attributes, pipes, CSS) after a "
                "<font name='Mono'>CUSTOM</font> comment, until the tests pass",
                "\"Error if more than 3 brands at Q12 unless Other is picked\"",
            ],
        ],
        [0.17, 0.48, 0.35],
    ),
    Spacer(1, 10),
    KeepTogether([
    Paragraph("What the XML looks like", h2),
    Paragraph(
        "A loop over the brands chosen at Q3, from a test questionnaire. The planner turned the note "
        "<i>FOR EACH BRAND SELECTED AT Q3 ASK Q4</i> into the loop; the code wrote the XML. Brands not chosen, and "
        "None of these, aren't looped.",
        body,
    ),
    snippet(
        [
            '<loop label="L_Q4" vars="item">',
            '  <block label="BLK_L_Q4">',
            '    <radio label="Q4" optional="0">',
            "      <title>How satisfied are you with [loopvar: item]?</title>",
            '      <row label="r1" value="1">Very</row>',
            '      <row label="r2" value="2">Not</row>',
            "    </radio>",
            "    <suspend />",
            "  </block>",
            '  <looprow label="1" cond="Q3.r1"><loopvar name="item">Alpha</loopvar></looprow>',
            '  <looprow label="2" cond="Q3.r2"><loopvar name="item">Beta</loopvar></looprow>',
            "</loop>",
        ]
    ),
    Spacer(1, 6),
    Paragraph("And an autopunch copied from another question:", body),
    snippet(
        [
            "if CAT2.count == 1 and CAT2.r1:",
            "    CAT3.val = CAT3.r1.index",
        ]
    ),
    ]),
    Spacer(1, 8),
    tip(
        "<b>Where something is unclear, it asks rather than invents.</b> A note that names a question that doesn't "
        "exist, a loop with no list, or a copy from a question with a different list is caught by code checks after "
        "planning. The broken piece is set aside and becomes a to-do saying exactly what was wrong, so a bad "
        "instruction can never produce silently broken XML."
    ),
]

# ---------------------------------------------------------------- part 3
story += chapter(
    "3",
    "How it checks its own work",
    "Four checks run on every survey without Decipher, so you can trust the XML before it is ever uploaded. "
    "Each special request also gets its own test respondents. Two more checks use Decipher itself: live "
    "respondents on the uploaded survey, and a check before any update to a live one.",
)
story += [
    grid(
        ["Check", "What it catches", "When it runs"],
        [
            [
                "Code checks on the plan",
                "References to questions or codes that don't exist, loops without a list, autopunches from the wrong "
                "kind of question, conditions that can't be read",
                "After every planning round. Broken pieces become to-dos.",
            ],
            [
                "XML check",
                "Invalid XML, duplicate labels, conditions Decipher can't parse, missing settings",
                "Every time the XML is built.",
            ],
            [
                "Reviewer",
                "Instructions in the notes that the XML doesn't carry out: a missing base, the wrong rows piped, a "
                "range not set, a rotation forgotten",
                "Up to five rounds after the first build, and after every Fix with AI.",
            ],
            [
                "Logic test",
                "Respondents whose path through the XML differs from what the questionnaire says should happen, "
                "including quota cells filled from lookup tables",
                "When you press <b>Run logic test</b>, as often as you like.",
            ],
            [
                "Request checks",
                "A special request that the build doesn't carry out: the expected error, screen-out, piped "
                "text, rows shown or order",
                "Every time a request is built.",
            ],
            [
                "Live respondents",
                "Differences between the uploaded Decipher survey and the simulation: a path, an ending, an "
                "error, a style that doesn't show, text still in English in another language",
                "<b>Run live respondents</b> (Logic test tab), and <b>Check live</b> on a request or a language.",
            ],
            [
                "Live-survey check",
                "An update that would damage data already collected: a question, answer or loop item removed, a "
                "question renamed, a type changed, a code moved or reused for another answer",
                "Before every upload to a survey that is live or closed.",
            ],
        ],
        [0.2, 0.5, 0.3],
    ),
    Spacer(1, 10),
    Paragraph("How accurate is it?", h2),
    Paragraph(
        "We measure programming against surveys our own programmers built by hand. For 24 client questionnaires "
        "we have both the Word file and the finished Decipher XML. Quant OS programs each Word file from scratch, "
        "and the comparison engine (the same one behind <b>Compare XML</b>) checks the two files question by "
        "question: questions present, wording, logic and behaviour.",
        body,
    ),
    grid(
        ["Benchmark set", "Checks matched", "Notes"],
        [
            ["First 7 surveys", "85.7% on average", "All XML valid. To-dos down from 345 to 290 in the latest release."],
            ["Three newer surveys", "81.6%, 85.0%, 88.1%", "All XML valid."],
            ["Second set of 4", "89.8%", "When last measured."],
            ["Third set of 10", "89.2% on average (84.4% to 94.0%)", "25 November 2026. At first only 4 of the 10 imported; all 10 do now."],
        ],
        [0.26, 0.24, 0.5],
    ),
    Spacer(1, 6),
    Paragraph(
        "The gap to 100% is mostly not mistakes. Hand-built surveys name their helper variables differently, "
        "lay some questions out with custom styles, and include things the Word file never said (quotas, timers, "
        "panel redirects). Programmers also depart from the file: recoding Other to 98 and None to 99, fixing a typo "
        "in a condition, adding shuffles, or working from a newer version. Quant OS follows the file and flags what's "
        "unclear, so those differences are expected. Each release is checked against the same surveys, so a change that makes any of them "
        "worse doesn't ship.",
        body,
    ),
    figure(
        "g_logic_test",
        "Logic test: hundreds of test respondents in seconds",
        [
            "<b>Respondents:</b> 200 to 2,000 simulated respondents.",
            "<b>Run logic test.</b> Each respondent takes the XML as Decipher would; their answers are then checked against the questionnaire's own bases, terminates and derived groups.",
            "<b>The result:</b> the share whose path matched, and each problem with the question, how many respondents it affects, and an example.",
            "<b>Screened out</b> by the XML and by the questionnaire. Most respondents are steered past the screener so the whole survey is tested.",
            "<b>How many saw each question,</b> questionnaire against XML.",
        ],
    ),
]

# ---------------------------------------------------------------- part 4
story += chapter(
    "4",
    "What it can't do yet",
    "We'd rather you know the limits up front than find them in field. Everything here becomes a to-do or is "
    "refused outright; none of it is silently approximated.",
)
story += [
    grid(
        ["Limit", "What happens today", "What to do"],
        [
            [
                "Quotas",
                "Programmed into quota.xls from the quota notes, and least-fill assignment through it; limits "
                "can be edited and applied. Minimums with no cap become to-dos.",
                "Check the quota sheets on the Overview tab before upload.",
            ],
            [
                "MaxDiff and conjoint",
                "Programmed from a design generated here or uploaded as Excel. Scoring the data is not built.",
                "Analyse the data in your usual MaxDiff or conjoint tool.",
            ],
            [
                "Timers, carousels and other custom layouts",
                "One-off instructions outside what the logic can describe. They become to-dos. Buttons, sliders, "
                "stars, card sorts, autosuggest lists and ZIP lookups are now built (Part 2).",
                "Write it on the Requests tab, or do it in Decipher, then <b>Mark done</b>.",
            ],
            [
                "Newest Decipher style versions",
                "Our surveys are compat 153, so styles use the newest versions that work there; Decipher's "
                "newest need compat 154 or 155.",
                "Raise compat in Decipher if you need a newer style.",
            ],
            [
                "Changing a survey in field",
                "A change that loses collected data is stopped. Repair keeps removed questions and answers "
                "switched off and restores old labels and codes; an answer code that now means something else "
                "can't be repaired.",
                "Give the new answer a new code, or upload anyway (the override is recorded).",
            ],
            [
                "Images, embedded Excel objects, Word comments",
                "Not read from the file.",
                "Add images, MP3 audio and video links on the survey's Media tab; put other instructions in the "
                "question's programmer notes.",
            ],
            [
                "Loops in testing",
                "Loops are programmed, but the Logic test and the preview skip looped questions, with a note. "
                "Synthetic data does ask each loop once per item. The Logic test also skips select-all grids.",
                "<b>Run live respondents</b> on the uploaded survey: they take every loop pass.",
            ],
            [
                "Helper variable names",
                "Hidden variables use the questionnaire's names or our own, not necessarily the ones a programmer "
                "would choose.",
                "Rename in the XML if your data processing expects specific names.",
            ],
            [
                "Decipher upload errors",
                "Repairs are structural only: required attributes, tags in the wrong parent, attributes or styles "
                "your account doesn't allow. Wording, codes and routing are never changed to get past an error.",
                "When those repairs can't help, an AI fix makes small edits from Decipher's errors (each listed as "
                "AI fix) and uploads again, at most twice. If an error remains, the Fix with AI box takes your note "
                "and any missing file.",
            ],
            [
                "Judgement calls",
                "The planner is a language model, so an unusual or ambiguous note can be misread. The reviewer and "
                "the Logic test catch most of these, but not every one.",
                "Read the plain-words logic on key questions (screener, bases, terminates) before upload.",
            ],
        ],
        [0.24, 0.43, 0.33],
    ),
    Spacer(1, 10),
    caution(
        "<b>Always test before launch.</b> Quant OS uploads to a test survey for exactly this reason. Run the survey "
        "in Decipher's test mode, check quotas and anything listed above, and launch as you normally would. Nothing "
        "in Quant OS launches a survey."
    ),
]

# ---------------------------------------------------------------- part 5
story += chapter(
    "5",
    "Fix with AI",
    "Fix with AI is the fastest way to clear to-dos that are planning mistakes. It works on the questions you "
    "pick, and only those.",
)
story += [
    Paragraph("What it does", h2),
    *steps(
        [
            "Takes each to-do you selected as a problem to fix, for its question.",
            "Plans those questions' logic again, with the to-dos in front of it. Your selected to-dos count as your "
            "instructions from then on, so the reviewer holds later rounds to them as well.",
            "Runs the same code checks and rebuilds the XML.",
            "Has the reviewer read the rebuilt XML of those questions. Anything it still finds stays on the list, "
            "marked as found by the reviewer.",
        ]
    ),
    Spacer(1, 4),
    Paragraph(
        "It takes under a minute for a handful of questions. It never uploads, never changes question wording or "
        "answer codes, and never drops a to-do you didn't select.",
        body,
    ),
    grid(
        ["Good for", "Not for"],
        [
            [
                "A missing or wrong base (\"ASK IF\" not applied)",
                "Timers, custom styles and layouts (quotas have their own Edit limits)",
            ],
            [
                "Rows piped from the wrong question, or not piped",
                "MaxDiff or conjoint designs (use the Designs tab)",
            ],
            [
                "A range, total or character limit that wasn't set",
                "Anything that depends on an image or a spreadsheet the file didn't include",
            ],
            [
                "Randomization, anchors, same-order rules",
                "Survey-wide to-dos (such as on a hidden variable): only question to-dos can be fixed this way",
            ],
            [
                "Autopunches, terminates, loops described in the notes",
                "Instructions the notes never gave: add them to the programmer notes first",
            ],
        ],
        [0.5, 0.5],
        first_bold=False,
    ),
    Spacer(1, 8),
    tip(
        "<b>If a to-do comes back after Fix with AI, stop pressing it.</b> It's almost always outside what the logic "
        "can describe. Do it in Decipher and press <b>Mark done</b>, or correct the logic yourself with <b>Edit logic</b>."
    ),
    figure(
        "g_todos",
        "The To-dos tab",
        [
            "<b>Open and Done.</b> To-dos are grouped by question and say whether the planner left it or the reviewer found it.",
            "<b>Search</b> by question id or text.",
            "<b>Fix with AI</b> on one to-do, or on several selected together.",
            "<b>Mark done</b> for what you've handled in Decipher or don't need. The XML comment goes; <b>Reopen</b> brings it back.",
            "<b>Select several</b> to fix or mark them together. Every change rebuilds the XML; nothing is uploaded.",
        ],
    ),
]

# ---------------------------------------------------------------- part 6
story += chapter(
    "6",
    "Your workflow",
    "This is the quickest way from a client's Word file to a test survey you're happy with. Most surveys need "
    "steps 1 to 6 in Quant OS and a short finishing pass in Decipher.",
)
story += [
    *steps(
        [
            "<b>Import.</b> Attach the .docx and type <i>Use this questionnaire</i>. Spot-check a few questions with "
            "<b>Show in the file</b>. If a note was unclear in the file, fix it in the programmer notes now: it's "
            "cheaper than fixing the XML later.",
            "<b>Program.</b> Press <b>Program in Decipher</b> and let the review rounds finish.",
            "<b>Triage the To-dos tab.</b> Read down the list once and sort each to-do into one of three piles: "
            "a planning mistake (Fix with AI), something you can state exactly (Edit logic), or something for "
            "Decipher (Mark done after you've done it).",
            "<b>Fix with AI in batches.</b> Select all the planning mistakes and fix them together. Check what's "
            "left.",
            "<b>Edit logic for the precise ones.</b> The form covers bases, piped rows, ranges, terminates and "
            "randomization. Corrections here are learned for the next questionnaire.",
            "<b>Run the Logic test.</b> Fix each problem it lists, then run it again until the match is complete or "
            "the remaining differences are ones you expect.",
            "<b>Check quotas and designs.</b> The Overview tab shows the quota sheets (<b>Edit limits</b> to change them); the <b>Designs</b> tab holds each MaxDiff or conjoint design, generated or uploaded.",
            "<b>Add what the notes can't say.</b> Special cases on the <b>Requests</b> tab, translations on "
            "<b>Languages</b>, report labels and report-only variables on <b>Reporting</b>, type-and-pick lists "
            "and lookup tables on <b>Modules</b>.",
            "<b>Upload to Decipher</b> as a test survey (quota.xls, language and lookup files go with it), or download the XML and quota.xls and import them yourself.",
            "<b>Run live respondents</b> on the uploaded survey, and <b>Check live</b> each language.",
            "<b>Finish in Decipher:</b> timers and the other one-offs. Mark each to-do done as you go.",
            "<b>Updating in field?</b> Upload as usual: the survey is checked against its live version first, "
            "and you choose <b>Repair and upload</b> or <b>Upload anyway</b> if anything would damage the data.",
            "<b>Compare your final XML.</b> Load it into <b>Compare XML</b> to see, question by question, what you "
            "changed. It's a quick last check that nothing was lost, and it shows us what to improve.",
        ]
    ),
    Spacer(1, 6),
    Paragraph("Edit the notes or edit the logic?", h2),
    grid(
        ["", "Edit programmer notes", "Edit logic"],
        [
            [
                "Use when",
                "The instruction is missing or unclear in the file",
                "The instruction was clear but the logic is wrong",
            ],
            [
                "What happens",
                "Programming plans the question again from the new notes",
                "Your logic is used as is, and the XML is rebuilt",
            ],
            [
                "Learning",
                "None. The notes are the new source",
                "Your correction is learned as a rule for later questionnaires",
            ],
        ],
        [0.18, 0.41, 0.41],
    ),
    Spacer(1, 8),
    figure(
        "g_logic_edit",
        "Edit logic",
        [
            "<b>The logic form:</b> who sees the question, rows piped from an earlier answer, ranges, terminates and randomization.",
            "<b>Done editing</b> returns to the plain-words summary. Press Save on the questionnaire to keep the change.",
        ],
    ),
    figure(
        "g_decipher",
        "Upload, keep or download",
        [
            "<b>Survey tabs:</b> Overview, To-dos, Logic test, Designs and Compare XML; newer tabs add Requests, Media, Languages, Reporting and Modules.",
            "<b>Upload to Decipher</b> creates or updates a test survey; a live survey is checked first. If Decipher rejects the file, the part it names is repaired, then fixed with AI, and tried again.",
            "<b>Keep XML only</b> keeps the XML without uploading.",
            "<b>Download XML</b> to import it yourself; <b>Preview survey</b> to click through the built survey.",
        ],
    ),
    figure(
        "g_compare",
        "Compare XML against your finished survey",
        [
            "<b>Choose file</b> or paste XML, then <b>Compare</b>. The file is used for this comparison only and isn't saved.",
            "<b>Match:</b> the share of checks that agree, overall and by area.",
            "<b>Filter</b> to differences, or questions only in one file.",
            "<b>Side by side:</b> each question's XML from both files, changed lines highlighted.",
        ],
    ),
    figure(
        "learned_rules",
        "Learned rules: how your corrections carry forward",
        [
            "<b>Rules</b> learned from import fixes and from logic corrections made before programming.",
            "<b>Progress:</b> corrections needed per 10 questions over time. Lower is better.",
            "<b>Search</b> and filter rules by kind.",
            "<b>Learned from:</b> the example behind each rule, what was planned, and what was correct.",
            "<b>Switch off</b> any rule that is wrong. A project can also opt out of learning.",
        ],
    ),
]

# ---------------------------------------------------------------- part 7
story += chapter(
    "7",
    "Quick reference",
    "Each kind of issue, and the fastest place to fix it.",
)
story += [
    grid(
        ["You notice", "Fix it with"],
        [
            ["A question's wording doesn't match the Word file", "The questionnaire editor (and tell us with Not helpful: this shouldn't happen)"],
            ["A note was unclear or missing in the file", "Edit the programmer notes, then program again"],
            ["A base, piped list, range or terminate is wrong", "Fix with AI, or Edit logic if you know exactly what it should be"],
            ["A to-do the reviewer found", "Fix with AI"],
            ["A to-do that came back after Fix with AI", "Do it in Decipher, then Mark done"],
            ["A special case the notes can't express", "Requests tab: write it in your own words"],
            ["Buttons, a slider, stars or a card sort", "Write it in the programmer notes, then Plan again"],
            ["Translations for another market", "Languages tab, then Check live"],
            ["Report-only variables, short data labels", "Reporting tab"],
            ["A long list to type into, a ZIP-to-region lookup", "Modules tab"],
            ["An update to a survey already in field", "Upload: the live check offers Repair and upload"],
            ["Timers, layout; images, audio, video", "Decipher, then Mark done; media on the Media tab"],
            ["A quota limit to change", "Overview tab: Edit limits, then Apply limits in Decipher"],
            ["A MaxDiff or conjoint design to replace", "Designs tab: Generate again, or Upload design (.xlsx)"],
            ["Respondents routed the wrong way", "Logic test: open the problem, fix the question it names, run again"],
            ["Decipher rejects the upload", "Fix with AI on the Overview tab: add a note or the missing file"],
            ["Planned before an improvement", "To-dos tab: Plan again"],
            ["A learned rule keeps making the same mistake", "Learned rules: switch it off"],
        ],
        [0.45, 0.55],
    ),
    Spacer(1, 4),
    Paragraph("Where to find each tool", h2),
    grid(
        ["Tool", "Where"],
        [
            ["Show in the file, Edit logic", "The questionnaire output, on each question"],
            ["Program in Decipher", "The questionnaire output, at the top"],
            ["To-dos, Requests, Logic test, Designs, Media, Languages, Reporting, Modules, Compare XML", "The Decipher survey output, tabs at the top"],
            ["Quota sheets, Edit limits, Download quota.xls", "The Decipher survey output, Overview tab"],
            ["Upload, Keep XML only, Download XML, Preview survey", "The Decipher survey output, Overview tab"],
            ["Learned rules", "The projects panel, at the bottom"],
        ],
        [0.45, 0.55],
    ),
    Spacer(1, 12),
    tip(
        "<b>Tell us what it got right and wrong.</b> Every rating, its reason, and every logic correction is read, and the "
        "benchmark surveys are re-run before each release. The to-do count has fallen from 880 to 670 across the "
        "benchmarks this way, and your feedback is how it keeps falling."
    ),
]


def build() -> None:
    doc = BaseDocTemplate(
        str(OUT),
        pagesize=letter,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=0.98 * inch,
        bottomMargin=0.9 * inch,
        title="Quant OS for Decipher programmers",
        author="b3 Intelligence",
        subject="What Quant OS programs from a Word questionnaire, its limits, and how to fix issues",
    )
    frame = Frame(
        doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f",
        leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0,
    )
    doc.addPageTemplates(
        [PageTemplate(id="cover", frames=[frame], onPage=cover), PageTemplate(id="inner", frames=[frame], onPage=inner)]
    )
    doc.build(story)
    print("built", OUT)


build()
