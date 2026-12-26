"""Shared coordinate, OSM, PBR palette, geometry, and glTF export utilities for Keliling UB (Blender 5.3+)."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Iterable

import bmesh
import bpy
from mathutils import Vector

PROJECT_ROOT = Path(r"c:\UB Maps")
OSM_RAW_PATH = PROJECT_ROOT / "data" / "ub-osm-raw.json"
LANDMARKS_PATH = PROJECT_ROOT / "data" / "ub-landmarks.json"
MODULES_DIR = PROJECT_ROOT / "blender" / "modules"
EXPORTS_DIR = PROJECT_ROOT / "blender" / "exports"
RENDERS_DIR = PROJECT_ROOT / "blender" / "renders"

# Local metric origin: Lapangan Rektorat / Bundaran UB, Kampus I Jl. Veteran Malang
ORIGIN_LAT = -7.9525
ORIGIN_LON = 112.6138
METERS_PER_DEG_LAT = 110574.0
METERS_PER_DEG_LON = 111320.0 * math.cos(math.radians(ORIGIN_LAT))

# Exact OSM IDs owned by hero-landmarks (skipped by campus-buildings to prevent duplicates)
HERO_OSM_WAYS: set[int] = {
    1189283906,  # Gapura / Pos Gerbang Veteran
    1189283907,  # Pos Gerbang BNI Veteran
    1189283908,  # Pos Gerbang Suhat
    1189283909,  # Pos Gerbang Bethek
    1189283911,  # Pos Gerbang Watugong
    1189283912,  # Pos Bundaran UB
    395819952,   # Gedung Widyaloka
    395819948,   # Masjid Raden Patah UB
    395819942,   # Samantha Krida
    395819941,   # GOR Pertamina UB
    249845784,   # FILKOM F
    395819918,   # FILKOM G
    395819958,   # FILKOM A
    1053831364,  # FILKOM Ext.
    395819924,   # FILKOM H
    395819925,   # FILKOM GKM
    1050437612,  # Gedung Rektorat Junction
    438091374,   # Perpustakaan Gedung Baru
}

HERO_OSM_RELATIONS: set[int] = {
    21205466,  # Gedung Rektorat
    16086993,  # Gedung Rektorat Lama
    17960607,  # Perpustakaan Brawijaya
    9617075,   # FILKOM Gedung Riset Bersama
}


def ensure_dirs() -> None:
    for d in (MODULES_DIR, EXPORTS_DIR, RENDERS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def latlon_to_blender(lat: float, lon: float) -> tuple[float, float]:
    """Convert lat/lon to Blender local metric coordinates (x=+East m, y=+North m)."""
    x = (lon - ORIGIN_LON) * METERS_PER_DEG_LON
    y = (lat - ORIGIN_LAT) * METERS_PER_DEG_LAT
    return x, y


def reset_scene() -> None:
    """Clear all objects, meshes, curves, materials, and orphan data for a clean build."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0


def get_or_create_collection(name: str, parent=None):
    if name in bpy.data.collections:
        return bpy.data.collections[name]
    col = bpy.data.collections.new(name)
    if parent is None:
        bpy.context.scene.collection.children.link(col)
    else:
        parent.children.link(col)
    return col


def link_to_collection(obj, collection) -> None:
    for col in list(obj.users_collection):
        col.objects.unlink(obj)
    collection.objects.link(obj)


def load_osm() -> tuple[dict[int, tuple[float, float]], dict[int, dict], dict[int, dict], dict]:
    """Load ub-osm-raw.json into (nodes_latlon, ways_by_id, relations_by_id, raw_json)."""
    raw = json.loads(OSM_RAW_PATH.read_text(encoding="utf-8"))
    nodes: dict[int, tuple[float, float]] = {}
    ways: dict[int, dict] = {}
    relations: dict[int, dict] = {}
    for el in raw.get("elements", []):
        et = el.get("type")
        if et == "node":
            nodes[el["id"]] = (el["lat"], el["lon"])
        elif et == "way":
            ways[el["id"]] = el
        elif et == "relation":
            relations[el["id"]] = el
    return nodes, ways, relations, raw


