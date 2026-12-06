"""Blender 后端适配器。

接口（每个 *_backend.py 都必须有）：
  NAME    后端名，出现在 --backend 后面
  LABEL   环境检查中显示的名称
  check(ctx) -> (bool, list[str])   可用吗，缺什么
  command(sc, baked_path, frames, ctx) -> (cmd_list, env_dict|None)

这个文件吃 bake 过的 job，其余逻辑在 blender_scene.py 里。
"""
import os

NAME = "blender"
LABEL = "Blender (Cycles/EEVEE)"


def check(ctx):
    b = ctx["blender"]
    if not (os.path.isfile(b) and os.access(b, os.X_OK)):
        return False, ["blender 可执行文件（vendor/blender/blender 或 AFU_BLENDER）"]
    return True, []


def command(sc, baked_path, frames, ctx):
    cmd = [ctx["blender"], "-b", "--factory-startup", "--python",
           os.path.join(ctx["backends"], "blender_scene.py"), "--", baked_path, frames]
    return cmd, None
