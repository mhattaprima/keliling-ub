import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import type { TimePreset } from '../types';

interface LightingConfig {
  zenith: number;
  horizon: number;
  groundBounce: number;
  sunColor: number;
  sunIntensity: number;
  sunPos: [number, number, number];
  hemiSky: number;
  hemiGround: number;
  hemiIntensity: number;
  fogColor: number;
  fogDensity: number;
  envIntensity: number;
  exposure: number;
  sunGlowColor: number;
}

const PRESETS: Record<TimePreset, LightingConfig> = {
  pagi: {
    zenith: 0x3f7ec8,
    horizon: 0xdcebf7,
    groundBounce: 0xb7c5bc,
    sunColor: 0xfff1d6,
    sunIntensity: 2.8,
    sunPos: [140, 95, 70],
    hemiSky: 0xcbe3ff,
    hemiGround: 0x5c6855,
    hemiIntensity: 1.05,
    fogColor: 0xd4e4f2,
    fogDensity: 0.00042,
    envIntensity: 0.58,
    exposure: 1.04,
    sunGlowColor: 0xffeec2,
  },
  siang: {
    zenith: 0x2467c2,
    horizon: 0xcbe2f8,
    groundBounce: 0xaab8aa,
    sunColor: 0xffffff,
    sunIntensity: 3.15,
    sunPos: [65, 165, 85],
    hemiSky: 0xbde0ff,
    hemiGround: 0x627058,
    hemiIntensity: 1.15,
    fogColor: 0xc6ddf3,
    fogDensity: 0.00034,
    envIntensity: 0.62,
    exposure: 1.0,
    sunGlowColor: 0xffffff,
  },
  sore: {
    zenith: 0x2b3e73,
    horizon: 0xf4b17f,
    groundBounce: 0x6e564a,
    sunColor: 0xffb36c,
    sunIntensity: 2.75,
    sunPos: [-165, 58, 95],
    hemiSky: 0xffd0a6,
    hemiGround: 0x4b403c,
    hemiIntensity: 0.92,
    fogColor: 0xe3b18c,
    fogDensity: 0.00052,
    envIntensity: 0.5,
    exposure: 1.02,
    sunGlowColor: 0xffc278,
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
  private readonly skyUniforms: {
    uZenith: { value: THREE.Color };
    uHorizon: { value: THREE.Color };
    uGround: { value: THREE.Color };
    uSunDir: { value: THREE.Vector3 };
    uSunColor: { value: THREE.Color };
  };
  private readonly skyDome: THREE.Mesh;
  private readonly envRT: THREE.WebGLRenderTarget;
  private sunOffset = new THREE.Vector3(65, 165, 85);
  private currentPreset: TimePreset = 'siang';

  constructor(scene: THREE.Scene, renderer: THREE.WebGLRenderer) {
    this.scene = scene;
    this.renderer = renderer;

    // Image-based lighting via RoomEnvironment so metallic gold, glass, and Beam purple respond cleanly
    const pmrem = new THREE.PMREMGenerator(renderer);
    this.envRT = pmrem.fromScene(new RoomEnvironment(), 0.04);
    pmrem.dispose();
    scene.environment = this.envRT.texture;

    this.fog = new THREE.FogExp2(0xc6ddf3, 0.00034);
    scene.fog = this.fog;
    scene.background = new THREE.Color(0xc6ddf3);

    this.hemiLight = new THREE.HemisphereLight(0xbde0ff, 0x627058, 1.15);
    scene.add(this.hemiLight);

    this.sunLight = new THREE.DirectionalLight(0xffffff, 3.15);
    this.sunLight.castShadow = true;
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

    this.skyUniforms = {
      uZenith: { value: new THREE.Color(0x2467c2) },
      uHorizon: { value: new THREE.Color(0xcbe2f8) },
      uGround: { value: new THREE.Color(0xaab8aa) },
      uSunDir: { value: new THREE.Vector3(0.4, 0.85, 0.3).normalize() },
      uSunColor: { value: new THREE.Color(0xffffff) },
    };

    const skyMat = new THREE.ShaderMaterial({
      name: 'UB_SkyDome_Mat',
      side: THREE.BackSide,
      depthWrite: false,
      fog: false,
      uniforms: this.skyUniforms,
      vertexShader: /* glsl */ `
        varying vec3 vWorldDir;
        void main() {
          vec4 wp = modelMatrix * vec4(position, 1.0);
          vWorldDir = normalize(position);
          gl_Position = projectionMatrix * viewMatrix * wp;
        }
      `,
      fragmentShader: /* glsl */ `
        uniform vec3 uZenith;
        uniform vec3 uHorizon;
        uniform vec3 uGround;
        uniform vec3 uSunDir;
        uniform vec3 uSunColor;
        varying vec3 vWorldDir;
        void main() {
          vec3 dir = normalize(vWorldDir);
          float h = dir.y;
          vec3 col;
          if (h >= 0.0) {
            float t = pow(clamp(h, 0.0, 1.0), 0.52);
            col = mix(uHorizon, uZenith, t);
          } else {
            float t = pow(clamp(-h, 0.0, 1.0), 0.45);
            col = mix(uHorizon, uGround, t);
          }
          float sunDot = max(dot(dir, normalize(uSunDir)), 0.0);
          float halo = pow(sunDot, 14.0) * 0.24;
          float disc = smoothstep(0.9982, 0.9994, sunDot) * 1.15;
          col += uSunColor * (halo + disc);
          gl_FragColor = vec4(col, 1.0);
          #include <tonemapping_fragment>
          #include <colorspace_fragment>
        }
      `,
    });

    this.skyDome = new THREE.Mesh(new THREE.SphereGeometry(4200, 32, 20), skyMat);
    this.skyDome.frustumCulled = false;
    this.skyDome.renderOrder = -10;
    scene.add(this.skyDome);

    this.setTimePreset('siang');
  }

  get preset(): TimePreset {
    return this.currentPreset;
  }

  setTimePreset(preset: TimePreset): void {
    this.currentPreset = preset;
    const cfg = PRESETS[preset];

    this.skyUniforms.uZenith.value.setHex(cfg.zenith);
    this.skyUniforms.uHorizon.value.setHex(cfg.horizon);
    this.skyUniforms.uGround.value.setHex(cfg.groundBounce);
    this.skyUniforms.uSunColor.value.setHex(cfg.sunGlowColor);

    this.sunOffset.set(cfg.sunPos[0], cfg.sunPos[1], cfg.sunPos[2]);
    this.skyUniforms.uSunDir.value.copy(this.sunOffset).normalize();

    this.sunLight.color.setHex(cfg.sunColor);
    this.sunLight.intensity = cfg.sunIntensity;
    this.hemiLight.color.setHex(cfg.hemiSky);
    this.hemiLight.groundColor.setHex(cfg.hemiGround);
    this.hemiLight.intensity = cfg.hemiIntensity;

    this.fog.color.setHex(cfg.fogColor);
    this.fog.density = cfg.fogDensity;
    this.scene.background = new THREE.Color(cfg.fogColor);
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
    this.skyDome.position.set(focusX, 0, focusZ);
  }

  dispose(): void {
    this.skyDome.geometry.dispose();
    (this.skyDome.material as THREE.Material).dispose();
    this.envRT.dispose();
  }
}
