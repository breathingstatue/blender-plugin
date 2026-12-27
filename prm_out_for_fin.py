"""
Name:    prm_out_for_fin
Purpose: Exports Probe mesh files (.prm) for Instances (.fin)

Description:
Meshes used for instanced objects.
"""

import os
import bpy
import bmesh
import importlib
from mathutils import Color, Vector, Matrix

from . import common
from . import rvstruct
from . import img_in
from . import layers

from .common import (
    dprint, get_all_lod, triangulate_ngons, queue_error,
    FACE_QUAD, FACE_PROP_MASK, texture_to_int, FACE_ENV,
    to_revolt_coord, to_revolt_axis, rvbbox_from_bm,
    center_from_rvbbox, radius_from_bmesh
)
from .layers import *

# --- Safe modern reload logic (Blender dev-mode hot reload) ---
if "bpy" in locals():
    importlib.reload(common)
    importlib.reload(rvstruct)
    importlib.reload(img_in)
    importlib.reload(layers)

def export_file(filepath, scene):
    obj = bpy.context.view_layer.objects.active
    print("Exporting PRM for {}...".format(obj.name))
    meshes = []

    # Checks if other LoDs are present
    if "|q" in obj.data.name:
        dprint("LODs present.")
        meshes = get_all_lod(obj.data.name.split('|')[0])
        print([m.name for m in meshes])
    else:
        dprint("No LOD present.")
        meshes.append(obj.data)

    # Exports all meshes to the PRM file
    with open(filepath, "wb") as file:
        for me in meshes:
            print("Exporting mesh {} of {}".format(
                meshes.index(me), len(meshes)))
            # Exports the mesh as a PRM object
            prm = export_mesh(me, obj, scene, filepath)
            # Writes the PRM object to a file
            if prm:
                prm.write(file)
                
def get_texture_from_material(face, obj):
    # Check if the object has materials
    if obj.material_slots:
        if face.material_index < len(obj.material_slots):
            mat = obj.material_slots[face.material_index].material
            if mat and mat.node_tree:
                for node in mat.node_tree.nodes:
                    if node.type == 'TEX_IMAGE':
                        image = node.image
                        if image:
                            return image  # Return the existing image if found
                        else:
                            print(f"No image found for material: {mat.name} on {obj.name}")

    if obj.material_slots:
        for mat in obj.material_slots:
            if mat.material and mat.material.node_tree:
                for node in mat.material.node_tree.nodes:
                    if node.type == 'TEX_IMAGE':
                        return node.image

    # Final fallback if no image is found
    print(f"Error: No material found for {obj.name}")
    return None

