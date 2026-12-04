import { afterEach, describe, expect, it, vi } from "vitest";
import { deleteProject, renameProject, type Project } from "./api";
import { PROJECT_NAME_MAX, checkProjectName, withRenamed, withoutProject } from "./projects";

const PROJECTS: Project[] = [
  { id: "a", name: "Brand Trust W1", conversation_id: "c1" },
  { id: "b", name: "Pricing study", conversation_id: "c2" },
];

describe("project name check", () => {
  it("trims the name", () => {
    expect(checkProjectName("  Brand Trust W2 ")).toEqual({ name: "Brand Trust W2", error: "" });
  });

  it("rejects a blank name", () => {
    expect(checkProjectName("   ").error).toBe("Enter a project name.");
  });

  it("rejects a name over the limit and accepts one at it", () => {
    expect(checkProjectName("x".repeat(PROJECT_NAME_MAX + 1)).error).toMatch(/200 characters/);
    expect(checkProjectName("x".repeat(PROJECT_NAME_MAX)).error).toBe("");
  });
});

describe("project list updates", () => {
  it("renames only the matching project and keeps its other fields", () => {
    const next = withRenamed(PROJECTS, { id: "b", name: "Pricing W2" });
    expect(next.map((item) => item.name)).toEqual(["Brand Trust W1", "Pricing W2"]);
    expect(next[1].conversation_id).toBe("c2");
    expect(PROJECTS[1].name).toBe("Pricing study");
  });

  it("drops a deleted project", () => {
    expect(withoutProject(PROJECTS, "a").map((item) => item.id)).toEqual(["b"]);
    expect(withoutProject(PROJECTS, "missing")).toHaveLength(2);
  });
});

describe("rename and delete requests", () => {
  afterEach(() => vi.unstubAllGlobals());

  function stubFetch(status: number, body: unknown) {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(body), { status }));
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  it("renames with a PATCH of the name", async () => {
    const fetchMock = stubFetch(200, { id: "a", name: "New" });
    await expect(renameProject("a", "New")).resolves.toMatchObject({ name: "New" });
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/projects/a");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body as string)).toEqual({ name: "New" });
  });

  it("deletes with confirmation and surfaces a server error", async () => {
    const fetchMock = stubFetch(200, { deleted: "a" });
    await deleteProject("a");
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/projects/a?confirm=true");
    expect(init.method).toBe("DELETE");
    stubFetch(404, { error: { message: "Project not found." } });
    await expect(deleteProject("a")).rejects.toThrow("Project not found.");
  });
});
