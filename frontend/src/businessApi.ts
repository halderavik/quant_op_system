/** API calls for proposals, client sign-off, and data deliveries. */

async function parse<T>(response: Response): Promise<T> {
  const body = (await response.json().catch(() => ({}))) as { error?: { message?: string } };
  if (!response.ok) throw new Error(body.error?.message || "The request failed.");
  return body as T;
}

function send(url: string, body: unknown): Promise<Response> {
  return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

// ---------------------------------------------------------------- proposals

export type ProposalInputs = {
  title: string;
  client: string;
  objectives: string[];
  audience: string;
  markets: string[];
  sample_size: number;
  incidence: number;
  loi_minutes: number;
  questions: number;
  cost_per_complete: number;
  sample_note: string;
  deliverables: {
    questionnaire_design: boolean;
    programming: boolean;
    tab_book: boolean;
    report: boolean;
    weighting: boolean;
    open_ends: number;
    tracking_waves: number;
  };
  currency: string;
  rates: Record<string, number>;
  translation_per_word: number;
  contingency: number;
  start: string | null;
};

export type Phase = { phase: string; days: number; owner: "team" | "client"; start: string; end: string };
export type Proposal = {
  artifact_id: string;
  version: number;
  inputs: ProposalInputs;
  tasks: { task: string; role: string; hours: number; rate: number; cost: number }[];
  timeline: Phase[];
  price: {
    currency: string;
    lines: { item: string; detail: string; amount: number }[];
    subtotal: number;
    contingency_rate: number;
    contingency: number;
    total: number;
  };
  fieldwork_days: number;
  assumptions: string[];
  status: "draft" | "accepted";
  accepted_by: string;
  accepted_at: string;
};

export async function getProposal(
  projectId: string,
): Promise<{ proposal: Proposal | null; defaults: { inputs: ProposalInputs; sources: Record<string, string> } }> {
  return parse(await fetch(`/api/projects/${projectId}/proposal`));
}

export async function saveProposal(projectId: string, inputs: ProposalInputs, artifactId?: string): Promise<Proposal> {
  return parse(await send(`/api/projects/${projectId}/proposal`, { inputs, artifact_id: artifactId ?? null }));
}

export async function acceptProposal(projectId: string, artifactId: string, acceptedBy: string): Promise<Proposal & { summary: string }> {
  return parse(await send(`/api/projects/${projectId}/proposal/${artifactId}/accept`, { accepted_by: acceptedBy }));
}

export async function exportProposal(projectId: string, artifactId: string): Promise<{ file_id: string }> {
  return parse(await send(`/api/projects/${projectId}/proposal/${artifactId}/export`, {}));
}

// ---------------------------------------------------------------- sign-off

export type SignoffComment = { id: string; at: string; author: string; version: number; anchor: string; text: string };
export type SignoffStage = {
  stage: "questionnaire" | "test_link" | "tabspec" | "report";
  label: string;
  artifact_id: string | null;
  current_version: number | null;
  title: string;
  test_link: string | null;
  state: "not_ready" | "not_requested" | "pending" | "request_outdated" | "approved" | "approved_outdated" | "changes_requested";
  requested_version: number | null;
  requested_at: string | null;
  reviewer: string;
  due: string;
  decision: { outcome: "approved" | "changes_requested"; by: string; at: string; version: number } | null;
  comments: SignoffComment[];
  history: { requested_version: number; decision: { outcome: string; by: string; at: string; version: number } }[];
};

export async function getSignoff(projectId: string): Promise<{ stages: SignoffStage[] }> {
  return parse(await fetch(`/api/projects/${projectId}/signoff`));
}

export async function requestSignoff(
  projectId: string,
  stage: string,
  body: { reviewer: string; due: string; note: string },
): Promise<{ stages: SignoffStage[] }> {
  return parse(await send(`/api/projects/${projectId}/signoff/${stage}/request`, body));
}

export async function commentSignoff(
  projectId: string,
  stage: string,
  body: { author: string; text: string; anchor: string },
): Promise<{ stages: SignoffStage[] }> {
  return parse(await send(`/api/projects/${projectId}/signoff/${stage}/comments`, body));
}

export async function decideSignoff(
  projectId: string,
  stage: string,
  body: { outcome: "approved" | "changes_requested"; decided_by: string; note: string },
): Promise<{ stages: SignoffStage[] }> {
  return parse(await send(`/api/projects/${projectId}/signoff/${stage}/decision`, body));
}

// ---------------------------------------------------------------- data deliveries

export type PiiColumn = { name: string; label: string; reason: string; kind: "direct" | "linkage" };
export type DeliveryScan = {
  dataset_id: string;
  dataset_version: number;
  rows: number;
  column_count: number;
  columns: PiiColumn[];
  values: Record<string, Record<string, number>>;
  examples: Record<string, string>;
};
export type Delivery = {
  id: string;
  delivered_at: string;
  recipient: string;
  purpose: string;
  delivered_by: string;
  dataset_version: number;
  rows: number;
  columns_kept: number;
  removed: PiiColumn[];
  kept_linkage: PiiColumn[];
  redacted: Record<string, Record<string, number>>;
  file_id: string;
  file_name: string;
  format: string;
  sha256: string;
  sent: { at: string; where: string }[];
};

export async function scanDelivery(projectId: string): Promise<DeliveryScan> {
  return parse(await fetch(`/api/projects/${projectId}/deliveries/scan`));
}

export async function listDeliveries(projectId: string): Promise<{ deliveries: Delivery[] }> {
  return parse(await fetch(`/api/projects/${projectId}/deliveries`));
}

export async function deliverData(
  projectId: string,
  body: { recipient: string; purpose: string; keep_linkage: boolean; file_format: "sav" | "csv"; delivered_by: string },
): Promise<Delivery> {
  return parse(await send(`/api/projects/${projectId}/deliveries`, body));
}
