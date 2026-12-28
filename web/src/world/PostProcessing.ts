import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import type { TimePreset } from '../types';

interface BloomConfig {
  threshold: number;
  strength: number;
  radius: number;
}

const BLOOM_PRESETS: Record<TimePreset, BloomConfig> = {
  pagi: { threshold: 1.28, strength: 0.14, radius: 0.34 },
  siang: { threshold: 1.32, strength: 0.12, radius: 0.3 },
  sore: { threshold: 1.25, strength: 0.15, radius: 0.36 },
};

const HDR_MSAA_SAMPLES = 4;

/**
 * HDR HalfFloat EffectComposer pipeline with subtle selective bloom on the brightest pixels
 * followed by OutputPass (ACESFilmic tone mapping + linear-to-sRGB output once).
 */
export class PostProcessing {
  private readonly hdrTarget: THREE.WebGLRenderTarget;
  private readonly composer: EffectComposer;
  private readonly bloomPass: UnrealBloomPass;
  private readonly outputPass: OutputPass;

  constructor(
    renderer: THREE.WebGLRenderer,
    scene: THREE.Scene,
    camera: THREE.PerspectiveCamera,
  ) {
    const size = renderer.getSize(new THREE.Vector2());
    const dpr = renderer.getPixelRatio();
    const w = Math.max(1, Math.floor(size.x * dpr));
    const h = Math.max(1, Math.floor(size.y * dpr));

    this.hdrTarget = new THREE.WebGLRenderTarget(w, h, {
      type: THREE.HalfFloatType,
      samples: HDR_MSAA_SAMPLES,
    });

    this.composer = new EffectComposer(renderer, this.hdrTarget);
    this.composer.setPixelRatio(dpr);
    this.composer.setSize(size.x, size.y);

    this.composer.addPass(new RenderPass(scene, camera));

    const initial = BLOOM_PRESETS.siang;
    this.bloomPass = new UnrealBloomPass(
      new THREE.Vector2(size.x, size.y),
      initial.strength,
      initial.radius,
      initial.threshold,
    );
    this.composer.addPass(this.bloomPass);

    this.outputPass = new OutputPass();
    this.composer.addPass(this.outputPass);
  }

  setTimePreset(preset: TimePreset): void {
    const cfg = BLOOM_PRESETS[preset];
    this.bloomPass.threshold = cfg.threshold;
    this.bloomPass.strength = cfg.strength;
    this.bloomPass.radius = cfg.radius;
  }

  resize(width: number, height: number): void {
    this.composer.setSize(width, height);
  }

  render(): void {
    this.composer.render();
  }

  getStats(): {
    hdrBuffer: string;
    msaaSamples: number;
    toneMapping: string;
    bloomThreshold: number;
    bloomStrength: number;
    bloomRadius: number;
  } {
    return {
      hdrBuffer: 'HalfFloatType',
      msaaSamples: HDR_MSAA_SAMPLES,
      toneMapping: 'ACESFilmic',
      bloomThreshold: this.bloomPass.threshold,
      bloomStrength: this.bloomPass.strength,
      bloomRadius: this.bloomPass.radius,
    };
  }

  dispose(): void {
    this.bloomPass.dispose();
    this.outputPass.dispose();
    this.hdrTarget.dispose();
    this.composer.dispose();
  }
}
