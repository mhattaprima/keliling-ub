/**
 * Deterministic PRNG and seamless periodic noise primitives for procedural PBR textures.
 * Every periodic noise function wraps cleanly across integer periods so textures tile
 * without visible seams in any direction.
 */

export function mulberry32(seed: number): () => number {
  let state = seed | 0;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function clamp01(v: number): number {
  if (v <= 0) return 0;
  if (v >= 1) return 1;
  return v;
}

export function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

export function smoothstep(edge0: number, edge1: number, x: number): number {
  if (edge0 === edge1) return x < edge0 ? 0 : 1;
  const t = clamp01((x - edge0) / (edge1 - edge0));
  return t * t * (3 - 2 * t);
}

function wrapMod(i: number, period: number): number {
  const m = i % period;
  return m < 0 ? m + period : m;
}

function fadeQuintic(t: number): number {
  return t * t * t * (t * (t * 6 - 15) + 10);
}

function hash2i(ix: number, iy: number, seed: number): number {
  let h = Math.imul(ix | 0, 374761393);
  h = (h + Math.imul(iy | 0, 668265263)) | 0;
  h = (h + Math.imul(seed | 0, 1442695041)) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  h = h ^ (h >>> 16);
  return (h >>> 0) / 4294967296;
}

/**
 * Periodic value noise returning [0..1] that wraps seamlessly over integer (periodX, periodY).
 */
export function tileValueNoise(
  x: number,
  y: number,
  periodX: number,
  periodY: number,
  seed: number,
): number {
  const px = Math.max(1, Math.round(periodX));
  const py = Math.max(1, Math.round(periodY));

  const fx = Math.floor(x);
  const fy = Math.floor(y);
  const tx = fadeQuintic(x - fx);
  const ty = fadeQuintic(y - fy);

  const x0 = wrapMod(fx, px);
  const x1 = wrapMod(fx + 1, px);
  const y0 = wrapMod(fy, py);
  const y1 = wrapMod(fy + 1, py);

  const v00 = hash2i(x0, y0, seed);
  const v10 = hash2i(x1, y0, seed);
  const v01 = hash2i(x0, y1, seed);
  const v11 = hash2i(x1, y1, seed);

  const nx0 = lerp(v00, v10, tx);
  const nx1 = lerp(v01, v11, tx);
  return lerp(nx0, nx1, ty);
}

/**
 * Periodic multi-octave fBM over UV space [0..1]. Doubles frequency each octave so
 * every octave wraps seamlessly at u=0/1 and v=0/1.
 */
export function tileFbm(
  u: number,
  v: number,
  baseFreqX: number,
  baseFreqY: number,
  octaves: number,
  seed: number,
): number {
  let fx = Math.max(1, Math.round(baseFreqX));
  let fy = Math.max(1, Math.round(baseFreqY));
  const count = Math.max(1, Math.round(octaves));

  let sum = 0;
  let norm = 0;
  let amp = 0.5;

  for (let i = 0; i < count; i++) {
    sum += amp * tileValueNoise(u * fx, v * fy, fx, fy, seed + i * 1013);
    norm += amp;
    amp *= 0.5;
    fx *= 2;
    fy *= 2;
  }

  return norm > 0 ? clamp01(sum / norm) : 0;
}

export interface TileWorleySample {
  f1: number;
  f2: number;
  cellId: number;
}

/**
 * Periodic 2D Worley (cellular) noise over UV space [0..1] wrapping cleanly across
 * integer cell borders (cellsX, cellsY). Returns closest distance f1, second-closest f2,
 * and a deterministic cellId in [0..1] for the nearest cell.
 */
export function tileWorley(
  u: number,
  v: number,
  cellsX: number,
  cellsY: number,
  seed: number,
): TileWorleySample {
  const cx = Math.max(1, Math.round(cellsX));
  const cy = Math.max(1, Math.round(cellsY));

  const px = u * cx;
  const py = v * cy;
  const bx = Math.floor(px);
  const by = Math.floor(py);

  let f1 = Number.POSITIVE_INFINITY;
  let f2 = Number.POSITIVE_INFINITY;
  let cellId = 0;

  for (let dy = -1; dy <= 1; dy++) {
    const ny = by + dy;
    const wy = wrapMod(ny, cy);
    for (let dx = -1; dx <= 1; dx++) {
      const nx = bx + dx;
      const wx = wrapMod(nx, cx);

      const jx = hash2i(wx, wy, seed + 17);
      const jy = hash2i(wx, wy, seed + 7919);

      const dist = Math.hypot(nx + jx - px, ny + jy - py);
      if (dist < f1) {
        f2 = f1;
        f1 = dist;
        cellId = hash2i(wx, wy, seed + 31337);
      } else if (dist < f2) {
        f2 = dist;
      }
    }
  }

  return { f1, f2, cellId };
}
