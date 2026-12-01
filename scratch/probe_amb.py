import json, subprocess, sys
import numpy as np
sys.path.insert(0, "/opt/data/projects/afu-engine")
import afu_engine, afu_scene

AMB = [0.62, 0.71, 1.0]
AE = 0.55
W, H = 320, 180


def dec(p):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, H, W, 3).astype(np.float64)


def srgb2lin(x):
    x = x / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def probe(backend, albedo, which, out):
    sc = {
        "name": "pa_%s_%s_%s" % (backend, which, albedo), "width": W, "height": H,
        "fps": 24, "seconds": 1 / 24.0,
        "camera": {"radius": 4.0, "height": 1.0, "fov": 42, "turns": 0.0,
                   "aim": [0, 1, 0]},
        "world": {"background": [0, 0, 0],
                  "ambient_color": AMB if which == "amb" else [1, 1, 1],
                  "ambient_energy": AE if which == "amb" else 0.0},
        "light": {"dir": [1, 0, 0], "color": [1, 1, 1],
                  "energy": 0.0 if which == "amb" else 2.5, "softness": 0.0},
        "ground": {"color": [0, 0, 0], "roughness": 0.9, "size": 400},
        "objects": [{"type": "cube", "pos": [0, 1, 0], "size": 2.0,
                     "color": [albedo] * 3, "roughness": 1.0}],
    }
    p = "/tmp/%s.json" % sc["name"]
    json.dump(sc, open(p, "w"))
    v = afu_engine.render(afu_scene.load(p), backend, out, tag=sc["name"])
    f = dec(v)[0][95:115, 150:172]
    return srgb2lin(f).reshape(-1, 3).mean(0)


for which in ("amb", "sun"):
    ref = probe("blender", 0.8, which, "/tmp/pa")
    for b in ("three", "godot"):
        g = probe(b, 0.8, which, "/tmp/pa")
        print("%s %-5s ref %s  %s %s  ratio %s" % (
            which, b, np.round(ref, 4), b, np.round(g, 4), np.round(g / np.maximum(ref, 1e-6), 3)))