def export_mesh(me, obj, scene, filepath, world=None, *, apply_transform=True,
                prefer_texture_numbers=False):
    """
    This exports an object to an rvstruct object. This is also used for .w
    meshes since they're pretty much the same as PRM. The only additions are
    boundaries and the per-face environment color.
    If an rvstruct world object is provided, this will return an rvstruct.mesh
    instead of an rvstruct.PRM.
    FIN callers disable apply_transform because the instance matrix already
    stores rotation and scale; direct PRM exports retain the scene settings.
    prefer_texture_numbers reads an existing face texture layer for FIN without
    reassigning viewport materials. Meshes without that layer use materials.
    """
    # Creates a bmesh from the supplied mesh
    bm = bmesh.new()
    bm.from_mesh(me)

    if world is None:
        # Applies the object scale if enabled
        if apply_transform and scene.apply_scale:
            bmesh.ops.scale(
                bm,
                vec=obj.scale,
                verts=bm.verts
            )
        # Applies the object rotation if enabled
        if apply_transform and scene.apply_rotation:
            bmesh.ops.rotate(
                bm,
                cent=obj.location,
                matrix=obj.rotation_euler.to_matrix(),
                space=obj.matrix_basis,
                verts=bm.verts
            )
    else:

        # Removes the parent for exporting
        parent = obj.parent
        if parent:
            mat = obj.matrix_world.copy()
            old_mat = obj.matrix_basis.copy()
            obj.parent = None
            obj.matrix_world = mat

        spc = obj.matrix_basis
        bmesh.ops.scale(
            bm,
            vec=obj.scale,
            space=spc,
            verts=bm.verts
        )
        bmesh.ops.transform(
            bm,
            matrix=Matrix.Translation(obj.location),
            space=spc,
            verts=bm.verts
        )
        bmesh.ops.rotate(
            bm,
            cent=obj.location,
            matrix=obj.rotation_euler.to_matrix(),
            space=spc,
            verts=bm.verts
        )

        # Restores the parent relationship
        if parent and not obj.parent:
            obj.parent = parent
            obj.matrix_basis = old_mat

    if scene.triangulate_ngons:
        num_ngons = triangulate_ngons(bm)
        if num_ngons > 0:  # Check if the number of n-gons is greater than zero
            print("Triangulated {} n-gons".format(num_ngons))

    # Gets layers
    uv_layer = bm.loops.layers.uv.get("UVMap")
    vc_layer = (bm.loops.layers.color.get("Col") or 
                bm.loops.layers.color.new("Col"))
    env_layer = (bm.loops.layers.color.get("Env") or
                 bm.loops.layers.color.new("Env"))
    env_alpha_layer = (bm.faces.layers.float.get("EnvAlpha") or
                       bm.faces.layers.float.new("EnvAlpha"))
    va_layer = (bm.loops.layers.color.get("Alpha") or
                bm.loops.layers.color.new("Alpha"))
    has_texnum_layer = bm.faces.layers.int.get('Texture Number') is not None
    texnum_layer = (bm.faces.layers.int.get("Texture Number") or
                    bm.faces.layers.int.new("Texture Number"))
    type_layer = (bm.faces.layers.int.get("Type") or
                    bm.faces.layers.int.new("Type"))

    # Creates an empty PRM or Mesh structure
    if world is None:
        prm = rvstruct.PRM()
    else:
        prm = rvstruct.Mesh()

    prm.polygon_count = len(bm.faces)
    if prm.polygon_count > 65535:
        queue_error(
            "exporting mesh",
            "Too many polygons, try splitting up your mesh."
        )
        return None

    prm.vertex_count = len(bm.verts)
    if prm.vertex_count > 65535:
        queue_error(
            "exporting mesh",
            "Too many vertices, try splitting up your mesh."
        )
        return None

    for face in bm.faces:
        poly = rvstruct.Polygon()
        is_quad = len(face.verts) == 4

        poly.type = face[type_layer] & FACE_PROP_MASK

        # Sets the quad flag on the polygon
        if is_quad:
            poly.type |= FACE_QUAD

        # --- decide texture index for this face (DO NOT overwrite a valid texnum) ---
        # 1) Prefer explicit "Texture Number" layer when scene.use_tex_num is True
        face_texnum = -1
        if texnum_layer:
            try:
                face_texnum = int(face[texnum_layer])
            except Exception:
                face_texnum = -1

        if scene.use_tex_num or (prefer_texture_numbers and has_texnum_layer):
            # honor the layer strictly; -1 means "no texture"
            poly.texture = face_texnum
        else:
            mat = obj.material_slots[face.material_index].material if face.material_index < len(obj.material_slots) else None
            poly.texture = common.texture_page_from_material(mat, common.object_texture_base(obj, scene))

        # Sets vertex indices for the polygon
        vert_order = [2, 1, 0, 3] if not is_quad else [3, 2, 1, 0]
        for i in vert_order:
            if i < len(face.verts):
                poly.vertex_indices.append(face.verts[i].index)
            else:
                # Fills up unused indices with 0s
                poly.vertex_indices.append(0)

        # write the vertex colors
        for i in vert_order:
            if i < len(face.verts):
                # Gets color from the channel or falls back to a default value
                white = Color((1, 1, 1))
                color = face.loops[i][vc_layer] if vc_layer else white
                alpha = face.loops[i][va_layer] if va_layer else white
                col = rvstruct.Color(color=(int(color[0] * 255),
                                            int(color[1] * 255),
                                            int(color[2] * 255)),
                                     alpha=255-int(((alpha[0] + alpha[1] + alpha[2]) * 255)  / 3))
                poly.colors.append(col)
            else:
                # Writes white
                col = rvstruct.Color(color=(255, 255, 255), alpha=255)
                poly.colors.append(col)

        # Writes the UV
        for i in vert_order:
            if i < len(face.verts) and uv_layer:
                uv = face.loops[i][uv_layer].uv
                poly.uv.append(rvstruct.UV(uv=(uv[0], 1 - uv[1])))
            else:
                poly.uv.append(rvstruct.UV())

        if world is not None:
            if (poly.type & FACE_ENV):
                rgb = [int(c * 255) for c in get_average_vcol2([face], env_layer)]
                alpha = int(face[env_alpha_layer] * 255)
                col = rvstruct.Color(color=rgb, alpha=alpha)
                world.env_list.append(col)

        prm.polygons.append(poly)

    # export vertex positions and normals
    for vertex in bm.verts:
        coord = to_revolt_coord(vertex.co)
        normal = to_revolt_axis(vertex.normal)
        rvvert = rvstruct.Vertex()
        rvvert.position = rvstruct.Vector(data=coord)
        rvvert.normal = rvstruct.Vector(data=normal)
        prm.vertices.append(rvvert)

    # World extras
    if world is not None:
        # Skip empty meshes (0 verts) – they have no valid PRM representation
        if len(bm.verts) == 0:
            dprint(f"[Re-Volt Export] Skipping empty mesh (0 verts): {obj.name}")
            bm.free()
            return None

        rvbbox = rvbbox_from_bm(bm)
        center = center_from_rvbbox(rvbbox)
        radius = radius_from_bmesh(bm, center)
        prm.bound_ball_center = rvstruct.Vector(data=center)
        prm.bound_ball_radius = radius
        prm.bbox = rvstruct.BoundingBox(data=rvbbox)

    bm.free()
    return prm