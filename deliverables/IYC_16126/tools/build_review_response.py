"""Build IYC_16126_review_response.xlsx: every reviewer point, what was done, and proof.

Usage (from deliverables/IYC_16126):
    python tools/build_review_response.py

Reads the screenshots in review_evidence/ (live run on selfserve/563/261233) and writes
IYC_16126_review_response.xlsx next to the survey files.
"""
import pathlib

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from PIL import Image

HERE = pathlib.Path(__file__).resolve().parents[1]
SHOTS = HERE / "review_evidence"
OUT = HERE / "IYC_16126_review_response.xlsx"
LINK = "https://selfserve.decipherinc.com/survey/selfserve/563/2612100?list=0"

FIXED_LIVE = "Fixed - verified on live link"
FIXED_XML = "Fixed - verified in XML"
FIXED_DATA = "Fixed - verified in live data"
KEPT = "Kept as is - reason given"
INPUT = "Needs your input"

# (question, reviewer comment, status, what we did, screenshots)
IYC = [
    ("Before S1", "The intro text is missing.", FIXED_LIVE,
     "The intro text from the questionnaire now shows on its own screen before S1.", ["A_001_.png"]),
    ("S2a", "The hidden punching feature is not working.", FIXED_DATA,
     "S2a is coded from the age at S2 on its own page. Live data: age 40 -> S2a=4 (35-44), age 30 -> 3 (25-34), age 19 -> 1 (Under 21, screened out).", []),
    ("S3", "The box size should be smaller.", FIXED_LIVE,
     "The ZIP box is now 5 characters wide.", ["A_004_S3.png"]),
    ("S3_STATE", "The hidden punching logic is not working.", FIXED_DATA,
     "Coded from the ZIP. Live data: 15213 -> 1 (Pennsylvania); 90210 -> 9 (Other state).", []),
    ("S3a", "The hidden punching logic is not working.", FIXED_DATA,
     "Census division coded from the ZIP. Live data: 15213 -> 8; 90210 -> 1.", []),
    ("Region", "Region hidden marker is not coming based on zip code.", FIXED_DATA,
     "hRegion and the Region quota marker come from the ZIP. Live data: 15213 -> Northeast (/Region/Region_r4); 90210 -> West (/Region/Region_r1).", []),
    ("S6, S8, Q6a, Q12, Q17 / General", "The RI text must be in italics, as specified in the document.", FIXED_LIVE,
     "Every respondent instruction is in italics and ends with a full stop.",
     ["A_007_S6.png", "A_009_S8.png", "A_021_Q6a.png", "A_026_Q12.png", "A_036_Q17.png"]),
    ("S10a", "The hidden punching logic is not working.", FIXED_DATA,
     "S10a is coded on its own page after the questions it reads. Live data: both completes coded 2 (All other) from their answers.", []),
    ("Q1", "S10a and Q1 are appearing on the same page.", FIXED_LIVE,
     "Every hidden question has its own page; Q1 is alone on its screen.", ["A_012_Q1.png"]),
    ("S11", "The question is missing.", INPUT,
     "S11 is coded with the client's typing tool, which the client says is ready and will send by email. We need that file to program S11.", []),
    ("Q1a", "The hidden punching logic is not working.", FIXED_DATA,
     "Coded from Q1. Live data: both completes coded r1-r3 from their Q1 answers.", []),
    ("Q1b", "The hidden punching logic is not working.", FIXED_DATA,
     "Coded from Q1. Live data: complete A coded r1 and r2.", []),
    ("HID_Q25a_CURRENT", "Extra question is appearing after Q1. Please check.", FIXED_LIVE,
     "Hidden questions are never shown. The live check looks at every page for a hidden question on screen; none appeared in any of the four test runs.", ["A_012_Q1.png", "A_Q2_loop_2.png"]),
    ("Q2", "The question is not appearing because the hidden punching logic for Q1a is not working.", FIXED_LIVE,
     "Q2 now asks each category coded at Q1a, one screen per category.", ["A_Q2_loop_2.png", "B_Q2_loop_1.png"]),
    ("Q2", "Question text and option text not as per the document; option text must be bold as per the doc.", FIXED_LIVE,
     "Question text matches the document; the category name is bold with its examples.", ["A_Q2_loop_2.png"]),
    ("Q3", "The word 'seen' must be in bold.", FIXED_LIVE, "'seen' is bold.", ["A_016_Q3.png"]),
    ("Q4", "The word 'purchased' must be in bold.", FIXED_LIVE, "'purchased' is bold.", ["A_017_Q4.png"]),
    ("Q6", "The word 'just' must be in bold.", FIXED_LIVE, "'just' is bold.", ["A_020_Q6.png"]),
    ("Q6a", "'from an eco-friendly or environmentally friendly brand' must be bold.", FIXED_LIVE,
     "The phrase is bold.", ["A_021_Q6a.png"]),
    ("Q8a", "The hidden punching logic is not working.", FIXED_DATA,
     "Brand buyer coded from Q8. Live data, checked against each Q8 answer: A bought If You Care (Q8 r1) -> Q8a r1, plus r15; B bought brands 5, 8, 10, 14, 18 -> Q8a r3, r5, r7, r9, r11.", []),
    ("Q10a", "The hidden punching logic is not working.", FIXED_DATA,
     "Code 1 (Main) until Main reaches 1,200. After that, If You Care buyers (Q8a=1) are coded 2 (Boost, 300) and everyone else is over quota at the end of the screener. Retested on 16 Dec with the final XML and Main set to full: the If You Care buyer was coded 2 and completed in the boost (data: status complete, marker /Boost/If_You_Care_Boost); the non-buyer was over quota after the screener (data: status over quota, marker OQ /Boost/Main_Full_Other). With Main open, both completes coded 1.", []),
    ("Q11", "The hidden punching logic is not working.", FIXED_DATA,
     "Up to 2 categories: the ones they buy If You Care in first, then least fill. Live data: A coded r1 and r3; B coded r2 and r3.", []),
    ("Q12", "The instruction text must be in italics.", FIXED_LIVE,
     "The instruction is italic and now reads '... Please select all that apply.'", ["A_026_Q12.png"]),
    ("Q12a", "The brand pipe should be in the question text, and it should be asked in a loop.", FIXED_LIVE,
     "One screen per brand selected at Q12, with the brand piped in bold (loop agreed with the client on 12/03).", ["A_027_Q12a_2.png", "B_025_Q12a_6.png"]),
    ("Q12a", "Other (Specify): specify box missing.", FIXED_LIVE,
     "Other (Specify) has its text box; Don't remember is last.", ["A_027_Q12a_2.png"]),
    ("Q14-Q16", "These questions are not appearing in the link.", FIXED_LIVE,
     "Asked for each category assigned at Q11, with the lowercase category and examples piped in, as the client asked on 12/06.",
     ["A_030_Q14_1.png", "A_031_Q15_1.png", "A_032_Q16_1.png"]),
    ("Q17", "The words 'typically purchase' must be in bold.", FIXED_LIVE, "'typically purchase' is bold.", ["A_036_Q17.png"]),
    ("Q17", "KEEP CATEGORIES TOGETHER is not working.", FIXED_LIVE,
     "Category headers show, categories shuffle as whole groups (names shuffle within), and Other stays last. Compare the two respondents' orders.",
     ["A_036_Q17.png", "B_034_Q17.png"]),
    ("Q17a", "The words 'grocery stores or supermarkets' must be in bold.", FIXED_LIVE,
     "Bold in the question text. Asked when grocery is chosen at Q17.", ["A_037_Q17a.png"]),
    ("Q19", "Other (Specify) option missing from the list.", FIXED_LIVE,
     "Other (Specify) is in every category list, after Other Private Label/Store Brand.", ["A_039_Q19_1.png", "A_040_Q19_2.png", "A_041_Q19_3.png"]),
    ("Q19_2", "Beyond Gourmet is extra; not in the list for Food Prep & Storage.", FIXED_LIVE,
     "Beyond Gourmet removed from Food Prep & Storage.", ["A_040_Q19_2.png"]),
    ("Q20", "[INSERT: parchment baking paper or sheets / sandwich or snack bags]: piped text should be bold.", FIXED_LIVE,
     "The piped product is bold.", ["A_042_Q20_1.png", "A_043_Q20_2.png"]),
    ("Q20_1", "Other (Specify) should stay at the end of the list.", FIXED_LIVE,
     "Other Private Label/Store Brand and Other (Specify) stay last; the brands shuffle.", ["A_042_Q20_1.png"]),
    ("Q20_2", "Other Private Label/Store Brand and Other (Specify) should stay at the end.", FIXED_LIVE,
     "Both stay last; the brands shuffle.", ["A_043_Q20_2.png"]),
    ("Q21/Q22/Q23", "These questions are not appearing in the link.", FIXED_LIVE,
     "Asked on separate screens with the same brand order on all three, as the client asked on 12/03.",
     ["A_044_Q21.png", "A_045_Q22.png", "A_046_Q23.png"]),
    ("Q24/Q25/Q25a/Q26/Q27", "Hidden punching logic not working, so these questions are not shown as per the PN.", FIXED_LIVE,
     "Brand lists are coded before each question. Q24 loops over the core brands. Q25 and Q26 loop by assigned category with If You Care (if aware) and up to 3 competitors by least fill. Q27 is asked once with If You Care (if aware) and up to 2 competitors, as the client asked on 12/06.",
     ["A_048_Q24_1.png", "A_049_Q25_1.png", "A_053_Q26_1.png", "A_055_Q27.png"]),
    ("Q33", "Question formatting is incorrect (see screenshot: broken images).", FIXED_LIVE,
     "Products show as text under their category headers; categories shuffle and Other stays last. The note 'INCLUDE PRODUCT IMAGES FROM THE WEBSITE' still needs the image files.",
     ["A_080_Q33.png"]),
]

