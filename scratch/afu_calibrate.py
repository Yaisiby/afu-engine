#!/usr/bin/env python3
"""afu_calibrate: 量三个后端的「相机响应」，给出对齐系数。

做法：一块正对镜头的立方体面（已知法线、已知 albedo、已知光照），
分 sun-only / ambient-only × 两个 albedo 档，各渲染 1 帧，
取画面正中一块的均值，把 sRGB 解回线性，就能直接读到
「一个 albedo 值被后端渲染成了什么」。

输出：out/_cal/report.json + 屏幕上的一张表。
"""
import json
import os
import subprocess
import sys

import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import afu_engine
import afu_scene

W, H = 320, 180
PATCH = (H // 2 - 20, H // 2 + 20, W // 2 - 20, W // 2 + 20)   # y0,y1,x0,x1
ALBEDOS = (0.2, 0.8)
SUN_E = 1.0
AMB_E = 1.0


def scene(name, albedo, sun, amb):
    return {
        "name": name, "width": W, "height": H, "fps": 24, "seconds": 1.0 / 24.0,
        "camera": {"radius": 4.0, "height": 1.0, "fov": 42.0, "turns": 0.0, "aim": [0, 1, 0]},
        "world": {"background": [0, 0, 0], "ambient_color": [1, 1, 1], "ambient_energy": amb,
                  "fog": {}},
        "light": {"dir": [1, 0, 0], "energy": sun, "color": [1, 1, 1], "softness": 0.0},
        "ground": {"color": [0, 0, 0], "roughness": 1.0, "size": 400.0},
        "render": {"samples": 24, "threads": 4, "sanitize": False},
        "objects": [{"type": "cube", "pos": [0, 1, 0], "scale": 1.0,
                     "color": [albedo, albedo, albedo], "roughness": 1.0, "metalness": 0.0}],
    }


def png_to_linear(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True)
    if r.returncode != 0:
        raise SystemExit("解码失败 %s" % path)
    a = np.frombuffer(r.stdout, dtype=np.uint8)[:W * H * 3].reshape(H, W, 3).astype(np.float64) / 255.0
    y0, y1, x0, x1 = PATCH
    srgb = a[y0:y1, x0:x1].reshape(-1, 3).mean(axis=0)
    lin = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    return lin, srgb


def render_probe(name, sc, backend):
    outdir = os.path.join(ROOT, "out", "_cal", name)
    os.makedirs(outdir, exist_ok=True)
    p = os.path.join(outdir, "scene.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(sc, f)
    loaded = afu_scene.load(p)
    afu_engine.render(loaded, backend, outdir, tag=name)
    frame = os.path.join(outdir, "frames", "0000.png")
    lin, srgb = png_to_linear(frame)
    return lin, srgb


def main():
    backends = [b for b in ("blender", "three", "godot") if afu_engine.available(b)]
    print("后端: %s\n" % backends, flush=True)
    rep = {}
    for mode, sun, amb in (("sun", SUN_E, 0.0), ("amb", 0.0, AMB_E)):
        for alb in ALBEDOS:
            key = "%s_%.1f" % (mode, alb)
            rep[key] = {}
            for b in backends:
                sc = scene("cal_%s_%s" % (key, b), alb, sun, amb)
                lin, srgb = render_probe("cal_%s_%s" % (key, b), sc, b)
                rep[key][b] = {"lin": [round(float(v), 5) for v in lin],
                               "srgb": [round(float(v), 4) for v in srgb]}
                print("%-10s %-8s lin=%s  (albedo %.1f -> 输出)" % (
                    key, b, " ".join("%.4f" % v for v in lin), alb), flush=True)
    os.makedirs(os.path.join(ROOT, "out", "_cal"), exist_ok=True)
    with open(os.path.join(ROOT, "out", "_cal", "report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)

    print("\n相对 blender 的增益（线性空间，per-channel）：")
    for key, d in rep.items():
        if "blender" not in d:
            continue
        ref = np.array(d["blender"]["lin"])
        for b, v in d.items():
            if b == "blender":
                continue
            cur = np.array(v["lin"])
            g = cur / np.maximum(ref, 1e-6)
            print("  %-10s %-8s gain= %.3f %.3f %.3f" % (key, b, g[0], g[1], g[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
