import * as THREE from 'three';

export interface ArchitecturalShaderUniforms {
  uInteriorGlow: { value: number };
  uAoDepth: { value: number };
}

export function createArchitecturalShaderUniforms(): ArchitecturalShaderUniforms {
  return {
    uInteriorGlow: { value: 0.14 },
    uAoDepth: { value: 0.85 },
  };
}

const GLSL_NOISE_HELPERS = /* glsl */ `
float archHash21(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}

float archValueNoise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  float a = archHash21(i);
  float b = archHash21(i + vec2(1.0, 0.0));
  float c = archHash21(i + vec2(0.0, 1.0));
  float d = archHash21(i + vec2(1.0, 1.0));
  return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}
`;

function injectWorldVaryings(shader: THREE.WebGLProgramParametersWithUniforms): void {
  shader.vertexShader = shader.vertexShader
    .replace(
      '#include <common>',
      `#include <common>
varying vec3 vArchWorldPos;
varying vec3 vArchWorldNormal;`,
    )
    .replace(
      '#include <worldpos_vertex>',
      `#include <worldpos_vertex>
vec4 archWp = vec4(transformed, 1.0);
#ifdef USE_INSTANCING
  archWp = instanceMatrix * archWp;
#endif
archWp = modelMatrix * archWp;
vArchWorldPos = archWp.xyz;
vec3 archWn = objectNormal;
#ifdef USE_INSTANCING
  archWn = mat3(instanceMatrix) * archWn;
#endif
vArchWorldNormal = normalize(mat3(modelMatrix) * archWn);`,
    );
}

/**
 * Upgrades architectural glass materials (curtain walls, faculty ribbon windows, cobalt Rektorat glazing)
 * with world-space anodized aluminum mullions/transoms, procedural multi-room interior depth,
 * venetian blinds, Fresnel sky sheen, and warm interior office lights synchronized to time of day.
 */
