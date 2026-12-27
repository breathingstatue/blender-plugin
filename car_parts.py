"""Car identity independent of editable Blender object names."""

import os
import re

PREFIXES = ("body", "wheel", "axle", "spring", "pin", "spinner")
MODEL_ROLES = ("body", "wheelfl", "wheelfr", "wheelbl", "wheelbr") + tuple(
    f"{kind}{i}" for kind in ("spring", "axle", "pin") for i in range(4)
)


def is_car_part(obj):
    target = obj.get('rv_material_target')
    if target:
        return target == 'CAR'
    if obj.get("rv_car_role") or getattr(obj, "is_car_part", False):
        return True
    if getattr(obj, 'is_instance', False) or getattr(obj, 'is_model', False):
        return False
    if any(prefix in obj.name.lower() for prefix in PREFIXES):
        return True
    import bpy
    return bool(getattr(bpy.context.scene, 'rv_car_project', False)
                and obj.type == 'MESH' and not is_collision_part(obj))


def is_collision_part(obj):
    return bool(getattr(obj, 'is_hull_convex', False) or getattr(obj, 'is_hull_sphere', False))


def is_part_kind(obj, kind):
    return (obj.get("rv_car_role") or obj.name.lower()).startswith(kind)


def model_filename(obj):
    """Keep shared source filenames despite Blender's uniqueness suffixes.

    An intentional rename to a different base becomes the new export filename.
    """
    source = obj.get("rv_source_filename", "")
    stem = os.path.splitext(source)[0]
    if source and (obj.name == stem or re.fullmatch(re.escape(stem) + r'\.\d{3,}', obj.name)):
        return source
    name = re.sub(r'\.prm$', '', obj.name, flags=re.IGNORECASE)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).rstrip(' .')
    return (name or "part") + '.prm'


def role_names(role):
    legacy = {
        'wheelfl': ('wheell.prm',),
        'wheelfr': ('wheelr.prm',),
        'wheelbl': ('wheelfl.prm.001', 'wheell.prm.001'),
        'wheelbr': ('wheelfr.prm.001', 'wheelr.prm.001'),
    }.get(role, ())
    match = re.fullmatch(r'(spring|axle|pin)([0-3])', role)
    if match:
        kind, index = match.groups()
        suffix = '' if index == '0' else f'.{int(index):03d}'
        if kind == 'spring':
            side = ('springsl.prm', 'springsr.prm', 'springsr.prm.001', 'springsl.prm.001')[int(index)]
            legacy = (side, 'springs.prm' + suffix)
        else:
            side = ('fl.prm', 'fr.prm', 'fr.prm.001', 'fl.prm.001')[int(index)]
            legacy = (kind + side,)
        legacy += (kind + '.prm' + suffix, kind + suffix)
    return (role, role + '.prm', *legacy)


def inferred_role(obj):
    role = obj.get('rv_car_role', '')
    if role in (*MODEL_ROLES, 'spinner', 'aerial', 'extra'):
        return role
    # Ambiguous names (e.g. "wheel") require a position, never a guess.
    matches = [role for role in (*MODEL_ROLES, 'spinner', 'aerial')
               if obj.name.lower() in role_names(role)]
    return matches[0] if len(matches) == 1 else ''


def find_part(role, parent=None, aliases=()):
    import bpy
    objects = parent.children if parent is not None else bpy.context.scene.objects
    tagged = next((obj for obj in objects if obj.get('rv_car_role') == role), None)
    if tagged is not None:
        return tagged
    return next((obj for obj in objects if inferred_role(obj) == role), None) or next(
        (obj for obj in objects if not obj.get('rv_car_role') and obj.name in aliases), None)


def find_body():
    import bpy
    obj = bpy.context.view_layer.objects.active
    while obj is not None:
        if inferred_role(obj) == 'body':
            return obj
        obj = obj.parent
    return find_part('body')


def model_slot(role):
    return 19 if role == 'spinner' else MODEL_ROLES.index(role)
