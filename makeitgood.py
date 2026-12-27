"""Build MAKEITGOOD objects from mesh bounds or transfer their game attributes."""

from math import isclose

import bmesh
import bpy
from mathutils import Matrix, Vector

from . import common


# Only game settings belong in the clipboard. Placement, creation order, mesh
# data, material settings and source file paths belong to the destination.
KINDS = {
    "FOB": ("FOB Object", "is_fob_object", "FOB_OBJECTS"),
    "TRI": ("Trigger", "is_trigger", "TRIGGERS"),
    "VIS": ("Visibox", "is_visibox", "VISIBOXES"),
    "TAZ": ("Track Zone", "is_track_zone", "TRACK_ZONES"),
    "FLD": ("Force Field", "is_force_field", "FORCE_FIELDS"),
    "LIT": ("Light", "is_light", "LIGHTS"),
}
FIELDS = {
    "FOB": ("fob_type", "fob_subtype_1", "fob_subtype_2", "fob_subtype_3", "fob_subtype_4"),
    "TRI": ("trigger_type", "flag_low", "flag_high"),
    "VIS": ("visibox_type", "visibox_id"),
    "TAZ": ("track_zone_id",),
    "FLD": (
        "force_field_type", "force_field_shape", "force_field_apply",
        "force_field_direction_mode", "force_field_distribution", "force_field_magnitude",
        "force_field_damping", "force_field_mag_start", "force_field_mag_end",
        "force_field_radius_start", "force_field_radius_end", "force_field_direction",
        "force_field_option", "force_field_raw_type",
    ),
    "LIT": (
        "light_type", "light_world_mode", "light_rgb", "light_reach",
        "light_flicker", "light_flicker_speed", "light_cone",
    ),
}
INDEX = {"FOB": "fob_creation_index", "FLD": "force_field_index", "LIT": "light_creation_index"}
ROUTE_FLAGS = ("is_ai_node", "is_pos_node", "is_ai_node_handle", "is_ai_route_visual", "is_pos_route_visual")


def has_flag(obj, key):
    return bool(obj.get(key) or getattr(obj, key, False))


def kind_of(obj):
    if obj:
        for kind, (_, flag, _) in KINDS.items():
            if has_flag(obj, flag):
                return kind
    return None


def is_helper(obj):
    return bool(kind_of(obj) or any(has_flag(obj, flag) for flag in ROUTE_FLAGS))


def setting(obj, key, default=0):
    # Blender 5 separates RNA storage from the ID properties of older imports.
    if hasattr(obj, key) and obj.is_property_set(key):
        return getattr(obj, key)
    return obj.get(key, getattr(obj, key, default))


def mesh_bounds(obj, axis_aligned=False):
    """Return world center, rotation and full extents, including applied scale and parents."""
    rotation = Matrix.Identity(3) if axis_aligned else obj.matrix_world.to_quaternion().to_matrix()
    return _project_bounds(obj, rotation)


def _project_bounds(obj, rotation):
    matrix = obj.matrix_world
    basis = rotation.transposed() @ matrix.to_3x3()
    corners = [basis @ Vector(corner) for corner in obj.bound_box]
    low = Vector(min(axis) for axis in zip(*corners))
    high = Vector(max(axis) for axis in zip(*corners))
    center = matrix.translation + rotation @ ((high + low) * 0.5)
    # Give planes a thickness of one game unit.
    size = Vector(max(length, common.SCALE) for length in high - low)
    return center, rotation, size


def _direct_axes(obj):
    """Local rotation and scale describe the world axes without decomposition."""
    return (obj.parent is None and not obj.constraints
            and tuple(obj.delta_scale) == (1, 1, 1)
            and not any(obj.delta_rotation_euler)
            and tuple(obj.delta_rotation_quaternion) == (1, 0, 0, 0))


def _box_rotation(obj):
    # Removing a reflection via to_quaternion alone can also turn the box
    # 180 degrees. Undo local scale signs on a copy, never on the position.
    basis = obj.matrix_world.to_3x3()
    for axis, scale in enumerate(obj.scale):
        if scale * obj.delta_scale[axis] < 0:
            basis.col[axis].negate()
    return basis.to_quaternion().to_matrix()


