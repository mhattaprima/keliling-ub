import { copyFileSync, existsSync, mkdirSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const rootDir = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const exportsDir = resolve(rootDir, '..', 'blender', 'exports');
const publicModelsDir = join(rootDir, 'public', 'models');
const publicDracoDir = join(rootDir, 'public', 'draco');
const localNodeDracoDir = join(rootDir, 'node_modules', 'three', 'examples', 'jsm', 'libs', 'draco', 'gltf');
const rootNodeDracoDir = resolve(rootDir, '..', 'node_modules', 'three', 'examples', 'jsm', 'libs', 'draco', 'gltf');
const nodeDracoDir = existsSync(localNodeDracoDir) ? localNodeDracoDir : rootNodeDracoDir;
const landmarksSrc = resolve(rootDir, '..', 'data', 'ub-landmarks.json');
const landmarksDst = join(rootDir, 'public', 'data', 'ub-landmarks.json');
const logoSrc = resolve(rootDir, '..', 'blender', 'textures', 'logo-ub.png');
const logoDst = join(rootDir, 'public', 'logo-ub.png');

function copyIfNewer(src, dst) {
  mkdirSync(dirname(dst), { recursive: true });
  if (existsSync(dst)) {
    const s = statSync(src);
    const d = statSync(dst);
    if (s.size === d.size && s.mtimeMs <= d.mtimeMs) return false;
  }
  copyFileSync(src, dst);
  return true;
}

let copiedModels = 0;
if (existsSync(exportsDir)) {
  mkdirSync(publicModelsDir, { recursive: true });
  for (const file of readdirSync(exportsDir)) {
    if (file.endsWith('.glb')) {
      if (copyIfNewer(join(exportsDir, file), join(publicModelsDir, file))) {
        copiedModels++;
      }
    }
  }
}

let copiedDraco = 0;
if (existsSync(nodeDracoDir)) {
  mkdirSync(publicDracoDir, { recursive: true });
  for (const file of readdirSync(nodeDracoDir)) {
    const src = join(nodeDracoDir, file);
    if (statSync(src).isFile()) {
      if (copyIfNewer(src, join(publicDracoDir, file))) {
        copiedDraco++;
      }
    }
  }
}

if (existsSync(landmarksSrc)) {
  copyIfNewer(landmarksSrc, landmarksDst);
}
if (existsSync(logoSrc)) {
  copyIfNewer(logoSrc, logoDst);
}

console.log(`[sync-models] models synced: ${copiedModels} updated, draco synced: ${copiedDraco} updated`);
