#!/usr/bin/env bash
# afu-engine 安装 / 自检 —— 解包后在任意目录跑这一条
#
#   ./install.sh                 只体检：报告缺什么，给修复命令，不擅自安装
#   ./install.sh --fix           缺的系统包用 sudo apt 装上（ffmpeg/xvfb）
#   ./install.sh --register DIR  把 SKILL.md 注册进 Hermes 技能目录 DIR
#                                (不给 DIR 时用 $HERMES_HOME/skills 或 ~/.hermes/skills)
#
# 设计原则：先报告再动手，系统包不偷偷装。
set -uo pipefail
cd "$(dirname "$0")"

PY="${AFU_PY:-python3}"
MODE="${1:-}"
MISSING=()

say() { printf '%s\n' "$*"; }
banner() { say ""; say "=== $* ==="; }

banner "1) Python"
if command -v "$PY" >/dev/null 2>&1; then
  say "  [OK]   $PY $("$PY" -c 'import sys;print(sys.version.split()[0])')"
else
  say "  [MISS] 没有 $PY，先装 python3"; exit 1
fi

banner "2) 系统依赖（不在 vendor 里，需自己装）"
if command -v ffmpeg >/dev/null 2>&1; then
  say "  [OK]   ffmpeg"
else say "  [MISS] ffmpeg"; MISSING+=("ffmpeg"); fi

if command -v xvfb-run >/dev/null 2>&1; then
  say "  [OK]   xvfb"
else say "  [MISS] xvfb"; MISSING+=("xvfb"); fi

if command -v node >/dev/null 2>&1; then
  say "  [OK]   node $(node -v 2>/dev/null)"
else say "  [MISS] node"; MISSING+=("nodejs"); fi

if command -v taskset >/dev/null 2>&1; then
  say "  [OK]   taskset（util-linux）"
else say "  [MISS] taskset"; MISSING+=("util-linux"); fi

banner "3) vendor（自包含的 blender / chrome / godot）"
if [ -x vendor/blender/blender ]; then
  BV=$(vendor/blender/blender --version 2>/dev/null | head -1)
  say "  [OK]   blender ${BV:-?}"
else
  say "  [MISS] vendor/blender/blender（解包不完整？）"
fi

if [ -d vendor/three-render/node_modules/three ]; then
  say "  [OK]   three.js"
else say "  [MISS] vendor/three-render/node_modules/three"; fi

if [ -x vendor/three-render/chrome/chrome-headless-shell-linux64/chrome-headless-shell ]; then
  say "  [OK]   chrome-headless-shell"
else say "  [MISS] vendor/three-render/chrome/.../chrome-headless-shell"; fi

if ls vendor/godot/Godot_v* >/dev/null 2>&1; then
  say "  [OK]   godot $(ls vendor/godot/Godot_v* | head -1 | sed 's#.*/##')"
else say "  [MISS] vendor/godot/Godot_v*"; fi

banner "4) 引擎整体体检"
"$PY" afu_engine.py check
STATUS=$?

if [ ${#MISSING[@]} -gt 0 ]; then
  banner "缺 ${#MISSING[@]} 个系统包"
  say "  ${MISSING[*]}"
  say ""
  say "  自己装:"
  say "    sudo apt update && sudo apt install -y ${MISSING[*]}"
  if [ "$MODE" = "--fix" ]; then
    say ""
    say "  --fix：现在装"
    sudo apt update && sudo apt install -y "${MISSING[@]}"
  else
    say ""
    say "  或者让我装: ./install.sh --fix"
  fi
fi

if [ "$MODE" = "--register" ] || [ "$MODE" = "--skill" ]; then
  HERE="$(pwd)"
  DEST="${2:-${HERMES_HOME:-$HOME/.hermes}/skills}"
  TARGET="$DEST/afu-engine-unified-render"
  mkdir -p "$TARGET"
  cp SKILL.md "$TARGET/SKILL.md"
  "$PY" - "$TARGET/SKILL.md" "$HERE" <<'PYEOF'
import sys, re
p, here = sys.argv[1], sys.argv[2]
s = open(p, encoding="utf-8").read()
s = s.replace("/opt/data/projects/afu-engine", here)
open(p, "w", encoding="utf-8").write(s)
print("[register] 技能里的引擎路径 -> %s" % here)
PYEOF
  say "[register] SKILL.md -> $TARGET/SKILL.md"
  say "[register] 重启 Hermes，技能列表里就有 afu-engine-unified-render"
fi

say ""
say "出片示例: $PY afu_engine.py run scene_afu_show_720.json --backend three"
exit $STATUS
