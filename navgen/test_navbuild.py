"""Synthetic check for navbuild: two rooms joined by a doorway, a raised platform reached by stairs,
a ledge you can drop from, and an isolated box on top of a pillar that must NOT join the main area.

Run: py -I test_navbuild.py  (writes test_scene.obj / .objects.json and the nav outputs into ./_test/)
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "_test")


def box(x0, y0, z0, x1, y1, z1):
    """Closed axis-aligned box as 12 triangles (outward winding)."""
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1),
         (x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (2, 3, 7, 6), (1, 2, 6, 5), (0, 4, 7, 3)]
    tris = []
    for a, b, c, d in quads:
        tris += [(v[a], v[b], v[c]), (v[a], v[c], v[d])]
    return tris


def scene():
    t = []
    t += box(0, -16, 0, 2048, 0, 1024)          # floor: two 1024x1024 rooms side by side
    t += box(0, 0, -16, 2048, 256, 0)           # outer walls
    t += box(0, 0, 1024, 2048, 256, 1040)
    t += box(-16, 0, 0, 0, 256, 1024)
    t += box(2048, 0, 0, 2064, 256, 1024)
    t += box(1016, 0, 0, 1032, 256, 448)        # dividing wall with a 128-wide doorway (z 448..576)
    t += box(1016, 0, 576, 1032, 256, 1024)
    t += box(1400, 0, 100, 1900, 96, 400)       # platform 96 high in room 2
    for i in range(6):                           # stairs along -x up to the platform's west edge, 16 high x 32 deep
        x1 = 1400 - i * 32
        t += box(x1 - 32, 0, 150, x1, 96 - 16 * (i + 1), 350)
    t += box(300, 0, 300, 400, 300, 400)        # pillar 300 high with a top you cannot reach
    return t


def check_high_drops():
    """high_drops on hand-made spans: a walkway 400 up (x 0..4) over a floor; past its +x edge a wide opening, or a
    16, 32 or 48-unit gap before a wall (no way down for an adult Alien with the margin); the landing is the body's
    centre hd_radius + hd_margin past the edge, moved a cell aside where the walkway also runs on past the edge."""
    sys.path.insert(0, HERE)
    import navbuild as nb
    P = dict(nb.DEFAULTS)
    inf = float("inf")

    def spans(wall_x, arm=False):
        s = {}
        for ix in range(0, 12):
            for iz in range(0, 12):
                if ix == wall_x:
                    continue                                  # a solid wall column: nothing to stand on
                up = ix <= 4 or (arm and iz >= 6)            # arm: the walkway also goes on past x 4 from z 6
                s[(ix, iz, 0)] = (0.0, 384.0 if up else inf)   # the floor, under the walkway
                if up:
                    s[(ix, iz, 1)] = (400.0, inf)            # the walkway
        return s

    def edge_drops(s):
        out = nb.high_drops(s, P)
        return {k: v for k, v in out.items() if k[0] == 4 and k[2] == 1 and 3 <= k[1] <= 8}

    wide = edge_drops(spans(wall_x=99))
    slit = edge_drops(spans(wall_x=6))
    lands = [land for v in wide.values() for land in v.values()]
    narrow = edge_drops(spans(wall_x=7))                     # 32 units: a Predator's width, not an adult Alien's
    tight = edge_drops(spans(wall_x=8))                      # 48: the body, but no margin past the edge
    along = 4 + 0.5 + 0.5 + (P["hd_radius"] + P["hd_margin"]) / P["cs"]
    ok = bool(wide) and not slit and not narrow and not tight and all(
        l[0] == (along, k[1] + 0.5) and l[2] == (1, 0) and l[1] == 0.0 for k, v in wide.items() for l in v.values())
    # beside the arm (z 6 on) the body keeps hd_margin from it: centre at most at z 6 - 2 cells (32 units)
    armed = {k[1]: l[0] for k, v in nb.high_drops(spans(wall_x=99, arm=True), P).items()
             if k[0] == 4 and k[2] == 1 for l in v.values()}
    edge = 6 - (P["hd_radius"] + P["hd_margin"]) / P["cs"]
    ok_arm = armed.get(5) == (along, edge) and armed.get(4) == (along, edge) and armed.get(3) == (along, 3.5) and \
        6 not in armed
    print("high drops: wide opening %d, 16-unit slit %d, 32-unit gap %d, 48-unit gap %d, landings clear %s, "
          "beside an upper floor %s" % (len(wide), len(slit), len(narrow), len(tight), ok, ok_arm))
    ok = ok and ok_arm
    return ok


def check_breakables():
    """The two rooms again with no way but through a pane in the doorway: marked where players break it ('bx' line, both rooms in
    reach), a wall where its NeverDestroy is on, left to the Aliens where it is a tear door of 5000 hit points. And two floors with
    no way but down through a grate."""
    def build(name, cls, props, walls=None, pane=(1020, 0, 448, 1028, 256, 576), starts=([200, 20, 800], [1800, 20, 800])):
        walls = walls or scene_boxes()
        path = os.path.join(OUT, name + ".obj")
        with open(path, "w") as f:
            n = 1
            for group, boxes in (("world", walls), ("brush_Pane", [pane])):
                f.write(f"g {group}\n")
                for b in boxes:
                    for tri in box(*b):
                        for v in tri:
                            f.write("v %.1f %.1f %.1f\n" % v)
                        f.write("f %d %d %d\n" % (n, n + 1, n + 2))
                        n += 3
        objects = [{"class": "StartPoint", "name": f"s{i}", "pos": p, "properties": []} for i, p in enumerate(starts)]
        objects.append({"class": cls, "name": "Pane", "pos": [(pane[i] + pane[i + 3]) / 2 for i in range(3)],
                        "properties": [{"name": k, "value": v} for k, v in dict(Name="Pane", CanDamage=True, Solid=True, **props).items()]})
        models = [{"name": "Pane", "kind": "brush", "object_index": 2, "bbox_min": list(pane[:3]), "bbox_max": list(pane[3:]), "blocks": True}]
        json.dump({"objects": objects, "world_models": models}, open(os.path.join(OUT, name + ".objects.json"), "w"))
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "navbuild.py"), path, "--objects", os.path.join(OUT, name + ".objects.json"),
                            "--out", OUT, "--start-class", "StartPoint"], capture_output=True, text=True)
        if r.returncode:
            print(r.stdout[-500:], r.stderr[-800:])
            return None
        return [line.split("\t")[:2] for line in open(os.path.join(OUT, name + ".nav")) if line.startswith("bx ")]
    glass = build("test_glass", "TranslucentWorldModel", dict(HitPoints=25.0, NeverDestroy=False))
    stone = build("test_stone", "TranslucentWorldModel", dict(HitPoints=25.0, NeverDestroy=True))
    tear = build("test_tear", "AlienTearDoor", dict(HitPoints=5000.0, NeverDestroy=False, ActivateTrigger=False))
    floors = [(0, -272, 0, 1024, -256, 1024), (0, -256, -16, 1024, 256, 0), (0, -256, 1024, 1024, 256, 1040), (-16, -256, 0, 0, 256, 1024),
              (1024, -256, 0, 1040, 256, 1024), (0, -16, 0, 440, 0, 1024), (584, -16, 0, 1024, 0, 1024), (440, -16, 0, 584, 0, 440),
              (440, -16, 584, 584, 0, 1024), (0, 256, 0, 1024, 272, 1024)]
    grate = build("test_grate", "TranslucentWorldModel", dict(HitPoints=100.0, NeverDestroy=False), floors, (440, -8, 440, 584, 0, 584),
                  ([200, 20, 800], [800, -230, 200]))
    ok = ["bx all", "Pane"] in (grate or []) and all(b in (["bx all", "Pane"], ["bx open", "Pane"]) for b in grate) and bool(glass) and all(b == ["bx all", "Pane"] for b in glass) and stone == [] and bool(tear) and all(b == ["bx aliens", "Pane"] for b in tear)
    print(f"breakables: pane {len(glass or [])} links, grate in a floor {len(grate or [])}, NeverDestroy {len(stone or [])}, tear door {len(tear or [])}: {ok}")
    return ok


def scene_boxes():
    return [(0, -16, 0, 2048, 0, 1024), (0, 0, -16, 2048, 256, 0), (0, 0, 1024, 2048, 256, 1040), (-16, 0, 0, 0, 256, 1024),
            (2048, 0, 0, 2064, 256, 1024), (1016, 0, 0, 1032, 256, 448), (1016, 0, 576, 1032, 256, 1024),
            (0, 256, 0, 2048, 272, 1024)]   # (a ceiling: no way over the wall)


def low_scene():
    """Two rooms joined only by a duct 64 high and 64 wide; a nook 80 high with an item; a slab 100 over the floor (a
    table: a way through that saves nothing)."""
    t = box(0, -16, 0, 2048, 0, 1024)
    t += box(0, 0, -16, 2048, 256, 0) + box(0, 0, 1024, 2048, 256, 1040)
    t += box(-16, 0, 0, 0, 256, 1024) + box(2048, 0, 0, 2064, 256, 1024)
    t += box(864, 0, 0, 1184, 256, 480) + box(864, 0, 544, 1184, 256, 1024)   # 320 of wall, the duct at z 480..544
    t += box(864, 64, 480, 1184, 256, 544)
    t += box(1600, 0, 0, 1632, 256, 192) + box(1632, 80, 0, 2048, 256, 192)    # the nook: x 1632 on, z 0..192
    t += box(200, 100, 700, 456, 116, 900)                                     # the table
    return [(a, c, b) for a, b, c in t]   # normals out of the solid, as dump_world writes them: the duct keeps its width


def check_low_ways():
    """The duct and the nook are 'ln' / 'lw' lines, the table is not; without them the rest of the file is the same."""
    obj, jpath = os.path.join(OUT, "test_low.obj"), os.path.join(OUT, "test_low.objects.json")
    with open(obj, "w") as f:
        f.write("o main\n")
        for i, tri in enumerate(low_scene()):
            for v in tri:
                f.write("v %.1f %.1f %.1f\n" % v)
            f.write("f %d %d %d\n" % (3 * i + 1, 3 * i + 2, 3 * i + 3))
    json.dump([{"class": "StartPoint", "pos": [200, 20, 300]}, {"class": "StartPoint", "pos": [1400, 20, 800]},
               {"class": "PickupObject", "pos": [1980, 20, 60]}], open(jpath, "w"))
    files = []
    for low in ("1", "0"):
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "navbuild.py"), obj, "--objects", jpath, "--out", OUT,
                            "--start-prop", ""] + (["--add-fix", "low"] if low == "1" else ["--fix", "relay,startopen,slit,hurt,gap,stair,narrow,leaf,fit"]), capture_output=True, text=True)
        if r.returncode:
            print(r.stdout, r.stderr)
            return False
        lines = open(os.path.join(OUT, "test_low.nav")).read().splitlines()
        pairs = [x for x in r.stdout.splitlines() if "pairs without a route" in x][0]
        files.append((lines, pairs))
    ways = [x.split() for x in files[0][0] if x.startswith("lw ")]
    at = {f[1]: tuple(map(float, f[2:6])) for f in (x.split() for x in files[0][0]) if f and f[0] == "ln"}
    duct = [v for v in at.values() if 864 <= v[0] <= 1184 and 480 <= v[2] <= 544]
    nook = [v for v in at.values() if v[0] >= 1632 and v[2] <= 192]
    rest = [v for v in at.values() if v not in duct and v not in nook]
    # (ways to a badspawn verdict differ: the second room is cut off without the duct)
    same = [x for x in files[0][0] if x.startswith(("n ", "e "))][:20] == [x for x in files[1][0] if x.startswith(("n ", "e "))][:20]
    ok = (bool(duct) and bool(nook) and all(v[3] == 64 for v in duct) and all(v[3] == 80 for v in nook) and
          not any(200 <= v[0] <= 456 and 700 <= v[2] <= 900 for v in rest) and same and
          " 0 of 4" in files[0][1] and " 2 of 4" in files[1][1] and not any(x.startswith(("ln ", "lw ")) for x in files[1][0]))
    print("low ways: %d waypoints in the duct, %d in the nook, %d elsewhere, %d links; %s / without them: %s; %s" % (
        len(duct), len(nook), len(rest), len(ways), files[0][1], files[1][1], "ok" if ok else "BAD"))
    return ok


def check_ladders():
    """A gallery 400 above a hall, joined by a ladder only. Its lower end 128 above the floor: a hop link ('lx', side 2: the
    bots jump onto it); 250 above it: only the way down, 'ld', from the start point on the gallery; 128 under a gallery whose
    glass front has its faces on the outside only: its start leaves through it ('drop')."""
    def run(name, tris, starts, ladder):
        obj = os.path.join(OUT, name + ".obj")
        with open(obj, "w") as f:
            n = 0
            for group, part in tris:
                f.write(f"o {group}\n")
                for tri in part:
                    for v in tri:
                        f.write("v %.1f %.1f %.1f\n" % tuple(v))
                    f.write("f %d %d %d\n" % (n + 1, n + 2, n + 3))
                    n += 3
        j = {"objects": [{"class": "StartPoint", "pos": p} for p in starts], "world_models": [
            {"kind": "ladder", "name": "Ladder0", "bbox_min": ladder[0], "bbox_max": ladder[1]}] if ladder else []}
        json.dump(j, open(os.path.join(OUT, name + ".objects.json"), "w"))
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "navbuild.py"), obj, "--objects",
                            os.path.join(OUT, name + ".objects.json"), "--out", OUT, "--no-png"], capture_output=True, text=True)
        nav = [line.split() for line in open(os.path.join(OUT, name + ".nav"))] if r.returncode == 0 else []
        if r.returncode:
            print(r.stderr)
        return r.stdout, nav
    hall = box(0, -16, 0, 1600, 0, 800) + box(0, 0, -16, 1600, 700, 0) + box(0, 0, 800, 1600, 700, 816) + \
        box(-16, 0, 0, 0, 700, 800) + box(1600, 0, 0, 1616, 700, 800)
    gallery = box(800, 384, 0, 1600, 400, 800)
    floor, up = [[200, 20, 200], [200, 20, 600], [600, 20, 400]], [1400, 420, 400]
    lad = ([752.0, 128.0, 368.0], [800.0, 464.0, 432.0])
    out, nav = run("test_hop", [("world", hall + gallery)], floor + [up], lad)
    hop = [f for f in nav if f and f[0] == "lx"]
    ok1 = len(hop) == 1 and hop[0][12] == "2" and "spawns inside 4/4" in out
    out, nav = run("test_fall", [("world", hall + gallery)], floor + [up], (([752.0, 250.0, 368.0]), lad[1]))
    ld = [f for f in nav if f and f[0] == "ld"]
    ok2 = len(ld) == 1 and not [f for f in nav if f and f[0] == "lx"] and "stranded spawns 0" in out and \
        float(ld[0][7]) < 8.0 and 392.0 <= float(ld[0][10]) <= 408.0
    # a closed cabin on the hall's floor, one of its four walls a sheet that faces outward (towards -x), or inward
    def cabin(way):
        q = [(1000.0, 0.0, 300.0), (1000.0, 0.0, 500.0), (1000.0, 200.0, 500.0), (1000.0, 200.0, 300.0)]
        q = q if way > 0 else q[::-1]
        return [("world", hall + box(1000, 0, 284, 1300, 200, 300) + box(1000, 0, 500, 1300, 200, 516) + box(1300, 0, 284, 1316, 200, 516)
                 + box(1000, 200, 284, 1316, 216, 516)), ("brush_Glass0", [(q[0], q[1], q[2]), (q[0], q[2], q[3])])]
    inside = [1150, 20, 400]
    left = ["stranded spawns 0" in run("test_sheet", cabin(way), floor + [inside], None)[0] for way in (1, -1)]
    ok3 = left == [True, False]
    print(f"ladder that starts 128 up: hop {ok1}; ends 250 up: let go {ok2}; one-way sheet out {left[0]}, in {left[1]}")
    return ok1 and ok2 and ok3


def main():
    os.makedirs(OUT, exist_ok=True)
    tris = scene()
    obj = os.path.join(OUT, "test_scene.obj")
    with open(obj, "w") as f:
        f.write("o main\n")
        for i, tri in enumerate(tris):
            for v in tri:
                f.write("v %.1f %.1f %.1f\n" % v)
            f.write("f %d %d %d\n" % (3 * i + 1, 3 * i + 2, 3 * i + 3))
    objects = [
        {"class": "StartPoint", "pos": [200, 20, 800]},
        {"class": "StartPoint", "pos": [1800, 20, 800]},
        {"class": "StartPoint", "pos": [1650, 116, 250]},   # on the platform
    ]
    jpath = os.path.join(OUT, "test_scene.objects.json")
    json.dump(objects, open(jpath, "w"))
    r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "navbuild.py"), obj, "--objects", jpath, "--out", OUT],
                       capture_output=True, text=True)
    print(r.stdout, r.stderr)
    ok = ("start points projected onto the nav: 3/3" in r.stdout
          and "spawn-to-spawn pairs without a route: 0 " in r.stdout)
    # every hd line carries its landing, past the edge and below the drop height
    for line in open(os.path.join(OUT, "test_scene.nav")):
        f = line.split()
        if f and f[0] == "hd":
            px, py, pz, lx, ly, lz = map(float, f[3:9])
            if ((lx - px) ** 2 + (lz - pz) ** 2) ** 0.5 < 32.0 or py - ly <= 260.0:
                print("bad hd landing:", line.strip())
                ok = False
    ok = check_high_drops() and ok
    ok = check_low_ways() and ok
    ok = check_breakables() and ok
    ok = check_ladders() and ok
    print("PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
