// Apply on the assistant's python action: it runs at once (no editor), the code is shown first, and `second` finds the second image.
import { renderToStaticMarkup } from "react-dom/server";
import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";
import { parseReply } from "@toolkits/ai-assistant/actions";
import { SecondPicker } from "./Dialogs";
import { matchSecond, operations, type Others } from "./operations";

const IMAGES = [{ id: "i2", name: "kernel.png" }, { id: "i3", name: "kernel_big.png" }, { id: "i4", name: "scan.nrrd" }];
const TWO = "result = volume if reference is None else volume + reference";

function setup(open = IMAGES, chosen: string | null = "i4") {
  const run = vi.fn(async () => {});
  const pick = vi.fn(async () => { if (!chosen) throw new Error("No second image was chosen, so nothing ran."); return chosen; });
  const others: Others = { list: () => open, pick };
  const python = operations(run, true, others).find((a) => a.name === "python")!;
  return { run, pick, python };
}

describe("matching the second image", () => {
  it("takes an exact name, even when it is also the start of another", () => {
    expect(matchSecond("kernel.png", IMAGES).id).toBe("i2");
  });
  it("takes a unique prefix", () => {
    expect(matchSecond("scan", IMAGES).id).toBe("i4");
  });
  it("is ambiguous when several start with it, offering just those", () => {
    const found = matchSecond("kernel", IMAGES);
    expect(found.id).toBeUndefined();
    expect(found.candidates.map((i) => i.id)).toEqual(["i2", "i3"]);
  });
  it("offers every other image when it is missing or unknown", () => {
    expect(matchSecond(undefined, IMAGES).candidates).toHaveLength(3);
    const found = matchSecond("nothing", IMAGES);
    expect(found.id).toBeUndefined();
    expect(found.candidates).toHaveLength(3);
    expect(found.why).toContain("nothing");
  });
});

describe("Apply on a python action", () => {
  it("shows the whole program on the card before Apply", () => {
    const { python } = setup();
    const { proposals } = parseReply('```action\n{"do": "python", "title": "blur", "code": "result = volume\\nprint(1)"}\n```', [python]);
    expect(proposals[0].preview).toBe("result = volume\nprint(1)");
    expect(proposals[0].summary).toMatch(/^Run a Python program/);
  });

  it("runs at once with no editor, as a python step", async () => {
    const { python, run, pick } = setup();
    await python.run({ title: "scale", code: "result = volume * 2" });
    expect(run).toHaveBeenCalledWith({ op: "python", title: "scale", code: "result = volume * 2", second: null });
    expect(pick).not.toHaveBeenCalled();
  });

  it("gives the named second image as the reference, with no question", async () => {
    const { python, run, pick } = setup();
    await python.run({ title: "two", code: TWO, second: "scan.nrrd" });
    expect(run).toHaveBeenCalledWith(expect.objectContaining({ op: "python", second: "i4" }));
    expect(pick).not.toHaveBeenCalled();
  });

  it("asks which image when the name is ambiguous or missing, and runs with the one chosen", async () => {
    for (const second of ["kernel", undefined]) {
      const { python, run, pick } = setup(IMAGES, "i3");
      await python.run({ title: "two", code: TWO, second });
      expect(pick).toHaveBeenCalledTimes(1);
      expect(run).toHaveBeenCalledWith(expect.objectContaining({ second: "i3" }));
    }
  });

  it("does not run if the picker is declined", async () => {
    const { python, run } = setup(IMAGES, null);
    await expect(python.run({ title: "two", code: TWO })).rejects.toThrow("nothing ran");
    expect(run).not.toHaveBeenCalled();
  });

  it("says so plainly when no other image is open", async () => {
    const { python, run } = setup([]);
    await expect(python.run({ title: "two", code: TWO, second: "x" })).rejects.toThrow("no other image is open");
    expect(run).not.toHaveBeenCalled();
  });

  it("refuses a program the server's check finds mistakes in, with the plain text, and runs nothing", async () => {
    const run = vi.fn(async () => {});
    const check = vi.fn(async () => ["line 4: ndl.convolved does not exist: did you mean ndl.convolve?", "line 5: `sigma` isn't defined"]);
    const python = operations(run, true, { list: () => IMAGES, pick: async () => "i2", check }).find((a) => a.name === "python")!;
    await expect(python.run({ title: "two", code: TWO })).rejects.toThrow(/wasn't run:\n- line 4: ndl\.convolved does not exist: did you mean ndl\.convolve\?\n- line 5: `sigma`/);
    expect(run).not.toHaveBeenCalled();
    check.mockResolvedValue([]);
    await python.run({ title: "two", code: TWO, second: "scan.nrrd" });
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("lets the server's shape errors through unchanged", async () => {
    const run = vi.fn(async () => { throw new Error("The second image has 3 axes; this one has 2"); });
    const python = operations(run, true, { list: () => IMAGES, pick: async () => "i2" }).find((a) => a.name === "python")!;
    await expect(python.run({ title: "two", code: TWO, second: "scan.nrrd" })).rejects.toThrow("3 axes");
  });
});

describe("the inline picker", () => {
  it("lists the images as buttons, not a dialog, and reports the choice or a cancel", () => {
    const done = vi.fn();
    const props = { title: "two", why: "Which image is the second one?", options: IMAGES, done };
    const html = renderToStaticMarkup(<SecondPicker {...props} />);
    expect(html).not.toContain("modal");
    for (const text of ["Which image is the second one?", "kernel.png", "kernel_big.png", "scan.nrrd", "Cancel"]) expect(html).toContain(text);
    // press the buttons by calling their handlers
    const buttons = ((SecondPicker(props) as ReactElement<{ children: unknown[] }>).props.children as unknown[]).flat() as ReactElement<{ onClick: () => void; children: string }>[];
    buttons.filter((b) => b && typeof b === "object" && "props" in b && b.props.onClick).forEach((b) => {
      done.mockClear();
      b.props.onClick();
      expect(done).toHaveBeenCalledWith(b.props.children === "Cancel" ? null : IMAGES.find((i) => i.name === b.props.children)!.id);
    });
  });
});