SP = [
    ("HV_CreatorVideo", "A fatal error occurs at the quota 'QTA_Video_Display'.", FIXED_LIVE,
     "The quota sheet and its markers match. No fatal errors in any test run; both creator videos are assigned and counted.", ["A_076_Q31_Q_4a.png", "B_058_Q31_Q_4a.png"]),
    ("HV_CreatorVideo", "Fatal error: 'Label r18 not found in question hSample'.", FIXED_LIVE,
     "hSample has every row the quota file reads (including r18, RFG). A new check fails the build if a quota reads a row that does not exist.", []),
    ("Q16_ORDER", "Fatal error: 'Label r18 not found in question hSample'.", FIXED_DATA,
     "Same fix. Q16_ORDER is assigned without error in every test run (1 or 2 by least fill).", ["B_Q16_order2.png"]),
    ("Intro_1", "The informational text is missing.", FIXED_LIVE, "Intro screen before S1.", ["A_001_.png"]),
    ("S1", "The respondent instruction (RI) is missing.", FIXED_LIVE, "S1 shows 'Please select one.'", ["A_002_S1.png"]),
    ("General", "Unnecessary res tags; static text can be written directly.", FIXED_XML,
     "No res tags remain; all text is written directly.", []),
    ("General", "Built from the initial template, not our standard templates. hSample is created but no sample source is passed.", INPUT,
     "Please share your standard Decipher template and the URL variable that carries the sample source. We will fit the survey to the template and code hSample from that variable.", []),
    ("General", "Hidden question punching is at the end of the survey or below the question; it should follow the standard placement.", FIXED_XML,
     "Each hidden question sits just before the question that first uses it (the questionnaire's own hidden questions stay where the document puts them), on its own page, with its code right after it.", []),
    ("General", "optional=\"0\" is used where an answer is mandatory; redundant.", FIXED_XML, "Removed; none left.", []),
    ("S3", "The zip code setup does not follow our standards.", INPUT,
     "S3 now uses a 5-character box with a 5-digit check (leading zeros kept); PR and the territories screen out; state, division and region come from the ZIP. If your standard ZIP setup differs, please send it and we will match it.", ["A_004_S3.png"]),
    ("General", "The word 'Please' is missing from the RIs, as required by the client standards.", FIXED_LIVE,
     "Every instruction starts with 'Please' (35 updated).", ["A_Q2_loop_2.png", "A_026_Q12.png"]),
    ("General", "Suspend tags missing between the hidden questions and the main questions.", FIXED_XML,
     "Page breaks around every hidden question. A new check fails the build if a hidden question shares a page with a visible one.", []),
    ("Q2", "Should be built as a loop rather than validations and a text grid.", FIXED_LIVE,
     "Q2 is now a loop (L_Q2): one screen per category coded at Q1a, in random order, with Brand 1-3 boxes. Brand 1 is required and boxes fill in order; tested live (empty Brand 1 shows 'Please name at least one brand.'). Data: Q2_1r1-Q2_3r3.",
     ["A_Q2_loop_2.png", "B_Q2_loop_1.png", "Q2_loop_error.png"]),
    ("Q3/Q4", "Images are placed in the question text; use the standard approach.", FIXED_LIVE,
     "Each product image is now its own row.", ["A_016_Q3.png", "A_017_Q4.png"]),
    ("Q5", "This question should be set up as a loop.", FIXED_LIVE,
     "Q5 is now a loop (L_Q5): one screen per product seen at Q3, with the product image, a text box and Decipher's standard 'I don't know' (noanswer). The custom script and hidden Q5_DK question are gone. Tested live: 'I don't know' moves on without text. Data: Q5_1-Q5_4, noanswerQ5_N_r99.",
     ["A_Q5_loop_3.png", "Q5_loop_dont_know.png"]),
    ("Q24_CORE_BRAND", "Options are not in the sequence of the labels.", FIXED_XML, "Rows are now in label order.", []),
    ("General", "Hidden multi-selects use both atleast=\"0\" and optional=\"1\"; remove the extra attribute.", FIXED_XML, "Removed; none left.", []),
    ("Hid_Q26_1-Hid_Q26_3 / Hid_Q27 / Hid_Q27_N", "Options should show brand names, not 'Brand Code 1-10'.", FIXED_XML,
     "All 34 rows show brand names. Hid_Q27_N keeps 1/2/3 because it is a count.", []),
    ("General", "rowCond is not used properly.", FIXED_XML,
     "rowCond is used only to show rows picked at an earlier question; base conditions are separate.", []),
    ("General", "cond and rowCond used together in a few questions.", FIXED_XML,
     "Removed the cond where it only repeated the rowCond (Q5, Q13, Q21, Q22, Q23). Q6a and Q8 keep both because None of these/Other always show and would otherwise appear on their own.", []),
    ("General", "RIs missing in a few questions; an RI must be present for every question.", FIXED_LIVE,
     "Every visible question has an RI (33 added) in the standard wording for its type.", ["A_004_S3.png", "A_016_Q3.png", "A_038_Q18.png"]),
    ("General", "RIs are inconsistent: full stop in some and not others.", FIXED_XML, "Every RI ends with a full stop.", []),
    ("Q19_[loopvar: label]", "Row conditions are incorrect; confusing with more than 10 loop rows and may create extra variables.", FIXED_XML,
     "Conditions are now exact lists, e.g. '[loopvar: label]' in ('1', '3',), not text matches. Each brand keeps one code across categories so the data lines up; a brand not offered in a category is blank. A new check flags text-match loop conditions.", []),
    ("General", "RIs do not comply with the B3 standard.", FIXED_LIVE,
     "Standard wording by question type: 'Please select one.', 'Please select all that apply.', 'Please select one answer per row.', 'Please type your answer.', 'Please rank your top three.' Please tell us if your standard wording differs.", ["A_038_Q18.png"]),
    ("Q13", "cond and rowCond are not both required.", FIXED_XML, "cond removed; rowCond kept.", ["A_029_Q13.png"]),
    ("Q14", "Text formatting is missing from the Qtext.", FIXED_LIVE, "Category pipe and 'the first time' are bold.", ["A_030_Q14_1.png"]),
    ("Q15", "Text formatting is missing from the Qtext.", FIXED_LIVE, "Category pipe and 'used before' are bold.", ["A_031_Q15_1.png"]),
    ("General", "atleast=\"1\" and optional=\"0\" should not be used together.", FIXED_XML, "Neither is used.", []),
    ("Q16", "PN '[FOR HALF SAMPLE SHOW OPTIONS AS 1-2-3-4-5 AND FOR THE OTHER HALF AS 5-4-3-2-1]' not implemented; rflip can be used.", FIXED_LIVE,
     "Half see 1-5 and half 5-1, balanced by least fill and stored in Q16_ORDER (tested live: order 1 shows 1-5, order 2 shows 5-1). We reverse the order with an exec instead of rflip so the assignment is stored; answer codes are the same either way.",
     ["A_032_Q16_1.png", "B_Q16_order2.png"]),
    ("Q17", "Text formatting is missing from the Qtext.", FIXED_LIVE, "'typically purchase' is bold.", ["A_036_Q17.png"]),
    ("Q17", "Row grouping randomization is not working correctly.", FIXED_LIVE,
     "Categories shuffle as whole groups with the names shuffled inside; Other stays last.", ["A_036_Q17.png", "B_034_Q17.png"]),
    ("Q17", "Category headers are not displaying.", FIXED_LIVE, "Headers show above each group.", ["A_036_Q17.png"]),
    ("General", "Text formatting missing from the Qtext across questions.", FIXED_LIVE,
     "Bold, italic and underline from the document are kept everywhere.", ["A_016_Q3.png", "A_021_Q6a.png", "A_030_Q14_1.png"]),
    ("Q18", "The RI is missing.", FIXED_LIVE, "'Please rank your top three.'", ["A_038_Q18.png"]),
    ("Loop", "Piped text within loops does not stand out; it should be bold.", FIXED_LIVE,
     "Every piped item (brand, category, product) is bold.", ["A_027_Q12a_2.png", "A_030_Q14_1.png", "A_042_Q20_1.png"]),
]

