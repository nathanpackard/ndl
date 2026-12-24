// contexts toolkit, web side: the bar's contract, with a pretend server.
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { fakeServer } from "../app-server/testing";
import { CollabBar } from "./CollabBar";

afterEach(cleanup);
const status = (over = {}) => ({ main: "main", mine: "dev/ann", on_my_branch: true, unpublished: 0, behind: 0, people: {}, ...over });

describe("CollabBar", () => {
  it("offers to start a copy of one's own", async () => {
    let joined = false;
    const server = fakeServer({
      "GET /api/collab": () => (joined ? status() : status({ mine: null, main: null })),
      "POST /api/collab/join": () => { joined = true; return status(); },
    });
    render(<CollabBar published="the book" />);
    await userEvent.click(await screen.findByRole("button", { name: "Start my copy" }));
    expect(server.calls("POST /api/collab/join")).toHaveLength(1);
    expect(await screen.findByText("dev/ann")).toBeTruthy();
  });

  it("shows where the person stands, catches up and publishes", async () => {
    let s = status({ unpublished: 2, behind: 1 });
    const server = fakeServer({
      "GET /api/collab": () => s,
      "POST /api/collab/catch-up": () => { s = { ...s, behind: 0 }; return { ok: true, message: "Up to date with everything published.", commit: null }; },
      "POST /api/collab/publish": () => { s = { ...s, unpublished: 0 }; return { ok: true, message: "Published abc12345.", commit: "abc12345" }; },
    });
    render(<CollabBar published="the book" />);
    expect(await screen.findByText(/2 not published yet/)).toBeTruthy();
    expect(screen.getByText(/1 new from others/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Catch up" }));
    expect(await screen.findByText(/Up to date/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Publish into the book" }));
    expect(await screen.findByText("Published abc12345.")).toBeTruthy();
    expect(server.calls("POST /api/collab/publish")).toHaveLength(1);
  });

  it("says plainly when a publish can't happen", async () => {
    fakeServer({
      "GET /api/collab": () => status({ unpublished: 1 }),
      "POST /api/collab/publish": () => ({ ok: false, message: "Not published: what's been published clashes with your changes.", commit: null }),
    });
    render(<CollabBar />);
    await userEvent.click(await screen.findByRole("button", { name: /Publish into/ }));
    expect(await screen.findByText(/clashes with your changes/)).toBeTruthy();
  });
});
