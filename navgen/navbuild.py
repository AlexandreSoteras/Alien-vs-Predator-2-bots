"""Build a bot waypoint graph from world collision triangles (a small, pure-Python Recast-style pipeline).

Pipeline:
  1. rasterize triangles into a heightfield of solid spans (cell size CS on X/Z, Y is up)
  2. mark span tops walkable (slope), keep those with enough head clearance
  3. link neighbouring walkable spans whose height difference is climbable; add one-way drop links
  4. erode the walkable area by the agent radius
  5. cluster the surviving spans around seeds on a coarse lattice -> waypoints; adjacent clusters -> edges
  6. check that every start point lands on the main connected component
  7. write a plain-text .nav file for the server and a top-down PNG for inspection

Usage:
  py -I navbuild.py <map.obj> [--objects <map.objects.json>] [--out <dir>] [--cs 16] [--exclude-groups REGEX]
"""
import argparse
import collections
import contextlib
import gc
import heapq
import io
import json
import math
import os
import re
import shutil
import sys
import tempfile

# ---------------------------------------------------------------- parameters

FIX = dict(relay=1, startopen=1, slit=1, hurt=1, gap=1, stair=1, narrow=1, leaf=1, fit=1, tpmsg=1, swcmd=1, debris=1, halves=1,
           gasoff=1, nookout=1, curtain=1, shutter=1, wideladder=1, ladapart=1, ladrub=1, roles=1, spaces=1, void=1, tpfloor=1, pillar=1, touchmsg=1, cutslope=1,
           room=1, ladjump=1, caged=1, slick=1, wide=1, sky=1, brk=1, tasks=1,
           ladhop=1, ladfall=1, sheets=1, turret=1, brkreach=1, shaftwet=1,
           lid=1, shaft=1, hang=1, ladcar=1, ladrim=1, ladjamb=1,
           itemfloor=1, slab=1, races=1, again=1, deathdoor=0, heavy=0, slope=0, button=0, lean=0, tall=0,
           parked=1, harm=1, shaftfloor=1, swimclimb=1, bigpocket=1,
           ladcurt=1, headway=1, dropleg=1, lockdeb=1, wallfoot=1, wetfoot=1, dropfit=1, alienstart=1, steepside=1, headstep=1, legroom=1,
           footfree=1,
           zoneway=1, setback=1, leapwall=1, dropway=1, swimroom=1, platemid=1,
           wetleap=1, partdoor=1, backs=1, ring=1, untouch=1, traptp=1,
           crategap=1, dropslit=0,
           gapmid=1, ladgap=1,
           acidout=1,
           human=0, low=0)   # --fix: which of the 2026-12-24 additions are on
# only where a map asks for it (tests found five maps that gain from the passages under 120 high), or main()'s second
# look at a map with start points cut off: deathdoor to tall
OFF = {"dropslit", 'low', 'deathdoor', 'heavy', 'slope', 'button', 'lean', 'tall', 'bigpocket', 'human'}
AGAIN = ('deathdoor', 'heavy', 'slope', 'button', 'lean', 'tall')   # what the second look tries, with and without 'low'
MECH = {'touch', 'switch', 'lift', 'teleport', 'hatch', 'sideexit', 'attach', 'cabin'}   # --mech: the openers and movers the graph goes through
CLOSED_DOORS = ""   # --closed-doors
LADDER_TIERS = (   # how a ladder's ends are looked for: the stock rules, then (--mech sideexit) the wider ones
    dict(reach=64.0, low=32.0, margin=8.0, stand=96.0),
    # a ladder that starts above the floor (the body still reaches it), a floor a jump away from it, a climber beside
    # a thin ladder volume: links only where the stock rules found none ('lx' lines, side = 1)
    dict(reach=128.0, low=96.0, margin=24.0, stand=160.0),
    # a ladder that starts above a player's head (dm_playground: 128 units up): he jumps under it and it takes hold of him
    # in the air. His highest point the engine tests for ladders (0.82 of a half height of 50 over his middle: 91 above
    # his feet) rises 62 in a standing jump; the spot must lie inside the ladder's own box ('lx' lines, side = 2; the
    # bots jump: bots.cfg ladderjump). Marines: 91 + 62 = 153, Predators 113 + 62
    dict(reach=64.0, low=146.0, margin=0.0, stand=96.0))
LADDER_FALL = 400.0, 660.0   # a ladder that ends at most this high over a floor is climbed down and let go of there ('ld' lines, one
                      # way): the body hangs with its feet 91 (a human) or more under the ladder's end, 309 to fall;
                      # the second height: a fall that hurts (hurt_drop), where nothing else leads out
BREAK_HP = 1200.0    # what a player breaks in passing (a rifle does 250 a second, a claw strike up to 240); armour does not
                     # count against bullets, claws, blades and spears
TALL_CLIMB = 1500.0  # 'tall': the highest wall climb (9thcmd_evac_subway_beta's 1500 was tested with bots)
HEAVY_HP = 25000.0   # 'heavy': what a team breaks when nothing else leads out of its start area (suk-stronghold's gates: 20000,
                     # 40 s of one Alien's claws)
HUMAN_HEIGHT = 108.0  # 'human': the graph at a Marine's height (106), the species that defends in Evac
FLAT = 16.0          # a grate or pane at most this high lies in a floor
TEAR_HP = 90000.0    # an AlienTearDoor up to here gives way to one Tear of an Alien (100000): left to the Aliens
SWITCH_REACH = 256.0  # a switch this near its door is pressed by a bot at the door
SLANT = False          # --slant: also leaning ladders whose foot is under the floor above (needs the hook 'ladderslant')
TIGHT = True          # --no-tight: a face lying on a cell's border also fills the cell on its free side (before 2026-12-24)
RAMPS = {}            # lowest point of a sloped floor in a cell, by (cell, its highest point)
NOT_TOUCH = set()     # triggers that open a door and that nobody can touch (--fix untouch): build() starts again without them
NOT_PILLAR = set()    # tall movers that turned out to be no lifts (--fix pillar): build() starts again with them as doors
LADDER_DEBUG = False  # --ladder-debug: why each ladder level is linked or not

DEFAULTS = dict(
    cs=16.0,            # horizontal cell size (game units)
    agent_height=120.0,  # Predator/adult Alien: CharacterButes DefaultDims <16, 60, 16> are half-extents
    agent_radius=16.0,   # half-width shared by humans, Predators and Aliens (exosuit/Praetorian not covered)
    climb=25.0,          # max step-up between neighbouring cells (engine DEFAULT_STAIRSTEP_HEIGHT)
    gap_jump=208.0,      # longest running jump over a gap, centre to centre ('jump' links; RunJumpSpeed 550: 150-220 units)
    jump=66.0,           # max height of a one-way jump-up link (jump speed 550 u/s)
    max_slope=45.02,     # degrees; steeper surfaces are walls. The engine lets nobody walk up a face steeper than 45: in the logs
                         # humans going up one of normal y 0.7071 pushed in place 5 times for 109 moves up, on 0.705-0.706
                         # 56 times for 38 (UMP3 dm_bouvetoya's terrain; dm_island and dm_holyground alike)
    max_drop=320.5,      # max height of a one-way drop link (a human's FallDistSafe is 320)
    hurt_drop=580.0,     # max height of a drop that hurts a human, out of a start area with no other way
    high_drop=900.0,     # max height of a one-way 'high drop' ('hd' lines: Predators, no fall damage up to
                         # FallDistSafe 1024, and Aliens, none at all; humans take damage past 320)
    hd_radius=24.0,      # half-width a high drop's opening must take (the adult Aliens' box: 24; Predators 15)
    hd_margin=8.0,       # the landing's body clears the edge by this much (a box resting on the lip stays up)
    max_climb=800.0,     # max height of a wall an Alien climbs ('climb'/'climbdown' links, Aliens only)
    spring=220.0,        # max height of a ledge a Predator spring-jumps onto ('spring' links, Predators only):
                         # SpringJumpSpeed 1100 against gravity 2000 = a 302 apex; pressed against the wall, AirAccel
                         # 500 still carries the box ~40 units over a 250 lip before it falls back (my margin: 220)
    merge=2.0,           # spans whose tops are this close merge their walkable flags
    swim=1,              # 1: water deeper than 'wade' gets swim waypoints ('sn' / 'sw' lines); 0: it is left out
    wade=72.0,           # water this deep over a floor is walked through (a human's waist point is 80 over his feet)
    swim_air=24.0,       # air over the surface for a swimmer (its head out: a human's is 8 over it)
    swim_exit=16.0,      # a swimmer gets onto a rim this far above the surface (the jump out of the water): the
                         # highest any class does. The bots take the links their class can (BotMgr: SwimRimMax);
                         # the start points' checks below count these two:
    swim_rim_human=-36.0,  # measured 2026-12-24: a Marine's jump out of the water lifts its feet to 30 under the surface
    swim_rim_pred=16.0,    # Predators got out at every height tried, to 15 over it (as aliens)
    crawl=63.0,          # lowest ceiling passed crouched ('ln' / 'lw' lines): every class but the Runner is 62 tall crouched
    seed_every=4,        # waypoint lattice spacing, in cells
)


# ---------------------------------------------------------------- geometry input

class _Spaced(dict):
    """load_obj's 'collect' looked up by the OBJ's group names; the lists are the caller's own."""
    def __init__(self, d):
        super().__init__({k.replace(" ", "_"): v for k, v in d.items()})


class Sky(tuple):
    """A sky wall's triangle."""


class Lid(tuple):
    """A sky ceiling's triangle: a ceiling from both sides (rasterize: never a floor)."""


class Back(tuple):
    """A triangle of a world's ceiling. The faces of the main world are turned to the room they bound: behind this one is no
    room, though the solids are hollow here and nothing stands in it (UMP3 [dnd] quarantine: an Alien's climb went past a wall's edge
    onto the back of a duct's ceiling, and 1437 of the graph's 3704 waypoints lay outside the map; rasterize: never a floor)."""


def sky_walls(path, exclude, exclude_names=(), lowered=None):
    """The faces with the sky on them, walls and undersides. They stop bodies like any other, but --exclude-materials left
    them all out: the graph went through them to the ground behind (UMP3 dm_bw.alley+4years: Aliens from one start pushed
    against one, 24 from its middle, in most matches; dm_cyb_moor: hilltops 57 under the lid). Not their upper sides: the
    top of a sky brush is no floor."""
    out = []
    for t in load_obj(path, exclude, r"^(?!sky$)", exclude_names, lowered):
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = t
        ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        flat = 0.7 * math.sqrt(nx * nx + ny * ny + nz * nz)
        if ny < flat:
            out.append(Lid(t) if ny < -flat else Sky(t))
    return out


def load_obj(path, exclude=None, exclude_materials=None, exclude_names=(), lowered=None, collect=None, only=None, backs=False):
    """Return a list of triangles ((x,y,z),(x,y,z),(x,y,z)) from a Wavefront OBJ.

    Skips groups matching the regex 'exclude' or listed in 'exclude_names', and faces whose
    material matches 'exclude_materials'. 'lowered': {group: height}, groups taken that much lower.
    'only': the groups to read; a dict {group: []} gets each one's triangles in its own list.
    'backs': the main world's ceilings come as Back."""
    verts, tris = [], []
    group, skip_group, skip_mat = "", False, False
    rx = re.compile(exclude) if exclude else None
    rxm = re.compile(exclude_materials) if exclude_materials else None
    names = set(exclude_names)
    if FIX["spaces"]:
        # dump_world writes the OBJ's group names with _ for the spaces ('Armory Door1' of pitchblack stayed shut)
        names |= {n.replace(" ", "_") for n in names}
        # (a dict gets each group's triangles in the caller's own lists)
        only = _Spaced(only) if isinstance(only, dict) else only and {n.replace(" ", "_") for n in only}
        lowered = lowered and {**lowered, **{n.replace(" ", "_"): h for n, h in lowered.items()}}
        collect = collect and _Spaced(collect)
    keep = None   # collect: {group name: []} filled with that group's triangles, whether it blocks or not
    with open(path, encoding="latin-1") as f:
        for line in f:
            if line.startswith("v "):
                _, x, y, z = line.split()[:4]
                verts.append((float(x), float(y), float(z)))
            elif line.startswith(("o ", "g ")):
                group = line[2:].strip()
                skip_group = bool(rx and rx.search(group)) or group in names or (only is not None and group not in only)
                keep = collect.get(group) if collect else None
            elif line.startswith("usemtl "):
                skip_mat = bool(rxm and rxm.search(line[7:].strip()))
            elif line.startswith("f ") and (keep is not None or not (skip_group or skip_mat)):
                idx = []
                for tok in line.split()[1:]:
                    i = int(tok.split("/")[0])
                    idx.append(i - 1 if i > 0 else len(verts) + i)
                dst = keep if keep is not None else only[group] if isinstance(only, dict) else tris
                dy = lowered.get(group, 0.0) if lowered else 0.0
                for k in range(1, len(idx) - 1):
                    t = (verts[idx[0]], verts[idx[k]], verts[idx[k + 1]])
                    if backs and group.startswith("world_") and tri_normal_y(*t) < -0.6:
                        t = Back(t)
                    dst.append(tuple((x, y - dy, z) for x, y, z in t) if dy else t)
    return tris


def ring(path, group):
    """A brush as large as the map whose solid faces stand upright: a fence round it (UMP3 hangers2 TranslucentWorldModel33,
    dm_marinebase's, dm_bespin's). MapInfo took every such brush of few faces for a layer of fog."""
    level = upright = 0.0
    for a, b, c in load_obj(path, None, "^(nonsolid|sky)$", only=[group]):
        ux, uy, uz, vx, vy, vz = b[0] - a[0], b[1] - a[1], b[2] - a[2], c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        size = math.sqrt(nx * nx + ny * ny + nz * nz)
        if abs(ny) > 0.7 * size:
            level += size
        else:
            upright += size
    return upright > 2.2 * level   # (a box all round, a sky of stars, has 2.0)


class SheetPortal(tuple):
    """A plain portal through a one-way sheet ('name': its model)."""


def sheet_exits(path, no_groups, no_materials, no_names, spans, bounds, P, owner, nodes, by_col, cut, graph):
    """One-way 'drop' links out of closed start rooms through their sheets: solid models with faces on the outside only. The
    engine stops a body at the front of a polygon and not at its back, so one walks out of such a room and not in again
    (UMP3 agreaterhope: seven glass capsules, eggs, a hive). one_way finds the flat ones that stand in a door's place;
    these can have any shape, and are only looked for round the starts that nothing else lets out."""
    ox, oz, _, _ = bounds
    cs, H = P["cs"], P["agent_height"]
    rx, rxm = re.compile(no_groups) if no_groups else None, re.compile(no_materials) if no_materials else None
    names = {n.replace(" ", "_") for n in no_names} | set(no_names)
    pockets = []     # (start's waypoint, the waypoints one gets to from it, near it)
    for s, n in cut:
        room, stack = {n}, [n]
        while stack and len(room) < 1500:
            for nk in graph[stack.pop()]:
                if nk not in room:
                    room.add(nk)
                    stack.append(nk)
        pockets.append((n, s, room))
    near = [[] for _ in pockets]
    verts, group, skip = [], "", False
    with open(path, encoding="latin-1") as f:
        mat = False
        for line in f:
            if line.startswith("v "):
                verts.append(tuple(map(float, line.split()[1:4])))
            elif line.startswith(("o ", "g ")):
                group = line[2:].strip()
                skip = bool(rx and rx.search(group)) or group in names
            elif line.startswith("usemtl "):
                mat = bool(rxm and rxm.search(line[7:].strip()))
            elif line.startswith("f ") and not skip and not mat:
                q = [verts[int(t.split("/")[0]) - 1] for t in line.split()[1:]]
                lo, hi = [min(p[i] for p in q) for i in range(3)], [max(p[i] for p in q) for i in range(3)]
                for i, (n, s, _) in enumerate(pockets):
                    y = nodes[n][1]
                    if (lo[0] - 420 <= s[0] <= hi[0] + 420 and lo[2] - 420 <= s[2] <= hi[2] + 420 and hi[1] >= y + 4 and lo[1] <= y + H + P["jump"]):
                        near[i].append((group, q))
    out = []

    def crossings(tris, o, d, far):
        """The polygons on the way: [(distance, +1 = met from the back, model)], nearest first."""
        res = []
        for g, a, e, f, nx, ny, nz in tris:
            det = nx * d[0] + nz * d[1]
            if abs(det) < 1e-6:
                continue
            wx, wy, wz = o[0] - a[0], o[1] - a[1], o[2] - a[2]
            t = -(nx * wx + ny * wy + nz * wz) / det
            if not 0.0 < t <= far:
                continue
            px, py, pz = wx + t * d[0], wy, wz + t * d[1]
            # barycentric in the plane
            ee, ef, ff = e[0] * e[0] + e[1] * e[1] + e[2] * e[2], e[0] * f[0] + e[1] * f[1] + e[2] * f[2], f[0] * f[0] + f[1] * f[1] + f[2] * f[2]
            pe, pf = px * e[0] + py * e[1] + pz * e[2], px * f[0] + py * f[1] + pz * f[2]
            den = ee * ff - ef * ef
            if abs(den) < 1e-9:
                continue
            u, v = (ff * pe - ef * pf) / den, (ee * pf - ef * pe) / den
            if u >= -1e-4 and v >= -1e-4 and u + v <= 1.0001:
                res.append((t, 1 if det > 0 else -1, g))
        res.sort(key=lambda c: c[0])
        return res
    # the engine's body is a box that does not turn: its corners, the middles of its sides, its middle
    r = P["agent_radius"] - 1.0
    body = [(i * r, j * r) for i in (-1, 0, 1) for j in (-1, 0, 1)]

    def sweep(tris, x, y, z, d, far, sheet):
        """The body from (x, z) along d: None where it meets a front (or a sheet that is no brush) before 'far', else how
        far the last sheet it leaves by is."""
        for i, j in body:
            for h in (P["climb"] + 3.0, 60.0, H - 10.0):
                hits = crossings(tris, (x + i, y + h, z + j), d, far + 40.0)
                if any(way < 0 and t < far or way > 0 and not g.startswith("brush_") for t, way, g in hits):
                    return None
                sheet = max([sheet] + [t for t, way, _ in hits if way > 0])
        return sheet
    done = set()
    for (n, s, room), polys in zip(pockets, near):
        if n in done:
            continue
        done.add(n)
        tris = []
        for g, q in polys:
            for i in range(1, len(q) - 1):
                a, e, f = q[0], [q[i][j] - q[0][j] for j in range(3)], [q[i + 1][j] - q[0][j] for j in range(3)]
                nx, ny, nz = e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0]
                if nx or nz:
                    tris.append((g, a, e, f, nx, ny, nz))
        inside = sorted((k for k in room if math.hypot(nodes[k][0] - s[0], nodes[k][2] - s[2]) <= 320),
                        key=lambda k: math.hypot(nodes[k][0] - s[0], nodes[k][2] - s[2]))[:24]
        found = []
        for k in inside:
            x, y, z = nodes[k][:3]
            for step in range(16):
                d = (math.cos(step * math.pi / 8), math.sin(step * math.pi / 8))
                first = crossings(tris, (x, y + 60.0, z), d, 160.0)
                if not first or first[0][1] < 0 or not first[0][2].startswith("brush_"):
                    continue
                # the whole body: three heights, both shoulders; nothing met from its front up to a body's width past the
                # sheet. Level or down, then with a jump onto a higher floor behind it (agreaterhope's hive: 53 up)
                for up in (0.0, P["jump"] - 6.0):
                    sheet = sweep(tris, x, y + up, z, d, first[0][0] + 56.0, first[0][0])
                    if sheet is None or sheet > first[0][0] + 64.0:
                        continue
                    best = None
                    for past in (24.0, 40.0, 56.0):
                        t = sheet + past
                        col = (int((x + d[0] * t - ox) / cs), int((z + d[1] * t - oz) / cs))
                        land = [(fy, key) for fy, _, key in by_col.get(col, ()) if key in owner and
                                (y + P["climb"] < fy <= y + P["jump"] if up else y - P["max_drop"] <= fy <= y + P["climb"])]
                        if land and owner[max(land)[1]] not in room:
                            best = owner[max(land)[1]]
                            break
                    if best is not None:
                        p = SheetPortal((x + d[0] * (sheet + 8.0), y, z + d[1] * (sheet + 8.0)))
                        p.name = first[0][2][6:]
                        # and on to the waypoint behind it: a corner beside the way holds the body (last choice then)
                        lx, lz = nodes[best][0] - p[0], nodes[best][2] - p[2]
                        leg = math.hypot(lx, lz)
                        held = leg > 1.0 and sweep(tris, p[0], y + up, p[2], (lx / leg, lz / leg), leg, 0.0) is None
                        found.append((held, math.hypot(x - s[0], z - s[2]) + t + up, len(found), (k, best, p, "jump" if up else "drop")))
                        break
        found.sort()
        seen_to, kept = set(), 0
        for held, _, _, e in found:
            if e[1] not in seen_to and kept < 4 and not (held and kept):
                seen_to.add(e[1])
                out.append(e)
                kept += 1
    print(f"one-way sheets round {len(done)} cut-off starts: {len(out)} ways through")
    return out


def ladder_pieces(obj, wms):
    """The boxes of the ladders. One model may hold several ladders far apart (UMP3 9thcmd_dm_neocolloseum: a trap door in
    the arena's floor lay in the box of two ladders 2,000 units apart, and was taken for a hatch on them): one box for each
    connected piece."""
    lads = [w for w in wms if w.get("kind") == "ladder"]
    if not lads or not os.path.exists(obj):
        return [(w["bbox_min"], w["bbox_max"]) for w in lads]
    groups = {"ladder_" + w["name"]: [] for w in lads}
    load_obj(obj, collect=groups, only=())
    out = []
    for w in lads:
        up = {}

        def root(a):
            while up.setdefault(a, a) != a:
                a = up[a]
            return a
        for t in groups["ladder_" + w["name"]]:
            t = [tuple(round(c) for c in p) for p in t]
            for q in t[1:]:
                up[root(q)] = root(t[0])
        piece = collections.defaultdict(list)
        for p in list(up):
            piece[root(p)].append(p)
        out += [([min(p[i] for p in ps) for i in range(3)], [max(p[i] for p in ps) for i in range(3)]) for ps in piece.values()] or \
            [(w["bbox_min"], w["bbox_max"])]
    return out


def ladders_apart(obj, w, gap=8):
    """The boxes of a ladder model's ladders, those that touch as one; its own box when it holds one. UMP3 observation: one model
    for all the ladders of the map, its box 2,980 x 1,090 x 2,800: a climb was found at every ledge inside it, and bots
    stood at walls waiting to go up."""
    boxes = [(list(a), list(b)) for a, b in ladder_pieces(obj, [w])]
    i = 0
    while i < len(boxes):
        a = boxes[i]
        j = next((j for j in range(len(boxes)) if j != i and all(a[0][k] - gap <= boxes[j][1][k] and
                                                               boxes[j][0][k] - gap <= a[1][k] for k in range(3))), None)
        if j is None:
            i += 1
            continue
        b = boxes[j]
        boxes[i] = ([min(a[0][k], b[0][k]) for k in range(3)], [max(a[1][k], b[1][k]) for k in range(3)])
        del boxes[j]
        i = 0
    return boxes if len(boxes) > 1 else [(w["bbox_min"], w["bbox_max"])]


def tri_normal_y(a, b, c):
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    ln = math.sqrt(nx * nx + ny * ny + nz * nz)
    return 0.0 if ln == 0 else ny / ln


def clip(poly, axis, value, keep_greater):
    """Sutherland-Hodgman clip of a polygon against an axis-aligned plane."""
    out = []
    n = len(poly)
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        dp = (p[axis] - value) if keep_greater else (value - p[axis])
        dq = (q[axis] - value) if keep_greater else (value - q[axis])
        if dp >= 0:
            out.append(p)
        if (dp >= 0) != (dq >= 0):
            t = dp / (dp - dq)
            out.append(tuple(p[k] + (q[k] - p[k]) * t for k in range(3)))
    return out


# ---------------------------------------------------------------- heightfield

def clip_z(poly, z0, z1):
    """clip() of a polygon to z0 <= z <= z1 (same arithmetic, same corner order), returned as (x, y) points."""
    out = []
    px, py, pz = poly[-1]
    dp = pz - z0
    wrap = (dp >= 0) != (poly[0][2] - z0 >= 0)
    for q in poly:
        qx, qy, qz = q
        dq = qz - z0
        if (dp >= 0) != (dq >= 0):
            t = dp / (dp - dq)
            out.append((px + (qx - px) * t, py + (qy - py) * t, pz + (qz - pz) * t))
        if dq >= 0:
            out.append(q)
        px, py, pz, dp = qx, qy, qz, dq
    if not out:
        return out
    if wrap:
        out.append(out.pop(0))
    res = []
    px, py, pz = out[-1]
    dp = z1 - pz
    wrap = (dp >= 0) != (z1 - out[0][2] >= 0)
    for qx, qy, qz in out:
        dq = z1 - qz
        if (dp >= 0) != (dq >= 0):
            t = dp / (dp - dq)
            res.append((px + (qx - px) * t, py + (qy - py) * t))
        if dq >= 0:
            res.append((qx, qy))
        px, py, dp = qx, qy, dq
    if wrap:
        res.append(res.pop(0))
    return res


def clip_x(poly, x0, x1):
    """clip() of (x, y) points to x0 <= x <= x1 (same arithmetic, same corner order): the heights of the resulting corners."""
    out = []
    px, py = poly[-1]
    dp = px - x0
    wrap = (dp >= 0) != (poly[0][0] - x0 >= 0)
    for q in poly:
        qx, qy = q
        dq = qx - x0
        if (dp >= 0) != (dq >= 0):
            t = dp / (dp - dq)
            out.append((px + (qx - px) * t, py + (qy - py) * t))
        if dq >= 0:
            out.append(q)
        px, py, dp = qx, qy, dq
    if not out:
        return out
    if wrap:
        out.append(out.pop(0))
    ys = []
    px, py = out[-1]
    dp = x1 - px
    wrap = (dp >= 0) != (x1 - out[0][0] >= 0)
    for qx, qy in out:
        dq = x1 - qx
        if (dp >= 0) != (dq >= 0):
            ys.append(py + (qy - py) * (dp / (dp - dq)))
        if dq >= 0:
            ys.append(qy)
        py, dp = qy, dq
    if wrap:
        ys.append(ys.pop(0))
    return ys


def rasterize(tris, P, grid=None):
    """grid: (ox, oz, w, h) of another rasterize() call, to put these triangles on the same cells."""
    cs = P["cs"]
    cos_slope = math.cos(math.radians(P["max_slope"]))
    if grid is not None:
        ox, oz, w, h = grid
    else:
        xs = [v[0] for t in tris if type(t) is not Sky and type(t) is not Lid for v in t]   # the grid stays on the brushes'
        zs = [v[2] for t in tris if type(t) is not Sky and type(t) is not Lid for v in t]   # corner, wherever the sky ends
        ox, oz = min(xs), min(zs)
        w = int((max(xs) - ox) / cs) + 1
        h = int((max(zs) - oz) / cs) + 1
    columns = collections.defaultdict(list)  # (ix, iz) -> [(ymin, ymax, walkable)]
    # TIGHT: brushes sit on the same 16-unit grid as the cells. A wall face lying on a cell border fills the cell on
    # its solid side only (dump_world writes the normals out of the solid) and a triangle ending on a border does not
    # enter the next cell; otherwise every wall takes one free cell and a 48-wide passage is gone (UMP3 =arc=predator)
    eps = 0.05 if TIGHT else 0.0
    across, down = list(range(w)), list(range(h))
    for tri in tris:
        # winding is not trusted (it depends on the source format), so any near-horizontal face counts;
        # undersides of slabs are rejected later by the head-clearance test
        walkable = type(tri) is not Lid and type(tri) is not Back and abs(tri_normal_y(*tri)) >= cos_slope
        za, zb = min(v[2] for v in tri) - oz, max(v[2] for v in tri) - oz
        tz0, tz1 = int((za + eps) / cs), int((zb - eps) / cs)
        zflat = eps and zb - za < eps and abs(zb - round(zb / cs) * cs) < eps
        if zflat:   # its solid is on the side the normal turns its back to
            a, b, c = tri
            nz = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            tz0 = tz1 = int(round(zb / cs)) - (1 if nz > 0 else 0)
        elif tz1 < tz0:
            tz1 = tz0
        ya = tri[0][1]
        flat = (ya, ya, walkable) if ya and ya == tri[1][1] == tri[2][1] else None  # not at 0: -0.0 and 0.0 mix
        for iz in down[max(tz0, 0):max(min(tz1, h - 1) + 1, 0)]:
            row = [(v[0], v[1]) for v in tri] if zflat else clip_z(tri, oz + iz * cs, oz + (iz + 1) * cs)
            if len(row) < 3:
                continue
            rx = [v[0] for v in row]
            rx0, rx1 = min(rx), max(rx)
            tx0 = int((rx0 + eps - ox) / cs)
            tx1 = int((rx1 - eps - ox) / cs)
            xb = round((rx1 - ox) / cs)
            if eps and rx1 - rx0 < eps and abs(rx1 - ox - xb * cs) < eps:
                a, b, c = tri
                nx = (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1])
                ix = xb - (1 if nx > 0 else 0)
                if 0 <= ix < w:
                    ys = [v[1] for v in row]
                    columns[(ix, iz)].append(flat or (min(ys), max(ys), walkable))
                continue
            if tx1 < tx0:
                tx1 = tx0
            for ix in across[max(tx0, 0):max(min(tx1, w - 1) + 1, 0)]:
                x0, x1 = ox + ix * cs, ox + (ix + 1) * cs
                if flat is not None and rx0 < x0 and x1 < rx1:
                    # a level triangle reaching past both sides of the cell covers part of it, at its one height
                    columns[(ix, iz)].append(flat)
                    continue
                ys = clip_x(row, x0, x1)
                if len(ys) < 3:
                    continue
                columns[(ix, iz)].append(flat or (min(ys), max(ys), walkable))
                if walkable and flat is None:
                    RAMPS[((ix, iz), round(max(ys)))] = min(ys)
    same = {}
    columns.default_factory = None
    for key, spans in columns.items():
        spans.sort()
        out = []
        for lo, hi, wk in spans:
            if out and lo <= out[-1][1]:
                plo, phi, pwk = out[-1]
                if abs(hi - phi) <= P["merge"]:
                    out[-1] = (plo, max(hi, phi), pwk or wk)
                elif hi > phi:
                    out[-1] = (plo, hi, wk)
            else:
                out.append((lo, hi, wk))
        t = tuple(out)
        # (0.0 and -0.0 are equal, not the same: those columns are told apart by their text)
        columns[key] = same.setdefault(t if all(e[0] and e[1] for e in t) else str(t), t)
    return columns, (ox, oz, w, h)


def bridge_slits(columns, P):
    """A floor crossed by a slit one cell wide (under the body's 32 units): the body walks over it. Gives the empty cell the
    floor's height, when a floor lies on both sides of it at the same height and nothing stands in the gap."""
    H, climb, n, add = P["agent_height"], P["climb"], 0, []
    empty = {}
    for (ix, iz) in columns:
        for dx, dz in ((1, 0), (0, 1)):
            for s in (1, -1):
                empty[(ix + dx * s, iz + dz * s)] = None
    get = columns.get
    for (ix, iz) in empty:
        mid = get((ix, iz)) or ()
        done = []
        for dx, dz in ((1, 0), (0, 1)):
            a, b = get((ix - dx, iz - dz)), get((ix + dx, iz + dz))
            if not a or not b:
                continue
            for _, ya, wa in a:
                if not wa:
                    continue
                lo_, hi_ = ya - climb, ya + H
                for lo, hi, _ in mid:
                    if hi > lo_ and lo < hi_:
                        break
                else:
                    lo = None
                if lo is not None or done and any(abs(ya - y) < H for y in done):
                    continue
                if not any(wb and abs(yb - ya) <= 4 for _, yb, wb in b):
                    continue
                if any(lo > ya and lo < ya + H for lo, _, _ in a) or any(lo > ya + 5 and lo < ya + H for lo, _, _ in b):
                    continue
                done.append(ya)
        if done:
            add.append(((ix, iz), done))
    for key, ys in add:
        columns[key] = tuple(sorted(list(get(key) or ()) + [(y - 1.0, y, True) for y in ys]))
        n += len(ys)
    return n


def walkable_spans(columns, P):
    """Return {(ix, iz, k): (floor_y, ceiling_y)} for span tops a character can stand on."""
    res, known = {}, {}
    for (ix, iz), spans in columns.items():
        floors = known.get(id(spans))
        if floors is not None:      # another cell with these very solids
            for k, floor in floors:
                res[(ix, iz, k)] = floor
            continue
        floors = known[id(spans)] = []
        for k, (lo, hi, wk) in enumerate(spans):
            ceiling = spans[k + 1][0] if k + 1 < len(spans) else float("inf")
            if not wk:
                # a low non-walkable lip right above a walkable span (stair nosing) counts as walkable
                if k > 0 and spans[k - 1][2] and hi - spans[k - 1][1] <= P["climb"] and lo - spans[k - 1][1] < 1.0:
                    wk = True
            if wk and ceiling - hi >= P["agent_height"]:
                res[(ix, iz, k)] = floor = (hi, ceiling)
                floors.append((k, floor))
    return res


def bridge_cracks(columns, spans, P):
    """A one-cell gap in a floor holds the 32-wide body: give it the floor of its two sides (stair treads the editor
    left out, seams between brushes: UMP3 dm_bouvetoya). Returns the number of cells added."""
    by_col = floor_columns(spans)
    H, climb, new = P["agent_height"], P["climb"], {}
    get = by_col.get
    for (ix, iz), here in by_col.items():
        for dx, dz in ((1, 0), (0, 1)):
            far = get((ix + 2 * dx, iz + 2 * dz))
            if far is None:
                continue
            mid = (ix + dx, iz + dz)
            floors = get(mid, ())
            for fa, ca, _ in here:
                for fb, cb, _ in far:
                    f, step = (fa, fa - fb) if fa > fb else (fb, fb - fa)
                    if step <= climb:
                        for fm, _, _ in floors:
                            if -climb <= fm - f <= climb:
                                break
                        else:
                            fm = None
                        if fm is not None:
                            continue
                    c = ca if ca < cb else cb
                    if step > climb:   # the end of a ramp: a cell counts its highest point, the edge is lower
                        lo = RAMPS.get(((ix, iz) if fa > fb else (ix + 2 * dx, iz + 2 * dz), round(max(fa, fb))))
                        if lo is None or lo - min(fa, fb) > climb:
                            continue
                        f = (fa + fb) / 2
                    if c - max(fa, fb) < H:
                        continue
                    if step > climb and any(abs(fm - f) <= climb for fm, _, _ in floors):
                        continue
                    if any(hi > max(fa, fb) + 1 and lo < f + H for lo, hi, _ in columns.get(mid, ())):
                        continue   # a wall or a low beam stands in it
                    new.setdefault((mid, round(f)), (f, c))
    for n, ((mid, _), fc) in enumerate(sorted(new.items())):
        spans[(mid[0], mid[1], 100000 + n)] = fc
    return len(new)


NEIGHBOURS = [(1, 0), (-1, 0), (0, 1), (0, -1)]


def floor_columns(spans):
    """{(ix, iz): [(floor, ceiling, span key), ...]}, in the order of 'spans'."""
    by_col = {}
    get = by_col.get
    for key, (fy, cy) in spans.items():
        c = (key[0], key[1])
        here = get(c)       # (tuples: most columns have one floor, a list for it is twice as big)
        by_col[c] = ((fy, cy, key),) if here is None else here + ((fy, cy, key),)
    return by_col


class ColumnStrips:
    """floor_columns(spans).get, for a few points: made for the strips of 16 columns that are asked for, the last 'most'."""

    def __init__(self, spans, most=1000000):
        self.spans, self.most, self.made, self.keys = spans, most, {}, collections.defaultdict(list)
        for k in spans:
            self.keys[k[0] >> 4].append(k)

    def get(self, c, default=()):
        strip = self.made.get(c[0] >> 4)
        if strip is None:
            if len(self.made) >= self.most:
                del self.made[next(iter(self.made))]
            strip = self.made[c[0] >> 4] = floor_columns({k: self.spans[k] for k in self.keys.get(c[0] >> 4, ())})
        return strip.get(c, default)


def link(spans, P, by_col=None, freeze=False, swim=None, swimouts=None):
    """Walk, drop and jump links between neighbouring spans. freeze: the walk links as tuples (in the sets' own order),
    a third of the memory.
    swim: {swim span: (bed, ceiling, surface)} (swim_spans). Two swim spans side by side are one water when their open
    heights share a body's height under water: a two-way link whatever their floors (a swimmer moves up and down).
    From a swim span at the surface, the way up onto a floor (at most swim_exit above the surface) is a jump out of
    the water: {swim span: {floor span}} added to 'swimouts', never a 'jump' (the AI's jump needs the ground)."""
    if by_col is None:
        by_col = floor_columns(spans)
    climb, height, max_drop, jump = P["climb"], P["agent_height"], P["max_drop"], P["jump"]
    adj = collections.defaultdict(tuple if freeze else set)    # two-way walk links
    stair = FIX["stair"]
    drops = collections.defaultdict(set)  # one-way drop links
    jumps = collections.defaultdict(set)  # one-way jump-up links
    get = by_col.get
    sw = swim or {}
    wade, out_max = P.get("wade", 72.0), P.get("wade", 72.0) + P.get("swim_exit", 0.0)
    for key, (fy, cy) in spans.items():
        ix, iz, _ = key
        near = set()
        ks = sw.get(key)
        for dx, dz in NEIGHBOURS:
            col = get((ix + dx, iz + dz))
            if col is None:
                continue
            best_drop = best_y = up = None
            for nfy, ncy, nk in col:
                rise = nfy - fy
                if ks is not None:
                    ns = sw.get(nk)
                    if ns is not None:
                        # the same water (surfaces a step apart at most: not up a waterfall), open from one to the other
                        top = ks[0] if ks[0] > ns[0] else ns[0]
                        if (abs(ks[2] - ns[2]) <= climb and (ks[1] if ks[1] < ns[1] else ns[1]) - top >= height
                                and (ks[2] if ks[2] < ns[2] else ns[2]) - top >= 48.0):
                            near.add(nk)
                            continue
                        if rise >= -climb:
                            continue   # (lower water: a drop, below)
                    elif rise > climb:
                        # out of the water onto a floor: from the surface only (air over it), with the column open
                        # up to a body over the rim
                        if (up is None and rise <= out_max and fy == ks[2] - wade and ks[1] - ks[2] >= 16.0
                                and ncy - nfy >= height and cy - fy >= height + rise):
                            up = nk
                        continue
                if abs(rise) <= climb:
                    # on stairs under a sloping ceiling the two cells' extremes are not above each other: up to 8 units less
                    if (cy if cy < ncy else ncy) - (fy if fy > nfy else nfy) >= height - (min(8.0, abs(rise)) if stair else 0.0):
                        near.add(nk)
                elif rise < 0:
                    if fy - nfy <= max_drop and ncy - fy >= height and (best_drop is None or nfy > best_y):
                        best_drop, best_y = nk, nfy
                # jump up onto a ledge a little higher than a stair step, with head room for the jump
                elif up is None and rise <= jump and ncy - nfy >= height and cy - fy >= height + rise:
                    up = nk
            if best_drop is not None:
                drops[key].add(best_drop)
            if up is not None:
                (jumps if ks is None else swimouts)[key].add(up)
        if near:
            adj[key] = tuple(near) if freeze else near
        if freeze:
            if key in drops:
                drops[key] = tuple(drops[key])
            if key in jumps:
                jumps[key] = tuple(jumps[key])
    return adj, drops, jumps


def high_drops(spans, P, by_col=None):
    """One-way drops higher than max_drop and at most high_drop (Predators and Aliens): from a floor span to the
    first floor below in a neighbouring column (where a body walking off the edge lands), with the column open
    from that floor up to the agent's height above ours. Only where that first floor is beyond max_drop: a lower
    one makes an ordinary drop (link). The opening must take a body: an adult Alien's box (hd_radius) hd_margin past
    the edge, all over open columns (a 16-unit slit between a walkway and a wall is no way down: 2026-12-19 review,
    ~1.5 FAKEDROPs a match; a landing in the first open cell beside the edge of another upper floor kept the box on
    it: 59 more in 25 matches). Across the way, the body goes nearest the edge cell's line with hd_margin to both
    sides where the open run is wide enough, else centred in a run just its width. Returns
    {upper span: {lower span: ((fx, fz) landing in cell units, floor y, (dx, dz))}}: world = origin + f * cs."""
    if by_col is None:
        by_col = floor_columns(spans)
    climb, height, max_drop, high_drop = P["climb"], P["agent_height"], P["max_drop"], P["high_drop"]
    cs, r = P["cs"], P["hd_radius"]
    along = (r + P["hd_margin"]) / cs                                  # the body's centre past the edge, in cells
    deep = max(1, int(math.ceil(along + r / cs)))                     # cells past the edge the body covers
    body = r / cs                                                     # half-width in cells
    gap = P["hd_margin"] / cs
    reach = int(math.ceil(2 * body + gap))                            # how far aside open columns are looked for

    def open_below(col, fy):
        """The highest floor below fy - climb in that column, if it is a high drop and open up past our head."""
        below = None
        for nfy, ncy, nk in by_col.get(col, ()):
            if nfy < fy - climb and (below is None or nfy > by):
                below, by, bc = nk, nfy, ncy
        if below is not None and max_drop < fy - by <= high_drop and bc - fy >= height:
            return below
        return None

    out = collections.defaultdict(dict)
    for key, (fy, cy) in spans.items():
        ix, iz, _ = key
        for dx, dz in NEIGHBOURS:
            below = open_below((ix + dx, iz + dz), fy)
            if below is None:
                continue
            px, pz = -dz, dx   # across the way down
            clear = {j: all(open_below((ix + dx * k + px * j, iz + dz * k + pz * j), fy) is not None
                            for k in range(1, deep + 1)) for j in range(-reach, reach + 1)}
            best = None
            for start in (0, 1, -1):
                if not clear[start]:
                    continue
                a = b = start
                while a - 1 >= -reach and clear[a - 1]:
                    a -= 1
                while b + 1 <= reach and clear[b + 1]:
                    b += 1
                lo, hi = a - 0.5 + body + gap, b + 0.5 - body - gap   # where the centre has the margin both sides
                if lo <= hi:
                    c = min(max(0.0, lo), hi)
                elif b - a + 1 >= 2 * body:
                    c = (a + b) / 2.0
                else:
                    continue
                if best is None or abs(c) < abs(best):
                    best = c
            if best is None:
                continue
            lk = max(1, int(along + 0.5))                             # the cell under the body's centre
            lj = int(math.floor(best + 0.5))
            land = open_below((ix + dx * lk + px * lj, iz + dz * lk + pz * lj), fy)
            fx = ix + 0.5 + dx * (0.5 + along) + px * best
            fz = iz + 0.5 + dz * (0.5 + along) + pz * best
            out[key][below] = ((fx, fz), spans[land][0], (dx, dz))
    return out


KEPT = []   # kept_finder: the graph and spans it last worked for, their function


def kept_finder(adj, keys, P):
    """The nearest kept span ('keys') on foot of a span erosion removed, at most the agent's radius + 1 cell away, or None.
    Remembered from one user to the next (drops, jumps, high drops, climbs, spring jumps) while the graph is the same."""
    if KEPT and KEPT[0] is adj and KEPT[1] is keys:
        return KEPT[2]
    reach = max(1, int(math.ceil(P["agent_radius"] / P["cs"]))) + 1
    memo = {}

    def nearest_kept(start):
        if start in keys:
            return start
        if start in memo:
            return memo[start]
        found, seen, q = None, {start}, collections.deque([(start, 0)])
        while q and found is None:
            k, dist = q.popleft()
            if dist >= reach:
                break       # (breadth first: the rest is as far)
            for nk in adj[k]:
                if nk not in seen:
                    if nk in keys:
                        found = nk
                        break
                    seen.add(nk)
                    q.append((nk, dist + 1))
        memo[start] = found
        return found

    KEPT[:] = [adj, keys, nearest_kept]
    return nearest_kept


def remap_high_drops(hdrops, adj, keys, P):
    """remap_drops for high_drops' output, keeping each pair's landings: {(src, dst): [landing, ...]}."""
    nearest_kept = kept_finder(adj, keys, P)
    out = collections.defaultdict(list)
    for src, targets in hdrops.items():
        s = nearest_kept(src)
        if s is None:
            continue
        for t, land in targets.items():
            d = nearest_kept(t)
            if d is not None and d != s:
                out[(s, d)].append(land)
    return out


class LiftPortal(tuple):
    """A lift between two waypoints: its number, and for each of them (level 0 at rest / 1, floor point beside the platform)."""

    def __new__(cls, centre, lift, a, b):
        self = super().__new__(cls, centre)
        self.lift, self.a, self.b = lift, a, b
        return self


LIFT_JUMP, LIFT_FALL, LIFT_NEAR = 56.0, 200.0, 112.0


def lift_floor(tris, bmin, bmax):
    """The height a rider stands at in a lift's own geometry: the lowest face up near its middle with room above (a cage's
    floor, a slab's top); None when the middle is open."""
    cx, cz = (bmin[0] + bmax[0]) / 2, (bmin[2] + bmax[2]) / 2
    found = collections.Counter()
    for dx, dz in ((0, 0), (-12, -12), (12, 12), (-12, 12), (12, -12)):
        x, z, hits = cx + dx + 0.37, cz + dz + 0.53, []
        for a, b, c in tris:
            d = (b[2] - c[2]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[2] - c[2])
            if abs(d) < 1e-6:
                continue
            u = ((b[2] - c[2]) * (x - c[0]) + (c[0] - b[0]) * (z - c[2])) / d
            v = ((c[2] - a[2]) * (x - c[0]) + (a[0] - c[0]) * (z - c[2])) / d
            if u < 0 or v < 0 or u + v > 1:
                continue
            up = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])
            hits.append((u * a[1] + v * b[1] + (1 - u - v) * c[1], up))
        hits.sort()
        for i, (y, up) in enumerate(hits):
            if up > 0 and (i + 1 == len(hits) or hits[i + 1][0] - y >= 100 or hits[i + 1][0] - y < 0.5 and i + 2 == len(hits)):
                found[round(y, 1)] += 1
                break
    return found.most_common(1)[0][0] if found and found.most_common(1)[0][1] >= 3 else None


def lift_useful(acc):
    """Somebody can get on at one end and off at the other."""
    return any("i" in a[2] and "o" in b[2] for x in (0, 1) for a in acc.get(x, ()) for b in acc.get(1 - x, ()))


def lift_window(lift, bounds, P):
    """The cells around a lift where the floors beside it may be: (x0, x1, z0, z1)."""
    (ox, oz, _, _), cs, bmin, bmax = bounds, P["cs"], lift[2], lift[3]
    r = int(LIFT_NEAR / cs) + 1
    return int((bmin[0] - ox) / cs) - r, int((bmax[0] - ox) / cs) + r, int((bmin[2] - oz) / cs) - r, int((bmax[2] - oz) / cs) + r


def in_windows(spans, windows):
    """For each window of cells (x0, x1, z0, z1), the keys of 'spans' in it, in their order: one pass for all."""
    res, by_cell = [[] for _ in windows], collections.defaultdict(list)
    for (x0, x1, z0, z1), found in zip(windows, res):
        for ix in range(x0, x1 + 1):
            for iz in range(z0, z1 + 1):
                by_cell[ix, iz].append(found)
    if by_cell:
        get = by_cell.get
        for k in spans:
            for found in get((k[0], k[1]), ()):
                found.append(k)
    return res


class AllCells:
    """In the place of 'owner' and 'comp' before there are any: every span is waypoint 0 of area 0."""

    def get(self, k, default=None):
        return 0

    __getitem__ = get


def lift_access(lift, floor, spans, owner, comp, columns, bounds, car, P, near=None):
    """{level: [(waypoint, floor point, ways)]}: floor beside the platform at each end of its travel, one per walk component,
    with a free way for a body from it to the platform's middle ('car': the lift's own columns and bounds). ways: "io" on and
    off; a floor more than a step away is jumped onto (LIFT_JUMP), a lower one only left for ("o"), a higher one only come
    from ("i")."""
    name, how, bmin, bmax, y0, y1 = lift
    ox, oz, cs, H = bounds[0], bounds[1], P["cs"], P["agent_height"]
    (ccols, (cox, coz, _, _)), centre = car, ((bmin[0] + bmax[0]) / 2, (bmin[2] + bmax[2]) / 2)
    if near is None:
        near, = in_windows(spans, [lift_window(lift, bounds, P)])
    cells = [(k, spans[k][0]) for k in near if owner.get(k) is not None]

    def free(p, y, shift):
        n = max(2, int(math.hypot(centre[0] - p[0], centre[1] - p[2]) / 8))
        for i in range(n + 1):
            t = i / n
            x, z, yy = p[0] + (centre[0] - p[0]) * t, p[2] + (centre[1] - p[2]) * t, max(p[1], y)
            for dx in (-13.0, 13.0):
                for dz in (-13.0, 13.0):
                    for lo, hi, _ in columns.get((int((x + dx - ox) / cs), int((z + dz - oz) / cs)), ()):
                        if hi > yy + P["climb"] and lo < yy + H - 8:
                            return False
                    for lo, hi, _ in ccols.get((int((x + dx - cox) / cs), int((z + dz - coz) / cs)), ()):
                        if hi + shift > yy + P["climb"] and lo + shift < yy + H - 24:
                            return False
        return True

    out = {}
    for level, y in ((0, floor), (1, floor + y1 - y0)):
        best = {}
        for k, fy in cells:
            ways = "io" if abs(fy - y) <= LIFT_JUMP else "o" if fy < y else "i"
            if abs(fy - y) > LIFT_FALL:
                continue
            x, z = ox + (k[0] + 0.5) * cs, oz + (k[1] + 0.5) * cs
            d = math.hypot(max(bmin[0] - x, 0, x - bmax[0]), max(bmin[2] - z, 0, z - bmax[2]))
            if not 14 < d <= LIFT_NEAR:
                continue
            # straight in front of the platform's middle rather than at its corner
            side = min(abs(x - centre[0]), abs(z - centre[1]))
            best.setdefault(comp[k], []).append((d + side * 0.5 + (0 if abs(fy - y) <= P["climb"] else 100 if ways == "io" else 300), k, (x, fy, z), ways))
        got = []
        for c, group in best.items():
            for _, k, q, ways in sorted(group)[:90]:
                if free(q, y, y - floor):
                    got.append((owner[k], q, ways))
                    break
        out[level] = got
    return out


class DropPortal(tuple):
    """The (x, y, z) border point on the upper floor of a high drop, plus .land: the point past the edge where a
    body walking off it is clear of every upper floor (high_drops)."""

    def __new__(cls, portal, land):
        obj = super().__new__(cls, portal)
        obj.land = land
        return obj


def slope_links(columns, spans, owner, nodes, comp, edges, bounds, P):
    """Ways over a slope too steep to stand on, between two floors neither of which reaches the other by the ordinary links
    (UMP3 tdm_hellsgate: the Aliens' start cave, over a rim and 60 degrees down): down it for all who bear the fall ('drop', 'hdrop':
    the body walks off the edge and slides), up it for Aliens ('climb': on the slope as on a wall). The straight ways only, from the
    edge to the first floor, with a body's height free over the slope; it may end in a sheer drop."""
    ox, oz, _, _ = bounds
    cs, climb, H, high = P["cs"], P["climb"], P["agent_height"], P["high_drop"]
    g = collections.defaultdict(set)
    for a, b, _, kind in edges:
        g[a].add(b)
        if kind not in ("drop", "jump", "teleport", "swimout", "lift1") and kind not in ONE_WAY_SWIM:
            g[b].add(a)
    scc = strongly_connected(range(len(nodes)), g)
    size = collections.Counter(scc.values())
    floor = collections.defaultdict(list)
    for k in owner:
        floor[(k[0], k[1])].append((spans[k][0], k))
    world = lambda k: (ox + (k[0] + 0.5) * cs, spans[k][0], oz + (k[1] + 0.5) * cs)
    best = {}
    for key, a in owner.items():
        if size[scc[a]] < 12:
            continue
        fy = spans[key][0]
        for dx, dz in NEIGHBOURS:
            y, steep, wall, path = fy, 0, False, []
            for n in range(1, 81):
                c = (key[0] + dx * n, key[1] + dz * n)
                top = max((hi for lo, hi, _ in columns.get(c, ()) if lo <= y + climb and hi <= y + climb), default=None)
                if top is None or fy - top > high or any(
                        lo < max(y, top) + H * 0.75 and hi > max(y, top) + climb for lo, hi, _ in columns[c]):
                    break
                near = [e for e in floor.get(c, ()) if abs(e[0] - min(y, top)) <= climb]
                if near and n == 1:
                    break
                if near and steep >= 2:
                    fall, k = fy - near[0][0], near[0][1]
                    b = owner[k]
                    if climb < fall <= high and scc[a] != scc[b] and size[scc[b]] >= 12:
                        q = (scc[a], scc[b], key[0] // 24, key[1] // 24)
                        if q not in best or (n, fall) < best[q][:2]:
                            best[q] = (n, fall, a, b, key, k, path if not wall else ())
                    break
                wall = wall or y - top > 4.0 * cs    # (a sheer drop on the way: no climb back up along it)
                if y - top >= 0.8 * cs:
                    steep += 1
                elif steep == 0 and n > 3:
                    break
                y = min(y, top)
                path.append((c, y))
    out, done = [], collections.Counter()
    for (sa, sb, _, _), (n, fall, a, b, key, k, path) in sorted(best.items(), key=lambda t: (t[1][:2], t[0])):
        if done[sa, sb] >= 4:
            continue
        done[sa, sb] += 1
        p, land = world(key), world(k)
        out.append((a, b, DropPortal(p, land), "hdrop") if fall > P["max_drop"] else (a, b, p, "drop"))
        d = math.hypot(land[0] - p[0], land[2] - p[2])
        normal = ((land[0] - p[0]) / d, (land[2] - p[2]) / d)
        if fall <= P["max_climb"] and path:
            (cx, cz), y = path[min(1, len(path) - 1)]
            out.append((b, a, ClimbPortal((ox + (cx + 0.5) * cs, y, oz + (cz + 0.5) * cs), land, p, normal), "climb"))
    return out


def high_drop_links(hdrops, owner, spans, edges, bounds, P, nodes):
    """'hdrop' edges between waypoint areas joined by high drops, where no other edge joins them already: per area
    pair, the border span nearest the middle of the two waypoints (as cluster() places drop portals)."""
    ox, oz, _, _ = bounds
    cs = P["cs"]
    # the links a Predator may take already (an alien's climb down the same wall is not one)
    have = ({(a, b) for a, b, _, kind in edges if kind in ("walk", "ladder", "drop", "jump")} |
            {(b, a) for a, b, _, kind in edges if kind in ("walk", "ladder")})

    def world(key):
        ix, iz, _ = key
        return (ox + (ix + 0.5) * cs, spans[key][0], oz + (iz + 0.5) * cs)

    def land_world(land):
        (fx, fz), fy, _ = land
        return (ox + fx * cs, fy, oz + fz * cs)

    portals = {}
    for (k, nk), lands in hdrops.items():
        if k not in owner:
            continue
        a = owner[k]
        b = owner.get(nk)
        if b is not None and b != a and (a, b) not in have:
            portals.setdefault((a, b), []).append((k, lands))
    out = []
    for (a, b), border in sorted(portals.items()):
        ax, _, az = nodes[a]
        bx, _, bz = nodes[b]
        mx, mz = (ax + bx) / 2, (az + bz) / 2
        best, lands = min(border, key=lambda e: (world(e[0])[0] - mx) ** 2 + (world(e[0])[2] - mz) ** 2)
        p = world(best)
        land = min((land_world(l) for l in lands), key=lambda q: (q[0] - p[0]) ** 2 + (q[2] - p[2]) ** 2)
        out.append((a, b, DropPortal(p, land), "hdrop"))
    return out


def climb_pairs(spans, P, lo=None, hi=None, head=40.0, by_col=None):
    """Wall climbs for Aliens: (floor span, ledge span) neighbour pairs where the ledge is higher than a jump
    and at most max_climb above the floor, with room on the ledge and open space in front of the wall up to
    above the lip (the floor span's own ceiling). With lo/hi/head: the same for other rises (spring jumps:
    the whole body must get above the lip, head = agent height)."""
    lo = P["jump"] if lo is None else lo
    hi = P["max_climb"] if hi is None else hi
    if by_col is None:
        by_col = floor_columns(spans)
    height = P["agent_height"]
    pairs = []
    get = by_col.get
    for key, (fy, cy) in spans.items():
        ix, iz, _ = key
        for dx, dz in NEIGHBOURS:
            for nfy, ncy, nk in get((ix + dx, iz + dz), ()):
                if lo < nfy - fy <= hi and ncy - nfy >= height and cy >= nfy + head:
                    pairs.append((key, nk))
    return pairs


def slick_pairs(pairs, slick, plain, spans, bounds, P):
    """The climb_pairs whose wall carries SURF_NOWALLWALK where a climbing Alien would hold on to it: the game lets it fall
    (UMP3 dm_bw.alley+4years, dm_bw.lv908short: 9 of 9 such climbs failed, bots stood pushing the wall). slick, plain:
    triangles of the faces with and without the flag. The first face a level ray from the floor side meets counts, from
    a jump's height up to the lip, every 16 units; two slick ones are enough."""
    ox, oz, _, _ = bounds
    cs = P["cs"]
    index, near = {}, set()
    for tris, flag in ((slick, True), (plain, False)):
        for a, b, c in tris:
            ux, uy, uz, vx, vy, vz = b[0] - a[0], b[1] - a[1], b[2] - a[2], c[0] - a[0], c[1] - a[1], c[2] - a[2]
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            ln = math.sqrt(nx * nx + ny * ny + nz * nz)
            if ln == 0 or abs(ny) > 0.5 * ln:
                continue
            nx, ny, nz = nx / ln, ny / ln, nz / ln
            xs, zs = (a[0], b[0], c[0]), (a[2], b[2], c[2])
            t = (a, (ux, uy, uz), (vx, vy, vz), (nx, ny, nz), flag)
            for ix in range(int((min(xs) - ox) // cs) - 1, int((max(xs) - ox) // cs) + 2):
                for iz in range(int((min(zs) - oz) // cs) - 1, int((max(zs) - oz) // cs) + 2):
                    if not flag and (ix, iz) not in near:
                        continue
                    if len(tris) and abs(nx * (ox + (ix + 0.5) * cs - a[0]) + nz * (oz + (iz + 0.5) * cs - a[2])) > \
                            cs * 1.5 + abs(ny) * (max(a[1], b[1], c[1]) - min(a[1], b[1], c[1])):
                        continue
                    index.setdefault((ix, iz), []).append(t)
                    if flag:
                        near.add((ix, iz))

    def first(px, py, pz, dx, dz, reach):
        # the nearest face turned to a level ray (Moller-Trumbore)
        best = None
        for a, u, v, n, flag in index.get((int((px + dx * cs - ox) // cs), int((pz + dz * cs - oz) // cs)), ()):
            if n[0] * dx + n[2] * dz > -0.3:
                continue
            hx, hy, hz = -dz * v[1], dz * v[0] - dx * v[2], dx * v[1]
            det = u[0] * hx + u[1] * hy + u[2] * hz
            if abs(det) < 1e-9:
                continue
            sx, sy, sz = px - a[0], py - a[1], pz - a[2]
            uu = (sx * hx + sy * hy + sz * hz) / det
            if uu < 0 or uu > 1:
                continue
            qx, qy, qz = sy * u[2] - sz * u[1], sz * u[0] - sx * u[2], sx * u[1] - sy * u[0]
            vv = (dx * qx + dz * qz) / det
            if vv < 0 or uu + vv > 1:
                continue
            d = (v[0] * qx + v[1] * qy + v[2] * qz) / det
            if 0 <= d <= reach and (best is None or d < best[0]):
                best = (d, flag)
        return bool(best and best[1])
    out = set()
    for k, nk in pairs:
        if (k[0], k[1]) not in near and (nk[0], nk[1]) not in near:
            continue
        dx, dz = nk[0] - k[0], nk[1] - k[1]
        fy, ty = spans[k][0], spans[nk][0]
        px, pz = ox + (k[0] + 0.5 - 0.5 * dx) * cs + 0.31 * dz, oz + (k[1] + 0.5 - 0.5 * dz) * cs + 0.31 * dx
        y, n = min(fy + 72.0, ty - 24.0), 0
        while y < ty and n < 2:
            n += first(px, y, pz, dx, dz, cs * 2.0)
            y += 16.0
        if n == 2:
            out.add((k, nk))
    return out


SWIM_GRIP = 40.0   # where an Alien that jumps out of the water takes hold of the wall, over the surface (its centre; the jump lifts a
                   # Drone's feet 13 to 28 over the surface, a Runner's 50: measured 2026-12-25, evac_london_sewer, 9thcmd_evac_subway_beta)
SWIM_STAND = 130.0   # a Predalien (140 tall) stands on a bed this deep and does not swim: no jump out of the water, it climbs


def bare_pairs(pairs, columns, spans, P):
    """The climb_pairs without a wall at the foot: the ledge's edge begins higher than a wall-walking Alien (62) over the floor. It ran to
    and fro under the ledge until the bot gave the link up (measured on five UMP3 maps: 29 of 41 such climbs failed, 7 of 39 with a whole
    wall). Returns (those, the ones whose wall has a gap of more than NO_WALL further up)."""
    solid, bare, gappy = {}, set(), set()

    def runs(c):
        r = solid.get(c)
        if r is None:
            r = solid[c] = sorted((s[0], s[1]) for s in columns.get(c, ()))
        return r
    for pair in pairs:
        k, nk = pair
        dx, dz = nk[0] - k[0], nk[1] - k[1]
        at, top = spans[k][0] + P["climb"], spans[nk][0] - 8.0
        foot, gap = None, 0.0
        # (a face on the border of two cells may fill either of them, and there is nothing behind it: solids are hollow)
        for lo, hi in sorted(runs((k[0], k[1])) + runs((nk[0], nk[1])) + runs((nk[0] + dx, nk[1] + dz))):
            if hi <= at:
                continue
            if at >= top:
                break
            if foot is None:
                foot = lo - spans[k][0]
            gap = max(gap, min(lo, top) - at)
            at = hi
        if foot is None or foot > 64.0:
            bare.add(pair)
        elif max(gap, top - at) > NO_WALL:
            gappy.add(pair)
    return bare, gappy


def pocket_exits(nodes, edges, spare, valued=()):
    """The climbs that cannot begin (bare_pairs, wetfoot) which stay, as the last resort: out of a pocket Aliens have no other way out of
    (UMP3 rumble1fx's pool), into the rest of the map. A pocket: less than a tenth of the largest area can be reached from it.
    FIX bigpocket: or an area of any size with no way to the main one, that with the most start points and items (the largest may be
    the roofs around the map, which go later: UMP3 dm_trollfort) (UMP3 rfw_hadleys_hope: a basement of 766 waypoints of 9389
    with a ladder shaft for its only way up: no Alien of about 90 came out again; Survivor's mutants spent the round there)."""
    graph = collections.defaultdict(set)
    for a, b, p, kind in edges:
        if kind in ("ladder", "spring", "lift", "lift1", "cabin", "teleport") or getattr(p, "brk", None):
            continue
        graph[a].add(b)
        if kind == "walk":
            graph[b].add(a)
    scc = strongly_connected(range(len(nodes)), graph)
    sizes = collections.Counter(scc[n] for n in range(len(nodes)))
    # (Counter of a dict: the highest component number, not the size of the largest; kept, tests measured with it)
    limit = max(60, max(collections.Counter(scc).values(), default=0) // 10)
    to_main = set()
    if FIX["bigpocket"] and sizes:
        held = collections.Counter(scc[n] for n in valued)
        main, back = max(sizes, key=lambda c: (held[c], sizes[c])), collections.defaultdict(list)
        for a, bs in list(graph.items()):
            for b in bs:
                back[b].append(a)
        todo = [n for n in range(len(nodes)) if scc[n] == main]
        to_main.update(todo)
        while todo:
            for m in back[todo.pop()]:
                if m not in to_main:
                    to_main.add(m)
                    todo.append(m)
    memo = {}

    def wide(n):   # does it lead on to 'limit' waypoints?
        if n not in memo:
            seen, todo = {n}, [n]
            while todo and len(seen) < limit:
                for m in graph[todo.pop()]:
                    if m not in seen:
                        seen.add(m)
                        todo.append(m)
            memo[n] = len(seen) >= limit
        return memo[n]
    return [e for e in spare if not wide(e[0]) and wide(e[1]) or to_main and e[0] not in to_main and e[1] in to_main]


class ClimbPortal(tuple):
    """The (x, y, z) wall point of a climb edge (on the wall face below the lip), plus the floor point in
    front of the wall, the point on the ledge, and the wall's horizontal normal (nx, nz)."""

    def __new__(cls, wall, foot, top, normal):
        obj = super().__new__(cls, wall)
        obj.foot, obj.top, obj.normal = foot, top, normal
        return obj


def climb_links(pairs, spans_all, adj_all, keys, spans, owner, nodes, bounds, P, kind="climb", up=True, last=()):
    """One-way 'climb' edges (Aliens only) between waypoint areas joined by climbable walls: per area pair,
    the wall spot nearest the middle of the two waypoints. kind="spring": the same spots as one-way spring-jump
    edges (Predators), without the way down (drops do that). up=False: the ways down only. last: pairs to take only where an area
    pair has no other."""
    ox, oz, _, _ = bounds
    cs = P["cs"]
    nearest_kept = kept_finder(adj_all, keys, P)

    def world(key):
        return (ox + (key[0] + 0.5) * cs, spans[key][0], oz + (key[1] + 0.5) * cs)

    best = {}
    for k, nk in pairs:
        ka, kb = nearest_kept(k), nearest_kept(nk)
        if ka is None or kb is None:
            continue
        a, b = owner.get(ka), owner.get(kb)
        if a is None or b is None or a == b:
            continue
        fx, fz = ox + (k[0] + 0.5) * cs, oz + (k[1] + 0.5) * cs
        tx, tz = ox + (nk[0] + 0.5) * cs, oz + (nk[1] + 0.5) * cs
        fy, ty = spans_all[k][0], spans_all[nk][0]
        normal = ((fx - tx) / cs, (fz - tz) / cs)        # out of the wall, towards the floor side
        face = ((fx + tx) / 2.0, (fz + tz) / 2.0)
        wall = (face[0] + normal[0], max(ty - 32.0, fy + 8.0), face[1] + normal[1])
        mx, mz = (nodes[a][0] + nodes[b][0]) / 2.0, (nodes[a][2] + nodes[b][2]) / 2.0
        d = (face[0] - mx) ** 2 + (face[1] - mz) ** 2 + (1e9 if (k, nk) in last else 0.0)
        if (a, b) not in best or d < best[(a, b)][0]:
            best[(a, b)] = (d, ClimbPortal(wall, world(ka), world(kb), normal))
    out = []
    for (a, b), (_, p) in best.items():
        if up:
            out.append((a, b, p, kind))
        if kind != "climb":
            continue
        # the same wall downwards: from the ledge onto the wall below the lip, then down to the floor
        out.append((b, a, ClimbPortal(tuple(p), p.top, p.foot, p.normal), "climbdown"))
    return out


def narrow_ways(spans_all, kept, adj, limit=10):
    """Passages two cells wide (32 to 47 units, the body is 32): erosion closes them. Returns the spans to put back along
    the shortest way through each one that joins two walk areas nothing else joins on foot."""
    comp = components(kept, adj)
    size = collections.Counter(comp.values())

    def fits(k):
        # a 2x2 block of linked floors around a corner of this cell holds the body
        ix, iz, _ = k
        near = {(n[0] - ix, n[1] - iz): n for n in adj[k]}
        for sx in (1, -1):
            a = near.get((sx, 0))
            if a is None:
                continue
            for sz in (1, -1):
                b = near.get((0, sz))
                if b is None:
                    continue
                if any(c in adj[b] for c in adj[a] if c[0] == ix + sx and c[1] == iz + sz):
                    return True
        return False
    root = {c: c for c in size}

    def find(c):
        while root[c] != c:
            root[c] = root[root[c]]
            c = root[c]
        return c
    prev, src, q = {}, {}, collections.deque()
    for k in kept:
        if size[comp[k]] >= 40 and any(n not in kept for n in adj[k]):
            src[k], prev[k] = comp[k], None
            q.append((k, 0))
    add, ways = set(), 0
    memo = {}
    while q:
        k, d = q.popleft()
        for n in adj[k]:
            if n in kept and n not in src:
                continue
            if n in src:
                if find(src[n]) != find(src[k]):
                    root[find(src[n])] = find(src[k])
                    ways += 1
                    for e in (k, n):
                        while e is not None:
                            if e not in kept:
                                add.add(e)
                            e = prev[e]
                continue
            if d >= limit:
                continue
            ok = memo.get(n)
            if ok is None:
                ok = memo[n] = fits(n)
            if ok:
                src[n], prev[n] = src[k], k
                q.append((n, d + 1))
    return add, ways


def gap_jumps(nodes, edges, owner, spans, columns, bounds, P, links=None):
    """One-way running jumps over a gap ('jump' edges: the AI's jump glides to the waypoint in an arc a quarter of its length
    high), only between areas that do not lead to each other already. The body's path must be free of walls. links: only between
    the areas of these pairs of waypoints, of any size, the three shortest each way (--fix crategap; also returns the pairs joined)."""
    ox, oz, _, _ = bounds
    cs, H = P["cs"], P["agent_height"]
    g = collections.defaultdict(set)
    for a, b, _, kind in edges:
        if kind in ("climb", "climbdown", "spring", "hdrop"):
            continue
        g[a].add(b)
        if kind not in ("drop", "jump", "teleport", "swimout"):
            g[b].add(a)
    scc = strongly_connected(range(len(nodes)), g)
    size = collections.Counter(scc[n] for n in range(len(nodes)))
    grid, R = collections.defaultdict(list), P["gap_jump"] + 96.0
    rise_max = P["jump"] + 32
    wanted = {q for a, b in links or () for q in ((scc[a], scc[b]), (scc[b], scc[a])) if scc[a] != scc[b]}
    ends = {c for q in wanted for c in q}
    # Out of a ledge of a few waypoints, though, that nothing leads out of (UMP3 dm_overwatch: 7 ledges under the start decks, below
    # a lip 32 high and 63 degrees steep: Marines that fell there found no path and were taken away). Never on to it.
    nook = {scc[n] for n in range(len(nodes)) if 2 <= size[scc[n]] < 6} if FIX["nookout"] and links is None else set()
    nook -= {scc[a] for a in list(g) for b in g[a] if scc[a] != scc[b]}
    for n, (x, y, z) in enumerate(nodes):
        if size[scc[n]] >= 6 or scc[n] in nook if links is None else scc[n] in ends:     # not from or to a ledge or a crate top of a few waypoints
            grid[int(x // R), int(z // R)].append(n)
    pairs = []
    for (gx, gz), group in grid.items():
        near = [n for dx in (-1, 0, 1) for dz in (-1, 0, 1) for n in grid.get((gx + dx, gz + dz), ())]
        others = {}     # part -> the waypoints near that are not of it
        for a in group:
            ax, ay, az = nodes[a]
            rest = others.get(scc[a])
            if rest is None:
                rest = others[scc[a]] = [(b, *nodes[b]) for b in near if scc[b] != scc[a] and scc[b] not in nook]
            for b, bx, by, bz in rest:
                if -260 <= by - ay <= rise_max and math.hypot(bx - ax, bz - az) <= R and b not in g[a] and (links is None or (scc[a], scc[b]) in wanted):
                    pairs.append((a, b))
    if not pairs:
        return [] if links is None else ([], set())
    mine = collections.defaultdict(list)
    want = {a for a, _ in pairs}
    for k, o in owner.items():
        if o in want:
            mine[o].append((ox + (k[0] + 0.5) * cs, spans[k][0], oz + (k[1] + 0.5) * cs))

    # (FIX gapmid) the body, 28 wide, covers up to three cells: a wall that crosses the grid at 45 degrees fills one cell in each
    # row and passed between the corners' cells (dm_bw.arenas -992 -128 1120: 'jumps' through two walls 158 apart)
    sides = (-14.0, 0.0, 14.0) if FIX["gapmid"] else (-14.0, 14.0)

    def free(p, q):
        d = math.dist(p, q)
        n = max(2, int(d / 8.0))
        seen, get, half = set(), columns.get, P["climb"] * 0.5
        (px, py, pz), (qx, qy, qz) = p, q
        flat = math.hypot(px - qx, pz - qz)
        # most jumps hit a wall: some points of the way first. 'seen' gives a cell one height for each 4 units: 5 inside the
        # wall, the way below finds it too
        for i in (n // 2, n, n // 4 + 1, 3 * n // 4):
            t = i / n
            x, y, z = px + (qx - px) * t, py + (qy - py) * t, pz + (qz - pz) * t
            y += math.sin(math.pi * t) * d * 0.25 * flat / d
            low, high = y + half + 5.01, y + H - 5.01
            for ix in (int((x + -14.0 - ox) / cs), int((x + 14.0 - ox) / cs)):
                for iz in (int((z + -14.0 - oz) / cs), int((z + 14.0 - oz) / cs)):
                    for lo, hi, _ in get((ix, iz), ()):
                        if hi > low and lo < high:
                            return False
        for i in range(1, n + 1):
            t = i / n
            x, y, z = px + (qx - px) * t, py + (qy - py) * t, pz + (qz - pz) * t
            y += math.sin(math.pi * t) * d * 0.25 * flat / d
            low, high, level = y + half, y + H, int(y) >> 2
            for ix in [int((x + s - ox) / cs) for s in sides]:
                for iz in [int((z + s - oz) / cs) for s in sides]:
                    c = (ix, iz, level)
                    if c in seen:
                        continue
                    seen.add(c)
                    for lo, hi, _ in get((ix, iz), ()):
                        if hi > low and lo < high:
                            return False
        return True

    top, runs = P["jump"], collections.defaultdict(list)
    box, longest = {}, P["gap_jump"] + 1.0
    for a, pts in mine.items():
        xs, ys, zs = zip(*pts)
        box[a] = min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)
    for n, (a, b) in enumerate(pairs):
        qx, qy, qz = nodes[b]
        if a not in box:
            continue    # a waypoint clear_legs added: it has no cells of its own
        x0, x1, y0, y1, z0, z1 = box[a]
        if (qx - x1 > longest or x0 - qx > longest or qz - z1 > longest or z0 - qz > longest
                or qy - y1 > top or qy - y0 < -200):
            continue    # none of a's cells is near enough, or at a height to jump from
        for i, (d2, p) in enumerate(heapq.nsmallest(3, [((p[0] - qx) ** 2 + (p[2] - qz) ** 2, p) for p in mine[a]], key=lambda e: e[0])):
            rise, d = qy - p[1], math.hypot(p[0] - qx, p[2] - qz)
            if not -200 <= rise <= top:
                continue
            reach = P["gap_jump"] * (1.0 if rise <= 0 else (550 + math.sqrt(max(0.0, 302500 - 4000 * rise))) / 1100)
            if cs * 1.5 < d <= reach:
                runs[a, scc[b]].append((d, n, i, b, p))
    out = []
    for (a, _), c in runs.items():
        c.sort(key=lambda e: e[:3])
        hit = next(((d, n, b, p) for d, n, _, b, p in c if free(p, nodes[b])), None)
        if hit:
            out.append((hit[0], hit[1], a, hit[2], hit[3]))
    out.sort(key=lambda e: e[:2])
    if nook:
        print(f"ledges that led nowhere: {len(nook)}, with a jump out now {len({scc[e[2]] for e in out if scc[e[2]] in nook})}")
    if links is not None:
        n = collections.Counter()
        out = [e for e in out if n.update([(scc[e[2]], scc[e[3]])]) or n[scc[e[2]], scc[e[3]]] <= 3]
        return [(a, b, p, "jump") for _, _, a, b, p in out], {(a, b) for a, b in links if (scc[a], scc[b]) in n}
    return [(a, b, p, "jump") for _, _, a, b, p in out]


def wall_in(col_floor, col_solid, f, P):
    """Whether a column stops a body whose feet are at height f: no floor near that height, and something solid there."""
    for fy, _, _ in col_floor or ():
        if abs(fy - f) <= P["climb"] + 16.0:
            return False
    lo_, hi_ = f + P["climb"], f + P["agent_height"] - 8.0
    return any(hi > lo_ and lo < hi_ for lo, hi, _ in col_solid or ())


def cut_corners(spans, by_col, columns, P):
    """A cell whose diagonal neighbour is a wall: the corner stands 8 units from its middle, inside the body (erode()
    looks at the four sides only). Bots pushed against such corners all over the maps. Returns the spans to drop."""
    gone = []
    near, low, high = P["climb"] + 16.0, P["climb"], P["agent_height"] - 8.0     # wall_in(), in line
    get, solid = by_col.get, columns.get
    for key, (f, _) in spans.items():
        ix, iz, _ = key
        for c in ((ix + 1, iz + 1), (ix + 1, iz - 1), (ix - 1, iz + 1), (ix - 1, iz - 1)):
            for e in get(c, ()):
                if -near <= e[0] - f <= near:
                    break
            else:
                lo_, hi_ = f + low, f + high
                for lo, hi, _ in solid(c, ()):
                    if hi > lo_ and lo < hi_:
                        gone.append(key)
                        break
                else:
                    continue
                break
    return gone


def clear_legs(nodes, edges, owner, seeds, spans, adj, spans_all, columns, bounds, P, swim=(), leaves=(), drops=None):
    """Bots run straight from waypoint to portal to waypoint, and only the cells' middles are known to take a body: an
    oblique leg may cut a corner. Walk links whose two legs are not clear get another portal between the same two
    waypoints, or waypoints of their own along the cells. Half-width 23.5 (a standing adult Alien: 24), else 15.
    leaves: {column: [(bottom, top)]} of the doors that stand there once open (door_room).
    drops: {upper span: lower spans}. A bot runs from a drop's portal straight to the lower waypoint too: into a wall beside
    the ledge (UMP3 rumble1fx 1313 -> 1183), or nowhere when that waypoint lies under the ledge (weyland 4487 -> 4486).
    Such a drop gets another portal, else a waypoint of its own where it lands."""
    ox, oz, _, _ = bounds
    cs = P["cs"]
    memo, windows = {}, {}      # memo: whether a cell is a wall at a height, 16 x 16 cells in a block (1 no, 2 yes)
    # the floors of a cell: spans_all's 0, 1, ... for its solids; the few with other numbers (cracks, water) listed here
    others = collections.defaultdict(list)
    for (ix, iz, k), v in spans_all.items():
        if k >= 100:
            others[ix, iz].append(v[0])
    near, low, high = P["climb"] + 16.0, P["climb"], P["agent_height"] - 8.0

    def wall(ix, iz, f):        # wall_in()
        if (ix, iz) in leaves and any(y0 < f + P["agent_height"] and y1 > f + P["climb"] for y0, y1 in leaves[ix, iz]):
            return 2
        solid = columns.get((ix, iz))
        if solid is None:
            return 1
        for fy in others.get((ix, iz), ()):
            if abs(fy - f) <= near:
                return 1
        for k in range(min(len(solid), 100)):
            v = spans_all.get((ix, iz, k))
            if v is not None and abs(v[0] - f) <= near:
                return 1
        lo_, hi_ = f + low, f + high
        for lo, hi, _ in solid:
            if hi > lo_ and lo < hi_:
                return 2
        return 1

    def fits(x0, x1, z0, z1, level, f):
        for ix in range(x0, x1 + 1):
            for iz in range(z0, z1 + 1):
                k = ((ix >> 4) * 1048576 + (iz >> 4)) * 1048576 + level
                block = memo.get(k)
                if block is None:
                    block = memo[k] = bytearray(256)
                i = (ix & 15) << 4 | iz & 15
                w = block[i]
                if not w:
                    w = block[i] = wall(ix, iz, f)
                if w == 2:
                    return False
        return True

    def clear(p, q, r):
        (px, py, pz), (qx, qy, qz) = p, q
        dx, dy, dz = qx - px, qy - py, qz - pz
        n = int(math.hypot(dx, dz) / 6) + 1
        for i in range(n + 1):
            x, z, f = px + dx * i / n, pz + dz * i / n, py + dy * i / n
            x0, x1, z0, z1, level = int((x - r - ox) / cs), int((x + r - ox) / cs), int((z - r - oz) / cs), int((z + r - oz) / cs), round(f / 4)
            window = (((x0 * 1048576 + z0) * 1048576 + level) * 8 + x1 - x0) * 8 + z1 - z0
            free = windows.get(window)      # (the same cells at the same height: the same answer, they are in 'memo')
            if free is None:
                if len(windows) >= 200000:
                    windows.clear()
                free = windows[window] = fits(x0, x1, z0, z1, level, f)
            if not free:
                return False
        return True

    def world(k):
        return (ox + (k[0] + 0.5) * cs, spans[k][0], oz + (k[1] + 0.5) * cs)

    bad = {}
    for i, (a, b, p, kind) in enumerate(edges):
        if kind == "walk" and seeds[a] not in swim and seeds[b] not in swim and not (clear(nodes[a], p, 23.5) and clear(p, nodes[b], 23.5)):
            bad[(a, b)] = i
    border = collections.defaultdict(list)
    if bad:
        for k in owner:
            for nk in adj.get(k, ()):
                e = (owner[k], owner.get(nk))
                if e in bad:
                    border[e].append(k)
    moved = split = left = 0
    gone, extra = set(), []

    def way(src, dst, within):
        prev, q = {src: None}, collections.deque([src])
        while q:
            k = q.popleft()
            if k == dst:
                out = []
                while k is not None:
                    out.append(k)
                    k = prev[k]
                return out[::-1]
            for nk in adj.get(k, ()):
                if nk not in prev and owner.get(nk) in within:
                    prev[nk] = k
                    q.append(nk)
        return None

    for (a, b), i in bad.items():
        na, nb, p = nodes[a], nodes[b], edges[i][2]
        cand = sorted((world(k) for k in border[(a, b)]), key=lambda w: math.dist(w, na) + math.dist(w, nb))
        best = next((w for w in cand if clear(na, w, 23.5) and clear(w, nb, 23.5)), None)
        if best is not None:
            edges[i] = (a, b, best, "walk")
            moved += 1
            continue
        cells = way(seeds[a], seeds[b], (a, b))
        if cells is None:
            left += 1
            continue
        pts, k = [cells[0]], 0
        while k < len(cells) - 1:   # the farthest cell seen from this one, narrow places with the smaller body
            n = next((j for r in (23.5, 15.0) for j in range(len(cells) - 1, k + 1, -1)
                      if clear(world(cells[k]), world(cells[j]), r)), k + 1)
            pts.append(cells[n])
            k = n
        if len(pts) == 2:   # clear for the small body only: straight, no better way
            edges[i] = (a, b, world(cells[len(cells) // 2]), "walk") if not (clear(na, p, 15.0) and clear(p, nb, 15.0)) else edges[i]
            left += 1
            continue
        if len(pts) == 3:
            edges[i] = (a, b, world(pts[1]), "walk")
            moved += 1
            continue
        gone.add(i)
        split += 1
        last = a
        for j in range(1, len(pts) - 1, 2):   # portal, waypoint, portal, ...
            if j + 1 >= len(pts) - 1:
                extra.append((last, b, world(pts[j]), "walk"))
                last = b
                break
            nodes.append(world(pts[j + 1]))
            extra.append((last, len(nodes) - 1, world(pts[j]), "walk"))
            last = len(nodes) - 1
        if last != b:
            extra.append((last, b, world(pts[-2]), "walk"))
    res = (len(bad), moved, split, left)
    if drops:
        def floor(x, z, f):
            ix, iz = int((x - ox) / cs), int((z - oz) / cs)
            return any(abs(fy - f) <= P["climb"] for fy in others.get((ix, iz), ())) or any(
                k_ in spans_all and abs(spans_all[k_][0] - f) <= P["climb"] for k_ in ((ix, iz, k) for k in range(min(len(columns.get((ix, iz), ())), 100))))

        def off(p, q):
            """from p straight to q: past the ledge's end (before q), with room for the body until it is over it"""
            d, s = math.hypot(q[0] - p[0], q[2] - p[2]), 0.0
            while s < d and floor(p[0] + (q[0] - p[0]) * s / d, p[2] + (q[2] - p[2]) * s / d, p[1]):
                s += 8.0
            if s >= d:
                return False
            e = min(1.0, (s + 40.0) / d)
            return clear(p, (p[0] + (q[0] - p[0]) * e, p[1], p[2] + (q[2] - p[2]) * e), 15.0)
        def beside(t):
            """the lower floor's cells up to three from this one, the nearest first"""
            ix, iz = int((t[0] - ox) / cs), int((t[2] - oz) / cs)
            return [world(k_) for _, k_ in sorted((dx * dx + dz * dz, k_) for dx in range(-3, 4) for dz in range(-3, 4)
                                                  for k_ in ((ix + dx, iz + dz, k) for k in range(min(len(columns.get((ix + dx, iz + dz), ())), 100)))
                                                  if (dx or dz) and k_ in owner and abs(spans[k_][0] - t[1]) <= P["climb"])]
        blind = {(a, b): i for i, (a, b, p, kind) in enumerate(edges) if kind == "drop" and i not in gone and
                 seeds[a] not in swim and seeds[b] not in swim and not off(p, nodes[b])}
        pairs = collections.defaultdict(list)
        for k, ts in drops.items() if blind else ():
            for t in ts:
                e = (owner.get(k), owner.get(t))
                if e in blind:
                    pairs[e].append((world(k), world(t)))
        aside = own = stay = 0
        lands = {}
        for (a, b), i in blind.items():
            na, nb = nodes[a], nodes[b]
            cand = sorted(pairs[a, b], key=lambda w: math.dist(w[0], na) + math.dist(w[1], nb))
            best = next((w for w, _ in cand if off(w, nb) and clear(na, w, 15.0)), None)
            if best is not None:
                edges[i] = (a, b, best, "drop")
                aside += 1
                continue
            best = next(((w, t) for w, t in cand if clear(na, w, 15.0) and off(w, t) and clear(t, nb, 15.0)), None)
            if best is None:    # (the cell under the ledge may be too near a wall of the upper floor: one further off)
                best = next(((w, t) for w, t0 in cand if clear(na, w, 15.0) for t in beside(t0) if off(w, t) and clear(t, nb, 15.0)), None)
            if best is None:
                stay += 1
                if DEBUG_DROPS:
                    p = edges[i][2]
                    print(f"  drop {a} -> {b} at {p[0]:.0f} {p[1]:.0f} {p[2]:.0f} to {nb[0]:.0f} {nb[1]:.0f} {nb[2]:.0f}: {len(cand)} places,",
                          [(clear(na, w, 15.0), off(w, t), clear(t, nb, 15.0), tuple(round(v) for v in w), tuple(round(v) for v in t)) for w, t in cand[:3]])
                continue
            w, t = best
            if (t, b) not in lands:
                nodes.append(t)
                lands[t, b] = len(nodes) - 1
                extra.append((len(nodes) - 1, b, tuple((t[j] + nb[j]) / 2 for j in (0, 1, 2)), "walk"))
            extra.append((a, lands[t, b], w, "drop"))
            gone.add(i)
            own += 1
        print(f"drops that lead against a wall or nowhere: {len(blind)} (portal moved {aside}, landing added {own}, left {stay})")
    return [e for i, e in enumerate(edges) if i not in gone] + extra, res


def erode(spans, adj, P):
    """Drop spans closer than the agent radius to a wall or ledge (a span missing a walk link in some direction)."""
    radius_cells = max(1, int(math.ceil(P["agent_radius"] / P["cs"])))
    dist = {}
    q = collections.deque()
    for key in spans:
        if len(adj[key]) < 4:
            dist[key] = 0
            q.append(key)
    while q:
        key = q.popleft()
        d = dist[key] + 1
        if d >= radius_cells:
            break       # (breadth first: what follows is no nearer)
        for nk in adj[key]:
            if nk not in dist:
                dist[nk] = d
                q.append(nk)
    return {k: v for k, v in spans.items() if k not in dist}


def keep_walkways(spans, spans_all, adj, columns, P):
    """A walkway 2 cells wide with open air on a side takes the 32-wide body (only a wall needs the agent's radius),
    and erode() drops it whole: keep its row on the open side. Returns the number of cells kept."""
    kept = {}

    def linked(key, dx, dz):
        return next((n for n in adj[key] if n[0] == key[0] + dx and n[1] == key[1] + dz), None)

    def open_air(ix, iz, f):
        return not any(hi > f + P["climb"] and lo < f + P["agent_height"] for lo, hi, _ in columns.get((ix, iz), ()))

    for key, (f, _) in spans_all.items():
        if key in spans or len(adj[key]) > 3:
            continue
        for dx, dz in ((1, 0), (0, 1)):
            other = linked(key, dx, dz)
            if (other is not None and other not in spans and linked(key, -dx, -dz) is None and linked(other, dx, dz) is None
                    and linked(key, dz, dx) is not None and linked(key, -dz, -dx) is not None):
                row = (key if open_air(key[0] - dx, key[1] - dz, f) else
                       other if open_air(other[0] + dx, other[1] + dz, f) else None)
                if row is not None:
                    kept[row] = spans_all[row]
                    break
    spans.update(kept)
    return len(kept)


def remap_drops(drops, adj, keys, P):
    """Drop links start and end on ledge cells that erosion removes; move both ends to the nearest kept span."""
    nearest_kept = kept_finder(adj, keys, P)
    out = collections.defaultdict(set)
    for src, targets in drops.items():
        s = nearest_kept(src)
        if s is None:
            continue
        for t in targets:
            d = nearest_kept(t)
            if d is not None and d != s:
                out[s].add(d)
    return out


def components(keys, adj, within=None):
    """within: the same keys in something quick to look in, when 'keys' is a list."""
    within = keys if within is None else within
    comp, cid = {}, 0
    for start in keys:
        if start in comp:
            continue
        stack = [start]
        comp[start] = cid
        while stack:
            k = stack.pop()
            for nk in adj[k]:
                if nk not in comp and nk in within:
                    comp[nk] = cid
                    stack.append(nk)
        cid += 1
    return comp


# ---------------------------------------------------------------- waypoints

def cluster(spans, adj, drops, P, bounds, jumps=None, keys=None, swim=None, swimouts=None):
    """Multi-source BFS from lattice seeds; returns waypoints, edges and the span->cluster map.
    swim: the swim spans; a waypoint's area is all water or all ground. swimouts: their ways out ('swimout' edges)."""
    ox, oz, _, _ = bounds
    cs = P["cs"]
    every = P["seed_every"]
    if keys is None:
        keys = set(spans)
    owner = {}
    at = every // 2
    seeds = sorted(k for k in keys if k[0] % every == at and k[1] % every == at)
    for i, key in enumerate(seeds):
        owner[key] = i
    layer = list(seeds)
    # any region without a lattice seed gets its own seed: its first span in key order. So does what lies further than
    # 'far' steps from its seed: a walkway narrower than the lattice, running between its lines, had waypoints at its two
    # ends only (dm_bw.lv908short, 1500 units long: a bot in its middle took a waypoint of the room behind the rail)
    unowned = None
    far = 2 * every
    wet = swim or ()
    get = adj.get
    while True:
        for _ in range(far):
            front = []
            for k in layer:
                own = owner[k]
                for nk in get(k, ()):
                    if nk not in owner and nk in spans and (not wet or (nk in wet) == (k in wet)):
                        owner[nk] = own
                        front.append(nk)
            layer = front
            if not layer:
                break
        if unowned is None:
            unowned = iter(sorted(k for k in keys if k not in owner))
        k = next((k for k in unowned if k not in owner), None)
        if k is None:
            break
        owner[k] = len(seeds)
        seeds.append(k)
        layer = [k]

    def world(key):
        ix, iz, _ = key
        return (ox + (ix + 0.5) * cs, spans[key][0], oz + (iz + 0.5) * cs)

    nodes = [world(s) for s in seeds]
    portals = {}  # (a, b, kind) -> [squared distance, border span nearest the middle of the two waypoints, middle x, z]

    def border(a, b, kind, k):
        x, z = ox + (k[0] + 0.5) * cs, oz + (k[1] + 0.5) * cs
        best = portals.get((a, b, kind))
        if best is None:
            mx, mz = (nodes[a][0] + nodes[b][0]) / 2, (nodes[a][2] + nodes[b][2]) / 2
            portals[(a, b, kind)] = [(x - mx) ** 2 + (z - mz) ** 2, k, mx, mz]
        else:
            d = (x - best[2]) ** 2 + (z - best[3]) ** 2
            if d < best[0]:
                best[0], best[1] = d, k

    none = ()
    one_way = [(links, kind) for links, kind in ((drops, "drop"), (jumps, "jump"), (swimouts, "swimout")) if links]
    get, walks = owner.get, adj.get
    for k in keys:
        a = owner[k]
        for nk in walks(k, none):
            b = get(nk, a)
            if b != a:
                border(*((a, b) if a < b else (b, a)), "walk", k)
        for links, kind in one_way:
            if k in links:
                for nk in links[k]:
                    b = get(nk, a)
                    if b != a:
                        border(a, b, kind, k)
    edges = [(a, b, world(best[1]), kind) for (a, b, kind), best in portals.items()]
    return nodes, edges, owner, seeds


def low_start(columns, bounds, P, pos, stand=104.0):
    """True when a start point's own column has no room to stand (a Marine is 106 tall): its floor has a ceiling under that."""
    col = columns.get((int((pos[0] - bounds[0]) / P["cs"]), int((pos[2] - bounds[1]) / P["cs"])), ())
    floors = [hi for lo, hi, walk in col if hi <= pos[1]]
    if not floors:
        return False
    above = [lo for lo, hi, walk in col if lo > max(floors)]
    return bool(above) and min(above) - max(floors) < stand


def under_low_roof(columns, by_col, bounds, P, pos):
    """True for a start point whose floor has less headroom than a waypoint needs, with no floor at its level within three
    cells that has it: the waypoint find_span gives is behind a wall (UMP3 dm_celtic_dropship "spawn alien 2", on a block in
    a duct 112 high: its bots pushed the duct's wall until removed)."""
    ix, iz = int((pos[0] - bounds[0]) / P["cs"]), int((pos[2] - bounds[1]) / P["cs"])
    col = columns.get((ix, iz), ())
    here = [(hi, col[k + 1][0] if k + 1 < len(col) else float("inf")) for k, (_, hi, _) in enumerate(col) if hi <= pos[1] + P["climb"]]
    if not here:
        return False
    floor, roof = max(here)
    if roof < pos[1] or roof - floor >= P["agent_height"]:
        return False
    return not any(abs(fy - floor) <= P["climb"] for jx in range(ix - 3, ix + 4) for jz in range(iz - 3, iz + 4)
                   for fy, _, _ in by_col.get((jx, jz), ()))


def landing(spans_all, adj, exits, keys, bounds, P, pos, by_col):
    """Where a player put at a start point stands: (kept span or None, caged). From the floor in its own column, eroded or
    not, along the walk links to the nearest kept span; caged: that floor is shut on all sides (UMP3 dm_gladiators: cages
    1368 up, whose floor erosion removes; find_span gave the arena under them)."""
    col = by_col.get((int((pos[0] - bounds[0]) / P["cs"]), int((pos[2] - bounds[1]) / P["cs"])), ())
    under = [(fy, k) for fy, _, k in col if fy <= pos[1] + P["climb"] and k[2] < SWIM_K]
    if not under:
        return None, False
    start = max(under)[1]
    seen, q, out = {start}, collections.deque([start]), False
    while q:
        k = q.popleft()
        if k in keys:
            return k, False
        if len(seen) > 400:
            return None, False
        out = out or k in exits     # (goes on: the kept floor may begin a cell further, dm_[blitz]-bastards-)
        for nk in adj[k]:
            if nk not in seen:
                seen.add(nk)
                q.append(nk)
    return None, len(seen) >= 4 and not out


def under_floor(k, spans, pos, thick, P):
    """The span found for something 160 or more above it lies under another floor (the map's hull under furniture the graph
    leaves out: suk-hadleyshope, 14 of 15 items): not where players find it."""
    fy = spans[k][0]
    return pos[1] - fy > 160.0 and any(hi > fy + P["climb"] and lo < pos[1] for lo, hi, _ in thick.get((k[0], k[1]), ()))


def find_span(spans, bounds, P, pos, by_col=None, fall=1200):
    """The walkable span under a world position (start points sit a little above the floor)."""
    ox, oz, _, _ = bounds
    ix, iz = int((pos[0] - ox) / P["cs"]), int((pos[2] - oz) / P["cs"])
    if by_col is None:
        by_col = floor_columns(spans)
    # map start points and pickups float well above the floor (up to ~600u in DM_Compound); the game drops players to
    # the ground, so project down; from higher only when there is nothing nearer (UMP3 dm_overwatch: starts 1216 up).
    # a floor first, in every ring; water to swim in (the swim spans) only when there is none: a start point on a
    # pier narrower than the agent stands beside the water, not in it
    for swim, limit in ((False, 1200), (False, max(fall, 2000)), (True, 1200), (True, max(fall, 2000))):
        for r in range(0, 4):  # widen the search ring until a floor below the point is found
            best, best_d = None, None
            for jx in range(ix - r, ix + r + 1):
                for jz in range(iz - r, iz + r + 1):
                    for fy, _, k in by_col.get((jx, jz), ()):
                        if (k[2] >= SWIM_K) != swim:
                            continue
                        d = pos[1] - fy
                        if -P["climb"] <= d <= limit and (best_d is None or d < best_d):
                            best, best_d = k, d
            if best:
                return best
    return None


# ---------------------------------------------------------------- low passages (vents, ducts, low doors)

LOW_KINDS = ("low", "lowdrop", "lowjump")   # links at a low waypoint: walk both ways, drop, jump (own lines 'lw')
RACES = (("M", "AllowMarines"), ("A", "AllowAliens"), ("P", "AllowPredators"), ("C", "AllowCorporates"))
RUNNER = 72.0   # a Runner does not get lower than 70


class LowPortal(tuple):
    """The portal of a link through a low passage, with its clear height (.head)."""

    def __new__(cls, portal, head):
        obj = super().__new__(cls, portal)
        obj.head = head
        return obj


def low_spans(columns, spans_all, P):
    """Floors with less than the agent's height over them, but enough for a crouched body (P['crawl'])."""
    res = {}
    lo_h, hi_h, climb = P["crawl"], P["agent_height"], P["climb"]
    for (ix, iz), spans in columns.items():
        for k in range(len(spans) - 1):
            _, hi, wk = spans[k]
            if lo_h <= spans[k + 1][0] - hi < hi_h:
                if not wk and k > 0 and spans[k - 1][2] and hi - spans[k - 1][1] <= climb and spans[k][0] - spans[k - 1][1] < 1.0:
                    wk = True
                if wk and (ix, iz, k) not in spans_all:
                    res[(ix, iz, k)] = (hi, spans[k + 1][0])
    return res


def untouched(spans_all, low, a, touch_doors, bounds, P):
    """The triggers of those doors that lie where no floor's room reaches (UMP3 playground's Trigger0, buried under the floor: only a
    hacked panel sets it off. The bots pushed against the shut door it opens)."""
    ox, oz, _, _ = bounds
    cs, names, far = P["cs"], {t for t, _ in touch_doors}, set()
    with open(a.objects, encoding="utf-8") as f:
        data = json.load(f)
    near, boxes = collections.defaultdict(list), collections.defaultdict(list)
    for o in data["objects"] if isinstance(data, dict) else data:
        if o.get("pos") and o.get("class") == "Trigger" and o.get("name") in names:
            boxes[o["name"]].append((o["pos"], prop(o, "Dims") or (16.0, 16.0, 16.0)))
    for name, l in boxes.items():
        for pos, dims in l:
            x0, x1 = (int((pos[0] + s * (dims[0] + 24.0) - ox) // cs) for s in (-1, 1))
            z0, z1 = (int((pos[2] + s * (dims[2] + 24.0) - oz) // cs) for s in (-1, 1))
            if (x1 - x0 + 1) * (z1 - z0 + 1) > 4096:
                near[None].append(name)    # as large as a hall
                continue
            for ix in range(x0, x1 + 1):
                for iz in range(z0, z1 + 1):
                    near[ix, iz].append((name, pos[1] - dims[1], pos[1] + dims[1]))
    met = set(near.pop(None, ()))
    for spans in (spans_all, low or {}):
        for (ix, iz, _), (f, c) in spans.items():
            for name, y0, y1 in near.get((ix, iz), ()):
                if f < y1 and c > y0:
                    met.add(name)
    return set(boxes) - met


def shut_doors(low, spans_all, a, touch_doors, bounds, P):
    """The low floors without those of a doorway that is not opened by walking up to it from both sides: a trigger away
    from it, or one no body on the floor reaches (UMP3 opp2-trapped's hidden doors open to a shot)."""
    ox, oz, _, _ = bounds
    cs, trig = P["cs"], collections.defaultdict(list)
    with open(a.objects, encoding="utf-8") as f:
        data = json.load(f)
    for o in data["objects"] if isinstance(data, dict) else data:
        if o.get("pos") and o.get("class") == "Trigger":
            trig[o.get("name")].append((o["pos"], prop(o, "Dims") or (16.0, 16.0, 16.0)))
    for name in sorted({d for _, d in touch_doors}):
        pts = [v for t in load_obj(a.obj, None, None, (), None, only={"door_" + name}) for v in t]
        if not pts:
            continue
        lo, hi = ([f(v[i] for v in pts) for i in range(3)] for f in (min, max))
        thin = 0 if hi[0] - lo[0] < hi[2] - lo[2] else 2
        sides = set()
        for pos, dims in (q for t, d in touch_doors if d == name for q in trig[t]):
            x0, x1 = (int((pos[0] + s * (dims[0] + 16.0) - ox) / cs) for s in (-1, 1))
            z0, z1 = (int((pos[2] + s * (dims[2] + 16.0) - oz) / cs) for s in (-1, 1))
            if x1 - x0 > 64 or z1 - z0 > 64 or max(lo[0] - pos[0] - dims[0], pos[0] - dims[0] - hi[0], lo[2] - pos[2] - dims[2],
                                                    pos[2] - dims[2] - hi[2]) > 64.0:
                continue
            for ix in range(x0, x1 + 1):
                for iz in range(z0, z1 + 1):
                    for k in range(40):
                        v = spans_all.get((ix, iz, k)) or low.get((ix, iz, k))
                        if v and v[0] <= pos[1] + dims[1] and v[0] + P["crawl"] >= pos[1] - dims[1]:
                            c = (ox + (ix + 0.5) * cs, 0.0, oz + (iz + 0.5) * cs)[thin]
                            sides.add(-1 if c < lo[thin] else 1 if c > hi[thin] else 0)
        if {-1, 1} <= sides:
            continue
        x0, x1 = (int((v - ox) / cs) for v in (lo[0], hi[0]))
        z0, z1 = (int((v - oz) / cs) for v in (lo[2], hi[2]))
        low = {k: v for k, v in low.items() if not (x0 <= k[0] <= x1 and z0 <= k[1] <= z1 and lo[1] - 8.0 <= v[0] < hi[1])}
    return low


class BodyTest:
    """Whether a crouched body gets from one point to another past the map's very triangles: the cells know a wall to
    within 16 units, and beside a duct's mouth that is a jamb a bot pushes against (UMP3 opp2-trapped's round pipes)."""
    HALF, LOW, HIGH = 14.0, 24.0, 60.0     # half its width; the part of its height a step does not take

    def __init__(self, tris, legs):
        self.blocks = collections.defaultdict(list)
        for p, q in legs:
            for bx in range(int(min(p[0], q[0]) - 16) >> 6, (int(max(p[0], q[0]) + 16) >> 6) + 1):
                for bz in range(int(min(p[2], q[2]) - 16) >> 6, (int(max(p[2], q[2]) + 16) >> 6) + 1):
                    self.blocks[bx, bz]
        lo = [min(b[i] for b in self.blocks) * 64 for i in (0, 1)] if legs else (0, 0)
        hi = [max(b[i] for b in self.blocks) * 64 + 64 for i in (0, 1)] if legs else (0, 0)
        for t in tris if legs else ():
            xs, zs = sorted(v[0] for v in t), sorted(v[2] for v in t)
            if xs[2] < lo[0] or xs[0] > hi[0] or zs[2] < lo[1] or zs[0] > hi[1]:
                continue
            x0, x1, z0, z1 = int(xs[0]) >> 6, int(xs[2]) >> 6, int(zs[0]) >> 6, int(zs[2]) >> 6
            if (x1 - x0 + 1) * (z1 - z0 + 1) > len(self.blocks):
                where = [b for b in self.blocks if x0 <= b[0] <= x1 and z0 <= b[1] <= z1]
            else:
                where = [(bx, bz) for bx in range(x0, x1 + 1) for bz in range(z0, z1 + 1) if (bx, bz) in self.blocks]
            for b in where:
                self.blocks[b].append(t)

    @staticmethod
    def touches(t, c, h):
        """Triangle against box (centre c, half sizes h): separating axes."""
        v = [[p[i] - c[i] for i in range(3)] for p in t]
        for i in range(3):
            if min(p[i] for p in v) >= h[i] or max(p[i] for p in v) <= -h[i]:
                return False
        e = [[v[(j + 1) % 3][i] - v[j][i] for i in range(3)] for j in range(3)]

        def split(ax):
            d = [ax[0] * p[0] + ax[1] * p[1] + ax[2] * p[2] for p in v]
            reach = h[0] * abs(ax[0]) + h[1] * abs(ax[1]) + h[2] * abs(ax[2])
            return reach > 1e-6 and (min(d) >= reach or max(d) <= -reach)     # (0: parallel edges, no axis)

        def cross(a, b):
            return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
        if split(cross(e[0], e[1])):
            return False
        return not any(split(cross(u, w)) for u in ((1, 0, 0), (0, 1, 0), (0, 0, 1)) for w in e)

    def clear(self, p, q, half=None):
        n = max(1, int(math.dist(p, q) / 6.0))
        h = (half or self.HALF, (self.HIGH - self.LOW) / 2, half or self.HALF)
        for i in range(n + 1):
            c = [p[j] + (q[j] - p[j]) * i / n for j in range(3)]
            c[1] += (self.HIGH + self.LOW) / 2
            near = {(int(c[0] + dx) >> 6, int(c[2] + dz) >> 6) for dx in (-14.0, 14.0) for dz in (-14.0, 14.0)}
            if any(self.touches(t, c, h) for b in near for t in self.blocks.get(b, ())):
                return False
        return True


def low_ways(low, spans_all, spans, swim, owner, nodes, columns, bounds, P, tris=()):
    """The graph of the low passages, beside the ordinary one (which stays as it is): waypoints and links of the floors a
    crouched body takes and a standing one does not, linked to the ordinary waypoints at their mouths. Returns
    (waypoints, clear heights, edges, regions, cells): edges between ids from len(nodes) on for the low waypoints;
    regions: {low waypoint: its connected piece}; cells: {span: low waypoint}."""
    ox, oz, _, _ = bounds
    cs, base = P["cs"], len(nodes)
    Q = dict(P, agent_height=P["crawl"])
    cols = {(ix + dx, iz + dz) for ix, iz, _ in low for dx in range(-3, 4) for dz in range(-3, 4)}
    S = {k: v for k, v in spans_all.items() if (k[0], k[1]) in cols and k not in swim}
    S.update(low)
    adj, drops, jumps = link(S, Q)
    keys = set(spans)
    free = erode(S, adj, Q)
    L = {k: v for k, v in free.items() if k not in keys}
    # pieces with a low floor in them (the rest is the foot of ordinary walls)
    ladj = collections.defaultdict(tuple, {k: tuple(n for n in adj[k] if n in L) for k in L})
    comp = components(set(L), ladj)
    good = {comp[k] for k in L if k in low}
    L = {k: v for k, v in L.items() if comp[k] in good}
    if not L:
        return [], [], [], {}, {}
    ladj = collections.defaultdict(tuple, {k: ladj[k] for k in L})
    lnodes, ledges, lown, lseeds = cluster(L, ladj, {}, Q, bounds)
    by_col = floor_columns(S)

    # a body fits barely: waypoints and portals go to the middle of the passage, under the highest part of its ceiling
    # (UMP3 opp2-trapped: a round pipe whose mouth a bot missed by 16 units, for good)
    def edge(k):
        ix, iz, _ = k
        fy, cy = S[k]
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if (dx or dz) and not any(abs(f - fy) <= P["climb"] and min(c, cy) - max(f, fy) >= P["crawl"] - 8.0
                                          for f, c, _ in by_col.get((ix + dx, iz + dz), ())):
                    return True
        return False
    room, ring = {k: 1 for k in L if edge(k)}, 1
    front = list(room)
    while front and ring < 3:
        ring += 1
        front = [n for k in front for n in ladj[k] if n not in room and not room.update({n: ring})]

    def good_at(k):
        """how much of a detour the cell is worth, in units"""
        return 24.0 * min(room.get(k, 3), 3) + 0.4 * min(S[k][1] - S[k][0], 120.0)
    best_of = {}
    for k, n in lown.items():
        sx, sz, _ = lseeds[n]
        far = max(abs(k[0] - sx), abs(k[1] - sz))
        if far <= 3:
            v = (good_at(k) - 8.0 * far, k)
            if n not in best_of or v > best_of[n]:
                best_of[n] = v
    for n, (_, k) in best_of.items():
        lseeds[n] = k
        lnodes[n] = (ox + (k[0] + 0.5) * cs, S[k][0], oz + (k[1] + 0.5) * cs)
    mids = {}
    for k in L:
        for nk in ladj[k]:
            e = (min(lown[k], lown[nk]), max(lown[k], lown[nk]))
            if e[0] != e[1]:
                w = (ox + (k[0] + 0.5) * cs, S[k][0], oz + (k[1] + 0.5) * cs)
                v = (math.dist(w, lnodes[e[0]]) + math.dist(w, lnodes[e[1]]) - good_at(k), w)
                if e not in mids or v < mids[e]:
                    mids[e] = v
    ledges = [(a, b, mids[(min(a, b), max(a, b))][1], kind) for a, b, _, kind in ledges]
    ledges, _ = clear_legs(lnodes, ledges, lown, lseeds, L, ladj, S, columns, bounds, Q)
    head = [1e9] * len(lnodes)
    for k, n in lown.items():
        head[n] = min(head[n], S[k][1] - S[k][0])
    grid = collections.defaultdict(list)
    for fy, cy, k in ((v[0], v[1], k) for k, v in L.items()):
        grid[(k[0], k[1])].append((fy, cy))
    for n in range(len(lnodes)):
        if head[n] > 1e8:     # added by clear_legs
            x, y, z = lnodes[n]
            here = [cy - fy for fy, cy in grid.get((int((x - ox) / cs), int((z - oz) / cs)), ()) if abs(fy - y) <= 32]
            head[n] = min(here) if here else P["crawl"]
    head = [min(h, 999.0) for h in head]
    edges = [(a + base, b + base, LowPortal(p, min(head[a], head[b])), "low") for a, b, p, _ in ledges]

    def world(k):
        return (ox + (k[0] + 0.5) * cs, S[k][0], oz + (k[1] + 0.5) * cs)

    portals = {}

    def border(a, b, kind, k):
        na = lnodes[a - base] if a >= base else nodes[a]
        nb = lnodes[b - base] if b >= base else nodes[b]
        w = world(k)
        d = math.dist(w, na) + math.dist(w, nb) - (good_at(k) if k in L else 0.0)
        portals.setdefault((a, b, kind), []).append((d, w))

    for k in L:
        a = lown[k] + base
        for nk in adj[k]:
            if nk in keys and nk in owner:
                border(a, owner[nk], "low", k)
    both = keys | set(L)
    for src, kind in ((drops, "lowdrop"), (jumps, "lowjump")):
        for k, ts in remap_drops(src, adj, both, Q).items():
            for t in ts:
                if (k in L) == (t in L) and k not in L:
                    continue
                a = lown[k] + base if k in L else owner.get(k)
                b = lown[t] + base if t in L else owner.get(t)
                if a is not None and b is not None and a != b:
                    border(a, b, kind, k)
    # each mouth takes the first of its 6 best portals whose legs a body passes; one with none goes, if another mouth of
    # the same piece near it is free
    def place(n):
        return lnodes[n - base] if n >= base else nodes[n]

    def legs(a, b, kind, w):
        return ((place(a), w), (w, place(b))) if kind == "low" else ((place(a), w),)
    ncomp = components(set(range(len(lnodes))), _pairs(ledges, len(lnodes)))
    for v in portals.values():
        v.sort()
        del v[6:]
    body = BodyTest(tris, [g for (a, b, kind), v in portals.items() for _, w in v for g in legs(a, b, kind, w)])
    chosen, shut, moved, gone = {}, [], 0, 0
    for (a, b, kind), v in portals.items():
        i = next((i for i, (_, w) in enumerate(v) if all(body.clear(p, q) for p, q in legs(a, b, kind, w))), None)
        chosen[a, b, kind] = v[i or 0][1]
        moved += bool(i)
        if i is None:
            shut.append((a, b, kind))
    outs = collections.defaultdict(list)
    for a, b, kind in set(chosen) - set(shut):
        if kind == "low":
            n, o = (a, b) if a >= base else (b, a)
            if o < base:
                outs[ncomp[n - base]].append(nodes[o])
    for a, b, kind in shut:
        n, o = (a, b) if a >= base else (b, a)
        if o < base and any(math.dist(nodes[o], q) < 256.0 and abs(nodes[o][1] - q[1]) <= 48.0 for q in outs[ncomp[n - base]]):
            del chosen[a, b, kind]
            gone += 1
    print(f"low ways: mouths {len(portals)}, portal moved {moved}, dropped for a free one beside {gone}, a jamb in the way {len(shut) - gone}")
    for (a, b, kind), w in chosen.items():
        h = min(head[n - base] for n in (a, b) if n >= base)
        if kind == "lowjump" and h < 88.0:   # the arc of a jump does not fit under the opening's top
            continue
        edges.append((a, b, LowPortal(w, h), kind))
    region = {}
    for n, c in ncomp.items():
        region[n + base] = c
    return lnodes, head, edges, region, {k: n + base for k, n in lown.items()}


def _pairs(edges, count):
    out = {n: [] for n in range(count)}
    for a, b, _, _ in edges:
        out[a].append(b)
        out[b].append(a)
    return out


def low_choose(nodes, base, edges, low_edges, region, items, swim_nodes, P):
    """Which low passages are worth their waypoints: those that join parts of the map people cannot walk both ways
    between, those with an item inside, and real short cuts (the way round is over three times as long and 500 units
    longer). Low floors under tables, stairs and pipes lead nowhere. Dead ends without an item go."""
    g, cost = collections.defaultdict(set), collections.defaultdict(list)
    for a, b, p, kind in edges:
        if kind in ("hdrop", "climb", "climbdown", "spring"):
            continue
        if kind == "swimout" and nodes[b][1] - swim_nodes.get(a, (0,))[0] > P["swim_rim_human"]:
            continue
        two = kind not in ("drop", "jump", "teleport", "swimout", "swimdrop", "lift1")
        d = math.dist(nodes[a], nodes[b])
        g[a].add(b)
        cost[a].append((b, d))
        if two:
            g[b].add(a)
            cost[b].append((a, d))
    scc = strongly_connected(range(base), g)
    size = collections.Counter(scc.values())
    of = collections.defaultdict(list)
    for e in low_edges:
        of[region.get(e[0], region.get(e[1]))].append(e)
    keep, why = [], collections.Counter()
    reached = {}

    def ahead(c, n):
        """the parts one gets to from part c (n: a waypoint of it)"""
        if c not in reached:
            seen, stack = {n}, [n]
            while stack:
                for m in g[stack.pop()]:
                    if m not in seen:
                        seen.add(m)
                        stack.append(m)
            reached[c] = {scc[m] for m in seen}
        return reached[c]

    def far(src, dsts, limit):
        dist, heap, got = {src: 0.0}, [(0.0, src)], {}
        while heap and len(got) < len(dsts):
            d, k = heapq.heappop(heap)
            if d > dist[k]:
                continue
            if d > limit:
                break
            if k in dsts:
                got[k] = d
            for nk, c in cost[k]:
                if d + c < dist.get(nk, 1e18):
                    dist[nk] = d + c
                    heapq.heappush(heap, (d + c, nk))
        return got

    item_at = {n for n in items if n is not None}
    for c, es in sorted(of.items()):
        ins = {n for e in es for n in e[:2] if n >= base}
        # dead ends
        near = collections.defaultdict(set)
        for a, b, _, _ in es:
            near[a].add(b)
            near[b].add(a)
        stack = [n for n in ins if len(near[n]) <= 1 and n not in item_at]
        gone = set()
        while stack:
            n = stack.pop()
            if n in gone:
                continue
            gone.add(n)
            for m in near[n]:
                near[m].discard(n)
                if m >= base and m not in gone and m not in item_at and len(near[m]) <= 1:
                    stack.append(m)
        es = [e for e in es if e[0] not in gone and e[1] not in gone]
        ins -= gone
        out = {n for e in es for n in e[:2] if n < base}
        if not ins or not out:
            why["nowhere"] += 1
            continue
        # from a large part it is entered from into one it leads to, where nothing else leads
        frm = {scc[e[0]]: e[0] for e in es if e[0] < base and size[scc[e[0]]] >= 12}
        frm.update({scc[e[1]]: e[1] for e in es if e[1] < base and e[3] == "low" and size[scc[e[1]]] >= 12})
        to = {scc[e[1]] for e in es if e[1] < base and size[scc[e[1]]] >= 12}
        to |= {scc[e[0]] for e in es if e[0] < base and e[3] == "low" and size[scc[e[0]]] >= 12}
        if any(x != y and y not in ahead(x, n) for x, n in frm.items() for y in to):
            why["join"] += 1
        elif ins & item_at:
            why["item"] += 1
        else:
            # the two mouths farthest from each other, and a few more
            lcost = collections.defaultdict(list)
            for a, b, _, kind in es:
                d = math.dist(nodes[a], nodes[b])
                lcost[a].append((b, d))
                if kind == "low":
                    lcost[b].append((a, d))
            pts = sorted(out)
            first = pts[0]
            picks = [first]
            while len(picks) < min(6, len(pts)):
                picks.append(max((n for n in pts if n not in picks), key=lambda n: min(math.dist(nodes[n], nodes[q]) for q in picks)))
            short = False
            for src in picks:
                dist, heap = {src: 0.0}, [(0.0, src)]
                while heap:
                    d, k = heapq.heappop(heap)
                    if d > dist[k]:
                        continue
                    if k < base and k != src:
                        continue
                    for nk, w in lcost[k]:
                        if d + w < dist.get(nk, 1e18):
                            dist[nk] = d + w
                            heapq.heappush(heap, (d + w, nk))
                ends = {n: d for n, d in dist.items() if n < base and n != src and d > 0}
                if not ends:
                    continue
                lim = max(max(3.0 * d, d + 500.0) for d in ends.values()) + 1.0
                got = far(src, set(ends), lim)
                if any(got.get(n, 1e18) > max(3.0 * d, d + 500.0) for n, d in ends.items()):
                    short = True
                    break
            if not short:
                why["no gain"] += 1
                continue
            why["short cut"] += 1
        keep += es
    return keep, why


# ---------------------------------------------------------------- output

def strongly_connected(vertices, graph):
    """Kosaraju, iterative: {vertex: component id} for a directed graph given as {v: set(successors)}."""
    order, done = [], set()
    for root in vertices:
        if root in done:
            continue
        done.add(root)
        stack = [(root, iter(graph.get(root, ())))]
        while stack:
            v, it = stack[-1]
            for w in it:
                if w not in done:
                    done.add(w)
                    stack.append((w, iter(graph.get(w, ()))))
                    break
            else:
                stack.pop()
                order.append(v)
    rev = collections.defaultdict(set)
    for v, ws in graph.items():
        for w in ws:
            rev[w].add(v)
    comp, cid = {}, 0
    for root in reversed(order):
        if root in comp:
            continue
        comp[root] = cid
        stack = [root]
        while stack:
            v = stack.pop()
            for w in rev.get(v, ()):
                if w not in comp:
                    comp[w] = cid
                    stack.append(w)
        cid += 1
    return comp


def start_routes(graph, starts, inside=None):
    """[(starts that reach each other, the starts they reach)] over the directed graph {v: successors}, within 'inside'
    (all of it when None): one search for each such group, not one for each start."""
    starts = {s for s in starts if inside is None or s in inside}
    todo, res, reverse, none = set(starts), [], None, ()

    def reach(src, g):
        seen, stack = {src}, [src]
        while stack:
            for w in g.get(stack.pop(), none):
                if w not in seen and (inside is None or w in inside):
                    seen.add(w)
                    stack.append(w)
        return seen & starts

    while todo:
        s = next(iter(todo))
        got = reach(s, graph)
        if len(got) > 1 and len(todo) > 1:
            if reverse is None:
                reverse = collections.defaultdict(list)
                for v, ws in graph.items():
                    for w in ws:
                        reverse[w].append(v)
            group = got & reach(s, reverse)
        else:
            group = {s}
        todo -= group
        res.append((group, got))
    return res


DEBUG_DROPS = bool(os.environ.get("DEBUG_DROPS"))
HEADROOM_NOTE = 152.0  # write the headroom where it is under this (the tallest bot, a Predalien, is 140)


def headroom(nodes, edges, spans_all, bounds, P, count=None):
    """Clear height above the floor at each waypoint and at each walk/drop/jump link's portal, where it is under
    HEADROOM_NOTE: the lowest ceiling of the floor spans within one cell of the point, at its floor level (+-48). A walk
    link: the lowest one along its two legs (UMP3 ghostship: a doorway 144 high between a waypoint and its portal, both
    under a high ceiling; Praetorians pushed against its lintel)."""
    ox, oz, _, _ = bounds
    cs = P["cs"]
    by_col, known = ColumnStrips(spans_all, 3), {}

    def clear_at(x, y, z):
        if (x, y, z) in known:
            return known[x, y, z]
        ix, iz = int((x - ox) / cs), int((z - oz) / cs)
        best = None
        for jx in (ix - 1, ix, ix + 1):
            for jz in (iz - 1, iz, iz + 1):
                for fy, cy, _ in by_col.get((jx, jz), ()):
                    if abs(fy - y) <= 48.0:
                        h = cy - fy
                        best = h if best is None or h < best else best
        return best

    def legs(a, b, p):
        """the middles of the cells along the link's legs, at the height of the line"""
        out = set()
        for q, r in ((nodes[a], p), (p, nodes[b])):
            n = int(math.hypot(r[0] - q[0], r[2] - q[2]) / cs) + 1
            for i in range(1, n):
                x, y, z = (q[j] + (r[j] - q[j]) * i / n for j in (0, 1, 2))
                out.add((ox + (int((x - ox) / cs) + 0.5) * cs, 8.0 * round(y / 8.0), oz + (int((z - oz) / cs) + 0.5) * cs))
        return out
    def brim(p, to):
        """a drop over a rail or under a lintel: what is clear between the highest place its feet cross and the lowest ceiling behind it
        (UMP3 evac_end_of_days: a stair's banister under the next flight, 136 clear; Predaliens pushed against it)"""
        d = math.hypot(to[0] - p[0], to[2] - p[2])
        if d < 1.0:
            return None
        dx, dz, feet, best = (to[0] - p[0]) / d, (to[2] - p[2]) / d, p[1], None
        for i in range(1, 5):
            jx, jz = int((p[0] + dx * cs * i - ox) / cs), int((p[2] + dz * cs * i - oz) / cs)
            here = by_col.get((jx, jz), ())
            on = [(fy, cy) for fy, cy, _ in here if feet - 16.0 <= fy <= feet + P["climb"]]
            if on:
                feet = max(feet, max(on)[0])
                best = min([cy - feet for _, cy in on] + ([best] if best is not None else []))
                continue
            under = [cy for fy, cy, _ in here if fy < feet < cy]
            if under:
                best = min(under + [best + feet if best is not None else 1e9]) - feet
            return best
        return None

    way = {i: legs(a, b, p) for i, (a, b, p, kind) in enumerate(edges) if kind == "walk"} if FIX["headway"] else {}

    # strip after strip
    brims = {i: brim(edges[i][2], nodes[edges[i][1]]) for i in sorted((i for i, e in enumerate(edges) if e[3] == "drop"), key=lambda i: edges[i][2][0])} if FIX["dropway"] else {}
    points = {q for v in way.values() for q in v} | {tuple(n[:3]) for n in nodes} | {tuple(q[:3]) for e in edges for q in (e[2], getattr(e[2], "top", None)) if q}
    known.update([(q, clear_at(*q)) for q in sorted(points)])
    node_h, edge_h = {}, {}
    for i, (x, y, z) in enumerate(nodes[:count]):
        h = clear_at(x, y, z)
        if h is not None and h < HEADROOM_NOTE:
            node_h[i] = h
    for i, (a, b, p, kind) in enumerate(edges):
        if kind == "ladder" and hasattr(p, "top"):
            # the opening at the ladder's top: a bot climbs a little above the landing to step off
            h = clear_at(*p.top)
            if h is not None and h < HEADROOM_NOTE:
                edge_h[(a, b)] = min(h, edge_h.get((a, b), h))
            continue
        if kind not in ("walk", "drop", "jump"):
            continue
        h = clear_at(p[0], p[1], p[2])
        if i in brims:
            v = brims[i]
            h = v if h is None or v is not None and v < h else h
        for q in way.get(i, ()):
            v = clear_at(*q)
            h = v if h is None or v is not None and v < h else h
        if h is not None and h < HEADROOM_NOTE:
            edge_h[(a, b)] = min(h, edge_h.get((a, b), h))
    return node_h, edge_h


LIFT_NAMES = [""]   # --lift
OWN_LINES = ("spring", "hdrop", "teleport", "lift", "lift1", "cabin")   # not 'e' lines: an unknown 'e' kind reads as a walk
SWIM_KIND = {"walk": "swim", "drop": "swimdrop", "jump": "swimdrop", "swimout": "swimout"}   # links at a swim waypoint
SWIM_LINES = ("swim", "swimdrop", "swimout")
ONE_WAY_SWIM = ("swimdrop", "swimout")


def own_line(p, kind):
    """Ladder links through a hatch or by the wider rules go on 'lx' lines, the other links through a hatch's hole on
    'hx' lines: older loaders skip them."""
    return (kind in OWN_LINES or kind in SWIM_LINES or kind in LOW_KINDS or getattr(p, "hole", None) or
            getattr(p, "brk", None) or getattr(p, "lid", None) or getattr(p, "low", None) is not None or (kind == "drop" and getattr(p, "side", 0) == 3) or
            (kind == "ladder" and (getattr(p, "door", None) or getattr(p, "side", False))))


class HolePortal(tuple):
    """A plain portal of a link through a hatch's hole ('hole' = the door's name) or a breakable ('brk'), or over a shut hatch ('lid')."""


def lid_links(info, nodes, edges, spans_all, columns, bounds, P, swim_nodes=()):
    """A hatch in a floor is a piece of the floor too as long as it is shut, but the graph is built with it open, so a corridor as
    wide as its hatch was cut in two (UMP3 pitchblack: the way from the Aliens' lift to the Marines). Walks over the lid, where
    both ends are in a straight line with it and the way round is much longer or there is none: 'hl' lines, shut while the
    hatch is open. Only hatches that close by themselves."""
    ox, oz, _, _ = bounds
    cs, H, climb = P["cs"], P["agent_height"], P["climb"]
    out, walks, by_col = [], None, None
    for name, (lo, hi, _, _) in sorted(info.ladder_doors.items()):
        if hi[1] - lo[1] > 48 or min(hi[0] - lo[0], hi[2] - lo[2]) < 48 or name in info.stay_open:
            continue
        top = hi[1]

        def off(x, z):
            return math.hypot(max(lo[0] - x, 0.0, x - hi[0]), max(lo[2] - z, 0.0, z - hi[2]))

        def clear(p, q):   # a body's width of floor, or of lid, with room over it all along
            d = math.hypot(q[0] - p[0], q[2] - p[2])
            n = max(1, int(d / 8.0))
            for i in range(n + 1):
                x, z = p[0] + (q[0] - p[0]) * i / n, p[2] + (q[2] - p[2]) * i / n
                for dx, dz in ((0, 0), (-16, 0), (16, 0), (0, -16), (0, 16)):
                    c = int((x + dx - ox) / cs), int((z + dz - oz) / cs)
                    if off(x + dx, z + dz) < cs:   # the lid itself, or its rim: nothing solid over it
                        if any(b > top + climb and a < top + H for a, b, _ in columns.get(c, ())):
                            return False
                    elif not any(abs(fy - top) <= climb and ce >= top + H for fy, ce, _ in by_col.get(c, ())):
                        return False
            return True
        near = [n for n, (x, y, z) in enumerate(nodes) if n not in swim_nodes and abs(y - top) <= climb and off(x, z) <= 128]
        if len(near) < 2:
            continue
        if walks is None:
            by_col = floor_columns(spans_all)
            walks = collections.defaultdict(list)
            for a, b, p, kind in edges:
                if kind == "walk":
                    d = math.dist(nodes[a][:3], p) + math.dist(p, nodes[b][:3])
                    walks[a].append((b, d))
                    walks[b].append((a, d))
        # straight over the lid, by the point of it nearest to the line between the two
        pairs = []
        for i, a in enumerate(near):
            for b in near[i + 1:]:
                p, q = nodes[a][:3], nodes[b][:3]
                m = [min(max((p[c] + q[c]) / 2, lo[c] + 24), hi[c] - 24) if hi[c] - lo[c] > 48 else (lo[c] + hi[c]) / 2 for c in (0, 2)]
                m = (m[0], top, m[1])
                d = math.dist(p, m) + math.dist(m, q)
                if d <= 1.25 * math.dist(p, q) + 16:
                    pairs.append((d, a, b, m))
        for d, a, b, m in sorted(pairs):
            limit = 4 * d + 512
            dist, todo = {a: 0.0}, [(0.0, a)]
            while todo:
                c, n = heapq.heappop(todo)
                if n == b or c > limit:
                    break
                if c > dist[n]:
                    continue
                for k, w in walks[n]:
                    if c + w < dist.get(k, limit):
                        dist[k] = c + w
                        heapq.heappush(todo, (c + w, k))
            if b in dist or not clear(nodes[a][:3], m) or not clear(m, nodes[b][:3]):
                continue
            q = HolePortal(m)
            q.lid = name
            out.append((a, b, q, "walk"))
            walks[a].append((b, d))
            walks[b].append((a, d))
            print(f"over the shut hatch {name}: waypoint {a} at {nodes[a][0]:.0f} {nodes[a][1]:.0f} {nodes[a][2]:.0f} - {b} at {nodes[b][0]:.0f} {nodes[b][1]:.0f} {nodes[b][2]:.0f}")
    return out


SHAFT_RISE = 1100.0   # the highest wall climb in a shaft (its foot and its end are looked at, not only the lip)
HARM = 50.0            # a volume that takes this much health a second is a place to stay out of ('harm')
NO_WALL = 96.0         # a climbing Alien (48 to 62 long) does not get over a longer gap in its wall
SETBACK = 2000.0   # what a climb along a wall with a panel on a part of it counts more than one along a whole wall
SHAFT_WIDE = 13       # cells from an opening to the wall across from it at most


def shaft_links(info, nodes, edges, spans_all, columns, owner, kept, bounds, P, valued, swim=(), slick=(), doors=(), soaked={}):
    """Aliens climb a wall only from a floor right under the ledge (climb_pairs): not from one opening of a shaft to the next one
    over it, and where the wall has a gap ('hanging': the lintel over the door at the foot, a catwalk in mid air) they hang under it. A map
    whose floors are joined by a ladder shaft was as many maps to them (UMP3 dm_loki_station: five). Here: from an opening, or
    from the shaft's floor, over to an unbroken wall that both ends see, up along it, and over to the upper opening; both ways.
    Only between areas that Aliens' other links do not join both ways; hanging climbs count as none and go where one of
    these takes their place (--fix hang: wherever Aliens have another way). Returns (new edges, ids of the hanging climbs to drop, report)."""
    ox, oz, _, _ = bounds
    cs, H, step = P["cs"], P["agent_height"], P["climb"]
    dirs = ((1, 0), (-1, 0), (0, 1), (0, -1))
    solid = {}

    def runs(c):   # a column's solid parts, those that touch joined
        r = solid.get(c)
        if r is None:
            r = []
            for lo, hi, _ in sorted(columns.get(c, ())):
                if r and lo <= r[-1][1] + 4.0:
                    r[-1][1] = max(r[-1][1], hi)
                else:
                    r.append([lo, hi])
            solid[c] = r
        return r

    def free(c, y0, y1):
        return not any(hi > y0 and lo < y1 for lo, hi in runs(c))

    def wall(c, y0, y1, w=None):
        if any(lo <= y0 and hi >= y1 for lo, hi in runs(c)):
            return 1
        # a panel on a part of the wall (the plate behind a ladder, 8 thick, UMP3 9thcmd_evac_aquaducts): solid in this cell or the
        # one behind it at every height. 2 = such a wall: only where no whole one does it (SETBACK)
        # (by a ladder only, within 48 of it, up to a body over its top: any rough rock is solid in one cell or the next, UMP3 evac_jungle_*)
        if w is None or not FIX["setback"] or not in_ladder(ox + (c[0] + 0.5) * cs, (y0 + y1) / 2, oz + (c[1] + 0.5) * cs, 48, 56):
            return 0
        at = y0
        for lo, hi in sorted(runs(c) + runs((c[0] + w[0], c[1] + w[1]))):
            if lo > at + 4.0:
                break
            at = max(at, hi)
        return 2 if at >= y1 else 0

    def cell(q):
        return int((q[0] - ox) // cs), int((q[2] - oz) // cs)
    hanging = {}
    for e in edges:
        if e[3] in ("climb", "climbdown"):
            p = e[2]
            foot = p.foot if e[3] == "climb" else p.top
            # (a face on the border of two cells may fill either of them, and there is nothing behind it: solids are hollow)
            parts = sorted(r for t in (-0.4, 0.6, 1.6) for r in runs(cell((p[0] - p.normal[0] * cs * t, 0, p[2] - p.normal[1] * cs * t))))
            at, top = foot[1] + step, max(p.foot[1], p.top[1]) - 8.0
            for lo, hi in parts:
                if lo - at > NO_WALL or at >= top:
                    break
                at = max(at, hi)
            if at < top - NO_WALL:
                hanging[id(e)] = e
    graph = collections.defaultdict(set)
    for e in edges:
        if id(e) in hanging or e[3] in ("ladder", "spring", "lift", "lift1", "cabin", "teleport") or getattr(e[2], "brk", None):
            continue
        graph[e[0]].add(e[1])
        if e[3] == "walk":
            graph[e[1]].add(e[0])
    scc = strongly_connected(range(len(nodes)), graph)
    size = collections.Counter(scc[n] for n in range(len(nodes)))
    worth = {scc[n] for n in valued} | {c for c, n in size.items() if n >= 60}
    if len(worth) < 2 and not FIX["hang"]:
        return [], set(), "Aliens' areas: 1"

    # the ends: spans at the brim of a drop higher than a jump, by blocks of 256 units
    blocks = collections.defaultdict(lambda: collections.defaultdict(list))
    for k, v in spans_all.items():
        if k in swim or v[1] - v[0] < H - 24:
            continue
        kk = kept(k)
        n = owner.get(kk) if kk is not None else None
        if n is None or scc[n] not in worth:
            continue
        for dx, dz in dirs:
            c = (k[0] + dx, k[1] + dz)
            if free(c, v[0] - P["jump"], v[0] + 72.0) and free((c[0] + dx, c[1] + dz), v[0] - P["jump"], v[0] + 72.0):
                blocks[k[0] // 16, k[1] // 16][scc[n]].append((k, kk, n, (dx, dz), v[0]))
                break
    def line(p, q, y0, y1):   # free from cell to cell, a body wide
        n, at = max(abs(q[0] - p[0]), abs(q[1] - p[1])), p
        for i in range(1, n + 1):
            x, z = p[0] + (q[0] - p[0]) * i / n, p[1] + (q[1] - p[1]) * i / n
            c = (int(round(x)), int(round(z)))
            if not free(c, y0, y1):
                return False
            # a step to the diagonal cell: not between two cells of a wall that runs along the other diagonal (the leap ignores walls:
            # UMP3 evac_cyb_moor's Aliens flew through one, 214 units, and fell behind it). Such a wall goes on along that diagonal; at
            # the corner of a room (evac_industry) it does not, and the leap goes round the corner
            if FIX["leapwall"] and c[0] != at[0] and c[1] != at[1]:
                one, two = (c[0], at[1]), (at[0], c[1])
                dx, dz = one[0] - two[0], one[1] - two[1]
                if not (free(one, y0, y1) or free(two, y0, y1)) and not (
                        free((one[0] + dx, one[1] + dz), y0, y1) and free((two[0] - dx, two[1] - dz), y0, y1)):
                    return False
            at = c
        return True

    def sees(k, d, y):   # the walls an end sees: {(cell before the wall, way to the wall): distance}
        out = {}
        for ix in range(-SHAFT_WIDE, SHAFT_WIDE + 1):
            for iz in range(-SHAFT_WIDE, SHAFT_WIDE + 1):
                if ix * d[0] + iz * d[1] < 1 or ix * ix + iz * iz > SHAFT_WIDE ** 2:
                    continue
                c = (k[0] + ix, k[1] + iz)
                if not free(c, y + 24, y + 72):
                    continue
                for w in dirs:
                    whole = wall((c[0] + w[0], c[1] + w[1]), y + 32, y + 56, w) if w[0] * d[0] + w[1] * d[1] >= 0 else 0
                    if whole and line(k, c, y + step, y + 72):
                        out[c, w] = math.hypot(ix, iz) * cs + (whole - 1) * SETBACK
        return out

    def straight(c, w, y0, y1):   # an unbroken wall and a free way for the body along it
        x, z = ox + (c[0] + 0.5) * cs, oz + (c[1] + 0.5) * cs
        if any(lo[0] - 32 < x < hi[0] + 32 and lo[2] - 32 < z < hi[2] + 32 and lo[1] < y1 + 32 and hi[1] > y0 for lo, hi in doors):
            return False    # an elevator's car in its shaft, a hatch
        side, worst = (w[1], w[0]), 1
        for t in (-1, 0, 1):
            m = (c[0] + side[0] * t, c[1] + side[1] * t)
            worst = max(worst, wall((m[0] + w[0], m[1] + w[1]), y0, y1, w) or 3)
            if worst == 3 or not free(m, y0, y1 + 32) or not free((m[0] - w[0], m[1] - w[1]), y0, y1 + 32):
                return False
        x, z = ox + (c[0] + 0.5) * cs, oz + (c[1] + 0.5) * cs
        for a, b_, c_ in slick:
            if (min(a[0], b_[0], c_[0]) - 24 <= x <= max(a[0], b_[0], c_[0]) + 24 and min(a[2], b_[2], c_[2]) - 24 <= z <= max(a[2], b_[2], c_[2]) + 24
                    and min(a[1], b_[1], c_[1]) < y1 and max(a[1], b_[1], c_[1]) > y0):
                return False
        return worst

    def in_ladder(x, y, z, m=24, over=0):
        return any(lo[0] - m <= x <= hi[0] + m and lo[2] - m <= z <= hi[2] + m and lo[1] <= y <= hi[1] + over for _, lo, hi in info.ladders)
    floors = floor_columns(spans_all)

    def world(k):
        return ox + (k[0] + 0.5) * cs, spans_all[k][0], oz + (k[1] + 0.5) * cs

    def wet(c, y):   # water under it, or beside the steep bank under it
        return any(k in swim and fy < y for i in range(-3, 4) for j in range(-3, 4) for fy, _, k in floors.get((c[0] + i, c[1] + j), ()))
    found, seen = [], {}
    for (bx, bz), here in sorted(blocks.items()):
        ends = collections.defaultdict(list)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for c, l in blocks.get((bx + i, bz + j), {}).items():
                    ends[c] += l
        for c1, tops in here.items():
            for k, kk, n, d, y in tops[::max(1, len(tops) // 48)]:
                walls = seen.get(k)
                if walls is None:
                    walls = seen[k] = sees(k, d, y)
                if not walls:
                    continue
                # from the shaft's floor
                for (c, w), far in walls.items():
                    for fy, _, fk in floors.get(c, ()):
                        if not 66.0 < y - fy <= SHAFT_RISE:
                            continue
                        ka = kept(fk)
                        a = owner.get(ka) if ka is not None else None
                        if a is None or scc[a] == c1 or scc[a] not in worth or fk in swim:
                            continue
                        deep = soaked.get(fk) if FIX["wetleap"] else None   # (from the leap out of the water on)
                        whole = straight(c, w, fy + step + 8, y + 56)
                        if whole:
                            x, z = ox + (c[0] + 0.5 + 0.5 * w[0]) * cs, oz + (c[1] + 0.5 + 0.5 * w[1]) * cs
                            found.append((far + (whole - 1) * SETBACK + (y - fy) * 0.25 + (200 if in_ladder(x, y, z) else 0), a, n, ka, kk,
                                          None if deep is None else min(deep + SWIM_GRIP, y + 40.0), (x, y + 40.0, z), w))
                # from an opening under it
                for c2, lows in ends.items():
                    if c2 == c1:
                        continue
                    near = [l for l in lows if 66.0 < y - l[4] <= SHAFT_RISE]
                    for k2, kk2, n2, d2, y2 in near[::max(1, len(near) // 48)]:
                        if abs(k2[0] - k[0]) + abs(k2[1] - k[1]) > 2 * SHAFT_WIDE:
                            continue
                        if k2 not in seen:
                            seen[k2] = sees(k2, d2, y2)
                        both = [(walls[q] + seen[k2][q] + (200 if in_ladder(ox + (q[0][0] + 0.5) * cs, y, oz + (q[0][1] + 0.5) * cs) else 0), q)
                                for q in walls if q in seen[k2]]
                        for far, (c, w) in heapq.nsmallest(6, both):
                            # an Alien that misses the wall falls: not into a void or a lava (9thcmd_evac_lavafields, 14 deaths)
                            if FIX["shaftfloor"] and not any(fy < y2 for fy, _, _ in floors.get(c, ())) and not (FIX["shaftwet"] and wet(c, y2)):
                                continue
                            whole = straight(c, w, y2 + 16, y + 56)
                            if whole:
                                x, z = ox + (c[0] + 0.5 + 0.5 * w[0]) * cs, oz + (c[1] + 0.5 + 0.5 * w[1]) * cs
                                found.append((far + (whole - 1) * SETBACK + (y - y2) * 0.25, n2, n, kk2, kk, y2 + 40.0, (x, y + 40.0, z), w))
                                break
    out, root, joins = [], {}, []

    def find(c):
        while root.get(c, c) != c:
            c = root[c]
        return c
    found.sort(key=lambda f: f[:3])
    picked = {}
    for f in found:
        ca, cb = find(scc[f[1]]), find(scc[f[2]])
        if ca != cb:
            root[ca] = cb
            picked[f[1], f[2]] = f
    # between the openings of one shaft every way (not down to its floor and up again)
    ends = {n for q in picked for n in q}
    for f in found:
        if f[1] in ends and f[2] in ends:
            picked.setdefault((f[1], f[2]), f)
    for score, a, b, ka, kb, low, w, d in picked.values():
        p = ClimbPortal((w[0] - d[0], w[1], w[2] - d[1]), world(ka), world(kb), (float(-d[0]), float(-d[1])))
        q = ClimbPortal(tuple(p), p.top, p.foot, p.normal)
        for r in (p, q):
            r.across = True
            if low is not None:
                r.low = low
        out.append((a, b, p, "climb"))
        # (down such a wall with a ladder on a part of it an Alien does not get from the brim: it lets itself fall where the way is open)
        if score < SETBACK or not any(e[0] == b and e[1] == a and e[3] in ("drop", "hdrop") for e in edges):
            out.append((b, a, q, "climbdown"))
        joins.append(f"{a}->{b} {p.foot[1]:.0f}->{p.top[1]:.0f} at {w[0]:.0f} {w[2]:.0f}")
    gone = set()
    if hanging and (out or FIX["hang"]):
        for e in out:
            graph[e[0]].add(e[1])
        part = strongly_connected(range(len(nodes)), graph)
        reach = SHAFT_WIDE * cs
        gone = {i for i, e in hanging.items() if part[e[0]] == part[e[1]] and (FIX["hang"] or any(
            math.hypot(e[2][0] - p[0], e[2][2] - p[2]) <= reach and min(p.foot[1], p.top[1]) - 64 <= e[2][1] <= p[1] + 64 for _, _, p, _ in out))}
    return out, gone, (f"Aliens' areas: {len(worth)}, wall climbs without a whole wall: {len(hanging)} of {sum(1 for e in edges if e[3] in ('climb', 'climbdown'))}, joined by a shaft's wall: "
                       f"{joins}, hanging climbs dropped: {len(gone)}")


def in_box(t, lo, hi):
    """Does the triangle reach into the box?"""
    poly = list(t)
    for c in (0, 1, 2):
        for h, sign in ((lo[c], 1.0), (hi[c], -1.0)):
            out = []
            for k in range(len(poly)):
                p, q = poly[k - 1], poly[k]
                dp, dq = (p[c] - h) * sign, (q[c] - h) * sign
                if (dp < 0) != (dq < 0):
                    m = dp / (dp - dq)
                    out.append(tuple(p[i] + (q[i] - p[i]) * m for i in (0, 1, 2)))
                if dq >= 0:
                    out.append(q)
            poly = out
            if not poly:
                return False
    return True


def door_boxes(info, obj, exclude_groups, exclude_materials):
    """The boxes of the doors the graph does not have as walls, where they stand while shut, and the ways of the lifts."""
    parts = {n: [] for n in info.auto_exclude + info.parted if n.lower().startswith("door_")}
    if parts:
        load_obj(obj, exclude_groups, exclude_materials, (), None, only=parts)
    out = [([min(p[i] for t in l for p in t) for i in range(3)], [max(p[i] for t in l for p in t) for i in range(3)]) for l in parts.values() if l]
    for l in info.lifts:
        out.append(([l[2][0], min(l[2][1], l[4], l[5]), l[2][2]], [l[3][0], max(l[3][1], l[4], l[5]), l[3][2]]))
    return out


def ladder_cars(info, nodes, edges, a, P, valued=()):
    """Ladder links nobody climbs. A door that opens by a trigger or a switch is no wall in the graph, but on a ladder nobody opens one: the car of an
    elevator whose shaft the ladder is in (UMP3 rc_devils_reach_station: bots hung under it, on its roof and, once it was up,
    along its walls). Returns the ids of the ladder links such a door stands across, shut or open, that are not the only way
    to a start point, an item or 16 waypoints, and a list of them all."""
    use = {n.lower() for n in info.use_doors} | {n.lower() for n in info.ladder_doors} | {l[0].lower() for l in info.lifts}
    names = [n for n in info.auto_exclude + info.parted if n.lower().startswith("door_") and n[5:].lower() not in use]
    climbs = [e for e in edges if e[3] == "ladder" and getattr(e[2], "foot", None) and getattr(e[2], "top", None)]
    if not climbs or not names and not any(getattr(e[2], "walled", False) for e in climbs):
        return set(), []
    parts = {n: [] for n in names}
    if names:
        load_obj(a.obj, a.exclude_groups, a.exclude_materials, (), None, only=parts)
    with open(a.objects, encoding="utf-8") as f:
        data = json.load(f)
    data = data["objects"] if isinstance(data, dict) else data
    move, trig = {}, collections.defaultdict(list)
    for o in data:
        if o.get("class") == "Trigger" and o.get("pos"):
            trig[o.get("name")].append((o["pos"], prop(o, "Dims") or (16.0, 16.0, 16.0)))
        elif o.get("name") and prop(o, "MoveDist") and prop(o, "MoveDir"):
            way, dist = prop(o, "MoveDir"), float(prop(o, "MoveDist"))
            n = math.sqrt(sum(float(v) ** 2 for v in way)) or 1.0
            move["door_" + o["name"].replace(" ", "_").lower()] = [float(v) / n * dist for v in way]
    hits, names_hit = {}, {}
    for e in climbs:
        p, foot, top = e[2], e[2].foot, e[2].top
        lo = (p[0] - 12.0, min(foot[1], top[1]) + P["climb"] + 8.0, p[2] - 12.0)
        hi = (p[0] + 12.0, max(foot[1], top[1]) + 60.0, p[2] + 12.0)
        if getattr(p, "walled", False):
            # (rc_devils' Ladder2: a door that never moves shuts its side exit; the cells know no wall inside a wall)
            hits[id(e)], names_hit[id(e)] = "a wall shut", e
            continue
        for n, tris in parts.items():
            m = move.get(n.lower())
            if any(all(q[i] - d[i] <= hi[i] and q[i] + d[i] >= lo[i] for i in range(3))
                   for t, door in info.touch_doors if "door_" + door.lower() == n.lower() for q, d in trig[t]):
                continue    # who climbs there touches the trigger
            if any(in_box(t, lo, hi) for t in tris):
                hits[id(e)] = f"{n[5:]} shut"
            elif m and any(in_box([[v[i] + m[i] for i in range(3)] for v in t], lo, hi) for t in tris):
                hits[id(e)] = f"{n[5:]} open"
            else:
                continue
            names_hit[id(e)] = e
            break
    if not hits:
        return set(), []
    graph = {n: set() for n in range(len(nodes))}
    for e in edges:
        if id(e) in hits or e[3] in ("climb", "climbdown", "spring", "hdrop"):     # (Marines have no other way)
            continue
        graph[e[0]].add(e[1])
        if e[3] in ("walk", "ladder"):
            graph[e[1]].add(e[0])
    part = strongly_connected(range(len(nodes)), graph)
    size, join = collections.Counter(part.values()), {}
    for n in valued:
        size[part[n]] += 16

    def root(c):
        while c in join:
            c = join[c]
        return c

    gone, out = set(), []
    # those the open door only stands across go back first: the car is not always up
    for k, e in sorted(names_hit.items(), key=lambda v: (hits[v[0]].endswith(" shut"), v[1][:2])):
        ra, rb = root(part[e[0]]), root(part[e[1]])
        only = ra != rb and min(size[ra], size[rb]) >= 16
        if only:
            join[ra] = rb
            size[rb] += size[ra]
        else:
            gone.add(k)
        out.append(f"{hits[k]} across {e[0]}-{e[1]} at {e[2][0]:.0f} {e[2][2]:.0f}, {e[2].foot[1]:.0f}..{e[2].top[1]:.0f}"
                   + (" (kept, the only way)" if only else ""))
    return gone, out


def brk_names(groups, owner_of, info):
    """What stands in a link's way, by name; what to break first, before the door its end opens."""
    out = []
    for g in groups:
        out += [info.opens_by[g]] if g in info.opens_by else []
        out.append(owner_of[g][0])
    return list(dict.fromkeys(out))


def within_blow(foot, b):
    """Whether an Alien on the floor at the foot of a wall climb strikes the breakable at its upper end from there (a window 80
    above the floor: dm_inspacenoonecanhearyouscream's tear doors): 100 from its middle, less than its claws' reach."""
    if not foot or not b:
        return False
    return math.hypot(*(max(b[1][i] + 6.0 - c, 0.0, c - b[2][i]) for i, c in enumerate((foot[0], foot[1] + 45.0, foot[2])))) <= 100.0


def break_links(nodes, edges, cells, bounds, P, info, valued):
    """The links whose body goes through a breakable left out of the walls: walks, drops and jumps get its name ('brk'; 'tear'
    = only Aliens break it), as do high drops and wall climbs with it at their upper end: broken from above, a climb up
    through it waits until it is gone ('after'). A grate over a ladder is broken from both ends. The others go. Only where they join parts nothing else joins both ways, and parts with a
    start point or an item in them ('valued' waypoints) at both ends: no bot breaks a window for nothing."""
    ox, oz, _, _ = bounds
    cs, H, climb = P["cs"], P["agent_height"], P["climb"]
    # group -> (name, for Aliens only); what goes with a breakable stands or falls with it
    owner_of = {g: (g.split("_", 1)[1], b[3]) for b in info.breakables.values() for g in b[4]}
    owner_of.update({g: (b[0], b[3]) for g, b in info.breakables.items()})
    grid = collections.defaultdict(list)
    for group, cols in cells.items():
        for c, spans in cols.items():
            grid[c] += [(lo, hi, group) for lo, hi, _ in spans]

    flat = {g for g, b in info.breakables.items() if b[2][1] - b[1][1] <= FLAT}

    def crossed(pts, arc, only=None):
        hit = {}
        for p, q in zip(pts, pts[1:]):
            d = math.hypot(q[0] - p[0], q[2] - p[2])
            n = max(1, int(d / 6.0))
            y0, y1 = min(p[1], q[1]), max(p[1], q[1])
            for i in range(n + 1):
                t = i / n
                x, z = p[0] + (q[0] - p[0]) * t, p[2] + (q[2] - p[2]) * t
                low = y0 if arc else p[1] + (q[1] - p[1]) * t
                top = (y1 if arc else low) + H + (d * 0.25 if arc else 0.0)
                for dx in (-15.0, 0.0, 15.0):
                    for dz in (-15.0, 0.0, 15.0):
                        for lo, hi, group in grid.get((int((x + dx - ox) / cs), int((z + dz - oz) / cs)), ()):
                            if hi > low + climb and lo < top and (only is None or group in only):
                                hit.setdefault(group)
        return list(hit)

    kept, marked = [], []
    for e in edges:
        a, b, p, kind = e
        if kind in ("lift", "lift1", "teleport"):
            kept.append(e)
            continue
        if kind in ("hdrop", "climb", "climbdown"):
            names = crossed([max(nodes[a][:3], nodes[b][:3], key=lambda c: c[1]), tuple(p)], False)
        else:
            names = crossed([nodes[a][:3], tuple(p), nodes[b][:3]], kind != "walk")
        if kind in ("hdrop", "climb", "climbdown", "ladder") and flat:   # a grate in a floor: anywhere on the way down
            q = getattr(p, "land", None) or p
            names += crossed([(q[0], nodes[a][1], q[2]), (q[0], nodes[b][1], q[2])], True, flat)
        for q in (getattr(p, "foot", None), getattr(p, "top", None)):
            names += crossed([q, q], False) if q else []
        names = list(dict.fromkeys(names))
        if not names:
            kept.append(e)
        elif (kind in ("walk", "drop", "jump", "hdrop", "climb", "climbdown") or kind == "ladder" and not getattr(p, "door", None)) and len(names) <= 4:
            q = tuple.__new__(type(p) if hasattr(p, "__dict__") else HolePortal, p)
            q.__dict__.update(getattr(p, "__dict__", {}))   # (a climb's, a high drop's own points)
            q.after = kind == "climb" and not (FIX["brkreach"] and all(within_blow(getattr(p, "foot", None), info.breakables.get(n)) for n in names))
            q.brk, q.tear = brk_names(names, owner_of, info), any(owner_of[g][1] for g in names)
            marked.append((a, b, q, kind))
    g = collections.defaultdict(set)
    for a, b, _, kind in kept:
        if kind not in ("hdrop", "climb", "climbdown", "spring"):
            g[a].add(b)
            if kind not in ("drop", "jump", "teleport", "swimout", "lift1") and kind not in ONE_WAY_SWIM:
                g[b].add(a)
    scc = strongly_connected(range(len(nodes)), g)
    marked = [e for e in marked if scc[e[0]] != scc[e[1]]]
    worth = {scc[n] for n in valued}
    root = {}

    def find(c):
        while root.get(c, c) != c:
            c = root[c]
        return c
    for a, b, _, _ in marked:   # what lies between the parts worth going to: one cluster per run of openings
        ca, cb = scc[a], scc[b]
        if ca not in worth and cb not in worth and find(ca) != find(cb):
            root[find(ca)] = find(cb)
    ends = collections.defaultdict(set)
    for a, b, _, _ in marked:
        ca, cb = scc[a], scc[b]
        if (ca in worth) != (cb in worth):
            ends[find(cb if ca in worth else ca)].add(ca if ca in worth else cb)
    good = [e for e in marked if all(c in worth or len(ends[find(c)]) >= 2 for c in (scc[e[0]], scc[e[1]]))]
    used = {n for e in good if not e[2].after for n in e[2].brk}
    good = [e for e in good if not e[2].after or used.issuperset(e[2].brk)]
    return kept + good, good


def break_low(low_graph, base, nodes, cells, bounds, P, info):
    """The same mark on the links of the low graph (doorways lower than the agent: suk-hadleyshope's locked doors).
    -> {name: links}"""
    ox, oz, _, _ = bounds
    owner_of = {g: (g.split("_", 1)[1], b[3]) for b in info.breakables.values() for g in b[4]}
    owner_of.update({g: (b[0], b[3]) for g, b in info.breakables.items()})
    grid = collections.defaultdict(list)
    for group, cols in cells.items():
        for c, spans in cols.items():
            grid[c] += [(lo, hi, group) for lo, hi, _ in spans]
    at = lambda n: nodes[n] if n < base else low_graph[0][n - base]
    count = collections.Counter()
    for a, b, p, kind in low_graph[2]:
        hit = {}
        for q, r in ((at(a), p), (p, at(b))):
            n = max(1, int(math.hypot(r[0] - q[0], r[2] - q[2]) / 6.0))
            for i in range(n + 1):
                x, y, z = (q[j] + (r[j] - q[j]) * i / n for j in range(3))
                for dx in (-12.0, 12.0):
                    for dz in (-12.0, 12.0):
                        for lo, hi, group in grid.get((int((x + dx - ox) / P["cs"]), int((z + dz - oz) / P["cs"])), ()):
                            if hi > y + P["climb"] and lo < y + p.head:
                                hit.setdefault(group)
        if hit:
            p.brk = brk_names(hit, owner_of, info)
            p.tear, p.after = any(owner_of[g][1] for g in hit), False
            count.update(p.brk)
    return count


BODY_WIDE = 24.4       # a standing adult Alien is 24 to each side, and flush with a corner it does not pass
WIDE_GOAL = 26.0       # the room the shifted points are given where there is some
WIDE_NOTE = 24.4       # walk links narrower than this get a 'we' line


def body_room(nodes, edges, tris, swim_nodes=(), tight=None):
    """How far the straight legs bots walk (waypoint, portal, waypoint) keep from the walls, from the triangles
    themselves: the engine's body boxes are square and never turn, so the distance is the larger of the two axes' (exact,
    no sampling). Marines and Predators are 15 to each side, Aliens 24: on the 16 grid a waypoint is often exactly 24 from
    a wall's corner, and the Alien stops at it (UMP3, 12 maps: two thirds of the Aliens' pushes, none of the others').
    Returns the waypoints to move ({i: (x, z)}), the walk portals to move ({(a, b): (x, z)}) and the links that stay
    narrow ({(a, b): free half-width}).
    tight (FIX legroom): a dict to fill with the drops, climbs and jumps whose way on the flat, from the waypoint to the ledge or
    from it, is too narrow for an Alien: {(a, b): (half-width, 'wc' kinds)}. A waypoint's cells also meet at their corners: the
    ledge at dm_compound -776 64 -504 belongs to the waypoint behind a post and a fence, 32 x 32 between their corners, and
    every tenth match an Alien that had climbed up there stood in that corner. Lenient: a body that goes round the corners
    within 48 of the straight line passes, and where one of 28 does not either the test does not understand the place."""
    CELL = 64.0
    grid = collections.defaultdict(list)
    steep = set()     # FIX steepside: a slope too steep to stand on is in the way from its foot on, not only over a step's
    # height (UMP3 dm_bw.lv908 -7791 0 7300: 42 between a truck and the foot of a rock wall, more higher up; Aliens stood there)
    for t in tris:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = t
        ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        n = math.sqrt(nx * nx + ny * ny + nz * nz)
        if n < 1e-6 or ny > 0.7 * n:   # floors one stands on
            continue
        if FIX["steepside"] and ny > 0.1 * n:
            steep.add(id(t))
        for i in range(int(min(ax, bx, cx) // CELL), int(max(ax, bx, cx) // CELL) + 1):
            for j in range(int(min(az, bz, cz) // CELL), int(max(az, bz, cz) // CELL) + 1):
                grid[i, j].append(t)

    def slab(t, lo, hi):
        """The triangle between two heights, seen from above."""
        poly = list(t)
        for h, sign in ((lo, 1.0), (hi, -1.0)):
            out = []
            for k in range(len(poly)):
                p, q = poly[k - 1], poly[k]
                dp, dq = (p[1] - h) * sign, (q[1] - h) * sign
                if (dp < 0) != (dq < 0):
                    m = dp / (dp - dq)
                    out.append((p[0] + (q[0] - p[0]) * m, h, p[2] + (q[2] - p[2]) * m))
                if dq >= 0:
                    out.append(q)
            poly = out
            if not poly:
                break
        return [(p[0], p[2]) for p in poly]

    def around(x0, z0, x1, z1, lo, hi, reach):
        """The walls near a leg, as convex outlines."""
        out, seen = [], set()
        x0, x1, z0, z1 = min(x0, x1) - reach, max(x0, x1) + reach, min(z0, z1) - reach, max(z0, z1) + reach
        for i in range(int(x0 // CELL), int(x1 // CELL) + 1):
            for j in range(int(z0 // CELL), int(z1 // CELL) + 1):
                for t in grid.get((i, j), ()):
                    if id(t) in seen:
                        continue
                    seen.add(id(t))
                    a, b, c = t
                    if (max(a[1], b[1], c[1]) <= lo or min(a[1], b[1], c[1]) >= hi or max(a[0], b[0], c[0]) < x0 or
                            min(a[0], b[0], c[0]) > x1 or max(a[2], b[2], c[2]) < z0 or min(a[2], b[2], c[2]) > z1):
                        continue
                    o = slab(t, lo - 22.0 if id(t) in steep else lo, hi)
                    if o:
                        out.append(o)
        return out

    def pt_seg(px, pz, ax, az, bx, bz):
        """Distance (the larger of the two axes') of a point from a segment."""
        ex, ez, dx, dz = bx - ax, bz - az, ax - px, az - pz
        best = max(abs(dx), abs(dz))
        for num, den in ((-(dx + ex), 0.0), (-dx, ex), (-dz, ez), (dz - dx, ex - ez), (-dz - dx, ex + ez)):
            m = 1.0 if den == 0.0 else num / den
            if 0.0 < m <= 1.0:
                best = min(best, max(abs(dx + ex * m), abs(dz + ez * m)))
        return best

    def cross(p, q, a, b):
        def side(u, v, w):
            return (v[0] - u[0]) * (w[1] - u[1]) - (v[1] - u[1]) * (w[0] - u[0])
        return side(p, q, a) * side(p, q, b) < 0 and side(a, b, p) * side(a, b, q) < 0

    def room(p, q, walls, cap=WIDE_GOAL):
        """Free half-width of the leg p -> q (x, z)."""
        best = cap
        x0, x1, z0, z1 = min(p[0], q[0]), max(p[0], q[0]), min(p[1], q[1]), max(p[1], q[1])
        for o in walls:
            xs, zs = [v[0] for v in o], [v[1] for v in o]
            if min(xs) - x1 >= best or x0 - max(xs) >= best or min(zs) - z1 >= best or z0 - max(zs) >= best:
                continue
            n = len(o)
            inside = n > 2
            sign = 0
            for k in range(n):
                a, b = o[k - 1], o[k]
                if cross(p, q, a, b):
                    return 0.0
                best = min(best, pt_seg(a[0], a[1], p[0], p[1], q[0], q[1]), pt_seg(p[0], p[1], a[0], a[1], b[0], b[1]),
                           pt_seg(q[0], q[1], a[0], a[1], b[0], b[1]))
                if inside:
                    c = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
                    if abs(c) > 1e-3:
                        if sign and (c > 0) != (sign > 0):
                            inside = False
                        sign = 1 if c > 0 else -1
            if inside and sign:
                return 0.0
        return best

    def band(*ys):
        return max(ys) + 26.0, min(ys) + 102.0   # over what a body steps on, up to a Drone's head

    steps = sorted(((dx, dz) for dx in (-12, -8, -4, -2, 0, 2, 4, 8, 12) for dz in (-12, -8, -4, -2, 0, 2, 4, 8, 12)),
                   key=lambda d: (math.hypot(*d), d))

    def moved(x, z, walls, legs, most):
        """The nearest point to (x, z) with room to spare to all the legs' other ends, else the roomiest."""
        best, best_w = (x, z), -1.0
        for dx, dz in steps:
            if max(abs(dx), abs(dz)) > most:
                continue
            c = (x + dx, z + dz)
            if dx or dz:
                if room((x, z), c, walls, 9.0) < 8.0:   # not through a wall
                    continue
            w = min(room(c, e, walls) for e in legs(c))
            if w > best_w + 0.25:
                best, best_w = c, w
                if w >= WIDE_GOAL - 0.5:
                    break
        return best, best_w

    new_nodes, new_portals, narrow = {}, {}, {}
    walks = [(a, b, p) for a, b, p, kind in edges
             if kind == "walk" and type(p) is tuple and a not in swim_nodes and b not in swim_nodes]
    # swimmers too: a waypoint 28 beside a slanting wall, and Aliens stopped 10 short of it for 4 s each time (UMP3 evac_london_sewer's
    # sewer 7016 -3032 -3064; FIX swimroom). Only moved, never called narrow: nobody is kept out of the water by it
    wet = [(a, b, p) for a, b, p, kind in edges if kind == "swim" and type(p) is tuple] if FIX["swimroom"] else []
    swims = {(a, b) for a, b, _ in wet} | {(b, a) for a, b, _ in wet}
    walks += wet
    for i in sorted({n for a, b, _ in walks for n in (a, b)}):
        x, y, z = nodes[i]
        walls = around(x, z, x, z, *band(y), 40.0)
        if walls and room((x, z), (x, z), walls) < WIDE_GOAL - 0.5:
            c, _ = moved(x, z, walls, lambda c: (c,), 8)
            if c != (x, z):
                new_nodes[i] = c
    for a, b, p in walks:
        na, nb = nodes[a], nodes[b]
        pa, pb = new_nodes.get(a, (na[0], na[2])), new_nodes.get(b, (nb[0], nb[2]))
        x0, x1 = min(pa[0], pb[0], p[0]), max(pa[0], pb[0], p[0])
        z0, z1 = min(pa[1], pb[1], p[2]), max(pa[1], pb[1], p[2])
        la, lb = band(na[1], p[1]), band(p[1], nb[1])
        wa = around(x0, z0, x1, z1, *la, 40.0)
        wb = wa if la == lb else around(x0, z0, x1, z1, *lb, 40.0)
        if not wa and not wb:
            continue
        c = (p[0], p[2])
        w = min(room(pa, c, wa), room(c, pb, wb))
        if w < WIDE_GOAL - 0.5:
            both = wa if wa is wb else wa + wb
            c2, _ = moved(p[0], p[2], both, lambda c: (pa, pb), 12)
            w2 = min(room(pa, c2, wa), room(c2, pb, wb))
            if w2 > w + 0.25:
                c, w = c2, w2
                new_portals[a, b] = c
        if w < WIDE_NOTE and (a, b) not in swims:
            narrow[a, b] = min(w, narrow.get((a, b), w))

    def passes(p, q, walls, half):
        """a body's middle gets from p to q between the walls, within 48 of them, in steps of 4"""
        x0, z0 = min(p[0], q[0]) - 48.0, min(p[1], q[1]) - 48.0
        nx, nz = int((max(p[0], q[0]) + 48.0 - x0) / 4) + 1, int((max(p[1], q[1]) + 48.0 - z0) / 4) + 1
        free = {}

        def ok(c):
            if c not in free:
                w = (x0 + c[0] * 4.0, z0 + c[1] * 4.0)
                free[c] = 0 <= c[0] < nx and 0 <= c[1] < nz and room(w, w, walls, half + 1.0) >= half
            return free[c]

        def ends(e):    # (where a waypoint or a ledge's point stands closer to a wall itself: the free places beside it)
            i, j = int((e[0] - x0) / 4 + 0.5), int((e[1] - z0) / 4 + 0.5)
            return {(i + k, j + l) for k in range(-5, 6) for l in range(-5, 6) if ok((i + k, j + l))}

        goal, stack = ends(q), list(ends(p))
        if not goal or not stack:
            return False
        seen = set(stack)
        while stack:
            c = stack.pop()
            if c in goal:
                return True
            for d in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)):
                if d not in seen and ok(d):
                    seen.add(d)
                    stack.append(d)
        return False

    if tight is not None:
        found = {}
        for a, b, p, kind in edges:
            if kind not in ("drop", "hdrop", "jump", "climb", "climbdown") or a in swim_nodes or b in swim_nodes or \
                    getattr(p, "brk", None) or getattr(p, "hole", None) or getattr(p, "side", 0) or getattr(p, "across", False):
                continue
            legs = [(a, p)]
            if kind in ("climb", "climbdown"):
                legs = [(a, p.foot), (b, p.top)] if kind == "climb" else [(a, p.top), (b, p.foot)]
            bad = False
            for i, m in legs:
                n = nodes[i]
                u, v = new_nodes.get(i, (n[0], n[2])), (m[0], m[2])
                if abs(n[1] - m[1]) > 40.0 or math.dist(u, v) > 400.0:
                    continue
                walls = around(min(u[0], v[0]), min(u[1], v[1]), max(u[0], v[0]), max(u[1], v[1]), *band(n[1], m[1]), 76.0)
                if walls and room(u, v, walls) < 22.0 and not passes(u, v, walls, 23.0) and passes(u, v, walls, 14.0):
                    bad = True
                    break
            k = "climb" if kind in ("climb", "climbdown") else "jump" if kind == "jump" else "drop"
            found.setdefault((a, b), {}).setdefault(k, []).append(bad)
        for pair, kinds in found.items():
            # (the 'wc' line's last number: 1 the drop too, 2 the jump too; it always holds for the climb)
            bad = {k for k, v in kinds.items() if all(v)}
            if bad and ("climb" in bad or "climb" not in kinds):
                tight[pair] = 15.0, ("drop" in bad) + 2 * ("jump" in bad)
    return new_nodes, new_portals, narrow


TALL_WIDE, TALL_HIGH = 23.75, 140.0      # a standing Predalien: 24 to each side


def tall_heads(nodes, edges, tris, rooms=None, swim_nodes=()):
    """Where a standing Predalien's head does not pass though every cell's floor has 140 over it: headroom() measures over each
    cell's own floor, the body (48 wide) rests on the highest step under it and its shoulders meet the lowest beam over it (UMP3
    rfw_hadleys_hope, a stair under a beam: 144 over each step, 128 for the body; tdm_backstreets_v1-2, a round sewer: 144 in the
    middle, 119 at its shoulders). From the triangles, every 8 units of the legs bots walk (waypoint, portal, waypoint), a drop's
    way to its edge, a jump's way over its ledge. Only what is free for a body up to a Drone's head (102): crouching does not
    help where the way is too narrow. {(a, b): clear height}"""
    CELL = 64.0
    floors, walls = collections.defaultdict(list), collections.defaultdict(list)
    for t in tris:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = t
        ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        n = math.sqrt(nx * nx + ny * ny + nz * nz)
        if n < 1e-6:
            continue
        box = min(ax, bx, cx), max(ax, bx, cx), min(ay, by, cy), max(ay, by, cy), min(az, bz, cz), max(az, bz, cz), t
        grid = floors if ny > 0.7 * n else walls
        for i in range(int(box[0] // CELL), int(box[1] // CELL) + 1):
            for j in range(int(box[4] // CELL), int(box[5] // CELL) + 1):
                grid[i, j].append(box)

    def cut(poly, axis, h, sign):
        out = []
        for k in range(len(poly)):
            p, q = poly[k - 1], poly[k]
            dp, dq = (p[axis] - h) * sign, (q[axis] - h) * sign
            if (dp < 0) != (dq < 0):
                m = dp / (dp - dq)
                out.append(tuple(p[i] + (q[i] - p[i]) * m for i in range(3)))
            if dq >= 0:
                out.append(q)
        return out

    def near(grid, x, z, lo, hi, r):
        """what of the triangles lies over the square round (x, z), between two heights: their lowest and highest points"""
        out, seen = [], set()
        x0, x1, z0, z1 = x - r, x + r, z - r, z + r
        for i in range(int(x0 // CELL), int(x1 // CELL) + 1):
            for j in range(int(z0 // CELL), int(z1 // CELL) + 1):
                for b in grid.get((i, j), ()):
                    if b[0] >= x1 or b[1] <= x0 or b[4] >= z1 or b[5] <= z0 or b[2] >= hi or b[3] <= lo or id(b) in seen:
                        continue
                    seen.add(id(b))
                    poly = b[6]
                    for axis, h, sign in ((0, x0, 1.0), (0, x1, -1.0), (2, z0, 1.0), (2, z1, -1.0), (1, lo, 1.0), (1, hi, -1.0)):
                        poly = cut(poly, axis, h, sign)
                        if not poly:
                            break
                    else:
                        ys = [q[1] for q in poly]
                        out.append((min(ys), max(ys)))
        return out

    known = {}

    def head_at(x, y, z):
        """the clear height over the body's floor there, None: free, or a wall at the body's own height"""
        key = round(x), round(y / 4.0), round(z)
        if key in known:
            return known[key]
        r, res = TALL_WIDE, None
        if near(walls, x, z, y + 60.0, y + TALL_HIGH + 26.0, r):     # (mostly nothing)
            under = near(floors, x, z, y - 40.0, y + 25.9, r)
            f = max((v[1] for v in under), default=y)
            over = near(walls, x, z, f + 102.0, f + TALL_HIGH - 0.5, r)
            if over and not near(walls, x, z, f + 26.0, f + 101.0, r):
                res = min(v[0] for v in over) - f
        known[key] = res
        return res

    new_nodes, new_portals = (rooms[0], rooms[1]) if rooms else ({}, {})
    out = {}
    for a, b, p, kind in edges:
        if kind not in ("walk", "drop", "jump") or a in swim_nodes or b in swim_nodes or getattr(p, "low", None) is not None:
            continue
        na, nb = nodes[a], nodes[b]
        qa, qb = new_nodes.get(a, (na[0], na[2])), new_nodes.get(b, (nb[0], nb[2]))
        qp = new_portals.get((a, b), (p[0], p[2])) if kind == "walk" else (p[0], p[2])
        A, B, M = (qa[0], na[1], qa[1]), (qb[0], nb[1], qb[1]), (qp[0], p[1], qp[1])
        # (a jump up: over its ledge; one over a gap: to its edge, and where it ends)
        legs = [(A, M), (M, B)] if kind == "walk" else [(A, M)] if kind == "drop" else \
            [((M[0], nb[1], M[2]), B)] if nb[1] > p[1] + 8.0 else [(A, M), (B, B)]
        best = None
        for q, r in legs:
            n = max(1, int(math.hypot(r[0] - q[0], r[2] - q[2]) / 8.0 + 0.5))
            for i in range(n + 1):
                h = head_at(*(q[j] + (r[j] - q[j]) * i / n for j in range(3)))
                if h is not None and (best is None or h < best):
                    best = h
        if best is not None:
            out[a, b] = min(best, out.get((a, b), best))
    return out


def climb_room(nodes, edges, tris, ladders=()):
    """The wall climbs an Alien (48 wide) does not get straight up or down: those where it does a step or two along the wall,
    {(a, b): (x, z) of the wall point there} (UMP3 dm_bw.lv908: Aliens stood on a ledge 24 beside the climb in every other
    match), and those in a shaft too narrow for it, {(a, b): (the widest body that gets through / 2, 1 if the drop a -> b,
    when there is one, goes down the same shaft)}.
    climb_pairs looks at the one cell before the wall (UMP3 dm_avppiramid: 28 between the wall and the edge of a floor).
    Seen in slices 16 high from the floor to the ledge: is there a way up for the body's middle, sidestepping included? A
    lenient test: what it reports is really too narrow."""
    CELL = 64.0
    legs, drops = {}, {}
    for a, b, p, kind in edges:
        if kind in ("drop", "hdrop"):
            drops.setdefault((a, b), []).append(p)
        if kind in ("climb", "climbdown"):
            legs.setdefault((min(a, b), max(a, b)), []).append((a, b, p))
    if not legs:
        return {}, {}
    grid = collections.defaultdict(list)
    for t in tris:
        xs, zs = (t[0][0], t[1][0], t[2][0]), (t[0][2], t[1][2], t[2][2])
        for i in range(int(min(xs) // CELL), int(max(xs) // CELL) + 1):
            for j in range(int(min(zs) // CELL), int(max(zs) // CELL) + 1):
                grid[i, j].append(t)

    def cut(poly, axis, lo, hi):
        for h, sign in ((lo, 1.0), (hi, -1.0)):
            out = []
            for k in range(len(poly)):
                p, q = poly[k - 1], poly[k]
                dp, dq = (p[axis] - h) * sign, (q[axis] - h) * sign
                if (dp < 0) != (dq < 0):
                    m = dp / (dp - dq)
                    out.append(tuple(p[c] + (q[c] - p[c]) * m for c in (0, 1, 2)))
                if dq >= 0:
                    out.append(q)
            poly = out
            if not poly:
                break
        return poly

    def passes(near, n_axis, sign, face, side, lo, hi, half, sides, off=88.0):
        """Does a body this wide get up, sidestepping within 'sides', at most 'off' from the wall? t = the distance of its middle from the wall's face."""
        strips = {}
        for s in sides:
            polys = [cut(t, 2 - n_axis, side + s - half + 0.5, side + s + half - 0.5) for t in near]
            strips[s] = [p for p in polys if p]
        at = {s: [(8.0, min(56.0, off))] for s in sides if abs(s) <= 16}   # where it may be: before the wall
        h = lo
        while h < hi:
            free = {}
            for s, polys in strips.items():
                walls = []
                for p in polys:
                    q = cut(p, 1, h, min(h + 16.0, hi))
                    if q:
                        ts = [(v[n_axis] - face) * sign for v in q]
                        walls.append((min(ts) - half, max(ts) + half))
                walls.sort()
                gaps, t = [], -32.0
                for w0, w1 in walls:
                    if w0 > t:
                        gaps.append((t, min(w0, off)))
                    t = max(t, w1)
                    if t >= off:
                        break
                if t < off:
                    gaps.append((t, off))
                free[s] = gaps
            todo = [(s, g) for s in free for g in free[s] if any(g[0] < f[1] and f[0] < g[1] for f in at.get(s, ()))]
            seen = set(todo)
            while todo:
                s, g = todo.pop()
                for s2 in (s - 8, s + 8):
                    for f in free.get(s2, ()):
                        if (s2, f) not in seen and g[0] < f[1] and f[0] < g[1]:
                            seen.add((s2, f))
                            todo.append((s2, f))
            if not seen:
                return False
            at = {}
            for s, g in seen:
                at.setdefault(s, []).append(g)
            h += 16.0
        return True

    def floor_at(x, y, z, near):
        for a, b, c in near:
            d = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])   # > 0: faces up
            if d <= 1e-6:
                continue
            v = ((z - a[2]) * (c[0] - a[0]) - (x - a[0]) * (c[2] - a[2])) / d
            w = ((b[2] - a[2]) * (x - a[0]) - (b[0] - a[0]) * (z - a[2])) / d
            if v >= -1e-6 and w >= -1e-6 and v + w <= 1.000001 and abs(a[1] + (b[1] - a[1]) * v + (c[1] - a[1]) * w - y) <= 26.0:
                return True
        return False

    def fronts(near, n_axis, sign, face, s0, s1, lo, hi):
        """How far the walls between s0 and s1 (along the wall) stand out of its face (-6 to 24), each 16 of the height."""
        polys, out, h = [p for p in (cut(t, 2 - n_axis, s0, s1) for t in near) if p], [], lo
        while h < hi:
            ts = [max((v[n_axis] - face) * sign for v in q) for q in (cut(p, 1, h + 2.0, min(h + 14.0, hi)) for p in polys) if q]
            out.append(max((t for t in ts if -6.0 < t < 24.5), default=None))
            h += 16.0
        return out

    def plate(near, n_axis, sign, face, side, lo, hi):
        """FIX platemid: a climb right beside a ladder, the ladder's plate (8 out of the wall) under one half of the Alien's body (62 wide on
        a wall), and no room for it further from the ladder: it hung on the wall next to the plate, was pushed off it and fell (UMP3
        9thcmd_evac_subway_beta, a shaft of 128 x 128, the Aliens' only way up: 36 of 75 got up, 54 of 75 on the plate). (along the wall, out
        of it) to the plate's middle, or None."""
        def flat(c):    # how far out of the face its body lies flat on a wall at c, None: it does not
            wide = fronts(near, n_axis, sign, face, c - 30.5, c + 30.5, lo, hi)
            parts = [fronts(near, n_axis, sign, face, c + d - 4.0, c + d + 4.0, lo, hi) for d in (-12.0, 0.0, 12.0)]
            if sum(w is not None and all(m is not None and w - m < 1.5 for m in ms) for w, *ms in zip(wide, *parts)) < 0.9 * len(wide):
                return None
            out = sorted(w for w in wide if w is not None)
            return max(0.0, out[len(out) // 2])
        for _, a, b in ladders:
            s = (a[2 - n_axis] + b[2 - n_axis]) / 2 - side
            if not (12.0 < abs(s) <= 56.0 and a[2 - n_axis] < side + 31.0 and b[2 - n_axis] > side - 31.0 and
                    a[n_axis] - 24.0 < face < b[n_axis] + 24.0 and min(b[1], hi) - max(a[1], lo) > 0.5 * (hi - lo)):
                continue
            wide, mid = (fronts(near, n_axis, sign, face, side - w, side + w, lo, hi) for w in (30.5, 6.0))
            if sum(w is not None and (m is None or w - m > 1.5) for w, m in zip(wide, mid)) <= 0.35 * len(wide):
                continue     # its body lies flat on the wall
            away = -8.0 if s > 0 else 8.0
            if any(passes(near, n_axis, sign, face, side + k * away, lo, hi, BODY_WIDE, (0,), 40.0) and flat(side + k * away) is not None
                   for k in (1, 2, 3, 4)):
                continue     # (it finds that place by itself: none of 18 such climbs took long)
            out = flat(side + s)
            if out is not None:
                return s, out
        return None

    shifts, narrow = {}, {}
    for pair, climbs in legs.items():
        spots = {}
        for a, b, p in climbs:
            spots.setdefault((p[0], p[2], p.normal), []).append((a, b, p))
        for (x, z, (nx, nz)), same in spots.items():
            p = same[0][2]
            lo, hi = min(p.foot[1], p.top[1]) + 32.0, max(p.foot[1], p.top[1]) - 8.0
            if hi <= lo or abs(nx) + abs(nz) != 1:
                continue
            n_axis, sign = (0, nx) if nx else (2, nz)
            face, side = (x - nx, z) if nx else (z - nz, x)
            near, floors, seen = [], [], set()
            for i in range(int((x - 90) // CELL), int((x + 90) // CELL) + 1):
                for j in range(int((z - 90) // CELL), int((z + 90) // CELL) + 1):
                    for t in grid.get((i, j), ()):
                        if id(t) not in seen:
                            seen.add(id(t))
                            low, high = min(v[1] for v in t), max(v[1] for v in t)
                            if high >= lo and low <= hi:
                                near.append(t)
                            if low <= lo and high >= lo - 58.0:
                                floors.append(t)
            foot = p.foot if p.foot[1] < p.top[1] else p.top
            to = plate(near, n_axis, sign, face, side, lo, hi) if FIX["platemid"] else None
            if to and passes(near, n_axis, sign, face, side + to[0], lo, hi, BODY_WIDE, (0,), 40.0):
                dx, dz = (nx * to[1], to[0]) if nx else (to[0], nz * to[1])
                if floor_at(foot[0] + dx, foot[1], foot[2] + dz, floors):
                    print("climb on a ladder's plate, not beside it: %d-%d %.0f %.0f %.0f -> %.0f %.0f" % (*pair, x, lo - 32.0, z, x + dx, z + dz))
                    for a, b, _ in same:
                        shifts[a, b] = x + dx, z + dz
                    continue
            step = None
            for s in (0, 8, -8, 16, -16):   # nearly all climbs pass at 0
                if passes(near, n_axis, sign, face, side + s, lo, hi, BODY_WIDE, (0,), 40.0):
                    dx, dz = (0, s) if nx else (s, 0)
                    if not s or floor_at(foot[0] + dx, foot[1], foot[2] + dz, floors):
                        step = s
                        break
            if step is not None:
                if step:
                    for a, b, _ in same:
                        shifts[a, b] = x + dx, z + dz
                continue
            for half in (BODY_WIDE, 20.0, 16.0, 12.0, 8.0):
                if passes(near, n_axis, sign, face, side, lo, hi, half, range(-40, 41, 8)):
                    break
            else:
                half = 0.0
            if half < BODY_WIDE:
                for a, b, _ in same:
                    down = drops.get((a, b), ())
                    narrow[a, b] = half, int(bool(down) and all(max(abs(d[0] - x), abs(d[2] - z)) <= 40.0 for d in down))
    return shifts, narrow


def foot_room(edges, shifts, tris):
    """FIX footfree: the foot of a wall climb is the first point an Alien runs to; where its body (24 to each side, seen from 27
    to 100 over the floor) stands in a wall or a pane there, it never gets to that point and pushes on the spot (UMP3 dm_safe:
    7 times in a match, beside a pane; such climbs were ten times as often a stuck place as the others). The nearest place it has
    room at, up to 32 farther from the wall and 16 to the sides, on the same floor. Changes the portals; returns their number."""
    CELL, HALF = 64.0, 23.5
    legs = {}
    for a, b, p, kind in edges:
        if kind in ("climb", "climbdown") and not getattr(p, "across", False):
            legs.setdefault(id(p), (a, b, p))
    if not legs:
        return 0
    grid = collections.defaultdict(list)
    for t in tris:
        xs, zs = (t[0][0], t[1][0], t[2][0]), (t[0][2], t[1][2], t[2][2])
        for i in range(int(min(xs) // CELL), int(max(xs) // CELL) + 1):
            for j in range(int(min(zs) // CELL), int(max(zs) // CELL) + 1):
                grid[i, j].append(t)

    def near(x, z, r):
        out = {}
        for i in range(int((x - r) // CELL), int((x + r) // CELL) + 1):
            for j in range(int((z - r) // CELL), int((z + r) // CELL) + 1):
                for t in grid.get((i, j), ()):
                    out[id(t)] = t
        return list(out.values())

    def taken(x, z, lo, hi, some):
        for t in some:
            poly = list(t)
            for axis, h, sign in ((1, lo, 1.0), (1, hi, -1.0), (0, x - HALF, 1.0), (0, x + HALF, -1.0), (2, z - HALF, 1.0), (2, z + HALF, -1.0)):
                out = []
                for k in range(len(poly)):
                    p, q = poly[k - 1], poly[k]
                    dp, dq = (p[axis] - h) * sign, (q[axis] - h) * sign
                    if (dp < 0) != (dq < 0):
                        m = dp / (dp - dq)
                        out.append(tuple(p[c] + (q[c] - p[c]) * m for c in (0, 1, 2)))
                    if dq >= 0:
                        out.append(q)
                poly = out
                if not poly:
                    break
            if poly:
                return True
        return False

    def floored(x, y, z, some):
        for a, b, c in some:
            d = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])   # > 0: faces up
            if d <= 1e-6:
                continue
            v = ((z - a[2]) * (c[0] - a[0]) - (x - a[0]) * (c[2] - a[2])) / d
            w = ((b[2] - a[2]) * (x - a[0]) - (b[0] - a[0]) * (z - a[2])) / d
            if v >= -1e-6 and w >= -1e-6 and v + w <= 1.000001 and abs(a[1] + (b[1] - a[1]) * v + (c[1] - a[1]) * w - y) <= 16.0:
                return True
        return False

    tries = sorted(((out, side) for out in range(0, 33, 4) for side in range(-16, 17, 4)), key=lambda t: (abs(t[0]) + 1.5 * abs(t[1]), t))
    moved = 0
    for a, b, p in legs.values():
        low = p.foot if p.foot[1] < p.top[1] else p.top
        dx = dz = 0.0
        if (a, b) in shifts:
            dx, dz = shifts[a, b][0] - p[0], shifts[a, b][1] - p[2]
        x, y, z = low[0] + dx, low[1], low[2] + dz
        lo, hi = y + 27.0, min(y + 100.0, max(p.foot[1], p.top[1]) - 4.0)
        some = near(x, z, 60.0)
        if hi <= lo or not taken(x, z, lo, hi, some):
            continue
        nx, nz = p.normal
        for out, side in tries:
            x1, z1 = x + nx * out - nz * side, z + nz * out + nx * side
            # (there and straight before the wall point: from beside a pane it does not get round to its front)
            x2, z2 = (x1, p[2] + dz) if nx else (p[0] + dx, z1)
            if (out or side) and floored(x1, y, z1, some) and not taken(x1, z1, lo, hi, some) and not taken(x2, z2, lo, hi, some):
                spot = (x1 - dx, y, z1 - dz)
                if low is p.foot:
                    p.foot = spot
                else:
                    p.top = spot
                moved += 1
                break
    return moved


def drop_room(nodes, edges, tris, shut=None):
    """FIX dropfit: the drops an Alien (48 wide, 104 high) does not fall through: a hole narrower than its body, or a wall
    above it that keeps the body half on the ledge it leaves (UMP3 dm_bw.salvage: 45 between a ladder's face and the wall over
    the opening; every Aliens' stuck place of the map). {(a, b): (free half-width, 1)}, for the 'wc' lines: the Aliens take
    another way where there is one. (Straight ahead a hole of just its width will do: the wall across stops it at the right place; to the sides nothing
    does, there it needs 3 to spare.)
    The body's feet go down 16 at a time from the ledge; for all its height at once, where may its middle be, in front of
    the ledge (t) and to the sides (s)? Lenient as climb_room: up to 40 to the sides, 88 out, floors (the ledge's own, a
    slope it goes down) are no walls, 4 units between one height and the next do not count, and a drop where a body 16 wide
    is held up as well is left alone (the test does not understand it).
    shut (--fix dropslit): takes the drops where a body of 20 or 12 falls through but none of 28 (a Marine's or a Predator's is 30):
    nobody does (UMP3 =sc=slaughterhouse -232 272 1480: a slit of 16 between a slab and the first tread of a stair; a bot a match stood on it)."""
    CELL = 64.0
    drops = [(a, b, p) for a, b, p, kind in edges if kind == "drop" and not getattr(p, "brk", None) and not getattr(p, "hole", None)
             and not getattr(p, "side", 0)]
    if not drops:
        return {}
    grid = collections.defaultdict(list)
    for t in tris:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = t
        ny = (bz - az) * (cx - ax) - (bx - ax) * (cz - az)
        if ny > 0 and ny > 0.7 * math.sqrt(((by - ay) * (cz - az) - (bz - az) * (cy - ay)) ** 2 + ny * ny +
                                           ((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) ** 2):
            continue
        xs, zs = (ax, bx, cx), (az, bz, cz)
        box = (min(xs), min(v[1] for v in t), min(zs), max(xs), max(v[1] for v in t), max(zs))
        for i in range(int(box[0] // CELL), int(box[3] // CELL) + 1):
            for j in range(int(box[2] // CELL), int(box[5] // CELL) + 1):
                grid[i, j].append((box, t))

    def cut(poly, axis, lo, hi):
        for h, sign in ((lo, 1.0), (hi, -1.0)):
            out = []
            for k in range(len(poly)):
                p, q = poly[k - 1], poly[k]
                dp, dq = (p[axis] - h) * sign, (q[axis] - h) * sign
                if (dp < 0) != (dq < 0):
                    m = dp / (dp - dq)
                    out.append(tuple(p[c] + (q[c] - p[c]) * m for c in (0, 1, 2)))
                if dq >= 0:
                    out.append(q)
            poly = out
            if not poly:
                break
        return poly

    def falls(near, axis, sign, face, side, top, bottom, half, sides):
        at = None
        strips = {}
        for s in sides:
            polys = [cut(t, 2 - axis, side + s - half + 0.5, side + s + half - 0.5) for _, t in near]
            strips[s] = [q for q in polys if q]
        f = top
        while f > bottom:
            free = {}
            for s, polys in strips.items():
                walls = []
                for q in polys:
                    q = cut(q, 1, f + 2.0, f + 102.0)
                    if q:
                        ts = [(v[axis] - face) * sign for v in q]
                        walls.append((min(ts) - half + 0.5, max(ts) + half - 0.5))
                walls.sort()
                gaps, t = [], 0.0
                for w0, w1 in walls:
                    if w0 > t:
                        gaps.append((t, min(w0, 88.0)))
                    t = max(t, w1)
                    if t >= 88.0:
                        break
                if t < 88.0:
                    gaps.append((t, 88.0))
                free[s] = [e for e in gaps if not s or e[1] - e[0] >= 3.0]
            if at is None:
                at = {s: g for s, g in free.items() if abs(s) <= 24}   # where it stands on the ledge
                if not any(at.values()):
                    return False
            todo = [(s, g) for s in free for g in free[s] if any(g[0] < e[1] + 4.0 and e[0] < g[1] + 4.0 for e in at.get(s, ()))]
            seen = set(todo)
            while todo:
                s, g = todo.pop()
                for s2 in (s - 8, s + 8):
                    for e in free.get(s2, ()):
                        if (s2, e) not in seen and g[0] < e[1] and e[0] < g[1]:
                            seen.add((s2, e))
                            todo.append((s2, e))
            if not seen:
                return False
            at = {}
            for s, g in seen:
                at.setdefault(s, []).append(g)
            f -= 16.0
        return True

    narrow = {}
    for a, b, p in drops:
        to = nodes[b]
        dx, dz = to[0] - p[0], to[2] - p[2]
        if max(abs(dx), abs(dz)) < 8.0:
            continue
        axis = 0 if abs(dx) >= abs(dz) else 2
        sign = 1 if (dx if axis == 0 else dz) > 0 else -1
        top, bottom = p[1], to[1] + 24.0
        if top - bottom < 16.0:
            continue
        x, z = p[0], p[2]
        near, seen = [], set()
        for i in range(int((x - 116) // CELL), int((x + 116) // CELL) + 1):
            for j in range(int((z - 116) // CELL), int((z + 116) // CELL) + 1):
                for e in grid.get((i, j), ()):
                    q = e[0]
                    if id(e) not in seen and q[4] > bottom and q[1] < top + 102.0 and q[3] > x - 116 and q[0] < x + 116 and q[5] > z - 116 and q[2] < z + 116:
                        seen.add(id(e))
                        near.append(e)
        face, side = (x, z) if axis == 0 else (z, x)
        if falls(near, axis, sign, face, side, top, bottom, BODY_WIDE, (0,)) or falls(near, axis, sign, face, side, top, bottom, BODY_WIDE, range(-40, 41, 8)):
            continue
        for half in (20.0, 16.0):
            if falls(near, axis, sign, face, side, top, bottom, half, range(-40, 41, 8)):
                narrow[a, b] = half, 1
                break
        else:
            if shut is not None and not falls(near, axis, sign, face, side, top, bottom, 14.0, range(-40, 41, 8)) and \
                    any(falls(near, axis, sign, face, side, top, bottom, h, range(-40, 41, 8)) for h in (10.0, 6.0)):
                shut.append((a, b, p))
    return narrow


def shut_drops(edges, shut):
    """FIX dropslit: the edges without the drops 'shut', as long as another way leads from their top to their landing."""
    out = {id(e) for e in edges if e[3] == "drop" and any(e[0] == a and e[1] == b and e[2] is p for a, b, p in shut)}
    go = collections.defaultdict(list)
    for e in edges:
        if id(e) not in out:
            go[e[0]].append(e[1])
            if e[3] in ("walk", "ladder"):
                go[e[1]].append(e[0])
    for e in [e for e in edges if id(e) in out]:
        got, stack = {e[0]}, [e[0]]
        while stack and e[1] not in got:
            for m in go[stack.pop()]:
                if m not in got:
                    got.add(m)
                    stack.append(m)
        if e[1] not in got:
            out.discard(id(e))
            go[e[0]].append(e[1])
    return [e for e in edges if id(e) not in out]


def alien_starts(starts, start_nodes, nodes, edges, rooms, badspawns, least=64):
    """FIX alienstart: the start points an Alien (48 wide) only leaves by links too narrow for it, while the others walk or
    climb out (UMP3 dm_bw.salvage -1027 284 -746: a room with a window 45 wide and a ladder; its Aliens stood in the
    window). As long as half of the Aliens' starts stay."""
    tight = {pair for pair in rooms[2]} | {(b, a) for a, b in rooms[2]} | set(rooms[4])
    wide, every = collections.defaultdict(list), collections.defaultdict(list)
    for a, b, p, kind in edges:
        if kind in ("ladder", "spring") or kind in LOW_KINDS:
            continue
        for x, y in ((a, b), (b, a)) if kind not in ("drop", "hdrop", "jump", "climb", "climbdown", "teleport", "swimdrop", "swimout") else ((a, b),):
            every[x].append(y)
            if not ((x, y) in tight and kind in ("walk", "drop", "climb", "climbdown")):
                wide[x].append(y)

    def reach(g, n):
        got, stack = {n}, [n]
        while stack and len(got) < least:
            for m in g[stack.pop()]:
                if m not in got:
                    got.add(m)
                    stack.append(m)
        return len(got)

    gone = {tuple(b[:3]) for b in badspawns if b[3] in ("all", "aliens")}
    good = [(s, n) for s, n in zip(starts, start_nodes) if n is not None and tuple(s[:3]) not in gone]
    out = [(s, n) for s, n in good if reach(wide, n) < least <= reach(every, n)]
    return [s for s, _ in out] if len(out) * 2 <= len(good) else []


def room_lines(rooms):
    return ([f"nw {i} {x:.1f} {z:.1f}" for i, (x, z) in sorted(rooms[0].items())] +
            [f"pw {a} {b} {x:.1f} {z:.1f}" for (a, b), (x, z) in sorted(rooms[1].items())] +
            [f"we {a} {b} {w:.1f}" for (a, b), w in sorted(rooms[2].items())] +
            [f"cw {a} {b} {x:.1f} {z:.1f}" for (a, b), (x, z) in sorted(rooms[3].items())] +
            [f"wc {a} {b} {w:.1f} {down}" for (a, b), (w, down) in sorted(rooms[4].items())])


def brush_parts(obj_path, names, gap=64.0):
    """name (lower case) -> boxes (min, max) of the parts of each brush model that lie more than gap apart: one switch may
    have two buttons in two towers (9thcmd_evac_the_rock)"""
    want, verts, group, faces = {n.lower() for n in names}, [], None, collections.defaultdict(list)
    with open(obj_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("v "):
                verts.append(line)
            elif line.startswith(("g ", "o ")):
                name = line[2:].strip()
                group = name.split("_", 1)[-1].lower() if name.split("_", 1)[0] in ("brush", "door") else None
            elif line.startswith("f ") and group in want:
                pts = [tuple(float(c) for c in verts[int(w.split("/")[0]) - 1].split()[1:4]) for w in line.split()[1:]]
                faces[group].append(([min(c) for c in zip(*pts)], [max(c) for c in zip(*pts)]))
    out = {}
    for n, todo in faces.items():
        parts = []
        for lo, hi in todo:
            apart = []
            for a, b in parts:
                if all(a[i] - gap <= hi[i] and b[i] + gap >= lo[i] for i in range(3)):
                    lo, hi = [min(c) for c in zip(lo, a)], [max(c) for c in zip(hi, b)]
                else:
                    apart.append((a, b))
            parts = apart + [(lo, hi)]
        out[n] = sorted(parts)
    return out


def task_lines(info, obj_path):
    """'task <kind> <how>\\t<object>[\\t<until>]' in order, each with its boxes ('tb', brushes only: min, max), 'taskgoal\\t<door>',
    'wheel\\t<button>\\t<code brushes>\\t<digit brushes>'; older loaders skip them all"""
    if not info.tasks:
        return []
    parts = brush_parts(obj_path, [t[1] for t in info.tasks])
    out = []
    for kind, name, how, until in info.tasks:
        out.append(f"task {kind} {how}\t{name}" + (f"\t{until}" if until else ""))
        out += ["tb " + " ".join(f"{c:.1f}" for c in (*lo, *hi)) for lo, hi in parts.get(name.lower(), ())]
    return out + [f"taskgoal\t{g}" for g in info.task_goals] + ["wheel\t" + "\t".join(w) for w in info.wheels]


def race_groups(info, badspawns):
    """Team games: the races with the same start points, [(letters, [(start, usable)])]."""
    out = {}
    who = {tuple(b[:3]): b[3] for b in badspawns}
    shut = {"M": ("all", "walkers", "humans"), "C": ("all", "walkers", "humans"), "P": ("all", "walkers"), "A": ("all", "aliens")}
    for c, _ in RACES:
        mine = tuple(i for i, r in enumerate(info.races) if c in r)
        ok = tuple(who.get(tuple(info.starts[i])) not in shut[c] for i in mine)
        if mine:
            out.setdefault((mine, ok), []).append(c)
    return [("".join(cs), [(info.starts[i], k) for i, k in zip(mine, ok)]) for (mine, ok), cs in out.items()]


def race_places(groups, nodes, edges, home, keep_off):
    """Bot spawn places for the races whose start points are cut off (none usable, or under a third and fewer than four):
    in the main area ('home'), nearest to their own start points among the places far enough from where the other teams
    appear. -> [(x, y, z, letters)]"""
    near = collections.defaultdict(list)
    for a, b, _, kind in edges:
        if kind == "walk" and a in home and b in home and a not in keep_off and b not in keep_off:
            d = math.dist(nodes[a][:3], nodes[b][:3])
            near[a].append((b, d))
            near[b].append((a, d))
    pool = sorted(near)
    if not pool:
        return []
    size = math.dist(*[[f(nodes[n][i] for n in pool) for i in range(3)] for f in (min, max)])
    taken = {cs: [s for s, ok in g if ok] for cs, g in groups}
    out = []
    for cs, g in sorted(groups, key=lambda t: (-len(t[1]), t[0])):
        fit = len(taken[cs])
        if fit >= 4 or fit * 3 >= len(g):
            continue
        own = [s for s, _ in g]
        dist = {n: min(math.dist(nodes[n][:3], s) for s in own) for n in pool}
        others = [p for o, ps in taken.items() if o != cs for p in ps]
        apart = {n: min((math.dist(nodes[n][:3], p) for p in others), default=1e9) for n in pool}
        sep = min(2500.0, 0.4 * size)
        while True:
            here = [n for n in pool if apart[n] >= sep]
            if here or sep < 100.0:
                break
            sep *= 0.7
        for start in sorted(here or pool, key=lambda n: dist[n])[:200:20]:
            # the places round it, by the way one walks
            way, heap = {start: 0.0}, [(0.0, start)]
            got = []
            while heap and len(got) < 10:
                d, k = heapq.heappop(heap)
                if d > way[k] or d > 1000.0:
                    continue
                if all(math.dist(nodes[k][:3], nodes[m][:3]) >= 144.0 for m in got):
                    got.append(k)
                for m, c in near[k]:
                    if d + c < way.get(m, 1e18):
                        way[m] = d + c
                        heapq.heappush(heap, (d + c, m))
            if len(got) >= 5:
                break
        taken[cs] = taken[cs] + [nodes[n][:3] for n in got]
        out += [(*nodes[n][:3], cs) for n in got]
        print(f"start points of {cs}: {fit} of {len(g)} usable, {len(got)} places in the main area instead, {dist[got[0]]:.0f} from their "
              f"own, {min((math.dist(nodes[n][:3], p) for n in got for p in others), default=0):.0f} from the other teams'")
    return out


def write_nav(path, mapname, P, nodes, edges, badspawns=(), use_doors=(), heads=None, touch=(), press=(), spawnpts=(),
              swim_nodes=None, lifts=(), liftspawns=(), ladder_doors=None, touch_doors=(), gates=(), rooms=None, tasks=(), low_nodes=None, home=None, acid=()):
    with open(path, "w", encoding="cp1252", newline="\n") as f:
        f.write("AVP2NAV 1\n")
        f.write(f"map {mapname}\n")
        f.write("params " + " ".join(f"{k}={v}" for k, v in P.items()) + "\n")
        first = min(low_nodes) if low_nodes else len(nodes)   # the low waypoints are the last ones, on 'ln' lines
        f.write(f"nodes {first}\n")
        for i, (x, y, z) in enumerate(nodes[:first]):
            f.write(f"n {i} {x:.1f} {y:.1f} {z:.1f}\n")
        f.write(f"edges {sum(1 for e in edges if not own_line(e[2], e[3]))}\n")
        def e_line(a, b, p, kind):
            px, py, pz = p
            extra = ""
            if isinstance(p, LadderPortal):
                # foot stand point, top stand point (floor positions)
                extra = " " + " ".join(f"{c:.1f}" for c in (*p.foot, *p.top))
            elif isinstance(p, ClimbPortal):
                # floor point in front of the wall, point on the ledge, wall normal (x, z)
                extra = " " + " ".join(f"{c:.2f}" if i >= 6 else f"{c:.1f}"
                                       for i, c in enumerate((*p.foot, *p.top, *p.normal)))
            return f"e {a} {b} {px:.1f} {py:.1f} {pz:.1f} {kind}{extra}\n"

        def sj_line(a, b, p):
            return (f"sj {a} {b} " + " ".join(f"{c:.2f}" if i >= 6 else f"{c:.1f}"
                                               for i, c in enumerate((*p.foot, *p.top, *p.normal))) + "\n")

        def hd_line(a, b, p):
            # + the landing past the edge (builds before 2026-12-20 read the first five fields only)
            land = getattr(p, "land", None)
            tail = f" {land[0]:.1f} {land[1]:.1f} {land[2]:.1f}" if land else ""
            return f"hd {a} {b} {p[0]:.1f} {p[1]:.1f} {p[2]:.1f}{tail}\n"
        for a, b, p, kind in edges:
            if own_line(p, kind):
                continue
            f.write(e_line(a, b, p, kind))
        # spring jumps (Predators): 'sj <a> <b> <floor point at the wall> <point on the ledge> <wall normal x z>',
        # on their own lines: a loader that does not know them skips them (an unknown 'e' kind reads as a walk)
        for a, b, p, kind in edges:
            if kind == "spring" and not getattr(p, "hole", None):
                f.write(sj_line(a, b, p))
        # high drops (Predators, Aliens): 'hd <a> <b> <portal: the border point on the upper floor>', own lines too
        for a, b, p, kind in edges:
            if kind == "hdrop" and not getattr(p, "hole", None) and not getattr(p, "brk", None):
                f.write(hd_line(a, b, p))
        # links through a hatch's hole (a drop, a jump, a wall climb: the hatch opens as a bot comes to it):
        # 'hx <door>\t<the link's line as above>'
        for a, b, p, kind in edges:
            if getattr(p, "hole", None) and kind != "teleport" and kind not in SWIM_LINES:
                f.write(f"hx {p.hole}\t" + (sj_line(a, b, p) if kind == "spring" else hd_line(a, b, p) if kind == "hdrop"
                                            else e_line(a, b, p, kind)))
        # a walk over a hatch while it is shut (a loader that does not know it has no link there): 'hl <door>\t<the link's line>'
        for a, b, p, kind in edges:
            if getattr(p, "lid", None):
                f.write(f"hl {p.lid}\t" + e_line(a, b, p, kind))
        # up or down a shaft between two openings over one another, along a wall across from them: 'sc <height of the wall point beside
        # the lower one>\t<the link's line>' (a loader that does not know it has no link there)
        for a, b, p, kind in edges:
            if getattr(p, "low", None) is not None:
                f.write(f"sc {p.low:.1f}\t" + e_line(a, b, p, kind))
        # links through something players break (it is gone for the rest of the map once broken): the bot at the link breaks
        # it first. 'bx <all | aliens: only their Tear breaks it | open: no way before it is gone>\t<name>[\t<name>...]\t<the link's line as above>'
        for a, b, p, kind in edges:
            if getattr(p, "brk", None) and kind not in LOW_KINDS:
                f.write("bx " + ("open" if p.after else "aliens" if p.tear else "all") + "\t" + "\t".join(p.brk) + "\t" +
                        (hd_line(a, b, p) if kind == "hdrop" else e_line(a, b, p, kind)))
        # ladder links through a hatch (the bot opens it from the ladder and waits) or found by the wider rules:
        # 'lx <a> <b> <climb point> <foot stand point> <top stand point> <side 0|1> <door name or ->', then for a
        # hatch opened by a switch 'lxpress <switch>\t<door>'
        named = set()
        # a ladder that ends high over the floor: 'ld <a: top> <b: foot> <climb point> <foot point> <top stand point>', one way
        for a, b, p, kind in edges:
            if kind == "drop" and getattr(p, "side", 0) == 3:
                f.write(f"ld {a} {b} " + " ".join(f"{c:.1f}" for c in (*p, *p.foot, *p.top)) + "\n")
        for a, b, p, kind in edges:
            if kind == "ladder" and own_line(p, kind) and not getattr(p, "hole", None) and not getattr(p, "brk", None):
                f.write(f"lx {a} {b} " + " ".join(f"{c:.1f}" for c in (*p, *p.foot, *p.top)) +
                        f" {int(getattr(p, 'side', False))} {getattr(p, 'door', None) or '-'}\n")
                named.add(getattr(p, "door", None))
            named.add(getattr(p, "hole", None))
        for name in sorted(n for n in named if n):
            for button in (ladder_doors or {}).get(name, (None, None, None, ()))[3]:
                f.write(f"lxpress {button}\t{name}\n")
        # swimming: 'sn <waypoint> <surface y> <air: 1 = open above the surface> <bed y>' = a waypoint in water deeper
        # than 'wade' (its y: where a swimmer's feet are, 'wade' under the surface or lower under a ceiling);
        # 'sw <a> <b> <portal> swim|swimdrop|swimout': every link at such a waypoint, on its own lines (a loader that
        # does not know them skips them, and the swim waypoints stay unlinked). swim: both ways; swimdrop: a -> b,
        # a fall into the water; swimout: a -> b, from the water up onto a floor above the swimmer's feet.
        for i, (surf, air, bed) in sorted((swim_nodes or {}).items()):
            f.write(f"sn {i} {surf:.1f} {air} {bed:.1f}\n")
        for a, b, p, kind in edges:
            if kind in SWIM_LINES:
                f.write(f"sw {a} {b} {p[0]:.1f} {p[1]:.1f} {p[2]:.1f} {kind}\n")
        # low passages (vents, ducts, low doors), gone through crouched: 'ln <waypoint> <x> <y> <z> <clear height>' = more
        # waypoints, numbered on from the last 'n' line; 'lw <a> <b> <portal> <clear height> low|lowdrop|lowjump': their
        # links (both ways, a drop a -> b, a jump a -> b). Older loaders skip both and have the graph without them.
        for i in sorted(low_nodes or ()):
            f.write(f"ln {i} {nodes[i][0]:.1f} {nodes[i][1]:.1f} {nodes[i][2]:.1f} {low_nodes[i]:.0f}\n")
        for a, b, p, kind in edges:
            if kind in LOW_KINDS:   # (through something players break: after its 'bx <who>\t<names>\t')
                f.write(("bx " + ("aliens" if p.tear else "all") + "\t" + "\t".join(p.brk) + "\t" if getattr(p, "brk", None) else "") +
                        f"lw {a} {b} {p[0]:.1f} {p[1]:.1f} {p[2]:.1f} {p.head:.0f} {kind}\n")
        # where bots appear when no start point is usable
        # (with letters after them, M A P C: for these races only, whose own start points are cut off, beside those: race_places)
        for p in spawnpts:
            f.write(f"spawnpt {p[0]:.1f} {p[1]:.1f} {p[2]:.1f}" + (f" {p[3]}" if len(p) > 3 else "") + "\n")
        # 'playarea <waypoint>': one of the main area. Bots of a large start area with a way out only leave by it (written
        # where main()'s second look found that way out; older loaders skip it)
        if home is not None:
            f.write(f"playarea {home}\n")
        # teleporters: 'tp <a> <b> <trigger's place on the floor> <where it sends>'
        for a, b, p, kind in edges:
            if kind == "teleport":
                f.write(f"tp {a} {b} " + " ".join(f"{c:.1f}" for c in (*p, *p.land)) + "\n")
        # triggers bots set off by walking into them, as players; switches they press at a door: 'press <switch>\t<door>'
        for name in sorted(set(touch)):
            f.write(f"touch {name}\n")
        for button, door in press:
            f.write(f"press {button}\t{door}\n")
        # the doors those triggers open: 'touchdoor <trigger>\t<door>'
        for trig, door in sorted(set(touch_doors)):
            f.write(f"touchdoor {trig}\t{door}\n")
        # lifts, for bots.cfg 'lifts' (older loaders skip the lines): 'lift <n> <middle x, floor at rest, middle z> <floor
        # after its travel> <x0 z0 x1 z1> <use|touch|switch>\t<door>', 'la <n> <0 at rest | 1> <waypoint> <floor point beside
        # the platform> <i|o|io: on, off>', 'lb <n>\t<switch>'
        for x, y, z in liftspawns:
            f.write(f"liftspawn {x:.1f} {y:.1f} {z:.1f}\n")
        num = 0
        for i, (name, how, c, y1, lo, hi, buttons) in enumerate(lifts):
            ends = sorted({e for a, b, p, kind in edges if kind in ("lift", "lift1") and p.lift == i
                           for e in ((p.a[0], a, *p.a[1:]), (p.b[0], b, *p.b[1:]))})
            if {e[0] for e in ends} != {0, 1}:
                continue
            f.write(f"lift {num} {c[0]:.1f} {c[1]:.1f} {c[2]:.1f} {y1:.1f} {lo[0]:.1f} {lo[2]:.1f} {hi[0]:.1f} {hi[2]:.1f} {how}\t{name}\n")
            for level, n, q, ways in ends:
                f.write(f"la {num} {level} {n} {q[0]:.1f} {q[1]:.1f} {q[2]:.1f} {ways}\n")
            for b in dict.fromkeys(buttons):
                f.write(f"lb {num}\t{b}\n")
            num += 1
        # lift cabins, one line per way: 'lf <a> <b> <C|O: the door's state with the cabin at a> <switch in reach of a>
        # <floor point at a> <in the cabin> <floor point at b> <cabin floor above the door's bottom> <switch>\t<door>'
        for a, b, p, kind in edges:
            if kind == "cabin":
                f.write(f"lf {a} {b} {p.state} {int(p.call)} " + " ".join(f"{c:.1f}" for c in (*p.foot, *p, *p.top, p.off)) +
                        f" {p.button}\t{p.door}\n")
        for door, button, unlocker in gates:   # Evac: what the defenders must work to get into the zone
            f.write(f"gate {door}\t{button}" + (f"\t{unlocker}" if unlocker else "") + "\n")
        for line in tasks:   # Evac: a way in that opens in several steps (task_lines)
            f.write(line + "\n")
        # doors the graph goes through: bots press Use on these (and only these) as they reach them
        for name in use_doors:
            f.write(f"usedoor {name}\n")
        # start points bots should not spawn at: 'humans' (Marines, Corporates; Predators leave by a high drop),
        # 'walkers' (humans and Predators), 'aliens' or 'all'. Builds before 2026-12-24 read 'humans' as 'all'
        for x, y, z, who in badspawns:
            f.write(f"badspawn {x:.1f} {y:.1f} {z:.1f} {who}\n")
        # headroom under HEADROOM_NOTE, where the graph's agent fits but a taller bot may not (the Predalien is 140
        # tall): 'hn <waypoint> <headroom>', 'he <a> <b> <headroom>' (at the link's portal, the link a -> b)
        if heads:
            node_h, edge_h = heads
            for i, h in sorted(node_h.items()):
                f.write(f"hn {i} {h:.0f}\n")
            for (a, b), h in sorted(edge_h.items()):
                f.write(f"he {a} {b} {h:.0f}\n")
        # room for the bodies (body_room): 'nw <waypoint> <x> <z>' and 'pw <a> <b> <x> <z>' move a waypoint or a walk
        # link's portal off a corner, 'we <a> <b> <half-width>' is a walk link narrower than an adult Alien
        if rooms:
            f.writelines(line + "\n" for line in room_lines(rooms))
        # the ways out of a liquid that hurts (acid_ways), the last lines: older loaders skip them
        f.writelines(line + "\n" for line in acid)


def render(path, P, bounds, spans_all, spans, comp, main_comp, nodes, edges, starts, start_hits, tris=None):
    from PIL import Image, ImageDraw
    ox, oz, w, h = bounds
    cs = P["cs"]
    scale = 1024.0 / max(w, h)
    img = Image.new("RGB", (int(w * scale) + 1, int(h * scale) + 1), (18, 18, 22))
    d = ImageDraw.Draw(img)
    ys = [v[0] for v in spans_all.values()] or [0.0]
    ymin, ymax = min(ys), max(ys)

    def px(x, z):
        return ((x - ox) / cs * scale, (z - oz) / cs * scale)

    # walls/geometry footprint in dark grey
    if tris:
        for t in tris:
            if tri_normal_y(*t) < 0.3:
                d.polygon([px(v[0], v[2]) for v in t], outline=(55, 55, 60))
    # all walkable spans (before erosion) dim, kept spans coloured by height; red = not main component
    for (ix, iz, k), (fy, _) in sorted(spans_all.items(), key=lambda kv: kv[1][0]):
        x0, z0 = ix * scale, iz * scale
        if (ix, iz, k) in spans:
            t = (fy - ymin) / ((ymax - ymin) or 1)
            col = (int(40 + 60 * t), int(110 + 140 * t), int(60 + 60 * t)) if comp.get((ix, iz, k)) == main_comp else (200, 60, 60)
        else:
            col = (45, 45, 70)
        d.rectangle([x0, z0, x0 + scale, z0 + scale], fill=col)
    for a, b, (pxw, _, pzw), kind in edges:
        ax, az = px(nodes[a][0], nodes[a][2])
        bx, bz = px(nodes[b][0], nodes[b][2])
        mx, mz = px(pxw, pzw)
        col = {"walk": (240, 200, 60), "drop": (255, 120, 220), "ladder": (60, 230, 255), "jump": (255, 60, 60),
               "climb": (120, 255, 120), "climbdown": (120, 255, 120), "teleport": (255, 0, 255),
               "spring": (255, 160, 0), "hdrop": (170, 60, 255), "swim": (60, 140, 255), "swimdrop": (160, 120, 255),
               "swimout": (0, 255, 200)}.get(kind, (255, 255, 255))
        d.line([ax, az, mx, mz, bx, bz], fill=col, width=3 if kind in ("ladder", "spring") else 1)
    for x, _, z in nodes:
        cx, cz = px(x, z)
        d.ellipse([cx - 2, cz - 2, cx + 2, cz + 2], fill=(255, 255, 255))
    for s, hit in zip(starts, start_hits):
        cx, cz = px(s[0], s[2])
        col = (60, 160, 255) if hit else (255, 0, 0)
        d.rectangle([cx - 5, cz - 5, cx + 5, cz + 5], outline=col, width=2)
    # scale bar: 512 units
    bar = 512 / cs * scale
    d.line([10, img.height - 12, 10 + bar, img.height - 12], fill=(255, 255, 255), width=3)
    d.text((14 + bar, img.height - 20), "512 u", fill=(255, 255, 255))
    img.save(path)


# ---------------------------------------------------------------- main

ACID_MAX = 100.0       # a liquid that takes more health a second is no place to swim out of (my choice)
ACID_FAR = 3000.0      # farther than that from every way out nobody gets out alive (my choice)
SWIM_CURRENT = 100.0   # a water volume with a stronger current than this is not swum in (my choice, see MapInfo)


def prop(o, name, default=None):
    props = o.get("properties") or []
    if isinstance(props, dict):
        return props.get(name, default)
    for p in props:
        if p.get("name") == name:
            return p.get("value")
    return default


class MapInfo:
    """What navbuild needs from dump_world.py's <map>.objects.json."""

    def find_knobs(self, objs, wms):
        """Buttons and levers that are Doors for the game (not Switches): small, with the Use key, and something to set off
        as they open (UMP3 tdm_hellsgate's HellsGateSwitch0: Door -> Trigger -> lever -> gate). -> names, lower case"""
        size = {w["name"].lower(): max(w["bbox_max"][i] - w["bbox_min"][i] for i in range(3)) for w in wms
                if w.get("kind") == "door" and w.get("name")}
        return {o["name"].lower() for o in objs if o.get("name") and size.get(o["name"].lower(), 1e9) <= 64 and
                o.get("class") in ("Door", "HingedDoor", "RotatingDoor") and prop(o, "ActivateTrigger") and
                re.search(r"msg\s", " ".join(str(prop(o, c) or "") for c in ("OpeningCommand", "OpenedCommand")), re.I)}

    def find_openers(self, objs):
        """Doors players open without the Use key: 'touch' triggers they walk into and switches they press.

        trig_doors: door name -> [trigger name, ...]; switch_doors: door name -> [(switch name, position), ...]"""
        def opened(target, msg):
            if target and str(msg or "").split(" ")[0].strip("();").lower() in ("trigger", "activate"):
                return [t.strip().lower() for t in str(target).split(";") if t.strip()]
            return []

        relays = {}
        for o in objs if FIX["relay"] else ():
            key = (o.get("name") or "").lower()
            if o.get("class") == "Trigger" and key and not prop(o, "Locked"):
                relays.setdefault(key, []).extend(
                    k for i in range(1, 11) for k in opened(prop(o, f"TargetName{i}"), prop(o, f"MessageName{i}")) +
                    [t.lower() for t, v in re.findall(r"msg\s+(\S+)\s+\(?\s*(\w+)", str(prop(o, f"MessageName{i}") or ""), re.I)
                     if v.lower() in ("trigger", "activate")])
            elif "door" in (o.get("class") or "").lower() and key and prop(o, "DoorLink"):
                relays.setdefault(key, []).append(str(prop(o, "DoorLink")).strip().lower())
            if FIX["button"] and "door" in (o.get("class") or "").lower() and key:   # what a door sets off as it opens
                relays.setdefault(key, []).extend(
                    t.lower() for c in ("OpeningCommand", "OpenedCommand")
                    for t, v in re.findall(r"msg\s+(\S+)\s+\(?\s*(\w+)", str(prop(o, c) or ""), re.I) if v.lower() in ("trigger", "activate"))
        for o in objs:
            cls, name = o.get("class"), o.get("name") or ""
            if name.lower() in self.knobs and not prop(o, "Locked"):
                cls = "Switch"
            if cls not in ("Trigger", "Switch") or not name or prop(o, "Locked"):
                continue
            sent = []   # (target, message)
            if cls == "Trigger":
                if not prop(o, "PlayerTriggerable"):
                    continue
                for i in range(1, 11):
                    sent.append((prop(o, f"TargetName{i}"), prop(o, f"MessageName{i}")))
                if FIX["touchmsg"] and prop(o, "TriggerTouch"):
                    # what it sends to whoever touches it; a command in there ("msg Door14 trigger") goes to its own target
                    # (UMP3 dm_onestepcloser: every hatch and door)
                    sent += [("", m.strip()) for m in str(prop(o, "MessageTouch") or "").split(";") if m.strip().lower().startswith("msg ")]
            else:
                sent.append((prop(o, "OnTriggerTarget"), prop(o, "OnTriggerMessage")))
                # a switch is a Door: it also triggers the door its DoorLink names (dm_avppiramid's gate)
                sent.append((prop(o, "DoorLink"), "trigger"))
                # ... and runs its commands as it opens (UMP3 dm_base-13f: "msg Door17 TRIGGER; msg Door18 TRIGGER;")
                if FIX["swcmd"] or name.lower() in self.knobs:
                    sent += [("", prop(o, c)) for c in ("OpeningCommand", "OpenedCommand")]
            for target, msg in list(sent):
                # "msg <target> <message>;..." and "msg <target> (<message>)" name their own targets
                for t, m in re.findall(r"msg\s+(\S+)\s+\(?\s*(\w+)", str(msg or ""), re.I):
                    sent.append((t, m))
            pos = o.get("pos") or prop(o, "Pos")
            # what the message sets off, through the triggers it passes by (switch -> Trigger -> door: UMP3 dm_overwatch,
            # DM_ALLEY) and to the other leaf of a double door (DoorLink)
            todo, seen = [k for t, m in sent for k in opened(t, m)], set()
            while todo:
                key = todo.pop()
                if key in seen:
                    continue
                seen.add(key)
                todo += relays.get(key, ())
                if cls == "Trigger":
                    self.trig_doors.setdefault(key, []).append(name)
                else:
                    self.switch_doors.setdefault(key, []).append((name, tuple(float(c) for c in pos[:3])))
        # double doors: a leaf opens the one it is linked to (DoorLink), whichever of them the switch or trigger names
        for o in objs:
            a, b = str(o.get("name") or "").lower(), str(prop(o, "DoorLink") or "").strip().lower()
            if not a or not b or "Door" not in (o.get("class") or ""):
                continue
            for table in (self.trig_doors, self.switch_doors):
                if a in table and b not in table:
                    table[b] = list(table[a])
                elif b in table and a not in table:
                    table[a] = list(table[b])

        for key in [k for k, v in self.trig_doors.items() if NOT_TOUCH & set(v)]:
            self.trig_doors[key] = [t for t in self.trig_doors[key] if t not in NOT_TOUCH]
            if not self.trig_doors[key]:
                del self.trig_doors[key]

    def find_gates(self, objs, wms):
        """Evac: doors that shut the zone off, or movers that carry it, worked by a switch elsewhere on the map
        ('gate' lines: door, switch, and the switch that unlocks it). Doors in the way are opened in the graph."""
        P = {}
        for o in objs:
            if o.get("name"):
                P.setdefault(o["name"].lower(), (o.get("class") or "", {p["name"]: p.get("value") for p in o["properties"]}))
        zones = [n for n, (c, _) in P.items() if c == "EvacZone"]
        if not zones:
            return
        send = collections.defaultdict(list)   # target -> [(sender, first word of the message)]
        for n, (c, p) in P.items():
            out = [(p.get(f"TargetName{i}"), p.get(f"MessageName{i}")) for i in range(1, 11)]
            out += [(p.get("OnTriggerTarget"), p.get("OnTriggerMessage")), (p.get("DoorLink"), "TRIGGER")]
            for k, v in p.items():
                if isinstance(v, str) and "msg" in v.lower() and k not in (
                        "ClosedCommand", "ClosingCommand", "LockedCommand", "DamageTriggerMessage", "DeathTriggerMessage"):
                    out += re.findall(r"msg\s+(\S+)\s+\(?\s*(\w+)", v, re.I)
            for t, m in out:
                for x in str(t or "").split(";"):
                    if x.strip():
                        send[x.strip().lower()].append((n, (str(m or "").split() or [""])[0].strip("();").lower()))

        def workers(target, words, depth=0):
            """the unhidden movers with a Use key that send one of the words, directly or through relay Triggers"""
            for n, m in send[target]:
                c, p = P[n]
                if m not in words or n == target or p.get("StartHidden"):
                    continue
                if p.get("ActivateTrigger") and (c == "Switch" or c.endswith("Door")):
                    yield n, bool(p.get("Locked"))
                elif c == "Trigger" and depth < 3:
                    yield from workers(n, ("trigger", "activate"), depth + 1)

        boxes = {w["name"].lower(): w for w in wms}
        for n, (c, p) in P.items():
            w = boxes.get(n)
            if "Door" not in c or not w or p.get("ActivateTrigger") or float(p.get("MoveDist") or 0) < 40:
                continue
            carried = [a.strip().lower() for a in str(p.get("Attachments") or "").split(";")]
            carries = any(z in carried for z in zones)
            # at the zone, or the evac doors at the end of a hall before it (evac_axp_acid_reflux: 700 units)
            near = 1200 if "evac" in n else 96
            shuts = w["bbox_max"][1] - w["bbox_min"][1] >= 64 and any(
                z in boxes and all(w["bbox_min"][i] <= boxes[z]["bbox_max"][i] + near and
                                   w["bbox_max"][i] >= boxes[z]["bbox_min"][i] - near for i in range(3)) for z in zones)
            if not carries and not shuts:
                continue
            for b, locked in workers(n, ("trigger", "activate", "triggeropen")):
                free = [u for u, l in workers(b, ("unlock",)) if not l] if locked else [""]
                if not free:
                    continue
                name = {k: o["name"] for o in objs if o.get("name") for k in [o["name"].lower()]}
                self.gates.append((name[n], name[b], name.get(free[0], "")))
                print(f"evac gate {name[n]}: switch {name[b]}" + (f", unlocked by {name[free[0]]}" if free[0] else ""))
                if shuts and not carries:
                    self.auto_exclude.append("door_" + w["name"])
                    # the other leaf (same portal)
                    for n2, (c2, p2) in P.items():
                        if (n2 != n and "Door" in c2 and n2 in boxes and (p.get("PortalName") or p2.get("DoorLink"))
                                and (p2.get("PortalName") == p.get("PortalName")
                                     or str(p2.get("DoorLink") or "").lower() == n) and not p2.get("ActivateTrigger")):
                            self.auto_exclude.append("door_" + boxes[n2]["name"])
                break

    def find_breakables(self, wms, objs):
        """Solid brushes and doors players can destroy, upright or a grate in a floor: NeverDestroy off (it is on by default), few hit points, no
        explosion that would hurt whoever strikes it. They never come back (the game removes the object)."""
        taken = {g.lower() for g in self.auto_exclude} | {g.lower() for g in self.lowered} | {"door_" + l[0].lower() for l in self.lifts}
        # what goes with it: the brushes and doors its DeathTrigger removes, straight or through a Trigger (the stock maps' tear
        # doors stand before the real doors and take them along)
        sends, solid = {}, collections.defaultdict(list)
        for o in objs:
            key, out = (o.get("name") or "").lower(), []
            pairs = [(prop(o, f"TargetName{i}"), prop(o, f"MessageName{i}")) for i in range(1, 11)] if o.get("class") == "Trigger" else []
            for target, msg in pairs + [(prop(o, "DeathTriggerTarget"), prop(o, "DeathTriggerMessage"))]:
                if msg:
                    out += [(x.strip().lower(), str(msg)) for x in str(target or "").split(";") if x.strip()]
                    out += [(x.lower(), m) for x, m in re.findall(r"msg\s+(\S+)\s+\(?\s*(hidden\s*1|\w+)", str(msg), re.I)]
            if key and out:
                sends.setdefault(key, []).extend(out)
        for w in wms:
            if w.get("kind") in ("brush", "door") and w.get("blocks") is not False:
                solid[w.get("name", "").lower()].append(w["kind"] + "_" + w["name"])

        def along(name):
            found, todo, seen = set(), [(name.lower(), 0)], set()
            while todo:
                key, depth = todo.pop()
                for x, m in sends.get(key, ()):
                    if re.match(r"\(?\s*(remove|destroy|hidden\s*1)", m, re.I):
                        found.update(solid.get(x, ()))
                    elif depth < 2 and x not in seen and re.match(r"\(?\s*(trigger|activate)", m, re.I):
                        seen.add(x)
                        todo.append((x, depth + 1))
            return sorted(found)
        # a door its death opens (toxic feud's rubble before the blocked door) goes with it too; what stays in the doorway: opens_left
        self.opens_left, self.opens_by = {}, {}   # (opens_by: such a door -> what to break)
        near_by = {w["name"].lower(): (w["bbox_min"], w["bbox_max"]) for w in wms if w.get("name")} if FIX["deathdoor"] else {}
        door_of = {w["name"].lower(): (w, objs[w["object_index"]]) for w in wms if w.get("kind") == "door" and w.get("name") and
                   isinstance(w.get("object_index"), int) and w["object_index"] < len(objs)} if FIX["deathdoor"] else {}

        def opened_by(name):
            out = []
            for x, m in sends.get(name.lower(), ()):
                w, o = door_of.get(x, (None, None))
                if (w and re.match(r"\(?\s*(trigger|activate)", m, re.I) and o.get("class") == "Door" and not prop(o, "Locked")
                        and not prop(o, "ActivateTrigger") and w.get("blocks") is not False
                        and w["bbox_max"][1] - w["bbox_min"][1] >= 64 and "door_" + w["name"] not in out):
                    md, dist = [float(c) for c in (prop(o, "MoveDir") or (0, 0, 0))], float(prop(o, "MoveDist") or 0)
                    n = math.sqrt(sum(c * c for c in md))
                    if not n or dist < 48:
                        continue
                    lo, hi = ([c + md[i] / n * dist for i, c in enumerate(w[k])] for k in ("bbox_min", "bbox_max"))
                    lo, hi = [max(a, b) for a, b in zip(lo, w["bbox_min"])], [min(a, b) for a, b in zip(hi, w["bbox_max"])]
                    me = near_by.get(name.lower())
                    if not me or any(me[0][i] > w["bbox_max"][i] + 128 or me[1][i] < w["bbox_min"][i] - 128 for i in range(3)):
                        continue   # (not beside it: nobody at the door knows)
                    out.append("door_" + w["name"])
                    self.opens_by["door_" + w["name"]] = name
                    if all(h > l for l, h in zip(lo, hi)):
                        self.opens_left["door_" + w["name"]] = (lo, hi)
            return out
        bad = set()
        for w in wms:
            if w.get("kind") not in ("brush", "door") or not isinstance(w.get("object_index"), int) or w["object_index"] >= len(objs):
                continue
            o, group = objs[w["object_index"]], w["kind"] + "_" + w.get("name", "")
            lo, hi = w["bbox_min"], w["bbox_max"]
            hp, tear = float(prop(o, "HitPoints", 100) or 0), o.get("class") == "AlienTearDoor" and not prop(o, "ActivateTrigger")
            good = (o.get("class") in ("TranslucentWorldModel", "RotatingWorldModel", "Door", "RotatingDoor", "HingedDoor", "AlienTearDoor")
                    and prop(o, "NeverDestroy", True) is False and prop(o, "CanDamage", True) is not False
                    and w.get("blocks") is not False and (hp <= (HEAVY_HP if FIX["heavy"] else BREAK_HP) or tear and hp <= TEAR_HP)
                    and not (prop(o, "CreateExplosion") and float(prop(o, "MaxDamage", 200) or 0) > 25)
                    and (hi[1] - lo[1] >= 48 and max(hi[0] - lo[0], hi[2] - lo[2]) >= 32
                         or hi[1] - lo[1] <= FLAT and min(hi[0] - lo[0], hi[2] - lo[2]) >= 64 and max(hi[0] - lo[0], hi[2] - lo[2]) <= 320))
            if not good:
                bad.add(group)   # (several objects of one name are one group of the OBJ: all of them or none)
            elif group.lower() not in taken:
                old = self.breakables.get(group)
                self.breakables[group] = (w["name"], [min(a, b) for a, b in zip(lo, old[1])] if old else lo,
                                          [max(a, b) for a, b in zip(hi, old[2])] if old else hi, int(tear) | (old[3] if old else 0),
                                          [g for g in along(w["name"]) + opened_by(w["name"]) if g != group])
        for g in bad:
            self.breakables.pop(g, None)

    def find_tasks(self, objs, wms, code=""):
        """Evac: a way to the zone that opens in several steps (hack a panel, cut locks with the blowtorch, open a crate, walk
        into a trigger, press a switch of several buttons, enter a code), worked out backwards from the door that shuts the
        zone or carries it. Only where no single switch does it (find_gates). -> self.tasks: (kind, object, how, until),
        self.task_goals: the doors. code: --code."""
        P, names = {}, {}
        for o in objs:
            if o.get("name"):
                P.setdefault(o["name"].lower(), (o.get("class") or "", {p["name"]: p.get("value") for p in o["properties"]}))
                names.setdefault(o["name"].lower(), o["name"])
        zones = [n for n, (c, _) in P.items() if c == "EvacZone"]
        if not zones or self.gates:
            return
        boxes = {w["name"].lower(): w for w in wms}
        if code:
            # the pad that shows a code, the handle, buttons, code brushes, digit brushes ({i} place, {d} digit, {w} its word)
            pad, handle, button, shown, dial, places, digits = code.split(",")
            words = ("zero one two three four five six seven eight nine").split()
            for i in range(1, int(places) + 1):
                form = lambda f: "|".join(f.format(i=i, d=d, w=words[d]) for d in range(1, int(digits) + 1))
                self.wheels.append((button.format(i=i), form(shown), form(dial)))
        send = collections.defaultdict(list)   # target -> [(sender, what it does to it: open, unlock, show)]
        def add(t, n, m):
            w = str(m or "").replace("(", " ").replace(")", " ").replace(";", " ").lower().split()
            what = {"trigger": "open", "activate": "open", "triggeropen": "open", "unlock": "unlock"}.get(w[0]) if w else None
            if len(w) > 1 and (w[0] == "hidden" and w[1] in ("0", "false") or w[0] == "visible" and w[1] in ("1", "true")):
                what = "show"
            t = t.strip().lower()
            if not what or not t:
                return
            send[t].append((n, what))
            if P.get(t, ("",))[0] == "Group":
                for k, v in P[t][1].items():
                    if k.startswith("Object") and isinstance(v, str) and v:
                        send[v.strip().lower()].append((n, what))
        for n, (c, p) in P.items():
            out = [(p.get(f"TargetName{i}"), p.get(f"MessageName{i}")) for i in range(1, 11)]
            out += [(p.get("OnTriggerTarget"), p.get("OnTriggerMessage")), (p.get("DoorLink"), "TRIGGER")]
            if c.startswith("Hackable") and p.get("MainTarget"):
                out += [(p["MainTarget"], "unlock")] + ([(p["MainTarget"], "trigger")] if p.get("TriggerWhenUnlocked") else [])
            for t, m in out:
                for x in str(t or "").split(";"):
                    add(x, n, m)
            for k, v in p.items():
                if isinstance(v, str) and "msg" in v.lower() and k not in (
                        "ClosedCommand", "ClosingCommand", "LockedCommand", "DamageTriggerMessage", "DeathTriggerMessage",
                        "OffTriggerMessage", "OffTriggerTarget", "MPStartCommand"):
                    for t, m in re.findall(r"msg\s+(\S+)\s+(\(?\s*\w+(?:\s+\w+)?)", v, re.I):
                        add(t, n, m)

        def chain(target, what, until, how, seen=()):
            """the shortest list of steps that opens, unlocks or shows the target, None = players cannot"""
            best = None
            for n, w in send[target]:
                if w != what or n == target or n in seen or len(seen) > 8:
                    continue
                c, p = P[n]
                kind = None
                if c == "TorchableLock":
                    kind = "cut" if p.get("StartAsBolt") else None
                elif c in ("HackableLock", "HackableWorldmodel"):
                    kind = "hack"
                elif c == "AmmoBox":
                    kind = "box"
                elif p.get("ActivateTrigger") and (c == "Switch" or c.endswith("Door")):
                    kind = "press"
                elif c == "Trigger" and p.get("PlayerTriggerable"):
                    kind = "touch"
                steps = []
                if kind:
                    steps = [(kind, n, "-", "") if kind in ("cut", "hack") else (kind, n, how, until)]
                elif c == "Trigger":
                    steps = chain(n, "open", until, how, seen + (target,))
                    if steps is None:
                        continue
                else:
                    continue
                pre = []
                if p.get("StartHidden") and kind:
                    pre = chain(n, "show", n, "s", seen + (target,))
                if pre is not None and p.get("Locked") and kind not in ("cut", "hack"):
                    more = chain(n, "unlock", n, "u", seen + (target,))
                    pre = None if more is None else pre + more
                if pre is None:
                    continue
                full = list(dict.fromkeys(pre + steps))
                if best is None or len(full) < len(best):
                    best = full
            return best

        steps, goals, shuts_it = [], [], []
        if code:
            steps += [("pad", pad.lower(), "-", ""), ("code", handle.lower(), "-", "")]
        found = None
        for n, (c, p) in P.items():
            w = boxes.get(n)
            use = bool(p.get("ActivateTrigger"))
            if "Door" not in c or not w or p.get("StartOpen") or (use and not p.get("Locked")) or float(p.get("MoveDist") or 0) < 40:
                continue
            carried = [a.strip().lower() for a in str(p.get("Attachments") or "").split(";")]
            carries = any(z in carried for z in zones)
            size = [w["bbox_max"][i] - w["bbox_min"][i] for i in range(3)]
            shuts = (size[1] >= 64 or size[0] >= 40 and size[2] >= 40) and any(   # upright, or a hatch
                z in boxes and all(w["bbox_min"][i] <= boxes[z]["bbox_max"][i] + 256 and
                                   w["bbox_max"][i] >= boxes[z]["bbox_min"][i] - 256 for i in range(3)) for z in zones)
            if not carries and not shuts:
                continue
            if code:
                got = [] if any(m == handle.lower() for m, _ in send[n]) else None
            elif use:
                got = chain(n, "unlock", n, "u")
                got = None if got is None else got + [("press", n, "o", n)]
            else:
                got = chain(n, "open", n, "o")
            if got is None or found is not None and [x[:2] for x in got] != [x[:2] for x in found]:
                continue   # (one way in: the doors the same steps open)
            found = got if found is None else found
            goals.append(n)
            if not carries:
                shuts_it.append("door_" + names[n])
        if found is None:
            return
        steps = list(dict.fromkeys(steps + found))
        if not code and all(k == "press" for k, *_ in steps) and len(steps) > 1:
            return   # switches only, in a row: not these steps' business
        self.tasks = [(k, names[n], how, names.get(u, "")) for k, n, how, u in steps]
        self.task_goals = [names[n] for n in goals]
        self.auto_exclude += shuts_it
        for k, n, how, u in self.tasks:
            print(f"evac task: {k} {n}" + (f" until {u} is " + {"o": "open", "u": "unlocked", "s": "shown"}[how] if u else ""))
        print("evac tasks open", ", ".join(self.task_goals))

    @staticmethod
    def parked_door(p, key, framed):
        """A sliding door ('Door') that travels 0 units, does nothing else when it opens and that no key framer carries."""
        return (p["class"] == "Door" and abs(float(p.get("MoveDist") or 0)) < 8 and key not in framed and not p.get("IsKeyframed")
                and not any(abs(float(c)) > 1 for c in (p.get("RotationAngles") or (0, 0, 0)))
                and not any(re.search(r"msg", str(p.get(k) or ""), re.I) for k in ("OpeningCommand", "OpenedCommand")))

    def __init__(self, path, cls_regex, start_prop, code=""):
        self.gates = []
        self.tasks, self.task_goals, self.wheels = [], [], []
        self.starts, self.ladders, self.hazards, self.auto_exclude, self.water = [], [], [], [], []
        self.harms = []
        self.swim_water = []   # names of the water volumes bots swim in
        self.acid = []   # names of the liquids that hurt, but slowly enough to swim out of (acid_ways)
        self.items = []   # weapons, ammo, health: they lie where people play
        self.use_doors = []
        self.lowered = {}   # doors that sink into the floor: their OBJ group -> how far (their top is the way through)
        self.trig_doors, self.switch_doors = {}, {}
        lift_names, chain, trig_box = LIFT_NAMES[0], {}, {}
        self.touch_triggers, self.press, self.lifts, self.cabins, self.on_gun = [], [], [], [], []
        self.races = []   # whose start point it is (RACES), as GameServerShell::FindStartPoint asks
        self.teams, self.zones = [], []   # Evac, Overrun: (defenders, attackers) of each start; boxes of the evac zones
        self.upright = {}    # upright doors that travel up or down: (bmin, bmax, how far, up > 0)
        self.parted = []     # those of 'lowered' part_doors() put there
        self.sunk = {}       # the doors of 'lowered': (bmin, bmax, how far)
        self.pillars = set()   # of 'lifts', those taller than wide
        self.curtains = []   # [OBJ group, axis across it (0 x, 2 z), way through (+1, -1), where, bmin, bmax]
        self.touch_doors = []   # (trigger, door) of the doors the graph goes through
        self.leaves = []        # what stays in the doorway of an open sliding door: boxes
        self.open_at = []       # where the doors of the graph stand once open: (name, box min, box max, hinge x z, yaw)
        self.teleports, self.teleport_dims, self.sinkers = [], {}, []
        self.breakables = {}     # OBJ group -> (name, bmin, bmax, 1 = left to the Aliens' Tear, OBJ groups that go with it)
        self.stay_open = set()   # hatches that do not close by themselves
        self.ladder_doors = {}   # hatches on a ladder's way: name -> (bmin, bmax, 'use'|'touch'|'switch', [switches])
        if not path or not os.path.exists(path):
            return
        data = json.load(open(path, encoding="utf-8"))
        objs = data["objects"] if isinstance(data, dict) and "objects" in data else data
        rx = re.compile(cls_regex, re.I)
        for o in objs:
            cls = o.get("class") or ""
            if rx.search(cls) and (not start_prop or prop(o, start_prop, True)):
                pos = o.get("pos") or prop(o, "Pos")
                if pos and len(pos) >= 3:
                    self.starts.append(tuple(float(c) for c in pos[:3]))
                    self.teams.append((prop(o, "AllowTeam1", True) is not False, prop(o, "AllowTeam2", True) is not False))
                    self.races.append("" if prop(o, "AllowExosuits") else "".join(c for c, k in RACES if prop(o, k, True) is not False))
            elif cls in ("PickupObject", "AmmoBox"):
                pos = o.get("pos") or prop(o, "Pos")
                if pos and len(pos) >= 3:
                    self.items.append(tuple(float(c) for c in pos[:3]))
        # a start inside a gun turret (a solid prop): the bot lands on top of it and cannot move
        # (dm_[blitz]-bastards-: 29 of 45 Marines hung there until they were taken away)
        guns = [o.get("pos") or prop(o, "Pos") for o in objs if o.get("class") == "Turret"] if FIX["turret"] else []
        self.on_gun = [any(g and abs(s[0] - g[0]) < 56 and abs(s[2] - g[2]) < 56 and -48 < s[1] - g[1] < 96 for g in guns) for s in self.starts]
        # touch teleporters: a Trigger players set off by walking into it, whose touch message is
        # "Teleport <TeleportPoint>" (sent to whoever touched it; suk-stronghold_2's alien spawn room has no other way out)
        self.teleports, self.teleport_dims = [], {}
        points = {(o.get("name") or "").lower(): o.get("pos") or prop(o, "Pos")
                  for o in objs if o.get("class") == "TeleportPoint"}
        for o in objs:
            if o.get("class") != "Trigger" or not prop(o, "TriggerTouch") or not prop(o, "PlayerTriggerable"):
                continue
            for msg in str(prop(o, "MessageTouch", "") or "").split(";"):
                # (or "teleport (<point>)": rc_saving_pvt_redclaw's start room)
                words = (re.sub(r"[()]", " ", msg) if FIX["tpmsg"] else msg).split()
                if len(words) == 2 and words[0].lower() == "teleport" and points.get(words[1].lower()):
                    src = o.get("pos") or prop(o, "Pos")
                    dst = points[words[1].lower()]
                    self.teleports.append((o.get("name") or "", tuple(float(c) for c in src[:3]),
                                           tuple(float(c) for c in dst[:3])))
                    dims = prop(o, "Dims")
                    if dims and FIX["tpmsg"]:
                        self.teleport_dims[self.teleports[-1]] = tuple(abs(float(c)) for c in dims[:3])
        self.knobs = self.find_knobs(objs, data.get("world_models", [])) if FIX["button"] and isinstance(data, dict) else ()
        self.find_openers(objs)
        if not isinstance(data, dict):
            return
        wms = data.get("world_models", [])
        world = [w for w in wms if w.get("kind") in ("world", "terrain")]
        door_props = {}
        for o in objs:
            if ("door" in (o.get("class") or "").lower() or o.get("class") == "WorldModelDebris") and o.get("name"):
                door_props[o["name"].lower()] = {p["name"]: p.get("value") for p in o.get("properties", [])}
                door_props[o["name"].lower()]["class"] = o["class"]
            if o.get("class") == "Trigger" and o.get("name"):
                q = {p["name"]: p.get("value") for p in o.get("properties", [])}
                if q.get("Pos") and q.get("Dims"):
                    trig_box[o["name"].lower()] = tuple(tuple(q["Pos"][i] + k * q["Dims"][i] for i in range(3)) for k in (-1, 1))
        brush_props = {}
        for o in objs:
            if o.get("class") in ("TranslucentWorldModel", "Terrain", "WorldModel") and o.get("name"):
                brush_props[o["name"].lower()] = {p["name"]: p.get("value") for p in o.get("properties", [])}
        framed = {str(p.get("value")).lower() for o in objs if "framer" in (o.get("class") or "").lower() for p in o.get("properties", [])
                  if p["name"].lower().startswith("object")}
        # a map-sized brush that is no layer or enclosing box but the map itself: many community maps make all their walls and
        # floors one solid TranslucentWorldModel (fu_luckydadonky's maze, dm_ruinous, dm_playclub...)
        def solid_part(w, p):
            faces = w.get("tris") or 0
            return p.get("Visible", True) and faces > 24
        # where flat Use lifts going down let players off (9thcmd_battle_arena: four start rooms over the arena)
        self.sinkers = []
        for w in wms:
            q = door_props.get(w.get("name", "").lower()) if w.get("kind") == "door" else None
            if q and q.get("ActivateTrigger") and q.get("MoveDir") and q["MoveDir"][1] < -0.9 and \
                    (q.get("MoveDist") or 0) > 120 and w["bbox_max"][1] - w["bbox_min"][1] <= 24:
                self.sinkers.append(((w["bbox_min"][0] + w["bbox_max"][0]) / 2, w["bbox_max"][1] - q["MoveDist"] + 8,
                                     (w["bbox_min"][2] + w["bbox_max"][2]) / 2))
        # the leaves a usable door opens along with itself: its DoorLink, and what its opening commands trigger beside it
        door_box = {w["name"].lower(): (w["bbox_min"], w["bbox_max"]) for w in wms if w.get("kind") == "door"}
        for n0, p0 in door_props.items():
            if not p0.get("ActivateTrigger") or p0.get("Locked") or n0 not in door_box:
                continue
            todo, lo, hi = [n0], *door_box[n0]
            while todo:
                q = door_props[todo.pop()]
                cmd = " ".join(str(q.get(k) or "") for k in ("OpeningCommand", "OpenedCommand"))
                for n in [str(q.get("DoorLink") or "").lower()] + [m.lower() for m in re.findall(r"msg\s+(\S+)\s+\(?trigger", cmd, re.I)]:
                    p1 = door_props.get(n)
                    if (not p1 or n not in door_box or n == n0 or n in chain or p1.get("ActivateTrigger") or p1.get("Locked") or
                            any(door_box[n][0][i] > hi[i] + 64 or door_box[n][1][i] < lo[i] - 64 for i in range(3))):
                        continue
                    chain[n] = n0
                    todo.append(n)
        self.use_doors = []
        self.find_gates(objs, wms)
        if FIX["tasks"]:
            self.find_tasks(objs, wms, code)
        # volumes a door carries along (its Attachments): they are not where the map file puts them for long
        # (evac_moria's Balrog fire, a PoisonGas volume riding a 5216-unit mover): not a fixed no-go zone
        moving = set()
        for p in door_props.values():
            for a in str(p.get("Attachments") or "").split(";"):
                if a.strip():
                    moving.add(a.strip().lower())
        # leaves a usable switch or touch trigger opens through the other leaf's DoorLink
        led = set()
        for key, p in door_props.items():
            other = str(p.get("DoorLink") or "").lower()
            if other in door_props and not p.get("Locked"):
                if key in self.trig_doors:
                    led.add(other)
                elif key in self.switch_doors:
                    box = next((w for w in wms if w.get("name", "").lower() == key), None)
                    if box and any(all(box["bbox_min"][i] - SWITCH_REACH <= sp[i] <= box["bbox_max"][i] + SWITCH_REACH
                                       for i in range(3)) for _, sp in self.switch_doors[key]):
                        led.add(other)
        span_x = max((w["bbox_max"][0] - w["bbox_min"][0]) for w in world) if world else 1e9
        span_z = max((w["bbox_max"][2] - w["bbox_min"][2]) for w in world) if world else 1e9
        self.water = []
        sw_box = {w["name"].lower(): (w["bbox_min"], w["bbox_max"]) for w in wms if w.get("object_class") == "Switch"
                  and max(w["bbox_max"][i] - w["bbox_min"][i] for i in range(3)) > 300}
        lad_boxes = ladder_pieces(re.sub(r"\.objects\.json$", ".obj", path), wms) if any(w.get("kind") == "door" for w in wms) else []
        for w in wms:
            kind, name = w.get("kind"), w.get("name", "")
            cls = w.get("object_class") or ""
            bmin, bmax = w["bbox_min"], w["bbox_max"]
            if (cls == "WorldModelDebris" and name and door_props.get(name.lower(), {}).get("ActivateTrigger")
                    and not (FIX["lockdeb"] and door_props[name.lower()].get("Locked"))):   # (fu_kta: locked until a torch cuts it)
                self.auto_exclude.append("brush_" + name)
                kind = "door"   # a Door for the game too, opened with the Use key (fu_overkill's four doors)
            if kind == "ladder":
                # a sheet of ladder along a whole wall reaches several floors at each height (evac_machine: 1424 units, the
                # quays on both sides of a pool): one link each, so it is taken in pieces
                apart = ladders_apart(re.sub(r"\.objects\.json$", ".obj", path), w) if FIX["ladapart"] else [(bmin, bmax)]
                if len(apart) > 1:
                    print(f"ladder {name}: {len(apart)} ladders in one model")
                for bmin, bmax in apart:
                    ax = 0 if bmax[0] - bmin[0] >= bmax[2] - bmin[2] else 2
                    n = math.ceil((bmax[ax] - bmin[ax]) / 256.0) if FIX["wideladder"] and bmax[ax] - bmin[ax] > 384 else 1
                    for i in range(n):
                        lo, hi = list(bmin), list(bmax)
                        lo[ax], hi[ax] = bmin[ax] + (bmax[ax] - bmin[ax]) * i / n, bmin[ax] + (bmax[ax] - bmin[ax]) * (i + 1) / n
                        self.ladders.append((name, lo, hi))
            elif kind == "volume":
                # volumes never block (their OBJ groups are excluded); the harmful ones are no-go zones
                if name.lower() in moving:
                    print(f"hazard volume {name} rides a door: not a fixed no-go zone")
                elif FIX["gasoff"] and cls in ("Electricity", "PoisonGas") and isinstance(w.get("object_index"), int) \
                        and w["object_index"] < len(objs) and prop(objs[w["object_index"]], "StartOn", True) is False:
                    # a trap: off until something sets it off (evac_leadworks: the hall between the two teams)
                    print(f"hazard volume {name} starts off: not a fixed no-go zone")
                elif cls in ("Electricity", "PoisonGas") or re.search(r"damage|death|kill|lava|acid", name, re.I):
                    self.hazards.append((name, bmin, bmax))
                elif FIX["harm"] and isinstance(w.get("object_index"), int) and w["object_index"] < len(objs):
                    # the others by what they do, not by their name: a lava called VolumeBrush0, the EndlessFall under a map
                    wo = objs[w["object_index"]]
                    if cls == "EndlessFall" or prop(wo, "StartOn", True) is not False and float(prop(wo, "Damage", 0) or 0) >= HARM:
                        self.harms.append((name, bmin, bmax, w.get("polys") == 6))
            elif kind == "liquid":
                # liquids are volumes you move through, not walls or floors
                self.auto_exclude.append("liquid_" + name)
                wo = objs[w["object_index"]] if isinstance(w.get("object_index"), int) and w["object_index"] < len(objs) else None
                hurts = float(prop(wo, "Damage", 5.0) or 0) if wo else 5.0
                if FIX["acidout"] and cls == "CorrosiveFluid" and wo and 0 < hurts <= ACID_MAX and prop(wo, "StartOn", True) is not False \
                        and max((abs(float(c)) for c in prop(wo, "Current", None) or (0.0,)), default=0.0) <= SWIM_CURRENT:
                    self.acid.append(name)
                if cls == "CorrosiveFluid" and not (FIX["acidout"] and hurts <= 0):   # (at 0 damage it is water: dm_bw.sulaco)
                    self.hazards.append((name, bmin, bmax))
                else:
                    self.water.append((name, bmin, bmax))
                    # swum through: plain water that does no damage (FreezingWater and the like are left as before)
                    if cls in ("Water", "CorrosiveFluid") and not (wo and float(prop(wo, "Damage", 0) or 0) > 0):
                        # ... and that does not carry the swimmer away: a volume's Current is added to a character's
                        # speed every second (CharacterMovement::UpdateContainerPhysics), and the swim keys push with
                        # 2.5 x LiquidSpeed at most, 412 for a human. The mappers' currents are 5 to 20 (a slow river)
                        # or 500 and more (a pit that pulls down, a torrent).
                        cur = prop(wo, "Current", None) if wo else None
                        try:
                            strength = max(abs(float(c)) for c in cur) if cur else 0.0
                        except (TypeError, ValueError):
                            strength = 0.0
                        if strength > SWIM_CURRENT:
                            print(f"water volume {name}: current {strength:.0f}, not swum in")
                        else:
                            self.swim_water.append(name)
            elif kind == "brush" and w.get("blocks") is False:
                # brushes whose Solid property is off (decoration, effects): nothing collides with them
                self.auto_exclude.append("brush_" + name)
            elif kind == "brush" and cls == "EvacZone":
                # the Evac zone is a container volume players stand in (CC_EVACZONE), not a block: the graph had its
                # waypoints on top of it
                self.auto_exclude.append("brush_" + name)
            elif kind == "brush" and (name.lower() == "skybox" or
                                      (bmax[0] - bmin[0] > 0.8 * span_x and bmax[2] - bmin[2] > 0.8 * span_z
                                       and (bmax[1] - bmin[1] <= 16 or not solid_part(w, door_props.get(name.lower()) or brush_props.get(name.lower()) or {}))
                                       and not (FIX["ring"] and bmax[1] - bmin[1] > 64 and ring(re.sub(r"\.objects\.json$", ".obj", path), "brush_" + name)))):
                # the sky box, and map-sized translucent layers (fog/cloud sheets or boxes) do not block anyone in
                # game; one visible brush of many faces does (axp_predator's trees and rocks, dm_ruinous...)
                self.auto_exclude.append("brush_" + name)
            elif kind == "door" and w.get("blocks") is False:
                self.auto_exclude.append("door_" + name)
            elif kind == "door" and CLOSED_DOORS and re.fullmatch(CLOSED_DOORS, name, re.I):
                pass
            elif kind == "door" and name.lower() in door_props:
                # doors players open with the Use key (ActivateTrigger, not locked) and that stand upright (not
                # hatches in a floor): bots open them the same way, so the graph goes through them
                p = door_props[name.lower()]
                key = name.lower()
                size = [bmax[i] - bmin[i] for i in range(3)]
                if FIX["parked"] and self.parked_door(p, key, framed):
                    # the editor's parked vehicles (Blocker-Truck, Apc) and painted doors are 'Door's that travel nowhere: with
                    # the Use key on (evac_terraform_alphaclan's Apc, 744 long, on the defenders' way) they counted as open
                    if p.get("ActivateTrigger"):
                        print(f"door {name} never moves: a wall")
                    continue
                # upright: not a hatch in a floor. A door in an upper and a lower half has low ones (dm_wy_complex: 48 high)
                tall = size[1] >= 64 or FIX["halves"] and size[1] >= 40 and min(size[0], size[2]) <= 40
                up = [float(c) for c in (p.get("MoveDir") or (0, 0, 0))][1]
                if tall and p["class"] == "Door" and abs(up) >= 0.9:
                    self.upright["door_" + name] = (bmin, bmax, math.copysign(float(p.get("MoveDist") or 0), up))
                if (key in led and "switch" in MECH and not p.get("ActivateTrigger") and key not in self.trig_doors
                        and key not in self.switch_doors and not p.get("Locked") and tall
                        and not re.search(r"sky", name, re.I)):
                    # the other leaf of a double door (DoorLink): it opens with the one the switch or trigger names
                    self.auto_exclude.append("door_" + name)
                    self.open_at += open_stands(name, bmin, bmax, p) if FIX["room"] else []
                    continue
                md = [float(c) for c in (p.get("MoveDir") or (0, 0, 0))]
                # a door that starts open (the file has it closed): upright, it is out of the way until somebody sets it off
                if FIX["startopen"] and p.get("StartOpen") and size[1] >= 64 and min(size[0], size[2]) <= 64 and not re.search(r"sky", name, re.I):
                    self.auto_exclude.append("door_" + name)
                    continue
                dist = float(p.get("MoveDist") or 0)
                left = leaf_left(bmin, bmax, p) if FIX["leaf"] and p["class"] == "Door" else None
                how = ("use" if p.get("ActivateTrigger") else "touch" if key in self.trig_doors else
                       "switch" if key in self.switch_doors else None)
                # a platform or cabin named by --lift, worked by a switch or by a touch trigger beside it
                if lift_names and re.fullmatch(lift_names, name, re.I) and (key in self.switch_doors or key in self.trig_doors):
                    floor = cabin_floor(re.sub(r"\.objects\.json$", ".obj", path), name)
                    tr = self.trig_doors.get(key, [])
                    works = list(self.switch_doors.get(key, ())) + [(n, trig_box[n.lower()]) for n in tr if n.lower() in trig_box]
                    self.touch_triggers += tr
                    self.cabins.append((name, bmin, bmax, bmax[1] if floor is None else floor, math.copysign(dist, md[1]), works))
                    continue
                if (how and not p.get("Locked") and min(size[0], size[2]) >= max(64, size[1]) and abs(md[1]) >= 0.9 and dist >= 40
                        and w.get("blocks") is not False and not re.search(r"sky", name, re.I)):
                    # a slab a player stands on that travels up or down: a lift, not a door (unless it goes once and stays)
                    if "lift" in MECH and (p.get("TriggerClose") or not p.get("RemainsOpen")) and max(size[0], size[2]) <= 700:
                        self.lifts.append((name, how, bmin, bmax, bmax[1], bmax[1] + math.copysign(dist, md[1])))
                    if how == "touch":
                        self.touch_triggers += self.trig_doors[key]
                    continue

                stands = open_stands(name, bmin, bmax, p) if FIX["room"] else []

                def opened(gname="door_" + name, md=md, dist=dist, size=size, stands=stands):
                    self.open_at += stands
                    # an open door is out of the way, except one that sinks into a slot of the floor: people walk on
                    # its top (dm_avppiramid's gate: a 200-deep slot 64 units wide)
                    if md[1] <= -0.9 and abs(dist - size[1]) <= 48:
                        self.lowered[gname] = dist
                        self.sunk[gname] = (list(w["bbox_min"]), list(w["bbox_max"]), dist)
                    else:
                        self.auto_exclude.append(gname)

                # leaves a usable door opens along with it (DoorLink, 'msg X trigger' in its opening commands)
                if key in chain and w.get("blocks") is not False:
                    self.auto_exclude.append("door_" + name)
                    print(f"door {name} opens with {chain[key]}: open for the graph")
                    continue
                # a mover taller than wide whose top (or the floor inside it) is level with a floor at both ends of its travel: a
                # lift too (UMP3 sw_deathstar's pillars). build() looks for the floors and starts again without those that have none
                if (FIX["pillar"] and "lift" in MECH and how and not p.get("Locked") and min(size[0], size[2]) >= 64 and size[1] > min(size[0], size[2])
                        and abs(md[1]) >= 0.9 and dist >= 100 and max(size[0], size[2]) <= 700 and w.get("blocks") is not False
                        and (p.get("TriggerClose") or not p.get("RemainsOpen")) and not p.get("StartOpen") and name not in NOT_PILLAR
                        and not re.search(r"sky", name, re.I)
                        and (key not in self.switch_doors or cabin_floor(re.sub(r"\.objects\.json$", ".obj", path), name) is None)):
                    self.lifts.append((name, how, bmin, bmax, bmax[1], bmax[1] + math.copysign(dist, md[1])))
                    self.pillars.add(name)
                    continue
                # a hollow door that travels up and down, worked by a switch: a lift's cabin (players ride in it)
                if ("cabin" in MECH and key in self.switch_doors and not p.get("Locked") and min(size[0], size[2]) >= 96
                        and size[1] >= 128 and abs(md[1]) >= 0.9 and dist >= 120 and w.get("blocks") is not False
                        and not re.search(r"sky", name, re.I)):
                    floor = cabin_floor(re.sub(r"\.objects\.json$", ".obj", path), name)
                    if floor is not None:
                        self.cabins.append((name, bmin, bmax, floor, math.copysign(dist, md[1]), self.switch_doors[key]))
                        continue
                # a lid parked beside a shaft, which Use slides over it (UMP3 toxic feud's chutedoor): the way is open as it
                # stands, bots must leave it alone
                if (FIX["slab"] and how and not p.get("Locked") and size[1] < 64 and w.get("blocks") is not False
                        and max(abs(md[0]), abs(md[2])) >= 0.9):
                    over = lambda k: max([max(0, min(b[0], bmax[0] + k * dist * md[0]) - max(a[0], bmin[0] + k * dist * md[0]))
                                          * max(0, min(b[2], bmax[2] + k * dist * md[2]) - max(a[2], bmin[2] + k * dist * md[2]))
                                          for a, b in lad_boxes if bmin[1] <= b[1] + 160 and bmax[1] >= a[1] - 32] or [0])
                    if over(1) > 4 * over(0) and over(1) >= 1024:
                        print(f"door {name} shuts a ladder's shaft when it opens: left alone")
                        continue
                # a hatch on a ladder's way (a slab across its shaft; players open it from the ladder with the Use key,
                # a touch trigger or a switch beside it): the shaft is free, the ladder's link carries the door's name
                # and the bot opens it and waits for it ('lx' lines)
                if ("hatch" in MECH and how and not p.get("Locked") and size[1] < 64 and w.get("blocks") is not False
                        and not re.search(r"sky", name, re.I)
                        and any(bmin[0] <= b[0] + 32 and bmax[0] >= a[0] - 32 and bmin[2] <= b[2] + 32 and bmax[2] >= a[2] - 32
                                and bmin[1] <= b[1] + 160 and bmax[1] >= a[1] - 32 for a, b in lad_boxes)):
                    near = [sn for sn, sp in self.switch_doors.get(key, ())
                            if all(bmin[i] - SWITCH_REACH <= sp[i] <= bmax[i] + SWITCH_REACH for i in range(3))]
                    if how != "switch" or near:
                        self.auto_exclude.append("door_" + name)
                        self.ladder_doors[name] = (bmin, bmax, how, near if how == "switch" else [])
                        if p.get("RemainsOpen"):
                            self.stay_open.add(name)
                        spin = [float(c) for c in (p.get("RotationAngles") or (0, 0, 0))]
                        if abs(spin[0]) > 30 and p.get("RotationPoint") and not p.get("OpenAway"):
                            FLAPS[name] = open_flap(bmin, bmax, p["RotationPoint"], spin[0])
                        if how == "touch":
                            self.touch_triggers += self.trig_doors[key]
                        print(f"hatch {name} on a ladder's way ({how}): open for the graph")
                        continue
                # an upright flap that swings up or down over a ladder's top (evac_aquaducts' HingedDoor1): it hits a
                # climber who opens it from too near, so the ladder's link carries it too (wait below, then climb)
                spin = [float(c) for c in (p.get("RotationAngles") or (0, 0, 0))]
                if ("hatch" in MECH and how == "use" and not p.get("Locked") and size[1] >= 64 and w.get("blocks") is not False
                        and max(abs(spin[0]), abs(spin[2])) > 30
                        and any(bmin[0] <= b[0] and bmax[0] >= a[0] and bmin[2] <= b[2] + size[1] and bmax[2] >= a[2] - size[1]
                                and abs(bmin[1] - b[1]) <= 64 for a, b in lad_boxes)):
                    self.ladder_doors[name] = (bmin, bmax, how, [])
                    if abs(spin[0]) > 30 and p.get("RotationPoint") and not p.get("OpenAway"):
                        FLAPS[name] = open_flap(bmin, bmax, p["RotationPoint"], spin[0])
                    print(f"flap {name} over a ladder's top: opened from below")
                if (not p.get("ActivateTrigger") and how and not p.get("Locked") and tall
                        and not re.search(r"sky", name, re.I)):
                    if how == "touch" and "touch" in MECH:
                        opened()
                        self.touch_doors += [(t, name) for t in self.trig_doors[key]]
                        self.leaves += [left] if left else []
                        self.touch_triggers += self.trig_doors[key]
                        continue
                    if how == "switch" and "switch" in MECH:
                        # a switch a bot can press from the door: within reach of its box
                        near = [(sn, sp) for sn, sp in self.switch_doors[key]
                                if all(bmin[i] - SWITCH_REACH <= sp[i] <= bmax[i] + SWITCH_REACH for i in range(3))
                                # one brush holding the buttons of both sides: its Pos can be anywhere between them
                                or sn.lower() in sw_box and all(
                                    bmin[i] - SWITCH_REACH <= sw_box[sn.lower()][1][i] and
                                    bmax[i] + SWITCH_REACH >= sw_box[sn.lower()][0][i] for i in range(3))]
                        if near:
                            opened()
                            self.leaves += [left] if left else []
                            self.press += [(sn, name) for sn, _ in near]
                            continue
                if (p.get("ActivateTrigger") and not p.get("Locked") and tall
                        and not re.search(r"sky", name, re.I)):
                    opened()
                    self.use_doors.append(name)
                    self.leaves += [left] if left else []
        # a touch teleporter whose point lies in such a volume is a trap (UMP3 rc_dantes: three in the arches of a hall send into a well
        # of frozen water nobody gets out of, 2 deaths a match): its box is kept clear of, and it is no way
        if FIX["traptp"]:
            kills = [(lo, hi) for _, lo, hi in self.hazards] + [h[1:3] for h in self.harms]
            for t in list(self.teleports):
                if any(all(lo[i] - (100.0 if i == 1 else 0.0) <= t[2][i] <= hi[i] for i in range(3)) for lo, hi in kills):
                    r = self.teleport_dims.get(t, (16.0, 16.0, 16.0))
                    self.teleports.remove(t)
                    self.hazards.append((t[0], [t[1][i] - r[i] - (0 if i == 1 else 24) for i in range(3)],   # (24: an Alien's half width)
                                         [t[1][i] + r[i] + (0 if i == 1 else 24) for i in range(3)]))
                    print(f"teleport {t[0]}: into a volume that kills, a no-go zone")
        self.find_breakables(wms, objs)
        # the brushes a door carries (its Attachments: a grille, a panel) open with it
        if "attach" in MECH:
            by_name = {w.get("name", "").lower(): w for w in wms}
            for g in [g for g in self.auto_exclude + sorted(self.lowered) if g.startswith("door_")]:
                for a in str(door_props.get(g[5:].lower(), {}).get("Attachments") or "").split(";"):
                    w = by_name.get(a.strip().lower())
                    # (a brush without a name rides no door: UMP3 dm_yellow_tox's is a wall 490 long, and every door
                    # without attachments "carried" it)
                    if w and a.strip() and w.get("kind") == "brush" and "brush_" + w["name"] not in self.auto_exclude:
                        if g in self.lowered:   # sinks with it
                            self.auto_exclude.append("brush_" + w["name"])
                        else:
                            self.auto_exclude.append("brush_" + w["name"])
                        print(f"brush {w['name']} rides the door {g[5:]}: open for the graph")
        if FIX["roles"] and start_prop == "MP_Evac":
            self.zones = [(w["bbox_min"], w["bbox_max"]) for w in wms if w.get("object_class") == "EvacZone"]
            # a zone hung on a door (its Attachments) waits out of reach: where the open door has it, too (evac_alley)
            for p in door_props.values():
                carried = {n.strip().lower() for n in str(p.get("Attachments") or "").split(";")}
                way = [v * float(p.get("MoveDist") or 0) for v in p.get("MoveDir") or (0, 0, 0)]
                self.zones += [tuple([v + m for v, m in zip(w[b], way)] for b in ("bbox_min", "bbox_max"))
                               for w in wms if w.get("object_class") == "EvacZone" and w["name"].lower() in carried]
        # flat upright solid brushes, a door's size at least: one-way curtains when only one side has faces (one_way)
        gone = set(self.auto_exclude)
        for w in wms if FIX["curtain"] else ():
            a, b = w["bbox_min"], w["bbox_max"]
            size = [b[i] - a[i] for i in range(3)]
            axis = 0 if size[0] <= size[2] else 2
            if (w.get("kind") == "brush" and w.get("blocks") is not False and size[axis] < 1.0 and size[2 - axis] >= 48
                    and size[1] >= 96 and "brush_" + w["name"] not in gone):
                self.curtains.append(["brush_" + w["name"], axis, 0, (a[axis] + b[axis]) / 2, a, b])


def leaf_left(bmin, bmax, p):
    """The part of a sliding door that still stands in its doorway once open (it travels less than its width): its box."""
    md, dist = [float(c) for c in (p.get("MoveDir") or (0, 0, 0))], float(p.get("MoveDist") or 0)
    n = math.sqrt(sum(c * c for c in md))
    if not n or abs(dist) < 32 or abs(md[1]) > 0.1 * n:
        return None
    lo = [max(bmin[i], bmin[i] + md[i] / n * dist) for i in range(3)]
    hi = [min(bmax[i], bmax[i] + md[i] / n * dist) for i in range(3)]
    axis = 0 if abs(md[0]) > abs(md[2]) else 2
    return (lo, hi) if all(h > l for l, h in zip(lo, hi)) and hi[axis] - lo[axis] >= 4 else None


def open_stand(name, bmin, bmax, p):
    """Where a door stands once open, when that takes room beside its doorway: a hinged leaf stands across the passage, a
    sliding one may fill a corner of the next room (UMP3 dm_loki_station, dm_labyrinth). (name, box min, box max, hinge
    (x, z) or None, yaw in radians): the box is the open one for a sliding door, the closed one for a hinged door."""
    try:
        yaw = [float(c) for c in (p.get("RotationAngles") or (0, 0, 0))]
        hinge = [float(c) for c in (p.get("RotationPoint") or (0, 0, 0))]
        md, dist = [float(c) for c in (p.get("MoveDir") or (0, 0, 0))], float(p.get("MoveDist") or 0)
    except (TypeError, ValueError):
        return None
    if min(bmax[0] - bmin[0], bmax[2] - bmin[2]) > 160 or max(bmax[0] - bmin[0], bmax[2] - bmin[2]) > 512:
        return None   # a hangar's roof (avp2world Door3, 1088 x 576): its box says little about its shape
    if p["class"] in ("HingedDoor", "RotatingDoor"):
        if abs(yaw[0]) > 1 or abs(yaw[2]) > 1 or not 20 <= abs(yaw[1]) <= 340:
            return None
        return name, tuple(bmin), tuple(bmax), (hinge[0], hinge[2]), math.radians(yaw[1])
    n = math.sqrt(sum(c * c for c in md))
    if not n or abs(dist) < 32 or abs(md[1]) > 0.1 * n:
        return None
    return (name, tuple(bmin[i] + md[i] / n * dist for i in range(3)), tuple(bmax[i] + md[i] / n * dist for i in range(3)),
            None, 0.0)


def open_stands(name, bmin, bmax, p):
    """A hinged door with OpenAway turns the other way when its leaf would hit whoever opens it (HingedDoor::SetOpening): it
    may stand on either side (UMP3 9thcmd_evac_aquaducts HingedDoor0: the Marines of the lift pushed against the leaf)."""
    s = open_stand(name, bmin, bmax, p)
    if not s:
        return []
    return [s, s[:4] + (s[4] - math.pi,)] if s[3] and p["class"] == "HingedDoor" and p.get("OpenAway") else [s]


def door_room(spans, adj, doors, bounds, P):
    """Cells a body cannot stand in while a door is open: the doors bots open stay open, or shut later than the bots
    behind the first one pass. Left out where the floor around the leaf stays in one piece without them; a pocket the open
    door shuts (a secret door's slot) goes with them. Returns [(name, cells dropped, radius)] and the columns the open
    leaves stand in: {column: [(bottom, top)]}."""
    ox, oz, _, _ = bounds
    cs, climb, H = P["cs"], P["climb"], P["agent_height"]
    by_col = collections.defaultdict(list)
    for k in spans:
        by_col[k[0], k[1]].append(k)
    out, leaves = [], collections.defaultdict(list)

    def joined(parts, gone):
        """Whether the pieces are one floor further away: another way round, out of the window (aquaducts' lift hall: the open
        leaf shuts the gap between its two lanes, which meet again behind)."""
        todo = {comp[0] for comp in parts}
        first = next(iter(todo))
        seen, stack = {first}, [first]
        while stack and not todo <= seen:
            for nk in adj[stack.pop()]:
                if nk in spans and nk not in seen and nk not in gone:
                    seen.add(nk)
                    stack.append(nk)
        return todo <= seen
    for name, lo, hi, hinge, yaw in doors:
        c, s = math.cos(yaw), math.sin(yaw)

        def far(x, z):   # from the leaf where it stands open; a hinged one: turned back onto its closed box
            if hinge:
                dx, dz = x - hinge[0], z - hinge[1]
                x, z = hinge[0] + dx * c - dz * s, hinge[1] + dx * s + dz * c
            return math.hypot(max(lo[0] - x, 0.0, x - hi[0]), max(lo[2] - z, 0.0, z - hi[2]))
        if hinge:
            reach = max(math.hypot(x - hinge[0], z - hinge[1]) for x in (lo[0], hi[0]) for z in (lo[2], hi[2]))
            bx = (hinge[0] - reach, hinge[0] + reach, hinge[1] - reach, hinge[1] + reach)
        else:
            bx = (lo[0], hi[0], lo[2], hi[2])
        near = {}
        for ix in range(int((bx[0] - 224 - ox) / cs), int((bx[1] + 224 - ox) / cs) + 1):
            for iz in range(int((bx[2] - 224 - oz) / cs), int((bx[3] + 224 - oz) / cs) + 1):
                for k in by_col.get((ix, iz), ()):
                    if k in spans and spans[k][0] + climb < hi[1] and spans[k][0] + H > lo[1]:
                        near[k] = far(ox + (ix + 0.5) * cs, oz + (iz + 0.5) * cs)
        for radius in (24.0, 16.0):
            gone = {k for k, d in near.items() if d < radius}
            if not gone:
                break
            # the pieces of the floor around it, before and after
            def pieces(cells):
                seen, res = set(), []
                for k0 in cells:
                    if k0 in seen:
                        continue
                    seen.add(k0)
                    comp, stack = [k0], [k0]
                    while stack:
                        for nk in adj[stack.pop()]:
                            if nk in cells and nk not in seen:
                                seen.add(nk)
                                comp.append(nk)
                                stack.append(nk)
                    res.append(comp)
                return res
            rest = set(near) - gone
            edge = {k for k in rest if any(nk in gone for nk in adj[k])}
            was = {k: i for i, comp in enumerate(pieces(set(near))) for k in comp}
            now = [comp for comp in pieces(rest) if any(k in edge for k in comp)]
            # a piece with a way on past this window, or a large one, is a part of the map; the others are pockets
            big = [comp for comp in now if len(comp) > 24 or any(nk in spans and nk not in near for k in comp for nk in adj[k])]
            if not big or len({was[comp[0]] for comp in big}) < len(big) and not joined(big, gone):
                continue
            gone |= {k for comp in now if not any(comp is b for b in big) for k in comp}
            for k in gone:
                del spans[k]
            for ix, iz in {k[:2] for k in gone}:
                if far(ox + (ix + 0.5) * cs, oz + (iz + 0.5) * cs) < cs / 2:
                    leaves[ix, iz].append((lo[1], hi[1]))
            out.append((name, len(gone), radius))
            break
        else:
            out.append((name, 0, 0.0))
    return out, dict(leaves)


def box_tris(lo, hi):
    c = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    return [t for a, b, d, e in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))
            for t in ((c[a], c[b], c[d]), (c[a], c[d], c[e]))]


def one_way(curtains, path, no_materials):
    """The curtains with faces on one side only, and which way they let through: the engine stops a body at the front of a
    polygon and not at its back, so mappers close a team's start area with a sheet one can only leave through
    (evac_industry: the 16 defenders' only way out). Sets each one's direction: +1 = towards greater x (z). Only sheets with
    a floor on both sides: evac_colony's three signs hang in a model nobody walks in."""
    faces = {c[0]: [] for c in curtains}
    probes = []   # (curtain, side, x, z): beside the sheet, at a quarter, half and three quarters of its width
    for n, (_, axis, _, at, lo, hi) in enumerate(curtains):
        for side in (-1, 1):
            for t in (0.25, 0.5, 0.75):
                q = [at + 24.0 * side, lo[2 - axis] + t * (hi[2 - axis] - lo[2 - axis])]
                probes.append((n, side, *(q if axis == 0 else q[::-1])))
    floors = collections.defaultdict(list)   # (curtain, side) -> heights of the floors there
    group, verts, skip, keep = "", [], False, []
    rxm = re.compile(no_materials)
    with open(path, encoding="latin-1") as f:
        for line in f:
            if line.startswith("v "):
                verts.append(tuple(map(float, line.split()[1:4])))
            elif line.startswith(("o ", "g ")):
                group = line[2:].strip()
            elif line.startswith("usemtl "):
                skip = bool(rxm.search(line[7:].strip()))
            elif line.startswith("f ") and curtains and not skip:
                p, q, r = [verts[int(t.split("/")[0]) - 1] for t in line.split()[1:4]]
                if group in faces:
                    faces[group].append([p, q, r])
                    continue
                d = (q[2] - r[2]) * (p[0] - r[0]) + (r[0] - q[0]) * (p[2] - r[2])
                if abs(d) < 1.0:   # upright
                    continue
                for n, side, x, z in probes:
                    u = ((q[2] - r[2]) * (x - r[0]) + (r[0] - q[0]) * (z - r[2])) / d
                    v = ((r[2] - p[2]) * (x - r[0]) + (p[0] - r[0]) * (z - r[2])) / d
                    if u >= 0 and v >= 0 and u + v <= 1:
                        floors[(n, side)].append(u * p[1] + v * q[1] + (1 - u - v) * r[1])
    for i, c in enumerate(curtains):
        sides = set()
        for p, q, r in faces[c[0]]:
            u, v = [q[i] - p[i] for i in range(3)], [r[i] - p[i] for i in range(3)]
            n = u[1] * v[2] - u[2] * v[1] if c[1] == 0 else u[0] * v[1] - u[1] * v[0]
            if abs(n) > 1e-3:
                sides.add(1 if n > 0 else -1)
        if len(sides) == 1:
            c[2] = sides.pop()
            # where one comes from: a floor to walk through the sheet from; beyond it: any floor, as low as a fall goes
            lo, hi = c[4][1], c[5][1]
            if (any(lo - 64 <= y <= hi - 96 for y in floors[(i, -c[2])])
                    and any(lo - 800 <= y <= hi - 96 for y in floors[(i, c[2])])):
                keep.append(c)
    return keep


def crosses(c, p, q):
    """+1 when the step p -> q goes through the curtain c the way it lets through, -1 against it, 0 beside it."""
    _, axis, way, at, lo, hi = c
    d, e = p[axis] - at, q[axis] - at
    if d * e > 0 or d == e:
        return 0
    t = d / (d - e)
    side = p[2 - axis] + t * (q[2 - axis] - p[2 - axis])
    y = p[1] + t * (q[1] - p[1])
    if not lo[2 - axis] - 16 <= side <= hi[2 - axis] + 16 or y >= hi[1] - 8 or y + 100 <= lo[1]:
        return 0
    return way if e > d else -way


def hang_curtains(curtains, spans, bounds, P, adj, drops, jumps):
    """The two-way links through a curtain become one-way ones (a level 'drop'); links against it go. (link() may have
    frozen the drops and jumps of a cell as a tuple: whatever they are, they are replaced, not changed.)"""
    ox, oz, cs, cut = bounds[0], bounds[1], P["cs"], 0

    def at(k):
        return (ox + (k[0] + 0.5) * cs, spans[k][0], oz + (k[1] + 0.5) * cs)
    for c in curtains:
        lo, hi = c[4], c[5]
        for k in [k for k in spans if lo[0] - 2 * cs <= ox + k[0] * cs <= hi[0] + cs and lo[2] - 2 * cs <= oz + k[1] * cs <= hi[2] + cs]:
            p = at(k)
            for nk in list(adj.get(k, ())):
                s = crosses(c, p, at(nk))
                if s:
                    adj[k] = tuple(n for n in adj[k] if n != nk)
                    if s > 0:
                        have = drops[k]
                        if nk not in have:
                            drops[k] = type(have)([*have, nk])
                        cut += 1
            for links in (drops, jumps):
                for nk in list(links.get(k, ())):
                    if crosses(c, p, at(nk)) < 0:
                        links[k] = type(links[k])(n for n in links[k] if n != nk)
    return cut


def mind_curtains(curtains, spans, bounds, P, climbs, springs, hdrops):
    """The wall climbs (they go both ways) through a curtain, the spring jumps and high drops against one: left out."""
    ox, oz, cs = bounds[0], bounds[1], P["cs"]

    def way(k, nk):
        p, q = [(ox + (c[0] + 0.5) * cs, spans[c][0], oz + (c[1] + 0.5) * cs) for c in (k, nk)]
        found = [crosses(c, p, q) for c in curtains]
        return -1 if -1 in found else max(found)
    climbs = [(lo, hi) for lo, hi in climbs if not way(lo, hi)]
    springs = [(lo, hi) for lo, hi in springs if way(lo, hi) >= 0]
    hdrops = {k: {nk: v for nk, v in to.items() if way(k, nk) >= 0} for k, to in hdrops.items()}
    return climbs, springs, {k: to for k, to in hdrops.items() if to}


def shutters(info, path, no_groups, no_materials, P):
    """Doors that sink onto the floor of a passage under them instead of into a slot: they stand over the way and shut it
    when somebody works them (evac_leadworks: a bot pressing Use there closed the tunnel in front of itself). They stay
    where the map has them, and nobody presses them."""
    boxes = {}
    for g in info.lowered:
        if g in info.sunk:
            boxes[g] = info.sunk[g]
    if not boxes:
        return
    ex = set(info.auto_exclude) | set(info.lowered)
    tris = load_obj(path, no_groups, no_materials, ex)
    for g, (lo, hi, dist) in boxes.items():
        axis = 0 if hi[0] - lo[0] <= hi[2] - lo[2] else 2
        mid = [(lo[i] + hi[i]) / 2 for i in range(3)]
        near = [t for t in tris if all(min(v[i] for v in t) <= hi[i] + 80 and max(v[i] for v in t) >= lo[i] - (80 if i != 1 else dist + 80)
                                       for i in range(3))]
        cols, (ox, oz, _, _) = rasterize(near, P) if near else ({}, (0, 0, 0, 0))
        low, open_ = lo[1] - dist, 0
        for side in (lo[axis] - 40, hi[axis] + 40):
            q = list(mid)
            q[axis] = side
            col = cols.get((int((q[0] - ox) // P["cs"]), int((q[2] - oz) // P["cs"])), ())
            floors = [k for k, (_, y, wk) in enumerate(col) if wk and abs(y - low) <= P["climb"]]
            open_ += any(k + 1 == len(col) or col[k + 1][0] - col[k][1] >= P["agent_height"] for k in floors)
        if open_ == 2 and lo[1] - low >= P["agent_height"]:
            name = g[5:]
            del info.lowered[g]
            info.use_doors = [d for d in info.use_doors if d != name]
            print(f"door {name} comes down across the passage under it: left up")


def part_doors(info, path, no_groups, no_materials, P):
    """Doors that rise or sink only part of the way: the graph took every open door for gone, but what is left of the leaf in
    the doorway is a low lintel (Predaliens, 140 high, pushed against UMP3 9th-armyhomebase's doors, which rise 124) or a wall
    (its Door20, 264 high, sinks 124). They stay in the geometry where they stand once open. Not where the graph's own
    body would no longer pass (as before: open)."""
    doors = {g: d for g, d in info.upright.items() if g in info.auto_exclude and g[5:] not in info.ladder_doors
             and (48.0 < d[1][1] - d[0][1] + d[2] if d[2] < 0 else P["agent_height"] <= d[2] + 48.0 and d[2] < HEADROOM_NOTE + 48.0)}
    if not doors:
        return
    tris = load_obj(path, no_groups, no_materials, set(info.auto_exclude) | set(info.lowered))
    done = []
    for g, (lo, hi, way) in sorted(doors.items()):
        axis = 0 if hi[0] - lo[0] <= hi[2] - lo[2] else 2
        near = [t for t in tris if all(min(v[i] for v in t) <= hi[i] + 80 and max(v[i] for v in t) >= lo[i] - 80 for i in range(3))]
        cols, (ox, oz, _, _) = rasterize(near, P) if near else ({}, (0, 0, 0, 0))
        floors = []
        for side in (lo[axis] - 24, hi[axis] + 24):
            q = [(lo[i] + hi[i]) / 2 for i in range(3)]
            q[axis] = side
            f = [y for _, y, wk in cols.get((int((q[0] - ox) // P["cs"]), int((q[2] - oz) // P["cs"])), ()) if wk and lo[1] - 48 <= y <= lo[1] + 64]
            if f:
                floors.append(max(f))
        if not floors:
            continue
        if way > 0:
            clear = lo[1] + way - max(floors)
            if not P["agent_height"] <= clear < HEADROOM_NOTE:
                continue
            done.append(f"{g[5:]} (clear {clear:.0f})")
        else:
            rest = hi[1] + way - max(floors)
            if rest <= 48.0:
                continue
            done.append(f"{g[5:]} ({rest:.0f} left standing)")
        info.auto_exclude.remove(g)
        info.lowered[g] = 2.0 - way if way > 0 else -way   # (a body as high as the opening does not pass: Door11, 140 clear, a Predalien)
        info.parted.append(g)
    if done:
        print(f"doors that open part of the way: {', '.join(done)}")


def in_zone(p, zones):
    return any(all(lo[i] - (70 if i == 1 else 4) <= p[i] <= hi[i] + 4 for i in range(3)) for lo, hi in zones)


def role_starts(info, starts, start_nodes, nodes, edges, swim_nodes, P):
    """Evac and Overrun: the defenders (humans) must get to the evac zone and the attackers (Aliens) to the zone, or to the
    defenders' starts when no way leads into the zone. A start that does not, while three others of its team do, is left out
    for that team's species (evac_machine: eight of the attackers' eleven starts are across the pool)."""
    human, alien = collections.defaultdict(set), collections.defaultdict(set)
    both = ("walk", "swim", "lift")
    for ea, eb, p, kind in edges:
        if kind not in ("climb", "climbdown", "spring", "hdrop") and not (
                kind == "swimout" and nodes[eb][1] - swim_nodes[ea][0] > P["swim_rim_human"]):
            human[ea].add(eb)
            if kind in both or kind == "ladder":
                human[eb].add(ea)
        if kind not in ("ladder", "spring") and getattr(p, "side", 0) != 3:
            alien[ea].add(eb)
            if kind in both:
                alien[eb].add(ea)

    def back(graph, goal):
        rev = collections.defaultdict(set)
        for k, vs in graph.items():
            for v in vs:
                rev[v].add(k)
        seen, stack = set(goal), list(goal)
        while stack:
            for nk in rev[stack.pop()]:
                if nk not in seen:
                    seen.add(nk)
                    stack.append(nk)
        return seen
    out = []
    zone = {n for n in range(len(nodes)) if in_zone(nodes[n], info.zones)}
    team = [[i for i, n in enumerate(start_nodes) if n is not None and info.teams[i][t]] for t in (0, 1)]
    good = back(human, zone)
    held = [i for i in team[0] if start_nodes[i] in good]
    info.zone_way = len(held), len(team[0]) if info.zones else 0
    if len(held) >= 3:
        out += [(starts[i], "humans", "no way from it to the evac zone") for i in team[0] if i not in held]
    else:
        zone, held = set(), team[0]
    good = back(alien, zone or {start_nodes[i] for i in held})
    can = [i for i in team[1] if start_nodes[i] in good]
    if len(can) >= 3:
        out += [(starts[i], "aliens", "no way from it to the " + ("evac zone" if zone else "defenders")) for i in team[1] if i not in can]
    return out


def drop_deep_water(spans, bounds, P, water, max_depth=72.0):
    """Floors under more than max_depth of water need swimming, which the bots do not do yet."""
    ox, oz, _, _ = bounds
    cs = P["cs"]
    out, over = {}, {}   # over: the volumes above and below each column
    for (ix, iz, k), (fy, cy) in spans.items():
        vols = over.get((ix, iz))
        if vols is None:
            x, z = ox + (ix + 0.5) * cs, oz + (iz + 0.5) * cs
            vols = over[(ix, iz)] = [(bmin[1], bmax[1]) for _, bmin, bmax in water
                                     if bmin[0] <= x <= bmax[0] and bmin[2] <= z <= bmax[2]]
        if not any(y0 - 1 <= fy < y1 - max_depth for y0, y1 in vols):
            out[(ix, iz, k)] = (fy, cy)
    return out


SWIM_K = 10000000   # span index of the first swim span in a column (the real ones count from 0)


def water_columns(water_tris, bounds, P):
    """{(ix, iz): [(bottom y, surface y), ...]}: the height each water volume fills in a grid column, from the volume's
    own faces (a volume that is not a box keeps its outline; its bounding box covers dry rooms beside it)."""
    out = collections.defaultdict(list)
    for name in sorted(water_tris):
        tris = water_tris[name]
        if not tris:
            continue
        cols, _ = rasterize(tris, P, bounds)
        for key, spans in cols.items():
            y0, y1 = min(s[0] for s in spans), max(s[1] for s in spans)
            if y1 - y0 > 1.0:
                out[key].append((y0, y1))
    return out


def drop_deep_water_cols(spans, wcols, P):
    """drop_deep_water with the volumes' real outlines (water_columns)."""
    wade = P["wade"]
    get, none = wcols.get, ()
    return {k: v for k, v in spans.items()
            if not any([y0 - 1 <= v[0] < y1 - wade for y0, y1 in get((k[0], k[1]), none)])}


def swim_spans(columns, wcols, P):
    """Floors for swimmers: in each column of a water volume, an open height (between two solids) holding more than
    'wade' of water, with 'swim_air' of air over its surface, gets a span whose floor is 'wade' under the surface (a
    swimmer's feet, as on the floor where the wading ends).
    Returns ({key: (floor, ceiling)}, {key: (bed, ceiling, surface)})."""
    wade, height = P["wade"], P["agent_height"]
    inf = float("inf")
    spans, info, same = {}, {}, {}
    for (ix, iz), ranges in wcols.items():
        gaps, prev = [], -inf
        for lo, hi, _ in columns.get((ix, iz), ()):
            if lo > prev:
                gaps.append((prev, lo))
            prev = hi if hi > prev else prev
        gaps.append((prev, inf))
        n = 0
        for w0, w1 in ranges:
            for g0, g1 in gaps:
                bed = g0 if g0 > w0 else w0
                top = g1 if g1 < w1 else w1
                # (air over the surface: a swimmer's head is out, the bots do not dive. A flooded passage is none)
                if top - bed <= wade or g1 - w1 < P["swim_air"]:
                    continue
                floor = w1 - wade
                key = (ix, iz, SWIM_K + n)
                n += 1
                v, i = (floor, g1), (bed, g1, w1)
                # one object for all the equal ones (not at 0: -0.0 and 0.0 mix)
                spans[key] = same.setdefault(v, v) if floor and g1 else v
                info[key] = same.setdefault(i, i) if bed and g1 and w1 else i
    return spans, info


def acid_ways(columns, floors, spans_all, owner, nodes, bounds, P, a, info):
    """FIX acidout: a liquid that hurts (CorrosiveFluid) is no place to go to and has no waypoints. A bot that fell in had no way out: it swam
    on the spot until it died or was taken away as off the graph (UMP3 sniperzone 2: 6 a match; dm-deck16][, kotor_2_malachor, dm_xenocortex).
    A player swims to the bank. So such a pool gets waypoints of its own, on their own lines, with ways between them and out of it, none in:
    'an <k> <x> <feet y> <z> <surface y> <bed y>': waypoint k of the pools, numbered from 0;
    'al <a> <b> <x> <y> <z> swim' = both ways between two of them, 'al <a> <b> <point> out|swimout|jump' = one way to waypoint b of the graph
    (on foot, by the jump at the surface, by a jump), 'al <a> <b> <point> climb|swimclimb <wall point's height> <foot> <top> <normal>': an Alien up the wall, from a floor or by a jump out of it.
    floors: the spans the hazard volumes took away; owner, nodes: the finished graph's. Returns the lines."""
    parts = {"liquid_" + n: [] for n in info.acid}
    load_obj(a.obj, collect=parts, only=())
    acols = water_columns(parts, bounds, P)
    wade, cs = P["wade"], P["cs"]
    wet, swim = swim_spans(columns, acols, P)
    wet = {(x, z, n + 500): v for (x, z, n), v in wet.items()}       # (plain water in the same column has the first ones)
    swim = {(x, z, n + 500): v for (x, z, n), v in swim.items()}
    top = {}
    for k, v in floors.items():
        for y0, y1 in acols.get((k[0], k[1]), ()):
            if y0 - 1 <= v[0] < y1 and y1 - v[0] <= wade:
                top[k] = y1
    acid = {**{k: floors[k] for k in top}, **wet}
    if not acid:
        return ()
    near = {(k[0] + i, k[1] + j) for k in acid for i in range(-3, 4) for j in range(-3, 4)}
    local = {k: v for k, v in spans_all.items() if (k[0], k[1]) in near}
    local.update(acid)
    by_col = floor_columns(local)
    outs = collections.defaultdict(set)
    adj, _, jumps = link(local, P, by_col, freeze=True, swim=swim, swimouts=outs)
    adj = collections.defaultdict(tuple, adj)
    within = {k: tuple(n for n in adj[k] if n in acid) for k in acid}
    inner = set(erode(acid, collections.defaultdict(tuple, within), P))
    # a pool with no room for the erosion keeps its cells
    done = set()
    for k in acid:
        if k not in done:
            piece, stack = {k}, [k]
            while stack:
                for n in within[stack.pop()]:
                    if n not in piece:
                        piece.add(n)
                        stack.append(n)
            done |= piece
            if not piece & inner:
                inner |= piece
    big = dict(P, seed_every=P["seed_every"] * 2) if len(inner) > 16000 else P
    keys = {k: acid[k] for k in inner}
    pools, ways, area, _ = cluster(keys, within, {}, big, bounds, swim=swim)
    at = lambda k: (bounds[0] + (k[0] + 0.5) * cs, local[k][0], bounds[1] + (k[1] + 0.5) * cs)
    # in the middle of a narrow way: a Drone swam against the corners of sniperzone 2's pillars, 64 apart, with the point 11 beside the middle
    here = {(k[0], k[1]) for k in acid}
    free, ring = {}, [(i, j) for i in range(-2, 3) for j in range(-2, 3)]

    def room(c):
        if c not in free:
            free[c] = min((i * i + j * j for i, j in ring if (c[0] + i, c[1] + j) not in here), default=9)
        return free[c]

    def middle(p):
        c0 = int((p[0] - bounds[0]) // cs), int((p[2] - bounds[1]) // cs)
        best, c = room(c0), c0
        if best >= 9:
            return p
        for i, j in ((i, j) for i in range(-2, 3) for j in range(-2, 3)):
            d = c0[0] + i, c0[1] + j
            if (room(d), -abs(i) - abs(j)) > (best, -abs(c[0] - c0[0]) - abs(c[1] - c0[1])) and all((c0[0] + round(i * t / 4), c0[1] + round(j * t / 4)) in here for t in range(5)):
                best, c = room(d), d
        side = lambda i, j: (room((c[0] + i, c[1] + j)) == best) - (room((c[0] - i, c[1] - j)) == best)     # (an even number of cells)
        return (p[0] + (c[0] - c0[0] + side(1, 0) / 2) * cs, p[1], p[2] + (c[1] - c0[1] + side(0, 1) / 2) * cs)

    pools = [middle(p) for p in pools]
    ways = [(x, y, middle(p), w) for x, y, p, w in ways]
    acid_kept = kept_finder(within, keys, P)
    del KEPT[:]
    dry = {k: v for k, v in local.items() if k in owner}
    dry_kept = kept_finder(adj, dry, P)
    del KEPT[:]
    best = {}
    for k in acid:
        out = [(n, "out") for n in adj[k] if n not in acid]
        out += [(n, "swimout") for n in outs.get(k, ()) if n not in acid]
        out += [(n, "jump") for n in jumps.get(k, ()) if n not in acid]
        for n, kind in out:
            s, t = acid_kept(k), dry_kept(n)
            if s is None or t is None:
                continue
            p = at(t if kind == "out" else s)
            pair = area[s], owner[t], kind
            d = math.dist(pools[pair[0]], p) + math.dist(p, nodes[pair[1]])
            if pair not in best or d < best[pair][0]:
                best[pair] = d, p, ""
    # an Alien takes hold of the wall in its jump out of the water (as 'swimclimb'); from a floor it wades on it climbs
    pairs = [(lo, hi) for lo, hi in climb_pairs(local, P, by_col=by_col) if lo in acid and hi not in acid and
             (local[lo][0] == swim[lo][2] - wade and (local[hi][0] - swim[lo][2] > P["swim_exit"] or swim[lo][2] - swim[lo][0] < SWIM_STAND)
              if lo in swim else top[lo] - local[lo][0] <= 32.0)]
    if pairs:   # (a deck over the pool has no wall down to it: sniperzone 2's bridges)
        bare, gappy = bare_pairs(pairs, columns, local, P)
        pairs = [c for c in pairs if c not in bare and c not in gappy]
    if pairs and FIX["slick"]:
        faces = load_obj(a.obj, a.exclude_groups, r"^(?!(invisible_)?solid_nowallwalk$)", info.auto_exclude, info.lowered)
        if faces:
            rest = load_obj(a.obj, a.exclude_groups, a.exclude_materials[:-2] + r"|(invisible_)?solid_nowallwalk)$"
                            if a.exclude_materials.endswith(")$") else a.exclude_materials, info.auto_exclude, info.lowered)
            slick = slick_pairs(pairs, faces, rest, local, bounds, P)
            pairs = [c for c in pairs if c not in slick]
    n0 = len(nodes)
    both = collections.defaultdict(tuple, {k: within[k] if k in acid else tuple(n for n in adj[k] if n not in acid) for k in local})
    whose = {**{k: owner[k] for k in dry}, **{k: n0 + n for k, n in area.items()}}
    deep = {n: swim[k][2] for k, n in area.items() if k in swim}     # waypoints one swims at: their surface
    for ea, eb, p, kind in climb_links(pairs, local, both, whose, local, whose, list(nodes) + pools, bounds, P):
        if kind == "climb" and ea >= n0 and eb < n0:
            afloat = ea - n0 in deep
            lo = min(deep[ea - n0] + SWIM_GRIP, p[1]) if afloat else p[1]
            best[ea - n0, eb, "swimclimb" if afloat else kind] = 0.0, tuple(p), f" {lo:.1f} " + " ".join(f"{c:.2f}" if i >= 6 else f"{c:.1f}" for i, c in enumerate((*p.foot, *p.top, *p.normal)))
    del KEPT[:]
    # the pools' waypoints that lead out
    back = collections.defaultdict(set)
    for x, y, _, _ in ways:
        back[x].add(y)
        back[y].add(x)
    # (dm_castaway's sea: 48,556 of them, up to 28,000 from the shore, more than the map's own)
    leads = {x: 0.0 for x, _, _ in best}
    heap = [(0.0, x) for x in sorted(leads)]
    while heap:
        d, x = heapq.heappop(heap)
        if d > leads[x]:
            continue
        for n in back[x]:
            e = d + math.dist(pools[x], pools[n])
            if e <= ACID_FAR and e < leads.get(n, 1e18):
                leads[n] = e
                heapq.heappush(heap, (e, n))
    num = {n: i for i, n in enumerate(sorted(leads))}
    info_of = {}
    for k, n in area.items():
        if n not in info_of or k in swim:
            info_of[n] = (swim[k][2], swim[k][0]) if k in swim else (top[k], local[k][0])
    lines = [f"an {num[n]} {pools[n][0]:.1f} {pools[n][1]:.1f} {pools[n][2]:.1f} {info_of[n][0]:.1f} {info_of[n][1]:.1f}" for n in sorted(leads)]
    lines += [f"al {num[x]} {num[y]} {p[0]:.1f} {p[1]:.1f} {p[2]:.1f} swim" for x, y, p, _ in ways if x in num and y in num]
    lines += [f"al {num[x]} {y} {p[0]:.1f} {p[1]:.1f} {p[2]:.1f} {kind}{more}" for (x, y, kind), (_, p, more) in sorted(best.items())]
    print(f"liquids that hurt: {info.acid[:8]}, {len(acid)} cells, waypoints {len(leads)} of {len(pools)}, ways out "
          f"{dict(collections.Counter(kind for _, _, kind in best))}")
    return lines


def drop_harms(spans, bounds, P, harms, obj):
    """The floors in a volume that kills go. One that is no box counts by its own shape: a lava round three islands."""
    ox, oz, _, _ = bounds
    cs = P["cs"]
    vols = collections.defaultdict(list)     # {column: [(from, to), ...]}
    shapes = {("volume_" + n).replace(" ", "_"): [] for n, _, _, box in harms if not box}
    if shapes:
        load_obj(obj, only=shapes)
    for n, lo, hi, box in harms:
        tris = shapes.get(("volume_" + n).replace(" ", "_")) if not box else None
        if not tris:
            for ix in range(int((lo[0] - ox) // cs), int((hi[0] - ox) // cs) + 1):
                for iz in range(int((lo[2] - oz) // cs), int((hi[2] - oz) // cs) + 1):
                    vols[ix, iz].append((lo[1], hi[1]))
            continue
        cuts = collections.defaultdict(list)
        for a, b, c in tris:
            d = (b[2] - c[2]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[2] - c[2])
            if abs(d) < 1e-6:
                continue
            for ix in range(int((min(a[0], b[0], c[0]) - ox) // cs), int((max(a[0], b[0], c[0]) - ox) // cs) + 1):
                for iz in range(int((min(a[2], b[2], c[2]) - oz) // cs), int((max(a[2], b[2], c[2]) - oz) // cs) + 1):
                    x, z = ox + (ix + 0.5) * cs + 0.13, oz + (iz + 0.5) * cs + 0.29   # (off the triangles' own edges)
                    u = ((b[2] - c[2]) * (x - c[0]) + (c[0] - b[0]) * (z - c[2])) / d
                    v = ((c[2] - a[2]) * (x - c[0]) + (a[0] - c[0]) * (z - c[2])) / d
                    if u >= 0 and v >= 0 and u + v <= 1:
                        cuts[ix, iz].append(u * a[1] + v * b[1] + (1 - u - v) * c[1])
        for c, ys in cuts.items():
            ys.sort()
            vols[c] += zip(ys[::2], ys[1::2])
    return {k: v for k, v in spans.items()
            if not any(y0 - P["agent_height"] <= v[0] <= y1 for y0, y1 in vols.get((k[0], k[1]), ()))}


def drop_hazards(spans, bounds, P, hazards):
    ox, oz, _, _ = bounds
    cs = P["cs"]
    out, last, vols = {}, None, ()
    for key, v in spans.items():
        ix, iz, _ = key
        if last != (ix, iz):    # vols: the volumes above and below this column
            last = (ix, iz)
            x, z = ox + (ix + 0.5) * cs, oz + (iz + 0.5) * cs
            vols = [(bmin[1], bmax[1]) for _, bmin, bmax in hazards
                    if bmin[0] <= x <= bmax[0] and bmin[2] <= z <= bmax[2]]
        if not vols or not any(y0 - P["agent_height"] <= v[0] <= y1 for y0, y1 in vols):
            out[key] = v
    return out


class CabinPortal(tuple):
    """The point in a lift's cabin at the start of a ride, plus the floor points beside it at both ends."""


def cabin_floor(obj, name):
    """The floor inside a hollow door (a lift's cabin): the lower side of the largest gap over its middle, or None."""
    group = name.replace(" ", "_") if FIX["spaces"] else name
    tris = load_obj(obj, r"^(?!door_" + re.escape(group) + r"$)")
    if not tris:
        return None
    xs, zs = [v[0] for t in tris for v in t], [v[2] for t in tris for v in t]
    x, z = (min(xs) + max(xs)) / 2 + 1.3, (min(zs) + max(zs)) / 2 + 2.1
    ys = []
    for a, b, c in tris:
        d = (b[2] - c[2]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[2] - c[2])
        if abs(d) < 1e-6:
            continue
        u = ((b[2] - c[2]) * (x - c[0]) + (c[0] - b[0]) * (z - c[2])) / d
        v = ((c[2] - a[2]) * (x - c[0]) + (a[0] - c[0]) * (z - c[2])) / d
        if u >= 0 and v >= 0 and u + v <= 1:
            ys.append(u * a[1] + v * b[1] + (1 - u - v) * c[1])
    ys.sort()
    gap = max(((hi - lo, lo) for lo, hi in zip(ys, ys[1:])), default=(0, 0))
    return gap[1] if gap[0] >= 120 else None


class LadderPortal(tuple):
    """The (x, y, z) climb point of a ladder edge, plus where to stand at its foot and where to step off at
    its top (floor positions). Unpacks like a plain portal tuple."""

    def __new__(cls, portal, foot, top):
        obj = super().__new__(cls, portal)
        obj.foot, obj.top = foot, top
        obj.door, obj.side = None, False    # the hatch on the way; found by the wider rules
        return obj


FLAPS = {}   # hatches that swing about an x axis: name -> (min, max) of the open slab


def open_flap(bmin, bmax, pivot, angle):
    """Where a slab stands once it has swung by 'angle' degrees about an x axis through 'pivot' (+: its -z side goes up)."""
    t, ys, zs = math.radians(angle), [], []
    for y in (bmin[1], bmax[1]):
        for z in (bmin[2], bmax[2]):
            dy, dz = y - pivot[1], z - pivot[2]
            ys.append(pivot[1] + dy * math.cos(t) - dz * math.sin(t))
            zs.append(pivot[2] + dy * math.sin(t) + dz * math.cos(t))
    return (bmin[0], min(ys), min(zs)), (bmax[0], max(ys), max(zs))


def flap_free(sx, sz, stand, y0, height, r=22.0):
    """No open flap in the way of a body that climbs at sx, sz from y0 and steps off to 'stand'."""
    for a, b in FLAPS.values():
        if b[1] <= y0 or a[1] >= stand[1] + height:
            continue
        for k in range(9):
            x, z = sx + (stand[0] - sx) * k / 8.0, sz + (stand[2] - sz) * k / 8.0
            if a[0] - r < x < b[0] + r and a[2] - r < z < b[2] + r and (k == 0 or b[1] > stand[1]):
                return False
    return True


def ladder_links(spans, bounds, P, owner, comp, ladders, columns=None, doors=None, tiers=1, falls=None, body=None, curtains=()):
    """For each ladder volume, link the waypoint at its foot with the one at its top (two-way 'ladder' edges).

    With 'columns' (the solid intervals per grid cell), a link needs a free vertical shaft inside the ladder
    box, from the foot floor to standing height above the top floor, with a floor waypoint next to it at
    both ends; the edge then records the shaft position and both stand points. Ladders that end under a
    ceiling, or whose top is behind a wall, get no link (bots would hang on them)."""
    ox, oz, _, _ = bounds
    cs = P["cs"]
    H = P["agent_height"]
    edges, report = [], []

    def solid_overlap(ix, iz, y0, y1, landing=None):
        for lo, hi, _ in columns.get((ix, iz), ()):
            # the floor the climber steps onto at the top (a slab at the landing height beside the shaft) is not
            # in the way: the body passes its edge and the feet reach it (evac_colony: both ladders had no link)
            if landing is not None and abs(lo - landing) <= P["climb"] and abs(hi - landing) <= P["climb"]:
                continue
            if hi > y0 and lo < y1:
                return True
        return False

    clear_memo = {}

    def shaft_clear(jx, jz, y0, y1, landing=None):
        key = (jx, jz, y0, y1, landing)
        res = clear_memo.get(key)
        if res is None:
            res = clear_memo[key] = shaft_free(jx, jz, y0, y1, landing)
        return res

    def shaft_free(jx, jz, y0, y1, landing):
        # a character centred on grid corner (jx, jz) covers the 2x2 cells around it
        cells = [(ix, iz) for ix in (jx - 1, jx) for iz in (jz - 1, jz)]
        if any(solid_overlap(ix, iz, y0, y1, landing) for ix, iz in cells):
            return False
        # a landing slab over all four cells caps the shaft (a ladder under a closed floor)
        return landing is None or not all(solid_overlap(ix, iz, y0, y1) for ix, iz in cells)

    def path_clear(x0, z0, x1, z1, y0, y1):
        # the character's width counts: at each sample, the 2x2 cells around the nearest grid corner
        n = max(1, int(math.hypot(x1 - x0, z1 - z0) / 8.0))
        for s in range(n + 1):
            t = s / n
            x, z = x0 + (x1 - x0) * t, z0 + (z1 - z0) * t
            if not shaft_clear(int(round((x - ox) / cs)), int(round((z - oz) / cs)), y0, y1):
                return False
        return True

    comp_size = collections.Counter(comp.values())
    by_col = collections.defaultdict(list)     # (place in 'spans', floor, key) per column
    if ladders:
        m = max([128.0] + [T["reach"] for T in LADDER_TIERS])      # the farthest a floor is looked for (slanted: 120)
        close = {(ix, iz) for _, bmin, bmax in ladders
                 for ix in range(int((bmin[0] - m - ox) / cs) - 3, int((bmax[0] + m - ox) / cs) + 4)
                 for iz in range(int((bmin[2] - m - oz) / cs) - 3, int((bmax[2] + m - oz) / cs) + 4)}
        for n, (key, (fy, _)) in enumerate(spans.items()):
            if (key[0], key[1]) in close:
                by_col[(key[0], key[1])].append((n, fy, key))
        del close

    def slope_clear(x, z, y, top):
        """Climbing along the stair (hook 'ladderslant'): the body moves up and across at the same speed, the stair pushing
        it up; it needs its height free all the way."""
        n = max(1, int(math.hypot(top[0] - x, top[2] - z) / 8.0))
        for s in range(n + 1):
            px, pz = x + (top[0] - x) * s / n, z + (top[2] - z) * s / n
            jx, jz = int(round((px - ox) / cs)), int(round((pz - oz) / cs))
            solid = [e for ix in (jx - 1, jx) for iz in (jz - 1, jz) for e in columns.get((ix, iz), ())]
            if s:
                y = min(y + 8.0, max(y, top[1] + 16.0))
            for lo, hi, _ in sorted(solid):
                if lo < y + 24.0 and hi > y:
                    if hi - y > (64.0 if FIX["lean"] else 40.0):       # a wall, not the stair
                        return False
                    y = hi
            if any(lo < y + H and hi > y for lo, hi, _ in solid):
                return False
        # (steeper than 45 degrees and no stair that pushed the body up: the rest is a straight climb)
        return not FIX["lean"] or y > top[1] - 24.0 or not any(lo < top[1] + H and hi > y for lo, hi, _ in solid)

    def rubs(foot, top):
        """How often a body on the straight line from the foot to the top of a leaning ladder meets something solid (UMP3
        dm_worx: a cable along the ladder's right side, a Predator hung on it for a minute)."""
        n, hits = max(1, int(math.hypot(top[0] - foot[0], top[2] - foot[2]) / 8.0)), 0
        for s in range(1, n):
            x, y, z = (foot[i] + (top[i] - foot[i]) * s / n for i in range(3))
            hits += any(lo < y + H - 8.0 and hi > y + 24.0
                        for ix in range(int((x - 15.0 - ox) // cs), int((x + 15.0 - ox) // cs) + 1)
                        for iz in range(int((z - 15.0 - oz) // cs), int((z + 15.0 - oz) // cs) + 1)
                        for lo, hi, _ in columns.get((ix, iz), ()))
        return hits

    def slanted(bmin, bmax):
        """A ladder leaning over a steep stair (Black Wraiths' maps: a 64-wide volume 160 long and 320 high): the foot is
        at one end of the box and the top at the other, so no vertical shaft joins them inside it. The bot leaves the
        foot at the low end and steps off past the high end; both the vertical way over the foot and the level way
        over the stair to the top must be free."""
        long = 0 if bmax[0] - bmin[0] > bmax[2] - bmin[2] else 2
        length, width = bmax[long] - bmin[long], bmax[2 - long] - bmin[2 - long]
        if length < 100 or length < 1.4 * width or length > (500 if FIX["lean"] else 400) or bmax[1] - bmin[1] < length:
            return None
        mid = (bmin[2 - long] + bmax[2 - long]) / 2
        best = None
        for low, out in ((bmin[long], -1), (bmax[long], 1)):      # the end where the foot may be, and its way out
            high = bmin[long] + bmax[long] - low
            feet, tops = [], []
            for dl in range(-56, 121, 8):
                for dw in (-16, 0, 16):
                    for end, sign, res in ((low, out, feet), (high, -out, tops)):
                        q = [0.0, 0.0]
                        q[long // 2], q[1 - long // 2] = end + sign * dl, mid + dw
                        col = (int((q[0] - ox) / cs), int((q[1] - oz) / cs))
                        for _, fy, key in by_col.get(col, ()):
                            if owner.get(key) is None:
                                continue
                            if (bmin[1] - 72 <= fy <= bmin[1] + 48 if res is feet else bmax[1] - 112 <= fy <= bmax[1] + 16):
                                x, z = ox + (key[0] + 0.5) * cs, oz + (key[1] + 0.5) * cs
                                res.append((key, (x, fy, z)))
            feet, tops = list(dict.fromkeys(feet)), list(dict.fromkeys(tops))
            for foot in feet:
                jx, jz = int(round((foot[1][0] - ox) / cs)), int(round((foot[1][2] - oz) / cs))
                sx, sz = ox + jx * cs, oz + jz * cs
                for top in tops:
                    if owner[foot[0]] == owner[top[0]] or top[1][1] - foot[1][1] <= P["climb"]:
                        continue
                    d = math.hypot(top[1][0] - sx, top[1][2] - sz)
                    score = d - 0.001 * min(comp_size.get(comp.get(foot[0]), 0), 20000) \
                        - 0.001 * min(comp_size.get(comp.get(top[0]), 0), 20000)
                    if best is not None and score >= best[0]:
                        continue
                    if FIX["ladrub"]:
                        score += 8.0 * rubs(foot[1], top[1])
                        if best is not None and score >= best[0]:
                            continue
                    if (shaft_clear(jx, jz, foot[1][1] + P["climb"], top[1][1] + H)
                            and path_clear(sx, sz, top[1][0], top[1][2], top[1][1] + P["climb"], top[1][1] + H)
                            or SLANT and slope_clear(sx, sz, foot[1][1], top[1])):
                        best = (score, (sx, sz), foot, top)
        return best

    across = {}       # (FIX ladgap) ladder box -> its floor levels that are left out
    joined = set()    # waypoint pairs the links join
    merged = {}       # walk areas the ladder links join so far (union-find)

    def area(c):
        while merged.get(c, c) != c:
            c = merged[c]
        return c
    for name, bmin, bmax, tier in [l + (t,) for t in range(tiers if columns is not None else 1) for l in ladders]:
        T = LADDER_TIERS[tier]
        reach = T["reach"]
        cx, cz = (bmin[0] + bmax[0]) / 2, (bmin[2] + bmax[2]) / 2

        # every floor level you can step onto along the ladder: the foot, intermediate landings, the top
        levels = {}  # rounded floor height -> list of (span key, world pos)
        clear_memo.clear()
        ix0, ix1 = int((bmin[0] - reach - ox) / cs) - 2, int((bmax[0] + reach - ox) / cs) + 2
        iz0, iz1 = int((bmin[2] - reach - oz) / cs) - 2, int((bmax[2] + reach - oz) / cs) + 2
        if (ix1 - ix0 + 1) * (iz1 - iz0 + 1) < len(by_col):
            cols = [c for c in ((ix, iz) for ix in range(ix0, ix1 + 1) for iz in range(iz0, iz1 + 1)) if c in by_col]
        else:
            cols = [c for c in by_col if ix0 <= c[0] <= ix1 and iz0 <= c[1] <= iz1]
        for _, fy, (ix, iz, k) in sorted(e for c in cols for e in by_col[c]):
            if owner.get((ix, iz, k)) is None:
                continue
            x, z = ox + (ix + 0.5) * cs, oz + (iz + 0.5) * cs
            if not (bmin[0] - reach <= x <= bmax[0] + reach and bmin[2] - reach <= z <= bmax[2] + reach):
                continue
            if not (bmin[1] - T["low"] <= fy <= bmax[1] + 48):
                continue
            levels.setdefault(int(round(fy / 48.0)), []).append(((ix, iz, k), (x, fy, z)))
        ordered = [levels[l] for l in sorted(levels) if not tier or l not in across.get((tuple(bmin), tuple(bmax)), ())]
        linked, refused, low, first = [], [], [0], len(edges)
        if columns is None:
            for lows, highs in zip(ordered, ordered[1:]):
                lo = min(lows, key=lambda s: (s[1][0] - cx) ** 2 + (s[1][2] - cz) ** 2)
                hi = min(highs, key=lambda s: (s[1][0] - cx) ** 2 + (s[1][2] - cz) ** 2)
                if owner[lo[0]] != owner[hi[0]] and hi[1][1] - lo[1][1] > P["climb"]:
                    edges.append((owner[lo[0]], owner[hi[0]], (cx, (lo[1][1] + hi[1][1]) / 2, cz), "ladder"))
                    linked.append(f"{lo[1][1]:.0f}->{hi[1][1]:.0f}")
        else:
            jx0, jx1 = int(math.ceil((bmin[0] - T["margin"] - ox) / cs)), int(math.floor((bmax[0] + T["margin"] - ox) / cs))
            jz0, jz1 = int(math.ceil((bmin[2] - T["margin"] - oz) / cs)), int(math.floor((bmax[2] + T["margin"] - oz) / cs))
            shafts = [(jx, jz, ox + jx * cs, oz + jz * cs) for jx in range(jx0, jx1 + 1) for jz in range(jz0, jz1 + 1)]

            grids = []      # per level: its floors by column, with their place in the level
            for group in ordered:
                grid = collections.defaultdict(list)
                for n, e in enumerate(group):
                    grid[(e[0][0], e[0][1])].append((n, e))
                grids.append(grid)
            stand_memo = {}
            wide = int(T["stand"] / cs) + 1

            def stand_points(level, jx, jz, sx, sz):
                # floors of a level you can walk to in a straight line from the shaft, at stepping height
                key = (level, jx, jz)
                res = stand_memo.get(key)
                if res is None:
                    grid = grids[level]
                    near = [e for ix in range(jx - wide, jx + wide + 1) for iz in range(jz - wide, jz + wide + 1)
                            for e in grid.get((ix, iz), ())]
                    near.sort(key=lambda e: e[0])
                    # (a one-way sheet between them: not both ways, so no end of a ladder. UMP3 lc_weyland-yutani_station:
                    # the hollow of a wall behind its sheet was a landing on the way, and the bots pushed against the sheet)
                    res = stand_memo[key] = [s for _, s in near if math.hypot(s[1][0] - sx, s[1][2] - sz) <= T["stand"]
                                             and path_clear(sx, sz, s[1][0], s[1][2], s[1][1] + P["climb"], s[1][1] + H)
                                             and not any(crosses(c, (sx, s[1][1], sz), s[1]) for c in curtains)]
                return res

            def pick(cands, sx, sz):
                # prefer the floor of the larger walk area (not a pipe or a ledge beside the ladder), then the nearest
                return min(cands, key=lambda s: (-comp_size.get(comp.get(s[0]), 0), math.hypot(s[1][0] - sx, s[1][2] - sz)))

            pass_memo, walled = {}, set()

            def passable(stand, cands, sx, sz):
                # that floor, or the nearest like it, a body gets to from the shaft past the map's very triangles; 1 = rubbing, 2 = none
                res = pass_memo.get((stand[0], sx, sz))
                if res is None:
                    x, y, z = stand[1]
                    like = [c for c in cands if comp.get(c[0]) == comp.get(stand[0]) and abs(c[1][1] - y) <= 8.0]
                    like.sort(key=lambda c: (c[0] != stand[0], math.hypot(c[1][0] - sx, c[1][2] - sz)))
                    # (rubbing along the frame is half as bad as the frame in the middle of the way: the body slides past it)
                    res = next(((c, k) for k, half in ((0, None), (1, 6.0)) for c in like[:16]
                                if body.clear((sx, c[1][1], sz), c[1], half)), (stand, 2))
                    pass_memo[stand[0], sx, sz] = res
                return res

            # each level links to the nearest higher level the shaft really leads to (landings that are not
            # reachable from the shaft are skipped; a shaft capped by a ceiling links nothing above it)
            if LADDER_DEBUG:
                print(f"  ladder {name} box {[round(v) for v in bmin]}..{[round(v) for v in bmax]}, {len(shafts)} shafts, "
                      f"levels {[(round(g[0][1][1]), len(g)) for g in ordered]}")
            if tier:    # per level: the walk areas it could join
                places = [{comp.get(e[0]) for e in group} for group in ordered]
                places = [{c for c in cs_ if comp_size.get(c, 0) >= 16} for cs_ in places]
            leave = set()
            if FIX["ladgap"] and not tier and len(ordered) > 2:
                # A shelf beside the ladder with a gap between is no landing on the way when the ladder leads past it to the next
                # floor (UMP3 rc_devils_reach_station: a shelf of a store 76 from the climber's middle, 336 over its floor: bots
                # stepped off to it and back, 2 of 14 ways up ended at the top): nobody reaches it but by a leap off the ladder
                def floors(level, jx, jz, sx, sz):
                    return [s for s in stand_points(level, jx, jz, sx, sz) if math.hypot(s[1][0] - sx, s[1][2] - sz) <= 48.0]
                for m in range(1, len(ordered) - 1):
                    if (max(comp_size.get(comp.get(e[0]), 0) for e in ordered[m]) >= 256
                            or any(floors(m, *s) for s in shafts)):
                        continue
                    if any(shaft_clear(s[0], s[1], f[0][1][1] + P["climb"], t[0][1][1] + H, t[0][1][1])
                           for s in shafts for lo in range(m) if lo not in leave for f in (floors(lo, *s),) if f
                           for hi in range(m + 1, len(ordered)) for t in (floors(hi, *s),) if t):
                        leave.add(m)
                if leave:
                    across[tuple(bmin), tuple(bmax)] = {sorted(levels)[m] for m in leave}
                    linked.append("across a gap, left out: " + ", ".join(f"{ordered[m][0][1][1]:.0f}" for m in sorted(leave)))
            for i in range(len(ordered) - 1):
                if i in leave:
                    continue
                best = None
                for j in range(i + 1, len(ordered)):
                    if j in leave:
                        continue
                    if tier and not LADDER_DEBUG and (not places[i] or not places[j] or
                                                      len({area(c) for c in places[i] | places[j]}) < 2):
                        continue
                    why = collections.Counter()
                    for jx, jz, sx, sz in shafts:
                        # outside the world's walls nothing is solid: no shaft there (evac_machine: the wider margin went
                        # through the wall behind the ladder and the bots pushed against it)
                        if tier and FIX["void"] and not all(columns.get((ix, iz)) for ix in (jx - 1, jx) for iz in (jz - 1, jz)):
                            why["outside the world"] += 1
                            continue
                        feet = stand_points(i, jx, jz, sx, sz)
                        tops = stand_points(j, jx, jz, sx, sz) if feet else ()
                        if not feet or not tops:
                            why["no foot" if not feet else "no top"] += 1
                            continue
                        if FLAPS:
                            tops = [t for t in tops if flap_free(sx, sz, t[1], feet[0][1][1] + P["climb"], H)]
                            if not tops:
                                why["an open flap"] += 1
                                continue
                        foot, top = pick(feet, sx, sz), pick(tops, sx, sz)
                        if tier == 2 and not bmin[1] - T["low"] <= foot[1][1] < bmin[1] - 32:
                            why["no ladder over the head"] += 1
                            continue
                        if top[1][1] - foot[1][1] <= P["climb"] or owner[foot[0]] == owner[top[0]]:
                            why["same waypoint or step"] += 1
                            continue
                        # the wider rules: only between walk areas no link joins yet, neither a ledge of a few cells
                        if tier and (area(comp.get(foot[0])) == area(comp.get(top[0])) or
                                     min(comp_size.get(comp.get(foot[0]), 0), comp_size.get(comp.get(top[0]), 0)) < 16):
                            why["joined already or a ledge"] += 1
                            continue
                        # 16 units above the head at the top, or none: a 128-high corridor takes the 120-high body
                        # (UMP3 9thcmd_evac_subway_beta); the roomier shaft wins
                        room = 16 if shaft_clear(jx, jz, foot[1][1] + P["climb"], top[1][1] + H + 16, top[1][1]) else 0
                        if not room and not shaft_clear(jx, jz, foot[1][1] + P["climb"], top[1][1] + H, top[1][1]):
                            why["shaft blocked"] += 1
                            if LADDER_DEBUG and why["shaft blocked"] == 1:
                                hits = [(round(lo), round(hi)) for ix in (jx - 1, jx) for iz in (jz - 1, jz)
                                        for lo, hi, _ in columns.get((ix, iz), ())
                                        if hi > foot[1][1] + P["climb"] and lo < top[1][1] + H + 16]
                                print(f"    shaft {sx:.0f},{sz:.0f} {foot[1][1]:.0f}->{top[1][1]:.0f} blocked by {hits[:6]}")
                            continue
                        # the way off it past a door frame thinner than a cell (UMP3 rc_devils_reach_station: a wall of 8 beside
                        # the opening; bots came out by sliding along it and pushed against it on the way back)
                        jamb = 0.0
                        if body:
                            (foot, f0), (top, t0) = passable(foot, feet, sx, sz), passable(top, tops, sx, sz)
                            jamb = 250.0 * max(f0, t0)
                            if jamb >= 500.0:
                                walled.add((sx, sz, foot[0], top[0]))
                        score = (jamb + math.hypot(foot[1][0] - sx, foot[1][2] - sz) + math.hypot(top[1][0] - sx, top[1][2] - sz)
                                 + 0.25 * math.hypot(sx - cx, sz - cz))
                        if TIGHT:   # a body past the ladder's own box rubs the frame (UMP3 dm_overwatch: 3 units, stuck)
                            r = P["agent_radius"]
                            score += 4.0 * sum(max(0.0, bmin[i] - (v - r)) + max(0.0, v + r - bmax[i]) for i, v in ((0, sx), (2, sz)))
                        # a shaft through the landing's edge leaves the body standing on it or hung under it (UMP3:
                        # 17 of 23 such links had stuck bots, 0 of 82 clear ones): only when there is no clear one
                        if not shaft_clear(jx, jz, foot[1][1] + P["climb"], top[1][1] + H + room):
                            score += 1000.0
                        if not room:
                            score += 2000.0
                        if best is None or score < best[0]:
                            best = (score, (sx, sz), foot, top)
                    if LADDER_DEBUG:
                        print(f"    level {ordered[i][0][1][1]:.0f} -> {ordered[j][0][1][1]:.0f}: "
                              f"{'linked' if best else dict(why)}")
                    if best is not None:
                        break
                ylo = ordered[i][0][1][1]
                if best is None:
                    refused.append(f"{ylo:.0f}->up")
                    continue
                sc, (sx, sz), foot, top = best
                if tier and (owner[foot[0]], owner[top[0]]) in joined:
                    continue
                low[0] += sc >= 2000.0
                portal = LadderPortal((sx, (foot[1][1] + top[1][1]) / 2, sz), foot[1], top[1])
                portal.side = tier
                # (the shaft goes through the landing's edge, and the walk areas it joins)
                portal.rim = sc % 2000.0 >= 1000.0
                portal.walled = (sx, sz, foot[0], top[0]) in walled      # no way from the shaft to a landing but through a wall
                portal.joins = comp.get(foot[0]), comp.get(top[0])
                # the hatch the climb goes through: over the shaft or the way off it, between the two floors
                for dname, (dmin, dmax, _, _) in (doors or {}).items():
                    if (dmin[1] <= top[1][1] + H and dmax[1] >= foot[1][1] + P["climb"] and any(
                            dmin[0] - 16 <= x <= dmax[0] + 16 and dmin[2] - 16 <= z <= dmax[2] + 16
                            for x, z in ((sx, sz), ((sx + top[1][0]) / 2, (sz + top[1][2]) / 2)))):
                        portal.door = dname
                        break
                edges.append((owner[foot[0]], owner[top[0]], portal, "ladder"))
                joined.add((owner[foot[0]], owner[top[0]]))
                if area(comp.get(foot[0])) != area(comp.get(top[0])):
                    merged[area(comp.get(foot[0]))] = area(comp.get(top[0]))
                linked.append(f"{foot[1][1]:.0f}->{top[1][1]:.0f} at {sx:.0f},{sz:.0f}" +
                              (f" through {portal.door}" if portal.door else ""))
        if columns is not None and not linked and not tier:
            best = slanted(bmin, bmax)
            for _, lo, hi in ladders:
                # an upright ladder that goes on as a leaning one (dm_bw.alley+4years): the two boxes as one climb
                if best is None and lo is not bmin and all(lo[i] <= bmax[i] + 16 and hi[i] >= bmin[i] - 16 for i in range(3)):
                    best = slanted([min(bmin[i], lo[i]) for i in range(3)], [max(bmax[i], hi[i]) for i in range(3)])
            if best is not None and (owner[best[2][0]], owner[best[3][0]]) not in {e[:2] for e in edges}:
                _, (sx, sz), foot, top = best
                edges.append((owner[foot[0]], owner[top[0]],
                              LadderPortal((sx, (foot[1][1] + top[1][1]) / 2, sz), foot[1], top[1]), "ladder"))
                joined.add((owner[foot[0]], owner[top[0]]))
                merged_a, merged_b = area(comp.get(foot[0])), area(comp.get(top[0]))
                if merged_a != merged_b:
                    merged[merged_a] = merged_b
                linked.append(f"SLANTED {foot[1][1]:.0f}->{top[1][1]:.0f} at {sx:.0f},{sz:.0f}")
                refused = []
        if FIX["ladrim"] and not tier and columns is not None:
            # two ways up one ladder, for a floor and a step beside it: the one through the landing's edge goes where the
            # other is clear (UMP3 dm_warehouse2: 9 and 10 bots a match hung on the edge at the top of four ladders)
            here = [e for e in edges[first:] if getattr(e[2], "joins", None)]
            clear = {e[2].joins for e in here if not e[2].rim}
            bad = {id(e) for e in here if e[2].rim and e[2].joins in clear}
            if bad:
                linked.append("through the landing's edge, left out: " + ", ".join(
                    f"{e[2].foot[1]:.0f}->{e[2].top[1]:.0f} at {e[2][0]:.0f},{e[2][2]:.0f}" for e in here if id(e) in bad))
                edges[first:] = [e for e in edges[first:] if id(e) not in bad]
        parts = []
        if linked:
            parts.append("levels " + ", ".join(linked))
        if tier:
            if linked:
                report.append(f"{name}: {'HOP' if tier == 2 else 'WIDER'} " + ("LOW " if low[0] else "") + parts[0])
            continue
        if refused:
            parts.append("no free shaft for " + ", ".join(refused))
        report.append(f"{name}: " + ("LOW " if low[0] else "") + ("; ".join(parts) if parts else f"not linked ({len(levels)} floor levels found)"))

    # ladders that end high over the floor (dm_[blitz]-bastards-: turret platforms 300 up): the way down them and the fall
    # from their end, one way. Only offered (the caller takes those that lead out of a start area with no other way).
    for name, bmin, bmax in ladders if FIX["ladfall"] and columns is not None and falls is not None else ():
        best = None
        clear_memo.clear()
        for jx in range(int(math.ceil((bmin[0] - ox) / cs)), int(math.floor((bmax[0] - ox) / cs)) + 1):
            for jz in range(int(math.ceil((bmin[2] - oz) / cs)), int(math.floor((bmax[2] - oz) / cs)) + 1):
                sx, sz = ox + jx * cs, oz + jz * cs
                cells = [(ix, iz) for ix in (jx - 1, jx) for iz in (jz - 1, jz)]
                floors = [max((hi for lo, hi, _ in columns.get(c, ()) if hi <= bmin[1]), default=None) for c in cells]
                if None in floors:     # nothing under it
                    continue
                y = max(floors)
                if not 96.0 < bmin[1] - y <= LADDER_FALL[1]:
                    continue
                feet = [(abs(fy - y), n, key, fy) for c in cells for n, fy, key in by_col.get(c, ()) if abs(fy - y) <= P["climb"] and key in owner]
                if not feet:
                    continue
                _, _, fk, fy = min(feet)
                foot = (fk, (ox + (fk[0] + 0.5) * cs, fy, oz + (fk[1] + 0.5) * cs))
                for ix in range(jx - 6, jx + 6):
                    for iz in range(jz - 6, jz + 6):
                        for _, ty, key in by_col.get((ix, iz), ()):
                            if not bmin[1] + 24 <= ty <= bmax[1] + 48 or key not in owner or owner[key] == owner[fk]:
                                continue
                            x, z = ox + (ix + 0.5) * cs, oz + (iz + 0.5) * cs
                            score = math.hypot(x - sx, z - sz) - ty
                            if (best is None or score < best[0]) and shaft_clear(jx, jz, y + P["climb"], ty + H, ty) \
                                    and path_clear(sx, sz, x, z, ty + P["climb"], ty + H):
                                best = (score, (sx, sz), foot, (key, (x, ty, z)))
        if best:
            _, (sx, sz), foot, top = best
            portal = LadderPortal((sx, (foot[1][1] + top[1][1]) / 2, sz), foot[1], top[1])
            portal.side, portal.name, portal.gap = 3, name, bmin[1] - foot[1][1]
            falls.append((owner[top[0]], owner[foot[0]], portal, "drop"))
    return edges, report


def spare_ladder_shafts(edges, ladders, count):
    """An Alien climbing a wall inside a ladder volume is taken by the ladder state and may hang there (UMP3, 507 matches:
    15 % of these climbs lasted 8 s or more, 4 % of the others): leave them out where Aliens have another way up."""
    def shaft(e):
        x, y, z = e[2][:3]
        return e[3] == "climb" and not getattr(e[2], "across", False) and any(lo[0] - 16 <= x <= hi[0] + 16 and lo[2] - 16 <= z <= hi[2] + 16 and lo[1] <= y <= hi[1] + 64
                                       for _, lo, hi in ladders)
    inside = [e for e in edges if shaft(e)] if ladders else []
    if not inside:
        return edges, 0
    graph = collections.defaultdict(set)
    drop = set(map(id, inside))
    for e in edges:
        if id(e) in drop or e[3] in ("ladder", "spring", "lift"):    # what Aliens do not use
            continue
        graph[e[0]].add(e[1])
        if e[3] == "walk":
            graph[e[1]].add(e[0])
    scc = strongly_connected(range(count), graph)
    cut = {id(e) for e in inside if scc[e[0]] == scc[e[1]]}
    return [e for e in edges if id(e) not in cut], len(cut)


def build(argv=None, opened=(), out_dir=None, more=()):
    """One graph. opened: OBJ groups of breakables taken out of the walls. Returns (what the graph is worth, the breakables
    that stand between parts of the map, those its links go through, its files)."""
    RAMPS.clear()   # (of the graph before)
    FLAPS.clear()
    ap = argparse.ArgumentParser()
    ap.add_argument("obj")
    ap.add_argument("--objects")
    ap.add_argument("--out", default=None)
    ap.add_argument("--exclude-groups", default=r"^(volume_|ladder_)", help="regex of OBJ groups that never block")
    ap.add_argument("--exclude-materials", default=r"^(sky|nonsolid)$", help="regex of OBJ materials that never block")
    ap.add_argument("--start-class", default=r"start", help="regex of start point class names")
    ap.add_argument("--start-prop", default="MP_DM", help="bool property a start point must have set (empty = any)")
    ap.add_argument("--weak-floor", default="", help="regex of the names of breakable floor panes (flat, 25 hit points at most) the graph goes round")
    ap.add_argument("--lift", default="", help="regex of the names of doors that are lift platforms or cabins")
    ap.add_argument("--mech", default="touch,switch,teleport,lift,hatch,sideexit,attach,cabin",
                    help="what the graph goes through: doors opened by touch triggers or switches, lifts, teleporters, "
                         "hatches on ladders, ladder ends found by the wider rules")
    for k, v in DEFAULTS.items():
        ap.add_argument("--" + k.replace("_", "-"), type=type(v), default=v)
    ap.add_argument("--no-climb", action="append", default=[], metavar="X0,Z0,X1,Z1",
                    help="leave out the wall climbs whose portal is in this rectangle (a wall Aliens were seen to fall from)")
    ap.add_argument("--slant", action="store_true", help="leaning ladders under an overhang (object.lto with the hook 'ladderslant')")
    ap.add_argument("--closed-doors", default="", help="regex of doors that stay walls (dm_avppiramid's Door2: its touch "
                    "trigger is small and on one side only)")
    ap.add_argument("--no-tight", action="store_true", help="faces on a cell border also fill the cell on their free side")
    ap.add_argument("--fix", default=",".join(k for k in FIX if k not in OFF), help="the 2026-12-24 additions that are on")
    ap.add_argument("--add-fix", default="", help="those that are off by default, for this map (map_args.json)")
    ap.add_argument("--no-fix", default="", help="the ones of --fix that are off for this map (map_args.json)")
    ap.add_argument("--no-png", action="store_true", help="only the .nav, no picture (bulk runs)")
    ap.add_argument("--code", default="", metavar="PAD,HANDLE,BUTTON,SHOWN,DIAL,PLACES,DIGITS", help="the number lock on the way "
                    "to the evac zone (evac_jungle_password: padsw,evacsw,sw{i},{i}p{d},{w}{i},4,4)")
    ap.add_argument("--hop", action="append", default=[], metavar="X,Y,Z>X,Y,Z", help="a jump given by hand: from the first "
                    "place (feet; the bot walks there) to the waypoint nearest to the second")
    ap.add_argument("--ladder-debug", action="store_true", help="print why each ladder level is linked or not")
    a = ap.parse_args(argv)
    global LADDER_DEBUG, MECH, CLOSED_DOORS, SLANT
    SLANT = a.slant
    CLOSED_DOORS = a.closed_doors
    for k in FIX:
        FIX[k] = (k in a.fix.split(",") or k in a.add_fix.split(",") or k in more) and k not in a.no_fix.split(",")
    SLANT = SLANT or bool(FIX["lean"])
    MECH = {m for m in a.mech.split(',') if m}
    a.teleports = 'teleport' in MECH
    LADDER_DEBUG = a.ladder_debug
    global TIGHT
    TIGHT = not a.no_tight
    P = {k: getattr(a, k) for k in DEFAULTS}
    if FIX["human"]:   # (the lower places are noted, 'hn' and 'he' lines: taller bots go round them)
        P["agent_height"] = min(P["agent_height"], HUMAN_HEIGHT)
    if FIX["tall"]:
        P["max_climb"] = max(P["max_climb"], TALL_CLIMB)
    mapname = os.path.splitext(os.path.basename(a.obj))[0].lower()
    out = out_dir or a.out or os.path.dirname(os.path.abspath(a.obj))
    os.makedirs(out, exist_ok=True)

    gc.disable()  # millions of small tuples and no cycles to speak of: the collector only costs time
    LIFT_NAMES[0] = a.lift
    info = MapInfo(a.objects, a.start_class, a.start_prop, a.code)
    breakables, gates, broken = info.breakables if FIX["brk"] else {}, {}, []
    extra = [g for b in opened for g in breakables[b][4] if g not in info.auto_exclude]   # what goes with them
    info.auto_exclude += list(opened) + extra
    info.leaves += [info.opens_left[g] for g in dict.fromkeys(extra) if g in info.opens_left]
    # floor panes that break under fire (--weak-floor): the graph goes round them, on their frames
    if a.weak_floor:
        with open(a.objects, encoding="utf-8") as fh:
            wj = json.load(fh)
        brittle = set()
        for o in wj["objects"]:
            v = {q["name"]: q.get("value") for q in o["properties"]}
            if v.get("Name") and not v.get("NeverDestroy") and v.get("CanDamage", True) and 0 < float(v.get("HitPoints") or 0) <= 25:
                brittle.add(str(v["Name"]).lower())
        weak = [w["name"] for w in wj["world_models"] if w.get("kind") == "brush" and w.get("name") and
                re.fullmatch(a.weak_floor, w["name"], re.I) and w["bbox_max"][1] - w["bbox_min"][1] <= 32 and
                w["name"].lower() in brittle]
        info.auto_exclude += ["brush_" + n for n in weak]
        print(f"weak floor panes, not walked on: {len(weak)}")
    if info.auto_exclude:
        print(f"ignoring {len(info.auto_exclude)} non-blocking world models (non-solid brushes, liquids, sky, "
              f"{len(info.use_doors)} doors opened with the Use key)")
    cars, car_cells = {}, {}
    if info.lifts:
        names = {"door_" + l[0] for l in info.lifts}
        parts = {n: [] for n in names}
        load_obj(a.obj, a.exclude_groups, a.exclude_materials, (), None, only=parts)
        cars = {l[0]: parts["door_" + l[0]] for l in info.lifts}
        info.auto_exclude += sorted(names)
    if FIX["shutter"]:
        shutters(info, a.obj, a.exclude_groups, a.exclude_materials, P)
    if FIX["partdoor"]:
        part_doors(info, a.obj, a.exclude_groups, a.exclude_materials, P)
    if info.curtains:
        info.curtains = one_way(info.curtains, a.obj, a.exclude_materials)
        info.auto_exclude += [c[0] for c in info.curtains]
    water_tris = {"liquid_" + n: [] for n in info.swim_water} if P["swim"] else {}
    tris = load_obj(a.obj, a.exclude_groups, a.exclude_materials, info.auto_exclude, info.lowered, collect=water_tris, backs=FIX["backs"])
    print(f"{mapname}: {len(tris)} triangles")
    if FIX["sky"]:
        sky = sky_walls(a.obj, a.exclude_groups, info.auto_exclude, info.lowered)
        print(f"walls and ceilings with the sky on them: {len(sky)} triangles")
        tris += sky
    if info.leaves:
        print(f"sliding doors that open part of the way: {len(info.leaves)}")
        for lo, hi in info.leaves:
            tris += box_tris(lo, hi)
    columns, bounds = rasterize(tris, P)
    pieces = {}
    if breakables:
        parts = {g: [] for g in (list(opened) + extra or breakables)}
        load_obj(a.obj, collect=parts, only=())
        pieces = {g: rasterize(t, P, bounds)[0] for g, t in parts.items() if t}
    if FIX["slit"]:
        print(f"slits bridged: {bridge_slits(columns, P)} cells")
    spans_all = walkable_spans(columns, P)
    if TIGHT:
        print(f"cracks bridged: {bridge_cracks(columns, spans_all, P)} cells")
    if info.lifts:
        # lifts with floor beside them at both ends; the others stay where they are, solid, as before
        cells = AllCells()
        good, back = [], []
        for l, near in zip(info.lifts, in_windows(spans_all, [lift_window(l, bounds, P) for l in info.lifts])):
            floor = lift_floor(cars[l[0]], l[2], l[3]) if cars[l[0]] else None
            if floor is not None:
                car_cells[l[0]] = rasterize(cars[l[0]], P)
            acc = lift_access(l, floor, spans_all, cells, cells, columns, bounds, car_cells[l[0]], P, near) if floor is not None else {}
            ok = lift_useful(acc)
            if l[0] in info.pillars:   # floors a step away at both ends, or it is a door
                ok = all(any(w == "io" for _, _, w in acc.get(e, ())) for e in (0, 1))
                if not ok:
                    NOT_PILLAR.add(l[0])
            (good if ok else back).append(l)
            if not ok:
                print(f"lift {l[0]} ({l[1]}): {l[4]:.0f} -> {l[5]:.0f}, " + ("no floor to stand on" if floor is None else
                      f"no floor beside its {'start' if not acc[0] else 'end'}" if not acc[0] or not acc[1] else "no way through") + ", left as it stands")
        info.lifts = good
        if any(l[0] in info.pillars for l in back):
            print("again, with the tall movers that are no lifts as doors: " + ", ".join(l[0] for l in back if l[0] in info.pillars))
            return build(argv, opened, out_dir, more)
        if back:
            tris += [t for l in back for t in cars[l[0]]]
            columns, bounds = rasterize(tris, P)
            if FIX["slit"]:
                bridge_slits(columns, P)
            spans_all = walkable_spans(columns, P)
            if TIGHT:
                bridge_cracks(columns, spans_all, P)
        # nobody stands under a platform that comes down
        under = []
        for l in good:
            x0, x1 = (int((v - bounds[0]) / P["cs"]) for v in (l[2][0], l[3][0]))
            z0, z1 = (int((v - bounds[1]) / P["cs"]) for v in (l[2][2], l[3][2]))
            under.append((x0, x1, z0, z1))
        for l, near in zip(good, in_windows(spans_all, under)):
            low = min(l[4], l[5]) - (l[3][1] - l[2][1])
            for k in near:
                if k in spans_all and low - 64 <= spans_all[k][0] <= min(l[4], l[5]) + 8:
                    del spans_all[k]
    if info.hazards:
        n0 = len(spans_all)
        acid_floors = spans_all
        spans_all = drop_hazards(spans_all, bounds, P, info.hazards)
        acid_floors = {k: v for k, v in acid_floors.items() if k not in spans_all} if info.acid else {}
        print(f"hazard volumes {[h[0] for h in info.hazards][:8]} removed {n0 - len(spans_all)} spans")
    if info.harms:
        n0 = len(spans_all)
        spans_all = drop_harms(spans_all, bounds, P, info.harms, a.obj)
        print(f"volumes that kill: {[h[0] for h in info.harms][:8]} removed {n0 - len(spans_all)} spans")
    swim, swimouts, soaked = {}, collections.defaultdict(set), {}
    if info.water:
        n0 = len(spans_all)
        if P["swim"]:
            # the volumes swum in by their real outline (their floors under more than 'wade' go, swim spans come);
            # the others (water that hurts) by their boxes as before
            wcols = water_columns(water_tris, bounds, P)
            spans_all = drop_deep_water_cols(spans_all, wcols, P)
            other = [w for w in info.water if w[0] not in info.swim_water]
            if other:
                spans_all = drop_deep_water(spans_all, bounds, P, other, P["wade"])
            wet, swim = swim_spans(columns, wcols, P)
            spans_all.update(wet)
            print(f"water volumes: {len(info.water)} ({len(info.swim_water)} swum in), deep-water spans removed: "
                  f"{n0 - len(spans_all) + len(wet)}, swim spans: {len(wet)}")
            if FIX["wetfoot"]:   # water over the middle of a wall-walking Alien (31): it swims and never takes hold of the wall
                soaked = {k: max(s for b, s in wcols[k[0], k[1]] if b <= v[0] + 8.0) for k, v in spans_all.items()
                          if k not in wet and any(b <= v[0] + 8.0 and s > v[0] + 32.0 for b, s in wcols.get((k[0], k[1]), ()))}
            del wcols, wet
        else:
            spans_all = drop_deep_water(spans_all, bounds, P, info.water, P["wade"])
            print(f"water volumes: {len(info.water)}, deep-water spans removed: {n0 - len(spans_all)}")
    low = {}
    if FIX["low"]:
        low = low_spans(columns, spans_all, P)
        for l in info.lifts:   # not in a lift's shaft
            x0, x1 = (int((v - bounds[0]) / P["cs"]) for v in (l[2][0], l[3][0]))
            z0, z1 = (int((v - bounds[1]) / P["cs"]) for v in (l[2][2], l[3][2]))
            low = {k: v for k, v in low.items() if not (x0 <= k[0] <= x1 and z0 <= k[1] <= z1)}
        if low and info.touch_doors:
            low = shut_doors(low, spans_all, a, info.touch_doors, bounds, P)
        if info.hazards and low:
            low = drop_hazards(low, bounds, P, info.hazards)
        if info.harms and low:
            low = drop_harms(low, bounds, P, info.harms, a.obj)
        if info.water and low:
            low = drop_deep_water(low, bounds, P, info.water, 24.0)
    if FIX["untouch"] and info.touch_doors:
        far = untouched(spans_all, low, a, info.touch_doors, bounds, P) - NOT_TOUCH
        if far:
            NOT_TOUCH.update(far)
            print("again, without the triggers nobody can touch: " + ", ".join(sorted(far)))
            return build(argv, opened, out_dir, more)
    del water_tris
    by_col = floor_columns(spans_all)
    adj, drops, jumps = link(spans_all, P, by_col, freeze=True, swim=swim, swimouts=swimouts)
    if info.curtains:
        n = hang_curtains(info.curtains, spans_all, bounds, P, adj, drops, jumps)
        print(f"one-way curtains: {len(info.curtains)} {[c[0][6:] for c in info.curtains][:12]}, {n} cells let through")
    hdrops = high_drops(spans_all, P, by_col) if P["high_drop"] > P["max_drop"] else {}
    climbs = climb_pairs(spans_all, P, by_col=by_col)
    springs = climb_pairs(spans_all, P, P["jump"], P["spring"], P["agent_height"] + 8.0, by_col) if P["spring"] > P["jump"] else []
    swimclimbs = []
    if swim:
        # no wall climb, spring jump or high drop starts or ends in the water (they need the ground), but an Alien's way out:
        # a jump at the surface against the wall it holds on to (CharacterMovementState_Jump_TN, players' and bots' code)
        if FIX["swimclimb"]:
            swimclimbs = [(lo, hi) for lo, hi in climbs if lo in swim and hi not in swim and
                          spans_all[lo][0] == swim[lo][2] - P["wade"] and
                          (spans_all[hi][0] - swim[lo][2] > P["swim_exit"] or swim[lo][2] - swim[lo][0] < SWIM_STAND)]
        climbs = [(lo, hi) for lo, hi in climbs if lo not in swim and hi not in swim]
        springs = [(lo, hi) for lo, hi in springs if lo not in swim and hi not in swim]
        hdrops = {k: v for k, v in hdrops.items() if k not in swim}
    if info.curtains:
        climbs, springs, hdrops = mind_curtains(info.curtains, spans_all, bounds, P, climbs, springs, hdrops)
        swimclimbs = mind_curtains(info.curtains, spans_all, bounds, P, swimclimbs, [], {})[0]
    slick, slick_faces = set(), ()
    if FIX["slick"]:
        faces = load_obj(a.obj, a.exclude_groups, r"^(?!(invisible_)?solid_nowallwalk$)", info.auto_exclude, info.lowered)
        if faces:
            rest = load_obj(a.obj, a.exclude_groups, a.exclude_materials[:-2] + r"|(invisible_)?solid_nowallwalk)$"
                            if a.exclude_materials.endswith(")$") else a.exclude_materials, info.auto_exclude, info.lowered)
            slick, slick_faces = slick_pairs(climbs, faces, rest, spans_all, bounds, P), faces
            print(f"wall climbs on walls Aliens cannot hold on to: {len(slick)} of {len(climbs)} spots ({len(faces)} such triangles)")
            climbs = [c for c in climbs if c not in slick]
            if swimclimbs:   # (not into 'slick': its walls get their way down, and this one ends in the water)
                wet = slick_pairs(swimclimbs, faces, rest, spans_all, bounds, P)
                print(f"ways out of the water up such walls: {len(wet)} of {len(swimclimbs)} spots")
                swimclimbs = [c for c in swimclimbs if c not in wet]
            del rest
        del faces
    gappy, spare, leaps = set(), [], []
    if FIX["wallfoot"] or soaked:
        n, wetc = len(climbs), {c for c in climbs if c[0] in soaked}
        bare, gappy = bare_pairs(climbs, columns, spans_all, P) if FIX["wallfoot"] else (set(), set())
        print(f"wall climbs that cannot begin: {len(bare)} without a wall at the foot, {len(wetc)} from deep water, of {n} spots; {len(gappy)} with a gap higher up")
        spare = bare | wetc
        slick |= spare     # only the way down
        if FIX["wetleap"]:
            # Players leave such a pool as they leave a deep one: a jump against its wall, which they hold on to above the water
            # (UMP3 kw_triplecollision_2: 64 deep, rim 32 over the surface: no Alien got out). From the first floor over the water on
            leaps = sorted(c for c in wetc - bare if spans_all[c[1]][0] > soaked[c[0]] + 8.0)
            spare -= set(leaps)
        climbs = [c for c in climbs if c not in slick]
        del bare, wetc
    exits = set().union(drops, jumps, hdrops, swimouts) if FIX["caged"] and info.starts else ()
    spans = erode(spans_all, adj, P)
    if FIX["fit"]:
        cut = [k for k in cut_corners(spans, by_col, columns, P) if k not in swim]
        for k in cut:
            del spans[k]
        print(f"cells at wall corners dropped: {len(cut)}")
    del by_col
    if TIGHT:
        print(f"narrow walkways kept: {keep_walkways(spans, spans_all, adj, columns, P)} cells")
    if FIX["narrow"]:
        add, ways = narrow_ways(spans_all, set(spans), adj)
        spans.update((k, v) for k, v in spans_all.items() if k in add)
        print(f"narrow passages: {ways} ({len(add)} cells)")
    leaves = {}
    if info.open_at:
        room, leaves = door_room(spans, adj, info.open_at, bounds, P)
        print(f"doors that take room once open: {len(room)}, cells dropped: " +
              ", ".join(f"{n} {c}" if c else f"{n} left (the only way)" for n, c, _ in room))
    keys = list(set(spans))
    drops = remap_drops(drops, adj, spans, P)
    jumps = remap_drops(jumps, adj, spans, P)
    swimouts = remap_drops(swimouts, adj, spans, P)
    hdrops = remap_high_drops(hdrops, adj, spans, P)
    lands = []
    if FIX["caged"] and info.starts:   # (with all the links, before those of the kept spans are cut down below)
        by_col = ColumnStrips(spans_all, 8)
        lands = [(None, True) if under_low_roof(columns, by_col, bounds, P, s) else
                 landing(spans_all, adj, exits, spans, bounds, P, s, by_col) for s in info.starts]
        del by_col
    del exits
    del KEPT[:]
    adj_all = collections.defaultdict(tuple, {k: v for k, v in adj.items() if k not in spans})
    for k in adj_all:
        del adj[k]

    def kept(v):
        t = tuple({n for n in v if n in spans})
        return v if t == v else t   # most are whole: share them
    for k, v in adj.items():
        adj[k] = kept(v)
    comp = components(keys, adj, spans)
    sizes = collections.Counter(comp.values())
    main_comp = sizes.most_common(1)[0][0] if sizes else None
    print(f"grid {bounds[2]}x{bounds[3]} cells of {P['cs']}u; walkable spans {len(spans_all)} -> {len(spans)} after erosion")
    print(f"walk components: {len(sizes)}; largest {sizes.most_common(5)}")

    ox_, oz_, comp_sizes = bounds[0], bounds[1], sizes
    nodes, edges, owner, seeds = cluster(spans, adj, drops, P, bounds, jumps, keys, swim, swimouts)
    del keys    # ('spans' has the same)
    # swim waypoints: surface, air above it, bed (of the waypoint's own span)
    swim_nodes = {i: (swim[s][2], int(spans[s][0] == swim[s][2] - P["wade"] and swim[s][1] - swim[s][2] >= 16.0), swim[s][0])
                  for i, s in enumerate(seeds) if s in swim}
    if FIX["fit"]:
        edges, legs = clear_legs(nodes, edges, owner, seeds, spans, adj, spans_all, columns, bounds, P, swim, leaves,
                                 drops if FIX["dropleg"] else None)
        print("walk links whose legs cut a corner: %d (portal moved %d, waypoints added %d, left %d)" % legs)
    del adj, drops, jumps, swimouts
    falls = []
    lbody = BodyTest(tris, [([l[1][i] - 72.0 for i in (0, 1, 2)], [l[2][i] + 72.0 for i in (0, 1, 2)]) for l in info.ladders]) \
        if FIX["ladjamb"] and info.ladders else None
    ledges, lreport = ladder_links(spans, bounds, P, owner, comp, info.ladders, columns, info.ladder_doors,
                                   3 if FIX["ladhop"] and "sideexit" in MECH else 2 if "sideexit" in MECH else 1, falls, lbody,
                                   info.curtains if FIX["ladcurt"] else ())
    del lbody
    edges += ledges
    gap_ids = set()
    if FIX["gap"]:
        gaps = gap_jumps(nodes, edges, owner, spans, columns, bounds, P)
        if info.curtains:
            gaps = [e for e in gaps if all(crosses(c, nodes[e[0]][:3], nodes[e[1]][:3]) >= 0 for c in info.curtains)]
        print(f"jumps over gaps: {len(gaps)}")
        gap_ids = {id(e) for e in gaps}
        edges += gaps
    if FIX["ladjump"] and info.ladders:
        # nobody jumps inside a ladder's volume: the body holds on to it (UMP3 dm_acid_dream: a whole room is one, its bots
        # stood under a 32-high sill for good). Up there is a climb: from the floor, straight up, then over the edge
        n0, back = 0, {(ea, eb): p for ea, eb, p, kind in edges if kind == "drop"}
        for i, (ea, eb, p, kind) in enumerate(edges):
            if kind != "jump" or id(edges[i]) in gap_ids:
                continue
            x, y, z = p[:3]
            if any(lo[0] + 4 <= x <= hi[0] - 4 and lo[2] + 4 <= z <= hi[2] - 4 and lo[1] <= y + 40 and hi[1] >= y + 72
                   for _, lo, hi in info.ladders):
                q = back.get((eb, ea))
                top = (q[0], q[1], q[2]) if q and q[1] - y > P["climb"] else (nodes[eb][0], nodes[eb][1], nodes[eb][2])
                if top[1] - y <= P["climb"] or math.hypot(top[0] - x, top[2] - z) > 96:
                    continue
                edges[i] = (ea, eb, LadderPortal((x, (y + top[1]) / 2, z), (x, y, z), top), "ladder")
                n0 += 1
        if n0:
            print(f"jumps inside a ladder's volume, climbed instead: {n0}")
    for hop in a.hop:
        p, q = (tuple(map(float, w.split(","))) for w in hop.split(">"))
        na, nb = (min(range(len(nodes)), key=lambda n: math.dist(nodes[n][:3], w)) for w in (p, q))
        print(f"hop {hop}: waypoint {na} ({math.dist(nodes[na][:3], p):.0f} away) -> {nb} ({math.dist(nodes[nb][:3], q):.0f} away)")
        edges.append((na, nb, p, "jump"))
    lows = [low_start(columns, bounds, P, s) for s in info.starts]
    low_graph = low_ways(low, spans_all, spans, swim, owner, nodes, columns, bounds, P, tris) if low else None
    shaft_columns = columns if FIX["shaft"] else None
    acid_columns = columns if info.acid else None
    lift_columns, lid_columns = columns if info.lifts else None, columns if info.ladder_doors and FIX["lid"] else None
    thick = {}   # the solids round the items, start points
    if FIX["itemfloor"]:
        for q in info.items + info.starts:
            qx, qz = int((q[0] - ox_) / P["cs"]), int((q[2] - oz_) / P["cs"])
            thick.update((c, columns[c]) for c in ((x, z) for x in range(qx - 3, qx + 4) for z in range(qz - 3, qz + 4)) if c in columns)
    slid = slope_links(columns, spans, owner, nodes, comp, edges, bounds, P) if FIX["slope"] else []
    del columns
    for line in lreport:
        print("ladder", line)
    edges += climb_links(climbs, spans_all, adj_all, spans, spans, owner, nodes, bounds, P, last=gappy)
    n0 = len(edges)
    for ea, eb, p, kind in climb_links(swimclimbs, spans_all, adj_all, spans, spans, owner, nodes, bounds, P):
        if kind == "climb" and ea in swim_nodes and eb not in swim_nodes:
            surf = swim_nodes[ea][0]
            q = ClimbPortal((p[0], max(p[1], surf + 8.0), p[2]), p.foot, p.top, p.normal)
            q.low = min(surf + SWIM_GRIP, q[1])      # (the leap out of the water, written as the leap across a shaft: 'sc')
            q.wet = True
            edges.append((ea, eb, q, kind))
    if swimclimbs:
        print(f"wall climbs out of the water: {len(edges) - n0}")
    if leaps:
        n0, surface = len(edges), {}
        for k, s in soaked.items():
            n = owner.get(k)
            if n is not None:
                surface[n] = max(s, surface.get(n, s))
        for ea, eb, p, kind in climb_links(leaps, spans_all, adj_all, spans, spans, owner, nodes, bounds, P):
            if kind == "climb":
                surf = surface.get(ea, p.foot[1] + P["wade"])
                q = ClimbPortal((p[0], max(p[1], surf + 8.0), p[2]), p.foot, p.top, p.normal)
                q.low = min(surf + SWIM_GRIP, q[1])
                q.wet = True
                edges.append((ea, eb, q, kind))
        print(f"wall climbs out of water one stands in: {len(edges) - n0}")
    if slick:
        have = {(e[0], e[1]) for e in edges if e[3] == "climbdown"}
        edges += [e for e in climb_links(sorted(slick), spans_all, adj_all, spans, spans, owner, nodes, bounds, P, up=False)
                  if (e[0], e[1]) not in have]
    if spare:
        have = {(e[0], e[1]) for e in edges if e[3] == "climb"}
        spare = [e for e in climb_links(sorted(spare), spans_all, adj_all, spans, spans, owner, nodes, bounds, P) if e[3] == "climb" and (e[0], e[1]) not in have]
    edges += climb_links(springs, spans_all, adj_all, spans, spans, owner, nodes, bounds, P, kind="spring")
    shaft_adj = adj_all if FIX["shaft"] else None
    del climbs, springs, adj_all, KEPT[:]
    if slid:
        edges += slid
        print(f"ways over slopes too steep to walk: {dict(collections.Counter(e[3] for e in slid))}")
    hd_edges = high_drop_links(hdrops, owner, spans, edges, bounds, P, nodes)
    print(f"high drops: {len(hdrops)} span pairs -> {len(hd_edges)} links")
    edges += hd_edges
    # a hatch is shut until a bot comes to it: the drops, jumps and wall climbs through its hole carry its name
    # ('hx' lines: the bots open it; a loader that does not know them has no link there)
    if info.ladder_doors:
        def in_hatch(q):
            for dname, (dmin, dmax, _, _) in info.ladder_doors.items():
                if (dmin[0] - 24 <= q[0] <= dmax[0] + 24 and dmin[2] - 24 <= q[2] <= dmax[2] + 24 and
                        dmin[1] - 160 <= q[1] <= dmax[1] + 48):
                    return dname
            return None
        n0 = 0
        for i, e in enumerate(edges):
            if e[3] in ("walk", "ladder", "teleport", "lift", "cabin"):
                continue
            p = e[2]
            dname = next((d for d in (in_hatch(q) for q in (p, getattr(p, "foot", None), getattr(p, "top", None),
                                                            getattr(p, "land", None)) if q) if d), None)
            if dname:
                if type(p) is tuple:
                    p = HolePortal(p)
                    edges[i] = (e[0], e[1], p, e[3])
                    if id(e) in gap_ids:
                        gap_ids.add(id(edges[i]))
                p.hole = dname
                n0 += 1
        print(f"hatches: {len(info.ladder_doors)}, links through their holes: {n0}")
        if FIX["lid"]:
            edges += lid_links(info, nodes, edges, spans_all, lid_columns, bounds, P, swim_nodes)
    del lid_columns
    # teleporters: one way, from the waypoint under the trigger to the one under its TeleportPoint; the portal is the
    # trigger's position on the floor (a bot walks there and the trigger sends it, as it does a player)
    at_col = floor_columns(spans) if a.teleports and info.teleports else None
    for name, src, dst in (info.teleports if a.teleports else ()):
        ks, kd = find_span(spans, bounds, P, src, at_col), find_span(spans, bounds, P, dst, at_col)
        na, nb = owner.get(ks) if ks is not None else None, owner.get(kd) if kd is not None else None
        dims = info.teleport_dims.get((name, src, dst))
        # the floor found lies under the trigger's box, out of a body's reach: the middle of a flat trigger is inside the wall
        # and the search went through to the deck below (UMP3 halo_boardingaction: 7 of 8 teleporters lost)
        deep = FIX["tpfloor"] and na is not None and dims and spans[ks][0] + P["agent_height"] < src[1] - dims[1]
        if (na is None or deep) and nb is not None and dims:
            # nothing to stand on under its middle: the nearest floor a body stands on inside its box
            # (then the nearest a body touches it from: a trigger 16 thick on a wall's face has no floor of its own)
            for grow in (0.0, P["agent_radius"] + P["cs"] / 2) if FIX["tpfloor"] else (0.0,):
                inside = [(math.hypot(ox_ + (ix + 0.5) * P["cs"] - src[0], oz_ + (iz + 0.5) * P["cs"] - src[2]), (ix, iz, k))
                          for (ix, iz, k), (fy, _) in spans.items() if (ix, iz, k) in owner
                          and abs(ox_ + (ix + 0.5) * P["cs"] - src[0]) <= dims[0] + grow and abs(oz_ + (iz + 0.5) * P["cs"] - src[2]) <= dims[2] + grow
                          and src[1] - dims[1] - P["agent_height"] < fy < src[1] + dims[1]]
                if inside:
                    ks = min(inside)[1]
                    na = owner[ks]
                    x, z, m = ox_ + (ks[0] + 0.5) * P["cs"], oz_ + (ks[1] + 0.5) * P["cs"], P["agent_radius"] - 4 if grow else 0.0
                    src = (min(max(x, src[0] - dims[0] - m), src[0] + dims[0] + m), src[1], min(max(z, src[2] - dims[2] - m), src[2] + dims[2] + m))
                    if deep or grow:
                        print(f"teleport {name}: floor {'beside' if grow else 'inside'} its box")
                    break
        if na is None or nb is None or na == nb:
            print(f"teleport {name}: no waypoint under the {'trigger' if na is None else 'destination'}, skipped")
            continue
        edges.append((na, nb, DropPortal((src[0], spans[ks][0], src[2]), dst), "teleport"))
        info.touch_triggers.append(name)
        print(f"teleport {name}: waypoint {na} -> {nb} ({dst[0]:.0f} {dst[1]:.0f} {dst[2]:.0f})")
    del at_col
    # lifts: between every two floors beside the platform, at either end of its travel
    lift_lines = []
    for l, near in zip(info.lifts, in_windows(spans, [lift_window(l, bounds, P) for l in info.lifts])):
        name, how, bmin, bmax, y0, y1 = l
        floor = lift_floor(cars[name], bmin, bmax)
        acc = lift_access(l, floor, spans, owner, comp, lift_columns, bounds, car_cells[name], P, near)
        ends = [(lv, n, q, ways) for lv in (0, 1) for n, q, ways in acc[lv]]
        if not lift_useful(acc):
            print(f"lift {name} ({how}): {y0:.0f} -> {y1:.0f}, no waypoint beside its {'start' if not acc[0] else 'end'}")
            continue
        num, centre = len(lift_lines), ((bmin[0] + bmax[0]) / 2, floor, (bmin[2] + bmax[2]) / 2)
        lift_lines.append((name, how, centre, floor + y1 - y0, bmin, bmax, [s for s, _ in info.switch_doors.get(name.lower(), ())]))
        if name.lower() in info.trig_doors:
            info.touch_triggers += info.trig_doors[name.lower()]
        for i, ea in enumerate(ends):
            for eb in ends[i + 1:]:
                there, back = "i" in ea[3] and "o" in eb[3], "i" in eb[3] and "o" in ea[3]
                if ea[1] == eb[1] or not (there or back):
                    continue
                f, g = (ea, eb) if there else (eb, ea)
                edges.append((f[1], g[1], LiftPortal(centre, num, (f[0], *f[2:]), (g[0], *g[2:])), "lift" if there and back else "lift1"))
        print(f"lift {name} ({how}): {floor:.0f} -> {floor + y1 - y0:.0f}, waypoints {[(n, w) for n, _, w in acc[0]]} - {[(n, w) for n, _, w in acc[1]]}")
    del lift_columns
    # (the rest of the generator takes a cabin's link as two-way: a start room left by a lift that cannot be called back
    # from below, evac_aquaducts, is no reason to drop what lies below as a trap)
    # lift cabins: a way from the floor beside the cabin at one end, through the cabin, to the floor beside it at the
    # other, where a switch can be worked from inside the cabin at that end (most stay in the wall at one floor)
    for name, bmin, bmax, floor, dy, switches in info.cabins:
        cx, cz = (bmin[0] + bmax[0]) / 2, (bmin[2] + bmax[2]) / 2

        def off_box(q, lo, hi):
            return max(max(lo[i] - q[i], q[i] - hi[i], 0) for i in range(3))
        ends = []
        for t in (0, dy):
            lo, hi = [bmin[0], bmin[1] + t, bmin[2]], [bmax[0], bmax[1] + t, bmax[2]]
            inside = [s for s in switches if len(s[1]) == 3 and off_box(s[1], lo, hi) <= 16 or len(s[1]) == 2 and
                      all(s[1][0][i] - 160 <= hi[i] and s[1][1][i] + 160 >= lo[i] for i in range(3)) and
                      s[1][0][1] <= floor + t + 120 and s[1][1][1] >= floor + t]
            best = None
            for (ix, iz, k), (fy, _) in spans.items():
                if abs(fy - floor - t) > 40 or owner.get((ix, iz, k)) is None:
                    continue
                x, z = ox_ + (ix + 0.5) * P["cs"], oz_ + (iz + 0.5) * P["cs"]
                d = math.hypot(max(bmin[0] - x, 0, x - bmax[0]), max(bmin[2] - z, 0, z - bmax[2]))
                if 0 < d <= 72:
                    near = min((math.dist((x, fy + 64, z), s[1]) if len(s[1]) == 3 else
                                off_box((x, fy + 36, z), *s[1]) for s in switches), default=1e9)
                    key = (comp_sizes[comp[(ix, iz, k)]], -math.hypot(x - cx, z - cz) - min(near, 1000))
                    if best is None or key > best[0]:
                        best = (key, (ix, iz, k), (x, fy, z), near <= 150)
            ends.append((best, inside, t))
        for (e0, in0, t0), (e1, _, _), state in ((ends[0], ends[1], "C"), (ends[1], ends[0], "O")):
            if not e0 or not e1 or owner[e0[1]] == owner[e1[1]] or not in0:
                print(f"cabin {name}: no way from {'below' if (t0 == 0) == (dy > 0) else 'above'} (floor here {bool(e0)}, "
                      f"there {bool(e1)}, switch inside {bool(in0)})")
                continue
            # into the cabin, 64 units past its edge on the side of the floor point (its middle in a small one)
            q = [min(max(e0[2][i], min(bmin[i] + 64, c)), max(bmax[i] - 64, c)) for i, c in ((0, cx), (2, cz))]
            p = CabinPortal((q[0], floor + t0, q[1]))
            p.foot, p.top, p.state, p.call = e0[2], e1[2], state, e0[3]
            p.off, p.button, p.door = floor - bmin[1], in0[0][0], name
            edges.append((owner[e0[1]], owner[e1[1]], p, "cabin"))
            print(f"cabin {name}: waypoint {owner[e0[1]]} -> {owner[e1[1]]}, {floor + t0:.0f} -> {floor + dy - t0:.0f}, switch {in0[0][0]}, "
                  f"call {e0[3]}")
    # the wider ladder rules only where they join what Marines cannot already walk both ways between (parts of the
    # map nothing else joins, or joins one way): elsewhere the graph stays as it was
    wide = [e for e in edges if e[3] == "ladder" and getattr(e[2], "side", False)]
    if wide:
        g = collections.defaultdict(set)
        for ea, eb, p, kind in edges:
            if kind in ("hdrop", "climb", "climbdown", "spring") or (kind == "ladder" and getattr(p, "side", False)):
                continue
            g[ea].add(eb)
            if kind not in ("drop", "jump", "teleport", "swimout", "lift1"):
                g[eb].add(ea)
        scc = strongly_connected(range(len(nodes)), g)
        part = {}

        def part_of(c):
            while part.get(c, c) != c:
                c = part[c]
            return c
        drop = set()
        for e in wide:
            pa, pb = part_of(scc[e[0]]), part_of(scc[e[1]])
            if pa == pb:
                drop.add(id(e))
            else:
                part[pa] = pb
        edges = [e for e in edges if id(e) not in drop]
        print(f"ladder ends by the wider rules: {len(wide) - len(drop)} kept (they join parts nothing else joins both "
              f"ways), {len(drop)} dropped")
        del g, scc
    if FIX["ladcar"]:
        by_col = floor_columns(spans)
        gone, cars_in = ladder_cars(info, nodes, edges, a, P,
                                    {owner.get(k) for k in (find_span(spans, bounds, P, s, by_col) for s in info.starts + info.items)
                                     if k is not None} - {None})
        del by_col
        edges = [e for e in edges if id(e) not in gone]
        if cars_in:
            print(f"ladder links with a wall or a door across them that no climber opens: {cars_in}")
    if spare:
        by_col = floor_columns(spans)
        spare = pocket_exits(nodes, edges, spare, {owner.get(k) for k in (find_span(spans, bounds, P, s, by_col) for s in info.starts + info.items)
                                                   if k is not None} - {None})
        del by_col
        edges += spare
        print(f"climbs that cannot begin kept as the only way out of a pocket: {len(spare)}")
    if shaft_columns is not None:
        by_col = floor_columns(spans)
        ends = {owner.get(k) for k in (find_span(spans, bounds, P, s, by_col) for s in info.starts + info.items) if k is not None} - {None}
        up, gone, why = shaft_links(info, nodes, edges, spans_all, shaft_columns, owner, kept_finder(shaft_adj, spans, P), bounds, P, ends, swim, slick_faces,
                                    door_boxes(info, a.obj, a.exclude_groups, a.exclude_materials), soaked)
        edges = [e for e in edges if id(e) not in gone]
        if FIX["crategap"] and up:
            # a leap to a wall and on to the next opening where a plain running jump goes from one to the other: a crate top of few
            # waypoints had none (UMP3 tds_dm_pod, 64 from the top of the Aliens' pile to the platform: they went by the wall behind it,
            # and two of three fell 384 down)
            more, served = gap_jumps(nodes, edges, owner, spans, shaft_columns, bounds, P, [(e[0], e[1]) for e in up])
            if info.curtains:
                more = [e for e in more if all(crosses(c, nodes[e[0]][:3], nodes[e[1]][:3]) >= 0 for c in info.curtains)]
            gap_ids |= {id(e) for e in more}
            n0 = len(up)
            up = [e for e in up if (e[0], e[1]) not in served] + more
            print(f"jumps over gaps in place of leaps by a wall: {len(more)} for {n0 - len(up) + len(more)} links")
        edges += up
        print("shafts:", why)
        del by_col, shaft_columns, shaft_adj, KEPT[:]
    if pieces:
        by_col = floor_columns(spans)
        valued = {owner.get(k) for k in (find_span(spans, bounds, P, s, by_col) for s in info.starts + info.items) if k is not None} - {None}
        del by_col
    if pieces and opened:
        edges, good = break_links(nodes, edges, pieces, bounds, P, info, valued)
        used = {n for e in good for n in e[2].brk}
        if low_graph and low_graph[0]:
            names = break_low(low_graph, len(nodes), nodes, pieces, bounds, P, info)
            used |= set(names)
            print(f"low links through breakables: {dict(names)}")
        broken = [g for g in opened if breakables[g][0] in used or any(x.split("_", 1)[1] in used for x in breakables[g][4])]
        print(f"links through breakables: {len(good)} {dict(collections.Counter(n for e in good for n in e[2].brk))}")
    elif pieces:
        # what stands between two parts of the map: main() builds the graph again without it
        g = collections.defaultdict(set)
        for ea, eb, p, kind in edges:
            if kind not in ("hdrop", "climb", "climbdown", "spring"):
                g[ea].add(eb)
                if kind not in ("drop", "jump", "teleport", "swimout", "lift1"):
                    g[eb].add(ea)
        scc = strongly_connected(range(len(nodes)), g)
        near, worth_it, beside = collections.defaultdict(list), {scc[n] for n in valued}, {}
        for n, (x, y, z) in enumerate(nodes):
            near[int(x // 256), int(z // 256)].append(n)
        for group, cols in sorted(pieces.items()):
            _, lo, hi = breakables[group][:3]
            found = {scc[n] for gx in range(int((lo[0] - 128) // 256), int((hi[0] + 128) // 256) + 1)
                     for gz in range(int((lo[2] - 128) // 256), int((hi[2] + 128) // 256) + 1) for n in near.get((gx, gz), ())
                     if lo[0] - 128 <= nodes[n][0] <= hi[0] + 128 and lo[2] - 128 <= nodes[n][2] <= hi[2] + 128
                     and lo[1] - P["high_drop" if hi[1] - lo[1] <= FLAT else "max_drop"] <= nodes[n][1] <= max(hi[1], lo[1] + 48)}
            if len(found) > 1:
                beside[group] = found
        # of use only between two parts with a start point or an item, or on a way through other parts between such two
        root, ends = {}, collections.defaultdict(set)

        def find(c):
            while root.get(c, c) != c:
                c = root[c]
            return c
        for found in beside.values():
            idle = [c for c in found if c not in worth_it]
            for c in idle[1:]:
                if find(c) != find(idle[0]):
                    root[find(c)] = find(idle[0])
        for found in beside.values():
            for c in found:
                if c not in worth_it:
                    ends[find(c)] |= found & worth_it
        gates = {k: breakables[k][2][1] - breakables[k][1][1] <= FLAT for k, found in beside.items()
                 if len(found & worth_it) > 1 or any(c not in worth_it and len(ends[find(c)]) > 1 for c in found)}
        print(f"breakables: {len(breakables)}, beside two parts of the graph: {len(beside)}, between two worth going to: {len(gates)}")
        del g, scc, near
    del pieces
    low_nodes = {}
    if low_graph and low_graph[0]:
        lnodes, lhead, ledges_, region, lcells = low_graph
        base = len(nodes)
        nodes = nodes + lnodes
        at = collections.defaultdict(list)
        for k, n in lcells.items():
            at[(k[0], k[1])].append((low.get(k) or spans_all[k], k in low, n))
        in_low = []
        near_col = collections.defaultdict(list)   # floors of the ordinary graph: an item beside one is in reach from it
        for k in owner:
            near_col[(k[0], k[1])].append(spans[k][0])
        for q in info.items:
            qx, qz = int((q[0] - ox_) / P["cs"]), int((q[2] - oz_) / P["cs"])
            if any(-P["climb"] <= q[1] - fy <= 88.0 for x in range(qx - 3, qx + 4) for z in range(qz - 3, qz + 4)
                   for fy in near_col.get((x, z), ())):
                continue
            here = [(q[1] - v[0], n) for v, is_low, n in at.get((int((q[0] - ox_) / P["cs"]), int((q[2] - oz_) / P["cs"])), ())
                    if is_low and -P["climb"] <= q[1] - v[0] <= 64.0]
            if here:
                in_low.append(min(here)[1])
        chosen, why = low_choose(nodes, base, edges, ledges_, region, in_low, swim_nodes, P)
        edges += chosen
        used = {n for e in chosen for n in e[:2] if n >= base}
        low_nodes = {n: lhead[n - base] for n in used}
        print(f"low ways: {len(low)} cells, {len(set(region.values()))} pieces {dict(why)}, items inside {len(set(in_low))}, "
              f"waypoints {len(used)} of {len(lnodes)}, links {dict(collections.Counter(e[3] for e in chosen))}")
        del near_col, at
    del low_graph
    for r in a.no_climb:
        x0, z0, x1, z1 = map(float, r.split(","))
        edges = [e for e in edges if e[3] not in ("climb", "climbdown") or not (x0 <= e[2][0] <= x1 and z0 <= e[2][2] <= z1)]
    if info.curtains:
        edges = [e for e in edges if e[3] in ("walk", "ladder", "teleport", "lift", "lift1", "cabin")
                 or not any(crosses(c, nodes[e[0]], nodes[e[1]]) < 0 for c in info.curtains)]
    edges, cut = spare_ladder_shafts(edges, info.ladders, len(nodes))
    if cut:
        print(f"alien wall climbs inside a ladder volume left out (another way up): {cut}")
    if swim_nodes:
        # every link at a swim waypoint is a swim link (its own lines in the .nav); ladders stay ladders
        # (a way out of the water whose start moved to a floor span when its own was eroded is none)
        old, edges = edges, []
        for e in old:
            ea, eb, p, kind = e
            if kind == "swimout" and not (ea in swim_nodes and eb not in swim_nodes) or kind == "jump" and ea in swim_nodes:
                continue
            if kind in SWIM_KIND and (ea in swim_nodes or eb in swim_nodes):
                new = (ea, eb, p, SWIM_KIND[kind])
                if id(e) in gap_ids:
                    gap_ids.add(id(new))
                e = new
            edges.append(e)
    kinds = collections.Counter(e[3] for e in edges)
    print(f"waypoints {len(nodes)}, edges {len(edges)} {dict(kinds)}")
    print(f"swim waypoints: {len(swim_nodes)}")

    # reachability over the waypoint graph (walk + ladder both ways, drops/jumps one way) from the start
    # points. 'graph' is what Marines and Predators can use (the spawn checks below); 'graph_any' adds the
    # Aliens' wall climbs (one way, up) and decides which waypoints are kept.
    graph = collections.defaultdict(set)
    graph_any = collections.defaultdict(set)
    graph_pred = collections.defaultdict(set)   # 'graph' + the Predators' high drops
    rev_alien = collections.defaultdict(set)    # what Aliens use, backwards: wall climbs and high drops, no ladders
    for ea, eb, p, kind in edges:
        if kind not in ("ladder", "spring"):
            if kind not in LOW_KINDS or p.head >= RUNNER:   # (a Runner does not fit: no way out to count on)
                rev_alien[eb].add(ea)
            if kind in ("walk", "swim", "lift", "cabin") or kind == "low" and p.head >= RUNNER:
                rev_alien[ea].add(eb)
        if kind == "hdrop":
            graph_pred[ea].add(eb)
            continue
        graph_any[ea].add(eb)
        if kind == "swimout":
            # the jump out of the water, as high as the class jumps (the floor above the surface)
            rim = nodes[eb][1] - swim_nodes[ea][0]
            if rim <= P["swim_rim_pred"]:
                graph_pred[ea].add(eb)
            if rim <= P["swim_rim_human"]:
                graph[ea].add(eb)
            continue
        if kind not in ("drop", "jump", "climb", "climbdown", "teleport", "spring", "lift1", "lowdrop", "lowjump") and kind not in ONE_WAY_SWIM:
            graph_any[eb].add(ea)
        if kind in ("climb", "climbdown", "spring") or getattr(p, "tear", False):
            continue
        graph[ea].add(eb)
        graph_pred[ea].add(eb)
        if kind not in ("drop", "jump", "teleport", "lift1", "lowdrop", "lowjump") and kind not in ONE_WAY_SWIM:
            graph[eb].add(ea)
            graph_pred[eb].add(ea)

    starts = info.starts
    badspawns, spawnpts, item_nodes, liftspawns, acid = [], [], [], [], ()
    start_nodes = []
    play = None
    worth, info.zone_way = (0,) * 11, (0, 0)
    by_col = ColumnStrips(spans) if starts else None
    for i, s in enumerate(starts):
        # (the game puts players on the floor under a start point however high it is: =arc=jungle2day, 2600 up)
        k = find_span(spans, bounds, P, s, by_col) or find_span(spans, bounds, P, s, by_col, 10000)
        if lands and lands[i][0] is not None and k is not None and spans[lands[i][0]][0] - spans[k][0] > 48.0:
            k = lands[i][0]   # the floor its own column stands on, not one under it that starts a cell or two away
        if k is not None and under_floor(k, spans, s, thick, P):
            k = None
        start_nodes.append(owner.get(k) if k is not None else None)
    hits = [n is not None for n in start_nodes]
    if starts:
        valid = [n for n in start_nodes if n is not None]
        print(f"start points projected onto the nav: {sum(hits)}/{len(starts)}")
        # every start must reach every other start (strong connectivity among spawns)
        bad_pairs = 0
        for group, got in start_routes(graph, valid):
            bad_pairs += len(group) * (len(set(valid)) - len(got))
        print(f"spawn-to-spawn pairs without a route: {bad_pairs} of {len(set(valid)) ** 2}")
        hits = [n is not None for n in start_nodes]

        # The main play area = the strongly connected part of the graph the most spawns get to (every point
        # in it reaches every other). A spawn outside it that can still reach it is a spawn platform you drop
        # from (normal in DM) or a room left by a teleporter; a spawn that cannot reach it strands its bots in a
        # separate part of the map. (Tiny parts do not count:
        # suk-stronghold_2's 10 alien spawns share a small room whose only exits are teleporters.)
        voted = [None]   # a waypoint of the area the items chose (below)

        def main_area(g):
            scc = strongly_connected(range(len(nodes)), g)
            per = collections.Counter(scc[n] for n in valid)
            size = collections.Counter(scc[n] for n in range(len(nodes)))
            main_scc = per.most_common(1)[0][0] if per else None
            if a.teleports and len(per) > 1:
                back = collections.defaultdict(set)
                for k, vs in g.items():
                    for v in vs:
                        back[v].add(k)

                def usable(c):   # how many spawns get to this part
                    got = {n for n in valid if scc[n] == c}
                    stack = list(got)
                    while stack:
                        for nk in back[stack.pop()]:
                            if nk not in got:
                                got.add(nk)
                                stack.append(nk)
                    return sum(1 for n in valid if n in got)
                # under 200 waypoints (the bots' kIslandNodes) it is a start room, not the map
                large = [c for c in per if size[c] >= 200]
                main_scc = max(large, key=lambda c: (usable(c), per[c], size[c])) if large else max(per, key=lambda c: size[c])
                # everybody gets to a pit nobody leaves: not the map, when a part three times as large serves half as many
                bigger = [c for c in large if size[c] >= 3 * size[main_scc] and usable(c) * 2 >= usable(main_scc)]
                if FIX["gap"] and bigger:
                    main_scc = max(bigger, key=lambda c: size[c])
                # nor when a larger part holds more of the starts themselves (UMP3 avp_extintcion: 4040 waypoints and 7 of the
                # 10 starts, against a pit of 1652 with 2 that the other starts fall into)
                bigger = [c for c in large if size[c] > size[main_scc] and per[c] > per[main_scc]]
                if FIX["gap"] and bigger:
                    main_scc = max(bigger, key=lambda c: (per[c], size[c]))
            if voted[0] is not None:
                main_scc = scc[voted[0]]
            main = {n for n in range(len(nodes)) if scc[n] == main_scc}
            rev = collections.defaultdict(set)
            for k, vs in g.items():
                for v in vs:
                    rev[v].add(k)
            reach, stack = set(main), list(main)
            while stack:  # everything that can reach the main area
                k = stack.pop()
                for nk in rev[k]:
                    if nk not in reach:
                        reach.add(nk)
                        stack.append(nk)
            return main, reach

        main_nodes, seen = main_area(graph)
        # Most spawns cut off from that area: the players come down by something the graph does not know (capsules whose
        # floor is a lift: fu_zman, fusionreactor) and the area may be a start room. Then the items tell where people
        # play: the part holding most of them, at least half of those on the graph. Bots appear at the items there
        # ('spawnpt') when no start point is usable.
        # An area under 200 waypoints (the bots' kIslandNodes) is a start room for sure: any larger one with more items will do.
        # So is one of less than a twentieth of the largest part (suk-stronghold1_v2: 208 of 9,000).
        parts = collections.Counter(strongly_connected(range(len(nodes)), graph).values())
        tiny = len(main_nodes) < 200 or len(main_nodes) * 20 < parts.most_common(1)[0][1]
        if tiny or sum(1 for n in valid if n not in seen) * 2 > len(valid):
            on = [n for n in (owner.get(k) for k, p in ((find_span(spans, bounds, P, p, by_col), p) for p in info.items)
                              if k is not None and not under_floor(k, spans, p, thick, P)) if n is not None]
            scc = strongly_connected(range(len(nodes)), graph)
            votes = collections.Counter(scc[n] for n in on).most_common(1)
            # not for a smaller part with fewer starts than the area it would replace (UMP3 dm_shafts: 535 against 1260)
            here = scc[next(iter(main_nodes))] if main_nodes else None
            size, per = collections.Counter(scc.values()), collections.Counter(scc[n] for n in valid)
            if FIX["gap"] and votes and not tiny and size[votes[0][0]] < size[here] and per[votes[0][0]] < per[here]:
                votes = []
            # Evac, Overrun: a team has to walk out of its start points, items in a part without any are no help (suk-stronghold1_v2)
            if a.start_prop in ("MP_Evac", "MP_Overrun") and votes and not per[votes[0][0]]:
                votes = []
            if votes and votes[0][1] >= 4 and (votes[0][1] * 2 >= len(on) or tiny and sum(
                    1 for c in scc.values() if c == votes[0][0]) >= 200):
                item_nodes = sorted({n for n in on if scc[n] == votes[0][0]})
                voted[0] = item_nodes[0]
                main_nodes, seen = main_area(graph)
                spawnpts = [nodes[n][:3] for n in item_nodes][:64]
                print(f"main area by the items: {votes[0][1]} of {len(on)} items in it, {len(spawnpts)} bot spawn places")
        if tiny and not item_nodes and info.sinkers:
            # no items: the place the start rooms' lifts go down to
            scc = strongly_connected(range(len(nodes)), graph)
            on = [n for n in (owner.get(find_span(spans, bounds, P, p, by_col)) for p in info.sinkers) if n is not None]
            size = collections.Counter(scc.values())
            votes = collections.Counter(scc[n] for n in on if size[scc[n]] >= 200).most_common(1)
            if votes:
                part = [n for n in range(len(nodes)) if scc[n] == votes[0][0]]
                item_nodes = part[::len(part) // 64 + 1]
                voted[0] = item_nodes[0]
                main_nodes, seen = main_area(graph)
                spawnpts = [nodes[n][:3] for n in item_nodes]
                print(f"main area under the lifts: {len(on)} of {len(info.sinkers)} lifts, {len(spawnpts)} bot spawn places")
        # ways out of start areas with no other way: down a ladder that ends over the floor, through a sheet one can only
        # leave by. Only those that lead (at last) to the main area.
        def cut_off():
            cut = {n for n in valid if n not in seen}
            stack = list(cut)
            while stack:
                for nk in graph[stack.pop()]:
                    if nk not in cut and nk not in seen:
                        cut.add(nk)
                        stack.append(nk)
            return cut
        ways = list(falls)
        if FIX["sheets"] and any(n not in seen for n in valid):
            ways += sheet_exits(a.obj, a.exclude_groups, a.exclude_materials, info.auto_exclude, spans, bounds, P, owner, nodes, by_col,
                                [(s, n) for s, n in zip(starts, start_nodes) if n is not None and n not in seen], graph)
        taken, most = [], LADDER_FALL[0]
        while ways:
            cut = cut_off()
            new = [e for e in ways if e[0] in cut and e[1] in seen and getattr(e[2], "gap", 0) <= most]
            if not new:
                if most == LADDER_FALL[1] or not FIX["hurt"]:
                    break
                most = LADDER_FALL[1]
                continue
            for e in new:
                edges.append(e)
                for g in (graph, graph_any, graph_pred):
                    g[e[0]].add(e[1])
                if getattr(e[2], "side", 0) != 3:
                    rev_alien[e[1]].add(e[0])
            gone = {id(e) for e in new}
            ways = [e for e in ways if id(e) not in gone]
            taken += new
            main_nodes, seen = main_area(graph)
        if taken:
            print("ways out of start areas with no other way: " + ", ".join(
                f"{getattr(e[2], 'name', '?')} {nodes[e[0]][1]:.0f} -> {nodes[e[1]][1]:.0f}" for e in taken[:12]) + f" ({len(taken)})")
        # start areas humans cannot leave without a fall that hurts: a player there takes it (320 is safe, 768 kills:
        # at most P['hurt_drop'], 58 % of his health). Only from such areas.
        hurt = 0
        for h in ((400.0, P["hurt_drop"]) if FIX["hurt"] and P["hurt_drop"] > P["max_drop"] else ()):
            while True:
                cut = {n for n in valid if n not in seen}
                stack = list(cut)
                while stack:
                    for nk in graph[stack.pop()]:
                        if nk not in cut and nk not in seen:
                            cut.add(nk)
                            stack.append(nk)
                new = [e for e in edges if e[3] == "hdrop" and e[0] in cut and e[1] in seen and nodes[e[0]][1] - nodes[e[1]][1] <= h]
                if not new:
                    break
                for e in new:
                    q = tuple(e[2])
                    if getattr(e[2], "hole", None) or getattr(e[2], "brk", None):
                        q = HolePortal(q)
                        q.__dict__.update({k: v for k, v in e[2].__dict__.items() if k in ("hole", "brk", "tear", "after")})
                    edges.append((e[0], e[1], q, "drop"))
                    for g in (graph, graph_any, graph_pred):
                        g[e[0]].add(e[1])
                    rev_alien[e[1]].add(e[0])
                gone = {id(e) for e in new}
                edges = [e for e in edges if id(e) not in gone]
                hurt += len(new)
                main_nodes, seen = main_area(graph)
        if hurt:
            print(f"drops that hurt, out of start areas with no other way: {hurt}")
        # a jump over a gap out of the main area to a place with no way back would drain the bots into it
        if gap_ids:
            leaving = {id(e) for e in edges if id(e) in gap_ids and e[0] in main_nodes and e[1] not in main_nodes}
            for e in edges:
                if id(e) in leaving:
                    for g in (graph, graph_any, graph_pred):
                        g[e[0]].discard(e[1])
                    rev_alien[e[1]].discard(e[0])
            edges = [e for e in edges if id(e) not in leaving]
            print(f"gap jumps out of the main area dropped: {len(leaving)}")
        seen_aliens, stack = set(main_nodes), list(main_nodes)   # an Alien does not leave a room by its ladder
        while stack:
            for nk in rev_alien[stack.pop()]:
                if nk not in seen_aliens:
                    seen_aliens.add(nk)
                    stack.append(nk)
        # who can reach the walkers' main area with high drops (same area: not the larger one the drops would make)
        rev_pred = collections.defaultdict(set)
        for k, vs in graph_pred.items():
            for v in vs:
                rev_pred[v].add(k)
        seen_preds, stack = set(main_nodes), list(main_nodes)
        while stack:
            for nk in rev_pred[stack.pop()]:
                if nk not in seen_preds:
                    seen_preds.add(nk)
                    stack.append(nk)
        inside = sum(1 for n in valid if n in main_nodes)
        stranded = sum(1 for n in valid if n not in seen)
        print(f"main area: {len(main_nodes)} waypoints, spawns inside {inside}/{len(valid)}, "
              f"spawn platforms {len(valid) - inside - stranded}, stranded spawns {stranded}")
        print(f"stranded for humans only (Predators drop out): {sum(1 for n in valid if n not in seen and n in seen_preds)}")
        # Starts the new links free (cut off without the hatches' and the wider ladder ends' links): looked at again
        # once the waypoints are final, with the waypoint a bot gets where it lands (below).
        freed = []
        if any(getattr(p, "side", False) or getattr(p, "door", None) or getattr(p, "hole", None) or getattr(p, "brk", None) for _, _, p, _ in edges):
            g0 = collections.defaultdict(set)
            for ea, eb, p, kind in edges:
                if (kind in ("hdrop", "climb", "climbdown", "spring") or getattr(p, "side", False)
                        or getattr(p, "door", None) or getattr(p, "hole", None) or getattr(p, "brk", None)):
                    continue
                g0[ea].add(eb)
                if kind not in ("drop", "jump", "teleport", "lowdrop", "lowjump", "lift1") and kind not in ONE_WAY_SWIM:
                    g0[eb].add(ea)
            seen0 = main_area(g0)[1]
            freed = [(s, find_span(spans, bounds, P, s, by_col) or find_span(spans, bounds, P, s, by_col, 10000)) for s, n in zip(starts, start_nodes)
                     if n is not None and n in seen and n not in seen0]
            del g0, seen0
        # spawns bots should not use (written to the .nav): not on the graph, or cut off from the main area
        if all(low or n is None or n not in seen for low, n in zip(lows, start_nodes)):
            lows = [False] * len(starts)   # better a start in a cage than none
        cages = [c for _, c in lands] or [False] * len(starts)
        if all(low or cage or n is None or n not in seen for low, cage, n in zip(lows, cages, start_nodes)):
            cages = [False] * len(starts)
        guns = info.on_gun if len(info.on_gun) == len(starts) else [False] * len(starts)
        if all(gun or low or cage or n is None or n not in seen for gun, low, cage, n in zip(guns, lows, cages, start_nodes)):
            guns = [False] * len(starts)
        for s, n, low, cage, gun in zip(starts, start_nodes, lows, cages, guns):
            if gun:
                badspawns.append((s[0], s[1], s[2], "all"))
                print(f"start at {s[0]:.0f} {s[1]:.0f} {s[2]:.0f} inside a turret")
                continue
            if cage:
                badspawns.append((s[0], s[1], s[2], "all"))
                print(f"start at {s[0]:.0f} {s[1]:.0f} {s[2]:.0f} in a cage: no way off the floor under it")
                continue
            if low:
                # a cage players duck out of (dsrs-17): the waypoint found for it is on the other side of its bars
                badspawns.append((s[0], s[1], s[2], "all"))
                print(f"start at {s[0]:.0f} {s[1]:.0f} {s[2]:.0f} under a ceiling too low to stand")
                continue
            who = "all" if n is None else ("all" if n not in seen and n not in seen_aliens else
                                           "humans" if n not in seen and n in seen_preds else
                                           "walkers" if n not in seen else "aliens" if n not in seen_aliens else None)
            if who:
                badspawns.append((s[0], s[1], s[2], who))
            if n is not None and n not in seen:
                print(f"stranded spawn at {s[0]:.0f} {s[1]:.0f} {s[2]:.0f} (waypoint {n} at "
                      f"{nodes[n][0]:.0f} {nodes[n][1]:.0f} {nodes[n][2]:.0f}), aliens "
                      f"{'too' if n not in seen_aliens else 'can climb out'}")

        # starts of other large areas that only lifts join to the one with the most starts: few bots leave them out
        # ('liftspawn', BotNav::CloseLiftSpawns)
        if any(e[3] in ("lift", "lift1") for e in edges):
            still = collections.defaultdict(set)
            for ea, eb, _, kind in edges:
                if kind in ("climb", "climbdown", "spring", "hdrop", "lift", "lift1"):
                    continue
                still[ea].add(eb)
                if kind not in ("drop", "jump", "teleport", "lowdrop", "lowjump") and kind not in ONE_WAY_SWIM:
                    still[eb].add(ea)
            part = strongly_connected(range(len(nodes)), still)
            size, votes = collections.Counter(part[n] for n in range(len(nodes))), collections.Counter(part[n] for n in valid if n in seen)
            home = max(votes, key=lambda p: (size[p] >= 1000, votes[p], size[p])) if votes else None
            if home is not None and size[home] >= 1000:
                into, back = {n for n in range(len(nodes)) if part[n] == home}, collections.defaultdict(set)
                for k, vs in still.items():
                    for v in vs:
                        back[v].add(k)
                stack = list(into)
                while stack:
                    for nk in back[stack.pop()]:
                        if nk not in into:
                            into.add(nk)
                            stack.append(nk)
                liftspawns = [s for s, n in zip(starts, start_nodes) if n in seen and n not in into and size[part[n]] >= 1000]
                print(f"starts in other large areas, behind a lift: {len(liftspawns)} (home area {size[home]} waypoints, {votes[home]} starts)")

        # keep only waypoints reachable from a spawn AND from which a spawn can be reached again
        # (wall tops, outer slopes and pits with no exit are useless or traps for bots)
        def bfs(adjacency, sources):
            seen, stack = set(sources), list(sources)
            while stack:
                k = stack.pop()
                for nk in adjacency[k]:
                    if nk not in seen:
                        seen.add(nk)
                        stack.append(nk)
            return seen

        # An Alien's climb out of the water ('swimclimb') is no way back: Marines and Predators cannot follow. With it the upper
        # pool of UMP3 dm_waterfacility was no trap any more, and those in it aimed at places they could not reach: 43 path failures
        # in two matches (none without it).
        wetways = {(e[0], e[1]) for e in edges if getattr(e[2], "wet", False)}
        wetways -= {(e[0], e[1]) for e in edges if not getattr(e[2], "wet", False)}
        reverse = collections.defaultdict(set)
        for k, vs in graph_any.items():
            for v in vs:
                if (k, v) not in wetways:
                    reverse[v].add(k)
        fwd = bfs(graph_any, set(valid) | set(item_nodes))
        # the evac zone is where the defenders go to stay: a way into it needs no way back
        back = bfs(reverse, set(valid) | set(item_nodes) | {n for n in fwd if in_zone(nodes[n], info.zones)})
        keep = fwd & back
        traps = fwd - back
        # Ground that only the water leads to and that holds no start point and no item (the plain around an island,
        # a far shore) is left out, as it was before the swim links: the bots roam to random waypoints, and a large
        # empty land would draw them out of the fight. It stays where the start points need it: a piece is left out
        # only if as many start pairs keep a route without it.
        if swim_nodes:
            sources = set(valid) | set(item_nodes)
            sources |= {n for n in (owner.get(find_span(spans, bounds, P, q, by_col)) for q in info.items) if n in keep}
            ground = keep - set(swim_nodes)
            piece_of, pieces = {}, []
            for k in ground:
                if k in piece_of:
                    continue
                piece_of[k] = len(pieces)
                piece, stack = [k], [k]
                while stack:
                    c = stack.pop()
                    for nk in list(graph_any[c]) + list(reverse[c]):
                        if nk in ground and nk not in piece_of:
                            piece_of[nk] = len(pieces)
                            piece.append(nk)
                            stack.append(nk)
                pieces.append(piece)
            empty = [set(pc) for pc in pieces if not sources.intersection(pc)]

            count = collections.Counter(valid)
            backwards = []

            def routed(inside):
                """Ordered pairs of start points with a route through 'inside', for the humans, the Predators and
                the aliens (their three graphs)."""
                total = 0
                for g in (graph, graph_pred, graph_any):
                    for group, got in start_routes(g, valid, inside):
                        total += sum(count[s] for s in group) * sum(count[t] for t in got)
                return total

            def as_many(inside):
                """routed(inside) == base, for an 'inside' that lost no start: every group still goes round through its
                first start, and still reaches the others. The searches stop at the last start they look for."""
                if not backwards:
                    for g in (graph, graph_pred, graph_any):
                        rev = collections.defaultdict(list)
                        for v, ws in g.items():
                            for w in ws:
                                rev[w].append(v)
                        backwards.append((g, rev, [(min(group), group, got) for group, got in start_routes(g, valid, keep)]))

                def finds(src, g, wanted):
                    left, seen, stack = set(wanted) - {src}, {src}, [src]
                    while stack and left:
                        for w in g.get(stack.pop(), ()):
                            if w not in seen and w in inside:
                                seen.add(w)
                                left.discard(w)
                                stack.append(w)
                    return not left
                return all(finds(first, g, got) and finds(first, rev, group)
                           for g, rev, groups in backwards for first, group, got in groups)

            if empty:
                base = routed(keep)
                gone = set().union(*empty)
                if not as_many(keep - gone):
                    gone = set()
                    for pc in sorted(empty, key=len, reverse=True)[:40]:
                        if as_many(keep - gone - pc):
                            gone |= pc
                if gone:
                    left = keep - gone
                    f2, stack = set(), [k for k in sources if k in left]
                    f2.update(stack)
                    while stack:
                        c = stack.pop()
                        for nk in graph_any[c]:
                            if nk in left and nk not in f2:
                                f2.add(nk)
                                stack.append(nk)
                    b2, stack = set(), [k for k in sources if k in left]
                    b2.update(stack)
                    while stack:
                        c = stack.pop()
                        for nk in reverse[c]:
                            if nk in left and nk not in b2:
                                b2.add(nk)
                                stack.append(nk)
                    print(f"ground behind the water without a start point or an item: {len(empty)} pieces, "
                          f"{sum(len(pc) for pc in empty)} waypoints; left out: {len(keep) - len(f2 & b2)} waypoints "
                          f"(start pairs with a route: {base}, the same without them)")
                    keep = f2 & b2
        print(f"waypoints reachable from spawns: {len(fwd)}; with a way back: {len(keep)}; traps dropped: {len(traps)}; "
              f"unreachable dropped: {len(nodes) - len(fwd)}")
        remap = {old: new for new, old in enumerate(sorted(keep))}
        nodes = [nodes[old] for old in sorted(keep)]
        edges = [(remap[ea], remap[eb], p, kind) for ea, eb, p, kind in edges if ea in remap and eb in remap]
        owner = {k: remap[o] for k, o in owner.items() if o in remap}
        swim_nodes = {remap[i]: v for i, v in swim_nodes.items() if i in remap}
        low_nodes = {remap[i]: v for i, v in low_nodes.items() if i in remap}
        comp = {k: 0 for k in owner}  # render: kept = main
        main_comp = 0
        if info.acid and acid_columns:
            acid = acid_ways(acid_columns, acid_floors, spans_all, owner, nodes, bounds, P, a, info)
        kinds = collections.Counter(e[3] for e in edges)
        print(f"final graph: {len(nodes)} waypoints, {len(edges)} edges {dict(kinds)}")
        if FIX["roles"] and a.start_prop in ("MP_Evac", "MP_Overrun"):
            gone = {b[:3] for b in badspawns if b[3] == "all"}
            for (x, y, z), who, why in role_starts(info, starts, [remap.get(n) for n in start_nodes], nodes, edges, swim_nodes, P):
                if (x, y, z) in gone:
                    continue
                badspawns.append((x, y, z, who))
                print(f"start at {x:.0f} {y:.0f} {z:.0f} left out for {who}: {why}")
        # A start the new links free must also be good for the bot that lands there: its first path starts at the
        # waypoint BotNav::Nearest gives for its feet, which is not always the one that owns the floor (dm_cyb_moor:
        # two starts 480 units above a pit with a hole in the graph; the bots landed by a waypoint of the cut-off
        # half and were removed after 5 failed paths, at every spawn). Such a start stays out, as it was without
        # the new links (for Aliens too when their climbs do not get them out of there).
        # The same for a start whose floor has no waypoint within 256 units (over_seigebeta: the start room under the
        # hatch, 1000 units from the graph; its bots were removed as "off the waypoint graph").
        if freed:
            seen_final = {remap[n] for n in seen if n in remap}
            seen_aliens_final = {remap[n] for n in seen_aliens if n in remap}
            left = 0
            for s, k in freed:
                fy = spans[k][0]

                def score(i):   # BotNav::Nearest
                    dy = fy - nodes[i][1]
                    return (math.hypot(s[0] - nodes[i][0], s[2] - nodes[i][2])
                            + (-dy * 3.0 if dy < 0 else (dy - 48.0) * 1.5 if dy > 48.0 else 0.0))
                m = min(range(len(nodes)), key=score)
                far = math.dist((s[0], fy, s[2]), nodes[m][:3])
                if far > 256.0:   # BotMgr's "off the waypoint graph": such a bot is removed after three reports
                    left += 1
                    badspawns.append((s[0], s[1], s[2], "all"))
                    print(f"start at {s[0]:.0f} {s[1]:.0f} {s[2]:.0f}: its bots land {far:.0f} units from the nearest "
                          f"waypoint ({m}), off the graph: left out for all")
                elif m not in seen_final:
                    left += 1
                    who = "walkers" if m in seen_aliens_final else "all"
                    badspawns.append((s[0], s[1], s[2], who))
                    print(f"start at {s[0]:.0f} {s[1]:.0f} {s[2]:.0f}: its bots land by waypoint {m} at {nodes[m][0]:.0f} "
                          f"{nodes[m][1]:.0f} {nodes[m][2]:.0f}, cut off from the main area: left out for {who}")
            print(f"starts the new links free: {len(freed)}, left out because their bots land by a cut-off waypoint: {left}")

        # for main(): bots' starts (all, then for Aliens only), items in the main area, its size
        item_at = [owner.get(k) for k, q in ((find_span(spans, bounds, P, q, by_col), q) for q in info.items)
                   if k is not None and not under_floor(k, spans, q, thick, P)]
        home = {remap[n] for n in main_nodes if n in remap}
        out_all, out_walk = {tuple(b[:3]) for b in badspawns if b[3] == "all"}, {tuple(b[:3]) for b in badspawns if b[3] in ("all", "walkers", "humans")}
        groups = race_groups(info, badspawns) if a.start_prop not in ("MP_Evac", "MP_Overrun") else []
        served = sum(len(cs) for cs, g in groups if any(ok for _, ok in g))
        worth = (len(starts) - len(out_walk), len(starts) - len(out_all), round(100 - 100.0 * bad_pairs / max(1, len(set(valid)) ** 2)),
                 sum(1 for n in item_at if n in home), len(home), len(starts), len(info.items),
                 served, sum(len(cs) for cs, _ in groups),   # (races with a start point of their own they can leave)
                 *info.zone_way)                             # (Evac, Overrun: the defenders' start points with a way to the zone, all of them)
        if FIX["races"] and a.start_prop != "MP_DM" and len(groups) > 1:
            if more and home:
                # (where most start points get to on foot, upright and with nothing to break)
                go = collections.defaultdict(list)
                for ea, eb, p, kind in edges:
                    if kind in ("walk", "ladder", "drop", "jump", "lift", "cabin") and not getattr(p, "brk", None):
                        go[ea].append(eb)
                        if kind not in ("drop", "jump"):
                            go[eb].append(ea)
                plain = {n for n in home if n not in swim_nodes and n not in low_nodes}
                got = collections.Counter()
                for n0 in {remap[n] for n in valid if n in remap}:
                    seen0, stack = {n0}, [n0]
                    while stack:
                        for n in go[stack.pop()]:
                            if n not in seen0:
                                seen0.add(n)
                                stack.append(n)
                    got.update(seen0 & plain)
                play = min(plain, key=lambda n: (-got[n], n), default=None)
            spawnpts = spawnpts + race_places(groups, nodes, edges, home, {*swim_nodes, *low_nodes})

    nav_path = os.path.join(out, mapname + ".nav")
    png_path = os.path.join(out, mapname + "_nav.png")
    del by_col, acid_columns
    rooms = None
    if FIX["wide"]:
        legs = {} if FIX["legroom"] else None
        climbs = climb_room(nodes, [e for e in edges if not getattr(e[2], "across", False)], tris, info.ladders)
        if FIX["footfree"]:   # before body_room: legroom looks at the way to the foot where it is now
            print("feet of climbs moved to where an Alien has room: %d" % foot_room(edges, climbs[0], tris))
        rooms = body_room(nodes, edges, tris, swim_nodes or (), legs) + climbs
        if FIX["dropfit"]:
            shut = [] if FIX["dropslit"] else None
            tight = drop_room(nodes, edges, tris, shut)
            if shut:
                n0 = len(edges)
                edges = shut_drops(edges, shut)
                print(f"drops into a slit no body fits: {n0 - len(edges)} of {len(shut)} left out", [tuple(round(v) for v in p[:3]) for _, _, p in shut[:6]])
            for pair, w in tight.items():
                rooms[4][pair] = min(rooms[4].get(pair, w), w)
            print("drops too narrow for an Alien: %d" % len(tight))
        if legs:
            for pair, (w, more) in legs.items():
                old = rooms[4].get(pair, (w, 0))
                rooms[4][pair] = min(old[0], w), old[1] | more
        print("drops, climbs and jumps an Alien does not get to on the flat: %d" % len(legs or ()))
        if FIX["alienstart"] and a.start_prop not in ("MP_Evac", "MP_Overrun"):
            for x, y, z, *_ in alien_starts(starts, [remap.get(n) for n in start_nodes], nodes, edges, rooms, badspawns):
                badspawns.append((x, y, z, "aliens"))
                print(f"start at {x:.0f} {y:.0f} {z:.0f} left out for aliens: its ways out are too narrow for them")
        print("room for an Alien's body: waypoints moved %d, portals moved %d, walk links narrower %d, climbs moved %d, climbs narrower %d" % tuple(map(len, rooms)))
    heads = headroom(nodes, [e for e in edges if e[3] not in LOW_KINDS], spans_all, bounds, P, min(low_nodes) if low_nodes else None)
    if FIX["headstep"]:
        news = {k: h for k, h in tall_heads(nodes, edges, tris, rooms, swim_nodes or ()).items() if h < heads[1].get(k, 1e9) - 0.5}
        print("links too low for a standing Predalien's whole body: %d more (%d known by their floors)" % (
            sum(heads[1].get(k, 1e9) >= TALL_HIGH for k in news), sum(h < TALL_HIGH for h in heads[1].values())))
        heads[1].update(news)
    write_nav(nav_path, mapname, P, nodes, edges, badspawns, info.use_doors, heads, info.touch_triggers, info.press, spawnpts, swim_nodes, lift_lines, liftspawns,
              info.ladder_doors, info.touch_doors, info.gates, rooms,
              tasks=task_lines(info, a.obj), low_nodes=low_nodes, home=play, acid=acid)
    if swim_nodes:
        sk = collections.Counter(e[3] for e in edges if e[3] in SWIM_LINES)
        print(f"swim in the final graph: {len(swim_nodes)} waypoints, links {dict(sk)}, ladders at swim waypoints "
              f"{sum(1 for e in edges if e[3] == 'ladder' and (e[0] in swim_nodes or e[1] in swim_nodes))}")
    if a.no_png:
        print("wrote", nav_path)
        return worth, gates, broken, (nav_path,)
    render(png_path, P, bounds, spans_all, spans, comp, main_comp, nodes, edges, starts, hits, tris)
    print("wrote", nav_path, "and", png_path)
    return worth, gates, broken, (nav_path, png_path)


def openings(worth, gates, files, more=()):
    """The second graph, with the breakables open. Returns what the better of the two is worth."""
    # breakables stand between parts of the map: the graph again without them, then without those its links need only;
    # it takes the first one's place when more start points or items are in reach
    tmp, best, won = tempfile.mkdtemp(prefix="_brk", dir=os.path.dirname(files[0])), None, False
    flat, upright = [g for g in gates if gates[g]], [g for g in gates if not gates[g]]
    try:
        # all of them; where that wins nothing (a grate in a floor is a floor too), those that stand or those that lie
        for some in [list(gates)] + ([upright, flat] if flat and upright else []):
            for _ in range(3):
                log = io.StringIO()
                with contextlib.redirect_stdout(log):
                    got, _, used, new = build(None, some, tmp, more)
                best = (got, used, new, log.getvalue()) if used else None
                if not used or len(used) == len(some):
                    break
                some = used
            # starts for all, starts for Aliens, start pairs with a route, items, in points of 100: no start lost, and more of
            # one with none of the others lost, or 10 points more in all with at most 5 lost
            if best:
                gain = [100.0 * (n - o) / max(1, most) for n, o, most in zip(best[0], worth, (worth[5], worth[5], 100, worth[6]))]
                won = min(gain[:2]) >= 0 and (min(gain) >= 0 and max(gain) > 0 or min(gain) >= -5 and sum(gain) >= 10)
            if won:
                break
        if won:
            print(best[3], end="")
            for f, g in zip(best[2], files):
                os.replace(f, g)
            print(f"breakables opened: {[g.split('_', 1)[1] for g in best[1]]}: starts {worth[0]} -> {best[0][0]}, for Aliens {worth[1]} -> "
                  f"{best[0][1]}, start pairs with a route {worth[2]} % -> {best[0][2]} %, items in the main area {worth[3]} -> {best[0][3]}, "
                  f"waypoints of it {worth[4]} -> {best[0][4]}")
        else:
            print(f"breakables: nothing won ({worth[:5]} -> {best[0][:5] if best else 'no link'}), left closed")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return best[0] if won else worth


def down_slopes(worth, files):
    """A fifth of the start points or more cut off: a second look with the ways over slopes too steep to walk, which people slide
    down (UMP3 dm_marinebase: starts on the hills round the base). Kept when more start points are of use and none for Aliens is lost."""
    print(f"start points of use: {worth[0]} of {worth[5]}, looking for slopes to slide down")
    tmp, log = tempfile.mkdtemp(prefix="_slope", dir=os.path.dirname(files[0])), io.StringIO()
    try:
        with contextlib.redirect_stdout(log):
            got, gates, _, new = build(None, (), tmp, ("slope",))
            if gates:
                got = openings(got, gates, new, ("slope",))
        ok = got[0] >= worth[0] + max(2, worth[5] / 5) and got[1] >= worth[1] and got[7] >= worth[7]
        print(f"with slopes: {got}, " + ("better" if ok else "no better"))
        if not ok:
            return worth
        print(log.getvalue(), end="")
        for f, g in zip(new, files):
            os.replace(f, g)
        print(f"slopes kept: starts {worth[0]} -> {got[0]}, for Aliens {worth[1]} -> {got[1]} of {worth[5]}, waypoints of the main area {worth[4]} -> {got[4]}")
        return got
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def human_way(worth, files, more=()):
    """Evac: no way for the defenders into the zone at a Predator's height. They are Marines, 14 lower: the graph again at their
    height (UMP3 evac_london_sewer: the only way up is a ladder into a duct 112 high; the defenders never came to the zone)."""
    print(f"defenders' start points with a way to the zone: {worth[9]} of {worth[10]}, looking for one at a Marine's height")
    tmp, log = tempfile.mkdtemp(prefix="_human", dir=os.path.dirname(files[0])), io.StringIO()
    try:
        with contextlib.redirect_stdout(log):
            got, gates, _, new = build(None, (), tmp, more + ("human",))
            if gates:
                got = openings(got, gates, new, more + ("human",))
        ok = got[9] >= 3 and got[0] >= worth[0] and got[1] >= worth[1]
        print(f"at a Marine's height: {got}, " + ("better" if ok else "no better"))
        if not ok:
            return worth
        print(log.getvalue(), end="")
        for f, g in zip(new, files):
            os.replace(f, g)
        print(f"graph at a Marine's height kept: defenders' start points with a way to the zone {worth[9]} -> {got[9]} of {got[10]}, "
              f"waypoints of the main area {worth[4]} -> {got[4]}")
        return got
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    worth, gates, _, files = build()
    zoneway = FIX["zoneway"] and not FIX["human"]
    if gates:
        worth = openings(worth, gates, files)
    more = ()
    if FIX["cutslope"] and not FIX["slope"] and worth[5] - worth[0] >= max(2, worth[5] / 5):
        old, worth = worth, down_slopes(worth, files)
        more = ("slope",) if worth is not old else ()
    if zoneway and worth[9] < 3 <= worth[10]:
        worth = human_way(worth, files, more)
    if not FIX["again"] or worth[7] >= worth[8]:
        return
    # a team none of whose start points is of any use: a second look, with what is left out elsewhere because it is slow, risky
    # or wrong on some maps (AGAIN), then with the low passages as well. It counts only when it costs no start point
    print(f"races that can leave their start points: {worth[7]} of {worth[8]}, looking again")
    tmp, best, low = tempfile.mkdtemp(prefix="_again", dir=os.path.dirname(files[0])), None, FIX["low"]
    try:
        for more in (AGAIN,) if low else (AGAIN, AGAIN + ("low",)):
            sub = tempfile.mkdtemp(dir=tmp)
            log = io.StringIO()
            with contextlib.redirect_stdout(log):
                got, gates, _, new = build(None, (), sub, more)
                if gates:
                    got = openings(got, gates, new, more)
            old = best[0] if best else worth
            # (or as many start points, in a much larger area with more items: the places race_places finds are nearer then)
            ok = all(got[i] >= old[i] for i in (0, 1, 7)) and (any(got[i] > old[i] for i in (0, 1, 7)) or
                                                               got[3] > old[3] and got[4] > 1.3 * old[4])
            print(f"second look{' with low passages' if 'low' in more else ''}: {got}, " + ("better" if ok else "no better"))
            if ok:
                best = (got, new, log.getvalue())
            if got[7] >= got[8]:
                break
        if best:
            print(best[2], end="")
            for f, g in zip(best[1], files):
                os.replace(f, g)
            print(f"second look kept: races {worth[7]} -> {best[0][7]} of {worth[8]}, starts {worth[0]} -> {best[0][0]}, for Aliens "
                  f"{worth[1]} -> {best[0][1]} of {worth[5]}, waypoints of the main area {worth[4]} -> {best[0][4]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
