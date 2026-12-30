/**
 * 12 seamless, tileable, brightness-calibrated procedural PBR texture sets for
 * Kampus I Universitas Brawijaya architecture, roofs, foliage, garments, and tires.
 *
 * Brightness rule: Three.js multiplies `material.color * map.rgb`. Every albedo
 * buffer is calibrated near white (mean sRGB luminance ~0.88–0.96) with subtle
 * tonal contrast so UB's faithful material colors stay vivid and crisp.
 *
 * 100% procedural math — zero external image URLs or network fetches.
 */

import { clamp01, lerp, smoothstep, tileFbm, tileValueNoise, tileWorley } from './noise';
import { buildPbrTextureSet, type PbrTextureSet } from './pbrCore';

export interface ArchitectureTextureSets {
  plasterClean: PbrTextureSet;
  terracottaBrick: PbrTextureSet;
  roofClayTile: PbrTextureSet;
  roofMetalSeam: PbrTextureSet;
  graniteStone: PbrTextureSet;
  curtainGlass: PbrTextureSet;
  brushedMetal: PbrTextureSet;
  woodTimber: PbrTextureSet;
  treeBark: PbrTextureSet;
  foliageLeaf: PbrTextureSet;
  fabricTwill: PbrTextureSet;
  rubberTread: PbrTextureSet;
  dispose(): void;
}

const TAU = Math.PI * 2;

function toByte(v: number): number {
  if (v <= 0) return 0;
  if (v >= 1) return 255;
  return Math.round(v * 255);
}

function setRGBA(out: Uint8Array, idx: number, r: number, g: number, b: number): void {
  const o = idx * 4;
  out[o] = toByte(r);
  out[o + 1] = toByte(g);
  out[o + 2] = toByte(b);
  out[o + 3] = 255;
}

function wrapInt(i: number, period: number): number {
  const m = i % period;
  return m < 0 ? m + period : m;
}

function hashCell(ix: number, iy: number, seed: number): number {
  let h = Math.imul(ix | 0, 374761393);
  h = (h + Math.imul(iy | 0, 668265263)) | 0;
  h = (h + Math.imul(seed | 0, 1442695041)) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  h = h ^ (h >>> 16);
  return (h >>> 0) / 4294967296;
}

function createBuffers(size: number): {
  colorRGBA: Uint8Array;
  height: Float32Array;
  roughness: Float32Array;
} {
  const count = size * size;
  return {
    colorRGBA: new Uint8Array(count * 4),
    height: new Float32Array(count),
    roughness: new Float32Array(count),
  };
}

/** 1. Smooth architectural stucco + crisp precast expansion seams & fine trowel micro-grain. */
function buildPlasterClean(anisotropy: number): PbrTextureSet {
  const size = 512;
  const { colorRGBA, height, roughness } = createBuffers(size);
  const panels = 2;

  for (let y = 0; y < size; y++) {
    const v = y / size;
    const pv = v * panels;
    const pi = Math.floor(pv);
    const lv = pv - pi;
    const edgeV = Math.min(lv, 1 - lv);

    for (let x = 0; x < size; x++) {
      const u = x / size;
      const pu = u * panels;
      const pj = Math.floor(pu);
      const lu = pu - pj;
      const edgeU = Math.min(lu, 1 - lu);

      const panelTone = (hashCell(wrapInt(pj, panels), wrapInt(pi, panels), 1103) - 0.5) * 0.032;
      const trowel = tileFbm(u, v, 4, 4, 4, 101);
      const micro = tileFbm(u, v, 18, 18, 3, 211);
      const pinhole = tileFbm(u, v, 36, 36, 2, 307);

      const seamU = 1 - smoothstep(0.005, 0.015, edgeU);
      const seamV = 1 - smoothstep(0.005, 0.015, edgeV);
      const seam = Math.max(seamU, seamV);
      // Subtle drip shadow right beneath horizontal panel joints
      const dripBelow = smoothstep(0.01, 0.04, lv) * (1 - smoothstep(0.04, 0.14, lv)) * 0.035;

      const h = clamp01(0.62 + (trowel - 0.5) * 0.16 + (micro - 0.5) * 0.11 - (pinhole < 0.25 ? 0.065 : 0) - seam * 0.40);
      const lum = clamp01(0.96 + panelTone + (trowel - 0.5) * 0.04 + (micro - 0.5) * 0.028 - seam * 0.11 - dripBelow);
      const r = lerp(0.65, 0.85, clamp01((trowel - 0.22) * 1.45 + (micro - 0.5) * 0.42 + seam * 0.5));

      const idx = y * size + x;
      setRGBA(colorRGBA, idx, lum, lum * 0.996, lum * 0.99);
      height[idx] = h;
      roughness[idx] = r;
    }
  }

  return buildPbrTextureSet({
    name: 'plasterClean',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 1.9,
    tileMeters: 3.6,
    normalScale: 0.44,
    anisotropy,
  });
}

