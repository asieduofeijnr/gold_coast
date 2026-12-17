extends Node
## The speed walk: how fast the game draws on the real map, at its busiest. It
## starts the town with its people out (the market open, customers at the chop
## bar, the trotro running), walks her from her door across the main road,
## through the station's yard and round the market, to the chop bar and the
## trotro stop, then looks over the station zoomed right out. It measures the
## frame rate on each part of the walk, with vsync off (so it isn't held to the
## screen's refresh rate), and prints how it went.
##
## The goal: 87 frames a second or more with the web's renderer on the Mac
## (the first town's slowest in Job 16, which an ordinary laptop drew at 60).
## That was read off the F8 counter, which shows the frame rate over each
## second, so a part of the walk holds the goal if every one of its seconds
## does. It also says how fast its slowest frames were (95% of frames were at
## least that fast), which a short hitch pulls down.
## Run it with a window, from the gold-coast folder:
##   $GODOT --path . --rendering-method gl_compatibility res://tests/speed_walk.tscn
## It exits with 0 if every part held the goal, or 1 if any didn't.

const MAIN_SCENE := preload("res://scenes/main/main.tscn")
## The frame rate to hold, in frames a second.
const GOAL := 87.0
## How long the town gets to come to life first, in game seconds (at 4 times speed).
const WARM_UP := 40.0
## How long to look over the station zoomed out, in seconds.
const LOOK_SECONDS := 8.0

var _frame_times: Array[float] = []
var _last_frame := 0
var _measuring := false
# Where each frame's time went, in milliseconds, added up over what's measured:
# the game's scripts, the physics, and drawing (the CPU's part and the GPU's).
var _spent := {"scripts": 0.0, "physics": 0.0, "drawing (CPU)": 0.0, "drawing (GPU)": 0.0}


func _ready() -> void:
	DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
	RenderingServer.viewport_set_measure_render_time(get_viewport().get_viewport_rid(), true)
	# In front, and kept there: macOS stops drawing a window that's covered up,
	# which would make it look far quicker than it is.
	get_window().always_on_top = true
	DisplayServer.window_move_to_foreground()
	seed(11) # the townspeople do the same things every time, near enough
	GameState.reset()
	GameState.town_life = true
	GameState.set_time(1, 9.0 * 60.0 + 30.0) # mid-morning: the market's busy
	var main := MAIN_SCENE.instantiate()
	add_child(main)
	var player := main.get_node("Player") as Player
	var camera := main.get_node("IsoCamera") as IsoCamera
	var market := main.get_node("Market") as Market
	print("SPEED WALK with the %s renderer, in a %d x %d window" % [RenderingServer.get_current_rendering_method(),
			get_window().size.x, get_window().size.y])

	Engine.time_scale = 4.0
	await get_tree().create_timer(WARM_UP).timeout
	Engine.time_scale = 1.0
	var people := (main.get_node("TownLife") as TownLife).people.filter(func(p: Townsperson) -> bool: return p.visible)
	print("SPEED WALK the town is up: %d townspeople out, the market %s" % [people.size(),
			"open" if market.is_open() else "closed"])

	var legs := [
		["across the main road to the station", (main.get_node("TrotroStationEast") as Node3D).global_position],
		["through the yard, round the market", market.hire_spot.global_position],
		["to Maame Esi's chop bar", (main.get_node("ChopBarShop/Counter") as Node3D).global_position],
		["along the road to the trotro stop", (main.get_node("TrotroStationWest") as Node3D).global_position],
	]
	var results: Array[Dictionary] = []
	for leg: Array in legs:
		player.walk_to(leg[1])
		await _measure_until(func() -> bool: return not player.has_destination, 40.0)
		results.append(_report(leg[0]))
	player.place((main.get_node("TrotroStationEast") as Node3D).global_position + Vector3(2.0, 0.05, 2.0), 0.0)
	camera.snap()
	camera.target_size = camera.max_size
	await get_tree().create_timer(1.0).timeout
	await _measure_until(func() -> bool: return false, LOOK_SECONDS)
	results.append(_report("zoomed right out over the station"))

	var held := results.all(func(r: Dictionary) -> bool: return r.slowest_second >= GOAL)
	var slowest: Dictionary = results.reduce(func(a: Dictionary, b: Dictionary) -> Dictionary:
			return a if a.slowest_second <= b.slowest_second else b)
	print("SPEED WALK %s: the slowest second was %s, at %.0f fps (the goal: %.0f)"
			% ["PASS" if held else "FAIL", slowest.name, slowest.slowest_second, GOAL])
	main.queue_free()
	await get_tree().create_timer(0.3).timeout
	get_tree().quit(0 if held else 1)


func _process(_delta: float) -> void:
	var now := Time.get_ticks_usec()
	if _measuring and _last_frame > 0:
		_frame_times.append((now - _last_frame) / 1000000.0)
		var viewport := get_viewport().get_viewport_rid()
		_spent["scripts"] += Performance.get_monitor(Performance.TIME_PROCESS) * 1000.0
		_spent["physics"] += Performance.get_monitor(Performance.TIME_PHYSICS_PROCESS) * 1000.0
		_spent["drawing (CPU)"] += RenderingServer.viewport_get_measured_render_time_cpu(viewport) \
				+ RenderingServer.get_frame_setup_time_cpu()
		_spent["drawing (GPU)"] += RenderingServer.viewport_get_measured_render_time_gpu(viewport)
	_last_frame = now


# Measures every frame until `done` is true or `seconds` have gone by.
func _measure_until(done: Callable, seconds: float) -> void:
	_frame_times.clear()
	for part: String in _spent:
		_spent[part] = 0.0
	_last_frame = 0
	_measuring = true
	var started := Time.get_ticks_msec()
	while not done.call() and Time.get_ticks_msec() - started < seconds * 1000.0:
		await get_tree().process_frame
	_measuring = false


# The frame rate over what was just measured: on average, and the rate 95% of
# frames reached (the slowest 5% left out), with what was drawn.
func _report(part: String) -> Dictionary:
	var times := _frame_times.duplicate()
	times.sort()
	var total := 0.0
	for t: float in times:
		total += t
	var average := times.size() / maxf(total, 0.0001)
	var low := 1.0 / maxf(times[int(times.size() * 0.95)] if not times.is_empty() else 1.0, 0.0001)
	# Second by second, as the F8 counter shows it: the slowest whole second.
	var slowest_second := INF
	var frames := 0
	var second := 0.0
	for t: float in _frame_times:
		frames += 1
		second += t
		if second >= 1.0:
			slowest_second = minf(slowest_second, frames / second)
			frames = 0
			second = 0.0
	if slowest_second == INF:
		slowest_second = average
	var draws := RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TOTAL_DRAW_CALLS_IN_FRAME)
	print("SPEED WALK   %-38s %5.0f fps on average, %4.0f in its slowest second; 95%% of frames at %4.0f or more (%d frames; %d draw calls)"
			% [part, average, slowest_second, low, times.size(), draws])
	var spent := PackedStringArray()
	for what: String in _spent:
		spent.append("%s %.1f" % [what, _spent[what] / maxf(times.size(), 1.0)])
	print("SPEED WALK     each frame, in milliseconds: " + ", ".join(spent))
	return {"name": part, "average": average, "low": low, "slowest_second": slowest_second}
