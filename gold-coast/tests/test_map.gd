extends TestCase
## Checks the real map: Community 11 in Tema, from OpenStreetMap.
## - the town is built: every house in the town's data, each solid, with its
##   roof blocking the view; the trees and their trunks; the roads
## - the game's own places stand on their plots (blender/map/community11.json),
##   and none of them stands on one of the town's houses
## - near where the camera looks houses show close up, further out they're
##   plain, and they ease from one to the other as the view moves
## - a house of the town fades when it stands between the camera and her
## - the walkable area was worked out with everything where it is now, and she
##   can walk from the market to every place loads go, and home to school
## - loads pay for the walk: the same pay per minute of walking as the first town
## - a save from the first town carries on at home, at her door
## - the map's credit (© OpenStreetMap contributors) is on the title screen
## - at night, most street lamps' light is painted on: only those near the view shine

const MAIN_SCENE := preload("res://scenes/main/main.tscn")
## The game's places and the nodes that stand on their plots (see map_places.py).
const PLACES := {
	"home": "Buildings/CompoundHouse", "apartment_block": "Buildings/ApartmentBlock",
	"provisions_store": "Buildings/ProvisionsStore", "momo_kiosk": "Buildings/MobileMoneyKiosk",
	"college": "Buildings/TrainingCollege", "chop_bar": "Buildings/ChopBar", "school": "Buildings/BasicSchool",
	"market": "Market", "station": "TrotroStationEast", "west_stop": "TrotroStationWest", "billboard": "Billboard",
}

var _main: Node
var _town: TownMap
var _player: Player
var _camera: IsoCamera


func run_tests() -> void:
	GameState.reset()
	GameState.time_speed = 0.0
	GameState.set_time(1, 10 * 60.0)
	_main = MAIN_SCENE.instantiate()
	add_child(_main)
	_town = _main.get_node("TownMap")
	_player = _main.get_node("Player")
	_camera = _main.get_node("IsoCamera")
	await wait_physics_frames(10)

	_check_town()
	_check_places()
	await _check_detail()
	await _check_see_through()
	_check_walkable_area()
	_check_loads()
	await _check_old_save()
	_check_credit()
	await _check_lamps()

	_main.queue_free()
	await get_tree().process_frame
	GameState.reset()


func _check_town() -> void:
	var entries: Array = _town.data.houses
	var solid := _town.houses.filter(func(house: MapHouse) -> bool:
		var walls := house.get_node_or_null("Solid") as StaticBody3D
		var roof := house.get_node_or_null("Roof") as StaticBody3D
		return walls != null and roof != null and walls.collision_layer == 1 and roof.collision_layer == 2 \
				and house.near_mesh != null and house.far_mesh != null)
	check(_town.houses.size() == entries.size() and entries.size() > 200 and solid.size() == entries.size(),
			"the town is built: all %d houses, each solid, its roof blocking the view, close up and far away"
			% _town.houses.size())
	var trees := 0
	for child in _town.get_children(true):
		if child is MultiMeshInstance3D:
			trees += (child as MultiMeshInstance3D).multimesh.instance_count
	var trunks := _town.get_children(true).filter(func(n: Node) -> bool: return n.name == "Trunks")
	check(trees == _town.data.trees.size() and trees > 50 and trunks.size() == 1
			and (trunks[0] as Node).get_child_count() == trees,
			"  ...with its %d trees (each with a solid trunk) and its roads" % trees)
	check(_town.road_points("170318133").size() > 2, "  ...and the main road, for the trotro and the Uber")


func _check_places() -> void:
	var off_plot: Array[String] = []
	for place: String in PLACES:
		var plot := _town.place(place)
		var node := _main.get_node(PLACES[place]) as Node3D
		var gap := Vector2(node.global_position.x - plot.x, node.global_position.z - plot.z).length()
		var turn := absf(angle_difference(node.global_rotation.y, float(plot.turn)))
		if plot.is_empty() or gap > 0.05 or turn > 0.01:
			off_plot.append("%s (%.2f m, %.2f rad)" % [place, gap, turn])
	check(off_plot.is_empty(), "the game's %d places stand on their plots on the real streets%s"
			% [PLACES.size(), "" if off_plot.is_empty() else ": not " + ", ".join(off_plot)])

	# Nothing of the town's stands where the game's buildings are.
	var space := _main.get_viewport().world_3d.direct_space_state
	var crowded: Array[String] = []
	for child in _main.get_node("Buildings").get_children():
		var building := child as Building
		for shape_node: CollisionShape3D in building.model_instance.find_children("*", "CollisionShape3D"):
			var body := shape_node.get_parent() as CollisionObject3D
			if body.collision_layer & 1 == 0:
				continue
			var query := PhysicsShapeQueryParameters3D.new()
			query.shape = shape_node.shape
			query.transform = shape_node.global_transform
			query.collision_mask = 1
			query.exclude = [body.get_rid()]
			for hit in space.intersect_shape(query, 8):
				var house := hit.collider as Node
				if house != null and house.get_parent() is MapHouse:
					crowded.append("%s and house %d" % [building.building_name, (house.get_parent() as MapHouse).id])
	check(crowded.is_empty(), "  ...and none of them stands on one of the town's houses%s"
			% ("" if crowded.is_empty() else ": " + ", ".join(crowded)))


