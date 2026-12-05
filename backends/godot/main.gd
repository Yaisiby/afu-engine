extends Node3D
# afu-engine godot 后端：只吃 bake 过的 job（Y-up、数值全显式）
# 用法: godot --path backends/godot --rendering-driver opengl3 -- <baked_job.json> <frames_dir>

# 颜色约定校准开关：Godot 的 albedo/背景若按 source_color(sRGB) 解释，
# 则把线性值编码成 sRGB 再喂进去才能和 Blender/three 对上。实测后再定。
var colors_srgb := true      # albedo/背景按 sRGB 解释（AFU_COLORS_SRGB=0/1 覆盖）
var sun_scale := 0.3183      # =1/π：Godot 的 Lambert BRDF 带 1/π 因子，three 的能量是裸辐照度
                             # （实测：平面灰 0.5 被 2.0 白光灯照，three=77 / godot 在 scale=1 时=134）
var amb_scale := 1.0         # 实测：环境项两家本来就在同一尺度（46/50/54 vs 48/48/56）
var DBG := OS.get_environment("AFU_DEBUG_CAM") == "1"
var no_spec := true          # 关白色高光：掠射角会把地面糊成白光（AFU_NO_SPEC=0 覆盖）

var JOB := {}
var OUT := ""
var W := 640
var H := 360
var TOTAL := 72
var cam: Camera3D

func _quit(code: int) -> void:
	get_tree().quit(code)

func _c(v: Array) -> Color:
	var col := Color(float(v[0]), float(v[1]), float(v[2]))
	if colors_srgb:
		return col.linear_to_srgb()
	return col

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() < 2:
		printerr("用法: -- <job.json> <frames_dir>")
		_quit(2)
		return
	OUT = args[1]
	var f := FileAccess.open(args[0], FileAccess.READ)
	if f == null:
		printerr("读不到 job: " + args[0])
		_quit(3)
		return
	var parsed = JSON.parse_string(f.get_as_text())
	f.close()
	if typeof(parsed) != TYPE_DICTIONARY:
		printerr("job.json 解析失败")
		_quit(3)
		return
	JOB = parsed
	var e_srgb := OS.get_environment("AFU_COLORS_SRGB")
	if e_srgb != "":
		colors_srgb = e_srgb == "1"
	var e_sun := OS.get_environment("AFU_SUN_SCALE")
	if e_sun != "":
		sun_scale = float(e_sun)
	var e_ns := OS.get_environment("AFU_NO_SPEC")
	if e_ns != "":
		no_spec = e_ns == "1"
	var e_amb := OS.get_environment("AFU_AMB_SCALE")
	if e_amb != "":
		amb_scale = float(e_amb)
	W = int(JOB["width"])
	H = int(JOB["height"])
	TOTAL = int(JOB["frames"])
	DisplayServer.window_set_size(Vector2i(W, H))
	get_viewport().size = Vector2i(W, H)
	_build()
	DirAccess.make_dir_recursive_absolute(OUT)
	_run()

func _mat(o: Dictionary) -> StandardMaterial3D:
	var m := StandardMaterial3D.new()
	m.albedo_color = _c(o["color"])
	m.roughness = float(o["roughness"])
	m.metallic = float(o["metalness"])
	if no_spec:
		m.specular_mode = BaseMaterial3D.SPECULAR_DISABLED
	return m

