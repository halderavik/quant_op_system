/** API calls for the field monitor: Decipher data pulls and fieldwork status. */

async function parse<T>(response: Response): Promise<T> {
  const body = (await response.json().catch(() => ({}))) as { error?: { message?: string } };
  if (!response.ok) throw new Error(body.error?.message || "The request failed.");
  return body as T;
}

export type Targets = {
  completes: number | null;
  incidence: number | null;
  loi_minutes: number | null;
  source: string;
};

export type QuotaCell = { name: string; variable: string; codes: string[]; target: number | null };

export type MonitorSettings = {
  survey_path: string | null;
  schedule_minutes: number;
  import_data: boolean;
  check_at: number;
  cells: QuotaCell[];
  cell_targets: Record<string, number>;
  targets: Targets;
};

export type Check = { id: string; level: "warning" | "info" | "ok"; title: string; detail: string };

export type QuotaRow = {
  name: string;
  source: "decipher" | "answers";
  variable: string;
  filled: number;
  target: number | null;
  share: number | null;
  closed: boolean;
};

export type Snapshot = {
  counts: { starts: number; complete: number; terminated: number; overquota: number; partial: number };
  incidence: number | null;
  loi_minutes: number | null;
  loi_quartiles: number[] | null;
  dropoff_rate: number | null;
  dropoff: { question: string | null; count: number; share: number }[];
  quotas: QuotaRow[];
  by_day: { day: string; completes: number }[];
  targets: Targets;
  costed: Targets;
  progress: number | null;
  check_at: number;
  checks: Check[];
  pulled_at: string;
};

export type FieldMonitor = {
  settings: MonitorSettings;
  survey_path: string | null;
  programmed_path: string | null;
  costed: Targets;
  configured: boolean;
  schedules: number[];
  last_pull?: { at: string; ok: boolean; message: string; scheduled: boolean };
  snapshot?: Snapshot;
  early_check?: { at: string; completes: number; checks: Check[] };
  dataset?: { id: string; completes: number; at: string; active: boolean };
  history: { at: string; starts: number; complete: number }[];
};

const base = (projectId: string) => `/api/projects/${projectId}/field-monitor`;

export async function getFieldMonitor(projectId: string): Promise<FieldMonitor> {
  return parse(await fetch(base(projectId)));
}

export async function saveFieldMonitor(projectId: string, settings: MonitorSettings): Promise<FieldMonitor> {
  return parse(
    await fetch(base(projectId), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(settings),
    }),
  );
}

export async function pullFieldData(projectId: string): Promise<FieldMonitor> {
  return parse(await fetch(`${base(projectId)}/pull`, { method: "POST" }));
}

/** "every 30 minutes", "every hour", "once a day", or "off". */
export function scheduleLabel(minutes: number): string {
  if (minutes <= 0) return "Off";
  if (minutes < 60) return `Every ${minutes} minutes`;
  if (minutes === 60) return "Every hour";
  if (minutes === 1440) return "Once a day";
  return `Every ${minutes / 60} hours`;
}

/** Codes typed as "1, 2 3" become ["1", "2", "3"]. */
export function parseCodes(text: string): string[] {
  return text
    .split(/[\s,;]+/)
    .map((code) => code.trim())
    .filter(Boolean);
}
