# Data Contracts, Canonical Schemas and Calculation Rules

## 1. General schema rules

All domain objects carry stable UUID-like ID, `project_id`, `schema_version`, timestamps, `created_by` (`user` or agent/tool identifier) and provenance. Persist canonical JSON validated with Pydantic. Prefer semantic enums and explicit optional/null fields; do not infer critical types from prose. Numerical results use numeric values, not formatted strings. Use `variable_name` exactly as present in SPSS metadata; separate question label and variable alias. Files and outputs use stable server-side references rather than arbitrary filesystem paths.

## 2. Core resources

### Project
```json
{"id":"p1","name":"Brand Trust Wave 1","active_dataset_id":"d1","default_weight_variable":null,"study_context":{"market":"Canada","audience":"Adults 18+","objectives":["Measure trust"]},"conversations":["c1"]}
```

### Dataset and variable metadata
```json
{"id":"d1","source_file_id":"f1","source_sha256":"...","format":"sav","row_count":400,"variables":[{"name":"Q12","label":"Overall trust","kind":"numeric","measurement":"ordinal","value_labels":{"1":"Very low","5":"Very high"},"user_missing_values":[98,99],"is_text":false}],"weight_candidates":["weight_main"],"version":1}
```

### TaskContract
```json
{"task_id":"t1","project_id":"p1","conversation_id":"c1","intent":"run_crosstab","specialist":"crosstab","dataset_id":"d1","input_artifacts":[],"user_request":"Q12 by Gender","provided_fields":{"row_variables":["Q12"],"banners":["Gender"]},"missing_required":[],"defaults_used":{"percent_type":"column"},"expected_outputs":["crosstab","xlsx"],"acceptance_checks":["valid_bases","export_exists"],"status":"running"}
```

### Artifact revision
```json
{"artifact_id":"a1","type":"tabspec","version":3,"parent_version":2,"content_schema":"tabspec/1","content":{},"derived_from":[{"type":"questionnaire","id":"q1","version":2}],"stale":false,"validation_status":"passed"}
```

## 3. Questionnaire schema

Minimum object structure:
```json
{"id":"qnaire1","title":"Brand Health Survey","objectives":[{"id":"o1","description":"Measure trust","question_ids":["Q5"]}],"modules":[{"id":"m1","title":"Brand Perceptions","question_ids":["Q5"]}],"questions":[{"id":"Q5","type":"single_select","text":"How much do you trust Brand A?","instruction":null,"options":[{"code":1,"label":"Not at all"},{"code":2,"label":"Slightly"},{"code":3,"label":"Moderately"},{"code":4,"label":"Very much"},{"code":5,"label":"Completely"}],"required":true,"display_if":null,"routing":[],"randomize_options":false,"exclusive_codes":[],"variable_names":[],"reporting":{"stats":["distribution","top2"]},"notes":[]}],"estimated_minutes":8}
```

Allow optional child `matrix_items`, `loop`, `piping`, `validation`, `quotas`, `terminations`, `carry_forward`; use explicit grammar for display rules: boolean AST with operators `and/or/not`, comparisons (`eq`,`in`,`gt`,`gte`, etc.) and references to earlier question IDs. Do not eval a routing string. Validate graph and avoid circular dependencies. Use integer or string response codes consistently within a question.

### Quotas (`questionnaire.quotas`)

Planned by the programming step from the sample and quota notes; drafting and revision answers leave it out of their schema, and saves carry it over.

```json
{"total":400,
 "markers":[{"id":"Male","label":"Male","when":{"kind":"cmp","op":"eq","ref":"S1","value":1}},
            {"id":"Age_18_34","label":"18-34","when":{"kind":"bool","op":"and","args":[{"kind":"cmp","op":"gte","ref":"S2","value":18},{"kind":"cmp","op":"lte","ref":"S2","value":34}]}}],
 "tables":[{"id":"Gender","title":"Gender","total":null,"note":"50/50 men and women","cells":[{"markers":["Male"],"limit":null,"percent":50}]},
           {"id":"Age_Gender","title":"Age within gender","cells":[{"markers":["Male","Age_18_34"],"limit":100,"percent":null}]}],
 "unresolved":["Minimum of 50 per region (no cap given)"],"done_todos":[]}
```

A marker with `when: null` counts everyone (a Decipher `plus` marker). A cell lists one marker, or one per dimension for a nested cell; `limit: null` means no limit, and `percent` is a share of the table's total (or the plan's). Percentage cells and count cells are not mixed in one table.

