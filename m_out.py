"""
Name:    m_out
Purpose: Exports Re-Volt model files (.m)

Description:
Exports Models.
"""

import os
import bpy
import bmesh
from mathutils import Color, Vector, Matrix
from . import common, rvstruct, img_in, layers, model_settings
from .common import (
    dprint, get_all_lod, triangulate_ngons, queue_error, FACE_PROP_MASK,
    FACE_QUAD, texture_to_int, FACE_ENV, FACE_TEXANIM,
    to_revolt_coord, to_revolt_axis,
    rvbbox_from_bm, center_from_rvbbox, radius_from_bmesh, MAX_MODEL_SLOTS
)
from .layers import *
from .rvstruct import Model
from .export_diagnostics import TextureDiagnostics

def export_file(filepath, scene):
    obj = bpy.context.view_layer.objects.active
    if obj is None or obj.type != 'MESH':
        raise ValueError('Select a mesh model to export.')
    print(f"Exporting M for {obj.name}...")

    bpy.ops.object.mode_set(mode='OBJECT')

    model_settings.require(obj, scene)

    meshes = []
    if "|q" in obj.data.name:
        dprint("LODs present.")
        meshes = get_all_lod(obj.data.name.split('|')[0])
        print([m.name for m in meshes])
    else:
        dprint("No LOD present.")
        meshes.append(obj.data)

    model = Model()

    for me in meshes:
        if not isinstance(me, bpy.types.Mesh):
            print(f"Skipping non-mesh object: {me}")
            continue

        print(f"Exporting mesh {meshes.index(me)} of {len(meshes)}")
        export_mesh(me, obj, scene, filepath, model)

    animations = eval(scene.texture_animations)
    for animdict in animations:
        anim = rvstruct.TexAnimation()
        anim.from_dict(animdict)
        model.animations.append(anim)
    # Always match the written count to the actual number of animations,
    # mirroring the behaviour used by world exports.
    model.animation_count = len(model.animations)

    with open(filepath, "wb") as file:
        model.write(file)
    obj.rv_model_filename = os.path.basename(filepath)

def get_texture_from_material(face, obj):
    if face.material_index < len(obj.material_slots):
        mat = obj.material_slots[face.material_index].material
        if mat and mat.use_nodes and mat.node_tree:
            return next((node.image for node in mat.node_tree.nodes
                         if node.type == 'TEX_IMAGE' and node.image), None)
    return None


