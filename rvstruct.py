"""
Name:    rvstruct
Purpose: Reading and writing RV files

Description:
This is a module for reading and writing Re-Volt binary files.

Supported Formats:
- .prm (Probe Mesh)
- .w (World)
- .fin (Instance)
- .fob (Objects)
- .pan (PosNode)
- .ncp (Collision)
- .hul (Hull collision)
- .rim (Mirrors)
- .taz (Track Zones)
- .tri (Triggers)
- .m (Model)
- .lit (Lights)
- .fan (AiNodes)
- .fld (Force Fields)

Missing Formats:
"""

import os
import struct
from math import ceil, sqrt

import os
import struct
from math import ceil, sqrt
import io


class World:
    """
    Reads a .w file and stores all sub-structures
    All contained objects are of a similar structure.
    Usage: Objects of this class can be created to read and store .w files.
    If an opened file is supplied, it immediately starts reading from it.
    """
    def __init__(self, file=None):
        self.mesh_count = 0             # rvlong, amount of Mesh objects
        self.meshes = []                # sequence of Mesh structures

        self.bigcube_count = 0          # rvlong, amount of BigCubes
        self.bigcubes = []              # sequence of BigCubes

        self.animation_count = 0        # rvlong, amount of Texture Animations
        self.animations = []            # sequence of TexAnimation structures

        self.env_count = 0              # amount of faces with env enabled
        self.env_list = []              # list of environment colors

        # Immediately starts reading if an opened file is supplied
        if file:
            self.read(file)

    def read(self, file):

        # Reads the mesh count (num_cubes in RVGL)
        self.mesh_count = struct.unpack("<l", file.read(4))[0]

        # Reads the meshes. Gives the meshes a reference to itself so env_count
        # can be set by the Polygon objects
        for mesh in range(self.mesh_count):
            self.meshes.append(Mesh(file, self))

        # Reads the amount of bigcubes
        self.bigcube_count = struct.unpack("<l", file.read(4))[0]

        # Reads all BigCubes
        for bcube in range(self.bigcube_count):
            self.bigcubes.append(BigCube(file))

        # Reads texture animation count. Some legacy RVGlue files omit the
        # final zero count and end directly after a valid BigCube table.
        # Accept only that exact, unambiguous case; partial data and worlds
        # requiring environment colors must still fail as truncated.
        animation_count_data = file.read(4)
        if not animation_count_data and self.env_count == 0:
            self.animation_count = 0
        else:
            self.animation_count = struct.unpack("<l", animation_count_data)[0]

        # Reads all animations
        for anim in range(self.animation_count):
            self.animations.append(TexAnimation(file))

        # Reads the environment colors
        for col in range(self.env_count):
            self.env_list.append(Color(file=file, alpha=True))

    def write(self, file):
        # Writes the mesh count
        file.write(struct.pack("<l", self.mesh_count))

        # Writes all meshes, gives reference to self for env count
        for mesh in self.meshes:
            mesh.write(file)

        # Writes the count of BigCubes
        file.write(struct.pack("<l", self.bigcube_count))

        # Writes all BigCubes
        for bcube in self.bigcubes:
            bcube.write(file)

        # Writes the count of texture animations
        file.write(struct.pack("<l", self.animation_count))

        # Writes all texture animations
        for anim in self.animations:
            anim.write(file)

        # self.env_list.write(file)
        for col in self.env_list:
            col.write(file)

    def generate_bigcubes(self):
        bb = BoundingBox()
        for mesh in self.meshes:
            for v in mesh.vertices:
                bb.xlo = v.position.x if v.position.x < bb.xlo else bb.xlo
                bb.xhi = v.position.x if v.position.x > bb.xhi else bb.xhi
                bb.ylo = v.position.y if v.position.y < bb.ylo else bb.ylo
                bb.yhi = v.position.y if v.position.y > bb.yhi else bb.yhi
                bb.zlo = v.position.z if v.position.z < bb.zlo else bb.zlo
                bb.zhi = v.position.z if v.position.z > bb.zhi else bb.zhi

        bcube = BigCube()
        bcube.center = Vector(data=(
            (bb.xlo + bb.xhi) / 2,
            (bb.ylo + bb.yhi) / 2,
            (bb.zlo + bb.zhi) / 2)
        )
        max_vert = Vector(data=(bb.xhi, bb.yhi, bb.zhi))
        bcube.size = bcube.center.get_distance_to(max_vert)

        bcube.mesh_count = len(self.meshes)
        bcube.mesh_indices = [n for n in range(0, bcube.mesh_count)]

        self.bigcube_count = 1
        self.bigcubes = [bcube]

    def __repr__(self):
        return "World"

    def as_dict(self):
        dic = {"mesh_count": self.mesh_count,
               "meshes": self.meshes,
               "bigcube_count": self.bigcube_count,
               "bigcubes": self.bigcubes,
               "animation_count": self.animation_count,
               "animations": self.animations,
               "env_count": self.env_count,
               "env_list": self.env_list
        }
        return dic
    
class Model:
    """
    Similar to Mesh, reads, stores and writes Model files
    """
    def __init__(self, file=None):
        self.polygon_count = 0
        self.vertex_count = 0

        self.polygons = []
        self.vertices = []
        
        self.animation_count = 0        # rvlong, amount of Texture Animations
        self.animations = []            # sequence of TexAnimation structures

        if file:
            self.read(file)

    def __repr__(self):
        return "Model"

    def read(self, file):
        # Reads polygon and vertex counts as 2 bytes
        self.polygon_count = struct.unpack("<H", file.read(2))[0]
        self.vertex_count = struct.unpack("<H", file.read(2))[0]

        for polygon in range(self.polygon_count):
            self.polygons.append(Polygon(file))

        for vertex in range(self.vertex_count):
            self.vertices.append(Vertex(file))
        
        # Attempt to read the texture animation count as 4 bytes
        animation_count_bytes = file.read(4)
        if len(animation_count_bytes) == 4:
            self.animation_count = struct.unpack("<l", animation_count_bytes)[0]
        else:
            print("Warning: Failed to read texture animation count. Continuing without texture animations.")
            self.animation_count = 0  # Set to 0 to skip reading animations

        # Reads all animations if count is valid
        if self.animation_count > 0:
            for anim in range(self.animation_count):
                try:
                    self.animations.append(TexAnimation(file))
                except Exception as e:
                    print(f"Warning: Failed to read texture animation {anim}. Error: {e}")
                    self.animation_count = len(self.animations)
                    break

    def write(self, file):
        # Writes polygon and vertex counts as 2 bytes
        file.write(struct.pack("<H", self.polygon_count))
        file.write(struct.pack("<H", self.vertex_count))

        for polygon in self.polygons:
            polygon.write(file)
        for vertex in self.vertices:
            vertex.write(file)
            
        # Writes the count of texture animations as 4 bytes
        file.write(struct.pack("<l", self.animation_count))

        # Writes all texture animations
        for anim in self.animations:
            anim.write(file)

    def as_dict(self):
        dic = { "polygon_count": self.polygon_count,
                "vertex_count": self.vertex_count,
                "polygons": self.polygons,
                "vertices": self.vertices,
                "animation_count": self.animation_count,
                "animations": self.animations,
        }
        return dic

class PRM:
    """
    Similar to Mesh, reads, stores and writes PRM files
    """
    def __init__(self, file=None):
        self.polygon_count = 0
        self.vertex_count = 0

        self.polygons = []
        self.vertices = []

        if file:
            self.read(file)

    def __repr__(self):
        return "PRM"

    def read(self, file):
        self.polygon_count = struct.unpack("<H", file.read(2))[0]
        self.vertex_count = struct.unpack("<H", file.read(2))[0]

        for polygon in range(self.polygon_count):
            self.polygons.append(Polygon(file))

        for vertex in range(self.vertex_count):
            self.vertices.append(Vertex(file))

    def write(self, file):
        # Writes amount of polygons/vertices and the structures themselves
        file.write(struct.pack("<H", self.polygon_count))
        file.write(struct.pack("<H", self.vertex_count))

        for polygon in self.polygons:
            polygon.write(file)
        for vertex in self.vertices:
            vertex.write(file)

    def as_dict(self):
        dic = { "polygon_count": self.polygon_count,
                "vertex_count": self.vertex_count,
                "polygons": self.polygons,
                "vertices": self.vertices
        }
        return dic


class Mesh:
    """
    Reads the Meshes found in .w files from an opened file
    These are different from PRM meshes since they also contain
    bounding boxes.
    """
    def __init__(self, file=None, w=None):
        self.w = w                      # World it belongs to

        self.bound_ball_center = None   # Vector
        self.bound_ball_radius = None   # rvfloat

        self.bbox = None                # BoundingBox

        self.polygon_count = None       # rvlong
        self.vertex_count = None        # rvlong

        self.polygons = []              # Sequence of Polygon objects
        self.vertices = []              # Sequence of Vertex objects

        if file:
            self.read(file)

    def __repr__(self):
        return "Mesh"

    def from_prm(self, prm):
        self.polygon_count = prm.polygon_count
        self.vertex_count = prm.vertex_count
        self.polygons = prm.polygons
        self.vertices = prm.vertices

    def read(self, file):
        # Reads bounding "ball" center and the radius
        self.bound_ball_center = Vector(file)
        self.bound_ball_radius = struct.unpack("<f", file.read(4))[0]
        self.bbox = BoundingBox(file)

        # Reads amount of polygons/vertices and the structures themselves
        self.polygon_count = struct.unpack("<H", file.read(2))[0]
        self.vertex_count = struct.unpack("<H", file.read(2))[0]

        # Also give the polygon a reference to w so it can report if env is on
        for polygon in range(self.polygon_count):
            self.polygons.append(Polygon(file, self.w))

        for vertex in range(self.vertex_count):
            self.vertices.append(Vertex(file))

    def write(self, file):
        # Writes bounding "ball" center and the radius and then the bounding box
        self.bound_ball_center.write(file)
        file.write(struct.pack("<f", self.bound_ball_radius))
        self.bbox.write(file)

        file.write(struct.pack("<H", self.polygon_count))
        file.write(struct.pack("<H", self.vertex_count))

        # Also give the polygon a reference to w so it can write the env bit
        for polygon in self.polygons:
            polygon.write(file)
        for vertex in self.vertices:
            vertex.write(file)

    def as_dict(self):
        dic = { "bound_ball_center": self.bound_ball_center,
                "bound_ball_radius": self.bound_ball_radius,
                "bbox": self.bbox,
                "polygon_count": self.polygon_count,
                "vertex_count": self.vertex_count,
                "polygons": self.polygons,
                "vertices": self.vertices,
        }
        return dic


