#!/usr/bin/env python3
"""afu-engine: 一份配方（scene.json）出片，引擎是可换的烤箱。

用法:
  afu_engine.py check                          # 体检：各后端是否可用
  afu_engine.py example > scene.json           # 打印示例配方
  afu_engine.py run scene.json                 # 默认后端出片
  afu_engine.py run scene.json --backend godot # 指定后端（blender|three|godot）
  afu_engine.py verify scene.json              # 三后端各出一份 + 逐帧比对（验收）
  afu_engine.py diff a.mp4 b.mp4 --size 640x360  # 两份成片的像素差
  afu_engine.py map out/<name>                 # 看 t1/t2/t3 对应哪个后端（内部用）

scene.json 的规范见 afu_scene.py 顶部：Y-up 右手系、fov 为垂直视角、颜色为线性 RGB。
scene.json 里不写引擎名——引擎由 --backend 决定。
"""
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import afu_scene          # noqa: E402  配方解析 / 烘焙 / 单一几何来源
import afu_sanitize      # noqa: E402  出片后处理：抹引擎与编码器指纹

BACKENDS = os.path.join(ROOT, "backends")
VENDOR = os.path.join(ROOT, "vendor")


def _prefer(*cands):
    """自包含优先：先找 vendor/，找不到再回落系统路径。"""
    for c in cands:
        if c and (os.path.isfile(c) or os.path.isdir(c)):
            return c
    return cands[-1]


BLENDER = _prefer(os.path.join(VENDOR, "blender", "blender"),
                  "/opt/data/tools/blender/blender")
THREE_RENDER = _prefer(os.path.join(VENDOR, "three-render"),
                       "/opt/data/projects/three-render")
GODOT_MIN_SHADOW = (4, 3, 0)
GODOT_SEARCH_DIRS = [os.path.join(VENDOR, "godot"),
                     "/home/yaisby/work/tools/godot43", "/home/yaisby/work/tools/godot",
                     "/home/yaisby/work/tools", "/opt/data/tools"]
ALL_BACKENDS = ("three", "blender", "godot")
NEUTRAL = ("t1", "t2", "t3")     # 对外文件名，不泄露引擎
_godot_cache = []


# ---------------- Godot 探测 ----------------
def _godot_version(path):
    try:
        r = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=20)
    except Exception:
        return None
    m = __import__("re").search(r"(\d+)\.(\d+)(?:\.(\d+))?",
                                ((r.stdout or "") + " " + (r.stderr or "")).strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)), m.group(0)


def resolve_godot(refresh=False):
    global _godot_cache
    if _godot_cache and not refresh:
        return _godot_cache[0]
    env = os.environ.get("AFU_GODOT")
    if env and os.path.isfile(env) and os.access(env, os.X_OK):
        v = _godot_version(env)
        if v:
            if v[0] < GODOT_MIN_SHADOW:
                print("[warn] AFU_GODOT=%s 版本 %s 低于 4.3，阴影可能不出图" % (env, v[1]), file=sys.stderr)
            _godot_cache = [(env, v[0], v[1])]
            return _godot_cache[0]
        print("[warn] AFU_GODOT=%s 不可用，改为自动探测" % env, file=sys.stderr)
    found = []
    for d in GODOT_SEARCH_DIRS:
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            p = os.path.join(d, f)
            if f.lower().startswith("godot") and os.path.isfile(p) and os.access(p, os.X_OK):
                v = _godot_version(p)
                if v:
                    found.append((p, v[0], v[1]))
    found.sort(key=lambda x: x[1], reverse=True)
    if not found:
        _godot_cache = [(None, None, None)]
        return _godot_cache[0]
    pick = found[0]
    if pick[1] < GODOT_MIN_SHADOW:
        print("[warn] 只找到 Godot %s，低于 4.3，阴影可能不出图" % pick[2], file=sys.stderr)
    _godot_cache = [pick]
    return pick


