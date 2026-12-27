# blender-plugin
I created a modified version of Marv's Blender Plugin for Re-Volt, that works in the current Blender (5.0)

INSTALLATION
place 'io_revolt' in Blender/"version"/scripts/addons_core/

-Theman with the help of AI and a bunch of friends in the RV I/O community.

20.26.62
Triggers and Hull Spheres are now created at the 3D Cursor
Updated Manual

20.26.61
Shift Track Zone IDs function
Reverse AI Nodes function
Reverse Pos Nodes function

20.26.60
MAKEITGOOD-files are exported as completely Transformed

20.26.59
"Thicken Thin Walls" .ncp export setting - ON by default

20.26.58
Removed Double-Sided NCP property

20.26.56
Improved AI Nodes Automation
Improved POS Nodes Automation

20.26.54
Improved MAKEITGOOD panel

Instructions:

In Object Mode, select a mesh and open **Scene Properties → MAKEITGOOD → From Active Mesh**. Choose an FOB object, trigger, visibox, track zone, force field or light.

- **From Bounds** builds a separate wire box around the mesh, including visible modifiers. Visiboxes use world-aligned bounds.
- **Duplicate Mesh** creates a separate copy with the visible modifiers applied.
- **Convert in Place** uses the active mesh itself.

Use **Copy Attributes** on an existing MAKEITGOOD object, select a destination mesh and click **Paste**.

20.26.53
Some minor UI enhancement for Object Animations

20.26.52
Improvements to Material Designer
Object Animations Import / Export / Edit

Instructions:

Open **Scene Properties → Object Animations → Import** and choose the level's `custom_animations.txt`. Pick an animation by name in the slot menu and play or scrub the Blender timeline. The preview loads the level's `custom/*.m` models, looks for a sibling game `models` folder.
**Export** writes the animation definitions for every slot. Open it in Blender's Text Editor to add model declarations, bones, slots or effects.

**New** starts an animation for the active mesh.
**Remove Preview** removes the animation from the Viewport and Playback.
**Refresh** updates the viewport mesh and motion.
**Fit Timeline** sets the end frame to cover the selected animation.

**Edit Animation and Bone** changes playback mode, trigger requirement, model assignment, parent and rest offsets. 

Choose a bone and keyframe, then use **Edit Keyframe Motion** to change its relative translation, rotation axis, degrees of rotation, or visibility. 
The **+** beside the keyframe number appends a one-second hold.

20.26.50
Removed an unnecessary texture name prompt in the .fin import function.

20.26.49
Bugfix: Defer model-settings migration until Blender has finished registering the add-on.
Fixed a bug that prevented materials from showing correctly during .prm and .w export.

20.26.48
Fixes and improvements to Texture Base Naming

20.26.47
Fixed the .fin (Instance) Export

20.26.46
Improved name handling - custom names of meshes are approved for Tracks, Cars, and Instances
Improved Export Car - Includes the setup for Orientation, Shadow and Hull
Improved Car Shadow creation tool
Improved Align Car to Re-Volt tool

20.26.45
Unified the filename prompt
Fixed the creating of EnvMap colour
Improved Material Designer
Visual changes

20.26.44
Added Function: Material Designer in Material Properties.
Removed Function: Re-Export
Added Function: Export Car
Car part export now suggests the object's filename automatically.
Imported car parts retain their source filenames
Fixed world export failing when no object is active.

20.26.37
Legacy Import for .w files without written Texture Animations.

20.26.36
Improved Vertex Colour Baking

20.26.34
Fixed a bug in .taz and .tri import / export.
Improved Automated AI Nodes functions

20.26.33
Small polish to the UI

20.26.32
Added new file types to "Find Special Objects" function

20.26.31
Force Fields (.fld) import / export / editing
Some final UI polishing
Added import and export back to the main menu

20.26.30
Optimization of the Automated AI Nodes functions
Added Force Fields (.fld) import / export / editing

20.26.29
Plugin now imports stock .fan files as well

20.26.28
Improved .fan and .pan import / export / editing
Automated Overtake Line function

20.26.27
Added .fan (AI Nodes) and .pan (Pos Nodes) import / export / edit functions
Fixed the naming convention of car shadow files

20.26.26
Fixed a bug in "Find Special Objects"
Improved handling of .FOB Objects in the UI and Blender in general

20.26.25
Fixed a bug that prevented the plugin from loading properly

20.26.24
Added a function: Legacy Converter + Is Legacy Car
Fixed some bugs in the UI, import/export functions and Material Assigner

20.26.22
Improved FOB Objects UI

20.26.20
Changes in the UI
Modified functions: Rename Textures, Fix Texture Numbers, Copy Car Parameters

20.26.19
Improved MakeItGood panel

20.26.18
You can now import / export / edit Lights (.lit)

20.26.17
Live BMesh lookup without caching edit BMesh objects

20.26.16
Improved .ncp import (re-import works within the same Blender session)

20.26.15
Fixed .fin (Instance) export
Cleaned Instance import/export debugging

20.26.14
Fixed "Transform Animation"
Improved "Texture Animations UI"
Change in "Texture Number" is actively previewed
Fixed "Save Textures on Disk"


