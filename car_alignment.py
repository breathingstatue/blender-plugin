"""Align a complete car using geometry; the cursor only chooses the front side."""
import math
import uuid
import bpy
from .car_assets import SHADOW_ITEMS, HULL_ITEMS
from mathutils import Matrix, Vector
from .car_parts import find_body, find_part, is_car_part, is_collision_part, inferred_role


def body_axis(body):
    # Minimum-area rectangle around the XY convex hull. Vertex density and
    # triangulation cannot bias this estimate as they would a vertex average.
    points = sorted(set((p.x, p.y) for p in
                        (body.matrix_world @ v.co for v in body.data.vertices)))
    def cross(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
    def half(seq):
        result = []
        for point in seq:
            while len(result) >= 2 and cross(result[-2], result[-1], point) <= 0:
                result.pop()
            result.append(point)
        return result
    hull = half(points)[:-1] + half(reversed(points))[:-1]
    if len(hull) < 3:
        raise ValueError('Cannot identify the body borders. Check the body mesh.')
    best = None
    for a, b in zip(hull, hull[1:] + hull[:1]):
        axis = Vector((b[0]-a[0], b[1]-a[1], 0)).normalized()
        side = Vector((-axis.y, axis.x, 0))
        along = [x*axis.x+y*axis.y for x,y in hull]
        across = [x*side.x+y*side.y for x,y in hull]
        length, width = max(along)-min(along), max(across)-min(across)
        candidate = (length*width, axis if length >= width else side, max(length,width), min(length,width))
        if best is None or candidate[0] < best[0]:
            best = candidate
    if best[2] < best[3] * 1.15:
        raise ValueError('The body borders are too similar in length to determine the direction reliably.')
    return best[1]


def forward_axis(body):
    wheels = [find_part(role) for role in ('wheelfl', 'wheelfr', 'wheelbl', 'wheelbr')]
    if all(wheels):
        axis = (wheels[0].matrix_world.translation + wheels[1].matrix_world.translation -
                wheels[2].matrix_world.translation - wheels[3].matrix_world.translation)
    elif all(wheels[:2]) or all(wheels[2:]):
        left, right = wheels[:2] if all(wheels[:2]) else wheels[2:]
        across = right.matrix_world.translation - left.matrix_world.translation
        axis = Vector((-across.y, across.x, 0))
    else:
        axis = body_axis(body)
    axis.z = 0
    if axis.length < 1e-6:
        raise ValueError('Cannot determine a horizontal car direction. Check its wheel positions and upright orientation.')
    return axis.normalized()


def align_car(context):
    body = find_body()
    if body is None or body.type != 'MESH':
        raise ValueError('Assign the Body role to the car body first.')
    if sum(inferred_role(obj) == 'body' for obj in context.scene.objects) != 1:
        raise ValueError('Alignment requires one car body in the scene.')
    context.view_layer.update()
    axis = forward_axis(body)
    points = [body.matrix_world @ v.co for v in body.data.vertices]
    if not points:
        raise ValueError('The car body has no vertices.')
    center = Vector(tuple((min(p[i] for p in points)+max(p[i] for p in points))/2 for i in range(3)))
    hint = context.scene.cursor.location - center
    hint.z = 0
    projection = hint.dot(axis)
    span = max(p.dot(axis) for p in points)-min(p.dot(axis) for p in points)
    if abs(projection) < max(span * 0.15, 1e-6):
        raise ValueError('Place the cursor farther toward the front end, rather than beside the middle of the car.')
    if projection < 0:
        axis.negate()
    angle = math.atan2(axis.x, axis.y)
    rotation = Matrix.Rotation(angle, 4, 'Z')
    pivot = body.matrix_world.translation.copy()
    transform = Matrix.Translation(pivot) @ rotation @ Matrix.Translation(-pivot)
    descendants = set(body.children_recursive)
    objects = [obj for obj in context.scene.objects if obj == body or obj in descendants or
               is_car_part(obj) or is_collision_part(obj)]
    if any(obj.constraints for obj in objects):
        raise ValueError('Apply or remove car object constraints before alignment.')
    old = {obj: obj.matrix_world.copy() for obj in objects}
    desired = {obj: transform @ matrix for obj, matrix in old.items()}
    # Bake the body's frame so exported child offsets use the aligned axes,
    # rather than having the parent rotation cancelled by the exporter.
    new_body_matrix = Matrix.Translation(pivot)
    original_mesh = body.data
    lods = [original_mesh]
    if '|q' in original_mesh.name:
        prefix = original_mesh.name.split('|q')[0] + '|q'
        lods = [mesh for mesh in bpy.data.meshes if mesh.name.startswith(prefix)]
    new_prefix = 'aligned_' + uuid.uuid4().hex
    for original in lods:
        mesh = original.copy()
        if '|q' in original_mesh.name:
            mesh.name = new_prefix + '|q' + original.name.split('|q', 1)[1]
            mesh.use_fake_user = True
        mesh.transform(new_body_matrix.inverted() @ desired[body], shape_keys=True)
        mesh.update()
        if original == original_mesh:
            body.data = mesh
    desired[body] = new_body_matrix
    def depth(obj):
        count = 0
        while obj.parent:
            obj = obj.parent
            count += 1
        return count
    for obj in sorted(objects, key=depth):
        obj.matrix_world = desired[obj]
        context.view_layer.update()
    return body


class ExportCarAlignment(bpy.types.Operator):
    bl_idname = 'export_scene.revolt_car_alignment'
    bl_label = 'Export Car options'
    directory: bpy.props.StringProperty()
    car_name: bpy.props.StringProperty()
    shadow_mode: bpy.props.EnumProperty(name='Shadow', items=SHADOW_ITEMS, default='CURRENT', options={'SKIP_SAVE'})
    hull_mode: bpy.props.EnumProperty(name='Hull', items=HULL_ITEMS, default='CURRENT', options={'SKIP_SAVE'})
    aligned: bpy.props.EnumProperty(name='Export', items=[
        ('NO', 'Align before exporting', ''), ('YES', 'Continue exporting', '')])

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=550)

    def draw(self, context):
        self.layout.prop(self, 'aligned', expand=True)
        self.layout.prop(self, 'shadow_mode', expand=True)
        self.layout.prop(self, 'hull_mode', expand=True)
        if self.aligned == 'NO':
            self.layout.label(text='Next: place the 3D Cursor toward the front, then press Enter.')
            self.layout.label(text='The car should be upright. The cursor need not be centered.')

    def execute(self, context):
        if self.aligned == 'YES':
            return bpy.ops.export_scene.revolt_car('EXEC_DEFAULT', directory=self.directory,
                car_name=self.car_name, alignment_confirmed=True,
                shadow_mode=self.shadow_mode, hull_mode=self.hull_mode)
        area = next((area for area in context.window.screen.areas if area.type == 'VIEW_3D'), None)
        if area is None:
            self.report({'ERROR'}, 'Open a 3D Viewport, then start Export Car again.')
            return {'CANCELLED'}
        with context.temp_override(area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
            return bpy.ops.export_scene.revolt_car_place_cursor('INVOKE_DEFAULT',
                directory=self.directory, car_name=self.car_name, shadow_mode=self.shadow_mode, hull_mode=self.hull_mode)


class ExportCarPlaceCursor(bpy.types.Operator):
    bl_idname = 'export_scene.revolt_car_place_cursor'
    bl_label = 'Place cursor at car front'
    directory: bpy.props.StringProperty()
    car_name: bpy.props.StringProperty()
    shadow_mode: bpy.props.EnumProperty(name='Shadow', items=SHADOW_ITEMS, default='CURRENT', options={'SKIP_SAVE'})
    hull_mode: bpy.props.EnumProperty(name='Hull', items=HULL_ITEMS, default='CURRENT', options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self._area = context.area
        self._area.header_text_set('Export Car: place 3D Cursor toward the FRONT (Shift-right-click), Enter to align and export, Esc to cancel')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def cleanup(self):
        self._area.header_text_set(None)

    def modal(self, context, event):
        if event.type == 'ESC' and event.value == 'PRESS':
            self.cleanup()
            return {'CANCELLED'}
        if event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            try:
                result = bpy.ops.headers.align_car_to_revolt('EXEC_DEFAULT')
            except RuntimeError:
                # Blender raises on an operator's ERROR report. Keep the
                # cursor-placement step open so the user can correct it.
                return {'RUNNING_MODAL'}
            if result != {'FINISHED'}:
                return {'RUNNING_MODAL'}
            self.cleanup()
            result = bpy.ops.export_scene.revolt_car('EXEC_DEFAULT', directory=self.directory,
                car_name=self.car_name, alignment_confirmed=True,
                shadow_mode=self.shadow_mode, hull_mode=self.hull_mode)
            return {'CANCELLED'} if result == {'CANCELLED'} else {'FINISHED'}
        return {'PASS_THROUGH'}

    def cancel(self, context):
        self.cleanup()
