"""Operators, dialogs and Scene Properties for RVGL object animations."""
import hashlib
import json
import math
from pathlib import Path

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

from .. import animation_format as fmt, animation_preview as preview, model_settings
from ..object_animations import (attach, current_animation, export_file, import_file,
                                 motion_selection, refresh, show_preview, source_of)


class RVIO_OT_ImportObjectAnimations(bpy.types.Operator, ImportHelper):
    bl_idname = 'import_scene.rv_object_animations'
    bl_label = 'Import RVGL Object Animations'
    bl_options = {'UNDO'}
    filter_glob: StringProperty(default='*.txt', options={'HIDDEN'})

    def execute(self, context):
        try:
            warning = import_file(self.filepath, context.scene)
        except (OSError, ValueError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        if warning:
            self.report({'WARNING'}, warning)
        return {'FINISHED'}


class RVIO_OT_ExportObjectAnimations(bpy.types.Operator, ExportHelper):
    bl_idname = 'export_scene.rv_object_animations'
    bl_label = 'Export RVGL Object Animations'
    filename_ext = '.txt'
    filter_glob: StringProperty(default='*.txt', options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return context.scene.rv_animation_text is not None

    def invoke(self, context, event):
        self.filepath = context.scene.rv_animation_text.get('rv_animation_path', 'custom_animations.txt')
        return super().invoke(context, event)

    def execute(self, context):
        try:
            export_file(self.filepath, context.scene)
        except (OSError, ValueError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class RVIO_OT_NewObjectAnimation(bpy.types.Operator):
    bl_idname = 'scene.rv_new_object_animation'
    bl_label = 'New Object Animation'
    bl_description = 'Start a new file using the active mesh as model 0'
    bl_options = {'UNDO'}

    def execute(self, context):
        obj = context.active_object
        name = Path(model_settings.filename(obj)).stem if obj and obj.type == 'MESH' else ''
        if any(c in name for c in '"\r\n'):
            self.report({'ERROR'}, 'Choose a model filename without quotes or line breaks.')
            return {'CANCELLED'}
        model = f'  MODEL 0 "{name}"\n' if name else ''
        attach(context.scene, '{\n' + model + '  ANIMATION {\n    Slot 0\n    Name "New Animation"\n'
               '    BONE {\n      BoneID 0\n      ModelID ' + ('0' if name else '-1') + '\n    }\n'
               '    KEYFRAME {\n      FrameNr 0\n      Time 1\n    }\n  }\n}\n')
        return {'FINISHED'}


class RVIO_OT_PreviewObjectAnimation(bpy.types.Operator):
    bl_idname = 'scene.rv_preview_object_animation'
    bl_label = 'Refresh'
    bl_options = {'UNDO'}
    operation: EnumProperty(items=[('SHOW', 'Refresh from text', 'Rebuild the slot from the current animation text'), ('FIT', 'Fit timeline', ''),
                                   ('REMOVE', 'Remove preview', '')])

    def execute(self, context):
        scene = context.scene
        try:
            if self.operation == 'REMOVE':
                preview.remove_preview(scene)
            elif self.operation == 'FIT':
                current_animation(scene)
                length, mode, _, _ = preview.timeline(source_of(scene), scene.rv_animation_slot)
                frames = math.ceil(length * (2 if mode == 2 else 1) * scene.render.fps / scene.render.fps_base)
                scene.frame_end = scene.frame_start + frames
            else:
                missing = show_preview(scene)
                if missing:
                    self.report({'WARNING'}, 'Showing pivots for missing models: ' + ', '.join(missing))
        except (ValueError, OSError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


INTERPOLATION = [(str(i), name, '') for i, name in enumerate(
    ('Linear', 'Smooth start', 'Smooth end', 'Smooth start and end', 'Overshoot'))]


def changed_fields(values, original):
    changes = {}
    for key, value in values.items():
        if value == original[key]:
            continue
        if isinstance(value, list):
            value = ' '.join(format(v, '.9g') for v in value)
        elif isinstance(value, bool):
            value = str(value).lower()
        elif isinstance(value, float):
            value = format(value, '.9g')
        changes[key] = str(value)
    return changes


def save_edits(operator, scene, source, edits):
    if edits:
        scene.rv_animation_text.from_string(fmt.edited(source, edits))
        warning = refresh(scene)
        if warning:
            operator.report({'WARNING'}, warning)


class RVIO_OT_EditAnimationPart(bpy.types.Operator):
    bl_idname = 'scene.rv_edit_animation_part'
    bl_label = 'Edit Animation and Bone'
    bl_options = {'UNDO'}

    title: StringProperty(name='Animation name')
    mode: EnumProperty(name='Playback', items=[('0', 'Loop', ''), ('1', 'Once', ''), ('2', 'Back and forth', '')])
    needs_trigger: BoolProperty(name='Needs trigger')
    model: IntProperty(name='Model ID', min=-1, max=63)
    parent: IntProperty(name='Parent bone', min=0, max=15)
    offset: FloatVectorProperty(name='Offset (RVGL units)', size=3, precision=4)
    axis: FloatVectorProperty(name='Offset rotation axis (RVGL)', size=3, default=(0, -1, 0), precision=4)
    angle: FloatProperty(name='Offset rotation (degrees)', precision=3)
    original: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    revision: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def values(self):
        return dict(Name=f'"{self.title}"', Mode=int(self.mode), NeedsTrigger=self.needs_trigger,
                    ModelID=self.model, Parent=self.parent, OffsetTranslation=list(self.offset),
                    OffsetRotationAxis=list(self.axis), OffsetRotationAmount=self.angle)

    def invoke(self, context, event):
        scene = context.scene
        try:
            anim = current_animation(scene)
            bone = anim.indexed('bone', 'boneid')[scene.rv_animation_bone]
        except (ValueError, KeyError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.title = anim.fields.get('name', 'DEFAULT')
        self.mode = str(anim.fields.get('mode', 0))
        self.needs_trigger = anim.fields.get('needstrigger', False)
        self.model = bone.fields.get('modelid', -1)
        self.parent = bone.fields.get('parent', 0)
        self.offset = bone.fields.get('offsettranslation', (0, 0, 0))
        self.axis = bone.fields.get('offsetrotationaxis', (0, -1, 0))
        self.angle = bone.fields.get('offsetrotationamount', 0)
        self.original = json.dumps(self.values())
        self.revision = hashlib.sha256(source_of(scene).encode()).hexdigest()
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        for prop in ('title', 'mode', 'needs_trigger', 'model'):
            self.layout.prop(self, prop)
        if context.scene.rv_animation_bone:
            self.layout.prop(self, 'parent')
        for prop in ('offset', 'axis', 'angle'):
            self.layout.prop(self, prop)

    def execute(self, context):
        scene = context.scene
        try:
            source = source_of(scene)
            if self.revision != hashlib.sha256(source.encode()).hexdigest():
                raise ValueError('The animation changed. Reopen Edit Animation and Bone.')
            if any(c in self.title for c in '"\r\n'):
                raise ValueError('The animation name cannot contain quotes or line breaks.')
            anim = current_animation(scene)
            bone = anim.indexed('bone', 'boneid')[scene.rv_animation_bone]
            changes = changed_fields(self.values(), json.loads(self.original))
            settings = {key: changes.pop(key) for key in ('Name', 'Mode', 'NeedsTrigger') if key in changes}
            edits = fmt.field_edits(source, anim, settings) + fmt.field_edits(source, bone, changes)
            save_edits(self, scene, source, edits)
        except (ValueError, KeyError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class RVIO_OT_EditObjectMotion(bpy.types.Operator):
    bl_idname = 'scene.rv_edit_object_motion'
    bl_label = 'Edit Keyframe Motion'
    bl_options = {'UNDO'}

    duration: FloatProperty(name='Duration (seconds)', min=0, default=1, precision=4)
    kind: EnumProperty(name='Interpolation', items=INTERPOLATION)
    translation: FloatVectorProperty(name='Translation (RVGL units)', size=3, precision=4)
    axis: FloatVectorProperty(name='Rotation axis (RVGL)', size=3, default=(0, -1, 0), precision=4)
    angle: FloatProperty(name='Rotation (degrees)', precision=3)
    visible: EnumProperty(name='Visibility', items=[('inherit', 'Keep previous', ''),
                          ('true', 'Show', ''), ('false', 'Hide', '')])
    original: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    revision: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def values(self):
        return dict(Time=self.duration, Type=int(self.kind), Translation=list(self.translation),
                    RotationAxis=list(self.axis), RotationAmount=self.angle, Visible=self.visible)

    def invoke(self, context, event):
        scene = context.scene
        try:
            frame, bone = motion_selection(scene)
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        fields = bone.fields if bone else {}
        self.duration = frame.fields.get('time', 1)
        self.kind = str(frame.fields.get('type', 0))
        self.translation = fields.get('translation', (0, 0, 0))
        self.axis = fields.get('rotationaxis', (0, -1, 0))
        self.angle = fields.get('rotationamount', 0)
        self.visible = str(fields.get('visible', 'inherit')).lower()
        self.original = json.dumps(self.values())
        self.revision = hashlib.sha256(source_of(scene).encode()).hexdigest()
        return context.window_manager.invoke_props_dialog(self, width=420)

    def execute(self, context):
        scene = context.scene
        try:
            source = source_of(scene)
            if self.revision != hashlib.sha256(source.encode()).hexdigest():
                raise ValueError('The animation changed. Reopen Edit Keyframe Motion.')
            frame, bone = motion_selection(scene)
            old = json.loads(self.original)
            timing, motion, edits = {}, {}, []
            for key, value in changed_fields(self.values(), old).items():
                if key == 'Visible' and value == 'inherit':
                    # Delete just the directive and its value, keeping comments.
                    start, end = bone.spans['visible']
                    start = source.lower().rindex('visible', 0, start)
                    edits.append((start, end, ''))
                else:
                    target = timing if key in {'Time', 'Type'} else motion
                    target[key] = value
            if bone is None and motion:
                lines = ['BONE {', f'  BoneID {scene.rv_animation_bone}']
                lines.extend(f'  {key} {value}' for key, value in motion.items())
                lines.append('}')
                edits.append(fmt.insert_fields(source, frame, lines))
            elif motion:
                edits.extend(fmt.field_edits(source, bone, motion))
            edits.extend(fmt.field_edits(source, frame, timing))
            save_edits(self, scene, source, edits)
        except (ValueError, KeyError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class RVIO_OT_AddMotionFrame(bpy.types.Operator):
    bl_idname = 'scene.rv_add_motion_frame'
    bl_label = 'Append Keyframe'
    bl_options = {'UNDO'}

    def execute(self, context):
        scene = context.scene
        try:
            source = source_of(scene)
            anim = current_animation(scene)
            number = max(anim.indexed('keyframe', 'framenr')) + 1
            if number > 255:
                raise ValueError('The last keyframe already has number 255.')
            change = fmt.insert_fields(source, anim, ['KEYFRAME {', f'  FrameNr {number}', '  Time 1', '}'])
            scene.rv_animation_text.from_string(fmt.edited(source, [change]))
            scene.rv_animation_frame = number
            warning = refresh(scene)
            if warning:
                self.report({'WARNING'}, warning)
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class RVIO_OT_SelectAnimationSlot(bpy.types.Operator):
    bl_idname = 'scene.rv_select_animation_slot'
    bl_label = 'Select Animation Slot'
    bl_options = {'UNDO'}
    slot: IntProperty(min=0, max=255)

    def execute(self, context):
        scene = context.scene
        try:
            anim = fmt.parse(source_of(scene))[1][self.slot]
        except (ValueError, KeyError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        scene.rv_animation_slot = self.slot
        scene.rv_animation_bone = 0
        scene.rv_animation_frame = next(iter(anim.indexed('keyframe', 'framenr')))
        warning = refresh(scene)
        if warning:
            self.report({'WARNING'}, warning)
        return {'FINISHED'}


class RVIO_MT_AnimationSlots(bpy.types.Menu):
    bl_label = 'Animation Slots'

    def draw(self, context):
        try:
            animations = fmt.parse(source_of(context.scene))[1]
        except ValueError as exc:
            self.layout.label(text=str(exc), icon='ERROR')
            return
        for slot, anim in animations.items():
            label = f'{slot}  ·  {anim.fields.get("name", "DEFAULT")}'
            self.layout.operator(RVIO_OT_SelectAnimationSlot.bl_idname, text=label).slot = slot


class RVIO_PT_ObjectAnimations(bpy.types.Panel):
    bl_label = 'RVGL Object Animations'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'scene'
    bl_options = {'HIDE_HEADER'}
    bl_order = -100

    def draw(self, context):
        layout = self.layout.box()
        layout.label(text='Object Animations')
        scene = context.scene
        row = layout.row(align=True)
        row.operator(RVIO_OT_ImportObjectAnimations.bl_idname, text='Import', icon='IMPORT')
        row.operator(RVIO_OT_NewObjectAnimation.bl_idname, text='New', icon='ADD')
        row.operator(RVIO_OT_ExportObjectAnimations.bl_idname, text='Export', icon='EXPORT')
        layout.prop(scene, 'rv_animation_text', text='')
        if scene.rv_animation_text is None:
            return
        layout.menu(RVIO_MT_AnimationSlots.__name__, text=f'Animation slot {scene.rv_animation_slot}')
        try:
            anim = current_animation(scene)
            source = source_of(scene)
            models = fmt.parse(source)[0]
        except ValueError as exc:
            layout.label(text=str(exc), icon='ERROR')
            return
        mode = ('Loop', 'Once', 'Back and forth')[anim.fields.get('mode', 0)]
        layout.label(text=f'{anim.fields.get("name", "DEFAULT")}  ·  {mode}')
        row = layout.row(align=True)
        instance = scene.rv_animation_preview
        collection = instance.instance_collection if instance else None
        if (not collection or collection.get('rv_animation_slot') != scene.rv_animation_slot
                or collection.get('rv_animation_source') != source):
            row.operator(RVIO_OT_PreviewObjectAnimation.bl_idname, icon='FILE_REFRESH').operation = 'SHOW'
        row.operator(RVIO_OT_PreviewObjectAnimation.bl_idname, text='Fit Timeline').operation = 'FIT'
        if collection:
            row.operator(RVIO_OT_PreviewObjectAnimation.bl_idname, text='Remove Preview', icon='X').operation = 'REMOVE'
        bones, frames = anim.indexed('bone', 'boneid'), anim.indexed('keyframe', 'framenr')
        layout.prop(scene, 'rv_animation_bone')
        bone = bones.get(scene.rv_animation_bone)
        if bone:
            layout.label(text=models.get(bone.fields.get('modelid', -1), 'Pivot (no model)'))
            layout.operator(RVIO_OT_EditAnimationPart.bl_idname)
        else:
            layout.label(text='Bones: ' + ', '.join(map(str, bones)))
        layout.separator()
        row = layout.row(align=True)
        row.prop(scene, 'rv_animation_frame')
        row.operator(RVIO_OT_AddMotionFrame.bl_idname, text='', icon='ADD')
        frame = frames.get(scene.rv_animation_frame)
        if frame:
            layout.label(text=f'{frame.fields.get("time", 1):g} s  ·  {INTERPOLATION[frame.fields.get("type", 0)][1]}')
        else:
            layout.label(text='Keyframes: ' + ', '.join(map(str, frames)))
        row = layout.row()
        row.enabled = bone is not None and frame is not None
        row.operator(RVIO_OT_EditObjectMotion.bl_idname)


CLASSES = (RVIO_OT_ImportObjectAnimations, RVIO_OT_ExportObjectAnimations, RVIO_OT_NewObjectAnimation, RVIO_OT_PreviewObjectAnimation,
           RVIO_OT_EditAnimationPart, RVIO_OT_EditObjectMotion, RVIO_OT_AddMotionFrame, RVIO_OT_SelectAnimationSlot,
           RVIO_MT_AnimationSlots, RVIO_PT_ObjectAnimations)


def menu_import(self, context):
    self.layout.operator(RVIO_OT_ImportObjectAnimations.bl_idname, text="RVGL Object Animations")


def menu_export(self, context):
    self.layout.operator(RVIO_OT_ExportObjectAnimations.bl_idname, text="RVGL Object Animations")


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(menu_import)
    bpy.types.TOPBAR_MT_file_export.append(menu_export)


def unregister():
    bpy.types.TOPBAR_MT_file_export.remove(menu_export)
    bpy.types.TOPBAR_MT_file_import.remove(menu_import)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
