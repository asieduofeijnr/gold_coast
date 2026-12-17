class_name DeliverySpot
extends Interactable
## A place a kayayo can carry loads to, like the Chop Bar or the trotro stop.
## It only switches on while she's carrying a load that's going here. Then a
## gold ring marks it on the ground, an arrow shows the way (even from off the
## screen), and E here hands the load over. Whoever takes it says thank you,
## or tells her off if she's late.
##
## What a load here pays, and how long she has, come from how far it is to walk
## here from where she picks it up (the market): the further, the more time and
## the more pay, at the same rate per minute of walking as in the first town, so
## she earns about the same per hour wherever the load goes.

## The group every DeliverySpot joins, so the market can find them all.
const SPOTS_GROUP := &"delivery_spots"
## How far she walks in a game minute carrying a load, at the normal speed:
## 1.8 m a second (Player.walk_speed), at 85% with a load (Player.carry_speed),
## and a game minute is a real second.
const CARRYING_METRES_PER_MINUTE := 1.8 * 0.85
## The pay for each minute of walking, in pesewas: what the first town's eight
## loads paid on average (GH₵108 for 133 minutes of walking between them).
const PAY_PER_WALKING_MINUTE := 81.0
## The time she has: this many times as long as the walk takes, plus SPARE_MINUTES
## (the first town gave 1.6 times as long, on average).
const TIME_PER_WALKING_MINUTE := 1.6
const SPARE_MINUTES := 1.0

## The place's name, the way people say it: "the Chop Bar".
@export var place_name := "the Chop Bar"
## The same place, short enough for the phone's screen (11 letters at most).
@export var phone_name := "CHOP BAR"
## Who takes the loads here, like "Maame Esi".
@export var receiver := "Maame Esi"
## The building (or anything else) the loads go to. Clicking it walks her here.
@export var building: Node3D
## Where whoever takes the loads answers from, from this spot: their doorway,
## a little way in front of her (she faces -Z).
@export var doorway := Vector3(0.0, 0.0, -1.5)

var _ring: MeshInstance3D
var _guide: GuideMarker
var _bubble: SpeechBubble
# How far it is to walk here from each start (by its spot, to the centimetre).
var _walks := {}


func _init() -> void:
	works_while_carrying = true
	add_to_group(SPOTS_GROUP)


func _ready() -> void:
	super()
	if building != null:
		click_targets = [building]
	_ring = MeshInstance3D.new()
	var torus := TorusMesh.new()
	torus.inner_radius = 0.45
	torus.outer_radius = 0.58
	torus.rings = 32
	torus.ring_segments = 6
	_ring.mesh = torus
	_ring.material_override = Palette.material(Palette.ColorName.KENTE_GOLD)
	_ring.position.y = 0.03
	add_child(_ring, false, Node.INTERNAL_MODE_FRONT)
	var layer := CanvasLayer.new()
	add_child(layer, false, Node.INTERNAL_MODE_FRONT)
	_guide = GuideMarker.new()
	_guide.anchor = self
	_guide.height = 2.3
	_guide.visible = false
	layer.add_child(_guide)
	var voice := Node3D.new()
	voice.position = doorway
	add_child(voice, false, Node.INTERNAL_MODE_FRONT)
	_bubble = SpeechBubble.new()
	_bubble.anchor = voice
	_bubble.height = 2.8
	_bubble.speaker = receiver
	_bubble.visible = false
	layer.add_child(_bubble)
	used.connect(_hand_over)
	GameState.load_changed.connect(_on_load_changed)
	_on_load_changed(GameState.delivery)


func _process(_delta: float) -> void:
	if _ring.visible:
		_ring.scale = Vector3.ONE * (1.0 + 0.08 * sin(Time.get_ticks_msec() / 200.0)) # a gentle pulse


## How far it is to walk here from `start` (like the market's load pile), in
## metres, along the walkable area's paths.
func walk_from(start: Vector3) -> float:
	var key := Vector3i((start * 100.0).round())
	if _walks.has(key):
		return _walks[key]
	var map := get_world_3d().navigation_map
	var path := NavigationServer3D.map_get_path(map, start, global_position, true)
	if path.size() < 2 or NavigationServer3D.map_get_iteration_id(map) == 0:
		return start.distance_to(global_position) * 1.3 # a guess, until the walkable area is ready
	var metres := 0.0
	for i in range(1, path.size()):
		metres += Vector2(path[i].x - path[i - 1].x, path[i].z - path[i - 1].z).length()
	_walks[key] = metres
	return metres


## How long she has to bring a load here from `start`, in game minutes (whole ones).
func minutes_from(start: Vector3) -> float:
	return roundf(TIME_PER_WALKING_MINUTE * _walking_minutes(start) + SPARE_MINUTES)


## What a load here from `start` pays, in pesewas (to the nearest 50).
func pay_from(start: Vector3) -> int:
	return roundi(PAY_PER_WALKING_MINUTE * _walking_minutes(start) / 50.0) * 50


func _walking_minutes(start: Vector3) -> float:
	return walk_from(start) / CARRYING_METRES_PER_MINUTE


## Whether she's carrying a load that's going here.
func is_destination() -> bool:
	return GameState.delivery != null and GameState.delivery.place == place_name


## Whether the ring and the arrow are showing the way here.
func is_marked() -> bool:
	return _ring.visible


## The arrow showing the way here (for tests).
func get_guide() -> GuideMarker:
	return _guide


## What whoever takes the loads here is saying ("" if nothing).
func saying() -> String:
	return _bubble.text if _bubble.is_showing() else ""


func _on_load_changed(headload: Delivery) -> void:
	var here := headload != null and headload.place == place_name
	enabled = here
	_ring.visible = here
	if here:
		prompt = "Deliver the " + headload.goods
		var short_name := place_name.trim_prefix("the ")
		_guide.text = short_name.left(1).to_upper() + short_name.substr(1)
		_guide.traveller = get_tree().get_first_node_in_group("player") as Node3D
		_guide.appear()
	else:
		_guide.disappear()


# The sign takes over from the arrow once she's close enough to use it.
func _update_sign() -> void:
	super()
	if _guide == null or not is_destination():
		return
	if focused:
		_guide.disappear()
	else:
		_guide.appear()


func _hand_over(user: Node3D) -> void:
	var late := GameState.delivery_minutes_left() < 0.0
	var paid := GameState.deliver_load()
	_bubble.say("Ei, you're late o! Only half pay." if late else "Ayekoo! Medaase, my dear.")
	FloatingText.pop(user, "+" + Format.cedis(paid), Palette.color(Palette.ColorName.KENTE_GOLD))
