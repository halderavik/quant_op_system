/** Display helpers for learned rules and correction cost, covered by a unit test. */

import type { LearnedRule, RuleAttribution } from "./api";
import { artifactTypeLabel } from "./labels";

export type RuleFilter = "active" | "disabled" | "retired" | "all";

const MIN_OBSERVED = 5;

export const SCOPE_LABEL: Record<LearnedRule["scope"], string> = {
  project: "This project only",
  study_type: "Same kind of study",
  house: "Every project",
};

export const STATUS_LABEL: Record<LearnedRule["status"], string> = {
  active: "In use",
  disabled: "Switched off",
  retired: "Retired",
};

/** Plain-language verdict on whether a rule has helped. */
export function attributionText(stats: RuleAttribution | null | undefined): string {
  if (!stats || stats.observed_with === 0) return "Not measured yet: no reviewed draft has used it.";
  const drafts = `${stats.observed_with} reviewed draft${stats.observed_with === 1 ? "" : "s"}`;
  if (stats.observed_with < MIN_OBSERVED || stats.observed_without < MIN_OBSERVED || stats.delta === null) {
    return `Used on ${drafts} so far; too few to judge.`;
  }
  const withIt = percent(stats.cost_with);
  const without = percent(stats.cost_without);
  if (stats.delta <= -0.05) return `Saves corrections: ${withIt} changed with it, ${without} without (${drafts}).`;
  if (stats.delta >= 0.05) {
    const sure = typeof stats.prob_worse === "number" ? ` ${percent(stats.prob_worse)} sure it really hurts.` : "";
    return `More corrections with it: ${withIt} changed, ${without} without (${drafts}).${sure}`;
  }
  return `No clear effect yet: ${withIt} changed with it, ${without} without (${drafts}).`;
}

function percent(value: number | null): string {
  return value === null ? "n/a" : `${Math.round(value * 100)}%`;
}

/** Rules that match the status filter, the kind of work, and every word of the search. */
export function visibleRules(rules: LearnedRule[], filter: RuleFilter, stage: string, search: string): LearnedRule[] {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  return rules.filter((rule) => {
    if (filter !== "all" && rule.status !== filter) return false;
    if (stage !== "all" && rule.stage !== stage) return false;
    const haystack = `${rule.rule} ${rule.applies_when} ${rule.example} ${artifactTypeLabel(rule.stage)}`.toLowerCase();
    return words.every((word) => haystack.includes(word));
  });
}

/** The kinds of work that have rules, labelled, for the filter. */
export function ruleStages(rules: LearnedRule[]): { value: string; label: string }[] {
  return [...new Set(rules.map((rule) => rule.stage))]
    .sort()
    .map((value) => ({ value, label: artifactTypeLabel(value) }));
}

/** "12%" for a correction cost, or a dash when nothing was reviewed. */
export function formatCost(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : `${Math.round(value * 100)}%`;
}
