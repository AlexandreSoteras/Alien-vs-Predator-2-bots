// PushGuard: an engine bug of 2001 that takes the whole server down.
//
// While a world model turns (RotateObject), server.dll walks the object list of each node of its world tree, saves the next object,
// and pushes the present one out of the way. A pushed character takes its attachments along (weapon, lamp: Props at its own
// position). When the saved next object is one of them and the push carries it over a border between two nodes, it changes lists:
// the walk goes on in the other list and runs into that list's head, which it takes for an object and calls.
// Seen on dm_gangwar2, whose rotating door closes over such a border (z -235): a crash, or a server that hangs.
// A world model that only moves (MoveObject: sliding doors, lifts) is safe: the engine collects first and pushes after the walk.
//
// A moved character is put at the front of its list first and its attachments then, in front of it: the walk has passed them when
// it comes to the character, and all is well. The wrong order comes from calls that put the character alone back into the tree
// (a change of its dimensions; a move by less than 0.1, which the engine carries out for the character only). So, before a push:
// put the attachments of all solid objects near the pusher in front again. Nothing moves, nothing changes for the players.
// The same goes for a character that stands on another one: the engine carries it along.

#include "GameBase.h"
#include "serverobj_de.h"
#include "iltphysics.h"
#include "PushGuard.h"

extern ILTServer* g_pLTServer;

bool g_pushGuard = true;
void (*g_pushGuardWatch)(bool after, HOBJECT hPusher, HOBJECT* pSolids, int nSolids) = 0;

namespace {

const int kMaxSolids = 64;
const int kMaxAttached = 30;
const float kReach = 100.0f;    // beyond the pusher's own size: objects whose box comes this close may be pushed

// Puts an object at the front of its lists again.
// The engine keeps some objects out of its tree (ltbasedefs.h, FLAG_OPTIMIZEMASK): the weapon in a character's hand has
// FLAG_FORCEOPTIMIZEOBJECT. A push cannot carry them from list to list, and they must stay out.
void ToFront(HOBJECT hObj)
{
    const uint32 dwFlags = g_pLTServer->GetObjectFlags(hObj);
    if (dwFlags & FLAG_FORCEOPTIMIZEOBJECT)
        return;
    if (dwFlags & FLAG_OPTIMIZEMASK)
    {
        // A change of its dimensions does it: the object does not move, nothing is pushed (flags 0), the clients get no
        // message. The engine takes a change of less than 0.01 for none.
        LTVector vDims, vOther;
        g_pLTServer->GetObjectDims(hObj, &vDims);
        vOther = vDims;
        vOther.y += 0.05f;
        g_pLTServer->Physics()->SetObjectDims(hObj, &vOther, 0);
        g_pLTServer->Physics()->SetObjectDims(hObj, &vDims, 0);
        return;
    }
    // In the tree only if it has a special effect message, which nobody can ask for: a change of its place, and the engine
    // sees to it (it takes less than 0.1 for no move). This one the clients are told of.
    LTVector vPos, vOther;
    g_pLTServer->GetObjectPos(hObj, &vPos);
    vOther = vPos;
    vOther.y += 0.5f;
    g_pLTServer->SetObjectPos(hObj, &vOther);
    g_pLTServer->SetObjectPos(hObj, &vPos);
}

void AttachedToFront(HOBJECT hObj, int nDepth)
{
    HOBJECT hList[kMaxAttached];
    uint32 nList = 0, nAll = 0;
    if (g_pLTServer->Common()->GetAttachments(hObj, hList, kMaxAttached, nList, nAll) != LT_OK)
        return;
    for (uint32 i = 0; i < nList; ++i)
    {
        if (!hList[i])
            continue;
        ToFront(hList[i]);
        if (nDepth < 3)
            AttachedToFront(hList[i], nDepth + 1);
    }
}

} // namespace

void PushGuard_Before(HOBJECT hPusher)
{
    if (!g_pushGuard || !hPusher || g_pLTServer->GetObjectType(hPusher) != OT_WORLDMODEL ||
        !(g_pLTServer->GetObjectFlags(hPusher) & FLAG_SOLID))
        return;
    LTVector vPos, vDims;
    g_pLTServer->GetObjectPos(hPusher, &vPos);
    g_pLTServer->GetObjectDims(hPusher, &vDims);
    ObjectList* pList = g_pLTServer->FindObjectsTouchingSphere(&vPos, vDims.Mag() + kReach);
    if (!pList)
        return;

    // the solid objects near it that take others along: those with attachments, and those that stand on another
    HOBJECT hSolids[kMaxSolids], hOn[kMaxSolids];
    int nSolids = 0;
    for (ObjectLink* p = pList->m_pFirstLink; p && nSolids < kMaxSolids; p = p->m_pNext)
    {
        const HOBJECT hObj = p->m_hObject;
        if (!hObj || hObj == hPusher || !(g_pLTServer->GetObjectFlags(hObj) & FLAG_SOLID) || g_pLTServer->GetObjectType(hObj) != OT_MODEL)
            continue;
        CollisionInfo info;
        info.m_hObject = 0;
        g_pLTServer->Physics()->GetStandingOn(hObj, &info);
        hOn[nSolids] = info.m_hObject;
        hSolids[nSolids++] = hObj;
    }
    g_pLTServer->RelinquishList(pList);

    if (g_pushGuardWatch)
        g_pushGuardWatch(false, hPusher, hSolids, nSolids);
    // from the ground up: whoever is carried comes in front of the one that carries it
    int nLevel[kMaxSolids];
    int nTop = 0;
    for (int i = 0; i < nSolids; ++i)
    {
        nLevel[i] = 0;
        for (HOBJECT h = hOn[i]; h && nLevel[i] < 4;)
        {
            int j = 0;
            while (j < nSolids && hSolids[j] != h)
                ++j;
            if (j == nSolids)
                break;
            ++nLevel[i];
            h = hOn[j];
        }
        if (nLevel[i] > nTop)
            nTop = nLevel[i];
    }
    for (int nNow = 0; nNow <= nTop; ++nNow)
        for (int i = 0; i < nSolids; ++i)
            if (nLevel[i] == nNow)
            {
                if (nNow > 0)
                    ToFront(hSolids[i]);
                AttachedToFront(hSolids[i], 0);
            }
    if (g_pushGuardWatch)
        g_pushGuardWatch(true, hPusher, hSolids, nSolids);
}
