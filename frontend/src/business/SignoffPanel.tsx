import { useEffect, useState } from "react";
import { commentSignoff, decideSignoff, getSignoff, requestSignoff, type SignoffStage } from "../businessApi";
import { Badge, Button, cn } from "../ui";

const STATE: Record<SignoffStage["state"], { label: string; tone: "success" | "warn" | "danger" | "neutral" | "accent" }> = {
  not_ready: { label: "Not built yet", tone: "neutral" },
  not_requested: { label: "Not requested", tone: "neutral" },
  pending: { label: "Waiting for the client", tone: "accent" },
  request_outdated: { label: "Changed while waiting", tone: "warn" },
  approved: { label: "Signed off", tone: "success" },
  approved_outdated: { label: "Signed off on an older version", tone: "warn" },
  changes_requested: { label: "Changes requested", tone: "danger" },
};

const input = "h-7 rounded-md border border-line-strong bg-surface px-2 text-xs";

/** Client sign-off for the questionnaire, test link, tab spec and report, tied to versions. */
export function SignoffPanel({ projectId }: { projectId: string }) {
  const [stages, setStages] = useState<SignoffStage[] | null>(null);
  const [open, setOpen] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    setOpen("");
    getSignoff(projectId)
      .then((body) => live && setStages(body.stages))
      .catch((reason: Error) => live && setError(reason.message));
    return () => {
      live = false;
    };
  }, [projectId]);

  if (!stages) return error ? <p className="text-sm text-danger" role="alert">{error}</p> : <p className="text-sm text-muted">Loading…</p>;
  return (
    <section aria-label="Sign-off" className="space-y-3 text-sm">
      <p className="text-ink-2">
        Ask the client to sign off each stage on a specific version. Comments are kept with the version they were made on,
        and saving a newer version after sign-off shows that it needs signing off again.
      </p>
      <ol className="space-y-2">
        {stages.map((stage, index) => (
          <StageRow
            index={index + 1}
            key={stage.stage}
            onChange={setStages}
            open={open === stage.stage}
            projectId={projectId}
            setOpen={(value) => setOpen(value ? stage.stage : "")}
            stage={stage}
          />
        ))}
      </ol>
    </section>
  );
}

