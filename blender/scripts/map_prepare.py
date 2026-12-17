"""Turns the OpenStreetMap export into the map's data: the buildings, roads and
landmarks of one area, measured from its anchor, ready for build_map.py.

It reads the area's settings (for example blender/map/community11.json): where
the map file is, the anchor (the point that becomes 0, 0), how far she can walk
from it, how much town to build around that, and the size of the tiles.

Distances are in metres from the anchor: x to the east and y to the north, as
in Blender (in Godot, x is +X and y is -Z). Each building's outline gets a
rectangle fitted around it, turned so its front faces the nearest road, and a
style (what kind of building, its walls, roof and floors). The style is picked
at random, but from the building's OpenStreetMap id, so running this again
gives the same town.

It also draws a check map, the whole area from above, to look at before
Blender, and it checks its own work: it ends with PASS or FAIL lines, and exits
with 1 if anything fails.

Run from the repo root (kayayo/):

    /Users/nanaasiedu-ofeijnr/env/apple_base/bin/python -I blender/scripts/map_prepare.py \\
        blender/map/community11.json
"""

import json
import math
import random
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# Each kind of road: its width, the sidewalk and the gutter on each side (metres),
# and its surface's palette color. OpenStreetMap gives the kind, not the width,
# so these are the usual widths in Tema.
ROADS = {
    "secondary": (10.0, 1.5, 0.4, "ASPHALT"),
    "tertiary": (8.0, 1.5, 0.4, "ASPHALT"),
    "tertiary_link": (6.0, 0.0, 0.4, "ASPHALT"),
    "unclassified": (6.5, 0.0, 0.4, "ASPHALT"),
    "residential": (6.0, 0.0, 0.4, "ASPHALT"),
    "living_street": (5.0, 0.0, 0.4, "ASPHALT"),
    "service": (4.0, 0.0, 0.0, "PLINTH_LIGHT"),
    "pedestrian": (3.0, 0.0, 0.0, "CONCRETE"),
    "track": (3.0, 0.0, 0.0, "PLINTH_LIGHT"),
    "footway": (1.6, 0.0, 0.0, "PLINTH_LIGHT"),
    "path": (1.4, 0.0, 0.0, "PLINTH_LIGHT"),
    "construction": (6.0, 0.0, 0.0, "PLINTH_LIGHT"),
}
UNPAVED = {"unpaved", "dirt", "ground", "gravel", "fine_gravel", "sand", "earth", "compacted", "mud"}
CLEARANCE = 0.3  # bare ground kept between a gutter (or a road's edge) and a house
SMALLEST = 2.0  # a building narrower than this, either way, isn't built

# The styles, with how often each comes up.
HOUSE_WALLS = [("WALL_CREAM", 30), ("WALL_SALMON", 12), ("WALL_BLUE", 12), ("WALL_MINT", 10), ("WALL_PINK", 10),
               ("WALL_OLIVE", 8), ("CONCRETE", 10), ("WALL_MUD", 8)]
STORE_WALLS = [("WALL_CREAM", 3), ("WALL_BLUE", 2), ("WALL_SALMON", 2), ("WALL_MINT", 2), ("CONCRETE", 2)]
KIOSK_WALLS = [("KENTE_GOLD", 3), ("TILE_RED", 2), ("WALL_BLUE", 2), ("WALL_MINT", 1)]  # telecom colors
BLOCK_WALLS = [("WALL_CREAM", 3), ("CONCRETE", 2), ("WALL_SALMON", 1), ("WALL_OLIVE", 1)]
PITCHED_COVERS = [("ZINC_LIGHT", 45), ("RUST_ROOF", 25), ("TILE_RED", 15), ("TILE_TERRACOTTA", 15)]
ZINC_COVERS = [("ZINC_LIGHT", 60), ("RUST_ROOF", 40)]


def pick(rng, choices):
    names, weights = zip(*choices)
    return rng.choices(names, weights)[0]


# ---------------------------------------------------------------------------
# Reading the map
# ---------------------------------------------------------------------------


class Projection:
    """Latitude and longitude to metres from the anchor (flat, which is exact
    enough over a few hundred metres)."""

    def __init__(self, lat, lon):
        self.lat, self.lon = lat, lon
        r = math.radians(lat)
        self.per_lat = 111_132.954 - 559.822 * math.cos(2 * r) + 1.175 * math.cos(4 * r)
        self.per_lon = 111_412.84 * math.cos(r) - 93.5 * math.cos(3 * r)

    def __call__(self, lat, lon):
        return ((lon - self.lon) * self.per_lon, (lat - self.lat) * self.per_lat)


def read_osm(path):
    root = ET.parse(path).getroot()
    nodes, node_tags, ways, relations = {}, {}, {}, []
    for n in root.iter("node"):
        nodes[n.get("id")] = (float(n.get("lat")), float(n.get("lon")))
        tags = {t.get("k"): t.get("v") for t in n.findall("tag")}
        if tags:
            node_tags[n.get("id")] = tags
    for w in root.iter("way"):
        ways[w.get("id")] = ([nd.get("ref") for nd in w.findall("nd")], {t.get("k"): t.get("v") for t in w.findall("tag")})
    for r in root.iter("relation"):
        members = [(m.get("type"), m.get("ref"), m.get("role")) for m in r.findall("member")]
        relations.append((r.get("id"), members, {t.get("k"): t.get("v") for t in r.findall("tag")}))
    return nodes, node_tags, ways, relations


