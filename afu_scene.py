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
import os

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
    # keys 存在时（>=2 个关键帧）忽略 radius/height/turns，改走关键帧轨道
    "camera": {"radius": 6.0, "height": 2.6, "fov": 42.0, "turns": 0.35,
               "aim": [0.0, 1.0, 0.0], "keys": None, "ease": "smooth"},
    "world": {
        "background": [0.039, 0.043, 0.051],
        "ambient_color": [0.62, 0.71, 1.0], "ambient_energy": 0.55,
        "fog": {"color": [0.039, 0.043, 0.051], "start": 18.0, "end": 90.0},
    },
    "light": {"dir": [0.52, 0.78, -0.35], "energy": 2.4, "color": [1.0, 1.0, 1.0], "softness": 1.5},
    "ground": {"color": [0.106, 0.118, 0.137], "roughness": 0.92, "size": 400.0},
    "render": {"samples": 32, "threads": 4, "sanitize": True, "supersample": 1},
    # 音轨：null 或 {"src": "/abs/a.wav", "offset": 0.0, "volume": 1.0,
    #               "fade_in": 0.0, "fade_out": 0.0}；也可直接写字符串路径
    "audio": None,
    # 2D 文字/字幕层，见 afu_overlay.py 顶部说明
    "overlay": None,
    "objects": [],
}

OBJ_DEFAULTS = {"type": "cube", "pos": [0.0, 1.0, 0.0], "scale": 1.0, "yaw": 0.0,
                "color": [0.6, 0.6, 0.6], "roughness": 0.42, "metalness": 0.1,
                # 导入模型的材质：keep=用文件自带材质，override=用上面的 color/roughness/metalness
                "material": "keep"}
OBJ_KNOWN = set(OBJ_DEFAULTS) | {"src", "rot"}  # src 给 glb/obj/fbx/stl；rot 仅用于出废弃提示

MESH_TYPES = ("obj", "fbx", "stl")   # 进配方时先转 glb，后端只认 glb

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
    """读 scene.json → 补全默认值 → 校验。返回完整场景 dict。

    场景里所有文件路径（objects[].src / audio.src / overlay.srt）都可以写相对路径，
    相对的是 **scene.json 自己所在的目录**。这样整个仓库搬走/别人 clone 都能直接跑。
    """
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    base_dir = os.path.dirname(os.path.abspath(path))

    def _rel(p):
        if not p:
            return p
        p = os.path.expanduser(str(p))
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(base_dir, p))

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
        if ob.get("src"):
            ob["src"] = _rel(ob["src"])
            if not os.path.isfile(ob["src"]):
                raise SceneError("objects[%d] src 不存在: %s" % (i, ob["src"]))
        t = str(ob["type"]).lower()
        if t == "glb":
            if not ob.get("src"):
                raise SceneError("objects[%d] glb 缺 src" % i)
            ob["geom"] = {}
        elif t in MESH_TYPES:
            # obj/fbx/stl：先转 glb（带缓存），后端只看得到 glb
            if not ob.get("src"):
                raise SceneError("objects[%d] %s 缺 src" % (i, t))
            import afu_mesh
            try:
                ob["src"] = afu_mesh.to_glb(ob["src"], quiet=True)
            except RuntimeError as e:
                raise SceneError("objects[%d] %s" % (i, e))
            print("[scene] objects[%d] %s 已转 glb: %s" % (i, t, os.path.basename(ob["src"])), flush=True)
            t = "glb"
            ob["geom"] = {}
        elif t in GEOMETRY:
            ob["geom"] = dict(GEOMETRY[t])
        else:
            raise SceneError("objects[%d] 未知类型 %r（支持: %s）" % (
                i, t, ", ".join(GEOMETRY) + ", glb, " + "/".join(MESH_TYPES)))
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
    keys = cam.get("keys")
    if keys is not None:
        if not isinstance(keys, list) or len(keys) < 2:
            raise SceneError("camera.keys 至少 2 个关键帧")
        norm = []
        for i, k in enumerate(keys):
            if not isinstance(k, dict):
                raise SceneError("camera.keys[%d] 不是对象" % i)
            if "pos" not in k:
                raise SceneError("camera.keys[%d] 缺 pos" % i)
            kk = {"t": float(k.get("t", 0.0 if i == 0 else 1.0)),
                  "pos": [float(v) for v in k["pos"]],
                  "aim": [float(v) for v in k.get("aim", cam["aim"])],
                  "fov": float(k.get("fov", cam["fov"]))}
            if not (0.0 <= kk["t"] <= 1.0):
                raise SceneError("camera.keys[%d].t 须在 0-1: %s（t 是整段片子的归一化进度）" % (i, kk["t"]))
            for f in ("pos", "aim"):
                if len(kk[f]) != 3:
                    raise SceneError("camera.keys[%d].%s 要 3 个数" % (i, f))
            if not (1.0 <= kk["fov"] <= 170.0):
                raise SceneError("camera.keys[%d].fov 须在 1-170 度: %s" % (i, kk["fov"]))
            norm.append(kk)
        norm.sort(key=lambda x: x["t"])
        if norm[0]["t"] > 0.0:
            norm.insert(0, dict(norm[0], t=0.0))
        if norm[-1]["t"] < 1.0:
            norm.append(dict(norm[-1], t=1.0))
        cam["keys"] = norm
        if str(cam.get("ease", "smooth")).lower() not in ("linear", "smooth"):
            raise SceneError("camera.ease 只支持 linear / smooth")
        print("[scene] 相机走关键帧轨道（%d 个关键帧，%s）" % (len(norm), cam.get("ease")), flush=True)

    ss = int(sc["render"].get("supersample") or 1)
    if ss not in (1, 2, 3):
        raise SceneError("render.supersample 只支持 1/2/3（当前 %s）" % ss)
    sc["render"]["supersample"] = ss

    au = sc.get("audio")
    if isinstance(au, str):
        au = {"src": au}
    if au:
        if not isinstance(au, dict) or not au.get("src"):
            raise SceneError("audio 要写成 {src: /abs/a.wav, offset, volume, fade_in, fade_out}")
        au = dict({"offset": 0.0, "volume": 1.0,
                   "fade_in": 0.0, "fade_out": 0.0}, **au)
        au["src"] = _rel(au["src"])
        if not os.path.isfile(au["src"]):
            raise SceneError("audio.src 不存在: " + au["src"])
        sc["audio"] = au

    ov = sc.get("overlay")
    if ov:
        if not isinstance(ov, dict):
            raise SceneError("overlay 要写成 {text: [...], srt: /abs/a.srt}")
        if ov.get("srt"):
            ov["srt"] = _rel(ov["srt"])
        if ov.get("srt") and not os.path.isfile(ov["srt"]):
            raise SceneError("overlay.srt 不存在: " + str(ov["srt"]))
        if not ov.get("text") and not ov.get("srt"):
            raise SceneError("overlay 里既没有 text 也没有 srt")
        import afu_overlay
        n = len(afu_overlay.build_items(sc))
        if not n:
            raise SceneError("overlay 没解析出任何一条文字")
        print("[scene] 文字层 %d 条" % n, flush=True)
    ld = [float(v) for v in sc["light"]["dir"]]
    n = math.sqrt(sum(v * v for v in ld)) or 1.0
    sc["light"]["dir"] = [v / n for v in ld]
    return sc


