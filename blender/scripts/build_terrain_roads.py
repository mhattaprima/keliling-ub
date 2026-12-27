"""Build Kampus I Universitas Brawijaya terrain, seamless road network, bridges, walkways, Bundaran, Lapangan promenade & Malang mountain horizon."""
from __future__ import annotations

import math
import sys
from collections import defaultdict
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common_ub import (  # noqa: E402
    EXPORTS_DIR,
    MODULES_DIR,
    clean_polyline,
    ensure_ccw,
    ensure_dirs,
    export_glb,
    get_or_create_collection,
    get_ub_palette,
    latlon_to_blender,
    load_landmarks,
    load_osm,
    make_pbr_material,
    relation_outer_polygons,
    reset_scene,
    save_blend,
)

# ---------------------------------------------------------------------------
# Constants & Ground Bounds
# ---------------------------------------------------------------------------
GROUND_W = 1450.0
GROUND_H = 1250.0
GROUND_CX = 38.0
GROUND_CY = -40.0
GX_MIN = GROUND_CX - GROUND_W * 0.5  # -687.0
GX_MAX = GROUND_CX + GROUND_W * 0.5  #  763.0
GY_MIN = GROUND_CY - GROUND_H * 0.5  # -665.0
GY_MAX = GROUND_CY + GROUND_H * 0.5  #  585.0
CLIP_PAD = 0.5

HORIZON_SIZE = 6000.0
MTN_R_INNER = 2400.0
MTN_R_OUTER = 2900.0

# Exact OSM Landmark IDs
WAY_LAPANGAN_REKTORAT = 395819947
WAY_BUNDARAN_UB = 226021667
WAY_GAPURA_VETERAN = 1189283906
REL_UB_CAMPUS = 18177367

# Bundaran Tugu UB (center from way/226021667; OSM road ring r≈22.1m, Lapangan starts at r≈27.2m)
BUNDARAN_R_OUTER = 25.8
BUNDARAN_R_INNER = 15.5
BUNDARAN_CURB_INNER = 14.3
BUNDARAN_SEGS = 64

# Unified Flat Elevation Stack (zero transverse Z-step seams; full float32 precision via draco=False)
Z_HORIZON = -0.060
Z_GROUND = 0.000
Z_CAMPUS_TINT = 0.010
Z_WATER = 0.020
Z_GREEN = 0.032
Z_GREEN_LIGHT = 0.042
Z_LAPANGAN_GRASS = 0.050
Z_RESIDENTIAL = 0.066
Z_SERVICE = 0.095     # Bundaran ring + ALL service roads at exact identical Z!
Z_SECONDARY = 0.105
Z_PRIMARY = 0.115     # Unified primary + primary_link at exact identical Z!
Z_MARKINGS_DASH = 0.128
Z_MARKINGS_CW = 0.132
Z_LAP_PAVING = 0.138
Z_LAP_ACCENT = 0.144
Z_WALKWAY = 0.156
Z_SIDEWALK = 0.168
Z_CURB = 0.188
Z_UB_CURB = 0.210

ROAD_WIDTHS = {
    "primary": 13.0,
    "secondary": 9.5,
    "service": 6.5,
    "residential": 5.0,
    "walkway": 2.4,
}

GREEN_LEISURE = {"park", "pitch", "garden", "track", "stadium", "playground"}
GREEN_LANDUSE = {"grass", "meadow", "forest", "recreation_ground", "orchard"}
DRIVABLE_CLASSES = {"primary", "primary_link", "secondary", "service", "residential", "living_street"}
WALKWAY_CLASSES = {"footway", "pedestrian", "cycleway", "path", "steps"}

# Central avenue ways for continuous alternating UB blue/yellow curbs
AVENUE_CURB_WAYS = {
    1421404613, 1483479238,  # Jalan Depan Rektorat
    226021668, 305653293,    # North & South Lapangan Rektorat
    234079195, 1037068462,   # Bundaran <-> FEB avenue
    226021662, 232724452,    # Bundaran <-> Gapura Veteran main avenue
    1180354139, 1180354140, 814432754,  # Gapura <-> Jl. Veteran boulevard
}


# ---------------------------------------------------------------------------
# 2D Math & Clipping Helpers
# ---------------------------------------------------------------------------
def _unit_dir(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float] | None:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    if L < 1e-4:
        return None
    return dx / L, dy / L


def _poly_abs_area(p: list[tuple[float, float]]) -> float:
    s = 0.0
    n = len(p)
    for i in range(n):
        x1, y1 = p[i]
        x2, y2 = p[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(0.5 * s)


def clip_segment_aabb(
    p0: tuple[float, float],
    p1: tuple[float, float],
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    x0, y0 = p0
    x1, y1 = p1
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x0 - xmin), (dx, xmax - x0), (-dy, y0 - ymin), (dy, ymax - y0)):
        if abs(p) < 1e-12:
            if q < 0.0:
                return None
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return None
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return None
                if r < t1:
                    t1 = r
    return (x0 + t0 * dx, y0 + t0 * dy), (x0 + t1 * dx, y0 + t1 * dy)


def clip_polyline_aabb(
    pts: list[tuple[float, float]],
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
) -> list[list[tuple[float, float]]]:
    if len(pts) < 2:
        return []
    chains: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    for i in range(len(pts) - 1):
        clipped = clip_segment_aabb(pts[i], pts[i + 1], xmin, xmax, ymin, ymax)
        if clipped is None:
            if len(cur) >= 2:
                chains.append(cur)
            cur = []
            continue
        a, b = clipped
        if not cur:
            cur = [a, b]
        elif math.hypot(a[0] - cur[-1][0], a[1] - cur[-1][1]) < 0.05:
            cur.append(b)
        else:
            if len(cur) >= 2:
                chains.append(cur)
            cur = [a, b]
    if len(cur) >= 2:
        chains.append(cur)
    return [clean_polyline(c, closed=False, min_dist=0.05) for c in chains if len(c) >= 2]


def clip_polygon_aabb(
    pts: list[tuple[float, float]],
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
) -> list[tuple[float, float]]:
    def clip_edge(poly, inside_fn, intersect_fn):
        if not poly:
            return []
        out = []
        prev = poly[-1]
        prev_in = inside_fn(prev)
        for cur in poly:
            cur_in = inside_fn(cur)
            if cur_in:
                if not prev_in:
                    out.append(intersect_fn(prev, cur))
                out.append(cur)
            elif prev_in:
                out.append(intersect_fn(prev, cur))
            prev, prev_in = cur, cur_in
        return out

    def ix_x(a, b, x):
        t = (x - a[0]) / (b[0] - a[0]) if abs(b[0] - a[0]) > 1e-12 else 0.0
        return (x, a[1] + t * (b[1] - a[1]))

    def ix_y(a, b, y):
        t = (y - a[1]) / (b[1] - a[1]) if abs(b[1] - a[1]) > 1e-12 else 0.0
        return (a[0] + t * (b[0] - a[0]), y)

    poly = list(pts)
    poly = clip_edge(poly, lambda p: p[0] >= xmin, lambda a, b: ix_x(a, b, xmin))
    poly = clip_edge(poly, lambda p: p[0] <= xmax, lambda a, b: ix_x(a, b, xmax))
    poly = clip_edge(poly, lambda p: p[1] >= ymin, lambda a, b: ix_y(a, b, ymin))
    poly = clip_edge(poly, lambda p: p[1] <= ymax, lambda a, b: ix_y(a, b, ymax))
    return clean_polyline(poly, closed=True, min_dist=0.05)


def closest_point_on_segment(
    px: float,
    py: float,
    a: tuple[float, float],
    b: tuple[float, float],
) -> tuple[float, float, float, float, tuple[float, float]]:
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 < 1e-8:
        return a[0], a[1], math.hypot(px - a[0], py - a[1]), 0.0, (1.0, 0.0)
    t = max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / l2))
    cx, cy = a[0] + t * dx, a[1] + t * dy
    L = math.sqrt(l2)
    return cx, cy, math.hypot(px - cx, py - cy), t, (dx / L, dy / L)


def _seg_intersect_2d(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> tuple[float, float] | None:
    x1, y1 = a
    x2, y2 = b
    x3, y3 = c
    x4, y4 = d
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / den
    if 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0:
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    return None


def _seg_seg_dist_2d(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> float:
    if _seg_intersect_2d(a, b, c, d) is not None:
        return 0.0
    return min(
        closest_point_on_segment(a[0], a[1], c, d)[2],
        closest_point_on_segment(b[0], b[1], c, d)[2],
        closest_point_on_segment(c[0], c[1], a, b)[2],
        closest_point_on_segment(d[0], d[1], a, b)[2],
    )


def offset_closed_polygon(pts: list[tuple[float, float]], offset: float) -> list[tuple[float, float]]:
    pts = ensure_ccw(clean_polyline(pts, closed=True, min_dist=0.1))
    n = len(pts)
    if n < 3:
        return pts
    out = []
    for i in range(n):
        d0 = _unit_dir(pts[(i - 1) % n], pts[i])
        d1 = _unit_dir(pts[i], pts[(i + 1) % n])
        if d0 is None or d1 is None:
            out.append(pts[i])
            continue
        n0 = (d0[1], -d0[0])
        n1 = (d1[1], -d1[0])
        bx, by = n0[0] + n1[0], n0[1] + n1[1]
        bl = math.hypot(bx, by)
        if bl < 1e-4:
            out.append((pts[i][0] + n0[0] * offset, pts[i][1] + n0[1] * offset))
        else:
            bx, by = bx / bl, by / bl
            denom = max(bx * n0[0] + by * n0[1], 0.35)
            ml = max(-abs(offset) * 1.6, min(abs(offset) * 1.6, offset / denom))
            out.append((pts[i][0] + bx * ml, pts[i][1] + by * ml))
    return out


def offset_open_polyline(pts: list[tuple[float, float]], offset_right: float) -> list[tuple[float, float]]:
    pts = clean_polyline(pts, closed=False, min_dist=0.08)
    n = len(pts)
    if n < 2:
        return pts
    out = []
    for i in range(n):
        if i == 0:
            d = _unit_dir(pts[0], pts[1])
            if d is None:
                return []
            out.append((pts[0][0] + d[1] * offset_right, pts[0][1] - d[0] * offset_right))
        elif i == n - 1:
            d = _unit_dir(pts[-2], pts[-1])
            if d is None:
                return []
            out.append((pts[-1][0] + d[1] * offset_right, pts[-1][1] - d[0] * offset_right))
        else:
            d0 = _unit_dir(pts[i - 1], pts[i])
            d1 = _unit_dir(pts[i], pts[i + 1])
            if d0 is None or d1 is None:
                out.append(pts[i])
                continue
            n0 = (d0[1], -d0[0])
            n1 = (d1[1], -d1[0])
            bx, by = n0[0] + n1[0], n0[1] + n1[1]
            bl = math.hypot(bx, by)
            if bl < 1e-4:
                out.append((pts[i][0] + n0[0] * offset_right, pts[i][1] + n0[1] * offset_right))
            else:
                bx, by = bx / bl, by / bl
                denom = max(bx * n0[0] + by * n0[1], 0.45)
                ml = max(-abs(offset_right) * 1.45, min(abs(offset_right) * 1.45, offset_right / denom))
                out.append((pts[i][0] + bx * ml, pts[i][1] + by * ml))
    return out


# ---------------------------------------------------------------------------
# Mesh Building Helpers
# ---------------------------------------------------------------------------
def _safe_face(bm: bmesh.types.BMesh, verts) -> None:
    if len(verts) < 3:
        return
    try:
        bm.faces.new(verts)
    except ValueError:
        pass


def add_polygon_to_bm(
    bm: bmesh.types.BMesh,
    outer_pts: list[tuple[float, float]],
    z: float,
    holes: list[list[tuple[float, float]]] | None = None,
) -> int:
    outer = ensure_ccw(clean_polyline(outer_pts, closed=True, min_dist=0.05))
    if len(outer) < 3:
        return 0
    contours = [[Vector((x, y, 0.0)) for (x, y) in outer]]
    all_pts = list(outer)
    if holes:
        for h in holes:
            hc = list(reversed(ensure_ccw(clean_polyline(h, closed=True, min_dist=0.05))))
            if len(hc) >= 3:
                contours.append([Vector((x, y, 0.0)) for (x, y) in hc])
                all_pts.extend(hc)

    tris = tessellate_polygon(contours)
    if not tris:
        return 0
    verts = [bm.verts.new((p[0], p[1], z)) for p in all_pts]
    added = 0
    for i0, i1, i2 in tris:
        if i0 == i1 or i1 == i2 or i2 == i0:
            continue
        p0, p1, p2 = all_pts[i0], all_pts[i1], all_pts[i2]
        cross = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0])
        if abs(cross) < 1e-6:
            continue
        _safe_face(bm, (verts[i0], verts[i1], verts[i2]) if cross > 0 else (verts[i0], verts[i2], verts[i1]))
        added += 1
    return added


