"""afu-engine blender 后端：只吃 bake 过的 job（Z-up、数值全显式），不再有任何自己的默认值。

调用: blender -b --factory-startup --python blender_scene.py -- <baked_job.json> <frames_dir>
"""
import json
import math
import os
import sys

import bpy
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:]
job_path, frames_dir = argv[0], argv[1]
job = json.load(open(job_path, encoding="utf-8"))

W, H = int(job["width"]), int(job["height"])
FPS = int(job["fps"])
TOTAL = int(job["frames"])
RENDER = job["render"]
SAMPLES = int(RENDER["samples"])
THREADS = int(RENDER["threads"])
CAM = job["camera"]
WORLD = job["world"]
LIGHT = job["light"]
GROUND = job["ground"]

bpy.ops.wm.read_factory_settings(use_empty=True)


def rgba(c):
    return (c[0], c[1], c[2], 1.0)


# ---------- 世界：相机射线看到 background，其它射线看到黑 ----------
# Cycles 里世界色既是背景也是环境光。环境光会参与路径追踪、被物体和地面遮挡，
# 而 three 的 AmbientLight / Godot 的 AMBIENT_SOURCE_COLOR 是**不被遮挡、也不反弹**的
# 常量环境项。为了三家一致，这里把世界光完全关掉（其它射线给黑），
# 环境光改为在材质里按规范解析地加（见 mat()）。
world = bpy.data.worlds.new("W")
bpy.context.scene.world = world
world.use_nodes = True
nt = world.node_tree
nt.nodes.clear()
out = nt.nodes.new("ShaderNodeOutputWorld")
mix = nt.nodes.new("ShaderNodeMixShader")
lp = nt.nodes.new("ShaderNodeLightPath")
bg_amb = nt.nodes.new("ShaderNodeBackground")
bg_cam = nt.nodes.new("ShaderNodeBackground")
amb = WORLD["ambient_color"]
ae = float(WORLD["ambient_energy"])
bg_amb.inputs[0].default_value = rgba([0.0, 0.0, 0.0])   # 不做世界光
bg_amb.inputs[1].default_value = 1.0
bg_cam.inputs[0].default_value = rgba(WORLD["background"])
bg_cam.inputs[1].default_value = 1.0
nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs[0])
nt.links.new(bg_amb.outputs[0], mix.inputs[1])   # 非相机射线：黑
nt.links.new(bg_cam.outputs[0], mix.inputs[2])   # 相机看到背景
nt.links.new(mix.outputs[0], out.inputs[0])

AMB_RGB = [amb[0] * ae, amb[1] * ae, amb[2] * ae]


def mat(name, color, rough, metal):
    """Principled（太阳直射+高光） + 解析环境项（相机射线专属，等价 AmbientLight）。"""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    t = m.node_tree
    t.nodes.clear()
    out_n = t.nodes.new("ShaderNodeOutputMaterial")
    b = t.nodes.new("ShaderNodeBsdfPrincipled")
    b.inputs["Base Color"].default_value = rgba(color)
    b.inputs["Roughness"].default_value = rough
    try:
        b.inputs["Metallic"].default_value = metal
    except KeyError:
        pass
    em = t.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = rgba([color[0] * AMB_RGB[0],
                                             color[1] * AMB_RGB[1],
                                             color[2] * AMB_RGB[2]])
    em.inputs["Strength"].default_value = 1.0
    add_n = t.nodes.new("ShaderNodeAddShader")
    t.links.new(b.outputs[0], add_n.inputs[0])
    t.links.new(em.outputs[0], add_n.inputs[1])
    lp_n = t.nodes.new("ShaderNodeLightPath")
    mx = t.nodes.new("ShaderNodeMixShader")
    t.links.new(lp_n.outputs["Is Camera Ray"], mx.inputs[0])
    t.links.new(b.outputs[0], mx.inputs[1])    # 其它射线：只有 BSDF，环境项不反弹
    t.links.new(add_n.outputs[0], mx.inputs[2])  # 相机射线：BSDF + 环境项
    t.links.new(mx.outputs[0], out_n.inputs[0])
    return m


# ---------- 地面 ----------
bpy.ops.mesh.primitive_plane_add(size=float(GROUND["size"]), location=(0, 0, 0))
ground = bpy.context.object
ground.name = "ground"
ground.data.materials.append(mat("ground", GROUND["color"], float(GROUND["roughness"]), 0.0))

