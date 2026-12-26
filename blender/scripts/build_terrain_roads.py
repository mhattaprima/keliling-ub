"""Build Kampus I Universitas Brawijaya terrain, roads, walkways, green areas, water, Bundaran & Lapangan Rektorat."""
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
    save_blend,
    reset_scene,
)

# ---------------------------------------------------------------------------
# Constants & Ground Bounds (1450m x 1250m centered near Kampus I UB bbox)
# ---------------------------------------------------------------------------
GROUND_W = 1450.0
GROUND_H = 1250.0
GROUND_CX = 38.0
GROUND_CY = -40.0
GX_MIN = GROUND_CX - GROUND_W * 0.5  # -687.0
GX_MAX = GROUND_CX + GROUND_W * 0.5  #  763.0
GY_MIN = GROUND_CY - GROUND_H * 0.5  # -665.0
GY_MAX = GROUND_CY + GROUND_H * 0.5  #  585.0
CLIP_PAD = 0.5  # slight inset so road/water caps stay strictly on the ground plane

# Exact OSM landmark IDs
WAY_LAPANGAN_REKTORAT = 395819947
WAY_BUNDARAN_UB = 226021667
REL_UB_CAMPUS = 18177367
REL_BUNDARAN_POND = 18196647

# Bundaran Tugu UB (center from way/226021667; OSM road ring r≈22.1m, Lapangan starts at r≈27.2m)
BUNDARAN_R_OUTER = 25.8
BUNDARAN_R_INNER = 15.5
BUNDARAN_CURB_INNER = 14.3
BUNDARAN_POND_OUTER = 6.8
BUNDARAN_POND_INNER = 3.8
BUNDARAN_SEGS = 64

# Z elevation stack (micro-offsets prevent z-fighting across overlapping layers)
Z_GROUND = 0.000
Z_CAMPUS_TINT = 0.010
Z_WATER = 0.020
Z_GREEN = 0.028
Z_GREEN_LIGHT = 0.032
Z_ROAD_RESIDENTIAL = 0.048
Z_ROAD_SERVICE = 0.052
Z_ROAD_BUNDARAN = 0.055
Z_ROAD_SECONDARY = 0.058
Z_ROAD_PRIMARY = 0.064
Z_MARKINGS = 0.072
Z_WALKWAY = 0.078
Z_LAPANGAN_PAVING = 0.076
Z_LAPANGAN_ACCENT = 0.082
Z_SIDEWALK = 0.088
Z_CURB_TOP = 0.110

GREEN_LEISURE = {"park", "pitch", "garden", "track", "stadium", "playground"}
GREEN_LANDUSE = {"grass", "meadow", "forest", "recreation_ground", "orchard"}
DRIVABLE_CLASSES = {"primary", "primary_link", "secondary", "service", "residential", "living_street"}
WALKWAY_CLASSES = {"footway", "pedestrian", "cycleway", "path", "steps"}


