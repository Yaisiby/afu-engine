import os, subprocess, sys
import numpy as np
sys.path.insert(0, "/opt/data/projects/afu-engine")
import afu_engine, afu_scene

W, H = 320, 180


def dec(p):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, H, W, 3).astype(np.int16)


sun, amb = sys.argv[1], sys.argv[2]
os.environ["AFU_SUN_SCALE"] = sun
os.environ["AFU_AMB_SCALE"] = amb
sc = afu_scene.load("/opt/data/projects/afu-engine/scene_cake.json")
afu_engine.render(sc, "godot", "/tmp/grid", tag="g")
a = dec("/tmp/grid/g.mp4")
b = dec("/tmp/bs/ref.mp4")
n = min(len(a), len(b))
d = np.abs(a[:n] - b[:n]).mean()
m = a.reshape(-1, 3).mean(axis=0)
print("RESULT sun=%s amb=%s diff=%.2f mean=%.1f/%.1f/%.1f" % (sun, amb, d, m[0], m[1], m[2]))
