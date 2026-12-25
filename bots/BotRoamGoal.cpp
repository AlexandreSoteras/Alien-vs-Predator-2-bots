#include "stdafx.h"
#include "BotRoamGoal.h"
#include "BotMgr.h"
#include "BotNav.h"
#include "AI.h"
#include "AIActionMisc.h"

using avp2bots::BotNav;
using avp2bots::Vec3;

BotRoamGoal::BotRoamGoal(CAI* pAI, std::string create_name)
    : Goal(pAI, create_name),
      m_Follow(pAI),
      m_fRetryTime(0.0f),
      m_fGiveUpTime(0.0f),
      m_bHasLastDest(false),
      m_fEndTime(-1000.0f)
{
}

LTFLOAT BotRoamGoal::GetBid()
{
    // a Stalker's run for spears in a fight outbids the attack (AttackSeeEnemy 60); feeding the attack on a
    // target out of sight (AttackOther 30)
    // (as does a Predalien pouncing away from a fight it would lose: bots.cfg pounceaway)
    if (BotMgr_AmmoRunWanted(GetAIPtr()) || BotMgr_RetreatWanted(GetAIPtr()))
        return 65.0f;
    // ... and a facehugger with no victim keeps moving instead of the attack's 5-12 s wait (BotMgr_HugRoam), as does a
    // bot whose target has just died (BotMgr_KillMove, bots.cfg killmove)
    return (m_hFeed.GetHOBJECT() || BotMgr_FeedWanted(GetAIPtr()) || BotMgr_HugRoam(GetAIPtr()) ||
            BotMgr_KillMove(GetAIPtr())) ? 45.0f : 15.0f;
}

void BotRoamGoal::Load(HMESSAGEREAD hRead)
{
    Goal::Load(hRead);
    // multiplayer is never saved; nothing else to restore
}

void BotRoamGoal::Save(HMESSAGEWRITE hWrite)
{
    Goal::Save(hWrite);
}

void BotRoamGoal::Start()
{
    Goal::Start();
    m_Follow.Clear();
    GetAIPtr()->SetMovementStyle();
    GetAIPtr()->Run();
    GetAIPtr()->SetNextAction(CAI::ACTION_IDLE);
    m_fRetryTime = 0.0f;
    // back from a glance (at most 2 s away): go on to the same place, as a person would
    const LTFLOAT now = g_pLTServer->GetTime();
    if (BotMgr_HearSteps() && m_bHasLastDest && now - m_fEndTime < 2.0f && !BotMgr_RetreatWanted(GetAIPtr()) &&
        m_Follow.Set(m_vLastDest))
    {
        m_fGiveUpTime += now - m_fEndTime;
        return;
    }
    m_bHasLastDest = false;
    PickDestination();
}

void BotRoamGoal::End()
{
    Goal::End();
    m_fEndTime = g_pLTServer->GetTime();
    m_Follow.Clear();
    BotMgr_AmbushEnd(GetAIPtr(), "goal");  // an enemy seen from the wall (or another goal) ends a wall ambush
    if (m_hFeed.GetHOBJECT())
        BotMgr_FeedEnd(GetAIPtr());   // an enemy (or another goal) interrupted the feeding
    m_hFeed = (HOBJECT)LTNULL;
}