class BoundingBox:
    """
    Reads and stores bounding boxes found in .w meshes
    They are probably used for culling optimization, similar to BigCube
    """
    def __init__(self, file=None, data=None):
        # Lower and higher boundaries for each axis
        if data is None:
            self.xlo = 0
            self.xhi = 0
            self.ylo = 0
            self.yhi = 0
            self.zlo = 0
            self.zhi = 0
        else:
            self.xlo, self.xhi, self.ylo, self.yhi, self.zlo, self.zhi = data

        if file:
            self.read(file)

    def __repr__(self):
        return "BoundingBox"

    def read(self, file):
        # Reads boundaries
        self.xlo, self.xhi = struct.unpack("<ff", file.read(8))
        self.ylo, self.yhi = struct.unpack("<ff", file.read(8))
        self.zlo, self.zhi = struct.unpack("<ff", file.read(8))

    def write(self, file):
        # Writes all boundaries
        file.write(struct.pack("<6f", self.xlo, self.xhi, self.ylo,
                        self.yhi, self.zlo, self.zhi))

    def as_dict(self):
        dic = { "xlo": self.xlo,
                "xhi": self.xhi,
                "ylo": self.ylo,
                "yhi": self.yhi,
                "zlo": self.zlo,
                "zhi": self.zhi
        }
        return dic


class Vector:
    """
    A very simple vector class
    """
    def __init__(self, file=None, data=None):
        if data:
            self.data = [data[0], data[1], data[2]]
        else:
            self.data = [0, 0, 0]

        if file:
            self.read(file)

    def read(self, file):
        # Reads the coordinates
        self.data = [c for c in struct.unpack("<3f", file.read(12))]

    def write(self, file):
        # Writes all coordinates
        file.write(struct.pack("<3f", *self.data))

    def get_distance_to(self, v):
        return sqrt((self.x - v.x)**2 + (self.y - v.y)**2 + (self.z - v.z)**2)

    def scalar(self, v):
        """ Returns the dot/scalar product with v """
        if len(v.data) != len(self.data):
            print("RVSTRUCT ERROR: Vectors are of different lengths.")
            return None
        return sum([v[x] * self[x] for x in range(len(self.data))])

    dot = scalar

    def cross(self, v):
        """ Returns the cross product with v """
        s1, s2, s3 = (
            self[1] * v[2] - self[2] * v[1],
            self[2] * v[0] - self[0] * v[2],
            self[0] * v[1] - self[1] * v[0]
        )
        return Vector(data=(s1, s2, s3))

    def scale(self, a):
        return Vector(data=(self.x * a, self.y * a, self.z * a))

    def magnitude(self):
        return sqrt(sum([self[i] * self[i] for i in range(len(self))]))

    def normalize(self):
        mag = self.magnitude()
        if mag == 0:
            return self
        for i in range(len(self)):
            self[i] /= mag
        return self

    def as_dict(self):
        dic = {"x": self.x,
               "y": self.y,
               "z": self.z
               }
        return dic

    def __add__(self, v):
        return Vector(data=(self[0] + v[0], self[1] + v[1], self[2] + v[2]))

    def __sub__(self, v):
        return Vector(data=(self[0] - v[0], self[1] - v[1], self[2] - v[2]))

    def __truediv__(self, a):
        return Vector(data=(self.x / a, self.y / a, self.z / a))

    def __mul__(self, a):
        return Vector(data=(self.x * a, self.y * a, self.z * a))

    __rmul__ = __mul__

    def __iter__(self):
        for elem in self.data:
            yield elem

    def __getitem__(self, i):
        return self.data[i]

    def __repr__(self):
        return "Vector"

    def __len__(self):
        return len(self.data)

    def __setitem__(self, i, value):
        self.data[i] = value

    @property
    def x(self):
        return self[0]
    @property
    def y(self):
        return self[1]
    @property
    def z(self):
        return self[2]

class Matrix:
    """
    A class for matrices mainly used for orientation and theoretically scale.
    If the matrix is bigger than 3x3, it will be truncated on export.
    """
    def __init__(self, file=None, data=None):
        self.data = [(1, 0, 0), (0, 1, 0), (0, 0, 1)]

        if file:
            self.read(file)
        elif data:
            self.data = data

    def __repr__(self):
        return "Matrix"

    def read(self, file):
        # Reads the matrix line by line
        self.data[0] = struct.unpack("<3f", file.read(12))
        self.data[1] = struct.unpack("<3f", file.read(12))
        self.data[2] = struct.unpack("<3f", file.read(12))

    def write(self, file):
        # Writes the matrix line by line (only the firs three columns and rows)
        file.write(struct.pack("<3f", *self.data[:3][0]))
        file.write(struct.pack("<3f", *self.data[:3][1]))
        file.write(struct.pack("<3f", *self.data[:3][2]))

    def as_dict(self):
        dic = {"(0, 0)": self.data[0][0],
               "(0, 1)": self.data[0][1],
               "(0, 2)": self.data[0][2],
               "(1, 0)": self.data[1][0],
               "(1, 1)": self.data[1][1],
               "(1, 2)": self.data[1][2],
               "(2, 0)": self.data[2][0],
               "(2, 1)": self.data[2][1],
               "(2, 2)": self.data[2][2],
        }
        return dic

    def __iter__(self):
        for elem in self.data:
            yield elem

    def __getitem__(self, i):
        return self.data[i]

    def __setitem__(self, i, value):
        self.data[i] = value


class Polygon:
    """
    Reads a Polygon structure and stores it.
    """
    def __init__(self, file=None, w=None):
        self.w = w                  # World it belongs to

        self.type = 0               # rvshort
        self.texture = 0            # rvshort

        self.vertex_indices = []    # 4 rvshorts
        self.colors = []            # 4 unsigned rvlongs

        self.uv = []                # UV structures (4)

        if file:
            self.read(file)

    def __repr__(self):
        return "Polygon"

    def read(self, file):
        # Reads the type bitfield and the texture index
        self.type = struct.unpack("<h", file.read(2))[0]
        self.texture = struct.unpack("<h", file.read(2))[0]

        # Reads indices of the polygon's vertices and their vertex colors
        self.vertex_indices = struct.unpack("<4H", file.read(8))
        self.colors = [
            Color(file=file, alpha=True),
            Color(file=file, alpha=True), Color(file=file, alpha=True),
            Color(file=file, alpha=True)
        ]
        # Reads the UV mapping
        for x in range(4):
            self.uv.append(UV(file))

        # Tells the .w if bit 11 (environment map) is enabled for this
        if self.w and self.type & 2048:
                self.w.env_count += 1

    def write(self, file):
        # Writes the type bitfield and the texture index
        file.write(struct.pack("<h", self.type))
        file.write(struct.pack("<h", self.texture))

        # Writes indices of the polygon's vertices and their vertex colors
        for ind in self.vertex_indices:
            file.write(struct.pack("<h", ind))
        for col in self.colors:
            col.write(file)
            # file.write(struct.pack("<L", col))

        # Writes the UV coordinates
        for uv in self.uv:
            uv.write(file)

    def as_dict(self):
        dic = { "type": self.type,
                "texture": self.texture,
                "vertex_indices": self.vertex_indices,
                "colors": self.colors,
                "uv": self.uv
        }
        return dic


class Vertex:
    """
    Reads a Polygon structure and stores it
    """
    def __init__(self, file=None):
        self.position = None    # Vector
        self.normal = None      # Vector (normalized, length 1)

        if file:
            self.read(file)

    def __repr__(self):
        return "Vertex"

    def read(self, file):
        # Stores position and normal as a vector
        self.position = Vector(file)
        self.normal = Vector(file)

    def write(self, file):
        # Writes position and normal as a vector
        self.position.write(file)
        self.normal.write(file)

    def as_dict(self):
        dic = {"position": self.position.as_dict(),
               "normal": self.normal.as_dict()
               }
        return dic


class UV:
    """
    Reads UV-map structure and stores it
    """
    def __init__(self, file=None, uv=None):
        if uv:
            self.u, self.v = uv
        else:
            self.u = 0.0     # rvfloat
            self.v = 0.0     # rvfloat

        if file:
            self.read(file)

    def __repr__(self):
        return str(self.as_dict())

    def read(self, file):
        # Reads the uv coordinates
        self.u = struct.unpack("<f", file.read(4))[0]
        self.v = struct.unpack("<f", file.read(4))[0]

    def write(self, file):
        # Writes the uv coordinates
        file.write(struct.pack("<f", self.u))
        file.write(struct.pack("<f", self.v))

    def as_dict(self):
        dic = {"u": self.u,
               "v": self.v
               }
        return dic

    def from_dict(self, dic):
        self.u = dic["u"]
        self.v = dic["v"]


