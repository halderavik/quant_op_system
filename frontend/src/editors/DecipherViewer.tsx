import { useEffect, useState } from "react";
import { downloadUrl, listTodos, liveCheck, type LiveCheck, type LiveEditMode } from "../api";
import { LiveEditReport } from "./LiveEditReport";
import { cn } from "../ui";
import { TodoPanel } from "./TodoPanel";
import { LogicQa } from "./LogicQa";
import { XmlCompare } from "./XmlCompare";
import { QuotaEditor } from "./QuotaEditor";
import { ChoiceDesigns } from "./ChoiceDesigns";
import { AiFixBox } from "./AiFixBox";
import { MediaPanel } from "./MediaPanel";
import { RequestsPanel } from "./RequestsPanel";
import { LanguagesPanel } from "./LanguagesPanel";
import { ReportingPanel } from "./ReportingPanel";
import { ModulesPanel } from "./ModulesPanel";
import { PackagePanel } from "./PackagePanel";
import { PlanTests } from "./PlanTests";

type Tab = "overview" | "todos" | "requests" | "package" | "logic" | "designs" | "media" | "languages" | "reporting" | "modules" | "compare";

type CoverageItem = {
  question_id?: string;
  element?: string;
  status?: string;
};

type QuotaSheet = { name: string; rows: (string | number | null)[][] };
type QuotaCall = { sheet: string; label: string; after: string | null; tables: string[] };

