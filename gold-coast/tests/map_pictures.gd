extends Node
## Takes pictures of the real town from the game's own camera, to look at
## (like the check pictures blender/scripts/build_map.py renders in Blender).
## It runs the game's scene without the title screen, puts the camera on each
## spot in SPOTS, and saves a picture of each. Run it with a window (not
## --headless), from the gold-coast folder:
##   $GODOT --path . res://tests/map_pictures.tscn -- --out /tmp/map_pictures
## With --rendering-method gl_compatibility, it shows the web's look.

const MAIN_SCENE := preload("res://scenes/main/main.tscn")
## Each picture: where the camera looks (x, z on the ground), its zoom (how
## many metres fit the screen's height), and the time of day (minutes).
const SPOTS := {
	"station": [Vector2(4.0, -6.0), 20.0, 9.0 * 60.0],
	"station_wide": [Vector2(4.0, -6.0), 50.0, 9.0 * 60.0],
	"home": [Vector2(-5.0, -28.0), 20.0, 9.0 * 60.0],
	"school": [Vector2(-38.0, -24.0), 24.0, 9.0 * 60.0],
	"street": [Vector2(-60.0, -70.0), 20.0, 9.0 * 60.0],
	"evening": [Vector2(4.0, -6.0), 30.0, 19.5 * 60.0],
}


func _ready() -> void:
	var out := "/tmp/map_pictures"
	var args := OS.get_cmdline_user_args()
	var at := args.find("--out")
	if at >= 0 and at + 1 < args.size():
		out = args[at + 1]
	DirAccess.make_dir_recursive_absolute(out)
	get_window().size = Vector2i(1600, 900)
	GameState.town_life = "--quiet" not in args
	GameState.reset()
	GameState.time_speed = 0.0
	var started := Time.get_ticks_msec()
	var main := MAIN_SCENE.instantiate()
	add_child(main)
	print("MAP PICTURES the town took %d ms to start" % (Time.get_ticks_msec() - started))
	var camera := main.get_node("IsoCamera") as IsoCamera
	var player := main.get_node("Player") as Player
	var town := main.get_node("TownMap") as TownMap
	for picture: String in SPOTS:
		var spot: Array = SPOTS[picture]
		var ground := Vector3(spot[0].x, 0.0, spot[0].y)
		GameState.set_time(1, spot[2])
		player.place(ground + Vector3(0.0, 0.05, 0.0), 0.0)
		camera.snap()
		camera.target_size = spot[1]
		camera.size = spot[1]
		town.update_detail(ground, true)
		for i in 20:
			await get_tree().process_frame
		await RenderingServer.frame_post_draw
		var path := out.path_join(picture + ".png")
		get_viewport().get_texture().get_image().save_png(path)
		print("MAP PICTURES %s: %d houses close up (%s)" % [picture, town.near_count(), path])
	get_tree().quit()
