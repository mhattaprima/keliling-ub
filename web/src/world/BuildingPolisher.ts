import * as THREE from 'three';
import type { Landmark, TimePreset } from '../types';
import {
  extractRoofRidgesFromTriangles,
  getArchitecturalLightingProfile,
  type RoofApex,
  type RidgeSegment,
} from './buildingPolishMath';
import type { CollisionSystem } from './CollisionSystem';

export interface BuildingPolishStats {
  ridgeCaps: number;
  roofFinials: number;
  architecturalBollards: number;
  wayfindingTotems: number;
  skylineBeacons: number;
}

export interface BuildingPolishHandle {
  group: THREE.Group;
  stats: BuildingPolishStats;
  setTimePreset(preset: TimePreset): void;
  update(elapsedSec: number): void;
  dispose(): void;
}

const ROOF_MESH_PREFIXES = [
  'UB_Faculties_Roofs_Terracotta',
  'UB_Faculties_Roofs_DarkBrown',
  'UB_Faculties_Roofs_Slate',
  'Context_Roofs_Terracotta',
  'Context_Roofs_DarkBrown',
];

const HERO_VIEW_APPROACH: Record<string, [number, number]> = {
  'gapura-veteran': [-56.2, 392.0],
  rektorat: [-28.0, -18.0],
  'bundaran-ub': [42.0, 28.0],
  feb: [24.0, -34.0],
  filkom: [42.0, 178.0],
  'masjid-raden-patah': [156.0, -66.0],
  'samantha-krida': [210.0, 56.0],
  'gor-pertamina': [250.0, 122.0],
  'perpustakaan-pusat': [24.0, 74.0],
  widyaloka: [8.0, -72.0],
  fh: [-12.0, -124.0],
  fia: [72.0, -270.0],
  fk: [-42.0, 148.0],
  fisip: [-186.0, -206.0],
  fmipa: [-186.0, -138.0],
  ft: [18.0, -360.0],
  fapet: [124.0, -6.0],
  vokasi: [228.0, 316.0],
};

const CURATED_TOTEM_SPOTS: Record<string, { x: number; z: number; faceX: number; faceZ: number }> = {
  // Western sidewalk beside Gapura bollards, completely clear of asphalt traffic lanes
  'gapura-veteran': { x: -64.4, z: 382.5, faceX: -54.0, faceZ: 394.0 },
  // Open plaza corner beside FILKOM walkway, well clear of the curtain-wall glass facade
  filkom: { x: 46.5, z: 185.5, faceX: 32.0, faceZ: 186.0 },
  // Ceremonial walkway edge framing Gedung Rektorat & Lapangan Rektorat
  rektorat: { x: -16.0, z: -26.5, faceX: 10.0, faceZ: -16.0 },
  'bundaran-ub': { x: 47.0, z: 26.0, faceX: 35.0, faceZ: 36.0 },
  feb: { x: 18.0, z: -36.0, faceX: 30.0, faceZ: -24.0 },
  'masjid-raden-patah': { x: 160.0, z: -68.0, faceX: 146.0, faceZ: -58.0 },
  'samantha-krida': { x: 214.0, z: 58.0, faceX: 204.0, faceZ: 60.0 },
  'perpustakaan-pusat': { x: 22.0, z: 72.0, faceX: 36.0, faceZ: 72.0 },
  widyaloka: { x: 6.0, z: -70.0, faceX: 18.0, faceZ: -72.0 },
};

function collectWorldTrianglePositions(mesh: THREE.Mesh): Float32Array {
  const geom = mesh.geometry;
  const posAttr = geom.getAttribute('position');
  if (!posAttr || posAttr.count < 3) return new Float32Array(0);

  mesh.updateMatrixWorld(true);
  const m = mesh.matrixWorld;
  const index = geom.index;
  const v = new THREE.Vector3();

  if (index) {
    const triCount = Math.floor(index.count / 3);
    const out = new Float32Array(triCount * 9);
    for (let t = 0; t < triCount; t++) {
      for (let k = 0; k < 3; k++) {
        v.fromBufferAttribute(posAttr, index.getX(t * 3 + k)).applyMatrix4(m);
        const o = t * 9 + k * 3;
        out[o] = v.x;
        out[o + 1] = v.y;
        out[o + 2] = v.z;
      }
    }
    return out;
  }

  const triCount = Math.floor(posAttr.count / 3);
  const out = new Float32Array(triCount * 9);
  for (let t = 0; t < triCount; t++) {
    for (let k = 0; k < 3; k++) {
      v.fromBufferAttribute(posAttr, t * 3 + k).applyMatrix4(m);
      const o = t * 9 + k * 3;
      out[o] = v.x;
      out[o + 1] = v.y;
      out[o + 2] = v.z;
    }
  }
  return out;
}

