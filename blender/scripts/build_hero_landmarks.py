"""Build reference-accurate Architectural Clean & Realistic hero landmarks for Kampus I UB (Blender 5.3+).

Matches real UB photos (Gedung Rektorat, Bundaran Tugu UB Clock Tower, FILKOM F, FEB Gedung Utama,
Gapura Utama Veteran, MRP, Samkri, GOR Pertamina, Perpustakaan Pusat, Widyaloka) with crisp 3D signage
and official packed UB logo emblems (`blender/textures/logo-ub.png`).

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
from mathutils import Euler, Matrix, Vector, geometry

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
    load_osm,
    make_3d_text,
    make_curved_3d_text,
    make_pbr_material,
    make_ub_logo_emblem,
    polygon_centroid,
    relation_outer_polygons,
    reset_scene,
    save_blend,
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

    def add_oriented_strut(
        self,
        p0: Vector,
        p1: Vector,
        thickness: float,
        mat: str,
        xform: Matrix | None = None,
        segments: int = 4,
    ):
        d = p1 - p0
        length = d.length
        if length < 1e-4:
            return
        mid = (p0 + p1) * 0.5
        quat = Vector((0.0, 0.0, 1.0)).rotation_difference(d.normalized())
        m = Matrix.Translation(mid) @ quat.to_matrix().to_4x4()
        if xform is not None:
            m = xform @ m
        ret = bmesh.ops.create_cone(
            self.bm,
            cap_ends=True,
            cap_tris=False,
            segments=segments,
            radius1=thickness * 0.5,
            radius2=thickness * 0.5,
            depth=length,
            matrix=m,
        )
        faces = {f for v in ret["verts"] for f in v.link_faces}
        self._tag_faces(faces, mat, smooth=(segments >= 8))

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
            f.smooth = smooth and abs(f.normal.z) < 0.85 if xform is None else smooth
        return verts

    def add_ring_wall(
        self,
        center_xy: tuple[float, float],
        r_inner: float,
        r_outer: float,
        z_bot: float,
        z_top: float,
        segments: int,
        mat: str,
        smooth: bool = True,
    ):
        cx, cy = center_xy
        mi = self._mi(mat)
        ob, ot, ib, it = [], [], [], []
        for i in range(segments):
            th = (i / float(segments)) * math.tau
            ct, st = math.cos(th), math.sin(th)
            ob.append(self.bm.verts.new((cx + ct * r_outer, cy + st * r_outer, z_bot)))
            ot.append(self.bm.verts.new((cx + ct * r_outer, cy + st * r_outer, z_top)))
            ib.append(self.bm.verts.new((cx + ct * r_inner, cy + st * r_inner, z_bot)))
            it.append(self.bm.verts.new((cx + ct * r_inner, cy + st * r_inner, z_top)))
        for i in range(segments):
            j = (i + 1) % segments
            f_out = self.bm.faces.new((ob[i], ob[j], ot[j], ot[i]))
            f_in = self.bm.faces.new((ib[j], ib[i], it[i], it[j]))
            f_top = self.bm.faces.new((ot[i], ot[j], it[j], it[i]))
            for f, sm in ((f_out, smooth), (f_in, smooth), (f_top, False)):
                f.material_index = mi
                f.smooth = sm

    def add_hipped_frustum(
        self,
        base_size: tuple[float, float],
        top_size: tuple[float, float],
        z_bot: float,
        z_top: float,
        mat_roof: str,
        mat_soffit: str | None = None,
        xform: Matrix | None = None,
        add_ridge_trim: str | None = None,
    ):
        """Build a clean truncated hipped/joglo pyramid roof tier (or ridge roof if top_size has 0)."""
        bx, by = base_size[0] * 0.5, base_size[1] * 0.5
        tx, ty = top_size[0] * 0.5, top_size[1] * 0.5
        pts_b = [(-bx, -by, z_bot), (bx, -by, z_bot), (bx, by, z_bot), (-bx, by, z_bot)]
        pts_t = [(-tx, -ty, z_top), (tx, -ty, z_top), (tx, ty, z_top), (-tx, ty, z_top)]
        bv = [self.bm.verts.new((xform @ Vector(p)) if xform else Vector(p)) for p in pts_b]
        tv = [self.bm.verts.new((xform @ Vector(p)) if xform else Vector(p)) for p in pts_t]
        mi_r = self._mi(mat_roof)
        mi_s = self._mi(mat_soffit if mat_soffit else mat_roof)
        for i in range(4):
            j = (i + 1) % 4
            f = self.bm.faces.new((bv[i], bv[j], tv[j], tv[i]))
            f.material_index = mi_r
            f.smooth = False
        f_top = self.bm.faces.new(tv)
        f_top.material_index = mi_r
        f_bot = self.bm.faces.new(list(reversed(bv)))
        f_bot.material_index = mi_s

        if add_ridge_trim:
            for i in range(4):
                p0 = Vector(pts_b[i])
                p1 = Vector(pts_t[i])
                self.add_oriented_strut(p0, p1, 0.22, add_ridge_trim, xform=xform, segments=4)
            for i in range(4):
                p0 = Vector(pts_t[i])
                p1 = Vector(pts_t[(i + 1) % 4])
                self.add_oriented_strut(p0, p1, 0.24, add_ridge_trim, xform=xform, segments=4)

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
        cx, cy, cz = center
        rings = []
        for iv in range(v_segs):
            t = iv / float(v_segs)
            phi = t * (math.pi * 0.5)
            r_base = math.cos(phi)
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
        bv, tv = [], []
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
        ob = [self.bm.verts.new((x, y, z_bot)) for x, y in outer]
        ot = [self.bm.verts.new((x, y, z_top)) for x, y in outer]
        ib = [self.bm.verts.new((x, y, z_bot)) for x, y in inner]
        it = [self.bm.verts.new((x, y, z_top)) for x, y in inner]
        mi_w = self._mi(mat_wall)
        mi_t = self._mi(mat_top if mat_top else mat_wall)
        for i in range(len(outer)):
            j = (i + 1) % len(outer)
            try:
                self.bm.faces.new((ob[i], ob[j], ot[j], ot[i])).material_index = mi_w
            except ValueError:
                pass
        for i in range(len(inner)):
            j = (i + 1) % len(inner)
            try:
                self.bm.faces.new((ib[j], ib[i], it[i], it[j])).material_index = mi_w
            except ValueError:
                pass
        all_tv = ot + it
        outer_v3 = [Vector((x, y, 0.0)) for x, y in outer]
        inner_v3 = [Vector((x, y, 0.0)) for x, y in reversed(inner)]
        n_out = len(outer)
        n_in = len(inner)
        tris = geometry.tessellate_polygon([outer_v3, inner_v3])
        for a, b, c in tris:
            def remap(idx):
                if idx < n_out:
                    return all_tv[idx]
                return all_tv[n_out + (n_in - 1) - (idx - n_out)]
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
    ):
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
            nx, ny = dy / L, -dx / L
            if reverse_normal:
                nx, ny = -nx, -ny
            p0 = Vector((x0 + nx * offset_out, y0 + ny * offset_out, z_bot))
            p1 = Vector((x1 + nx * offset_out, y1 + ny * offset_out, z_bot))
            p2 = Vector((x1 + nx * offset_out, y1 + ny * offset_out, z_top))
            p3 = Vector((x0 + nx * offset_out, y0 + ny * offset_out, z_top))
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
        min_edge_len: float = 4.2,
    ):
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
                dist = (k / float(count)) * L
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
        add_ribs: bool = True,
        rib_count: int = 8,
        rib_mat: str = "ub_white_plaster",
        rib_width: float = 0.72,
        rib_proud: float = 0.52,
    ):
        hx = length * 0.5
        hy = span * 0.5
        outer_arc = []
        inner_arc = []
        for i in range(segs_arc + 1):
            ang = math.pi * (i / float(segs_arc))
            outer_arc.append((math.cos(ang) * hy, z_spring + math.sin(ang) * rise))
            inner_arc.append((math.cos(ang) * max(0.5, hy - thickness), z_spring + math.sin(ang) * max(0.5, rise - thickness)))

        mi_r = self._mi(mat_roof)
        mi_t = self._mi(mat_trim)
        ov0 = [self.bm.verts.new(xform @ Vector((-hx, y, z))) for y, z in outer_arc]
        ov1 = [self.bm.verts.new(xform @ Vector((+hx, y, z))) for y, z in outer_arc]
        iv0 = [self.bm.verts.new(xform @ Vector((-hx, y, z))) for y, z in inner_arc]
        iv1 = [self.bm.verts.new(xform @ Vector((+hx, y, z))) for y, z in inner_arc]
        for i in range(segs_arc):
            f1 = self.bm.faces.new((ov0[i], ov1[i], ov1[i + 1], ov0[i + 1]))
            f1.material_index = mi_r
            f1.smooth = True
            f2 = self.bm.faces.new((iv0[i + 1], iv1[i + 1], iv1[i], iv0[i]))
            f2.material_index = mi_t
            f2.smooth = True
        self.bm.faces.new((ov0[0], iv0[0], iv1[0], ov1[0])).material_index = mi_t
        self.bm.faces.new((ov1[-1], iv1[-1], iv0[-1], ov0[-1])).material_index = mi_t

        cb = self.bm.verts.new(xform @ Vector((-hx, 0.0, z_spring)))
        cf = self.bm.verts.new(xform @ Vector((+hx, 0.0, z_spring)))
        for i in range(segs_arc):
            self.bm.faces.new((cb, ov0[i + 1], ov0[i])).material_index = mi_t
            self.bm.faces.new((cf, ov1[i], ov1[i + 1])).material_index = mi_t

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
                    if nz < 0 and abs(ny) < 0.2:
                        ny, nz = -ny, -nz
                    ang = math.atan2(dz, dy)
                    m = xform @ Matrix.Translation((rx, my + ny * rib_proud * 0.45, mz + nz * rib_proud * 0.45)) @ Matrix.Rotation(ang, 4, "X")
                    self.add_box((0.0, 0.0, 0.0), (rib_width, seg_l + 0.08, rib_proud), rib_mat, xform=m)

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
# Helpers
# ---------------------------------------------------------------------------

def frame_xform(center_xy: tuple[float, float], angle_rad: float, z: float = 0.0) -> Matrix:
    return Matrix.Translation((center_xy[0], center_xy[1], z)) @ Matrix.Rotation(angle_rad, 4, "Z")


def local_to_world(xform: Matrix, pos: tuple[float, float, float]) -> tuple[float, float, float]:
    v = xform @ Vector(pos)
    return (v.x, v.y, v.z)


def place_sign(
    name: str,
    text: str,
    xform: Matrix,
    local_pos: tuple[float, float, float],
    normal_local_angle_rad: float,
    size: float,
    mat,
    col,
    depth: float = 0.12,
    resolution_u: int = 1,
):
    """Place crisp 3D text in local landmark frame facing outward along `normal_local_angle_rad`."""
    wpos = local_to_world(xform, local_pos)
    frame_ang = math.atan2(xform[1][0], xform[0][0])
    rot_z = frame_ang + normal_local_angle_rad + math.pi * 0.5
    return make_3d_text(
        name, text, size=size, depth=depth, material=mat,
        location=wpos, rot_z=rot_z, collection=col, resolution_u=resolution_u,
    )


def place_logo(
    name: str,
    xform: Matrix,
    local_pos: tuple[float, float, float],
    normal_local_angle_rad: float,
    width: float,
    height: float,
    col,
):
    wpos = local_to_world(xform, local_pos)
    frame_ang = math.atan2(xform[1][0], xform[0][0])
    rot_z = frame_ang + normal_local_angle_rad + math.pi * 0.5
    return make_ub_logo_emblem(name, width=width, height=height, location=wpos, rot_z=rot_z, collection=col)


def dominant_edge_angle(pts: list[tuple[float, float]]) -> float:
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
    ca, sa = math.cos(-angle_rad), math.sin(-angle_rad)
    local = [(p[0] * ca - p[1] * sa, p[0] * sa + p[1] * ca) for p in pts]
    xs = [p[0] for p in local]
    ys = [p[1] for p in local]
    lcx = (min(xs) + max(xs)) * 0.5
    lcy = (min(ys) + max(ys)) * 0.5
    sx = max(xs) - min(xs)
    sy = max(ys) - min(ys)
    ca2, sa2 = math.cos(angle_rad), math.sin(angle_rad)
    return (lcx * ca2 - lcy * sa2, lcx * sa2 + lcy * ca2), sx, sy


def scale_polygon_about_centroid(pts: list[tuple[float, float]], scale: float) -> list[tuple[float, float]]:
    cx, cy = polygon_centroid(pts)
    return [(cx + (x - cx) * scale, cy + (y - cy) * scale) for x, y in pts]


def best_facing_edge(pts: list[tuple[float, float]], target_dir: tuple[float, float], min_len: float = 8.0):
    tx, ty = target_dir
    mag = math.hypot(tx, ty) or 1.0
    tx, ty = tx / mag, ty / mag
    best_dot = -2.0
    best_mid = polygon_centroid(pts)
    best_ang = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy)
        if L < min_len:
            continue
        nx, ny = dy / L, -dx / L
        d = nx * tx + ny * ty
        if d > best_dot:
            best_dot = d
            best_mid = ((x0 + x1) * 0.5, (y0 + y1) * 0.5)
            best_ang = math.atan2(ny, nx)
    return best_mid, best_ang


def add_modern_facade_layers(
    lb: LandmarkBuilder,
    pts: list[tuple[float, float]],
    z_ground: float,
    floors: int,
    floor_h: float,
    glass_mat: str = "glass_realistic_dark",
    cornice_mat: str = "filkom_cream",
    pilaster_mat: str = "filkom_ochre",
    accent_mat: str = "filkom_charcoal",
    accent_trim_mat: str | None = "filkom_ochre",
    pilaster_spacing: float = 4.4,
    pilaster_width: float = 0.45,
    pilaster_depth: float = 0.36,
    parapet_h: float = 1.15,
    reverse_normal: bool = False,
):
    total_h = floors * floor_h
    for fl in range(floors):
        zf0 = z_ground + fl * floor_h
        win_bot = zf0 + (0.72 if fl == 0 else 0.95)
        win_top = zf0 + floor_h - 0.55
        lb.add_offset_wall_ribbons(pts, win_bot, win_top, 0.08 if not reverse_normal else -0.08, glass_mat, reverse_normal=reverse_normal)
        if fl > 0:
            lb.add_offset_cornice_band(pts, zf0 - 0.14, zf0 + 0.32, 0.24, cornice_mat, reverse_normal=reverse_normal)
    lb.add_edge_pilasters(
        pts, z_ground, z_ground + total_h, spacing=pilaster_spacing,
        width=pilaster_width, depth_out=pilaster_depth, mat=pilaster_mat, reverse_normal=reverse_normal,
    )
    lb.add_offset_cornice_band(pts, z_ground + total_h - 0.30, z_ground + total_h + parapet_h, 0.36, accent_mat, reverse_normal=reverse_normal)
    if accent_trim_mat:
        lb.add_offset_cornice_band(pts, z_ground + total_h + parapet_h - 0.22, z_ground + total_h + parapet_h + 0.14, 0.44, accent_trim_mat, reverse_normal=reverse_normal)


def add_guardhouse(lb: LandmarkBuilder, xform: Matrix, center_local: tuple[float, float], width: float = 3.6, depth: float = 3.2, height: float = 3.1):
    cx, cy = center_local
    m = xform @ Matrix.Translation((cx, cy, 0.0))
    lb.add_box((0.0, 0.0, 0.20), (width + 0.65, depth + 0.65, 0.40), "ub_terracotta_dark", xform=m)
    lb.add_box((0.0, 0.0, 0.40 + 0.48), (width, depth, 0.96), "filkom_cream", xform=m)
    lb.add_box((0.0, 0.0, 0.40 + 1.52), (width - 0.18, depth - 0.18, 1.15), "glass_realistic_dark", xform=m)
    for sx in (-1, 1):
        for sy in (-1, 1):
            lb.add_box((sx * (width * 0.5 - 0.14), sy * (depth * 0.5 - 0.14), 0.40 + 1.52), (0.28, 0.28, 1.18), "rektorat_white", xform=m)
    lb.add_box((0.0, 0.0, 0.40 + 2.34), (width + 0.18, depth + 0.18, 0.46), "ub_terracotta", xform=m)
    lb.add_hipped_frustum((width + 2.1, depth + 2.1), (width * 0.52, depth * 0.42), height - 0.15, height + 0.85, "rektorat_roof_brown", "rektorat_spandrel", xform=m)


def add_planter_bed(
    lb: LandmarkBuilder,
    xform: Matrix,
    center_local: tuple[float, float],
    length: float,
    width: float,
    z_base: float = 0.0,
    curb_mat: str = "ub_terracotta",
    include_flowers: bool = True,
):
    """Low terracotta/stone planter box brimming with layered rich green, gold & flowering shrubs."""
    cx, cy = center_local
    m = xform @ Matrix.Translation((cx, cy, z_base))
    lb.add_box((0.0, 0.0, 0.28), (length, width, 0.56), curb_mat, xform=m)
    lb.add_box((0.0, 0.0, 0.58), (length + 0.12, width + 0.12, 0.08), "filkom_cream", xform=m)
    lb.add_box((0.0, 0.0, 0.52), (max(0.4, length - 0.26), max(0.3, width - 0.26), 0.12), "ub_soil", xform=m)
    count = max(2, int(round(length / 0.88)))
    for i in range(count):
        t = (i / float(max(1, count - 1))) - 0.5 if count > 1 else 0.0
        px = t * max(0.0, length - 0.95)
        py = (0.12 if i % 2 == 0 else -0.12) * min(1.0, width * 0.45)
        r = 0.44 + (i % 3) * 0.07
        mat = "shrub_green_rich" if i % 3 != 1 else "shrub_yellow_gold"
        lb.add_uv_dome((px, py, 0.56), r, r * 0.84, 8, 5, mat, xform=m)
        if include_flowers and i % 2 == 0:
            fl_mat = "flower_crimson" if (i // 2) % 2 == 0 else "flower_magenta"
            lb.add_uv_dome((px + 0.14, py - 0.10, 0.56 + r * 0.58), 0.19, 0.16, 6, 4, fl_mat, xform=m)


def add_terracotta_urn(lb: LandmarkBuilder, xform: Matrix, base_local: tuple[float, float, float], scale: float = 1.0):
    """Sculpted Majapahit stone/terracotta urn topped with ornamental shrub or stone finial."""
    bx, by, bz = base_local
    m = xform @ Matrix.Translation((bx, by, bz))
    lb.add_box((0.0, 0.0, 0.12 * scale), (0.68 * scale, 0.68 * scale, 0.24 * scale), "filkom_cream", xform=m)
    lb.add_cylinder((0.0, 0.0, 0.24 * scale), 0.20 * scale, 0.34 * scale, 0.42 * scale, 10, "ub_terracotta", xform=m, smooth=True)
    lb.add_cylinder((0.0, 0.0, 0.66 * scale), 0.38 * scale, 0.28 * scale, 0.22 * scale, 10, "ub_terracotta_dark", xform=m, smooth=True)
    lb.add_uv_dome((0.0, 0.0, 0.84 * scale), 0.36 * scale, 0.34 * scale, 8, 5, "shrub_green_rich", xform=m)
    lb.add_uv_dome((0.0, 0.0, 1.04 * scale), 0.16 * scale, 0.14 * scale, 6, 4, "flower_crimson", xform=m)


def add_surya_majapahit(lb: LandmarkBuilder, xform: Matrix, center_local: tuple[float, float, float], normal_y_sign: float, radius: float = 0.88):
    """Carved golden radial 8-ray Surya Majapahit medallion recessed on a dark slate/navy plaque."""
    cx, cy, cz = center_local
    m = xform @ Matrix.Translation((cx, cy, cz)) @ Matrix.Rotation(math.pi * 0.5, 4, "X")
    # Dark recessed stone frame
    lb.add_box((0.0, 0.0, 0.0), (radius * 2.35, radius * 2.35, 0.12), "bundaran_slate", xform=m)
    lb.add_box((0.0, 0.0, -normal_y_sign * 0.04), (radius * 2.02, radius * 2.02, 0.10), "ub_terracotta_dark", xform=m)
    # 8 golden radial rays + central lotus disk
    off_z = -normal_y_sign * 0.11
    for k in range(8):
        ang = (k / 8.0) * math.tau
        rm = m @ Matrix.Translation((0.0, 0.0, off_z)) @ Matrix.Rotation(ang, 4, "Z")
        lb.add_box((radius * 0.52, 0.0, 0.0), (radius * 0.68, 0.14 if k % 2 == 0 else 0.10, 0.08), "sign_gold_3d", xform=rm)
    lb.add_cylinder((0.0, 0.0, off_z - 0.05), radius * 0.34, radius * 0.34, 0.10, 16, "sign_gold_3d", xform=m, smooth=True)


def add_hvac_cluster(lb: LandmarkBuilder, xform: Matrix, center_local: tuple[float, float], z_roof: float, count: int = 3):
    """Crisp rooftop MEP/HVAC chiller unit bank with dark fan grilles."""
    cx, cy = center_local
    m = xform @ Matrix.Translation((cx, cy, z_roof))
    lb.add_box((0.0, 0.0, 0.14), (count * 2.1 + 0.6, 2.4, 0.28), "ub_concrete", xform=m)
    for i in range(count):
        ox = (i - (count - 1) * 0.5) * 2.05
        lb.add_box((ox, 0.0, 0.92), (1.65, 1.85, 1.32), "hvac_metal", xform=m)
        lb.add_cylinder((ox, 0.0, 1.56), 0.56, 0.56, 0.08, 12, "bundaran_granite_black", xform=m, smooth=False)
        lb.add_box((ox, 0.94, 0.92), (1.28, 0.08, 0.92), "bundaran_slate", xform=m)


def add_stair_bulkhead(lb: LandmarkBuilder, xform: Matrix, center_local: tuple[float, float], z_roof: float, size: tuple[float, float, float] = (4.8, 3.8, 2.7), mat: str = "rektorat_white"):
    cx, cy = center_local
    sx, sy, sz = size
    m = xform @ Matrix.Translation((cx, cy, z_roof))
    lb.add_box((0.0, 0.0, sz * 0.5), (sx, sy, sz), mat, xform=m)
    lb.add_box((0.0, 0.0, sz + 0.12), (sx + 0.36, sy + 0.36, 0.24), "bundaran_slate", xform=m)
    lb.add_box((sx * 0.5 + 0.03, 0.0, 1.05), (0.08, 1.05, 2.10), "bundaran_granite_black", xform=m)


def add_curved_band(
    lb: LandmarkBuilder,
    center_xy: tuple[float, float],
    radius: float,
    z_bot: float,
    z_top: float,
    thickness: float,
    center_angle_rad: float,
    arc_span_rad: float,
    mat: str,
    segments: int = 24,
):
    """Add an opaque curved backing band segment along a circular arc (for curved 3D rim signs)."""
    cx, cy = center_xy
    r_in = radius - thickness * 0.5
    r_out = radius + thickness * 0.5
    mi = lb._mi(mat)
    ob, ot, ib, it = [], [], [], []
    half = arc_span_rad * 0.5
    for i in range(segments + 1):
        a = center_angle_rad - half + (i / float(segments)) * arc_span_rad
        ct, st = math.cos(a), math.sin(a)
        ob.append(lb.bm.verts.new((cx + ct * r_out, cy + st * r_out, z_bot)))
        ot.append(lb.bm.verts.new((cx + ct * r_out, cy + st * r_out, z_top)))
        ib.append(lb.bm.verts.new((cx + ct * r_in, cy + st * r_in, z_bot)))
        it.append(lb.bm.verts.new((cx + ct * r_in, cy + st * r_in, z_top)))
    for i in range(segments):
        for face_vs in (
            (ob[i], ob[i + 1], ot[i + 1], ot[i]),
            (ib[i + 1], ib[i], it[i], it[i + 1]),
            (ot[i], ot[i + 1], it[i + 1], it[i]),
            (ib[i], ib[i + 1], ob[i + 1], ob[i]),
        ):
            f = lb.bm.faces.new(face_vs)
            f.material_index = mi
            f.smooth = True
    lb.bm.faces.new((ib[0], ob[0], ot[0], it[0])).material_index = mi
    lb.bm.faces.new((ob[-1], ib[-1], it[-1], ot[-1])).material_index = mi


def add_barrier_arm(lb: LandmarkBuilder, xform: Matrix, base_local: tuple[float, float], side_sign: float, angle_open_deg: float = 80.0):
    bx, by = base_local
    m = xform @ Matrix.Translation((bx, by, 0.0))
    lb.add_box((0.0, 0.0, 0.55), (0.34, 0.38, 1.10), "bundaran_granite_black", xform=m)
    lb.add_box((0.0, 0.0, 1.14), (0.38, 0.42, 0.12), "sign_gold_3d", xform=m)
    arm_len = 3.5
    rot = Matrix.Rotation(math.radians(-side_sign * (90.0 - angle_open_deg)), 4, "Y")
    am = m @ Matrix.Translation((0.0, 0.0, 0.92)) @ rot
    lb.add_box((0.0, 0.0, arm_len * 0.5), (0.08, 0.10, arm_len), "rektorat_white", xform=am)
    for k in range(3):
        lb.add_box((0.0, 0.0, 0.65 + k * 1.0), (0.095, 0.115, 0.38), "pertamina_red", xform=am)


# ---------------------------------------------------------------------------
# 1. Gapura Utama UB — Jl. Veteran (way/1189283906) & Secondary Gates
# ---------------------------------------------------------------------------

def build_gapura_veteran(palette, col):
    lb = LandmarkBuilder("Hero_Gapura_Veteran", palette, col)
    xf = frame_xform((-50.3, -370.0), math.radians(-5.0), 0.0)
    extras = []

    def add_candi_bentar_tower(tx: float):
        tm = xf @ Matrix.Translation((tx, 0.0, 0.0))
        # Rich Majapahit Wringin Lawang stepped terracotta brick + cream stone mouldings + dark slate caps
        lb.add_box((0.0, 0.0, 0.48), (4.8, 5.4, 0.96), "ub_terracotta_dark", xform=tm)
        lb.add_box((0.0, 0.0, 1.08), (4.55, 5.10, 0.24), "filkom_cream", xform=tm)
        lb.add_box((0.0, 0.0, 1.48), (4.30, 4.80, 0.56), "ub_terracotta", xform=tm)
        lb.add_box((0.0, 0.0, 1.88), (4.50, 5.00, 0.22), "bundaran_slate", xform=tm)
        # Main carved terracotta shaft
        lb.add_box((0.0, 0.0, 4.60), (3.65, 4.10, 5.20), "ub_terracotta", xform=tm)
        for sx in (-1, 1):
            for sy in (-1, 1):
                lb.add_box((sx * 1.72, sy * 1.94, 4.60), (0.58, 0.58, 5.40), "ub_terracotta_dark", xform=tm)
        # Recessed gold Surya Majapahit carved medallions + stepped terracotta frieze bands on N/S faces
        for sy in (-1, 1):
            add_surya_majapahit(lb, tm, (0.0, sy * 2.12, 4.75), sy, radius=0.78)
            lb.add_box((0.0, sy * 2.12, 2.75), (2.40, 0.14, 0.22), "ub_terracotta_dark", xform=tm)
            lb.add_box((0.0, sy * 2.14, 2.98), (2.20, 0.12, 0.14), "filkom_cream", xform=tm)
            lb.add_box((0.0, sy * 2.12, 6.45), (2.40, 0.14, 0.22), "ub_terracotta_dark", xform=tm)
            lb.add_box((0.0, sy * 2.14, 6.68), (2.20, 0.12, 0.14), "filkom_cream", xform=tm)
        # Uplight bollards flanking tower base
        for bx in (-1.65, 1.65):
            lb.add_cylinder((bx, -3.15, 0.0), 0.14, 0.12, 0.72, 8, "bundaran_granite_black", xform=tm, smooth=False)
            lb.add_cylinder((bx, -3.15, 0.72), 0.13, 0.13, 0.18, 8, "lamp_warm_glow", xform=tm, smooth=True)
        # Stepped upper candi crown with dark slate cap mouldings
        tiers = [
            (7.20, 0.34, 4.45, 4.90, "bundaran_slate"),
            (7.54, 0.30, 4.20, 4.60, "filkom_cream"),
            (7.84, 0.88, 3.65, 4.05, "ub_terracotta"),
            (8.72, 0.26, 3.98, 4.38, "bundaran_slate"),
            (8.98, 0.78, 3.05, 3.40, "ub_terracotta"),
            (9.76, 0.24, 3.36, 3.70, "filkom_cream"),
            (10.00, 0.68, 2.40, 2.65, "ub_terracotta_dark"),
            (10.68, 0.22, 2.68, 2.94, "bundaran_slate"),
            (10.90, 0.62, 1.75, 1.95, "ub_terracotta"),
            (11.52, 0.20, 1.98, 2.18, "bundaran_slate"),
            (11.72, 0.54, 1.15, 1.30, "ub_terracotta_dark"),
        ]
        for zb, h, sx, sy, mat in tiers:
            lb.add_box((0.0, 0.0, zb + h * 0.5), (sx, sy, h), mat, xform=tm)
        # Refined bronze-gold candi lotus finial
        lb.add_cylinder((0.0, 0.0, 12.26), 0.42, 0.14, 1.12, 8, "sign_gold_3d", xform=tm, smooth=False)
        lb.add_cylinder((0.0, 0.0, 13.38), 0.22, 0.03, 0.62, 8, "bundaran_cupola_bronze", xform=tm, smooth=False)

    # Clear drive-through opening: 10.6*2 - 4.8 = 16.4m wide × 6.8m high!
    add_candi_bentar_tower(-10.6)
    add_candi_bentar_tower(+10.6)

    # Overhead portal lintel (terracotta/slate heritage beam with dark navy nameplate)
    lb.add_box((0.0, 0.0, 7.98), (18.6, 3.10, 2.24), "ub_navy", xform=xf)
    lb.add_box((0.0, 0.0, 6.80), (19.0, 3.55, 0.26), "filkom_cream", xform=xf)
    lb.add_box((0.0, 0.0, 9.22), (19.6, 3.75, 0.32), "bundaran_slate", xform=xf)
    lb.add_box((0.0, 0.0, 9.52), (18.8, 3.35, 0.28), "ub_terracotta", xform=xf)
    for sy, nang in ((-1.0, -math.pi * 0.5), (1.0, math.pi * 0.5)):
        lb.add_box((0.0, sy * 1.62, 7.06), (17.2, 0.12, 0.12), "sign_gold_3d", xform=xf)
        lb.add_box((0.0, sy * 1.62, 8.88), (17.2, 0.12, 0.12), "sign_gold_3d", xform=xf)
        # Official UB Logo Emblem centered inside gold rim frame
        med_m = xf @ Matrix.Translation((0.0, sy * 1.62, 7.98)) @ Matrix.Rotation(math.pi * 0.5, 4, "X")
        lb.add_cylinder((0.0, 0.0, -0.05), 0.94, 0.94, 0.12, 24, "sign_gold_3d", xform=med_m)
        suffix = "S" if sy < 0 else "N"
        extras.append(place_logo(f"Hero_Logo_Gapura_{suffix}", xf, (0.0, sy * 1.78, 7.98), nang, 1.65, 1.65, col))
        # Crisp flanking gold 3D text reading left-to-right from BOTH South (approach) and North (exit)
        # Note: facing South (sy=-1), viewer's left is -X; facing North (sy=+1), viewer's left is +X!
        sign_side = 1.0 if sy < 0 else -1.0
        extras.append(place_sign(f"Hero_Sign_Gapura_L_{suffix}", "UNIVERSITAS", xf, (-4.45 * sign_side, sy * 1.76, 7.98), nang, 0.78, palette["sign_gold_3d"], col, depth=0.12))
        extras.append(place_sign(f"Hero_Sign_Gapura_R_{suffix}", "BRAWIJAYA", xf, (+4.35 * sign_side, sy * 1.76, 7.98), nang, 0.78, palette["sign_gold_3d"], col, depth=0.12))

    # Flanking Majapahit brick wing walls + stone finial urns + colorful brick planter beds
    for side in (-1, 1):
        lb.add_box((side * 15.2, 0.0, 0.85), (5.2, 0.92, 1.70), "ub_terracotta", xform=xf)
        lb.add_box((side * 15.2, 0.0, 1.78), (5.5, 1.12, 0.18), "bundaran_slate", xform=xf)
        lb.add_box((side * 17.8, 0.0, 1.35), (1.15, 1.35, 2.70), "ub_terracotta_dark", xform=xf)
        lb.add_box((side * 17.8, 0.0, 2.82), (1.42, 1.62, 0.24), "filkom_cream", xform=xf)
        add_terracotta_urn(lb, xf, (side * 17.8, 0.0, 2.94), scale=0.95)
        add_planter_bed(lb, xf, (side * 15.2, -1.35), 4.4, 1.15, z_base=0.0, curb_mat="ub_terracotta", include_flowers=True)

    add_guardhouse(lb, xf, (-14.8, 3.8), width=3.6, depth=3.2, height=3.3)
    # Crisp guardhouse `POS SATPAM UB` 3D sign facing South toward incoming visitors
    extras.append(place_sign("Hero_Sign_Gapura_Pos", "POS SATPAM UB", xf, (-14.8, 3.8 - 1.78, 2.72), -math.pi * 0.5, 0.30, palette["sign_gold_3d"], col, depth=0.06))
    add_barrier_arm(lb, xf, (-8.05, 1.3), -1.0, angle_open_deg=80.0)
    add_barrier_arm(lb, xf, (+8.05, -1.3), +1.0, angle_open_deg=80.0)
    return [lb.finalize()] + extras


def build_secondary_gate(
    name: str,
    label_text: str,
    center_xy: tuple[float, float],
    road_angle_deg: float,
    clear_span: float,
    soffit_h: float,
    guardhouse_offset: tuple[float, float],
    palette,
    col,
):
    lb = LandmarkBuilder(name, palette, col)
    extras = []
    gate_angle = math.radians(road_angle_deg - 90.0)
    xf = frame_xform(center_xy, gate_angle, 0.0)

    pier_w = 2.0
    pier_d = 2.8
    pier_x = clear_span * 0.5 + pier_w * 0.5
    for side in (-1, 1):
        pm = xf @ Matrix.Translation((side * pier_x, 0.0, 0.0))
        lb.add_box((0.0, 0.0, 0.40), (pier_w + 0.58, pier_d + 0.58, 0.80), "ub_terracotta_dark", xform=pm)
        lb.add_box((0.0, 0.0, 0.90), (pier_w + 0.40, pier_d + 0.40, 0.20), "filkom_cream", xform=pm)
        lb.add_box((0.0, 0.0, soffit_h * 0.5 + 0.42), (pier_w, pier_d, soffit_h - 0.84), "ub_terracotta", xform=pm)
        lb.add_box((0.0, 0.0, soffit_h + 0.16), (pier_w + 0.45, pier_d + 0.45, 0.30), "bundaran_slate", xform=pm)
        lb.add_box((0.0, 0.0, soffit_h + 1.98), (pier_w * 0.88, pier_d * 0.82, 1.30), "ub_terracotta", xform=pm)
        lb.add_box((0.0, 0.0, soffit_h + 2.74), (pier_w * 1.05, pier_d * 0.98, 0.26), "bundaran_slate", xform=pm)
        add_barrier_arm(lb, xf, (side * (clear_span * 0.5 - 0.2), 1.15 * side), side, angle_open_deg=82.0)

    canopy_w = clear_span + pier_w * 2.0 + 3.2
    lb.add_box((0.0, 0.0, soffit_h + 0.28), (canopy_w, 4.6, 0.30), "filkom_cream", xform=xf)
    lb.add_box((0.0, 0.0, soffit_h + 0.85), (canopy_w + 0.4, 5.0, 0.92), "ub_navy", xform=xf)
    lb.add_box((0.0, 0.0, soffit_h + 1.44), (canopy_w + 0.1, 4.5, 0.26), "bundaran_slate", xform=xf)
    for sy, nang in ((-1.0, -math.pi * 0.5), (1.0, math.pi * 0.5)):
        lb.add_box((0.0, sy * 2.54, soffit_h + 0.48), (canopy_w, 0.10, 0.10), "sign_gold_3d", xform=xf)
        lb.add_box((0.0, sy * 2.54, soffit_h + 1.24), (canopy_w, 0.10, 0.10), "sign_gold_3d", xform=xf)
        suffix = "S" if sy < 0 else "N"
        extras.append(place_sign(f"{name}_Sign_{suffix}", label_text, xf, (0.0, sy * 2.70, soffit_h + 0.85), nang, 0.52, palette["sign_gold_3d"], col, depth=0.10))
        # Secondary gate logo sits on viewer's LEFT from BOTH sides
        sign_side = 1.0 if sy < 0 else -1.0
        extras.append(place_logo(f"{name}_Logo_{suffix}", xf, (-(canopy_w * 0.42) * sign_side, sy * 2.70, soffit_h + 0.85), nang, 0.78, 0.78, col))

    add_guardhouse(lb, xf, guardhouse_offset, width=3.2, depth=2.8, height=3.0)
    return [lb.finalize()] + extras


def build_pos_bundaran(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Pos_Bundaran_UB", palette, col)
    pts = way_points_2d(way, nodes)
    cx, cy = polygon_centroid(pts)
    ang = dominant_edge_angle(pts)
    xf = frame_xform((cx, cy), ang, 0.0)
    lb.add_prism(pts, -0.05, 0.35, "ub_terracotta_dark")
    add_guardhouse(lb, xf, (0.0, 0.0), width=5.6, depth=5.2, height=3.5)
    return [lb.finalize()]


# ---------------------------------------------------------------------------
# 2. Gedung Rektorat (rel/21205466) — Faithful to `gedung rektorat.jpg`
# ---------------------------------------------------------------------------

def build_rektorat_tower(rel: dict, ways, nodes, palette, col):
    """Exact real-life tall proportions of Gedung Rektorat UB (gedung rektorat.jpg, total height 54.60 m)."""
    lb = LandmarkBuilder("Hero_Rektorat", palette, col)
    extras = []
    pts = relation_outer_polygons(rel, ways, nodes)[0]
    front_mid, front_ang = best_facing_edge(pts, (1.0, -0.18), min_len=20.0)
    # Local frame: +X faces EAST (Lapangan Rektorat), Y runs N-S along East facade!
    tw_d = 19.5  # local X (East-West)
    tw_w = 20.0  # local Y (North-South)
    # Seat tower East face flush along front edge of OSM footprint (no protruding front podium!)
    tower_cx = front_mid[0] - math.cos(front_ang) * (tw_d * 0.5)
    tower_cy = front_mid[1] - math.sin(front_ang) * (tw_d * 0.5)
    tf = frame_xform((tower_cx, tower_cy), front_ang, 0.0)

    # Low ground granite plinth strictly under footprint
    lb.add_prism(pts, -0.05, 0.65, "ub_warm_grey", "rektorat_white")
    # Flanking/rear service wings STRICTLY recessed behind the East tower face (x_local <= -2.5)
    lb.add_box((-14.5, 0.0, 4.22), (10.5, 34.0, 7.15), "rektorat_white", xform=tf)
    lb.add_box((-14.5, 17.08, 4.2), (10.1, 0.14, 2.2), "rektorat_glass_cobalt", xform=tf)
    lb.add_box((-14.5, -17.08, 4.2), (10.1, 0.14, 2.2), "rektorat_glass_cobalt", xform=tf)
    lb.add_box((-19.82, 0.0, 4.2), (0.14, 32.0, 2.2), "rektorat_glass_cobalt", xform=tf)
    lb.add_hipped_frustum((11.8, 35.6), (7.6, 30.8), 7.75, 9.65, "rektorat_roof_brown", "rektorat_spandrel", xform=tf @ Matrix.Translation((-14.5, 0.0, 0.0)))

    # Tall portrait main white tower shaft: 20.0m W_NS x 19.5m D_EW, z = 0.65..28.00 m (W:H = 1:1.37!)
    z0 = 0.65
    z_eave = 28.00
    lb.add_box((0.0, 0.0, (z0 + z_eave) * 0.5), (tw_d, tw_w, z_eave - z0), "rektorat_white", xform=tf)

    # Symmetrical 5-bay East & West facades with bold full-height vertical pilasters straight to ground
    for side_x, rot in ((tw_d * 0.5, 0.0), (tw_d * 0.5, math.pi)):
        ef = tf @ Matrix.Rotation(rot, 4, "Z") @ Matrix.Translation((side_x, 0.0, 0.0))
        # Corner piers & bay pilasters dropping uninterrupted z=0.65..28.00
        for py, pw, pd in (
            (-9.45, 1.25, 0.96),
            (-6.15, 0.80, 0.68),
            (-2.15, 0.56, 0.48),
            (2.15, 0.56, 0.48),
            (6.15, 0.80, 0.68),
            (9.45, 1.25, 0.96),
        ):
            lb.add_box((pd * 0.5 - 0.08, py, (z0 + z_eave) * 0.5), (pd, pw, z_eave - z0), "rektorat_white", xform=ef)

        # Central 3-bay recessed cobalt-blue curtain wall (z=5.20..22.80 m): 6 clear office tiers, 2 slim mullions/bay (9 strips!)
        bay_spans = [(-5.75, -2.43), (-1.87, 1.87), (2.43, 5.75)]
        tier_h = (22.80 - 5.20) / 6.0
        for ya, yb in bay_spans:
            by = (ya + yb) * 0.5
            bw = yb - ya
            lb.add_box((0.08, by, 14.00), (0.14, bw, 17.60), "rektorat_glass_cobalt", xform=ef)
            # Warm bronze/cream horizontal spandrels separating 6 office tiers
            for t_i in range(1, 6):
                fz = 5.20 + t_i * tier_h
                lb.add_box((0.20, by, fz), (0.18, bw + 0.08, 0.46), "rektorat_spandrel", xform=ef)
            # 2 slim vertical mullions per bay -> 3 glass strips per bay = 9 across center!
            for m_frac in (0.333, 0.667):
                my = ya + bw * m_frac
                lb.add_box((0.22, my, 14.00), (0.16, 0.14, 17.70), "rektorat_white", xform=ef)

            # Top 3-bay cobalt transom story (z=24.40..26.60 m)
            lb.add_box((0.12, by, 25.50), (0.16, bw, 2.20), "rektorat_glass_cobalt", xform=ef)
            for m_frac in (0.333, 0.667):
                my = ya + bw * m_frac
                lb.add_box((0.22, my, 25.50), (0.16, 0.14, 2.24), "rektorat_white", xform=ef)

        # Crisp white signage fascia (z=22.80..24.40 m)
        lb.add_box((0.26, 0.0, 23.60), (0.36, 13.0, 1.60), "rektorat_white", xform=ef)

        # Outer left/right bays: narrow recessed vertical slit windows w/ deep reveals
        for oy in (-7.85, 7.85):
            lb.add_box((0.06, oy, 15.80), (0.14, 1.32, 20.60), "rektorat_glass_cobalt", xform=ef)
            lb.add_box((0.32, oy - 0.78, 15.80), (0.48, 0.24, 21.00), "rektorat_white", xform=ef)
            lb.add_box((0.32, oy + 0.78, 15.80), (0.48, 0.24, 21.00), "rektorat_white", xform=ef)
            for t_i in range(1, 7):
                fz = 5.20 + t_i * tier_h
                lb.add_box((0.20, oy, fz), (0.20, 1.48, 0.36), "rektorat_white", xform=ef)

        # Articulated white cornice brackets (z=26.60..28.00 m)
        lb.add_box((0.36, 0.0, 27.30), (0.88, tw_w + 0.85, 1.40), "rektorat_white", xform=ef)
        for by_br in (-8.5, -6.4, -4.2, -2.1, 0.0, 2.1, 4.2, 6.4, 8.5):
            lb.add_box((0.68, by_br, 27.10), (0.48, 0.32, 0.92), "rektorat_white", xform=ef)

    # Articulated North & South tower faces (full-height white pilasters + recessed cobalt windows)
    for side_y in (-tw_w * 0.5, tw_w * 0.5):
        sf = tf @ Matrix.Translation((0.0, side_y, 0.0)) @ Matrix.Rotation(math.pi * 0.5 if side_y > 0 else -math.pi * 0.5, 4, "Z")
        for py in (-9.2, -5.8, -2.0, 2.0, 5.8, 9.2):
            lb.add_box((0.28, py, (z0 + z_eave) * 0.5), (0.62, 0.72, z_eave - z0), "rektorat_white", xform=sf)
        for py in (-7.5, -3.9, 0.0, 3.9, 7.5):
            lb.add_box((0.08, py, 16.0), (0.14, 2.1, 18.4), "rektorat_glass_cobalt", xform=sf)
            for fz in (8.2, 11.2, 14.2, 17.2, 20.2, 23.2):
                lb.add_box((0.22, py, fz), (0.18, 2.25, 0.42), "rektorat_white", xform=sf)
        lb.add_box((0.36, 0.0, 27.30), (0.88, tw_d + 0.85, 1.40), "rektorat_white", xform=sf)

    # Bronze-gold 3D `UNIVERSITAS BRAWIJAYA` centered on z=23.60m facing +East
    extras.append(place_sign("Hero_Sign_Rektorat", "UNIVERSITAS BRAWIJAYA", tf, (tw_d * 0.5 + 0.58, 0.0, 23.60), 0.0, 1.05, palette["sign_gold_3d"], col, depth=0.14))

    # Projecting East entrance portico (6.8m D_EW x 12.6m W_NS, z=0.00..8.20m)
    pf = tf @ Matrix.Translation((tw_d * 0.5, 0.0, 0.0))
    for st in range(4):
        sh = 0.21
        lb.add_box((6.5 - st * 0.45, 0.0, st * sh + sh * 0.5), (4.4 - st * 0.82, 13.4 - st * 0.5, sh), "rektorat_white", xform=pf)
    lb.add_box((0.35, 0.0, 2.95), (0.6, 9.4, 4.4), "glass_realistic_dark", xform=pf)
    for sy in (-5.2, -1.8, 1.8, 5.2):
        lb.add_cylinder((6.0, sy, 0.0), 0.40, 0.36, 5.05, 12, "bundaran_granite_black", xform=pf)
        lb.add_box((6.0, sy, 0.25), (0.98, 0.98, 0.50), "bundaran_granite_black", xform=pf)
    lb.add_box((3.4, 0.0, 5.22), (6.8, 12.6, 0.52), "rektorat_white", xform=pf)
    lb.add_hipped_frustum((7.6, 13.8), (1.4, 7.6), 5.20, 8.20, "rektorat_roof_brown", "rektorat_spandrel", xform=pf, add_ridge_trim="bundaran_bronze_dark")
    # Subtle Javanese ridge finials atop portico roof
    for sy in (-3.6, 3.6):
        lb.add_cylinder((3.4, sy, 8.15), 0.14, 0.03, 0.65, 8, "bundaran_bronze_dark", xform=pf)
    # Flanking terracotta/stone planter urns w/ shrubs at entrance steps
    for sy in (-6.8, 6.8):
        add_terracotta_urn(lb, pf, (6.2, sy, 0.0), scale=1.18)
        add_planter_bed(lb, pf, (2.8, sy * 1.18), 4.6, 1.35, z_base=0.0, curb_mat="ub_terracotta", include_flowers=True)

    # TALL 3-tier Javanese Joglo roof + maroon truss + silver spire (z=27.60..54.60 m!)
    # Tier 1: 26.6x27.6 -> 17.6x18.6 (z=27.60..31.40, 3.8m slope)
    lb.add_hipped_frustum((26.6, 27.6), (17.6, 18.6), 27.60, 31.40, "rektorat_roof_brown", "rektorat_white", xform=tf)
    # White louvered attic: 16.8x17.8 (z=31.40..33.60, 2.2m)
    lb.add_box((0.0, 0.0, 32.50), (16.8, 17.8, 2.20), "rektorat_white", xform=tf)
    for k in (-6.0, -3.0, 0.0, 3.0, 6.0):
        lb.add_box((8.48, k, 32.50), (0.14, 1.85, 1.15), "rektorat_spandrel", xform=tf)
        lb.add_box((-8.48, k, 32.50), (0.14, 1.85, 1.15), "rektorat_spandrel", xform=tf)
        lb.add_box((k * 0.9, 8.98, 32.50), (1.85, 0.14, 1.15), "rektorat_spandrel", xform=tf)
        lb.add_box((k * 0.9, -8.98, 32.50), (1.85, 0.14, 1.15), "rektorat_spandrel", xform=tf)

    # Tier 2: 20.8x21.8 -> 12.6x13.6 (z=33.40..36.40, 3.0m)
    lb.add_hipped_frustum((20.8, 21.8), (12.6, 13.6), 33.40, 36.40, "rektorat_roof_brown", "rektorat_white", xform=tf)
    # Cobalt clerestory: 12.0x13.0 (z=36.40..38.40, 2.0m) w/ 10 crisp cobalt-blue horizontal windows per side!
    lb.add_box((0.0, 0.0, 37.40), (12.0, 13.0, 2.00), "rektorat_white", xform=tf)
    for k in range(10):
        wy = -5.40 + k * 1.20
        lb.add_box((6.06, wy, 37.40), (0.14, 0.84, 1.05), "rektorat_glass_cobalt", xform=tf)
        lb.add_box((-6.06, wy, 37.40), (0.14, 0.84, 1.05), "rektorat_glass_cobalt", xform=tf)
        wx = -4.95 + k * 1.10
        lb.add_box((wx, 6.56, 37.40), (0.80, 0.14, 1.05), "rektorat_glass_cobalt", xform=tf)
        lb.add_box((wx, -6.56, 37.40), (0.80, 0.14, 1.05), "rektorat_glass_cobalt", xform=tf)

    # Tier 3 (steep ~50° pyramid): 15.2x16.2 -> 3.6x4.0 (z=38.20..44.40, 6.2m rise!) w/ slim dark ridge trim + corner kemuncak!
    lb.add_hipped_frustum((15.2, 16.2), (3.6, 4.0), 38.20, 44.40, "rektorat_roof_brown", "rektorat_spandrel", xform=tf)
    for sx_k in (-1, 1):
        for sy_k in (-1, 1):
            p0 = Vector((sx_k * 7.6, sy_k * 8.1, 38.22))
            p1 = Vector((sx_k * 1.8, sy_k * 2.0, 44.42))
            lb.add_oriented_strut(p0, p1, 0.10, "bundaran_granite_black", xform=tf, segments=4)
            # Small subtle corner kemuncak tips
            lb.add_cylinder((sx_k * 7.6, sy_k * 8.1, 38.20), 0.14, 0.04, 0.55, 6, "bundaran_bronze_dark", xform=tf)
    for c0, c1 in (
        ((-1.8, -2.0, 44.42), (1.8, -2.0, 44.42)),
        ((1.8, -2.0, 44.42), (1.8, 2.0, 44.42)),
        ((1.8, 2.0, 44.42), (-1.8, 2.0, 44.42)),
        ((-1.8, 2.0, 44.42), (-1.8, -2.0, 44.42)),
    ):
        lb.add_oriented_strut(Vector(c0), Vector(c1), 0.10, "bundaran_granite_black", xform=tf, segments=4)

    # Open 4-legged maroon lattice (3.6x4.0 -> apex, z=44.30..48.60, 4.3m tall) w/ 2 slim tie-collar rings!
    apex = Vector((0.0, 0.0, 48.60))
    for sx in (-1.8, 1.8):
        for sy in (-2.0, 2.0):
            lb.add_oriented_strut(Vector((sx, sy, 44.30)), apex, 0.24, "rektorat_spire_maroon", xform=tf, segments=6)
    for z_ring, rx, ry in ((45.75, 1.19, 1.32), (47.20, 0.59, 0.65)):
        c = [Vector((-rx, -ry, z_ring)), Vector((rx, -ry, z_ring)), Vector((rx, ry, z_ring)), Vector((-rx, ry, z_ring))]
        for i in range(4):
            lb.add_oriented_strut(c[i], c[(i + 1) % 4], 0.11, "rektorat_spire_maroon", xform=tf, segments=4)

    # Slender tapered silver needle spire (z=48.60..54.60, 6.0m, r=0.14->0.03) + gold orb collar!
    lb.add_cylinder((0.0, 0.0, 48.55), 0.14, 0.03, 6.05, 10, "chrome_metal", xform=tf)
    lb.add_uv_dome((0.0, 0.0, 50.25), 0.22, 0.22, 10, 6, "sign_gold_3d", xform=tf)
    lb.add_uv_dome((0.0, 0.0, 50.25), 0.22, -0.22, 10, 6, "sign_gold_3d", xform=tf)

    portico_axis = (front_mid, front_ang)
    return [lb.finalize()] + extras, portico_axis


def build_rektorat_lama(rel: dict, ways, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Rektorat_Lama", palette, col)
    pts = relation_outer_polygons(rel, ways, nodes)[0]
    lb.add_prism(scale_polygon_about_centroid(pts, 1.05), -0.05, 0.65, "ub_warm_grey", "ub_paving")
    lb.add_prism(pts, 0.65, 16.0, "rektorat_white", "rektorat_roof_brown")
    add_modern_facade_layers(
        lb, pts, z_ground=0.65, floors=4, floor_h=3.75,
        glass_mat="rektorat_glass_cobalt", cornice_mat="rektorat_white",
        pilaster_mat="rektorat_white", accent_mat="rektorat_roof_brown",
        accent_trim_mat="rektorat_spandrel", pilaster_spacing=4.8,
        pilaster_width=0.52, pilaster_depth=0.26, parapet_h=0.95,
    )
    ang = dominant_edge_angle(pts)
    (rcx, rcy), sx, sy = oriented_bbox(pts, ang)
    rf = frame_xform((rcx, rcy), ang, 16.45)
    lb.add_hipped_frustum((sx * 1.04, sy * 1.04), (max(4.0, sx - sy * 0.65), 1.8), 0.0, 4.4, "rektorat_roof_brown", "rektorat_spandrel", xform=rf, add_ridge_trim="rektorat_white")
    return [lb.finalize()]


def build_rektorat_junction(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Rektorat_Junction", palette, col)
    pts = way_points_2d(way, nodes)
    lb.add_prism(pts, -0.05, 0.65, "ub_warm_grey", "ub_concrete")
    lb.add_prism(pts, 0.65, 22.8, "rektorat_glass_cobalt", "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=0.65, floors=6, floor_h=3.65,
        glass_mat="rektorat_glass_cobalt", cornice_mat="rektorat_white",
        pilaster_mat="rektorat_white", accent_mat="rektorat_roof_brown",
        accent_trim_mat="sign_gold_3d", pilaster_spacing=3.4,
        pilaster_width=0.38, pilaster_depth=0.32, parapet_h=0.95,
    )
    return [lb.finalize()]


def build_flagpole_ri(portico_axis, palette, col):
    """Ceremonial RI flagpole 18m east of Rektorat tower face on portico centerline, flanked by 2 UB navy/gold flagpoles."""
    lb = LandmarkBuilder("Hero_Flagpole_RI", palette, col)
    (px, py), fang = portico_axis
    axis_f = frame_xform((px, py), fang, 0.0)

    def add_waving_flag(base_xy, z_top, flag_len, flag_h, mat_top, mat_bot):
        bx, by = base_xy
        segs_x = 10
        half_t = 0.025
        z_mid, z_bot = z_top - flag_h * 0.5, z_top - flag_h
        mi_t, mi_b = lb._mi(mat_top), lb._mi(mat_bot)
        for za, zb, mi in ((z_mid, z_top, mi_t), (z_bot, z_mid, mi_b)):
            f_top, f_bot, b_top, b_bot = [], [], [], []
            for i in range(segs_x + 1):
                t = i / float(segs_x)
                wx = bx + 0.08 + t * flag_len
                wy = by + math.sin(t * math.pi * 2.1) * (0.22 * t)
                droop = -0.16 * (t ** 1.4)
                f_top.append(lb.bm.verts.new(axis_f @ Vector((wx, wy + half_t, zb + droop))))
                f_bot.append(lb.bm.verts.new(axis_f @ Vector((wx, wy + half_t, za + droop))))
                b_top.append(lb.bm.verts.new(axis_f @ Vector((wx, wy - half_t, zb + droop))))
                b_bot.append(lb.bm.verts.new(axis_f @ Vector((wx, wy - half_t, za + droop))))
            for i in range(segs_x):
                f1 = lb.bm.faces.new((f_bot[i], f_bot[i + 1], f_top[i + 1], f_top[i]))
                f2 = lb.bm.faces.new((b_bot[i + 1], b_bot[i], b_top[i], b_top[i + 1]))
                f1.material_index = mi
                f2.material_index = mi
                f1.smooth = True
                f2.smooth = True
                lb.bm.faces.new((f_top[i], f_top[i + 1], b_top[i + 1], b_top[i])).material_index = mi
                lb.bm.faces.new((b_bot[i], b_bot[i + 1], f_bot[i + 1], f_bot[i])).material_index = mi
            lb.bm.faces.new((b_bot[0], f_bot[0], f_top[0], b_top[0])).material_index = mi
            lb.bm.faces.new((f_bot[-1], b_bot[-1], b_top[-1], f_top[-1])).material_index = mi

    # Main central RI flagpole (18m east of tower face!)
    fx = 18.0
    lb.add_cylinder((fx, 0.0, -0.02), 2.5, 2.4, 0.28, 20, "bundaran_granite_black", xform=axis_f, smooth=False)
    lb.add_cylinder((fx, 0.0, 0.26), 1.8, 1.7, 0.40, 20, "rektorat_white", xform=axis_f, smooth=False)
    lb.add_cylinder((fx, 0.0, 0.66), 0.85, 0.72, 0.50, 16, "ub_navy", xform=axis_f, smooth=False)
    lb.add_cylinder((fx, 0.0, 1.16), 0.80, 0.80, 0.10, 16, "sign_gold_3d", xform=axis_f, smooth=False)
    lb.add_cylinder((fx, 0.0, 1.26), 0.15, 0.06, 16.0, 12, "chrome_metal", xform=axis_f, smooth=True)
    lb.add_cylinder((fx, 0.0, 17.26), 0.16, 0.16, 0.22, 12, "sign_gold_3d", xform=axis_f, smooth=True)
    add_waving_flag((fx, 0.0), 17.00, 3.2, 2.1, "flag_red", "flag_white")

    # 2 shorter flanking UB university flagpoles (±5m N/S) in navy/gold!
    for sy in (-5.0, 5.0):
        lb.add_cylinder((fx, sy, -0.02), 1.25, 1.18, 0.26, 16, "bundaran_granite_black", xform=axis_f, smooth=False)
        lb.add_cylinder((fx, sy, 0.24), 0.68, 0.60, 0.42, 12, "ub_navy", xform=axis_f, smooth=False)
        lb.add_cylinder((fx, sy, 0.66), 0.11, 0.05, 11.4, 10, "chrome_metal", xform=axis_f, smooth=True)
        lb.add_cylinder((fx, sy, 12.06), 0.12, 0.12, 0.18, 10, "sign_gold_3d", xform=axis_f, smooth=True)
        add_waving_flag((fx, sy), 11.82, 2.3, 1.45, "banner_ub_navy", "banner_ub_gold")
    return [lb.finalize()]


# ---------------------------------------------------------------------------
# 3. Bundaran Tugu UB Monument (`bundaran ub.jpeg`)
# ---------------------------------------------------------------------------

def build_tugu_bundaran_ub(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Tugu_Bundaran_UB", palette, col)
    extras = []
    pts = way_points_2d(way, nodes)
    cx, cy = polygon_centroid(pts)
    z0 = 0.25  # top of terrain-roads planter island (r=14.3m)

    # Outer charcoal-black granite retaining wall (r=12.6m) w/ off-white coping cap
    lb.add_ring_wall((cx, cy), r_inner=12.05, r_outer=12.62, z_bot=z0 - 0.02, z_top=z0 + 0.90, segments=48, mat="bundaran_granite_black")
    lb.add_ring_wall((cx, cy), r_inner=11.98, r_outer=12.72, z_bot=z0 + 0.90, z_top=z0 + 1.02, segments=48, mat="rektorat_white", smooth=False)

    # Inner raised circular granite plaza (r=12.05m) + lush multi-color layered shrub planter ring
    lb.add_cylinder((cx, cy, z0), 12.05, 12.05, 0.24, 48, "ub_paving", smooth=False)
    lb.add_ring_wall((cx, cy), r_inner=8.95, r_outer=11.90, z_bot=z0 + 0.24, z_top=z0 + 0.44, segments=40, mat="ub_soil")
    for k in range(36):
        th = (k / 36.0) * math.tau
        rad = 10.55 + (0.48 if k % 2 == 0 else -0.45)
        mx = cx + rad * math.cos(th)
        my = cy + rad * math.sin(th)
        r_m = 0.62 if k % 3 == 0 else 0.48
        mat_s = ("shrub_green_rich", "shrub_yellow_gold", "shrub_green_rich")[k % 3]
        lb.add_uv_dome((mx, my, z0 + 0.42), r_m, r_m * 0.80, 8, 5, mat_s)
        if k % 2 == 0:
            fl_mat = "flower_crimson" if (k // 2) % 2 == 0 else "flower_magenta"
            lb.add_uv_dome((mx + math.cos(th) * 0.22, my + math.sin(th) * 0.22, z0 + 0.42 + r_m * 0.56), 0.24, 0.20, 6, 4, fl_mat)

    # Stepped granite access stairs (angled at NW/NE/SE)
    for deg in (42.0, 132.0, -42.0):
        sm = frame_xform((cx, cy), math.radians(deg), z0)
        for st in range(4):
            h_step = max(0.18, (3 - st) * 0.22 + 0.14)
            lb.add_box((12.45 + st * 0.28, 0.0, h_step * 0.5), (0.36, 3.2, h_step), "rektorat_white", xform=sm)
            lb.add_box((12.45 + st * 0.28, -1.72, (h_step + 0.18) * 0.5), (0.42, 0.26, h_step + 0.18), "bundaran_granite_black", xform=sm)
            lb.add_box((12.45 + st * 0.28, +1.72, (h_step + 0.18) * 0.5), (0.42, 0.26, h_step + 0.18), "bundaran_granite_black", xform=sm)

    # 12 Majapahit terracotta-brick mini-pillars / garden lamp piers around perimeter matching `bundaran ub.jpeg`!
    for k in range(12):
        th = (k / 12.0) * math.tau + 0.13
        lx = cx + 11.45 * math.cos(th)
        ly = cy + 11.45 * math.sin(th)
        pm = frame_xform((lx, ly), th, z0 + 0.24)
        lb.add_box((0.0, 0.0, 0.16), (0.58, 0.58, 0.32), "ub_terracotta_dark", xform=pm)
        lb.add_box((0.0, 0.0, 0.72), (0.42, 0.42, 0.80), "ub_terracotta", xform=pm)
        lb.add_box((0.0, 0.0, 1.18), (0.54, 0.54, 0.14), "bundaran_slate", xform=pm)
        lb.add_cylinder((0.0, 0.0, 1.25), 0.12, 0.10, 0.42, 8, "bundaran_cupola_bronze", xform=pm, smooth=True)
        lb.add_cylinder((0.0, 0.0, 1.67), 0.16, 0.12, 0.32, 8, "lamp_warm_glow", xform=pm, smooth=True)
        lb.add_cylinder((0.0, 0.0, 1.99), 0.22, 0.02, 0.26, 4, "ub_terracotta_dark", xform=pm, smooth=False)

    # Raised central circular fountain basin (r=6.8m) w/ granite rim & arcing water jets!
    lb.add_ring_wall((cx, cy), r_inner=6.18, r_outer=6.85, z_bot=z0 + 0.22, z_top=z0 + 1.04, segments=40, mat="bundaran_granite_black")
    lb.add_ring_wall((cx, cy), r_inner=6.10, r_outer=6.92, z_bot=z0 + 1.04, z_top=z0 + 1.14, segments=40, mat="rektorat_white", smooth=False)
    lb.add_cylinder((cx, cy, z0 + 0.78), 6.20, 6.20, 0.14, 40, "ub_water", smooth=False)
    # 16 graceful arcing white water jets shooting inward/upward toward the obelisk plinth
    for k in range(16):
        th = (k / 16.0) * math.tau
        prev = None
        for s in range(7):
            u = s / 6.0
            rr = 4.95 - u * 2.55
            zz = z0 + 0.92 + math.sin(u * math.pi) * 2.35 + u * 0.45
            cur = Vector((cx + rr * math.cos(th), cy + rr * math.sin(th), zz))
            if prev is not None:
                lb.add_oriented_strut(prev, cur, 0.065, "water_jet_white", segments=6)
            prev = cur

    # Tall slender fluted bronze Clock Tower Obelisk (~16.4m tall above island!)
    # Stepped plinth (z=0.45..2.50 relative to z0)
    lb.add_cylinder((cx, cy, z0 + 0.24), 2.55, 2.30, 0.95, 8, "bundaran_granite_black", smooth=False)
    lb.add_box((cx, cy, z0 + 1.55), (2.55, 2.55, 0.85), "bundaran_sandstone")
    lb.add_box((cx, cy, z0 + 2.15), (2.08, 2.08, 0.36), "bundaran_bronze_dark")

    # Vertically fluted dark bronze square shaft (z0+2.33 .. z0+9.40)
    lb.add_box((cx, cy, z0 + 5.88), (1.52, 1.52, 7.10), "bundaran_bronze_dark")
    for face_ang in (0.0, math.pi * 0.5, math.pi, math.pi * 1.5):
        fm = frame_xform((cx, cy), face_ang, z0 + 5.88)
        for fy in (-0.54, -0.27, 0.0, 0.27, 0.54):
            lb.add_box((0.80, fy, 0.0), (0.10, 0.11, 6.95), "bundaran_granite_black", xform=fm)
    # Sandstone collar molding
    lb.add_box((cx, cy, z0 + 9.48), (1.84, 1.84, 0.24), "bundaran_sandstone")

    # Sandstone clock block (z0+9.60 .. z0+11.40) with 4 circular white analog clock faces + ticks + hands!
    lb.add_box((cx, cy, z0 + 10.50), (1.72, 1.72, 1.80), "bundaran_sandstone")
    for face_ang in (0.0, math.pi * 0.5, math.pi, math.pi * 1.5):
        fm = frame_xform((cx, cy), face_ang, z0 + 10.50)
        cm = fm @ Matrix.Translation((0.89, 0.0, 0.0)) @ Matrix.Rotation(math.pi * 0.5, 4, "Y")
        lb.add_cylinder((0.0, 0.0, -0.02), 0.68, 0.68, 0.08, 24, "bundaran_bronze_dark", xform=cm, smooth=True)
        lb.add_cylinder((0.0, 0.0, 0.03), 0.58, 0.58, 0.06, 24, "bundaran_clock_face", xform=cm, smooth=True)
        # 12 hour ticks
        for h in range(12):
            ha = (h / 12.0) * math.tau
            tm = fm @ Matrix.Translation((0.96, math.sin(ha) * 0.46, math.cos(ha) * 0.46)) @ Matrix.Rotation(-ha, 4, "X")
            lb.add_box((0.0, 0.0, 0.0), (0.03, 0.035, 0.11 if h % 3 == 0 else 0.07), "bundaran_granite_black", xform=tm)
        # Hour & minute hands (10:10 aesthetic pose)
        lb.add_oriented_strut(Vector((0.97, 0.0, 0.0)), Vector((0.97, -0.26, 0.16)), 0.045, "bundaran_granite_black", xform=fm, segments=4)
        lb.add_oriented_strut(Vector((0.97, 0.0, 0.0)), Vector((0.97, 0.34, 0.24)), 0.035, "bundaran_granite_black", xform=fm, segments=4)

    # Slate upper block (z0+11.40 .. z0+12.50)
    lb.add_box((cx, cy, z0 + 11.48), (1.82, 1.82, 0.18), "bundaran_bronze_dark")
    lb.add_box((cx, cy, z0 + 12.02), (1.52, 1.52, 0.96), "bundaran_slate")
    lb.add_box((cx, cy, z0 + 12.56), (1.66, 1.66, 0.18), "bundaran_cupola_bronze")

    # Ornate open-lattice bronze cupola dome (z0+12.65 .. z0+14.15)
    cup_r, cup_h = 0.72, 1.55
    for k in range(8):
        th = (k / 8.0) * math.tau
        prev = None
        for s in range(6):
            t = s / 5.0
            phi = t * math.pi * 0.5
            rr = math.cos(phi) * cup_r
            zz = z0 + 12.65 + math.sin(phi) * cup_h
            cur = Vector((cx + rr * math.cos(th), cy + rr * math.sin(th), zz))
            if prev is not None:
                lb.add_oriented_strut(prev, cur, 0.065, "bundaran_cupola_bronze", segments=6)
            prev = cur
    for z_ring, r_ring in ((13.15, 0.67), (13.68, 0.50)):
        lb.add_ring_wall((cx, cy), r_ring - 0.04, r_ring + 0.04, z0 + z_ring - 0.03, z0 + z_ring + 0.03, 16, "bundaran_cupola_bronze")
    # Thin silver lightning spire (z0+14.20 .. z0+16.55)
    lb.add_cylinder((cx, cy, z0 + 14.15), 0.16, 0.16, 0.22, 10, "bundaran_cupola_bronze")
    lb.add_cylinder((cx, cy, z0 + 14.37), 0.055, 0.015, 2.20, 8, "chrome_metal")

    # Iconic giant curved 3D rim signage on BOTH South (-90°) AND West (180°) arcs!
    # Raised MBKM +0.28m (clears white coping z0+1.02 cleanly!) + opaque dark curved backing band behind UB letters!
    for suffix, ang_deg in (("S", -90.0), ("W", 180.0)):
        ang_rad = math.radians(ang_deg)
        # Opaque dark charcoal curved backing band directly behind UNIVERSITAS BRAWIJAYA so it never reads backwards from behind
        add_curved_band(
            lb, (cx, cy), radius=12.74, z_bot=z0 + 1.48, z_top=z0 + 2.38,
            thickness=0.10, center_angle_rad=ang_rad, arc_span_rad=math.radians(86.0),
            mat="bundaran_granite_black", segments=28,
        )
        # Support struts tying backing band cleanly onto granite coping
        for ds in range(-4, 5):
            sa = ang_rad + math.radians(ds * 9.5)
            lb.add_box(
                (cx + math.cos(sa) * 12.66, cy + math.sin(sa) * 12.66, z0 + 1.24),
                (0.08, 0.08, 0.52),
                "bundaran_granite_black",
            )
        top_obj, _ = make_curved_3d_text(
            f"Hero_Sign_Bundaran_UB_{suffix}", "UNIVERSITAS BRAWIJAYA",
            radius=12.90, center_xy=(cx, cy), z=z0 + 1.92,
            center_angle_rad=ang_rad, arc_span_rad=math.radians(84.0),
            size=0.82, depth=0.14, material=palette["bundaran_blue_text"],
            collection=col, resolution_u=1,
        )
        bot_obj, bot_bg = make_curved_3d_text(
            f"Hero_Sign_Bundaran_MBKM_{suffix}", "MERDEKA BELAJAR KAMPUS MERDEKA",
            radius=12.90, center_xy=(cx, cy), z=z0 + 1.22,
            center_angle_rad=ang_rad, arc_span_rad=math.radians(86.0),
            size=0.36, depth=0.10, material=palette["bundaran_red_text"],
            backing_material=palette["sign_white_3d"],
            collection=col, resolution_u=1,
        )
        for o in (top_obj, bot_obj, bot_bg):
            if o is not None:
                extras.append(o)

    return [lb.finalize()] + extras


# ---------------------------------------------------------------------------
# 4. Gedung FILKOM Complex — F (`gedung filkom.webp`) + G/A/Ext/H/GKM/GRB
# ---------------------------------------------------------------------------

def build_filkom_tower_f(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_FILKOM_F", palette, col)
    extras = []
    pts = way_points_2d(way, nodes)
    cx, cy = polygon_centroid(pts)
    ang = dominant_edge_angle(pts)
    (rcx, rcy), sx, sy = oriented_bbox(pts, ang)
    if sy > sx:
        ang += math.pi * 0.5
        (rcx, rcy), sx, sy = oriented_bbox(pts, ang)
    tf = frame_xform((rcx, rcy), ang, 0.0)

    # 2-story dark charcoal stone podium + ochre cornice matching real FILKOM F!
    lb.add_prism(scale_polygon_about_centroid(pts, 1.07), -0.05, 8.2, "filkom_charcoal", "ub_concrete")
    lb.add_offset_cornice_band(scale_polygon_about_centroid(pts, 1.07), 7.85, 8.48, 0.42, "filkom_ochre")
    lb.add_offset_wall_ribbons(scale_polygon_about_centroid(pts, 1.07), 1.4, 5.8, 0.08, "filkom_glass_dark")

    # Slender 12-story cream + ochre tower shaft (z=8.4..47.2m)
    tw_x = min(sx * 0.86, 30.0)
    tw_y = min(sy * 0.82, 22.0)
    z0, z_top = 8.4, 47.0
    floors = 12
    fh = (z_top - z0) / float(floors)
    lb.add_box((0.0, 0.0, (z0 + z_top) * 0.5), (tw_x, tw_y, z_top - z0), "filkom_cream", xform=tf)

    # Deep ochre vertical brise-soleil fins & recessed bronze-black window bays on all 4 sides
    for side_ang, span, depth_half in (
        (0.0, tw_y, tw_x * 0.5),
        (math.pi, tw_y, tw_x * 0.5),
        (math.pi * 0.5, tw_x, tw_y * 0.5),
        (-math.pi * 0.5, tw_x, tw_y * 0.5),
    ):
        ef = tf @ Matrix.Rotation(side_ang, 4, "Z") @ Matrix.Translation((depth_half, 0.0, 0.0))
        num_bays = max(4, int(round(span / 3.8)))
        bay_w = (span - 3.6) / float(num_bays)
        for fl in range(floors):
            fz = z0 + fl * fh + fh * 0.5
            # Dark bronze-black recessed glass band
            lb.add_box((0.10, 0.0, fz), (0.14, span - 2.6, fh * 0.56), "filkom_glass_dark", xform=ef)
            # Horizontal cream/ochre floor ledge
            lb.add_box((0.36, 0.0, z0 + fl * fh + 0.14), (0.72, span + 0.25, 0.34), "filkom_cream", xform=ef)
        # Deep full-height projecting ochre brise-soleil fins
        for b in range(num_bays + 1):
            fy = -(span - 3.6) * 0.5 + b * bay_w
            lb.add_box((0.68, fy, (z0 + z_top) * 0.5), (1.36, 0.42, z_top - z0 + 0.2), "filkom_ochre", xform=ef)

    # Protruding chamfered/box corner window bays wrapping all 4 corners!
    for sx_s in (-1, 1):
        for sy_s in (-1, 1):
            cm = tf @ Matrix.Translation((sx_s * (tw_x * 0.5 - 0.1), sy_s * (tw_y * 0.5 - 0.1), 0.0))
            lb.add_box((0.0, 0.0, (z0 + z_top) * 0.5), (3.1, 3.1, z_top - z0), "filkom_glass_dark", xform=cm)
            for fl in range(floors + 1):
                fz = z0 + fl * fh
                lb.add_box((0.0, 0.0, fz), (3.42, 3.42, 0.85 if fl in (0, floors) else 0.72), "filkom_ochre" if fl % 2 == 0 else "filkom_cream", xform=cm)

    # Flat overhanging ochre roof canopy slab + mechanical core + HVAC chillers
    lb.add_box((0.0, 0.0, z_top + 0.55), (tw_x + 2.8, tw_y + 2.8, 0.92), "filkom_ochre", xform=tf)
    lb.add_box((0.0, 0.0, z_top + 2.25), (tw_x * 0.46, tw_y * 0.48, 2.8), "filkom_charcoal", xform=tf)
    add_hvac_cluster(lb, tf, (tw_x * 0.28, -tw_y * 0.28), z_top + 1.00, count=2)
    add_hvac_cluster(lb, tf, (-tw_x * 0.28, tw_y * 0.28), z_top + 1.00, count=2)
    # Glass-and-steel entrance porte-cochere canopy + foundation planters on podium front (North/West campus approach)
    ent_f = tf @ Matrix.Rotation(-math.pi * 0.5, 4, "Z") @ Matrix.Translation((sy * 1.07 * 0.5, 0.0, 0.0))
    lb.add_box((2.4, 0.0, 4.4), (5.0, 12.2, 0.34), "filkom_charcoal", xform=ent_f)
    lb.add_box((2.4, 0.0, 4.58), (4.6, 11.4, 0.08), "glass_realistic_dark", xform=ent_f)
    for py in (-5.2, 5.2):
        lb.add_cylinder((4.5, py, 0.0), 0.22, 0.20, 4.3, 10, "filkom_charcoal", xform=ent_f)
        add_planter_bed(lb, ent_f, (1.6, py * 1.38), 3.6, 1.15, z_base=0.0, curb_mat="ub_terracotta", include_flowers=True)

    # Iconic Blue Podium Fascia Sign (`filkom_sign_blue`) sitting cleanly right on the outer edge of the charcoal podium parapet
    pod_hx = sx * 1.07 * 0.5 + 0.18
    pod_hy = sy * 1.07 * 0.5 + 0.18
    for s_ang, dist, s_tag in ((math.pi * 0.5, pod_hy, "S"), (-math.pi * 0.5, pod_hy, "N"), (0.0, pod_hx, "W")):
        sf = tf @ Matrix.Rotation(s_ang, 4, "Z")
        lb.add_box((dist, 0.0, 9.65), (0.30, 12.6, 2.35), "filkom_sign_blue", xform=sf)
        lb.add_box((dist + 0.02, 0.0, 10.84), (0.34, 12.8, 0.14), "sign_white_3d", xform=sf)
        extras.append(place_sign(f"Hero_Sign_FILKOM_Pod1_{s_tag}", "FAKULTAS ILMU KOMPUTER", sf, (dist + 0.24, 0.0, 10.02), 0.0, 0.58, palette["sign_white_3d"], col, depth=0.09))
        extras.append(place_sign(f"Hero_Sign_FILKOM_Pod2_{s_tag}", "UNIVERSITAS BRAWIJAYA", sf, (dist + 0.24, 0.0, 9.18), 0.0, 0.44, palette["sign_white_3d"], col, depth=0.08))
    # Rooftop `FILKOM UB` blue 3D sign on both long faces
    for s_ang, s_tag in ((math.pi * 0.5, "S"), (-math.pi * 0.5, "N")):
        sf = tf @ Matrix.Rotation(s_ang, 4, "Z")
        extras.append(place_sign(f"Hero_Sign_FILKOM_Top_{s_tag}", "FILKOM UB", sf, (tw_y * 0.5 + 0.35, 0.0, z_top + 1.95), 0.0, 1.48, palette["filkom_sign_blue"], col, depth=0.16))

    return [lb.finalize()] + extras


def build_filkom_block(name: str, way: dict, nodes, floors: int, floor_h: float, palette, col, plinth_h: float = 0.60):
    lb = LandmarkBuilder(name, palette, col)
    pts = way_points_2d(way, nodes)
    lb.add_prism(scale_polygon_about_centroid(pts, 1.04), -0.05, plinth_h, "filkom_charcoal", "ub_paving")
    lb.add_prism(pts, plinth_h, plinth_h + floors * floor_h, "filkom_cream", "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=plinth_h, floors=floors, floor_h=floor_h,
        glass_mat="filkom_glass_dark", cornice_mat="filkom_cream",
        pilaster_mat="filkom_ochre", accent_mat="filkom_charcoal",
        accent_trim_mat="filkom_ochre", pilaster_spacing=4.2,
        pilaster_width=0.44, pilaster_depth=0.34, parapet_h=1.10,
    )
    cx, cy = polygon_centroid(pts)
    rf = frame_xform((cx, cy), dominant_edge_angle(pts), plinth_h + floors * floor_h)
    add_hvac_cluster(lb, rf, (-2.8, 0.0), 0.0, count=2)
    add_stair_bulkhead(lb, rf, (3.2, 0.0), 0.0, size=(3.8, 3.2, 2.3), mat="filkom_cream")
    return [lb.finalize()]


def build_filkom_grb(rel: dict, ways, nodes, palette, col):
    lb = LandmarkBuilder("Hero_FILKOM_GRB", palette, col)
    outer_pts = relation_outer_polygons(rel, ways, nodes)[0]
    inner_pts = []
    for m in rel.get("members", []):
        if m.get("type") == "way" and m.get("role") == "inner":
            inner_pts = ensure_ccw(way_points_2d(ways[m["ref"]], nodes))
            break
    lb.add_prism(scale_polygon_about_centroid(outer_pts, 1.04), -0.05, 0.60, "filkom_charcoal", "ub_paving")
    if inner_pts:
        lb.add_prism(inner_pts, 0.50, 0.68, "ub_concrete", "ub_grass_light")
        lb.add_prism_with_hole(outer_pts, inner_pts, 0.60, 16.0, "filkom_cream", "ub_concrete")
        add_modern_facade_layers(
            lb, inner_pts, z_ground=0.60, floors=4, floor_h=3.8,
            glass_mat="filkom_glass_dark", cornice_mat="filkom_cream",
            pilaster_mat="filkom_ochre", accent_mat="filkom_charcoal",
            accent_trim_mat="filkom_ochre", pilaster_spacing=4.0,
            pilaster_width=0.34, pilaster_depth=0.22, parapet_h=0.95, reverse_normal=True,
        )
    else:
        lb.add_prism(outer_pts, 0.60, 16.0, "filkom_cream", "ub_concrete")
    add_modern_facade_layers(
        lb, outer_pts, z_ground=0.60, floors=4, floor_h=3.8,
        glass_mat="filkom_glass_dark", cornice_mat="filkom_cream",
        pilaster_mat="filkom_ochre", accent_mat="filkom_charcoal",
        accent_trim_mat="filkom_ochre", pilaster_spacing=4.0,
        pilaster_width=0.40, pilaster_depth=0.30, parapet_h=1.15,
    )
    return [lb.finalize()]


# ---------------------------------------------------------------------------
# 5. Gedung Utama FEB (`way/438095296`) — Faithful to `gedung feb.png`
# ---------------------------------------------------------------------------

def build_feb_utama(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_FEB_Utama", palette, col)
    extras = []
    pts = way_points_2d(way, nodes)
    cx, cy = polygon_centroid(pts)
    # Local frame: +X faces South (toward road & Lapangan Rektorat!), Y runs E-W
    ff = frame_xform((cx, cy), -math.pi * 0.5, 0.0)

    # Low base podium slab respecting full OSM footprint + rear service wing
    lb.add_prism(scale_polygon_about_centroid(pts, 1.03), -0.05, 0.62, "feb_charcoal", "ub_paving")
    lb.add_prism(pts, 0.62, 7.6, "feb_terracotta", "ub_concrete")
    lb.add_offset_wall_ribbons(pts, 1.8, 6.2, 0.08, "glass_realistic_dark")
    lb.add_offset_cornice_band(pts, 7.3, 8.1, 0.35, "feb_charcoal")

    # Symmetrical 10-story V-shaped / butterfly-wing tower (~36.5m tall!)
    z0, z_top = 8.0, 36.6
    floors = 9
    fh = (z_top - z0) / float(floors)
    wing_l = 12.2
    wing_d = 14.0
    for side in (-1.0, 1.0):
        # Angle wings outward at ±18° creating the dramatic V-notch facing South (+X local)!
        wm = ff @ Matrix.Translation((2.4, side * 7.6, 0.0)) @ Matrix.Rotation(math.radians(-side * 18.0), 4, "Z")
        lb.add_box((-wing_d * 0.42, 0.0, (z0 + z_top) * 0.5), (wing_d, wing_l, z_top - z0), "feb_terracotta", xform=wm)
        # Front (South-facing) rectangular window grid framed by crisp white trim!
        for fl in range(floors):
            fz = z0 + fl * fh + fh * 0.5
            for bay_y in (-3.6, 0.0, 3.6):
                lb.add_box((wing_d * 0.08 + 0.14, bay_y, fz), (0.14, 2.55, fh * 0.64), "glass_realistic_dark", xform=wm)
                # Crisp white window frame border
                lb.add_box((wing_d * 0.08 + 0.22, bay_y, fz + fh * 0.34), (0.16, 2.75, 0.18), "feb_trim_white", xform=wm)
                lb.add_box((wing_d * 0.08 + 0.22, bay_y, fz - fh * 0.34), (0.16, 2.75, 0.18), "feb_trim_white", xform=wm)
                lb.add_box((wing_d * 0.08 + 0.22, bay_y - 1.32, fz), (0.16, 0.16, fh * 0.72), "feb_trim_white", xform=wm)
                lb.add_box((wing_d * 0.08 + 0.22, bay_y + 1.32, fz), (0.16, 0.16, fh * 0.72), "feb_trim_white", xform=wm)
            # Horizontal floor band across wing rear/sides too
            lb.add_box((-wing_d * 0.42, 0.0, z0 + fl * fh), (wing_d + 0.35, wing_l + 0.35, 0.22), "feb_trim_white", xform=wm)
        # Rear (North) glass ribbon windows
        for fl in range(floors):
            fz = z0 + fl * fh + fh * 0.5
            lb.add_box((-wing_d * 0.92 - 0.10, 0.0, fz), (0.14, wing_l - 1.8, fh * 0.58), "glass_realistic_dark", xform=wm)

        # Full-height dark charcoal chamfered corner blade buttress rising PAST the roof (+2.2m)!
        bm = wm @ Matrix.Translation((wing_d * 0.14, side * (wing_l * 0.5 + 0.8), 0.0))
        lb.add_box((0.0, 0.0, (0.6 + z_top + 2.2) * 0.5), (3.8, 2.6, z_top + 1.6), "feb_charcoal", xform=bm)
        # Subtle white vertical accent crease on outer blade face
        lb.add_box((1.94, 0.0, (4.0 + z_top + 1.5) * 0.5), (0.10, 0.22, z_top - 2.5), "feb_trim_white", xform=bm)

    # Recessed central vertical glass spine with X-mullions + top diamond glass penthouse lantern!
    lb.add_box((0.4, 0.0, (z0 + z_top) * 0.5), (3.4, 4.4, z_top - z0), "glass_realistic_dark", xform=ff)
    for fl in range(floors):
        zb = z0 + fl * fh
        zt = zb + fh
        lb.add_oriented_strut(Vector((2.18, -1.9, zb)), Vector((2.18, 1.9, zt)), 0.14, "feb_trim_white", xform=ff, segments=4)
        lb.add_oriented_strut(Vector((2.18, 1.9, zb)), Vector((2.18, -1.9, zt)), 0.14, "feb_trim_white", xform=ff, segments=4)
    # Diamond/octagonal glass penthouse lantern at top center!
    lm = ff @ Matrix.Translation((0.6, 0.0, z_top)) @ Matrix.Rotation(math.pi * 0.25, 4, "Z")
    lb.add_box((0.0, 0.0, 2.1), (4.6, 4.6, 4.2), "glass_realistic_dark", xform=lm)
    lb.add_box((0.0, 0.0, 4.3), (5.0, 5.0, 0.42), "feb_charcoal", xform=lm)
    lb.add_box((0.0, 0.0, 0.22), (5.0, 5.0, 0.42), "feb_charcoal", xform=lm)

    # 2-story cantilevered trapezoidal entrance podium on 4 massive charcoal granite columns!
    pf = ff @ Matrix.Translation((9.8, 0.0, 0.0))
    lb.add_box((0.0, 0.0, 9.2), (6.6, 15.8, 3.8), "feb_terracotta", xform=pf)
    lb.add_box((0.0, 0.0, 11.25), (7.1, 16.4, 0.52), "feb_charcoal", xform=pf)
    lb.add_box((0.0, 0.0, 7.15), (7.0, 16.2, 0.48), "feb_charcoal", xform=pf)
    # Side angled fascia flanks
    for sy in (-1.0, 1.0):
        lb.add_box((-2.2, sy * 8.6, 9.2), (5.2, 1.8, 4.4), "feb_charcoal", xform=pf @ Matrix.Rotation(math.radians(sy * 18.0), 4, "Z"))
    # 4 massive dark charcoal granite columns supporting cantilevered podium
    for py in (-6.2, -2.2, 2.2, 6.2):
        lb.add_cylinder((2.4, py, 0.0), 0.56, 0.52, 7.0, 12, "feb_charcoal", xform=pf)
    # Tall dark reflective lobby curtain wall behind columns
    lb.add_box((-2.4, 0.0, 3.8), (1.0, 12.8, 6.8), "glass_realistic_dark", xform=pf)
    # Entrance stairs
    for st in range(3):
        lb.add_box((4.4 - st * 0.4, 0.0, st * 0.22 + 0.11), (1.8 - st * 0.45, 11.2, 0.22), "feb_trim_white", xform=pf)
    # Flanking foundation planter boxes & terracotta urns beside FEB massive columns
    for sy in (-7.9, 7.9):
        add_planter_bed(lb, pf, (1.8, sy), 3.4, 1.25, z_base=0.0, curb_mat="feb_charcoal", include_flowers=True)
        add_terracotta_urn(lb, pf, (4.2, sy * 0.88, 0.0), scale=1.05)
    # Rooftop HVAC cluster & stair bulkhead on rear flat wing
    add_hvac_cluster(lb, ff, (-11.5, -5.5), 7.6, count=3)
    add_stair_bulkhead(lb, ff, (-11.5, 5.5), 7.6, size=(4.4, 3.6, 2.5), mat="feb_terracotta")

    # Crisp 3-line white 3D signage facing South toward Lapangan Rektorat!
    extras.append(place_sign("Hero_Sign_FEB_1", "GEDUNG UTAMA", pf, (3.52, 0.0, 10.05), 0.0, 0.78, palette["sign_white_3d"], col, depth=0.10))
    extras.append(place_sign("Hero_Sign_FEB_2", "FAKULTAS EKONOMI DAN BISNIS", pf, (3.52, 0.0, 9.08), 0.0, 0.44, palette["sign_white_3d"], col, depth=0.08))
    extras.append(place_sign("Hero_Sign_FEB_3", "UNIVERSITAS BRAWIJAYA", pf, (3.52, 0.0, 8.38), 0.0, 0.38, palette["sign_white_3d"], col, depth=0.08))
    return [lb.finalize()] + extras


# ---------------------------------------------------------------------------
# 6. Masjid Raden Patah (MRP), Widyaloka, Perpustakaan, Samkri, GOR Pertamina
# ---------------------------------------------------------------------------

def build_masjid_raden_patah(way: dict, minaret_way: dict | None, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Masjid_Raden_Patah", palette, col)
    extras = []
    pts = way_points_2d(way, nodes)
    p0, p1, p2 = pts[0], pts[1], pts[2]
    v_side = Vector((p2[0] - p1[0], p2[1] - p1[1]))
    v_up = Vector((p0[0] - p1[0], p0[1] - p1[1]))
    ang = math.atan2(v_side.y, v_side.x)
    hall_w, hall_d = v_side.length, v_up.length
    hf = frame_xform((p1[0] + v_side.x * 0.5 + v_up.x * 0.5, p1[1] + v_side.y * 0.5 + v_up.y * 0.5), ang, 0.0)

    # Raised marble-like terrace base
    lb.add_prism(scale_polygon_about_centroid(pts, 1.07), -0.05, 1.05, "ub_warm_grey", "ub_dome_white")
    hall_z0, hall_h = 1.05, 12.2
    lb.add_box((0.0, 0.0, hall_z0 + hall_h * 0.5), (hall_w, hall_d, hall_h), "filkom_cream", xform=hf)
    # East veranda wing
    lb.add_prism(pts, 0.90, 7.6, "ub_dome_white", "ub_concrete")
    lb.add_offset_cornice_band(pts, 7.25, 8.15, 0.35, "ub_mosque_green")
    lb.add_offset_cornice_band(pts, 8.05, 8.28, 0.42, "sign_gold_3d")

    # Arched perimeter colonnade + Majapahit terracotta trim accents
    for side_rot in (0, math.pi * 0.5, math.pi, math.pi * 1.5):
        span = hall_w if side_rot in (0, math.pi) else hall_d
        depth_half = (hall_d if side_rot in (0, math.pi) else hall_w) * 0.5
        sf = hf @ Matrix.Rotation(side_rot, 4, "Z") @ Matrix.Translation((0.0, -depth_half, hall_z0))
        num_bays = 7
        bay_w = (span - 2.4) / float(num_bays)
        for b in range(num_bays):
            bx = -(span - 2.4) * 0.5 + (b + 0.5) * bay_w
            lb.add_box((bx, -0.10, 4.9), (bay_w * 0.62, 0.24, 7.8), "glass_realistic_dark", xform=sf)
            lb.add_box((bx, -0.26, 9.1), (bay_w * 0.72, 0.28, 0.75), "ub_dome_white", xform=sf)
            lb.add_box((bx, -0.24, 5.2), (bay_w * 0.58, 0.08, 0.16), "sign_gold_3d", xform=sf)
        for b in range(num_bays + 1):
            px = -(span - 2.4) * 0.5 + b * bay_w
            lb.add_cylinder((px, -0.78, 0.0), 0.42, 0.36, 9.8, 12, "ub_dome_white", xform=sf)
            lb.add_box((px, -0.78, 10.0), (1.02, 1.02, 0.42), "ub_terracotta", xform=sf)
        lb.add_box((0.0, -0.35, 11.4), (span + 1.2, 1.4, 1.5), "ub_dome_white", xform=sf)
        lb.add_box((0.0, -1.08, 12.15), (span + 1.6, 0.28, 0.62), "ub_mosque_green", xform=sf)
        lb.add_box((0.0, -1.18, 12.50), (span + 1.7, 0.18, 0.16), "sign_gold_3d", xform=sf)

    # Subtle tiered joglo roof skirt around central dome drum
    roof_z = hall_z0 + hall_h
    lb.add_hipped_frustum((hall_w * 0.88, hall_d * 0.88), (hall_w * 0.54, hall_d * 0.54), roof_z - 0.1, roof_z + 2.8, "rektorat_roof_brown", "rektorat_spandrel", xform=hf)
    lb.add_cylinder((0.0, 0.0, roof_z + 2.4), 12.6, 12.2, 3.6, 24, "filkom_cream", xform=hf, smooth=True)
    lb.add_cylinder((0.0, 0.0, roof_z + 3.1), 12.55, 12.55, 1.85, 16, "glass_realistic_dark", xform=hf, smooth=False)
    lb.add_cylinder((0.0, 0.0, roof_z + 5.95), 12.9, 12.9, 0.55, 24, "sign_gold_3d", xform=hf, smooth=True)
    lb.add_uv_dome(
        (0.0, 0.0, roof_z + 6.3), radius_xy=12.4, radius_z=12.8,
        u_segs=28, v_segs=14, mat="ub_dome_white", rib_mat="ub_mosque_green",
        rib_count=14, rib_amp=0.36, xform=hf, onion_pinch=0.45,
    )
    lb.add_cylinder((0.0, 0.0, roof_z + 20.6), 0.35, 0.08, 3.4, 10, "sign_gold_3d", xform=hf)

    for sx in (-1, 1):
        for sy in (-1, 1):
            dc = (sx * (hall_w * 0.36), sy * (hall_d * 0.36))
            lb.add_cylinder((dc[0], dc[1], roof_z + 0.6), 4.5, 4.3, 1.8, 16, "ub_dome_white", xform=hf, smooth=True)
            lb.add_cylinder((dc[0], dc[1], roof_z + 2.4), 4.6, 4.6, 0.28, 16, "sign_gold_3d", xform=hf, smooth=True)
            lb.add_uv_dome((dc[0], dc[1], roof_z + 2.6), 4.2, 4.5, 16, 8, "ub_mosque_green", xform=hf, onion_pinch=0.4)
            lb.add_cylinder((dc[0], dc[1], roof_z + 7.6), 0.16, 0.04, 1.6, 8, "sign_gold_3d", xform=hf)

    # Stepped Majapahit Minaret at real OSM way/1548277859 (223.7, 82.4)
    minaret_xy = (223.7, 82.4)
    if minaret_way is not None:
        mpts = way_points_2d(minaret_way, nodes)
        if mpts:
            minaret_xy = polygon_centroid(mpts)
    mm = frame_xform(minaret_xy, ang, 0.0)
    lb.add_box((0.0, 0.0, 0.50), (7.8, 7.8, 1.00), "ub_terracotta_dark", xform=mm)
    lb.add_box((0.0, 0.0, 4.10), (5.5, 5.5, 6.40), "filkom_cream", xform=mm)
    lb.add_box((0.0, 0.0, 7.50), (6.0, 6.0, 0.45), "ub_terracotta", xform=mm)
    lb.add_cylinder((0.0, 0.0, 7.72), 2.42, 1.78, 17.8, 8, "ub_dome_white", xform=mm, smooth=False)
    lb.add_cylinder((0.0, 0.0, 25.4), 3.05, 3.05, 0.58, 8, "ub_terracotta", xform=mm, smooth=False)
    lb.add_cylinder((0.0, 0.0, 25.98), 3.08, 3.08, 0.95, 8, "sign_gold_3d", xform=mm, smooth=False)
    lb.add_cylinder((0.0, 0.0, 26.4), 1.48, 1.35, 4.3, 8, "ub_dome_white", xform=mm, smooth=False)
    lb.add_uv_dome((0.0, 0.0, 30.7), 1.58, 2.60, 12, 7, "ub_mosque_green", xform=mm, onion_pinch=0.45)
    lb.add_cylinder((0.0, 0.0, 33.5), 0.14, 0.03, 2.4, 8, "sign_gold_3d", xform=mm)

    # 3D signage `MASJID RADEN PATAH` facing South & West + flanking planter beds w/ rich shrubs
    for sy in (-12.0, 12.0):
        add_planter_bed(lb, hf, (sy, -hall_d * 0.5 - 2.35), 5.6, 1.35, z_base=0.0, curb_mat="ub_terracotta", include_flowers=True)
        add_planter_bed(lb, hf, (-hall_w * 0.5 - 2.35, sy), 1.35, 5.6, z_base=0.0, curb_mat="ub_terracotta", include_flowers=True)
    extras.append(place_sign("Hero_Sign_MRP_S", "MASJID RADEN PATAH", hf, (0.0, -hall_d * 0.5 - 1.38, hall_z0 + 11.4), -math.pi * 0.5, 0.95, palette["sign_gold_3d"], col, depth=0.12))
    extras.append(place_sign("Hero_Sign_MRP_W", "MASJID RADEN PATAH", hf, (-hall_w * 0.5 - 1.38, 0.0, hall_z0 + 11.4), math.pi, 0.95, palette["sign_gold_3d"], col, depth=0.12))
    return [lb.finalize()] + extras


def build_widyaloka(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Widyaloka", palette, col)
    extras = []
    pts = way_points_2d(way, nodes)
    cx, cy = polygon_centroid(pts)
    lb.add_prism(scale_polygon_about_centroid(pts, 1.07), -0.05, 0.90, "ub_warm_grey", "ub_paving")
    lb.add_prism(pts, 0.90, 12.6, "rektorat_white", "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=0.90, floors=3, floor_h=3.85,
        glass_mat="glass_realistic_dark", cornice_mat="rektorat_white",
        pilaster_mat="rektorat_white", accent_mat="rektorat_roof_brown",
        accent_trim_mat="sign_gold_3d", pilaster_spacing=4.4,
        pilaster_width=0.60, pilaster_depth=0.35, parapet_h=0.55,
    )
    # Dark brown Javanese hipped roof matching Rektorat!
    eave = scale_polygon_about_centroid(pts, 1.09)
    mid_ring = scale_polygon_about_centroid(pts, 0.56)
    eave_v = [lb.bm.verts.new((x, y, 12.95)) for x, y in eave]
    mid_v = [lb.bm.verts.new((x, y, 16.40)) for x, y in mid_ring]
    apex = lb.bm.verts.new((cx, cy, 19.20))
    mi_r = lb._mi("rektorat_roof_brown")
    n = len(eave)
    for i in range(n):
        j = (i + 1) % n
        lb.bm.faces.new((eave_v[i], eave_v[j], mid_v[j], mid_v[i])).material_index = mi_r
        lb.bm.faces.new((mid_v[i], mid_v[j], apex)).material_index = mi_r
    lb.add_offset_cornice_band(eave, 12.55, 13.08, 0.28, "rektorat_white")

    front_mid, front_ang = best_facing_edge(pts, (0.0, -1.0))
    pf = frame_xform(front_mid, front_ang, 0.0)
    lb.add_box((1.5, 0.0, 0.45), (7.6, 17.6, 0.90), "rektorat_white", xform=pf)
    for sy in (-7.2, -3.6, 0.0, 3.6, 7.2):
        lb.add_cylinder((4.6, sy, 0.90), 0.46, 0.40, 8.6, 12, "rektorat_white", xform=pf)
        lb.add_box((4.6, sy, 9.65), (1.10, 1.10, 0.36), "sign_gold_3d", xform=pf)
    lb.add_box((2.2, 0.0, 10.35), (6.6, 18.0, 1.15), "ub_navy", xform=pf)
    lb.add_box((2.2, 0.0, 11.10), (7.0, 18.4, 0.36), "rektorat_roof_brown", xform=pf)
    lb.add_box((-0.2, 0.0, 5.2), (0.8, 12.5, 8.0), "glass_realistic_dark", xform=pf)
    for sy in (-8.4, 8.4):
        add_terracotta_urn(lb, pf, (5.4, sy, 0.0), scale=1.10)
        add_planter_bed(lb, pf, (2.4, sy * 1.16), 3.6, 1.15, z_base=0.0, curb_mat="ub_terracotta", include_flowers=True)
    extras.append(place_sign("Hero_Sign_Widyaloka", "GEDUNG WIDYALOKA", pf, (5.76, 0.0, 10.35), 0.0, 0.68, palette["sign_gold_3d"], col, depth=0.10))
    return [lb.finalize()] + extras


def build_perpustakaan_pusat(rel: dict, ways, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Perpustakaan_Pusat", palette, col)
    extras = []
    outer_pts = relation_outer_polygons(rel, ways, nodes)[0]
    inner_pts = []
    for m in rel.get("members", []):
        if m.get("type") == "way" and m.get("role") == "inner":
            inner_pts = ensure_ccw(way_points_2d(ways[m["ref"]], nodes))
            break
    lb.add_prism(scale_polygon_about_centroid(outer_pts, 1.04), -0.05, 0.58, "ub_warm_grey", "ub_paving")
    if inner_pts:
        lb.add_prism(inner_pts, 0.52, 0.70, "ub_concrete", "ub_grass_light")
        lb.add_prism_with_hole(outer_pts, inner_pts, 0.58, 13.8, "rektorat_white", "ub_concrete")
        add_modern_facade_layers(
            lb, inner_pts, z_ground=0.58, floors=3, floor_h=4.2,
            glass_mat="glass_realistic_dark", cornice_mat="rektorat_white",
            pilaster_mat="filkom_cream", accent_mat="bundaran_slate",
            accent_trim_mat="sign_gold_3d", pilaster_spacing=2.6,
            pilaster_width=0.28, pilaster_depth=0.35, parapet_h=0.95, reverse_normal=True,
        )
    else:
        lb.add_prism(outer_pts, 0.58, 13.8, "rektorat_white", "ub_concrete")

    # Dense tropical Double-Skin Facade vertical sun louvers over dark glass!
    add_modern_facade_layers(
        lb, outer_pts, z_ground=0.58, floors=3, floor_h=4.2,
        glass_mat="glass_realistic_dark", cornice_mat="rektorat_white",
        pilaster_mat="filkom_cream", accent_mat="ub_navy",
        accent_trim_mat="sign_gold_3d", pilaster_spacing=1.85,
        pilaster_width=0.22, pilaster_depth=0.58, parapet_h=1.20,
    )
    # Entrance canopy + 3D sign `PERPUSTAKAAN UB` + official UB Logo facing North (toward Lapangan Rektorat)
    fmid, fang = best_facing_edge(outer_pts, (0.2, 1.0), min_len=18.0)
    pf = frame_xform(fmid, fang, 0.0)
    lb.add_box((2.4, 0.0, 5.2), (5.0, 14.0, 0.68), "ub_navy", xform=pf)
    lb.add_box((2.4, 0.0, 5.62), (5.2, 14.2, 0.16), "sign_gold_3d", xform=pf)
    for sy in (-5.6, 5.6):
        lb.add_cylinder((4.2, sy, 0.58), 0.30, 0.28, 4.6, 10, "bundaran_granite_black", xform=pf)
        add_planter_bed(lb, pf, (1.8, sy * 1.62), 4.2, 1.15, z_base=0.0, curb_mat="bundaran_slate", include_flowers=True)
    # Rooftop MEP/HVAC chillers & stair bulkhead on Perpustakaan Pusat outer flat deck
    add_hvac_cluster(lb, frame_xform(polygon_centroid(outer_pts), dominant_edge_angle(outer_pts), 13.8), (18.0, 14.0), 0.0, count=3)
    add_stair_bulkhead(lb, frame_xform(polygon_centroid(outer_pts), dominant_edge_angle(outer_pts), 13.8), (-18.0, 14.0), 0.0, size=(4.8, 3.8, 2.7), mat="rektorat_white")
    extras.append(place_sign("Hero_Sign_Perpustakaan", "PERPUSTAKAAN UB", pf, (5.16, 0.5, 5.22), 0.0, 0.68, palette["sign_gold_3d"], col, depth=0.10))
    extras.append(place_logo("Hero_Logo_Perpustakaan", pf, (5.18, -5.8, 5.22), 0.0, 1.25, 1.25, col))
    return [lb.finalize()] + extras


def build_perpustakaan_baru(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Perpustakaan_Baru", palette, col)
    pts = way_points_2d(way, nodes)
    cx, cy = polygon_centroid(pts)
    ang = dominant_edge_angle(pts)
    lb.add_prism(scale_polygon_about_centroid(pts, 1.05), -0.05, 0.76, "ub_warm_grey", "ub_paving")
    lb.add_prism(pts, 0.76, 21.0, "rektorat_white", "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=0.76, floors=5, floor_h=4.0,
        glass_mat="glass_realistic_dark", cornice_mat="rektorat_white",
        pilaster_mat="filkom_cream", accent_mat="ub_navy",
        accent_trim_mat="sign_gold_3d", pilaster_spacing=1.80,
        pilaster_width=0.22, pilaster_depth=0.58, parapet_h=1.35,
    )
    rf = frame_xform((cx, cy), ang, 21.0)
    lb.add_box((0.0, 0.0, 1.2), (10.5, 16.5, 2.4), "glass_realistic_dark", xform=rf)
    lb.add_box((0.0, 0.0, 2.55), (11.2, 17.2, 0.36), "ub_navy", xform=rf)
    add_hvac_cluster(lb, rf, (-8.8, 0.0), 0.0, count=2)
    add_stair_bulkhead(lb, rf, (8.8, 0.0), 0.0, size=(4.2, 3.4, 2.6), mat="rektorat_white")
    return [lb.finalize()]


def build_samantha_krida(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_Samantha_Krida", palette, col)
    extras = []
    pts = way_points_2d(way, nodes)
    ang = dominant_edge_angle(pts)
    (cx, cy), sx, sy = oriented_bbox(pts, ang)
    if sy > sx:
        ang += math.pi * 0.5
        (cx, cy), sx, sy = oriented_bbox(pts, ang)
    xf = frame_xform((cx, cy), ang, 0.0)

    lb.add_prism(scale_polygon_about_centroid(pts, 1.05), -0.05, 0.70, "ub_warm_grey", "ub_paving")
    lb.add_prism(pts, 0.70, 10.6, "filkom_cream", "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=0.70, floors=2, floor_h=4.6,
        glass_mat="glass_realistic_dark", cornice_mat="rektorat_white",
        pilaster_mat="rektorat_white", accent_mat="bundaran_slate",
        accent_trim_mat="sign_gold_3d", pilaster_spacing=5.5,
        pilaster_width=0.68, pilaster_depth=0.42, parapet_h=0.55,
    )
    lb.add_barrel_vault(
        length=sx * 0.94, span=sy * 0.88, z_spring=10.5, rise=8.2, thickness=0.65,
        segs_arc=16, mat_roof="bundaran_slate", mat_trim="rektorat_white",
        xform=xf, add_ribs=True, rib_count=8, rib_mat="rektorat_white", rib_width=0.78, rib_proud=0.58,
    )
    # Grand pillared entrance portico facing West
    pf = xf @ Matrix.Translation((-sx * 0.50, 0.0, 0.0)) @ Matrix.Rotation(math.pi, 4, "Z")
    lb.add_box((3.2, 0.0, 5.2), (6.4, 18.0, 8.8), "glass_realistic_dark", xform=pf)
    lb.add_box((4.4, 0.0, 9.8), (8.8, 20.5, 0.95), "rektorat_white", xform=pf)
    lb.add_box((4.4, 0.0, 10.45), (9.2, 20.9, 0.48), "bundaran_slate", xform=pf)
    for py in (-8.2, -2.8, 2.8, 8.2):
        lb.add_cylinder((7.8, py, 0.0), 0.46, 0.40, 9.5, 10, "rektorat_white", xform=pf)
    for sy in (-12.0, 12.0):
        add_planter_bed(lb, pf, (4.8, sy), 5.0, 1.35, z_base=0.0, curb_mat="ub_terracotta", include_flowers=True)
    extras.append(place_sign("Hero_Sign_Samkri", "SAMANTHA KRIDA", pf, (9.16, 0.0, 10.12), 0.0, 0.92, palette["sign_gold_3d"], col, depth=0.12))
    return [lb.finalize()] + extras


def build_gor_pertamina(way: dict, nodes, palette, col):
    lb = LandmarkBuilder("Hero_GOR_Pertamina", palette, col)
    extras = []
    pts = way_points_2d(way, nodes)
    ang = dominant_edge_angle(pts)
    (cx, cy), sx, sy = oriented_bbox(pts, ang)
    if sy > sx:
        ang += math.pi * 0.5
        (cx, cy), sx, sy = oriented_bbox(pts, ang)
    xf = frame_xform((cx, cy), ang, 0.0)

    lb.add_prism(scale_polygon_about_centroid(pts, 1.05), -0.05, 0.65, "ub_warm_grey", "ub_paving")
    lb.add_prism(pts, 0.65, 11.2, "rektorat_white", "ub_concrete")
    add_modern_facade_layers(
        lb, pts, z_ground=0.65, floors=2, floor_h=5.0,
        glass_mat="glass_realistic_dark", cornice_mat="rektorat_white",
        pilaster_mat="ub_warm_grey", accent_mat="bundaran_slate",
        accent_trim_mat="rektorat_white", pilaster_spacing=6.0,
        pilaster_width=0.65, pilaster_depth=0.38, parapet_h=0.65,
    )
    # Sleek silver-grey/white curved metal barrel-vault roof w/ ribs (NO toy stripes!)
    lb.add_barrel_vault(
        length=sx * 0.94, span=sy * 0.86, z_spring=11.0, rise=7.6, thickness=0.70,
        segs_arc=16, mat_roof="ub_warm_grey", mat_trim="rektorat_white",
        xform=xf, add_ribs=True, rib_count=8, rib_mat="rektorat_white", rib_width=0.68, rib_proud=0.44,
    )
    # Crisp Pertamina Red/Blue entrance canopy on West side facing campus road
    foyer_mid, foyer_ang = best_facing_edge(pts, (-1.0, 0.0), min_len=12.0)
    ff = frame_xform(foyer_mid, foyer_ang, 0.0)
    lb.add_box((2.4, 0.0, 4.2), (4.8, 17.5, 7.6), "glass_realistic_dark", xform=ff)
    lb.add_box((3.2, 0.0, 8.2), (6.4, 19.6, 0.74), "pertamina_blue", xform=ff)
    lb.add_box((3.2, 0.0, 8.86), (6.8, 20.0, 0.56), "pertamina_red", xform=ff)
    for sy in (-11.6, 11.6):
        add_planter_bed(lb, ff, (2.2, sy), 4.4, 1.25, z_base=0.0, curb_mat="bundaran_slate", include_flowers=True)
    extras.append(place_sign("Hero_Sign_GOR_Pertamina", "GOR PERTAMINA UB", ff, (6.72, 0.0, 8.50), 0.0, 0.82, palette["sign_white_3d"], col, depth=0.10))
    return [lb.finalize()] + extras


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    ensure_dirs()
    reset_scene()

    palette = get_ub_palette()
    palette["flag_red"] = make_pbr_material("flag_red", (0.76, 0.06, 0.07, 1.0), roughness=0.78, metallic=0.0)
    palette["flag_white"] = make_pbr_material("flag_white", (0.94, 0.94, 0.92, 1.0), roughness=0.78, metallic=0.0)

    nodes, ways, rels, _ = load_osm()
    col = get_or_create_collection("Hero_Landmarks")

    all_objs = []
    all_objs.extend(build_gapura_veteran(palette, col))
    all_objs.extend(build_secondary_gate("Hero_Gerbang_BNI_Veteran", "GERBANG BNI VETERAN", (184.6, -297.6), 86.3, 16.6, 5.6, (-13.0, 2.5), palette, col))
    all_objs.extend(build_secondary_gate("Hero_Gerbang_Suhat", "GERBANG SUHAT UB", (140.0, 228.5), 50.6, 15.6, 5.6, (12.2, -1.8), palette, col))
    all_objs.extend(build_secondary_gate("Hero_Gerbang_Bethek", "GERBANG BETHEK UB", (306.1, 110.1), 42.4, 9.6, 5.4, (7.6, -2.5), palette, col))
    all_objs.extend(build_secondary_gate("Hero_Gerbang_Watugong", "GERBANG WATUGONG UB", (-230.5, 393.4), 170.7, 9.8, 5.4, (8.2, -2.2), palette, col))
    all_objs.extend(build_pos_bundaran(ways[1189283912], nodes, palette, col))

    rek_objs, portico_axis = build_rektorat_tower(rels[21205466], ways, nodes, palette, col)
    all_objs.extend(rek_objs)
    all_objs.extend(build_rektorat_lama(rels[16086993], ways, nodes, palette, col))
    all_objs.extend(build_rektorat_junction(ways[1050437612], nodes, palette, col))
    all_objs.extend(build_flagpole_ri(portico_axis, palette, col))

    all_objs.extend(build_widyaloka(ways[395819952], nodes, palette, col))
    all_objs.extend(build_perpustakaan_pusat(rels[17960607], ways, nodes, palette, col))
    all_objs.extend(build_perpustakaan_baru(ways[438091374], nodes, palette, col))
    all_objs.extend(build_masjid_raden_patah(ways[395819948], ways.get(1548277859), nodes, palette, col))
    all_objs.extend(build_samantha_krida(ways[395819942], nodes, palette, col))
    all_objs.extend(build_gor_pertamina(ways[395819941], nodes, palette, col))

    all_objs.extend(build_filkom_tower_f(ways[249845784], nodes, palette, col))
    all_objs.extend(build_filkom_block("Hero_FILKOM_G", ways[395819918], nodes, 4, 3.85, palette, col))
    all_objs.extend(build_filkom_block("Hero_FILKOM_A", ways[395819958], nodes, 5, 3.85, palette, col))
    all_objs.extend(build_filkom_block("Hero_FILKOM_Ext", ways[1053831364], nodes, 4, 3.75, palette, col, plinth_h=0.50))
    all_objs.extend(build_filkom_block("Hero_FILKOM_H", ways[395819924], nodes, 4, 3.75, palette, col))
    all_objs.extend(build_filkom_block("Hero_FILKOM_GKM", ways[395819925], nodes, 5, 3.85, palette, col))
    all_objs.extend(build_filkom_grb(rels[9617075], ways, nodes, palette, col))

    all_objs.extend(build_feb_utama(ways[438095296], nodes, palette, col))
    all_objs.extend(build_tugu_bundaran_ub(ways[226021667], nodes, palette, col))

    # Validate
    total_verts = 0
    total_tris = 0
    empty_count = 0
    nan_count = 0
    for obj in all_objs:
        me = obj.data
        if len(me.vertices) == 0 or len(me.polygons) == 0:
            empty_count += 1
            print(f"[WARN] EMPTY mesh: {obj.name}")
        for v in me.vertices:
            if any(math.isnan(c) or math.isinf(c) for c in v.co):
                nan_count += 1
        me.calc_loop_triangles()
        total_verts += len(me.vertices)
        total_tris += len(me.loop_triangles)
        if obj.name.startswith("Hero_") and not any(k in obj.name for k in ("_Sign_", "_Logo_")):
            zs = [v.co.z for v in me.vertices]
            print(f"  {obj.name:30s} verts={len(me.vertices):5d} tris={len(me.loop_triangles):5d} mats={len(me.materials):2d} Z=[{min(zs):.2f},{max(zs):.2f}]")

    sign_count = sum(1 for o in all_objs if "_Sign_" in o.name)
    logo_count = sum(1 for o in all_objs if "_Logo_" in o.name)
    print(f"\nTOTAL: objects={len(all_objs)} (3D signs={sign_count}, UB logos={logo_count}) verts={total_verts} tris={total_tris} empty={empty_count} nan={nan_count}")
    if empty_count or nan_count:
        raise RuntimeError(f"Validation failed: empty={empty_count}, nan={nan_count}")

    save_blend(OUTPUT_BLEND)
    # Export with draco=False to preserve exact millimeter precision on 3D signage & facade mullions
    export_glb(OUTPUT_GLB, selected_only=False, draco=False)
    size_mb = OUTPUT_GLB.stat().st_size / (1024.0 * 1024.0)
    print(f"Saved:  {OUTPUT_BLEND}")
    print(f"Export: {OUTPUT_GLB} ({size_mb:.3f} MB)")


if __name__ == "__main__":
    main()
