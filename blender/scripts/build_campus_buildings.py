"""Build all non-hero Kampus I UB faculty buildings, surrounding Malang context buildings,
and a lightweight collision proxy (ub-colliders.glb) from data/ub-osm-raw.json.

Strict zero-duplication rule:
- Skips every OSM ID in HERO_OSM_WAYS, HERO_OSM_RELATIONS, and get_hero_member_way_ids(relations).
- Also skips way/1327264168 (layer=1 roof canopy wrapping hero Perpustakaan Brawijaya).
- Also skips way/1548277859 (MRP minaret tower footprint adjacent to hero Masjid Raden Patah) unless
  toggled via BUILD_MRP_MINARET.

Outputs:
- c:/UB Maps/blender/modules/ub_buildings.blend
- c:/UB Maps/blender/exports/ub-buildings.glb
- c:/UB Maps/blender/exports/ub-colliders.glb
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Iterable

import bmesh
import bpy
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common_ub import (  # noqa: E402
    EXPORTS_DIR,
    HERO_OSM_RELATIONS,
    HERO_OSM_WAYS,
    MODULES_DIR,
    clean_polyline,
    ensure_ccw,
    ensure_dirs,
    export_glb,
    get_hero_member_way_ids,
    get_or_create_collection,
    get_ub_palette,
    latlon_to_blender,
    load_osm,
    make_pbr_material,
    polygon_centroid,
    relation_outer_polygons,
    reset_scene,
    save_blend,
    signed_area_2d,
    way_points_2d,
)

# Extra non-hero OSM IDs that conflict visually with hero landmarks
EXTRA_SKIP_VISUAL_WAYS: set[int] = {
    1327264168,  # building=roof, layer=1 wrapping directly over hero Perpustakaan Brawijaya
    1548277859,  # MRP minaret tower (man_made=tower, tower:type=minaret) right on east edge of hero MRP
}

# Hero drive-through gate roofs/canopies & overhead junctions excluded from colliders
COLLIDER_SKIP_WAYS: set[int] = {
    1189283906,  # Pos Gerbang Veteran (drive-through)
    1189283907,  # Pos Gerbang BNI Veteran (drive-through)
    1189283908,  # Pos Gerbang Suhat (drive-through)
    1189283909,  # Pos Gerbang Bethek (drive-through)
    1189283911,  # Pos Gerbang Watugong (drive-through)
    1189283912,  # Pos Bundaran UB (small gate canopy)
    1050437612,  # Gedung Rektorat Junction (overhead bridge/canopy)
    1327264168,  # Roof canopy over Perpustakaan Brawijaya
    1325466734,  # Roof canopy south of Veteran
}


# ---------------------------------------------------------------------------
# Deterministic hash helpers (reproducible builds with zero randomness drift)
# ---------------------------------------------------------------------------
def id_hash(osm_id: int, salt: int = 0) -> int:
    x = (osm_id * 2654435761 + salt * 40503) & 0xFFFFFFFF
    x ^= x >> 13
    x = (x * 1274126177) & 0xFFFFFFFF
    x ^= x >> 16
    return x


def parse_float_tag(val: str | None) -> float | None:
    if not val:
        return None
    s = str(val).strip().lower().replace(",", ".")
    token = ""
    for ch in s:
        if ch.isdigit() or ch in ".-":
            token += ch
        elif token:
            break
    try:
        v = float(token)
        return v if math.isfinite(v) and v > 0 else None
    except ValueError:
        return None


def parse_int_tag(val: str | None) -> int | None:
    f = parse_float_tag(val)
    if f is None:
        return None
    n = int(round(f))
    return n if n > 0 else None


# ---------------------------------------------------------------------------
# 2D Polygon geometry helpers
# ---------------------------------------------------------------------------
def poly_area_abs(pts: list[tuple[float, float]]) -> float:
    return abs(signed_area_2d(pts))


def poly_bbox(pts: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), max(xs), min(ys), max(ys)


def oriented_bbox(pts: list[tuple[float, float]]) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float], float, float]:
    """Return (center, u_axis, v_axis, half_u, half_v) aligned to the polygon's longest edge."""
    n = len(pts)
    best_len2 = -1.0
    best_u = (1.0, 0.0)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        l2 = dx * dx + dy * dy
        if l2 > best_len2:
            best_len2 = l2
            inv = 1.0 / math.sqrt(l2)
            best_u = (dx * inv, dy * inv)
    ux, uy = best_u
    vx, vy = -uy, ux

    us = [p[0] * ux + p[1] * uy for p in pts]
    vs = [p[0] * vx + p[1] * vy for p in pts]
    umin, umax = min(us), max(us)
    vmin, vmax = min(vs), max(vs)
    uc = 0.5 * (umin + umax)
    vc = 0.5 * (vmin + vmax)
    cx = uc * ux + vc * vx
    cy = uc * uy + vc * vy
    hu = 0.5 * (umax - umin)
    hv = 0.5 * (vmax - vmin)
    if hv > hu:
        ux, uy, vx, vy = vx, vy, -ux, -uy
        hu, hv = hv, hu
    return (cx, cy), (ux, uy), (vx, vy), hu, hv


def offset_polygon_ccw(pts: list[tuple[float, float]], dist: float, max_miter: float = 2.0) -> list[tuple[float, float]]:
    """Offset a CCW polygon outward (dist > 0) or inward (dist < 0) with clamped miters."""
    n = len(pts)
    if n < 3:
        return pts
    out: list[tuple[float, float]] = []
    for i in range(n):
        p_prev = pts[(i - 1) % n]
        p_curr = pts[i]
        p_next = pts[(i + 1) % n]

        e1x, e1y = p_curr[0] - p_prev[0], p_curr[1] - p_prev[1]
        e2x, e2y = p_next[0] - p_curr[0], p_next[1] - p_curr[1]
        l1 = math.hypot(e1x, e1y)
        l2 = math.hypot(e2x, e2y)
        if l1 < 1e-4 or l2 < 1e-4:
            out.append(p_curr)
            continue
        # Outward normals for CCW polygon: (dy/L, -dx/L)
        n1x, n1y = e1y / l1, -e1x / l1
        n2x, n2y = e2y / l2, -e2x / l2
        bx, by = n1x + n2x, n1y + n2y
        bl = math.hypot(bx, by)
        if bl < 1e-4:
            out.append((p_curr[0] + n1x * dist, p_curr[1] + n1y * dist))
            continue
        bx /= bl
        by /= bl
        dot = max(0.35, bx * n1x + by * n1y)
        miter = min(abs(dist) / dot, abs(dist) * max_miter)
        sgn = 1.0 if dist >= 0 else -1.0
        out.append((p_curr[0] + bx * miter * sgn, p_curr[1] + by * miter * sgn))
    return out


