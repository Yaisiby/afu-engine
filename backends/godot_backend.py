"""Godot 后端适配器：xvfb + llvmpipe 软件渲染，taskset 限 4 核。

接口见 blender_backend.py 顶部说明。
"""
import os
import shutil

NAME = "godot"
LABEL = "Godot 4.3 (vulkan/lavapipe 软件渲染)"

# 默认 vulkan：opengl3 在 Godot 4.x 上开阴影时环境光被多算约 3.2x
# （上游 godotengine/godot#90259，4.2.0~4.4 未修），暗部整体亮一档，
# 且本机实测会静默死循环（进程 130% CPU、21 分钟零帧输出）。
_DEFAULT_DRIVER = "vulkan"
_BROKEN_DRIVERS = {"opengl3", "opengl3_angle"}


def _driver():
    drv = (os.environ.get("AFU_GODOT_DRIVER") or "").strip() or _DEFAULT_DRIVER
    if drv in _BROKEN_DRIVERS and not os.environ.get("AFU_ALLOW_BROKEN_DRIVER"):
        raise SystemExit(
            "[afu-engine] 拒绝渲染驱动 %r：Godot 4.x opengl3 开阴影时环境光多算约 3.2x，"
            "画面暗部偏亮，且会死循环卡死。用 vulkan（默认）。\n"
            "确实要复现渲染 bug 时才设 AFU_ALLOW_BROKEN_DRIVER=1。" % drv
        )
    return drv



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
           "--rendering-driver", _driver(),
           "--resolution", "%dx%d" % (w, h), "--", baked_path, frames]
    return cmd, env
