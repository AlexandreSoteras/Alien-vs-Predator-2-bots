// BotNav: waypoint graph loading and A* path finding for AvP2 server-side bots.
//
// The graph comes from navgen/navbuild.py (".nav" text files, format "AVP2NAV 1"):
//   n <id> <x> <y> <z>                       waypoint (floor position, Y up)
//   e <a> <b> <px> <py> <pz> <kind>          walk/ladder: a<->b; drop/jump: a->b; through portal point p
//   e <a> <b> <px> <py> <pz> ladder <fx> <fy> <fz> <tx> <ty> <tz>
//                                            ladder from a (foot) up to b (top): climb at p's x/z, stand at f
//                                            before climbing, step off at t (both floor positions)
//   e <a> <b> <wx> <wy> <wz> climb <fx> <fy> <fz> <tx> <ty> <tz> <nx> <nz>
//                                            Aliens only, a->b: from floor point f, climb the wall to w (on the
//                                            wall face, normal n), get onto the ledge at t
//   e <a> <b> <wx> <wy> <wz> climbdown <fx> <fy> <fz> <tx> <ty> <tz> <nx> <nz>
//                                            the reverse: from ledge point f onto the wall at w, down to floor t
//   badspawn <x> <y> <z> humans|walkers|aliens|all  a start point bots should not use (cut off from the main
//                                 area; 'humans': Predators get out by a high drop; older builds read it as 'all')
//   usedoor <name>                           a door the graph goes through (bots press Use on it)
//   sn <id> <surface y> <air> <bed y>        waypoint <id> is in water deeper than a body wades through: a swimmer's
//                                            feet level (72 under the surface, or lower under a ceiling); air: 1 =
//                                            open above the surface
//   sw <a> <b> <px> <py> <pz> swim|swimdrop|swimout
//                                            every link at a swim waypoint: swim a<->b; swimdrop a->b (a fall into
//                                            the water); swimout a->b (out of the water onto a floor above the feet)
//   lx <a> <b> <px> <py> <pz> <fx> <fy> <fz> <tx> <ty> <tz> <side> <door>
//                                            a ladder link as above, on its own line (older loaders skip it): through
//                                            the hatch <door> ('-' = none), which the bot opens from the ladder and
//                                            waits for; side 1 = found by the generator's wider rules (a ladder that
//                                            starts above the floor, a floor a jump away from it)
//   lxpress <switch>\t<door>                  the switch that opens such a hatch
//   sc <y>\t<e line>                          Aliens: a climb between two openings of a shaft, over to the wall across at height y
//   hl <door>\t<e line>                       a walk over the lid of the hatch <door>, while that is shut
//   hx <door>\t<a link's line>                another link (a drop, a jump, a wall climb) through the hole of the
//                                            hatch <door>: the hatch opens as a bot comes to it
//   bx all|aliens|open\t<name>[\t<name>...]\t<a link's line>
//                                            a walk, drop or jump through brushes or doors players break (aliens: only
//                                            their Tear breaks it): shut until those objects are gone (SetBreakOpen)
//
// This file has no engine dependency so it can be unit-tested on its own.

#ifndef AVP2BOTS_BOTNAV_H
#define AVP2BOTS_BOTNAV_H

#include <algorithm>
#include <vector>
#include <bitset>
#include <string>
#include <utility>

