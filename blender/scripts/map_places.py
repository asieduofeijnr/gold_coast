"""Puts the game's own places onto their plots on the map, in the game's main
scene (gold-coast/scenes/main/main.tscn): the third step, after map_prepare.py
(which picks the plots) and build_map.py (which builds the town).

Each place is moved as a whole: its building, and everything that goes with it
(the people there, its signs, the spot where loads go, the door townspeople come
out of). Its anchor (usually its building) goes onto the plot, and every other
part keeps where it stood next to the anchor. Moving one again (after changing
its plot in the area's settings) is the same command: it reads where the anchor
is now. The other spots (the street lamps, a goat, where townspeople walk in)
are set the same way, and the new game starts at her home's door.

It changes nothing else in the scene, so the editor still opens it as before.
(If the scene is open in the editor, choose Reload when it asks.)

Run from the repo root (kayayo/), after map_prepare.py:

    /Users/nanaasiedu-ofeijnr/env/apple_base/bin/python -I blender/scripts/map_places.py \\
        blender/map/community11.json
"""

import json
import math
import re
import sys
from pathlib import Path

SCENE = "gold-coast/scenes/main/main.tscn"

# Each place in the area's settings: the scene's node that goes on the plot (its
# anchor), and the nodes that go with it. A node is named by its path, as in
# get_node(). Every anchor's local +Z points the way its "facing" says.
GROUPS = {
    "home": ("Buildings/CompoundHouse", ["Home", "DeliverySpots/ToCompoundHouse", "TownLife/Doors/CompoundDoor",
                                         "Animals/Chicken", "Animals/Chicken2", "Animals/Chicken3", "Animals/Chicken4"]),
    "apartment_block": ("Buildings/ApartmentBlock", ["DeliverySpots/ToApartmentBlock", "TownLife/Doors/ApartmentDoor",
                                                     "RemoveByOrder"]),
    "provisions_store": ("Buildings/ProvisionsStore", ["StoreSign", "DeliverySpots/ToProvisionsStore",
                                                       "TownLife/Doors/StoreDoor"]),
    "momo_kiosk": ("Buildings/MobileMoneyKiosk", ["MomoKiosk", "KioskSign", "DeliverySpots/ToMomoKiosk"]),
    "college": ("Buildings/TrainingCollege", ["College", "DeliverySpots/ToCollege", "TownLife/Doors/CollegeDoor"]),
    "billboard": ("Billboard", []),
    "station": ("TrotroStationEast", ["DeliverySpots/ToTrotroStation"]),
    "west_stop": ("TrotroStationWest", []),
    "market": ("Market", []),
    "chop_bar": ("Buildings/ChopBar", ["ChopBarShop", "ChopBarSign", "DeliverySpots/ToChopBar"]),
    "school": ("Buildings/BasicSchool", ["School", "DeliverySpots/ToSchool", "TownLife/Doors/SchoolGate",
                                         "TownLife/AmpeSpot", "StreetFootball", "Animals/Goat", "Animals/BabyGoat"]),
}
# The other spots in the settings, and their nodes.
SPOTS = {"power_line": "PowerLine", "power_line_west": "PowerLineWest", "goat": "Animals/Goat2"}
EDGES = "TownLife/Edges"
# A new game starts just outside her home's door (Home's Door marker), facing out.
HOME, DOOR, STEP_OUT = "Home", (0.0, 0.0, 5.25), 0.6
PLAYER = "Player"


# --- Transforms: a 3 x 3 basis (row by row, as .tscn files write them) and an origin.

def turned(angle):
    """A turn of `angle` radians around +Y."""
    c, s = math.cos(angle), math.sin(angle)
    return [[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]]


