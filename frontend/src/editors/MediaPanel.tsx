import { useEffect, useMemo, useState } from "react";
import {
  addMedia,
  addMediaLink,
  listMedia,
  removeMedia,
  type MediaItem,
  type MediaPlace,
  type MediaView,
} from "../api";
import { MediaShow } from "./MediaShow";

const PLACES: { value: MediaPlace; label: string }[] = [
  { value: "question", label: "Question text" },
  { value: "instruction", label: "Instruction line" },
  { value: "answer", label: "Beside an answer" },
  { value: "column", label: "Beside a column" },
  { value: "loop_item", label: "One loop item's creative" },
];

/** Where a media item shows, in words. */
export function placeLabel(item: Pick<MediaItem, "place" | "code" | "position">, answer?: string): string {
  const side = item.position === "before" ? "Before" : "After";
  if (item.place === "question") return `${side} the question text`;
  if (item.place === "instruction") return `${side} the instruction`;
  if (item.place === "loop_item")
    return `Loop item ${item.code}${answer ? ` (${answer})` : ""}, on every question asked for it`;
  const noun = item.place === "answer" ? "answer" : "column";
  return `${side} ${noun} ${item.code}${answer ? ` (${answer})` : ""}`;
}

/** Whether a link looks usable: https, no spaces or quotes. The server checks the kind. */
export function linkLooksRight(url: string): boolean {
  const link = url.trim();
  return /^https:\/\/[^\s"<>]+\.[^\s"<>]+$/i.test(link);
}

/** Whether the form has what an upload needs: a file or link, a question, and a code when the place needs one. */
export function mediaReady(fields: { file: boolean; questionId: string; place: MediaPlace; code: string }): boolean {
  if (!fields.file || !fields.questionId) return false;
  return fields.place === "question" || fields.place === "instruction" || Boolean(fields.code);
}

