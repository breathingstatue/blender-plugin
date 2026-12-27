"""Play one RVGL animation as an isolated collection instance on the timeline."""
from functools import lru_cache
import math
from pathlib import Path

import bpy
from bpy.app.handlers import persistent
from mathutils import Quaternion, Vector

from . import m_in, model_settings
from .animation_format import parse
from .common import to_blender_axis, to_blender_coord
from .rvstruct import Model


def rotation(fields, prefix=''):
    axis = fields.get(prefix + 'rotationaxis', (0, -1, 0))
    angle = fields.get(prefix + 'rotationamount', 0)
    return Vector(to_blender_axis(axis)).normalized(), math.radians(angle)


@lru_cache(maxsize=4)
def timeline(source, slot):
    anim = parse(source)[1][slot]
    pose = {}
    for number, bone in anim.indexed('bone', 'boneid').items():
        fields = bone.fields
        location = Vector(to_blender_coord(fields.get('offsettranslation', (0, 0, 0))))
        pose[number] = location, Quaternion(*rotation(fields, 'offset')), True
    steps = []
    elapsed = 0.0
    for frame in anim.indexed('keyframe', 'framenr').values():
        duration = frame.fields.get('time', 1)
        next_pose, moves = {}, {}
        changes = frame.indexed('bone', 'boneid')
        for number, (loc, rot, visible) in pose.items():
            fields = changes[number].fields if number in changes else {}
            delta = Vector(to_blender_coord(fields.get('translation', (0, 0, 0))))
            axis, angle = rotation(fields)
            visible = fields.get('visible', visible)
            moves[number] = loc, rot, delta, axis, angle, visible
            next_pose[number] = loc + delta, rot @ Quaternion(axis, angle), visible
        steps.append((elapsed, duration, frame.fields.get('type', 0), moves))
        elapsed += duration
        pose = next_pose
    return elapsed, anim.fields.get('mode', 0), steps, pose


def ease(t, kind):
    if kind == 1:
        return t * t
    if kind == 2:
        return 1 - (1 - t) ** 2
    if kind == 3:
        return t * t * (3 - 2 * t)
    if kind == 4:
        return t - 0.25 * math.sin(2 * math.pi * t)
    return t


def pose_at(source, slot, seconds):
    length, mode, steps, final = timeline(source, slot)
    t = max(seconds, 0)
    if mode == 0:
        t %= length
    elif mode == 2:
        t = length - abs(t % (2 * length) - length)
    for start, duration, kind, moves in steps:
        if t < start + duration:
            amount = ease((t - start) / duration, kind)
            return {number: (loc + amount * delta, rot @ Quaternion(axis, angle * amount), visible)
                    for number, (loc, rot, delta, axis, angle, visible) in moves.items()}
    return final


@persistent
def update_preview(scene, depsgraph=None):
    instance = scene.rv_animation_preview
    if not instance or not instance.instance_collection:
        return
    collection = instance.instance_collection
    if 'rv_animation_source' not in collection:
        return
    seconds = (scene.frame_current + scene.frame_subframe - scene.frame_start) * scene.render.fps_base / scene.render.fps
    pose = pose_at(collection['rv_animation_source'], collection['rv_animation_slot'], seconds)
    for obj in collection.objects:
        number = obj.get('rv_animation_bone')
        if number in pose:
            loc, rot, visible = pose[number]
            obj.location = loc
            obj.rotation_quaternion = rot
            obj.hide_viewport = not visible
            obj.hide_render = not visible


def preview_mesh(name, folder, scene):
    # A model declaration is a basename within RVGL's model search folders.
    if not name or Path(name).name != name or ':' in name or name in {'.', '..'}:
        return None
    filename = name if name.lower().endswith('.m') else name + '.m'
    if folder:
        folders = [folder / 'custom']
        if folder.parent.name.lower() == 'levels':
            folders.append(folder.parent.parent / 'models')
        for directory in folders:
            path = directory / filename
            if not path.is_file():
                continue
            source_key = str(path), str(path.stat().st_mtime_ns)
            for mesh in bpy.data.meshes:
                if (mesh.get('rv_preview_file'), mesh.get('rv_preview_stamp')) == source_key:
                    return mesh
            with path.open('rb') as stream:
                model = Model(stream)
            config = dict(mode='LEVEL_TEXTURES', prefix=folder.name.lower(), folder=str(folder))
            mesh = m_in.import_m_mesh(model, filename, str(path), scene, name, texture_settings=config)
            mesh['rv_preview_file'], mesh['rv_preview_stamp'] = source_key
            return mesh
    return next((obj.data for obj in scene.objects if obj.type == 'MESH'
                 and model_settings.filename(obj).casefold() == filename.casefold()), None)


def discard(collection, instance):
    if instance:
        bpy.data.objects.remove(instance, do_unlink=True)
    if collection and collection.users == 0:
        for obj in list(collection.objects):
            mesh = obj.data
            collection.objects.unlink(obj)
            if not obj.users:
                bpy.data.objects.remove(obj)
            if mesh and not mesh.users and 'rv_preview_file' in mesh:
                bpy.data.meshes.remove(mesh)
        bpy.data.collections.remove(collection)


def remove_preview(scene):
    instance = scene.rv_animation_preview
    scene.rv_animation_preview = None
    if instance and instance.instance_collection and 'rv_animation_source' in instance.instance_collection:
        if instance.name in scene.collection.objects:
            scene.collection.objects.unlink(instance)
        # A copied scene may share the previous instance.
        if not instance.users:
            discard(instance.instance_collection, instance)


def build_preview(scene, source, slot, folder):
    models, animations = parse(source)
    if slot not in animations:
        raise ValueError(f'No animation in slot {slot}.')
    anim = animations[slot]
    title = anim.fields.get('name', 'DEFAULT')
    collection = bpy.data.collections.new(f'RV Animation {slot} - {title}')
    instance = None
    old = scene.rv_animation_preview
    missing, objects = set(), {}
    try:
        collection['rv_animation_source'] = source
        collection['rv_animation_slot'] = slot
        meshes = {}
        for number, bone in anim.indexed('bone', 'boneid').items():
            model = bone.fields.get('modelid', -1)
            if model >= 0 and model not in meshes:
                meshes[model] = preview_mesh(models[model], folder, scene)
                if meshes[model] is None:
                    missing.add(models[model])
            obj = bpy.data.objects.new(f'{number} - {models.get(model, "Pivot")}', meshes.get(model))
            collection.objects.link(obj)
            obj.rotation_mode = 'QUATERNION'
            obj.empty_display_type = 'ARROWS'
            obj['rv_animation_bone'] = number
            if number:
                obj.parent = objects[bone.fields.get('parent', 0)]
            objects[number] = obj
        instance = bpy.data.objects.new(collection.name, None)
        instance.instance_type = 'COLLECTION'
        instance.instance_collection = collection
        scene.collection.objects.link(instance)
        if old:
            instance.matrix_world = old.matrix_world
        scene.rv_animation_preview = instance
        update_preview(scene)
    except Exception:
        scene.rv_animation_preview = old
        discard(collection, instance)
        raise
    if old:
        scene.rv_animation_preview = old
        remove_preview(scene)
        scene.rv_animation_preview = instance
    return sorted(missing)
