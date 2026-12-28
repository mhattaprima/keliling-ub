import {
  clamp01,
  lerp,
  smoothstep,
  tileFbm,
  tileValueNoise,
  tileWorley,
} from './noise';
import { buildPbrTextureSet, type PbrTextureSet } from './pbrCore';

export interface GroundTextureSets {
  asphaltFine: PbrTextureSet;
  asphaltDark: PbrTextureSet;
  pavingConblock: PbrTextureSet;
  pavingAccent: PbrTextureSet;
  concreteCurb: PbrTextureSet;
  grassTropical: PbrTextureSet;
  soilGround: PbrTextureSet;
  waterRipple: PbrTextureSet;
}

const TAU = Math.PI * 2;

function toByte(v: number): number {
  const c = v <= 0 ? 0 : v >= 1 ? 1 : v;
  return Math.round(c * 255);
}

function wrapMod(i: number, period: number): number {
  const m = i % period;
  return m < 0 ? m + period : m;
}

/** Deterministic periodic integer hash returning [0..1]. */
function hashGrid(ix: number, iy: number, periodX: number, periodY: number, seed: number): number {
  const wx = wrapMod(ix, periodX);
  const wy = wrapMod(iy, periodY);
  let h = Math.imul(wx | 0, 374761393);
  h = (h + Math.imul(wy | 0, 668265263)) | 0;
  h = (h + Math.imul(seed | 0, 1442695041)) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  h = h ^ (h >>> 16);
  return (h >>> 0) / 4294967296;
}

function writeRgb(rgba: Uint8Array, idx4: number, r: number, g: number, b: number): void {
  rgba[idx4] = toByte(r);
  rgba[idx4 + 1] = toByte(g);
  rgba[idx4 + 2] = toByte(b);
  rgba[idx4 + 3] = 255;
}

/**
 * Keeps mean sRGB luminance inside the target bright window so Three.js
 * `material.color * map.rgb` preserves original GLB surface tones.
 */
function ensureMeanLuminance(rgba: Uint8Array, pixelCount: number, targetMin: number, targetMax: number): void {
  let sum = 0;
  for (let i = 0; i < pixelCount; i++) {
    const idx = i * 4;
    sum += (rgba[idx] * 0.2126 + rgba[idx + 1] * 0.7152 + rgba[idx + 2] * 0.0722) / 255;
  }
  const mean = sum / pixelCount;
  if (mean >= targetMin && mean <= targetMax) return;

  const target = mean < targetMin ? targetMin : targetMax;
  const shift = target - mean;
  for (let i = 0; i < pixelCount; i++) {
    const idx = i * 4;
    rgba[idx] = toByte(rgba[idx] / 255 + shift);
    rgba[idx + 1] = toByte(rgba[idx + 1] / 255 + shift);
    rgba[idx + 2] = toByte(rgba[idx + 2] / 255 + shift);
  }
}

/**
 * 1. Fine road asphalt ("tekstur tipis jalan raya"): crisp mineral quartz & basalt
 * micro-speckles, subtle longitudinal tire-wear polish, delicate bitumen patch mottling.
 */