class BigCube:
    """
    Reads a BigCube structure and stores it
    BigCubes are used for in-game optimization (culling)
    """
    def __init__(self, file=None):
        self.center = None      # center/position of the cube, Vector
        self.size = 0           # rvfloat, size of the cube

        self.mesh_count = 0     # rvlong, amount of meshes
        self.mesh_indices = []  # indices of meshes that belong to the cube

        if file:
            self.read(file)

    def __repr__(self):
        return "BigCube"

    def read(self, file):
        # Reads center and size of the cube
        self.center = Vector(file)
        self.size = struct.unpack("<f", file.read(4))[0]

        # Reads amount of meshes and then the indices of the meshes
        self.mesh_count = struct.unpack("<l", file.read(4))[0]
        for mesh in range(self.mesh_count):
            self.mesh_indices.append(struct.unpack("<l", file.read(4))[0])

    def write(self, file):
        # Writes center and size of the cube
        self.center.write(file)
        file.write(struct.pack("<f", self.size))

        # Writes amount of meshes and then the indices of the meshes
        file.write(struct.pack("<l", self.mesh_count))
        for mesh in self.mesh_indices:
            file.write(struct.pack("<l", mesh))

    def as_dict(self):
        dic = { "center": self.center.as_dict(),
                "size": self.size,
                "mesh_count": self.mesh_count,
                "mesh_indices": self.mesh_indices,
        }
        return dic


class TexAnimation:
    """
    Reads and stores a texture animation of .w and .m files.
    """
    def __init__(self, file=None):
        self.frame_count = 0    # rvlong, amount of frames
        self.frames = []        # Frame objects

        if file:
            self.read(file)

    def __repr__(self):
        return "TexAnimation"

    def read(self, file):
        # Reads the amount of frames
        self.frame_count = struct.unpack("<L", file.read(4))[0]

        # Reads the frames themselves
        for frame in range(self.frame_count):
            self.frames.append(Frame(file))

    def write(self, file):
        # Writes the amount of frames
        file.write(struct.pack("<L", self.frame_count))

        # Writes the frames
        for frame in self.frames[:self.frame_count]:
            frame.write(file)

    def as_dict(self):
        dic = { "frame_count": self.frame_count,
                "frames": self.frames
        }
        return dic

    def from_dict(self, dic):
        self.frame_count = dic["frame_count"]
        for framedic in dic["frames"]:
            frame = Frame()
            frame.from_dict(framedic)
            self.frames.append(frame)


class Frame:
    """
    Reads and stores exactly one texture animation frame
    """
    def __init__(self, file=None):
        self.texture = 0                    # texture id of the animated tex
        self.delay = 0                      # delay in milliseconds
        self.uv = [
            UV(uv=(0.0, 0.0)),
            UV(uv=(1.0, 0.0)),
            UV(uv=(1.0, 1.0)),
            UV(uv=(0.0, 1.0)),
        ]

        if file:
            self.read(file)

    def __repr__(self):
        return str(self.as_dict())

    def __str__(self):
        return str(self.as_dict())

    def read(self, file):
        # Reads the texture id
        self.texture = struct.unpack("<l", file.read(4))[0]
        # Reads the delay
        self.delay = struct.unpack("<f", file.read(4))[0]

        # Reads the UV coordinates for this frame
        for uv in range(4):
            self.uv[uv] = UV(file)

    def write(self, file):
        # Writes the texture id
        file.write(struct.pack("<l", self.texture))
        # Writes the delay
        file.write(struct.pack("<f", self.delay))

        # Writes the UV coordinates for this frame
        for uv in self.uv[:4]:
            uv.write(file)

    def as_dict(self):
        dic = { "texture": self.texture,
                "delay": self.delay,
                "uv": [uv.as_dict() for uv in self.uv]
        }
        return dic

    def from_dict(self, dic):
        self.texture = dic["texture"]
        self.delay = dic["delay"]
        uvs = []
        for x in range(0, 4):
            uvdict = dic["uv"][x]
            uv = UV()
            uv.from_dict(uvdict)
            uvs.append(uv)
        self.uv = uvs


class Color:
    """
    Stores a color with optional alpha (RGB).
    """
    def __init__(self, file=None, color=(0, 0, 0), alpha=False):
        self.color = color          # RGB color
        self.alpha = alpha          # False or int from 0 to 255

        if file:
            self.read(file)

    def read(self, file):
        cols = struct.unpack("<BBB", file.read(3))
        self.color = (cols[2], cols[1], cols[0])
        # Reads alpha only when alpha == True
        if self.alpha:
            self.alpha = 255 - struct.unpack("<B", file.read(1))[0]

    def write(self, file):
        file.write(struct.pack("<3B", self.color[2],
                               self.color[1], self.color[0]))
        # Writes only if alpha is specified
        if self.alpha is not False and self.alpha is not None:
            file.write(struct.pack("<B", 255 - self.alpha))

    def as_dict(self):
        dic = { "r": self.color[0],
                "g": self.color[1],
                "b": self.color[2],
                "alpha": self.alpha
        }
        return dic


    def __repr__(self):
        return "Color"

        def __str__(self):
            return "Color ({}, {}, {}, {})".format(*self.color, self.alpha)


class Instances:
    """
    Reads and writes a list of instance objects (takes a .fin file).
    """
    def __init__(self, file=None):
        self.instance_count = 0          # number of instance objects
        self.instances = []              # list of Instance objects

        if file:
            self.read(file)

    def __repr__(self):
        return "Instances"

    def read(self, file):
        # Reads the specified amount of instances and adds it to the list
        self.instance_count = struct.unpack("<l", file.read(4))[0]
        for instance in range(self.instance_count):
            self.instances.append(Instance(file))

    def write(self, file):
        # Writes the amount of instances
        file.write(struct.pack("<l", self.instance_count))
        # Writes all instances
        for instance in self.instances:
            instance.write(file)

    def as_dict(self):
        dic = { "instance_count": self.instance_count,
                "instances": self.instances
        }
        return dic


class Instance:
    """
    Reads and writes properties of an instanced object found in .fin files.
    """
    def __init__(self, file=None):
        self.name = ""                            # first 8 letters of file name
        self.color = (0, 0, 0)                    # model % RGB color
        self.env_color = Color(color=[0, 0, 0], alpha=True) # envMap color
        self.priority = 0                         # priority for multiplayer
        self.flag = 0                             # flag with properties
        self.lod_bias = 1024                      # when to load hq-meshes
        self.position = Vector(data=(0, 0, 0))    # position of the PRM
        self.or_matrix = Matrix(data=((0, 0, 0),
                                      (0, 0, 0),
                                      (0, 0, 0))) # orientation of the PRM

        if file:
            self.read(file)

    def __repr__(self):
        return "Instance"

    def read(self, file):
        # Reads the file name and cleans it up (remove whitespace and .prm)
        self.name = struct.unpack("<9s", file.read(9))[0]
        self.name = str(self.name, encoding='ascii').split('\x00', 1)[0]
        # Reads the model color and the envMap color
        self.color = struct.unpack("<3b", file.read(3))
        self.env_color = Color(file, alpha=True)
        # Reads priority and properties flag with two padded bytes
        self.priority, self.flag = struct.unpack('<BBxx', file.read(4))
        self.lod_bias = struct.unpack("<f", file.read(4))[0]
        self.position = Vector(file)
        self.or_matrix = Matrix(file)

    def write(self, file):
        # Writes the first 8 letters of the prm file name
        name = str.encode(self.name)
        file.write(struct.pack("9s", name))
        file.write(struct.pack("<3b", *self.color))
        self.env_color.write(file)
        # Writes priority and properties flag with two padded bytes
        file.write(struct.pack('<BBxx', self.priority, self.flag))
        file.write(struct.pack('<f', self.lod_bias))
        self.position.write(file)
        self.or_matrix.write(file)

    def as_dict(self):
        dic = { "name": self.name,
                "color": self.color,
                "env_color": self.env_color,
                "priority": self.priority,
                "flag": self.flag,
                "lod_bias": self.lod_bias,
                "position": self.position,
                "or_matrix": self.or_matrix
        }
        return dic


class PosNodes:
    """
    Position nodes level file (.pan)
    """
    def __init__(self, file=None):
        self.num_nodes = 0
        self.start_node = 0
        self.total_dist = 0
        self.nodes = []
        self.trailing_data = b""

        if file:
            self.read(file)

    def read(self, file):
        header = file.read(12)
        if len(header) != 12:
            raise EOFError("Incomplete position nodes header")
        self.num_nodes, self.start_node, self.total_dist = struct.unpack("<llf", header)
        self.nodes = [PosNode(file) for n in range(self.num_nodes)]
        self.trailing_data = file.read()

    def write(self, file):
        self.num_nodes = len(self.nodes)
        file.write(struct.pack("<llf", int(self.num_nodes), int(self.start_node), float(self.total_dist)))
        for node in self.nodes:
            node.write(file)

    def as_dict(self):
        dic = { "num_nodes": self.num_nodes,
                "start_node": self.start_node,
                "total_dist": self.total_dist,
                "nodes": self.nodes
        }
        return dic

    def __repr__(self):
        return "PosNodes"

