"""
Name:    common
Purpose: Providing variables and functions available for all modules

Description:
Contains values that are specific to Re-Volt, functions for converting units
and helper functions for Blender. 
"""

# Prevents the global dict from being reloaded
if "bpy" not in locals():
	dic = {}  # dict to hold the mesh for edit mode

import bpy
import bmesh
import re
import os
import math
import mathutils
from math import sqrt, radians
from mathutils import Color, Matrix, Vector

# Global dictionaries
global ERRORS
ERRORS = {}  # Dictionary that holds error messages
PARAMETERS = {}  # Glocal dict to hold parameters

# If True, more debug messages will be printed
DEBUG =             True

SCALE =             0.01

TEX_PAGES_MAX =     64
TEX_ANIM_MAX =      1024
MAX_MODEL_SLOTS =	64

FACE_QUAD =         1       # 0x1
FACE_DOUBLE =       2       # 0x2
FACE_TRANSLUCENT =  4       # 0x4
FACE_MIRROR =       128     # 0x80
FACE_TRANSL_TYPE =  256     # 0x100
FACE_TEXANIM =      512     # 0x200
FACE_NOENV =        1024    # 0x400
FACE_ENV =          2048    # 0x800
FACE_CLOTH =        4096    # 0x1000
FACE_SKIP =         8192    # 0x2000

NCP_QUAD =          1
NCP_OBJECT_ONLY =   4
NCP_CAMERA_ONLY =   8
NCP_NON_PLANAR =    16
NCP_NO_SKID =       32
NCP_OIL =           64
NCP_NOCOLL =        128

FIN_ENV =           1
FIN_HIDE =          2
FIN_NO_MIRROR =     4
FIN_NO_LIGHTS =     8
FIN_SET_MODEL_RGB = 16
FIN_NO_OBJECT_COLLISION = 32
FIN_NO_CAMERA_COLLISION = 64

NCP_PROP_MASK = (
	NCP_OBJECT_ONLY |
	NCP_CAMERA_ONLY |
	NCP_NON_PLANAR |
	NCP_NO_SKID |
	NCP_OIL
)

# Used to unmask unsupported flags (FACE_SKIP)
FACE_PROP_MASK = (
	FACE_DOUBLE |
	FACE_TRANSLUCENT |
	FACE_MIRROR |
	FACE_TRANSL_TYPE |
	FACE_TEXANIM |
	FACE_NOENV |
	FACE_ENV |
	FACE_CLOTH
)

FACE_PROPS = [
	FACE_QUAD,
	FACE_DOUBLE,
	FACE_TRANSLUCENT,
	FACE_MIRROR,
	FACE_TRANSL_TYPE,
	FACE_TEXANIM,
	FACE_NOENV,
	FACE_ENV,
	FACE_CLOTH,
	FACE_SKIP
]

NCP_PROPS = [
	NCP_QUAD,
	NCP_OBJECT_ONLY,
	NCP_CAMERA_ONLY,
	NCP_NON_PLANAR,
	NCP_NO_SKID,
	NCP_OIL,
	NCP_NOCOLL
]

MATERIALS = (
	("-1", "NONE", "No material. Faces with this material will not be exported.", "NONE", -1),
	("0", "DEFAULT",            "Default material", "NONE", 0),
	("1", "MARBLE",             "Marble material", "NONE", 1),
	("2", "STONE",              "Stone material", "NONE", 2),
	("3", "WOOD",               "Wood material", "NONE", 3),
	("4", "SAND",               "Sand material", "NONE", 4),
	("5", "PLASTIC",            "Plastic material", "NONE", 5),
	("6", "CARPETTILE",         "Carpet Tile material", "NONE", 6),
	("7", "CARPETSHAG",         "Carpet Shag material", "NONE", 7),
	("8", "BOUNDARY",           "Boundary material", "NONE", 8),
	("9", "GLASS",              "Glass material", "NONE", 9),
	("10", "ICE1",              "Most slippery ice material", "NONE", 10),
	("11", "METAL",             "Metal material", "NONE", 11),
	("12", "GRASS",             "Grass material", "NONE", 12),
	("13", "BUMPMETAL",         "Bump metal material", "NONE", 13),
	("14", "PEBBLES",           "Pebbles material", "NONE", 14),
	("15", "GRAVEL",            "Gravel material", "NONE", 15),
	("16", "CONVEYOR1",         "First conveyor material", "NONE", 16),
	("17", "CONVEYOR2",         "Second conveyor material", "NONE", 17),
	("18", "DIRT1",             "First dirt material", "NONE", 18),
	("19", "DIRT2",             "Second dirt material", "NONE", 19),
	("20", "DIRT3",             "Third dirt material", "NONE", 20),
	("21", "ICE2",              "Medium slippery ice material", "NONE", 21),
	("22", "ICE3",              "Least slippery ice material", "NONE", 22),
	("23", "WOOD2",             "Second wood material", "NONE", 23),
	("24", "CONVEYOR_MARKET1",  "First supermarket conveyor", "NONE", 24),
	("25", "CONVEYOR_MARKET2",  "Second supermarket conveyor", "NONE", 25),
	("26", "PAVING",            "Paving material", "NONE", 26),
)


