# backends/ —— 后端插件目录

## 文件分工

| 文件 | 是什么 |
|---|---|
| `*_backend.py` | **适配器**，被 `afu_engine.py` 自动发现（唯一需要改/加的东西） |
| `blender_scene.py` | Blender 内部跑的脚本（吃 baked job） |
| `three_scene.mjs` / `three_scene.html` | three.js 渲染器（node + headless chrome） |
| `godot/` | Godot 工程（main.gd / main.tscn / project.godot） |

## 加一个新后端（不用改 afu_engine.py）

往这个目录丢一个 `<名字>_backend.py`：

```python
NAME = "myengine"          # --backend myengine
LABEL = "MyEngine (一句话描述)"

def check(ctx):
    """返回 (可用吗, 缺什么列表)。ctx 里有 blender / three_render / godot / backends / vendor 路径。"""
    return True, []

def command(sc, baked_path, frames, ctx):
    """返回 (命令列表, 环境变量dict或None)。引擎自己出 PNG 到 frames/，命名 %04d.png。"""
    return ["myengine-cli", baked_path, frames], None
```

规矩：

1. **必须自己出 PNG 帧**到 `frames/`，命名 `0000.png` 起连续编号；合成 mp4、洗元数据由调度器统一做。
2. 不许在适配器里写死绝对路径，一律从 `ctx` 拿。
3. `check()` 别执行重活，只看文件在不在、可执行不可执行。
4. `command()` 里可以设 `LIBGL_ALWAYS_SOFTWARE` 这类环境变量，返回第二项。

放进去后 `python3 afu_engine.py check` 立刻能看到它，`--backend myengine` 就能用。

## 现成模板：`example_backend.py.disabled`

纯 ffmpeg 出纯色帧的**最小可跑后端**，改名去掉 `.disabled` 就会出现在 `check` 里。
实测：改完名 → `check` 多一行 example → `run --backend example` 192 帧 0.8 秒出片。
拿它验插件链路（发现→check→command→合片）是不是通的，也直接当写新后端的骨架抄。

## 当前三个

| NAME | 渲染方式 | 速度参考（960x540） | 适合 |
|---|---|---|---|
| `three` | headless chrome + SwiftShader | ~0.07 s/帧 | 快、图形化、验证逻辑 |
| `blender` | Cycles CPU / EEVEE GPU | 0.9 s/帧(Cycles) · 1.56 s/帧(EEVEE GPU) | 质感、软阴影 |
| `godot` | xvfb + llvmpipe 软件渲染 | ~0.2 s/帧 | 游戏感、角色 glb |

三者吃的是同一份 baked job，画面差异只来自渲染器本身。