func _check_detail() -> void:
	# The camera looks at the station.
	var station := Vector3(_town.place("station").x, 0.0, _town.place("station").z)
	teleport(_player, station + Vector3(0.0, 0.05, 0.0))
	_camera.snap()
	_town.update_detail(_town.camera_focus(), true)
	await wait_physics_frames(3)
	var focus := _town.camera_focus()
	var near := _town.houses.filter(func(house: MapHouse) -> bool: return house.is_near())
	var right := _town.houses.all(func(house: MapHouse) -> bool:
		var away := Vector2(house.position.x - focus.x, house.position.z - focus.z).length()
		# (One already close up stays so until it's near_margin past the line, so it doesn't flicker.)
		return (away < _town.near_distance + _town.near_margin if house.is_near() else away >= _town.near_distance) \
				and house.near_mesh.visible == house.is_near() and house.far_mesh.visible != house.is_near())
	check(right and near.size() > 5 and near.size() < _town.houses.size() / 2,
			"near the station, its %d nearest houses show close up and the rest plain and hazy" % near.size())

	# The view moves far away (110 m south): the station's houses ease to plain, without popping.
	var house := near[0] as MapHouse
	teleport(_player, station + Vector3(0.0, 0.05, 110.0))
	_camera.snap()
	_town.update_detail() # (it looks again by itself every UPDATE_SECONDS; this is now)
	# Watched by the clock, not the frames: without a screen, frames can come
	# far quicker than they would in the game.
	var easing := false
	var started := Time.get_ticks_msec()
	while Time.get_ticks_msec() - started < (MapHouse.DETAIL_TIME + 0.5) * 1000.0:
		await get_tree().process_frame
		easing = easing or (house.near_mesh.visible and house.far_mesh.visible and house.detail > 0.0 and house.detail < 1.0)
	check(easing and not house.is_near() and not house.near_mesh.visible and house.far_mesh.visible,
			"  ...and as the view moves away, they ease from close up to plain (not popping)")
	teleport(_player, _main.call("start_spot"))
	_camera.snap()
	await wait_physics_frames(3)


func _check_see_through() -> void:
	# Stand just behind a house of the town, as the camera sees it.
	var away := Vector3(-_camera.global_basis.z.x, 0.0, -_camera.global_basis.z.z).normalized()
	var house := _town.house(1380997911) # a house east of the station, by the service road
	var box := (house.get_node("Solid").get_child(0) as CollisionShape3D).shape as BoxShape3D
	var behind := house.ground_point() + away * (Vector2(box.size.x, box.size.z).length() / 2.0 + 1.0)
	teleport(_player, behind + Vector3(0.0, 0.05, 0.0))
	_camera.snap()
	await wait_physics_frames(30)
	check(house.fade > 0.5 and house.near_mesh.transparency > 0.5,
			"a house of the town fades when she's behind it (%.0f%% see-through)" % (house.fade * 100.0))
	teleport(_player, _main.call("start_spot"))
	_camera.snap()
	await wait_physics_frames(30)
	check(house.fade == 0.0, "  ...and turns solid again when she's gone")


func _check_walkable_area() -> void:
	var area := _main.get_node("WalkableArea") as NavigationRegion3D
	var changed: PackedStringArray = area.changes()
	check(area.is_up_to_date(), "the walkable area was worked out with everything solid where it is now (%s)%s"
			% [area.describe(), "" if changed.is_empty() else ": no, " + "; ".join(changed)
			+ ". Run tests/bake_walkable_area.tscn"])
	var market := _main.get_node("Market") as Market
	var map := _main.get_viewport().world_3d.navigation_map
	var stuck: Array[String] = []
	var through: Array[String] = []
	var routes := []
	for spot: DeliverySpot in get_tree().get_nodes_in_group(DeliverySpot.SPOTS_GROUP):
		routes.append([spot.place_name, market.load_pile_spot(), spot.global_position])
	var home := (_main.get_node("Home") as Home).door.global_position
	var school := (_main.get_node("DeliverySpots/ToSchool") as Node3D).global_position
	routes.append(["school, from home", home, school])
	for route: Array in routes:
		var path := NavigationServer3D.map_get_path(map, route[1], route[2], true)
		if path.is_empty() or Vector2(path[-1].x - route[2].x, path[-1].z - route[2].z).length() > 1.0:
			stuck.append(route[0])
			continue
		for i in range(1, path.size()):
			for step in 10:
				var point := path[i - 1].lerp(path[i], step / 10.0)
				var house := _house_at(point)
				if house != null:
					through.append("%s (house %d)" % [route[0], house.id])
					break
	check(stuck.is_empty() and routes.size() == 9,
			"she can walk from the market to every place loads go, and from home to school%s"
			% ("" if stuck.is_empty() else ": not to " + ", ".join(stuck)))
	check(through.is_empty(), "  ...on paths that go round the town's houses, never through them%s"
			% ("" if through.is_empty() else ": " + ", ".join(through)))


