// contexts toolkit, web side: the library page and Save & History, with a pretend server.
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeServer } from "../app-server/testing";
import type { ContextItem } from "./client";
import { ContextLibrary } from "./ContextLibrary";
import { HistoryPanel, WordDiff } from "./HistoryPanel";

const ctx = (over: Partial<ContextItem>): ContextItem => ({
  path: "/home/a/pies", title: "Pies", subtitle: "", author: "", archived: false, exists: true, current: false,
  opened: null, added: 1, branch: "main", version_of: null, ahead: 0, behind: 0, ...over,
});

function library(items: ContextItem[], extra = {}) {
  let current = items;
  return fakeServer({
    "GET /api/contexts": () => ({ items: current, noun: "cookbook", parent: "/home/a", current: "/home/a/pies" }),
    "POST /api/contexts": ({ body }) => {
      const made = ctx({ path: `${body.parent}/${body.title.toLowerCase()}`, title: body.title });
      current = [...current, made];
      return made;
    },
    "POST /api/contexts/open": () => ({ redirect: null, switched: true }),
    "POST /api/contexts/trash": ({ body }) => {
      current = current.filter((c) => c.path !== body.path);
      return { ok: true, message: "Moved to the trash." };
    },
    "POST /api/contexts/add": ({ body }) =>
      body.setup ? { path: body.path, added: true, needs_setup: false, title: body.title } : { path: body.path, added: false, needs_setup: true, title: "Old Notes" },
    ...extra,
  });
}

afterEach(cleanup);

