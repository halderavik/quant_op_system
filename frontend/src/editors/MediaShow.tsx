import { downloadUrl } from "../api";
import type { PreviewMedia } from "./surveyPreview";

/** The player address for a YouTube or Vimeo page link, or null for any other link. */
export function embedUrl(url: string): string | null {
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  const host = parsed.hostname.toLowerCase().replace(/^(www|m)\./, "");
  const parts = parsed.pathname.split("/").filter(Boolean);
  let video: string | null = null;
  if (host === "youtube.com" || host === "youtube-nocookie.com") {
    if (parts[0] === "watch") video = parsed.searchParams.get("v");
    else if (["embed", "shorts", "live"].includes(parts[0] ?? "") && parts[1]) video = parts[1];
  } else if (host === "youtu.be" && parts[0]) {
    video = parts[0];
  }
  if (video && /^[A-Za-z0-9_-]{6,20}$/.test(video)) return `https://www.youtube-nocookie.com/embed/${video}`;
  if (host === "vimeo.com" || host === "player.vimeo.com") {
    const number = parts.find((part) => /^\d+$/.test(part));
    if (number) return `https://player.vimeo.com/video/${number}`;
  }
  return null;
}

/** Show one survey media item: a project file or a link, as an image, a player, or a video frame. */
export function MediaShow({
  item,
  files,
  className = "",
}: {
  item: Pick<PreviewMedia, "kind" | "filename" | "alt" | "url" | "embed">;
  files: Record<string, string>;
  className?: string;
}) {
  const label = item.alt || item.filename || item.url || item.kind;
  if (item.url) {
    const player = item.embed ? item.url : item.kind === "video" ? embedUrl(item.url) : null;
    if (player) {
      return (
        <iframe
          allow="encrypted-media; picture-in-picture; fullscreen"
          allowFullScreen
          className={`my-2 block aspect-video w-full max-w-full border-0 ${className}`}
          src={player}
          title={label}
        />
      );
    }
  }
  const fileId = item.url ? null : files[item.filename];
  if (!item.url && !fileId) {
    return (
      <p className="my-2 text-xs text-muted">
        [{item.kind}: {item.filename}]
      </p>
    );
  }
  const src = item.url ?? downloadUrl(fileId as string);
  if (item.kind === "image") {
    return <img alt={item.alt} className={`my-2 block h-auto max-w-full ${className}`} src={src} />;
  }
  if (item.kind === "video") {
    return (
      <video
        aria-label={label}
        className={`my-2 block max-w-full ${className}`}
        controls
        playsInline
        preload="metadata"
        src={src}
      />
    );
  }
  return <audio aria-label={label} className={`my-2 block ${className}`} controls preload="metadata" src={src} />;
}
