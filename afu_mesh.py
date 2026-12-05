"""afu_mesh: 非 glb 模型（obj / fbx / stl）统一转成 glb，供三个后端共用。

为什么要在调度器这层转，而不是各后端各写一份导入：
  * three 有 OBJLoader/FBXLoader，Blender 有 wm.obj_import / import_scene.fbx，
    但 **Godot 4 运行时没有 obj/fbx 导入器**（只有 GLTFDocument）。
  * 与其让三家各写一套（必歪），不如在进配方时就转成 glb——后端看到的永远是 glb。

转换走 Blender 无头（唯一装齐三种导入器的工具），缓存到 .cache/meshes/<md5>.glb，
源文件路径/大小/mtime 一变才重转。转换日志写 .cache/meshes/<md5>.log。
"""
import hashlib
import os
import subprocess
import tempfile

import afu_paths

SUPPORTED = (".obj", ".fbx", ".stl")
CONVERTER = r"""
import bpy, sys, os
argv = sys.argv[sys.argv.index("--") + 1:]
src, dst = argv[0], argv[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
ext = os.path.splitext(src)[1].lower()
if ext == ".obj":
    bpy.ops.wm.obj_import(filepath=src)
elif ext == ".fbx":
    bpy.ops.import_scene.fbx(filepath=src, automatic_bone_orientation=True)
elif ext == ".stl":
    bpy.ops.wm.stl_import(filepath=src)
objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if not objs:
    print("[convert] 没导入出网格", flush=True)
    sys.exit(3)
bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB",
                          use_selection=False, export_apply=True)
print("[convert] ok %d 网格 -> %s" % (len(objs), dst), flush=True)
"""


def _key(src):
    st = os.stat(src)
    h = hashlib.md5(("%s|%d|%d" % (os.path.abspath(src), st.st_size, int(st.st_mtime))).encode())
    return h.hexdigest()[:16]


def cache_dir():
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "meshes")
    os.makedirs(d, exist_ok=True)
    return d


def to_glb(src, quiet=False):
    """obj/fbx/stl → glb 路径（带缓存）。失败抛 RuntimeError，附 Blender 日志尾巴。"""
    src = os.path.abspath(src)
    if not os.path.isfile(src):
        raise RuntimeError("模型文件不存在: " + src)
    ext = os.path.splitext(src)[1].lower()
    if ext not in SUPPORTED:
        raise RuntimeError("不支持的模型格式 %s（支持 %s）" % (ext, " ".join(SUPPORTED)))
    dst = os.path.join(cache_dir(), _key(src) + ".glb")
    if os.path.isfile(dst) and os.path.getsize(dst) > 0:
        return dst
    blender = afu_paths.BLENDER
    if not os.path.isfile(blender):
        raise RuntimeError("要用 Blender 转 %s，但没找到 %s" % (ext, blender))
    fd, py = tempfile.mkstemp(suffix=".py")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(CONVERTER)
    try:
        r = subprocess.run([blender, "-b", "--factory-startup", "--python", py, "--", src, dst],
                           capture_output=True, text=True, timeout=600)
    finally:
        os.unlink(py)
    log_path = dst[:-4] + ".log"
    with open(log_path, "w", encoding="utf-8") as f:
        f.write((r.stdout or "") + "\n" + (r.stderr or ""))
    if r.returncode != 0 or not (os.path.isfile(dst) and os.path.getsize(dst) > 0):
        raise RuntimeError("转换失败 %s（日志 %s）:\n%s" % (
            os.path.basename(src), log_path, ((r.stdout or "") + (r.stderr or ""))[-1200:]))
    if not quiet:
        print("[mesh] %s -> %s (%.0f KB)" % (os.path.basename(src), os.path.basename(dst),
                                             os.path.getsize(dst) / 1024), flush=True)
    return dst