def _box_bounds(obj):
    """World center, rotation matrix and positive full lengths in Blender units."""
    rotation = _box_rotation(obj)
    if obj.type != 'MESH' or not obj.data.vertices:
        return obj.matrix_world.translation, rotation, Vector(abs(v) or common.SCALE for v in obj.scale)
    if obj.get("rv_mig_mesh") or not _direct_axes(obj):
        # A sheared child needs an enclosing box in its world rotation frame.
        return _project_bounds(obj, rotation)

    # Work in local space to avoid round-off from rotating the box out and
    # back. The two opposite corners include edits to the mesh and its origin.
    low, high = Vector(obj.bound_box[0]), Vector(obj.bound_box[6])
    center = obj.matrix_world @ ((low + high) * 0.5)
    size = Vector(abs(length * scale) or common.SCALE
                  for length, scale in zip(high - low, obj.scale))
    return center, rotation, size


def box_transform(obj):
    """TRI and TAZ expect Blender position, Euler rotation and full lengths."""
    center, rotation, size = _box_bounds(obj)
    if (not obj.get("rv_mig_mesh") and _direct_axes(obj)
            and obj.rotation_mode not in {'QUATERNION', 'AXIS_ANGLE'}):
        # Keep the original Euler values bit-for-bit for ordinary boxes.
        return center, obj.rotation_euler, size
    return center, rotation.to_euler(), size


def field_transform(obj):
    """FLD stores half-lengths in its own local axis order."""
    sphere = setting(obj, "force_field_shape", "BOX") == "SPHERE"
    if obj.type != 'MESH' or not obj.data.vertices or (sphere and not obj.get("rv_mig_mesh")):
        # The 13-sided preview rings are not symmetric about their origin.
        scale = obj.scale if _direct_axes(obj) else obj.matrix_world.to_scale()
        return (obj.matrix_world.translation, _box_rotation(obj),
                tuple(abs(v) / common.SCALE for v in scale))
    center, rotation, size = _box_bounds(obj)
    return center, rotation, tuple(size * (0.5 / common.SCALE))


def shadow_transform(obj):
    """Square shadows use the same local axis order as their Blender preview."""
    stored = tuple(abs(v) for v in setting(obj, "light_size", (32, 32, 32)))
    if obj.type != 'MESH' or not obj.data.vertices:
        return obj.matrix_world.translation, _box_rotation(obj), stored
    center, rotation, size = _box_bounds(obj)
    half = tuple(size * (0.5 / common.SCALE))
    if not obj.get("rv_mig_mesh"):
        # The original Create Light used a unit cube at scale 0.32 to
        # represent a 32-unit half-size. Keep untouched old defaults intact.
        if ("light_creation_index" in obj and "light_type" not in obj
                and stored == (32, 32, 32) and half == (16, 16, 16)
                and tuple(obj.bound_box[6]) == (0.5, 0.5, 0.5)):
            return center, rotation, stored
        # Avoid rounding imported float sizes through Blender units twice.
        half = tuple(s if isclose(s, h, rel_tol=1e-6) else h for s, h in zip(stored, half))
    return center, rotation, half


def _defaults(scene, kind):
    if kind == "FOB":
        return {"fob_type": int(scene.selected_fob_object_id)}
    if kind == "TRI":
        return {"trigger_type": int(scene.new_trigger_type)}
    if kind == "VIS":
        return {"visibox_type": scene.visibox_create_type, "visibox_id": scene.visibox_create_id}
    if kind == "TAZ":
        last = max((setting(o, "track_zone_id") for o in scene.objects if has_flag(o, "is_track_zone")), default=-1)
        return {"track_zone_id": last + 1}
    if kind == "FLD":
        return {
            "force_field_type": scene.new_force_field_type,
            "force_field_shape": scene.new_force_field_shape,
            "force_field_option": 0x10000000, "force_field_raw_type": 0x10000000,
        }
    return {"light_type": scene.new_light_type}


