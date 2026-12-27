export type TransportMode = 'walk' | 'bicycle' | 'beam' | 'motor';

export type TimePreset = 'pagi' | 'siang' | 'sore';

export type CameraMode = 'third-person' | 'drone';

export type LandmarkCategory =
  | 'gerbang'
  | 'landmark'
  | 'fakultas'
  | 'fasilitas'
  | 'ibadah'
  | 'olahraga';

export interface Landmark {
  id: string;
  name: string;
  shortName: string;
  category: LandmarkCategory;
  tier: 'hero' | 'detailed' | 'context';
  lat: number;
  lon: number;
  localX: number;
  localZ: number;
  blenderY: number;
  osmMatched: boolean;
  osmName: string | null;
  osmRef: string | null;
  description: string;
}

export interface LandmarksFile {
  meta: {
    title: string;
    source: string;
    origin: {
      name: string;
      lat: number;
      lon: number;
    };
    bbox: {
      south: number;
      west: number;
      north: number;
      east: number;
      width_m: number;
      height_m: number;
    };
    stats: Record<string, unknown>;
  };
  landmarks: Landmark[];
}

export interface ScatterItem {
  x: number;
  y: number;
  z: number;
  rotY: number;
  scale: number;
}

export interface ScatterFile {
  meta: {
    source: string;
    coordinates: string;
    totalInstances: number;
    counts: Record<string, number>;
    unmatchedCount: number;
  };
  groups: Record<string, ScatterItem[]>;
}

export interface MinimapRoadSegment {
  c: 'primary' | 'secondary' | 'service' | 'residential' | 'path';
  p: [number, number][];
}

export interface MinimapRoadsFile {
  bounds: {
    minX: number;
    maxX: number;
    minZ: number;
    maxZ: number;
  };
  bundaran: { x: number; z: number; r: number };
  lapangan: [number, number][];
  roads: MinimapRoadSegment[];
}

export interface PlayerTelemetry {
  x: number;
  y: number;
  z: number;
  yaw: number;
  speedMs: number;
  speedKmh: number;
  mode: TransportMode;
  cameraMode: CameraMode;
  nearestLandmark: Landmark | null;
  nearestDistance: number;
}
