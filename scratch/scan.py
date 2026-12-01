import json, os, subprocess, sys
import numpy as np
sys.path.insert(0, "/opt/data/projects/afu-engine")
import afu_engine, afu_scene

W, H = 320, 180


def dec(p):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, H, W, 3).astype(np.int16)


REF = dec("/tmp/fg/fog_blender/f.mp4")
PTS = [(0.318, 1.0), (0.318, 1.35), (0.318, 1.7), (0.42, 1.35), (0.26, 1.5), (0.318, 0.85)]
sc0 = "/opt/data/projects/afu-engine/scene_cake.json"
for sun, amb in PTS:
    sc = json.load(open(sc0))
    sc["name"] = "scan"
    json.dump(sc, open("/tmp/scan.json", "w"))
    os.environ["AFU_SUN_SCALE"] = str(sun)
    os.environ["AFU_AMB_SCALE"] = str(amb)
    d = "/tmp/scan_out"
    subprocess.run(["rm", "-rf", d + "/frames"])
    afu_engine.render(afu_scene.load("/tmp/scan.json"), "godot", d, tag="s")
    a = dec(os.path.join(d, "s.mp4"))
    n = min(len(a), len(REF))
    print("PT sun=%.3f amb=%.2f diff=%.2f mean=%.1f (ref %.1f)" % (
        sun, amb, np.abs(a[:n] - REF[:n]).mean(), a.mean(), REF.mean()))
