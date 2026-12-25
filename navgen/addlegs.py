"""py -I addlegs.py <file.nav> <map.obj> <map.objects.json> <out.nav>

Adds to a finished .nav what the rules headstep and legroom find (navbuild.tall_heads, body_room's 'tight'): 'he' lines (links too low for a
standing Predalien's whole body) and 'wc' lines (drops, climbs and jumps an Alien does not get to on the flat). The graph itself stays:
the stock maps keep the graphs they were tested with. After addroom.py."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import navbuild as nb


def main():
    nav, obj, objects, out = sys.argv[1:5]
    text = open(nav, encoding="cp1252", newline="").read()
    eol = "\r\n" if "\r\n" in text else "\n"
    nodes, edges, swim, he, wc, rooms = [], [], set(), {}, {}, ({}, {})
    lines = text.splitlines()
    for line in lines:
        t = line.split()
        if not t:
            continue
        if t[0] == "n":
            nodes.append(tuple(map(float, t[2:5])))
        elif t[0] == "e":
            a, b, v = int(t[1]), int(t[2]), list(map(float, t[3:6] + t[7:15]))
            if t[6] in ("climb", "climbdown"):   # (enter, exit: the foot first on a climb)
                foot, top = (v[3:6], v[6:9]) if t[6] == "climb" else (v[6:9], v[3:6])
                edges.append((a, b, nb.ClimbPortal(tuple(v[:3]), tuple(foot), tuple(top), tuple(v[9:11])), t[6]))
            elif t[6] in ("walk", "drop", "jump"):
                edges.append((a, b, tuple(v[:3]), t[6]))
        elif t[0] == "hd":
            edges.append((int(t[1]), int(t[2]), tuple(map(float, t[3:6])), "hdrop"))
        elif t[0] == "sn":
            swim.add(int(t[1]))
        elif t[0] == "he":
            he[int(t[1]), int(t[2])] = float(t[3])
        elif t[0] == "wc":
            wc[int(t[1]), int(t[2])] = float(t[3]), int(t[4])
        elif t[0] == "nw":
            rooms[0][int(t[1])] = float(t[2]), float(t[3])
        elif t[0] == "pw":
            rooms[1][int(t[1]), int(t[2])] = float(t[3]), float(t[4])
    nb.MECH = set("touch,switch,teleport,lift,hatch,sideexit,attach".split(","))
    info = nb.MapInfo(objects, r"start", "MP_DM")
    names = ["door_" + l[0] for l in info.lifts]
    tris = nb.load_obj(obj, r"^(volume_|ladder_)", r"^(sky|nonsolid)$", list(info.auto_exclude) + names, info.lowered)
    tris += nb.sky_walls(obj, r"^(volume_|ladder_)", list(info.auto_exclude) + names, info.lowered)
    news = {k: h for k, h in nb.tall_heads(nodes, edges, tris, rooms, swim).items() if h < he.get(k, 1e9) - 0.5}
    legs = {}
    nb.body_room(nodes, edges, tris, swim, legs)
    for pair, (w, more) in legs.items():
        old = wc.get(pair, (w, 0))
        legs[pair] = min(old[0], w), old[1] | more
    if not news and not legs:
        add = []
    else:
        add = [f"he {a} {b} {h:.0f}" for (a, b), h in sorted(news.items())]
        add += [f"wc {a} {b} {w:.1f} {more}" for (a, b), (w, more) in sorted(legs.items())]
    if add:
        text += (eol if text and not text.endswith("\n") else "") + "".join(l + eol for l in add)
    with open(out, "w", encoding="cp1252", newline="") as f:
        f.write(text)
    print(f"{os.path.basename(nav)}: links lower than known {len(news)}, drops, climbs and jumps too narrow to get to {len(legs)}")


if __name__ == "__main__":
    main()