def probe():
    gp, gv, gs = resolve_godot()
    return {
        "blender": os.path.isfile(BLENDER) and os.access(BLENDER, os.X_OK),
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "node": bool(shutil.which("node")),
        "three.js": os.path.isdir(os.path.join(THREE_RENDER, "node_modules", "three")),
        "chrome-headless-shell": os.path.isdir(os.path.join(THREE_RENDER, "chrome")),
        "godot(%s)" % (gs or "未找到"): bool(gp),
        "xvfb": bool(shutil.which("xvfb-run")),
        "godot工程": os.path.isfile(os.path.join(BACKENDS, "godot", "main.tscn")),
    }


def check():
    p = probe()
    print("afu-engine 体检")
    for k, v in p.items():
        print(("  [OK]   " if v else "  [MISS] ") + k)
    print("\n可用后端: " + "  ".join("%s=%s" % (b, available(b)) for b in ALL_BACKENDS))
    return 0


def available(b):
    p = probe()
    ff = p["ffmpeg"]
    if b == "blender":
        return p["blender"] and ff
    if b == "three":
        return p["node"] and p["three.js"] and p["chrome-headless-shell"] and ff
    if b == "godot":
        return any(k.startswith("godot(") and v for k, v in p.items()) and p["xvfb"] and p["godot工程"] and ff
    return False


def example_scene():
    return {
        "name": "cake",
        "width": 640, "height": 360, "fps": 24, "seconds": 3.0,
        "camera": {"radius": 6.0, "height": 2.6, "fov": 42, "turns": 0.35, "aim": [0, 1.0, 0]},
        "world": {"background": [0.039, 0.043, 0.051], "ambient_color": [0.62, 0.71, 1.0],
                  "ambient_energy": 0.55, "fog": {"color": [0.039, 0.043, 0.051], "start": 18, "end": 90}},
        "light": {"dir": [0.52, 0.78, -0.35], "energy": 2.4, "color": [1, 1, 1], "softness": 1.5},
        "ground": {"color": [0.106, 0.118, 0.137], "roughness": 0.92, "size": 400},
        "render": {"samples": 24, "threads": 4, "sanitize": True},
        "objects": [
            {"type": "cube", "pos": [0, 1.0, 0], "scale": 1.2, "color": [0.55, 0.65, 0.85]},
            {"type": "sphere", "pos": [2, 0.9, 0], "scale": 0.9, "color": [0.9, 0.6, 0.35]},
            {"type": "torus", "pos": [-2, 0.8, 0], "scale": 1.0, "color": [0.45, 0.8, 0.6], "yaw": 30},
        ],
    }