ALSO = [
    ("Quotas", FIXED_DATA,
     "Main 1,200 (it had no limit), Boost 300, Total 1,500, matching Q10a and your quota tab. Once Main is full, If You Care buyers go to the boost automatically and others are over quota (tested with Main full). The 'not a category shopper' 1,000 caps and the If You Care parchment/sandwich counts are as in your quota tab."),
    ("Q29", FIXED_XML, "Control outlet removed, as the client asked on 12/05."),
    ("Q31 creator videos", INPUT,
     "Decipher only takes video through its Video Player element: the mp4 is uploaded in the system file manager and hosted by Forsta, with a usage fee for each video file (Forsta help: Video Player Element). A plain upload to the survey's static files is refused ('File not allowed in static directory'). Options: confirm the fee and we upload both creator videos (51s and 31s) and use the Video Player, which also records play count and time watched; or send hosted links (YouTube unlisted, Vimeo, or a public MP4 URL) for our own player. Until then Q31 shows a still frame; either way Continue stays hidden until the video ends."),
    ("Q35", INPUT, "Current pack family image not supplied; the question shows 'If You Care pack family image (file not supplied yet)'."),
    ("Q18 unranked = 0", KEPT, "Left to data processing after fielding, as agreed with the client on 12/09."),
    ("Programmer notes", FIXED_XML, "Removed 135 out-of-date generator to-do comments from the XML; the questionnaire's own programming notes stay as comments."),
]

