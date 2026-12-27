"""Whole-car export, staged outside the project before overwrite confirmation."""
import hashlib
from array import array
import io
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from types import SimpleNamespace
import uuid

import bpy
from .car_assets import SHADOW_ITEMS, HULL_ITEMS
from mathutils import Matrix
from .car_parts import MODEL_ROLES, find_body, find_part, model_filename, model_slot, inferred_role
from .common import get_scene_value, to_revolt_coord, to_revolt_camber
from . import prm_out, hul_out, carinfo


# Known blocks from the car format and custom-car examples. Unavailable values
# are omitted rather than replaced with invented physics or TODO comments.
FIELDS = {
    'BODY': 'ModelNum Offset Mass Inertia Gravity Hardness Resistance AngRes ResMod Grip StaticFriction KineticFriction',
    'WHEEL': 'ModelNum Offset1 Offset2 IsPresent IsPowered IsTurnable SteerRatio EngineRatio Radius Mass Gravity MaxPos SkidWidth ToeIn Camber AxleFriction Grip StaticFriction KineticFriction',
    'SPRING': 'ModelNum Offset Length Stiffness Damping Restitution',
    'PIN': 'ModelNum Offset Length',
    'AXLE': 'ModelNum Offset Length',
    'SPINNER': 'ModelNum Offset Axis AngVel',
    'AERIAL': 'SecModelNum TopModelNum Offset Direction Length Stiffness Damping',
    'AI': 'UnderThresh UnderRange UnderFront UnderRear UnderMax OverThresh OverRange OverMax OverAccThresh OverAccRange PickupBias BlockBias OvertakeBias Suspension Aggression',
    'CAMATTACHED': 'HoodOffset HoodLook RearOffset RearLook FixedOffset FixedLook UseDefault',
}
ROLES = (*MODEL_ROLES, 'spinner', 'aerial')
PENDING = {}


def safe_name(value):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', value).strip(' .')
    if not name or name.split('.')[0].upper() in {
        'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)),
        *(f'LPT{i}' for i in range(1, 10)),
    }:
        raise ValueError(f'Invalid export filename: {value!r}')
    return name


def active_line(line):
    # RVGL's backward-compatible ;) prefix denotes an active setting.
    line = re.sub(r'^\s*;\)', '', line)
    quoted = False
    for index, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == ';' and not quoted:
            return line[:index].strip()
    return line.strip()


def field_value(lines, key):
    for line in reversed(lines):
        pattern = re.escape(key).replace(r'\ ', r'\s+')
        match = re.match(r'^' + pattern + r'\s+(.+)$', active_line(line), re.I)
        if match:
            return match[1].strip()
    return None


class BlockAnchor(str):
    """An invisible root-line placeholder for a block's original location."""

    def __new__(cls, label, opening):
        anchor = super().__new__(cls, '')
        anchor.label = label
        anchor.opening = opening
        anchor.closing = '}'
        return anchor


def root_field_end(lines):
    """Insert new root settings before the first block's heading."""
    end = next((i for i, line in enumerate(lines) if isinstance(line, BlockAnchor)), len(lines))
    while end and not active_line(lines[end - 1]):
        end -= 1
    return end


def set_field(lines, key, value):
    pattern = re.compile(r'^' + re.escape(key) + r'\s', re.I)
    found = False
    result = []
    for line in lines:
        if pattern.match(active_line(line)):
            if not found and value is not None:
                result.append(f'{key}\t{value}')
            found = True
        elif not re.match(r'^\s*; TODO: ' + re.escape(key) + r'\b', line, re.I):
            result.append(line)
    if not found and value is not None:
        result.insert(root_field_end(result), f'{key}\t{value}')
    lines[:] = result