def dprint(*str):
	""" Debug print: only prints if debug is enabled """
	if DEBUG:
		print(*str)


def rgb(r, g, b):
	""" Workaround so I can use a color picker """
	return (r/255, g/255, b/255)


COLORS = (
	rgb(153, 153, 153),     # DEFAULT
	rgb(130, 91, 91),       # MARBLE
	rgb(56, 56, 56),        # STONE
	rgb(119, 76, 35),       # WOOD
	rgb(244, 193, 127),     # SAND
	rgb(22, 22, 22),        # PLASTIC
	rgb(170, 20, 0),        # CARPETTILE
	rgb(135, 45, 33),       # CARPETSHAG
	rgb(255, 0, 255),       # BOUNDARY
	rgb(255, 255, 255),     # GLASS
	rgb(184, 255, 242),     # ICE1
	rgb(135, 153, 163),     # METAL
	rgb(45, 91, 12),        # GRASS
	rgb(56, 61, 51),        # BUMPMETAL
	rgb(140, 140, 124),     # PEBBLES
	rgb(201, 196, 193),     # GRAVEL
	rgb(56, 0, 128),        # CONVEYOR1
	rgb(51, 38, 61),        # CONVEYOR2
	rgb(135, 99, 73),       # DIRT1
	rgb(91, 66, 48),        # DIRT2
	rgb(66, 40, 25),        # DIRT3
	rgb(132, 181, 178),     # ICE2
	rgb(102, 136, 134),     # ICE3
	rgb(119, 76, 43),       # WOOD2
	rgb(0, 20, 56),         # CONVEYOR_MARKET1
	rgb(25, 33, 51),        # CONVEYOR_MARKET2
	rgb(142, 127, 114),     # PAVING
	rgb(255, 0, 0)          # NONE (-1)
)

# Colors for debug objects
COL_CUBE = Color(rgb(180, 20, 0))
COL_BBOX = Color(rgb(0, 0, 40))
COL_BCUBE = Color(rgb(0, 180, 20))
COL_SPHERE = Color(rgb(60, 60, 80))
COL_HULL = Color(rgb(0, 20, 180))

TRIGGER_TYPES = {
	0: "Piano",
	1: "Split",
	2: "Track Dir",
	3: "CameraRail",
	4: "AI Home",
	5: "CameraShorten",
	6: "Object Thrower",
	7: "Gap Camera",
	8: "Reposition Car",
	9: "Custom Animation",
}

LOW_FLAG_OPTIONS = {
	0: {"name": "PianoFlagLow", "range": (0, 63), "description": "Unknown"},
	1: {"name": "TriggerOrder", "range": (0, 2000), "description": "Order Number"},
	2: {
		"name": "Direction",
		"values": {
			0: "Chicane Left",
			1: "180 Left",
			2: "90 Left",
			3: "45 Left",
			4: "Chicane Right",
			5: "180 Right",
			6: "90 Right",
			7: "45 Right",
			8: "Ahead",
			9: "Danger",
			10: "Fork",
			11: "Dummy"
		},
		"range": (0, 11)
	},
	3: {"name": "CameraID", "range": (0, 2000), "description": "Camera ID"},
	4: {"name": "AIHomeFlagLow", "range": (0, 2000), "description": "Unknown"},
	5: {
		"name": "Zoom",
		"values": {
			0: "1/8",
			1: "1/4",
			2: "3/8",
			3: "1/2",
			4: "5/8",
			5: "3/4",
			6: "7/8"
		},
		"range": (0, 6)
	},
	6: {"name": "ObjectID", "range": (0, 2000), "description": "Object ID"},
	7: {"name": "CameraID", "range": (0, 1000), "description": "Camera ID"},
	8: {"name": None, "range": None, "description": None},
	9: {"name": "ObjectID", "range": (0, 2000), "description": "Object ID"},
}

