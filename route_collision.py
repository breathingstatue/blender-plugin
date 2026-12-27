"""World-space collision queries shared by the AI and position route tools."""

import os
import struct

import bpy
from mathutils import Vector, geometry
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

from . import common, fin_in, ncp_in, rvstruct

# Stock tracks include low doorways. Test the driving clearance everywhere
# and keep additional headroom along the lane boundaries where possible.
DRIVING_HEIGHT = 1.10
EDGE_HEIGHT = 1.96
GROUND_MARGIN = 0.08


def _instance_faces(path, transform):
    # Use the same resolver and transforms as a FIN instance NCP import.
    # No objects, materials or temporary meshes are added to the scene.
    with open(path, "rb") as stream:
        instances = rvstruct.Instances(stream).instances
    folder = os.path.dirname(path)
    filenames = os.listdir(folder)
    cache = {}
    for instance in instances:
        if instance.flag & common.FIN_NO_OBJECT_COLLISION:
            continue
        name = instance.name.lower()
        if not name:
            continue
        filename = fin_in.instance_filename(filenames, name, ".ncp")
        if not filename:
            continue
        if filename not in cache:
            with open(os.path.join(folder, filename), "rb") as stream:
                cache[filename] = [
                    [Vector(verts[i].data) for i in indices]
                    for poly, verts, indices in ncp_in.collision_faces(rvstruct.NCP(stream))
                    if not poly.type & (common.NCP_CAMERA_ONLY | common.NCP_NOCOLL)
                ]
        matrix = common.to_trans_matrix(instance.or_matrix)
        matrix.translation = common.to_blender_coord(instance.position)
        matrix = transform @ matrix
        yield [[matrix @ p for p in face] for face in cache[filename]]


def build_collision(context, objects):
    """Combine the level and its instances once, including any edits in Blender."""
    depsgraph = context.evaluated_depsgraph_get()
    vertices, faces = [], []
    instance_count = 0
    use_fin = context.scene.ai_nodes_use_fin and not any(o.get("fin_instance_collision_source") for o in objects)
    for obj in objects:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.data
        matrix = evaluated.matrix_world
        offset = len(vertices)
        vertices.extend(matrix @ v.co for v in mesh.vertices)
        flags = mesh.attributes.get("NCPType")
        for face in mesh.polygons:
            if flags and flags.domain == 'FACE' and flags.data[face.index].value & (common.NCP_CAMERA_ONLY | common.NCP_NOCOLL):
                continue
            faces.append(tuple(offset + i for i in face.vertices))

        source = str(obj.get("source_path", ""))
        if not use_fin or not source.lower().endswith(".ncp"):
            continue
        path = os.path.splitext(bpy.path.abspath(source))[0] + ".fin"
        if not os.path.isfile(path):
            continue
        try:
            for polygons in _instance_faces(path, matrix):
                for points in polygons:
                    faces.append(tuple(range(len(vertices), len(vertices) + len(points))))
                    vertices.extend(points)
                instance_count += 1
        except (OSError, ValueError, struct.error, IndexError) as error:
            common.queue_error("Route collision", f"Could not read all instances from {path}: {error}")
    return RouteCollision(vertices, faces, instance_count) if faces else None


# A closed volume tests the floor, roof and all four sides between gates.
_PRISM = ((0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7),
          (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))


class RouteCollision:
    def __init__(self, vertices, faces, instance_count=0):
        self.instance_count = instance_count
        self.surface = BVHTree.FromPolygons(vertices, faces)
        walls = [f for f in faces if abs(geometry.normal([vertices[i] for i in f]).z) < 0.45]
        self.walls = BVHTree.FromPolygons(vertices, walls) if walls else None
        if not walls:
            return

        # A short raised barrier can be wholly enclosed by a lane volume.
        # For enclosed faces one representative vertex per face suffices.
        self.wall_points = KDTree(len(walls))
        for index, face in enumerate(walls):
            self.wall_points.insert(vertices[face[0]], index)
        self.wall_points.balance()

    def blocked(self, corners, height=DRIVING_HEIGHT):
        """Sweep a segment or lane footprint through the full clearance height.

        A few parallel rays can pass on either side of a post. Keeping walls
        separate also prevents a floor hit from masking a wall farther on.
        """
        if self.walls is None:
            return False
        verts = [(p.x, p.y, p.z + z) for z in (GROUND_MARGIN, height) for p in corners]
        indices = _PRISM if len(corners) == 4 else ((0, 1, 3, 2),)
        if self.walls.overlap(BVHTree.FromPolygons(verts, indices)):
            return True
        if len(corners) != 4:
            return False
        a, b, c, d = corners
        center = (a + b + c + d) * 0.25
        center.z += height * 0.5
        radius = max((center - p).length for p in corners) + height
        down = Vector((0, 0, -1))
        for point, _, _ in self.wall_points.find_range(center, radius):
            for other in (b, d):
                floor = geometry.intersect_ray_tri(a, c, other, down, point)
                if floor is not None and GROUND_MARGIN < point.z - floor.z < height:
                    return True
        return False