# ---------- 物体（几何参数来自 geom，数字与另外两个后端同源） ----------
objs = []
for o in job["objects"]:
    t = o["type"]
    g = o.get("geom") or {}
    pos = tuple(o["pos"])
    if t == "glb":
        src = o.get("src", "")
        if not src or not os.path.isfile(src):
            print("[blender] glb 不存在: %s" % src, flush=True)
            continue
        bpy.ops.import_scene.gltf(filepath=os.path.abspath(src))
        imported = list(bpy.context.selected_objects)
        if not imported:
            print("[blender] glb 没导入出物体: %s" % src, flush=True)
            continue
        bpy.ops.object.empty_add(location=pos)
        emp = bpy.context.object
        emp.name = o["name"]
        s = o["scale"]
        emp.scale = (s, s, s)
        emp.rotation_euler = (0.0, 0.0, math.radians(o["yaw"]))
        # 关键：emp 的 transform 刚设完，matrix_world 还是旧值。
        # 之前这里写 emp.matrix_world.inverted() 当 parent_inverse，等于把父级
        # 变换整个抵消掉 —— 子物体全留在 glb 原位（原点），缩放/位移一点没吃到。
        bpy.context.view_layer.update()
        ident = Matrix.Identity(4)
        for ob in imported:
            authored = ob.matrix_world.copy()
            ob.parent = emp
            ob.matrix_parent_inverse = ident
            # 保留 glb 里自己的摆放，再叠上 emp 的分组位移/缩放/偏航
            ob.matrix_world = emp.matrix_world @ authored
        if o.get("material") == "override":
            m = bpy.data.materials.new("afu_override_%s" % o["name"])
            m.use_nodes = True
            b = m.node_tree.nodes["Principled BSDF"]
            b.inputs["Base Color"].default_value = (*o["color"], 1.0)
            b.inputs["Roughness"].default_value = float(o["roughness"])
            b.inputs["Metallic"].default_value = float(o["metalness"])
            for ob in imported:
                if ob.type == "MESH":
                    ob.data.materials.clear()
                    ob.data.materials.append(m)
        print("[blender] glb ok -> %d 个物体" % len(imported), flush=True)
        objs.extend(imported)
        continue
    if t == "cube":
        bpy.ops.mesh.primitive_cube_add(size=float(g["size"]), location=pos)
    elif t == "sphere":
        bpy.ops.mesh.primitive_uv_sphere_add(radius=float(g["radius"]), segments=int(g["segments"]),
                                             ring_count=int(g["rings"]), location=pos)
    elif t == "torus":
        bpy.ops.mesh.primitive_torus_add(location=pos, major_radius=float(g["major"]),
                                         minor_radius=float(g["minor"]),
                                         major_segments=int(g["tubular"]),
                                         minor_segments=int(g["radial"]))
    elif t == "cylinder":
        bpy.ops.mesh.primitive_cylinder_add(radius=float(g["radius"]), depth=float(g["height"]),
                                            vertices=int(g["segments"]), location=pos)
    elif t == "cone":
        bpy.ops.mesh.primitive_cone_add(radius1=float(g["radius"]), depth=float(g["height"]),
                                        vertices=int(g["segments"]), location=pos)
    else:
        continue
    ob = bpy.context.object
    ob.name = o["name"]
    s = o["scale"]
    ob.scale = (s, s, s)
    ob.rotation_euler = (0.0, 0.0, math.radians(o["yaw"]))
    if t in ("sphere", "torus"):   # 有盖的圆柱/圆锥不做平滑，否则盖边会出现假高光（Godot/three 是硬边）
        ob.data.shade_smooth()
    ob.data.materials.append(mat(o["name"], o["color"], float(o["roughness"]), float(o["metalness"])))
    objs.append(ob)

# ---------- 平行光：dir 指向光源，sun 的 +Z 对齐 dir ----------
d = Vector(LIGHT["dir"])
bpy.ops.object.light_add(type="SUN")
sun = bpy.context.object
sun.data.energy = float(LIGHT["energy"])
sun.data.color = tuple(LIGHT["color"])
sun.data.angle = math.radians(float(LIGHT["softness"]))
sun.rotation_euler = d.to_track_quat("Z", "Y").to_euler()

# ---------- 相机（fov 为垂直视角，必须 sensor_fit=VERTICAL） ----------
cam_data = bpy.data.cameras.new("Cam")
cam_data.sensor_fit = "VERTICAL"
cam_data.lens_unit = "FOV"
cam_data.angle = math.radians(float(CAM["fov"]))
cam = bpy.data.objects.new("Cam", cam_data)
bpy.context.collection.objects.link(cam)