export function DecipherViewer({
  content,
  onPreview,
  onUpload,
  projectId,
  version = 0,
  onChanged,
}: {
  content: Record<string, unknown>;
  onPreview: () => void;
  onUpload?: (liveEdit?: LiveEditMode) => Promise<void>;
  projectId?: string;
  version?: number;
  onChanged?: (artifactId: string) => Promise<void> | void;
}) {
  const [tab, setTab] = useState<Tab>("overview");
  const [openTodos, setOpenTodos] = useState<number | null>(null);
  useEffect(() => {
    if (!projectId) return;
    let live = true;
    listTodos(projectId)
      .then((list) => live && setOpenTodos(list.open))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [projectId, version]);
  const tabs: [Tab, string][] = [
    ["overview", "Overview"],
    ["todos", openTodos === null ? "To-dos" : `To-dos (${openTodos})`],
    ["requests", "Requests"],
    ["package", "Package"],
    ["logic", "Logic test"],
    ["designs", "Designs"],
    ["media", "Media"],
    ["languages", "Languages"],
    ["reporting", "Reporting"],
    ["modules", "Modules"],
    ["compare", "Compare XML"],
  ];
  return (
    <div className="space-y-4">
      {projectId && (
        <div aria-label="Decipher survey views" className="flex gap-1 border-b border-line" role="tablist">
          {tabs.map(([value, label]) => (
            <button
              aria-selected={tab === value}
              className={cn(
                "-mb-px border-b-2 px-3 py-1.5 text-sm font-medium",
                tab === value ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink",
              )}
              key={value}
              onClick={() => setTab(value)}
              role="tab"
              type="button"
            >
              {label}
            </button>
          ))}
        </div>
      )}
      {projectId && tab === "todos" ? (
        <TodoPanel onChanged={onChanged ?? (() => undefined)} onCount={setOpenTodos} projectId={projectId} version={version} />
      ) : projectId && tab === "requests" ? (
        <RequestsPanel onChanged={onChanged} projectId={projectId} version={version ?? 0} />
      ) : projectId && tab === "package" ? (
        <PackagePanel onChanged={onChanged} projectId={projectId} />
      ) : projectId && tab === "logic" ? (
        <div className="space-y-4">
          <PlanTests projectId={projectId} />
          <LogicQa projectId={projectId} />
        </div>
      ) : projectId && tab === "designs" ? (
        <ChoiceDesigns onChanged={onChanged} projectId={projectId} />
      ) : projectId && tab === "media" ? (
        <MediaPanel onChanged={onChanged} projectId={projectId} />
      ) : projectId && tab === "languages" ? (
        <LanguagesPanel onChanged={onChanged} projectId={projectId} />
      ) : projectId && tab === "reporting" ? (
        <ReportingPanel onChanged={onChanged} projectId={projectId} />
      ) : projectId && tab === "modules" ? (
        <ModulesPanel onChanged={onChanged} projectId={projectId} />
      ) : projectId && tab === "compare" ? (
        <XmlCompare projectId={projectId} />
      ) : (
        <Overview content={content} onChanged={onChanged} onPreview={onPreview} onUpload={onUpload} projectId={projectId} />
      )}
    </div>
  );
}

function Overview({
  content,
  onPreview,
  onUpload,
  projectId,
  onChanged,
}: {
  content: Record<string, unknown>;
  onPreview: () => void;
  onUpload?: (liveEdit?: LiveEditMode) => Promise<void>;
  projectId?: string;
  onChanged?: (artifactId: string) => Promise<void> | void;
}) {
  const [busy, setBusy] = useState(false);
  const [kept, setKept] = useState(false);
  const [error, setError] = useState("");
  const [check, setCheck] = useState<LiveCheck | null>(null);

  async function send(mode: LiveEditMode) {
    if (!onUpload) return;
    setBusy(true);
    setError("");
    try {
      if (mode === "check" && projectId) {
        const found = await liveCheck(projectId);
        if (found.live && (found.report?.block.length ?? 0) > 0) {
          setCheck(found);
          return;
        }
      }
      await onUpload(mode);
      setCheck(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The upload failed.");
    } finally {
      setBusy(false);
    }
  }
  const fileId = typeof content.file_id === "string" ? content.file_id : "";
  const xml = typeof content.xml === "string" ? content.xml : "";
  const warnings = stringList(content.warnings);
  const items = Array.isArray(content.items) ? (content.items as CoverageItem[]) : [];
  const launch = typeof content.launch === "string" ? content.launch : "not_configured";
  const surveyUrl = typeof content.survey_url === "string" ? content.survey_url : "";
  const surveyPath = typeof content.survey_path === "string" ? content.survey_path : "";
  const launchMessage = typeof content.launch_message === "string" ? content.launch_message : "";
  const quotaFileId = typeof content.quota_file_id === "string" ? content.quota_file_id : "";
  const quotaSheets = Array.isArray(content.quota_sheets) ? (content.quota_sheets as QuotaSheet[]) : [];
  const quotaCalls = Array.isArray(content.quota_calls) ? (content.quota_calls as QuotaCall[]) : [];
  return (
    <div className="space-y-4 text-sm">
      {launch === "awaiting_confirmation" && !kept ? (
        <div className="rounded-lg border border-accent bg-accent-soft p-3" role="region" aria-label="Upload to Decipher">
          <p className="font-medium text-ink">{launchMessage || "Ready to upload to Decipher."}</p>
          <p className="mt-1 text-ink-2">
            Nothing has been sent yet. Uploading changes your Decipher account; a live survey is checked first so the data already collected stays usable.
          </p>
          {error && <p className="mt-2 text-danger" role="alert">{error}</p>}
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              className="rounded bg-accent px-3 py-1.5 font-medium text-on-accent disabled:opacity-50"
              disabled={busy || !onUpload || check !== null}
              onClick={() => void send("check")}
              type="button"
            >
              {busy ? "Uploading…" : "Upload to Decipher"}
            </button>
            <button
              className="rounded border border-line-strong bg-surface px-3 py-1.5"
              disabled={busy}
              onClick={() => setKept(true)}
              type="button"
            >
              Keep XML only
            </button>
          </div>
          {check && <LiveEditReport busy={busy} check={check} onCancel={() => setCheck(null)} onChoose={(mode) => void send(mode)} />}
        </div>
      ) : launch === "awaiting_confirmation" ? (
        <p>Kept as XML only. Download it below, or ask to upload it later.</p>
      ) : launch === "uploaded" && surveyUrl ? (
        <p>
          Uploaded to Decipher at {surveyPath}.{" "}
          <a className="underline" href={surveyUrl} rel="noreferrer">
            Open survey
          </a>
        </p>
      ) : launch === "failed" ? (
        <div className="space-y-3">
          <p>{launchMessage || "Decipher did not accept this survey. Download the XML and import it."}</p>
          {projectId && (
            <AiFixBox
              errors={stringList(content.launch_errors)}
              needs={stringList(content.ai_needs)}
              onChanged={onChanged}
              projectId={projectId}
            />
          )}
        </div>
      ) : (
        <p>This XML is for import into Decipher. Direct launch is not connected.</p>
      )}
      <div className="flex flex-wrap gap-3">
        {fileId ? (
          <a className="inline-block underline" href={downloadUrl(fileId)}>Download XML</a>
        ) : (
          <p>The XML file is not ready.</p>
        )}
        {quotaFileId && (
          <a className="inline-block underline" href={downloadUrl(quotaFileId)}>Download quota.xls</a>
        )}
        <button
          className="rounded border border-line-strong bg-surface px-3 py-1.5 disabled:opacity-50"
          disabled={!xml}
          onClick={onPreview}
          type="button"
        >
          Preview survey
        </button>
      </div>
      {quotaCalls.length > 0 && (
        <Quotas calls={quotaCalls} onChanged={onChanged} projectId={projectId} sheets={quotaSheets} />
      )}
      <ul className="space-y-1">
        {items.map((item) => (
          <li key={item.question_id}>
            {item.question_id}: {item.element} ({item.status})
          </li>
        ))}
      </ul>
      {warnings.length > 0 && (
        <ul className="list-disc pl-5 text-warn">
          {warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The quota tables Decipher reads from quota.xls, and where the survey checks each sheet. */
function Quotas({
  calls,
  sheets,
  projectId,
  onChanged,
}: {
  calls: QuotaCall[];
  sheets: QuotaSheet[];
  projectId?: string;
  onChanged?: (artifactId: string) => Promise<void> | void;
}) {
  const [editing, setEditing] = useState(false);
  const defines = sheets.find((sheet) => sheet.name === "defines");
  const groups = defines
    ? defines.rows.map((row) => ({ name: String(row[0] ?? ""), when: String(row[1] ?? ""), label: String(row[2] ?? "") }))
    : [];
  return (
    <section aria-label="Quotas" className="space-y-2 rounded-lg border border-line bg-surface p-3">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="font-medium text-ink">Quotas</h3>
        {projectId && !editing && (
          <button className="text-xs underline" onClick={() => setEditing(true)} type="button">
            Edit limits
          </button>
        )}
      </div>
      {projectId && editing && (
        <QuotaEditor onChanged={onChanged} onClose={() => setEditing(false)} projectId={projectId} />
      )}
      <p className="text-xs text-muted">
        Decipher reads these from quota.xls. A respondent who fits no cell of a table is screened out; one whose cell is
        full leaves as over quota.
      </p>
      {calls.map((call) => {
        const sheet = sheets.find((item) => item.name === call.sheet);
        return (
          <div className="space-y-1" key={call.label}>
            <p className="text-xs text-ink-2">
              Checked {call.after ? `after ${call.after}` : "at the start"} (sheet {call.sheet})
            </p>
            {sheet && (
              <table className="text-xs">
                <tbody>
                  {sheet.rows.map((row, rowIndex) => (
                    <tr className={String(row[0] ?? "").startsWith("#") ? "font-semibold" : ""} key={rowIndex}>
                      {row.length === 0 ? (
                        <td className="h-2" colSpan={4} />
                      ) : (
                        row.map((cell, cellIndex) => (
                          <td className="pr-4 font-mono" key={cellIndex}>
                            {cell === null ? "" : String(cell)}
                          </td>
                        ))
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        );
      })}
      {groups.length > 0 && (
        <details>
          <summary className="cursor-pointer text-xs font-medium text-ink">Who counts in each group ({groups.length})</summary>
          <ul className="mt-1 space-y-0.5 text-xs">
            {groups.map((group) => (
              <li key={group.name}>
                <span className="font-mono">{group.name}</span>
                {group.label && ` (${group.label})`}: <span className="font-mono">{group.when === "plus" ? "everyone" : group.when}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function stringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === "string");
}
