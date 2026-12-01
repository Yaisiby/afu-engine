import json, subprocess, sys, copy
import numpy as np
sys.path.insert(0, "/opt/data/projects/afu-engine")
import afu_engine, afu_scene

BASE = json.load(open("/opt/data/projects/afu-engine/scene_cake.json"))
BASE["name"] = "iso"
BASE["seconds"] = 1 / 24.0
W, H = 320, 180
FPS = 24


def render(sc, backend, out):
    p = "/tmp/iso_%s_%s.json" % (sc["name"], backend)
    json.dump(sc, open(p, "w"))
    return afu_engine.render(afu_scene.load(p), backend, out, tag=sc["name"])


def dec(p):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-frames:v", "1",
                        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    a = np.frombuffer(r.stdout, dtype=np.uint8)
    assert a.size >= W * H * 3, (p, a.size, r.stderr[-300:])
    return a[:W * H * 3].reshape(H, W, 3).astype(np.int16)


variants = {}
for vn in ("sunonly", "ambonly"):
    sc = copy.deepcopy(BASE)
    if vn == "sunonly":
        sc["world"]["ambient_energy"] = 0.0
    else:
        sc["light"]["energy"] = 0.0
    variants[vn] = sc

for vn, sc in variants.items():
    arrs = {}
    for b in ("three", "blender", "godot"):
        out = "/tmp/iodev/%s_%s" % (vn, b)
        v = render(sc, b, out)
        arrs[b] = dec(v)
    print("==", vn, " mean:", {k: round(float(v.mean()), 1) for k, v in arrs.items()})
    for b in ("three", "godot"):
        print("   %-7s vs blender mean-abs=%.2f" % (b, np.abs(arrs[b] - arrs["blender"]).mean()))
    for label, y, x in (("bg", 6, 6), ("groundnear", 165, 40), ("groundfar", 120, 160), ("obj", 95, 160)):
        print("   %-10s three=%s blender=%s godot=%s" % (label, arrs["three"][y, x], arrs["blender"][y, x], arrs["godot"][y, x]))
