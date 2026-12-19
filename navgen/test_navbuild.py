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
    print("PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
