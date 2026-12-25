"""py -I addroom.py <file.nav> <map.obj> <map.objects.json> <out.nav>

Adds the 'nw', 'pw', 'we', 'cw' and 'wc' lines (navbuild.body_room, climb_room) to a .nav made before 2026-12-24, and changes nothing else in it:
the stock maps keep the graphs they were tested with. Loaders that do not know the lines skip them."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import navbuild as nb


def main():
    nav, obj, objects, out = sys.argv[1:5]
    text = open(nav, encoding="cp1252", newline="").read()
    eol = "\r\n" if "\r\n" in text else "\n"
    text = re.sub(r"(?m)^(nw|pw|we|cw|wc) .*(\r?\n)", "", text)
    nodes, edges, climbs, swim = [], [], [], set()
    for line in text.splitlines():
        t = line.split()
        if not t:
            continue
        if t[0] == "n":
            nodes.append(tuple(map(float, t[2:5])))
        elif t[0] == "e" and t[6] == "walk":
            edges.append((int(t[1]), int(t[2]), tuple(map(float, t[3:6])), "walk"))
        elif t[0] == "e" and t[6] in ("climb", "climbdown"):
            v = list(map(float, t[3:6] + t[7:15]))
            p = nb.ClimbPortal(tuple(v[:3]), tuple(v[3:6]), tuple(v[6:9]), tuple(v[9:11]))
            climbs.append((int(t[1]), int(t[2]), p, t[6]))
        elif t[0] == "e" and t[6] == "drop":
            climbs.append((int(t[1]), int(t[2]), tuple(map(float, t[3:6])), "drop"))
        elif t[0] == "hd":
            climbs.append((int(t[1]), int(t[2]), tuple(map(float, t[3:6])), "hdrop"))
        elif t[0] == "sn":
            swim.add(int(t[1]))
    nb.MECH = set("touch,switch,teleport,lift,hatch,sideexit,attach".split(","))
    info = nb.MapInfo(objects, r"start", "MP_DM")
    names = ["door_" + l[0] for l in info.lifts]
    tris = nb.load_obj(obj, r"^(volume_|ladder_)", r"^(sky|nonsolid)$", list(info.auto_exclude) + names, info.lowered)
    tris += nb.sky_walls(obj, r"^(volume_|ladder_)", list(info.auto_exclude) + names, info.lowered)
    moved, portals, narrow = nb.body_room(nodes, edges, tris, swim)
    aside, shafts = nb.climb_room(nodes, climbs, tris)
    if text and not text.endswith("\n"):
        text += eol
    text += "".join(l + eol for l in nb.room_lines((moved, portals, narrow, aside, shafts)))
    with open(out, "w", encoding="cp1252", newline="") as f:
        f.write(text)
    print(f"{os.path.basename(nav)}: {len(nodes)} waypoints, moved {len(moved)}, portals moved {len(portals)}, "
          f"walk links narrower {len(narrow)}, climbs moved {len(aside)}, climbs narrower {len(shafts)}")


if __name__ == "__main__":
    main()