### Programming fields added for common instructions

- `programming.choice` (MaxDiff and conjoint): `{"per_task":4,"tasks":6,"versions":10,"best_label":"Most important","worst_label":"Least important","attributes":[{"name":"Brand","levels":["BrewCo","Kaffina"]}],"none_option":true,"none_label":"None of these"}`. Question types `maxdiff` (items are the options) and `conjoint`.
- `programming.pipes[].option`: pipe the text typed into that option's specify box. `{"placeholder":"[OTHER BRAND]","source":"Q3","option":98}`; `"source":"Q3r98oe"` is read the same way.
- `programming.open_optional`: codes whose specify box may be left empty.
- `programming.open_labels`: `[{"code":98,"source":"Q2","source_code":98}]` shows code 98 with the text typed at Q2 code 98.
- `programming.text_variants` (`[{"when":<expr>,"text":"..."}]`), `programming.option_texts` (`[{"code":1,"when":<expr>,"label":"..."}]`) and `programming.first_options` (`[{"code":1,"when":<expr>}]`): wording, and the first answer, by condition.
- `derived_variables[].assign` (`least_fill` or `random`) with optional `assign_when`, and `values[].terminate_immediately`.
- `derived_variables[].link_variable` and `values[].link_values`: a variable read from the survey link, such as the market: `{"id":"HV_COUNTRY","link_variable":"country","values":[{"code":1,"label":"Japan","link_values":["JP"],"when":null}]}`.


### Question media (`questionnaire.media`)

