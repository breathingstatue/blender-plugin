"""
Name:    operators2
Purpose: Shadow, texture animation, vertex color, and shader bake operators.
"""

import bpy
import bmesh
import math
import mathutils
from mathutils import Vector as BlenderVector

from . import rvstruct
from .layers import get_base_name_for_layers
from .common import FACE_TEXANIM, TEX_PAGES_MAX, msg_box
from .texanim import copy_frame_to_uv, copy_uv_to_frame, update_ta_current_frame


MIN_GAME_VISIBLE_RGB = 1.0 / 255.0


def _fill_vertex_color_layer(layer, color):
    for loop in layer.data:
        loop.color = color


def _get_vertex_color_layer(mesh, layer_name):
    vcols = getattr(mesh, "vertex_colors", None)
    if vcols:
        layer = vcols.get(layer_name)
        if layer:
            return layer

    color_attrs = getattr(mesh, "color_attributes", None)
    if color_attrs:
        for attr in color_attrs:
            if attr.name == layer_name and getattr(attr, "domain", "CORNER") == "CORNER":
                return attr

    return None


def _new_vertex_color_layer(mesh, layer_name):
    color_attrs = getattr(mesh, "color_attributes", None)
    if color_attrs:
        try:
            return color_attrs.new(name=layer_name, type='BYTE_COLOR', domain='CORNER')
        except TypeError:
            pass

    vcols = getattr(mesh, "vertex_colors", None)
    if vcols:
        return vcols.new(name=layer_name)

    raise RuntimeError(f"Mesh {mesh.name!r} does not support vertex color layers")


def _ensure_vertex_color_layer(mesh, layer_name):
    layer = _get_vertex_color_layer(mesh, layer_name)
    if layer:
        return layer

    layer = _new_vertex_color_layer(mesh, layer_name)
    _fill_vertex_color_layer(layer, (1.0, 1.0, 1.0, 1.0))
    return layer


def _remove_vertex_color_layers(mesh, *layer_names):
    """Remove color layers by fresh name lookup to avoid stale layer handles."""
    color_attrs = getattr(mesh, "color_attributes", None)
    vcols = getattr(mesh, "vertex_colors", None)
    if not color_attrs and not vcols:
        return

    for layer_name in layer_names:
        if not layer_name:
            continue

        if color_attrs:
            while True:
                layer = None
                for attr in color_attrs:
                    if attr.name == layer_name:
                        layer = attr
                        break
                if not layer:
                    break
                color_attrs.remove(layer)

        if vcols:
            while True:
                layer = vcols.get(layer_name)
                if not layer:
                    break
                vcols.remove(layer)


def _iter_vertex_color_layers(mesh):
    seen = set()
    vcols = getattr(mesh, "vertex_colors", None)
    if vcols:
        for layer in vcols:
            seen.add(layer.name)
            yield layer

    color_attrs = getattr(mesh, "color_attributes", None)
    if color_attrs:
        for attr in color_attrs:
            if attr.name not in seen and getattr(attr, "domain", "CORNER") == "CORNER":
                yield attr


def _remove_temp_bake_layers(mesh):
    temp_names = [
        layer.name
        for layer in _iter_vertex_color_layers(mesh)
        if layer.name in {"TempBakeAO", "TempBakeDirect"}
        or layer.name.startswith("TempBakeAO.")
        or layer.name.startswith("TempBakeDirect.")
    ]
    _remove_vertex_color_layers(mesh, *temp_names)


def _clamp01(value):
    return max(0.0, min(1.0, float(value)))


def _visible_game_rgb(value):
    value = _clamp01(value)
    if value <= 0.0:
        return MIN_GAME_VISIBLE_RGB
    return max(value, MIN_GAME_VISIBLE_RGB)


def _blend_baked_vertex_color(
    original_color,
    ao_color,
    direct_color,
    shadow_strength,
    light_strength,
    alpha,
    overwrite_colours=False,
):
    shadow_amount = _clamp01(float(shadow_strength) / 10.0)
    light_amount = max(0.0, float(light_strength))

    rgb = []
    for channel in range(3):
        original = 1.0 if overwrite_colours else _clamp01(original_color[channel])
        direct = _clamp01(direct_color[channel])
        shadow_factor = (1.0 - shadow_amount) + (shadow_amount * _clamp01(ao_color[channel]))

        if light_amount <= 1.0:
            light_factor = (1.0 - light_amount) + (light_amount * direct)
        else:
            light_factor = direct * light_amount

        value = original * shadow_factor * light_factor
        rgb.append(_visible_game_rgb(value))

    return rgb + [_clamp01(alpha)]


def _vertex_color_layer_stats(mesh, layer_name):
    layer = _get_vertex_color_layer(mesh, layer_name)
    if not layer:
        return f"{layer_name}: missing"

    count = len(layer.data)
    if count == 0:
        return f"{layer_name}: empty"

    mins = [1.0, 1.0, 1.0]
    maxs = [0.0, 0.0, 0.0]
    sums = [0.0, 0.0, 0.0]
    for loop in layer.data:
        color = loop.color
        for channel in range(3):
            value = float(color[channel])
            mins[channel] = min(mins[channel], value)
            maxs[channel] = max(maxs[channel], value)
            sums[channel] += value

    avgs = [value / count for value in sums]
    return (
        f"{layer_name}: count={count} "
        f"avg=({avgs[0]:.4f}, {avgs[1]:.4f}, {avgs[2]:.4f}) "
        f"min=({mins[0]:.4f}, {mins[1]:.4f}, {mins[2]:.4f}) "
        f"max=({maxs[0]:.4f}, {maxs[1]:.4f}, {maxs[2]:.4f})"
    )


def _debug_bake_layer(mesh, layer_name, label):
    print(f"[BakeVertexDebug] {label} | {_vertex_color_layer_stats(mesh, layer_name)}")


def _debug_active_color_layers(mesh, label):
    vcols = getattr(mesh, "vertex_colors", None)
    legacy_active = getattr(getattr(vcols, "active", None), "name", None) if vcols else None

    color_attrs = getattr(mesh, "color_attributes", None)
    attr_active = getattr(getattr(color_attrs, "active", None), "name", None) if color_attrs else None
    print(
        f"[BakeVertexDebug] {label} | "
        f"vertex_colors.active={legacy_active!r} color_attributes.active={attr_active!r}"
    )


def _set_active_vertex_color_layer(mesh, layer_name):
    restored = False

    vcols = getattr(mesh, "vertex_colors", None)
    if vcols:
        layer = vcols.get(layer_name)
        if layer:
            vcols.active = layer
            restored = True

    color_attrs = getattr(mesh, "color_attributes", None)
    if color_attrs:
        for attr in color_attrs:
            if attr.name == layer_name:
                try:
                    color_attrs.active = attr
                    restored = True
                except Exception:
                    pass

                if hasattr(color_attrs, "active_render"):
                    try:
                        color_attrs.active_render = attr
                    except Exception:
                        pass

                if hasattr(color_attrs, "active_color_index"):
                    try:
                        color_attrs.active_color_index = color_attrs.find(attr.name)
                    except Exception:
                        pass

                if hasattr(color_attrs, "active_index"):
                    try:
                        color_attrs.active_index = color_attrs.find(attr.name)
                    except Exception:
                        pass
                break

    return restored


"""
SHADOW -----------------------------------------------------------------------
"""