function buildAsphaltFine(anisotropy: number): PbrTextureSet {
  const size = 512;
  const count = size * size;
  const colorRGBA = new Uint8Array(count * 4);
  const height = new Float32Array(count);
  const roughness = new Float32Array(count);

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const i = y * size + x;
      const i4 = i * 4;

      const patch = tileFbm(u, v, 3, 3, 3, 101);
      const midGrain = tileValueNoise(u * 48, v * 48, 48, 48, 137);
      const fineGrain = tileValueNoise(u * 128, v * 128, 128, 128, 193);
      const microA = hashGrid(x, y, size, size, 241);
      const microB = hashGrid(x, y, size, size, 307);

      // Subtle longitudinal tire-wear smooth streaks running along V (road direction).
      const wearWave =
        0.55 * (0.5 + 0.5 * Math.cos((u - 0.27) * TAU * 2)) +
        0.45 * tileValueNoise(u * 6, v * 2, 6, 2, 353);
      const tireWear = smoothstep(0.58, 0.92, wearWave);

      // Bright quartz crystals & subtle darker basalt chips.
      const isQuartz = microB > 0.93 ? smoothstep(0.93, 0.995, microB) : 0;
      const isBasalt = microB < 0.085 ? smoothstep(0.085, 0.005, microB) : 0;

      const aggRelief = midGrain * 0.28 + fineGrain * 0.37 + microA * 0.35;
      const h = clamp01(
        0.38 +
          patch * 0.16 +
          aggRelief * 0.36 +
          isQuartz * 0.18 -
          isBasalt * 0.14 -
          tireWear * 0.06,
      );
      height[i] = h;

      // Brightness-calibrated near white (mean ~0.92) with crisp fine aggregate sparkle.
      let lum =
        0.875 +
        (patch - 0.5) * 0.07 +
        (fineGrain - 0.5) * 0.095 +
        (microA - 0.5) * 0.085 +
        isQuartz * 0.11 -
        isBasalt * 0.11 +
        tireWear * 0.018;

      const warmShift = (midGrain - 0.5) * 0.014 + isQuartz * 0.008;
      const coolShift = isBasalt * 0.012;
      lum = clamp01(lum);
      writeRgb(colorRGBA, i4, lum + warmShift, lum, lum - warmShift * 0.4 + coolShift);

      // Roughness strictly in 0.74..0.95 (smoother tire paths & quartz specks).
      const r = lerp(
        0.74,
        0.95,
        clamp01(0.58 + (aggRelief - 0.5) * 0.46 - tireWear * 0.38 - isQuartz * 0.25 + (1 - patch) * 0.12),
      );
      roughness[i] = r;
    }
  }

  ensureMeanLuminance(colorRGBA, count, 0.9, 0.95);
  return buildPbrTextureSet({
    name: 'asphaltFine',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 2.2,
    tileMeters: 3.5,
    normalScale: 0.48,
    anisotropy,
  });
}

/**
 * 2. Primary boulevard asphalt (Jl. Veteran, Suhat, MT Haryono):
 * dense aggregate relief, subtle hairline crack veins, and realistic wheel-track polish.
 */
function buildAsphaltDark(anisotropy: number): PbrTextureSet {
  const size = 512;
  const count = size * size;
  const colorRGBA = new Uint8Array(count * 4);
  const height = new Float32Array(count);
  const roughness = new Float32Array(count);

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const i = y * size + x;
      const i4 = i * 4;

      const macro = tileFbm(u, v, 4, 4, 3, 409);
      const midAgg = tileValueNoise(u * 64, v * 64, 64, 64, 463);
      const fineAgg = tileValueNoise(u * 160, v * 160, 160, 160, 521);
      const grit = hashGrid(x, y, size, size, 577);
      const mineral = hashGrid(x, y, size, size, 613);

      // Sparse hairline crack veins via domain-warped periodic Worley edges.
      const crackMaskNoise = tileValueNoise(u * 3, v * 3, 3, 3, 647);
      let crack = 0;
      if (crackMaskNoise > 0.56) {
        const warpX = (tileValueNoise(u * 8, v * 8, 8, 8, 673) - 0.5) * 0.08;
        const warpY = (tileValueNoise(u * 8, v * 8, 8, 8, 709) - 0.5) * 0.08;
        const cell = tileWorley(u + warpX, v + warpY, 5, 5, 739);
        const edge = cell.f2 - cell.f1;
        const vein = 1 - smoothstep(0.012, 0.042, edge);
        crack = vein * smoothstep(0.56, 0.72, crackMaskNoise);
      }

      // Dual boulevard wheel-track polish bands.
      const trackBand =
        Math.exp(-Math.pow((u - 0.25) / 0.095, 2)) +
        Math.exp(-Math.pow((u - 0.75) / 0.095, 2)) +
        Math.exp(-Math.pow((u + 0.75) / 0.095, 2)) +
        Math.exp(-Math.pow((u - 1.25) / 0.095, 2));
      const wheelWear = clamp01(trackBand * (0.72 + 0.28 * tileValueNoise(u * 4, v * 4, 4, 4, 787)));

      const isBrightSpeck = mineral > 0.94 ? smoothstep(0.94, 0.995, mineral) : 0;
      const isDarkChip = mineral < 0.11 ? smoothstep(0.11, 0.005, mineral) : 0;

      const relief = midAgg * 0.34 + fineAgg * 0.38 + grit * 0.28;
      const h = clamp01(
        0.42 +
          macro * 0.12 +
          relief * 0.38 +
          isBrightSpeck * 0.14 -
          isDarkChip * 0.12 -
          wheelWear * 0.07 -
          crack * 0.34,
      );
      height[i] = h;

      let lum =
        0.875 +
        (macro - 0.5) * 0.075 +
        (fineAgg - 0.5) * 0.1 +
        (grit - 0.5) * 0.085 +
        isBrightSpeck * 0.1 -
        isDarkChip * 0.115 -
        wheelWear * 0.025 -
        crack * 0.16;

      const coolBitumen = wheelWear * 0.01 + isDarkChip * 0.008;
      lum = clamp01(lum);
      writeRgb(colorRGBA, i4, lum - coolBitumen * 0.5, lum, lum + coolBitumen);

      // Roughness strictly in 0.68..0.94 (wheel-tracks visibly smoother, cracks rough).
      const r = lerp(
        0.68,
        0.94,
        clamp01(0.66 + (relief - 0.5) * 0.42 - wheelWear * 0.54 - isBrightSpeck * 0.18 + crack * 0.42),
      );
      roughness[i] = r;
    }
  }

  ensureMeanLuminance(colorRGBA, count, 0.89, 0.94);
  return buildPbrTextureSet({
    name: 'asphaltDark',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 2.5,
    tileMeters: 4.0,
    normalScale: 0.55,
    anisotropy,
  });
}