def multiply(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def apply(m, v):
    return [sum(m[i][k] * v[k] for k in range(3)) for i in range(3)]


def transpose(m):
    return [list(row) for row in zip(*m)]


def compose(outer, inner):
    """`inner` placed by `outer` (both (basis, origin))."""
    (b1, o1), (b2, o2) = outer, inner
    return multiply(b1, b2), [a + b for a, b in zip(apply(b1, o2), o1)]


def plot_transform(x, y, facing):
    """Where an anchor goes: on the ground at map spot x, y (Godot's x, -y),
    with its +Z pointing at compass `facing`."""
    return turned(math.radians(180.0 - facing)), [x, 0.0, -y]


# --- Reading and writing the scene.

NODE = re.compile(r'^\[node name="([^"]+)"(?: type="[^"]*")?(?: parent="([^"]*)")?')
TRANSFORM = re.compile(r"^transform = Transform3D\(([^)]*)\)$")


def number(v):
    text = f"{v:.6g}" if abs(v) >= 1e-4 else "0"
    return "0" if text in ("-0", "0.0") else text


class Scene:
    def __init__(self, path):
        self.path = path
        self.lines = path.read_text().split("\n")
        self.nodes = {}  # node path -> index of its [node] line
        for i, line in enumerate(self.lines):
            m = NODE.match(line)
            if m:
                name, parent = m.group(1), m.group(2)
                node_path = "." if parent is None else (name if parent == "." else f"{parent}/{name}")
                self.nodes[node_path] = i

    def _transform_line(self, node_path):
        if node_path not in self.nodes:
            sys.exit(f"{SCENE} has no node {node_path}")
        i = self.nodes[node_path] + 1
        while i < len(self.lines) and self.lines[i].strip() and not self.lines[i].startswith("["):
            if TRANSFORM.match(self.lines[i]):
                return i
            i += 1
        return None

    def get(self, node_path):
        i = self._transform_line(node_path)
        if i is None:
            return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], [0.0, 0.0, 0.0]
        v = [float(n) for n in TRANSFORM.match(self.lines[i]).group(1).split(",")]
        return [v[0:3], v[3:6], v[6:9]], v[9:12]

    def set(self, node_path, transform):
        basis, origin = transform
        text = "transform = Transform3D(" + ", ".join(number(v) for v in [*basis[0], *basis[1], *basis[2], *origin]) + ")"
        i = self._transform_line(node_path)
        if i is None:  # it had none (it stood at the scene's origin): add one under its [node] line
            at = self.nodes[node_path] + 1
            self.lines.insert(at, text)
            self.nodes = {p: (j + 1 if j >= at else j) for p, j in self.nodes.items()}
        else:
            self.lines[i] = text

    def save(self):
        self.path.write_text("\n".join(self.lines))


def main(config_path):
    config_path = Path(config_path).resolve()
    root = config_path.parents[2]  # the repo root (kayayo/)
    config = json.loads(config_path.read_text())
    data = json.loads((root / config["data"]).read_text())
    scene = Scene(root / SCENE)
    report = []

    for place, (anchor, members) in GROUPS.items():
        plot = data["places"].get(place)
        if plot is None:
            sys.exit(f"place {place} has no plot: add it to the settings' places, and run map_prepare.py")
        now = scene.get(anchor)
        target = plot_transform(plot["x"], plot["y"], plot["facing"])
        if math.dist(now[1], target[1]) < 1e-3 and all(abs(a - b) < 1e-5 for r, q in zip(now[0], target[0])
                                                        for a, b in zip(r, q)):
            report.append(f"{place}: already on its plot")
            continue
        # The move that takes the anchor from where it is to its plot: done to every part.
        move_basis = multiply(target[0], transpose(now[0]))
        move = (move_basis, [t - m for t, m in zip(target[1], apply(move_basis, now[1]))])
        for node_path in [anchor] + members:
            scene.set(node_path, compose(move, scene.get(node_path)))
        moved = math.dist(now[1], target[1])
        report.append(f"{place}: {1 + len(members)} nodes, moved {moved:.1f} m, to ({plot['x']:.1f}, {plot['y']:.1f}) "
                      f"facing {plot['facing']:.0f}")

    spots = config.get("spots", {})
    for spot, node_path in SPOTS.items():
        s = spots[spot]
        scene.set(node_path, plot_transform(s["at"][0], s["at"][1], s["facing"]))
        report.append(f"{spot}: at ({s['at'][0]:.1f}, {s['at'][1]:.1f})")
    for edge, at in spots.get("edges", {}).items():
        if edge != "about":
            scene.set(f"{EDGES}/{edge}", plot_transform(at[0], at[1], 180.0))
    report.append(f"edges: {len(spots.get('edges', {})) - 1} spots where townspeople walk in")

    home = scene.get(HOME)
    door = [a + b for a, b in zip(apply(home[0], DOOR), home[1])]
    out = apply(home[0], [0.0, 0.0, 1.0])
    start = [door[0] + out[0] * STEP_OUT, 0.05, door[2] + out[2] * STEP_OUT]
    # She faces -Z, so to face out of the door she turns to point -Z along `out`.
    scene.set(PLAYER, (turned(math.atan2(-out[0], -out[2])), start))
    report.append(f"a new game starts at her door: ({start[0]:.1f}, {-start[2]:.1f})")

    scene.save()
    print(f"wrote {SCENE}")
    for line in report:
        print("  " + line)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
