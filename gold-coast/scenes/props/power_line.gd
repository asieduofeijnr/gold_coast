@tool
class_name PowerLine
extends StaticBody3D
## Wooden electricity poles along the road, with wires sagging between them (and
## a tangle of old wire at one pole, as on any Ghanaian street) and an orange
## street lamp on each pole that comes on at night. The poles are solid.
## The line runs along +X from this node.
##
## A real light costs a lot to draw in a web browser (everything it shines on is
## drawn again for it), so most of the lamps' light is painted on: a warm pool
## on the ground under each lamp. Only the lamps near where the camera looks
## (REAL_LIGHT_DISTANCE) shine for real, on the walls and people round them,
## easing on and off as the view moves.

## How many poles, and how far apart they are, in metres.
@export var poles := 7:
	set(value):
		poles = value
		_rebuild()
@export var spacing := 11.0:
	set(value):
		spacing = value
		_rebuild()

const HEIGHT := 6.0
## The lamps glow from dusk until dawn (minutes after midnight).
const LAMPS_ON := 18.25 * 60.0
const LAMPS_OFF := 6.25 * 60.0
const LAMP_ENERGY := 2.6
## Lamps closer than this to where the camera looks (on the ground, in metres)
## shine for real; the rest only have their painted pool of light.
const REAL_LIGHT_DISTANCE := 22.0
## How big the painted pool of light under each lamp is (its radius, in metres).
const POOL_RADIUS := 5.5
## How often it looks at which lamps are near the view, and how long a lamp
## takes to ease on or off, in seconds.
const NEAR_CHECK_SECONDS := 0.4
const EASE_SECONDS := 0.6

var _lamps: Array[OmniLight3D] = []
var _pools: Array[MeshInstance3D] = []
# The plain pieces, gathered while it's built, then merged into one.
var _plain: Array[MeshInstance3D] = []
var _bulb_material: StandardMaterial3D
var _lit := -1.0
var _since_check := INF
# Everything this script made (internal children, not saved in scenes).
var _generated: Array[Node] = []


func _ready() -> void:
	_rebuild()
	if not Engine.is_editor_hint():
		GameState.time_changed.connect(_on_time_changed)


## Whether the street lamps are on.
func lamps_on() -> bool:
	return _lit > 0.5


## How many of its lamps are shining for real right now (for tests).
func real_lights() -> int:
	return _lamps.filter(func(lamp: OmniLight3D) -> bool: return lamp.visible).size()


func _process(delta: float) -> void:
	if Engine.is_editor_hint() or not lamps_on():
		return
	_since_check += delta
	if _since_check >= NEAR_CHECK_SECONDS:
		_since_check = 0.0
		var focus := _camera_focus()
		for lamp in _lamps:
			var away := Vector2(lamp.global_position.x - focus.x, lamp.global_position.z - focus.z).length()
			lamp.set_meta(&"near", away < REAL_LIGHT_DISTANCE)
	for lamp in _lamps:
		var goal := LAMP_ENERGY if lamp.get_meta(&"near", false) else 0.0
		lamp.light_energy = move_toward(lamp.light_energy, goal, LAMP_ENERGY * delta / EASE_SECONDS)
		lamp.visible = lamp.light_energy > 0.0


func _on_time_changed(_day: int, minutes: float) -> void:
	var night := minutes >= LAMPS_ON or minutes < LAMPS_OFF
	var lit := 1.0 if night else 0.0
	if lit == _lit:
		return
	_lit = lit
	_since_check = INF # look at which lamps are near straight away
	for lamp in _lamps:
		lamp.light_energy = 0.0
		lamp.visible = false
	for pool in _pools:
		pool.visible = night
	_bulb_material.emission_energy_multiplier = 3.0 * lit


# The point on the ground the camera is looking at.
func _camera_focus() -> Vector3:
	var camera := get_viewport().get_camera_3d()
	if camera is IsoCamera:
		return (camera as IsoCamera).focus
	return camera.global_position if camera != null else global_position