/**
 * 3. Indonesian staggered rectangular conblock sidewalk paving (8x4 running bond bricks per tile)
 * with chamfered recessed mortar joints, per-block tone variation, and sand micro-noise.
 */
function buildPavingConblock(anisotropy: number): PbrTextureSet {
  const size = 512;
  const count = size * size;
  const colorRGBA = new Uint8Array(count * 4);
  const height = new Float32Array(count);
  const roughness = new Float32Array(count);

  // 8 rows x 4 columns = 2:1 rectangular bricks across 1.8m tile (~45cm x 22.5cm visual read).
  const cols = 4;
  const rows = 8;
  const mortarHalfU = 0.024;
  const mortarHalfV = 0.048;
  const chamferU = 0.068;
  const chamferV = 0.132;

  for (let y = 0; y < size; y++) {
    const v = y / size;
    const rowF = v * rows;
    const row = Math.floor(rowF) % rows;
    const lv = rowF - Math.floor(rowF);
    const stagger = (row & 1) === 1 ? 0.5 : 0;

    for (let x = 0; x < size; x++) {
      const u = x / size;
      const i = y * size + x;
      const i4 = i * 4;

      const colF = u * cols + stagger;
      const col = wrapMod(Math.floor(colF), cols);
      const lu = colF - Math.floor(colF);

      const edgeDistU = Math.min(lu, 1 - lu);
      const edgeDistV = Math.min(lv, 1 - lv);

      const blockNoise = hashGrid(col, row, cols, rows, 907);
      const blockTint = hashGrid(col, row, cols, rows, 941);
      const blockTilt = (hashGrid(col, row, cols, rows, 991) - 0.5) * 0.04;

      const sand = tileValueNoise(u * 96, v * 96, 96, 96, 1021);
      const microSand = hashGrid(x, y, size, size, 1063);
      const weather = tileFbm(u, v, 4, 4, 3, 1097);

      // Slight organic chipping irregularity along the chamfer border.
      const edgeWobble = (sand - 0.5) * 0.008;
      const jointU = smoothstep(mortarHalfU + edgeWobble, mortarHalfU + chamferU + edgeWobble, edgeDistU);
      const jointV = smoothstep(mortarHalfV + edgeWobble * 1.8, mortarHalfV + chamferV + edgeWobble * 1.8, edgeDistV);
      const blockMask = jointU * jointV;

      const inMortar = 1 - smoothstep(
        0.004,
        0.018,
        Math.min(edgeDistU - mortarHalfU, (edgeDistV - mortarHalfV) * 0.5),
      );
      const chamferFactor = clamp01(1 - blockMask) * (1 - inMortar);

      // Per-block luminance calibrated in 0.84..1.00.
      const blockBaseLum = lerp(0.85, 0.995, blockNoise);
      const blockSurfaceH = 0.72 + (blockNoise - 0.5) * 0.06 + blockTilt * (lu - 0.5) + (sand - 0.5) * 0.09 + (microSand - 0.5) * 0.06;
      const mortarSurfaceH = 0.16 + (sand - 0.5) * 0.12 + (microSand - 0.5) * 0.08;
      height[i] = clamp01(lerp(mortarSurfaceH, blockSurfaceH, blockMask));

      const mortarLum = 0.78 + (sand - 0.5) * 0.07 + (microSand - 0.5) * 0.05;
      const faceLum =
        blockBaseLum +
        (sand - 0.5) * 0.055 +
        (microSand - 0.5) * 0.035 +
        (weather - 0.5) * 0.045 -
        chamferFactor * 0.03;

      const lum = clamp01(lerp(mortarLum, faceLum, blockMask));
      const warmBlock = (blockTint - 0.5) * 0.022 * blockMask;
      const mortarWarm = 0.012 * (1 - blockMask);
      writeRgb(
        colorRGBA,
        i4,
        lum + warmBlock + mortarWarm,
        lum + warmBlock * 0.35 + mortarWarm * 0.4,
        lum - warmBlock - mortarWarm * 0.7,
      );

      // Rough mortar (0.96) vs smoother conblock face (0.76..0.84).
      const faceRough = lerp(0.76, 0.84, clamp01(0.45 + (sand - 0.5) * 0.5 + (1 - weather) * 0.25 + chamferFactor * 0.35));
      roughness[i] = lerp(0.96, faceRough, blockMask);
    }
  }

  ensureMeanLuminance(colorRGBA, count, 0.89, 0.94);
  return buildPbrTextureSet({
    name: 'pavingConblock',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 3.4,
    tileMeters: 1.8,
    normalScale: 0.8,
    anisotropy,
  });
}

