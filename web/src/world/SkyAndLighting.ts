import * as THREE from 'three';
import type { TimePreset } from '../types';
import { bakeAtmosphericSky, type BakedAtmosphericSky } from './AtmosphericSky';

interface LightingConfig {
  sunPos: [number, number, number];
  sunRadiance: number;
  radianceScale: number;
  mieMultiplier: number;
  mieG: number;
  sunDiscIntensity: number;
  sunTintFallback: number;
  sunIntensity: number;
  hemiGround: number;
  hemiIntensity: number;
  fogDensity: number;
  envIntensity: number;
  exposure: number;
}

interface CachedSkyPreset {
  baked: BakedAtmosphericSky;
  envRT: THREE.WebGLRenderTarget;
}

const SKY_WIDTH = 384;
const SKY_HEIGHT = 192;
const TIME_PRESETS: TimePreset[] = ['pagi', 'siang', 'sore'];

// Physically grounded Malang (-7.95° S) sun positions (slightly North, z < 0)
const PRESETS: Record<TimePreset, LightingConfig> = {
  pagi: {
    sunPos: [165, 66, -75],
    sunRadiance: 23.0,
    radianceScale: 0.48,
    mieMultiplier: 0.9,
    mieG: 0.78,
    sunDiscIntensity: 6.5,
    sunTintFallback: 0xffecd0,
    sunIntensity: 2.85,
    hemiGround: 0x5c6855,
    hemiIntensity: 0.94,
    fogDensity: 0.00035,
    envIntensity: 0.72,
    exposure: 1.04,
  },
  siang: {
    sunPos: [62, 168, -78],
    sunRadiance: 26.5,
    radianceScale: 0.52,
    mieMultiplier: 0.55,
    mieG: 0.74,
    sunDiscIntensity: 6.5,
    sunTintFallback: 0xfffaf0,
    sunIntensity: 3.1,
    hemiGround: 0x627058,
    hemiIntensity: 1.02,
    fogDensity: 0.00025,
    envIntensity: 0.76,
    exposure: 1.04,
  },
  sore: {
    sunPos: [-185, 38, -85],
    sunRadiance: 24.5,
    radianceScale: 0.48,
    mieMultiplier: 1.1,
    mieG: 0.78,
    sunDiscIntensity: 7.0,
    sunTintFallback: 0xffae62,
    sunIntensity: 2.75,
    hemiGround: 0x4b403c,
    hemiIntensity: 0.82,
    fogDensity: 0.00040,
    envIntensity: 0.66,
    exposure: 1.04,
  },
};

const SHADOW_FRUSTUM_HALF = 115;
const SHADOW_MAP_SIZE = 2048;

export class SkyAndLighting {
  private readonly scene: THREE.Scene;
  private readonly renderer: THREE.WebGLRenderer;
  private readonly sunLight: THREE.DirectionalLight;
  private readonly hemiLight: THREE.HemisphereLight;
  private readonly fog: THREE.FogExp2;
  private readonly skyCache: Record<TimePreset, CachedSkyPreset>;
  private readonly sunOffset = new THREE.Vector3(62, 168, -78);
  private readonly tempSunDir = new THREE.Vector3();
  private readonly tempColor = new THREE.Color();
  private currentPreset: TimePreset = 'siang';

  public readonly skyStats: {
    presetsBaked: number;
    resolution: string;
    format: string;
    totalBakeMs: number;
  };