class PosNode:
    """
    Single node of PosNodes file.
    """
    def __init__(self, file=None):
        self.position = Vector()
        self.distance = 0
        self.next = [-1, -1, -1, -1]
        self.prev = [-1, -1, -1, -1]

        if file:
            self.read(file)

    def read(self, file):
        # Reads position
        raw = file.read(48)
        if len(raw) != 48:
            raise EOFError("Incomplete position node record")

        stream = io.BytesIO(raw)
        self.position = Vector(stream)

        # Reads distance to finish line
        self.distance = struct.unpack("<f", stream.read(4))[0]

        # Reads previous connections
        for x in range(4):
            self.prev[x] = struct.unpack("<l", stream.read(4))[0]

        # Reads upcoming connections
        for x in range(4):
            self.next[x] = struct.unpack("<l", stream.read(4))[0]

    def write(self, file):
        self.position.write(file)
        file.write(struct.pack("<f", float(self.distance)))
        for value in self.prev[:4]:
            file.write(struct.pack("<l", int(value)))
        for value in self.next[:4]:
            file.write(struct.pack("<l", int(value)))

    def as_dict(self):
        dic = { "position": self.position,
                "distance": self.distance,
                "next": self.next,
                "previous": self.prev,
        }
        return dic

    def __repr__(self):
        return "PosNode"


class AiNodes:
    """
    AI nodes level file (.fan)

    Supported layouts:
    - 16-byte header: <4H2f + 76-byte node records
    - 12-byte header: <4Hf  + 76-byte node records

    Export always writes the modern 16-byte header.
    """

    HEADER = "<4H2f"
    SHORT_HEADER = "<4Hf"

    MAX_REASONABLE_NODES = 10000

    def __init__(self, file=None):
        self.num_nodes = 0
        self.start_node = 0
        self.end_node = 0
        self.header_flags = 0
        self.start_factor = 0.5

        self.header_total_dist = 0.0
        self.total_dist = 0.0
        self.total_dist_location = "header"

        self.has_extended_header = True
        self.has_short_header = False
        self.trailing_data = b""
        self.nodes = []
        self.node_record_layout = "track_last"

        if file:
            self.read(file)

    def __repr__(self):
        return "AiNodes"

    def _decode_nodes(self, data, offset, count, record_layout="track_last"):
        nodes = []
        record_size = AiNode.RECORD_SIZE

        for index in range(count):
            node_offset = offset + index * record_size
            raw = data[node_offset:node_offset + record_size]

            if len(raw) != record_size:
                raise EOFError("Incomplete AI node record")

            node = AiNode()
            node.read(io.BytesIO(raw), record_layout=record_layout)
            node.record_layout = record_layout
            node.raw_record = raw
            nodes.append(node)

        return nodes

    def _read_nodes(self, data, offset, count):
        self.nodes = self._decode_nodes(data, offset, count)

    @staticmethod
    def _finite_number(value):
        return isinstance(value, (int, float)) and value == value and value not in (float("inf"), float("-inf"))

    @classmethod
    def _score_nodes(cls, nodes, count):
        """
        Score a possible .fan layout by checking fields that become very noisy
        when records are shifted by the wrong header size.
        """
        if not nodes:
            return 0

        score = 0
        distances = []

        for node in nodes:
            for ratio in (node.racing_ratio, node.overtake_ratio):
                if cls._finite_number(ratio) and 0.0 <= float(ratio) <= 1.0:
                    score += 3
                else:
                    score -= 8

            for speed in (node.green_speed, node.red_speed, node.racing_speed, node.center_speed):
                if 0 <= int(speed) <= 255:
                    score += 2
                else:
                    score -= 6

            for connection in node.connections[:4]:
                if int(connection) == -1 or 0 <= int(connection) < count:
                    score += 2
                else:
                    score -= 5

            coords = list(node.left_pos.data) + list(node.right_pos.data)
            if all(cls._finite_number(coord) and abs(float(coord)) < 1000000.0 for coord in coords):
                score += 4
            else:
                score -= 20

            width = node.left_pos.get_distance_to(node.right_pos)
            if cls._finite_number(width) and 0.01 <= float(width) <= 10000.0:
                score += 4
            else:
                score -= 8

            if cls._finite_number(node.track_dist) and 0.0 <= float(node.track_dist) < 1000000000.0:
                score += 2
                distances.append(float(node.track_dist))
            else:
                score -= 6

        if len(distances) > 1:
            increasing_pairs = sum(
                1 for previous, current in zip(distances, distances[1:])
                if current + 0.001 >= previous
            )
            score += min(20, increasing_pairs)

            if max(distances) - min(distances) > 1.0:
                score += 6
            else:
                score -= 4

        return score

    def _apply_trailing_total_dist(self):
        if len(self.trailing_data) >= 4:
            try:
                self.total_dist = struct.unpack_from("<f", self.trailing_data, 0)[0]
                self.total_dist_location = "trailing"
                return
            except Exception:
                pass

        if self.header_total_dist:
            self.total_dist = self.header_total_dist
            self.total_dist_location = "header"
        else:
            self.total_dist = max((node.track_dist for node in self.nodes), default=0.0)
            self.total_dist_location = "none"

    def read(self, file):
        data = file.read()
        data_len = len(data)

        self.nodes = []
        self.trailing_data = b""
        self.node_record_layout = "track_last"

        record_size = struct.calcsize(AiNode.RECORD)
        header_size = struct.calcsize(self.HEADER)
        short_header_size = struct.calcsize(self.SHORT_HEADER)

        modern_fits = False
        short_fits = False
        modern_count = -1
        short_count = -1
        modern_size = 0
        short_size = 0

        if data_len >= header_size:
            modern_count = struct.unpack_from("<H", data, 0)[0]
            modern_size = header_size + modern_count * record_size
            modern_fits = (
                0 <= modern_count <= self.MAX_REASONABLE_NODES
                and data_len >= modern_size
            )

        if data_len >= short_header_size:
            short_count = struct.unpack_from("<H", data, 0)[0]
            short_size = short_header_size + short_count * record_size
            short_fits = (
                0 <= short_count <= self.MAX_REASONABLE_NODES
                and data_len >= short_size
            )

        if not modern_fits and not short_fits:
            raise EOFError("Incomplete AI nodes header")

        candidates = []

        if modern_fits:
            values = struct.unpack_from(self.HEADER, data, 0)
            for record_layout in AiNode.RECORD_LAYOUTS:
                try:
                    nodes = self._decode_nodes(data, header_size, modern_count, record_layout)
                except EOFError:
                    nodes = []
                candidates.append({
                    "layout": "modern",
                    "record_layout": record_layout,
                    "values": values,
                    "nodes": nodes,
                    "size": modern_size,
                    "score": self._score_nodes(nodes, modern_count),
                })

        if short_fits:
            values = struct.unpack_from(self.SHORT_HEADER, data, 0)
            for record_layout in AiNode.RECORD_LAYOUTS:
                try:
                    nodes = self._decode_nodes(data, short_header_size, short_count, record_layout)
                except EOFError:
                    nodes = []
                candidates.append({
                    "layout": "short",
                    "record_layout": record_layout,
                    "values": values,
                    "nodes": nodes,
                    "size": short_size,
                    "score": self._score_nodes(nodes, short_count),
                })

        # Classic stock files can be 12-byte header + records + 4 trailing bytes,
        # which has the exact same length as the modern 16-byte header layout.
        # Field plausibility is a stronger signal than byte consumption there.
        candidate = max(
            candidates,
            key=lambda item: (item["score"], -abs(data_len - item["size"])),
        )

        self.node_record_layout = candidate["record_layout"]

        if candidate["layout"] == "modern":
            (
                self.num_nodes,
                self.start_node,
                self.end_node,
                self.header_flags,
                self.start_factor,
                self.header_total_dist,
            ) = candidate["values"]

            self.has_extended_header = True
            self.has_short_header = False
        else:
            (
                self.num_nodes,
                self.start_node,
                self.end_node,
                self.header_flags,
                self.start_factor,
            ) = candidate["values"]

            self.header_total_dist = 0.0
            self.has_extended_header = True
            self.has_short_header = True

        self.nodes = candidate["nodes"]
        self.trailing_data = data[candidate["size"]:]
        self._apply_trailing_total_dist()

    def write(self, file):
        self.num_nodes = len(self.nodes)

        header_total = (
            float(self.total_dist)
            if self.total_dist_location == "header"
            else float(self.header_total_dist)
        )

        file.write(struct.pack(
            self.HEADER,
            int(self.num_nodes),
            int(self.start_node),
            int(self.end_node),
            int(self.header_flags),
            float(self.start_factor),
            float(header_total),
        ))

        for node in self.nodes:
            node.write(file, record_layout=self.node_record_layout)

        if self.total_dist_location == "trailing":
            file.write(struct.pack("<f", float(self.total_dist)))

    def as_dict(self):
        return {
            "num_nodes": self.num_nodes,
            "start_node": self.start_node,
            "end_node": self.end_node,
            "header_flags": self.header_flags,
            "start_factor": self.start_factor,
            "header_total_dist": self.header_total_dist,
            "total_dist": self.total_dist,
            "total_dist_location": self.total_dist_location,
            "has_extended_header": self.has_extended_header,
            "has_short_header": self.has_short_header,
            "nodes": self.nodes,
            "trailing_data": self.trailing_data,
        }

    def __repr__(self):
        return "AiNodes"


