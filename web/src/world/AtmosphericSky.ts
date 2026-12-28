import * as THREE from 'three';

const R_EARTH = 6360e3;
const R_ATMO = 6420e3;
const OBSERVER_ALTITUDE = 440; // Malang highland elevation (m)
const OBSERVER_Y = R_EARTH + OBSERVER_ALTITUDE;

const H_RAYLEIGH = 7994;
const H_MIE = 1200;

// Sea-level scattering & ozone Chappuis absorption coefficients (m^-1)
const BETA_R_X = 5.8e-6;
const BETA_R_Y = 1.35e-5;
const BETA_R_Z = 3.31e-5;

const BETA_O_X = 0.65e-6;
const BETA_O_Y = 1.881e-6;
const BETA_O_Z = 0.085e-6;

const BETA_M_BASE = 2.1e-5;
const MIE_EXTINCTION_RATIO = 1.11;

const PRIMARY_STEPS = 10;
const LIGHT_STEPS = 4;
const HALF_FLOAT_SAFE_MAX = 60000;

export interface AtmosphericSkyOptions {
  width?: number;
  height?: number;
  sunRadiance?: number;
  radianceScale?: number;
  mieMultiplier?: number;
  mieG?: number;
  sunDiscIntensity?: number;
  groundAlbedo?: [number, number, number];
}

export interface BakedAtmosphericSky {
  texture: THREE.DataTexture;
  horizonColor: THREE.Color;
  zenithColor: THREE.Color;
  sunTint: THREE.Color;
  bakeMs: number;
}

function clamp(v: number, lo: number, hi: number): number {
  return v < lo ? lo : v > hi ? hi : v;
}

function smoothstep(edge0: number, edge1: number, x: number): number {
  const t = clamp((x - edge0) / (edge1 - edge0), 0, 1);
  return t * t * (3 - 2 * t);
}

/**
 * Ray-sphere intersection from observer (0, OBSERVER_Y, 0) along unit dir (dx, dy, dz).
 * Returns the farthest positive hit distance, or -1 if no hit.
 */
function intersectSphereFar(dy: number, radius: number): number {
  const b = OBSERVER_Y * dy;
  const c = OBSERVER_Y * OBSERVER_Y - radius * radius;
  const disc = b * b - c;
  if (disc < 0) return -1;
  const t1 = -b + Math.sqrt(disc);
  return t1 > 0 ? t1 : -1;
}

/**
 * Checks whether a ray from point (px, py, pz) along unit dir (sx, sy, sz) hits Earth.
 */
function hitsEarth(px: number, py: number, pz: number, sx: number, sy: number, sz: number): boolean {
  const b = px * sx + py * sy + pz * sz;
  if (b >= 0) return false;
  const c = px * px + py * py + pz * pz - R_EARTH * R_EARTH;
  return b * b - c > 0;
}

/**
 * Returns positive hit distance from point (px, py, pz) along unit dir (sx, sy, sz) to atmosphere shell.
 */
function intersectAtmoFromPoint(px: number, py: number, pz: number, sx: number, sy: number, sz: number): number {
  const b = px * sx + py * sy + pz * sz;
  const c = px * px + py * py + pz * pz - R_ATMO * R_ATMO;
  const disc = b * b - c;
  if (disc < 0) return -1;
  const t1 = -b + Math.sqrt(disc);
  return t1 > 0 ? t1 : -1;
}

function ozoneDensity(height: number): number {
  const d = 1 - Math.abs(height - 25000) / 15000;
  return d > 0 ? d : 0;
}

interface OpticalDepthOut {
  r: number;
  m: number;
  o: number;
  blocked: boolean;
}

