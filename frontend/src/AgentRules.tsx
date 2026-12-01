/** Rules learned for every agent (beyond survey programming), with scope and attribution. */

import { Search } from "lucide-react";
import { useEffect, useState } from "react";
import {
  datasetUrl,
  getCorrectionCost,
  getDatasetReadiness,
  listBanditArms,
  listLearnedRules,
  setLearnedRuleStatus,
  type BanditArmRow,
  type CostGroup,
  type DatasetRow,
  type LearnedRule,
} from "./api";
import { artifactTypeLabel } from "./labels";
import {
  SCOPE_LABEL,
  STATUS_LABEL,
  attributionText,
  formatCost,
  ruleStages,
  visibleRules,
  type RuleFilter,
} from "./learningRules";
import { Badge, Button } from "./ui";

const STATUS_TONE = { active: "success", disabled: "neutral", retired: "warn" } as const;

export function AgentRulesView() {
  const [rules, setRules] = useState<LearnedRule[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<RuleFilter>("active");
  const [stage, setStage] = useState("all");
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState("");

  useEffect(() => {
    listLearnedRules()
      .then(setRules)
      .catch((reason: Error) => setError(reason.message))
      .finally(() => setLoading(false));
  }, []);

  async function toggle(rule: LearnedRule) {
    const next = rule.status === "active" ? "disabled" : "active";
    setBusy(rule.id);
    setError("");
    try {
      await setLearnedRuleStatus(rule.id, next);
      setRules((current) =>
        current.map((item) => (item.id === rule.id ? { ...item, status: next, retired_reason: next === "active" ? "" : item.retired_reason } : item)),
      );
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy("");
    }
  }

  const shown = visibleRules(rules, filter, stage, search);
  const inUse = rules.filter((rule) => rule.status === "active").length;

  return (
    <>
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-line px-5 py-3">
        <div className="flex gap-1" role="group" aria-label="Show agent rules">
          {(["active", "retired", "disabled", "all"] as RuleFilter[]).map((value) => (
            <Button
              aria-pressed={filter === value}
              key={value}
              onClick={() => setFilter(value)}
              size="sm"
              variant={filter === value ? "primary" : "secondary"}
            >
              {value === "all" ? "All" : STATUS_LABEL[value]}
            </Button>
          ))}
        </div>
        <label className="flex items-center gap-1.5 text-sm text-ink-2">
          Agent
          <select
            aria-label="Kind of work"
            className="rounded-md border border-line-strong bg-surface px-2 py-1 text-sm text-ink"
            onChange={(event) => setStage(event.target.value)}
            value={stage}
          >
            <option value="all">All</option>
            {ruleStages(rules).map((item) => (
              <option key={item.value} value={item.value}>{item.label}</option>
            ))}
          </select>
        </label>
        <label className="ml-auto flex min-w-0 items-center gap-1.5 rounded-md border border-line-strong bg-surface px-2 py-1 text-sm">
          <Search aria-hidden className="h-3.5 w-3.5 text-muted" />
          <input
            aria-label="Search agent rules"
            className="w-48 min-w-0 bg-transparent outline-none"
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search rules"
            value={search}
          />
        </label>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto bg-canvas px-5 py-4">
        {error && <p className="mb-3 rounded-md bg-danger-soft px-3 py-2 text-sm text-danger" role="alert">{error}</p>}
        {loading && <p className="text-sm text-muted">Loading rules…</p>}
        {!loading && (
          <p className="mb-3 text-sm text-ink-2">
            {inUse} rule{inUse === 1 ? "" : "s"} in use. A rule starts in the project it came from, spreads to the same kind
            of study once two projects back it, and to every project once three do. Rules that make drafts worse are retired.
          </p>
        )}
        {!loading && rules.length === 0 && (
          <p className="rounded-md border border-line bg-surface px-3 py-3 text-sm text-ink-2">
            No rules yet. They appear after someone edits a draft an agent wrote, asks for an analysis to be redone, or rates
            an output as not helpful with a reason. Rules are written at the start of the next chat task.
          </p>
        )}
        {!loading && rules.length > 0 && shown.length === 0 && <p className="text-sm text-muted">No rules match.</p>}
        <ul className="space-y-3">
          {shown.map((rule) => (
            <li className="rounded-lg border border-line bg-surface p-4 shadow-xs" key={rule.id}>
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={STATUS_TONE[rule.status]}>{STATUS_LABEL[rule.status]}</Badge>
                <Badge tone="neutral">{artifactTypeLabel(rule.stage)}</Badge>
                <Badge tone="accent">{SCOPE_LABEL[rule.scope]}</Badge>
                <span className="text-xs text-muted">
                  Confirmed {rule.support}× in {rule.projects} project{rule.projects === 1 ? "" : "s"}
                  {rule.specific ? " · specific to one study" : ""}
                </span>
                <Button className="ml-auto" disabled={busy === rule.id} onClick={() => toggle(rule)} size="sm" variant="secondary">
                  {rule.status === "active" ? "Switch off" : "Switch on"}
                </Button>
              </div>
              <p className="mt-2 text-sm text-ink">{rule.rule}</p>
              {rule.applies_when && (
                <p className="mt-1 text-xs text-ink-2">
                  <span className="font-medium">Applies when:</span> {rule.applies_when}
                </p>
              )}
              {rule.example && (
                <p className="mt-1 text-xs text-ink-2">
                  <span className="font-medium">Learned from:</span> “{rule.example}”
                </p>
              )}
              <p className="mt-1 text-xs text-muted">{attributionText(rule.attribution)}</p>
              {rule.retired_reason && <p className="mt-1 text-xs text-warn">{rule.retired_reason}</p>}
            </li>
          ))}
        </ul>
      </div>
    </>
  );
}

/** Correction cost per kind of agent output: how much people changed before keeping it. */
export function CorrectionCostTable() {
  const [groups, setGroups] = useState<CostGroup[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    getCorrectionCost()
      .then((result) => setGroups(result.groups))
      .catch((reason: Error) => setError(reason.message));
  }, []);

  if (error) return <p className="text-sm text-danger">{error}</p>;
  if (groups === null) return <p className="text-sm text-muted">Loading correction cost…</p>;
  const rows = groups.filter((group) => group.episodes > 0);
  return (
    <>
      <p className="text-ink-2">
        Correction cost is how much of an agent&apos;s draft people changed or asked to redo before keeping it. Lower is
        better. Only drafts someone edited, rated, re-ran, or downloaded count as reviewed.
      </p>
      <table className="mt-3 w-full border-collapse">
        <thead>
          <tr className="text-left text-xs text-muted">
            <th className="py-1 pr-3 font-medium">Agent output</th>
            <th className="py-1 pr-3 text-right font-medium">Drafts</th>
            <th className="py-1 pr-3 text-right font-medium">Reviewed</th>
            <th className="py-1 pr-3 text-right font-medium">Kept as is</th>
            <th className="py-1 text-right font-medium">Cost</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((group) => (
            <tr className="border-t border-line" key={group.artifact_type}>
              <td className="py-1.5 pr-3 text-ink">{artifactTypeLabel(group.artifact_type)}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums text-ink-2">{group.episodes}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums text-ink-2">{group.observed}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums text-ink-2">{group.accepted_as_is}</td>
              <td className="py-1.5 text-right tabular-nums text-ink">{formatCost(group.mean_cost)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

/** Which model each agent role is learning to prefer, when candidate models are listed. */
export function ModelChoicesTable() {
  const [arms, setArms] = useState<BanditArmRow[] | null>(null);

  useEffect(() => {
    listBanditArms()
      .then(setArms)
      .catch(() => setArms([]));
  }, []);

  if (!arms || arms.length === 0) {
    return (
      <p className="text-ink-2">
        No model choices are being learned. List candidate models for an agent role in MODEL_CANDIDATES (for example
        analysis=gpt-6.1-sol|claude-opus-5-5) and the system will try them and favour the one people correct least.
      </p>
    );
  }
  return (
    <table className="w-full border-collapse">
      <thead>
        <tr className="text-left text-xs text-muted">
          <th className="py-1 pr-3 font-medium">Choice</th>
          <th className="py-1 pr-3 font-medium">Option</th>
          <th className="py-1 pr-3 text-right font-medium">Drafts</th>
          <th className="py-1 pr-3 text-right font-medium">Reviewed</th>
          <th className="py-1 text-right font-medium">Cost</th>
        </tr>
      </thead>
      <tbody>
        {arms.map((arm) => (
          <tr className="border-t border-line" key={`${arm.decision}-${arm.arm}`}>
            <td className="py-1.5 pr-3 text-ink">{arm.decision.replace("model:", "Model for ")}</td>
            <td className="py-1.5 pr-3 font-mono text-xs text-ink-2">{arm.arm}</td>
            <td className="py-1.5 pr-3 text-right tabular-nums text-ink-2">{arm.pulls}</td>
            <td className="py-1.5 pr-3 text-right tabular-nums text-ink-2">{arm.observed}</td>
            <td className="py-1.5 text-right tabular-nums text-ink">{formatCost(arm.mean_cost)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Fine-tuning examples per agent, with downloads. Files stay on this machine until someone uploads them. */
export function TrainingDataTable() {
  const [data, setData] = useState<{ storing_prompts: boolean; agents: DatasetRow[] } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    getDatasetReadiness()
      .then(setData)
      .catch((reason: Error) => setError(reason.message));
  }, []);

  if (error) return <p className="text-sm text-danger">{error}</p>;
  if (data === null) return <p className="text-sm text-muted">Loading training data…</p>;
  return (
    <>
      <p className="text-ink-2">
        {data.storing_prompts
          ? "Prompts of brief-level agents are kept, with emails and phone numbers masked, so corrected drafts become fine-tuning examples."
          : "Prompts are not being kept, so no new examples are collected. Set LEARNING_STORE_PROMPTS=true to collect them (only agents that see briefs, questionnaires, and aggregate results, never respondent answers)."}{" "}
        About {data.agents[0]?.recommended ?? 50} examples are needed before fine-tuning is worth trying.
      </p>
      <table className="mt-3 w-full border-collapse">
        <thead>
          <tr className="text-left text-xs text-muted">
            <th className="py-1 pr-3 font-medium">Agent</th>
            <th className="py-1 pr-3 text-right font-medium">Examples</th>
            <th className="py-1 pr-3 text-right font-medium">Preference pairs</th>
            <th className="py-1 text-right font-medium">Download</th>
          </tr>
        </thead>
        <tbody>
          {data.agents.map((row) => (
            <tr className="border-t border-line" key={row.stage}>
              <td className="py-1.5 pr-3 text-ink">{artifactTypeLabel(row.stage)}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums text-ink-2">{row.sft}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums text-ink-2">{row.dpo}</td>
              <td className="py-1.5 text-right text-xs">
                {row.sft > 0 && (
                  <a className="text-accent underline" download href={datasetUrl(row.stage, "sft")}>SFT</a>
                )}
                {row.dpo > 0 && (
                  <a className="ml-2 text-accent underline" download href={datasetUrl(row.stage, "dpo")}>DPO</a>
                )}
                {row.sft === 0 && row.dpo === 0 && <span className="text-muted">–</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