# ---------------------------------------------------------------------------
# 2D Clipping Helpers
# ---------------------------------------------------------------------------
def clip_segment_aabb(
    p0: tuple[float, float],
    p1: tuple[float, float],
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Liang-Barsky segment clip against axis-aligned rectangle."""
    x0, y0 = p0
    x1, y1 = p1
    dx = x1 - x0
    dy = y1 - y0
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
    """Clip polyline to rectangle, returning continuous inside sub-polylines."""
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
        else:
            if math.hypot(a[0] - cur[-1][0], a[1] - cur[-1][1]) < 0.05:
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
    """Sutherland-Hodgman polygon clip against axis-aligned rectangle."""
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
            prev = cur
            prev_in = cur_in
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


# ---------------------------------------------------------------------------
# Mesh Building Helpers (bmesh, zero coplanar self-overlap)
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
    """Triangulate an arbitrary (possibly concave / holed) 2D polygon into bm facing +Z."""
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
        if cross > 0:
            _safe_face(bm, (verts[i0], verts[i1], verts[i2]))
        else:
            _safe_face(bm, (verts[i0], verts[i2], verts[i1]))
        added += 1
    return added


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
    """Add an annulus (flat ring, optionally extruded down to z_bottom with vertical walls)."""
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
            # Outer wall (outward normal)
            _safe_face(bm, (bot_out[i], bot_out[j], top_out[j], top_out[i]))
            # Inner wall (inward toward center)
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
    ring = []
    for i in range(segs):
        a = (2.0 * math.pi * i) / segs
        ring.append(bm.verts.new((cx + math.cos(a) * radius, cy + math.sin(a) * radius, z_top)))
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


def _unit_dir(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float] | None:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    if L < 1e-4:
        return None
    return dx / L, dy / L


def add_ribbon_to_bm(
    bm: bmesh.types.BMesh,
    pts: list[tuple[float, float]],
    width: float,
    z: float,
    round_caps: bool = True,
    cap_start: bool | None = None,
    cap_end: bool | None = None,
    cap_segs: int = 5,
    max_arc_step_deg: float = 28.0,
    closed: bool = False,
) -> None:
    """Build a continuous non-overlapping miter/arc-joint ribbon mesh facing +Z."""
    if cap_start is None:
        cap_start = round_caps
    if cap_end is None:
        cap_end = round_caps
    pts = clean_polyline(pts, closed=closed, min_dist=0.05)
    n_pts = len(pts)
    if n_pts < (3 if closed else 2):
        return
    hw = width * 0.5

    # Build segment unit directions and left normals ((-ty, tx) points left of travel)
    seg_dirs: list[tuple[float, float]] = []
    seg_count = n_pts if closed else n_pts - 1
    for i in range(seg_count):
        d = _unit_dir(pts[i], pts[(i + 1) % n_pts])
        if d is None:
            return
        seg_dirs.append(d)

    def left_norm(d: tuple[float, float]) -> tuple[float, float]:
        return (-d[1], d[0])

    # Build left/right offset stations and joint fan wedges without overlapping segment quads
    left_v: list[bmesh.types.BMVert] = []
    right_v: list[bmesh.types.BMVert] = []
    seg_start_left: list[bmesh.types.BMVert] = []
    seg_start_right: list[bmesh.types.BMVert] = []
    seg_end_left: list[bmesh.types.BMVert] = []
    seg_end_right: list[bmesh.types.BMVert] = []

    def add_arc_fan(
        cx: float,
        cy: float,
        v_start: bmesh.types.BMVert,
        v_end: bmesh.types.BMVert,
        ang_start: float,
        ang_end: float,
        ccw: bool,
    ) -> None:
        vc = bm.verts.new((cx, cy, z))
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
        steps = max(1, int(math.ceil(abs(math.degrees(delta)) / max_arc_step_deg)))
        prev = v_start
        for s in range(1, steps):
            a = ang_start + delta * (s / steps)
            cur = bm.verts.new((cx + math.cos(a) * hw, cy + math.sin(a) * hw, z))
            if ccw:
                _safe_face(bm, (vc, prev, cur))
            else:
                _safe_face(bm, (vc, cur, prev))
            prev = cur
        if ccw:
            _safe_face(bm, (vc, prev, v_end))
        else:
            _safe_face(bm, (vc, v_end, prev))

    # Build per-segment end vertices first using beveled/arc outer corners & clamped inner miter
    seg_sl = [None] * seg_count
    seg_sr = [None] * seg_count
    seg_el = [None] * seg_count
    seg_er = [None] * seg_count
    joint_arcs = []  # (cx, cy, v_a, v_b, ang_a, ang_b, ccw)

    def make_v(pt: tuple[float, float], off: tuple[float, float]):
        return bm.verts.new((pt[0] + off[0], pt[1] + off[1], z))

    # Initialize straight ends for open polylines
    if not closed:
        nl0 = left_norm(seg_dirs[0])
        seg_sl[0] = make_v(pts[0], (nl0[0] * hw, nl0[1] * hw))
        seg_sr[0] = make_v(pts[0], (-nl0[0] * hw, -nl0[1] * hw))
        nl_last = left_norm(seg_dirs[-1])
        seg_el[-1] = make_v(pts[-1], (nl_last[0] * hw, nl_last[1] * hw))
        seg_er[-1] = make_v(pts[-1], (-nl_last[0] * hw, -nl_last[1] * hw))

    # Process each interior (or closed) corner
    corner_indices = range(n_pts) if closed else range(1, n_pts - 1)
    for idx in corner_indices:
        prev_seg = (idx - 1) % seg_count
        next_seg = idx % seg_count
        d0 = seg_dirs[prev_seg]
        d1 = seg_dirs[next_seg]
        nl0 = left_norm(d0)
        nl1 = left_norm(d1)
        px, py = pts[idx]
        cross = d0[0] * d1[1] - d0[1] * d1[0]
        dot = d0[0] * d1[0] + d0[1] * d1[1]

        # Nearly straight: share exact miter vertex on both sides
        if abs(cross) < 0.03 and dot > 0.0:
            avg_l = (nl0[0] + nl1[0], nl0[1] + nl1[1])
            al = math.hypot(*avg_l) or 1.0
            scale = hw / al
            vl = bm.verts.new((px + avg_l[0] * scale, py + avg_l[1] * scale, z))
            vr = bm.verts.new((px - avg_l[0] * scale, py - avg_l[1] * scale, z))
            seg_el[prev_seg] = vl
            seg_sl[next_seg] = vl
            seg_er[prev_seg] = vr
            seg_sr[next_seg] = vr
            continue

        # Hairpin reversal: disconnect with round outer cap on each side
        if dot < -0.94:
            seg_el[prev_seg] = make_v((px, py), (nl0[0] * hw, nl0[1] * hw))
            seg_er[prev_seg] = make_v((px, py), (-nl0[0] * hw, -nl0[1] * hw))
            seg_sl[next_seg] = make_v((px, py), (nl1[0] * hw, nl1[1] * hw))
            seg_sr[next_seg] = make_v((px, py), (-nl1[0] * hw, -nl1[1] * hw))
            ang_out0 = math.atan2(-nl0[1], -nl0[0])
            ang_out1 = math.atan2(nl0[1], nl0[0])
            joint_arcs.append((px, py, seg_er[prev_seg], seg_el[prev_seg], ang_out0, ang_out1, True))
            continue

        # Compute miter direction on bisector
        bx, by = nl0[0] + nl1[0], nl0[1] + nl1[1]
        bl = math.hypot(bx, by)
        if bl > 1e-4:
            bx, by = bx / bl, by / bl
            denom = bx * nl0[0] + by * nl0[1]
            miter_len = hw / max(denom, 0.35)
            miter_len = min(miter_len, hw * 1.45)
        else:
            bx, by = nl0
            miter_len = hw

        if cross > 0:
            # Left turn: left side is INNER (single miter vertex), right side is OUTER (arc fan)
            vl_in = bm.verts.new((px + bx * miter_len, py + by * miter_len, z))
            seg_el[prev_seg] = vl_in
            seg_sl[next_seg] = vl_in
            # Keep right-side outer vertices perpendicular at the corner center for clean non-overlapping arc
            vr0 = make_v((px, py), (-nl0[0] * hw, -nl0[1] * hw))
            vr1 = make_v((px, py), (-nl1[0] * hw, -nl1[1] * hw))
            seg_er[prev_seg] = vr0
            seg_sr[next_seg] = vr1
            ang0 = math.atan2(-nl0[1], -nl0[0])
            ang1 = math.atan2(-nl1[1], -nl1[0])
            joint_arcs.append((px, py, vr0, vr1, ang0, ang1, True))
        else:
            # Right turn: right side is INNER (single miter vertex), left side is OUTER (arc fan)
            vr_in = bm.verts.new((px - bx * miter_len, py - by * miter_len, z))
            seg_er[prev_seg] = vr_in
            seg_sr[next_seg] = vr_in
            vl0 = make_v((px, py), (nl0[0] * hw, nl0[1] * hw))
            vl1 = make_v((px, py), (nl1[0] * hw, nl1[1] * hw))
            seg_el[prev_seg] = vl0
            seg_sl[next_seg] = vl1
            ang0 = math.atan2(nl0[1], nl0[0])
            ang1 = math.atan2(nl1[1], nl1[0])
            joint_arcs.append((px, py, vl1, vl0, ang1, ang0, True))

    # Create segment quads (CCW facing +Z: sr -> er -> el -> sl)
    for i in range(seg_count):
        if None in (seg_sr[i], seg_er[i], seg_el[i], seg_sl[i]):
            continue
        _safe_face(bm, (seg_sr[i], seg_er[i], seg_el[i], seg_sl[i]))

    # Add non-overlapping outer corner arc fans
    for cx, cy, va, vb, aa, ab, ccw in joint_arcs:
        add_arc_fan(cx, cy, va, vb, aa, ab, ccw)

    # Add rounded semicircle end caps on open polylines ONLY at dead-ends (zero overlap with segment quad)
    if not closed and cap_start:
        d0 = seg_dirs[0]
        nl0 = left_norm(d0)
        ang_l0 = math.atan2(nl0[1], nl0[0])
        ang_r0 = math.atan2(-nl0[1], -nl0[0])
        add_arc_fan(pts[0][0], pts[0][1], seg_sl[0], seg_sr[0], ang_l0, ang_r0, True)

    if not closed and cap_end:
        dl = seg_dirs[-1]
        nll = left_norm(dl)
        ang_rl = math.atan2(-nll[1], -nll[0])
        ang_ll = math.atan2(nll[1], nll[0])
        add_arc_fan(pts[-1][0], pts[-1][1], seg_er[-1], seg_el[-1], ang_rl, ang_ll, True)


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


def offset_open_polyline(pts: list[tuple[float, float]], offset_right: float) -> list[tuple[float, float]]:
    """Offset an open polyline along its right normal (ty, -tx) with clamped miters."""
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


def add_extruded_ribbon_to_bm(
    bm: bmesh.types.BMesh,
    pts: list[tuple[float, float]],
    width: float,
    z_base: float,
    z_top: float,
) -> None:
    """Create a smooth non-overlapping flat-topped curb/sidewalk strip with vertical side walls."""
    pts = clean_polyline(pts, closed=False, min_dist=0.10)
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
        # Top (+Z): left -> right -> next_right -> next_left? check:
        # for d=(1,0), left=(0,+hw), right=(0,-hw) -> (tr[i], tr[i+1], tl[i+1], tl[i]) is +Z
        _safe_face(bm, (tr[i], tr[i + 1], tl[i + 1], tl[i]))
        # Right outer wall (outward normal = right)
        _safe_face(bm, (br[i], br[i + 1], tr[i + 1], tr[i]))
        # Left inner wall (outward normal = left)
        _safe_face(bm, (bl[i + 1], bl[i], tl[i], tl[i + 1]))
    # End caps
    _safe_face(bm, (bl[0], br[0], tr[0], tl[0]))
    _safe_face(bm, (br[-1], bl[-1], tl[-1], tr[-1]))


def _seg_seg_dist_2d(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> float:
    """Exact minimum 2D distance between segments ab and cd (0.0 if intersecting)."""
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    def on_seg(p, q, r):
        return (min(p[0], r[0]) - 1e-6 <= q[0] <= max(p[0], r[0]) + 1e-6 and
                min(p[1], r[1]) - 1e-6 <= q[1] <= max(p[1], r[1]) + 1e-6)

    o1, o2 = orient(a, b, c), orient(a, b, d)
    o3, o4 = orient(c, d, a), orient(c, d, b)
    if (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0):
        return 0.0
    if abs(o1) < 1e-9 and on_seg(a, c, b):
        return 0.0
    if abs(o2) < 1e-9 and on_seg(a, d, b):
        return 0.0
    if abs(o3) < 1e-9 and on_seg(c, a, d):
        return 0.0
    if abs(o4) < 1e-9 and on_seg(c, b, d):
        return 0.0
    return min(
        closest_point_on_segment(a[0], a[1], c, d)[2],
        closest_point_on_segment(b[0], b[1], c, d)[2],
        closest_point_on_segment(c[0], c[1], a, b)[2],
        closest_point_on_segment(d[0], d[1], a, b)[2],
    )


def merge_degree2_chains(way_nid_lists: list[list[int]]) -> list[list[int]]:
    """Merge open OSM node-ID sequences that meet exclusively at degree-2 junctions."""
    adj: dict[int, list[int]] = defaultdict(list)
    closed_chains: list[list[int]] = []
    open_chains: list[list[int]] = []
    for nids in way_nid_lists:
        if len(nids) < 2:
            continue
        if len(nids) >= 4 and nids[0] == nids[-1]:
            closed_chains.append(list(nids))
        else:
            open_chains.append(list(nids))

    # Count all endpoint & interior occurrences so we never merge through a T/X junction
    node_count: dict[int, int] = defaultdict(int)
    for nids in closed_chains:
        for nid in nids[:-1]:
            node_count[nid] += 1
    for nids in open_chains:
        for nid in nids:
            node_count[nid] += 1

    # Only merge open chains whose shared endpoint occurs exactly twice overall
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
        # Remove old entries from active & end_index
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
    """Greedy graph coloring of ribbons whose segments overlap or approach within width+margin."""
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
                ax0, ax1 = (a[0], b[0]) if a[0] < b[0] else (b[0], a[0])
                ay0, ay1 = (a[1], b[1]) if a[1] < b[1] else (b[1], a[1])
                for sj in range(len(pj) - 1):
                    c, d = pj[sj], pj[sj + 1]
                    if ax1 + pad < min(c[0], d[0]) or max(c[0], d[0]) + pad < ax0:
                        continue
                    if ay1 + pad < min(c[1], d[1]) or max(c[1], d[1]) + pad < ay0:
                        continue
                    if _seg_seg_dist_2d(a, b, c, d) < pad:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                adj[i].add(j)
                adj[j].add(i)

    # Order highest-degree first for minimal color count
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


def offset_closed_polygon(pts: list[tuple[float, float]], offset: float) -> list[tuple[float, float]]:
    """Outward normal offset for a CCW closed polygon (positive = outward, negative = inward)."""
    pts = ensure_ccw(clean_polyline(pts, closed=True, min_dist=0.1))
    n = len(pts)
    if n < 3:
        return pts
    out = []
    for i in range(n):
        p_prev = pts[(i - 1) % n]
        p_cur = pts[i]
        p_next = pts[(i + 1) % n]
        d0 = _unit_dir(p_prev, p_cur)
        d1 = _unit_dir(p_cur, p_next)
        if d0 is None or d1 is None:
            out.append(p_cur)
            continue
        # Outward right normal for CCW polygon is (ty, -tx)
        n0 = (d0[1], -d0[0])
        n1 = (d1[1], -d1[0])
        bx, by = n0[0] + n1[0], n0[1] + n1[1]
        bl = math.hypot(bx, by)
        if bl < 1e-4:
            bx, by = n0
            ml = offset
        else:
            bx, by = bx / bl, by / bl
            denom = max(bx * n0[0] + by * n0[1], 0.35)
            ml = offset / denom
            ml = max(-abs(offset) * 1.8, min(abs(offset) * 1.8, ml))
        out.append((p_cur[0] + bx * ml, p_cur[1] + by * ml))
    return out


def finalize_bm_object(
    name: str,
    bm: bmesh.types.BMesh,
    material,
    collection,
    uv_scale: float = 10.0,
    ensure_up_flat: bool = False,
):
    """Assign planar world-space UVs, clean normals, and create a Blender mesh object."""
    if len(bm.faces) == 0:
        bm.free()
        return None
    bm.normal_update()
    if ensure_up_flat:
        for f in bm.faces:
            if f.normal.z < 0.0:
                f.normal_flip()
        bm.normal_update()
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
# Segment proximity helpers (for gate/crossing crosswalk placement)
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Main Build
# ---------------------------------------------------------------------------
def main() -> None:
    ensure_dirs()
    reset_scene()

    palette = get_ub_palette()
    # Dedicated subtle terrain ground materials matching Architectural Clean & Realistic palette
    mat_urban_ground = make_pbr_material("ub_urban_ground", (0.58, 0.56, 0.52, 1.0), roughness=0.92, metallic=0.0)
    mat_campus_ground = make_pbr_material("ub_campus_ground", (0.33, 0.44, 0.24, 1.0), roughness=0.94, metallic=0.0)

    col_terrain = get_or_create_collection("Terrain_Roads")
    nodes, ways, relations, raw = load_osm()
    landmarks_data = load_landmarks()

    clip_xmin, clip_xmax = GX_MIN + CLIP_PAD, GX_MAX - CLIP_PAD
    clip_ymin, clip_ymax = GY_MIN + CLIP_PAD, GY_MAX - CLIP_PAD

    # 1. Bundaran UB center from way/226021667
    bundaran_way = ways.get(WAY_BUNDARAN_UB)
    b_pts = [latlon_to_blender(*nodes[nid]) for nid in bundaran_way["nodes"][:-1] if nid in nodes]
    bcx = sum(p[0] for p in b_pts) / len(b_pts)
    bcy = sum(p[1] for p in b_pts) / len(b_pts)
    print(f"[INFO] Bundaran UB center: ({bcx:.2f}, {bcy:.2f})")

    # 2. Wide surrounding Malang horizon skirt (3200m x 3200m at z=-0.05) + base ground plane (1450m x 1250m)
    mat_horizon = make_pbr_material("ub_horizon_ground", (0.48, 0.49, 0.42, 1.0), roughness=0.95, metallic=0.0)
    bm_horizon = bmesh.new()
    h_half = 1600.0
    hv0 = bm_horizon.verts.new((GROUND_CX - h_half, GROUND_CY - h_half, -0.05))
    hv1 = bm_horizon.verts.new((GROUND_CX + h_half, GROUND_CY - h_half, -0.05))
    hv2 = bm_horizon.verts.new((GROUND_CX + h_half, GROUND_CY + h_half, -0.05))
    hv3 = bm_horizon.verts.new((GROUND_CX - h_half, GROUND_CY + h_half, -0.05))
    _safe_face(bm_horizon, (hv0, hv1, hv2, hv3))
    finalize_bm_object("Terrain_Horizon_Skirt", bm_horizon, mat_horizon, col_terrain, uv_scale=100.0)

    bm_ground = bmesh.new()
    v0 = bm_ground.verts.new((GX_MIN, GY_MIN, Z_GROUND))
    v1 = bm_ground.verts.new((GX_MAX, GY_MIN, Z_GROUND))
    v2 = bm_ground.verts.new((GX_MAX, GY_MAX, Z_GROUND))
    v3 = bm_ground.verts.new((GX_MIN, GY_MAX, Z_GROUND))
    _safe_face(bm_ground, (v0, v1, v2, v3))
    finalize_bm_object("Terrain_Ground", bm_ground, mat_urban_ground, col_terrain, uv_scale=50.0)

    # 3. Campus core subtle green park tint (relation/18177367 Universitas Brawijaya)
    bm_campus = bmesh.new()
    ub_rel = relations.get(REL_UB_CAMPUS)
    if ub_rel:
        for poly in relation_outer_polygons(ub_rel, ways, nodes):
            clipped = clip_polygon_aabb(poly, clip_xmin, clip_xmax, clip_ymin, clip_ymax)
            if len(clipped) >= 3:
                add_polygon_to_bm(bm_campus, clipped, Z_CAMPUS_TINT)
    finalize_bm_object("Terrain_Campus", bm_campus, mat_campus_ground, col_terrain, uv_scale=40.0)

    # 4. Water features (9 OSM waterway ways, degree-2 merged + dead-end caps + graph-colored Z)
    bm_water = bmesh.new()
    water_river_nids: list[list[int]] = []
    water_drain_nids: list[list[int]] = []
    water_count = 0
    for wid, w in ways.items():
        tags = w.get("tags", {})
        if "waterway" not in tags:
            continue
        raw_nids = [nid for nid in w.get("nodes", []) if nid in nodes]
        if len(raw_nids) < 2:
            continue
        water_count += 1
        if tags["waterway"] == "river":
            water_river_nids.append(raw_nids)
        else:
            water_drain_nids.append(raw_nids)

    water_z_step = 0.003
    cursor_z = 0.018
    for nid_lists, width in ((water_river_nids, 14.0), (water_drain_nids, 2.2)):
        merged = merge_degree2_chains(nid_lists)
        wpad = width * 0.5 + 0.2
        ndeg: dict[int, int] = defaultdict(int)
        for ch in merged:
            for nid in (ch[:-1] if len(ch) >= 4 and ch[0] == ch[-1] else ch):
                ndeg[nid] += 1
        ch_items: list[tuple[list[tuple[float, float]], bool, bool, bool]] = []
        for ch in merged:
            pts = [latlon_to_blender(*nodes[nid]) for nid in ch]
            if len(ch) >= 4 and ch[0] == ch[-1]:
                cp = clean_polyline(pts, closed=True, min_dist=0.05)
                if len(cp) >= 3:
                    ch_items.append((cp, True, False, False))
            else:
                clipped = clip_polyline_aabb(pts, GX_MIN + wpad, GX_MAX - wpad, GY_MIN + wpad, GY_MAX - wpad)
                for sub in clipped:
                    s_orig = math.hypot(sub[0][0] - pts[0][0], sub[0][1] - pts[0][1]) < 0.2
                    e_orig = math.hypot(sub[-1][0] - pts[-1][0], sub[-1][1] - pts[-1][1]) < 0.2
                    ch_items.append((sub, False, s_orig and ndeg[ch[0]] == 1, e_orig and ndeg[ch[-1]] == 1))
        colors, ncols = graph_color_ribbons([it[0] for it in ch_items], width=width, margin=0.2)
        for (pts, is_cl, cs, ce), c in zip(ch_items, colors):
            add_ribbon_to_bm(bm_water, pts, width=width, z=cursor_z + c * water_z_step, closed=is_cl, cap_start=cs, cap_end=ce)
        cursor_z += max(1, ncols) * water_z_step + 0.004

    # Bundaran Tugu UB fountain basin/water is modeled inside Hero_Tugu_Bundaran_UB (r=6.2m)
    finalize_bm_object("Water_Features", bm_water, palette["ub_water"], col_terrain, uv_scale=12.0, ensure_up_flat=True)

    # 5. Green areas (all 21 OSM green areas, sorted largest-first so nested pitches sit cleanly above)
    bm_green = bmesh.new()
    bm_green_light = bmesh.new()
    bm_lap_grass = bmesh.new()
    bm_lap_paving = bmesh.new()
    bm_lap_accent = bmesh.new()
    green_count = 0
    green_dark_polys: list[tuple[float, list[tuple[float, float]]]] = []
    green_light_polys: list[tuple[float, list[tuple[float, float]]]] = []
    lap_outer_poly: list[tuple[float, float]] | None = None

    def _poly_abs_area(p: list[tuple[float, float]]) -> float:
        s = 0.0
        n = len(p)
        for i in range(n):
            x1, y1 = p[i]
            x2, y2 = p[(i + 1) % n]
            s += x1 * y2 - x2 * y1
        return abs(0.5 * s)

    for wid, w in ways.items():
        tags = w.get("tags", {})
        leisure = tags.get("leisure")
        landuse = tags.get("landuse")
        if leisure not in GREEN_LEISURE and landuse not in GREEN_LANDUSE:
            continue
        pts = [latlon_to_blender(*nodes[nid]) for nid in w.get("nodes", []) if nid in nodes]
        pts = clean_polyline(pts, closed=True, min_dist=0.05)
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

    z_green_cur = max(0.030, cursor_z + 0.004)
    for idx, (_, poly) in enumerate(sorted(green_dark_polys, key=lambda x: -x[0])):
        add_polygon_to_bm(bm_green, poly, z_green_cur + (idx % 4) * 0.0015)
    z_green_light_cur = z_green_cur + 0.008
    for idx, (_, poly) in enumerate(sorted(green_light_polys, key=lambda x: -x[0])):
        add_polygon_to_bm(bm_green_light, poly, z_green_light_cur + (idx % 4) * 0.0015)
    z_lap_grass = z_green_light_cur + 0.008
    if lap_outer_poly:
        lap_inner = offset_closed_polygon(lap_outer_poly, -1.3)
        add_polygon_to_bm(bm_lap_grass, lap_inner, z_lap_grass)

    finalize_bm_object("Green_Areas", bm_green, palette["ub_grass"], col_terrain, uv_scale=15.0)
    finalize_bm_object("Green_Areas_Light", bm_green_light, palette["ub_grass_light"], col_terrain, uv_scale=15.0)
    finalize_bm_object("Lapangan_Rektorat", bm_lap_grass, palette["ub_grass_light"], col_terrain, uv_scale=12.0)

    # 6. Pre-index drivable road node sharing (to leave clean openings in sidewalks & dashes)
    node_drivable_ways: dict[int, set[int]] = defaultdict(set)
    node_major_ways: dict[int, set[int]] = defaultdict(set)
    bundaran_nids = set(bundaran_way.get("nodes", []))
    highway_ways: list[tuple[int, dict]] = []
    tier_nid_lists: dict[str, list[list[int]]] = defaultdict(list)
    road_counts: dict[str, int] = defaultdict(int)

    for wid, w in ways.items():
        hw = w.get("tags", {}).get("highway")
        if not hw:
            continue
        highway_ways.append((wid, w))
        road_counts[hw] += 1
        if hw in DRIVABLE_CLASSES:
            for nid in w.get("nodes", []):
                node_drivable_ways[nid].add(wid)
        if hw in ("primary", "primary_link", "secondary"):
            for nid in w.get("nodes", []):
                node_major_ways[nid].add(wid)
        if wid == WAY_BUNDARAN_UB:
            continue
        raw_nids = [nid for nid in w.get("nodes", []) if nid in nodes]
        if len(raw_nids) < 2:
            continue
        if hw in ("primary", "primary_link"):
            tier_nid_lists["primary" if hw == "primary" else "primary_link"].append(raw_nids)
        elif hw == "secondary":
            tier_nid_lists["secondary"].append(raw_nids)
        elif hw == "service":
            tier_nid_lists["service"].append(raw_nids)
        elif hw in ("residential", "living_street"):
            tier_nid_lists["residential"].append(raw_nids)
        elif hw in WALKWAY_CLASSES:
            tier_nid_lists["walkway"].append(raw_nids)

    # 7. Roads, walkways, curbs, sidewalks, and markings (merged + dead-end caps + graph-colored Z)
    bm_primary = bmesh.new()
    bm_secondary = bmesh.new()
    bm_service = bmesh.new()
    bm_residential = bmesh.new()
    bm_walkways = bmesh.new()
    bm_curbs = bmesh.new()
    bm_markings = bmesh.new()

    crosswalk_candidates: list[tuple[tuple[float, float], tuple[float, float], float]] = []

    def add_dashed_centerline(
        bm: bmesh.types.BMesh,
        chain: list[tuple[float, float]],
        dash_len: float,
        gap_len: float,
        width: float,
        z: float,
        skip_pts: list[tuple[float, float]] | None = None,
        skip_radius: float = 6.5,
    ) -> None:
        period = dash_len + gap_len
        for i in range(len(chain) - 1):
            a, b = chain[i], chain[i + 1]
            dx, dy = b[0] - a[0], b[1] - a[1]
            seg_len = math.hypot(dx, dy)
            if seg_len < 0.5:
                continue
            tx, ty = dx / seg_len, dy / seg_len
            n_periods = int(math.ceil(seg_len / period)) + 1
            for k in range(n_periods):
                s0 = k * period
                s1 = min(s0 + dash_len, seg_len)
                if s1 - s0 >= 0.45:
                    mid = 0.5 * (s0 + s1)
                    mx, my = a[0] + tx * mid, a[1] + ty * mid
                    if skip_pts and any(math.hypot(mx - sx, my - sy) < skip_radius for sx, sy in skip_pts):
                        continue
                    add_rect_oriented_to_bm(bm, mx, my, (tx, ty), s1 - s0, width, z)
                if s0 + period >= seg_len:
                    break

    def build_road_tier(
        nid_lists: list[list[int]],
        bm_target: bmesh.types.BMesh,
        width: float,
        z_base: float,
        z_step: float = 0.003,
        extra_shared_nids: set[int] | None = None,
        label: str = "",
    ) -> tuple[float, list[tuple[list[tuple[float, float]], bool, int]]]:
        """Merge degree-2 chains, cap true dead-ends only, graph-color Z for zero coplanar overlap."""
        merged = merge_degree2_chains(nid_lists)
        ndeg: dict[int, int] = defaultdict(int)
        for ch in merged:
            seq = ch[:-1] if len(ch) >= 4 and ch[0] == ch[-1] else ch
            for nid in seq:
                ndeg[nid] += 1
        rpad = width * 0.5 + 0.1
        ch_items: list[tuple[list[tuple[float, float]], bool, bool, bool]] = []
        for ch in merged:
            pts = [latlon_to_blender(*nodes[nid]) for nid in ch]
            if len(ch) >= 4 and ch[0] == ch[-1]:
                cp = clean_polyline(pts, closed=True, min_dist=0.05)
                if len(cp) >= 3:
                    ch_items.append((cp, True, False, False))
            else:
                clipped = clip_polyline_aabb(pts, GX_MIN + rpad, GX_MAX - rpad, GY_MIN + rpad, GY_MAX - rpad)
                for sub in clipped:
                    if len(sub) < 2:
                        continue
                    s_orig = math.hypot(sub[0][0] - pts[0][0], sub[0][1] - pts[0][1]) < 0.25
                    e_orig = math.hypot(sub[-1][0] - pts[-1][0], sub[-1][1] - pts[-1][1]) < 0.25
                    s_free = s_orig and ndeg[ch[0]] == 1 and (not extra_shared_nids or ch[0] not in extra_shared_nids)
                    e_free = e_orig and ndeg[ch[-1]] == 1 and (not extra_shared_nids or ch[-1] not in extra_shared_nids)
                    ch_items.append((sub, False, s_free, e_free))
        colors, ncols = graph_color_ribbons([it[0] for it in ch_items], width=width, margin=0.25)
        out_chains: list[tuple[list[tuple[float, float]], bool, int]] = []
        for (pts, is_cl, cs, ce), c in zip(ch_items, colors):
            zc = z_base + c * z_step
            add_ribbon_to_bm(bm_target, pts, width=width, z=zc, closed=is_cl, cap_start=cs, cap_end=ce)
            out_chains.append((pts, is_cl, c))
        z_top = z_base + max(0, ncols - 1) * z_step
        print(f"[TIER] {label:<14} chains={len(ch_items):3d} colors={ncols:2d} z=[{z_base:.4f}, {z_top:.4f}]")
        return z_top, out_chains

    # Strict tier Z stacking (zero cross-tier overlap, zero intra-tier coplanar overlap)
    road_z_step = 0.003
    z_res_base = max(0.056, z_lap_grass + 0.008)
    z_res_top, _ = build_road_tier(
        tier_nid_lists["residential"], bm_residential, width=5.0, z_base=z_res_base, z_step=road_z_step, label="residential"
    )

    z_srv_base = z_res_top + 0.005
    z_srv_top, srv_chains = build_road_tier(
        tier_nid_lists["service"],
        bm_service,
        width=6.5,
        z_base=z_srv_base,
        z_step=road_z_step,
        extra_shared_nids=bundaran_nids,
        label="service",
    )
    for ch, is_cl, _ in srv_chains:
        n_seg = len(ch) if is_cl else len(ch) - 1
        for i in range(n_seg):
            crosswalk_candidates.append((ch[i], ch[(i + 1) % len(ch)], 6.5))

    # Bundaran Tugu UB circular asphalt ring slightly BELOW service spokes? No, slightly ABOVE so ring curve is crisp & seamless
    z_bundaran_road = z_srv_top + 0.004
    add_ring_to_bm(bm_service, bcx, bcy, BUNDARAN_R_INNER, BUNDARAN_R_OUTER, z_top=z_bundaran_road, segs=BUNDARAN_SEGS)

    z_sec_base = z_bundaran_road + 0.005
    z_sec_top, sec_chains = build_road_tier(
        tier_nid_lists["secondary"], bm_secondary, width=9.5, z_base=z_sec_base, z_step=road_z_step, label="secondary"
    )
    for ch, is_cl, _ in sec_chains:
        n_seg = len(ch) if is_cl else len(ch) - 1
        for i in range(n_seg):
            crosswalk_candidates.append((ch[i], ch[(i + 1) % len(ch)], 9.5))

    z_pri_link_base = z_sec_top + 0.005
    z_pri_link_top, _ = build_road_tier(
        tier_nid_lists["primary_link"], bm_primary, width=13.0, z_base=z_pri_link_base, z_step=road_z_step, label="primary_link"
    )

    z_pri_base = z_pri_link_top + 0.005
    z_pri_top, pri_chains = build_road_tier(
        tier_nid_lists["primary"], bm_primary, width=13.0, z_base=z_pri_base, z_step=road_z_step, label="primary"
    )
    for ch, is_cl, _ in pri_chains:
        n_seg = len(ch) if is_cl else len(ch) - 1
        for i in range(n_seg):
            crosswalk_candidates.append((ch[i], ch[(i + 1) % len(ch)], 13.0))

    # Markings strictly above ALL roads; crosswalk bars +0.004 above center dashes
    z_markings_dash = z_pri_top + 0.008
    z_markings_cw = z_markings_dash + 0.004
    major_ix_pts = [
        latlon_to_blender(*nodes[nid])
        for nid, wids in node_major_ways.items()
        if len(wids) >= 2 and nid in nodes
    ]
    for ch, is_cl, c in pri_chains:
        add_dashed_centerline(bm_markings, ch, dash_len=3.6, gap_len=3.6, width=0.20, z=z_markings_dash + (c % 2) * 0.001, skip_pts=major_ix_pts, skip_radius=7.0)
    for ch, is_cl, c in sec_chains:
        add_dashed_centerline(bm_markings, ch, dash_len=3.0, gap_len=4.0, width=0.16, z=z_markings_dash + (c % 2) * 0.001, skip_pts=major_ix_pts, skip_radius=6.0)

    # Bundaran circular dashed divider line along roundabout midpoint radius
    r_mid = 0.5 * (BUNDARAN_R_INNER + BUNDARAN_R_OUTER)
    n_dashes = 28
    for i in range(n_dashes):
        a = (2.0 * math.pi * i) / n_dashes
        cx = bcx + math.cos(a) * r_mid
        cy = bcy + math.sin(a) * r_mid
        tangent = (-math.sin(a), math.cos(a))
        add_rect_oriented_to_bm(bm_markings, cx, cy, tangent, 2.2, 0.16, z_markings_dash)

    # Lapangan Rektorat perimeter paving & brick accent border strictly above road markings
    z_lap_paving = z_markings_cw + 0.006
    z_lap_accent = z_lap_paving + 0.005
    if lap_outer_poly:
        add_ribbon_to_bm(bm_lap_paving, lap_outer_poly, width=3.8, z=z_lap_paving, closed=True, round_caps=False)
        accent_ring = offset_closed_polygon(lap_outer_poly, -1.35)
        add_ribbon_to_bm(bm_lap_accent, accent_ring, width=0.95, z=z_lap_accent, closed=True, round_caps=False)
    finalize_bm_object("Lapangan_Rektorat_Paving", bm_lap_paving, palette["ub_paving"], col_terrain, uv_scale=6.0, ensure_up_flat=True)
    finalize_bm_object("Lapangan_Rektorat_Accent", bm_lap_accent, palette["ub_paving_accent"], col_terrain, uv_scale=4.0, ensure_up_flat=True)

    # Walkways (footway/pedestrian/cycleway/path/steps) merged + dead-end caps + graph-colored Z
    z_walk_base = z_lap_accent + 0.006
    z_walk_top, _ = build_road_tier(
        tier_nid_lists["walkway"], bm_walkways, width=2.4, z_base=z_walk_base, z_step=0.003, label="walkway"
    )

    # Smooth continuous raised curbs & sidewalks along primary road segments (trimmed at intersections)
    z_sidewalk_top = z_walk_top + 0.008
    z_curb_top = z_sidewalk_top + 0.020
    sw_chains_raw: list[list[tuple[float, float]]] = []
    for ch in merge_degree2_chains(tier_nid_lists["primary"]):
        cur_sub: list[tuple[float, float]] = []
        for i in range(len(ch) - 1):
            n0, n1 = ch[i], ch[i + 1]
            p0 = latlon_to_blender(*nodes[n0])
            p1 = latlon_to_blender(*nodes[n1])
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
            else:
                if not cur_sub:
                    cur_sub = [sa, sb]
                else:
                    cur_sub.append(sb)
            if ix1:
                if len(cur_sub) >= 2:
                    sw_chains_raw.append(cur_sub)
                cur_sub = []
        if len(cur_sub) >= 2:
            sw_chains_raw.append(cur_sub)

    sw_curb_items: list[tuple[list[tuple[float, float]], list[tuple[float, float]]]] = []
    for sub in sw_chains_raw:
        for side in (-1.0, 1.0):
            curb_line = offset_open_polyline(sub, side * 6.80)
            sw_line = offset_open_polyline(sub, side * 8.10)
            if len(curb_line) >= 2 and len(sw_line) >= 2:
                sw_curb_items.append((curb_line, sw_line))

    sw_colors, sw_ncols = graph_color_ribbons([it[1] for it in sw_curb_items], width=2.4, margin=0.8)
    cb_colors, cb_ncols = graph_color_ribbons([it[0] for it in sw_curb_items], width=1.0, margin=0.6)
    z_curb_top = z_sidewalk_top + max(1, sw_ncols) * 0.002 + 0.015
    for (curb_line, sw_line), sc, cc in zip(sw_curb_items, sw_colors, cb_colors):
        add_extruded_ribbon_to_bm(bm_walkways, sw_line, width=2.00, z_base=0.0, z_top=z_sidewalk_top + sc * 0.002)
        add_extruded_ribbon_to_bm(bm_curbs, curb_line, width=0.60, z_base=0.0, z_top=z_curb_top + cc * 0.002)
    print(f"[TIER] {'sidewalk':<14} strips={len(sw_curb_items):3d} colors={sw_ncols:2d} z=[{z_sidewalk_top:.4f}, {z_sidewalk_top + max(0, sw_ncols - 1) * 0.002:.4f}]")
    print(f"[TIER] {'curb':<14} strips={len(sw_curb_items):3d} colors={cb_ncols:2d} z=[{z_curb_top:.4f}, {z_curb_top + max(0, cb_ncols - 1) * 0.002:.4f}]")

    print(f"[STACK] markings=[{z_markings_dash:.4f}, {z_markings_cw:.4f}] lap_paving={z_lap_paving:.4f} sidewalk={z_sidewalk_top:.4f} curb={z_curb_top:.4f}")

    # 8. Bundaran inner concrete curb ring & green planter island
    # Outer margin ring (r=12.55..14.30m) sits at z=0.250 meeting hero-landmarks' charcoal granite wall (r=12.6m, z=0.25..1.15m);
    # inner core disc (r=0..12.55m) drops 1.5cm to z=0.235 to guarantee zero Z-fighting against any z=0.25 granite plaza floor!
    add_ring_to_bm(bm_curbs, bcx, bcy, BUNDARAN_CURB_INNER, BUNDARAN_R_INNER, z_top=0.28, segs=BUNDARAN_SEGS, z_bottom=0.0)
    bm_bundaran = bmesh.new()
    add_ring_to_bm(bm_bundaran, bcx, bcy, 12.55, BUNDARAN_CURB_INNER, z_top=0.25, segs=BUNDARAN_SEGS, z_bottom=0.0)
    add_disc_to_bm(bm_bundaran, bcx, bcy, 12.55, z_top=0.235, segs=BUNDARAN_SEGS)
    # Connect tiny 1.5cm riser wall along r=12.55 so there is never a seam crack
    add_ring_to_bm(bm_bundaran, bcx, bcy, 12.54, 12.55, z_top=0.25, segs=BUNDARAN_SEGS, z_bottom=0.235, cap_top=False)
    finalize_bm_object("Bundaran_Island", bm_bundaran, palette["ub_grass_light"], col_terrain, uv_scale=8.0)

    # 8b. Alternating UB blue & yellow painted curb blocks along central Rektorat / Bundaran / FEB / Gapura Veteran avenue
    AVENUE_CURB_WAYS = {
        1421404613, 1483479238,  # Jalan Depan Rektorat
        226021668, 305653293,    # North & South Lapangan Rektorat
        234079195, 1037068462,   # Bundaran <-> FEB avenue
        226021662, 232724452,    # Bundaran <-> Gapura Veteran main avenue
    }
    bm_curb_blue = bmesh.new()
    bm_curb_yellow = bmesh.new()
    ub_curb_blocks = 0
    block_len = 2.2
    curb_offset = 3.52   # just outside 6.5m service asphalt edge (3.25m)
    curb_width = 0.44
    curb_z_top = 0.215
    placed_curb_centers: list[tuple[float, float]] = []

    # Pre-collect avenue segments so curb blocks never land on top of parallel/crossing asphalt
    avenue_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for wid in sorted(AVENUE_CURB_WAYS):
        w = ways.get(wid)
        if not w:
            continue
        raw_nids = [nid for nid in w.get("nodes", []) if nid in nodes]
        for i in range(len(raw_nids) - 1):
            avenue_segs.append((latlon_to_blender(*nodes[raw_nids[i]]), latlon_to_blender(*nodes[raw_nids[i + 1]])))

    for wid in sorted(AVENUE_CURB_WAYS):
        w = ways.get(wid)
        if not w:
            continue
        raw_nids = [nid for nid in w.get("nodes", []) if nid in nodes]
        for i in range(len(raw_nids) - 1):
            n0, n1 = raw_nids[i], raw_nids[i + 1]
            p0 = latlon_to_blender(*nodes[n0])
            p1 = latlon_to_blender(*nodes[n1])
            d = _unit_dir(p0, p1)
            if d is None:
                continue
            seg_len = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            trim0 = 6.2 if len(node_drivable_ways.get(n0, ())) > 1 else 0.0
            trim1 = 6.2 if len(node_drivable_ways.get(n1, ())) > 1 else 0.0
            if seg_len - trim0 - trim1 < block_len:
                continue
            n_blocks = int((seg_len - trim0 - trim1) / block_len)
            tx, ty = d
            nx, ny = ty, -tx  # right normal
            for side in (-1.0, 1.0):
                for b_idx in range(n_blocks):
                    s0 = trim0 + b_idx * block_len
                    s1 = s0 + block_len - 0.03  # tiny 3cm gap avoids coplanar end-face overlap
                    sm = 0.5 * (s0 + s1)
                    mx = p0[0] + tx * sm + nx * (side * curb_offset)
                    my = p0[1] + ty * sm + ny * (side * curb_offset)
                    # Keep Bundaran ring & Jl. Veteran primary road corridor clear
                    if math.hypot(mx - bcx, my - bcy) < BUNDARAN_R_OUTER + 1.2:
                        continue
                    if my < -355.0:
                        continue
                    # Skip if overlapping another avenue segment's asphalt or an already-placed curb block
                    if any(closest_point_on_segment(mx, my, a, b)[2] < 3.30 for a, b in avenue_segs):
                        continue
                    if any(math.hypot(mx - px, my - py) < 2.10 for px, py in placed_curb_centers):
                        continue
                    placed_curb_centers.append((mx, my))
                    sa = (p0[0] + tx * s0 + nx * (side * curb_offset), p0[1] + ty * s0 + ny * (side * curb_offset))
                    sb = (p0[0] + tx * s1 + nx * (side * curb_offset), p0[1] + ty * s1 + ny * (side * curb_offset))
                    target_bm = bm_curb_blue if ((b_idx + (0 if side > 0 else 1)) % 2 == 0) else bm_curb_yellow
                    add_extruded_ribbon_to_bm(target_bm, [sa, sb], width=curb_width, z_base=0.0, z_top=curb_z_top)
                    ub_curb_blocks += 1

    finalize_bm_object("Curbs_UB_Blue", bm_curb_blue, palette["curb_ub_blue"], col_terrain, uv_scale=4.0)
    finalize_bm_object("Curbs_UB_Yellow", bm_curb_yellow, palette["curb_ub_yellow"], col_terrain, uv_scale=4.0)
    print(f"[INFO] UB painted curb blocks (blue/yellow alternating): {ub_curb_blocks}")

    # 9. Crosswalk zebra bars at main campus gates & OSM crossing nodes on major roads
    placed_crosswalks: list[tuple[float, float]] = []

    def try_place_crosswalk(qx: float, qy: float, max_dist: float, major_only: bool) -> bool:
        best = None
        for a, b, rw in crosswalk_candidates:
            if major_only and rw < 8.0:
                continue
            cx, cy, dist, _, tdir = closest_point_on_segment(qx, qy, a, b)
            if dist <= max_dist and (best is None or dist < best[2]):
                best = (cx, cy, dist, rw, tdir)
        if best is None:
            return False
        cx, cy, _, rw, tdir = best
        if any(math.hypot(cx - px, cy - py) < 14.0 for px, py in placed_crosswalks):
            return False
        placed_crosswalks.append((cx, cy))
        nx, ny = -tdir[1], tdir[0]
        usable_w = max(3.0, rw - 1.4)
        bar_pitch = 1.05
        n_bars = max(3, int(usable_w / bar_pitch))
        start = -0.5 * (n_bars - 1) * bar_pitch
        for k in range(n_bars):
            off = start + k * bar_pitch
            add_rect_oriented_to_bm(bm_markings, cx + nx * off, cy + ny * off, tdir, 3.0, 0.52, z_markings_cw)
        return True

    cw_count = 0
    for lm in landmarks_data.get("landmarks", []):
        if lm.get("category") == "gerbang":
            if try_place_crosswalk(lm["localX"], lm["blenderY"], max_dist=38.0, major_only=False):
                cw_count += 1
    for el in raw.get("elements", []):
        if el.get("type") == "node" and el.get("tags", {}).get("highway") == "crossing":
            qx, qy = latlon_to_blender(el["lat"], el["lon"])
            if clip_xmin <= qx <= clip_xmax and clip_ymin <= qy <= clip_ymax:
                if try_place_crosswalk(qx, qy, max_dist=6.0, major_only=True):
                    cw_count += 1

    # Finalize merged road & walkway objects
    finalize_bm_object("Roads_Primary", bm_primary, palette["ub_asphalt_dark"], col_terrain, uv_scale=10.0, ensure_up_flat=True)
    finalize_bm_object("Roads_Secondary", bm_secondary, palette["ub_asphalt"], col_terrain, uv_scale=10.0, ensure_up_flat=True)
    finalize_bm_object("Roads_Service", bm_service, palette["ub_asphalt"], col_terrain, uv_scale=10.0, ensure_up_flat=True)
    finalize_bm_object("Roads_Residential", bm_residential, palette["ub_asphalt"], col_terrain, uv_scale=10.0, ensure_up_flat=True)
    finalize_bm_object("Walkways_Paving", bm_walkways, palette["ub_paving"], col_terrain, uv_scale=6.0)
    finalize_bm_object("Walkways_Curbs", bm_curbs, palette["ub_concrete"], col_terrain, uv_scale=6.0)
    finalize_bm_object("Roads_Markings", bm_markings, palette["ub_road_line"], col_terrain, uv_scale=4.0, ensure_up_flat=True)

    # Save .blend and export uncompressed float32 .glb (Draco 14-bit quantizes Z by ~8.9cm across 1.45km bbox!)
    blend_path = save_blend(MODULES_DIR / "ub_terrain_roads.blend")
    glb_path = export_glb(EXPORTS_DIR / "ub-terrain-roads.glb", draco=False)

    # Report summary stats
    total_objs = 0
    total_verts = 0
    total_tris = 0
    min_v = [1e9, 1e9, 1e9]
    max_v = [-1e9, -1e9, -1e9]
    print("\n=== UB TERRAIN & ROADS SUMMARY ===")
    for obj in sorted(bpy.data.objects, key=lambda o: o.name):
        if obj.type != "MESH":
            continue
        total_objs += 1
        me = obj.data
        nv = len(me.vertices)
        me.calc_loop_triangles()
        nt = len(me.loop_triangles)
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
    print(f"Highways processed: {sum(road_counts.values())} -> {dict(road_counts)}")
    print(f"Green areas: {green_count} | Waterway ways: {water_count} (Bundaran pond handled by Hero_Tugu_Bundaran_UB) | Crosswalks: {cw_count}")
    print(f"World bbox: x:[{min_v[0]:.2f}, {max_v[0]:.2f}] y:[{min_v[1]:.2f}, {max_v[1]:.2f}] z:[{min_v[2]:.3f}, {max_v[2]:.3f}]")
    print(f"Saved blend: {blend_path}")
    print(f"Exported GLB: {glb_path} ({glb_size / 1024:.1f} KB / {glb_size / (1024 * 1024):.3f} MB)")


if __name__ == "__main__":
    main()
