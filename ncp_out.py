"""
Name:    ncp_out
Purpose: Exports Re-Volt collision files (.ncp)

Description:
Exports collision files.
"""

import bpy
import bmesh
import importlib
from math import cos, radians

from mathutils.bvhtree import BVHTree
from . import common
from . import makeitgood
from . import rvstruct

from .common import (
    dprint,
    triangulate_ngons,
    NCP_NOCOLL,
    queue_error,
    DEBUG,
    NCP_PROP_MASK,
    to_revolt_axis,
    to_revolt_coord,
    NCP_QUAD,
    rvbbox_from_verts,
)
from .rvstruct import (
    BoundingBox,
    NCP,
    Plane,
    Polyhedron,
    Vector,
)

# Reload imports if 'bpy' is already in locals (Blender add-on reload)
if "bpy" in locals():
    importlib.reload(common)
    importlib.reload(rvstruct)


# Keep the edge test independent of the requested wall thickness.
EDGE_CLEARANCE = common.to_blender_scale(10)
JOIN_TOLERANCE = common.to_blender_scale(0.05)
# Match the wall slope used by the route collision checks.
WALL_MAX_NORMAL_Z = 0.45
SMOOTH_JOIN = cos(radians(30))


def _smooth_joins(surface, ncp, source, first_new=0):
    """Make adjoining collision polygons end at exactly the same cutting plane.

    Cuts perpendicular to each panel leave a wedge of overlap or empty space
    away from the contact line. Bisecting the angle keeps both driving planes
    intact while giving the two panels opposite sides of one boundary.
    """
    def cutting_plane(loop):
        face = loop.face
        poly = ncp.polyhedra[face[source]]
        # Welding can rotate the loop order. Match by outward direction.
        edge = loop.vert.co - loop.link_loop_next.vert.co
        outward = Vector(data=to_revolt_axis(face.normal.cross(edge).normalized()))
        return max(poly.planes[1:], key=lambda plane: plane.normal.dot(outward))

    changes = []
    for edge in surface.edges:
        if edge.is_boundary:
            continue
        # A vertical support can share this same edge with two ramp panels.
        loops = list(edge.link_loops)
        if len(loops) > 2:
            loops = [loop for loop in loops if loop.face.normal.z >= WALL_MAX_NORMAL_Z]
        if len(loops) != 2:
            continue
        a, b = loops
        indices = a.face[source], b.face[source]
        if min(indices) < 0 or max(indices) < first_new:
            continue
        if a.vert == b.vert or a.face.normal.dot(b.face.normal) < SMOOTH_JOIN:
            continue
        left, right = cutting_plane(a), cutting_plane(b)
        if left.normal.dot(right.normal) > -SMOOTH_JOIN:
            continue
        normal = (left.normal - right.normal).normalize()
        midpoint = (edge.verts[0].co + edge.verts[1].co) * 0.5
        distance = -normal.dot(Vector(data=to_revolt_coord(midpoint)))
        changes.append((left, right, normal, distance))

    # Match every edge against the original cuts before adjusting any of them.
    for left, right, normal, distance in changes:
        left.normal, left.distance = normal, distance
        right.normal, right.distance = normal.scale(-1), -distance


def _thin_walls(surface, wall_depth):
    """Find exposed sheets across object boundaries and disconnected NCP vertices."""
    tree = BVHTree.FromBMesh(surface)

    def exposed(face, edge):
        if not edge.is_boundary:
            return False
        # A T-junction or a small gap from reconstructing a non-planar NCP
        # quad can look like an open edge even though another panel covers it.
        midpoint = (edge.verts[0].co + edge.verts[1].co) * 0.5
        nearby = tree.find_nearest_range(midpoint, EDGE_CLEARANCE)
        return not any(index != face.index for _, _, index, _ in nearby)

    def ramp_support(face, center):
        # Risers under a ramp must not grow a lip across the driving surface.
        # A barrier standing on the same ramp lies above its plane and stays.
        for edge in face.edges:
            midpoint = (edge.verts[0].co + edge.verts[1].co) * 0.5
            for hit, normal, index, _ in tree.find_nearest_range(midpoint, JOIN_TOLERANCE):
                if index == face.index or normal.z < WALL_MAX_NORMAL_Z:
                    continue
                if (center - hit).dot(normal) < -JOIN_TOLERANCE or face.normal.dot(normal) >= SMOOTH_JOIN:
                    return True
        return False

    def eligible(face):
        if abs(face.normal.z) >= WALL_MAX_NORMAL_Z or face.calc_area() < JOIN_TOLERANCE ** 2:
            return False
        center = face.calc_center_median()
        if ramp_support(face, center):
            return False
        # Open-ended boxes still have an opposing wall behind the face.
        # Also check for a close parallel skin on either side of the panel.
        heights = [v.co.z for v in face.verts]
        clearance = max(2 * EDGE_CLEARANCE, wall_depth)
        depth = max(max(heights) - min(heights), clearance)
        for direction, limit in ((-face.normal, depth), (face.normal, clearance)):
            origin = center + direction * JOIN_TOLERANCE
            _, normal, index, _ = tree.ray_cast(origin, direction, limit)
            if normal is not None and index != face.index and abs(normal.dot(face.normal)) > 0.95:
                return False
        return True

    # Start at a free edge, then follow the sheet through subdivisions and
    # triangulation. Never follow a junction down into the deck or hull.
    pending = [f for f in surface.faces if any(exposed(f, e) for e in f.edges)]
    seen = set()
    walls = set()
    while pending:
        face = pending.pop()
        if face in seen:
            continue
        seen.add(face)
        if not eligible(face):
            continue
        walls.add(face)
        for edge in face.edges:
            if edge.is_manifold:
                for neighbor in edge.link_faces:
                    if neighbor not in seen and abs(face.normal.dot(neighbor.normal)) > 0.999:
                        pending.append(neighbor)
    return walls


