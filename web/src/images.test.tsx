// The list of open images, the "which image is the second one?" dialog, and making an image from words (with a pretend host: no model runs).
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "./api/schema";
import { SecondImageDialog, SeveralDialog } from "./Dialogs";
import { editProblem, shapeWords, volumeProblem, kindOf, modelsFor, otherImages, sizeOf, type ImageEntry } from "./images";
import { cancel, finished, lookAt, nameFromWords, readOverview, startMaking, takeResult } from "./making";
import { MediaDialog } from "./MediaDialog";
import { depthImageAction, editPictureAction, layersFrom, make3dAction, makePictureAction, voxelsFrom } from "./mediaActions";
import { ImagesPane } from "./Panes";
import { instructions, parseReply } from "@toolkits/ai-assistant/actions";

type Info = components["schemas"]["VolumeInfo"];
const image = (id: string, name: string, extra: Partial<ImageEntry> = {}): ImageEntry => ({ id, name, shape: [64, 64], dtype: "uint8", bytes: 4096, color: false, current: false, revision: 1, undo: false, ...extra });
const IMAGES = [image("i1", "ball.png", { current: true }), image("i2", "scan.nrrd", { shape: [10, 64, 64], dtype: "int16", bytes: 81920 })];
const info = { id: "i1", name: "ball.png", history: ["opened ball.png", "Gaussian blur"], undo: true } as Info;
const noop = () => {};

describe("the list of images", () => {
  const pane = (images = IMAGES, current = "i1") => renderToStaticMarkup(<ImagesPane info={info} images={images} current={current} busy={false} act={noop} rename={noop} post={noop} />);

  it("lists each image with its name, shape and type, and size", () => {
    const html = pane();
    for (const text of ["ball.png", "scan.nrrd", "64×64 · uint8", "10×64×64 · int16", "4.0 KB", "80 KB"]) expect(html).toContain(text);
  });

  it("marks the current image and offers 'make current' only on the others", () => {
    const html = pane();
    expect(html.match(/aria-current="true"/g)).toHaveLength(1);
    expect(html.match(/make current/g)).toHaveLength(2);
    expect(html.match(/disabled=""[^>]*>make current/g)).toHaveLength(1); // the current one's is off
  });

  it("offers rename, duplicate and close for each", () => {
    const html = pane();
    for (const word of ["rename", "duplicate", "close"]) expect(html.match(new RegExp(`>${word}<`, "g"))).toHaveLength(2);
  });

  it("does not offer to close the only open image", () => {
    expect(pane([IMAGES[0]]).match(/disabled=""[^>]*>close/g)).toHaveLength(1);
  });

  it("has no 'second image' section any more", () => {
    expect(pane()).not.toMatch(/second image/i);
  });

  it("keeps the current image's history and undo", () => {
    const html = pane();
    expect(html).toContain("Gaussian blur");
    expect(html).toContain(">Undo<");
  });
});

describe("which image is the second one", () => {
  it("lists the open images but the current one", () => {
    expect(otherImages(IMAGES, "i1").map((i) => i.id)).toEqual(["i2"]);
    const html = renderToStaticMarkup(<SecondImageDialog op="lucas_kanade_flow" images={IMAGES} current="i1" go={noop} close={noop} />);
    expect(html).toContain("Which image is the second one?");
    expect(html).toContain("scan.nrrd (10×64×64 · int16)");
    expect(html).not.toContain("<option value=\"i1\"");
  });

  it("says plainly that a second image has to be opened first", () => {
    const html = renderToStaticMarkup(<SecondImageDialog op="sift_flow" images={[IMAGES[0]]} current="i1" go={noop} close={noop} />);
    expect(html).toContain("Only one image is open");
  });
});

describe("several files at once", () => {
  it("asks whether they are slices of one scan or separate images", () => {
    const html = renderToStaticMarkup(<SeveralDialog names={["a.png", "b.png"]} go={noop} close={noop} />);
    expect(html).toContain("One stack");
    expect(html).toContain("Separate images");
    expect(html).toContain("Open 2 files");
  });
});

