import { useEffect, useState } from "react";
import { getReporting, updateReporting, type ReportingState } from "../studyApi";

/** Reporting labels that changed from what is saved, trimmed. */
export function changedLabels(saved: Record<string, string>, edited: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [id, value] of Object.entries(edited)) if ((saved[id] ?? "") !== value.trim()) out[id] = value.trim();
  return out;
}

/** Virtual questions for reports, suggestions from the report plan, and short reporting labels. */
export function ReportingPanel({
  projectId,
  onChanged,
}: {
  projectId: string;
  onChanged?: (artifactId: string) => Promise<void> | void;
}) {
  const [state, setState] = useState<ReportingState | null>(null);
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true;
    getReporting(projectId)
      .then((next) => {
        if (!current) return;
        setState(next);
        setLabels(next.labels);
      })
      .catch((reason) => current && setError(reason instanceof Error ? reason.message : "Reporting could not be loaded."));
    return () => {
      current = false;
    };
  }, [projectId]);

  async function apply(change: Parameters<typeof updateReporting>[1]) {
    setBusy(true);
    setError("");
    try {
      const next = await updateReporting(projectId, change);
      setState(next);
      setLabels(next.labels);
      if (next.artifact_id) await onChanged?.(next.artifact_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  if (!state) {
    return error ? (
      <p className="text-sm text-danger" role="alert">
        {error}
      </p>
    ) : (
      <p className="text-sm text-muted">Loading reporting setup…</p>
    );
  }
  const button =
    "rounded border border-line-strong px-2 py-1 text-xs font-medium text-ink hover:bg-surface-2 disabled:opacity-50";
  const edits = changedLabels(state.labels, labels);
  return (
    <div className="space-y-4 text-sm">
      <section aria-label="Virtual questions" className="space-y-2 rounded-lg border border-line bg-surface p-3">
        <h3 className="font-medium text-ink">Variables for reports</h3>
        <p className="text-xs text-muted">
          A virtual question is computed when the data is downloaded, never during the interview, so it can be added or
          fixed after launch. Only a variable nothing in the survey uses can be virtual.
        </p>
        {!state.variables.length && <p className="text-xs text-muted">The questionnaire has no derived variables.</p>}
        <ul className="space-y-1">
          {state.variables.map((variable) => (
            <li className="flex flex-wrap items-start gap-2" key={variable.id}>
              <label className="flex items-center gap-2">
                <input
                  checked={variable.virtual}
                  disabled={busy}
                  onChange={(event) => void apply({ virtual: { [variable.id]: event.target.checked } })}
                  type="checkbox"
                />
                <span className="font-medium text-ink">{variable.id}</span>
              </label>
              <span className="text-xs text-muted">
                {variable.label || variable.definition} ({variable.values.join(", ")})
              </span>
              {variable.virtual && variable.kept_hidden && (
                <span className="w-full text-xs text-warn">{variable.kept_hidden}</span>
              )}
            </li>
          ))}
        </ul>
        {state.suggestions.length > 0 && (
          <div className="space-y-1 border-t border-line pt-2">
            <p className="text-xs font-medium text-ink-2">From the report plan</p>
            {state.suggestions.map((item) => (
              <div className="flex flex-wrap items-center gap-2" key={item.id}>
                <span className="text-xs">
                  <span className="font-medium text-ink">{item.id}</span>: {item.values.join(", ")}
                </span>
                <button className={button} disabled={busy} onClick={() => void apply({ add: [item.id] })} type="button">
                  Add as virtual question
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      <section aria-label="Reporting labels" className="space-y-2 rounded-lg border border-line bg-surface p-3">
        <h3 className="font-medium text-ink">Reporting labels</h3>
        <p className="text-xs text-muted">
          A short label shows in the data download and SPSS file instead of the full question text; respondents still
          see the full text.
        </p>
        {state.datamap.map((item) => (
          <p className="text-xs text-warn" key={item}>
            {item}
          </p>
        ))}
        <details>
          <summary className="cursor-pointer text-xs text-ink-2">Edit labels ({Object.keys(labels).length} questions)</summary>
          <div className="mt-2 grid gap-1">
            {Object.keys(labels).map((id) => (
              <label className="flex items-center gap-2 text-xs" key={id}>
                <span className="w-16 shrink-0 font-medium text-ink">{id}</span>
                <input
                  className="w-full rounded border border-line-strong bg-surface p-1"
                  maxLength={250}
                  onChange={(event) => setLabels((current) => ({ ...current, [id]: event.target.value }))}
                  value={labels[id]}
                />
              </label>
            ))}
          </div>
        </details>
        <button
          className={button}
          disabled={busy || !Object.keys(edits).length}
          onClick={() => void apply({ labels: edits })}
          type="button"
        >
          Save labels
        </button>
      </section>
      {error && (
        <p className="text-sm text-danger" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
