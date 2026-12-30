import * as THREE from 'three';
import { SoundFX } from './audio/SoundFX';
import { CameraRig } from './camera/CameraRig';
import { InputManager } from './input/InputManager';
import { PlayerController } from './player/PlayerController';
import './styles.css';
import type { Landmark, TimePreset, TransportMode } from './types';
import { HudController } from './ui/HudController';
import { CollisionSystem } from './world/CollisionSystem';
import { buildCampusArchitecturalPolish, type BuildingPolishHandle } from './world/BuildingPolisher';
import { PostProcessing } from './world/PostProcessing';
import { SkyAndLighting } from './world/SkyAndLighting';
import { isSoftwareWebGL, scheduleAfterDraw } from './world/WebGLUtils';
import { loadCampusWorld } from './world/WorldLoader';

const TIME_ORDER: TimePreset[] = ['pagi', 'siang', 'sore'];
const MODE_HOTKEYS: Record<1 | 2 | 3 | 4, TransportMode> = {
  1: 'walk',
  2: 'bicycle',
  3: 'beam',
  4: 'motor',
};

// Curated open-air framing viewpoints for iconic UB hero landmarks (avoid landing flush against walls)
const HERO_VIEWPOINTS: Record<string, { x: number; z: number; targetX: number; targetZ: number; pitch?: number }> = {
  'gapura-veteran': { x: -56.2, z: 396.0, targetX: -51.3, targetZ: 369.3, pitch: 0.14 },
  rektorat: { x: 10.0, z: -16.0, targetX: -81.5, targetZ: -20.0, pitch: 0.04 },
  'lapangan-rektorat': { x: 46.0, z: 2.0, targetX: -40.0, targetZ: -12.0, pitch: 0.08 },
  'bundaran-ub': { x: 35.0, z: 36.0, targetX: 70.5, targetZ: 12.2, pitch: 0.06 },
  feb: { x: 30.0, z: -24.0, targetX: 31.1, targetZ: -74.0, pitch: 0.08 },
  filkom: { x: 32.0, z: 186.0, targetX: 80.8, targetZ: 165.9, pitch: 0.08 },
  'masjid-raden-patah': { x: 146.0, z: -58.0, targetX: 189.3, targetZ: -91.4, pitch: 0.12 },
  'samantha-krida': { x: 204.0, z: 60.0, targetX: 250.6, targetZ: 48.3, pitch: 0.14 },
  'gor-pertamina': { x: 242.0, z: 128.0, targetX: 291.4, targetZ: 111.0, pitch: 0.14 },
  'perpustakaan-pusat': { x: 36.0, z: 72.0, targetX: -9.5, targetZ: 81.2, pitch: 0.12 },
  widyaloka: { x: 18.0, z: -72.0, targetX: -24.9, targetZ: -82.5, pitch: 0.12 },
};

function findNearestLandmark(x: number, z: number, landmarks: Landmark[]): { landmark: Landmark | null; dist: number } {
  let best: Landmark | null = null;
  let bestDist = Infinity;
  for (let i = 0; i < landmarks.length; i++) {
    const lm = landmarks[i];
    const d = Math.hypot(x - lm.localX, z - lm.localZ);
    if (d < bestDist) {
      bestDist = d;
      best = lm;
    }
  }
  return { landmark: best, dist: bestDist };
}

