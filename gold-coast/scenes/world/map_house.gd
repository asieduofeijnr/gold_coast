@tool
class_name MapHouse
extends Node3D
## One house of the real town (built by blender/scripts/build_map.py from
## OpenStreetMap): a close-up version with its doors, windows and zinc stripes,
## and a plain far-away version in hazed colors. TownMap shows the close-up one
## near where the camera looks and the far one further out, easing from one to
## the other so nothing pops. It's solid (its plinth and walls, physics layer 1),
## and its roof blocks the view (layer 2), so SeeThrough fades it when it stands
## between the camera and the player, like any other building.

## The group SeeThrough fades (see SeeThrough.GROUP).
const SEE_THROUGH_GROUP := &"see_through"
## The physics layer for shapes that only block the view, never the player (the
## same as Building.VIEW_ONLY_LAYER: a copy, because using Building's own made
## Godot report scripts as leaked when the game closes).
const VIEW_ONLY_LAYER := 2
## How long the close-up version takes to fade in or out, in seconds.
const DETAIL_TIME := 0.35

## Its OpenStreetMap id.
var id := 0
## What kind of building it is: "house", "stores", "block", "kiosk" or "shed".
var kind := ""
## The close-up version and the far-away version.
var near_mesh: MeshInstance3D
var far_mesh: MeshInstance3D

## How see-through it is, from 0 (solid) to 1 (invisible). SeeThrough raises
## it while the house stands between the camera and the player.
var fade := 0.0:
	set(value):
		fade = value
		_show()

## How much the close-up version shows, from 0 (far away) to 1 (close up).
var detail := 1.0

var _wants_near := true


func _init() -> void:
	add_to_group(SEE_THROUGH_GROUP)


## Makes the house from its entry in the town's data: its spot, its solid box
## and the box its roof fills (see build_map.py's town_data()).
func setup(entry: Dictionary, near: MeshInstance3D, far: MeshInstance3D) -> void:
	id = int(entry.id)
	kind = str(entry.kind)
	name = "House%d" % id
	position = Vector3(float(entry.x), 0.0, float(entry.z))
	rotation.y = float(entry.turn)
	for mesh: MeshInstance3D in [near, far]:
		mesh.owner = null # it was the model's; now it's this house's
		mesh.get_parent().remove_child(mesh)
		mesh.transform = Transform3D.IDENTITY
		add_child(mesh)
	near_mesh = near
	far_mesh = far
	# Far away a house is plain and hazy, and casts no shadow: less to draw for
	# the sun's shadows, which reach well past the edge of the screen.
	far.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(_box_body(entry.body, 1, "Solid"))
	add_child(_box_body(entry.roof, VIEW_ONLY_LAYER, "Roof"))
	_show()


## Whether the close-up version is (or is becoming) the one that shows.
func is_near() -> bool:
	return _wants_near


## Shows the close-up version (`near`) or the far-away one. With `at_once`,
## it switches straight away; otherwise TownMap eases it over DETAIL_TIME.
## Returns whether it still has easing to do.
func want_near(near: bool, at_once := false) -> bool:
	_wants_near = near
	if at_once:
		detail = 1.0 if near else 0.0
		_show()
	return detail != (1.0 if near else 0.0)


## Eases the detail toward the version it wants, `delta` seconds' worth.
## Returns whether it's still easing.
func ease_detail(delta: float) -> bool:
	detail = move_toward(detail, 1.0 if _wants_near else 0.0, delta / DETAIL_TIME)
	_show()
	return detail != (1.0 if _wants_near else 0.0)


## The middle of the house, flat on the ground, in world space.
func ground_point() -> Vector3:
	return Vector3(global_position.x, 0.0, global_position.z)


func _show() -> void:
	if near_mesh == null:
		return
	# The far version stays solid underneath while the close-up one fades over
	# it (or away), so the house never looks see-through on its own.
	near_mesh.visible = detail > 0.0
	far_mesh.visible = detail < 1.0
	near_mesh.transparency = maxf(fade, 1.0 - detail)
	far_mesh.transparency = fade


# A box of solid shape on `layer`, from [centre x, y, z, size x, y, z] in the
# house's own coordinates.
func _box_body(box: Array, layer: int, body_name: String) -> StaticBody3D:
	var body := StaticBody3D.new()
	body.name = body_name
	body.collision_layer = 1 << (layer - 1)
	body.collision_mask = 0
	body.add_child(Shapes.solid_box(Vector3(box[3], box[4], box[5]), Vector3(box[0], box[1], box[2])))
	return body
