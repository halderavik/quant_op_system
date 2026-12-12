import { useEffect, useState } from "react";
import { downloadUrl } from "../api";
import {
  applyClarification,
  buildPackageOutputs,
  type PackageOutputs,
  decideClarification,
  getPackage,
  uploadPackage,
  type ClarificationItem,
  type PackageState,
} from "../studyApi";

const STATUS_TEXT: Record<ClarificationItem["status"], string> = {
  proposed: "To decide",
  accepted: "Accepted",
  rejected: "Rejected",
  applied: "Built",
  failed: "Not built",
  info: "For the record",
};

/** Clarifications still waiting for a decision, then accepted ones to build, then the rest. */
export function clarificationOrder(items: ClarificationItem[]): ClarificationItem[] {
  const rank: Record<ClarificationItem["status"], number> = {
    proposed: 0,
    accepted: 1,
    failed: 2,
    applied: 3,
    rejected: 4,
    info: 5,
  };
  return [...items].sort((a, b) => rank[a.status] - rank[b.status]);
}

/** Upload the quota file, clarification log, media zip and instructions at once. */
export function PackagePanel({
  projectId,
  onChanged,
}: {
  projectId: string;
  onChanged?: (artifactId: string) => Promise<void> | void;
}) {
  const [state, setState] = useState<PackageState | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [report, setReport] = useState<PackageState["files"]>([]);
  const [outputs, setOutputs] = useState<PackageOutputs | null>(null);

  async function writeOutputs() {
    setBusy("outputs");
    setError("");
    try {
      setOutputs(await buildPackageOutputs(projectId));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The documents could not be written.");
    } finally {
      setBusy("");
    }
  }

  useEffect(() => {
    let current = true;
    getPackage(projectId)
      .then((next) => current && setState(next))
      .catch((reason) => current && setError(reason instanceof Error ? reason.message : "The package could not be loaded."));
    return () => {
      current = false;
    };
  }, [projectId]);

  async function run(label: string, action: () => Promise<PackageState>) {
    setBusy(label);
    setError("");
    try {
      const next = await action();
      setState(next);
      setNotice(next.summary ?? "");
      if (next.files) setReport(next.files);
      if (next.artifact_id) await onChanged?.(next.artifact_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    } finally {
      setBusy("");
    }
  }

  if (!state) {
    return error ? (
      <p className="text-sm text-danger" role="alert">
        {error}
      </p>
    ) : (
      <p className="text-sm text-muted">Loading the package…</p>
    );
  }
  const button =
    "rounded border border-line-strong px-2 py-1 text-xs font-medium text-ink hover:bg-surface-2 disabled:opacity-50";
  const quota = state.quota_file;
  const accepted = state.clarifications.filter((item) => item.status === "accepted" || item.status === "failed");
  return (
    <div className="space-y-4 text-sm">
      {notice && <p className="text-xs text-ink-2" role="status">{notice}</p>}
      {error && <p className="text-xs text-danger" role="alert">{error}</p>}

      <section aria-label="Upload package" className="space-y-2 rounded-lg border border-line bg-surface p-3">
        <h3 className="font-medium text-ink">Supporting files</h3>
        <p className="text-xs text-muted">
          Add the quota file (.xls or .xlsx), the clarification log, a zip of images and videos, and any email
          instructions together. Each file is recognised by what it holds, not by its name.
        </p>
        <input
          accept=".xls,.xlsx,.csv,.zip,.docx,.pdf,.txt,.md,.eml"
          aria-label="Package files"
          multiple
          onChange={(event) => setFiles(Array.from(event.target.files ?? []))}
          type="file"
        />
        <div>
          <button
            className={button}
            disabled={Boolean(busy) || !files.length}
            onClick={() => void run("upload", () => uploadPackage(projectId, files))}
            type="button"
          >
            {busy === "upload" ? "Reading files…" : `Upload ${files.length || ""} file${files.length === 1 ? "" : "s"}`}
          </button>
        </div>
        {report && report.length > 0 && (
          <ul aria-label="Uploaded files" className="space-y-1 text-xs">
            {report.map((item) => (
              <li key={item.filename}>
                <span className="font-medium text-ink">{item.filename}</span>{" "}
                <span className="text-muted">({item.kind})</span> {item.summary}
              </li>
            ))}
          </ul>
        )}
      </section>

      {quota && (
        <section aria-label="Quota file" className="space-y-2 rounded-lg border border-line bg-surface p-3">
          <h3 className="font-medium text-ink">Quota file: {quota.filename}</h3>
          <p className="text-xs text-ink-2">{quota.summary}</p>
          {quota.programmed.length > 0 && (
            <p className="text-xs text-muted">Programmed: {quota.programmed.join(", ")}</p>
          )}
          {quota.confirm.length > 0 && (
            <div className="text-xs">
              <p className="font-medium text-warn">Please confirm</p>
              <ul className="list-disc pl-5">
                {quota.confirm.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </div>
          )}
          {quota.mappings.some((item) => item.note) && (
            <div className="text-xs">
              <p className="font-medium text-ink">Matched under another code</p>
              <ul className="list-disc pl-5">
                {quota.mappings
                  .filter((item) => item.note)
                  .map((item) => (
                    <li key={item.marker}>{item.note}</li>
                  ))}
              </ul>
            </div>
          )}
          {quota.left_out.length > 0 && (
            <details className="text-xs">
              <summary className="cursor-pointer text-muted">Left out or kept for later ({quota.left_out.length})</summary>
              <ul className="list-disc pl-5">
                {quota.left_out.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </details>
          )}
        </section>
      )}

      {state.clarifications.length > 0 && (
        <section aria-label="Clarifications" className="space-y-2 rounded-lg border border-line bg-surface p-3">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-medium text-ink">Clarification log</h3>
            <span className="text-xs text-muted">
              Accept the changes the survey should follow; accepted ones are built and tested like any request.
            </span>
          </div>
          <ul className="space-y-2">
            {clarificationOrder(state.clarifications).map((item) => (
              <li className="rounded border border-line p-2 text-xs" key={item.id}>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-ink">
                    {item.id} · {item.topic}
                  </span>
                  <span className="text-muted">{STATUS_TEXT[item.status]}</span>
                  <span className="ml-auto flex gap-1">
                    {item.status === "proposed" && (
                      <>
                        <button
                          className={button}
                          disabled={Boolean(busy)}
                          onClick={() => void run(item.id, () => decideClarification(projectId, item.id, "accept"))}
                          type="button"
                        >
                          Accept
                        </button>
                        <button
                          className={button}
                          disabled={Boolean(busy)}
                          onClick={() => void run(item.id, () => decideClarification(projectId, item.id, "reject"))}
                          type="button"
                        >
                          Reject
                        </button>
                      </>
                    )}
                    {(item.status === "accepted" || item.status === "failed") && (
                      <button
                        className={button}
                        disabled={Boolean(busy)}
                        onClick={() => void run(item.id, () => applyClarification(projectId, item.id))}
                        type="button"
                      >
                        {busy === item.id ? "Building…" : "Build it"}
                      </button>
                    )}
                    {item.status !== "proposed" && (
                      <button
                        className={button}
                        disabled={Boolean(busy)}
                        onClick={() => void run(item.id, () => decideClarification(projectId, item.id, "reopen"))}
                        type="button"
                      >
                        Reopen
                      </button>
                    )}
                  </span>
                </div>
                <p className="mt-1 text-ink-2">{item.item}</p>
                {item.resolution && <p className="text-muted">Agreed: {item.resolution}</p>}
                {item.note && <p className="text-muted">{item.note}</p>}
              </li>
            ))}
          </ul>
          {accepted.length > 1 && (
            <p className="text-xs text-muted">{accepted.length} accepted changes are waiting to be built.</p>
          )}
        </section>
      )}

      {state.missing.length > 0 && (
        <section aria-label="Missing inputs" className="space-y-1 rounded-lg border border-line bg-surface p-3">
          <h3 className="font-medium text-ink">Still needed from the client</h3>
          <ul className="list-disc pl-5 text-xs">
            {state.missing.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </section>
      )}

      <section aria-label="Documents" className="space-y-2 rounded-lg border border-line bg-surface p-3">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-medium text-ink">Client summary and accuracy report</h3>
          <button className={`${button} ml-auto`} disabled={Boolean(busy)} onClick={() => void writeOutputs()} type="button">
            {busy === "outputs" ? "Testing and writing…" : "Test and write them"}
          </button>
        </div>
        <p className="text-xs text-muted">
          Both are built from the plan, the quota file and the generated tests: a PDF for the client and a report for the
          research team.
        </p>
        {outputs && (
          <div className="space-y-1 text-xs">
            <p className="text-ink-2" role="status">{outputs.summary}</p>
            <p className="flex gap-3">
              <a className="text-accent underline" href={downloadUrl(outputs.client_summary)}>
                Client summary (PDF)
              </a>
              <a className="text-accent underline" href={downloadUrl(outputs.accuracy_report)}>
                Accuracy report (Markdown)
              </a>
            </p>
          </div>
        )}
      </section>
    </div>
  );
}