def _copy_values(obj, kind):
    values = {}
    for key in FIELDS[kind]:
        value = setting(obj, key)
        if key in {"light_rgb", "force_field_direction"}:
            value = tuple(value)
        values[key] = value
    return values


def _set_values(obj, kind, values):
    from . import tools

    for key in FIELDS[kind]:
        if key.startswith("fob_subtype_"):
            index = int(key[-1])
            value = int(values.get(key, 0))
            display = tools._clamp_fob_subtype_value(obj, index, value)
            # Use valid game defaults for new objects, but preserve raw
            # subtypes copied from an imported FOB, including signed values.
            tools._set_fob_subtype_int(obj, index, value if key in values else display)
            tools._set_fob_subtype_enum(obj, index, str(display))
        elif key == "trigger_type":
            tools.set_trigger_type(obj, int(values[key]))
        elif key == "force_field_raw_type":
            obj[key] = int(values[key])
        elif key in values or kind == "TRI":
            value = values.get(key, 0)
            setattr(obj, key, value)
            if kind in {"FOB", "TRI", "VIS", "TAZ"}:
                obj[key] = value
        else:
            obj.property_unset(key)


def _mesh_copy(source, kind, mode):
    name = f"{kind}_{source.name}"
    if mode == "COPY":
        # Bake evaluated geometry into an independent mesh without copying any
        # Re-Volt roles, constraints or object-level custom properties.
        mesh = bpy.data.meshes.new_from_object(source)
        obj = bpy.data.objects.new(name, mesh)
        # A non-uniformly scaled parent can shear the child. Bake the part
        # Blender cannot represent in an unparented object transform.
        center, rotation, _ = mesh_bounds(source)
        matrix = rotation.to_4x4()
        matrix.translation = center
        mesh.transform(matrix.inverted() @ source.matrix_world)
        obj.matrix_world = matrix
        return obj

    center, rotation, size = mesh_bounds(source, axis_aligned=kind == "VIS")
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.delete(bm, geom=bm.faces[:], context="FACES_ONLY")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = center
    obj.rotation_euler = rotation.to_euler()
    obj.scale = size
    return obj


def _assign(context, obj, kind, values):
    scene = context.scene
    old_kind = kind_of(obj)
    _, flag, collection_name = KINDS[kind]
    collection = bpy.data.collections.get(collection_name) or bpy.data.collections.new(collection_name)
    if collection not in scene.collection.children_recursive:
        scene.collection.children.link(collection)
    if obj.name not in collection.objects:
        collection.objects.link(obj)
    for other, (_, other_flag, other_collection) in KINDS.items():
        if other != kind and has_flag(obj, other_flag):
            obj.pop(other_flag, None)
            if hasattr(obj, other_flag):
                setattr(obj, other_flag, False)
            old = bpy.data.collections.get(other_collection)
            if old and obj.name in old.objects:
                old.objects.unlink(obj)

    if old_kind != kind:
        obj["rv_mig_mesh"] = True
        obj.display_type = "WIRE"
        obj.show_in_front = True
        obj.hide_render = True
    if kind in INDEX:
        key = INDEX[kind]
        used = {o.get(key, -1) for o in bpy.data.objects if o != obj and has_flag(o, flag)}
        if old_kind != kind or key not in obj or obj[key] in used:
            obj[key] = 1 + max(used, default=-1)
            if hasattr(obj, key):
                setattr(obj, key, obj[key])
    obj[flag] = True
    if hasattr(obj, flag):
        setattr(obj, flag, True)
    _set_values(obj, kind, values)