/**
 * 4. Decorative campus plaza diagonal/diamond paver tiles for Lapangan Rektorat promenade borders.
 */
function buildPavingAccent(anisotropy: number): PbrTextureSet {
  const size = 256;
  const count = size * size;
  const colorRGBA = new Uint8Array(count * 4);
  const height = new Float32Array(count);
  const roughness = new Float32Array(count);

  const diagFreq = 4; // Integer diagonal frequency keeps diamonds strictly seamless across [0..1].
  const grooveHalf = 0.028;
  const bevelWidth = 0.068;

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const i = y * size + x;
      const i4 = i * 4;

      const da = (u + v) * diagFreq;
      const db = (u - v) * diagFreq;
      const ia = wrapMod(Math.floor(da), diagFreq);
      const ib = wrapMod(Math.floor(db), diagFreq);
      const fa = da - Math.floor(da);
      const fb = db - Math.floor(db);

      const distEdge = Math.min(Math.min(fa, 1 - fa), Math.min(fb, 1 - fb));
      const tileMask = smoothstep(grooveHalf, grooveHalf + bevelWidth, distEdge);
      const innerScore = Math.abs(distEdge - 0.145);
      const inlayGroove = 1 - smoothstep(0.008, 0.024, innerScore);

      const tileTone = hashGrid(ia, ib, diagFreq, diagFreq, 1201);
      const tileWarm = (hashGrid(ia, ib, diagFreq, diagFreq, 1237) - 0.5) * 0.026;
      const checker = ((ia + ib) & 1) === 0 ? 0.025 : -0.025;

      const mottle = tileFbm(u, v, 6, 6, 3, 1291);
      const micro = hashGrid(x, y, size, size, 1327);

      const stoneH = 0.74 + (mottle - 0.5) * 0.08 + (micro - 0.5) * 0.045 - inlayGroove * 0.08;
      const grooveH = 0.18 + (micro - 0.5) * 0.06;
      height[i] = clamp01(lerp(grooveH, stoneH, tileMask));

      const stoneLum =
        0.92 +
        checker +
        (tileTone - 0.5) * 0.07 +
        (mottle - 0.5) * 0.065 +
        (micro - 0.5) * 0.03 -
        inlayGroove * 0.04;
      const grooveLum = 0.79 + (micro - 0.5) * 0.04;
      const lum = clamp01(lerp(grooveLum, stoneLum, tileMask));

      writeRgb(colorRGBA, i4, lum + tileWarm * tileMask, lum + tileWarm * 0.3 * tileMask, lum - tileWarm * 0.8 * tileMask);

      const faceRough = lerp(0.68, 0.82, clamp01(0.4 + (mottle - 0.5) * 0.5 + inlayGroove * 0.35));
      roughness[i] = lerp(0.94, faceRough, tileMask);
    }
  }

  ensureMeanLuminance(colorRGBA, count, 0.9, 0.95);
  return buildPbrTextureSet({
    name: 'pavingAccent',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 3.0,
    tileMeters: 1.6,
    normalScale: 0.72,
    anisotropy,
  });
}