  constructor(scene: THREE.Scene, renderer: THREE.WebGLRenderer) {
    this.scene = scene;
    this.renderer = renderer;

    // Precompute Rayleigh + Mie + Ozone HDR sky textures & matching PMREM IBL once at startup
    const pmrem = new THREE.PMREMGenerator(renderer);
    pmrem.compileEquirectangularShader();

    let totalBakeMs = 0;
    const cache = {} as Record<TimePreset, CachedSkyPreset>;
    for (const preset of TIME_PRESETS) {
      const cfg = PRESETS[preset];
      this.tempSunDir.set(cfg.sunPos[0], cfg.sunPos[1], cfg.sunPos[2]).normalize();
      const baked = bakeAtmosphericSky(this.tempSunDir, {
        width: SKY_WIDTH,
        height: SKY_HEIGHT,
        sunRadiance: cfg.sunRadiance,
        radianceScale: cfg.radianceScale,
        mieMultiplier: cfg.mieMultiplier,
        mieG: cfg.mieG,
        sunDiscIntensity: cfg.sunDiscIntensity,
      });
      const envRT = pmrem.fromEquirectangular(baked.texture);
      cache[preset] = { baked, envRT };
      totalBakeMs += baked.bakeMs;
    }
    pmrem.dispose();
    this.skyCache = cache;

    this.skyStats = {
      presetsBaked: TIME_PRESETS.length,
      resolution: `${SKY_WIDTH}x${SKY_HEIGHT}`,
      format: 'HalfFloatType',
      totalBakeMs: Number(totalBakeMs.toFixed(1)),
    };

    this.fog = new THREE.FogExp2(0xc6ddf3, 0.0003);
    scene.fog = this.fog;

    this.hemiLight = new THREE.HemisphereLight(0xbde0ff, 0x627058, 1.02);
    scene.add(this.hemiLight);

    this.sunLight = new THREE.DirectionalLight(0xffffff, 3.1);
    this.sunLight.castShadow = renderer.shadowMap.enabled;
    this.sunLight.shadow.mapSize.set(SHADOW_MAP_SIZE, SHADOW_MAP_SIZE);
    this.sunLight.shadow.bias = -0.00035;
    this.sunLight.shadow.normalBias = 0.05;
    const cam = this.sunLight.shadow.camera;
    cam.near = 20;
    cam.far = 420;
    cam.left = -SHADOW_FRUSTUM_HALF;
    cam.right = SHADOW_FRUSTUM_HALF;
    cam.top = SHADOW_FRUSTUM_HALF;
    cam.bottom = -SHADOW_FRUSTUM_HALF;
    cam.updateProjectionMatrix();
    scene.add(this.sunLight);
    scene.add(this.sunLight.target);

    this.setTimePreset('siang');
  }

  get preset(): TimePreset {
    return this.currentPreset;
  }

  setTimePreset(preset: TimePreset): void {
    this.currentPreset = preset;
    const cfg = PRESETS[preset];
    const cached = this.skyCache[preset];

    this.scene.background = cached.baked.texture;
    this.scene.environment = cached.envRT.texture;

    this.sunOffset.set(cfg.sunPos[0], cfg.sunPos[1], cfg.sunPos[2]);

    // Blend physically transmitted sun tint with a readability reference color
    this.tempColor.setHex(cfg.sunTintFallback);
    this.sunLight.color.copy(cached.baked.sunTint).lerp(this.tempColor, 0.3);
    this.sunLight.intensity = cfg.sunIntensity;

    // Gentle sky-derived hemisphere fill mixing zenith and scattered horizon
    this.hemiLight.color.copy(cached.baked.zenithColor).lerp(cached.baked.horizonColor, 0.55);
    const hemiPeak = Math.max(this.hemiLight.color.r, this.hemiLight.color.g, this.hemiLight.color.b, 1e-4);
    if (hemiPeak > 1) {
      this.hemiLight.color.multiplyScalar(1 / hemiPeak);
    }
    this.hemiLight.groundColor.setHex(cfg.hemiGround);
    this.hemiLight.intensity = cfg.hemiIntensity;

    this.fog.color.copy(cached.baked.horizonColor);
    this.fog.density = cfg.fogDensity;

    this.scene.environmentIntensity = cfg.envIntensity;
    this.renderer.toneMappingExposure = cfg.exposure;

    this.updateShadowTarget(this.sunLight.target.position.x, this.sunLight.target.position.z);
  }

  /** Snap the moving shadow frustum to texel increments to prevent edge shimmer. */
  updateShadowTarget(focusX: number, focusZ: number): void {
    const texelWorld = (SHADOW_FRUSTUM_HALF * 2) / SHADOW_MAP_SIZE;
    const snapX = Math.round(focusX / texelWorld) * texelWorld;
    const snapZ = Math.round(focusZ / texelWorld) * texelWorld;
    this.sunLight.target.position.set(snapX, 0, snapZ);
    this.sunLight.position.set(
      snapX + this.sunOffset.x,
      this.sunOffset.y,
      snapZ + this.sunOffset.z,
    );
  }

  dispose(): void {
    for (const preset of TIME_PRESETS) {
      this.skyCache[preset].baked.texture.dispose();
      this.skyCache[preset].envRT.dispose();
    }
  }
}