NEEDS = [
    ("S11", "The typing tool (client said it is ready and will email it).", "S11 cannot be programmed without it."),
    ("Q35", "Current If You Care pack family image (parchment, sandwich/snack bags, coffee filters).", "Shows a 'file not supplied yet' note until then."),
    ("Q33", "Product images from the website, if images are still wanted.", "Products show as text under category headers."),
    ("Q31", "Creator video A (51s) and B (31s): either OK the Forsta usage fee to host them in Decipher's Video Player element, or send hosted links (YouTube unlisted, Vimeo or public MP4 URLs).", "A still frame shows until then."),
    ("Q31 / Q30", "Full-size Busy Philipps photo and ad files (the client offered on 12/06).", "Current files are used; they will be swapped in."),
    ("Template / hSample", "Your standard Decipher template, and the URL variable that carries the sample source.", "Needed to match your template and code hSample."),
    ("S3", "Your standard ZIP setup, if it differs from what is described.", "Optional."),
    ("RIs", "Confirm the standard RI wording, or send your list.", "Optional."),
]

HIDDEN = [
    ("Variable", "Complete A (female, 40, ZIP 15213)", "Complete B (male, 30, ZIP 90210)", "Screen-out C (ZIP 00901)", "Screen-out D (age 19)"),
    ("Status", "Complete", "Complete", "Terminated (Puerto Rico)", "Terminated (under 21)"),
    ("S2a", "4 (35-44)", "3 (25-34)", "4", "1 (Under 21)"),
    ("S3_STATE", "1 (Pennsylvania)", "9 (Other state)", "9", "-"),
    ("S3a", "8", "1", "-", "-"),
    ("hRegion / Region marker", "4 Northeast / Region_r4", "1 West / Region_r1", "-", "-"),
    ("S10a", "2", "2", "-", "-"),
    ("Q1a", "r1, r2, r3", "r1, r2, r3", "-", "-"),
    ("Q1b", "r1, r2", "-", "-", "-"),
    ("Q8a", "r1, r15", "r3, r5, r7, r9, r11", "-", "-"),
    ("Q10a / quota", "1 Main / Category_Consumers", "1 Main / Category_Consumers", "-", "-"),
    ("Q11", "r1, r3", "r2, r3", "-", "-"),
    ("HV_BlockOrder", "1", "1", "-", "-"),
    ("HV_CreatorVideo", "1", "1", "-", "-"),
    ("Q16_ORDER", "1 (1-2-3-4-5)", "1 (1-2-3-4-5); a third run got 2 (5-4-3-2-1)", "-", "-"),
    ("Q24_CORE_BRAND", "10 (Melitta)", "8 (Glad)", "-", "-"),
    ("Q27_BRANDS", "r1 If You Care, r12 PaperChef, r10 Melitta", "r8 Glad, r5 Chemex, r10 Melitta", "-", "-"),
]