/**
 * 5. Brushed architectural concrete with fine trowel micro-grain, aggregate pores,
 * and faint weathering bands (curbs, UB blue/yellow curbs, crosswalk paint, slabs).
 */
function buildConcreteCurb(anisotropy: number): PbrTextureSet {
  const size = 256;
  const count = size * size;
  const colorRGBA = new Uint8Array(count * 4);
  const height = new Float32Array(count);
  const roughness = new Float32Array(count);

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const i = y * size + x;
      const i4 = i * 4;

      const weather = tileFbm(u, v, 3, 3, 3, 1409);
      const trowelBand = tileValueNoise(u * 4, v * 32, 4, 32, 1453);
      const grain = tileValueNoise(u * 48, v * 48, 48, 48, 1487);
      const fine = hashGrid(x, y, size, size, 1523);
      const poreRoll = hashGrid(x, y, size, size, 1571);
      const pore = poreRoll < 0.018 ? smoothstep(0.018, 0.002, poreRoll) : 0;

      // Faint weathering bands running along the curb length.
      const band = 0.5 + 0.5 * Math.sin(v * TAU * 2 + weather * 1.4);

      const h = clamp01(
        0.54 +
          (weather - 0.5) * 0.14 +
          (trowelBand - 0.5) * 0.1 +
          (grain - 0.5) * 0.12 +
          (fine - 0.5) * 0.07 -
          pore * 0.35,
      );
      height[i] = h;

      const lum = clamp01(
        0.945 +
          (weather - 0.5) * 0.065 +
          (trowelBand - 0.5) * 0.032 +
          (grain - 0.5) * 0.038 +
          (fine - 0.5) * 0.024 +
          (band - 0.5) * 0.018 -
          pore * 0.095,
      );
      const warm = (weather - 0.5) * 0.012;
      writeRgb(colorRGBA, i4, lum + warm, lum, lum - warm * 0.6);

      // Roughness strictly in 0.78..0.92.
      roughness[i] = lerp(
        0.78,
        0.92,
        clamp01(0.42 + (grain - 0.5) * 0.4 + (1 - trowelBand) * 0.28 + pore * 0.5 + (1 - weather) * 0.15),
      );
    }
  }

  ensureMeanLuminance(colorRGBA, count, 0.92, 0.97);
  return buildPbrTextureSet({
    name: 'concreteCurb',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 1.8,
    tileMeters: 2.0,
    normalScale: 0.42,
    anisotropy,
  });
}

/**
 * 6. Lush tropical lawn: layered directional grass blade tufts + soft multi-octave fBM
 * lawn mottling kept near white with subtle fresh-green vs warm-olive tint shift.
 */