describe("what can be edited with words", () => {
  it("accepts an 8-bit gray or color picture", () => {
    expect(editProblem(image("a", "a"))).toBeNull();
    expect(editProblem(image("a", "a", { shape: [64, 64, 3], color: true }))).toBeNull();
  });

  it("says why a 16-bit image, a stack or a volume can't", () => {
    expect(editProblem(image("a", "a", { dtype: "int16" }))).toMatch(/8-bit.*int16/);
    expect(editProblem(image("a", "a", { shape: [10, 64, 64] }))).toMatch(/flat picture.*10×64×64/);
    expect(editProblem(undefined)).toMatch(/no image/);
  });

  it("helpers", () => {
    expect(kindOf(image("a", "a", { color: true }))).toBe("64×64 · uint8 · color");
    expect(sizeOf(10)).toBe("10 B");
    expect(sizeOf(5 * 1024 ** 2)).toBe("5.0 MB");
    expect(modelsFor([{ kinds: ["video"] }, { kinds: ["image", "image-edit"] }], "image-edit")).toHaveLength(1);
    expect(modelsFor(undefined, "image")).toEqual([]);
  });
});

describe("the dialog for making an image from words", () => {
  const MODELS = [
    { model: "pics", kinds: ["image", "image-edit"], prompt_needed: true, prompt_max: 200 },
    { model: "clips", kinds: ["video"], prompt_needed: true, prompt_max: 200 },
  ];
  const show = (kind: "image" | "image-edit", overview: Parameters<typeof MediaDialog>[0]["overview"], current = IMAGES[0]) =>
    renderToStaticMarkup(<MediaDialog kind={kind} overview={overview} image={current} start={async () => {}} close={noop} />);

  it("offers the models the host has for this kind, and a place for the words", () => {
    const html = show("image", { models: MODELS, can: ["upload", "stop"] });
    expect(html).toContain(">pics</option>");
    expect(html).not.toContain("clips");
    expect(html).toContain("<textarea");
  });

  it("says plainly when there are no image models on this computer", () => {
    expect(show("image", { models: [MODELS[1]], can: [] })).toContain("There are no image models on this computer.");
    expect(show("image", { models: [], can: [] })).toContain("There are no image models on this computer.");
    expect(show("image", "off")).toContain("There is no media service here");
  });

  it("waits while the host is asked", () => {
    expect(show("image", null)).toContain("Asking this computer");
  });

  it("says plainly why the current image can't be edited", () => {
    const html = show("image-edit", { models: MODELS, can: ["upload"] }, image("i1", "scan", { dtype: "int16" }));
    expect(html).toContain("Only 8-bit pictures can be edited with words");
    expect(html).not.toContain("<textarea");
  });

  it("edits an 8-bit picture, and needs the app to be allowed to send it", () => {
    expect(show("image-edit", { models: MODELS, can: ["upload"] })).toContain("<textarea");
    expect(show("image-edit", { models: MODELS, can: ["stop"] })).toContain("allowed to send a picture");
  });
});