function computeLightOpticalDepth(
  px: number,
  py: number,
  pz: number,
  sx: number,
  sy: number,
  sz: number,
  out: OpticalDepthOut,
): void {
  if (hitsEarth(px, py, pz, sx, sy, sz)) {
    out.blocked = true;
    out.r = 0;
    out.m = 0;
    out.o = 0;
    return;
  }

  const tMax = intersectAtmoFromPoint(px, py, pz, sx, sy, sz);
  if (tMax <= 0) {
    out.blocked = false;
    out.r = 0;
    out.m = 0;
    out.o = 0;
    return;
  }

  const dt = tMax / LIGHT_STEPS;
  let tauR = 0;
  let tauM = 0;
  let tauO = 0;

  for (let j = 0; j < LIGHT_STEPS; j++) {
    const t = (j + 0.5) * dt;
    const lx = px + sx * t;
    const ly = py + sy * t;
    const lz = pz + sz * t;
    const h = Math.max(0, Math.sqrt(lx * lx + ly * ly + lz * lz) - R_EARTH);
    tauR += Math.exp(-h / H_RAYLEIGH) * dt;
    tauM += Math.exp(-h / H_MIE) * dt;
    tauO += ozoneDensity(h) * dt;
  }

  out.blocked = false;
  out.r = tauR;
  out.m = tauM;
  out.o = tauO;
}

/**
 * Precomputes a physically-based Rayleigh + Mie + Ozone single-scattering HDR sky
 * into a HalfFloat equirectangular DataTexture once at startup.
 */