def add_extruded_polygon_to_bm(
    bm: bmesh.types.BMesh,
    outer_pts: list[tuple[float, float]],
    z_base: float,
    z_top: float,
) -> None:
    pts = ensure_ccw(clean_polyline(outer_pts, closed=True, min_dist=0.05))
    if len(pts) < 3:
        return
    add_polygon_to_bm(bm, pts, z_top)
    n = len(pts)
    bv = [bm.verts.new((x, y, z_base)) for (x, y) in pts]
    tv = [bm.verts.new((x, y, z_top)) for (x, y) in pts]
    for i in range(n):
        j = (i + 1) % n
        _safe_face(bm, (bv[i], bv[j], tv[j], tv[i]))


def add_ring_to_bm(
    bm: bmesh.types.BMesh,
    cx: float,
    cy: float,
    r_inner: float,
    r_outer: float,
    z_top: float,
    segs: int = 64,
    z_bottom: float | None = None,
    cap_top: bool = True,
) -> None:
    top_in = []
    top_out = []
    for i in range(segs):
        a = (2.0 * math.pi * i) / segs
        ca, sa = math.cos(a), math.sin(a)
        top_in.append(bm.verts.new((cx + ca * r_inner, cy + sa * r_inner, z_top)))
        top_out.append(bm.verts.new((cx + ca * r_outer, cy + sa * r_outer, z_top)))
    if cap_top:
        for i in range(segs):
            j = (i + 1) % segs
            _safe_face(bm, (top_in[i], top_out[i], top_out[j], top_in[j]))
    if z_bottom is not None and z_bottom < z_top:
        bot_in = []
        bot_out = []
        for i in range(segs):
            a = (2.0 * math.pi * i) / segs
            ca, sa = math.cos(a), math.sin(a)
            bot_in.append(bm.verts.new((cx + ca * r_inner, cy + sa * r_inner, z_bottom)))
            bot_out.append(bm.verts.new((cx + ca * r_outer, cy + sa * r_outer, z_bottom)))
        for i in range(segs):
            j = (i + 1) % segs
            _safe_face(bm, (bot_out[i], bot_out[j], top_out[j], top_out[i]))
            _safe_face(bm, (bot_in[j], bot_in[i], top_in[i], top_in[j]))


def add_disc_to_bm(
    bm: bmesh.types.BMesh,
    cx: float,
    cy: float,
    radius: float,
    z_top: float,
    segs: int = 48,
    z_bottom: float | None = None,
) -> None:
    center = bm.verts.new((cx, cy, z_top))
    ring = [
        bm.verts.new((cx + math.cos(2.0 * math.pi * i / segs) * radius,
                      cy + math.sin(2.0 * math.pi * i / segs) * radius, z_top))
        for i in range(segs)
    ]
    for i in range(segs):
        j = (i + 1) % segs
        _safe_face(bm, (center, ring[i], ring[j]))
    if z_bottom is not None and z_bottom < z_top:
        bot = [
            bm.verts.new((cx + math.cos(2.0 * math.pi * i / segs) * radius,
                          cy + math.sin(2.0 * math.pi * i / segs) * radius, z_bottom))
            for i in range(segs)
        ]
        for i in range(segs):
            j = (i + 1) % segs
            _safe_face(bm, (bot[i], bot[j], ring[j], ring[i]))


def add_rect_oriented_to_bm(
    bm: bmesh.types.BMesh,
    cx: float,
    cy: float,
    dir_xy: tuple[float, float],
    length: float,
    width: float,
    z: float,
) -> None:
    tx, ty = dir_xy
    nx, ny = -ty, tx
    hl, hw = length * 0.5, width * 0.5
    v0 = bm.verts.new((cx - tx * hl - nx * hw, cy - ty * hl - ny * hw, z))
    v1 = bm.verts.new((cx + tx * hl - nx * hw, cy + ty * hl - ny * hw, z))
    v2 = bm.verts.new((cx + tx * hl + nx * hw, cy + ty * hl + ny * hw, z))
    v3 = bm.verts.new((cx - tx * hl + nx * hw, cy - ty * hl + ny * hw, z))
    _safe_face(bm, (v0, v1, v2, v3))


def add_extruded_box_oriented_to_bm(
    bm: bmesh.types.BMesh,
    cx: float,
    cy: float,
    dir_xy: tuple[float, float],
    length: float,
    width: float,
    z_base: float,
    z_top: float,
) -> None:
    tx, ty = dir_xy
    nx, ny = -ty, tx
    hl, hw = length * 0.5, width * 0.5
    corners = [
        (cx - tx * hl - nx * hw, cy - ty * hl - ny * hw),
        (cx + tx * hl - nx * hw, cy + ty * hl - ny * hw),
        (cx + tx * hl + nx * hw, cy + ty * hl + ny * hw),
        (cx - tx * hl + nx * hw, cy - ty * hl + ny * hw),
    ]
    bv = [bm.verts.new((x, y, z_base)) for (x, y) in corners]
    tv = [bm.verts.new((x, y, z_top)) for (x, y) in corners]
    _safe_face(bm, (tv[0], tv[1], tv[2], tv[3]))
    for i in range(4):
        j = (i + 1) % 4
        _safe_face(bm, (bv[i], bv[j], tv[j], tv[i]))


def add_ribbon_to_bm(
    bm: bmesh.types.BMesh,
    pts: list[tuple[float, float]],
    width: float,
    z: float,
    cap_start: bool = False,
    cap_end: bool = False,
    max_arc_step_deg: float = 28.0,
    closed: bool = False,
) -> None:
    """Build a continuous non-overlapping miter/arc-joint ribbon mesh facing +Z."""
    pts = clean_polyline(pts, closed=closed, min_dist=0.05)
    n_pts = len(pts)
    if n_pts < (3 if closed else 2):
        return
    hw = width * 0.5
    seg_count = n_pts if closed else n_pts - 1
    seg_dirs: list[tuple[float, float]] = []
    for i in range(seg_count):
        d = _unit_dir(pts[i], pts[(i + 1) % n_pts])
        if d is None:
            return
        seg_dirs.append(d)

    def left_norm(d: tuple[float, float]) -> tuple[float, float]:
        return (-d[1], d[0])

    def add_arc_fan(cx, cy, v_start, v_end, ang_start, ang_end, ccw):
        delta = ang_end - ang_start
        if not math.isfinite(delta) or abs(delta) < 1e-5:
            return
        if ccw:
            delta = delta % (2.0 * math.pi)
            if delta < 1e-5:
                return
        else:
            delta = -((-delta) % (2.0 * math.pi))
            if abs(delta) < 1e-5:
                return
        if abs(delta) > math.pi * 1.99:
            return
        vc = bm.verts.new((cx, cy, z))
        steps = max(1, int(math.ceil(abs(math.degrees(delta)) / max_arc_step_deg)))
        prev = v_start
        for s in range(1, steps):
            a = ang_start + delta * (s / steps)
            cur = bm.verts.new((cx + math.cos(a) * hw, cy + math.sin(a) * hw, z))
            _safe_face(bm, (vc, prev, cur) if ccw else (vc, cur, prev))
            prev = cur
        _safe_face(bm, (vc, prev, v_end) if ccw else (vc, v_end, prev))

    def make_v(pt, off):
        return bm.verts.new((pt[0] + off[0], pt[1] + off[1], z))

    seg_sl = [None] * seg_count
    seg_sr = [None] * seg_count
    seg_el = [None] * seg_count
    seg_er = [None] * seg_count
    joint_arcs = []

    if not closed:
        nl0 = left_norm(seg_dirs[0])
        seg_sl[0] = make_v(pts[0], (nl0[0] * hw, nl0[1] * hw))
        seg_sr[0] = make_v(pts[0], (-nl0[0] * hw, -nl0[1] * hw))
        nll = left_norm(seg_dirs[-1])
        seg_el[-1] = make_v(pts[-1], (nll[0] * hw, nll[1] * hw))
        seg_er[-1] = make_v(pts[-1], (-nll[0] * hw, -nll[1] * hw))

    corner_indices = range(n_pts) if closed else range(1, n_pts - 1)
    for idx in corner_indices:
        ps = (idx - 1) % seg_count
        ns = idx % seg_count
        d0, d1 = seg_dirs[ps], seg_dirs[ns]
        nl0, nl1 = left_norm(d0), left_norm(d1)
        px, py = pts[idx]
        cross = d0[0] * d1[1] - d0[1] * d1[0]
        dot = d0[0] * d1[0] + d0[1] * d1[1]

        if abs(cross) < 0.03 and dot > 0.0:
            avg_l = (nl0[0] + nl1[0], nl0[1] + nl1[1])
            al = math.hypot(*avg_l) or 1.0
            scale = hw / al
            vl = bm.verts.new((px + avg_l[0] * scale, py + avg_l[1] * scale, z))
            vr = bm.verts.new((px - avg_l[0] * scale, py - avg_l[1] * scale, z))
            seg_el[ps] = seg_sl[ns] = vl
            seg_er[ps] = seg_sr[ns] = vr
            continue

        if dot < -0.92:
            seg_el[ps] = make_v((px, py), (nl0[0] * hw, nl0[1] * hw))
            seg_er[ps] = make_v((px, py), (-nl0[0] * hw, -nl0[1] * hw))
            seg_sl[ns] = make_v((px, py), (nl1[0] * hw, nl1[1] * hw))
            seg_sr[ns] = make_v((px, py), (-nl1[0] * hw, -nl1[1] * hw))
            joint_arcs.append((px, py, seg_er[ps], seg_el[ps],
                               math.atan2(-nl0[1], -nl0[0]), math.atan2(nl0[1], nl0[0]), True))
            continue

        bx, by = nl0[0] + nl1[0], nl0[1] + nl1[1]
        bl = math.hypot(bx, by)
        if bl > 1e-4:
            bx, by = bx / bl, by / bl
            denom = bx * nl0[0] + by * nl0[1]
            miter_len = min(hw / max(denom, 0.40), hw * 1.35)
        else:
            bx, by = nl0
            miter_len = hw

        if cross > 0:
            vl_in = bm.verts.new((px + bx * miter_len, py + by * miter_len, z))
            seg_el[ps] = seg_sl[ns] = vl_in
            vr0 = make_v((px, py), (-nl0[0] * hw, -nl0[1] * hw))
            vr1 = make_v((px, py), (-nl1[0] * hw, -nl1[1] * hw))
            seg_er[ps] = vr0
            seg_sr[ns] = vr1
            joint_arcs.append((px, py, vr0, vr1,
                               math.atan2(-nl0[1], -nl0[0]), math.atan2(-nl1[1], -nl1[0]), True))
        else:
            vr_in = bm.verts.new((px - bx * miter_len, py - by * miter_len, z))
            seg_er[ps] = seg_sr[ns] = vr_in
            vl0 = make_v((px, py), (nl0[0] * hw, nl0[1] * hw))
            vl1 = make_v((px, py), (nl1[0] * hw, nl1[1] * hw))
            seg_el[ps] = vl0
            seg_sl[ns] = vl1
            joint_arcs.append((px, py, vl1, vl0,
                               math.atan2(nl1[1], nl1[0]), math.atan2(nl0[1], nl0[0]), True))

    for i in range(seg_count):
        if None in (seg_sr[i], seg_er[i], seg_el[i], seg_sl[i]):
            continue
        _safe_face(bm, (seg_sr[i], seg_er[i], seg_el[i], seg_sl[i]))

    for cx, cy, va, vb, aa, ab, ccw in joint_arcs:
        add_arc_fan(cx, cy, va, vb, aa, ab, ccw)

    if not closed and cap_start:
        nl0 = left_norm(seg_dirs[0])
        add_arc_fan(pts[0][0], pts[0][1], seg_sl[0], seg_sr[0],
                    math.atan2(nl0[1], nl0[0]), math.atan2(-nl0[1], -nl0[0]), True)
    if not closed and cap_end:
        nll = left_norm(seg_dirs[-1])
        add_arc_fan(pts[-1][0], pts[-1][1], seg_er[-1], seg_el[-1],
                    math.atan2(-nll[1], -nll[0]), math.atan2(nll[1], nll[0]), True)


