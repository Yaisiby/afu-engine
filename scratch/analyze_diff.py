import subprocess, sys
import numpy as np
os_dir = "/opt/data/projects/afu-engine/out/cake"
W, H = 320, 180


def dec(p):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True)
    a = np.frombuffer(r.stdout, dtype=np.uint8)
    n = a.size // (W * H * 3)
    return a[:n * W * H * 3].reshape(n, H, W, 3).astype(np.int16)


A, B, C = dec(os_dir + "/t1.mp4"), dec(os_dir + "/t2.mp4"), dec(os_dir + "/t3.mp4")
for name, x in (("three", A), ("blender", B), ("godot", C)):
    print("%-8s mean=%.1f" % (name, x[0].reshape(-1, 3).mean()))


def grid(d, title):
    print(title)
    for i in range(6):
        print(" ".join("%5.1f" % d[i * H // 6:(i + 1) * H // 6, j * W // 6:(j + 1) * W // 6].mean()
                       for j in range(6)))


grid(np.abs(C[0] - B[0]).mean(axis=2), "godot-blender 网格差:")
grid(np.abs(A[0] - B[0]).mean(axis=2), "three-blender 网格差:")
# 每个后端在几个取样点的 RGB
for label, y, x in (("ground", 160, 40), ("cube面", 95, 155), ("sphere", 105, 230), ("torus", 100, 60), ("背景", 6, 6)):
    print("%-8s y=%d x=%d three=%s blender=%s godot=%s" % (
        label, y, x, A[0, y, x], B[0, y, x], C[0, y, x]))
