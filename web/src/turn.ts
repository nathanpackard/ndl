// Turning the projection view: its three angles, and what dragging the mouse does to them.

export type Angles = [turn: number, tilt: number, roll: number];
/** free: any direction. across: only left and right. down: only up and down. */
export type Lock = "free" | "across" | "down";

/** Where a projection starts: turned a little, so it looks three-dimensional. */
export const startAngles = (): Angles => [30, -25, 0];

/** What Reset goes back to: straight on, so the picture's axes run exactly across, down and into the screen. */
export const orthogonalAngles = (): Angles => [0, 0, 0];

const rad = (d: number) => (d * Math.PI) / 180;
const deg = (r: number) => (r * 180) / Math.PI;
const mul = (A: number[], B: number[]) => [0, 1, 2].flatMap((i) => [0, 1, 2].map((j) => A[i * 3] * B[j] + A[i * 3 + 1] * B[3 + j] + A[i * 3 + 2] * B[6 + j]));

/** Turn, tilt and roll, then flipped so that the picture of axes (across, down) looks as the image does. Row-major. */
export function rotation([turn, tilt, roll]: Angles): number[] {
  const [cy, sy, cx, sx, cz, sz] = [Math.cos(rad(turn)), Math.sin(rad(turn)), Math.cos(rad(tilt)), Math.sin(rad(tilt)), Math.cos(rad(roll)), Math.sin(rad(roll))];
  const Ry = [cy, 0, sy, 0, 1, 0, -sy, 0, cy];
  const Rx = [1, 0, 0, 0, cx, -sx, 0, sx, cx];
  const Rz = [cz, -sz, 0, sz, cz, 0, 0, 0, 1];
  const flip = [1, 0, 0, 0, -1, 0, 0, 0, -1];
  return mul(mul(mul(Rz, Rx), Ry), flip);
}

/**
 * The angles after the mouse moves (dx, dy) pixels. The picture turns about the screen axis that is perpendicular to the
 * movement, so whatever is in front follows the mouse, however it's already turned. (Adding to turn and tilt separately
 * only does that when it hasn't been tilted: a turn is about the picture's own upright axis.)
 * With a lock, only the movement in that direction counts.
 */
export function dragged(angles: Angles, dx: number, dy: number, lock: Lock = "free"): Angles {
  if (lock === "across") dy = 0;
  if (lock === "down") dx = 0;
  const length = Math.hypot(dx, dy);
  if (!length) return angles;
  const [ux, uy] = [dy / length, dx / length];
  const a = rad(length * 0.5); // half a degree a pixel
  const [c, s] = [Math.cos(a), Math.sin(a)];
  const t = 1 - c;
  const Q = [c + t * ux * ux, t * ux * uy, s * uy, t * ux * uy, c + t * uy * uy, -s * ux, -s * uy, s * ux, c]; // about (ux, uy, 0)
  const next = mul(Q, rotation(angles));
  // undo the flip, then read turn, tilt and roll back out of Rz·Rx·Ry
  const M = next.map((v, k) => (k % 3 === 0 ? v : -v));
  const sinTilt = Math.max(-1, Math.min(1, M[7]));
  if (Math.abs(sinTilt) > 0.999999) return [deg(Math.atan2(M[2], M[0])), deg(Math.asin(sinTilt)), 0]; // straight up or down: roll and turn are the same turn
  return [deg(Math.atan2(-M[6], M[8])), deg(Math.asin(sinTilt)), deg(Math.atan2(-M[1], M[4]))];
}
