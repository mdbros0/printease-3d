/** Pure maths for the part editor. A transform is a 4x4 array of 16 numbers in 3MF row-vector order
 *  (translation in the last row, world = p * M); three.js reads the same 16 numbers column-major, so no conversion is needed. */
export const BED = 256;
const NO_PRINT = { x0: 246, x1: 256, y0: 0, y1: 20 };
const RAD = Math.PI / 180;

type V3 = [number, number, number];
export interface Pose { pos: [number, number]; rot: V3; scale: V3; mirror: [boolean, boolean, boolean] }
export interface Box { min: V3; max: V3 }

/** Rotation as a 3x3 (column convention, p' = R p) applying X first, then Y, then Z (angles in degrees). */
function eulerR(rot: V3): number[][] {
  const [a, b, c] = rot.map((d) => d * RAD);
  const [ca, sa, cb, sb, cc, sc] = [Math.cos(a), Math.sin(a), Math.cos(b), Math.sin(b), Math.cos(c), Math.sin(c)];
  return [
    [cc * cb, cc * sb * sa - sc * ca, cc * sb * ca + sc * sa],
    [sc * cb, sc * sb * sa + cc * ca, sc * sb * ca - cc * sa],
    [-sb, cb * sa, cb * ca],
  ];
}

export function compose(p: Pose): number[] {
  const r = eulerR(p.rot);
  const s = p.scale.map((v, i) => (p.mirror[i] ? -v : v));
  const m = new Array<number>(16).fill(0);
  for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) m[i * 4 + j] = s[i] * r[j][i];
  m[12] = p.pos[0]; m[13] = p.pos[1]; m[15] = 1;
  return m;
}

const det3 = (m: number[]) => m[0] * (m[5] * m[10] - m[6] * m[9]) - m[1] * (m[4] * m[10] - m[6] * m[8]) + m[2] * (m[4] * m[9] - m[5] * m[8]);

/** Inverse of `compose`. A mirrored matrix (negative determinant) reports its mirror on X. Z of the translation is dropped. */
export function decompose(m: number[]): Pose {
  const scale = [0, 1, 2].map((i) => Math.hypot(m[i * 4], m[i * 4 + 1], m[i * 4 + 2]) || 1) as V3;
  const mirrored = det3(m) < 0;
  const sign = [mirrored ? -1 : 1, 1, 1];
  const rc = [0, 1, 2].map((j) => [0, 1, 2].map((i) => m[i * 4 + j] / (sign[i] * scale[i])));
  const b = -Math.asin(Math.max(-1, Math.min(1, rc[2][0])));
  let a: number, c: number;
  if (Math.abs(Math.cos(b)) > 1e-6) { a = Math.atan2(rc[2][1], rc[2][2]); c = Math.atan2(rc[1][0], rc[0][0]); }
  else { a = Math.atan2(-rc[1][2], rc[1][1]); c = 0; }
  const clean = (v: number) => { const d = v / RAD; return Math.abs(d) < 1e-9 ? 0 : d; };
  return { pos: [m[12], m[13]], rot: [clean(a), clean(b), clean(c)], scale, mirror: [mirrored, false, false] };
}

export function worldBounds(mesh: Float32Array, m: number[]): Box {
  const min: V3 = [Infinity, Infinity, Infinity], max: V3 = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i + 2 < mesh.length; i += 3) {
    const x = mesh[i], y = mesh[i + 1], z = mesh[i + 2];
    for (let k = 0; k < 3; k++) {
      const v = x * m[k] + y * m[4 + k] + z * m[8 + k] + m[12 + k];
      if (v < min[k]) min[k] = v;
      if (v > max[k]) max[k] = v;
    }
  }
  return mesh.length < 3 ? { min: [0, 0, 0], max: [0, 0, 0] } : { min, max };
}

/** The matrix with its z set so the lowest point is at 0. */
export function dropToBed(mesh: Float32Array, m: number[]): number[] {
  const out = m.slice();
  out[14] += -worldBounds(mesh, out).min[2];
  return out;
}

/** Largest uniform factor (applied to the size `bounds` has now) that keeps the part inside the bed and height with `margin` mm to spare. */
export function fitScale(bounds: Box, bed = BED, margin = 5): number {
  const room = bed - 2 * margin;
  const size = [0, 1, 2].map((k) => bounds.max[k] - bounds.min[k]);
  const big = Math.max(...size);
  return big > 1e-9 ? room / big : 1;
}

/** "off" when any part of the box is outside the bed, "corner" when it overlaps the no-print corner, else null. */
export function offBed(b: Box): "off" | "corner" | null {
  if (b.min[0] < 0 || b.min[1] < 0 || b.max[0] > BED || b.max[1] > BED || b.max[2] > BED) return "off";
  if (b.max[0] > NO_PRINT.x0 && b.min[0] < NO_PRINT.x1 && b.max[1] > NO_PRINT.y0 && b.min[1] < NO_PRINT.y1) return "corner";
  return null;
}

/** Keep the part's bounding-box centre in x/y where it was and sit it on the bed. */
export function recentre(mesh: Float32Array, m: number[], before: Box): number[] {
  const now = worldBounds(mesh, m);
  const out = m.slice();
  out[12] += (before.min[0] + before.max[0]) / 2 - (now.min[0] + now.max[0]) / 2;
  out[13] += (before.min[1] + before.max[1]) / 2 - (now.min[1] + now.max[1]) / 2;
  out[14] += -now.min[2];
  return out;
}

/** Rotate so the face with this world-space normal points down (-Z), about the part's centre, then sit it on the bed. */
export function faceDown(normal: V3, m: number[], mesh: Float32Array): number[] {
  const len = Math.hypot(...normal) || 1;
  const n = normal.map((v) => v / len) as V3;
  const before = worldBounds(mesh, m);
  const dot = -n[2]; // n . (0,0,-1)
  let rc: number[][]; // column-convention rotation taking n to -Z
  if (dot > 1 - 1e-9) rc = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  else if (dot < -1 + 1e-9) rc = [[1, 0, 0], [0, -1, 0], [0, 0, -1]]; // 180 degrees about X
  else {
    const v = [n[1] * -1 - n[2] * 0, n[2] * 0 - n[0] * -1, 0]; // n x (0,0,-1)
    const k = 1 / (1 + dot);
    const vx = [[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]];
    rc = [0, 1, 2].map((i) => [0, 1, 2].map((j) => (i === j ? 1 : 0) + vx[i][j] + k * [0, 1, 2].reduce((s, l) => s + vx[i][l] * vx[l][j], 0)));
  }
  const out = m.slice();
  for (let i = 0; i < 4; i++) {
    const row = [m[i * 4], m[i * 4 + 1], m[i * 4 + 2]];
    for (let j = 0; j < 3; j++) out[i * 4 + j] = row[0] * rc[j][0] + row[1] * rc[j][1] + row[2] * rc[j][2];
  }
  return recentre(mesh, out, before);
}
