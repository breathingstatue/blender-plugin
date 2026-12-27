"""Import, edit and export custom_animations.txt in a Blender scene."""
import os
from pathlib import Path
import tempfile

import bpy
from bpy.props import IntProperty, PointerProperty

from . import animation_format as fmt, animation_preview as preview


def source_of(scene):
    if scene.rv_animation_text is None:
        raise ValueError('Import or create an object animation first.')
    return scene.rv_animation_text.as_string()


def current_animation(scene):
    animations = fmt.parse(source_of(scene))[1]
    slot = scene.rv_animation_slot
    if slot not in animations:
        raise ValueError(f'No animation in slot {slot}. Available: {", ".join(map(str, animations))}.')
    return animations[slot]


def show_preview(scene):
    path = scene.rv_animation_text.get('rv_animation_path')
    folder = Path(bpy.path.abspath(path)).parent if path else None
    return preview.build_preview(scene, source_of(scene), scene.rv_animation_slot, folder)


def attach(scene, source, filepath=''):
    _, animations = fmt.parse(source)
    text = bpy.data.texts.new('custom_animations.txt')
    text.from_string(source)
    if filepath:
        text['rv_animation_path'] = str(filepath)
    scene.rv_animation_text = text
    scene.rv_animation_slot = next(iter(animations))
    scene.rv_animation_frame = next(iter(animations[scene.rv_animation_slot].indexed('keyframe', 'framenr')))
    scene.rv_animation_bone = 0
    return refresh(scene)


def refresh(scene):
    try:
        missing = show_preview(scene)
    except Exception as exc:
        preview.remove_preview(scene)
        return f'Animation saved in the scene. Preview unavailable: {exc}'
    if missing:
        return 'Showing pivots for missing models: ' + ', '.join(missing)
    return ''


def import_file(filepath, scene):
    path = Path(filepath)
    data = path.read_bytes()
    try:
        source = data.decode('utf-8-sig')
        encoding = 'utf-8-sig' if data.startswith(b'\xef\xbb\xbf') else 'utf-8'
    except UnicodeDecodeError:
        encoding = 'cp1252'
        source = data.decode(encoding)
    warning = attach(scene, source.replace('\r\n', '\n').replace('\r', '\n'), path)
    scene.rv_animation_text['rv_encoding'] = encoding
    scene.rv_animation_text['rv_crlf'] = b'\r\n' in data
    return warning


def export_file(filepath, scene):
    source = source_of(scene)
    fmt.parse(source)
    text = scene.rv_animation_text
    if text.get('rv_crlf', True):
        source = source.replace('\n', '\r\n')
    payload = source.encode(text.get('rv_encoding', 'utf-8'))
    path = Path(filepath)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        temp_path.write_bytes(payload)
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def motion_selection(scene):
    anim = current_animation(scene)
    nr, number = scene.rv_animation_frame, scene.rv_animation_bone
    frame = anim.indexed('keyframe', 'framenr').get(nr)
    if frame is None:
        raise ValueError(f'Slot {scene.rv_animation_slot} has no keyframe {nr}.')
    if number not in anim.indexed('bone', 'boneid'):
        raise ValueError(f'Slot {scene.rv_animation_slot} has no bone {number}.')
    return frame, frame.indexed('bone', 'boneid').get(number)


def register():
    bpy.types.Scene.rv_animation_text = PointerProperty(name='Animation text', type=bpy.types.Text)
    bpy.types.Scene.rv_animation_preview = PointerProperty(type=bpy.types.Object)
    bpy.types.Scene.rv_animation_slot = IntProperty(name='Animation slot', min=0, max=255)
    bpy.types.Scene.rv_animation_bone = IntProperty(name='Bone ID', min=0, max=15)
    bpy.types.Scene.rv_animation_frame = IntProperty(name='Keyframe number', min=0, max=255)
    bpy.app.handlers.frame_change_pre.append(preview.update_preview)


def unregister():
    bpy.app.handlers.frame_change_pre.remove(preview.update_preview)
    for name in ('text', 'preview', 'slot', 'bone', 'frame'):
        delattr(bpy.types.Scene, 'rv_animation_' + name)