20.26.13
Fixed .taz (Track Zones) export (addressed by sinaosal)

20.26.12
Fixed Visiboxes import / export
Fixed the naming of Visiboxes (in Blender)
Cleaned the MakeItGood panel
Added Duplicate Track Zone function (requested by sinaosal)
Tex+VC+Alpha Material Preview has now more visible effect
.rim (Mirrors) import / export fix (addressed by Skitch)

20.26.11
Fixed HULL export
Improved handling of materials

20.25.99
Improved handling of materials

20.25.98
The Copy Params was fixed
Some icons in NCP Materials were removed
Added to exporting of car a function to correct orientation.
Fixed Freezing of Car Auto Shade

20.25.97
Export doesn't crash during exporting empty meshes

20.25.96
Improved Texture Handling
FUNCTION: Fix Texture N:o / Materials
FUNCTION: Load Textures from Disk
Removed unnecessary function from m_out

20.95.95
Fixed Creation of Texture Animations
Fixed a bug that occasionally crashed the (.m) export

20.25.94
Fixed Material Asssignment for various imports
Smoothened out the plugin in general (bmesh / edit mode)
Added Custom Face Properties for Models (.m files)
Changed first Texture Number back to 0

20.25.93
Fixed the rest of Blender 5.0 incompabilities

20.25.92
Fixed property issue in MaterialAssignment function

20.25.91
Added Batch Bake to Baking of Vertex Colours
Fixed Instance and Model UI
Fixed Batch Bake of Fin Env and Model Colour
Updated some old usages of 'imp' (old Python version)
Fixed some RNA links to use ID props

20.25.90
Updated the plugin to work in Blendrer 5.0

20.25.82
Fixed non-working RGB Model Colour
Fixed link in plugin the description

20.25.81
Bug fixes
Re-arranged the UI further
CAUTION: RBG Model Colour doesn't work

20.25.80
Improved Mixing of Texture and Vertec Colour
Re-arranged the UI (Check the Properties Window TABS)

20.25.79
Fixed UI - Texture Number

20.25.78
Minor fix to the Export window

20.25.77
Blender won't crash anymore when using (I)Inset
You can switch back to Texture from TEX+VC

20.25.76
.fob import now accepts -1 as a value
Changed the link to the manual

20.25.75
Fixed "Set Material to Selected Faces"
Fixed "Fix Texture Numbers and Materials" for texnum 26 (aa)
Fixed .fin (Instance) import / export function

20.25.70
Added Texture+Vertex Colour Layer Preview
TEX+VC Preview adjusts to the Vertex Alpha level

20.25.60
Fixed a bug in .fin (Instance) Import

20.25.55
Fixed a bug in export functions
Fixed a bug in .hul import
Added Visiboxes (.vis) import / export / creation
Removed ta_csv (.csv files for texture animations)
Added / Modified some elements in the UI
Finalized tri_out and taz_out (the beginning of the file was missing out 4-8bytes)

20.25.50
Objects import / export / duplicate (.fob)
Car Auto Shader
fixed some functions (e.g. 'Rename Textures' and 'Save Textures to Disk')
improved UI
fixed CarShadow generator
improved handling of textures / texture pages
broader .m (Model) Support

FULL CHANGELOG:

20.25.35
added NCP Material Preview 
car parts can have any default texture, not just car.bmp 
fixed a bug with multiple ViewLayers in Blender 

20.25.2
improved car import / parameters export
especially the handling of length parameter

20.25.1
fixed .hul import / export
fixed Convex Hull Tool

20.24.11
fixed bugs for Vertex Colouring
fixed bugs for NCP materials

20.24.10
Streamlined Car import / parameters Export
.m files Material Assignment
bug fixes to Material Assignment
bug fixes and improvements to Import & Export modules

20.24.9
Bugfixes for Car import and Material Preview
UI improvement
Improved Car Shadow Baking
Improved Car Texture Selector
camber import / export for Cars

20.24.8
Texture Number Assigner
Texture Animations editor
Car Skin Selector
Car Import (import all skins list via parameteres.txt)
Improved Car Shadow baking
Texture animations for .m file
Improved import/export modules
Added some face properties (face_texture_animation, face_ncp_no_planar)
Deleted some duplicate code (Vertex Light Baking had some duplicate code)
.m (Model) import/export
Pins import/export
Spinner import/export
Triggers import / export (value now Limited to 1024)
Track Zones import / export (reversable Zone IDs)
Texture Animations import/export (added set Max Slots)
Light Baking to Col / Fin Env / RGB
Vertex Color / Alpha / Env / EnvAlpha Layers (fixed bugs)
Material Change (added Set to All / Set to Selected)
Fixed import/export bugs

20.24.7
Copy Car Parameters to Clipboard fine-tuning to default values
Export to top menu
Some tool tips
Fixed WorldCut bugs
spring.prm and axle.prm import/export

20.24.6
Added WorldCut
Import to top menu

20.24.4
First release

20.24.3
Deleted props modules and removed custom property "revolt"
Changes from the start: new panels and buttons, structural changes, operator labeling, registrations