func _mesh(o: Dictionary) -> Mesh:
	var g: Dictionary = o.get("geom", {})
	match String(o["type"]):
		"cube":
			var b := BoxMesh.new()
			var s := float(g["size"])
			b.size = Vector3(s, s, s)
			b.material = _mat(o)
			return b
		"sphere":
			var sp := SphereMesh.new()
			sp.radius = float(g["radius"])
			sp.height = float(g["radius"]) * 2.0
			sp.radial_segments = int(g["segments"])
			sp.rings = int(g["rings"])
			sp.material = _mat(o)
			return sp
		"torus":
			var t := TorusMesh.new()
			t.inner_radius = float(g["major"]) - float(g["minor"])
			t.outer_radius = float(g["major"]) + float(g["minor"])
			t.rings = int(g["tubular"])
			t.ring_segments = int(g["radial"])
			t.material = _mat(o)
			return t
		"cylinder":
			var cy := CylinderMesh.new()
			cy.top_radius = float(g["radius"])
			cy.bottom_radius = float(g["radius"])
			cy.height = float(g["height"])
			cy.radial_segments = int(g["segments"])
			cy.material = _mat(o)
			return cy
		"cone":
			var co := CylinderMesh.new()
			co.top_radius = 0.0
			co.bottom_radius = float(g["radius"])
			co.height = float(g["height"])
			co.radial_segments = int(g["segments"])
			co.material = _mat(o)
			return co
	return null

func _load_glb(src: String) -> Node3D:
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	if doc.append_from_file(src, state) != OK:
		printerr("glb 载入失败 " + src)
		return null
	var n = doc.generate_scene(state)
	if n is Node3D:
		return n
	printerr("glb 场景不是 Node3D")
	return null

func _vec(a: Array) -> Vector3:
	return Vector3(float(a[0]), float(a[1]), float(a[2]))

func _build() -> void:
	var wd: Dictionary = JOB["world"]
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = _c(wd["background"])
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = _c(wd["ambient_color"])
	env.ambient_light_energy = float(wd["ambient_energy"]) * amb_scale
	env.tonemap_mode = Environment.TONE_MAPPER_LINEAR
	if OS.get_environment("AFU_RL_DISABLED") == "1":
		env.reflected_light_source = Environment.REFLECTION_SOURCE_DISABLED
	var fogv = wd.get("fog")
	var fog: Dictionary = fogv if fogv is Dictionary else {}
	if fog.size() > 0:
		env.fog_enabled = true
		env.fog_mode = Environment.FOG_MODE_DEPTH
		# 实测：雾色按线性直接使用（Godot 对 fog_light_color 不做 sRGB 解码，和 albedo 不一致）
		var fogc: Array = fog["color"]
		env.fog_light_color = Color(float(fogc[0]), float(fogc[1]), float(fogc[2]))
		env.fog_light_energy = 1.0
		env.fog_depth_begin = float(fog["start"])
		env.fog_depth_end = float(fog["end"])
	var we := WorldEnvironment.new()
	we.environment = env
	add_child(we)

	# 地面
	var gr: Dictionary = JOB["ground"]
	var gm := PlaneMesh.new()
	gm.size = Vector2(float(gr["size"]), float(gr["size"]))
	var gmat := StandardMaterial3D.new()
	gmat.albedo_color = _c(gr["color"])
	gmat.roughness = float(gr["roughness"])
	if OS.get_environment("AFU_GND_ROUGH1") == "1":
		gmat.roughness = 1.0
	gmat.metallic = 0.0
	if no_spec:
		gmat.specular_mode = BaseMaterial3D.SPECULAR_DISABLED
	gm.material = gmat
	var ground := MeshInstance3D.new()
	ground.mesh = gm
	add_child(ground)

	# 平行光
	var li: Dictionary = JOB["light"]
	var d := _vec(li["dir"])
	var sun := DirectionalLight3D.new()
	sun.light_energy = float(li["energy"]) * sun_scale
	sun.light_color = _c(li["color"])
	sun.shadow_enabled = true
	if OS.get_environment("AFU_NO_SHADOW") == "1":
		sun.shadow_enabled = false
	sun.directional_shadow_mode = DirectionalLight3D.SHADOW_ORTHOGONAL
	# 视锥越小，单像素覆盖的场景范围越小 → 阴影边缘越锐；three 那边 frustum 只有 ±12
	var smd := OS.get_environment("AFU_SHADOW_MAXD")
	var sb := OS.get_environment("AFU_SHADOW_BIAS")
	var snb := OS.get_environment("AFU_SHADOW_NBIAS")
	if smd == "":
		smd = "30"
	if sb == "":
		sb = "0.02"
	if snb == "":
		snb = "1.0"
	sun.directional_shadow_max_distance = float(smd)
	sun.shadow_bias = float(sb)
	sun.shadow_normal_bias = float(snb)
	# softness 在配方里是角度（度），Blender 的 sun.data.angle 也用弧度换算过；
	# Godot 的 light_angular_distance 收弧度，直接塞 1.5 会被当成 86° → 阴影糊成一片
	sun.light_angular_distance = deg_to_rad(float(li["softness"]))
	if OS.get_environment("AFU_LIGHT_INDIRECT") == "0":
		sun.light_indirect_energy = 0.0
	# look_at 的 up 与视线平行会退化（正上方打光时），换一个垂直向量
	var up := Vector3.UP if abs(d.normalized().y) < 0.99 else Vector3.BACK
	sun.look_at_from_position(d * 40.0, Vector3.ZERO, up)
	add_child(sun)

	# 物体
	for o in (JOB["objects"] as Array):
		var od: Dictionary = o
		var pos := _vec(od["pos"])
		var s := float(od["scale"])
		if String(od["type"]) == "glb":
			var src := String(od["src"])
			var n := _load_glb(src)
			if n != null:
				n.position = pos
				n.scale = Vector3(s, s, s)
				n.rotation_degrees = Vector3(0, float(od["yaw"]), 0)
				if String(od.get("material", "keep")) == "override":
					var om := _mat(od)
					for mi in n.find_children("*", "MeshInstance3D", true, false):
						(mi as MeshInstance3D).material_override = om
				add_child(n)
			continue
		var m := _mesh(od)
		if m == null:
			continue
		var mi := MeshInstance3D.new()
		mi.mesh = m
		mi.position = pos
		mi.scale = Vector3(s, s, s)
		mi.rotation_degrees = Vector3(0, float(od["yaw"]), 0)
		add_child(mi)

	# 相机
	var cc: Dictionary = JOB["camera"]
	cam = Camera3D.new()
	cam.fov = float(cc["fov"])          # Godot 的 fov 默认就是垂直视角
	cam.keep_aspect = Camera3D.KEEP_HEIGHT
	cam.near = 0.1
	cam.far = 1000.0
	add_child(cam)
	cam.current = true