describe("the job", () => {
  const calls: { url: string; init?: RequestInit }[] = [];
  // fetch is called with a plain URL by the page and with a Request by the typed client: both are noted the same way
  const pretend = (answers: Record<string, () => Response>) =>
    vi.stubGlobal("fetch", async (input: string | Request, init?: RequestInit) => {
      let url = input as string;
      if (typeof input !== "string") {
        const u = new URL(input.url);
        url = u.pathname + u.search;
        init = { method: input.method, headers: Object.fromEntries(input.headers.entries()), body: input.body ? await input.clone().text() : undefined };
      }
      calls.push({ url, init });
      const key = Object.keys(answers).find((k) => url.startsWith(k));
      return key ? answers[key]() : new Response("{}", { status: 404 });
    });
  const json = (body: unknown, status = 200) => () => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  afterEach(() => {
    calls.length = 0;
    vi.unstubAllGlobals();
  });

  it("asks for a picture from words, without sending any file", async () => {
    pretend({ "/api/media/jobs": json({ id: "j1", state: "queued" }) });
    const job = await startMaking({ kind: "image", model: "pics", prompt: "a cat" });
    expect(job.id).toBe("j1");
    expect(calls).toHaveLength(1);
    expect(JSON.parse(String(calls[0].init?.body))).toMatchObject({ kind: "image", model: "pics", prompt: "a cat", inputs: [] });
  });

  it("edits by sending the current image as a PNG first, then asking with its id", async () => {
    pretend({
      "/api/volume/export?format=png": () => new Response(new Uint8Array([137, 80, 78, 71]), { headers: { "content-type": "application/octet-stream" } }),
      "/api/media/files": json({ id: "f1" }),
      "/api/media/jobs": json({ id: "j2", state: "queued" }),
    });
    await startMaking({ kind: "image-edit", model: "pics", prompt: "stormy sky" });
    expect(calls.map((c) => c.url)).toEqual(["/api/volume/export?format=png", "/api/media/files", "/api/media/jobs"]);
    expect((calls[1].init?.headers as Record<string, string>)["content-type"]).toBe("image/png");
    expect(JSON.parse(String(calls[2].init?.body)).inputs).toEqual(["f1"]);
  });

  it("reads what the host has, or says there is no media service", async () => {
    pretend({ "/api/media": json({ models: [], can: ["upload"] }) });
    expect(await readOverview()).toEqual({ models: [], can: ["upload"] });
    pretend({ "/api/media": json({ detail: "There is no media service here." }, 503) });
    expect(await readOverview()).toBe("off");
  });

  it("passes on what the server said when it refuses", async () => {
    pretend({ "/api/media/jobs": json({ detail: "That kind of thing isn't offered here." }, 403) });
    await expect(startMaking({ kind: "image", model: "pics", prompt: "x" })).rejects.toThrow("isn't offered here");
  });

  it("looks at a job, cancels it, and knows when it is over", async () => {
    pretend({ "/api/media/jobs/j1/cancel": json({ id: "j1", state: "cancelled" }), "/api/media/jobs/j1": json({ id: "j1", state: "running", progress: 0.4 }) });
    const job = await lookAt("j1");
    expect(job.progress).toBe(0.4);
    expect(finished(job)).toBe(false);
    const stopped = await cancel("j1");
    expect(calls[1].init?.method).toBe("POST");
    expect(finished(stopped)).toBe(true);
  });

  it("opens the result as a new image named for the words", async () => {
    pretend({
      "/api/media/files/j1": () => new Response(new Uint8Array([1, 2, 3]), { headers: { "content-type": "image/png" } }),
      "/api/volume/load": json({ id: "i3" }),
    });
    const name = await takeResult({ id: "j1", state: "done" } as never, "a lighthouse   on a cliff");
    expect(name).toBe("a lighthouse on a cliff.png");
    expect(calls[1].url).toBe("/api/volume/load?name=a+lighthouse+on+a+cliff.png");
    expect(calls[1].init?.method).toBe("POST");
  });

  it("says so when the result isn't a picture ndl opens", async () => {
    pretend({ "/api/media/files/j1": () => new Response("x", { headers: { "content-type": "video/mp4" } }) });
    await expect(takeResult({ id: "j1", state: "done" } as never, "x")).rejects.toThrow("video/mp4");
    expect(nameFromWords("  ")).toBe("image.png");
  });

  it("sends the open picture as the input with the settings, and opens the .npy result as a new image named for the picture", async () => {
    pretend({
      "/api/volume/export?format=png": () => new Response(new Uint8Array([137, 80]), { headers: { "content-type": "application/octet-stream" } }),
      "/api/media/files": json({ id: "f1" }),
      "/api/media/jobs": json({ id: "j3", state: "queued" }),
    });
    await startMaking({ kind: "image-volume", model: "depth3", prompt: "", settings: { depth_layers: 64, thickness: 1 }, name: "robot 3d" });
    expect(calls.map((c) => c.url)).toEqual(["/api/volume/export?format=png", "/api/media/files", "/api/media/jobs"]);
    expect(JSON.parse(String(calls[2].init?.body))).toMatchObject({ kind: "image-volume", inputs: ["f1"], settings: { depth_layers: 64, thickness: 1 } });
    calls.length = 0;
    pretend({
      "/api/media/files/j3": () => new Response(new Uint8Array([1]), { headers: { "content-type": "application/x-npy" } }),
      "/api/volume/load": json({ id: "i4" }),
    });
    expect(await takeResult({ id: "j3", state: "done" } as never, "", "robot 3d")).toBe("robot 3d.npy");
    expect(calls[1].url).toBe("/api/volume/load?name=robot+3d.npy");
  });
});

