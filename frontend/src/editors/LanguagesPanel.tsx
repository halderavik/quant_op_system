import { useEffect, useState } from "react";
import {
  checkLanguageLive,
  draftLanguage,
  getLanguages,
  importLanguageSheet,
  languageFromTranslation,
  languageSheetUrl,
  setLanguages,
  type LanguageLive,
  type LanguagesState,
  type SurveyLanguageRow,
} from "../studyApi";

type Progress = Pick<SurveyLanguageRow, "translated" | "missing" | "outdated" | "machine" | "total">;

/** How complete a language is, in words. */
export function languageProgress(row: Progress): string {
  if (!row.total) return "Program the survey to see its text.";
  const parts = [`${row.translated} of ${row.total} texts translated`];
  if (row.machine) parts.push(`${row.machine} machine drafts to review`);
  if (row.outdated) parts.push(`${row.outdated} outdated`);
  if (row.missing) parts.push(`${row.missing} missing`);
  return parts.join(" · ");
}

/** The survey's other languages: add them, send text to translators, and check the live survey in each. */
export function LanguagesPanel({
  projectId,
  onChanged,
}: {
  projectId: string;
  onChanged?: (artifactId: string) => Promise<void> | void;
}) {
  const [state, setState] = useState<LanguagesState | null>(null);
  const [adding, setAdding] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [live, setLive] = useState<Record<string, LanguageLive>>({});

  useEffect(() => {
    let current = true;
    getLanguages(projectId)
      .then((next) => current && setState(next))
      .catch((reason) => current && setError(reason instanceof Error ? reason.message : "Languages could not be loaded."));
    return () => {
      current = false;
    };
  }, [projectId]);

  async function run(label: string, work: () => Promise<{ state: LanguagesState; message: string }>) {
    setBusy(label);
    setError("");
    setNote("");
    try {
      const done = await work();
      setState(done.state);
      setNote(done.message);
      if (done.state.artifact_id) await onChanged?.(done.state.artifact_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    } finally {
      setBusy("");
    }
  }

  async function checkLive(name: string) {
    setBusy("live");
    setError("");
    try {
      const result = await checkLanguageLive(projectId, name);
      setLive((current) => ({ ...current, [name]: result }));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The live check did not run.");
    } finally {
      setBusy("");
    }
  }

  if (!state) {
    return error ? (
      <p className="text-sm text-danger" role="alert">
        {error}
      </p>
    ) : (
      <p className="text-sm text-muted">Loading languages…</p>
    );
  }
  const used = state.languages.map((row) => row.name);
  const choices = state.available.filter((item) => !used.includes(item.name));
  const field = "rounded border border-line-strong bg-surface p-1.5 text-sm";
  const button =
    "rounded border border-line-strong px-2 py-1 text-xs font-medium text-ink hover:bg-surface-2 disabled:opacity-50";
  return (
    <div className="space-y-4 text-sm">
      <section aria-label="Shared text" className="space-y-1 rounded-lg border border-line bg-surface p-3">
        <label className="flex items-center gap-2 font-medium text-ink">
          <input
            checked={state.use_resources}
            disabled={Boolean(busy)}
            onChange={(event) => {
              const on = event.target.checked;
              void run("resources", async () => ({
                state: await setLanguages(projectId, { use_resources: on }),
                message: on ? "Shared text is on." : "Shared text is off.",
              }));
            }}
            type="checkbox"
          />
          Write repeated wording once (Decipher resources)
        </label>
        <p className="text-xs text-muted">
          Answer labels used three or more times and error messages used twice or more become one resource, so they are
          translated once.
        </p>
      </section>

      <section aria-label="Languages" className="space-y-3 rounded-lg border border-line bg-surface p-3">
        <h3 className="font-medium text-ink">Other languages</h3>
        <p className="text-xs text-muted">
          English is the primary language. Each language is a translation file uploaded next to survey.xml; a respondent
          gets it from <code>decLang</code> in their link. Text not translated yet shows in English.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Language to add"
            className={field}
            disabled={Boolean(busy)}
            onChange={(event) => setAdding(event.target.value)}
            value={adding}
          >
            <option value="">Choose a language…</option>
            {choices.map((item) => (
              <option key={item.name} value={item.name}>
                {item.label}
              </option>
            ))}
          </select>
          <button
            className={button}
            disabled={!adding || Boolean(busy)}
            onClick={() =>
              void run("add", async () => {
                const next = await setLanguages(projectId, { languages: [...used, adding] });
                setAdding("");
                return { state: next, message: "Language added; the XML was rebuilt." };
              })
            }
            type="button"
          >
            Add
          </button>
        </div>
        {!state.languages.length && <p className="text-xs text-muted">The survey runs in English only.</p>}
        <ul className="space-y-3">
          {state.languages.map((row) => (
            <li className="space-y-2 rounded border border-line p-2" key={row.name}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="font-medium text-ink">{row.label}</p>
                  <p className="text-xs text-muted">{languageProgress(row)}</p>
                </div>
                <button
                  className={button}
                  disabled={Boolean(busy)}
                  onClick={() =>
                    void run("remove", async () => ({
                      state: await setLanguages(projectId, { languages: used.filter((name) => name !== row.name) }),
                      message: `${row.label} removed. Its translations are kept if you add it back.`,
                    }))
                  }
                  type="button"
                >
                  Remove
                </button>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <a className={button} href={languageSheetUrl(projectId, row.name)}>
                  Export for translators
                </a>
                {row.missing + row.outdated > 0 && row.translated > 0 && (
                  <a className={button} href={languageSheetUrl(projectId, row.name, true)}>
                    Export only what is left
                  </a>
                )}
                <label className={button}>
                  Import translations
                  <input
                    accept=".xlsx"
                    className="sr-only"
                    disabled={Boolean(busy)}
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      event.target.value = "";
                      if (!file) return;
                      void run("import", async () => {
                        const result = await importLanguageSheet(projectId, row.name, file);
                        const notes = [`${result.accepted} translations imported.`];
                        if (result.broken.length)
                          notes.push(`${result.broken.length} refused: a pipe or loop variable was changed.`);
                        if (result.unknown.length) notes.push(`${result.unknown.length} rows are not in this survey.`);
                        if (result.same_as_original.length)
                          notes.push(`${result.same_as_original.length} are still in English.`);
                        return { state: result.state, message: notes.join(" ") };
                      });
                    }}
                    type="file"
                  />
                </label>
                {row.missing + row.outdated > 0 && (
                  <button
                    className={button}
                    disabled={Boolean(busy)}
                    onClick={() =>
                      void run("draft", async () => {
                        const result = await draftLanguage(projectId, row.name);
                        return {
                          state: result.state,
                          message: `${result.drafted} texts drafted by machine; review them before launch.`,
                        };
                      })
                    }
                    type="button"
                  >
                    {busy === "draft" ? "Drafting…" : "Draft the rest with AI"}
                  </button>
                )}
                {state.translations.map((item) => (
                  <button
                    className={button}
                    disabled={Boolean(busy)}
                    key={item.id}
                    onClick={() =>
                      void run("fill", async () => {
                        const result = await languageFromTranslation(projectId, row.name, item.id);
                        return { state: result.state, message: `${result.filled} texts filled from ${item.language}.` };
                      })
                    }
                    type="button"
                  >
                    Use {item.language} translation{item.status === "approved" ? " (signed off)" : ""}
                  </button>
                ))}
                <button className={button} disabled={Boolean(busy)} onClick={() => void checkLive(row.name)} type="button">
                  {busy === "live" ? "Checking…" : "Check live"}
                </button>
              </div>
              {live[row.name] && <LiveLanguage result={live[row.name]} />}
            </li>
          ))}
        </ul>
      </section>
      {note && <p className="text-xs text-muted">{note}</p>}
      {error && (
        <p className="text-sm text-danger" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

function LiveLanguage({ result }: { result: LanguageLive }) {
  return (
    <div className="space-y-1 text-xs">
      <p className={result.status === "passed" ? "text-success" : "text-danger"}>
        {result.status === "passed"
          ? "The live survey ran in this language on desktop and phone."
          : "The live check found problems."}
      </p>
      {Object.entries(result.runs).map(([device, run]) => (
        <p className="text-muted" key={device}>
          {device}: {run.ending} after {run.pages} pages{run.problem ? ` (${run.problem})` : ""}
        </p>
      ))}
      {result.english_left.length > 0 && (
        <p>Still in English although translated: {result.english_left.slice(0, 8).join(", ")}</p>
      )}
      {result.too_wide.length > 0 && (
        <p>Wider than a phone screen in this language only: {result.too_wide.slice(0, 8).join(", ")}</p>
      )}
      {result.wide_in_primary.length > 0 && (
        <p className="text-muted">Wide on a phone in English too: {result.wide_in_primary.slice(0, 8).join(", ")}</p>
      )}
      {result.missing > 0 && <p className="text-muted">{result.missing} texts are not translated yet.</p>}
    </div>
  );
}