def add_extruded_ribbon_to_bm(
    bm: bmesh.types.BMesh,
    pts: list[tuple[float, float]],
    width: float,
    z_base: float,
    z_top: float,
) -> None:
    pts = clean_polyline(pts, closed=False, min_dist=0.08)
    if len(pts) < 2:
        return
    hw = width * 0.5
    left_pts = offset_open_polyline(pts, -hw)
    right_pts = offset_open_polyline(pts, hw)
    if len(left_pts) != len(pts) or len(right_pts) != len(pts):
        return
    n = len(pts)
    tl = [bm.verts.new((p[0], p[1], z_top)) for p in left_pts]
    tr = [bm.verts.new((p[0], p[1], z_top)) for p in right_pts]
    bl = [bm.verts.new((p[0], p[1], z_base)) for p in left_pts]
    br = [bm.verts.new((p[0], p[1], z_base)) for p in right_pts]
    for i in range(n - 1):
        _safe_face(bm, (tr[i], tr[i + 1], tl[i + 1], tl[i]))
        _safe_face(bm, (br[i], br[i + 1], tr[i + 1], tr[i]))
        _safe_face(bm, (bl[i + 1], bl[i], tl[i], tl[i + 1]))
    _safe_face(bm, (bl[0], br[0], tr[0], tl[0]))
    _safe_face(bm, (br[-1], bl[-1], tl[-1], tr[-1]))


def merge_degree2_chains(way_nid_lists: list[list[int]]) -> list[list[int]]:
    closed_chains: list[list[int]] = []
    open_chains: list[list[int]] = []
    for nids in way_nid_lists:
        if len(nids) < 2:
            continue
        if len(nids) >= 4 and nids[0] == nids[-1]:
            closed_chains.append(list(nids))
        else:
            open_chains.append(list(nids))

    node_count: dict[int, int] = defaultdict(int)
    for nids in closed_chains:
        for nid in nids[:-1]:
            node_count[nid] += 1
    for nids in open_chains:
        for nid in nids:
            node_count[nid] += 1

    active: dict[int, list[int]] = {i: c for i, c in enumerate(open_chains)}
    end_index: dict[int, list[int]] = defaultdict(list)
    for i, c in active.items():
        end_index[c[0]].append(i)
        end_index[c[-1]].append(i)

    merge_nodes = [nid for nid, cnt in node_count.items() if cnt == 2 and len(end_index.get(nid, ())) == 2]
    for nid in merge_nodes:
        cids = [cid for cid in end_index.get(nid, ()) if cid in active]
        if len(cids) != 2 or cids[0] == cids[1]:
            continue
        id_a, id_b = cids
        a, b = active[id_a], active[id_b]
        if a[-1] == nid and b[0] == nid:
            merged = a + b[1:]
        elif a[-1] == nid and b[-1] == nid:
            merged = a + list(reversed(b[:-1]))
        elif a[0] == nid and b[0] == nid:
            merged = list(reversed(a)) + b[1:]
        elif a[0] == nid and b[-1] == nid:
            merged = b + a[1:]
        else:
            continue
        del active[id_a]
        del active[id_b]
        active[id_a] = merged
        for ep in (merged[0], merged[-1]):
            if id_b in end_index[ep]:
                end_index[ep].remove(id_b)
            if id_a not in end_index[ep]:
                end_index[ep].append(id_a)
    return closed_chains + list(active.values())


def graph_color_ribbons(
    chains_pts: list[list[tuple[float, float]]],
    width: float,
    margin: float = 0.25,
) -> tuple[list[int], int]:
    n = len(chains_pts)
    if n == 0:
        return [], 0
    pad = width + margin
    bboxes = []
    for pts in chains_pts:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        bboxes.append((min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad))

    adj: list[set[int]] = [set() for _ in range(n)]
    for i in range(n):
        bxi0, bxi1, byi0, byi1 = bboxes[i]
        pi = chains_pts[i]
        for j in range(i + 1, n):
            bxj0, bxj1, byj0, byj1 = bboxes[j]
            if bxi1 < bxj0 or bxj1 < bxi0 or byi1 < byj0 or byj1 < byi0:
                continue
            pj = chains_pts[j]
            hit = False
            for si in range(len(pi) - 1):
                a, b = pi[si], pi[si + 1]
                for sj in range(len(pj) - 1):
                    c, d = pj[sj], pj[sj + 1]
                    if _seg_seg_dist_2d(a, b, c, d) < pad:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                adj[i].add(j)
                adj[j].add(i)

    order = sorted(range(n), key=lambda k: -len(adj[k]))
    colors = [-1] * n
    max_color = -1
    for i in order:
        used = {colors[nb] for nb in adj[i] if colors[nb] >= 0}
        c = 0
        while c in used:
            c += 1
        colors[i] = c
        if c > max_color:
            max_color = c
    return colors, max_color + 1