namespace avp2bots {

struct Vec3
{
    float x, y, z;
    Vec3() : x(0), y(0), z(0) {}
    Vec3(float ax, float ay, float az) : x(ax), y(ay), z(az) {}
};

float Dist(const Vec3& a, const Vec3& b);
float DistXZ(const Vec3& a, const Vec3& b);

enum NavLinkKind { NAV_WALK = 0, NAV_DROP = 1, NAV_LADDER = 2, NAV_JUMP = 3, NAV_CLIMB = 4, NAV_CLIMBDOWN = 5,
                   NAV_SPRING = 6, NAV_TELEPORT = 7,     // spring: a Predator's crouch jump onto a ledge ('sj' lines; enter/exit/normal set)
                   NAV_SWIMOUT = 8,                      // out of the water onto a floor above the swimmer's feet ('sw ... swimout')
                   NAV_LIFT = 12,                         // a ride on a lift, its way on or off ('lift', 'la' lines)
                   NAV_CABIN = 13 };                     // through a lift's cabin, one way ('lf' lines)

struct NavLink
{
    int to;
    Vec3 portal;     // point on the border between the two waypoint areas
    NavLinkKind kind;
    float cost;
    bool blocked;    // crosses a solid obstacle found at runtime (BlockBox)
    bool hasEnds;    // ladders and climbs: 'enter' and 'exit' are set; high drops: 'exit' is the landing past the edge
    Vec3 enter;      // floor point to stand on before climbing
    Vec3 exit;       // floor point to step off to at the other end
    Vec3 normal;     // climbs: the wall's normal (horizontal)
    float head;      // clear height at the portal ('he' lines; 1e9 = not written: at least the graph's agent + 32)
    int lift;        // NAV_LIFT: its number in Lifts() (-1: none)
    bool high;       // a drop higher than humans take ('hd' lines: Predators and Aliens; SetHighDrops)
    bool swim;       // starts or ends at a swim waypoint ('sw' lines; SetSwim)
    float rim;       // NAV_SWIMOUT: the floor's height above the water's surface (under it: negative; SetSwimRim)
    float wide;      // free half-width of the link's legs ('we' lines; 1e9 = not written: an adult Alien passes)
    int door;        // 'lx', 'hx' lines: the hatch the link goes through (index for LadderDoors()), -1 = none
    bool across = false;   // 'sc' lines: a wall climb between two openings of a shaft, along a wall across from them, whose
    float lowY = 0.0f;     // wall point beside the lower opening is at this height
    int lid = -1;    // 'hl' lines: the hatch the link walks over, a floor while it is shut (index for LadderDoors()), -1 = none
    bool side;       // 'lx' lines: a ladder end found by the generator's wider rules
    bool hop;        // ... a ladder that starts above a player's head: jumped onto from the floor (side 2)
    bool fall;       // 'ld' lines: a ladder that ends high above the floor: climbed down and let go, one way
    int cabin;        // NAV_CABIN: index for Cabins(), -1 = none
    int brk;         // 'bx' lines: what players break to get through (index for Breaks()), -1 = nothing
    float low;       // 'lw' lines: a link through a low passage (vent, duct, low door), its clear height; 0 = an ordinary one
};

struct NavNode
{
    Vec3 pos;
    std::vector<NavLink> links;
    int lift, liftLevel;   // a place on a lift's platform (added by Load; -1: an ordinary waypoint)
    NavNode() : lift(-1), liftLevel(0) {}
};

// Route preference for FindPath (an alien keeping out of the open floor a watcher faces): walk links that end on
// the watcher's floor level inside its facing cone cost walkMul times more; wall climbs cost climbMul times.
struct PathBias
{
    Vec3 eye;        // the watcher's feet
    float fx, fz;    // its horizontal facing (unit vector)
    float cosHalf;   // cosine of the cone's half angle
    float range;     // the cone's length
    float floorDy;   // a waypoint is on the watcher's floor level within this height
    float walkMul;
    float climbMul;
    bool InCone(const Vec3& p) const;
};

// A platform that travels up or down ('lift' lines). Its middle is a waypoint of its own at both ends of the travel
// (node[0] at rest, node[1] after it): NAV_LIFT links go from the floor beside it (portal) onto it, from one end to the
// other (the ride) and off it. Nearest and the random picks never answer these waypoints.
struct LiftInfo
{
    std::string door;
    char how;                          // 'u' the Use key, 't' a touch trigger, 's' a switch
    std::vector<std::string> buttons;
    Vec3 at[2];                        // where riders stand, middle
    float x0, z0, x1, z1;              // the platform seen from above
    int node[2];
};

// What BotNav::BlockBox changed: waypoints with their mark before, links (waypoint, index)
struct BlockUndo
{
    std::vector<std::pair<int, char> > nodes;
    std::vector<std::pair<int, int> > links;
};

class BotNav
{
public:
    BotNav();
    const std::vector<LiftInfo>& Lifts() const { return m_lifts; }
    // Lifts are slow (a call and a ride took 6 to 16 s in matches) and few bots fill a map of several levels badly: a bot
    // whose area without lifts is large (kLiftHome waypoints) roams there, and takes a lift for one trip in seven
    static const int kLiftHome = 1000;
    int HomeSize(int from, bool ladders, bool climb) const;
    // from's area is a small one that a lift leads out of (a start room)
    bool RoomWithLift(int from, int allowLadders, bool allowClimb) const;
    // start points of other large areas, joined to the one with the most starts by lifts only ('liftspawn' lines): not
    // used while closed (too few bots for all the levels)
    void CloseLiftSpawns(bool closed) { m_liftSpawnsClosed = closed; }
    int LiftSpawns() const { return (int)m_liftSpawns.size(); }
    // 'lift' lines are read only while set (before Load; bots.cfg lifts)
    void UseLifts(bool use) { m_useLifts = use; }

    // Loads a .nav file. Returns false (and fills error) on failure; the graph is left empty.
    bool Load(const char* path, std::string* error);
    void Clear();

    bool IsLoaded() const { return !m_nodes.empty(); }
    const std::string& MapName() const { return m_map; }
    int NodeCount() const { return (int)m_nodes.size(); }
    int LinkCount() const;
    const NavNode& Node(int i) const { return m_nodes[i]; }
    const std::vector<int>& LadderNodes() const { return m_ladderNodes; }   // the waypoints with a ladder link, in order

    // Closest waypoint to a world position, preferring ones at a similar height.
    // Returns -1 when the graph is empty. swimmer false: not a swim waypoint (someone standing on the ground).
    int Nearest(const Vec3& pos, bool swimmer = true) const;
    // The 'count' nearest waypoints by the same measure, nearest first
    void NearestList(const Vec3& pos, size_t count, std::vector<int>* out) const;

    // A* from node a to node b. On success fills 'points' with the positions to steer through
    // (portal points and waypoints, excluding the start node, ending at b) and returns true.
    // 'kinds' (optional) receives one entry per link taken; points come in (portal, node) pairs per link.
    // allowLadders: -1 = the UseLadders() setting, 0 = never (e.g. Aliens, who do not climb), 1 = always.
    // allowClimb: use wall climbs (Aliens).
    // 'links' (optional) receives a copy of each link taken (ladder and climb points).
    // bias (optional): see PathBias. LastExpanded() = waypoints the last search closed (cost diagnostics).
    bool FindPath(int a, int b, std::vector<Vec3>* points, std::vector<int>* nodes = 0,
                  std::vector<NavLinkKind>* kinds = 0, int allowLadders = -1,
                  std::vector<NavLink>* links = 0, bool allowClimb = false, const PathBias* bias = 0) const;
    int LastExpanded() const { return m_lastExpanded; }