# ---------- 渲染设置：无色调映射，输出 sRGB ----------
sc = bpy.context.scene
sc.camera = cam
_eng = (os.environ.get("AFU_BLENDER_ENGINE") or RENDER.get("engine") or "CYCLES").upper()
_eng = {"EEVEE": "BLENDER_EEVEE_NEXT", "EEVEE_NEXT": "BLENDER_EEVEE_NEXT"}.get(_eng, _eng)
sc.render.engine = _eng
if sc.render.engine == "CYCLES":
    sc.cycles.device = os.environ.get("AFU_BLENDER_DEVICE", "CPU").upper()
    sc.cycles.samples = SAMPLES
    sc.cycles.use_denoising = True
else:
    ee = sc.eevee
    ee.taa_render_samples = SAMPLES
    for attr, val in (("use_ssr", True), ("use_ssr_refraction", True),
                      ("use_gtao", True), ("use_shadows", True),
                      ("use_volumetric_lights", True)):
        if hasattr(ee, attr):
            setattr(ee, attr, val)
    if hasattr(ee, "use_raytracing"):
        ee.use_raytracing = True
    print("[blender] engine=%s samples=%d" % (sc.render.engine, SAMPLES), flush=True)
sc.render.threads_mode = "FIXED"
sc.render.threads = THREADS
sc.render.resolution_x = W
sc.render.resolution_y = H
sc.render.resolution_percentage = 100
sc.render.fps = FPS
sc.render.film_transparent = False
sc.render.image_settings.file_format = "PNG"
sc.render.image_settings.color_mode = "RGB"
sc.view_settings.view_transform = "Standard"   # 关键：不然 AgX/Filmic 会压暗降饱和
sc.view_settings.look = "None"
sc.view_settings.exposure = 0.0
sc.view_settings.gamma = 1.0
sc.frame_start = 1
sc.frame_end = TOTAL

# ---------- 雾：线性深度雾，范围与另外两家的 Fog(start,end) 对齐 ----------
FOG = WORLD.get("fog") or {}
if FOG:
    sc.use_nodes = True
    vl = bpy.context.view_layer
    vl.use_pass_z = True
    cnt = sc.node_tree
    cnt.nodes.clear()
    rl = cnt.nodes.new("CompositorNodeRLayers")
    mr = cnt.nodes.new("CompositorNodeMapRange")
    mr.inputs["From Min"].default_value = float(FOG["start"])
    mr.inputs["From Max"].default_value = float(FOG["end"])
    mr.inputs["To Min"].default_value = 0.0
    mr.inputs["To Max"].default_value = 1.0
    try:
        mr.use_clamp = True
    except AttributeError:
        pass
    mixc = cnt.nodes.new("CompositorNodeMixRGB")
    mixc.inputs[2].default_value = rgba(FOG["color"])
    comp = cnt.nodes.new("CompositorNodeComposite")
    cnt.links.new(rl.outputs["Depth"], mr.inputs["Value"])
    cnt.links.new(mr.outputs[0], mixc.inputs[0])
    cnt.links.new(rl.outputs["Image"], mixc.inputs[1])
    cnt.links.new(mixc.outputs[0], comp.inputs[0])

# ---------- 逐帧 ----------
os.makedirs(frames_dir, exist_ok=True)
radius, height = CAM["radius"], CAM["height"]
aim = Vector(CAM["aim"])
CFRAMES = CAM.get("frames") or []
for f in range(1, TOTAL + 1):
    t = (f - 1) / max(1, TOTAL)
    if CFRAMES:
        # 关键帧轨道：bake 时已换到 Z-up，这里直接用
        cf = CFRAMES[min(f - 1, len(CFRAMES) - 1)]
        cam.location = tuple(cf["pos"])
        aim = Vector(cf["aim"])
        cam_data.angle = math.radians(float(cf["fov"]))
    else:
        az = 2 * math.pi * CAM["turns"] * t
        # Y-up 轨道 (r·cos, height, r·sin) 换到 Z-up → (r·cos, -r·sin, height)
        cam.location = (radius * math.cos(az), -radius * math.sin(az), height)
    cam.rotation_euler = (aim - cam.location).to_track_quat("-Z", "Y").to_euler()
    sc.frame_set(f)
    sc.render.filepath = os.path.join(frames_dir, "%04d.png" % (f - 1))
    if os.environ.get("AFU_DEBUG_CAM") == "1":
        print("[cam] %d %.4f %.4f %.4f" % (f - 1, cam.location.x, cam.location.z, -cam.location.y), flush=True)
    bpy.ops.render.render(write_still=True)
    print("[blender] %d/%d" % (f, TOTAL), flush=True)