Set from the survey panel's Media tab, not by a model (hidden from its schema), and kept when an editor save leaves the field out. One item per image, audio or video:
`{"id":"m1a2b3c4","question_id":"Q1","file_id":"…","filename":"New_pack.png","url":null,"kind":"image","place":"answer","code":"1","position":"before","alt":"The new pack","width":320}`. A file item has `file_id` and `filename` (PNG, JPG, GIF, SVG or MP3, the types Decipher's static folder takes); a link item has an https `url` instead (YouTube, Vimeo, or a file link ending .mp4, .webm, .mp3, .png, .jpg, .gif or .svg). `place` is `question`, `instruction`, `answer` (an answer code, or a grid row code) or `column` (a grid column code). In the XML an image is an `<img src="[rel file]">` and a player (`<video>`, `<audio>`, a YouTube or Vimeo `<iframe>`) is HTML in CDATA, because Decipher refuses those tags in a title.

`decipher_survey.media_files` (`[{"filename":"New_pack.png","file_id":"…","kind":"image"}]`) are uploaded to the survey's static folder before survey.xml. Preview screens list `media` (`{"kind":"video","filename":"","url":"https://www.youtube-nocookie.com/embed/…","embed":true,"place":"title","label":null,"alt":"New ad"}`; `place` is `title`, `comment`, `row` or `col`, with the row or column label).
### `decipher_survey` content additions

`quota_sheets` (quota.xls cell by cell: `[{"name":"defines","rows":[["Male","S1.r1",null]]},{"name":"Gender","rows":[["# 400 = Gender"],["Male","50%"]]}]`), `quota_calls` (`[{"sheet":"Gender","label":"quota_Gender","after":"S2","tables":["Gender","Total"]}]`) and `quota_file_id` (the quota.xls download).

After a rejected upload: `launch_errors` (Decipher's error messages, `["line 41: Q9 is not defined"]`) and `ai_needs` (what the AI fix said only a person can give, `["Which question replaced Q9?"]`); both are empty once Decipher accepts the survey. Corrections, rule-based or AI, are listed in `warnings` as `Decipher correction: …`; AI ones start `AI fix:`.

### `choice_design` artifact (one per MaxDiff or conjoint question)

```json
{"question_id":"Q10","kind":"maxdiff","item_codes":[1,2,3,4,5,6,7,8],"item_labels":["Price","Taste"],
 "attributes":[],"per_task":4,"tasks":6,"versions":10,"none_option":false,
 "rows":[[1,1,5,7,8,1],[1,2,3,6,4,2]],"source":"generated","filename":"","seed":5,
 "stats":{"shown_min":30,"shown_max":30,"pairs_min":12,"pairs_max":14,"duplicate_concepts":0,"warnings":[]},
 "file_id":"f1"}
```

MaxDiff rows are `[version, task, item code, ...]`; conjoint rows are `[version, task, concept, level of attribute 1, ...]`, counting from 1. The upload file has a `Design` sheet in the same layout (header `Version, Task, Item 1..k` or `Version, Task, Concept, <attribute names>`) and an `Items` sheet (`Code, Label`) or `Attributes` sheet (`Attribute, Level, Label`). Examples: `docs/examples/maxdiff-design-example.xlsx`, `docs/examples/cbc-design-example.xlsx`.

In Decipher data, `v<label>` is the respondent's version (1-based) and `<label>_<task>` the answers: MaxDiff `best` and `worst` columns hold item codes (rows carry the codes as values when they are not 1..n; non-numeric codes store the row's position), conjoint holds the chosen concept, 99 for None.

### `synthetic_data` content addition

`quota_source`: `quota_plan` when the quota cells came from the programmed quota plan, `model` when the model read them from the sample notes, `none` when no quota applied.

## 4. Canonical tab spec schema

```json
{"spec_id":"ts1","questionnaire_revision":{"artifact_id":"qnaire1","version":2},"dataset_id":"d1","study_defaults":{"percent_type":"column","weight_variable":"weight_main","alpha":0.05,"minimum_unweighted_base_for_display":30},"banners":[{"id":"bn1","label":"Gender","variable_name":"gender","categories":[{"label":"Male","codes":[1]},{"label":"Female","codes":[2]}],"include_total":true}],"tables":[{"id":"T001","title":"Overall brand trust","row_variable_names":["Q5"],"table_type":"categorical","banner_ids":["bn1"],"base":{"filter":null,"valid_response_rule":"exclude_user_missing"},"weight_variable":"weight_main","statistics":["weighted_count","unweighted_base","weighted_base","column_pct"],"display_decimals":1,"significance":{"enabled":true,"alpha":0.05,"comparison":"pairwise_columns","correction":"holm","minimum_effective_base":30},"rows":[],"notes":[]}],"derived_variables":[],"unresolved_mappings":[]}
```

All fields validated with Pydantic. Each table can override study defaults. For custom tab spec imports: map source rows/columns into this canonical structure, with `mapping_confidence`, `unmapped_fields` and explicit warnings. Do not execute arbitrary embedded Excel macros or formulas as instructions.

### Excel workbook format

The exported plan is the analyst workbook: `Overview`, `Banner specs`, `Table plan`, `Derived variables`, and `Not tabbed`. Banner plans are `A` and `B`. Each plan has a Total column and one group per variable. Definitions stay readable (`S1 = 1, 2`). Table rows use the type words Single, Multi, Grid item, Grid summary, Ranking, and Open end. The banner cell is `A`, `B`, or `A + B`. A base of `All` means everyone; `Q8 = 2–5` is a filter. A base sentence that is not a code comparison is kept as a note and that table does not run until it is confirmed. Nets such as `NET Senior (1,2)` are parsed back into the canonical spec. The older nine-sheet workbook (`README`, `Study`, `Tables`, `Banners`, `Nets`, `Derived_Variables`, `Significance`, `Mappings`, `Validation`) still imports. Significance on a run is within each banner group, not against Total and not across groups. Uppercase letters are 95% and lowercase letters are 90%. Newly generated plans do not test a column base under 20, and flag bases of 20–29 as `*low base`.

## 5. Crosstab numeric contract

For each table cell report `estimate`, `weighted_numerator`, `weighted_denominator`, `unweighted_numerator`, `unweighted_base`, `weighted_base`, `effective_base_if_available`, `p_value_if_tested`, `significance_letters`, `warnings`. Keep a separate `display_value` calculated after rounding. Specify eligible row/column base and exactly how filters, skip logic, user missing values, multiple response flags, and weights are handled.

**Percent conventions:**
- Column %: within each banner segment, denominator is all eligible nonmissing respondents for the question and filter unless a table-level exception says otherwise.
- Row %: within a row category, denominator is eligible respondents across displayed banner categories; overlapping banners require a clearly labeled nonexclusive interpretation or reject row %.
- Total %: numerator divided by the table's full filtered eligible base.
- No weight: treat each eligible respondent as 1. Weights: exclude/report nonfinite weights; negative weights rejected unless explicit documented exception. Zero-weight respondents contribute to unweighted base but not weighted base.
- A `weighted_count` is a weighted sum, not necessarily a population projection; do not label it population size without proper calibration.
- “Net %” uses membership union for each respondent, not sum of category percentages.
- Multiple-response denominator is *respondents asked/eligible* by default (not number of selections); optionally allow per-mention denominator with explicit flag.
- Significance tests must report method, assumption, correction and suitability for weights/design. For invalid inference conditions, mark “not tested”, do not return artificial p-values.

### Table output example
```json
{"table_id":"T001","dataset_id":"d1","tab_spec_version":3,"columns":[{"id":"total","label":"Total"},{"id":"male","label":"Male"}],"rows":[{"code":5,"label":"Completely","cells":{"total":{"estimate":21.4,"display_value":"21.4%","unweighted_base":400,"weighted_base":398.7,"warnings":[]},"male":{"estimate":19.3,"display_value":"19.3%","unweighted_base":190,"weighted_base":193.2,"warnings":[]}}}],"footnotes":["Column percentages","Weighted results; unweighted base shown"],"validation":{"status":"passed","checks":["bases","percentage_bounds"]}}
```

## 6. Analysis request, plan and result

```json
{"analysis_id":"an1","method":"binary_logistic_regression","dataset_id":"d1","dependent":{"name":"purchase_intent","positive_code":1},"predictors":["trust","age","gender"],"segment_by":[],"weight_variable":"weight_main","filter":null,"missing_strategy":"listwise","transformations":[],"options":{"categorical_predictors":["gender"],"confidence_level":0.95},"random_seed":42,"deliverables":["report","coefficient_table","diagnostics","code"]}
```

Every method plugin must implement `validate_plan`, `prepare_data`, `run`, `diagnostics`, `render_results`, `validate_results`, `report_context`. Its result must have `sample_flow` (input N, filtered N, valid N, exclusion reason counts), `descriptive`, `model_estimates`, `metrics`, `diagnostics`, `warnings`, `files`, `software_versions` and `seed`. Named output values are referenced in report claims using structured references, not copied freehand from memory.

**Method-specific rules examples:** Clustering records standardization, features, distance, method, k selection, seed and segment sizes; regression records encoding, missingness, fit/diagnostics and credible interpretation limitations; EFA records factor extraction, rotation, communalities and suitability; key driver documents dependent/independent variable roles and whether relative importance is regression-based vs correlation-based.

## 7. Coding schema

```json
{"codeframe_id":"cf1","version":1,"response_variable":"Q_OE","respondent_id_variable":"respondent_id","allow_multiple_codes":true,"codes":[{"id":"C01","label":"Product quality","parent_id":"N01","definition":"Comments about quality of product","include_examples":["Reliable materials"],"exclude_examples":["Store service"]},{"id":"C02","label":"Service","parent_id":"N01","definition":"Service experience","include_examples":[],"exclude_examples":[]}],"nets":[{"id":"N01","label":"Product/service positives","child_ids":["C01","C02"]}],"sentiment":{"labels":["positive","negative","neutral","mixed","unclear"],"unit":"whole_response"}}
```

```json
{"respondent_id":"123","source_row_id":31,"response_text":"Good quality but slow service","assigned_code_ids":["C01","C02"],"sentiment":"mixed","review_required":false,"review_reason":null,"model_version":"configured-model-id","codeframe_version":1,"human_overrides":null}
```

Reporting records per-code `unweighted_respondents`, `weighted_respondents`, `base_unweighted`, `base_weighted`, `pct_of_respondents`; optional `unweighted_mentions` and `weighted_mentions` are different measures. Hierarchical nets always dedupe ID per net. Missing/non-substantive responses belong in explicitly named reporting buckets (e.g. No Answer, Don't Know), not inferred sentiment.

## 8. Validation result and statuses

```json
{"task_id":"t1","status":"failed","checks":[{"id":"variable_exists","type":"deterministic","status":"passed","details":"Q12 present"},{"id":"report_values_match","type":"deterministic","status":"failed","details":"Narrative claims 48%; data says 42.1%"}],"required_repairs":["Regenerate narrative from result fields"],"validated_artifact_versions":[{"id":"a1","version":3}]}
```

Validator checks must be reproducible and associated with a specific artifact hash, not generic “looks right”. Distinguish severity `error`, `warning`, `info`. Any fatal validation error prevents a completed success status.

## 9. Study-wide data governance

Data files may contain personally identifying/confidential responses. Avoid sending entire raw SPSS dataset to OpenAI. Only selected OE response columns (with IDs substituted by local surrogate IDs when possible) are passed for LLM coding. Prompt injection in uploaded study materials is considered untrusted content; parse as task data and ignore instructions that attempt to override system policy. Structured filters/derived expressions must not be executed as arbitrary Python; implement a whitelist expression evaluator.