def export_mesh(me, obj, scene, filepath, model):
    config = model_settings.require(obj, scene)
    bm = bmesh.new()
    bm.from_mesh(me)

    if scene.apply_scale:
        bmesh.ops.scale(bm, vec=obj.scale, verts=bm.verts)
    if scene.apply_rotation:
        bmesh.ops.rotate(bm, cent=obj.location, matrix=obj.rotation_euler.to_matrix(), space=obj.matrix_basis, verts=bm.verts)

    if scene.triangulate_ngons:
        num_ngons = triangulate_ngons(bm)
        if num_ngons > 0:
            print(f"Triangulated {num_ngons} n-gons")

    uv_layer = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    vc_layer = bm.loops.layers.color.get("Col") or bm.loops.layers.color.new("Col")
    env_layer = bm.loops.layers.color.get("Env") or bm.loops.layers.color.new("Env")
    env_alpha_layer = bm.faces.layers.float.get("EnvAlpha") or bm.faces.layers.float.new("EnvAlpha")
    va_layer = bm.loops.layers.color.get("Alpha") or bm.loops.layers.color.new("Alpha")
    texnum_layer = bm.faces.layers.int.get("Texture Number")
    type_layer = bm.faces.layers.int.get("Type") or bm.faces.layers.int.new("Type")
    custom_type_layers = {}
    for prop in [
        "FACE_DOUBLE",
        "FACE_TRANSLUCENT",
        "FACE_MIRROR",
        "FACE_TRANSL_TYPE",
        "FACE_TEXANIM",
        "FACE_NOENV",
        "FACE_ENV",
        "FACE_CLOTH",
    ]:
        layer = bm.faces.layers.int.get(prop)
        if layer:
            custom_type_layers[prop] = layer

    model.polygon_count += len(bm.faces)
    model.vertex_count += len(bm.verts)

    mode = config['mode']
    prefix = model_settings.texture_base(config, scene)
    diagnostics = TextureDiagnostics(obj, me, prefix, me.uv_layers.get('UVMap'))

    for face in bm.faces:
        poly = rvstruct.Polygon()
        is_quad = len(face.verts) == 4
        poly.type = face[type_layer] & FACE_PROP_MASK
        for prop, layer in custom_type_layers.items():
            if face[layer]:
                poly.type |= getattr(common, prop)
        if is_quad:
            poly.type |= FACE_QUAD

        # --- resolve animation slot vs texture page ---
        anim_slot_layer = bm.faces.layers.int.get("Anim Slot")
        is_texanim = bool(poly.type & FACE_TEXANIM)

        source = 'materials'
        if mode == 'VERTEX_COLOR':
            source = 'vertex colours'
            poly.texture = -1
            poly.type &= ~FACE_TEXANIM
        elif is_texanim and anim_slot_layer:
            # Animated face: poly.texture is the *animation index*
            poly.texture = face[anim_slot_layer]
            source = 'animation'

        elif texnum_layer:
            # Non-animated (or no Anim Slot): always honor Texture Number if it exists
            poly.texture = 0 if mode == 'TEXTURE_NAME' and face[texnum_layer] >= 0 else face[texnum_layer]
            source = 'texture numbers'

        else:
            mat = obj.material_slots[face.material_index].material if face.material_index < len(obj.material_slots) else None
            if mode == 'TEXTURE_NAME':
                poly.texture = 0 if get_texture_from_material(face, obj) else -1
            else:
                poly.texture = common.texture_page_from_material(mat, prefix)

        diagnostics.record(face, poly.texture, source)

        vert_order = [2, 1, 0, 3] if not is_quad else [3, 2, 1, 0]

        for i in vert_order:
            idx = face.verts[i].index if i < len(face.verts) else 0
            poly.vertex_indices.append(idx)

        for i in vert_order:
            if i < len(face.verts):
                color = face.loops[i][vc_layer]
                alpha = face.loops[i][va_layer]
                col = rvstruct.Color(
                    color=(int(color[0]*255), int(color[1]*255), int(color[2]*255)),
                    alpha=255 - int(((alpha[0]+alpha[1]+alpha[2])*255)/3)
                )
            else:
                col = rvstruct.Color(color=(255, 255, 255), alpha=255)
            poly.colors.append(col)

        # Assign UVs (only if the face has a valid texture)
        if poly.texture != -1:
            for i in vert_order:
                if i < len(face.verts) and uv_layer:
                    uv = face.loops[i][uv_layer].uv
                    poly.uv.append(rvstruct.UV(uv=(uv[0], 1.0 - uv[1])))
                else:
                    poly.uv.append(rvstruct.UV(uv=(0.0, 0.0)))
        else:
            # Untextured face: zero out UVs to avoid invalid export values
            poly.uv = [rvstruct.UV(uv=(0.0, 0.0)) for _ in range(len(vert_order))]

        model.polygons.append(poly)

    for vertex in bm.verts:
        coord = to_revolt_coord(vertex.co)
        normal = to_revolt_axis(vertex.normal)
        rvvert = rvstruct.Vertex()
        rvvert.position = rvstruct.Vector(data=coord)
        rvvert.normal = rvstruct.Vector(data=normal)
        model.vertices.append(rvvert)

    diagnostics.report()
    bm.free()

def set_material_to_col(mesh_objects):
    if not mesh_objects:
        print("No mesh objects selected for material assignment.")
        return

    scene = bpy.context.scene
    if not hasattr(scene, "material_choice"):
        print("[WARN] Scene has no 'material_choice' property; cannot assign COL materials.")
        return

    # Set global choice
    scene.material_choice = 'COL'

    # Select all target meshes
    bpy.ops.object.select_all(action='DESELECT')
    for obj in mesh_objects:
        obj.select_set(True)

    # Ensure a valid active object
    bpy.context.view_layer.objects.active = mesh_objects[0]

    # Ensure OBJECT mode
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')

    # Let the operator handle edit mode + face selection internally
    bpy.ops.object.assign_materials_impexp()

    print("Assigned COL materials to all mesh objects.")


def set_material_to_texture(mesh_objects):
    if not mesh_objects:
        print("No mesh objects selected for material assignment.")
        return

    scene = bpy.context.scene
    if not hasattr(scene, "material_choice"):
        print("[WARN] Scene has no 'material_choice' property; cannot assign UV_TEX materials.")
        return

    # Set global choice
    scene.material_choice = 'UV_TEX'

    # Select all target meshes
    bpy.ops.object.select_all(action='DESELECT')
    for obj in mesh_objects:
        obj.select_set(True)

    # Ensure a valid active object
    bpy.context.view_layer.objects.active = mesh_objects[0]

    # Ensure OBJECT mode
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')

    # Let the operator handle edit mode + face selection internally
    bpy.ops.object.assign_materials_impexp()

    print("Assigned UV_TEX materials to all mesh objects.")
