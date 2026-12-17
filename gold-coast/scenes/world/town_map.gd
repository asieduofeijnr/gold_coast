@tool
class_name TownMap
extends Node3D
## The real town: Community 11 in Tema, from OpenStreetMap (see
## blender/map/community11.json and the scripts in blender/scripts/). It
## puts together what build_map.py made: every house (MapHouse), the roads,
## and the trees in the yards, from the town's model (a .glb) and its data
## (a .json, for what the model can't say: each house's solid box, the trees'
## spots, the roads' middle lines, and the game's own places).
##
## Close to where the camera looks, houses show in full; further out they're
## plain and hazy, and as the view comes closer they sharpen (near_distance).
## It's in the "navigation_source" group, so the walkable area is worked out
## around its houses and tree trunks.

## The town's model, from build_map.py.
@export var model: PackedScene = preload("res://art/models/map/community11.glb")
## The town's data, from build_map.py.
@export_file("*.json") var town_file := "res://art/models/map/community11_town.json"
## Houses closer than this to where the camera looks (on the ground, in
## metres) show close up; further out they're plain. At the usual zoom the
## whole screen is within it; zoomed right out, its edges aren't.
@export var near_distance := 42.0
## How far past near_distance a house goes before it turns plain again (so one
## right on the line doesn't flicker between the two).
@export var near_margin := 4.0

## How often it looks at which houses are near, in seconds.
const UPDATE_SECONDS := 0.15
## Tree trunks are solid up to here.
const TRUNK_RADIUS := 0.3
const TRUNK_HEIGHT := 2.0

## Every house, and the town's data (see build_map.py's town_data()).
var houses: Array[MapHouse] = []
var data := {}

var _by_id := {}
var _easing: Array[MapHouse] = []
var _since_update := INF
var _material: StandardMaterial3D


func _ready() -> void:
	_build()


func _process(delta: float) -> void:
	if Engine.is_editor_hint():
		return
	_since_update += delta
	if _since_update >= UPDATE_SECONDS:
		_since_update = 0.0
		update_detail()
	if not _easing.is_empty():
		_easing = _easing.filter(func(house: MapHouse) -> bool: return house.ease_detail(delta))


## Shows each house close up or far away, from how far it is from `focus` (by
## default, where the camera looks). With `at_once`, they switch straight away.
func update_detail(focus := camera_focus(), at_once := false) -> void:
	for house in houses:
		var away := Vector2(house.position.x - focus.x, house.position.z - focus.z).length()
		var near := away < near_distance + (near_margin if house.is_near() else 0.0)
		if near != house.is_near() or at_once:
			if house.want_near(near, at_once) and house not in _easing:
				_easing.append(house)


## The point on the ground the camera is looking at.
func camera_focus() -> Vector3:
	var camera := get_viewport().get_camera_3d() if is_inside_tree() else null
	if camera is IsoCamera:
		return (camera as IsoCamera).focus
	if camera == null:
		return Vector3.ZERO
	var forward := -camera.global_basis.z
	if absf(forward.y) < 0.01:
		return camera.global_position
	return camera.global_position + forward * (-camera.global_position.y / forward.y)


## How many houses are showing close up (for tests and the speed walk).
func near_count() -> int:
	return houses.filter(func(house: MapHouse) -> bool: return house.is_near()).size()


## The house with OpenStreetMap id `id`, or null.
func house(id: int) -> MapHouse:
	return _by_id.get(id)


## Where one of the game's places stands, from the town's data: "x", "z",
## "turn" (around +Y) and "facing" (the compass direction of its +Z).
func place(place_name: String) -> Dictionary:
	return data.get("places", {}).get(place_name, {})


## A road's middle line, on the ground (empty if there's no road `id`).
func road_points(id: String) -> PackedVector3Array:
	var points := PackedVector3Array()
	for road: Dictionary in data.get("roads", []):
		if road.id == id:
			for point: Array in road.points:
				points.append(Vector3(point[0], 0.0, point[1]))
	return points


func _build() -> void:
	var json := JSON.new()
	if json.parse(FileAccess.get_file_as_string(town_file)) != OK or not json.data is Dictionary:
		push_error("TownMap: can't read %s" % town_file)
		return
	data = json.data
	var town := model.instantiate()
	var pieces := {}
	for child in town.get_children():
		pieces[String(child.name)] = child
		if child is GeometryInstance3D:
			(child as GeometryInstance3D).material_override = _town_material()

	var homes := Node3D.new()
	homes.name = "Houses"
	add_child(homes, false, Node.INTERNAL_MODE_FRONT)
	for entry: Dictionary in data.houses:
		var near: MeshInstance3D = pieces.get("house_%d" % int(entry.id))
		var far: MeshInstance3D = pieces.get("far_%d" % int(entry.id))
		if near == null or far == null:
			push_error("TownMap: the model has no house %d" % int(entry.id))
			continue
		var house := MapHouse.new()
		homes.add_child(house)
		house.setup(entry, near, far)
		houses.append(house)
		_by_id[house.id] = house

	var roads := Node3D.new()
	roads.name = "Roads"
	add_child(roads, false, Node.INTERNAL_MODE_FRONT)
	for piece_name: String in pieces:
		if piece_name.begins_with("roads_"):
			var road: MeshInstance3D = pieces[piece_name]
			road.owner = null
			road.get_parent().remove_child(road)
			road.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF # flat on the ground
			roads.add_child(road)

	_plant_trees(pieces)
	town.free() # what's left of it: everything useful has been taken out


# The trees: one MultiMesh for each kind (one tree drawn in many places at
# once), and a solid trunk for each, so nobody walks through them.
func _plant_trees(pieces: Dictionary) -> void:
	var by_kind := {}
	for tree: Dictionary in data.trees:
		if not by_kind.has(tree.kind):
			by_kind[tree.kind] = []
		by_kind[tree.kind].append(tree)
	var trunks := StaticBody3D.new()
	trunks.name = "Trunks"
	add_child(trunks, false, Node.INTERNAL_MODE_FRONT)
	for kind: String in by_kind:
		var source: MeshInstance3D = pieces.get("tree_" + kind)
		if source == null:
			push_error("TownMap: the model has no %s tree" % kind)
			continue
		var forest := MultiMesh.new()
		forest.transform_format = MultiMesh.TRANSFORM_3D
		forest.mesh = source.mesh
		forest.instance_count = by_kind[kind].size()
		for i in forest.instance_count:
			var tree: Dictionary = by_kind[kind][i]
			var size := Vector3(tree.scale[0], tree.scale[1], tree.scale[2])
			var spot := Vector3(tree.x, 0.0, tree.z)
			forest.set_instance_transform(i, Transform3D(Basis(Vector3.UP, tree.turn).scaled(size), spot))
			var trunk := CollisionShape3D.new()
			var shape := CylinderShape3D.new()
			shape.radius = TRUNK_RADIUS
			shape.height = TRUNK_HEIGHT
			trunk.shape = shape
			trunk.position = spot + Vector3.UP * TRUNK_HEIGHT / 2.0
			trunks.add_child(trunk)
		var trees := MultiMeshInstance3D.new()
		trees.name = "Trees_" + kind
		trees.multimesh = forest
		trees.material_override = _town_material()
		add_child(trees, false, Node.INTERNAL_MODE_FRONT)


# Everything in the town has its colors on its corners (vertex colors), so it
# all shares this one material.
func _town_material() -> StandardMaterial3D:
	if _material == null:
		_material = StandardMaterial3D.new()
		_material.vertex_color_use_as_albedo = true
		_material.roughness = 1.0
	return _material