/** Creates a crisp high-resolution canvas texture for a UB Wayfinding Totem directory face. */
function createTotemSignTexture(
  shortTitle: string,
  subtitle: string,
  category: string,
  maxAnisotropy: number,
): THREE.CanvasTexture {
  const canvas = document.createElement('canvas');
  canvas.width = 512;
  canvas.height = 768;
  const ctx = canvas.getContext('2d')!;

  // Deep UB Navy architectural monolith background
  const grad = ctx.createLinearGradient(0, 0, 0, 768);
  grad.addColorStop(0, '#0b2149');
  grad.addColorStop(0.55, '#102e63');
  grad.addColorStop(1, '#081836');
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 512, 768);

  // Gold top & bottom architectural accent bars
  ctx.fillStyle = '#e0ad2e';
  ctx.fillRect(0, 0, 512, 26);
  ctx.fillRect(34, 158, 444, 7);
  ctx.fillRect(0, 740, 512, 28);

  // Subtle geometric Majapahit corner lines
  ctx.strokeStyle = 'rgba(224, 173, 46, 0.42)';
  ctx.lineWidth = 3;
  ctx.strokeRect(20, 40, 472, 686);

  // Header brand
  ctx.fillStyle = '#f6d57c';
  ctx.font = '800 26px "Segoe UI", system-ui, sans-serif';
  ctx.textAlign = 'center';
  ctx.fillText('UNIVERSITAS BRAWIJAYA', 256, 92);

  ctx.fillStyle = 'rgba(247, 245, 240, 0.88)';
  ctx.font = '700 19px "Segoe UI", system-ui, sans-serif';
  ctx.fillText(`KAMPUS I MALANG  •  ${category.toUpperCase()}`, 256, 130);

  // Primary short title (bold high-contrast signage legible at 20m)
  ctx.fillStyle = '#ffffff';
  const titleSize = shortTitle.length > 12 ? 52 : shortTitle.length > 8 ? 64 : 78;
  ctx.font = `900 ${titleSize}px "Segoe UI", system-ui, sans-serif`;
  ctx.fillText(shortTitle.toUpperCase(), 256, 272, 436);

  // Wrapped full landmark name
  ctx.fillStyle = '#edf2f9';
  ctx.font = '600 30px "Segoe UI", system-ui, sans-serif';
  const words = subtitle.split(/\s+/);
  const lines: string[] = [];
  let current = '';
  for (const w of words) {
    const test = current ? `${current} ${w}` : w;
    if (ctx.measureText(test).width > 410 && current) {
      lines.push(current);
      current = w;
    } else {
      current = test;
    }
  }
  if (current) lines.push(current);

  let y = 352;
  for (const line of lines.slice(0, 4)) {
    ctx.fillText(line, 256, y, 424);
    y += 44;
  }

  // Stylized campus directional footer graphic
  ctx.fillStyle = 'rgba(255, 255, 255, 0.10)';
  ctx.fillRect(40, 562, 432, 132);
  ctx.fillStyle = '#f6d57c';
  ctx.font = '800 23px "Segoe UI", system-ui, sans-serif';
  ctx.fillText('ZONA PEDESTRIAN & BEAM UB', 256, 616);
  ctx.fillStyle = '#dbe4f0';
  ctx.font = '600 21px "Segoe UI", system-ui, sans-serif';
  ctx.fillText('Jl. Veteran • Malang 65145', 256, 658);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = Math.min(8, maxAnisotropy);
  tex.needsUpdate = true;
  return tex;
}

/**
 * Builds sculpted 3D Javanese roof-peak finial (mahkota bubungan) via LatheGeometry.
 */
function createRoofFinialGeometry(): THREE.LatheGeometry {
  const pts = [
    new THREE.Vector2(0.0, 0.0),
    new THREE.Vector2(0.32, 0.0),
    new THREE.Vector2(0.30, 0.14),
    new THREE.Vector2(0.20, 0.24),
    new THREE.Vector2(0.24, 0.36),
    new THREE.Vector2(0.14, 0.54),
    new THREE.Vector2(0.17, 0.66),
    new THREE.Vector2(0.07, 0.88),
    new THREE.Vector2(0.02, 1.06),
    new THREE.Vector2(0.0, 1.12),
  ];
  const geom = new THREE.LatheGeometry(pts, 10);
  geom.computeVertexNormals();
  return geom;
}