# ---------------------------------------------------------------------------
# Unified Flat-Z Road Tier with Trimmed Junction Hubs & Smooth Flared Fillets
# ---------------------------------------------------------------------------
def build_flat_road_tier(
    bm: bmesh.types.BMesh,
    nid_lists: list[list[int]],
    nodes: dict[int, tuple[float, float]],
    width: float,
    z: float,
    higher_tier_trim: dict[int, float] | None = None,
    bundaran_center: tuple[float, float] | None = None,
    bundaran_r_outer: float = BUNDARAN_R_OUTER,
    clip_box: tuple[float, float, float, float] | None = None,
    label: str = "",
) -> tuple[list[tuple[list[tuple[float, float]], bool]], list[tuple[float, float]], int]:
    """
    Build a road tier on ONE SINGLE FLAT Z plane:
    - Splits chains at degree >= 3 junction nodes so every junction is cleanly resolved.
    - Trims incoming edges back from T/X/Y intersections and builds a single star-convex
      flat Junction Hub Polygon with smooth curved corner fillets (ZERO overlapping Z-fight caps!).
    - Trims approaches cleanly into Bundaran Tugu UB ring with smooth flared fillets.
    - Round end-caps ONLY on true degree == 1 dead-ends.
    """
    hw = width * 0.5
    merged = merge_degree2_chains(nid_lists)

    # Count full topology degree across ALL nodes in this tier
    node_deg: dict[int, int] = defaultdict(int)
    for ch in merged:
        seq = ch[:-1] if len(ch) >= 4 and ch[0] == ch[-1] else ch
        for nid in seq:
            node_deg[nid] += 1

    # Split any chain passing through a degree >= 3 interior junction node
    split_chains: list[tuple[list[int], bool]] = []
    for ch in merged:
        is_closed = len(ch) >= 4 and ch[0] == ch[-1]
        if is_closed:
            # If a closed ring has no junctions, keep closed; else break at junctions
            junc_idxs = [i for i in range(len(ch) - 1) if node_deg[ch[i]] >= 2 and ch[i] != ch[0]]
            if node_deg[ch[0]] >= 2 or junc_idxs:
                pts_nid = ch[:-1]
                start_i = next((i for i, nid in enumerate(pts_nid) if node_deg[nid] >= 2), 0)
                rot = pts_nid[start_i:] + pts_nid[:start_i] + [pts_nid[start_i]]
                cur = [rot[0]]
                for nid in rot[1:-1]:
                    cur.append(nid)
                    if node_deg[nid] >= 2:
                        split_chains.append((cur, False))
                        cur = [nid]
                cur.append(rot[-1])
                split_chains.append((cur, False))
            else:
                split_chains.append((ch, True))
        else:
            cur = [ch[0]]
            for nid in ch[1:-1]:
                cur.append(nid)
                if node_deg[nid] >= 3:
                    split_chains.append((cur, False))
                    cur = [nid]
            cur.append(ch[-1])
            split_chains.append((cur, False))

    # Recompute endpoint incidence map for building flat Junction Hubs
    # Entry: (chain_idx, is_end, outward_unit_dir, edge_len)
    junction_rays: dict[int, list[tuple[int, bool, tuple[float, float], float]]] = defaultdict(list)
    chain_pts: list[list[tuple[float, float]]] = []
    chain_closed: list[bool] = []

    for ci, (nids, is_cl) in enumerate(split_chains):
        pts = [latlon_to_blender(*nodes[nid]) for nid in nids if nid in nodes]
        pts = clean_polyline(pts, closed=is_cl, min_dist=0.05)
        chain_pts.append(pts)
        chain_closed.append(is_cl)
        if is_cl or len(pts) < 2:
            continue
        d_start = _unit_dir(pts[0], pts[1])
        if d_start is not None:
            junction_rays[nids[0]].append((ci, False, d_start, math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])))
        d_end = _unit_dir(pts[-1], pts[-2])
        if d_end is not None:
            junction_rays[nids[-1]].append((ci, True, d_end, math.hypot(pts[-2][0] - pts[-1][0], pts[-2][1] - pts[-1][1])))

    # Compute trim distance at each chain start & end
    trim_start = [0.0] * len(split_chains)
    trim_end = [0.0] * len(split_chains)
    hub_nodes: list[tuple[int, list[tuple[int, bool, tuple[float, float], float, float]]]] = []

    for nid, rays in junction_rays.items():
        if len(rays) < 2:
            # Check cross-tier trim (lower tier meeting higher tier cleanly at road edge)
            if higher_tier_trim and nid in higher_tier_trim:
                ci, is_end, _, elen = rays[0]
                t_val = min(higher_tier_trim[nid], elen * 0.42)
                if is_end:
                    trim_end[ci] = max(trim_end[ci], t_val)
                else:
                    trim_start[ci] = max(trim_start[ci], t_val)
            continue

        # Sort rays CCW by angle
        rays_sorted = sorted(rays, key=lambda r: math.atan2(r[2][1], r[2][0]))
        k = len(rays_sorted)
        angles = [math.atan2(r[2][1], r[2][0]) for r in rays_sorted]
        ray_trims: list[tuple[int, bool, tuple[float, float], float, float]] = []
        for idx, (ci, is_end, d, elen) in enumerate(rays_sorted):
            a_prev = angles[(idx - 1) % k]
            a_next = angles[(idx + 1) % k]
            gap_prev = (angles[idx] - a_prev) % (2.0 * math.pi)
            gap_next = (a_next - angles[idx]) % (2.0 * math.pi)
            t_prev = hw / max(math.tan(min(gap_prev, math.pi * 0.92) * 0.5), 0.35)
            t_next = hw / max(math.tan(min(gap_next, math.pi * 0.92) * 0.5), 0.35)
            t_req = max(hw * 0.95, min(max(t_prev, t_next), hw * 2.0))
            t_req = min(t_req, elen * 0.42)
            if is_end:
                trim_end[ci] = max(trim_end[ci], t_req)
            else:
                trim_start[ci] = max(trim_start[ci], t_req)
            ray_trims.append((ci, is_end, d, elen, t_req))
        hub_nodes.append((nid, ray_trims))

    # Build star-convex flat Junction Hub Polygons with smooth curved corner fillets
    hub_count = 0
    hub_centers: list[tuple[float, float]] = []
    for nid, rays in hub_nodes:
        if nid not in nodes:
            continue
        px, py = latlon_to_blender(*nodes[nid])
        if clip_box and not (clip_box[0] <= px <= clip_box[1] and clip_box[2] <= py <= clip_box[3]):
            continue
        if bundaran_center and math.hypot(px - bundaran_center[0], py - bundaran_center[1]) < bundaran_r_outer - 0.5:
            continue
        vc = bm.verts.new((px, py, z))
        k = len(rays)
        mouth_verts: list[tuple[bmesh.types.BMVert, bmesh.types.BMVert, tuple[float, float], tuple[float, float], float]] = []
        for ci, is_end, d, _, t_req in rays:
            dx, dy = d
            qx, qy = px + dx * t_req, py + dy * t_req
            rx, ry = qx + dy * hw, qy - dx * hw
            lx, ly = qx - dy * hw, qy + dx * hw
            vr = bm.verts.new((rx, ry, z))
            vl = bm.verts.new((lx, ly, z))
            ang = math.atan2(dy, dx)
            mouth_verts.append((vr, vl, (rx, ry), (lx, ly), ang))
            # Road mouth triangle (CCW facing +Z: vc -> R -> L)
            _safe_face(bm, (vc, vr, vl))

        # Smooth rounded corner fillets between adjacent road mouths (skip if rays crossed!)
        for idx in range(k):
            _, vl_a, _, la_xy, ang_a = mouth_verts[idx]
            vr_b, _, rb_xy, _, ang_b = mouth_verts[(idx + 1) % k]
            # Verify positive CCW cross product around hub center so hub never self-overlaps!
            ccw_cross = (la_xy[0] - px) * (rb_xy[1] - py) - (la_xy[1] - py) * (rb_xy[0] - px)
            if ccw_cross <= 1e-4:
                continue
            gap = (ang_b - ang_a) % (2.0 * math.pi)
            if gap < math.radians(25.0):
                _safe_face(bm, (vc, vl_a, vr_b))
            else:
                mx = 0.5 * (la_xy[0] + rb_xy[0])
                my = 0.5 * (la_xy[1] + rb_xy[1])
                pull = 0.62 if gap < math.radians(130.0) else 0.88
                cx_ctrl = px + (mx - px) * pull
                cy_ctrl = py + (my - py) * pull
                prev_v = vl_a
                steps = 4
                for s in range(1, steps):
                    u = s / steps
                    omu = 1.0 - u
                    fx = omu * omu * la_xy[0] + 2.0 * omu * u * cx_ctrl + u * u * rb_xy[0]
                    fy = omu * omu * la_xy[1] + 2.0 * omu * u * cy_ctrl + u * u * rb_xy[1]
                    cur_v = bm.verts.new((fx, fy, z))
                    _safe_face(bm, (vc, prev_v, cur_v))
                    prev_v = cur_v
                _safe_face(bm, (vc, prev_v, vr_b))
        hub_count += 1
        hub_centers.append((px, py))

    # Build trimmed road ribbons + smooth Bundaran approach fillets
    def trim_open_polyline(pts: list[tuple[float, float]], ts: float, te: float) -> list[tuple[float, float]]:
        out = list(pts)
        if ts > 1e-4 and len(out) >= 2:
            d = _unit_dir(out[0], out[1])
            seg_l = math.hypot(out[1][0] - out[0][0], out[1][1] - out[0][1])
            if d and ts < seg_l - 0.05:
                out[0] = (out[0][0] + d[0] * ts, out[0][1] + d[1] * ts)
        if te > 1e-4 and len(out) >= 2:
            d = _unit_dir(out[-1], out[-2])
            seg_l = math.hypot(out[-2][0] - out[-1][0], out[-2][1] - out[-1][1])
            if d and te < seg_l - 0.05:
                out[-1] = (out[-1][0] + d[0] * te, out[-1][1] + d[1] * te)
        return out

    def clip_outside_bundaran(pts: list[tuple[float, float]], bcx: float, bcy: float, r_cut: float) -> list[tuple[float, float]]:
        """Clip polyline outside circle (bcx, bcy, r_cut), leaving flared transition point right at r_cut."""
        out: list[tuple[float, float]] = []
        for i in range(len(pts)):
            p = pts[i]
            d_p = math.hypot(p[0] - bcx, p[1] - bcy)
            if d_p >= r_cut:
                if i > 0:
                    prev = pts[i - 1]
                    d_prev = math.hypot(prev[0] - bcx, prev[1] - bcy)
                    if d_prev < r_cut:
                        # Binary search exact crossing onto r_cut
                        lo, hi = 0.0, 1.0
                        for _ in range(12):
                            mid = 0.5 * (lo + hi)
                            mx = prev[0] + (p[0] - prev[0]) * mid
                            my = prev[1] + (p[1] - prev[1]) * mid
                            if math.hypot(mx - bcx, my - bcy) < r_cut:
                                lo = mid
                            else:
                                hi = mid
                        t = 0.5 * (lo + hi)
                        out.append((prev[0] + (p[0] - prev[0]) * t, prev[1] + (p[1] - prev[1]) * t))
                out.append(p)
            elif i > 0:
                prev = pts[i - 1]
                if math.hypot(prev[0] - bcx, prev[1] - bcy) >= r_cut:
                    lo, hi = 0.0, 1.0
                    for _ in range(12):
                        mid = 0.5 * (lo + hi)
                        mx = prev[0] + (p[0] - prev[0]) * mid
                        my = prev[1] + (p[1] - prev[1]) * mid
                        if math.hypot(mx - bcx, my - bcy) >= r_cut:
                            lo = mid
                        else:
                            hi = mid
                    t = 0.5 * (lo + hi)
                    out.append((prev[0] + (p[0] - prev[0]) * t, prev[1] + (p[1] - prev[1]) * t))
        return out

    def add_bundaran_flare(p_ring: tuple[float, float], out_dir: tuple[float, float], bcx: float, bcy: float, r_outer: float) -> None:
        """Add smooth flared asphalt transition wings strictly OUTSIDE the Bundaran ring arc (zero overlap)."""
        base_ang = math.atan2(p_ring[1] - bcy, p_ring[0] - bcx)
        tx, ty = out_dir
        nx, ny = -ty, tx
        flare_len = 5.0
        # Outer flare corners along spoke sides
        p_far_l = (p_ring[0] + tx * flare_len + nx * hw, p_ring[1] + ty * flare_len + ny * hw)
        p_far_r = (p_ring[0] + tx * flare_len - nx * hw, p_ring[1] + ty * flare_len - ny * hw)
        d_ang = math.radians(11.0)
        # Push inner wing vertices right onto outer circle boundary
        r_arc = r_outer + 0.02
        arc_l_xy = (bcx + math.cos(base_ang + d_ang) * r_arc, bcy + math.sin(base_ang + d_ang) * r_arc)
        arc_r_xy = (bcx + math.cos(base_ang - d_ang) * r_arc, bcy + math.sin(base_ang - d_ang) * r_arc)
        ml_xy = (p_ring[0] + nx * hw, p_ring[1] + ny * hw)
        mr_xy = (p_ring[0] - nx * hw, p_ring[1] - ny * hw)
        for tri in ((p_far_l, ml_xy, arc_l_xy), (mr_xy, p_far_r, arc_r_xy)):
            c = (tri[1][0] - tri[0][0]) * (tri[2][1] - tri[0][1]) - (tri[1][1] - tri[0][1]) * (tri[2][0] - tri[0][0])
            if abs(c) < 1e-4:
                continue
            vs = [bm.verts.new((p[0], p[1], z)) for p in (tri if c > 0 else (tri[0], tri[2], tri[1]))]
            _safe_face(bm, vs)

    out_ribbons: list[tuple[list[tuple[float, float]], bool]] = []
    for ci, (nids, is_cl) in enumerate(split_chains):
        pts = chain_pts[ci]
        if is_cl:
            if len(pts) >= 3:
                add_ribbon_to_bm(bm, pts, width=width, z=z, closed=True)
                out_ribbons.append((pts, True))
            continue
        if len(pts) < 2:
            continue

        pts_t = trim_open_polyline(pts, trim_start[ci], trim_end[ci])
        if bundaran_center is not None:
            bcx, bcy = bundaran_center
            r_cut = bundaran_r_outer - 0.15
            was_s_in = math.hypot(pts[0][0] - bcx, pts[0][1] - bcy) < r_cut + 0.5
            was_e_in = math.hypot(pts[-1][0] - bcx, pts[-1][1] - bcy) < r_cut + 0.5
            pts_t = clip_outside_bundaran(pts_t, bcx, bcy, r_cut)
            if len(pts_t) >= 2:
                if was_s_in:
                    ds = _unit_dir(pts_t[0], pts_t[1])
                    if ds:
                        add_bundaran_flare(pts_t[0], ds, bcx, bcy, bundaran_r_outer)
                if was_e_in:
                    de = _unit_dir(pts_t[-1], pts_t[-2])
                    if de:
                        add_bundaran_flare(pts_t[-1], de, bcx, bcy, bundaran_r_outer)
        if len(pts_t) < 2:
            continue

        if clip_box:
            clipped = clip_polyline_aabb(pts_t, *clip_box)
        else:
            clipped = [pts_t]

        s_free_orig = (len(junction_rays.get(nids[0], ())) == 1) and (not higher_tier_trim or nids[0] not in higher_tier_trim)
        e_free_orig = (len(junction_rays.get(nids[-1], ())) == 1) and (not higher_tier_trim or nids[-1] not in higher_tier_trim)
        if bundaran_center is not None:
            bcx, bcy = bundaran_center
            if math.hypot(pts[0][0] - bcx, pts[0][1] - bcy) < bundaran_r_outer + 0.5:
                s_free_orig = False
            if math.hypot(pts[-1][0] - bcx, pts[-1][1] - bcy) < bundaran_r_outer + 0.5:
                e_free_orig = False

        for sub in clipped:
            if len(sub) < 2:
                continue
            s_ok = s_free_orig and math.hypot(sub[0][0] - pts_t[0][0], sub[0][1] - pts_t[0][1]) < 0.25
            e_ok = e_free_orig and math.hypot(sub[-1][0] - pts_t[-1][0], sub[-1][1] - pts_t[-1][1]) < 0.25
            add_ribbon_to_bm(bm, sub, width=width, z=z, closed=False, cap_start=s_ok, cap_end=e_ok)
            out_ribbons.append((sub, False))

    print(f"[TIER] {label:<14} ribbons={len(out_ribbons):3d} hubs={hub_count:3d} flat_z={z:.4f}")
    return out_ribbons, hub_centers, hub_count


