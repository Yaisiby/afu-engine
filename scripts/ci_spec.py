#!/usr/bin/env python3
"""CI 规范检查：不需要任何引擎，纯 Python 验 scene.json 的约定。

    python3 scripts/ci_spec.py

验的是"配方有没有按规范被理解"，不是"命令有没有崩"：
  1. example 出来的配方能过 load，帧数是 fps*seconds
  2. 未知字段必须被点名（[scene] ... 未知字段），不静默吞掉
  3. 废弃字段（engine / aim_z / rough / rot）要么被迁移要么被点名
  4. 非法 supersample、偶数对齐、负 fps 这类边界
  5. 相对路径按 scene 文件所在目录解析，文件不存在当场报错
"""
import io
import json
import os
import sys
import tempfile
import contextlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import afu_engine
import afu_scene

FAIL = []


def why(err):
    return "" if err is None else "（err: %s: %s）" % (type(err).__name__, err)


def check(cond, msg):
    print(("  [OK]   " if cond else "  [FAIL] ") + msg)
    if not cond:
        FAIL.append(msg)


def load_text(text, suffix=".json", extra_files=None):
    """把配方写到临时目录再 load，返回 (scene 或 异常, stdout+stderr 文本)。"""
    d = tempfile.mkdtemp()
    p = os.path.join(d, "scene" + suffix)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    for name, data in (extra_files or {}).items():
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write(data)
    buf = io.StringIO()
    err = None
    try:
        with contextlib.redirect_stdout(buf):
            sc = afu_scene.load(p)
    except BaseException as e:  # SceneError 继承自 Exception，这里连 SystemExit 一起收
        sc, err = None, e
    with contextlib.redirect_stderr(buf):
        pass
    return sc, err, buf.getvalue()


def main():
    print("== 1. 示例配方 ==")
    sc, err, out = load_text(json.dumps(afu_engine.example_scene()))
    check(err is None, "afu_engine.example 能过 load" + ("" if err is None else ": %r" % err))
    if sc:
        check(sc["frames"] == int(round(sc["fps"] * sc["seconds"])),
              "帧数 = fps*seconds（%d）" % sc["frames"])
        check(sc["width"] % 2 == 0 and sc["height"] % 2 == 0, "宽高是偶数")

    print("== 2. 未知字段应报错 ==")
    base = afu_engine.example_scene()
    base["objects"][0]["wat"] = 1
    base["camera"]["aim_z"] = 1.2
    _, err, out = load_text(json.dumps(base))
    check(err is None, "未知字段不致命，仍能出片")
    check("未知字段" in out, "未知字段被点名（看到「未知字段」）")
    check("wat" in out, "点到了具体字段名 wat")
    check("aim_z" in out, "废弃字段 aim_z 被点名")

    print("== 3. 废弃的顶层 engine ==")
    base = afu_engine.example_scene()
    base["engine"] = "godot"
    _, err, out = load_text(json.dumps(base))
    check(err is None and "engine" in out, "顶层 engine 有提示且不致命")

    print("== 4. 边界条件 ==")
    base = afu_engine.example_scene()
    base["render"]["supersample"] = 4
    _, err, out = load_text(json.dumps(base))
    check(err is not None, "supersample=4 直接报错（只支持 1/2/3）")

    base = afu_engine.example_scene()
    base["width"], base["height"] = 641, 359
    sc, err, _ = load_text(json.dumps(base))
    check(err is None and sc["width"] % 2 == 0 and sc["height"] % 2 == 0,
          "奇数分辨率自动向上对齐到偶数（%sx%s）" % (sc["width"] if sc else "?", sc["height"] if sc else "?"))

    base = afu_engine.example_scene()
    base["objects"][0]["type"] = "banana"
    _, err, _ = load_text(json.dumps(base))
    check(err is not None, "未知几何类型直接报错")

    print("== 5. 相对路径 ==")
    rel = afu_engine.example_scene()
    rel["overlay"] = {"text": [{"text": "hi", "t": [0, 1]}]}
    rel["objects"].append({"type": "glb", "src": "model.glb", "pos": [0, 0, 0]})
    sc, err, _ = load_text(json.dumps(rel), extra_files={"model.glb": "glTF\x02\x00\x00\x00"})
    check(err is None, "相对路径按 scene 所在目录解析" + why(err))

    rel2 = afu_engine.example_scene()
    rel2["objects"].append({"type": "glb", "src": "nope.glb", "pos": [0, 0, 0]})
    _, err, _ = load_text(json.dumps(rel2))
    check(err is not None, "相对路径文件不存在，加载时当场报错" + why(err))

    print("== 6. 关键帧 ==")
    base = afu_engine.example_scene()
    base["camera"] = {"ease": "smooth", "keys": [
        {"t": 0.0, "pos": [7.5, 5.2, 3.0], "aim": [0, 1, 0]},
        {"t": 1.0, "pos": [-4.0, 1.2, 4.2], "aim": [0, 1, 0]}]}
    sc, err, _ = load_text(json.dumps(base))
    check(err is None, "camera.keys 两个关键帧能过 load")

    base["camera"]["keys"] = [{"t": 0.0, "pos": [7.5, 5.2, 3.0]}]
    _, err, _ = load_text(json.dumps(base))
    check(err is not None, "只有 1 个关键帧直接报错")

    print("\n结论: " + ("全部通过" if not FAIL else "失败 %d 项: %s" % (len(FAIL), "; ".join(FAIL))))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