class BakeShadow(bpy.types.Operator):
    bl_idname = "lighttools.bake_shadow"
    bl_label = "Bake Shadow"
    bl_description = "Creates a shadow plane beneath the selected object"

    for_export: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    def check_for_selected(self, context):
        """Checks if exactly one object is selected and it is the car's body. If not, prompts the user."""
        selected_objects = context.selected_objects
    
        # Check if no objects are selected
        if not selected_objects:
            msg_box("Select Car first", "INFO")
            return False  # Indicates that the operation should be canceled

        # Check if multiple objects are selected
        if len(selected_objects) > 1:
            msg_box("Select Car's body only", "INFO")
            return False  # Indicates that the operation should be canceled
        return True  # Indicates that there are selected objects and the operation can continue

    def create_unique_material(self, base_name="ShadowMaterial"):
        material_name = base_name
        index = 1
        while material_name in bpy.data.materials:
            material_name = f"{base_name}.{index:03d}"
            index += 1
        new_material = bpy.data.materials.new(name=material_name)
        new_material.use_nodes = True
        return new_material, material_name

    def assign_texture_to_material(self, mat, image):
        """Assigns a texture image to the material for baking."""
        nodes = mat.node_tree.nodes
        links = mat.node_tree.links

        # Add image texture node
        tex_image_node = nodes.new('ShaderNodeTexImage')
        tex_image_node.image = image
        links.clear()  # Clear existing links to avoid any issues

        # Set the image node as active for baking
        mat.node_tree.nodes.active = tex_image_node

    def bake_and_process(self, context, margin, texture_name_suffix, material, threshold):
        shadow_resolution = int(context.scene.shadow_resolution) * 2
        shadow_tex = bpy.data.images.new(f"Shadow_{texture_name_suffix}", width=shadow_resolution, height=shadow_resolution, alpha=True)

        shadow_tex.colorspace_settings.name = 'Non-Color'
        # White AO is empty space; an unbaked texel must never invert into a shadow.
        shadow_tex.generated_color = (1.0, 1.0, 1.0, 1.0)

        # Assign bake texture and get node
        tex_image_node = material.node_tree.nodes.new('ShaderNodeTexImage')
        tex_image_node.image = shadow_tex
        tex_image_node.name = "AO_BakeTarget"
        material.node_tree.nodes.active = tex_image_node

        # The rectangular plane must occupy the entire square texture. An
        # aspect-preserving unwrap leaves a large unbaked region in the image.
        shadow_obj = context.active_object
        if shadow_obj.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.select_all(action='DESELECT')
        context.view_layer.objects.active = shadow_obj
        shadow_obj.select_set(True)
        mesh = shadow_obj.data
        uv = mesh.uv_layers.active or mesh.uv_layers.new(name='UVMap')
        xs, ys = [v.co.x for v in mesh.vertices], [v.co.y for v in mesh.vertices]
        left, bottom = min(xs), min(ys)
        width, height = max(xs)-left, max(ys)-bottom
        if width <= 0 or height <= 0:
            raise ValueError('Shadow plane has no usable area.')
        for loop in mesh.loops:
            vertex = mesh.vertices[loop.vertex_index].co
            uv.data[loop.index].uv = ((vertex.x-left)/width, (vertex.y-bottom)/height)
        mesh.update()
        bake = context.scene.render.bake
        selected_to_active, previous_margin = bake.use_selected_to_active, bake.margin
        try:
            bake.use_selected_to_active = False
            bake.margin = 0
            print("[DEBUG] Baking AO...")
            bpy.ops.object.bake(type='AO')
        finally:
            bake.use_selected_to_active = selected_to_active
            bake.margin = previous_margin
        print("[DEBUG] AO bake done")

        self.fast_shadow_post_process(shadow_tex, threshold,
            int(context.scene.shadow_resolution), context.scene.shadow_density,
            context.scene.shadow_edge_softness)

        return shadow_tex

    def fast_shadow_post_process(self, image, threshold, output_size, density, softness):
        from .shadow_processing import shadow_pixels
        import numpy as np
        width, height = image.size
        pixels = np.empty(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        result = shadow_pixels(pixels, width, height, threshold, output_size, density, softness)
        image.scale(output_size, output_size)
        image.pixels.foreach_set(result)
        image.update()

    def assign_final_texture(self, shadow_plane, shadow_tex):
        """Assigns the final baked shadow texture to the shadow plane."""
        mat = shadow_plane.active_material
        nodes = mat.node_tree.nodes
        links = mat.node_tree.links

        # Reuse or create Image Texture node
        tex_image_node = nodes.get("FinalShadowTex") or nodes.new('ShaderNodeTexImage')
        tex_image_node.name = "FinalShadowTex"
        tex_image_node.image = shadow_tex

        # Reuse or find BSDF node
        bsdf_node = nodes.get("Principled BSDF")
        if not bsdf_node:
            for node in nodes:
                if node.type == 'BSDF_PRINCIPLED':
                    bsdf_node = node
                    break

        # Connect texture to Base Color
        if bsdf_node:
            links.new(tex_image_node.outputs['Color'], bsdf_node.inputs['Base Color'])

        mat.use_nodes = True

    def bake_shadow(self, context):
        from .tools import map_strength_to_threshold
        
        original_active = context.view_layer.objects.active
        scene = context.scene
        original_engine = scene.render.engine
        from .car_parts import find_body
        shadow_owner = find_body()

        print("[DEBUG] Starting BakeShadow operator")
        
        # Check for selected objects
        if not self.check_for_selected(context):
            return {'CANCELLED'}

        # Use shadow quality from scene
        print("[DEBUG] Setting Cycles render settings")
        scene.render.engine = 'CYCLES'
        scene.cycles.samples = int(scene.shadow_quality)
        scene.cycles.max_bounces = 1
        scene.cycles.diffuse_bounces = 0
        scene.cycles.glossy_bounces = 0
        scene.cycles.transmission_bounces = 0
        scene.cycles.transparent_max_bounces = 0
        scene.cycles.volume_bounces = 0

        # Proceed with baking if objects are selected
        shade_obj = context.selected_objects[0]

        # Setup light
        lamp_data_pos = bpy.data.lights.new(name="ShadePositive", type="AREA")
        lamp_data_pos.energy = 1000.0
        lamp_data_pos.size = 2.0
        lamp_positive = bpy.data.objects.new(name="ShadePositive", object_data=lamp_data_pos)
        scene.collection.objects.link(lamp_positive)
        
        print("[DEBUG] Light setup complete")

        from .car_parts import is_car_part, is_collision_part
        if shadow_owner is not None:
            all_objs = [obj for obj in scene.objects if obj.type == 'MESH'
                        and is_car_part(obj) and not is_collision_part(obj) and not obj.hide_render]
        else:
            all_objs = [obj for obj in [shade_obj, *shade_obj.children_recursive]
                        if obj.type == 'MESH' and not is_collision_part(obj) and not obj.hide_render]
        points = [obj.matrix_world @ BlenderVector(corner) for obj in all_objs for corner in obj.bound_box]
        if not points:
            raise ValueError('No visible car meshes are available for shadow baking.')
        far_left, far_right = min(p.x for p in points), max(p.x for p in points)
        far_back, far_front = min(p.y for p in points), max(p.y for p in points)
        far_bottom, far_top = min(p.z for p in points), max(p.z for p in points)

        dim_x = abs(far_left - far_right)
        dim_y = abs(far_front - far_back)

        loc = ((far_right + far_left) / 2, (far_front + far_back) / 2, far_bottom)

        object_height = far_top - far_bottom
        light_height = far_top + object_height * 0.5
        lamp_positive.location = (loc[0], loc[1], light_height)
        lamp_positive.rotation_euler = (math.radians(0), 0, 0)

        # Ensure we're in object mode before running selection
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        # Deselect all objects
        bpy.ops.object.select_all(action='DESELECT')
        
        print("[DEBUG] Bounds calculated, creating shadow plane")

        bpy.ops.mesh.primitive_plane_add(size=1, enter_editmode=False, align='WORLD', location=loc)
        shadow_plane = context.active_object
        shadow_plane.name = 'ShadowPlane'

        # Fit the bake plane to the complete car, including unparented wheels.
        # SHADOWTABLE describes this exact plane, relative to the body origin.
        from .common import to_revolt_scale
        # A square world-space projection preserves the car's proportions in
        # the square bitmap instead of stretching its footprint to fill it.
        width = length = max(dim_x, dim_y, .001) * 1.5
        shadow_plane.scale.x = width
        shadow_plane.scale.y = length
        origin = (shadow_owner or shade_obj).matrix_world.translation
        sleft = to_revolt_scale(loc[0] - width / 2 - origin.x)
        sright = to_revolt_scale(loc[0] + width / 2 - origin.x)
        sfront = to_revolt_scale(loc[1] + length / 2 - origin.y)
        sback = to_revolt_scale(loc[1] - length / 2 - origin.y)
        sheight = to_revolt_scale(loc[2] - origin.z)
        shtable = ";)SHADOWTABLE {:.4f} {:.4f} {:.4f} {:.4f} {:.4f}".format(
            sleft, sright, sfront, sback, sheight)
        scene["shadow_table"] = shtable
        scene.shadow_table = shtable

        print(f"[DEBUG] ShadowPlane created at {shadow_plane.location}")

        # Apply scale
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

        print("[DEBUG] Applying material")
        mat, material_name = self.create_unique_material("ShadowMaterial")
        shadow_plane.data.materials.append(mat)

        # Prepare for first bake
        context.view_layer.objects.active = shadow_plane
        shadow_plane.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')

        # First bake
        strength = bpy.context.scene.shadow_strength
        threshold = map_strength_to_threshold(strength)
        print(f"[DEBUG] Mapped shadow_strength={strength} → threshold={threshold}")
        shadow_tex1 = self.bake_and_process(
            context,
            margin=0.01,
            texture_name_suffix="Bake1",
            material=mat,
            threshold=threshold
        )

        # Export the processed AO mask directly. A second lit bake would alter
        # its grayscale density and is unnecessary after filtering/downsampling.
        blurred_texture_image = shadow_tex1
        blurred_texture_image.name = 'shadow'
        blurred_texture_image.pack()
        self.assign_final_texture(shadow_plane, blurred_texture_image)
        # The preview plane is removed below, so retain an explicit reference
        # for Export Car instead of relying on mesh material discovery.
        blurred_texture_image.use_fake_user = True
        scene['rv_shadow_image'] = blurred_texture_image
        scene['rv_shadow_table'] = shtable
        if shadow_owner is not None:
            shadow_owner['rv_shadow_image'] = blurred_texture_image
            shadow_owner['rv_shadow_table'] = shtable
        print(f"[DEBUG] Processed shadow ready: {blurred_texture_image.name}")

        print("[DEBUG] Cleanup phase started")

        # Remove ShadowPlane after baking is done
        bpy.data.objects.remove(shadow_plane, do_unlink=True)

        # Cleanup
        bpy.data.objects.remove(lamp_positive)
        scene.render.engine = original_engine
        
        print("[DEBUG] BakeShadow operator complete")

        # Deselect objects
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.select_all(action='DESELECT')

    def restore_selection(self, context, original_selection, original_active):
        """Restores the original selection and active object after baking."""
        # Deselect all objects first
        bpy.ops.object.select_all(action='DESELECT')
        
        # Reselect the original objects
        for obj in original_selection:
            obj.select_set(True)
            
        # Restore the original active object
        context.view_layer.objects.active = original_active

    def execute(self, context):
        if not self.check_for_selected(context):
            return {'CANCELLED'}

        original_active = context.view_layer.objects.active
        original_selection = context.selected_objects[:]

        self.bake_shadow(context)

        self.restore_selection(context, original_selection, original_active)

        # Replace confirm_shadow_save with a message box
        if not self.for_export:
            msg_box("'shadow' has been baked and\n can be found in the Texture Images list.", "INFO")

        return {"FINISHED"}
    
class BakeVertex(bpy.types.Operator):
    """Bake lighting to vertex colors and apply changes to the _Col material."""
    bl_idname = "object.bake_vertex"
    bl_label = "Bake Light to Vertex Color"
    bl_options = {'REGISTER', 'UNDO'}
    
    shadow_strength: bpy.props.FloatProperty(
        name="Shadow Strength",
        description="Strength of the shadows",
        default=5.0,
        min=0.0,
        max=10.0
    )

    light_strength: bpy.props.FloatProperty(
        name="Light Strength",
        description="Strength of the light rays",
        default=0.5,
        min=0.0,
        max=10.0
    )

    overwrite_colours: bpy.props.BoolProperty(
        name="Overwrite Colours",
        description="Bake grayscale lighting instead of preserving the current vertex colours",
        default=False
    )
    
    samples: bpy.props.IntProperty(
        name="Samples",
        description="Number of samples for baking",
        default=512,
        min=1,
        max=5000
    )
    
    def get_base_name_for_layers(self, obj):
        return get_base_name_for_layers(obj)[0]

    def execute(self, context):
        scene = context.scene
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            self.report({'WARNING'}, "Active object is not a mesh")
            return {'CANCELLED'}

        # Check if the object is in Object mode
        if obj.mode != 'OBJECT':
            self.report({'WARNING'}, "You must be in Object Mode to bake vertex colors.")
            msg_box("You must be in Object Mode to bake vertex colors.", 'ERROR')
            return {'CANCELLED'}

        # Ensure the object has a vertex color layer named 'Col'
        vc_layer = _ensure_vertex_color_layer(obj.data, 'Col')
        _set_active_vertex_color_layer(obj.data, 'Col')

        # Preserve the original vertex colors
        original_vcols = [loop.color[:] for loop in vc_layer.data]

        # Create temporary vertex color layers for baking
        _remove_temp_bake_layers(obj.data)
        temp_ao_vc_layer = _new_vertex_color_layer(obj.data, 'TempBakeAO')
        temp_direct_vc_layer = _new_vertex_color_layer(obj.data, 'TempBakeDirect')
        temp_ao_vc_name = temp_ao_vc_layer.name
        temp_direct_vc_name = temp_direct_vc_layer.name
        print(f"[BakeVertexDebug] operators2={__file__}")
        print(f"[BakeVertexDebug] temp layers AO={temp_ao_vc_name!r} Direct={temp_direct_vc_name!r}")
        _set_active_vertex_color_layer(obj.data, temp_ao_vc_name)

        # Set render engine to Cycles and configure settings
        original_engine = scene.render.engine
        scene.render.engine = 'CYCLES'
        original_samples = scene.cycles.samples
        scene.cycles.samples = self.samples

        # Ensure the material setup is correct
        base_name = self.get_base_name_for_layers(obj)
        prefixed_mat_name = f"{base_name}_Col"
        generic_mat_name = "_Col"

        material = bpy.data.materials.get(prefixed_mat_name) or bpy.data.materials.get(generic_mat_name)
        if not material:
            self.report({'WARNING'}, f"Material {prefixed_mat_name} or {generic_mat_name} not found.")
            _remove_vertex_color_layers(obj.data, temp_ao_vc_name, temp_direct_vc_name)
            scene.render.engine = original_engine
            scene.cycles.samples = original_samples
            return {'CANCELLED'}

        # Ensure material is in object material slot
        if material.name not in obj.data.materials:
            obj.data.materials.append(material)

        # Prepare vertex color material node setup with Principled BSDF
        if not material.use_nodes:
            material.use_nodes = True
        nodes = material.node_tree.nodes
        links = material.node_tree.links
        nodes.clear()
        vcol_node = nodes.new(type='ShaderNodeVertexColor')
        vcol_node.layer_name = 'Col'
        bsdf_node = nodes.new(type='ShaderNodeBsdfPrincipled')
        output_node = nodes.new(type='ShaderNodeOutputMaterial')
        links.new(vcol_node.outputs['Color'], bsdf_node.inputs['Base Color'])
        links.new(bsdf_node.outputs['BSDF'], output_node.inputs['Surface'])

        # Ensure the active mesh object is selected
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        bpy.ops.object.mode_set(mode='OBJECT')

        # Bake into temporary layers while the material reads the real source colors.
        _debug_active_color_layers(obj.data, f"{obj.name} before AO bake")
        bpy.ops.object.bake(type='AO', use_clear=True, use_selected_to_active=False, margin=2, cage_extrusion=0.0, normal_space='TANGENT', target='VERTEX_COLORS')
        _debug_bake_layer(obj.data, temp_ao_vc_name, f"{obj.name} after AO bake")

        # Switch to the temporary direct lighting vertex color layer
        _set_active_vertex_color_layer(obj.data, temp_direct_vc_name)
        _debug_active_color_layers(obj.data, f"{obj.name} before Direct bake")

        # Bake the direct lighting to the temporary vertex color layer.
        bpy.ops.object.bake(type='DIFFUSE', use_clear=True, use_selected_to_active=False, margin=2, cage_extrusion=0.0, normal_space='TANGENT', pass_filter={'DIRECT'}, target='VERTEX_COLORS')
        _debug_bake_layer(obj.data, temp_direct_vc_name, f"{obj.name} after Direct bake")

        # Merge the baked AO and direct lighting with the original colors using bmesh
        bm = bmesh.new()
        bm.from_mesh(obj.data)

        # Access vertex color layers in bmesh
        vc_layer_bm = bm.loops.layers.color.get('Col')
        temp_ao_vc_layer_bm = bm.loops.layers.color.get(temp_ao_vc_name)
        temp_direct_vc_layer_bm = bm.loops.layers.color.get(temp_direct_vc_name)

        for face in bm.faces:
            for loop in face.loops:
                original_color = loop[vc_layer_bm]
                ao_color = loop[temp_ao_vc_layer_bm]
                direct_color = loop[temp_direct_vc_layer_bm]
                loop[vc_layer_bm] = _blend_baked_vertex_color(
                    original_color,
                    ao_color,
                    direct_color,
                    self.shadow_strength,
                    self.light_strength,
                    1.0,
                    self.overwrite_colours,
                )

        # Update the mesh
        bm.to_mesh(obj.data)
        bm.free()
        _debug_bake_layer(obj.data, 'Col', f"{obj.name} after merge")

        # Delete the temporary vertex color layers
        _remove_vertex_color_layers(obj.data, temp_ao_vc_name, temp_direct_vc_name)
        _set_active_vertex_color_layer(obj.data, 'Col')

        # Cleanup and restore settings
        scene.render.engine = original_engine
        scene.cycles.samples = original_samples

        # Restore the correct vertex color layer in the material
        vcol_node.layer_name = 'Col'

        obj.select_set(True)
        context.view_layer.objects.active = obj
        context.view_layer.update()

        self.report({'INFO'}, "Baking completed successfully")
        return {'FINISHED'}
    
    def invoke(self, context, event):
        wm = context.window_manager
        return wm.invoke_props_dialog(self)

class BakeVertexBatch(bpy.types.Operator):
    """Bake lighting to vertex colors on all selected mesh objects."""
    bl_idname = "object.bake_vertex_batch"
    bl_label = "Bake Light to Vertex Color (Selected)"
    bl_options = {'REGISTER', 'UNDO'}

    shadow_strength: bpy.props.FloatProperty(
        name="Shadow Strength",
        description="Strength of the shadows",
        default=5.0,
        min=0.0,
        max=10.0
    )

    light_strength: bpy.props.FloatProperty(
        name="Light Strength",
        description="Strength of the light rays",
        default=0.5,
        min=0.0,
        max=10.0
    )

    # NEW — dropdown with allowed options only
    overwrite_colours: bpy.props.BoolProperty(
        name="Overwrite Colours",
        description="Bake grayscale lighting instead of preserving the current vertex colours",
        default=False
    )

    samples: bpy.props.EnumProperty(
        name="Samples",
        description="Number of samples for baking",
        items=[
            ('64',  "64",  "Fast preview"),
            ('128', "128", "Balanced"),
            ('256', "256", "High quality"),
            ('512', "512", "Very high quality"),
        ],
        default='64',
    )

    def execute(self, context):
        # Only mesh objects from the selection
        mesh_objects = [o for o in context.selected_objects if o.type == 'MESH']
        if not mesh_objects:
            self.report({'WARNING'}, "No mesh objects selected.")
            return {'CANCELLED'}

        prev_active = context.view_layer.objects.active

        # Loop all selected meshes and call the original operator on each
        for obj in mesh_objects:
            print(f"[BakeVertexBatch] Baking {obj.name}")
            context.view_layer.objects.active = obj

            # Call existing single-object bake operator without UI
            bpy.ops.object.bake_vertex(
                'EXEC_DEFAULT',
                shadow_strength=self.shadow_strength,
                light_strength=self.light_strength,
                overwrite_colours=self.overwrite_colours,
                samples=int(self.samples)       # IMPORTANT: convert enum string to int
            )

        # Restore previous active object
        context.view_layer.objects.active = prev_active

        self.report({'INFO'}, f"Baked {len(mesh_objects)} mesh object(s)")
        return {'FINISHED'}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)
    
