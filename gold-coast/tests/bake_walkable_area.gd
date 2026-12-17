extends Node
## Works out the walkable area ahead of time and saves it with the main scene
## (scenes/main/walkable_area.res), with a list of everything solid it went
## round (see walkable_area.gd). Run it whenever something solid moves:
## the town, or any of the game's places. The map tests fail until you do.
## From the gold-coast folder:
##   $GODOT --headless --path . res://tests/bake_walkable_area.tscn

const MAIN_SCENE := "res://scenes/main/main.tscn"
const SAVED := "res://scenes/main/walkable_area.res"


func _ready() -> void:
	GameState.town_life = false
	var main := (load(MAIN_SCENE) as PackedScene).instantiate()
	add_child(main)
	for i in 5:
		await get_tree().physics_frame # everything solid is in place
	var area := main.get_node("WalkableArea") as NavigationRegion3D
	var started := Time.get_ticks_msec()
	area.bake_navigation_mesh(false)
	var took := Time.get_ticks_msec() - started
	var walkable := area.navigation_mesh
	walkable.set_meta(area.SOURCES, area.sources())
	if walkable.has_meta(&"source_fingerprint"):
		walkable.remove_meta(&"source_fingerprint") # (how it was checked before)
	var saved := ResourceSaver.save(walkable, SAVED)
	if saved == OK:
		print("BAKED the walkable area in %d ms: %d polygons, round %s. Saved %s" % [took,
				walkable.get_polygon_count(), area.describe(), SAVED])
	else:
		printerr("BAKE FAILED: couldn't save %s (error %d)" % [SAVED, saved])
	main.queue_free()
	await get_tree().create_timer(0.3).timeout
	get_tree().quit(0 if saved == OK else 1)
