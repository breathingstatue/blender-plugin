"""Material Designer dialog, reference list and Material Properties panel."""
import bpy

from ..car_parts import is_car_part
from ..common import TEX_ANIM_MAX, TEX_PAGES_MAX, get_scene_value, int_to_texture, texture_page_from_name
from ..material_designer import TEXTURED, export_image_name, run_designer, texture_base_for


TARGETS = [
    ('CAR', 'Car part (.prm)', 'Car skin and car-part mesh'),
    ('W', 'World (.w)', 'Track geometry'),
    ('M', 'Model (.m)', 'Model mesh and model texture mapping'),
    ('FIN', 'Instances (.fin + .prm)', 'Instance placement and accompanying meshes'),
]
LAYERS = [
    ('UV_TEX', 'Texture', 'Image texture with an export texture page'),
    ('COL', 'Vertex colour', 'Untextured vertex colour'),
    ('TEX_VC', 'Texture + vertex colour', 'Image texture with Col and Alpha layers'),
    ('ENV', 'Environment', 'Environment colour/strength and reflection flags'),
    ('RGB', 'FIN instance RGB', 'Per-instance colour and its preview layer'),
    ('ANIM', 'Texture animation', 'Texture, animation slot and animated-face flag'),
]


def material_reference(context, settings):
    """Names are read from live datablocks, including setups made before the Designer."""
    prefix = texture_base_for(settings, context.scene)
    rows = []
    for image in bpy.data.images:
        if image.source not in {'FILE', 'GENERATED'} or image.type == 'RENDER_RESULT':
            continue
        page = texture_page_from_name(image.name, prefix) if settings.target != 'CAR' else -1
        label = f'{page}  ·  {image.name}' if page >= 0 else image.name
        rows.append((0 if page >= 0 else 1, page, label, 'IMAGE_DATA'))
    objects = context.objects_in_mode if context.mode == 'EDIT_MESH' else context.selected_objects
    names = {slot.material.name for obj in objects if obj.type == 'MESH'
             for slot in obj.material_slots if slot.material}
    rows.extend((2, 0, name, 'MATERIAL') for name in names)
    return sorted(rows, key=lambda row: (row[0], row[1], row[2].casefold()))


def reset_reference_page(settings, context):
    settings.reference_page = 1


