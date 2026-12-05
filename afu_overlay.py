"""afu_overlay: 2D 文字/字幕层（出帧后、编码前，用 PIL 画到每帧上）。

为什么放在调度器这层而不是让三个后端各画一遍 3D 文字：
  * 3D 文字要处理字体、对齐、描边，三家实现必歪；2D 叠加是像素级同一份代码，
    跨引擎一致性天然为 1.0。
  * 代价是文字不参与光照/遮挡（永远是屏幕空间）。要「文字站在场景里」得自己做 3D 模型。

配方写法（scene.json）：
  "overlay": {
     "font": "sans",                       // sans|serif|/abs/xxx.ttf|ttc
     "text": [
       {"text": "阿福引擎", "t": [0, 3.0],            // 秒；省略 t 就是全程
        "x": 0.5, "y": 0.86,                          // 归一化锚点（左上角原点，y 向下）
        "size": 0.07,                                 // 字号 = 0.07 × 画面高
        "color": [1, 1, 1],                           // **sRGB** 0-1（这一层不是线性色彩空间）
        "align": "center",                            // left|center|right
        "shadow": true, "fade": 0.3,                  // 淡入淡出秒数
        "bg": [0, 0, 0, 0.45]}                        // 可选底框
     ],
     "srt": "/abs/movie.srt"               // 也可以直接吃 SRT 字幕
  }
"""
import os
import re