describe("ContextLibrary", () => {
  it("lists the person's contexts in the app's own words", async () => {
    library([ctx({ current: true }), ctx({ path: "/home/a/pies--short", title: "Pies (short)", version_of: "/home/a/pies", ahead: 2 }), ctx({ path: "/home/a/old", title: "Old", archived: true })]);
    render(<ContextLibrary />);
    expect(await screen.findByRole("heading", { name: "My cookbooks" })).toBeTruthy();
    expect(screen.getByText("Open now")).toBeTruthy();
    expect(screen.getByText(/version · main · \+2/)).toBeTruthy();
    expect(screen.queryByText("Old")).toBeNull(); // archived ones hidden until asked
    await userEvent.click(screen.getByRole("button", { name: /Show archived \(1\)/ }));
    expect(screen.getByText("Old")).toBeTruthy();
  });

  it("makes a new one where the person chooses, defaulting sensibly", async () => {
    const server = library([]);
    render(<ContextLibrary />);
    expect(await screen.findByText(/No cookbooks yet/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "New cookbook" }));
    expect((screen.getByLabelText(/Where it's kept/) as HTMLInputElement).value).toBe("/home/a");
    await userEvent.type(screen.getByLabelText(/^Title/), "Cakes");
    await userEvent.click(screen.getByRole("button", { name: "Make it" }));
    expect(server.calls("POST /api/contexts")[0].body).toMatchObject({ title: "Cakes", parent: "/home/a" });
    expect(await screen.findByText(/Made “Cakes”/)).toBeTruthy();
  });

  it("opens another one, and trashes only after confirming", async () => {
    const server = library([ctx({ current: true }), ctx({ path: "/home/a/soups", title: "Soups" })]);
    const onSwitched = vi.fn();
    render(<ContextLibrary onSwitched={onSwitched} />);
    await userEvent.click(await screen.findByRole("button", { name: "Open" }));
    expect(server.calls("POST /api/contexts/open")[0].body).toEqual({ path: "/home/a/soups" });
    await waitFor(() => expect(onSwitched).toHaveBeenCalled());
    await userEvent.click(screen.getByRole("button", { name: "Trash…" }));
    expect(server.calls("POST /api/contexts/trash")).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Move to trash" }));
    expect(server.calls("POST /api/contexts/trash")[0].body).toEqual({ path: "/home/a/soups" });
  });

  it("asks before setting up a folder that isn't one yet", async () => {
    const server = library([]);
    render(<ContextLibrary />);
    await userEvent.click(await screen.findByRole("button", { name: "Add an existing folder" }));
    await userEvent.type(screen.getByLabelText("Folder"), "/home/a/old_notes");
    await userEvent.click(screen.getByRole("button", { name: "Add it" }));
    expect(await screen.findByText(/isn't a cookbook yet/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Set it up as a cookbook" }));
    expect(server.calls("POST /api/contexts/add").map((c) => c.body.setup)).toEqual([false, true]);
  });
});

describe("HistoryPanel", () => {
  function history() {
    let unsaved = [{ file: "notes/a.md", change: "changed", bookkeeping: false }, { file: "logs/x.md", change: "new", bookkeeping: true }];
    return fakeServer({
      "GET /api/history": () => ({ unsaved, versions: [{ ref: "abc1234", time: 1, author: "Ann", subject: "First draft", files: ["notes/a.md"], bookkeeping: false }] }),
      "POST /api/history/save": () => {
        unsaved = [];
        return { ref: "def5678" };
      },
      "GET /api/history/diff": ({ query }) => ({ diff: `diff --git a/notes/a.md b/notes/a.md\n@@ -1 +1 @@\nA [-cold-]{+warm+} day (${query.get("ref") ?? "unsaved"})\n` }),
      "POST /api/history/undo": () => ({ ok: true, message: "Undid “First draft” (saved as a new version)." }),
      "POST /api/history/restore": () => ({ ok: true, message: "Now matches “First draft”." }),
    });
  }

  it("shows what's unsaved (without the app's own records) and saves it", async () => {
    const server = history();
    const onChanged = vi.fn();
    render(<HistoryPanel onChanged={onChanged} />);
    expect(await screen.findByText("notes/a.md")).toBeTruthy();
    expect(screen.queryByText("logs/x.md")).toBeNull();
    await userEvent.type(screen.getByLabelText("What changed"), "Warmer opening");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(server.calls("POST /api/history/save")[0].body).toEqual({ message: "Warmer opening" });
    expect(await screen.findByText("Everything is saved.")).toBeTruthy();
    expect(onChanged).toHaveBeenCalled();
  });

  it("shows what is saved but not sent, and the reason when a save could not be sent", async () => {
    let unsent = 2;
    fakeServer({
      "GET /api/history": () => ({ unsaved: [{ file: "notes/a.md", change: "changed", bookkeeping: false }], versions: [] }),
      "GET /api/sharing": () => ({ address: "git@h:a/b.git", unsaved: 1, unsent, incoming: 0, who: [], reachable: true, send_after_saving: true }),
      "POST /api/history/save": () => {
        unsent = 3;
        return { ref: "x1", sent: false, clash: false, message: "Saved, not sent: can't reach the shared copy (check the connection)." };
      },
    });
    render(<HistoryPanel />);
    expect(await screen.findByText("2 saved changes not sent")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/Saved, not sent: can't reach/)).toBeTruthy();
    expect(await screen.findByText("3 saved changes not sent")).toBeTruthy();
  });

  it("shows what changed in a version, undoes it, and restores only after confirming", async () => {
    const server = history();
    render(<HistoryPanel />);
    await userEvent.click(await screen.findByRole("button", { name: "First draft" }));
    expect((await screen.findByText("warm")).tagName).toBe("INS");
    expect(server.calls("GET /api/history/diff")[0].query.get("ref")).toBe("abc1234");
    await userEvent.click(screen.getByRole("button", { name: "Undo this" }));
    expect(await screen.findByText(/Undid “First draft”/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Go back to this…" }));
    expect(server.calls("POST /api/history/restore")).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Go back to this" }));
    expect(server.calls("POST /api/history/restore")[0].body).toEqual({ ref: "abc1234" });
  });

  it("renders a word diff readably", () => {
    render(<WordDiff text={"diff --git a/x.md b/x.md\nindex 1..2\n--- a/x.md\n+++ b/x.md\n@@ -1 +1 @@\nsay [-no-]{+yes+}\n"} />);
    expect(screen.getByText("x.md").tagName).toBe("H4");
    expect(screen.getByText("no").tagName).toBe("DEL");
    expect(screen.getByText("yes").tagName).toBe("INS");
    expect(screen.queryByText(/index 1..2/)).toBeNull();
  });
});
