import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeServer } from "../app-server/testing";
import { GitHubSignIn } from "./GitHubSignIn";
import { SharePanel } from "./SharePanel";
import { nextStep } from "./useSharing";

afterEach(cleanup);
const status = { address: "git@host:a/b.git", unsaved: 1, unsent: 0, incoming: 0, who: [], reachable: true, send_after_saving: false };

describe("SharePanel", () => {
  it("shows both sides of a clash and sends what was chosen", async () => {
    const server = fakeServer({
      "GET /api/sharing/github": () => ({ available: false, signed_in: false, login: "" }),
      "GET /api/sharing": () => status,
      "POST /api/sharing/send": () => ({ status, changed: false, sent: false, theirs: "abc", clashes: [{ file: "story.md", mine: "My start", theirs: "Their start", binary: false, mine_deleted: false, theirs_deleted: false }] }),
      "POST /api/sharing/resolve": () => ({ status: { ...status, unsaved: 0 }, changed: true, sent: true, theirs: "abc", clashes: [] }),
    });
    const onChanged = vi.fn();
    render(<SharePanel id="kite" noun="film" onChanged={onChanged} />);
    await userEvent.click(await screen.findByRole("button", { name: "Send my work" }));
    expect(await screen.findByText("Their start")).toBeTruthy();
    const keep = screen.getByRole("button", { name: "Keep what I chose" }) as HTMLButtonElement;
    expect(keep.disabled).toBe(true); // every clash needs a choice
    await userEvent.click(screen.getByLabelText("Keep theirs"));
    await userEvent.click(keep);
    expect(server.calls("POST /api/sharing/resolve")[0].body).toEqual({ theirs: "abc", choices: { "story.md": { keep: "theirs" } }, send: true });
    expect(await screen.findByText("Sent.")).toBeTruthy();
    expect(onChanged).toHaveBeenCalled();
  });

  it("shows what is saved but not sent, and turns Send after saving on and off", async () => {
    let on = false;
    const server = fakeServer({
      "GET /api/sharing/github": () => ({ available: false, signed_in: false, login: "" }),
      "GET /api/sharing": () => ({ ...status, unsaved: 0, unsent: 3, send_after_saving: on }),
      "POST /api/sharing/settings": (req: { body?: { send_after_saving: boolean } }) => {
        on = !!req.body?.send_after_saving;
        return { ...status, unsent: 3, send_after_saving: on };
      },
    });
    render(<SharePanel id="kite" noun="film" />);
    expect(await screen.findByText("3 saved changes not sent")).toBeTruthy();
    const sw = (await screen.findByRole("switch", { name: /Send after saving/ })) as HTMLInputElement;
    expect(sw.checked).toBe(false);
    expect(screen.getByText(/the save still happens/)).toBeTruthy();
    await userEvent.click(sw);
    expect(server.calls("POST /api/sharing/settings")[0].body).toEqual({ send_after_saving: true });
    await vi.waitFor(() => expect((screen.getByRole("switch") as HTMLInputElement).checked).toBe(true));
  });

  it("tells the person what happened and offers the one next step", () => {
    const step = (over: object) => nextStep({ ...status, unsaved: 0, ...over }, "film");
    expect(step({})).toMatchObject({ say: "You're up to date.", act: null });
    expect(step({ incoming: 2, who: ["Ben"] })).toMatchObject({ say: "Ben sent 2 changes.", act: "get" });
    expect(step({ incoming: 1, who: ["Ben"], unsaved: 3 }).act).toBe("both");
    expect(step({ unsent: 1 }).act).toBe("send");
    expect(step({ address: "" }).act).toBe("share");
    expect(step({ reachable: false }).act).toBeNull();
  });
});

describe("GitHubSignIn", () => {
  afterEach(cleanup);

  it("shows the code to type, and says who is signed in once approved", async () => {
    let approved = false;
    fakeServer({
      "GET /api/sharing/github": () => ({ available: true, signed_in: false, login: "" }),
      "POST /api/sharing/github/start": () => ({ code: "AB12-CD34", address: "https://github.com/login/device", interval: 0 }),
      "POST /api/sharing/github/poll": () => ({ available: true, signed_in: approved, login: approved ? "ann" : "" }),
    });
    render(<GitHubSignIn />);
    await userEvent.click(await screen.findByRole("button", { name: "Sign in to GitHub" }));
    expect(screen.getByText("AB12-CD34")).toBeTruthy();
    approved = true;
    expect(await screen.findByText(/Signed in to GitHub as ann/, {}, { timeout: 4000 })).toBeTruthy();
  });
});
