import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeServer } from "../app-server/testing";
import { MediaStudio } from "./MediaStudio";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const PICS = { model: "pics", kinds: ["image"], prompt_needed: true, prompt_max: 200, limits: { width: [64, 1024], style: ["plain", "bold"] }, lists: [], inputs: {}, terms: "" };
const MIX = { model: "mix", kinds: ["assemble"], prompt_needed: false, prompt_max: 200, limits: { volume: [0, 4], start: [0, 100] }, lists: ["volume", "start"],
  inputs: { video: 1, audio: [1, 8] }, terms: "Sound laid over a video." };
const all = ["delete", "stop", "upload"];
const overview = (models: unknown[] = [PICS], can: string[] = all) => ({ models, can, used: 3145728, most: 20971520 });
const job = (state: string, extra = {}) => ({ id: "a".repeat(32), state, progress: 0.4, message: "", kind: "image", model: "pics", made: 1, seconds: 0, has_result: state === "done", ...extra });
const file = (id: string, kind: string, source = "job") => ({ id: id.repeat(32), kind, bytes: 10, source, made: 1 });

describe("media studio", () => {
  it("shows nothing when this app has no media service", async () => {
    fakeServer({ "GET /api/media": () => overview([], []) });
    const { container } = render(<MediaStudio />);
    await new Promise((r) => setTimeout(r, 20));
    expect(container.innerHTML).toBe("");
  });

  it("asks for a picture with just what was filled in", async () => {
    const server = fakeServer({
      "GET /api/media": () => overview(), "GET /api/media/jobs": () => ({ jobs: [] }), "GET /api/media/files": () => ({ files: [], used: 0, most: 1 }),
      "POST /api/media/jobs": () => job("queued"),
    });
    render(<MediaStudio />);
    const button = await screen.findByRole("button", { name: "Make it" });
    expect((button as HTMLButtonElement).disabled).toBe(true); // (nothing described yet)
    await userEvent.type(screen.getByLabelText("Description"), "a kite");
    await userEvent.type(screen.getByLabelText(/Width/), "512");
    await userEvent.click(button);
    await waitFor(() => expect(server.calls("POST /api/media/jobs")).toHaveLength(1));
    expect(server.calls("POST /api/media/jobs")[0].body).toEqual({ kind: "image", model: "pics", prompt: "a kite", settings: { width: 512 }, inputs: [] });
  });

  it("says what the host said when it refuses", async () => {
    fakeServer({
      "GET /api/media": () => overview(), "GET /api/media/jobs": () => ({ jobs: [] }), "GET /api/media/files": () => ({ files: [], used: 0, most: 1 }),
      "POST /api/media/jobs": () => ({ status: 400, json: { detail: "width for pics must be a number from 64 to 1024." } }),
    });
    render(<MediaStudio />);
    await userEvent.type(await screen.findByLabelText("Description"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Make it" }));
    expect((await screen.findByRole("alert")).textContent).toBe("width for pics must be a number from 64 to 1024.");
  });

  it("shows a job's progress, can stop it, and offers what it made as an input", async () => {
    let state = "running";
    const server = fakeServer({
      "GET /api/media": () => overview([PICS, { ...PICS, model: "edit", kinds: ["image-edit"], inputs: { image: 1 } }]),
      "GET /api/media/jobs": () => ({ jobs: [job(state)] }), "GET /api/media/files": () => ({ files: [], used: 0, most: 1 }),
      "POST /api/media/jobs/{job_id}/cancel": () => { state = "cancelled"; return job("cancelled"); },
    });
    render(<MediaStudio />);
    expect((await screen.findByLabelText("progress")).getAttribute("value")).toBe("0.4");
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(server.calls("POST /api/media/jobs/{job_id}/cancel")).toHaveLength(1));
    await waitFor(() => expect(screen.queryByText("cancelled")).not.toBeNull());
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("polls while something is working and stops polling when it is done", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let state = "running";
    const server = fakeServer({
      "GET /api/media": () => overview(), "GET /api/media/jobs": () => ({ jobs: [job(state)] }),
      "GET /api/media/files": () => ({ files: [file("f", "image")], used: 0, most: 1 }),
    });
    render(<MediaStudio />);
    await screen.findByLabelText("progress");
    state = "done";
    await vi.advanceTimersByTimeAsync(2100);
    await waitFor(() => expect(screen.queryByText("done")).not.toBeNull());
    const polled = server.calls("GET /api/media/jobs").length;
    await vi.advanceTimersByTimeAsync(6000);
    expect(server.calls("GET /api/media/jobs").length).toBe(polled);
  });

  it("leaves out the controls the creator fixed", async () => {
    fakeServer({
      "GET /api/media": () => overview([MIX], []), "GET /api/media/jobs": () => ({ jobs: [job("running")] }),
      "GET /api/media/files": () => ({ files: [file("v", "video")], used: 0, most: 1 }),
    });
    render(<MediaStudio />);
    await screen.findByLabelText("progress");
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
    expect(screen.queryByText("Bring a file")).toBeNull();
    expect(screen.queryByRole("button", { name: /Delete/ })).toBeNull();
  });

  it("puts a video and sounds together: the video first, and one number for each", async () => {
    const server = fakeServer({
      "GET /api/media": () => overview([MIX]), "GET /api/media/jobs": () => ({ jobs: [] }),
      "GET /api/media/files": () => ({ files: [file("t", "audio", "upload"), file("v", "video")], used: 0, most: 1 }),
      "POST /api/media/jobs": () => job("queued", { kind: "assemble", model: "mix" }),
    });
    render(<MediaStudio />);
    const make = await screen.findByRole("button", { name: "Make it" });
    expect((make as HTMLButtonElement).disabled).toBe(true); // (needs a video and a sound)
    expect(screen.queryByLabelText(/^Volume/)).toBeNull();
    const boxes = await screen.findAllByRole("checkbox");
    await userEvent.click(boxes[0]); // the sound first, then the video: the request still has the video first
    await userEvent.click(boxes[1]);
    expect((make as HTMLButtonElement).disabled).toBe(false);
    await userEvent.type(screen.getByLabelText("Volume, audio 2"), "0.5");
    await userEvent.click(make);
    await waitFor(() => expect(server.calls("POST /api/media/jobs")).toHaveLength(1));
    expect(server.calls("POST /api/media/jobs")[0].body).toEqual({
      kind: "assemble", model: "mix", prompt: "", settings: { volume: [1, 0.5] }, inputs: ["v".repeat(32), "t".repeat(32)],
    });
  });

  it("brings a file in and picks it", async () => {
    const edit = { ...PICS, model: "edit", kinds: ["image-edit"], inputs: { image: 1 } };
    const kept: ReturnType<typeof file>[] = [];
    const server = fakeServer({
      "GET /api/media": () => overview([edit]), "GET /api/media/jobs": () => ({ jobs: [] }), "GET /api/media/files": () => ({ files: kept, used: 0, most: 1 }),
      "POST /api/media/files": () => { kept.push(file("n", "image", "upload")); return kept[0]; },
    });
    render(<MediaStudio />);
    await screen.findByText("Bring a file");
    await userEvent.upload(document.querySelector("input[type=file]") as HTMLInputElement, new File(["{}"], "kite.png", { type: "image/png" })); // ("{}" so the fake server can read the body)
    await waitFor(() => expect(server.calls("POST /api/media/files")).toHaveLength(1));
    await waitFor(() => expect(screen.queryByText("image 1")).not.toBeNull());
  });

  it("plays what was made the way it plays, and deletes it when allowed", async () => {
    const server = fakeServer({
      "GET /api/media": () => overview(), "GET /api/media/jobs": () => ({ jobs: [] }),
      "GET /api/media/files": () => ({ files: [file("a", "image"), file("b", "video"), file("c", "audio", "upload")], used: 3145728, most: 20971520 }),
      "POST /api/media/files/{file_id}/delete": ({ params }) => ({ deleted: params.file_id }),
    });
    const { container } = render(<MediaStudio />);
    await screen.findByText(/3 of 20 MB/);
    expect(container.querySelector("img")!.getAttribute("src")).toContain(`/api/media/files/${"a".repeat(32)}`);
    expect(container.querySelector("video")!.getAttribute("src")).toContain("b".repeat(32));
    expect(container.querySelector("audio")!.getAttribute("src")).toContain("c".repeat(32));
    await userEvent.click(screen.getByRole("button", { name: "Delete this video" }));
    await waitFor(() => expect(server.calls("POST /api/media/files/{file_id}/delete")[0].params.file_id).toBe("b".repeat(32)));
  });

  it("has no voice-copying controls unless the host offers them to this app", async () => {
    fakeServer({ "GET /api/media": () => overview(), "GET /api/media/jobs": () => ({ jobs: [] }), "GET /api/media/files": () => ({ files: [], used: 0, most: 1 }) });
    render(<MediaStudio />);
    await screen.findByRole("button", { name: "Make it" });
    expect(screen.queryByText("Save the voice")).toBeNull();
  });

  it("saves a recording as a named voice only once the person's agreement is ticked, and speaks in it", async () => {
    const CLONE = { ...PICS, model: "clone", kinds: ["speech"], limits: { seed: [0, 100] }, inputs: { audio: 1 } };
    const kept: { id: string; name: string; seconds: number; made: number }[] = [{ id: "v".repeat(32), name: "Ada", seconds: 8, made: 1 }];
    const server = fakeServer({
      "GET /api/media": () => overview([CLONE], [...all, "voices"]), "GET /api/media/jobs": () => ({ jobs: [] }),
      "GET /api/media/files": () => ({ files: [file("r", "audio", "upload")], used: 0, most: 1 }),
      "GET /api/media/voices": () => ({ voices: kept, most: 20 }),
      "POST /api/media/voices": ({ body }) => { kept.push({ id: "w".repeat(32), name: body.name, seconds: 9, made: 2 }); return kept[1]; },
      "POST /api/media/jobs": () => job("queued", { kind: "speech", model: "clone" }),
    });
    render(<MediaStudio />);
    const save = await screen.findByRole("button", { name: "Save the voice" });
    await userEvent.selectOptions(screen.getByLabelText("Recording"), "r".repeat(32));
    await userEvent.type(screen.getByLabelText("Voice name"), "Bea");
    expect((save as HTMLButtonElement).disabled).toBe(true); // (until the person's agreement is ticked)
    await userEvent.click(screen.getByLabelText(/agreed to it being copied/));
    expect((save as HTMLButtonElement).disabled).toBe(false);
    await userEvent.click(save);
    await waitFor(() => expect(server.calls("POST /api/media/voices")[0].body).toEqual({ name: "Bea", source: "r".repeat(32), agreed: true }));
    await screen.findByText("Bea");
    await userEvent.click(screen.getByLabelText("Use the voice Ada"));
    await userEvent.type(screen.getByLabelText("Description"), "Hello there.");
    await userEvent.click(screen.getByRole("button", { name: "Make it" }));
    await waitFor(() => expect(server.calls("POST /api/media/jobs")[0].body).toEqual({
      kind: "speech", model: "clone", prompt: "Hello there.", settings: {}, inputs: ["v".repeat(32)],
    }));
  });

  it("says what the host said about a recording that won't do, and deletes a voice", async () => {
    const CLONE = { ...PICS, model: "clone", kinds: ["speech"], limits: {}, inputs: { audio: 1 } };
    const server = fakeServer({
      "GET /api/media": () => overview([CLONE], [...all, "voices"]), "GET /api/media/jobs": () => ({ jobs: [] }),
      "GET /api/media/files": () => ({ files: [file("r", "audio", "upload")], used: 0, most: 1 }),
      "GET /api/media/voices": () => ({ voices: [{ id: "v".repeat(32), name: "Ada", seconds: 8, made: 1 }], most: 20 }),
      "POST /api/media/voices": () => ({ status: 400, json: { detail: "A voice is copied from 6 to 60 seconds of speech; this is 3." } }),
      "POST /api/media/voices/{voice_id}/delete": ({ params }) => ({ deleted: params.voice_id }),
    });
    render(<MediaStudio />);
    await screen.findByText("Ada");
    await userEvent.selectOptions(screen.getByLabelText("Recording"), "r".repeat(32));
    await userEvent.type(screen.getByLabelText("Voice name"), "Bea");
    await userEvent.click(screen.getByLabelText(/agreed to it being copied/));
    await userEvent.click(screen.getByRole("button", { name: "Save the voice" }));
    expect((await screen.findByRole("alert")).textContent).toBe("A voice is copied from 6 to 60 seconds of speech; this is 3.");
    await userEvent.click(screen.getByRole("button", { name: "Delete the voice Ada" }));
    await waitFor(() => expect(server.calls("POST /api/media/voices/{voice_id}/delete")[0].params.voice_id).toBe("v".repeat(32)));
  });

  it("offers a transcript as text to read", async () => {
    const WORDS = { ...PICS, model: "words", kinds: ["transcribe"], prompt_needed: false, limits: { format: ["text", "subtitles"] }, inputs: { "audio|video": 1 } };
    fakeServer({
      "GET /api/media": () => overview([WORDS]), "GET /api/media/jobs": () => ({ jobs: [] }),
      "GET /api/media/files": () => ({ files: [file("t", "text"), file("a", "audio", "upload")], used: 0, most: 1 }),
    });
    render(<MediaStudio />);
    const link = await screen.findByText("Read it");
    expect(link.getAttribute("href")).toContain("t".repeat(32));
    expect(screen.queryByLabelText("Description")).toBeNull(); // (this model needs no words)
    expect(screen.queryByText("As")).not.toBeNull();
  });
});