void BotRoamGoal::Update()
{
    Goal::Update();

    const LTFLOAT now = g_pLTServer->GetTime();

    // the end-of-level scoreboard or a pause between rounds: players stand still, so do bots
    if (BotMgr_EndPause())
    {
        if (m_Follow.IsSet())
        {
            m_Follow.Clear();
            GetAIPtr()->SetNextAction(CAI::ACTION_IDLE);
        }
        m_fRetryTime = now + 1.0f;
        return;
    }

    // a chestburster hides until it grows (BotMgr decides where and when to run)
    {
        LTVector hide;
        const int cb = BotMgr_CbHide(GetAIPtr(), m_Follow.IsSet() && !m_Follow.IsDone() && now <= m_fGiveUpTime,
                                     m_Follow.IsDone(), &hide);
        if (cb != BOTCB_NONE)
        {
            GetAIPtr()->Run();
            if (cb == BOTCB_GO)
            {
                if (m_Follow.Set(hide))
                    m_fGiveUpTime = now + 20.0f;
                else
                    BotMgr_CbHideFailed(GetAIPtr());
            }
            else if (cb == BOTCB_STAY)
            {
                if (m_Follow.IsSet())
                    m_Follow.Clear();
                return;
            }
            if (m_Follow.IsSet() && !m_Follow.IsDone())
                m_Follow.Update();
            return;
        }
    }

    if (m_hFeed.GetHOBJECT())
    {
        // an alien feeding on a body: walk there, then stand and strike it (BotMgr_Feed decides)
        const bool walking = m_Follow.IsSet() && !m_Follow.IsDone() && now <= m_fGiveUpTime;
        const int state = BotMgr_Feed(GetAIPtr(), m_hFeed.GetHOBJECT(), !walking);
        if (state == BOTFEED_EAT)
        {
            if (m_Follow.IsSet())
                m_Follow.Clear();
            return;
        }
        if (state == BOTFEED_WALK && walking)
        {
            GetAIPtr()->Run();
            m_Follow.Update();
            return;
        }
        BotMgr_FeedEnd(GetAIPtr());
        m_hFeed = (HOBJECT)LTNULL;
        m_Follow.Clear();
        m_fRetryTime = 0.0f;
    }
    GetAIPtr()->Run();

    // a wall ambush: follow the path onto the wall, then hang there (BotMgr decides when it ends)
    const int amb = BotMgr_AmbushUpdate(GetAIPtr(), m_Follow.IsSet() && !m_Follow.IsDone() && now <= m_fGiveUpTime,
                                        m_Follow.IsDone());
    if (amb == BOTAMB_WAITING)
    {
        BotMgr_RoamTrace(GetAIPtr(), 3);
        return;
    }
    if (amb == BOTAMB_GOING)
    {
        BotMgr_RoamTrace(GetAIPtr(), 4);
        m_Follow.Update();
        return;
    }

    // a drop on the path turned out not to exist (BotMgr's FAKEDROP): a new destination, by another way
    // (the old path is dropped at once: its lift stops and ways out of the water are gone, and the new place may have to
    // wait for the retry time)
    if (BotMgr_TakeRepath(GetAIPtr()))
        m_Follow.Clear();
    // the place it goes to because an enemy was about there: everybody has left it (bots.cfg meet)
    else if (m_Follow.IsSet() && !m_Follow.IsDone() && BotMgr_MeetStale(GetAIPtr()))
    {
        m_Follow.Clear();
        m_fRetryTime = 0.0f;
    }
    if (!m_Follow.IsSet() || m_Follow.IsDone() || now > m_fGiveUpTime)
    {
        BotMgr_RoamTrace(GetAIPtr(), !m_Follow.IsSet() ? 5 : m_Follow.IsDone() ? 6 : now > m_fGiveUpTime ? 7 : 8);
        if (now >= m_fRetryTime)
            PickDestination();
        // at a lock or a panel on the way to the evac zone (bots.cfg evactask): face it and work on it
        LTVector look;
        if (!m_Follow.IsSet() && BotMgr_TaskLook(GetAIPtr(), &look))
        {
            const AIActionTurnTo* turning = dynamic_cast<const AIActionTurnTo*>(GetAIPtr()->GetCurrentAction());
            look.y = 0.0f;
            if ((!turning || turning->IsDone()) && look.Mag() > 1.0f)
                if (AIActionTurnTo* turn = dynamic_cast<AIActionTurnTo*>(GetAIPtr()->SetNextAction(CAI::ACTION_TURNTO)))
                    turn->Init(look);
        }
        return;
    }
    BotMgr_RoamTrace(GetAIPtr(), 1);
    m_Follow.Update();
}

// (always true: written in front of m_Follow.Set)
static bool Rule(CAI* pAI, const char* rule)
{
    BotMgr_RoamRule(pAI, rule);
    return true;
}