class AiNode:
    """
    Single AI segment from an .fan file.

    Known/high-confidence fields:
    - left_pos / right_pos are the green and red side nodes.
    - connections stores the four signed link slots as authored by RVGL.
    - track_dist stores the per-segment track distance value.

    The two ratio fields are lateral positions between green and red nodes:
    they visualize the racing and overtaking lines.
    """
    RECORD_TRACK_LAST = "<f8i3fi3fi2f"
    RECORD_TRACK_FIRST = "<2f8i3fi3fif"
    RECORD = RECORD_TRACK_LAST
    RECORD_SIZE = struct.calcsize(RECORD_TRACK_LAST)
    RECORD_LAYOUTS = ("track_last", "track_first")

    def __init__(self, file=None):
        self.raw_record = b""
        self.record_layout = "track_last"
        self.racing_ratio = 0.5
        self.priority = 0
        self.green_speed = 30
        self.red_speed = 30
        self.connections = [-1, -1, -1, -1]
        self.racing_speed = 30
        self.left_pos = Vector()
        self.center_speed = 30
        self.right_pos = Vector()
        self.flags = 0
        self.property_type = 0
        self.start_node = False
        self.left_wall_flags = 0
        self.right_wall_flags = 0
        self.overtake_ratio = 0.5
        self.track_dist = 0.0

        if file:
            self.read(file)

    def _sync_flags(self):
        self.flags = (
            (int(self.flags) & ~0xFFFF01FF)
            | (int(self.property_type) & 0xFF)
            | (0x100 if self.start_node else 0)
            | ((int(self.left_wall_flags) & 0xFF) << 16)
            | ((int(self.right_wall_flags) & 0xFF) << 24)
        )

    def read(self, file, record_layout="track_last"):
        record = file.read(self.RECORD_SIZE)
        if len(record) != self.RECORD_SIZE:
            raise EOFError("Incomplete AI node record")
        self.raw_record = record
        self.record_layout = record_layout

        if record_layout == "track_first":
            values = struct.unpack(self.RECORD_TRACK_FIRST, record)
            self.track_dist = values[0]
            self.racing_ratio = values[1]
            self.priority = values[2]
            self.green_speed = values[3]
            self.red_speed = values[4]
            self.connections = list(values[5:9])
            self.racing_speed = values[9]
            self.left_pos = Vector(data=values[10:13])
            self.center_speed = values[13]
            self.right_pos = Vector(data=values[14:17])
            self.flags = values[17]
            self.overtake_ratio = values[18]
        else:
            values = struct.unpack(self.RECORD_TRACK_LAST, record)
            self.racing_ratio = values[0]
            self.priority = values[1]
            self.green_speed = values[2]
            self.red_speed = values[3]
            self.connections = list(values[4:8])
            self.racing_speed = values[8]
            self.left_pos = Vector(data=values[9:12])
            self.center_speed = values[12]
            self.right_pos = Vector(data=values[13:16])
            self.flags = values[16]
            self.overtake_ratio = values[17]
            self.track_dist = values[18]

        self.property_type = self.flags & 0xFF
        self.start_node = bool(self.flags & 0x100)
        self.left_wall_flags = (self.flags >> 16) & 0xFF
        self.right_wall_flags = (self.flags >> 24) & 0xFF

    def write(self, file, record_layout="track_last"):
        self._sync_flags()
        if record_layout == "track_first":
            file.write(struct.pack(
                self.RECORD_TRACK_FIRST,
                float(self.track_dist),
                float(self.racing_ratio),
                int(self.priority),
                int(self.green_speed),
                int(self.red_speed),
                *(int(c) for c in self.connections[:4]),
                int(self.racing_speed),
                *self.left_pos.data,
                int(self.center_speed),
                *self.right_pos.data,
                int(self.flags),
                float(self.overtake_ratio),
            ))
        else:
            file.write(struct.pack(
                self.RECORD_TRACK_LAST,
                float(self.racing_ratio),
                int(self.priority),
                int(self.green_speed),
                int(self.red_speed),
                *(int(c) for c in self.connections[:4]),
                int(self.racing_speed),
                *self.left_pos.data,
                int(self.center_speed),
                *self.right_pos.data,
                int(self.flags),
                float(self.overtake_ratio),
                float(self.track_dist),
            ))

    def as_dict(self):
        return {
            "racing_ratio": self.racing_ratio,
            "priority": self.priority,
            "green_speed": self.green_speed,
            "red_speed": self.red_speed,
            "connections": self.connections,
            "racing_speed": self.racing_speed,
            "left_pos": self.left_pos,
            "center_speed": self.center_speed,
            "right_pos": self.right_pos,
            "flags": self.flags,
            "property_type": self.property_type,
            "start_node": self.start_node,
            "left_wall_flags": self.left_wall_flags,
            "right_wall_flags": self.right_wall_flags,
            "overtake_ratio": self.overtake_ratio,
            "track_dist": self.track_dist,
            "raw_record": self.raw_record,
            "record_layout": self.record_layout,
        }

    def __repr__(self):
        return "AiNode"


class NCP:
    def __init__(self, file=None):
        self.polyhedron_count = 0
        self.polyhedra = []

        if not file:
            self.lookup_grid = LookupGrid()
        else:
            self.lookup_grid = None
            self.read(file)

    def read(self, file):
        # Takes note of file start and end
        file_start = file.tell()
        file.seek(0, os.SEEK_END)
        file_end = file.tell()
        file.seek(file_start, os.SEEK_SET)

        # Reads ncp information
        self.polyhedron_count = struct.unpack("<H", file.read(2))[0]
        self.polyhedra = [Polyhedron(file) for x in range(self.polyhedron_count)]

        # If file has collision grid info
        if file.tell() < file_end:
            self.lookup_grid = LookupGrid(file)
        else:
            self.lookup_grid = None

    def write(self, file):
        # Writes the polyhedron count
        file.write(struct.pack("<H", self.polyhedron_count))

        # Writes all polyhedra
        for p in range(self.polyhedron_count):
            self.polyhedra[p].write(file)

        if self.lookup_grid:
            self.lookup_grid.write(file)

    def generate_lookup_grid(self, grid_size=None):
        from bisect import bisect_left, bisect_right

        grid = LookupGrid()
        if grid_size is None:
            grid.size = 1024
        else:
            grid.size = grid_size

        bbox = BoundingBox(data=(
            min([poly.bbox.xlo for poly in self.polyhedra]),
            max([poly.bbox.xhi for poly in self.polyhedra]),
            0,
            0,
            min([poly.bbox.zlo for poly in self.polyhedra]),
            max([poly.bbox.zhi for poly in self.polyhedra]))
        )

        grid.xsize = ceil((bbox.xhi - bbox.xlo) / grid.size)
        grid.zsize = ceil((bbox.zhi - bbox.zlo) / grid.size)

        grid.x0 = (bbox.xlo + bbox.xhi - grid.xsize * grid.size) / 2
        grid.z0 = (bbox.zlo + bbox.zhi - grid.zsize * grid.size) / 2

        # Visit only the cells each face overlaps. Keep the 150-unit padding,
        # strict bounds and face order of the original per-cell scan.
        xlo = [grid.x0 + x * grid.size - 150 for x in range(grid.xsize)]
        xhi = [grid.x0 + (x + 1) * grid.size + 150 for x in range(grid.xsize)]
        zlo = [grid.z0 + z * grid.size - 150 for z in range(grid.zsize)]
        zhi = [grid.z0 + (z + 1) * grid.size + 150 for z in range(grid.zsize)]
        grid.lists = [LookupList() for _ in range(grid.xsize * grid.zsize)]
        for i, poly in enumerate(self.polyhedra):
            box = poly.bbox
            xs = range(bisect_right(xhi, box.xlo), bisect_left(xlo, box.xhi))
            for z in range(bisect_right(zhi, box.zlo), bisect_left(zlo, box.zhi)):
                for x in xs:
                    grid.lists[z * grid.xsize + x].polyhedron_idcs.append(i)

        for lookup in grid.lists:
            lookup.length = len(lookup.polyhedron_idcs)

        self.lookup_grid = grid
        return self

    def as_dict(self):
        if not self.lookup_grid:
            lookup_grid = None
        else:
            lookup_grid = self.lookup_grid.as_dict()
        dic = {"polyhedron_count": self.polyhedron_count,
               "polyhedra": [p.as_dict() for p in self.polyhedra],
               "lookup_grid": lookup_grid
               }
        return dic


class Polyhedron:
    def __init__(self, file=None):
        self.type = 0
        self.material = 0
        self.planes = []
        if not file:
            self.bbox = BoundingBox()
        if file:
            self.bbox = None
            self.read(file)

    def read(self, file):
        self.type = struct.unpack("<L", file.read(4))[0]
        self.material = struct.unpack("<L", file.read(4))[0]

        self.planes = [Plane(file) for x in range(5)]

        self.bbox = BoundingBox(file)

    def write(self, file):
        # Writes the type
        file.write(struct.pack("<L", self.type))
        # Writes the surface material
        file.write(struct.pack("<L", self.material))
        # Writes the 5 planes
        [p.write(file) for p in self.planes[:5]]
        # Writes the BBOX
        self.bbox.write(file)

    def as_dict(self):
        dic = {"type": self.type,
               "material": self.material,
               "planes": [p.as_dict() for p in self.planes],
               "bbox": self.bbox.as_dict()
               }
        return dic


