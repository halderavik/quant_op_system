import { AlertTriangle, CheckCircle2, Info, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import {
  getFieldMonitor,
  parseCodes,
  pullFieldData,
  saveFieldMonitor,
  scheduleLabel,
  type Check,
  type FieldMonitor,
  type MonitorSettings,
  type Snapshot,
} from "../fieldApi";
import { Badge, Button, cn } from "../ui";

const input = "h-8 rounded-md border border-line-strong bg-surface px-2 text-sm";

function when(iso: string | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function pct(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : `${Math.round(value * 100)}%`;
}

/** Fieldwork: pull data from Decipher on a schedule, and see quotas, incidence, length and drop-off. */
export function FieldPanel({ projectId, onChanged }: { projectId: string; onChanged: () => Promise<void> | void }) {
  const [monitor, setMonitor] = useState<FieldMonitor | null>(null);
  const [draft, setDraft] = useState<MonitorSettings | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    setMonitor(null);
    setError("");
    getFieldMonitor(projectId)
      .then((body) => {
        if (!live) return;
        setMonitor(body);
        setDraft(body.settings);
      })
      .catch((reason: Error) => live && setError(reason.message));
    return () => {
      live = false;
    };
  }, [projectId]);

  async function save(next: MonitorSettings) {
    setBusy("save");
    setError("");
    try {
      const body = await saveFieldMonitor(projectId, next);
      setMonitor(body);
      setDraft(body.settings);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function pull() {
    setBusy("pull");
    setError("");
    try {
      if (draft && JSON.stringify(draft) !== JSON.stringify(monitor?.settings)) await saveFieldMonitor(projectId, draft);
      const body = await pullFieldData(projectId);
      setMonitor(body);
      setDraft(body.settings);
      await onChanged();
    } catch (reason) {
      setError((reason as Error).message);
      setMonitor(await getFieldMonitor(projectId).catch(() => monitor));
    } finally {
      setBusy("");
    }
  }

  if (!monitor || !draft) {
    return <div className="p-5 text-sm">{error ? <p className="text-danger" role="alert">{error}</p> : <p className="text-muted">Loading…</p>}</div>;
  }
  const snapshot = monitor.snapshot;
  const changed = JSON.stringify(draft) !== JSON.stringify(monitor.settings);

  return (
    <div className="space-y-5 p-4 text-sm sm:p-5">
      <header className="space-y-1">
        <h2 className="text-base font-semibold text-ink">Fieldwork</h2>
        <p className="text-ink-2">
          Pull the survey's data straight from Decipher, on a schedule or now. Pulls only read from Decipher; nothing there
          changes. Completes load as the project dataset, and the numbers below are worked out from every respondent,
          including those who stopped part-way.
        </p>
      </header>

      {!monitor.configured && (
        <p className="rounded-md border border-warn-line bg-warn-soft px-3 py-2 text-warn" role="status">
          The Decipher API isn't set up, so data can't be pulled. Set DECIPHER_API_KEY in backend/.env.
        </p>
      )}

      <section aria-label="Data pull" className="space-y-3 rounded-lg border border-line bg-surface p-3">
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex min-w-56 flex-1 flex-col gap-1">
            <span className="text-xs font-medium text-ink-2">Decipher survey path</span>
            <input
              className={input}
              onChange={(event) => setDraft({ ...draft, survey_path: event.target.value.trim() || null })}
              placeholder={monitor.programmed_path ?? "selfserve/123/456789"}
              value={draft.survey_path ?? ""}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-xs font-medium text-ink-2">Pull automatically</span>
            <select
              className={input}
              onChange={(event) => setDraft({ ...draft, schedule_minutes: Number(event.target.value) })}
              value={draft.schedule_minutes}
            >
              {monitor.schedules.map((minutes) => (
                <option key={minutes} value={minutes}>
                  {scheduleLabel(minutes)}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-xs font-medium text-ink-2">Check after</span>
            <span className="flex items-center gap-1.5">
              <input
                className={cn(input, "w-20")}
                max={500}
                min={10}
                onChange={(event) => setDraft({ ...draft, check_at: Number(event.target.value) || 50 })}
                type="number"
                value={draft.check_at}
              />
              <span className="text-xs text-muted">completes</span>
            </span>
          </label>
        </div>
        <label className="flex items-center gap-2 text-ink-2">
          <input checked={draft.import_data} onChange={(event) => setDraft({ ...draft, import_data: event.target.checked })} type="checkbox" />
          Load completes as the project dataset when they change
        </label>
        <p className="text-xs text-muted">
          {monitor.survey_path
            ? draft.survey_path
              ? "Pulling the survey path you entered."
              : `Pulling this project's Decipher survey, ${monitor.programmed_path}.`
            : "Upload the survey to Decipher from the Decipher survey output, or enter the path of a survey programmed elsewhere."}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <Button disabled={!monitor.configured || busy !== "" || !(draft.survey_path || monitor.programmed_path)} onClick={pull} variant="primary">
            <RefreshCw aria-hidden className={cn("h-4 w-4", busy === "pull" && "animate-spin")} />
            {busy === "pull" ? "Pulling…" : "Pull now"}
          </Button>
          {changed && (
            <Button disabled={busy !== ""} onClick={() => save(draft)}>
              Save settings
            </Button>
          )}
          {monitor.last_pull && (
            <span className={cn("text-xs", monitor.last_pull.ok ? "text-muted" : "text-danger")} role="status">
              {monitor.last_pull.scheduled ? "Scheduled pull" : "Last pull"} {when(monitor.last_pull.at)}: {monitor.last_pull.message}
            </span>
          )}
        </div>
      </section>

      {error && error !== monitor.last_pull?.message && (
        <p className="text-danger" role="alert">
          {error}
        </p>
      )}

      {monitor.early_check && <EarlyCheck check={monitor.early_check} />}

      {snapshot ? (
        <>
          <Headline snapshot={snapshot} />
          <Checks checks={snapshot.checks.filter((check) => check.level !== "ok" || check.id.endsWith("_ok"))} />
          <Quotas draft={draft} onSave={save} saving={busy === "save"} snapshot={snapshot} />
          <div className="grid gap-5 @3xl:grid-cols-2">
            <Dropoff snapshot={snapshot} />
            <ByDay snapshot={snapshot} />
          </div>
          <TargetsEditor costed={monitor.costed} draft={draft} onSave={save} saving={busy === "save"} />
        </>
      ) : (
        <>
          <p className="rounded-md border border-dashed border-line-strong px-3 py-6 text-center text-muted">
            No data pulled yet. Press Pull now once the survey has respondents.
          </p>
          <TargetsEditor costed={monitor.costed} draft={draft} onSave={save} saving={busy === "save"} />
        </>
      )}
    </div>
  );
}

function Tile({ label, value, detail, tone }: { label: string; value: string; detail: string; tone?: "warn" }) {
  return (
    <div className="rounded-lg border border-line bg-surface p-3">
      <p className="text-xs font-medium text-ink-2">{label}</p>
      <p className={cn("mt-1 text-2xl font-semibold tabular-nums text-ink", tone === "warn" && "text-warn")}>{value}</p>
      <p className="mt-0.5 text-xs text-muted">{detail}</p>
    </div>
  );
}

function Meter({ share, over, label }: { share: number; over?: boolean; label: string }) {
  return (
    <div aria-label={label} aria-valuemax={100} aria-valuemin={0} aria-valuenow={Math.round(share * 100)} className="h-2 w-full overflow-hidden rounded-full bg-sunken" role="meter">
      <div className={cn("h-full rounded-full", over ? "bg-warn" : "bg-accent")} style={{ width: `${Math.min(100, share * 100)}%` }} />
    </div>
  );
}

function Headline({ snapshot }: { snapshot: Snapshot }) {
  const { counts, targets } = snapshot;
  const loiRatio = snapshot.loi_minutes && targets.loi_minutes ? snapshot.loi_minutes / targets.loi_minutes : null;
  const irLow = snapshot.incidence !== null && targets.incidence ? snapshot.incidence < targets.incidence * 0.8 : false;
  return (
    <section aria-label="Fieldwork at a glance" className="space-y-2">
      <div className="grid grid-cols-2 gap-2 @3xl:grid-cols-4">
        <div className="rounded-lg border border-line bg-surface p-3">
          <p className="text-xs font-medium text-ink-2">Completes</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums text-ink">
            {counts.complete.toLocaleString()}
            {targets.completes ? <span className="text-sm font-normal text-muted"> / {targets.completes.toLocaleString()}</span> : null}
          </p>
          {snapshot.progress !== null && <div className="mt-2"><Meter label="Completes against target" share={snapshot.progress} /></div>}
          <p className="mt-1 text-xs text-muted">
            {counts.starts.toLocaleString()} starts · {counts.terminated.toLocaleString()} terminated · {counts.overquota.toLocaleString()} over quota
          </p>
        </div>
        <Tile
          detail={targets.incidence ? `${pct(targets.incidence)} costed` : "No costed incidence"}
          label="Incidence"
          tone={irLow ? "warn" : undefined}
          value={pct(snapshot.incidence)}
        />
        <Tile
          detail={
            (targets.loi_minutes ? `${targets.loi_minutes} min costed` : "No costed length") +
            (snapshot.loi_quartiles ? ` · middle half ${snapshot.loi_quartiles[0]}–${snapshot.loi_quartiles[2]} min` : "")
          }
          label="Interview length (median)"
          tone={loiRatio !== null && (loiRatio > 1.2 || loiRatio < 0.6) ? "warn" : undefined}
          value={snapshot.loi_minutes !== null ? `${snapshot.loi_minutes} min` : "–"}
        />
        <Tile
          detail={`${counts.partial.toLocaleString()} stopped part-way`}
          label="Drop-off"
          tone={snapshot.dropoff_rate !== null && snapshot.dropoff_rate > 0.2 ? "warn" : undefined}
          value={pct(snapshot.dropoff_rate)}
        />
      </div>
      <p className="text-xs text-muted">
        Pulled {when(snapshot.pulled_at)}. Incidence counts completes and over-quotas as qualified, out of everyone who got past
        or was stopped by the screener. Targets: {targets.source || "none set"}.
      </p>
    </section>
  );
}

const LEVEL = {
  warning: { icon: AlertTriangle, className: "text-warn", label: "Check" },
  info: { icon: Info, className: "text-accent", label: "Note" },
  ok: { icon: CheckCircle2, className: "text-success", label: "On track" },
} as const;

function CheckList({ checks }: { checks: Check[] }) {
  return (
    <ul className="divide-y divide-line">
      {checks.map((check) => {
        const level = LEVEL[check.level];
        const Icon = level.icon;
        return (
          <li className="flex gap-2.5 py-2" key={check.id}>
            <Icon aria-label={level.label} className={cn("mt-0.5 h-4 w-4 shrink-0", level.className)} />
            <div>
              <p className="font-medium text-ink">{check.title}</p>
              {check.detail && <p className="text-ink-2">{check.detail}</p>}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function Checks({ checks }: { checks: Check[] }) {
  if (!checks.length) return null;
  return (
    <section aria-label="Checks" className="rounded-lg border border-line bg-surface px-3 py-1">
      <h3 className="pt-2 text-sm font-semibold text-ink">Checks on the latest pull</h3>
      <CheckList checks={checks} />
    </section>
  );
}

function EarlyCheck({ check }: { check: NonNullable<FieldMonitor["early_check"]> }) {
  const warnings = check.checks.filter((item) => item.level === "warning").length;
  return (
    <section aria-label="First-completes check" className={cn("rounded-lg border px-3 py-2", warnings ? "border-warn-line bg-warn-soft" : "border-line bg-success-soft")}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold text-ink">First-completes check</h3>
        <Badge tone={warnings ? "warn" : "success"}>{warnings ? `${warnings} to look at` : "All clear"}</Badge>
        <span className="text-xs text-ink-2">
          Ran automatically at {check.completes} completes, {when(check.at)}
        </span>
      </div>
      {check.checks.length > 0 && <CheckList checks={check.checks} />}
    </section>
  );
}

function Quotas({
  snapshot,
  draft,
  onSave,
  saving,
}: {
  snapshot: Snapshot;
  draft: MonitorSettings;
  onSave: (settings: MonitorSettings) => Promise<void>;
  saving: boolean;
}) {
  const [name, setName] = useState("");
  const [variable, setVariable] = useState("");
  const [codes, setCodes] = useState("");
  const [target, setTarget] = useState("");

  function setDecipherTarget(marker: string, value: string) {
    const targets = { ...draft.cell_targets };
    if (value.trim()) targets[marker] = Number(value);
    else delete targets[marker];
    void onSave({ ...draft, cell_targets: targets });
  }

  function addCell() {
    if (!name.trim() || !variable.trim() || !parseCodes(codes).length) return;
    void onSave({
      ...draft,
      cells: [...draft.cells, { name: name.trim(), variable: variable.trim(), codes: parseCodes(codes), target: target ? Number(target) : null }],
    });
    setName("");
    setVariable("");
    setCodes("");
    setTarget("");
  }

  return (
    <section aria-label="Quota fill" className="space-y-2">
      <h3 className="font-semibold text-ink">Quota fill</h3>
      {snapshot.quotas.length === 0 ? (
        <p className="text-muted">
          The survey has no Decipher quotas. Add cells on answers below, such as women (Q1 code 2) with a target of 300.
        </p>
      ) : (
        <ul className="space-y-2">
          {snapshot.quotas.map((cell) => (
            <li className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1" key={`${cell.source}:${cell.name}`}>
              <div className="flex min-w-0 items-center gap-2">
                <span className="truncate font-medium text-ink" title={cell.name}>
                  {cell.name}
                </span>
                <span className="text-xs text-muted">{cell.source === "decipher" ? "Decipher quota" : `${cell.variable}`}</span>
                {cell.closed && <Badge>Closed</Badge>}
              </div>
              <span className="flex items-center gap-1.5 tabular-nums">
                <span>{cell.filled.toLocaleString()}</span>
                <span className="text-muted">/</span>
                {cell.source === "decipher" ? (
                  <input
                    aria-label={`Target for ${cell.name}`}
                    className={cn(input, "h-7 w-20")}
                    defaultValue={cell.target ?? ""}
                    disabled={saving}
                    min={0}
                    onBlur={(event) => {
                      if (event.target.value !== String(cell.target ?? "")) setDecipherTarget(cell.name, event.target.value);
                    }}
                    placeholder="target"
                    type="number"
                  />
                ) : (
                  <span>{cell.target ?? "–"}</span>
                )}
                {cell.source === "answers" && (
                  <Button
                    disabled={saving}
                    onClick={() => onSave({ ...draft, cells: draft.cells.filter((item) => item.name !== cell.name) })}
                    size="sm"
                    variant="ghost"
                  >
                    Remove
                  </Button>
                )}
              </span>
              {cell.share !== null && (
                <div className="col-span-2">
                  <Meter label={`${cell.name} filled`} over={cell.share > 1} share={cell.share} />
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-end gap-2 rounded-md bg-sunken p-2">
        <input aria-label="Cell name" className={cn(input, "w-32")} onChange={(e) => setName(e.target.value)} placeholder="Cell name" value={name} />
        <input aria-label="Variable" className={cn(input, "w-24")} onChange={(e) => setVariable(e.target.value)} placeholder="Variable" value={variable} />
        <input aria-label="Codes" className={cn(input, "w-24")} onChange={(e) => setCodes(e.target.value)} placeholder="Codes" value={codes} />
        <input aria-label="Target" className={cn(input, "w-20")} min={0} onChange={(e) => setTarget(e.target.value)} placeholder="Target" type="number" value={target} />
        <Button disabled={saving || !name.trim() || !variable.trim() || !parseCodes(codes).length} onClick={addCell} size="sm">
          Add cell
        </Button>
      </div>
    </section>
  );
}

function Dropoff({ snapshot }: { snapshot: Snapshot }) {
  const top = snapshot.dropoff.slice(0, 8);
  const most = Math.max(1, ...top.map((row) => row.count));
  return (
    <section aria-label="Drop-off by question" className="space-y-2">
      <h3 className="font-semibold text-ink">Where people stop</h3>
      {top.length === 0 ? (
        <p className="text-muted">Nobody has stopped part-way yet.</p>
      ) : (
        <>
          <ul className="space-y-1.5">
            {top.map((row) => (
              <li className="grid grid-cols-[5.5rem_minmax(0,1fr)_3.5rem] items-center gap-2" key={row.question ?? "end"} title={`${row.count} stopped (${pct(row.share)} of drop-outs)`}>
                <span className="truncate font-medium text-ink">{row.question ?? "Before Q1"}</span>
                <div className="h-3 rounded-r bg-sunken">
                  <div className="h-full rounded-r bg-accent" style={{ width: `${(row.count / most) * 100}%` }} />
                </div>
                <span className="text-right tabular-nums text-ink-2">{row.count}</span>
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted">The question each drop-out was on when they left, as Decipher records it.</p>
        </>
      )}
    </section>
  );
}

function ByDay({ snapshot }: { snapshot: Snapshot }) {
  const days = snapshot.by_day.slice(-14);
  const most = Math.max(1, ...days.map((day) => day.completes));
  return (
    <section aria-label="Completes by day" className="space-y-2">
      <h3 className="font-semibold text-ink">Completes by day</h3>
      {days.length === 0 ? (
        <p className="text-muted">No completes yet.</p>
      ) : (
        <>
          <div className="flex h-28 items-end gap-1 border-b border-line-strong">
            {days.map((day) => (
              <div
                className="flex h-full min-w-0 max-w-8 flex-1 flex-col justify-end"
                key={day.day}
                title={`${day.day}: ${day.completes} completes`}
              >
                <div className="rounded-t bg-accent" style={{ height: `${(day.completes / most) * 100}%` }} />
              </div>
            ))}
          </div>
          <div className="flex justify-between text-xs text-muted">
            <span>{days[0].day}</span>
            {days.length > 1 && <span>{days[days.length - 1].day}</span>}
          </div>
          <p className="text-xs text-muted">Most in a day: {most}.</p>
        </>
      )}
    </section>
  );
}

function TargetsEditor({
  costed,
  draft,
  onSave,
  saving,
}: {
  costed: FieldMonitor["costed"];
  draft: MonitorSettings;
  onSave: (settings: MonitorSettings) => Promise<void>;
  saving: boolean;
}) {
  const [completes, setCompletes] = useState(draft.targets.completes?.toString() ?? "");
  const [incidence, setIncidence] = useState(draft.targets.incidence ? String(Math.round(draft.targets.incidence * 100)) : "");
  const [loi, setLoi] = useState(draft.targets.loi_minutes?.toString() ?? "");

  function apply() {
    void onSave({
      ...draft,
      targets: {
        completes: completes ? Number(completes) : null,
        incidence: incidence ? Number(incidence) / 100 : null,
        loi_minutes: loi ? Number(loi) : null,
        source: "",
      },
    });
  }

  return (
    <section aria-label="Targets" className="space-y-2 rounded-lg border border-line bg-surface p-3">
      <h3 className="font-semibold text-ink">Targets</h3>
      <p className="text-ink-2">
        {costed.source
          ? `From the ${costed.source}: ${costed.completes?.toLocaleString() ?? "–"} completes, ${pct(costed.incidence)} incidence, ${costed.loi_minutes ?? "–"} minutes. Fill a box below only to use a different target.`
          : "There's no proposal in this project, so set the targets the study was costed on."}
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1">
          <span className="text-xs font-medium text-ink-2">Completes</span>
          <input className={cn(input, "w-24")} min={1} onChange={(e) => setCompletes(e.target.value)} placeholder={costed.completes?.toString() ?? ""} type="number" value={completes} />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-xs font-medium text-ink-2">Incidence %</span>
          <input className={cn(input, "w-20")} max={100} min={1} onChange={(e) => setIncidence(e.target.value)} placeholder={costed.incidence ? String(Math.round(costed.incidence * 100)) : ""} type="number" value={incidence} />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-xs font-medium text-ink-2">Length (min)</span>
          <input className={cn(input, "w-20")} min={1} onChange={(e) => setLoi(e.target.value)} placeholder={costed.loi_minutes?.toString() ?? ""} type="number" value={loi} />
        </label>
        <Button disabled={saving} onClick={apply} size="sm">
          Save targets
        </Button>
      </div>
    </section>
  );
}
