import bpy

class RVIO_PT_RevoltInstancesPanel(bpy.types.Panel):
    bl_label = "Instances"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "object"
    bl_options = {"HIDE_HEADER"}

    def draw(self, context):
        layout = self.layout
        obj = context.object
        if obj is None:
            return
        layout.prop(context.scene, 'level_texture_base', text='Track / Texture Base')

        box = layout.box()
        box.label(text="Instance Properties:")
        col = box.column(align=True)
        col.operator_context = 'INVOKE_DEFAULT'

        instance_count = sum(
            1
            for o in context.scene.objects
            if getattr(o, "is_instance", False) or bool(o.get("is_instance", False))
        )
        col.label(text=f"Instances: {instance_count}/1024")
        col.operator("instances.set_instance_property", text="Mark as Instance")
        col.operator("instances.rem_instance_property", text="Remove Instance Property")
        if obj and getattr(obj, "is_instance", False):
            col.prop(obj, 'rv_model_filename')
            col.prop(obj, "fin_env", text="EnvMap")
            if obj.mode == 'EDIT':
                if getattr(obj, "fin_env", False):
                    try:
                        col.prop(obj, "fin_envcol", text="Fin EnvMap Color")
                    except SystemError as e:
                        col.label(text="Unable to access EnvMap Color in current mode.")
            else:
                col.label(text="SWITCH TO EDIT MODE FOR ENVMAP COLOR")
            col.prop(obj, "fin_model_rgb", text="Use Modeling Color")
            if obj.mode == 'EDIT':
                if getattr(obj, "fin_model_rgb", False):
                    try:
                        col.prop(obj, "fin_col", text="Fin RGB Modeling Color")
                    except SystemError as e:
                        col.label(text="Unable to access Modeling Color in current mode.")
            else:
                col.label(text="SWITCH TO EDIT MODE FOR MODELING COLOR")
            col.prop(obj, "fin_hide", text="Hide")
            col.prop(obj, "fin_priority", text="Fin Priority")
            col.prop(obj, "fin_lod_bias", text="LoD Bias", slider=True)
            col.prop(obj, "fin_no_mirror", text="No Mirror Mode")
            col.prop(obj, "fin_no_lights", text="Not affected by Lights")
            col.prop(obj, "fin_no_cam_coll", text="No Camera Collision")
            col.prop(obj, "fin_no_obj_coll", text="No Object Collision")
        else:
            pass

        model_box = layout.box()
        model_box.label(text="Model Properties:")
        model_col = model_box.column(align=True)
        model_col.operator_context = 'INVOKE_DEFAULT'
        if obj.is_model:
            model_col.operator('object.mark_as_model', text='Edit Model Settings')
            row = model_col.row()
            row.operator_context = 'EXEC_DEFAULT'
            row.operator('object.mark_as_model', text='Unmark Model').remove = True
            model_col.prop(obj, 'rv_model_filename')
            model_col.prop(obj, 'rv_texture_source')
            if obj.rv_texture_source == 'LEVEL_TEXTURES':
                model_col.prop(obj, 'rv_texture_folder')
                model_col.prop(obj, 'rv_texture_prefix')
            elif obj.rv_texture_source == 'TEXTURE_NAME':
                model_col.prop(obj, 'rv_texture_file')
            elif obj.rv_texture_source == 'UNSET':
                model_col.label(text='Choose a texture source to resolve this model.', icon='ERROR')
        else:
            model_col.operator('object.mark_as_model', text='Mark as .m Model')
