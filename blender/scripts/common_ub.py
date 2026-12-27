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
TEXTURES_DIR = PROJECT_ROOT / "blender" / "textures"
UB_LOGO_PATH = TEXTURES_DIR / "logo-ub.png"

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
    438095296,   # FEB Gedung Utama (V-shaped terracotta/charcoal tower)
}

HERO_OSM_RELATIONS: set[int] = {
    21205466,  # Gedung Rektorat
    16086993,  # Gedung Rektorat Lama
    17960607,  # Perpustakaan Brawijaya
    9617075,   # FILKOM Gedung Riset Bersama
}


def ensure_dirs() -> None:
    for d in (MODULES_DIR, EXPORTS_DIR, RENDERS_DIR, TEXTURES_DIR):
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
        # Reference-accurate UB Landmark & Faculty PBR materials
        "rektorat_white":       ((0.94, 0.93, 0.90, 1.0), 0.68, 0.0),
        "rektorat_roof_brown":  ((0.24, 0.14, 0.10, 1.0), 0.72, 0.0),
        "rektorat_glass_cobalt":((0.07, 0.18, 0.42, 1.0), 0.07, 0.38),
        "rektorat_spandrel":    ((0.68, 0.61, 0.50, 1.0), 0.65, 0.0),
        "rektorat_spire_maroon":((0.38, 0.10, 0.08, 1.0), 0.45, 0.45),
        "bundaran_bronze_dark": ((0.22, 0.16, 0.11, 1.0), 0.48, 0.45),
        "bundaran_sandstone":   ((0.76, 0.65, 0.48, 1.0), 0.74, 0.0),
        "bundaran_slate":       ((0.24, 0.27, 0.31, 1.0), 0.60, 0.15),
        "bundaran_cupola_bronze":((0.52, 0.26, 0.15, 1.0), 0.38, 0.62),
        "bundaran_granite_black":((0.08, 0.085, 0.095, 1.0), 0.42, 0.10),
        "bundaran_clock_face":  ((0.94, 0.93, 0.90, 1.0), 0.30, 0.0),
        "bundaran_blue_text":   ((0.03, 0.20, 0.56, 1.0), 0.34, 0.20),
        "bundaran_red_text":    ((0.68, 0.07, 0.09, 1.0), 0.36, 0.12),
        "water_jet_white":      ((0.86, 0.93, 0.98, 1.0), 0.12, 0.0),
        "filkom_cream":         ((0.88, 0.82, 0.71, 1.0), 0.72, 0.0),
        "filkom_ochre":         ((0.73, 0.53, 0.24, 1.0), 0.64, 0.08),
        "filkom_charcoal":      ((0.12, 0.135, 0.15, 1.0), 0.68, 0.05),
        "filkom_glass_dark":    ((0.07, 0.075, 0.07, 1.0), 0.06, 0.42),
        "filkom_sign_blue":     ((0.08, 0.34, 0.66, 1.0), 0.38, 0.10),
        "feb_terracotta":       ((0.58, 0.22, 0.13, 1.0), 0.68, 0.0),
        "feb_charcoal":         ((0.08, 0.10, 0.13, 1.0), 0.52, 0.18),
        "feb_trim_white":       ((0.92, 0.90, 0.88, 1.0), 0.65, 0.0),
        "fia_terracotta":       ((0.76, 0.34, 0.16, 1.0), 0.70, 0.0),
        "fisip_orange":         ((0.82, 0.32, 0.08, 1.0), 0.55, 0.05),
        "glass_realistic_dark": ((0.09, 0.12, 0.16, 1.0), 0.07, 0.40),
        "sign_gold_3d":         ((0.72, 0.50, 0.14, 1.0), 0.28, 0.75),
        "sign_white_3d":        ((0.95, 0.95, 0.94, 1.0), 0.35, 0.05),
        "curb_ub_blue":         ((0.06, 0.24, 0.58, 1.0), 0.72, 0.0),
        "curb_ub_yellow":       ((0.84, 0.64, 0.08, 1.0), 0.72, 0.0),
        # Polish Pass 2 — Ornaments, Landscaping & Malang Horizon PBR materials
        "shrub_green_rich":     ((0.09, 0.30, 0.08, 1.0), 0.86, 0.0),
        "shrub_yellow_gold":    ((0.76, 0.58, 0.08, 1.0), 0.82, 0.0),
        "flower_crimson":       ((0.74, 0.10, 0.16, 1.0), 0.78, 0.0),
        "flower_magenta":       ((0.72, 0.12, 0.44, 1.0), 0.78, 0.0),
        "timber_gazebo":        ((0.32, 0.18, 0.09, 1.0), 0.76, 0.0),
        "wrought_iron":         ((0.06, 0.065, 0.075, 1.0), 0.42, 0.78),
        "hvac_metal":           ((0.64, 0.66, 0.69, 1.0), 0.44, 0.55),
        "banner_ub_navy":       ((0.04, 0.14, 0.38, 1.0), 0.62, 0.0),
        "banner_ub_gold":       ((0.86, 0.66, 0.12, 1.0), 0.46, 0.25),
        "lamp_warm_glow":       ((1.0, 0.92, 0.72, 1.0), 0.15, 0.0),
        "malang_hill_haze":     ((0.26, 0.36, 0.32, 1.0), 0.95, 0.0),
    }
    palette = {}
    for name, (col, rough, met) in defs.items():
        em = None
        es = 0.0
        if name == "headlight_glow":
            em, es = (1.0, 0.98, 0.88, 1.0), 2.5
        elif name == "taillight_glow":
            em, es = (0.95, 0.08, 0.08, 1.0), 1.8
        elif name == "water_jet_white":
            em, es = (0.80, 0.90, 1.0, 1.0), 0.35
        elif name == "lamp_warm_glow":
            em, es = (1.0, 0.90, 0.65, 1.0), 3.0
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