HIGH_FLAG_OPTIONS = {
	0: {"name": "PianoFlagHigh", "range": (0, 63), "description": "Unknown"},
	2: {"name": "TriggerOrder", "range": (0, 63), "description": "Order Number"},
	4: {"name": "AIHomeFlagHigh", "range": (0, 63), "description": "Unknown"},
	9: {"name": "LapOfTrigger", "range": (0, 63), "description": "Lap of Trigger"},
}

"""
Supported File Formats
"""
FORMAT_UNK = -1
FORMAT_BMP = 0
FORMAT_CAR = 1
FORMAT_FIN = 2
FORMAT_FOB = 3
FORMAT_HUL = 4
FORMAT_LIT = 5
FORMAT_NCP = 6
FORMAT_PRM = 7
FORMAT_RIM = 8
FORMAT_TAZ = 9
FORMAT_FAN = 10
FORMAT_PAN = 11
FORMAT_TRI = 12
FORMAT_VIS = 13
FORMAT_W = 14
FORMAT_M = 15
FORMAT_FLD = 16
FORMAT_OBJECT_ANIMATION = 17

FORMATS = {
	FORMAT_BMP: "Bitmap (.bm*)",
	FORMAT_CAR: "Car Parameters (.txt)",
	FORMAT_FIN: "Instances (.fin)",
	FORMAT_FOB: "Objects (.fob)",
	FORMAT_HUL: "Hull (.hul)",
	FORMAT_LIT: "Lights (.lit)",
	FORMAT_NCP: "Collision (.ncp)",
	FORMAT_PRM: "Mesh (.prm)",
	FORMAT_RIM: "Mirrors (.rim)",
	FORMAT_TAZ: "Track Zones (.taz)",
	FORMAT_FAN: "AI Nodes (.fan)",
	FORMAT_PAN: "Position Nodes (.pan)",
	FORMAT_TRI: "Triggers (.tri)",
	FORMAT_VIS: "Visiboxes (.vis)",
	FORMAT_W:   "World (.w)",
	FORMAT_M:   "Model (.m)",
	FORMAT_FLD: "Force Fields (.fld)",
	FORMAT_OBJECT_ANIMATION: "RVGL Object Animations (custom_animations.txt)"
}


"""
Conversion functions for Re-Volt structures.
Axes are saved differently and many indices are saved in reverse order.
"""

def to_blender_axis(vec):
	return (vec[0], vec[2], -vec[1])

# Converts camber angle from degrees to radians
def to_blender_angle(camber_angle):
	return math.radians(camber_angle)

def to_revolt_camber(camber_in_radians):
	# Convert radians to degrees for Re-Volt
	camber_in_degrees = math.degrees(camber_in_radians)

	# Optionally apply any transformations if needed for Re-Volt's system
	return camber_in_degrees

def to_blender_coord(vec):
	return (vec[0] * SCALE, vec[2] * SCALE, -vec[1] * SCALE)

def to_blender_scale(num):
	return num * SCALE

def apply_fob_range_scale(obj):
    if obj.get("rv_mig_mesh"):
        return  # Range settings must not resize a user-supplied mesh.
    try:
        obj_type = int(obj.get("fob_type", getattr(obj, "fob_type", -1)))
    except (TypeError, ValueError):
        return

    from .fob_subtypes import OBJECT_SUBTYPE_DESCRIPTIONS

    labels = OBJECT_SUBTYPE_DESCRIPTIONS.get(obj_type, [])
    if not labels:
        return

    scale = list(obj.scale)
    changed = False
    axis_map = {
        "x range": 0,
        "y range": 1,
        "z range": 2,
    }

    for idx, label in enumerate(labels[:4], start=1):
        axis = axis_map.get(str(label).strip().lower())
        if axis is None:
            continue
        try:
            value = int(obj.get(f"fob_subtype_{idx}", getattr(obj, f"fob_subtype_{idx}", 0)))
        except (TypeError, ValueError):
            value = 0
        scale[axis] = to_blender_scale(value)
        changed = True

    if changed:
        obj.scale = scale

