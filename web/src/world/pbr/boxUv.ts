import * as THREE from 'three';

export interface BoxUvOptions {
  space?: 'world' | 'local';
  skipLogo?: boolean;
}

function shouldSkipMesh(mesh: THREE.Mesh, skipLogo: boolean): boolean {
  const material = mesh.material;
  const materials = Array.isArray(material) ? material : [material];

  for (const mat of materials) {
    if (!mat) continue;
    if (skipLogo && mat.name.toLowerCase().includes('logo')) {
      return true;
    }
    if ('map' in mat && mat.map !== null && mat.map !== undefined) {
      return true;
    }
  }

  return false;
}

/**
 * Generates consistent metric triplanar box-projected UVs (1 UV unit = 1 meter)
 * using each triangle's geometric face normal so edges never smear across 90-degree corners.
 *
 * Preserves any mesh whose material name includes 'logo' (unless skipLogo=false) or
 * already has a non-null material.map (e.g., official UB logo plaques & chest emblems).
 */
export function applyWorldBoxUVs(root: THREE.Object3D, options?: BoxUvOptions): number {
  const space = options?.space ?? 'world';
  const skipLogo = options?.skipLogo ?? true;

  if (space === 'world') {
    root.updateMatrixWorld(true);
  }

  const processed = new WeakSet<THREE.BufferGeometry>();
  const v0 = new THREE.Vector3();
  const v1 = new THREE.Vector3();
  const v2 = new THREE.Vector3();
  const e1 = new THREE.Vector3();
  const e2 = new THREE.Vector3();
  const faceNormal = new THREE.Vector3();

  let projectedCount = 0;

  root.traverse((obj) => {
    if (!(obj instanceof THREE.Mesh)) return;
    if (shouldSkipMesh(obj, skipLogo)) return;

    let geom = obj.geometry;
    if (!geom) return;

    const posAttr = geom.getAttribute('position');
    if (!posAttr || posAttr.count < 3) return;

    if (geom.index !== null) {
      geom = geom.toNonIndexed();
      obj.geometry = geom;
    }

    if (processed.has(geom)) {
      if (space === 'local') {
        return;
      }
      // Clone shared geometry before writing mesh-specific world-space UVs.
      geom = geom.clone();
      obj.geometry = geom;
    }
    processed.add(geom);

    const position = geom.getAttribute('position');
    const vertCount = position.count;
    const uvs = new Float32Array(vertCount * 2);
    const matrixWorld = obj.matrixWorld;

    for (let i = 0; i + 2 < vertCount; i += 3) {
      v0.fromBufferAttribute(position, i);
      v1.fromBufferAttribute(position, i + 1);
      v2.fromBufferAttribute(position, i + 2);

      if (space === 'world') {
        v0.applyMatrix4(matrixWorld);
        v1.applyMatrix4(matrixWorld);
        v2.applyMatrix4(matrixWorld);
      }

      e1.subVectors(v1, v0);
      e2.subVectors(v2, v0);
      faceNormal.crossVectors(e1, e2);

      const ax = Math.abs(faceNormal.x);
      const ay = Math.abs(faceNormal.y);
      const az = Math.abs(faceNormal.z);

      const o0 = i * 2;
      const o1 = (i + 1) * 2;
      const o2 = (i + 2) * 2;

      if (ay >= ax && ay >= az) {
        // Top / bottom surfaces -> (X, Z)
        uvs[o0] = v0.x;
        uvs[o0 + 1] = v0.z;
        uvs[o1] = v1.x;
        uvs[o1 + 1] = v1.z;
        uvs[o2] = v2.x;
        uvs[o2 + 1] = v2.z;
      } else if (ax >= az) {
        // X-facing walls -> (Z, Y)
        uvs[o0] = v0.z;
        uvs[o0 + 1] = v0.y;
        uvs[o1] = v1.z;
        uvs[o1 + 1] = v1.y;
        uvs[o2] = v2.z;
        uvs[o2 + 1] = v2.y;
      } else {
        // Z-facing walls -> (X, Y)
        uvs[o0] = v0.x;
        uvs[o0 + 1] = v0.y;
        uvs[o1] = v1.x;
        uvs[o1 + 1] = v1.y;
        uvs[o2] = v2.x;
        uvs[o2 + 1] = v2.y;
      }
    }

    geom.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
    if (!geom.getAttribute('normal')) {
      geom.computeVertexNormals();
    }

    projectedCount++;
  });

  return projectedCount;
}