func _run() -> void:
	var cc: Dictionary = JOB["camera"]
	var radius := float(cc["radius"])
	var height := float(cc["height"])
	var turns := float(cc["turns"])
	var aim := _vec(cc["aim"])
	var cframes: Array = cc.get("frames", [])
	var t0 := Time.get_ticks_msec()
	for i in range(TOTAL):
		var t := float(i) / float(TOTAL)
		if cframes.size() > i:
			# 关键帧轨道：位置/朝向/焦距都来自调度器烘焙好的逐帧数组
			var cf: Dictionary = cframes[i]
			cam.global_position = _vec(cf["pos"])
			cam.look_at(_vec(cf["aim"]), Vector3.UP)
			cam.fov = float(cf["fov"])
		else:
			var az := TAU * turns * t
			cam.global_position = Vector3(radius * cos(az), height, radius * sin(az))
			cam.look_at(aim, Vector3.UP)
		if DBG:
			print("[cam] %d %.4f %.4f %.4f" % [i, cam.global_position.x, cam.global_position.y, cam.global_position.z])
		# 先让本帧的相机变更提交（process_frame），再等它画完；只等一次 frame_post_draw
		# 会拿到变更前的那张图（相机移动快时整帧错位一帧）
		await get_tree().process_frame
		await RenderingServer.frame_post_draw
		var img := get_viewport().get_texture().get_image()
		var path := "%s/%04d.png" % [OUT, i]
		if img.save_png(path) != OK:
			printerr("存帧失败 " + path)
			_quit(4)
			return
		if i == 0 or (i + 1) % 10 == 0 or i == TOTAL - 1:
			var s := (Time.get_ticks_msec() - t0) / 1000.0
			print("[godot] %d/%d  %.0f ms/帧  已用 %.1fs" % [i + 1, TOTAL, (s * 1000.0) / (i + 1), s])
	print("[godot] DONE")
	_quit(0)
