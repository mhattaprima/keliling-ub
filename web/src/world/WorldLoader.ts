import * as THREE from 'three';
import { DRACOLoader } from 'three/addons/loaders/DRACOLoader.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import type { LandmarksFile, MinimapRoadsFile, ScatterFile } from '../types';
import { PbrMaterialRegistry } from './pbr/PbrMaterialRegistry';

export interface LoadedWorld {
  terrainGroup: THREE.Group;
  heroGroup: THREE.Group;
  buildingsGroup: THREE.Group;
  collidersGroup: THREE.Group;
  streetscapeGroup: THREE.Group;
  studentScene: THREE.Group;
  beamRoverScene: THREE.Group;
  bicycleScene: THREE.Group;
  motorcycleScene: THREE.Group;
  landmarksData: LandmarksFile;
  minimapRoads: MinimapRoadsFile;
  scatterStats: { totalInstances: number; drawCalls: number };
  pbr: PbrMaterialRegistry;
}

function tuneMaterial(mat: THREE.Material): void {
  if (!(mat instanceof THREE.MeshStandardMaterial)) return;
  const n = mat.name.toLowerCase();
  if (n.includes('glass') || n.includes('window')) {
    mat.envMapIntensity = Math.min(Math.max(mat.envMapIntensity, 1.12), 1.24);
    if (!mat.roughnessMap) {
      mat.roughness = Math.min(mat.roughness, 0.14);
    }
  } else if (n.includes('gold') || n.includes('bronze') || n.includes('chrome')) {
    mat.envMapIntensity = 1.35;
  } else if (n.includes('logo')) {
    // Allow alpha cutout cleanly if texture has alpha, keep crisp albedo
    mat.alphaTest = 0.05;
    mat.side = THREE.DoubleSide;
  } else if (n.includes('water_jet')) {
    mat.emissiveIntensity = 0.45;
  } else if (n.includes('lamp_warm_glow')) {
    mat.emissiveIntensity = 1.65;
  } else if (n.includes('headlight_glow') || n.includes('taillight_glow')) {
    mat.emissiveIntensity = 1.8;
  }
}

/**
 * Eliminates coplanar Z-fighting between layered terrain sheets (urban base ground,
 * campus core grass, green areas, and walkways) at grazing street & drone angles.
 */
function stabilizeTerrainLayers(terrainGroup: THREE.Object3D): void {
  terrainGroup.traverse((obj) => {
    if (!(obj instanceof THREE.Mesh)) return;
    const name = obj.name;
    const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
    let factor = 0;
    let units = 0;

    if (name === 'Terrain_Horizon_Skirt') {
      factor = 4;
      units = 6;
    } else if (name === 'Terrain_Ground') {
      factor = 3;
      units = 4;
      obj.position.y -= 0.03;
    } else if (name === 'Terrain_Campus_Core') {
      factor = 1.5;
      units = 2;
      obj.position.y -= 0.01;
    } else if (name === 'Green_Areas' || name === 'Green_Areas_Light') {
      factor = 0.5;
      units = 1;
    }

    if (factor > 0) {
      for (const m of mats) {
        m.polygonOffset = true;
        m.polygonOffsetFactor = factor;
        m.polygonOffsetUnits = units;
        m.needsUpdate = true;
      }
    }
  });
}

function configureShadows(root: THREE.Object3D, cast: boolean, receive: boolean): void {
  root.traverse((obj) => {
    if (!(obj instanceof THREE.Mesh)) return;
    obj.castShadow = cast;
    obj.receiveShadow = receive;
    const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
    for (const m of mats) tuneMaterial(m);
  });
}

function freezeStaticTransforms(root: THREE.Object3D): void {
  root.updateMatrixWorld(true);
  root.traverse((obj) => {
    obj.matrixAutoUpdate = false;
  });
}