/** 2. Authentic Majapahit running-bond terracotta brickwork (12 × 4 staggered). */
function buildTerracottaBrick(anisotropy: number): PbrTextureSet {
  const size = 512;
  const { colorRGBA, height, roughness } = createBuffers(size);
  const cols = 4;
  const rows = 12;
  const mortarU = 0.020;
  const mortarV = 0.060;

  for (let y = 0; y < size; y++) {
    const v = y / size;
    const rv = v * rows;
    const row = Math.floor(rv);
    const wrappedRow = wrapInt(row, rows);
    const lv = rv - row;
    const stagger = (wrappedRow & 1) * 0.5;

    for (let x = 0; x < size; x++) {
      const u = x / size;
      const cu = u * cols + stagger;
      const col = Math.floor(cu);
      const wrappedCol = wrapInt(col, cols);
      const lu = cu - col;

      const distU = Math.min(lu, 1 - lu);
      const distV = Math.min(lv, 1 - lv);

      const warp = (tileFbm(u, v, 8, 24, 2, 419) - 0.5) * 0.008;
      const maskU = smoothstep(mortarU + warp, mortarU + 0.026 + warp, distU);
      const maskV = smoothstep(mortarV + warp * 1.4, mortarV + 0.068 + warp * 1.4, distV);
      const brickMask = maskU * maskV;

      const cellRand = hashCell(wrappedCol, wrappedRow, 521);
      const cellTilt = (hashCell(wrappedCol, wrappedRow, 577) - 0.5) * 0.08;
      const cellHeight = (hashCell(wrappedCol, wrappedRow, 613) - 0.5) * 0.14;

      const clayGrain = tileFbm(u, v, 12, 12, 4, 653);
      const fineSand = tileFbm(u, v, 32, 32, 2, 709);
      const pitNoise = tileValueNoise(u * 48, v * 96, 48, 96, 751);
      const kilnPit = smoothstep(0.18, 0.32, pitNoise);

      const brickH = clamp01(0.76 + cellHeight + (lv - 0.5) * cellTilt + (clayGrain - 0.5) * 0.12 + (fineSand - 0.5) * 0.06 - (1 - kilnPit) * 0.09);
      const mortarH = clamp01(0.14 + (fineSand - 0.5) * 0.10);
      const h = lerp(mortarH, brickH, brickMask);

      const brickTone = lerp(0.84, 1.0, cellRand);
      const brickLum = clamp01(brickTone + (clayGrain - 0.5) * 0.06 + (fineSand - 0.5) * 0.035 - (1 - kilnPit) * 0.04);
      const mortarLum = clamp01(0.80 + (fineSand - 0.5) * 0.06);
      const lum = lerp(mortarLum, brickLum, brickMask);

      const warmShift = (cellRand - 0.5) * 0.035 * brickMask;
      const cr = clamp01(lum + warmShift * 0.6);
      const cg = clamp01(lum - warmShift * 0.25);
      const cb = clamp01(lum - warmShift * 0.9);

      const brickRough = clamp01(0.74 + clayGrain * 0.12 + (1 - kilnPit) * 0.05);
      const mortarRough = clamp01(0.93 + fineSand * 0.04);
      const r = lerp(mortarRough, brickRough, brickMask);

      const idx = y * size + x;
      setRGBA(colorRGBA, idx, cr, cg, cb);
      height[idx] = h;
      roughness[idx] = r;
    }
  }

  return buildPbrTextureSet({
    name: 'terracottaBrick',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 3.6,
    tileMeters: 2.2,
    normalScale: 0.88,
    anisotropy,
  });
}

