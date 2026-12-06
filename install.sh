#!/usr/bin/env bash
# afu-engine 安装与自检
#
#   ./install.sh                          仅检查：列出缺失项与修复命令，不自动安装
#   ./install.sh --engine-source=download 从上游下载引擎至 vendor/（哈希锁定版本）
#   ./install.sh --engine-source=system   使用系统已安装的引擎（版本不符时直接报错，不降级运行）
#   ./install.sh --fix                    通过 sudo apt 安装缺失的系统包（ffmpeg/xvfb/node）
#   ./install.sh --only=three,godot       仅处理指定引擎（CI 中每个 job 只下载自身的依赖）
#   ./install.sh --register [DIR]         将 SKILL.md 注册到 Hermes 技能目录
#
# 两种引擎来源是同一份代码的两个入口，不构成两个版本：
#   download = vendor/ 中存放锁定的二进制，结果可复现
#   system   = 使用 apt/snap/brew 安装的版本，缺失或版本不符时拒绝启动
#
# 设计原则：先检查后修改；不隐式安装系统包；引擎版本不符时报错而非降级。
set -uo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"

PY="${AFU_PY:-python3}"
MODE=""
REG_DIR=""
ENGINE_SOURCE="auto"
ONLY=""
MISSING=()

# ---- 版本锁：更换版本时须同步修改以下常量与 SHA，否则像素结果不可复现 ----
BLENDER_VER="4.2.23"
GODOT_VER="4.3-stable"
GODOT_MIN="4.3"
CHROME_VER="131.0.6778.204"
THREE_VER="0.169.0"
PUPPETEER_VER="23.11.1"

say() { printf '%s\n' "$*"; }
err() { printf '%s\n' "$*" >&2; }
banner() { say ""; say "=== $* ==="; }

usage() {
  sed -n '3,14p' "$0" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
  case "$1" in
    --engine-source=*) ENGINE_SOURCE="${1#*=}" ;;
    --engine-source) shift; ENGINE_SOURCE="${1:-}" ;;
    --only=*) ONLY="${1#*=}" ;;
    --only) shift; ONLY="${1:-}" ;;
    --fix) MODE="--fix" ;;
    --register|--skill)
      MODE="--register"
      if [ $# -gt 1 ] && [ "${2#-}" = "$2" ]; then REG_DIR="$2"; shift; fi ;;
    -h|--help) usage; exit 0 ;;
    *) err "未知参数: $1"; usage; exit 2 ;;
  esac
  shift
done

case "$ENGINE_SOURCE" in
  auto|download|system) ;;
  *) err "--engine-source 只能是 download / system / auto（收到: $ENGINE_SOURCE）"; exit 2 ;;
esac

# --only=three,godot,blender 仅安装指定引擎（CI 中每个 job 只下载自身依赖，减少流量）
if [ -n "$ONLY" ]; then
  case ",$ONLY," in
    *,blender,*|*,godot,*|*,three,*) ;;
    *) err "--only 只认 blender / three / godot（收到: $ONLY）"; exit 2 ;;
  esac
fi

want() {  # want blender -> 这次要不要管这个引擎
  [ -z "$ONLY" ] && return 0
  case ",$ONLY," in *",$1,"*) return 0 ;; *) return 1 ;; esac
}

need() { command -v "$1" >/dev/null 2>&1; }

# ---------------------------------------------------------------- 下载安装
dl() {  # dl URL DEST —— 20 秒无数据即放弃当前源
  curl -fL --retry 1 --connect-timeout 15 \
       --speed-limit 8192 --speed-time 20 --max-time "${DL_MAX:-600}" \
       --progress-bar -o "$2" "$1"
}

sha_check() {  # sha_check FILE EXPECTED
  local got
  got="$(sha256sum "$1" | awk '{print $1}')"
  if [ "$got" = "$2" ]; then say "  [OK]   sha256 $2"; return 0; fi
  err "  [FAIL] sha256 不符：期望 $2，实际 $got"; return 1
}

