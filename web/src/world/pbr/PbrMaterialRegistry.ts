import * as THREE from 'three';
import type { TimePreset } from '../../types';
import { getArchitecturalLightingProfile } from '../buildingPolishMath';
import {
  applyArchitecturalGlassShader,
  applyArchitecturalRoofShader,
  applyCampusWallShader,
  applyContextNeighborhoodWallShader,
  createArchitecturalShaderUniforms,
  type ArchitecturalShaderUniforms,
} from './architecturalShaders';
import {
  createArchitectureTextureSets,
  type ArchitectureTextureSets,
} from './architectureTextures';
import { applyWorldBoxUVs } from './boxUv';
import { createGroundTextureSets, type GroundTextureSets } from './groundTextures';
import type { PbrTextureSet } from './pbrCore';

export interface PbrStats {
  textureSets: number;
  materialsEnhanced: number;
  generationMs: number;
}

type PbrSetKey =
  | keyof GroundTextureSets
  | Exclude<keyof ArchitectureTextureSets, 'dispose'>;

const STRICT_SKIP_EXACT = new Set<string>([
  'mat_ub_logo',
  'headlight_glow',
  'taillight_glow',
  'lamp_glow',
  'lamp_warm_glow',
  'water_jet_white',
  'indicator_green',
  'amber_signal',
  'reflector_orange',
  'skin_warm',
  'hair_dark',
  'lips_warm',
  'qr_code_dark',
  'qr_panel_white',
  'bundaran_clock_face',
  'sign_white_3d',
  'bundaran_blue_text',
  'bundaran_red_text',
  'flag_red',
  'flag_white',
  'filkom_sign_blue',
]);

const BUILDING_GLASS_MATERIALS = new Set<string>([
  'rektorat_glass_cobalt',
  'filkom_glass_dark',
  'glass_realistic_dark',
  'ub_glass',
  'canopy_glass',
]);

const BUILDING_WALL_MATERIALS = new Set<string>([
  'ub_white_plaster',
  'ub_cream_plaster',
  'rektorat_white',
  'filkom_cream',
  'feb_trim_white',
  'ub_warm_grey',
  'ub_dome_white',
  'bundaran_sandstone',
  'rektorat_spandrel',
  'ub_terracotta',
  'ub_terracotta_dark',
  'feb_terracotta',
  'fia_terracotta',
  'bundaran_granite_black',
  'filkom_charcoal',
  'feb_charcoal',
  'bundaran_slate',
  'ub_dark_grey',
  'ub_concrete',
  'filkom_ochre',
  'fisip_orange',
  'ub_navy',
  'ub_navy_trim',
]);

const BUILDING_BRICK_MATERIALS = new Set<string>([
  'ub_terracotta',
  'ub_terracotta_dark',
  'feb_terracotta',
  'fia_terracotta',
]);

const BUILDING_ROOF_MATERIALS = new Set<string>([
  'rektorat_roof_brown',
  'ub_roof_terracotta',
  'ub_roof_slate',
  'ub_roof_metal_green',
  'ub_mosque_green',
]);