def to_revolt_coord(vec):
	return (vec[0] / SCALE, -vec[2] / SCALE, vec[1] / SCALE)

def to_revolt_axis(vec):
	return (vec[0], -vec[2], vec[1])

def to_revolt_scale(num):
	return num / SCALE

def to_trans_matrix(matrix):
	return Matrix((
		( matrix[0][0],  matrix[2][0], -matrix[1][0], 0),
		( matrix[0][2],  matrix[2][2], -matrix[1][2], 0),
		(-matrix[0][1], -matrix[2][1],  matrix[1][1], 0),
		(0, 0, 0, 1)
		))

def to_or_matrix(matrix):
	return [
		(matrix[0][0], -matrix[2][0],  matrix[1][0]),
		(-matrix[0][2],  matrix[2][2], -matrix[1][2]),
		(matrix[0][1], -matrix[2][1],  matrix[1][1])
	]

def rvbbox_from_bm(bm):
	""" The bbox of Blender objects has all edge coordinates. RV just stores the
	mins and max for each axis. """
	return rvbbox_from_verts(bm.verts)

def rvbbox_from_verts(verts):
    # Robust empty check (works for bmesh sequences and iterables)
    try:
        if len(verts) == 0:
            dprint("[Re-Volt] Skipping bbox: empty vertex sequence.")
            return None
    except TypeError:
        verts = list(verts)
        if len(verts) == 0:
            dprint("[Re-Volt] Skipping bbox: empty vertex sequence.")
            return None

    xlo = min(v.co[0] for v in verts) / SCALE
    xhi = max(v.co[0] for v in verts) / SCALE
    ylo = -max(v.co[2] for v in verts) / SCALE
    yhi = -min(v.co[2] for v in verts) / SCALE
    zlo = min(v.co[1] for v in verts) / SCALE
    zhi = max(v.co[1] for v in verts) / SCALE
    return (xlo, xhi, ylo, yhi, zlo, zhi)

def get_distance(v1, v2):
	return sqrt((v1[0] - v2[0])**2 + (v1[1] - v2[1])**2 + (v1[2] - v2[2])**2)

def center_from_rvbbox(rvbbox):
	return (
		(rvbbox[0] + rvbbox[1]) / 2,
		(rvbbox[2] + rvbbox[3]) / 2,
		(rvbbox[4] + rvbbox[5]) / 2,
	)

def radius_from_bmesh(bm, center):
	""" Gets the radius measured from the furthest vertex."""
	radius = max(
		[get_distance(center, to_revolt_coord(v.co)) for v in bm.verts]
	)
	return radius

def reverse_quad(quad, tri=False):
	if tri:
		return quad[2::-1]
	else:
		return quad[::-1]
	
def texture_to_int(string, prefix=""):
    """Use the same bounded page mapping as the texture editing tools."""
    prefix = prefix or get_scene_value(bpy.context.scene, 'level_texture_base', '')
    return texture_page_from_name(string, prefix)


def texture_page_from_name(name, prefix=""):
    """Parse an explicit texture page without guessing from arbitrary names."""
    name = (name or "").replace("\\", "/").rsplit("/", 1)[-1].lower().strip()
    # Blender appends .001 etc. after the extension for duplicate datablocks.
    name = re.sub(r"\.\d{3,}$", "", name)
    name = re.sub(r'_texvc$', '', name)
    name = os.path.splitext(name)[0] if "." in name else name
    name = re.sub(r"\.\d{3,}$", "", name)
    prefix = prefix.strip().lower()

    # Numbered exports and bare page names remain valid with a track prefix set.
    if name.isascii() and name.isdigit():
        index = int(name)
        return index if index < TEX_PAGES_MAX else -1
    if name == "car":
        return 0
    suffix = name[len(prefix):] if prefix and name.startswith(prefix) else name
    if suffix.isascii() and suffix.isdigit():
        index = int(suffix)
        return index if index < TEX_PAGES_MAX else -1
    if not re.fullmatch(r"[a-z]{1,2}", suffix):
        return -1
    index = ord(suffix[0]) - ord('a')
    if len(suffix) == 2:
        index += (ord(suffix[1]) - ord('a') + 1) * 26
    return index if index < TEX_PAGES_MAX else -1


