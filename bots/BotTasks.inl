// Evac objectives of several steps (bots.cfg evactask; 'task' lines of the .nav): on some maps the way to the evac zone
// opens with a panel to hack, locks to cut with the blowtorch, a number code, a trigger... The defender bots do what a team
// of players does there, with the same means: they fetch the hacking device or the blowtorch where it lies (any human can
// take them in multiplayer: CCharacter::HandlePickup), walk to the lock, face it, and work on it from a player's reach for
// the lock's own HackTime / CutTime (4 hits a second); they lose the item when they die. Nothing opens by itself.
// Included by BotMgr.cpp (it uses its internals), after BotPickupAccess.
namespace {

enum TaskKind { TASK_PRESS, TASK_HACK, TASK_CUT, TASK_BOX, TASK_TOUCH, TASK_PAD, TASK_CODE };
const char* const kTaskNames[] = {"press", "hack", "cut", "box", "touch", "pad", "code"};
enum { ITEM_HACK = 1, ITEM_TORCH = 2 };
const float kToolReach = 100.0f;  // Range of Blowtorch and MarineHackingDevice (weapon attributes)
const LTFLOAT kToolBeat = 0.25f;  // HACK_/TORCH_HITS_PER_SECOND: 4
const int kAtItem = 1000;         // Bot::taskAt: at a pickup, not at a step
const float kReadFrom = 500.0f;   // a code on a pad is read from this far (my estimate)
const LTFLOAT kCodeLife = 58.0f;  // evac_jungle_password: the code is good for 60 s

struct TaskPart
{
    LTVector mn, mx;           // where to work on it (a brush may have several parts, far from each other)
    std::vector<int> spots;    // waypoints it can be worked from, best first
    bool looked;
};
struct TaskInfo
{
    TaskKind kind;
    char how;                  // what shows that it is done: 'o' until is open, 'u' unlocked, 's' shown; '-' the object itself
    LTSmartLink hObj, hUntil;
    std::vector<TaskPart> parts;
    LTFLOAT next;              // time of the next press
    LTFLOAT began;             // work on it began
    LTSmartLink hWorker;
};
struct TaskGoal { LTSmartLink hDoor; uint32 state; };
struct TaskItemInfo { LTSmartLink hPickup; int item; bool shown; };
struct TaskWheel { LTSmartLink hButton; std::vector<LTSmartLink> shown, dial; LTFLOAT next; };
std::vector<TaskInfo> g_tasks;
std::vector<TaskGoal> g_taskGoals;
std::vector<TaskItemInfo> g_taskItems;
std::vector<TaskWheel> g_wheels;
LTFLOAT g_padAt = -1000.0f;   // when a bot last pressed the pad that shows a code
std::vector<int> g_padBefore; // what the pad showed just before (evac_jungle_password's shows 1111 while no code is good)
int g_taskShown = -2;         // for the log

HOBJECT ObjectNamed(const std::string& name)
{
    if (name.empty())
        return LTNULL;
    ObjArray<HOBJECT, 4> found;
    g_pLTServer->FindNamedObjects(const_cast<char*>(name.c_str()), found);
    return found.NumObjects() ? found.GetObject(0) : LTNULL;
}

bool Shown(HOBJECT h)
{
    return h && (g_pLTServer->GetObjectFlags(h) & FLAG_VISIBLE);
}

int ShownIndex(std::vector<LTSmartLink>& v)
{
    int at = -1;
    for (size_t i = 0; i < v.size(); ++i)
        if (Shown(v[i].GetHOBJECT()))
        {
            if (at >= 0)
                return -1;
            at = (int)i;
        }
    return at;
}

int ItemInMessage(const char* msg)
{
    const std::string w = WeaponInMessage(msg);
    return !_stricmp(w.c_str(), "MarineHackingDevice_MP") ? ITEM_HACK : !_stricmp(w.c_str(), "Blowtorch_MP") ? ITEM_TORCH : 0;
}

int TaskItem(const TaskInfo& t)
{
    return t.kind == TASK_HACK ? ITEM_HACK : t.kind == TASK_CUT ? ITEM_TORCH : 0;
}

void FindTasks()
{
    g_tasks.clear();
    g_taskGoals.clear();
    g_taskItems.clear();
    g_wheels.clear();
    g_padAt = -1000.0f;
    g_taskShown = -2;
    if (!EvacMode() || !g_cfg.evacTask || g_nav.Tasks().empty())
        return;
    const std::vector<BotNav::Task>& tasks = g_nav.Tasks();
    int missing = 0;
    for (size_t i = 0; i < tasks.size(); ++i)
    {
        TaskInfo t;
        int kind = -1;
        for (int k = 0; k < (int)(sizeof(kTaskNames) / sizeof(kTaskNames[0])); ++k)
            if (tasks[i].kind == kTaskNames[k])
                kind = k;
        HOBJECT h = ObjectNamed(tasks[i].object), u = ObjectNamed(tasks[i].until);
        if (kind < 0 || !h || (tasks[i].how != '-' && !u))
        {
            Log("TASK %s %s: not on this map", tasks[i].kind.c_str(), tasks[i].object.c_str());
            ++missing;
            continue;
        }
        t.kind = (TaskKind)kind;
        t.how = tasks[i].how;
        t.hObj = LTSmartLink(h);
        if (u)
            t.hUntil = LTSmartLink(u);
        t.next = t.began = 0.0f;
        for (size_t k = 0; k + 1 < tasks[i].boxes.size(); k += 2)
        {
            const Vec3 &a = tasks[i].boxes[k], &c = tasks[i].boxes[k + 1];
            TaskPart part;
            part.mn = LTVector(a.x, a.y, a.z);
            part.mx = LTVector(c.x, c.y, c.z);
            part.looked = false;
            t.parts.push_back(part);
        }
        if (t.parts.empty())
        {
            LTVector c, d;
            g_pLTServer->GetObjectPos(h, &c);
            g_pLTServer->GetObjectDims(h, &d);
            TaskPart part;
            part.mn = c - d;
            part.mx = c + d;
            part.looked = false;
            t.parts.push_back(part);
        }
        g_tasks.push_back(t);
    }
    for (size_t i = 0; i < g_nav.TaskGoals().size(); ++i)
    {
        TaskGoal g;
        HOBJECT h = ObjectNamed(g_nav.TaskGoals()[i]);
        if (!h || !dynamic_cast<Door*>(g_pLTServer->HandleToObject(h)))
            continue;
        g.hDoor = LTSmartLink(h);
        g.state = DOORSTATE_CLOSED;
        g_taskGoals.push_back(g);
    }
    for (size_t i = 0; i < g_nav.Wheels().size(); ++i)
    {
        const BotNav::Wheel& w = g_nav.Wheels()[i];
        TaskWheel v;
        v.next = 0.0f;
        HOBJECT h = ObjectNamed(w.button);
        if (h)
            v.hButton = LTSmartLink(h);
        for (size_t k = 0; k < w.shown.size(); ++k)
            v.shown.push_back(LTSmartLink(ObjectNamed(w.shown[k])));
        for (size_t k = 0; k < w.dial.size(); ++k)
            v.dial.push_back(LTSmartLink(ObjectNamed(w.dial[k])));
        g_wheels.push_back(v);
    }
    // a step or the door missing: the chain leads nowhere
    if (missing || g_taskGoals.empty())
    {
        Log("TASKS off: %d steps missing, %d doors", missing, (int)g_taskGoals.size());
        g_tasks.clear();
        return;
    }
    for (int pass = 0; pass < 2; ++pass)
    {
        HOBJECT h = LTNULL;
        while ((h = pass == 0 ? g_pLTServer->GetNextObject(h) : g_pLTServer->GetNextInactiveObject(h)) != LTNULL)
            if (PickupObject* pick = dynamic_cast<PickupObject*>(g_pLTServer->HandleToObject(h)))
                if (const int item = ItemInMessage(BotPickupAccess::Message(pick)))
                {
                    TaskItemInfo v;
                    v.hPickup = LTSmartLink(h);
                    v.item = item;
                    v.shown = true;
                    g_taskItems.push_back(v);
                    LTVector c, d;
                    g_pLTServer->GetObjectPos(h, &c);
                    g_pLTServer->GetObjectDims(h, &d);
                    Log("TASKITEM %s at %.0f %.0f %.0f (half size %.0f %.0f %.0f)", item == ITEM_HACK ? "hacking device" : "blowtorch",
                        c.x, c.y, c.z, d.x, d.y, d.z);
                }
    }
    Log("TASKS %d steps, %d doors, %d items, %d code wheels", (int)g_tasks.size(), (int)g_taskGoals.size(),
        (int)g_taskItems.size(), (int)g_wheels.size());
}

// the door the steps are for has left its closed place
bool TaskGoalOpen()
{
    for (size_t i = 0; i < g_taskGoals.size(); ++i)
    {
        Door* door = DoorAt(g_taskGoals[i].hDoor);
        if (!door || door->GetState() != DOORSTATE_CLOSED)
            return true;
    }
    return g_taskGoals.empty();
}

bool KnowsCode(const Bot& b)
{
    return b.alive && g_pLTServer->GetTime() < b.taskCodeUntil && b.taskCode.size() == g_wheels.size() && !g_wheels.empty();
}

bool TaskDone(TaskInfo& t)
{
    HOBJECT h = t.hObj.GetHOBJECT();
    if (!h)
        return true;   // cut off, broken, removed
    if (t.kind == TASK_CUT)
    {
        TorchableLock* lock = dynamic_cast<TorchableLock*>(g_pLTServer->HandleToObject(h));
        LTFLOAT ratio = 0.0f;
        return !lock || lock->GetMode(ratio) != BOLT;
    }
    if (t.kind == TASK_HACK)
        return BotPickupAccess::HackLeft(h) == 0;
    if (t.kind == TASK_PAD)
    {
        for (size_t i = 0; i < g_bots.size(); ++i)
            if (EvacRole(g_bots[i]) == 0 && KnowsCode(g_bots[i]))
                return true;
        return false;
    }
    HOBJECT u = t.hUntil.GetHOBJECT();
    if (!u)
        return t.how != '-';
    if (t.how == 's')
        return Shown(u);
    if (t.how == 'u')
        return !BotPickupAccess::Locked(u);
    Door* door = dynamic_cast<Door*>(g_pLTServer->HandleToObject(u));
    return t.how == 'o' && door && door->GetState() != DOORSTATE_CLOSED;
}

// the step to do now, -1 = none (the way is open, or nothing to do on this map)
int TaskNow()
{
    if (g_tasks.empty() || TaskGoalOpen())
        return -1;
    for (size_t i = 0; i < g_tasks.size(); ++i)
        if (!TaskDone(g_tasks[i]))
            return (int)i;
    return -1;
}

struct TaskRay { HOBJECT hWant; bool use; };

LTBOOL TaskRayFilter(HOBJECT hObj, void* pData)
{
    const TaskRay* r = (const TaskRay*)pData;
    if (!hObj)
        return LTFALSE;
    if (hObj == r->hWant || g_pLTServer->Physics()->IsWorldObject(hObj) == LT_YES)
        return LTTRUE;
    // bodies in the way move on; what lies on the floor is not what the bot aims at
    LPBASECLASS o = g_pLTServer->HandleToObject(hObj);
    if (dynamic_cast<CCharacter*>(o) || dynamic_cast<CCharacterHitBox*>(o) || dynamic_cast<PickupObject*>(o))
        return LTFALSE;
    // the Use key passes through what is neither solid nor usable (ActivateFilterFn, PlayerObj.cpp)
    return !r->use || GetActivateType(hObj) != AT_NOT_ACTIVATABLE || (g_pLTServer->GetObjectFlags(hObj) & FLAG_SOLID) ? LTTRUE : LTFALSE;
}

// how far a player of its class gets with the Use key, from the eyes (CPlayerObj::Activate: 166 for a Marine)
float UseReach(CAI* ai)
{
    const LTVector d = ai->GetDims();
    return (d.x + d.z) * 0.5f + g_pCharacterButeMgr->GetActivateDistance(ai->GetCharacter());
}

// looking from there straight at a point, within reach: is this object what the Use key (or the tool's ray) meets
bool AimedAt(const LTVector& eye, const LTVector& at, HOBJECT hWant, float reach, bool use)
{
    LTVector dir = at - eye;
    const float d = dir.Mag();
    if (d < 1.0f)
        return true;
    dir *= 1.0f / d;
    TaskRay r = {hWant, use};
    IntersectQuery q;
    IntersectInfo info;
    q.m_From = eye;
    q.m_To = eye + dir * reach;
    q.m_Flags = INTERSECT_HPOLY | INTERSECT_OBJECTS;
    q.m_FilterFn = TaskRayFilter;
    q.m_pUserData = &r;
    if (g_pLTServer->IntersectSegment(&q, &info))
        return info.m_hObject == hWant;
    return use && d <= reach;   // (a thin model the ray slips past: nothing else is in front of it)
}

LTVector ClampTo(const LTVector& p, const LTVector& mn, const LTVector& mx)
{
    return LTVector(Clamp(p.x, mn.x, mx.x), Clamp(p.y, mn.y, mx.y), Clamp(p.z, mn.z, mx.z));
}

// can someone whose eyes are there work on this part: in reach, and nothing in between
bool TaskReachFrom(CAI* ai, TaskInfo& t, const TaskPart& part, const LTVector& eye, float slack)
{
    const bool tool = t.kind == TASK_HACK || t.kind == TASK_CUT;
    const float reach = (tool ? kToolReach : UseReach(ai)) - slack;
    return (ClampTo(eye, part.mn, part.mx) - eye).Mag() <= reach &&
           AimedAt(eye, (part.mn + part.mx) * 0.5f, t.hObj.GetHOBJECT(), reach, !tool);
}

const TaskPart* TaskReach(CAI* ai, TaskInfo& t)
{
    for (size_t k = 0; k < t.parts.size(); ++k)
        if (t.kind == TASK_TOUCH)
        {
            const LTVector p = ai->GetPosition();
            if ((ClampTo(p, t.parts[k].mn, t.parts[k].mx) - p).Mag() < 8.0f)
                return &t.parts[k];
        }
        else if (TaskReachFrom(ai, t, t.parts[k], ai->GetEyePosition(), 0.0f))
            return &t.parts[k];
    return LTNULL;
}

void TaskSpots(TaskInfo& t, TaskPart& part, CAI* ai)
{
    if (part.looked)
        return;
    part.looked = true;
    const LTVector dims = ai->GetDims();
    const float up = dims.y + (ai->GetEyePosition().y - ai->GetPosition().y);
    const LTVector mid = (part.mn + part.mx) * 0.5f;
    std::vector<std::pair<float, int> > good, beside;
    for (int i = 0; i < g_nav.NodeCount(); ++i)
    {
        if (g_nav.IsSwim(i) || g_nav.Node(i).lift >= 0)
            continue;
        const Vec3& n = g_nav.Node(i).pos;
        if (n.x < part.mn.x - 130.0f || n.x > part.mx.x + 130.0f || n.z < part.mn.z - 130.0f || n.z > part.mx.z + 130.0f ||
            n.y < part.mn.y - 240.0f || n.y > part.mx.y + 60.0f)
            continue;
        if (t.kind == TASK_TOUCH)
        {
            const LTVector c(n.x, n.y + dims.y, n.z);
            good.push_back(std::make_pair((ClampTo(c, part.mn, part.mx) - c).Mag() * 10.0f + (c - mid).Mag(), i));
            continue;
        }
        const LTVector eye(n.x, n.y + up, n.z);
        const float d = (ClampTo(eye, part.mn, part.mx) - eye).Mag();
        if (TaskReachFrom(ai, t, part, eye, 8.0f))   // 8: it stops a little beside the waypoint
            good.push_back(std::make_pair(d, i));
        else if (d < 160.0f)
            beside.push_back(std::make_pair(d, i));
    }
    // none in sight: beside the nearest ones, a step further may do
    std::vector<std::pair<float, int> >& v = good.empty() ? beside : good;
    std::sort(v.begin(), v.end());
    for (size_t i = 0; i < v.size() && i < 8; ++i)
        part.spots.push_back(v[i].second);
    Log("TASKSPOT %s %s at %.0f %.0f %.0f: %d waypoints to work from, %d near it", kTaskNames[t.kind],
        ObjectLabel(t.hObj.GetHOBJECT()).c_str(), mid.x, mid.y, mid.z, (int)good.size(), (int)beside.size());
}

// the length of a bot's way to a waypoint, < 0 = none
float WayLength(CAI* ai, int to)
{
    const LTVector p = ai->GetPosition();
    const int from = g_nav.Nearest(Vec3(p.x, p.y - ai->GetDims().y, p.z));
    if (from < 0 || to < 0)
        return -1.0f;
    if (from == to)
        return 0.0f;
    std::vector<Vec3> pts;
    const bool alien = IsAlien(ai);
    if (!g_nav.FindPath(from, to, &pts, 0, 0, g_cfg.ladders && !alien ? 1 : 0, 0, alien && BotMgr_CanWallWalk(ai)))
        return -1.0f;
    float d = 0.0f;
    Vec3 a = g_nav.Node(from).pos;
    for (size_t i = 0; i < pts.size(); ++i)
    {
        d += avp2bots::Dist(a, pts[i]);
        a = pts[i];
    }
    return d;
}

int TaskSpotFor(TaskInfo& t, Bot& b, CAI* ai)
{
    int best = -1;
    float bestD = 1e9f;
    for (size_t k = 0; k < t.parts.size(); ++k)
    {
        TaskSpots(t, t.parts[k], ai);
        const std::vector<int>& s = t.parts[k].spots;
        for (size_t n = 0; n < s.size(); ++n)
        {
            const int at = s[(n + b.taskTry) % s.size()];
            const float d = WayLength(ai, at);
            if (d < 0.0f)
                continue;
            if (d < bestD)
            {
                bestD = d;
                best = at;
            }
            break;   // the part's first spot with a way to it
        }
    }
    return best;
}

bool TaskAble(const Bot& b, const TaskInfo& t)
{
    const int item = TaskItem(t);
    if (item)
        return (b.taskItems & item) != 0;
    if (t.kind == TASK_BOX)
        return HumanBot(b.species);
    if (t.kind == TASK_CODE)
        return KnowsCode(b);
    return true;
}

// the defender bot that does the step: the nearest that can, kept unless another is much nearer
Bot* TaskWorker(TaskInfo& t)
{
    LTVector at;
    g_pLTServer->GetObjectPos(t.hObj.GetHOBJECT(), &at);
    if (t.parts.size() == 1)
        at = (t.parts[0].mn + t.parts[0].mx) * 0.5f;
    Bot* best = 0;
    float bestD = 1e9f;
    for (size_t i = 0; i < g_bots.size(); ++i)
    {
        Bot& o = g_bots[i];
        CAI* ai = o.alive ? BotAI(o) : LTNULL;
        if (!ai || ai->IsDead() || EvacRole(o) != 0 || !TaskAble(o, t))
            continue;
        float d = 1e9f;
        for (size_t k = 0; k < t.parts.size(); ++k)
            d = std::min(d, ((t.parts[k].mn + t.parts[k].mx) * 0.5f - ai->GetPosition()).Mag());
        if (t.hWorker.GetHOBJECT() == ai->m_hObject)
            d *= 0.6f;
        if (d < bestD)
        {
            bestD = d;
            best = &o;
        }
    }
    if (best && t.hWorker.GetHOBJECT() != best->hObj.GetHOBJECT())
        t.hWorker = LTSmartLink(best->hObj.GetHOBJECT());
    return best;
}

// where a bot goes for the item, false = it can get to none; bSpare = a mate has one: only one that lies there, close by
const float kSpareItem = 1500.0f;

bool TaskItemDest(Bot& b, CAI* ai, int item, bool bSpare, LTVector* pDest, LTFLOAT* pHoldUntil)
{
    const LTVector p = ai->GetPosition(), eye = ai->GetEyePosition(), dims = ai->GetDims();
    const LTFLOAT now = g_pLTServer->GetTime();
    const float up = dims.y + (eye.y - p.y), reach = UseReach(ai);
    int best = -1, from = -1;
    float bestD = 1e9f;
    for (size_t i = 0; i < g_taskItems.size(); ++i)
    {
        HOBJECT h = g_taskItems[i].hPickup.GetHOBJECT();
        if (!h || g_taskItems[i].item != item || (bSpare && !Shown(h)))
            continue;
        LTVector c;
        g_pLTServer->GetObjectPos(h, &c);
        // in reach: face it and take it (Use does: PickupObject, CanActivate); walking over it does as well
        if (Shown(h) && AimedAt(eye, c, h, reach, true))
        {
            b.taskAt = kAtItem + (int)i;
            b.taskUntil = now + 1.5f;
            b.taskHit = now + 0.3f;
            *pHoldUntil = now + 1.0f;
            return true;
        }
        std::vector<int> nodes;
        g_nav.NearestList(Vec3(c.x, c.y, c.z), 24, &nodes);
        std::vector<std::pair<float, int> > good;
        for (size_t k = 0; k < nodes.size(); ++k)
        {
            const Vec3& n = g_nav.Node(nodes[k]).pos;
            const LTVector e(n.x, n.y + up, n.z);
            if ((c - e).Mag() < reach - 8.0f && AimedAt(e, c, h, reach - 8.0f, true))
                good.push_back(std::make_pair((c - e).Mag(), nodes[k]));
        }
        std::sort(good.begin(), good.end());
        for (size_t k = 0; k < good.size() && k < 4; ++k)
        {
            float d = WayLength(ai, good[k].second);
            if (d < 0.0f)
                continue;
            if (!Shown(h))
                d += 3000.0f;   // just taken: back in 20 s
            if (d < bestD && (!bSpare || d < kSpareItem))
            {
                bestD = d;
                best = good[k].second;
                from = (int)i;
            }
            break;
        }
    }
    if (best < 0)
        return false;
    *pDest = EvacNodePos(best, dims);
    if ((*pDest - p).Mag() < 48.0f)
        *pHoldUntil = now + 1.0f;   // it is not back yet
    if (g_cfg.debug)
        Log("TASKDEST %s -> %s %d, %.0f to go", b.name.c_str(), item == ITEM_HACK ? "hacking device" : "blowtorch", from, bestD);
    return true;
}

// the defenders' next move while the way to the zone is shut (EvacDest)
bool EvacTaskDest(Bot& b, CAI* ai, LTVector* pDest, LTFLOAT* pHoldUntil)
{
    const int i = TaskNow();
    if (i < 0)
        return false;
    TaskInfo& t = g_tasks[i];
    HOBJECT h = t.hObj.GetHOBJECT();
    const LTFLOAT now = g_pLTServer->GetTime();
    const LTVector p = ai->GetPosition(), dims = ai->GetDims();
    const int item = TaskItem(t);
    Bot* worker = TaskWorker(t);
    if (worker == &b)
    {
        if (TaskReach(ai, t) && Shown(h))
        {
            if (b.taskAt != i || now > b.taskUntil + 1.0f)
                b.taskHit = now + (item ? 1.0f : 0.3f);   // a player takes the tool in hand first (my estimate)
            b.taskAt = i;
            b.taskUntil = now + 1.5f;
            b.taskTry = 0;
            *pHoldUntil = now + 1.0f;
            return true;
        }
        const int k = TaskSpotFor(t, b, ai);
        if (k >= 0)
        {
            *pDest = EvacNodePos(k, dims);
            if ((*pDest - p).Mag() < 32.0f)   // there, and it is out of reach: the next spot
            {
                ++b.taskTry;
                *pHoldUntil = now + 0.5f;
            }
            if (g_cfg.debug)
                Log("TASKDEST %s -> %s %s (%.0f away)", b.name.c_str(), kTaskNames[t.kind], ObjectLabel(h).c_str(), (*pDest - p).Mag());
            return true;
        }
        if (now > t.began + 20.0f)
        {
            t.began = now;
            Log("TASKNOWAY %s to %s %s", b.name.c_str(), kTaskNames[t.kind], ObjectLabel(h).c_str());
        }
        return false;
    }
    // the item: they fetch it together, then go with the one who has it; a second takes a spare that lies on its way
    if (item && HumanBot(b.species) && !(b.taskItems & item))
    {
        int holders = 0;
        for (size_t k = 0; k < g_bots.size(); ++k)
            holders += g_bots[k].alive && EvacRole(g_bots[k]) == 0 && (g_bots[k].taskItems & item);
        if (holders < 2 && TaskItemDest(b, ai, item, holders > 0, pDest, pHoldUntil))
            return true;
    }
    // the others go with the one who works
    LTVector at = (t.parts[0].mn + t.parts[0].mx) * 0.5f;
    if (CAI* wai = worker ? BotAI(*worker) : LTNULL)
        at = wai->GetPosition();
    if ((at - p).Mag() < 450.0f)
    {
        *pHoldUntil = now + GetRandom(2.0f, 3.0f);
        return true;
    }
    const int k = g_nav.Nearest(Vec3(at.x, at.y - dims.y, at.z));
    if (k < 0)
        return false;
    *pDest = EvacNodePos(k, dims);
    return true;
}

// One beat of the work of a bot that stands at the step's object, facing it.
void TaskWork(Bot& b, CAI* ai, TaskInfo& t, const TaskPart& part, LTFLOAT now)
{
    HOBJECT h = t.hObj.GetHOBJECT();
    const LTVector eye = ai->GetEyePosition(), mid = (part.mn + part.mx) * 0.5f;
    if (t.kind == TASK_HACK || t.kind == TASK_CUT)
    {
        if (t.began <= 0.0f)
        {
            t.began = now;
            Log("TASKWORK %s begins to %s %s", b.name.c_str(), kTaskNames[t.kind], ObjectLabel(h).c_str());
        }
        const std::string label = ObjectLabel(h);
        DamageStruct hit;
        hit.eType = t.kind == TASK_HACK ? DT_MARINE_HACKER : DT_TORCH_CUT;
        hit.fDamage = 1.0f;
        hit.hDamager = ai->m_hObject;
        hit.vDir = mid - eye;
        hit.vDir.Norm();
        hit.DoDamage(ai, h);
        b.taskHit = (now - b.taskHit < 0.2f ? b.taskHit : now) + kToolBeat;
        if (TaskDone(t))
        {
            const LTVector& p = ai->GetPosition();
            Log("TASKDONE %s has done %s %s, %.1f s after it was begun, at %.0f %.0f %.0f", b.name.c_str(), kTaskNames[t.kind],
                label.c_str(), now - t.began, p.x, p.y, p.z);
            t.began = 0.0f;
        }
        return;
    }
    b.taskHit = now + 0.25f;
    if (t.kind == TASK_PAD)
    {
        // the code a mate has just had shown is still on the pad: read it; else press for a new one
        if (now > g_padAt + 40.0f || now < g_padAt)
        {
            g_padBefore.clear();
            for (size_t i = 0; i < g_wheels.size(); ++i)
                g_padBefore.push_back(ShownIndex(g_wheels[i].shown));
            SendTriggerMsgToObject(ai, h, "ACTIVATE");
            g_padAt = now;
            b.taskHit = now + 1.0f;   // the time to read it
            Log("TASKPRESS %s works %s for a code", b.name.c_str(), ObjectLabel(h).c_str());
            return;
        }
        std::vector<int> code;
        std::string text;
        for (size_t i = 0; i < g_wheels.size(); ++i)
        {
            const int d = ShownIndex(g_wheels[i].shown);
            if (d < 0)
                return;
            code.push_back(d);
            text += (char)('1' + d);
        }
        if (code == g_padBefore)   // no new code: the press did not take
        {
            b.taskHit = now + 0.5f;
            if (now > g_padAt + 3.0f)
            {
                Log("TASKPRESS %s: the pad still shows %s, once more", b.name.c_str(), text.c_str());
                g_padAt = -1000.0f;
            }
            return;
        }
        // so do the mates who came along and see the pad from where they stand
        for (size_t i = 0; i < g_bots.size(); ++i)
        {
            Bot& o = g_bots[i];
            CAI* oai = &o == &b ? ai : o.alive ? BotAI(o) : LTNULL;
            if (!oai || oai->IsDead() || EvacRole(o) != 0 || !HumanBot(o.species) ||
                (&o != &b && !AimedAt(oai->GetEyePosition(), mid, h, kReadFrom, true)))
                continue;
            o.taskCode = code;
            o.taskCodeUntil = g_padAt + kCodeLife;
            Log("TASKCODE %s reads %s", o.name.c_str(), text.c_str());
        }
        return;
    }
    if (t.kind == TASK_CODE)
    {
        // one press at a time turns a digit on by one; with the four right, the handle
        if (now < t.next || b.taskCode.size() != g_wheels.size())
            return;
        for (size_t i = 0; i < g_wheels.size(); ++i)
        {
            const int d = ShownIndex(g_wheels[i].dial);
            if (d == b.taskCode[i])
                continue;
            if (d >= 0 && g_wheels[i].hButton.GetHOBJECT())
                SendTriggerMsgToObject(ai, g_wheels[i].hButton.GetHOBJECT(), "ACTIVATE");
            t.next = now + 0.6f;   // a player's pace (my estimate)
            return;
        }
        SendTriggerMsgToObject(ai, h, "ACTIVATE");
        t.next = now + 1.5f;
        Log("TASKPRESS %s works %s, the digits are right, %.0f s after the code", b.name.c_str(), ObjectLabel(h).c_str(), now - g_padAt);
        return;
    }
    if (now < t.next)
        return;
    t.next = now + 3.0f;
    SendTriggerMsgToObject(ai, h, "ACTIVATE");
    Log("TASKPRESS %s works %s %s", b.name.c_str(), kTaskNames[t.kind], ObjectLabel(h).c_str());
}

// the way opens or shuts: the zone may have moved with its door (as for the gates)
void UpdateTasks()
{
    if (g_tasks.empty())
        return;
    // an item that was taken comes back after its own time; far from any client the engine puts it to sleep before that
    for (size_t i = 0; i < g_taskItems.size(); ++i)
    {
        HOBJECT h = g_taskItems[i].hPickup.GetHOBJECT();
        if (!h || Shown(h) == g_taskItems[i].shown)
        {
            if (h && !g_taskItems[i].shown)
                g_pLTServer->SetObjectState(h, OBJSTATE_ACTIVE);
            continue;
        }
        g_taskItems[i].shown = !g_taskItems[i].shown;
        Log("TASKITEM %d %s", (int)i, g_taskItems[i].shown ? "is back" : "is taken");
    }
    bool changed = false;
    for (size_t i = 0; i < g_taskGoals.size(); ++i)
    {
        Door* door = DoorAt(g_taskGoals[i].hDoor);
        if (!door)
            continue;
        const uint32 st = door->GetState();
        // a door set off by a switch's DoorLink while no human is near sleeps half-way (as in UpdateDoors)
        if (st == DOORSTATE_OPENING || st == DOORSTATE_CLOSING)
            g_pLTServer->SetObjectState(door->m_hObject, OBJSTATE_ACTIVE);
        if (st == g_taskGoals[i].state)
            continue;
        Log("TASKGOAL %s state %u", ObjectLabel(door->m_hObject).c_str(), (unsigned)st);
        g_taskGoals[i].state = st;
        changed = changed || st == DOORSTATE_OPEN || st == DOORSTATE_CLOSED;
    }
    if (changed)
        FindEvacZones();
    const int now = TaskNow();
    if (now != g_taskShown)
    {
        g_taskShown = now;
        if (now < 0)
            Log("TASKNOW none: the way is open");
        else
            Log("TASKNOW %d %s %s", now, kTaskNames[g_tasks[now].kind], ObjectLabel(g_tasks[now].hObj.GetHOBJECT()).c_str());
    }
}

bool TakeTaskItem(HOBJECT hObj, const char* msg)
{
    if (g_tasks.empty() || !hObj || !msg)
        return false;
    const int item = ItemInMessage(msg);
    Bot* b = item ? FindBot(hObj) : 0;
    CAI* ai = b ? BotAI(*b) : LTNULL;
    // any human, whatever its class (CCharacter::HandlePickup); one is enough
    if (!ai || ai->IsDead() || !HumanBot(b->species) || (b->taskItems & item))
        return false;
    b->taskItems |= item;
    const LTVector& p = ai->GetPosition();
    Log("TASKTAKE %s takes the %s at %.0f %.0f %.0f", b->name.c_str(), item == ITEM_HACK ? "hacking device" : "blowtorch", p.x, p.y, p.z);
    return true;
}

bool TaskTouch(HOBJECT hTrigger, HOBJECT hBot)
{
    const int i = g_tasks.empty() ? -1 : TaskNow();
    Bot* b = i >= 0 && g_tasks[i].kind == TASK_TOUCH && g_tasks[i].hObj.GetHOBJECT() == hTrigger ? FindBot(hBot) : 0;
    return b && EvacRole(*b) == 0;
}
} // namespace

