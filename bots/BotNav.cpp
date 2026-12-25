#include "BotNav.h"
#include <map>

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <queue>
#include <functional>
#include <algorithm>

namespace avp2bots {

float Dist(const Vec3& a, const Vec3& b)
{
    float dx = a.x - b.x, dy = a.y - b.y, dz = a.z - b.z;
    return std::sqrt(dx * dx + dy * dy + dz * dz);
}

float DistXZ(const Vec3& a, const Vec3& b)
{
    float dx = a.x - b.x, dz = a.z - b.z;
    return std::sqrt(dx * dx + dz * dz);
}

// the measure of Nearest. Vertical distance weighs more: a node on the floor below a catwalk is not "near". Below the feet,
// up to 48 units is a ramp or a step; past that, a lower floor. (The old 150-unit allowance put a bot on
// a landing of Suk-Stronghold on the floor 128 units below, 3 units away horizontally, instead of the
// landing's own node 64 units away: its paths started downstairs and it pushed against the railing.)
static float NearScore(const Vec3& pos, const Vec3& p)
{
    float dy = pos.y - p.y;
    float score = DistXZ(pos, p) + (dy < 0 ? -dy * 3.0f : (dy > 48.0f ? (dy - 48.0f) * 1.5f : 0.0f));
    return score;
}

// an entry of FindPath's open list: the smallest cost first, then the lowest waypoint
static unsigned long long HeapKey(float f, int node)
{
    unsigned bits;
    std::memcpy(&bits, &f, 4);
    return (unsigned long long)bits << 32 | (unsigned)node;
}

BotNav::BotNav() : m_useLifts(false), m_liftSpawnsClosed(false), m_useLadders(false), m_lastExpanded(0), m_agentHeight(0.0f), m_ladderHeight(0.0f), m_crawlWalk(false), m_crawlClimb(false), m_avoid(0), m_springs(false), m_climbScale(1.0f), m_springScale(1.0f), m_highDrops(false), m_swimRim(1e9f), m_swimOn(true) {}

bool PathBias::InCone(const Vec3& p) const
{
    const float dx = p.x - eye.x, dz = p.z - eye.z;
    const float d = sqrtf(dx * dx + dz * dz);
    if (d < 1.0f || d > range || fabsf(p.y - eye.y) > floorDy)
        return false;
    return (dx * fx + dz * fz) >= cosHalf * d;
}

void BotNav::Clear()
{
    LinksChanged();
    m_grid.clear();
    m_gridStart.clear();
    m_gridNX = m_gridNZ = 0;
    m_reach.clear();
    m_ladderNodes.clear();
    for (int k = 0; k < 9; ++k)
    {
        m_compSize[k].clear();
        m_picks[k] = Picks();
    }
    m_map.clear();
    m_nodes.clear();
    m_blocked.clear();
    m_badSpawns.clear();
    m_touch.clear();
    m_spawnPoints.clear();
    m_racePlaces.clear();
    m_playNode = -1;
    m_pressDoors.clear();
    m_touchDoors.clear();
    m_gates.clear();
    m_tasks.clear();
    m_taskGoals.clear();
    m_wheels.clear();
    m_cabins.clear();
    m_nodeHead.clear();
    m_narrow = m_movedPoints = 0;
    m_lowHead.clear();
    for (int i = 0; i < 3; ++i)
        m_componentLow[i].clear();
    m_swimSurface.clear();
    m_swimAir.clear();
    m_acidFirst = -1;
    m_lifts.clear();
    m_liftSpawns.clear();
    for (int i = 0; i < 3; ++i)
        m_home[i].clear();
    m_useDoors.clear();
    m_shaftLinks = 0;
    m_lid.clear();
    m_ladderDoors.clear();
    m_breaks.clear();
    m_component.clear();
    m_componentLadders.clear();
    m_componentClimb.clear();
}

int BotNav::LinkCount() const
{
    int n = 0;
    for (size_t i = 0; i < m_nodes.size(); ++i)
        n += (int)m_nodes[i].links.size();
    return n;
}

// the hatch whose hole the links of the line being read go through ('hx' lines), -1 = none
static int s_addDoor = -1;
static bool s_addAcross = false;   // ... a climb across a shaft ('sc' lines)
static float s_addLowY = 0.0f;
static int s_addLid = -1;    // ... the hatch whose lid the link walks over ('hl' lines)
// what the links of the line being read break ('bx' lines), -1 = nothing
static int s_addBreak = -1;

static int LadderDoorIndex(std::vector<BotNav::LadderDoor>& doors, const char* name)
{
    for (size_t i = 0; i < doors.size(); ++i)
        if (doors[i].door == name)
            return (int)i;
    BotNav::LadderDoor ld;
    ld.door = name;
    doors.push_back(ld);
    return (int)doors.size() - 1;
}

static void AddLink(NavNode& from, int to, const Vec3& portal, NavLinkKind kind, const Vec3& toPos)
{
    NavLink l;
    l.to = to;
    l.portal = portal;
    l.kind = kind;
    l.blocked = false;
    l.head = 1e9f;
    l.wide = 1e9f;
    l.hasEnds = false;
    l.high = false;
    l.swim = false;
    l.rim = 0.0f;
    l.lift = -1;
    l.door = s_addDoor;
    l.lid = s_addLid;
    l.across = s_addAcross;
    l.lowY = s_addLowY;
    l.brk = s_addBreak;
    l.side = false;
    l.hop = l.fall = false;
    l.cabin = -1;
    l.low = 0.0f;
    // cost = path length through the portal; drops are cheap to take but slightly penalised
    // so bots prefer walking routes of similar length
    l.cost = Dist(from.pos, portal) + Dist(portal, toPos);
    if (kind == NAV_DROP)
        l.cost *= 1.25f;
    else if (kind == NAV_JUMP)
        l.cost *= 1.5f;  // jumps can fail: prefer walking routes of similar length
    else if (kind == NAV_CLIMB || kind == NAV_CLIMBDOWN)
        l.cost *= 2.0f;  // climbing is slower than running (and than dropping)
    else if (kind == NAV_SPRING)
        l.cost = l.cost * 1.5f + 150.0f;  // a crouch and half a second in the air, and it can fail (my choice)
    from.links.push_back(l);
}

bool BotNav::Load(const char* path, std::string* error)
{
    Clear();
    FILE* f = std::fopen(path, "r");
    if (!f)
    {
        if (error) *error = std::string("cannot open ") + path;
        return false;
    }

    char line[512];
    bool header = false;
    int lineNo = 0;
    int count[2] = {-1, -1}, got[2] = {0, 0};   // the 'nodes' and 'edges' lines, and the 'n' and 'e' lines read
    while (std::fgets(line, sizeof(line), f))
    {
        ++lineNo;
        if (!header)
        {
            if (std::strncmp(line, "AVP2NAV 1", 9) != 0)
            {
                if (error) *error = "not an AVP2NAV 1 file";
                std::fclose(f);
                Clear();
                return false;
            }
            header = true;
            continue;
        }
        s_addDoor = s_addBreak = s_addLid = -1;
        s_addAcross = false;
        got[0] += line[0] == 'n' && line[1] == ' ';
        got[1] += line[0] == 'e' && line[1] == ' ';
        if (std::strncmp(line, "bx ", 3) == 0)
        {
            // a link through something players break: 'bx <who>\t<names>\t<the link's own line>', read as that line
            char* last = std::strrchr(line, '\t');
            char* tab = std::strchr(line, '\t');
            BreakWay w;
            const int skip = last && (std::strncmp(last + 1, "hd ", 3) == 0 || (m_useLow && std::strncmp(last + 1, "lw ", 3) == 0)) ? 3 : 2;
            if (!last || tab == last || std::strchr(line, '\n') == 0 || (last[1] != 'e' && skip == 2) ||
                std::sscanf(last + skip, "%d %d %f %f %f", &w.from, &w.to, &w.portal.x, &w.portal.y, &w.portal.z) != 5 ||
                w.from < 0 || w.to < 0 || w.from >= (int)m_nodes.size() || w.to >= (int)m_nodes.size())
                continue;
            w.tear = std::strncmp(line + 3, "aliens", 6) == 0;
            w.after = std::strncmp(line + 3, "open", 4) == 0;
            w.open = w.dead = false;
            while (tab < last)
            {
                char* next = std::strchr(tab + 1, '\t');
                w.names.push_back(std::string(tab + 1, next));
                tab = next;
            }
            s_addBreak = (int)m_breaks.size();
            m_breaks.push_back(w);
            std::memmove(line, last + 1, std::strlen(last + 1) + 1);
        }
        if (std::strncmp(line, "sc ", 3) == 0)
        {
            // a climb between two openings of a shaft: 'sc <height of the low wall point>\t<the link's own line>'
            char* tab = std::strchr(line, '\t');
            if (!tab || std::sscanf(line + 3, "%f", &s_addLowY) != 1)
                continue;
            s_addAcross = true;
            ++m_shaftLinks;
            std::memmove(line, tab + 1, std::strlen(tab + 1) + 1);
        }
        if (std::strncmp(line, "hl ", 3) == 0)
        {
            // a walk over a hatch's lid: 'hl <door>\t<the link's own line>'
            char* tab = std::strchr(line, '\t');
            if (!tab)
                continue;
            *tab = 0;
            s_addLid = LadderDoorIndex(m_ladderDoors, line + 3);
            m_lid.resize(m_ladderDoors.size(), 0);
            m_lid[s_addLid] = 1;
            std::memmove(line, tab + 1, std::strlen(tab + 1) + 1);
        }
        if (std::strncmp(line, "hx ", 3) == 0)
        {
            // a link through a hatch's hole: 'hx <door>\t<the link's own line>', read as that line
            char* tab = std::strchr(line, '\t');
            if (!tab)
                continue;
            *tab = 0;
            s_addDoor = LadderDoorIndex(m_ladderDoors, line + 3);
            std::memmove(line, tab + 1, std::strlen(tab + 1) + 1);
        }
        if (line[0] == 'n' && line[1] == ' ')
        {
            int id;
            float x, y, z;
            if (std::sscanf(line + 2, "%d %f %f %f", &id, &x, &y, &z) != 4 || id != (int)m_nodes.size())
            {
                if (error) { char b[64]; std::sprintf(b, "bad node line %d", lineNo); *error = b; }
                std::fclose(f);
                Clear();
                return false;
            }
            NavNode n;
            n.pos = Vec3(x, y, z);
            m_nodes.push_back(n);
        }
        else if (line[0] == 'e' && line[1] == ' ')
        {
            int a, b;
            float px, py, pz;
            char kind[16] = {0};
            float fx, fy, fz, tx, ty, tz, nx = 0, nz = 0;
            const int fields = std::sscanf(line + 2, "%d %d %f %f %f %15s %f %f %f %f %f %f %f %f", &a, &b, &px, &py,
                                           &pz, kind, &fx, &fy, &fz, &tx, &ty, &tz, &nx, &nz);
            if (fields < 6 ||
                a < 0 || b < 0 || a >= (int)m_nodes.size() || b >= (int)m_nodes.size())
            {
                if (error) { char buf[64]; std::sprintf(buf, "bad edge line %d", lineNo); *error = buf; }
                std::fclose(f);
                Clear();
                return false;
            }
            Vec3 portal(px, py, pz);
            if (std::strcmp(kind, "drop") == 0)
            {
                AddLink(m_nodes[a], b, portal, NAV_DROP, m_nodes[b].pos);
            }
            else if (std::strcmp(kind, "jump") == 0)
            {
                AddLink(m_nodes[a], b, portal, NAV_JUMP, m_nodes[b].pos);
            }
            else if (std::strcmp(kind, "climb") == 0 || std::strcmp(kind, "climbdown") == 0)
            {
                if (fields != 14)
                    continue;  // malformed: skip the link, keep the graph
                AddLink(m_nodes[a], b, portal, kind[5] ? NAV_CLIMBDOWN : NAV_CLIMB, m_nodes[b].pos);
                NavLink& up = m_nodes[a].links.back();
                up.hasEnds = true;
                up.enter = Vec3(fx, fy, fz);
                up.exit = Vec3(tx, ty, tz);
                up.normal = Vec3(nx, 0.0f, nz);
            }
            else if (std::strcmp(kind, "ladder") == 0)
            {
                AddLink(m_nodes[a], b, portal, NAV_LADDER, m_nodes[b].pos);
                AddLink(m_nodes[b], a, portal, NAV_LADDER, m_nodes[a].pos);
                if (fields == 12)
                {
                    NavLink& up = m_nodes[a].links.back();
                    NavLink& down = m_nodes[b].links.back();
                    up.hasEnds = down.hasEnds = true;
                    up.enter = down.exit = Vec3(fx, fy, fz);
                    up.exit = down.enter = Vec3(tx, ty, tz);
                }
            }
            else
            {
                AddLink(m_nodes[a], b, portal, NAV_WALK, m_nodes[b].pos);
                AddLink(m_nodes[b], a, portal, NAV_WALK, m_nodes[a].pos);
            }
        }
        else if (line[0] == 's' && line[1] == 'j' && line[2] == ' ')
        {
            // a spring jump (Predators): floor point at the wall, point on the ledge, wall normal
            int a, b;
            float fx, fy, fz, tx, ty, tz, nx, nz;
            if (std::sscanf(line + 3, "%d %d %f %f %f %f %f %f %f %f", &a, &b, &fx, &fy, &fz, &tx, &ty, &tz, &nx, &nz) == 10 &&
                a >= 0 && b >= 0 && a < (int)m_nodes.size() && b < (int)m_nodes.size())
            {
                AddLink(m_nodes[a], b, Vec3(fx, fy, fz), NAV_SPRING, m_nodes[b].pos);
                NavLink& l = m_nodes[a].links.back();
                l.hasEnds = true;
                l.enter = Vec3(fx, fy, fz);
                l.exit = Vec3(tx, ty, tz);
                l.normal = Vec3(nx, 0.0f, nz);
            }
        }
        else if (line[0] == 'h' && line[1] == 'd' && line[2] == ' ')
        {
            // a high drop (Predators, Aliens): the border point on the upper floor; walked off like a drop. Cost: the
            // way across plus the fall's time at a run (a 900-unit fall takes about 0.95 s; my weights), x1.25 as drops
            int a, b;
            float px, py, pz, lx, ly, lz;
            const int got = std::sscanf(line + 3, "%d %d %f %f %f %f %f %f", &a, &b, &px, &py, &pz, &lx, &ly, &lz);
            if (got >= 5 && a >= 0 && b >= 0 && a < (int)m_nodes.size() && b < (int)m_nodes.size() && a != b)
            {
                const Vec3 portal(px, py, pz);
                AddLink(m_nodes[a], b, portal, NAV_DROP, m_nodes[b].pos);
                NavLink& l = m_nodes[a].links.back();
                l.high = true;
                // navs from 2026-12-20 on: the landing past the edge (the lower waypoint can lie under the upper floor,
                // and a bot heading for it stood on the edge: FAKEDROP)
                if (got == 8)
                {
                    l.hasEnds = true;
                    l.enter = portal;
                    l.exit = Vec3(lx, ly, lz);
                }
                const float fall = portal.y - m_nodes[b].pos.y;
                l.cost = 1.25f * (DistXZ(m_nodes[a].pos, portal) + DistXZ(portal, m_nodes[b].pos) + 0.4f * (fall > 0.0f ? fall : 0.0f));
                // never below the straight line: FindPath's estimate is the 3D distance, and a cost under it (half
                // the height for a sheer drop) made the search miss shorter ways and some drops (review 2026-12-19)
                const float line = Dist(m_nodes[a].pos, m_nodes[b].pos);
                if (l.cost < line)
                    l.cost = line;
            }
        }
        else if (std::strncmp(line, "lx ", 3) == 0)
        {
            // a ladder link through a hatch, or found by the wider rules
            int a, b, side = 0;
            float px, py, pz, fx, fy, fz, tx, ty, tz;
            char door[128] = {0};
            if (std::sscanf(line + 3, "%d %d %f %f %f %f %f %f %f %f %f %d %127[^\r\n]", &a, &b, &px, &py, &pz, &fx, &fy, &fz,
                            &tx, &ty, &tz, &side, door) == 13 &&
                a >= 0 && b >= 0 && a < (int)m_nodes.size() && b < (int)m_nodes.size() && a != b)
            {
                const int d = std::strcmp(door, "-") != 0 ? LadderDoorIndex(m_ladderDoors, door) : -1;
                const Vec3 portal(px, py, pz);
                AddLink(m_nodes[a], b, portal, NAV_LADDER, m_nodes[b].pos);
                AddLink(m_nodes[b], a, portal, NAV_LADDER, m_nodes[a].pos);
                NavLink& up = m_nodes[a].links.back();
                NavLink& down = m_nodes[b].links.back();
                up.hasEnds = down.hasEnds = true;
                up.enter = down.exit = Vec3(fx, fy, fz);
                up.exit = down.enter = Vec3(tx, ty, tz);
                up.door = down.door = d;
                up.side = down.side = side != 0;
                up.hop = down.hop = side == 2;
            }
        }
        else if (std::strncmp(line, "ld ", 3) == 0)
        {
            // a ladder that ends high above the floor: down it and a safe fall, one way (top -> foot)
            int a, b;
            float px, py, pz, fx, fy, fz, tx, ty, tz;
            if (std::sscanf(line + 3, "%d %d %f %f %f %f %f %f %f %f %f", &a, &b, &px, &py, &pz, &fx, &fy, &fz, &tx, &ty, &tz) == 11 &&
                a >= 0 && b >= 0 && a < (int)m_nodes.size() && b < (int)m_nodes.size() && a != b)
            {
                AddLink(m_nodes[a], b, Vec3(px, py, pz), NAV_LADDER, m_nodes[b].pos);
                NavLink& down = m_nodes[a].links.back();
                down.hasEnds = down.side = down.fall = true;
                down.enter = Vec3(tx, ty, tz);
                down.exit = Vec3(fx, fy, fz);
            }
        }
        else if (std::strncmp(line, "lxpress ", 8) == 0)
        {
            char button[128] = {0}, door[128] = {0};
            if (std::sscanf(line + 8, "%127[^\t\r\n]\t%127[^\r\n]", button, door) == 2)
                for (size_t i = 0; i < m_ladderDoors.size(); ++i)
                    if (m_ladderDoors[i].door == door)
                        m_ladderDoors[i].buttons.push_back(button);
        }
        else if (std::strncmp(line, "usedoor ", 8) == 0)
        {
            char name[128] = {0};
            if (std::sscanf(line + 8, "%127[^\r\n]", name) == 1)   // names may hold spaces
                m_useDoors.push_back(name);
        }
        else if (std::strncmp(line, "playarea ", 9) == 0)
        {
            int n;
            if (std::sscanf(line + 9, "%d", &n) == 1 && n >= 0 && n < (int)m_nodes.size())
                m_playNode = n;
        }
        else if (std::strncmp(line, "spawnpt ", 8) == 0)
        {
            Vec3 p(0, 0, 0);
            RacePlace r;
            const int got = std::sscanf(line + 8, "%f %f %f %7s", &p.x, &p.y, &p.z, r.races);
            r.pos = p;
            if (got == 4)
                m_racePlaces.push_back(r);
            else if (got == 3)
                m_spawnPoints.push_back(p);
        }
        else if (std::strncmp(line, "touch ", 6) == 0)
        {
            char name[128] = {0};
            if (std::sscanf(line + 6, "%127[^\r\n]", name) == 1)
                m_touch.push_back(name);
        }
        else if (std::strncmp(line, "touchdoor ", 10) == 0)
        {
            char trig[128] = {0}, door[128] = {0};
            if (std::sscanf(line + 10, "%127[^\t\r\n]\t%127[^\r\n]", trig, door) == 2)
            {
                PressDoor p;
                p.button = trig;
                p.door = door;
                m_touchDoors.push_back(p);
            }
        }
        else if (std::strncmp(line, "lf ", 3) == 0)
        {
            // a lift cabin, one way: 'lf <a> <b> <C|O: the door's state when the cabin is at a> <switch in reach of a 0|1>
            // <enter> <cabin> <exit> <cabin floor above the door's bottom> <switch>\t<door>'
            Cabin v;
            int call = 0, used = 0;
            char st = 0;
            char button[128] = {0}, door[128] = {0};
            if (std::sscanf(line + 3, "%d %d %c %d %f %f %f %f %f %f %f %f %f %f %n", &v.a, &v.b, &st, &call, &v.enter.x, &v.enter.y,
                            &v.enter.z, &v.cabin.x, &v.cabin.y, &v.cabin.z, &v.exit.x, &v.exit.y, &v.exit.z, &v.floorOff, &used) == 14 &&
                std::sscanf(line + 3 + used, "%127[^\t\r\n]\t%127[^\r\n]", button, door) == 2 &&
                v.a >= 0 && v.b >= 0 && v.a < (int)m_nodes.size() && v.b < (int)m_nodes.size() && v.a != v.b)
            {
                v.atOpen = st == 'O';
                v.call = call != 0;
                v.button = button;
                v.door = door;
                AddLink(m_nodes[v.a], v.b, v.cabin, NAV_CABIN, m_nodes[v.b].pos);
                NavLink& l = m_nodes[v.a].links.back();
                l.hasEnds = true;
                l.enter = v.enter;
                l.exit = v.exit;
                l.cabin = (int)m_cabins.size();
                l.cost += 3000.0f;   // the wait and the ride, in run distance (10-20 s; my weight)
                m_cabins.push_back(v);
            }
        }
        else if (std::strncmp(line, "gate ", 5) == 0)
        {
            char door[128] = {0}, button[128] = {0}, unlocker[128] = {0};
            if (std::sscanf(line + 5, "%127[^\t\r\n]\t%127[^\t\r\n]\t%127[^\t\r\n]", door, button, unlocker) >= 2)
            {
                Gate g;
                g.door = door;
                g.button = button;
                g.unlocker = unlocker;
                m_gates.push_back(g);
            }
        }
        else if (std::strncmp(line, "task ", 5) == 0)
        {
            char kind[16] = {0}, how[4] = {0}, object[128] = {0}, until[128] = {0};
            if (std::sscanf(line + 5, "%15s %3[^\t\r\n]\t%127[^\t\r\n]\t%127[^\t\r\n]", kind, how, object, until) >= 3)
            {
                Task t;
                t.kind = kind;
                t.how = how[0];
                t.object = object;
                t.until = until;
                m_tasks.push_back(t);
            }
        }
        else if (std::strncmp(line, "tb ", 3) == 0)
        {
            Vec3 p, q;
            if (!m_tasks.empty() && std::sscanf(line + 3, "%f %f %f %f %f %f", &p.x, &p.y, &p.z, &q.x, &q.y, &q.z) == 6)
            {
                m_tasks.back().boxes.push_back(p);
                m_tasks.back().boxes.push_back(q);
            }
        }
        else if (std::strncmp(line, "taskgoal\t", 9) == 0)
        {
            char name[128] = {0};
            if (std::sscanf(line + 9, "%127[^\r\n]", name) == 1)
                m_taskGoals.push_back(name);
        }
        else if (std::strncmp(line, "wheel\t", 6) == 0)
        {
            char button[128] = {0}, shown[256] = {0}, dial[256] = {0};
            if (std::sscanf(line + 6, "%127[^\t\r\n]\t%255[^\t\r\n]\t%255[^\t\r\n]", button, shown, dial) == 3)
            {
                Wheel w;
                w.button = button;
                for (int side = 0; side < 2; ++side)
                    for (char* s = std::strtok(side ? dial : shown, "|"); s; s = std::strtok(0, "|"))
                        (side ? w.dial : w.shown).push_back(s);
                m_wheels.push_back(w);
            }
        }
        else if (std::strncmp(line, "press ", 6) == 0)
        {
            char button[128] = {0}, door[128] = {0};
            if (std::sscanf(line + 6, "%127[^\t\r\n]\t%127[^\r\n]", button, door) == 2)
            {
                PressDoor p;
                p.button = button;
                p.door = door;
                m_pressDoors.push_back(p);
            }
        }
        else if (std::strncmp(line, "tp ", 3) == 0)
        {
            // a teleporter: the trigger's place on the floor, then where it sends (its own line: older loaders skip it)
            int a, b;
            float px, py, pz, dx, dy, dz;
            if (std::sscanf(line + 3, "%d %d %f %f %f %f %f %f", &a, &b, &px, &py, &pz, &dx, &dy, &dz) == 8 && a >= 0 &&
                b >= 0 && a < (int)m_nodes.size() && b < (int)m_nodes.size() && a != b)
            {
                AddLink(m_nodes[a], b, Vec3(px, py, pz), NAV_TELEPORT, m_nodes[b].pos);
                NavLink& l = m_nodes[a].links.back();
                l.hasEnds = true;
                l.enter = l.portal;
                l.exit = Vec3(dx, dy, dz);
                // the way is free, but FindPath's estimate is the straight line: a cost under it would break the search
                const float line3 = Dist(m_nodes[a].pos, m_nodes[b].pos);
                if (l.cost < line3)
                    l.cost = line3;
            }
        }
        else if (std::strncmp(line, "sn ", 3) == 0)
        {
            // a swim waypoint: the water's surface there, whether it is open above (air), the bed
            int id, air = 1;
            float surf, bed = 0.0f;
            if (std::sscanf(line + 3, "%d %f %d %f", &id, &surf, &air, &bed) >= 2 && id >= 0 && id < (int)m_nodes.size())
            {
                if (m_swimSurface.size() != m_nodes.size())
                {
                    m_swimSurface.assign(m_nodes.size(), 1e9f);
                    m_swimAir.assign(m_nodes.size(), 0);
                }
                m_swimSurface[id] = surf;
                m_swimAir[id] = air ? 1 : 0;
            }
        }
        else if (std::strncmp(line, "sw ", 3) == 0)
        {
            // a link at a swim waypoint (its own line: older loaders skip it). Swimming is about half as fast as
            // running (LiquidSpeed 165 / 175 / 225 against RunSpeed 320 / 340 / 410): twice the cost, so a bridge of
            // similar length wins; the way out can fail (my weights)
            int a, b;
            float px, py, pz;
            char kind[16] = {0};
            if (std::sscanf(line + 3, "%d %d %f %f %f %15s", &a, &b, &px, &py, &pz, kind) == 6 && a >= 0 && b >= 0 &&
                a < (int)m_nodes.size() && b < (int)m_nodes.size() && a != b)
            {
                const Vec3 portal(px, py, pz);
                if (std::strcmp(kind, "swimout") == 0 || std::strcmp(kind, "swimdrop") == 0)
                {
                    const bool out = kind[4] == 'o';
                    AddLink(m_nodes[a], b, portal, out ? NAV_SWIMOUT : NAV_DROP, m_nodes[b].pos);
                    NavLink& l = m_nodes[a].links.back();
                    l.swim = true;
                    l.cost = out ? l.cost * 2.0f + 100.0f : l.cost * 1.6f;
                    if (out)   // (the 'sn' lines come before the 'sw' lines)
                        l.rim = IsSwim(a) ? m_nodes[b].pos.y - SwimSurface(a) : 1e8f;
                }
                else
                {
                    AddLink(m_nodes[a], b, portal, NAV_WALK, m_nodes[b].pos);
                    m_nodes[a].links.back().swim = true;
                    m_nodes[a].links.back().cost *= 2.0f;
                    AddLink(m_nodes[b], a, portal, NAV_WALK, m_nodes[a].pos);
                    m_nodes[b].links.back().swim = true;
                    m_nodes[b].links.back().cost *= 2.0f;
                }
            }
        }
        else if (m_useAcid && std::strncmp(line, "an ", 3) == 0)
        {
            // a waypoint in a liquid that hurts: 'an <k> <x> <feet y> <z> <surface y> <bed y>', the last waypoints of the file
            int id;
            NavNode n;
            float surf, bed;
            const int first = m_acidFirst < 0 ? (int)m_nodes.size() : m_acidFirst;
            if (std::sscanf(line + 3, "%d %f %f %f %f %f", &id, &n.pos.x, &n.pos.y, &n.pos.z, &surf, &bed) == 6 && first + id == (int)m_nodes.size())
            {
                m_acidFirst = first;
                m_nodes.push_back(n);
                m_swimSurface.resize(m_nodes.size(), 1e9f);
                m_swimAir.resize(m_nodes.size(), 0);
                m_swimSurface.back() = surf;
                m_swimAir.back() = 1;
            }
        }
        else if (m_acidFirst >= 0 && std::strncmp(line, "al ", 3) == 0)
        {
            // 'al <a> <b> <portal> swim' (both ways between two of them) | 'out' | 'swimout' | 'jump' (one way to waypoint b of the
            // graph) | 'climb' | 'swimclimb' <wall point's height> <foot> <top> <normal>
            int a, b;
            float px, py, pz, v[9];
            char kind[16] = {0};
            const int fields = std::sscanf(line + 3, "%d %d %f %f %f %15s %f %f %f %f %f %f %f %f %f", &a, &b, &px, &py, &pz, kind, &v[0], &v[1],
                                           &v[2], &v[3], &v[4], &v[5], &v[6], &v[7], &v[8]);
            const bool swim = std::strcmp(kind, "swim") == 0;
            a += m_acidFirst;
            b += swim ? m_acidFirst : 0;
            if (fields >= 6 && a >= m_acidFirst && a < (int)m_nodes.size() && b >= (swim ? m_acidFirst : 0) && b < (swim ? (int)m_nodes.size() : m_acidFirst) && a != b && m_nodes[b].lift < 0)
            {
                const Vec3 portal(px, py, pz);
                const bool climb = std::strstr(kind, "climb") != 0;
                if (climb && fields != 15)
                    continue;
                AddLink(m_nodes[a], b, portal, climb ? NAV_CLIMB : std::strcmp(kind, "swimout") == 0 ? NAV_SWIMOUT :
                        std::strcmp(kind, "jump") == 0 ? NAV_JUMP : NAV_WALK, m_nodes[b].pos);
                NavLink& l = m_nodes[a].links.back();
                l.swim = true;
                l.cost *= 4.0f;   // the shortest way through it (my choice; swimming is half as fast as running)
                if (l.kind == NAV_SWIMOUT)
                    l.rim = m_nodes[b].pos.y - m_swimSurface[a];
                if (climb)
                {
                    l.hasEnds = true;
                    l.enter = Vec3(v[1], v[2], v[3]);
                    l.exit = Vec3(v[4], v[5], v[6]);
                    l.normal = Vec3(v[7], 0.0f, v[8]);
                    l.across = kind[0] == 's';
                    l.lowY = l.across ? v[0] : 0.0f;
                }
                if (swim)
                {
                    AddLink(m_nodes[b], a, portal, NAV_WALK, m_nodes[a].pos);
                    m_nodes[b].links.back().swim = true;
                    m_nodes[b].links.back().cost *= 4.0f;
                }
            }
        }
        else if (m_useLow && std::strncmp(line, "ln ", 3) == 0)
        {
            // a waypoint in a low passage, numbered on from the ordinary ones (written after them, before the lifts)
            int id;
            NavNode n;
            float h;
            if (std::sscanf(line + 3, "%d %f %f %f %f", &id, &n.pos.x, &n.pos.y, &n.pos.z, &h) == 5 && id == (int)m_nodes.size() && h > 0.0f)
            {
                m_nodes.push_back(n);
                m_lowHead.resize(m_nodes.size(), 0.0f);
                m_lowHead[id] = h;
            }
        }
        else if (m_useLow && std::strncmp(line, "lw ", 3) == 0)
        {
            int a, b;
            float px, py, pz, h;
            char kind[16] = {0};
            if (std::sscanf(line + 3, "%d %d %f %f %f %f %15s", &a, &b, &px, &py, &pz, &h, kind) == 7 && a >= 0 && b >= 0 &&
                a < (int)m_nodes.size() && b < (int)m_nodes.size() && a != b && h > 0.0f)
            {
                const Vec3 portal(px, py, pz);
                const bool walk = std::strcmp(kind, "low") == 0;
                AddLink(m_nodes[a], b, portal, walk ? NAV_WALK : std::strcmp(kind, "lowjump") == 0 ? NAV_JUMP : NAV_DROP, m_nodes[b].pos);
                m_nodes[a].links.back().low = h;
                m_nodes[a].links.back().head = h;
                if (walk)
                {
                    AddLink(m_nodes[b], a, portal, NAV_WALK, m_nodes[a].pos);
                    m_nodes[b].links.back().low = h;
                    m_nodes[b].links.back().head = h;
                }
            }
        }
        else if (m_useLifts && std::strncmp(line, "lift ", 5) == 0)
        {
            // its two places on the platform become waypoints after the file's own (older loaders skip the lines)
            int num;
            Vec3 p;
            LiftInfo l;
            float y1;
            char how[16] = {0}, door[128] = {0};
            if (std::sscanf(line + 5, "%d %f %f %f %f %f %f %f %f %15s\t%127[^\r\n]", &num, &p.x, &p.y, &p.z, &y1, &l.x0, &l.z0,
                            &l.x1, &l.z1, how, door) == 11 && num == (int)m_lifts.size())
            {
                l.door = door;
                l.how = how[0];
                l.at[0] = p;
                l.at[1] = Vec3(p.x, y1, p.z);
                for (int e = 0; e < 2; ++e)
                {
                    NavNode n;
                    n.pos = l.at[e];
                    n.lift = num;
                    n.liftLevel = e;
                    l.node[e] = (int)m_nodes.size();
                    m_nodes.push_back(n);
                }
                // the ride: a lift at 200 units/s is slower than a run (260-350), and it must be called and waited for
                // (6 to 16 s from the call to the way off in matches): a walk up to 1500 units longer is preferred
                for (int e = 0; e < 2; ++e)
                {
                    AddLink(m_nodes[l.node[e]], l.node[1 - e], l.at[1 - e], NAV_LIFT, l.at[1 - e]);
                    m_nodes[l.node[e]].links.back().lift = num;
                    m_nodes[l.node[e]].links.back().cost = 1.5f * std::fabs(y1 - p.y) + 1500.0f;
                }
                m_lifts.push_back(l);
            }
        }
        else if (m_useLifts && std::strncmp(line, "la ", 3) == 0)
        {
            int num, level, node;
            Vec3 p;
            char ways[8] = {0};
            if (std::sscanf(line + 3, "%d %d %d %f %f %f %7s", &num, &level, &node, &p.x, &p.y, &p.z, ways) == 7 && num >= 0 &&
                num < (int)m_lifts.size() && (level == 0 || level == 1) && node >= 0 && node < (int)m_nodes.size())
            {
                const LiftInfo& l = m_lifts[num];
                if (std::strchr(ways, 'i'))
                {
                    AddLink(m_nodes[node], l.node[level], p, NAV_LIFT, l.at[level]);
                    m_nodes[node].links.back().lift = num;
                    m_nodes[node].links.back().cost += 150.0f;
                }
                if (std::strchr(ways, 'o'))
                {
                    AddLink(m_nodes[l.node[level]], node, p, NAV_LIFT, m_nodes[node].pos);
                    m_nodes[l.node[level]].links.back().lift = num;
                }
            }
        }
        else if (m_useLifts && std::strncmp(line, "liftspawn ", 10) == 0)
        {
            Vec3 p;
            if (std::sscanf(line + 10, "%f %f %f", &p.x, &p.y, &p.z) == 3)
                m_liftSpawns.push_back(p);
        }
        else if (m_useLifts && std::strncmp(line, "lb ", 3) == 0)
        {
            int num;
            char button[128] = {0};
            if (std::sscanf(line + 3, "%d\t%127[^\r\n]", &num, button) == 2 && num >= 0 && num < (int)m_lifts.size())
                m_lifts[num].buttons.push_back(button);
        }
        else if (std::strncmp(line, "hn ", 3) == 0)
        {
            int id;
            float h;
            if (std::sscanf(line + 3, "%d %f", &id, &h) == 2 && id >= 0 && id < (int)m_nodes.size())
            {
                if (m_nodeHead.size() != m_nodes.size())
                    m_nodeHead.assign(m_nodes.size(), 1e9f);
                m_nodeHead[id] = h;
            }
        }
        else if (std::strncmp(line, "he ", 3) == 0)
        {
            // the link a -> b, and b -> a when it is a two-way walk
            int a, b;
            float h;
            if (std::sscanf(line + 3, "%d %d %f", &a, &b, &h) == 3 && a >= 0 && b >= 0 && a < (int)m_nodes.size() &&
                b < (int)m_nodes.size())
            {
                for (size_t i = 0; i < m_nodes[a].links.size(); ++i)
                    if (m_nodes[a].links[i].to == b)
                        m_nodes[a].links[i].head = h < m_nodes[a].links[i].head ? h : m_nodes[a].links[i].head;
                for (size_t i = 0; i < m_nodes[b].links.size(); ++i)
                    if (m_nodes[b].links[i].to == a && m_nodes[b].links[i].kind == NAV_WALK)
                        m_nodes[b].links[i].head = h < m_nodes[b].links[i].head ? h : m_nodes[b].links[i].head;
            }
        }
        else if (std::strncmp(line, "nw ", 3) == 0)
        {
            int id;
            float x, z;
            if (m_useRoom && std::sscanf(line + 3, "%d %f %f", &id, &x, &z) == 3 && id >= 0 && id < (int)m_nodes.size())
            {
                m_nodes[id].pos.x = x;
                m_nodes[id].pos.z = z;
                ++m_movedPoints;
            }
        }
        else if (std::strncmp(line, "pw ", 3) == 0 || std::strncmp(line, "we ", 3) == 0)
        {
            // the walk link a - b, both ways
            int a, b;
            float x, z = 0.0f;
            const bool portal = line[0] == 'p';
            if (m_useRoom && std::sscanf(line + 3, "%d %d %f %f", &a, &b, &x, &z) == (portal ? 4 : 3) && a >= 0 && b >= 0 &&
                a < (int)m_nodes.size() && b < (int)m_nodes.size())
            {
                for (int side = 0; side < 2; ++side)
                {
                    std::vector<NavLink>& ls = m_nodes[side ? b : a].links;
                    for (size_t i = 0; i < ls.size(); ++i)
                    {
                        if (ls[i].to != (side ? a : b) || ls[i].kind != NAV_WALK)
                            continue;
                        if (portal)
                        {
                            ls[i].portal.x = x;
                            ls[i].portal.z = z;
                        }
                        else
                            ls[i].wide = x;
                    }
                }
                ++(portal ? m_movedPoints : m_narrow);
            }
        }
        else if (std::strncmp(line, "cw ", 3) == 0)
        {
            // the wall climb a -> b, moved along the wall to where an Alien's body gets by: its wall point, the foot with it
            int a, b;
            float x, z;
            if (m_useRoom && std::sscanf(line + 3, "%d %d %f %f", &a, &b, &x, &z) == 4 && a >= 0 && b >= 0 && a < (int)m_nodes.size() &&
                b < (int)m_nodes.size())
            {
                std::vector<NavLink>& ls = m_nodes[a].links;
                for (size_t i = 0; i < ls.size(); ++i)
                    if (ls[i].to == b && ls[i].hasEnds && (ls[i].kind == NAV_CLIMB || ls[i].kind == NAV_CLIMBDOWN))
                    {
                        Vec3& foot = ls[i].enter.y < ls[i].exit.y ? ls[i].enter : ls[i].exit;
                        foot.x += x - ls[i].portal.x;
                        foot.z += z - ls[i].portal.z;
                        ls[i].portal.x = x;
                        ls[i].portal.z = z;
                    }
                ++m_movedPoints;
            }
        }
        else if (std::strncmp(line, "wc ", 3) == 0)
        {
            // the wall climb a -> b, in a shaft too narrow for an Alien, or with a way to its ledge on the flat that is
            // (down & 1: the drop a -> b, too; & 2: the jump a -> b, too)
            int a, b, down;
            float w;
            if (m_useRoom && std::sscanf(line + 3, "%d %d %f %d", &a, &b, &w, &down) == 4 && a >= 0 && b >= 0 && a < (int)m_nodes.size() &&
                b < (int)m_nodes.size())
            {
                std::vector<NavLink>& ls = m_nodes[a].links;
                for (size_t i = 0; i < ls.size(); ++i)
                    if (ls[i].to == b && (ls[i].kind == NAV_CLIMB || ls[i].kind == NAV_CLIMBDOWN || ((down & 1) && ls[i].kind == NAV_DROP) ||
                                           ((down & 2) && ls[i].kind == NAV_JUMP)))
                        ls[i].wide = w;
                ++m_narrow;
            }
        }
        else if (std::strncmp(line, "badspawn ", 9) == 0)
        {
            float x, y, z;
            char who[16] = {0};
            if (std::sscanf(line + 9, "%f %f %f %15s", &x, &y, &z, who) == 4)
            {
                BadSpawn b;
                b.pos = Vec3(x, y, z);
                const bool humansOnly = std::strcmp(who, "humans") == 0;
                b.bad[SPAWN_HUMAN] = std::strcmp(who, "aliens") != 0;
                b.bad[SPAWN_PREDATOR] = b.bad[SPAWN_HUMAN] && !humansOnly;
                b.bad[SPAWN_ALIEN] = std::strcmp(who, "walkers") != 0 && !humansOnly;
                m_badSpawns.push_back(b);
            }
        }
        else if (std::strncmp(line, "map ", 4) == 0)
        {
            char name[128] = {0};
            if (std::sscanf(line + 4, "%127s", name) == 1)
                m_map = name;
        }
        else if (std::strncmp(line, "nodes ", 6) == 0)
            count[0] = std::atoi(line + 6);
        else if (std::strncmp(line, "edges ", 6) == 0)
            count[1] = std::atoi(line + 6);
        // other lines (params) are informative only
    }
    std::fclose(f);
    s_addDoor = s_addBreak = s_addLid = -1;
    s_addAcross = false;
    if (count[0] >= 0 && (count[0] != got[0] || count[1] != got[1]))   // (cut off, by a copy that failed or a full disk: no bots rather than bots without ways)
    {
        if (error)
        {
            char buf[96];
            std::sprintf(buf, "damaged file: %d of %d waypoints, %d of %d links", got[0], count[0], got[1], count[1]);
            *error = buf;
        }
        Clear();
        return false;
    }

    if (m_nodes.empty())
    {
        if (error) *error = "no nodes";
        return false;
    }
    m_blocked.assign(m_nodes.size(), 0);
    BuildGrid();
    BuildComponents();
    return true;
}

bool BotNav::IsUseDoor(const char* name) const
{
    for (size_t i = 0; i < m_useDoors.size(); ++i)
    {
        const char* a = m_useDoors[i].c_str();
        const char* b = name;
        while (*a && *b && (*a | 32) == (*b | 32))
            ++a, ++b;
        if (!*a && !*b)
            return true;
    }
    return false;
}

bool BotNav::IsTouchTrigger(const char* name) const
{
    for (size_t i = 0; name && i < m_touch.size(); ++i)
        if (m_touch[i] == name)
            return true;
    return false;
}

bool BotNav::TeleportEnd(const Vec3& pos, float radius, Vec3* end) const
{
    float best = radius;
    bool found = false;
    for (size_t k = 0; k < m_nodes.size(); ++k)
        for (size_t i = 0; i < m_nodes[k].links.size(); ++i)
        {
            const NavLink& l = m_nodes[k].links[i];
            const float d = l.kind == NAV_TELEPORT ? Dist(l.portal, pos) : radius;
            if (d < best)
            {
                best = d;
                *end = l.exit;
                found = true;
            }
        }
    return found;
}

bool BotNav::IsBadSpawn(const Vec3& pos, SpawnKind kind) const
{
    for (size_t i = 0; i < m_badSpawns.size(); ++i)
        if (m_badSpawns[i].bad[kind] && Dist(pos, m_badSpawns[i].pos) < 32.0f)
            return true;
    for (size_t i = 0; m_liftSpawnsClosed && i < m_liftSpawns.size(); ++i)
        if (Dist(pos, m_liftSpawns[i]) < 32.0f)
            return true;
    return false;
}

void BotNav::UseLadders(bool use)
{
    m_useLadders = use;
}

void BotNav::SetSwim(bool on)
{
    if (on == m_swimOn)
        return;
    m_swimOn = on;
    if (!m_nodes.empty())
        BuildComponents();
}

int BotNav::PreferDrops(DropLands lands, int* kept)
{
    int removed = 0;
    for (size_t k = 0; k < m_nodes.size(); ++k)
    {
        std::vector<NavLink>& ls = m_nodes[k].links;
        for (size_t i = 0; i < ls.size();)
        {
            bool drop = false;
            if (ls[i].kind == NAV_CLIMBDOWN)
                for (size_t j = 0; j < ls.size() && !drop; ++j)
                {
                    drop = j != i && ls[j].to == ls[i].to && !ls[j].high && (ls[j].kind == NAV_DROP || ls[j].kind == NAV_JUMP);
                    // a landing under the ledge itself, over a deeper shaft (UMP3 observation: the only way out of the upper
                    // tunnel, 961 -> 704): nobody falls there, an Alien climbs down
                    if (drop && lands && ls[j].kind == NAV_DROP && !lands(ls[j].portal, m_nodes[k].pos, m_nodes[ls[j].to].pos, 24.0f))
                    {
                        drop = false;
                        if (!lands(ls[j].portal, m_nodes[k].pos, m_nodes[ls[j].to].pos, 16.0f))
                            ls[j].blocked = true;
                        if (kept)
                            ++*kept;
                    }
                }
            if (drop)
            {
                ls.erase(ls.begin() + i);
                ++removed;
            }
            else
                ++i;
        }
    }
    LinksChanged();
    if (removed)
        BuildComponents();
    return removed;
}

void BotNav::SetLidOpen(int ladderDoor, bool open)
{
    if (HasLid(ladderDoor) && m_lid[ladderDoor] != (open ? 2 : 1))
    {
        m_lid[ladderDoor] = open ? 2 : 1;
        Changed();
    }
}

int BotNav::DropLids()
{
    int removed = 0;
    for (size_t k = 0; k < m_nodes.size(); ++k)
    {
        std::vector<NavLink>& ls = m_nodes[k].links;
        for (size_t i = 0; i < ls.size();)
            if (ls[i].lid >= 0)
            {
                ls.erase(ls.begin() + i);
                ++removed;
            }
            else
                ++i;
    }
    m_lid.clear();
    LinksChanged();
    if (removed)
        BuildComponents();
    return removed;
}

int BotNav::DropLadderLinks(bool hatches, bool sides)
{
    int removed = 0;
    for (size_t k = 0; k < m_nodes.size(); ++k)
    {
        std::vector<NavLink>& ls = m_nodes[k].links;
        for (size_t i = 0; i < ls.size();)
            if ((hatches && ls[i].door >= 0) || (sides && ls[i].kind == NAV_LADDER && ls[i].side))
            {
                ls.erase(ls.begin() + i);
                ++removed;
            }
            else
                ++i;
    }
    LinksChanged();
    if (removed)
        BuildComponents();
    return removed;
}

int BotNav::DropBreaks()
{
    int removed = 0;
    for (size_t k = 0; k < m_nodes.size(); ++k)
    {
        std::vector<NavLink>& ls = m_nodes[k].links;
        for (size_t i = 0; i < ls.size();)
            if (ls[i].brk >= 0)
            {
                ls.erase(ls.begin() + i);
                ++removed;
            }
            else
                ++i;
    }
    m_breaks.clear();
    LinksChanged();
    if (removed)
        BuildComponents();
    return removed;
}

int BotNav::SwimClimbs(bool drop)
{
    int found = 0;
    for (size_t k = 0; k < m_nodes.size(); ++k)
    {
        std::vector<NavLink>& ls = m_nodes[k].links;
        for (size_t i = 0; IsSwim((int)k) && i < ls.size();)
            if (ls[i].kind == NAV_CLIMB)
            {
                ++found;
                if (drop)
                    ls.erase(ls.begin() + i);
                else
                    ++i;
            }
            else
                ++i;
    }
    if (found && drop)
    {
        LinksChanged();
        BuildComponents();
    }
    return found;
}

void BotNav::SetBreakOpen(int way, bool open, bool dead)
{
    if (way < 0 || way >= (int)m_breaks.size() || (m_breaks[way].open == open && m_breaks[way].dead == dead))
        return;
    m_breaks[way].open = open;
    m_breaks[way].dead = dead;
    BuildComponents();
}

int BotNav::LadderLinks(bool hatches) const
{
    int n = 0;
    for (size_t k = 0; k < m_nodes.size(); ++k)
        for (size_t i = 0; i < m_nodes[k].links.size(); ++i)
            n += m_nodes[k].links[i].kind == NAV_LADDER && (hatches ? m_nodes[k].links[i].door >= 0 : m_nodes[k].links[i].side);
    return n;
}

int BotNav::HoleLinks() const
{
    int n = 0;
    for (size_t k = 0; k < m_nodes.size(); ++k)
        for (size_t i = 0; i < m_nodes[k].links.size(); ++i)
            n += m_nodes[k].links[i].kind != NAV_LADDER && m_nodes[k].links[i].door >= 0;
    return n;
}

void BotNav::BuildGrid()
{
    m_grid.clear();
    m_gridStart.clear();
    m_gridNX = m_gridNZ = 0;
    m_reach.assign(m_nodes.size(), 0.0f);
    float x1 = -1e30f, z1 = -1e30f;
    m_gridX = m_gridZ = 1e30f;
    size_t n = 0;
    for (size_t i = 0; i < m_nodes.size(); ++i)
    {
        const Vec3& p = m_nodes[i].pos;
        for (size_t k = 0; k < m_nodes[i].links.size(); ++k)
            for (int e = 0; e < 2; ++e)
            {
                const Vec3& q = e ? m_nodes[m_nodes[i].links[k].to].pos : m_nodes[i].links[k].portal;
                m_reach[i] = std::max(m_reach[i], std::max(std::fabs(q.x - p.x), std::max(std::fabs(q.y - p.y), std::fabs(q.z - p.z))));
            }
        if (m_nodes[i].lift >= 0)
            continue;
        m_gridX = std::min(m_gridX, p.x);
        m_gridZ = std::min(m_gridZ, p.z);
        x1 = std::max(x1, p.x);
        z1 = std::max(z1, p.z);
        ++n;
    }
    if (!n)
        return;
    m_gridCell = 128.0f;
    while (((x1 - m_gridX) / m_gridCell + 1.0f) * ((z1 - m_gridZ) / m_gridCell + 1.0f) > 4.0f * n + 1024.0f)
        m_gridCell *= 2.0f;
    m_gridNX = (int)((x1 - m_gridX) / m_gridCell) + 1;
    m_gridNZ = (int)((z1 - m_gridZ) / m_gridCell) + 1;
    std::vector<int> cell(m_nodes.size(), -1);
    m_gridStart.assign(m_gridNX * m_gridNZ + 1, 0);
    for (size_t i = 0; i < m_nodes.size(); ++i)
        if (m_nodes[i].lift < 0)
        {
            const int cx = std::min((int)((m_nodes[i].pos.x - m_gridX) / m_gridCell), m_gridNX - 1);
            const int cz = std::min((int)((m_nodes[i].pos.z - m_gridZ) / m_gridCell), m_gridNZ - 1);
            cell[i] = cz * m_gridNX + cx;
            ++m_gridStart[cell[i] + 1];
        }
    for (size_t c = 1; c < m_gridStart.size(); ++c)
        m_gridStart[c] += m_gridStart[c - 1];
    std::vector<int> at(m_gridStart.begin(), m_gridStart.end() - 1);
    m_grid.resize(n);
    for (size_t i = 0; i < m_nodes.size(); ++i)
        if (cell[i] >= 0)
        {
            const GridNode g = {m_nodes[i].pos.x, m_nodes[i].pos.y, m_nodes[i].pos.z, (int)i};
            m_grid[at[cell[i]]++] = g;
        }
}

void BotNav::BuildFast()
{
    m_fastOk = true;
    m_fast.clear();
    m_fastStart.resize(m_nodes.size() + 1);
    m_backStart.assign(m_nodes.size() + 1, 0);
    for (size_t k = 0; k < m_nodes.size(); ++k)
    {
        m_fastStart[k] = (int)m_fast.size();
        const std::vector<NavLink>& ls = m_nodes[k].links;
        for (size_t i = 0; i < ls.size(); ++i)
        {
            const NavLink& l = ls[i];
            const int needs = (l.blocked ? (l.kind == NAV_WALK ? NEED_PASS : NEED_FREE) : 0) | (l.kind == NAV_LADDER ? NEED_LADDER : 0) |
                              (l.kind == NAV_CLIMB || l.kind == NAV_CLIMBDOWN ? NEED_CLIMB : 0) | (l.kind == NAV_SPRING ? NEED_SPRING : 0) |
                              (l.high ? NEED_HIGH : 0) | (l.swim ? NEED_SWIM : 0) | (l.kind == NAV_SWIMOUT ? LOOK_RIM : 0) |
                              // (1e9 = no such line: no bot is that tall or wide)
                              (l.head < 1e8f || NodeHead(l.to) < 1e8f || l.wide < 1e8f || l.low > 0.0f ? LOOK_SIZE : 0) |
                              (l.brk >= 0 ? LOOK_BREAK : 0) | (l.lid >= 0 ? LOOK_LID : 0);
            const FastLink f = {l.to, l.cost, (unsigned short)i, (unsigned short)needs, (int)k};
            m_fast.push_back(f);
            ++m_backStart[l.to + 1];
        }
    }
    m_fastStart[m_nodes.size()] = (int)m_fast.size();
    for (size_t k = 1; k < m_backStart.size(); ++k)
        m_backStart[k] += m_backStart[k - 1];
    std::vector<int> at(m_backStart.begin(), m_backStart.end() - 1);
    m_back.resize(m_fast.size());
    for (size_t i = 0; i < m_fast.size(); ++i)
        m_back[at[m_fast[i].to]++] = (int)i;
}

const BotNav::Picks& BotNav::PicksOf(int set) const
{
    Picks& p = m_picks[set];
    const float low = m_low.test ? m_low.body : -1.0f;   // (only a test picks places in low passages: those this body fits in)
    if (p.version == m_version && p.low == low)
        return p;
    p.version = m_version;
    p.low = low;
    const std::vector<int>& c = CompSet(set);
    p.start.assign(m_compSize[set].size() + 1, 0);
    for (size_t i = 0; i < c.size(); ++i)
        if (Pickable((int)i))
            ++p.start[c[i] + 1];
    for (size_t k = 1; k < p.start.size(); ++k)
        p.start[k] += p.start[k - 1];
    p.nodes.resize(p.start.back());
    std::vector<int> at(p.start.begin(), p.start.end() - 1);
    for (size_t i = 0; i < c.size(); ++i)
        if (Pickable((int)i))
            p.nodes[at[c[i]]++] = (int)i;
    return p;
}

void BotNav::BlockLink(int node, int link, bool blocked)
{
    NavLink& l = m_nodes[node].links[link];
    if (l.blocked == blocked)
        return;
    l.blocked = blocked;
    Changed();
    if (m_fastOk)
        m_fast[m_fastStart[node] + link].needs ^= l.kind == NAV_WALK ? NEED_PASS : NEED_FREE;
}

unsigned BotNav::NewSearch() const
{
    if (m_search.size() != m_nodes.size() || ++m_searchNo == 0)
    {
        m_search.assign(m_nodes.size(), SearchNode());
        m_searchNo = 1;
    }
    return m_searchNo;
}

unsigned char BotNav::NewMark() const
{
    if (m_mark.size() != m_nodes.size() || ++m_markNo == 0)
    {
        m_mark.assign(m_nodes.size(), 0);
        m_markNo = 1;
    }
    return m_markNo;
}

// a start inside a place already walked to its end without meeting b
bool BotNav::KnownShut(int a, int b, const Rules& rules) const
{
    if (IsBlocked(b))
        return false;   // (a search may end on a blocked waypoint, not cross it)
    for (size_t i = 0; i < m_closed.size(); ++i)
    {
        const Closed& c = m_closed[i];
        if (c.version != m_version || !(c.rules == rules) || !c.Has(a) || c.Has(b))
            continue;
        bool as = true;
        for (size_t k = 0; as && k < c.avoid.size(); ++k)
            as = Avoided(c.avoid[k].first, c.avoid[k].second);
        if (!as)
            continue;
        m_closed[i].used = ++m_closedUse;
        m_lastExpanded = c.size;
        return true;
    }
    return false;
}

void BotNav::NoteShut(const Rules& rules) const
{
    if (m_closed.size() < 16)
        m_closed.push_back(Closed());
    size_t w = m_closed.size() - 1;
    for (size_t i = 0; i < m_closed.size(); ++i)   // the oldest goes, those of other blocks first
        if ((m_closed[i].version != m_version ? 0 : m_closed[i].used) < (m_closed[w].version != m_version ? 0 : m_closed[w].used))
            w = i;
    Closed& c = m_closed[w];
    c.version = m_version;
    c.used = ++m_closedUse;
    c.rules = rules;
    c.avoid.clear();
    if (m_avoid)
        c.avoid = *m_avoid;
    c.size = m_lastExpanded;
    c.in.assign((m_nodes.size() + 7) / 8, 0);
    for (size_t i = 0; i < m_search.size(); ++i)
        if (m_search[i].seen == m_searchNo)
            c.in[i >> 3] |= (unsigned char)(1 << (i & 7));
}

void BotNav::BuildComponents()
{
    Changed();
    NeedFast();
    m_mainComp[0] = m_mainComp[1] = m_mainComp[2] = -2;
    BuildComponentSet(false, false, m_component);
    BuildComponentSet(true, false, m_componentLadders);
    BuildComponentSet(false, true, m_componentClimb);
    if (!m_lifts.empty())
    {
        BuildComponentSet(false, false, m_home[0], false);
        BuildComponentSet(true, false, m_home[1], false);
        BuildComponentSet(false, true, m_home[2], false);
    }
    if (!m_lowHead.empty())
        for (int i = 0; i < 3; ++i)
            BuildComponentSet(i == 1, i == 2, m_componentLow[i], true, true);
    for (int k = 0; k < 9; ++k)
    {
        const std::vector<int>& c = CompSet(k);
        m_compSize[k].clear();
        for (size_t i = 0; i < c.size(); ++i)
        {
            if (c[i] >= (int)m_compSize[k].size())
                m_compSize[k].resize(c[i] + 1, 0);
            ++m_compSize[k][c[i]];
        }
    }
    m_ladderNodes.clear();
    for (size_t i = 0; i < m_fast.size(); ++i)
        if ((m_fast[i].needs & NEED_LADDER) && (m_ladderNodes.empty() || m_ladderNodes.back() != m_fast[i].from))
            m_ladderNodes.push_back(m_fast[i].from);
}

void BotNav::BuildComponentSet(bool ladders, bool climbs, std::vector<int>& out, bool lifts, bool low) const
{
    out.assign(m_nodes.size(), -1);
    int comp = 0;
    std::vector<int> stack;
    for (size_t s = 0; s < m_nodes.size(); ++s)
    {
        if (out[s] >= 0)
            continue;
        stack.push_back((int)s);
        out[s] = comp;
        while (!stack.empty())
        {
            int k = stack.back();
            stack.pop_back();
            for (int i = m_fastStart[k]; i < m_fastStart[k + 1]; ++i)
            {
                const FastLink& f = m_fast[i];
                if (out[f.to] >= 0)
                    continue;
                const NavLink& l = m_nodes[k].links[f.own];
                bool twoWay = l.kind == NAV_WALK || (lifts && l.kind == NAV_LIFT && LinkedBack(l.to, k)) || (ladders && l.kind == NAV_LADDER && !l.fall) ||
                              (climbs && (l.kind == NAV_CLIMB || l.kind == NAV_CLIMBDOWN));
                // (swim off: the water joins nothing, as before there were swim waypoints)
                if (!m_swimOn && (l.swim || IsSwim(l.to) || IsSwim(k)))
                    twoWay = false;
                if (IsAcid(k) != IsAcid(l.to))   // (only ways out)
                    twoWay = false;
                if (l.low > 0.0f && !low)   // (as before there were low passages)
                    twoWay = false;
                if (Shut(l, climbs))
                    twoWay = false;
                if (twoWay)
                {
                    out[l.to] = comp;
                    stack.push_back(l.to);
                }
            }
            // climbs go up only; Aliens come back down by dropping, so count them both ways for grouping
            if (climbs)
                for (int i = m_backStart[k]; i < m_backStart[k + 1]; ++i)
                {
                    const FastLink& f = m_fast[m_back[i]];
                    if ((f.needs & NEED_CLIMB) && out[f.from] < 0 && !IsAcid(f.from))
                    {
                        out[f.from] = comp;
                        stack.push_back(f.from);
                    }
                }
        }
        ++comp;
    }
}

int BotNav::AcidAt(const Vec3& feet, const std::vector<int>* skip) const
{
    int best = -1;
    float bestD = 320.0f;   // (in the open pool they are up to 256 apart)
    for (int i = m_acidFirst; i >= 0 && i < (int)m_nodes.size(); ++i)
    {
        const float d = DistXZ(feet, m_nodes[i].pos);
        // (a swimmer's feet are 72 to 98 under the surface, a diver's deeper; over the surface it is out of it)
        if (skip && std::find(skip->begin(), skip->end(), i) != skip->end())
            continue;
        if (d < bestD && feet.y < m_swimSurface[i] - 4.0f && feet.y > m_nodes[i].pos.y - 400.0f)
        {
            best = i;
            bestD = d;
        }
    }
    return best;
}

int BotNav::AcidExit(int from, int allowLadders, bool allowClimb) const
{
    if (!IsAcid(from))
        return from;
    const bool ladders = allowLadders < 0 ? m_useLadders : allowLadders != 0;
    std::vector<float> g(m_nodes.size(), -1.0f);
    typedef std::pair<float, int> QItem;
    std::priority_queue<QItem, std::vector<QItem>, std::greater<QItem> > open;
    g[from] = 0.0f;
    open.push(QItem(0.0f, from));
    while (!open.empty())
    {
        const QItem q = open.top();
        open.pop();
        if (q.first > g[q.second])
            continue;
        if (!IsAcid(q.second))
            return q.second;
        const std::vector<NavLink>& ls = m_nodes[q.second].links;
        for (size_t i = 0; i < ls.size(); ++i)
        {
            const float c = q.first + ls[i].cost;
            if (Usable(q.second, ls[i], ladders, allowClimb) && (g[ls[i].to] < 0.0f || c < g[ls[i].to]))
            {
                g[ls[i].to] = c;
                open.push(QItem(c, ls[i].to));
            }
        }
    }
    return -1;
}

int BotNav::Nearest(const Vec3& pos, bool swimmer) const
{
    int best = -1;
    float bestScore = 0;
    if (!(std::fabs(pos.x) < 1e6f) || !(std::fabs(pos.y) < 1e6f) || !(std::fabs(pos.z) < 1e6f))
    {
        // not a place of a map (or not a number): all of them, one by one
        for (size_t i = 0; i < m_nodes.size(); ++i)
        {
            if (IsBlocked((int)i) || (!swimmer && IsSwim((int)i)) || IsAcid((int)i) || m_nodes[i].lift >= 0 || LowOut((int)i))
                continue;
            float score = NearScore(pos, m_nodes[i].pos);
            if (LowHead((int)i) > 0.0f)
                score += 32.0f;
            if (best < 0 || score < bestScore)
            {
                best = (int)i;
                bestScore = score;
            }
        }
        return best;
    }
    if (!m_gridNX)
        return -1;
    // squares in rings around pos's own; a waypoint r rings away is at least r - 1 squares away
    const int cx = (int)std::floor((pos.x - m_gridX) / m_gridCell), cz = (int)std::floor((pos.z - m_gridZ) / m_gridCell);
    const int first = std::max(0, std::max(std::max(-cx, cx - (m_gridNX - 1)), std::max(-cz, cz - (m_gridNZ - 1))));
    const int last = std::max(std::max(cx, m_gridNX - 1 - cx), std::max(cz, m_gridNZ - 1 - cz));
    for (int r = first; r <= last; ++r)
    {
        if (best >= 0 && (r - 1) * m_gridCell - 1.0f > bestScore)
            break;
        for (int z = std::max(cz - r, 0); z <= std::min(cz + r, m_gridNZ - 1); ++z)
        {
            const bool whole = z == cz - r || z == cz + r;   // the ring's first and last rows; else its two ends
            for (int x = whole ? std::max(cx - r, 0) : cx - r; x <= std::min(cx + r, m_gridNX - 1); x += whole ? 1 : 2 * r)
            {
                if (x < 0)
                    continue;
                const int c = z * m_gridNX + x;
                for (int e = m_gridStart[c]; e < m_gridStart[c + 1]; ++e)
                {
                    const GridNode& g = m_grid[e];
                    if (IsBlocked(g.id) || (!swimmer && IsSwim(g.id)) || IsAcid(g.id) || LowOut(g.id))
                        continue;
                    float score = NearScore(pos, Vec3(g.x, g.y, g.z));
                    if (LowHead(g.id) > 0.0f)
                        score += 32.0f;   // beside the mouth of a low passage, not in it
                    if (best < 0 || score < bestScore || (score == bestScore && g.id < best))
                    {
                        best = g.id;
                        bestScore = score;
                    }
                }
            }
        }
    }
    return best;
}

void BotNav::NearestList(const Vec3& pos, size_t count, std::vector<int>* out) const
{
    const float kReach = 320.0f;
    out->clear();
    if (!m_gridNX || !(std::fabs(pos.x - m_gridX) < 1e7f) || !(std::fabs(pos.z - m_gridZ) < 1e7f))
        return;
    std::vector<std::pair<float, int> > s;
    const int x0 = std::max((int)std::floor((pos.x - kReach - 1.0f - m_gridX) / m_gridCell), 0);
    const int x1 = std::min((int)std::floor((pos.x + kReach + 1.0f - m_gridX) / m_gridCell), m_gridNX - 1);
    const int z0 = std::max((int)std::floor((pos.z - kReach - 1.0f - m_gridZ) / m_gridCell), 0);
    const int z1 = std::min((int)std::floor((pos.z + kReach + 1.0f - m_gridZ) / m_gridCell), m_gridNZ - 1);
    for (int z = z0; z <= z1; ++z)
        for (int x = x0; x <= x1; ++x)
            for (int e = m_gridStart[z * m_gridNX + x]; e < m_gridStart[z * m_gridNX + x + 1]; ++e)
            {
                const GridNode& g = m_grid[e];
                if (IsSwim(g.id) || LowOut(g.id))   // as Nearest for someone on the ground
                    continue;
                const float dy = pos.y - g.y;
                const float score = DistXZ(pos, Vec3(g.x, g.y, g.z)) + (dy < 0 ? -dy * 3.0f : (dy > 48.0f ? (dy - 48.0f) * 1.5f : 0.0f)) +
                                    (LowHead(g.id) > 0.0f ? 32.0f : 0.0f);
                if (score < kReach && !IsBlocked(g.id))
                    s.push_back(std::make_pair(score, g.id));
            }
    count = std::min(count, s.size());
    std::partial_sort(s.begin(), s.begin() + count, s.end());
    for (size_t i = 0; i < count; ++i)
        out->push_back(s[i].second);
}

bool BotNav::FindPath(int a, int b, std::vector<Vec3>* points, std::vector<int>* nodes,
                      std::vector<NavLinkKind>* kinds, int allowLadders, std::vector<NavLink>* links,
                      bool allowClimb, const PathBias* bias) const
{
    m_lastExpanded = 0;
    const bool ladders = allowLadders < 0 ? m_useLadders : allowLadders != 0;
    if (points) points->clear();
    if (nodes) nodes->clear();
    if (kinds) kinds->clear();
    if (links) links->clear();
    int n = (int)m_nodes.size();
    if (a < 0 || b < 0 || a >= n || b >= n)
        return false;
    if (a == b)
    {
        return true;
    }

    const Rules rules = RulesNow(ladders, allowClimb);
    if (KnownShut(a, b, rules))
        return false;
    NeedFast();
    const unsigned no = NewSearch();
    const unsigned refuse = Refused(ladders, allowClimb) & ~(unsigned)(m_passBlocked ? NEED_PASS : 0);
    std::vector<unsigned long long>& open = m_open;   // a heap of (f = g + h, waypoint), the smallest first
    open.clear();

    const Vec3& goal = m_nodes[b].pos;
    m_search[a].seen = no;
    m_search[a].g = 0.0f;
    m_search[a].h = Dist(m_nodes[a].pos, goal);
    m_search[a].parent = m_search[a].link = -1;
    m_search[a].closed = false;
    open.push_back(HeapKey(m_search[a].h, a));
    bool reached = false;
    while (!open.empty())
    {
        const int k = (int)(unsigned)open.front();
        std::pop_heap(open.begin(), open.end(), std::greater<unsigned long long>());
        open.pop_back();
        SearchNode& sk = m_search[k];
        if (sk.closed)
            continue;
        sk.closed = true;
        ++m_lastExpanded;
        if (k == b)
        {
            reached = true;
            break;
        }
        for (int i = m_fastStart[k]; i < m_fastStart[k + 1]; ++i)
        {
            const FastLink& f = m_fast[i];
            if (f.needs & refuse)
                continue;
            const int t = f.to;
            SearchNode& st = m_search[t];
            const bool seen = st.seen == no;
            const bool shut = IsBlocked(t);
            if ((seen && st.closed) || (shut && t != b && !(m_passBlocked && m_blocked[t] == 1)) || ShutTo(f, allowClimb) || Avoided(k, t) ||
                ((f.needs & LOOK_LID) && m_lid[m_nodes[k].links[f.own].lid] == 2))
                continue;
            float c = f.cost;
            if (f.needs & (LOOK_BREAK | LOOK_SIZE))
            {
                const NavLink& l = m_nodes[k].links[f.own];
                if (l.brk >= 0 && !m_breaks[l.brk].open)
                    c += 600.0f;   // stop and break it: about as long as this run (my choice)
                if (l.low > 0.0f && l.low < m_low.stand)
                    c *= m_low.scale;   // crouched: much slower
            }
            if ((f.needs & NEED_PASS) || shut)
                c = c * 4.0f + 200.0f;
            if (f.needs & NEED_CLIMB)
                c *= m_climbScale;
            else if (f.needs & NEED_SPRING)
                c *= m_springScale;
            if (bias)
            {
                if (f.needs & NEED_CLIMB)
                    c *= bias->climbMul;
                else if (m_nodes[k].links[f.own].kind == NAV_WALK && bias->InCone(m_nodes[t].pos))
                    c *= bias->walkMul;
            }
            float ng = sk.g + c;
            if (!seen || ng < st.g)
            {
                if (!seen)
                {
                    st.seen = no;
                    st.closed = false;
                    st.h = Dist(m_nodes[t].pos, goal);
                }
                st.g = ng;
                st.parent = k;
                st.link = f.own;
                const float all = ng + st.h;
                open.push_back(HeapKey(all, t));
                std::push_heap(open.begin(), open.end(), std::greater<unsigned long long>());
            }
        }
    }
    if (!reached)
    {
        NoteShut(rules);
        return false;
    }

    std::vector<int> rev;
    for (int k = b; k != a; k = m_search[k].parent)
        rev.push_back(k);
    for (int i = (int)rev.size() - 1; i >= 0; --i)
    {
        int k = rev[i];
        const NavLink& l = m_nodes[m_search[k].parent].links[m_search[k].link];
        if (points)
        {
            points->push_back(l.portal);
            // the middle of a waypoint under a prop is inside the prop: only its borders are walked
            points->push_back(i > 0 && m_passBlocked && IsBlocked(k) ? l.portal : m_nodes[k].pos);
        }
        if (nodes)
            nodes->push_back(k);
        if (kinds)
            kinds->push_back(l.kind);
        if (links)
            links->push_back(l);
    }
    return true;
}

int BotNav::ReachableCount(int from, int limit, int allowLadders, bool allowClimb) const
{
    const int n = (int)m_nodes.size();
    if (from < 0 || from >= n)
        return 0;
    NeedFast();
    const unsigned refuse = Refused(allowLadders < 0 ? m_useLadders : allowLadders != 0, allowClimb);
    const unsigned char mark = NewMark();
    std::vector<int>& queue = m_queue;
    queue.assign(1, from);
    m_mark[from] = mark;
    for (size_t q = 0; q < queue.size() && (int)queue.size() < limit; ++q)
        for (int i = m_fastStart[queue[q]], end = m_fastStart[queue[q] + 1]; i < end && (int)queue.size() < limit; ++i)
        {
            const FastLink& f = m_fast[i];
            if (m_mark[f.to] == mark || (f.needs & refuse) || IsBlocked(f.to) || ShutTo(f, allowClimb))
                continue;
            m_mark[f.to] = mark;
            queue.push_back(f.to);
        }
    return (int)queue.size();
}

void BotNav::Reachable(int from, int allowLadders, bool allowClimb, std::vector<char>* out) const
{
    const int n = (int)m_nodes.size();
    out->assign(n, 0);
    if (from < 0 || from >= n)
        return;
    NeedFast();
    const unsigned refuse = Refused(allowLadders < 0 ? m_useLadders : allowLadders != 0, allowClimb);
    std::vector<char>& seen = *out;
    std::vector<int>& queue = m_queue;
    queue.assign(1, from);
    seen[from] = 1;
    for (size_t q = 0; q < queue.size(); ++q)
        for (int i = m_fastStart[queue[q]], end = m_fastStart[queue[q] + 1]; i < end; ++i)
        {
            const FastLink& f = m_fast[i];
            if (seen[f.to] || (f.needs & refuse) || IsBlocked(f.to) || ShutTo(f, allowClimb))
                continue;
            seen[f.to] = 1;
            queue.push_back(f.to);
        }
}

int BotNav::ComponentSize(int from, int allowLadders, bool allowClimb) const
{
    if (from < 0 || from >= (int)m_nodes.size())
        return 0;
    const int set = SetNow(allowLadders < 0 ? m_useLadders : allowLadders != 0, allowClimb);
    return m_compSize[set][CompSet(set)[from]];
}

int BotNav::HomeSize(int from, bool ladders, bool climb) const
{
    const int set = 3 + (climb ? 2 : ladders ? 1 : 0);
    const std::vector<int>& home = CompSet(set);
    if (from < 0 || from >= (int)home.size())
        return 0;
    return m_compSize[set][home[from]];
}

bool BotNav::RoomWithLift(int from, int allowLadders, bool allowClimb) const
{
    if (m_lifts.empty() || from < 0 || from >= (int)m_nodes.size())
        return false;
    const bool ladders = allowLadders < 0 ? m_useLadders : allowLadders != 0;
    const std::vector<int>& comps = Comps(ladders, allowClimb);
    const int size = ComponentSize(from, allowLadders, allowClimb);
    bool lift = false;
    for (size_t i = 0; i < m_lifts.size() && !lift; ++i)   // (each lift has two waypoints of its own, on its platform)
        for (int e = 0; e < 2; ++e)
            lift = lift || comps[m_lifts[i].node[e]] == comps[from];
    return lift && size < kLiftHome && size * 4 < (int)m_nodes.size();
}

int BotNav::RandomInLargest(float rnd, int allowLadders, bool allowClimb) const
{
    const int set = SetNow(allowLadders < 0 ? m_useLadders : allowLadders != 0, allowClimb);
    const std::vector<int>& size = m_compSize[set];
    if (size.empty())
        return -1;
    const int best = (int)(std::max_element(size.begin(), size.end()) - size.begin());   // the first of the largest
    const Picks& p = PicksOf(set);
    return p.start[best] < p.start[best + 1] ? RandomReachable(p.nodes[p.start[best]], rnd, allowLadders, allowClimb) : -1;
}

// the link filter of FindPath (without SetPassBlocked)
bool BotNav::Usable(int from, const NavLink& l, bool ladders, bool allowClimb) const
{
    return !(l.blocked || IsBlocked(l.to) || (l.kind == NAV_LADDER && !ladders) ||
             ((l.kind == NAV_CLIMB || l.kind == NAV_CLIMBDOWN) && !allowClimb) || (l.kind == NAV_SPRING && !m_springs) ||
             (l.high && !m_highDrops) || (l.swim && !m_swimOn) || (l.kind == NAV_SWIMOUT && l.rim > m_swimRim) ||
             TooLow(l, l.to) || Avoided(from, l.to) || Shut(l, allowClimb));
}

const std::vector<int>& BotNav::Comps(int allowLadders, bool allowClimb, int* set) const
{
    const bool ladders = allowLadders < 0 ? m_useLadders : allowLadders != 0;
    const int s = allowClimb ? 2 : ladders ? 1 : 0;
    if (set)
        *set = s;
    return Comps(s == 1, s == 2);
}

bool BotNav::ReachSet(int from, int stop, int allowLadders, bool allowClimb, std::vector<char>& seen) const
{
    const int n = (int)m_nodes.size();
    seen.assign(n, 0);
    if (from < 0 || from >= n)
        return false;
    NeedFast();
    const unsigned refuse = Refused(allowLadders < 0 ? m_useLadders : allowLadders != 0, allowClimb);
    std::vector<int>& queue = m_queue;
    queue.assign(1, from);
    seen[from] = 1;
    for (size_t q = 0; q < queue.size(); ++q)
    {
        const int k = queue[q];
        if (k == stop)
            return true;
        for (int i = m_fastStart[k]; i < m_fastStart[k + 1]; ++i)
        {
            const FastLink& f = m_fast[i];
            if (seen[f.to] || (f.needs & refuse) || IsBlocked(f.to) || ShutTo(f, allowClimb) || Avoided(k, f.to))
                continue;
            seen[f.to] = 1;
            queue.push_back(f.to);
        }
    }
    return false;
}

std::string BotNav::WhyCut(int from, int to, int allowLadders, bool allowClimb) const
{
    std::vector<char> seen;
    ReachSet(from, -1, allowLadders, allowClimb, seen);
    const bool ladders = allowLadders < 0 ? m_useLadders : allowLadders != 0;
    std::vector<std::pair<float, std::string> > cut;
    int size = 0;
    for (size_t k = 0; k < m_nodes.size(); ++k)
    {
        size += seen[k];
        for (size_t i = 0; seen[k] && i < m_nodes[k].links.size(); ++i)
        {
            const NavLink& l = m_nodes[k].links[i];
            if (seen[l.to] || ((l.kind == NAV_CLIMB || l.kind == NAV_CLIMBDOWN || l.kind == NAV_SPRING) && !allowClimb) || (l.kind == NAV_LADDER && !ladders) || (l.high && !m_highDrops))
                continue;
            char t[160];
            sprintf(t, " %d>%d k%d%s%s%s%s%s at %.0f %.0f %.0f;", (int)k, l.to, l.kind, l.blocked ? " link" : "", IsBlocked(l.to) ? " waypoint" : "", TooLow(l, l.to) ? " low" : "",
                Avoided((int)k, l.to) ? " avoided" : "", Shut(l, allowClimb) ? " shut" : "", l.portal.x, l.portal.y, l.portal.z);
            cut.push_back(std::make_pair(Dist(m_nodes[l.to].pos, m_nodes[to].pos), std::string(t)));
        }
    }
    std::sort(cut.begin(), cut.end());
    char t[64];
    sprintf(t, "%d waypoints in reach, %d links cut:", size, (int)cut.size());
    std::string s = t;
    for (size_t i = 0; i < cut.size() && i < 10; ++i)
        s += cut[i].second;
    return s;
}

void BotNav::ReachOrder(int from, int limit, int allowLadders, bool allowClimb, std::vector<int>& order) const
{
    order.clear();
    const int n = (int)m_nodes.size();
    if (from < 0 || from >= n)
        return;
    NeedFast();
    const unsigned refuse = Refused(allowLadders < 0 ? m_useLadders : allowLadders != 0, allowClimb);
    const unsigned char mark = NewMark();
    m_mark[from] = mark;
    order.push_back(from);
    for (size_t q = 0; q < order.size() && (int)order.size() < limit; ++q)
    {
        const int k = order[q];
        for (int i = m_fastStart[k]; i < m_fastStart[k + 1]; ++i)
        {
            const FastLink& f = m_fast[i];
            if (m_mark[f.to] == mark || (f.needs & refuse) || IsBlocked(f.to) || ShutTo(f, allowClimb) || Avoided(k, f.to))
                continue;
            m_mark[f.to] = mark;
            order.push_back(f.to);
        }
    }
}

void BotNav::ReachingSet(const std::vector<int>& to, int allowLadders, bool allowClimb, std::vector<char>& seen) const
{
    const int n = (int)m_nodes.size();
    seen.assign(n, 0);
    NeedFast();
    const unsigned refuse = Refused(allowLadders < 0 ? m_useLadders : allowLadders != 0, allowClimb);
    std::vector<int>& queue = m_queue;
    queue.clear();
    for (size_t i = 0; i < to.size(); ++i)
        if (to[i] >= 0 && to[i] < n && !seen[to[i]] && !IsBlocked(to[i]))
        {
            seen[to[i]] = 1;
            queue.push_back(to[i]);
        }
    for (size_t q = 0; q < queue.size(); ++q)
        for (int i = m_backStart[queue[q]], end = m_backStart[queue[q] + 1]; i < end; ++i)
        {
            const FastLink& f = m_fast[m_back[i]];
            if (seen[f.from] || (f.needs & refuse) || IsBlocked(f.from) || ShutTo(f, allowClimb) || Avoided(f.from, f.to))
                continue;
            seen[f.from] = 1;
            queue.push_back(f.from);
        }
}

int BotNav::RandomIn(int from, float rnd, int allowLadders, bool allowClimb, const std::vector<char>& seen) const
{
    const std::vector<int>& comps = Comps(allowLadders, allowClimb, 0);
    if (from < 0 || from >= (int)comps.size() || seen.size() != comps.size())
        return -1;
    std::vector<int> in;
    for (size_t i = 0; i < comps.size(); ++i)
        if (seen[i] && comps[i] == comps[from] && (int)i != from && !IsSwim((int)i) && m_nodes[i].lift < 0 && LowPick((int)i))
            in.push_back((int)i);
    if (in.empty())
        return -1;
    const size_t pick = (size_t)(rnd * in.size());
    return in[pick < in.size() ? pick : in.size() - 1];
}

bool BotNav::SameArea(int a, int b, int allowLadders, bool allowClimb) const
{
    const std::vector<int>& comps = Comps(allowLadders, allowClimb, 0);
    return a >= 0 && b >= 0 && a < (int)comps.size() && b < (int)comps.size() && comps[a] == comps[b];
}

int BotNav::AreaKey(int from, int allowLadders, bool allowClimb) const
{
    int set = 0;
    const std::vector<int>& comps = Comps(allowLadders, allowClimb, &set);
    return from >= 0 && from < (int)comps.size() ? comps[from] * 3 + set : -1;
}

bool BotNav::ReachesMain(int from, int minCount, int allowLadders, bool allowClimb) const
{
    int set = 0;
    const std::vector<int>& comps = Comps(allowLadders, allowClimb, &set);
    if (from < 0 || from >= (int)comps.size())
        return true;
    if (m_mainComp[set] == -2)
    {
        std::map<int, int> sizes;
        int bestN = 0;
        m_mainComp[set] = -1;
        for (size_t i = 0; i < comps.size(); ++i)
        {
            const int s = ++sizes[comps[i]];
            if (s > bestN)
            {
                bestN = s;
                m_mainComp[set] = comps[i];
            }
        }
    }
    if (comps[from] == m_mainComp[set])
        return true;
    NeedFast();
    const unsigned refuse = Refused(allowLadders < 0 ? m_useLadders : allowLadders != 0, allowClimb);
    const unsigned char mark = NewMark();
    std::vector<int>& queue = m_queue;
    queue.assign(1, from);
    m_mark[from] = mark;
    for (size_t q = 0; q < queue.size(); ++q)
    {
        const int k = queue[q];
        for (int i = m_fastStart[k]; i < m_fastStart[k + 1]; ++i)
        {
            const FastLink& f = m_fast[i];
            if (m_mark[f.to] == mark || (f.needs & refuse) || IsBlocked(f.to) || ShutTo(f, allowClimb) || Avoided(k, f.to))
                continue;
            if (comps[f.to] == m_mainComp[set] || (int)queue.size() + 1 >= minCount)
                return true;
            m_mark[f.to] = mark;
            queue.push_back(f.to);
        }
    }
    return false;
}

void BotNav::Unblock(const BlockUndo& undo)
{
    Changed();
    for (size_t i = 0; i < undo.nodes.size(); ++i)
        m_blocked[undo.nodes[i].first] = undo.nodes[i].second;
    for (size_t i = 0; i < undo.links.size(); ++i)
        BlockLink(undo.links[i].first, undo.links[i].second, false);
}

int BotNav::RandomAhead(int from, float rnd, int allowLadders, bool allowClimb) const
{
    const int n = (int)m_nodes.size();
    if (from < 0 || from >= n)
        return -1;
    const bool ladders = allowLadders < 0 ? m_useLadders : allowLadders != 0;
    const int set = SetNow(ladders, allowClimb);
    const std::vector<int>& comps = CompSet(set);
    NeedFast();
    // (no springs, no high drops; swimming and the water's rim are not asked about)
    const unsigned refuse = NEED_FREE | NEED_PASS | (ladders ? 0 : NEED_LADDER) | (allowClimb ? 0 : NEED_CLIMB) | NEED_SPRING | NEED_HIGH;
    const unsigned char mark = NewMark();
    std::vector<int>& queue = m_queue;
    queue.assign(1, from);
    m_mark[from] = mark;
    std::vector<int>& sizes = m_count;   // by component
    sizes.assign(m_compSize[set].size(), 0);
    for (size_t q = 0; q < queue.size(); ++q)
    {
        const int k = queue[q];
        if (!IsSwim(k) && m_nodes[k].lift < 0 && LowPick(k))
            ++sizes[comps[k]];
        for (int i = m_fastStart[k]; i < m_fastStart[k + 1]; ++i)
        {
            const FastLink& f = m_fast[i];
            if (m_mark[f.to] == mark || (f.needs & refuse) || IsBlocked(f.to))
                continue;
            if (f.needs & (LOOK_SIZE | LOOK_BREAK))
            {
                const NavLink& l = m_nodes[k].links[f.own];
                if (TooLow(l, f.to) || Shut(l, allowClimb))
                    continue;
            }
            m_mark[f.to] = mark;
            queue.push_back(f.to);
        }
    }
    int best = -1, bestN = 0;
    for (size_t i = 0; i < sizes.size(); ++i)
        if (sizes[i] > bestN)
        {
            best = (int)i;
            bestN = sizes[i];
        }
    int pick = (int)(rnd * bestN);
    if (pick >= bestN) pick = bestN - 1;
    for (size_t q = 0; q < queue.size(); ++q)
        if (comps[queue[q]] == best && !IsSwim(queue[q]) && m_nodes[queue[q]].lift < 0 && LowPick(queue[q]) && pick-- == 0)
            return queue[q] != from ? queue[q] : -1;
    return -1;
}

int BotNav::RandomReachable(int from, float rnd, int allowLadders, bool allowClimb) const
{
    if (from < 0 || from >= (int)m_nodes.size())
        return -1;
    const bool ladders = allowLadders < 0 ? m_useLadders : allowLadders != 0;
    const float kRide = 1.0f / 7.0f;
    bool stay = false;
    if (!m_lifts.empty() && HomeSize(from, ladders, allowClimb) >= kLiftHome)
    {
        stay = rnd >= kRide;
        rnd = stay ? (rnd - kRide) / (1.0f - kRide) : rnd / kRide;
    }
    const int set = stay ? 3 + (allowClimb ? 2 : ladders ? 1 : 0) : SetNow(ladders, allowClimb);
    const std::vector<int>& comps = CompSet(set);
    const int comp = comps[from];
    // the component's waypoints a bot may be sent to, in order, without 'from'
    const Picks& p = PicksOf(set);
    const std::vector<int>::const_iterator lo = p.nodes.begin() + p.start[comp], hi = p.nodes.begin() + p.start[comp + 1];
    const std::vector<int>::const_iterator own = std::lower_bound(lo, hi, from);
    const bool in = own != hi && *own == from;
    int count = (int)(hi - lo) - (in ? 1 : 0), wideCount = 0;
    // an Alien: the places it gets to without a passage too narrow for it, when they are a quarter of all or more
    // (not on a large graph with next to no such passage: 9 ms on 65,000 waypoints)
    unsigned char mark = 0;
    if (m_agentWidth > 0.0f && m_narrow * 1000 >= (int)comps.size())
    {
        NeedFast();
        mark = NewMark();
        std::vector<int>& queue = m_queue;
        queue.assign(1, from);
        m_mark[from] = mark;
        for (size_t q = 0; q < queue.size(); ++q)
            for (int i = m_fastStart[queue[q]], end = m_fastStart[queue[q] + 1]; i < end; ++i)
            {
                const FastLink& f = m_fast[i];
                if (m_mark[f.to] != mark && comps[f.to] == comp &&
                    (!(f.needs & LOOK_SIZE) || m_nodes[f.from].links[f.own].wide >= m_agentWidth))
                {
                    m_mark[f.to] = mark;
                    queue.push_back(f.to);
                }
            }
        for (std::vector<int>::const_iterator i = lo; i != hi; ++i)
            wideCount += *i != from && m_mark[*i] == mark;
    }
    const bool wide = wideCount * 4 >= count && wideCount > 0;
    if (wide)
        count = wideCount;
    if (count == 0)
        return -1;
    int pick = (int)(rnd * count);
    if (pick >= count) pick = count - 1;
    if (pick < 0)
        return -1;
    if (!wide)
        return lo[in && pick >= (int)(own - lo) ? pick + 1 : pick];
    for (std::vector<int>::const_iterator i = lo; i != hi; ++i)
        if (*i != from && m_mark[*i] == mark && pick-- == 0)
            return *i;
    return -1;
}

} // namespace avp2bots