    // How many waypoints a bot standing on 'from' can reach (links followed one way, as FindPath does),
    // counting up to 'limit'. A small count means an island the bot cannot leave (reached by a one-way drop).
    int ReachableCount(int from, int limit, int allowLadders = -1, bool allowClimb = false) const;
    // The same, as one flag per waypoint
    void Reachable(int from, int allowLadders, bool allowClimb, std::vector<char>* seen) const;

    // A node reachable from 'from' picked with the given random value in [0,1); -1 if none.
    int RandomReachable(int from, float rnd, int allowLadders = -1, bool allowClimb = false) const;
    // the size of from's component (the same link sets), and a random waypoint of the largest component: a
    // pocket left by drops only (one way) is a component of its own, and a bot roaming there never left it
    int ComponentSize(int from, int allowLadders = -1, bool allowClimb = false) const;
    // Directed search from 'from' under the filters set (heights, springs, high drops, avoided links). ReachSet stops at
    // 'stop' (true: reached) and leaves the waypoints seen in 'seen' (all of them when it returns false); ReachOrder lists
    // them nearest first, at most 'limit'. RandomIn: a random one of 'seen' in from's component (bots.cfg roamcheck).
    // ReachingSet: the waypoints that lead to one of 'to'.
    // debug: the links out of what 'from' reaches that nobody can use now, the nearest to 'to' first, and why
    std::string WhyCut(int from, int to, int allowLadders, bool allowClimb) const;
    bool ReachSet(int from, int stop, int allowLadders, bool allowClimb, std::vector<char>& seen) const;
    void ReachOrder(int from, int limit, int allowLadders, bool allowClimb, std::vector<int>& order) const;
    void ReachingSet(const std::vector<int>& to, int allowLadders, bool allowClimb, std::vector<char>& seen) const;
    int RandomIn(int from, float rnd, int allowLadders, bool allowClimb, const std::vector<char>& seen) const;
    bool SameArea(int a, int b, int allowLadders, bool allowClimb) const;
    // from leads to the map's largest component, or to minCount waypoints at least (bots.cfg trapout)
    bool ReachesMain(int from, int minCount, int allowLadders, bool allowClimb) const;
    // from's component and which set it is of (a key for one place of the map)
    int AreaKey(int from, int allowLadders, bool allowClimb) const;
    int RandomInLargest(float rnd, int allowLadders = -1, bool allowClimb = false) const;
    // a place in the largest area a bot at 'from' gets to (drops and jumps too), which RandomInLargest's may not be
    int RandomAhead(int from, float rnd, int allowLadders = -1, bool allowClimb = false) const;

    // Ladder links are skipped by FindPath and RandomReachable unless enabled.
    void UseLadders(bool use);
    // Removes the climb-down links (Aliens walking down a wall) that have a drop or jump between the same two
    // waypoints: the drop gets there the same, and bots stuck at a wall's lip starting a climb-down (evac_fury151's
    // attacker platforms). Returns how many were removed.
    // lands: can a body of that half-width come down there? (0: always). Not for an adult Alien: its climb down stays;
    // not even for a Marine: the drop is blocked too
    typedef bool (*DropLands)(const Vec3& portal, const Vec3& from, const Vec3& to, float half);
    int PreferDrops(DropLands lands = 0, int* kept = 0);

    // Start points the generator found cut off from the main play area, for walkers (Marines, Predators)
    // or for climbers (Aliens).
    // Floor points where bots appear when no start point is usable ('spawnpt'; empty on most maps)
    const std::vector<Vec3>& SpawnPoints() const { return m_spawnPoints; }
    // 'spawnpt <x> <y> <z> <letters>': the same for these races only (M, A, P, C), whose own start points are cut off
    struct RacePlace
    {
        Vec3 pos;
        char races[8];
    };
    const std::vector<RacePlace>& RacePlaces() const { return m_racePlaces; }
    // a waypoint of the main play area ('playarea', only on maps with a large start area that has a way out only), or -1
    int PlayNode() const { return m_playNode; }
    // Triggers bots may set off as players do: those that open a door the graph goes through, and teleporters ('touch')
    bool IsTouchTrigger(const char* name) const;
    // Doors opened by a switch beside them ('press' lines: switch, door)
    struct PressDoor { std::string button, door; };
    // Evac objectives ('gate' lines: door, its switch, and what unlocks that switch if it starts locked): a switch away
    // from the door that shuts the evac zone off or brings it down (evac_jungle_standard, evac_terraform_alphaclan)
    struct Gate { std::string door, button, unlocker; };
    const std::vector<Gate>& Gates() const { return m_gates; }
    // Evac objectives of several steps ('task' lines, in order: what to do, to which object, what shows that it is done; 'tb':
    // the boxes to work on it, min and max), the doors they open ('taskgoal'), the digits of a code lock ('wheel': its
    // button, the brushes that show the code and the ones that show the digit set)
    struct Task { std::string kind, object, until; char how; std::vector<Vec3> boxes; };
    struct Wheel { std::string button; std::vector<std::string> shown, dial; };
    const std::vector<Task>& Tasks() const { return m_tasks; }
    const std::vector<std::string>& TaskGoals() const { return m_taskGoals; }
    const std::vector<Wheel>& Wheels() const { return m_wheels; }
    // Lift cabins ('lf' lines): a door with a floor inside that travels up and down, worked by a switch in the cabin's
    // reach. One entry per way: from enter (floor point beside it at this end) into the cabin, out at exit.
    struct Cabin { std::string door, button; int a, b; bool atOpen; bool call; float floorOff; Vec3 enter, cabin, exit; };
    const std::vector<Cabin>& Cabins() const { return m_cabins; }
    const std::vector<PressDoor>& PressDoors() const { return m_pressDoors; }
    // Doors a touch trigger opens ('touchdoor' lines; button: the trigger)
    const std::vector<PressDoor>& TouchDoors() const { return m_touchDoors; }
    // The end of the teleporter whose trigger is nearest pos (within radius); false: none
    bool TeleportEnd(const Vec3& pos, float radius, Vec3* end) const;
    enum SpawnKind { SPAWN_HUMAN = 0, SPAWN_ALIEN, SPAWN_PREDATOR };
    bool IsBadSpawn(const Vec3& pos, SpawnKind kind) const;