void BotRoamGoal::PickDestination()
{
    const LTFLOAT now = g_pLTServer->GetTime();
    m_fRetryTime = now + 1.0f;
    if (BotMgr_MeetDrop(GetAIPtr()))
        return;   // (test aid)

    BotNav* nav = BotMgr_GetNav();
    if (!nav || !nav->IsLoaded())
        return;

    const LTVector& p = GetAIPtr()->GetPosition();
    const LTVector& dims = GetAIPtr()->GetDims();

    // a chestburster keeps away from the fight while it grows (cbhide)
    LTVector hide;
    if (BotMgr_HideDest(GetAIPtr(), &hide) && Rule(GetAIPtr(), "hide") && m_Follow.Set(hide))
    {
        m_fGiveUpTime = now + 10.0f + (hide - p).Mag() / 150.0f;
        return;
    }

    // a Predalien leaving a fight it would lose (bots.cfg pounceaway)
    LTVector away;
    if (BotMgr_RetreatDest(GetAIPtr(), &away) && Rule(GetAIPtr(), "retreat") && m_Follow.Set(away))
    {
        m_fGiveUpTime = now + 10.0f + (away - p).Mag() / 150.0f;
        return;
    }

    // a hurt alien with nothing to fight: feed on a body, as alien players heal
    LTVector body;
    HOBJECT hBody = LTNULL;
    if (BotMgr_FeedGoal(GetAIPtr(), &body, &hBody))
    {
        LTVector dest(body.x, body.y + dims.y, body.z);
        Rule(GetAIPtr(), "body");
        if (m_Follow.Set(dest))
        {
            m_hFeed = hBody;
            m_fGiveUpTime = now + 10.0f + (dest - p).Mag() / 150.0f;
            return;
        }
        BotMgr_FeedEnd(GetAIPtr(), true);
    }

    // Survivor: survivors regroup and hold (survgroup), mutants go where survivors are heard (survhunt)
    LTVector survDest;
    LTFLOAT holdUntil = 0.0f;
    if (BotMgr_SurvivorDest(GetAIPtr(), &survDest, &holdUntil))
    {
        if (holdUntil > 0.0f)
        {
            m_Follow.Clear();
            m_fRetryTime = holdUntil;
            GetAIPtr()->SetNextAction(CAI::ACTION_IDLE);
            return;
        }
        if (Rule(GetAIPtr(), "surv") && m_Follow.Set(survDest))
        {
            m_fGiveUpTime = now + 10.0f + (survDest - p).Mag() / 150.0f;
            return;
        }
    }

    // an alien with nothing to do sometimes waits on a wall above a busy route, as alien players do
    LTVector wall;
    if (BotMgr_AmbushPick(GetAIPtr(), &wall))
    {
        if (Rule(GetAIPtr(), "ambush") && m_Follow.Set(wall))
        {
            m_fGiveUpTime = now + 10.0f + (wall - p).Mag() / 150.0f;
            return;
        }
        BotMgr_AmbushEnd(GetAIPtr(), "nopath");
    }

    // hurt and nothing to fight: go for a health or armor pickup, as players do
    LTVector pickup;
    if (BotMgr_PickupGoal(GetAIPtr(), &pickup))
    {
        LTVector dest(pickup.x, pickup.y + dims.y, pickup.z);
        Rule(GetAIPtr(), "pickup");
        if (m_Follow.Set(dest))
        {
            if (BotMgr_Debug())
            {
                char who[64] = "";
                g_pLTServer->GetObjectName(GetAIPtr()->m_hObject, who, sizeof(who));
                BotMgr_Log("ROAM %s pickup at %.0f %.0f %.0f hp=%.0f", who, pickup.x, pickup.y, pickup.z,
                           GetAIPtr()->GetHitPoints());
            }
            m_fGiveUpTime = now + 10.0f + (dest - p).Mag() / 150.0f;
            return;
        }
    }
    // a run for spears in a fight with no way to a box: no random roaming instead, back to the fight
    if (BotMgr_AmmoRunWanted(GetAIPtr()))
    {
        BotMgr_AmmoRunCancel(GetAIPtr());
        return;
    }

    // a fight heard (bots.cfg hearshots): go there, as a player runs to gunfire
    LTVector shot;
    if (BotMgr_ShotDest(GetAIPtr(), &shot) && Rule(GetAIPtr(), "shot") && m_Follow.Set(shot))
    {
        m_fGiveUpTime = now + 10.0f + (shot - p).Mag() / 150.0f;
        if (BotMgr_Debug())
        {
            char who[64] = "";
            g_pLTServer->GetObjectName(GetAIPtr()->m_hObject, who, sizeof(who));
            BotMgr_Log("ROAM %s to a fight heard at %.0f %.0f %.0f", who, shot.x, shot.y, shot.z);
        }
        return;
    }

    // a sparse map: to where an enemy is about, as players go towards the others (bots.cfg meet)
    LTVector meet;
    if (BotMgr_MeetDest(GetAIPtr(), &meet) && Rule(GetAIPtr(), "meet") && m_Follow.Set(meet))
    {
        m_vLastDest = meet;
        m_bHasLastDest = true;
        m_fGiveUpTime = now + 10.0f + (meet - p).Mag() / 150.0f;
        return;
    }
    BotMgr_MeetDrop(GetAIPtr());

    BotLowScope lowScope(GetAIPtr());
    int from = nav->Nearest(Vec3(p.x, p.y - dims.y, p.z));
    const int wayOut = BotMgr_AcidExit(GetAIPtr());   // (from where it gets out of a liquid that hurts)
    if (wayOut >= 0)
        from = wayOut;
    for (int attempt = 0; attempt < 4; ++attempt)
    {
        // Aliens do not climb ladders but climb walls: pick places they can reach that way
        const CharacterButes* cb = GetAIPtr()->GetButes();
        const bool alien = cb && cb->m_eCharacterClass == ALIEN;
        nav->SetAgentWidth(BotMgr_AgentWidth(GetAIPtr()));
        int to = BotMgr_RoamPick(GetAIPtr(), from, alien ? 0 : -1, alien && BotMgr_CanWallWalk(GetAIPtr()));
        // in a small pocket left by drops only (a component of its own: dm_aizin's spawn ledge at 1296 160 -1328,
        // three waypoints, a Marine paced them until removed at every map start), a place in the main area instead;
        // the path goes down the drop
        // (unless BotMgr_RoamPick has chosen one outside already: bots.cfg roamout)
        if (to < 0 || (nav->ComponentSize(from, alien ? 0 : -1, alien && BotMgr_CanWallWalk(GetAIPtr())) < 40 &&
                       nav->SameArea(from, to, alien ? 0 : -1, alien && BotMgr_CanWallWalk(GetAIPtr()))) ||
            // (or in a start room with a lift out: UMP3 fu_zman's sixteen)
            (attempt < 2 && nav->RoomWithLift(from, alien ? 0 : -1, alien && BotMgr_CanWallWalk(GetAIPtr()))))
        {
            // (the largest area it can get to: on ras_odsurvival the largest of the map is outside the base's walls)
            const int inMain = nav->RandomAhead(from, GetRandom(0.0f, 1.0f), alien ? 0 : -1, alien && BotMgr_CanWallWalk(GetAIPtr()));
            if (inMain >= 0 && (to < 0 || BotMgr_RoamReach(GetAIPtr(), inMain)))
                to = inMain;
        }
        nav->SetAgentWidth(0.0f);
        if (to < 0)
            return;
        const Vec3& d = nav->Node(to).pos;
        LTVector dest(d.x, d.y + dims.y, d.z);
        Rule(GetAIPtr(), "place");
        LTBOOL ok = m_Follow.Set(dest);
        char who[64] = "";
        g_pLTServer->GetObjectName(GetAIPtr()->m_hObject, who, sizeof(who));
        if (BotMgr_Debug())
            BotMgr_Log("ROAM %s node %d -> %d (%.0f %.0f %.0f) set=%d isSet=%d done=%d", who,
                   from, to, dest.x, dest.y, dest.z, (int)ok, (int)m_Follow.IsSet(), (int)m_Follow.IsDone());
        if (ok)
        {
            m_vLastDest = dest;
            m_bHasLastDest = true;
            // generous time budget: straight distance at a slow walk, at least 10 s
            LTVector delta = dest - p;
            m_fGiveUpTime = now + 10.0f + delta.Mag() / 150.0f;
            return;
        }
    }
}