class BatchBakeVertexToEnv(bpy.types.Operator):
    """Batch Bake lighting to vertex colors and apply changes to the _Env material."""
    bl_idname = "object.batch_bake_vertex_to_env"
    bl_label = "Batch Bake Light to Vertex Color for _Env"
    bl_options = {'REGISTER', 'UNDO'}
    
    shadow_strength: bpy.props.FloatProperty(
        name="Shadow Strength",
        description="Strength of the shadows",
        default=5.0,
        min=0.0,
        max=10.0
    )

    light_strength: bpy.props.FloatProperty(
        name="Light Strength",
        description="Strength of the light rays",
        default=0.5,
        min=0.0,
        max=10.0
    )

    overwrite_colours: bpy.props.BoolProperty(
        name="Overwrite Colours",
        description="Bake grayscale lighting instead of preserving the current vertex colours",
        default=False
    )
    
    # CHANGED: EnumProperty with fixed options
    samples: bpy.props.EnumProperty(
        name="Samples",
        description="Number of samples for baking",
        items=[
            ('64',  "64",  "Fast preview"),
            ('128', "128", "Balanced"),
            ('256', "256", "High quality"),
            ('512', "512", "Very high quality"),
        ],
        default='64',
    )
    
    def get_base_name_for_layers(self, obj):
        return get_base_name_for_layers(obj)[0]

    def batch_bake(self, context):
        scene = context.scene

        # Set render engine to Cycles and configure settings
        original_engine = scene.render.engine
        scene.render.engine = 'CYCLES'
        original_samples = scene.cycles.samples
        scene.cycles.samples = int(self.samples)  # CHANGED: cast enum string to int

        # Bakes all selected objects
        for obj in context.selected_objects:
            if (
                obj.type != 'MESH'
                or not hasattr(obj.data, "vertex_colors")
                or not (getattr(obj, "is_instance", False) or obj.get("is_instance", False))
            ):
                continue

            print(f"Baking at {obj.name}...")
            context.view_layer.objects.active = obj

            # Ensure the object has a vertex color layer named 'Env'
            env_layer = _ensure_vertex_color_layer(obj.data, 'Env')
            _set_active_vertex_color_layer(obj.data, 'Env')

            # Preserve the original vertex colors
            original_vcols = [loop.color[:] for loop in env_layer.data]

            # Create temporary vertex color layers for baking
            _remove_temp_bake_layers(obj.data)
            temp_ao_env_layer = _new_vertex_color_layer(obj.data, 'TempBakeAO')
            temp_direct_env_layer = _new_vertex_color_layer(obj.data, 'TempBakeDirect')
            temp_ao_env_name = temp_ao_env_layer.name
            temp_direct_env_name = temp_direct_env_layer.name
            print(f"[BakeVertexDebug] operators2={__file__}")
            print(f"[BakeVertexDebug] temp layers AO={temp_ao_env_name!r} Direct={temp_direct_env_name!r}")
            _set_active_vertex_color_layer(obj.data, temp_ao_env_name)

            # Ensure the material setup is correct
            base_name = self.get_base_name_for_layers(obj)
            prefixed_mat_name = f"{base_name}_Env"
            generic_mat_name = "_Env"

            material = bpy.data.materials.get(prefixed_mat_name) or bpy.data.materials.get(generic_mat_name)
            if not material:
                self.report({'WARNING'}, f"Material {prefixed_mat_name} or {generic_mat_name} not found.")
                _remove_vertex_color_layers(obj.data, temp_ao_env_name, temp_direct_env_name)
                continue

            # Ensure material is in object material slot
            if material.name not in obj.data.materials:
                obj.data.materials.append(material)

            # Prepare vertex color material node setup with Principled BSDF
            if not material.use_nodes:
                material.use_nodes = True
            nodes = material.node_tree.nodes
            links = material.node_tree.links
            nodes.clear()
            vcol_node = nodes.new(type='ShaderNodeVertexColor')
            vcol_node.layer_name = 'Env'
            bsdf_node = nodes.new(type='ShaderNodeBsdfPrincipled')
            output_node = nodes.new(type='ShaderNodeOutputMaterial')
            links.new(vcol_node.outputs['Color'], bsdf_node.inputs['Base Color'])
            links.new(bsdf_node.outputs['BSDF'], output_node.inputs['Surface'])

            # Ensure the active mesh object is selected
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.select_all(action='DESELECT')
            obj.select_set(True)
            bpy.ops.object.mode_set(mode='OBJECT')

            # Bake the ambient occlusion (AO) to the temporary vertex color layer
            _debug_active_color_layers(obj.data, f"{obj.name} before AO bake")
            bpy.ops.object.bake(
                type='AO',
                use_clear=True,
                use_selected_to_active=False,
                margin=2,
                cage_extrusion=0.0,
                normal_space='TANGENT',
                target='VERTEX_COLORS'
            )
            _debug_bake_layer(obj.data, temp_ao_env_name, f"{obj.name} after AO bake")

            # Switch to the temporary direct lighting vertex color layer
            _set_active_vertex_color_layer(obj.data, temp_direct_env_name)
            _debug_active_color_layers(obj.data, f"{obj.name} before Direct bake")

            # Bake the direct lighting to the temporary vertex color layer
            bpy.ops.object.bake(
                type='DIFFUSE',
                use_clear=True,
                use_selected_to_active=False,
                margin=2,
                cage_extrusion=0.0,
                normal_space='TANGENT',
                pass_filter={'DIRECT'},
                target='VERTEX_COLORS'
            )
            _debug_bake_layer(obj.data, temp_direct_env_name, f"{obj.name} after Direct bake")

            # Merge the baked AO and direct lighting with the original colors using bmesh
            bm = bmesh.new()
            bm.from_mesh(obj.data)

            # Access vertex color layers in bmesh
            env_layer_bm = bm.loops.layers.color.get('Env')
            temp_ao_env_layer_bm = bm.loops.layers.color.get(temp_ao_env_name)
            temp_direct_env_layer_bm = bm.loops.layers.color.get(temp_direct_env_name)

            for face in bm.faces:
                for loop in face.loops:
                    original_color = loop[env_layer_bm]
                    ao_color = loop[temp_ao_env_layer_bm]
                    direct_color = loop[temp_direct_env_layer_bm]
                    loop[env_layer_bm] = _blend_baked_vertex_color(
                        original_color,
                        ao_color,
                        direct_color,
                        self.shadow_strength,
                        self.light_strength,
                        original_color[3],
                        self.overwrite_colours,
                    )

            # Update the mesh
            bm.to_mesh(obj.data)
            bm.free()
            _debug_bake_layer(obj.data, 'Env', f"{obj.name} after merge")

            # Delete the temporary vertex color layers
            _remove_vertex_color_layers(obj.data, temp_ao_env_name, temp_direct_env_name)
            _set_active_vertex_color_layer(obj.data, 'Env')

        # Cleanup and restore settings
        scene.render.engine = original_engine
        scene.cycles.samples = original_samples

    def execute(self, context):
        self.batch_bake(context)
        self.report({'INFO'}, "Batch baking completed successfully")
        return {'FINISHED'}
    
    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

