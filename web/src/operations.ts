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

export function operations(run: (step: Step) => Promise<void>): Action[] {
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

  return [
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
      { value: "0 to 255" },
      (s) => `Threshold: white above ${s.value}`,
      (v) => ({ op: "threshold", value: number("value", v.value, [0, 255, 115], true) }),
    ),
  ];
}
