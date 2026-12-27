"""Persistent car roles and an export-time mapping dialog; names stay editable."""
import bpy
from .car_assets import SHADOW_ITEMS, HULL_ITEMS
from .car_parts import MODEL_ROLES, inferred_role, is_collision_part
from .common import clean_model_base_name


POSITIONS = ('Front left', 'Front right', 'Rear left', 'Rear right')
ROLE_ITEMS = [('UNKNOWN', 'Choose car part…', 'Choose the function of this mesh'),
              ('body', 'Body', 'Main car body')]
ROLE_ITEMS += [(role, 'Wheel — ' + POSITIONS[i], '')
               for i, role in enumerate(MODEL_ROLES[1:5])]
ROLE_ITEMS += [(f'{kind}{i}', f'{kind.title()} — {position}', '')
               for kind in ('spring', 'axle', 'pin') for i, position in enumerate(POSITIONS)]
ROLE_ITEMS += [('spinner', 'Spinner', ''), ('aerial', 'Aerial', ''),
               ('extra', 'Additional mesh', 'Export the mesh without assigning a standard car slot')]


def get_role(obj):
    role = inferred_role(obj) or 'UNKNOWN'
    return next(i for i, item in enumerate(ROLE_ITEMS) if item[0] == role)


def set_role(obj, index):
    role = ROLE_ITEMS[index][0]
    if role == 'UNKNOWN':
        obj.pop('rv_car_role', None)
    else:
        obj['rv_car_role'] = role
        obj.is_car_part = True
        obj['rv_material_target'] = 'CAR'
        bpy.context.scene.rv_car_project = True


def candidates(context, whole_car):
    objects = context.scene.objects if whole_car else [context.view_layer.objects.active]
    return [obj for obj in objects if obj is not None and obj.type == 'MESH'
            and not is_collision_part(obj)]


def validate_roles(pairs, whole_car):
    if any(not role or role == 'UNKNOWN' for obj, role in pairs):
        raise ValueError('Choose a car part for every mesh listed.')
    if whole_car:
        roles = [role for obj, role in pairs if role != 'extra']
        if roles.count('body') != 1:
            raise ValueError('Choose exactly one Body for Export Car.')
        if len(roles) != len(set(roles)):
            raise ValueError('Each car slot can have only one mesh. Choose distinct wheel/suspension positions.')


def remember_roles(pairs, scene):
    from .operators import ensure_vertex_layer_material
    scene.rv_car_project = True
    for obj, role in pairs:
        obj['rv_car_role'] = role
        obj.is_car_part = True
        obj['rv_material_target'] = 'CAR'
        base = clean_model_base_name(obj.name, truncate=False)
        for suffix, kind in (('_Col', 'COL'), ('_Alpha', 'ALPHA')):
            material = bpy.data.materials.get(base + suffix)
            if material is None:
                material = ensure_vertex_layer_material(base + suffix, kind)
            if material.name not in obj.data.materials:
                obj.data.materials.append(material)


def needs_mapping(context, whole_car):
    pairs = [(obj, inferred_role(obj)) for obj in candidates(context, whole_car)]
    try:
        validate_roles(pairs, whole_car)
    except ValueError:
        return True
    remember_roles(pairs, context.scene)
    return False


class CarRoleEntry(bpy.types.PropertyGroup):
    object_name: bpy.props.StringProperty()
    role: bpy.props.EnumProperty(name='Car part', items=ROLE_ITEMS)


class ResolveCarRoles(bpy.types.Operator):
    bl_idname = 'export_scene.revolt_car_roles'
    bl_label = 'Identify car parts'
    bl_description = 'Remember each mesh’s car role without renaming it'
    entries: bpy.props.CollectionProperty(type=CarRoleEntry)
    whole_car: bpy.props.BoolProperty(default=True)
    directory: bpy.props.StringProperty(subtype='DIR_PATH')
    car_name: bpy.props.StringProperty()
    shadow_mode: bpy.props.EnumProperty(name='Shadow', items=SHADOW_ITEMS, default='CURRENT', options={'SKIP_SAVE'})
    hull_mode: bpy.props.EnumProperty(name='Hull', items=HULL_ITEMS, default='CURRENT', options={'SKIP_SAVE'})
    filepath: bpy.props.StringProperty(subtype='FILE_PATH')

    def invoke(self, context, event):
        self.entries.clear()
        for obj in candidates(context, self.whole_car):
            entry = self.entries.add()
            entry.object_name = obj.name
            entry.role = inferred_role(obj) or 'UNKNOWN'
        return context.window_manager.invoke_props_dialog(self, width=650)

    def draw(self, context):
        self.layout.label(text='Keep your mesh names; choose what each part does.')
        for entry in self.entries:
            row = self.layout.row()
            row.label(text=entry.object_name)
            row.prop(entry, 'role', text='')

    def execute(self, context):
        pairs = [(context.scene.objects.get(entry.object_name), entry.role) for entry in self.entries]
        try:
            if not pairs or any(obj is None or obj.name not in context.scene.objects for obj, role in pairs):
                raise ValueError('The car meshes changed. Start export again.')
            validate_roles(pairs, self.whole_car)
            remember_roles(pairs, context.scene)
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        if self.whole_car:
            return bpy.ops.export_scene.revolt_car('EXEC_DEFAULT', directory=self.directory, car_name=self.car_name, shadow_mode=self.shadow_mode, hull_mode=self.hull_mode)
        context.view_layer.objects.active = pairs[0][0]
        from .operators import exec_export
        return exec_export(self.filepath, 'PRM', context)


def register():
    bpy.utils.register_class(CarRoleEntry)
    bpy.utils.register_class(ResolveCarRoles)
    bpy.types.Scene.rv_car_project = bpy.props.BoolProperty(
        name='Car project', description='Treat unclassified meshes as car parts for materials and PRM export')
    bpy.types.Object.rv_car_part_role = bpy.props.EnumProperty(
        name='Car part role', items=ROLE_ITEMS, get=get_role, set=set_role)


def unregister():
    del bpy.types.Object.rv_car_part_role
    del bpy.types.Scene.rv_car_project
    bpy.utils.unregister_class(ResolveCarRoles)
    bpy.utils.unregister_class(CarRoleEntry)