/** 3. Indonesian genteng / scalloped clay roof tiles with underlap grooves. */
function buildRoofClayTile(anisotropy: number): PbrTextureSet {
  const size = 512;
  const { colorRGBA, height, roughness } = createBuffers(size);
  const cols = 8;
  const rows = 8;

  for (let y = 0; y < size; y++) {
    const v = y / size;
    const rv = v * rows;
    const row = Math.floor(rv);
    const wrappedRow = wrapInt(row, rows);
    const lv = rv - row;

    for (let x = 0; x < size; x++) {
      const u = x / size;
      const cu = u * cols;
      const col = Math.floor(cu);
      const wrappedCol = wrapInt(col, cols);
      const lu = cu - col;

      const tileRand = hashCell(wrappedCol, wrappedRow, 911);
      const tileWeath = hashCell(wrappedCol, wrappedRow, 977);
      const streak = tileFbm(u, v, 16, 4, 4, 1009);
      const clayMicro = tileFbm(u, v, 24, 24, 3, 1031);

      // Classic scalloped barrel profile across width (valley at edges, high ridge at center)
      const barrel = 0.5 - 0.5 * Math.cos(lu * TAU);
      const ridgeCrest = Math.pow(barrel, 0.72);
      const sideOverlap = smoothstep(0.0, 0.09, Math.min(lu, 1 - lu));

      // Overlapping course: bottom edge (lv near 0) juts proudly over course below,
      // tapering down smoothly into the upper course's shadow.
      const lipEdge = smoothstep(0.0, 0.09, lv);
      const courseSlope = lerp(0.95, 0.24, lv);
      const tileHeight = (0.38 + ridgeCrest * 0.52) * courseSlope * lerp(0.75, 1.0, sideOverlap);

      // Sharp recessed underlap groove immediately beneath the lip
      const underlap = 1 - smoothstep(0.0, 0.11, lv);
      const h = clamp01(lerp(0.06, tileHeight, lipEdge) + (clayMicro - 0.5) * 0.04 + (tileRand - 0.5) * 0.05);

      const tileTone = lerp(0.86, 1.0, tileRand);
      const mossHint = smoothstep(0.62, 0.90, streak) * (0.35 + tileWeath * 0.35) * (1 - ridgeCrest * 0.5);
      const lum = clamp01(
        tileTone
          + (ridgeCrest - 0.5) * 0.09
          + (clayMicro - 0.5) * 0.04
          - underlap * 0.22
          - mossHint * 0.07
          - (1 - sideOverlap) * 0.06,
      );

      // Subtle warm clay vs weathered olive tint shift while preserving brightness
      const cr = clamp01(lum + (tileRand - 0.5) * 0.025 - mossHint * 0.025);
      const cg = clamp01(lum + mossHint * 0.01);
      const cb = clamp01(lum - (tileRand - 0.5) * 0.025 - mossHint * 0.025);

      const r = clamp01(lerp(0.64, 0.88, clamp01((1 - ridgeCrest) * 0.45 + mossHint * 0.5 + underlap * 0.35 + clayMicro * 0.2)));

      const idx = y * size + x;
      setRGBA(colorRGBA, idx, cr, cg, cb);
      height[idx] = h;
      roughness[idx] = r;
    }
  }

  return buildPbrTextureSet({
    name: 'roofClayTile',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 3.8,
    tileMeters: 2.0,
    normalScale: 0.92,
    anisotropy,
  });
}