fetch_blender() {
  banner "下载 Blender $BLENDER_VER（约 300MB）"
  mkdir -p vendor
  local tar="vendor/.blender-$BLENDER_VER.tar.xz"
  local mirrors=(
    "https://mirrors.tuna.tsinghua.edu.cn/blender/release/Blender4.2/blender-$BLENDER_VER-linux-x64.tar.xz"
    "https://download.blender.org/release/Blender4.2/blender-$BLENDER_VER-linux-x64.tar.xz"
    "https://mirrors.aliyun.com/blender/release/Blender4.2/blender-$BLENDER_VER-linux-x64.tar.xz"
  )
  local sums=(
    "https://mirrors.tuna.tsinghua.edu.cn/blender/release/Blender4.2/blender-$BLENDER_VER.sha256"
    "https://download.blender.org/release/Blender4.2/blender-$BLENDER_VER.sha256"
  )
  local u ok=0 sha=""
  for u in "${mirrors[@]}"; do
    say "  源: $u"
    if dl "$u" "$tar"; then ok=1; break; fi
    say "  该源不可用，切换至下一源"
  done
  [ $ok -eq 1 ] || { err "Blender 下载失败：所有可用源均不可用"; return 1; }

  for u in "${sums[@]}"; do
    sha="$(curl -fsL --max-time 25 "$u" 2>/dev/null | awk '/blender-.*-linux-x64\.tar\.xz$/{print $1; exit}')"
    [ -n "$sha" ] && break
  done
  if [ -n "$sha" ]; then
    sha_check "$tar" "$sha" || { rm -f "$tar"; return 1; }
  else
    err "  [WARN] 未能获取官方 sha256，此项跳过哈希校验"
  fi

  say "  解包 -> vendor/blender/"
  rm -rf vendor/blender.part
  mkdir -p vendor/blender.part
  tar -xf "$tar" -C vendor/blender.part || return 1
  rm -rf vendor/blender
  mv "vendor/blender.part/blender-$BLENDER_VER-linux-x64" vendor/blender || return 1
  rmdir vendor/blender.part 2>/dev/null
  rm -f "$tar"
  say "  $(vendor/blender/blender --version 2>/dev/null | head -1)"
}

fetch_godot() {
  banner "下载 Godot $GODOT_VER（约 100MB）"
  mkdir -p vendor/godot
  local name="Godot_v${GODOT_VER}_linux.x86_64.zip"
  local official="https://downloads.godotengine.org/?version=${GODOT_VER%-stable}&flavor=stable&slug=linux.x86_64.zip"
  local gh="https://github.com/godotengine/godot-builds/releases/download/${GODOT_VER}/$name"
  local sources=(
    "https://ghfast.top/$gh"
    "https://gh-proxy.com/$gh"
    "$official"
  )
  local u ok=0
  for u in "${sources[@]}"; do
    say "  源: ${u:0:90}"
    if DL_MAX=300 dl "$u" "vendor/.$name" && unzip -tq "vendor/.$name" >/dev/null 2>&1; then
      ok=1; break
    fi
    say "  该源不可用，切换至下一源"
    rm -f "vendor/.$name"
  done
  [ $ok -eq 1 ] || { err "Godot 下载失败：所有可用源均不可用"; return 1; }

  say "  解包 -> vendor/godot/"
  unzip -oq "vendor/.$name" -d vendor/godot || return 1
  rm -f "vendor/.$name"
  chmod +x vendor/godot/Godot_v* 2>/dev/null
  local bin; bin="$(ls vendor/godot/Godot_v* 2>/dev/null | head -1)"
  [ -n "$bin" ] || { err "解包后未找到 Godot 可执行文件"; return 1; }
  say "  $("$bin" --version 2>/dev/null | head -1 || echo "（--version 无输出，headless 模式下属于正常现象）")"
}

fetch_three() {
  banner "安装 three.js $THREE_VER + puppeteer-core（约 20MB）"
  need npm || { err "未找到 npm，请先安装 nodejs/npm"; return 1; }
  mkdir -p vendor/three-render
  local reg="https://registry.npmmirror.com"
  ( cd vendor/three-render && \
    npm install --no-audit --no-fund --silent --registry="$reg" \
      "three@$THREE_VER" "puppeteer-core@$PUPPETEER_VER" ) \
  || ( cd vendor/three-render && \
       npm install --no-audit --no-fund --silent \
         "three@$THREE_VER" "puppeteer-core@$PUPPETEER_VER" ) \
  || { err "npm install 失败"; return 1; }
  say "  three $(node -e "console.log(require('./vendor/three-render/node_modules/three/package.json').version)" 2>/dev/null)"
}

