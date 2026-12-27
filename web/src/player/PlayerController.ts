import * as THREE from 'three';
import type { MoveAxes } from '../input/InputManager';
import type { TransportMode } from '../types';
import type { CollisionSystem } from '../world/CollisionSystem';

interface RigPose {
  pos: THREE.Vector3;
  rot: THREE.Euler;
}

interface StudentRig {
  root: THREE.Object3D;
  hips: THREE.Object3D | null;
  torso: THREE.Object3D | null;
  head: THREE.Object3D | null;
  armL: THREE.Object3D | null;
  armR: THREE.Object3D | null;
  legL: THREE.Object3D | null;
  legR: THREE.Object3D | null;
  helmetBeam: THREE.Object3D | null;
  helmetBlack: THREE.Object3D | null;
  bind: Map<THREE.Object3D, RigPose>;
}

interface VehicleRig {
  root: THREE.Object3D;
  wheelFront: THREE.Object3D | null;
  wheelRear: THREE.Object3D | null;
  handlebar: THREE.Object3D | null;
  crank: THREE.Object3D | null;
  wheelRadius: number;
  baseHandlebarRotY: number;
}

interface ModeSpec {
  cruiseSpeed: number;
  sprintSpeed: number;
  reverseSpeed: number;
  accel: number;
  decel: number;
  turnRate: number;
  colliderRadius: number;
  maxLeanRad: number;
  hipSeatY: number;
  hipSeatZ: number;
  torsoLeanX: number;
}

export const MODE_SPECS: Record<TransportMode, ModeSpec> = {
  walk: {
    cruiseSpeed: 2.5,
    sprintSpeed: 5.5,
    reverseSpeed: 1.6,
    accel: 18,
    decel: 20,
    turnRate: 2.8,
    colliderRadius: 0.45,
    maxLeanRad: 0.0,
    hipSeatY: 0.88,
    hipSeatZ: 0.0,
    torsoLeanX: 0.0,
  },
  bicycle: {
    cruiseSpeed: 5.8,
    sprintSpeed: 9.2,
    reverseSpeed: 2.2,
    accel: 6.5,
    decel: 9.0,
    turnRate: 2.25,
    colliderRadius: 0.65,
    maxLeanRad: 0.24,
    hipSeatY: 0.82,
    hipSeatZ: 0.14,
    torsoLeanX: -0.22,
  },
  beam: {
    // Official BEAM UB (Beam Rover) speed cap: 25 km/h = 6.944 m/s
    cruiseSpeed: 6.944,
    sprintSpeed: 6.944,
    reverseSpeed: 2.0,
    accel: 8.8,
    decel: 12.0,
    turnRate: 2.4,
    colliderRadius: 0.72,
    maxLeanRad: 0.2,
    hipSeatY: 0.76,
    hipSeatZ: 0.18,
    torsoLeanX: -0.1,
  },
  motor: {
    cruiseSpeed: 13.89, // 50 km/h
    sprintSpeed: 18.06, // 65 km/h
    reverseSpeed: 2.4,
    accel: 10.5,
    decel: 15.0,
    turnRate: 1.95,
    colliderRadius: 0.8,
    maxLeanRad: 0.28,
    hipSeatY: 0.74,
    hipSeatZ: 0.2,
    torsoLeanX: -0.14,
  },
};

const GROUND_Y = 0.12;
const GRAVITY = 19.5;
const JUMP_VEL = 5.4;

function findNamed(root: THREE.Object3D, name: string): THREE.Object3D | null {
  let found: THREE.Object3D | null = null;
  root.traverse((obj) => {
    if (!found && obj.name === name) found = obj;
  });
  return found;
}

function captureBind(obj: THREE.Object3D | null, map: Map<THREE.Object3D, RigPose>): void {
  if (!obj) return;
  map.set(obj, {
    pos: obj.position.clone(),
    rot: obj.rotation.clone(),
  });
}

function buildStudentRig(scene: THREE.Group): StudentRig {
  const bind = new Map<THREE.Object3D, RigPose>();
  const hips = findNamed(scene, 'Hips');
  const torso = findNamed(scene, 'Torso');
  const head = findNamed(scene, 'Head');
  const armL = findNamed(scene, 'Arm_L');
  const armR = findNamed(scene, 'Arm_R');
  const legL = findNamed(scene, 'Leg_L');
  const legR = findNamed(scene, 'Leg_R');
  const helmetBeam = findNamed(scene, 'Helmet_BeamPurple');
  const helmetBlack = findNamed(scene, 'Helmet_Black');

  for (const part of [hips, torso, head, armL, armR, legL, legR]) {
    captureBind(part, bind);
  }

  return {
    root: scene,
    hips,
    torso,
    head,
    armL,
    armR,
    legL,
    legR,
    helmetBeam,
    helmetBlack,
    bind,
  };
}