def read_document(text, preserve_layout=False):
    """Keep unrecognised settings and comments; edit only known block fields."""
    # Custom cars also use grouped numbered blocks and braces on the next line.
    kinds = '|'.join(FIELDS)
    text = re.sub(r'(?im)^([ \t]*(?:;\))?(?:' + kinds + r')(?:[ \t]+[\d, -]+)?)[ \t]*\n[ \t]*\{', r'\1 {', text)
    def expand(match):
        kind, numbers, content = match.groups()
        if numbers.strip().isdigit():
            return match[0]
        indices = []
        for item in numbers.split(','):
            bounds = [int(n) for n in item.strip().split('-')]
            indices.extend(range(bounds[0], bounds[-1] + 1))
        return '\n'.join(f'{kind} {i} {{\n{content}\n}}' for i in indices)
    text = re.sub(r'(?im)^[ \t]*(?:;\))?(WHEEL|SPRING|PIN|AXLE)[ \t]+([\d, -]+)[ \t]*\{([^{}]*)\}', expand, text)
    root, blocks = [], {}
    current = root
    anchor = None
    for line in text.splitlines():
        if re.match(r'^\s*; TODO:', line, re.I):
            continue
        code = active_line(line)
        match = re.match(r'^(\w+)(?:\s+(\d+))?\s*\{', code)
        if match:
            key = match[1].upper() + ((' ' + match[2]) if match[2] else '')
            if current is not root or key in blocks:
                raise ValueError('Nested or duplicate parameter blocks need manual review: ' + key)
            current = blocks.setdefault(key, [])
            if preserve_layout:
                anchor = BlockAnchor(key, line)
                root.append(anchor)
        elif code.startswith('}'):
            if current is not root and anchor is not None:
                anchor.closing = line
                anchor = None
            current = root
        elif code == '{':
            continue
        else:
            current.append(line)
    return root, blocks


def vector(value):
    return ' '.join(f'{n:.6f}' for n in to_revolt_coord(value))


def block_name(role):
    if role.startswith('wheel'):
        return f'WHEEL {MODEL_ROLES.index(role) - 1}'
    match = re.fullmatch(r'(spring|axle|pin)([0-3])', role)
    return f'{match[1].upper()} {match[2]}' if match else role.upper()


def part_transform(obj, body):
    """Export frame, including parent inverses and unparented part transforms."""
    if obj == body:
        return obj.matrix_world.copy()
    return body.matrix_world.inverted_safe() @ obj.matrix_world


def part_position(obj, body):
    return part_transform(obj, body).translation


def known_length(obj, role):
    if 'measured_length' in obj:
        return float(obj['measured_length'])
    data = json.loads(obj.get('rv_part_parameters', '{}'))
    length = data.get('length')
    if length is not None and role.startswith(('spring', 'axle')):
        axis = 2 if role.startswith('spring') else 1
        baseline = obj.get('rv_import_scale', (1, 1, 1))
        if abs(obj.scale[axis]) > 1e-8:
            return length * baseline[axis] / obj.scale[axis]
    if length is not None and tuple(obj.scale) == tuple(obj.get('rv_import_scale', ())):
        return length
    return None


def collect_parts(scene):
    body = find_body()
    if body is None or body.type != 'MESH':
        raise ValueError('A car body mesh is required. Use an imported body or name it body.')
    bodies = [o for o in scene.objects if inferred_role(o) == 'body']
    if len(bodies) > 1:
        raise ValueError('Export Car requires one car per scene; multiple bodies were found.')
    parts = {'body': body}
    for role in ROLES[1:]:
        obj = find_part(role, body) or find_part(role)
        if obj is not None:
            if obj.parent not in (None, body):
                raise ValueError(f'{obj.name} must be parented to the car body or unparented.')
            parts[role] = obj
    for role in ROLES:
        tagged = [o for o in scene.objects if o.get('rv_car_role') == role]
        if len(tagged) > 1:
            raise ValueError(f'Multiple objects have car role {role}: ' + ', '.join(o.name for o in tagged))
    return body, parts


def mesh_bytes(obj, role, scene, destination):
    # Work on evaluated copies: no moving, unparenting, selecting, or modifying
    # materials on the user's car. PRM vertices are relative to the part origin.
    if '|q' in obj.data.name:
        prefix = obj.data.name.split('|q')[0] + '|q'
        lods = sorted((me for me in bpy.data.meshes if me.name.startswith(prefix)), key=lambda me: me.name)
    else:
        lods = [obj.data]
    return b''.join(mesh_lod_bytes(obj, role, scene, destination, lod) for lod in lods)


