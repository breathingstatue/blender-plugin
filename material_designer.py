"""Create export-compatible materials and their Re-Volt data layers together."""
import ast
import os
import re
from pathlib import Path
import tempfile

import bpy
import bmesh
from .common import (FACE_TRANSLUCENT, FACE_TEXANIM, FACE_NOENV, FACE_ENV,
                     TEX_ANIM_MAX,
                     int_to_texture, texture_to_int, clean_model_base_name, get_scene_value, set_scene_value)
from .rvstruct import Frame
from .car_parts import inferred_role


TEXTURED = {'UV_TEX', 'TEX_VC', 'ANIM'}


def pack_bmp(image, filename):
    # Generated images become packable file images after saving. Keep that
    # temporary file outside OneDrive; the resulting .blend owns the pixels.
    local = Path(os.environ['USERPROFILE']) / 'CodexLocal' / 'blender-plugin' / 'material-images'
    local.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=local) as folder:
        # Materialise generated/copied pixels before changing the file format;
        # Blender otherwise keeps its default PNG format for an unloaded buffer.
        if not image.pixels:
            raise ValueError('The selected image has no pixel data.')
        image.pixels[0]
        image.filepath_raw = str(Path(folder) / filename)
        image.file_format = 'BMP'
        image.save()
        payload = Path(image.filepath_raw).read_bytes()
        image.pack(data=payload, data_len=len(payload))
    image.filepath_raw = '//' + filename


def texture_base_for(settings, scene=None):
    base = settings.texture_base.strip()
    if not base and scene is not None:
        base = get_scene_value(scene, 'level_texture_base', '')
    return base.strip().lower()


def export_image_name(settings, scene=None):
    if settings.target == 'CAR':
        base = os.path.splitext(settings.image_name.strip())[0]
        return base + '.bmp'
    return int_to_texture(settings.texture_page, name=texture_base_for(settings, scene))


def validate_filename(name):
    if not name or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith((' ', '.')):
        raise ValueError('Use a plain image name or texture base without path characters.')
    if name.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}:
        raise ValueError('This image name is reserved by Windows.')


def ensure_colour(bm, name, default):
    layer = bm.loops.layers.color.get(name)
    if layer is None:
        layer = bm.loops.layers.color.new(name)
        for face in bm.faces:
            for loop in face.loops:
                loop[layer] = default
    return layer


def ensure_face_int(bm, name, default=0):
    layer = bm.faces.layers.int.get(name)
    if layer is None:
        layer = bm.faces.layers.int.new(name)
        for face in bm.faces:
            face[layer] = default
    return layer


def material_base(settings):
    if settings.target == 'CAR':
        return os.path.splitext(settings.image_name.strip())[0]
    return settings.texture_base.strip().lower()


def material_name(settings, image):
    if image:
        return os.path.splitext(image.name)[0] + '_TexVC' if settings.layer == 'TEX_VC' else image.name
    return material_base(settings) + {'COL': '_Col', 'ENV': '_Env', 'RGB': '_RGBModelColor'}[settings.layer]


def create_material(settings, image, name=None):
    """Preview nodes use the same named attributes that the writers consume."""
    name = name or material_name(settings, image)
    existing = bpy.data.materials.get(name)
    if existing:
        if image:
            images = [n.image for n in existing.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image] if existing.use_nodes else []
            if not images or images[0] != image:
                raise ValueError(f'Material {name} already uses another source. Choose another track name/page.')
        return existing
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()
    output = nodes.new('ShaderNodeOutputMaterial')
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])

    def attribute(name):
        node = nodes.new('ShaderNodeAttribute')
        node.attribute_name = name
        return node.outputs['Color']

    tex = None
    if image:
        tex = nodes.new('ShaderNodeTexImage')
        tex.image = image
        tex.interpolation = 'Closest'
        nodes.active = tex
    if settings.layer == 'TEX_VC':
        # Match the add-on's existing texture/VC overlay preview.
        col = attribute('Col')
        alpha = nodes.new('ShaderNodeRGBToBW')
        links.new(attribute('Alpha'), alpha.inputs['Color'])
        multiply = nodes.new('ShaderNodeMath'); multiply.operation = 'MULTIPLY'
        multiply.inputs[1].default_value = 0.5
        links.new(alpha.outputs[0], multiply.inputs[0])
        add = nodes.new('ShaderNodeMath'); add.operation = 'ADD'
        add.inputs[1].default_value = 0.5
        links.new(multiply.outputs[0], add.inputs[0])
        strength = nodes.new('ShaderNodeMath'); strength.operation = 'MULTIPLY'
        strength.inputs[1].default_value = 1.5; strength.use_clamp = True
        links.new(add.outputs[0], strength.inputs[0])
        mix = nodes.new('ShaderNodeMixRGB'); mix.blend_type = 'OVERLAY'
        links.new(strength.outputs[0], mix.inputs[0])
        links.new(tex.outputs['Color'], mix.inputs[1])
        links.new(col, mix.inputs[2])
        colour = mix.outputs[0]
    elif image:
        colour = tex.outputs['Color']
    else:
        colour = attribute({'COL': 'Col', 'ENV': 'Env', 'RGB': 'RGBModelColor'}[settings.layer])
    links.new(colour, bsdf.inputs['Base Color'])
    return material


