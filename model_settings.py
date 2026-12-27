"""Object-owned model settings and non-destructive migration of legacy slots."""
import os
import re

import bpy
from bpy.app.handlers import persistent

from . import common

MODES = [
    ('UNSET', 'Choose Texture Source', 'Resolve this model before using its textures'),
    ('LEVEL_TEXTURES', 'Track Textures', 'Use the shared Track / Texture Base'),
    ('TEXTURE_NAME', 'Single Texture', 'Use one texture image'),
    ('VERTEX_COLOR', 'Vertex Colours', 'Use no image textures'),
]
PROPERTIES = ('rv_model_filename', 'rv_texture_source', 'rv_texture_file',
              'rv_texture_folder', 'rv_texture_prefix')


def basename(path):
    return str(path or '').replace('\\', '/').rstrip('/').rsplit('/', 1)[-1]


def identity(name):
    # Strip Blender duplicates, not deliberate suffixes such as tree_01.
    name = re.sub(r'\.\d{3,}$', '', basename(name)).lower().strip()
    return re.sub(r'\.(m|prm|w|bmp)$', '', name)


def filename(obj, extension='.m'):
    stored = getattr(obj, 'rv_model_filename', '') or obj.get('rv_model_filename', '')
    if stored:
        return identity(stored) + extension
    source = obj.get('source_path') or obj.get('rv_source_filename')
    return identity(source or obj.name) + extension


def legacy_settings(scene, names):
    """Return only an unambiguous legacy match; never rewrite the old slots."""
    names = {identity(name) for name in names if name}
    slots = []
    for i in range(common.MAX_MODEL_SLOTS):
        name = common.get_scene_value(scene, f'm_model_name_{i}', '')
        if name:
            slots.append((name, common.get_scene_value(scene, f'm_texture_mode_{i}', 'VERTEX_COLOR'),
                          common.get_scene_value(scene, f'm_texture_path_{i}', '')))
    matches = [slot for slot in slots if identity(slot[0]) in names]
    if not matches:
        # Older tools truncated names and stripped numeric suffixes. Permit that
        # fallback only when all matching slots describe the same configuration.
        aliases = {common.clean_model_base_name(name) for name in names}
        matches = [slot for slot in slots if common.clean_model_base_name(slot[0]) in aliases]
    if not matches:
        return None
    configs = {(mode, path) for _, mode, path in matches}
    # This exact placeholder was injected by the old importer, not selected by
    # the user. A real configuration for the same model takes precedence.
    placeholder = ('LEVEL_TEXTURES', 'C:/GAMES/RVGL/packs/game_files/levels/toy2/')
    if len(configs) > 1:
        configs.discard(placeholder)
    if len(configs) != 1:
        raise ValueError('Conflicting legacy texture settings. Choose this object\'s texture source.')
    mode, path = configs.pop()
    track = common.get_scene_value(scene, 'level_texture_base', '').strip().lower()
    if mode == 'LEVEL_TEXTURES':
        is_path = '/' in path or '\\' in path
        prefix = basename(path).lower() if is_path else path.strip().lower()
        return dict(mode=mode, prefix='' if prefix == track else prefix,
                    folder=path if is_path else '', file='')
    return dict(mode=mode, prefix='', folder='', file=path if mode == 'TEXTURE_NAME' else '')


def store(obj, config, model_filename=None):
    obj.rv_texture_source = config['mode']
    obj.rv_texture_prefix = config.get('prefix', '')
    obj.rv_texture_folder = config.get('folder', '')
    obj.rv_texture_file = config.get('file', '')
    obj.rv_model_filename = model_filename or filename(obj)
    if 'rv_model_settings_error' in obj:
        del obj['rv_model_settings_error']


def resolve(obj, scene, *, migrate=True):
    if obj is None:
        return None
    mode = getattr(obj, 'rv_texture_source', 'UNSET')
    if mode != 'UNSET':
        return dict(mode=mode, prefix=obj.rv_texture_prefix,
                    folder=obj.rv_texture_folder, file=obj.rv_texture_file)
    config = legacy_settings(scene, [obj.name, obj.data.name if obj.data else '',
                                     obj.get('source_path', ''), obj.rv_model_filename])
    if config and migrate:
        store(obj, config)
    return config