HEAD = Font(bold=True, color="FFFFFF")
FILL = PatternFill("solid", fgColor="1F4E78")
COLORS = {FIXED_LIVE: "C6EFCE", FIXED_XML: "C6EFCE", FIXED_DATA: "C6EFCE", KEPT: "FFEB9C", INPUT: "F8CBAD"}
WRAP = Alignment(wrap_text=True, vertical="top")


def header(ws, names, widths):
    ws.append(names)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
        cell = ws.cell(row=1, column=i)
        cell.font, cell.fill, cell.alignment = HEAD, FILL, WRAP
    ws.freeze_panes = "A2"


wb = Workbook()
summary = wb.active
summary.title = "Summary"
shots_ws = wb.create_sheet("Screenshots")
anchor_of = {}


def add_shot(name):
    """Embed one screenshot on the Screenshots sheet; return its cell."""
    if name in anchor_of:
        return anchor_of[name]
    row = 1 + 32 * len(anchor_of)
    shots_ws.cell(row=row, column=1, value=name).font = Font(bold=True)
    path = SHOTS / name
    thumb = SHOTS / "_thumbs" / name
    thumb.parent.mkdir(exist_ok=True)
    im = Image.open(path)
    im.thumbnail((720, 560))
    im.save(thumb)
    picture = XLImage(str(thumb))
    shots_ws.add_image(picture, f"A{row + 1}")
    anchor_of[name] = f"A{row}"
    return anchor_of[name]


