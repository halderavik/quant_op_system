/** API calls for the logic test, tracking, translation, and segmentation. */

async function parse<T>(response: Response): Promise<T> {
  const body = (await response.json().catch(() => ({}))) as { error?: { message?: string } };
  if (!response.ok) {
    throw new Error(body.error?.message || "The request failed.");
  }
  return body as T;
}

function send(url: string, body: unknown, method = "POST"): Promise<Response> {
  return fetch(url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

// ---------------------------------------------------------------- logic test

export type LogicIssue = {
  question_id: string;
  kind: string; // xml_hides, xml_shows, xml_continues, xml_terminates, quota_gap, virtual_code, exercise checks
  count: number;
  message: string;
  examples: Record<string, string>[];
};

export type LogicQaResult = {
  respondents: number;
  agreement: number | null;
  terminated: { expected: number; xml: number };
  issues: LogicIssue[];
  questions: { question_id: string; label: string; expected: number; xml: number }[];
  never_shown: string[];
  written_base_without_logic: string[];
  warnings: string[];
  survey_version: number | null;
  questionnaire_version: number;
};

export async function runLogicQa(projectId: string, respondents = 400): Promise<LogicQaResult> {
  return parse(await send(`/api/projects/${projectId}/decipher/qa`, { respondents }));
}

export type LiveRespondent = {
  respondent: number;
  live_ending: string;
  offline_ending: string;
  pages: number;
  asked: string[];
  errors: Record<string, string>;
  problem: string;
  agrees: boolean;
  difference: string;
  screenshot?: string;
};
export type LiveRespondents = {
  respondents: LiveRespondent[];
  agree: number;
  total: number;
  completed: number;
  terminated: number;
  screenshots: string[];
};

/** Random respondents through the uploaded test survey, each replayed offline to compare paths. */
export async function runLiveRespondents(projectId: string, respondents = 5): Promise<LiveRespondents> {
  return parse(await send(`/api/projects/${projectId}/decipher/live-respondents`, { respondents }));
}

// ---------------------------------------------------------------- tracking

export type Wave = { project_id: string; name: string; wave: number; label: string; has_data: boolean; current: boolean };
export type TrackingState = {
  tracking: { series?: string; wave?: number; label?: string; previous_project_id?: string };
  waves: Wave[];
};
export type WaveChange = {
  question_id: string;
  status: "added" | "removed" | "changed";
  notes: string[];
  breaks_trend: boolean;
};
export type WaveChanges = {
  changes: WaveChange[];
  added: number;
  removed: number;
  changed: number;
  breaks_trend: number;
  unchanged: number;
};
export type TrendCell = {
  wave: string;
  value: number | null;
  base: number;
  change: number | null;
  significant: boolean;
  direction: "up" | "down" | null;
};
export type TrendTable = {
  variable: string;
  label: string;
  kind?: "categorical" | "numeric";
  bases?: { wave: string; base: number }[];
  rows: { code: string; label: string; kind?: string; cells: TrendCell[] }[];
  missing_in: string[];
};
export type TrendResult = {
  waves: { project_id: string; wave: number; label: string; current: boolean }[];
  tables: TrendTable[];
  note: string;
};
export type NamedVariable = { name: string; label: string };

export async function getTracking(projectId: string): Promise<TrackingState> {
  return parse(await fetch(`/api/projects/${projectId}/tracking`));
}

export async function startNextWave(
  projectId: string,
  name: string,
  label: string,
): Promise<{ project_id: string; name: string; wave: number; label: string; copied: string[]; summary: string }> {
  return parse(await send(`/api/projects/${projectId}/tracking/next-wave`, { name, label }));
}

export async function getWaveChanges(projectId: string): Promise<WaveChanges> {
  return parse(await fetch(`/api/projects/${projectId}/tracking/changes`));
}

export async function getTrendVariables(projectId: string): Promise<NamedVariable[]> {
  return parse(await fetch(`/api/projects/${projectId}/tracking/variables`));
}

export async function runTrend(projectId: string, variables: string[]): Promise<TrendResult> {
  return parse(await send(`/api/projects/${projectId}/tracking/trend`, { variables }));
}

// ---------------------------------------------------------------- translation

export type LanguageSummary = {
  artifact_id: string;
  version: number;
  language: string;
  status: "draft" | "approved" | "needs_review";
  approved_by: string;
  approved_at: string;
  total: number;
  missing: number;
  source_changed: number;
  edited: number;
};
export type LanguageSegment = {
  key: string;
  source: string;
  text: string;
  origin: string;
  state: "ok" | "missing" | "source_changed";
};
export type LanguageDetail = LanguageSummary & { segments: LanguageSegment[] };

export async function listLanguages(
  projectId: string,
): Promise<{ source_version: number; segments: number; languages: LanguageSummary[] }> {
  return parse(await fetch(`/api/projects/${projectId}/translations`));
}

export async function getLanguage(projectId: string, artifactId: string): Promise<LanguageDetail> {
  return parse(await fetch(`/api/projects/${projectId}/translations/${artifactId}`));
}

export async function addLanguage(
  projectId: string,
  language: string,
  notes: string,
): Promise<LanguageSummary & { summary: string }> {
  return parse(await send(`/api/projects/${projectId}/translations`, { language, notes }));
}

export async function translateMissing(
  projectId: string,
  artifactId: string,
): Promise<LanguageSummary & { summary: string }> {
  return parse(await send(`/api/projects/${projectId}/translations/${artifactId}/translate`, {}));
}

export async function editSegment(projectId: string, artifactId: string, key: string, text: string): Promise<LanguageDetail> {
  return parse(await send(`/api/projects/${projectId}/translations/${artifactId}/segments`, { key, text }, "PUT"));
}

export async function approveLanguage(projectId: string, artifactId: string, reviewer: string): Promise<LanguageDetail> {
  return parse(await send(`/api/projects/${projectId}/translations/${artifactId}/approve`, { reviewer }));
}

export async function exportLanguage(
  projectId: string,
  artifactId: string,
  kind: "docx" | "pdf" | "xml",
): Promise<{ file_id: string; filename: string; warning: string }> {
  return parse(await fetch(`/api/projects/${projectId}/translations/${artifactId}/export/${kind}`, { method: "POST" }));
}

// ---------------------------------------------------------------- segmentation

export type SegmentProfile = {
  segment: number;
  name: string;
  n: number;
  share: number;
  means: Record<string, number>;
  index: Record<string, number | null>;
  top: { variable: string; label: string; z: number; direction: "higher" | "lower" }[];
};
export type SegmentSolution = {
  k: number;
  silhouette: number;
  calinski: number;
  stability: number;
  smallest: number;
  profiles: SegmentProfile[];
  typing: { variables: string[]; accuracy: number; full_accuracy: number };
};
export type Segmentation = {
  artifact_id: string;
  version: number;
  variables: NamedVariable[];
  base: number;
  dropped: number;
  totals: Record<string, number>;
  solutions: SegmentSolution[];
  recommended: number;
  chosen: number;
};

export async function getSegmentationVariables(projectId: string): Promise<NamedVariable[]> {
  return parse(await fetch(`/api/projects/${projectId}/segmentation/variables`));
}

export async function getSegmentation(projectId: string): Promise<{ segmentation: Segmentation | null }> {
  return parse(await fetch(`/api/projects/${projectId}/segmentation`));
}

export async function runSegmentation(
  projectId: string,
  variables: string[],
  kMin: number,
  kMax: number,
): Promise<Segmentation> {
  return parse(await send(`/api/projects/${projectId}/segmentation`, { variables, k_min: kMin, k_max: kMax }));
}

export async function updateSegmentation(
  projectId: string,
  artifactId: string,
  k: number | null,
  names: Record<string, string>,
): Promise<Segmentation> {
  return parse(await send(`/api/projects/${projectId}/segmentation/${artifactId}`, { k, names }, "PATCH"));
}

export async function typingTool(projectId: string, artifactId: string): Promise<{ file_id: string }> {
  return parse(await fetch(`/api/projects/${projectId}/segmentation/${artifactId}/typing-tool`, { method: "POST" }));
}

export async function saveSegmentsToData(
  projectId: string,
  artifactId: string,
): Promise<{ dataset_id: string; version: number; variable: string; summary: string }> {
  return parse(await fetch(`/api/projects/${projectId}/segmentation/${artifactId}/save-to-data`, { method: "POST" }));
}

// ---------------------------------------------------------------- survey languages (Decipher)

export type SurveyLanguageRow = {
  name: string;
  label: string;
  translated: number;
  missing: number;
  outdated: number;
  machine: number;
  total: number;
  missing_keys: string[];
  outdated_keys: string[];
};
export type LanguagesState = {
  artifact_id: string | null;
  use_resources: boolean;
  programmed: boolean;
  texts: number;
  languages: SurveyLanguageRow[];
  translations: { id: string; language: string; status: string }[];
  available: { name: string; label: string }[];
};
export type SheetImport = {
  accepted: number;
  unknown: string[];
  broken: string[];
  same_as_original: string[];
  changed_original: string[];
  blank: number;
  state: LanguagesState;
};
export type LanguageLive = {
  language: string;
  status: "passed" | "failed";
  english_left: string[];
  too_wide: string[];
  wide_in_primary: string[];
  runs: Record<string, { ending: string; pages: number; problem: string; errors: Record<string, string> }>;
  missing: number;
};

const languagesUrl = (projectId: string) => `/api/projects/${projectId}/decipher/languages`;

/** The survey's other languages and how much of each is translated. */
export async function getLanguages(projectId: string): Promise<LanguagesState> {
  return parse(await fetch(languagesUrl(projectId)));
}

/** Set the other languages and/or the shared-text setting; the XML is rebuilt. */
export async function setLanguages(
  projectId: string,
  change: { languages?: string[]; use_resources?: boolean },
): Promise<LanguagesState> {
  return parse(await send(languagesUrl(projectId), change, "PUT"));
}

/** Link to the translator sheet (Resource, Primary Language, Translation) for a language. */
export function languageSheetUrl(projectId: string, language: string, onlyNeeded = false): string {
  return `${languagesUrl(projectId)}/${encodeURIComponent(language)}/sheet${onlyNeeded ? "?only_needed=true" : ""}`;
}

/** Upload a returned translator sheet. */
export async function importLanguageSheet(projectId: string, language: string, file: File): Promise<SheetImport> {
  const form = new FormData();
  form.append("file", file);
  return parse(
    await fetch(`${languagesUrl(projectId)}/${encodeURIComponent(language)}/sheet`, { method: "POST", body: form }),
  );
}

/** Machine-translate missing and outdated texts (marked for review). */
export async function draftLanguage(
  projectId: string,
  language: string,
): Promise<{ drafted: number; refused: string[]; state: LanguagesState }> {
  return parse(await send(`${languagesUrl(projectId)}/${encodeURIComponent(language)}/draft`, {}));
}

/** Fill a language from the project's questionnaire translation. */
export async function languageFromTranslation(
  projectId: string,
  language: string,
  translationId: string,
): Promise<{ filled: number; state: LanguagesState }> {
  return parse(
    await send(`${languagesUrl(projectId)}/${encodeURIComponent(language)}/from-translation`, {
      translation_id: translationId,
    }),
  );
}

/** Take a respondent through the uploaded survey in a language, on desktop and phone. */
export async function checkLanguageLive(projectId: string, language: string): Promise<LanguageLive> {
  return parse(await send(`${languagesUrl(projectId)}/${encodeURIComponent(language)}/live`, {}));
}

// ---------------------------------------------------------------- reporting setup (Decipher)

export type ReportingVariable = {
  id: string;
  label: string;
  definition: string;
  virtual: boolean;
  values: string[];
  kept_hidden: string | null;
};
export type ReportingState = {
  artifact_id: string | null;
  variables: ReportingVariable[];
  suggestions: { id: string; label: string; definition: string; values: string[] }[];
  labels: Record<string, string>;
  datamap: string[];
};

/** Derived variables, report-plan suggestions for virtual questions, and label checks. */
export async function getReporting(projectId: string): Promise<ReportingState> {
  return parse(await fetch(`/api/projects/${projectId}/decipher/reporting`));
}

/** Add suggestions, mark variables virtual, or set reporting labels; the XML is rebuilt. */
export async function updateReporting(
  projectId: string,
  change: { add?: string[]; virtual?: Record<string, boolean>; labels?: Record<string, string> },
): Promise<ReportingState> {
  return parse(await send(`/api/projects/${projectId}/decipher/reporting`, change, "PUT"));
}

// ---------------------------------------------------------------- modules: autosuggest and lookups (Decipher)

export type ModuleList = { id: string; text: string; answers: number; long: boolean; autosuggest: boolean; kept: string | null };
export type Lookup = { id: string; label: string; question: string; digits: number | null; values: string[]; rows: number };
export type ModulesState = {
  artifact_id: string | null;
  lists: ModuleList[];
  typed: { id: string; text: string }[];
  lookups: Lookup[];
  typing_tools?: TypingToolInSurvey[];
  typing_questions?: { id: string; text: string; type: string }[];
  summary?: string;
};
export type TypingToolInSurvey = {
  id: string;
  label: string;
  source: string;
  accuracy: number | null;
  after: string | null;
  segments: string[];
  inputs: { name: string; question: string; row: string | null }[];
  warnings: string[];
};

function modulesUrl(projectId: string): string {
  return `/api/projects/${projectId}/decipher`;
}

/** Lists that could be autosuggest boxes, typed questions a lookup can read, and lookups. */
export async function getModules(projectId: string): Promise<ModulesState> {
  return parse(await fetch(`${modulesUrl(projectId)}/modules`));
}

/** Make a list an autosuggest box, or a full list again; the XML is rebuilt. */
export async function setAutosuggest(projectId: string, question: string, on: boolean): Promise<ModulesState> {
  return parse(await send(`${modulesUrl(projectId)}/modules/autosuggest`, { question, on }, "PUT"));
}

/** Add a lookup table (a CSV of key and value) read after a typed question; the XML is rebuilt. */
export async function addLookup(
  projectId: string,
  lookup: { name: string; label: string; question: string; digits: number | null },
  file: File,
): Promise<ModulesState> {
  const data = new FormData();
  data.append("name", lookup.name);
  data.append("label", lookup.label);
  data.append("question", lookup.question);
  if (lookup.digits) data.append("digits", String(lookup.digits));
  data.append("file", file);
  return parse(await fetch(`${modulesUrl(projectId)}/lookups`, { method: "POST", body: data }));
}

/** Remove a lookup table; the XML is rebuilt. */
export async function removeLookup(projectId: string, name: string): Promise<ModulesState> {
  return parse(await fetch(`${modulesUrl(projectId)}/lookups/${encodeURIComponent(name)}`, { method: "DELETE" }));
}

/** Program a segmentation's typing tool into the survey; the XML is rebuilt. */
export async function addTypingFromSegmentation(
  projectId: string,
  body: { artifact_id: string; name: string; label: string; k?: number | null; mapping?: Record<string, string> },
): Promise<ModulesState> {
  return parse(await send(`${modulesUrl(projectId)}/typing-tools/from-segmentation`, body));
}

/** Program a client's typing tool from a sheet of weights (Excel or CSV); the XML is rebuilt. */
export async function addTypingFromWeights(
  projectId: string,
  tool: { name: string; label: string; mapping: Record<string, string> },
  file: File,
): Promise<ModulesState> {
  const data = new FormData();
  data.append("name", tool.name);
  data.append("label", tool.label);
  data.append("mapping", JSON.stringify(tool.mapping));
  data.append("file", file);
  return parse(await fetch(`${modulesUrl(projectId)}/typing-tools/from-weights`, { method: "POST", body: data }));
}

/** Remove a typing tool; the XML is rebuilt. */
export async function removeTyping(projectId: string, name: string): Promise<ModulesState> {
  return parse(await fetch(`${modulesUrl(projectId)}/typing-tools/${encodeURIComponent(name)}`, { method: "DELETE" }));
}

// ---------------------------------------------------------------- questionnaire package

export type ClarificationItem = {
  id: string;
  topic: string;
  question_ids: string[];
  item: string;
  resolution: string;
  change: string;
  status: "proposed" | "accepted" | "rejected" | "applied" | "failed" | "info";
  request_id: string | null;
  note: string;
};

export type QuotaFileSummary = {
  filename: string;
  total: number | null;
  tables: number;
  programmed: string[];
  mappings: { marker: string; condition: string; mapped_to: string; note: string }[];
  confirm: string[];
  left_out: string[];
  selections: { table: string; purpose: "choose" | "count"; pick: number; cells: { marker: string; label: string }[] }[];
  summary: string;
};

export type PackageState = {
  questionnaire: boolean;
  quota_file: QuotaFileSummary | null;
  clarifications: ClarificationItem[];
  missing: string[];
  media?: { question_id: string; name: string; kind: string }[];
  files?: { filename: string; kind: string; summary: string }[];
  summary?: string;
  artifact_id?: string | null;
};

function packageUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/package`;
}

/** The quota file, clarification log and missing inputs uploaded for the project. */
export async function getPackage(projectId: string): Promise<PackageState> {
  return parse(await fetch(packageUrl(projectId)));
}

/** Upload the package's files at once; each is recognised by what it holds. */
export async function uploadPackage(projectId: string, files: File[]): Promise<PackageState> {
  const data = new FormData();
  for (const file of files) data.append("files", file);
  return parse(await fetch(packageUrl(projectId), { method: "POST", body: data }));
}

/** Accept, reject or reopen one clarification. */
export async function decideClarification(
  projectId: string,
  id: string,
  decision: "accept" | "reject" | "reopen",
): Promise<PackageState> {
  return parse(await send(`${packageUrl(projectId)}/clarifications/${encodeURIComponent(id)}`, { decision }));
}

/** Build one accepted clarification into the survey (the programmer agent writes and tests it). */
export async function applyClarification(projectId: string, id: string): Promise<PackageState> {
  return parse(await fetch(`${packageUrl(projectId)}/clarifications/${encodeURIComponent(id)}/apply`, { method: "POST" }));
}

// ---------------------------------------------------------------- generated tests

export type PlanTestReport = {
  checks: { name: string; status: "passed" | "failed" | "not_simulated"; detail: string }[];
  coverage?: {
    respondents: number;
    completed: number;
    terminated: Record<string, number>;
    assigned: Record<string, Record<string, number>>;
    never: Record<string, string[]>;
    failures: string[];
    unsimulated: string[];
  };
  requests?: { id: string; text: string; status: string }[];
  reminder: string;
  summary: string;
  tested?: string;
};

/** Checks written from the plan and a coverage run, on the survey XML (offline). */
export async function runPlanTests(projectId: string, respondents = 200): Promise<PlanTestReport> {
  return parse(
    await fetch(`/api/projects/${encodeURIComponent(projectId)}/decipher/plan-tests?respondents=${respondents}`, {
      method: "POST",
    }),
  );
}

/** The same checks taken through the uploaded test survey in a browser. */
export async function runLivePlanTests(projectId: string, limit = 12): Promise<PlanTestReport> {
  return parse(
    await fetch(`/api/projects/${encodeURIComponent(projectId)}/decipher/plan-tests/live?limit=${limit}`, {
      method: "POST",
    }),
  );
}

export type PackageOutputs = { client_summary: string; accuracy_report: string; summary: string };

/** Test the survey and write the client summary PDF and the internal accuracy report. */
export async function buildPackageOutputs(projectId: string): Promise<PackageOutputs> {
  return parse(await fetch(`/api/projects/${encodeURIComponent(projectId)}/package/outputs`, { method: "POST" }));
}
