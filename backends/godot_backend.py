"""Godot 后端适配器：xvfb + llvmpipe 软件渲染，taskset 限 4 核。

接口见 blender_backend.py 顶部说明。
"""
import os
import shutil

NAME = "godot"
LABEL = "Godot 4.3 (opengl3 + llvmpipe)"


def check(ctx):
    miss = []
    if not ctx["godot"]:
        miss.append("Godot 4.3 可执行文件（vendor/godot/ 或 AFU_GODOT）")
    if not shutil.which("xvfb-run"):
        miss.append("xvfb（apt install xvfb）")
    if not os.path.isfile(os.path.join(ctx["backends"], "godot", "main.tscn")):
        miss.append("Godot 工程（backends/godot/main.tscn）")
    return (not miss), miss


def command(sc, baked_path, frames, ctx):
    w, h = sc["width"], sc["height"]
    env = dict(os.environ, LIBGL_ALWAYS_SOFTWARE="1")
    cmd = ["taskset", "-c", "0-3", "xvfb-run", "-a", "-s", "-screen 0 %dx%dx24" % (w, h),
           ctx["godot"], "--path", os.path.join(ctx["backends"], "godot"),
           "--rendering-driver", "opengl3",
           "--resolution", "%dx%d" % (w, h), "--", baked_path, frames]
    return cmd, env
