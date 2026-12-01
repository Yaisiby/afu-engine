import copy, json, os, subprocess, sys
import numpy as np
sys.path.insert(0, "/opt/data/projects/afu-engine")
import afu_engine, afu_scene

W, H = 320, 180


def dec(p):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, H, W, 3).astype(np.int16)


def run(tag, mutate):
    p = "/tmp/fg_%s.json" % tag
    sc = json.load(open("/opt/data/projects/afu-engine/scene_cake.json"))
    sc["name"] = "fg" + tag
    mutate(sc)
    json.dump(sc, open(p, "w"))
    out = {}
    for b in ("blender", "godot"):
        d = "/tmp/fg/%s_%s" % (tag, b)
        afu_engine.render(afu_scene.load(p), b, d, tag="f")
        out[b] = dec(os.path.join(d, "f.mp4"))
    n = min(len(out["blender"]), len(out["godot"]))
    d = np.abs(out["blender"][:n] - out["godot"][:n])
    print("CASE %s  diff=%.2f  blender_mean=%.1f godot_mean=%.1f  row20=%.0f/%.0f row170=%.0f/%.0f" % (
        tag, d.mean(), out["blender"].mean(), out["godot"].mean(),
        out["blender"][:, 20].mean(), out["godot"][:, 20].mean(),
        out["blender"][:, 170].mean(), out["godot"][:, 170].mean()))


def nofog(sc):
    sc["world"].pop("fog", None)


def noshadow(sc):
    sc["light"]["softness"] = 0.0


def flat(sc):
    sc["world"].pop("fog", None)
    sc["light"]["softness"] = 0.0


for tag, fn in (("fog", lambda s: None), ("nofog", nofog), ("soft0", noshadow)):
    run(tag, fn)
