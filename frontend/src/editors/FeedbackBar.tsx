import { ThumbsDown, ThumbsUp } from "lucide-react";
import { useEffect, useState } from "react";
import { sendFeedback } from "../api";
import { Button } from "../ui";

type Rating = "up" | "down";

/** The question asked after a thumbs up or down; the answer is what the learned rules are written from. */
export function reasonPrompt(rating: Rating): string {
  return rating === "up" ? "What worked well?" : "What should be different?";
}

/** Helpful / not helpful on the current version; either one asks why, and the reason is learned from. */
export function FeedbackBar({ artifactId, version }: { artifactId: string; version: number }) {
  const [state, setState] = useState<"idle" | "asking" | "sending" | "sent" | "excluded" | "error">("idle");
  const [rating, setRating] = useState<Rating>("down");
  const [note, setNote] = useState("");

  useEffect(() => {
    setState("idle");
    setNote("");
  }, [artifactId, version]);

  function ask(next: Rating) {
    setRating(next);
    setNote("");
    setState("asking");
  }

  async function submit(reason: string) {
    setState("sending");
    try {
      setState((await sendFeedback(artifactId, rating, reason.trim())) ? "sent" : "excluded");
    } catch {
      setState("error");
    }
  }

  if (state === "sent") return <span className="text-xs text-muted">Thanks, noted.</span>;
  if (state === "excluded") {
    return <span className="text-xs text-muted">Not kept: this project is excluded from learning.</span>;
  }
  if (state === "asking" || state === "sending") {
    const prompt = reasonPrompt(rating);
    const Icon = rating === "up" ? ThumbsUp : ThumbsDown;
    return (
      <span className="flex items-center gap-1.5">
        <Icon aria-hidden className="h-3.5 w-3.5 text-muted" />
        <input
          aria-label={prompt}
          autoFocus
          className="w-56 rounded border border-line-strong bg-surface px-2 py-1 text-xs"
          disabled={state === "sending"}
          maxLength={2000}
          placeholder={prompt}
          title="Your reason helps the assistant learn what to do next time."
          value={note}
          onChange={(event) => setNote(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") void submit(note);
            if (event.key === "Escape") setState("idle");
          }}
        />
        <Button disabled={state === "sending" || !note.trim()} onClick={() => void submit(note)} size="sm">
          Send
        </Button>
        <Button
          disabled={state === "sending"}
          onClick={() => void submit("")}
          size="sm"
          title="Send the rating without a reason"
          variant="ghost"
        >
          Skip
        </Button>
      </span>
    );
  }
  return (
    <span className="flex items-center gap-1">
      <Button aria-label="Helpful" onClick={() => ask("up")} size="sm" title="Helpful">
        <ThumbsUp aria-hidden className="h-3.5 w-3.5" />
      </Button>
      <Button aria-label="Not helpful" onClick={() => ask("down")} size="sm" title="Not helpful">
        <ThumbsDown aria-hidden className="h-3.5 w-3.5" />
      </Button>
      {state === "error" && <span className="text-xs text-danger">Not saved</span>}
    </span>
  );
}
