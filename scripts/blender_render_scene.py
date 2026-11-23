"""Blender-side scene builder (run inside Blender: blender -b -P scripts/blender_render_scene.py -- scene.json outdir).

Scaffold for the optional photorealistic backend: builds an extruded board and box/cylinder component
meshes from a BoardSight SceneSpec JSON, assigns pass_index = component index + 1 for an instance-index
pass, sets the camera from CameraSpec and renders RGB, IndexOB and Z passes. Ingestion of these passes
into RenderAnnotations is not implemented yet (see docs/ARCHITECTURE.md).
"""
import json
import sys

try:
    import bpy  # type: ignore
except ImportError:  # pragma: no cover
    sys.exit("run this inside Blender")

argv = sys.argv[sys.argv.index("--") + 1:]
spec = json.load(open(argv[0]))
out = argv[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.render.resolution_x = spec["canvas_width"]
scene.render.resolution_y = spec["canvas_height"]
s = 0.01
b = spec["board"]
bpy.ops.mesh.primitive_cube_add(size=1, location=((b["x0"] + b["width"] / 2) * s, -(b["y0"] + b["height"] / 2) * s, 0))
board = bpy.context.object
board.scale = (b["width"] * s, b["height"] * s, 0.016)
for i, c in enumerate(spec["components"]):
    if not c["present"]:
        continue
    bpy.ops.mesh.primitive_cube_add(size=1, location=(c["x"] * s, -c["y"] * s, 0.02))
    o = bpy.context.object
    o.scale = (c["w"] * s, c["h"] * s, 0.012)
    o.rotation_euler[2] = -c["actual_rotation"] * 3.14159 / 180
    o.pass_index = i + 1
bpy.ops.object.camera_add(location=(spec["canvas_width"] / 2 * s, -spec["canvas_height"] / 2 * s, 12))
scene.camera = bpy.context.object
scene.camera.data.type = "ORTHO"
scene.camera.data.ortho_scale = spec["canvas_width"] * s
bpy.context.view_layer.use_pass_object_index = True
bpy.context.view_layer.use_pass_z = True
scene.render.filepath = f"{out}/rgb.png"
bpy.ops.render.render(write_still=True)
json.dump({"rendered": True}, open(f"{out}/render_meta.json", "w"))