class Plane:
    def __init__(self, file=None, n=None, d=None):
        if n is not None:
            self.normal = n
        else:
            self.normal = Vector()

        if d is not None:
            self.distance = d
        else:
            self.distance = 0.0

        if file:
            self.read(file)

    def contains_vertex(self, vertex, eps=0.5):
        n = self.normal
        nn = n.dot(n)
        if nn == 0:
            return False
        # distance scaled with |n|, so normalize behavior:
        signed = (n.dot(vertex) - self.distance) / (nn ** 0.5)
        return abs(signed) < eps

    def read(self, file):
        self.normal = Vector(file=file)
        self.distance = struct.unpack("<f", file.read(4))[0]

    def write(self, file):
        # Writes the normal vector
        self.normal.write(file)
        # Writes the plane distance
        file.write(struct.pack("<f", self.distance))

    def as_dict(self):
        dic = {"normal": self.normal.as_dict(),
               "distance": self.distance
               }
        return dic


class LookupGrid:
    def __init__(self, file=None):
        self.x0 = 0.0
        self.z0 = 0.0

        self.xsize = 0.0
        self.zsize = 0.0

        self.size = 0.0

        self.lists = []

        if file:
            self.read(file)

    def read(self, file):
        self.x0, self.z0 = struct.unpack("<ff", file.read(8))

        # Reads the size of the grid (stored as a float, hence casted)
        sizes = [int(s) for s in struct.unpack("<ff", file.read(8))]
        self.xsize, self.zsize = sizes

        self.size = struct.unpack("<f", file.read(4))[0]

        self.lists = [LookupList(file) for x in range(self.xsize * self.zsize)]

    def write(self, file):
        # Writes the lookup grid data
        file.write(struct.pack("<f", self.x0))
        file.write(struct.pack("<f", self.z0))
        file.write(struct.pack("<f", self.xsize))
        file.write(struct.pack("<f", self.zsize))
        file.write(struct.pack("<f", self.size))
        # Writes the lists
        for x in range(int(self.xsize) * int(self.zsize)):
            self.lists[x].write(file)

    def as_dict(self):
        dic = {"x0": self.x0,
               "z0": self.z0,
               "xsize": self.xsize,
               "zsize": self.zsize,
               "size": self.size,
               "lists": [l.as_dict() for l in self.lists]
               }
        return dic


class LookupList:
    def __init__(self, file=None):
        self.length = 0
        self.polyhedron_idcs = []

        if file:
            self.read(file)

    def read(self, file):
        self.length = struct.unpack("<L", file.read(4))[0]
        for x in range(self.length):
            self.polyhedron_idcs.append(struct.unpack("<L", file.read(4))[0])

    def write(self, file):
        file.write(struct.pack("<L", self.length))
        # Writes the polyhedron indices
        for x in range(self.length):
            file.write(struct.pack("<L", self.polyhedron_idcs[x]))

    def as_dict(self):
        dic = {"length": self.length,
               "polyhedron_idcs": self.polyhedron_idcs
        }
        return dic


class Hull:
    def __init__(self, file=None):
        self.chull_count = 0
        self.chulls = []  # ConvexHulls

        self.interior = Interior()

        if file:
            self.read(file)

    def read(self, file):
        self.chull_count = struct.unpack("<h", file.read(2))[0]
        self.chulls = [ConvexHull(file) for x in range(self.chull_count)]
        self.interior = Interior(file)

    def write(self, file):
        file.write(struct.pack("<h", self.chull_count))
        for x in range(self.chull_count):
            self.chulls[x].write(file)
        self.interior.write(file)

    def as_dict(self):
        dic = {"chull_count": self.chull_count,
               "chulls": [c.as_dict() for c in self.chulls],
               "interior": self.interior.as_dict()
        }
        return dic


class ConvexHull:
    """ ConvexHull used in .hul """
    def __init__(self, file=None):
        self.vertex_count = 0
        self.edge_count = 0
        self.face_count = 0

        self.bbox = BoundingBox()
        self.bbox_offset = Vector()

        self.vertices = []  # Vectors
        self.edges = []  # Edges
        self.faces = []  # Planes

        if file:
            self.read(file)

    def as_dict(self):
        dic = {"vertex_count": self.vertex_count,
               "edge_count": self.edge_count,
               "face_count": self.face_count,
               "bbox": self.bbox.as_dict(),
               "bbox_offset": self.bbox_offset.as_dict(),
               "vertices": [v.as_dict() for v in self.vertices],
               "edges": [e.as_dict() for e in self.edges],
               "faces": [f.as_dict() for f in self.faces],
        }
        return dic

    def read(self, file):
        self.vertex_count = struct.unpack("<h", file.read(2))[0]
        self.edge_count = struct.unpack("<h", file.read(2))[0]
        self.face_count = struct.unpack("<h", file.read(2))[0]

        self.bbox = BoundingBox(file)
        self.bbox_offset = Vector(file)

        self.vertices = [Vector(file) for x in range(self.vertex_count)]
        self.edges = [Edge(file) for x in range(self.edge_count)]
        self.faces = [Plane(file) for x in range(self.face_count)]

    def write(self, file):
        file.write(struct.pack("<h", self.vertex_count))
        file.write(struct.pack("<h", self.edge_count))
        file.write(struct.pack("<h", self.face_count))

        self.bbox.write(file)
        self.bbox_offset.write(file)

        for x in range(self.vertex_count):
            self.vertices[x].write(file)
        for x in range(self.edge_count):
            self.edges[x].write(file)
        for x in range(self.face_count):
            self.faces[x].write(file)


class Edge:
    """ Edge used in .hul """
    def __init__(self, file=None):
        self.vertices = []  # Integer indices

        if file:
            self.read(file)

    def read(self, file):
        self.vertices = [struct.unpack("<h", file.read(2))[0] for x in range(2)]

    def write(self, file):
        file.write(struct.pack("<hh", *self.vertices))

    def __getitem__(self, i):
        return self.vertices[i]

    def as_dict(self):
        dic = {"vertices": self.vertices}
        return dic


class Interior:
    """ Interior used in .hul """
    def __init__(self, file=None):
        self.sphere_count = 0
        self.spheres = []  # Spheres

        if file:
            self.read(file)

    def read(self, file):
        self.sphere_count = struct.unpack("<h", file.read(2))[0]
        self.spheres = [Sphere(file) for x in range(self.sphere_count)]

    def write(self, file):
        file.write(struct.pack("<h", self.sphere_count))
        for x in range(self.sphere_count):
            self.spheres[x].write(file)

    def as_dict(self):
        dic = {"sphere_count": self.sphere_count,
               "spheres": [s.as_dict() for s in self.spheres],
        }
        return dic


class Sphere:
    """ Sphere used in .hul """
    def __init__(self, file=None):
        self.center = Vector()
        self.radius = 0.0

        if file:
            self.read(file)

    def read(self, file):
        self.center = Vector(file)
        self.radius = struct.unpack("<f", file.read(4))[0]

    def write(self, file):
        self.center.write(file)
        file.write(struct.pack("<f", self.radius))

    def as_dict(self):
        dic = {"center": self.center.as_dict(),
               "radius": self.radius,
        }
        return dic


class RIM:
    """ Mirror planes """
    def __init__(self, file=None):
        self.num_mirror_planes = 0
        self.mirror_planes = []

        if file:
            self.read(file)

    def read(self, file):
        self.num_mirror_planes = struct.unpack("<h", file.read(2))[0]
        self.mirror_planes = [MirrorPlane(file) for x in range(self.num_mirror_planes)]

    def write(self, file):
        file.write(struct.pack("<h", self.num_mirror_planes))
        for x in range(self.num_mirror_planes):
            self.mirror_planes[x].write(file)

class MirrorPlane:
    """ Mirror plane """
    def __init__(self, file=None):
        self.flag = 1  # Set the default value of flag to 1
        self.plane = Plane()
        self.bounding_box = BoundingBox()
        self.vertices = []

        if file:
            self.read(file)
        
        # Initialize the dictionary with the class attributes
        self._initialize_dict()

    def _initialize_dict(self):
        """Initializes the dictionary representation of the MirrorPlane."""
        self.data_dict = {
            "flag": self.flag,
            "plane": self.plane,
            "bounding_box": self.bounding_box,
            "vertices": self.vertices
        }

    def read(self, file):
        self.flag = struct.unpack("<L", file.read(4))[0]  # Read flag from file
        self.plane = Plane(file)
        self.bounding_box = BoundingBox(file)
        self.vertices = [Vector(file) for x in range(4)]
        
        # Update dictionary after reading from file
        self._initialize_dict()

    def write(self, file):
        file.write(struct.pack("<L", self.flag))  # Pack and write the flag
        self.plane.write(file)
        self.bounding_box.write(file)
        for v in self.vertices:
            v.write(file)

        # Optionally update the dictionary after writing if necessary
        self._initialize_dict()

    def as_dict(self):
        """Returns the dictionary representation of the MirrorPlane."""
        return self.data_dict
    
class TrackZones:
    """
    Reads a .taz file and stores all sub-structures
    All contained objects are of a same flat structure.
    Usage: Objects of this class can be created to read and store .taz files.
    If an opened file is supplied, it immediately starts reading from it.
    """
    def __init__(self, file=None):
        self.zones_count = 0           # rvint, amount of Zone objects
        self.zones = []                # sequence of Zone structures

        # Immediately starts reading if an opened file is supplied
        if file:
            self.read(file)

    def read(self, file):

        # Reads the zones count 
        self.zones_count = struct.unpack("<i", file.read(4))[0]

        # Reads the zones. 
        for zone in range(self.zones_count):
            self.zones.append(Zone(file, self))

    def write(self, file):
        # Sort all zones by id
        self.zones.sort(key=lambda zn: zn.id)
        
        # Writes the mesh count
        file.write(struct.pack("<i", self.zones_count))

        # Writes all zones
        for zone in self.zones:
            zone.write(file)
            
    def append(self, id, pos, rotation_matrix, size):
        new_zone = Zone()
        new_zone.id = id
        new_zone.pos = Vector(data = pos)
        new_zone.matrix = Matrix(data=rotation_matrix)
        new_zone.size = Vector(data = size)
        self.zones.append(new_zone)
        self.zones_count += 1