function buildVehicleRig(scene: THREE.Group, wheelRadius: number): VehicleRig {
  const handlebar = findNamed(scene, 'Handlebar');
  return {
    root: scene,
    wheelFront: findNamed(scene, 'Wheel_Front'),
    wheelRear: findNamed(scene, 'Wheel_Rear'),
    handlebar,
    crank: findNamed(scene, 'Crank_Pedals'),
    wheelRadius,
    baseHandlebarRotY: handlebar ? handlebar.rotation.y : 0,
  };
}

export class PlayerController {
  readonly root = new THREE.Group();
  private readonly tiltPivot = new THREE.Group();
  private readonly student: StudentRig;
  private readonly vehicles: Record<'bicycle' | 'beam' | 'motor', VehicleRig>;
  private readonly collision: CollisionSystem;

  // Spawn on open flat lane just south of Gapura Utama UB (Jl. Veteran), facing North (-Z)
  readonly position = new THREE.Vector3(-56.2, GROUND_Y, 395.0);
  yaw = -0.14; // gently angled toward Gapura centerline (-51.3, 369.3)
  speed = 0;
  private verticalVel = 0;
  private heightOffset = 0;
  private leanAngle = 0;
  private steerAngle = 0;
  private animPhase = 0;
  private wheelSpin = 0;
  private mode: TransportMode = 'walk';

  constructor(
    studentScene: THREE.Group,
    bicycleScene: THREE.Group,
    beamScene: THREE.Group,
    motorScene: THREE.Group,
    collision: CollisionSystem,
  ) {
    this.collision = collision;
    this.root.name = 'Player_Root';
    this.tiltPivot.name = 'Player_TiltPivot';
    this.root.add(this.tiltPivot);

    this.student = buildStudentRig(studentScene);
    this.vehicles = {
      bicycle: buildVehicleRig(bicycleScene, 0.34),
      beam: buildVehicleRig(beamScene, 0.33),
      motor: buildVehicleRig(motorScene, 0.24),
    };

    this.tiltPivot.add(this.student.root);
    this.tiltPivot.add(this.vehicles.bicycle.root);
    this.tiltPivot.add(this.vehicles.beam.root);
    this.tiltPivot.add(this.vehicles.motor.root);

    this.setMode('walk');
    this.syncTransform();
  }

  get currentMode(): TransportMode {
    return this.mode;
  }

  get speedMs(): number {
    return Math.abs(this.speed);
  }

  get speedKmh(): number {
    return Math.abs(this.speed) * 3.6;
  }

  setMode(mode: TransportMode): void {
    this.mode = mode;
    this.vehicles.bicycle.root.visible = mode === 'bicycle';
    this.vehicles.beam.root.visible = mode === 'beam';
    this.vehicles.motor.root.visible = mode === 'motor';

    if (this.student.helmetBeam) this.student.helmetBeam.visible = mode === 'beam';
    if (this.student.helmetBlack) this.student.helmetBlack.visible = mode === 'motor';

    // Reset jump when switching to a vehicle
    if (mode !== 'walk') {
      this.heightOffset = 0;
      this.verticalVel = 0;
    }

    // Cap speed cleanly when switching down (e.g. Motor -> BEAM UB 25 km/h)
    const maxS = MODE_SPECS[mode].sprintSpeed;
    if (Math.abs(this.speed) > maxS) {
      this.speed = Math.sign(this.speed) * maxS;
    }

    this.updatePose(0.016, 0);
  }

  teleport(pos: THREE.Vector3, yaw = this.yaw): void {
    this.position.set(pos.x, GROUND_Y, pos.z);
    this.yaw = yaw;
    this.speed = 0;
    this.heightOffset = 0;
    this.verticalVel = 0;
    this.leanAngle = 0;
    this.collision.resolveHorizontalMovement(this.position, MODE_SPECS[this.mode].colliderRadius);
    this.syncTransform();
  }