function buildGrassTropical(anisotropy: number): PbrTextureSet {
  const size = 512;
  const count = size * size;
  const colorRGBA = new Uint8Array(count * 4);
  const height = new Float32Array(count);
  const roughness = new Float32Array(count);

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const i = y * size + x;
      const i4 = i * 4;

      const lawnPatch = tileFbm(u, v, 3, 3, 4, 1609);
      const tuftClump = tileFbm(u, v, 10, 10, 2, 1663);

      // Periodic UV warp curves the layered blade tufts organically without seams.
      const swayU = (tileValueNoise(u * 12, v * 12, 12, 12, 1709) - 0.5) * 0.025;
      const swayV = (tileValueNoise(u * 12, v * 12, 12, 12, 1741) - 0.5) * 0.025;

      const bladesA = tileValueNoise((u + swayU) * 112, (v + swayV) * 28, 112, 28, 1787);
      const bladesB = tileValueNoise((u + v + swayU) * 44, (v - u + swayV) * 88, 44, 88, 1823);
      const bladesC = tileValueNoise((u - v * 2 + swayV) * 36, (v + swayU) * 72, 36, 72, 1871);
      const bladeTips = hashGrid(x, y, size, size, 1913);

      const bladeMix = clamp01(bladesA * 0.42 + bladesB * 0.34 + bladesC * 0.24);
      const tipHighlight = smoothstep(0.62, 0.96, bladeMix);

      const h = clamp01(
        0.18 +
          lawnPatch * 0.16 +
          tuftClump * 0.18 +
          bladeMix * 0.38 +
          (bladeTips - 0.5) * 0.1,
      );
      height[i] = h;

      // Brightness-calibrated (0.82..1.00) with gentle fresh-green vs warm-olive tint shift.
      const baseLum =
        0.84 +
        lawnPatch * 0.08 +
        (tuftClump - 0.5) * 0.055 +
        (bladeMix - 0.45) * 0.11 +
        tipHighlight * 0.045 +
        (bladeTips - 0.5) * 0.03;

      const freshGreen = smoothstep(0.45, 0.85, lawnPatch);
      const warmOlive = 1 - freshGreen;
      const r = baseLum + warmOlive * 0.026 - freshGreen * 0.024;
      const g = baseLum + freshGreen * 0.022 + warmOlive * 0.008;
      const b = baseLum - warmOlive * 0.03 - freshGreen * 0.012;
      writeRgb(colorRGBA, i4, r, g, b);

      // Roughness strictly in 0.88..0.97 (shaded thatch rougher, blade tips subtly crisper).
      roughness[i] = lerp(
        0.88,
        0.97,
        clamp01(0.86 - tipHighlight * 0.52 - (tuftClump - 0.5) * 0.22 + (1 - lawnPatch) * 0.16),
      );
    }
  }

  ensureMeanLuminance(colorRGBA, count, 0.89, 0.94);
  return buildPbrTextureSet({
    name: 'grassTropical',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 2.2,
    tileMeters: 4.5,
    normalScale: 0.52,
    anisotropy,
  });
}

/**
 * 7. Granular earth & tiny pebbles for planters, urban ground, and horizon skirt.
 */
function buildSoilGround(anisotropy: number): PbrTextureSet {
  const size = 256;
  const count = size * size;
  const colorRGBA = new Uint8Array(count * 4);
  const height = new Float32Array(count);
  const roughness = new Float32Array(count);

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const i = y * size + x;
      const i4 = i * 4;

      const clod = tileFbm(u, v, 5, 5, 4, 2003);
      const midSoil = tileValueNoise(u * 28, v * 28, 28, 28, 2053);
      const grit = hashGrid(x, y, size, size, 2111);

      // Tiny scattered pebbles via periodic Worley cells.
      const pebbleCell = tileWorley(u, v, 14, 14, 2143);
      const pebbleActive = pebbleCell.cellId > 0.62;
      const pebbleMask = pebbleActive ? 1 - smoothstep(0.14, 0.28, pebbleCell.f1) : 0;
      const pebbleHeight = pebbleMask > 0 ? Math.sqrt(pebbleMask) * (0.3 + 0.18 * pebbleCell.cellId) : 0;

      const h = clamp01(0.28 + clod * 0.28 + midSoil * 0.22 + grit * 0.14 + pebbleHeight);
      height[i] = h;

      const pebbleTone = (pebbleCell.cellId - 0.62) * 0.18;
      const soilLum =
        0.885 +
        (clod - 0.5) * 0.095 +
        (midSoil - 0.5) * 0.075 +
        (grit - 0.5) * 0.06;
      const pebbleLum = 0.935 + pebbleTone;
      const lum = clamp01(lerp(soilLum, pebbleLum, pebbleMask));

      const soilWarm = (clod - 0.5) * 0.022 + (1 - pebbleMask) * 0.014;
      writeRgb(colorRGBA, i4, lum + soilWarm, lum + soilWarm * 0.3, lum - soilWarm * 0.85);

      // Roughness strictly in 0.90..0.98.
      roughness[i] = lerp(
        0.9,
        0.98,
        clamp01(0.72 + (1 - clod) * 0.22 + (grit - 0.5) * 0.16 - pebbleMask * 0.52),
      );
    }
  }

  ensureMeanLuminance(colorRGBA, count, 0.89, 0.94);
  return buildPbrTextureSet({
    name: 'soilGround',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 2.4,
    tileMeters: 3.5,
    normalScale: 0.58,
    anisotropy,
  });
}