fetch_chrome() {
  banner "下载 chrome-headless-shell $CHROME_VER（约 110MB）"
  local z="linux64/chrome-headless-shell-linux64.zip"
  local sources=(
    "https://cdn.npmmirror.com/binaries/chrome-for-testing/$CHROME_VER/$z"
    "https://storage.googleapis.com/chrome-for-testing-public/$CHROME_VER/$z"
  )
  mkdir -p vendor/three-render/chrome
  local u ok=0
  for u in "${sources[@]}"; do
    say "  源: $u"
    if DL_MAX=600 dl "$u" vendor/.chs.zip && unzip -tq vendor/.chs.zip >/dev/null 2>&1; then
      ok=1; break
    fi
    say "  该源不可用，切换至下一源"
    rm -f vendor/.chs.zip
  done
  [ $ok -eq 1 ] || { err "chrome-headless-shell 下载失败：所有可用源均不可用"; return 1; }
  unzip -oq vendor/.chs.zip -d vendor/three-render/chrome/ || return 1
  rm -f vendor/.chs.zip
  chmod +x vendor/three-render/chrome/chrome-headless-shell-linux64/chrome-headless-shell
  say "  OK"
}

# ---------------------------------------------------------------- 系统引擎
sys_blender() {
  if need blender; then
    say "  [OK]   $(blender --version 2>/dev/null | head -1)（系统）"
    return 0
  fi
  say "  [MISS] 系统中未安装 blender"
  return 1
}

sys_godot() {
  local bin=""
  if need godot4; then bin="$(command -v godot4)"
  elif need godot; then bin="$(command -v godot)"
  elif need Godot; then bin="$(command -v Godot)"; fi
  if [ -z "$bin" ]; then
    say "  [MISS] 系统中未安装 godot（apt 提供的 godot3 不符合要求）"
    return 1
  fi
  local v; v="$("$bin" --version 2>/dev/null | head -1 | sed 's/^v//')"
  say "  [OK]   godot $v（$bin）"
  if [ "${v%%.*}" -lt 4 ] 2>/dev/null || [ "${v#"$GODOT_MIN"}" = "$v" ]; then
    err "  [FAIL] 需要 $GODOT_MIN 及以上，当前系统版本为 $v，拒绝启动；请安装 vendor 版或升级"
    return 1
  fi
  return 0
}

sys_chrome() {
  local c=""
  for c in google-chrome chrome-headless-shell chromium chromium-browser; do
    if need "$c"; then
      say "  [OK]   $c -> $(command -v "$c")"
      say "         用 system 模式请 export AFU_CHROME=$(command -v "$c")"
      return 0
    fi
  done
  say "  [MISS] 系统中未安装 chrome/chromium"
  return 1
}

# ---------------------------------------------------------------- 可用性检查
banner "1) Python"
if need "$PY"; then
  say "  [OK]   $PY $("$PY" -c 'import sys;print(sys.version.split()[0])')"
else
  err "  [MISS] 未找到 $PY，请先安装 python3"; exit 1
fi

# Python 包：numpy 与 Pillow 为硬依赖，缺失时导入阶段即失败
py_import() { "$PY" -c "import $1" >/dev/null 2>&1; }
PYMISS=0
if py_import numpy; then
  say "  [OK]   numpy $("$PY" -c 'import numpy;print(numpy.__version__)' 2>/dev/null)"
else
  say "  [MISS] numpy"
  MISSING+=("python3-numpy"); PYMISS=1
fi
if py_import PIL; then
  say "  [OK]   Pillow $("$PY" -c 'import PIL;print(PIL.__version__)' 2>/dev/null)"
else
  say "  [MISS] Pillow（overlay 文字层依赖，模块名为 PIL）"
  MISSING+=("python3-pil"); PYMISS=1
fi

banner "2) 系统依赖"
if need ffmpeg; then say "  [OK]   ffmpeg"; else say "  [MISS] ffmpeg"; MISSING+=("ffmpeg"); fi
if need xvfb-run; then say "  [OK]   xvfb"; else say "  [MISS] xvfb"; MISSING+=("xvfb"); fi
if need node; then say "  [OK]   node $(node -v 2>/dev/null)"; else say "  [MISS] node"; MISSING+=("nodejs"); fi
if need npm; then say "  [OK]   npm $(npm -v 2>/dev/null)"; else say "  [MISS] npm"; MISSING+=("npm"); fi
if need curl; then say "  [OK]   curl"; else say "  [MISS] curl"; MISSING+=("curl"); fi
if need unzip; then say "  [OK]   unzip"; else say "  [MISS] unzip"; MISSING+=("unzip"); fi
if need taskset; then say "  [OK]   taskset（util-linux）"; else say "  [MISS] taskset"; MISSING+=("util-linux"); fi

