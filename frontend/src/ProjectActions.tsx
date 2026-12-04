/** Rename a project in place, and delete it after a confirmation that names it. */

import { Pencil, Trash2, TriangleAlert, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { deleteProject, renameProject, type Project } from "./api";
import { PROJECT_NAME_MAX, checkProjectName } from "./projects";
import { Button, IconButton } from "./ui";

/** The project's name in the header, with buttons to rename and delete it. */
export function ProjectTitle({
  project,
  disabled,
  onRenamed,
  onDelete,
}: {
  project: Project;
  disabled?: boolean;
  onRenamed: (project: Project) => void;
  onDelete: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(project.name);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  // Reason: switching project while the field is open drops the half-typed name.
  useEffect(() => {
    setEditing(false);
    setError("");
  }, [project.id]);

  useEffect(() => {
    if (editing) input.current?.select();
  }, [editing]);

  function start() {
    setValue(project.name);
    setError("");
    setEditing(true);
  }

  async function save() {
    const checked = checkProjectName(value);
    if (checked.error) {
      setError(checked.error);
      return;
    }
    if (checked.name === project.name) {
      setEditing(false);
      return;
    }
    setSaving(true);
    try {
      const renamed = await renameProject(project.id, checked.name);
      onRenamed({ ...project, name: renamed.name });
      setEditing(false);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setSaving(false);
    }
  }

  if (editing) {
    return (
      <form
        className="flex min-w-0 items-center gap-1"
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <label className="sr-only" htmlFor="rename-project">Project name</label>
        <input
          aria-describedby={error ? "rename-project-error" : undefined}
          aria-invalid={error ? true : undefined}
          className="h-7 min-w-0 flex-1 rounded-md border border-line-strong bg-surface px-2 text-sm font-semibold"
          disabled={saving}
          id="rename-project"
          maxLength={PROJECT_NAME_MAX}
          onChange={(event) => {
            setValue(event.target.value);
            setError("");
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") setEditing(false);
          }}
          ref={input}
          value={value}
        />
        <Button disabled={saving} size="sm" type="submit" variant="primary">
          {saving ? "Saving…" : "Save"}
        </Button>
        <Button disabled={saving} onClick={() => setEditing(false)} size="sm" variant="ghost">
          Cancel
        </Button>
        {error && (
          <span className="sr-only" id="rename-project-error" role="alert">
            {error}
          </span>
        )}
        {error && <span aria-hidden className="truncate text-xs text-danger">{error}</span>}
      </form>
    );
  }

  return (
    <div className="flex min-w-0 items-center gap-0.5">
      <h2 className="truncate text-sm font-semibold" title={project.name}>{project.name}</h2>
      <IconButton className="h-6 w-6" disabled={disabled} label="Rename project" onClick={start}>
        <Pencil className="h-3.5 w-3.5" />
      </IconButton>
      <IconButton className="h-6 w-6 hover:text-danger" disabled={disabled} label="Delete project" onClick={onDelete}>
        <Trash2 className="h-3.5 w-3.5" />
      </IconButton>
    </div>
  );
}

/** Ask before deleting a project for good, naming it and what goes with it. */
export function DeleteProjectDialog({
  project,
  onClose,
  onDeleted,
}: {
  project: Project;
  onClose: () => void;
  onDeleted: (projectId: string) => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function confirm() {
    setDeleting(true);
    setError("");
    try {
      await deleteProject(project.id);
      onDeleted(project.id);
    } catch (reason) {
      setError((reason as Error).message);
      setDeleting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 p-3 sm:p-6" onClick={deleting ? undefined : onClose}>
      <div
        aria-describedby="delete-project-body"
        aria-labelledby="delete-project-title"
        aria-modal="true"
        className="mt-[10vh] w-full max-w-md rounded-xl border border-line bg-surface shadow-xl"
        onClick={(event) => event.stopPropagation()}
        role="alertdialog"
      >
        <header className="flex items-start gap-3 px-5 pt-4">
          <TriangleAlert aria-hidden className="mt-0.5 h-5 w-5 shrink-0 text-danger" />
          <h2 className="min-w-0 flex-1 break-words text-base font-semibold" id="delete-project-title">
            Delete “{project.name}”?
          </h2>
          <IconButton disabled={deleting} label="Close" onClick={onClose}>
            <X className="h-4 w-4" />
          </IconButton>
        </header>
        <div className="space-y-2 px-5 pb-2 pt-2 text-sm text-ink-2" id="delete-project-body">
          <p>
            This deletes the project <strong className="text-ink">{project.name}</strong> with its chat, outputs and their
            versions, uploaded files and datasets, and its ratings and edit history.
          </p>
          <p className="font-medium text-danger">This cannot be undone.</p>
          <p className="text-xs text-muted">Rules already learned across projects are kept.</p>
          {error && (
            <p className="rounded-md bg-danger-soft px-3 py-2 text-danger" role="alert">
              {error}
            </p>
          )}
        </div>
        <footer className="flex justify-end gap-2 border-t border-line px-5 py-3">
          {/* Reason: focus the safe choice, so Enter does not delete by accident. */}
          <Button autoFocus disabled={deleting} onClick={onClose}>
            Cancel
          </Button>
          <Button
            className="bg-danger text-surface hover:bg-danger hover:opacity-90"
            disabled={deleting}
            onClick={() => void confirm()}
            variant="primary"
          >
            <Trash2 aria-hidden className="h-4 w-4" />
            {deleting ? "Deleting…" : "Delete project"}
          </Button>
        </footer>
      </div>
    </div>
  );
}
