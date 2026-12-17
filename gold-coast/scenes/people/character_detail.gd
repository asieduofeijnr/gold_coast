class_name CharacterDetail
extends Node
## How much care a character's animation gets, like the town's houses near and
## far (see TownMap). In a web browser, bending (skinning) an animated
## character costs a lot, every time its pose changes, so:
## - off the screen, it holds still (it keeps walking its route)
## - on the screen and near where the camera looks, it moves every frame, and
##   casts a shadow
## - on the screen but far from where the camera looks (zoomed out), it moves
##   a quarter as often (FAR_EVERY frames), and casts no shadow: it's small, at
##   the edge of the view.
## Townspeople and vendors each have one (see Townsperson._animate_only_on_screen()).

## Further than this from where the camera looks (on the ground, in metres), a
## character is far.
const FAR_DISTANCE := 28.0
## A far character's pose changes once every this many frames.
const FAR_EVERY := 4
## How often it looks at how far away it is, in seconds.
const CHECK_SECONDS := 0.3

## Whether it's on the screen, and far from where the camera looks (for tests).
var on_screen := false
var far := false

var _character: Node3D
var _player: AnimationPlayer
var _since_check := INF
var _frames := 0
var _saved_up := 0.0


## Looks after `character`'s animation, played by `player`.
func setup(character: Node3D, player: AnimationPlayer) -> void:
	_character = character
	_player = player
	var notifier := VisibleOnScreenNotifier3D.new()
	notifier.aabb = AABB(Vector3(-0.6, 0.0, -0.6), Vector3(1.2, 2.3, 1.2))
	notifier.screen_entered.connect(_on_screen_changed.bind(true))
	notifier.screen_exited.connect(_on_screen_changed.bind(false))
	character.add_child(notifier, false, Node.INTERNAL_MODE_FRONT)
	player.active = false # until the camera first sees it


func _process(delta: float) -> void:
	if _player == null or not on_screen:
		return
	_since_check += delta
	if _since_check >= CHECK_SECONDS:
		_since_check = 0.0
		_set_far(_distance_from_view() > FAR_DISTANCE)
	if far:
		# Moving a quarter as often, but by four frames' worth, so it keeps its pace.
		_saved_up += delta
		_frames += 1
		if _frames >= FAR_EVERY:
			_player.advance(_saved_up)
			_frames = 0
			_saved_up = 0.0


func _on_screen_changed(showing: bool) -> void:
	on_screen = showing
	_player.active = showing
	if showing:
		_since_check = INF # look at how far it is straight away


func _set_far(is_far: bool) -> void:
	if is_far == far:
		return
	far = is_far
	_frames = 0
	_saved_up = 0.0
	_player.callback_mode_process = AnimationMixer.ANIMATION_CALLBACK_MODE_PROCESS_MANUAL if far \
			else AnimationMixer.ANIMATION_CALLBACK_MODE_PROCESS_IDLE
	_set_shadows(_character)


# Far, none of the character's meshes cast a shadow; near, each casts the one
# it had to start with (kept on it). Its parts come and go (a headpan's goods),
# so they're looked for afresh, counting the parts scripts made (its model is one).
func _set_shadows(node: Node) -> void:
	var mesh := node as GeometryInstance3D
	if mesh != null:
		if far:
			if not mesh.has_meta(&"own_shadow"):
				mesh.set_meta(&"own_shadow", mesh.cast_shadow)
			mesh.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		elif mesh.has_meta(&"own_shadow"):
			mesh.cast_shadow = mesh.get_meta(&"own_shadow")
	for child in node.get_children(true):
		_set_shadows(child)


# How far it is from the point on the ground the camera looks at.
func _distance_from_view() -> float:
	var camera := _character.get_viewport().get_camera_3d()
	if camera == null:
		return 0.0
	var focus := (camera as IsoCamera).focus if camera is IsoCamera else camera.global_position
	var at := _character.global_position
	return Vector2(at.x - focus.x, at.z - focus.z).length()
