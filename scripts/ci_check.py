#!/usr/bin/env python3
"""CI 出片检查：三后端各自出了一份 mp4，这里断言"片子真出来了"而不是"命令没报错"。

用法：
    python3 scripts/ci_check.py --dir /tmp/ci --frames 8 --size 320x180

检查项：
  1. 每份都有：宽高对、帧数对、时长对、h264、能解码
  2. 每份都不是黑屏/空屏（逐帧标准差 > MIN_STD）
  3. 跨后端同一配方：平均像素差 <= MAX_MEAN、P95 <= MAX_P95
     —— 阈值放得宽，只拦"整体坏了"（黑屏、相机跑飞、模型丢失），
        不拦已知的跨引擎光照差异（README「待办」里那条）

退出码：0 全过 / 1 有硬失败。
"""
import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MIN_STD = 6.0        # 整帧标准差下限：纯色/黑屏会远低于这个
MAX_MEAN = 20.0      # 跨后端平均像素差上限（当前实测 4~9）
MAX_P95 = 60.0


def ffprobe(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_streams", "-show_format", "-of", "json", path],
        capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("ffprobe 失败: %s\n%s" % (path, r.stderr[-400:]))
    j = json.loads(r.stdout)
    s = j["streams"][0]
    return {
        "w": int(s["width"]), "h": int(s["height"]),
        "codec": s.get("codec_name", "?"),
        "frames": int(s.get("nb_frames") or 0),
        "duration": float(j["format"].get("duration") or 0.0),
        "pix_fmt": s.get("pix_fmt", "?"),
    }


def frames_array(path, w, h):
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"],
                       capture_output=True)
    if r.returncode != 0:
        raise SystemExit("解码失败: %s\n%s" % (path, r.stderr[-400:].decode("utf-8", "replace")))
    a = np.frombuffer(r.stdout, dtype=np.uint8)
    n = a.size // (w * h * 3)
    if n == 0:
        raise SystemExit("解码出 0 帧: " + path)
    return a[:n * w * h * 3].reshape(n, h, w, 3).astype("float32")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="放 <backend>.mp4 的目录")
    ap.add_argument("--frames", type=int, required=True)
    ap.add_argument("--size", default="320x180")
    ap.add_argument("--fps", type=float, default=None, help="给了就校时长")
    a = ap.parse_args()

    w, h = (int(x) for x in a.size.lower().split("x"))
    backs = [b for b in ("blender", "godot", "three")
             if os.path.isfile(os.path.join(a.dir, b + ".mp4"))]
    if len(backs) < 2:
        raise SystemExit("至少要有 2 个成片才比，实际: %s" % backs)

    bad = []
    print("== 单份检查 ==")
    for b in backs:
        p = os.path.join(a.dir, b + ".mp4")
        info = ffprobe(p)
        arr = frames_array(p, w, h)
        std = float(arr.std())
        mean = float(arr.mean())
        ok = True
        if (info["w"], info["h"]) != (w, h):
            ok = False
            print("  [FAIL] %-8s 尺寸 %dx%d，期望 %dx%d" % (b, info["w"], info["h"], w, h))
        if len(arr) != a.frames:
            ok = False
            print("  [FAIL] %-8s 解码出 %d 帧，期望 %d" % (b, len(arr), a.frames))
        if info["frames"] and info["frames"] != a.frames:
            ok = False
            print("  [FAIL] %-8s 容器标称 %d 帧，期望 %d" % (b, info["frames"], a.frames))
        if info["codec"] != "h264":
            ok = False
            print("  [FAIL] %-8s 编码是 %s，期望 h264" % (b, info["codec"]))
        if std < MIN_STD:
            ok = False
            print("  [FAIL] %-8s 画面几乎是纯色（std %.2f < %.1f）" % (b, std, MIN_STD))
        if a.fps:
            want = a.frames / a.fps
            if abs(info["duration"] - want) > 0.25:
                ok = False
                print("  [FAIL] %-8s 时长 %.2fs，期望 %.2fs" % (b, info["duration"], want))
        print("  %s %-8s %dx%d %s %d 帧 %.2fs std=%.1f mean=%.1f size=%dKB" % (
            "[OK]  " if ok else "[FAIL]", b, info["w"], info["h"], info["codec"],
            len(arr), info["duration"], std, mean, os.path.getsize(p) // 1024))
        if not ok:
            bad.append(b)

    print("== 跨后端（同一份配方）==")
    import afu_engine
    import itertools
    pairs = list(itertools.combinations(backs, 2))
    for x, y in pairs:
        st, _ = afu_engine.diff_pair(os.path.join(a.dir, x + ".mp4"),
                                     os.path.join(a.dir, y + ".mp4"), w, h)
        ok = st["mean"] <= MAX_MEAN and st["p95"] <= MAX_P95
        print("  %s %-8s vs %-8s 均值 %.2f (<=%.0f)  P95 %.1f (<=%.0f)  最大 %d" % (
            "[OK]  " if ok else "[FAIL]", x, y, st["mean"], MAX_MEAN,
            st["p95"], MAX_P95, st["max"]))
        if not ok:
            bad.append("%s-vs-%s" % (x, y))

    print("\n结论: " + ("全部通过" if not bad else "失败: " + ", ".join(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
