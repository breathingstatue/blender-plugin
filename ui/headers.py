import bpy
import bmesh
from ..common import *

class RVIO_PT_RevoltIOToolPanel(bpy.types.Panel):
    bl_label = "Import/Export"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "output"
    bl_options = {"HIDE_HEADER"}

    def draw(self, context):
        scene = context.scene
        self.layout.label(text="IMPORT / EXPORT:")

        row = self.layout.row(align=True)
        row.operator("import_scene.revolt", text="Import", icon="IMPORT")
        row.operator("wm.select_default_texture", text="Export", icon="EXPORT")
        self.layout.operator("export_scene.revolt_car", text="Export Car", icon="EXPORT")
        self.layout.operator("instances.import_instance_ncp", text="Import Instance NCP", icon="IMPORT")

        box = self.layout.box()
        box.label(text="Legacy Converter:")
        box.operator("helpers.convert_legacy_texture_mappings", icon='FILE_REFRESH', text="Legacy Converter")
        
        box = self.layout.box()
        box.label(text="Car tools:")
        box.operator("headers.align_car_to_revolt", text="Align Car to Re-Volt")
        box.operator("headers.copy_wheel_params", text="Copy Wheel Params")
        box.prop(scene, "export_camber", text="Copy Wheel Camber")
        box.operator("headers.axle_message_box", text="Copy Axle Params")
        box.operator("headers.spring_message_box", text="Copy Spring Params")
        box.operator("headers.pin_message_box", text="Copy Pin Params")
        box.operator("headers.copy_aerial_params", text="Copy Aerial Params")
        
        box = self.layout.box()
        box.label(text="Texture / Material Tools:")
        box.prop(scene, "level_texture_base", text="Track name")
        row = box.row()
        row.operator_context = 'EXEC_DEFAULT'
        row.operator("scene.prompt_texture_base", text="Reset Track Name", icon='X').reset = True
        # These tools need invoke() for their prompts and file browsers.
        box.operator_context = 'INVOKE_DEFAULT'
        box.operator("object.revolt_material_designer", icon='MATERIAL')
        box.operator("helpers.textures_rename")
        box.operator("helpers.textures_save")
        box.operator("helpers.textures_load_from_disk", text="Load Textures From Disk", icon='IMAGE_DATA')
        col = box.column(align=True)
        col.operator_context = 'INVOKE_DEFAULT'
        col.operator("mesh.set_face_texnum", text="Fix Texture Numbers")
        col = box.column(align=True)
        col.operator("mesh.clear_extra_assignments", text="Clear Extra Material Slots")
        
        self.layout.label(text="HELPERS:")
        
        box = self.layout.box()
        box.label(text="Find Special Object:")
        box.operator("object.find_special_file", icon="VIEWZOOM")

        box = self.layout.box()
        box.label(text="Rename Selected:")
        box.operator("helpers.rename_selected_objects")
        
        box = self.layout.box()
        box.label(text="Select by Data:")
        box.operator("helpers.select_by_data")
        
        box = self.layout.box()
        box.label(text="Select by Name:")
        box.operator("helpers.select_by_name")

        box = self.layout.box()
        box.label(text="Read Car Parameters")
        box.operator("rvio.read_car_parameters")
