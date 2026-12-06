# afu-engine

[![CI](https://github.com/Yaisiby/afu-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/Yaisiby/afu-engine/actions/workflows/ci.yml)

一个可切换渲染后端的出片调度器。同一份场景配方（`scene.json`）可交由 Blender、three.js 或 Godot 渲染，
帧序列统一经 ffmpeg 合成视频。配方中不包含引擎字段，后端由命令行参数 `--backend` 指定。

![同一份 scene_demo_readme.json，三个后端各出一份](docs/demo.gif)

上图为同一份配方（`scene_demo_readme.json`，480×270，36 帧）分别由 Cycles CPU、SwiftShader、llvmpipe 渲染的结果。
三份成片逐帧比对：blender 与 three 平均像素差 6.2/255，three 与 godot 4.8/255。
金属度 1.0 的纯镜面例外，原因见「已知问题与限制」。

## 用法

    python3 afu_engine.py check                        # 检查各后端可用性
    python3 afu_engine.py example > scene.json         # 输出示例配方
    python3 afu_engine.py run scene.json               # 使用默认后端出片 -> out/<name>/<name>.mp4
    python3 afu_engine.py run scene.json --backend godot
    python3 afu_engine.py verify scene.json            # 三后端各出一份并逐帧比对（验收）
    python3 afu_engine.py diff a.mp4 b.mp4 --size 640x360   # 计算两份成片的像素差
    python3 afu_engine.py map out/<name>               # 查看 t1/t2/t3 对应的后端（调试用）

## 测试与 CI

`.github/workflows/ci.yml` 包含两个 job，在 push 到 main 和提交 PR 时触发：

- `spec`：不安装渲染引擎，仅依赖 Python。执行 `bash -n install.sh`、`compileall`、
  `scripts/ci_spec.py`（14 条配方约定：未知字段必须点名、废弃字段 `engine`/`aim_z`、奇数分辨率自动对齐、
  `supersample=4` 报错、相对路径按 scene 目录解析、关键帧少于 2 个报错等）。
- `render`：通过 `./install.sh --engine-source=download` 安装三个后端，用同一份 `scenes/ci_smoke.json`
  各输出 8 帧，由 `scripts/ci_check.py` 校验每份均为 320×180 / 8 帧 / h264 / 非黑屏；
  跨后端平均像素差 ≤20、P95 ≤60；最后 three 连续运行两次，md5 必须逐字节相同（可复现性）。

本地按 CI 流程执行（引擎已安装）：

    python3 scripts/ci_spec.py
    for b in blender godot three; do
      python3 afu_engine.py run scenes/ci_smoke.json --backend $b
      cp out/ci_smoke/ci_smoke.mp4 /tmp/ci/$b.mp4
    done
    python3 scripts/ci_check.py --dir /tmp/ci --frames 8 --size 320x180 --fps 8

阈值设置较宽：跨引擎光照差异是客观存在的（当前 blender 与 godot 平均 8.10/255），
CI 仅用于拦截整体性故障，如黑屏、相机异常、模型丢失。像素级金标需待三个后端的光照模型统一后启用。

## 后端

| backend | 底层实现 | 适用场景 | 状态（2026-12-01 check） |
|---------|----------|----------|--------------------------|
| blender | Blender 4.2.23 LTS / Cycles CPU | 接近真实的光照、软阴影、复杂材质，速度较慢 | OK |
| three   | three.js + chrome-headless-shell（SwiftShader） | 实时风格、几何与数据可视化，速度最快 | OK |
| godot   | Godot 4.3 / **vulkan（lavapipe 软渲染）** + Xvfb | 游戏场景、摄像机路径、glb 角色、交互逻辑 | OK（软渲染） |

Python 侧仅有两个依赖：`numpy`、`Pillow`（文字层使用 `PIL`）。Debian/Ubuntu 可通过
`apt install python3-numpy python3-pil` 安装，其他系统使用 `python3 -m pip install -r requirements.txt`。
`./install.sh` 会预先检查这两项，缺失时指出具体名称并跳过可用性检查，不会在 `import` 处抛出 traceback。

系统依赖：`xvfb`、`libgl1-mesa-dri`（提供 lavapipe/llvmpipe）。Godot 的启动命令形如
`xvfb-run -a -s "-screen 0 WxHx24" godot --path backends/godot --rendering-driver vulkan --resolution WxH -- scene.json frames/`，
CPU 侧通过 `taskset -c 0-3` 限制为 4 线程（6 核环境下不超过 75% 占用）。

> 不建议使用 `opengl3`：Godot 4.x 的 gl_compatibility 后端在开启阴影时环境光被重复计算约 3.2 倍，画面整体偏亮。
> 代码中已加入拦截，设置 `AFU_GODOT_DRIVER=opengl3` 会直接 `SystemExit`；仅在需要对照实验时设置
> `AFU_ALLOW_BROKEN_DRIVER=1`。

Godot 可执行文件采用自动探测：`resolve_godot()` 依次检查 `AFU_GODOT`、PATH 中的 `godot4`/`godot`、
`vendor/godot/`、`/opt/godot`、`/usr/local/godot`，对每个候选项执行 `--version` 并选取最高版本；
低于 4.3 会给出警告（阴影不输出）。强制指定版本：`AFU_GODOT=/path/to/Godot_v4.x`。

## 自包含（vendor/）与迁移

渲染引擎的可执行依赖统一收在 `vendor/` 中，路径解析顺序为**先 vendor 后系统**（`_prefer()`）：

| vendor 子目录 | 内容 | 体积 |
|---|---|---|
| `vendor/blender/` | Blender 4.2.23 LTS 完整目录 | 1.3 GB |
| `vendor/three-render/` | chrome-headless-shell + node_modules(three) | 1.1 GB |
| `vendor/godot/` | Godot 4.3 单一可执行文件 | 107 MB |

本机这三份目录为硬链接（`sudo cp -al`；blender 属 root，需 sudo），因此 `vendor/` 显示占用 2.4 GB，
实际不额外占用磁盘。`vendor/` 不纳入 git（见 .gitignore）。

更换机器时三条路径任选其一，代码保持一致。

    # A. 下载（推荐：版本固定，渲染结果可复现）
    ./install.sh --engine-source=download       # blender 4.2.23 + godot 4.3 + chrome-headless-shell + three.js，安装至 vendor/
    # B. 使用系统已安装版本（apt/snap/brew），版本不符时直接报错，不降级运行
    ./install.sh --engine-source=system         # 需要 export AFU_CHROME=$(which google-chrome)
    # C. vendor/ 已完整
    ./install.sh                                # 仅做可用性检查

    ./install.sh --fix                          # 直接安装缺失依赖（numpy/Pillow/ffmpeg/xvfb/node/npm/curl/unzip）
    ./install.sh --register                     # 将 SKILL.md 注册到 Hermes 技能目录
    ./pack.sh pack                              # 打包为 dist/afu-engine-<日期>.tar.gz（含 vendor，约 1.4 GB）
    ./pack.sh unpack dist/afu-engine-xxxx.tar.gz   # 解压到当前目录并自动执行 install.sh

2026-12-06 全流程实测（从空仓库安装）：

    git clone <repo> /tmp/x        # 2.8 MB，vendor 不纳入 git
    ./install.sh --engine-source=download
    python3 afu_engine.py run scene_glb_{three,godot,blender}.json --backend ...

安装源顺序：Blender 走 TUNA 镜像（1.3 GB）、Godot 走 ghfast 镜像（107 MB）、chrome-headless-shell 走 npmmirror
（113 MB）、three.js 走 npm。安装完成后 `check` 显示三个后端均正常，三份成片与原仓库逐帧比对 12/12 帧像素差为 0。
本机网络环境下 `download.blender.org` 返回 403、`github.com` 不可达、`storage.googleapis.com` 约 30 KB/s，
因此脚本采用「国内镜像优先、官方源兜底」的顺序，并设置 `--speed-limit 8192 --speed-time 20`：
速率低于 8 KB/s 持续 20 秒即切换源。

解包后的副本中，`BLENDER`、`THREE_RENDER`、`GODOT` 三个路径均指向副本自身的 `vendor/` 目录，原目录不参与解析。
判断迁移是否生效应检查 `afu_paths.THREE_RENDER` 的实际取值——在原路径仍然存在的情况下，仅凭运行成功无法得出该结论。

**未纳入 vendor 的依赖**（更换机器时需单独安装，install.sh 会逐项检查）：

- `ffmpeg` 使用系统 `/usr/bin/ffmpeg`，`ldd` 依赖 215 个系统 .so，未放入 vendor。
  目标机执行 `apt install ffmpeg`，或替换为 johnvansickle 静态编译版本并调整 `afu_paths.py` 的解析顺序。
- `xvfb`、`libgl1-mesa-dri`（llvmpipe）、`node`、`taskset`（util-linux）同为系统包，
  执行 `apt install xvfb nodejs util-linux`。
- 架构限定 x86_64 Linux，glibc 版本不得低于本机（Ubuntu 24.04 / glibc 2.39）。

## 后端即插件

`afu_engine.py` 启动时扫描 `backends/*_backend.py`，每个模块自行声明：

```python
NAME = "myengine"          # --backend myengine
LABEL = "MyEngine (人看的描述)"
def check(ctx): ...        # -> (可用吗, [缺什么])，ctx 里是各后端路径
def command(sc, baked_path, frames, ctx): ...   # -> ([命令行], env或None)
```

新增渲染器只需在 `backends/` 中放入一个文件，`check` 即可识别。约束：必须自行输出 `%04d.png` 到 `frames/`，
合片与元数据清理由调度器统一完成；不得硬编码绝对路径，路径应通过 `ctx` 获取。详见 `backends/README.md`。

适用范围：插件在进程启动时扫描目录发现，不支持运行期间热加载已编译的动态库。

## 场景规范（以 `afu_scene.py` 顶部注释为准）

- 坐标：右手坐标系，**Y 轴向上**，单位米（Blender 的 Z-up 由 bake 阶段自动转换）
- 相机：等距环绕。`az = 2π·turns·t`，`pos = (r·cos az, height, r·sin az)`
- `fov`：**垂直**视角（度）；Blender 端设置 `sensor_fit=VERTICAL`
- 颜色：**线性** RGB 范围 0–1（非 sRGB），由各后端分别转换
- 光照：一盏平行光 + 均匀环境光；输出 sRGB，不做色调映射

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

顶层字段 `name, width, height, fps, seconds`，加五个配置段 `camera / world / light / ground / render`，
以及 `objects`。未填写的字段一律取自 `afu_scene.DEFAULTS`（修改默认值只改该处，后端不应另建一份）。

物体字段：`type`（cube / sphere / torus / cylinder / cone / glb）、`pos` [x,y,z]（**y 为高度**）、`scale`、
`yaw`（绕 Y 轴角度，单轴）、`color`、`roughness`、`metalness`；glb 使用 `src`（绝对路径，三个后端均支持）。
几何尺寸（cube 为 2m 边长、sphere 半径 1m 等）定义在 `afu_scene.GEOMETRY`。

`render.samples` 仅对 blender 有效，`threads` 为 blender 的 CPU 线程数（6 核环境下不超过 4）。

### 音轨（audio）

    "audio": {"src": "/abs/bgm.wav", "offset": 0.0, "volume": 0.8,
              "fade_in": 0.4, "fade_out": 0.6, "loop": false}

- `src` 为绝对路径，支持 wav/mp3/flac/m4a（由 ffmpeg 解码）；`offset` 单位为秒，表示从音频的第几秒开始截取
- `volume` 范围 0–2；`fade_in` 相对音频起点，`fade_out` 相对成片结尾，单位为秒
- `loop: true` 时短音频循环铺满全片；音频短于成片且未开启 loop 时自动补静音
- 成片时长固定为 `frames/fps`；音频为 aac 192k/48kHz，**视频流直接 copy，不重新编码**
- 注意：ffmpeg 原生 aac 编码器会向首帧写入 `Lavc60.x` 版本串（位于 mdat 内，SEI 过滤器无法清除），
  因此混音必须携带 `-flags:a +bitexact`，否则元数据清理阶段会报告残留

### 文字与字幕层（overlay）

    "overlay": {"text": [
      {"text": "主标题", "t": [0, 3], "y": 0.84, "size": 0.075, "align": "center"},
      {"text": "副标题\n第二行", "t": [0.5, 3], "size": 0.038, "color": [0.75, 0.8, 0.9]}
    ], "srt": "/abs/subs.srt"}

- 出帧后由 PIL 绘制在画面上：**屏幕空间**，不参与光照、遮挡与景深
- `t` 为 [起始秒, 结束秒]；`x`/`y` 采用 0–1 归一化坐标（默认 0.5 / 0.88，即底部居中）
- `size` 为占画面**高度**的比例（0.06 表示 6%）；`align` 支持 left/center/right；`fade` 为淡入淡出秒数
- 颜色为 **sRGB** 0–1，与 3D 物体的线性色不属于同一色彩空间，不可直接沿用数值
- 支持 `\n` 换行与自动折行；`bg` 可添加半透明底条 `[r,g,b,a]`
- `srt` 读取标准 SRT 时间轴作为字幕，可与 `text` 同时使用；字体支持 `sans`/`serif`/绝对路径，
  本机解析为 Noto Sans CJK SC（ttc 第 2 个 face）

### 镜头关键帧（camera.keys）

    "camera": {"ease": "smooth", "keys": [
      {"t": 0.0, "pos": [7.5, 5.2, 3.0], "aim": [0, 1, 0]},
      {"t": 0.5, "pos": [3.2, 2.0, 5.6], "aim": [0, 1.1, 0], "fov": 36},
      {"t": 1.0, "pos": [-4.0, 1.2, 4.2], "aim": [0, 0.9, 0]}
    ]}

- `t` 为 0–1 归一化时间，至少 2 个关键帧，按 t 升序排列；`fov` 可省略（沿用 `camera.fov`）
- `ease` 支持 `smooth`（默认，smoothstep）与 `linear`
- 在 bake 阶段一次性展开为逐帧数组，三个后端使用同一份结果，不各自插值
- 存在 keys 时 `radius/height/turns` 失效

### 导入模型（obj / fbx / stl）

- `type` 写 `obj` / `fbx` / `stl`，调度器自动调用 Blender 转换为 glb，
  缓存至 `out/.cache/mesh/<hash>.glb`（源文件变更时依据 mtime 与 size 重新转换）
- 转换原因：Godot 4 运行时不提供 obj/fbx 导入器，仅支持 glTF；统一转为 glb 后三个后端使用同一份资源
- `material`：`keep`（默认，使用文件自带材质）或 `override`（用 `color` `roughness` `metalness` 覆盖）
- `glb` / `gltf` 直接读取，不经过转换

### 超采样（render.supersample）

- 可选 `2` 或 `3`：后端按 2x/3x 分辨率出图，再用 LANCZOS 缩放回目标尺寸
- 三个后端的抗锯齿差异由此统一（three 的 MSAA、Godot 的 TAA、Cycles 的采样均被该步骤归一）
- 代价按面积增长：2x 约为 4 倍像素。blender 上 2x 即 4 倍耗时，对速度敏感时可设为 1

### 已废弃字段（会被忽略）

| 旧写法 | 现行写法 | 忽略后果 |
|--------|----------|----------|
| 顶层 `engine` | `--backend` | 打印提示后丢弃 |
| `camera.aim_z` | `camera.aim: [x,y,z]` | 作为未知字段忽略，视线回落至默认朝上 1 米 |
| `objects[].rot` | `objects[].yaw` | 仍兼容，取 rot[1]，但仅支持单轴 |
| `objects[].rough` | `objects[].roughness` | 忽略，材质回落至默认值 0.42 |
| `objects[].aim_z` / 旧扁平 `samples`、`threads` | `camera.aim` / `render.*` | 忽略 |

`afu_scene.load()` 遇到未知的顶层、段内或物体字段时会打印
`[scene] ... 未知字段（已忽略）: ...`。出现该提示说明配方未完全生效，应先修正配方再出片。

## 性能实测（M920q，i5-8500T，6 核 / 16 GB / 无 GPU）

2026-12-01 复测，640×360 / 24fps / 1s（24 帧），示例场景（cube + sphere + torus + 地面 + 雾）：

- three：出帧 1.5s，含合成共 1.91s（42 KB）
- godot：出帧 3.1s，共 3.48s（51 KB）

更早批次数据（未于 12-01 复测）：

- three：640×360 / 30fps / 2s（60 帧）→ 出帧 3.2s，合计 3.6s
- blender：640×360 / 30fps / 2s / samples 12 → 202s（约 3.4s/帧）；320×180 / samples 8 → 0.9s/帧
- godot：640×360 / 24fps / 3s（72 帧）→ 约 0.2s/帧（首帧约 1.1s 用于启动引擎）

带 glb（`assets/afu_bot.glb`，方块身 / 球头 / 红色天线）同场景三后端成片，640×360 / 24fps / 3s，见
[v1.0.0 Release](https://github.com/Yaisiby/afu-engine/releases/tag/v1.0.0) 的附件：

- [afu_bot_three.mp4](https://github.com/Yaisiby/afu-engine/releases/download/v1.0.0/afu_bot_three.mp4)
- [afu_bot_godot.mp4](https://github.com/Yaisiby/afu-engine/releases/download/v1.0.0/afu_bot_godot.mp4)
- [afu_bot_blender.mp4](https://github.com/Yaisiby/afu-engine/releases/download/v1.0.0/afu_bot_blender.mp4)

本地复现：`python3 afu_engine.py run scene_glb_three.json --backend three`，成片位于 `out/glb_three/`。

## 场景中的路径

`scene.json` 中的 `objects[].src`、`audio.src`、`overlay.srt` 均可使用**相对路径**，相对基准为该 scene 文件自身所在目录
（例如 `scenes/v2_check.json` 中写 `../assets/test_import.obj`）。因此整个仓库移动到任意位置均可运行，无需修改配置。
同时支持绝对路径。文件不存在时会在加载阶段直接报错，不会延迟到渲染阶段才失败。

## 目录结构

- `afu_engine.py` 调度器（CLI）
- `afu_scene.py` 场景规范 / 默认值 / 校验 / 坐标烘焙（**单一来源**）
- `afu_sanitize.py` 出片元数据清理
- `backends/blender_scene.py` bpy 脚本，通过 `blender -b -P` 调用
- `backends/three_scene.html` / `three_scene.mjs` 场景模板与无头 chrome 驱动器
- `backends/godot/` Godot 工程（project.godot / main.tscn / main.gd）
- `assets/make_test_glb.py` 生成测试用 glb
- `scene_*.json` 示例配方（`scene_cake.json` 最简、`scene_glb_*.json` 带模型、`scene_showcase_*.json` 正式片；
  `scene_demo_readme.json` 为 README 开头的三后端对比图；旧 `job_*.json` 已全部迁移至新规范，
  其中内嵌的 `engine` 字段改为出片时通过 `--backend` 指定）
- `scratch/` 一次性调试脚本（校准 / 测雾 / 环境探测等），不属于运行时，不纳入仓库（.gitignore）
- `out/<name>/frames/` 帧序列，`out/<name>/<name>.mp4` 成片（不纳入 git）

## 已知问题与限制

- Godot 4.1 的 gl_compatibility 后端在 llvmpipe 下不输出阴影（开启与关闭逐像素相同），4.3 版本正常。
- Godot 中 Node 没有 `quit()` 方法，退出需调用 `get_tree().quit()`，否则脚本报错后进程挂起。
- Godot 在无显示环境下必须通过 `xvfb-run` 启动；`--headless` 使用 dummy 渲染器，无法输出图像。
- 三个后端统一采用 Y-up 坐标系；Blender 侧需转换为 Z-up，否则模型呈躺倒姿态。
- `pkill -f Godot_v4` 会同时终止命令行包含该字符串的当前 shell，应按 pid 终止进程。
- 分辨率宽高必须为偶数，`afu_scene.load()` 会自动向上对齐，三个后端获得一致尺寸。
- `metalness: 1.0` 且 `roughness` 接近 0 的纯镜面在 three / godot 中输出为**全黑**：这两个后端只有均匀环境光、
  没有环境贴图，镜面没有可反射的内容。需要金属质感时应设置 `metalness` ≤0.4 或提高 `roughness`；
  Blender 具备 GI，该问题不明显，仅在三个后端对比时暴露（demo 中的球初值为 1.0，呈现为黑块）。

## 功能状态

2026-12-05 补齐原待办四项：

- 文字与字幕层：`overlay.text` + `overlay.srt`，由 PIL 逐帧叠加（屏幕空间），见上文
- 音轨混入：`audio`，ffmpeg 混流 + 淡入淡出 + 循环 / 补静音，视频流不重新编码
- obj / fbx / stl 导入：Blender 转换为 glb 并缓存，支持 `material: keep|override`
- 镜头关键帧：`camera.keys`，bake 阶段展开为逐帧数组，三个后端共用
- 超采样 `render.supersample`：统一三个后端的抗锯齿差异

待办：

- 三后端一致性：跨引擎逐帧差在暗背景与雾边缘仍然偏大（2x 超采样后的最新 verify 结果待更新）
- 文字层为屏幕空间，不参与遮挡；如需文字参与场景深度，需实现 3D 字模

## 元数据清理（sanitize，默认启用）

三个后端出片后自动执行 `afu_sanitize.py`，配方中设置 `"render": {"sanitize": false}` 可关闭。

- PNG 帧：白名单保留 IHDR/IDAT/IEND/PLTE/tRNS/gAMA/cHRM/sRGB/iCCP/sBIT，
  丢弃 tEXt/zTXt/iTXt/eXIf/tIME/pHYs/oFFs。Blender Cycles 会写入
  `cycles.ViewLayer.samples`、`RenderTime`、`Camera`、`Scene`，清理后不再存在。
- MP4：以 `-map_metadata -1 -fflags +bitexact -flags:v/a +bitexact` 重新封装，
  移除 Lavf/Lavc 编码器串；再通过 `-bsf:v filter_units=remove_types=6` 丢弃 h264 SEI，
  移除 x264 core 版本串。hevc 对应类型为 39|40。
- 手动调用：`python3 afu_sanitize.py file.mp4`；仅报告不修改：`--report`。

注意事项：不要采用删除 mp4 box 的方式清理 udta/meta——stco/co64 中记录的是**绝对文件偏移**，
删除字节会导致播放器报 Invalid NAL unit size、整片无法解码。改用 SEI 过滤后实测解码逐帧 md5
与原片一致（89f622d4…），12 帧不变。

局限：仅清理文件写入的元数据，不改变画面本身。Cycles 路径追踪噪点、Godot 软阴影贴图与 three 实时近似
在画面上仍可区分；如需完全一致，须统一三个后端的光照模型。