describe("who may make pictures", () => {
  const overview = () => ({ models: [{ model: "pics", kinds: ["image", "image-edit"] }], can: ["upload"] }) as never;
  it("the assistant says why not instead of proposing a picture the host would refuse", async () => {
    const make = makePictureAction(async () => {}, overview, () => "Sign in to make pictures.");
    expect(String(make.describe?.({ words: "a dog" }))).toContain("Sign in to make pictures.");
    await expect(make.run({ words: "a dog" })).rejects.toThrow("Sign in");
    const edit = editPictureAction(async () => {}, overview, () => "Sign in to make pictures.", () => undefined);
    await expect(edit.run({ words: "x" })).rejects.toThrow("Sign in");
  });

  it("doesn't claim there are no models while it is still asking", () => {
    const make = makePictureAction(async () => {}, () => null);
    expect(String(make.describe?.({ words: "a dog" }))).toContain("Still asking");
  });

  it("proposes the picture when nothing says no", () => {
    const make = makePictureAction(async () => {}, overview, () => "");
    expect(String(make.describe?.({ words: "a dog" }))).toContain("Make a new picture");
  });
});

describe("making a flat picture 3D", () => {
  const flat = { shape: [64, 80, 3], dtype: "uint8", color: true, name: "robot.png" };
  const overview = () => ({ models: [{ model: "pics", kinds: ["image"] }, { model: "from-depth", kinds: ["image-volume"], inputs: { image: 2 } }, { model: "depth3", kinds: ["image-volume"], inputs: { image: 1 } }], can: ["upload"] }) as never;

  it("describes what it will do and runs the job on the one-picture depth model, with the layers and thickness", async () => {
    const calls: unknown[] = [];
    const act = make3dAction(async (w) => void calls.push(w), overview, () => "", () => flat);
    expect(String(act.describe?.({ method: "relief", layers: "detailed 128", thickness: "2" }))).toMatch(/robot\.png.*128 depth layers, thickness 2.*depth3/);
    expect(String(act.describe?.({ method: "relief" }))).toMatch(/Relief \(3D from one picture\).*64 depth layers, solid/);
    expect(String(act.describe?.({ method: "relief", fill: "surface" }))).toMatch(/64 depth layers, surface/);
    expect(act.describe?.({ method: "relief", fill: "hollow" })).toBeInstanceOf(Error);
    await act.run({ method: "relief" });
    await act.run({ method: "relief", layers: "quick 32", thickness: "3" });
    await act.run({ method: "relief", fill: "surface" });
    expect(calls).toEqual([
      { kind: "image-volume", model: "depth3", prompt: "", settings: { depth_layers: 64, thickness: 64 }, name: "robot relief" },
      { kind: "image-volume", model: "depth3", prompt: "", settings: { depth_layers: 32, thickness: 3 }, name: "robot relief" },
      { kind: "image-volume", model: "depth3", prompt: "", settings: { depth_layers: 64, thickness: 1 }, name: "robot relief" },
    ]);
  });

  it("refuses a picture that already has depth, in plain words, when proposed and when run", async () => {
    const volume = { ...flat, shape: [10, 64, 80], color: false };
    const act = make3dAction(async () => {}, overview, () => "", () => volume);
    expect(String(act.describe?.({ method: "relief" }))).toContain("This image already has 3 spatial axes; it needs to be a flat picture");
    await expect(act.run({ method: "relief" })).rejects.toThrow("already has 3 spatial axes");
    const coloured = { ...flat, shape: [10, 64, 80, 3] };
    await expect(make3dAction(async () => {}, overview, () => "", () => coloured).run({})).rejects.toThrow("already has 3 spatial axes");
    expect(volumeProblem({ shape: [64, 80], dtype: "uint8", color: false })).toBeNull();
    expect(volumeProblem(undefined)).toMatch(/no image/);
  });

  it("says why not for sign-in, no models, and still asking", async () => {
    expect(String(make3dAction(async () => {}, overview, () => "Sign in.", () => flat).describe?.({}))).toContain("Sign in.");
    expect(String(make3dAction(async () => {}, () => null, () => "", () => flat).describe?.({}))).toContain("Still asking");
    const none = () => ({ models: [{ model: "pics", kinds: ["image"] }], can: [] }) as never;
    expect(String(make3dAction(async () => {}, none, () => "", () => flat).describe?.({ method: "relief" }))).toContain("no depth model");
    await expect(make3dAction(async () => {}, none, () => "", () => flat).run({ method: "relief" })).rejects.toThrow("no depth model");
  });

  it("reads the named layer choices and refuses nonsense", () => {
    expect([layersFrom(""), layersFrom("quick 32"), layersFrom("Normal"), layersFrom("detailed 128"), layersFrom(16)]).toEqual([64, 32, 64, 128, 16]);
    expect(() => layersFrom("lots")).toThrow("quick 32");
    expect(() => layersFrom(5000)).toThrow("quick 32");
  });

  const withModel = () => ({ models: [{ model: "trellis-2", kinds: ["image-3d"], inputs: { image: 1 } }, { model: "depth3", kinds: ["image-volume", "image-depth"], inputs: { image: 1 } }], can: ["upload"] }) as never;
  const reliefOnly = () => ({ models: [{ model: "depth3", kinds: ["image-volume", "image-depth"], inputs: { image: 1 } }], can: ["upload"] }) as never;

  it("defaults to the real 3D model, and the card says what that means", () => {
    const act = make3dAction(async () => {}, withModel, () => "", () => flat);
    const card = String(act.describe?.({}));
    expect(card).toContain("a real 3D model: it guesses the hidden sides");
    expect(card).toContain("256 voxels");
    expect(card).toContain("filled inside");
    expect(String(act.describe?.({ voxels: "normal", solid: "no" }))).toMatch(/128 voxels.*a hollow shell/);
    expect(card).toContain("loads a large model and takes a few minutes");
    expect(card).toContain("trellis-2");
    expect(String(act.describe?.({ method: "model", voxels: "detailed 256", solid: "yes", resolution: "1024" }))).toMatch(/256 voxels.*filled inside.*resolution 1024/);
    const relief = String(act.describe?.({ method: "relief" }));
    expect(relief).toContain("Relief (3D from one picture)");
    expect(relief).not.toContain("guesses the hidden sides");
    expect(act.describe?.({ method: "banana" })).toBeInstanceOf(Error);
  });

  it("runs the model with named voxel choices, solid and a numeric resolution only when given", async () => {
    const calls: unknown[] = [];
    const act = make3dAction(async (w) => void calls.push(w), withModel, () => "", () => flat);
    await act.run({});
    await act.run({ voxels: "quick 64", solid: "yes" });
    await act.run({ voxels: "detailed", solid: "no", resolution: 1024 });
    expect(calls).toEqual([
      { kind: "image-3d", model: "trellis-2", prompt: "", settings: { voxels: 256, solid: 1 }, name: "robot 3d" },
      { kind: "image-3d", model: "trellis-2", prompt: "", settings: { voxels: 64, solid: 1 }, name: "robot 3d" },
      { kind: "image-3d", model: "trellis-2", prompt: "", settings: { voxels: 256, solid: 0, resolution: 1024 }, name: "robot 3d" },
    ]);
    expect([voxelsFrom(""), voxelsFrom("Normal"), voxelsFrom("detailed 256"), voxelsFrom(96)]).toEqual([256, 128, 256, 96]);
    expect(() => voxelsFrom("huge")).toThrow("quick 64");
    expect(() => voxelsFrom(1000)).toThrow("quick 64");
    expect(act.describe?.({ solid: "maybe" })).toBeInstanceOf(Error);
    expect(act.describe?.({ resolution: "100" })).toBeInstanceOf(Error);
  });

  it("says plainly there is no real 3D model and offers the relief, never falling back silently", async () => {
    const calls: unknown[] = [];
    const act = make3dAction(async (w) => void calls.push(w), reliefOnly, () => "", () => flat);
    const said = act.describe?.({}) as Error;
    expect(said).toBeInstanceOf(Error);
    expect(said.message).toContain("no real 3D model");
    expect(said.message).toContain("Relief (3D from one picture)");
    expect(said.message).toContain("method relief");
    await expect(act.run({})).rejects.toThrow("no real 3D model");
    expect(calls).toEqual([]);
    expect(String(act.describe?.({ method: "relief" }))).toContain("Relief (3D from one picture)");
    await act.run({ method: "relief" });
    expect(calls).toHaveLength(1);
    expect((calls[0] as { kind: string }).kind).toBe("image-volume");
  });

  it("says why not for the model path too: sign-in, still asking, a flat picture needed", async () => {
    expect(String(make3dAction(async () => {}, withModel, () => "Sign in.", () => flat).describe?.({}))).toContain("Sign in.");
    expect(String(make3dAction(async () => {}, () => null, () => "", () => flat).describe?.({}))).toContain("Still asking");
    await expect(make3dAction(async () => {}, () => null, () => "", () => flat).run({})).rejects.toThrow("Still asking");
    await expect(make3dAction(async () => {}, withModel, () => "", () => ({ ...flat, shape: [10, 64, 80], color: false })).run({})).rejects.toThrow("already has 3 spatial axes");
  });
});