class BakeVertexToRGBModelColor(bpy.types.Operator):
    """Bake lighting to vertex colors and apply changes to the _RGBModelColor material."""
    bl_idname = "object.bake_vertex_to_rgbmodelcolor"
    bl_label = "Bake Light to Vertex Color for RGBModelColor"
    bl_options = {'REGISTER', 'UNDO'}
    
    shadow_strength: bpy.props.FloatProperty(
        name="Shadow Strength",
        description="Strength of the shadows",
        default=5.0,
        min=0.0,
        max=10.0
    )

    light_strength: bpy.props.FloatProperty(
        name="Light Strength",
        description="Strength of the light rays",
        default=0.5,
        min=0.0,
        max=10.0
    )

    overwrite_colours: bpy.props.BoolProperty(
        name="Overwrite Colours",
        description="Bake grayscale lighting instead of preserving the current vertex colours",
        default=False
    )
    
    # CHANGED: EnumProperty with fixed options
    samples: bpy.props.EnumProperty(
        name="Samples",
        description="Number of samples for baking",
        items=[
            ('64',  "64",  "Fast preview"),
            ('128', "128", "Balanced"),
            ('256', "256", "High quality"),
            ('512', "512", "Very high quality"),
        ],
        default='64',
    )
    
    def get_base_name_for_layers(self, obj):
        return get_base_name_for_layers(obj)[0]

    def batch_bake(self, context):
        scene = context.scene

        # Set render engine to Cycles and configure settings
        original_engine = scene.render.engine
        scene.render.engine = 'CYCLES'
        original_samples = scene.cycles.samples
        scene.cycles.samples = int(self.samples)  # CHANGED: cast enum string to int

        # Bakes all selected objects
        for obj in context.selected_objects:
            if (
                obj.type != 'MESH'
                or not hasattr(obj.data, "vertex_colors")
                or not (getattr(obj, "is_instance", False) or obj.get("is_instance", False))
            ):
                continue

            print(f"Baking at {obj.name}...")
            context.view_layer.objects.active = obj

            # Ensure the object has a vertex color layer named 'RGBModelColor'
            rgb_layer = _ensure_vertex_color_layer(obj.data, 'RGBModelColor')
            _set_active_vertex_color_layer(obj.data, 'RGBModelColor')

            # Preserve the original vertex colors
            original_vcols = [loop.color[:] for loop in rgb_layer.data]

            # Create temporary vertex color layers for baking
            _remove_temp_bake_layers(obj.data)
            temp_ao_rgb_layer = _new_vertex_color_layer(obj.data, 'TempBakeAO')
            temp_direct_rgb_layer = _new_vertex_color_layer(obj.data, 'TempBakeDirect')
            temp_ao_rgb_name = temp_ao_rgb_layer.name
            temp_direct_rgb_name = temp_direct_rgb_layer.name
            print(f"[BakeVertexDebug] operators2={__file__}")
            print(f"[BakeVertexDebug] temp layers AO={temp_ao_rgb_name!r} Direct={temp_direct_rgb_name!r}")
            _set_active_vertex_color_layer(obj.data, temp_ao_rgb_name)

            # Ensure the material setup is correct
            base_name = self.get_base_name_for_layers(obj)
            prefixed_mat_name = f"{base_name}_RGBModelColor"
            generic_mat_name = "_RGBModelColor"

            material = bpy.data.materials.get(prefixed_mat_name) or bpy.data.materials.get(generic_mat_name)
            if not material:
                self.report({'WARNING'}, f"Material {prefixed_mat_name} or {generic_mat_name} not found.")
                _remove_vertex_color_layers(obj.data, temp_ao_rgb_name, temp_direct_rgb_name)
                continue

            # Ensure material is in object material slot
            if material.name not in obj.data.materials:
                obj.data.materials.append(material)

            # Prepare vertex color material node setup with Principled BSDF
            if not material.use_nodes:
                material.use_nodes = True
            nodes = material.node_tree.nodes
            links = material.node_tree.links
            nodes.clear()
            vcol_node = nodes.new(type='ShaderNodeVertexColor')
            vcol_node.layer_name = 'RGBModelColor'
            bsdf_node = nodes.new(type='ShaderNodeBsdfPrincipled')
            output_node = nodes.new(type='ShaderNodeOutputMaterial')
            links.new(vcol_node.outputs['Color'], bsdf_node.inputs['Base Color'])
            links.new(bsdf_node.outputs['BSDF'], output_node.inputs['Surface'])

            # Ensure the active mesh object is selected
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.select_all(action='DESELECT')
            obj.select_set(True)
            bpy.ops.object.mode_set(mode='OBJECT')

            # Bake the ambient occlusion (AO) to the temporary vertex color layer
            _debug_active_color_layers(obj.data, f"{obj.name} before AO bake")
            bpy.ops.object.bake(
                type='AO',
                use_clear=True,
                use_selected_to_active=False,
                margin=2,
                cage_extrusion=0.0,
                normal_space='TANGENT',
                target='VERTEX_COLORS'
            )
            _debug_bake_layer(obj.data, temp_ao_rgb_name, f"{obj.name} after AO bake")

            # Switch to the temporary direct lighting vertex color layer
            _set_active_vertex_color_layer(obj.data, temp_direct_rgb_name)
            _debug_active_color_layers(obj.data, f"{obj.name} before Direct bake")

            # Bake the direct lighting to the temporary vertex color layer
            bpy.ops.object.bake(
                type='DIFFUSE',
                use_clear=True,
                use_selected_to_active=False,
                margin=2,
                cage_extrusion=0.0,
                normal_space='TANGENT',
                pass_filter={'DIRECT'},
                target='VERTEX_COLORS'
            )
            _debug_bake_layer(obj.data, temp_direct_rgb_name, f"{obj.name} after Direct bake")

            # Merge the baked AO and direct lighting with the original colors using bmesh
            bm = bmesh.new()
            bm.from_mesh(obj.data)

            # Access vertex color layers in bmesh
            rgb_layer_bm = bm.loops.layers.color.get('RGBModelColor')
            temp_ao_rgb_layer_bm = bm.loops.layers.color.get(temp_ao_rgb_name)
            temp_direct_rgb_layer_bm = bm.loops.layers.color.get(temp_direct_rgb_name)

            for face in bm.faces:
                for loop in face.loops:
                    original_color = loop[rgb_layer_bm]
                    ao_color = loop[temp_ao_rgb_layer_bm]
                    direct_color = loop[temp_direct_rgb_layer_bm]
                    loop[rgb_layer_bm] = _blend_baked_vertex_color(
                        original_color,
                        ao_color,
                        direct_color,
                        self.shadow_strength,
                        self.light_strength,
                        1.0,
                        self.overwrite_colours,
                    )

            # Update the mesh
            bm.to_mesh(obj.data)
            bm.free()
            _debug_bake_layer(obj.data, 'RGBModelColor', f"{obj.name} after merge")

            # Delete the temporary vertex color layers
            _remove_vertex_color_layers(obj.data, temp_ao_rgb_name, temp_direct_rgb_name)
            _set_active_vertex_color_layer(obj.data, 'RGBModelColor')

        # Cleanup and restore settings
        scene.render.engine = original_engine
        scene.cycles.samples = original_samples

    def execute(self, context):
        self.batch_bake(context)
        self.report({'INFO'}, "Batch baking completed successfully")
        return {'FINISHED'}
    
    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