    // Doors the generator made passable (players open them with Use); bots open only these.
    bool IsUseDoor(const char* name) const;
    // Hatches on a ladder's way ('lx', 'hx' lines): bots open them as they come, and wait for them on the ladder
    struct LadderDoor { std::string door; std::vector<std::string> buttons; };
    const std::vector<LadderDoor>& LadderDoors() const { return m_ladderDoors; }
    // Walks over a hatch's lid ('hl' lines; bots.cfg hatchlid): FindPath leaves them out while the hatch is not shut. The areas
    // (SameArea, ReachableCount...) count them always: such a hatch closes by itself. DropLids removes them.
    void SetLidOpen(int ladderDoor, bool open);
    bool HasLid(int ladderDoor) const { return ladderDoor >= 0 && ladderDoor < (int)m_lid.size() && m_lid[ladderDoor] != 0; }
    int DropLids();
    int ShaftLinks() const { return m_shaftLinks; }   // 'sc' lines
    // Removes the links through a hatch ('lx' with a door, 'hx') and/or the ladder links found by the wider rules
    // (bots.cfg ladderhatch, ladderexits); returns how many links went. LadderLinks: how many ladder links there
    // are of each; HoleLinks: the other links through a hatch's hole.
    int DropLadderLinks(bool hatches, bool sides);
    int LadderLinks(bool hatches) const;
    // Ways through something players break ('bx' lines), one per line: its objects' names, the link. Shut, only a search
    // with SetBreaker on takes them (at a price: a bot has to stop and break it), 'tear' ones only an Alien's (allowClimb), 'after' ones nobody.
    struct BreakWay { std::vector<std::string> names; bool tear, after, open, dead; int from, to; Vec3 portal; };
    const std::vector<BreakWay>& Breaks() const { return m_breaks; }
    // open: the objects are gone; dead: nobody gets it open (given up for the map)
    void SetBreakOpen(int way, bool open, bool dead);
    void SetBreaker(bool on) { m_breaker = on; }
    // bots.cfg breakways 0: without them
    int DropBreaks();
    // bots.cfg swimclimb: the wall climbs that begin in the water, counted; drop = taken out
    int SwimClimbs(bool drop);
    int HoleLinks() const;