def _font_curve_to_mesh(
    name: str,
    text: str,
    size: float = 1.0,
    depth: float = 0.08,
    align_x: str = "CENTER",
    align_y: str = "CENTER",
    resolution_u: int = 3,
):
    fc = bpy.data.curves.new(name=f"_tmp_{name}", type="FONT")
    fc.body = text
    fc.size = size
    fc.extrude = depth * 0.5
    fc.resolution_u = resolution_u
    fc.align_x = align_x
    fc.align_y = align_y
    tmp_obj = bpy.data.objects.new(f"_tmp_{name}", fc)
    bpy.context.scene.collection.objects.link(tmp_obj)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    eval_obj = tmp_obj.evaluated_get(depsgraph)
    mesh = bpy.data.meshes.new_from_object(eval_obj)
    mesh.name = name
    bpy.context.scene.collection.objects.unlink(tmp_obj)
    bpy.data.objects.remove(tmp_obj)
    bpy.data.curves.remove(fc)
    return mesh


def make_3d_text(
    name: str,
    text: str,
    size: float = 1.0,
    depth: float = 0.08,
    material=None,
    location: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rot_z: float = 0.0,
    rot_x: float = math.pi * 0.5,
    align_x: str = "CENTER",
    align_y: str = "CENTER",
    collection=None,
    resolution_u: int = 2,
):
    """Create crisp extruded 3D text mesh.

    Orientation convention: with default `rot_x = pi/2`:
      - `rot_z = 0.0`      -> upright text facing -Y (readable looking toward +Y)
      - `rot_z = pi/2`     -> upright text facing +X (readable looking toward -X)
      - `rot_z = pi`       -> upright text facing +Y (readable looking toward -Y)
      - `rot_z = -pi/2`    -> upright text facing -X (readable looking toward +X)
    """
    mesh = _font_curve_to_mesh(name, text, size=size, depth=depth, align_x=align_x, align_y=align_y, resolution_u=resolution_u)
    obj = bpy.data.objects.new(name, mesh)
    if material is not None:
        obj.data.materials.append(material)
    obj.location = location
    obj.rotation_euler = (rot_x, 0.0, rot_z)
    if collection is not None:
        collection.objects.link(obj)
    else:
        bpy.context.scene.collection.objects.link(obj)
    return obj