def mesh_lod_bytes(obj, role, scene, destination, lod):
    mesh = (bpy.data.meshes.new_from_object(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()))
            if lod == obj.data else lod.copy())
    clone = bpy.data.objects.new('__car_export__', mesh)
    materials = []
    try:
        # The legacy PRM material resolver can rename material datablocks.
        for index, material in enumerate(mesh.materials):
            if material is not None:
                copy = material.copy()
                mesh.materials[index] = copy
                materials.append(copy)
        if role.startswith(('spring', 'axle', 'pin')):
            # These parts are oriented/scaled by parameters on import/in-game.
            # Keep their authored mesh; Length is handled in parameters.txt.
            transform = Matrix.Identity(4)
        elif role.startswith('wheel'):
            # Camber is written separately; retain any other authored rotation.
            basis = part_transform(obj, find_body())
            transform = Matrix.Rotation(-basis.to_euler().y, 4, 'Y') @ basis
            transform.translation = (0, 0, 0)
        else:
            transform = part_transform(obj, find_body())
            transform.translation = (0, 0, 0)
        mesh.transform(transform)
        settings = SimpleNamespace(apply_scale=False, apply_rotation=False,
                                   triangulate_ngons=scene.triangulate_ngons,
                                   use_tex_num=True, default_texture_name='car.bmp')
        prm = prm_out.export_mesh(mesh, clone, settings, str(destination))
        if prm is None:
            raise ValueError(f'{obj.name} has no exportable mesh.')
        stream = io.BytesIO()
        prm.write(stream)
        return stream.getvalue()
    finally:
        bpy.data.objects.remove(clone)
        bpy.data.meshes.remove(mesh)
        for material in materials:
            bpy.data.materials.remove(material)


def source_document(body):
    text = body.get('rv_parameters_text', '')
    source = Path(body.get('rv_parameters_source', ''))
    if text:
        return source, text
    # Older saved scenes predate source metadata. Recover only an unambiguous
    # neighbouring parameters.txt whose BODY model matches this imported body.
    candidates = set()
    for material in body.data.materials:
        if material and material.use_nodes:
            for node in material.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image and node.image.filepath:
                    path = Path(bpy.path.abspath(node.image.filepath)).parent / 'parameters.txt'
                    if path.is_file():
                        candidates.add(path)
    matches = []
    for path in candidates:
        raw = carinfo.read_parameter_text(path)
        root, blocks = read_document(raw)
        number = field_value(blocks.get('BODY', []), 'ModelNum')
        model = field_value(root, 'MODEL ' + (number or '-1'))
        if model and Path(model.strip('"').replace('\\', '/')).name.lower() == body.get('rv_source_filename', model_filename(body)).lower():
            matches.append((path, raw))
    return matches[0] if len(matches) == 1 else (source, '')


def build_parameters(body, parts, filenames, folder, car_name, assets, source_text='', generated_hull=False,
                     generated_shadow=False, shadow_table=''):
    root, blocks = read_document(source_text, preserve_layout=True)
    extra_models = []
    for line in root:
        match = re.match(r'^MODEL\s+(\d+)\s+"([^"]+)"', active_line(line), re.I)
        if match and int(match[1]) >= 20:
            path = match[2].replace('/', '\\')
            filename = path.rsplit('\\', 1)[-1]
            if filename in assets:
                path = f'cars\\{folder}\\{filename}'
            extra_models.append(f'MODEL\t{match[1]}\t"{path}"')
    set_field(root, 'Name', json.dumps(car_name, ensure_ascii=False))
    model_position = next((i for i, line in enumerate(root)
                           if re.match(r'^(?:MODEL|TPAGE)\s', active_line(line), re.I)), root_field_end(root))
    root[:] = [line for line in root if not re.match(r'^MODEL\s', active_line(line), re.I)]
    models = []
    for role in (*MODEL_ROLES, 'spinner'):
        filename = filenames.get(role)
        path = f'cars\\{folder}\\{filename}' if filename else 'NONE'
        models.append(f'MODEL\t{model_slot(role)}\t"{path}"')
    models.extend(['MODEL\t17\t"cars\\misc\\Aerial.m"', 'MODEL\t18\t"cars\\misc\\AerialT.m"'])
    models.extend(extra_models)
    models.sort(key=lambda line: int(line.split()[1]))
    root[model_position:model_position] = models
    skin = get_scene_value(bpy.context.scene, 'selected_car_texture', 'car.bmp')
    for key, default in (('TPAGE', skin), ('COLL', 'hull.hul'), ('TSHADOW', 'shadow.bmp'), ('TCARBOX', 'carbox.bmp')):
        old = field_value(root, key)
        filename = Path(old.strip('"').replace('\\', '/')).name if old else default
        if key == 'TPAGE':
            filename = safe_name(skin)
        elif key == 'COLL' and generated_hull:
            filename = 'hull.hul'
        elif key == 'TSHADOW' and generated_shadow:
            filename = 'shadow.bmp'
        if filename in assets:
            set_field(root, key, f'"cars\\{folder}\\{filename}"')
        else:
            set_field(root, key, None)
    if generated_shadow and shadow_table:
        value = field_value([shadow_table], 'SHADOWTABLE') or shadow_table.strip()
        values = value.split()
        if len(values) != 5:
            raise ValueError('The baked shadow table must contain five numbers.')
        for number in values:
            float(number)
        set_field(root, 'SHADOWTABLE', ' '.join(values))
    for role in ROLES:
        label = block_name(role)
        lines = blocks.setdefault(label, [])
        obj = parts.get(role)
        if role != 'aerial':
            set_field(lines, 'ModelNum', str(model_slot(role)) if role in filenames else '-1')
        if obj is not None:
            set_field(lines, 'Offset1' if role.startswith('wheel') else 'Offset', vector(part_position(obj, body)))
            if role.startswith('pin') and tuple(obj.location) == tuple(obj.get('rv_import_location', ())):
                # Import positions a pin at its wheel for preview. That is not
                # the original pin Offset, which must survive a round trip.
                original = json.loads(obj.get('rv_part_parameters', '{}')).get('offset')
                if original is not None:
                    set_field(lines, 'Offset', ' '.join(f'{n:.6f}' for n in original))
            if role.startswith('wheel'):
                index = MODEL_ROLES.index(role) - 1
                camber = to_revolt_camber(part_transform(obj, body).to_euler().y) * (-1 if index in (0, 2) else 1)
                set_field(lines, 'Camber', f'{camber:.6f}')
                if field_value(lines, 'Offset2') is None:
                    # This importer places the visible wheel at Offset1.
                    set_field(lines, 'Offset2', '0.000000 0.000000 0.000000')
            if role.startswith(('spring', 'axle', 'pin')):
                length = known_length(obj, role)
                original_length = field_value(lines, 'Length')
                set_field(lines, 'Length', f'{length:.6f}' if length is not None else original_length)
            if role == 'aerial':
                set_field(lines, 'SecModelNum', '17')
                set_field(lines, 'TopModelNum', '18')
    output, emitted = [], set()
    for line in root:
        if isinstance(line, BlockAnchor):
            output.extend([line.opening, *blocks[line.label], line.closing])
            emitted.add(line.label)
        else:
            output.append(line)
    text = '{\n\n' + '\n'.join(output).strip() + '\n\n'
    for label, lines in blocks.items():
        if label not in emitted:
            text += label + ' {\n' + '\n'.join(lines).strip() + '\n}\n\n'
    return text + '}\n'