def int_to_texture(tex_num, name=""):
    """Converts integer texture index to string suffix, following: a, b, ..., z, aa, ba, ..., ab, bb..."""
    if tex_num < 26:
        suffix = chr(97 + tex_num)
    else:
        major = tex_num % 26
        minor = tex_num // 26 - 1
        suffix = chr(97 + major) + chr(97 + minor)
    return name + suffix + ".bmp"


def texture_page_from_material(material, prefix=''):
    if material is None:
        return -1
    images = [node.image for node in material.node_tree.nodes
              if node.type == 'TEX_IMAGE' and node.image] if material.use_nodes and material.node_tree else []
    names = [material.name] + [image.name for image in images] + [image.filepath for image in images]
    return next((page for name in names if (page := texture_page_from_name(name, prefix)) >= 0), -1)


def is_tex_vc_material(material):
    """Recognize renamed legacy Tex+VC shaders as well as named variants."""
    if material is None or isinstance(material, str):
        return False
    name = re.sub(r'\.\d{3,}$', '', material.name)
    if name.lower().endswith('_texvc'):
        return True
    if not material.use_nodes or not material.node_tree:
        return False
    # Follow the active surface graph so unused Col/image nodes don't cause
    # ordinary texture materials to be renamed as Tex+VC.
    pending = [link.from_node for node in material.node_tree.nodes
               if node.type == 'OUTPUT_MATERIAL' and node.is_active_output
               for link in node.inputs['Surface'].links]
    seen = set()
    has_texture = has_colour = False
    while pending:
        node = pending.pop()
        if node in seen:
            continue
        seen.add(node)
        has_texture |= node.type == 'TEX_IMAGE' and node.image is not None
        has_colour |= ((node.type == 'ATTRIBUTE' and node.attribute_name == 'Col') or
                       (node.type == 'VERTEX_COLOR' and node.layer_name == 'Col'))
        pending.extend(link.from_node for socket in node.inputs for link in socket.links)
    return bool(has_texture and has_colour)


def texture_material_name(material, texture_name):
    """Keep the shader role separate from the texture's disk filename."""
    if not is_tex_vc_material(material):
        return texture_name
    name = re.sub(r'\.\d{3,}$', '', texture_name)
    base, ext = os.path.splitext(name)
    return (base if ext else name) + '_TexVC'

def create_material(name, diffuse, alpha):
	""" Creates a material, mostly used for debugging objects """
	mat = bpy.data.materials.new(name)
	mat.use_nodes = True
	bsdf = mat.node_tree.nodes.get('Principled BSDF')

	if bsdf:
		# If diffuse is a Blender Color, convert to tuple first
		if not isinstance(diffuse, tuple):
			diffuse = tuple(diffuse)

		# Set the base color and alpha
		bsdf.inputs['Base Color'].default_value = diffuse + (alpha,)
		bsdf.inputs['Alpha'].default_value = alpha

	# Transparency settings
	if alpha < 1.0:
		mat.blend_method = 'BLEND'

	return mat

"""
Blender helpers
"""

def get_active_face(bm):
	if bm.select_history:
		elem = bm.select_history[-1]
		if isinstance(elem, bmesh.types.BMFace):
			return elem
	return None


def get_edit_bmesh(obj):
        if obj is None or obj.type != 'MESH' or obj.mode != 'EDIT':
                return None

        try:
                bm = bmesh.from_edit_mesh(obj.data)
                bm.faces.layers.int.get("Type")
                return bm
        except Exception:
                # Return None if the edit bmesh is unavailable or invalid
                return None


def apply_trs(obj, bm, transform=False):
		# Removes the parent for exporting and applies transformation
		parent = obj.parent
		if parent:
			mat = obj.matrix_world.copy()
			old_mat = obj.matrix_basis.copy()
			obj.parent = None
			obj.matrix_world = mat

		spc = obj.matrix_basis
		bmesh.ops.scale(
			bm,
			vec=obj.scale,
			space=spc,
			verts=bm.verts
		)
		if transform:
			bmesh.ops.transform(
				bm,
				matrix=Matrix.Translation(obj.location),
				space=spc,
				verts=bm.verts
			)
		bmesh.ops.rotate(
			bm,
			cent=obj.location,
			matrix=obj.rotation_euler.to_matrix(),
			space=spc,
			verts=bm.verts
		)

		# Restores the parent relationship
		if parent and not obj.parent:
			obj.parent = parent
			obj.matrix_basis = old_mat

