import { useEffect, useState } from "react";
import { applyQuotas, getQuotas, saveQuotas, type QuotaLimitsInput, type QuotaView } from "../api";

/** A text box's value as a limit: blank is no limit; otherwise a whole number or percentage. */
export function readLimit(text: string, percent: boolean): number | null | undefined {
  const value = text.trim();
  if (!value) return percent ? undefined : null;
  const number = Number(value.replace(/%$/, ""));
  if (!Number.isFinite(number) || number < 0) return undefined;
  if (percent) return number <= 100 ? number : undefined;
  return Number.isInteger(number) ? number : undefined;
}

/** The limits as typed, ready to save, or the first problem with them. */
export function limitsFromDraft(
  view: QuotaView,
  total: string,
  draft: Record<string, string[]>,
): QuotaLimitsInput | string {
  const overall = total.trim() ? Number(total) : null;
  if (overall !== null && (!Number.isInteger(overall) || overall <= 0)) {
    return "The total must be a whole number above zero, or blank.";
  }
  const tables: QuotaLimitsInput["tables"] = [];
  for (const table of view.tables) {
    const cells: QuotaLimitsInput["tables"][number]["cells"] = [];
    for (const [index, text] of (draft[table.id] ?? []).entries()) {
      const value = readLimit(text, table.percent);
      if (value === undefined) {
        const group = table.cells[index]?.groups.join(" / ") ?? "";
        return table.percent
          ? `${table.title}, ${group}: enter a percentage from 0 to 100.`
          : `${table.title}, ${group}: enter a whole number, or leave it blank for no limit.`;
      }
      cells.push(table.percent ? { limit: null, percent: value } : { limit: value, percent: null });
    }
    if (table.percent) {
      const sum = cells.reduce((total, cell) => total + (cell.percent ?? 0), 0);
      if (Math.abs(sum - 100) > 0.5) return `${table.title}: the percentages add to ${sum}%, not 100%.`;
    }
    tables.push({ id: table.id, cells });
  }
  if (overall === null && view.tables.some((table) => table.percent && !table.table_total)) {
    return "Percentage quotas need a total.";
  }
  return { total: overall, tables };
}

function draftOf(view: QuotaView): Record<string, string[]> {
  return Object.fromEntries(
    view.tables.map((table) => [
      table.id,
      table.cells.map((cell) =>
        table.percent ? String(cell.percent ?? "") : cell.limit === null ? "" : String(cell.limit),
      ),
    ]),
  );
}

/** Edit quota limits; save rebuilds the XML and quota.xls, apply sets them in Decipher. */
export function QuotaEditor({
  projectId,
  onClose,
  onChanged,
}: {
  projectId: string;
  onClose: () => void;
  onChanged?: (artifactId: string) => Promise<void> | void;
}) {
  const [view, setView] = useState<QuotaView | null>(null);
  const [total, setTotal] = useState("");
  const [draft, setDraft] = useState<Record<string, string[]>>({});
  const [busy, setBusy] = useState<"" | "save" | "apply">("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let live = true;
    getQuotas(projectId)
      .then((loaded) => {
        if (!live) return;
        setView(loaded);
        setTotal(loaded.total === null ? "" : String(loaded.total));
        setDraft(draftOf(loaded));
      })
      .catch((reason) => live && setError(reason instanceof Error ? reason.message : "The quotas did not load."));
    return () => {
      live = false;
    };
  }, [projectId]);

  if (!view) return error ? <p className="text-danger" role="alert">{error}</p> : <p className="text-muted">Loading quotas…</p>;

  async function save() {
    if (!view) return;
    const limits = limitsFromDraft(view, total, draft);
    if (typeof limits === "string") {
      setError(limits);
      return;
    }
    setBusy("save");
    setError("");
    setMessage("");
    try {
      const result = await saveQuotas(projectId, limits);
      setView(result);
      setMessage(result.summary ?? "Saved.");
      setSaved(true);
      if (result.artifact_id && onChanged) await onChanged(result.artifact_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The limits were not saved.");
    } finally {
      setBusy("");
    }
  }

  async function apply() {
    setBusy("apply");
    setError("");
    setMessage("");
    try {
      setMessage((await applyQuotas(projectId)).summary);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Decipher did not take the limits.");
    } finally {
      setBusy("");
    }
  }

  return (
    <div aria-label="Edit quota limits" className="space-y-3" role="region">
      <label className="flex items-center gap-2 text-xs">
        <span className="w-32 text-ink-2">Total completes</span>
        <input
          className="w-24 rounded border border-line-strong bg-surface px-2 py-1 font-mono"
          inputMode="numeric"
          onChange={(event) => setTotal(event.target.value)}
          placeholder="no limit"
          value={total}
        />
      </label>
      {view.tables.map((table) => (
        <fieldset className="space-y-1" key={table.id}>
          <legend className="text-xs font-semibold text-ink">
            {table.title}
            {table.percent ? " (% of total)" : ""}
          </legend>
          {table.cells.map((cell, index) => (
            <label className="flex items-center gap-2 text-xs" key={cell.groups.join("/")}>
              <span className="w-32 truncate text-ink-2" title={cell.groups.join(" / ")}>
                {cell.groups.join(" / ")}
              </span>
              <input
                aria-label={`${table.title}: ${cell.groups.join(" / ")}`}
                className="w-24 rounded border border-line-strong bg-surface px-2 py-1 font-mono"
                inputMode="decimal"
                onChange={(event) =>
                  setDraft((current) => ({
                    ...current,
                    [table.id]: (current[table.id] ?? []).map((text, at) => (at === index ? event.target.value : text)),
                  }))
                }
                placeholder={table.percent ? "%" : "no limit"}
                value={draft[table.id]?.[index] ?? ""}
              />
              {table.percent && <span className="text-muted">%</span>}
            </label>
          ))}
        </fieldset>
      ))}
      {error && <p className="text-danger" role="alert">{error}</p>}
      {message && <p className="text-ink" role="status">{message}</p>}
      <div className="flex flex-wrap gap-2">
        <button
          className="rounded bg-accent px-3 py-1.5 text-xs font-medium text-on-accent disabled:opacity-50"
          disabled={busy !== ""}
          onClick={save}
          type="button"
        >
          {busy === "save" ? "Saving…" : "Save limits"}
        </button>
        {view.in_decipher && (
          <button
            className="rounded border border-line-strong bg-surface px-3 py-1.5 text-xs disabled:opacity-50"
            disabled={busy !== "" || !view.xml_current}
            onClick={apply}
            title={view.xml_current ? undefined : "Program the survey again first: the XML is older than the questionnaire."}
            type="button"
          >
            {busy === "apply" ? "Applying…" : "Apply limits in Decipher"}
          </button>
        )}
        <button className="px-2 py-1.5 text-xs text-muted hover:text-ink" onClick={onClose} type="button">
          Close
        </button>
      </div>
      <p className="text-xs text-muted">
        Saving rebuilds the XML and quota.xls; nothing is sent to Decipher.
        {view.in_decipher &&
          ` Apply sets the saved limits on the Decipher survey at ${view.survey_path}, live surveys included${saved ? "" : ", once you have saved them"}.`}
      </p>
    </div>
  );
}
