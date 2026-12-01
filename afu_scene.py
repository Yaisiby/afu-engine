"""afu_scene: 一份配方（scene.json），三个引擎当烤箱。

规范（所有后端必须遵守，写死在这里，别的文件不许另立默认值）：
  * 坐标系：右手系，Y 轴向上，单位米（three / Godot 原生；Blender Z-up 由 bake 转换）
  * 角度：yaw 为绕 Y 轴右手旋转，单位度
  * 相机：等距环绕。az = 2π·turns·t，pos = (r·cos az, height, r·sin az)
  * fov：**垂直**视角（度）。Blender 必须设 sensor_fit=VERTICAL 才等价
  * 颜色：**线性** RGB 0-1（不是 sRGB）。后端负责各自转换
  * 光照：一盏平行光（dir 指向光源方位）+ 均匀环境光，不用方向性环境光
  * 输出：sRGB 编码、无色调映射（tone map / view transform 一律关）
"""
import copy
import json
import math

# 几何参数单一来源：三个后端都从这里拿数字，不许自己另写一份
GEOMETRY = {
    "cube":     {"size": 2.0},
    "sphere":   {"radius": 1.0, "segments": 48, "rings": 24},
    "torus":    {"major": 0.85, "minor": 0.32, "tubular": 96, "radial": 32},
    "cylinder": {"radius": 0.8, "height": 2.0, "segments": 48},
    "cone":     {"radius": 0.9, "height": 2.0, "segments": 48},
}

DEFAULTS = {
    "name": "clip",
    "width": 640, "height": 360, "fps": 24, "seconds": 3.0,
    "camera": {"radius": 6.0, "height": 2.6, "fov": 42.0, "turns": 0.35, "aim": [0.0, 1.0, 0.0]},
    "world": {
        "background": [0.039, 0.043, 0.051],
        "ambient_color": [0.62, 0.71, 1.0], "ambient_energy": 0.55,
        "fog": {"color": [0.039, 0.043, 0.051], "start": 18.0, "end": 90.0},
    },
    "light": {"dir": [0.52, 0.78, -0.35], "energy": 2.4, "color": [1.0, 1.0, 1.0], "softness": 1.5},
    "ground": {"color": [0.106, 0.118, 0.137], "roughness": 0.92, "size": 400.0},
    "render": {"samples": 32, "threads": 4, "sanitize": True},
    "objects": [],
}

OBJ_DEFAULTS = {"type": "cube", "pos": [0.0, 1.0, 0.0], "scale": 1.0, "yaw": 0.0,
                "color": [0.6, 0.6, 0.6], "roughness": 0.42, "metalness": 0.1}
OBJ_KNOWN = set(OBJ_DEFAULTS) | {"src", "rot"}  # src 给 glb；rot 仅用于出废弃提示

KNOWN_TOP = set(DEFAULTS) | {"_comment", "engine"}  # engine 允许残留但被忽略


def _deep_merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


class SceneError(Exception):
    pass


def load(path):
    """读 scene.json → 补全默认值 → 校验。返回完整场景 dict。"""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    warn = [k for k in raw if k not in KNOWN_TOP]
    if warn:
        print("[scene] 忽略未知顶层字段: %s" % ", ".join(sorted(warn)), flush=True)
    if "engine" in raw:
        print("[scene] scene.json 里的 engine 字段已废弃，请用 --backend 指定", flush=True)
        raw.pop("engine")
    for sec in ("camera", "world", "light", "ground", "render"):
        if isinstance(raw.get(sec), dict):
            bad = [k for k in raw[sec] if k not in DEFAULTS[sec]]
            if bad:
                print("[scene] %s 里有未知字段（已忽略）: %s" % (sec, ", ".join(sorted(bad))), flush=True)
    sc = _deep_merge(DEFAULTS, raw)

    for key in ("width", "height", "fps"):
        sc[key] = int(sc[key])
    sc["seconds"] = float(sc["seconds"])
    if sc["width"] < 16 or sc["height"] < 16:
        raise SceneError("分辨率太小: %dx%d" % (sc["width"], sc["height"]))
    if sc["width"] % 2 or sc["height"] % 2:
        # yuv420p 要求偶数；提前对齐，三个后端拿到同一尺寸
        sc["width"] += sc["width"] % 2
        sc["height"] += sc["height"] % 2
        print("[scene] 尺寸对齐到偶数: %dx%d" % (sc["width"], sc["height"]), flush=True)
    sc["frames"] = max(1, int(round(sc["fps"] * sc["seconds"])))

    objs = []
    for i, o in enumerate(sc.get("objects") or []):
        if not isinstance(o, dict):
            raise SceneError("objects[%d] 不是对象" % i)
        bad = [k for k in o if k not in OBJ_KNOWN]
        if bad:
            print("[scene] objects[%d] 有未知字段（已忽略）: %s" % (i, ", ".join(sorted(bad))), flush=True)
        ob = _deep_merge(OBJ_DEFAULTS, o)
        t = str(ob["type"]).lower()
        if t == "glb":
            if not ob.get("src"):
                raise SceneError("objects[%d] glb 缺 src" % i)
            ob["geom"] = {}
        elif t in GEOMETRY:
            ob["geom"] = dict(GEOMETRY[t])
        else:
            raise SceneError("objects[%d] 未知类型 %r（支持: %s）" % (i, t, ", ".join(GEOMETRY) + ", glb"))
        if "rot" in o:
            print("[scene] objects[%d] 的 rot 已废弃，改用 yaw（单轴）" % i, flush=True)
            ob["yaw"] = float(o["rot"][1]) if isinstance(o["rot"], list) and len(o["rot"]) > 1 else 0.0
        ob["pos"] = [float(v) for v in ob["pos"]]
        ob["scale"] = float(ob["scale"])
        ob["yaw"] = float(ob["yaw"])
        ob["type"] = t
        ob["name"] = "obj_%02d_%s" % (i, t)
        objs.append(ob)
    sc["objects"] = objs

    cam = sc["camera"]
    cam["aim"] = [float(v) for v in cam.get("aim", [0, 1, 0])]
    for k in ("radius", "height", "fov", "turns"):
        cam[k] = float(cam[k])
    if not (1.0 <= cam["fov"] <= 170.0):
        raise SceneError("camera.fov 须在 1-170 度: %s" % cam["fov"])
    ld = [float(v) for v in sc["light"]["dir"]]
    n = math.sqrt(sum(v * v for v in ld)) or 1.0
    sc["light"]["dir"] = [v / n for v in ld]
    return sc


def yup_to_zup(v):
    """右手 Y-up → 右手 Z-up： (x, y, z) → (x, -z, y)"""
    return [v[0], -v[2], v[1]]


def bake(sc, backend):
    """把场景烘焙成该后端完全显式的 job：坐标已转换、数字已定死。"""
    j = copy.deepcopy(sc)
    j.pop("engine", None)
    if backend == "blender":
        # 位置 / 相机目标 / 光源方位全部换到 Z-up
        for o in j["objects"]:
            o["pos"] = yup_to_zup(o["pos"])
        j["camera"]["aim"] = yup_to_zup(j["camera"]["aim"])
        j["light"]["dir"] = yup_to_zup(j["light"]["dir"])
        # Y-up 绕 +Y 的 yaw θ 在 Z-up 里等于绕 +Z 的 +θ（推导见 README）
    j["_backend"] = backend  # 仅用于日志，不写进任何成片
    return j


def write_baked(sc, backend, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(bake(sc, backend), f, ensure_ascii=False, indent=2)
    return path