def configure_mesh(mesh, settings, material, selected_only, animation_slot):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        faces = [face for face in bm.faces if face.select or not selected_only]
        if not faces:
            return 0
        col = ensure_colour(bm, 'Col', (1, 1, 1, 1))
        alpha = ensure_colour(bm, 'Alpha', (0, 0, 0, 1))
        flags = ensure_face_int(bm, 'Type')
        new_pages = bm.faces.layers.int.get('Texture Number') is None
        pages = ensure_face_int(bm, 'Texture Number', -1)
        if new_pages:
            # Preserve the material-based export page on untouched faces of a
            # mesh that has not previously had Re-Volt attributes.
            for face in bm.faces:
                if face.material_index < len(mesh.materials):
                    original = mesh.materials[face.material_index]
                    if original and original.use_nodes:
                        image = next((node.image for node in original.node_tree.nodes if node.type == 'TEX_IMAGE' and node.image), None)
                        if image:
                            face[pages] = 0 if settings.target == 'CAR' else texture_to_int(image.name)
        env = ensure_colour(bm, 'Env', (1, 1, 1, 1)) if settings.layer == 'ENV' else None
        env_alpha = (bm.faces.layers.float.get('EnvAlpha') or bm.faces.layers.float.new('EnvAlpha')) if env else None
        rgb = ensure_colour(bm, 'RGBModelColor', (0.5, 0.5, 0.5, 1)) if settings.layer == 'RGB' else None
        slots = ensure_face_int(bm, 'Anim Slot', -1) if settings.layer == 'ANIM' else None
        uv = bm.loops.layers.uv.get('UVMap')
        uv_created = False
        if settings.layer in TEXTURED and uv is None:
            # Preserve an existing UV map under the exporter's expected name.
            previous = bm.loops.layers.uv.active
            uv = bm.loops.layers.uv.new('UVMap')
            uv_created = previous is None
            if previous is not None:
                for face in bm.faces:
                    for loop in face.loops:
                        loop[uv].uv = loop[previous].uv
        if material.name not in mesh.materials:
            mesh.materials.append(material)
        index = mesh.materials.find(material.name)
        # Adding custom-data layers can invalidate cached BMesh element wrappers.
        faces = [face for face in bm.faces if face.select or not selected_only]
        legacy_flags = [(bm.faces.layers.int.get(name), bit) for name, bit in (
            ('FACE_TRANSLUCENT', FACE_TRANSLUCENT), ('FACE_TEXANIM', FACE_TEXANIM),
            ('FACE_ENV', FACE_ENV), ('FACE_NOENV', FACE_NOENV))]
        for face in faces:
            for legacy, bit in legacy_flags:
                if legacy and face[legacy]:
                    face[flags] |= bit
            face.material_index = index
            if settings.target not in {'W', 'M'}:
                face[flags] &= ~FACE_TEXANIM
            if settings.layer in TEXTURED:
                face[pages] = 0 if settings.target == 'CAR' else settings.texture_page
                if settings.layer == 'ANIM':
                    face[flags] |= FACE_TEXANIM
                    face[slots] = animation_slot
                else:
                    face[flags] &= ~FACE_TEXANIM
            elif settings.layer == 'COL':
                face[pages] = -1
                face[flags] &= ~FACE_TEXANIM
            if settings.layer == 'ENV':
                if settings.target in {'W', 'M'}:
                    face[flags] |= FACE_ENV
                else:
                    face[flags] &= ~FACE_NOENV
                face[env_alpha] = settings.env_strength
            for legacy, bit in legacy_flags:
                if legacy:
                    face[legacy] = int(bool(face[flags] & bit))
            for loop in face.loops:
                if settings.layer in {'COL', 'TEX_VC'}:
                    loop[col] = (*settings.colour, 1)
                if settings.layer in {'COL', 'TEX_VC'}:
                    value = 1.0 - settings.opacity
                    loop[alpha] = (value, value, value, settings.opacity)
                if env:
                    loop[env] = (*settings.colour, 1)
                if rgb:
                    loop[rgb] = (*settings.colour, 1)
                if uv_created:
                    # Non-destructive starting UVs; users can unwrap afterwards.
                    axis = max(range(3), key=lambda n: abs(face.normal[n]))
                    axes = [n for n in range(3) if n != axis]
                    loop[uv].uv = tuple(loop.vert.co[n] for n in axes)
        bm.to_mesh(mesh)
        mesh.update()
        return len(faces)
    finally:
        bm.free()


