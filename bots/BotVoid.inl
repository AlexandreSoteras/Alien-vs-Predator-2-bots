// BotVoid.inl: falls into a void (included by BotMgr.cpp before BotMgr_CombatMove). UMP3 has maps over a void
// (dm_lockout, dm-pyramid, outer_moon, hyperblast_2, dm_nivel_426): bots fell into it on their own.
//
// 1. The watch: where, how fast and why a bot left the floor, and its track in the air. A death kVoidFall or more
//    below the take-off writes one VOIDDEATH line (always), and with bots.cfg voidtrace = 1 the track (AIR lines).
namespace {
const float kVoidFall = 400.0f;      // deeper than any fall a bot takes on purpose and dies from (my choice)
const LTFLOAT kAirStep = 0.1f;

// 3. The flight ahead: a body thrown from p with velocity v under the engine's gravity, the currents of the volumes it flies
//    through (hyperblast_2's lower gravity) and a steady push in the plane (or a push against its speed, until it is gone).
//    'safe': it comes down, no deeper than its species survives, near the waypoint graph, or less than 100 units below.
struct Flight
{
    bool lands, safe;
    LTFLOAT t;
    LTVector at;
    float node;                      // from the landing to the nearest waypoint, seen from above
};
const float kFloorUp = 0.64f;         // a floor's normal: 50 degrees (the generator's floors end at 45); steeper, a body slides on
const float kFlightNode = 160.0f;    // LandingOnGraph's tolerance
bool FlightSegment(const LTVector& a, const LTVector& b, IntersectInfo* ii);   // (with the pounce flight, BotMgr.cpp)
int g_flights = 0;

// the currents at a place; false in a volume that kills
bool CurrentAt(const LTVector& at, LTVector* cur, bool* water)
{
    HOBJECT hs[CM_MAX_CONTAINERS];
    LTVector p = at;
    *cur = LTVector(0.0f, 0.0f, 0.0f);
    *water = false;
    const uint32 n = g_pLTServer->GetPointContainers(&p, hs, CM_MAX_CONTAINERS);
    for (uint32 i = 0; i < n; ++i)
    {
        VolumeBrush* vb = dynamic_cast<VolumeBrush*>(g_pLTServer->HandleToObject(hs[i]));
        if (!vb)
            continue;
        if (vb->GetCode() == CC_ENDLESS_FALL)
            return false;
        if (vb->GetCode() == CC_WATER || vb->GetCode() == CC_FREEZING_WATER)
            *water = true;
        *cur += vb->GetCurrent();
    }
    return true;
}

bool FallKills(CAI* ai, float fall)
{
    const CharacterButes* cb = ai->GetMovement()->GetCharacterButes();
    return cb->m_fFallDistanceSafe >= 0.0f && cb->m_fFallDistanceDeath > cb->m_fFallDistanceSafe &&
           fall > cb->m_fFallDistanceSafe + 0.8f * (cb->m_fFallDistanceDeath - cb->m_fFallDistanceSafe);
}

Flight FlightAhead(CAI* ai, LTVector p, LTVector v, const LTVector& push, float brake, float topY)
{
    Flight f = {false, false, 0.0f, p, 9999.0f};
    ++g_flights;
    const LTVector up(0.0f, 1.0f, 0.0f);
    const float feet = ai->GetDims().y - 10.0f, dt = 0.08f;
    LTVector g(0.0f, 0.0f, 0.0f), cur;
    g_pLTServer->GetGlobalForce(&g);
    LTVector q = p - up * feet;          // a point just above the soles
    bool water = false;
    int walls = 0;
    for (; f.t < 4.0f; f.t += dt)
    {
        if (!CurrentAt(q + up * feet, &cur, &water))
            return f;
        LTVector a = g + cur + push;
        if (brake > 0.0f)
        {
            const LTVector flat(v.x, 0.0f, v.z);
            const float s = flat.Mag();
            if (s > 1.0f)
                a -= flat * (Min(brake, s / dt) / s);
        }
        const LTVector to = q + v * dt + a * (0.5f * dt * dt);
        IntersectInfo ii;
        if (water)
        {
            f.lands = true;
            f.at = q;
        }
        else if (FlightSegment(q, to - up * (v.y <= 0.0f ? 12.0f : 0.0f), &ii))
        {
            const LTVector n = ii.m_Plane.m_Normal;
            if (n.y >= kFloorUp)
            {
                f.lands = true;
                f.at = ii.m_Point;
            }
            else
            {
                // along the wall (or under the ceiling)
                if (++walls > 12)
                    return f;
                v += a * dt;
                const float into = v.Dot(n);
                if (into < 0.0f)
                    v -= n * into;
                q = ii.m_Point + n * 3.0f;
                continue;
            }
        }
        if (f.lands)
        {
            const Vec3 at(f.at.x, f.at.y, f.at.z);
            const int n = g_nav.Nearest(at);
            const float dy = n >= 0 ? fabsf(g_nav.Node(n).pos.y - f.at.y) : 9999.0f;
            f.node = n >= 0 && dy < 96.0f ? avp2bots::DistXZ(g_nav.Node(n).pos, at) : 9999.0f;
            const float fall = topY - feet - f.at.y;
            f.safe = (f.node < kFlightNode || fall < 100.0f) && (water || !FallKills(ai, fall));
            return f;
        }
        v += a * dt;
        q = to;
    }
    return f;
}

bool FlightLands(CAI* ai, const LTVector& from, const LTVector& vel, float topY)
{
    return FlightAhead(ai, from, vel, LTVector(0.0f, 0.0f, 0.0f), 0.0f, topY).safe;
}

struct AirSample { LTFLOAT t; LTVector pos, vel, dest; int cms; char act; float acc; };
struct AirTrack
{
    bool air;                        // off the floor since offAt (climbing, swimming and wall walking are no falls)
    bool killed;                     // its death is written
    LTFLOAT offAt, sampleAt, lastAt;
    LTVector lastPos;
    LTVector floorPos, floorVel;     // the last frame on the floor
    int floorCms;
    LTFLOAT touchAt;                 // on a floor again since (a fall down a steep slope touches it: still a fall)
    LTFLOAT steerAt;                 // next look at the flight ahead
    LTVector push, flatV;            // the keys held in the air (acceleration), and the last speed in the plane
    bool hold;                       // 'push' holds (it may be none at all: the AI's own push would carry it too far)
    LTFLOAT brakeAt, brakeLast, letGo;   // the edge brake: holds since, last time, let go until
    bool steered;
    LTFLOAT pouncedAt;               // last frame in a pounce
    Flight seen;                     // the last flight foreseen (airsteer), when
    LTFLOAT seenAt;
    bool friction;                   // the floor's friction set at a landing
    LTFLOAT wallLogAt;
    bool arc;                        // that pounce was the AI's arc
    std::vector<AirSample> pre;      // voidtrace 3: the last frames on the floor
    std::string cause;
    std::vector<AirSample> track;
    AirTrack() : air(false), killed(false), offAt(0.0f), sampleAt(0.0f), lastAt(0.0f), lastPos(0.0f, 0.0f, 0.0f), floorPos(0.0f, 0.0f, 0.0f), floorVel(0.0f, 0.0f, 0.0f), floorCms(0),
        touchAt(0.0f), steerAt(0.0f), push(0.0f, 0.0f, 0.0f), flatV(0.0f, 0.0f, 0.0f), brakeAt(0.0f), brakeLast(0.0f), letGo(0.0f), hold(false), steered(false), pouncedAt(-100.0f), seenAt(0.0f), wallLogAt(0.0f), friction(false), arc(false) { memset(&seen, 0, sizeof(seen)); }
};
std::map<std::string, AirTrack> g_air;     // by the bot's name (a new one at each spawn)

bool FallState(int cms)
{
    return (cms >= CMS_PRE_JUMPING && cms <= CMS_WWALK_FALL);
}

// 2. bots.cfg airaccel: no run's push in the air. A character's movement states set its acceleration, and an AI runs them
//    at its own updates only (0.1 s apart; a player's client at every frame). Off an edge the running state's
//    acceleration (12.5 times the top speed a second: 4400 units/s2) stayed on for one or two updates more, with the floor's
//    friction gone: bots left ledges at 350 units/s and flew on at 700 to 1200 (dm_lockout: a Predator 350 units in a fall of
//    0.47 s; Aliens off a wall up to 1690), past landings a player reaches with 130 units of flight. Here, every frame:
//    the first one off the floor takes that push away again and leaves what the falling state gives (AirAccel).
struct AirCut
{
    bool off, kept;
    LTVector floorV, was, now;       // the last velocity on the floor (then of the last frame); the acceleration taken away, what was left instead
    AirCut() : off(true), kept(false), floorV(0.0f, 0.0f, 0.0f), was(0.0f, 0.0f, 0.0f), now(0.0f, 0.0f, 0.0f) {}
};
std::map<std::string, AirCut> g_airCut;
int g_glideStops = 0;
int g_jumpArcs = 0, g_climbChases = 0, g_climbMerges = 0, g_crawlShifts = 0, g_glideShifts = 0, g_wallGuards = 0, g_floorSnaps = 0, g_wallHolds = 0, g_wallTurns = 0, g_wallDrops = 0, g_wallStarts = 0;   // MOVESTAT line
const float kJumpOver = 6.0f;                       // jumparc: how far over the ledge; my choice
std::map<std::string, int> g_voidCauses;   // of this map (VOIDSTAT)
int g_airCuts = 0, g_airCutFrames = 0;
float g_airCutMost = 0.0f;           // the most speed taken away at once

// the floor (or wall) under the feet of an alien on a wall: the movement's own test (UpdateStandingOn)
bool WallUnder(CAI* ai, const LTVector& p)
{
    const LTVector up = ai->GetUp();
    LTVector dims;
    g_pLTServer->Physics()->GetObjectDims(ai->m_hObject, &dims);
    return RayHit(p, p - up * (dims.y + 30.0f), ai->m_hObject);
}

// 6. bots.cfg wallspeed: an alien's top speed on a wall is set by its movement state (UpdateVelocity), which an AI runs ten times
//    a second; there is no friction on the wall, so its push (4750 units/s2) took it from 440 to 1040 units/s in between, off
//    the wall at the next edge (dm_lockout). A player's client caps it at every frame; so does this, where the wall ends
//    within the next update. (Everywhere, wallspeed 2: a climb then takes a player's time, and an attacker's new path, one a
//    second, breaks it off before the top: snacklab 17 STUCK against 3 in 100 bot-minutes.)
int g_wallCaps = 0;
void WallSpeedUpkeep(CAI* ai, int cms, LTVector& v)
{
    if (!g_cfg.wallSpeed || cms != CMS_WALLWALKING)
        return;
    const float top = ai->GetMovement()->GetMaxSpeed(CMS_WALLWALKING);
    if (top < 1.0f || v.MagSqr() <= top * top * 1.02f)
        return;
    if (g_cfg.wallSpeed < 2)
    {
        LTVector p;
        g_pLTServer->GetObjectPos(ai->m_hObject, &p);
        const LTVector q = p + v * 0.12f;
        if (RayHit(p, q, ai->m_hObject) || WallUnder(ai, q))
            return;
    }
    v *= top / v.Mag();
    g_pLTServer->SetVelocity(ai->m_hObject, &v);
    ++g_wallCaps;
}

void AirAccelUpkeep(Bot& b, CAI* ai, bool off, int cms, const LTVector& v)
{
    if (!g_cfg.airAccel)
        return;
    AirCut& c = g_airCut[b.name];
    const HOBJECT h = ai->m_hObject;
    const bool ground = cms == CMS_IDLE || cms == CMS_WALKING || cms == CMS_RUNNING || cms == CMS_PRE_CRAWLING || cms == CMS_CRAWLING ||
                        cms == CMS_POST_CRAWLING || cms == CMS_WALLWALKING;
    const bool falling = cms == CMS_PRE_FALLING || cms == CMS_STAND_FALL || cms == CMS_WALK_FALL || cms == CMS_WWALK_FALL;
    if (!off || !(ground || falling))
    {
        if (c.kept)
        {
            // back on the floor before its next update (a stair, a bump): it runs on
            LTVector a;
            g_pLTServer->Physics()->GetAcceleration(h, &a);
            if (ground && (a - c.now).MagSqr() < 1.0f)
                g_pLTServer->Physics()->SetAcceleration(h, &c.was);
            c.kept = false;
        }
        c.off = off;
        c.floorV = v;
        return;
    }
    c.off = true;
    const LTVector last = c.floorV;
    c.floorV = v;
    LTVector a;
    g_pLTServer->Physics()->GetAcceleration(h, &a);
    LTVector flat = cms == CMS_WALLWALKING ? a : LTVector(a.x, 0.0f, a.z);
    const float mag = flat.Mag(), air = ai->GetMovement()->GetCharacterButes()->m_fBaseAirAccel;
    if (mag <= air * 1.05f || mag < 1.0f)
        return;
    c.was = a;
    c.now = a - flat * (1.0f - air / mag);
    c.kept = true;
    ++g_airCutFrames;
    g_pLTServer->Physics()->SetAcceleration(h, &c.now);
    {
        // what this frame off the floor added along the push, at most to the speed it had before
        const LTVector dir = flat / mag;
        const float over = v.Dot(dir) - Max(last.Dot(dir), 0.0f), most = mag * g_pLTServer->GetFrameTime() * 1.1f;
        ++g_airCuts;
        if (over > 1.0f)
        {
            const float cut = Min(over, most);
            LTVector nv = v - dir * cut;
            g_pLTServer->SetVelocity(h, &nv);
            c.floorV = nv;
            g_airCutMost = Max(g_airCutMost, cut);
        }
    }
}

std::string OffCause(const Bot& b, CAI* ai, LTFLOAT now, const AirTrack& a);

// 4. bots.cfg airsteer: keys in the air. A player who sees that he falls past the floor holds the key back to it; the AI has no
//    such thing (it falls on with its last speed, in a fight without any push at all). A bot looks at its flight ten times a
//    second; when that ends in a void it takes the push (AirAccel, the players' own) whose flight comes down safely, the
//    highest landing first, and holds it. Not in a pounce or a glide (they have no air control).
int g_airSteers = 0, g_airDoomed = 0;

void AirSteer(Bot& b, CAI* ai, LTFLOAT now, AirTrack& a, int cms, const LTVector& p, const LTVector& v)
{
    const HOBJECT h = ai->m_hObject;
    const float air = ai->GetMovement()->GetCharacterButes()->m_fBaseAirAccel;
    if (!g_cfg.airSteer || !g_navLoaded || cms == CMS_POUNCING || cms == CMS_FACEHUG || cms == CMS_WALLWALKING || cms == CMS_CLIMBING || cms == CMS_SWIMMING ||
        cms == CMS_SPECIAL || cms == CMS_CLIPPING || cms == CMS_POST_CLIPPING || cms == CMS_PRE_POUNCE_JUMP || cms == CMS_POUNCE_JUMP || air <= 0.0f)
    {
        a.hold = false;
        return;
    }
    LTVector acc;
    g_pLTServer->Physics()->GetAcceleration(h, &acc);
    if (now >= a.steerAt)
    {
        a.steerAt = now + 0.1f;
        // the push it has now (the AI's toward its path's point, or the one held), then none
        const LTVector none(0.0f, 0.0f, 0.0f), is = a.hold ? a.push : LTVector(acc.x, 0.0f, acc.z);
        const float isMag = is.Mag();
        const LTVector same = isMag > air ? is * (air / isMag) : is;
        a.seen = FlightAhead(ai, p, v, same, 0.0f, a.floorPos.y);
        a.seenAt = now;
        if (a.seen.safe)
            a.push = same;               // (holds only when it held before)
        else if (isMag > 1.0f && (a.seen = FlightAhead(ai, p, v, none, 0.0f, a.floorPos.y)).safe)
        {
            a.push = none;
            a.hold = true;
        }
        else
        {
            a.push = none;
            // the push against the speed, then all around at full, half and a quarter of the push
            float bestY = -1e9f;
            LTVector flat(v.x, 0.0f, v.z);
            const float s = flat.Mag();
            const Flight fb = FlightAhead(ai, p, v, none, air, a.floorPos.y);
            if (fb.safe && s > 1.0f)
            {
                bestY = fb.at.y - fb.node * 0.3f;
                a.push = flat * (-Min(air, s / 0.1f) / s);
            }
            for (float k = 1.0f; k > 0.2f && bestY < -1e8f; k *= 0.5f)
                for (int i = 0; i < 12; ++i)
                {
                    const float r = i * 3.14159265f / 6.0f;
                    const LTVector push(cosf(r) * air * k, 0.0f, sinf(r) * air * k);
                    const Flight f = FlightAhead(ai, p, v, push, 0.0f, a.floorPos.y);
                    if (f.safe && f.at.y - f.node * 0.3f > bestY)
                    {
                        bestY = f.at.y - f.node * 0.3f;
                        a.push = push;
                        a.seen = f;
                    }
                }
            if (bestY > -1e8f)
            {
                g_airSteers += a.steered ? 0 : 1;
                a.steered = a.hold = true;
            }
            else
            {
                a.hold = false;
                a.steerAt = now + 0.3f;
                ++g_airDoomed;
            }
        }
    }
    if (!a.hold)
        return;
    // the AI's own update sets the speed and the push anew: the speed of the last frame goes on
    if (fabsf(acc.x - a.push.x) + fabsf(acc.z - a.push.z) > 1.0f)
    {
        const LTVector nv(a.flatV.x + a.push.x * g_pLTServer->GetFrameTime(), v.y, a.flatV.z + a.push.z * g_pLTServer->GetFrameTime());
        LTVector wv = nv;
        if ((LTVector(nv.x - v.x, 0.0f, nv.z - v.z)).MagSqr() < 400.0f * 400.0f && a.flatV.MagSqr() > 0.0f)
            g_pLTServer->SetVelocity(h, &wv);
        LTVector na(a.push.x, acc.y, a.push.z);
        g_pLTServer->Physics()->SetAcceleration(h, &na);
    }
}

// 5. bots.cfg edgebrake: a bot on the floor whose speed carries it over an edge within its next update, with a flight behind it
//    that ends in a void: it slows down to a speed whose flight lands (a drop to a narrow floor), else it goes along the
//    edge, else it stops. A path that insists for 1.5 s has its way for a second (no bot is held for good).
int g_edgeSlow = 0, g_edgeSlide = 0, g_edgeStop = 0, g_edgeLetGo = 0;
const LTFLOAT kEdgeAhead = 0.12f;    // the AI's update step and a frame

// (the flank of a mountain is no floor: outer_moon's bots slid down it into the void)
bool FloorUnder(CAI* ai, const LTVector& q)
{
    IntersectInfo ii;
    return FlightSegment(q, q - LTVector(0.0f, ai->GetDims().y + 48.0f, 0.0f), &ii) ? ii.m_Plane.m_Normal.y >= kFloorUp
        : RayHit(q, q - LTVector(0.0f, ai->GetDims().y + 48.0f, 0.0f), ai->m_hObject);
}

// On a walk link of the graph (the generator found floor there from the polygons). Some floors do not stop the engine's rays,
// only bodies: dm_lockout around 990 -832 175 (a brush at an odd angle); without this the brake held bots there.
float DistXZToSegment(const LTVector& p, const LTVector& a, const LTVector& b, float* t);   // (BotMgr.cpp, travel pounce)
const float kWalkway = 24.0f;
bool OnWalkway(const LTVector& f)
{
    const int n = g_nav.Nearest(Vec3(f.x, f.y, f.z));
    if (n < 0)
        return false;
    const avp2bots::NavNode& node = g_nav.Node(n);
    const LTVector at(node.pos.x, node.pos.y, node.pos.z);
    float t;
    if (fabsf(at.y - f.y) < 40.0f && DistXZToSegment(f, at, at, &t) < kWalkway)
        return true;
    for (size_t i = 0; i < node.links.size(); ++i)
    {
        const avp2bots::NavLink& k = node.links[i];
        if (k.kind != avp2bots::NAV_WALK)
            continue;
        const Vec3& e = g_nav.Node(k.to).pos;
        const LTVector mid(k.portal.x, k.portal.y, k.portal.z), to(e.x, e.y, e.z);
        if ((DistXZToSegment(f, at, mid, &t) < kWalkway && fabsf(at.y + (mid.y - at.y) * t - f.y) < 40.0f) ||
            (DistXZToSegment(f, mid, to, &t) < kWalkway && fabsf(mid.y + (to.y - mid.y) * t - f.y) < 40.0f))
            return true;
    }
    return false;
}

void EdgeBrake(Bot& b, CAI* ai, LTFLOAT now, AirTrack& a, int cms, const LTVector& p, const LTVector& v)
{
    if (!g_cfg.edgeBrake || !g_navLoaded || !(cms == CMS_IDLE || cms == CMS_WALKING || cms == CMS_RUNNING || cms == CMS_CRAWLING || (cms >= CMS_PRE_FALLING && cms <= CMS_WWALK_LAND && cms != CMS_POUNCE_FALL)) || now < a.letGo)
        return;
    const LTVector flat(v.x, 0.0f, v.z);
    const float s = flat.Mag();
    if (s < 20.0f)
        return;
    const LTVector dir = flat / s;
    const float ahead = s * kEdgeAhead + 8.0f;
    const LTVector q = p + dir * ahead;
    if (FloorUnder(ai, q) || RayHit(p, q, ai->m_hObject) || FloorUnder(ai, p + dir * (ahead + 40.0f)))
        return;                          // floor, a wall before the edge, or a gap the body slides over
    if (!FloorUnder(ai, p) || FlightLands(ai, q, flat, p.y))
        return;                          // (a floor the rays do not see: nothing to go by)
    if (OnWalkway(LTVector(q.x, q.y - ai->GetDims().y, q.z)))
        return;
    const bool path = ai->GetCurrentAction() && dynamic_cast<const AIActionMoveTo*>(ai->GetCurrentAction());
    if (now - a.brakeLast > 0.3f)
        a.brakeAt = now;
    a.brakeLast = now;
    if (path && now - a.brakeAt > 1.5f)
    {
        a.letGo = now + 1.0f;
        ++g_edgeLetGo;
        if (g_cfg.voidTrace)
            Log("EDGELETGO %s at %.0f %.0f %.0f speed %.0f %.0f: %s", b.name.c_str(), p.x, p.y, p.z, v.x, v.z, OffCause(b, ai, now, a).c_str());
        return;
    }
    LTVector nv(0.0f, 0.0f, 0.0f);
    int* count = &g_edgeStop;
    static const float kSlow[3] = {0.65f, 0.4f, 0.2f};
    for (int i = 0; i < 3 && nv.MagSqr() < 1.0f; ++i)
        if (FlightLands(ai, q, flat * kSlow[i], p.y))
        {
            nv = flat * kSlow[i];
            count = &g_edgeSlow;
        }
    static const float kTurn[6] = {30.0f, -30.0f, 60.0f, -60.0f, 80.0f, -80.0f};
    for (int i = 0; i < 6 && nv.MagSqr() < 1.0f; ++i)
    {
        const float r = kTurn[i] * 3.14159265f / 180.0f;
        const LTVector d(dir.x * cosf(r) - dir.z * sinf(r), 0.0f, dir.x * sinf(r) + dir.z * cosf(r));
        if (FloorUnder(ai, p + d * ahead) && !RayHit(p, p + d * ahead, ai->m_hObject))
        {
            nv = d * (s * cosf(r));
            count = &g_edgeSlide;
        }
    }
    if (a.brakeAt == now)
    {
        ++*count;
        if (g_cfg.voidTrace > 1)
        {
            // what the rays saw: under the bot, under the next step
            std::string s;
            for (int i = 0; i < 3; ++i)
            {
                const LTVector r = i == 0 ? p : i == 1 ? q : p + dir * (ahead + 40.0f);
                IntersectInfo ii;
                char t[200];
                const bool hit = FlightSegment(r, r - LTVector(0.0f, 300.0f, 0.0f), &ii);
                char name[64] = "world";
                if (hit && ii.m_hObject)
                    g_pLTServer->GetObjectName(ii.m_hObject, name, sizeof(name));
                sprintf(t, " | %.0f %.0f: %s y %.0f normal %.2f %.2f %.2f %.40s", r.x, r.z, hit ? "hit" : "none", hit ? ii.m_Point.y : 0.0f,
                    hit ? ii.m_Plane.m_Normal.x : 0.0f, hit ? ii.m_Plane.m_Normal.y : 0.0f, hit ? ii.m_Plane.m_Normal.z : 0.0f, hit ? name : "-");
                s += t;
            }
            const Flight f = FlightAhead(ai, q, flat, LTVector(0.0f, 0.0f, 0.0f), 0.0f, p.y);
            Log("EDGE %s %s at %.0f %.0f %.0f (feet %.0f) speed %.0f %.0f -> %.0f %.0f%s | flight %s %.0f %.0f %.0f node %.0f", b.name.c_str(),
                count == &g_edgeSlow ? "slow" : count == &g_edgeSlide ? "slide" : "stop", p.x, p.y, p.z, p.y - ai->GetDims().y, v.x, v.z, nv.x, nv.z,
                s.c_str(), f.lands ? "lands" : "none", f.at.x, f.at.y, f.at.z, f.node);
        }
    }
    nv.y = v.y > -300.0f ? v.y : 0.0f;
    g_pLTServer->SetVelocity(ai->m_hObject, &nv);
    LTVector acc;
    g_pLTServer->Physics()->GetAcceleration(ai->m_hObject, &acc);
    acc.x = acc.z = 0.0f;
    g_pLTServer->Physics()->SetAcceleration(ai->m_hObject, &acc);
}

int g_landFriction = 0;

void LogVoidStats()
{
    std::string s;
    char t[96];
    for (std::map<std::string, int>::const_iterator it = g_voidCauses.begin(); it != g_voidCauses.end(); ++it)
    {
        sprintf(t, " %.60s=%d", it->first.c_str(), it->second);
        s += t;
    }
    Log("VOIDSTAT aircuts=%d (%d frames, up to %.0f units/s) glidestops=%d steers=%d doomed=%d edges slow=%d slide=%d stop=%d letgo=%d pouncevoid=%d calledoff=%d wallcaps=%d landings=%d flights=%d deaths:%s",
        g_airCuts, g_airCutFrames, g_airCutMost, g_glideStops, g_airSteers, g_airDoomed, g_edgeSlow, g_edgeSlide, g_edgeStop, g_edgeLetGo, g_pounceVoid, g_pounceOff, g_wallCaps, g_landFriction, g_flights,
        s.empty() ? " none" : s.c_str());
    Log("MOVESTAT jumparcs=%d climbchases=%d glideshifts=%d wallguards=%d floorsnaps=%d wallholds=%d wallturns=%d walldrops=%d wallstarts=%d lowjumps=%d climbmerges=%d crawlshifts=%d", g_jumpArcs, g_climbChases, g_glideShifts, g_wallGuards, g_floorSnaps, g_wallHolds, g_wallTurns, g_wallDrops, g_wallStarts, g_lowJumps, g_climbMerges, g_crawlShifts);
}

// bots.cfg glideroom: a wall walker's body is a cube, 31 to 35 to each side. Where the wall is hardly wider (UMP3 dm_loki_station: a
// round shaft, its faces 64 wide, the climb 8 beside the middle) a corner of it is inside the next face: the engine turns the
// Alien to that face, it loses its hold, or is pushed out through the wall.
bool CubeClear(const LTVector& c, float h, const avp2bots::Vec3& normal, float side)
{
    const LTVector n(normal.x, 0.0f, normal.z), a(normal.z, 0.0f, -normal.x);
    for (int i = 0; i < 12; ++i)   // its corners, and the middles of its upright edges; so much more room along the wall
        if (!ClearLine(c, c + n * (i & 1 ? h : -h) + a * (i & 2 ? h + side : -h - side) + LTVector(0.0f, (i / 4 - 1) * h, 0.0f)))
            return false;
    return true;
}

// where on the wall (surface point, normal) a wall walker with this cube has room: in the middle of the room it has within 16 to
// each side (a place with 4 to spare stays)
struct GlideSpot
{
    int x, y, z, h;
    bool operator<(const GlideSpot& o) const { return x != o.x ? x < o.x : y != o.y ? y < o.y : z != o.z ? z < o.z : h < o.h; }
};
std::map<GlideSpot, float> g_glideRoom;

avp2bots::Vec3 GlideRoom(const avp2bots::Vec3& at, const avp2bots::Vec3& normal, float h)
{
    if (!g_cfg.glideRoom || fabsf(normal.y) > 0.1f)
        return at;
    const GlideSpot key = {(int)floorf(at.x * 4.0f), (int)floorf(at.y * 4.0f), (int)floorf(at.z * 4.0f), (int)h};
    const std::map<GlideSpot, float>::const_iterator known = g_glideRoom.find(key);
    float shift = 0.0f;
    if (known != g_glideRoom.end())
        shift = known->second;
    else
    {
        const LTVector mid = LTVector(at.x, at.y, at.z) + LTVector(normal.x, normal.y, normal.z) * (h * 1.1f), side(normal.z, 0.0f, -normal.x);
        if (!CubeClear(mid, h - 0.5f, normal, 4.0f))
        {
            bool clear[17];
            for (int i = 0; i < 17; ++i)
                clear[i] = CubeClear(mid + side * ((i - 8) * 2.0f), h - 0.5f, normal, 0.0f);
            for (int k = 0; k < 17; ++k)
            {
                const int i = 8 + (k & 1 ? (k + 1) / 2 : -(k / 2));   // the nearest clear place, and the clear ones beside it
                if (!clear[i])
                    continue;
                int lo = i, hi = i;
                while (lo > 0 && clear[lo - 1])
                    --lo;
                while (hi < 16 && clear[hi + 1])
                    ++hi;
                // (room open to one side: no farther than 4 from the corner)
                shift = lo == 0 && hi == 16 ? 0.0f : lo == 0 ? (max(0, min(i, hi - 2)) - 8) * 2.0f : hi == 16 ? (min(16, max(i, lo + 2)) - 8) * 2.0f : lo + hi - 16.0f;
                break;
            }
        }
        g_glideRoom[key] = shift;
    }
    if (shift == 0.0f)
        return at;
    ++g_glideShifts;
    return avp2bots::Vec3(at.x + normal.z * shift, at.y, at.z - normal.x * shift);
}

// bots.cfg climbmerge: the wall goes on without a gap, a ledge or a beam between these two places above one another
// (at the height of the openings, too: those are beside the wall or across from it)
std::map<std::pair<GlideSpot, GlideSpot>, bool> g_wallRuns;
bool WallGoesOn(const avp2bots::Vec3& a, const avp2bots::Vec3& b, const avp2bots::Vec3& normal, float h)
{
    const avp2bots::Vec3 lo = a.y < b.y ? a : b, hi = a.y < b.y ? b : a;
    const GlideSpot kl = {(int)floorf(lo.x), (int)floorf(lo.y), (int)floorf(lo.z), (int)h}, kh = {(int)floorf(hi.x), (int)floorf(hi.y), (int)floorf(hi.z), (int)h};
    const std::pair<GlideSpot, GlideSpot> key(kl, kh);
    const std::map<std::pair<GlideSpot, GlideSpot>, bool>::const_iterator known = g_wallRuns.find(key);
    if (known != g_wallRuns.end())
        return known->second;
    const LTVector n(normal.x, normal.y, normal.z);
    const int steps = (int)((hi.y - lo.y) / 24.0f) + 1;
    bool ok = true;
    for (int i = 0; i <= steps && ok; ++i)
    {
        const float f = (float)i / (float)steps;
        const LTVector mid = LTVector(lo.x + (hi.x - lo.x) * f, lo.y + (hi.y - lo.y) * f, lo.z + (hi.z - lo.z) * f) + n * (h * 1.1f);
        ok = CubeClear(mid, h - 2.0f, normal, 0.0f) && !ClearLine(mid, mid - n * (h * 1.1f + 8.0f));
    }
    g_wallRuns[key] = ok;
    return ok;
}

// bots.cfg crawlside: a crouched Predalien is a cube of 62 to 70. The waypoints and link points of a low passage are where a body of 32
// passes: beside the jamb of a doorway 64 wide (dm_loki_station, the way out of the shaft's foot) it never got to them, and pushed.
bool CrawlClear(const LTVector& c, float h)
{
    static const float side[8][2] = {{1, 1}, {1, -1}, {-1, 1}, {-1, -1}, {1, 0}, {-1, 0}, {0, 1}, {0, -1}};
    for (int i = 0; i < 24; ++i)   // (a step up of the floor does not count: the engine takes it)
        if (!ClearLine(c, c + LTVector(side[i % 8][0] * h, i < 8 ? 20.0f - h : i < 16 ? 0.0f : h - 1.0f, side[i % 8][1] * h)))
            return false;
    return true;
}
std::map<GlideSpot, std::pair<float, float> > g_crawlSpots;
avp2bots::Vec3 CrawlSpot(const avp2bots::Vec3& at, float h)
{
    const GlideSpot key = {(int)floorf(at.x), (int)floorf(at.y), (int)floorf(at.z), (int)h};
    const std::map<GlideSpot, std::pair<float, float> >::const_iterator known = g_crawlSpots.find(key);
    std::pair<float, float> by(0.0f, 0.0f);
    if (known != g_crawlSpots.end())
        by = known->second;
    else
    {
        const LTVector mid(at.x, at.y + h + 1.0f, at.z);
        if (!CrawlClear(mid, h))
        {
            int best = 33;
            for (int axis = 0; axis < 2; ++axis)
            {
                const LTVector way(axis ? 0.0f : 1.0f, 0.0f, axis ? 1.0f : 0.0f);
                for (int k = 1; k < best; ++k)
                    for (int sign = -1; sign <= 1; sign += 2)
                        if (k < best && ClearLine(mid, mid + way * (float)(sign * k)) && CrawlClear(mid + way * (float)(sign * k), h))
                        {
                            // the middle of the room there, 8 in at most
                            int more = 0;
                            while (more < 16 && CrawlClear(mid + way * (float)(sign * (k + more + 1)), h))
                                ++more;
                            const float to = (float)sign * ((float)k + (float)more * 0.5f);
                            by = axis ? std::make_pair(0.0f, to) : std::make_pair(to, 0.0f);
                            best = k;
                        }
            }
        }
        g_crawlSpots[key] = by;
    }
    if (by.first == 0.0f && by.second == 0.0f)
        return at;
    ++g_crawlShifts;
    return avp2bots::Vec3(at.x + by.first, at.y, at.z + by.second);
}

// room for a standing body of these half dims over this place of a floor (rays up along its four edges)
bool StandsAt(const avp2bots::Vec3& floor, const LTVector& dims)
{
    for (int i = 0; i < 4; ++i)
    {
        const float x = floor.x + (i & 1 ? 1.0f : -1.0f) * (dims.x - 0.5f), z = floor.z + (i & 2 ? 1.0f : -1.0f) * (dims.x - 0.5f);
        if (!ClearLine(LTVector(floor.x, floor.y + 40.0f, floor.z), LTVector(x, floor.y + 40.0f, z)) ||
            !ClearLine(LTVector(x, floor.y + 40.0f, z), LTVector(x, floor.y + 2.0f * dims.y - 1.0f, z)))
            return false;
    }
    return true;
}

// room for a crouched Predalien (a cube 'half' to each side) in front of a ledge: over what it steps on (25), as wide as it is
bool CrouchesAt(const avp2bots::Vec3& from, const avp2bots::Vec3& at, float half)
{
    if (!ClearLine(LTVector(from.x, from.y + 34.0f, from.z), LTVector(at.x, at.y + 34.0f, at.z)))
        return false;
    for (int i = 0; i < 4; ++i)
    {
        const float x = at.x + (i & 1 ? 1.0f : -1.0f) * (half - 1.0f), z = at.z + (i & 2 ? 1.0f : -1.0f) * (half - 1.0f);
        if (!ClearLine(LTVector(at.x, at.y + 34.0f, at.z), LTVector(x, at.y + 34.0f, z)) ||
            !ClearLine(LTVector(x, at.y + 28.0f, z), LTVector(x, at.y + 2.0f * half - 2.0f, z)))
            return false;
    }
    return true;
}

// bots.cfg headlearn: a Predalien (140 high) walks through where the graph finds room over the way's middle; under a round or
// slanted top its shoulders stay behind (UMP3 lc_space-pods 2255 -4274 -6984: a bot stood there for half a minute).
// When only its head is held (rays ahead at its sides and middle: free up to a crouched body, something of the world above),
// the way counts as low from then on: it crouches through, as it does where the graph knows it.
// bots.cfg headrays: the ray at its very top alone went over a lintel with a window above it (UMP3 rfw_hadleys_hope -1056 334 2004
// and -992 334 2004: free at 139 over its feet, held at 132: up to 10 pushes a match, nothing learnt).
bool LowWayLearn(Bot& b, CAI* ai, int from, int to)
{
    const LTVector dims = ai->GetDims(), p = ai->GetPosition();
    const CAIStrategyMove* const mv = ai->GetMovePtr();
    if (!g_cfg.headLearn || !g_cfg.crawl || b.species != BOT_ALIEN || dims.y < 62.0f || !mv)
        return false;
    LTVector dir = mv->BotGetDest() - p;
    dir.y = 0.0f;
    if (dir.Mag() < 1.0f)
        return false;
    dir.Norm();
    const LTVector side(dir.z, 0.0f, -dir.x);
    static const float kUp[] = {12.0f, 36.0f, 62.0f};        // over its feet: a crouched body
    bool head = false;
    for (int s = -1; s <= 1; ++s)
    {
        LTVector a = p + side * (s * (dims.x - 1.0f));
        const float feet = p.y - dims.y;
        for (int i = 0; i < 3; ++i)
        {
            a.y = feet + kUp[i];
            if (!ClearLine(a, a + dir * (dims.x + 8.0f)))
                return false;
        }
        static const float kDown[] = {1.0f, 8.0f, 24.0f, 44.0f};    // under its top: down to a crouched body's
        for (int i = 0; i < (g_cfg.headRays ? 4 : 1) && !head; ++i)
        {
            a.y = p.y + dims.y - kDown[i];
            head = !ClearLine(a, a + dir * (dims.x + 8.0f));
        }
    }
    return head && g_nav.NoteHead(from, to, 2.0f * dims.y - 8.0f);
}

void ForgetBodies(const std::string* name);   // (below)
void ResetVoidStats()
{
    g_glideRoom.clear();
    g_cubeRoom.clear();
    g_wallRuns.clear();
    g_crawlSpots.clear();
    ForgetBodies(0);
    g_airCuts = g_airCutFrames = g_glideStops = g_jumpArcs = g_climbChases = g_glideShifts = g_wallGuards = g_floorSnaps = g_wallHolds = g_wallTurns = g_wallDrops = g_wallStarts = g_lowJumps = g_climbMerges = g_crawlShifts = 0;
    g_airSteers = g_airDoomed = g_edgeSlow = g_edgeSlide = g_edgeStop = g_edgeLetGo = g_pounceVoid = g_pounceOff = g_wallCaps = g_landFriction = g_flights = 0;
    g_airCutMost = 0.0f;
    g_voidCauses.clear();
}

// Why the bot left the floor: "pounce", "dodge", "knock" (faster than it runs, just hurt), "jump:<which>", "drop"
// (its path's), "leg" (a strafe in a fight), "path", or the action.
std::string OffCause(const Bot& b, CAI* ai, LTFLOAT now, const AirTrack& a)
{
    CharacterMovement* m = ai->GetMovement();
    const int cms = (int)m->GetMovementState();
    const AIAction* act = ai->GetCurrentAction();
    const CAIStrategyMove* mv = ai->GetMovePtr();
    LTVector v;
    g_pLTServer->GetVelocity(ai->m_hObject, &v);
    const float vy = v.y;
    v.y = 0.0f;
    char t[200];
    const char* k = 0;
    if (cms == CMS_PRE_POUNCE_JUMP || cms == CMS_POUNCE_JUMP || cms == CMS_POUNCE_FALL)
        k = "pounce";
    else if (b.dodgeUntil > now)
        k = "dodge";
    else if (now - b.lastFoeAt < 0.5f && v.Mag() > 1.25f * m->GetMaxSpeed(CMS_RUNNING))
        k = "knock";
    else if (cms >= CMS_PRE_JUMPING && cms <= CMS_WWALK_JUMP)
        k = b.spAir || b.spJumpUntil > 0.0f ? "jump:spring" : b.cjJumpUntil > 0.0f || b.cjStandAt > now ? "jump:crouch"
            : now < b.sjNext && b.sjNext - now > 0.3f ? "jump:stuck" : b.tjAirUntil > 0.0f ? "jump:travel" : b.cm.jumped ? "jump:leg"
            : act && !strcmp(typeid(*act).name(), "class AIActionJumpTo") ? "jump:nav" : "jump:other";
    std::string s;
    if (!k && mv && act && dynamic_cast<const AIActionMoveTo*>(act))
    {
        const LTVector& d = mv->BotGetDest();
        const Vec3 dest(d.x, d.y, d.z);
        for (size_t i = 0; i < b.drops.size() && !k; ++i)
            if (avp2bots::DistXZ(dest, b.drops[i].second) < 8.0f)
            {
                k = "drop";
                sprintf(t, " landing %.0f %.0f %.0f", b.drops[i].second.x, b.drops[i].second.y, b.drops[i].second.z);
                s = t;
            }
        if (!k)
            k = "path";
    }
    if (!k && b.cm.hasLeg && IsFireOrAim(act))
        k = "leg";
    if (!k)
        k = act ? typeid(*act).name() : "none";
    int from = -1, to = -1;
    StuckLinkOf(b, ai, &from, &to);
    sprintf(t, " speed %.0f up %.0f cms %d link %d>%d", v.Mag(), vy, cms, from, to);
    s = std::string(k) + s + t;
    if (mv)
    {
        const LTVector& d = mv->BotGetDest();
        sprintf(t, " dest %.0f %.0f %.0f", d.x, d.y, d.z);
        s += t;
    }
    if (now - b.lastFoeAt < 1.0f)
    {
        sprintf(t, " hurt %.2f s before", (float)(now - b.lastFoeAt));
        s += t;
    }
    if (ai->HasTarget())
        s += ai->GetTarget().IsPartiallyVisible() ? " target seen" : " target";
    return s;
}

char ActCode(CAI* ai)
{
    const AIAction* act = ai->GetCurrentAction();
    if (!act)
        return '-';
    if (dynamic_cast<const AIActionMoveTo*>(act))
        return 'M';
    if (IsFireOrAim(act))
        return 'F';
    const char* n = typeid(*act).name();       // "class AIActionX...": X
    return strlen(n) > 14 ? n[14] : '?';
}

// Every frame (BotMgr_Update): the engine's place, speed and floor (the bot's own update runs ten times a second at most).
bool OnFloor(HOBJECT h, float* normalY = 0)
{
    CollisionInfo info;
    g_pLTServer->Physics()->GetStandingOn(h, &info);
    if (normalY)
        *normalY = info.m_hPoly != INVALID_HPOLY ? info.m_Plane.m_Normal.y : 1.0f;
    return info.m_hObject != LTNULL || info.m_hPoly != INVALID_HPOLY;
}

// 8. bots.cfg jumparc: the AI's jump (CharacterMovementState_AIJump) sets its speed at the bot's own updates only, one in 0.12 to
//    0.16 s, and lasts 0.1 to 0.4 s. At the first one it stands still (0 % of the way), and most jumps were over at the next:
//    the body was moved to the end in one straight step (SetPos), into the side of the ledge it was to land on, slid along it to
//    the ledge's height and fell down again, over and over (UMP3 dm_overwatch, a slab 32 high: 21 of 52 jumps up missed). A
//    player jumps 66 high over it. Here: the same arc (a quarter as high as it is long) in the same time, every frame; onto a
//    ledge as high as it takes to be over its edge at 60 % of the flight, and what the wall held back is made up in the time left.
void JumpDrive(CAI* ai, LTFLOAT now)
{
    CharacterMovement* m = ai->GetMovement();
    if (!g_cfg.jumpArc || m->GetMovementState() != CMS_SPECIAL || ActCode(ai) != 'J')
        return;
    const CharacterVars* v = m->GetCharacterVars();
    const LTVector way = v->m_vDestination - v->m_vStart;
    const float len = way.Mag(), speed = m->GetCharacterButes()->m_fBaseJumpSpeed * v->m_fJumpSpeedMod;
    const float dt = g_pLTServer->GetFrameTime();
    if (len < 1.0f || speed < 1.0f || dt < 0.001f)
        return;
    const float total = len / speed, gone = now - v->m_fStampTime;
    const float part = min(1.0f, (gone + dt) / total), left = min(1.0f, dt / max(dt, total - gone));
    float high = len * 0.25f;
    if (way.y >= 8.0f && way.y <= 72.0f)
        high = max(high, (0.4f * way.y + kJumpOver) / 0.951f);     // at 60 % kJumpOver over the edge (sin 0.6 pi = 0.951)
    LTVector p;
    g_pLTServer->GetObjectPos(ai->m_hObject, &p);
    LTVector step = (v->m_vDestination - p) * left;
    step.y = v->m_vStart.y + way.y * part + high * sinf(MATH_PI * part) - p.y;
    step /= dt;
    g_pLTServer->SetVelocity(ai->m_hObject, &step);
    g_jumpArcs += gone <= dt;
}

// 9. bots.cfg wallguard: an Alien crawls at up to 1700 units/s between two updates of its AI and changes the size of its body
//    against the wall it holds on to: both brought it through walls 32 thick in one frame (UMP3 dm_loki_station: out of the
//    shaft it climbed in, into the rock round it, where it crawled on without a way back). In one frame from one side of
//    something solid into it or to the other (not round an edge, where the faces it went in and out by stand across each other):
//    it is put back where it was, without the speed towards the wall.
bool WorldRay(const LTVector& a, const LTVector& b, LTVector* normal)
{
    IntersectQuery q;
    IntersectInfo info;
    q.m_From = a;
    q.m_To = b;
    q.m_Flags = IGNORE_NONSOLID;   // world geometry
    if (!g_pLTServer->IntersectSegment(&q, &info))
        return false;
    *normal = info.m_Plane.m_Normal;
    return true;
}

//    The same for a wall walker that was shoved aside in the open, much farther than its speed: the engine does it at the volume of
//    a ladder (same shaft: from the wall at z -29 to z 23 in one frame, with its speed turned round, each time it began to climb).
//    It goes on with the speed its last update gave it. No more than 1.5 s at one place.
//    (Out of something solid that it stood in, the floor at the shaft's foot, it is moved rightly: only from a place where it was free.)
bool BodyFree(const LTVector& p, const LTVector& dims)
{
    LTVector n;
    const LTVector x(dims.x - 6.0f, 0.0f, 0.0f), y(0.0f, dims.y - 6.0f, 0.0f), z(0.0f, 0.0f, dims.z - 6.0f);
    return !WorldRay(p, p + x, &n) && !WorldRay(p, p - x, &n) && !WorldRay(p, p + y, &n) && !WorldRay(p, p - y, &n) &&
           !WorldRay(p, p + z, &n) && !WorldRay(p, p - z, &n);
}

struct WallSide
{
    LTVector p, held;
    LTFLOAT at, heldAt, putAt;
    bool glide, wall;
    WallSide() : p(0.0f, 0.0f, 0.0f), held(0.0f, 0.0f, 0.0f), at(-100.0f), heldAt(-100.0f), putAt(-100.0f), glide(true), wall(false) {}
};
std::map<std::string, WallSide> g_wallSide;

// 10. bots.cfg wallhold: a wall walker looks for the wall under its feet (a ray as long as its half height + 30) at each update of its
//     movement, and lets go when it was not there for 0.2 s of updates (CharacterMovement::UpdateStandingOn). A player's movement is
//     updated every frame: more than ten looks. An AI's is updated twice in the same moment, once in 0.12 to 0.16 s: one look that
//     missed (turned at a corner, a frame off the wall) counted 0.24 to 0.32 s, and it let go. Here the look is taken every frame.
//     bots.cfg wallturn: the engine turns a wall walker to every face its body touches, a ladder's volume too, which is not solid
//     (dm_loki_station's shaft: Ladder0's front face, normal 0.11 0 -0.99, 48 off the wall, the body is 62 wide): it looked for its
//     wall in the middle of the shaft. With nothing solid under its feet, and its wall still there, it is turned back to it.
std::map<std::string, LTFLOAT> g_wallSeen;
//     Without 16 units of way in 0.8 s it lets go for 1 s and falls to its feet: the engine turned it away again at every frame.
struct WallUp
{
    LTRotation rot;
    LTVector up, from;
    LTFLOAT at, turnAt, since, off, plain;
    WallUp() : up(0.0f, 0.0f, 0.0f), from(0.0f, 0.0f, 0.0f), at(-100.0f), turnAt(-100.0f), since(-100.0f), off(-100.0f), plain(-100.0f) {}
};
std::map<std::string, WallUp> g_wallUp;

//     It is the engine's own turning (FLAG2_ORIENTMOVEMENT: a wall walker follows the faces it touches) that shoves, throws through
//     walls and turns away there: measured without it, 1 body a match thrown through a wall instead of 25. After each of these the
//     bot goes on along its wall for 0.4 s without it (hook wallplain); then it can go over to another wall or the floor again.
bool WallPlain(const std::string& name, LTFLOAT now)
{
    const std::map<std::string, WallUp>::const_iterator w = g_wallUp.find(name);
    return g_cfg.wallTurn && w != g_wallUp.end() && now < w->second.plain && now >= w->second.plain - 0.4f;
}

// What is kept of a body, by the bot's name: a new name at each spawn, so it goes with the body (0 = all, a new map).
void ForgetBodies(const std::string* name)
{
    if (!name)
    {
        g_air.clear();
        g_airCut.clear();
        g_wallSide.clear();
        g_wallSeen.clear();
        g_wallUp.clear();
        return;
    }
    g_airCut.erase(*name);
    g_wallSide.erase(*name);
    g_wallSeen.erase(*name);
    g_wallUp.erase(*name);
}

void SetWallPlain(const std::string& name, HOBJECT hObj, LTFLOAT now)
{
    if (!g_cfg.wallTurn)
        return;
    WallUp& k = g_wallUp[name];
    if (k.up.y > 0.7f && now >= k.at && now - k.at < 0.2f)
        return;     // on a floor: only that turning takes it on to the wall (dm_loki_station, the shaft's foot: 1.3 s instead of 0.6)
    k.plain = now + 0.4f;
    uint32 f = 0;
    g_pLTServer->Common()->GetObjectFlags(hObj, OFT_Flags2, f);
    g_pLTServer->Common()->SetObjectFlags(hObj, OFT_Flags2, f & ~FLAG2_ORIENTMOVEMENT);
}

// A wall as the game's own look for it takes it (CharacterMovement::UpdateStandingOn): the world, or a solid object made of
// polygons. (With the world alone an Alien that the engine had turned rightly to a pane was turned back to the floor, again and
// again: dm_overwatch, the well at 20 -424 -2168, its climb is the brush TranslucentWorldModel7.)
bool WallRay(const LTVector& from, const LTVector& to, HOBJECT self, LTVector* normal = 0)
{
    IntersectQuery q;
    IntersectInfo info;
    q.m_From = from;
    q.m_To = to;
    q.m_Flags = IGNORE_NONSOLID | INTERSECT_HPOLY | INTERSECT_OBJECTS;
    q.m_FilterFn = LegRayFilter;
    q.m_pUserData = self;
    if (!g_pLTServer->IntersectSegment(&q, &info) || info.m_hPoly == INVALID_HPOLY)
        return false;
    if (normal)
        *normal = info.m_Plane.m_Normal;
    return true;
}

void WallLook(Bot& b, CAI* ai, LTFLOAT now)
{
    if ((!g_cfg.wallHold && !g_cfg.wallTurn && !g_cfg.wallStart) || b.species != BOT_ALIEN || ai->GetMovement()->GetMovementState() != CMS_WALLWALKING)
        return;
    LTVector p, r, u, f, dims;
    LTRotation rot;
    g_pLTServer->GetObjectPos(ai->m_hObject, &p);
    g_pLTServer->GetObjectRotation(ai->m_hObject, &rot);
    g_pLTServer->GetMathLT()->GetRotationVectors(rot, r, u, f);
    g_pLTServer->Physics()->GetObjectDims(ai->m_hObject, &dims);
    const float reach = dims.y + 30.0f;
    // At the foot of a climb the engine turns a body that touches floor and wall halfway only (up 0 .7 .7): its run then goes into
    // the wall, its weight to the floor, and it stayed there for a second or more with a speed of 1190; or it is thrown through
    // the wall in that turn (dm_loki_station 0 -1777 -40). A player's Alien goes on up: so it is turned to that wall at once, only
    // turned, and only when it touches it and its climb goes on right above.
    if (g_cfg.wallStart && u.y > 0.3f && ActCode(ai) == 'W')
    {
        const CAIStrategyMove* mv = ai->GetMovePtr();
        const LTVector to = mv ? mv->BotGetDest() - p : LTVector(0.0f, 0.0f, 0.0f);
        LTVector flat(to.x, 0.0f, to.z), n;
        const float away = flat.Mag();
        if (away < 4.0f)
            flat.Init(-u.x, 0.0f, -u.z);
        if (to.y > 60.0f && to.y > 2.0f * away && flat.Mag() > 0.1f)
        {
            flat.Norm();
            if (WallRay(p, p + flat * (Max(dims.x, 24.0f) + 12.0f), ai->m_hObject, &n) && fabsf(n.y) < 0.3f)
            {
                LTVector ahead = LTVector(0.0f, 1.0f, 0.0f) - n * n.y;
                ahead.Norm();
                g_pLTServer->GetMathLT()->AlignRotation(rot, ahead, n);
                g_pLTServer->SetObjectRotation(ai->m_hObject, &rot);
                u = n;
                WallUp& k = g_wallUp[b.name];
                k.rot = rot;
                k.up = n;
                k.at = now;
                SetWallPlain(b.name, ai->m_hObject, now);
                ++g_wallStarts;
            }
        }
    }
    const std::map<std::string, WallUp>::const_iterator w = g_wallUp.find(b.name);
    if (WallRay(p, p - u * reach, ai->m_hObject))
    {
        WallUp& k = g_wallUp[b.name];
        k.rot = rot;
        k.up = u;
        k.at = now;
    }
    else if (g_cfg.wallTurn && w != g_wallUp.end() && now >= w->second.at && now - w->second.at < 1.0f && WallRay(p, p - w->second.up * reach, ai->m_hObject))
    {
        WallUp& k = g_wallUp[b.name];
        if (now >= k.off - 1.0f && now < k.off)
            return;
        if (now < k.since || now - k.turnAt > 0.5f || (p - k.from).Mag() > 16.0f)
        {
            k.from = p;
            k.since = now;
        }
        k.turnAt = now;
        if (now - k.since > 0.8f)
        {
            k.off = now + 1.0f;
            ++g_wallDrops;
            if (g_cfg.debug)
                Log("WALLDROP %s %s at %.0f %.0f %.0f up %.1f %.1f %.1f wall %.1f %.1f %.1f", b.name.c_str(), ClassName(b), p.x, p.y, p.z, u.x, u.y, u.z, k.up.x, k.up.y, k.up.z);
            return;
        }
        LTRotation back = k.rot;
        g_pLTServer->SetObjectRotation(ai->m_hObject, &back);
        k.at = now;
        SetWallPlain(b.name, ai->m_hObject, now);
        ++g_wallTurns;
    }
    else
        return;
    g_wallSeen[b.name] = now;
}

void WallGuard(Bot& b, CAI* ai, LTFLOAT now)
{
    if (!g_cfg.wallGuard || b.species != BOT_ALIEN)
        return;
    WallSide& w = g_wallSide[b.name];
    const int cms = (int)ai->GetMovement()->GetMovementState();
    LTVector p, in(0.0f, 0.0f, 0.0f), out;
    g_pLTServer->GetObjectPos(ai->m_hObject, &p);
    const float d = (p - w.p).Mag(), dt = (float)(now - w.at);
    const bool glide = cms == CMS_SPECIAL || cms == CMS_CLIPPING || cms == CMS_POST_CLIPPING, wall = cms == CMS_WALLWALKING;
    bool back = false;
    LTVector v = ai->GetMovement()->GetCharacterVars()->m_vVelocity;
    if (!glide && !w.glide && dt >= 0.0f && dt < 0.3f && d > 8.0f && d < 130.0f)
    {
        back = WorldRay(w.p, p, &in) && !(WorldRay(p, w.p, &out) && fabsf(in.Dot(out)) < 0.7f);
        if (!back)
        {
            in.Init(0.0f, 0.0f, 0.0f);
            back = wall && w.wall && d > 24.0f && d > 3.0f * v.Mag() * dt + 12.0f && BodyFree(w.p, ai->GetDims());
        }
    }
    if (back)
    {
        if (now < w.heldAt || now - w.putAt > 0.5f || (w.p - w.held).Mag() > 16.0f)
        {
            w.held = w.p;
            w.heldAt = now;
        }
        back = now - w.heldAt < 1.5f;
        w.putAt = now;
    }
    if (back)
    {
        // (a little off the wall, and on along it: at the same place the same would happen again)
        const float into = v.Dot(in);
        if (into < 0.0f)
            v -= in * into;
        LTVector to = w.p + in * 2.0f + v * Min(dt, 0.05f), hit;
        if (WorldRay(w.p, to, &hit))
            to = w.p;
        g_pLTServer->SetObjectPos(ai->m_hObject, &to);
        g_pLTServer->SetVelocity(ai->m_hObject, &v);
        SetWallPlain(b.name, ai->m_hObject, now);
        ++g_wallGuards;
        if (g_cfg.debug)
            Log("WALLGUARD %s %s at %.0f %.0f %.0f back to %.0f %.0f %.0f state %d v %.0f %.0f %.0f%s", b.name.c_str(), ClassName(b), p.x, p.y, p.z, to.x, to.y, to.z, cms, v.x, v.y, v.z, in.Mag() < 0.5f ? " shoved" : "");
        w.p = to;
    }
    else
        w.p = p;
    w.at = now;
    w.glide = glide;
    w.wall = wall;
}

void AirWatch(Bot& b, CAI* ai, LTFLOAT now)
{
    WallGuard(b, ai, now);
    WallLook(b, ai, now);
    CharacterMovement* m = ai->GetMovement();
    const int cms = (int)m->GetMovementState();
    AirTrack& a = g_air[b.name];
    LTVector p, v;
    g_pLTServer->GetObjectPos(ai->m_hObject, &p);
    g_pLTServer->GetVelocity(ai->m_hObject, &v);
    if (a.lastAt == 0.0f && g_air.size() > 100)
        for (std::map<std::string, AirTrack>::iterator it = g_air.begin(); it != g_air.end();)
            if (it->first != b.name && fabsf((float)(now - it->second.lastAt)) > 60.0f)
            {
                ForgetBodies(&it->first);
                it = g_air.erase(it);
            }
            else
                ++it;
    a.lastAt = now;
    a.lastPos = p;
    // The AI's pounce flight (a fixed arc, CharacterMovementState_Pouncing) sets the speed that brings the body to its place on
    // the arc in one frame: held up on the way (a wall, a ledge) it caught up with 5000 units/s and more, and kept that
    // speed when the pounce ended (part of glidestop). No faster than the species pounces.
    // And at the arc's end the AI's flight stopped by design ("flies a fixed arc to its predicted point and stops there"), but
    // that speed carried it on: no faster than it runs from there. (A player's flight, BotMgr_PounceFlight, goes on.)
    if (cms == CMS_POUNCING)
    {
        a.pouncedAt = now;
        a.arc = !b.flightPlayer;
    }
    else if (a.arc)
    {
        a.arc = false;
        const float run = m->GetMaxSpeed(CMS_RUNNING), s = sqrtf(v.x * v.x + v.z * v.z);
        if (g_cfg.glideStop && now - a.pouncedAt < 0.3f && s > run && run > 1.0f)
        {
            v.x *= run / s;
            v.z *= run / s;
            v.y = Min(v.y, 0.0f);     // (as PounceMissSafe foresees it)
            g_pLTServer->SetVelocity(ai->m_hObject, &v);
            ++g_glideStops;
        }
    }
    const float ps = m->GetCharacterButes()->m_fBasePounceSpeed * 1.15f;
    if (g_cfg.glideStop && now - a.pouncedAt < 0.3f && ps > 100.0f && v.MagSqr() > ps * ps)
    {
        v *= ps / v.Mag();
        g_pLTServer->SetVelocity(ai->m_hObject, &v);
        ++g_glideStops;
    }
    float normalY = 1.0f;
    const bool off = cms == CMS_WALLWALKING ? !WallUnder(ai, p) : cms != CMS_CLIMBING && cms != CMS_SWIMMING && !OnFloor(ai->m_hObject, &normalY);
    if (g_cfg.voidTrace > 3 && b.species == BOT_ALIEN && now >= a.wallLogAt && (cms == CMS_WALLWALKING || ActCode(ai) == 'W'))
    {
        a.wallLogAt = now + 0.1f;
        const AIAction* act = ai->GetCurrentAction();
        const LTVector up = ai->GetUp();
        const CAIStrategyMove* mv = ai->GetMovePtr();
        const LTVector d = mv ? mv->BotGetDest() : p;
        Log("WALL %s %s cms %d at %.0f %.0f %.0f v %.0f %.0f %.0f top %.0f up %.1f %.1f %.1f off %d dest %.0f %.0f %.0f", b.name.c_str(), act ? typeid(*act).name() + 14 : "-", cms,
            p.x, p.y, p.z, v.x, v.y, v.z, m->GetMaxSpeed(CMS_WALLWALKING), up.x, up.y, up.z, off ? 1 : 0, d.x, d.y, d.z);
    }
    WallSpeedUpkeep(ai, cms, v);
    AirAccelUpkeep(b, ai, off, cms, v);
    // still a fall while it only brushes a steep slope on its way down
    if (off)
        a.touchAt = 0.0f;
    else if (a.touchAt == 0.0f)
        a.touchAt = now;
    const bool slope = !off && a.air && normalY < kFloorUp && v.y < -200.0f;
    // A landing: the falling state sets the floor's friction to none and the AI leaves that state at its next update only:
    // the body slid on at its flight's speed for 0.1 s or more (dm-pyramid: 80 units, over the platform's edge). A
    // player's client is out of it in the next frame (part of edgebrake). Only where that slide leaves the floor: elsewhere
    // the friction without the run's push of the next state would stop the body at every landing.
    const float vs = sqrtf(v.x * v.x + v.z * v.z);
    const float slide = vs * 0.25f;
    if (g_cfg.edgeBrake && !off && !slope && cms >= CMS_PRE_FALLING && cms <= CMS_RUN_LAND && cms != CMS_POUNCE_FALL && vs > 20.0f &&
        !FloorUnder(ai, p + LTVector(v.x / vs * slide, 0.0f, v.z / vs * slide)))
    {
        g_pLTServer->Physics()->SetFrictionCoefficient(ai->m_hObject, 12.5f);   // CHARACTERMOVEMENT_STANDARD_FRICTION
        a.friction = true;
        g_landFriction += a.air ? 1 : 0;
    }
    else if (a.friction)
    {
        a.friction = false;
        if (off && cms >= CMS_PRE_FALLING && cms <= CMS_WWALK_LAND)
            g_pLTServer->Physics()->SetFrictionCoefficient(ai->m_hObject, 0.0f);   // off again (a bump)
    }
    if (off || slope)
        AirSteer(b, ai, now, a, cms, p, v);
    a.flatV = off || slope ? LTVector(v.x, 0.0f, v.z) : LTVector(0.0f, 0.0f, 0.0f);
    if (slope)
        return;
    if (!off)
    {
        EdgeBrake(b, ai, now, a, cms, p, v);
        if (a.air && g_cfg.voidTrace > 1 && a.floorPos.y - p.y > 100.0f)
            Log("AIRLAND %s fell %.0f in %.2f s, %.0f along: %s (from %.0f %.0f %.0f to %.0f %.0f %.0f)", b.name.c_str(), a.floorPos.y - p.y,
                (float)(now - a.offAt), avp2bots::DistXZ(Vec3(p.x, 0.0f, p.z), Vec3(a.floorPos.x, 0.0f, a.floorPos.z)), a.cause.c_str(),
                a.floorPos.x, a.floorPos.y, a.floorPos.z, p.x, p.y, p.z);
        if (g_cfg.voidTrace > 2)
        {
            LTVector acc;
            g_pLTServer->Physics()->GetAcceleration(ai->m_hObject, &acc);
            const CAIStrategyMove* mv = ai->GetMovePtr();
            const AirSample s = {now, p, v, mv ? mv->BotGetDest() : LTVector(0.0f, 0.0f, 0.0f), cms, ActCode(ai), acc.Mag()};
            if (a.pre.size() >= 10)
                a.pre.erase(a.pre.begin());
            a.pre.push_back(s);
        }
        a.air = false;
        a.floorPos = p;
        a.floorVel = v;
        a.floorCms = cms;
        return;
    }
    if (!a.air)
    {
        a.air = true;
        a.killed = false;
        a.steered = a.hold = false;
        a.offAt = a.sampleAt = now;
        a.track = a.pre;
        a.pre.clear();
        for (size_t i = 0; i < a.track.size(); ++i)
            a.track[i].t -= now;
        a.cause = OffCause(b, ai, now, a);
    }
    if (g_cfg.voidTrace && now >= a.sampleAt && a.track.size() < 60)
    {
        a.sampleAt = g_cfg.voidTrace > 2 && now - a.offAt < 0.3f ? now : now + kAirStep;
        LTVector acc;
        g_pLTServer->Physics()->GetAcceleration(ai->m_hObject, &acc);
        const CAIStrategyMove* mv = ai->GetMovePtr();
        const AirSample s = {now - a.offAt, p, v, mv ? mv->BotGetDest() : LTVector(0.0f, 0.0f, 0.0f), cms, ActCode(ai), sqrtf(acc.x * acc.x + acc.z * acc.z)};
        a.track.push_back(s);
    }
}

// The bot is dead (the DEATH line is written).
void VoidDeath(Bot& b, LTFLOAT now, HOBJECT killer)
{
    std::map<std::string, AirTrack>::iterator it = g_air.find(b.name);
    ForgetBodies(&b.name);
    if (it == g_air.end())
        return;
    AirTrack a = it->second;
    g_air.erase(it);
    if (!a.air)
        return;
    const LTVector p = a.lastPos;
    if (a.floorPos.y - p.y < kVoidFall)
        return;
    ++g_voidCauses[a.cause.substr(0, a.cause.find(' '))];
    Log("VOIDDEATH %s killer=%s off %.0f %.0f %.0f (speed %.0f, state %d) fell %.0f in %.1f s: %s", b.name.c_str(),
        ObjectLabel(killer).c_str(), a.floorPos.x, a.floorPos.y, a.floorPos.z,
        sqrtf(a.floorVel.x * a.floorVel.x + a.floorVel.z * a.floorVel.z), a.floorCms, a.floorPos.y - p.y, (float)(now - a.offAt), a.cause.c_str());
    std::string line;
    char t[200];
    if (a.seenAt > a.offAt - 0.01f)
        Log("AIRSEEN %s at %.2f s: %s in %.2f s at %.0f %.0f %.0f, %.0f from a waypoint", b.name.c_str(), (float)(a.seenAt - a.offAt),
            a.seen.safe ? "safe" : a.seen.lands ? "lands" : "no landing", (float)a.seen.t, a.seen.at.x, a.seen.at.y, a.seen.at.z, a.seen.node);
    for (size_t i = 0; i < a.track.size() && i < 34; ++i)
    {
        const AirSample& s = a.track[i];
        sprintf(t, " [%.2f %c%d %.0f %.0f %.0f v %.0f %.0f %.0f a %.0f > %.0f %.0f %.0f]", (float)s.t, s.act, s.cms, s.pos.x, s.pos.y, s.pos.z, s.vel.x, s.vel.y,
            s.vel.z, s.acc, s.dest.x, s.dest.y, s.dest.z);
        line += t;
        if (line.size() > 700 || i + 1 == a.track.size() || i == 33)
        {
            Log("AIR %s%s", b.name.c_str(), line.c_str());
            line.clear();
        }
    }
}
} // namespace