def require(obj, scene):
    config = resolve(obj, scene)
    if config is None:
        raise ValueError('Choose the model texture source in Object Properties.')
    if config['mode'] == 'LEVEL_TEXTURES' and not texture_base(config, scene):
        raise ValueError('Enter the shared Track / Texture Base in Object Properties.')
    if config['mode'] == 'TEXTURE_NAME' and not config['file'].strip():
        raise ValueError('Choose a single texture in Object Properties.')
    return config


def texture_base(config, scene):
    if config['mode'] == 'TEXTURE_NAME':
        return os.path.splitext(basename(config['file']))[0].lower()
    return (config.get('prefix') or common.get_scene_value(scene, 'level_texture_base', '')).strip().lower()


def binding(obj, scene):
    """A missing/ambiguous model must not accidentally use another model's slot."""
    try:
        config = resolve(obj, scene)
    except ValueError as exc:
        obj['rv_model_settings_error'] = str(exc)
        return 'UNSET', ''
    return (config['mode'], texture_base(config, scene)) if config else ('UNSET', '')


def texture_path(config, scene, page, model_path):
    if not 0 <= page < common.TEX_PAGES_MAX or config['mode'] == 'VERTEX_COLOR':
        return None
    parent = os.path.dirname(bpy.path.abspath(model_path))
    if config['mode'] == 'TEXTURE_NAME':
        path = config['file']
        if not path:
            return None
        path = bpy.path.abspath(path) if path.startswith('//') else path
        path = path if os.path.isabs(path) else os.path.join(parent, path)
    else:
        folder = config.get('folder')
        folder = bpy.path.abspath(folder) if folder else parent
        path = os.path.join(folder, common.int_to_texture(page, texture_base(config, scene)))
    return path if os.path.isfile(path) else None


@persistent
def migrate_on_load(_=None):
    for scene in bpy.data.scenes:
        for obj in scene.objects:
            if getattr(obj, 'is_model', False):
                try:
                    if resolve(obj, scene) is None:
                        obj['rv_model_settings_error'] = 'No matching legacy slot. Choose a texture source.'
                except ValueError as exc:
                    obj['rv_model_settings_error'] = str(exc)
            if getattr(obj, 'is_instance', False) and not obj.rv_model_filename:
                obj.rv_model_filename = filename(obj, '.prm')


def migrate_when_ready():
    # Add-on enable runs inside Blender's RestrictBlend context. A timer runs
    # after registration, when the current file's scenes are accessible again.
    if not hasattr(bpy.data, 'scenes'):
        return 0.1
    migrate_on_load()
    return None


def register():
    bpy.types.Object.rv_model_filename = bpy.props.StringProperty(name='Model Filename')
    bpy.types.Object.rv_texture_source = bpy.props.EnumProperty(name='Texture Source', items=MODES, default='UNSET', update=source_changed)
    bpy.types.Object.rv_texture_file = bpy.props.StringProperty(name='Texture File', subtype='FILE_PATH')
    bpy.types.Object.rv_texture_folder = bpy.props.StringProperty(name='Texture Folder', subtype='DIR_PATH')
    bpy.types.Object.rv_texture_prefix = bpy.props.StringProperty(
        name='Texture Base Override', description='Leave blank to use the shared Track / Texture Base')
    if migrate_on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(migrate_on_load)
    if not bpy.app.timers.is_registered(migrate_when_ready):
        bpy.app.timers.register(migrate_when_ready, first_interval=0.1)


def unregister():
    if bpy.app.timers.is_registered(migrate_when_ready):
        bpy.app.timers.unregister(migrate_when_ready)
    if migrate_on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(migrate_on_load)
    for name in PROPERTIES:
        delattr(bpy.types.Object, name)


def source_changed(obj, context):
    if obj.rv_texture_source != 'UNSET' and not obj.rv_model_filename:
        obj.rv_model_filename = filename(obj)
    if obj.rv_texture_source != 'UNSET' and 'rv_model_settings_error' in obj:
        del obj['rv_model_settings_error']
