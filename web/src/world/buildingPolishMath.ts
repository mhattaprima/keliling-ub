import type { TimePreset } from '../types';

export interface RidgeSegment {
  x0: number;
  y0: number;
  z0: number;
  x1: number;
  y1: number;
  z1: number;
  length: number;
}

export interface RoofApex {
  x: number;
  y: number;
  z: number;
}

export interface RoofFeatures {
  ridges: RidgeSegment[];
  apexes: RoofApex[];
}

export interface ArchitecturalLightingProfile {
  /** 0 = bright midday (subtle interior lights), 1 = golden hour (warm glowing windows & uplights) */
  interiorGlow: number;
  /** Warm tint intensity for exterior facade accent lights */
  uplightStrength: number;
  /** Ambient occlusion depth multiplier */
  aoDepth: number;
}

export function getArchitecturalLightingProfile(preset: TimePreset): ArchitecturalLightingProfile {
  switch (preset) {
    case 'pagi':
      return {
        interiorGlow: 0.42,
        uplightStrength: 0.55,
        aoDepth: 0.92,
      };
    case 'sore':
      return {
        interiorGlow: 1.0,
        uplightStrength: 1.35,
        aoDepth: 1.05,
      };
    case 'siang':
    default:
      return {
        interiorGlow: 0.14,
        uplightStrength: 0.18,
        aoDepth: 0.85,
      };
  }
}

function quantizeCoord(v: number, step = 0.08): number {
  return Math.round(v / step);
}

function vertexKey(x: number, y: number, z: number): string {
  return `${quantizeCoord(x)},${quantizeCoord(y)},${quantizeCoord(z)}`;
}

interface EdgeRecord {
  x0: number;
  y0: number;
  z0: number;
  x1: number;
  y1: number;
  z1: number;
  normals: Array<[number, number, number]>;
}

/**
 * Extracts crisp 3D roof ridge beams and pyramidal peak apexes directly from
 * triangle vertex arrays (world-space XYZ, 9 floats per triangle).
 *
 * Only detects convex upward-facing sloped roof ridges (dihedral angle between
 * opposing roof pitches) above `minY`, ignoring flat parapet slabs and vertical walls.
 */