"""
TEXTURE ANIMATIONS -------------------------------------------------------
"""

class ButtonCopyUvToFrame(bpy.types.Operator):
    bl_idname = "texanim.copy_uv_to_frame"
    bl_label = "UV to Frame"
    bl_description = "Copies the UV coordinates of the currently selected face to the texture animation frame"

    def execute(self, context):
        copy_uv_to_frame(context)
        context.area.tag_redraw()
        return{"FINISHED"}

class ButtonCopyFrameToUv(bpy.types.Operator):
    bl_idname = "texanim.copy_frame_to_uv"
    bl_label = "Frame to UV"
    bl_description = "Copies the UV coordinates of the frame to the currently selected face"

    def execute(self, context):
        scene = context.scene

        if scene.ta_max_frames == 0:
            msg_box("Slot is empty. No animation frame to copy.", "INFO")
            return {"CANCELLED"}

        copy_frame_to_uv(context)
        context.area.tag_redraw()
        return {"FINISHED"}
    
class PreviewNextFrame(bpy.types.Operator):
    bl_idname = "texanim.prev_next"
    bl_label = "Preview Next"
    bl_description = "Loads the next frame and previews it on the selected face"

    def execute(self, context):
        scene = context.scene

        # ❌ No animation assigned
        if scene.ta_max_frames == 0:
            msg_box("Slot is empty. No animation to preview.", "INFO")
            return {"CANCELLED"}

        # Ensure we don't go beyond the maximum number of frames
        if scene.ta_current_frame < scene.ta_max_frames - 1:
            scene.ta_current_frame += 1
        else:
            scene.ta_current_frame = 0  # Loop

        copy_frame_to_uv(context)

        if context.area:
            context.area.tag_redraw()

        return {"FINISHED"}

