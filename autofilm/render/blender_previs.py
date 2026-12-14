"""Blender white-model previs. Runs INSIDE Blender:

    blender -b --factory-startup -P autofilm/render/blender_previs.py -- \
        --payload run/data/stage.json --out run/previs/blender --fps 24 --res 640x360

For each scene it builds the set, the props and mannequins from the same JSON
the built-in renderer uses, animates walks and one camera per shot, saves an
editable .blend and renders every shot with the Workbench engine (grey clay
with outlines and cavity shading: the classic white-model look) to PNG frames
that the agent then encodes.
"""
import json
import math
import os
import sys

import bpy  # noqa: provided by Blender

WALK_S = 4.0


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out = {"fps": 24, "res": "640x360", "shots": ""}
    for k, v in zip(argv[::2], argv[1::2]):
        out[k.lstrip("-")] = v
    return out


def to_bl(v):
    """Our coordinates are y-up with +z towards the camera; Blender is z-up."""
    x, y, z = v
    return (x, -z, y)


def clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def mat(name, rgb):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.diffuse_color = (*rgb, 1.0)
    return m


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def add_box(name, pos, size, yaw, color):
    w, h, d = size
    bpy.ops.mesh.primitive_cube_add(size=1)
    o = bpy.context.object
    o.name = name
    o.scale = (w, d, h)
    x, y, z = pos
    o.location = to_bl((x, y + h / 2, z))
    o.rotation_euler = (0, 0, -math.radians(yaw))
    o.data.materials.append(mat(name + "_m", hex_rgb(color)))
    return o


def add_mannequin(ch):
    h = ch["height"]
    bpy.ops.object.empty_add(type="PLAIN_AXES")
    root = bpy.context.object
    root.name = ch["id"]
    parts = [("cylinder", 0.16, h * 0.47, h * 0.235), ("cylinder", 0.2, h * 0.33, h * 0.635),
             ("sphere", h * 0.075, 0, h * 0.89)]
    for kind, r, depth, zc in parts:
        if kind == "cylinder":
            bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=r, depth=depth, location=(0, 0, zc))
        else:
            bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=r, location=(0, 0, zc))
        o = bpy.context.object
        o.parent = root
        o.data.materials.append(mat(ch["id"] + "_m", hex_rgb(ch["color"])))
    bpy.ops.mesh.primitive_cone_add(vertices=4, radius1=0.035, depth=0.09, location=(0, -0.12, h * 0.88),
                                    rotation=(math.radians(90), 0, 0))
    bpy.context.object.parent = root
    return root


def build_scene(stage, scene_id):
    layout = next(l for l in stage["design"]["layouts"] if l["scene"] == scene_id)
    loc = next(l for l in stage["design"]["locations"] if l["id"] == layout["location"])
    W, D = loc["size"]
    bpy.ops.mesh.primitive_plane_add(size=1)
    fl = bpy.context.object
    fl.scale = (W if loc["interior"] else 60, D if loc["interior"] else 60, 1)
    if loc["interior"]:
        Hh = loc["wall_height"]
        add_box("wall_back", (0, 0, -D / 2 - 0.05), (W, Hh, 0.1), 0, loc["wall_color"])
        add_box("wall_left", (-W / 2 - 0.05, 0, 0), (0.1, Hh, D), 0, loc["wall_color"])
        add_box("wall_right", (W / 2 + 0.05, 0, 0), (0.1, Hh, D), 0, loc["wall_color"])
    for p in loc["props"]:
        add_box(p["id"], p["pos"], p["size"], p["rot"], p["color"])
    chars = {c["id"]: c for c in stage["design"]["characters"]}
    roots = {}
    for m in layout["marks"]:
        r = add_mannequin(chars[m["character"]])
        r.location = to_bl(m["start"])
        r.rotation_euler = (0, 0, math.radians(m["facing"]))
        roots[m["character"]] = (r, m)
    return roots


def setup_render(fps, W, H):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "STUDIO"
    sh.color_type = "SINGLE"
    sh.single_color = (0.82, 0.82, 0.82)
    sh.show_cavity = True
    sh.show_object_outline = True
    sh.show_shadows = True
    sc.render.resolution_x, sc.render.resolution_y = W, H
    sc.render.fps = fps
    sc.render.image_settings.file_format = "PNG"
    w = bpy.data.worlds.new("w")
    sc.world = w
    w.color = (0.85, 0.86, 0.88)


def main():
    a = args()
    stage = json.load(open(a["payload"]))
    out = a["out"]
    fps = int(a["fps"])
    W, H = (int(x) for x in a["res"].split("x"))
    only = set(filter(None, a["shots"].split(",")))
    shots = stage["shots"]["shots"]
    t_in_scene = {}
    acc = {}
    for s in shots:
        t_in_scene[s["id"]] = acc.get(s["scene"], 0.0)
        acc[s["scene"]] = acc.get(s["scene"], 0.0) + s["duration_s"]
    for scene_id in dict.fromkeys(s["scene"] for s in shots):
        sc_shots = [s for s in shots if s["scene"] == scene_id and (not only or s["id"] in only)]
        if not sc_shots:
            continue
        clear()
        setup_render(fps, W, H)
        roots = build_scene(stage, scene_id)
        for s in sc_shots:
            sc = bpy.context.scene
            n = max(1, round(s["duration_s"] * fps))
            sc.frame_start, sc.frame_end = 1, n
            # walks: position at this shot's start/end time within the scene
            for cid, (r, m) in roots.items():
                r.animation_data_clear()
                if m.get("end"):
                    for frame, t in ((1, t_in_scene[s["id"]]), (n, t_in_scene[s["id"]] + s["duration_s"])):
                        k = min(1.0, max(0.0, t / WALK_S))
                        p = [m["start"][i] + (m["end"][i] - m["start"][i]) * k for i in range(3)]
                        r.location = to_bl(p)
                        r.keyframe_insert("location", frame=frame)
            cam_data = bpy.data.cameras.new(s["id"])
            cam_data.lens = s["lens_mm"]
            cam_data.sensor_width = 36
            cam = bpy.data.objects.new(s["id"], cam_data)
            sc.collection.objects.link(cam)
            target = bpy.data.objects.new(s["id"] + "_target", None)
            sc.collection.objects.link(target)
            con = cam.constraints.new("TRACK_TO")
            con.target = target
            con.track_axis, con.up_axis = "TRACK_NEGATIVE_Z", "UP_Y"
            for frame, cpos, lpos in ((1, s["cam_start"], s["look_start"]), (n, s["cam_end"], s["look_end"])):
                cam.location = to_bl(cpos)
                target.location = to_bl(lpos)
                cam.keyframe_insert("location", frame=frame)
                target.keyframe_insert("location", frame=frame)
            sc.camera = cam
            sc.render.filepath = os.path.join(out, s["id"], "f_")
            bpy.ops.render.render(animation=True)
            print("AUTOFILM_SHOT_DONE", s["id"], flush=True)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, f"{scene_id}.blend"))


if __name__ == "__main__":
    main()