  update(dt: number, axes: MoveAxes): void {
    const spec = MODE_SPECS[this.mode];

    // Speed target & acceleration/braking
    let targetSpeed = 0;
    if (axes.forward > 0.01) {
      targetSpeed = (axes.sprint ? spec.sprintSpeed : spec.cruiseSpeed) * axes.forward;
    } else if (axes.forward < -0.01) {
      targetSpeed = spec.reverseSpeed * axes.forward;
    }

    if (this.mode !== 'walk' && axes.brakeOrJump) {
      // Dedicated braking on Space for vehicles
      const brakeRate = spec.decel * 1.9;
      if (Math.abs(this.speed) <= brakeRate * dt) this.speed = 0;
      else this.speed -= Math.sign(this.speed) * brakeRate * dt;
    } else {
      const rate = Math.abs(targetSpeed) > Math.abs(this.speed) ? spec.accel : spec.decel;
      const diff = targetSpeed - this.speed;
      const maxDelta = rate * dt;
      if (Math.abs(diff) <= maxDelta) this.speed = targetSpeed;
      else this.speed += Math.sign(diff) * maxDelta;
    }

    // Steering & turning
    const turnInput = axes.turn; // +1 right, -1 left
    const speedFactor =
      this.mode === 'walk'
        ? 1.0
        : Math.min(1.0, Math.abs(this.speed) / 2.2) * (this.speed < -0.1 ? -1 : 1);
    const activeTurn = -turnInput * spec.turnRate * speedFactor;
    this.yaw += activeTurn * dt;

    // Gentle jump on foot
    if (this.mode === 'walk') {
      if (axes.brakeOrJump && this.heightOffset <= 0.001) {
        this.verticalVel = JUMP_VEL;
      }
      if (this.heightOffset > 0 || this.verticalVel > 0) {
        this.verticalVel -= GRAVITY * dt;
        this.heightOffset += this.verticalVel * dt;
        if (this.heightOffset <= 0) {
          this.heightOffset = 0;
          this.verticalVel = 0;
        }
      }
    }

    // Move along forward vector (-sin(yaw), 0, -cos(yaw)) so yaw=0 moves toward -Z (North)
    const dirX = -Math.sin(this.yaw);
    const dirZ = -Math.cos(this.yaw);
    this.position.x += dirX * this.speed * dt;
    this.position.z += dirZ * this.speed * dt;
    this.collision.resolveHorizontalMovement(this.position, spec.colliderRadius);

    // Frame-rate independent lean & steer smoothing
    const smoothT = 1 - Math.exp(-10 * dt);
    const targetLean = -turnInput * spec.maxLeanRad * Math.min(1, Math.abs(this.speed) / 5.5);
    this.leanAngle += (targetLean - this.leanAngle) * smoothT;
    const targetSteer = -turnInput * 0.42;
    this.steerAngle += (targetSteer - this.steerAngle) * smoothT;

    this.updatePose(dt, turnInput);
    this.syncTransform();
  }