def _normalize_dialog_icon(icon: str) -> str:
    if not icon:
        return "INFO"
    icon = str(icon).upper()

    # Common “levels” used by add-ons
    if icon in {"WARNING", "WARN"}:
        return "WARNING_LARGE"
    if icon in {"ERROR", "CANCEL"}:
        return "ERROR"
    if icon in {"INFO"}:
        return "INFO"
    if icon in {"QUESTION"}:
        return "QUESTION"

    # Otherwise assume caller gave a real Blender icon enum
    return icon


class DialogOperator(bpy.types.Operator):
    bl_idname = "revolt.dialog"
    bl_label = "Re-Volt Add-On Notification"

    def execute(self, context):
        return {"FINISHED"}

    def invoke(self, context, event):
        wm = context.window_manager
        return wm.invoke_props_dialog(self)

    def draw(self, context):
        global dialog_message
        global dialog_icon

        row = self.layout.row()
        icon = _normalize_dialog_icon(dialog_icon)

        # Defensive: if icon still isn’t valid, don’t crash the dialog
        try:
            row.label(text="", icon=icon)
        except TypeError:
            row.label(text="", icon="INFO")

        col = row.column()
        for line in str(dialog_message).split("\n"):
            col.label(text=line)

def msg_box(message, icon="INFO"):
    global dialog_message
    global dialog_icon
    dprint(message)
    dialog_message = message
    dialog_icon = icon  # keep original, normalized at draw time
    bpy.ops.revolt.dialog("INVOKE_DEFAULT")

def queue_error(action, error_message):
	""" Adds an error message to the error dict """
	global ERRORS
	dprint("Error while {}: {}".format(action, error_message))
	ERRORS[action] = error_message

def get_errors():
	global ERRORS
	if ERRORS:
		errors = "The following errors have been encountered:\n\n"
		for error in ERRORS:
			errors += "~ ERROR while {}:\n     {}\n\n".format(error, ERRORS[error])
		errors += "Check the console for more information."
	else:
		errors = "Successfully completed."

	# Clears the error messages
	ERRORS = {}

	return errors

def get_all_lod(namestr):
	""" Gets all LoD meshes belonging to a mesh (including that mesh) """
	meshes = []
	for me in bpy.data.meshes:
		if "|q" in me.name and namestr in me.name:
			meshes.append(me)
	return meshes


def triangulate_ngons(bm):
	""" Triangulates faces for exporting """
	triangulate = []
	for face in bm.faces:
		if len(face.verts) > 4:
			triangulate.append(face)
	if triangulate:
		bmesh.ops.triangulate(bm, faces=triangulate,
							  quad_method='BEAUTY', ngon_method='BEAUTY')
	return len(triangulate)


def check_for_export(obj):
	if not obj:
		msg_box("Please select an object first.")
		return False
	if not obj.data:
		msg_box("The selected object does not have any data.")
		return False
	if not obj.type == "MESH":
		msg_box("The selected object does not have any mesh.")
		return False
	return True


"""
Non-Blender helper functions
"""

def get_car_texture_path(filepath, tex_num, scene):
	"""Handles texture path retrieval for car models without relying on parameters.txt."""
	path, fname = filepath.rsplit(os.sep, 1)

	# Checks if the loaded model is located in the custom folder
	folder = path.rsplit(os.sep, 1)[1]
	if folder == "custom":
		path = path.rsplit(os.sep, 1)[0]
		folder = path.rsplit(os.sep, 1)[1]

	if not os.path.isdir(path):
		return None, None

	# Attempt to find car.bmp or car.png in the folder
	for texture_name in ['car.bmp', 'car.png']:
		texture_path = os.path.join(path, texture_name)
		if os.path.isfile(texture_path):
			return texture_path, texture_name

	# Fallback: Use the folder name to determine the texture
	folder_texture = f"{folder}.bmp"
	texture_path = os.path.join(path, folder_texture)
	if os.path.isfile(texture_path):
		return texture_path, "car.bmp"

	return None, None

