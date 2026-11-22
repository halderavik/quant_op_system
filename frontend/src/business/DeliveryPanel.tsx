import { useEffect, useState } from "react";
import { downloadUrl } from "../api";
import { deliverData, type Delivery, type DeliveryScan, listDeliveries, scanDelivery } from "../businessApi";
import { Badge, Button } from "../ui";

const input = "h-7 rounded-md border border-line-strong bg-surface px-2 text-xs";

/** Deliver respondent data with personal details removed, and the log of every delivery. */
export function DeliveryPanel({ projectId }: { projectId: string }) {
  const [scan, setScan] = useState<DeliveryScan | null>(null);
  const [log, setLog] = useState<Delivery[]>([]);
  const [recipient, setRecipient] = useState("");
  const [purpose, setPurpose] = useState("");
  const [deliveredBy, setDeliveredBy] = useState("");
  const [keepLinkage, setKeepLinkage] = useState(false);
  const [format, setFormat] = useState<"sav" | "csv">("sav");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    setScan(null);
    setMessage("");
    setError("");
    listDeliveries(projectId).then((body) => live && setLog(body.deliveries)).catch(() => undefined);
    scanDelivery(projectId)
      .then((body) => live && setScan(body))
      .catch((reason: Error) => live && setError(reason.message));
    return () => {
      live = false;
    };
  }, [projectId]);

  const direct = scan?.columns.filter((c) => c.kind === "direct") ?? [];
  const linkage = scan?.columns.filter((c) => c.kind === "linkage") ?? [];

  return (
    <section aria-label="Data delivery" className="space-y-4 text-sm">
      <p className="text-ink-2">
        Respondent data leaves the project only from here. Each delivery removes personal details, writes a fresh file,
        and logs who received it and why. Connectors refuse to send respondent-level files that didn't come from a
        delivery.
      </p>
      {error && <p className="text-danger" role="alert">{error}</p>}
      {scan && (
        <div className="rounded-lg border border-line bg-surface p-3">
          <h3 className="font-semibold text-ink">What a delivery removes</h3>
          <p className="text-xs text-muted">
            Active dataset v{scan.dataset_version}: {scan.rows.toLocaleString()} rows, {scan.column_count} variables.
          </p>
          <div className="mt-2 grid gap-3 md:grid-cols-3">
            <div>
              <p className="text-xs font-medium text-ink">Always removed</p>
              {direct.length ? (
                <ul className="mt-1 space-y-0.5 text-xs">
                  {direct.map((c) => <li key={c.name}><span className="font-mono">{c.name}</span> <span className="text-muted">{c.reason}</span></li>)}
                </ul>
              ) : <p className="mt-1 text-xs text-muted">No names, emails, phones, addresses or IP addresses found.</p>}
            </div>
            <div>
              <p className="text-xs font-medium text-ink">Ids that could link back to a person</p>
              {linkage.length ? (
                <ul className="mt-1 space-y-0.5 text-xs">
                  {linkage.map((c) => <li key={c.name}><span className="font-mono">{c.name}</span> <span className="text-muted">{c.reason}</span></li>)}
                </ul>
              ) : <p className="mt-1 text-xs text-muted">None found.</p>}
              {linkage.length > 0 && (
                <label className="mt-1 flex items-center gap-1 text-xs text-ink-2">
                  <input checked={keepLinkage} onChange={(e) => setKeepLinkage(e.target.checked)} type="checkbox" />
                  Keep these (the recipient needs to match records)
                </label>
              )}
            </div>
            <div>
              <p className="text-xs font-medium text-ink">Redacted inside text answers</p>
              {Object.keys(scan.values).length ? (
                <ul className="mt-1 space-y-0.5 text-xs">
                  {Object.entries(scan.values).map(([column, counts]) => (
                    <li key={column}>
                      <span className="font-mono">{column}</span>{" "}
                      <span className="text-muted">{Object.entries(counts).map(([kind, n]) => `${n} ${kind}`).join(", ")}</span>
                    </li>
                  ))}
                </ul>
              ) : <p className="mt-1 text-xs text-muted">No emails, phone numbers, IP or web addresses in the answers.</p>}
            </div>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3">
            <input aria-label="Recipient" className={`${input} w-48`} onChange={(e) => setRecipient(e.target.value)} placeholder="Who receives it" value={recipient} />
            <input aria-label="Purpose" className={`${input} min-w-[12rem] flex-1`} onChange={(e) => setPurpose(e.target.value)} placeholder="Why (final data, wave 1 top-line…)" value={purpose} />
            <input aria-label="Delivered by" className={`${input} w-36`} onChange={(e) => setDeliveredBy(e.target.value)} placeholder="Your name" value={deliveredBy} />
            <select aria-label="Format" className={input} onChange={(e) => setFormat(e.target.value as "sav" | "csv")} value={format}>
              <option value="sav">SPSS .sav</option>
              <option value="csv">CSV</option>
            </select>
            <Button
              disabled={busy || !recipient.trim()}
              onClick={async () => {
                setBusy(true);
                setError("");
                try {
                  const entry = await deliverData(projectId, { recipient, purpose, keep_linkage: keepLinkage, file_format: format, delivered_by: deliveredBy });
                  setLog([entry, ...log]);
                  setMessage(`${entry.file_name} is ready for ${entry.recipient}. ${entry.removed.length} column(s) removed.`);
                  window.location.assign(downloadUrl(entry.file_id));
                } catch (reason) {
                  setError(reason instanceof Error ? reason.message : "The delivery failed.");
                } finally {
                  setBusy(false);
                }
              }}
              size="sm"
              variant="primary"
            >
              {busy ? "Preparing…" : "Deliver data"}
            </Button>
          </div>
          {message && <p className="mt-2 text-xs text-accent" role="status">{message}</p>}
        </div>
      )}
      <div className="rounded-lg border border-line bg-surface p-3">
        <h3 className="font-semibold text-ink">Delivery log</h3>
        {log.length === 0 ? (
          <p className="mt-1 text-xs text-muted">Nothing has been delivered from this project yet.</p>
        ) : (
          <ul className="mt-2 divide-y divide-line">
            {log.map((entry) => (
              <li className="py-2 text-xs" key={entry.id}>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-ink">{entry.recipient}</span>
                  <span className="text-muted">{entry.delivered_at.replace("T", " ").slice(0, 16)}</span>
                  <Badge>{entry.format.toUpperCase()}</Badge>
                  {entry.sent.length > 0 && <Badge tone="accent">Sent {entry.sent.length}×</Badge>}
                  <a className="ml-auto underline" href={downloadUrl(entry.file_id)}>{entry.file_name}</a>
                </div>
                <p className="text-ink-2">
                  {entry.purpose || "No purpose given"} · dataset v{entry.dataset_version}, {entry.rows.toLocaleString()} rows, {entry.columns_kept} variables
                  {entry.delivered_by ? ` · by ${entry.delivered_by}` : ""}
                </p>
                <p className="text-muted">
                  Removed: {entry.removed.map((c) => c.name).join(", ") || "nothing"}
                  {entry.kept_linkage.length ? ` · kept ids: ${entry.kept_linkage.map((c) => c.name).join(", ")}` : ""}
                  {Object.keys(entry.redacted).length ? ` · redacted in ${Object.keys(entry.redacted).join(", ")}` : ""}
                </p>
                {entry.sent.map((send) => (
                  <p className="text-muted" key={send.at}>Sent {send.at.replace("T", " ").slice(0, 16)}: {send.where}</p>
                ))}
                <p className="font-mono text-[10px] text-muted">SHA-256 {entry.sha256}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
