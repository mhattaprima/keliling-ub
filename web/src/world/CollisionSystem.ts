import * as THREE from 'three';

interface Tri2D {
  ax: number;
  az: number;
  bx: number;
  bz: number;
  cx: number;
  cz: number;
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
  edges: [number, number, number, number][];
}

const CELL_SIZE = 16;

function closestPointOnSegment2D(
  px: number,
  pz: number,
  ax: number,
  az: number,
  bx: number,
  bz: number,
): [number, number] {
  const vx = bx - ax;
  const vz = bz - az;
  const lenSq = vx * vx + vz * vz;
  if (lenSq < 1e-8) return [ax, az];
  const t = Math.max(0, Math.min(1, ((px - ax) * vx + (pz - az) * vz) / lenSq));
  return [ax + vx * t, az + vz * t];
}

function pointInTri2D(px: number, pz: number, t: Tri2D): boolean {
  const v0x = t.cx - t.ax;
  const v0z = t.cz - t.az;
  const v1x = t.bx - t.ax;
  const v1z = t.bz - t.az;
  const v2x = px - t.ax;
  const v2z = pz - t.az;

  const dot00 = v0x * v0x + v0z * v0z;
  const dot01 = v0x * v1x + v0z * v1z;
  const dot02 = v0x * v2x + v0z * v2z;
  const dot11 = v1x * v1x + v1z * v1z;
  const dot12 = v1x * v2x + v1z * v2z;

  const denom = dot00 * dot11 - dot01 * dot01;
  if (Math.abs(denom) < 1e-8) return false;
  const inv = 1 / denom;
  const u = (dot11 * dot02 - dot01 * dot12) * inv;
  const v = (dot00 * dot12 - dot01 * dot02) * inv;
  return u >= 0 && v >= 0 && u + v <= 1;
}

export class CollisionSystem {
  private readonly grid = new Map<string, Tri2D[]>();
  private readonly colliderMeshes: THREE.Mesh[] = [];
  private readonly raycaster = new THREE.Raycaster();
  private readonly tempDir = new THREE.Vector3();
  private bounds = { minX: -616, maxX: 616, minZ: -526, maxZ: 526 };