banner "3) 引擎（--engine-source=$ENGINE_SOURCE）"
if [ "$ENGINE_SOURCE" = "download" ]; then
  [ -n "$ONLY" ] && say "  只装: $ONLY"
  if want blender; then [ -x vendor/blender/blender ] || fetch_blender; fi
  if want godot; then ls vendor/godot/Godot_v* >/dev/null 2>&1 || fetch_godot; fi
  if want three; then
    [ -d vendor/three-render/node_modules/three ] || fetch_three
    [ -d vendor/three-render/node_modules/puppeteer-core ] || fetch_three
    [ -x vendor/three-render/chrome/chrome-headless-shell-linux64/chrome-headless-shell ] || fetch_chrome
  fi
fi

if [ "$ENGINE_SOURCE" = "system" ]; then
  say "  使用系统已安装的引擎（不写入 vendor/）"
  if want blender; then sys_blender; fi
  if want godot; then sys_godot; fi
  if want three; then sys_chrome; fi
  # three.js 是 JS 依赖不是引擎，system 模式也要有
  if want three; then [ -d vendor/three-render/node_modules/three ] || fetch_three; fi
fi

if [ "$ENGINE_SOURCE" = "auto" ]; then
  if want blender; then
    if [ -x vendor/blender/blender ]; then
      say "  [OK]   blender $(vendor/blender/blender --version 2>/dev/null | head -1)"
    else say "  [MISS] vendor/blender/blender（使用 --engine-source=download 安装，或 =system 使用系统版本）"; fi
  fi
  if want three; then
    if [ -d vendor/three-render/node_modules/three ]; then say "  [OK]   three.js"
    else say "  [MISS] vendor/three-render/node_modules/three"; fi
    if [ -x vendor/three-render/chrome/chrome-headless-shell-linux64/chrome-headless-shell ]; then
      say "  [OK]   chrome-headless-shell"
    else say "  [MISS] vendor/three-render/chrome/.../chrome-headless-shell（或使用 =system 并设置 AFU_CHROME）"; fi
  fi
  if want godot; then
    if ls vendor/godot/Godot_v* >/dev/null 2>&1; then
      say "  [OK]   godot $(ls vendor/godot/Godot_v* | head -1 | sed 's#.*/##')"
    else say "  [MISS] vendor/godot/Godot_v*"; fi
  fi
fi

if [ "$ENGINE_SOURCE" = "system" ] && want blender && [ ! -x vendor/blender/blender ]; then
  export AFU_BLENDER="${AFU_BLENDER:-$(command -v blender 2>/dev/null)}"
  say "  已临时设置 AFU_BLENDER=$AFU_BLENDER（仅对当前进程有效，长期使用请写入 shell 配置）"
fi

banner "4) 引擎可用性汇总"
if [ "$PYMISS" = "1" ]; then
  say "  已跳过：numpy / Pillow 未安装，导入阶段即失败，安装完成后重新执行"
  STATUS=1
else
  "$PY" afu_engine.py check
  STATUS=$?
fi

if [ ${#MISSING[@]} -gt 0 ]; then
  banner "缺失 ${#MISSING[@]} 个依赖包"
  say "  ${MISSING[*]}"
  say ""
  say "  Debian/Ubuntu:"
  say "    sudo apt update && sudo apt install -y ${MISSING[*]}"
  say "  其它发行版（numpy / Pillow 走 pip）:"
  say "    $PY -m pip install -r requirements.txt"
  if [ "$MODE" = "--fix" ]; then
    say ""
    say "  --fix：现在装"
    sudo apt update && sudo apt install -y "${MISSING[@]}"
  else
    say ""
    say "  或者让我装: ./install.sh --fix"
  fi
fi

if [ "$MODE" = "--register" ]; then
  DEST="${REG_DIR:-${HERMES_HOME:-$HOME/.hermes}/skills}"
  TARGET="$DEST/afu-engine-unified-render"
  mkdir -p "$TARGET" || exit 1
  cp SKILL.md "$TARGET/SKILL.md" || exit 1
  "$PY" - "$TARGET/SKILL.md" "$ROOT" <<'PYEOF'
import sys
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
