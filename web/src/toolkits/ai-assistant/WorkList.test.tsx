// The panel's list of the person's own running work: helpers under their turn, Cancel asks the host, nothing when nothing runs.
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { fakeServer } from "../app-server/testing";
import { assistantClient } from "./client";
import { ordered, WorkList } from "./WorkList";

afterEach(cleanup);
const job = (id: string, more: Record<string, unknown> = {}) => ({ id, kind: "agent", what: "Chef", state: "running", seconds: 75, ...more });

describe("WorkList", () => {
  it("lists the person's work with helpers under their turn and cancels a turn", async () => {
    let jobs: Record<string, unknown>[] = [job("t1"), job("h1", { what: "Helper: editor", parent: "t1" }), job("w1", { what: "Waiting", state: "waiting" })];
    const server = fakeServer({
      "GET /api/assistant/work": () => ({ jobs, busy: false }),
      "POST /api/assistant/work/{job}/cancel": () => { jobs = jobs.filter((j) => j.id !== "t1" && j.parent !== "t1"); return { ok: true, message: "" }; },
    });
    render(<WorkList api={assistantClient()} />);
    expect(await screen.findByText(/Helper: editor/)).toBeTruthy();
    expect(screen.getAllByText(/working 1m 15s/).length).toBe(2);
    expect(screen.getAllByRole("button", { name: /Cancel/ })).toHaveLength(2);        // (a helper is cancelled with its turn, not on its own)
    await userEvent.click(screen.getByRole("button", { name: "Cancel Chef" }));
    expect(server.calls("POST /api/assistant/work/{job}/cancel")[0].params.job).toBe("t1");
    expect(await screen.findByText(/waiting its turn/)).toBeTruthy();
    expect(screen.queryByText(/Helper: editor/)).toBeNull();
    expect(server.unknown).toEqual([]);
  });

  it("shows nothing when nothing is running", async () => {
    const server = fakeServer({ "GET /api/assistant/work": () => ({ jobs: [], busy: true }) });
    const { container } = render(<WorkList api={assistantClient()} />);
    await new Promise((r) => setTimeout(r, 50));
    expect(server.calls("GET /api/assistant/work").length).toBeGreaterThan(0);
    expect(container.textContent).toBe("");
  });

  it("puts each helper right after its own turn", () => {
    const list = ordered([job("h1", { parent: "t1" }), job("t2"), job("t1"), job("h2", { parent: "t2" })] as never);
    expect(list.map((x) => x.job.id)).toEqual(["t2", "h2", "t1", "h1"]);
  });
});