/** Build GPU-instanced streetscape meshes from ub-props.glb roots + ub-scatter.json transforms. */
function buildInstancedStreetscape(
  propsRoot: THREE.Object3D,
  beamRoverProto: THREE.Object3D,
  scatter: ScatterFile,
): { group: THREE.Group; totalInstances: number; drawCalls: number } {
  const group = new THREE.Group();
  group.name = 'Streetscape_Instanced';
  propsRoot.updateMatrixWorld(true);

  const protoRoots = new Map<string, THREE.Object3D>();
  for (const child of propsRoot.children) {
    protoRoots.set(child.name, child);
  }

  let totalInstances = 0;
  let drawCalls = 0;
  const dummy = new THREE.Object3D();
  const rootInv = new THREE.Matrix4();
  const localMat = new THREE.Matrix4();
  const finalMat = new THREE.Matrix4();

  for (const [protoKey, items] of Object.entries(scatter.groups)) {
    if (items.length === 0) continue;

    if (protoKey === 'Parked_BeamRover') {
      for (let i = 0; i < items.length; i++) {
        const it = items[i];
        const clone = beamRoverProto.clone(true);
        clone.name = `Parked_BeamRover_${i}`;
        clone.position.set(it.x, it.y, it.z);
        clone.rotation.set(0, it.rotY, 0);
        clone.scale.setScalar(it.scale);
        configureShadows(clone, true, true);
        clone.updateMatrixWorld(true);
        group.add(clone);
        totalInstances++;
        drawCalls += 5;
      }
      continue;
    }

    const protoObj = protoRoots.get(protoKey);
    if (!protoObj) continue;

    rootInv.copy(protoObj.matrixWorld).invert();
    const subMeshes: { geometry: THREE.BufferGeometry; material: THREE.Material; relMatrix: THREE.Matrix4 }[] = [];
    protoObj.traverse((node) => {
      if (!(node instanceof THREE.Mesh)) return;
      const mat = Array.isArray(node.material) ? node.material[0] : node.material;
      tuneMaterial(mat);
      const rel = new THREE.Matrix4().multiplyMatrices(rootInv, node.matrixWorld);
      subMeshes.push({ geometry: node.geometry, material: mat, relMatrix: rel });
    });

    const castShadow =
      !protoKey.includes('Bollard') &&
      !protoKey.includes('TrashBin') &&
      !protoKey.includes('Planter');

    for (const sub of subMeshes) {
      const inst = new THREE.InstancedMesh(sub.geometry, sub.material, items.length);
      inst.name = `Inst_${protoKey}_${sub.material.name || 'mat'}`;
      inst.castShadow = castShadow;
      inst.receiveShadow = true;

      for (let i = 0; i < items.length; i++) {
        const it = items[i];
        dummy.position.set(it.x, it.y, it.z);
        dummy.rotation.set(0, it.rotY, 0);
        dummy.scale.setScalar(it.scale);
        dummy.updateMatrix();
        localMat.copy(sub.relMatrix);
        finalMat.multiplyMatrices(dummy.matrix, localMat);
        inst.setMatrixAt(i, finalMat);
      }
      inst.instanceMatrix.needsUpdate = true;
      inst.computeBoundingSphere();
      inst.matrixAutoUpdate = false;
      group.add(inst);
      drawCalls++;
    }
    totalInstances += items.length;
  }

  return { group, totalInstances, drawCalls };
}

