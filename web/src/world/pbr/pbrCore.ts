import * as THREE from 'three';

export interface PbrTextureSet {
  name: string;
  map: THREE.DataTexture;
  normalMap: THREE.DataTexture;
  roughnessMap: THREE.DataTexture;
  tileMeters: number;
  normalScale: number;
  roughness: number;
  metalness?: number;
  dispose(): void;
}

export interface BuildPbrTextureSetOptions {
  name: string;
  size: number;
  colorRGBA: Uint8Array;
  height: Float32Array;
  roughness: Float32Array;
  normalStrength: number;
  tileMeters: number;
  normalScale: number;
  metalness?: number;
  anisotropy: number;
}

function clampByte(v: number): number {
  if (v <= 0) return 0;
  if (v >= 255) return 255;
  return v | 0;
}

function samplePeriodic(buf: Float32Array, size: number, x: number, y: number): number {
  const wx = ((x % size) + size) % size;
  const wy = ((y % size) + size) % size;
  return buf[wy * size + wx];
}

export function configureTiledTexture(
  tex: THREE.DataTexture,
  anisotropy: number,
  isSRGB: boolean,
  repeatX = 1,
  repeatY = 1,
): THREE.DataTexture {
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.generateMipmaps = true;
  tex.anisotropy = Math.max(1, anisotropy);
  tex.flipY = false;
  tex.colorSpace = isSRGB ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  tex.repeat.set(repeatX, repeatY);
  tex.needsUpdate = true;
  return tex;
}

export function createDataTextureRGBA(
  data: Uint8Array,
  size: number,
  anisotropy: number,
  isSRGB: boolean,
): THREE.DataTexture {
  const tex = new THREE.DataTexture(data, size, size, THREE.RGBAFormat, THREE.UnsignedByteType);
  return configureTiledTexture(tex, anisotropy, isSRGB, 1, 1);
}

/**
 * Converts a periodic heightfield [size x size] into an OpenGL +Y tangent-space normal map
 * using a seamless 3x3 Sobel kernel.
 *
 * Note: with flipY = false in WebGL, increasing array row y corresponds to +V (upward).
 */
export function heightToNormalTexture(
  height: Float32Array,
  size: number,
  strength: number,
  anisotropy: number,
): THREE.DataTexture {
  const data = new Uint8Array(size * size * 4);
  const scale = strength * 0.125;

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const bl = samplePeriodic(height, size, x - 1, y - 1);
      const bc = samplePeriodic(height, size, x, y - 1);
      const br = samplePeriodic(height, size, x + 1, y - 1);
      const ml = samplePeriodic(height, size, x - 1, y);
      const mr = samplePeriodic(height, size, x + 1, y);
      const tl = samplePeriodic(height, size, x - 1, y + 1);
      const tc = samplePeriodic(height, size, x, y + 1);
      const tr = samplePeriodic(height, size, x + 1, y + 1);

      const dX = tr + 2 * mr + br - (tl + 2 * ml + bl);
      const dY = tl + 2 * tc + tr - (bl + 2 * bc + br);

      let nx = -dX * scale;
      let ny = -dY * scale;
      let nz = 1.0;
      const invLen = 1.0 / Math.hypot(nx, ny, nz);
      nx *= invLen;
      ny *= invLen;
      nz *= invLen;

      const idx = (y * size + x) * 4;
      data[idx] = clampByte(Math.round((nx * 0.5 + 0.5) * 255));
      data[idx + 1] = clampByte(Math.round((ny * 0.5 + 0.5) * 255));
      data[idx + 2] = clampByte(Math.round((nz * 0.5 + 0.5) * 255));
      data[idx + 3] = 255;
    }
  }

  return createDataTextureRGBA(data, size, anisotropy, false);
}

/**
 * Packs a scalar roughness buffer ([0..1], [size x size]) into a linear grayscale RGBA texture.
 */
export function roughnessFromBuffer(
  rough: Float32Array,
  size: number,
  anisotropy: number,
): THREE.DataTexture {
  const data = new Uint8Array(size * size * 4);
  const count = size * size;

  for (let i = 0; i < count; i++) {
    const val = clampByte(Math.round(rough[i] * 255));
    const idx = i * 4;
    data[idx] = val;
    data[idx + 1] = val;
    data[idx + 2] = val;
    data[idx + 3] = 255;
  }

  return createDataTextureRGBA(data, size, anisotropy, false);
}

export function buildPbrTextureSet(opts: BuildPbrTextureSetOptions): PbrTextureSet {
  const map = createDataTextureRGBA(opts.colorRGBA, opts.size, opts.anisotropy, true);
  const normalMap = heightToNormalTexture(opts.height, opts.size, opts.normalStrength, opts.anisotropy);
  const roughnessMap = roughnessFromBuffer(opts.roughness, opts.size, opts.anisotropy);

  let disposed = false;

  const set: PbrTextureSet = {
    name: opts.name,
    map,
    normalMap,
    roughnessMap,
    tileMeters: opts.tileMeters,
    normalScale: opts.normalScale,
    roughness: 1.0,
    ...(opts.metalness !== undefined ? { metalness: opts.metalness } : {}),
    dispose(): void {
      if (disposed) return;
      disposed = true;
      map.dispose();
      normalMap.dispose();
      roughnessMap.dispose();
    },
  };

  return set;
}
