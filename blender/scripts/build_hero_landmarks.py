"""Build high-detail Architectural Clean & Realistic hero landmarks for Kampus I UB (Blender 5.3+).

Covers ALL IDs in HERO_OSM_WAYS and HERO_OSM_RELATIONS plus the Bundaran Tugu UB monument.
Exports:
  - blender/modules/ub_hero_landmarks.blend
  - blender/exports/ub-hero-landmarks.glb
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector, geometry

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

OUTPUT_BLEND = MODULES_DIR / "ub_hero_landmarks.blend"
OUTPUT_GLB = EXPORTS_DIR / "ub-hero-landmarks.glb"


# ---------------------------------------------------------------------------
# Multi-material Landmark Mesh Builder
# ---------------------------------------------------------------------------

class LandmarkBuilder:
    """Accumulates clean bmesh geometry across multiple materials into one object."""

    def __init__(self, name: str, palette: dict[str, object], collection):
        self.name = name
        self.palette = palette
        self.collection = collection
        self.bm = bmesh.new()
        self.mat_order: list[str] = []
        self.mat_idx: dict[str, int] = {}

    def _mi(self, mat_name: str) -> int:
        if mat_name not in self.mat_idx:
            self.mat_idx[mat_name] = len(self.mat_order)
            self.mat_order.append(mat_name)
        return self.mat_idx[mat_name]

    def _tag_faces(self, faces, mat_name: str, smooth: bool = False):
        mi = self._mi(mat_name)
        for f in faces:
            if f.is_valid:
                f.material_index = mi
                f.smooth = smooth

    def add_box(
        self,
        center: tuple[float, float, float],
        size: tuple[float, float, float],
        mat: str,
        xform: Matrix | None = None,
        smooth: bool = False,
    ):
        sx, sy, sz = size
        m = Matrix.Translation(center) @ Matrix.Diagonal((sx, sy, sz, 1.0))
        if xform is not None:
            m = xform @ m
        ret = bmesh.ops.create_cube(self.bm, size=1.0, matrix=m)
        verts = ret["verts"]
        faces = {f for v in verts for f in v.link_faces}
        self._tag_faces(faces, mat, smooth=smooth)
        return verts

    def add_cylinder(
        self,
        base_center: tuple[float, float, float],
        radius_bottom: float,
        radius_top: float,
        height: float,
        segments: int,
        mat: str,
        xform: Matrix | None = None,
        cap_ends: bool = True,
        smooth: bool = True,
    ):
        cx, cy, cz = base_center
        m = Matrix.Translation((cx, cy, cz + height * 0.5))
        if xform is not None:
            m = xform @ m
        ret = bmesh.ops.create_cone(
            self.bm,
            cap_ends=cap_ends,
            cap_tris=False,
            segments=segments,
            radius1=radius_bottom,
            radius2=radius_top,
            depth=height,
            matrix=m,
        )
        verts = ret["verts"]
        faces = {f for v in verts for f in v.link_faces}
        mi = self._mi(mat)
        for f in faces:
            f.material_index = mi
            # Keep flat caps unsmoothed so rim normals stay crisp
            f.smooth = smooth and abs(f.normal.z) < 0.85 if xform is None else smooth
        return verts

    def add_uv_dome(
        self,
        center: tuple[float, float, float],
        radius_xy: float,
        radius_z: float,
        u_segs: int,
        v_segs: int,
        mat: str,
        rib_mat: str | None = None,
        rib_count: int = 0,
        rib_amp: float = 0.0,
        xform: Matrix | None = None,
        onion_pinch: float = 0.0,
    ):
        """Build a clean ribbed or smooth hemispherical / slightly pointed Islamic dome."""
        cx, cy, cz = center
        rings = []
        for iv in range(v_segs):
            t = iv / float(v_segs)  # 0 equator -> 1 apex
            phi = t * (math.pi * 0.5)
            r_base = math.cos(phi)
            # Subtle graceful pointed profile
            if onion_pinch > 0.0:
                r_base = r_base ** (1.0 - onion_pinch * 0.35) * (1.0 + onion_pinch * 0.14 * math.sin(t * math.pi))
                if t > 0.72:
                    r_base *= max(0.0, 1.0 - ((t - 0.72) / 0.28) ** 2 * 0.38)
            z_off = math.sin(phi) * radius_z + (onion_pinch * 0.12 * radius_z * (t ** 2))
            ring = []
            for iu in range(u_segs):
                theta = (iu / float(u_segs)) * math.tau
                rib = 0.0
                if rib_count > 0 and rib_amp > 0.0:
                    rib = rib_amp * abs(math.cos(theta * rib_count * 0.5)) * math.cos(phi)
                rr = r_base * radius_xy + rib
                pt = Vector((cx + rr * math.cos(theta), cy + rr * math.sin(theta), cz + z_off))
                if xform is not None:
                    pt = xform @ pt
                ring.append(self.bm.verts.new(pt))
            rings.append(ring)

        apex_pt = Vector((cx, cy, cz + radius_z * (1.0 + onion_pinch * 0.12)))
        if xform is not None:
            apex_pt = xform @ apex_pt
        apex = self.bm.verts.new(apex_pt)

        mi_main = self._mi(mat)
        mi_rib = self._mi(rib_mat) if rib_mat else mi_main

        for iv in range(v_segs - 1):
            r0, r1 = rings[iv], rings[iv + 1]
            for iu in range(u_segs):
                jn = (iu + 1) % u_segs
                try:
                    f = self.bm.faces.new((r0[iu], r0[jn], r1[jn], r1[iu]))
                    use_rib = rib_mat is not None and rib_count > 0 and (iu % max(1, u_segs // rib_count) == 0)
                    f.material_index = mi_rib if use_rib else mi_main
                    f.smooth = True
                except ValueError:
                    pass

        top_ring = rings[-1]
        for iu in range(u_segs):
            jn = (iu + 1) % u_segs
            try:
                f = self.bm.faces.new((top_ring[iu], top_ring[jn], apex))
                f.material_index = mi_main
                f.smooth = True
            except ValueError:
                pass

    def add_prism(
        self,
        pts_2d: list[tuple[float, float]],
        z_bot: float,
        z_top: float,
        mat_wall: str,
        mat_top: str | None = None,
        xform: Matrix | None = None,
        include_bot: bool = False,
        smooth_walls: bool = False,
    ):
        pts = ensure_ccw(clean_polyline(pts_2d, closed=True))
        if len(pts) < 3 or z_top <= z_bot + 1e-4:
            return
        bv = []
        tv = []
        for x, y in pts:
            p0 = Vector((x, y, z_bot))
            p1 = Vector((x, y, z_top))
            if xform is not None:
                p0 = xform @ p0
                p1 = xform @ p1
            bv.append(self.bm.verts.new(p0))
            tv.append(self.bm.verts.new(p1))
        n = len(pts)
        mi_w = self._mi(mat_wall)
        mi_t = self._mi(mat_top if mat_top else mat_wall)
        for i in range(n):
            j = (i + 1) % n
            try:
                f = self.bm.faces.new((bv[i], bv[j], tv[j], tv[i]))
                f.material_index = mi_w
                f.smooth = smooth_walls
            except ValueError:
                pass
        # Triangulate top cap cleanly even for concave polygons
        poly_v = [Vector((x, y, 0.0)) for x, y in pts]
        tris = geometry.tessellate_polygon([poly_v])
        for a, b, c in tris:
            try:
                f = self.bm.faces.new((tv[a], tv[b], tv[c]))
                f.material_index = mi_t
                f.smooth = False
            except ValueError:
                pass
        if include_bot:
            for a, b, c in tris:
                try:
                    f = self.bm.faces.new((bv[c], bv[b], bv[a]))
                    f.material_index = mi_w
                    f.smooth = False
                except ValueError:
                    pass

    def add_prism_with_hole(
        self,
        outer_2d: list[tuple[float, float]],
        inner_2d: list[tuple[float, float]],
        z_bot: float,
        z_top: float,
        mat_wall: str,
        mat_top: str | None = None,
    ):
        outer = ensure_ccw(clean_polyline(outer_2d, closed=True))
        inner = ensure_ccw(clean_polyline(inner_2d, closed=True))
        if len(outer) < 3 or len(inner) < 3:
            return
        # Outer walls (outward normals)
        ob = [self.bm.verts.new((x, y, z_bot)) for x, y in outer]
        ot = [self.bm.verts.new((x, y, z_top)) for x, y in outer]
        ib = [self.bm.verts.new((x, y, z_bot)) for x, y in inner]
        it = [self.bm.verts.new((x, y, z_top)) for x, y in inner]
        mi_w = self._mi(mat_wall)
        mi_t = self._mi(mat_top if mat_top else mat_wall)
        for i in range(len(outer)):
            j = (i + 1) % len(outer)
            try:
                f = self.bm.faces.new((ob[i], ob[j], ot[j], ot[i]))
                f.material_index = mi_w
            except ValueError:
                pass
        # Inner courtyard walls (normals pointing IN toward courtyard center)
        for i in range(len(inner)):
            j = (i + 1) % len(inner)
            try:
                f = self.bm.faces.new((ib[j], ib[i], it[i], it[j]))
                f.material_index = mi_w
            except ValueError:
                pass

        # Tessellate outer + reversed inner ring for clean roof annulus
        all_tv = ot + it
        outer_v3 = [Vector((x, y, 0.0)) for x, y in outer]
        inner_v3 = [Vector((x, y, 0.0)) for x, y in reversed(inner)]
        # Map reversed inner indices back into all_tv
        n_out = len(outer)
        n_in = len(inner)
        tris = geometry.tessellate_polygon([outer_v3, inner_v3])
        for a, b, c in tris:
            def remap(idx):
                if idx < n_out:
                    return all_tv[idx]
                rev_k = idx - n_out
                orig_k = (n_in - 1) - rev_k
                return all_tv[n_out + orig_k]
            try:
                f = self.bm.faces.new((remap(a), remap(b), remap(c)))
                f.material_index = mi_t
                f.smooth = False
            except ValueError:
                pass

    def add_offset_wall_ribbons(
        self,
        pts_2d: list[tuple[float, float]],
        z_bot: float,
        z_top: float,
        offset_out: float,
        mat: str,
        closed: bool = True,
        reverse_normal: bool = False,
        xform: Matrix | None = None,
    ):
        """Create crisp architectural window bands or cornice ledges slightly proud of polygon walls."""
        pts = ensure_ccw(clean_polyline(pts_2d, closed=closed))
        n = len(pts)
        if n < 2 or z_top <= z_bot + 1e-4:
            return
        seg_count = n if closed else n - 1
        mi = self._mi(mat)
        for i in range(seg_count):
            j = (i + 1) % n
            x0, y0 = pts[i]
            x1, y1 = pts[j]
            dx, dy = x1 - x0, y1 - y0
            L = math.hypot(dx, dy)
            if L < 0.25:
                continue
            # Outward normal for CCW polygon edge (dx, dy) is (dy/L, -dx/L)
            nx, ny = dy / L, -dx / L
            if reverse_normal:
                nx, ny = -nx, -ny
            p0 = Vector((x0 + nx * offset_out, y0 + ny * offset_out, z_bot))
            p1 = Vector((x1 + nx * offset_out, y1 + ny * offset_out, z_bot))
            p2 = Vector((x1 + nx * offset_out, y1 + ny * offset_out, z_top))
            p3 = Vector((x0 + nx * offset_out, y0 + ny * offset_out, z_top))
            if xform is not None:
                p0, p1, p2, p3 = xform @ p0, xform @ p1, xform @ p2, xform @ p3
            verts = [self.bm.verts.new(p) for p in (p0, p1, p2, p3)]
            try:
                f = self.bm.faces.new(verts if not reverse_normal else list(reversed(verts)))
                f.material_index = mi
                f.smooth = False
            except ValueError:
                pass

    def add_offset_cornice_band(
        self,
        pts_2d: list[tuple[float, float]],
        z_bot: float,
        z_top: float,
        depth_out: float,
        mat: str,
        inset_in: float = 0.08,
        reverse_normal: bool = False,
    ):
        """Extrude a solid 3D projecting horizontal ledge/band along every edge of a polygon."""
        pts = ensure_ccw(clean_polyline(pts_2d, closed=True))
        n = len(pts)
        for i in range(n):
            j = (i + 1) % n
            x0, y0 = pts[i]
            x1, y1 = pts[j]
            dx, dy = x1 - x0, y1 - y0
            L = math.hypot(dx, dy)
            if L < 0.35:
                continue
            tx, ty = dx / L, dy / L
            nx, ny = ty, -tx
            if reverse_normal:
                nx, ny = -nx, -ny
            cx = (x0 + x1) * 0.5 + nx * (depth_out * 0.5 - inset_in * 0.5)
            cy = (y0 + y1) * 0.5 + ny * (depth_out * 0.5 - inset_in * 0.5)
            cz = (z_bot + z_top) * 0.5
            ang = math.atan2(dy, dx)
            m = Matrix.Translation((cx, cy, cz)) @ Matrix.Rotation(ang, 4, "Z")
            self.add_box((0.0, 0.0, 0.0), (L + depth_out * 0.85, depth_out + inset_in, z_top - z_bot), mat, xform=m)

    def add_edge_pilasters(
        self,
        pts_2d: list[tuple[float, float]],
        z_bot: float,
        z_top: float,
        spacing: float,
        width: float,
        depth_out: float,
        mat: str,
        inset_in: float = 0.08,
        reverse_normal: bool = False,
        min_edge_len: float = 4.5,
    ):
        """Add vertical pilasters/louvers rhythmically along each polygon wall."""
        pts = ensure_ccw(clean_polyline(pts_2d, closed=True))
        n = len(pts)
        for i in range(n):
            x0, y0 = pts[i]
            x1, y1 = pts[(i + 1) % n]
            dx, dy = x1 - x0, y1 - y0
            L = math.hypot(dx, dy)
            if L < min_edge_len:
                continue
            tx, ty = dx / L, dy / L
            nx, ny = ty, -tx
            if reverse_normal:
                nx, ny = -nx, -ny
            ang = math.atan2(dy, dx)
            count = max(2, int(round(L / spacing)))
            for k in range(count + 1):
                u = k / float(count)
                # Slightly nudge endpoints inside edge corners to reduce overlaps
                dist = u * L
                if k == 0:
                    dist = min(width * 0.45, L * 0.1)
                elif k == count:
                    dist = max(L - width * 0.45, L * 0.9)
                px = x0 + tx * dist + nx * (depth_out * 0.5 - inset_in * 0.5)
                py = y0 + ty * dist + ny * (depth_out * 0.5 - inset_in * 0.5)
                pz = (z_bot + z_top) * 0.5
                m = Matrix.Translation((px, py, pz)) @ Matrix.Rotation(ang, 4, "Z")
                self.add_box((0.0, 0.0, 0.0), (width, depth_out + inset_in, z_top - z_bot), mat, xform=m)

    def add_barrel_vault(
        self,
        length: float,
        span: float,
        z_spring: float,
        rise: float,
        thickness: float,
        segs_arc: int,
        mat_roof: str,
        mat_trim: str,
        xform: Matrix,
        segs_len: int = 1,
        add_ribs: bool = True,
        rib_count: int = 7,
        rib_mat: str = "ub_white_plaster",
        rib_width: float = 0.65,
        rib_proud: float = 0.48,
        end_bands: list[tuple[float, float, str]] | None = None,
    ):
        """Build a clean thick barrel-vault roof running along local X, arching across local Y."""
        hx = length * 0.5
        hy = span * 0.5
        # Build profile points (outer + inner)
        outer_arc = []
        inner_arc = []
        for i in range(segs_arc + 1):
            t = i / float(segs_arc)
            ang = math.pi * t  # 0 (+hy) -> pi (-hy)
            y_o = math.cos(ang) * hy
            z_o = z_spring + math.sin(ang) * rise
            y_i = math.cos(ang) * max(0.5, hy - thickness)
            z_i = z_spring + math.sin(ang) * max(0.5, rise - thickness)
            outer_arc.append((y_o, z_o))
            inner_arc.append((y_i, z_i))

        mi_r = self._mi(mat_roof)
        mi_t = self._mi(mat_trim)

        for sl in range(segs_len):
            x0 = -hx + (sl / float(segs_len)) * length
            x1 = -hx + ((sl + 1) / float(segs_len)) * length
            ov0 = [self.bm.verts.new(xform @ Vector((x0, y, z))) for y, z in outer_arc]
            ov1 = [self.bm.verts.new(xform @ Vector((x1, y, z))) for y, z in outer_arc]
            iv0 = [self.bm.verts.new(xform @ Vector((x0, y, z))) for y, z in inner_arc]
            iv1 = [self.bm.verts.new(xform @ Vector((x1, y, z))) for y, z in inner_arc]
            for i in range(segs_arc):
                try:
                    f = self.bm.faces.new((ov0[i], ov1[i], ov1[i + 1], ov0[i + 1]))
                    f.material_index = mi_r
                    f.smooth = True
                except ValueError:
                    pass
                try:
                    f = self.bm.faces.new((iv0[i + 1], iv1[i + 1], iv1[i], iv0[i]))
                    f.material_index = mi_t
                    f.smooth = True
                except ValueError:
                    pass
            # Eave soffit edges
            for side_idx in (0, segs_arc):
                try:
                    if side_idx == 0:
                        f = self.bm.faces.new((ov0[0], iv0[0], iv1[0], ov1[0]))
                    else:
                        f = self.bm.faces.new((ov1[-1], iv1[-1], iv0[-1], ov0[-1]))
                    f.material_index = mi_t
                except ValueError:
                    pass

            # Gable end faces on outer ends
            if sl == 0:
                center_b = self.bm.verts.new(xform @ Vector((x0, 0.0, z_spring)))
                for i in range(segs_arc):
                    try:
                        f = self.bm.faces.new((center_b, ov0[i + 1], ov0[i]))
                        f.material_index = mi_t
                    except ValueError:
                        pass
            if sl == segs_len - 1:
                center_f = self.bm.verts.new(xform @ Vector((x1, 0.0, z_spring)))
                for i in range(segs_arc):
                    try:
                        f = self.bm.faces.new((center_f, ov1[i], ov1[i + 1]))
                        f.material_index = mi_t
                    except ValueError:
                        pass

        # Structural arched ribs
        if add_ribs and rib_count >= 2:
            for r in range(rib_count):
                rx = -hx + 0.6 + (r / float(rib_count - 1)) * (length - 1.2)
                for i in range(segs_arc):
                    y0, z0 = outer_arc[i]
                    y1, z1 = outer_arc[i + 1]
                    my, mz = (y0 + y1) * 0.5, (z0 + z1) * 0.5
                    dy, dz = y1 - y0, z1 - z0
                    seg_l = math.hypot(dy, dz)
                    ny, nz = -dz / seg_l, dy / seg_l
                    # Point outward from vault interior
                    if nz < 0 and abs(ny) < 0.2:
                        ny, nz = -ny, -nz
                    ang = math.atan2(dz, dy)
                    m = xform @ Matrix.Translation((rx, my + ny * rib_proud * 0.45, mz + nz * rib_proud * 0.45)) @ Matrix.Rotation(ang, 4, "X")
                    self.add_box((0.0, 0.0, 0.0), (rib_width, seg_l + 0.08, rib_proud), rib_mat, xform=m)

        # Colored longitudinal fascia bands along the curved roof (e.g. Pertamina red/blue)
        if end_bands:
            for frac_a, frac_b, b_mat in end_bands:
                xa = -hx + frac_a * length
                xb = -hx + frac_b * length
                mi_b = self._mi(b_mat)
                pad = 0.14
                ov0 = [self.bm.verts.new(xform @ Vector((xa, math.cos(math.pi * i / segs_arc) * (hy + pad), z_spring + math.sin(math.pi * i / segs_arc) * (rise + pad)))) for i in range(segs_arc + 1)]
                ov1 = [self.bm.verts.new(xform @ Vector((xb, math.cos(math.pi * i / segs_arc) * (hy + pad), z_spring + math.sin(math.pi * i / segs_arc) * (rise + pad)))) for i in range(segs_arc + 1)]
                for i in range(segs_arc):
                    try:
                        f = self.bm.faces.new((ov0[i], ov1[i], ov1[i + 1], ov0[i + 1]))
                        f.material_index = mi_b
                        f.smooth = True
                    except ValueError:
                        pass

    def finalize(self):
        bmesh.ops.recalc_face_normals(self.bm, faces=self.bm.faces)
        mesh = bpy.data.meshes.new(self.name)
        self.bm.to_mesh(mesh)
        self.bm.free()
        obj = bpy.data.objects.new(self.name, mesh)
        for mat_name in self.mat_order:
            obj.data.materials.append(self.palette[mat_name])
        self.collection.objects.link(obj)
        return obj


# ---------------------------------------------------------------------------
# Geometry Helpers
# ---------------------------------------------------------------------------

def frame_xform(center_xy: tuple[float, float], angle_rad: float, z: float = 0.0) -> Matrix:
    return Matrix.Translation((center_xy[0], center_xy[1], z)) @ Matrix.Rotation(angle_rad, 4, "Z")


def dominant_edge_angle(pts: list[tuple[float, float]]) -> float:
    """Return angle (radians) of the longest edge of a polygon."""
    best_len = -1.0
    best_ang = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        L = math.hypot(x1 - x0, y1 - y0)
        if L > best_len:
            best_len = L
            best_ang = math.atan2(y1 - y0, x1 - x0)
    return best_ang


def oriented_bbox(pts: list[tuple[float, float]], angle_rad: float):
    """Project polygon vertices into rotated frame returning (cx, cy, sx, sy, xform_2d_pts)."""
    ca, sa = math.cos(-angle_rad), math.sin(-angle_rad)
    local = [(p[0] * ca - p[1] * sa, p[0] * sa + p[1] * ca) for p in pts]
    xs = [p[0] for p in local]
    ys = [p[1] for p in local]
    lcx = (min(xs) + max(xs)) * 0.5
    lcy = (min(ys) + max(ys)) * 0.5
    sx = max(xs) - min(xs)
    sy = max(ys) - min(ys)
    ca2, sa2 = math.cos(angle_rad), math.sin(angle_rad)
    wcx = lcx * ca2 - lcy * sa2
    wcy = lcx * sa2 + lcy * ca2
    return (wcx, wcy), sx, sy


def scale_polygon_about_centroid(pts: list[tuple[float, float]], scale: float) -> list[tuple[float, float]]:
    cx, cy = polygon_centroid(pts)
    return [(cx + (x - cx) * scale, cy + (y - cy) * scale) for x, y in pts]


def add_modern_facade_layers(
    lb: LandmarkBuilder,
    pts: list[tuple[float, float]],
    z_ground: float,
    floors: int,
    floor_h: float,
    wall_mat: str,
    glass_mat: str = "ub_glass",
    cornice_mat: str = "ub_white_plaster",
    pilaster_mat: str = "ub_white_plaster",
    accent_mat: str = "ub_navy",
    accent_trim_mat: str | None = None,
    pilaster_spacing: float = 5.2,
    pilaster_width: float = 0.55,
    pilaster_depth: float = 0.28,
    parapet_h: float = 1.25,
    reverse_normal: bool = False,
):
    """Apply multi-story curtain window bands, floor cornices, vertical pilasters, and roof parapet."""
    total_h = floors * floor_h
    for fl in range(floors):
        zf0 = z_ground + fl * floor_h
        # Glass ribbon slightly proud of wall core so zero z-fighting
        win_bot = zf0 + (0.65 if fl == 0 else 0.92)
        win_top = zf0 + floor_h - 0.52
        lb.add_offset_wall_ribbons(pts, win_bot, win_top, 0.08 if not reverse_normal else -0.08, glass_mat, reverse_normal=reverse_normal)
        # Floor slab cornice ledge proud beyond glass
        if fl > 0:
            lb.add_offset_cornice_band(pts, zf0 - 0.14, zf0 + 0.34, 0.24, cornice_mat, reverse_normal=reverse_normal)

    # Vertical pilasters / sun-shading fins
    lb.add_edge_pilasters(
        pts,
        z_ground,
        z_ground + total_h,
        spacing=pilaster_spacing,
        width=pilaster_width,
        depth_out=pilaster_depth,
        mat=pilaster_mat,
        reverse_normal=reverse_normal,
    )
    # Top frieze / parapet band
    lb.add_offset_cornice_band(pts, z_ground + total_h - 0.35, z_ground + total_h + parapet_h, 0.36, accent_mat, reverse_normal=reverse_normal)
    if accent_trim_mat:
        lb.add_offset_cornice_band(pts, z_ground + total_h + parapet_h - 0.26, z_ground + total_h + parapet_h + 0.14, 0.44, accent_trim_mat, reverse_normal=reverse_normal)


def add_guardhouse(lb: LandmarkBuilder, xform: Matrix, center_local: tuple[float, float], width: float = 3.6, depth: float = 3.2, height: float = 3.1):
    cx, cy = center_local
    m = xform @ Matrix.Translation((cx, cy, 0.0))
    lb.add_box((0.0, 0.0, 0.18), (width + 0.6, depth + 0.6, 0.36), "ub_terracotta_dark", xform=m)
    lb.add_box((0.0, 0.0, 0.36 + 0.50), (width, depth, 1.00), "ub_cream_plaster", xform=m)
    lb.add_box((0.0, 0.0, 0.36 + 1.55), (width - 0.18, depth - 0.18, 1.15), "ub_dark_glass", xform=m)
    # Corner mullions
    for sx in (-1, 1):
        for sy in (-1, 1):
            lb.add_box((sx * (width * 0.5 - 0.14), sy * (depth * 0.5 - 0.14), 0.36 + 1.55), (0.28, 0.28, 1.18), "ub_white_plaster", xform=m)
    lb.add_box((0.0, 0.0, 0.36 + 2.38), (width + 0.12, depth + 0.12, 0.52), "ub_white_plaster", xform=m)
    # Overhanging roof canopy
    lb.add_box((0.0, 0.0, height), (width + 1.8, depth + 1.8, 0.32), "ub_navy", xform=m)
    lb.add_box((0.0, 0.0, height + 0.20), (width + 1.5, depth + 1.5, 0.14), "ub_terracotta", xform=m)
    lb.add_box((0.0, 0.0, height - 0.18), (width + 1.84, depth + 1.84, 0.08), "ub_gold", xform=m)


def add_barrier_arm(lb: LandmarkBuilder, xform: Matrix, base_local: tuple[float, float], side_sign: float, angle_open_deg: float = 78.0):
    """Add an open (raised) parking barrier gate arm stub leaving road completely clear."""
    bx, by = base_local
    m = xform @ Matrix.Translation((bx, by, 0.0))
    lb.add_box((0.0, 0.0, 0.55), (0.34, 0.38, 1.10), "ub_navy", xform=m)
    lb.add_box((0.0, 0.0, 1.14), (0.38, 0.42, 0.12), "ub_gold", xform=m)
    # Pivoted raised arm (rotates upward around local Y)
    arm_len = 3.6
    rot = Matrix.Rotation(math.radians(-side_sign * (90.0 - angle_open_deg)), 4, "Y")
    am = m @ Matrix.Translation((0.0, 0.0, 0.92)) @ rot
    lb.add_box((0.0, 0.0, arm_len * 0.5), (0.08, 0.10, arm_len), "ub_white_plaster", xform=am)
    for k in range(3):
        lb.add_box((0.0, 0.0, 0.65 + k * 1.0), (0.095, 0.115, 0.38), "pertamina_red", xform=am)


# ---------------------------------------------------------------------------
# 1. Gapura Utama UB — Jl. Veteran (way/1189283906)
# ---------------------------------------------------------------------------

def build_gapura_veteran(palette, col):
    lb = LandmarkBuilder("Hero_Gapura_Veteran", palette, col)
    # Centered between inbound/outbound Jl. Kampus UB lanes (-54.7 and -46.0 -> center -50.3, -370.0)
    # Road runs ~85 deg, so gate beam runs ~-5 deg (almost E-W)
    xf = frame_xform((-50.3, -370.0), math.radians(-5.0), 0.0)

    def add_candi_tower(tx: float):
        tm = xf @ Matrix.Translation((tx, 0.0, 0.0))
        # Stepped Majapahit terracotta brick plinth + body + corbelled tiers
        lb.add_box((0.0, 0.0, 0.45), (4.6, 5.2, 0.90), "ub_terracotta_dark", xform=tm)
        lb.add_box((0.0, 0.0, 1.15), (4.2, 4.7, 0.50), "ub_terracotta", xform=tm)
        lb.add_box((0.0, 0.0, 1.50), (4.45, 4.95, 0.24), "ub_terracotta_dark", xform=tm)
        # Main shaft with recessed vertical panels
        lb.add_box((0.0, 0.0, 4.30), (3.65, 4.10, 5.40), "ub_terracotta", xform=tm)
        # Corner pilaster ribs
        for sx in (-1, 1):
            for sy in (-1, 1):
                lb.add_box((sx * 1.72, sy * 1.94, 4.30), (0.56, 0.56, 5.55), "ub_terracotta_dark", xform=tm)
        # Subtle gold relief medallion on north/south faces
        for sy in (-1, 1):
            lb.add_box((0.0, sy * 2.12, 4.40), (1.35, 0.14, 2.30), "ub_navy", xform=tm)
            lb.add_box((0.0, sy * 2.20, 4.40), (0.90, 0.10, 1.65), "ub_gold", xform=tm)
        # Shoulder collar supporting overhead beam
        lb.add_box((0.0, 0.0, 7.20), (4.35, 4.80, 0.48), "ub_terracotta_dark", xform=tm)
        lb.add_box((0.0, 0.0, 7.56), (3.95, 4.40, 0.26), "ub_navy", xform=tm)
        lb.add_box((0.0, 0.0, 7.75), (4.10, 4.55, 0.14), "ub_gold", xform=tm)
        # Stepped candi roof tiers rising to iconic silhouette
        tiers = [
            (7.90, 0.85, 3.60, 4.00, "ub_terracotta"),
            (8.75, 0.30, 3.95, 4.35, "ub_terracotta_dark"),
            (9.05, 0.75, 3.05, 3.40, "ub_terracotta"),
            (9.80, 0.28, 3.35, 3.70, "ub_terracotta_dark"),
            (10.08, 0.65, 2.40, 2.65, "ub_terracotta"),
            (10.73, 0.24, 2.65, 2.90, "ub_terracotta_dark"),
            (10.97, 0.60, 1.75, 1.95, "ub_terracotta"),
            (11.57, 0.22, 1.95, 2.15, "ub_navy"),
            (11.79, 0.55, 1.15, 1.30, "ub_terracotta"),
        ]
        for zb, h, sx, sy, mat in tiers:
            lb.add_box((0.0, 0.0, zb + h * 0.5), (sx, sy, h), mat, xform=tm)
        # Gold finial crown
        lb.add_cylinder((0.0, 0.0, 12.34), 0.42, 0.12, 1.15, 8, "ub_gold", xform=tm, smooth=False)
        lb.add_cylinder((0.0, 0.0, 13.49), 0.22, 0.03, 0.65, 8, "ub_gold", xform=tm, smooth=False)

    # Clear drive-through opening between inner bases: 10.6*2 - 4.6 = 16.6m wide! (way >= 10m)
    add_candi_tower(-10.6)
    add_candi_tower(+10.6)

    # Wide welcoming overhead lintel/portal beam (soffit z=6.8m -> well >= 5.5m clearance!)
    lb.add_box((0.0, 0.0, 7.95), (18.8, 3.10, 2.30), "ub_navy", xform=xf)
    # Recessed cream/gold cornice soffit + upper terracotta cap
    lb.add_box((0.0, 0.0, 6.80), (19.2, 3.50, 0.26), "ub_white_plaster", xform=xf)
    lb.add_box((0.0, 0.0, 9.24), (19.6, 3.70, 0.34), "ub_terracotta", xform=xf)
    lb.add_box((0.0, 0.0, 9.52), (18.8, 3.30, 0.24), "ub_terracotta_dark", xform=xf)
    # Gold fascia stripes on front (South / Jl. Veteran) & rear (North / Campus)
    for sy in (-1, 1):
        lb.add_box((0.0, sy * 1.60, 7.12), (17.2, 0.12, 0.14), "ub_gold", xform=xf)
        lb.add_box((0.0, sy * 1.60, 8.78), (17.2, 0.12, 0.14), "ub_gold", xform=xf)
        # Central UB emblem medallion
        lb.add_box((0.0, sy * 1.62, 7.96), (2.40, 0.16, 1.38), "ub_gold", xform=xf)
        lb.add_box((0.0, sy * 1.70, 7.96), (1.96, 0.12, 1.04), "ub_blue_accent", xform=xf)
        lb.add_box((0.0, sy * 1.76, 7.96), (0.85, 0.08, 0.72), "ub_gold", xform=xf)
        # Subtle lettering-bar rhythm representing "UNIVERSITAS BRAWIJAYA"
        for side in (-1, 1):
            for k in range(5):
                lx = side * (2.35 + k * 1.15)
                lb.add_box((lx, sy * 1.62, 7.98), (0.78, 0.10, 0.42), "ub_white_plaster", xform=xf)

    # Low flanking wing walls outside road corridor
    for side in (-1, 1):
        lb.add_box((side * 15.2, 0.0, 0.85), (5.2, 0.90, 1.70), "ub_terracotta", xform=xf)
        lb.add_box((side * 15.2, 0.0, 1.78), (5.5, 1.10, 0.18), "ub_terracotta_dark", xform=xf)
        lb.add_box((side * 17.8, 0.0, 1.35), (1.1, 1.3, 2.70), "ub_terracotta_dark", xform=xf)
        lb.add_box((side * 17.8, 0.0, 2.82), (1.35, 1.55, 0.24), "ub_gold", xform=xf)

    # Guardhouse beside West tower (outside road lanes)
    add_guardhouse(lb, xf, (-14.8, 3.8), width=3.6, depth=3.2, height=3.3)
    # Open barrier boom arms near both towers (raised vertical so lanes are clear)
    add_barrier_arm(lb, xf, (-8.05, 1.3), -1.0, angle_open_deg=80.0)
    add_barrier_arm(lb, xf, (+8.05, -1.3), +1.0, angle_open_deg=80.0)

    return lb.finalize()


# ---------------------------------------------------------------------------
# 2. Secondary Gates & Pos Bundaran UB
# ---------------------------------------------------------------------------

def build_secondary_gate(
    name: str,
    center_xy: tuple[float, float],
    road_angle_deg: float,
    clear_span: float,
    soffit_h: float,
    guardhouse_offset: tuple[float, float],
    palette,
    col,
):
    lb = LandmarkBuilder(name, palette, col)
    # Gate beam is perpendicular to road angle
    gate_angle = math.radians(road_angle_deg - 90.0)
    xf = frame_xform(center_xy, gate_angle, 0.0)

    pier_w = 2.0
    pier_d = 2.8
    pier_x = clear_span * 0.5 + pier_w * 0.5

    for side in (-1, 1):
        pm = xf @ Matrix.Translation((side * pier_x, 0.0, 0.0))
        lb.add_box((0.0, 0.0, 0.38), (pier_w + 0.55, pier_d + 0.55, 0.76), "ub_terracotta_dark", xform=pm)
        lb.add_box((0.0, 0.0, soffit_h * 0.5 + 0.38), (pier_w, pier_d, soffit_h - 0.76), "ub_terracotta", xform=pm)
        lb.add_box((0.0, 0.0, soffit_h + 0.16), (pier_w + 0.42, pier_d + 0.42, 0.32), "ub_terracotta_dark", xform=pm)
        # Crown cap above canopy
        lb.add_box((0.0, 0.0, soffit_h + 1.95), (pier_w * 0.88, pier_d * 0.82, 1.35), "ub_terracotta", xform=pm)
        lb.add_box((0.0, 0.0, soffit_h + 2.75), (pier_w * 1.02, pier_d * 0.96, 0.28), "ub_gold", xform=pm)
        # Raised barrier arm inside road edge
        add_barrier_arm(lb, xf, (side * (clear_span * 0.5 - 0.2), 1.15 * side), side, angle_open_deg=82.0)

    # Overhanging navy + terracotta canopy roof spanning cleanly above clear_span
    canopy_w = clear_span + pier_w * 2.0 + 3.2
    lb.add_box((0.0, 0.0, soffit_h + 0.28), (canopy_w, 4.6, 0.30), "ub_white_plaster", xform=xf)
    lb.add_box((0.0, 0.0, soffit_h + 0.85), (canopy_w + 0.4, 5.0, 0.92), "ub_navy", xform=xf)
    lb.add_box((0.0, 0.0, soffit_h + 1.42), (canopy_w - 0.2, 4.4, 0.26), "ub_terracotta", xform=xf)
    for sy in (-1, 1):
        lb.add_box((0.0, sy * 2.54, soffit_h + 0.86), (canopy_w + 0.2, 0.10, 0.16), "ub_gold", xform=xf)
        lb.add_box((0.0, sy * 2.56, soffit_h + 0.86), (1.8, 0.12, 0.56), "ub_gold", xform=xf)

    # Guardhouse outside the drive-through corridor
    add_guardhouse(lb, xf, guardhouse_offset, width=3.2, depth=2.8, height=3.0)
    return lb.finalize()


def build_pos_bundaran(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Pos_Bundaran_UB", palette, col)
    pts = way_points_2d(way, nodes)
    cx, cy = polygon_centroid(pts)
    ang = dominant_edge_angle(pts)
    xf = frame_xform((cx, cy), ang, 0.0)
    lb.add_prism(pts, -0.05, 0.35, "ub_terracotta_dark")
    add_guardhouse(lb, xf, (0.0, 0.0), width=5.6, depth=5.2, height=3.5)
    return lb.finalize()


# ---------------------------------------------------------------------------
# 3. Gedung Rektorat, Rektorat Lama, Junction & Flagpole
# ---------------------------------------------------------------------------

def build_rektorat_tower(rel: dict, ways, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Rektorat", palette, col)
    polys = relation_outer_polygons(rel, ways, nodes)
    pts = polys[0]
    cx, cy = polygon_centroid(pts)
    ang = dominant_edge_angle(pts)
    # Determine which local axis faces Lapangan Rektorat (+East)
    w_cx, w_cy = cx, cy
    # Compute exact axis pointing most positively toward (0, -4)
    to_plaza = Vector((0.0 - w_cx, -4.0 - w_cy)).normalized()
    # Pick best normal of polygon edges
    best_dot = -2.0
    front_mid = (cx + 18.0, cy)
    front_ang = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy)
        nx, ny = dy / L, -dx / L
        d = nx * to_plaza.x + ny * to_plaza.y
        if d > best_dot:
            best_dot = d
            front_mid = ((x0 + x1) * 0.5, (y0 + y1) * 0.5)
            front_ang = math.atan2(ny, nx)

    # Raised marble/paving ceremonial plinth
    plinth_pts = scale_polygon_about_centroid(pts, 1.09)
    lb.add_prism(plinth_pts, -0.05, 0.95, "ub_warm_grey", "ub_white_plaster")

    # Ground podium (slightly taller) + 8-story iconic white/cream tower (total ~36.5m + crown to ~42m)
    z0 = 0.95
    floor_h = 3.85
    floors = 8
    total_h = floors * floor_h  # 30.8m -> top 31.75m
    lb.add_prism(pts, z0, z0 + total_h, "ub_cream_plaster", "ub_concrete")

    # Crisp glass curtain bands, horizontal cornices, white vertical pilasters, navy+gold top crown
    add_modern_facade_layers(
        lb,
        pts,
        z_ground=z0,
        floors=floors,
        floor_h=floor_h,
        wall_mat="ub_cream_plaster",
        glass_mat="ub_glass",
        cornice_mat="ub_white_plaster",
        pilaster_mat="ub_white_plaster",
        accent_mat="ub_navy",
        accent_trim_mat="ub_gold",
        pilaster_spacing=4.2,
        pilaster_width=0.62,
        pilaster_depth=0.38,
        parapet_h=1.55,
    )

    # Stepped rooftop crown / mechanical penthouse matching real UB Rektorat iconic silhouette
    crown1 = scale_polygon_about_centroid(pts, 0.72)
    crown2 = scale_polygon_about_centroid(pts, 0.44)
    lb.add_prism(crown1, z0 + total_h, z0 + total_h + 3.4, "ub_white_plaster", "ub_concrete")
    lb.add_offset_wall_ribbons(crown1, z0 + total_h + 0.7, z0 + total_h + 2.5, 0.08, "ub_dark_glass")
    lb.add_offset_cornice_band(crown1, z0 + total_h + 2.9, z0 + total_h + 3.65, 0.35, "ub_navy")
    lb.add_offset_cornice_band(crown1, z0 + total_h + 3.55, z0 + total_h + 3.78, 0.42, "ub_gold")

    lb.add_prism(crown2, z0 + total_h + 3.4, z0 + total_h + 6.6, "ub_navy", "ub_white_plaster")
    lb.add_offset_cornice_band(crown2, z0 + total_h + 6.2, z0 + total_h + 6.85, 0.32, "ub_gold")
    # Rooftop spire mast
    lb.add_cylinder((cx, cy, z0 + total_h + 6.6), 0.32, 0.08, 4.2, 8, "chrome_metal")
    lb.add_cylinder((cx, cy, z0 + total_h + 10.8), 0.24, 0.02, 0.9, 8, "ub_gold")

    # Projecting East Entrance Porte-Cochere Canopy & Ceremonial Steps facing Lapangan Rektorat
    pf = frame_xform(front_mid, front_ang, 0.0)
    # Wide grand staircase
    for st in range(4):
        sh = 0.24
        sz = st * sh + sh * 0.5
        sd = 4.6 - st * 0.85
        lb.add_box((sd * 0.5, 0.0, sz), (sd, 15.6 - st * 0.6, sh), "ub_white_plaster", xform=pf)
    # Porte-cochere deep overhanging canopy
    lb.add_box((4.4, 0.0, 5.25), (8.8, 17.4, 0.85), "ub_white_plaster", xform=pf)
    lb.add_box((4.4, 0.0, 5.95), (9.2, 17.8, 0.65), "ub_navy", xform=pf)
    lb.add_box((4.4, 0.0, 6.32), (9.3, 17.9, 0.14), "ub_gold", xform=pf)
    # Tall colonnade support columns
    for sy in (-6.8, -2.5, 2.5, 6.8):
        lb.add_cylinder((7.6, sy, 0.0), 0.42, 0.38, 5.0, 12, "ub_white_plaster", xform=pf)
        lb.add_box((7.6, sy, 0.25), (1.05, 1.05, 0.50), "ub_warm_grey", xform=pf)
    # Tall UB lobby glazing behind columns
    lb.add_box((0.65, 0.0, 3.0), (0.8, 12.6, 4.2), "ub_dark_glass", xform=pf)

    return lb.finalize()


def build_rektorat_lama(rel: dict, ways, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Rektorat_Lama", palette, col)
    polys = relation_outer_polygons(rel, ways, nodes)
    pts = polys[0]
    lb.add_prism(scale_polygon_about_centroid(pts, 1.05), -0.05, 0.65, "ub_warm_grey", "ub_paving")
    lb.add_prism(pts, 0.65, 16.0, "ub_cream_plaster", "ub_roof_terracotta")
    add_modern_facade_layers(
        lb, pts, z_ground=0.65, floors=4, floor_h=3.75,
        wall_mat="ub_cream_plaster", glass_mat="ub_dark_glass",
        cornice_mat="ub_white_plaster", pilaster_mat="ub_white_plaster",
        accent_mat="ub_terracotta", accent_trim_mat="ub_gold",
        pilaster_spacing=4.8, pilaster_width=0.52, pilaster_depth=0.26, parapet_h=1.1,
    )
    # Pitched hipped terracotta roof
    roof_eave = scale_polygon_about_centroid(pts, 1.04)
    ang = dominant_edge_angle(pts)
    (rcx, rcy), sx, sy = oriented_bbox(pts, ang)
    rf = frame_xform((rcx, rcy), ang, 16.55)
    b_l = sx * 0.52
    b_w = sy * 0.52
    r_h = 3.8
    ridge_l = max(1.0, b_l - b_w * 0.75)
    v0 = lb.bm.verts.new(rf @ Vector((-b_l, -b_w, 0.0)))
    v1 = lb.bm.verts.new(rf @ Vector((+b_l, -b_w, 0.0)))
    v2 = lb.bm.verts.new(rf @ Vector((+b_l, +b_w, 0.0)))
    v3 = lb.bm.verts.new(rf @ Vector((-b_l, +b_w, 0.0)))
    r0 = lb.bm.verts.new(rf @ Vector((-ridge_l, 0.0, r_h)))
    r1 = lb.bm.verts.new(rf @ Vector((+ridge_l, 0.0, r_h)))
    mi = lb._mi("ub_roof_terracotta")
    for face_vs in ((v0, v1, r1, r0), (v2, v3, r0, r1), (v1, v2, r1), (v3, v0, r0)):
        f = lb.bm.faces.new(face_vs)
        f.material_index = mi
    return lb.finalize()


def build_rektorat_junction(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Rektorat_Junction", palette, col)
    pts = way_points_2d(way, nodes)
    lb.add_prism(pts, -0.05, 0.65, "ub_warm_grey", "ub_concrete")
    lb.add_prism(pts, 0.65, 22.8, "ub_glass", "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=0.65, floors=6, floor_h=3.65,
        wall_mat="ub_glass", glass_mat="ub_glass",
        cornice_mat="ub_white_plaster", pilaster_mat="ub_white_plaster",
        accent_mat="ub_navy", accent_trim_mat="ub_gold",
        pilaster_spacing=3.4, pilaster_width=0.38, pilaster_depth=0.32, parapet_h=0.95,
    )
    return lb.finalize()


def build_flagpole_ri(palette, col):
    """Tall ceremonial flagpole with waving Sang Saka Merah Putih near east plaza edge (x=0, y=-4)."""
    lb = LandmarkBuilder("Hero_Flagpole_RI", palette, col)
    fx, fy = 0.0, -4.0
    # Stepped circular marble pedestal
    lb.add_cylinder((fx, fy, -0.02), 2.8, 2.7, 0.30, 20, "ub_terracotta_dark", smooth=False)
    lb.add_cylinder((fx, fy, 0.28), 2.0, 1.9, 0.42, 20, "ub_white_plaster", smooth=False)
    lb.add_cylinder((fx, fy, 0.70), 0.95, 0.80, 0.55, 16, "ub_navy", smooth=False)
    lb.add_cylinder((fx, fy, 1.25), 0.88, 0.88, 0.10, 16, "ub_gold", smooth=False)
    # Tapered metallic pole (~17m tall)
    lb.add_cylinder((fx, fy, 1.35), 0.16, 0.065, 15.8, 12, "chrome_metal", smooth=True)
    lb.add_cylinder((fx, fy, 17.15), 0.16, 0.16, 0.22, 12, "ub_gold", smooth=True)
    # Waving Merah Putih flag (3.2m x 2.1m) blowing softly east-northeast (solid 0.05m thick for 360° culling safety)
    segs_x = 10
    flag_len = 3.2
    flag_h = 2.1
    half_t = 0.025
    z_top = 16.90
    z_mid = z_top - flag_h * 0.5
    z_bot = z_top - flag_h
    mi_r = lb._mi("flag_red")
    mi_w = lb._mi("flag_white")
    for za, zb, mi in ((z_mid, z_top, mi_r), (z_bot, z_mid, mi_w)):
        f_top, f_bot, b_top, b_bot = [], [], [], []
        for i in range(segs_x + 1):
            t = i / float(segs_x)
            px = fx + 0.10 + t * flag_len
            py = fy + math.sin(t * math.pi * 2.1) * (0.24 * t)
            droop = -0.18 * (t ** 1.4)
            f_top.append(lb.bm.verts.new((px, py + half_t, zb + droop)))
            f_bot.append(lb.bm.verts.new((px, py + half_t, za + droop)))
            b_top.append(lb.bm.verts.new((px, py - half_t, zb + droop)))
            b_bot.append(lb.bm.verts.new((px, py - half_t, za + droop)))
        for i in range(segs_x):
            ff = lb.bm.faces.new((f_bot[i], f_bot[i + 1], f_top[i + 1], f_top[i]))
            ff.material_index = mi
            ff.smooth = True
            fb = lb.bm.faces.new((b_bot[i + 1], b_bot[i], b_top[i], b_top[i + 1]))
            fb.material_index = mi
            fb.smooth = True
            ft = lb.bm.faces.new((f_top[i], f_top[i + 1], b_top[i + 1], b_top[i]))
            ft.material_index = mi
            fbt = lb.bm.faces.new((b_bot[i], b_bot[i + 1], f_bot[i + 1], f_bot[i]))
            fbt.material_index = mi
        # Edge caps at hoist and fly ends
        lb.bm.faces.new((b_bot[0], f_bot[0], f_top[0], b_top[0])).material_index = mi
        lb.bm.faces.new((f_bot[-1], b_bot[-1], b_top[-1], f_top[-1])).material_index = mi
    return lb.finalize()


# ---------------------------------------------------------------------------
# 4. Gedung Widyaloka (way/395819952)
# ---------------------------------------------------------------------------

def build_widyaloka(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Widyaloka", palette, col)
    pts = way_points_2d(way, nodes)
    cx, cy = polygon_centroid(pts)

    # Raised plinth
    lb.add_prism(scale_polygon_about_centroid(pts, 1.07), -0.05, 0.90, "ub_warm_grey", "ub_paving")
    # Cream/white 2.5-story auditorium massing
    lb.add_prism(pts, 0.90, 12.6, "ub_cream_plaster", "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=0.90, floors=3, floor_h=3.85,
        wall_mat="ub_cream_plaster", glass_mat="ub_dark_glass",
        cornice_mat="ub_white_plaster", pilaster_mat="ub_white_plaster",
        accent_mat="ub_terracotta_dark", accent_trim_mat="ub_gold",
        pilaster_spacing=4.4, pilaster_width=0.60, pilaster_depth=0.35, parapet_h=0.55,
    )

    # Stepped pyramidal / hipped dark slate-terracotta roof following hexagonal footprint
    eave = scale_polygon_about_centroid(pts, 1.09)
    mid_ring = scale_polygon_about_centroid(pts, 0.56)
    eave_v = [lb.bm.verts.new((x, y, 12.95)) for x, y in eave]
    mid_v = [lb.bm.verts.new((x, y, 16.40)) for x, y in mid_ring]
    apex = lb.bm.verts.new((cx, cy, 19.20))
    mi_roof = lb._mi("ub_roof_slate")
    mi_ridge = lb._mi("ub_terracotta")
    n = len(eave)
    for i in range(n):
        j = (i + 1) % n
        f1 = lb.bm.faces.new((eave_v[i], eave_v[j], mid_v[j], mid_v[i]))
        f1.material_index = mi_roof
        f2 = lb.bm.faces.new((mid_v[i], mid_v[j], apex))
        f2.material_index = mi_ridge
    # Overhang fascia collar
    lb.add_offset_cornice_band(eave, 12.55, 13.08, 0.28, "ub_white_plaster")

    # Tall entrance colonnade portico aligned flush to the South edge facing Lapangan Rektorat
    best_dot = -2.0
    front_mid = (cx, cy - 20.0)
    front_ang = -math.pi * 0.5
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy)
        nx, ny = dy / L, -dx / L
        # Most south-facing edge
        if -ny > best_dot:
            best_dot = -ny
            front_mid = ((x0 + x1) * 0.5, (y0 + y1) * 0.5)
            front_ang = math.atan2(ny, nx)
    pf = frame_xform(front_mid, front_ang, 0.0)
    lb.add_box((1.5, 0.0, 0.45), (7.6, 17.6, 0.90), "ub_white_plaster", xform=pf)
    for sy in (-7.2, -3.6, 0.0, 3.6, 7.2):
        lb.add_cylinder((4.6, sy, 0.90), 0.46, 0.40, 8.6, 12, "ub_white_plaster", xform=pf)
        lb.add_box((4.6, sy, 9.65), (1.10, 1.10, 0.36), "ub_gold", xform=pf)
    lb.add_box((2.2, 0.0, 10.35), (6.6, 18.0, 1.15), "ub_navy", xform=pf)
    lb.add_box((2.2, 0.0, 11.10), (7.0, 18.4, 0.36), "ub_terracotta", xform=pf)
    lb.add_box((2.2, 0.0, 9.75), (6.8, 18.2, 0.14), "ub_gold", xform=pf)
    lb.add_box((-0.2, 0.0, 5.2), (0.8, 12.5, 8.0), "ub_dark_glass", xform=pf)

    return lb.finalize()


# ---------------------------------------------------------------------------
# 5. Perpustakaan Pusat Brawijaya & Gedung Baru
# ---------------------------------------------------------------------------

def build_perpustakaan_pusat(rel: dict, ways, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Perpustakaan_Pusat", palette, col)
    outer_pts = relation_outer_polygons(rel, ways, nodes)[0]
    inner_pts = []
    for m in rel.get("members", []):
        if m.get("type") == "way" and m.get("role") == "inner":
            inner_pts = ensure_ccw(way_points_2d(ways[m["ref"]], nodes))
            break

    # Raised plinth (outer) + green/paving inner courtyard garden floor (offset height vs Perp Baru)
    lb.add_prism(scale_polygon_about_centroid(outer_pts, 1.04), -0.05, 0.58, "ub_warm_grey", "ub_paving")
    if inner_pts:
        lb.add_prism(inner_pts, 0.55, 0.72, "ub_concrete", "ub_grass_light")
        lb.add_prism_with_hole(outer_pts, inner_pts, 0.65, 13.8, "ub_white_plaster", "ub_concrete")
        add_modern_facade_layers(
            lb, inner_pts, z_ground=0.65, floors=3, floor_h=4.2,
            wall_mat="ub_white_plaster", glass_mat="ub_glass",
            cornice_mat="ub_white_plaster", pilaster_mat="ub_white_plaster",
            accent_mat="ub_blue_accent", pilaster_spacing=3.6, pilaster_width=0.35, pilaster_depth=0.22,
            parapet_h=0.95, reverse_normal=True,
        )
    else:
        lb.add_prism(outer_pts, 0.65, 13.8, "ub_white_plaster", "ub_concrete")

    add_modern_facade_layers(
        lb, outer_pts, z_ground=0.65, floors=3, floor_h=4.2,
        wall_mat="ub_white_plaster", glass_mat="ub_glass",
        cornice_mat="ub_white_plaster", pilaster_mat="ub_white_plaster",
        accent_mat="ub_blue_accent", accent_trim_mat="ub_navy",
        pilaster_spacing=2.6, pilaster_width=0.28, pilaster_depth=0.45, parapet_h=1.20,
    )
    return lb.finalize()


def build_perpustakaan_baru(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Perpustakaan_Baru", palette, col)
    pts = way_points_2d(way, nodes)
    cx, cy = polygon_centroid(pts)
    ang = dominant_edge_angle(pts)

    lb.add_prism(scale_polygon_about_centroid(pts, 1.05), -0.05, 0.76, "ub_warm_grey", "ub_paving")
    lb.add_prism(pts, 0.76, 21.0, "ub_white_plaster", "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=0.76, floors=5, floor_h=4.0,
        wall_mat="ub_white_plaster", glass_mat="ub_glass",
        cornice_mat="ub_white_plaster", pilaster_mat="ub_white_plaster",
        accent_mat="ub_blue_accent", accent_trim_mat="ub_gold",
        pilaster_spacing=2.1, pilaster_width=0.24, pilaster_depth=0.52, parapet_h=1.35,
    )
    # Modern rooftop skylight box
    rf = frame_xform((cx, cy), ang, 21.0)
    lb.add_box((0.0, 0.0, 1.2), (10.5, 16.5, 2.4), "ub_glass", xform=rf)
    lb.add_box((0.0, 0.0, 2.55), (11.2, 17.2, 0.36), "ub_blue_accent", xform=rf)
    return lb.finalize()


# ---------------------------------------------------------------------------
# 6. Masjid Raden Patah (MRP) (way/395819948)
# ---------------------------------------------------------------------------

def build_masjid_raden_patah(way: dict, minaret_way: dict | None, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Masjid_Raden_Patah", palette, col)
    pts = way_points_2d(way, nodes)
    # Main prayer hall vertices are first 3 + derived 4th corner on the OSM polygon:
    # (165.6, 120.2), (144.8, 73.7), (187.9, 54.6), (201.3, 84.3)...
    p0, p1, p2 = pts[0], pts[1], pts[2]
    v_side = Vector((p2[0] - p1[0], p2[1] - p1[1]))
    v_up = Vector((p0[0] - p1[0], p0[1] - p1[1]))
    ang = math.atan2(v_side.y, v_side.x)
    hall_w = v_side.length
    hall_d = v_up.length
    hall_cx = p1[0] + v_side.x * 0.5 + v_up.x * 0.5
    hall_cy = p1[1] + v_side.y * 0.5 + v_up.y * 0.5
    hf = frame_xform((hall_cx, hall_cy), ang, 0.0)

    # Raised clean marble-like terrace base across full OSM footprint
    terrace_pts = scale_polygon_about_centroid(pts, 1.07)
    lb.add_prism(terrace_pts, -0.05, 1.05, "ub_warm_grey", "ub_dome_white")
    # Main prayer hall box (approx 47m x 50m, 12.2m tall above terrace)
    hall_z0 = 1.05
    hall_h = 12.2
    lb.add_box((0.0, 0.0, hall_z0 + hall_h * 0.5), (hall_w, hall_d, hall_h), "ub_cream_plaster", xform=hf)
    # Lower veranda wing on the OSM east extension
    lb.add_prism(pts, 0.90, 7.6, "ub_dome_white", "ub_concrete")
    lb.add_offset_cornice_band(pts, 7.25, 8.15, 0.35, "ub_mosque_green")
    lb.add_offset_cornice_band(pts, 8.05, 8.28, 0.42, "ub_gold")

    # Arched perimeter colonnade pillars & dark recessed arched glazing along all 4 sides of prayer hall
    for side_rot in (0, math.pi * 0.5, math.pi, math.pi * 1.5):
        span = hall_w if side_rot in (0, math.pi) else hall_d
        depth_half = (hall_d if side_rot in (0, math.pi) else hall_w) * 0.5
        sf = hf @ Matrix.Rotation(side_rot, 4, "Z") @ Matrix.Translation((0.0, -depth_half, hall_z0))
        num_bays = 7
        bay_w = (span - 2.4) / float(num_bays)
        for b in range(num_bays):
            bx = -(span - 2.4) * 0.5 + (b + 0.5) * bay_w
            # Tall dark arched window recess
            lb.add_box((bx, -0.10, 4.9), (bay_w * 0.62, 0.24, 7.8), "ub_dark_glass", xform=sf)
            # Subtle white pointed arch lintel frame
            lb.add_box((bx, -0.26, 9.1), (bay_w * 0.72, 0.28, 0.75), "ub_dome_white", xform=sf)
            # Gold geometric window screen line
            lb.add_box((bx, -0.24, 5.2), (bay_w * 0.58, 0.08, 0.16), "ub_gold", xform=sf)
        # Colonnade columns standing proud
        for b in range(num_bays + 1):
            px = -(span - 2.4) * 0.5 + b * bay_w
            lb.add_cylinder((px, -0.78, 0.0), 0.42, 0.36, 9.8, 12, "ub_dome_white", xform=sf)
            lb.add_box((px, -0.78, 10.0), (1.02, 1.02, 0.42), "ub_gold", xform=sf)
        # Upper frieze cornice
        lb.add_box((0.0, -0.35, 11.4), (span + 1.2, 1.4, 1.5), "ub_dome_white", xform=sf)
        lb.add_box((0.0, -1.08, 12.15), (span + 1.6, 0.28, 0.62), "ub_mosque_green", xform=sf)
        lb.add_box((0.0, -1.18, 12.50), (span + 1.7, 0.18, 0.16), "ub_gold", xform=sf)

    # Raised roof plinth + grand central clerestory drum + LARGE ribbed central dome
    roof_z = hall_z0 + hall_h
    lb.add_box((0.0, 0.0, roof_z + 1.0), (hall_w * 0.64, hall_d * 0.64, 2.0), "ub_dome_white", xform=hf)
    lb.add_cylinder((0.0, 0.0, roof_z + 2.0), 12.6, 12.2, 3.8, 24, "ub_cream_plaster", xform=hf, smooth=True)
    lb.add_cylinder((0.0, 0.0, roof_z + 2.8), 12.55, 12.55, 1.85, 16, "ub_dark_glass", xform=hf, smooth=False)
    lb.add_cylinder((0.0, 0.0, roof_z + 5.75), 12.9, 12.9, 0.55, 24, "ub_gold", xform=hf, smooth=True)
    lb.add_uv_dome(
        (0.0, 0.0, roof_z + 6.1), radius_xy=12.4, radius_z=12.8,
        u_segs=28, v_segs=14, mat="ub_dome_white", rib_mat="ub_mosque_green",
        rib_count=14, rib_amp=0.36, xform=hf, onion_pinch=0.45,
    )
    # Central golden finial
    lb.add_cylinder((0.0, 0.0, roof_z + 20.4), 0.35, 0.08, 3.4, 10, "ub_gold", xform=hf)
    lb.add_cylinder((0.0, 0.0, roof_z + 21.8), 0.72, 0.72, 0.16, 12, "ub_gold", xform=hf)

    # 4 Smaller corner green domes + gold finials
    for sx in (-1, 1):
        for sy in (-1, 1):
            dc = (sx * (hall_w * 0.36), sy * (hall_d * 0.36), roof_z)
            lb.add_cylinder((dc[0], dc[1], roof_z), 4.6, 4.4, 1.8, 16, "ub_dome_white", xform=hf, smooth=True)
            lb.add_cylinder((dc[0], dc[1], roof_z + 1.8), 4.7, 4.7, 0.28, 16, "ub_gold", xform=hf, smooth=True)
            lb.add_uv_dome(
                (dc[0], dc[1], roof_z + 2.0), radius_xy=4.3, radius_z=4.6,
                u_segs=16, v_segs=8, mat="ub_mosque_green", xform=hf, onion_pinch=0.4,
            )
            lb.add_cylinder((dc[0], dc[1], roof_z + 7.1), 0.16, 0.04, 1.6, 8, "ub_gold", xform=hf)

    # Tall slender iconic minaret (~36m tall) aligned to REAL OSM minaret way/1548277859 (223.7, 82.4)
    minaret_xy = (223.7, 82.4)
    if minaret_way is not None:
        mpts = way_points_2d(minaret_way, nodes)
        if mpts:
            minaret_xy = polygon_centroid(mpts)
    mm = frame_xform(minaret_xy, ang, 0.0)
    lb.add_box((0.0, 0.0, 0.45), (7.6, 7.6, 0.90), "ub_warm_grey", xform=mm)
    lb.add_box((0.0, 0.0, 4.10), (5.4, 5.4, 6.40), "ub_dome_white", xform=mm)
    lb.add_box((0.0, 0.0, 7.52), (5.8, 5.8, 0.48), "ub_mosque_green", xform=mm)
    lb.add_cylinder((0.0, 0.0, 7.75), 2.40, 1.78, 17.8, 8, "ub_cream_plaster", xform=mm, smooth=False)
    # Balcony gallery
    lb.add_cylinder((0.0, 0.0, 25.4), 3.05, 3.05, 0.58, 8, "ub_dome_white", xform=mm, smooth=False)
    lb.add_cylinder((0.0, 0.0, 25.98), 3.08, 3.08, 0.95, 8, "ub_gold", xform=mm, smooth=False)
    # Upper lantern turret + green dome + spire
    lb.add_cylinder((0.0, 0.0, 26.4), 1.48, 1.35, 4.3, 8, "ub_dome_white", xform=mm, smooth=False)
    lb.add_uv_dome((0.0, 0.0, 30.7), 1.58, 2.60, 12, 7, "ub_mosque_green", xform=mm, onion_pinch=0.45)
    lb.add_cylinder((0.0, 0.0, 33.5), 0.14, 0.03, 2.4, 8, "ub_gold", xform=mm)

    return lb.finalize()


# ---------------------------------------------------------------------------
# 7. Gedung Samantha Krida (Samkri) (way/395819942)
# ---------------------------------------------------------------------------

def build_samantha_krida(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Samantha_Krida", palette, col)
    pts = way_points_2d(way, nodes)
    ang = dominant_edge_angle(pts)
    (cx, cy), sx, sy = oriented_bbox(pts, ang)
    # Align long axis along local X
    if sy > sx:
        ang += math.pi * 0.5
        (cx, cy), sx, sy = oriented_bbox(pts, ang)
    xf = frame_xform((cx, cy), ang, 0.0)

    lb.add_prism(scale_polygon_about_centroid(pts, 1.05), -0.05, 0.70, "ub_warm_grey", "ub_paving")
    lb.add_prism(pts, 0.70, 10.6, "ub_white_plaster", "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=0.70, floors=2, floor_h=4.6,
        wall_mat="ub_white_plaster", glass_mat="ub_glass",
        cornice_mat="ub_white_plaster", pilaster_mat="ub_white_plaster",
        accent_mat="ub_navy", accent_trim_mat="ub_gold",
        pilaster_spacing=5.5, pilaster_width=0.68, pilaster_depth=0.42, parapet_h=0.55,
    )

    # Signature sweeping arched/vaulted roof with white curved structural ribs
    lb.add_barrel_vault(
        length=sx * 0.94, span=sy * 0.88, z_spring=10.5, rise=8.2, thickness=0.65,
        segs_arc=16, mat_roof="ub_roof_slate", mat_trim="ub_white_plaster",
        xform=xf, segs_len=1, add_ribs=True, rib_count=8, rib_mat="ub_white_plaster",
        rib_width=0.78, rib_proud=0.58,
    )

    # Tall glass entrance portico facing West toward campus spine
    for sign in (-1, 1):
        # West face (-X) main grand portico, East subtle canopy
        if sign == -1:
            pf = xf @ Matrix.Translation((-sx * 0.50, 0.0, 0.0)) @ Matrix.Rotation(math.pi, 4, "Z")
            lb.add_box((3.2, 0.0, 5.2), (6.4, 18.0, 8.8), "ub_glass", xform=pf)
            lb.add_box((4.4, 0.0, 9.8), (8.8, 20.5, 0.95), "ub_white_plaster", xform=pf)
            lb.add_box((4.4, 0.0, 10.45), (9.2, 20.9, 0.45), "ub_navy", xform=pf)
            lb.add_box((4.4, 0.0, 10.72), (9.3, 21.0, 0.14), "ub_gold", xform=pf)
            for py in (-8.2, -2.8, 2.8, 8.2):
                lb.add_cylinder((7.8, py, 0.0), 0.46, 0.40, 9.5, 10, "ub_white_plaster", xform=pf)

    return lb.finalize()


# ---------------------------------------------------------------------------
# 8. GOR Pertamina UB (way/395819941)
# ---------------------------------------------------------------------------

def build_gor_pertamina(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_GOR_Pertamina", palette, col)
    pts = way_points_2d(way, nodes)
    ang = dominant_edge_angle(pts)
    (cx, cy), sx, sy = oriented_bbox(pts, ang)
    if sy > sx:
        ang += math.pi * 0.5
        (cx, cy), sx, sy = oriented_bbox(pts, ang)
    xf = frame_xform((cx, cy), ang, 0.0)

    lb.add_prism(scale_polygon_about_centroid(pts, 1.05), -0.05, 0.65, "ub_warm_grey", "ub_paving")
    lb.add_prism(pts, 0.65, 11.2, "ub_white_plaster", "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=0.65, floors=2, floor_h=5.0,
        wall_mat="ub_white_plaster", glass_mat="ub_dark_glass",
        cornice_mat="ub_white_plaster", pilaster_mat="ub_white_plaster",
        accent_mat="pertamina_blue", accent_trim_mat="pertamina_red",
        pilaster_spacing=6.0, pilaster_width=0.65, pilaster_depth=0.38, parapet_h=0.65,
    )

    # Large curved/barrel-vault sports arena roof with bold Pertamina Red / Blue / White bands
    lb.add_barrel_vault(
        length=sx * 0.94, span=sy * 0.86, z_spring=11.0, rise=7.6, thickness=0.70,
        segs_arc=16, mat_roof="ub_white_plaster", mat_trim="ub_white_plaster",
        xform=xf, segs_len=1, add_ribs=True, rib_count=6, rib_mat="ub_white_plaster",
        rib_width=0.62, rib_proud=0.40,
        end_bands=[
            (0.00, 0.14, "pertamina_red"),
            (0.14, 0.25, "pertamina_blue"),
            (0.75, 0.86, "pertamina_blue"),
            (0.86, 1.00, "pertamina_red"),
        ],
    )

    # Glazed entrance foyer facing West toward central campus road
    best_dot = -2.0
    foyer_mid = (cx - 20.0, cy)
    foyer_ang = math.pi
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy)
        if L < 12.0:
            continue
        nx, ny = dy / L, -dx / L
        if -nx > best_dot:
            best_dot = -nx
            foyer_mid = ((x0 + x1) * 0.5, (y0 + y1) * 0.5)
            foyer_ang = math.atan2(ny, nx)
    ff = frame_xform(foyer_mid, foyer_ang, 0.0)
    lb.add_box((2.4, 0.0, 4.2), (4.8, 17.5, 7.6), "ub_dark_glass", xform=ff)
    lb.add_box((3.2, 0.0, 8.2), (6.4, 19.6, 0.72), "pertamina_blue", xform=ff)
    lb.add_box((3.2, 0.0, 8.85), (6.8, 20.0, 0.52), "pertamina_red", xform=ff)
    return lb.finalize()


# ---------------------------------------------------------------------------
# 9. FILKOM Complex (7 OSM assets)
# ---------------------------------------------------------------------------

def build_filkom_tower_f(way: dict, nodes, palette, col):
    """Hero 12-story FILKOM F tower (~46m tall!)."""
    lb = LandmarkBuilder("Hero_FILKOM_F", palette, col)
    pts = way_points_2d(way, nodes)
    cx, cy = polygon_centroid(pts)
    ang = dominant_edge_angle(pts)

    # Elevated modern granite plinth
    lb.add_prism(scale_polygon_about_centroid(pts, 1.06), -0.05, 0.85, "ub_dark_grey", "ub_paving")
    # 12 stories * 3.65m = 43.8m -> top at ~44.65m + navy/orange crown up to ~47.2m!
    z0 = 0.85
    floors = 12
    floor_h = 3.65
    total_h = floors * floor_h
    lb.add_prism(pts, z0, z0 + total_h, "ub_glass", "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=z0, floors=floors, floor_h=floor_h,
        wall_mat="ub_glass", glass_mat="ub_glass",
        cornice_mat="ub_white_plaster", pilaster_mat="ub_white_plaster",
        accent_mat="ub_navy", accent_trim_mat="ub_orange_accent",
        pilaster_spacing=3.8, pilaster_width=0.42, pilaster_depth=0.40, parapet_h=2.05,
    )
    # Mechanical penthouse + orange/navy crown accent
    pent = scale_polygon_about_centroid(pts, 0.62)
    lb.add_prism(pent, z0 + total_h + 1.8, z0 + total_h + 4.8, "ub_navy", "ub_concrete")
    lb.add_offset_cornice_band(pent, z0 + total_h + 4.35, z0 + total_h + 4.95, 0.34, "ub_orange_accent")
    # Ground canopy on North side facing campus
    cf = frame_xform((cx, cy + 16.5), ang, 0.0)
    lb.add_box((0.0, 2.5, 4.9), (16.0, 5.2, 0.68), "ub_navy", xform=cf)
    lb.add_box((0.0, 2.5, 5.32), (16.4, 5.5, 0.24), "ub_orange_accent", xform=cf)
    return lb.finalize()


def build_filkom_block(name: str, way: dict, nodes, floors: int, floor_h: float, wall_mat: str, palette, col, plinth_h: float = 0.60):
    lb = LandmarkBuilder(name, palette, col)
    pts = way_points_2d(way, nodes)
    lb.add_prism(scale_polygon_about_centroid(pts, 1.04), -0.05, plinth_h, "ub_dark_grey", "ub_paving")
    lb.add_prism(pts, plinth_h, plinth_h + floors * floor_h, wall_mat, "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=plinth_h, floors=floors, floor_h=floor_h,
        wall_mat=wall_mat, glass_mat="ub_glass",
        cornice_mat="ub_white_plaster", pilaster_mat="ub_white_plaster",
        accent_mat="ub_navy", accent_trim_mat="ub_orange_accent",
        pilaster_spacing=4.2, pilaster_width=0.42, pilaster_depth=0.30, parapet_h=1.15,
    )
    return lb.finalize()


def build_filkom_grb(rel: dict, ways, nodes, palette, col):
    lb = LandmarkBuilder("Hero_FILKOM_GRB", palette, col)
    outer_pts = relation_outer_polygons(rel, ways, nodes)[0]
    inner_pts = []
    for m in rel.get("members", []):
        if m.get("type") == "way" and m.get("role") == "inner":
            inner_pts = ensure_ccw(way_points_2d(ways[m["ref"]], nodes))
            break
    lb.add_prism(scale_polygon_about_centroid(outer_pts, 1.04), -0.05, 0.60, "ub_dark_grey", "ub_paving")
    if inner_pts:
        lb.add_prism(inner_pts, 0.50, 0.68, "ub_concrete", "ub_grass_light")
        lb.add_prism_with_hole(outer_pts, inner_pts, 0.60, 16.0, "ub_white_plaster", "ub_concrete")
        add_modern_facade_layers(
            lb, inner_pts, z_ground=0.60, floors=4, floor_h=3.8,
            wall_mat="ub_white_plaster", glass_mat="ub_glass",
            cornice_mat="ub_white_plaster", pilaster_mat="ub_white_plaster",
            accent_mat="ub_navy", accent_trim_mat="ub_orange_accent",
            pilaster_spacing=4.0, pilaster_width=0.34, pilaster_depth=0.22,
            parapet_h=0.95, reverse_normal=True,
        )
    else:
        lb.add_prism(outer_pts, 0.60, 16.0, "ub_white_plaster", "ub_concrete")
    add_modern_facade_layers(
        lb, outer_pts, z_ground=0.60, floors=4, floor_h=3.8,
        wall_mat="ub_white_plaster", glass_mat="ub_glass",
        cornice_mat="ub_white_plaster", pilaster_mat="ub_white_plaster",
        accent_mat="ub_navy", accent_trim_mat="ub_orange_accent",
        pilaster_spacing=4.0, pilaster_width=0.40, pilaster_depth=0.30, parapet_h=1.15,
    )
    return lb.finalize()


# ---------------------------------------------------------------------------
# 10. Bundaran Tugu UB Monument (centered at way/226021667, on z=0.25 island)
# ---------------------------------------------------------------------------

def build_tugu_bundaran_ub(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Tugu_Bundaran_UB", palette, col)
    pts = way_points_2d(way, nodes)
    cx, cy = polygon_centroid(pts)
    z_base = 0.25  # exact top of planter island from terrain-roads

    # Stepped circular concrete + terracotta fountain basin
    lb.add_cylinder((cx, cy, z_base - 0.02), 6.2, 6.0, 0.30, 32, "ub_concrete", smooth=True)
    lb.add_cylinder((cx, cy, z_base + 0.28), 5.8, 5.7, 0.42, 32, "ub_terracotta_dark", smooth=True)
    # Fountain water surface (slightly recessed inside outer rim)
    lb.add_cylinder((cx, cy, z_base + 0.56), 5.35, 5.35, 0.14, 32, "ub_water", smooth=False)
    # Terracotta outer lip ring above water level
    for k in range(24):
        th = (k / 24.0) * math.tau
        tx = cx + 5.55 * math.cos(th)
        ty = cy + 5.55 * math.sin(th)
        m = Matrix.Translation((tx, ty, z_base + 0.72)) @ Matrix.Rotation(th, 4, "Z")
        lb.add_box((0.0, 0.0, 0.0), (0.48, 1.50, 0.28), "ub_terracotta", xform=m)

    # Central stepped octagonal monument plinth
    lb.add_cylinder((cx, cy, z_base + 0.65), 2.8, 2.4, 0.65, 8, "ub_white_plaster", smooth=False)
    lb.add_cylinder((cx, cy, z_base + 1.30), 2.1, 1.85, 0.85, 8, "ub_navy", smooth=False)
    lb.add_cylinder((cx, cy, z_base + 2.15), 1.98, 1.98, 0.18, 8, "ub_gold", smooth=False)

    # Sculpted UB navy/gold/white obelisk shaft (~8.3m total above island)
    lb.add_cylinder((cx, cy, z_base + 2.33), 1.48, 0.72, 4.65, 4, "ub_white_plaster", smooth=False)
    # Bold navy & gold angled ribs hugging obelisk edges
    for k in range(4):
        ang = k * (math.pi * 0.5) + math.pi * 0.25
        m = Matrix.Translation((cx, cy, z_base + 2.33)) @ Matrix.Rotation(ang, 4, "Z")
        lb.add_box((1.05, 0.0, 2.25), (0.36, 0.34, 4.55), "ub_navy", xform=m)
        lb.add_box((1.22, 0.0, 2.25), (0.14, 0.16, 4.55), "ub_gold", xform=m)

    # Mid-crown lotus/emblem collar in terracotta & gold
    lb.add_cylinder((cx, cy, z_base + 6.98), 0.92, 1.15, 0.42, 8, "ub_terracotta", smooth=False)
    lb.add_cylinder((cx, cy, z_base + 7.40), 1.18, 0.85, 0.35, 8, "ub_gold", smooth=False)
    # Golden obelisk crown / flame finial
    lb.add_cylinder((cx, cy, z_base + 7.75), 0.56, 0.08, 1.18, 8, "ub_gold", smooth=False)

    return lb.finalize()


# ---------------------------------------------------------------------------
# Main Build Entrypoint
# ---------------------------------------------------------------------------

def main():
    ensure_dirs()
    reset_scene()

    palette = get_ub_palette()
    # Add two extra authentic flag colors
    palette["flag_red"] = make_pbr_material("flag_red", (0.76, 0.06, 0.07, 1.0), roughness=0.78, metallic=0.0)
    palette["flag_white"] = make_pbr_material("flag_white", (0.94, 0.94, 0.92, 1.0), roughness=0.78, metallic=0.0)

    nodes, ways, rels, _ = load_osm()
    col = get_or_create_collection("Hero_Landmarks")

    built = []
    # 1. Gapura Utama UB — Jl. Veteran
    built.append(build_gapura_veteran(palette, col))

    # 2. Secondary Gates & Pos Bundaran UB
    built.append(build_secondary_gate("Hero_Gerbang_BNI_Veteran", (184.6, -297.6), 86.3, 16.6, 5.6, (-13.0, 2.5), palette, col))
    built.append(build_secondary_gate("Hero_Gerbang_Suhat", (140.0, 228.5), 50.6, 15.6, 5.6, (12.2, -1.8), palette, col))
    built.append(build_secondary_gate("Hero_Gerbang_Bethek", (306.1, 110.1), 42.4, 9.6, 5.4, (7.6, -2.5), palette, col))
    built.append(build_secondary_gate("Hero_Gerbang_Watugong", (-230.5, 393.4), 170.7, 9.8, 5.4, (8.2, -2.2), palette, col))
    built.append(build_pos_bundaran(ways[1189283912], nodes, palette, col))

    # 3. Gedung Rektorat Complex & Flagpole
    built.append(build_rektorat_tower(rels[21205466], ways, nodes, palette, col))
    built.append(build_rektorat_lama(rels[16086993], ways, nodes, palette, col))
    built.append(build_rektorat_junction(ways[1050437612], nodes, palette, col))
    built.append(build_flagpole_ri(palette, col))

    # 4. Gedung Widyaloka
    built.append(build_widyaloka(ways[395819952], nodes, palette, col))

    # 5. Perpustakaan Pusat Brawijaya & Gedung Baru
    built.append(build_perpustakaan_pusat(rels[17960607], ways, nodes, palette, col))
    built.append(build_perpustakaan_baru(ways[438091374], nodes, palette, col))

    # 6. Masjid Raden Patah (+ real minaret way/1548277859)
    built.append(build_masjid_raden_patah(ways[395819948], ways.get(1548277859), nodes, palette, col))

    # 7. Gedung Samantha Krida
    built.append(build_samantha_krida(ways[395819942], nodes, palette, col))

    # 8. GOR Pertamina UB
    built.append(build_gor_pertamina(ways[395819941], nodes, palette, col))

    # 9. FILKOM Complex (all 7 OSM IDs)
    built.append(build_filkom_tower_f(ways[249845784], nodes, palette, col))
    built.append(build_filkom_block("Hero_FILKOM_G", ways[395819918], nodes, 4, 3.85, "ub_cream_plaster", palette, col))
    built.append(build_filkom_block("Hero_FILKOM_A", ways[395819958], nodes, 5, 3.85, "ub_white_plaster", palette, col))
    built.append(build_filkom_block("Hero_FILKOM_Ext", ways[1053831364], nodes, 4, 3.75, "ub_white_plaster", palette, col, plinth_h=0.50))
    built.append(build_filkom_block("Hero_FILKOM_H", ways[395819924], nodes, 4, 3.75, "ub_cream_plaster", palette, col))
    built.append(build_filkom_block("Hero_FILKOM_GKM", ways[395819925], nodes, 5, 3.85, "ub_white_plaster", palette, col))
    built.append(build_filkom_grb(rels[9617075], ways, nodes, palette, col))

    # 10. Bundaran Tugu UB Monument
    built.append(build_tugu_bundaran_ub(ways[226021667], nodes, palette, col))

    # Verification pass: check non-empty, no NaN vertices, compute stats
    total_verts = 0
    total_tris = 0
    nan_count = 0
    empty_count = 0
    for obj in built:
        me = obj.data
        if len(me.vertices) == 0 or len(me.polygons) == 0:
            empty_count += 1
            print(f"[WARN] EMPTY mesh: {obj.name}")
        for v in me.vertices:
            if any(math.isnan(c) or math.isinf(c) for c in v.co):
                nan_count += 1
        me.calc_loop_triangles()
        ntris = len(me.loop_triangles)
        total_verts += len(me.vertices)
        total_tris += ntris
        xs = [v.co.x for v in me.vertices]
        ys = [v.co.y for v in me.vertices]
        zs = [v.co.z for v in me.vertices]
        print(
            f"  {obj.name:28s} verts={len(me.vertices):5d} tris={ntris:5d} "
            f"mats={len(me.materials):2d} "
            f"Z=[{min(zs):.2f},{max(zs):.2f}] XY=({(min(xs)+max(xs))*0.5:.1f},{(min(ys)+max(ys))*0.5:.1f})"
        )

    print(f"\nTOTAL: objects={len(built)} verts={total_verts} tris={total_tris} empty={empty_count} nan={nan_count}")
    if empty_count or nan_count:
        raise RuntimeError(f"Validation failed: empty={empty_count}, nan={nan_count}")

    save_blend(OUTPUT_BLEND)
    export_glb(OUTPUT_GLB, selected_only=False, draco=True, draco_level=6)
    size_mb = OUTPUT_GLB.stat().st_size / (1024.0 * 1024.0)
    print(f"Saved:  {OUTPUT_BLEND}")
    print(f"Export: {OUTPUT_GLB} ({size_mb:.3f} MB)")


if __name__ == "__main__":
    main()
