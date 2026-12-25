"""py -I cutclimbs.py <file.nav> <map.obj> <map.objects.json> <out.nav>

Puts right the wall climbs of a finished .nav that cannot be walked up: a balcony, where the first wall under the ledge starts more than
NO_WALL over the floor, or a wall with such a gap further up. The generator has had the first rule (FIX wallfoot, bare_pairs) since the community
maps; the stock maps' graphs are older. Measured in 5173 climbs tried on the stock maps: up within 10 s 63 % (2820, whole wall or gaps to
130), 22 % (2179, no wall for more than 130 over the floor), 25 % (88, such a gap further up).
- No wall for up to LEAP over the floor, a whole one from there on: the Alien leaps to the wall, as a player pounces up to it ('sc' line, as
  for shafts). The leap has the class's pounce speed (1100, 1200, 1400), which carries a pounce 605, 720 or 980 up under its half gravity.
- The others are taken out. The way down the same wall stays. So do climbs that are the only way out of a part Aliens get into, or the only way into a part of more
than SMALL waypoints. Nothing else changes. After addlegs.py."""
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import navbuild as nb

NO_WALL = 130.0
SMALL = 60
LEAP = 480.0


def wall_gaps(climbs, tris):
    """For each (wall point, foot, top, normal): (how far over the foot the wall starts, the longest gap in it further up to the ledge).
    The wall: all faces but floors and flat ceilings in a column 16 wide, from 28 before to 24 behind the wall point. (1e9: no wall)"""
    cells, spans, size = collections.defaultdict(list), [[] for _ in climbs], 64.0
    for i, (p, foot, top, n) in enumerate(climbs):
        for x in {int((p[0] - 28) // size), int((p[0] + 28) // size)}:
            for z in {int((p[2] - 28) // size), int((p[2] + 28) // size)}:
                cells[x, z].append(i)
    for tri in tris:
        a, b, c = tri[0], tri[1], tri[2]
        ny = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])
        nx = (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1])
        nz = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        s = (nx * nx + ny * ny + nz * nz) ** 0.5
        if s < 1e-6 or ny > 0.95 * s or ny < -0.7 * s:
            continue
        x0, x1 = min(a[0], b[0], c[0]), max(a[0], b[0], c[0])
        z0, z1 = min(a[2], b[2], c[2]), max(a[2], b[2], c[2])
        near = set()
        for x in range(int(x0 // size), int(x1 // size) + 1):
            for z in range(int(z0 // size), int(z1 // size) + 1):
                near.update(cells.get((x, z), ()))
        for i in near:
            p, foot, top, n = climbs[i]
            poly = [a, b, c]
            for ux, uz, d in ((n[0], n[1], 24.0), (-n[0], -n[1], 28.0), (-n[1], n[0], 8.0), (n[1], -n[0], 8.0)):
                out = []
                for k, v in enumerate(poly):
                    u = poly[k - 1]
                    du, dv = (u[0] - p[0]) * ux + (u[2] - p[2]) * uz + d, (v[0] - p[0]) * ux + (v[2] - p[2]) * uz + d
                    if (du < 0) != (dv < 0):
                        t = du / (du - dv)
                        out.append((u[0] + (v[0] - u[0]) * t, u[1] + (v[1] - u[1]) * t, u[2] + (v[2] - u[2]) * t))
                    if dv >= 0:
                        out.append(v)
                poly = out
                if not poly:
                    break
            if poly:
                lo, hi = min(q[1] for q in poly), max(q[1] for q in poly)
                if hi > foot[1] + 25.0 and lo < top[1] - 8.0:
                    spans[i].append((lo, hi))
    res = []
    for (p, foot, top, n), v in zip(climbs, spans):
        if not v:
            res.append((1e9, 1e9))
            continue
        v.sort()
        at, gap = v[0][1], 0.0
        for lo, hi in v[1:]:
            gap, at = max(gap, min(lo, top[1]) - at), max(at, hi)
        res.append((max(0.0, v[0][0] - foot[1]), max(gap, top[1] - 8.0 - at)))
    return res


def hit_boxes(boxes, tris):
    """Which of the boxes (x0, x1, y0, y1, z0, z1) a triangle goes through: their numbers."""
    size, cells, hit = 64.0, collections.defaultdict(list), set()
    for i, b in enumerate(boxes):
        for x in range(int(b[0] // size), int(b[1] // size) + 1):
            for z in range(int(b[4] // size), int(b[5] // size) + 1):
                cells[x, z].append(i)
    for tri in tris:
        t = tri[:3]
        x0, x1 = min(v[0] for v in t), max(v[0] for v in t)
        z0, z1 = min(v[2] for v in t), max(v[2] for v in t)
        near = set()
        for x in range(int(x0 // size), int(x1 // size) + 1):
            for z in range(int(z0 // size), int(z1 // size) + 1):
                near.update(cells.get((x, z), ()))
        for i in near - hit:
            b, poly = boxes[i], list(t)
            for axis in (0, 1, 2):
                for h, sign in ((b[2 * axis if axis != 1 else 2], 1.0), (b[2 * axis + 1 if axis != 1 else 3], -1.0)):
                    out = []
                    for k, v in enumerate(poly):
                        u = poly[k - 1]
                        du, dv = (u[axis] - h) * sign, (v[axis] - h) * sign
                        if (du < 0) != (dv < 0):
                            m = du / (du - dv)
                            out.append(tuple(u[c] + (v[c] - u[c]) * m for c in range(3)))
                        if dv >= 0:
                            out.append(v)
                    poly = out
                    if not poly:
                        break
                if not poly:
                    break
            if poly:
                hit.add(i)
    return hit


def no_room(climbs, tris):
    """The leaps (wall point, foot, top, normal, height of the leap) that do not fit: something stands in the 48 wide body on the ledge
    (dm_dropzone -3336 -32 1192, a post 18 beside the end of the climb: the Alien hung in it), or in the way up to the wall."""
    boxes, whose = [], []
    for i, (p, foot, top, n, y) in enumerate(climbs):
        boxes.append((top[0] - 22, top[0] + 22, top[1] + 26, top[1] + 60, top[2] - 22, top[2] + 22))
        whose.append(i)
        a, b = (foot[0], foot[1] + 31.0, foot[2]), (p[0] + n[0] * 34.0, y, p[2] + n[1] * 34.0)
        steps = max(1, int((b[1] - a[1]) // 24))
        for k in range(1, steps + 1):
            c = [a[j] + (b[j] - a[j]) * k / steps for j in range(3)]
            if c[1] > foot[1] + 60.0:
                boxes.append((c[0] - 16, c[0] + 16, c[1] - 24, c[1] + 24, c[2] - 16, c[2] + 16))
                whose.append(i)
    return {whose[i] for i in hit_boxes(boxes, tris)}


def needed(count, edges, bare):
    """The climbs of 'bare' that stay: without them Aliens (no ladders) get into parts they do not leave, or lose a part of more than SMALL
    waypoints."""
    def graph(use):
        g, r = [[] for _ in range(count)], [[] for _ in range(count)]
        for k, (a, b, p, kind) in enumerate(edges):
            if kind != "ladder" and use(k):
                for x, y in ((a, b), (b, a)) if kind == "walk" else ((a, b),):
                    g[x].append(y)
                    r[y].append(x)
        return g, r

    def reach(start, g, inside=None):
        seen, todo = set(start), list(start)
        while todo:
            for m in g[todo.pop()]:
                if m not in seen and (inside is None or m in inside):
                    seen.add(m)
                    todo.append(m)
        return seen
    if not bare:
        return set()
    g, r = graph(lambda k: k not in bare)
    label = nb.strongly_connected(range(count), dict(enumerate(map(set, g))))
    big = collections.Counter(label.values() if isinstance(label, dict) else label).most_common(1)[0][0]
    main = {n for n in range(count) if label[n] == big}
    g0, r0 = graph(lambda k: True)
    into0, back0 = reach(main, g0), reach(main, r0)
    stay = set()
    while True:
        g, r = graph(lambda k: k not in bare or k in stay)
        into, back = reach(main, g), reach(main, r)
        trap = (into - back) & back0
        more = {k for k in bare - stay if edges[k][0] in trap and edges[k][1] in back} or {k for k in bare - stay if edges[k][0] in trap}
        if not more:
            lost, both = into0 - into, [set(x) | set(y) for x, y in zip(g, r)]
            while lost:
                part = reach([next(iter(lost))], both, lost)
                lost -= part
                if len(part) > SMALL:
                    more |= {k for k in bare - stay if edges[k][0] in into and edges[k][1] in part}
        if not more:
            return stay
        stay |= more


def main():
    nav, obj, objects, out = sys.argv[1:5]
    text = open(nav, encoding="cp1252", newline="").read()
    eol = "\r\n" if "\r\n" in text else "\n"
    lines, nodes, edges, at = text.split(eol), [], [], []
    for i, line in enumerate(lines):
        t = line.split()
        if not t:
            continue
        if t[0] == "n":
            nodes.append(tuple(map(float, t[2:5])))
        elif t[0] == "e":
            edges.append((int(t[1]), int(t[2]), tuple(map(float, t[3:6])), t[6]))
            at.append(i)
        elif t[0] == "hd":
            edges.append((int(t[1]), int(t[2]), tuple(map(float, t[3:6])), "hdrop"))
            at.append(i)
    nb.MECH = set("touch,switch,teleport,lift,hatch,sideexit,attach".split(","))
    info = nb.MapInfo(objects, r"start", "MP_DM")
    names = ["door_" + l[0] for l in info.lifts]
    tris = nb.load_obj(obj, r"^(volume_|ladder_)", r"^(sky|nonsolid)$", list(info.auto_exclude) + names, info.lowered)
    up = [k for k, e in enumerate(edges) if e[3] == "climb"]
    data = []
    for k in up:
        v = list(map(float, lines[at[k]].split()[7:15]))
        data.append((edges[k][2], tuple(v[:3]), tuple(v[3:6]), tuple(v[6:8])))
    gaps = wall_gaps(data, tris)
    if len(sys.argv) > 5:   # (for x/climbres.py: all climbs with their gaps)
        import json
        json.dump([[*edges[k][:2], *map(round, g)] for k, g in zip(up, gaps)], open(sys.argv[5], 'w'))
    bare = {k for k, g in zip(up, gaps) if max(g) > NO_WALL}
    leaps = {} if os.environ.get("CUT") else {k: min(g[0] + 40.0 + d[1][1], d[0][1]) for k, g, d in zip(up, gaps, data) if NO_WALL < g[0] <= LEAP and g[1] <= NO_WALL}
    order = sorted(leaps)
    stuck = {order[i] for i in no_room([(*data[up.index(k)], leaps[k]) for k in order], tris)} if order else set()
    leaps = {k: y for k, y in leaps.items() if k not in stuck}
    bare -= set(leaps)
    stay = needed(len(nodes), edges, bare)
    gone = bare - stay
    pairs = {edges[k][:2] for k in gone} - {e[:2] for k, e in enumerate(edges) if k not in gone}
    dead = {at[k] for k in gone}
    low = {at[k]: y for k, y in leaps.items()}
    new = []
    for i, line in enumerate(lines):
        t = line.split()
        if i in dead or len(t) > 2 and t[0] in ("wc", "cw", "we", "he", "pw") and t[1].isdigit() and t[2].isdigit() and (int(t[1]), int(t[2])) in pairs:
            continue
        if i in low:
            y = low[i]
            if y > float(t[4]) - 1.0:   # a slab no higher than the wall point's 32 below its lip: hold on to the middle of it, not to its lower edge
                y = t[4] = float(t[11]) - 16.0
                line = " ".join(t[:4] + [f"{y:.1f}"] + t[5:])
            line = f"sc {y:.1f}\t{line}"
        new.append(line)
    own = sum(l.startswith("e ") for l in new)   # (the loader refuses a file whose count is wrong; a leap is no "e" line any more)
    new = [f"edges {own}" if l.split()[:1] == ["edges"] else l for l in new]
    with open(out, "w", encoding="cp1252", newline="") as f:
        f.write(eol.join(new))
    print(f"{os.path.basename(nav)}: {len(up)} climbs, {len(leaps)} begin with a leap to the wall ({len(stuck)} more have no room), {len(bare)} others cannot be done, {len(gone)} taken out, {len(stay)} kept (the only way in or out)")


if __name__ == "__main__":
    main()