# ---------------- 渲染 ----------------
def render(sc, backend, outdir, tag=None):
    """渲染一个后端，返回成片路径。sc 是 afu_scene.load 的完整场景。"""
    name = sc["name"]
    frames = os.path.join(outdir, "frames")
    os.makedirs(frames, exist_ok=True)
    for f in os.listdir(frames):
        os.remove(os.path.join(frames, f))
    baked_path = os.path.join(outdir, "job.baked.json")
    afu_scene.write_baked(sc, backend, baked_path)
    job = json.load(open(baked_path, encoding="utf-8"))

    t0 = time.time()
    env = None
    if backend == "blender":
        cmd = [BLENDER, "-b", "--factory-startup", "--python",
               os.path.join(BACKENDS, "blender_scene.py"), "--", baked_path, frames]
    elif backend == "three":
        cmd = ["node", os.path.join(BACKENDS, "three_scene.mjs"), baked_path, frames]
    elif backend == "godot":
        env = dict(os.environ, LIBGL_ALWAYS_SOFTWARE="1")
        w, h = sc["width"], sc["height"]
        gp = resolve_godot()[0]
        if not gp:
            raise SystemExit("找不到 Godot")
        cmd = ["taskset", "-c", "0-3", "xvfb-run", "-a", "-s", "-screen 0 %dx%dx24" % (w, h),
               gp, "--path", os.path.join(BACKENDS, "godot"), "--rendering-driver", "opengl3",
               "--resolution", "%dx%d" % (w, h), "--", baked_path, frames]
    else:
        raise SystemExit("未知后端: %s" % backend)

    # Godot 偶尔在 DONE 之后不退出（实测会挂住），所以给硬超时；
    # 超时但有全套帧，就当成功（帧齐即产物齐）。
    budget = 90 + sc["frames"] * 6
    timed_out = False
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=budget)
        out, err, rc = r.stdout, r.stderr, r.returncode
    except subprocess.TimeoutExpired as e:
        timed_out = True
        out = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = (e.stderr or b"").decode("utf-8", "replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        rc = 0 if "DONE" in out else -1
    log = os.path.join(outdir, "render.log")
    with open(log, "w", encoding="utf-8") as f:
        f.write(out + "\n" + err)
    if timed_out and rc == 0:
        print("[%s] 进程没自退（已杀），但渲染已完成" % backend, file=sys.stderr)
    if rc != 0:
        print(out[-2500:])
        print(err[-2500:], file=sys.stderr)
        raise SystemExit("[%s] 渲染失败 rc=%s（日志 %s）" % (backend, rc, log))

    pngs = sorted(f for f in os.listdir(frames) if f.lower().endswith(".png"))
    if not pngs:
        raise SystemExit("[%s] 渲染完但没出帧" % backend)
    if len(pngs) != sc["frames"]:
        print("[%s] 出帧 %d，配方要求 %d" % (backend, len(pngs), sc["frames"]), file=sys.stderr)

    if sc["render"].get("sanitize", True):
        dropped = set()
        for f in pngs:
            d, err = afu_sanitize.scrub_png(os.path.join(frames, f))
            if err:
                raise SystemExit("[%s] 帧清理失败 %s: %s" % (backend, f, err))
            dropped.update(d or [])
    rtime = time.time() - t0

    stem = tag or name
    video = os.path.join(outdir, stem + ".mp4")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(sc["fps"]),
           "-i", os.path.join(frames, "%04d.png"),
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
           "-map_metadata", "-1", "-fflags", "+bitexact", video]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if r.returncode != 0:
        print(r.stderr[-2500:], file=sys.stderr)
        raise SystemExit("[%s] 合成失败" % backend)
    if sc["render"].get("sanitize", True):
        acts, err = afu_sanitize.mp4_scrub(video)
        if err:
            raise SystemExit("[%s] 成片清理失败: %s" % (backend, err))

    print("[%s] %d 帧 %.1fs -> %s (%.0f KB)" % (backend, len(pngs), rtime,
          os.path.basename(video), os.path.getsize(video) / 1024), flush=True)
    return video


def run(scene_path, backend=None):
    sc = afu_scene.load(scene_path)
    backend = backend or "three"
    outdir = os.path.join(ROOT, "out", sc["name"])
    os.makedirs(outdir, exist_ok=True)
    v = render(sc, backend, outdir)
    print("完成: " + v)
    return v


# ---------------- 比对 ----------------
def decode(video, w, h):
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True)
    if r.returncode != 0:
        raise SystemExit("解码失败 %s: %s" % (video, r.stderr[-500:].decode("utf-8", "replace")))
    a = np.frombuffer(r.stdout, dtype=np.uint8)
    n = a.size // (w * h * 3)
    if n == 0:
        raise SystemExit("解码出 0 帧: " + video)
    return a[:n * w * h * 3].reshape(n, h, w, 3).astype(np.int16)


