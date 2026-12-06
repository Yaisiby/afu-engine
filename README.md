# afu-engine

[![CI](https://github.com/Yaisiby/afu-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/Yaisiby/afu-engine/actions/workflows/ci.yml)

一份配方（scene.json）出片，引擎是可换的烤箱。三个后端（Blender / three.js / Godot）共用同一份场景规范，
统一交给 ffmpeg 合成视频。配方里**不写引擎名**，引擎由 `--backend` 决定。

![同一份 scene_demo_readme.json，三个后端各出一份](docs/demo.gif)

上图三格是**同一份配方**分别交给 Cycles CPU / SwiftShader / llvmpipe 渲染的结果（`scene_demo_readme.json`，480×270，36 帧）：
三份成片逐帧比对，blender↔three 平均像素差 6.2/255、three↔godot 4.8/255（金属度 1.0 的纯镜面除外——
本引擎只有均匀环境光、没有环境贴图，纯镜面物体在 three/godot 里没有东西可反射，会发黑）。

## 用法

    python3 afu_engine.py check                        # 体检各后端
    python3 afu_engine.py example > scene.json         # 打印示例配方
    python3 afu_engine.py run scene.json               # 默认后端出片 -> out/<name>/<name>.mp4
    python3 afu_engine.py run scene.json --backend godot
    python3 afu_engine.py verify scene.json            # 三后端各出一份 + 逐帧比对（验收）
    python3 afu_engine.py diff a.mp4 b.mp4 --size 640x360   # 两份成片的像素差
    python3 afu_engine.py map out/<name>               # 看 t1/t2/t3 对应哪个后端（内部用）

## 测试 / CI

`.github/workflows/ci.yml` 两个 job，push 到 main 和 PR 都跑：

- `spec`：不装引擎，纯 Python。`bash -n install.sh`、`compileall`、`scripts/ci_spec.py`
  （14 条配方约定：未知字段必须点名、废弃字段 `engine/aim_z`、奇数分辨率自动对齐、
  `supersample=4` 报错、相对路径按 scene 目录解析、关键帧少于 2 个报错…）
- `render`：`./install.sh --engine-source=download` 装齐三个后端，同一份 `scenes/ci_smoke.json`
  各出 8 帧，`scripts/ci_check.py` 验每份都是 320x180 / 8 帧 / h264 / 不黑屏，
  跨后端平均像素差 ≤20、P95 ≤60；最后 three 连跑两遍，md5 必须逐字节相同（可复现）。

本地照 CI 跑一遍（引擎已在）：

    python3 scripts/ci_spec.py
    for b in blender godot three; do
      python3 afu_engine.py run scenes/ci_smoke.json --backend $b
      cp out/ci_smoke/ci_smoke.mp4 /tmp/ci/$b.mp4
    done
    python3 scripts/ci_check.py --dir /tmp/ci --frames 8 --size 320x180 --fps 8

阈值故意放宽：跨引擎光照差异是真问题（当前 blender↔godot 平均 8.10/255），
CI 只拦「整体坏了」——黑屏、相机跑飞、模型丢失。像素金标要等三后端光照口径统一后才能上。

## 后端

| backend | 底层 | 适合 | 状态（2026-12-01 check） |
|---------|------|------|--------------------------|
| blender | Blender 4.2.23 LTS / Cycles CPU | 逼近真、软阴影、复杂材质光照，慢 | OK |
| three   | three.js + chrome-headless-shell(SwiftShader) | 实时风格、几何/数据可视化、极快 | OK |
| godot   | Godot 4.3 / **vulkan（lavapipe 软渲染）** + Xvfb | 游戏场景、摄像机路径、glb 角色、交互逻辑 | OK（软渲染） |

Python 侧只有两个依赖：`numpy`、`Pillow`（文字层用 `PIL`）。Debian/Ubuntu 走 `apt install python3-numpy python3-pil`，
其它系统 `python3 -m pip install -r requirements.txt`。`./install.sh` 会先检查这两个，缺了直接点名并跳过体检，
不会让你在 `import` 那行看 traceback。

依赖：`xvfb`、`libgl1-mesa-dri`（lavapipe/llvmpipe）。Godot 启动形如
`xvfb-run -a -s "-screen 0 WxHx24" godot --path backends/godot --rendering-driver vulkan --resolution WxH -- scene.json frames/`，
CPU 用 `taskset -c 0-3` 限 4 线程（家机 6 核，不超 75%）。

> 别用 `opengl3`：Godot 4.x 的 gl_compatibility 开阴影时环境光被多算约 3.2x，画面整体偏亮。
> 代码里已拦截：设 `AFU_GODOT_DRIVER=opengl3` 会直接 `SystemExit`，确实要做对照实验才加 `AFU_ALLOW_BROKEN_DRIVER=1`。

Godot 可执行文件是**自动探测**的：`resolve_godot()` 依次扫 `AFU_GODOT` → PATH 里的 `godot4`/`godot` → `vendor/godot/` → `/opt/godot`、`/usr/local/godot`，
每个候选跑 `--version` 取最高版本；低于 4.3 打警告（阴影不出图）。强制指定某版：`AFU_GODOT=/path/to/Godot_v4.x`。

## 自包含（vendor/）与搬运

引擎的可执行依赖都收在 `vendor/` 里，路径解析是**先 vendor 后系统**（`_prefer()`）：

| vendor 子目录 | 内容 | 体积 |
|---|---|---|
| `vendor/blender/` | Blender 4.2.23 LTS 整目录 | 1.3G |
| `vendor/three-render/` | chrome-headless-shell + node_modules(three) | 1.1G |
| `vendor/godot/` | Godot 4.3 单一可执行 | 107M |

本机这三份是**硬链**（`sudo cp -al`，blender 属 root 必须 sudo），所以 `vendor/` 看着 2.4G，实际不额外占盘。
`vendor/` 不进 git（见 .gitignore）。

搬家 / 换一台机器：两条路选一条，代码仍是同一份。

    # A. 下载（推荐：版本锁死，跑出来的数才一样）
    ./install.sh --engine-source=download       # blender 4.2.23 + godot 4.3 + chrome-headless-shell + three.js，落到 vendor/
    # B. 用系统已装的（apt/snap/brew），版本不符直接报错，不降级凑合
    ./install.sh --engine-source=system         # 需要 export AFU_CHROME=$(which google-chrome)
    # C. vendor/ 已经是齐的
    ./install.sh                                # 只体检

    ./install.sh --fix                          # 缺的依赖直接装上（numpy/Pillow/ffmpeg/xvfb/node/npm/curl/unzip）
    ./install.sh --register                     # 把 SKILL.md 注册进 Hermes 技能目录
    ./pack.sh pack                              # 打成 dist/afu-engine-<日期>.tar.gz（带 vendor，约 1.4G）
    ./pack.sh unpack dist/afu-engine-xxxx.tar.gz   # 解到当前目录并自动跑 install.sh

2026-12-06 全流程实测（从裸仓库装起）：

    git clone <repo> /tmp/x        # 2.8 MB，vendor 不进 git
    ./install.sh --engine-source=download
    python3 afu_engine.py run scene_glb_{three,godot,blender}.json --backend ...

Blender 走 TUNA 镜像 1.3G、Godot 走 ghfast 镜像 107M、chrome-headless-shell 走 npmmirror 113M、three.js 走 npm；
装完 `check` 三后端全 OK。三份成片与原仓库逐帧比对 **12/12 帧像素差 0**。
本机这条线 `download.blender.org` 403、`github.com` 不通、`storage.googleapis.com` 只有 ~30KB/s，
所以脚本里的源顺序是「国内镜像优先、官方兜底」，并且 `--speed-limit 8192 --speed-time 20`：卡住 20 秒就换源，不干等。

早先解包的副本里 `BLENDER/THREE_RENDER/GODOT` 三个路径全部指向 `自己/vendor/...`，原目录完全不参与 —— 这就是「可搬运」的证据。
**看 `afu_paths.THREE_RENDER` 的实际值，别看跑没跑通**（本机原路径还在时会骗人）。

**搬不动的部分**（换机要单独处理，install.sh 会点名）：

- `ffmpeg` 走系统 `/usr/bin/ffmpeg`，`ldd` 挂 215 个系统 .so，没塞进 vendor。目标机 `apt install ffmpeg`，或换 johnvansickle 静态编译版再改 `afu_paths.py` 的解析顺序。
- `xvfb`、`libgl1-mesa-dri`(llvmpipe)、`node`、`taskset`(util-linux) 也是系统包，`apt install xvfb nodejs util-linux`。
- 架构锁死 x86_64 Linux，glibc 不能早于本机（Ubuntu 24.04 / glibc 2.39）。

## 后端是插件（加引擎不用改调度器）

`afu_engine.py` 启动时扫 `backends/*_backend.py`，每个模块自报：

```python
NAME = "myengine"          # --backend myengine
LABEL = "MyEngine (人看的描述)"
def check(ctx): ...        # -> (可用吗, [缺什么])，ctx 里是各后端路径
def command(sc, baked_path, frames, ctx): ...   # -> ([命令行], env或None)
```

加第四个渲染器 = 往 `backends/` 放一个文件，`check` 立刻能看到。规矩：必须自己出 `%04d.png` 到 `frames/`，
合片和洗元数据由调度器统一做；不许写死绝对路径，路径从 `ctx` 拿。详见 `backends/README.md`。

边界：这是**启动时扫目录**的插件发现，不是运行中热插拔编译好的 .so，别对外说成后者。

## scene.json 规范（权威在 `afu_scene.py` 顶部注释）

- 坐标：右手系，**Y 轴向上**，单位米（Blender 的 Z-up 由 bake 自动转换）
- 相机：等距环绕。`az = 2π·turns·t`，`pos = (r·cos az, height, r·sin az)`
- `fov`：**垂直**视角（度）；Blender 端会设 `sensor_fit=VERTICAL`
- 颜色：**线性** RGB 0–1（不是 sRGB），后端各自转换
- 光照：一盏平行光 + 均匀环境光；输出 sRGB、不做色调映射

```json
{
  "name": "demo",
  "width": 640, "height": 360, "fps": 24, "seconds": 3.0,
  "camera": {"radius": 6.0, "height": 2.6, "fov": 42, "turns": 0.35, "aim": [0, 1.0, 0]},
  "world": {
    "background": [0.039, 0.043, 0.051],
    "ambient_color": [0.62, 0.71, 1.0], "ambient_energy": 0.55,
    "fog": {"color": [0.039, 0.043, 0.051], "start": 18, "end": 90}
  },
  "light": {"dir": [0.52, 0.78, -0.35], "energy": 2.4, "color": [1,1,1], "softness": 1.5},
  "ground": {"color": [0.106, 0.118, 0.137], "roughness": 0.92, "size": 400},
  "render": {"samples": 24, "threads": 4, "sanitize": true, "supersample": 2},
  "audio": {"src": "/abs/path/bgm.wav", "offset": 0.0, "volume": 0.8,
            "fade_in": 0.4, "fade_out": 0.6},
  "overlay": {"text": [
    {"text": "标题", "t": [0, 3], "y": 0.84, "size": 0.075, "align": "center"},
    {"text": "第二行", "t": [0.5, 3], "size": 0.038, "color": [0.75, 0.8, 0.9]}
  ]},
  "objects": [
    {"type": "cube", "pos": [0,1,0], "scale": 1.2, "color": [0.55,0.65,0.85]},
    {"type": "sphere", "pos": [2,0.9,0], "scale": 0.9, "color": [0.9,0.6,0.35], "roughness": 0.42},
    {"type": "obj", "src": "/abs/path/model.obj", "pos": [-2,0,0], "scale": 1.0,
     "color": [0.8,0.75,0.6], "material": "override"}
  ]
}
```

### 字段

顶层 `name, width, height, fps, seconds` + 五个段 `camera / world / light / ground / render` + `objects`。
没写的字段一律取 `afu_scene.DEFAULTS`（改默认值只改那一处，别在后端里另立一份）。

物体：`type`（cube / sphere / torus / cylinder / cone / glb）、`pos` [x,y,z]（**y 是高度**）、`scale`、
`yaw`（绕 Y 轴度数，单轴）、`color`、`roughness`、`metalness`、glb 用 `src`（绝对路径，三后端都支持）。
几何尺寸（cube=2m 边长、sphere 半径 1m 等）写死在 `afu_scene.GEOMETRY`。

`render.samples` 只对 blender 有效，`threads` 是 blender CPU 线程数（6 核别超 4）。

### 音轨（audio）

    "audio": {"src": "/abs/bgm.wav", "offset": 0.0, "volume": 0.8,
              "fade_in": 0.4, "fade_out": 0.6, "loop": false}

- `src` 绝对路径，wav/mp3/flac/m4a 都行（ffmpeg 解）；`offset` 秒＝从音频第几秒开始取
- `volume` 0–2；`fade_in` 相对音频起点、`fade_out` 相对片子结尾，单位秒
- `loop: true` 时短音频循环铺满整片；比片子短又没开 loop 就自动补静音
- 成片锁死 `frames/fps` 时长；音频 aac 192k/48kHz，**视频流 direct copy 不重编码**
- 注意：ffmpeg 原声 aac 编码器会往第一帧塞 `Lavc60.x` 版本串（在 mdat 里，SEI 过滤器删不掉），
  所以混音必须带 `-flags:a +bitexact`，否则 sanitize 会报残留

### 文字 / 字幕层（overlay）

    "overlay": {"text": [
      {"text": "主标题", "t": [0, 3], "y": 0.84, "size": 0.075, "align": "center"},
      {"text": "副标题\n第二行", "t": [0.5, 3], "size": 0.038, "color": [0.75, 0.8, 0.9]}
    ], "srt": "/abs/subs.srt"}

- 出帧后用 PIL 画在网格上：**屏幕空间**，不参与光照/遮挡/景深
- `t` [开始秒, 结束秒]；`x`/`y` 0–1 归一化（默认 0.5 / 0.88 ＝ 底部居中）
- `size` 是占画面**高度**的比例（0.06 ＝ 6%）；`align` left/center/right；`fade` 淡入淡出秒数
- 颜色是 **sRGB** 0–1——跟 3D 物体的线性色不是一个口径，别照抄
- 支持 `\n` 换行和自动折行；`bg` 可加半透明底条 `[r,g,b,a]`
- `srt` 读标准 SRT 时间轴当字幕，可与 `text` 同时用；字体 `sans`/`serif`/绝对路径，
  本机落到 Noto Sans CJK SC（ttc 第 2 个 face）

### 镜头关键帧（camera.keys）

    "camera": {"ease": "smooth", "keys": [
      {"t": 0.0, "pos": [7.5, 5.2, 3.0], "aim": [0, 1, 0]},
      {"t": 0.5, "pos": [3.2, 2.0, 5.6], "aim": [0, 1.1, 0], "fov": 36},
      {"t": 1.0, "pos": [-4.0, 1.2, 4.2], "aim": [0, 0.9, 0]}
    ]}

- `t` 0–1 归一化时间，至少 2 个关键帧，按 t 排序；`fov` 可省（沿用 camera.fov）
- `ease`: `smooth`（默认，smoothstep）/ `linear`
- 展开在 bake 阶段一次算完，三后端吃同一份逐帧数组，不各自插值
- 有 keys 时 `radius/height/turns` 失效（忽略）

### 导入模型（obj / fbx / stl）

- `type` 写 `obj` / `fbx` / `stl`，调度器自动用 Blender 转 glb，
  缓存 `out/.cache/mesh/<hash>.glb`（源文件变了按 mtime+size 重转）
- 为什么要转：Godot 4 运行时**没有** obj/fbx 导入器，只有 glTF；统一转 glb 三家才吃同一份
- `material`: `keep`（默认，用文件自带材质）/ `override`（用 `color` `roughness` `metalness` 覆盖）
- `glb` / `gltf` 直接读，不经过转换

### 超采样（render.supersample）

- `2` 或 `3`：后端按 2x/3x 分辨率出图，再用 LANCZOS 缩回目标尺寸
- 三个后端抗锯齿口径就此统一（three 的 MSAA、Godot 的 TAA、Cycles 的采样都被这一步抹平）
- 代价按面积：2x ≈ 4 倍像素。blender 上 2x 就是 4 倍时间，赶时间用 1

### 已废弃字段（**会被忽略，注意**）

| 旧写法 | 现在 | 忽略后果 |
|--------|------|----------|
| 顶层 `engine` | `--backend` | 打印提示后丢弃 |
| `camera.aim_z` | `camera.aim: [x,y,z]` | 被当未知字段忽略，视线回落到默认朝上 1 米 |
| `objects[].rot` | `objects[].yaw` | 仍兼容，取 rot[1]，但只支持单轴 |
| `objects[].rough` | `objects[].roughness` | 忽略，材质回默认 0.42 |
| `objects[].aim_z` / 旧扁平 `samples/threads` | `camera.aim` / `render.*` | 忽略 |

`afu_scene.load()` 遇到未知的顶层、段内或物体字段都会打印 `[scene] ... 未知字段（已忽略）: ...`——
**看到这行就说明配方没完全生效**，先修配方再出片。

## 实测（本机 M920q，i5-8500T 6核/16G/无GPU）

2026-12-01 复跑，640x360 / 24fps / 1s（24 帧），示例场景（cube+sphere+torus+地面+雾）：

- three：出帧 1.5s，含合成全程 1.91s（42 KB）
- godot：出帧 3.1s，全程 3.48s（51 KB）

更早批次（未在 12-01 复跑）：

- three：640x360 / 30fps / 2s（60帧）→ 3.2s 出帧，合计 3.6s
- blender：640x360 / 30fps / 2s / samples 12 → 202s（约 3.4s/帧）；320x180 / samples 8 → 0.9s/帧
- godot：640x360 / 24fps / 3s（72帧）→ 约 0.2s/帧（首帧 ~1.1s 起引擎）

带 glb（assets/afu_bot.glb，方块身/球头/红天线）三后端同场景成片，640x360 / 24fps / 3s，见
[v1.0.0 Release](https://github.com/Yaisiby/afu-engine/releases/tag/v1.0.0) 的附件：

- [afu_bot_three.mp4](https://github.com/Yaisiby/afu-engine/releases/download/v1.0.0/afu_bot_three.mp4)
- [afu_bot_godot.mp4](https://github.com/Yaisiby/afu-engine/releases/download/v1.0.0/afu_bot_godot.mp4)
- [afu_bot_blender.mp4](https://github.com/Yaisiby/afu-engine/releases/download/v1.0.0/afu_bot_blender.mp4)

本地复现：`python3 afu_engine.py run scene_glb_three.json --backend three`，成片在 `out/glb_three/`。

## 场景里的路径

`scene.json` 里 `objects[].src`、`audio.src`、`overlay.srt` 都可以写**相对路径**，相对的是这个 scene 文件自己所在的目录
（例如 `scenes/v2_check.json` 里写 `../assets/test_import.obj`）。所以整个仓库搬到哪都能跑，不用改配置。
也接受绝对路径。文件不存在会在加载时直接报错，不会拖到渲染阶段才炸。

## 目录

- `afu_engine.py` 调度器（CLI）
- `afu_scene.py` 场景规范 / 默认值 / 校验 / 坐标烘焙（**单一来源**）
- `afu_sanitize.py` 出片去指纹
- `backends/blender_scene.py` bpy 脚本，`blender -b -P` 调用
- `backends/three_scene.html` / `three_scene.mjs` 场景模板 + 无头 chrome 驱动器
- `backends/godot/` Godot 工程（project.godot / main.tscn / main.gd）
- `assets/make_test_glb.py` 造测试 glb
- `scene_*.json` 示例配方（`scene_cake.json` 最简、`scene_glb_*.json` 带模型、`scene_showcase_*.json` 正式片、
  `scene_demo_readme.json` 就是 README 开头那张三后端对比图；
  旧的 `job_*.json` 已全部按新规范迁移，那批文件里内嵌的 `engine` 改成出片时用 `--backend`）
- `scratch/` 一次性调试脚本（校准 / 测雾 / 探环境等），不属于运行时，**不进仓库**（.gitignore）
- `out/<name>/frames/` 帧序列，`out/<name>/<name>.mp4` 成片（不入 git）

## 坑（踩过的）

- Godot 4.1 的 gl_compatibility 在 llvmpipe 下**阴影完全不出**（开/关逐像素相同）；换 4.3 才正常。
- Godot 里 Node 没有 `quit()`，退出要 `get_tree().quit()`，否则脚本报错后进程挂住。
- Godot 无显示器必须 `xvfb-run`；`--headless` 是 dummy 渲染器，出不了图。
- 三后端坐标口径统一 Y-up；Blender 侧必须 swap 到 Z-up，否则模型躺倒。
- `pkill -f Godot_v4` 会把自己这条 shell 一起杀掉（命令行含同名字符串），按 pid 杀。
- 分辨率必须是偶数，`afu_scene.load()` 会自动向上对齐，三个后端拿到同一尺寸。
- `metalness: 1.0` + `roughness` 接近 0 的纯镜面，在 three / godot 里会是**死黑**：这两个后端只有均匀环境光、
  没有环境贴图，镜面没东西可反射。要金属感就给 `metalness` ≤0.4 或者调高 `roughness`；Blender 有 GI 所以看不太出来，
  这个坑只在三后端对比时暴露（demo 里的球一开始就是 1.0，黑成洞）。

## 待办 / 最近完成

2026-12-05 补齐（原先「待办」四项）：

- ✅ 文字/字幕层：`overlay.text` + `overlay.srt`，PIL 逐帧叠（屏幕空间），见上文
- ✅ 音轨混入：`audio`，ffmpeg 混流 + 淡入淡出 + 循环/补静音，视频流不重编码
- ✅ obj / fbx / stl 导入：Blender 转 glb 缓存，`material: keep|override`
- ✅ 镜头关键帧：`camera.keys`，bake 阶段展开成逐帧数组，三后端同一份
- ✅ 超采样 `render.supersample`：统一三家抗锯齿口径

还留着：

- 三后端一致性：cross-engine 逐帧差仍在黑背景/雾边缘偏大（加了 2x 超采样后看最新 verify 结果）
- 文字层是屏幕空间，不参与遮挡；真要文字"站在场景里"得做 3D 字模

## 出片去指纹（sanitize，默认开启）

三个后端出片后自动走 `afu_sanitize.py`，配方里写 `"render": {"sanitize": false}` 可关。

- PNG 帧：白名单保留 IHDR/IDAT/IEND/PLTE/tRNS/gAMA/cHRM/sRGB/iCCP/sBIT，
  丢掉 tEXt/zTXt/iTXt/eXIf/tIME/pHYs/oFFs。Blender Cycles 会写
  `cycles.ViewLayer.samples`、`RenderTime`、`Camera`、`Scene`，清完就没了。
- MP4：`-map_metadata -1 -fflags +bitexact -flags:v/a +bitexact` 重封，
  去 Lavf/Lavc encoder 串；再 `-bsf:v filter_units=remove_types=6` 丢 h264 SEI，
  去掉 x264 core 版本串。hevc 对应 39|40。
- 手工：`python3 afu_sanitize.py file.mp4`；只报告不改：`--report`。

坑：不要用"删盒子"的方式清 udta/meta——stco/co64 里存的是**绝对文件偏移**，
删字节会让播放器报 Invalid NAL unit size、整片解不出来。改 SEI 过滤后实测
解码逐像素 md5 与原片一致（89f622d4...），12 帧不变。

局限：只清文件里写了什么，不改画面。Cycles 路径追踪噪点 vs Godot 软阴影贴图
vs three 实时近似，懂行的人看画面还是能分辨。要真藏得住，得统一三家的光照模型。