def _back_vertices(surface, borders, wall_depth):
    """Share a bounded offset at bends, keeping sheets that only touch separate."""
    back = {}
    for vert in surface.verts[:]:
        for start in vert.link_faces:
            if (start, vert) in back:
                continue
            fan = [start]
            direction = start.normal.copy()
            pending = [start]
            while pending:
                face = pending.pop()
                for edge in face.edges:
                    if edge in borders or vert not in edge.verts[:]:
                        continue
                    for other in edge.link_faces:
                        if other not in fan:
                            direction += other.normal
                            fan.append(other)
                            pending.append(other)

            # A miter can grow without bound at a folded or pinched corner.
            # Cap it at 1.5 depths, enough for a right-angle join.
            direction.normalize()
            projection = min(direction.dot(f.normal) for f in fan)
            point = surface.verts.new(vert.co - direction * (wall_depth / max(2 / 3, projection)))
            for f in fan:
                back[f, vert] = point
    return back


def _add_wall_thickness(surface, ncp, wall_depth):
    if not surface.faces:
        return
    bmesh.ops.remove_doubles(surface, verts=surface.verts[:], dist=JOIN_TOLERANCE)
    surface.normal_update()
    surface.faces.index_update()
    source = surface.faces.layers.int["source"]
    _smooth_joins(surface, ncp, source)
    walls = _thin_walls(surface, wall_depth)
    if not walls:
        return

    # Isolate the sheets on the working mesh. The original fronts have already
    # been exported, so only the reversed backs and perimeter go into the NCP.
    other = [f for f in surface.faces if f not in walls]
    bmesh.ops.delete(surface, geom=other, context='FACES')
    borders = {e for e in surface.edges if not e.is_manifold or not e.is_contiguous or
               e.link_faces[0].normal.dot(e.link_faces[1].normal) < -0.01}
    back = _back_vertices(surface, borders, wall_depth)
    for face in surface.faces[:]:
        rear = surface.faces.new([back[face, v] for v in reversed(face.verts[:])])
        rear[source] = face[source]
        for loop in face.loops:
            if loop.edge in borders:
                a, b = loop.vert, loop.link_loop_next.vert
                side = surface.faces.new((b, a, back[face, a], back[face, b]))
                side[source] = face[source]

    # NCP uses one plane per polygon. Split twisted quads at changes of slope.
    surface.normal_update()
    twisted = [f for f in surface.faces if f not in walls and len(f.verts) == 4
               and abs((f.verts[0].co - f.verts[1].co).dot(f.normal)) > JOIN_TOLERANCE]
    if twisted:
        bmesh.ops.triangulate(surface, faces=twisted)
        surface.normal_update()
    first_new = len(ncp.polyhedra)
    for face in surface.faces:
        if face in walls:
            continue
        if face.calc_area() < JOIN_TOLERANCE ** 2:
            face[source] = -1
            continue
        original = ncp.polyhedra[face[source]]
        _add_face(ncp, face, original.material, original.type)
        face[source] = len(ncp.polyhedra) - 1
    _smooth_joins(surface, ncp, source, first_new)