def load_landmarks() -> dict:
    return json.loads(LANDMARKS_PATH.read_text(encoding="utf-8"))


def get_hero_member_way_ids(relations: dict[int, dict]) -> set[int]:
    """Return all member way IDs referenced by HERO_OSM_RELATIONS."""
    ids: set[int] = set()
    for rid in HERO_OSM_RELATIONS:
        rel = relations.get(rid)
        if not rel:
            continue
        for m in rel.get("members", []):
            if m.get("type") == "way":
                ids.add(m["ref"])
    return ids


def way_points_2d(way: dict, nodes: dict[int, tuple[float, float]], close_strip: bool = True) -> list[tuple[float, float]]:
    pts = []
    for nid in way.get("nodes", []):
        if nid in nodes:
            lat, lon = nodes[nid]
            pts.append(latlon_to_blender(lat, lon))
    cleaned = clean_polyline(pts, closed=close_strip)
    return cleaned


def clean_polyline(pts: Iterable[tuple[float, float]], closed: bool = False, min_dist: float = 0.08) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for p in pts:
        if not out:
            out.append(p)
        else:
            dx = p[0] - out[-1][0]
            dy = p[1] - out[-1][1]
            if dx * dx + dy * dy >= min_dist * min_dist:
                out.append(p)
    if closed and len(out) >= 2:
        dx = out[0][0] - out[-1][0]
        dy = out[0][1] - out[-1][1]
        if dx * dx + dy * dy < min_dist * min_dist:
            out.pop()
    return out


def signed_area_2d(pts: list[tuple[float, float]]) -> float:
    n = len(pts)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return 0.5 * s


