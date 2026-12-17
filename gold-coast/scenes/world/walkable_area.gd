extends NavigationRegion3D
## The area the player can walk around in, used for click-to-move and by the
## townspeople. It's worked out ahead of time (tests/bake_walkable_area.tscn)
## from everything solid: the ground, the town's houses and tree trunks, the
## game's own buildings, stalls and poles (the nodes in the "navigation_source"
## group). That's saved with the scene (walkable_area.res), so the game doesn't
## have to work it out every time it starts (slow in a web browser). If it's
## missing, it's worked out when the game starts.
##
## It keeps a list of what it went round, so a test can tell when something
## solid has moved since and it needs working out again. The list is compared
## to within 2 cm, not exactly: two computers can work out the same spot a
## hair apart (GitHub's Linux machine and this Mac do).

## The group of things the walkable area goes round.
const SOURCE_GROUP := &"navigation_source"
## Where the list of what it went round is kept on the saved walkable area:
## SHAPE_FLOATS numbers for each solid shape (see sources()).
const SOURCES := &"sources"
const SHAPE_FLOATS := 9
## How far apart two lists' shapes can be and still count as the same, in metres.
const TOLERANCE := 0.02
## The kinds of shape, by number (any other kind is KINDS.size()).
const KINDS := ["BoxShape3D", "CylinderShape3D", "SphereShape3D", "CapsuleShape3D", "ConvexPolygonShape3D"]


func _ready() -> void:
	if navigation_mesh == null or navigation_mesh.get_polygon_count() == 0:
		bake_navigation_mesh(false) # false = work it out right now, not in the background


## Whether the saved walkable area went round everything as it is now.
func is_up_to_date() -> bool:
	return navigation_mesh != null and navigation_mesh.has_meta(SOURCES) and changes(1).is_empty()


## What's different from when it was worked out (up to `most` things), or
## nothing if it's up to date.
func changes(most := 3) -> PackedStringArray:
	var saved: PackedFloat32Array = navigation_mesh.get_meta(SOURCES, PackedFloat32Array()) \
			if navigation_mesh != null else PackedFloat32Array()
	var now := sources()
	var found := PackedStringArray()
	if saved.size() != now.size():
		found.append("%d solid shapes now, %d when it was worked out" % [now.size() / SHAPE_FLOATS,
				saved.size() / SHAPE_FLOATS])
	# The saved shapes by the square metre they're in, to find each one's match quickly.
	var cells := {}
	for i in range(0, saved.size(), SHAPE_FLOATS):
		cells.get_or_add(Vector2i(floori(saved[i + 1]), floori(saved[i + 3])), []).append(i)
	var matched := {}
	for j in range(0, now.size(), SHAPE_FLOATS):
		var match := _match(saved, cells, matched, now, j)
		if match < 0:
			found.append("a %s at (%.1f, %.1f) is new, or has moved" % [_kind_name(int(now[j])), now[j + 1], now[j + 3]])
			if found.size() >= most:
				break
		else:
			matched[match] = true
	return found


## What the walkable area goes round as things are now: for each collision
## shape on layer 1 in the navigation_source group (counting parts scripts
## made, as the walkable area does), SHAPE_FLOATS numbers: its kind, where it
## is (x, y, z), its size (x, y, z), and which way it's turned (its +X, flat).
func sources() -> PackedFloat32Array:
	var shapes := PackedFloat32Array()
	for source in get_tree().get_nodes_in_group(SOURCE_GROUP):
		if get_parent().is_ancestor_of(source): # this scene's (a test may have another one going)
			_add_shapes(source, shapes)
	return shapes


## How many solid shapes it goes round now.
func describe() -> String:
	return "%d solid shapes" % (sources().size() / SHAPE_FLOATS)


# The saved shape (by its index in `saved`) that's the same as `now`'s shape at
# `j` and isn't matched yet, or -1.
func _match(saved: PackedFloat32Array, cells: Dictionary, matched: Dictionary, now: PackedFloat32Array, j: int) -> int:
	var cell := Vector2i(floori(now[j + 1]), floori(now[j + 3]))
	for dx in [-1, 0, 1]:
		for dz in [-1, 0, 1]:
			for i: int in cells.get(cell + Vector2i(dx, dz), []):
				if not matched.has(i) and _same(saved, i, now, j):
					return i
	return -1


func _same(a: PackedFloat32Array, i: int, b: PackedFloat32Array, j: int) -> bool:
	if a[i] != b[j]:
		return false
	for k in range(1, SHAPE_FLOATS):
		if absf(a[i + k] - b[j + k]) > TOLERANCE:
			return false
	return true


# Every solid shape in `node` and below it.
func _add_shapes(node: Node, shapes: PackedFloat32Array) -> void:
	var shape := node as CollisionShape3D
	if shape != null and shape.shape != null and not shape.disabled:
		var body := shape.get_parent() as StaticBody3D
		if body != null and body.collision_layer & 1 != 0:
			var kind := KINDS.find(shape.shape.get_class())
			var at := shape.global_transform.origin
			var size := _shape_size(shape.shape)
			var turned := Vector2(shape.global_basis.x.x, shape.global_basis.x.z).normalized()
			shapes.append_array([KINDS.size() if kind < 0 else kind, at.x, at.y, at.z, size.x, size.y, size.z,
					turned.x, turned.y])
	for child in node.get_children(true):
		_add_shapes(child, shapes)


func _kind_name(kind: int) -> String:
	return KINDS[kind].trim_suffix("Shape3D").to_lower() + " shape" if kind < KINDS.size() else "shape"


func _shape_size(shape: Shape3D) -> Vector3:
	if shape is BoxShape3D:
		return (shape as BoxShape3D).size
	if shape is CylinderShape3D:
		return Vector3((shape as CylinderShape3D).radius, (shape as CylinderShape3D).height, 0.0)
	if shape is SphereShape3D:
		return Vector3.ONE * (shape as SphereShape3D).radius
	if shape is CapsuleShape3D:
		return Vector3((shape as CapsuleShape3D).radius, (shape as CapsuleShape3D).height, 0.0)
	if shape is ConvexPolygonShape3D:
		var points := (shape as ConvexPolygonShape3D).points
		var box := AABB(points[0] if not points.is_empty() else Vector3.ZERO, Vector3.ZERO)
		for point in points:
			box = box.expand(point)
		return box.size
	return Vector3.ZERO
