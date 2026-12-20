import { describe, expect, it } from "vitest";
import { type Angles, dragged, orthogonalAngles, rotation, startAngles } from "./turn";

const transpose = (A: number[]) => [0, 3, 6, 1, 4, 7, 2, 5, 8].map((k) => A[k]);
const mul = (A: number[], B: number[]) => [0, 1, 2].flatMap((i) => [0, 1, 2].map((j) => A[i * 3] * B[j] + A[i * 3 + 1] * B[3 + j] + A[i * 3 + 2] * B[6 + j]));

/** How the picture turned between two orientations, on screen: the axis (x right, y up, z toward you) and the angle in degrees. */
function turnBetween(before: Angles, after: Angles) {
  const R = mul(rotation(after), transpose(rotation(before)));
  const axis = [R[7] - R[5], R[2] - R[6], R[3] - R[1]];
  const size = Math.hypot(...axis);
  const angle = (Math.atan2(size / 2, (R[0] + R[4] + R[8] - 1) / 2) * 180) / Math.PI;
  return { axis: axis.map((v) => v / size), angle };
}

const STARTS: Angles[] = [startAngles(), [0, 0, 0], [120, 50, -30], [-70, -80, 15], [10, 10, 170]];

describe("the orthogonal view", () => {
  it("shows the first axis across, the second down and the third straight into the screen", () => {
    const R = rotation(orthogonalAngles());
    const screen = (axis: number) => [R[axis], -R[3 + axis]]; // right, then down (the view's y is up)
    expect(screen(0).map(Math.abs)).toEqual([1, 0]);
    expect(screen(0)[0]).toBe(1);
    expect(screen(1)).toEqual([0, 1]);
    expect(screen(2).map(Math.abs)).toEqual([0, 0]);
  });

  it("is a new set of angles each time, and a turn from it stays square about the screen's axes", () => {
    const a = orthogonalAngles();
    a[0] = 99;
    expect(orthogonalAngles()).toEqual([0, 0, 0]);
    const { axis } = turnBetween(orthogonalAngles(), dragged(orthogonalAngles(), 8, 0, "across"));
    expect(axis[1]).toBeCloseTo(1, 6);
  });
});

describe("the starting view", () => {
  it("is a new set of angles each time, so one view's turning never changes another's reset", () => {
    const a = startAngles();
    a[0] = 99;
    expect(startAngles()).toEqual([30, -25, 0]);
  });
});

describe("dragging the projection", () => {
  it("turns it about the screen axis perpendicular to the mouse, whatever its angles", () => {
    for (const start of STARTS)
      for (const [dx, dy] of [[10, 0], [-10, 0], [0, 10], [0, -10], [6, 8], [-9, 4]]) {
        const { axis, angle } = turnBetween(start, dragged(start, dx, dy));
        const length = Math.hypot(dx, dy);
        expect(angle).toBeCloseTo(length * 0.5, 4);
        expect(axis[0]).toBeCloseTo(dy / length, 4);
        expect(axis[1]).toBeCloseTo(dx / length, 4);
        expect(axis[2]).toBeCloseTo(0, 4);
      }
  });

  it("moves the front of the picture the way the mouse moves", () => {
    for (const start of STARTS) {
      const [dx, dy] = [12, -5];
      const turn = mul(rotation(dragged(start, dx, dy)), transpose(rotation(start)));
      const front = [turn[2], turn[5], turn[8]]; // where the point nearest you went, seen from the front
      expect(front[0] * dx + front[1] * -dy).toBeGreaterThan(0); // screen y is down, view y is up
    }
  });

  it("keeps the same orientation when read back, even straight up", () => {
    for (const start of [...STARTS, [40, 90, 0] as Angles]) {
      const next = dragged(start, 3, 2);
      const again = dragged(next, 0, 0);
      expect(again).toEqual(next);
      const back = turnBetween(next, dragged(next, -3, -2));
      expect(back.angle).toBeCloseTo(Math.hypot(3, 2) * 0.5, 4);
    }
  });

  it("turns only left-right or only up-down when locked", () => {
    const start = startAngles();
    const across = turnBetween(start, dragged(start, 10, 40, "across"));
    expect(across.axis[0]).toBeCloseTo(0, 6); // about the screen's vertical axis
    expect(across.angle).toBeCloseTo(5, 4);
    const down = turnBetween(start, dragged(start, 40, 10, "down"));
    expect(down.axis[1]).toBeCloseTo(0, 6); // about the screen's horizontal axis
    expect(down.angle).toBeCloseTo(5, 4);
    expect(dragged(start, 0, 25, "across")).toEqual(start);
    expect(dragged(start, 25, 0, "down")).toEqual(start);
  });
});