def make_curved_3d_text(
    name: str,
    text: str,
    radius: float,
    center_xy: tuple[float, float],
    z: float,
    center_angle_rad: float = -math.pi * 0.5,
    arc_span_rad: float = math.radians(100.0),
    size: float = 0.8,
    depth: float = 0.09,
    material=None,
    backing_material=None,
    collection=None,
    resolution_u: int = 2,
):
    """Create upright 3D text curved along a circular arc, facing radially OUTWARD.

    Reading order is left-to-right when standing OUTSIDE the circle looking toward `center_xy`.
    `center_angle_rad`: polar angle in Blender XY (0=+East, pi/2=+North, -pi/2=-North/South).
    Returns (text_obj, backing_obj_or_None).
    """
    from mathutils import Euler, Matrix

    cx, cy = center_xy
    n = len(text)
    if n == 0:
        return None, None

    # Measure relative glyph widths so spacing looks natural (not monospace!)
    char_widths = []
    for ch in text:
        if ch == " ":
            char_widths.append(size * 0.36)
        elif ch in "IJL1":
            char_widths.append(size * 0.38)
        elif ch in "MW":
            char_widths.append(size * 0.82)
        else:
            char_widths.append(size * 0.62)
    total_w = sum(char_widths)
    if total_w <= 1e-6:
        return None, None

    # Going left-to-right when looking inward at center means angle DECREASES from left to right!
    # Example: viewer at South (angle = -pi/2) looking North sees West (smaller angle = -pi/2 - span/2)?
    # Wait: CCW from -pi/2 goes toward 0 (+East = RIGHT). So LEFT is -pi/2 - span/2, RIGHT is -pi/2 + span/2!
    # Thus looking inward from South, angle INCREASES left-to-right!
    half_arc = arc_span_rad * 0.5
    bm_fg = bmesh.new()
    bm_bg = bmesh.new() if backing_material is not None else None

    cursor = 0.0
    for ch, cw in zip(text, char_widths):
        mid = cursor + cw * 0.5
        cursor += cw
        if ch == " ":
            continue
        t = (mid / total_w) - 0.5  # -0.5 (left) .. +0.5 (right)
        ang = center_angle_rad + t * arc_span_rad
        # Wait: verify left/right! At angle=-pi/2 (South), outward normal is (0, -1).
        # Tangent to viewer's RIGHT when looking North (+Y) is +X (d_angle > 0).
        # At angle=0 (East), outward normal is (+1, 0). Looking West (-X), viewer's RIGHT is +Y (d_angle > 0)!
        # So increasing angle is ALWAYS viewer's RIGHT from outside!
        # Outward facing rot_z: text default faces -Y (angle=-pi/2), so rot_z = ang + pi/2 faces outward!
        rot_z = ang + math.pi * 0.5
        px = cx + math.cos(ang) * radius
        py = cy + math.sin(ang) * radius
        xform = Matrix.Translation((px, py, z)) @ Euler((math.pi * 0.5, 0.0, rot_z), "XYZ").to_matrix().to_4x4()

        m_ch = _font_curve_to_mesh(f"{name}_{ch}", ch, size=size, depth=depth, resolution_u=resolution_u)
        m_ch.transform(xform)
        bm_fg.from_mesh(m_ch)
        bpy.data.meshes.remove(m_ch)

        if bm_bg is not None:
            # Slightly larger thin backing positioned 0.025m behind the front face (toward center)
            px_b = cx + math.cos(ang) * (radius - 0.03)
            py_b = cy + math.sin(ang) * (radius - 0.03)
            xform_b = Matrix.Translation((px_b, py_b, z)) @ Euler((math.pi * 0.5, 0.0, rot_z), "XYZ").to_matrix().to_4x4()
            m_bg = _font_curve_to_mesh(f"{name}_bg_{ch}", ch, size=size * 1.12, depth=depth * 0.65, resolution_u=1)
            m_bg.transform(xform_b)
            bm_bg.from_mesh(m_bg)
            bpy.data.meshes.remove(m_bg)

    mesh_fg = bpy.data.meshes.new(name)
    bm_fg.to_mesh(mesh_fg)
    bm_fg.free()
    obj_fg = bpy.data.objects.new(name, mesh_fg)
    if material is not None:
        obj_fg.data.materials.append(material)
    if collection is not None:
        collection.objects.link(obj_fg)
    else:
        bpy.context.scene.collection.objects.link(obj_fg)

    obj_bg = None
    if bm_bg is not None:
        mesh_bg = bpy.data.meshes.new(f"{name}_Backing")
        bm_bg.to_mesh(mesh_bg)
        bm_bg.free()
        obj_bg = bpy.data.objects.new(f"{name}_Backing", mesh_bg)
        obj_bg.data.materials.append(backing_material)
        if collection is not None:
            collection.objects.link(obj_bg)
        else:
            bpy.context.scene.collection.objects.link(obj_bg)

    return obj_fg, obj_bg


def get_ub_logo_material(name: str = "mat_ub_logo"):
    """Load and pack official UB logo PNG into an alpha-cutout/blend Principled BSDF material."""
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name=name)
    if not mat.node_tree:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.35
    bsdf.inputs["Metallic"].default_value = 0.15

    if UB_LOGO_PATH.exists():
        img_name = UB_LOGO_PATH.name
        img = bpy.data.images.get(img_name)
        if img is None:
            img = bpy.data.images.load(str(UB_LOGO_PATH))
        try:
            img.pack()
        except Exception:
            pass
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        tex.extension = "CLIP"
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
    else:
        bsdf.inputs["Base Color"].default_value = (0.04, 0.12, 0.35, 1.0)

    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    if hasattr(mat, "blend_method"):
        try:
            mat.blend_method = "CLIP"
        except Exception:
            pass
    return mat


def make_ub_logo_emblem(
    name: str,
    width: float = 1.6,
    height: float = 1.6,
    location: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rot_z: float = 0.0,
    rot_x: float = math.pi * 0.5,
    collection=None,
):
    """Create a UV-mapped upright quad displaying the packed official UB logo PNG.

    Orientation matches `make_3d_text`: with default `rot_x = pi/2`:
      - `rot_z = 0.0`   -> faces -Y
      - `rot_z = pi/2`  -> faces +X
      - `rot_z = pi`    -> faces +Y
      - `rot_z = -pi/2` -> faces -X
    """
    hw, hh = width * 0.5, height * 0.5
    bm = bmesh.new()
    v0 = bm.verts.new((-hw, -hh, 0.0))
    v1 = bm.verts.new((hw, -hh, 0.0))
    v2 = bm.verts.new((hw, hh, 0.0))
    v3 = bm.verts.new((-hw, hh, 0.0))
    f = bm.faces.new((v0, v1, v2, v3))
    uv_layer = bm.loops.layers.uv.new("UVMap")
    uvs = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
    for loop, uv in zip(f.loops, uvs):
        loop[uv_layer].uv = uv
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(get_ub_logo_material())
    obj.location = location
    obj.rotation_euler = (rot_x, 0.0, rot_z)
    if collection is not None:
        collection.objects.link(obj)
    else:
        bpy.context.scene.collection.objects.link(obj)
    return obj