function StageRow({
  stage,
  index,
  projectId,
  open,
  setOpen,
  onChange,
}: {
  stage: SignoffStage;
  index: number;
  projectId: string;
  open: boolean;
  setOpen: (open: boolean) => void;
  onChange: (stages: SignoffStage[]) => void;
}) {
  const [reviewer, setReviewer] = useState(stage.reviewer);
  const [due, setDue] = useState(stage.due);
  const [note, setNote] = useState("");
  const [author, setAuthor] = useState("");
  const [text, setText] = useState("");
  const [anchor, setAnchor] = useState("");
  const [decidedBy, setDecidedBy] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const state = STATE[stage.state];
  const waiting = stage.state === "pending";

  async function act(work: () => Promise<{ stages: SignoffStage[] }>) {
    setBusy(true);
    setError("");
    try {
      onChange((await work()).stages);
      setNote("");
      setText("");
      setAnchor("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="rounded-lg border border-line bg-surface">
      <button aria-expanded={open} className="flex w-full flex-wrap items-center gap-2 px-3 py-2 text-left" disabled={stage.state === "not_ready"} onClick={() => setOpen(!open)} type="button">
        <span className="text-xs text-muted">{index}</span>
        <span className="font-medium text-ink">{stage.label}</span>
        <Badge tone={state.tone}>{state.label}</Badge>
        <span className="text-xs text-muted">
          {stage.current_version ? `current v${stage.current_version}` : ""}
          {stage.requested_version ? ` · requested on v${stage.requested_version}` : ""}
          {stage.decision ? ` · ${stage.decision.outcome === "approved" ? "approved" : "changes asked"} by ${stage.decision.by} on v${stage.decision.version}` : ""}
          {stage.due && !stage.decision ? ` · due ${stage.due}` : ""}
        </span>
        {stage.comments.length > 0 && <span className="ml-auto text-xs text-muted">{stage.comments.length} comment(s)</span>}
      </button>
      {open && (
        <div className="space-y-3 border-t border-line px-3 py-3">
          {stage.test_link && (
            <p className="text-xs">
              Test link:{" "}
              <a className="underline" href={stage.test_link} rel="noreferrer" target="_blank">
                {stage.test_link}
              </a>
            </p>
          )}
          {error && <p className="text-xs text-danger" role="alert">{error}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <input aria-label="Reviewer" className={cn(input, "w-36")} onChange={(e) => setReviewer(e.target.value)} placeholder="Reviewer" value={reviewer} />
            <input aria-label="Due date" className={cn(input, "w-36")} onChange={(e) => setDue(e.target.value)} type="date" value={due} />
            <input aria-label="Message to the reviewer" className={cn(input, "min-w-0 flex-1")} onChange={(e) => setNote(e.target.value)} placeholder="Message to the reviewer (optional)" value={note} />
            <Button disabled={busy} onClick={() => void act(() => requestSignoff(projectId, stage.stage, { reviewer, due, note }))} size="sm" variant={waiting ? "secondary" : "primary"}>
              {stage.requested_version ? `Ask again on v${stage.current_version}` : `Ask for sign-off on v${stage.current_version}`}
            </Button>
          </div>
          {waiting && (
            <div className="flex flex-wrap items-center gap-2 rounded-md bg-sunken p-2">
              <span className="text-xs text-ink-2">Record the client's decision on v{stage.requested_version}:</span>
              <input aria-label="Decided by" className={cn(input, "w-40")} onChange={(e) => setDecidedBy(e.target.value)} placeholder="Client name" value={decidedBy} />
              <Button disabled={busy || !decidedBy.trim()} onClick={() => void act(() => decideSignoff(projectId, stage.stage, { outcome: "approved", decided_by: decidedBy, note: "" }))} size="sm" variant="primary">
                Approved
              </Button>
              <Button disabled={busy || !decidedBy.trim()} onClick={() => void act(() => decideSignoff(projectId, stage.stage, { outcome: "changes_requested", decided_by: decidedBy, note: "" }))} size="sm">
                Changes requested
              </Button>
            </div>
          )}
          <div>
            <p className="text-xs font-medium text-ink">Comments</p>
            <ul className="mt-1 space-y-1">
              {stage.comments.map((comment) => (
                <li className="rounded-md border border-line px-2 py-1 text-xs" key={comment.id}>
                  <span className="font-medium">{comment.author}</span>
                  <span className="text-muted"> · v{comment.version}{comment.anchor ? ` · ${comment.anchor}` : ""} · {comment.at.slice(0, 16).replace("T", " ")}</span>
                  <p className="text-ink">{comment.text}</p>
                </li>
              ))}
              {stage.comments.length === 0 && <li className="text-xs text-muted">No comments yet.</li>}
            </ul>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <input aria-label="Comment author" className={cn(input, "w-32")} onChange={(e) => setAuthor(e.target.value)} placeholder="Who" value={author} />
              <input aria-label="About" className={cn(input, "w-28")} onChange={(e) => setAnchor(e.target.value)} placeholder="Q5, slide 3…" value={anchor} />
              <input aria-label="Comment" className={cn(input, "min-w-0 flex-1")} onChange={(e) => setText(e.target.value)} placeholder={`Comment on v${stage.current_version}`} value={text} />
              <Button disabled={busy || !text.trim()} onClick={() => void act(() => commentSignoff(projectId, stage.stage, { author, text, anchor }))} size="sm">
                Add comment
              </Button>
            </div>
          </div>
          {stage.history.length > 0 && (
            <details className="text-xs">
              <summary className="cursor-pointer text-ink-2">Earlier rounds</summary>
              <ul className="mt-1 space-y-0.5 text-muted">
                {stage.history.map((round, i) => (
                  <li key={i}>
                    v{round.requested_version}: {round.decision.outcome === "approved" ? "approved" : "changes requested"} by {round.decision.by}, {round.decision.at.slice(0, 10)}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      )}
    </li>
  );
}
