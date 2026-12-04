import { useState } from "react";
import { aiFixDecipher } from "../api";

/**
 * Shown when Decipher rejected the survey: the programmer adds a note and files
 * (a missing library, an image, a spec) and the AI fixes the XML and uploads again.
 */
export function AiFixBox({
  projectId,
  errors,
  needs,
  onChanged,
}: {
  projectId: string;
  errors: string[];
  needs: string[];
  onChanged?: (artifactId: string) => Promise<void> | void;
}) {
  const [note, setNote] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [sendFiles, setSendFiles] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState("");
  return (
    <section aria-label="Fix with AI" className="space-y-2 rounded-lg border border-line bg-surface p-3">
      <h3 className="font-medium text-ink">Fix with AI</h3>
      <p className="text-xs text-muted">
        The automatic fixes could not get this survey accepted. Tell the AI what you know, or attach
        files it should use, then upload again. Your note and text files are read by the AI model.
      </p>
      {errors.length > 0 && (
        <div>
          <p className="text-xs font-medium text-ink-2">Decipher said</p>
          <ul className="list-disc pl-5 text-xs text-danger">
            {errors.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}
      {needs.length > 0 && (
        <div>
          <p className="text-xs font-medium text-ink-2">From the last AI fix</p>
          <ul className="list-disc pl-5 text-xs">
            {needs.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}
      <label className="block text-xs font-medium text-ink-2" htmlFor="ai-fix-note">
        Your note for the fix
      </label>
      <textarea
        className="w-full rounded border border-line-strong bg-surface p-2 text-sm"
        disabled={busy}
        id="ai-fix-note"
        onChange={(event) => setNote(event.target.value)}
        placeholder="For example: Q9 was renamed QS9. Or: use the attached styles file for the grid layout."
        rows={3}
        value={note}
      />
      <label className="block text-xs font-medium text-ink-2" htmlFor="ai-fix-files">
        Files (a missing file Decipher named, a library, a spec)
      </label>
      <input
        aria-label="Files for the fix"
        className="block text-xs"
        disabled={busy}
        id="ai-fix-files"
        multiple
        onChange={(event) => setFiles(Array.from(event.target.files ?? []))}
        type="file"
      />
      {files.length > 0 && (
        <label className="flex items-center gap-2 text-xs">
          <input checked={sendFiles} disabled={busy} onChange={(event) => setSendFiles(event.target.checked)} type="checkbox" />
          Also put {files.length === 1 ? "this file" : "these files"} in the survey folder in Decipher
        </label>
      )}
      {error && (
        <p className="text-xs text-danger" role="alert">
          {error}
        </p>
      )}
      {result && <p className="text-xs" role="status">{result}</p>}
      <button
        className="rounded bg-accent px-3 py-1.5 text-sm font-medium text-on-accent disabled:opacity-50"
        disabled={busy || (!note.trim() && files.length === 0 && errors.length === 0)}
        onClick={async () => {
          setBusy(true);
          setError("");
          setResult("");
          try {
            const outcome = await aiFixDecipher(projectId, note, files, sendFiles);
            setResult(outcome.summary);
            await onChanged?.(outcome.artifact_id);
          } catch (reason) {
            setError(reason instanceof Error ? reason.message : "The AI fix failed.");
          } finally {
            setBusy(false);
          }
        }}
        type="button"
      >
        {busy ? "Fixing and uploading…" : "Fix with AI and upload again"}
      </button>
    </section>
  );
}
