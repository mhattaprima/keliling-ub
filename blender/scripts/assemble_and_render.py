"""Master scene assembler and preview renderer for Keliling UB (Blender 5.3.1+).

Imports all verified module GLBs into a clean master scene (`keliling-ub.blend`),
scatters instanced campus trees, street lamps, benches, signposts, 6 BEAM UB Drop Zone
shelters, and parked Beam Rovers (collision-checked via 2D/BVH footprint clearance),
builds an isolated studio showcase lineup at (1200, 0, 0), sets up physical Nishita
daylight lighting, saves `c:/UB Maps/blender/keliling-ub.blend`, and renders all 5
preview PNGs to both `c:/UB Maps/blender/renders/` and the verifier artifact dir.
"""
from __future__ import annotations

import argparse
import math
import random
import shutil
import sys
import time
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector
from mathutils.bvhtree import BVHTree

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import common_ub as cu  # noqa: E402

PROJECT_ROOT = cu.PROJECT_ROOT
EXPORTS_DIR = cu.EXPORTS_DIR
RENDERS_DIR = cu.RENDERS_DIR
BLEND_OUT = PROJECT_ROOT / "blender" / "keliling-ub.blend"
DEFAULT_ARTIFACT_DIR = Path(
    r"C:\Users\Hatta\.gemini\antigravity\brain\efc5bfd1-4f7e-4e9e-a359-4550a329bfbf"
)

SHOWCASE_ORIGIN = Vector((1200.0, 0.0, 0.0))

RENDER_SPECS = [
    ("Cam_01_Overview", "01_overview_birdseye.png"),
    ("Cam_02_Gapura", "02_gapura_veteran.png"),
    ("Cam_03_Rektorat", "03_rektorat_lapangan.png"),
    ("Cam_04_MRP_Samkri_FILKOM", "04_masjid_samkri_filkom.png"),
    ("Cam_05_Showcase", "05_character_beam_vehicles.png"),
]