func _check_loads() -> void:
	var market := _main.get_node("Market") as Market
	var pile := market.load_pile_spot()
	var rates: Array[String] = []
	var fair := true
	for spot: DeliverySpot in get_tree().get_nodes_in_group(DeliverySpot.SPOTS_GROUP):
		var walking := spot.walk_from(pile) / DeliverySpot.CARRYING_METRES_PER_MINUTE
		var rate := spot.pay_from(pile) / walking
		fair = fair and absf(rate - DeliverySpot.PAY_PER_WALKING_MINUTE) < 50.0 / walking + 1.0 \
				and spot.minutes_from(pile) >= walking * 1.5
		rates.append("%s %s for %.0f min" % [spot.phone_name, Format.cedis(spot.pay_from(pile)), walking])
	check(fair, "loads pay for the walk, the same per minute of walking as the first town, with time to spare: "
			+ ", ".join(rates))
	var near_spot := _main.get_node("DeliverySpots/ToTrotroStation") as DeliverySpot
	var far_spot := _main.get_node("DeliverySpots/ToSchool") as DeliverySpot
	check(far_spot.pay_from(pile) > near_spot.pay_from(pile) and far_spot.minutes_from(pile) > near_spot.minutes_from(pile),
			"  ...so a load to the school (further) pays more, and she has longer, than one to the station")


func _check_old_save() -> void:
	# A save from the first town (version 3), standing on its old road with a load.
	var old := {"version": 3, "money": 12345, "day": 3, "minutes": 600.0, "hunger": 70.0, "energy": 80.0,
			"player": {"x": 4.0, "y": 0.05, "z": 2.0, "facing": 0.0},
			"delivery": {"goods": "yams", "place": "the school", "phone_place": "SCHOOL", "receiver": "Auntie Mary",
				"payer": "SERWAA", "pay": 1600, "minutes": 32.0, "due": 100.0}}
	check(GameState.replace_save(old) and GameState.load_game(), "a save from the first town still loads")
	_main.call("continue_from_save")
	await wait_physics_frames(3)
	var start: Vector3 = _main.call("start_spot")
	var gap := Vector2(_player.global_position.x - start.x, _player.global_position.z - start.z).length()
	check(GameState.money == 12345 and not GameState.spot_loaded and gap < 0.1,
			"  ...and she carries on at home, at her door (%.1f m from it), not on the first town's road" % gap)
	check(GameState.delivery != null and absf(GameState.delivery_minutes_left() - 32.0) < 0.1,
			"  ...with her load, and a fresh time limit to carry it from there")
	GameState.give_back_load()
	_player.place(Vector3(_town.place("market").x, 0.05, _town.place("market").z), 0.0)
	GameState.save_game()
	var saved := GameState.peek_save()
	check(int(saved.version) == GameState.SAVE_VERSION and GameState.SAVE_VERSION >= GameState.MAP_SAVE_VERSION,
			"  ...and saving again saves it for the real map (version %d)" % int(saved.version))
	GameState.reset()


func _check_credit() -> void:
	var help: Array = PauseMenu.HOW_TO_PLAY[-1]
	check("© OpenStreetMap contributors" in TitleScreen.MAP_CREDIT and "OPENSTREETMAP" in help,
			"the title screen says where the map comes from: \"%s\", and so does How to play" % TitleScreen.MAP_CREDIT)


func _check_lamps() -> void:
	var lines: Array[PowerLine] = []
	for node in _main.get_children():
		if node is PowerLine:
			lines.append(node)
	var station := Vector3(_town.place("station").x, 0.0, _town.place("station").z)
	teleport(_player, station + Vector3(0.0, 0.05, 0.0))
	_camera.snap()
	GameState.set_time(1, 20 * 60.0)
	await wait_physics_frames(90) # the near lamps ease on
	var lamps := 0
	var real := 0
	for line in lines:
		lamps += line.poles
		real += line.real_lights()
	check(lines.size() >= 2 and lamps >= 10 and real >= 1 and real <= 5 and lines.all(func(l: PowerLine) -> bool: return l.lamps_on()),
			"at night the street lamps are on, but only the %d of %d near the view shine for real (the rest are painted)"
			% [real, lamps])
	GameState.set_time(2, 10 * 60.0)
	await wait_physics_frames(3)


# The town's house whose solid box `point` is inside, or null.
func _house_at(point: Vector3) -> MapHouse:
	for house in _town.houses:
		if Vector2(house.position.x - point.x, house.position.z - point.z).length() > 40.0:
			continue
		var shape_node := house.get_node("Solid").get_child(0) as CollisionShape3D
		var local := shape_node.global_transform.affine_inverse() * Vector3(point.x, 0.5, point.z)
		var half := (shape_node.shape as BoxShape3D).size / 2.0
		if absf(local.x) < half.x - 0.05 and absf(local.z) < half.z - 0.05:
			return house
	return null