class Zone:
    """
    Reads the Track Zones found in .taz files from an opened file
    """
    def __init__(self, file=None, w=None):
        self.w = w                      # World it belongs to

        self.id = 0                     # Zone ID int
        self.pos = None                 # Position Vector 3f
        self.matrix = None              # Rotation Matrix 9f
        self.size = None                # Zone size 3f

        if file:
            self.read(file)

    def __repr__(self):
        return "Zone %d" % self.id

    def read(self, file):
        self.id = struct.unpack("<i", file.read(4))[0]
        self.pos = Vector(file)
        self.matrix = Matrix(file)
        self.size = Vector(file)

    def write(self, file):
        file.write(struct.pack("<i", self.id))
        self.pos.write(file)
        self.matrix.write(file)
        self.size.write(file)
        
    
    def as_dict(self):
        dic = { "id": self.id,
                "pos": self.pos,
                "matrix": self.matrix,
                "size": self.size,
        }
        return dic

class Triggers:
    """
    Reads a .tri file and stores all sub-structures.
    All contained objects are of a same flat structure.
    Usage: Objects of this class can be created to read and store .tri files.
    If an opened file is supplied, it immediately starts reading from it.
    """
    def __init__(self, file=None):
        self.triggers_count = 0           # rvint, amount of Trigger objects
        self.triggers = []                # sequence of Trigger structures

        # Immediately starts reading if an opened file is supplied
        if file:
            self.read(file)

    def read(self, file):
        # Reads the triggers count 
        self.triggers_count = struct.unpack("<i", file.read(4))[0]

        # Reads the triggers. 
        for _ in range(self.triggers_count):
            self.triggers.append(Trigger(file))

    def write(self, file):
        # Sort all triggers by id
        self.triggers.sort(key=lambda trg: trg.id)
        
        # Writes the triggers count
        file.write(struct.pack("<i", self.triggers_count))

        # Writes all triggers
        for trigger in self.triggers:
            trigger.write(file)
            
    def append(self, id, pos, rotation_matrix, size, trigger_type, flag_low, flag_high):
        new_trigger = Trigger()
        new_trigger.id = id
        new_trigger.pos = Vector(data=pos)
        new_trigger.matrix = Matrix(data=rotation_matrix)
        new_trigger.size = Vector(data=size)
        new_trigger.trigger_type = trigger_type
        new_trigger.flag_low = flag_low
        new_trigger.flag_high = flag_high
        self.triggers.append(new_trigger)
        self.triggers_count += 1

class Trigger:
    """
    Reads the Triggers found in .tri files from an opened file.
    """
    def __init__(self, file=None, w=None):
        self.w = w                      # World it belongs to
        self.trigger_type = 0           # Trigger type int (max value 9)
        self.flag_low = 0               # Flag low int
        self.flag_high = 0              # Flag high int (max value 63)
        self.pos = None                 # Position Vector 3f
        self.matrix = None              # Rotation Matrix 9f
        self.size = None                # Trigger size 3f

        if file:
            self.read(file)

    def __repr__(self):
        return f"Trigger(Type: {self.trigger_type}, Flags: {self.flag_low}, {self.flag_high})"

    def read(self, file):
        try:
            # Read Trigger Type
            trigger_type_data = file.read(4)
            if len(trigger_type_data) == 4:
                self.trigger_type = struct.unpack("<i", trigger_type_data)[0]
                if not (0 <= self.trigger_type <= 9):
                    print(f"Invalid Trigger Type: {self.trigger_type}, setting to 0")
                    self.trigger_type = 0
                print(f"Read Trigger Type: {self.trigger_type}")
            else:
                print(f"Invalid Trigger Type Data: {trigger_type_data}")
                self.trigger_type = 0

            # Read the flag data (assuming flag_low and flag_high are packed together)
            flag_data = file.read(4)
            if len(flag_data) == 4:
                flag_value = struct.unpack("<i", flag_data)[0]  # Read as a single integer

                # Extract flag_low and flag_high using bitwise operations
                self.flag_low = flag_value & 0xFFFF  # Lower 16 bits for flag_low
                self.flag_high = (flag_value >> 16) & 0xFFFF  # Upper 16 bits for flag_high

                print(f"Read Flag Low: {self.flag_low}")
                print(f"Read Flag High: {self.flag_high}")
            else:
                print(f"Invalid Flag Data: {flag_data}")
                self.flag_low = 0
                self.flag_high = 0

            # Read Position Vector
            self.pos = Vector(file)
            print(f"Read Position: {self.pos}")

            # Read Matrix
            self.matrix = Matrix(file)
            print(f"Read Matrix: {self.matrix}")

            # Read Size Vector
            self.size = Vector(file)
            print(f"Read Size: {self.size}")

        except struct.error as e:
            print(f"Failed to read Trigger data: {e}")

    def write(self, file):
        file.write(struct.pack("<i", self.trigger_type))  # 4 bytes
        
        # Pack flag_low and flag_high together into one integer
        flag_value = (self.flag_high << 16) | (self.flag_low & 0xFFFF)
        file.write(struct.pack("<i", flag_value))  # 4 bytes
        
        self.pos.write(file)  # 12 bytes
        self.matrix.write(file)  # 36 bytes
        self.size.write(file)  # 12 bytes

    def as_dict(self):
        return {
            "trigger_type": self.trigger_type,
            "flag_low": self.flag_low,
            "flag_high": self.flag_high,
            "pos": self.pos,
            "matrix": self.matrix,
            "size": self.size,
        }

class Objects:
    def __init__(self):
        self.objects = []

    def read(self, file):
        """Read an FOB object array from a binary file-like."""
        count_data = file.read(4)
        if len(count_data) < 4:
            return
        count = struct.unpack('<I', count_data)[0]
        for _ in range(count):
            chunk = file.read(56)
            if len(chunk) < 56:
                break
            obj = Object()
            obj.read(chunk)  # produces signed ints in memory
            self.objects.append(obj)

    def write(self, file):
        """Write the FOB object array to a binary file-like."""
        file.write(struct.pack('<I', len(self.objects)))
        for obj in self.objects:
            file.write(obj.write())


class Object:
    from .fob_subtypes import OBJECT_TYPE_NAMES, OBJECT_SUBTYPE_DESCRIPTIONS, OBJECT_SUBTYPE_VALUES

    def __init__(self, obj_id=0, subinfos=None, position=(0.0, 0.0, 0.0), rotation=None):
        # Store as signed 32-bit in memory to play nice with Blender IntProperty
        self.obj_id = obj_id
        self.subinfos = subinfos if subinfos else [0, 0, 0, 0]
        self.position = position
        # rotation = None or 6 floats: forward(x,y,z) + up(x,y,z)
        self.rotation = rotation

    # ----------------------
    # Helpers (scoped inside class)
    # ----------------------
    @staticmethod
    def u32_to_i32(u: int) -> int:
        """Convert 32-bit unsigned to signed (two's complement)."""
        u &= 0xFFFFFFFF
        return u if u < 0x80000000 else u - 0x100000000

    @staticmethod
    def i32_to_u32(i: int) -> int:
        """Convert 32-bit signed to unsigned representation."""
        return i & 0xFFFFFFFF

    @staticmethod
    def clean_float(f: float) -> float:
        """Avoid denormals / tiny drift and keep file stable."""
        return 0.0 if abs(f) < 1e-6 else round(f, 6)

    # ----------------------
    # Binary IO
    # ----------------------
    def read(self, data: bytes):
        """Parse a 56-byte FOB object record from bytes."""
        # Read unsigned from disk, convert to signed for in-memory use
        self.obj_id = self.u32_to_i32(struct.unpack_from('<I', data, 0)[0])
        self.subinfos = [self.u32_to_i32(v) for v in struct.unpack_from('<4I', data, 4)]
        self.position = struct.unpack_from('<3f', data, 20)

        rot_floats = struct.unpack_from('<6f', data, 32)
        identity = (0.0, 0.0, 1.0, 0.0, 0.0, 1.0)
        self.rotation = None if all(abs(a - b) < 1e-6 for a, b in zip(rot_floats, identity)) else rot_floats

    def write(self) -> bytes:
        """Serialize to a 56-byte FOB object record."""
        buf = bytearray()
        buf.extend(struct.pack('<I', self.i32_to_u32(self.obj_id)))
        buf.extend(struct.pack('<4I', *(self.i32_to_u32(v) for v in self.subinfos)))
        buf.extend(struct.pack('<3f', *self.position))
        if self.rotation:
            buf.extend(struct.pack('<6f', *(self.clean_float(f) for f in self.rotation)))
        else:
            buf.extend(struct.pack('<6f', 0.0, 0.0, 1.0, 0.0, 0.0, 1.0))
        assert len(buf) == 56, f"Expected 56 bytes, got {len(buf)}"
        return bytes(buf)

    # ----------------------
    # UI helpers
    # ----------------------
    def get_type_name(self):
        from .fob_subtypes import OBJECT_TYPE_NAMES
        return OBJECT_TYPE_NAMES.get(self.obj_id, f"Unknown({self.obj_id})")

    def get_subtype_descriptions(self):
        from .fob_subtypes import OBJECT_SUBTYPE_DESCRIPTIONS
        return OBJECT_SUBTYPE_DESCRIPTIONS.get(self.obj_id, ["sub1", "sub2", "sub3", "sub4"])

    def get_subtype_values(self, index):
        from .fob_subtypes import OBJECT_SUBTYPE_VALUES
        return OBJECT_SUBTYPE_VALUES.get(self.obj_id, {}).get(index, None)

    def get_subtype_label(self, index):
        values = self.get_subtype_values(index)
        val = self.subinfos[index]
        # guard against negatives and out-of-range
        if values and isinstance(values, list) and 0 <= val < len(values):
            return values[val]
        return str(val)

