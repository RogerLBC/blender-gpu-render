# Runs inside Blender: blender -b -Y file.blend -P render.py -- '{"mode": "info"}'
import bpy, json, os, sys

job = json.loads(sys.argv[sys.argv.index("--") + 1])
scene = bpy.context.scene
r = scene.render

if job["mode"] == "info":
    info = dict(start=scene.frame_start, end=scene.frame_end, fps=r.fps / r.fps_base,
                width=r.resolution_x, height=r.resolution_y, percent=r.resolution_percentage,
                engine=r.engine, samples=scene.cycles.samples, camera=bool(scene.camera),
                missing=[i.name for i in bpy.data.images
                         if i.source == "FILE" and not i.packed_file
                         and not os.path.exists(bpy.path.abspath(i.filepath, library=i.library))][:20])
    print("INFO " + json.dumps(info), flush=True)
    sys.exit(0)

if not scene.camera:
    sys.exit("This scene has no active camera.")

prefs = bpy.context.preferences.addons["cycles"].preferences
found = []
try:
    prefs.compute_device_type = job["device"]
    prefs.refresh_devices()
    for d in prefs.devices:
        d.use = d.type == job["device"]
        if d.use:
            found.append(d.name)
except TypeError:
    pass
if not found and not job.get("allow_cpu"):
    print("NO_GPU " + job["device"], flush=True)
    sys.exit(3)
print("DEVICE " + (job["device"] + " " + ", ".join(found) if found else "CPU"), flush=True)

r.engine = "CYCLES"
scene.cycles.device = "GPU" if found else "CPU"
if job.get("samples"):
    scene.cycles.samples = job["samples"]
r.resolution_percentage = job["percent"]
scene.frame_start, scene.frame_end, scene.frame_step = job["start"], job["end"], 1
if hasattr(r.image_settings, "media_type"):
    r.image_settings.media_type = "IMAGE"
r.image_settings.file_format = "PNG"
r.use_file_extension = True
r.use_overwrite = False      # finished frames are kept, so a stopped job can resume
r.use_placeholder = False
r.filepath = os.path.join(job["out"], "#####")
bpy.ops.render.render(animation=True)
print("RENDER_DONE", flush=True)