def ensure_ccw(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if signed_area_2d(pts) < 0:
        return list(reversed(pts))
    return list(pts)


def polygon_centroid(pts: list[tuple[float, float]]) -> tuple[float, float]:
    if not pts:
        return (0.0, 0.0)
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def relation_outer_polygons(rel: dict, ways: dict[int, dict], nodes: dict[int, tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """Extract outer polygon rings from an OSM multipolygon relation."""
    outer_chains: list[list[int]] = []
    for m in rel.get("members", []):
        if m.get("type") == "way" and m.get("role", "outer") in ("outer", ""):
            w = ways.get(m["ref"])
            if w and w.get("nodes"):
                outer_chains.append(list(w["nodes"]))

    rings: list[list[int]] = []
    while outer_chains:
        chain = outer_chains.pop(0)
        changed = True
        while changed and chain[0] != chain[-1]:
            changed = False
            for i, other in enumerate(outer_chains):
                if other[0] == chain[-1]:
                    chain.extend(other[1:])
                    outer_chains.pop(i)
                    changed = True
                    break
                elif other[-1] == chain[-1]:
                    chain.extend(reversed(other[:-1]))
                    outer_chains.pop(i)
                    changed = True
                    break
                elif other[-1] == chain[0]:
                    chain = other[:-1] + chain
                    outer_chains.pop(i)
                    changed = True
                    break
                elif other[0] == chain[0]:
                    chain = list(reversed(other[1:])) + chain
                    outer_chains.pop(i)
                    changed = True
                    break
        rings.append(chain)

    polys: list[list[tuple[float, float]]] = []
    for ring in rings:
        pts = [latlon_to_blender(*nodes[nid]) for nid in ring if nid in nodes]
        pts = clean_polyline(pts, closed=True)
        if len(pts) >= 3:
            polys.append(ensure_ccw(pts))
    return polys


def make_pbr_material(
    name: str,
    color_rgba: tuple[float, float, float, float],
    roughness: float = 0.72,
    metallic: float = 0.0,
    emission: tuple[float, float, float, float] | None = None,
    emission_strength: float = 0.0,
    specular_ior: float = 0.5,
):
    """Create or update a clean Principled BSDF material compatible with Blender 5.3."""
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name=name)
    if not mat.node_tree:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        nt.nodes.clear()
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    bsdf.inputs["Base Color"].default_value = color_rgba
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = specular_ior
    if emission is not None and emission_strength > 0.0:
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = emission
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def get_ub_palette() -> dict[str, object]:
    """Consistent Architectural Clean & Realistic UB PBR palette."""
    defs = {
        "ub_terracotta":     ((0.55, 0.19, 0.12, 1.0), 0.78, 0.0),
        "ub_terracotta_dark":((0.39, 0.12, 0.08, 1.0), 0.82, 0.0),
        "ub_white_plaster":  ((0.88, 0.87, 0.84, 1.0), 0.74, 0.0),
        "ub_cream_plaster":  ((0.85, 0.80, 0.71, 1.0), 0.76, 0.0),
        "ub_warm_grey":      ((0.58, 0.56, 0.53, 1.0), 0.72, 0.0),
        "ub_dark_grey":      ((0.24, 0.25, 0.27, 1.0), 0.65, 0.05),
        "ub_navy":           ((0.035, 0.10, 0.29, 1.0), 0.52, 0.15),
        "ub_blue_accent":    ((0.08, 0.26, 0.58, 1.0), 0.45, 0.18),
        "ub_gold":           ((0.82, 0.63, 0.16, 1.0), 0.30, 0.78),
        "ub_orange_accent":  ((0.86, 0.36, 0.08, 1.0), 0.46, 0.10),
        "ub_glass":          ((0.18, 0.36, 0.52, 1.0), 0.08, 0.35),
        "ub_dark_glass":     ((0.08, 0.14, 0.22, 1.0), 0.06, 0.45),
        "ub_roof_terracotta":((0.52, 0.21, 0.13, 1.0), 0.80, 0.0),
        "ub_roof_slate":     ((0.25, 0.28, 0.32, 1.0), 0.66, 0.12),
        "ub_roof_metal_blue":((0.14, 0.30, 0.50, 1.0), 0.40, 0.55),
        "ub_roof_metal_green":((0.12, 0.38, 0.26, 1.0), 0.42, 0.45),
        "ub_concrete":       ((0.68, 0.67, 0.64, 1.0), 0.85, 0.0),
        "ub_asphalt":        ((0.16, 0.165, 0.175, 1.0), 0.88, 0.0),
        "ub_asphalt_dark":   ((0.11, 0.115, 0.125, 1.0), 0.90, 0.0),
        "ub_road_line":      ((0.92, 0.92, 0.90, 1.0), 0.70, 0.0),
        "ub_paving":         ((0.72, 0.69, 0.64, 1.0), 0.86, 0.0),
        "ub_paving_accent":  ((0.58, 0.40, 0.30, 1.0), 0.84, 0.0),
        "ub_grass":          ((0.18, 0.38, 0.13, 1.0), 0.94, 0.0),
        "ub_grass_light":    ((0.25, 0.46, 0.16, 1.0), 0.94, 0.0),
        "ub_soil":           ((0.28, 0.21, 0.14, 1.0), 0.96, 0.0),
        "ub_water":          ((0.08, 0.28, 0.42, 1.0), 0.08, 0.10),
        "ub_dome_white":     ((0.93, 0.92, 0.89, 1.0), 0.38, 0.05),
        "ub_mosque_green":   ((0.10, 0.40, 0.28, 1.0), 0.36, 0.25),
        "pertamina_red":     ((0.74, 0.10, 0.12, 1.0), 0.42, 0.15),
        "pertamina_blue":    ((0.04, 0.24, 0.60, 1.0), 0.40, 0.18),
        "beam_purple":       ((0.30, 0.08, 0.88, 1.0), 0.34, 0.18),
        "beam_purple_light": ((0.46, 0.22, 0.96, 1.0), 0.38, 0.10),
        "beam_black":        ((0.045, 0.045, 0.052, 1.0), 0.50, 0.25),
        "foliage_dark":      ((0.08, 0.25, 0.07, 1.0), 0.88, 0.0),
        "foliage_light":     ((0.16, 0.38, 0.10, 1.0), 0.86, 0.0),
        "bark_brown":        ((0.24, 0.16, 0.10, 1.0), 0.94, 0.0),
        "chrome_metal":      ((0.80, 0.82, 0.85, 1.0), 0.18, 0.92),
        "rubber_tire":       ((0.03, 0.03, 0.035, 1.0), 0.88, 0.0),
        "headlight_glow":    ((1.0, 0.98, 0.90, 1.0), 0.15, 0.0),
        "taillight_glow":    ((0.90, 0.06, 0.06, 1.0), 0.20, 0.0),
        "skin_warm":         ((0.68, 0.48, 0.34, 1.0), 0.62, 0.0),
        "hair_dark":         ((0.04, 0.035, 0.03, 1.0), 0.68, 0.0),
        "cloth_white":       ((0.90, 0.90, 0.92, 1.0), 0.82, 0.0),
        "cloth_dark":        ((0.08, 0.09, 0.11, 1.0), 0.84, 0.0),
        "backpack_grey":     ((0.18, 0.20, 0.24, 1.0), 0.78, 0.0),
    }
    palette = {}
    for name, (col, rough, met) in defs.items():
        em = None
        es = 0.0
        if name == "headlight_glow":
            em, es = (1.0, 0.98, 0.88, 1.0), 2.5
        elif name == "taillight_glow":
            em, es = (0.95, 0.08, 0.08, 1.0), 1.8
        palette[name] = make_pbr_material(name, col, roughness=rough, metallic=met, emission=em, emission_strength=es)
    return palette


def extrude_polygon_footprint(
    name: str,
    pts_2d: list[tuple[float, float]],
    height: float,
    z_base: float = 0.0,
    material=None,
    collection=None,
    include_bottom: bool = False,
):
    """Create a clean extruded mesh from a 2D polygon footprint (CCW outward normals)."""
    pts = ensure_ccw(clean_polyline(pts_2d, closed=True))
    if len(pts) < 3:
        return None
    bm = bmesh.new()
    bot_verts = [bm.verts.new((x, y, z_base)) for (x, y) in pts]
    top_verts = [bm.verts.new((x, y, z_base + height)) for (x, y) in pts]
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((bot_verts[i], bot_verts[j], top_verts[j], top_verts[i]))
    bm.faces.new(top_verts)
    if include_bottom:
        bm.faces.new(list(reversed(bot_verts)))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    if material is not None:
        obj.data.materials.append(material)
    if collection is not None:
        collection.objects.link(obj)
    else:
        bpy.context.scene.collection.objects.link(obj)
    return obj


def make_flat_polygon(
    name: str,
    pts_2d: list[tuple[float, float]],
    z: float = 0.0,
    material=None,
    collection=None,
):
    """Create a flat upward-facing polygon mesh."""
    pts = ensure_ccw(clean_polyline(pts_2d, closed=True))
    if len(pts) < 3:
        return None
    bm = bmesh.new()
    verts = [bm.verts.new((x, y, z)) for (x, y) in pts]
    try:
        bm.faces.new(verts)
    except ValueError:
        bm.free()
        return None
    bmesh.ops.triangulate(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    if material is not None:
        obj.data.materials.append(material)
    if collection is not None:
        collection.objects.link(obj)
    else:
        bpy.context.scene.collection.objects.link(obj)
    return obj


def save_blend(filepath: Path | str) -> Path:
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    return path


def export_glb(filepath: Path | str, selected_only: bool = False, draco: bool = True, draco_level: int = 6) -> Path:
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(path),
        export_format="GLB",
        export_yup=True,
        export_apply=True,
        use_selection=selected_only,
        export_draco_mesh_compression_enable=draco,
        export_draco_mesh_compression_level=draco_level,
    )
    return path
