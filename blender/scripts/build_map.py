"""Builds the map's town in Blender from the data map_prepare.py made: a house
for every building, the roads in one piece per tile, and the ground. Then it
renders check pictures from the game's camera, and saves a .blend file to look
around in.

The houses are in the village style of build_buildings.py (raised plinths, a
dark band along the bottom of the walls, corrugated zinc, tile or flat concrete
roofs, wooden doors, barred windows, polytanks), with less detail, because
there are hundreds of them and the game runs in a browser:
- each house is one piece in one material, with its colors kept on its corners
  (vertex colors), so it's one thing to draw instead of one per color
- the zinc's stripes are painted on, not built as separate sheets
- the two sides the game's camera never sees (north-west) get no windows

Everything is built in code. To change the town, change the area's settings,
map_prepare.py or this script, and run them again. Never edit the mesh by hand.

Run from the repo root (kayayo/), after map_prepare.py:

    /Applications/Blender.app/Contents/MacOS/Blender --background --factory-startup \\
        --python-exit-code 1 --python blender/scripts/build_map.py -- blender/map/community11.json

Blender's axes here: x is east, y is north and z is up (in Godot: +X, -Z and +Y).
Each house's front (its door) faces its local -Y.
"""

import json
import math
import random
import re
import sys
import time
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

X = Vector((1.0, 0.0, 0.0))
Y = Vector((0.0, 1.0, 0.0))
Z = Vector((0.0, 0.0, 1.0))

# The game's camera looks from the south-east, 30 degrees down (IsoCamera's yaw 45, pitch -30).
TOWARD_CAMERA = Vector((1.0, -1.0, 0.0)).normalized()
CAMERA_DIRECTION = Vector((1.0, -1.0, math.tan(math.radians(30.0)) * math.sqrt(2.0))).normalized()

WALL_HEIGHT = 3.0  # per floor
SMALL_WALL_HEIGHT = 2.5  # kiosks and sheds
BAND_HEIGHT = 0.45
STEP_DEPTH = 0.3
DOOR_HEIGHT = 2.1
WINDOW = 0.9
ZINC_STRIPE = 0.3  # the width of each light or dark stripe on a zinc roof

# Roads: how high each layer sits above the ground (so they never flicker), and the dashes.
GUTTER_Z, SIDEWALK_Z, SURFACE_Z, MARKING_Z = 0.010, 0.015, 0.020, 0.025
DASH, GAP, LINE = 2.5, 2.5, 0.15
MARKED = {"secondary", "tertiary"}
# Where two roads meet, the bigger one is on top (a millimetre higher for each step up).
RANK = {"secondary": 6, "tertiary": 5, "tertiary_link": 4, "unclassified": 4, "residential": 3, "living_street": 3,
        "service": 2, "pedestrian": 2, "construction": 2, "track": 1, "footway": 0, "path": 0}
PIECE = 25.0  # long stretches of road are cut into pieces this long, so each piece is in one tile


# ---------------------------------------------------------------------------
# Colors
# ---------------------------------------------------------------------------