describe("making a depth image", () => {
  const flat = { shape: [64, 80, 3], dtype: "uint8", color: true, name: "robot.png" };
  const withDepth = () => ({ models: [{ model: "pics", kinds: ["image"] }, { model: "two", kinds: ["image-depth"], inputs: { image: 2 } }, { model: "depth3", kinds: ["image-depth"], inputs: { image: 1 } }], can: ["upload"] }) as never;

  it("describes and runs an image-depth job on the one-picture model, named after the picture", async () => {
    const calls: unknown[] = [];
    const act = depthImageAction(async (w) => void calls.push(w), withDepth, () => "", () => flat);
    expect(act.name).toBe("depth-image");
    expect(String(act.describe?.({}))).toMatch(/depth image of "robot\.png".*grey picture of distance.*depth3/);
    await act.run({});
    expect(calls).toEqual([{ kind: "image-depth", model: "depth3", prompt: "", name: "robot depth" }]);
  });

  it("says why not: sign-in, still asking, no depth model, a picture that is already a volume", async () => {
    expect(String(depthImageAction(async () => {}, withDepth, () => "Sign in.", () => flat).describe?.({}))).toContain("Sign in.");
    expect(String(depthImageAction(async () => {}, () => null, () => "", () => flat).describe?.({}))).toContain("Still asking");
    const none = () => ({ models: [{ model: "pics", kinds: ["image"] }], can: [] }) as never;
    expect(String(depthImageAction(async () => {}, none, () => "", () => flat).describe?.({}))).toContain("no depth model that can make a depth image");
    await expect(depthImageAction(async () => {}, none, () => "", () => flat).run({})).rejects.toThrow("no depth model");
    const volume = { ...flat, shape: [10, 64, 80], color: false };
    const said = String(depthImageAction(async () => {}, withDepth, () => "", () => volume).describe?.({}));
    expect(said).toContain("has 3 spatial axes");
    expect(said).not.toContain("make 3D");
    expect(String(depthImageAction(async () => {}, withDepth, () => "", () => undefined).describe?.({}))).toContain("no image open");
  });
});