export async function loadCampusWorld(
  renderer: THREE.WebGLRenderer,
  onProgress: (percent: number, label: string) => void,
): Promise<LoadedWorld> {
  const dracoLoader = new DRACOLoader();
  dracoLoader.setDecoderPath('./draco/');

  const gltfLoader = new GLTFLoader();
  gltfLoader.setDRACOLoader(dracoLoader);

  const totalSteps = 12;
  let completed = 0;
  const mark = (label: string) => {
    completed++;
    onProgress(Math.round((completed / totalSteps) * 100), label);
  };

  onProgress(2, 'Memuat data peta Kampus I UB...');

  const [
    landmarksData,
    scatterData,
    minimapRoads,
    terrainGltf,
    heroGltf,
    buildingsGltf,
    collidersGltf,
    propsGltf,
    studentGltf,
    beamGltf,
    bicycleGltf,
    motorGltf,
  ] = await Promise.all([
    fetch('./data/ub-landmarks.json')
      .then((r) => {
        if (!r.ok) throw new Error(`Gagal memuat ub-landmarks.json (${r.status})`);
        return r.json() as Promise<LandmarksFile>;
      })
      .finally(() => mark('Data 30 landmark UB siap')),
    fetch('./data/ub-scatter.json')
      .then((r) => {
        if (!r.ok) throw new Error(`Gagal memuat ub-scatter.json (${r.status})`);
        return r.json() as Promise<ScatterFile>;
      })
      .finally(() => mark('Tata letak pohon & streetscape siap')),
    fetch('./data/ub-minimap-roads.json')
      .then((r) => {
        if (!r.ok) throw new Error(`Gagal memuat ub-minimap-roads.json (${r.status})`);
        return r.json() as Promise<MinimapRoadsFile>;
      })
      .finally(() => mark('Data jaringan jalan minimap siap')),
    gltfLoader.loadAsync('./models/ub-terrain-roads.glb').finally(() => mark('Jalan & medan Kampus I UB')),
    gltfLoader.loadAsync('./models/ub-hero-landmarks.glb').finally(() => mark('Gedung Rektorat, Bundaran & Gapura')),
    gltfLoader.loadAsync('./models/ub-buildings.glb').finally(() => mark('15 Fakultas & bangunan sekitar')),
    gltfLoader.loadAsync('./models/ub-colliders.glb').finally(() => mark('Data tabrakan bangunan')),
    gltfLoader.loadAsync('./models/ub-props.glb').finally(() => mark('Ornamen & streetscape UB')),
    gltfLoader.loadAsync('./models/ub-student.glb').finally(() => mark('Mahasiswa Almamater UB')),
    gltfLoader.loadAsync('./models/ub-beam-rover.glb').finally(() => mark('Armada BEAM UB (Beam Rover)')),
    gltfLoader.loadAsync('./models/ub-bicycle.glb').finally(() => mark('Sepeda kampus UB')),
    gltfLoader.loadAsync('./models/ub-motorcycle.glb').finally(() => mark('Motor harian mahasiswa')),
  ]);

  dracoLoader.dispose();

  const pbr = new PbrMaterialRegistry(renderer);

  const terrainGroup = terrainGltf.scene;
  terrainGroup.name = 'World_Terrain_Roads';
  pbr.applyToObject(terrainGroup, 'world');
  configureShadows(terrainGroup, false, true);
  stabilizeTerrainLayers(terrainGroup);
  freezeStaticTransforms(terrainGroup);

  const heroGroup = heroGltf.scene;
  heroGroup.name = 'World_Hero_Landmarks';
  pbr.applyToObject(heroGroup, 'world', { architecturalShaders: true });
  configureShadows(heroGroup, true, true);
  freezeStaticTransforms(heroGroup);

  const buildingsGroup = buildingsGltf.scene;
  buildingsGroup.name = 'World_Campus_Buildings';
  pbr.applyToObject(buildingsGroup, 'world', { architecturalShaders: true });
  configureShadows(buildingsGroup, true, true);
  freezeStaticTransforms(buildingsGroup);

  const collidersGroup = collidersGltf.scene;
  collidersGroup.name = 'World_Colliders';
  collidersGroup.visible = false;
  freezeStaticTransforms(collidersGroup);

  // Project local box UVs and enhance PBR materials BEFORE instancing streetscape & parked Beam Rovers.
  pbr.applyToObject(propsGltf.scene, 'local');
  pbr.applyToObject(studentGltf.scene, 'local');
  pbr.applyToObject(beamGltf.scene, 'local');
  pbr.applyToObject(bicycleGltf.scene, 'local');
  pbr.applyToObject(motorGltf.scene, 'local');

  const { group: streetscapeGroup, totalInstances, drawCalls } = buildInstancedStreetscape(
    propsGltf.scene,
    beamGltf.scene,
    scatterData,
  );

  configureShadows(studentGltf.scene, true, true);
  configureShadows(beamGltf.scene, true, true);
  configureShadows(bicycleGltf.scene, true, true);
  configureShadows(motorGltf.scene, true, true);

  return {
    terrainGroup,
    heroGroup,
    buildingsGroup,
    collidersGroup,
    streetscapeGroup,
    studentScene: studentGltf.scene,
    beamRoverScene: beamGltf.scene,
    bicycleScene: bicycleGltf.scene,
    motorcycleScene: motorGltf.scene,
    landmarksData,
    minimapRoads,
    scatterStats: { totalInstances, drawCalls },
    pbr,
  };
}