    // Marks waypoints inside an axis-aligned box, and links whose path crosses it, as unusable
    // (solid model props are not in the map file the graph was built from). Returns the number of
    // waypoints blocked. ClearBlocks() undoes all of them.
    // mark: 1 a prop (SetPassBlocked walks round it), 2 a place bots got stuck at
    // undo: what it changed, for Unblock
    int BlockBox(const Vec3& mn, const Vec3& mx, int* linksBlocked = 0, char mark = 1, BlockUndo* undo = 0);
    void Unblock(const BlockUndo& undo);
    // block the drop links whose portal lies within radius of portal (a drop the game does not have); their count
    int BlockDropsNear(const Vec3& portal, float radius, bool highOnly = false);   // highOnly: the high drops (hd) only
    void ClearBlocks();
    bool IsBlocked(int node) const
    {
        return node >= 0 && node < (int)m_blocked.size() && (m_blocked[node] != 0 || (!m_swimOn && IsSwim(node)));
    }
    // Swim waypoints ('sn' lines) and their links ('sw'): used while SetSwim is on (the default); off, they are
    // blocked and the graph is what it was without them. Random picks (RandomReachable, RandomInLargest) never
    // return a swim waypoint: bots swim to get somewhere.
    void SetSwim(bool on);
    bool SwimOn() const { return m_swimOn; }
    bool IsSwim(int node) const { return node >= 0 && node < (int)m_swimSurface.size() && m_swimSurface[node] < 1e8f; }
    float SwimSurface(int node) const { return IsSwim(node) ? m_swimSurface[node] : 1e9f; }
    bool SwimAir(int node) const { return IsSwim(node) && m_swimAir[node] != 0; }
    int SwimNodes() const { int n = 0; for (size_t i = 0; i < m_swimSurface.size(); ++i) n += m_swimSurface[i] < 1e8f; return n; }
    int SwimLinks() const { int n = 0; for (size_t k = 0; k < m_nodes.size(); ++k) for (size_t i = 0; i < m_nodes[k].links.size(); ++i) n += m_nodes[k].links[i].swim; return n; }
    // A bot taller than the graph's agent (120: the Predalien is 140) skips waypoints and links with less clear
    // height ('hn' / 'he' lines of the .nav) in FindPath and ReachableCount; 0 = no filter. Set it around a search.
    void SetAgentHeight(float h) { m_agentHeight = h; }
    // The clear height a ladder's top opening must have ('he' line of a ladder link, foot -> top): the body plus the 16
    // units BotMgr lifts it over the landing's edge (dm_bw.alley+4years: a 120-high Predator hung under a 120-high
    // lintel at the top of a sewer ladder). 0 = no filter. Set it around a search.
    void SetLadderHeight(float h) { m_ladderHeight = h; }
    // ... except on walk and drop links, which the bot crawls through (a crouching alien walks off the edge); climbs
    // and jumps keep the full height (a crawling Predalien stuck in evac_colony's ladder shaft, a wall climb under a
    // 128 ceiling)
    void SetCrawlWalk(bool c) { m_crawlWalk = c; }
    // Low passages ('ln' / 'lw' lines, bots.cfg lowways): under 120 of clear height, gone through crouched. Off (the
    // default) nothing answers their waypoints or links. SetLow(l): for a body 'body' high crouched, 'jump' high when it
    // jumps, 'stand' high standing (a link lower than that costs 'scale' times its length). Set around a search.
    struct LowBody
    {
        float body, jump, stand, scale;
        bool test;   // the random picks answer its waypoints too
        LowBody() : body(0.0f), jump(0.0f), stand(0.0f), scale(1.0f), test(false) {}
    };
    void UseLow(bool use) { m_useLow = use; }   // before Load
    // Liquids that hurt ('an' / 'al' lines, bots.cfg acidout): waypoints of their own with ways out of them and none in. They count as
    // swim waypoints (no search, no random pick answers them); only AcidAt does, for a bot that fell in.
    void UseAcid(bool use) { m_useAcid = use; }   // before Load
    bool HasAcid() const { return m_acidFirst >= 0; }
    int PlaceCount() const { return m_acidFirst >= 0 ? m_acidFirst : NodeCount(); }   // the map's own waypoints: its size, a place of it
    bool IsAcid(int node) const { return m_acidFirst >= 0 && node >= m_acidFirst; }
    int AcidAt(const Vec3& feet, const std::vector<int>* skip = 0) const;
    int AcidExit(int from, int allowLadders, bool allowClimb) const;   // the ordinary waypoint its shortest way out leads to, or -1
    void SetLow(const LowBody& l) { m_low = l; }
    // the way from a to b (and back) is only this high (what a bot found out); false: known already
    bool NoteHead(int a, int b, float head)
    {
        bool news = false;
        for (int back = 0; back < 2; ++back, std::swap(a, b))
            if (a >= 0 && a < (int)m_nodes.size())
                for (size_t i = 0; i < m_nodes[a].links.size(); ++i)
                    if (m_nodes[a].links[i].to == b && m_nodes[a].links[i].head > head)
                    {
                        m_nodes[a].links[i].head = head;
                        news = true;
                    }
        if (news)
            LinksChanged();
        return news;
    }
    const LowBody& Low() const { return m_low; }
    int LowWays() const { int n = 0; for (size_t i = 0; i < m_lowHead.size(); ++i) n += m_lowHead[i] > 0.0f; return n; }
    // the clear height at a waypoint of a low passage, 0 = an ordinary waypoint
    float LowHead(int node) const { return node >= 0 && node < (int)m_lowHead.size() ? m_lowHead[node] : 0.0f; }
    void SetCrawlClimb(bool c) { m_crawlClimb = c; }   // ... and on wall climbs (bots.cfg crawlclimb)
    // ... and, with it, onto a ledge it jumps to, where a crouched body (70, and what the jump is higher) has room (bots.cfg
    // lowjump; once, before the searches)
    void UseLowJump(bool on) { m_lowJump = on; }
    // An adult Alien is 24 to each side, the others 15: it skips walk links narrower than this ('we' lines) in FindPath,
    // ReachableCount and the random places, and wall climbs in a narrow shaft ('wc'); 0 = no filter. Set it around a search, as SetAgentHeight.
    void SetAgentWidth(float w) { m_agentWidth = w; }
    // Read the 'nw', 'pw', 'cw' (waypoints, portals and climbs moved off the walls' corners), 'we' and 'wc' lines. Before Load.
    void UseRoom(bool on) { m_useRoom = on; }
    int NarrowLinks() const { return m_narrow; }
    int MovedPoints() const { return m_movedPoints; }
    // Links one bot keeps failing (from, to): FindPath skips them. Set around a search, as SetAgentHeight; 0 = none.
    void SetAvoid(const std::vector<std::pair<int, int> >* avoid)
    {
        m_avoid = avoid;
        m_avoidBits.reset();   // (a door's links are dozens: looked for only at a waypoint that may have one)
        for (size_t i = 0; avoid && i < avoid->size(); ++i)
            m_avoidBits.set((*avoid)[i].first & 4095);
    }
    // Spring-jump links (Predators): FindPath and ReachableCount take them only while set. Set around a search.
    void SetSprings(bool s) { m_springs = s; }
    // waypoints under a solid prop: passable at a price, round the prop (when nothing else leads there)
    void SetPassBlocked(bool on) { m_passBlocked = on; }
    void SetLinkBlocked(int node, int link, bool on) { BlockLink(node, link, on); }
    bool AnyBlocked() const { return std::find(m_blocked.begin(), m_blocked.end(), 1) != m_blocked.end(); }
    // Spring links cost this times their stored cost in FindPath (bots.cfg springcost; 1 = the cost before 2026-12-19).
    void SetSpringScale(float s) { m_springScale = s > 0.1f ? s : 0.1f; }
    // High drops ('hd' lines, Predators and Aliens): FindPath and ReachableCount take them only while set.
    void SetHighDrops(bool h) { m_highDrops = h; }
    // the highest floor above the surface a path leaves the water for (the NAV_SWIMOUT links: a jump out of the water,
    // as high as the class jumps); 1e9 = any
    void SetSwimRim(float rim) { m_swimRim = rim; }
    int HighDropLinks() const { int n = 0; for (size_t k = 0; k < m_nodes.size(); ++k) for (size_t i = 0; i < m_nodes[k].links.size(); ++i) n += m_nodes[k].links[i].high; return n; }
    // Wall climbs cost 2x their length (AddLink); FindPath multiplies that by this (bots.cfg climbcost / 2).
    void SetClimbScale(float s) { m_climbScale = s > 0.1f ? s : 0.1f; }
    int SpringLinks() const { int n = 0; for (size_t k = 0; k < m_nodes.size(); ++k) for (size_t i = 0; i < m_nodes[k].links.size(); ++i) n += m_nodes[k].links[i].kind == NAV_SPRING; return n; }
    float NodeHead(int node) const { return node >= 0 && node < (int)m_nodeHead.size() ? m_nodeHead[node] : 1e9f; }
    int LowNodes() const { int n = 0; for (size_t i = 0; i < m_nodeHead.size(); ++i) n += m_nodeHead[i] < 1e8f; return n; }

private:
    std::vector<LiftInfo> m_lifts;
    bool m_useLifts;
    bool m_liftSpawnsClosed;
    std::vector<Vec3> m_liftSpawns;
    std::vector<int> m_home[3];   // the components without lifts: walk, + ladders, + climbs
    bool m_useLadders;
    mutable int m_lastExpanded;
    mutable int m_mainComp[3];    // the largest component of each set (-2: not counted yet): ReachesMain
    const std::vector<int>& Comps(int allowLadders, bool allowClimb, int* set) const;
    bool Usable(int from, const NavLink& l, bool ladders, bool allowClimb) const;
    std::vector<char> m_blocked;
    std::vector<float> m_nodeHead;   // clear height per waypoint ('hn' lines; 1e9 elsewhere)
    std::vector<float> m_swimSurface;   // the water's surface per swim waypoint ('sn' lines; 1e9 elsewhere)
    std::vector<char> m_swimAir;        // 1: open above the surface there
    bool m_swimOn;                      // SetSwim
    float m_agentHeight;             // SetAgentHeight
    float m_ladderHeight;            // SetLadderHeight
    bool m_crawlWalk;                // SetCrawlWalk
    bool m_crawlClimb;               // SetCrawlClimb
    bool m_lowJump = false;          // UseLowJump
    float m_agentWidth = 0.0f;       // SetAgentWidth
    bool m_useRoom = true;           // UseRoom
    int m_narrow = 0, m_movedPoints = 0;
    bool m_useLow = false;           // UseLow
    bool m_useAcid = false;          // UseAcid
    int m_acidFirst = -1;            // the first waypoint of the liquids that hurt: they are the last ones
    LowBody m_low;                   // SetLow
    std::vector<float> m_lowHead;    // clear height per waypoint of a low passage ('ln' lines; 0: an ordinary one)
    std::vector<int> m_componentLow[3];   // the components with the low passages: walk, + ladders, + climbs
    const std::vector<int>& Comps(bool ladders, bool climbs) const
    {
        const int k = climbs ? 2 : ladders ? 1 : 0;
        if (m_low.body > 0.0f && !m_componentLow[k].empty())
            return m_componentLow[k];
        return climbs ? m_componentClimb : ladders ? m_componentLadders : m_component;
    }
    // a waypoint the random picks may answer: none in a low passage (but in a test, bots.cfg lowways 2)
    bool LowPick(int node) const { return LowHead(node) <= 0.0f || (m_low.test && !LowOut(node)); }
    // a waypoint this search leaves out: in a passage too low for it (or no low passages asked for)
    bool LowOut(int node) const { const float h = LowHead(node); return h > 0.0f && !(m_low.body > 0.0f && h >= m_low.body); }
    const std::vector<std::pair<int, int> >* m_avoid;   // SetAvoid
    std::bitset<4096> m_avoidBits;
    bool m_springs;                  // SetSprings
    bool m_passBlocked = false;
    float m_springScale;             // SetSpringScale
    bool m_highDrops;                // SetHighDrops
    float m_swimRim;                 // SetSwimRim
    float m_climbScale;              // SetClimbScale
    // a way off a lift one can also get on by (one with a drop beside it is one-way)
    bool LinkedBack(int from, int to) const
    {
        for (size_t i = 0; i < m_nodes[from].links.size(); ++i)
            if (m_nodes[from].links[i].to == to)
                return true;
        return false;
    }
    bool Shut(const NavLink& l, bool climber) const
    {
        if (l.brk < 0 || m_breaks[l.brk].open)
            return false;
        return m_breaks[l.brk].dead || m_breaks[l.brk].after || !m_breaker || (m_breaks[l.brk].tear && !climber);
    }
    bool Avoided(int from, int to) const
    {
        if (!m_avoid || !m_avoidBits.test(from & 4095))
            return false;
        for (size_t i = 0; i < m_avoid->size(); ++i)
            if ((*m_avoid)[i].first == from && (*m_avoid)[i].second == to)
                return true;
        return false;
    }
    // too low or too narrow for the bot the search is for
    bool TooLow(const NavLink& l, int to) const
    {
        if (m_ladderHeight > 0.0f && l.kind == NAV_LADDER && l.head < m_ladderHeight)
            return true;
        if (l.wide < m_agentWidth)
            return true;
        if (l.low > 0.0f)
            return !(m_low.body > 0.0f && l.low >= (l.kind == NAV_JUMP ? m_low.jump : m_low.body));
        return m_agentHeight > 0.0f && !(m_crawlWalk && (l.kind == NAV_WALK || l.kind == NAV_DROP)) &&
               !(m_crawlClimb && (l.kind == NAV_CLIMB || l.kind == NAV_CLIMBDOWN ||
                                  (m_lowJump && l.kind == NAV_JUMP && l.head >= 84.0f && NodeHead(to) >= 84.0f))) &&
               (l.head < m_agentHeight || NodeHead(to) < m_agentHeight);
    }
    struct BadSpawn { Vec3 pos; bool bad[3]; };   // by SpawnKind
    std::vector<BadSpawn> m_badSpawns;
    std::vector<RacePlace> m_racePlaces;
    int m_playNode = -1;
    std::vector<Vec3> m_spawnPoints;
    std::vector<std::string> m_touch;
    std::vector<PressDoor> m_pressDoors, m_touchDoors;
    std::vector<Gate> m_gates;
    std::vector<Task> m_tasks;
    std::vector<std::string> m_taskGoals;
    std::vector<Wheel> m_wheels;
    std::vector<Cabin> m_cabins;
    std::vector<std::string> m_useDoors;
    std::vector<LadderDoor> m_ladderDoors;
    std::vector<BreakWay> m_breaks;
    int m_shaftLinks = 0;
    std::vector<char> m_lid;         // per LadderDoors(): 0 = no walk over it, 1 = shut, 2 = open (SetLidOpen)
    bool m_breaker = true;           // SetBreaker
    std::string m_map;
    std::vector<NavNode> m_nodes;
    // reachability components (walk links only, both directions), used to avoid hopeless searches
    std::vector<int> m_component;         // walk links only
    std::vector<int> m_componentLadders;  // walk + ladder links
    std::vector<int> m_componentClimb;    // walk + climb links (counted both ways: Aliens drop back down)
    void BuildComponents();
    void BuildComponentSet(bool ladders, bool climbs, std::vector<int>& out, bool lifts = true, bool low = false) const;

