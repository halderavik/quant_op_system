import { useEffect, useState } from "react";
import {
  choiceExampleUrl,
  downloadUrl,
  generateChoiceDesign,
  listChoiceDesigns,
  uploadChoiceDesign,
  type ChoiceExercise,
  type ChoiceExercises,
  type DesignSizes,
} from "../api";
import { Badge } from "../ui";

/** A short line on how balanced a design is. */
export function balanceLine(exercise: ChoiceExercise): string {
  const design = exercise.design;
  if (!design) return "";
  const { stats } = design;
  if (exercise.kind === "maxdiff") {
    const pairs = stats.pairs_min === null ? "" : `; pairs shown together ${range(stats.pairs_min, stats.pairs_max ?? 0)} times`;
    return `Each item shown ${range(stats.shown_min, stats.shown_max)} times${pairs}.`;
  }
  return `Levels of the least even attribute shown ${range(stats.shown_min, stats.shown_max)} times; ${stats.duplicate_concepts} tasks with identical concepts.`;
}

function range(low: number, high: number): string {
  return low === high ? String(low) : `${low}–${high}`;
}

/** Read a size box: blank keeps the default; otherwise a whole number in range. */
export function readSize(text: string, low: number, high: number): number | undefined | null {
  const value = text.trim();
  if (!value) return undefined;
  const number = Number(value);
  return Number.isInteger(number) && number >= low && number <= high ? number : null;
}

/** MaxDiff and conjoint exercises: generate or upload each design, and download examples. */
export function ChoiceDesigns({
  projectId,
  onChanged,
}: {
  projectId: string;
  onChanged?: (artifactId: string) => Promise<void> | void;
}) {
  const [data, setData] = useState<ChoiceExercises | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    listChoiceDesigns(projectId)
      .then((loaded) => live && setData(loaded))
      .catch((reason) => live && setError(reason instanceof Error ? reason.message : "The designs did not load."));
    return () => {
      live = false;
    };
  }, [projectId]);

  async function changed(result: ChoiceExercises) {
    setData(result);
    if (result.artifact_id && onChanged) await onChanged(result.artifact_id);
  }

  return (
    <div className="space-y-4 text-sm">
      <p className="text-ink-2">
        MaxDiff and conjoint (CBC) questions are asked from an experimental design. Generate one here, or upload your
        own as an .xlsx file in the layout of the examples:{" "}
        <a className="underline" href={choiceExampleUrl("maxdiff")}>
          MaxDiff example
        </a>
        ,{" "}
        <a className="underline" href={choiceExampleUrl("conjoint")}>
          CBC example
        </a>
        .
      </p>
      {error && <p className="text-danger" role="alert">{error}</p>}
      {!data && !error && <p className="text-muted">Loading designs…</p>}
      {data && data.exercises.length === 0 && (
        <p className="text-muted">This questionnaire has no MaxDiff or conjoint questions.</p>
      )}
      {data?.summary && <p role="status">{data.summary}</p>}
      {data?.exercises.map((exercise) => (
        <Exercise
          exercise={exercise}
          // Reason: a new or uploaded design starts the size boxes again from its sizes.
          key={`${exercise.question_id}:${exercise.design ? `${exercise.design.source}-${exercise.design.filename}-${exercise.design.versions}-${exercise.design.tasks}-${exercise.design.per_task}` : "none"}`}
          onChanged={changed}
          projectId={projectId}
        />
      ))}
    </div>
  );
}