def read_palette(path):
    """The colors in palette.gd, so the game's palette stays the one place colors are defined."""
    text = Path(path).read_text()
    pattern = r'ColorName\.([A-Z_]+):\s*Color\("#([0-9A-Fa-f]{6})"\)'
    return {name: tuple(int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4)) for name, value in re.findall(pattern, text)}


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def vertex_color_material():
    """The one material everything uses: its color comes from the mesh's corners."""
    material = bpy.data.materials.new("map_colors")
    tree = material.node_tree
    bsdf = next(n for n in tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.9
    attribute = tree.nodes.new("ShaderNodeVertexColor")
    attribute.layer_name = "Col"
    tree.links.new(attribute.outputs["Color"], bsdf.inputs["Base Color"])
    material.use_backface_culling = True
    return material


# ---------------------------------------------------------------------------
# Shapes
# ---------------------------------------------------------------------------


class Mesh:
    """Collects faces, each in a palette color, into one mesh object."""

    def __init__(self, palette):
        self.palette = palette
        self.verts = []
        self.faces = []  # (first vertex, count, color name)

    def face(self, points, color):
        self.faces.append((len(self.verts), len(points), color))
        self.verts.extend(Vector(p) for p in points)

    def box(self, center, size, color, rotation=None, skip=()):
        """A box of `size` around `center`. `skip` leaves out sides nobody sees:
        "bottom", "top", "front" (-y), "right" (+x), "back" (+y) and "left" (-x)."""
        hx, hy, hz = size[0] / 2, size[1] / 2, size[2] / 2
        corners = [Vector(c) for c in [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),
                                       (-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]]
        if rotation is not None:
            corners = [rotation @ c for c in corners]
        corners = [Vector(center) + c for c in corners]
        for name, f in (("bottom", (0, 3, 2, 1)), ("top", (4, 5, 6, 7)), ("front", (0, 1, 5, 4)),
                        ("right", (1, 2, 6, 5)), ("back", (2, 3, 7, 6)), ("left", (3, 0, 4, 7))):
            if name not in skip:
                self.face([corners[i] for i in f], color)

    def prism(self, outline, offset, color, skip_base=False):
        """A flat shape pushed out along `offset`. Its base (the outline) faces away from the offset."""
        outline = [Vector(p) for p in outline]
        n = len(outline)
        if (outline[1] - outline[0]).cross(outline[2] - outline[0]).dot(offset) > 0:
            outline.reverse()
        top = [p + offset for p in outline]
        if not skip_base:
            self.face(outline, color)
        self.face(list(reversed(top)), color)
        for i in range(n):
            j = (i + 1) % n
            self.face([outline[j], outline[i], top[i], top[j]], color)

    def cylinder(self, bottom, radius, height, color, sides=10):
        ring = [Vector(bottom) + Vector((math.cos(2 * math.pi * i / sides), math.sin(2 * math.pi * i / sides), 0)) * radius
                for i in range(sides)]
        self.prism(ring, Z * height, color, skip_base=True)

    def striped(self, polygon, across, colors, width):
        """A flat face painted in stripes `width` wide, running across `across`
        (the zinc's corrugations, from the eave to the ridge)."""
        polygon = [Vector(p) for p in polygon]
        s = [p.dot(across) for p in polygon]
        start, count = min(s), max(1, round((max(s) - min(s)) / width))
        step = (max(s) - min(s)) / count
        for k in range(count):
            piece = clip(clip(polygon, across, start + step * k, 1), across, start + step * (k + 1), -1)
            if len(piece) >= 3:
                self.face(piece, colors[k % 2])

    def triangles(self):
        return sum(count - 2 for _, count, _ in self.faces)

    def to_object(self, name, material, collection):
        bm = bmesh.new()
        verts = [bm.verts.new(v) for v in self.verts]
        layer = bm.loops.layers.float_color.new("Col")
        for first, count, color in self.faces:
            face = bm.faces.new(verts[first:first + count])
            linear = (*(srgb_to_linear(c) for c in self.palette[color]), 1.0)
            for loop in face.loops:
                loop[layer] = linear
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        bm.free()
        mesh.materials.append(material)
        obj = bpy.data.objects.new(name, mesh)
        collection.objects.link(obj)
        return obj


def clip(polygon, axis, value, keep):
    """The part of a flat, convex polygon on one side of a line: where
    p.dot(axis) >= value (keep = 1) or <= value (keep = -1)."""
    out = []
    for i, p in enumerate(polygon):
        q = polygon[(i + 1) % len(polygon)]
        dp, dq = (p.dot(axis) - value) * keep, (q.dot(axis) - value) * keep
        if dp >= 0:
            out.append(p)
        if (dp >= 0) != (dq >= 0):
            out.append(p.lerp(q, dp / (dp - dq)))
    return out


class Facade:
    """One outside wall. Things on it are placed by u (along it, to the right
    as you face it), z (height) and out (distance out from it)."""

    def __init__(self, origin, normal, length):
        self.origin, self.n, self.length = Vector(origin), Vector(normal), length
        self.u = Z.cross(self.n)

    def point(self, u, z, out=0.0):
        return self.origin + self.u * u + Z * z + self.n * out

    def board(self, mesh, u, z, width, height, depth, color, out=0.0):
        """A box flat against the wall (without its back), centred at (u, z)."""
        size = Vector((abs(self.u.x) * width + abs(self.n.x) * depth, abs(self.u.y) * width + abs(self.n.y) * depth, height))
        back = {(1, 0): "left", (-1, 0): "right", (0, 1): "front", (0, -1): "back"}[(round(self.n.x), round(self.n.y))]
        mesh.box(self.point(u, z, out + depth / 2), size, color, skip=(back,))

    def panel(self, mesh, u, z, width, height, out, color):
        """A flat face on the wall (one side only), centred at (u, z)."""
        c = self.point(u, z, out)
        r, up = self.u * (width / 2), Z * (height / 2)
        mesh.face([c - r - up, c + r - up, c + r + up, c - r + up], color)


# ---------------------------------------------------------------------------
# Houses
# ---------------------------------------------------------------------------


class Plan:
    """Where a house's parts go, worked out from its rectangle and style."""

    def __init__(self, house):
        s, r = house["style"], house["rect"]
        self.s = s
        self.kind = s["kind"]
        self.small = self.kind in ("kiosk", "shed")
        self.wall_height = SMALL_WALL_HEIGHT if self.small else WALL_HEIGHT
        self.floors = s["floors"]
        self.plinth = s["plinth"] if not self.small else min(s["plinth"], 0.25)
        W, D = r["width"], r["depth"]
        self.margin = min(0.3, 0.08 * min(W, D))
        self.veranda = min(s.get("veranda", 0.0), 0.3 * D)
        self.steps = 0 if s["door"] == "hatch" else max(1, round(self.plinth / 0.16))
        steps_room = self.steps * STEP_DEPTH
        if D - 2 * self.margin - self.veranda - steps_room < 1.6:  # too shallow: no veranda, one step
            self.veranda, self.steps = 0.0, min(self.steps, 1)
            steps_room = self.steps * STEP_DEPTH
        self.W, self.D = W, D
        self.wall_w = W - 2 * self.margin
        self.wall_d = D - 2 * self.margin - self.veranda - steps_room
        self.back = D / 2 - self.margin  # the back wall's y
        self.front = self.back - self.wall_d  # the front wall's y
        self.plinth_front = self.front - self.veranda - self.margin
        self.top = self.plinth + self.floors * self.wall_height

    def facades(self, angle):
        """The four outside walls, and whether the game's camera can see each."""
        hw = self.wall_w / 2
        cy = (self.front + self.back) / 2
        sides = {"front": Facade((0, self.front, 0), -Y, self.wall_w), "back": Facade((0, self.back, 0), Y, self.wall_w),
                 "right": Facade((hw, cy, 0), X, self.wall_d), "left": Facade((-hw, cy, 0), -X, self.wall_d)}
        turn = Matrix.Rotation(angle, 3, "Z")
        return {name: (f, (turn @ f.n).dot(TOWARD_CAMERA) > 0.1) for name, f in sides.items()}


def slots(length, count, item, keep_clear=0.0):
    """Centres for up to `count` windows along a wall, leaving the middle
    `keep_clear` free for a door. Only as many as fit."""
    if count <= 0:
        return []
    edge = length / 2 - 0.3 - item / 2
    if keep_clear:
        inner = keep_clear + item / 2
        if edge < inner:
            return []
        per_side = max(1, count // 2)
        span = [inner + (edge - inner) * (i + 0.5) / per_side for i in range(per_side)]
        return sorted([-u for u in span] + span)
    if edge < 0:
        return []
    count = min(count, max(1, int((2 * edge) // (item + 0.5)) + 1))
    return [0.0] if count == 1 else [-edge + 2 * edge * i / (count - 1) for i in range(count)]


def build_window(mesh, facade, u, z, shutters):
    facade.panel(mesh, u, z, WINDOW + 0.14, WINDOW + 0.14, 0.02, "WOOD_DARK")  # frame
    facade.panel(mesh, u, z, WINDOW, WINDOW, 0.03, "DARK_BROWN")  # the dark room behind
    for i in range(3):  # bars
        facade.panel(mesh, u - WINDOW / 2 + WINDOW * (i + 1) / 4, z, 0.04, WINDOW, 0.04, "BAR_GREEN")
    facade.board(mesh, u, z - WINDOW / 2 - 0.1, WINDOW + 0.3, 0.07, 0.1, "PLINTH_LIGHT")  # sill
    if shutters:  # wooden shutters swung open flat against the wall
        for side in (-1, 1):
            facade.panel(mesh, u + side * (WINDOW / 2 + 0.07 + 0.225), z, 0.45, WINDOW + 0.1, 0.02, "WOOD_DARK")


def build_door(mesh, facade, u, z0, kind, width=None):
    if kind == "hatch":  # a kiosk's serving hatch: a dark opening, a counter, and a flap propped open
        width = width or facade.length * 0.6
        sill = z0 + 1.0
        facade.board(mesh, u, sill + 0.4, width + 0.12, 0.92, 0.04, "WOOD_DARK")
        facade.panel(mesh, u, sill + 0.4, width, 0.8, 0.045, "DARK_BROWN")
        facade.board(mesh, u, sill - 0.03, width + 0.3, 0.06, 0.32, "WOOD_LIGHT")
        a = math.radians(20)
        out = facade.n * math.cos(a) - Z * math.sin(a)
        up = Z * math.cos(a) + facade.n * math.sin(a)
        turn = Matrix((facade.u, out, up)).transposed()
        mesh.box(facade.point(u, sill + 0.88) + out * 0.3, Vector((width + 0.2, 0.6, 0.05)), "WOOD_DARK", turn)
        return
    width = width or (1.4 if kind == "double" else 0.95)
    facade.panel(mesh, u, z0 + (DOOR_HEIGHT + 0.08) / 2, width + 0.16, DOOR_HEIGHT + 0.08, 0.02, "WOOD_DARK")
    if kind == "open":  # a dark doorway, like a store open for the day
        facade.panel(mesh, u, z0 + DOOR_HEIGHT / 2, width, DOOR_HEIGHT, 0.045, "DARK_BROWN")
    else:
        leaves = 2 if kind == "double" else 1
        for i in range(leaves):
            lu = u - width / 2 + width / leaves * (i + 0.5)
            facade.board(mesh, lu, z0 + DOOR_HEIGHT / 2, width / leaves - 0.04, DOOR_HEIGHT, 0.06, "WOOD_LIGHT")


def roof_colors(cover):
    """A roof's colors: its stripes (or its one color), and its ridge."""
    if cover == "ZINC_LIGHT":
        return ("ZINC_LIGHT", "ZINC_DARK"), "ZINC_DARK"
    if cover == "RUST_ROOF":
        return ("RUST_ROOF", "RUST_ROOF"), "ZINC_DARK"
    if cover in ("TILE_RED", "TILE_TERRACOTTA"):
        return (cover, cover), "TILE_TERRACOTTA"
    return ("CONCRETE", "CONCRETE"), "CONCRETE"


def slope_face(mesh, polygon, across, cover, thickness=0.06):
    """One side of a pitched roof: a thin sheet lying on the line `polygon` (its
    underside), its top painted (striped for light zinc)."""
    bottom = [Vector(p) for p in polygon]
    normal = (bottom[1] - bottom[0]).cross(bottom[2] - bottom[0]).normalized()
    top = [p + normal * thickness for p in bottom]
    colors, _ = roof_colors(cover)
    if colors[0] != colors[1]:
        mesh.striped(top, across, colors, ZINC_STRIPE)
    else:
        mesh.face(top, colors[0])
    mesh.face(list(reversed(bottom)), "ZINC_DARK" if cover.startswith("ZINC") or cover == "RUST_ROOF" else colors[0])
    n = len(top)
    for i in range(n):
        j = (i + 1) % n
        mesh.face([bottom[i], bottom[j], top[j], top[i]], colors[1] if cover == "ZINC_LIGHT" else colors[0])


def fill_ends(mesh, plan, height_at, peaks, wall_color):
    """The wall between the top of the side walls and a sloping roof."""
    ys = sorted({plan.front, plan.back, *[y for y in peaks if plan.front < y < plan.back]})
    for x, inward in ((-plan.wall_w / 2, X * 0.2), (plan.wall_w / 2, -X * 0.2)):
        outline = [Vector((x, plan.front, plan.top)), Vector((x, plan.back, plan.top))]
        outline += [Vector((x, y, height_at(y))) for y in reversed(ys)]
        mesh.prism(outline, inward, wall_color)


def build_roof(mesh, plan, rng):
    """The roof, on `mesh`. Returns how high its top is, so the game can block
    the view up to there (see town_data())."""
    s = plan.s
    roof, cover = s["roof"], s["cover"]
    ov = 0.15 if roof == "flat" else (0.3 if plan.small else 0.45)
    x0, x1 = -plan.wall_w / 2 - ov, plan.wall_w / 2 + ov
    y0, y1 = plan.front - plan.veranda - ov, plan.back + ov
    top = plan.top
    plan.eaves = (x0, x1, y0, y1)
    _, ridge = roof_colors(cover)
    if roof == "gable":
        a = math.radians(rng.uniform(18, 24))
        peak = (y0 + y1) / 2
        rise = (peak - y0) * math.tan(a)
        slope_face(mesh, [(x0, y0, top), (x1, y0, top), (x1, peak, top + rise), (x0, peak, top + rise)], X, cover)
        slope_face(mesh, [(x1, y1, top), (x0, y1, top), (x0, peak, top + rise), (x1, peak, top + rise)], X, cover)
        mesh.box((0, peak, top + rise + 0.04), (x1 - x0 + 0.04, 0.3, 0.08), ridge, skip=("bottom",))
        fill_ends(mesh, plan, lambda y: top + (min(y - y0, y1 - y)) * math.tan(a), [peak], s["walls"])
        plan.roof_shape = ("gable", rise)
        return top + rise + 0.08
    elif roof == "shed":
        a = math.radians(rng.uniform(9, 14))
        rise = (y1 - y0) * math.tan(a)
        slope_face(mesh, [(x1, y1, top), (x0, y1, top), (x0, y0, top + rise), (x1, y0, top + rise)], X, cover)
        height_at = lambda y: top + (y1 - y) * math.tan(a)
        fill_ends(mesh, plan, height_at, [], s["walls"])
        for y, z in ((plan.front + 0.1, height_at(plan.front)), (plan.back - 0.1, height_at(plan.back))):
            mesh.box((0, y, (top + z) / 2), (plan.wall_w, 0.2, max(z - top, 0.01)), s["walls"], skip=("bottom",))
        plan.roof_shape = ("shed", rise)
        return top + rise + 0.06
    elif roof == "hip":
        a = math.radians(rng.uniform(20, 26))
        sx, sy = (x1 - x0) / 2, (y1 - y0) / 2
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        half = min(sx, sy)
        rise = half * math.tan(a)
        t = [Vector((x0, y0, top)), Vector((x1, y0, top)), Vector((x1, y1, top)), Vector((x0, y1, top))]
        b = [p - Z * 0.12 for p in t]
        mesh.face([b[0], b[3], b[2], b[1]], ridge)  # underneath
        for i in range(4):  # the eave's edge (fascia)
            j = (i + 1) % 4
            mesh.face([b[i], b[j], t[j], t[i]], ridge if cover != "ZINC_LIGHT" else "ZINC_DARK")
        if sx >= sy:  # the ridge runs along x
            r0, r1 = Vector((cx - (sx - half), cy, top + rise)), Vector((cx + (sx - half), cy, top + rise))
            slopes = [([t[0], t[1], r1, r0], X), ([t[1], t[2], r1], Y), ([t[2], t[3], r0, r1], X), ([t[3], t[0], r0], Y)]
        else:  # along y
            r0, r1 = Vector((cx, cy - (sy - half), top + rise)), Vector((cx, cy + (sy - half), top + rise))
            slopes = [([t[0], t[1], r0], X), ([t[1], t[2], r1, r0], Y), ([t[2], t[3], r1], X), ([t[3], t[0], r0, r1], Y)]
        colors, _ = roof_colors(cover)
        for polygon, across in slopes:
            polygon = [p for i, p in enumerate(polygon) if i == 0 or (p - polygon[i - 1]).length > 1e-6]
            if colors[0] != colors[1]:
                mesh.striped(polygon, across, colors, ZINC_STRIPE)
            else:
                mesh.face(polygon, colors[0])
        plan.roof_shape = ("hip", rise)
        return top + rise
    else:  # flat: a concrete slab with a low wall round its edge, and polytanks
        slab, wall_h, wall_t = 0.2, 0.6, 0.15
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        mesh.box((cx, cy, top + slab / 2), (x1 - x0, y1 - y0, slab), "CONCRETE", skip=("bottom",))
        z = top + slab + wall_h / 2
        for center, size in (((cx, y0 + wall_t / 2, z), (x1 - x0, wall_t, wall_h)),
                             ((cx, y1 - wall_t / 2, z), (x1 - x0, wall_t, wall_h)),
                             ((x0 + wall_t / 2, cy, z), (wall_t, y1 - y0 - 2 * wall_t, wall_h)),
                             ((x1 - wall_t / 2, cy, z), (wall_t, y1 - y0 - 2 * wall_t, wall_h))):
            mesh.box(center, size, s["walls"], skip=("bottom",))
        high = top + slab + wall_h
        if s.get("polytank"):
            tanks = 2 if plan.kind == "block" and x1 - x0 > 10 else 1
            for k in range(tanks):
                tank = Vector((x1 - 1.4 - k * 1.7, y1 - 1.4, top + slab))
                mesh.cylinder(tank, 0.6, 1.3, "DARK_BROWN")
                mesh.cylinder(tank + Z * 1.3, 0.25, 0.08, "DARK_BROWN", sides=8)
            high = top + slab + 1.38
        plan.roof_shape = ("flat", slab + wall_h)
        return high


def build_house(house, palette):
    """One house, in its own coordinates (its middle at 0, 0, its front facing -Y)."""
    plan = Plan(house)
    s = plan.s
    rng = random.Random(s["seed"])
    mesh = Mesh(palette)
    hw, hd = plan.W / 2, plan.D / 2

    # The base: a raised plinth (also the veranda's floor), and steps up to the front.
    plinth_color = "PLINTH_DARK" if s["walls"] == "WALL_MUD" else "CONCRETE"
    mesh.box((0, (plan.plinth_front + hd) / 2, plan.plinth / 2), (plan.W, hd - plan.plinth_front, plan.plinth),
             plinth_color, skip=("bottom",))
    for k in range(plan.steps):
        h = plan.plinth * (plan.steps - k) / (plan.steps + 1)
        mesh.box((0, plan.plinth_front - STEP_DEPTH * (k + 0.5), h / 2),
                 (min(1.7, plan.wall_w * 0.6), STEP_DEPTH, h), plinth_color, skip=("bottom",))

    # The walls, the dark band along their bottom, and ledges between floors.
    cy = (plan.front + plan.back) / 2
    walls_tall = plan.floors * plan.wall_height
    mesh.box((0, cy, plan.plinth + walls_tall / 2), (plan.wall_w, plan.wall_d, walls_tall), s["walls"],
             skip=("bottom", "top"))
    if s.get("band"):
        mesh.box((0, cy, plan.plinth + BAND_HEIGHT / 2), (plan.wall_w + 0.03, plan.wall_d + 0.03, BAND_HEIGHT),
                 "WALL_BAND", skip=("bottom", "top"))
    for floor in range(1, plan.floors):
        mesh.box((0, cy, plan.plinth + floor * plan.wall_height), (plan.wall_w + 0.12, plan.wall_d + 0.12, 0.14),
                 "PLINTH_LIGHT", skip=("bottom",))

    # Doors on the front; windows on the walls the camera sees.
    facades = plan.facades(house["rect"]["angle"])
    front = facades["front"][0]
    doors = []
    if plan.kind == "stores":
        count = max(1, int(plan.wall_w // 3.4))
        doors = [(-plan.wall_w / 2 + plan.wall_w * (i + 0.5) / count, "open" if rng.random() < 0.6 else "single", 1.2)
                 for i in range(count)]
    elif s["door"] == "hatch":
        doors = [(0.0, "hatch", None)]
    else:
        room = max(0.0, plan.wall_w / 2 - 1.3)
        doors = [(round(rng.uniform(-room, room) * 0.5, 2) if plan.wall_w > 6 else 0.0, s["door"], None)]
    for u, kind, width in doors:
        build_door(mesh, front, u, plan.plinth, kind, width)
    item = WINDOW + (2 * 0.45 + 0.14 if s.get("shutters") else 0.0)
    if plan.kind not in ("kiosk", "stores"):
        for name, (facade, seen) in facades.items():
            if not seen:
                continue
            per_floor = int(max(0.0, facade.length - 1.2) // 2.6)
            for floor in range(plan.floors):
                z = plan.plinth + floor * plan.wall_height + 1.45
                clear = 0.0
                if name == "front" and floor == 0:
                    if plan.kind == "shed":
                        continue
                    clear = abs(doors[0][0]) + (0.7 if s["door"] == "double" else 0.475) + 0.45
                for u in slots(facade.length, per_floor, item, clear):
                    if name == "front" and floor == 0 and abs(u - doors[0][0]) < item / 2 + 0.8:
                        continue
                    build_window(mesh, facade, u, z, s.get("shutters", False))
    if plan.kind == "stores" and plan.floors > 1:
        for name, (facade, seen) in facades.items():
            if seen:
                for u in slots(facade.length, int(facade.length // 3.0), WINDOW):
                    build_window(mesh, facade, u, plan.plinth + plan.wall_height + 1.45, False)

    # A veranda: posts along the front of the plinth holding up the roof.
    if plan.veranda > 0:
        post_y = plan.front - plan.veranda + 0.15
        count = max(2, int(plan.wall_w // 3.4) + 1)
        for i in range(count):
            x = -plan.wall_w / 2 + 0.12 + (plan.wall_w - 0.24) * i / (count - 1)
            mesh.box((x, post_y, (plan.plinth + plan.top) / 2), (0.14, 0.14, plan.top - plan.plinth), "WOOD_LIGHT",
                     skip=("bottom", "top"))
        mesh.box((0, post_y, plan.top - 0.08), (plan.wall_w, 0.16, 0.16), "WOOD_DARK", skip=("top",))

    plan.peak = build_roof(mesh, plan, rng)
    return mesh, plan


HAZE = ("PLINTH_LIGHT", 0.25)  # far away, colors go a quarter of the way toward harmattan dust
INSET = 0.02  # the far-away version is this much smaller all round


def hazy(palette, name):
    """A palette color, hazed for the far-away version of a house: its name in
    the returned palette is `name` + "_FAR"."""
    key = name + "_FAR"
    if key not in palette:
        haze, amount = palette[HAZE[0]], HAZE[1]
        palette[key] = tuple(c + (h - c) * amount for c, h in zip(palette[name], haze))
    return key


def build_far(plan, palette):
    """The far-away version of a house: the same size and roof, but only its
    walls (on their plinth) and its roof, in plain hazed colors. No windows,
    doors, stripes or polytanks, so it's about a tenth of the triangles. The
    game shows it when the house is far from where the camera looks."""
    s = plan.s
    mesh = Mesh(palette)
    walls, (x0, x1, y0, y1), top = hazy(palette, s["walls"]), plan.eaves, plan.top
    hd = plan.D / 2
    plinth = hazy(palette, "PLINTH_DARK" if s["walls"] == "WALL_MUD" else "CONCRETE")
    # Each box is INSET smaller than the close-up house's, so while one fades into
    # the other, their faces never lie in the same place (they'd flicker).
    mesh.box((0, (plan.plinth_front + hd) / 2, plan.plinth / 2 - INSET / 2),
             (plan.W - 2 * INSET, hd - plan.plinth_front - 2 * INSET, plan.plinth - INSET), plinth, skip=("bottom",))
    cy = (plan.front + plan.back) / 2
    mesh.box((0, cy, (plan.plinth + top) / 2), (plan.wall_w - 2 * INSET, plan.wall_d - 2 * INSET, top - plan.plinth),
             walls, skip=("bottom", "top"))
    colors, _ = roof_colors(s["cover"])
    cover = hazy(palette, colors[1] if colors[0] == "ZINC_LIGHT" else colors[0])  # zinc: its darker stripe
    shape, rise = plan.roof_shape
    if shape == "flat":
        mesh.box(((x0 + x1) / 2, (y0 + y1) / 2, top + (rise - INSET) / 2),
                 (x1 - x0 - 2 * INSET, y1 - y0 - 2 * INSET, rise - INSET), walls, skip=("bottom",))
        z = top + rise - INSET + 0.002  # the roof's concrete floor, inside its low wall
        mesh.face([(x0 + 0.15, y0 + 0.15, z), (x1 - 0.15, y0 + 0.15, z), (x1 - 0.15, y1 - 0.15, z),
                   (x0 + 0.15, y1 - 0.15, z)], hazy(palette, "CONCRETE"))
        return mesh
    under = hazy(palette, "ZINC_DARK")
    t = [Vector((x0, y0, top)), Vector((x1, y0, top)), Vector((x1, y1, top)), Vector((x0, y1, top))]
    mesh.face([t[0], t[3], t[2], t[1]], under)  # underneath the eaves
    if shape == "gable":
        peak = (y0 + y1) / 2
        r0, r1 = Vector((x0, peak, top + rise)), Vector((x1, peak, top + rise))
        mesh.face([t[0], t[1], r1, r0], cover)
        mesh.face([t[2], t[3], r0, r1], cover)
        mesh.face([t[1], t[2], r1], walls)  # the gable ends
        mesh.face([t[3], t[0], r0], walls)
    elif shape == "shed":
        h0, h1 = Vector((x0, y0, top + rise)), Vector((x1, y0, top + rise))
        mesh.face([t[2], t[3], h0, h1], cover)  # high at the front, low at the back
        mesh.face([t[0], t[1], h1, h0], walls)
        mesh.face([t[1], t[2], h1], walls)
        mesh.face([t[3], t[0], h0], walls)
    else:  # hip
        sx, sy = (x1 - x0) / 2, (y1 - y0) / 2
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        half = min(sx, sy)
        if sx >= sy:
            r0, r1 = Vector((cx - (sx - half), cy, top + rise)), Vector((cx + (sx - half), cy, top + rise))
            slopes = [[t[0], t[1], r1, r0], [t[1], t[2], r1], [t[2], t[3], r0, r1], [t[3], t[0], r0]]
        else:
            r0, r1 = Vector((cx, cy - (sy - half), top + rise)), Vector((cx, cy + (sy - half), top + rise))
            slopes = [[t[0], t[1], r0], [t[1], t[2], r1, r0], [t[2], t[3], r1], [t[3], t[0], r0, r1]]
        for polygon in slopes:
            mesh.face([p for i, p in enumerate(polygon) if i == 0 or (p - polygon[i - 1]).length > 1e-6], cover)
    return mesh


# ---------------------------------------------------------------------------
# Trees
# ---------------------------------------------------------------------------


def blob(mesh, center, radius, color, squash=0.75, segments=8, rings=4):
    """A low, round clump of leaves."""
    center = Vector(center)
    ring_points = []
    for k in range(1, rings):
        a = math.pi * k / rings
        ring_points.append([center + Vector((math.sin(a) * math.cos(2 * math.pi * i / segments) * radius,
                                             math.sin(a) * math.sin(2 * math.pi * i / segments) * radius,
                                             math.cos(a) * radius * squash)) for i in range(segments)])
    top, bottom = center + Z * radius * squash, center - Z * radius * squash
    for i in range(segments):
        j = (i + 1) % segments
        mesh.face([top, ring_points[0][i], ring_points[0][j]], color)
        for k in range(len(ring_points) - 1):
            a, b = ring_points[k], ring_points[k + 1]
            mesh.face([a[i], b[i], b[j], a[j]], color)
        mesh.face([bottom, ring_points[-1][j], ring_points[-1][i]], color)


def build_tree(kind, palette):
    """One tree of each kind, 1 m across its canopy and 1 m up its trunk: each
    tree on the map is one of these, stretched to its size."""
    mesh = Mesh(palette)
    if kind == "palm":
        # A tall, thin, leaning trunk and a crown of drooping fronds (sized by its trunk).
        height, lean = 1.0, 0.08
        for k in range(5):
            z0, z1 = height * k / 5, height * (k + 1) / 5
            mesh.cylinder(Vector((lean * (k / 5) ** 2, 0, z0)), 0.035 - 0.004 * k, z1 - z0 + 0.01, "WOOD_LIGHT", sides=6)
        crown = Vector((lean, 0, height))
        for i in range(7):
            a = 2 * math.pi * i / 7
            out = Vector((math.cos(a), math.sin(a), 0))
            side = Vector((-math.sin(a), math.cos(a), 0)) * 0.05
            mid = crown + out * 0.18 + Z * 0.03
            tip = crown + out * 0.34 - Z * 0.12
            mesh.face([crown - side * 0.4, mid - side, mid + side, crown + side * 0.4], "PALM_GREEN")
            mesh.face([mid - side, tip, mid + side], "PALM_GREEN")
            mesh.face([crown + side * 0.4, mid + side, mid - side, crown - side * 0.4], "BAR_GREEN")  # the underside
            mesh.face([mid + side, tip, mid - side], "BAR_GREEN")
        return mesh
    # A shade tree, like the game's ShadeTree: a trunk and a wide, round canopy of clumps.
    mesh.cylinder(Vector((0, 0, 0)), 0.11, 1.25, "WOOD_DARK", sides=6)
    top = 1.0 + 0.2
    clumps = [((0, 0, 0), 0.42, "PALM_GREEN"), ((0.3, 0.12, -0.06), 0.27, "BAR_GREEN"),
              ((-0.3, -0.1, -0.05), 0.28, "BAR_GREEN"), ((-0.1, 0.3, -0.07), 0.25, "PALM_GREEN")]
    if kind == "neem":
        clumps = [((0, 0, 0), 0.4, "BAR_GREEN"), ((0.22, -0.18, 0.1), 0.26, "PALM_GREEN"),
                  ((-0.25, 0.12, 0.08), 0.26, "BAR_GREEN")]
    for offset, radius, color in clumps:
        blob(mesh, Vector((0, 0, top)) + Vector(offset) * 2.0, radius * 2.0, color)
    return mesh


def place_trees(data, palette, material, collection):
    """Every tree is a copy of one of three meshes (in Godot, a MultiMesh: one
    tree drawn in many places at once)."""
    meshes = {}
    for t in data["trees"]:
        if t["kind"] not in meshes:
            m = build_tree(t["kind"], palette)
            meshes[t["kind"]] = (m.to_object(f"tree_{t['kind']}", material, collection), m.triangles())
        source, _ = meshes[t["kind"]]
        obj = bpy.data.objects.new(f"tree_{t['kind']}_{len(collection.objects)}", source.data)
        collection.objects.link(obj)
        obj.location = (t["x"], t["y"], 0.0)
        obj.rotation_euler = (0.0, 0.0, t["turn"])
        if t["kind"] == "palm":
            obj.scale = (t["trunk"], t["trunk"], t["trunk"])
        else:  # canopy radius across, trunk height up
            obj.scale = (t["canopy"], t["canopy"], t["trunk"])
    for source, _ in meshes.values():  # the originals were only for copying
        source.hide_render = True
        source.location = (0, 0, -100)
    return {kind: tris for kind, (_, tris) in meshes.items()}


# ---------------------------------------------------------------------------
# Roads and ground
# ---------------------------------------------------------------------------


def road_strip(mesh, a, b, half, z, color):
    d = (b - a)
    if d.length < 1e-6:
        return
    left = Vector((-d.y, d.x, 0)).normalized() * half
    lift = Z * z
    mesh.face([a - left + lift, b - left + lift, b + left + lift, a + left + lift], color)


def road_cap(mesh, p, half, z, color, sides=12):
    mesh.face([p + Vector((math.cos(2 * math.pi * i / sides) * half, math.sin(2 * math.pi * i / sides) * half, z))
               for i in range(sides)], color)


def build_roads(data, palette, tile, material, collection):
    """The roads, cut into one mesh per tile: the gutters, then the sidewalks,
    then the road itself (each a few millimetres higher, so where roads meet,
    the road covers the gutters), and dashes down the middle of the main roads."""
    tiles = {}

    def mesh_at(p):
        key = (math.floor((p.x + tile / 2) / tile), math.floor((p.y + tile / 2) / tile))
        if key not in tiles:
            tiles[key] = Mesh(palette)
        return tiles[key]

    for road in data["roads"]:
        points = [Vector((x, y, 0.0)) for x, y in road["points"]]
        cut = [points[0]]
        for a, b in zip(points, points[1:]):
            pieces = max(1, math.ceil((b - a).length / PIECE))
            cut += [a.lerp(b, (k + 1) / pieces) for k in range(pieces)]
        half = road["width"] / 2
        layers = []
        if road["gutter"] > 0:
            layers.append((half + road["sidewalk"] + road["gutter"], GUTTER_Z, "GUTTER"))
        if road["sidewalk"] > 0:
            layers.append((half + road["sidewalk"], SIDEWALK_Z, "CONCRETE"))
        layers.append((half, SURFACE_Z + 0.001 * RANK.get(road["class"], 0), road["surface"]))
        for width, z, color in layers:
            for a, b in zip(cut, cut[1:]):
                road_strip(mesh_at((a + b) / 2), a, b, width, z, color)
            for p in cut[1:-1] + [cut[0], cut[-1]]:
                road_cap(mesh_at(p), p, width, z, color)
        if road["class"] in MARKED:
            walked = 0.0
            for a, b in zip(cut, cut[1:]):
                length = (b - a).length
                d = (b - a) / max(length, 1e-6)
                t = 0.0
                while t < length:
                    phase = (walked + t) % (DASH + GAP)
                    if phase < DASH:
                        end = min(length, t + DASH - phase)
                        road_strip(mesh_at(a + d * (t + end) / 2), a + d * t, a + d * end, LINE / 2,
                                   MARKING_Z + 0.001 * RANK["secondary"], "ROAD_MARKING")
                        t = end
                    else:
                        t += DASH + GAP - phase
                walked += length
    objects = []
    for (i, j), mesh in sorted(tiles.items()):
        objects.append((mesh.to_object(f"roads_{i}_{j}", material, collection), mesh.triangles()))
    return objects


def build_ground(data, palette, material, collection):
    build = data["walkable"] + data["margin"] + data["tile"] / 2
    mesh = Mesh(palette)
    mesh.face([(-build, -build, 0), (build, -build, 0), (build, build, 0), (-build, build, 0)], "LATERITE")
    far = build * 4
    mesh.face([(-far, -far, -0.05), (far, -far, -0.05), (far, far, -0.05), (-far, far, -0.05)], "GROUND_HORIZON")
    return mesh.to_object("ground", material, collection)


# ---------------------------------------------------------------------------
# Check pictures
# ---------------------------------------------------------------------------


def render(config, data, palette, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.eevee.taa_render_samples = 32
    scene.view_settings.view_transform = "Standard"
    scene.render.image_settings.file_format = "JPEG"  # a tenth of a PNG's size, so rebuilding doesn't fill git
    scene.render.image_settings.quality = 90
    world = bpy.data.worlds.new("World")
    scene.world = world
    background = next(n for n in world.node_tree.nodes if n.bl_idname == "ShaderNodeBackground")
    background.inputs["Color"].default_value = (*(srgb_to_linear(c) for c in palette["SKY_HORIZON"]), 1.0)
    background.inputs["Strength"].default_value = 0.9
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy = 3.4
    sun.data.color = tuple(srgb_to_linear(c) for c in palette["SUN_AFTERNOON"])
    # A mid-morning sun: from the east-south-east, 48 degrees up.
    toward_sun = Vector((0.82, -0.36, 1.0)).normalized()
    sun.rotation_euler = toward_sun.to_track_quat("Z", "Y").to_euler()
    scene.collection.objects.link(sun)
    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    camera.data.type = "ORTHO"
    camera.data.clip_start, camera.data.clip_end = 0.5, 3000.0
    scene.collection.objects.link(camera)
    scene.camera = camera
    pictures = []
    for name, shot in config["cameras"].items():
        target = Vector((shot["x"], shot["y"], 0.0))
        if shot["size"] <= 0:  # the whole area, from straight above
            scene.render.resolution_x = scene.render.resolution_y = 1600
            camera.data.ortho_scale = 2 * (data["walkable"] + data["margin"]) + 10
            camera.location = target + Z * 400
            camera.rotation_euler = (0.0, 0.0, 0.0)
        else:  # the game's view: the camera's size is how many metres fit the screen's height
            scene.render.resolution_x, scene.render.resolution_y = 1600, 900
            camera.data.ortho_scale = shot["size"] * 1600 / 900
            camera.location = target + CAMERA_DIRECTION * 300
            camera.rotation_euler = (target - camera.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(out_dir / f"{name}.jpg")
        bpy.ops.render.render(write_still=True)
        pictures.append(scene.render.filepath)
    return pictures


# ---------------------------------------------------------------------------


def town_data(config, data, built):
    """What the game needs to know about the town, in Godot's coordinates (x is
    +X, y is -Z, and a turn is around +Y): each house's solid box and the box
    its roof fills (for the see-through check), the trees, the roads and the
    game's places. Boxes are [centre x, y, z, size x, y, z] in the house's own
    coordinates, where its front faces +Z."""
    houses = []
    for house, plan in built:
        r = house["rect"]
        front = plan.plinth_front - plan.steps * STEP_DEPTH  # the front of its steps (Blender's local y)
        hd = plan.D / 2
        x0, x1, y0, y1 = plan.eaves
        houses.append({
            "id": house["id"], "zone": house["zone"], "kind": plan.kind, "floors": plan.floors,
            "x": round(r["x"], 3), "z": round(-r["y"], 3), "turn": round(r["angle"], 4),
            "body": [0.0, round(plan.top / 2, 3), round(-(front + hd) / 2, 3),
                     round(plan.W, 3), round(plan.top, 3), round(hd - front, 3)],
            "roof": [round((x0 + x1) / 2, 3), round((plan.top + plan.peak) / 2, 3), round(-(y0 + y1) / 2, 3),
                     round(x1 - x0, 3), round(plan.peak - plan.top, 3), round(y1 - y0, 3)],
        })
    trees = [{"kind": t["kind"], "x": t["x"], "z": round(-t["y"], 3), "turn": t["turn"],
              "scale": [t["trunk"]] * 3 if t["kind"] == "palm" else [t["canopy"], t["trunk"], t["canopy"]]}
             for t in data["trees"]]
    roads = [{"id": r["id"], "class": r["class"], "width": r["width"],
              "reach": round(r["width"] / 2 + r["sidewalk"] + r["gutter"], 3),
              "points": [[x, round(-y, 3)] for x, y in r["points"]]} for r in data["roads"]]
    places = {name: {"what": p["what"], "x": p["x"], "z": round(-p["y"], 3), "facing": p["facing"],
                     "turn": round(math.radians(180.0 - p["facing"]), 4)}
              for name, p in data.get("places", {}).items()}
    return {
        "about": "Made by blender/scripts/build_map.py from " + config["data"] + ", with " + config["glb"] + ". Don't "
                 "edit it by hand. Godot's coordinates: metres from " + data["anchor"]["name"] + ", x is +X (east), "
                 "z is +Z (south), and turns are around +Y, in radians.",
        "credit": data["credit"], "name": data["name"], "anchor": data["anchor"]["name"],
        "walkable": data["walkable"], "margin": data["margin"], "tile": data["tile"],
        "houses": houses, "trees": trees, "roads": roads, "places": places, "landmarks": data["landmarks"],
    }


def export_glb(path, objects):
    """Saves `objects` as one .glb file for Godot: each house in two pieces
    (house_<id> and far_<id>), the roads (roads_<i>_<j>), and one tree of each
    kind (tree_<kind>), which the game copies to every tree's spot."""
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=True, export_apply=True,
                              export_animations=False, export_materials="EXPORT", export_vertex_color="MATERIAL",
                              export_cameras=False, export_lights=False)
    bpy.ops.object.select_all(action="DESELECT")


def main():
    config_path = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    root = config_path.parents[2]  # the repo root (kayayo/)
    config = json.loads(config_path.read_text())
    data = json.loads((root / config["data"]).read_text())
    palette = read_palette(root / "gold-coast/art/palette/palette.gd")
    started = time.time()

    bpy.ops.wm.read_factory_settings(use_empty=True)
    material = vertex_color_material()
    scene = bpy.context.scene
    town = bpy.data.collections.new("town")
    scene.collection.children.link(town)
    tile = data["tile"]
    collections = {}

    def collection_for(i, j):
        if (i, j) not in collections:
            c = bpy.data.collections.new(f"tile_{i}_{j}")
            town.children.link(c)
            collections[(i, j)] = c
        return collections[(i, j)]

    build_ground(data, palette, material, town)
    totals, far_totals, kinds, problems, built, exported = 0, 0, {}, [], [], []
    for house in data["buildings"]:
        mesh, plan = build_house(house, palette)
        if plan.wall_w < 1.0 or plan.wall_d < 1.0:
            problems.append(f"house {house['id']} is too small to build ({plan.wall_w:.1f} x {plan.wall_d:.1f} m)")
            continue
        i, j = house["tile"]
        r = house["rect"]
        far_mesh = build_far(plan, palette)
        for piece, name in ((mesh, "house"), (far_mesh, "far")):
            obj = piece.to_object(f"{name}_{house['id']}", material, collection_for(i, j))
            obj.location = (r["x"], r["y"], 0.0)
            obj.rotation_euler = (0.0, 0.0, r["angle"])
            obj.hide_render = name == "far"  # the check pictures show the houses close up
            exported.append(obj)
        built.append((house, plan))
        tris = mesh.triangles()
        totals += tris
        far_totals += far_mesh.triangles()
        k = kinds.setdefault(house["style"]["kind"], [0, 0, 0])
        k[0] += 1
        k[1] += tris
        k[2] = max(k[2], tris)
    road_objects = build_roads(data, palette, tile, material, town)
    road_tris = sum(t for _, t in road_objects)
    exported += [obj for obj, _ in road_objects]
    forest = bpy.data.collections.new("trees")
    town.children.link(forest)
    tree_tris = place_trees(data, palette, material, forest)

    print(f"MAP built {len(built)} houses in {len(collections)} tiles, "
          f"and {len(road_objects)} road pieces, in {time.time() - started:.1f} s")
    for kind, (count, tris, most) in sorted(kinds.items()):
        print(f"MAP   {kind:7s} {count:4d}, {tris / count:5.0f} triangles each on average (most {most})")
    print(f"MAP triangles: houses {totals:,} close up and {far_totals:,} far away ({far_totals / max(totals, 1):.0%}), "
          f"roads {road_tris:,}; {len(data['trees'])} trees, from one mesh per kind ({tree_tris})")
    for p in problems:
        print("MAP PROBLEM", p)

    pictures = render(config, data, palette, root / config["renders"])
    print("MAP pictures:", ", ".join(Path(p).name for p in pictures))
    blend = root / config["blend"]
    bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
    print(f"MAP saved {blend.relative_to(root)} ({blend.stat().st_size // 1024} KB) in {time.time() - started:.1f} s")

    # For the game: the town as a .glb, and what the game needs to know about it.
    prototypes = [obj for obj in forest.objects if obj.name in (f"tree_{k}" for k in tree_tris)]
    for obj in prototypes:
        obj.location = (0.0, 0.0, 0.0)
    glb = root / config["glb"]
    export_glb(glb, exported + prototypes)
    town_file = root / config["town"]
    town_file.write_text(json.dumps(town_data(config, data, built), indent=1, ensure_ascii=False) + "\n")
    print(f"MAP for the game: {glb.relative_to(root)} ({glb.stat().st_size // 1024} KB) and "
          f"{town_file.relative_to(root)} ({town_file.stat().st_size // 1024} KB)")
    if problems:
        sys.exit(1)


main()