interface WaveComponent {
  kx: number;
  ky: number;
  amp: number;
  phase: number;
}

const WATER_WAVES: readonly WaveComponent[] = [
  { kx: 2, ky: 1, amp: 0.24, phase: 0.4 },
  { kx: -1, ky: 2, amp: 0.2, phase: 1.7 },
  { kx: 3, ky: -2, amp: 0.15, phase: 2.9 },
  { kx: -2, ky: -3, amp: 0.13, phase: 4.1 },
  { kx: 4, ky: 3, amp: 0.09, phase: 0.9 },
  { kx: -4, ky: 1, amp: 0.08, phase: 3.5 },
  { kx: 1, ky: 5, amp: 0.06, phase: 5.2 },
  { kx: 5, ky: -4, amp: 0.05, phase: 2.1 },
];

/**
 * 8. Smooth periodic overlapping sine/Gerstner wave interference heightfield for
 * shimmering Bundaran fountain & campus waterways.
 */
function buildWaterRipple(anisotropy: number): PbrTextureSet {
  const size = 256;
  const count = size * size;
  const colorRGBA = new Uint8Array(count * 4);
  const height = new Float32Array(count);
  const roughness = new Float32Array(count);

  let totalAmp = 0;
  for (let w = 0; w < WATER_WAVES.length; w++) {
    totalAmp += WATER_WAVES[w].amp;
  }

  for (let y = 0; y < size; y++) {
    const v = y / size;
    for (let x = 0; x < size; x++) {
      const u = x / size;
      const i = y * size + x;
      const i4 = i * 4;

      // Gerstner-sharpened periodic interference across strictly integer wave numbers.
      let waveSum = 0;
      for (let w = 0; w < WATER_WAVES.length; w++) {
        const wave = WATER_WAVES[w];
        const p = (wave.kx * u + wave.ky * v) * TAU + wave.phase;
        const gerstner = Math.sin(p) + 0.22 * Math.cos(2 * p);
        waveSum += wave.amp * gerstner;
      }

      const h = clamp01(0.5 + (waveSum / (totalAmp * 1.22)) * 0.46);
      height[i] = h;

      const crest = smoothstep(0.62, 0.92, h);
      const trough = 1 - smoothstep(0.12, 0.48, h);

      // Clean near-white with faint cool crest sparkle.
      const base = 0.945 + crest * 0.045 - trough * 0.032;
      writeRgb(colorRGBA, i4, base - trough * 0.012 - crest * 0.004, base + crest * 0.006, base + 0.018);

      // Glossy mirror roughness strictly in 0.06..0.16.
      roughness[i] = lerp(0.06, 0.16, clamp01(0.24 + crest * 0.56 + (h - 0.5) * 0.18));
    }
  }

  ensureMeanLuminance(colorRGBA, count, 0.93, 0.98);
  return buildPbrTextureSet({
    name: 'waterRipple',
    size,
    colorRGBA,
    height,
    roughness,
    normalStrength: 2.0,
    tileMeters: 3.2,
    normalScale: 0.36,
    anisotropy,
  });
}

export function createGroundTextureSets(anisotropy: number): GroundTextureSets {
  return {
    asphaltFine: buildAsphaltFine(anisotropy),
    asphaltDark: buildAsphaltDark(anisotropy),
    pavingConblock: buildPavingConblock(anisotropy),
    pavingAccent: buildPavingAccent(anisotropy),
    concreteCurb: buildConcreteCurb(anisotropy),
    grassTropical: buildGrassTropical(anisotropy),
    soilGround: buildSoilGround(anisotropy),
    waterRipple: buildWaterRipple(anisotropy),
  };
}