/** 4. Architectural standing-seam ribbed metal cladding. */
function buildRoofMetalSeam(anisotropy: number): PbrTextureSet {
  const size = 256;
  const { colorRGBA, height, roughness } = createBuffers(size);
  const panels = 8;

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const pu = u * panels;
      const panelIdx = wrapInt(Math.floor(pu), panels);
      const lu = pu - Math.floor(pu);
      const distEdge = Math.min(lu, 1 - lu);

      // Standing seam vertical rib
      const rib = 1 - smoothstep(0.032, 0.072, distEdge);
      const ribShoulder = smoothstep(0.068, 0.11, distEdge);
      // Subtle center oil-canning / stiffening micro-ribs
      const stiff = Math.exp(-Math.pow((lu - 0.34) / 0.028, 2)) + Math.exp(-Math.pow((lu - 0.66) / 0.028, 2));
      const panRand = hashCell(panelIdx, 7, 1217);
      const brush = tileFbm(u, v, 8, 2, 3, 1291);
      const micro = tileFbm(u, v, 32, 8, 2, 1327);

      const h = clamp01(0.24 + rib * 0.72 + stiff * 0.09 + (brush - 0.5) * 0.03);
      const creaseDark = (1 - ribShoulder) * (1 - rib) * 0.06;
      const lum = clamp01(0.935 + (panRand - 0.5) * 0.04 + rib * 0.045 - creaseDark + (brush - 0.5) * 0.025 + (micro - 0.5) * 0.015);
      const r = clamp01(lerp(0.32, 0.52, clamp01(0.3 + panRand * 0.25 + brush * 0.35 + creaseDark * 1.4 - rib * 0.18)));

      const idx = y * size + x;
      setRGBA(colorRGBA, idx, lum * 0.992, lum * 0.998, lum);
      height[idx] = h;
      roughness[idx] = r;
    }
  }

  return buildPbrTextureSet({
    name: 'roofMetalSeam',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 2.8,
    tileMeters: 2.4,
    normalScale: 0.65,
    anisotropy,
  });
}

/** 5. Fine speckled andesite / granite mineral crystals + ashlar block joints. */
function buildGraniteStone(anisotropy: number): PbrTextureSet {
  const size = 256;
  const { colorRGBA, height, roughness } = createBuffers(size);
  const cols = 2;
  const rows = 4;

  for (let y = 0; y < size; y++) {
    const v = y / size;
    const rv = v * rows;
    const row = Math.floor(rv);
    const wrappedRow = wrapInt(row, rows);
    const lv = rv - row;
    const stagger = (wrappedRow & 1) * 0.5;

    for (let x = 0; x < size; x++) {
      const u = x / size;
      const cu = u * cols + stagger;
      const col = Math.floor(cu);
      const wrappedCol = wrapInt(col, cols);
      const lu = cu - col;

      const distU = Math.min(lu, 1 - lu);
      const distV = Math.min(lv, 1 - lv);
      const seam = 1 - Math.min(smoothstep(0.008, 0.022, distU), smoothstep(0.016, 0.044, distV));

      const blockTone = (hashCell(wrappedCol, wrappedRow, 1409) - 0.5) * 0.05;
      const crystal = tileWorley(u, v, 32, 32, 1451);
      const mottle = tileFbm(u, v, 8, 8, 4, 1499);
      const speck = hashCell(x, y, 1553);
      const fleckQuartz = speck > 0.84 ? 0.075 : 0;
      const fleckMica = speck < 0.16 ? -0.095 : 0;

      const h = clamp01(0.68 + (mottle - 0.5) * 0.12 + (crystal.cellId - 0.5) * 0.08 + (fleckQuartz + fleckMica) * 0.25 - seam * 0.42);
      const lum = clamp01(0.92 + blockTone + (mottle - 0.5) * 0.055 + (crystal.cellId - 0.5) * 0.04 + fleckQuartz + fleckMica - seam * 0.11);

      // Granite crystals glint smoothly while joints stay matte
      const crystalPolish = crystal.cellId > 0.62 ? -0.22 : 0.14;
      const r = clamp01(lerp(0.38, 0.64, clamp01((mottle - 0.2) * 1.1 + crystalPolish)) + seam * 0.22);

      const idx = y * size + x;
      setRGBA(colorRGBA, idx, lum, lum, lum * 1.005);
      height[idx] = h;
      roughness[idx] = r;
    }
  }

  return buildPbrTextureSet({
    name: 'graniteStone',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 2.1,
    tileMeters: 2.2,
    normalScale: 0.48,
    anisotropy,
  });
}