# ---------------------------------------------------------------------------
# Shapes
# ---------------------------------------------------------------------------


def polygon_area(points):
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]))) / 2


def centroid(points):
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        f = x1 * y2 - x2 * y1
        a += f
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    if abs(a) < 1e-9:
        return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))
    return (cx / (3 * a), cy / (3 * a))


def convex_hull(points):
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def min_area_rect(points):
    """The smallest rectangle around the points: its centre, the angle of its
    first side, and its two side lengths (along that side, and across it)."""
    hull = convex_hull(points)
    best = None
    for i in range(len(hull)):
        (x1, y1), (x2, y2) = hull[i], hull[(i + 1) % len(hull)]
        a = math.atan2(y2 - y1, x2 - x1)
        c, s = math.cos(a), math.sin(a)
        us = [c * x + s * y for x, y in hull]
        vs = [-s * x + c * y for x, y in hull]
        lu, lv = max(us) - min(us), max(vs) - min(vs)
        if best is None or lu * lv < best[3] * best[4]:
            cu, cv = (max(us) + min(us)) / 2, (max(vs) + min(vs)) / 2
            best = (c * cu - s * cv, s * cu + c * cv, a, lu, lv)
    return best[0], best[1], best[2], best[3], best[4]


def rect_corners(r):
    """A house rectangle's corners. Its front (local -Y) faces `angle`'s way."""
    c, s = math.cos(r["angle"]), math.sin(r["angle"])
    hw, hd = r["width"] / 2, r["depth"] / 2
    return [(r["x"] + c * u - s * v, r["y"] + s * u + c * v) for u, v in ((-hw, -hd), (hw, -hd), (hw, hd), (-hw, hd))]


def point_segment_distance(p, a, b):
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length2))
    q = (ax + t * dx, ay + t * dy)
    return math.dist(p, q), q


