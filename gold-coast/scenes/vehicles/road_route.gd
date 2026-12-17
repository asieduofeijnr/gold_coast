class_name RoadRoute
extends Node3D
## The way a vehicle drives along one of the town's roads: down the road's
## middle line (from the town's data, see TownMap), shifted into the lane on
## the right of the way it's going, as in Ghana. It starts where the road comes
## onto the map and ends where it leaves. Distances along it are in metres.

## The town's data, where the roads are.
@export_file("*.json") var town_file := "res://art/models/map/community11_town.json"
## Which road (its OpenStreetMap id, as in the town's data).
@export var road_id := ""
## Whether it goes the road's way round (false) or the other way (true).
@export var reverse := false
## How far to the right of the road's middle the lane is, in metres.
@export var lane := 1.6

var _curve: Curve3D


## How long it is, in metres.
func length() -> float:
	return _route().get_baked_length()


## The point `distance` metres along it, on the ground in the world.
func point_at(distance: float) -> Vector3:
	return to_global(_route().sample_baked(clampf(distance, 0.0, length())))


## Which way it goes at `distance` metres along (flat, in the world).
func direction_at(distance: float) -> Vector3:
	var ahead := point_at(minf(distance + 0.5, length()))
	var behind := point_at(maxf(distance - 0.5, 0.0))
	var way := Vector3(ahead.x - behind.x, 0.0, ahead.z - behind.z)
	return way.normalized() if way.length() > 0.001 else Vector3.FORWARD


## How far along it the point nearest `spot` (in the world) is, in metres.
func distance_to_nearest(spot: Vector3) -> float:
	return _route().get_closest_offset(to_local(spot))


# The lane as a curve, made from the road the first time it's needed.
func _route() -> Curve3D:
	if _curve != null:
		return _curve
	_curve = Curve3D.new()
	_curve.bake_interval = 0.5
	var points := _road_points()
	if reverse:
		points.reverse()
	for i in points.size():
		# Shift each corner sideways, along the average of the two ways it's going.
		var before := points[i] - points[maxi(i - 1, 0)]
		var after := points[mini(i + 1, points.size() - 1)] - points[i]
		var along := (before.normalized() + after.normalized()).normalized()
		_curve.add_point(points[i] + Vector3(-along.z, 0.0, along.x) * lane) # (-z, x) is to the right
	if points.size() < 2:
		push_error("RoadRoute %s: no road %s in %s" % [name, road_id, town_file])
	return _curve


# The road's middle line, from the town's data.
func _road_points() -> PackedVector3Array:
	var points := PackedVector3Array()
	var json := JSON.new()
	if json.parse(FileAccess.get_file_as_string(town_file)) != OK or not json.data is Dictionary:
		return points
	for road: Dictionary in json.data.get("roads", []):
		if str(road.id) == road_id:
			for point: Array in road.points:
				points.append(Vector3(point[0], 0.0, point[1]))
	return points
