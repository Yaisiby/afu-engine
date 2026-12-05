#!/usr/bin/env python3
"""afu-engine 路径解析：唯一的「东西放在哪」的答案来源。

规则：先找本目录下的 vendor/（自包含包），找不到再回落系统路径。
所有后端适配器都从这里拿路径，不许自己写死绝对路径。

可用环境变量覆盖：
  AFU_BLENDER         blender 可执行文件
  AFU_THREE_RENDER    three-render 目录（含 node_modules/three、chrome/、package.json）
  AFU_GODOT           godot 可执行文件
"""
import os
import re
import shutil
import subprocess

ROOT = os.path.dirname(os.path.abspath(__file__))
BACKENDS = os.path.join(ROOT, "backends")
VENDOR = os.path.join(ROOT, "vendor")

GODOT_MIN_SHADOW = (4, 3, 0)


def _which(*names):
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


def _prefer(*cands):
    """自包含优先：先找 vendor/，找不到再回落系统路径。"""
    for c in cands:
        if c and (os.path.isfile(c) or os.path.isdir(c)):
            return c
    return cands[-1]


def _env_dir(name, *cands):
    v = os.environ.get(name)
    if v:
        if os.path.exists(v):
            return v
        print("[warn] %s=%s 不存在，改为自动探测" % (name, v))
    return _prefer(*cands)


BLENDER = _env_dir("AFU_BLENDER",
                   os.path.join(VENDOR, "blender", "blender"),
                   _which("blender") or "blender")

THREE_RENDER = _env_dir("AFU_THREE_RENDER",
                        os.path.join(VENDOR, "three-render"))

# vendor 优先，然后 PATH（apt/snap/brew 装的），最后几个常见位置
GODOT_SEARCH_DIRS = [os.path.join(VENDOR, "godot"),
                     "/opt/godot", "/usr/local/godot", "/opt/data/tools"]

_godot_cache = []


def _godot_version(path):
    try:
        r = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=20)
    except Exception:
        return None
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?",
                  ((r.stdout or "") + " " + (r.stderr or "")).strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)), m.group(0)


def resolve_godot(refresh=False):
    """返回 (路径, 版本元组, 版本文本)。找不到时 (None, None, None)。"""
    global _godot_cache
    if _godot_cache and not refresh:
        return _godot_cache[0]
    env = os.environ.get("AFU_GODOT")
    if env and os.path.isfile(env) and os.access(env, os.X_OK):
        v = _godot_version(env)
        if v:
            if v[0] < GODOT_MIN_SHADOW:
                print("[warn] AFU_GODOT=%s 版本 %s 低于 4.3，阴影可能不出图" % (env, v[1]))
            _godot_cache = [(env, v[0], v[1])]
            return _godot_cache[0]
        print("[warn] AFU_GODOT=%s 不可用，改为自动探测" % env)
    found = []
    for p in (_which("godot4"), _which("godot"), _which("Godot")):
        if p:
            v = _godot_version(p)
            if v:
                found.append((p, v[0], v[1]))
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
        print("[warn] 只找到 Godot %s，低于 4.3，阴影可能不出图" % pick[2])
    _godot_cache = [pick]
    return pick


def context():
    """后端适配器拿到的公共上下文。"""
    return {
        "root": ROOT,
        "backends": BACKENDS,
        "vendor": VENDOR,
        "blender": BLENDER,
        "three_render": THREE_RENDER,
        "godot": resolve_godot()[0],
    }