def run_designer(context, settings):
    objects = [obj for obj in (context.objects_in_mode if context.mode == 'EDIT_MESH' else context.selected_objects) if obj.type == 'MESH']
    if not objects:
        raise ValueError('Select at least one mesh object.')
    if settings.layer == 'RGB' and settings.target != 'FIN':
        raise ValueError('Instance RGB is available for FIN instances.')
    if settings.layer == 'ANIM' and settings.target not in {'W', 'M'}:
        raise ValueError('Texture animation tables are supported by W and M exports.')
    if settings.target != 'CAR':
        settings.texture_base = texture_base_for(settings, context.scene)
        if not settings.texture_base:
            raise ValueError('Enter a track name, for example nhood1.')
        validate_filename(settings.texture_base.strip())
    elif settings.layer in TEXTURED:
        validate_filename(material_base(settings))
    original_mode = context.object.mode if context.object else 'OBJECT'
    selected_only = original_mode == 'EDIT' and not (settings.target == 'FIN' and settings.layer in {'RGB', 'ENV'})
    if original_mode not in {'OBJECT', 'EDIT'}:
        raise ValueError('Use Object Mode or Edit Mode for Material Designer.')
    if selected_only:
        objects = [obj for obj in objects if any(face.select for face in bmesh.from_edit_mesh(obj.data).faces)]
    else:
        objects = [obj for obj in objects if len(obj.data.polygons)]
    if not objects:
        raise ValueError('Select at least one mesh face.')
    animations = ast.literal_eval(context.scene.texture_animations or '[]') if settings.layer == 'ANIM' else []
    animation_slot = -1
    if settings.layer == 'ANIM':
        if not isinstance(animations, list):
            raise ValueError('Invalid texture animation data.')
        if settings.new_animation:
            animation_slot = len(animations)
            if animation_slot >= TEX_ANIM_MAX:
                raise ValueError('No free texture animation slots.')
        else:
            animation_slot = settings.animation_slot
            if animation_slot >= len(animations) or not animations[animation_slot].get('frames'):
                raise ValueError('Choose an existing animation slot with frames, or create a starter slot.')
            page = animations[animation_slot]['frames'][0]['texture']
            if settings.texture_page != page:
                raise ValueError(f'The first animation frame uses texture page {page}; choose that page for this preview.')
    image = None
    created_image = None
    material = None
    created_materials = []
    copies = []
    applied = False
    try:
        if settings.layer in TEXTURED:
            expected = export_image_name(settings)
            validate_filename(expected)
            if settings.image_source == 'EXISTING':
                original = bpy.data.images.get(settings.existing_image)
                if original is None or original.source not in {'FILE', 'GENERATED'}:
                    raise ValueError('Choose an existing still image.')
                image = bpy.data.images.get(expected)
                if original.name == expected:
                    image = original
                elif image is not None:
                    raise ValueError(f'{expected} already exists. Select that image or choose another texture base/page.')
                else:
                    image = created_image = original.copy()
                    image.name = expected
                    pack_bmp(image, expected)
            else:
                if bpy.data.images.get(expected):
                    raise ValueError(f'{expected} already exists; choose Existing image or another name/page.')
                image = created_image = bpy.data.images.new(expected, width=settings.image_size, height=settings.image_size, alpha=True)
                image.generated_color = settings.image_colour
                pack_bmp(image, expected)
            for name in (expected, expected[:-4]):
                existing_material = bpy.data.materials.get(name)
                if existing_material:
                    images = [node.image for node in existing_material.node_tree.nodes
                              if node.type == 'TEX_IMAGE' and node.image] if existing_material.use_nodes else []
                    if not images or images[0] != image:
                        raise ValueError(f'Material {name} already uses another source. Rename it or choose another texture name/page.')
        if original_mode == 'EDIT':
            bpy.ops.object.mode_set(mode='OBJECT')
        if selected_only and not any(face.select for obj in objects for face in obj.data.polygons):
            raise ValueError('Select at least one face in Edit Mode.')
        count = 0
        for obj in objects:
            base = clean_model_base_name(obj.name, truncate=False) if settings.target in {'CAR', 'W', 'FIN'} else material_base(settings)
            name = base + '_Col' if settings.target in {'CAR', 'W', 'FIN'} and settings.layer == 'COL' else material_name(settings, image)
            existing = bpy.data.materials.get(name)
            material = create_material(settings, image, name)
            if existing is None:
                created_materials.append(material)
            mesh = obj.data.copy()
            copies.append((obj, mesh, material))
            count += configure_mesh(mesh, settings, material, selected_only, animation_slot)
            if settings.target in {'CAR', 'W', 'FIN'} or settings.layer in {'COL', 'TEX_VC'}:
                from .operators import ensure_vertex_layer_material
                for suffix, kind in (('_Col', 'COL'), ('_Alpha', 'ALPHA')):
                    layer_name = base + suffix
                    layer_material = bpy.data.materials.get(layer_name)
                    if layer_material is None:
                        layer_material = ensure_vertex_layer_material(layer_name, kind)
                        created_materials.append(layer_material)
                    if layer_material.name not in mesh.materials:
                        mesh.materials.append(layer_material)
        for obj, mesh, material in copies:
            obj.data = mesh
            obj.active_material_index = mesh.materials.find(material.name)
            obj['rv_material_target'] = settings.target
            obj['rv_material_base'] = material_base(settings)
            obj.is_car_part = settings.target == 'CAR'
            if settings.target == 'CAR' and inferred_role(obj):
                obj['rv_car_role'] = inferred_role(obj)
            obj.is_instance = settings.target == 'FIN'
            obj.is_model = settings.target == 'M'
            if settings.target == 'FIN':
                if settings.layer == 'RGB':
                    obj['fin_col'] = list(settings.colour)
                    with context.temp_override(object=obj, active_object=obj, selected_objects=[obj], selected_editable_objects=[obj]):
                        obj.fin_model_rgb = True
                elif settings.layer == 'ENV':
                    obj['fin_envcol'] = [*settings.colour, settings.env_strength]
                    with context.temp_override(object=obj, active_object=obj, selected_objects=[obj], selected_editable_objects=[obj]):
                        obj.fin_env = True
                obj['fin_texture_base'] = settings.texture_base.strip().lower()
            if settings.target in {'M', 'FIN'} and not obj.rv_model_filename:
                from . import model_settings
                obj.rv_model_filename = model_settings.filename(obj, '.m' if settings.target == 'M' else '.prm')
            if settings.target == 'M':
                from . import model_settings
                if settings.layer in TEXTURED | {'COL'} or obj.rv_texture_source == 'UNSET':
                    model_settings.store(obj, dict(
                        mode='LEVEL_TEXTURES' if settings.layer in TEXTURED else 'VERTEX_COLOR',
                        prefix='', folder=obj.rv_texture_folder, file=''))
        if settings.target != 'CAR':
            set_scene_value(context.scene, 'level_texture_base', settings.texture_base.strip().lower())
        else:
            context.scene.rv_car_project = True
        if image:
            if settings.target == 'CAR':
                set_scene_value(context.scene, 'selected_car_texture', image.name)
            else:
                set_scene_value(context.scene, 'level_texture_base', settings.texture_base.strip().lower())
            # The material assigners resolve textures by their export filename.
            from .operators import ensure_material_for_image
            ensure_material_for_image(image.name)
        if settings.layer == 'ANIM':
            if settings.new_animation:
                frame = Frame().as_dict()
                frame['texture'] = settings.texture_page
                frame['delay'] = 0.1
                animations.append({'frame_count': 2, 'frames': [frame, dict(frame)]})
                context.scene.texture_animations = str(animations)
                context.scene.ta_max_slots = len(animations)
            context.scene.ta_current_slot = animation_slot
        context.scene.use_tex_num = True
        context.scene.material_choice = 'UV_TEX' if settings.layer == 'ANIM' else settings.layer
        applied = True
        return count, image.name if image else None
    finally:
        if not applied:
            for obj, mesh, material in copies:
                if mesh.users == 0:
                    bpy.data.meshes.remove(mesh)
            for material in created_materials:
                if material.users == 0:
                    bpy.data.materials.remove(material)
            if created_image and created_image.users == 0:
                bpy.data.images.remove(created_image)
        if original_mode == 'EDIT' and context.mode != 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='EDIT')
