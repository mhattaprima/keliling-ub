"""Build Keliling UB character, vehicles, and reusable campus props (Blender 5.3+).

Exports 5 standalone Draco-compressed GLBs centered at local origin (0,0,0),
resting cleanly at z=0.0, facing +Y (forward -> -Z in Three.js with export_yup=True):
  - ub-student.glb
  - ub-beam-rover.glb
  - ub-bicycle.glb
  - ub-motorcycle.glb
  - ub-props.glb
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common_ub import (
    EXPORTS_DIR,
    MODULES_DIR,
    ensure_dirs,
    export_glb,
    get_or_create_collection,
    get_ub_palette,
    make_3d_text,
    make_pbr_material,
    make_ub_logo_emblem,
    reset_scene,
    save_blend,
)


def bake_obj_transform(obj) -> None:
    """Apply location/rotation/scale directly into mesh vertices and reset transform to identity."""
    xform = Matrix.Translation(obj.location) @ obj.rotation_euler.to_matrix().to_4x4() @ Matrix.Diagonal((*obj.scale, 1.0))
    obj.data.transform(xform)
    obj.location = Vector((0.0, 0.0, 0.0))
    obj.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
    obj.scale = Vector((1.0, 1.0, 1.0))
    obj.data.update()


def add_baked_text(
    pc,
    name: str,
    text: str,
    size: float,
    depth: float,
    mat,
    location: tuple[float, float, float],
    rot_z: float = 0.0,
    rot_x: float = math.pi * 0.5,
    align_x: str = "CENTER",
    align_y: str = "CENTER",
    resolution_u: int = 2,
    extra_matrix: Matrix | None = None,
) -> None:
    txt = make_3d_text(
        name,
        text,
        size=size,
        depth=depth,
        material=mat,
        location=location,
        rot_z=rot_z,
        rot_x=rot_x,
        align_x=align_x,
        align_y=align_y,
        collection=pc.col,
        resolution_u=resolution_u,
    )
    bake_obj_transform(txt)
    if extra_matrix is not None:
        txt.data.transform(extra_matrix)
        txt.data.update()
    pc.parts.append(txt)


# ---------------------------------------------------------------------------
# Materials
# ---------------------------------------------------------------------------
def build_materials() -> dict[str, bpy.types.Material]:
    mats = dict(get_ub_palette())
    extras = {
        "sneaker_white":     ((0.92, 0.92, 0.94, 1.0), 0.55, 0.0, None, 0.0),
        "sneaker_sole":      ((0.82, 0.81, 0.78, 1.0), 0.80, 0.0, None, 0.0),
        "eye_dark":          ((0.03, 0.025, 0.02, 1.0), 0.15, 0.0, None, 0.0),
        "eye_white":         ((0.94, 0.94, 0.96, 1.0), 0.20, 0.0, None, 0.0),
        "visor_tinted":      ((0.04, 0.05, 0.07, 1.0), 0.06, 0.35, None, 0.0),
        "helmet_black":      ((0.055, 0.06, 0.07, 1.0), 0.24, 0.18, None, 0.0),
        "seat_leather":      ((0.05, 0.05, 0.058, 1.0), 0.62, 0.0, None, 0.0),
        "wood_teak":         ((0.40, 0.22, 0.10, 1.0), 0.72, 0.0, None, 0.0),
        "qr_panel_white":    ((0.93, 0.94, 0.97, 1.0), 0.30, 0.0, None, 0.0),
        "qr_code_dark":      ((0.09, 0.06, 0.18, 1.0), 0.55, 0.0, None, 0.0),
        "indicator_green":   ((0.12, 0.88, 0.36, 1.0), 0.25, 0.0, (0.12, 0.92, 0.38, 1.0), 1.8),
        "amber_signal":      ((0.95, 0.52, 0.06, 1.0), 0.22, 0.0, (1.0, 0.55, 0.08, 1.0), 1.4),
        "lamp_glow":         ((1.0, 0.92, 0.74, 1.0), 0.18, 0.0, (1.0, 0.90, 0.68, 1.0), 2.8),
        "canopy_glass":      ((0.18, 0.12, 0.36, 1.0), 0.16, 0.22, None, 0.0),
        "ub_navy_trim":      ((0.025, 0.075, 0.22, 1.0), 0.45, 0.20, None, 0.0),
        "alloy_dark":        ((0.14, 0.15, 0.17, 1.0), 0.32, 0.78, None, 0.0),
        "brake_red":         ((0.76, 0.10, 0.10, 1.0), 0.38, 0.25, None, 0.0),
        "reflector_orange":  ((0.95, 0.42, 0.05, 1.0), 0.28, 0.0, None, 0.0),
        "lips_warm":         ((0.52, 0.28, 0.22, 1.0), 0.55, 0.0, None, 0.0),
    }
    for name, (col, rough, met, em, es) in extras.items():
        mats[name] = make_pbr_material(name, col, roughness=rough, metallic=met, emission=em, emission_strength=es)
    return mats


# ---------------------------------------------------------------------------
# Low-level bmesh helpers
# ---------------------------------------------------------------------------
def _apply_transform_new(bm: bmesh.types.BMesh, verts, mat: Matrix) -> None:
    if mat != Matrix.Identity(4):
        bmesh.ops.transform(bm, matrix=mat, verts=verts)


def _basis_from_z(direction: Vector) -> Matrix:
    z = direction.normalized()
    up = Vector((0.0, 0.0, 1.0)) if abs(z.z) < 0.92 else Vector((1.0, 0.0, 0.0))
    x = up.cross(z).normalized()
    y = z.cross(x).normalized()
    m = Matrix.Identity(4)
    m[0][0], m[1][0], m[2][0] = x.x, x.y, x.z
    m[0][1], m[1][1], m[2][1] = y.x, y.y, y.z
    m[0][2], m[1][2], m[2][2] = z.x, z.y, z.z
    return m


def make_empty(name: str, col, parent=None, location=(0.0, 0.0, 0.0)):
    obj = bpy.data.objects.new(name, None)
    obj.empty_display_type = "PLAIN_AXES"
    obj.empty_display_size = 0.15
    obj.location = Vector(location)
    col.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def bm_to_obj(
    name: str,
    bm: bmesh.types.BMesh,
    mat,
    col,
    parent=None,
    location=(0.0, 0.0, 0.0),
    smooth: bool = True,
    sharp_angle_deg: float | None = 42.0,
):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if smooth and sharp_angle_deg is not None:
        rad = math.radians(sharp_angle_deg)
        sharp_edges = [
            e for e in bm.edges
            if len(e.link_faces) == 2 and e.calc_face_angle(0.0) > rad
        ]
        if sharp_edges:
            bmesh.ops.split_edges(bm, edges=sharp_edges)

    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()

    if len(mesh.polygons) > 0:
        mesh.polygons.foreach_set("use_smooth", [smooth] * len(mesh.polygons))
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector(location)
    if mat is not None:
        obj.data.materials.append(mat)
    col.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def bm_box(
    center=(0.0, 0.0, 0.0),
    size=(1.0, 1.0, 1.0),
    rot_euler=(0.0, 0.0, 0.0),
    bevel: float = 0.0,
    bevel_segs: int = 2,
) -> bmesh.types.BMesh:
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    scale_m = Matrix.Diagonal((size[0], size[1], size[2], 1.0))
    bmesh.ops.transform(bm, matrix=scale_m, verts=bm.verts)
    if bevel > 0.0:
        max_b = min(size) * 0.45
        bw = min(bevel, max_b)
        bmesh.ops.bevel(
            bm,
            geom=list(bm.edges),
            offset=bw,
            segments=bevel_segs,
            profile=0.5,
            affect="EDGES",
            clamp_overlap=True,
        )
    rot_m = Euler(rot_euler, "XYZ").to_matrix().to_4x4()
    trans_m = Matrix.Translation(Vector(center))
    bmesh.ops.transform(bm, matrix=trans_m @ rot_m, verts=bm.verts)
    return bm


def bm_sphere(center=(0.0, 0.0, 0.0), radius=(0.1, 0.1, 0.1), u_segs=16, v_segs=12) -> bmesh.types.BMesh:
    bm = bmesh.new()
    if isinstance(radius, (int, float)):
        rx = ry = rz = float(radius)
    else:
        rx, ry, rz = radius
    bmesh.ops.create_uvsphere(bm, u_segments=u_segs, v_segments=v_segs, radius=1.0)
    m = Matrix.Translation(Vector(center)) @ Matrix.Diagonal((rx, ry, rz, 1.0))
    bmesh.ops.transform(bm, matrix=m, verts=bm.verts)
    return bm


def bm_icosphere(center=(0.0, 0.0, 0.0), radius=(1.0, 1.0, 1.0), subdivisions=2, noise_amp=0.0, seed=0) -> bmesh.types.BMesh:
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdivisions, radius=1.0)
    if isinstance(radius, (int, float)):
        rx = ry = rz = float(radius)
    else:
        rx, ry, rz = radius
    for i, v in enumerate(bm.verts):
        p = v.co
        if noise_amp > 0.0:
            n = (
                math.sin(p.x * 3.7 + seed * 1.3)
                * math.cos(p.y * 4.1 - seed * 0.7)
                * math.sin(p.z * 3.3 + seed * 2.1)
            )
            f = 1.0 + n * noise_amp
        else:
            f = 1.0
        v.co = Vector((p.x * rx * f + center[0], p.y * ry * f + center[1], p.z * rz * f + center[2]))
    return bm


def bm_tube(p0, p1, r0: float, r1: float | None = None, segs: int = 12, cap_ends: bool = True) -> bmesh.types.BMesh:
    if r1 is None:
        r1 = r0
    v0 = Vector(p0)
    v1 = Vector(p1)
    delta = v1 - v0
    length = delta.length
    bm = bmesh.new()
    if length < 1e-5:
        return bm
    bmesh.ops.create_cone(
        bm,
        cap_ends=cap_ends,
        cap_tris=False,
        segments=segs,
        radius1=r0,
        radius2=r1,
        depth=length,
    )
    mid = (v0 + v1) * 0.5
    rot_m = _basis_from_z(delta)
    bmesh.ops.transform(bm, matrix=Matrix.Translation(mid) @ rot_m, verts=bm.verts)
    return bm


def bm_cyl(center, radius, height, segs=16, axis="Z", rot_euler=None, cap_ends=True) -> bmesh.types.BMesh:
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm,
        cap_ends=cap_ends,
        cap_tris=False,
        segments=segs,
        radius1=radius,
        radius2=radius,
        depth=height,
    )
    if rot_euler is not None:
        rot_m = Euler(rot_euler, "XYZ").to_matrix().to_4x4()
    elif axis == "X":
        rot_m = Euler((0.0, math.pi * 0.5, 0.0), "XYZ").to_matrix().to_4x4()
    elif axis == "Y":
        rot_m = Euler((math.pi * 0.5, 0.0, 0.0), "XYZ").to_matrix().to_4x4()
    else:
        rot_m = Matrix.Identity(4)
    bmesh.ops.transform(bm, matrix=Matrix.Translation(Vector(center)) @ rot_m, verts=bm.verts)
    return bm


def bm_torus(center, major_r: float, minor_r: float, major_segs=28, minor_segs=12, axis="X", minor_scale=(1.0, 1.0)) -> bmesh.types.BMesh:
    bm = bmesh.new()
    rings = []
    for i in range(major_segs):
        theta = (2.0 * math.pi * i) / major_segs
        ct, st = math.cos(theta), math.sin(theta)
        ring = []
        for j in range(minor_segs):
            phi = (2.0 * math.pi * j) / minor_segs
            cp, sp = math.cos(phi), math.sin(phi)
            rr = major_r + minor_r * cp * minor_scale[0]
            zz = minor_r * sp * minor_scale[1]
            ring.append(bm.verts.new((rr * ct, rr * st, zz)))
        rings.append(ring)

    for i in range(major_segs):
        ni = (i + 1) % major_segs
        for j in range(minor_segs):
            nj = (j + 1) % minor_segs
            bm.faces.new((rings[i][j], rings[ni][j], rings[ni][nj], rings[i][nj]))

    if axis == "X":
        rot_m = Euler((0.0, math.pi * 0.5, 0.0), "XYZ").to_matrix().to_4x4()
    elif axis == "Y":
        rot_m = Euler((math.pi * 0.5, 0.0, 0.0), "XYZ").to_matrix().to_4x4()
    else:
        rot_m = Matrix.Identity(4)
    bmesh.ops.transform(bm, matrix=Matrix.Translation(Vector(center)) @ rot_m, verts=bm.verts)
    return bm


def bm_swept_tube(points, radii, segs=10, cap_ends=True) -> bmesh.types.BMesh:
    """Sweep a circular cross-section cleanly along a 3D polyline using parallel transport."""
    pts = [Vector(p) for p in points]
    if isinstance(radii, (int, float)):
        rads = [float(radii)] * len(pts)
    else:
        rads = list(radii)
    bm = bmesh.new()
    if len(pts) < 2:
        return bm

    tangents = []
    for i in range(len(pts)):
        if i == 0:
            t = pts[1] - pts[0]
        elif i == len(pts) - 1:
            t = pts[-1] - pts[-2]
        else:
            t = (pts[i + 1] - pts[i - 1])
        if t.length < 1e-6:
            t = Vector((0, 0, 1))
        tangents.append(t.normalized())

    up = Vector((0, 0, 1)) if abs(tangents[0].z) < 0.9 else Vector((1, 0, 0))
    normal = up.cross(tangents[0]).normalized()
    rings = []
    for i, (p, t, r) in enumerate(zip(pts, tangents, rads)):
        if i > 0:
            rot = tangents[i - 1].rotation_difference(t)
            normal = (rot @ normal).normalized()
        binorm = t.cross(normal).normalized()
        normal = binorm.cross(t).normalized()
        ring = []
        for j in range(segs):
            ang = 2.0 * math.pi * j / segs
            offset = (normal * math.cos(ang) + binorm * math.sin(ang)) * r
            ring.append(bm.verts.new(p + offset))
        rings.append(ring)

    for i in range(len(rings) - 1):
        for j in range(segs):
            nj = (j + 1) % segs
            bm.faces.new((rings[i][j], rings[i][nj], rings[i + 1][nj], rings[i + 1][j]))

    if cap_ends:
        bm.faces.new(list(reversed(rings[0])))
        bm.faces.new(rings[-1])
    return bm


def bm_lathe(profile_rz, segs=18, center=(0.0, 0.0, 0.0), scale_xy=(1.0, 1.0), cap_bottom=True, cap_top=True, theta_start=0.0, theta_end=2.0 * math.pi) -> bmesh.types.BMesh:
    """Revolve a list of (radius, z) points around local Z axis."""
    bm = bmesh.new()
    full = abs((theta_end - theta_start) - 2.0 * math.pi) < 1e-4
    n_ang = segs if full else segs + 1
    rings = []
    for r, z in profile_rz:
        rr = max(r, 1e-4)
        ring = []
        for i in range(n_ang):
            t = i / segs
            ang = theta_start + (theta_end - theta_start) * t
            x = rr * math.cos(ang) * scale_xy[0] + center[0]
            y = rr * math.sin(ang) * scale_xy[1] + center[1]
            ring.append(bm.verts.new((x, y, z + center[2])))
        rings.append(ring)

    col_count = segs
    for k in range(len(rings) - 1):
        for i in range(col_count):
            ni = (i + 1) % segs if full else i + 1
            bm.faces.new((rings[k][i], rings[k][ni], rings[k + 1][ni], rings[k + 1][i]))

    if full and cap_bottom and profile_rz[0][0] > 1e-4:
        bm.faces.new(list(reversed(rings[0])))
    if full and cap_top and profile_rz[-1][0] > 1e-4:
        bm.faces.new(rings[-1])
    return bm


def bm_arc_ribbon(center, radius, width, thickness, a_start_deg, a_end_deg, segs=18, axis="X") -> bmesh.types.BMesh:
    """Create a curved fender/guard ribbon centered around wheel axle."""
    bm = bmesh.new()
    r_in = radius
    r_out = radius + thickness
    hw = width * 0.5
    rings = []
    for i in range(segs + 1):
        ang = math.radians(a_start_deg + (a_end_deg - a_start_deg) * (i / segs))
        cy, cz = math.cos(ang), math.sin(ang)
        # slight crown curve on fender width
        p0 = bm.verts.new((-hw, r_in * cy, r_in * cz))
        p1 = bm.verts.new((hw, r_in * cy, r_in * cz))
        p2 = bm.verts.new((hw, r_out * cy, r_out * cz))
        p3 = bm.verts.new((0.0, (r_out + thickness * 0.8) * cy, (r_out + thickness * 0.8) * cz))
        p4 = bm.verts.new((-hw, r_out * cy, r_out * cz))
        rings.append((p0, p1, p2, p3, p4))

    for i in range(segs):
        a = rings[i]
        b = rings[i + 1]
        for j in range(5):
            nj = (j + 1) % 5
            bm.faces.new((a[j], b[j], b[nj], a[nj]))
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    bmesh.ops.transform(bm, matrix=Matrix.Translation(Vector(center)), verts=bm.verts)
    return bm


def bm_prism_2d(pts_xy, z0: float, z1: float) -> bmesh.types.BMesh:
    bm = bmesh.new()
    bot = [bm.verts.new((x, y, z0)) for x, y in pts_xy]
    top = [bm.verts.new((x, y, z1)) for x, y in pts_xy]
    n = len(pts_xy)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((bot[i], bot[j], top[j], top[i]))
    bm.faces.new(list(reversed(bot)))
    bm.faces.new(top)
    return bm


def bm_extrude_profile_x(pts_yz, x0: float, x1: float) -> bmesh.types.BMesh:
    """Extrude a 2D (y, z) silhouette cleanly along X from x0 to x1."""
    bm = bmesh.new()
    left = [bm.verts.new((x0, y, z)) for y, z in pts_yz]
    right = [bm.verts.new((x1, y, z)) for y, z in pts_yz]
    n = len(pts_yz)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((left[i], right[i], right[j], left[j]))
    bm.faces.new(list(reversed(left)))
    bm.faces.new(right)
    return bm


def merge_objs(name: str, objs: list[bpy.types.Object], col, parent=None, location=(0.0, 0.0, 0.0)):
    """Join a list of Blender mesh objects into ONE multi-material mesh keeping local origin."""
    valid = [o for o in objs if o is not None and o.type == "MESH"]
    if not valid:
        return None
    if len(valid) == 1:
        obj = valid[0]
        obj.name = name
        obj.data.name = name
        if parent is not None and obj.parent != parent:
            obj.parent = parent
        obj.location = Vector(location)
        return obj

    bpy.ops.object.select_all(action="DESELECT")
    for o in valid:
        o.select_set(True)
    bpy.context.view_layer.objects.active = valid[0]
    bpy.ops.object.join()
    joined = bpy.context.view_layer.objects.active
    joined.name = name
    joined.data.name = name
    joined.location = Vector(location)
    if parent is not None:
        joined.parent = parent
    return joined


class PartCollector:
    """Collects temporary mesh parts under a target joined object."""
    def __init__(self, col):
        self.col = col
        self.parts: list[bpy.types.Object] = []

    def add(self, bm: bmesh.types.BMesh, mat, smooth: bool = True, sharp_angle_deg: float | None = 42.0, name: str = "_part"):
        if len(bm.verts) == 0:
            bm.free()
            return
        obj = bm_to_obj(name, bm, mat, self.col, smooth=smooth, sharp_angle_deg=sharp_angle_deg)
        self.parts.append(obj)

    def join_as(self, name: str, parent=None, location=(0.0, 0.0, 0.0)):
        return merge_objs(name, self.parts, self.col, parent=parent, location=location)


# ---------------------------------------------------------------------------
# 1. UB University Student (ub-student.glb)
# ---------------------------------------------------------------------------
def build_student(mats, col):
    root = make_empty("Student_Root", col, location=(0.0, 0.0, 0.0))

    # --- Hips (world z = 0.88; tucked strictly inside blazer hem so zero clipping!) ---
    hips_pc = PartCollector(col)
    hips_pc.add(bm_lathe([
        (0.128, -0.055),
        (0.130, -0.015),
        (0.126, 0.035),
        (0.120, 0.065),
    ], segs=20, scale_xy=(1.04, 0.70)), mats["cloth_dark"])
    hips = hips_pc.join_as("Hips", parent=root, location=(0.0, 0.0, 0.88))

    # --- Legs (pivots at Hips local (±0.095, 0, -0.02) -> world z = 0.86) ---
    for side_sign, suffix in [(-1.0, "L"), (1.0, "R")]:
        leg_pc = PartCollector(col)
        # Thigh (0.0 down to -0.40)
        leg_pc.add(bm_lathe([
            (0.058, -0.40),
            (0.070, -0.26),
            (0.080, -0.10),
            (0.080, 0.02),
            (0.048, 0.05),
        ], segs=16, scale_xy=(0.98, 1.04)), mats["cloth_dark"])
        # Knee rounded cap
        leg_pc.add(bm_sphere((0.0, 0.010, -0.40), (0.060, 0.062, 0.055), u_segs=14, v_segs=10), mats["cloth_dark"])
        # Lower leg / shin trouser (-0.40 down to -0.76)
        leg_pc.add(bm_lathe([
            (0.050, -0.76),
            (0.056, -0.60),
            (0.062, -0.44),
            (0.059, -0.40),
        ], segs=16, scale_xy=(0.95, 1.02)), mats["cloth_dark"])
        # Trouser cuff rim
        leg_pc.add(bm_lathe([
            (0.053, -0.765),
            (0.056, -0.752),
            (0.053, -0.738),
        ], segs=16, scale_xy=(0.95, 1.02)), mats["cloth_dark"])
        # Ankle skin hint
        leg_pc.add(bm_cyl((0.0, 0.0, -0.785), 0.039, 0.055, segs=12), mats["skin_warm"])
        # Clean sneaker (sole rests strictly at local z = -0.86 -> world z = 0.00!)
        # Outsole
        leg_pc.add(bm_box((0.0, 0.050, -0.846), (0.098, 0.242, 0.028), bevel=0.010, bevel_segs=2), mats["sneaker_sole"])
        # Upper heel & collar
        leg_pc.add(bm_box((0.0, 0.012, -0.812), (0.090, 0.145, 0.062), bevel=0.018, bevel_segs=2), mats["sneaker_white"])
        # Rounded toe vamp
        leg_pc.add(bm_sphere((0.0, 0.112, -0.818), (0.047, 0.062, 0.028), u_segs=14, v_segs=10), mats["sneaker_white"])
        # Navy accent stripe on sides of sneaker
        for sx in (-1.0, 1.0):
            leg_pc.add(bm_box((sx * 0.045, 0.035, -0.814), (0.008, 0.088, 0.016), rot_euler=(-0.18, 0.0, 0.0), bevel=0.002), mats["ub_navy"])
        # Tongue / lace patch
        leg_pc.add(bm_box((0.0, 0.060, -0.790), (0.050, 0.072, 0.020), rot_euler=(0.38, 0.0, 0.0), bevel=0.006), mats["ub_navy"])

        leg_pc.join_as(f"Leg_{suffix}", parent=hips, location=(side_sign * 0.095, 0.0, -0.02))

    # --- Torso: Iconic Jas Almamater UB (pivot at Hips local (0,0,0.04) -> world z = 0.92) ---
    torso_pc = PartCollector(col)
    # Main tailored navy jacket shell (slightly flared below waist, clean sloped shoulders)
    torso_pc.add(bm_lathe([
        (0.162, -0.115),
        (0.154, -0.040),
        (0.148, 0.060),
        (0.166, 0.210),
        (0.184, 0.360),
        (0.188, 0.432),
        (0.140, 0.476),
        (0.072, 0.495),
    ], segs=24, scale_xy=(1.14, 0.76)), mats["ub_navy"])

    # Clean tailored shirt V-opening inset flush on upper chest (+Y side)
    # Trapezoid white dress shirt panel tapering cleanly down to top button
    shirt_pts_xz = [
        (-0.064, 0.492),
        (0.064, 0.492),
        (0.022, 0.255),
        (-0.022, 0.255),
    ]
    bm_shirt = bm_prism_2d(shirt_pts_xz, -0.010, 0.012)
    bmesh.ops.transform(
        bm_shirt,
        matrix=Matrix.Translation(Vector((0.0, 0.140, 0.0))) @ Euler((math.radians(90), 0.0, 0.0), "XYZ").to_matrix().to_4x4(),
        verts=bm_shirt.verts,
    )
    # Follow slight chest slope backward near neck
    for v in bm_shirt.verts:
        t = (v.co.z - 0.255) / (0.492 - 0.255)
        v.co.y += (1.0 - t) * (-0.012) + math.sin(t * math.pi) * 0.008
    torso_pc.add(bm_shirt, mats["cloth_white"], smooth=False, sharp_angle_deg=None)

    # Crisp white dress shirt collar around neck
    torso_pc.add(bm_lathe([
        (0.068, 0.476),
        (0.070, 0.514),
        (0.064, 0.524),
    ], segs=18, scale_xy=(1.02, 0.96)), mats["cloth_white"])

    # Neat centered navy tie sitting cleanly flush on white shirt V
    torso_pc.add(bm_box((0.0, 0.151, 0.454), (0.024, 0.010, 0.026), bevel=0.004), mats["ub_navy_trim"])
    torso_pc.add(bm_box((0.0, 0.149, 0.360), (0.022, 0.008, 0.175), rot_euler=(-0.03, 0.0, 0.0), bevel=0.003), mats["ub_navy_trim"])

    # Raised tailored jacket collar wrapping back and sides of neck
    torso_pc.add(bm_lathe([
        (0.078, 0.476),
        (0.083, 0.518),
        (0.074, 0.526),
    ], segs=18, scale_xy=(1.04, 1.00), theta_start=math.radians(118), theta_end=math.radians(422)), mats["ub_navy_trim"])

    # Sculpted FLUSH notched blazer lapels hugging the chest V-opening tightly
    for sx in (-1.0, 1.0):
        # Main lower lapel wedge hugging chest from collar down to top button
        lapel_xz = [
            (sx * 0.060, 0.488),
            (sx * 0.096, 0.440),
            (sx * 0.066, 0.340),
            (sx * 0.020, 0.250),
            (sx * 0.022, 0.285),
            (sx * 0.056, 0.415),
        ]
        if sx < 0:
            lapel_xz = list(reversed(lapel_xz))
        bm_lap = bm_prism_2d(lapel_xz, -0.008, 0.008)
        bmesh.ops.transform(
            bm_lap,
            matrix=Matrix.Translation(Vector((0.0, 0.132, 0.0))) @ Euler((math.radians(90), 0.0, 0.0), "XYZ").to_matrix().to_4x4(),
            verts=bm_lap.verts,
        )
        # Gently wrap lapel x-outer edge backward around torso curvature
        for v in bm_lap.verts:
            ax = abs(v.co.x)
            t = max(0.0, min(1.0, (v.co.z - 0.250) / 0.238))
            v.co.y += (1.0 - t) * (-0.006) + math.sin(t * math.pi) * 0.007 - (ax * ax) * 1.4
        torso_pc.add(bm_lap, mats["ub_navy_trim"], smooth=True, sharp_angle_deg=35.0)

    # Front gold almamater buttons (3 crisp buttons below V-opening)
    for bz, by in [(0.228, 0.131), (0.145, 0.123), (0.062, 0.118)]:
        torso_pc.add(bm_cyl((0.0, by, bz), 0.010, 0.009, segs=12, axis="Y"), mats["ub_gold"])

    # Clean hip pocket flaps sitting flush on lower front jacket
    for sx in (-1.0, 1.0):
        torso_pc.add(bm_box((sx * 0.110, 0.114, 0.048), (0.078, 0.014, 0.022), bevel=0.004), mats["ub_navy_trim"])

    # Exact 16-point pentagon-shield contour cropping out the RGB checkerboard background of logo-ub.png
    UB_LOGO_UV_CONTOUR = [
        (0.8398, 0.5000), (0.8158, 0.3692), (0.7569, 0.2431), (0.6390, 0.1644),
        (0.5000, 0.1523), (0.3602, 0.1626), (0.2445, 0.2445), (0.1860, 0.3699),
        (0.1562, 0.5000), (0.1788, 0.6330), (0.2735, 0.7265), (0.3774, 0.7959),
        (0.5000, 0.8496), (0.6226, 0.7959), (0.7279, 0.7279), (0.8248, 0.6345),
    ]

    def make_cropped_ub_logo_emblem(name: str, width: float, height: float, location, rot_x, rot_z, col, mat):
        """Create a pentagon-shield UV-mapped UB logo emblem with ZERO checkerboard corners."""
        # Shrink slightly (0.955) toward center so zero light-grey border pixels peek out
        uvs = [(0.5 + (u - 0.5) * 0.955, 0.5 + (v - 0.5) * 0.955) for (u, v) in UB_LOGO_UV_CONTOUR]
        bm = bmesh.new()
        uv_layer = bm.loops.layers.uv.new("UVMap")
        c_v = bm.verts.new((0.0, 0.0, 0.0))
        ring = [bm.verts.new(((u - 0.5) / 0.345 * width * 0.5, (v - 0.5) / 0.350 * height * 0.5, 0.0)) for (u, v) in uvs]
        n = len(ring)
        for i in range(n):
            j = (i + 1) % n
            f = bm.faces.new((c_v, ring[j], ring[i]))
            for loop in f.loops:
                if loop.vert == c_v:
                    loop[uv_layer].uv = (0.5, 0.5)
                elif loop.vert == ring[j]:
                    loop[uv_layer].uv = uvs[j]
                else:
                    loop[uv_layer].uv = uvs[i]
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        bm.free()
        obj = bpy.data.objects.new(name, mesh)
        obj.data.materials.append(mat)
        obj.location = Vector(location)
        obj.rotation_euler = (rot_x, 0.0, rot_z)
        col.objects.link(obj)
        return obj

    # Iconic official UB Logo Emblem on LEFT chest (-X, +Y side when looking forward +Y)
    badge_center = (-0.110, 0.130, 0.365)
    # Subtle thin gold pentagon backing rim matching crest silhouette (zero round edge sticking out!)
    bm_rim = bmesh.new()
    rim_pts = [((u - 0.5) / 0.345 * 0.0365, (v - 0.5) / 0.350 * 0.0365) for (u, v) in UB_LOGO_UV_CONTOUR]
    bm_bot = [bm_rim.verts.new((x, y, -0.003)) for (x, y) in rim_pts]
    bm_top = [bm_rim.verts.new((x, y, 0.003)) for (x, y) in rim_pts]
    for i in range(len(rim_pts)):
        j = (i + 1) % len(rim_pts)
        bm_rim.faces.new((bm_bot[i], bm_bot[j], bm_top[j], bm_top[i]))
    bm_rim.faces.new(list(reversed(bm_bot)))
    bm_rim.faces.new(bm_top)
    bmesh.ops.transform(
        bm_rim,
        matrix=Matrix.Translation(Vector(badge_center)) @ Euler((math.radians(96), 0.0, math.pi + math.radians(16)), "XYZ").to_matrix().to_4x4(),
        verts=bm_rim.verts,
    )
    torso_pc.add(bm_rim, mats["ub_gold"], sharp_angle_deg=35.0)

    # Small subtle UB gold lapel pin on right collar? Keep clean left chest iconic.
    torso = torso_pc.join_as("Torso", parent=hips, location=(0.0, 0.0, 0.04))

    # Load material via helper once, then create crisp cropped pentagon UB logo quad child of Torso
    tmp_logo = make_ub_logo_emblem("_tmp_logo", width=0.01, height=0.01, collection=col)
    ub_logo_mat = tmp_logo.data.materials[0]
    bpy.data.objects.remove(tmp_logo, do_unlink=True)

    chest_logo = make_cropped_ub_logo_emblem(
        "UB_Logo_Chest",
        width=0.068,
        height=0.068,
        location=(-0.111, 0.1355, 0.3655),
        rot_x=math.radians(96),
        rot_z=math.pi + math.radians(16),
        col=col,
        mat=ub_logo_mat,
    )
    chest_logo.parent = torso

    # --- Backpack (child of Torso, snug on -Y back) ---
    bp_pc = PartCollector(col)
    # Main compartment
    bp_pc.add(bm_box((0.0, -0.068, 0.0), (0.285, 0.140, 0.390), bevel=0.042, bevel_segs=3), mats["backpack_grey"])
    # Front zippered outer pocket
    bp_pc.add(bm_box((0.0, -0.142, -0.055), (0.228, 0.048, 0.215), bevel=0.018, bevel_segs=2), mats["ub_dark_grey"])
    # Subtle navy/gold campus patch on backpack
    bp_pc.add(bm_box((0.0, -0.168, 0.018), (0.068, 0.008, 0.036), bevel=0.003), mats["ub_navy"])
    bp_pc.add(bm_box((0.0, -0.172, 0.018), (0.050, 0.004, 0.010), bevel=0.001), mats["ub_gold"])
    # Top carry handle loop
    bp_pc.add(bm_swept_tube([
        (-0.045, -0.045, 0.185),
        (-0.038, -0.045, 0.225),
        (0.038, -0.045, 0.225),
        (0.045, -0.045, 0.185),
    ], 0.010, segs=8), mats["beam_black"])
    # Shoulder straps wrapping cleanly over shoulders
    for sx in (-1.0, 1.0):
        bp_pc.add(bm_swept_tube([
            (sx * 0.105, -0.015, 0.165),
            (sx * 0.118, 0.080, 0.185),
            (sx * 0.128, 0.175, 0.065),
            (sx * 0.124, 0.125, -0.135),
            (sx * 0.108, -0.010, -0.155),
        ], 0.019, segs=8), mats["ub_dark_grey"])
    bp_pc.join_as("Backpack", parent=torso, location=(0.0, -0.128, 0.285))

    # --- Arms (pivots at Torso local (±0.206, 0.0, 0.432) -> world z = 1.352) ---
    for side_sign, suffix in [(-1.0, "L"), (1.0, "R")]:
        arm_pc = PartCollector(col)
        # Smooth rounded deltoid shoulder cap blending cleanly into torso shoulder
        arm_pc.add(bm_sphere((0.0, 0.0, 0.0), (0.056, 0.062, 0.056), u_segs=16, v_segs=12), mats["ub_navy"])
        # Upper jacket sleeve
        arm_pc.add(bm_lathe([
            (0.044, -0.255),
            (0.050, -0.120),
            (0.055, -0.010),
            (0.048, 0.018),
        ], segs=16), mats["ub_navy"])
        # Elbow bend
        arm_pc.add(bm_sphere((0.0, 0.0, -0.255), 0.044, u_segs=12, v_segs=10), mats["ub_navy"])
        # Forearm jacket sleeve extending cleanly to wrist cuff
        arm_pc.add(bm_lathe([
            (0.037, -0.490),
            (0.041, -0.370),
            (0.044, -0.255),
        ], segs=16), mats["ub_navy"])
        # Tiny white shirt cuff peeking out
        arm_pc.add(bm_cyl((0.0, 0.0, -0.498), 0.034, 0.024, segs=12), mats["cloth_white"])
        # Small gold cuff buttons on outside edge
        for bz in (-0.472, -0.456):
            arm_pc.add(bm_sphere((side_sign * 0.037, -0.008, bz), 0.0055, u_segs=8, v_segs=6), mats["ub_gold"])
        # Wrist skin
        arm_pc.add(bm_cyl((0.0, 0.0, -0.520), 0.028, 0.035, segs=12), mats["skin_warm"])
        # Stylized hand (palm + thumb + fingers block)
        arm_pc.add(bm_box((0.0, 0.004, -0.565), (0.036, 0.064, 0.078), bevel=0.012, bevel_segs=2), mats["skin_warm"])
        # Thumb pointing slightly forward (+Y)
        arm_pc.add(bm_tube((0.0, 0.030, -0.545), (-side_sign * 0.006, 0.056, -0.576), 0.011, 0.009, segs=8), mats["skin_warm"])
        # Slightly curled fingertips
        arm_pc.add(bm_box((0.0, 0.004, -0.608), (0.032, 0.056, 0.030), bevel=0.010, bevel_segs=2), mats["skin_warm"])

        arm_pc.join_as(f"Arm_{suffix}", parent=torso, location=(side_sign * 0.206, 0.0, 0.432))

    # --- Head (pivot at Torso local (0, 0.01, 0.56) -> world z = 1.48) ---
    head_pc = PartCollector(col)
    # Neck
    head_pc.add(bm_cyl((0.0, -0.008, -0.015), 0.048, 0.095, segs=14), mats["skin_warm"])
    # Sculpted oval cranium + jaw (center z = 0.115 -> world top 1.48 + 0.115 + 0.112 = 1.707)
    head_pc.add(bm_sphere((0.0, 0.002, 0.115), (0.096, 0.104, 0.115), u_segs=20, v_segs=16), mats["skin_warm"])
    # Soft ears
    for sx in (-1.0, 1.0):
        head_pc.add(bm_sphere((sx * 0.095, -0.005, 0.106), (0.015, 0.022, 0.028), u_segs=10, v_segs=8), mats["skin_warm"])
    # Subtle stylized nose
    head_pc.add(bm_sphere((0.0, 0.105, 0.098), (0.014, 0.022, 0.017), u_segs=10, v_segs=8), mats["skin_warm"])
    # Friendly stylized eyes + tiny sclera rim + dark brows
    for sx in (-1.0, 1.0):
        head_pc.add(bm_sphere((sx * 0.036, 0.095, 0.122), (0.013, 0.008, 0.013), u_segs=10, v_segs=8), mats["eye_white"])
        head_pc.add(bm_sphere((sx * 0.036, 0.100, 0.122), (0.009, 0.006, 0.010), u_segs=10, v_segs=8), mats["eye_dark"])
        head_pc.add(bm_box((sx * 0.037, 0.097, 0.145), (0.032, 0.009, 0.008), rot_euler=(0.0, sx * -0.08, 0.0), bevel=0.003), mats["hair_dark"])
    # Subtle warm smile bar
    head_pc.add(bm_box((0.0, 0.096, 0.064), (0.034, 0.008, 0.007), bevel=0.003), mats["lips_warm"])

    # Neat dark stylized Indonesian student hair (full cap + slight swept quiff)
    head_pc.add(bm_sphere((0.0, -0.012, 0.142), (0.101, 0.108, 0.095), u_segs=20, v_segs=14), mats["hair_dark"])
    # Swept fringe across forehead
    head_pc.add(bm_box((-0.010, 0.068, 0.192), (0.125, 0.072, 0.044), rot_euler=(0.24, -0.10, 0.08), bevel=0.018, bevel_segs=2), mats["hair_dark"])
    head_pc.add(bm_sphere((0.025, 0.062, 0.210), (0.070, 0.056, 0.032), u_segs=14, v_segs=10), mats["hair_dark"])
    # Sideburns / tapered back hair
    for sx in (-1.0, 1.0):
        head_pc.add(bm_box((sx * 0.089, 0.018, 0.122), (0.024, 0.048, 0.068), bevel=0.010), mats["hair_dark"])
    head_pc.add(bm_sphere((0.0, -0.078, 0.095), (0.078, 0.044, 0.064), u_segs=14, v_segs=10), mats["hair_dark"])

    head = head_pc.join_as("Head", parent=torso, location=(0.0, 0.01, 0.56))

    # --- Helmet_BeamPurple (sibling under Torso, open-face fit keeping eyes & face visible!) ---
    hb_pc = PartCollector(col)
    # Open-face glossy Beam Purple dome shell enclosing ALL hair cleanly above eyebrows
    hb_pc.add(bm_sphere((0.0, -0.002, 0.194), (0.132, 0.144, 0.114), u_segs=22, v_segs=14), mats["beam_purple"])
    # Ear/cheek side shells framing face neatly
    for sx in (-1.0, 1.0):
        hb_pc.add(bm_sphere((sx * 0.108, -0.016, 0.132), (0.030, 0.064, 0.068), u_segs=12, v_segs=10), mats["beam_purple"])
    # Bottom black rubber edge trim ring cleanly along brow lip
    bm_trim = bm_lathe([
        (0.125, 0.0),
        (0.131, 0.010),
        (0.125, 0.018),
    ], segs=22, scale_xy=(1.01, 1.08))
    bmesh.ops.transform(
        bm_trim,
        matrix=Matrix.Translation(Vector((0.0, -0.004, 0.168))) @ Euler((math.radians(-10), 0.0, 0.0), "XYZ").to_matrix().to_4x4(),
        verts=bm_trim.verts,
    )
    hb_pc.add(bm_trim, mats["beam_black"])
    # Cute signature Beam visor brim flush on forehead lip
    hb_pc.add(bm_box((0.0, 0.142, 0.176), (0.158, 0.056, 0.013), rot_euler=(-0.10, 0.0, 0.0), bevel=0.005), mats["beam_black"])
    # Light purple racing stripe along crest
    hb_pc.add(bm_box((0.0, -0.004, 0.298), (0.044, 0.165, 0.016), rot_euler=(0.05, 0.0, 0.0), bevel=0.007), mats["beam_purple_light"])
    # Chin strap loops
    for sx in (-1.0, 1.0):
        hb_pc.add(bm_swept_tube([
            (sx * 0.108, -0.005, 0.102),
            (sx * 0.084, 0.028, 0.044),
            (sx * 0.030, 0.050, 0.016),
        ], 0.008, segs=6), mats["beam_black"])
    hb_pc.join_as("Helmet_BeamPurple", parent=torso, location=(0.0, 0.01, 0.56))

    # --- Helmet_Black (motorcycle helmet with dark visor, sibling under Torso) ---
    hm_pc = PartCollector(col)
    hm_pc.add(bm_sphere((0.0, -0.012, 0.158), (0.134, 0.146, 0.124), u_segs=22, v_segs=14), mats["helmet_black"])
    # Lower jaw guard wrap
    hm_pc.add(bm_lathe([
        (0.116, 0.068),
        (0.134, 0.104),
        (0.136, 0.144),
    ], segs=22, scale_xy=(0.98, 1.08), center=(0.0, -0.008, 0.0)), mats["helmet_black"])
    # Dark tinted panoramic visor curved cleanly across front face (+Y -> theta around +90 deg)
    hm_pc.add(bm_lathe([
        (0.133, 0.112),
        (0.142, 0.148),
        (0.134, 0.184),
    ], segs=20, scale_xy=(1.00, 1.10), center=(0.0, -0.006, 0.0), theta_start=math.radians(24), theta_end=math.radians(156)), mats["visor_tinted"])
    # Subtle rear spoiler fin + UB gold accent stripe
    hm_pc.add(bm_box((0.0, -0.150, 0.184), (0.110, 0.052, 0.022), rot_euler=(0.35, 0.0, 0.0), bevel=0.008), mats["ub_navy"])
    hm_pc.add(bm_box((0.0, -0.012, 0.278), (0.026, 0.165, 0.014), bevel=0.006), mats["ub_gold"])
    hm_pc.join_as("Helmet_Black", parent=torso, location=(0.0, 0.01, 0.56))

    return root


# ---------------------------------------------------------------------------
# Wheel helper shared across Beam Rover / Bicycle / Motorcycle
# ---------------------------------------------------------------------------
def _build_spoked_wheel(pc: PartCollector, outer_r: float, tire_minor_r: float, rim_mat, tire_mat, spoke_mat, hub_mat, num_spokes: int = 10, hub_radius: float = 0.048, hub_width: float = 0.070, brake_disc: bool = True, spoke_r: float = 0.0038):
    major_r = outer_r - tire_minor_r
    # Tire (lowest point strictly at local z = -outer_r)
    pc.add(bm_torus((0.0, 0.0, 0.0), major_r, tire_minor_r, major_segs=32, minor_segs=12, axis="X"), tire_mat)
    # Alloy rim band
    rim_r = major_r - tire_minor_r * 0.65
    pc.add(bm_torus((0.0, 0.0, 0.0), rim_r, tire_minor_r * 0.36, major_segs=28, minor_segs=10, axis="X"), rim_mat)
    # Central hub / motor drum
    pc.add(bm_cyl((0.0, 0.0, 0.0), hub_radius, hub_width, segs=18, axis="X"), hub_mat)
    # Axle end caps
    pc.add(bm_cyl((0.0, 0.0, 0.0), 0.012, hub_width + 0.042, segs=10, axis="X"), spoke_mat)
    # Radial spokes
    for i in range(num_spokes):
        ang = (2.0 * math.pi * i) / num_spokes
        sx = (hub_width * 0.30) * (1.0 if i % 2 == 0 else -1.0)
        p0 = (sx, math.cos(ang) * hub_radius * 0.85, math.sin(ang) * hub_radius * 0.85)
        p1 = (0.0, math.cos(ang + 0.08) * rim_r, math.sin(ang + 0.08) * rim_r)
        pc.add(bm_tube(p0, p1, spoke_r, segs=6), spoke_mat)
    if brake_disc:
        disc_r = min(outer_r * 0.28, 0.088)
        pc.add(bm_cyl((-hub_width * 0.56, 0.0, 0.0), disc_r, 0.005, segs=18, axis="X"), spoke_mat)


# ---------------------------------------------------------------------------
# 2. BEAM UB — Beam Rover (ub-beam-rover.glb)
# ---------------------------------------------------------------------------
def build_beam_rover(mats, col):
    root = make_empty("BeamRover_Root", col, location=(0.0, 0.0, 0.0))

    wheel_r = 0.33
    rear_y = -0.51
    front_y = 0.51

    # --- Wheels (direct children of BeamRover_Root) ---
    wf_pc = PartCollector(col)
    _build_spoked_wheel(wf_pc, outer_r=wheel_r, tire_minor_r=0.042, rim_mat=mats["alloy_dark"], tire_mat=mats["rubber_tire"], spoke_mat=mats["chrome_metal"], hub_mat=mats["beam_black"], num_spokes=10, hub_radius=0.036, hub_width=0.072, brake_disc=True)
    wf_pc.join_as("Wheel_Front", parent=root, location=(0.0, front_y, wheel_r))

    wr_pc = PartCollector(col)
    # Chunky matte-black brushless rear hub motor drum
    _build_spoked_wheel(wr_pc, outer_r=wheel_r, tire_minor_r=0.042, rim_mat=mats["alloy_dark"], tire_mat=mats["rubber_tire"], spoke_mat=mats["chrome_metal"], hub_mat=mats["beam_black"], num_spokes=10, hub_radius=0.095, hub_width=0.088, brake_disc=True)
    wr_pc.join_as("Wheel_Rear", parent=root, location=(0.0, rear_y, wheel_r))

    # --- Frame, Battery Deck, Basket, Saddle, Rack, Kickstand ---
    fr_pc = PartCollector(col)
    # Head tube (authentic Beam purple)
    fr_pc.add(bm_tube((0.0, 0.38, 0.64), (0.0, 0.32, 0.86), 0.036, segs=14), mats["beam_purple"])
    # Heavy step-through down tube curving into battery deck
    fr_pc.add(bm_swept_tube([
        (0.0, 0.36, 0.68),
        (0.0, 0.30, 0.44),
        (0.0, 0.22, 0.27),
        (0.0, -0.22, 0.27),
    ], [0.036, 0.040, 0.042, 0.040], segs=12), mats["beam_purple"])

    # Wide flat step-through battery footrest deck
    fr_pc.add(bm_box((0.0, 0.04, 0.255), (0.295, 0.470, 0.076), bevel=0.018, bevel_segs=2), mats["beam_purple"])
    # Anti-slip matte black top grip pad
    fr_pc.add(bm_box((0.0, 0.04, 0.297), (0.268, 0.438, 0.016), bevel=0.005), mats["beam_black"])
    # Light purple side trim + glowing battery indicator bar + crisp white 3D "BEAM" lettering
    for sx in (-1.0, 1.0):
        fr_pc.add(bm_box((sx * 0.149, 0.04, 0.255), (0.010, 0.390, 0.022), bevel=0.004), mats["beam_purple_light"])
        fr_pc.add(bm_box((sx * 0.153, 0.12, 0.255), (0.006, 0.064, 0.010), bevel=0.002), mats["indicator_green"])
        add_baked_text(
            fr_pc,
            f"BeamDeckText_{'R' if sx > 0 else 'L'}",
            "BEAM",
            size=0.042,
            depth=0.008,
            mat=mats["sign_white_3d"],
            location=(sx * 0.156, -0.04, 0.255),
            rot_z=math.pi * 0.5 if sx > 0 else -math.pi * 0.5,
            resolution_u=2,
        )

    # Seat tube rising cleanly behind step-through deck
    fr_pc.add(bm_tube((0.0, -0.18, 0.28), (0.0, -0.26, 0.66), 0.032, segs=14), mats["beam_purple"])
    # Seatpost purple collar + chrome seatpost
    fr_pc.add(bm_cyl((0.0, -0.26, 0.665), 0.036, 0.034, segs=14), mats["beam_purple_light"])
    fr_pc.add(bm_tube((0.0, -0.26, 0.66), (0.0, -0.275, 0.775), 0.018, segs=12), mats["chrome_metal"])

    # Wide comfortable black cruiser saddle (top z ~ 0.80, centered ~ y = -0.28)
    fr_pc.add(bm_box((0.0, -0.295, 0.785), (0.245, 0.235, 0.058), bevel=0.024, bevel_segs=3), mats["seat_leather"])
    fr_pc.add(bm_box((0.0, -0.175, 0.788), (0.095, 0.145, 0.050), bevel=0.020, bevel_segs=2), mats["seat_leather"])

    # Rear stays connecting frame to rear axle
    for sx in (-1.0, 1.0):
        # Chain stays
        fr_pc.add(bm_tube((sx * 0.060, -0.18, 0.26), (sx * 0.072, rear_y, wheel_r), 0.018, 0.015, segs=10), mats["beam_purple"])
        # Seat stays
        fr_pc.add(bm_tube((sx * 0.030, -0.24, 0.60), (sx * 0.072, rear_y, wheel_r + 0.02), 0.016, 0.014, segs=10), mats["beam_purple"])
        # Front fork blades connecting lower head tube to front axle
        fr_pc.add(bm_tube((sx * 0.052, 0.375, 0.65), (sx * 0.064, front_y, wheel_r), 0.020, 0.016, segs=10), mats["beam_purple"])
        fr_pc.add(bm_cyl((sx * 0.058, 0.44, 0.49), 0.024, 0.07, segs=10, rot_euler=(-0.40, 0.0, 0.0)), mats["beam_black"])
    # Fork crown bridge
    fr_pc.add(bm_box((0.0, 0.382, 0.648), (0.135, 0.050, 0.036), bevel=0.010), mats["beam_black"])

    # Rear & Front curved fenders
    fr_pc.add(bm_arc_ribbon((0.0, rear_y, wheel_r), wheel_r + 0.022, 0.105, 0.010, 45.0, 175.0, segs=18), mats["beam_black"])
    fr_pc.add(bm_arc_ribbon((0.0, front_y, wheel_r), wheel_r + 0.022, 0.102, 0.010, 22.0, 132.0, segs=16), mats["beam_black"])

    # Rear compact utility rack + bright red taillight
    for sx in (-1.0, 1.0):
        fr_pc.add(bm_tube((sx * 0.078, -0.28, 0.61), (sx * 0.088, -0.68, 0.695), 0.011, segs=8), mats["beam_black"])
        fr_pc.add(bm_tube((sx * 0.074, rear_y, wheel_r + 0.04), (sx * 0.086, -0.66, 0.695), 0.009, segs=8), mats["beam_black"])
    fr_pc.add(bm_box((0.0, -0.57, 0.700), (0.195, 0.280, 0.020), bevel=0.006), mats["beam_black"])
    # Taillight glow bar on rear edge
    fr_pc.add(bm_box((0.0, -0.714, 0.696), (0.115, 0.022, 0.032), bevel=0.006), mats["taillight_glow"])
    # Subtle rear purple fender plate
    fr_pc.add(bm_box((0.0, -0.785, 0.560), (0.095, 0.012, 0.080), rot_euler=(-0.38, 0.0, 0.0), bevel=0.003), mats["beam_purple"])

    # Signature FRONT WIRE/SLATTED CARGO BASKET (mounted solidly ahead of head tube)
    bx_y0, bx_y1 = 0.44, 0.72
    bz0, bz1 = 0.69, 0.90
    bw_bot, bw_top = 0.30, 0.35
    # Support struts from head tube
    for sx in (-1.0, 1.0):
        fr_pc.add(bm_tube((sx * 0.036, 0.365, 0.70), (sx * 0.11, 0.50, bz0), 0.011, segs=8), mats["beam_black"])
        fr_pc.add(bm_tube((sx * 0.036, 0.34, 0.80), (sx * 0.13, bx_y0 + 0.01, bz1 - 0.04), 0.010, segs=8), mats["beam_black"])
    # Basket bottom slatted tray
    fr_pc.add(bm_box((0.0, (bx_y0 + bx_y1) * 0.5, bz0), (bw_bot, bx_y1 - bx_y0, 0.014), bevel=0.004), mats["beam_black"])
    # Top and mid tubular perimeter wire rings
    for rz, rw, rr in [(bz1, bw_top, 0.010), (bz0 + 0.085, (bw_bot + bw_top) * 0.5, 0.0065), (bz0 + 0.145, bw_top * 0.97, 0.0065)]:
        hw = rw * 0.5
        fr_pc.add(bm_swept_tube([
            (-hw, bx_y0, rz),
            (hw, bx_y0, rz),
            (hw, bx_y1 + 0.015, rz),
            (-hw, bx_y1 + 0.015, rz),
            (-hw, bx_y0, rz),
        ], rr, segs=8, cap_ends=False), mats["beam_black"])
    # Vertical corner and side bars
    for sx in (-1.0, 1.0):
        for t in (0.0, 0.33, 0.67, 1.0):
            yy0 = bx_y0 + (bx_y1 - bx_y0) * t
            yy1 = bx_y0 + (bx_y1 + 0.015 - bx_y0) * t
            fr_pc.add(bm_tube((sx * bw_bot * 0.5, yy0, bz0), (sx * bw_top * 0.5, yy1, bz1), 0.006, segs=6), mats["beam_black"])
    for t in (-0.33, 0.0, 0.33):
        fr_pc.add(bm_tube((t * bw_bot, bx_y1, bz0), (t * bw_top, bx_y1 + 0.015, bz1), 0.006, segs=6), mats["beam_black"])
        fr_pc.add(bm_tube((t * bw_bot, bx_y0, bz0), (t * bw_top, bx_y0, bz1), 0.006, segs=6), mats["beam_black"])
    # Purple BEAM front brand plate on basket with crisp white 3D "BEAM" lettering
    fr_pc.add(bm_box((0.0, bx_y1 + 0.018, (bz0 + bz1) * 0.5 + 0.02), (0.195, 0.010, 0.072), bevel=0.003), mats["beam_purple"])
    add_baked_text(
        fr_pc,
        "BeamBasketText",
        "BEAM",
        size=0.044,
        depth=0.009,
        mat=mats["sign_white_3d"],
        location=(0.0, bx_y1 + 0.025, (bz0 + bz1) * 0.5 + 0.02),
        rot_z=math.pi,
        resolution_u=2,
    )

    # Retracted twin kickstand under center deck
    for sx in (-1.0, 1.0):
        fr_pc.add(bm_tube((sx * 0.075, -0.06, 0.22), (sx * 0.095, -0.24, 0.14), 0.009, segs=6), mats["beam_black"])

    fr_pc.join_as("Frame", parent=root, location=(0.0, 0.0, 0.0))

    # --- Crank_Pedals (pivot at bottom bracket (0, -0.10, 0.29)) ---
    cp_pc = PartCollector(col)
    cp_pc.add(bm_cyl((0.0, 0.0, 0.0), 0.028, 0.130, segs=12, axis="X"), mats["beam_black"])
    cp_pc.add(bm_cyl((0.056, 0.0, 0.0), 0.088, 0.012, segs=22, axis="X"), mats["beam_black"])
    cp_pc.add(bm_cyl((0.062, 0.0, 0.0), 0.066, 0.006, segs=18, axis="X"), mats["beam_purple"])
    for sx, pz in [(-1.0, -0.145), (1.0, 0.145)]:
        cp_pc.add(bm_tube((sx * 0.068, 0.0, 0.0), (sx * 0.076, 0.0, pz), 0.012, 0.010, segs=8), mats["chrome_metal"])
        # Platform pedal
        cp_pc.add(bm_box((sx * 0.125, 0.0, pz), (0.092, 0.078, 0.022), bevel=0.005), mats["beam_black"])
        cp_pc.add(bm_box((sx * 0.125, 0.041, pz), (0.055, 0.005, 0.010), bevel=0.001), mats["reflector_orange"])
    cp_pc.join_as("Crank_Pedals", parent=root, location=(0.0, -0.10, 0.29))

    # --- Handlebar (pivot at steering head top (0, 0.32, 0.86)) ---
    hb_pc = PartCollector(col)
    # Stem riser
    hb_pc.add(bm_tube((0.0, 0.0, -0.02), (0.0, -0.045, 0.165), 0.022, 0.020, segs=12), mats["beam_black"])
    # Handlebar swept cruiser tube (top height ~ 0.86 + 0.19 = 1.05m!)
    hb_pc.add(bm_swept_tube([
        (-0.31, -0.115, 0.195),
        (-0.22, -0.075, 0.195),
        (-0.10, -0.045, 0.172),
        (0.0, -0.045, 0.168),
        (0.10, -0.045, 0.172),
        (0.22, -0.075, 0.195),
        (0.31, -0.115, 0.195),
    ], 0.015, segs=10), mats["beam_black"])
    # Ergonomic matte-black grips + purple end plugs + brake levers
    for sx in (-1.0, 1.0):
        hb_pc.add(bm_tube((sx * 0.20, -0.070, 0.192), (sx * 0.315, -0.118, 0.195), 0.021, segs=12), mats["rubber_tire"])
        hb_pc.add(bm_sphere((sx * 0.320, -0.120, 0.195), 0.021, u_segs=10, v_segs=8), mats["beam_purple_light"])
        hb_pc.add(bm_tube((sx * 0.20, -0.055, 0.185), (sx * 0.275, -0.015, 0.176), 0.008, segs=6), mats["chrome_metal"])

    # Signature Purple IoT QR Dashboard Console mounted on handlebar center
    hb_pc.add(bm_box((0.0, -0.032, 0.205), (0.112, 0.078, 0.036), rot_euler=(-0.45, 0.0, 0.0), bevel=0.010), mats["beam_purple"])
    hb_pc.add(bm_box((0.0, -0.035, 0.222), (0.078, 0.052, 0.008), rot_euler=(-0.45, 0.0, 0.0), bevel=0.002), mats["qr_panel_white"])
    hb_pc.add(bm_box((0.0, -0.036, 0.225), (0.036, 0.034, 0.004), rot_euler=(-0.45, 0.0, 0.0)), mats["qr_code_dark"])
    # LED Headlight mounted forward on stem
    hb_pc.add(bm_cyl((0.0, 0.038, 0.065), 0.044, 0.068, segs=16, axis="Y"), mats["beam_black"])
    hb_pc.add(bm_cyl((0.0, 0.073, 0.065), 0.036, 0.010, segs=16, axis="Y"), mats["headlight_glow"])

    hb_pc.join_as("Handlebar", parent=root, location=(0.0, 0.32, 0.86))
    return root


# ---------------------------------------------------------------------------
# 3. Campus Bicycle (ub-bicycle.glb)
# ---------------------------------------------------------------------------
def build_bicycle(mats, col):
    root = make_empty("Bicycle_Root", col, location=(0.0, 0.0, 0.0))

    wheel_r = 0.34
    rear_y = -0.52
    front_y = 0.52

    wf_pc = PartCollector(col)
    _build_spoked_wheel(wf_pc, outer_r=wheel_r, tire_minor_r=0.025, rim_mat=mats["chrome_metal"], tire_mat=mats["rubber_tire"], spoke_mat=mats["chrome_metal"], hub_mat=mats["chrome_metal"], num_spokes=12, hub_radius=0.024, hub_width=0.064, brake_disc=False, spoke_r=0.0028)
    wf_pc.join_as("Wheel_Front", parent=root, location=(0.0, front_y, wheel_r))

    wr_pc = PartCollector(col)
    _build_spoked_wheel(wr_pc, outer_r=wheel_r, tire_minor_r=0.025, rim_mat=mats["chrome_metal"], tire_mat=mats["rubber_tire"], spoke_mat=mats["chrome_metal"], hub_mat=mats["alloy_dark"], num_spokes=12, hub_radius=0.034, hub_width=0.076, brake_disc=False, spoke_r=0.0028)
    wr_pc.join_as("Wheel_Rear", parent=root, location=(0.0, rear_y, wheel_r))

    fr_pc = PartCollector(col)
    bb = Vector((0.0, -0.06, 0.30))
    st_top = Vector((0.0, -0.22, 0.78))
    ht_bot = Vector((0.0, 0.36, 0.68))
    ht_top = Vector((0.0, 0.31, 0.85))
    # Diamond hybrid frame tubes (crisp metallic UB blue accent)
    fr_pc.add(bm_tube(bb, st_top, 0.020, segs=12), mats["ub_blue_accent"])
    fr_pc.add(bm_tube(bb, ht_bot, 0.022, segs=12), mats["ub_blue_accent"])
    fr_pc.add(bm_tube(st_top - Vector((0, 0, 0.03)), ht_top - Vector((0, 0, 0.02)), 0.018, segs=12), mats["ub_blue_accent"])
    fr_pc.add(bm_tube(ht_bot, ht_top, 0.023, segs=12), mats["ub_navy"])
    # Seatpost + gold collar + sporty saddle
    fr_pc.add(bm_cyl(st_top, 0.024, 0.028, segs=12), mats["ub_gold"])
    fr_pc.add(bm_tube(st_top, (0.0, -0.255, 0.89), 0.014, segs=10), mats["chrome_metal"])
    fr_pc.add(bm_box((0.0, -0.275, 0.90), (0.145, 0.250, 0.042), bevel=0.018, bevel_segs=2), mats["seat_leather"])
    fr_pc.add(bm_box((0.0, -0.175, 0.904), (0.060, 0.120, 0.034), bevel=0.014, bevel_segs=2), mats["seat_leather"])

    # Stays + front fork
    for sx in (-1.0, 1.0):
        fr_pc.add(bm_tube((sx * 0.032, -0.06, 0.30), (sx * 0.056, rear_y, wheel_r), 0.013, 0.011, segs=8), mats["ub_blue_accent"])
        fr_pc.add(bm_tube((sx * 0.024, -0.21, 0.74), (sx * 0.056, rear_y, wheel_r), 0.012, 0.010, segs=8), mats["ub_blue_accent"])
        fr_pc.add(bm_tube((sx * 0.032, 0.36, 0.68), (sx * 0.048, front_y, wheel_r), 0.015, 0.012, segs=8), mats["ub_navy"])
    # Slim fenders
    fr_pc.add(bm_arc_ribbon((0.0, rear_y, wheel_r), wheel_r + 0.016, 0.068, 0.008, 38.0, 175.0, segs=18), mats["chrome_metal"])
    fr_pc.add(bm_arc_ribbon((0.0, front_y, wheel_r), wheel_r + 0.016, 0.066, 0.008, 22.0, 132.0, segs=16), mats["chrome_metal"])
    # Compact rear rack + reflector
    for sx in (-1.0, 1.0):
        fr_pc.add(bm_tube((sx * 0.058, -0.23, 0.73), (sx * 0.068, -0.66, 0.73), 0.008, segs=6), mats["beam_black"])
        fr_pc.add(bm_tube((sx * 0.058, rear_y, wheel_r + 0.02), (sx * 0.068, -0.64, 0.73), 0.007, segs=6), mats["beam_black"])
    fr_pc.add(bm_box((0.0, -0.53, 0.735), (0.145, 0.280, 0.014), bevel=0.004), mats["beam_black"])
    fr_pc.add(bm_box((0.0, -0.675, 0.732), (0.065, 0.014, 0.024), bevel=0.004), mats["taillight_glow"])
    # Kickstand
    fr_pc.add(bm_tube((-0.04, -0.14, 0.28), (-0.075, -0.34, 0.14), 0.007, segs=6), mats["beam_black"])
    fr_pc.join_as("Frame", parent=root, location=(0.0, 0.0, 0.0))

    # --- Crank_Pedals ---
    cp_pc = PartCollector(col)
    cp_pc.add(bm_cyl((0.0, 0.0, 0.0), 0.024, 0.115, segs=12, axis="X"), mats["alloy_dark"])
    cp_pc.add(bm_cyl((0.048, 0.0, 0.0), 0.095, 0.008, segs=24, axis="X"), mats["chrome_metal"])
    for sx, pz in [(-1.0, -0.155), (1.0, 0.155)]:
        cp_pc.add(bm_tube((sx * 0.058, 0.0, 0.0), (sx * 0.066, 0.0, pz), 0.011, 0.009, segs=8), mats["chrome_metal"])
        cp_pc.add(bm_box((sx * 0.112, 0.0, pz), (0.088, 0.070, 0.020), bevel=0.004), mats["beam_black"])
    cp_pc.join_as("Crank_Pedals", parent=root, location=(0.0, -0.06, 0.30))

    # --- Handlebar ---
    hb_pc = PartCollector(col)
    hb_pc.add(bm_tube((0.0, 0.0, -0.02), (0.0, -0.025, 0.115), 0.018, segs=10), mats["chrome_metal"])
    hb_pc.add(bm_tube((0.0, -0.025, 0.115), (0.0, 0.035, 0.115), 0.018, segs=10), mats["beam_black"])
    hb_pc.add(bm_swept_tube([
        (-0.30, -0.015, 0.145),
        (-0.18, 0.015, 0.142),
        (-0.08, 0.035, 0.118),
        (0.0, 0.035, 0.118),
        (0.08, 0.035, 0.118),
        (0.18, 0.015, 0.142),
        (0.30, -0.015, 0.145),
    ], 0.013, segs=10), mats["chrome_metal"])
    for sx in (-1.0, 1.0):
        hb_pc.add(bm_tube((sx * 0.19, 0.012, 0.142), (sx * 0.305, -0.018, 0.145), 0.018, segs=10), mats["rubber_tire"])
        hb_pc.add(bm_tube((sx * 0.19, 0.028, 0.136), (sx * 0.255, 0.064, 0.128), 0.007, segs=6), mats["beam_black"])
    # Cute brass bike bell on right
    hb_pc.add(bm_sphere((0.14, 0.024, 0.160), (0.020, 0.020, 0.015), u_segs=12, v_segs=8), mats["ub_gold"])
    # Front LED light
    hb_pc.add(bm_cyl((0.0, 0.068, 0.095), 0.024, 0.056, segs=12, axis="Y"), mats["beam_black"])
    hb_pc.add(bm_cyl((0.0, 0.097, 0.095), 0.020, 0.008, segs=12, axis="Y"), mats["headlight_glow"])
    hb_pc.join_as("Handlebar", parent=root, location=(0.0, 0.31, 0.85))
    return root


# ---------------------------------------------------------------------------
# 4. Indonesian Commuter Scooter / Motor Matic (ub-motorcycle.glb)
# ---------------------------------------------------------------------------
def _build_scooter_wheel(pc: PartCollector, outer_r: float, rim_mat, tire_mat, brake_mat, width: float = 0.095):
    minor_r = 0.054
    minor_scale = (0.88, 0.92)
    major_r = outer_r - minor_r * minor_scale[0]
    pc.add(bm_torus((0.0, 0.0, 0.0), major_r, minor_r, major_segs=32, minor_segs=12, axis="X", minor_scale=minor_scale), tire_mat)
    rim_r = major_r - minor_r * 0.58
    pc.add(bm_torus((0.0, 0.0, 0.0), rim_r, 0.018, major_segs=26, minor_segs=8, axis="X"), rim_mat)
    pc.add(bm_cyl((0.0, 0.0, 0.0), 0.044, width, segs=16, axis="X"), rim_mat)
    for i in range(5):
        ang = 2.0 * math.pi * i / 5.0
        p0 = (0.0, math.cos(ang) * 0.036, math.sin(ang) * 0.036)
        p1 = (0.0, math.cos(ang + 0.14) * rim_r, math.sin(ang + 0.14) * rim_r)
        pc.add(bm_tube(p0, p1, 0.015, 0.012, segs=6), rim_mat)
    pc.add(bm_cyl((-width * 0.58, 0.0, 0.0), 0.092, 0.006, segs=20, axis="X"), brake_mat)


def build_motorcycle(mats, col):
    root = make_empty("Motorcycle_Root", col, location=(0.0, 0.0, 0.0))

    wheel_r = 0.24
    rear_y = -0.63
    front_y = 0.63

    wf_pc = PartCollector(col)
    _build_scooter_wheel(wf_pc, wheel_r, mats["alloy_dark"], mats["rubber_tire"], mats["chrome_metal"], width=0.088)
    wf_pc.join_as("Wheel_Front", parent=root, location=(0.0, front_y, wheel_r))

    wr_pc = PartCollector(col)
    _build_scooter_wheel(wr_pc, wheel_r, mats["alloy_dark"], mats["rubber_tire"], mats["chrome_metal"], width=0.105)
    wr_pc.join_as("Wheel_Rear", parent=root, location=(0.0, rear_y, wheel_r))

    body_pc = PartCollector(col)
    # Sculpted lower floorboard / chassis keel
    body_pc.add(bm_box((0.0, 0.02, 0.265), (0.375, 0.600, 0.125), bevel=0.038, bevel_segs=2), mats["ub_dark_grey"])
    # Flat textured step-through floorboard mat
    body_pc.add(bm_box((0.0, 0.08, 0.330), (0.330, 0.420, 0.016), bevel=0.006), mats["beam_black"])

    # Sculpted FRONT APRON / FAIRING (sleek modern matic silhouette)
    apron_profile = [
        (0.24, 0.30),
        (0.38, 0.28),
        (0.56, 0.48),
        (0.66, 0.72),
        (0.58, 0.90),
        (0.42, 0.94),
        (0.32, 0.84),
        (0.26, 0.56),
    ]
    bm_apron = bm_extrude_profile_x(apron_profile, -0.205, 0.205)
    bmesh.ops.bevel(bm_apron, geom=list(bm_apron.edges), offset=0.032, segments=2, profile=0.5, affect="EDGES", clamp_overlap=True)
    body_pc.add(bm_apron, mats["ub_navy"])

    # Inner dark charcoal leg shield panel
    body_pc.add(bm_box((0.0, 0.31, 0.60), (0.325, 0.095, 0.540), rot_euler=(-0.18, 0.0, 0.0), bevel=0.026), mats["ub_dark_grey"])

    # Sleek bright twin LED headlight strip + amber turn signals
    body_pc.add(bm_box((0.0, 0.655, 0.700), (0.255, 0.055, 0.068), rot_euler=(0.30, 0.0, 0.0), bevel=0.016), mats["headlight_glow"])
    for sx in (-1.0, 1.0):
        body_pc.add(bm_box((sx * 0.165, 0.625, 0.785), (0.064, 0.036, 0.028), rot_euler=(0.25, 0.0, sx * -0.28), bevel=0.008), mats["amber_signal"])
        # Subtle gold accent trim stripe on fairing side
        body_pc.add(bm_box((sx * 0.206, 0.495, 0.680), (0.010, 0.200, 0.020), rot_euler=(0.48, 0.0, 0.0), bevel=0.003), mats["ub_gold"])

    # Front fender above front tire
    body_pc.add(bm_arc_ribbon((0.0, front_y, wheel_r), wheel_r + 0.022, 0.145, 0.018, 22.0, 128.0, segs=16), mats["ub_navy"])
    # Telescopic front fork tubes
    for sx in (-1.0, 1.0):
        body_pc.add(bm_tube((sx * 0.092, 0.46, 0.60), (sx * 0.088, front_y, wheel_r), 0.022, 0.024, segs=12), mats["alloy_dark"])
        body_pc.add(bm_tube((sx * 0.092, 0.41, 0.74), (sx * 0.092, 0.46, 0.60), 0.016, segs=10), mats["chrome_metal"])

    # Sculpted rear under-seat body flowing cleanly to tail
    tail_profile = [
        (-0.14, 0.24),
        (-0.62, 0.36),
        (-0.84, 0.68),
        (-0.88, 0.80),
        (-0.56, 0.78),
        (-0.12, 0.71),
        (-0.12, 0.32),
    ]
    bm_tail = bm_extrude_profile_x(tail_profile, -0.215, 0.215)
    bmesh.ops.bevel(bm_tail, geom=list(bm_tail.edges), offset=0.036, segments=2, profile=0.5, affect="EDGES", clamp_overlap=True)
    body_pc.add(bm_tail, mats["ub_navy"])

    # Lower matte rear mudguard / CVT cover
    body_pc.add(bm_box((-0.135, -0.45, 0.275), (0.095, 0.380, 0.120), bevel=0.028), mats["alloy_dark"])
    body_pc.add(bm_box((0.0, -0.82, 0.50), (0.165, 0.055, 0.280), rot_euler=(-0.38, 0.0, 0.0), bevel=0.014), mats["beam_black"])
    # Clean license plate (Malang Nxxxx UB style)
    body_pc.add(bm_box((0.0, -0.885, 0.48), (0.205, 0.012, 0.090), rot_euler=(-0.35, 0.0, 0.0), bevel=0.003), mats["beam_black"])
    body_pc.add(bm_box((0.0, -0.892, 0.48), (0.185, 0.004, 0.072), rot_euler=(-0.35, 0.0, 0.0)), mats["qr_panel_white"])
    body_pc.add(bm_box((0.0, -0.895, 0.48), (0.120, 0.004, 0.018), rot_euler=(-0.35, 0.0, 0.0)), mats["beam_black"])

    # Wide cushioned dual seat (rider z ~ 0.77m, passenger slightly higher ~0.81m)
    body_pc.add(bm_box((0.0, -0.28, 0.742), (0.295, 0.360, 0.088), bevel=0.032, bevel_segs=3), mats["seat_leather"])
    body_pc.add(bm_box((0.0, -0.58, 0.775), (0.265, 0.340, 0.084), rot_euler=(0.08, 0.0, 0.0), bevel=0.030, bevel_segs=3), mats["seat_leather"])

    # Brushed rear passenger grab rail
    body_pc.add(bm_swept_tube([
        (-0.155, -0.62, 0.775),
        (-0.160, -0.82, 0.805),
        (0.0, -0.885, 0.815),
        (0.160, -0.82, 0.805),
        (0.155, -0.62, 0.775),
    ], 0.016, segs=8), mats["alloy_dark"])

    # Taillight glow strip + gold side stripe on rear body
    body_pc.add(bm_box((0.0, -0.878, 0.720), (0.215, 0.036, 0.052), bevel=0.010), mats["taillight_glow"])
    for sx in (-1.0, 1.0):
        body_pc.add(bm_box((sx * 0.216, -0.49, 0.625), (0.010, 0.340, 0.018), rot_euler=(0.14, 0.0, 0.0), bevel=0.003), mats["ub_gold"])

    # Exhaust muffler along right (+X) side
    body_pc.add(bm_swept_tube([
        (0.11, -0.24, 0.21),
        (0.19, -0.38, 0.24),
        (0.20, -0.70, 0.33),
    ], [0.022, 0.028, 0.048], segs=12), mats["alloy_dark"])
    body_pc.add(bm_tube((0.20, -0.48, 0.265), (0.205, -0.74, 0.345), 0.052, 0.056, segs=14), mats["beam_black"])
    # Chrome exhaust heat shield
    body_pc.add(bm_box((0.252, -0.58, 0.305), (0.014, 0.235, 0.064), rot_euler=(0.28, 0.0, 0.0), bevel=0.005), mats["chrome_metal"])

    # Side kickstand tucked under left floorboard
    body_pc.add(bm_tube((-0.15, -0.10, 0.21), (-0.18, -0.28, 0.14), 0.010, segs=6), mats["beam_black"])
    body_pc.join_as("Body", parent=root, location=(0.0, 0.0, 0.0))

    # --- Handlebar (pivot at (0, 0.40, 0.96)) ---
    hb_pc = PartCollector(col)
    # Steering neck column seamlessly connecting cowl into front apron fairing
    hb_pc.add(bm_cyl((0.0, 0.025, -0.015), 0.068, 0.110, segs=16, rot_euler=(-0.18, 0.0, 0.0)), mats["ub_dark_grey"])
    # Handlebar sculpted cowl fairing
    hb_pc.add(bm_box((0.0, 0.035, 0.065), (0.310, 0.175, 0.120), rot_euler=(-0.18, 0.0, 0.0), bevel=0.036, bevel_segs=2), mats["ub_navy"])
    # Compact glossy speedometer screen
    hb_pc.add(bm_box((0.0, -0.022, 0.118), (0.145, 0.080, 0.024), rot_euler=(-0.58, 0.0, 0.0), bevel=0.006), mats["visor_tinted"])
    hb_pc.add(bm_box((0.0, -0.025, 0.124), (0.105, 0.048, 0.006), rot_euler=(-0.58, 0.0, 0.0)), mats["ub_blue_accent"])
    # Grips + brake levers + twin angled rearview mirrors
    for sx in (-1.0, 1.0):
        hb_pc.add(bm_tube((sx * 0.14, 0.02, 0.065), (sx * 0.34, -0.04, 0.060), 0.022, segs=12), mats["rubber_tire"])
        hb_pc.add(bm_tube((sx * 0.18, 0.04, 0.055), (sx * 0.29, 0.065, 0.048), 0.008, segs=6), mats["chrome_metal"])
        # Mirror stalk
        hb_pc.add(bm_swept_tube([
            (sx * 0.135, 0.025, 0.095),
            (sx * 0.215, 0.030, 0.245),
            (sx * 0.295, 0.030, 0.268),
        ], 0.008, segs=8), mats["chrome_metal"])
        # Mirror housing & glass
        hb_pc.add(bm_box((sx * 0.335, 0.030, 0.275), (0.115, 0.036, 0.068), rot_euler=(0.0, sx * -0.10, sx * -0.15), bevel=0.014), mats["beam_black"])
        hb_pc.add(bm_box((sx * 0.335, 0.012, 0.275), (0.098, 0.008, 0.052), rot_euler=(0.0, sx * -0.10, sx * -0.15), bevel=0.004), mats["ub_glass"])

    hb_pc.join_as("Handlebar", parent=root, location=(0.0, 0.40, 0.96))
    return root


# ---------------------------------------------------------------------------
# 5. Campus Reusable Props (ub-props.glb)
#    Each prototype root sits cleanly at its X offset with local geometry at (0,0,0), z=0.0
# ---------------------------------------------------------------------------
def build_props(mats, col):
    roots = []

    # --- 1) Prop_Tree_Angsana (~9.5m tall shade tree) ---
    t_root = make_empty("Prop_Tree_Angsana", col, location=(0.0, 0.0, 0.0))
    t_pc = PartCollector(col)
    # Flared trunk base
    t_pc.add(bm_lathe([
        (0.56, 0.0),
        (0.39, 0.65),
        (0.30, 1.8),
        (0.26, 3.2),
        (0.22, 4.1),
    ], segs=12), mats["bark_brown"])
    # 5 spreading primary limbs
    branch_defs = [
        ((0.0, 0.0, 3.1), (1.75, 1.15, 5.7), 0.16, 0.07),
        ((0.0, 0.0, 3.3), (-1.85, 0.90, 5.9), 0.15, 0.07),
        ((0.0, 0.0, 3.2), (-0.75, -1.90, 5.5), 0.15, 0.07),
        ((0.0, 0.0, 3.5), (1.45, -1.35, 6.2), 0.14, 0.06),
        ((0.0, 0.0, 3.9), (0.15, 0.25, 7.1), 0.14, 0.06),
    ]
    for p0, p1, r0, r1 in branch_defs:
        t_pc.add(bm_tube(p0, p1, r0, r1, segs=8), mats["bark_brown"])

    # Layered airy multi-cluster tropical canopy (fuller rich dark/mid/sunlit crowns)
    dark_clusters = [
        (2.0, 1.2, 5.9, (2.00, 1.75, 1.20), 1),
        (-2.1, 0.9, 6.0, (2.05, 1.70, 1.20), 2),
        (-0.8, -2.0, 5.7, (1.95, 1.75, 1.15), 3),
        (1.6, -1.5, 6.3, (1.85, 1.65, 1.10), 4),
        (0.0, 0.0, 6.4, (2.40, 2.25, 1.30), 5),
        (2.6, -0.3, 6.1, (1.50, 1.45, 1.00), 6),
        (-2.1, -0.9, 6.2, (1.55, 1.35, 1.00), 7),
        (0.4, 2.2, 6.2, (1.65, 1.45, 1.00), 8),
        (-1.4, 1.9, 6.1, (1.45, 1.40, 0.95), 9),
        (1.9, 1.8, 6.2, (1.35, 1.30, 0.90), 10),
    ]
    rich_mid_clusters = [
        (1.5, -0.2, 7.1, (1.50, 1.40, 0.95), 21),
        (-1.6, -0.1, 7.2, (1.55, 1.35, 0.95), 22),
        (0.0, -1.6, 7.0, (1.55, 1.35, 0.95), 23),
        (0.2, 1.7, 7.1, (1.50, 1.35, 0.95), 24),
    ]
    light_clusters = [
        (1.5, 1.2, 7.2, (1.65, 1.50, 1.05), 11),
        (-1.6, 0.9, 7.3, (1.70, 1.45, 1.05), 12),
        (-0.5, -1.4, 7.1, (1.65, 1.45, 1.00), 13),
        (1.4, -1.1, 7.6, (1.55, 1.38, 0.95), 14),
        (0.0, 0.2, 8.35, (2.00, 1.85, 1.20), 15),
        (0.7, 1.7, 7.4, (1.35, 1.25, 0.90), 16),
        (-1.1, 1.7, 7.3, (1.30, 1.28, 0.90), 17),
        (0.1, -0.4, 9.05, (1.35, 1.25, 0.78), 18),
    ]
    for cx, cy, cz, rad, seed in dark_clusters:
        t_pc.add(bm_icosphere((cx, cy, cz), rad, subdivisions=2, noise_amp=0.14, seed=seed), mats["foliage_dark"], smooth=True, sharp_angle_deg=None)
    for cx, cy, cz, rad, seed in rich_mid_clusters:
        t_pc.add(bm_icosphere((cx, cy, cz), rad, subdivisions=2, noise_amp=0.15, seed=seed), mats["shrub_green_rich"], smooth=True, sharp_angle_deg=None)
    for cx, cy, cz, rad, seed in light_clusters:
        t_pc.add(bm_icosphere((cx, cy, cz), rad, subdivisions=2, noise_amp=0.15, seed=seed), mats["foliage_light"], smooth=True, sharp_angle_deg=None)
    t_pc.join_as("Tree_Angsana_Mesh", parent=t_root, location=(0.0, 0.0, 0.0))
    roots.append(t_root)

    # --- 2) Prop_Tree_Palm (~12.5m stately Royal Palm) ---
    p_root = make_empty("Prop_Tree_Palm", col, location=(12.0, 0.0, 0.0))
    p_pc = PartCollector(col)
    # Slightly graceful curved ringed trunk (vertical base ring so z >= 0.0 cleanly)
    trunk_pts = []
    trunk_rads = []
    n_seg = 18
    for i in range(n_seg + 1):
        t = i / n_seg
        curve = max(0.0, (t - 0.08) / 0.92)
        x = 0.50 * math.sin(curve * math.pi * 0.62)
        y = 0.24 * math.sin(curve * math.pi)
        z = t * 10.75
        r = 0.34 * (1.0 - 0.48 * t) + (0.05 if i == 0 else 0.0)
        trunk_pts.append((x, y, z))
        trunk_rads.append(r)
    p_pc.add(bm_swept_tube(trunk_pts, trunk_rads, segs=10), mats["bark_brown"])
    top = Vector(trunk_pts[-1])
    # Smooth green Royal Palm crownshaft
    p_pc.add(bm_cyl((top.x, top.y, top.z + 0.42), 0.195, 1.05, segs=12), mats["shrub_green_rich"])
    # 16 lush arching pinnate fronds in 3 tropical tiers
    for tier_idx, (count, elev_deg, droop, flen, mat_key) in enumerate([
        (6, -6.0, 1.85, 3.35, "foliage_dark"),
        (6, 20.0, 1.35, 3.25, "shrub_green_rich"),
        (4, 52.0, 0.85, 2.55, "foliage_light"),
    ]):
        for i in range(count):
            ang = math.radians((360.0 / count) * i + tier_idx * 36.0)
            dir_xy = Vector((math.cos(ang), math.sin(ang), 0.0))
            side_xy = Vector((-math.sin(ang), math.cos(ang), 0.0))
            mid_pts = []
            for s in range(7):
                u = s / 6.0
                horiz = flen * u
                vert = math.sin(math.radians(elev_deg)) * flen * u - droop * (u ** 2.15)
                mid_pts.append(top + Vector((0, 0, 0.58)) + dir_xy * horiz + Vector((0, 0, vert)))
            p_pc.add(bm_swept_tube(mid_pts, [0.042 * (1.0 - 0.75 * (s / 6.0)) for s in range(7)], segs=5), mats[mat_key])
            # Crisp V-folded leaflet blade ribbon along frond midrib
            bm_leaf = bmesh.new()
            v_left, v_mid, v_right = [], [], []
            for s, mp in enumerate(mid_pts):
                u = s / 6.0
                w = 0.44 * math.sin(u * math.pi * 0.95) if s > 0 else 0.04
                drop = 0.16 * w
                v_mid.append(bm_leaf.verts.new(mp + Vector((0, 0, 0.02))))
                v_left.append(bm_leaf.verts.new(mp - side_xy * w + Vector((0, 0, -drop))))
                v_right.append(bm_leaf.verts.new(mp + side_xy * w + Vector((0, 0, -drop))))
            for s in range(len(mid_pts) - 1):
                bm_leaf.faces.new((v_mid[s], v_mid[s + 1], v_left[s + 1], v_left[s]))
                bm_leaf.faces.new((v_mid[s], v_right[s], v_right[s + 1], v_mid[s + 1]))
            p_pc.add(bm_leaf, mats[mat_key], smooth=True, sharp_angle_deg=None)

    p_pc.join_as("Tree_Palm_Mesh", parent=p_root, location=(0.0, 0.0, 0.0))
    roots.append(p_root)

    # --- 3) Prop_StreetLamp (~6.8m tall modern UB campus lamp) ---
    l_root = make_empty("Prop_StreetLamp", col, location=(22.0, 0.0, 0.0))
    l_pc = PartCollector(col)
    # Concrete base plinth
    l_pc.add(bm_cyl((0.0, 0.0, 0.22), 0.18, 0.44, segs=8), mats["ub_concrete"])
    l_pc.add(bm_cyl((0.0, 0.0, 0.46), 0.14, 0.08, segs=8), mats["beam_black"])
    # Tapered steel pole
    l_pc.add(bm_tube((0.0, 0.0, 0.46), (0.0, 0.0, 6.25), 0.092, 0.052, segs=10), mats["beam_black"])
    # Angled luminaire arm toward +Y
    l_pc.add(bm_swept_tube([
        (0.0, 0.0, 6.18),
        (0.0, 0.35, 6.52),
        (0.0, 1.35, 6.72),
    ], [0.050, 0.044, 0.036], segs=8), mats["beam_black"])
    # Sleek modern luminaire head
    l_pc.add(bm_box((0.0, 1.48, 6.74), (0.28, 0.56, 0.085), bevel=0.020), mats["beam_black"])
    l_pc.add(bm_box((0.0, 1.48, 6.692), (0.22, 0.46, 0.020), bevel=0.004), mats["lamp_glow"])
    # Subtle UB gold accent collar
    l_pc.add(bm_cyl((0.0, 0.0, 5.75), 0.068, 0.08, segs=10), mats["ub_gold"])
    l_pc.join_as("StreetLamp_Mesh", parent=l_root, location=(0.0, 0.0, 0.0))
    roots.append(l_root)

    # --- 4) Prop_Bench (~1.8m wide wooden slatted campus bench) ---
    b_root = make_empty("Prop_Bench", col, location=(28.0, 0.0, 0.0))
    b_pc = PartCollector(col)
    # 3 dark cast-iron leg/frame brackets
    for lx in (-0.74, 0.0, 0.74):
        b_pc.add(bm_box((lx, -0.18, 0.21), (0.055, 0.055, 0.42), bevel=0.006), mats["beam_black"])
        b_pc.add(bm_box((lx, 0.18, 0.21), (0.055, 0.055, 0.42), bevel=0.006), mats["beam_black"])
        b_pc.add(bm_box((lx, 0.0, 0.415), (0.052, 0.440, 0.048), bevel=0.006), mats["beam_black"])
        # Angled backrest support
        b_pc.add(bm_tube((lx, -0.18, 0.42), (lx, -0.30, 0.84), 0.026, 0.022, segs=8), mats["beam_black"])
        # Armrest loop on outer ends
        if abs(lx) > 0.5:
            b_pc.add(bm_box((lx, 0.02, 0.61), (0.048, 0.36, 0.032), bevel=0.008), mats["beam_black"])
            b_pc.add(bm_box((lx, 0.18, 0.51), (0.044, 0.044, 0.20), bevel=0.006), mats["beam_black"])
    # 4 seat teak slats
    for sy in (-0.15, -0.05, 0.05, 0.15):
        b_pc.add(bm_box((0.0, sy, 0.455), (1.80, 0.082, 0.032), bevel=0.006), mats["wood_teak"])
    # 3 backrest teak slats
    for i, (by, bz) in enumerate([(-0.225, 0.585), (-0.260, 0.700), (-0.292, 0.815)]):
        b_pc.add(bm_box((0.0, by, bz), (1.80, 0.032, 0.088), rot_euler=(-0.26, 0.0, 0.0), bevel=0.006), mats["wood_teak"])
    b_pc.join_as("Bench_Mesh", parent=b_root, location=(0.0, 0.0, 0.0))
    roots.append(b_root)

    # --- 5) Prop_Beam_Shelter (BEAM UB Drop Zone: 4.2m x 2.2m) ---
    s_root = make_empty("Prop_Beam_Shelter", col, location=(35.0, 0.0, 0.0))
    s_pc = PartCollector(col)
    # Concrete base pad (4.2 x 2.2, z=0..0.04)
    s_pc.add(bm_box((0.0, 0.0, 0.02), (4.20, 2.20, 0.04), bevel=0.008), mats["ub_concrete"])
    # Vibrant Beam purple painted parking border
    s_pc.add(bm_box((0.0, 1.02, 0.044), (4.10, 0.12, 0.012), bevel=0.003), mats["beam_purple"])
    s_pc.add(bm_box((0.0, -1.02, 0.044), (4.10, 0.12, 0.012), bevel=0.003), mats["beam_purple"])
    for px in (-2.00, 2.00):
        s_pc.add(bm_box((px, 0.0, 0.044), (0.12, 2.12, 0.012), bevel=0.003), mats["beam_purple"])
    # Parking bay divider strips
    for dx in (-0.85, 0.05, 0.95):
        s_pc.add(bm_box((dx, 0.05, 0.044), (0.055, 1.55, 0.010), bevel=0.002), mats["beam_purple_light"])

    # Slim rear structural steel posts + cantilevered overhead canopy (clearance >= 2.20m)
    for px in (-1.75, 1.75):
        s_pc.add(bm_box((px, -0.82, 1.18), (0.11, 0.11, 2.28), bevel=0.014), mats["beam_black"])
        s_pc.add(bm_tube((px, -0.82, 2.28), (px, 0.86, 2.38), 0.048, 0.040, segs=8), mats["beam_black"])
    # Translucent tinted slim canopy roof
    s_pc.add(bm_box((0.0, 0.06, 2.35), (4.22, 2.05, 0.045), rot_euler=(-0.05, 0.0, 0.0), bevel=0.010), mats["canopy_glass"])
    # Signature Beam purple fascia frame around canopy
    s_pc.add(bm_box((0.0, 1.09, 2.41), (4.28, 0.09, 0.14), bevel=0.016), mats["beam_purple"])
    s_pc.add(bm_box((0.0, -0.96, 2.31), (4.28, 0.09, 0.12), bevel=0.016), mats["beam_purple"])
    for px in (-2.11, 2.11):
        s_pc.add(bm_box((px, 0.06, 2.36), (0.09, 2.10, 0.11), rot_euler=(-0.05, 0.0, 0.0), bevel=0.014), mats["beam_purple"])
    # Crisp white 3D "BEAM UB" header lettering on front canopy fascia (facing +Y)
    add_baked_text(
        s_pc,
        "ShelterFasciaText",
        "BEAM UB",
        size=0.095,
        depth=0.022,
        mat=mats["sign_white_3d"],
        location=(0.0, 1.142, 2.41),
        rot_z=math.pi,
        resolution_u=2,
    )

    # Smooth curved steel parking wheel rack hoops (4 bays)
    for hx in (-1.30, -0.40, 0.50, 1.40):
        hoop_pts = [(hx - 0.18, -0.52, 0.04), (hx - 0.18, -0.52, 0.36)]
        for k in range(9):
            ang = math.pi - (math.pi * k / 8.0)
            hoop_pts.append((hx + 0.18 * math.cos(ang), -0.52, 0.36 + 0.18 * math.sin(ang)))
        hoop_pts.append((hx + 0.18, -0.52, 0.04))
        s_pc.add(bm_swept_tube(hoop_pts, 0.019, segs=8), mats["beam_black"])
    s_pc.add(bm_tube((-1.58, -0.52, 0.18), (1.68, -0.52, 0.18), 0.022, segs=8), mats["beam_purple"])

    # Tall iconic Beam purple QR Totem / Info Signpost on left edge
    s_pc.add(bm_box((-1.82, 0.62, 1.04), (0.42, 0.16, 2.00), bevel=0.042, bevel_segs=2), mats["beam_purple"])
    # White QR info panel + crisp white 3D "BEAM" lettering on front (+Y) & back (-Y)
    for sy in (-1.0, 1.0):
        s_pc.add(bm_box((-1.82, 0.62 + sy * 0.084, 1.28), (0.30, 0.012, 0.44), bevel=0.003), mats["qr_panel_white"])
        s_pc.add(bm_box((-1.82, 0.62 + sy * 0.092, 1.25), (0.20, 0.006, 0.20)), mats["qr_code_dark"])
        add_baked_text(
            s_pc,
            f"TotemBeamText_{'F' if sy > 0 else 'B'}",
            "BEAM",
            size=0.095,
            depth=0.018,
            mat=mats["sign_white_3d"],
            location=(-1.82, 0.62 + sy * 0.086, 1.76),
            rot_z=math.pi if sy > 0 else 0.0,
            resolution_u=2,
        )
    # Top glowing status accent strip on totem
    s_pc.add(bm_box((-1.82, 0.62, 1.98), (0.32, 0.168, 0.055), bevel=0.012), mats["beam_purple_light"])
    s_pc.join_as("Beam_Shelter_Mesh", parent=s_root, location=(0.0, 0.0, 0.0))
    roots.append(s_root)

    # --- 6) Prop_UB_Signpost (~2.9m tall UB navy & gold directional signpost w/ official UB logo + 3D text) ---
    sp_root = make_empty("Prop_UB_Signpost", col, location=(43.0, 0.0, 0.0))
    sp_pc = PartCollector(col)
    # Concrete base collar
    sp_pc.add(bm_cyl((0.0, 0.0, 0.12), 0.20, 0.24, segs=8), mats["ub_concrete"])
    # Dark cylindrical steel post stopping CLEANLY below header plaque (zero text overlap!)
    sp_pc.add(bm_cyl((0.0, 0.0, 1.24), 0.048, 2.16, segs=12), mats["beam_black"])
    # Upper finial stub above header plaque
    sp_pc.add(bm_cyl((0.0, 0.0, 2.70), 0.048, 0.08, segs=12), mats["beam_black"])
    # Gold collar & finial orb cap
    sp_pc.add(bm_cyl((0.0, 0.0, 2.74), 0.062, 0.06, segs=12), mats["ub_gold"])
    sp_pc.add(bm_sphere((0.0, 0.0, 2.84), 0.068, u_segs=14, v_segs=10), mats["ub_gold"])

    # Header navy & gold UB Identity Plaque (hosts cropped pentagon logo-ub.png + "UNIVERSITAS BRAWIJAYA")
    sp_pc.add(bm_box((0.0, 0.0, 2.48), (1.18, 0.065, 0.36), bevel=0.012), mats["ub_navy"])
    sp_pc.add(bm_box((0.0, 0.0, 2.66), (1.20, 0.072, 0.028), bevel=0.004), mats["ub_gold"])
    sp_pc.add(bm_box((0.0, 0.0, 2.30), (1.20, 0.072, 0.028), bevel=0.004), mats["ub_gold"])
    for sy in (-1.0, 1.0):
        rz = math.pi if sy > 0 else 0.0
        tx = 0.14 * (-sy)
        add_baked_text(
            sp_pc,
            f"SignpostTitle_{'F' if sy > 0 else 'B'}",
            "UNIVERSITAS\nBRAWIJAYA",
            size=0.095,
            depth=0.016,
            mat=mats["sign_gold_3d"],
            location=(tx, sy * 0.036, 2.48),
            rot_z=rz,
            resolution_u=2,
        )

    # 3 staggered arrow-shaped campus direction blades with real 3D text
    blade_defs = [
        (2.04, 0.0, 1.0, "REKTORAT"),
        (1.74, 0.85, -1.0, "FILKOM"),
        (1.44, -0.55, 1.0, "PERPUSTAKAAN"),
    ]
    for bz, yaw, direction, label in blade_defs:
        bm_blade = bm_extrude_profile_x([
            (-0.018, -0.095),
            (0.018, -0.095),
            (0.018, 0.095),
            (-0.018, 0.095),
        ], -0.08, 0.78)
        bm_tip = bmesh.new()
        p_t = bm_tip.verts.new((0.94, 0.0, 0.0))
        v0 = bm_tip.verts.new((0.78, -0.018, -0.095))
        v1 = bm_tip.verts.new((0.78, 0.018, -0.095))
        v2 = bm_tip.verts.new((0.78, 0.018, 0.095))
        v3 = bm_tip.verts.new((0.78, -0.018, 0.095))
        bm_tip.faces.new((v0, v1, p_t))
        bm_tip.faces.new((v1, v2, p_t))
        bm_tip.faces.new((v2, v3, p_t))
        bm_tip.faces.new((v3, v0, p_t))
        bm_tip.faces.new((v3, v2, v1, v0))

        bm_trim_t = bm_box((0.35, 0.0, 0.098), (0.86, 0.042, 0.018), bevel=0.003)
        bm_trim_b = bm_box((0.35, 0.0, -0.098), (0.86, 0.042, 0.018), bevel=0.003)

        xf = Matrix.Translation((0.0, 0.0, bz)) @ Euler((0.0, 0.0, yaw + (math.pi if direction < 0 else 0.0)), "XYZ").to_matrix().to_4x4()
        for bm_part, mat_key in [
            (bm_blade, "ub_navy"),
            (bm_tip, "ub_navy"),
            (bm_trim_t, "ub_gold"),
            (bm_trim_b, "ub_gold"),
        ]:
            bmesh.ops.transform(bm_part, matrix=xf, verts=bm_part.verts)
            sp_pc.add(bm_part, mats[mat_key], smooth=False, sharp_angle_deg=None)

        lbl_size = 0.068 if len(label) > 9 else 0.088
        for sy in (-1.0, 1.0):
            add_baked_text(
                sp_pc,
                f"SignpostBlade_{label}_{'F' if sy > 0 else 'B'}",
                label,
                size=lbl_size,
                depth=0.010,
                mat=mats["sign_white_3d"],
                location=(0.35, sy * 0.022, 0.0),
                rot_z=math.pi if sy > 0 else 0.0,
                resolution_u=2,
                extra_matrix=xf,
            )

    sp_pc.join_as("UB_Signpost_Mesh", parent=sp_root, location=(0.0, 0.0, 0.0))

    # Packed cropped-pentagon official logo-ub.png quads on front (+Y) & back (-Y) of UB Signpost header plaque
    uv_contour = [
        (0.8398, 0.5000), (0.8158, 0.3692), (0.7569, 0.2431), (0.6390, 0.1644),
        (0.5000, 0.1523), (0.3602, 0.1626), (0.2445, 0.2445), (0.1860, 0.3699),
        (0.1562, 0.5000), (0.1788, 0.6330), (0.2735, 0.7265), (0.3774, 0.7959),
        (0.5000, 0.8496), (0.6226, 0.7959), (0.7279, 0.7279), (0.8248, 0.6345),
    ]
    uvs_crop = [(0.5 + (u - 0.5) * 0.955, 0.5 + (v - 0.5) * 0.955) for (u, v) in uv_contour]
    tmp_l = make_ub_logo_emblem("_tmp_sp_logo", width=0.01, height=0.01, collection=col)
    sp_logo_mat = tmp_l.data.materials[0]
    bpy.data.objects.remove(tmp_l, do_unlink=True)
    for sy in (-1.0, 1.0):
        bm_l = bmesh.new()
        uv_layer = bm_l.loops.layers.uv.new("UVMap")
        c_v = bm_l.verts.new((0.0, 0.0, 0.0))
        ring = [bm_l.verts.new(((u - 0.5) / 0.345 * 0.13, (v - 0.5) / 0.350 * 0.13, 0.0)) for (u, v) in uvs_crop]
        n = len(ring)
        for i in range(n):
            j = (i + 1) % n
            f = bm_l.faces.new((c_v, ring[j], ring[i]))
            for loop in f.loops:
                if loop.vert == c_v:
                    loop[uv_layer].uv = (0.5, 0.5)
                elif loop.vert == ring[j]:
                    loop[uv_layer].uv = uvs_crop[j]
                else:
                    loop[uv_layer].uv = uvs_crop[i]
        bmesh.ops.recalc_face_normals(bm_l, faces=bm_l.faces)
        me_l = bpy.data.meshes.new(f"UB_Signpost_Logo_{'F' if sy > 0 else 'B'}")
        bm_l.to_mesh(me_l)
        bm_l.free()
        logo_obj = bpy.data.objects.new(f"UB_Signpost_Logo_{'F' if sy > 0 else 'B'}", me_l)
        logo_obj.data.materials.append(sp_logo_mat)
        logo_obj.location = Vector((0.41 * sy, sy * 0.038, 2.48))
        logo_obj.rotation_euler = (math.pi * 0.5, 0.0, math.pi if sy > 0 else 0.0)
        col.objects.link(logo_obj)
        logo_obj.parent = sp_root

    roots.append(sp_root)

    # --- 7) Prop_Tree_Flamboyan (~9.0m tropical flowering Delonix regia) ---
    fl_root = make_empty("Prop_Tree_Flamboyan", col, location=(53.0, 0.0, 0.0))
    fl_pc = PartCollector(col)
    fl_pc.add(bm_lathe([
        (0.52, 0.0), (0.35, 0.60), (0.28, 1.9), (0.24, 3.1), (0.20, 3.8),
    ], segs=12), mats["bark_brown"])
    for p0, p1, r0, r1 in [
        ((0.0, 0.0, 2.9), (2.25, 1.15, 5.4), 0.14, 0.06),
        ((0.0, 0.0, 3.0), (-2.35, 0.85, 5.5), 0.14, 0.06),
        ((0.0, 0.0, 2.8), (-0.90, -2.20, 5.2), 0.14, 0.06),
        ((0.0, 0.0, 3.1), (1.75, -1.65, 5.6), 0.13, 0.06),
        ((0.0, 0.0, 3.5), (0.10, 0.30, 6.4), 0.13, 0.05),
    ]:
        fl_pc.add(bm_tube(p0, p1, r0, r1, segs=8), mats["bark_brown"])
    # Broad umbrella green under-canopy + vibrant crimson & orange blossom clusters
    for cx, cy, cz, rad, seed in [
        (2.3, 1.1, 5.5, (1.85, 1.65, 0.90), 31),
        (-2.3, 0.8, 5.6, (1.90, 1.60, 0.92), 32),
        (-0.9, -2.1, 5.3, (1.80, 1.65, 0.88), 33),
        (1.8, -1.6, 5.7, (1.75, 1.55, 0.88), 34),
        (0.0, 0.1, 6.1, (2.35, 2.10, 0.95), 35),
    ]:
        fl_pc.add(bm_icosphere((cx, cy, cz), rad, subdivisions=2, noise_amp=0.14, seed=seed), mats["shrub_green_rich"], smooth=True, sharp_angle_deg=None)
    for cx, cy, cz, rad, seed in [
        (2.1, 1.1, 6.25, (1.65, 1.45, 0.78), 41),
        (-2.0, 0.9, 6.35, (1.65, 1.40, 0.76), 42),
        (-0.6, -1.9, 6.05, (1.55, 1.40, 0.72), 43),
        (0.0, 0.2, 7.15, (2.05, 1.85, 0.88), 44),
        (1.1, 1.8, 6.50, (1.25, 1.15, 0.65), 45),
    ]:
        fl_pc.add(bm_icosphere((cx, cy, cz), rad, subdivisions=2, noise_amp=0.16, seed=seed), mats["flower_crimson"], smooth=True, sharp_angle_deg=None)
    for cx, cy, cz, rad, seed in [
        (1.6, -1.3, 6.55, (1.40, 1.25, 0.68), 51),
        (-1.4, -0.6, 6.80, (1.35, 1.20, 0.65), 52),
        (0.3, -0.2, 7.80, (1.35, 1.25, 0.62), 53),
        (-0.9, 1.6, 6.65, (1.15, 1.08, 0.60), 54),
    ]:
        fl_pc.add(bm_icosphere((cx, cy, cz), rad, subdivisions=2, noise_amp=0.16, seed=seed), mats["ub_orange_accent"], smooth=True, sharp_angle_deg=None)
    fl_pc.join_as("Tree_Flamboyan_Mesh", parent=fl_root, location=(0.0, 0.0, 0.0))
    roots.append(fl_root)

    # --- 8) Prop_DoubleLamp_Banner (~7.6m boulevard double-arm lamp w/ UB banners) ---
    dl_root = make_empty("Prop_DoubleLamp_Banner", col, location=(64.0, 0.0, 0.0))
    dl_pc = PartCollector(col)
    # Chunky stepped base plinth
    dl_pc.add(bm_cyl((0.0, 0.0, 0.18), 0.28, 0.36, segs=8), mats["ub_concrete"])
    dl_pc.add(bm_cyl((0.0, 0.0, 0.56), 0.20, 0.44, segs=12), mats["wrought_iron"])
    dl_pc.add(bm_cyl((0.0, 0.0, 0.84), 0.15, 0.14, segs=12), mats["ub_gold"])
    # Sturdy tapered dark iron pole
    dl_pc.add(bm_tube((0.0, 0.0, 0.88), (0.0, 0.0, 7.15), 0.115, 0.068, segs=12), mats["wrought_iron"])
    # Ornamental center finial
    dl_pc.add(bm_cyl((0.0, 0.0, 7.22), 0.092, 0.12, segs=12), mats["ub_gold"])
    dl_pc.add(bm_sphere((0.0, 0.0, 7.42), (0.095, 0.095, 0.16), u_segs=12, v_segs=10), mats["wrought_iron"])
    dl_pc.add(bm_sphere((0.0, 0.0, 7.60), 0.045, u_segs=10, v_segs=8), mats["ub_gold"])
    # Twin curved scroll arms + warm classic lantern heads
    for sx in (-1.0, 1.0):
        dl_pc.add(bm_swept_tube([
            (0.0, 0.0, 6.25),
            (sx * 0.45, 0.0, 6.72),
            (sx * 0.95, 0.0, 6.98),
            (sx * 1.18, 0.0, 6.82),
        ], [0.052, 0.044, 0.036, 0.030], segs=8), mats["wrought_iron"])
        # Ornamental lower scroll brace
        dl_pc.add(bm_swept_tube([
            (0.0, 0.0, 5.75),
            (sx * 0.42, 0.0, 6.08),
            (sx * 0.68, 0.0, 6.62),
        ], 0.022, segs=6), mats["wrought_iron"])
        # Classic lantern cap + warm glowing diffuser
        dl_pc.add(bm_cyl((sx * 1.18, 0.0, 6.76), 0.21, 0.09, segs=8), mats["wrought_iron"])
        dl_pc.add(bm_lathe([(0.16, 6.38), (0.18, 6.72)], segs=8, center=(sx * 1.18, 0.0, 0.0)), mats["lamp_warm_glow"])
        dl_pc.add(bm_cyl((sx * 1.18, 0.0, 6.35), 0.17, 0.06, segs=8), mats["wrought_iron"])
        # Dual vertical UB banners hanging at z=3.75..5.45
        dl_pc.add(bm_tube((0.0, 0.0, 5.42), (sx * 0.72, 0.0, 5.42), 0.022, segs=8), mats["wrought_iron"])
        dl_pc.add(bm_tube((0.0, 0.0, 3.78), (sx * 0.72, 0.0, 3.78), 0.022, segs=8), mats["wrought_iron"])
        dl_pc.add(bm_box((sx * 0.41, 0.0, 4.60), (0.58, 0.024, 1.58), bevel=0.004), mats["banner_ub_navy"])
        dl_pc.add(bm_box((sx * 0.41, 0.0, 5.26), (0.59, 0.030, 0.12), bevel=0.003), mats["banner_ub_gold"])
        dl_pc.add(bm_box((sx * 0.41, 0.0, 3.94), (0.59, 0.030, 0.14), bevel=0.003), mats["banner_ub_gold"])
        dl_pc.add(bm_box((sx * 0.41, 0.0, 4.62), (0.34, 0.030, 0.34), rot_euler=(0.0, math.pi * 0.25, 0.0), bevel=0.004), mats["banner_ub_gold"])
    dl_pc.join_as("DoubleLamp_Banner_Mesh", parent=dl_root, location=(0.0, 0.0, 0.0))
    roots.append(dl_root)

    # --- 9) Prop_Gazebo_UB (3.4 x 3.4 x 3.6m Javanese campus gazebo) ---
    gz_root = make_empty("Prop_Gazebo_UB", col, location=(73.0, 0.0, 0.0))
    gz_pc = PartCollector(col)
    # Stepped concrete base + timber deck
    gz_pc.add(bm_box((0.0, 0.0, 0.07), (3.40, 3.40, 0.14), bevel=0.015), mats["ub_concrete"])
    gz_pc.add(bm_box((0.0, 0.0, 0.19), (3.00, 3.00, 0.10), bevel=0.012), mats["ub_paving"])
    gz_pc.add(bm_box((0.0, 0.0, 0.26), (2.76, 2.76, 0.06), bevel=0.010), mats["timber_gazebo"])
    # 4 corner timber columns + stone footings + curved knee braces
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            px, py = sx * 1.24, sy * 1.24
            gz_pc.add(bm_box((px, py, 0.38), (0.24, 0.24, 0.20), bevel=0.012), mats["ub_concrete"])
            gz_pc.add(bm_box((px, py, 1.38), (0.14, 0.14, 1.92), bevel=0.012), mats["timber_gazebo"])
            gz_pc.add(bm_tube((px, py, 1.88), (px - sx * 0.48, py, 2.28), 0.045, segs=6), mats["timber_gazebo"])
            gz_pc.add(bm_tube((px, py, 1.88), (px, py - sy * 0.48, 2.28), 0.045, segs=6), mats["timber_gazebo"])
    # Perimeter eaves beam frame
    for sy in (-1.0, 1.0):
        gz_pc.add(bm_box((0.0, sy * 1.24, 2.30), (2.68, 0.14, 0.14), bevel=0.010), mats["timber_gazebo"])
    for sx in (-1.0, 1.0):
        gz_pc.add(bm_box((sx * 1.24, 0.0, 2.30), (0.14, 2.68, 0.14), bevel=0.010), mats["timber_gazebo"])
    # Built-in timber benches & low railings on 3 sides (open front +Y!)
    gz_pc.add(bm_box((0.0, -1.04, 0.66), (2.36, 0.38, 0.05), bevel=0.008), mats["wood_teak"])
    gz_pc.add(bm_box((0.0, -1.24, 0.96), (2.40, 0.06, 0.06), bevel=0.006), mats["timber_gazebo"])
    for sx in (-1.0, 1.0):
        gz_pc.add(bm_box((sx * 1.04, 0.0, 0.66), (0.38, 2.28, 0.05), bevel=0.008), mats["wood_teak"])
        gz_pc.add(bm_box((sx * 1.24, 0.0, 0.96), (0.06, 2.40, 0.06), bevel=0.006), mats["timber_gazebo"])
        for ry in (-0.85, -0.28, 0.28, 0.85):
            gz_pc.add(bm_box((sx * 1.24, ry, 0.62), (0.045, 0.045, 0.66)), mats["timber_gazebo"])
    for rx in (-0.85, -0.28, 0.28, 0.85):
        gz_pc.add(bm_box((rx, -1.24, 0.62), (0.045, 0.045, 0.66)), mats["timber_gazebo"])

    # 2-tier Javanese pyramid terracotta roof + finial
    def _pyramid_tier(w0, w1, z0, z1):
        bm = bmesh.new()
        h0, h1 = w0 * 0.5, w1 * 0.5
        b = [bm.verts.new((-h0, -h0, z0)), bm.verts.new((h0, -h0, z0)), bm.verts.new((h0, h0, z0)), bm.verts.new((-h0, h0, z0))]
        t = [bm.verts.new((-h1, -h1, z1)), bm.verts.new((h1, -h1, z1)), bm.verts.new((h1, h1, z1)), bm.verts.new((-h1, h1, z1))]
        for i in range(4):
            j = (i + 1) % 4
            bm.faces.new((b[i], b[j], t[j], t[i]))
        bm.faces.new(list(reversed(b)))
        bm.faces.new(t)
        return bm
    gz_pc.add(_pyramid_tier(3.55, 1.55, 2.26, 2.86), mats["ub_roof_terracotta"], smooth=False, sharp_angle_deg=None)
    gz_pc.add(bm_box((0.0, 0.0, 2.92), (1.42, 1.42, 0.16), bevel=0.010), mats["timber_gazebo"])
    gz_pc.add(_pyramid_tier(1.75, 0.16, 2.98, 3.52), mats["ub_roof_terracotta"], smooth=False, sharp_angle_deg=None)
    gz_pc.add(bm_sphere((0.0, 0.0, 3.60), (0.09, 0.09, 0.12), u_segs=10, v_segs=8), mats["ub_gold"])
    gz_pc.join_as("Gazebo_UB_Mesh", parent=gz_root, location=(0.0, 0.0, 0.0))
    roots.append(gz_root)

    # --- 10) Prop_Pergola_Selasar (8.0 x 2.8 x 3.1m covered campus walkway) ---
    pg_root = make_empty("Prop_Pergola_Selasar", col, location=(84.0, 0.0, 0.0))
    pg_pc = PartCollector(col)
    # Paved walkway base slab
    pg_pc.add(bm_box((0.0, 0.0, 0.03), (8.00, 2.60, 0.06), bevel=0.008), mats["ub_paving"])
    # Low terracotta curb planter along back (-Y) edge with lush shrubs
    pg_pc.add(bm_box((0.0, -1.26, 0.22), (7.80, 0.44, 0.44), bevel=0.015), mats["ub_terracotta"])
    for sx_p in (-2.6, -0.8, 0.9, 2.7):
        pg_pc.add(bm_icosphere((sx_p, -1.26, 0.56), (0.58, 0.28, 0.30), subdivisions=2, noise_amp=0.14, seed=int(sx_p * 10 + 70)), mats["shrub_green_rich"], smooth=True, sharp_angle_deg=None)
    pg_pc.add(bm_icosphere((0.0, -1.24, 0.58), (0.34, 0.24, 0.26), subdivisions=2, noise_amp=0.15, seed=79), mats["shrub_yellow_gold"], smooth=True, sharp_angle_deg=None)
    # 4 pairs of dark wrought-iron structural columns
    for cx in (-3.6, -1.2, 1.2, 3.6):
        for cy in (-1.04, 1.04):
            pg_pc.add(bm_box((cx, cy, 0.14), (0.24, 0.24, 0.18), bevel=0.012), mats["ub_concrete"])
            pg_pc.add(bm_box((cx, cy, 1.48), (0.12, 0.12, 2.54), bevel=0.010), mats["wrought_iron"])
        # Transverse tie beam
        pg_pc.add(bm_box((cx, 0.0, 2.74), (0.12, 2.40, 0.12), bevel=0.010), mats["wrought_iron"])
    # Longitudinal purlins
    for cy in (-1.04, 0.0, 1.04):
        pg_pc.add(bm_box((0.0, cy, 2.74 + (0.14 if abs(cy) < 0.1 else 0.0)), (8.00, 0.10, 0.10), bevel=0.008), mats["wrought_iron"])
    # Slatted pitched canopy roof (dark slate frame + warm terracotta roof slats)
    for sx_s in (-1.0, 1.0):
        pg_pc.add(bm_box((0.0, sx_s * 0.72, 2.94), (8.20, 1.56, 0.06), rot_euler=(sx_s * -0.18, 0.0, 0.0), bevel=0.008), mats["ub_roof_slate"])
    for k in range(17):
        rx = -3.84 + k * 0.48
        pg_pc.add(bm_box((rx, 0.0, 2.86), (0.06, 2.82, 0.06), bevel=0.006), mats["ub_terracotta"])
    # Center ridge cap
    pg_pc.add(bm_box((0.0, 0.0, 3.09), (8.26, 0.16, 0.08), bevel=0.010), mats["ub_terracotta_dark"])
    pg_pc.join_as("Pergola_Selasar_Mesh", parent=pg_root, location=(0.0, 0.0, 0.0))
    roots.append(pg_root)

    # --- 11) Prop_Planter_Shrubs (3.6 x 1.1 x 1.05m terracotta planter w/ flowers) ---
    pl_root = make_empty("Prop_Planter_Shrubs", col, location=(94.0, 0.0, 0.0))
    pl_pc = PartCollector(col)
    pl_pc.add(bm_box((0.0, 0.0, 0.06), (3.60, 1.10, 0.12), bevel=0.012), mats["ub_concrete"])
    pl_pc.add(bm_box((0.0, 0.0, 0.30), (3.44, 0.96, 0.38), bevel=0.014), mats["ub_terracotta"])
    pl_pc.add(bm_box((0.0, 0.0, 0.50), (3.56, 1.08, 0.07), bevel=0.012), mats["ub_concrete"])
    pl_pc.add(bm_box((0.0, 0.0, 0.48), (3.24, 0.78, 0.05)), mats["ub_soil"])
    # Lush multi-color layered shrubs & flower mounds
    for cx, cy, cz, rad, mat_key, seed in [
        (-1.25, 0.0, 0.74, (0.48, 0.38, 0.30), "shrub_green_rich", 101),
        (-0.45, 0.04, 0.78, (0.52, 0.40, 0.32), "shrub_green_rich", 102),
        (0.45, -0.04, 0.78, (0.52, 0.40, 0.32), "shrub_green_rich", 103),
        (1.25, 0.0, 0.74, (0.48, 0.38, 0.30), "shrub_green_rich", 104),
        (-0.85, 0.12, 0.72, (0.34, 0.28, 0.26), "shrub_yellow_gold", 105),
        (0.85, -0.10, 0.72, (0.34, 0.28, 0.26), "shrub_yellow_gold", 106),
        (-0.05, 0.16, 0.86, (0.28, 0.24, 0.22), "flower_crimson", 107),
        (-1.05, -0.14, 0.84, (0.24, 0.22, 0.20), "flower_crimson", 108),
        (0.55, 0.14, 0.88, (0.24, 0.20, 0.20), "flower_magenta", 109),
        (1.15, 0.12, 0.82, (0.25, 0.22, 0.20), "flower_magenta", 110),
    ]:
        pl_pc.add(bm_icosphere((cx, cy, cz), rad, subdivisions=2, noise_amp=0.18, seed=seed), mats[mat_key], smooth=True, sharp_angle_deg=None)
    pl_pc.join_as("Planter_Shrubs_Mesh", parent=pl_root, location=(0.0, 0.0, 0.0))
    roots.append(pl_root)

    # --- 12) Prop_Fence_UB_Segment (4.5m modular Pagar Kampus UB) ---
    fn_root = make_empty("Prop_Fence_UB_Segment", col, location=(102.0, 0.0, 0.0))
    fn_pc = PartCollector(col)
    # Majapahit brick pilasters at ends (x = ±2.25m, h = 2.1m)
    for sx in (-1.0, 1.0):
        px = sx * 2.10
        fn_pc.add(bm_box((px, 0.0, 0.14), (0.54, 0.54, 0.28), bevel=0.012), mats["ub_concrete"])
        fn_pc.add(bm_box((px, 0.0, 1.06), (0.44, 0.44, 1.56), bevel=0.014), mats["ub_terracotta"])
        fn_pc.add(bm_box((px, 0.0, 1.88), (0.52, 0.52, 0.09), bevel=0.010), mats["ub_cream_plaster"])
        fn_pc.add(bm_box((px, 0.0, 1.98), (0.48, 0.48, 0.10), bevel=0.010), mats["ub_roof_slate"])
        fn_pc.add(bm_sphere((px, 0.0, 2.08), (0.14, 0.14, 0.08), u_segs=8, v_segs=6), mats["ub_roof_slate"])
    # Low brick base wall (h = 0.65m) + coping cap
    fn_pc.add(bm_box((0.0, 0.0, 0.30), (3.88, 0.28, 0.60), bevel=0.008), mats["ub_terracotta"])
    fn_pc.add(bm_box((0.0, 0.0, 0.63), (3.94, 0.36, 0.08), bevel=0.008), mats["ub_cream_plaster"])
    # Wrought-iron horizontal rails + vertical picket bars w/ spear tips
    for rz in (0.78, 1.62):
        fn_pc.add(bm_box((0.0, 0.0, rz), (3.84, 0.045, 0.045), bevel=0.004), mats["wrought_iron"])
    for k in range(19):
        bx = -1.76 + k * 0.1955
        fn_pc.add(bm_cyl((bx, 0.0, 1.24), 0.014, 1.16, segs=6), mats["wrought_iron"])
        fn_pc.add(bm_tube((bx, 0.0, 1.82), (bx, 0.0, 1.92), 0.020, 0.003, segs=6), mats["ub_gold"])
    fn_pc.join_as("Fence_UB_Mesh", parent=fn_root, location=(0.0, 0.0, 0.0))
    roots.append(fn_root)

    # --- 13) Prop_Halte_UB (5.2 x 2.0 x 2.8m modern UB shuttle shelter) ---
    hl_root = make_empty("Prop_Halte_UB", col, location=(112.0, 0.0, 0.0))
    hl_pc = PartCollector(col)
    # Concrete platform pad
    hl_pc.add(bm_box((0.0, 0.0, 0.05), (5.20, 2.00, 0.10), bevel=0.012), mats["ub_concrete"])
    # Structural dark steel posts & rear cantilevered roof arms
    for px in (-2.25, 0.0, 2.25):
        hl_pc.add(bm_box((px, -0.78, 1.38), (0.12, 0.12, 2.58), bevel=0.012), mats["wrought_iron"])
        hl_pc.add(bm_box((px, 0.06, 2.66), (0.10, 1.82, 0.10), bevel=0.010), mats["wrought_iron"])
    # UB navy roof canopy fascia + warm underside LED strip
    hl_pc.add(bm_box((0.0, 0.08, 2.74), (5.24, 1.98, 0.16), bevel=0.016), mats["ub_navy"])
    hl_pc.add(bm_box((0.0, 1.075, 2.74), (5.26, 0.03, 0.045), bevel=0.006), mats["ub_gold"])
    hl_pc.add(bm_box((0.0, 0.25, 2.645), (4.40, 0.10, 0.025)), mats["lamp_warm_glow"])
    # Glass back panels
    for gx in (-1.125, 1.125):
        hl_pc.add(bm_box((gx, -0.78, 1.38), (2.10, 0.035, 2.00), bevel=0.004), mats["ub_glass"])
    # Side route-map info board on right edge
    hl_pc.add(bm_box((2.25, -0.10, 1.35), (0.08, 1.15, 1.75), bevel=0.010), mats["ub_navy"])
    hl_pc.add(bm_box((2.195, -0.10, 1.35), (0.02, 0.96, 1.38)), mats["qr_panel_white"])
    # Teak slatted passenger bench inside
    for lx in (-1.40, -0.25, 0.90):
        hl_pc.add(bm_box((lx, -0.42, 0.27), (0.06, 0.42, 0.36), bevel=0.006), mats["wrought_iron"])
    for sy in (-0.54, -0.42, -0.30):
        hl_pc.add(bm_box((-0.25, sy, 0.48), (2.60, 0.095, 0.038), bevel=0.006), mats["wood_teak"])
    # Crisp 3D white "HALTE UB" rooftop fascia sign sitting cleanly above the gold stripe (+Y)
    hl_pc.add(bm_box((0.0, 1.02, 2.91), (1.36, 0.08, 0.24), bevel=0.012), mats["ub_navy"])
    hl_pc.add(bm_box((0.0, 1.02, 3.04), (1.38, 0.09, 0.025), bevel=0.004), mats["ub_gold"])
    add_baked_text(
        hl_pc,
        "HalteUBSignText",
        "HALTE UB",
        size=0.145,
        depth=0.022,
        mat=mats["sign_white_3d"],
        location=(0.0, 1.068, 2.91),
        rot_z=math.pi,
        resolution_u=2,
    )
    hl_pc.join_as("Halte_UB_Mesh", parent=hl_root, location=(0.0, 0.0, 0.0))
    roots.append(hl_root)

    # --- 14) Prop_Bollard_Set (4 sleek black/yellow safety bollards @ 1.2m spacing) ---
    bl_root = make_empty("Prop_Bollard_Set", col, location=(120.0, 0.0, 0.0))
    bl_pc = PartCollector(col)
    for bx in (-1.8, -0.6, 0.6, 1.8):
        bl_pc.add(bm_cyl((bx, 0.0, 0.025), 0.115, 0.05, segs=12), mats["ub_concrete"])
        bl_pc.add(bm_tube((bx, 0.0, 0.05), (bx, 0.0, 0.84), 0.068, 0.058, segs=12), mats["wrought_iron"])
        bl_pc.add(bm_cyl((bx, 0.0, 0.68), 0.064, 0.09, segs=12), mats["curb_ub_yellow"])
        bl_pc.add(bm_sphere((bx, 0.0, 0.84), 0.058, u_segs=12, v_segs=8), mats["wrought_iron"])
    bl_pc.join_as("Bollard_Set_Mesh", parent=bl_root, location=(0.0, 0.0, 0.0))
    roots.append(bl_root)

    # --- 15) Prop_TrashBin_Pair (organic green + inorganic yellow campus bins) ---
    tb_root = make_empty("Prop_TrashBin_Pair", col, location=(126.0, 0.0, 0.0))
    tb_pc = PartCollector(col)
    # Steel twin stand frame
    tb_pc.add(bm_box((-0.52, 0.0, 0.03), (0.28, 0.30, 0.06), bevel=0.008), mats["wrought_iron"])
    tb_pc.add(bm_box((0.52, 0.0, 0.03), (0.28, 0.30, 0.06), bevel=0.008), mats["wrought_iron"])
    for sx in (-1.0, 1.0):
        tb_pc.add(bm_cyl((sx * 0.52, 0.0, 0.48), 0.028, 0.90, segs=8), mats["wrought_iron"])
    tb_pc.add(bm_box((0.0, 0.0, 0.92), (1.12, 0.055, 0.055), bevel=0.006), mats["wrought_iron"])
    # Organic (green) & Inorganic (yellow) cylindrical hooded bins
    for sx, bmat in [(-0.28, "ub_mosque_green"), (0.28, "curb_ub_yellow")]:
        tb_pc.add(bm_cyl((sx, 0.0, 0.44), 0.19, 0.62, segs=14), mats[bmat])
        tb_pc.add(bm_cyl((sx, 0.0, 0.76), 0.205, 0.08, segs=14), mats["wrought_iron"])
        tb_pc.add(bm_box((sx, 0.0, 0.84), (0.36, 0.28, 0.14), bevel=0.045), mats[bmat])
        tb_pc.add(bm_box((sx, 0.145, 0.84), (0.22, 0.03, 0.08), bevel=0.006), mats["beam_black"])
    tb_pc.join_as("TrashBin_Pair_Mesh", parent=tb_root, location=(0.0, 0.0, 0.0))
    roots.append(tb_root)

    return roots


# ---------------------------------------------------------------------------
# Selection / Stats / Export
# ---------------------------------------------------------------------------
def collect_hierarchy(root_obj) -> list[bpy.types.Object]:
    objs = [root_obj]
    for ch in root_obj.children:
        objs.extend(collect_hierarchy(ch))
    return objs


def compute_stats(objs: list[bpy.types.Object]):
    deps = bpy.context.evaluated_depsgraph_get()
    mins = Vector((1e9, 1e9, 1e9))
    maxs = Vector((-1e9, -1e9, -1e9))
    tris = 0
    verts = 0
    names = []
    for o in objs:
        names.append(o.name)
        if o.type != "MESH":
            continue
        eval_o = o.evaluated_get(deps)
        me = eval_o.to_mesh()
        me.calc_loop_triangles()
        tris += len(me.loop_triangles)
        verts += len(me.vertices)
        mat_w = o.matrix_world
        for v in me.vertices:
            wc = mat_w @ v.co
            mins.x = min(mins.x, wc.x)
            mins.y = min(mins.y, wc.y)
            mins.z = min(mins.z, wc.z)
            maxs.x = max(maxs.x, wc.x)
            maxs.y = max(maxs.y, wc.y)
            maxs.z = max(maxs.z, wc.z)
        eval_o.to_mesh_clear()
    size = maxs - mins
    return {
        "verts": verts,
        "tris": tris,
        "min": (mins.x, mins.y, mins.z),
        "max": (maxs.x, maxs.y, maxs.z),
        "size": (size.x, size.y, size.z),
        "nodes": names,
    }


def export_hierarchy(roots: list[bpy.types.Object], out_path: Path):
    bpy.ops.object.select_all(action="DESELECT")
    all_objs = []
    for r in roots:
        all_objs.extend(collect_hierarchy(r))
    for o in all_objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = roots[0]
    bpy.context.view_layer.update()
    stats = compute_stats(all_objs)
    export_glb(out_path, selected_only=True, draco=True, draco_level=6)
    size_bytes = out_path.stat().st_size
    stats["bytes"] = size_bytes
    stats["path"] = str(out_path)
    return stats


def snap_root_to_ground(root_obj) -> None:
    bpy.context.view_layer.update()
    st = compute_stats(collect_hierarchy(root_obj))
    min_z = st["min"][2]
    if abs(min_z) > 1e-4:
        for ch in root_obj.children:
            ch.location.z -= min_z
        bpy.context.view_layer.update()


def main():
    ensure_dirs()

    # Export each standalone GLB from a fresh scene so node names NEVER get .001/.002 suffixes!
    specs = [
        ("ub-student.glb", lambda m, c: [build_student(m, c)]),
        ("ub-beam-rover.glb", lambda m, c: [build_beam_rover(m, c)]),
        ("ub-bicycle.glb", lambda m, c: [build_bicycle(m, c)]),
        ("ub-motorcycle.glb", lambda m, c: [build_motorcycle(m, c)]),
        ("ub-props.glb", build_props),
    ]

    total_bytes = 0
    print("\n=== KELILING UB CHARACTER, VEHICLES & PROPS EXPORT REPORT ===")
    for fname, builder in specs:
        reset_scene()
        mats = build_materials()
        col = get_or_create_collection("Asset")
        roots = builder(mats, col)
        for r in roots:
            snap_root_to_ground(r)
        out_path = EXPORTS_DIR / fname
        st = export_hierarchy(roots, out_path)
        total_bytes += st["bytes"]
        sx, sy, sz = st["size"]
        mn = st["min"]
        mx = st["max"]
        print(
            f"[{fname}] {st['bytes']/1024:.1f} KB | tris={st['tris']} | verts={st['verts']} "
            f"| WxDxH={sx:.3f} x {sy:.3f} x {sz:.3f} m "
            f"| z=[{mn[2]:.4f}, {mx[2]:.4f}]"
        )
        print(f"   nodes: {', '.join(st['nodes'])}")
        if fname == "ub-props.glb":
            for r in roots:
                rst = compute_stats(collect_hierarchy(r))
                rsx, rsy, rsz = rst["size"]
                print(
                    f"   - {r.name}: tris={rst['tris']} | pos=({r.location.x:.1f},{r.location.y:.1f},{r.location.z:.1f}) "
                    f"| WxDxH={rsx:.2f} x {rsy:.2f} x {rsz:.2f} m | z=[{rst['min'][2]:.4f}, {rst['max'][2]:.4f}]"
                )

    print(f"TOTAL 5 GLBs: {total_bytes/1024:.1f} KB ({total_bytes/(1024*1024):.3f} MB)")

    # Build combined preview .blend arranged cleanly along X so nothing overlaps visually
    reset_scene()
    mats = build_materials()
    col_student = get_or_create_collection("Student")
    col_vehicles = get_or_create_collection("Vehicles")
    col_props = get_or_create_collection("Props")

    student_root = build_student(mats, col_student)
    beam_root = build_beam_rover(mats, col_vehicles)
    bike_root = build_bicycle(mats, col_vehicles)
    moto_root = build_motorcycle(mats, col_vehicles)
    prop_roots = build_props(mats, col_props)

    for r in [student_root, beam_root, bike_root, moto_root, *prop_roots]:
        snap_root_to_ground(r)

    student_root.location = Vector((-4.0, 0.0, 0.0))
    beam_root.location = Vector((-2.0, 0.0, 0.0))
    bike_root.location = Vector((0.0, 0.0, 0.0))
    moto_root.location = Vector((2.2, 0.0, 0.0))
    for pr in prop_roots:
        pr.location.x += 6.0
    bpy.context.view_layer.update()

    blend_path = save_blend(MODULES_DIR / "ub_character_vehicles.blend")
    print(f"Saved preview blend: {blend_path}")


if __name__ == "__main__":
    main()
