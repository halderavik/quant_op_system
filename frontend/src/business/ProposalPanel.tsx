import { useEffect, useState } from "react";
import { downloadUrl } from "../api";
import { acceptProposal, exportProposal, getProposal, type Proposal, type ProposalInputs, saveProposal } from "../businessApi";
import { Badge, Button } from "../ui";

const field = "h-7 w-full rounded-md border border-line-strong bg-surface px-2 text-xs";

/** "2026-11-23" as "23 Nov", read as a calendar date (no time zone shift). */
function shortDate(iso: string): string {
  const [year, month, day] = iso.split("-").map(Number);
  return new Date(year, month - 1, day).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/** Proposal: inputs filled from the project, worked-out price and timeline, Word export, acceptance. */
export function ProposalPanel({ projectId, onChanged }: { projectId: string; onChanged: () => Promise<void> | void }) {
  const [inputs, setInputs] = useState<ProposalInputs | null>(null);
  const [sources, setSources] = useState<Record<string, string>>({});
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [acceptedBy, setAcceptedBy] = useState("");
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    setProposal(null);
    setMessage("");
    getProposal(projectId)
      .then((body) => {
        if (!live) return;
        setProposal(body.proposal);
        setInputs(body.proposal?.inputs ?? body.defaults.inputs);
        setSources(body.defaults.sources);
      })
      .catch((reason: Error) => live && setError(reason.message));
    return () => {
      live = false;
    };
  }, [projectId]);

  async function act(kind: string, work: () => Promise<void>) {
    setBusy(kind);
    setError("");
    setMessage("");
    try {
      await work();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    } finally {
      setBusy("");
    }
  }

  if (!inputs) return error ? <p className="text-sm text-danger" role="alert">{error}</p> : <p className="text-sm text-muted">Loading…</p>;
  const set = (patch: Partial<ProposalInputs>) => setInputs({ ...inputs, ...patch });
  const deliver = inputs.deliverables;
  const setDeliver = (patch: Partial<ProposalInputs["deliverables"]>) => set({ deliverables: { ...deliver, ...patch } });
  const accepted = proposal?.status === "accepted";
  const money = (value: number) => `${proposal?.price.currency ?? inputs.currency} ${value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const from = (key: string) => (sources[key] ? <span className="ml-1 text-[10px] text-muted">from {sources[key]}</span> : null);

  return (
    <section aria-label="Proposal" className="space-y-4 text-sm">
      <p className="text-ink-2">
        Work out a proposal from what the project already knows: the brief, the questionnaire's length, and the sample
        quote. Every hour and price line is a plain calculation you can check and change. When the client accepts, the
        project is set up from it.
      </p>
      <fieldset className="grid gap-3 rounded-lg border border-line bg-surface p-3 sm:grid-cols-2" disabled={accepted}>
        <label className="text-xs text-ink-2">Study title<input className={field} onChange={(e) => set({ title: e.target.value })} value={inputs.title} /></label>
        <label className="text-xs text-ink-2">Client<input className={field} onChange={(e) => set({ client: e.target.value })} value={inputs.client} /></label>
        <label className="text-xs text-ink-2 sm:col-span-2">
          Objectives, one per line{from("objectives")}
          <textarea className="w-full rounded-md border border-line-strong bg-surface p-2 text-xs" onChange={(e) => set({ objectives: e.target.value.split("\n").filter((line) => line.trim()) })} rows={3} value={inputs.objectives.join("\n")} />
        </label>
        <label className="text-xs text-ink-2">Audience{from("audience")}<input className={field} onChange={(e) => set({ audience: e.target.value })} value={inputs.audience} /></label>
        <label className="text-xs text-ink-2">Markets, comma-separated{from("markets")}<input className={field} onChange={(e) => set({ markets: e.target.value.split(",").map((m) => m.trim()).filter(Boolean) })} value={inputs.markets.join(", ")} /></label>
        <label className="text-xs text-ink-2">Completes per market{from("sample_size")}<input className={field} min={10} onChange={(e) => set({ sample_size: Number(e.target.value) })} type="number" value={inputs.sample_size} /></label>
        <label className="text-xs text-ink-2">Incidence %<input className={field} max={100} min={1} onChange={(e) => set({ incidence: Number(e.target.value) / 100 })} type="number" value={Math.round(inputs.incidence * 100)} /></label>
        <label className="text-xs text-ink-2">Interview length (minutes){from("loi_minutes")}<input className={field} min={1} onChange={(e) => set({ loi_minutes: Number(e.target.value) })} type="number" value={inputs.loi_minutes} /></label>
        <label className="text-xs text-ink-2">Questions (0 = estimate from length){from("questions")}<input className={field} min={0} onChange={(e) => set({ questions: Number(e.target.value) })} type="number" value={inputs.questions} /></label>
        <label className="text-xs text-ink-2">Sample cost per complete{from("cost_per_complete")}<input className={field} min={0} onChange={(e) => set({ cost_per_complete: Number(e.target.value) })} step="0.01" type="number" value={inputs.cost_per_complete} /></label>
        <label className="text-xs text-ink-2">Currency<input className={field} onChange={(e) => set({ currency: e.target.value.toUpperCase().slice(0, 3) })} value={inputs.currency} /></label>
        <label className="text-xs text-ink-2">Start date<input className={field} onChange={(e) => set({ start: e.target.value || null })} type="date" value={inputs.start ?? ""} /></label>
        <label className="text-xs text-ink-2">Contingency %<input className={field} max={50} min={0} onChange={(e) => set({ contingency: Number(e.target.value) / 100 })} type="number" value={Math.round(inputs.contingency * 100)} /></label>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-2 sm:col-span-2">
          {(
            [
              ["questionnaire_design", "Questionnaire design"],
              ["programming", "Programming"],
              ["weighting", "Weighting"],
              ["tab_book", "Tab book"],
              ["report", "Report"],
            ] as const
          ).map(([key, label]) => (
            <label className="flex items-center gap-1" key={key}>
              <input checked={deliver[key]} onChange={(e) => setDeliver({ [key]: e.target.checked })} type="checkbox" />
              {label}
            </label>
          ))}
          <label className="flex items-center gap-1">
            Open ends <input className="h-6 w-14 rounded border border-line-strong px-1" min={0} onChange={(e) => setDeliver({ open_ends: Number(e.target.value) })} type="number" value={deliver.open_ends} />
          </label>
          <label className="flex items-center gap-1">
            Waves <input className="h-6 w-14 rounded border border-line-strong px-1" min={1} onChange={(e) => setDeliver({ tracking_waves: Number(e.target.value) })} type="number" value={deliver.tracking_waves} />
          </label>
        </div>
        <details className="text-xs sm:col-span-2">
          <summary className="cursor-pointer text-ink-2">Rate card (per hour)</summary>
          <div className="mt-2 grid gap-2 sm:grid-cols-3">
            {Object.entries(inputs.rates).map(([role, rate]) => (
              <label className="text-ink-2" key={role}>
                {role}
                <input className={field} min={0} onChange={(e) => set({ rates: { ...inputs.rates, [role]: Number(e.target.value) } })} type="number" value={rate} />
              </label>
            ))}
            <label className="text-ink-2">
              Translation per word
              <input className={field} min={0} onChange={(e) => set({ translation_per_word: Number(e.target.value) })} step="0.01" type="number" value={inputs.translation_per_word} />
            </label>
          </div>
        </details>
      </fieldset>
      <div className="flex flex-wrap items-center gap-2">
        {!accepted && (
          <Button
            disabled={!!busy}
            onClick={() => void act("save", async () => setProposal(await saveProposal(projectId, inputs, proposal?.artifact_id)))}
            size="sm"
            variant="primary"
          >
            {busy === "save" ? "Working out…" : proposal ? "Update proposal" : "Work out proposal"}
          </Button>
        )}
        {proposal && (
          <Button
            disabled={!!busy}
            onClick={() =>
              void act("export", async () => {
                const file = await exportProposal(projectId, proposal.artifact_id);
                window.location.assign(downloadUrl(file.file_id));
              })
            }
            size="sm"
          >
            Word document
          </Button>
        )}
        {proposal && (accepted ? (
          <Badge tone="success">Accepted by {proposal.accepted_by}</Badge>
        ) : (
          <span className="ml-auto flex items-center gap-1.5">
            <input aria-label="Accepted by" className="h-7 w-40 rounded-md border border-line-strong bg-surface px-2 text-xs" onChange={(e) => setAcceptedBy(e.target.value)} placeholder="Accepted by (client name)" value={acceptedBy} />
            <Button
              disabled={!!busy || !acceptedBy.trim()}
              onClick={() =>
                void act("accept", async () => {
                  const done = await acceptProposal(projectId, proposal.artifact_id, acceptedBy);
                  setProposal(done);
                  setMessage(done.summary);
                  await onChanged();
                })
              }
              size="sm"
            >
              Client accepted
            </Button>
          </span>
        ))}
      </div>
      {message && <p className="text-accent" role="status">{message}</p>}
      {error && <p className="text-danger" role="alert">{error}</p>}
      {proposal && (
        <div className="grid gap-3 lg:grid-cols-2">
          <div className="rounded-lg border border-line bg-surface p-3">
            <h3 className="font-semibold text-ink">Price <span className="text-xs font-normal text-muted">v{proposal.version}</span></h3>
            <table className="mt-2 w-full text-xs">
              <tbody>
                {proposal.price.lines.map((line) => (
                  <tr className="border-t border-line" key={line.item}>
                    <td className="py-1 pr-2">{line.item}<div className="text-[11px] text-muted">{line.detail}</div></td>
                    <td className="py-1 text-right tabular-nums">{money(line.amount)}</td>
                  </tr>
                ))}
                <tr className="border-t border-line"><td className="py-1">Contingency ({Math.round(proposal.price.contingency_rate * 100)}%)</td><td className="py-1 text-right tabular-nums">{money(proposal.price.contingency)}</td></tr>
                <tr className="border-t-2 border-line-strong font-semibold"><td className="py-1">Total</td><td className="py-1 text-right tabular-nums">{money(proposal.price.total)}</td></tr>
              </tbody>
            </table>
            <details className="mt-2 text-xs">
              <summary className="cursor-pointer text-ink-2">Hours by task</summary>
              <table className="mt-1 w-full">
                <tbody>
                  {proposal.tasks.map((task) => (
                    <tr className="border-t border-line" key={task.task}>
                      <td className="py-0.5 pr-2">{task.task}<div className="text-[11px] text-muted">{task.role}</div></td>
                      <td className="py-0.5 text-right tabular-nums">{task.hours} h</td>
                      <td className="py-0.5 text-right tabular-nums">{money(task.cost)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          </div>
          <div className="rounded-lg border border-line bg-surface p-3">
            <h3 className="font-semibold text-ink">Timeline <span className="text-xs font-normal text-muted">business days</span></h3>
            <table className="mt-2 w-full text-xs">
              <tbody>
                {proposal.timeline.map((phase) => (
                  <tr className="border-t border-line" key={phase.phase}>
                    <td className="py-1 pr-2">{phase.phase}{phase.owner === "client" && <Badge className="ml-1">Client</Badge>}</td>
                    <td className="py-1 text-right tabular-nums">{phase.days}</td>
                    <td className="whitespace-nowrap py-1 pl-2 text-right tabular-nums text-muted">
                      {phase.start === phase.end ? shortDate(phase.start) : `${shortDate(phase.start)} – ${shortDate(phase.end)}`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="rounded-lg border border-line bg-surface p-3 lg:col-span-2">
            <h3 className="font-semibold text-ink">Assumptions</h3>
            <ul className="mt-1 list-disc space-y-0.5 pl-5 text-xs text-ink-2">
              {proposal.assumptions.map((note) => <li key={note}>{note}</li>)}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}