def import_glb_into_collection(glb_path: Path, col) -> list[bpy.types.Object]:
    """Import a GLB and move all newly created objects into `col`."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(glb_path))
    after = [o for o in bpy.data.objects if o not in before]
    for obj in after:
        cu.link_to_collection(obj, col)
    return after


def make_bvh_from_objects(objs: list[bpy.types.Object]) -> BVHTree | None:
    """Build a combined world-space BVHTree from mesh objects for fast ray/overlap checks."""
    bm = bmesh.new()
    deps = bpy.context.evaluated_depsgraph_get()
    added = 0
    for obj in objs:
        if obj.type != "MESH":
            continue
        ev = obj.evaluated_get(deps)
        me = ev.data
        if len(me.polygons) == 0:
            continue
        temp = bmesh.new()
        temp.from_mesh(me)
        temp.transform(obj.matrix_world)
        vmap = {}
        for v in temp.verts:
            vmap[v.index] = bm.verts.new(v.co)
        for f in temp.faces:
            try:
                bm.faces.new([vmap[v.index] for v in f.verts])
                added += 1
            except ValueError:
                pass
        temp.free()
    if added == 0:
        bm.free()
        return None
    tree = BVHTree.FromBMesh(bm)
    bm.free()
    return tree


def ray_hit_z(tree: BVHTree | None, x: float, y: float, z_top: float = 120.0) -> float | None:
    if tree is None:
        return None
    hit = tree.ray_cast(Vector((x, y, z_top)), Vector((0.0, 0.0, -1.0)), z_top + 20.0)
    if hit[0] is not None:
        return float(hit[0].z)
    return None


def is_area_clear(
    x: float,
    y: float,
    radius: float,
    bldg_tree: BVHTree | None,
    road_tree: BVHTree | None = None,
    check_road: bool = True,
) -> bool:
    """Check a center + 8-point ring so objects do not clip buildings or block roads."""
    offsets = [(0.0, 0.0)]
    if radius > 0.1:
        for i in range(8):
            ang = i * (math.pi / 4.0)
            offsets.append((math.cos(ang) * radius, math.sin(ang) * radius))
    for dx, dy in offsets:
        px, py = x + dx, y + dy
        if bldg_tree is not None and ray_hit_z(bldg_tree, px, py, 80.0) is not None:
            return False
        if check_road and road_tree is not None and ray_hit_z(road_tree, px, py, 20.0) is not None:
            return False
    return True


def find_clear_spot(
    preferred_xy: tuple[float, float],
    radius: float,
    bldg_tree: BVHTree | None,
    road_tree: BVHTree | None,
    search_rings: tuple[float, ...] = (0.0, 3.0, 6.0, 9.0, 12.0, 16.0, 20.0, 25.0, 30.0),
) -> tuple[float, float]:
    bx, by = preferred_xy
    for r in search_rings:
        steps = 1 if r == 0 else max(12, int(r * 1.5))
        for i in range(steps):
            ang = (2.0 * math.pi * i) / steps
            px = bx + math.cos(ang) * r
            py = by + math.sin(ang) * r
            if is_area_clear(px, py, radius, bldg_tree, road_tree, check_road=True):
                return px, py
    return bx, by


def spawn_instance(
    name: str,
    mesh_data,
    location: tuple[float, float, float],
    rot_z: float,
    scale: float,
    col,
) -> bpy.types.Object:
    obj = bpy.data.objects.new(name, mesh_data)
    obj.location = location
    obj.rotation_euler = (0.0, 0.0, rot_z)
    obj.scale = (scale, scale, scale)
    col.objects.link(obj)
    return obj


def duplicate_hierarchy(root_obj: bpy.types.Object, col, prefix: str, new_loc: Vector, rot_z: float = 0.0):
    """Deep-copy an object hierarchy (preserving parent-child local transforms) into `col`."""
    mapping: dict[bpy.types.Object, bpy.types.Object] = {}

    def _clone(src: bpy.types.Object):
        dst = src.copy()
        dst.name = f"{prefix}_{src.name}"
        if dst.data is not None:
            dst.data = src.data  # share mesh datablock
        col.objects.link(dst)
        mapping[src] = dst
        for ch in src.children:
            _clone(ch)

    _clone(root_obj)
    for src, dst in mapping.items():
        if src.parent in mapping:
            dst.parent = mapping[src.parent]
            dst.matrix_parent_inverse = src.matrix_parent_inverse.copy()
    new_root = mapping[root_obj]
    new_root.rotation_mode = "XYZ"
    new_root.location = new_loc
    new_root.rotation_euler = (0.0, 0.0, rot_z)
    return new_root, mapping


def point_to_segment_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    c1 = vx * wx + vy * wy
    if c1 <= 0.0:
        return math.hypot(px - ax, py - ay)
    c2 = vx * vx + vy * vy
    if c2 <= c1:
        return math.hypot(px - bx, py - by)
    t = c1 / c2
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


def extract_prop_roots_and_meshes(props_objs: list[bpy.types.Object]) -> tuple[dict[str, bpy.types.Object], dict[str, bpy.types.Mesh]]:
    """Extract prototype root objects and single-mesh datablocks from ub-props.glb."""
    wanted = {
        "angsana": "Prop_Tree_Angsana",
        "flamboyan": "Prop_Tree_Flamboyan",
        "palm": "Prop_Tree_Palm",
        "lamp": "Prop_StreetLamp",
        "double_lamp": "Prop_DoubleLamp_Banner",
        "bench": "Prop_Bench",
        "shelter": "Prop_Beam_Shelter",
        "signpost": "Prop_UB_Signpost",
        "gazebo": "Prop_Gazebo_UB",
        "pergola": "Prop_Pergola_Selasar",
        "planter": "Prop_Planter_Shrubs",
        "fence": "Prop_Fence_UB_Segment",
        "halte": "Prop_Halte_UB",
        "bollard": "Prop_Bollard_Set",
        "trashbin": "Prop_TrashBin_Pair",
    }
    roots: dict[str, bpy.types.Object] = {}
    meshes: dict[str, bpy.types.Mesh] = {}
    for key, root_name in wanted.items():
        root = next((o for o in props_objs if o.name.startswith(root_name)), None)
        if root is None:
            continue
        roots[key] = root
        if root.type == "MESH":
            meshes[key] = root.data
        else:
            # Prefer full body mesh if multiple children exist (for callers using mesh directly)
            mesh_children = [c for c in root.children if c.type == "MESH"]
            if mesh_children:
                main_child = max(mesh_children, key=lambda c: len(c.data.polygons))
                meshes[key] = main_child.data
    return roots, meshes


def scatter_campus_props(
    col_props,
    prop_roots: dict[str, bpy.types.Object],
    prop_meshes: dict[str, bpy.types.Mesh],
    beam_rover_root: bpy.types.Object | None,
    bldg_tree: BVHTree | None,
    road_tree: BVHTree | None,
    walkway_tree: BVHTree | None,
    green_tree: BVHTree | None,
) -> dict[str, int]:
    """Scatter instanced trees, street lamps, benches, signposts, 6 Beam shelters & parked rovers."""
    rng = random.Random(202612)
    counts = {
        "shelter": 0, "beam_parked": 0, "signpost": 0, "angsana": 0, "flamboyan": 0,
        "palm": 0, "lamp": 0, "double_lamp": 0, "bench": 0, "gazebo": 0,
        "pergola": 0, "planter": 0, "fence": 0, "halte": 0, "bollard": 0, "trashbin": 0,
    }

    placed_xy: list[tuple[float, float, float]] = []  # (x, y, keepout_radius)

    def too_close(x: float, y: float, min_gap: float) -> bool:
        for px, py, pr in placed_xy:
            if math.hypot(x - px, y - py) < (pr + min_gap):
                return True
        return False

    # Bundaran Tugu center & Lapangan Rektorat sightline keepout
    tugu_xy = (71.3, -11.7)
    def in_sightline_keepout(x: float, y: float) -> bool:
        # Keep Bundaran roundabout + central Lapangan Rektorat lawn open for clean Rektorat sightline
        if math.hypot(x - tugu_xy[0], y - tugu_xy[1]) < 28.0:
            return True
        if -42.0 < x < 46.0 and -26.0 < y < 28.0:
            return True
        # Keep Gapura Veteran immediate drive-through corridor clear
        if -64.0 < x < -38.0 and -395.0 < y < -348.0:
            return True
        # Keep Lapangan Rektorat central E-W ceremonial promenade clear
        if -58.0 < x < 54.0 and -8.0 < y < 6.0:
            return True
        return False

    def ground_z(x: float, y: float) -> float:
        for tree in (walkway_tree, green_tree):
            z = ray_hit_z(tree, x, y, 20.0)
            if z is not None:
                return z
        return 0.04

    # 1. Six BEAM UB Drop Zone Shelters (near iconic campus landmarks, clear of roads/buildings)
    shelter_targets = [
        ("Gapura_Veteran", (-30.0, -350.0), math.radians(-90.0)),
        ("Bundaran_UB", (54.0, -45.0), math.radians(15.0)),
        ("Rektorat_Perpus", (-26.0, -42.0), math.radians(90.0)),
        ("FILKOM", (58.0, -142.0), math.radians(-90.0)),
        ("Masjid_Raden_Patah", (164.0, 50.0), math.radians(0.0)),
        ("Fakultas_Teknik", (22.0, 356.0), math.radians(180.0)),
    ]
    if "shelter" in prop_meshes:
        for label, pref_xy, yaw in shelter_targets:
            sx, sy = find_clear_spot(pref_xy, radius=2.6, bldg_tree=bldg_tree, road_tree=road_tree)
            sz = ground_z(sx, sy)
            spawn_instance(f"BeamShelter_{label}", prop_meshes["shelter"], (sx, sy, sz), yaw, 1.0, col_props)
            placed_xy.append((sx, sy, 4.2))
            counts["shelter"] += 1

            # Park 2 Beam Rovers neatly inside Gapura & Bundaran shelters, 1 at FILKOM
            if beam_rover_root is not None and label in ("Gapura_Veteran", "Bundaran_UB", "FILKOM"):
                offsets = [(-0.95, -0.15), (0.95, -0.15)] if label != "FILKOM" else [(0.0, -0.15)]
                ca, sa = math.cos(yaw), math.sin(yaw)
                for idx, (lx, ly) in enumerate(offsets):
                    wx = sx + lx * ca - ly * sa
                    wy = sy + lx * sa + ly * ca
                    duplicate_hierarchy(
                        beam_rover_root,
                        col_props,
                        f"ParkedBeam_{label}_{idx+1}",
                        Vector((wx, wy, sz + 0.025)),
                        rot_z=yaw,
                    )
                    counts["beam_parked"] += 1

    # 2. Campus Signposts near Gapura, Bundaran, Lapangan Rektorat, MRP
    signpost_targets = [
        ("Gapura", (-37.0, -360.0), math.radians(0.0)),
        ("Bundaran", (46.0, -14.0), math.radians(-20.0)),
        ("Rektorat", (-44.0, -3.0), math.radians(-90.0)),
        ("MRP", (152.0, 56.0), math.radians(180.0)),
    ]
    if "signpost" in prop_roots:
        for label, pref_xy, yaw in signpost_targets:
            sx, sy = find_clear_spot(pref_xy, radius=1.2, bldg_tree=bldg_tree, road_tree=road_tree)
            sz = ground_z(sx, sy)
            duplicate_hierarchy(prop_roots["signpost"], col_props, f"UBSignpost_{label}", Vector((sx, sy, sz)), rot_z=yaw)
            placed_xy.append((sx, sy, 2.0))
            counts["signpost"] += 1

    # 3. Street Lamps along major OSM campus roads (primary, secondary, key service loop)
    nodes, ways, _, _ = cu.load_osm()
    lamp_candidates = []
    for wid, way in ways.items():
        hw = way.get("tags", {}).get("highway")
        if hw not in ("primary", "secondary", "service"):
            continue
        pts = cu.way_points_2d(way, nodes, close_strip=False)
        if len(pts) < 2:
            continue
        half_w = 7.4 if hw == "primary" else (5.6 if hw == "secondary" else 4.2)
        step = 34.0 if hw in ("primary", "secondary") else 46.0
        acc = step * 0.5
        for i in range(len(pts) - 1):
            ax, ay = pts[i]
            bx, by = pts[i + 1]
            seg_len = math.hypot(bx - ax, by - ay)
            if seg_len < 1.0:
                continue
            tx, ty = (bx - ax) / seg_len, (by - ay) / seg_len
            nx, ny = -ty, tx
            d = acc
            while d < seg_len:
                px = ax + tx * d
                py = ay + ty * d
                if -440.0 < px < 420.0 and -410.0 < py < 440.0:
                    side = 1.0 if ((int(wid) + i + int(d)) % 2 == 0) else -1.0
                    lx = px + nx * side * half_w
                    ly = py + ny * side * half_w
                    # Face luminaire inward toward the road (+Y local points along arm)
                    arm_ang = math.atan2(-ny * side, -nx * side) - math.pi * 0.5
                    lamp_candidates.append((lx, ly, arm_ang))
                d += step
            acc = max(0.0, d - seg_len)

    if "lamp" in prop_meshes:
        for lx, ly, ang in lamp_candidates:
            if counts["lamp"] >= 95:
                break
            if too_close(lx, ly, 16.0):
                continue
            if not is_area_clear(lx, ly, 0.9, bldg_tree, road_tree, check_road=True):
                continue
            lz = ground_z(lx, ly)
            spawn_instance(f"StreetLamp_{counts['lamp']:03d}", prop_meshes["lamp"], (lx, ly, lz), ang, 1.0, col_props)
            placed_xy.append((lx, ly, 2.0))
            counts["lamp"] += 1

    # 4. Benches around Lapangan Rektorat perimeter & Bundaran / MRP walkways
    bench_spots = [
        # South edge of Lapangan Rektorat facing north
        (-28.0, -31.0, 0.0), (-12.0, -31.0, 0.0), (4.0, -31.0, 0.0), (20.0, -31.0, 0.0), (36.0, -31.0, 0.0),
        # North edge of Lapangan Rektorat facing south
        (-22.0, 31.0, math.pi), (-6.0, 31.0, math.pi), (10.0, 31.0, math.pi), (26.0, 31.0, math.pi),
        # Near MRP plaza edge
        (170.0, 56.0, 0.0), (186.0, 56.0, 0.0), (202.0, 56.0, 0.0),
        # Near FILKOM plaza edge
        (52.0, -155.0, math.radians(-90.0)), (52.0, -170.0, math.radians(-90.0)),
    ]
    if "bench" in prop_meshes:
        for bx, by, yaw in bench_spots:
            sx, sy = find_clear_spot((bx, by), radius=1.2, bldg_tree=bldg_tree, road_tree=road_tree, search_rings=(0.0, 2.0, 4.0, 6.0))
            if too_close(sx, sy, 2.8):
                continue
            sz = ground_z(sx, sy)
            spawn_instance(f"Bench_{counts['bench']:02d}", prop_meshes["bench"], (sx, sy, sz), yaw, 1.0, col_props)
            placed_xy.append((sx, sy, 2.0))
            counts["bench"] += 1

    # 5. Trees — Palms framing formal boulevards (Gapura avenue, Rektorat east plaza, MRP approach)
    palm_spots = [
        # Avenue framing Gapura Utama Veteran northward
        (-61.0, -342.0), (-41.0, -342.0), (-61.0, -322.0), (-41.0, -322.0),
        (-61.0, -302.0), (-41.0, -302.0), (-61.0, -282.0), (-41.0, -282.0),
        # Flanking Lapangan Rektorat east/west borders (keeping center sightline wide open!)
        (-42.0, 20.0), (-42.0, -18.0), (48.0, 22.0), (48.0, -32.0),
        # Flanking Bundaran UB outer corners
        (94.0, 8.0), (96.0, -32.0), (48.0, 12.0),
        # Framing Masjid Raden Patah courtyard
        (146.0, 66.0), (146.0, 86.0), (146.0, 106.0),
        (170.0, 47.0), (195.0, 47.0),
        # Flanking Widyaloka south edge
        (-44.0, 56.0), (2.0, 56.0),
        # Flanking Jl. Veteran front edge
        (-120.0, -365.0), (-90.0, -365.0), (0.0, -352.0), (35.0, -340.0),
        (110.0, -315.0), (145.0, -305.0), (215.0, -288.0),
    ]
    if "palm" in prop_meshes:
        for px, py in palm_spots:
            if not is_area_clear(px, py, 2.2, bldg_tree, road_tree, check_road=True):
                continue
            if too_close(px, py, 5.0):
                continue
            sc = rng.uniform(0.88, 1.18)
            yaw = rng.uniform(0.0, math.tau)
            pz = ground_z(px, py)
            spawn_instance(f"Palm_{counts['palm']:03d}", prop_meshes["palm"], (px, py, pz), yaw, sc, col_props)
            placed_xy.append((px, py, 3.6))
            counts["palm"] += 1

    # 6. Angsana Shade Trees across campus green areas & boulevards (avoiding buildings, roads, central lawn)
    if "angsana" in prop_meshes:
        # First pass: prioritized campus green areas & boulevard edges
        attempts = 0
        while counts["angsana"] < 280 and attempts < 3600:
            attempts += 1
            if attempts < 1400:
                tx = rng.uniform(-380.0, 360.0)
                ty = rng.uniform(-390.0, 440.0)
                if ray_hit_z(green_tree, tx, ty, 20.0) is None:
                    continue
            else:
                tx = rng.uniform(-460.0, 440.0)
                ty = rng.uniform(-420.0, 460.0)
            if in_sightline_keepout(tx, ty):
                continue
            if too_close(tx, ty, 7.6):
                continue
            if not is_area_clear(tx, ty, 3.0, bldg_tree, road_tree, check_road=True):
                continue
            sc = rng.uniform(0.76, 1.28)
            yaw = rng.uniform(0.0, math.tau)
            tz = ground_z(tx, ty)
            spawn_instance(f"Angsana_{counts['angsana']:03d}", prop_meshes["angsana"], (tx, ty, tz), yaw, sc, col_props)
            placed_xy.append((tx, ty, 5.0))
            counts["angsana"] += 1

        # Add a few curated background palms near northern FT/FIA & southern Jl. Veteran
        extra_palm_attempts = 0
        while counts["palm"] < 68 and extra_palm_attempts < 1000:
            extra_palm_attempts += 1
            tx = rng.uniform(-320.0, 320.0)
            ty = rng.uniform(-360.0, 380.0)
            if in_sightline_keepout(tx, ty):
                continue
            if too_close(tx, ty, 7.5):
                continue
            if not is_area_clear(tx, ty, 2.4, bldg_tree, road_tree, check_road=True):
                continue
            sc = rng.uniform(0.85, 1.15)
            yaw = rng.uniform(0.0, math.tau)
            tz = ground_z(tx, ty)
            spawn_instance(f"Palm_{counts['palm']:03d}", prop_meshes["palm"], (tx, ty, tz), yaw, sc, col_props)
            placed_xy.append((tx, ty, 3.8))
            counts["palm"] += 1

    # 7. Pass 2 Streetscape Ornaments: Flamboyan, DoubleLamp_Banner, Gazebo, Pergola, Planter, Fence, Halte, Bollards, TrashBins
    def spawn_prop(key: str, name: str, pref_xy: tuple[float, float], yaw: float, radius: float = 1.6, scale: float = 1.0, check_road: bool = True, exact: bool = False):
        if key not in prop_roots:
            return False
        sx, sy = pref_xy if exact else find_clear_spot(pref_xy, radius=radius, bldg_tree=bldg_tree, road_tree=road_tree)
        if not exact and check_road and not is_area_clear(sx, sy, radius, bldg_tree, road_tree, check_road=True):
            return False
        sz = ground_z(sx, sy)
        root = prop_roots[key]
        if len(root.children) > 1:
            duplicate_hierarchy(root, col_props, name, Vector((sx, sy, sz)), rot_z=yaw)
        else:
            spawn_instance(name, prop_meshes[key], (sx, sy, sz), yaw, scale, col_props)
        placed_xy.append((sx, sy, max(1.0, radius)))
        counts[key] += 1
        return True

    # Iconic Flamboyan red-orange flowering accent trees (campus lawns & plazas)
    flamboyan_spots = [
        (-52.0, 42.0), (52.0, 42.0), (138.0, 46.0), (208.0, 44.0),
        (110.0, -82.0), (35.0, -135.0), (-82.0, -90.0), (-155.0, 62.0),
        (-130.0, -180.0), (165.0, -175.0), (225.0, -155.0), (-18.0, 155.0),
        (82.0, 165.0), (-180.0, 210.0), (140.0, 290.0), (-75.0, -320.0),
        (45.0, -320.0), (255.0, -15.0), (15.0, 285.0), (-210.0, -25.0),
    ]
    for i, xy in enumerate(flamboyan_spots):
        spawn_prop("flamboyan", f"Flamboyan_{i:02d}", xy, rng.uniform(0.0, math.tau), radius=3.0, scale=rng.uniform(0.88, 1.15))

    # Double-arm boulevard lamps with UB navy/gold banners lining Gapura–Bundaran & Rektorat approaches
    double_lamp_spots = [
        (-60.5, -352.0, 0.0), (-41.5, -352.0, 0.0),
        (-60.5, -315.0, 0.0), (-41.5, -315.0, 0.0),
        (-60.5, -278.0, 0.0), (-41.5, -278.0, 0.0),
        (41.5, -52.0, 0.0), (41.5, -26.0, 0.0), (41.5, 18.0, 0.0), (41.5, 42.0, 0.0),
        (-36.0, -18.0, math.pi * 0.5), (-36.0, 16.0, math.pi * 0.5),
        (-12.0, -26.0, 0.0), (16.0, -26.0, 0.0), (-12.0, 24.0, 0.0), (16.0, 24.0, 0.0),
        (104.0, -12.0, math.pi * 0.5), (138.0, 48.0, 0.0),
    ]
    for i, (lx, ly, yaw) in enumerate(double_lamp_spots):
        spawn_prop("double_lamp", f"DoubleLamp_{i:02d}", (lx, ly), yaw, radius=1.2, check_road=True)

    # Campus Javanese Gazebos in quiet green corners (clear of Lapangan center sightline!)
    gazebo_spots = [
        (-28.0, -48.0, 0.0), (156.0, 62.0, math.pi * 0.25),
        (44.0, -148.0, 0.0), (-165.0, -70.0, 0.0),
        (65.0, 195.0, math.pi * 0.1), (-115.0, 165.0, 0.0),
    ]
    for i, (gx, gy, yaw) in enumerate(gazebo_spots):
        spawn_prop("gazebo", f"Gazebo_{i:02d}", (gx, gy), yaw, radius=2.4)

    # Covered Pergola Selasar walkways beside Lapangan/Perpus & MRP
    pergola_spots = [
        (-34.0, -48.0, math.pi * 0.5), (168.0, 40.0, 0.0),
        (46.0, -120.0, math.pi * 0.5), (-12.0, -44.0, 0.0),
    ]
    for i, (px, py, yaw) in enumerate(pergola_spots):
        spawn_prop("pergola", f"Pergola_{i:02d}", (px, py), yaw, radius=2.2)

    # Lush terracotta planter shrubs along Lapangan Rektorat promenade edges & Gapura wings
    planter_spots = [
        (-42.0, -9.5, 0.0), (-42.0, 7.5, 0.0),
        (-24.0, -9.5, 0.0), (-24.0, 7.5, 0.0),
        (-4.0, -9.5, 0.0), (-4.0, 7.5, 0.0),
        (16.0, -9.5, 0.0), (16.0, 7.5, 0.0),
        (36.0, -9.5, 0.0), (36.0, 7.5, 0.0),
        (-69.0, -372.0, 0.0), (-33.0, -372.0, 0.0),
        (160.0, 52.0, 0.0), (182.0, 52.0, 0.0),
    ]
    for i, (px, py, yaw) in enumerate(planter_spots):
        spawn_prop("planter", f"Planter_{i:02d}", (px, py), yaw, radius=1.2, exact=True)

    # Modular Pagar Kampus UB flanking Gapura Utama Veteran (strictly outside gate piers!)
    fence_y = -370.4
    for i, fx in enumerate((-70.5, -75.2, -79.9, -84.6, -89.3, -94.0, -98.7)):
        if is_area_clear(fx, fence_y, 0.8, bldg_tree, road_tree, check_road=False):
            spawn_prop("fence", f"Fence_Vet_W_{i:02d}", (fx, fence_y), 0.0, radius=0.8, exact=True)
    for i, fx in enumerate((-32.2, -27.5, -22.8, -18.1, -13.4, -8.7, -4.0)):
        if is_area_clear(fx, fence_y, 0.8, bldg_tree, road_tree, check_road=False):
            spawn_prop("fence", f"Fence_Vet_E_{i:02d}", (fx, fence_y), 0.0, radius=0.8, exact=True)

    # Modern UB Shuttle Bus Shelters (Halte UB)
    halte_spots = [
        (-86.0, -356.0, 0.0),
        (114.0, -44.0, math.pi * 0.5),
        (46.0, 125.0, math.pi * 0.5),
        (-28.0, 290.0, 0.0),
    ]
    for i, (hx, hy, yaw) in enumerate(halte_spots):
        spawn_prop("halte", f"Halte_UB_{i:02d}", (hx, hy), yaw, radius=2.4)

    # Safety Bollard Sets near Gapura & Bundaran / Lapangan crossings
    bollard_spots = [
        (-61.5, -363.5, 0.0), (-40.5, -363.5, 0.0),
        (42.0, -1.0, math.pi * 0.5), (-38.0, -1.0, math.pi * 0.5),
    ]
    for i, (bx, by, yaw) in enumerate(bollard_spots):
        spawn_prop("bollard", f"Bollards_{i:02d}", (bx, by), yaw, radius=0.6, exact=True)

    # Dual Organic/Inorganic Trash Bins beside benches, shelters & Halte
    trash_spots = [
        (-25.0, -31.5, 0.0), (14.0, -31.5, 0.0), (36.0, 31.5, math.pi),
        (51.0, -44.5, 0.0), (166.0, 56.0, 0.0), (-34.5, -350.0, math.pi * 0.5),
        (54.0, -142.0, 0.0),
    ]
    for i, (tx, ty, yaw) in enumerate(trash_spots):
        spawn_prop("trashbin", f"TrashBin_{i:02d}", (tx, ty), yaw, radius=0.8, exact=False)

    return counts


def build_horizon_skirt(col_terrain):
    """Add a large subtle outer ground plane below the campus slab so distant views show no void cliff."""
    mat = cu.make_pbr_material("Horizon_Malang_Base", (0.36, 0.39, 0.34, 1.0), roughness=0.95)
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=3200.0)
    me = bpy.data.meshes.new("Terrain_Horizon_Skirt")
    bm.to_mesh(me)
    bm.free()
    skirt = bpy.data.objects.new("Terrain_Horizon_Skirt", me)
    skirt.location = (38.0, -40.0, -0.09)
    skirt.data.materials.append(mat)
    col_terrain.objects.link(skirt)


def build_showcase_studio(
    col_studio,
    student_root: bpy.types.Object | None,
    beam_root: bpy.types.Object | None,
    bike_root: bpy.types.Object | None,
    motor_root: bpy.types.Object | None,
    prop_roots: dict[str, bpy.types.Object],
    prop_meshes: dict[str, bpy.types.Mesh],
):
    """Build a crisp bright outdoor plaza showcase pad at SHOWCASE_ORIGIN for Shot 05."""
    ox, oy, oz = SHOWCASE_ORIGIN.x, SHOWCASE_ORIGIN.y, SHOWCASE_ORIGIN.z

    # Clean architectural light warm stone floor + subtle dark border + neutral studio cyclorama
    pad_mat = cu.make_pbr_material("Studio_Paving_Clean", (0.64, 0.62, 0.58, 1.0), roughness=0.82)
    edge_mat = cu.make_pbr_material("Studio_Border_Slate", (0.24, 0.26, 0.30, 1.0), roughness=0.76, metallic=0.04)
    backdrop_mat = cu.make_pbr_material("Studio_Cyclorama", (0.82, 0.84, 0.86, 1.0), roughness=0.90)

    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=28.0)
    me = bpy.data.meshes.new("Showcase_Floor")
    bm.to_mesh(me)
    bm.free()
    floor = bpy.data.objects.new("Showcase_Floor", me)
    floor.location = (ox, oy, oz - 0.025)
    floor.data.materials.append(pad_mat)
    col_studio.objects.link(floor)

    # Subtle dark slate runner strip resting cleanly above floor (top at exact z=0.000, zero coplanar overlap!)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(ox + 0.55, oy + 0.2, oz - 0.012))
    strip = bpy.context.active_object
    strip.name = "Showcase_Runner"
    strip.scale = (14.4, 3.6, 0.024)
    strip.data.materials.append(edge_mat)
    cu.link_to_collection(strip, col_studio)

    # Wide light studio backdrop wall behind the lineup (+Y)
    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(ox + 0.5, oy + 9.5, oz + 5.8), rotation=(math.pi * 0.5, 0.0, 0.0))
    wall = bpy.context.active_object
    wall.name = "Showcase_Backdrop"
    wall.scale = (54.0, 12.0, 1.0)
    wall.data.materials.append(backdrop_mat)
    cu.link_to_collection(wall, col_studio)

    # Lineup in heroic 3/4 FRONT view (assets face +Y in local space -> ~180° faces -Y toward camera!)
    if student_root is not None:
        _, smap = duplicate_hierarchy(
            student_root, col_studio, "Show_Student", Vector((ox - 3.65, oy - 0.15, oz + 0.001)), rot_z=math.radians(164.0)
        )
        # Hide helmets on standing student so face, hair, and jas almamater UB crest read crisply
        for src, dst in smap.items():
            if "Helmet_BeamPurple" in src.name or "Helmet_Black" in src.name:
                dst.hide_render = True
                dst.hide_viewport = True

    if beam_root is not None:
        duplicate_hierarchy(
            beam_root, col_studio, "Show_BeamRover", Vector((ox - 1.75, oy - 0.05, oz + 0.001)), rot_z=math.radians(136.0)
        )

    if bike_root is not None:
        duplicate_hierarchy(
            bike_root, col_studio, "Show_Bicycle", Vector((ox + 0.15, oy - 0.05, oz + 0.001)), rot_z=math.radians(134.0)
        )

    if motor_root is not None:
        duplicate_hierarchy(
            motor_root, col_studio, "Show_Motorcycle", Vector((ox + 2.05, oy - 0.05, oz + 0.001)), rot_z=math.radians(138.0)
        )

    if "shelter" in prop_meshes:
        spawn_instance(
            "Show_BeamShelter",
            prop_meshes["shelter"],
            (ox + 4.75, oy + 0.55, oz + 0.002),
            math.radians(190.0),
            1.0,
            col_studio,
        )
        if beam_root is not None:
            duplicate_hierarchy(
                beam_root,
                col_studio,
                "Show_BeamRover_Docked",
                Vector((ox + 4.65, oy + 0.45, oz + 0.036)),
                rot_z=math.radians(190.0),
            )

    if "signpost" in prop_roots:
        duplicate_hierarchy(
            prop_roots["signpost"],
            col_studio,
            "Show_UBSignpost",
            Vector((ox - 5.15, oy + 1.05, oz + 0.001)),
            rot_z=math.radians(170.0),
        )


def aim_camera(cam_obj: bpy.types.Object, location: tuple[float, float, float], target: tuple[float, float, float], lens: float = 35.0):
    cam_obj.location = Vector(location)
    direction = Vector(target) - cam_obj.location
    rot_quat = direction.to_track_quat("-Z", "Y")
    cam_obj.rotation_euler = rot_quat.to_euler()
    cam_obj.data.lens = lens
    cam_obj.data.clip_start = 0.2
    cam_obj.data.clip_end = 7000.0


def setup_lighting_and_cameras(col_lc) -> dict[str, bpy.types.Object]:
    scene = bpy.context.scene

    # World: Crisp clear Malang morning/midday sky (Nishita physical sky)
    world = bpy.data.worlds.get("UB_Daylight_World")
    if world is None:
        world = bpy.data.worlds.new("UB_Daylight_World")
    scene.world = world
    if not world.node_tree:
        world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    bg = nt.nodes.new("ShaderNodeBackground")
    sky = nt.nodes.new("ShaderNodeTexSky")
    out = nt.nodes.new("ShaderNodeOutputWorld")
    sky.sky_type = "MULTIPLE_SCATTERING"
    sky.sun_disc = False
    sky.sun_elevation = math.radians(32.0)
    sky.sun_rotation = math.radians(132.0)
    if hasattr(sky, "air_density"):
        sky.air_density = 1.25
    if hasattr(sky, "aerosol_density"):
        sky.aerosol_density = 1.1
    if hasattr(sky, "ozone_density"):
        sky.ozone_density = 1.4
    bg.inputs["Strength"].default_value = 0.17
    nt.links.new(sky.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    # Dedicated clean directional Sun Lamp (crisp warm Malang morning/late-afternoon sunlight)
    sun_data = bpy.data.lights.new("UB_Sun", type="SUN")
    sun_data.energy = 4.6
    sun_data.color = (1.0, 0.94, 0.82)
    sun_data.angle = math.radians(1.0)
    sun = bpy.data.objects.new("UB_Sun", sun_data)
    sun.rotation_euler = (math.radians(56.0), math.radians(10.0), math.radians(-132.0))
    col_lc.objects.link(sun)

    # Extra soft warm key + subtle rim light solely near the Showcase studio lineup for Shot 05 crispness
    area_data = bpy.data.lights.new("Showcase_Fill", type="AREA")
    area_data.energy = 950.0
    area_data.size = 14.0
    area_data.color = (1.0, 0.97, 0.92)
    area = bpy.data.objects.new("Showcase_Fill", area_data)
    area.location = (SHOWCASE_ORIGIN.x - 2.0, SHOWCASE_ORIGIN.y - 8.5, 4.4)
    direction = Vector((SHOWCASE_ORIGIN.x + 0.5, SHOWCASE_ORIGIN.y + 0.1, 1.0)) - area.location
    area.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    col_lc.objects.link(area)

    rim_data = bpy.data.lights.new("Showcase_Rim", type="AREA")
    rim_data.energy = 450.0
    rim_data.size = 12.0
    rim_data.color = (0.90, 0.95, 1.0)
    rim = bpy.data.objects.new("Showcase_Rim", rim_data)
    rim.location = (SHOWCASE_ORIGIN.x + 2.0, SHOWCASE_ORIGIN.y + 5.5, 5.2)
    rd = Vector((SHOWCASE_ORIGIN.x + 0.4, SHOWCASE_ORIGIN.y + 0.0, 1.0)) - rim.location
    rim.rotation_euler = rd.to_track_quat("-Z", "Y").to_euler()
    col_lc.objects.link(rim)

    # Cameras
    cam_defs = {
        "Cam_01_Overview": ((-245.0, -610.0, 420.0), (45.0, 25.0, 14.0), 30.0),
        "Cam_02_Gapura": ((-50.5, -398.0, 3.2), (-51.0, -340.0, 6.2), 26.0),
        "Cam_03_Rektorat": ((105.0, -56.0, 21.5), (-38.0, 14.0, 18.0), 23.0),
        "Cam_04_MRP_Samkri_FILKOM": ((360.0, -290.0, 98.0), (122.0, -40.0, 20.0), 26.0),
        "Cam_05_Showcase": (
            (SHOWCASE_ORIGIN.x + 0.55, SHOWCASE_ORIGIN.y - 13.8, 2.05),
            (SHOWCASE_ORIGIN.x + 0.65, SHOWCASE_ORIGIN.y + 0.25, 1.05),
            32.0,
        ),
    }
    cams = {}
    for name, (loc, tgt, lens) in cam_defs.items():
        cdata = bpy.data.cameras.new(name)
        cobj = bpy.data.objects.new(name, cdata)
        aim_camera(cobj, loc, tgt, lens=lens)
        col_lc.objects.link(cobj)
        cams[name] = cobj
    return cams


def configure_render(width: int = 1280, height: int = 720, samples: int = 32):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.025
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 6
    scene.cycles.diffuse_bounces = 3
    scene.cycles.glossy_bounces = 3
    scene.cycles.transmission_bounces = 4
    scene.cycles.transparent_max_bounces = 4

    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        pass
    scene.view_settings.exposure = -0.68


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", type=int, default=32)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--only", type=str, default="", help="Comma-separated render filenames to re-render")
    parser.add_argument("--artifact-dir", type=str, default=str(DEFAULT_ARTIFACT_DIR))
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    args = parser.parse_args(argv)

    t0 = time.time()
    cu.reset_scene()
    cu.ensure_dirs()
    artifact_dir = Path(args.artifact_dir)
    artifact_dir.mkdir(parents=True, exist_ok=True)

    col_terrain = cu.get_or_create_collection("Terrain")
    col_hero = cu.get_or_create_collection("Hero")
    col_buildings = cu.get_or_create_collection("Buildings")
    col_props = cu.get_or_create_collection("Scattered_Props")
    col_studio = cu.get_or_create_collection("Showcase_Studio")
    col_lc = cu.get_or_create_collection("Lighting_Cameras")
    col_templates = cu.get_or_create_collection("_Templates")
    col_templates.hide_render = True
    col_templates.hide_viewport = True

    print("Importing module GLBs...")
    terrain_objs = import_glb_into_collection(EXPORTS_DIR / "ub-terrain-roads.glb", col_terrain)
    hero_objs = import_glb_into_collection(EXPORTS_DIR / "ub-hero-landmarks.glb", col_hero)
    building_objs = import_glb_into_collection(EXPORTS_DIR / "ub-buildings.glb", col_buildings)
    props_objs = import_glb_into_collection(EXPORTS_DIR / "ub-props.glb", col_templates)
    student_objs = import_glb_into_collection(EXPORTS_DIR / "ub-student.glb", col_templates)
    beam_objs = import_glb_into_collection(EXPORTS_DIR / "ub-beam-rover.glb", col_templates)
    bike_objs = import_glb_into_collection(EXPORTS_DIR / "ub-bicycle.glb", col_templates)
    motor_objs = import_glb_into_collection(EXPORTS_DIR / "ub-motorcycle.glb", col_templates)

    # Identify roots & prop prototype meshes
    prop_roots, prop_meshes = extract_prop_roots_and_meshes(props_objs)
    student_root = next((o for o in student_objs if o.name.startswith("Student_Root")), None)
    beam_root = next((o for o in beam_objs if o.name.startswith("BeamRover_Root")), None)
    bike_root = next((o for o in bike_objs if o.name.startswith("Bicycle_Root")), None)
    motor_root = next((o for o in motor_objs if o.name.startswith("Motorcycle_Root")), None)

    print("Prop meshes extracted:", sorted(prop_meshes.keys()))

    # Build BVH trees for exact collision-free scattering & ground snapping
    bldg_meshes = [o for o in (hero_objs + building_objs) if o.type == "MESH" and "Gapura" not in o.name and "Gerbang" not in o.name and "Flagpole" not in o.name]
    road_meshes = [o for o in terrain_objs if o.type == "MESH" and (o.name.startswith("Roads_") or "Bundaran" in o.name)]
    walkway_meshes = [o for o in terrain_objs if o.type == "MESH" and ("Walkway" in o.name or "Lapangan" in o.name or "Paving" in o.name)]
    green_meshes = [o for o in terrain_objs if o.type == "MESH" and "Green" in o.name]

    print(f"Building BVHs: bldg={len(bldg_meshes)}, road={len(road_meshes)}, walk={len(walkway_meshes)}, green={len(green_meshes)}")
    bldg_tree = make_bvh_from_objects(bldg_meshes)
    road_tree = make_bvh_from_objects(road_meshes)
    walkway_tree = make_bvh_from_objects(walkway_meshes)
    green_tree = make_bvh_from_objects(green_meshes)

    counts = scatter_campus_props(col_props, prop_roots, prop_meshes, beam_root, bldg_tree, road_tree, walkway_tree, green_tree)
    print("Scattered counts:", counts)

    if not any("Horizon_Skirt" in o.name for o in terrain_objs):
        build_horizon_skirt(col_terrain)
    build_showcase_studio(col_studio, student_root, beam_root, bike_root, motor_root, prop_roots, prop_meshes)
    cams = setup_lighting_and_cameras(col_lc)
    bpy.context.scene.camera = cams["Cam_01_Overview"]

    configure_render(width=args.width, height=args.height, samples=args.samples)
    cu.save_blend(BLEND_OUT)
    print(f"Saved master blend: {BLEND_OUT}")

    only_set = {s.strip() for s in args.only.split(",") if s.strip()}
    for cam_name, fname in RENDER_SPECS:
        if only_set and fname not in only_set:
            continue
        out_path = RENDERS_DIR / fname
        bpy.context.scene.camera = cams[cam_name]
        bpy.context.scene.render.filepath = str(out_path)
        rt = time.time()
        bpy.ops.render.render(write_still=True)
        dt = time.time() - rt
        art_copy = artifact_dir / fname
        shutil.copy2(out_path, art_copy)
        print(f"Rendered {fname} ({dt:.1f}s) -> {out_path} & {art_copy}")

    print(f"Total assembly+render time: {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
