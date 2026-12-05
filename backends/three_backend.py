"""three.js 后端适配器：node 起本地服务 + 无头 chrome 逐帧截 PNG。

接口见 blender_backend.py 顶部说明。
"""
import os
import shutil

NAME = "three"
LABEL = "three.js (headless chrome + SwiftShader)"


def _chrome_path(root):
    """AFU_CHROME 优先；否则用 three-render 自带的 chrome-headless-shell。"""
    env = os.environ.get("AFU_CHROME")
    if env and os.path.isfile(env):
        return env
    return os.path.join(root, "chrome", "chrome-headless-shell-linux64", "chrome-headless-shell")


def check(ctx):
    miss = []
    root = ctx["three_render"]
    if not shutil.which("node"):
        miss.append("node")
    if not os.path.isdir(os.path.join(root, "node_modules", "three")):
        miss.append("three.js（%s/node_modules/three）" % root)
    if not os.path.isdir(os.path.join(root, "node_modules", "puppeteer-core")):
        miss.append("puppeteer-core（%s/node_modules/puppeteer-core）" % root)
    if not os.path.isfile(_chrome_path(root)):
        miss.append("chrome-headless-shell（%s，或设 AFU_CHROME）" % root)
    return (not miss), miss


def command(sc, baked_path, frames, ctx):
    cmd = ["node", os.path.join(ctx["backends"], "three_scene.mjs"),
           baked_path, frames, ctx["three_render"]]
    env = {}
    if os.environ.get("AFU_CHROME"):
        env["AFU_CHROME"] = os.environ["AFU_CHROME"]
    return cmd, (env or None)