def bound_reference_page(settings, context):
    query = settings.reference_filter.casefold()
    count = sum(query in row[2].casefold() for row in material_reference(context, settings))
    last = max(1, (count + 7) // 8)
    if settings.reference_page > last:
        settings.reference_page = last


class MaterialDesigner(bpy.types.Operator):
    bl_idname = 'object.revolt_material_designer'
    bl_label = 'Material Designer'
    bl_description = 'Create and assign Re-Volt materials, images, colour layers and export flags'
    bl_options = {'REGISTER', 'UNDO'}

    target: bpy.props.EnumProperty(name='Object / export type', items=TARGETS, default='CAR')
    layer: bpy.props.EnumProperty(name='Material setup', items=LAYERS, default='TEX_VC')
    image_source: bpy.props.EnumProperty(name='Image', items=[('EXISTING', 'Existing image', ''), ('NEW', 'New image', '')], default='NEW')
    existing_image: bpy.props.StringProperty(name='Existing image')
    show_reference: bpy.props.BoolProperty(name='Loaded images and selected mesh materials', options={'SKIP_SAVE'})
    reference_filter: bpy.props.StringProperty(name='Filter names', options={'SKIP_SAVE'}, update=reset_reference_page)
    reference_page: bpy.props.IntProperty(name='List page', default=1, min=1, options={'SKIP_SAVE'}, update=bound_reference_page)
    image_name: bpy.props.StringProperty(name='Car texture name', default='car.bmp')
    texture_base: bpy.props.StringProperty(name='Track name', description='Track folder/file prefix, e.g. nhood1. Saved for this scene; edit here to correct it for subsequent applications', default='')
    texture_page: bpy.props.IntProperty(name='Texture page', default=0, min=0, max=TEX_PAGES_MAX-1)
    image_size: bpy.props.IntProperty(name='Image size', default=256, min=16, max=4096)
    image_colour: bpy.props.FloatVectorProperty(name='Image fill', subtype='COLOR', size=4, min=0, max=1, default=(1, 1, 1, 1))
    colour: bpy.props.FloatVectorProperty(name='Colour', subtype='COLOR', size=3, min=0, max=1, default=(1, 1, 1))
    opacity: bpy.props.FloatProperty(name='Opacity (Vertex Alpha)', description='Writes the Alpha layer used by texture / vertex colour blending; matches the Vertex Alpha percentage control', subtype='FACTOR', min=0, max=1, default=1)
    env_strength: bpy.props.FloatProperty(name='Environment strength', subtype='FACTOR', min=0, max=1, default=1)
    new_animation: bpy.props.BoolProperty(name='Create starter animation slot', default=True)
    animation_slot: bpy.props.IntProperty(name='Animation slot', min=0, max=TEX_ANIM_MAX-1)

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.type == 'MESH'

    def invoke(self, context, event):
        obj = context.object
        target = obj.get('rv_material_target', 'FIN' if obj.is_instance else 'M' if obj.is_model else 'CAR' if is_car_part(obj) else 'W')
        self.target = target if target in {item[0] for item in TARGETS} else 'W'
        self.texture_base = get_scene_value(context.scene, 'level_texture_base', '')
        self.image_name = get_scene_value(context.scene, 'selected_car_texture', '') or 'car.bmp'
        if bpy.data.images.get(self.image_name):
            self.existing_image = self.image_name
            self.image_source = 'EXISTING'
        return context.window_manager.invoke_props_dialog(self, width=530)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, 'target')
        if self.target != 'CAR':
            layout.prop(self, 'texture_base')
            layout.label(text='Mesh names are independent of the track texture name.')
            if not self.texture_base.strip():
                layout.label(text='Enter track name, e.g. nhood1.')
        layout.prop(self, 'layer')
        layout.label(text='Applies to selected faces or meshes.')
        if self.target == 'FIN' and self.layer in {'RGB', 'ENV'}:
            layout.label(text='FIN colour settings apply to the whole instance.')
        if self.layer in TEXTURED:
            box = layout.box()
            box.prop(self, 'image_source', expand=True)
            if self.target == 'CAR':
                box.prop(self, 'image_name')
            else:
                row = box.row(align=True)
                row.prop(self, 'texture_page', text='Texture Number')
                suffix = int_to_texture(self.texture_page)[:-4]
                row.label(text=f'{suffix}  ·  {export_image_name(self, context.scene)}', icon='IMAGE_DATA')
            if self.target == 'CAR':
                box.label(text='Export image: ' + export_image_name(self))
            if self.image_source == 'EXISTING':
                box.prop_search(self, 'existing_image', bpy.data, 'images')
                box.label(text='A differently named image gets an export-named copy.')
            else:
                box.prop(self, 'image_size')
                box.prop(self, 'image_colour')
            box.label(text='New images are packed. Save textures before game use.')
            box.label(text='Existing UVs are preserved; unwrap new UVs as needed.')
        if self.layer in {'COL', 'TEX_VC', 'ENV', 'RGB'}:
            layout.prop(self, 'colour')
        if self.layer in {'COL', 'TEX_VC'}:
            layout.prop(self, 'opacity')
        if self.layer == 'ENV':
            layout.prop(self, 'env_strength')
            if self.target in {'CAR', 'M'}:
                layout.label(text='This format exports reflection flags; colour is a preview.')
                layout.label(text='Use car/instance settings for reflection colour in-game.')
        if self.layer == 'ANIM':
            layout.prop(self, 'new_animation')
            if not self.new_animation:
                layout.prop(self, 'animation_slot')
            layout.label(text='W / M only. Edit frames in Mesh Data > Texture Animation.')
        if self.layer == 'RGB' and self.target != 'FIN':
            layout.label(text='Choose FIN for instance RGB.', icon='ERROR')

        box = layout.box()
        box.prop(self, 'show_reference', emboss=False,
                 icon='TRIA_DOWN' if self.show_reference else 'TRIA_RIGHT')
        if self.show_reference:
            box.prop(self, 'reference_filter', icon='VIEWZOOM')
            query = self.reference_filter.casefold()
            rows = [row for row in material_reference(context, self) if query in row[2].casefold()]
            pages = max(1, (len(rows) + 7) // 8)
            page = min(self.reference_page, pages)
            for _, _, label, icon in rows[(page - 1) * 8:page * 8]:
                box.label(text=label, icon=icon)
            if not rows:
                box.label(text='No matching images or materials')
            if pages > 1:
                row = box.row()
                row.prop(self, 'reference_page')
                row.label(text=f'Showing {page} of {pages}')

    def execute(self, context):
        try:
            count, image = run_designer(context, self)
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        text = f'Material assigned to {count} faces'
        if image:
            text += f'; image: {image}'
        if self.layer == 'ANIM' and self.new_animation:
            text += '; configure starter frames in Texture Animation'
        self.report({'INFO'}, text)
        return {'FINISHED'}


class RVIO_PT_MaterialDesigner(bpy.types.Panel):
    bl_label = 'Re-Volt Material Designer'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'material'
    bl_options = {'HIDE_HEADER'}
    bl_order = -100

    def draw(self, context):
        self.layout.operator(MaterialDesigner.bl_idname, icon='MATERIAL')
