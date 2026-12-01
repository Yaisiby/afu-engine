import itertools, os, subprocess, sys
import numpy as np
sys.path.insert(0, "/opt/data/projects/afu-engine")
import afu_engine, afu_scene

W, H = 320, 180


def dec(p):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, H, W, 3).astype(np.int16)


REF = dec("/tmp/bs/ref.mp4")
sc = afu_scene.load("/opt/data/projects/afu-engine/scene_cake.json")

best = None
for sun, amb in itertools.product([0.15, 0.25, 0.32, 0.4, 0.5, 0.65],
                                 [0.3, 0.45, 0.55, 0.7, 0.85, 1.0]):
    os.environ["AFU_SUN_SCALE"] = str(sun)
    os.environ["AFU_AMB_SCALE"] = str(amb)
    afu_engine.render(sc, "godot", "/tmp/grid", tag="g")
    a = dec("/tmp/grid/g.mp4")
    d = float(np.abs(a - REF).mean())
    print("sun %.2f amb %.2f -> %.2f" % (sun, amb, d), flush=True)
    if best is None or d < best[0]:
        best = (d, sun, amb)
print("BEST", best)