/** Pick a question and a place, attach an image, video or audio file, and see what is attached. */
export function MediaPanel({
  projectId,
  onChanged,
}: {
  projectId: string;
  onChanged?: (artifactId: string) => Promise<void> | void;
}) {
  const [view, setView] = useState<MediaView | null>(null);
  const [questionId, setQuestionId] = useState("");
  const [place, setPlace] = useState<MediaPlace>("question");
  const [code, setCode] = useState("");
  const [position, setPosition] = useState<"after" | "before">("after");
  const [alt, setAlt] = useState("");
  const [width, setWidth] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [source, setSource] = useState<"file" | "link">("file");
  const [link, setLink] = useState("");
  const [inputKey, setInputKey] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => {
    let live = true;
    listMedia(projectId)
      .then((next) => {
        if (!live) return;
        setView(next);
        setQuestionId((current) => current || next.questions[0]?.id || "");
      })
      .catch((reason) => live && setError(reason instanceof Error ? reason.message : "The media could not be loaded."));
    return () => {
      live = false;
    };
  }, [projectId]);

  const question = view?.questions.find((item) => item.id === questionId);
  const choices =
    place === "answer"
      ? (question?.answers ?? [])
      : place === "column"
        ? (question?.columns ?? [])
        : place === "loop_item"
          ? (question?.loop_items ?? [])
          : [];
  const places = PLACES.filter(
    (item) =>
      (item.value !== "answer" || (question?.answers.length ?? 0) > 0) &&
      (item.value !== "column" || (question?.columns.length ?? 0) > 0) &&
      (item.value !== "loop_item" || (question?.loop_items?.length ?? 0) > 0),
  );
  const files = useMemo(() => {
    const map: Record<string, string> = {};
    for (const entry of view?.questions ?? [])
      for (const item of entry.media) if (item.file_id) map[item.filename] = item.file_id;
    return map;
  }, [view]);
  const attached = (view?.questions ?? []).filter((entry) => entry.media.length > 0);

  async function apply(work: () => Promise<MediaView>): Promise<boolean> {
    setBusy(true);
    setError("");
    setNote("");
    try {
      const next = await work();
      setView(next);
      setNote(next.summary ?? "");
      if (next.artifact_id) await onChanged?.(next.artifact_id);
      return true;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
      return false;
    } finally {
      setBusy(false);
    }
  }

  if (!view) {
    return error ? (
      <p className="text-sm text-danger" role="alert">
        {error}
      </p>
    ) : (
      <p className="text-sm text-muted">Loading media…</p>
    );
  }
  const ready = mediaReady({
    file: source === "file" ? Boolean(file) : linkLooksRight(link),
    questionId,
    place,
    code,
  });
  const field = "mt-1 block w-full rounded border border-line-strong bg-surface p-1.5 text-sm";
  return (
    <div className="space-y-4 text-sm">
      <section aria-label="Add media" className="space-y-3 rounded-lg border border-line bg-surface p-3">
        <h3 className="font-medium text-ink">Add an image, video or audio</h3>
        <p className="text-xs text-muted">
          A file goes to the survey&apos;s static folder when the survey is uploaded, and the XML shows it where you
          choose. Decipher takes PNG, JPG, GIF and SVG images and MP3 audio as files. Video must be a link: YouTube,
          Vimeo, or a hosted MP4 or WebM file.
        </p>
        <div className="grid gap-3">
          <label className="block text-xs font-medium text-ink-2">
            Question
            <select
              className={field}
              disabled={busy}
              onChange={(event) => {
                setQuestionId(event.target.value);
                setPlace("question");
                setCode("");
              }}
              value={questionId}
            >
              {view.questions.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.id}: {item.text.length > 60 ? `${item.text.slice(0, 60)}…` : item.text}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-xs font-medium text-ink-2">
            Where
            <select
              className={field}
              disabled={busy}
              onChange={(event) => {
                setPlace(event.target.value as MediaPlace);
                setCode("");
              }}
              value={place}
            >
              {places.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          {choices.length > 0 && (
            <label className="block text-xs font-medium text-ink-2">
              {place === "answer" ? "Answer" : "Column"}
              <select className={field} disabled={busy} onChange={(event) => setCode(event.target.value)} value={code}>
                <option value="">Choose…</option>
                {choices.map((item) => (
                  <option key={item.code} value={item.code}>
                    {item.code}: {item.label}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="block text-xs font-medium text-ink-2">
            Position
            <select
              className={field}
              disabled={busy}
              onChange={(event) => setPosition(event.target.value as "after" | "before")}
              value={position}
            >
              <option value="after">After the text</option>
              <option value="before">Before the text</option>
            </select>
          </label>
          <label className="block text-xs font-medium text-ink-2">
            Description (read aloud for images)
            <input
              className={field}
              disabled={busy}
              onChange={(event) => setAlt(event.target.value)}
              placeholder="For example: Front of the new pack"
              value={alt}
            />
          </label>
          <label className="block text-xs font-medium text-ink-2">
            Largest width in pixels (optional)
            <input
              className={field}
              disabled={busy}
              inputMode="numeric"
              onChange={(event) => setWidth(event.target.value.replace(/[^0-9]/g, ""))}
              placeholder="Fits the screen"
              value={width}
            />
          </label>
        </div>
        <fieldset className="flex gap-4 text-xs text-ink-2">
          <legend className="sr-only">Source</legend>
          <label className="flex items-center gap-1">
            <input
              checked={source === "file"}
              disabled={busy}
              name="media-source"
              onChange={() => setSource("file")}
              type="radio"
            />
            Upload a file
          </label>
          <label className="flex items-center gap-1">
            <input
              checked={source === "link"}
              disabled={busy}
              name="media-source"
              onChange={() => setSource("link")}
              type="radio"
            />
            Use a link (needed for video)
          </label>
        </fieldset>
        {source === "link" ? (
          <label className="block text-xs font-medium text-ink-2">
            Link
            <input
              className={field}
              disabled={busy}
              onChange={(event) => setLink(event.target.value)}
              placeholder="https://youtu.be/… or https://…/ad.mp4"
              type="url"
              value={link}
            />
          </label>
        ) : (
          <label className="block text-xs font-medium text-ink-2">
            File
            <input
              accept=".png,.jpg,.jpeg,.gif,.svg,.mp3"
              aria-label="Media file"
              className="mt-1 block text-xs"
              disabled={busy}
              key={inputKey}
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              type="file"
            />
          </label>
        )}
        {error && (
          <p className="text-xs text-danger" role="alert">
            {error}
          </p>
        )}
        {note && (
          <p className="text-xs" role="status">
            {note}
          </p>
        )}
        <button
          className="rounded bg-accent px-3 py-1.5 font-medium text-on-accent disabled:opacity-50"
          disabled={busy || !ready}
          onClick={async () => {
            const fields = {
              question_id: questionId,
              place,
              code: code || null,
              position,
              alt,
              width: width ? Number(width) : null,
            };
            if (source === "file" && !file) return;
            const done = await apply(() =>
              source === "link"
                ? addMediaLink(projectId, { ...fields, url: link.trim() })
                : addMedia(projectId, fields, file as File),
            );
            if (done) {
              setFile(null);
              setLink("");
              setAlt("");
              setInputKey((value) => value + 1);
            }
          }}
          type="button"
        >
          {busy ? "Adding…" : "Add to the survey"}
        </button>
      </section>
      <section aria-label="Media in the survey" className="space-y-3">
        <h3 className="font-medium text-ink">In the survey ({view.total})</h3>
        {attached.length === 0 && <p className="text-xs text-muted">No media yet.</p>}
        {attached.map((entry) => (
          <div className="space-y-2 rounded-lg border border-line bg-surface p-3" key={entry.id}>
            <p className="font-medium text-ink">
              {entry.id}: {entry.text}
            </p>
            {entry.media.map((item) => {
              const pool =
                item.place === "loop_item"
                  ? (entry.loop_items ?? [])
                  : item.place === "column"
                    ? entry.columns
                    : entry.answers;
              const label = pool.find((choice) => choice.code === item.code)?.label;
              return (
                <div className="flex flex-wrap items-start gap-3 border-t border-line pt-2" key={item.id}>
                  <div className="w-40">
                    <MediaShow className="max-h-28" files={files} item={item} />
                  </div>
                  <div className="min-w-0 flex-1 space-y-1 text-xs">
                    <p className="break-all font-medium text-ink">{item.url ?? item.filename}</p>
                    <p className="text-ink-2">{placeLabel(item, label)}</p>
                    {item.alt && <p className="text-muted">“{item.alt}”</p>}
                    {item.width && <p className="text-muted">Up to {item.width}px wide</p>}
                  </div>
                  <button
                    className="rounded border border-line-strong bg-surface px-2 py-1 text-xs disabled:opacity-50"
                    disabled={busy}
                    onClick={() => apply(() => removeMedia(projectId, item.id))}
                    type="button"
                  >
                    Remove
                  </button>
                </div>
              );
            })}
          </div>
        ))}
      </section>
    </div>
  );
}
