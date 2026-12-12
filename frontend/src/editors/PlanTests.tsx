import { useState } from "react";
import { runLivePlanTests, runPlanTests, type PlanTestReport } from "../studyApi";

/** Assigned values no random respondent got, in words ("hCAT: Juice"). */
export function neverReached(report: PlanTestReport): string[] {
  return Object.entries(report.coverage?.never ?? {}).map(([variable, values]) => `${variable}: ${values.join(", ")}`);
}

/** Checks generated from the plan, quotas and lookups, run offline or on the test survey. */
export function PlanTests({ projectId }: { projectId: string }) {
  const [report, setReport] = useState<PlanTestReport | null>(null);
  const [live, setLive] = useState<PlanTestReport | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  async function run(kind: "offline" | "live") {
    setBusy(kind);
    setError("");
    try {
      if (kind === "offline") setReport(await runPlanTests(projectId));
      else setLive(await runLivePlanTests(projectId));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The tests could not run.");
    } finally {
      setBusy("");
    }
  }

  const button =
    "rounded border border-line-strong px-2 py-1 text-xs font-medium text-ink hover:bg-surface-2 disabled:opacity-50";
  const never = report ? neverReached(report) : [];
  return (
    <section aria-label="Generated tests" className="space-y-2 rounded-lg border border-line bg-surface p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-medium text-ink">Generated tests</h3>
        <span className="text-xs text-muted">
          Respondents written from the plan, the quota file and the lookups, plus a run of random respondents.
        </span>
        <span className="ml-auto flex gap-1">
          <button className={button} disabled={Boolean(busy)} onClick={() => void run("offline")} type="button">
            {busy === "offline" ? "Testing…" : "Run offline"}
          </button>
          <button className={button} disabled={Boolean(busy)} onClick={() => void run("live")} type="button">
            {busy === "live" ? "Taking the test survey…" : "Run on the test survey"}
          </button>
        </span>
      </div>
      {error && <p className="text-xs text-danger" role="alert">{error}</p>}
      {[report, live].map(
        (item, index) =>
          item && (
            <div className="space-y-1 text-xs" key={index}>
              <p className="text-ink-2" role="status">
                {item.summary}
              </p>
              <ul className="space-y-0.5">
                {item.checks.map((check) => (
                  <li key={check.name}>
                    <span className={check.status === "passed" ? "text-success" : check.status === "failed" ? "text-danger" : "text-warn"}>
                      {check.status === "passed" ? "Passed" : check.status === "failed" ? "Failed" : "Not simulated"}
                    </span>{" "}
                    {check.name}
                    {check.detail && <span className="text-muted"> ({check.detail})</span>}
                  </li>
                ))}
              </ul>
            </div>
          ),
      )}
      {never.length > 0 && (
        <div className="text-xs">
          <p className="font-medium text-warn">Values no respondent got</p>
          <ul className="list-disc pl-5">
            {never.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      )}
      {report?.coverage?.failures.length ? (
        <div className="text-xs">
          <p className="font-medium text-danger">Code the survey would stop on</p>
          <ul className="list-disc pl-5">
            {report.coverage.failures.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {(report || live) && <p className="text-xs text-muted">{(report || live)?.reminder}</p>}
    </section>
  );
}
