"""Optional, post-alignment shadow and collision generation for Export Car."""
import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector
from .car_parts import is_car_part, is_collision_part
from .sphere_fitting import fit_spheres


SHADOW_ITEMS = [('CURRENT', 'Use Current Shadow', 'Keep the existing baked or source shadow'),
                ('CREATE', 'Create Shadow', 'Bake a new shadow using the default settings')]
HULL_ITEMS = [('CURRENT', 'Use Current Hull', 'Keep the current collision helpers or source hull'),
              ('CREATE', 'Create Hull', 'Create a body convex hull with symmetric, similarly sized interior spheres')]


def create_hull(context, body):
    """Build first, then supersede old helpers only after a valid fit exists."""
    evaluated = body.evaluated_get(context.evaluated_depsgraph_get())
    source = evaluated.to_mesh()
    bm = bmesh.new()
    origin = body.matrix_world.translation.copy()
    frame = Matrix.Translation(-origin) @ body.matrix_world
    created = []
    mesh = None
    try:
        for vertex in source.vertices:
            bm.verts.new(frame @ vertex.co)
        if len(bm.verts) < 4:
            raise ValueError('The body needs at least four non-coplanar vertices for a hull.')
        result = bmesh.ops.convex_hull(bm, input=list(bm.verts), use_existing_faces=False)
        unused = list(set(result.get('geom_interior', []) + result.get('geom_unused', [])))
        if unused:
            bmesh.ops.delete(bm, geom=unused, context='VERTS')
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.normal_update()
        if not bm.faces or abs(bm.calc_volume()) < 1e-12:
            raise ValueError('The body is flat or has no usable collision volume.')
        vertices = np.array([tuple(v.co) for v in bm.verts], dtype=np.float64)
        normals = np.array([tuple(f.normal) for f in bm.faces], dtype=np.float64)
        offsets = np.array([f.normal.dot(f.verts[0].co) for f in bm.faces])
        spheres, coverage = fit_spheres(vertices, normals, offsets, abs(bm.calc_volume()))
        mesh = bpy.data.meshes.new('Car_Vertex_Hull')
        bm.to_mesh(mesh)

        def link(name, data, matrix, kind):
            obj = bpy.data.objects.new(name, data)
            created.append(obj)
            context.scene.collection.objects.link(obj)
            obj.parent = body
            obj.matrix_parent_inverse = body.matrix_world.inverted_safe()
            obj.matrix_world = matrix
            setattr(obj, kind, True)
            obj[kind] = True
            obj['rv_generated_car_hull'] = True
            obj.display_type = 'WIRE'
            obj.hide_render = True
            return obj

        hull = link('Car_Vertex_Hull', mesh, Matrix.Translation(origin), 'is_hull_convex')
        hull['rv_sphere_volume_coverage'] = coverage
        hull['rv_sphere_layout'] = 'Symmetric rows, larger roof spheres and one edge size'
        extent = vertices.max(axis=0)-vertices.min(axis=0)
        hull['rv_sphere_length_coverage'] = float((max(c[1]+r for c,r in spheres)-min(c[1]-r for c,r in spheres))/extent[1])
        hull['rv_sphere_height_coverage'] = float((max(c[2]+r for c,r in spheres)-min(c[2]-r for c,r in spheres))/extent[2])
        hull['rv_sphere_count'] = len(spheres)
        for index, (center, radius) in enumerate(spheres):
            sphere_mesh = bpy.data.meshes.new(f'Car_Hull_Sphere_{index+1:02d}')
            sphere_bm = bmesh.new()
            try:
                bmesh.ops.create_uvsphere(sphere_bm, u_segments=16, v_segments=8, radius=radius)
                sphere_bm.to_mesh(sphere_mesh)
            finally:
                sphere_bm.free()
            link(sphere_mesh.name, sphere_mesh, Matrix.Translation(origin + Vector(center)), 'is_hull_sphere')
        context.view_layer.update()
        for old in context.scene.objects:
            if is_collision_part(old) and old not in created:
                old['rv_hull_superseded'] = True
                old.hide_set(True)
                old.hide_render = True
        return created
    except Exception:
        for obj in created:
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data.users == 0:
                bpy.data.meshes.remove(data)
        if not created and mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        raise
    finally:
        evaluated.to_mesh_clear()
        bm.free()


def create_shadow(context, body):
    """Use default bake settings, retaining the user's settings and selection."""
    scene = context.scene
    fields = ('shadow_quality', 'shadow_resolution', 'shadow_strength', 'shadow_density', 'shadow_edge_softness')
    settings = {field: getattr(scene, field) for field in fields}
    cycles_fields = ('samples', 'max_bounces', 'diffuse_bounces', 'glossy_bounces',
                     'transmission_bounces', 'transparent_max_bounces', 'volume_bounces')
    cycles = {field: getattr(scene.cycles, field) for field in cycles_fields}
    engine = scene.render.engine
    active, selected = context.view_layer.objects.active, list(context.selected_objects)
    visibility = {obj: obj.hide_render for obj in scene.objects}
    existing_objects = set(bpy.data.objects)
    completed = False
    try:
        for field in fields:
            setattr(scene, field, scene.bl_rna.properties[field].default)
        for obj in scene.objects:
            if obj.type == 'MESH':
                obj.hide_render = is_collision_part(obj) or not is_car_part(obj)
        bpy.ops.object.select_all(action='DESELECT')
        body.select_set(True)
        context.view_layer.objects.active = body
        result = bpy.ops.lighttools.bake_shadow('EXEC_DEFAULT', for_export=True)
        if result != {'FINISHED'}:
            raise ValueError('Shadow creation failed; the car was not exported.')
        completed = True
    finally:
        if not completed:
            for obj in set(bpy.data.objects) - existing_objects:
                bpy.data.objects.remove(obj, do_unlink=True)
        for field, value in settings.items():
            setattr(scene, field, value)
        for field, value in cycles.items():
            setattr(scene.cycles, field, value)
        scene.render.engine = engine
        for obj, hidden in visibility.items():
            obj.hide_render = hidden
        if context.object and context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.select_all(action='DESELECT')
        for obj in selected:
            obj.select_set(True)
        context.view_layer.objects.active = active
