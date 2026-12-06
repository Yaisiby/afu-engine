# backends/ —— 后端插件目录

## 文件分工

| 文件 | 作用 |
|---|---|
| `*_backend.py` | 适配器，由 `afu_engine.py` 自动发现（新增后端仅需改动此处） |
| `blender_scene.py` | 在 Blender 内部执行的脚本（读取 baked job） |
| `three_scene.mjs` / `three_scene.html` | three.js 渲染器（node + headless chrome） |
| `godot/` | Godot 工程（main.gd / main.tscn / project.godot） |

## 新增后端（无需修改 afu_engine.py）

在本目录内添加 `<名称>_backend.py`：

```python
NAME = "myengine"          # --backend myengine
LABEL = "MyEngine (一句话描述)"

def check(ctx):
    """返回 (是否可用, 缺失项列表)。ctx 中包含 blender / three_render / godot / backends / vendor 路径。"""
    return True, []

def command(sc, baked_path, frames, ctx):
    """返回 (命令列表, 环境变量 dict 或 None)。后端自行输出 PNG 至 frames/，命名为 %04d.png。"""
    return ["myengine-cli", baked_path, frames], None
```

约定：

1. 后端必须自行输出 PNG 帧至 `frames/`，自 `0000.png` 起连续编号；mp4 合成与元数据清理由调度器统一完成。
2. 适配器内不得硬编码绝对路径，路径一律通过 `ctx` 获取。
3. `check()` 不执行耗时操作，仅检查文件是否存在及是否可执行。
4. `command()` 可设置 `LIBGL_ALWAYS_SOFTWARE` 等环境变量，通过返回值的第二项传入。

添加后执行 `python3 afu_engine.py check` 即可识别，`--backend myengine` 即可调用。

## 模板：`example_backend.py.disabled`

基于 ffmpeg 输出纯色帧的最小可用后端。移除文件名中的 `.disabled` 后缀后，`check` 会将其列出。
实测流程：重命名 → `check` 增加一行 example → `run --backend example` 输出 192 帧耗时 0.8 秒。
可用于验证插件链路（发现 → check → command → 合片），也可作为编写新后端的骨架。

## 现有后端

| NAME | 渲染方式 | 速度参考（960×540） | 适用场景 |
|---|---|---|---|
| `three` | headless chrome + SwiftShader | 约 0.07 s/帧 | 速度快，适合图形验证与逻辑调试 |
| `blender` | Cycles CPU / EEVEE GPU | 0.9 s/帧（Cycles）· 1.56 s/帧（EEVEE GPU） | 材质质感、软阴影 |
| `godot` | xvfb + llvmpipe 软件渲染 | 约 0.2 s/帧 | 游戏场景、角色 glb |

三者读取同一份 baked job，画面差异仅来自渲染器本身。