/**
 * Builds curved clay/bronze roof ridge tile cross-section extruded along Z (unit length 1m).
 */
function createRidgeCapGeometry(): THREE.BufferGeometry {
  const shape = new THREE.Shape();
  shape.moveTo(-0.22, -0.06);
  shape.quadraticCurveTo(0.0, 0.24, 0.22, -0.06);
  shape.lineTo(0.18, -0.10);
  shape.quadraticCurveTo(0.0, 0.15, -0.18, -0.10);
  shape.closePath();

  const geom = new THREE.ExtrudeGeometry(shape, {
    depth: 1.0,
    bevelEnabled: false,
    curveSegments: 6,
  });
  geom.translate(0, 0, -0.5);
  geom.computeVertexNormals();
  return geom;
}

/**
 * Polishes the loaded Kampus I UB 3D models with mathematically anchored 3D architectural details:
 * 1. Sculpted 3D roof ridge caps (bubungan genteng) & Javanese roof-peak finials on sloped roofs
 * 2. Composite 5-part UB architectural wayfinding totems at major faculty plazas
 * 3. Grounded composite architectural uplight bollards framing iconic hero landmarks
 * 4. Subtle skyline rooftop beacons on the tallest campus towers
 */
export function buildCampusArchitecturalPolish(
  heroGroup: THREE.Group,
  buildingsGroup: THREE.Group,
  landmarks: Landmark[],
  collision: CollisionSystem,
  renderer: THREE.WebGLRenderer,
): BuildingPolishHandle {
  const group = new THREE.Group();
  group.name = 'World_Architectural_Polish';

  const ownedGeometries: THREE.BufferGeometry[] = [];
  const ownedMaterials: THREE.Material[] = [];
  const ownedTextures: THREE.Texture[] = [];

  const maxAniso = renderer.capabilities.getMaxAnisotropy();

  // Shared calibrated PBR materials (distinct roughness & metalness contrast between adjacent parts)
  const ridgeMat = new THREE.MeshStandardMaterial({
    name: 'polish_roof_ridge_terracotta',
    color: 0x6b2f1d,
    roughness: 0.72,
    metalness: 0.06,
  });
  const finialMat = new THREE.MeshStandardMaterial({
    name: 'polish_roof_finial_bronze',
    color: 0x8a5b2c,
    roughness: 0.34,
    metalness: 0.68,
    envMapIntensity: 1.35,
  });
  const graniteBaseMat = new THREE.MeshStandardMaterial({
    name: 'polish_granite_base',
    color: 0x26292f,
    roughness: 0.64,
    metalness: 0.08,
  });
  const navyBodyMat = new THREE.MeshStandardMaterial({
    name: 'polish_totem_navy',
    color: 0x102a5c,
    roughness: 0.42,
    metalness: 0.35,
    envMapIntensity: 1.15,
  });
  const goldTrimMat = new THREE.MeshStandardMaterial({
    name: 'polish_architectural_gold',
    color: 0xd4a024,
    roughness: 0.24,
    metalness: 0.86,
    envMapIntensity: 1.45,
  });
  const bronzePostMat = new THREE.MeshStandardMaterial({
    name: 'polish_bollard_bronze',
    color: 0x2b2826,
    roughness: 0.38,
    metalness: 0.72,
    envMapIntensity: 1.2,
  });
  const warmGlowMat = new THREE.MeshStandardMaterial({
    name: 'polish_architectural_uplight_glow',
    color: 0xfff0cc,
    emissive: new THREE.Color(0xffbd59),
    emissiveIntensity: 0.55,
    roughness: 0.18,
    metalness: 0.0,
  });
  const beaconRedMat = new THREE.MeshStandardMaterial({
    name: 'polish_aviation_beacon',
    color: 0xff3b30,
    emissive: new THREE.Color(0xff2a1f),
    emissiveIntensity: 1.6,
    roughness: 0.2,
    metalness: 0.1,
  });

  ownedMaterials.push(
    ridgeMat,
    finialMat,
    graniteBaseMat,
    navyBodyMat,
    goldTrimMat,
    bronzePostMat,
    warmGlowMat,
    beaconRedMat,
  );

  // -------------------------------------------------------------------------
  // 1. Extract real 3D Roof Ridges & Peak Finials from campus + hero roofs
  // -------------------------------------------------------------------------
  const allRidges: RidgeSegment[] = [];
  const allApexes: RoofApex[] = [];

  const scanRootForRoofs = (root: THREE.Object3D, onlyMatchingNames: boolean) => {
    root.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      const nameMatch =
        !onlyMatchingNames ||
        ROOF_MESH_PREFIXES.some((p) => obj.name.startsWith(p));
      if (!nameMatch) return;

      const tris = collectWorldTrianglePositions(obj);
      if (tris.length < 9) return;
      const features = extractRoofRidgesFromTriangles(tris, {
        minY: 4.5,
        minRidgeLength: 1.6,
        maxRidges: onlyMatchingNames ? 220 : 80,
        maxApexes: onlyMatchingNames ? 90 : 30,
      });
      allRidges.push(...features.ridges);
      allApexes.push(...features.apexes);
    });
  };

  scanRootForRoofs(buildingsGroup, true);
  // Also scan iconic hero pitched roofs (Rektorat joglo, Widyaloka, Perpustakaan)
  for (const heroName of ['Hero_Rektorat', 'Hero_Widyaloka', 'Hero_Perpustakaan_Pusat']) {
    const hObj = heroGroup.getObjectByName(heroName);
    if (hObj) scanRootForRoofs(hObj, false);
  }

  // Deduplicate nearby apexes within 0.8m
  const dedupedApexes: RoofApex[] = [];
  for (const ap of allApexes) {
    let dup = false;
    for (let i = 0; i < dedupedApexes.length; i++) {
      const o = dedupedApexes[i];
      if (Math.hypot(ap.x - o.x, ap.z - o.z) < 0.85 && Math.abs(ap.y - o.y) < 0.85) {
        dup = true;
        break;
      }
    }
    if (!dup && dedupedApexes.length < 220) {
      dedupedApexes.push(ap);
    }
  }

  const cappedRidges = allRidges.slice(0, 720);
  const dummy = new THREE.Object3D();
  const p0 = new THREE.Vector3();
  const p1 = new THREE.Vector3();
  const mid = new THREE.Vector3();
  const dir = new THREE.Vector3();
  const up = new THREE.Vector3(0, 1, 0);
  const quat = new THREE.Quaternion();
  const lookMat = new THREE.Matrix4();

  if (cappedRidges.length > 0) {
    const ridgeGeom = createRidgeCapGeometry();
    ownedGeometries.push(ridgeGeom);
    const ridgeInst = new THREE.InstancedMesh(ridgeGeom, ridgeMat, cappedRidges.length);
    ridgeInst.name = 'Polish_Roof_Ridge_Caps';
    ridgeInst.castShadow = false;
    ridgeInst.receiveShadow = true;

    for (let i = 0; i < cappedRidges.length; i++) {
      const r = cappedRidges[i];
      p0.set(r.x0, r.y0, r.z0);
      p1.set(r.x1, r.y1, r.z1);
      mid.addVectors(p0, p1).multiplyScalar(0.5);
      dir.subVectors(p1, p0).normalize();
      // Align local +Z along ridge segment
      if (Math.abs(dir.y) > 0.98) {
        quat.identity();
      } else {
        lookMat.lookAt(p1, p0, up);
        quat.setFromRotationMatrix(lookMat);
      }
      dummy.position.set(mid.x, mid.y + 0.03, mid.z);
      dummy.quaternion.copy(quat);
      dummy.scale.set(1.0, 1.0, r.length + 0.16);
      dummy.updateMatrix();
      ridgeInst.setMatrixAt(i, dummy.matrix);
    }
    ridgeInst.instanceMatrix.needsUpdate = true;
    ridgeInst.computeBoundingSphere();
    ridgeInst.matrixAutoUpdate = false;
    group.add(ridgeInst);
  }

  if (dedupedApexes.length > 0) {
    const finialGeom = createRoofFinialGeometry();
    ownedGeometries.push(finialGeom);
    const finialInst = new THREE.InstancedMesh(finialGeom, finialMat, dedupedApexes.length);
    finialInst.name = 'Polish_Roof_Finials';
    finialInst.castShadow = false;
    finialInst.receiveShadow = true;

    for (let i = 0; i < dedupedApexes.length; i++) {
      const ap = dedupedApexes[i];
      const sc = ap.y > 16 ? 1.15 : ap.y > 10 ? 0.85 : 0.65;
      dummy.position.set(ap.x, ap.y - 0.04, ap.z);
      dummy.rotation.set(0, (i * 0.7) % (Math.PI * 2), 0);
      dummy.scale.setScalar(sc);
      dummy.updateMatrix();
      finialInst.setMatrixAt(i, dummy.matrix);
    }
    finialInst.instanceMatrix.needsUpdate = true;
    finialInst.computeBoundingSphere();
    finialInst.matrixAutoUpdate = false;
    group.add(finialInst);
  }

  // -------------------------------------------------------------------------
  // 2. Composite 5-Part UB Architectural Wayfinding Totems at Faculty Plazas
  // -------------------------------------------------------------------------
  const totemGroup = new THREE.Group();
  totemGroup.name = 'Polish_Wayfinding_Totems';

  const plinthGeom = new THREE.BoxGeometry(1.42, 0.34, 0.56);
  const bodyGeom = new THREE.BoxGeometry(1.18, 2.75, 0.28);
  const ribGeom = new THREE.BoxGeometry(0.09, 2.82, 0.33);
  const capGeom = new THREE.BoxGeometry(1.28, 0.12, 0.36);
  const faceGeom = new THREE.PlaneGeometry(1.02, 1.56);
  const accentStripGeom = new THREE.BoxGeometry(1.16, 0.06, 0.32);

  ownedGeometries.push(plinthGeom, bodyGeom, ribGeom, capGeom, faceGeom, accentStripGeom);

  let totemCount = 0;
  for (const lm of landmarks) {
    const approach = HERO_VIEW_APPROACH[lm.id];
    if (!approach) continue;

    let placedPos: [number, number] | null = null;
    let faceTarget: [number, number] = [approach[0], approach[1]];

    const curated = CURATED_TOTEM_SPOTS[lm.id];
    if (curated && !collision.isInsideBuilding(curated.x, curated.z, 2.4)) {
      placedPos = [curated.x, curated.z];
      faceTarget = [curated.faceX, curated.faceZ];
    } else {
      const vx = lm.localX - approach[0];
      const vz = lm.localZ - approach[1];
      const dist = Math.hypot(vx, vz);
      if (dist < 4.0) continue;
      const fx = vx / dist;
      const fz = vz / dist;
      const rx = -fz;
      const rz = fx;

      for (const [fwdFrac, sideOff] of [
        [0.28, 9.5],
        [0.28, -9.5],
        [0.22, 7.5],
        [0.36, 11.5],
      ]) {
        const tx = approach[0] + vx * fwdFrac + rx * sideOff;
        const tz = approach[1] + vz * fwdFrac + rz * sideOff;
        if (!collision.isInsideBuilding(tx, tz, 3.6)) {
          placedPos = [tx, tz];
          break;
        }
      }
    }
    if (!placedPos) continue;

    const signTex = createTotemSignTexture(lm.shortName, lm.name, lm.category, maxAniso);
    ownedTextures.push(signTex);
    const faceMat = new THREE.MeshStandardMaterial({
      name: `polish_totem_sign_${lm.id}`,
      map: signTex,
      roughness: 0.24,
      metalness: 0.06,
      emissive: new THREE.Color(0xffffff),
      emissiveMap: signTex,
      emissiveIntensity: 0.14,
    });
    ownedMaterials.push(faceMat);

    const totem = new THREE.Group();
    totem.name = `Totem_${lm.id}`;
    totem.position.set(placedPos[0], 0.0, placedPos[1]);
    // Face toward the approach sidewalk/viewer
    const faceYaw = Math.atan2(faceTarget[0] - placedPos[0], faceTarget[1] - placedPos[1]);
    totem.rotation.y = faceYaw;

    // Part 1: Grounded granite plinth
    const plinth = new THREE.Mesh(plinthGeom, graniteBaseMat);
    plinth.position.y = 0.17;
    plinth.castShadow = true;
    plinth.receiveShadow = true;
    totem.add(plinth);

    // Part 2: Brushed UB navy aluminum monolith
    const body = new THREE.Mesh(bodyGeom, navyBodyMat);
    body.position.y = 0.34 + 1.375;
    body.castShadow = true;
    body.receiveShadow = true;
    totem.add(body);

    // Part 3: Gold anodized vertical edge ribs (left & right)
    const ribL = new THREE.Mesh(ribGeom, goldTrimMat);
    ribL.position.set(-0.60, 0.34 + 1.39, 0);
    const ribR = new THREE.Mesh(ribGeom, goldTrimMat);
    ribR.position.set(0.60, 0.34 + 1.39, 0);
    totem.add(ribL, ribR);

    // Part 4: Sculpted gold architectural crown cap + warm illuminated neck strip
    const cap = new THREE.Mesh(capGeom, goldTrimMat);
    cap.position.y = 3.15;
    const strip = new THREE.Mesh(accentStripGeom, warmGlowMat);
    strip.position.y = 3.04;
    totem.add(cap, strip);

    // Part 5: Double-sided crisp canvas directory faces
    const faceFront = new THREE.Mesh(faceGeom, faceMat);
    faceFront.position.set(0, 1.98, 0.146);
    const faceBack = new THREE.Mesh(faceGeom, faceMat);
    faceBack.position.set(0, 1.98, -0.146);
    faceBack.rotation.y = Math.PI;
    totem.add(faceFront, faceBack);

    totem.updateMatrixWorld(true);
    totem.traverse((c) => {
      c.matrixAutoUpdate = false;
    });
    totemGroup.add(totem);
    totemCount++;
  }
  group.add(totemGroup);

  // -------------------------------------------------------------------------
  // 3. Grounded Composite Architectural Uplight Bollards (Instanced 4-Part)
  // -------------------------------------------------------------------------
  const bollardCoords: Array<[number, number]> = [];
  const addBollardIfClear = (x: number, z: number) => {
    if (collision.isInsideBuilding(x, z, 1.15)) return;
    for (let i = 0; i < bollardCoords.length; i++) {
      if (Math.hypot(x - bollardCoords[i][0], z - bollardCoords[i][1]) < 3.2) return;
    }
    bollardCoords.push([x, z]);
  };

  // Frame iconic plaza axes around Gapura, Rektorat, Lapangan, Bundaran, FEB, FILKOM, MRP, Samkri
  // Gapura Veteran avenue flanking pairs
  for (let i = 0; i < 4; i++) {
    const z = 376 + i * 7.5;
    addBollardIfClear(-63.5, z);
    addBollardIfClear(-39.5, z);
  }
  // Gedung Rektorat & Lapangan Rektorat ceremonial walkway
  for (let i = 0; i < 6; i++) {
    const x = -54 + i * 16;
    addBollardIfClear(x, -26.5);
    addBollardIfClear(x, 10.5);
  }
  // Bundaran UB perimeter ring bollards
  for (let i = 0; i < 10; i++) {
    const ang = (i / 10) * Math.PI * 2;
    addBollardIfClear(70.55 + Math.cos(ang) * 23.5, 12.21 + Math.sin(ang) * 23.5);
  }
  // Plaza rings around other hero landmarks using actual bounding boxes
  for (const lmId of ['feb', 'filkom', 'masjid-raden-patah', 'samantha-krida', 'perpustakaan-pusat', 'widyaloka']) {
    const lm = landmarks.find((l) => l.id === lmId);
    const app = HERO_VIEW_APPROACH[lmId];
    if (!lm || !app) continue;
    const vx = lm.localX - app[0];
    const vz = lm.localZ - app[1];
    const d = Math.hypot(vx, vz) || 1;
    const rx = -vz / d;
    const rz = vx / d;
    const mx = app[0] + vx * 0.48;
    const mz = app[1] + vz * 0.48;
    for (const s of [-10, -5, 5, 10]) {
      addBollardIfClear(mx + rx * s, mz + rz * s);
    }
  }

  if (bollardCoords.length > 0) {
    const nB = bollardCoords.length;
    const bBaseGeom = new THREE.CylinderGeometry(0.18, 0.22, 0.16, 10);
    const bShaftGeom = new THREE.CylinderGeometry(0.11, 0.12, 0.72, 10);
    const bLensGeom = new THREE.CylinderGeometry(0.105, 0.105, 0.24, 10);
    const bCapGeom = new THREE.ConeGeometry(0.17, 0.12, 10);
    ownedGeometries.push(bBaseGeom, bShaftGeom, bLensGeom, bCapGeom);

    const instBase = new THREE.InstancedMesh(bBaseGeom, graniteBaseMat, nB);
    const instShaft = new THREE.InstancedMesh(bShaftGeom, bronzePostMat, nB);
    const instLens = new THREE.InstancedMesh(bLensGeom, warmGlowMat, nB);
    const instCap = new THREE.InstancedMesh(bCapGeom, goldTrimMat, nB);

    instBase.name = 'Polish_Bollard_Bases';
    instShaft.name = 'Polish_Bollard_Shafts';
    instLens.name = 'Polish_Bollard_Lenses';
    instCap.name = 'Polish_Bollard_Caps';

    for (let i = 0; i < nB; i++) {
      const [bx, bz] = bollardCoords[i];
      dummy.rotation.set(0, 0, 0);
      dummy.scale.set(1, 1, 1);

      dummy.position.set(bx, 0.08, bz);
      dummy.updateMatrix();
      instBase.setMatrixAt(i, dummy.matrix);

      dummy.position.set(bx, 0.16 + 0.36, bz);
      dummy.updateMatrix();
      instShaft.setMatrixAt(i, dummy.matrix);

      dummy.position.set(bx, 0.88 + 0.12, bz);
      dummy.updateMatrix();
      instLens.setMatrixAt(i, dummy.matrix);

      dummy.position.set(bx, 1.12 + 0.06, bz);
      dummy.updateMatrix();
      instCap.setMatrixAt(i, dummy.matrix);
    }

    for (const inst of [instBase, instShaft, instLens, instCap]) {
      inst.instanceMatrix.needsUpdate = true;
      inst.computeBoundingSphere();
      inst.castShadow = false;
      inst.receiveShadow = true;
      inst.matrixAutoUpdate = false;
      group.add(inst);
    }
  }

  // -------------------------------------------------------------------------
  // 4. Tall Tower Skyline Spires & Aviation Beacons (from real Hero Box3)
  // -------------------------------------------------------------------------
  const beaconTargets: Array<{ x: number; y: number; z: number }> = [];
  const box = new THREE.Box3();
  for (const heroTowerName of ['Hero_Rektorat', 'Hero_FEB_Utama', 'Hero_FILKOM_F']) {
    const obj = heroGroup.getObjectByName(heroTowerName);
    if (!obj) continue;
    box.setFromObject(obj);
    if (box.max.y >= 24.0) {
      const cx = (box.min.x + box.max.x) * 0.5;
      const cz = (box.min.z + box.max.z) * 0.5;
      beaconTargets.push({ x: cx, y: box.max.y, z: cz });
    }
  }

  if (beaconTargets.length > 0) {
    const mastGeom = new THREE.CylinderGeometry(0.04, 0.09, 2.2, 8);
    const orbGeom = new THREE.SphereGeometry(0.18, 10, 8);
    ownedGeometries.push(mastGeom, orbGeom);

    for (let i = 0; i < beaconTargets.length; i++) {
      const bt = beaconTargets[i];
      const mast = new THREE.Mesh(mastGeom, bronzePostMat);
      mast.position.set(bt.x, bt.y + 1.05, bt.z);
      mast.matrixAutoUpdate = false;
      mast.updateMatrix();

      const orb = new THREE.Mesh(orbGeom, beaconRedMat);
      orb.position.set(bt.x, bt.y + 2.22, bt.z);
      orb.matrixAutoUpdate = false;
      orb.updateMatrix();

      group.add(mast, orb);
    }
  }

  const stats: BuildingPolishStats = {
    ridgeCaps: cappedRidges.length,
    roofFinials: dedupedApexes.length,
    architecturalBollards: bollardCoords.length,
    wayfindingTotems: totemCount,
    skylineBeacons: beaconTargets.length,
  };

  let baseUplightIntensity = 0.25;

  const setTimePreset = (preset: TimePreset) => {
    const profile = getArchitecturalLightingProfile(preset);
    baseUplightIntensity = profile.uplightStrength;
    warmGlowMat.emissiveIntensity = baseUplightIntensity;
  };

  setTimePreset('siang');

  return {
    group,
    stats,
    setTimePreset,
    update(elapsedSec: number) {
      // Gentle aviation beacon pulse on tall campus towers
      beaconRedMat.emissiveIntensity = 1.0 + 1.4 * Math.pow(0.5 + 0.5 * Math.sin(elapsedSec * 2.6), 4);
    },
    dispose() {
      for (const g of ownedGeometries) g.dispose();
      for (const m of ownedMaterials) m.dispose();
      for (const t of ownedTextures) t.dispose();
    },
  };
}