export function applyArchitecturalGlassShader(
  mat: THREE.MeshStandardMaterial,
  uniforms: ArchitecturalShaderUniforms,
  variant: 'dark' | 'cobalt' = 'dark',
): void {
  mat.customProgramCacheKey = () => `ub-arch-glass-v2-${variant}`;
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uInteriorGlow = uniforms.uInteriorGlow;
    shader.uniforms.uAoDepth = uniforms.uAoDepth;
    injectWorldVaryings(shader);

    shader.fragmentShader = shader.fragmentShader
      .replace(
        '#include <common>',
        `#include <common>
uniform float uInteriorGlow;
uniform float uAoDepth;
varying vec3 vArchWorldPos;
varying vec3 vArchWorldNormal;
${GLSL_NOISE_HELPERS}`,
      )
      .replace(
        '#include <color_fragment>',
        `#include <color_fragment>
{
  vec3 awN = normalize(vArchWorldNormal);
  float isVertical = 1.0 - smoothstep(0.45, 0.78, abs(awN.y));
  float wallU = (abs(awN.x) > abs(awN.z)) ? vArchWorldPos.z : vArchWorldPos.x;
  float wallV = vArchWorldPos.y;

  // World-space architectural mullion & transom grid (1.55m bay x 1.78m pane height)
  float bayW = 1.55;
  float paneH = 1.78;
  float floorH = 3.55;

  float uCell = fract(wallU / bayW);
  float vCell = fract(wallV / paneH);
  float floorCell = fract((wallV - 0.52) / floorH);

  float dU = min(uCell, 1.0 - uCell);
  float dV = min(vCell, 1.0 - vCell);
  float dFloor = min(floorCell, 1.0 - floorCell);

  float vMullion = 1.0 - smoothstep(0.022, 0.044, dU);
  float hTransom = 1.0 - smoothstep(0.020, 0.042, dV);
  float spandrel = 1.0 - smoothstep(0.032, 0.068, dFloor);
  float frameMask = clamp(max(max(vMullion, hTransom), spandrel * 0.92), 0.0, 1.0) * isVertical;

  // Per-room deterministic interior depth, venetian blinds & ceiling slab reflection
  vec2 roomIdx = vec2(floor(wallU / (bayW * 2.0)), floor(wallV / floorH));
  float roomSeed = archHash21(roomIdx + floor(vArchWorldPos.xz * 0.04));
  float paneSeed = archHash21(vec2(floor(wallU / bayW), floor(wallV / paneH)));

  float blindDrop = mix(0.28, 0.74, roomSeed);
  float blindMask = smoothstep(blindDrop - 0.05, blindDrop + 0.04, floorCell) * step(0.32, roomSeed);
  float blindSlats = 0.88 + 0.12 * sin(wallV * 36.0);

  // Subtle architectural recessed glass depth gradient (darker at bottom, sky-tinted at top)
  float skyGrad = smoothstep(0.08, 0.96, vCell);
  vec3 viewDirW = normalize(cameraPosition - vArchWorldPos);
  float fresnel = pow(1.0 - clamp(abs(dot(awN, viewDirW)), 0.0, 1.0), 3.8);

  vec3 deepGlass = ${
    variant === 'cobalt'
      ? 'vec3(0.032, 0.11, 0.28)'
      : 'vec3(0.032, 0.058, 0.095)'
  };
  vec3 skyReflect = ${
    variant === 'cobalt'
      ? 'vec3(0.16, 0.36, 0.64)'
      : 'vec3(0.13, 0.23, 0.34)'
  };
  // Subdued interior venetian blinds so panes keep rich dark glazing contrast
  vec3 blindCol = mix(vec3(0.20, 0.23, 0.27), vec3(0.32, 0.30, 0.26), paneSeed) * blindSlats;

  vec3 paneRgb = mix(deepGlass, skyReflect, clamp(skyGrad * 0.22 + fresnel * 0.42, 0.0, 0.64));
  paneRgb = mix(paneRgb, blindCol, blindMask * 0.34 * isVertical);

  // Crisp satin anodized aluminum / dark champagne mullions
  vec3 mullionCol = ${
    variant === 'cobalt'
      ? 'vec3(0.68, 0.72, 0.77)'
      : 'vec3(0.40, 0.43, 0.47)'
  };
  diffuseColor.rgb = mix(paneRgb, mullionCol, frameMask);
}`,
      )
      .replace(
        '#include <roughnessmap_fragment>',
        `#include <roughnessmap_fragment>
{
  vec3 awN2 = normalize(vArchWorldNormal);
  float isVert2 = 1.0 - smoothstep(0.45, 0.78, abs(awN2.y));
  float wU2 = (abs(awN2.x) > abs(awN2.z)) ? vArchWorldPos.z : vArchWorldPos.x;
  float dU2 = min(fract(wU2 / 1.55), 1.0 - fract(wU2 / 1.55));
  float dV2 = min(fract(vArchWorldPos.y / 1.78), 1.0 - fract(vArchWorldPos.y / 1.78));
  float fMask2 = max(1.0 - smoothstep(0.022, 0.044, dU2), 1.0 - smoothstep(0.020, 0.042, dV2)) * isVert2;
  roughnessFactor = mix(0.11, 0.44, fMask2);
}`,
      )
      .replace(
        '#include <emissivemap_fragment>',
        `#include <emissivemap_fragment>
{
  vec3 awN3 = normalize(vArchWorldNormal);
  float isVert3 = 1.0 - smoothstep(0.45, 0.78, abs(awN3.y));
  float wU3 = (abs(awN3.x) > abs(awN3.z)) ? vArchWorldPos.z : vArchWorldPos.x;
  float dU3 = min(fract(wU3 / 1.55), 1.0 - fract(wU3 / 1.55));
  float dV3 = min(fract(vArchWorldPos.y / 1.78), 1.0 - fract(vArchWorldPos.y / 1.78));
  float fMask3 = max(1.0 - smoothstep(0.022, 0.044, dU3), 1.0 - smoothstep(0.020, 0.042, dV3)) * isVert3;

  vec2 roomIdx3 = vec2(floor(wU3 / 3.10), floor(vArchWorldPos.y / 3.55));
  float roomLitRand = archHash21(roomIdx3 + floor(vArchWorldPos.xz * 0.04) * 3.17);
  // Keep realistic lit-vs-dark room contrast (~35% offices illuminated at golden hour)
  float litThreshold = mix(0.88, 0.64, uInteriorGlow);
  float isLit = smoothstep(litThreshold, litThreshold + 0.06, roomLitRand);

  float floorCell3 = fract((vArchWorldPos.y - 0.52) / 3.55);
  float ceilingGlow = smoothstep(0.22, 0.88, floorCell3);
  vec3 warmOffice = mix(vec3(1.0, 0.68, 0.30), vec3(0.95, 0.80, 0.54), fract(roomLitRand * 17.3));
  float glowAmt = isLit * (1.0 - fMask3) * isVert3 * (0.24 + 0.76 * ceilingGlow) * uInteriorGlow * 0.44;
  totalEmissiveRadiance += warmOffice * glowAmt;
}`,
      );
  };
  mat.needsUpdate = true;
}

