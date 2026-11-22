import { useState } from "react";
import { cn } from "../ui";
import { DeliveryPanel } from "./DeliveryPanel";
import { ProposalPanel } from "./ProposalPanel";
import { SignoffPanel } from "./SignoffPanel";

type View = "proposal" | "signoff" | "delivery";

const VIEWS: [View, string][] = [
  ["proposal", "Proposal"],
  ["signoff", "Sign-off"],
  ["delivery", "Data delivery"],
];

/** The Project tab: proposal, client sign-off, and data deliveries. */
export function ProjectPanel({ projectId, onChanged }: { projectId: string; onChanged: () => Promise<void> | void }) {
  const [view, setView] = useState<View>("proposal");
  return (
    <div className="space-y-4 p-4 sm:p-5">
      <div aria-label="Project views" className="flex gap-1 border-b border-line" role="tablist">
        {VIEWS.map(([value, label]) => (
          <button
            aria-selected={view === value}
            className={cn(
              "-mb-px border-b-2 px-3 py-1.5 text-sm font-medium",
              view === value ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink",
            )}
            key={value}
            onClick={() => setView(value)}
            role="tab"
            type="button"
          >
            {label}
          </button>
        ))}
      </div>
      {view === "proposal" && <ProposalPanel onChanged={onChanged} projectId={projectId} />}
      {view === "signoff" && <SignoffPanel projectId={projectId} />}
      {view === "delivery" && <DeliveryPanel projectId={projectId} />}
    </div>
  );
}