class PreviewPrevFrame(bpy.types.Operator):
    bl_idname = "texanim.prev_prev"
    bl_label = "Preview Previous"
    bl_description = "Loads the previous frame and previews it on the selected face"

    def execute(self, context):
        scene = context.scene

        # ❌ No animation assigned
        if scene.ta_max_frames == 0:
            msg_box("Slot is empty. No animation to preview.", "INFO")
            return {"CANCELLED"}

        # Ensure we don't go below the first frame
        if scene.ta_current_frame > 0:
            scene.ta_current_frame -= 1
        else:
            scene.ta_current_frame = scene.ta_max_frames - 1  # Loop

        copy_frame_to_uv(context)

        if context.area:
            context.area.tag_redraw()

        return {"FINISHED"}

class TexAnimTransform(bpy.types.Operator):
    bl_idname = "texanim.transform"
    bl_label = "Transform Animation"
    bl_description = "Creates a linear animation from one frame to another"

    def execute(self, context):
        scene = context.scene
        
        # Check if the slot limit is 0
        if scene.ta_max_slots == 0:
            msg_box("Slot limit is 0. Please increase the slot limit before creating an animation.", "ERROR")
            return {'FINISHED'}

        ta = eval(scene.texture_animations)
        slot = scene.ta_current_slot

        if slot >= len(ta):
            msg_box("Slot index out of range.", "ERROR")
            return {'FINISHED'}

        max_frames = scene.ta_max_frames
        frame_start = scene.ta_frame_start
        frame_end = scene.ta_frame_end

        # Bounds check against current slot's max_frames
        if frame_start >= max_frames or frame_end >= max_frames:
            msg_box("Frame index out of range. Please increase Frames Limit if needed.", "ERROR")
            return {'FINISHED'}

        # Remember original values for the message
        orig_start = frame_start
        orig_end = frame_end

        # Ensure start <= end for interpolation math
        if frame_end < frame_start:
            frame_start, frame_end = frame_end, frame_start

        # Shortcut: if start == end, nothing to interpolate – just ensure delay/texture are set
        if frame_start == frame_end:
            idx = frame_start
            ta[slot]["frames"][idx]["delay"] = scene.ta_delay
            ta[slot]["frames"][idx]["texture"] = scene.ta_texture
            # No UV change needed, but we could also copy current frame UVs here if desired

            scene.texture_animations = str(ta)
            update_ta_current_frame(self, context)

            msg_box(f"Single-frame transform applied at frame {idx}.", icon="FILE_TICK")
            return {'FINISHED'}

        # Read UVs from the start frame
        uv_start = (
            (ta[slot]["frames"][frame_start]["uv"][0]["u"],
             ta[slot]["frames"][frame_start]["uv"][0]["v"]),
            (ta[slot]["frames"][frame_start]["uv"][1]["u"],
             ta[slot]["frames"][frame_start]["uv"][1]["v"]),
            (ta[slot]["frames"][frame_start]["uv"][2]["u"],
             ta[slot]["frames"][frame_start]["uv"][2]["v"]),
            (ta[slot]["frames"][frame_start]["uv"][3]["u"],
             ta[slot]["frames"][frame_start]["uv"][3]["v"])
        )

        # And from the end frame
        uv_end = (
            (ta[slot]["frames"][frame_end]["uv"][0]["u"],
             ta[slot]["frames"][frame_end]["uv"][0]["v"]),
            (ta[slot]["frames"][frame_end]["uv"][1]["u"],
             ta[slot]["frames"][frame_end]["uv"][1]["v"]),
            (ta[slot]["frames"][frame_end]["uv"][2]["u"],
             ta[slot]["frames"][frame_end]["uv"][2]["v"]),
            (ta[slot]["frames"][frame_end]["uv"][3]["u"],
             ta[slot]["frames"][frame_end]["uv"][3]["v"])
        )

        nframes = (frame_end - frame_start) + 1
        denom = (frame_end - frame_start)

        for i in range(nframes):
            current_frame = frame_start + i
            prog = i / denom  # safe because frame_end != frame_start here

            ta[slot]["frames"][current_frame]["delay"] = scene.ta_delay
            ta[slot]["frames"][current_frame]["texture"] = scene.ta_texture

            for j in range(4):
                new_u = uv_start[j][0] * (1 - prog) + uv_end[j][0] * prog
                new_v = uv_start[j][1] * (1 - prog) + uv_end[j][1] * prog

                ta[slot]["frames"][current_frame]["uv"][j]["u"] = new_u
                ta[slot]["frames"][current_frame]["uv"][j]["v"] = new_v

        # 🔸 IMPORTANT: do NOT touch frame_count here.
        # Transform only reshapes existing frames inside [frame_start, frame_end].
        # Frame count / allocation is handled when user sets Frames Limit (ta_max_frames)
        # and by Grid (which already updates frame_count safely).

        scene.texture_animations = str(ta)
        update_ta_current_frame(self, context)

        msg_box("Animation from frame {} to {} completed.".format(
            orig_start, orig_end),
            icon="FILE_TICK"
        )

        return {'FINISHED'}

class TexAnimGrid(bpy.types.Operator):
    bl_idname = "texanim.grid"
    bl_label = "Grid Animation"
    bl_description = "Creates an animation based on a grid texture."

    def execute(self, context):
        scene = context.scene

        # Check if the slot limit is 0
        if scene.ta_max_slots == 0:
            msg_box("Slot limit is 0. Please increase the slot limit before creating a grid animation.", "ERROR")
            return {'FINISHED'}

        ta = eval(scene.texture_animations)
        slot = scene.ta_current_slot

        if slot >= len(ta):
            msg_box("Slot index out of range.", "ERROR")
            return {'FINISHED'}

        # Current info for this slot
        max_frames = scene.ta_max_frames
        frame_start = scene.ta_frame_start
        grid_x = scene.grid_x
        grid_y = scene.grid_y
        nframes = grid_x * grid_y

        # We need at least frame_start + nframes frames available
        needed_frames = frame_start + nframes

        # If the UI limit is too small, warn the user (keeps existing behaviour)
        if needed_frames > max_frames:
            msg_box(
                "Frame out of range.\n"
                "Please set the amount of frames to at least {}.".format(needed_frames),
                "ERROR"
            )
            return {'FINISHED'}

        # Ensure the internal frames list is large enough for this slot
        # (in case something got out of sync)
        frames_list = ta[slot]["frames"]
        while len(frames_list) < needed_frames:
            new_frame = rvstruct.Frame().as_dict()
            frames_list.append(new_frame)

        i = 0
        for y in range(grid_x):
            for x in range(grid_y):
                uv0 = (x / grid_x,     y / grid_y)
                uv1 = ((x + 1) / grid_x, y / grid_y)
                uv2 = ((x + 1) / grid_x, (y + 1) / grid_y)
                uv3 = (x / grid_x,     (y + 1) / grid_y)

                idx = frame_start + i

                frames_list[idx]["delay"] = scene.ta_delay
                frames_list[idx]["texture"] = scene.ta_texture

                frames_list[idx]["uv"][0]["u"] = uv0[0]
                frames_list[idx]["uv"][0]["v"] = uv0[1]
                frames_list[idx]["uv"][1]["u"] = uv1[0]
                frames_list[idx]["uv"][1]["v"] = uv1[1]
                frames_list[idx]["uv"][2]["u"] = uv2[0]
                frames_list[idx]["uv"][2]["v"] = uv2[1]
                frames_list[idx]["uv"][3]["u"] = uv3[0]
                frames_list[idx]["uv"][3]["v"] = uv3[1]

                i += 1

        # 🔹 Update frame_count so export writes ALL generated frames
        ta[slot]["frame_count"] = max(ta[slot].get("frame_count", 0), needed_frames)

        # Keep UI in sync with actual data
        scene.ta_max_frames = ta[slot]["frame_count"]

        # Store back once with the updated frame_count
        scene.texture_animations = str(ta)

        # Refresh current frame UI
        update_ta_current_frame(self, context)

        msg_box("Animation of {} frames completed.".format(nframes), icon="FILE_TICK")

        return {'FINISHED'}