// bots.cfg glidehold: the glide from a ledge onto a wall (AIActionWWJumpTo) began on foot, without the wall-walk key: at its end
// the body was on the wall for a moment and let go of it in the same update (CharacterMovementState_WallWalking without
// CM_FLAG_WALLWALK): it stood up, fell to the floor below and climbed all the way again (UMP3 dm_loki_station, 400 to 800 units).
// Glides from wall to wall held on, and so does the AI's own correction (UpdateWWCorrection presses the key).
bool BotMgr_GlideHold(CAI* pAI)
{
    return g_cfg.glideHold && pAI && !g_bots.empty() && FindBot(pAI->m_hObject) != 0;
}

// the body took the wall walker's size at the glide's end, solid again and next to the wall: the engine made the room it had not got
// by moving it 42 to 48 aside, into the middle of the shaft (Runners; the others where a corner was in the way). It is taken in
// flight, when the body goes through the world.
bool BotMgr_GlideDims(HOBJECT hObj)
{
    return g_cfg.glideHold && !g_bots.empty() && FindBot(hObj) != 0;
}

// bots.cfg lowjump: a Predalien player gets onto a step of 32 under a beam 128 over the floor by a jump with the crouch key down
// (CharacterMovementState_Jump takes the crouched size in the air) or crawling over it. The bot's way: crouched to the ledge's
// foot, a jump in the crouched size (bots.cfg jumparc flies its arc), crouched where it lands. Here: the size at the start, when
// it came to the place still standing (near enough to it already), and the key.
bool BotMgr_LowJump(CAI* pAI, LTVector& vDest, bool bStart)
{
    if (!g_cfg.lowJump || !BotMgr_CrawlStep(pAI, vDest) || !BotMgr_CanWallWalk(pAI))
        return false;
    const uint8 size = g_cfg.lowDuck ? CM_DIMS_CROUCHED : CM_DIMS_WALLWALK;
    if (bStart)
    {
        CharacterMovement* const m = pAI->GetMovement();
        const float was = pAI->GetDims().y, low = m->GetDimsSetting(size).y;
        if (was > low + 8.0f)
        {
            const LTVector p = m->GetPos() - LTVector(0.0f, was - low, 0.0f);   // (as CharacterMovementState_Pre_Crawling)
            m->SetObjectDims(size);
            m->SetPos(p);
            vDest.y -= was - low;
        }
        ++g_lowJumps;
        if (g_cfg.debug)
            Log("LOWJUMP %s at %.0f %.0f %.0f (half %.0f, crouched %.0f) to %.0f %.0f %.0f", ObjectLabel(pAI->m_hObject).c_str(), pAI->GetPosition().x,
                pAI->GetPosition().y, pAI->GetPosition().z, was, low, vDest.x, vDest.y, vDest.z);
    }
    if (g_cfg.lowDuck)
        pAI->Crouch();
    else
        pAI->WallWalk();
    return true;
}