/**
 * Upgrades UB campus building walls, cornices, fins, and trims with:
 * - Grounded dark architectural stone foundation plinth (y = 0..0.72m) & contact AO
 * - Crisp horizontal floor-slab reveal & precast bay shadow rhythm (3.55m x 4.8m)
 * - Gentle vertical sky-exposure lift & downward soffit bounce shadow
 * - Macro spatial patina variation so large blocks feel hand-built, never flat CAD
 */
export function applyCampusWallShader(
  mat: THREE.MeshStandardMaterial,
  uniforms: ArchitecturalShaderUniforms,
  options?: { isBrick?: boolean },
): void {
  const isBrick = options?.isBrick ?? false;
  mat.customProgramCacheKey = () => `ub-arch-wall-v3-${isBrick ? 'brick' : 'plaster'}`;
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uAoDepth = uniforms.uAoDepth;
    injectWorldVaryings(shader);

    shader.fragmentShader = shader.fragmentShader
      .replace(
        '#include <common>',
        `#include <common>
uniform float uAoDepth;
varying vec3 vArchWorldPos;
varying vec3 vArchWorldNormal;
${GLSL_NOISE_HELPERS}`,
      )
      .replace(
        '#include <color_fragment>',
        `#include <color_fragment>
{
  vec3 wn = normalize(vArchWorldNormal);
  float y = vArchWorldPos.y;
  float isWall = 1.0 - smoothstep(0.45, 0.75, abs(wn.y));
  float wallU = (abs(wn.x) > abs(wn.z)) ? vArchWorldPos.z : vArchWorldPos.x;

  // 1. Ground contact AO & rain-splash darkening (anchors buildings solidly to terrain/plaza)
  float groundAo = mix(1.0 - 0.34 * uAoDepth, 1.0, smoothstep(0.0, 2.3, y));

  // 2. Crisp architectural floor-slab beam reveal & drip shadow every 3.55m + vertical precast bay joint (4.8m)
  float fFrac = fract((y - 0.52) / 3.55);
  float slabCrease = 1.0 - (1.0 - smoothstep(0.0, 0.085, fFrac)) * 0.11 * isWall * smoothstep(1.4, 3.6, y);
  float slabLip = 1.0 + (1.0 - smoothstep(0.92, 0.99, 1.0 - fFrac)) * 0.03 * isWall * smoothstep(2.0, 4.0, y);
  float bayD = min(fract(wallU / 4.8), 1.0 - fract(wallU / 4.8));
  float bayJoint = 1.0 - (1.0 - smoothstep(0.008, 0.020, bayD)) * ${isBrick ? '0.025' : '0.055'} * isWall;

  // 3. Soft vertical sun-exposure lift on taller facades + deeper underside soffit shadow
  float heightLift = mix(0.95, 1.045, clamp(y / 32.0, 0.0, 1.0));
  float soffitShade = mix(1.0, 0.68, smoothstep(-0.2, -0.75, wn.y));

  // 4. Organic spatial macro-weathering & subtle warm/cool architectural stone patina
  float macroNoise = archValueNoise(vArchWorldPos.xz * 0.065 + vec2(y * 0.04, 0.0));
  float dripNoise = archValueNoise(vec2(wallU * 0.65, y * 0.14));
  float patina = mix(0.945, 1.035, macroNoise) * mix(0.965, 1.02, dripNoise);

  vec3 tintShift = ${
    isBrick
      ? 'mix(vec3(0.96, 0.92, 0.90), vec3(1.05, 1.00, 0.95), macroNoise)'
      : 'mix(vec3(0.985, 0.99, 1.01), vec3(1.02, 1.005, 0.98), macroNoise)'
  };

  vec3 shaded = diffuseColor.rgb * groundAo * slabCrease * slabLip * bayJoint * heightLift * soffitShade * patina * tintShift;

  // 5. Architectural granite foundation plinth band (y < 0.72m) on non-brick vertical facades
  ${
    isBrick
      ? ''
      : `float plinthMask = (1.0 - smoothstep(0.64, 0.76, y)) * isWall;
  float plinthCap = (1.0 - smoothstep(0.0, 0.07, abs(y - 0.72))) * isWall;
  vec3 graniteBase = mix(vec3(0.24, 0.25, 0.27), vec3(0.30, 0.31, 0.33), dripNoise);
  shaded = mix(shaded, graniteBase, plinthMask * 0.78);
  shaded *= (1.0 - plinthCap * 0.16);`
  }

  diffuseColor.rgb = shaded;
}`,
      );
  };
  mat.needsUpdate = true;
}

