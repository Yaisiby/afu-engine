"""three.js 后端适配器：node 起本地服务 + 无头 chrome 逐帧截 PNG。

接口见 blender_backend.py 顶部说明。
"""
import os
import shutil

NAME = "three"
LABEL = "three.js (headless chrome + SwiftShader)"


def check(ctx):
    miss = []
    root = ctx["three_render"]
    if not shutil.which("node"):
        miss.append("node")
    if not os.path.isdir(os.path.join(root, "node_modules", "three")):
        miss.append("three.js（%s/node_modules/three）" % root)
    if not os.path.isfile(os.path.join(root, "chrome", "chrome-headless-shell-linux64",
                                       "chrome-headless-shell")):
        miss.append("chrome-headless-shell（%s/chrome/）" % root)
    return (not miss), miss


def command(sc, baked_path, frames, ctx):
    cmd = ["node", os.path.join(ctx["backends"], "three_scene.mjs"),
           baked_path, frames, ctx["three_render"]]
    return cmd, None