  constructor(colliderRoot: THREE.Object3D) {
    colliderRoot.updateMatrixWorld(true);
    const va = new THREE.Vector3();
    const vb = new THREE.Vector3();
    const vc = new THREE.Vector3();
    const nrm = new THREE.Vector3();
    const e1 = new THREE.Vector3();
    const e2 = new THREE.Vector3();

    const seenTris = new Set<string>();

    colliderRoot.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      this.colliderMeshes.push(obj);

      const geom = obj.geometry;
      const pos = geom.getAttribute('position');
      if (!pos) return;
      const idx = geom.getIndex();
      const triCount = idx ? idx.count / 3 : pos.count / 3;
      const wm = obj.matrixWorld;

      for (let i = 0; i < triCount; i++) {
        const i0 = idx ? idx.getX(i * 3) : i * 3;
        const i1 = idx ? idx.getX(i * 3 + 1) : i * 3 + 1;
        const i2 = idx ? idx.getX(i * 3 + 2) : i * 3 + 2;

        va.fromBufferAttribute(pos, i0).applyMatrix4(wm);
        vb.fromBufferAttribute(pos, i1).applyMatrix4(wm);
        vc.fromBufferAttribute(pos, i2).applyMatrix4(wm);

        const maxY = Math.max(va.y, vb.y, vc.y);
        const minY = Math.min(va.y, vb.y, vc.y);
        // Only index geometry intersecting player height band (0.2m..2.5m)
        if (maxY < 0.2 || minY > 2.5) continue;

        // Ignore nearly flat ground/roof triangles
        e1.subVectors(vb, va);
        e2.subVectors(vc, va);
        nrm.crossVectors(e1, e2);
        const len = nrm.length();
        if (len < 1e-4) continue;
        nrm.divideScalar(len);
        if (Math.abs(nrm.y) > 0.72) {
          // Use horizontal roof caps only when they sit cleanly in player footprint? Skip, keep vertical walls
          continue;
        }

        // Project wall quad/triangle onto XZ line segment (thin vertical wall footprint)
        const minX = Math.min(va.x, vb.x, vc.x);
        const maxX = Math.max(va.x, vb.x, vc.x);
        const minZ = Math.min(va.z, vb.z, vc.z);
        const maxZ = Math.max(va.z, vb.z, vc.z);

        // Extract distinct horizontal projected edges
        const edges: [number, number, number, number][] = [];
        const pairs: [THREE.Vector3, THREE.Vector3][] = [
          [va, vb],
          [vb, vc],
          [vc, va],
        ];
        for (const [p0, p1] of pairs) {
          const dx = p1.x - p0.x;
          const dz = p1.z - p0.z;
          const l2 = dx * dx + dz * dz;
          if (l2 < 0.04) continue;
          const key =
            p0.x < p1.x || (p0.x === p1.x && p0.z < p1.z)
              ? `${p0.x.toFixed(1)},${p0.z.toFixed(1)}_${p1.x.toFixed(1)},${p1.z.toFixed(1)}`
              : `${p1.x.toFixed(1)},${p1.z.toFixed(1)}_${p0.x.toFixed(1)},${p0.z.toFixed(1)}`;
          if (seenTris.has(key)) continue;
          seenTris.add(key);
          edges.push([p0.x, p0.z, p1.x, p1.z]);
        }
        if (edges.length === 0) continue;

        const tri: Tri2D = {
          ax: va.x,
          az: va.z,
          bx: vb.x,
          bz: vb.z,
          cx: vc.x,
          cz: vc.z,
          minX,
          maxX,
          minZ,
          maxZ,
          edges,
        };

        const c0x = Math.floor(minX / CELL_SIZE);
        const c1x = Math.floor(maxX / CELL_SIZE);
        const c0z = Math.floor(minZ / CELL_SIZE);
        const c1z = Math.floor(maxZ / CELL_SIZE);
        for (let cx = c0x; cx <= c1x; cx++) {
          for (let cz = c0z; cz <= c1z; cz++) {
            const k = `${cx},${cz}`;
            let list = this.grid.get(k);
            if (!list) {
              list = [];
              this.grid.set(k, list);
            }
            list.push(tri);
          }
        }
      }
    });

    // Keep player safely inside campus outer boundary walls
    this.bounds = { minX: -616, maxX: 616, minZ: -526, maxZ: 526 };
  }

  /** Iteratively push a 2D circle out of nearby building walls for smooth sliding movement. */
  resolveHorizontalMovement(nextPos: THREE.Vector3, radius: number): void {
    let px = Math.max(this.bounds.minX + radius, Math.min(this.bounds.maxX - radius, nextPos.x));
    let pz = Math.max(this.bounds.minZ + radius, Math.min(this.bounds.maxZ - radius, nextPos.z));

    for (let iter = 0; iter < 3; iter++) {
      const c0x = Math.floor((px - radius) / CELL_SIZE);
      const c1x = Math.floor((px + radius) / CELL_SIZE);
      const c0z = Math.floor((pz - radius) / CELL_SIZE);
      const c1z = Math.floor((pz + radius) / CELL_SIZE);

      let pushed = false;
      for (let cx = c0x; cx <= c1x; cx++) {
        for (let cz = c0z; cz <= c1z; cz++) {
          const list = this.grid.get(`${cx},${cz}`);
          if (!list) continue;
          for (let i = 0; i < list.length; i++) {
            const tri = list[i];
            if (px + radius < tri.minX || px - radius > tri.maxX || pz + radius < tri.minZ || pz - radius > tri.maxZ) {
              continue;
            }
            for (let j = 0; j < tri.edges.length; j++) {
              const [ax, az, bx, bz] = tri.edges[j];
              const [qx, qz] = closestPointOnSegment2D(px, pz, ax, az, bx, bz);
              const dx = px - qx;
              const dz = pz - qz;
              const dSq = dx * dx + dz * dz;
              if (dSq < radius * radius) {
                const dist = Math.sqrt(dSq);
                if (dist > 1e-5) {
                  const push = radius - dist;
                  px += (dx / dist) * push;
                  pz += (dz / dist) * push;
                } else {
                  // Degenerate overlap: push along edge normal
                  const ex = bx - ax;
                  const ez = bz - az;
                  const el = Math.hypot(ex, ez) || 1;
                  px += (-ez / el) * radius;
                  pz += (ex / el) * radius;
                }
                pushed = true;
              }
            }
            if (pointInTri2D(px, pz, tri)) {
              px += radius * 0.5;
              pushed = true;
            }
          }
        }
      }
      if (!pushed) break;
    }

    nextPos.x = Math.max(this.bounds.minX + radius, Math.min(this.bounds.maxX - radius, px));
    nextPos.z = Math.max(this.bounds.minZ + radius, Math.min(this.bounds.maxZ - radius, pz));
  }

  /** Check whether a vertical ray at (x, z) hits any solid collider building. */
  isInsideBuilding(x: number, z: number, clearance = 1.6): boolean {
    if (x < this.bounds.minX + 2 || x > this.bounds.maxX - 2 || z < this.bounds.minZ + 2 || z > this.bounds.maxZ - 2) {
      return true;
    }
    this.raycaster.set(new THREE.Vector3(x, 60, z), new THREE.Vector3(0, -1, 0));
    this.raycaster.near = 0;
    this.raycaster.far = 59.6;
    const hits = this.raycaster.intersectObjects(this.colliderMeshes, false);
    if (hits.length > 0 && hits[0].point.y > 0.4) return true;

    // Also ensure not kissing a wall
    const probe = new THREE.Vector3(x, 0, z);
    const beforeX = probe.x;
    const beforeZ = probe.z;
    this.resolveHorizontalMovement(probe, clearance);
    return Math.hypot(probe.x - beforeX, probe.z - beforeZ) > 0.25;
  }

  /** Spiral outward from a landmark centroid to pick a guaranteed clear road/plaza spawn point. */
  findSafeTeleportPosition(targetX: number, targetZ: number): THREE.Vector3 {
    // Prefer landing a short distance out so user immediately sees the front facade
    const radii = [18, 24, 30, 36, 42, 12, 6, 48, 56];
    for (const r of radii) {
      const steps = 16;
      for (let i = 0; i < steps; i++) {
        const ang = (i / steps) * Math.PI * 2 + Math.PI * 0.5;
        const px = targetX + Math.cos(ang) * r;
        const pz = targetZ + Math.sin(ang) * r;
        if (!this.isInsideBuilding(px, pz, 1.8)) {
          return new THREE.Vector3(px, 0.12, pz);
        }
      }
    }
    return new THREE.Vector3(targetX, 0.12, targetZ + 25);
  }

  /** Pull the third-person camera forward if a building sits between pivot and desired camera position. */
  clampCameraRay(pivot: THREE.Vector3, desiredCamPos: THREE.Vector3, margin = 0.7): THREE.Vector3 {
    this.tempDir.subVectors(desiredCamPos, pivot);
    const dist = this.tempDir.length();
    if (dist < 0.2) return desiredCamPos;
    this.tempDir.divideScalar(dist);

    this.raycaster.set(pivot, this.tempDir);
    this.raycaster.near = 0.35;
    this.raycaster.far = dist;
    const hits = this.raycaster.intersectObjects(this.colliderMeshes, false);
    if (hits.length > 0) {
      const safeDist = Math.max(1.8, hits[0].distance - margin);
      return desiredCamPos.copy(pivot).addScaledVector(this.tempDir, safeDist);
    }
    return desiredCamPos;
  }

  get meshCount(): number {
    return this.colliderMeshes.length;
  }
}