/** 6. Curtain-wall mullion frame grid with ultra-glossy panes & subtle interior blinds. */
function buildCurtainGlass(anisotropy: number): PbrTextureSet {
  const size = 512;
  const { colorRGBA, height, roughness } = createBuffers(size);
  const panesX = 2;
  const panesY = 2;
  const frameBorder = 0.046;

  for (let y = 0; y < size; y++) {
    const v = y / size;
    const pv = v * panesY;
    const row = wrapInt(Math.floor(pv), panesY);
    const lv = pv - Math.floor(pv);
    const distV = Math.min(lv, 1 - lv);

    for (let x = 0; x < size; x++) {
      const u = x / size;
      const pu = u * panesX;
      const col = wrapInt(Math.floor(pu), panesX);
      const lu = pu - Math.floor(pu);
      const distU = Math.min(lu, 1 - lu);

      const edgeDist = Math.min(distU, distV);
      const paneMask = smoothstep(frameBorder, frameBorder + 0.020, edgeDist);
      const frameLip = smoothstep(frameBorder - 0.014, frameBorder + 0.004, edgeDist);
      const paneRand = hashCell(col, row, 1709);

      // Subtle interior curtain/blind pleats + vertical floor-slab gradient reflection
      const blindPleats = 0.5 + 0.5 * Math.sin(lu * TAU * 8 + paneRand * TAU);
      const skyGrad = smoothstep(0.05, 0.92, lv);
      const microRipple = tileFbm(u, v, 4, 4, 2, 1777);

      const paneH = 0.20 + (microRipple - 0.5) * 0.02;
      const frameH = 0.92 - (1 - frameLip) * 0.07;
      const h = lerp(frameH, paneH, paneMask);

      const paneLum = clamp01(0.90 + skyGrad * 0.085 + (blindPleats - 0.5) * 0.03 + (paneRand - 0.5) * 0.035);
      const frameLum = clamp01(0.96 - (1 - frameLip) * 0.08);
      const lum = lerp(frameLum, paneLum, paneMask);

      // Ultra-glossy glass (0.05..0.09) vs satin anodized aluminum mullion (0.38..0.44)
      const paneRough = lerp(0.05, 0.09, microRipple);
      const frameRough = lerp(0.38, 0.44, microRipple);
      const r = lerp(frameRough, paneRough, paneMask);

      const idx = y * size + x;
      setRGBA(colorRGBA, idx, lum * 0.985, lum * 0.995, lum);
      height[idx] = h;
      roughness[idx] = r;
    }
  }

  return buildPbrTextureSet({
    name: 'curtainGlass',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 2.5,
    tileMeters: 3.1,
    normalScale: 0.48,
    anisotropy,
  });
}

/** 7. Crisp directional brushed metal micro-streaks. */
function buildBrushedMetal(anisotropy: number): PbrTextureSet {
  const size = 256;
  const { colorRGBA, height, roughness } = createBuffers(size);

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const streakA = tileFbm(u, v, 2, 64, 3, 1901);
      const streakB = tileFbm(u, v, 4, 128, 2, 1949);
      const sheen = tileFbm(u, v, 2, 4, 3, 1997);

      const brushed = streakA * 0.62 + streakB * 0.38;
      const h = clamp01(0.50 + (brushed - 0.5) * 0.38 + (sheen - 0.5) * 0.08);
      const lum = clamp01(0.95 + (brushed - 0.5) * 0.065 + (sheen - 0.5) * 0.03);
      const r = clamp01(lerp(0.24, 0.44, clamp01((brushed - 0.28) * 1.8 + (sheen - 0.5) * 0.5)));

      const idx = y * size + x;
      setRGBA(colorRGBA, idx, lum, lum, lum);
      height[idx] = h;
      roughness[idx] = r;
    }
  }

  return buildPbrTextureSet({
    name: 'brushedMetal',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 1.3,
    tileMeters: 1.8,
    normalScale: 0.28,
    anisotropy,
  });
}