def fingerprint(path):
    if not path.exists():
        return None
    if not path.is_file() or path.is_symlink():
        raise ValueError(f'Export destination is not a regular file: {path}')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def discard(plan):
    if not plan.get('preserve_stage'):
        shutil.rmtree(plan['stage'], ignore_errors=True)


def baked_shadow(body, scene):
    """Prefer the recorded bake; recover older extensionless bake images too."""
    for owner in (body, scene):
        image = owner.get('rv_shadow_image')
        if isinstance(image, bpy.types.Image):
            return image, owner.get('rv_shadow_table', get_scene_value(scene, 'shadow_table', ''))
    legacy = [image for image in bpy.data.images
              if re.fullmatch(r'shadow(?:\.\d+)?', image.name, re.I)
              and (image.source == 'GENERATED' or image.packed_file)]
    if legacy:
        image = max(legacy, key=lambda image: int(image.name.rsplit('.', 1)[-1]) if '.' in image.name else 0)
        return image, get_scene_value(scene, 'shadow_table', '')
    return None, ''


def save_image_pixels(image, destination):
    """Save current pixels, including unsaved edits, without touching the source."""
    width, height = image.size
    if not width or not height:
        raise ValueError(f'Image {image.name} has no pixel data to export.')
    pixels = array('f', [0.0]) * (width * height * 4)
    image.pixels.foreach_get(pixels)
    copy = bpy.data.images.new('__car_export_image__', width=width, height=height,
                               alpha=True, float_buffer=image.is_float)
    try:
        copy.colorspace_settings.name = image.colorspace_settings.name
        copy.pixels.foreach_set(pixels)
        copy.update()
        copy.filepath_raw = str(destination)
        copy.file_format = 'BMP' if destination.suffix.lower() == '.bmp' else 'PNG'
        copy.save()
    finally:
        bpy.data.images.remove(copy)