describe("how the model is told what an image is", () => {
  it("says flat picture or volume from the real shape; colour is not an axis of space", () => {
    expect(shapeWords({ shape: [64, 80, 3], color: true })).toBe("flat picture (2 spatial axes, colour)");
    expect(shapeWords({ shape: [64, 80], color: false })).toBe("flat picture (2 spatial axes, grey)");
    expect(shapeWords({ shape: [10, 64, 80], color: false })).toBe("volume (3 spatial axes, grey)");
    expect(shapeWords({ shape: [10, 64, 80, 3], color: true })).toBe("volume (3 spatial axes, colour)");
  });
});

describe("what the assistant is told it can propose", () => {
  const pics = () => ({ models: [{ model: "pics", kinds: ["image", "image-edit"] }], can: ["upload"] }) as never;
  it("lists make-picture with the block to write, whatever the models overview says, and the exact reply becomes a proposal", () => {
    for (const overview of [pics, () => null, () => "off" as const]) {
      const actions = [makePictureAction(async () => {}, overview, () => ""), editPictureAction(async () => {}, overview, () => "", () => undefined)];
      const told = instructions(actions);
      expect(told).toContain("- make-picture:");
      expect(told).toContain('"words"');
      expect(told).toContain("```action");
    }
    const make = makePictureAction(async () => {}, pics, () => "");
    const reply = parseReply('I will make that.\n```action\n{"do": "make-picture", "words": "a robot, photograph"}\n```', [make]);
    expect(reply.problems).toEqual([]);
    expect(reply.proposals.map((p) => p.action.name)).toEqual(["make-picture"]);
  });

  it("a proposal made before the models are known says to ask again, rather than vanishing", () => {
    const make = makePictureAction(async () => {}, () => null, () => "");
    const reply = parseReply('```action\n{"do": "make-picture", "words": "a robot"}\n```', [make]);
    expect(reply.problems[0]).toContain("Still asking");
  });
});
