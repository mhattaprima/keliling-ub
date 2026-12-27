"""Build all non-hero Kampus I UB faculty buildings, surrounding Malang context buildings,
3D faculty signage, and a lightweight collision proxy (ub-colliders.glb) from data/ub-osm-raw.json.

Strict zero-duplication rule:
- Skips every OSM ID in HERO_OSM_WAYS (incl. 438095296 FEB Gedung Utama), HERO_OSM_RELATIONS,
  and get_hero_member_way_ids(relations).
- Also skips way/1327264168 (layer=1 roof canopy wrapping hero Perpustakaan Brawijaya).
- Also skips way/1548277859 (MRP minaret tower footprint handled by hero-landmarks).

Reference-accurate polish pass:
- Eliminates bright blue boxy windows in favor of glass_realistic_dark & filkom_glass_dark.
- Authentic per-faculty colors, materials, heights, louvers/fins, hipped/mansard vs flat parapet roofs:
  * FIA (fia_terracotta walls, feb_trim_white frames, FIA E = 12 floors ~42m w/ atrium bay, "FIA UB")
  * FH (cream/white w/ horizontal sun louvers, FH C = 9 floors ~30.6m, "FAKULTAS HUKUM")
  * FISIP (warm-grey/white w/ fisip_orange vertical fins, FISIP C = 8 floors ~29m, "FISIP UB")
  * FK & FKG/RSGM (crisp medical white/light-grey, dark glass, 5-6 floors, "FAKULTAS KEDOKTERAN", "FKG UB")
  * FEB remaining (warm terracotta + charcoal + cream matching gedung feb.png)
  * FT, FMIPA/FSTeM, FIB, FP/FBiPK, Fapet/FTAB, FPIK, FTP/FAST, Vokasi, UKM w/ authentic palettes & 3D signs.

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
from mathutils import Euler, Matrix, Vector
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
    make_3d_text,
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
    1548277859,  # MRP minaret tower (man_made=tower, tower:type=minaret) built by hero-landmarks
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

# Reference height overrides (way_id -> (height_m, levels))
REFERENCE_HEIGHT_OVERRIDES: dict[int, tuple[float, int]] = {
    395824790:  (42.0, 12),  # FIA E: 12-story terracotta landmark tower behind Bundaran
    395819935:  (30.6, 9),   # FH C: 9-story law tower
    1047363310: (29.0, 8),   # FISIP C: 8-story tower
    395819955:  (19.2, 5),   # FKG A: 5 floors
}

# Primary faculty signage placements:
# way_id -> (label_text, target_xy_to_face, text_color_key, max_font_size, backing_color_key)
FACULTY_SIGNS: dict[int, tuple[str, tuple[float, float], str, float, str]] = {
    395824790:  ("FIA UB",              (71.0, -12.0),  "white", 2.1, "charcoal"),
    438091352:  ("FAKULTAS HUKUM",      (0.0, 80.0),    "white", 1.5, "navy"),
    395862492:  ("FISIP UB",            (-80.0, 200.0), "white", 1.9, "charcoal"),
    1047363310: ("FISIP UB",            (-80.0, 320.0), "white", 1.8, "charcoal"),
    395819943:  ("FAKULTAS KEDOKTERAN", (50.0, -240.0), "white", 1.6, "navy"),
    1181055413: ("FKG UB",              (80.0, -400.0), "white", 1.8, "navy"),
    395824776:  ("FAKULTAS TEKNIK",     (5.0, 250.0),   "gold",  1.6, "charcoal"),
    438095285:  ("FMIPA UB",            (-100.0, -100.0), "white", 1.8, "navy"),
    395862507:  ("FIB UB",              (-60.0, 40.0),  "white", 1.7, "charcoal"),
    395824766:  ("FAKULTAS PERTANIAN",  (-90.0, -170.0), "white", 1.35, "charcoal"),
    395819960:  ("FAKULTAS PETERNAKAN", (71.0, -12.0),  "white", 1.55, "charcoal"),
    1047363317: ("FPIK UB",             (-150.0, -70.0), "white", 1.85, "navy"),
    395862496:  ("FTP UB",              (-200.0, 75.0), "white", 1.85, "charcoal"),
    403233838:  ("VOKASI UB",           (240.0, -460.0), "gold",  1.75, "navy"),
    403233860:  ("STUDENT CENTER",      (180.0, 20.0),  "white", 1.45, "charcoal"),
}


# ---------------------------------------------------------------------------
# Deterministic hash & tag helpers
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
    if len(pts) < 3 or len(pts) > 12:
        return False
    _, _, _, hu, hv = oriented_bbox(pts)
    obb_area = 4.0 * hu * hv
    if obb_area < 1.0:
        return False
    return (poly_area_abs(pts) / obb_area) >= 0.58


def point_in_poly(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def box_fits_in_poly(cx: float, cy: float, ux: float, uy: float, hx: float, hy: float,
                     poly: list[tuple[float, float]], pad: float = 0.7) -> bool:
    vx, vy = -uy, ux
    ax, ay = hx + pad, hy + pad
    for sx in (-1.0, 0.0, 1.0):
        for sy in (-1.0, 0.0, 1.0):
            px = cx + ux * (sx * ax) + vx * (sy * ay)
            py = cy + uy * (sx * ax) + vy * (sy * ay)
            if not point_in_poly(px, py, poly):
                return False
    return True


def find_safe_roof_slot(
    pts_ccw: list[tuple[float, float]],
    cx: float, cy: float, ux: float, uy: float, hu: float, hv: float,
    hx: float, hy: float, pad: float = 0.75,
) -> tuple[float, float] | None:
    """Return a (x, y) position where an oriented box strictly fits inside the roof polygon."""
    if box_fits_in_poly(cx, cy, ux, uy, hx, hy, pts_ccw, pad=pad):
        return (cx, cy)
    vx, vy = -uy, ux
    for su in (-0.45, 0.45, -0.25, 0.25, 0.0, -0.65, 0.65):
        for sv in (-0.45, 0.45, -0.25, 0.25, 0.0):
            px = cx + ux * (su * hu) + vx * (sv * hv)
            py = cy + uy * (su * hu) + vy * (sv * hv)
            if box_fits_in_poly(px, py, ux, uy, hx, hy, pts_ccw, pad=pad):
                return (px, py)
    return None


def best_edge_facing(pts_ccw: list[tuple[float, float]], target_xy: tuple[float, float], min_len: float = 8.0):
    """Find the exterior edge best facing target_xy with length >= min_len."""
    tx, ty = target_xy
    n = len(pts_ccw)
    best = None
    best_score = -1e18
    for i in range(n):
        p0 = pts_ccw[i]
        p1 = pts_ccw[(i + 1) % n]
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        length = math.hypot(dx, dy)
        if length < 3.0:
            continue
        mx, my = 0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1])
        ux, uy = dx / length, dy / length
        nx, ny = uy, -ux  # outward normal for CCW
        vx, vy = tx - mx, ty - my
        vl = math.hypot(vx, vy)
        dot = (nx * vx + ny * vy) / max(vl, 1e-4)
        len_bonus = min(length, 32.0) * 0.035
        len_penalty = -3.0 if length < min_len else 0.0
        score = dot + len_bonus + len_penalty
        if score > best_score:
            best_score = score
            best = (mx, my, nx, ny, ux, uy, length)
    return best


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
                ux: float = 1.0, uy: float = 0.0, cap_bottom: bool = False) -> None:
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
        if cap_bottom:
            self.bm.faces.new(list(reversed(bot)))
            self.face_count += 1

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
        outer = offset_polygon_ccw(pts_ccw, outset, max_miter=1.8)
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
                    f = self.bm.faces.new((ot[i], ot[j], it[j], it[i]))
                    f.normal_update()
                    if f.normal.z < 0.0:
                        f.normal_flip()
                    self.face_count += 1
                except ValueError:
                    pass
            if bottom_cap and ib is not None:
                try:
                    f = self.bm.faces.new((ib[i], ib[j], ob[j], ob[i]))
                    f.normal_update()
                    if f.normal.z > 0.0:
                        f.normal_flip()
                    self.face_count += 1
                except ValueError:
                    pass

    def add_parapet_wall(self, pts_ccw: list[tuple[float, float]], z0: float, z1: float,
                         thickness: float = 0.55) -> None:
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
                (ob[i], ob[j], ot[j], ot[i]),
                (it[i], it[j], ib[j], ib[i]),
                (ot[i], ot[j], it[j], it[i]),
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
        eave_pts = offset_polygon_ccw(pts_ccw, overhang) if overhang > 0 else pts_ccw
        n = len(eave_pts)
        if n < 3 or poly_area_abs(eave_pts) < 4.0:
            return False

        if is_quasi_rectangular(eave_pts):
            (cx, cy), (ux, uy), (vx, vy), hu, hv = oriented_bbox(eave_pts)
            ridge_half = max(0.0, hu - hv * 0.92)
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
                for fverts in ((v0, v1, r1, r0), (v1, v2, r1), (v2, v3, r0, r1), (v3, v0, r0)):
                    try:
                        f = self.bm.faces.new(fverts)
                        f.normal_update()
                        if f.normal.z < 0.0:
                            f.normal_flip()
                        self.face_count += 1
                    except ValueError:
                        pass
            else:
                apex = self.bm.verts.new((cx, cy, z_eave + roof_h))
                for a, b in ((v0, v1), (v1, v2), (v2, v3), (v3, v0)):
                    try:
                        f = self.bm.faces.new((a, b, apex))
                        f.normal_update()
                        if f.normal.z < 0.0:
                            f.normal_flip()
                        self.face_count += 1
                    except ValueError:
                        pass
            return True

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
                          outset: float = 0.06, corner_margin: float = 0.55,
                          min_edge_len: float = 2.8) -> None:
        n = len(pts_ccw)
        for i in range(n):
            p0 = pts_ccw[i]
            p1 = pts_ccw[(i + 1) % n]
            dx, dy = p1[0] - p0[0], p1[1] - p0[1]
            length = math.hypot(dx, dy)
            if length < min_edge_len:
                continue
            tx, ty = dx / length, dy / length
            nx, ny = ty, -tx
            m = min(corner_margin, length * 0.18)
            ax = p0[0] + tx * m + nx * outset
            ay = p0[1] + ty * m + ny * outset
            bx = p1[0] - tx * m + nx * outset
            by = p1[1] - ty * m + ny * outset
            self.add_quad((ax, ay, z0), (bx, by, z0), (bx, by, z1), (ax, ay, z1))

    def add_vertical_fins(self, pts_ccw: list[tuple[float, float]], z0: float, z1: float,
                          spacing: float = 4.6, fin_w: float = 0.24, fin_d: float = 0.24,
                          corner_margin: float = 1.6, min_edge_len: float = 7.5) -> None:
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

    def add_mesh_object(self, obj: bpy.types.Object) -> None:
        """Transform and absorb a temporary Blender mesh object into this bucket, then delete it."""
        mat = (
            Matrix.Translation(obj.location)
            @ obj.rotation_euler.to_matrix().to_4x4()
            @ Matrix.Diagonal((obj.scale.x, obj.scale.y, obj.scale.z, 1.0))
        )
        obj.data.transform(mat)
        self.bm.from_mesh(obj.data)
        self.face_count += len(obj.data.polygons)
        mesh_data = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.meshes.remove(mesh_data)

    def add_cylinder(self, cx: float, cy: float, z0: float, z1: float, radius: float, segs: int = 8) -> None:
        if z1 <= z0 or radius <= 0.0:
            return
        bot = []
        top = []
        for i in range(segs):
            ang = (2.0 * math.pi * i) / segs
            x = cx + math.cos(ang) * radius
            y = cy + math.sin(ang) * radius
            bot.append(self.bm.verts.new((x, y, z0)))
            top.append(self.bm.verts.new((x, y, z1)))
        for i in range(segs):
            j = (i + 1) % segs
            self.bm.faces.new((bot[i], bot[j], top[j], top[i]))
            self.face_count += 1
        f = self.bm.faces.new(top)
        f.normal_update()
        if f.normal.z < 0.0:
            f.normal_flip()
        self.face_count += 1

    def add_shrub_mound(self, cx: float, cy: float, z_base: float, rx: float, ry: float, rz: float) -> None:
        """Low-poly organic faceted dome mound (zero downward cap, super lightweight)."""
        segs = 6
        ring_mid = []
        ring_bot = []
        for i in range(segs):
            ang = (2.0 * math.pi * i) / segs
            ca, sa = math.cos(ang), math.sin(ang)
            ring_bot.append(self.bm.verts.new((cx + ca * rx, cy + sa * ry, z_base)))
            ring_mid.append(self.bm.verts.new((cx + ca * rx * 0.72, cy + sa * ry * 0.72, z_base + rz * 0.68)))
        apex = self.bm.verts.new((cx, cy, z_base + rz))
        for i in range(segs):
            j = (i + 1) % segs
            f1 = self.bm.faces.new((ring_bot[i], ring_bot[j], ring_mid[j], ring_mid[i]))
            f1.normal_update()
            if f1.normal.z < -0.1:
                f1.normal_flip()
            f2 = self.bm.faces.new((ring_mid[i], ring_mid[j], apex))
            f2.normal_update()
            if f2.normal.z < 0.0:
                f2.normal_flip()
            self.face_count += 2

    def add_tilted_panel(self, cx: float, cy: float, z_low: float, z_high: float,
                         hx: float, hy: float, ux: float, uy: float) -> None:
        """Add a tilted rectangular solar panel facing upward."""
        vx, vy = -uy, ux
        v0 = self.bm.verts.new((cx - ux * hx - vx * hy, cy - uy * hx - vy * hy, z_low))
        v1 = self.bm.verts.new((cx + ux * hx - vx * hy, cy + uy * hx - vy * hy, z_low))
        v2 = self.bm.verts.new((cx + ux * hx + vx * hy, cy + uy * hx + vy * hy, z_high))
        v3 = self.bm.verts.new((cx - ux * hx + vx * hy, cy - uy * hx + vy * hy, z_high))
        f = self.bm.faces.new((v0, v1, v2, v3))
        f.normal_update()
        if f.normal.z < 0.0:
            f.normal_flip()
        self.face_count += 1

    def finalize(self, collection) -> bpy.types.Object | None:
        if len(self.bm.faces) == 0:
            self.bm.free()
            return None
        bmesh.ops.remove_doubles(self.bm, verts=self.bm.verts, dist=0.002)
        # Strict CCW outward winding is guaranteed by construction; do NOT call recalc_face_normals.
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
# Reference-Accurate Per-Faculty Architectural Styles
# ---------------------------------------------------------------------------
FACULTY_STYLES: dict[str, dict] = {
    "FK": {
        "wall": "rektorat_white", "cornice": "concrete", "trim": "charcoal",
        "fin_mat": "white", "window": "glass_dark", "roof_type": "flat",
        "roof_mat": "concrete", "default_levels": 5, "fins": True,
    },
    "FKG": {
        "wall": "rektorat_white", "cornice": "white", "trim": "navy",
        "fin_mat": "white", "window": "glass_dark", "roof_type": "flat",
        "roof_mat": "concrete", "default_levels": 5, "fins": True,
    },
    "FH": {
        "wall": "cream", "cornice": "white", "trim": "charcoal",
        "fin_mat": "white", "window": "glass_dark", "roof_type": "mixed_fh",
        "roof_mat": "brown", "default_levels": 5, "fins": True, "louvers": True,
    },
    "FEB": {
        "wall": "cream", "cornice": "feb_white", "trim": "charcoal",
        "fin_mat": "feb_terracotta", "window": "filkom_glass", "roof_type": "flat",
        "roof_mat": "concrete", "default_levels": 4, "fins": True,
    },
    "FIA": {
        "wall": "fia_terracotta", "cornice": "feb_white", "trim": "charcoal",
        "fin_mat": "feb_white", "window": "glass_dark", "roof_type": "mixed_fia",
        "roof_mat": "slate", "default_levels": 5, "fins": True,
    },
    "FISIP": {
        "wall": "warm_grey", "cornice": "white", "trim": "charcoal",
        "fin_mat": "fisip_orange", "window": "filkom_glass", "roof_type": "flat",
        "roof_mat": "concrete", "default_levels": 6, "fins": True,
    },
    "FIB": {
        "wall": "cream", "cornice": "white", "trim": "brown",
        "fin_mat": "white", "window": "glass_dark", "roof_type": "hipped",
        "roof_mat": "brown", "default_levels": 3, "fins": False,
    },
    "FMIPA": {
        "wall": "white", "cornice": "concrete", "trim": "navy",
        "fin_mat": "concrete", "window": "glass_dark", "roof_type": "flat",
        "roof_mat": "concrete", "default_levels": 4, "fins": True,
    },
    "FT": {
        "wall": "sandstone", "cornice": "concrete", "trim": "charcoal",
        "fin_mat": "concrete", "window": "glass_dark", "roof_type": "mixed_ft",
        "roof_mat": "brown", "default_levels": 4, "fins": True,
    },
    "FP": {
        "wall": "cream", "cornice": "white", "trim": "terracotta",
        "fin_mat": "white", "window": "glass_dark", "roof_type": "hipped",
        "roof_mat": "terracotta", "default_levels": 4, "fins": False,
    },
    "FAPET": {
        "wall": "sandstone", "cornice": "white", "trim": "charcoal",
        "fin_mat": "white", "window": "glass_dark", "roof_type": "mixed_fapet",
        "roof_mat": "brown", "default_levels": 4, "fins": True,
    },
    "FPIK": {
        "wall": "white", "cornice": "white", "trim": "navy",
        "fin_mat": "concrete", "window": "glass_dark", "roof_type": "hipped",
        "roof_mat": "slate", "default_levels": 4, "fins": False,
    },
    "FTP": {
        "wall": "cream", "cornice": "concrete", "trim": "terracotta",
        "fin_mat": "concrete", "window": "glass_dark", "roof_type": "hipped",
        "roof_mat": "slate", "default_levels": 4, "fins": False,
    },
    "VOKASI": {
        "wall": "white", "cornice": "white", "trim": "navy",
        "fin_mat": "white", "window": "filkom_glass", "roof_type": "flat",
        "roof_mat": "concrete", "default_levels": 5, "fins": True,
    },
    "UKM_SUPPORT": {
        "wall": "cream", "cornice": "white", "trim": "charcoal",
        "fin_mat": "concrete", "window": "glass_dark", "roof_type": "flat",
        "roof_mat": "concrete", "default_levels": 4, "fins": False,
    },
    "ASRAMA": {
        "wall": "cream", "cornice": "white", "trim": "terracotta",
        "fin_mat": "white", "window": "glass_dark", "roof_type": "hipped",
        "roof_mat": "terracotta", "default_levels": 4, "fins": False,
    },
    "UNI_GENERIC": {
        "wall": "warm_grey", "cornice": "concrete", "trim": "charcoal",
        "fin_mat": "concrete", "window": "glass_dark", "roof_type": "flat",
        "roof_mat": "concrete", "default_levels": 3, "fins": False,
    },
}


def classify_ub_faculty(tags: dict) -> str | None:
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
    if osm_id in REFERENCE_HEIGHT_OVERRIDES:
        return REFERENCE_HEIGHT_OVERRIDES[osm_id]

    levels = parse_int_tag(tags.get("building:levels"))
    h_tag = parse_float_tag(tags.get("height"))
    name = (tags.get("name") or "").upper()

    if is_small_campus_pavilion(tags, area) and levels is None:
        h = 3.8 + (id_hash(osm_id, 7) % 16) * 0.1
        return h, 1

    if "SPORT CENTER" in name or "GELANGGANG OLAHRAGA" in name:
        return 12.2, 2

    if levels is not None:
        if levels == 1:
            return 4.5, 1
        return min(levels * 3.55 + 1.0, 44.0), levels

    if h_tag is not None:
        h_clamped = max(3.6, min(h_tag, 42.0))
        est_lv = max(1, int(round((h_clamped - 1.0) / 3.55)))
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
    return lv * 3.55 + 1.0, lv


def compute_context_height(tags: dict, area: float, osm_id: int) -> tuple[float, int, str]:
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
    if btype == "mosque" or any(k in name for k in ("MASJID", "MUSHOLLA", "MUSHALLA", "MUSOLLAH")):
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
def add_faculty_sign_if_configured(
    osm_id: int,
    pts_ccw: list[tuple[float, float]],
    h: float,
    parapet_h: float,
    buckets: dict[str, MeshBucket],
) -> None:
    cfg = FACULTY_SIGNS.get(osm_id)
    if not cfg:
        return
    label, target_xy, text_key, max_size, bg_key = cfg
    edge = best_edge_facing(pts_ccw, target_xy, min_len=9.0)
    if edge is None:
        return
    mx, my, nx, ny, ux, uy, edge_len = edge
    size = min(max_size, (edge_len * 0.72) / max(1.0, len(label) * 0.68))
    if size < 0.75:
        return
    # Mount cleanly above/across the upper parapet frieze outside cornices & fins
    z_sign = h + parapet_h * 0.55 if parapet_h > 0.0 else h - size * 0.65
    board_w = min(edge_len * 0.84, max(size * len(label) * 0.68 + 1.4, 5.0))
    board_h = size * 1.65
    board_d = 0.22
    out_offset = 0.34

    bcx = mx + nx * (out_offset + board_d * 0.5)
    bcy = my + ny * (out_offset + board_d * 0.5)
    bg_bucket = buckets[f"sign_bg_{bg_key}"]
    bg_bucket.add_box(bcx, bcy, z_sign - board_h * 0.5, z_sign + board_h * 0.5,
                      board_w * 0.5, board_d * 0.5, ux, uy, cap_bottom=True)

    # 3D text mounted just proud of the signboard face
    rot_z = math.atan2(ny, nx) + math.pi * 0.5
    tcx = mx + nx * (out_offset + board_d + 0.05)
    tcy = my + ny * (out_offset + board_d + 0.05)
    txt_obj = make_3d_text(
        name=f"_tmp_sign_{osm_id}",
        text=label,
        size=size,
        depth=0.14,
        material=None,
        location=(tcx, tcy, z_sign),
        rot_z=rot_z,
        resolution_u=2,
    )
    buckets[f"sign_txt_{text_key}"].add_mesh_object(txt_obj)


def add_rooftop_detail_pack(
    pts_ccw: list[tuple[float, float]],
    h: float,
    levels: int,
    area: float,
    osm_id: int,
    trim_b: MeshBucket,
    buckets: dict[str, MeshBucket],
) -> None:
    """Populate flat UB faculty roofs (>180 m²) with safe-bounded MEP penthouses, HVAC chillers,
    elevated water tanks, and solar panel racks."""
    if area < 180.0:
        return
    (cx, cy), (ux, uy), (vx, vy), hu, hv = oriented_bbox(pts_ccw)
    hvac_b = buckets["fac_hvac"]
    wall_b = buckets["fac_wall_warm_grey"]
    dark_b = buckets["fac_trim_charcoal"]
    tank_b = buckets["fac_tank_blue"]
    solar_b = buckets["fac_solar_panel"]
    conc_b = buckets["fac_cornice_concrete"]

    # 1. Louvered mechanical penthouse / elevator overrun core
    ph_hx = max(1.8, min(hu * 0.28, 6.2))
    ph_hy = max(1.5, min(hv * 0.26, 4.4))
    ph_h = 2.8 if levels >= 7 else (2.2 if levels >= 5 else 1.8)
    ph_pos = find_safe_roof_slot(pts_ccw, cx, cy, ux, uy, hu, hv, ph_hx, ph_hy, pad=0.85)
    if ph_pos is not None:
        px, py = ph_pos
        wall_b.add_box(px, py, h, h + ph_h, ph_hx, ph_hy, ux, uy)
        # Recessed louver grille bands around penthouse
        for lz_t in (0.35, 0.62):
            lz = h + ph_h * lz_t
            dark_b.add_box(px, py, lz, lz + 0.22, ph_hx + 0.08, ph_hy + 0.08, ux, uy)
        # Crisp overhanging penthouse roof cap
        trim_b.add_box(px, py, h + ph_h, h + ph_h + 0.26, ph_hx + 0.24, ph_hy + 0.24, ux, uy)

    # 2. HVAC chiller unit cluster (2–4 boxy chillers + dark fan rings on concrete pad)
    n_hvac = 4 if area > 900 else (3 if area > 420 else 2)
    hvac_hx = n_hvac * 0.95
    hvac_hy = 0.85
    cand_x = cx - ux * min(hu * 0.45, ph_hx + 3.2)
    cand_y = cy - uy * min(hu * 0.45, ph_hx + 3.2)
    hvac_pos = find_safe_roof_slot(pts_ccw, cand_x, cand_y, ux, uy, hu, hv, hvac_hx, hvac_hy, pad=0.8)
    if hvac_pos is not None and (ph_pos is None or math.hypot(hvac_pos[0] - ph_pos[0], hvac_pos[1] - ph_pos[1]) > ph_hx + hvac_hx * 0.5):
        hx0, hy0 = hvac_pos
        conc_b.add_box(hx0, hy0, h, h + 0.16, hvac_hx + 0.25, hvac_hy + 0.22, ux, uy)
        step = (hvac_hx * 1.7) / max(1, n_hvac)
        for k in range(n_hvac):
            off = -step * (n_hvac - 1) * 0.5 + k * step
            ux0 = hx0 + ux * off
            uy0 = hy0 + uy * off
            hvac_b.add_box(ux0, uy0, h + 0.16, h + 1.25, 0.62, 0.58, ux, uy)
            dark_b.add_cylinder(ux0, uy0, h + 1.25, h + 1.36, 0.36, segs=8)

    # 3. Elevated blue rooftop water tank pair on steel legs (authentic Indonesian campus skyline)
    tank_pos_x = cx + ux * min(hu * 0.48, ph_hx + 3.0)
    tank_pos_y = cy + uy * min(hu * 0.48, ph_hx + 3.0)
    tank_pos = find_safe_roof_slot(pts_ccw, tank_pos_x, tank_pos_y, ux, uy, hu, hv, 1.5, 0.9, pad=0.8)
    if tank_pos is not None and (ph_pos is None or math.hypot(tank_pos[0] - ph_pos[0], tank_pos[1] - ph_pos[1]) > ph_hx + 1.2):
        tx0, ty0 = tank_pos
        dark_b.add_box(tx0, ty0, h, h + 0.85, 1.25, 0.68, ux, uy)
        for s in (-0.65, 0.65):
            tcx = tx0 + ux * s
            tcy = ty0 + uy * s
            tank_b.add_cylinder(tcx, tcy, h + 0.85, h + 2.25, 0.52, segs=8)
            tank_b.add_cylinder(tcx, tcy, h + 2.25, h + 2.40, 0.34, segs=8)

    # 4. Solar panel rack rows on select large flat roofs
    if area > 420.0 and (id_hash(osm_id, 71) % 2 == 0) and hu > 8.5 and hv > 5.5:
        row_len = min(hu * 0.36, 6.2)
        for rv in (-0.52, 0.52):
            sx = cx + vx * (hv * rv)
            sy = cy + vy * (hv * rv)
            if not box_fits_in_poly(sx, sy, ux, uy, row_len * 0.5, 1.05, pts_ccw, pad=1.0):
                continue
            if ph_pos is not None and math.hypot(sx - ph_pos[0], sy - ph_pos[1]) < max(ph_hx, ph_hy) + 1.8:
                continue
            # Support rails
            hvac_b.add_box(sx - ux * (row_len * 0.38), sy - uy * (row_len * 0.38), h, h + 0.45, 0.08, 0.85, ux, uy)
            hvac_b.add_box(sx + ux * (row_len * 0.38), sy + uy * (row_len * 0.38), h, h + 0.45, 0.08, 0.85, ux, uy)
            # Tilted photovoltaic panel array
            solar_b.add_tilted_panel(sx, sy, h + 0.38, h + 0.92, row_len * 0.5, 0.95, ux, uy)


def add_entrance_porte_cochere(
    pts_ccw: list[tuple[float, float]],
    osm_id: int,
    levels: int,
    area: float,
    trim_b: MeshBucket,
    buckets: dict[str, MeshBucket],
) -> tuple[int, float, float] | None:
    """Add a projecting dark canopy entrance porte-cochere + columns + steps on the main street edge."""
    if levels < 2 or area < 220.0:
        return None
    # Face toward campus core / Bundaran or Rektorat plaza
    target = (71.0, -12.0) if (id_hash(osm_id, 83) % 2 == 0) else (0.0, 0.0)
    edge = best_edge_facing(pts_ccw, target, min_len=9.5)
    if edge is None:
        return None
    mx, my, nx, ny, ux, uy, elen = edge
    can_w = min(elen * 0.42, 9.2)
    can_d = 3.2
    can_z0, can_z1 = 3.65, 4.10
    cx = mx + nx * (can_d * 0.5)
    cy = my + ny * (can_d * 0.5)

    # Canopy deck & crisp gold edge fascia
    trim_b.add_box(cx, cy, can_z0, can_z1, can_w * 0.5, can_d * 0.5, ux, uy, cap_bottom=True)
    buckets["fac_trim_gold"].add_box(
        mx + nx * (can_d + 0.04), my + ny * (can_d + 0.04),
        can_z0 + 0.08, can_z0 + 0.22, can_w * 0.5 + 0.05, 0.06, ux, uy, cap_bottom=True,
    )
    # Entrance steps on ground
    buckets["fac_cornice_concrete"].add_box(
        mx + nx * 1.15, my + ny * 1.15, -0.15, 0.24, can_w * 0.46, 1.15, ux, uy,
    )
    buckets["fac_cornice_concrete"].add_box(
        mx + nx * 0.65, my + ny * 0.65, 0.24, 0.44, can_w * 0.44, 0.65, ux, uy,
    )
    # Dark steel support columns (2 outer + optional inner pair for wide canopies)
    col_b = buckets["fac_trim_charcoal"]
    col_offsets = (-can_w * 0.42, 0.0, can_w * 0.42) if can_w >= 7.2 else (-can_w * 0.40, can_w * 0.40)
    col_d = can_d - 0.42
    for off in col_offsets:
        px = mx + ux * off + nx * col_d
        py = my + uy * off + ny * col_d
        col_b.add_cylinder(px, py, -0.15, can_z0, 0.16, segs=6)
    return (int(round(mx)), mx, my)


def add_foundation_planters(
    pts_ccw: list[tuple[float, float]],
    osm_id: int,
    entrance_mid: tuple[int, float, float] | None,
    buckets: dict[str, MeshBucket],
) -> None:
    """Add low terracotta/concrete foundation planter ledges with lush shrubs & flower clusters."""
    planter_b = buckets["fac_planter_terracotta"] if (id_hash(osm_id, 97) % 2 == 0) else buckets["fac_cornice_concrete"]
    shrub_g = buckets["fac_shrub_green"]
    shrub_y = buckets["fac_shrub_yellow"]
    flw_c = buckets["fac_flower_crimson"]
    flw_m = buckets["fac_flower_magenta"]
    accent_pool = (shrub_y, flw_c, flw_m)

    n = len(pts_ccw)
    placed_edges = 0
    for i in range(n):
        if placed_edges >= 3:
            break
        p0 = pts_ccw[i]
        p1 = pts_ccw[(i + 1) % n]
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        elen = math.hypot(dx, dy)
        if elen < 9.0:
            continue
        mx, my = 0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1])
        # Avoid blocking the entrance porte-cochere
        if entrance_mid is not None and math.hypot(mx - entrance_mid[1], my - entrance_mid[2]) < 6.5:
            continue
        ux, uy = dx / elen, dy / elen
        nx, ny = uy, -ux
        pw = min(elen - 2.6, 10.5)
        pd = 0.92
        pcx = mx + nx * (pd * 0.5 + 0.16)
        pcy = my + ny * (pd * 0.5 + 0.16)
        planter_b.add_box(pcx, pcy, -0.15, 0.52, pw * 0.5, pd * 0.5, ux, uy)

        n_mounds = max(2, int(pw // 1.7))
        step = (pw - 0.8) / max(1, n_mounds)
        for k in range(n_mounds):
            s = -0.5 * (pw - 0.8) + (k + 0.5) * step
            sx = pcx + ux * s
            sy = pcy + uy * s
            h_var = 0.42 + ((id_hash(osm_id + i * 13 + k, 101)) % 5) * 0.06
            shrub_g.add_shrub_mound(sx, sy, 0.48, 0.62, 0.42, h_var)
            if (k + i) % 2 == 0:
                ab = accent_pool[(id_hash(osm_id + k, 107)) % 3]
                ab.add_shrub_mound(sx + nx * 0.10, sy + ny * 0.10, 0.66, 0.30, 0.24, 0.26)
        placed_edges += 1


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
    h += (id_hash(osm_id, 53) % 7) * 0.014
    style = FACULTY_STYLES[faculty_key]
    name = (tags.get("name") or "").upper()
    is_small = is_small_campus_pavilion(tags, area)
    is_mosque = "MUSHOLA" in name or "MUSALA" in name or "MASJID" in name
    is_sport = "SPORT CENTER" in name or "GELANGGANG OLAHRAGA" in name

    wall_b = buckets[f"fac_wall_{style['wall']}"]
    cornice_b = buckets[f"fac_cornice_{style['cornice']}"]
    trim_b = buckets[f"fac_trim_{style['trim']}"]
    fin_b = buckets[f"fac_fin_{style['fin_mat']}"]
    win_b = buckets[f"fac_win_{style['window']}"]
    plinth_b = buckets["fac_plinth"]
    gold_b = buckets["fac_trim_gold"]

    # Choose authentic roof style per faculty & floor count
    roof_type = style["roof_type"]
    roof_mat_key = style["roof_mat"]
    if roof_type == "mixed_ft":
        if levels >= 5:
            roof_type, roof_mat_key = "flat", "concrete"
        else:
            hv = id_hash(osm_id, 31) % 3
            roof_type = "hipped"
            roof_mat_key = "brown" if hv == 0 else ("terracotta" if hv == 1 else "slate")
    elif roof_type == "mixed_fia":
        if levels >= 6:
            roof_type, roof_mat_key = "flat", "concrete"
        else:
            roof_type, roof_mat_key = "hipped", "slate"
    elif roof_type == "mixed_fh":
        if levels >= 6:
            roof_type, roof_mat_key = "flat", "concrete"
        else:
            roof_type, roof_mat_key = "hipped", "brown"
    elif roof_type == "mixed_fapet":
        if levels >= 5:
            roof_type, roof_mat_key = "flat", "concrete"
        else:
            roof_type, roof_mat_key = "hipped", "brown"

    if is_mosque:
        roof_type, roof_mat_key = "hipped", "metal_green"
    elif is_sport:
        roof_type, roof_mat_key = "hipped", "slate"
    elif is_small and roof_type == "flat":
        roof_type, roof_mat_key = "hipped", "brown"

    # Ground-anchored dark charcoal/grey plinth
    plinth_h = 0.52 if (levels >= 2 and not is_small) else 0.25
    plinth_pts = offset_polygon_ccw(pts_ccw, 0.16)
    plinth_b.add_extruded_poly(plinth_pts, -0.25, plinth_h, cap_top=True, cap_bottom=False)

    # Main wall body
    wall_b.add_extruded_poly(pts_ccw, -0.10, h, cap_top=(roof_type == "flat"), cap_bottom=False)

    # Window ribbons, horizontal louvers/cornices, vertical fins
    if not is_small and not is_sport:
        floor_h = (h - 0.65) / max(1, levels)
        has_louvers = bool(style.get("louvers")) and levels >= 4
        for lv in range(levels):
            zf0 = 0.52 + lv * floor_h
            wz0 = zf0 + floor_h * (0.26 if lv == 0 else 0.22)
            wz1 = zf0 + floor_h * 0.78
            if wz1 - wz0 >= 0.80:
                win_b.add_window_ribbon(pts_ccw, wz0, wz1, outset=0.06, corner_margin=0.60, min_edge_len=2.8)
            if lv < levels - 1:
                cz0 = zf0 + floor_h - 0.16
                cz1 = cz0 + 0.30
                cornice_b.add_ring_band(pts_ccw, cz0, cz1, outset=0.14)
            # Crisp horizontal sun-shading louver blade on FH/louvered blocks
            if has_louvers and lv >= 1:
                lz = zf0 + floor_h * 0.56
                cornice_b.add_ring_band(pts_ccw, lz, lz + 0.12, outset=0.22)

        # Vertical architectural fins on ALL 3+ story UB faculties (strong facade relief!)
        if levels >= 3 and area >= 180.0:
            spacing = 4.2 if faculty_key in ("FISIP", "FEB", "FIA") else 4.9
            fin_d = 0.32 if faculty_key in ("FISIP", "FEB") else 0.24
            fin_b.add_vertical_fins(pts_ccw, 0.55, h - 0.55, spacing=spacing, fin_w=0.24, fin_d=fin_d)

        # Special dark glass atrium bay feature on FIA E (12-story terracotta landmark tower)
        if osm_id == 395824790:
            edge = best_edge_facing(pts_ccw, (71.0, -12.0), min_len=8.0)
            if edge is not None:
                mx, my, nx, ny, ux, uy, elen = edge
                bay_w = min(elen * 0.42, 11.5)
                bcx = mx + nx * 0.36
                bcy = my + ny * 0.36
                win_b.add_box(bcx, bcy, 1.0, h - 1.2, bay_w * 0.5, 0.36, ux, uy)
                # Off-white portal frame around atrium bay
                frame_b = buckets["fac_cornice_feb_white"]
                frame_b.add_box(mx - ux * (bay_w * 0.5 + 0.35) + nx * 0.44,
                                my - uy * (bay_w * 0.5 + 0.35) + ny * 0.44,
                                0.5, h - 0.4, 0.35, 0.44, ux, uy)
                frame_b.add_box(mx + ux * (bay_w * 0.5 + 0.35) + nx * 0.44,
                                my + uy * (bay_w * 0.5 + 0.35) + ny * 0.44,
                                0.5, h - 0.4, 0.35, 0.44, ux, uy)
                frame_b.add_box(bcx + nx * 0.12, bcy + ny * 0.12, h - 1.2, h - 0.4, bay_w * 0.5 + 0.7, 0.48, ux, uy)

    elif is_sport:
        win_b.add_window_ribbon(pts_ccw, h * 0.68, h * 0.86, outset=0.07, corner_margin=1.2, min_edge_len=4.0)
        trim_b.add_ring_band(pts_ccw, h * 0.58, h * 0.65, outset=0.18)
    elif is_mosque:
        win_b.add_window_ribbon(pts_ccw, h * 0.36, h * 0.66, outset=0.06, corner_margin=0.55, min_edge_len=2.4)
        trim_b.add_ring_band(pts_ccw, h - 0.36, h, outset=0.16)

    # Roof & crown
    parapet_h = 0.0
    if roof_type == "flat":
        parapet_h = 1.25 if levels >= 6 else (0.95 if levels >= 4 else 0.72)
        band_h = 0.72 if levels >= 5 else 0.48
        trim_b.add_ring_band(pts_ccw, h - band_h, h + 0.18, outset=0.18)
        parapet_b = buckets["fac_cornice_white"] if faculty_key not in ("FIA", "FEB") else buckets["fac_cornice_feb_white"]
        parapet_b.add_parapet_wall(pts_ccw, h, h + parapet_h, thickness=0.60)
        if levels >= 6:
            gold_b.add_ring_band(pts_ccw, h + 0.18, h + 0.32, outset=0.22, bottom_cap=False)
        # Pass 2: Rich safe-bounded rooftop detail pack (penthouses, HVAC chillers, water tanks, solar rows)
        add_rooftop_detail_pack(pts_ccw, h, levels, area, osm_id, trim_b, buckets)
    else:
        roof_b = buckets[f"fac_roof_{roof_mat_key}"]
        trim_b.add_ring_band(pts_ccw, h - 0.38, h + 0.06, outset=0.20)
        _, _, _, hu, hv = oriented_bbox(pts_ccw)
        slope_h = max(1.8, min(hv * 0.46, 5.2 if not is_small else 2.3))
        if is_mosque:
            slope_h = max(2.8, min(hv * 0.65, 5.5))
        ok = roof_b.add_hipped_roof(pts_ccw, h, slope_h, overhang=0.62 if not is_small else 0.45)
        if not ok:
            buckets["fac_roof_concrete"].add_extruded_poly(pts_ccw, h, h + 0.35, cap_top=True)
            parapet_h = 0.72
            trim_b.add_parapet_wall(pts_ccw, h, h + parapet_h, thickness=0.52)

    # Crisp 3D signage on primary faculty building
    add_faculty_sign_if_configured(osm_id, pts_ccw, h, parapet_h, buckets)

    # Pass 2: Ground-level entrance porte-cochere & foundation planter ledges with shrubs/flowers
    if not is_small and not is_mosque:
        ent_mid = add_entrance_porte_cochere(pts_ccw, osm_id, levels, area, trim_b, buckets)
        if area >= 160.0:
            add_foundation_planters(pts_ccw, osm_id, ent_mid, buckets)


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
    h += (id_hash(osm_id, 59) % 7) * 0.012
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
        roof_key = "terracotta" if rm < 5 else ("brown" if rm < 7 else ("slate" if rm < 9 else "concrete"))

    wall_b = buckets[f"ctx_wall_{wall_key}"]
    roof_b = buckets[f"ctx_roof_{roof_key}"]

    wall_b.add_extruded_poly(pts_ccw, -0.15, h, cap_top=(roof_key == "concrete"), cap_bottom=False)

    if levels >= 3 or (area >= 140.0 and h >= 6.8) or subtype in ("hotel", "apartments", "commercial"):
        win_b = buckets["ctx_win_dark"]
        floor_h = (h - 0.5) / max(1, levels)
        for lv in range(levels):
            zf0 = 0.4 + lv * floor_h
            wz0 = zf0 + floor_h * 0.28
            wz1 = zf0 + floor_h * 0.72
            if wz1 - wz0 >= 0.8:
                win_b.add_window_ribbon(pts_ccw, wz0, wz1, outset=0.05, corner_margin=0.65, min_edge_len=3.6)

    if roof_key == "concrete":
        roof_b.add_parapet_wall(pts_ccw, h, h + 0.65, thickness=0.45)
    else:
        _, _, _, hu, hv = oriented_bbox(pts_ccw)
        slope_h = max(1.4, min(hv * 0.44, 3.6 if subtype != "mosque" else 4.8))
        ok = roof_b.add_hipped_roof(pts_ccw, h, slope_h, overhang=0.38)
        if not ok:
            buckets["ctx_roof_concrete"].add_extruded_poly(pts_ccw, h, h + 0.30, cap_top=True)


def build_raised_canopy(pts_ccw: list[tuple[float, float]], buckets: dict[str, MeshBucket], height: float = 5.4) -> None:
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
    col_signs = get_or_create_collection("UB_Signs")
    col_ctx = get_or_create_collection("Context_Buildings")

    buckets: dict[str, MeshBucket] = {
        # UB Faculty Walls
        "fac_wall_white":          MeshBucket("UB_Faculties_Walls_White", palette["ub_white_plaster"]),
        "fac_wall_rektorat_white": MeshBucket("UB_Faculties_Walls_MedicalWhite", palette["rektorat_white"]),
        "fac_wall_cream":          MeshBucket("UB_Faculties_Walls_Cream", palette["ub_cream_plaster"]),
        "fac_wall_warm_grey":      MeshBucket("UB_Faculties_Walls_WarmGrey", palette["ub_warm_grey"]),
        "fac_wall_sandstone":      MeshBucket("UB_Faculties_Walls_Sandstone", palette["bundaran_sandstone"]),
        "fac_wall_fia_terracotta": MeshBucket("UB_Faculties_Walls_FIATerracotta", palette["fia_terracotta"]),
        # Base plinth
        "fac_plinth":              MeshBucket("UB_Faculties_Plinth_Charcoal", palette["feb_charcoal"]),
        # Cornices, louvers & frames
        "fac_cornice_white":       MeshBucket("UB_Faculties_Cornices_White", palette["ub_white_plaster"]),
        "fac_cornice_feb_white":   MeshBucket("UB_Faculties_Cornices_TrimWhite", palette["feb_trim_white"]),
        "fac_cornice_concrete":    MeshBucket("UB_Faculties_Cornices_Concrete", palette["ub_concrete"]),
        # Vertical architectural fins
        "fac_fin_white":           MeshBucket("UB_Faculties_Fins_White", palette["ub_white_plaster"]),
        "fac_fin_feb_white":       MeshBucket("UB_Faculties_Fins_TrimWhite", palette["feb_trim_white"]),
        "fac_fin_concrete":        MeshBucket("UB_Faculties_Fins_Concrete", palette["ub_concrete"]),
        "fac_fin_feb_terracotta":  MeshBucket("UB_Faculties_Fins_FEBTerracotta", palette["feb_terracotta"]),
        "fac_fin_fisip_orange":    MeshBucket("UB_Faculties_Fins_FISIPOrange", palette["fisip_orange"]),
        # Crown trim bands
        "fac_trim_charcoal":       MeshBucket("UB_Faculties_Trim_Charcoal", palette["feb_charcoal"]),
        "fac_trim_navy":           MeshBucket("UB_Faculties_Trim_Navy", palette["ub_navy"]),
        "fac_trim_terracotta":     MeshBucket("UB_Faculties_Trim_Terracotta", palette["feb_terracotta"]),
        "fac_trim_brown":          MeshBucket("UB_Faculties_Trim_Brown", palette["rektorat_roof_brown"]),
        "fac_trim_gold":           MeshBucket("UB_Faculties_Trim_Gold", palette["sign_gold_3d"]),
        # Realistic dark reflective windows (NO bright blue boxes!)
        "fac_win_glass_dark":      MeshBucket("UB_Faculties_Windows_RealisticDark", palette["glass_realistic_dark"]),
        "fac_win_filkom_glass":    MeshBucket("UB_Faculties_Windows_CharcoalGlass", palette["filkom_glass_dark"]),
        # Roofs
        "fac_roof_terracotta":     MeshBucket("UB_Faculties_Roofs_Terracotta", palette["ub_roof_terracotta"]),
        "fac_roof_brown":          MeshBucket("UB_Faculties_Roofs_DarkBrown", palette["rektorat_roof_brown"]),
        "fac_roof_slate":          MeshBucket("UB_Faculties_Roofs_Slate", palette["ub_roof_slate"]),
        "fac_roof_metal_green":    MeshBucket("UB_Faculties_Roofs_MetalGreen", palette["ub_roof_metal_green"]),
        "fac_roof_concrete":       MeshBucket("UB_Faculties_Roofs_Concrete", palette["ub_concrete"]),
        # Rooftop & ground ornaments (Pass 2)
        "fac_hvac":                MeshBucket("UB_Faculties_Rooftop_HVAC", palette["hvac_metal"]),
        "fac_tank_blue":           MeshBucket("UB_Faculties_Rooftop_WaterTanks", palette["ub_blue_accent"]),
        "fac_solar_panel":         MeshBucket("UB_Faculties_Rooftop_SolarPanels", palette["ub_navy"]),
        "fac_planter_terracotta":  MeshBucket("UB_Faculties_Planters_Terracotta", palette["feb_terracotta"]),
        "fac_shrub_green":         MeshBucket("UB_Faculties_Shrubs_Green", palette["shrub_green_rich"]),
        "fac_shrub_yellow":        MeshBucket("UB_Faculties_Shrubs_Yellow", palette["shrub_yellow_gold"]),
        "fac_flower_crimson":      MeshBucket("UB_Faculties_Flowers_Crimson", palette["flower_crimson"]),
        "fac_flower_magenta":      MeshBucket("UB_Faculties_Flowers_Magenta", palette["flower_magenta"]),
        # 3D Faculty Signage (merged into 4 tiny draw calls!)
        "sign_bg_charcoal":        MeshBucket("UB_Signs_Backing_Charcoal", palette["feb_charcoal"]),
        "sign_bg_navy":            MeshBucket("UB_Signs_Backing_Navy", palette["ub_navy"]),
        "sign_txt_white":          MeshBucket("UB_Signs_Text_White", palette["sign_white_3d"]),
        "sign_txt_gold":           MeshBucket("UB_Signs_Text_Gold", palette["sign_gold_3d"]),
        # Context surrounding Malang neighborhood
        "ctx_wall_white":          MeshBucket("Context_Walls_White", palette["ub_white_plaster"]),
        "ctx_wall_cream":          MeshBucket("Context_Walls_Cream", palette["ub_cream_plaster"]),
        "ctx_wall_warm_grey":      MeshBucket("Context_Walls_WarmGrey", palette["ub_warm_grey"]),
        "ctx_win_dark":            MeshBucket("Context_Windows_RealisticDark", palette["glass_realistic_dark"]),
        "ctx_roof_terracotta":     MeshBucket("Context_Roofs_Terracotta", palette["ub_roof_terracotta"]),
        "ctx_roof_brown":          MeshBucket("Context_Roofs_DarkBrown", palette["rektorat_roof_brown"]),
        "ctx_roof_slate":          MeshBucket("Context_Roofs_Slate", palette["ub_roof_slate"]),
        "ctx_roof_metal_green":    MeshBucket("Context_Roofs_MetalGreen", palette["ub_roof_metal_green"]),
        "ctx_roof_concrete":       MeshBucket("Context_Roofs_Concrete", palette["ub_concrete"]),
    }

    skipped_hero_ways = 0
    skipped_hero_rels = 0
    skipped_extra_ways = 0
    built_faculty = 0
    built_context = 0
    signs_placed = 0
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
            if wid in FACULTY_SIGNS:
                signs_placed += 1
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

    total_visual_verts = 0
    total_visual_tris = 0
    visual_objects: list[bpy.types.Object] = []
    for key, b in buckets.items():
        col = col_signs if key.startswith("sign_") else (col_fac if key.startswith("fac_") else col_ctx)
        obj = b.finalize(col)
        if obj is not None:
            visual_objects.append(obj)
            me = obj.data
            me.calc_loop_triangles()
            total_visual_verts += len(me.vertices)
            total_visual_tris += len(me.loop_triangles)

    blend_path = MODULES_DIR / "ub_buildings.blend"
    save_blend(blend_path)

    glb_buildings = EXPORTS_DIR / "ub-buildings.glb"
    export_glb(glb_buildings, selected_only=False, draco=True, draco_level=6)

    # -----------------------------------------------------------------------
    # 3. Rebuild lightweight collision proxy -> ub-colliders.glb
    # -----------------------------------------------------------------------
    reset_scene()
    col_colliders = get_or_create_collection("Colliders")
    mat_col = make_pbr_material("collider_proxy", (0.85, 0.2, 0.2, 0.35), roughness=0.9)

    b_col_campus = MeshBucket("Collider_Campus", mat_col)
    b_col_context = MeshBucket("Collider_Context", mat_col)

    collider_campus_count = 0
    collider_context_count = 0
    collider_skipped_count = 0
    feb_in_collider = False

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
        if poly_area_abs(pts_ccw) < 4.0:
            continue
        is_campus = (wid in HERO_OSM_WAYS) or (wid in hero_member_ways) or (classify_ub_faculty(tags) is not None)
        ch = 10.0 if is_campus else 6.0
        if wid == 438095296:
            feb_in_collider = True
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

    print("\n================ CAMPUS BUILDINGS SUMMARY (POLISH PASS) ================")
    print(f"Blend saved       : {blend_path} ({blend_path.stat().st_size / 1024:.1f} KB)")
    print(f"Visual GLB        : {glb_buildings} ({glb_buildings.stat().st_size / 1024:.1f} KB / {glb_buildings.stat().st_size / (1024*1024):.3f} MB)")
    print(f"Visual meshes     : {len(visual_objects)}, verts={total_visual_verts}, tris={total_visual_tris}")
    print(f"Skipped hero ways : {skipped_hero_ways} (expected {len(HERO_OSM_WAYS)})")
    print(f"Skipped hero rels : {skipped_hero_rels} (expected {len(HERO_OSM_RELATIONS)})")
    print(f"Skipped extra ways: {skipped_extra_ways} {sorted(EXTRA_SKIP_VISUAL_WAYS)}")
    print(f"3D faculty signs  : {signs_placed} / {len(FACULTY_SIGNS)}")
    print(f"Built UB faculty  : {built_faculty} footprints")
    print(f"Faculty breakdown : {dict(sorted(faculty_breakdown.items()))}")
    print(f"Built context     : {built_context} footprints")
    print(f"Collider GLB      : {glb_colliders} ({glb_colliders.stat().st_size / 1024:.1f} KB / {glb_colliders.stat().st_size / (1024*1024):.3f} MB)")
    print(f"Collider meshes   : {len(collider_objs)}, verts={total_col_verts}, tris={total_col_tris}")
    print(f"Collider campus   : {collider_campus_count} (FEB 438095296 included={feb_in_collider}), context: {collider_context_count}, skipped canopies/gates: {collider_skipped_count}")
    print(f"Boundary walls    : 4 (+/-{bx_half:.0f}m E/W, +/-{by_half:.0f}m N/S)")
    print("========================================================================\n")


if __name__ == "__main__":
    main()
