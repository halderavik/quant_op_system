# Survey QA: reviewer standards and the live check

The scripting reviewers' feedback on P#16126 (If You Care) and the SP study found problems that the logic test can't see. The logic test checks who is asked what. These problems are about how Decipher runs and shows the survey. Three steps now catch them before a survey goes to reviewers.

## 1. Standards check (every build)

`backend/app/engines/review_standards.py` reads the survey XML. `compile_decipher` runs it on every build. A **blocker** fails the build; anything else is a warning.

| Check | Blocker | Why |
|---|---|---|
| A hidden question shares a page with a visible one | yes | QA testers see it unfilled and submit it blank, and code on that page can't read it. Every hidden question gets its own page. |
| Code reads a question on the page that defines it (`S3a.any`, `HV.r2`) | yes | Decipher refuses it: "Data reference to X which does not have data yet". Reads through `.attr(...)` or `.rows` are allowed. |
| Code fills a hidden question before the survey reaches it | yes | Decipher refuses it. The fill code goes after the question. |
| Some answers of a list are in a `<group>` and others aren't | yes | Decipher refuses it. Other and None get a last group. |
| Formatting written as text (`&lt;b&gt;`) | yes | Respondents see the tags. |
| Placeholders left in respondent text (`[INSERT ...]`, `[BRAND]`) | yes | |
| Square brackets in an `alt` or `title` attribute | yes | Decipher reads them as markup. On P#16126 the page stopped with a fatal error. |
| An image the survey shows has no file (when the file list is known) | yes | Respondents see a broken image. |
| The instruction isn't in italics | no | House style. |
| `optional="0"`, or `atleast="1"` on a checkbox | no | These only restate Decipher's defaults. |
| A loop row tests its item as text (`'[loopvar: label]' in '12'`) | no | Item 1 also matches `'12'` once a loop passes 9 items. Use a list: `in ('1', '2',)`. |
| A visible question has no instruction, or its instruction lacks "Please" or a closing full stop | no | Both review sheets asked for one on every question, in the same wording. |
| Piped text in a title isn't bold | no | Reviewers asked for pipes and loop items in bold. Pipes inside `${...}`, and loop values that are sentences or "(e.g., ...)" asides, are left alone. |
| Other / None / Don't know closing a shuffled list isn't anchored | no | Reviewers asked for "Other Private Label/Store Brand" and "Other (Specify)" to stay last (Q20). Only the closing run of the list is checked; grouped lists are left to their groups. |

`decipher_quota.quota_wiring_issues` checks that quota.xls and the `<quota>` calls fit together:
- every sheet is called;
- every marker is defined;
- every row a marker reads exists (this was the fatal "Label r18 not found");
- no call comes before a question it reads.

The quota planner flags a group left without a limit when the notes give it a target on its own line. On P#16126, "natural fallout | N=1,200" was planned without a cap. "Natural fallout" means the group's make-up isn't controlled, not that its count is unlimited.

## 2. Live check on the test survey

`live_respondent.run_live_respondents` now watches every page through `page_watch` and reports `page_problems`:
- images that didn't load;
- formatting shown as text;
- placeholders or unresolved pipes;
- Decipher's fatal-error page;
- a hidden question shown to respondents.

Run it after every upload to the test survey, and read back the hidden values with the tagged-record check.

Two traps found on P#16126:
- **A screenshot can't prove over quota.** On a test survey with no exit links, over-quota and screen-out respondents see the same default "Survey Completed - Thank You" page. Check the record's status (1 screen-out, 2 over quota, 3 complete) and its markers instead.
- **Least-fill assignments can land the same way.** Two respondents both got Q16 order 1. Keep sending respondents until each half (or cell) has been seen at least once.

## 3. Before a survey goes to the reviewers