/** 8. Elongated teak wood grain fibers, subtle knots, and plank grooves. */
function buildWoodTimber(anisotropy: number): PbrTextureSet {
  const size = 256;
  const { colorRGBA, height, roughness } = createBuffers(size);
  const planks = 4;

  // Two subtle periodic knots in UV space
  const knots = [
    { u: 0.28, v: 0.36, r: 0.075 },
    { u: 0.72, v: 0.86, r: 0.065 },
  ];

  for (let y = 0; y < size; y++) {
    const v = y / size;
    const pv = v * planks;
    const plankIdx = wrapInt(Math.floor(pv), planks);
    const lv = pv - Math.floor(pv);
    const distEdge = Math.min(lv, 1 - lv);
    const plankMask = smoothstep(0.022, 0.075, distEdge);
    const plankTone = (hashCell(plankIdx, 3, 2111) - 0.5) * 0.055;

    for (let x = 0; x < size; x++) {
      const u = x / size;

      // Warp domain smoothly around periodic knots
      let knotFactor = 0;
      let knotWarp = 0;
      for (let k = 0; k < knots.length; k++) {
        const kn = knots[k];
        let du = u - kn.u;
        let dv = v - kn.v;
        if (du > 0.5) du -= 1;
        if (du < -0.5) du += 1;
        if (dv > 0.5) dv -= 1;
        if (dv < -0.5) dv += 1;
        const d = Math.hypot(du * 0.55, dv * 2.1);
        const inf = 1 - smoothstep(0.0, kn.r * 2.2, d);
        knotFactor = Math.max(knotFactor, 1 - smoothstep(kn.r * 0.25, kn.r, d));
        knotWarp += inf * 0.35;
      }

      const warp = tileFbm(u, v, 2, 6, 3, 2153) * 0.65 + knotWarp;
      const rings = 0.5 + 0.5 * Math.sin((lv * 3.5 + warp * 2.2 + plankIdx * 1.37) * TAU);
      const fiber = tileFbm(u, v, 4, 48, 3, 2207);

      const grain = clamp01(rings * 0.62 + fiber * 0.38);
      const h = clamp01(lerp(0.14, 0.62 + grain * 0.24 - knotFactor * 0.14, plankMask));
      const lum = clamp01(
        lerp(
          0.79,
          0.935 + plankTone + (grain - 0.5) * 0.095 - knotFactor * 0.085,
          plankMask,
        ),
      );

      // Subtle warm teak tone shift kept close to neutral white
      const cr = clamp01(lum + 0.015 * plankMask);
      const cg = clamp01(lum);
      const cb = clamp01(lum - 0.02 * plankMask);

      const r = clamp01(lerp(0.68, 0.88, clamp01(0.25 + (1 - grain) * 0.5 + (1 - plankMask) * 0.35 + knotFactor * 0.15)));

      const idx = y * size + x;
      setRGBA(colorRGBA, idx, cr, cg, cb);
      height[idx] = h;
      roughness[idx] = r;
    }
  }

  return buildPbrTextureSet({
    name: 'woodTimber',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 2.4,
    tileMeters: 1.6,
    normalScale: 0.56,
    anisotropy,
  });
}