const MATERIAL_MAP: Record<string, PbrSetKey> = {
  // Roads & Ground
  ub_asphalt: 'asphaltFine',
  ub_asphalt_dark: 'asphaltDark',
  ub_paving: 'pavingConblock',
  ub_paving_accent: 'pavingAccent',
  ub_concrete: 'concreteCurb',
  curb_ub_blue: 'concreteCurb',
  curb_ub_yellow: 'concreteCurb',
  ub_road_line: 'concreteCurb',
  ub_grass: 'grassTropical',
  ub_grass_light: 'grassTropical',
  ub_campus_ground: 'grassTropical',
  ub_soil: 'soilGround',
  ub_urban_ground: 'soilGround',
  ub_horizon_ground: 'soilGround',
  malang_hill_haze: 'soilGround',
  ub_water: 'waterRipple',

  // Architecture & Props — Plaster & Stucco
  ub_white_plaster: 'plasterClean',
  ub_cream_plaster: 'plasterClean',
  rektorat_white: 'plasterClean',
  filkom_cream: 'plasterClean',
  feb_trim_white: 'plasterClean',
  ub_warm_grey: 'plasterClean',
  ub_dome_white: 'plasterClean',
  bundaran_sandstone: 'plasterClean',
  rektorat_spandrel: 'plasterClean',

  // Terracotta & Brick
  ub_terracotta: 'terracottaBrick',
  ub_terracotta_dark: 'terracottaBrick',
  feb_terracotta: 'terracottaBrick',
  fia_terracotta: 'terracottaBrick',

  // Roofs
  rektorat_roof_brown: 'roofClayTile',
  ub_roof_terracotta: 'roofClayTile',
  ub_roof_slate: 'roofMetalSeam',
  ub_roof_metal_green: 'roofMetalSeam',
  ub_mosque_green: 'roofMetalSeam',
  hvac_metal: 'roofMetalSeam',

  // Stone & Granite
  bundaran_granite_black: 'graniteStone',
  filkom_charcoal: 'graniteStone',
  feb_charcoal: 'graniteStone',
  bundaran_slate: 'graniteStone',
  ub_dark_grey: 'graniteStone',
  alloy_dark: 'graniteStone',

  // Glass
  rektorat_glass_cobalt: 'curtainGlass',
  filkom_glass_dark: 'curtainGlass',
  glass_realistic_dark: 'curtainGlass',
  ub_glass: 'curtainGlass',
  canopy_glass: 'curtainGlass',
  visor_tinted: 'curtainGlass',

  // Metals & Painted Finishes
  bundaran_bronze_dark: 'brushedMetal',
  bundaran_cupola_bronze: 'brushedMetal',
  chrome_metal: 'brushedMetal',
  ub_gold: 'brushedMetal',
  sign_gold_3d: 'brushedMetal',
  wrought_iron: 'brushedMetal',
  filkom_ochre: 'brushedMetal',
  fisip_orange: 'brushedMetal',
  ub_navy: 'brushedMetal',
  ub_navy_trim: 'brushedMetal',
  ub_blue_accent: 'brushedMetal',
  pertamina_red: 'brushedMetal',
  pertamina_blue: 'brushedMetal',
  rektorat_spire_maroon: 'brushedMetal',
  beam_purple: 'brushedMetal',
  beam_purple_light: 'brushedMetal',
  beam_black: 'brushedMetal',
  banner_ub_navy: 'brushedMetal',
  banner_ub_gold: 'brushedMetal',
  helmet_black: 'brushedMetal',
  ub_orange_accent: 'brushedMetal',

  // Timber & Leather
  timber_gazebo: 'woodTimber',
  wood_teak: 'woodTimber',
  seat_leather: 'woodTimber',

  // Vegetation
  bark_brown: 'treeBark',
  foliage_dark: 'foliageLeaf',
  foliage_light: 'foliageLeaf',
  shrub_green_rich: 'foliageLeaf',
  shrub_yellow_gold: 'foliageLeaf',
  flower_crimson: 'foliageLeaf',
  flower_magenta: 'foliageLeaf',

  // Fabric & Apparel
  cloth_dark: 'fabricTwill',
  cloth_white: 'fabricTwill',
  backpack_grey: 'fabricTwill',
  sneaker_white: 'fabricTwill',
  sneaker_sole: 'fabricTwill',

  // Tires
  rubber_tire: 'rubberTread',
};

function configureMetricRepeat(set: PbrTextureSet): void {
  const rep = 1 / set.tileMeters;
  const textures = [set.map, set.normalMap, set.roughnessMap];
  for (const tex of textures) {
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(rep, rep);
    tex.needsUpdate = true;
  }
}

function shouldSkipMaterial(mat: THREE.MeshStandardMaterial, normalizedName: string): boolean {
  if (mat.map !== null && mat.map !== undefined) return true;
  if (!normalizedName) return true;
  if (normalizedName.includes('logo')) return true;
  if (normalizedName.startsWith('eye_')) return true;
  return STRICT_SKIP_EXACT.has(normalizedName);
}