// --- BotTrackerGoal ---------------------------------------------------------------------------------

BotTrackerGoal::BotTrackerGoal(CAI* pAI, std::string create_name)
    : Goal(pAI, create_name)
{
}

LTFLOAT BotTrackerGoal::GetBid()
{
    return BotMgr_TrackerBid(GetAIPtr(), LTNULL);
}

void BotTrackerGoal::Load(HMESSAGEREAD hRead)
{
    Goal::Load(hRead);
}

void BotTrackerGoal::Save(HMESSAGEWRITE hWrite)
{
    Goal::Save(hWrite);
}

void BotTrackerGoal::Start()
{
    Goal::Start();
    GetAIPtr()->SetMovementStyle();
    GetAIPtr()->Run();
    GetAIPtr()->SetNextAction(CAI::ACTION_IDLE);   // stop: a player who sees a blip coming stops to face it
    Face();
}

void BotTrackerGoal::End()
{
    Goal::End();
}

void BotTrackerGoal::Update()
{
    Goal::Update();
    Face();
}

void BotTrackerGoal::Face()
{
    LTVector blip;
    if (BotMgr_TrackerBid(GetAIPtr(), &blip) <= 0.0f)
        return;
    const AIActionTurnTo* turning = dynamic_cast<const AIActionTurnTo*>(GetAIPtr()->GetCurrentAction());
    if (turning && !turning->IsDone())
        return;
    LTVector to = blip - GetAIPtr()->GetPosition();
    to.y = 0.0f;
    LTVector fwd = GetAIPtr()->GetForward();
    fwd.y = 0.0f;
    const float d = to.Mag(), f = fwd.Mag();
    if (d < 1.0f || f < 0.01f)
        return;
    // already facing it (within 10 degrees): stand and watch
    if (fwd.Dot(to) / (d * f) > 0.985f)
        return;
    if (AIActionTurnTo* turn = dynamic_cast<AIActionTurnTo*>(GetAIPtr()->SetNextAction(CAI::ACTION_TURNTO)))
        turn->Init(to);
}
