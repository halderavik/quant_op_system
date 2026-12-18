**Subject:** P#16126 If You Care – updated XML and response to your review

Hi team,

Thank you for both review sheets. We went through all 72 points (37 in the If You Care sheet, 35 in the SP sheet) and updated the survey. It's ready for another manual review.

**Updated link:** https://selfserve.decipherinc.com/survey/selfserve/563/2612100?list=0

**Attached:**
- **IYC_16126_survey_fixed.xml:** the survey now on the link.
- **IYC_16126_quota_fixed.xls:** the quota file.
- **IYC_16126_review_response.xlsx:** each of your points with its status, what we changed, and a screenshot from our live test run as proof. It also has the hidden values we read back from the data.

**Where things stand**
- **Fixed, 69 of 72.** We rechecked every point on 16 Dec against the final XML and on the live survey (two completes and two screen-outs, every page checked), and tested the boost again with Main set to full.
  - Hidden punching is fixed for S2a, S3_STATE, S3a, the region marker, S10a, Q1a, Q1b, Q8a, Q10a, Q11, and the brand lists for Q24–Q27.
  - Every hidden question is on its own page.
  - The intro is back, the S3 box is smaller, and bold words and bold pipes match the document.
  - Every question has an italic instruction that starts with "Please" and ends with a full stop.
  - Q12a is a loop with an Other box, Q14–Q16 and Q21–Q23 now show, and Q17 has category headers that shuffle as groups.
  - Q19, Q20 and Q33 are corrected.
  - No more fatal errors at QTA_Video_Display, HV_CreatorVideo or Q16_ORDER.
  - The XML now has no res tags, no redundant optional/atleast attributes, and no cond that only repeats the rowCond. The hidden rows show brand names, and the loop conditions are exact lists.
  - **Q2 and Q5 are now loops**, as the SP standards ask: one screen per category at Q2 and one per product at Q5. Q5 uses Decipher's standard "I don't know". Both were tested live. The data variables are now Q2_1r1–Q2_3r3 and Q5_1–Q5_4, with Q5 "I don't know" in noanswerQ5_1_r99–noanswerQ5_4_r99.
- **Waiting on input, 3 of 72:** S11, the template and hSample, and the ZIP standard. Details below.

**Also updated, outside your lists**
- **Quotas:**
  - Main had no limit. It's now capped at 1,200, with the boost at 300 and the total at 1,500, matching Q10a and the quota tab.
  - Once Main is full, If You Care buyers move to the boost automatically and everyone else is marked over quota. We tested both cases with Main set to full.
- **Q29:** control outlet removed, as the client asked.
- **Programmer comments:** we removed the out-of-date programmer comments from the XML. The questionnaire's own programming notes stay as comments.

**What we need to finish**
1. **S11 typing tool.** The client says it's ready and will send it by email.
2. **Q35 pack image.** We need the current If You Care pack family image. Until then the question shows a "file not supplied yet" note.
3. **Q31 creator videos (video A, 51 sec; video B, 31 sec).** Decipher only takes video through its Video Player element. The file is uploaded in the system file manager and hosted by Forsta, and Forsta charges a usage fee for each video file (your account manager has the pricing). A plain upload to the survey's static files is refused. Please choose one:
   - **Decipher Video Player:** confirm the fee is OK, and we'll upload both videos and set up Q31 with it. It also records the play count and time watched for each respondent.
   - **Hosted links:** send links for both videos (YouTube unlisted, Vimeo or a public MP4 URL), and we'll use our own player.
   - Until then, Q31 shows a still frame. Either way, Continue stays hidden until the video ends.
4. **Q33 product images.** We need the website product images, if images are still wanted. For now the products show as text under category headers.
5. **Template and sample source.** Please send your standard Decipher template and the URL variable that carries the sample source, so we can code hSample.
6. **ZIP setup (optional).** Your standard ZIP setup, if it differs from ours: a 5-digit check, PR and territories screened out, and state, division and region taken from the ZIP.
7. **Instruction wording (optional).** Please confirm our standard instruction wording, or send your list.
8. **Full-size images (optional).** The full-size Busy Philipps photo and ad files the client offered.

The link is a fresh copy of the survey with no data, so quota counts start at zero. The screenshots in the workbook come from our live test run on our test copy (survey 261233), which has the same XML, quota file and images.

Thanks,
[Your name]
