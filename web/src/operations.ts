// The operations the person and the assistant can ask for. The limits match server/workspace.py's.
import type { Action } from "@toolkits/ai-assistant/actions";
import type { components } from "./api/schema";

export type Step = components["schemas"]["Step"];

type Range = [min: number, max: number, usual: number];

const number = (name: string, value: unknown, [min, max, usual]: Range, whole = false): number => {
  if (value === undefined) return usual;
  const n = Number(value);
  if (!Number.isFinite(n) || n < min || n > max || (whole && !Number.isInteger(n)))
    throw new Error(`${name} must be ${whole ? "a whole number " : ""}from ${min} to ${max}.`);
  return n;
};

/** The program in a proposal: one string, or its lines. */
const program = (code: unknown): string => {
  const text = Array.isArray(code) ? code.join("\n") : code;
  if (typeof text !== "string" || !text.trim() || text.length > 20000) throw new Error("There's no code to run.");
  return text;
};

/** The other open images, as the assistant's `second` can name them (the names in the side panel). */
export interface Others {
  /** The open images other than the current one. */
  list: () => { id: string; name: string }[];
  /** The mistakes in a program that are certain to fail it (the server's check); empty when none. They are said plainly and nothing runs. */
  check?: (code: string) => Promise<string[]>;
  /** Ask the person, in a small non-modal picker, which of these is the second image; rejects if they decline. */
  pick: (title: string, options: { id: string; name: string }[], why: string) => Promise<string>;
}

/** Which image `second` names: its exact name, else the one image whose name starts with it. Several or none: the candidates to choose from. */
export function matchSecond(name: unknown, others: { id: string; name: string }[]): { id?: string; candidates: { id: string; name: string }[]; why: string } {
  const wanted = typeof name === "string" ? name.trim() : "";
  if (!wanted) return { candidates: others, why: "Which image is the second one?" };
  const exact = others.filter((i) => i.name === wanted);
  if (exact.length === 1) return { id: exact[0].id, candidates: exact, why: "" };
  const lower = wanted.toLowerCase();
  const same = exact.length ? exact : others.filter((i) => i.name.toLowerCase() === lower);
  if (same.length === 1) return { id: same[0].id, candidates: same, why: "" };
  const starts = others.filter((i) => i.name.toLowerCase().startsWith(lower));
  if (starts.length === 1 && !same.length) return { id: starts[0].id, candidates: starts, why: "" };
  const found = same.length ? same : starts;
  return found.length > 1
    ? { candidates: found, why: `More than one image is called “${wanted}”: which one is the second image?` }
    : { candidates: others, why: `No open image is called “${wanted}”: which image is the second one?` };
}

/** A program uses the second image if its code mentions `reference`. */
export const usesReference = (code: string): boolean => /\breference\b/.test(code);

/** Applying a python action runs it at once, in the sandbox; the code is shown on the card before Apply. `others` finds the second image. */
export function operations(run: (step: Step) => Promise<void>, python = false, others?: Others): Action[] {
  const action = (name: string, description: string, fields: Record<string, string>, say: (step: any) => string, step: (v: Record<string, unknown>) => Step): Action => ({
    name,
    description,
    fields,
    describe: (values) => {
      try {
        return say(step(values));
      } catch (e) {
        return e as Error;
      }
    },
    run: (values) => run(step(values)),
  });

  const code: Action = {
    name: "python",
    description:
      "Python program (np, ndl, volume, reference; assign the new volume to result). Apply runs it at once in a sandbox (no files, no network, 60 seconds) and replaces the image on screen (Undo brings it back); the person reads the code on the card first. If the code uses `reference`, name the second image in `second`.",
    fields: {
      title: "a few words saying what it does",
      code: "the whole program, as a string",
      second: "optional: the name of the second open image exactly as the side panel lists it (only if the code uses `reference`)",
    },
    describe: (v) => {
      try {
        program(v.code);
      } catch (e) {
        return e as Error;
      }
      return `Run a Python program on the image: ${String(v.title ?? "code").slice(0, 100)}`;
    },
    preview: (v) => program(v.code),
    run: async (v) => {
      const title = String(v.title ?? "code").slice(0, 100), text = program(v.code);
      const problems = (await others?.check?.(text)) ?? [];
      if (problems.length) throw new Error(`This program would fail, so it wasn't run:\n${problems.map((p) => `- ${p}`).join("\n")}`);
      let second: string | null = null;
      if (usesReference(text) && others) {
        const open = others.list();
        if (!open.length) throw new Error("This program compares two images, but no other image is open. Open the second one first.");
        const found = matchSecond(v.second, open);
        second = found.id ?? (await others.pick(title, found.candidates, found.why));
      }
      await run({ op: "python", title, code: text, second });
    },
  };

  return [
    ...(python ? [code] : []),
    action(
      "sphere",
      "Replace the volume with a new noisy sphere (brightness 180 on a background of 50).",
      { size: "voxels per side, 16 to 96", noise: "noise strength, 0 to 100" },
      (s) => `Make a noisy sphere, size ${s.size}, noise ${s.noise}`,
      (v) => ({ op: "sphere", size: number("size", v.size, [16, 96, 64], true), noise: number("noise", v.noise, [0, 100, 40]) }),
    ),
    action(
      "gaussian_blur",
      "Blur the current volume with ndl's Gaussian blur.",
      { sigma: "0.3 to 4" },
      (s) => `Gaussian blur, sigma ${s.sigma}`,
      (v) => ({ op: "gaussian_blur", sigma: number("sigma", v.sigma, [0.3, 4, 1]) }),
    ),
    action(
      "median_filter",
      "Remove noise from the current volume with ndl's median filter.",
      { radius: "1 or 2" },
      (s) => `Median filter, radius ${s.radius}`,
      (v) => ({ op: "median_filter", radius: number("radius", v.radius, [1, 2, 1], true) }),
    ),
    action(
      "threshold",
      "Turn the current volume black and white with ndl's threshold: white above the value.",
      { value: "in the volume's own units (0 to 255 for 8-bit)" },
      (s) => `Threshold: white above ${s.value}`,
      (v) => ({ op: "threshold", value: number("value", v.value, [-1e9, 1e9, 115]) }),
    ),
  ];
}