1. The build passes with no standards blockers.
2. The XML is accepted by Decipher on the test survey (`validate=true`).
3. Run at least two qualifying respondents and one per screen-out to the end. No page problems, and one visible question per page unless the questionnaire puts several on one screen.
4. Read back the hidden values and quota markers from the data. Read each cell's limit back from Decipher's quota report and compare it with the questionnaire and the team's quota tab.
5. Compare punch codes against the questionnaire, and look at a screenshot of every image, grid and grouped list.
6. List anything that can't be fixed with its reason. Usually this is a file or a decision the client hasn't supplied.
7. When reviewers send feedback, turn each point into a check you can run, as `deliverables/IYC_16126/tools/review_check.py` does: one line per point against the XML, plus checks on every page the live respondents saw. Bold words are checked in the rendered page, not only in the XML. Steer at least one respondent into every conditional question a point names (Q17a needed grocery chosen at Q17).
8. For a boost or other "when X is full" rule, set the limit to the current count on a test survey, run one respondent down each path, read the status and markers, and set the limit back.
9. Test on a test copy, then deliver a fresh survey built from the same files, so the link the reviewers get starts with no data. Decipher's API can't clear data, and a reset in the web interface also deletes anyone else's runs. Confirm the delivered copy's survey.xml matches byte for byte, and that its quota limits match.

## What the generator now does by default

- Hidden helpers go just before the question that first uses them. The questionnaire's own hidden questions keep their place. The fill code follows the hidden question, then a page break.
- Piped lists keep the questionnaire's codes and get a condition on each row.
- Bold, italic and underline from the Word file are kept as markup. Pipes and loop items are bold. Instructions are italic and end with a full stop.
- Category headings become `<group>` headers. A shuffled list shuffles `rows,groups`, with Other in a last group.
- A resource (`res`) is used only for answer labels of 60 or more characters used 3 or more times.
- Text before the first question becomes an intro screen.
- A write-in per item ("SHOW FOR EACH IMAGE", "3 boxes per category") is a loop, one screen per item, as the SP reviewers asked. Items follow the earlier answer through each looprow's `cond`. Boxes fill in order, and the first box is required when the question is. "I don't know" is Decipher's `<noanswer>`. Data: `Q2_1r1` and on for boxes, `Q5_1` for one box, `noanswerQ5_1_r99` for "I don't know".
- A ZIP question gets a 5-digit box (size 5) with the 5-digit check, whether it was imported as a number or as text.
- A shuffled grid keeps the Other / None rows that close its list last, as a plain list does.
- MaxDiff and conjoint screens get a standard instruction too.
- Every visible question has an italic instruction in standard wording for its type ("Please select one.", "Please select all that apply.", "Please select one answer per row.", "Please type your answer.", "Please rank your top three."). Instruction sentences that open with a bare verb (Select, Move, Enter, ...) get "Please".

## Known limits (P#16126)

- **Video:** Decipher refuses video files in a survey's static files ("File not allowed in static directory"). Its Video Player element takes .mp4 or .mov through the system file manager; Forsta hosts them and charges a usage fee for each video. Otherwise use a hosted link (YouTube unlisted, Vimeo, public MP4) and our own player. Ask before uploading, because of the fee.

## Reviewer corrections the generator still can't make on its own (18 Dec)

A rebuild of P#16126 from the stored questionnaire with today's generator passes every compile-time point. These points still depend on the questionnaire, the plan or a team decision:
- **From the Word import:** bold words, the intro screen and category group names come from the import. A questionnaire imported before 16 Dec lacks them; import it again.
- **A region marker** (`hRegion`) is only built when the plan lists it.
- **Q12a-style per-brand follow-ups** stay a grid when the questionnaire says grid; the reviewers preferred a loop per brand.
- **Half the sample with a reversed scale** (SP Q16) needs the team to say when to do it.
- **Helper lists named "Brand code N"** and their row order come from the plan; check them by eye.
- **Placeholders such as `[INSERT: better / worse]`** stop the build until the questionnaire says what to show.
