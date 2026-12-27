"""
Name:    fin_out
Purpose: Exports Re-Volt instance files (.fin)

Description:
Exports Instance files.
"""

import os
import io
import re
import bpy
from . import common, rvstruct, prm_out_for_fin
from . import model_settings
from .rvstruct import Instances, Instance, Vector, Matrix, Color
from .common import (
    to_revolt_coord, to_or_matrix, clean_model_base_name,
    FIN_SET_MODEL_RGB, FIN_ENV, FIN_HIDE, FIN_NO_MIRROR, FIN_NO_LIGHTS,
    FIN_NO_CAMERA_COLLISION, FIN_NO_OBJECT_COLLISION
)

if "bpy" in locals():
    import importlib
    importlib.reload(common)
    importlib.reload(rvstruct)
    importlib.reload(prm_out_for_fin)

def export_file(filepath, scene):
    print("Starting export...")
    fin = rvstruct.Instances()

    def _is_instance(obj):
        return getattr(obj, "is_instance", obj.get("is_instance", False))

    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    print("Switched to Object Mode")

    mesh_objects = [
        obj for obj in scene.objects
        if obj.type == 'MESH' and _is_instance(obj)
    ]
    if not mesh_objects:
        print("No mesh objects available for export.")
        return

    print(f"Found {len(mesh_objects)} mesh objects")

    if not common.get_scene_value(scene, 'level_texture_base', ''):
        legacy_bases = {common.object_texture_base(obj, scene) for obj in mesh_objects}
        legacy_bases.discard('')
        if len(legacy_bases) != 1:
            raise ValueError('Enter the shared Track / Texture Base before exporting instances.')
        common.set_scene_value(scene, 'level_texture_base', legacy_bases.pop())
    for obj in mesh_objects:
        if not obj.rv_model_filename:
            obj.rv_model_filename = model_settings.filename(obj, '.prm')
        obj['rv_material_target'] = 'FIN'
        obj.is_car_part = False

    exported_models = {}
    folder = os.path.dirname(filepath)

    for obj in mesh_objects:
        # FIN stores eight-character model references, not Blender names.
        # Compare exported bytes to distinguish truncated-name collisions.
        meshes = (common.get_all_lod(obj.data.name.split('|')[0])
                  if '|q' in obj.data.name else [obj.data])
        stream = io.BytesIO()
        for mesh in meshes:
            # FIN carries each object's transform. Keep the shared PRM in
            # local coordinates so rotated/scaled copies reuse one model.
            prm = prm_out_for_fin.export_mesh(
                mesh, obj, scene, filepath, apply_transform=False,
                prefer_texture_numbers=True)
            if prm:
                prm.write(stream)
        payload = stream.getvalue()
        base = re.sub(r'[^a-z0-9_-]', '_', model_settings.identity(model_settings.filename(obj, '.prm')))[:8] or 'model'
        if base in {'con', 'prn', 'aux', 'nul', *(f'com{i}' for i in range(1, 10)),
                    *(f'lpt{i}' for i in range(1, 10))}:
            base += '_'
        mesh_base_name = base
        index = 1
        while mesh_base_name in exported_models and exported_models[mesh_base_name] != payload:
            suffix = str(index)
            mesh_base_name = base[:8 - len(suffix)] + suffix
            index += 1
        model_fname = f"{mesh_base_name}.prm"
        export_path = os.path.join(folder, model_fname)

        if mesh_base_name not in exported_models:
            print(f"Exporting model: {os.path.basename(export_path)}")
            with open(export_path, 'wb') as model_file:
                model_file.write(payload)
            exported_models[mesh_base_name] = payload
        else:
            print(f"Skipping duplicate export for: {mesh_base_name}")

        instance_name = mesh_base_name[:8].upper()

        instance = Instance()
        instance.name = instance_name + "\x00"

        fin_col = getattr(obj, "fin_col", obj.get("fin_col", [0.5, 0.5, 0.5]))
        instance.color = (
            int(fin_col[0] * 255) - 128,
            int(fin_col[1] * 255) - 128,
            int(fin_col[2] * 255) - 128,
        )

        fin_envcol = getattr(obj, "fin_envcol", obj.get("fin_envcol", [0.5, 0.5, 0.5, 1.0]))
        instance.env_color = Color(
            color=(int(fin_envcol[0] * 255),
                   int(fin_envcol[1] * 255),
                   int(fin_envcol[2] * 255)),
            alpha=int((1 - fin_envcol[3]) * 255)
        )

        instance.position = Vector(data=to_revolt_coord(obj.matrix_world.translation))
        instance.or_matrix = Matrix()
        instance.or_matrix.data = to_or_matrix(obj.matrix_world)

        def _flag(obj, name):
            return getattr(obj, name, obj.get(name, False))

        instance.flag = 0
        if _flag(obj, "fin_env"):
            instance.flag |= FIN_ENV
        if _flag(obj, "fin_model_rgb"):
            instance.flag |= FIN_SET_MODEL_RGB
        if _flag(obj, "fin_hide"):
            instance.flag |= FIN_HIDE
        if _flag(obj, "fin_no_mirror"):
            instance.flag |= FIN_NO_MIRROR
        if _flag(obj, "fin_no_lights"):
            instance.flag |= FIN_NO_LIGHTS
        if _flag(obj, "fin_no_cam_coll"):
            instance.flag |= FIN_NO_CAMERA_COLLISION
        if _flag(obj, "fin_no_obj_coll"):
            instance.flag |= FIN_NO_OBJECT_COLLISION

        fin.instances.append(instance)

    fin.instance_count = len(fin.instances)

    print("Writing to FIN file...")
    with open(filepath, "wb") as fd:
        fin.write(fd)
    print(f"Export complete: {len(fin.instances)} instances exported to {filepath}")