def prepare(directory, car_name, scene):
    bpy.context.view_layer.update()
    destination = Path(bpy.path.abspath(directory)).resolve()
    if not directory or not car_name.strip() or any(c in car_name for c in '\r\n"'):
        raise ValueError('Choose a destination folder and a car name without quotes or line breaks.')
    folder = destination.name
    if safe_name(folder) != folder:
        raise ValueError('Destination folder name cannot be used in a Re-Volt car path.')
    body, parts = collect_parts(scene)
    local = Path(os.environ['USERPROFILE']) / 'CodexLocal' / 'blender-plugin' / 'car-export'
    local.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='car-', dir=local))
    plan = {'stage': stage, 'destination': destination}
    try:
        filenames, payloads, canonical_names = {}, {}, {}
        meshes = [(role, obj) for role, obj in parts.items() if obj.type == 'MESH']
        known = {obj for _, obj in meshes}
        all_hulls = [obj for obj in scene.objects if getattr(obj, 'is_hull_convex', False) or getattr(obj, 'is_hull_sphere', False)]
        hulls = [obj for obj in all_hulls if not obj.get('rv_hull_superseded')]
        for obj in scene.objects:
            if obj.type == 'MESH' and obj not in known and obj not in all_hulls:
                meshes.append(('extra:' + obj.name, obj))
        for role, obj in meshes:
            name = safe_name(model_filename(obj))
            data = mesh_bytes(obj, role, scene, stage / name)
            base, extension = os.path.splitext(name)
            index = 1
            while name.lower() in payloads and payloads[name.lower()] != data:
                name = f'{base}-{index}{extension}'
                index += 1
            name = canonical_names.setdefault(name.lower(), name)
            payloads[name.lower()] = data
            (stage / name).write_bytes(data)
            filenames[role] = name
        source, source_text = source_document(body)
        if source.is_file():
            for asset in source.parent.iterdir():
                if asset.is_file() and asset.suffix.lower() in ('.bmp', '.png', '.hul', '.m', '.prm') and not (stage / asset.name).exists():
                    shutil.copy2(asset, stage / safe_name(asset.name))
        images = set()
        for _, obj in meshes:
            for material in obj.data.materials:
                if material and material.use_nodes:
                    images.update(n.image for n in material.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image)
        skin = bpy.data.images.get(get_scene_value(scene, 'selected_car_texture', 'car.bmp'))
        if skin is not None:
            images.add(skin)
        for image in images:
            filename = safe_name(image.name)
            if Path(filename).suffix.lower() not in ('.bmp', '.png'):
                continue
            path = Path(bpy.path.abspath(image.filepath)) if image.filepath else None
            if path and path.is_file() and not image.is_dirty and not image.packed_file:
                shutil.copy2(path, stage / filename)
            else:
                save_image_pixels(image, stage / filename)
        shadow, shadow_table = baked_shadow(body, scene)
        if shadow is not None:
            # Apply last, after copied assets and material images: the latest
            # bake must win even when the source car already has shadow.bmp.
            save_image_pixels(shadow, stage / 'shadow.bmp')
        if hulls:
            copies = []
            try:
                for obj in hulls:
                    copy = obj.copy()
                    copy.parent = None
                    copy.matrix_world = Matrix.Translation(-body.matrix_world.translation) @ obj.matrix_world
                    copies.append(copy)
                hul_out.export_file(str(stage / 'hull.hul'), SimpleNamespace(objects=copies))
            finally:
                for copy in copies:
                    bpy.data.objects.remove(copy)
        assets = {p.name for p in stage.iterdir()}
        parameters = build_parameters(body, parts, filenames, folder, car_name.strip(), assets, source_text,
                                      generated_hull=bool(hulls), generated_shadow=shadow is not None,
                                      shadow_table=shadow_table)
        (stage / 'parameters.txt').write_text(parameters, encoding='utf-8')
        plan['files'] = sorted(p.name for p in stage.iterdir())
        plan['before'] = {name: fingerprint(destination / name) for name in plan['files']}
        plan['conflicts'] = [name for name, value in plan['before'].items() if value is not None]
        return plan
    except Exception:
        discard(plan)
        raise


def commit(plan, overwrite=False):
    if plan['conflicts'] and not overwrite:
        raise FileExistsError('Overwrite confirmation required.')
    destination = plan['destination']
    for name, before in plan['before'].items():
        if fingerprint(destination / name) != before:
            raise FileExistsError(f'{name} changed while export was pending. Start Export Car again.')
    destination.mkdir(parents=True, exist_ok=True)
    backup = plan['stage'] / 'backup'
    backup.mkdir()
    written = []
    try:
        for name in plan['files']:
            target = destination / name
            if target.exists():
                shutil.copy2(target, backup / name)
            written.append(name)
            shutil.copy2(plan['stage'] / name, target)
    except Exception:
        try:
            for name in reversed(written):
                target = destination / name
                if (backup / name).exists():
                    shutil.copy2(backup / name, target)
                elif target.exists():
                    target.unlink()
        except Exception as restore_error:
            plan['preserve_stage'] = True
            raise RuntimeError(f'Export failed; recovery copies retained in {backup}: {restore_error}')
        raise
    discard(plan)