class TexAnimAssignSlot(bpy.types.Operator):
    bl_idname = "texanim.assign_anim_slot"
    bl_label = "Assign Animation"
    bl_description = "Enable texture animation on selected faces (sets FACE_TEXANIM in Type)"

    def execute(self, context):
        scene = context.scene
        obj = context.object

        if not obj or obj.type != 'MESH' or not obj.data:
            msg_box("Please select a valid mesh object in Edit Mode.", "ERROR")
            return {'CANCELLED'}

        if obj.mode != 'EDIT':
            bpy.ops.object.mode_set(mode='EDIT')

        import bmesh
        bm = bmesh.from_edit_mesh(obj.data)

        type_layer = bm.faces.layers.int.get("Type")
        if type_layer is None:
            type_layer = bm.faces.layers.int.new("Type")

        selected_faces = [f for f in bm.faces if f.select]
        if not selected_faces:
            msg_box("Please select at least one face.", "ERROR")
            return {'CANCELLED'}

        for f in selected_faces:
            f[type_layer] |= FACE_TEXANIM

        bmesh.update_edit_mesh(obj.data)
        if context.area:
            context.area.tag_redraw()

        # Success message
        msg_box(f"Animation assigned to {len(selected_faces)} face(s).", "INFO")

        return {'FINISHED'}

class TexAnimClearSelectedFaces(bpy.types.Operator):
    bl_idname = "texanim.clear_selected_faces"
    bl_label = "Remove Assign (Selected Faces)"
    bl_description = "Disable texture animation on selected faces (clears FACE_TEXANIM from Type)"

    def execute(self, context):
        obj = context.object
        if not obj or obj.type != 'MESH' or not obj.data:
            msg_box("Please select a valid mesh object in Edit Mode.", "ERROR")
            return {'CANCELLED'}

        if obj.mode != 'EDIT':
            bpy.ops.object.mode_set(mode='EDIT')

        import bmesh
        bm = bmesh.from_edit_mesh(obj.data)

        type_layer = bm.faces.layers.int.get("Type")
        if type_layer is None:
            msg_box("No 'Type' layer found on this mesh.", "ERROR")
            return {'CANCELLED'}

        selected_faces = [f for f in bm.faces if f.select]
        if not selected_faces:
            msg_box("Please select at least one face.", "ERROR")
            return {'CANCELLED'}

        for f in selected_faces:
            f[type_layer] &= ~FACE_TEXANIM

        bmesh.update_edit_mesh(obj.data)
        if context.area:
            context.area.tag_redraw()

        # Success message
        msg_box(f"Animation removed from {len(selected_faces)} face(s).", "INFO")

        return {'FINISHED'}

class TexAnimClearCurrentSlot(bpy.types.Operator):
    bl_idname = "texanim.clear_current_slot"
    bl_label = "Clear Current Slot"
    bl_description = "Reset current texture animation slot data (frames + frame_count) to defaults"

    def execute(self, context):
        scene = context.scene

        if scene.ta_max_slots == 0:
            msg_box("No slots exist (Slots Limit is 0).", "ERROR")
            return {'CANCELLED'}

        ta = eval(scene.texture_animations)
        slot = scene.ta_current_slot

        if slot < 0 or slot >= len(ta):
            msg_box("Slot index out of range.", "ERROR")
            return {'CANCELLED'}

        # Reset slot dict completely, keep list length
        ta[slot] = rvstruct.TexAnimation().as_dict()

        # Keep UI in sync
        scene.texture_animations = str(ta)
        scene.ta_max_frames = ta[slot]["frame_count"]
        scene.ta_current_frame = 0
        update_ta_current_frame(self, context)

        msg_box(f"Slot {slot} cleared.", icon="TRASH")
        return {'FINISHED'}
    

"""
VERTEX COLORS -----------------------------------------------------------------
"""

class VertexAndAlphaLayer(bpy.types.Operator):
    """Setup Vertex Color and Alpha Layers and create generic named materials if they do not exist."""
    bl_idname = "mesh.vertex_color_and_alpha_setup"
    bl_label = "Setup Vertex Color and Alpha Layers"
    bl_description = "Creates necessary vertex color layers and materials if they do not exist."

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj and obj.type == 'MESH' and obj.mode == 'EDIT'

    def execute(self, context):
        for obj in context.selected_objects:
            if obj.type == 'MESH':
                mesh = obj.data
                bm = bmesh.from_edit_mesh(mesh)

                # Define the layers to be checked or created
                layers = ['Col', 'Alpha']

                for layer_name in layers:
                    # Check if the specific layer already exists
                    created_layer = bm.loops.layers.color.get(layer_name)
                    if not created_layer:
                        created_layer = bm.loops.layers.color.new(layer_name)
                        # Default alpha layer should start fully transparent (black)
                        default_color = (0.0, 0.0, 0.0, 1.0) if layer_name == 'Alpha' else (1.0, 1.0, 1.0, 1.0)
                        for face in bm.faces:
                            if face.select:  # Apply to selected faces only
                                for loop in face.loops:
                                    loop[created_layer] = default_color
                        self.report({'INFO'}, f"{layer_name} vertex color layer created for {obj.name}.")
                    else:
                        for face in bm.faces:
                            if face.select:  # Ensure selected faces have the correct layer data
                                for loop in face.loops:
                                    loop[created_layer] = (0.0, 0.0, 0.0, 1.0 if layer_name == 'Alpha' else 1.0)
                        self.report({'INFO'}, f"{layer_name} vertex color layer already exists for {obj.name}.")

                bmesh.update_edit_mesh(mesh, destructive=True)

                # Ensure materials are set up for the layers and assigned to selected faces
                self.setup_materials(obj, layers)
                self.reassign_materials_to_selected_faces(bm, obj, layers)

                # Recreate the vertex color and alpha layers if they were removed
                self.reapply_vertex_colors_to_selected_faces(bm, layers, mesh)

                # Trigger the MaterialAssignment operator to assign materials automatically
                bpy.ops.object.assign_materials()

        return {'FINISHED'}

    def setup_materials(self, obj, attributes):
        obj_name = obj.name.split('.')[0]  # Get the base name of the object
        
        # Define the potential shared material names based on the "worldname"
        worldname_materials = {attr_name: f"{obj_name}.w_{attr_name}" for attr_name in attributes}
        
        for attr_name in attributes:
            # First, try to find an existing material with the specific worldname
            material = bpy.data.materials.get(worldname_materials[attr_name])

            if not material:
                # If the specific worldname material doesn't exist, check for a generic one
                mat_name_generic = f"_{attr_name}"
                material = bpy.data.materials.get(mat_name_generic)

                if not material:
                    # If no generic material exists, create one
                    material = bpy.data.materials.new(name=mat_name_generic)
                    material.use_nodes = True
                    nodes = material.node_tree.nodes
                    nodes.clear()
                    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
                    output = nodes.new('ShaderNodeOutputMaterial')
                    vcol = nodes.new('ShaderNodeVertexColor')
                    vcol.layer_name = attr_name
                    bsdf.inputs['Base Color'].default_value = (0.5, 0.5, 0.5, 1.0) if attr_name == 'Alpha' else (1.0, 1.0, 1.0, 1.0)
                    material.node_tree.links.new(vcol.outputs['Color'], bsdf.inputs['Base Color'])
                    material.node_tree.links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])
                    self.report({'INFO'}, f"Col/Alpha material created.")
            
            # Ensure the material is assigned to the object
            if material.name not in obj.data.materials:
                obj.data.materials.append(material)

    def reassign_materials_to_selected_faces(self, bm, obj, attributes):
        for face in bm.faces:
            if face.select:
                for attr_name in attributes:
                    material_index = obj.data.materials.find(f"_{attr_name}")
                    if material_index != -1:
                        face.material_index = material_index

        bmesh.update_edit_mesh(obj.data, destructive=True)

    def reapply_vertex_colors_to_selected_faces(self, bm, layers, mesh):
        for layer_name in layers:
            created_layer = bm.loops.layers.color.get(layer_name)
            if created_layer:
                for face in bm.faces:
                    if face.select:
                        for loop in face.loops:
                            loop[created_layer] = (0.0, 0.0, 0.0, 1.0) if layer_name == 'Alpha' else (1.0, 1.0, 1.0, 1.0)
        bmesh.update_edit_mesh(mesh, destructive=True)

