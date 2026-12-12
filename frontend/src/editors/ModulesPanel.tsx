import { useEffect, useState } from "react";
import {
  addLookup,
  addTypingFromWeights,
  getModules,
  removeLookup,
  removeTyping,
  setAutosuggest,
  type ModulesState,
} from "../studyApi";

/** A lookup name from a label: letters, digits and _, starting with h ("Region" -> hREGION). */
export function lookupName(label: string): string {
  const core = label.toUpperCase().replace(/[^A-Z0-9_]+/g, "_").replace(/^_+|_+$/g, "");
  return core ? `h${core}`.slice(0, 31) : "";
}

/** "TRIPS = Q8" and "ATT2 = Q5:2" lines as a name -> question (and row) mapping. */
export function parseMapping(text: string): Record<string, string> {
  const mapping: Record<string, string> = {};
  for (const line of text.split(/[\n;]+/)) {
    const [name, target] = line.split("=").map((part) => part?.trim() ?? "");
    if (name && target) mapping[name] = target.replace(/\s+/g, "");
  }
  return mapping;
}

/** Autosuggest boxes for long lists, and lookup tables such as ZIP code to region. */
export function ModulesPanel({
  projectId,
  onChanged,
}: {
  projectId: string;
  onChanged?: (artifactId: string) => Promise<void> | void;
}) {
  const [state, setState] = useState<ModulesState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [label, setLabel] = useState("");
  const [question, setQuestion] = useState("");
  const [digits, setDigits] = useState("5");
  const [file, setFile] = useState<File | null>(null);
  const [typingName, setTypingName] = useState("hSEG");
  const [typingLabel, setTypingLabel] = useState("Segment");
  const [weights, setWeights] = useState<File | null>(null);
  const [mapping, setMapping] = useState("");

  useEffect(() => {
    let current = true;
    getModules(projectId)
      .then((next) => {
        if (!current) return;
        setState(next);
        setQuestion(next.typed[0]?.id ?? "");
      })
      .catch((reason) => current && setError(reason instanceof Error ? reason.message : "Modules could not be loaded."));
    return () => {
      current = false;
    };
  }, [projectId]);

  async function apply(action: () => Promise<ModulesState>) {
    setBusy(true);
    setError("");
    try {
      const next = await action();
      setState(next);
      setNotice(next.summary ?? "");
      if (next.artifact_id) await onChanged?.(next.artifact_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  if (!state) {
    return error ? (
      <p className="text-sm text-danger" role="alert">
        {error}
      </p>
    ) : (
      <p className="text-sm text-muted">Loading modules…</p>
    );
  }
  const button =
    "rounded border border-line-strong px-2 py-1 text-xs font-medium text-ink hover:bg-surface-2 disabled:opacity-50";
  const name = lookupName(label);
  return (
    <div className="space-y-4 text-sm">
      {notice && <p className="text-xs text-ink-2" role="status">{notice}</p>}
      {error && <p className="text-xs text-danger" role="alert">{error}</p>}
      <section aria-label="Autosuggest lists" className="space-y-2 rounded-lg border border-line bg-surface p-3">
        <h3 className="font-medium text-ink">Type-and-pick lists</h3>
        <p className="text-xs text-muted">
          A long list (car models, cities, hundreds of brands) can be a box that suggests answers as the respondent types.
          The data then holds the answer's code and the text typed, so a list other questions use stays a full list.
        </p>
        {!state.lists.length && <p className="text-xs text-muted">The questionnaire has no answer lists.</p>}
        <ul className="space-y-1">
          {state.lists.map((item) => (
            <li className="flex flex-wrap items-start gap-2" key={item.id}>
              <label className="flex items-center gap-2">
                <input
                  checked={item.autosuggest}
                  disabled={busy}
                  onChange={(event) => void apply(() => setAutosuggest(projectId, item.id, event.target.checked))}
                  type="checkbox"
                />
                <span className="font-medium text-ink">{item.id}</span>
              </label>
              <span className="text-xs text-muted">
                {item.text} ({item.answers} answers{item.long ? ", long" : ""})
              </span>
              {item.autosuggest && item.kept && <span className="w-full text-xs text-warn">{item.kept}</span>}
            </li>
          ))}
        </ul>
      </section>

      <section aria-label="Lookup tables" className="space-y-2 rounded-lg border border-line bg-surface p-3">
        <h3 className="font-medium text-ink">Lookup tables</h3>
        <p className="text-xs text-muted">
          Upload a CSV with a key and a value per row (ZIP code and region). The survey looks up the typed answer and sets
          a hidden variable that quotas and conditions can use.
        </p>
        <ul className="space-y-1">
          {state.lookups.map((lookup) => (
            <li className="flex flex-wrap items-center gap-2 text-xs" key={lookup.id}>
              <span className="font-medium text-ink">{lookup.id}</span>
              <span className="text-muted">
                from {lookup.question}: {lookup.rows.toLocaleString()} keys to {lookup.values.join(", ")}
              </span>
              <button className={button} disabled={busy} onClick={() => void apply(() => removeLookup(projectId, lookup.id))} type="button">
                Remove
              </button>
            </li>
          ))}
        </ul>
        {state.typed.length ? (
          <div className="grid gap-2 border-t border-line pt-2 text-xs sm:grid-cols-2">
            <label className="flex flex-col gap-1">
              Name
              <input className="rounded border border-line-strong bg-surface p-1" onChange={(e) => setLabel(e.target.value)} placeholder="Region" value={label} />
            </label>
            <label className="flex flex-col gap-1">
              Read from
              <select className="rounded border border-line-strong bg-surface p-1" onChange={(e) => setQuestion(e.target.value)} value={question}>
                {state.typed.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.id}: {item.text}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1">
              Characters to keep (5 for a ZIP; empty for all)
              <input className="rounded border border-line-strong bg-surface p-1" inputMode="numeric" onChange={(e) => setDigits(e.target.value)} value={digits} />
            </label>
            <label className="flex flex-col gap-1">
              Table (CSV)
              <input accept=".csv,.txt,.tsv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} type="file" />
            </label>
            <div className="sm:col-span-2">
              <button
                className={button}
                disabled={busy || !name || !question || !file}
                onClick={() =>
                  file &&
                  void apply(() =>
                    addLookup(projectId, { name, label: label.trim(), question, digits: Number(digits) || null }, file),
                  )
                }
                type="button"
              >
                Add lookup {name && `as ${name}`}
              </button>
            </div>
          </div>
        ) : (
          <p className="text-xs text-muted">A lookup reads a typed answer; the questionnaire has no text questions.</p>
        )}
      </section>

      <section aria-label="Typing tools" className="space-y-2 rounded-lg border border-line bg-surface p-3">
        <h3 className="font-medium text-ink">Segment typing tools</h3>
        <p className="text-xs text-muted">
          The survey puts each respondent in a segment from a few answers, as they take it, so quotas and routing can use
          the segment. Add one from the Segments panel (Program in survey), or upload the client's weights: one column per
          segment, one row per question (Q5r1, Q6) and a Constant row.
        </p>
        <ul className="space-y-2">
          {(state.typing_tools ?? []).map((tool) => (
            <li className="space-y-1 text-xs" key={tool.id}>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-ink">{tool.id}</span>
                <span className="text-muted">
                  {tool.segments.join(", ")}; set after {tool.after ?? "?"} from{" "}
                  {tool.inputs.map((item) => (item.row ? `${item.question} row ${item.row}` : item.question)).join(", ")}
                  {" "}({tool.source}
                  {tool.accuracy != null && `, ${Math.round(100 * tool.accuracy)}% held-out accuracy`})
                </span>
                <button className={button} disabled={busy} onClick={() => void apply(() => removeTyping(projectId, tool.id))} type="button">
                  Remove
                </button>
              </div>
              {tool.warnings.map((warning) => (
                <p className="text-warn" key={warning}>
                  {warning}
                </p>
              ))}
            </li>
          ))}
        </ul>
        <div className="grid gap-2 border-t border-line pt-2 text-xs sm:grid-cols-2">
          <label className="flex flex-col gap-1">
            Variable name
            <input className="rounded border border-line-strong bg-surface p-1" onChange={(e) => setTypingName(e.target.value)} value={typingName} />
          </label>
          <label className="flex flex-col gap-1">
            Title
            <input className="rounded border border-line-strong bg-surface p-1" onChange={(e) => setTypingLabel(e.target.value)} value={typingLabel} />
          </label>
          <label className="flex flex-col gap-1">
            Weights (Excel or CSV)
            <input accept=".xlsx,.xlsm,.xls,.csv" onChange={(e) => setWeights(e.target.files?.[0] ?? null)} type="file" />
          </label>
          <label className="flex flex-col gap-1">
            Names no question matches (one per line: TRIPS = Q8, ATT2 = Q5:2)
            <textarea className="rounded border border-line-strong bg-surface p-1" onChange={(e) => setMapping(e.target.value)} rows={2} value={mapping} />
          </label>
          <div className="sm:col-span-2">
            <button
              className={button}
              disabled={busy || !typingName.trim() || !weights}
              onClick={() =>
                weights &&
                void apply(() =>
                  addTypingFromWeights(
                    projectId,
                    { name: typingName.trim(), label: typingLabel.trim(), mapping: parseMapping(mapping) },
                    weights,
                  ),
                )
              }
              type="button"
            >
              Add typing tool
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