func _rebuild() -> void:
	if not is_node_ready():
		return
	for node in _generated:
		node.free()
	_generated.clear()
	_lamps.clear()
	_pools.clear()
	_bulb_material = StandardMaterial3D.new()
	_bulb_material.albedo_color = Palette.color(Palette.ColorName.PAPER)
	_bulb_material.emission_enabled = true
	_bulb_material.emission = Palette.color(Palette.ColorName.KENTE_GOLD)
	_bulb_material.emission_energy_multiplier = 0.0
	var wood := Palette.ColorName.WOOD_DARK
	var wire := Palette.ColorName.PHONE_BEZEL
	_plain.clear()
	var bulbs: Array[MeshInstance3D] = []
	var pools: Array[MeshInstance3D] = []
	for i in poles:
		var x := i * spacing
		_plain.append(Shapes.box(Vector3(0.18, HEIGHT, 0.18), Vector3(x, HEIGHT / 2.0, 0), wood))
		_plain.append(Shapes.box(Vector3(0.12, 0.12, 1.5), Vector3(x, HEIGHT - 0.35, 0), wood)) # crossarm
		for z in [-0.6, 0.0, 0.6]:
			_plain.append(Shapes.box(Vector3(0.06, 0.1, 0.06), Vector3(x, HEIGHT - 0.24, z), Palette.ColorName.PAPER)) # insulators
		# The street lamp, on an arm reaching over the road (-Z).
		_plain.append(Shapes.box(Vector3(0.06, 0.06, 1.1), Vector3(x, HEIGHT - 1.3, -0.55), Palette.ColorName.ZINC_DARK))
		_plain.append(Shapes.box(Vector3(0.3, 0.1, 0.42), Vector3(x, HEIGHT - 1.36, -1.1), Palette.ColorName.ZINC_DARK))
		var bulb := Shapes.box(Vector3(0.22, 0.05, 0.3), Vector3(x, HEIGHT - 1.43, -1.1), Palette.ColorName.PAPER)
		bulb.material_override = _bulb_material
		bulbs.append(bulb)
		var lamp := OmniLight3D.new()
		lamp.position = Vector3(x, HEIGHT - 1.7, -1.1)
		lamp.light_color = Palette.color(Palette.ColorName.KELEWELE_ORANGE)
		lamp.omni_range = 11.0
		lamp.omni_attenuation = 1.4
		lamp.light_energy = 0.0
		lamp.visible = false
		_add(lamp)
		_lamps.append(lamp)
		var pool := MeshInstance3D.new()
		var disc := PlaneMesh.new()
		disc.size = Vector2.ONE * POOL_RADIUS * 2.0
		pool.mesh = disc
		pool.material_override = _pool_material()
		pool.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		pool.position = Vector3(x, 0.035, -1.1) # on the road, under the lamp (above the road's own layers)
		pools.append(pool)
		_add(Shapes.solid_box(Vector3(0.24, HEIGHT, 0.24), Vector3(x, HEIGHT / 2.0, 0)))
		# Wires sagging to the next pole.
		if i < poles - 1:
			for z in [-0.6, 0.0, 0.6]:
				_add_wire(Vector3(x, HEIGHT - 0.22, z), Vector3(x + spacing, HEIGHT - 0.22, z), 0.55, wire)
	# A tangle of old wire looped round the third pole.
	var tangle_x := spacing * mini(2, poles - 1)
	for i in 3:
		var loop := MeshInstance3D.new()
		var torus := TorusMesh.new()
		torus.inner_radius = 0.22 + i * 0.06
		torus.outer_radius = 0.25 + i * 0.06
		loop.mesh = torus
		loop.material_override = Palette.material(wire)
		loop.position = Vector3(tangle_x + 0.15, HEIGHT - 0.9 - i * 0.25, 0.1)
		loop.rotation = Vector3(0.4 * i, 0.0, 1.2 + 0.3 * i)
		_plain.append(loop)
	# Everything that never moves or changes, in one piece (and the bulbs and the
	# pools of light in one each): a few things to draw instead of a few hundred.
	_add(Shapes.merge(_plain))
	_plain.clear()
	_add(Shapes.merge(bulbs, _bulb_material))
	var all_pools := Shapes.merge(pools, _pool_material())
	all_pools.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	all_pools.visible = false
	_add(all_pools)
	_pools.append(all_pools)
	_lit = -1.0
	if not Engine.is_editor_hint():
		_on_time_changed(GameState.day, GameState.minutes) # the lamps match the time of day


# The painted pool of light: an orange glow added onto whatever's under it,
# brightest in the middle and fading to nothing at its edge. Every lamp shares
# one, kept on the scene tree (a static variable would leak; see Palette).
func _pool_material() -> StandardMaterial3D:
	var tree := Engine.get_main_loop()
	if not tree.has_meta(&"street_lamp_pool"):
		var glow := Gradient.new()
		glow.set_color(0, Color(1.0, 1.0, 1.0, 1.0))
		glow.set_color(1, Color(1.0, 1.0, 1.0, 0.0))
		glow.add_point(0.45, Color(1.0, 1.0, 1.0, 0.45))
		var texture := GradientTexture2D.new()
		texture.gradient = glow
		texture.fill = GradientTexture2D.FILL_RADIAL
		texture.fill_from = Vector2(0.5, 0.5)
		texture.fill_to = Vector2(1.0, 0.5)
		texture.width = 128
		texture.height = 128
		var pool := StandardMaterial3D.new()
		pool.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		pool.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		pool.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
		pool.albedo_texture = texture
		pool.albedo_color = Palette.color(Palette.ColorName.KELEWELE_ORANGE) * Color(1.0, 1.0, 1.0, 0.55)
		tree.set_meta(&"street_lamp_pool", pool)
	return tree.get_meta(&"street_lamp_pool")


# A wire hanging from `from` to `to`, sagging `sag` metres in the middle (drawn
# as short straight pieces along the curve).
func _add_wire(from: Vector3, to: Vector3, sag: float, color: Palette.ColorName) -> void:
	var pieces := 6
	for i in pieces:
		var a := _wire_point(from, to, sag, float(i) / pieces)
		var b := _wire_point(from, to, sag, float(i + 1) / pieces)
		var piece := Shapes.box(Vector3(0.025, 0.025, a.distance_to(b)), (a + b) / 2.0, color)
		piece.basis = Basis.looking_at(b - a, Vector3.UP)
		_plain.append(piece)


func _wire_point(from: Vector3, to: Vector3, sag: float, t: float) -> Vector3:
	return from.lerp(to, t) + Vector3.DOWN * sag * 4.0 * t * (1.0 - t)


func _add(node: Node3D) -> void:
	add_child(node, false, Node.INTERNAL_MODE_FRONT)
	_generated.append(node)
