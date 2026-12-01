import os, subprocess, sys, time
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
pts = [(0.32, 0.55), (0.32, 0.75), (0.45, 0.55), (0.55, 0.75), (0.32, 0.9), (0.25, 0.6)]
for sun, amb in pts:
    subprocess.run(["pkill","-f","Godot_v4.3"]); time.sleep(1.5)
    os.environ["AFU_SUN_SCALE"] = str(sun)
    os.environ["AFU_AMB_SCALE"] = str(amb)
    afu_engine.render(sc, "godot", "/tmp/grid", tag="g")
    a = dec("/tmp/grid/g.mp4")
    print("sun %.2f amb %.2f -> %.2f" % (sun, amb, float(np.abs(a - REF).mean())), flush=True)
    time.sleep(2)