/**
 * Upgrades the surrounding Malang neighborhood context buildings (Context_Walls_*)
 * with zero extra draw calls: adds per-building warm plaster variation, grounded stone plinths,
 * recessed residential/shophouse window bays with frames & shutters, and warm evening window lights.
 */
export function applyContextNeighborhoodWallShader(
  mat: THREE.MeshStandardMaterial,
  uniforms: ArchitecturalShaderUniforms,
): void {
  mat.customProgramCacheKey = () => 'ub-context-neighborhood-v2';
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uInteriorGlow = uniforms.uInteriorGlow;
    shader.uniforms.uAoDepth = uniforms.uAoDepth;
    injectWorldVaryings(shader);

    shader.fragmentShader = shader.fragmentShader
      .replace(
        '#include <common>',
        `#include <common>
uniform float uInteriorGlow;
uniform float uAoDepth;
varying vec3 vArchWorldPos;
varying vec3 vArchWorldNormal;
${GLSL_NOISE_HELPERS}`,
      )
      .replace(
        '#include <color_fragment>',
        `#include <color_fragment>
{
  vec3 wn = normalize(vArchWorldNormal);
  float y = vArchWorldPos.y;
  float isWall = 1.0 - smoothstep(0.42, 0.72, abs(wn.y));

  // Per-house deterministic plaster variation (11m neighborhood cells)
  vec2 houseCell = floor(vArchWorldPos.xz / 11.0);
  float hRand = archHash21(houseCell);
  float hRand2 = archHash21(houseCell + vec2(17.3, 9.1));

  vec3 houseTint = mix(
    mix(vec3(1.03, 0.98, 0.91), vec3(0.95, 0.97, 0.99), hRand),
    mix(vec3(1.04, 0.92, 0.84), vec3(0.93, 0.96, 0.90), hRand),
    step(0.62, hRand2)
  );

  float groundAo = mix(1.0 - 0.30 * uAoDepth, 1.0, smoothstep(0.0, 1.8, y));
  float wallNoise = archValueNoise(vArchWorldPos.xz * 0.14 + vec2(0.0, y * 0.2));
  vec3 wallRgb = diffuseColor.rgb * houseTint * groundAo * mix(0.94, 1.04, wallNoise);

  // Dark stone/concrete base plinth (y < 0.55m)
  float plinthMask = (1.0 - smoothstep(0.48, 0.58, y)) * isWall;
  wallRgb = mix(wallRgb, wallRgb * vec3(0.56, 0.57, 0.58), plinthMask);

  // Subtle floor ledge band every 3.2m
  float floorH = 3.2;
  float fV = fract((y - 0.45) / floorH);
  float ledgeMask = (1.0 - smoothstep(0.0, 0.055, min(fV, 1.0 - fV))) * isWall * smoothstep(2.4, 3.1, y);
  wallRgb = mix(wallRgb, wallRgb * 0.84, ledgeMask);

  // Procedural Javanese house / shophouse window bays (2.75m horizontal x 3.2m floor rhythm)
  float wallU = (abs(wn.x) > abs(wn.z)) ? vArchWorldPos.z : vArchWorldPos.x;
  float bayU = fract(wallU / 2.75);
  float winIdx = floor(wallU / 2.75) + floor((y - 0.45) / floorH) * 31.0;
  float winSkip = step(0.18, archHash21(vec2(winIdx, hRand * 29.0)));

  // Window outer trim frame vs inner dark reflective glass
  float inFrameU = step(0.24, bayU) * step(bayU, 0.76);
  float inFrameV = step(0.28, fV) * step(fV, 0.76);
  float inGlassU = step(0.29, bayU) * step(bayU, 0.71);
  float inGlassV = step(0.33, fV) * step(fV, 0.71);

  float aboveGround = smoothstep(0.95, 1.15, y);
  float frameMask = inFrameU * inFrameV * isWall * aboveGround * winSkip;
  float glassMask = inGlassU * inGlassV * isWall * aboveGround * winSkip;

  // Center vertical window mullion
  float midBar = (1.0 - smoothstep(0.015, 0.032, abs(bayU - 0.50))) * glassMask;

  // Warm wood or crisp white window frame
  vec3 trimCol = (hRand2 > 0.45) ? vec3(0.36, 0.24, 0.16) : vec3(0.88, 0.87, 0.84);
  vec3 glassCol = mix(vec3(0.09, 0.13, 0.18), vec3(0.18, 0.26, 0.34), smoothstep(0.33, 0.71, fV));

  wallRgb = mix(wallRgb, trimCol, frameMask * (1.0 - glassMask));
  wallRgb = mix(wallRgb, glassCol, glassMask * (1.0 - midBar));
  wallRgb = mix(wallRgb, trimCol, midBar);

  diffuseColor.rgb = wallRgb;
}`,
      )
      .replace(
        '#include <emissivemap_fragment>',
        `#include <emissivemap_fragment>
{
  vec3 wn2 = normalize(vArchWorldNormal);
  float y2 = vArchWorldPos.y;
  float isWall2 = 1.0 - smoothstep(0.42, 0.72, abs(wn2.y));
  float wallU2 = (abs(wn2.x) > abs(wn2.z)) ? vArchWorldPos.z : vArchWorldPos.x;
  float bayU2 = fract(wallU2 / 2.75);
  float fV2 = fract((y2 - 0.45) / 3.2);
  float inGlass2 = step(0.29, bayU2) * step(bayU2, 0.71) * step(0.33, fV2) * step(fV2, 0.71) * isWall2 * smoothstep(0.95, 1.15, y2);
  float litRand2 = archHash21(vec2(floor(wallU2 / 2.75), floor((y2 - 0.45) / 3.2)) + floor(vArchWorldPos.xz / 11.0));
  float isLit2 = smoothstep(0.68, 0.76, litRand2);
  totalEmissiveRadiance += vec3(1.0, 0.78, 0.45) * inGlass2 * isLit2 * uInteriorGlow * 0.48;
}`,
      );
  };
  mat.needsUpdate = true;
}