def yup_to_zup(v):
    """右手 Y-up → 右手 Z-up： (x, y, z) → (x, -z, y)"""
    return [v[0], -v[2], v[1]]


def _lerp(a, b, u):
    return [a[i] + (b[i] - a[i]) * u for i in range(3)]


def camera_frames(cam, total):
    """把关键帧轨道展开成逐帧 {pos, aim, fov}。单一来源：三个后端都吃这份数组。

    插值在 bake 时一次性算完，后端不许自己再插一遍（那是三家必歪的老路）。
    ease: smooth = smoothstep(u) = u²(3-2u)；linear = u。
    """
    keys = cam.get("keys")
    if not keys:
        return None
    smooth = str(cam.get("ease", "smooth")).lower() != "linear"
    out = []
    for i in range(total):
        t = i / float(total)
        seg = 0
        while seg < len(keys) - 2 and t > keys[seg + 1]["t"]:
            seg += 1
        a, b = keys[seg], keys[seg + 1]
        span = max(1e-9, b["t"] - a["t"])
        u = min(1.0, max(0.0, (t - a["t"]) / span))
        if smooth:
            u = u * u * (3.0 - 2.0 * u)
        out.append({"pos": _lerp(a["pos"], b["pos"], u),
                    "aim": _lerp(a["aim"], b["aim"], u),
                    "fov": a["fov"] + (b["fov"] - a["fov"]) * u})
    return out


def bake(sc, backend):
    """把场景烘焙成该后端完全显式的 job：坐标已转换、数字已定死。"""
    j = copy.deepcopy(sc)
    j.pop("engine", None)
    ss = int(j["render"].get("supersample") or 1)
    j["final_width"], j["final_height"] = j["width"], j["height"]
    if ss > 1:
        # 后端按放大尺寸出图，调度器出片前 LANCZOS 缩回 final_*（统一抗锯齿）
        j["width"], j["height"] = j["width"] * ss, j["height"] * ss
    frames = camera_frames(j["camera"], j["frames"])
    if frames:
        j["camera"]["frames"] = frames
    if backend == "blender":
        # 位置 / 相机目标 / 光源方位全部换到 Z-up
        for o in j["objects"]:
            o["pos"] = yup_to_zup(o["pos"])
        j["camera"]["aim"] = yup_to_zup(j["camera"]["aim"])
        j["light"]["dir"] = yup_to_zup(j["light"]["dir"])
        if frames:
            for fr in j["camera"]["frames"]:
                fr["pos"] = yup_to_zup(fr["pos"])
                fr["aim"] = yup_to_zup(fr["aim"])
        # Y-up 绕 +Y 的 yaw θ 在 Z-up 里等于绕 +Z 的 +θ（推导见 README）
    j["_backend"] = backend  # 仅用于日志，不写进任何成片
    return j


def write_baked(sc, backend, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(bake(sc, backend), f, ensure_ascii=False, indent=2)
    return path