class Visiboxes:
    """
    Reads and stores .vis file containing visiboxes (Camera or Cubes)
    """
    def __init__(self, file=None):
        self.visiboxes_count = 0
        self.visiboxes = []  # sequence of Visibox instances

        if file:
            self.read(file)

    def read(self, file):
        self.visiboxes_count = struct.unpack("<i", file.read(4))[0]
        for i in range(self.visiboxes_count):
            self.visiboxes.append(Visibox(file, self))

    def write(self, file):
        self.visiboxes.sort(key=lambda vb: vb.id)
        file.write(struct.pack("<i", len(self.visiboxes)))
        for vb in self.visiboxes:
            vb.write(file)

    def append(self, type, id, coords):
        new_visibox = Visibox()
        new_visibox.type = int(type)
        new_visibox.id = int(id)
        new_visibox.coords = tuple(float(c) for c in coords)  # keep all 6
        self.visiboxes.append(new_visibox)
        self.visiboxes_count += 1

class Visibox:
    def __init__(self, file=None, parent=None):
        self.type = 1
        self.id = 0
        self.tag = 0x5667   # <-- store the field
        self.coords = None
        self.parent = parent
        if file:
            self.read(file)

    def read(self, file):
        type_byte, id_byte, tag = struct.unpack("<BbH", file.read(4))
        self.type = type_byte
        self.id = id_byte
        self.tag = tag
        self.coords = struct.unpack("<6f", file.read(24))

    def write(self, file):
        file.write(struct.pack("<BbH", self.type, self.id, self.tag))
        file.write(struct.pack("<6f", *self.coords))


    def as_dict(self):
        return {
            "type": self.type,
            "id": self.id,
            "coords": self.coords,
        }

class Lights:
    """Reads and writes .lit light lists."""
    def __init__(self, file=None):
        self.light_count = 0
        self.lights = []

        if file:
            self.read(file)

    def read(self, file):
        count = file.read(1)
        if not count:
            self.light_count = 0
            return
        self.light_count = struct.unpack("<B", count)[0]
        # 3 bytes padding
        file.read(3)
        for _ in range(self.light_count):
            self.lights.append(Light(file))

    def write(self, file):
        file.write(struct.pack("<B", self.light_count))
        file.write(b"\x00\x00\x00")
        for light in self.lights:
            light.write(file)


class Light:
    def __init__(self, file=None):
        self.position = Vector(data=(0.0, 0.0, 0.0))
        self.reach = 0.0
        self.matrix = Matrix()
        self.pad0 = 0
        self.cone_angle = 90
        self.type_const = 0x42
        self.rgb = (1.0, 1.0, 1.0)
        self.size = (0.0, 0.0, 0.0)        # used when light_type == 4
        self.flicker_mode = 0x07
        self.light_type = 0x00
        self.flicker_speed = 1
        if file:
            self.read(file)

    def read(self, file):
        self.position = Vector(file)
        self.reach = struct.unpack("<f", file.read(4))[0]
        self.matrix = Matrix(file)
        self.pad0 = struct.unpack("<H", file.read(2))[0]
        self.cone_angle = struct.unpack("<B", file.read(1))[0] / 2.0  # deg = raw/2
        self.type_const = struct.unpack("<B", file.read(1))[0]

        payload3 = struct.unpack("<3f", file.read(12))  # rgb or size, depends on type

        self.flicker_mode = struct.unpack("<B", file.read(1))[0]
        self.light_type = struct.unpack("<B", file.read(1))[0]
        self.flicker_speed = struct.unpack("<H", file.read(2))[0] & 0xFF

        if self.light_type == 4:           # SQUARE_SHADOW
            self.size = payload3
            # square shadows don’t use color; keep rgb for UI if you want
            self.rgb = (1.0, 1.0, 1.0)
        else:
            self.rgb = payload3
            self.size = (0.0, 0.0, 0.0)

    def write(self, file):
        self.position.write(file)
        file.write(struct.pack("<f", float(self.reach)))
        self.matrix.write(file)
        file.write(struct.pack("<H", int(self.pad0)))
        file.write(struct.pack("<B", int(round(max(0, min(180, self.cone_angle))) * 2)))  # deg*2
        file.write(struct.pack("<B", int(self.type_const)))

        if self.light_type == 4:
            file.write(struct.pack("<3f", *[float(x) for x in self.size]))
        else:
            file.write(struct.pack("<3f", *[float(c) for c in self.rgb]))

        file.write(struct.pack("<B", int(self.flicker_mode)))
        file.write(struct.pack("<B", int(self.light_type)))
        file.write(struct.pack("<H", int(self.flicker_speed) & 0xFF))


class ForceFields:
    """Reads and writes .fld force field lists."""
    RECORD_SIZE_LEGACY = 84
    RECORD_SIZE_MODERN = 100
    TRAILER_DEFAULT = 1

    def __init__(self, file=None):
        self.field_count = 0
        self.force_fields = []
        self.record_size = self.RECORD_SIZE_MODERN
        self.trailer = self.TRAILER_DEFAULT

        if file:
            self.read(file)

    def read(self, file):
        count_data = file.read(4)
        if not count_data:
            self.field_count = 0
            return

        self.field_count = struct.unpack("<I", count_data)[0]
        payload = file.read()

        if not self.field_count:
            self.record_size = self.RECORD_SIZE_MODERN
            if len(payload) >= 4:
                self.trailer = struct.unpack("<i", payload[:4])[0]
            return

        modern_payload_size = self.field_count * self.RECORD_SIZE_MODERN
        legacy_payload_size = self.field_count * self.RECORD_SIZE_LEGACY

        if len(payload) >= modern_payload_size:
            self.record_size = self.RECORD_SIZE_MODERN
            records_payload = payload[:modern_payload_size]
            trailer_payload = payload[modern_payload_size:]
        elif len(payload) == legacy_payload_size:
            self.record_size = self.RECORD_SIZE_LEGACY
            records_payload = payload
            trailer_payload = b""
        else:
            raise ValueError("Invalid .fld file size.")

        if trailer_payload:
            self.trailer = struct.unpack("<i", trailer_payload[:4])[0]

        if self.record_size not in {self.RECORD_SIZE_LEGACY, self.RECORD_SIZE_MODERN}:
            raise ValueError(f"Unsupported .fld record size: {self.record_size}")

        stream = io.BytesIO(records_payload)
        for _ in range(self.field_count):
            self.force_fields.append(ForceField(stream, self.record_size))

    def write(self, file):
        file.write(struct.pack("<I", len(self.force_fields)))
        for field in self.force_fields:
            field.write(file)
        file.write(struct.pack("<i", int(self.trailer)))


class ForceField:
    def __init__(self, file=None, record_size=ForceFields.RECORD_SIZE_MODERN):
        self.raw_type = 0x10000000
        self.position = Vector(data=(0.0, 0.0, 0.0))
        self.matrix = Matrix()
        self.size = Vector(data=(128.0, 128.0, 128.0))
        self.direction = Vector(data=(0.0, -1.0, 0.0))
        self.magnitude = 0.0
        self.damping = 0.0
        self.radius_start = 256.0
        self.radius_end = 512.0
        self.mag_start = 0.0
        self.mag_end = 0.0
        self.shape = 0
        self.apply = 0
        self.option = 1
        self.record_size = record_size

        if file:
            self.read(file, record_size)

    def read(self, file, record_size=ForceFields.RECORD_SIZE_MODERN):
        self.record_size = record_size
        self.raw_type = struct.unpack("<I", file.read(4))[0]
        self.position = Vector(file)
        self.matrix = Matrix(file)
        self.size = Vector(file)
        self.direction = Vector(file)
        self.magnitude = struct.unpack("<f", file.read(4))[0]
        self.damping = struct.unpack("<f", file.read(4))[0]

        if record_size == ForceFields.RECORD_SIZE_MODERN:
            self.radius_start = struct.unpack("<f", file.read(4))[0]
            self.radius_end = struct.unpack("<f", file.read(4))[0]
            self.mag_start = struct.unpack("<f", file.read(4))[0]
            self.mag_end = struct.unpack("<f", file.read(4))[0]

    def write(self, file):
        file.write(struct.pack("<I", int(self.raw_type) & 0xFFFFFFFF))
        self.position.write(file)
        self.matrix.write(file)
        self.size.write(file)
        self.direction.write(file)
        file.write(struct.pack("<f", float(self.magnitude)))
        file.write(struct.pack("<f", float(self.damping)))
        file.write(struct.pack("<f", float(self.radius_start)))
        file.write(struct.pack("<f", float(self.radius_end)))
        file.write(struct.pack("<f", float(self.mag_start)))
        file.write(struct.pack("<f", float(self.mag_end)))