/**
 * Generates and shares 20 procedural PBR texture sets across the entire Kampus I UB scene,
 * projecting metric box UVs (1 UV unit = 1 meter), enhancing eligible MeshStandardMaterials,
 * and applying architectural world-space PBR shaders (multi-room glass, ground AO walls,
 * Malang residential context facades, and roof weathering).
 */
export class PbrMaterialRegistry {
  private readonly sets: Record<PbrSetKey, PbrTextureSet>;
  private readonly allSets: PbrTextureSet[];
  private readonly waterSet: PbrTextureSet;
  private readonly archUniforms: ArchitecturalShaderUniforms;
  private readonly enhanced = new WeakSet<THREE.Material>();
  private readonly upgradedGlassCache = new WeakMap<THREE.Material, THREE.MeshPhysicalMaterial>();
  private readonly contextWallCache = new WeakMap<THREE.Material, THREE.MeshStandardMaterial>();
  private readonly ownedMaterials: THREE.Material[] = [];
  private readonly generationMs: number;
  private materialsEnhancedCount = 0;
  private disposed = false;

  constructor(renderer: THREE.WebGLRenderer) {
    const anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
    const t0 = performance.now();

    const ground = createGroundTextureSets(anisotropy);
    const arch = createArchitectureTextureSets(anisotropy);

    this.sets = {
      asphaltFine: ground.asphaltFine,
      asphaltDark: ground.asphaltDark,
      pavingConblock: ground.pavingConblock,
      pavingAccent: ground.pavingAccent,
      concreteCurb: ground.concreteCurb,
      grassTropical: ground.grassTropical,
      soilGround: ground.soilGround,
      waterRipple: ground.waterRipple,
      plasterClean: arch.plasterClean,
      terracottaBrick: arch.terracottaBrick,
      roofClayTile: arch.roofClayTile,
      roofMetalSeam: arch.roofMetalSeam,
      graniteStone: arch.graniteStone,
      curtainGlass: arch.curtainGlass,
      brushedMetal: arch.brushedMetal,
      woodTimber: arch.woodTimber,
      treeBark: arch.treeBark,
      foliageLeaf: arch.foliageLeaf,
      fabricTwill: arch.fabricTwill,
      rubberTread: arch.rubberTread,
    };

    this.allSets = Object.values(this.sets);
    for (const set of this.allSets) {
      configureMetricRepeat(set);
    }

    this.waterSet = this.sets.waterRipple;
    this.archUniforms = createArchitecturalShaderUniforms();
    this.generationMs = Math.round((performance.now() - t0) * 10) / 10;
  }

  get stats(): PbrStats {
    return {
      textureSets: this.allSets.length,
      materialsEnhanced: this.materialsEnhancedCount,
      generationMs: this.generationMs,
    };
  }

  setTimePreset(preset: TimePreset): void {
    const profile = getArchitecturalLightingProfile(preset);
    this.archUniforms.uInteriorGlow.value = profile.interiorGlow;
    this.archUniforms.uAoDepth.value = profile.aoDepth;
  }

