#!/usr/bin/env bash
# afu-engine 自包含打包与解包
#
#   ./pack.sh pack              打包 vendor/ + 代码 + 场景 -> dist/afu-engine-<日期>.tar.gz
#   ./pack.sh verify            校验包完整性（sha256）
#   ./pack.sh unpack <包>       解压到当前目录，得到可直接运行的完整引擎
#   ./pack.sh size              查看 vendor 各组件体积
#
# 说明：
# - vendor/ 中的 blender / chrome / godot 为硬链接，本机不额外占用磁盘；
#   打包产物为完整拷贝，压缩后约 1.0-1.2 GB。
# - 跨机器要求：同样的 x86_64 Linux + glibc 不早于本机（Ubuntu 24.04 / glibc 2.39）。
# - ffmpeg 使用系统 /usr/bin（依赖 215 个系统 .so），未纳入 vendor；
#   目标机缺失时执行 apt install ffmpeg，或替换为静态编译版本。
set -euo pipefail
CALLER_PWD="$PWD"          # unpack 需解压到调用者所在目录，而非脚本所在目录
cd "$(dirname "$0")"

STAMP="$(date +%Y%m%d)"
PKG="dist/afu-engine-${STAMP}.tar.gz"

usage() { sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 1; }

case "${1:-}" in
  size)
    echo "vendor 各组件（磁盘实际占用 / 包内体积）："
    du -sh vendor/* 2>/dev/null
    echo
    du -sh --apparent-size vendor
    ;;

  pack)
    mkdir -p dist
    PKG="dist/afu-engine-${STAMP}.tar.gz"
    # SKILL.md 为随包说明文档，pack 时从技能目录同步最新版本（仅当本机存在时）
    SKILL_SRC="${AFU_SKILL_MD:-/opt/data/skills/media/afu-engine-unified-render/SKILL.md}"
    [ -f "$SKILL_SRC" ] && cp "$SKILL_SRC" SKILL.md && echo "[pack] SKILL.md 已同步"
    echo "[pack] 收集文件...（代码 + backends + vendor + 场景 + install.sh + SKILL.md，排除 out/ dist/ .git）"
    tar --exclude='./out' --exclude='./dist' --exclude='./.git' \
        --exclude='__pycache__' --exclude='*.pyc' --exclude='*.baked.json' \
        --exclude='./.frames' \
        --transform 's,^\.$,afu-engine,' --transform 's,^\./,afu-engine/,' \
        -czf "$PKG" -C . .
    RC=$?
    [ $RC -eq 0 ] || echo "[pack] 警告: tar 退出码 $RC（通常因打包期间文件被修改，包内容为当时快照）"
    [ -s "$PKG" ] || { echo "[pack] 失败：未生成安装包"; exit 1; }
    ( cd dist && sha256sum "$(basename "$PKG")" > "$(basename "$PKG").sha256" )
    echo "[pack] 完成：$PKG"
    ls -lh "$PKG" | awk '{print "       大小 " $5}'
    echo "[pack] 校验收在 $PKG.sha256"
    ;;

  verify)
    f="${2:-$(ls -t dist/*.tar.gz 2>/dev/null | head -1)}"
    [ -n "$f" ] || { echo "dist/ 中未找到安装包，请先执行 ./pack.sh pack"; exit 1; }
    ( cd "$(dirname "$f")" && sha256sum -c "$(basename "$f").sha256" )
    tar -tzf "$f" > /tmp/afu_pack_list.txt
    echo "[verify] 包内 $(wc -l < /tmp/afu_pack_list.txt) 个条目"
    grep -c 'vendor/blender/blender$' /tmp/afu_pack_list.txt | sed 's/^/[verify] blender 可执行: /'
    grep -c 'vendor/three-render/chrome' /tmp/afu_pack_list.txt | sed 's/^/[verify] chrome 文件数: /'
    grep -c 'vendor/godot/Godot_v' /tmp/afu_pack_list.txt | sed 's/^/[verify] godot 二进制: /'
    grep -qx 'afu-engine/install.sh' /tmp/afu_pack_list.txt && echo "[verify] install.sh 已包含" || echo "[verify] 警告: 缺 install.sh"
    grep -qx 'afu-engine/SKILL.md' /tmp/afu_pack_list.txt && echo "[verify] SKILL.md 已包含" || echo "[verify] 警告: 缺 SKILL.md"
    grep -c '_backend\.py$' /tmp/afu_pack_list.txt | sed 's/^/[verify] 后端适配器文件数: /'
    ;;

  unpack)
    f="${2:-}"
    [ -n "$f" ] || { echo "用法: ./pack.sh unpack <包.tar.gz>"; exit 1; }
    d="$(tar -tzf "$f" 2>/dev/null | sed -n '2p' | cut -d/ -f1 || true)"
    [ -n "$d" ] || d="afu-engine"
    tar -xzf "$f" -C "$CALLER_PWD"
    echo "[unpack] 解到 $CALLER_PWD/$d"
    ( cd "$CALLER_PWD/$d" && ./install.sh )
    ;;

  check)
    PY="${AFU_PY:-python3}"
    "$PY" afu_engine.py check
    ;;

  *) usage ;;
esac