async function bootstrap(): Promise<void> {
  const canvas = document.getElementById('game-canvas') as HTMLCanvasElement | null;
  const hudRoot = document.getElementById('hud-root') as HTMLElement | null;
  if (!canvas || !hudRoot) {
    throw new Error('Elemen #game-canvas atau #hud-root tidak ditemukan di halaman.');
  }

  const softwareGl = isSoftwareWebGL();
  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: !softwareGl,
    powerPreference: 'high-performance',
  });
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.setPixelRatio(softwareGl ? 1 : Math.min(window.devicePixelRatio || 1, 1.5));
  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.04;
  renderer.shadowMap.enabled = !softwareGl;
  renderer.shadowMap.type = THREE.PCFShadowMap;

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(60, window.innerWidth / window.innerHeight, 0.55, 7200);
  const skyLighting = new SkyAndLighting(scene, renderer);
  const postProcessing = softwareGl ? null : new PostProcessing(renderer, scene, camera);
  postProcessing?.setTimePreset(skyLighting.preset);
  const sfx = new SoundFX();

  let player: PlayerController | null = null;
  let cameraRig: CameraRig | null = null;
  let collision: CollisionSystem | null = null;
  let world: Awaited<ReturnType<typeof loadCampusWorld>> | null = null;
  let buildingPolish: BuildingPolishHandle | null = null;
  let landmarks: Landmark[] = [];
  let hud!: HudController;

  const switchMode = (mode: TransportMode) => {
    if (!player) return;
    player.setMode(mode);
    hud.setActiveMode(mode);
    sfx.playClick();
  };

  const applyTimePreset = (next: TimePreset) => {
    skyLighting.setTimePreset(next);
    postProcessing?.setTimePreset(next);
    world?.pbr.setTimePreset(next);
    buildingPolish?.setTimePreset(next);
    hud.setTimePreset(next);
  };

  const cycleTime = () => {
    const idx = TIME_ORDER.indexOf(skyLighting.preset);
    const next = TIME_ORDER[(idx + 1) % TIME_ORDER.length];
    applyTimePreset(next);
    sfx.playClick();
  };

  const toggleCamera = () => {
    if (!cameraRig || !player) return;
    const next = cameraRig.toggleMode(player.position, player.yaw);
    hud.setCameraMode(next);
    sfx.playClick();
  };

  const teleportTo = (lm: Landmark) => {
    if (!player || !collision || !cameraRig) return;
    const preset = HERO_VIEWPOINTS[lm.id];
    const targetX = preset ? preset.targetX : lm.localX;
    const targetZ = preset ? preset.targetZ : lm.localZ;
    let safePos: THREE.Vector3;
    if (preset && !collision.isInsideBuilding(preset.x, preset.z, 1.4)) {
      safePos = new THREE.Vector3(preset.x, 0.12, preset.z);
    } else {
      safePos = collision.findSafeTeleportPosition(lm.localX, lm.localZ);
    }
    const faceYaw = Math.atan2(-(targetX - safePos.x), -(targetZ - safePos.z));
    player.teleport(safePos, faceYaw);
    cameraRig.setMode('third-person', player.position, player.yaw);
    cameraRig.snapToTarget(player.position, player.yaw, preset?.pitch ?? 0.16);
    hud.setCameraMode('third-person');
    sfx.playClick();
  };

  const input = new InputManager(canvas, {
    onModeHotkey: (idx) => switchMode(MODE_HOTKEYS[idx]),
    onToggleCamera: toggleCamera,
    onCycleTime: cycleTime,
    onToggleMap: () => hud.toggleMapModal(),
    onToggleHelp: () => hud.toggleHelpModal(),
    onBell: () => {
      if (player) sfx.playBell(player.currentMode);
    },
    onEscape: () => hud.closeModals(),
  });

  hud = new HudController(hudRoot, {
    onSelectMode: switchMode,
    onTeleport: teleportTo,
    onCycleTime: cycleTime,
    onToggleCamera: toggleCamera,
    onToggleAudio: () => sfx.toggle(),
    onBell: () => {
      if (player) sfx.playBell(player.currentMode);
    },
    onModalStateChange: (open) => input.setModalOpen(open),
    onDiscoveryUnlocked: () => sfx.playDiscovery(),
    onVirtualJoystick: (f, t, sprint) => input.setVirtualJoystick(f, t, sprint),
  });

  // WebGL context loss guard
  canvas.addEventListener('webglcontextlost', (e) => {
    e.preventDefault();
  });

  try {
    const loadedWorld = await loadCampusWorld(renderer, (pct, label) => hud.updateLoading(pct, label));
    world = loadedWorld;
    landmarks = loadedWorld.landmarksData.landmarks;

    scene.add(loadedWorld.terrainGroup);
    scene.add(loadedWorld.heroGroup);
    scene.add(loadedWorld.buildingsGroup);
    scene.add(loadedWorld.collidersGroup);
    scene.add(loadedWorld.streetscapeGroup);

    collision = new CollisionSystem(loadedWorld.collidersGroup);

    buildingPolish = buildCampusArchitecturalPolish(
      loadedWorld.heroGroup,
      loadedWorld.buildingsGroup,
      landmarks,
      collision,
      renderer,
    );
    scene.add(buildingPolish.group);
    loadedWorld.pbr.setTimePreset(skyLighting.preset);
    buildingPolish.setTimePreset(skyLighting.preset);

    player = new PlayerController(
      loadedWorld.studentScene,
      loadedWorld.bicycleScene,
      loadedWorld.beamRoverScene,
      loadedWorld.motorcycleScene,
      collision,
    );
    scene.add(player.root);

    cameraRig = new CameraRig(camera, collision);
    cameraRig.snapToTarget(player.position, player.yaw, 0.12);
    skyLighting.updateShadowTarget(player.position.x, player.position.z);

    hud.mountGameHud(landmarks, loadedWorld.minimapRoads);

    // Expose read-only telemetry hook for automated QA/playtesting
    Object.assign(window, {
      __KELILING_UB__: {
        renderer,
        scene,
        camera,
        getTelemetry: () => {
          if (!player || !cameraRig) return null;
          const near = findNearestLandmark(player.position.x, player.position.z, landmarks);
          return {
            x: Number(player.position.x.toFixed(2)),
            y: Number(player.position.y.toFixed(2)),
            z: Number(player.position.z.toFixed(2)),
            yaw: Number(player.yaw.toFixed(3)),
            speedKmh: Number(player.speedKmh.toFixed(1)),
            mode: player.currentMode,
            cameraMode: cameraRig.currentMode,
            timePreset: skyLighting.preset,
            nearest: near.landmark?.id ?? null,
            nearestDist: Number(near.dist.toFixed(1)),
            scatterInstances: loadedWorld.scatterStats.totalInstances,
            scatterDrawCalls: loadedWorld.scatterStats.drawCalls,
            colliders: collision?.meshCount ?? 0,
            pbrStats: loadedWorld.pbr.stats,
            polishStats: buildingPolish?.stats ?? null,
            skyStats: skyLighting.skyStats,
            hdrPipeline: postProcessing?.getStats() ?? { mode: 'software-direct' },
          };
        },
        setMode: switchMode,
        teleportToId: (id: string) => {
          const lm = landmarks.find((l) => l.id === id);
          if (lm) {
            teleportTo(lm);
            if (softwareGl) renderFrame();
          }
        },
        setTimePreset: (p: TimePreset) => {
          applyTimePreset(p);
          if (softwareGl) renderFrame();
        },
        toggleCamera: () => {
          toggleCamera();
          if (softwareGl) renderFrame();
        },
        renderNow: () => {
          renderFrame();
        },
      },
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    console.error('[Keliling UB] Load error:', err);
    hud.showLoadingError(message);
    return;
  }

  const onResize = () => {
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
    postProcessing?.resize(window.innerWidth, window.innerHeight);
  };
  window.addEventListener('resize', onResize);

  const timer = new THREE.Timer();
  timer.connect(document);

  let shadowTimer = 0;
  let elapsedSec = 0;

  const renderFrame = () => {
    timer.update();
    const dt = Math.min(Math.max(timer.getDelta(), 0), 0.1);
    elapsedSec += dt;

    world?.pbr.update(dt);
    buildingPolish?.update(elapsedSec);

    const axes = input.getMoveAxes();
    const orbit = input.consumeOrbit();

    if (player && cameraRig) {
      if (cameraRig.currentMode === 'third-person') {
        player.update(dt, axes);
      }
      cameraRig.update(dt, player.position, player.yaw, player.speed, player.currentMode, orbit, axes);
      sfx.updateVehicleHum(player.currentMode, player.speedMs);

      // Update shadow focus smoothly
      shadowTimer += dt;
      if (shadowTimer >= 0.05) {
        shadowTimer = 0;
        const focusX = cameraRig.currentMode === 'drone' ? camera.position.x : player.position.x;
        const focusZ = cameraRig.currentMode === 'drone' ? camera.position.z : player.position.z;
        skyLighting.updateShadowTarget(focusX, focusZ);
      }

      const near = findNearestLandmark(player.position.x, player.position.z, landmarks);
      hud.updateFrame(
        player.position.x,
        player.position.z,
        player.yaw,
        player.speedKmh,
        player.currentMode,
        near.landmark,
        near.dist,
      );
    }

    if (postProcessing) {
      postProcessing.render();
    } else {
      renderer.render(scene, camera);
    }
  };

  if (softwareGl) {
    let cancelPending: (() => void) | null = null;
    const tickSoftware = () => {
      renderFrame();
      cancelPending = scheduleAfterDraw(renderer, tickSoftware, 80);
    };
    tickSoftware();
    window.addEventListener('beforeunload', () => cancelPending?.());
  } else {
    renderer.setAnimationLoop(renderFrame);
  }
}

void bootstrap();
