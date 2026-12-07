import type { LiveCheck, LiveEditMode } from "../api";

/** One line on how many respondents the live survey has, by status. */
export function respondentLine(respondents: Record<string, number>): string {
  const names: Record<string, string> = {
    completed: "completed",
    partial: "partial",
    terminated: "terminated",
    over_quota: "over quota",
  };
  const parts = Object.entries(respondents)
    .filter(([, count]) => count > 0)
    .map(([status, count]) => `${count} ${names[status] ?? status}`);
  return parts.length ? parts.join(", ") : "no respondents yet";
}

/** Whether every blocking change can be repaired here. */
export function canRepair(check: LiveCheck): boolean {
  const block = check.report?.block ?? [];
  return block.length > 0 && block.every((change) => Boolean(change.repair));
}

/** What uploading to a live survey would do, with Repair, Override and Cancel. */
export function LiveEditReport({
  check,
  busy,
  onChoose,
  onCancel,
}: {
  check: LiveCheck;
  busy: boolean;
  onChoose: (mode: LiveEditMode) => void;
  onCancel: () => void;
}) {
  const report = check.report;
  if (!report) return null;
  return (
    <div className="mt-3 space-y-3 rounded border border-danger bg-surface p-3" role="region" aria-label="Live survey check">
      <p className="font-medium text-danger">
        This survey is {check.state} with {respondentLine(check.respondents)}. This update would damage data already collected.
      </p>
      <ul className="list-disc space-y-1 pl-5">
        {report.block.map((change) => (
          <li key={`${change.kind}-${change.label}`}>
            {change.message}
            {change.repair ? <span className="text-ink-2"> Repair: {change.repair}.</span> : <span className="text-danger"> Cannot be repaired here.</span>}
          </li>
        ))}
      </ul>
      {report.warn.length > 0 && (
        <details>
          <summary className="cursor-pointer">Changes respondents will see ({report.warn.length})</summary>
          <pre className="mt-2 whitespace-pre-wrap text-xs text-ink-2">{report.change_log}</pre>
        </details>
      )}
      <div className="flex flex-wrap gap-2">
        <button
          className="rounded bg-accent px-3 py-1.5 font-medium text-on-accent disabled:opacity-50"
          disabled={busy || !canRepair(check)}
          onClick={() => onChoose("repair")}
          type="button"
        >
          Repair and upload
        </button>
        <button
          className="rounded border border-danger px-3 py-1.5 text-danger disabled:opacity-50"
          disabled={busy}
          onClick={() => onChoose("override")}
          type="button"
        >
          Upload anyway
        </button>
        <button className="rounded border border-line-strong bg-surface px-3 py-1.5" disabled={busy} onClick={onCancel} type="button">
          Cancel
        </button>
      </div>
    </div>
  );
}