export function bakeAtmosphericSky(
  sunDir: THREE.Vector3,
  options: AtmosphericSkyOptions = {},
): BakedAtmosphericSky {
  const tStart = performance.now();

  const width = options.width ?? 384;
  const height = options.height ?? 192;
  const sunRadiance = options.sunRadiance ?? 21.0;
  const radianceScale = options.radianceScale ?? 0.44;
  const mieMultiplier = options.mieMultiplier ?? 1.0;
  const mieG = options.mieG ?? 0.78;
  const sunDiscIntensity = options.sunDiscIntensity ?? 14.0;
  const groundAlbedo = options.groundAlbedo ?? [0.16, 0.18, 0.14];

  const sun = sunDir.clone().normalize();
  const sx = sun.x;
  const sy = sun.y;
  const sz = sun.z;

  const betaM = BETA_M_BASE * mieMultiplier;
  const betaMExt = betaM * MIE_EXTINCTION_RATIO;
  const g2 = mieG * mieG;
  const miePhaseNorm = (3 * (1 - g2)) / (8 * Math.PI * (2 + g2));
  const rayleighPhaseNorm = 3 / (16 * Math.PI);

  // Reusable scratch objects (zero per-pixel allocations)
  const lightTau: OpticalDepthOut = { r: 0, m: 0, o: 0, blocked: false };

  // Transmittance along the sun vector from the observer (for sun tint, disc & ground bounce)
  computeLightOpticalDepth(0, OBSERVER_Y, 0, sx, sy, sz, lightTau);
  const sunTransR = lightTau.blocked ? 0 : Math.exp(-(BETA_R_X * lightTau.r + betaMExt * lightTau.m + BETA_O_X * lightTau.o));
  const sunTransG = lightTau.blocked ? 0 : Math.exp(-(BETA_R_Y * lightTau.r + betaMExt * lightTau.m + BETA_O_Y * lightTau.o));
  const sunTransB = lightTau.blocked ? 0 : Math.exp(-(BETA_R_Z * lightTau.r + betaMExt * lightTau.m + BETA_O_Z * lightTau.o));

  const maxTrans = Math.max(sunTransR, sunTransG, sunTransB, 1e-4);
  const sunTint = new THREE.Color(
    clamp(sunTransR / maxTrans, 0, 1),
    clamp(sunTransG / maxTrans, 0, 1),
    clamp(sunTransB / maxTrans, 0, 1),
  );

  // Integrate single scattering for a unit direction (dx, dy, dz) -> writes [r, g, b] into outRgb
  const outRgb = [0, 0, 0];
  const integrateRay = (dx: number, dy: number, dz: number, includeSunDisc: boolean): void => {
    const tMax = intersectSphereFar(dy, R_ATMO);
    if (tMax <= 0) {
      outRgb[0] = 0;
      outRgb[1] = 0;
      outRgb[2] = 0;
      return;
    }

    const mu = dx * sx + dy * sy + dz * sz;
    const mu2 = mu * mu;
    const phaseR = rayleighPhaseNorm * (1 + mu2);
    const denom = Math.max(1e-4, 1 + g2 - 2 * mieG * mu);
    const phaseM = miePhaseNorm * ((1 + mu2) / (denom * Math.sqrt(denom)));

    let sumRR = 0;
    let sumRG = 0;
    let sumRB = 0;
    let sumMR = 0;
    let sumMG = 0;
    let sumMB = 0;

    let viewTauR = 0;
    let viewTauM = 0;
    let viewTauO = 0;

    for (let i = 0; i < PRIMARY_STEPS; i++) {
      const f0 = i / PRIMARY_STEPS;
      const f1 = (i + 1) / PRIMARY_STEPS;
      // Cluster steps slightly toward lower dense atmosphere for cleaner horizon gradients
      const t0 = tMax * Math.pow(f0, 1.25);
      const t1 = tMax * Math.pow(f1, 1.25);
      const dt = t1 - t0;
      const tMid = 0.5 * (t0 + t1);

      const px = dx * tMid;
      const py = OBSERVER_Y + dy * tMid;
      const pz = dz * tMid;
      const h = Math.max(0, Math.sqrt(px * px + py * py + pz * pz) - R_EARTH);

      const dR = Math.exp(-h / H_RAYLEIGH) * dt;
      const dM = Math.exp(-h / H_MIE) * dt;
      const dO = ozoneDensity(h) * dt;

      viewTauR += dR;
      viewTauM += dM;
      viewTauO += dO;

      computeLightOpticalDepth(px, py, pz, sx, sy, sz, lightTau);
      if (lightTau.blocked) continue;

      const totalR = viewTauR + lightTau.r;
      const totalM = viewTauM + lightTau.m;
      const totalO = viewTauO + lightTau.o;

      const aR = Math.exp(-(BETA_R_X * totalR + betaMExt * totalM + BETA_O_X * totalO));
      const aG = Math.exp(-(BETA_R_Y * totalR + betaMExt * totalM + BETA_O_Y * totalO));
      const aB = Math.exp(-(BETA_R_Z * totalR + betaMExt * totalM + BETA_O_Z * totalO));

      sumRR += aR * dR;
      sumRG += aG * dR;
      sumRB += aB * dR;

      sumMR += aR * dM;
      sumMG += aG * dM;
      sumMB += aB * dM;
    }

    let r = sunRadiance * radianceScale * (sumRR * BETA_R_X * phaseR + sumMR * betaM * phaseM);
    let g = sunRadiance * radianceScale * (sumRG * BETA_R_Y * phaseR + sumMG * betaM * phaseM);
    let b = sunRadiance * radianceScale * (sumRB * BETA_R_Z * phaseR + sumMB * betaM * phaseM);

    // Soft sky-bounce floor near horizon / shadowed air so deep twilight doesn't clip to pure black
    const twilightBoost = 0.012 + 0.028 * clamp(1 - sy * 2.2, 0, 1);
    r += 0.06 * twilightBoost;
    g += 0.11 * twilightBoost;
    b += 0.24 * twilightBoost;

    if (includeSunDisc && !lightTau.blocked) {
      const disc = smoothstep(0.99925, 0.99982, mu);
      if (disc > 0) {
        const boost = disc * sunDiscIntensity;
        r += sunTransR * boost;
        g += sunTransG * boost;
        b += sunTransB * boost;
      }
    }

    outRgb[0] = Number.isFinite(r) ? Math.max(0, r) : 0;
    outRgb[1] = Number.isFinite(g) ? Math.max(0, g) : 0;
    outRgb[2] = Number.isFinite(b) ? Math.max(0, b) : 0;
  };

  // Precompute exact horizon ring per azimuth column for seamless lower-hemisphere blending
  const horizonRingR = new Float32Array(width);
  const horizonRingG = new Float32Array(width);
  const horizonRingB = new Float32Array(width);
  const horizonElev = 0.015;
  const cosHE = Math.cos(horizonElev);
  const sinHE = Math.sin(horizonElev);

  let avgHorizR = 0;
  let avgHorizG = 0;
  let avgHorizB = 0;
  let avgHorizCount = 0;

  for (let x = 0; x < width; x++) {
    const u = (x + 0.5) / width;
    const phi = (u - 0.5) * Math.PI * 2;
    const dx = Math.cos(phi) * cosHE;
    const dz = Math.sin(phi) * cosHE;
    integrateRay(dx, sinHE, dz, false);
    horizonRingR[x] = outRgb[0];
    horizonRingG[x] = outRgb[1];
    horizonRingB[x] = outRgb[2];

    // Exclude direct solar glare cone from fog color average so fog stays natural around 360 deg
    const mu = dx * sx + sinHE * sy + dz * sz;
    if (mu < 0.85) {
      avgHorizR += outRgb[0];
      avgHorizG += outRgb[1];
      avgHorizB += outRgb[2];
      avgHorizCount++;
    }
  }

  if (avgHorizCount > 0) {
    avgHorizR /= avgHorizCount;
    avgHorizG /= avgHorizCount;
    avgHorizB /= avgHorizCount;
  }

  // Clamp fog horizon color softly below bloom threshold so FogExp2 never blooms the whole horizon
  const horizPeak = Math.max(avgHorizR, avgHorizG, avgHorizB, 1e-4);
  const horizClamp = horizPeak > 0.84 ? 0.84 / horizPeak : 1.0;
  const horizonColor = new THREE.Color(
    avgHorizR * horizClamp,
    avgHorizG * horizClamp,
    avgHorizB * horizClamp,
  );

  // Sample zenith color for hemisphere fill guidance
  integrateRay(0, 1, 0, false);
  const zenithColor = new THREE.Color(outRgb[0], outRgb[1], outRgb[2]);

  // Ground bounce radiance driven by sun elevation and transmitted sunlight
  const sunElevFactor = clamp(sy, 0.04, 1.0);
  const gBounceR = (sunTransR * 1.45 * sunElevFactor + avgHorizR * 0.45) * groundAlbedo[0];
  const gBounceG = (sunTransG * 1.45 * sunElevFactor + avgHorizG * 0.45) * groundAlbedo[1];
  const gBounceB = (sunTransB * 1.45 * sunElevFactor + avgHorizB * 0.45) * groundAlbedo[2];

  // Bake equirectangular HDR HalfFloat texture matching Three.js equirectUv(dir) with flipY = false
  const data = new Uint16Array(width * height * 4);
  const toHalf = THREE.DataUtils.toHalfFloat;
  const oneHalf = toHalf(1.0);

  for (let y = 0; y < height; y++) {
    const v = (y + 0.5) / height;
    const elev = (v - 0.5) * Math.PI;
    const sinE = Math.sin(elev);
    const cosE = Math.cos(elev);

    for (let x = 0; x < width; x++) {
      const idx = (y * width + x) * 4;
      let r: number;
      let g: number;
      let b: number;

      if (sinE >= 0) {
        const u = (x + 0.5) / width;
        const phi = (u - 0.5) * Math.PI * 2;
        const dx = Math.cos(phi) * cosE;
        const dz = Math.sin(phi) * cosE;
        integrateRay(dx, sinE, dz, true);
        r = outRgb[0];
        g = outRgb[1];
        b = outRgb[2];
      } else {
        // Blend smoothly from azimuth-matched horizon ring downward into ground bounce
        const t = Math.pow(clamp(-sinE, 0, 1), 0.36);
        r = horizonRingR[x] * (1 - t) + gBounceR * t;
        g = horizonRingG[x] * (1 - t) + gBounceG * t;
        b = horizonRingB[x] * (1 - t) + gBounceB * t;
      }

      data[idx] = toHalf(clamp(r, 0, HALF_FLOAT_SAFE_MAX));
      data[idx + 1] = toHalf(clamp(g, 0, HALF_FLOAT_SAFE_MAX));
      data[idx + 2] = toHalf(clamp(b, 0, HALF_FLOAT_SAFE_MAX));
      data[idx + 3] = oneHalf;
    }
  }

  const texture = new THREE.DataTexture(data, width, height, THREE.RGBAFormat, THREE.HalfFloatType);
  texture.mapping = THREE.EquirectangularReflectionMapping;
  texture.colorSpace = THREE.LinearSRGBColorSpace;
  texture.magFilter = THREE.LinearFilter;
  texture.minFilter = THREE.LinearFilter;
  texture.wrapS = THREE.RepeatWrapping;
  texture.wrapT = THREE.ClampToEdgeWrapping;
  texture.generateMipmaps = false;
  texture.flipY = false;
  texture.needsUpdate = true;

  const bakeMs = Number((performance.now() - tStart).toFixed(1));
  return { texture, horizonColor, zenithColor, sunTint, bakeMs };
}
