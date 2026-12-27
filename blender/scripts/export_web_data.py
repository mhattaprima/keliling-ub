"""Export BVH-verified streetscape scatter transforms from keliling-ub.blend and compact OSM minimap roads for Three.js."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import common_ub as cu  # noqa: E402

OUT_SCATTER = cu.PROJECT_ROOT / "web" / "public" / "data" / "ub-scatter.json"
OUT_ROADS = cu.PROJECT_ROOT / "web" / "public" / "data" / "ub-minimap-roads.json"

PROP_PROTO_KEYS = [
    "Prop_Tree_Angsana",
    "Prop_Tree_Flamboyan",
    "Prop_Tree_Palm",
    "Prop_DoubleLamp_Banner",
    "Prop_StreetLamp",
    "Prop_Bench",
    "Prop_Beam_Shelter",
    "Prop_UB_Signpost",
    "Prop_Gazebo_UB",
    "Prop_Pergola_Selasar",
    "Prop_Planter_Shrubs",
    "Prop_Fence_UB_Segment",
    "Prop_Halte_UB",
    "Prop_Bollard_Set",
    "Prop_TrashBin_Pair",
]

# Name prefix mapping used by assemble_and_render.py inside Scattered_Props
PREFIX_TO_PROTO = [
    ("BeamShelter_", "Prop_Beam_Shelter"),
    ("BeamRover_Parked_", "Parked_BeamRover"),
    ("Parked_BeamRover_", "Parked_BeamRover"),
    ("Signpost_", "Prop_UB_Signpost"),
    ("UB_Signpost_", "Prop_UB_Signpost"),
    ("DoubleLamp_", "Prop_DoubleLamp_Banner"),
    ("BannerLamp_", "Prop_DoubleLamp_Banner"),
    ("Lamp_", "Prop_StreetLamp"),
    ("StreetLamp_", "Prop_StreetLamp"),
    ("Flamboyan_", "Prop_Tree_Flamboyan"),
    ("Angsana_", "Prop_Tree_Angsana"),
    ("Tree_Angsana_", "Prop_Tree_Angsana"),
    ("Palm_", "Prop_Tree_Palm"),
    ("Tree_Palm_", "Prop_Tree_Palm"),
    ("Bench_", "Prop_Bench"),
    ("Gazebo_", "Prop_Gazebo_UB"),
    ("Pergola_", "Prop_Pergola_Selasar"),
    ("Selasar_", "Prop_Pergola_Selasar"),
    ("Planter_", "Prop_Planter_Shrubs"),
    ("Fence_", "Prop_Fence_UB_Segment"),
    ("Halte_", "Prop_Halte_UB"),
    ("Bollard_", "Prop_Bollard_Set"),
    ("TrashBin_", "Prop_TrashBin_Pair"),
    ("Trash_", "Prop_TrashBin_Pair"),
]


def match_proto(name: str) -> str | None:
    for pk in PROP_PROTO_KEYS:
        if name.startswith(pk):
            return pk
    for prefix, proto in PREFIX_TO_PROTO:
        if name.startswith(prefix):
            return proto
    nl = name.lower()
    if "beamrover" in nl or ("beam" in nl and "shelter" not in nl and "rover" in nl):
        return "Parked_BeamRover"
    if "shelter" in nl:
        return "Prop_Beam_Shelter"
    if "signpost" in nl:
        return "Prop_UB_Signpost"
    if "doublelamp" in nl or "banner" in nl:
        return "Prop_DoubleLamp_Banner"
    if "streetlamp" in nl or "lamp" in nl:
        return "Prop_StreetLamp"
    if "flamboyan" in nl:
        return "Prop_Tree_Flamboyan"
    if "angsana" in nl:
        return "Prop_Tree_Angsana"
    if "palm" in nl:
        return "Prop_Tree_Palm"
    if "gazebo" in nl:
        return "Prop_Gazebo_UB"
    if "pergola" in nl or "selasar" in nl:
        return "Prop_Pergola_Selasar"
    if "planter" in nl or "shrub" in nl:
        return "Prop_Planter_Shrubs"
    if "fence" in nl or "pagar" in nl:
        return "Prop_Fence_UB_Segment"
    if "halte" in nl:
        return "Prop_Halte_UB"
    if "bollard" in nl:
        return "Prop_Bollard_Set"
    if "trash" in nl:
        return "Prop_TrashBin_Pair"
    if "bench" in nl:
        return "Prop_Bench"
    return None


def export_scatter() -> None:
    col = bpy.data.collections.get("Scattered_Props")
    if col is None:
        raise RuntimeError("Collection 'Scattered_Props' not found in keliling-ub.blend!")

    groups: dict[str, list[dict]] = {}
    unmatched: list[str] = []

    for obj in col.objects:
        # Only export top-level roots inside Scattered_Props (skip child meshes of hierarchies)
        if obj.parent is not None and obj.parent in set(col.objects):
            continue
        proto = match_proto(obj.name)
        if proto is None:
            unmatched.append(obj.name)
            continue

        loc = obj.matrix_world.translation
        rot = obj.matrix_world.to_euler("XYZ")
        scl = obj.matrix_world.to_scale()

        # Blender (x=+East, y=+North, z=+Up) -> Three.js (x=+East, y=+Up, z=+South=-y)
        entry = {
            "x": round(float(loc.x), 2),
            "y": round(float(loc.z), 2),
            "z": round(float(-loc.y), 2),
            "rotY": round(float(rot.z), 3),
            "scale": round(float((scl.x + scl.y + scl.z) / 3.0), 3),
        }
        groups.setdefault(proto, []).append(entry)

    total = sum(len(v) for v in groups.values())
    OUT_SCATTER.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "meta": {
            "source": "blender/keliling-ub.blend (Scattered_Props)",
            "coordinates": "Three.js (+X East, +Y Up, +Z South)",
            "totalInstances": total,
            "counts": {k: len(v) for k, v in sorted(groups.items())},
            "unmatchedCount": len(unmatched),
        },
        "groups": {k: groups[k] for k in sorted(groups.keys())},
    }
    OUT_SCATTER.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"SCATTER_OK: {OUT_SCATTER} ({OUT_SCATTER.stat().st_size / 1024:.1f} KB) | total={total}")
    print("COUNTS:", json.dumps(payload["meta"]["counts"], indent=2))
    if unmatched:
        print(f"UNMATCHED ({len(unmatched)}): {unmatched[:20]}")


def export_minimap_roads() -> None:
    nodes, ways, _, _ = cu.load_osm()
    keep_classes = {
        "primary": "primary",
        "primary_link": "primary",
        "secondary": "secondary",
        "service": "service",
        "residential": "residential",
        "living_street": "residential",
        "pedestrian": "path",
        "footway": "path",
        "cycleway": "path",
    }

    roads: list[dict] = []
    min_x, max_x = 1e9, -1e9
    min_z, max_z = 1e9, -1e9

    for wid, w in ways.items():
        hw = w.get("tags", {}).get("highway")
        if hw not in keep_classes:
            continue
        cls = keep_classes[hw]
        pts = []
        for nid in w.get("nodes", []):
            if nid not in nodes:
                continue
            bx, by = cu.latlon_to_blender(*nodes[nid])
            tx = round(bx, 1)
            tz = round(-by, 1)
            # Keep within generous campus minimap extent
            if abs(tx) <= 680 and abs(tz) <= 580:
                if not pts or math.hypot(tx - pts[-1][0], tz - pts[-1][1]) >= 2.0:
                    pts.append([tx, tz])
                    if cls in ("primary", "secondary", "service"):
                        min_x = min(min_x, tx)
                        max_x = max(max_x, tx)
                        min_z = min(min_z, tz)
                        max_z = max(max_z, tz)
        if len(pts) >= 2:
            roads.append({"c": cls, "p": pts})

    # Campus lawn outline (Lapangan Rektorat + Bundaran highlight)
    lap_pts = []
    lap_way = ways.get(395819947)
    if lap_way:
        for nid in lap_way.get("nodes", []):
            if nid in nodes:
                bx, by = cu.latlon_to_blender(*nodes[nid])
                lap_pts.append([round(bx, 1), round(-by, 1)])

    OUT_ROADS.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "bounds": {
            "minX": round(min_x, 1),
            "maxX": round(max_x, 1),
            "minZ": round(min_z, 1),
            "maxZ": round(max_z, 1),
        },
        "bundaran": {"x": 71.3, "z": 11.7, "r": 22.0},
        "lapangan": lap_pts,
        "roads": roads,
    }
    OUT_ROADS.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"ROADS_OK: {OUT_ROADS} ({OUT_ROADS.stat().st_size / 1024:.1f} KB) | segments={len(roads)}")


def main() -> None:
    export_scatter()
    export_minimap_roads()


if __name__ == "__main__":
    main()