def item_sheet(title, items, source):
    ws = wb.create_sheet(title)
    header(ws, ["#", "Question", f"Reviewer comment ({source})", "Status", "What we did / how it was checked", "Screenshots"],
           [5, 18, 48, 24, 70, 34])
    for n, (q, comment, status, done, shots) in enumerate(items, 1):
        ws.append([n, q, comment, status, done, ", ".join(shots)])
        r = ws.max_row
        for c in range(1, 7):
            ws.cell(row=r, column=c).alignment = WRAP
        ws.cell(row=r, column=4).fill = PatternFill("solid", fgColor=COLORS[status])
        if shots:
            cell = add_shot(shots[0])
            for s in shots[1:]:
                add_shot(s)
            link = ws.cell(row=r, column=6)
            link.hyperlink = f"#Screenshots!{cell}"
            link.font = Font(color="0563C1", underline="single")
    return ws


iyc_ws = item_sheet("IYC review", IYC, "P#16126 If You Care Automation Feedback")
sp_ws = item_sheet("SP review", SP, "SP Automation XML review feedback")

also = wb.create_sheet("Also changed")
header(also, ["Item", "Status", "Detail"], [22, 24, 110])
for item, status, detail in ALSO:
    also.append([item, status, detail])
    for c in range(1, 4):
        also.cell(row=also.max_row, column=c).alignment = WRAP
    also.cell(row=also.max_row, column=2).fill = PatternFill("solid", fgColor=COLORS[status])

