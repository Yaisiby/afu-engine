#!/usr/bin/env python3
"""afu-engine: 可切换渲染后端的出片调度器。

同一份场景配方（scene.json）可交由 Blender、three.js 或 Godot 渲染，
帧序列统一经 ffmpeg 合成视频。

用法:
  afu_engine.py check                          # 检查各后端可用性
  afu_engine.py example > scene.json           # 输出示例配方
  afu_engine.py run scene.json                 # 使用默认后端出片
  afu_engine.py run scene.json --backend godot # 指定后端（blender|three|godot）
  afu_engine.py verify scene.json              # 三后端各出一份并逐帧比对（验收）
  afu_engine.py diff a.mp4 b.mp4 --size 640x360  # 计算两份成片的像素差
  afu_engine.py map out/<name>                 # 查看 t1/t2/t3 对应的后端（调试用）

scene.json 的规范见 afu_scene.py 顶部：Y-up 右手系、fov 为垂直视角、颜色为线性 RGB。
配方中不包含引擎字段，后端由 --backend 指定。
"""
import json
import os
import shutil
import subprocess
import sys
import time

# 依赖预检查：缺失时给出安装指引并退出，避免直接抛出 traceback
try:
    import numpy  # noqa: F401
    import PIL    # noqa: F401
except ImportError as _e:
    sys.exit(
        "afu-engine: 缺 Python 依赖 %r\n"
        "  Debian/Ubuntu: sudo apt install -y python3-numpy python3-pil\n"
        "  其它系统:      %s -m pip install -r requirements.txt\n"
        "  或者先跑 ./install.sh，它会把缺的东西点名出来\n"
        % (_e.name, sys.executable)
    )

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import afu_scene          # noqa: E402  配方解析 / 烘焙 / 单一几何来源
import afu_sanitize      # noqa: E402  出片后处理：抹引擎与编码器指纹
import afu_paths         # noqa: E402  路径解析：vendor 优先，系统路径兜底
import afu_overlay       # noqa: E402  文字/字幕层 + 超采样降采样

BACKENDS = afu_paths.BACKENDS
VENDOR = afu_paths.VENDOR
BLENDER = afu_paths.BLENDER
THREE_RENDER = afu_paths.THREE_RENDER
GODOT_SEARCH_DIRS = afu_paths.GODOT_SEARCH_DIRS
resolve_godot = afu_paths.resolve_godot
NEUTRAL = ("t1", "t2", "t3")     # 对外文件名，不泄露引擎
_backends = []


# ---------------- 后端发现（插件式） ----------------
def discover_backends(refresh=False):
    """扫 backends/*_backend.py，每个模块自报 NAME/LABEL/check/command。

    加新后端 = 往 backends/ 丢一个 <名字>_backend.py，不用改这个文件。
    """
    global _backends
    if _backends and not refresh:
        return _backends
    import importlib
    found = {}
    if os.path.isdir(BACKENDS):
        for f in sorted(os.listdir(BACKENDS)):
            if not f.endswith("_backend.py"):
                continue
            mod_name = "backends." + f[:-3]
            try:
                m = importlib.import_module(mod_name)
            except Exception as e:
                print("[warn] 后端文件 %s 加载失败: %s" % (f, e))
                continue
            missing = [a for a in ("NAME", "LABEL", "check", "command") if not hasattr(m, a)]
            if missing:
                print("[warn] 后端 %s 没实现 %s，跳过" % (f, "/".join(missing)))
                continue
            found[m.NAME] = m
    _backends = found
    return found


