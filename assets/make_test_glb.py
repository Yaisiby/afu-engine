"""造一个测试用 glb 模型（afu 小机器人），给 afu-engine 的模型导入做验证。"""
import math
import os

import bpy

OUT = "/opt/data/projects/afu-engine/assets/afu_bot.glb"
os.makedirs(os.path.dirname(OUT), exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)


def mat(name, rgb, rough=0.35, metal=0.2):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    return m


parts = []


def add(op, loc, scale, color, rot=None, **kw):
    op(location=loc, **kw)
    ob = bpy.context.object
    ob.scale = scale
    if rot:
        ob.rotation_euler = rot
    ob.data.materials.append(mat("m%d" % len(parts), color))
    parts.append(ob)
    return ob


# 身子 / 头 / 眼 / 天线 / 手臂
add(bpy.ops.mesh.primitive_cube_add, (0, 0, 1.0), (0.55, 0.45, 0.7), (0.22, 0.62, 0.72))
add(bpy.ops.mesh.primitive_uv_sphere_add, (0, 0, 2.0), (0.5, 0.5, 0.5), (0.85, 0.85, 0.88),
    segments=48, ring_count=24)
add(bpy.ops.mesh.primitive_uv_sphere_add, (0.16, -0.42, 2.06), (0.1, 0.06, 0.1), (0.05, 0.05, 0.06),
    segments=24, ring_count=12)
add(bpy.ops.mesh.primitive_uv_sphere_add, (-0.16, -0.42, 2.06), (0.1, 0.06, 0.1), (0.05, 0.05, 0.06),
    segments=24, ring_count=12)
add(bpy.ops.mesh.primitive_cylinder_add, (0, 0, 2.5), (0.04, 0.04, 0.18), (0.9, 0.9, 0.9),
    depth=0.36)
add(bpy.ops.mesh.primitive_uv_sphere_add, (0, 0, 2.72), (0.11, 0.11, 0.11), (1.0, 0.35, 0.35),
    segments=24, ring_count=12)
add(bpy.ops.mesh.primitive_cylinder_add, (0.66, 0, 1.05), (0.12, 0.12, 0.42), (0.22, 0.62, 0.72),
    depth=0.84)
add(bpy.ops.mesh.primitive_cylinder_add, (-0.66, 0, 1.05), (0.12, 0.12, 0.42), (0.22, 0.62, 0.72),
    depth=0.84)

# 合并成一个物体，贴在原点
bpy.ops.object.select_all(action="DESELECT")
for p in parts:
    p.select_set(True)
bpy.context.view_layer.objects.active = parts[0]
bpy.ops.object.join()
bot = bpy.context.object
bot.name = "afu_bot"
bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

bpy.ops.export_scene.gltf(filepath=OUT, export_format="GLB", use_selection=True)
print("[make_glb] 写出 %s  %d bytes  面数=%d" % (OUT, os.path.getsize(OUT), len(bot.data.polygons)))