export function extractRoofRidgesFromTriangles(
  positions: ArrayLike<number>,
  options?: {
    minY?: number;
    minRidgeLength?: number;
    maxRidges?: number;
    maxApexes?: number;
  },
): RoofFeatures {
  const minY = options?.minY ?? 4.2;
  const minRidgeLength = options?.minRidgeLength ?? 1.4;
  const maxRidges = options?.maxRidges ?? 650;
  const maxApexes = options?.maxApexes ?? 350;

  const edgeMap = new Map<string, EdgeRecord>();
  const apexVotes = new Map<string, { x: number; y: number; z: number; count: number; minNeighborY: number }>();

  const triCount = Math.floor(positions.length / 9);
  for (let t = 0; t < triCount; t++) {
    const o = t * 9;
    const ax = positions[o];
    const ay = positions[o + 1];
    const az = positions[o + 2];
    const bx = positions[o + 3];
    const by = positions[o + 4];
    const bz = positions[o + 5];
    const cx = positions[o + 6];
    const cy = positions[o + 7];
    const cz = positions[o + 8];

    // Compute unit face normal
    const e1x = bx - ax;
    const e1y = by - ay;
    const e1z = bz - az;
    const e2x = cx - ax;
    const e2y = cy - ay;
    const e2z = cz - az;

    let nx = e1y * e2z - e1z * e2y;
    let ny = e1z * e2x - e1x * e2z;
    let nz = e1x * e2y - e1y * e2x;
    const nLen = Math.hypot(nx, ny, nz);
    if (nLen < 1e-4) continue;
    nx /= nLen;
    ny /= nLen;
    nz /= nLen;

    // Ensure upward-facing normal orientation for roof slopes
    if (ny < 0) {
      nx = -nx;
      ny = -ny;
      nz = -nz;
    }

    // Must be a genuinely sloped roof face (neither flat horizontal nor vertical wall)
    if (ny < 0.30 || ny > 0.985) continue;

    const verts: Array<[number, number, number]> = [
      [ax, ay, az],
      [bx, by, bz],
      [cx, cy, cz],
    ];

    // Track highest vertex of triangle as potential hip/pyramid apex
    let hiIdx = 0;
    if (verts[1][1] > verts[hiIdx][1]) hiIdx = 1;
    if (verts[2][1] > verts[hiIdx][1]) hiIdx = 2;
    const hi = verts[hiIdx];
    const loY = Math.min(ay, by, cy);
    if (hi[1] >= minY && hi[1] - loY >= 1.1) {
      const ak = vertexKey(hi[0], hi[1], hi[2]);
      const rec = apexVotes.get(ak);
      if (rec) {
        rec.count++;
        if (loY < rec.minNeighborY) rec.minNeighborY = loY;
      } else {
        apexVotes.set(ak, { x: hi[0], y: hi[1], z: hi[2], count: 1, minNeighborY: loY });
      }
    }

    // Register edges
    for (let e = 0; e < 3; e++) {
      const p0 = verts[e];
      const p1 = verts[(e + 1) % 3];
      if (Math.min(p0[1], p1[1]) < minY) continue;

      const k0 = vertexKey(p0[0], p0[1], p0[2]);
      const k1 = vertexKey(p1[0], p1[1], p1[2]);
      if (k0 === k1) continue;

      const edgeKey = k0 < k1 ? `${k0}|${k1}` : `${k1}|${k0}`;
      let rec = edgeMap.get(edgeKey);
      if (!rec) {
        rec = {
          x0: p0[0],
          y0: p0[1],
          z0: p0[2],
          x1: p1[0],
          y1: p1[1],
          z1: p1[2],
          normals: [],
        };
        edgeMap.set(edgeKey, rec);
      }
      rec.normals.push([nx, ny, nz]);
    }
  }

  const ridges: RidgeSegment[] = [];
  const ridgeEndpoints = new Set<string>();

  for (const rec of edgeMap.values()) {
    if (rec.normals.length < 2) continue;
    const dx = rec.x1 - rec.x0;
    const dy = rec.y1 - rec.y0;
    const dz = rec.z1 - rec.z0;
    const len = Math.hypot(dx, dy, dz);
    if (len < minRidgeLength) continue;

    // Horizontal roof crest ridge (both endpoints at nearly same elevation)
    const slope = Math.abs(dy) / len;
    const isHorizontalCrest = slope < 0.08;
    // Also detect crisp hip rafters sloping down from a crest or apex
    const isHipRafter = !isHorizontalCrest && slope < 0.62 && len >= 2.2;
    if (!isHorizontalCrest && !isHipRafter) continue;

    // Compare normals across the shared edge — ridges have opposing horizontal normal components
    const n0 = rec.normals[0];
    const n1 = rec.normals[1];
    const dot = n0[0] * n1[0] + n0[1] * n1[1] + n0[2] * n1[2];
    const horizDot = n0[0] * n1[0] + n0[2] * n1[2];

    if (isHorizontalCrest && dot < 0.92 && horizDot < -0.05) {
      ridges.push({
        x0: rec.x0,
        y0: rec.y0,
        z0: rec.z0,
        x1: rec.x1,
        y1: rec.y1,
        z1: rec.z1,
        length: len,
      });
      ridgeEndpoints.add(vertexKey(rec.x0, rec.y0, rec.z0));
      ridgeEndpoints.add(vertexKey(rec.x1, rec.y1, rec.z1));
    } else if (isHipRafter && dot < 0.88 && dot > 0.15) {
      ridges.push({
        x0: rec.x0,
        y0: rec.y0,
        z0: rec.z0,
        x1: rec.x1,
        y1: rec.y1,
        z1: rec.z1,
        length: len,
      });
    }
  }

  // Sort longest ridges first so budget cap keeps primary buildings crisp
  ridges.sort((a, b) => b.length - a.length);
  const cappedRidges = ridges.slice(0, maxRidges);

  const apexes: RoofApex[] = [];
  for (const [key, vote] of apexVotes.entries()) {
    // True pyramid/hip apexes have >= 3 sloped roof faces converging at the peak
    if (vote.count >= 3 || ridgeEndpoints.has(key)) {
      apexes.push({ x: vote.x, y: vote.y, z: vote.z });
    }
  }
  apexes.sort((a, b) => b.y - a.y);

  return {
    ridges: cappedRidges,
    apexes: apexes.slice(0, maxApexes),
  };
}