/**
 * Upgrades clay tile, slate, and standing-seam metal roofs with per-roof kiln/patina variation
 * and subtle ridge-to-eave sun exposure gradient so hipped roofs look authentic from street & drone views.
 */
export function applyArchitecturalRoofShader(
  mat: THREE.MeshStandardMaterial,
  uniforms: ArchitecturalShaderUniforms,
): void {
  mat.customProgramCacheKey = () => 'ub-arch-roof-v2';
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uAoDepth = uniforms.uAoDepth;
    injectWorldVaryings(shader);

    shader.fragmentShader = shader.fragmentShader
      .replace(
        '#include <common>',
        `#include <common>
uniform float uAoDepth;
varying vec3 vArchWorldPos;
varying vec3 vArchWorldNormal;
${GLSL_NOISE_HELPERS}`,
      )
      .replace(
        '#include <color_fragment>',
        `#include <color_fragment>
{
  vec3 wn = normalize(vArchWorldNormal);
  vec2 roofCell = floor(vArchWorldPos.xz / 15.0);
  float roofTone = archHash21(roofCell);
  float tileWeath = archValueNoise(vArchWorldPos.xz * 0.22);

  // Sun-warmed roof crests vs slightly deeper shaded eaves
  float slopeLit = mix(0.86, 1.07, clamp(wn.y, 0.0, 1.0));
  float roofVar = mix(0.90, 1.08, roofTone) * mix(0.93, 1.04, tileWeath);
  diffuseColor.rgb *= slopeLit * roofVar;
}`,
      );
  };
  mat.needsUpdate = true;
}