  private updatePose(dt: number, _turnInput: number): void {
    const absSpeed = Math.abs(this.speed);
    const s = this.student;
    const bind = (obj: THREE.Object3D | null) => (obj ? s.bind.get(obj) : undefined);
    const spec = MODE_SPECS[this.mode];

    if (this.mode === 'walk') {
      const cycleSpeed = absSpeed > 0.15 ? 4.2 + absSpeed * 1.4 : 1.8;
      this.animPhase += dt * cycleSpeed;
      const stride = Math.min(1, absSpeed / 3.8);
      const swing = Math.sin(this.animPhase) * (0.15 + 0.58 * stride) * (absSpeed > 0.15 ? 1 : 0);
      const bob = absSpeed > 0.15 ? Math.abs(Math.cos(this.animPhase)) * 0.045 * stride : Math.sin(this.animPhase) * 0.012;

      const hipsB = bind(s.hips);
      if (s.hips && hipsB) {
        s.hips.position.set(hipsB.pos.x, hipsB.pos.y + bob, hipsB.pos.z);
        s.hips.rotation.copy(hipsB.rot);
      }
      const torsoB = bind(s.torso);
      if (s.torso && torsoB) {
        s.torso.rotation.set(torsoB.rot.x - absSpeed * 0.03, torsoB.rot.y + swing * 0.08, torsoB.rot.z);
      }
      const armLB = bind(s.armL);
      const armRB = bind(s.armR);
      if (s.armL && armLB) s.armL.rotation.set(armLB.rot.x + swing * 0.85, armLB.rot.y, armLB.rot.z);
      if (s.armR && armRB) s.armR.rotation.set(armRB.rot.x - swing * 0.85, armRB.rot.y, armRB.rot.z);

      const legLB = bind(s.legL);
      const legRB = bind(s.legR);
      if (s.legL && legLB) s.legL.rotation.set(legLB.rot.x - swing, legLB.rot.y, legLB.rot.z);
      if (s.legR && legRB) s.legR.rotation.set(legRB.rot.x + swing, legRB.rot.y, legRB.rot.z);
      return;
    }

    // Vehicle modes: spin wheels, steer handlebars, seat student cleanly
    const v = this.vehicles[this.mode];
    this.wheelSpin += (this.speed / v.wheelRadius) * dt;
    if (v.wheelFront) v.wheelFront.rotation.x = -this.wheelSpin;
    if (v.wheelRear) v.wheelRear.rotation.x = -this.wheelSpin;
    if (v.handlebar) v.handlebar.rotation.y = v.baseHandlebarRotY + this.steerAngle;

    let pedalPhase = 0;
    if (v.crank) {
      if (this.mode === 'bicycle' || (this.mode === 'beam' && absSpeed > 0.4)) {
        const crankMult = this.mode === 'bicycle' ? 1.05 : 0.45;
        this.animPhase += dt * absSpeed * crankMult;
        pedalPhase = this.animPhase;
        v.crank.rotation.x = -pedalPhase;
      }
    }

    const hipsB = bind(s.hips);
    if (s.hips && hipsB) {
      s.hips.position.set(hipsB.pos.x, spec.hipSeatY, spec.hipSeatZ);
      s.hips.rotation.copy(hipsB.rot);
    }

    const torsoB = bind(s.torso);
    if (s.torso && torsoB) {
      s.torso.rotation.set(torsoB.rot.x + spec.torsoLeanX, torsoB.rot.y, torsoB.rot.z);
    }

    // Arms reaching forward to grip handlebar
    const armAngleX = this.mode === 'bicycle' ? 0.92 : this.mode === 'beam' ? 0.78 : 0.72;
    const armLB = bind(s.armL);
    const armRB = bind(s.armR);
    if (s.armL && armLB) s.armL.rotation.set(armLB.rot.x + armAngleX, armLB.rot.y + 0.14, armLB.rot.z - 0.12);
    if (s.armR && armRB) s.armR.rotation.set(armRB.rot.x + armAngleX, armRB.rot.y - 0.14, armRB.rot.z + 0.12);

    // Legs seated / pedaling
    const legLB = bind(s.legL);
    const legRB = bind(s.legR);
    if (this.mode === 'bicycle') {
      const pL = Math.sin(pedalPhase) * 0.28;
      const pR = Math.sin(pedalPhase + Math.PI) * 0.28;
      if (s.legL && legLB) s.legL.rotation.set(legLB.rot.x + 0.62 + pL, legLB.rot.y, legLB.rot.z - 0.08);
      if (s.legR && legRB) s.legR.rotation.set(legRB.rot.x + 0.62 + pR, legRB.rot.y, legRB.rot.z + 0.08);
    } else if (this.mode === 'beam') {
      const pL = absSpeed > 0.4 ? Math.sin(pedalPhase) * 0.18 : 0;
      const pR = absSpeed > 0.4 ? Math.sin(pedalPhase + Math.PI) * 0.18 : 0;
      if (s.legL && legLB) s.legL.rotation.set(legLB.rot.x + 0.78 + pL, legLB.rot.y, legLB.rot.z - 0.1);
      if (s.legR && legRB) s.legR.rotation.set(legRB.rot.x + 0.78 + pR, legRB.rot.y, legRB.rot.z + 0.1);
    } else {
      // Motorcycle: knees tucked comfortably inside floorboard
      if (s.legL && legLB) s.legL.rotation.set(legLB.rot.x + 0.85, legLB.rot.y, legLB.rot.z - 0.16);
      if (s.legR && legRB) s.legR.rotation.set(legRB.rot.x + 0.85, legRB.rot.y, legRB.rot.z + 0.16);
    }
  }

  private syncTransform(): void {
    this.root.position.set(this.position.x, this.position.y + this.heightOffset, this.position.z);
    this.root.rotation.y = this.yaw;
    this.tiltPivot.rotation.z = this.leanAngle;
  }
}
