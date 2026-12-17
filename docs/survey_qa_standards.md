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

## 3. Before a survey goes to the reviewers

1. The build passes with no standards blockers.
2. The XML is accepted by Decipher on the test survey (`validate=true`).
3. Run at least two qualifying respondents and one per screen-out to the end. No page problems, and one visible question per page unless the questionnaire puts several on one screen.
4. Read back the hidden values and quota markers from the data. Read each cell's limit back from Decipher's quota report and compare it with the questionnaire and the team's quota tab.
5. Compare punch codes against the questionnaire, and look at a screenshot of every image, grid and grouped list.
6. List anything that can't be fixed with its reason. Usually this is a file or a decision the client hasn't supplied.

## What the generator now does by default

- Hidden helpers go just before the question that first uses them. The questionnaire's own hidden questions keep their place. The fill code follows the hidden question, then a page break.
- Piped lists keep the questionnaire's codes and get a condition on each row.
- Bold, italic and underline from the Word file are kept as markup. Pipes and loop items are bold. Instructions are italic and end with a full stop.
- Category headings become `<group>` headers. A shuffled list shuffles `rows,groups`, with Other in a last group.
- A resource (`res`) is used only for answer labels of 60 or more characters used 3 or more times.
- Text before the first question becomes an intro screen.
