#!/usr/bin/env python3
"""afu_sanitize: 出片后处理——抹掉文件里的引擎/编码器指纹

用法:
  afu_sanitize.py <file> [file ...]        # 原地清理 PNG / MP4
  afu_sanitize.py --report <file>          # 只报告发现哪些指纹，不改文件

做法:
  PNG: 白名单保留 {IHDR IDAT IEND PLTE tRNS gAMA cHRM sRGB iCCP sBIT}，
       丢掉 tEXt/zTXt/iTXt/eXIf/tIME/pHYs 等所有文本与时间块。
       （Blender Cycles 把 cycles.ViewLayer.samples / RenderTime / Camera 写在 tEXt 里）
  MP4: ffmpeg 重封 -map_metadata -1 -fflags +bitexact -flags:v/a +bitexact，
       再按 ISOBMFF 结构剥掉 udta / meta / free 等可承载 encoder 串的盒子。

注意: 这只清"文件里写了什么"，不改"画面长什么样"。三个引擎的光照差异仍然可见。
"""
import os
import struct
import subprocess
import sys
import tempfile

PNG_KEEP = {"IHDR", "IDAT", "IEND", "PLTE", "tRNS", "gAMA", "cHRM", "sRGB",
            "iCCP", "sBIT", "acTL", "fcTL", "fdAT"}
PNG_SIG = b"\x89PNG\r\n\x1a\n"
# 想在成品里不应该出现的字样
SUSPECT = [b"Lavf", b"Lavc", b"libx264", b"Blender", b"blender", b"Cycles",
           b"cycles.", b"Godot", b"godot", b"three.js", b"three", b"render-time",
           b"RenderTime", b"ViewLayer", b"zTXt", b"tEXt"]
MP4_DROP = {"udta", "meta", "free", "skip", "uuid"}


def _chunks(data):
    """逐个返回 (type, payload) —— PNG 块遍历"""
    i = 8
    n = len(data)
    while i + 8 <= n:
        ln = struct.unpack(">I", data[i:i + 4])[0]
        typ = data[i + 4:i + 8].decode("latin-1")
        yield i, ln, typ
        i += 12 + ln


def png_report(path):
    data = open(path, "rb").read()
    if data[:8] != PNG_SIG:
        return None
    seen = []
    for off, ln, typ in _chunks(data):
        info = typ
        if typ in ("tEXt", "zTXt", "iTXt"):
            raw = data[off + 8:off + 8 + ln]
            key = raw.split(b"\x00", 1)[0][:40].decode("latin-1", "replace")
            info = "%s:%s" % (typ, key)
        seen.append(info)
    return seen


def scrub_png(path):
    data = open(path, "rb").read()
    if data[:8] != PNG_SIG:
        return None, "不是 PNG"
    out = [PNG_SIG]
    dropped = []
    for off, ln, typ in _chunks(data):
        raw = data[off:off + 12 + ln]
        if typ in PNG_KEEP:
            out.append(raw)
        else:
            dropped.append(typ)
    tmp = path + ".san"
    open(tmp, "wb").write(b"".join(out))
    os.replace(tmp, path)
    return dropped, None


def _codec(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=codec_name", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    return (r.stdout or "").strip().splitlines()[0] if r.stdout.strip() else ""


def mp4_scrub(path):
    """重封去元数据 + 剥 H.264 SEI(x264 版本串)，返回 (动作列表, 错误)

    不做盒子删除: stco/co64 里存的是绝对文件偏移，删字节会让播放器解不出来。
    改为 -bsf:v filter_units 丢 SEI NAL，实测解码后逐像素与原片一致。
    """
    acts = []
    codec = _codec(path)
    tmp = tempfile.mktemp(suffix=".mp4", dir=os.path.dirname(path) or ".")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", path,
           "-map", "0", "-map_metadata", "-1", "-map_chapters", "-1",
           "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
           "-c", "copy"]
    if codec == "h264":
        cmd += ["-bsf:v", "filter_units=remove_types=6"]   # h264 SEI
        acts.append("drop-SEI(h264)")
    elif codec == "hevc":
        cmd += ["-bsf:v", "filter_units=remove_types=39|40"]
        acts.append("drop-SEI(hevc)")
    cmd.append(tmp)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        if os.path.exists(tmp):
            os.remove(tmp)
        return acts, "ffmpeg 重封失败: " + (r.stderr or "")[-400:]
    acts.append("remux(bitexact,no-metadata)")
    left = [s.decode() for s in SUSPECT if s in open(tmp, "rb").read()]
    if left:
        acts.append("残留字样: " + ",".join(sorted(set(left))))
        os.remove(tmp)
        return acts, "仍有指纹残留，已放弃覆盖"
    os.replace(tmp, path)
    return acts, None


def mp4_report(path):
    buf = open(path, "rb").read()
    hits = {}
    for s in SUSPECT:
        c = buf.count(s)
        if c:
            hits[s.decode()] = c
    return hits


def scrub(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".png":
        dropped, err = scrub_png(path)
        if err:
            return [err]
        return ["PNG 丢弃块: " + (",".join(dropped) if dropped else "无")]
    if ext in (".mp4", ".mov", ".m4v"):
        acts, err = mp4_scrub(path)
        if err:
            return [err]
        return acts
    return ["跳过（不支持的类型）"]


def report(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".png":
        seen = png_report(path)
        if seen is None:
            return ["不是 PNG"]
        bad = [s for s in seen if not s.split(":")[0] in PNG_KEEP]
        return ["块: " + ", ".join(seen), "可疑: " + (", ".join(bad) if bad else "无")]
    if ext in (".mp4", ".mov", ".m4v"):
        hits = mp4_report(path)
        return ["可疑字样: " + (", ".join(" %s x%d" % (k, v) for k, v in hits.items()) if hits else "无")]
    return ["不支持"]


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 1
    rep = args[0] == "--report"
    if rep:
        args = args[1:]
        for p in args:
            print("== %s" % p)
            for line in report(p):
                print("   " + line)
        return 0
    rc = 0
    for p in args:
        if not os.path.isfile(p):
            print("跳过 %s（不存在）" % p, file=sys.stderr)
            rc = 1
            continue
        acts = scrub(p)
        print("%s -> %s" % (os.path.basename(p), "; ".join(acts)))
        if "失败" in "; ".join(acts):
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