def apply_to_mesh(operator, context, kind, values, mode="IN_PLACE"):
    source = context.active_object
    if context.mode != "OBJECT" or not source or source.type != "MESH":
        operator.report({"WARNING"}, "Select a mesh in Object Mode.")
        return {"CANCELLED"}
    if mode == "IN_PLACE" and (not source.is_editable or any(
        has_flag(source, key) for key in (*ROUTE_FLAGS, "is_instance", "is_mirror_plane", "is_hull_convex", "is_hull_sphere")
    )):
        operator.report({"WARNING"}, "Use a mesh copy or bounds for linked objects, nodes and other special objects.")
        return {"CANCELLED"}
    evaluated = source.evaluated_get(context.evaluated_depsgraph_get())
    if not evaluated.data.vertices:
        operator.report({"WARNING"}, "The mesh has no vertices to bound.")
        return {"CANCELLED"}
    if kind == "TAZ" and values["track_zone_id"] > 1023:
        operator.report({"WARNING"}, "No higher track zone ID is available. Copy an existing zone to reuse its ID.")
        return {"CANCELLED"}
    obj = source if mode == "IN_PLACE" else _mesh_copy(evaluated, kind, mode)
    _assign(context, obj, kind, values)
    if obj != source:
        if kind == "FOB":
            from .tools import rename_fob_object_with_type
            rename_fob_object_with_type(obj)
        for selected in context.selected_objects:
            selected.select_set(False)
        context.view_layer.update()
        if obj.name in context.view_layer.objects:
            obj.select_set(True)
            context.view_layer.objects.active = obj
    operator.report({"INFO"}, f"Applied {KINDS[kind][0]} settings to {obj.name}.")
    return {"FINISHED"}


class MakeItGoodFromMesh(bpy.types.Operator):
    bl_idname = "object.makeitgood_from_mesh"
    bl_label = "MAKEITGOOD from Mesh"
    bl_description = "Apply the chosen game type to the active mesh or create a fitted copy in its place"
    bl_options = {"REGISTER", "UNDO"}

    mode: bpy.props.EnumProperty(items=[
        ("BOUNDS", "Bounding Box", "Create a wire box around the evaluated mesh"),
        ("COPY", "Duplicate Mesh", "Create an independent copy including visible modifiers"),
        ("IN_PLACE", "Convert in Place", "Use the active mesh itself and exclude it from world and collision export"),
    ])

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and context.active_object is not None and context.active_object.type == "MESH"

    def execute(self, context):
        kind = context.scene.mig_mesh_type
        return apply_to_mesh(self, context, kind, _defaults(context.scene, kind), self.mode)


class CopyMakeItGood(bpy.types.Operator):
    bl_idname = "object.copy_makeitgood"
    bl_label = "Copy Attributes"
    bl_description = "Copy the active MAKEITGOOD object's game settings without its position, size or creation index"

    @classmethod
    def poll(cls, context):
        return kind_of(context.active_object) is not None

    def execute(self, context):
        obj = context.active_object
        kind = kind_of(obj)
        context.window_manager["rv_mig_clipboard"] = {"kind": kind, "values": _copy_values(obj, kind)}
        self.report({"INFO"}, f"Copied {KINDS[kind][0]} settings from {obj.name}.")
        return {"FINISHED"}


class PasteMakeItGood(bpy.types.Operator):
    bl_idname = "object.paste_makeitgood"
    bl_label = "Paste Attributes"
    bl_description = "Convert the active mesh in place using the copied game type and settings"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(MakeItGoodFromMesh.poll(context) and context.window_manager.get("rv_mig_clipboard"))

    def execute(self, context):
        clipboard = context.window_manager["rv_mig_clipboard"]
        return apply_to_mesh(self, context, clipboard["kind"], clipboard["values"].to_dict())


def draw_clipboard(layout, context):
    clipboard = context.window_manager.get("rv_mig_clipboard")
    row = layout.row(align=True)
    row.operator("object.copy_makeitgood", text="Copy Attributes", icon="COPYDOWN")
    label = "Paste " + KINDS[clipboard["kind"]][0] if clipboard else "Paste Attributes"
    row.operator("object.paste_makeitgood", text=label, icon="PASTEDOWN")


def register():
    bpy.types.Scene.mig_mesh_type = bpy.props.EnumProperty(
        name="Game Type", items=[(k, v[0], v[2]) for k, v in KINDS.items()],
    )
    for cls in (MakeItGoodFromMesh, CopyMakeItGood, PasteMakeItGood):
        bpy.utils.register_class(cls)


def unregister():
    for cls in (PasteMakeItGood, CopyMakeItGood, MakeItGoodFromMesh):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.mig_mesh_type