def resolve_coplanar_overlaps_bm(bm: bmesh.types.BMesh, z_step: float = 0.0020, max_iters: int = 8) -> int:
    """Nudge ONLY truly overlapping coplanar flat faces by +z_step so flat tiers stay unified AND zero-black."""
    def _pt_in_tri(p, a, b, c):
        def s(p1, p2, p3):
            return (p1[0] - p3[0]) * (p2[1] - p3[1]) - (p2[0] - p3[0]) * (p1[1] - p3[1])
        d1, d2, d3 = s(p, a, b), s(p, b, c), s(p, c, a)
        return (d1 > 1e-4 and d2 > 1e-4 and d3 > 1e-4) or (d1 < -1e-4 and d2 < -1e-4 and d3 < -1e-4)

    bm.normal_update()
    # Identify connected face islands using shared vertex coordinates (so whole hub/ribbon pieces move together)
    bm.faces.ensure_lookup_table()
    # Keep track of bumped count
    total_bumped = 0
    for _ in range(max_iters):
        bm.normal_update()
        # Bucket upward faces by rounded Z (0.5mm bucket)
        buckets: dict[float, list[tuple[bmesh.types.BMFace, list[tuple[float, float]], tuple[float, float, float, float], set[int]]]] = defaultdict(list)
        for f in bm.faces:
            if f.normal.z < 0.5 or len(f.verts) < 3:
                continue
            zs = [v.co.z for v in f.verts]
            zavg = round(sum(zs) / len(zs), 4)
            pts = [(v.co.x, v.co.y) for v in f.verts]
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            buckets[zavg].append((f, pts, (min(xs), max(xs), min(ys), max(ys)), {v.index for v in f.verts}))

        to_bump: set[bmesh.types.BMFace] = set()
        for z, items in buckets.items():
            # Triangulate each polygon trivially as a fan from pts[0] for fast exact overlap test
            items.sort(key=lambda t: t[2][0])
            n = len(items)
            for i in range(n):
                fi, pi, bi, vi = items[i]
                for j in range(i + 1, n):
                    fj, pj, bj, vj = items[j]
                    if bj[0] > bi[1] - 1e-3:
                        break
                    if bi[3] < bj[2] + 1e-3 or bj[3] < bi[2] + 1e-3:
                        continue
                    if fi in to_bump or fj in to_bump:
                        continue
                    if len(vi & vj) >= 2:
                        continue
                    hit = False
                    # Test polygon fan centroids
                    for a_idx in range(1, len(pi) - 1):
                        t1 = (pi[0], pi[a_idx], pi[a_idx + 1])
                        c1 = ((t1[0][0] + t1[1][0] + t1[2][0]) / 3.0, (t1[0][1] + t1[1][1] + t1[2][1]) / 3.0)
                        for b_idx in range(1, len(pj) - 1):
                            t2 = (pj[0], pj[b_idx], pj[b_idx + 1])
                            if _pt_in_tri(c1, *t2):
                                hit = True
                                break
                            c2 = ((t2[0][0] + t2[1][0] + t2[2][0]) / 3.0, (t2[0][1] + t2[1][1] + t2[2][1]) / 3.0)
                            if _pt_in_tri(c2, *t1):
                                hit = True
                                break
                        if hit:
                            break
                    if hit:
                        # Bump the smaller-area face (prevents cracking large carriageways!)
                        to_bump.add(fj if fi.calc_area() >= fj.calc_area() else fi)
        if not to_bump:
            break
        # Disconnect verts of bumped faces only if shared with unbumped faces, then raise by z_step
        bumped_verts = set()
        for f in to_bump:
            if any(nb not in to_bump for v in f.verts for nb in v.link_faces):
                # Separate cleanly by duplicating verts for this face
                old_cos = [v.co.copy() for v in f.verts]
                bm.faces.remove(f)
                new_vs = [bm.verts.new((c.x, c.y, c.z + z_step)) for c in old_cos]
                _safe_face(bm, new_vs)
            else:
                for v in f.verts:
                    bumped_verts.add(v)
        for v in bumped_verts:
            v.co.z += z_step
        total_bumped += len(to_bump)
    return total_bumped


def finalize_bm_object(
    name: str,
    bm: bmesh.types.BMesh,
    material,
    collection,
    uv_scale: float = 10.0,
    ensure_up_flat: bool = False,
    resolve_overlaps: bool = False,
):
    if len(bm.faces) == 0:
        bm.free()
        return None
    bm.normal_update()
    if ensure_up_flat:
        for f in bm.faces:
            if f.normal.z < 0.0:
                f.normal_flip()
        bm.normal_update()
    if resolve_overlaps:
        n_b = resolve_coplanar_overlaps_bm(bm, z_step=0.0020)
        if n_b:
            print(f"  [Z-RESOLVE] {name}: nudged {n_b} overlapping flat face(s) by +2mm")
    uv_layer = bm.loops.layers.uv.new("UVMap")
    inv_s = 1.0 / uv_scale
    for f in bm.faces:
        for loop in f.loops:
            co = loop.vert.co
            loop[uv_layer].uv = (co.x * inv_s, co.y * inv_s)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    if material is not None:
        obj.data.materials.append(material)
    collection.objects.link(obj)
    return obj