def is_quasi_rectangular(pts: list[tuple[float, float]]) -> bool:
    if len(pts) < 4 or len(pts) > 8:
        return False
    _, _, _, hu, hv = oriented_bbox(pts)
    obb_area = 4.0 * hu * hv
    if obb_area < 1.0:
        return False
    return (poly_area_abs(pts) / obb_area) >= 0.80


def is_simple_convexish(pts: list[tuple[float, float]]) -> bool:
    """Rough check to decide whether an inset hipped roof looks clean vs fallback flat."""
    if len(pts) < 3 or len(pts) > 12:
        return False
    _, _, _, hu, hv = oriented_bbox(pts)
    obb_area = 4.0 * hu * hv
    if obb_area < 1.0:
        return False
    return (poly_area_abs(pts) / obb_area) >= 0.58


# ---------------------------------------------------------------------------
# Direct bmesh accumulator for ultra-fast, minimal-draw-call merging
# ---------------------------------------------------------------------------
class MeshBucket:
    def __init__(self, name: str, material):
        self.name = name
        self.material = material
        self.bm = bmesh.new()
        self.face_count = 0

    def add_face(self, coords: Iterable[tuple[float, float, float]]) -> None:
        verts = [self.bm.verts.new(c) for c in coords]
        if len(verts) < 3:
            return
        try:
            self.bm.faces.new(verts)
            self.face_count += 1
        except ValueError:
            pass

    def add_quad(self, p0, p1, p2, p3) -> None:
        self.add_face((p0, p1, p2, p3))

    def add_box(self, cx: float, cy: float, z0: float, z1: float, hx: float, hy: float,
                ux: float = 1.0, uy: float = 0.0) -> None:
        vx, vy = -uy, ux
        corners = [
            (cx - ux * hx - vx * hy, cy - uy * hx - vy * hy),
            (cx + ux * hx - vx * hy, cy + uy * hx - vy * hy),
            (cx + ux * hx + vx * hy, cy + uy * hx + vy * hy),
            (cx - ux * hx + vx * hy, cy - uy * hx + vy * hy),
        ]
        bot = [self.bm.verts.new((x, y, z0)) for (x, y) in corners]
        top = [self.bm.verts.new((x, y, z1)) for (x, y) in corners]
        for i in range(4):
            j = (i + 1) % 4
            self.bm.faces.new((bot[i], bot[j], top[j], top[i]))
        self.bm.faces.new(top)
        self.face_count += 5

    def add_extruded_poly(self, pts_ccw: list[tuple[float, float]], z0: float, z1: float,
                          cap_top: bool = True, cap_bottom: bool = False) -> None:
        n = len(pts_ccw)
        if n < 3 or z1 <= z0:
            return
        bot = [self.bm.verts.new((x, y, z0)) for (x, y) in pts_ccw]
        top = [self.bm.verts.new((x, y, z1)) for (x, y) in pts_ccw]
        for i in range(n):
            j = (i + 1) % n
            try:
                self.bm.faces.new((bot[i], bot[j], top[j], top[i]))
                self.face_count += 1
            except ValueError:
                pass
        if cap_top:
            if n == 3:
                try:
                    f = self.bm.faces.new(top)
                    f.normal_update()
                    if f.normal.z < 0.0:
                        f.normal_flip()
                    self.face_count += 1
                except ValueError:
                    pass
            else:
                tris = tessellate_polygon([[Vector((x, y, 0.0)) for (x, y) in pts_ccw]])
                for i0, i1, i2 in tris:
                    if i0 == i1 or i1 == i2 or i2 == i0:
                        continue
                    try:
                        f = self.bm.faces.new((top[i0], top[i1], top[i2]))
                        f.normal_update()
                        if f.normal.z < 0.0:
                            f.normal_flip()
                        self.face_count += 1
                    except ValueError:
                        pass
        if cap_bottom:
            if n == 3:
                try:
                    f = self.bm.faces.new(list(reversed(bot)))
                    f.normal_update()
                    if f.normal.z > 0.0:
                        f.normal_flip()
                    self.face_count += 1
                except ValueError:
                    pass
            else:
                tris = tessellate_polygon([[Vector((x, y, 0.0)) for (x, y) in pts_ccw]])
                for i0, i1, i2 in tris:
                    if i0 == i1 or i1 == i2 or i2 == i0:
                        continue
                    try:
                        f = self.bm.faces.new((bot[i0], bot[i2], bot[i1]))
                        f.normal_update()
                        if f.normal.z > 0.0:
                            f.normal_flip()
                        self.face_count += 1
                    except ValueError:
                        pass

    def add_ring_band(self, pts_ccw: list[tuple[float, float]], z0: float, z1: float,
                      outset: float, top_cap: bool = True, bottom_cap: bool = True) -> None:
        """Add an extruded protruding horizontal band around a CCW polygon."""
        outer = offset_polygon_ccw(pts_ccw, outset)
        n = len(pts_ccw)
        if len(outer) != n or n < 3:
            return
        ob = [self.bm.verts.new((x, y, z0)) for (x, y) in outer]
        ot = [self.bm.verts.new((x, y, z1)) for (x, y) in outer]
        ib = [self.bm.verts.new((x, y, z0)) for (x, y) in pts_ccw] if bottom_cap else None
        it = [self.bm.verts.new((x, y, z1)) for (x, y) in pts_ccw] if top_cap else None
        for i in range(n):
            j = (i + 1) % n
            try:
                self.bm.faces.new((ob[i], ob[j], ot[j], ot[i]))
                self.face_count += 1
            except ValueError:
                pass
            if top_cap and it is not None:
                try:
                    self.bm.faces.new((ot[i], ot[j], it[j], it[i]))
                    self.face_count += 1
                except ValueError:
                    pass
            if bottom_cap and ib is not None:
                try:
                    self.bm.faces.new((ib[i], ib[j], ob[j], ob[i]))
                    self.face_count += 1
                except ValueError:
                    pass

    def add_parapet_wall(self, pts_ccw: list[tuple[float, float]], z0: float, z1: float,
                         thickness: float = 0.55) -> None:
        """Add a crisp perimeter roof parapet ring around the top of a flat-roof building."""
        inner = offset_polygon_ccw(pts_ccw, -thickness, max_miter=1.45)
        outer_area = poly_area_abs(pts_ccw)
        inner_area = poly_area_abs(inner)
        if len(inner) != len(pts_ccw) or inner_area < max(2.0, outer_area * 0.20) or inner_area >= outer_area:
            self.add_extruded_poly(pts_ccw, z0, z1, cap_top=True, cap_bottom=False)
            return
        n = len(pts_ccw)
        ob = [self.bm.verts.new((x, y, z0)) for (x, y) in pts_ccw]
        ot = [self.bm.verts.new((x, y, z1)) for (x, y) in pts_ccw]
        ib = [self.bm.verts.new((x, y, z0)) for (x, y) in inner]
        it = [self.bm.verts.new((x, y, z1)) for (x, y) in inner]
        for i in range(n):
            j = (i + 1) % n
            for q_idx, quad in enumerate((
                (ob[i], ob[j], ot[j], ot[i]),  # outer face
                (it[i], it[j], ib[j], ib[i]),  # inner face
                (ot[i], ot[j], it[j], it[i]),  # top rim
            )):
                try:
                    f = self.bm.faces.new(quad)
                    if q_idx == 2:
                        f.normal_update()
                        if f.normal.z < 0.0:
                            f.normal_flip()
                    self.face_count += 1
                except ValueError:
                    pass

    def add_hipped_roof(self, pts_ccw: list[tuple[float, float]], z_eave: float, roof_h: float,
                        overhang: float = 0.45) -> bool:
        """Add a clean oriented hipped roof (with ridge for elongated rects, pyramid for squares/polys)."""
        eave_pts = offset_polygon_ccw(pts_ccw, overhang) if overhang > 0 else pts_ccw
        n = len(eave_pts)
        if n < 3 or poly_area_abs(eave_pts) < 4.0:
            return False

        # For quasi-rectangular footprints, build a crisp architectural ridge-hipped roof
        if is_quasi_rectangular(eave_pts):
            (cx, cy), (ux, uy), (vx, vy), hu, hv = oriented_bbox(eave_pts)
            ridge_half = max(0.0, hu - hv * 0.92)
            # Four oriented eaves corners (CCW)
            c0 = (cx - ux * hu - vx * hv, cy - uy * hu - vy * hv)
            c1 = (cx + ux * hu - vx * hv, cy + uy * hu - vy * hv)
            c2 = (cx + ux * hu + vx * hv, cy + uy * hu + vy * hv)
            c3 = (cx - ux * hu + vx * hv, cy - uy * hu + vy * hv)
            v0 = self.bm.verts.new((c0[0], c0[1], z_eave))
            v1 = self.bm.verts.new((c1[0], c1[1], z_eave))
            v2 = self.bm.verts.new((c2[0], c2[1], z_eave))
            v3 = self.bm.verts.new((c3[0], c3[1], z_eave))
            if ridge_half > 0.6:
                r0 = self.bm.verts.new((cx - ux * ridge_half, cy - uy * ridge_half, z_eave + roof_h))
                r1 = self.bm.verts.new((cx + ux * ridge_half, cy + uy * ridge_half, z_eave + roof_h))
                for fverts in (
                    (v0, v1, r1, r0),
                    (v1, v2, r1),
                    (v2, v3, r0, r1),
                    (v3, v0, r0),
                ):
                    try:
                        self.bm.faces.new(fverts)
                        self.face_count += 1
                    except ValueError:
                        pass
            else:
                apex = self.bm.verts.new((cx, cy, z_eave + roof_h))
                for a, b in ((v0, v1), (v1, v2), (v2, v3), (v3, v0)):
                    try:
                        self.bm.faces.new((a, b, apex))
                        self.face_count += 1
                    except ValueError:
                        pass
            return True

        # For other simple footprints, use a clean centroid pyramid hipped roof
        if is_simple_convexish(eave_pts):
            cx, cy = polygon_centroid(eave_pts)
            eave_verts = [self.bm.verts.new((x, y, z_eave)) for (x, y) in eave_pts]
            apex = self.bm.verts.new((cx, cy, z_eave + roof_h))
            for i in range(n):
                j = (i + 1) % n
                try:
                    f = self.bm.faces.new((eave_verts[i], eave_verts[j], apex))
                    f.normal_update()
                    if f.normal.z < 0.0:
                        f.normal_flip()
                    self.face_count += 1
                except ValueError:
                    pass
            return True

        return False

    def add_window_ribbon(self, pts_ccw: list[tuple[float, float]], z0: float, z1: float,
                          outset: float = 0.06, corner_margin: float = 0.45,
                          min_edge_len: float = 2.6) -> None:
        """Add slightly proud horizontal window ribbons inset from building corners (zero z-fighting)."""
        n = len(pts_ccw)
        for i in range(n):
            p0 = pts_ccw[i]
            p1 = pts_ccw[(i + 1) % n]
            dx, dy = p1[0] - p0[0], p1[1] - p0[1]
            length = math.hypot(dx, dy)
            if length < min_edge_len:
                continue
            tx, ty = dx / length, dy / length
            nx, ny = ty, -tx  # outward normal for CCW polygon
            m = min(corner_margin, length * 0.18)
            ax = p0[0] + tx * m + nx * outset
            ay = p0[1] + ty * m + ny * outset
            bx = p1[0] - tx * m + nx * outset
            by = p1[1] - ty * m + ny * outset
            self.add_quad(
                (ax, ay, z0),
                (bx, by, z0),
                (bx, by, z1),
                (ax, ay, z1),
            )

    def add_vertical_fins(self, pts_ccw: list[tuple[float, float]], z0: float, z1: float,
                          spacing: float = 4.6, fin_w: float = 0.24, fin_d: float = 0.22,
                          corner_margin: float = 1.6, min_edge_len: float = 7.5) -> None:
        """Add slim architectural vertical sun-shading fins on major long facades."""
        n = len(pts_ccw)
        half_w = fin_w * 0.5
        for i in range(n):
            p0 = pts_ccw[i]
            p1 = pts_ccw[(i + 1) % n]
            dx, dy = p1[0] - p0[0], p1[1] - p0[1]
            length = math.hypot(dx, dy)
            if length < min_edge_len:
                continue
            usable = length - 2.0 * corner_margin
            count = int(usable // spacing)
            if count < 1:
                continue
            tx, ty = dx / length, dy / length
            nx, ny = ty, -tx
            step = usable / (count + 1)
            for k in range(1, count + 1):
                s = corner_margin + k * step
                cx = p0[0] + tx * s + nx * (fin_d * 0.5)
                cy = p0[1] + ty * s + ny * (fin_d * 0.5)
                self.add_box(cx, cy, z0, z1, half_w, fin_d * 0.5, tx, ty)

    def finalize(self, collection) -> bpy.types.Object | None:
        if len(self.bm.faces) == 0:
            self.bm.free()
            return None
        bmesh.ops.remove_doubles(self.bm, verts=self.bm.verts, dist=0.002)
        # Do NOT call recalc_face_normals: every helper builds strict CCW outward winding,
        # and recalc_face_normals mis-flips open-bottomed shells and detached window quads.
        self.bm.normal_update()
        mesh = bpy.data.meshes.new(self.name)
        self.bm.to_mesh(mesh)
        self.bm.free()
        obj = bpy.data.objects.new(self.name, mesh)
        if self.material is not None:
            obj.data.materials.append(self.material)
        collection.objects.link(obj)
        return obj


# ---------------------------------------------------------------------------
# UB Faculty Classification & Cohesive Architectural Clean & Realistic Style
# ---------------------------------------------------------------------------
FACULTY_STYLES: dict[str, dict] = {
    "FK": {
        "wall": "white", "cornice": "concrete", "trim": "blue",
        "window": "dark_glass", "roof_type": "flat", "roof_mat": "concrete",
        "default_levels": 5, "fins": True,
    },
    "FKG": {
        "wall": "white", "cornice": "white", "trim": "blue",
        "window": "glass", "roof_type": "flat", "roof_mat": "concrete",
        "default_levels": 5, "fins": True,
    },
    "FH": {
        "wall": "cream", "cornice": "white", "trim": "terracotta",
        "window": "dark_glass", "roof_type": "hipped", "roof_mat": "terracotta",
        "default_levels": 5, "fins": True,
    },
    "FEB": {
        "wall": "white", "cornice": "white", "trim": "navy",
        "window": "glass", "roof_type": "flat", "roof_mat": "concrete",
        "default_levels": 5, "fins": True,
    },
    "FIA": {
        "wall": "cream", "cornice": "white", "trim": "navy",
        "window": "glass", "roof_type": "flat", "roof_mat": "concrete",
        "default_levels": 5, "fins": True,
    },
    "FISIP": {
        "wall": "warm_grey", "cornice": "white", "trim": "orange",
        "window": "dark_glass", "roof_type": "flat", "roof_mat": "concrete",
        "default_levels": 6, "fins": True,
    },
    "FIB": {
        "wall": "cream", "cornice": "white", "trim": "terracotta",
        "window": "glass", "roof_type": "hipped", "roof_mat": "terracotta",
        "default_levels": 3, "fins": False,
    },
    "FMIPA": {
        "wall": "white", "cornice": "concrete", "trim": "blue",
        "window": "glass", "roof_type": "flat", "roof_mat": "concrete",
        "default_levels": 4, "fins": True,
    },
    "FT": {
        "wall": "white", "cornice": "concrete", "trim": "terracotta",
        "window": "dark_glass", "roof_type": "mixed_ft", "roof_mat": "slate",
        "default_levels": 4, "fins": True,
    },
    "FP": {
        "wall": "cream", "cornice": "white", "trim": "terracotta",
        "window": "glass", "roof_type": "hipped", "roof_mat": "terracotta",
        "default_levels": 4, "fins": False,
    },
    "FAPET": {
        "wall": "cream", "cornice": "white", "trim": "navy",
        "window": "glass", "roof_type": "flat", "roof_mat": "concrete",
        "default_levels": 4, "fins": True,
    },
    "FPIK": {
        "wall": "white", "cornice": "white", "trim": "blue",
        "window": "glass", "roof_type": "hipped", "roof_mat": "metal_blue",
        "default_levels": 4, "fins": False,
    },
    "FTP": {
        "wall": "white", "cornice": "concrete", "trim": "orange",
        "window": "glass", "roof_type": "hipped", "roof_mat": "slate",
        "default_levels": 4, "fins": False,
    },
    "VOKASI": {
        "wall": "white", "cornice": "white", "trim": "navy",
        "window": "glass", "roof_type": "flat", "roof_mat": "concrete",
        "default_levels": 5, "fins": True,
    },
    "UKM_SUPPORT": {
        "wall": "cream", "cornice": "white", "trim": "navy",
        "window": "glass", "roof_type": "flat", "roof_mat": "concrete",
        "default_levels": 4, "fins": False,
    },
    "ASRAMA": {
        "wall": "cream", "cornice": "white", "trim": "terracotta",
        "window": "dark_glass", "roof_type": "hipped", "roof_mat": "terracotta",
        "default_levels": 4, "fins": False,
    },
    "UNI_GENERIC": {
        "wall": "white", "cornice": "concrete", "trim": "navy",
        "window": "glass", "roof_type": "flat", "roof_mat": "concrete",
        "default_levels": 3, "fins": False,
    },
}


def classify_ub_faculty(tags: dict) -> str | None:
    """Return faculty key if building is a UB faculty/campus building, else None (context)."""
    name = (tags.get("name") or "").upper()
    desc = (tags.get("description") or "").upper()
    btype = (tags.get("building") or "").lower()
    amenity = (tags.get("amenity") or "").lower()
    text = f"{name} {desc}"

    if "FKG" in text or "RSGM" in text:
        return "FKG"
    if "FAKULTAS KEDOKTERAN" in text or name.startswith("FK ") or "MUSALA FK" in name or name == "KEDOKTERAN":
        return "FK"
    if "FAKULTAS HUKUM" in text or name.startswith("FH "):
        return "FH"
    if "FAKULTAS EKONOMI" in text or name.startswith("FEB") or "INTERNATIONAL BUSINESS UB" in name:
        return "FEB"
    if name.startswith("FIA ") or "FIA " in text:
        return "FIA"
    if "FISIP" in text:
        return "FISIP"
    if "FAKULTAS ILMU BUDAYA" in text or name.startswith("FIB "):
        return "FIB"
    if "FSTEM" in text or "FMIPA" in text or "GRAHA SAINTA" in text or "LABORATORIUM SENTRAL ILMU HAYATI" in text:
        return "FMIPA"
    if "FAKULTAS TEKNIK" in text or name.startswith("FT ") or "TEKNIK KIMIA" in text or "TEKNIK ELEKTRO" in text or "SEKOLAH PASCASARJANA" in text:
        return "FT"
    if "FBIPK" in text or "FAKULTAS PERTANIAN" in text or "BIO-INDUSTRI PERTANIAN" in text:
        return "FP"
    if "FTAB" in text or "FAKULTAS PETERNAKAN" in text or "AGROINDUSTRI DAN BIOSISTEM" in text:
        return "FAPET"
    if "FPIK" in text or "PERIKANAN" in text:
        return "FPIK"
    if "FAST " in text or name.startswith("FAST") or "FTP" in text:
        return "FTP"
    if "VOKASI" in text or "FV UB" in text:
        return "VOKASI"
    if "ASRAMA UB" in text or "RUSUNAWA UB" in text or "GUESTHOUSE UB" in text:
        return "ASRAMA"
    if any(k in text for k in (
        "UKM", "LAYANAN BERSAMA", "TEKNO ENTERP", "PANDHITA MAJAPAHIT",
        "SENAT, STUDIO UB", "KLINIK UNIVERSITAS BRAWIJAYA", "BRAWIJAYA SMART SCHOOL",
        "BRAWIJAYA CHILDREN CENTRE", "UB SPORT CENTER", "TAMAN MEMBACA",
        "IKATAN ALUMNI MAHASISWA UB", "SATUAN RESIMEN", "POS PAK LAN", "POS \"PAK LAN\"",
        "POS WATUGONG", "POS RUSUNAWA", "LKM", "BMU EL", "NOWHERE CAFE", "CAFETARIA CITRA LAND UB",
    )):
        return "UKM_SUPPORT"
    if btype == "university" or amenity == "university":
        return "UNI_GENERIC"
    return None


def is_small_campus_pavilion(tags: dict, area: float) -> bool:
    name = (tags.get("name") or "").upper()
    if any(k in name for k in ("POS ", "GAZEBO", "MUSHOLA", "MUSALA", "RUMAH GENSET", "KANTIN", "CAFETARIA")):
        return area < 360.0
    if area < 90.0:
        return True
    return False


def compute_ub_height(tags: dict, faculty_key: str, area: float, osm_id: int) -> tuple[float, int]:
    """Compute realistic architectural height (m) and floor count for UB buildings."""
    levels = parse_int_tag(tags.get("building:levels"))
    h_tag = parse_float_tag(tags.get("height"))
    name = (tags.get("name") or "").upper()

    if is_small_campus_pavilion(tags, area) and levels is None:
        h = 3.8 + (id_hash(osm_id, 7) % 16) * 0.1  # 3.8 - 5.3m
        return h, 1

    if "SPORT CENTER" in name or "GELANGGANG OLAHRAGA" in name:
        return 12.2, 2

    if levels is not None:
        if levels == 1:
            return 4.5, 1
        return min(levels * 3.6 + 1.2, 46.0), levels

    if h_tag is not None:
        h_clamped = max(3.6, min(h_tag, 42.0))
        est_lv = max(1, int(round((h_clamped - 1.2) / 3.6)))
        return h_clamped, est_lv

    if "MUSHOLA" in name or "MUSALA" in name or "MASJID" in name:
        return 6.4, 1

    style = FACULTY_STYLES[faculty_key]
    base_lv = style["default_levels"]
    if area < 220:
        lv = min(base_lv, 2)
    elif area < 480:
        lv = min(base_lv, 3)
    elif area > 1200 and faculty_key in ("FEB", "FIA", "FH", "FT", "VOKASI", "FISIP"):
        lv = max(base_lv, 5)
    else:
        lv = base_lv
    return lv * 3.6 + 1.2, lv


def compute_context_height(tags: dict, area: float, osm_id: int) -> tuple[float, int, str]:
    """Compute realistic Malang context building height, floors, and subtype."""
    name = (tags.get("name") or "").upper()
    btype = (tags.get("building") or "yes").lower()
    levels = parse_int_tag(tags.get("building:levels"))
    h_tag = parse_float_tag(tags.get("height"))

    if "SWISS-BELINN" in name:
        return 28.0, 8, "hotel"
    if "SUNDAY FREEDAY" in name or "APARTEMEN" in name:
        return 30.0, 9, "apartments"
    if "MALANG TOWN SQUARE" in name or "MATOS" in name:
        return 16.5, 4, "commercial"
    if "TRANSMART" in name:
        return 15.0, 4, "commercial"
    if "VIVA FUTSAL" in name:
        return 9.2, 2, "commercial"
    if btype == "mosque" or "MASJID" in name or "MUSHOLLA" in name or "MUSHALLA" in name or "MUSOLLAH" in name:
        lv = levels or 1
        return max(6.2, min(lv * 3.8 + 2.4, 11.5)), lv, "mosque"

    if levels is not None:
        if levels == 1:
            return 4.2, 1, btype
        return min(levels * 3.2 + 0.9, 32.0), levels, btype

    if h_tag is not None:
        h = max(3.5, min(h_tag, 28.0))
        return h, max(1, int(round(h / 3.3))), btype

    r = id_hash(osm_id, 19) % 100
    if btype in ("retail", "shophouse", "commercial", "office", "store"):
        lv = 2 if r < 62 else (3 if r < 92 else 1)
        return lv * 3.5 + 0.6, lv, btype
    if btype == "school":
        lv = 2 if r < 60 else 3
        return lv * 3.5 + 0.8, lv, btype
    if btype in ("apartments", "dormitory"):
        lv = 4 if r < 60 else 5
        return lv * 3.3 + 1.0, lv, btype
    if btype == "house":
        lv = 1 if r < 65 else 2
        return (4.0 if lv == 1 else 7.0) + (r % 7) * 0.08, lv, btype
    if btype == "garage":
        return 3.6, 1, btype

    # Generic context 'building=yes'
    if area > 900:
        lv = 3 if r < 60 else 4
    elif area > 350:
        lv = 2 if r < 65 else 3
    elif area > 120:
        lv = 2 if r < 55 else 1
    else:
        lv = 1 if r < 62 else 2
    h = 3.8 + (r % 9) * 0.1 if lv == 1 else (lv * 3.35 + (r % 5) * 0.12)
    return min(h, 13.5), lv, btype


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------
def build_ub_faculty_building(
    pts_ccw: list[tuple[float, float]],
    tags: dict,
    osm_id: int,
    faculty_key: str,
    buckets: dict[str, MeshBucket],
) -> None:
    area = poly_area_abs(pts_ccw)
    if area < 4.0:
        return
    h, levels = compute_ub_height(tags, faculty_key, area, osm_id)
    h += (id_hash(osm_id, 53) % 7) * 0.014  # prevent coplanar z-fighting between adjacent same-level buildings
    style = FACULTY_STYLES[faculty_key]
    name = (tags.get("name") or "").upper()
    is_small = is_small_campus_pavilion(tags, area)
    is_mosque = "MUSHOLA" in name or "MUSALA" in name or "MASJID" in name
    is_sport = "SPORT CENTER" in name or "GELANGGANG OLAHRAGA" in name

    wall_b = buckets[f"fac_wall_{style['wall']}"]
    cornice_b = buckets[f"fac_cornice_{style['cornice']}"]
    trim_b = buckets[f"fac_trim_{style['trim']}"]
    win_b = buckets[f"fac_win_{style['window']}"]
    plinth_b = buckets["fac_plinth"]
    gold_b = buckets["fac_trim_gold"]

    # Choose roof style (with tasteful variety for FT & large campuses)
    roof_type = style["roof_type"]
    roof_mat_key = style["roof_mat"]
    if roof_type == "mixed_ft":
        hv = id_hash(osm_id, 31) % 3
        if hv == 0:
            roof_type, roof_mat_key = "hipped", "terracotta"
        elif hv == 1:
            roof_type, roof_mat_key = "hipped", "slate"
        else:
            roof_type, roof_mat_key = "flat", "concrete"
    if is_mosque:
        roof_type, roof_mat_key = "hipped", "metal_green"
    elif is_sport:
        roof_type, roof_mat_key = "hipped", "metal_blue"
    elif is_small and roof_type == "flat":
        roof_type, roof_mat_key = "hipped", "terracotta"

    # Base plinth slightly sunk (-0.25m) to prevent any floating seams
    plinth_h = 0.48 if (levels >= 2 and not is_small) else 0.25
    plinth_pts = offset_polygon_ccw(pts_ccw, 0.16)
    plinth_b.add_extruded_poly(plinth_pts, -0.25, plinth_h, cap_top=True, cap_bottom=False)

    # Main wall shell
    wall_b.add_extruded_poly(pts_ccw, -0.10, h, cap_top=(roof_type == "flat"), cap_bottom=False)

    # Floor slab cornices & reflective window ribbons (proud of wall: zero z-fighting!)
    if not is_small and not is_sport:
        floor_h = (h - 0.6) / max(1, levels)
        for lv in range(levels):
            zf0 = 0.48 + lv * floor_h
            # Window ribbon inset cleanly from building corners so masonry corner pilasters read sharply
            wz0 = zf0 + floor_h * (0.28 if lv == 0 else 0.24)
            wz1 = zf0 + floor_h * 0.78
            if wz1 - wz0 >= 0.85:
                win_b.add_window_ribbon(pts_ccw, wz0, wz1, outset=0.06, corner_margin=0.55, min_edge_len=2.8)
            # Crisp horizontal floor cornice band between floors
            if lv < levels - 1:
                cz0 = zf0 + floor_h - 0.14
                cz1 = cz0 + 0.28
                cornice_b.add_ring_band(pts_ccw, cz0, cz1, outset=0.13)

        # Signature UB vertical sun-shading fins on taller major facades
        if style["fins"] and levels >= 4 and area >= 320.0:
            fin_b = buckets["fac_cornice_white"] if style["wall"] == "white" else buckets["fac_cornice_concrete"]
            fin_b.add_vertical_fins(pts_ccw, 0.55, h - 0.65, spacing=5.2, fin_w=0.24, fin_d=0.24)

    elif is_sport:
        # Clerestory glazing band near top of arena hall
        win_b.add_window_ribbon(pts_ccw, h * 0.68, h * 0.86, outset=0.07, corner_margin=1.2, min_edge_len=4.0)
        trim_b.add_ring_band(pts_ccw, h * 0.58, h * 0.64, outset=0.16)
    elif is_mosque:
        # Clean arch-height clerestory windows + green trim fascia
        win_b.add_window_ribbon(pts_ccw, h * 0.36, h * 0.66, outset=0.06, corner_margin=0.55, min_edge_len=2.4)
        trim_b.add_ring_band(pts_ccw, h - 0.36, h, outset=0.16)

    # Roof & crown fascia
    if roof_type == "flat":
        parapet_h = 0.95 if levels >= 4 else 0.72
        # Top accent crown fascia band right at roof edge
        band_h = 0.68 if levels >= 5 else 0.48
        trim_b.add_ring_band(pts_ccw, h - band_h, h + 0.18, outset=0.18)
        # Parapet wall in white/concrete with crisp cap
        parapet_b = buckets["fac_cornice_white"] if style["wall"] != "warm_grey" else buckets["fac_cornice_concrete"]
        parapet_b.add_parapet_wall(pts_ccw, h, h + parapet_h, thickness=0.60)
        # Subtle gold pinstripe on tall UB towers (>= 6 floors)
        if levels >= 6:
            gold_b.add_ring_band(pts_ccw, h + 0.18, h + 0.32, outset=0.21, bottom_cap=False)
        # Compact rooftop mechanical penthouse on tall buildings for realistic Malang skyline
        if levels >= 5 and area >= 360.0:
            (cx, cy), (ux, uy), (_, _), hu, hv = oriented_bbox(pts_ccw)
            ph_hx = max(2.2, min(hu * 0.34, 8.0))
            ph_hy = max(1.8, min(hv * 0.32, 5.5))
            ph_h = 2.6 if levels >= 7 else 2.0
            buckets["fac_wall_warm_grey"].add_box(cx, cy, h, h + ph_h, ph_hx, ph_hy, ux, uy)
            trim_b.add_box(cx, cy, h + ph_h, h + ph_h + 0.25, ph_hx + 0.18, ph_hy + 0.18, ux, uy)
    else:
        roof_b = buckets[f"fac_roof_{roof_mat_key}"]
        # Eave fascia trim
        trim_b.add_ring_band(pts_ccw, h - 0.38, h + 0.06, outset=0.20)
        _, _, _, hu, hv = oriented_bbox(pts_ccw)
        slope_h = max(1.8, min(hv * 0.46, 5.2 if not is_small else 2.3))
        if is_mosque:
            slope_h = max(2.8, min(hv * 0.65, 5.5))
        ok = roof_b.add_hipped_roof(pts_ccw, h, slope_h, overhang=0.60 if not is_small else 0.45)
        if not ok:
            buckets["fac_roof_concrete"].add_extruded_poly(pts_ccw, h, h + 0.35, cap_top=True)
            trim_b.add_parapet_wall(pts_ccw, h, h + 0.72, thickness=0.52)


def build_context_building(
    pts_ccw: list[tuple[float, float]],
    tags: dict,
    osm_id: int,
    buckets: dict[str, MeshBucket],
) -> None:
    area = poly_area_abs(pts_ccw)
    if area < 4.0:
        return
    h, levels, subtype = compute_context_height(tags, area, osm_id)
    h += (id_hash(osm_id, 59) % 7) * 0.012  # prevent coplanar z-fighting between adjacent same-level buildings
    rh = id_hash(osm_id, 43)

    if subtype == "mosque":
        wall_key = "white"
        roof_key = "metal_green"
    elif subtype in ("hotel", "apartments"):
        wall_key = "white" if rh % 2 == 0 else "warm_grey"
        roof_key = "concrete"
    elif subtype == "commercial":
        wall_key = "warm_grey" if rh % 2 == 0 else "white"
        roof_key = "concrete" if area > 800 else ("slate" if rh % 3 == 0 else "terracotta")
    else:
        wm = rh % 10
        wall_key = "cream" if wm < 4 else ("white" if wm < 8 else "warm_grey")
        rm = (rh >> 4) % 10
        roof_key = "terracotta" if rm < 6 else ("slate" if rm < 9 else "concrete")

    wall_b = buckets[f"ctx_wall_{wall_key}"]
    roof_b = buckets[f"ctx_roof_{roof_key}"]

    # Simple solid wall body sunk slightly (-0.15m) so zero floating gaps on terrain
    wall_b.add_extruded_poly(pts_ccw, -0.15, h, cap_top=(roof_key == "concrete"), cap_bottom=False)

    # Lightweight window ribbons on larger/taller context buildings (shops, hotels, apartments, schools)
    if levels >= 3 or (area >= 140.0 and h >= 6.8) or subtype in ("hotel", "apartments", "commercial"):
        win_b = buckets["ctx_win_dark"]
        floor_h = (h - 0.5) / max(1, levels)
        for lv in range(levels):
            zf0 = 0.4 + lv * floor_h
            wz0 = zf0 + floor_h * 0.28
            wz1 = zf0 + floor_h * 0.72
            if wz1 - wz0 >= 0.8:
                win_b.add_window_ribbon(pts_ccw, wz0, wz1, outset=0.05, corner_margin=0.65, min_edge_len=3.6)

    # Roof
    if roof_key == "concrete":
        roof_b.add_parapet_wall(pts_ccw, h, h + 0.65, thickness=0.45)
    else:
        _, _, _, hu, hv = oriented_bbox(pts_ccw)
        slope_h = max(1.4, min(hv * 0.44, 3.6 if subtype != "mosque" else 4.8))
        ok = roof_b.add_hipped_roof(pts_ccw, h, slope_h, overhang=0.38)
        if not ok:
            buckets["ctx_roof_concrete"].add_extruded_poly(pts_ccw, h, h + 0.30, cap_top=True)


def build_raised_canopy(pts_ccw: list[tuple[float, float]], buckets: dict[str, MeshBucket], height: float = 5.4) -> None:
    """Build a thin raised canopy roof (`building=roof`) instead of a solid ground-blocking box."""
    buckets["ctx_roof_slate"].add_extruded_poly(pts_ccw, height, height + 0.42, cap_top=True, cap_bottom=True)


# ---------------------------------------------------------------------------
# Main build pipeline
# ---------------------------------------------------------------------------
def main() -> None:
    ensure_dirs()
    reset_scene()
    palette = get_ub_palette()

    nodes, ways, relations, _raw = load_osm()
    hero_member_ways = get_hero_member_way_ids(relations)
    hero_skip_ways = HERO_OSM_WAYS | hero_member_ways

    col_fac = get_or_create_collection("UB_Faculties")
    col_ctx = get_or_create_collection("Context_Buildings")

    # Build direct per-material bmesh buckets for minimal draw calls
    buckets: dict[str, MeshBucket] = {
        # UB Faculty materials
        "fac_wall_white":       MeshBucket("UB_Faculties_Walls_White", palette["ub_white_plaster"]),
        "fac_wall_cream":       MeshBucket("UB_Faculties_Walls_Cream", palette["ub_cream_plaster"]),
        "fac_wall_warm_grey":   MeshBucket("UB_Faculties_Walls_WarmGrey", palette["ub_warm_grey"]),
        "fac_plinth":           MeshBucket("UB_Faculties_Plinth_DarkGrey", palette["ub_dark_grey"]),
        "fac_cornice_white":    MeshBucket("UB_Faculties_Cornices_White", palette["ub_white_plaster"]),
        "fac_cornice_concrete": MeshBucket("UB_Faculties_Cornices_Concrete", palette["ub_concrete"]),
        "fac_trim_navy":        MeshBucket("UB_Faculties_Trim_Navy", palette["ub_navy"]),
        "fac_trim_blue":        MeshBucket("UB_Faculties_Trim_Blue", palette["ub_blue_accent"]),
        "fac_trim_terracotta":  MeshBucket("UB_Faculties_Trim_Terracotta", palette["ub_terracotta"]),
        "fac_trim_orange":      MeshBucket("UB_Faculties_Trim_Orange", palette["ub_orange_accent"]),
        "fac_trim_gold":        MeshBucket("UB_Faculties_Trim_Gold", palette["ub_gold"]),
        "fac_win_glass":        MeshBucket("UB_Faculties_Windows_Glass", palette["ub_glass"]),
        "fac_win_dark_glass":   MeshBucket("UB_Faculties_Windows_DarkGlass", palette["ub_dark_glass"]),
        "fac_roof_terracotta":  MeshBucket("UB_Faculties_Roofs_Terracotta", palette["ub_roof_terracotta"]),
        "fac_roof_slate":       MeshBucket("UB_Faculties_Roofs_Slate", palette["ub_roof_slate"]),
        "fac_roof_metal_blue":  MeshBucket("UB_Faculties_Roofs_MetalBlue", palette["ub_roof_metal_blue"]),
        "fac_roof_metal_green": MeshBucket("UB_Faculties_Roofs_MetalGreen", palette["ub_roof_metal_green"]),
        "fac_roof_concrete":    MeshBucket("UB_Faculties_Roofs_Concrete", palette["ub_concrete"]),
        # Context neighborhood materials
        "ctx_wall_white":       MeshBucket("Context_Walls_White", palette["ub_white_plaster"]),
        "ctx_wall_cream":       MeshBucket("Context_Walls_Cream", palette["ub_cream_plaster"]),
        "ctx_wall_warm_grey":   MeshBucket("Context_Walls_WarmGrey", palette["ub_warm_grey"]),
        "ctx_win_dark":         MeshBucket("Context_Windows_DarkGlass", palette["ub_dark_glass"]),
        "ctx_roof_terracotta":  MeshBucket("Context_Roofs_Terracotta", palette["ub_roof_terracotta"]),
        "ctx_roof_slate":       MeshBucket("Context_Roofs_Slate", palette["ub_roof_slate"]),
        "ctx_roof_metal_green": MeshBucket("Context_Roofs_MetalGreen", palette["ub_roof_metal_green"]),
        "ctx_roof_concrete":    MeshBucket("Context_Roofs_Concrete", palette["ub_concrete"]),
    }

    skipped_hero_ways = 0
    skipped_hero_rels = 0
    skipped_extra_ways = 0
    built_faculty = 0
    built_context = 0
    faculty_breakdown: dict[str, int] = {}

    # 1. Process all building ways
    for wid, w in ways.items():
        tags = w.get("tags", {})
        if "building" not in tags:
            continue
        if wid in hero_skip_ways:
            skipped_hero_ways += 1
            continue
        if wid in EXTRA_SKIP_VISUAL_WAYS:
            skipped_extra_ways += 1
            continue

        pts = way_points_2d(w, nodes, close_strip=True)
        if len(pts) < 3:
            continue
        pts_ccw = ensure_ccw(pts)

        if tags.get("building") == "roof":
            build_raised_canopy(pts_ccw, buckets, height=5.4)
            built_context += 1
            continue

        faculty_key = classify_ub_faculty(tags)
        if faculty_key is not None:
            build_ub_faculty_building(pts_ccw, tags, wid, faculty_key, buckets)
            built_faculty += 1
            faculty_breakdown[faculty_key] = faculty_breakdown.get(faculty_key, 0) + 1
        else:
            build_context_building(pts_ccw, tags, wid, buckets)
            built_context += 1

    # 2. Process all non-hero building multipolygon relations
    for rid, r in relations.items():
        tags = r.get("tags", {})
        if "building" not in tags:
            continue
        if rid in HERO_OSM_RELATIONS:
            skipped_hero_rels += 1
            continue

        polys = relation_outer_polygons(r, ways, nodes)
        if not polys:
            continue
        faculty_key = classify_ub_faculty(tags)
        for pidx, pts_ccw in enumerate(polys):
            if len(pts_ccw) < 3:
                continue
            if faculty_key is not None:
                build_ub_faculty_building(pts_ccw, tags, rid * 10 + pidx, faculty_key, buckets)
                built_faculty += 1
                faculty_breakdown[faculty_key] = faculty_breakdown.get(faculty_key, 0) + 1
            else:
                build_context_building(pts_ccw, tags, rid * 10 + pidx, buckets)
                built_context += 1

    # Finalize visual meshes into tidy collections
    total_visual_verts = 0
    total_visual_tris = 0
    visual_objects: list[bpy.types.Object] = []
    for key, b in buckets.items():
        col = col_fac if key.startswith("fac_") else col_ctx
        obj = b.finalize(col)
        if obj is not None:
            visual_objects.append(obj)
            me = obj.data
            me.calc_loop_triangles()
            total_visual_verts += len(me.vertices)
            total_visual_tris += len(me.loop_triangles)

    # Save visual module .blend and export ub-buildings.glb
    blend_path = MODULES_DIR / "ub_buildings.blend"
    save_blend(blend_path)

    glb_buildings = EXPORTS_DIR / "ub-buildings.glb"
    export_glb(glb_buildings, selected_only=False, draco=True, draco_level=6)

    # -----------------------------------------------------------------------
    # 3. Build lightweight collision proxy in a clean scene -> ub-colliders.glb
    # -----------------------------------------------------------------------
    reset_scene()
    col_colliders = get_or_create_collection("Colliders")
    mat_col = make_pbr_material("collider_proxy", (0.85, 0.2, 0.2, 0.35), roughness=0.9)

    b_col_campus = MeshBucket("Collider_Campus", mat_col)
    b_col_context = MeshBucket("Collider_Context", mat_col)

    collider_campus_count = 0
    collider_context_count = 0
    collider_skipped_count = 0

    for wid, w in ways.items():
        tags = w.get("tags", {})
        if "building" not in tags:
            continue
        if wid in COLLIDER_SKIP_WAYS or tags.get("building") == "roof":
            collider_skipped_count += 1
            continue
        raw_pts = [latlon_to_blender(*nodes[nid]) for nid in w.get("nodes", []) if nid in nodes]
        pts = clean_polyline(raw_pts, closed=True, min_dist=0.55)
        if len(pts) < 3:
            continue
        pts_ccw = ensure_ccw(pts)
        area = poly_area_abs(pts_ccw)
        if area < 4.0:
            continue
        # Simplified collision box height (consistent 6.0m walls sufficient for ground vehicles/player)
        is_campus = (wid in HERO_OSM_WAYS) or (wid in hero_member_ways) or (classify_ub_faculty(tags) is not None)
        ch = 10.0 if is_campus else 6.0
        if is_campus:
            b_col_campus.add_extruded_poly(pts_ccw, -0.5, ch, cap_top=True, cap_bottom=False)
            collider_campus_count += 1
        else:
            b_col_context.add_extruded_poly(pts_ccw, -0.5, ch, cap_top=True, cap_bottom=False)
            collider_context_count += 1

    for rid, r in relations.items():
        tags = r.get("tags", {})
        if "building" not in tags:
            continue
        polys = relation_outer_polygons(r, ways, nodes)
        is_campus = (rid in HERO_OSM_RELATIONS) or (classify_ub_faculty(tags) is not None)
        ch = 10.0 if is_campus else 6.0
        for pts_ccw in polys:
            pts_simp = ensure_ccw(clean_polyline(pts_ccw, closed=True, min_dist=0.55))
            if len(pts_simp) < 3 or poly_area_abs(pts_simp) < 4.0:
                continue
            if is_campus:
                b_col_campus.add_extruded_poly(pts_simp, -0.5, ch, cap_top=True, cap_bottom=False)
                collider_campus_count += 1
            else:
                b_col_context.add_extruded_poly(pts_simp, -0.5, ch, cap_top=True, cap_bottom=False)
                collider_context_count += 1

    collider_objs = []
    for b in (b_col_campus, b_col_context):
        obj = b.finalize(col_colliders)
        if obj is not None:
            collider_objs.append(obj)

    # Outer perimeter invisible boundary walls (±620m E/W, ±530m N/S)
    bx_half, by_half, thick, bh = 620.0, 530.0, 2.0, 8.0
    boundaries = [
        ("Collider_Boundary_North", 0.0, by_half + thick * 0.5, bx_half + thick, thick * 0.5),
        ("Collider_Boundary_South", 0.0, -by_half - thick * 0.5, bx_half + thick, thick * 0.5),
        ("Collider_Boundary_East",  bx_half + thick * 0.5, 0.0, thick * 0.5, by_half + thick),
        ("Collider_Boundary_West", -bx_half - thick * 0.5, 0.0, thick * 0.5, by_half + thick),
    ]
    for bname, cx, cy, hx, hy in boundaries:
        bb = MeshBucket(bname, mat_col)
        bb.add_box(cx, cy, -0.5, bh, hx, hy)
        obj = bb.finalize(col_colliders)
        if obj is not None:
            collider_objs.append(obj)

    total_col_verts = 0
    total_col_tris = 0
    for obj in collider_objs:
        obj.data.calc_loop_triangles()
        total_col_verts += len(obj.data.vertices)
        total_col_tris += len(obj.data.loop_triangles)

    glb_colliders = EXPORTS_DIR / "ub-colliders.glb"
    export_glb(glb_colliders, selected_only=False, draco=True, draco_level=6)

    # Summary report
    print("\n================ CAMPUS BUILDINGS SUMMARY ================")
    print(f"Blend saved       : {blend_path} ({blend_path.stat().st_size / 1024:.1f} KB)")
    print(f"Visual GLB        : {glb_buildings} ({glb_buildings.stat().st_size / 1024:.1f} KB / {glb_buildings.stat().st_size / (1024*1024):.3f} MB)")
    print(f"Visual meshes     : {len(visual_objects)}, verts={total_visual_verts}, tris={total_visual_tris}")
    print(f"Skipped hero ways : {skipped_hero_ways} (expected 18)")
    print(f"Skipped hero rels : {skipped_hero_rels} (expected 4)")
    print(f"Skipped extra ways: {skipped_extra_ways} {sorted(EXTRA_SKIP_VISUAL_WAYS)}")
    print(f"Built UB faculty  : {built_faculty} footprints")
    print(f"Faculty breakdown : {dict(sorted(faculty_breakdown.items()))}")
    print(f"Built context     : {built_context} footprints")
    print(f"Collider GLB      : {glb_colliders} ({glb_colliders.stat().st_size / 1024:.1f} KB / {glb_colliders.stat().st_size / (1024*1024):.3f} MB)")
    print(f"Collider meshes   : {len(collider_objs)}, verts={total_col_verts}, tris={total_col_tris}")
    print(f"Collider campus   : {collider_campus_count}, context: {collider_context_count}, skipped canopies/gates: {collider_skipped_count}")
    print(f"Boundary walls    : 4 (+/-{bx_half:.0f}m E/W, +/-{by_half:.0f}m N/S)")
    print("==========================================================\n")


if __name__ == "__main__":
    main()
