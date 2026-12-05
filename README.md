# afu-engine

一份配方（scene.json）出片，引擎是可换的烤箱。三个后端（Blender / three.js / Godot）共用同一份场景规范，
统一交给 ffmpeg 合成视频。配方里**不写引擎名**，引擎由 `--backend` 决定。

## 用法

    python3 afu_engine.py check                        # 体检各后端
    python3 afu_engine.py example > scene.json         # 打印示例配方
    python3 afu_engine.py run scene.json               # 默认后端出片 -> out/<name>/<name>.mp4
    python3 afu_engine.py run scene.json --backend godot
    python3 afu_engine.py verify scene.json            # 三后端各出一份 + 逐帧比对（验收）
    python3 afu_engine.py diff a.mp4 b.mp4 --size 640x360   # 两份成片的像素差
    python3 afu_engine.py map out/<name>               # 看 t1/t2/t3 对应哪个后端（内部用）

## 后端

| backend | 底层 | 适合 | 状态（2026-12-01 check） |
|---------|------|------|--------------------------|
| blender | Blender 4.2.23 LTS / Cycles CPU | 逼近真、软阴影、复杂材质光照，慢 | OK |
| three   | three.js + chrome-headless-shell(SwiftShader) | 实时风格、几何/数据可视化、极快 | OK |
| godot   | Godot 4.3 / gl_compatibility + Xvfb + llvmpipe | 游戏场景、摄像机路径、glb 角色、交互逻辑 | OK（软渲染） |

依赖：`xvfb`、`libgl1-mesa-dri`（llvmpipe）。Godot 启动形如
`xvfb-run -a -s "-screen 0 WxHx24" godot --path backends/godot --rendering-driver opengl3 --resolution WxH -- scene.json frames/`，
CPU 用 `taskset -c 0-3` 限 4 线程（家机 6 核，不超 75%）。

Godot 可执行文件是**自动探测**的：`resolve_godot()` 依次扫 `AFU_GODOT` → `vendor/godot/` → work/tools/godot43 → work/tools → /opt/data/tools，
每个候选跑 `--version` 取最高版本；低于 4.3 打警告（阴影不出图）。强制指定某版：`AFU_GODOT=/path/to/Godot_v4.x`（env 优先，不再自动挑）。

## 自包含（vendor/）与搬运

引擎的可执行依赖都收在 `vendor/` 里，路径解析是**先 vendor 后系统**（`_prefer()`）：

| vendor 子目录 | 内容 | 体积 |
|---|---|---|
| `vendor/blender/` | Blender 4.2.23 LTS 整目录 | 1.3G |
| `vendor/three-render/` | chrome-headless-shell + node_modules(three) | 1.1G |
| `vendor/godot/` | Godot 4.3 单一可执行 | 107M |

本机这三份是**硬链**（`sudo cp -al`，blender 属 root 必须 sudo），所以 `vendor/` 看着 2.4G，实际不额外占盘。
`vendor/` 不进 git（见 .gitignore）。

搬运 / 交接给别人的机器：

    ./install.sh                                # 体检：Python / 系统包 / vendor / 三个后端，缺什么报什么
    ./install.sh --fix                          # 缺的 apt 包直接装上
    ./install.sh --register                     # 把 SKILL.md 注册进 Hermes 技能目录
    ./pack.sh size                              # 看各组件体积
    ./pack.sh pack                              # -> dist/afu-engine-<日期>.tar.gz（约 1.4G，1-2 分钟）
    ./pack.sh verify                            # sha256 + 包内 blender/chrome/godot/install.sh/SKILL.md
    ./pack.sh unpack dist/afu-engine-xxxx.tar.gz   # 解到当前目录并自动跑 install.sh

实测：解到 `/tmp` 的副本 `BLENDER/THREE_RENDER/GODOT` 三个路径全部指向 `自己/vendor/...`，`run --backend three` 正常出片，
原目录完全不参与 —— 这就是「可搬运」的证据。**看 `afu_paths.THREE_RENDER` 的实际值，别看跑没跑通**（本机原路径还在时会骗人）。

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
  "render": {"samples": 24, "threads": 4, "sanitize": true},
  "objects": [
    {"type": "cube", "pos": [0,1,0], "scale": 1.2, "color": [0.55,0.65,0.85]},
    {"type": "sphere", "pos": [2,0.9,0], "scale": 0.9, "color": [0.9,0.6,0.35], "roughness": 0.42},
    {"type": "torus", "pos": [-2,0.8,0], "yaw": 30, "color": [0.45,0.8,0.6]},
    {"type": "glb", "src": "/abs/path/model.glb", "pos": [0,0,0], "scale": 1.0, "yaw": 30}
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

带 glb（assets/afu_bot.glb，方块身/球头/红天线）三后端同场景成片，640x360 / 24fps / 3s：
- https://console2.yaisby.xyz/site/vid/afu_bot_three.mp4
- https://console2.yaisby.xyz/site/vid/afu_bot_godot.mp4
- https://console2.yaisby.xyz/site/vid/afu_bot_blender.mp4

早期纯图元样片：`/site/vid/demo_three.mp4`、`/site/vid/demo_blender.mp4`

## 目录

- `afu_engine.py` 调度器（CLI）
- `afu_scene.py` 场景规范 / 默认值 / 校验 / 坐标烘焙（**单一来源**）
- `afu_sanitize.py` 出片去指纹
- `backends/blender_scene.py` bpy 脚本，`blender -b -P` 调用
- `backends/three_scene.html` / `three_scene.mjs` 场景模板 + 无头 chrome 驱动器
- `backends/godot/` Godot 工程（project.godot / main.tscn / main.gd）
- `assets/make_test_glb.py` 造测试 glb
- `scene_*.json` 示例配方（`scene_cake.json` 最简、`scene_glb_*.json` 带模型、`scene_showcase_*.json` 正式片；
  旧的 `job_*.json` 已全部按新规范迁移，那批文件里内嵌的 `engine` 改成出片时用 `--backend`）
- `scratch/` 一次性调试脚本（校准 / 测雾 / 探环境等），不属于运行时，只留档
- `out/<name>/frames/` 帧序列，`out/<name>/<name>.mp4` 成片（不入 git）

## 坑（踩过的）

- Godot 4.1 的 gl_compatibility 在 llvmpipe 下**阴影完全不出**（开/关逐像素相同）；换 4.3 才正常。
- Godot 里 Node 没有 `quit()`，退出要 `get_tree().quit()`，否则脚本报错后进程挂住。
- Godot 无显示器必须 `xvfb-run`；`--headless` 是 dummy 渲染器，出不了图。
- 三后端坐标口径统一 Y-up；Blender 侧必须 swap 到 Z-up，否则模型躺倒。
- `pkill -f Godot_v4` 会把自己这条 shell 一起杀掉（命令行含同名字符串），按 pid 杀。
- 分辨率必须是偶数，`afu_scene.load()` 会自动向上对齐，三个后端拿到同一尺寸。

## 待办

- 文字/字幕层
- 音轨混入（旧 README 写过 `audio` 键，但三个后端和调度器里从来没有消费代码，已从示例场景移除）
- obj/fbx 导入
- 镜头关键帧（现在是固定环绕）
- 三后端一致性：跨引擎逐帧差在黑背景/雾边缘处仍偏大（曾测 7.4 / 16.2，阈值 6），属半成品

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