  applyToObject(
    root: THREE.Object3D,
    space: 'world' | 'local',
    options?: { architecturalShaders?: boolean },
  ): void {
    if (this.disposed) return;

    const enableArchShaders = options?.architecturalShaders ?? false;
    applyWorldBoxUVs(root, { space, skipLogo: true });

    root.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      const isContextWall = enableArchShaders && obj.name.startsWith('Context_Walls_');

      if (Array.isArray(obj.material)) {
        for (let i = 0; i < obj.material.length; i++) {
          obj.material[i] = this.processMaterial(obj.material[i], enableArchShaders, isContextWall);
        }
      } else if (obj.material) {
        obj.material = this.processMaterial(obj.material, enableArchShaders, isContextWall);
      }
    });
  }

  update(dt: number): void {
    if (this.disposed || dt <= 0) return;

    const dx = 0.05 * dt;
    const dy = 0.025 * dt;
    const textures = [this.waterSet.map, this.waterSet.normalMap, this.waterSet.roughnessMap];

    for (const tex of textures) {
      tex.offset.x = (tex.offset.x + dx) % 1;
      tex.offset.y = (tex.offset.y + dy) % 1;
    }
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    for (const set of this.allSets) {
      set.dispose();
    }
    for (const mat of this.ownedMaterials) {
      mat.dispose();
    }
  }

  private processMaterial(
    mat: THREE.Material,
    enableArchShaders: boolean,
    isContextWall: boolean,
  ): THREE.Material {
    if (!(mat instanceof THREE.MeshStandardMaterial)) return mat;

    const normalizedName = mat.name.trim().toLowerCase();

    // Clone context wall materials so Malang neighborhood houses get residential windows without affecting UB walls
    if (isContextWall && BUILDING_WALL_MATERIALS.has(normalizedName)) {
      const existing = this.contextWallCache.get(mat);
      if (existing) return existing;

      const ctxMat = mat.clone();
      ctxMat.name = `${mat.name}_context`;
      const key = MATERIAL_MAP[normalizedName];
      if (key) {
        const set = this.sets[key];
        ctxMat.map = set.map;
        ctxMat.normalMap = set.normalMap;
        ctxMat.normalScale.set(set.normalScale, set.normalScale);
        ctxMat.roughnessMap = set.roughnessMap;
        ctxMat.roughness = 1.0;
      }
      applyContextNeighborhoodWallShader(ctxMat, this.archUniforms);
      this.contextWallCache.set(mat, ctxMat);
      this.enhanced.add(ctxMat);
      this.ownedMaterials.push(ctxMat);
      this.materialsEnhancedCount++;
      return ctxMat;
    }

    // Upgrade building glazing to MeshPhysicalMaterial with clearcoat + world-space mullions & interior depth
    if (enableArchShaders && BUILDING_GLASS_MATERIALS.has(normalizedName)) {
      const existingGlass = this.upgradedGlassCache.get(mat);
      if (existingGlass) return existingGlass;

      const set = this.sets.curtainGlass;
      const phys = new THREE.MeshPhysicalMaterial({
        name: mat.name,
        color: mat.color.clone(),
        metalness: 0.34,
        roughness: 0.11,
        clearcoat: 0.85,
        clearcoatRoughness: 0.10,
        reflectivity: 0.88,
        envMapIntensity: 1.15,
        map: set.map,
        normalMap: set.normalMap,
        normalScale: new THREE.Vector2(set.normalScale, set.normalScale),
        roughnessMap: set.roughnessMap,
        side: mat.side,
      });
      const variant = normalizedName === 'rektorat_glass_cobalt' ? 'cobalt' : 'dark';
      applyArchitecturalGlassShader(phys, this.archUniforms, variant);
      this.upgradedGlassCache.set(mat, phys);
      this.enhanced.add(phys);
      this.ownedMaterials.push(phys);
      this.materialsEnhancedCount++;
      return phys;
    }

    this.enhanceMaterial(mat, enableArchShaders);
    return mat;
  }

  private enhanceMaterial(mat: THREE.MeshStandardMaterial, enableArchShaders: boolean): void {
    if (this.enhanced.has(mat)) return;

    const normalizedName = mat.name.trim().toLowerCase();
    if (shouldSkipMaterial(mat, normalizedName)) {
      this.enhanced.add(mat);
      return;
    }

    const key = MATERIAL_MAP[normalizedName];
    if (!key) {
      this.enhanced.add(mat);
      return;
    }

    const set = this.sets[key];
    mat.map = set.map;
    mat.normalMap = set.normalMap;
    mat.normalScale.set(set.normalScale, set.normalScale);
    mat.roughnessMap = set.roughnessMap;
    // Set scalar roughness to 1.0 so Three.js uses roughnessMap values directly without double-multiplying.
    mat.roughness = 1.0;

    if (enableArchShaders) {
      if (BUILDING_WALL_MATERIALS.has(normalizedName)) {
        applyCampusWallShader(mat, this.archUniforms, {
          isBrick: BUILDING_BRICK_MATERIALS.has(normalizedName),
        });
      } else if (BUILDING_ROOF_MATERIALS.has(normalizedName)) {
        applyArchitecturalRoofShader(mat, this.archUniforms);
      }
    }

    mat.needsUpdate = true;
    this.enhanced.add(mat);
    this.materialsEnhancedCount++;
  }
}

