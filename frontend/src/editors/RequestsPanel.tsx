import { useCallback, useEffect, useState } from "react";
import { Eye, Send, Trash2 } from "lucide-react";
import {
  addRequest,
  checkRequestLive,
  downloadUrl,
  listRequests,
  removeRequest,
  type ProgrammingRequest,
  type RequestCheck,
  type RequestCheckResult,
  type RequestList,
} from "../api";
import { Badge, Button } from "../ui";
import { describeExpectation, requestStatus } from "./requests";

/** Special cases asked of the programmer: built into the XML and tested against the request. */
export function RequestsPanel({
  projectId,
  version,
  onChanged,
}: {
  projectId: string;
  /** Survey version on screen; the list reloads when it changes. */
  version: number;
  onChanged?: (artifactId: string) => Promise<void> | void;
}) {
  const [list, setList] = useState<RequestList | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [shots, setShots] = useState<Record<string, string[]>>({});

  const load = useCallback(async () => {
    try {
      setList(await listRequests(projectId));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The requests could not be loaded.");
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load, version]);

  async function submit() {
    const words = text.trim();
    if (!words) return;
    setBusy("add");
    setError("");
    setMessage("Writing checks from your request, building it, and testing the build. This can take a few minutes.");
    try {
      const next = await addRequest(projectId, { text: words });
      setList(next);
      setText("");
      setMessage(next.summary ?? "");
      if (next.artifact_id) await onChanged?.(next.artifact_id);
    } catch (reason) {
      setMessage("");
      setError(reason instanceof Error ? reason.message : "The request could not be built.");
    } finally {
      setBusy("");
    }
  }

  async function remove(request: ProgrammingRequest) {
    if (!window.confirm("Take this request and its custom code out of the survey? The XML is rebuilt; nothing is uploaded.")) return;
    setBusy(request.id);
    setError("");
    try {
      const next = await removeRequest(projectId, request.id);
      setList(next);
      setMessage(next.summary ?? "");
      if (next.artifact_id) await onChanged?.(next.artifact_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The request could not be removed.");
    } finally {
      setBusy("");
    }
  }

  async function live(request: ProgrammingRequest) {
    setBusy(request.id);
    setError("");
    setMessage("Opening the uploaded test survey in a browser and reading the styles.");
    try {
      const outcome = await checkRequestLive(projectId, request.id);
      setShots((current) => ({ ...current, [request.id]: outcome.screenshots }));
      setMessage("");
      await load();
    } catch (reason) {
      setMessage("");
      setError(reason instanceof Error ? reason.message : "The live check did not run.");
    } finally {
      setBusy("");
    }
  }

  if (!list) {
    return error ? <p className="text-sm text-danger" role="alert">{error}</p> : <p className="text-sm text-muted">Loading requests…</p>;
  }

  return (
    <section aria-label="Programming requests" className="space-y-3 text-sm">
      <p className="text-ink-2">
        Ask the programmer for a special case: a check, an order rule, piped text, a screen-out, or how the survey
        looks. It writes checks from your words first, builds the request into the XML, and tests the build against
        them. Each request rebuilds the XML. Nothing is uploaded.
      </p>
      <div className="space-y-2 rounded-lg border border-line bg-surface p-3">
        <label className="block text-xs font-medium text-ink-2" htmlFor="programming-request">
          Your request
        </label>
        <textarea
          className="min-h-20 w-full rounded-md border border-line-strong bg-surface px-2 py-1.5 text-sm"
          disabled={busy !== ""}
          id="programming-request"
          maxLength={4000}
          onChange={(event) => setText(event.target.value)}
          placeholder="At Q12, show “Please pick up to 3 brands” if they choose more than 3, unless Other is one of them."
          value={text}
        />
        <div className="flex justify-end">
          <Button disabled={busy !== "" || !text.trim()} onClick={() => void submit()} size="sm" variant="primary">
            <Send aria-hidden className="h-3.5 w-3.5" />
            {busy === "add" ? "Building…" : "Build and test"}
          </Button>
        </div>
      </div>
      {message && <p aria-live="polite" className="text-accent">{message}</p>}
      {error && <p className="text-danger" role="alert">{error}</p>}
      {list.requests.length === 0 ? (
        <p className="rounded-md border border-line bg-surface px-3 py-6 text-center text-muted">
          No requests yet. You can also ask in chat, or build a to-do as a request from the To-dos tab.
        </p>
      ) : (
        <ul className="space-y-2">
          {list.requests.map((request) => (
            <RequestCard
              busy={busy !== ""}
              key={request.id}
              onLive={() => void live(request)}
              onRemove={() => void remove(request)}
              request={request}
              screenshots={shots[request.id] ?? []}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

function RequestCard({
  request,
  busy,
  onRemove,
  onLive,
  screenshots,
}: {
  request: ProgrammingRequest;
  busy: boolean;
  onRemove: () => void;
  onLive: () => void;
  screenshots: string[];
}) {
  const status = requestStatus(request);
  return (
    <li className="rounded-lg border border-line bg-surface">
      <div className="flex flex-wrap items-start gap-2 border-b border-line px-3 py-2">
        <div className="min-w-0 flex-1">
          <p className="text-ink">{request.text}</p>
          <p className="mt-0.5 text-[11px] text-muted">
            {request.questions.length ? `About ${request.questions.join(", ")} · ` : ""}
            {request.source === "chat"
              ? "Asked in chat"
              : request.source === "todo"
                ? "From a to-do"
                : request.source === "clarification"
                  ? "From the clarification log"
                  : "Asked here"}
            {request.look ? " · Look and feel" : ""}
          </p>
        </div>
        <Badge tone={status.tone}>{status.label}</Badge>
        {request.review && <Badge tone="warn">Uses JavaScript: review before launch</Badge>}
        {(request.style_checks.length > 0 || request.checks.length > 0) && (
          <Button disabled={busy} onClick={onLive} size="sm" variant="ghost">
            <Eye aria-hidden className="h-3.5 w-3.5" />
            Check live
          </Button>
        )}
        <Button aria-label="Remove request" disabled={busy} onClick={onRemove} size="sm" variant="ghost">
          <Trash2 aria-hidden className="h-3.5 w-3.5" />
        </Button>
      </div>
      <div className="space-y-2 px-3 py-2">
        {request.summary && <p className="text-xs text-ink-2">{request.summary}</p>}
        {request.needs.length > 0 && (
          <div className="rounded-md border border-warn-line bg-warn-soft px-2 py-1.5 text-xs text-warn">
            <p className="font-medium">Needs from you:</p>
            <ul className="list-disc pl-4">
              {request.needs.map((need) => (
                <li key={need}>{need}</li>
              ))}
            </ul>
          </div>
        )}
        {request.checks.length > 0 && (
          <Checks
            checks={request.checks}
            live={request.live_checks ?? []}
            results={request.results}
            title="Checks (scripted respondents)"
          />
        )}
        {request.style_checks.length > 0 && (
          <div>
            <p className="text-xs font-medium text-ink-2">Look-and-feel checks (live survey)</p>
            <ul className="mt-1 space-y-1">
              {request.style_checks.map((check) => {
                const result = request.live_results.find((item) => item.name === check.name);
                return (
                  <li className="flex gap-2 text-xs" key={check.name}>
                    <ResultMark result={result} />
                    <span className="text-ink">
                      {check.name}
                      <span className="text-muted">
                        {" "}
                        · {check.device}, {check.selector} {check.property !== "exists" ? `${check.property} ${check.expected}` : "is shown"}
                      </span>
                      {result?.detail && <span className="block text-muted">{result.detail}</span>}
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>
        )}
        {screenshots.length > 0 && (
          <p className="flex flex-wrap gap-2 text-xs">
            {screenshots.map((id, index) => (
              <a className="text-accent underline" href={downloadUrl(id)} key={id} rel="noreferrer" target="_blank">
                Screenshot {index + 1}
              </a>
            ))}
          </p>
        )}
        {request.custom.length > 0 && (
          <details className="text-xs">
            <summary className="cursor-pointer text-ink-2">Custom code ({request.custom.length})</summary>
            <ul className="mt-1 space-y-2">
              {request.custom.map((item, index) => (
                <li key={`${item.kind}-${item.target}-${index}`}>
                  <p className="text-muted">
                    {item.kind} on {item.target}
                    {item.note ? ` · ${item.note}` : ""}
                  </p>
                  <pre className="mt-0.5 overflow-x-auto rounded border border-line bg-sunken p-2 font-mono text-[11px] text-ink">
                    {item.kind === "attrs"
                      ? item.attrs.map((attr) => `${attr.name}="${attr.value}"`).join("\n")
                      : item.kind === "pipe"
                        ? `${item.replace} → \${${item.code}}`
                        : item.code}
                  </pre>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </li>
  );
}

function Checks({
  checks,
  live,
  results,
  title,
}: {
  checks: RequestCheck[];
  live: RequestCheckResult[];
  results: RequestCheckResult[];
  title: string;
}) {
  return (
    <div>
      <p className="text-xs font-medium text-ink-2">{title}</p>
      <ul className="mt-1 space-y-1">
        {checks.map((check) => {
          const result = results.find((item) => item.name === check.name);
          const onLive = live.find((item) => item.name === check.name);
          return (
            <li className="flex gap-2 text-xs" key={check.name}>
              <ResultMark result={result} />
              <span className="min-w-0 text-ink">
                {check.name}
                <span className="block text-muted">{check.expect.map(describeExpectation).join("; ")}</span>
                {result?.detail && result.status !== "passed" && <span className="block text-danger">{result.detail}</span>}
                {onLive && (
                  <span className={`block ${onLive.status === "failed" ? "text-danger" : "text-muted"}`}>
                    Live survey: {onLive.status === "passed" ? "passed" : onLive.status === "failed" ? "failed" : "not run"}
                    {onLive.detail ? ` · ${onLive.detail}` : ""}
                  </span>
                )}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ResultMark({ result }: { result?: RequestCheckResult }) {
  if (!result) return <span className="w-14 shrink-0 text-muted">Not run</span>;
  if (result.status === "passed") return <span className="w-14 shrink-0 font-medium text-success">Passed</span>;
  if (result.status === "failed") return <span className="w-14 shrink-0 font-medium text-danger">Failed</span>;
  return <span className="w-14 shrink-0 font-medium text-warn">Live only</span>;
}