// bots.cfg floorsnap: CharacterMovement::SetObjectDims puts an AI that stood on something at its last update on the floor straight
// below, however far (MoveObjectToFloor; not a player): right after a glide off a ledge, or on a wall, that was the shaft's foot
// 780 to 1700 units down, in one frame (UMP3 dm_loki_station). A bot on a wall or in the air keeps its place.
bool BotMgr_FloorSnap(HOBJECT hObj, float fOldHalf)
{
    Bot* const b = g_cfg.floorSnap && !g_bots.empty() ? FindBot(hObj) : 0;
    CAI* const ai = b ? BotAI(*b) : LTNULL;
    if (!ai)
        return true;
    LTVector p, n;
    g_pLTServer->GetObjectPos(hObj, &p);
    IntersectQuery q;
    IntersectInfo info;
    q.m_From = p;
    q.m_To = p - LTVector(0.0f, fOldHalf + 40.0f, 0.0f);
    q.m_Flags = IGNORE_NONSOLID | INTERSECT_OBJECTS;
    if (ai->GetMovement()->GetMovementState() != CMS_SPECIAL && ai->GetUp().y > 0.7f && g_pLTServer->IntersectSegment(&q, &info))
        return true;
    ++g_floorSnaps;
    return false;
}

bool BotMgr_WallPlain(HOBJECT hObj)
{
    const Bot* const b = g_cfg.wallTurn && !g_bots.empty() ? FindBot(hObj) : 0;
    return b && WallPlain(b->name, g_pLTServer->GetTime());
}

bool BotMgr_WallHeld(HOBJECT hObj)
{
    const Bot* const b = g_cfg.wallHold && !g_bots.empty() ? FindBot(hObj) : 0;
    if (!b)
        return false;
    const std::map<std::string, LTFLOAT>::const_iterator s = g_wallSeen.find(b->name);
    const float gone = s != g_wallSeen.end() ? (float)(g_pLTServer->GetTime() - s->second) : 1.0f;
    const bool held = gone >= 0.0f && gone < 0.2f;
    g_wallHolds += held;
    return held;
}

bool BotMgr_GlideStop(HOBJECT hObj)
{
    if (g_cfg.wallGuard && !g_bots.empty())
        if (Bot* gb = FindBot(hObj))
        {
            WallSide& w = g_wallSide[gb->name];
            g_pLTServer->GetObjectPos(hObj, &w.p);
            w.at = g_pLTServer->GetTime();
            w.glide = false;
        }
    if (!g_cfg.glideStop || g_bots.empty() || !FindBot(hObj))
        return false;
    ++g_glideStops;
    return true;
}
