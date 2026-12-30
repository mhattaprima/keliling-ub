import * as THREE from 'three';
import type { MoveAxes } from '../input/InputManager';
import type { CameraMode, TransportMode } from '../types';
import type { CollisionSystem } from '../world/CollisionSystem';

const MODE_DISTANCE: Record<TransportMode, number> = {
  walk: 5.2,
  bicycle: 6.4,
  beam: 6.4,
  motor: 7.4,
};

export class CameraRig {
  private readonly camera: THREE.PerspectiveCamera;
  private readonly collision: CollisionSystem;

  private mode: CameraMode = 'third-person';
  private yaw = 0; // Matches player yaw when behind player
  private pitch = 0.24; // ~14° looking gently down
  private distance = 5.4;
  private zoomOffset = 0;
  private userOrbitTimer = 0;

  private readonly smoothPivot = new THREE.Vector3(-51.3, 1.8, 392.0);
  private readonly smoothPos = new THREE.Vector3(-51.3, 4.2, 398.0);
  private readonly desiredPos = new THREE.Vector3();
  private readonly dronePos = new THREE.Vector3(-30, 88, 220);
  private droneYaw = 0.22;
  private dronePitch = 0.56;

  constructor(camera: THREE.PerspectiveCamera, collision: CollisionSystem) {
    this.camera = camera;
    this.collision = collision;
  }

  get currentMode(): CameraMode {
    return this.mode;
  }

  setMode(mode: CameraMode, playerPos: THREE.Vector3, playerYaw: number): void {
    this.mode = mode;
    if (mode === 'drone') {
      this.dronePos.set(
        playerPos.x + Math.sin(playerYaw) * 45,
        Math.max(60, playerPos.y + 72),
        playerPos.z + Math.cos(playerYaw) * 45,
      );
      this.droneYaw = playerYaw;
      this.dronePitch = 0.58;
      const fwdX = -Math.sin(this.droneYaw);
      const fwdZ = -Math.cos(this.droneYaw);
      this.camera.position.copy(this.dronePos);
      this.camera.lookAt(
        this.dronePos.x + fwdX * Math.cos(this.dronePitch) * 40,
        this.dronePos.y - Math.sin(this.dronePitch) * 40,
        this.dronePos.z + fwdZ * Math.cos(this.dronePitch) * 40,
      );
    } else {
      this.snapToTarget(playerPos, playerYaw);
    }
  }

  toggleMode(playerPos: THREE.Vector3, playerYaw: number): CameraMode {
    const next: CameraMode = this.mode === 'third-person' ? 'drone' : 'third-person';
    this.setMode(next, playerPos, playerYaw);
    return next;
  }

  snapToTarget(playerPos: THREE.Vector3, playerYaw: number, pitchOverride = 0.22): void {
    this.yaw = playerYaw;
    this.pitch = pitchOverride;
    this.userOrbitTimer = 0;
    this.smoothPivot.set(playerPos.x, playerPos.y + 1.65, playerPos.z);
    const d = Math.max(3.5, Math.min(15, this.distance + this.zoomOffset));
    this.desiredPos.set(
      this.smoothPivot.x + Math.sin(this.yaw) * Math.cos(this.pitch) * d,
      this.smoothPivot.y + Math.sin(this.pitch) * d,
      this.smoothPivot.z + Math.cos(this.yaw) * Math.cos(this.pitch) * d,
    );
    this.collision.clampCameraRay(this.smoothPivot, this.desiredPos);
    this.smoothPos.copy(this.desiredPos);
    this.camera.position.copy(this.smoothPos);
    this.camera.lookAt(this.smoothPivot);
  }