/** 9. Deep vertical ridged tropical bark fissures. */
function buildTreeBark(anisotropy: number): PbrTextureSet {
  const size = 256;
  const { colorRGBA, height, roughness } = createBuffers(size);

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const warp = tileFbm(u, v, 4, 2, 3, 2411);
      const verticalRidges = tileFbm(u, v, 10, 2, 4, 2447);
      const fine = tileFbm(u, v, 24, 8, 3, 2503);

      const ridgeWave = 0.5 + 0.5 * Math.sin((u * 9 + (warp - 0.5) * 1.15) * TAU);
      const ridge = Math.pow(clamp01(ridgeWave * 0.58 + verticalRidges * 0.42), 0.78);
      const fissure = 1 - smoothstep(0.18, 0.48, ridge);

      const h = clamp01(ridge * 0.82 + fine * 0.18 - fissure * 0.25);
      const lum = clamp01(0.95 - fissure * 0.17 + (ridge - 0.5) * 0.06 + (fine - 0.5) * 0.04);
      const r = clamp01(lerp(0.86, 0.96, clamp01(0.3 + fissure * 0.5 + fine * 0.25)));

      const idx = y * size + x;
      setRGBA(colorRGBA, idx, lum * 1.008, lum * 0.996, lum * 0.982);
      height[idx] = h;
      roughness[idx] = r;
    }
  }

  return buildPbrTextureSet({
    name: 'treeBark',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 3.4,
    tileMeters: 1.4,
    normalScale: 0.82,
    anisotropy,
  });
}

/** 10. Organic dappled leaf-cluster cellular micro-detail for canopies & shrubs. */
function buildFoliageLeaf(anisotropy: number): PbrTextureSet {
  const size = 256;
  const { colorRGBA, height, roughness } = createBuffers(size);

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const clusterLarge = tileWorley(u, v, 9, 9, 2711);
      const clusterSmall = tileWorley(u, v, 18, 18, 2753);
      const dapple = tileFbm(u, v, 6, 6, 3, 2801);

      const lobeA = 1 - smoothstep(0.10, 0.68, clusterLarge.f1);
      const lobeB = 1 - smoothstep(0.08, 0.64, clusterSmall.f1);
      const leafHeight = clamp01(lobeA * 0.56 + lobeB * 0.44);
      const edgeGap = 1 - smoothstep(0.0, 0.14, clusterSmall.f2 - clusterSmall.f1);

      const h = clamp01(leafHeight * 0.84 + dapple * 0.16 - edgeGap * 0.14);
      const cellTint = (clusterSmall.cellId - 0.5) * 0.055;
      const lum = clamp01(0.84 + leafHeight * 0.13 + (dapple - 0.5) * 0.06 - edgeGap * 0.065);

      const cr = clamp01(lum + cellTint * 0.35);
      const cg = clamp01(lum + Math.abs(cellTint) * 0.18);
      const cb = clamp01(lum - cellTint * 0.45);

      const r = clamp01(lerp(0.80, 0.94, clamp01(0.25 + (1 - leafHeight) * 0.5 + dapple * 0.25)));

      const idx = y * size + x;
      setRGBA(colorRGBA, idx, cr, cg, cb);
      height[idx] = h;
      roughness[idx] = r;
    }
  }

  return buildPbrTextureSet({
    name: 'foliageLeaf',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 2.4,
    tileMeters: 1.8,
    normalScale: 0.55,
    anisotropy,
  });
}

/** 11. Fine diagonal woven blazer twill for almamater jacket, shirt, trousers & bag. */
function buildFabricTwill(anisotropy: number): PbrTextureSet {
  const size = 256;
  const { colorRGBA, height, roughness } = createBuffers(size);
  const threads = 32;

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      // Seamless integer-period 2x2 diagonal twill weave
      const warp = 0.5 + 0.5 * Math.sin(u * threads * TAU);
      const weft = 0.5 + 0.5 * Math.sin(v * threads * TAU);
      const diag = 0.5 + 0.5 * Math.sin((u + v) * threads * 0.5 * TAU);
      const slub = tileFbm(u, v, 8, 8, 3, 3001);

      const weave = clamp01(diag * 0.56 + warp * 0.24 + weft * 0.20);
      const h = clamp01(0.32 + weave * 0.54 + (slub - 0.5) * 0.12);
      const lum = clamp01(0.945 + (weave - 0.5) * 0.065 + (slub - 0.5) * 0.03);
      const r = clamp01(lerp(0.78, 0.92, clamp01(0.2 + (1 - weave) * 0.5 + slub * 0.3)));

      const idx = y * size + x;
      setRGBA(colorRGBA, idx, lum, lum, lum);
      height[idx] = h;
      roughness[idx] = r;
    }
  }

  return buildPbrTextureSet({
    name: 'fabricTwill',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 1.6,
    tileMeters: 0.35,
    normalScale: 0.32,
    anisotropy,
  });
}