def get_world_texture_path(filepath, tex_num, scene, texture_base=None):
    if tex_num < 0 or tex_num >= 64:
        print(f"Invalid texture number: {tex_num}")
        return None

    suffix = int_to_texture(tex_num, "")[:-4]

    level_folder = os.path.dirname(filepath)
    level_base = texture_base or get_scene_value(scene, "level_texture_base", os.path.basename(level_folder).lower())
    texture_name = f"{level_base}{suffix}.bmp"

    full_path = os.path.join(level_folder, texture_name)
    if os.path.isfile(full_path):
        return full_path

    print(f"[Texture Not Found] {texture_name}")
    return None

def get_model_texture_path(filepath, tex_index, scene, model_name, texture_settings=None):
    from . import model_settings
    config = texture_settings or model_settings.legacy_settings(scene, [model_name])
    if config is None:
        return None
    return model_settings.texture_path(config, scene, tex_index, filepath)


def get_format(fstr):
    """
    Gets the format by the ending and returns an int
    """
    fstr = fstr.lower()  # support uppercase letters
    if os.sep in fstr:
        fstr = fstr.split(os.sep)[-1]
    try:
        fname, ext = fstr.rsplit(".", 1)
    except:
        fname, ext = ("", "")

    if ext.startswith("bm"):
        return FORMAT_BMP
    elif os.path.basename(fstr) == "custom_animations.txt":
        return FORMAT_OBJECT_ANIMATION
    elif ext == "txt":
        return FORMAT_CAR
    elif ext == "fin":
        return FORMAT_FIN
    elif ext == "fob":
        return FORMAT_FOB
    elif ext == "fld":
        return FORMAT_FLD
    elif ext == "hul":
        return FORMAT_HUL
    elif ext == "lit":
        return FORMAT_LIT
    elif ext == "ncp":
        return FORMAT_NCP
    elif ext == "prm":
        return FORMAT_PRM
    elif ext == "rim":
        return FORMAT_RIM
    elif ext == "taz":
        return FORMAT_TAZ
    elif ext == "fan":
        return FORMAT_FAN
    elif ext == "pan":
        return FORMAT_PAN
    elif ext == "tri":
        return FORMAT_TRI
    elif ext == "vis":
        return FORMAT_VIS
    elif ext == "w":
        return FORMAT_W
    elif ext == "m":
        return FORMAT_M
    else:
        return FORMAT_UNK
	
def get_model_materials(self, context):
	return [(mat.name, mat.name, "") for mat in bpy.data.materials if mat.name.lower().endswith('.bmp')]

def clean_model_base_name(name, *, truncate=True):
        """
        Cleans model base name:
        - Lowercases
        - Strips .001 / _01 suffixes
        - Strips file extensions like .prm, .m, .w, .bmp
        - Optionally truncates to max 8 characters (default: True)
        """
        name = name.lower()
        name = re.sub(r'[\._-]\d+$', '', name)
        name = re.sub(r'\.(prm|m|w|bmp)$', '', name)
        return name[:8] if truncate else name

def texnum_to_label(index):
    if index < 26:
        return chr(97 + index)
    else:
        major = index % 26
        minor = index // 26 - 1
        return chr(97 + major) + chr(97 + minor)

def get_scene_value(scene, name, default=None):
    """Return a Scene custom property or RNA property safely.

    Blender 5 tightened some custom property behaviours, so prefer attribute
    access for declared properties while still supporting ID properties.
    """

    if hasattr(scene, name):
        value = getattr(scene, name, default)
        return default if value is None else value
    return scene.get(name, default)


def set_scene_value(scene, name, value):
    """Set a Scene custom property or RNA property safely."""

    if hasattr(scene, name):
        setattr(scene, name, value)
    else:
        scene[name] = value


def set_shared_texture_base(scene, value):
    """Single scene memory; keep matching legacy prefix copies in sync."""
    old = scene.get('level_texture_base', '')
    value = value.strip().lower()
    scene['level_texture_base'] = value
    if value == old:
        return
    for obj in scene.objects:
        for key in ('fin_texture_base', 'rv_material_base'):
            if key in obj and str(obj[key]).strip().lower() == old and not is_shared_car_object(obj):
                obj[key] = value
    for i in range(MAX_MODEL_SLOTS):
        if get_scene_value(scene, f'm_texture_mode_{i}', '') == 'LEVEL_TEXTURES':
            key = f'm_texture_path_{i}'
            if get_scene_value(scene, key, '') == old:
                set_scene_value(scene, key, value)