need = wb.create_sheet("Needed from you")
header(need, ["Item", "What we need", "Effect until then"], [20, 80, 60])
for row in NEEDS:
    need.append(list(row))
    for c in range(1, 4):
        need.cell(row=need.max_row, column=c).alignment = WRAP

hidden = wb.create_sheet("Hidden values (live data)")
header(hidden, list(HIDDEN[0]), [26, 34, 34, 26, 22])
for row in HIDDEN[1:]:
    hidden.append(list(row))

wb.move_sheet("Screenshots", offset=len(wb.sheetnames))

# Summary
counts = {}
for _, _, status, _, _ in IYC + SP:
    counts[status] = counts.get(status, 0) + 1
summary.column_dimensions["A"].width = 34
summary.column_dimensions["B"].width = 90
rows = [
    ("P#16126 If You Care - response to XML review", ""),
    ("Survey link (updated)", LINK),
    ("XML", "IYC_16126_survey_fixed.xml"),
    ("Quota file", "IYC_16126_quota_fixed.xls"),
    ("Live test", "Full recheck on 16 Dec: every point checked against the XML (tools/review_check.py) and on every page of two completes and two screen-outs on our test copy (selfserve/563/261233, same XML, quota file and images as the link above, which has no data); every page checked for hidden questions, broken images, visible tags, placeholders and errors; hidden values read back from the data."),
    ("Points reviewed", f"{len(IYC)} (IYC sheet) + {len(SP)} (SP sheet) = {len(IYC) + len(SP)}"),
]
rows += [(status, str(n)) for status, n in sorted(counts.items())]
rows += [("Needed from you", f"{len(NEEDS)} items - see 'Needed from you'")]
for a, b in rows:
    summary.append([a, b])
summary["A1"].font = Font(bold=True, size=14)
for r in range(2, summary.max_row + 1):
    summary.cell(row=r, column=1).font = Font(bold=True)
    summary.cell(row=r, column=2).alignment = WRAP
summary["B2"].hyperlink = LINK

wb.save(OUT)
print(OUT, "items:", len(IYC), len(SP), "screenshots:", len(anchor_of), counts)