  update(
    dt: number,
    playerPos: THREE.Vector3,
    playerYaw: number,
    playerSpeed: number,
    transportMode: TransportMode,
    orbit: { yaw: number; pitch: number; zoom: number },
    axes: MoveAxes,
  ): void {
    if (this.mode === 'drone') {
      this.droneYaw += orbit.yaw;
      this.dronePitch = Math.max(0.08, Math.min(1.42, this.dronePitch + orbit.pitch));

      const speed = axes.sprint ? 95 : 42;
      const fwdX = -Math.sin(this.droneYaw);
      const fwdZ = -Math.cos(this.droneYaw);
      const rightX = Math.cos(this.droneYaw);
      const rightZ = -Math.sin(this.droneYaw);

      this.dronePos.x += (fwdX * axes.forward + rightX * axes.turn) * speed * dt;
      this.dronePos.z += (fwdZ * axes.forward + rightZ * axes.turn) * speed * dt;
      this.dronePos.y = Math.max(8, Math.min(280, this.dronePos.y + (axes.ascend - orbit.zoom * 0.4) * speed * dt));

      this.dronePos.x = Math.max(-720, Math.min(720, this.dronePos.x));
      this.dronePos.z = Math.max(-640, Math.min(640, this.dronePos.z));

      this.camera.position.copy(this.dronePos);
      const lookX = this.dronePos.x + fwdX * Math.cos(this.dronePitch) * 40;
      const lookY = this.dronePos.y - Math.sin(this.dronePitch) * 40;
      const lookZ = this.dronePos.z + fwdZ * Math.cos(this.dronePitch) * 40;
      this.camera.lookAt(lookX, lookY, lookZ);
      return;
    }

    // Third-person smooth follow + orbit + anti-clipping
    if (Math.abs(orbit.yaw) > 0.0001 || Math.abs(orbit.pitch) > 0.0001) {
      this.yaw += orbit.yaw;
      this.pitch = Math.max(-0.08, Math.min(0.88, this.pitch + orbit.pitch));
      this.userOrbitTimer = 2.2;
    } else {
      this.userOrbitTimer = Math.max(0, this.userOrbitTimer - dt);
    }

    if (Math.abs(orbit.zoom) > 0.0001) {
      this.zoomOffset = Math.max(-2.0, Math.min(8.5, this.zoomOffset + orbit.zoom * 0.9));
    }

    // Gently realign behind player while moving if user isn't actively orbiting
    if (this.userOrbitTimer <= 0 && Math.abs(playerSpeed) > 0.4) {
      let diff = playerYaw - this.yaw;
      while (diff > Math.PI) diff -= Math.PI * 2;
      while (diff < -Math.PI) diff += Math.PI * 2;
      this.yaw += diff * (1 - Math.exp(-3.4 * dt));
    }

    const baseDist = MODE_DISTANCE[transportMode];
    const targetDist = Math.max(3.5, Math.min(15.0, baseDist + this.zoomOffset));
    this.distance += (targetDist - this.distance) * (1 - Math.exp(-5.0 * dt));

    const pivotTargetY = playerPos.y + (transportMode === 'walk' ? 1.68 : 1.55);
    const pivotT = 1 - Math.exp(-10.5 * dt);
    this.smoothPivot.x += (playerPos.x - this.smoothPivot.x) * pivotT;
    this.smoothPivot.y += (pivotTargetY - this.smoothPivot.y) * pivotT;
    this.smoothPivot.z += (playerPos.z - this.smoothPivot.z) * pivotT;

    const horiz = Math.cos(this.pitch) * this.distance;
    this.desiredPos.set(
      this.smoothPivot.x + Math.sin(this.yaw) * horiz,
      this.smoothPivot.y + Math.sin(this.pitch) * this.distance,
      this.smoothPivot.z + Math.cos(this.yaw) * horiz,
    );

    if (this.desiredPos.y < 1.15) this.desiredPos.y = 1.15;
    this.collision.clampCameraRay(this.smoothPivot, this.desiredPos, 0.75);

    const camT = 1 - Math.exp(-11.0 * dt);
    this.smoothPos.lerp(this.desiredPos, camT);
    this.camera.position.copy(this.smoothPos);
    this.camera.lookAt(this.smoothPivot.x, this.smoothPivot.y + 0.12, this.smoothPivot.z);
  }
}
