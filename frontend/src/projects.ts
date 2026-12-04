/** Rules for renaming and deleting a project, kept apart from the UI so they can be tested. */

import type { Project } from "./api";

export const PROJECT_NAME_MAX = 200;

/** Check a typed project name: trimmed, not blank, and within the server's length limit. */
export function checkProjectName(raw: string): { name: string; error: string } {
  const name = raw.trim();
  if (!name) return { name, error: "Enter a project name." };
  if (name.length > PROJECT_NAME_MAX) {
    return { name, error: `Keep the name to ${PROJECT_NAME_MAX} characters or fewer.` };
  }
  return { name, error: "" };
}

/** Put a renamed project's new name into the project list. */
export function withRenamed(projects: Project[], renamed: Pick<Project, "id" | "name">): Project[] {
  return projects.map((item) => (item.id === renamed.id ? { ...item, name: renamed.name } : item));
}

/** Drop a deleted project from the project list. */
export function withoutProject(projects: Project[], projectId: string): Project[] {
  return projects.filter((item) => item.id !== projectId);
}