/** 12. Crisp angled tire tread grooves & matte rubber grain. */
function buildRubberTread(anisotropy: number): PbrTextureSet {
  const size = 256;
  const { colorRGBA, height, roughness } = createBuffers(size);
  const pitches = 6;

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      // Symmetric chevron angle mirrored cleanly at u = 0.5
      const centerDist = Math.abs(u - 0.5);
      const chevronPhase = (v * pitches + centerDist * 2.0) % 1;
      const chevronDist = Math.min(chevronPhase, 1 - chevronPhase);

      const centerChannel = smoothstep(0.025, 0.055, centerDist);
      const shoulderChannel = smoothstep(0.020, 0.048, Math.abs(centerDist - 0.24));
      const angledGroove = smoothstep(0.075, 0.145, chevronDist);
      const lugMask = centerChannel * shoulderChannel * angledGroove;

      const rubberGrain = tileFbm(u, v, 24, 24, 3, 3307);
      const h = clamp01(lerp(0.10, 0.88, lugMask) + (rubberGrain - 0.5) * 0.08);
      const lum = clamp01(lerp(0.79, 0.945, lugMask) + (rubberGrain - 0.5) * 0.04);
      const r = clamp01(lerp(0.78, 0.94, clamp01((1 - lugMask) * 0.55 + rubberGrain * 0.45)));

      const idx = y * size + x;
      setRGBA(colorRGBA, idx, lum, lum, lum);
      height[idx] = h;
      roughness[idx] = r;
    }
  }

  return buildPbrTextureSet({
    name: 'rubberTread',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 2.9,
    tileMeters: 0.45,
    normalScale: 0.68,
    anisotropy,
  });
}

export function createArchitectureTextureSets(anisotropy: number): ArchitectureTextureSets {
  const plasterClean = buildPlasterClean(anisotropy);
  const terracottaBrick = buildTerracottaBrick(anisotropy);
  const roofClayTile = buildRoofClayTile(anisotropy);
  const roofMetalSeam = buildRoofMetalSeam(anisotropy);
  const graniteStone = buildGraniteStone(anisotropy);
  const curtainGlass = buildCurtainGlass(anisotropy);
  const brushedMetal = buildBrushedMetal(anisotropy);
  const woodTimber = buildWoodTimber(anisotropy);
  const treeBark = buildTreeBark(anisotropy);
  const foliageLeaf = buildFoliageLeaf(anisotropy);
  const fabricTwill = buildFabricTwill(anisotropy);
  const rubberTread = buildRubberTread(anisotropy);

  const all: PbrTextureSet[] = [
    plasterClean,
    terracottaBrick,
    roofClayTile,
    roofMetalSeam,
    graniteStone,
    curtainGlass,
    brushedMetal,
    woodTimber,
    treeBark,
    foliageLeaf,
    fabricTwill,
    rubberTread,
  ];

  let disposed = false;

  return {
    plasterClean,
    terracottaBrick,
    roofClayTile,
    roofMetalSeam,
    graniteStone,
    curtainGlass,
    brushedMetal,
    woodTimber,
    treeBark,
    foliageLeaf,
    fabricTwill,
    rubberTread,
    dispose(): void {
      if (disposed) return;
      disposed = true;
      for (let i = 0; i < all.length; i++) {
        all[i].dispose();
      }
    },
  };
}