# ---------------------------------------------------------------------------
# Main Build
# ---------------------------------------------------------------------------
def main() -> None:
    ensure_dirs()
    reset_scene()

    palette = get_ub_palette()
    mat_urban_ground = make_pbr_material("ub_urban_ground", (0.58, 0.56, 0.52, 1.0), roughness=0.92)
    mat_campus_ground = make_pbr_material("ub_campus_ground", (0.33, 0.44, 0.24, 1.0), roughness=0.94)
    mat_horizon = make_pbr_material("ub_horizon_ground", (0.46, 0.48, 0.40, 1.0), roughness=0.96)
    mat_hills = palette.get("malang_hill_haze") or make_pbr_material("malang_hill_haze", (0.40, 0.47, 0.42, 1.0), roughness=0.96)

    col_terrain = get_or_create_collection("Terrain_Roads")
    nodes, ways, relations, raw = load_osm()
    landmarks_data = load_landmarks()

    clip_xmin, clip_xmax = GX_MIN + CLIP_PAD, GX_MAX - CLIP_PAD
    clip_ymin, clip_ymax = GY_MIN + CLIP_PAD, GY_MAX - CLIP_PAD

    # Bundaran UB center
    bundaran_way = ways[WAY_BUNDARAN_UB]
    b_pts = [latlon_to_blender(*nodes[nid]) for nid in bundaran_way["nodes"][:-1] if nid in nodes]
    bcx = sum(p[0] for p in b_pts) / len(b_pts)
    bcy = sum(p[1] for p in b_pts) / len(b_pts)
    print(f"[INFO] Bundaran UB center: ({bcx:.2f}, {bcy:.2f})")

    # 1. Wide 6000m x 6000m Malang horizon skirt + rolling distant Malang mountain silhouette ring
    bm_horizon = bmesh.new()
    h_half = HORIZON_SIZE * 0.5
    _safe_face(bm_horizon, (
        bm_horizon.verts.new((GROUND_CX - h_half, GROUND_CY - h_half, Z_HORIZON)),
        bm_horizon.verts.new((GROUND_CX + h_half, GROUND_CY - h_half, Z_HORIZON)),
        bm_horizon.verts.new((GROUND_CX + h_half, GROUND_CY + h_half, Z_HORIZON)),
        bm_horizon.verts.new((GROUND_CX - h_half, GROUND_CY + h_half, Z_HORIZON)),
    ))
    finalize_bm_object("Terrain_Horizon_Skirt", bm_horizon, mat_horizon, col_terrain, uv_scale=200.0)

    # Low-poly rolling Malang mountains ring (Arjuno/Welirang N, Kawi W, Semeru/Bromo E, Malang hills S)
    bm_mtns = bmesh.new()
    m_segs = 96
    m_rings = []
    for i in range(m_segs):
        a = (2.0 * math.pi * i) / m_segs
        ca, sa = math.cos(a), math.sin(a)
        # Directional peak profile inspired by real Malang basin mountains (higher N/W/E)
        peak_n = math.exp(-((a - math.pi * 0.5) / 0.55) ** 2) * 140.0
        peak_w = math.exp(-((a - math.pi) / 0.65) ** 2) * 120.0
        peak_e = math.exp(-((min(a, 2.0 * math.pi - a)) / 0.60) ** 2) * 95.0
        ridge = 105.0 + 38.0 * math.sin(a * 5.0 + 0.4) + 26.0 * math.cos(a * 11.0 - 0.8) + peak_n + peak_w + peak_e
        ridge = max(85.0, min(265.0, ridge))
        r_mid = 0.5 * (MTN_R_INNER + MTN_R_OUTER) + 70.0 * math.sin(a * 7.0)
        vi = bm_mtns.verts.new((GROUND_CX + ca * MTN_R_INNER, GROUND_CY + sa * MTN_R_INNER, Z_HORIZON))
        vm = bm_mtns.verts.new((GROUND_CX + ca * r_mid, GROUND_CY + sa * r_mid, ridge))
        vo = bm_mtns.verts.new((GROUND_CX + ca * MTN_R_OUTER, GROUND_CY + sa * MTN_R_OUTER, Z_HORIZON))
        m_rings.append((vi, vm, vo))
    for i in range(m_segs):
        j = (i + 1) % m_segs
        vi0, vm0, vo0 = m_rings[i]
        vi1, vm1, vo1 = m_rings[j]
        _safe_face(bm_mtns, (vi0, vm0, vm1, vi1))
        _safe_face(bm_mtns, (vm0, vo0, vo1, vm1))
    finalize_bm_object("Terrain_Mountains", bm_mtns, mat_hills, col_terrain, uv_scale=250.0)

    # 2. Base ground plane (1450m x 1250m)
    bm_ground = bmesh.new()
    _safe_face(bm_ground, (
        bm_ground.verts.new((GX_MIN, GY_MIN, Z_GROUND)),
        bm_ground.verts.new((GX_MAX, GY_MIN, Z_GROUND)),
        bm_ground.verts.new((GX_MAX, GY_MAX, Z_GROUND)),
        bm_ground.verts.new((GX_MIN, GY_MAX, Z_GROUND)),
    ))
    finalize_bm_object("Terrain_Ground", bm_ground, mat_urban_ground, col_terrain, uv_scale=50.0)

    # 3. Campus core subtle green park tint
    bm_campus = bmesh.new()
    ub_rel = relations.get(REL_UB_CAMPUS)
    if ub_rel:
        for poly in relation_outer_polygons(ub_rel, ways, nodes):
            clipped = clip_polygon_aabb(poly, clip_xmin, clip_xmax, clip_ymin, clip_ymax)
            if len(clipped) >= 3:
                add_polygon_to_bm(bm_campus, clipped, Z_CAMPUS_TINT)
    finalize_bm_object("Terrain_Campus", bm_campus, mat_campus_ground, col_terrain, uv_scale=40.0)

    # 4. Water features (9 OSM waterway ways; save segments for bridge detection!)
    bm_water = bmesh.new()
    water_river_nids: list[list[int]] = []
    water_drain_nids: list[list[int]] = []
    water_segs: list[tuple[tuple[float, float], tuple[float, float], str]] = []
    water_count = 0
    for wid, w in ways.items():
        tags = w.get("tags", {})
        if "waterway" not in tags:
            continue
        raw_nids = [nid for nid in w.get("nodes", []) if nid in nodes]
        if len(raw_nids) < 2:
            continue
        water_count += 1
        wt = tags["waterway"]
        if wt == "river":
            water_river_nids.append(raw_nids)
        else:
            water_drain_nids.append(raw_nids)
        for i in range(len(raw_nids) - 1):
            water_segs.append((latlon_to_blender(*nodes[raw_nids[i]]), latlon_to_blender(*nodes[raw_nids[i + 1]]), wt))

    water_z = Z_WATER
    for nid_lists, width in ((water_river_nids, 14.0), (water_drain_nids, 2.2)):
        merged = merge_degree2_chains(nid_lists)
        wpad = width * 0.5 + 0.2
        ndeg: dict[int, int] = defaultdict(int)
        for ch in merged:
            for nid in (ch[:-1] if len(ch) >= 4 and ch[0] == ch[-1] else ch):
                ndeg[nid] += 1
        items = []
        for ch in merged:
            pts = [latlon_to_blender(*nodes[nid]) for nid in ch]
            clipped = clip_polyline_aabb(pts, GX_MIN + wpad, GX_MAX - wpad, GY_MIN + wpad, GY_MAX - wpad)
            for sub in clipped:
                so = math.hypot(sub[0][0] - pts[0][0], sub[0][1] - pts[0][1]) < 0.2
                eo = math.hypot(sub[-1][0] - pts[-1][0], sub[-1][1] - pts[-1][1]) < 0.2
                items.append((sub, so and ndeg[ch[0]] == 1, eo and ndeg[ch[-1]] == 1))
        colors, ncols = graph_color_ribbons([it[0] for it in items], width=width, margin=0.2)
        for (pts, cs, ce), c in zip(items, colors):
            add_ribbon_to_bm(bm_water, pts, width=width, z=water_z + c * 0.002, cap_start=cs, cap_end=ce)
        water_z += max(1, ncols) * 0.002 + 0.003
    finalize_bm_object("Water_Features", bm_water, palette["ub_water"], col_terrain, uv_scale=12.0, ensure_up_flat=True)

    # 5. Green areas (all 21 OSM green areas; Lapangan Rektorat separated for ceremonial styling)
    bm_green = bmesh.new()
    bm_green_light = bmesh.new()
    bm_lap_grass = bmesh.new()
    green_dark_polys = []
    green_light_polys = []
    lap_outer_poly = None
    green_count = 0

    for wid, w in ways.items():
        tags = w.get("tags", {})
        leisure, landuse = tags.get("leisure"), tags.get("landuse")
        if leisure not in GREEN_LEISURE and landuse not in GREEN_LANDUSE:
            continue
        pts = clean_polyline([latlon_to_blender(*nodes[nid]) for nid in w.get("nodes", []) if nid in nodes], closed=True, min_dist=0.05)
        if len(pts) < 3:
            continue
        green_count += 1
        if wid == WAY_LAPANGAN_REKTORAT:
            lap_outer_poly = ensure_ccw(pts)
            continue
        clipped = clip_polygon_aabb(pts, clip_xmin, clip_xmax, clip_ymin, clip_ymax)
        if len(clipped) < 3:
            continue
        area = _poly_abs_area(clipped)
        if leisure in ("garden", "pitch") or landuse in ("grass", "recreation_ground"):
            green_light_polys.append((area, clipped))
        else:
            green_dark_polys.append((area, clipped))

    for idx, (_, poly) in enumerate(sorted(green_dark_polys, key=lambda x: -x[0])):
        add_polygon_to_bm(bm_green, poly, Z_GREEN + (idx % 4) * 0.0015)
    for idx, (_, poly) in enumerate(sorted(green_light_polys, key=lambda x: -x[0])):
        add_polygon_to_bm(bm_green_light, poly, Z_GREEN_LIGHT + (idx % 4) * 0.0015)
    if lap_outer_poly:
        add_polygon_to_bm(bm_lap_grass, offset_closed_polygon(lap_outer_poly, -1.3), Z_LAPANGAN_GRASS)

    finalize_bm_object("Green_Areas", bm_green, palette["ub_grass"], col_terrain, uv_scale=15.0)
    finalize_bm_object("Green_Areas_Light", bm_green_light, palette["ub_grass_light"], col_terrain, uv_scale=15.0)
    finalize_bm_object("Lapangan_Rektorat", bm_lap_grass, palette["ub_grass_light"], col_terrain, uv_scale=12.0)

    # 6. Classify ALL 590 OSM highway ways
    tier_nid_lists: dict[str, list[list[int]]] = defaultdict(list)
    node_drivable_ways: dict[int, set[int]] = defaultdict(set)
    node_primary_sec_trim: dict[int, float] = {}
    road_counts: dict[str, int] = defaultdict(int)

    for wid, w in ways.items():
        hw = w.get("tags", {}).get("highway")
        if not hw:
            continue
        road_counts[hw] += 1
        if wid == WAY_BUNDARAN_UB:
            continue
        raw_nids = [nid for nid in w.get("nodes", []) if nid in nodes]
        if len(raw_nids) < 2:
            continue
        if hw in DRIVABLE_CLASSES:
            for nid in raw_nids:
                node_drivable_ways[nid].add(wid)
        if hw in ("primary", "primary_link"):
            tier_nid_lists["primary"].append(raw_nids)  # Unified primary + primary_link!
            for nid in raw_nids:
                node_primary_sec_trim[nid] = ROAD_WIDTHS["primary"] * 0.5 - 0.15
        elif hw == "secondary":
            tier_nid_lists["secondary"].append(raw_nids)
            for nid in raw_nids:
                node_primary_sec_trim[nid] = max(node_primary_sec_trim.get(nid, 0.0), ROAD_WIDTHS["secondary"] * 0.5 - 0.15)
        elif hw == "service":
            tier_nid_lists["service"].append(raw_nids)
        elif hw in ("residential", "living_street"):
            tier_nid_lists["residential"].append(raw_nids)
        elif hw in WALKWAY_CLASSES:
            tier_nid_lists["walkway"].append(raw_nids)

    # 7. Build ALL unified flat-Z road tiers with Junction Hubs & smooth flared fillets!
    bm_primary = bmesh.new()
    bm_secondary = bmesh.new()
    bm_service = bmesh.new()
    bm_residential = bmesh.new()
    bm_walkways = bmesh.new()
    bm_curbs = bmesh.new()
    bm_markings = bmesh.new()

    pri_clip = (GX_MIN + 6.6, GX_MAX - 6.6, GY_MIN + 6.6, GY_MAX - 6.6)
    sec_clip = (GX_MIN + 4.9, GX_MAX - 4.9, GY_MIN + 4.9, GY_MAX - 4.9)
    srv_clip = (GX_MIN + 3.4, GX_MAX - 3.4, GY_MIN + 3.4, GY_MAX - 3.4)
    res_clip = (GX_MIN + 2.6, GX_MAX - 2.6, GY_MIN + 2.6, GY_MAX - 2.6)
    wlk_clip = (GX_MIN + 1.3, GX_MAX - 1.3, GY_MIN + 1.3, GY_MAX - 1.3)

    pri_ribbons, pri_hubs, _ = build_flat_road_tier(
        bm_primary, tier_nid_lists["primary"], nodes, ROAD_WIDTHS["primary"], Z_PRIMARY,
        clip_box=pri_clip, label="primary",
    )
    sec_ribbons, sec_hubs, _ = build_flat_road_tier(
        bm_secondary, tier_nid_lists["secondary"], nodes, ROAD_WIDTHS["secondary"], Z_SECONDARY,
        higher_tier_trim={nid: t for nid, t in node_primary_sec_trim.items() if t > 5.0},
        clip_box=sec_clip, label="secondary",
    )
    srv_ribbons, srv_hubs, _ = build_flat_road_tier(
        bm_service, tier_nid_lists["service"], nodes, ROAD_WIDTHS["service"], Z_SERVICE,
        higher_tier_trim=node_primary_sec_trim,
        bundaran_center=(bcx, bcy), bundaran_r_outer=BUNDARAN_R_OUTER,
        clip_box=srv_clip, label="service",
    )
    res_ribbons, res_hubs, _ = build_flat_road_tier(
        bm_residential, tier_nid_lists["residential"], nodes, ROAD_WIDTHS["residential"], Z_RESIDENTIAL,
        higher_tier_trim=node_primary_sec_trim,
        clip_box=res_clip, label="residential",
    )

    # Bundaran Tugu UB circular asphalt ring at EXACT same Z_SERVICE (seamless zero-seam joins!)
    add_ring_to_bm(bm_service, bcx, bcy, BUNDARAN_R_INNER, BUNDARAN_R_OUTER, z_top=Z_SERVICE, segs=BUNDARAN_SEGS)

    # Walkways (footways/paths/steps/cycleway) merged + flat junction hubs
    build_flat_road_tier(
        bm_walkways, tier_nid_lists["walkway"], nodes, ROAD_WIDTHS["walkway"], Z_WALKWAY,
        clip_box=wlk_clip, label="walkway",
    )

    # 8. Road markings: dashed centerlines (skipping junctions!), crosswalk zebra bars & stop bars
    def add_dashed_centerline(chain, dash_len, gap_len, width, z, skip_pts, skip_r):
        period = dash_len + gap_len
        for i in range(len(chain) - 1):
            a, b = chain[i], chain[i + 1]
            dx, dy = b[0] - a[0], b[1] - a[1]
            seg_len = math.hypot(dx, dy)
            if seg_len < 0.8:
                continue
            tx, ty = dx / seg_len, dy / seg_len
            n_periods = int(math.ceil(seg_len / period)) + 1
            for k in range(n_periods):
                s0 = k * period
                s1 = min(s0 + dash_len, seg_len)
                if s1 - s0 >= 0.45:
                    mid = 0.5 * (s0 + s1)
                    mx, my = a[0] + tx * mid, a[1] + ty * mid
                    if skip_pts and any(math.hypot(mx - sx, my - sy) < skip_r for sx, sy in skip_pts):
                        continue
                    add_rect_oriented_to_bm(bm_markings, mx, my, (tx, ty), s1 - s0, width, z)
                if s0 + period >= seg_len:
                    break

    major_skip = pri_hubs + sec_hubs
    for ch, _ in pri_ribbons:
        add_dashed_centerline(ch, 3.6, 3.6, 0.20, Z_MARKINGS_DASH, major_skip, 11.0)
    for ch, _ in sec_ribbons:
        add_dashed_centerline(ch, 3.0, 4.0, 0.16, Z_MARKINGS_DASH, major_skip, 8.5)

    # Bundaran circular dashed lane divider
    r_mid = 0.5 * (BUNDARAN_R_INNER + BUNDARAN_R_OUTER)
    for i in range(28):
        a = (2.0 * math.pi * i) / 28
        add_rect_oriented_to_bm(
            bm_markings, bcx + math.cos(a) * r_mid, bcy + math.sin(a) * r_mid,
            (-math.sin(a), math.cos(a)), 2.2, 0.16, Z_MARKINGS_DASH,
        )

    def add_crosswalk_and_stopbar(cx, cy, tdir, road_w, stop_side: float = 0.0):
        nx, ny = -tdir[1], tdir[0]
        usable_w = max(3.4, road_w - 1.1)
        pitch = 0.98
        n_bars = max(4, int(usable_w / pitch))
        start = -0.5 * (n_bars - 1) * pitch
        for k in range(n_bars):
            off = start + k * pitch
            add_rect_oriented_to_bm(bm_markings, cx + nx * off, cy + ny * off, tdir, 2.8, 0.48, Z_MARKINGS_CW)
        if stop_side != 0.0:
            sx = cx + tdir[0] * stop_side * 2.5
            sy = cy + tdir[1] * stop_side * 2.5
            add_rect_oriented_to_bm(bm_markings, sx, sy, tdir, 0.45, usable_w, Z_MARKINGS_CW)

    # Gapura Utama Veteran full-width zebra crosswalks + stop bars on BOTH inbound AND outbound lanes!
    gapura_cw_positions = [
        ((-55.5, -376.5), (0.05, 1.0), 6.5, -1.0),   # inbound south of Gapura
        ((-46.4, -376.2), (0.05, -1.0), 6.5, -1.0),  # outbound south of Gapura
        ((-53.8, -361.8), (0.08, 1.0), 6.5, 1.0),    # inbound north of Gapura
        ((-45.4, -361.5), (0.08, -1.0), 6.5, 1.0),   # outbound north of Gapura
    ]
    cw_count = 0
    placed_cw = []
    for (cx, cy), d_raw, rw, ss in gapura_cw_positions:
        dl = math.hypot(*d_raw)
        add_crosswalk_and_stopbar(cx, cy, (d_raw[0] / dl, d_raw[1] / dl), rw, stop_side=ss)
        placed_cw.append((cx, cy))
        cw_count += 1

    # Full-width crosswalks + stop bars on ALL 4 Bundaran approach roads!
    for wid_spoke in (752882011, 752882012, 977460037, 1037068462):
        w = ways.get(wid_spoke)
        if not w:
            continue
        pts = [latlon_to_blender(*nodes[nid]) for nid in w["nodes"] if nid in nodes]
        # Find direction outward from Bundaran center
        if math.hypot(pts[0][0] - bcx, pts[0][1] - bcy) > math.hypot(pts[-1][0] - bcx, pts[-1][1] - bcy):
            pts = list(reversed(pts))
        d = _unit_dir(pts[0], pts[1])
        if d:
            ang = math.atan2(pts[0][1] - bcy, pts[0][0] - bcx)
            r_cw = BUNDARAN_R_OUTER + 4.0
            cx, cy = bcx + math.cos(ang) * r_cw, bcy + math.sin(ang) * r_cw
            add_crosswalk_and_stopbar(cx, cy, d, 6.5, stop_side=1.0)
            placed_cw.append((cx, cy))
            cw_count += 1

    # Additional crosswalks at remaining gates & major OSM crossings
    cw_segs = []
    for ch, _ in pri_ribbons:
        for i in range(len(ch) - 1):
            cw_segs.append((ch[i], ch[i + 1], 13.0))
    for ch, _ in sec_ribbons:
        for i in range(len(ch) - 1):
            cw_segs.append((ch[i], ch[i + 1], 9.5))

    def try_place_cw(qx, qy, max_d):
        nonlocal cw_count
        best = None
        for a, b, rw in cw_segs:
            cx, cy, dist, _, td = closest_point_on_segment(qx, qy, a, b)
            if dist <= max_d and (best is None or dist < best[2]):
                best = (cx, cy, dist, rw, td)
        if not best:
            return
        cx, cy, _, rw, td = best
        if any(math.hypot(cx - px, cy - py) < 14.0 for px, py in placed_cw):
            return
        add_crosswalk_and_stopbar(cx, cy, td, rw, stop_side=0.0)
        placed_cw.append((cx, cy))
        cw_count += 1

    for lm in landmarks_data.get("landmarks", []):
        if lm.get("category") == "gerbang" and lm.get("id") != "gapura-veteran":
            try_place_cw(lm["localX"], lm["blenderY"], 38.0)
    for el in raw.get("elements", []):
        if el.get("type") == "node" and el.get("tags", {}).get("highway") == "crossing":
            qx, qy = latlon_to_blender(el["lat"], el["lon"])
            if clip_xmin <= qx <= clip_xmax and clip_ymin <= qy <= clip_ymax:
                try_place_cw(qx, qy, 6.0)

    # 9. Gapura Utama Veteran Boulevard: curbed landscaped medians + continuous flanking sidewalks!
    bm_median_grass = bmesh.new()
    bm_median_shrub = bmesh.new()
    gapura_medians = [
        # South split-carriageway median between Jl. Veteran and Gapura
        [(-52.4, -407.0), (-49.6, -406.5), (-49.9, -374.5), (-52.6, -374.7)],
        # North median behind Gapura heading toward campus
        [(-51.6, -365.5), (-48.8, -365.2), (-47.6, -350.5), (-49.6, -350.5)],
    ]
    for mpoly in gapura_medians:
        ccw_m = ensure_ccw(mpoly)
        add_extruded_polygon_to_bm(bm_curbs, ccw_m, 0.0, 0.22)
        grass_m = offset_closed_polygon(ccw_m, -0.32)
        add_polygon_to_bm(bm_median_grass, grass_m, 0.23)
        # Lush central shrub cushion strip
        shrub_m = offset_closed_polygon(ccw_m, -0.68)
        if _poly_abs_area(shrub_m) > 2.0:
            add_extruded_polygon_to_bm(bm_median_shrub, shrub_m, 0.23, 0.58)
    finalize_bm_object("Gapura_Median_Grass", bm_median_grass, palette["ub_grass_light"], col_terrain, uv_scale=6.0)
    mat_shrub = palette.get("shrub_green_rich") or palette["foliage_dark"]
    finalize_bm_object("Gapura_Median_Shrubs", bm_median_shrub, mat_shrub, col_terrain, uv_scale=4.0)

    # Continuous paved sidewalks along both outer edges of Gapura Veteran connecting Jl. Veteran -> campus
    gapura_sw_left = [(-59.8, -412.0), (-60.5, -385.5), (-59.5, -369.5), (-57.6, -347.0)]
    gapura_sw_right = [(-41.8, -410.0), (-42.3, -385.5), (-41.1, -369.0), (-39.6, -348.5)]
    add_extruded_ribbon_to_bm(bm_walkways, gapura_sw_left, width=2.8, z_base=0.0, z_top=Z_SIDEWALK)
    add_extruded_ribbon_to_bm(bm_walkways, gapura_sw_right, width=2.8, z_base=0.0, z_top=Z_SIDEWALK)

    # 10. Lapangan Rektorat ceremonial perimeter walkways + wide central E-W promenade & plaza medallion!
    bm_lap_paving = bmesh.new()
    bm_lap_accent = bmesh.new()
    if lap_outer_poly:
        add_ribbon_to_bm(bm_lap_paving, lap_outer_poly, width=3.8, z=Z_LAP_PAVING, closed=True)
        accent_ring = offset_closed_polygon(lap_outer_poly, -1.35)
        add_ribbon_to_bm(bm_lap_accent, accent_ring, width=0.95, z=Z_LAP_ACCENT, closed=True)

    # Ceremonial central E-W promenade straight across Lapangan Rektorat (Bundaran side -> Rektorat East portico)
    prom_line = [(-53.5, 11.5), (50.0, 5.5)]
    add_ribbon_to_bm(bm_lap_paving, prom_line, width=7.5, z=Z_LAP_PAVING + 0.002)
    prom_d = _unit_dir(prom_line[0], prom_line[1])
    if prom_d:
        nx, ny = -prom_d[1], prom_d[0]
        for s in (-1.0, 1.0):
            b_line = [(prom_line[0][0] + nx * s * 3.35, prom_line[0][1] + ny * s * 3.35),
                      (prom_line[1][0] + nx * s * 3.35, prom_line[1][1] + ny * s * 3.35)]
            add_ribbon_to_bm(bm_lap_accent, b_line, width=0.80, z=Z_LAP_ACCENT + 0.002)

    # Crisp central circular ceremonial medallion plaza on Lapangan axis
    add_disc_to_bm(bm_lap_paving, 12.0, 7.7, 7.4, z_top=Z_LAP_PAVING + 0.003, segs=48)
    add_ring_to_bm(bm_lap_accent, 12.0, 7.7, 6.4, 7.3, z_top=Z_LAP_ACCENT + 0.003, segs=48)
    finalize_bm_object("Lapangan_Rektorat_Paving", bm_lap_paving, palette["ub_paving"], col_terrain, uv_scale=6.0, ensure_up_flat=True)
    finalize_bm_object("Lapangan_Rektorat_Accent", bm_lap_accent, palette["ub_paving_accent"], col_terrain, uv_scale=4.0, ensure_up_flat=True)

    # 11. Smooth continuous raised curbs & sidewalks along primary road segments (trimmed at intersections)
    sw_chains_raw: list[list[tuple[float, float]]] = []
    for ch in merge_degree2_chains(tier_nid_lists["primary"]):
        cur_sub: list[tuple[float, float]] = []
        for i in range(len(ch) - 1):
            n0, n1 = ch[i], ch[i + 1]
            p0, p1 = latlon_to_blender(*nodes[n0]), latlon_to_blender(*nodes[n1])
            clipped = clip_segment_aabb(p0, p1, clip_xmin, clip_xmax, clip_ymin, clip_ymax)
            if clipped is None:
                if len(cur_sub) >= 2:
                    sw_chains_raw.append(cur_sub)
                cur_sub = []
                continue
            a, b = clipped
            d = _unit_dir(a, b)
            if d is None:
                continue
            seg_len = math.hypot(b[0] - a[0], b[1] - a[1])
            ix0 = len(node_drivable_ways.get(n0, ())) > 1
            ix1 = len(node_drivable_ways.get(n1, ())) > 1
            trim0 = 7.4 if ix0 else 0.0
            trim1 = 7.4 if ix1 else 0.0
            if seg_len - trim0 - trim1 < 2.2:
                if len(cur_sub) >= 2:
                    sw_chains_raw.append(cur_sub)
                cur_sub = []
                continue
            sa = (a[0] + d[0] * trim0, a[1] + d[1] * trim0)
            sb = (b[0] - d[0] * trim1, b[1] - d[1] * trim1)
            if ix0:
                if len(cur_sub) >= 2:
                    sw_chains_raw.append(cur_sub)
                cur_sub = [sa, sb]
            elif not cur_sub:
                cur_sub = [sa, sb]
            else:
                cur_sub.append(sb)
            if ix1:
                if len(cur_sub) >= 2:
                    sw_chains_raw.append(cur_sub)
                cur_sub = []
        if len(cur_sub) >= 2:
            sw_chains_raw.append(cur_sub)

    sw_items = []
    for sub in sw_chains_raw:
        for side in (-1.0, 1.0):
            cl = offset_open_polyline(sub, side * 6.80)
            sl = offset_open_polyline(sub, side * 8.10)
            if len(cl) >= 2 and len(sl) >= 2:
                sw_items.append((cl, sl))
    sw_colors, _ = graph_color_ribbons([it[1] for it in sw_items], width=2.4, margin=0.8)
    cb_colors, _ = graph_color_ribbons([it[0] for it in sw_items], width=1.0, margin=0.6)
    for (cl, sl), sc, cc in zip(sw_items, sw_colors, cb_colors):
        add_extruded_ribbon_to_bm(bm_walkways, sl, width=2.00, z_base=0.0, z_top=Z_SIDEWALK + sc * 0.002)
        add_extruded_ribbon_to_bm(bm_curbs, cl, width=0.60, z_base=0.0, z_top=Z_CURB + cc * 0.002)

    # 12. Bundaran inner concrete curb ring & green planter island
    # Outer ring r=12.55..14.30m @ z=0.250 meets hero-landmarks' granite wall; inner r=0..12.55m @ z=0.235 prevents Z-fighting!
    add_ring_to_bm(bm_curbs, bcx, bcy, BUNDARAN_CURB_INNER, BUNDARAN_R_INNER, z_top=0.28, segs=BUNDARAN_SEGS, z_bottom=0.0)
    bm_bundaran = bmesh.new()
    add_ring_to_bm(bm_bundaran, bcx, bcy, 12.55, BUNDARAN_CURB_INNER, z_top=0.25, segs=BUNDARAN_SEGS, z_bottom=0.0)
    add_disc_to_bm(bm_bundaran, bcx, bcy, 12.55, z_top=0.235, segs=BUNDARAN_SEGS)
    add_ring_to_bm(bm_bundaran, bcx, bcy, 12.54, 12.55, z_top=0.25, segs=BUNDARAN_SEGS, z_bottom=0.235, cap_top=False)
    finalize_bm_object("Bundaran_Island", bm_bundaran, palette["ub_grass_light"], col_terrain, uv_scale=8.0)

    # 13. Continuous mitered alternating UB Blue & Yellow curbs along central boulevards (trimmed at crosswalks/junctions)
    bm_curb_blue = bmesh.new()
    bm_curb_yellow = bmesh.new()
    ave_nids = [list(ways[wid]["nodes"]) for wid in sorted(AVENUE_CURB_WAYS) if wid in ways]
    ave_merged = merge_degree2_chains(ave_nids)
    curb_segs_drawn = 0
    ave_all_segs = []
    for wid in sorted(AVENUE_CURB_WAYS):
        w = ways.get(wid)
        if not w:
            continue
        ns = [nid for nid in w["nodes"] if nid in nodes]
        for i in range(len(ns) - 1):
            ave_all_segs.append((latlon_to_blender(*nodes[ns[i]]), latlon_to_blender(*nodes[ns[i + 1]])))

    placed_curb_centers: list[tuple[float, float]] = []

    def subdivide_curb_line(line: list[tuple[float, float]], stripe_len: float = 5.0):
        nonlocal curb_segs_drawn
        idx_toggle = 0
        for i in range(len(line) - 1):
            a, b = line[i], line[i + 1]
            dx, dy = b[0] - a[0], b[1] - a[1]
            L = math.hypot(dx, dy)
            if L < 1.2:
                continue
            tx, ty = dx / L, dy / L
            n_st = max(1, int(round(L / stripe_len)))
            step = L / n_st
            for s in range(n_st):
                s0 = s * step
                s1 = (s + 1) * step - 0.02
                sm = 0.5 * (s0 + s1)
                mx, my = a[0] + tx * sm, a[1] + ty * sm
                if math.hypot(mx - bcx, my - bcy) < BUNDARAN_R_OUTER + 2.2:
                    continue
                if any(math.hypot(mx - cx, my - cy) < 2.0 for cx, cy in placed_cw):
                    continue
                if any(closest_point_on_segment(mx, my, sa, sb)[2] < 3.25 for sa, sb in ave_all_segs):
                    continue
                if any(math.hypot(mx - px, my - py) < 2.6 for px, py in placed_curb_centers):
                    continue
                placed_curb_centers.append((mx, my))
                pa = (a[0] + tx * s0, a[1] + ty * s0)
                pb = (a[0] + tx * s1, a[1] + ty * s1)
                t_bm = bm_curb_blue if (idx_toggle % 2 == 0) else bm_curb_yellow
                add_extruded_ribbon_to_bm(t_bm, [pa, pb], width=0.45, z_base=0.0, z_top=Z_UB_CURB)
                idx_toggle += 1
                curb_segs_drawn += 1

    for ch in ave_merged:
        pts = [latlon_to_blender(*nodes[nid]) for nid in ch if nid in nodes]
        pts = clean_polyline(pts, closed=False, min_dist=0.1)
        if len(pts) < 2:
            continue
        # Split smoothly around junctions / Gapura / Bundaran
        cur = [pts[0]]
        for i in range(1, len(pts)):
            cur.append(pts[i])
            mid = (0.5 * (pts[i - 1][0] + pts[i][0]), 0.5 * (pts[i - 1][1] + pts[i][1]))
            if math.hypot(mid[0] - bcx, mid[1] - bcy) < BUNDARAN_R_OUTER + 1.5 or (-374.5 < mid[1] < -365.0):
                if len(cur) >= 2:
                    for side in (-1.0, 1.0):
                        off = offset_open_polyline(cur[:-1], side * 3.55)
                        if len(off) >= 2:
                            subdivide_curb_line(off, stripe_len=5.5)
                cur = [pts[i]]
        if len(cur) >= 2:
            for side in (-1.0, 1.0):
                off = offset_open_polyline(cur, side * 3.55)
                if len(off) >= 2:
                    subdivide_curb_line(off, stripe_len=5.5)

    finalize_bm_object("Curbs_UB_Blue", bm_curb_blue, palette["curb_ub_blue"], col_terrain, uv_scale=4.0, resolve_overlaps=True)
    finalize_bm_object("Curbs_UB_Yellow", bm_curb_yellow, palette["curb_ub_yellow"], col_terrain, uv_scale=4.0, resolve_overlaps=True)

    # 14. Clean raised concrete Bridge Decks & Side Parapets where primary/secondary/service cross waterways!
    bm_bridges = bmesh.new()
    bridge_count = 0
    bridge_placed: list[tuple[float, float]] = []
    for hw, r_list in (("primary", pri_ribbons), ("secondary", sec_ribbons), ("service", srv_ribbons)):
        rw = ROAD_WIDTHS[hw]
        for ch, _ in r_list:
            for i in range(len(ch) - 1):
                a, b = ch[i], ch[i + 1]
                d = _unit_dir(a, b)
                if not d:
                    continue
                for wa, wb, wt in water_segs:
                    hit = _seg_intersect_2d(a, b, wa, wb)
                    if hit is None:
                        continue
                    if any(math.hypot(hit[0] - bx, hit[1] - by) < 8.0 for bx, by in bridge_placed):
                        continue
                    bridge_placed.append(hit)
                    bridge_len = 22.0 if wt == "river" else 8.0
                    # Low flanking concrete parapets + deck curb edges (clear of road asphalt surface!)
                    nx, ny = -d[1], d[0]
                    for side in (-1.0, 1.0):
                        off = side * (rw * 0.5 + 0.45)
                        px = hit[0] + nx * off
                        py = hit[1] + ny * off
                        add_extruded_box_oriented_to_bm(bm_bridges, px, py, d, bridge_len, 0.55, 0.0, 0.88)
                        # Cap rail slightly wider
                        add_extruded_box_oriented_to_bm(bm_bridges, px, py, d, bridge_len + 0.6, 0.72, 0.88, 0.98)
                    bridge_count += 1
    finalize_bm_object("Bridges_Parapets", bm_bridges, palette["ub_concrete"], col_terrain, uv_scale=6.0)

    # Finalize road & walkway objects (unified flat Z + auto-resolve any rare overlapping pairs by +2mm!)
    finalize_bm_object("Roads_Primary", bm_primary, palette["ub_asphalt_dark"], col_terrain, uv_scale=10.0, ensure_up_flat=True, resolve_overlaps=True)
    finalize_bm_object("Roads_Secondary", bm_secondary, palette["ub_asphalt"], col_terrain, uv_scale=10.0, ensure_up_flat=True, resolve_overlaps=True)
    finalize_bm_object("Roads_Service", bm_service, palette["ub_asphalt"], col_terrain, uv_scale=10.0, ensure_up_flat=True, resolve_overlaps=True)
    finalize_bm_object("Roads_Residential", bm_residential, palette["ub_asphalt"], col_terrain, uv_scale=10.0, ensure_up_flat=True, resolve_overlaps=True)
    finalize_bm_object("Walkways_Paving", bm_walkways, palette["ub_paving"], col_terrain, uv_scale=6.0, ensure_up_flat=True, resolve_overlaps=True)
    finalize_bm_object("Walkways_Curbs", bm_curbs, palette["ub_concrete"], col_terrain, uv_scale=6.0, resolve_overlaps=True)
    finalize_bm_object("Roads_Markings", bm_markings, palette["ub_road_line"], col_terrain, uv_scale=4.0, ensure_up_flat=True, resolve_overlaps=True)

    # Save .blend and export float32 .glb (draco=False preserves exact mm Z precision!)
    blend_path = save_blend(MODULES_DIR / "ub_terrain_roads.blend")
    glb_path = export_glb(EXPORTS_DIR / "ub-terrain-roads.glb", draco=False)

    # Report summary stats
    total_objs = total_verts = total_tris = 0
    min_v = [1e9, 1e9, 1e9]
    max_v = [-1e9, -1e9, -1e9]
    print("\n=== UB TERRAIN & ROADS SUMMARY (PASS 2) ===")
    for obj in sorted(bpy.data.objects, key=lambda o: o.name):
        if obj.type != "MESH":
            continue
        total_objs += 1
        me = obj.data
        me.calc_loop_triangles()
        nv, nt = len(me.vertices), len(me.loop_triangles)
        total_verts += nv
        total_tris += nt
        for corner in obj.bound_box:
            wc = obj.matrix_world @ Vector(corner)
            for k in range(3):
                min_v[k] = min(min_v[k], wc[k])
                max_v[k] = max(max_v[k], wc[k])
        print(f"  {obj.name:<28} verts={nv:6d}  tris={nt:6d}  mat={obj.data.materials[0].name if obj.data.materials else 'NONE'}")

    glb_size = glb_path.stat().st_size
    print(f"\nObjects: {total_objs} | Total verts: {total_verts} | Total tris: {total_tris}")
    print(f"Highways: {sum(road_counts.values())} | Green: {green_count} | Water: {water_count} | Crosswalks: {cw_count} | Bridges: {bridge_count} | UB curb strips: {curb_segs_drawn}")
    print(f"World bbox: x:[{min_v[0]:.1f}, {max_v[0]:.1f}] y:[{min_v[1]:.1f}, {max_v[1]:.1f}] z:[{min_v[2]:.3f}, {max_v[2]:.3f}]")
    print(f"Saved blend: {blend_path}")
    print(f"Exported GLB: {glb_path} ({glb_size / 1024:.1f} KB / {glb_size / (1024 * 1024):.3f} MB)")


if __name__ == "__main__":
    main()