def export_file(filepath, scene):
    print("Exporting NCP to {}...".format(filepath))

    objs = []
    for obj in scene.objects:
        if obj.type != "MESH" or makeitgood.is_helper(obj) or makeitgood.has_flag(obj, "ignore_ncp"):
            continue
        if scene.ncp_export_selected:
            if not obj.select_get():
                continue
        elif any(makeitgood.has_flag(obj, key) for key in ("is_cube", "is_bcube", "is_bbox", "is_mirror_plane")):
            continue
        objs.append(obj)

    if not objs:
        common.queue_error("exporting NCP", "No suitable objects in scene.")
        return
    else:
        dprint("Suitable objects: {}".format(", ".join([o.name for o in objs])))

    ncp = NCP()

    # Determine if a transformation is necessary
    transform = len(objs) != 1 or scene.apply_translation

    surface = bmesh.new() if scene.ncp_thicken_thin_walls else None
    try:
        if surface is not None:
            surface.faces.layers.int.new("source")
        for obj in objs:
            dprint(f"Adding {obj.name} to ncp...")
            editing = obj.data.is_editmode
            bm = bmesh.from_edit_mesh(obj.data).copy() if editing else bmesh.new()
            try:
                if not editing:
                    bm.from_mesh(obj.data)
                if scene.triangulate_ngons:
                    triangulate_ngons(bm)

                # Transform the copy directly, without detaching parented objects.
                matrix = obj.matrix_world.copy()
                if not transform:
                    matrix.translation.zero()
                bm.transform(matrix)
                bm.normal_update()
                add_bm_to_ncp(bm, ncp, surface)
            finally:
                bm.free()
        if surface is not None:
            _add_wall_thickness(surface, ncp, common.to_blender_scale(scene.ncp_wall_thickness))
    finally:
        if surface is not None:
            surface.free()

    ncp.polyhedron_count = len(ncp.polyhedra)
    if not ncp.polyhedron_count:
        raise ValueError("No collision faces to export.")
    if ncp.polyhedron_count > 65535:
        hint = " or disable Thicken Thin Walls" if scene.ncp_thicken_thin_walls else ""
        raise ValueError(f"NCP has {ncp.polyhedron_count:,} faces (limit 65,535). Reduce geometry{hint}.")

    if scene.ncp_export_collgrid:
        dprint("Exporting collision grid...")
        ncp.generate_lookup_grid(grid_size=scene.ncp_collgrid_size)

    with open(filepath, "wb") as f:
        ncp.write(f)


def add_bm_to_ncp(bm, ncp, surface=None):

    # Material and type layers. The preview layer will be ignored.
    material_layer = (
        bm.faces.layers.int.get("Material") or
        bm.faces.layers.int.new("Material")
    )
    type_layer = (
        bm.faces.layers.int.get("NCPType") or
        bm.faces.layers.int.new("NCPType")
    )

    source = surface.faces.layers.int["source"] if surface is not None else None
    for face in bm.faces:

        # Doesn't export if material is NONE
        if face[material_layer] < 0:
            continue

        # Doesn't export if nocoll flag is set (non-RV)
        if face[type_layer] & NCP_NOCOLL:
            dprint("Ignoring polygon due to nocoll flag")
            continue

        # Sets polyhedron properties
        if face[material_layer] > 26:
            print(face[material_layer])
            queue_error("exporting to .ncp", "Invalid material")
            if DEBUG:
                return

        if surface is not None and len(face.verts) <= 4:
            copy = surface.faces.new([surface.verts.new(v.co) for v in face.verts])
            copy[source] = len(ncp.polyhedra)
        _add_face(ncp, face, face[material_layer], face[type_layer])


def _add_face(ncp, face, material, flags):
    """Write originals, backs and rims through the same plane and bounds code."""
    poly = Polyhedron()
    poly.material = material
    poly.type = flags & NCP_PROP_MASK
    if len(face.verts) == 4:
        poly.type |= NCP_QUAD

    verts = [Vector(data=to_revolt_coord(v.co)) for v in face.verts[:4]]
    normal = Vector(data=to_revolt_axis(face.normal)).normalize()
    poly.planes.append(Plane(n=normal, d=-normal.dot(verts[0])))

    for i in reversed(range(len(verts))):
        edge = verts[i] - verts[(i + 1) % len(verts)]
        cutting = normal.cross(edge).normalize()
        poly.planes.append(Plane(n=cutting, d=-cutting.dot(verts[i])))
    while len(poly.planes) < 5:
        poly.planes.append(Plane())

    poly.bbox = BoundingBox(data=rvbbox_from_verts(face.verts))
    ncp.polyhedra.append(poly)