    // --- speed only: the answers are those of the plain searches over all waypoints and links (bots/tests/navsame.cpp and
    // mkcheck.py compare them). Graphs have up to 65,000 waypoints: Nearest took 1.3 to 1.8 ms there, a path search with no
    // way 15 to 30 ms. A new setting that decides what can be walked must also go into Rules.
    friend struct BotNavCheck;       // a test build that asks both versions
    unsigned m_version = 1;          // changes with anything that opens, shuts or blocks a waypoint or a link
    bool m_fastOk = false;           // m_fast shows the links as they are
    void Changed() { ++m_version; }
    void LinksChanged() { ++m_version; m_fastOk = false; }   // links added, removed, or 'blocked' set without BlockLink
    void BlockLink(int node, int link, bool blocked);
    // Nearest, NearestList: the waypoints (without the lifts' places) by squares of the map seen from above
    struct GridNode { float x, y, z; int id; };
    std::vector<GridNode> m_grid;
    std::vector<int> m_gridStart;    // first of each square in m_grid, one more at the end
    float m_gridX = 0.0f, m_gridZ = 0.0f, m_gridCell = 128.0f;
    int m_gridNX = 0, m_gridNZ = 0;
    std::vector<float> m_reach;      // how far each waypoint's links go from it, along any axis
    void BuildGrid();
    // the component sets: 0 walk, 1 + ladders, 2 + climbs; 3 to 5 the same without lifts (m_home), 6 to 8 with the low
    // passages (m_componentLow). Their sizes, and by component the waypoints a random pick may answer.
    const std::vector<int>& CompSet(int set) const
    {
        return set >= 6 ? m_componentLow[set - 6] : set >= 3 ? m_home[set - 3] : set == 2 ? m_componentClimb : set == 1 ? m_componentLadders : m_component;
    }
    int SetNow(bool ladders, bool climbs) const   // the set of Comps(ladders, climbs)
    {
        const int k = climbs ? 2 : ladders ? 1 : 0;
        return m_low.body > 0.0f && !m_componentLow[k].empty() ? 6 + k : k;
    }
    std::vector<int> m_compSize[9];
    struct Picks { unsigned version = 0; float low = 0.0f; std::vector<int> start, nodes; };
    mutable Picks m_picks[9];
    const Picks& PicksOf(int set) const;
    bool Pickable(int i) const { return !IsBlocked(i) && !IsSwim(i) && m_nodes[i].lift < 0 && LowPick(i); }
    std::vector<int> m_ladderNodes;
    // All links in one block (a NavLink is over 100 bytes). needs: what a search must allow to take the link, and what is to
    // be looked at in the link itself; own: its number in NavNode::links.
    enum { NEED_FREE = 1, NEED_PASS = 2, NEED_LADDER = 4, NEED_CLIMB = 8, NEED_SPRING = 16, NEED_HIGH = 32, NEED_SWIM = 64,
           LOOK_RIM = 128, LOOK_SIZE = 256, LOOK_BREAK = 512, LOOK = LOOK_RIM | LOOK_SIZE | LOOK_BREAK,
           LOOK_LID = 1024 };        // a walk over a hatch: only FindPath asks whether it is open
    struct FastLink { int to; float cost; unsigned short own, needs; int from; };
    std::vector<FastLink> m_fast;
    std::vector<int> m_fastStart;    // first link of each waypoint in m_fast, one more at the end
    std::vector<int> m_backStart, m_back;   // the links that lead to each waypoint (indices in m_fast)
    void BuildFast();
    // (the const searches rebuild it when links were changed outside of BuildComponents)
    void NeedFast() const { if (!m_fastOk) const_cast<BotNav*>(this)->BuildFast(); }
    // what a search with the settings of the moment refuses (NEED_*)
    unsigned Refused(bool ladders, bool climbs) const
    {
        return NEED_FREE | NEED_PASS | (ladders ? 0 : NEED_LADDER) | (climbs ? 0 : NEED_CLIMB) | (m_springs ? 0 : NEED_SPRING) |
               (m_highDrops ? 0 : NEED_HIGH) | (m_swimOn ? 0 : NEED_SWIM);
    }
    // the rest of the filter, link by link (not Avoided, not the waypoint's block)
    bool ShutTo(const FastLink& f, bool climbs) const
    {
        if (!(f.needs & LOOK))
            return false;
        const NavLink& l = m_nodes[f.from].links[f.own];
        return ((f.needs & LOOK_RIM) && l.rim > m_swimRim) || ((f.needs & LOOK_SIZE) && TooLow(l, l.to)) || ((f.needs & LOOK_BREAK) && Shut(l, climbs));
    }
    // per-waypoint search state, kept between searches
    struct SearchNode { unsigned seen = 0; float g = 0.0f, h = 0.0f; int parent = -1, link = -1; bool closed = false; };
    mutable std::vector<SearchNode> m_search;
    mutable unsigned m_searchNo = 0;
    mutable std::vector<unsigned long long> m_open;   // cost (its bits: the order of positive floats) and waypoint
    unsigned NewSearch() const;
    mutable std::vector<int> m_queue, m_count;
    mutable std::vector<unsigned char> m_mark;        // the plain walks' visited waypoints: the number of the walk
    mutable unsigned char m_markNo = 0;
    unsigned char NewMark() const;
    // A failed path search has walked everything its start leads to: what is not in there cannot be reached from any waypoint
    // in there either while nothing opens (m_version), under the same rules, with at least the same links avoided.
    struct Rules
    {
        bool ladders, climbs, springs, high, crawl, crawlClimb, pass, breaker;
        float agent, ladder, rim, width, lowBody, lowJump;
        bool operator==(const Rules& o) const
        {
            return ladders == o.ladders && climbs == o.climbs && springs == o.springs && high == o.high && crawl == o.crawl &&
                   crawlClimb == o.crawlClimb && pass == o.pass && breaker == o.breaker && agent == o.agent && ladder == o.ladder &&
                   rim == o.rim && width == o.width && lowBody == o.lowBody && lowJump == o.lowJump;
        }
    };
    Rules RulesNow(bool ladders, bool climbs) const
    {
        Rules r = {ladders, climbs, m_springs, m_highDrops, m_crawlWalk, m_crawlClimb, m_passBlocked, m_breaker,
                   m_agentHeight, m_ladderHeight, m_swimRim, m_agentWidth, m_low.body, m_low.jump};
        return r;
    }
    struct Closed
    {
        unsigned version = 0, used = 0;
        Rules rules;
        std::vector<std::pair<int, int> > avoid;
        int size = 0;
        std::vector<unsigned char> in;
        bool Has(int i) const { return (in[i >> 3] >> (i & 7)) & 1; }
    };
    mutable std::vector<Closed> m_closed;
    mutable unsigned m_closedUse = 0;
    bool KnownShut(int a, int b, const Rules& rules) const;
    void NoteShut(const Rules& rules) const;
};

} // namespace avp2bots

#endif