function Exercise({
  exercise,
  projectId,
  onChanged,
}: {
  exercise: ChoiceExercise;
  projectId: string;
  onChanged: (result: ChoiceExercises) => Promise<void>;
}) {
  // Reason: the boxes start from the design in use, so "Generate again" keeps its sizes.
  const current = exercise.design ?? exercise.setup;
  const [sizes, setSizes] = useState({
    per_task: String(current.per_task),
    tasks: String(current.tasks),
    versions: String(current.versions),
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const maxdiff = exercise.kind === "maxdiff";
  const perTaskMax = maxdiff ? Math.max(2, Math.min(10, exercise.items.length - 1)) : 6;

  async function run(action: () => Promise<ChoiceExercises>) {
    setBusy(true);
    setError("");
    try {
      await onChanged(await action());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  function generate() {
    const wanted: DesignSizes = {};
    const checks: [keyof DesignSizes, number, number, string][] = [
      ["per_task", 2, perTaskMax, maxdiff ? "Items per task" : "Concepts per task"],
      ["tasks", 1, 40, "Tasks"],
      ["versions", 1, 1000, "Versions"],
    ];
    for (const [key, low, high, name] of checks) {
      const value = readSize(sizes[key], low, high);
      if (value === null) {
        setError(`${name} must be a whole number from ${low} to ${high}.`);
        return;
      }
      if (value !== undefined) wanted[key] = value;
    }
    void run(() => generateChoiceDesign(projectId, exercise.question_id, wanted));
  }

  const design = exercise.design;
  return (
    <section aria-label={`${exercise.question_id} design`} className="space-y-2 rounded-lg border border-line bg-surface p-3">
      <div className="flex items-baseline gap-2">
        <span className="font-mono text-xs font-semibold text-ink">{exercise.question_id}</span>
        <Badge>{maxdiff ? "MaxDiff" : "Conjoint"}</Badge>
        <span className="truncate text-xs text-muted" title={exercise.text}>
          {exercise.text}
        </span>
      </div>
      <p className="text-xs text-ink-2">
        {maxdiff
          ? `${exercise.items.length} items.`
          : exercise.attributes.length
            ? exercise.attributes.map((attribute) => `${attribute.name} (${attribute.levels.length})`).join(", ") +
              (exercise.setup.none_option ? "; with a None option." : ".")
            : "No attributes on the question yet; upload a design with an Attributes sheet."}
      </p>
      {design ? (
        <div className="space-y-1 text-xs">
          <p>
            {design.source === "uploaded" ? `Uploaded from ${design.filename}` : "Generated"}: {design.versions} versions,{" "}
            {design.tasks} tasks of {design.per_task} {maxdiff ? "items" : "concepts"}. {balanceLine(exercise)}
          </p>
          {design.stats.warnings.map((warning) => (
            <p className="text-warn" key={warning}>
              {warning}
            </p>
          ))}
          {design.file_id && (
            <a className="underline" href={downloadUrl(design.file_id)}>
              Download design (.xlsx)
            </a>
          )}
        </div>
      ) : (
        <p className="text-xs text-warn">No design yet: the survey shows this question as a programmer to-do.</p>
      )}
      <div className="flex flex-wrap items-end gap-2 text-xs">
        {(
          [
            ["per_task", maxdiff ? "Items per task" : "Concepts per task"],
            ["tasks", "Tasks"],
            ["versions", "Versions"],
          ] as const
        ).map(([key, label]) => (
          <label className="flex flex-col gap-0.5" key={key}>
            <span className="text-ink-2">{label}</span>
            <input
              className="w-20 rounded border border-line-strong bg-surface px-2 py-1 font-mono"
              inputMode="numeric"
              onChange={(event) => setSizes((current) => ({ ...current, [key]: event.target.value }))}
              value={sizes[key]}
            />
          </label>
        ))}
        <button
          className="rounded bg-accent px-3 py-1.5 font-medium text-on-accent disabled:opacity-50"
          disabled={busy || (!maxdiff && exercise.attributes.length === 0)}
          onClick={generate}
          type="button"
        >
          {busy ? "Working…" : design ? "Generate again" : "Generate design"}
        </button>
        <label className="cursor-pointer rounded border border-line-strong bg-surface px-3 py-1.5">
          Upload design (.xlsx)
          <input
            accept=".xlsx"
            aria-label={`Upload a design file for ${exercise.question_id}`}
            className="sr-only"
            disabled={busy}
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) void run(() => uploadChoiceDesign(projectId, exercise.question_id, file));
            }}
            type="file"
          />
        </label>
      </div>
      {error && <p className="text-danger" role="alert">{error}</p>}
    </section>
  );
}