from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = {
    "sans": [("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
             ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
             ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0)],
    "serif": [("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc", 2),
              ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc", 2)],
}
_font_cache = {}


def _font(spec, px):
    key = (spec, px)
    if key in _font_cache:
        return _font_cache[key]
    cands = FONT_CANDIDATES.get(str(spec), []) if spec in FONT_CANDIDATES else [(spec, 0)]
    for path, idx in cands:
        if os.path.isfile(path):
            try:
                f = ImageFont.truetype(path, px, index=idx)
                _font_cache[key] = f
                return f
            except OSError:
                continue
    raise RuntimeError("找不到字体: %r（用 overlay.font 指定 .ttf/.ttc 绝对路径）" % (spec,))


def _srt_blocks(path):
    with open(path, encoding="utf-8-sig") as f:
        raw = f.read().replace("\r\n", "\n").replace("\r", "\n")
    out = []
    for block in re.split(r"\n\s*\n", raw.strip()):
        lines = [x for x in block.split("\n") if x.strip()]
        if not lines:
            continue
        ts = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if ts is None:
            continue
        a, b = [x.strip() for x in lines[ts].split("-->")]
        out.append({"t": [_ts(a), _ts(b)], "text": " ".join(lines[ts + 1:]).strip()})
    return out


def _ts(s):
    s = s.replace(",", ".")
    m = re.match(r"(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)", s)
    if not m:
        return 0.0
    h = int(m.group(1) or 0)
    return h * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def build_items(sc):
    """把 overlay 配置展开成 [{t0,t1,text,...}]，SRT 与手写 text 合并。"""
    ov = sc.get("overlay") or {}
    if not ov:
        return []
    base = {"x": 0.5, "y": 0.88, "size": 0.055, "color": [1.0, 1.0, 1.0],
            "align": "center", "shadow": True, "fade": 0.25, "bg": None,
            "font": ov.get("font") or "sans", "wrap": 0.9, "stroke": 0.0}
    items = []
    srcs = []
    if ov.get("srt"):
        srcs += _srt_blocks(ov["srt"])
    srcs += list(ov.get("text") or [])
    for it in srcs:
        d = dict(base)
        d.update({k: v for k, v in it.items() if k != "t"})
        t = it.get("t")
        d["t0"], d["t1"] = (0.0, 1e9) if not t else (float(t[0]), float(t[1]))
        d["text"] = str(d.get("text", "")).strip()
        if d["text"]:
            items.append(d)
    return items


def _wrap(text, font, max_px):
    lines = []
    for para in text.split("\n"):
        cur = ""
        for ch in para:
            if font.getlength(cur + ch) <= max_px:
                cur += ch
            else:
                lines.append(cur)
                cur = ch
        lines.append(cur)
    return lines


def _frame_items(items, W, H):
    """预先把每条字幕排版成 (t0,t1,lines,font,x,y,color,...)，逐帧只做合成。"""
    plan = []
    for it in items:
        px = max(8, int(round(float(it["size"]) * H)))
        font = _font(it["font"], px)
        lines = _wrap(it["text"], font, float(it["wrap"]) * W)
        asc, desc = font.getmetrics()
        lh = int((asc + desc) * 1.18)
        tw = max(font.getlength(s) for s in lines) if lines else 0
        th = lh * len(lines)
        x = float(it["x"]) * W
        y = float(it["y"]) * H
        if it["align"] == "center":
            x -= tw / 2
        elif it["align"] == "right":
            x -= tw
        plan.append({"t0": it["t0"], "t1": it["t1"], "lines": lines, "font": font,
                     "x": x, "y": y - th, "lh": lh, "tw": tw, "th": th,
                     "color": it["color"], "shadow": it["shadow"], "fade": float(it["fade"]),
                     "bg": it["bg"], "stroke": float(it.get("stroke") or 0) * px / 100.0})
    return plan


def has_overlay(sc):
    return bool(build_items(sc))


def apply(frames_dir, sc, verbose=True):
    """逐帧叠加。帧文件名 NNNN.png，时间 = 序号 / fps。"""
    items = build_items(sc)
    if not items:
        return 0
    names = sorted(f for f in os.listdir(frames_dir) if f.lower().endswith(".png"))
    if not names:
        return 0
    probe = Image.open(os.path.join(frames_dir, names[0]))
    W, H = probe.size
    probe.close()
    plan = _frame_items(items, W, H)
    fps = float(sc["fps"])
    hit = 0
    for n in names:
        idx = int(os.path.splitext(n)[0]) if os.path.splitext(n)[0].isdigit() else names.index(n)
        t = idx / fps
        act = [p for p in plan if p["t0"] <= t <= p["t1"]]
        if not act:
            continue
        path = os.path.join(frames_dir, n)
        img = Image.open(path).convert("RGBA")
        layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
        dr = ImageDraw.Draw(layer)
        for p in act:
            a = 1.0
            f = p["fade"]
            if f > 0:
                a = min(a, max(0.0, min((t - p["t0"]) / f, (p["t1"] - t) / f, 1.0)))
            if a <= 0:
                continue
            col = [float(c) for c in p["color"]]
            fill = (int(col[0] * 255), int(col[1] * 255), int(col[2] * 255), int(255 * a))
            if p["bg"]:
                b = [float(c) for c in p["bg"]]
                pad = int(p["lh"] * 0.28)
                dr.rounded_rectangle([p["x"] - pad, p["y"] - pad,
                                      p["x"] + p["tw"] + pad, p["y"] + p["th"] + pad],
                                     radius=pad, fill=(int(b[0] * 255), int(b[1] * 255),
                                                       int(b[2] * 255), int(b[3] * 255 * a)))
            y = p["y"]
            for s in p["lines"]:
                kw = {}
                if p["shadow"]:
                    off = max(2, int(p["lh"] * 0.045))
                    dr.text((p["x"] + off, y + off), s, font=p["font"],
                            fill=(0, 0, 0, int(190 * a)))
                if p["stroke"] > 0:
                    kw = {"stroke_width": int(round(p["stroke"])), "stroke_fill": (0, 0, 0, fill[3])}
                dr.text((p["x"], y), s, font=p["font"], fill=fill, **kw)
                y += p["lh"]
        img = Image.alpha_composite(img, layer).convert("RGB")
        img.save(path, optimize=False)
        hit += 1
    if verbose:
        print("[overlay] %d/%d 帧叠加了 %d 条文字" % (hit, len(names), len(plan)), flush=True)
    return hit


def font_ok(spec="sans"):
    try:
        _font(spec, 24)
        return True
    except Exception:
        return False


def downscale(frames_dir, W, H, verbose=True):
    """超采样降采样：把大图用 LANCZOS 缩到目标尺寸（统一抗锯齿）。"""
    names = sorted(f for f in os.listdir(frames_dir) if f.lower().endswith(".png"))
    n = 0
    for f in names:
        p = os.path.join(frames_dir, f)
        im = Image.open(p)
        if im.size == (W, H):
            continue
        im.convert("RGB").resize((W, H), Image.LANCZOS).save(p, optimize=False)
        n += 1
    if verbose and n:
        print("[downscale] %d 帧 -> %dx%d" % (n, W, H), flush=True)
    return n