def backend_names():
    return list(discover_backends())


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
    print("afu-engine 环境检查")
    for k, v in p.items():
        print(("  [OK]   " if v else "  [MISS] ") + k)
    ff = bool(shutil.which("ffmpeg"))
    ctx = afu_paths.context()
    print("\n后端（backends/*_backend.py 自动发现，共 %d 个）:" % len(discover_backends()))
    for name, m in discover_backends().items():
        ok, miss = m.check(ctx)
        if not ff:
            ok, miss = False, miss + ["ffmpeg（apt install ffmpeg）"]
        print(("  [OK]   " if ok else "  [MISS] ") + "%-8s %s" % (name, m.LABEL))
        for x in miss:
            print("           缺: " + x)
    print("\n可用后端: " + "  ".join("%s=%s" % (b, available(b)) for b in backend_names()))
    print("\n能力:")
    caps = []
    try:
        import PIL  # noqa: F401
        caps.append(("字幕/文字层", afu_overlay.font_ok(), "PIL + 中文字体"))
    except Exception:
        caps.append(("字幕/文字层", False, "pip install pillow + 装 Noto Sans CJK"))
    try:
        enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"],
                             capture_output=True, text=True).stdout
    except Exception:
        enc = ""
    caps.append(("音轨混入", " aac " in enc or "aac " in enc, "ffmpeg aac 编码器"))
    caps.append(("模型导入(obj/fbx/stl)", os.path.isfile(afu_paths.BLENDER), "Blender 转换 → glb 缓存"))
    caps.append(("镜头关键帧", True, "bake 时展开成逐帧"))
    caps.append(("超采样", True, "render.supersample=2/3"))
    for name, ok, how in caps:
        print(("  [OK]   " if ok else "  [MISS] ") + "%-22s %s" % (name, how))
    return 0


def available(b):
    reg = discover_backends()
    if b not in reg:
        return False
    if not shutil.which("ffmpeg"):
        return False
    ok, _ = reg[b].check(afu_paths.context())
    return ok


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
def mux_audio(video, sc):
    """把音轨混进已成片的 mp4（视频流直接 copy，不重编码）。"""
    au = sc["audio"]
    dur = sc["frames"] / float(sc["fps"])
    vol = float(au.get("volume", 1.0))
    off = max(0.0, float(au.get("offset", 0.0)))
    fi = max(0.0, float(au.get("fade_in", 0.0)))
    fo = max(0.0, float(au.get("fade_out", 0.0)))
    chain = ["asetpts=PTS-STARTPTS", "volume=%.3f" % vol]
    if fi > 0:
        chain.append("afade=t=in:st=0:d=%.3f" % min(fi, dur))
    if off > 0:
        chain.append("adelay=%d|%d" % (int(off * 1000), int(off * 1000)))
    chain.append("apad")                      # 音频比片子短就补静音
    if fo > 0:
        chain.append("afade=t=out:st=%.3f:d=%.3f" % (max(0.0, dur - fo), min(fo, dur)))
    fc = "[1:a]" + ",".join(chain) + "[a]"
    tmp = video + ".aud.mp4"
    src_args = ["-stream_loop", "-1"] if au.get("loop") else []
    cmd = (["ffmpeg", "-y", "-loglevel", "error", "-i", video]
           + src_args + ["-i", au["src"],
           "-filter_complex", fc, "-map", "0:v:0", "-map", "[a]",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
           "-shortest", "-map_metadata", "-1", "-fflags", "+bitexact",
           # AAC 编码器默认往第一帧写 "Lavc60.x" 版本串（藏在 mdat 里，
           # filter_units 删不掉），必须 +bitexact 才不生
           "-flags:a", "+bitexact", tmp])
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise SystemExit("音轨混入失败: " + (r.stderr or "")[-800:])
    os.replace(tmp, video)
    print("[audio] %s %.2fs vol=%.2f off=%.2f fade=%.2f/%.2f" % (
        os.path.basename(au["src"]), dur, vol, off, fi, fo), flush=True)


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
    reg = discover_backends()
    if backend not in reg:
        raise SystemExit("未知后端: %s（已发现: %s）" % (backend, ", ".join(reg) or "无"))
    adapter = reg[backend]
    ok, miss = adapter.check(afu_paths.context())
    if not ok:
        raise SystemExit("[%s] 后端不可用，缺: %s" % (backend, "; ".join(miss)))
    cmd, extra_env = adapter.command(sc, baked_path, frames, afu_paths.context())
    # 后端给的是「额外」环境变量，必须叠在 os.environ 上，不能整个替换（否则丢 PATH）
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)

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

    ss = int(sc["render"].get("supersample") or 1)
    if ss > 1:
        afu_overlay.downscale(frames, sc["width"], sc["height"])
    if sc.get("overlay"):
        afu_overlay.apply(frames, sc)
        pngs = sorted(f for f in os.listdir(frames) if f.lower().endswith(".png"))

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
    if sc.get("audio"):
        mux_audio(video, sc)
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
    usable = [b for b in backend_names() if available(b)]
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