namespace avp2bots {

static bool InBox(const Vec3& p, const Vec3& mn, const Vec3& mx)
{
    return p.x >= mn.x && p.x <= mx.x && p.z >= mn.z && p.z <= mx.z && p.y >= mn.y && p.y <= mx.y;
}

int BotNav::BlockDropsNear(const Vec3& portal, float radius, bool highOnly)
{
    int n = 0;
    std::vector<std::pair<int, int> > hit;
    for (size_t i = 0; i < m_nodes.size(); ++i)
    {
        const float far_ = m_reach[i] + radius + 1.0f;   // (no link of this waypoint comes that near)
        if (std::fabs(m_nodes[i].pos.x - portal.x) > far_ || std::fabs(m_nodes[i].pos.z - portal.z) > far_)
            continue;
        std::vector<NavLink>& ls = m_nodes[i].links;
        for (size_t k = 0; k < ls.size(); ++k)
            if (ls[k].kind == NAV_DROP && !ls[k].blocked && (!highOnly || ls[k].high) && Dist(ls[k].portal, portal) <= radius)
            {
                BlockLink((int)i, (int)k, true);
                ++n;
                hit.push_back(std::make_pair((int)i, (int)k));
            }
    }
    // the only way out of a place (a start pocket of dm1_breakdown): keep it, a bot shut in there never comes out
    for (size_t j = 0; j < hit.size(); ++j)
        if (ReachableCount(hit[j].first, 200, 1, false) < 200)
        {
            BlockLink(hit[j].first, hit[j].second, false);
            if (ReachableCount(hit[j].first, 200, 1, false) < 200)
                BlockLink(hit[j].first, hit[j].second, true);   // shut in either way
            else
                --n;
        }
    return n;
}

int BotNav::BlockBox(const Vec3& mn, const Vec3& mx, int* linksBlocked, char mark, BlockUndo* undo)
{
    if (m_blocked.size() != m_nodes.size())
        m_blocked.assign(m_nodes.size(), 0);
    int count = 0;
    for (size_t i = 0; i < m_nodes.size(); ++i)
    {
        // (nothing of this waypoint comes near the box)
        const Vec3& at = m_nodes[i].pos;
        const float far_ = m_reach[i] + 1.0f;
        if (at.x + far_ < mn.x || at.x - far_ > mx.x || at.z + far_ < mn.z || at.z - far_ > mx.z || at.y + far_ < mn.y || at.y - far_ > mx.y)
            continue;
        if (m_blocked[i] < mark && InBox(m_nodes[i].pos, mn, mx))
        {
            if (undo)
                undo->nodes.push_back(std::make_pair((int)i, m_blocked[i]));
            m_blocked[i] = mark;
            ++count;
        }
        std::vector<NavLink>& ls = m_nodes[i].links;
        for (size_t k = 0; k < ls.size(); ++k)
        {
            if (ls[k].blocked)
                continue;
            // sample the bent segment node -> portal -> target every 8 units at most (a long segment
            // sampled 9 times could step over a small box)
            const Vec3& a = m_nodes[i].pos;
            const Vec3& p = ls[k].portal;
            const Vec3& b = m_nodes[ls[k].to].pos;
            // (all samples lie between the three points: most links are nowhere near the box)
            if (std::max(a.x, std::max(p.x, b.x)) < mn.x - 1.0f || std::min(a.x, std::min(p.x, b.x)) > mx.x + 1.0f ||
                std::max(a.z, std::max(p.z, b.z)) < mn.z - 1.0f || std::min(a.z, std::min(p.z, b.z)) > mx.z + 1.0f ||
                std::max(a.y, std::max(p.y, b.y)) < mn.y - 1.0f || std::min(a.y, std::min(p.y, b.y)) > mx.y + 1.0f)
                continue;
            const float len = Dist(a, p) > Dist(p, b) ? Dist(a, p) : Dist(p, b);
            const int steps = len > 64.0f ? (int)(len / 8.0f) + 1 : 8;
            for (int s = 0; s <= steps && !ls[k].blocked; ++s)
            {
                float t = s / (float)steps;
                Vec3 q1(a.x + (p.x - a.x) * t, a.y + (p.y - a.y) * t, a.z + (p.z - a.z) * t);
                Vec3 q2(p.x + (b.x - p.x) * t, p.y + (b.y - p.y) * t, p.z + (b.z - p.z) * t);
                if (InBox(q1, mn, mx) || InBox(q2, mn, mx))
                {
                    BlockLink((int)i, (int)k, true);
                    if (undo)
                        undo->links.push_back(std::make_pair((int)i, (int)k));
                    if (linksBlocked)
                        ++*linksBlocked;
                }
            }
        }
    }
    if (count)
        Changed();
    return count;
}

void BotNav::ClearBlocks()
{
    LinksChanged();
    m_blocked.assign(m_nodes.size(), 0);
    for (size_t i = 0; i < m_nodes.size(); ++i)
        for (size_t k = 0; k < m_nodes[i].links.size(); ++k)
            m_nodes[i].links[k].blocked = false;
}

} // namespace avp2bots