def segments_cross(p1, p2, q1, q2):
    def orient(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    d1, d2 = orient(q1, q2, p1), orient(q1, q2, p2)
    d3, d4 = orient(p1, p2, q1), orient(p1, p2, q2)
    return (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0)


def inside_convex(p, corners):
    signs = []
    for a, b in zip(corners, corners[1:] + corners[:1]):
        signs.append((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) >= 0)
    return all(signs) or not any(signs)


def rect_segment_distance(corners, a, b):
    if inside_convex(a, corners) or inside_convex(b, corners):
        return 0.0
    edges = list(zip(corners, corners[1:] + corners[:1]))
    if any(segments_cross(a, b, e0, e1) for e0, e1 in edges):
        return 0.0
    d = min(point_segment_distance(c, a, b)[0] for c in corners)
    return min(d, *(point_segment_distance(p, e0, e1)[0] for p in (a, b) for e0, e1 in edges))


def rects_overlap(c1, c2, shrink=0.05):
    """Whether two rectangles overlap by more than `shrink` metres (the
    separating axis test)."""
    for corners in (c1, c2):
        for a, b in zip(corners, corners[1:] + corners[:1]):
            nx, ny = b[1] - a[1], a[0] - b[0]
            length = math.hypot(nx, ny)
            nx, ny = nx / length, ny / length
            p1 = [x * nx + y * ny for x, y in c1]
            p2 = [x * nx + y * ny for x, y in c2]
            if max(p1) - shrink <= min(p2) or max(p2) - shrink <= min(p1):
                return False
    return True


def clip_segment(a, b, half):
    """The part of the segment a-b inside the square -half..half (Liang-Barsky), or None."""
    t0, t1 = 0.0, 1.0
    dx, dy = b[0] - a[0], b[1] - a[1]
    for p, q in ((-dx, a[0] + half), (dx, half - a[0]), (-dy, a[1] + half), (dy, half - a[1])):
        if p == 0:
            if q < 0:
                return None
        else:
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return None
    return (a[0] + t0 * dx, a[1] + t0 * dy), (a[0] + t1 * dx, a[1] + t1 * dy)


def clip_polyline(points, half):
    pieces, current = [], []
    for a, b in zip(points, points[1:]):
        clipped = clip_segment(a, b, half)
        if clipped is None:
            if len(current) >= 2:
                pieces.append(current)
            current = []
            continue
        p, q = clipped
        if not current or math.dist(current[-1], p) > 1e-6:
            if len(current) >= 2:
                pieces.append(current)
            current = [p]
        current.append(q)
    if len(current) >= 2:
        pieces.append(current)
    return pieces


# ---------------------------------------------------------------------------
# The town
# ---------------------------------------------------------------------------


def road_reach(road):
    """How far from a road's middle line its gutters end."""
    return road["width"] / 2 + road["sidewalk"] + road["gutter"]


def nearest_road(point, roads, skip_paths=True):
    best = (math.inf, None, None)
    for road in roads:
        if skip_paths and road["class"] in ("footway", "path"):
            continue
        for a, b in zip(road["points"], road["points"][1:]):
            d, q = point_segment_distance(point, a, b)
            d -= road_reach(road)
            if d < best[0]:
                best = (d, road, q)
    return best


def fit_house(outline, roads):
    """The rectangle a house is built in: fitted around its outline, then turned
    so its front faces the nearest road."""
    area = polygon_area(outline)
    cx, cy, a, lu, lv = min_area_rect(outline)
    fill = area / max(lu * lv, 1e-6)
    fit = "rect"
    if fill < 0.8:  # an L, a U or an odd shape: a smaller rectangle at its middle, about its size
        scale = math.sqrt(fill) * 1.05
        lu, lv = lu * scale, lv * scale
        cx, cy = centroid(outline)
        fit = "shrunk"
    distance, road, q = nearest_road((cx, cy), roads)
    if road is None:  # no road at all: face the camera (south-east)
        toward = (1.0, -1.0)
    else:
        toward = (q[0] - cx, q[1] - cy)
    sides = [((math.cos(a), math.sin(a)), lv, lu), ((-math.cos(a), -math.sin(a)), lv, lu),
             ((-math.sin(a), math.cos(a)), lu, lv), ((math.sin(a), -math.cos(a)), lu, lv)]
    (nx, ny), width, depth = max(sides, key=lambda s: s[0][0] * toward[0] + s[0][1] * toward[1])
    rect = {"x": cx, "y": cy, "angle": math.atan2(nx, -ny), "width": width, "depth": depth}
    return rect, area, fit, (road["id"] if road else None), distance


def keep_off_roads(rect, roads, report):
    """Moves (or trims) a house that stands on a road. Returns False if there's
    too little of it left to build."""
    for _attempt in range(4):
        worst = None
        corners = rect_corners(rect)
        for road in roads:
            reach = road_reach(road) + CLEARANCE
            for a, b in zip(road["points"], road["points"][1:]):
                if max(math.dist((rect["x"], rect["y"]), a), math.dist((rect["x"], rect["y"]), b)) > math.dist(a, b) + 40:
                    continue
                d = rect_segment_distance(corners, a, b)
                if d < reach and (worst is None or reach - d > worst[0]):
                    worst = (reach - d, a, b)
        if worst is None:
            return True
        depth_in, a, b = worst
        _, q = point_segment_distance((rect["x"], rect["y"]), a, b)
        away = (rect["x"] - q[0], rect["y"] - q[1])
        length = math.hypot(*away)
        if length < 1e-6:  # standing right on the line: push it off to one side
            away = (-(b[1] - a[1]), b[0] - a[0])
            length = math.hypot(*away)
        away = (away[0] / length, away[1] / length)
        if depth_in <= 2.5:
            rect["x"] += away[0] * (depth_in + 0.01)
            rect["y"] += away[1] * (depth_in + 0.01)
            report["moved"] += 1
        else:
            # Trim the side that faces the road, keeping the far side where it is.
            c, s = math.cos(rect["angle"]), math.sin(rect["angle"])
            along_width = abs(away[0] * c + away[1] * s)
            key = "width" if along_width > 0.7 else "depth"
            rect[key] -= depth_in + 0.01
            rect["x"] += away[0] * (depth_in + 0.01) / 2
            rect["y"] += away[1] * (depth_in + 0.01) / 2
            report["trimmed"] += 1
            if rect[key] < SMALLEST:
                return False
    return all(rect_segment_distance(rect_corners(rect), a, b) >= road_reach(road) + CLEARANCE - 0.02
               for road in roads for a, b in zip(road["points"], road["points"][1:]))


def is_commercial(house, commercial):
    """Whether a building is one of the long ones in the commercial area (the
    user's answer: around the station, they're stores)."""
    if not commercial:
        return False
    r = house["rect"]
    long_side, short_side = max(r["width"], r["depth"]), min(r["width"], r["depth"])
    near = math.dist((r["x"], r["y"]), commercial["center"]) <= commercial["radius"]
    return near and long_side >= commercial["long_side"] and long_side / short_side >= commercial["ratio"] \
        and r["width"] * r["depth"] >= 25


def style(house, seed, rules=None):
    """What a building looks like, chosen from its id (so it's the same every
    time). `rules` holds what the user has said: the commercial area, and
    buildings they've named (their kind, floors or roof)."""
    rules = rules or {}
    known = rules.get("known", {}).get(str(house["id"]), {})
    rng = random.Random(f"{seed}:{house['id']}")
    r = house["rect"]
    area = r["width"] * r["depth"]
    long_side, short_side = max(r["width"], r["depth"]), min(r["width"], r["depth"])
    s = {"plinth": round(rng.uniform(0.25, 0.42), 2), "band": rng.random() < 0.7, "seed": rng.randrange(1 << 30)}
    kind = known.get("kind") or ("stores" if is_commercial(house, rules.get("commercial")) else None)
    if kind == "stores" or (kind is None and long_side / short_side >= 2.6 and area >= 60 and short_side <= 14):
        # A long, narrow building: a row of stores with a covered front.
        s.update(kind="stores", floors=2 if area > 150 and rng.random() < 0.2 else 1,
                 roof=rng.choices(["shed", "gable", "flat"], [4, 4, 2])[0], cover=pick(rng, ZINC_COVERS),
                 walls=pick(rng, STORE_WALLS), door="open", veranda=1.6)
        return known_style(s, known)
    if kind == "kiosk" or (kind is None and area < 25 and house["road_distance"] <= 6):
        # Small, by a road: a kiosk or a container shop, painted in a telecom company's colors.
        s.update(kind="kiosk", floors=1, roof="shed", cover=pick(rng, ZINC_COVERS), walls=pick(rng, KIOSK_WALLS),
                 door="hatch", band=False)
    elif kind == "shed" or (kind is None and area < 25):
        # Small, in a yard: a store room, a kitchen or a boys' quarters, under a sloping zinc roof.
        s.update(kind="shed", floors=1, roof="shed", cover=pick(rng, ZINC_COVERS), walls=pick(rng, HOUSE_WALLS),
                 door="single")
    elif kind == "block" or (kind is None and area >= 450):
        s.update(kind="block", floors=rng.choices([1, 2, 3], [1, 5.5, 3.5])[0], roof="flat", cover="CONCRETE",
                 walls=pick(rng, BLOCK_WALLS), door="double", polytank=True)
    else:
        if area < 100:
            floors = 1
        elif area < 250:
            floors = rng.choices([1, 2], [3, 1])[0]
        else:
            floors = rng.choices([1, 2, 3], [10, 9, 1])[0]
        roof = rng.choices(["hip", "gable", "flat", "shed"], [45, 30, 20, 5 if area < 60 else 0])[0]
        cover = "CONCRETE" if roof == "flat" else pick(rng, ZINC_COVERS if roof == "shed" else PITCHED_COVERS)
        s.update(kind="house", floors=floors, roof=roof, cover=cover, walls=pick(rng, HOUSE_WALLS),
                 door=rng.choices(["single", "double"], [6, 4])[0], shutters=rng.random() < 0.4,
                 polytank=roof == "flat" and rng.random() < 0.7)
    return known_style(s, known)


def known_style(s, known):
    """A style with what the user said about the building put over it: its floors
    and roof (a flat roof is concrete; a pitched one gets zinc if it had none)."""
    if "floors" in known:
        s["floors"] = int(known["floors"])
    if "roof" in known:
        s["roof"] = known["roof"]
        if s["roof"] == "flat":
            s["cover"] = "CONCRETE"
        elif s["cover"] == "CONCRETE":
            s["cover"] = "ZINC_LIGHT"
    return s


# Trees in the yards: what kinds, how often, and how big (canopy radius, trunk height).
TREES = [("mango", 4, (2.2, 3.0), (2.2, 2.8)), ("neem", 4, (1.6, 2.2), (2.8, 3.6)), ("palm", 3, (1.6, 2.0), (5.0, 7.5))]
TREE_CHANCE = 0.55  # how many buildings have a tree in their yard


def place_trees(houses, roads, build, seed, keep_clear=()):
    """A tree in about half the yards, clear of the roads, the houses, the
    game's places (`keep_clear`, their footprints' corners) and each other."""
    rng = random.Random(f"{seed}:trees")
    trees = []
    rects = [(h["rect"], rect_corners(h["rect"])) for h in houses]
    segments = [(a, b, road_reach(r)) for r in roads for a, b in zip(r["points"], r["points"][1:])]

    def clear(p, canopy):
        if max(abs(p[0]), abs(p[1])) > build - canopy:
            return False
        if any(point_segment_distance(p, a, b)[0] < reach + 0.6 for a, b, reach in segments):
            return False
        if any(inside_convex(p, corners) or min(point_segment_distance(p, a, b)[0]
               for a, b in zip(corners, corners[1:] + corners[:1])) < canopy for corners in keep_clear):
            return False
        for r, corners in rects:
            if math.dist(p, (r["x"], r["y"])) > 40:
                continue
            if inside_convex(p, corners):
                return False
            edge = min(point_segment_distance(p, a, b)[0] for a, b in zip(corners, corners[1:] + corners[:1]))
            if edge < canopy * 0.75:
                return False
        return all(math.dist(p, (t["x"], t["y"])) > canopy + t["canopy"] * 0.8 for t in trees)

    for h in houses:
        if h["style"]["kind"] == "kiosk" or rng.random() > TREE_CHANCE:
            continue
        kind, _, canopy_range, trunk_range = rng.choices(TREES, [t[1] for t in TREES])[0]
        canopy, trunk = rng.uniform(*canopy_range), rng.uniform(*trunk_range)
        r = h["rect"]
        for _attempt in range(16):
            angle = rng.uniform(0, 2 * math.pi)
            distance = max(r["width"], r["depth"]) / 2 + canopy * 0.75 + rng.uniform(0.5, 4.0)
            p = (r["x"] + math.cos(angle) * distance, r["y"] + math.sin(angle) * distance)
            if clear(p, canopy):
                trees.append({"kind": kind, "x": round(p[0], 2), "y": round(p[1], 2), "canopy": round(canopy, 2),
                              "trunk": round(trunk, 2), "turn": round(rng.uniform(0, 2 * math.pi), 3)})
                break
    return trees


def tile_of(x, y, size):
    return [math.floor((x + size / 2) / size), math.floor((y + size / 2) / size)]


def place_plots(places, houses):
    """Where each of the game's own places stands (the settings' "places"), with
    the real buildings left out to make room for it: any standing on its
    footprint, or within CLEARANCE of it."""
    by_id = {h["id"]: h for h in houses}
    plots = {}
    for name, p in places.items():
        if name == "about":
            continue
        if "building" in p:
            if p["building"] not in by_id:
                sys.exit(f"place {name}: building {p['building']} isn't in the town (left out, or not in the area)")
            r = by_id[p["building"]]["rect"]
            at, facing = (r["x"], r["y"]), (180.0 - math.degrees(r["angle"])) % 360.0
        else:
            at, facing = tuple(p["at"]), p["facing"] % 360.0
        width, depth, ahead = p["footprint"]
        nx, ny = math.sin(math.radians(facing)), math.cos(math.radians(facing))
        cx, cy = at[0] + nx * ahead, at[1] + ny * ahead
        # A plot is a rectangle like a house's: its front faces `facing`.
        rect = {"x": cx, "y": cy, "angle": math.radians(180.0 - facing), "width": width, "depth": depth}
        room = rect_corners(dict(rect, width=width + 2 * CLEARANCE, depth=depth + 2 * CLEARANCE))
        cleared = sorted(h["id"] for h in houses if math.dist((h["rect"]["x"], h["rect"]["y"]), (cx, cy)) < 80
                         and rects_overlap(room, rect_corners(h["rect"]), shrink=0.0))
        if "building" in p and p["building"] not in cleared:
            cleared.append(p["building"])
        plots[name] = {"what": p.get("what", ""), "x": round(at[0], 3), "y": round(at[1], 3), "facing": round(facing, 3),
                       "rect": {k: round(v, 3) for k, v in rect.items()}, "cleared": cleared}
    return plots


def prepare(config_path):
    config = json.loads(Path(config_path).read_text())
    root = Path(config_path).resolve().parents[2]  # the repo root (kayayo/)
    anchor = config["anchor"]
    walk, margin, tile, seed = config["walkable"], config["margin"], config["tile"], config["seed"]
    build = walk + margin
    nodes, node_tags, ways, relations = read_osm(root / config["source"])
    project = Projection(anchor["lat"], anchor["lon"])
    checks = []

    def check(ok, text):
        checks.append((bool(ok), text))

    found = nodes.get(str(anchor["osm_node"]))
    check(found is not None and abs(found[0] - anchor["lat"]) < 1e-7 and abs(found[1] - anchor["lon"]) < 1e-7
          and node_tags.get(str(anchor["osm_node"]), {}).get("name") == anchor["name"],
          f"the anchor is {anchor['name']} (node {anchor['osm_node']}), at 0, 0")

    def xy(ref):
        lat, lon = nodes[ref]
        return project(lat, lon)

    # Roads, cut to the area.
    roads, surfaces = [], {}
    for way_id, (refs, tags) in ways.items():
        kind = tags.get("highway")
        if kind not in ROADS or any(ref not in nodes for ref in refs):
            continue
        width, sidewalk, gutter, color = ROADS[kind]
        surface = tags.get("surface")
        surfaces[surface] = surfaces.get(surface, 0) + 1
        if surface in UNPAVED:
            color, gutter = "PLINTH_LIGHT", 0.0
        for k, piece in enumerate(clip_polyline([xy(r) for r in refs], build)):
            roads.append({"id": f"{way_id}" if k == 0 else f"{way_id}.{k}", "class": kind, "name": tags.get("name", ""),
                          "width": width, "sidewalk": sidewalk, "gutter": gutter, "surface": color,
                          "points": [[round(x, 2), round(y, 2)] for x, y in piece]})

    # Buildings: closed ways, and the outer rings of building multipolygons.
    outlines = []
    for way_id, (refs, tags) in ways.items():
        if "building" in tags and len(refs) >= 4 and refs[0] == refs[-1] and all(r in nodes for r in refs):
            outlines.append((int(way_id), tags, [xy(r) for r in refs[:-1]]))
    for rel_id, members, tags in relations:
        if tags.get("type") == "multipolygon" and "building" in tags:
            for kind, ref, role in members:
                if kind == "way" and role == "outer" and ref in ways:
                    refs = ways[ref][0]
                    if len(refs) >= 4 and refs[0] == refs[-1] and all(r in nodes for r in refs):
                        outlines.append((int(ref), tags, [xy(r) for r in refs[:-1]]))

    report = {"moved": 0, "trimmed": 0, "dropped": 0, "too_small": 0}
    houses = []
    for osm_id, tags, outline in outlines:
        cx, cy = centroid(outline)
        if max(abs(cx), abs(cy)) > build:
            continue
        rect, area, fit, road_id, road_distance = fit_house(outline, roads)
        if rect["width"] < SMALLEST or rect["depth"] < SMALLEST:
            report["too_small"] += 1
            continue
        if not keep_off_roads(rect, roads, report):
            report["dropped"] += 1
            continue
        house = {"id": osm_id, "zone": "walkable" if max(abs(cx), abs(cy)) <= walk else "margin",
                 "tile": tile_of(rect["x"], rect["y"], tile), "area": round(area, 1), "fit": fit,
                 "road": road_id, "road_distance": round(road_distance, 1),
                 "tags": {k: v for k, v in tags.items() if k in ("building", "name", "amenity", "shop", "building:levels")},
                 "outline": [[round(x, 2), round(y, 2)] for x, y in outline],
                 "rect": {k: round(v, 3) for k, v in rect.items()}}
        houses.append(house)
    houses.sort(key=lambda h: h["id"])

    # Two buildings on top of each other. One whose middle is inside the other (a shed
    # drawn inside a house) is left out; otherwise the smaller one is trimmed until
    # they're apart, or left out if that takes more than a few trims.
    left_out = set()
    for i, h in enumerate(houses):
        for g in houses[i + 1:]:
            if h["id"] in left_out or g["id"] in left_out:
                continue
            if math.dist((h["rect"]["x"], h["rect"]["y"]), (g["rect"]["x"], g["rect"]["y"])) > 60:
                continue
            if not rects_overlap(rect_corners(h["rect"]), rect_corners(g["rect"])):
                continue
            small, big = sorted((h, g), key=lambda b: b["rect"]["width"] * b["rect"]["depth"])
            if inside_convex((small["rect"]["x"], small["rect"]["y"]), rect_corners(big["rect"])):
                left_out.add(small["id"])
                continue
            for _ in range(8):
                small["rect"]["width"] = round(small["rect"]["width"] - 0.3, 3)
                small["rect"]["depth"] = round(small["rect"]["depth"] - 0.3, 3)
                if not rects_overlap(rect_corners(small["rect"]), rect_corners(big["rect"])):
                    break
            else:
                left_out.add(small["id"])
    report["overlapping"] = len(left_out)
    houses = [h for h in houses if h["id"] not in left_out
              and h["rect"]["width"] >= SMALLEST and h["rect"]["depth"] >= SMALLEST]
    overlaps = sum(1 for i, h in enumerate(houses) for g in houses[i + 1:]
                   if math.dist((h["rect"]["x"], h["rect"]["y"]), (g["rect"]["x"], g["rect"]["y"])) < 60
                   and rects_overlap(rect_corners(h["rect"]), rect_corners(g["rect"])))

    # The game's own places, on their plots: real buildings standing there are left out.
    places = place_plots(config.get("places", {}), houses)
    cleared = {i for p in places.values() for i in p["cleared"]}
    houses = [h for h in houses if h["id"] not in cleared]
    rules = {"commercial": config.get("commercial"), "known": config.get("known", {})}
    for h in houses:  # styles come last, from each building's final size
        h["style"] = style(h, seed, rules)
    trees = place_trees(houses, roads, build, seed, [rect_corners(p["rect"]) for p in places.values()])

    landmarks = []
    for node_id, tags in node_tags.items():
        if "name" in tags:
            x, y = xy(node_id)
            if max(abs(x), abs(y)) <= build:
                kind = next((f"{k}={tags[k]}" for k in ("amenity", "shop", "place", "tourism") if k in tags), "")
                landmarks.append({"name": tags["name"], "what": kind, "x": round(x, 1), "y": round(y, 1)})

    # The checks.
    walkable = [h for h in houses if h["zone"] == "walkable"]
    check(len(walkable) > 0, f"{len(walkable)} buildings in the walkable area ({2 * walk} x {2 * walk} m), "
          f"and {len(houses) - len(walkable)} in the {margin} m of town around it")
    check(all(h["rect"]["width"] >= SMALLEST and h["rect"]["depth"] >= SMALLEST for h in houses),
          f"every building is at least {SMALLEST:.0f} m each way ({report['too_small']} smaller outlines left out)")
    far = [h for h in houses if h["road_distance"] > 40]
    check(len(far) <= len(houses) // 20, f"buildings face a road: {len(houses) - len(far)} within 40 m of one, {len(far)} further")
    on_road = 0
    for h in houses:
        corners = rect_corners(h["rect"])
        if any(rect_segment_distance(corners, a, b) < road_reach(r) + CLEARANCE - 0.02
               for r in roads for a, b in zip(r["points"], r["points"][1:])):
            on_road += 1
    check(on_road == 0, f"no building stands on a road or its gutters ({report['moved']} moved a little, "
          f"{report['trimmed']} trimmed, {report['dropped']} left out; {on_road} still on one)")
    check(overlaps == 0, f"no two buildings overlap ({report['overlapping']} left out for standing on another; "
          f"{overlaps} still do)")
    check(all(max(abs(x), abs(y)) <= build + 0.01 for r in roads for x, y in r["points"]),
          f"{len(roads)} pieces of road, all cut to the area")
    again = [style(h, seed, rules) for h in houses]
    check(again == [h["style"] for h in houses], "the same settings give the same town (styles come from the ids)")
    commercial = [h for h in houses if h["style"]["kind"] == "stores"]
    check(all(h["style"]["kind"] == "stores" for h in houses if is_commercial(h, rules["commercial"])),
          f"the commercial area: {len(commercial)} rows of stores, every long building near the station among them")
    known_ids = {k for k in rules["known"] if k != "about"}
    check(known_ids <= {str(h["id"]) for h in houses},
          f"every building the user has named is in the town ({len(known_ids)}: "
          + ", ".join(rules["known"][k].get("what", k) for k in sorted(known_ids)) + ")")
    # A place may come right up to a road's gutter, but not onto it.
    on_roads = [name for name, p in places.items()
                if any(rect_segment_distance(rect_corners(p["rect"]), a, b) < road_reach(r) - 0.01
                       for r in roads for a, b in zip(r["points"], r["points"][1:]))]
    crowded = [f"{a} and {b}" for i, a in enumerate(places) for b in list(places)[i + 1:]
               if rects_overlap(rect_corners(places[a]["rect"]), rect_corners(places[b]["rect"]))]
    check(places and not on_roads and not crowded,
          f"the game's {len(places)} places have their own plots, off the roads and apart "
          f"({len(cleared)} buildings left out for them; on a road: {on_roads or 'none'}; overlapping: {crowded or 'none'})")
    trunks_on_roads = sum(1 for t in trees for r in roads for a, b in zip(r["points"], r["points"][1:])
                          if point_segment_distance((t["x"], t["y"]), a, b)[0] < road_reach(r))
    trunks_in_houses = sum(1 for t in trees for h in houses if inside_convex((t["x"], t["y"]), rect_corners(h["rect"])))
    trunks_in_places = sum(1 for t in trees for p in places.values() if inside_convex((t["x"], t["y"]), rect_corners(p["rect"])))
    check(trees and trunks_on_roads == 0 and trunks_in_houses == 0 and trunks_in_places == 0,
          f"{len(trees)} trees in the yards, none on a road, in a building or on a place's plot")
    inside = sum(math.dist(a, b) for r in roads for a, b in zip(r["points"], r["points"][1:])
                 if max(abs(a[0]), abs(a[1]), abs(b[0]), abs(b[1])) <= walk)

    data = {
        "about": "Made by blender/scripts/map_prepare.py from " + config["source"] + ". Don't edit it by hand: change the "
                 "settings or the script, and run it again. Distances in metres from the anchor; x east, y north.",
        "credit": config["credit"],
        "name": config["name"], "anchor": anchor, "walkable": walk, "margin": margin, "tile": tile, "seed": seed,
        "projection": {"metres_per_degree_lat": round(project.per_lat, 3), "metres_per_degree_lon": round(project.per_lon, 3)},
        "counts": {"buildings": len(houses), "walkable_buildings": len(walkable), "roads": len(roads),
                   "road_metres_in_walkable": round(inside), "trees": len(trees)},
        "landmarks": sorted(landmarks, key=lambda l: l["name"]),
        "commercial": rules["commercial"],
        "places": places,
        "roads": roads,
        "buildings": houses,
        "trees": trees,
    }
    out = root / config["data"]
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    draw_check_map(data, root / config["check_map"])

    kinds = {}
    for h in houses:
        key = (h["style"]["kind"], h["style"]["floors"])
        kinds[key] = kinds.get(key, 0) + 1
    print(f"wrote {out.relative_to(root)} ({out.stat().st_size // 1024} KB) and {config['check_map']}")
    print("road surfaces in the file:", {k or "not given": v for k, v in sorted(surfaces.items(), key=lambda kv: -kv[1])})
    print("buildings by kind and floors:", ", ".join(f"{k} {f}: {n}" for (k, f), n in sorted(kinds.items())))
    print(f"roads inside the walkable area: {inside:.0f} m")
    for ok, text in checks:
        print(("PASS  " if ok else "FAIL  ") + text)
    return all(ok for ok, _ in checks)


# ---------------------------------------------------------------------------
# The check map
# ---------------------------------------------------------------------------


def read_palette(path):
    import re

    text = Path(path).read_text()
    return {name: "#" + value for name, value in re.findall(r'ColorName\.([A-Z_]+):\s*Color\("#([0-9A-Fa-f]{6})"\)', text)}


def draw_check_map(data, out):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Polygon, Rectangle

    root = out.resolve().parents[2]
    colors = read_palette(root / "gold-coast/art/palette/palette.gd")
    walk, margin, tile = data["walkable"], data["margin"], data["tile"]
    build = walk + margin
    fig, ax = plt.subplots(figsize=(15, 15), dpi=110)
    ax.set_facecolor(colors["LATERITE"])

    def strip(points, half, color, z):
        for a, b in zip(points, points[1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            length = math.hypot(dx, dy)
            if length < 1e-6:
                continue
            nx, ny = -dy / length * half, dx / length * half
            ax.add_patch(Polygon([(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny),
                                  (a[0] - nx, a[1] - ny)], closed=True, fc=color, ec="none", zorder=z))
        for p in points:
            ax.add_patch(Circle(p, half, fc=color, ec="none", zorder=z))

    for r in data["roads"]:  # every road's gutters first, then sidewalks, then the road itself
        if r["gutter"] > 0:
            strip(r["points"], road_reach(r), colors["GUTTER"], 1)
        if r["sidewalk"] > 0:
            strip(r["points"], r["width"] / 2 + r["sidewalk"], colors["CONCRETE"], 2)
    for r in data["roads"]:
        strip(r["points"], r["width"] / 2, colors[r["surface"]], 3)
    for h in data["buildings"]:
        s = h["style"]
        ax.add_patch(Polygon(h["outline"], closed=True, fill=False, ec="#00000055", lw=0.6, ls=":", zorder=4))
        corners = rect_corners(h["rect"])
        ax.add_patch(Polygon(corners, closed=True, fc=colors.get(s["cover"], "#999999"), ec=colors[s["walls"]],
                             lw=2.2 if s["floors"] == 1 else 3.4, zorder=5))
        front = ((corners[0][0] + corners[1][0]) / 2, (corners[0][1] + corners[1][1]) / 2)
        c, si = math.cos(h["rect"]["angle"]), math.sin(h["rect"]["angle"])
        ax.plot([front[0], front[0] + si * 1.6], [front[1], front[1] - c * 1.6], color="#1E2A1A", lw=1.4, zorder=6)
        label = str(h["id"])[-4:] + ("\n" + str(s["floors"]) + " floors" if s["floors"] > 1 else "") \
            + ("\nstores" if s["kind"] == "stores" else "")
        ax.text(h["rect"]["x"], h["rect"]["y"], label, ha="center", va="center", fontsize=4.5, zorder=7)
    for name, p in data.get("places", {}).items():
        corners = rect_corners(p["rect"])
        ax.add_patch(Polygon(corners, closed=True, fc="#F2B70544", ec="#F2B705", lw=2.0, ls="--", zorder=7.5))
        nx, ny = math.sin(math.radians(p["facing"])), math.cos(math.radians(p["facing"]))
        ax.annotate("", xy=(p["x"] + nx * 4, p["y"] + ny * 4), xytext=(p["x"], p["y"]),
                    arrowprops={"arrowstyle": "->", "color": "#3D1A14", "lw": 1.2}, zorder=8)
        ax.text(p["rect"]["x"], p["rect"]["y"], name.replace("_", " "), ha="center", va="center", fontsize=7,
                weight="bold", zorder=9, bbox={"fc": "#F2B705DD", "ec": "none", "pad": 1.0})
    if data.get("commercial"):
        ax.add_patch(Circle(data["commercial"]["center"], data["commercial"]["radius"], fill=False, ec="#8DB8D0",
                            lw=2.0, ls=":", zorder=7.4))
    for t in data["trees"]:
        ax.add_patch(Circle((t["x"], t["y"]), t["canopy"], fc=colors["PALM_GREEN"] + "CC", ec=colors["BAR_GREEN"],
                            lw=0.8, zorder=6.5))
    for i in range(-walk - margin, walk + margin + 1):
        if (i - tile / 2) % tile == 0:
            ax.axvline(i, color="#FFFFFF33", lw=0.8, zorder=0.5)
            ax.axhline(i, color="#FFFFFF33", lw=0.8, zorder=0.5)
    ax.add_patch(Rectangle((-walk, -walk), 2 * walk, 2 * walk, fill=False, ec="#C0392B", lw=2.5, ls="--", zorder=8))
    ax.plot(0, 0, marker="*", color="#F2B705", markeredgecolor="#3D1A14", ms=22, zorder=9)
    for lm in data["landmarks"]:
        ax.plot(lm["x"], lm["y"], "o", color="#C0392B", ms=4, zorder=9)
        ax.text(lm["x"] + 2, lm["y"] + 2, lm["name"], fontsize=9, zorder=10,
                bbox={"fc": "#FFFFFFAA", "ec": "none", "pad": 1.5})
    ax.set_xlim(-build, build)
    ax.set_ylim(-build, build)
    ax.set_aspect("equal")
    ax.set_xticks(range(-150, 151, 50))
    ax.set_yticks(range(-150, 151, 50))
    ax.tick_params(labelsize=8)
    c = data["counts"]
    ax.set_title(f"{data['name']}: {c['walkable_buildings']} buildings in the walkable area (red), "
                 f"{c['buildings'] - c['walkable_buildings']} around it; filled with their roof's color, edged with "
                 "their walls' color, a tick on each front,\nthe last digits of each one's OpenStreetMap id; dotted: "
                 "the real outline. Gold: the game's places (the arrow: the way they face). Blue circle: the commercial "
                 "area. Metres from the station (the star); north is up.", fontsize=9)
    ax.text(-build + 2, -build + 2, data["credit"], fontsize=8, color="#FFFFFF", zorder=10)
    plt.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out)
    plt.close(fig)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(0 if prepare(sys.argv[1]) else 1)