class ExportCar(bpy.types.Operator):
    bl_idname = 'export_scene.revolt_car'
    bl_label = 'Export Car'
    bl_description = 'Export scene car meshes, textures, parameters'
    directory: bpy.props.StringProperty(subtype='DIR_PATH')
    car_name: bpy.props.StringProperty(name='Car Name', default='My Car')
    shadow_mode: bpy.props.EnumProperty(name='Shadow', items=SHADOW_ITEMS, default='CURRENT', options={'SKIP_SAVE'})
    hull_mode: bpy.props.EnumProperty(name='Hull', items=HULL_ITEMS, default='CURRENT', options={'SKIP_SAVE'})
    filter_folder: bpy.props.BoolProperty(default=True, options={'HIDDEN'})
    alignment_confirmed: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        self.alignment_confirmed = False
        body = find_body()
        if body:
            root, _ = read_document(body.get('rv_parameters_text', ''))
            self.car_name = (field_value(root, 'Name') or 'My Car').strip('"')
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        self.layout.prop(self, 'car_name')
        self.layout.label(text='Known positions are written to parameters.txt.')

    def execute(self, context):
        from .car_roles import needs_mapping
        if needs_mapping(context, whole_car=True):
            return bpy.ops.export_scene.revolt_car_roles(
                'INVOKE_DEFAULT', whole_car=True, directory=self.directory, car_name=self.car_name, shadow_mode=self.shadow_mode, hull_mode=self.hull_mode)
        if not self.alignment_confirmed:
            return bpy.ops.export_scene.revolt_car_alignment(
                'INVOKE_DEFAULT', directory=self.directory, car_name=self.car_name, shadow_mode=self.shadow_mode, hull_mode=self.hull_mode)
        plan = None
        original_mode = context.object.mode if context.object else 'OBJECT'
        try:
            if original_mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
            from .car_assets import create_shadow, create_hull
            body, _ = collect_parts(context.scene)
            if self.shadow_mode == 'CREATE':
                create_shadow(context, body)
            if self.hull_mode == 'CREATE':
                create_hull(context, body)
            plan = prepare(self.directory, self.car_name, context.scene)
            if plan['conflicts']:
                token = uuid.uuid4().hex
                PENDING[token] = plan
                bpy.ops.export_scene.revolt_car_overwrite('INVOKE_DEFAULT', token=token)
            else:
                commit(plan)
                self.report({'INFO'}, 'Car exported with parameters.txt')
            return {'FINISHED'}
        except Exception as exc:
            if plan:
                for token in [key for key, value in PENDING.items() if value is plan]:
                    PENDING.pop(token, None)
                discard(plan)
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        finally:
            if original_mode != 'OBJECT':
                bpy.ops.object.mode_set(mode=original_mode)


class ExportCarOverwrite(bpy.types.Operator):
    bl_idname = 'export_scene.revolt_car_overwrite'
    bl_label = 'Overwrite existing car files?'
    token: bpy.props.StringProperty(options={'HIDDEN'})
    answer: bpy.props.EnumProperty(name='Overwrite?', items=[('NO', 'No', 'Leave existing files untouched'), ('YES', 'Yes', 'Replace the listed files')], default='NO')

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=520)

    def draw(self, context):
        plan = PENDING.get(self.token)
        if plan:
            self.layout.label(text=str(plan['destination']))
            for name in plan['conflicts'][:20]:
                self.layout.label(text=name, icon='FILE')
            if len(plan['conflicts']) > 20:
                self.layout.label(text=f"... and {len(plan['conflicts']) - 20} more files")
        self.layout.prop(self, 'answer', expand=True)

    def execute(self, context):
        plan = PENDING.pop(self.token, None)
        if plan is None:
            self.report({'ERROR'}, 'Export expired; start Export Car again.')
            return {'CANCELLED'}
        try:
            if self.answer != 'YES':
                return {'CANCELLED'}
            commit(plan, overwrite=True)
            self.report({'INFO'}, 'Car exported with parameters.txt')
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        finally:
            discard(plan)

    def cancel(self, context):
        plan = PENDING.pop(self.token, None)
        if plan:
            discard(plan)
