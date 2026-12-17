extends NavigationRegion3D
## The area the player can walk around in, used for click-to-move and by the
## townspeople. It's worked out ahead of time (tests/bake_walkable_area.tscn)
## from everything solid: the ground, the town's houses and tree trunks, the
## game's own buildings, stalls and poles (the nodes in the "navigation_source"
## group). That's saved with the scene (walkable_area.res), so the game doesn't
## have to work it out every time it starts (slow in a web browser). If it's
## missing, it's worked out when the game starts.
##
## Its fingerprint says what it went round, so a test can tell when something
## solid has moved since and it needs working out again.

## The group of things the walkable area goes round.
const SOURCE_GROUP := &"navigation_source"
## Where the fingerprint is kept on the saved walkable area.
const FINGERPRINT := &"source_fingerprint"


func _ready() -> void:
	if navigation_mesh == null or navigation_mesh.get_polygon_count() == 0:
		bake_navigation_mesh(false) # false = work it out right now, not in the background


## Whether the saved walkable area went round everything as it is now.
func is_up_to_date() -> bool:
	return navigation_mesh != null and navigation_mesh.get_meta(FINGERPRINT, "") == fingerprint()


## A short text that changes whenever something solid the walkable area goes
## round moves, changes size, appears or goes (each collision shape on layer 1
## in the navigation_source group: its kind, size and place, to the centimetre).
func fingerprint() -> String:
	var parts := PackedStringArray()
	for source in get_tree().get_nodes_in_group(SOURCE_GROUP):
		if get_parent().is_ancestor_of(source): # this scene's (a test may have another one going)
			_add_shapes(source, parts)
	parts.sort()
	var hashing := HashingContext.new()
	hashing.start(HashingContext.HASH_SHA256)
	hashing.update("\n".join(parts).to_utf8_buffer())
	return "%d shapes, %s" % [parts.size(), hashing.finish().hex_encode().left(16)]


# Every solid shape in `node` and below it, counting parts scripts made (like
# a Building's model) as the walkable area does.
func _add_shapes(node: Node, parts: PackedStringArray) -> void:
	var shape := node as CollisionShape3D
	if shape != null and shape.shape != null and not shape.disabled:
		var body := shape.get_parent() as StaticBody3D
		if body != null and body.collision_layer & 1 != 0:
			parts.append("%s %s %s" % [shape.shape.get_class(), _rounded(_shape_size(shape.shape)),
					_rounded(shape.global_transform.origin) + _rounded(shape.global_basis.get_euler())])
	for child in node.get_children(true):
		_add_shapes(child, parts)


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


func _rounded(v: Vector3) -> String:
	return "(%d,%d,%d)" % [roundi(v.x * 100.0), roundi(v.y * 100.0), roundi(v.z * 100.0)]