class VertexColorRemove(bpy.types.Operator):
    bl_idname = "vertexcolor.remove_layer"
    bl_label = "Remove Vertex Color and Alpha Layers"
    bl_description = "Clears the active vertex color and alpha data from selected faces in the selected meshes"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj and obj.type == 'MESH' and obj.mode == 'EDIT'

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        layout = self.layout
        layout.label(text="Are you sure you want to remove the Vertex Colour + Alpha Layer?", icon='QUESTION')
        layout.label(text="This clears color/alpha on selected faces and unassigns _Col/_Alpha materials.")

    def execute(self, context):
        for obj in context.selected_objects:
            if obj.type == 'MESH':
                mesh = obj.data
                bm = bmesh.from_edit_mesh(mesh)

                vc_layer = bm.loops.layers.color.get("Col")
                va_layer = bm.loops.layers.color.get("Alpha")

                for face in bm.faces:
                    if face.select:
                        for loop in face.loops:
                            if vc_layer is not None:
                                loop[vc_layer] = (0.0, 0.0, 0.0, 1.0)
                            if va_layer is not None:
                                loop[va_layer] = (0.0, 0.0, 0.0, 1.0)

                bmesh.update_edit_mesh(mesh, destructive=True)

                materials_to_clear = [mat for mat in obj.data.materials
                                      if mat and (mat.name.endswith('_Col') or mat.name.endswith('_Alpha'))]

                for face in bm.faces:
                    if face.select:
                        for mat in materials_to_clear:
                            if face.material_index == obj.data.materials.find(mat.name):
                                face.material_index = 0

                bmesh.update_edit_mesh(mesh, destructive=True)

        self.report({'INFO'}, "Vertex color and alpha data cleared from selected faces, and materials cleared.")
        return {'FINISHED'}

class SetVertexColor(bpy.types.Operator):
    bl_idname = "vertexcolor.set_color"
    bl_label = "Set Vertex Color"
    bl_description = "Sets the vertex colors on the active vertex color layer using a scene-wide color picker"

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj and obj.type == 'MESH' and obj.mode == 'EDIT'

    def execute(self, context):
        for eo in context.selected_objects:
            if eo.type == 'MESH':
                bm = bmesh.from_edit_mesh(eo.data)

                vc_layer = bm.loops.layers.color.get("Col")
                if not vc_layer:
                    self.report({'WARNING'}, f"No active vertex color layer found for {eo.name}.")
                    continue

                selmode = context.tool_settings.mesh_select_mode
                color = context.scene.vertex_color_picker

                for face in bm.faces:
                    for loop in face.loops:
                        if (selmode[0] and loop.vert.select) or (selmode[1] and loop.edge.select) or (selmode[2] and face.select):
                            loop[vc_layer] = (color[0], color[1], color[2], 1.0)  # Set the alpha to 1.0

                bmesh.update_edit_mesh(eo.data, destructive=False)
                self.report({'INFO'}, f"Vertex color set for {eo.name}.")
        return {'FINISHED'}

class SetVertexAlpha(bpy.types.Operator):
    bl_idname = "vertexcolor.set_alpha"
    bl_label = "Set Vertex Alpha"
    bl_description = "Adjusts alpha on a specified vertex color layer for selected faces"

    @classmethod
    def poll(cls, context):
        return any(obj.type == 'MESH' for obj in context.selected_objects)

    def execute(self, context):
        for eo in context.selected_objects:
            if eo.type == 'MESH':
                bm = bmesh.from_edit_mesh(eo.data)

                va_layer = bm.loops.layers.color.get("Alpha")
                if not va_layer:
                    self.report({'WARNING'}, f"No vertex color layer with 'Alpha' in its name found for {eo.name}.")
                    continue

                # Retrieve the alpha percentage from the scene property and update the vertex_alpha
                alpha_percent = int(context.scene.vertex_alpha_percentage)
                alpha_value = alpha_percent / 100.0  # Normalize to 0-1
                context.scene.vertex_alpha = alpha_value  # Update the scene's vertex_alpha property

                grayscale_value = 1.0 - alpha_value  # Set color based on the inverse of alpha value

                for face in bm.faces:
                    if face.select:
                        for loop in face.loops:
                            loop[va_layer] = (grayscale_value, grayscale_value, grayscale_value, alpha_value)

                bmesh.update_edit_mesh(eo.data, destructive=False)
                self.report({'INFO'}, f"Alpha adjusted to {alpha_percent}% for selected faces on the chosen layer for {eo.name}.")
        return {'FINISHED'}

class CarAutoShader(bpy.types.Operator):
    bl_idname = "object.car_auto_shader"
    bl_label = "CAR AUTO SHADER"
    bl_description = "Bake lighting into vertex colors with base color"

    @classmethod
    def poll(cls, context):
        return True

    def execute(self, context):
        scene = context.scene
        base_color = scene.car_shader_color
        selected_meshes = [obj for obj in context.selected_objects if obj.type == 'MESH']

        if not selected_meshes:
            self.report({'WARNING'}, "Select at least one mesh object to use Car Auto Shader.")
            return {'CANCELLED'}

        # Preserve the active color attribute so we don't end up previewing Alpha
        # after the bake adds / updates layers.
        active_color_by_object = {}

        for obj in selected_meshes:
            color_attrs = getattr(obj.data, "color_attributes", None)
            if color_attrs:
                active_attr = getattr(color_attrs, "active", None)
                active_color_by_object[obj.name] = active_attr.name if active_attr else None

        # --- Create temp lights in a safe way (scene collection, object mode) ---
        prev_active = context.view_layer.objects.active
        prev_mode = prev_active.mode if prev_active else 'OBJECT'

        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        def create_temp_light(name, location):
            light_data = bpy.data.lights.new(name=name, type='POINT')
            light_data.energy = 3500.0
            light_obj = bpy.data.objects.new(name, light_data)
            light_obj.location = BlenderVector(location)
            context.scene.collection.objects.link(light_obj)
            return light_obj

        temp_lights = [
            create_temp_light("TempLight1", (4, 1.5, 7)),
            create_temp_light("TempLight2", (-4, -1.5, 7)),
        ]

        # Cache light info (avoid property lookups in the hot loop)
        light_positions = [l.location.copy() for l in temp_lights]
        light_energies = [float(l.data.energy) for l in temp_lights]
        light_count = len(temp_lights)

        try:
            # Process each selected mesh
            for obj in selected_meshes:
                if not obj.visible_get():
                    continue

                me = obj.data
                bm = bmesh.new()
                bm.from_mesh(me)
                bm.verts.ensure_lookup_table()
                bm.faces.ensure_lookup_table()

                # Ensure layers exist (BMesh loop color layers)
                col_layer = bm.loops.layers.color.get("Col") or bm.loops.layers.color.new("Col")
                alpha_layer = bm.loops.layers.color.get("Alpha") or bm.loops.layers.color.new("Alpha")

                mw = obj.matrix_world
                nmat = mw.to_3x3()

                # Optional speedup: compute lighting per-vertex once, then reuse for loops
                v_light = [0.0] * len(bm.verts)
                for i, v in enumerate(bm.verts):
                    world_pos = mw @ v.co
                    world_n = (nmat @ v.normal).normalized()

                    lv = 0.0
                    for lp, e in zip(light_positions, light_energies):
                        to_light = (lp - world_pos)
                        to_light.normalize()
                        b = world_n.dot(to_light)
                        if b > 0.0:
                            lv += b * e

                    lv = lv / (light_count * 1000.0)
                    if lv < 0.1:
                        lv = 0.1
                    elif lv > 1.0:
                        lv = 1.0
                    v_light[i] = lv

                # Write loop colors
                for face in bm.faces:
                    for loop in face.loops:
                        li = v_light[loop.vert.index]
                        loop[col_layer] = (
                            base_color[0] * li,
                            base_color[1] * li,
                            base_color[2] * li,
                            1.0
                        )
                        loop[alpha_layer] = (0.0, 0.0, 0.0, 1.0)

                bm.to_mesh(me)
                bm.free()
                me.update()

                # Restore the active color layer so the viewport preview stays consistent
                color_attrs = getattr(me, "color_attributes", None)
                if color_attrs:
                    target_name = active_color_by_object.get(obj.name)

                    def _set_active_by_name(name: str) -> bool:
                        if not name or not color_attrs:
                            return False

                        for attr in color_attrs:
                            if attr.name == name:
                                # Blender 4/5 safe way:
                                try:
                                    color_attrs.active = attr
                                except Exception:
                                    pass

                                # Some builds have active_render, some don't
                                if hasattr(color_attrs, "active_render"):
                                    try:
                                        color_attrs.active_render = attr
                                    except Exception:
                                        pass

                                # If these exist in your build, set them too (optional)
                                if hasattr(color_attrs, "active_color_index"):
                                    try:
                                        color_attrs.active_color_index = color_attrs.find(attr.name)
                                    except Exception:
                                        pass
                                if hasattr(color_attrs, "active_index"):
                                    try:
                                        color_attrs.active_index = color_attrs.find(attr.name)
                                    except Exception:
                                        pass

                                return True

                        return False

                # If you really need it, do it once per object, but it's expensive:
                # context.view_layer.objects.active = obj
                # bpy.ops.object.assign_materials()

        finally:
            # cleanup lights even if something fails
            for l in temp_lights:
                if l and l.name in bpy.data.objects:
                    bpy.data.objects.remove(l, do_unlink=True)

            # restore previous mode
            if prev_active:
                context.view_layer.objects.active = prev_active
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except Exception:
                    pass

        self.report({'INFO'}, "Vertex colors and alpha baked based on lighting.")
        return {'FINISHED'}