def is_shared_car_object(obj):
    from .car_parts import is_car_part
    return is_car_part(obj)


def object_texture_base(obj, scene):
    """Texture namespace is independent of the Blender object's display name."""
    if getattr(obj, 'is_model', False):
        from . import model_settings
        return model_settings.binding(obj, scene)[1]
    return str(obj.get('fin_texture_base') or obj.get('rv_material_base') or
               get_scene_value(scene, 'level_texture_base', '')).strip().lower()


def set_level_texture_base_from_filepath(scene, filepath):
    base = os.path.splitext(os.path.basename(filepath))[0].lower()
    set_scene_value(scene, "level_texture_base", base)
    print(f"[INFO] Set level_texture_base = '{base}'")
	
def create_directional_fob_mesh(name="FOB_Object"):
    mesh = bpy.data.meshes.new(name + "_Mesh")
    obj = bpy.data.objects.new(name, mesh)

    bm = bmesh.new()

    # Rotation matrix: +90 degrees around X
    rot_x_90 = Matrix.Rotation(radians(90), 4, 'X')

    def rot(v):
        return (rot_x_90 @ v.to_4d()).xyz

    # Shift cube so the front face is at Y = 0.0 (before rotation)
    corners = [
        Vector((-0.5, -0.5, -0.5)), Vector((0.5, -0.5, -0.5)),
        Vector((0.5,  0.0, -0.5)), Vector((-0.5, 0.0, -0.5)),
        Vector((-0.5, -0.5,  0.5)), Vector((0.5, -0.5,  0.5)),
        Vector((0.5,  0.0,  0.5)), Vector((-0.5, 0.0,  0.5))
    ]
    verts = [bm.verts.new(rot(c)) for c in corners]

    # Cube edges
    edges = [
        (0, 1), (1, 2), (2, 3), (3, 0),
        (4, 5), (5, 6), (6, 7), (7, 4),
        (0, 4), (1, 5), (2, 6), (3, 7)
    ]
    for e in edges:
        bm.edges.new((verts[e[0]], verts[e[1]]))

    # Tip pointing forward (which becomes UP after 90° X rotation)
    tip = bm.verts.new(rot(Vector((0.0, 1.2, 0.0))))
    for i in (2, 3, 6, 7):
        bm.edges.new((verts[i], tip))

    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    return obj

def create_directional_fob_mesh_ui(name="FOB_Object"):
    mesh = bpy.data.meshes.new(name + "_Mesh")
    obj = bpy.data.objects.new(name, mesh)

    bm = bmesh.new()

    def rot(v):
        return v.to_4d()

    # Shift cube backward on Y so tip can extend cleanly in +Y
    corners = [
        Vector((-0.5, -0.5, -0.5)), Vector((0.5, -0.5, -0.5)),
        Vector((0.5,  0.0, -0.5)), Vector((-0.5, 0.0, -0.5)),
        Vector((-0.5, -0.5,  0.5)), Vector((0.5, -0.5,  0.5)),
        Vector((0.5,  0.0,  0.5)), Vector((-0.5, 0.0,  0.5))
    ]
    verts = [bm.verts.new((rot(c)).xyz) for c in corners]

    # Cube edges
    edges = [
        (0, 1), (1, 2), (2, 3), (3, 0),
        (4, 5), (5, 6), (6, 7), (7, 4),
        (0, 4), (1, 5), (2, 6), (3, 7)
    ]
    for e in edges:
        bm.edges.new((verts[e[0]], verts[e[1]]))

    # Tip pointing forward in +Y
    tip = bm.verts.new(Vector((0.0, 1.2, 0.0)))
    for i in (2, 3, 6, 7):  # Front/top face (Y+)
        bm.edges.new((verts[i], tip))

    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    return obj


def generate_fob_name(obj_id):
    last_index = max((o.get("fob_creation_index", -1) for o in bpy.data.objects if o.get("is_fob_object")), default=-1) + 1
    return f"FOB_{last_index}_{obj_id}", last_index
