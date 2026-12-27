"""
Name:    pan_out
Purpose: Exports Re-Volt position node files (.pan)
"""

import heapq

from . import rvstruct
from .common import to_revolt_coord, to_revolt_scale
from .pan_in import pos_connections, pos_index, pos_objects


def pos_distances(objects, finish):
    """Measure remaining distance on actual links, including alternate routes."""
    by_index = {pos_index(obj): obj for obj in objects}
    if not objects:
        return {}, 0.0
    if finish not in by_index:
        finish = pos_index(objects[-1])
    points = {i: obj.matrix_world.translation.copy() for i, obj in by_index.items()}

    def length(a, b):
        return to_revolt_scale((points[a] - points[b]).length)

    # Walk backwards from the finish. Each split uses the shortest remaining
    # path. A node outside this connected route has no distance to the finish.
    distances = {}
    queue = [(0.0, finish)]
    while queue:
        distance, i = heapq.heappop(queue)
        if i in distances:
            continue
        distances[i] = distance
        for prev in pos_connections(by_index[i], "pos_prev_nodes"):
            if prev in points and prev not in distances:
                heapq.heappush(queue, (distance + length(prev, i), prev))

    # On a loop the finish is also the start. Include the first outgoing
    # segment once. On an open route the furthest predecessor is the start.
    laps = [length(finish, i) + distances[i]
            for i in pos_connections(by_index[finish], "pos_next_nodes")
            if i in distances and i != finish]
    return distances, min(laps) if laps else max(distances.values())


def export_file(filepath, scene):
    pos = rvstruct.PosNodes()

    objects = pos_objects(scene)
    if not objects:
        print("No position node objects found.")
        return False

    # File links are record offsets, even after nodes have been deleted in Blender.
    index_map = {pos_index(obj): i for i, obj in enumerate(objects)}
    finish = scene.pos_nodes_start_node
    if finish not in index_map:
        finish = pos_index(objects[-1])
    pos.start_node = index_map[finish]
    distances, pos.total_dist = pos_distances(objects, finish)
    for obj in objects:
        node = rvstruct.PosNode()
        node.position = rvstruct.Vector(data=to_revolt_coord(obj.matrix_world.translation))
        node.distance = distances.get(pos_index(obj), 0.0)
        node.prev = [index_map.get(i, -1) for i in pos_connections(obj, "pos_prev_nodes")]
        node.next = [index_map.get(i, -1) for i in pos_connections(obj, "pos_next_nodes")]
        pos.nodes.append(node)
    if pos.total_dist <= 0:
        pos.total_dist = float(getattr(scene, "pos_nodes_total_dist", scene.get("pos_nodes_total_dist", 0.0)))

    with open(filepath, "wb") as file:
        pos.write(file)

    print(f"Exported {len(pos.nodes)} position nodes to {filepath}")
    return True