// BotRoam holding at an objective: true = turn toward *pDir (the work itself goes on while it faces the object)
bool BotMgr_TaskLook(CAI* pAI, LTVector* pDir)
{
    if (g_tasks.empty() || !pAI)
        return false;
    Bot* b = FindBot(pAI->m_hObject);
    const LTFLOAT now = g_pLTServer->GetTime();
    if (!b || pAI->IsDead() || b->taskAt < 0 || now >= b->taskUntil)
        return false;
    if (b->taskAt >= kAtItem)
    {
        HOBJECT h = b->taskAt - kAtItem < (int)g_taskItems.size() ? g_taskItems[b->taskAt - kAtItem].hPickup.GetHOBJECT() : LTNULL;
        if (!Shown(h) || (b->taskItems & g_taskItems[b->taskAt - kAtItem].item))
            return false;
        LTVector c;
        g_pLTServer->GetObjectPos(h, &c);
        *pDir = c - pAI->GetPosition();
        const bool facing = pDir->x * pDir->x + pDir->z * pDir->z < 40.0f * 40.0f || FlatAngleDeg(pAI->GetForward(), *pDir) < 20.0f;
        if (facing && now >= b->taskHit && AimedAt(pAI->GetEyePosition(), c, h, UseReach(pAI), true))
        {
            b->taskHit = now + 0.6f;
            SendTriggerMsgToObject(pAI, h, "ACTIVATE");
        }
        return !facing;
    }
    if (b->taskAt != TaskNow())
        return false;
    TaskInfo& t = g_tasks[b->taskAt];
    const TaskPart* part = t.hObj.GetHOBJECT() ? TaskReach(pAI, t) : LTNULL;
    if (!part || !TaskAble(*b, t))
        return false;
    *pDir = (part->mn + part->mx) * 0.5f - pAI->GetPosition();
    const float off = FlatAngleDeg(pAI->GetForward(), *pDir);
    if (off < 20.0f && now >= b->taskHit)
        TaskWork(*b, pAI, t, *part, now);
    return off > 8.0f;
}