def diff_pair(a, b, w, h):
    import numpy as np
    A, B = decode(a, w, h), decode(b, w, h)
    n = min(len(A), len(B))
    d = np.abs(A[:n] - B[:n])
    per_frame = d.reshape(n, -1).mean(axis=1)
    flat = d.ravel()
    return {
        "frames": n, "mean": float(flat.mean()), "p95": float(np.percentile(flat, 95)),
        "max": int(d.max()), "worst_frame": int(np.argmax(per_frame)),
        "worst_mean": float(per_frame.max()),
    }, per_frame


def cmd_diff(argv):
    if len(argv) < 2:
        raise SystemExit("用法: diff a.mp4 b.mp4 [--size WxH]")
    size = "640x360"
    if "--size" in argv:
        size = argv[argv.index("--size") + 1]
    w, h = (int(x) for x in size.lower().split("x"))
    st, per = diff_pair(argv[0], argv[1], w, h)
    print("帧数 %d  平均像素差 %.2f/255  P95 %.1f  最大 %d  最差第 %d 帧(均值 %.2f)" % (
        st["frames"], st["mean"], st["p95"], st["max"], st["worst_frame"], st["worst_mean"]))
    return st


# ---------------- 验收：三后端同一配方 ----------------
MEAN_PASS = 6.0
P95_PASS = 22.0


def verify(scene_path):
    import itertools
    sc = afu_scene.load(scene_path)
    outdir = os.path.join(ROOT, "out", sc["name"])
    os.makedirs(outdir, exist_ok=True)
    usable = [b for b in ALL_BACKENDS if available(b)]
    if len(usable) < 2:
        raise SystemExit("可用后端不足 2 个: %s" % usable)
    mapping, vids = {}, {}
    for i, b in enumerate(usable):
        tag = NEUTRAL[i]
        mapping[tag] = b
        vids[tag] = render(sc, b, outdir, tag=tag)
    # 内部映射写隐藏文件，成片文件名不泄露引擎
    with open(os.path.join(outdir, ".map.json"), "w", encoding="utf-8") as f:
        json.dump({v: k for k, v in mapping.items()}, f, ensure_ascii=False, indent=2)

    print("\n逐帧比对（%dx%d）" % (sc["width"], sc["height"]))
    ok = True
    for x, y in itertools.combinations(NEUTRAL[:len(usable)], 2):
        st, _ = diff_pair(vids[x], vids[y], sc["width"], sc["height"])
        verdict = "OK" if st["mean"] <= MEAN_PASS and st["p95"] <= P95_PASS else "FAIL"
        if verdict == "FAIL":
            ok = False
        print("  %s vs %s : 均值 %.2f (<=%.1f)  P95 %.1f (<=%.1f)  最大 %d  -> %s" % (
            x, y, st["mean"], MEAN_PASS, st["p95"], P95_PASS, st["max"], verdict))
    print("\n结论: %s" % ("三个后端同配方一致，算蛋糕" if ok else "还不一致，不算蛋糕"))
    print("成片: " + ", ".join(os.path.basename(v) for v in vids.values())
          + "  （对照关系见 out/%s/.map.json）" % sc["name"])
    return 0 if ok else 1


def cmd_map(outdir):
    p = os.path.join(outdir, ".map.json")
    if not os.path.isfile(p):
        raise SystemExit("没有映射文件: " + p)
    m = json.load(open(p, encoding="utf-8"))
    for k, v in m.items():
        print("%s.mp4 -> %s" % (k, v))
    return 0


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if a[0] == "example":
        print(json.dumps(example_scene(), ensure_ascii=False, indent=2))
        return 0
    if a[0] == "check":
        return check()
    if a[0] == "run" and len(a) > 1:
        backend = a[a.index("--backend") + 1] if "--backend" in a else None
        run(a[1], backend)
        return 0
    if a[0] == "verify" and len(a) > 1:
        return verify(a[1])
    if a[0] == "diff":
        return 0 if cmd_diff(a[1:]) else 0
    if a[0] == "map" and len(a) > 1:
        return cmd_map(a[1])
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
