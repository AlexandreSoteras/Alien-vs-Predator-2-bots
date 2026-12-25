"""Insert the avp2bots hooks into Monolith's ObjectDLL sources (server/game/AVP2).

The hooks are small and marked "avp2bots". The script is idempotent and keeps each file's encoding
(Windows-1252) and line endings. Run: py -I apply_bot_hooks.py
"""
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "game", "AVP2")
MARK = "avp2bots"

# what the status reply adds before the host name (hook mspatchkey)
MSPATCH_CODE = "\t{\n\t\tchar szMSPatch[] = \"2.4\";\n\t\tSendResponseInfo(\"mspatch\", szMSPatch);\n\t}\n"


def patch(rel, edits):
    path = os.path.join(ROOT, rel)
    raw = open(path, "rb").read()
    crlf = b"\r\n" in raw
    text = raw.decode("cp1252").replace("\r\n", "\n")
    changed = False
    for edit in edits:
        name, pattern, replacement = edit[:3]
        optional = len(edit) > 3 and edit[3]   # a hook that only some source trees take
        tag = f"{MARK}:{name}"
        # whole tag only: "avp2bots:botcburst" must not match "avp2bots:botcburstanim"
        if re.search(re.escape(tag) + r"(?![A-Za-z0-9_])", text):
            print(f"  {rel}: {name} already applied")
            continue
        new, n = re.subn(pattern, lambda m: replacement(m).replace("@TAG", tag), text, count=1, flags=re.M)
        if n != 1 and optional:
            print(f"  {rel}: {name} not for this source (anchor absent)")
            continue
        if n != 1:
            print(f"  {rel}: {name} anchor NOT FOUND")
            sys.exit(1)
        text = new
        changed = True
        print(f"  {rel}: {name} applied")
    if changed:
        out = text.replace("\n", "\r\n") if crlf else text
        open(path, "wb").write(out.encode("cp1252"))


# botrootmove / botrootmoveemp: a bot held in place drops the move it was making
ROOTMOVE = ("\t\t// @TAG: a bot held in place drops the move it was making (it waited for its end for the whole effect)\n"
            "\t\tif( !IsNetted() && m_pCurrentAction && !m_pCurrentAction->IsDone()\n"
            "\t\t\t&& ( dynamic_cast<AIActionMoveTo*>(m_pCurrentAction) || dynamic_cast<AIActionBezierTo*>(m_pCurrentAction)\n"
            "\t\t\t\t|| dynamic_cast<AIActionMoveForward*>(m_pCurrentAction) || dynamic_cast<AIActionWWForward*>(m_pCurrentAction) ) )\n"
            "\t\t{\n\t\t\tm_pCurrentAction->End();\n\t\t\tm_pCurrentAction = LTNULL;\n\t\t}\n")


def main():
    print("GameServerShell.cpp")
    patch("ObjectDLL/GameServerShell.cpp", [
        ("include", r'^(#include "GameServerShell.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        # FindStartPoint (MP): a player spawns at the start point whose nearest other player is farthest; bots
        # are not players, so they were ignored both ways (and a bot spawning picked a random point)
        ("spawndist",
         r"^(\t\t\t\t\t\t\tif\(fTemp < fNearDist\[i\]\)\n\t\t\t\t\t\t\t\tfNearDist\[i\] = fTemp;\n\t\t\t\t\t\t\}\n\t\t\t\t\t\}\n)",
         lambda m: m.group(1) + "\t\t\t\t\t// @TAG: bots count as players (both for a player and for a bot spawning)\n"
                   "\t\t\t\t\tnPlayers += BotMgr_StartPointDist(vPos, fFarDist[i], fNearDist[i]);\n"),
        ("prestart", r"^(\tm_charMgr\.PreStartWorld\(\);\n)",
         lambda m: m.group(1) + "\tBotMgr_PreStartWorld(); // @TAG\n"),
        ("poststart", r"^(\t\tm_bHasQueenStartPoint = ValidateQueenStartPoints\(\);\n)",
         lambda m: m.group(1) + "\n\t\t// spawn bots on maps that have a waypoint graph\n\t\tBotMgr_PostStartWorld(); // @TAG\n"),
        ("update", r"^(\t// Update the music\.\n\tg_pMusicMgr->Update\(\);\n)",
         lambda m: m.group(1) + "\n\tBotMgr_Update(); // @TAG\n"),
    ])

    print("AIPathMgr.cpp")
    fallback_pos = ("\t// @TAG: stock multiplayer maps have no AIVolumes; path through the bot waypoint graph instead\n"
                    "\tif( g_pAIVolumeMgr->GetNumVolumes() == 0 && BotMgr_GetNav() )\n"
                    "\t\treturn BotMgr_FindPath(pAI, vPosDest, pPath);\n\n")
    fallback_char = ("\t// @TAG: stock multiplayer maps have no AIVolumes; path through the bot waypoint graph instead\n"
                     "\tif( g_pAIVolumeMgr->GetNumVolumes() == 0 && BotMgr_GetNav() && pChar )\n"
                     "\t{\n\t\tLTVector vCharPos;\n\t\tg_pLTServer->GetObjectPos(pChar->m_hObject, &vCharPos);\n"
                     "\t\treturn BotMgr_FindPath(pAI, vCharPos, pPath);\n\t}\n\n")
    patch("ObjectDLL/AIPathMgr.cpp", [
        ("include", r'^(#include "AIPathMgr.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("findpath_pos",
         r"^(LTBOOL CAIPathMgr::FindPath\(CAI\* pAI, const LTVector& vPosDest, CAIPath\* pPath, [^\n]*\n\{\n)",
         lambda m: m.group(1) + fallback_pos),
        ("findpath_char",
         r"^(LTBOOL CAIPathMgr::FindPath\(CAI\* pAI, const CCharacter \* pChar, CAIPath\* pPath, [^\n]*\n\{\n)",
         lambda m: m.group(1) + fallback_char),
    ])

    print("Trigger.cpp")
    patch("ObjectDLL/Trigger.cpp", [
        ("include", r'^(#include "Trigger.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("bottouch", r"^(\t\telse  // Not AI triggerable\n\t\t\{\n)(\t\t\treturn;\n)",
         lambda m: m.group(1) + "\t\t\t// @TAG: bots set off the player triggers that open the graph's doors or teleport\n"
                   "\t\t\tif( !m_bPlayerTriggerable || !BotMgr_MayTouchTrigger(m_hObject, pChar->m_hObject) )\n\t" + m.group(2)),
    ])

    print("AIVolumeMgr.cpp")
    patch("ObjectDLL/AIVolumeMgr.cpp", [
        ("include", r'^(#include "AIVolumeMgr.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("ignorevolumes", r"^(\t// Now we put the Volumes into our array and remove the objects\.\n)",
         lambda m: "\t// @TAG: a multiplayer map with a bot graph does not load leftover single-player AIVolumes\n"
                   "\tconst bool bIgnoreVolumes = BotMgr_IgnoreAIVolumes();\n"
                   "\tif( bIgnoreVolumes && !m_aVolumeObjects.empty() )\n"
                   "\t\tg_pLTServer->CPrint(\"avp2bots: %d AIVolumes ignored\", (int)m_aVolumeObjects.size());\n\n" + m.group(1)),
        ("ignorevolumesadd", r"^(\t\t\tif\( )(!pCurVolume->IsWallWalkOnly\(\) && !pCurVolume->IsLadder\(\) \)\n)",
         lambda m: m.group(1) + "!bIgnoreVolumes && /* @TAG */ " + m.group(2)),
    ])

    print("AI.cpp")
    patch("ObjectDLL/AI.cpp", [
        ("include", r'^(#include "AI.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotRoamGoal.h" // @TAG\n'),
        ("creategoal",
         r'^(\telse if\( stricmp\(szGoalName, "NodeCheck"\) == 0 \)\n\t\{\n\t\tpGoal = new NodeCheckGoal\(this, szGoalName\);\n\t\}\n)',
         lambda m: m.group(1) + '\telse if( stricmp(szGoalName, "BotRoam") == 0 ) // @TAG\n\t\tpGoal = new BotRoamGoal(this, szGoalName);\n'),
    ])

    print("AI.cpp (fire)")
    patch("ObjectDLL/AI.cpp", [
        ("includemgr", r'^(#include "AI.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("botfire",
         r"^\tfireInfo\.fPerturbR\t= \(1\.0f - GetAccuracy\(\)\);\n\tfireInfo\.fPerturbU\t= \(1\.0f - GetAccuracy\(\)\);\n"
         r"\tfireInfo\.fDamageMultiplier = m_pCurrentWeaponButes->fDamageMultiplier;\n"
         r"\tfireInfo\.fDamageMultiplier \*= GetDifficultyFactor\(\);\n",
         lambda m: "\t// @TAG: bots use the bots.cfg 'accuracy' (spread: 0 = widest, 1 = narrowest, as a player standing still)\n"
                   "\t// and 'damage' (1 = the players' damage) instead of the single-player accuracy and difficulty factor\n"
                   "\tconst bool bBot = BotMgr_IsBot(m_hObject);\n"
                   "\tfireInfo.fPerturbR\t= (1.0f - (bBot ? BotMgr_Accuracy() : GetAccuracy()));\n"
                   "\tfireInfo.fPerturbU\t= (1.0f - (bBot ? BotMgr_Accuracy() : GetAccuracy()));\n"
                   "\tfireInfo.fDamageMultiplier = m_pCurrentWeaponButes->fDamageMultiplier;\n"
                   "\tfireInfo.fDamageMultiplier *= bBot ? BotMgr_DamageScale() : GetDifficultyFactor();\n"),
        # a bot given its own skill by a server extension (ServerExt_BotSkill) uses it as its accuracy (spread)
        ("botskillfire",
         r"^(\tfireInfo\.fDamageMultiplier \*= bBot \? BotMgr_DamageScale\(\) : GetDifficultyFactor\(\);\n)",
         lambda m: m.group(1) + "\tif(bBot) // @TAG: per-bot skill (BotMgr_BotAccuracy: bots.cfg 'accuracy' without one)\n"
                   "\t\tfireInfo.fPerturbR = fireInfo.fPerturbU = 1.0f - BotMgr_BotAccuracy(m_hObject);\n"),
    ])

    patch("ObjectDLL/AIActionMisc.cpp", [
        ("include", r'^(#include "AIActionMisc.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        # one shot per server frame caps a 15 shots/s Smart Gun at the frame rate (about 10/s)
        ("botrate",
         r"^(\t\tif\( g_pLTServer->GetTime\(\) - m_fLastShotTime  > fShotInterval \)\n\t\t\{\n\t\t\t// Fire our weapon\.\n"
         r"\t\t\tGetAIPtr\(\)->FireWeapon\(\);\n\n\t\t\tm_fLastShotTime = g_pLTServer->GetTime\(\);\n\n"
         r"\t\t\t--m_nBurstShotsLeft;\n\t\t\}\n)(\n\t\tif \(m_nBurstShotsLeft <= 0 \|\| GetAIPtr\(\)->OutOfAmmo\(\))",
         lambda m: "\t\t// @TAG: bots keep the weapon's real rate when it is faster than the server frames\n"
                   "\t\tif( BotMgr_IsBot(GetAIPtr()->m_hObject) )\n\t\t{\n"
                   "\t\t\tconst LTFLOAT fNow = g_pLTServer->GetTime();\n"
                   "\t\t\tif( !GetAIPtr()->GetCurrentWeaponPtr() || !GetAIPtr()->GetTarget().IsValid() )\n"
                   "\t\t\t\tm_nBurstShotsLeft = 0;  // no weapon or no target any more: end the action\n"
                   "\t\t\tif( fNow - m_fLastShotTime > 3.0f*fShotInterval )\n"
                   "\t\t\t\tm_fLastShotTime = fNow - fShotInterval;  // a new burst: first shot now\n"
                   "\t\t\tfor( int nShots = 0; nShots < 4 && m_nBurstShotsLeft > 0 && fNow - m_fLastShotTime >= fShotInterval\n"
                   "\t\t\t\t&& GetAIPtr()->GetCurrentWeaponPtr() && GetAIPtr()->GetTarget().IsValid(); ++nShots )\n"
                   "\t\t\t{\n"
                   "\t\t\t\t// a refused shot (gun not on target yet, Predator sifting) is tried again next frame;\n"
                   "\t\t\t\t// it still counts against the burst, so the action ends if the shot never comes\n"
                   "\t\t\t\t--m_nBurstShotsLeft;\n"
                   "\t\t\t\tif( !GetAIPtr()->FireWeapon() )\n\t\t\t\t\tbreak;\n"
                   "\t\t\t\tm_fLastShotTime += fShotInterval;\n"
                   "\t\t\t}\n\t\t}\n\t\telse\n"
                   + m.group(1) + m.group(2)),
        # the first shot of a burst: "now - (now - interval) >= interval" fails in float arithmetic whenever
        # "now - interval" rounds up (for the Smart Gun's 1/15 s: always, between 32 and 256 s of level time). A fast
        # server fires on the next frame; under 7.5 frames a second the line above runs again every frame and the
        # bot stands in its fire action, its fire sound looping, without ever firing (bots.cfg burstfix)
        ("botburststart",
         r"^\t\t\t\tm_fLastShotTime = fNow - fShotInterval;  // a new burst: first shot now\n",
         lambda m: "\t\t\t\t// @TAG: a new burst: first shot now; the lead is more than one interval, or the float\n"
                   "\t\t\t\t// rounding of \"now - interval\" refuses the shot (and every frame again on a slow server)\n"
                   "\t\t\t\tm_fLastShotTime = fNow - BotMgr_BurstLead()*fShotInterval;\n"),
        # a burst goes on whether its target stays in view or not (the AI only looks before it starts): a Smart Gun
        # bot stood emptying 30-60 rounds into the wall its target had stepped behind (bots.cfg burstsight)
        ("botburstsight",
         r"^(\t\t\t\tm_nBurstShotsLeft = 0;  // no weapon or no target any more: end the action\n)",
         lambda m: m.group(1) + "\t\t\t// @TAG: a burst ends when its target has been out of sight a moment\n"
                   "\t\t\telse if( !BotMgr_BurstSighted(GetAIPtr()->m_hObject) )\n"
                   "\t\t\t\tm_nBurstShotsLeft = 0;\n"),
        # a fire action with an animation (melee, the combistick) ends with its animation only, and its transition
        # returns early every frame: a Predator bot stood 16 s in such an action after its target died, shot without
        # answering (farm 2026-12-10, FROZEN). A bot's fire action ends once it has had no target for 1.5 s.
        ("botfirestale",
         r"^(void AIActionFireWeapon::Update\(\)\n\{\n)",
         lambda m: m.group(1) + "\t// @TAG: a bot's fire action without a target for a while ends (BotMgr_FireStale)\n"
                   "\tif( BotMgr_IsBot(GetAIPtr()->m_hObject) && BotMgr_FireStale(GetAIPtr()->m_hObject) )\n"
                   "\t{\n\t\tm_bDone = LTTRUE;\n\t\treturn;\n\t}\n\n"),
        # the same for claws, tail, spear and blades (AIActionFireMelee): without a target its Update does nothing and it ends with its
        # animation's break only; one that began in a jump plays the fall for good: a Predator stood 18 s (UMP3, 100 maps)
        ("botmeleestale",
         r"^(void AIActionFireMelee::Update\(\)\n\{\n)",
         lambda m: m.group(1) + "\t// @TAG: a bot's melee action without a target ends (BotMgr_MeleeStale, bots.cfg meleestale)\n"
                   "\textern bool BotMgr_MeleeStale(CAI* pAI);\n"
                   "\tif( BotMgr_MeleeStale(GetAIPtr()) )\n"
                   "\t{\n\t\tm_bDone = LTTRUE;\n\t\treturn;\n\t}\n\n"),
    ])

    patch("ObjectDLL/AI.cpp", [
        ("botfirekey",
         r"^(\telse if\( stricmp\(pKey, WEAPON_KEY_FIRE\) == 0 \|\| stricmp\(pKey, \"Fire\"\) == 0\)\n\t\{\n)\t\tFireWeapon\(\);\n",
         lambda m: m.group(1) + "\t\t// @TAG: bots fire ranged weapons on the fire action's timer only (the MP models' animations\n"
                   "\t\t// either never send the fire key or send it every frame); melee attacks still strike on the key\n"
                   "\t\tif( !BotMgr_IsBot(m_hObject) || (m_pCurrentWeaponButes && m_pCurrentWeaponButes->bMeleeWeapon) )\n"
                   "\t\t\tFireWeapon();\n"),
        ("botfirelog", r"^(\tconst bool bBot = BotMgr_IsBot\(m_hObject\);\n)",
         lambda m: m.group(1) + "\tif(bBot && !BotMgr_OnFire(m_hObject)) return false; // @TAG: Predator energy, cannon charge, debug log\n"),
        ("botaim", r"^(\tif\(bBot && !BotMgr_OnFire\(m_hObject\)\) return false; // avp2bots:botfirelog: [^\n]*\n)",
         lambda m: m.group(1) + "\t// @TAG: a human's aim error (distance, target speed, bots.cfg accuracy); none for melee\n"
                   "\tif(bBot && m_pTarget && !m_pCurrentWeaponButes->bMeleeWeapon\n"
                   "\t\t&& !BotMgr_AimError(m_hObject, m_pTarget->GetObject(), fireInfo.vFirePos, fireInfo.vPath, m_bFullyAimed ? true : false))\n"
                   "\t\treturn false;  // the gun is still turning toward the target\n"),
        # the AI's melee path is "target - centre" (its length is the distance) and CWeaponMgr::CalculateWeaponPath adds
        # the barrel's spread (thousandths) before normalizing, so the spread vanished: all 6 claw vectors hit one point
        ("botmeleepath", r"^(\t\treturn false;  // the gun is still turning toward the target\n)",
         lambda m: m.group(1) + "\t// @TAG: a bot's melee path is a unit vector like a player's, so the barrel spread applies\n"
                   "\tif(bBot && m_pCurrentWeaponButes->bMeleeWeapon)\n"
                   "\t\tBotMgr_MeleePath(m_hObject, fireInfo.vPath);\n"),
    ])

    print("AIActionMoveTo.cpp (a bot faces its target on its path)")
    patch("ObjectDLL/AIActionMoveTo.cpp", [
        # the path move turns the whole body along the path; a player looks at his enemy as he walks to it
        ("botfacemove",
         r"^(\t// Keep facing the correct direction \(even if we are not \"allowed\" to, this is needed for this action!\)\n)",
         lambda m: "\t// @TAG: a bot with its target in view faces it and strafes along the path (bots.cfg facemove)\n"
                   "\tif( BotMgr_FaceMove(GetAIPtr(), m_vDest, m_bReverseMovement ? true : false) )\n\t\treturn;\n\n" + m.group(1)),
        ("botfacemoveinc",
         r'^(#include "AIActionMoveTo\.h"\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
    ])

    print("AI.cpp (combat movement)")
    patch("ObjectDLL/AI.cpp", [
        # AIActionFireWeapon never moves the AI (and cannot be interrupted): a bot stood still for every burst.
        # After the action's update and before the movement update that applies this frame's changes.
        ("firemove",
         r"^(\t\t\t\tm_pCurrentAction->Update\(\);\n\t\t\t\}\n)"
         r"(\n\t\t\t// Update our movement \(this will be a second time\) so that any\n)",
         lambda m: m.group(1) + "\n\t\t\t// @TAG: Marine and Predator bots strafe while they fire, as players do\n"
                   "\t\t\tif( BotMgr_IsBot(m_hObject) )\n\t\t\t\tBotMgr_CombatMove(this);\n" + m.group(2)),
        # the end-of-level scoreboard and the pause between rounds: players stand still behind the scoreboard; the
        # bots' goals kept walking them about (a real-client test: up to 600 units in 16 s)
        ("botpause",
         r"(\t\t// Stop any movement if we are recharging\.\n\t\tif\( m_bRechargingExosuit \)\n\t\t\{\n"
         r"\t\t\tm_dwMovementFlags &= ~\(CM_FLAG_FORWARD \| CM_FLAG_BACKWARD\);\n"
         r"\t\t\tm_dwMovementFlags &= ~\(CM_FLAG_STRAFERIGHT \| CM_FLAG_STRAFELEFT\);\n\t\t\}\n)",
         lambda m: m.group(1) + "\n\t\t// @TAG: the end-of-level scoreboard or a round pause: bots stand still, as players do\n"
                   "\t\tif( BotMgr_IsBot(m_hObject) && BotMgr_EndPause() )\n\t\t{\n"
                   "\t\t\tm_dwMovementFlags &= ~(CM_FLAG_FORWARD | CM_FLAG_BACKWARD | CM_FLAG_JUMP);\n"
                   "\t\t\tm_dwMovementFlags &= ~(CM_FLAG_STRAFERIGHT | CM_FLAG_STRAFELEFT);\n\t\t}\n"),
    ])

    print("AIStrategyApproachTarget.cpp")
    patch("ObjectDLL/AIStrategyApproachTarget.cpp", [
        ("include", r'^(#include "AIStrategyApproachTarget.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        # the approach heads straight at the target, re-pathing every 0.1-0.3 s for aliens
        ("zigzag",
         r"^(\t\tm_vLastKnownPos = target\.GetPosition\(\);\n)\t\tif\( !m_StrategyFollowPath\.Set\( m_vLastKnownPos \) \)\n",
         lambda m: m.group(1) + "\t\t// @TAG: an alien bot whose target faces it runs ahead and to the side, alternating sides\n"
                   "\t\tLTVector vZig = m_vLastKnownPos;\n"
                   "\t\tconst bool bZig = BotMgr_ZigZag(GetAIPtr(), vZig);\n"
                   "\t\tif( !(bZig && m_StrategyFollowPath.Set( vZig )) && !m_StrategyFollowPath.Set( m_vLastKnownPos ) )\n"),
        # a bot that pushed in place against a link it cannot pass leaves that link (BotMgr's stuckpush): the approach
        # finds its path again now, as BotRoam does, instead of pushing on until its repath timer or the path's end
        ("approachrepath",
         r"^\tif\( m_tmrRepath\.Stopped\(\) \|\| m_StrategyFollowPath\.IsDone\(\) \|\| m_StrategyFollowPath\.IsUnset\(\) \)\n",
         lambda m: "\t// @TAG: a bot leaving a link it could not pass (bots.cfg stuckpush) finds its path again now\n"
                   "\tif( BotMgr_TakeFightRepath(GetAIPtr()) || m_tmrRepath.Stopped() || m_StrategyFollowPath.IsDone() || m_StrategyFollowPath.IsUnset() )\n"),
        ("approachrepathlast",
         r"^(\t\tm_RootFSM\.AddMessage\(Root::eCanSeeTarget\);\n\t\}\n\n)(\tm_StrategyFollowPath\.Update\(\);\n\n\tif\( m_StrategyFollowPath\.IsDone\(\) \)\n)",
         lambda m: m.group(1) + "\t// @TAG: a bot leaving a link it could not pass (bots.cfg stuckpush) finds its path again now\n"
                   "\tif( BotMgr_TakeFightRepath(GetAIPtr()) && !m_StrategyFollowPath.Set( m_vLastKnownPos ) )\n\t{\n"
                   "\t\tm_RootFSM.AddMessage(Root::eCannotReachDesiredLocation);\n\t\treturn;\n\t}\n\n" + m.group(2)),
    ])

    print("Character.cpp")
    patch("ObjectDLL/Character.cpp", [
        ("ailayers",
         r"^\tif\(g_pGameServerShell->GetGameType\(\)\.IsMultiplayer\(\)\)\n"
         r"(\t\{\n\t\tfor\(int i = 0; i < MAX_ANIM_LAYERS; i\+\+\)\n\t\t\{\n"
         r"\t\t\tchar \*szLayer = m_cmMovement\.GetCharacterButes\(\)->m_szMPAnimLayers\[i\];)",
         lambda m: "\t// @TAG: only players take the multiplayer animation layers. AI characters (the bots) keep\n"
                   "\t// their AI layers: the MP Marine/Predator styles have a 4th layer the AI never sets, so no\n"
                   "\t// tracker set matched and the AI could not move.\n"
                   "\tif(g_pGameServerShell->GetGameType().IsMultiplayer() && dynamic_cast<CPlayerObj*>(this))\n"
                   + m.group(1)),
        ("include", r'^(#include "Character\.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        # Touch_Notify_Pouncing: an AI's pounce does AI_Pounce_Ammo (30) x the difficulty factor, about 22; a
        # player's does its class's PounceWeaponDamage (Runner 195, Drone 150, Predalien 175)
        ("botpounce", r"^(\t\t\tdamage\.fDamage \*= GetDifficultyFactor\(\);\n)",
         lambda m: m.group(1) + "\t\t\t// @TAG: a bot pounces with its multiplayer class's damage, as a player\n"
                   "\t\t\tif( BotMgr_IsBot(pMovement->GetObject()) )\n"
                   "\t\t\t\tdamage.fDamage = BotMgr_PounceDamage(pMovement->GetObject(), damage.fDamage);\n"),
        # the rest of a player's pounce (CPlayerObj CP_POUNCE_DAMAGE): the hit box resolved to its character, an
        # upper-torso hit, then a stun of damage / PounceStunMod seconds (4.5 s for a Drone) that the AI's lacked
        ("botpouncehit",
         r"^(\t\t\t\tdamage\.fDamage = BotMgr_PounceDamage\(pMovement->GetObject\(\), damage\.fDamage\);\n\n"
         r"\t\t\tCCharacter \*pCharacter = [^\n]*\n\n)\t\t\tif\(pCharacter\)\n\t\t\t\tdamage\.DoDamage\(pCharacter, pInfo->m_hObject\);\n",
         lambda m: m.group(1) + "\t\t\t// @TAG: a bot's pounce lands as a player's: damage, then the stun\n"
                   "\t\t\tif( pCharacter && BotMgr_IsBot(pMovement->GetObject()) )\n"
                   "\t\t\t\tBotMgr_PounceHit(pCharacter, pInfo->m_hObject, damage);\n"
                   "\t\t\telse if(pCharacter)\n\t\t\t\tdamage.DoDamage(pCharacter, pInfo->m_hObject);\n"),
        # the AI's pounce starts with no velocity, so its touch rule ended it on the ground it stood on (most bot
        # pounces on dm_compound); a player's launch leaves that ground behind its motion (BotMgr_PounceTouchIgnored)
        ("pouncelaunchtouch",
         r"^(\tif\( IsAI\(pMovement->GetObject\(\)\) \)\n\t\{\n)(\t\tCharacterMovementState_Pouncing_TN\(pMovement, pInfo, fForceMag\);\n)",
         lambda m: m.group(1) + "\t\t// @TAG: a bot's pounce is not ended by the ground it leaves (a player's launch)\n"
                   "\t\tif( BotMgr_IsBot(pMovement->GetObject()) && BotMgr_PounceTouchIgnored(pMovement, pInfo) )\n"
                   "\t\t\treturn LT_OK;\n\n" + m.group(2)),
    ])

    print("Character.h")
    patch("ObjectDLL/Character.h", [
        # the medicomp and the energy sift are protected and run when a player's view-model animation sends its
        # key (CP_MEDICOMP, CP_ENERGY_SIFT); the cloak delay a forced decloak starts is private
        ("botpredheal", r"^(\t\tvirtual void\tForceCloakOff\(LTBOOL bDelay=LTFALSE\);\n)",
         lambda m: m.group(1) + "\t\t// @TAG: BotMgr runs the players' Predator code for bots at the players' animation keys\n"
                   "\t\tvoid\t\t\tBotMedicomp()\t\t\t\t{ HandleMedicomp(); }\n"
                   "\t\tvoid\t\t\tBotEnergySiftKey()\t\t\t{ HandleEnergySift(); }\n"
                   "\t\tLTFLOAT\t\t\tBotCloakDelayStart() const\t{ return m_fCloakDelayTime; }\n"),
    ])

    print("CharacterAnimation.h")
    patch("Shared/CharacterAnimation.h", [
        # a new tracker set starts only when the old one's animation sends a break or ends; some never do, and the
        # bot stood in place (an Alien in its idle set, a Predator in its cannon run set) with a path to follow
        ("animwait", r"^(\t\tLTBOOL\tMovementAllowed\(LTBOOL bLastTracker = LTTRUE\);[^\n]*\n)",
         lambda m: m.group(1) + "\t\t// @TAG: BotMgr's watchdog: a tracker set switch waiting too long is forced\n"
                   "\t\tLTBOOL\tIsWaitingToSwitch() const\t{ return m_bWaiting && (m_nLastTrackerSet != m_nTrackerSet); }\n"
                   "\t\tvoid\tForceTrackerSwitch()\t\t{ m_bWaiting = LTFALSE; }\n"),
        # the set the switch waits on to end (the watchdog's debug line: which animation holds bots)
        ("animwaitlast", r"^(\t\tvoid\tForceTrackerSwitch\(\)\t\t\{ m_bWaiting = LTFALSE; \}\n)",
         lambda m: m.group(1) + "\t\tint\t\tBotLastTrackerSet() const\t{ return m_nLastTrackerSet; } // @TAG\n"),
    ])

    print("CharacterAnimation.cpp")
    patch("Shared/CharacterAnimation.cpp", [
        # stock leak: Term() keeps the layer list, so every character destroyed left its 3-4 layers (72 bytes
        # each) on the heap. A player is reset, not destroyed; a bot is a new object at every spawn (~230 bytes
        # per spawn, found with a heap probe)
        ("animlayerleak", r"^(CharacterAnimation::~CharacterAnimation\(\)\n\{\n\tTerm\(\);\n)",
         lambda m: m.group(1) + "\tClearLayers(); // @TAG: the layer list was never freed\n"),
        # The AI's tracker sets name single-player animations; the players' multiplayer models (the bots' models)
        # lack some: "Idl2_Smg" (one of the two random idles of the minigun and smart gun), "Idl_Inv_*" (the
        # investigate idle), "Step_L/R_*" (dodges), the "A>B" transitions, "C_Reload_Smg". A missing animation
        # leaves the tracker on the one it played before, which after a weapon switch is the old weapon's: a bot
        # held its minigun or smart gun in its pistol pose (players: "he held minigun as if it was a pistol").
        # A bot takes the same weapon's nearest animation instead (BotMgr_AnimSubstitute, bots.cfg animfix).
        ("botanimsub",
         r"^(\t// Return the index or the default\n\treturn \(\(hAnim == INVALID_MODEL_ANIM\) \? hDefault : hAnim\);\n)",
         lambda m: "#ifndef _CLIENTBUILD\n"
                   "\t// @TAG: a bot's model lacks some single-player animations: the same weapon's nearest one\n"
                   "\t// (never in a transition: a missing one must fail, or its stand-in loops and the transition never ends)\n"
                   "\tif( hAnim == INVALID_MODEL_ANIM && hDefault == INVALID_MODEL_ANIM && !m_bUsingTransAnim )\n\t{\n"
                   "\t\tchar szSub[64];\n"
                   "\t\tconst char * szFrom = szName;\n"
                   "\t\tfor( int nTry = 0; nTry < 3 && hAnim == INVALID_MODEL_ANIM && BotMgr_AnimSubstitute(m_hObject, szFrom, szSub, sizeof(szSub)); ++nTry )\n"
                   "\t\t{\n"
                   "\t\t\thAnim = m_pInterface->GetAnimIndex(m_hObject, szSub);\n"
                   "\t\t\tszFrom = szSub;\n"
                   "\t\t}\n\t}\n"
                   "#endif\n\n" + m.group(1)),
        # The AI's animation styles of people and Predators have no crouched walk or run (the single player's never move
        # crouched): with no tracker set a crouched bot stood still. It takes the players' set for its weapon.
        ("botcrouchset",
         r"^(\t// Now update the current tracker set\n\tm_nTrackerSet = g_pAnimationButeMgr->GetTrackerSetFromLayers\(m_pLayers\);\n)",
         lambda m: m.group(1) +
                   "#ifndef _CLIENTBUILD\n"
                   "\t// @TAG: no crouched walk or run in the AI's styles: the players' set (BotMgr_CrouchSet)\n"
                   "\tif( m_nTrackerSet == ANIMATION_BUTE_MGR_INVALID )\n\t{\n"
                   "\t\tconst char * szBotSet = BotMgr_CrouchSet(m_hObject, GetLayerReference(ANIMSTYLELAYER_WEAPON), GetLayerReference(ANIMSTYLELAYER_ACTION));\n"
                   "\t\tif( szBotSet )\n\t\t\tm_nTrackerSet = g_pAnimationButeMgr->GetTrackerSetIndex(szBotSet);\n"
                   "\t}\n"
                   "#endif\n"),
        ("botanimsubinc",
         r'^(#include "CharacterFuncs\.h"\n)',
         lambda m: m.group(1) + "#ifndef _CLIENTBUILD\n#include \"BotMgr.h\" // @TAG\n#endif\n"),
    ])

    print("AI.h")
    patch("ObjectDLL/AI.h", [
        ("botcrouchlock", r"^(\t\tLTBOOL\tGetMustCrawl\(\) const \{ return m_bCrouchLock; \}\n)",
         lambda m: m.group(1) + "\t\tvoid\tBotCrouchLock(LTBOOL b) { m_bCrouchLock = b; } // @TAG: a bot under a low ceiling (LowUpkeep)\n"),
        ("mpsets",
         r'^(\t\tvirtual std::string GetCharacterSetName\(const std::string & root_name\) const )'
         r'\{ return root_name \+ std::string\("_AI"\); \}\n',
         lambda m: "\t\t// @TAG: a multiplayer character set (\"*_MP\") is used as it is, so bots get the\n"
                   "\t\t// players' classes, models, skins and values; every other name maps to its \"_AI\" variant.\n"
                   + m.group(1) + "\n\t\t{\n"
                   "\t\t\tif( root_name.size() > 3 && 0 == _stricmp(root_name.c_str() + root_name.size() - 3, \"_MP\") )\n"
                   "\t\t\t\treturn root_name;\n"
                   "\t\t\treturn root_name + std::string(\"_AI\");\n\t\t}\n"),
    ])

    print("AIStrategyMove.h")
    patch("ObjectDLL/AIStrategyMove.h", [
        # the point the move strategy steers to, for the bots' debug log (MOVE lines)
        ("botmovedest", r"^(\t\tbool  IsDone\(\) +const;\n)",
         lambda m: m.group(1) + "\t\tconst LTVector & BotGetDest() const { return m_vDest; } // @TAG: debug log\n"),
        # whether the path goes on with another move-to point after this one (BotMgr_PathFlow)
        ("botnextdest", r"^(\t\tbool  IsDone\(\) +const;\n)",
         lambda m: m.group(1) + "\t\tbool BotHasNextDest() const { return m_bCheckNextDest; } // @TAG: bots.cfg pathflow\n"),
    ])

    print("AIStrategyMove.cpp")
    patch("ObjectDLL/AIStrategyMove.cpp", [
        ("include", r'^(#include "AIStrategyMove.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("crawlreach",
         r"^(\tm_fMoveToTime =  speed > 0 \? 2\.5f\*dest_dist/speed : 5\.0f;\n)",
         lambda m: m.group(1) + "\t// @TAG: a crawl step is short: the time to turn and crouch comes on top (bots.cfg crawlreach)\n"
         + "\tif( BotMgr_CrawlStep(GetAIPtr(), m_vDest) )\n\t\tm_fMoveToTime += 1.5f;\n"),
        ("crawlreach2",
         r"^\tconst LTFLOAT fNearEpsilon = my_dims\.y\*1\.5f;\n",
         lambda m: "\t// @TAG: 1.5 times the standing half-height (105) ended a Predalien's crawl steps before the doorway they were\n"
         + "\t// for, still standing (bots.cfg crawlreach)\n"
         + "\tconst LTFLOAT fNearEpsilon = BotMgr_CrawlStep(GetAIPtr(), m_vDest) ? 24.0f + my_dims.y*0.25f : my_dims.y*1.5f;\n"),
        # the move strategy counts a point reached when the AI stands within its width of it, or passed it, projected
        # onto the AI's own height: with the AI's volumes every point is on the AI's level. A bot's waypoint can be a
        # ledge's top (a spring jump's) or a walkway it fell from: under it, the point was "reached", the bot went on
        # to the next one and pushed against the wall (dm_alesserfate 271 -254 890: 5-20 s; BotMgr_DestAbove)
        ("reachlevel",
         r"^(\tLTVector projected_goal = goal \+ my_up\*\( my_up\.Dot\(my_pos - goal\) \);\n)((?:\n|\t//[^\n]*\n)*)\tif\( !m_bMovedLaterally && !m_bExactMovement \)\n",
         lambda m: m.group(1) + "\t// @TAG: a bot's point well above it is not reached from under it (bots.cfg reachlevel)\n"
                   "\tconst bool bBotBelow = BotMgr_DestAbove(GetAIPtr(), m_vDest);\n"
                   + m.group(2) + "\tif( !m_bMovedLaterally && !m_bExactMovement && !bBotBelow )\n"),
        # a bot waits for its lift, and stands still on it (bots.cfg lifts; BotMgr_LiftHold)
        ("lifthold", r"^\t// This may be over-ridden by obstacle avoidance\.\n\tLTVector goal = m_vDest;\n",
         lambda m: "\tif( BotMgr_LiftHold(GetAIPtr(), m_vDest) ) // @TAG\n\t\treturn;\n\n" + m.group(0)),
        # the path smoothing: a point on the line from the AI to the next point (seen from above) was reached at once,
        # however far: a ledge's top on the AI's line was skipped with the points after it (the bot ran into the wall)
        ("reachlevel3",
         r"^\tif\( m_bCheckNextDest \)\n(\t\{\n\t\tif\(\s+GetAIPtr\(\)->GetCurrentVolumePtr\(\))",
         lambda m: "\tif( m_bCheckNextDest && !bBotBelow ) // @TAG\n" + m.group(1)),
        # a hook of its own: trees patched before it existed carry reachlevel3's tag already
        ("turnsback", r"^\tif\( m_bCheckNextDest && !bBotBelow \) // avp2bots:reachlevel3\n",
         lambda m: "\tif( m_bCheckNextDest && !bBotBelow && !BotMgr_TurnsBack(GetAIPtr(), m_vDest, m_vNextDest) ) // avp2bots:reachlevel3 @TAG\n"),
        ("reachlevel2",
         r"^\tif\( !m_pLastAction \|\| m_pLastAction != GetAIPtr\(\)->GetCurrentAction\(\) \|\| m_pLastAction->IsDone\(\) \|\| !m_bFitsInVolume \)\n",
         lambda m: "\tif( !bBotBelow && ( !m_pLastAction || m_pLastAction != GetAIPtr()->GetCurrentAction() || m_pLastAction->IsDone() || !m_bFitsInVolume ) ) // @TAG\n"),
        # a point is reached within 1 unit: a bot whose width keeps it a few units away from one pushed there for good
        ("pointheld", r"(// avp2bots:reachlevel2\n(?:(?!\t// Wait until)[^\n]*\n)*)(\t// Wait until we can do a new action\.\n)",
         lambda m: m.group(1) + "\t// @TAG: held a few units short of its point by the width of its body, a bot is there (bots.cfg pointheld)\n"
                   "\tif( !bBotBelow && BotMgr_PointHeld(GetAIPtr(), m_vDest) )\n\t{\n"
                   "\t\tGetAIPtr()->SetNextNode(LTNULL);\n\t\tGetAIPtr()->SetLastNodeReached( m_pDestNode );\n"
                   "\t\tfsm->AddMessage(Root::eReachedDest);\n\t\treturn;\n\t}\n\n" + m.group(2)),
    ])

    print("ObstacleMgr.cpp")
    patch("ObjectDLL/ObstacleMgr.cpp", [
        ("include", r'^(#include "ObstacleMgr.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        # a bot with no way round a prop or a player stood still for good: like other AIs, half a second (bots.cfg propgo)
        ("propgo", r"^\t\t\t// If we do want to avoid this obstacle, check to see if we really need to\.\n",
         lambda m: "\t\t\tif( bAvoidObstacle && !bIgnorable && BotMgr_PropGo(self_handle, pIter->m_hObject) ) // @TAG\n"
                   "\t\t\t\tbIgnorable = LTTRUE;\n\n" + m.group(0)),
    ])

    print("AIActionMoveTo.cpp")
    patch("ObjectDLL/AIActionMoveTo.cpp", [
        ("include", r'^(#include "AIActionMoveTo.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "GameServerShell.h" // @TAG\n'),
        ("ladderepsilon",
         r"^(void AIActionLadderTo::Update\(\)\n(?:.*\n)*?)\tconst LTFLOAT vert_epsilon = 0\.5f;\n",
         lambda m: m.group(1) + "\t// @TAG: generated ladder targets are not hand-placed nodes; in multiplayer (only bots are AI)\n"
                   "\t// accept being close in height, or a bot that overshoots hangs on the ladder for good.\n"
                   "\tconst LTFLOAT vert_epsilon = g_pGameServerShell->GetGameType().IsMultiplayer() ? 12.0f : 0.5f;\n"),
        # a hook of its own: trees patched before it existed carry ladderepsilon's tag already (optional: some have the new text)
        ("laddereps2", r"^(\tconst LTFLOAT vert_epsilon = g_pGameServerShell->GetGameType\(\)\.IsMultiplayer\(\) \? )12\.0f( : 0\.5f;\n)",
         lambda m: "\textern float BotMgr_LadderEps(CAI* pAI, const LTVector& vExit); // @TAG\n" + m.group(1)
                   + "BotMgr_LadderEps(GetAIPtr(), m_vExitDest)" + m.group(2), True),
        # going down onto a sloped floor, the box rests on the slope's high side above the target (16 units on a 45-degree
        # ramp): the bot crouched there for good (UMP3 dm_overwatch: 81 against 68). Standing on something is down enough.
        ("ladderfloor", r"^(\t\t\telse if\( )rel_dest\.y < -vert_epsilon( \)\n\t\t\t\{\n\t\t\t\tGetAIPtr\(\)->Crouch\(\);\n)",
         lambda m: m.group(1) + "rel_dest.y < -vert_epsilon // @TAG\n\t\t\t\t&& !( g_pGameServerShell->GetGameType().IsMultiplayer() && rel_dest.y > -40.0f"
                   "\n\t\t\t\t\t&& GetAIPtr()->GetMovement()->IsStandingOn() )" + m.group(2)),
        # a ladder leaning along a steep stair or chute: climb along it, not upright over its foot (bots.cfg ladderslant)
        ("ladderslant", r"^(\tm_vLadderDest\.y = m_vExitDest\.y;\n\n)(\tm_vDest = m_vLadderDest;\n\n)(\tconst LTVector & my_pos = GetAIPtr\(\)->GetPosition\(\);\n)",
         lambda m: m.group(1) + m.group(3) + "\t// @TAG: a ladder leaning over a steep stair (foot and top more than a landing's width apart): climb along it\n"
                   "\tif( g_pGameServerShell->GetGameType().IsMultiplayer() )\n\t{\n"
                   "\t\textern bool BotMgr_LadderSlant(CAI* pAI, const LTVector& vLadder, const LTVector& vExit);\n"
                   "\t\tconst LTVector vTop( m_vExitDest.x - m_vLadderDest.x, 0.0f, m_vExitDest.z - m_vLadderDest.z );\n"
                   "\t\tconst LTVector vMe( my_pos.x - m_vLadderDest.x, 0.0f, my_pos.z - m_vLadderDest.z );\n"
                   "\t\tif( BotMgr_LadderSlant(GetAIPtr(), m_vLadderDest, m_vExitDest) && (vTop.MagSqr() > 110.0f*110.0f || vMe.MagSqr() > 110.0f*110.0f) )\n\t\t{\n"
                   "\t\t\tm_vLadderDest.x = m_vExitDest.x;\n\t\t\tm_vLadderDest.z = m_vExitDest.z;\n\t\t}\n\t}\n\n" + m.group(2)),
        # A move-to leg ends with Stop() (velocity and acceleration zeroed, flags cleared) when the next physics step
        # would pass its point, and the next leg starts at the AI's next update (0.08-0.15 s later), from a standstill:
        # every waypoint of a path was a stop (players: "bots still stop for 1-2 seconds", "movement cut in 3-4 steps,
        # then a stop"). A bot whose path goes on with another move-to point keeps its speed and updates on the next
        # frame (the stock line commented out below); the stop stays at a path's end and before jumps, drops, ladders.
        # A move action started within the character's AIPopDist of its point (24 for humans, synthetics and Predators)
        # "pops" the AI there with MoveObject and is done at once; the move strategy counts the point reached only
        # within 1 unit of it. A step or an edge in the way stops the pop short (MoveObject does not step up): the AI
        # popped again at every update, standing still with its path until its goal changed (2026-12-19 traces: bots
        # stood 2-8 s 15 units from a point at the foot of steps). A bot's pop that stopped short walks the rest
        # (BotMgr_PopShort), as players climb the step.
        ("popwalk",
         r"^(\t\tGetAIPtr\(\)->GetMovement\(\)->SetPos\(m_vDest\);\r?\n)\t\tm_bDone = LTTRUE;\r?\n\t\treturn;\r?\n",
         lambda m: m.group(1) + "\t\t// @TAG: a bot's pop stopped short by a step walks the rest (bots.cfg popwalk)\n"
                   "\t\tif( !BotMgr_PopShort(GetAIPtr(), m_vDest, m_vStartDir) )\n\t\t{\n"
                   "\t\t\tm_bDone = LTTRUE;\n\t\t\treturn;\n\t\t}\n"),
        ("pathflow",
         r"^(\t\t\*pNewOffset = LTVector\(vCurrentDist\.x, pNewOffset->y, vCurrentDist\.z\);\n)(\t\tGetAIPtr\(\)->Stop\(\);\n)",
         lambda m: m.group(1) + "\t\t// @TAG: a bot keeps its speed through a waypoint its path goes on from (bots.cfg pathflow)\n"
                   "\t\tif( BotMgr_PathFlow(GetAIPtr()) )\n\t\t{\n"
                   "\t\t\tm_bDone = LTTRUE;\n"
                   "\t\t\tg_pLTServer->SetNextUpdate(GetAIPtr()->m_hObject, 0.001f);\n"
                   "\t\t\treturn;\n\t\t}\n" + m.group(2)),
    ])

    print("AIStrategyFollowPath.cpp")
    patch("ObjectDLL/AIStrategyFollowPath.cpp", [
        ("wwnormal",
         r"^(\t\t_ASSERT\(!\"CAIStrategyFollowPath::StartWallWalkTo does not have a node!\"\);\n)"
         r"\t\tGetAIPtr\(\)->GetMovePtr\(\)->SetWallWalk\( m_Waypoint\.GetArgumentPosition\(\), GetAIPtr\(\)->GetUp\(\), pDestNode \);\n",
         lambda m: m.group(1)
         + "\t\t// @TAG: without a node (bot paths), use the surface normal the waypoint carries\n"
         + "\t\tGetAIPtr()->GetMovePtr()->SetWallWalk( m_Waypoint.GetArgumentPosition(), m_Waypoint.GetArgumentNormal(), pDestNode );\n"),
        # an alien bot running along its path may pounce ahead over open ground, as players cross maps (bots.cfg
        # travelpounce, BotMgr_TravelPounce); the waypoints flown over are dropped, the current one by the FSM
        ("travelpounce",
         r"^(void CAIStrategyFollowPath::UpdateMoveTo\(PathFSM \* pathFSM\)\n\{\n\t_ASSERT\( GetAIPtr\(\) \);\n)"
         r"(\n\tGetAIPtr\(\)->GetMovePtr\(\)->Update\(\);\n)",
         lambda m: m.group(1)
         + "\n\t// @TAG: a bot alien may pounce ahead along its path (BotMgr_TravelPounce sets the pounce action)\n"
         + "\t{\n\t\textern bool BotMgr_TravelPounce(CAI* pAI, const CAIPathWaypoint& current, CAIPath& path);\n"
         + "\t\tif( m_pCurrentPath && BotMgr_TravelPounce(GetAIPtr(), m_Waypoint, *m_pCurrentPath) )\n"
         + "\t\t{\n\t\t\tGetAIPtr()->GetMovePtr()->Clear();\n\t\t\tpathFSM->AddMessage(Path::eFinishedWaypoint);\n"
         + "\t\t\treturn;\n\t\t}\n\t}\n" + m.group(2)),
    ])

    print("DestructibleModel.cpp (hearing)")
    patch("ObjectDLL/DestructibleModel.cpp", [
        ("include", r'^(#include "DestructibleModel.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        # a window or prop that breaks plays its debris' explode sound to every client (radius 1000): bots hear it
        ("hearbreak", r"^(\t\t\t\tm_bCreatedDebris = LTTRUE;\n)",
         lambda m: m.group(1) + "\n\t\t\t\t// @TAG: the bots hear it break, as players do (bots.cfg hearbreak)\n"
                   "\t\t\t\tBotMgr_HearBreak(m_hObject, GetLastDamager());\n"),
    ])

    print("AIActionMisc.cpp (travel pounce)")
    patch("ObjectDLL/AIActionMisc.cpp", [
        # the pounce action set by BotMgr_TravelPounce flies toward a point on the bot's path, not at its target
        ("travelpouncelaunch",
         r"^(\tif\( !m_bStartedPounce \)\n\t\{\n\t\tm_bStartedPounce = LTTRUE;\n)(\n\t\tRCMessage pMsg;\n)",
         lambda m: m.group(1)
         + "\n\t\t// @TAG: a bot's pounce along its path goes to a point, not at the target (BotMgr_TravelPounce)\n"
         + "\t\tif( BotMgr_TravelPounceLaunch(GetAIPtr()) )\n\t\t\treturn;\n" + m.group(2)),
    ])

    print("AIAlienAttack.cpp")
    in_volumes = (r"^(\t+)const bool bTargetInVolumes = !target\.GetCharacterPtr\(\) \|\| "
                  r"target\.GetCharacterPtr\(\)->GetCurrentVolumePtr\(\);\n")
    in_volumes_fix = (lambda m: m.group(1) + "// @TAG: maps without AIVolumes (multiplayer bots) count the target as reachable,\n"
                      + m.group(1) + "// so pounces keep their normal delay\n"
                      + m.group(1) + "const bool bTargetInVolumes = !target.GetCharacterPtr() || "
                      "target.GetCharacterPtr()->GetCurrentVolumePtr() || g_pAIVolumeMgr->GetNumVolumes() == 0;\n")
    patch("ObjectDLL/AIAlienAttack.cpp", [
        ("include", r'^(#include "AIAlienAttack.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "AIVolumeMgr.h" // @TAG\n#include "BotMgr.h" // @TAG\n'),
        ("pouncevolumes", in_volumes, in_volumes_fix),
        ("facehugvolumes", in_volumes, in_volumes_fix),
        ("lunge",
         r"^(\t\t\t\t\t\t// Don't worry about if the target is in a volume or not\.\n\t\t\t\t\t\treturn true;\n"
         r"\t\t\t\t\t\}\n\t\t\t\t\}\n)",
         lambda m: m.group(1)
         + "\t\t\t\t// @TAG: maps without AIVolumes (multiplayer bots): lunge at a target that stands on the bot\n"
         + "\t\t\t\t// waypoint graph, so the alien lands where it can find its way again\n"
         + "\t\t\t\telse if( g_pAIVolumeMgr->GetNumVolumes() == 0 )\n"
         + "\t\t\t\t{\n\t\t\t\t\treturn BotMgr_LungeTargetOK(vTargetPos);\n\t\t\t\t}\n"),
        # the AI pounces on a die roll (AlienPounceProbability 0.4 every 1-3 s); a player pounces when he has the
        # target in reach, at most every 2 s: bots follow the players' rule (BotMgr_PounceNow, bots.cfg pounce)
        # a facehugger player leaps with either fire button (the pounce jump, 2 s cooldown); the AI facehugger leaps on
        # a 1-3 s timer within 250 units: bot facehuggers follow the players' rule (BotMgr_HugNow, bots.cfg huglike)
        ("bothugrule",
         r"^(\t\t// Check for facehugging\.\n\t\tif\( target\.GetCharacterPtr\(\) && target\.GetCharacterPtr\(\)->GetButes\(\)->m_bCanBeFacehugged \)\n"
         r"\t\t\{\n)\t\t\tif\( m_Butes\.fFacehugChance > 0\.0f \)\n",
         lambda m: m.group(1)
         + "\t\t\t// @TAG: bot facehuggers leap when a player would (reach, clear arc, reaction, 2 s cooldown)\n"
         + "\t\t\tif( BotMgr_HugRule(GetAIPtr()) )\n\t\t\t{\n"
         + "\t\t\t\tif( BotMgr_HugNow(GetAIPtr()) && GetAIPtr()->SetNextAction(CAI::ACTION_FACEHUG) )\n\t\t\t\t{\n"
         + "\t\t\t\t\tBotMgr_HugStarted(GetAIPtr());\n"
         + "\t\t\t\t\tm_RootFSM.SetNextState( Root::eStateEngageTarget );\n"
         + "\t\t\t\t\treturn;\n\t\t\t\t}\n\t\t\t}\n"
         + "\t\t\telse if( m_Butes.fFacehugChance > 0.0f )\n"),
        ("botpouncerule", r"^(\t\t)// Check for pouncing\.\n\t\tif\( m_Butes\.fPounceChance > 0\.0f \)\n",
         lambda m: m.group(1) + "// @TAG: bots pounce when a player would (reach, clear arc, reaction, 2 s cooldown)\n"
         + m.group(1) + "if( BotMgr_PounceRule(GetAIPtr()) )\n"
         + m.group(1) + "{\n"
         + m.group(1) + "\tif( BotMgr_PounceNow(GetAIPtr()) && GetAIPtr()->SetNextAction(CAI::ACTION_POUNCE) )\n"
         + m.group(1) + "\t{\n"
         + m.group(1) + "\t\tBotMgr_PounceStarted(GetAIPtr());\n"
         + m.group(1) + "\t\tm_RootFSM.SetNextState( Root::eStateEngageTarget );\n"
         + m.group(1) + "\t\treturn;\n"
         + m.group(1) + "\t}\n"
         + m.group(1) + "}\n"
         + m.group(1) + "// Check for pouncing.\n"
         + m.group(1) + "else if( m_Butes.fPounceChance > 0.0f )\n"),
    ])

    print("CharacterMovement.cpp (pounce flight, currents)")
    patch("Shared/CharacterMovement.cpp", [
        # the AI's movement is updated twice a tick: a volume's Current must push a bot once, as it does a player
        ("currentonce", r"^\tvCurVel \+= vCurrent \* m_Vars\.m_fFrameTime;\n",
         lambda m: "#ifndef _CLIENTBUILD\n\t// @TAG: a bot's movement is updated twice a tick, a current pushes and slows it once\n"
                   "\t{\n\t\textern bool BotMgr_CurrentOnce(HOBJECT hChar, LTFLOAT fTime);\n"
                   "\t\tif( vCurrent.MagSqr() > 0.0f && !BotMgr_CurrentOnce(m_Vars.m_hObject, g_pLTServer->GetTime()) )\n"
                   "\t\t\treturn LTTRUE;\n\t}\n#endif\n" + m.group(0)),
        # an AI whose body changes its size is put on the floor straight below it, however far that is; not a bot on a wall
        # or in the air (bots.cfg floorsnap)
        ("floorsnap", r"^\tif\( m_Vars\.m_bStandingOn && !IsPlayer\( hObject \)\)\n(\t\tMoveObjectToFloor\( hObject, LTFALSE, LTFALSE \);\n)",
         lambda m: "\t// @TAG: not a bot on a wall or in the air: the floor may be a shaft's foot\n"
                   "\textern bool BotMgr_FloorSnap(HOBJECT hObj, float fOldHalf);\n"
                   "\tif( m_Vars.m_bStandingOn && !IsPlayer( hObject ) && BotMgr_FloorSnap(hObject, vCurrentDims.y) )\n" + m.group(1)),
        # a wall walker lets go after 0.2 s of updates without the wall under it: a player's every frame, a bot's twice in one
        # moment every 0.12 s: a bot's is looked for every frame too (bots.cfg wallhold)
        ("wallhold", r"^(\t\tif\(m_Vars\.m_bStandingOn\)\n\t\t\{\n)(\t\t\tLTFLOAT fCheckTime = 0\.2f;\n)",
         lambda m: m.group(1) + "#ifndef _CLIENTBUILD\n\t\t\t// @TAG: a bot's wall is looked for every frame, as a player's\n"
                   "\t\t\textern bool BotMgr_WallHeld(HOBJECT hObj);\n"
                   "\t\t\tif( CMS_WALLWALKING == m_cmsCurrent && BotMgr_WallHeld(m_Vars.m_hObject) )\n"
                   "\t\t\t\tm_Vars.m_fStandingOnCheckTime = -m_Vars.m_fFrameTime;\n#endif\n" + m.group(2)),
        ("wallplain", r"^(void CharacterMovementState_WallWalking\(CharacterMovement \*pMovement\)\n(?:.*\n)*?\tpMovement->SetObjectFlags\(OFT_Flags2, cvVars->m_dwFlags2 \| FLAG2_SPHEREPHYSICS \| FLAG2_ORIENTMOVEMENT, LTFALSE\);\n)",
         lambda m: m.group(1) + "#ifndef _CLIENTBUILD\n\t// @TAG: a bot that the engine turned to a ladder's volume goes on along its wall without that\n"
                   "\textern bool BotMgr_WallPlain(HOBJECT hObj);\n"
                   "\tif( BotMgr_WallPlain(cvVars->m_hObject) )\n"
                   "\t\tpMovement->SetObjectFlags(OFT_Flags2, (cvVars->m_dwFlags2 | FLAG2_SPHEREPHYSICS) & ~FLAG2_ORIENTMOVEMENT, LTFALSE);\n#endif\n"),
        # an Alien bot climbs walls: a ladder's volume does not take hold of it (bots.cfg alienladder)
        ("alienladder", r"^(LTBOOL CharacterMovement::IsInContainerType\(int nContainerCode, int nSection\) const\n\{\n)",
         lambda m: m.group(1) + "#ifndef _CLIENTBUILD\n\t// @TAG: a ladder's volume does not take hold of an Alien bot\n"
                   "\t{\n\t\textern bool BotMgr_NoLadder(HOBJECT hChar);\n"
                   "\t\tif( nContainerCode == CC_LADDER && BotMgr_NoLadder(m_Vars.m_hObject) )\n"
                   "\t\t\treturn LTFALSE;\n\t}\n#endif\n"),
        # the AI's pounce (CMS_POUNCING) flies a fixed arc to its predicted point and stops there; a player's pounce
        # flies on under half gravity until it touches something: a bot's flies like a player's (BotMgr_PounceFlight).
        # Server build only; the touch handling (Touch_Notify_Pouncing: damage, stun, end) is unchanged
        ("botpounceflight", r"^(void CharacterMovementState_Pouncing\(CharacterMovement \*pMovement\)\n\{\n)",
         lambda m: m.group(1) + "#ifndef _CLIENTBUILD\n"
                   "\t// @TAG: a bot's pounce flies like a player's pounce jump\n"
                   "\t{\n\t\textern bool BotMgr_PounceFlight(CharacterMovement* pMovement);\n"
                   "\t\tif( pMovement->GetMovementState() == CMS_POUNCING && BotMgr_PounceFlight(pMovement) )\n"
                   "\t\t\treturn;\n\t}\n#endif\n"),
        # a bot facehugger's leap (CMS_FACEHUG runs this state's code too) flies the same way
        ("bothugflight",
         r"^\t\tif\( pMovement->GetMovementState\(\) == CMS_POUNCING && BotMgr_PounceFlight\(pMovement\) \)\n",
         lambda m: "\t\t// @TAG: also a bot facehugger's leap\n"
                   "\t\tif( (pMovement->GetMovementState() == CMS_POUNCING || pMovement->GetMovementState() == CMS_FACEHUG)\n"
                   "\t\t\t&& BotMgr_PounceFlight(pMovement) )\n"),
    ])

    print("AISenseSee.cpp")
    patch("ObjectDLL/AISenseSee.cpp", [
        ("include", r'^(#include "AISenseSee.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        # a bot sees a cloaked Predator as a player would, instead of the single-player AI's falloff (blind past
        # 250 units); BotMgr_CloakSeeFactor returns < 0 to keep the stock code (not a bot, alien or predator eyes)
        ("botseecloak", r"^(\t// Handle cloaked targets\.\n)",
         lambda m: "\t// @TAG: a bot sees a cloaked Predator as a player would\n"
                   "\t{\n"
                   "\t\tconst LTFLOAT fBotCloak = BotMgr_CloakSeeFactor(GetAIPtr()->m_hObject, hStimulus, fDistanceSqr);\n"
                   "\t\tif( fBotCloak >= 0.0f )\n"
                   "\t\t\treturn fRateMultiplier*fBotCloak;\n"
                   "\t}\n\n" + m.group(1)),
        # a bot notices a small target more slowly, as a person does (BotMgr_SizeSeeFactor, 1 = no change)
        ("botseesize", r"^(\t// avp2bots:botseecloak: a bot sees a cloaked Predator as a player would\n)",
         lambda m: "\t// @TAG: a bot notices a small target (chestburster, facehugger, a crouching human) more slowly\n"
                   "\tfRateMultiplier *= BotMgr_SizeSeeFactor(GetAIPtr()->m_hObject, hStimulus);\n\n" + m.group(1)),
        # a bot's sight passes over a spawn-protected player or bot (it cannot be hurt yet; bots.cfg spawnwatch)
        ("botspawnwatch",
         r"^(bool CAISenseSeeEnemy::IgnoreCharacter\(const CCharacter \* pChar\)\n\{\n)"
         r"\treturn !g_pCharacterMgr->AreEnemies\(\*pChar,\*GetAIPtr\(\)\);\n",
         lambda m: m.group(1) + "\t// @TAG: a bot does not go for someone still under spawn protection\n"
                   "\treturn !g_pCharacterMgr->AreEnemies(*pChar,*GetAIPtr())\n"
                   "\t\t|| BotMgr_SpawnWatch(GetAIPtr()->m_hObject, pChar->m_hObject);\n"),
    ])

    print("Weapon.cpp")
    patch("ObjectDLL/Weapon.cpp", [
        ("include", r'^(#include "Weapon.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        # every shot of every character (players too): a cloaked Predator that has just fired is seen by bots at
        # mid range, as its spear, disc or bolt shows a player where it is (BotMgr_CloakSeeFactor)
        ("botshotnote", r"^(\t// See if we need to turn off cloaking\n\tif\(m_pBarrelData->bDecloak && IsCharacter\(m_hOwner\)\)\n)",
         lambda m: "\tBotMgr_NoteShot(m_hOwner); // @TAG\n\n" + m.group(1)),
    ])

    print("MSP 2.4 client data")
    patch("ObjectDLL/GameServerShell.cpp", [
        ("mspinclude", r'^(#include "GameServerShell.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "MspClient.h" // @TAG\n'),
        # MSP 2.4 clients scramble their client data (0x88 bytes); unscramble it before anything reads it
        ("mspclient", r"^(LPBASECLASS CGameServerShell::OnClientEnterWorld\(HCLIENT hClient, void \*pClientData, uint32 clientDataLen\)\n\{\n\tif \(!hClient\) return LTNULL;\n)",
         lambda m: m.group(1) + "\tMsp_DecodeClientData(hClient, pClientData, clientDataLen); // @TAG\n"),
        ("msplen", r"^(\t\tif\(pClientData && \(clientDataLen) == (sizeof\(MPClientData\)\)\)\n)",
         lambda m: m.group(1) + " >= " + m.group(2)[:-1] + " // @TAG: MSP 2.4 clients send 0x88 bytes\n"),
    ])
    patch("ObjectDLL/MultiplayerMgr.cpp", [
        ("mspinclude", r'^(#include "MultiplayerMgr.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "MspClient.h" // @TAG\n'),
        ("msplen1", r"^(\s*if\()(nLength|nDataLength) == sizeof\(MPClientData\)\)\n",
         lambda m: m.group(1) + m.group(2) + " >= sizeof(MPClientData)) // @TAG: MSP 2.4 clients send 0x88 bytes\n"),
        ("msplen2", r"^(\s*if\()(nLength|nDataLength) == sizeof\(MPClientData\)\)\n",
         lambda m: m.group(1) + m.group(2) + " >= sizeof(MPClientData)) // @TAG: MSP 2.4 clients send 0x88 bytes\n"),
        ("msplen3", r"^(\s*if\()(nLength|nDataLength) == sizeof\(MPClientData\)\)\n",
         lambda m: m.group(1) + m.group(2) + " >= sizeof(MPClientData)) // @TAG: MSP 2.4 clients send 0x88 bytes\n"),
        ("msplen4", r"^(\s*if\()(nLength|nDataLength) == sizeof\(MPClientData\)\)\n",
         lambda m: m.group(1) + m.group(2) + " >= sizeof(MPClientData)) // @TAG: MSP 2.4 clients send 0x88 bytes\n"),
        ("msplen5", r"^(\s*if\()(nLength|nDataLength) == sizeof\(MPClientData\)\)\n",
         lambda m: m.group(1) + m.group(2) + " >= sizeof(MPClientData)) // @TAG: MSP 2.4 clients send 0x88 bytes\n"),
        ("msplen6", r"^(\s*if\()(nLength|nDataLength) == sizeof\(MPClientData\)\)\n",
         lambda m: m.group(1) + m.group(2) + " >= sizeof(MPClientData)) // @TAG: MSP 2.4 clients send 0x88 bytes\n"),
        # a name the server app can read (a line end in a name froze AvP2Serv.exe), whatever the client sent
        ("mspname", r"^(\s*)(memcpy\(&m_ClientData\[i\]\.m_Data, pData, sizeof\(MPClientData\)\);\n)",
         lambda m: m.group(1) + m.group(2) + m.group(1) + "Msp_SanitizeName(m_ClientData[i].m_Data.m_szName); // @TAG\n"),
    ])

    print("AIAttack.cpp")

    def side_step(var):
        return (r"^(\t\t\t\t)if\( pCurrentVolume && pCurrentVolume->ContainsWithNeighbor\(" + var
                + r", LTVector\(vMyDims\.x, 0, vMyDims\.z\) \) \)\n",
                lambda m: m.group(1) + "// @TAG: maps without AIVolumes (multiplayer bots): check the ground with the bot code\n"
                + m.group(1) + "if( (pCurrentVolume && pCurrentVolume->ContainsWithNeighbor(" + var
                + ", LTVector(vMyDims.x, 0, vMyDims.z) ))\n"
                + m.group(1) + "\t|| (!pCurrentVolume && g_pAIVolumeMgr->GetNumVolumes() == 0 && BotMgr_MoveDestOK(GetAIPtr(), "
                + var + ")) )\n")
    patch("ObjectDLL/AIAttack.cpp", [
        ("include", r'^(#include "AIAttack.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "AIVolumeMgr.h" // @TAG\n#include "BotMgr.h" // @TAG\n'),
        ("dodge",) + side_step("vDodgeDest"),
        ("backoff",) + side_step("vBackoffDest"),
        ("botcloak", r"^(\t\t\t\tif \(!GetAIPtr\(\)->GetTarget\(\)\.IsFullyVisible\(\))\)\n",
         lambda m: "\t\t\t\t// @TAG: a player sees a cloaked Predator's shimmer at close and mid range\n"
                   + m.group(1) + "\n\t\t\t\t\t&& !BotMgr_CanShootCloaked(GetAIPtr()->m_hObject, GetAIPtr()->GetTarget().GetObject()))\n"),
        ("botmelee", r"^(\t\tGetAIPtr\(\)->SetWeapon\( )m_AttackButes\.strMeleeWeapon\.c_str\(\)(, true\);\n)",
         lambda m: m.group(1) + "BotMgr_MeleeWeapon(GetAIPtr()->m_hObject, m_AttackButes.strMeleeWeapon.c_str())"
                   + m.group(2).rstrip("\n") + " // @TAG: the players' melee weapon for bots\n"),
        ("botmeleeenter", r"^(\tif\( \(target\.GetPosition\(\) - GetAIPtr\(\)->GetPosition\(\)\)\.MagSqr\(\) <= )"
                          r"m_AttackButes\.fEnterMeleeDist\*m_AttackButes\.fEnterMeleeDist \)\n",
         lambda m: "\t// @TAG: a Predator bot runs up to a target lying in a net with its blade (bots.cfg netplay)\n"
                   + m.group(1) + "BotMgr_MeleeDistSqr(GetAIPtr()->m_hObject, m_AttackButes.fEnterMeleeDist, false) )\n"),
        ("botmeleeexit", r"^(\t\tif\( \(target\.GetPosition\(\) - my_pos\)\.MagSqr\(\) > )"
                         r"m_AttackButes\.fExitMeleeDist\*m_AttackButes\.fExitMeleeDist \)\n",
         lambda m: "\t\t// @TAG: ... and stays on it while it lies there\n"
                   + m.group(1) + "BotMgr_MeleeDistSqr(GetAIPtr()->m_hObject, m_AttackButes.fExitMeleeDist, true) )\n"),
    ])

    print("AI.cpp (a projectile's reach)")
    patch("ObjectDLL/AI.cpp", [
        ("botprojrange", r"^(\t+)LTFLOAT\( m_pCurrentWeapon->GetBarrelData\(\)->nRangeSqr\)(, LTFALSE, pfDistanceSqr, pfDp, pvDir\);\n)",
         lambda m: m.group(1) + "// @TAG: a bot's net and remote bombs fly beyond their barrel's Range (300)\n" + m.group(1)
                   + "BotMgr_ProjRangeSqr(m_hObject, LTFLOAT( m_pCurrentWeapon->GetBarrelData()->nRangeSqr))" + m.group(2)),
    ])

    print("Door.h")
    patch("ObjectDLL/Door.h", [
        ("liftflags", r"^(        uint32\tGetState\(\)[^\n]*\n)",
         lambda m: m.group(1) + "        uint32\tBotStateFlags()\t\t\tconst\t{ return m_dwStateFlags; } // @TAG: bots.cfg lifts\n"),
    ])

    print("Door.cpp")
    patch("ObjectDLL/Door.cpp", [
        ("include", r'^(#include "Door.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("botdoor", r"^(void Door::Activate\(HOBJECT hObj\)\n\{\n\tif \(!hObj\) return;\n\n)\tLTBOOL bAIActivated = IsAI\(hObj\);\n",
         lambda m: m.group(1) + "\t// @TAG: bots open doors like players (only doors with ActivateTrigger set)\n"
                   "\tLTBOOL bAIActivated = IsAI(hObj) && !BotMgr_IsBot(hObj);\n"),
    ])

    print("AIActionMoveTo.cpp (ladder alignment)")
    patch("ObjectDLL/AIActionMoveTo.cpp", [
        ("ladderalign",
         r"^\t\tif\( GetAIPtr\(\)->GetMovement\(\)->GetMovementState\(\) == CMS_CLIMBING \)\n",
         lambda m: "\t\t// @TAG: in multiplayer (bots), get over the ladder's spot before climbing: generated stand points can\n"
                   "\t\t// be a body length from a shaft, under the floor above, and climbing on the way bumps the head there\n"
                   "\t\tif( GetAIPtr()->GetMovement()->GetMovementState() == CMS_CLIMBING\n"
                   "\t\t\t&& ( !g_pGameServerShell->GetGameType().IsMultiplayer() || m_vDest.Equals(m_vExitDest,1.0f)\n"
                   "\t\t\t\t|| rel_proj_dest.MagSqr() < 24.0f*24.0f ) )\n"),
    ])

    print("AIActionMoveTo.cpp (round a corner to the ladder)")
    patch("ObjectDLL/AIActionMoveTo.cpp", [
        # the ladder's spot lies round a corner of its frame: one axis at a time (bots.cfg ladderslide, BotMgr_LadderSlide)
        ("ladderslide",
         r"^(\t\t// Horizontal movement\.\n)(\t\tif\( rel_proj_dest\.Dot\( my_forward \) > horiz_epsilon \)\n(?=\t\t\{\n\t\t\tGetAIPtr\(\)->Forward\(\);\n\t\t\}\n\t\telse if\( rel_proj_dest\.Dot\( my_forward \) < -horiz_epsilon \)\n\t\t\{\n\t\t\tGetAIPtr\(\)->Reverse\(\);))",
         lambda m: m.group(1)
         + "\t\t// @TAG: round a corner of the ladder's frame, one axis at a time (bots.cfg ladderslide)\n"
         + "\t\textern bool BotMgr_LadderSlide(CAI* pAI, const LTVector& vRel, LTVector* pvWay);\n"
         + "\t\tLTVector slide_way;\n"
         + "\t\tif( BotMgr_LadderSlide(GetAIPtr(), rel_proj_dest, &slide_way) )\n"
         + "\t\t{\n\t\t\tGetAIPtr()->SnapTurn(slide_way);\n\t\t\tGetAIPtr()->Forward();\n\t\t\treturn;\n\t\t}\n"
         + m.group(2)),
    ])

    print("AIActionMoveTo.cpp (fire from a ladder)")
    patch("ObjectDLL/AIActionMoveTo.cpp", [
        # the ladder action cannot be interrupted and nothing fires during it: a bot shoots from the ladder as a
        # player does (bots.cfg ladderfire, BotMgr_LadderFire)
        ("ladderfire",
         r"^(void AIActionLadderTo::Update\(\)\n\{\n\t// Update should never happen if the action is done!\n\t_ASSERT\( !m_bDone \);\n)",
         lambda m: m.group(1)
         + "\n\t// @TAG: a bot on a ladder aims and fires at its target, as players do (bots.cfg ladderfire)\n"
         + "\t{\n\t\textern void BotMgr_LadderFire(CAI* pAI);\n\t\tBotMgr_LadderFire(GetAIPtr());\n\t}\n"),
        # a hatch across the ladder (the .nav's 'lx' lines): the bot presses Use on it from the ladder, holds still
        # clear of it while it moves, and ends the climb when it stays shut (bots.cfg ladderhatch, BotMgr_LadderHold)
        ("ladderhold",
         r"^(\t\tBotMgr_LadderFire\(GetAIPtr\(\)\);\n\t\}\n)",
         lambda m: m.group(1)
         + "\n\t// @TAG: a bot opens the hatch on its ladder's way and waits for it, as players do; the climb ends\n"
         + "\t// when it stays shut (bots.cfg ladderhatch)\n"
         + "\t{\n\t\textern int BotMgr_LadderHold(CAI* pAI, const LTVector& vLadderDest);\n"
         + "\t\tconst int nHold = BotMgr_LadderHold(GetAIPtr(), m_vLadderDest);\n"
         + "\t\tif( nHold == 2 )\n\t\t{\n\t\t\tm_bDone = LTTRUE;\n\t\t\treturn;\n\t\t}\n"
         + "\t\tif( nHold == 1 )\n\t\t{\n\t\t\tGetAIPtr()->GetMovement()->UpdateVelocity( 0.001f, CM_DIR_FLAG_ALL );\n\t\t\treturn;\n\t\t}\n\t}\n"),
    ])

    print("AI.cpp (zero-length clip)")
    patch("ObjectDLL/AI.cpp", [
        # CharacterMovementState_AIClip (the glide of AIActionWWJumpTo): a clip whose destination is where the alien
        # already is (a path recomputed while it stands at the last clip's end) divided 0 by 0 on its first frame:
        # the position and rotation became NaN for a frame (STATUS lines with pos=-nan(ind) around climbs)
        ("clipzero",
         r"^(void CharacterMovementState_AIClip\(CharacterMovement \*pMovement\)\n(?:.*\n)*?)\tconst LTFLOAT fPercent = fTimeDelta / fTotalTravelTime;\n",
         lambda m: m.group(1) + "\t// @TAG: a clip of no length is over at once (0 / 0 gave a NaN position for a frame)\n"
                   "\tconst LTFLOAT fPercent = fTotalTravelTime > 0.0001f ? fTimeDelta / fTotalTravelTime : 1.0f;\n"),
        # the same division in the jump glide (AIActionJumpTo)
        ("jumpzero",
         r"^(void CharacterMovementState_AIJump\(CharacterMovement \*pMovement\)\n(?:.*\n)*?)\tconst LTFLOAT fPercent = fTimeDelta / fTotalTravelTime;\n",
         lambda m: m.group(1) + "\t// @TAG: a jump of no length is over at once (0 / 0 gave a NaN position for a frame)\n"
                   "\tconst LTFLOAT fPercent = fTotalTravelTime > 0.0001f ? fTimeDelta / fTotalTravelTime : 1.0f;\n"),
        # ... whose end then faces along a flat direction of no length: keep the facing it has
        ("jumpzerorot",
         r"^(\t\tvDir\.y = 0\.0f;\n)(\t\tpMath->AlignRotation\(rRot, vDir, vUp\);\n\t\tpMovement->SetRot\(rRot\);\n)",
         lambda m: m.group(1) + "\t\tif( vDir.MagSqr() > 0.01f ) // @TAG: no facing from a jump of no length\n\t\t{\n"
                   + m.group(2).replace("\t\t", "\t\t\t") + "\t\t}\n"),
        # both glides end where they should, but with the speed of their last step (measured 550 to 3000 units/s): with
        # no floor right there the bot flew on, off the ledge or wall it had reached (bots.cfg glidestop)
        ("jumpstop",
         r"^(void CharacterMovementState_AIJump\(CharacterMovement \*pMovement\)\n(?:.*\n)*?\t\tpMovement->SetPos\(cvVars->m_vDestination\);\n)",
         lambda m: m.group(1) + "\t\tif( BotMgr_GlideStop(hObject) ) // @TAG: a bot's jump ends without the speed of its last step\n"
                   "\t\t\tpMovement->SetVelocity(LTVector(0.0f, 0.0f, 0.0f));\n"),
        ("glidedims",
         r"^(void CharacterMovementState_AIClip\(CharacterMovement \*pMovement\)\n(?:.*\n)*?\tpMovement->SetObjectFlags\(OFT_Flags2, dwFlags2, LTFALSE\);\n)",
         lambda m: m.group(1) + "\tif( cbButes->m_bWallWalk && BotMgr_GlideDims(hObject) ) // @TAG: the wall walker's size from the start: at the end it pushed a bot off the wall\n"
                   "\t\tpMovement->SetObjectDims(CM_DIMS_WALLWALK, LTNULL, LTTRUE);\n"),
        ("clipstop",
         r"^(void CharacterMovementState_AIClip\(CharacterMovement \*pMovement\)\n(?:.*\n)*?\t\tpMovement->SetRot\(cvVars->m_rDestination\);\n)",
         lambda m: m.group(1) + "\t\tif( BotMgr_GlideStop(hObject) ) // @TAG: nor does a bot's glide onto a wall or a ledge\n"
                   "\t\t\tpMovement->SetVelocity(LTVector(0.0f, 0.0f, 0.0f));\n"),
        # the water it came out of is that of the frame before (bots.cfg clipwet)
        ("clipwet",
         r"^(void CharacterMovementState_AIClip\(CharacterMovement \*pMovement\)\n(?:.*\n)*?)\t\tif\(pMovement->IsInLiquidContainer\(CM_CONTAINER_MID\)\)\n",
         lambda m: m.group(1) + "\t\tif( BotMgr_ClipWet(hObject, pMovement->IsInLiquidContainer(CM_CONTAINER_MID) != LTFALSE) ) // @TAG: where it ends, not where it was\n"),
    ])

    print("PickupObject.h / .cpp")
    patch("ObjectDLL/PickupObject.h", [
        ("friend", r"^(class PickupObject : public GameBase\n\{\n\tpublic:\n)",
         lambda m: m.group(1) + "\t\tfriend struct BotPickupAccess; // @TAG: bots look up health and armor pickups\n"),
    ])
    patch("ObjectDLL/PickupObject.cpp", [
        ("include", r'^(#include "PickupObject.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("botpickup", r"^\tif\(m_puButes\.m_bPlayerOnly\)\n\t\{\n\t\tif\(!IsPlayer\(hSender\)\)\n",
         lambda m: "\t// @TAG: Marine bots take health and armor like players do (other pickups stay for players)\n"
                   "\tif(m_puButes.m_bPlayerOnly)\n\t{\n"
                   "\t\tif(!IsPlayer(hSender) && !BotMgr_CanTakePickup(hSender, m_puButes.m_szMessage))\n"),
    ])

    print("BodyProp.cpp (lifecycle)")
    patch("ObjectDLL/BodyProp.cpp", [
        ("include", r'^(#include "BodyProp.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("botcburstanim",
         r"^\t\t\t\tif\(m_hFaceHugger && !IsAI\(m_hFaceHugger\)\)\n",
         lambda m: "\t\t\t\t// @TAG: a bot facehugger goes on to the chestburst like a player's (other AI are removed)\n"
                   "\t\t\t\tif(m_hFaceHugger && (!IsAI(m_hFaceHugger) || BotMgr_IsBot(m_hFaceHugger)))\n"),
        ("botcburst",
         r"^\t\tif\(m_hFaceHugger && !IsAI\(m_hFaceHugger\)\)\n",
         lambda m: "\t\t// @TAG: a bot's chestburst: BotMgr replaces the hugger with a chestburster bot on this body\n"
                   "\t\tif(m_hFaceHugger && BotMgr_OnChestburst(m_hFaceHugger, m_hObject, m_nCharacterSet))\n"
                   "\t\t{\n\t\t}\n\t\telse if(m_hFaceHugger && !IsAI(m_hFaceHugger))\n"),
    ])

    print("BodyProp.h (feeding)")
    patch("ObjectDLL/BodyProp.h", [
        # alien bots feed on bodies like alien players: BotMgr reads when a body started dying (it stops healing at
        # its fade-out) and whether it is a severed limb
        ("friend", r"^(class BodyProp : public Prop\n\{\n\tpublic:\n)",
         lambda m: m.group(1) + "\t\tfriend struct BotBodyAccess; // @TAG: alien bots pick bodies to feed on\n"),
    ])

    print("Turret.cpp (a turret that cannot be destroyed, with its gun shot off)")
    patch("ObjectDLL/Turret.cpp", [
        # it did itself infinite damage, which its dead gun answered with 'destroyed', which did it again: the server
        # froze in one tick (UMP3 weyland_loi, 1 match in 8)
        ("turretloop", r"^\tif\( !m_damage\.IsDead\(\) \)\n(?=\t\{\n\t\tDamageStruct damage;)",
         lambda m: "\tif( !m_damage.IsDead() && m_damage.GetCanDamage() && !m_damage.GetNeverDestroy() ) // @TAG: endless loop\n"),
    ])

    print("AIButeMgr.h")
    patch("ObjectDLL/AIButeMgr.h", [
        # AIs keep pointers to their weapon's entry. A map's own AIs have theirs before the bots' weapons are added:
        # a vector moved the table under them (sk_valleyofdeath crashed in CAI::FireWeapon), a deque does not
        ("weapontable", r"^(\t\ttypedef std::)vector(<AIWBM_AIWeapon> WeaponList;)\n",
         lambda m: m.group(1) + "deque" + m.group(2) + " // @TAG: AddWeapon must not move the entries\n"),
        ("weapontableinc", r"^(#include <vector>\n)(?=#include <string>)",
         lambda m: m.group(1) + "#include <deque> // @TAG\n"),
        ("addweapon",
         r"^(\tprotected :\n\n\t\tvoid SetAIWeapon\(uint32 iTemplate, const std::string & szTagName\);\n)",
         lambda m: "\t\t// @TAG: registers an AI weapon at runtime (the bots' multiplayer weapons) without touching\n"
                   "\t\t// the attribute files, which the server checks against the clients'. Returns its id.\n"
                   "\t\tint AddWeapon(const AIWBM_AIWeapon & weapon)\n\t\t{\n"
                   "\t\t\tm_TagNames.push_back(weapon.Name + \"_AIWeapon\");\n"
                   "\t\t\tm_aWeapons.push_back(weapon);\n"
                   "\t\t\treturn (int)m_aWeapons.size() - 1;\n\t\t}\n\n" + m.group(1)),
    ])

    reply_code = ("\t\t\tif(szBotReply[0])\n\t\t\t{\n"
                  "\t\t\t\tHMESSAGEWRITE hBotReply = g_pLTServer->StartMessage(@TO, MID_MPMGR_MESSAGE);\n"
                  "\t\t\t\thBotReply->WriteDWord(-1);\n"
                  "\t\t\t\thBotReply->WriteString(szBotReply);\n"
                  "\t\t\t\tg_pLTServer->EndMessage(hBotReply);\n"
                  "\t\t\t\tg_pLTServer->CPrint(\"%s\", szBotReply);\n\t\t\t}\n")
    print("MultiplayerMgr.cpp")
    patch("ObjectDLL/MultiplayerMgr.cpp", [
        ("include", r'^(#include "MultiplayerMgr.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("servercommand", r'^(\tif\(!_strnicmp\(szMsg, "lifecycle", 9\)\)\n)',
         lambda m: "\t// @TAG: bot administration commands (addbot, removebot, bots, botcount, botreload, bothelp)\n"
                   "\t{\n\t\tchar szBotReply[256];\n\t\tif(BotMgr_Command(szMsg, szBotReply, sizeof(szBotReply)))\n\t\t{\n"
                   + reply_code.replace("@TO", "(bFromMsg && senderID >= 0 && senderID < MAX_CLIENTS) ? "
                                                "m_ClientData[senderID].m_hClient : LTNULL")
                   + "\t\t\treturn LTTRUE;\n\t\t}\n\t}\n\n" + m.group(1)),
        ("firstworldinc", r'^(#include "BotMgr.h" // avp2bots:include\n)',
         lambda m: m.group(1) + '#include "FirstWorld.h" // @TAG\n'),
        ("firstworld",
         r"^(\t\t\t// Load the level\.\n)(\t\t\tLTRESULT res = LoadLevel\( m_GameInfo\.m_szLevels\[m_nCurrentLevel\] \);\n)",
         lambda m: m.group(1) + "\t\t\t// @TAG: under the server program's engine lock, which it takes for every command but this one\n"
                   "\t\t\tFirstWorldLock engineLock;\n" + m.group(2)),
        ("consolecommand",
         r"^(\t\tcase SERVERSHELL_MESSAGE:\n\t\t\{\n\t\t\tchar szMsg\[256\];\n\t\t\tmemStream\.read\(szMsg, 256\);\n)",
         lambda m: m.group(1) + "\t\t\t// @TAG: \"/<bot command>\" typed in the dedicated server window\n"
                   "\t\t\tif(szMsg[0] == '/')\n\t\t\t{\n\t\t\t\tchar szBotReply[256];\n"
                   "\t\t\t\tif(BotMgr_Command(szMsg + 1, szBotReply, sizeof(szBotReply)))\n\t\t\t\t{\n"
                   + reply_code.replace("@TO", "LTNULL").replace("\t\t\t", "\t\t\t\t\t", 1).replace("\n\t\t\t", "\n\t\t\t\t\t")
                   + "\t\t\t\t\tbreak;\n\t\t\t\t}\n\t\t\t}\n"),
        ("mspatchkey", r'^(\tSendResponseInfo\("hostname", szName\);\n)',
         lambda m: "\t// @TAG: Master Server Patch 2.4 clients hide servers that do not report this key\n"
                   "\t// (JoinVersionFilter); the MSP server code sends it right before the host name.\n"
                   + MSPATCH_CODE + m.group(1)),
    ])

    print("Destructible.cpp")
    patch("ObjectDLL/Destructible.cpp", [
        ("include", r'^(#include "Destructible.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("teamdamage",
         r"^(\t\t\t\tif\(g_pGameServerShell->GetMultiplayerMgr\(\)->ClientsOnSameTeam\(hClient1, hClient2\)\)\n"
         r"\t\t\t\t\{\n\t\t\t\t\tdamage\.fDamage = fDamage = 0\.0f;\n\t\t\t\t\}\n\t\t\t\}\n)",
         lambda m: m.group(1)
         + "\t\t\t// @TAG: the same rule between a bot and a teammate (bots are not clients)\n"
         + "\t\t\telse if(BotMgr_TeamDamageBlocked(m_hObject, hDamager))\n"
         + "\t\t\t{\n\t\t\t\tdamage.fDamage = fDamage = 0.0f;\n\t\t\t}\n"),
        ("dmglog",
         r"^(\t// See if we should actually process damage\.\.\.\n)",
         lambda m: "\t// @TAG: damage done by bots, for balance analysis (bots.cfg debug only)\n"
                   "\tif(g_pGameServerShell->GetGameType().IsMultiplayer())\n"
                   "\t\tBotMgr_OnDamage(m_hObject, hDamager, fDamage, (int)damage.eType);\n\n" + m.group(1)),
        ("doorcrush",
         r"^(\t// avp2bots:dmglog: )",
         lambda m: "\t// @TAG: a swinging door does not kill the bot that opened it or the ones behind it (bots.cfg doorcrush)\n"
                   "\tif(damage.eType == DT_CRUSH && BotMgr_DoorCrushIgnored(m_hObject, hDamager))\n"
                   "\t\tdamage.fDamage = fDamage = 0.0f;\n\n" + m.group(1)),
        ("botkill",
         r"^(\tif\(hDamager\)\n\t\tpKiller = IsPlayer\(hDamager\) \? )",
         lambda m: "\t// @TAG: a player killed by a bot is not a suicide; the kill is scored for the bot's side\n"
                   "\tif(hDamager && pVictim && BotMgr_PlayerKilledByBot(pVictim->GetClient(), hDamager))\n"
                   "\t\treturn;\n\n" + m.group(1)),
        ("botkillgone",
         r"^([ \t]*CPlayerObj\* pKiller = LTNULL;\n)",
         lambda m: m.group(1)
                   + "\n\t// @TAG: nor one killed by the shot or the fire of a bot that is dead itself (bots.cfg ghostkills)\n"
                   "\tif(pVictim && BotMgr_PlayerKilledByGone(pVictim->GetClient(), m_hObject, hDamager, (int)m_eLastDamageType))\n"
                   "\t\treturn;\n"),
    ])

    print("MultiplayerMgr.cpp (game info)")
    patch("ObjectDLL/MultiplayerMgr.cpp", [
        ("gameinforows",
         r"^\thWrite->WriteByte\(m_nClients\);\n",
         lambda m: "\t// @TAG: bot scoreboard rows (option 'scoreboard'): players + rows stay within the clients' table\n"
                   "\tconst int nBotRows = BotMgr_ScoreRowsForJoiner(MAX_CLIENTS - 1 - (int)m_nClients);\n"
                   "\thWrite->WriteByte((uint8)(m_nClients + nBotRows));\n"),
        ("gameinfowrite",
         r"^(\tif\(m_nServerController != 0xFF\)\n\t\thWrite->WriteDWord\(m_ClientData\[m_nServerController\]\.m_nClientID\);\n)",
         lambda m: "\tBotMgr_WriteScoreRows(hWrite, nBotRows); // @TAG\n\n" + m.group(1)),
    ])

    print("MultiplayerMgr.cpp (end conditions)")
    patch("ObjectDLL/MultiplayerMgr.cpp", [
        ("dmlimits", r"^(LTBOOL MultiplayerMgr::CheckEndConditions_DM\(\)\n\{\n)",
         lambda m: m.group(1)
         + "\t// @TAG: with bot scoreboard rows (option 'scoreboard'), a bot reaching the frag or score limit\n"
         + "\t// ends the round like a player would\n"
         + "\tif(BotMgr_RowReachedLimit((m_GameInfo.m_nEndConditionFlags & MP_END_CONDITION_FRAGS) ? (int)(int16)m_GameInfo.m_nFragLimit : -1,\n"
         + "\t\t(m_GameInfo.m_nEndConditionFlags & MP_END_CONDITION_SCORE) ? (int)(int16)m_GameInfo.m_nScoreLimit : -1))\n"
         + "\t\treturn LTTRUE;\n\n"),
    ])

    # Evac (Update_Evac, MID_MPMGR_START_GAME): bots are defenders and attackers with lives, and a defender bot in the
    # evac zone counts like a player there
    # prod Hunt crash 2026-11-16 15:20 UTC: AV read 0x38 in AICombatGoal::IsMoreDangerous (FindNewTarget <- AttackGoal::
    # GetBid): a damager holding no current weapon (a character between weapons or respawning) -> GetCurWeapon() == NULL
    print("AICombatGoal.cpp (null weapon)")
    patch("ObjectDLL/AICombatGoal.cpp", [
        ("dangerweapon",
         r"^(\t\tpAttachedWeapon = dynamic_cast<CAttachmentWeapon\*>\(pAttach->GetRightHand\(\)\.GetAttachment\(\)\);\n)"
         r"\t\tif \(pAttachedWeapon\)\n\t\t\{\n"
         r"\t\t\tconst AMMO \* pAmmo = pAttachedWeapon->GetWeapons\(\)->GetCurWeapon\(\)->GetAmmoData\(\);\n",
         lambda m: m.group(1)
         + "\t\t// @TAG: a damager between weapons (or respawning) has no current weapon: use the last damage\n"
         + "\t\tCWeapon * pCurWeapon = (pAttachedWeapon && pAttachedWeapon->GetWeapons()) ? pAttachedWeapon->GetWeapons()->GetCurWeapon() : LTNULL;\n"
         + "\t\tconst AMMO * pAmmo = pCurWeapon ? pCurWeapon->GetAmmoData() : LTNULL;\n"
         + "\t\tif (pAmmo)\n\t\t{\n"),
        ("include", r'^(#include "AICombatGoal.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        # FindNewTarget's damage rule: the AI changes target at most every TargetDelay (5 s) and only to a damager
        # whose weapon is nominally stronger than the strongest one that ever hurt it (m_hTopDamager, never reset
        # during a fight): a bot brought into a fight by one attacker never turned on a second one with an equal
        # weapon (players: "Human bot completely ignored them and their attack, staying focused on me")
        ("bothurt",
         r"^(\t// If damaged by someone else, consider switching targets\n)",
         lambda m: "\t// @TAG: a bot turns on the enemy that is hurting it by a player's rule (bots.cfg hurtswitch)\n"
                   "\tif( BotMgr_HurtSwitch(GetAIPtr()->m_hObject) )\n\t{\n"
                   "\t\tLTVector vHurtPos;\n"
                   "\t\tHOBJECT hHurt = BotMgr_HurtTarget(GetAIPtr(), &vHurtPos);\n"
                   "\t\tif( hHurt )\n"
                   "\t\t\treturn NewTarget(hHurt, vHurtPos, NewTarget::Damage);\n"
                   "\t\treturn NewTarget();\n\t}\n\n" + m.group(1)),
    ])

    # CAI::ProcessDamageMsg: the single-player "damage fear" (InfluenceSelfDamage 1.5, InfluenceFearDuration
    # [0.75, 3]): a hit worth a share p of the health left starts it with probability 1.5 p, and AttackGoal's Fear
    # state then drops its aim (LookAt(NULL)) and runs CAIStrategyRetreat, which needs AI nodes: on a multiplayer
    # map the bot stands there without aiming or firing until the timer ends (players: "when you hit them they
    # stop and stare"). Players have no such thing.
    print("AI.cpp (no damage fear)")
    patch("ObjectDLL/AI.cpp", [
        ("botnofear",
         r"^(\t\tif \(\(GetHitPoints\(\) > 0\.0f\) && m_tmrDamageFear\.Stopped\(\)) \)\n",
         lambda m: "\t\t// @TAG: no single-player damage fear for bots (bots.cfg nofear)\n"
                   + m.group(1) + " && !BotMgr_NoFear(m_hObject) )\n"),
    ])

    print("MultiplayerMgr.cpp (evac)")
    patch("ObjectDLL/MultiplayerMgr.cpp", [
        ("evaccount",
         r"^(void MultiplayerMgr::Update_Evac\(\)\n\{\n\t// Count the number of defenders and attackers in the level\n"
         r"\tint nDefenders = NumberOfClass\(m_GameInfo\.m_nTM_DefenderRace, LTTRUE\);\n"
         r"\tint nAttackers = NumberOfClass\(m_GameInfo\.m_nTM_AttackerRace, LTTRUE\);\n)",
         lambda m: m.group(1) + "\t// @TAG: bots are defenders and attackers too\n"
                   "\tnDefenders += BotMgr_EvacCount(0);\n\tnAttackers += BotMgr_EvacCount(1);\n"),
        ("evacstartcount",
         r"^(\t\t\t\t\t// Make sure the number of defenders and attackers is ok\.\.\.\n"
         r"\t\t\t\t\tint nDefenders = NumberOfClass\(m_GameInfo\.m_nTM_DefenderRace, LTTRUE\);\n"
         r"\t\t\t\t\tint nAttackers = NumberOfClass\(m_GameInfo\.m_nTM_AttackerRace, LTTRUE\);\n)",
         lambda m: m.group(1) + "\t\t\t\t\t// @TAG: bots are defenders and attackers too (Evac; 0 in Overrun)\n"
                   "\t\t\t\t\tnDefenders += BotMgr_EvacCount(0);\n\t\t\t\t\tnAttackers += BotMgr_EvacCount(1);\n"),
        ("evacstart",
         r"^(\t\t\t\t\t\t// Set the new state\n\t\t\t\t\t\tm_nServerSubState = MPMGR_SUBSTATE_TM_GOING;\n"
         r"\t\t\t\t\t\tm_fStartTime = g_pLTServer->GetTime\(\);\n)",
         lambda m: m.group(1) + "\t\t\t\t\t\tBotMgr_EvacStart(); // @TAG: the bots' lives, and they spawn\n"),
        ("evacround",
         r"^(\t\t\t\t// Put us back in normal mode\n\t\t\t\tm_nServerSubState = MPMGR_SUBSTATE_TM_GOING;\n"
         r"\t\t\t\tm_nEvacState = 0;\n)",
         lambda m: m.group(1) + "\t\t\t\tBotMgr_EvacStart(); // @TAG: the bots' lives back, and they respawn for the new round\n"),
        # the game starts only from the loop over the connected clients: with nobody in, bots never played
        ("evacbotstart",
         r"(?s)(void MultiplayerMgr::Update_Evac\(\).*?)(\n\t\}\n\t// Handle waiting on the next round\.\.\.\n)",
         lambda m: m.group(1)
         + "\n\n\t\t// @TAG: no player in: the bots start the game themselves after the same delay\n"
           "\t\tif(!m_nClients && bCanStart)\n\t\t{\n\t\t\tif(!m_fMiscTime)\n\t\t\t\tm_fMiscTime = g_pLTServer->GetTime();\n"
           "\t\t\tif(g_pLTServer->GetTime() - m_fMiscTime >= MPMGR_ROUND_START_DELAY)\n"
           "\t\t\t\tOnMessage(LTNULL, MID_MPMGR_START_GAME, LTNULL);\n\t\t}"
         + m.group(2)),
        # "the game is over if an entire team quits": a team of bots has not quit
        ("evacend",
         r"(?s)(LTBOOL MultiplayerMgr::CheckEndConditions_Evac\(\)\n\{\n.*?"
         r"\tint nAttackers = NumberOfClass\(m_GameInfo\.m_nTM_AttackerRace, LTTRUE\);\n)",
         lambda m: m.group(1) + "\t// @TAG: bots are defenders and attackers too\n"
                   "\tnDefenders += BotMgr_EvacCount(0);\n\tnAttackers += BotMgr_EvacCount(1);\n"),
        ("evacalive",
         r"^(\t\t// Check the number of people in the Evac zone here\.\.\.\n\t\tint nEvacAmount = 0;\n)",
         lambda m: "\t\t// @TAG: bots with lives left count as alive, and a defender bot in the zone as a player there\n"
                   "\t\tnDefendersAlive += BotMgr_EvacAlive(0);\n\t\tnAttackersAlive += BotMgr_EvacAlive(1);\n\n"
                   + m.group(1) + "\t\tnEvacAmount += BotMgr_EvacInZone(); // avp2bots:evaczone\n"),
    ])

    # Overrun (Update_Overrun; MID_MPMGR_START_GAME is shared with Evac: hooks 'evacstartcount', 'evacstart'): bots are
    # defenders and attackers with lives, as in Evac; the round's survivors score (BotMgr_OverrunRoundEnd)
    print("MultiplayerMgr.cpp (overrun)")
    patch("ObjectDLL/MultiplayerMgr.cpp", [
        ("ovrcount",
         r"^(void MultiplayerMgr::Update_Overrun\(\)\n\{\n\t// Count the number of defenders and attackers in the level\n"
         r"\tint nDefenders = NumberOfClass\(m_GameInfo\.m_nTM_DefenderRace, LTTRUE\);\n"
         r"\tint nAttackers = NumberOfClass\(m_GameInfo\.m_nTM_AttackerRace, LTTRUE\);\n)",
         lambda m: m.group(1) + "\t// @TAG: bots are defenders and attackers too\n"
                   "\tnDefenders += BotMgr_EvacCount(0);\n\tnAttackers += BotMgr_EvacCount(1);\n"),
        # the game starts only from the loop over the connected clients: with nobody in, bots never played
        ("ovrbotstart",
         r"(?s)(void MultiplayerMgr::Update_Overrun\(\).*?)(\n\t\}\n\t// Handle waiting on the next round\.\.\.\n)",
         lambda m: m.group(1)
         + "\n\n\t\t// @TAG: no player in: the bots start the game themselves after the same delay\n"
           "\t\tif(!m_nClients && bCanStart)\n\t\t{\n\t\t\tif(!m_fMiscTime)\n\t\t\t\tm_fMiscTime = g_pLTServer->GetTime();\n"
           "\t\t\tif(g_pLTServer->GetTime() - m_fMiscTime >= MPMGR_ROUND_START_DELAY)\n"
           "\t\t\t\tOnMessage(LTNULL, MID_MPMGR_START_GAME, LTNULL);\n\t\t}"
         + m.group(2)),
        ("ovrround",
         r"(?s)(void MultiplayerMgr::Update_Overrun\(\).*?\t\t\t\t// Put us back in normal mode\n"
         r"\t\t\t\tm_nServerSubState = MPMGR_SUBSTATE_TM_GOING;\n)",
         lambda m: m.group(1) + "\t\t\t\tBotMgr_EvacStart(); // @TAG: the bots' lives back, and they respawn for the new round\n"),
        ("ovralive",
         r"(?s)(void MultiplayerMgr::Update_Overrun\(\).*?\t\t\t\telse\n\t\t\t\t\tnAttackersAlive\+\+;\n\t\t\t\}\n\t\t\}\n)",
         lambda m: m.group(1) + "\t\t// @TAG: bots with lives left count as alive\n"
                   "\t\tnDefendersAlive += BotMgr_EvacAlive(0);\n\t\tnAttackersAlive += BotMgr_EvacAlive(1);\n"),
        ("ovrscore",
         r"(?s)(void MultiplayerMgr::Update_Overrun\(\).*?)(\t\t\t// Handle the scoring\.\.\.\n)",
         lambda m: m.group(1) + "\t\t\tBotMgr_OverrunRoundEnd(nDefendersAlive > 0); // @TAG: the winning team's surviving bots score too\n"
                   + m.group(2)),
        # "the game is over if an entire team quits": a team of bots has not quit
        ("ovrend",
         r"(?s)(LTBOOL MultiplayerMgr::CheckEndConditions_Overrun\(\)\n\{\n.*?"
         r"\tint nAttackers = NumberOfClass\(m_GameInfo\.m_nTM_AttackerRace, LTTRUE\);\n)",
         lambda m: m.group(1) + "\t// @TAG: bots are defenders and attackers too\n"
                   "\tnDefenders += BotMgr_EvacCount(0);\n\tnAttackers += BotMgr_EvacCount(1);\n"),
    ])

    print("MultiplayerMgr.cpp (survivor)")
    patch("ObjectDLL/MultiplayerMgr.cpp", [
        ("survcount",
         r"^(\tint nMutants = NumberOfClass\(m_GameInfo\.m_nSurv_MutateRace, LTTRUE\);\n)",
         lambda m: m.group(1)
         + "\t// @TAG: bots play Survivor too: count them as survivors / mutants and as participants\n"
         + "\tnSurvivors += BotMgr_SurvivorCount(0);\n"
         + "\tnMutants += BotMgr_SurvivorCount(1);\n"
         + "\tconst int nSurvClients = (int)m_nClients + BotMgr_SurvivorCount(0) + BotMgr_SurvivorCount(1);\n"),
        ("survclients1",
         r"^(\t\t// Make sure the sub state is set properly\n)\t\tif\(m_nClients < 2\)\n(\t\t\{\n\t\t\tm_nServerSubState = MPMGR_SUBSTATE_NONE;\n\t\t\}\n\t\telse if\(nMutants < 1\)\n)",
         lambda m: m.group(1) + "\t\tif(nSurvClients < 2) // @TAG\n" + m.group(2)),
        ("survclients2",
         r"^\t\t\t\(\(m_nClients > 1\) && \(nMutants > 0\) && \(nSurvivors < 1\)\)\)\n",
         lambda m: "\t\t\t((nSurvClients > 1) && (nMutants > 0) && (nSurvivors < 1))) // @TAG\n"),
        ("survround",
         r"^(\t\t\t\t\t\tChangeClientClass\(m_ClientData\[i\]\.m_hClient, m_GameInfo\.m_nSurv_SurvivorRace, LTFALSE\);\n"
         r"\t\t\t\t\t\}\n\n\t\t\t\t\tm_ClientData\[i\]\.m_nNextClass = -1;\n\t\t\t\t\tm_ClientData\[i\]\.m_nConsecutiveFrags = 0;\n"
         r"\t\t\t\t\}\n\t\t\t\}\n)",
         lambda m: m.group(1) + "\n\t\t\t// @TAG: the bots become survivors again for the new round\n"
                   "\t\t\tBotMgr_SurvivorNewRound(bLastRound);\n"),
        ("survlimits",
         r"^(LTBOOL MultiplayerMgr::CheckEndConditions_Survivor\(\)\n\{\n)",
         lambda m: m.group(1)
         + "\t// @TAG: with bot scoreboard rows, a bot reaching the score limit ends the map like a player would\n"
         + "\tif(BotMgr_RowReachedLimit(-1, (m_GameInfo.m_nEndConditionFlags & MP_END_CONDITION_SCORE) ? "
           "(int)(int16)m_GameInfo.m_nScoreLimit : -1))\n\t\treturn LTTRUE;\n\n"),
    ])

    print("MultiplayerMgr.cpp (hunt)")
    patch("ObjectDLL/MultiplayerMgr.cpp", [
        ("huntjoin",
         r"^(\t\t\tint nPrey = NumberOfClass\(m_GameInfo\.m_nHunt_PreyRace, LTTRUE\);\n)",
         lambda m: m.group(1) + "\t\t\t// @TAG: bots are hunters and prey too\n"
                   "\t\t\tnHunters += BotMgr_RoleCount(0);\n\t\t\tnPrey += BotMgr_RoleCount(1);\n"),
        ("huntcount",
         r"^(void MultiplayerMgr::Update_Hunt\(\)\n\{\n\t// Count the number of hunters and prey in the level\n"
         r"\tint nHunters = NumberOfClass\(m_GameInfo\.m_nHunt_HunterRace, LTTRUE\);\n"
         r"\tint nPrey = NumberOfClass\(m_GameInfo\.m_nHunt_PreyRace, LTTRUE\);\n)",
         lambda m: m.group(1) + "\t// @TAG: bots are hunters and prey too\n"
                   "\tnHunters += BotMgr_RoleCount(0);\n\tnPrey += BotMgr_RoleCount(1);\n"
                   "\tconst int nHuntClients = (int)m_nClients + BotMgr_RoleCount(0) + BotMgr_RoleCount(1);\n"),
        ("huntdest",
         r"^\tint nDestHunters = m_nClients / \(m_GameInfo\.m_nHunt_Ratio \+ 1\);\n",
         lambda m: "\tint nDestHunters = nHuntClients / (m_GameInfo.m_nHunt_Ratio + 1); // @TAG\n"),
        ("huntbalance",
         r"^\tif\(nHunters < nDestHunters\)\n",
         lambda m: "\t// @TAG: rebalance with a bot when one can move, so people are not switched for the bots' sake\n"
                   "\tif(BotMgr_HuntBalance(nHunters - nDestHunters))\n\t{\n\t}\n\telse if(nHunters < nDestHunters)\n"),
        ("huntlimits",
         r"^(LTBOOL MultiplayerMgr::CheckEndConditions_Hunt\(\)\n\{\n)",
         lambda m: m.group(1)
         + "\t// @TAG: with bot scoreboard rows, a bot at the frag limit ends the map like a player would\n"
         + "\tif(BotMgr_RowReachedLimit((m_GameInfo.m_nEndConditionFlags & MP_END_CONDITION_FRAGS) ? "
           "(int)(int16)m_GameInfo.m_nFragLimit : -1, -1))\n\t\treturn LTTRUE;\n\n"),
    ])

    print("MultiplayerMgr.cpp (server list)")
    patch("ObjectDLL/MultiplayerMgr.cpp", [
        ("listnum", r'^\tSendResponseInfo\("numplayers", m_nClients\);\n',
         lambda m: "\t// @TAG: option 'listbots': bots count as players in the server list (never filling the last slot)\n"
                   "\tSendResponseInfo(\"numplayers\", m_nClients + BotMgr_ListedBots(m_nClients, m_GameInfo.m_nPlayerLimit));\n"),
        ("listplayers",
         r"^(\t\t\tnClient\+\+;\n\t\t\}\n\t\}\n)(\n\treturn TRUE;\n\}\n)",
         lambda m: m.group(1)
         + "\n\t// @TAG: option 'listbots': the listed bots after the players (same count as numplayers)\n"
         + "\tconst int nBots = BotMgr_ListedBots(m_nClients, m_GameInfo.m_nPlayerLimit);\n"
         + "\tfor(int b = 0; b < nBots; b++, nClient++)\n\t{\n"
         + "\t\tsprintf(sPlayer, \"player_%i\", nClient);\n"
         + "\t\tSendResponseInfo(sPlayer, const_cast<char*>(BotMgr_ListedBotName(b)));\n"
         + "\t\tsprintf(sRace, \"race_%i\", nClient);\n"
         + "\t\tSendResponseInfo(sRace, BotMgr_ListedBotRace(b));\n"
         + "\t\tsprintf(sPing, \"ping_%i\", nClient);\n"
         + "\t\tSendResponseInfo(sPing, 1);\n\t}\n"
         + m.group(2)),
    ])

    print("GameSpyMgr.cpp")
    patch("../LT2/lithshared_src/gamespymgr/GameSpyMgr.cpp", [
        ("sierraup",
         r"^(\tFILE\* pFile = fopen\(\"SierraUp\.cfg\", \"r\"\);\n\n)\twhile \(fgets\(sLine, 256, pFile\)\)\n",
         lambda m: m.group(1) + "\t// @TAG: without SierraUp.cfg (minimal server copies) the retail code crashed here\n"
                   "\twhile (pFile && fgets(sLine, 256, pFile))\n"),
        ("sierraupclose",
         r"^(\t\t\tAddDirServer\(sAddr\);\n\t\t\}\n\t\}\n)",
         lambda m: m.group(1) + "\tif (pFile) fclose(pFile); // @TAG\n"),
        ("mspmaster", r'^(\t)m_sGameSpyAddr\.Format\("master%i\.gamespy\.com", nGameLoc\);\n',
         lambda m: m.group(1) + "// @TAG: heartbeat to the Master Server Patch master server, like the MSP server code\n"
                   + m.group(1) + "// (GameSpy's master servers are gone); internet servers only, LAN servers send none\n"
                   + m.group(1) + 'm_sGameSpyAddr = "master.avp2msp.com";\n'),
    ])

    print("MultiplayerMgr.h")
    patch("ObjectDLL/MultiplayerMgr.h", [
        ("friend", r"^(class MultiplayerMgr : public CGameSpyMgr\n\{\n)",
         lambda m: m.group(1) + "\t\tfriend struct BotScoreAccess; // @TAG: bots score kills on the clients' rows and teams\n\n"),
        ("levelindex", r"^(\t\tGameType\tGetGameType\(\)\t+\{ return m_GameInfo\.m_nGameType; \}\n)",
         lambda m: m.group(1) + "\t\tuint8\t\tGetCurrentLevelIndex() const\t{ return m_nCurrentLevel; } // @TAG\n"),
    ])

    # Single-player AI rules a player does not have: bots take the player's path (BotMgr_LikePlayer, bots.cfg
    # switches playerburn, playerlimbs, playerrecoil, playerhits; default on).
    print("Destructible.cpp (player rules)")
    patch("ObjectDLL/Destructible.cpp", [
        # DoDamage: any napalm damage (a progressive tick included) killed an AI that can burn at once
        ("botnapalm",
         r"^\tif\(IsAI\(m_hObject\) && \(eType == DT_NAPALM\) && pChar\)\n",
         lambda m: "\t// @TAG: a burning bot takes the napalm damage over time, as a player does\n"
                   "\tif(IsAI(m_hObject) && (eType == DT_NAPALM) && pChar && !BotMgr_LikePlayer(m_hObject, BOTRULE_NAPALM))\n"),
    ])

    print("Character.cpp (player rules)")
    patch("ObjectDLL/Character.cpp", [
        # HandleAlienDamage: an alien AI could lose a limb while alive; a lost leg made it crawl (InjuredSpeed 55,
        # no run, no wall walk). Players never lose limbs.
        ("botlimbs",
         r"^(\t// Don't do any more of this if I am a player\n)\tif\(!IsPlayer\(m_hObject\)\)\n",
         lambda m: m.group(1) + "\t// @TAG: bots keep their limbs, as players do\n"
                   "\tif(!IsPlayer(m_hObject) && !BotMgr_LikePlayer(m_hObject, BOTRULE_LIMBS))\n"),
    ])

    print("AIActionMisc.cpp (player rules)")
    patch("ObjectDLL/AIActionMisc.cpp", [
        # AIActionFireWeapon::Start: a recoiling AI could not start firing; a player's recoil is only an animation
        ("botrecoil",
         r"^(\t// unable to fire under these conditions\n)\tif \(GetAIPtr\(\)->IsRecoiling\(\) \|\| GetAIPtr\(\)->IsNetted\(\)\)\n",
         lambda m: m.group(1) + "\t// @TAG: a bot fires through its recoil animation, as a player does (a net still stops it)\n"
                   "\tif ((GetAIPtr()->IsRecoiling() && !BotMgr_LikePlayer(GetAIPtr()->m_hObject, BOTRULE_RECOIL)) || GetAIPtr()->IsNetted())\n"),
    ])

    print("AI.cpp (player rules)")
    patch("ObjectDLL/AI.cpp", [
        # CAI::IgnoreDamageMsg: an AI ignored damage from its allies (itself included: its own splash) and from
        # alien acid pools (BodyProp); players take both. Friendly fire off still zeroes teammate damage
        # (hook 'teamdamage'), and an ally never becomes a target (AICombatGoal::IsMoreDangerous, CAITarget).
        ("botimmune",
         r"^(LTBOOL CAI::IgnoreDamageMsg\(const DamageStruct & damage_msg\)\n\{\n\tif\( !m_bActive \)\n\t\treturn LTTRUE;\n\n)"
         r"\tif\( damage_msg\.hDamager \)\n",
         lambda m: m.group(1) + "\t// @TAG: bots take damage from themselves, teammates and acid pools, as players do\n"
                   "\tif( damage_msg.hDamager && !BotMgr_LikePlayer(m_hObject, BOTRULE_IMMUNITY) )\n"),
        # a stunned player plays the "Stunned" action (CPlayerObj::UpdateActionAnimation) and turns at a quarter of his
        # mouse sensitivity (CGameClientShell::UpdateStunEffect); a bot does with bots.cfg stunlike
        ("botstunanim",
         r"^(\t\telse\n\t\t\tm_caAnimation\.SetLayerReference\(ANIMSTYLELAYER_ACTION, \"Idle\"\);\n\t\}\n)(\}\n)",
         lambda m: m.group(1) + "\n\t// @TAG: a stunned bot plays a stunned player's action (bots.cfg stunlike)\n"
                   "\tif( BotMgr_StunAnim(m_hObject) )\n"
                   "\t\tm_caAnimation.SetLayerReference(ANIMSTYLELAYER_ACTION, \"Stunned\");\n" + m.group(2)),
        # a bot's current weapon pointer is its weapon attachment's (CCharacter's walk through the attachments): a stale
        # one (the weapon freed under it) crashed in TargetAimPoint (evac_colony as Deathmatch, 2026-11-27)
        ("botweaponsync",
         r"^(\t// PreUpdate\n\n\tPreUpdate\(\);\n)",
         lambda m: "\t// @TAG: a bot's current weapon must still be its attachment's (a stale one crashed the server)\n"
                   "\tif( m_pCurrentWeapon && GetAttachments() && BotMgr_IsBot(m_hObject) )\n\t{\n"
                   "\t\tCWeapon * const pAttached = CCharacter::GetCurrentWeaponPtr();\n"
                   "\t\tif( pAttached != m_pCurrentWeapon )\n\t\t{\n"
                   "\t\t\tBotMgr_WeaponSync(m_hObject, pAttached != LTNULL);\n"
                   "\t\t\tm_pCurrentWeapon = pAttached;\n"
                   "\t\t\tif( !pAttached )\n\t\t\t{\n\t\t\t\tm_nCurrentWeapon = -1;\n\t\t\t\tm_pCurrentWeaponButes = LTNULL;\n\t\t\t}\n"
                   "\t\t}\n\t}\n\n" + m.group(1)),
        ("botstunturn",
         r"^\tconst LTFLOAT fTurnRate = MATH_DEGREES_TO_RADIANS\(pMovement->GetCharacterVars\(\)->m_fTurnRate\);\n",
         lambda m: "\t// @TAG: a stunned bot turns at a stunned player's rate (bots.cfg stunlike, stunturn)\n"
                   "\tconst LTFLOAT fTurnRate = MATH_DEGREES_TO_RADIANS(pMovement->GetCharacterVars()->m_fTurnRate)\n"
                   "\t\t* BotMgr_TurnScale(pAI->m_hObject);\n"),
    ])

    # Predator weapons as a player's (bots.cfg predammo / predlock): finite spears, one disc that must come back
    # or be recalled, and the disc / shoulder cannon homing on the players' client auto-target
    print("AI.cpp (Predator ammo, auto-target)")
    patch("ObjectDLL/AI.cpp", [
        ("botcommit", r"^(\t\treturn false;  // the gun is still turning toward the target\n)",
         lambda m: m.group(1)
         + "\t// @TAG: Predator weapons as a player's: a spear or the disc is spent, and the disc and shoulder\n"
         + "\t// cannon home on the players' client auto-target instead of whatever the AI targets\n"
         + "\tif(bBot)\n"
         + "\t\tfireInfo.hTestObj = BotMgr_FireCommit(m_hObject, fireInfo.hTestObj, fireInfo.vFirePos, fireInfo.vPath);\n"),
        ("botammo", r"^(static bool HasAmmo\(const AIWBM_AIWeapon & weapon_bute, [^\n]*\n\{\n)",
         lambda m: m.group(1)
         + "\t// @TAG: a Predator bot's spear gun without spears, or its disc while thrown, has no ammo\n"
         + "\tif( !BotMgr_WeaponUsable(hCharacter, weapon_bute.Name.c_str()) )\n\t\treturn false;\n\n"),
        ("botkeepideal",
         r"^\tif\( m_pIdealWeaponButes && !HasAmmo\(\*m_pIdealWeaponButes, \*m_pWeaponPosition, m_hObject, GetInjuredMovement\(\) \) \)\n",
         lambda m: "\t// @TAG: a Predator bot's disc comes back: keep its ideal weapon instead of dropping it for good\n"
                   "\tif( m_pIdealWeaponButes && !BotMgr_PredAmmoBot(m_hObject)\n"
                   "\t\t&& !HasAmmo(*m_pIdealWeaponButes, *m_pWeaponPosition, m_hObject, GetInjuredMovement() ) )\n"),
        # prod 2026-11-13..16: 644 bots killed by their own explosion (SADAR, plasma pistol, shoulder cannon)
        ("botsplash",
         r"^(\t\tfireInfo\.hTestObj = BotMgr_FireCommit\(m_hObject, fireInfo\.hTestObj, fireInfo\.vFirePos, fireInfo\.vPath\);\n)",
         lambda m: m.group(1)
         + "\t// @TAG: no rocket or plasma bolt into a wall or a character next to the bot (its own blast)\n"
         + "\tif(bBot && !BotMgr_SplashSafe(m_hObject, fireInfo.vFirePos, fireInfo.vPath))\n"
         + "\t\treturn false;\n"),
    ])
    print("PredDisk.cpp")
    patch("ObjectDLL/PredDisk.cpp", [
        ("include", r'^(#include "PredDisk.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("botdisc", r"^(\t\t\tif\(pChar->IsDead\(\) \|\| )pChar->HasDiscAmmo\(\)\)\n",
         lambda m: "\t\t\t// @TAG: a Predator bot's stuck disc waits for its recall, as a player's (an AI's disc pool is infinite)\n"
                   + m.group(1) + "(!BotMgr_PredAmmoBot(m_hFiredFrom) && pChar->HasDiscAmmo()))\n"),
        # the bots that see a disc coming may jump aside (bots.cfg discdodge)
        ("discdodge", r"^(\tm_bMoving = fVel != 0;\n)",
         lambda m: m.group(1) + "\n\t// @TAG: bots that see it coming may jump aside (bots.cfg discdodge)\n"
                   "\tif( m_bMoving )\n\t\tBotMgr_DiscFlying(m_hObject, m_hFiredFrom, vPos, vVel);\n"),
        # stock bug: CPredDisk::Pursue normalized a zero vector when the homing disc reached its target's node (or
        # stood still): 0/0 gave a NaN heading, the disc flew with a NaN velocity for good, out of reach of the
        # owner's recall, and its Predator had no disc for the rest of its life. Bots throwing from 200 units made
        # it common (farm: up to 77 NaN discs a map). Such a disc now stops homing, as when its target is behind it.
        ("discnan", r"^(\t\t//normalize the vectors\n)",
         lambda m: "\t\t// @TAG: a disc at its target's node or standing still stops homing (0/0 gave a NaN velocity)\n"
                   "\t\tif( !(vVel.MagSqr() >= 1.0f) || !(vToTarget.MagSqr() >= 1.0f) )\n"
                   "\t\t{\n\t\t\tm_hTarget = LTNULL;\n\t\t\treturn;\n\t\t}\n\n" + m.group(1)),
    ])
    # stock bug: the disc's FX says gravity 1 and velocity 1500 (sdk_attributes ...FX.TXT PredProjFX_Disc), but
    # CPredDisk::Setup clears FLAG_GRAVITY and throws it straight at DiskSpeed (900). The AI aimed it as a lobbed
    # grenade: the arc lifted the aim point ~330 units at 800 units, and past ~1100 units (or a target higher up)
    # the arc's square root went negative: a NaN aim, a disc with a NaN velocity that never left the hand (farm
    # 2026-12-18: 42 of the discs of 3 maps in 3 min, recalled 0.1 s after the throw).
    print("AIUtils.cpp / AI.cpp (disc aim)")
    patch("ObjectDLL/AIUtils.cpp", [
        ("discaimspeed",
         r"^(\t\tconst LTFLOAT shot_speed = )LTFLOAT\(pAmmoData->pProjectileFX->nVelocity\);\n",
         lambda m: "\t\t// @TAG: the Predator disc flies straight at DiskSpeed, not as its FX says\n"
                   "\t\tconst bool bDisc = !_stricmp(pAmmoData->pProjectileFX->szClass, \"CPredDisk\");\n"
                   "\t\tHCONVAR hDiskSpeed = bDisc ? g_pLTServer->GetGameConVar(\"DiskSpeed\") : LTNULL;\n"
                   "\t\tconst LTFLOAT fDiskSpeed = hDiskSpeed ? g_pLTServer->GetVarValueFloat(hDiskSpeed) : 900.0f;\n"
                   + m.group(1) + "bDisc ? (fDiskSpeed > 1.0f ? fDiskSpeed : 900.0f)\n"
                   "\t\t\t: LTFLOAT(pAmmoData->pProjectileFX->nVelocity);\n"),
        ("discaimarc",
         r"^\t\tif\( pAmmoData->pProjectileFX->dwObjectFlags & FLAG_GRAVITY \)\n",
         lambda m: "\t\t// @TAG: no arc for the disc (CPredDisk clears FLAG_GRAVITY)\n"
                   "\t\tif( !bDisc && (pAmmoData->pProjectileFX->dwObjectFlags & FLAG_GRAVITY) )\n"),
    ])
    patch("ObjectDLL/AI.cpp", [
        ("discaimfrom",
         r"^\t\t\t\t&& \(pAmmoData->pProjectileFX->dwObjectFlags & FLAG_GRAVITY\) \)\n",
         lambda m: "\t\t\t\t&& (pAmmoData->pProjectileFX->dwObjectFlags & FLAG_GRAVITY)\n"
                   "\t\t\t\t&& _stricmp(pAmmoData->pProjectileFX->szClass, \"CPredDisk\") ) // @TAG: the disc flies straight\n"),
    ])

    # Hearing: in multiplayer the AI never heard anything of other characters' movement; players hear every
    # footstep, jump and landing (BotMgr_HearStep, bots.cfg 'hearsteps').
    print("Character.cpp (hearing)")
    patch("ObjectDLL/Character.cpp", [
        # CCharacter::HandleFootstepKey: footstep keys of players and AI reach here in multiplayer too, but only the
        # single-player AI was told
        ("hearsteps",
         r"^(\t\t\t\(\*iter\)->GetSenseMgr\(\)\.Footstep\(m_LastFootstepSoundInfo,this\);\n\t\t\}\n\t\}\n)",
         lambda m: m.group(1) + "\t// @TAG: in multiplayer the bots hear it, as the players' clients play it\n"
                   "\telse\n\t\tBotMgr_HearStep(this, BOTHEAR_STEP);\n"),
        # CCharacter::PlayExclamationSound: the single-player AI's voice lines ("What was that?" on hearing steps)
        ("botquiet",
         r"^(int CCharacter::PlayExclamationSound\(const char\* szSoundType\)\n\{\n)",
         lambda m: m.group(1) + "\t// @TAG: bots do not speak the single-player AI's lines (players have no such voice)\n"
                   "\tif( BotMgr_IsBot(m_hObject) )\n\t\treturn -1;\n\n"),
        # CCharacter::SetLastFireInfo: every shot was told to the AI in single player only (bots.cfg hearshots)
        ("hearshots",
         r"^(\t\t\t\(\*iter\)->GetSenseMgr\(\)\.WeaponFire\(info,this\);\n\t\t\}\n\t\}\n)",
         lambda m: m.group(1) + "\t// @TAG: in multiplayer the bots hear it, as the players' clients play it (bots.cfg hearshots)\n"
                   "\telse if( BotMgr_HearShots() )\n\t\tBotMgr_HeardShot(this, info);\n"),
        # CCharacter::SetLastImpactInfo: each impact was told to the AI in single player only (bots.cfg nearmiss)
        ("nearmiss",
         r"^(\t\t\t\(\*iter\)->GetSenseMgr\(\)\.WeaponImpact\(info,this\);\n\t\t\}\n\t\}\n)",
         lambda m: m.group(1) + "\t// @TAG: in multiplayer an enemy's shot passing close alerts a bot (bots.cfg nearmiss)\n"
                   "\telse if( BotMgr_HearImpacts() )\n\t\tBotMgr_HeardImpact(this, info);\n"),
    ])
    print("PlayerObj.cpp (hearing)")
    relay = lambda cfx: (r"^(\t\t\t\tg_pLTServer->WriteToMessageByte\(hMessage, " + cfx +
                         r"\);\n\t\t\t\tg_pLTServer->EndMessage2\(hMessage, MESSAGE_NAGGLE\);\n)")
    patch("ObjectDLL/PlayerObj.cpp", [
        ("include", r'^(#include "PlayerObj.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        # a player's client reports its jump, landing and first step; the server relays them to the other clients
        ("hearjump", relay("CFX_JUMP_SOUND"),
         lambda m: m.group(1) + "\t\t\t\tBotMgr_HearStep(this, BOTHEAR_JUMP); // @TAG: the bots hear it too\n"),
        ("hearland", relay("CFX_LAND_SOUND"),
         lambda m: m.group(1) + "\t\t\t\tBotMgr_HearStep(this, BOTHEAR_LAND); // @TAG: the bots hear it too\n"),
        ("hearfirststep", relay("CFX_FOOTSTEP_SOUND"),
         lambda m: m.group(1) + "\t\t\t\tBotMgr_HearStep(this, BOTHEAR_STEP); // @TAG: the bots hear it too\n"),
    ])
    # A person who hears something glances toward it and goes on playing; the single-player AI stood 2-4 s
    # "suspicious", walked there and searched 3-5 s (BotMgr_QuickInvestigate / GlanceStart / GlanceFollow).
    print("AIInvestigate.cpp (hearing)")
    patch("ObjectDLL/AIInvestigate.cpp", [
        ("include", r'^(#include "AIInvestigate.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("investnoanim",
         r"^\tif\( pAttackSet && \(pAttackSet->m_fPlayChance > GetRandom\(0\.0f,1\.0f\)\)  \)\n",
         lambda m: "\t// @TAG: no investigate animation for a bot\n"
                   "\tif( pAttackSet && !BotMgr_QuickInvestigate(GetAIPtr()) && (pAttackSet->m_fPlayChance > GetRandom(0.0f,1.0f))  )\n"),
        ("investglance",
         r"^(\tm_tmrSuspicious\.Start\(fSuspiciousDur\);[^\n]*\n)",
         lambda m: m.group(1)
         + "\t// @TAG: a bot only glances toward it (the turn below, then a head turn's time)\n"
         + "\t{\n"
         + "\t\tCAISense * pGlanceSense = GetActiveSensePtr();\n"
         + "\t\tconst LTFLOAT fGlance = BotMgr_GlanceStart(GetAIPtr(), pGlanceSense ? pGlanceSense->GetStimulus().GetHOBJECT() : LTNULL,\n"
         + "\t\t\tpGlanceSense && pGlanceSense == m_pHearEnemyFootstep);\n"
         + "\t\tif( fGlance > 0.0f )\n"
         + "\t\t\tm_tmrSuspicious.Start(fGlance);\n"
         + "\t}\n"),
        ("investglanceend",
         r"^(void InvestigateGoal::UpdateSuspicious\(RootFSM \*\)\n\{\n)",
         lambda m: m.group(1)
         + "\t// @TAG: at the end of a bot's glance (and of its turn): go toward it if it is still coming closer (or is\n"
         + "\t// not a footstep), otherwise go back to what it was doing\n"
         + "\tif( BotMgr_QuickInvestigate(GetAIPtr()) )\n"
         + "\t{\n"
         + "\t\tconst AIActionTurnTo * pTurn = dynamic_cast<const AIActionTurnTo*>(GetAIPtr()->GetCurrentAction());\n"
         + "\t\tif( !m_tmrSuspicious.Stopped() || (pTurn && !pTurn->IsDone()) )\n"
         + "\t\t\treturn;\n"
         + "\t\tm_pSense = GetActiveSensePtr();\n"
         + "\t\tif( m_bTriggered || (m_pSense && BotMgr_GlanceFollow(GetAIPtr(), m_pSense == m_pHearEnemyFootstep)) )\n"
         + "\t\t\tm_RootFSM.AddMessage(Root::eStimulus);\n"
         + "\t\telse\n"
         + "\t\t\tm_RootFSM.AddMessage(Root::eFinished);\n"
         + "\t\treturn;\n"
         + "\t}\n\n"),
        ("investnosearch",
         r"^(void InvestigateGoal::StartSearch\(RootFSM \* fsm\)\n\{\n)",
         lambda m: m.group(1)
         + "\t// @TAG: a bot that got there does not stand 3-5 s looking around\n"
         + "\tif( BotMgr_QuickInvestigate(GetAIPtr()) )\n"
         + "\t{\n"
         + "\t\tm_RootFSM.AddMessage(Root::eFinished);\n"
         + "\t\treturn;\n"
         + "\t}\n\n"),
    ])

    print("AI.cpp (motion tracker)")
    patch("ObjectDLL/AI.cpp", [
        # CAI::CreateGoal: the Marine bots' reaction to their motion tracker (BotRoamGoal.h, BotMgr_TrackerBid)
        ("creategoaltracker",
         r'^(\telse if\( stricmp\(szGoalName, "BotRoam"\) == 0 \) // avp2bots:creategoal\n\t\tpGoal = new BotRoamGoal\(this, szGoalName\);\n)',
         lambda m: m.group(1) + '\telse if( stricmp(szGoalName, "BotTracker") == 0 ) // @TAG\n'
                   '\t\tpGoal = new BotTrackerGoal(this, szGoalName);\n'),
    ])

    # Ammunition like players (bots.cfg ammopickups): bots open the ammo boxes of their species and take spears
    # stuck in walls; BotMgr counts the ammo they use (spears, pulse-rifle grenades)
    print("AmmoBox.h / .cpp")
    patch("ObjectDLL/AmmoBox.h", [
        ("friend", r"^(class AmmoBox : public Prop\n\{\n\tpublic :\n)",
         lambda m: m.group(1) + "\t\tfriend struct BotPickupAccess; // @TAG: bots look up ammo boxes\n"),
    ])
    patch("ObjectDLL/AmmoBox.cpp", [
        ("include", r'^(#include "AmmoBox.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("botammobox",
         r"^\t//see that we are being activated by a player\n\tif\(!IsPlayer\(hObj\)\)\treturn;\n\n"
         r"(\t// \[KLS\] 9/23/01 Make sure the player is alive\.\.\.\n"
         r"\tCPlayerObj\* pPlayer = \(CPlayerObj\*\)g_pLTServer->HandleToObject\(hObj\);\n"
         r"\tif \(!pPlayer \|\| pPlayer->GetState\(\) != PS_ALIVE\) return;\n\n\n"
         r"\tif\(IsAlien\(hObj\) \|\| IsExosuit\(hObj\)\) return;\n"
         r"\telse if\(IsHuman\(hObj\) && !m_bHumanOnly\) return;\n"
         r"\telse if\(IsPredator\(hObj\) && m_bHumanOnly\) return;\n)",
         lambda m: "\t// @TAG: a bot opens a box of its species like a player (BotMgr_CanOpenAmmoBox; BotMgr counts the ammo)\n"
                   "\tconst bool bBotOpens = !IsPlayer(hObj) && BotMgr_CanOpenAmmoBox(hObj, m_bHumanOnly ? true : false);\n"
                   "\t//see that we are being activated by a player\n\tif(!IsPlayer(hObj) && !bBotOpens)\treturn;\n\n"
                   "\tif(!bBotOpens)\n\t{\n" + m.group(1) + "\t}\n"),
        ("botammoboxtake",
         r"^(\t\t\tif\(!m_strPickupCommand\[i\]\.IsNull\(\)\)\n\t\t\t\{\n)(\t\t\t\t// Send the message to the character who touched the pickup\n)",
         lambda m: m.group(1)
         + "\t\t\t\t// @TAG: a bot's share is counted by BotMgr (the AI's own pools are infinite)\n"
         + "\t\t\t\tif(bBotOpens)\n\t\t\t\t{\n"
         + "\t\t\t\t\tBotMgr_AmmoBoxPickup(hObj, m_strPickupCommand[i].CStr());\n\t\t\t\t\tcontinue;\n\t\t\t\t}\n"
         + m.group(2)),
    ])
    # Evac objectives (bots.cfg evactask): BotMgr reads how many hits a lock still takes and whether a trigger is locked
    print("HackableLock.h, HackableWorldmodel.h, Trigger.h (evac objectives)")
    for path, head in (("ObjectDLL/HackableLock.h", r"class HackableLock : public Prop\n\{\n"),
                       ("ObjectDLL/HackableWorldmodel.h", r"class HackableWorldmodel : public Door\n\{\n"),
                       ("ObjectDLL/Trigger.h", r"class Trigger : public GameBase\n\{\n")):
        patch(path, [("taskfriend", "^(" + head + ")",
                      lambda m: m.group(1) + "\t\tfriend struct BotPickupAccess; // @TAG: evac objectives\n")])
    print("PickupObject.cpp (ammo)")
    patch("ObjectDLL/PickupObject.cpp", [
        ("botammopickup", r"^(\t// If we're only allowed for players\.\.\. check that\n)",
         lambda m: "\t// @TAG: a bot takes ammo it counts (spears stuck in walls) as a player does: BotMgr credits it and the\n"
                   "\t// pickup goes as if the character had answered MID_PICKEDUP\n"
                   "\tif(!IsPlayer(hSender) && BotMgr_TakeAmmoPickup(hSender, m_puButes.m_szMessage))\n\t{\n"
                   "\t\tuint32 nAmt[4] = {0, 0, 0, 0};\n\t\tPickedUp(hSender, nAmt, LTFALSE);\n\t\treturn LTTRUE;\n\t}\n\n"
                   + m.group(1)),
    ])

    # Alien lifecycle: a live bot is never SetCharacter'd (in MP ResetCharacter rebuilds the attachments and the
    # AI's weapon pointer dangles: crash in HasAmmo); the hugged body is known to BotMgr from the attach on.
    print("Character.cpp (lifecycle)")
    patch("ObjectDLL/Character.cpp", [
        # CCharacter::UpdateChestbursterCycle: the grown chestburster becomes its host's adult
        ("botgrow",
         r"^(\t\t\t// Get a handle to the player object\n\t\t\tCPlayerObj \*pPObj = dynamic_cast<CPlayerObj\*>\(g_pLTServer->HandleToObject\(m_hObject\)\);\n)",
         lambda m: "\t\t\t// @TAG: a bot chestburster is not switched in place (in multiplayer SetCharacter rebuilds the\n"
                   "\t\t\t// attachments under the AI's weapon pointers): BotMgr spawns the adult (this set) at its place\n"
                   "\t\t\tif( BotMgr_ChestbursterGrown(m_hObject, (int)nNewCharacter) )\n"
                   "\t\t\t{\n"
                   "\t\t\t\tLTVector vGrowPos = m_cmMovement.GetPos();\n"
                   "\t\t\t\tg_pServerSoundMgr->PlaySoundFromPos(vGrowPos, (char*)\"Sounds\\\\Weapons\\\\Alien\\\\FaceHug\\\\chestburst.wav\", 1000.0f, SOUNDPRIORITY_MISC_HIGH);\n"
                   "\t\t\t\treturn;\n"
                   "\t\t\t}\n\n" + m.group(1)),
        # the same for the map's own chestbursters (Facehuggers of the map) and "CHARACTER" triggers on its AIs: server crash
        # in CAI::ChooseBestWeapon > HasAmmo (UMP3 skm_stranded_redux, 5 of 9 matches). As in single player: attachments stay
        ("npckeepattach",
         r"^(void CCharacter::ResetCharacter\(\)\n\{\n\tif\(!m_hObject\)\n\t\treturn;\n)",
         lambda m: m.group(1) + "\n\t// @TAG: an AI that holds a weapon keeps its attachments, as in single player (CAI points into them)\n"
                   "\tif( IsAI(m_hObject) && CCharacter::GetCurrentWeaponPtr() )\n"
                   "\t{\n\t\tm_bResetAttachments = LTFALSE;\n\t\tBotMgr_NpcGrown(m_hObject, m_nCharacterSet);\n\t}\n"),
        # CCharacter::ProcessCommand "CHARACTER <set>" (level triggers): never on a bot
        ("botnochar",
         r"^(\telse if \(0 == _stricmp\(\*pTokens, TRIGGER_CHARACTER\)\)\n\t\{\n)\t\tif \(nArgs == 2\)\n",
         lambda m: m.group(1) + "\t\t// @TAG: a bot's character set is changed by BotMgr only (respawn in place)\n"
                   "\t\tif (nArgs == 2 && !BotMgr_IsBot(m_hObject))\n"),
    ])
    print("BodyProp.cpp (lifecycle)")
    patch("ObjectDLL/BodyProp.cpp", [
        # the facehugger is attached to the body: BotMgr keeps the body awake and knows the host for the fallback
        ("bothugattach",
         r"^(\t\t\t\t\t\tm_fFaceHugTime = g_pLTServer->GetTime\(\);\n)",
         lambda m: m.group(1) + "\t\t\t\t\t\tBotMgr_OnFacehugAttach(m_hFaceHugger, m_hObject, (int)m_nCharacterSet); // @TAG\n"),
    ])
    # Found 2026-11-12 on a live server: a human Marine killed a Marine bot in Deathmatch and every
    # client got the single-player "Mission failed!" screen. CCharacter::CheckMissionFailed sends SCM_MISSION_FAILED
    # to ALL clients when a player kills a non-player ally of his own class; stock multiplayer had no AI characters,
    # so the rule never ran there. In multiplayer it never applies (a bot is a deathmatch opponent).
    # A player's vector weapons (bullets, rail gun, Smart Gun, shotgun, pistols...) are hit-tested by the client in
    # multiplayer (CWeaponModel::ClientHitDetection): when the ray meets any character, the client sends
    # MID_WEAPON_HIT instead of the fire message, and the server applied it only to a player target
    # (CPlayerObj::ValidatePosition). Hits on bots were dropped: only explosions and misses of the client's node test
    # hurt them ("10 rail gun hits on a Predalien and he's fine"). Bots take them too, checked against the bot's
    # position (BotMgr_ValidateHit).
    print("VolumeBrush.cpp (volumes that hurt players only)")
    patch("ObjectDLL/VolumeBrush.cpp", [
        ("include", r'^(#include "ObjectMsgs.h"\n)', lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("volplayers",
         r"^\t\tif\(m_bDamagePlayersOnly && !g_pLTServer->IsKindOf\(hClass, hPlayer\)\)\n",
         lambda m: "\t\t// @TAG: lava, fences and killing floors marked DamagePlayersOnly take a bot as a player\n"
                   "\t\tif(m_bDamagePlayersOnly && !g_pLTServer->IsKindOf(hClass, hPlayer) && !BotMgr_VolumeHurts(pCPStruct->m_hObject))\n"),
    ])
    print("PlayerObj.cpp (players' client-side hits on bots)")
    patch("ObjectDLL/PlayerObj.cpp", [
        ("botweaponhit",
         r"^\tif\(pPlayer && pPlayer->ValidatePosition\(vTargetPos, fTimeStamp\)\)\n",
         lambda m: "\t// @TAG: a hit the client claims on a bot counts as on a player (the server took players only)\n"
                   "\tif((pPlayer && pPlayer->ValidatePosition(vTargetPos, fTimeStamp)) ||\n"
                   "\t   (!pPlayer && BotMgr_ValidateHit(m_hObject, hTarget, vTargetPos, vFirePos)))\n"),
    ])

    print("Character.cpp (multiplayer: no single-player 'mission failed')")
    patch("ObjectDLL/Character.cpp", [
        ("botmissionfail",
         r"^(\t// Do nothing if the dying character is a player\n\tif \(IsPlayer\(m_hObject\)\)\n\t\treturn;\n)",
         lambda m: m.group(1) + "\n\t// @TAG: never in multiplayer, where the AI characters are the bots (their killer\n"
                   "\t// is a deathmatch opponent, not a player who shot his ally): every client showed \"Mission failed!\"\n"
                   "\tif (g_pGameServerShell->GetGameType().IsMultiplayer())\n"
                   "\t\treturn;\n"),
    ])

    print("Explosion.cpp (the blast of a shooter who is gone)")
    patch("ObjectDLL/Explosion.cpp", [
        ("include", r'^(#include "Explosion\.h"[^\n]*\n)',
         lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        # Explosion::Setup returned at once when the shooter no longer exists (the projectile's LTSmartLink went null):
        # the explosion neither went off nor was removed. A bot's object is removed when it dies, so the rocket,
        # grenade or plasma bolt of a bot killed before it landed did no damage and its Explosion object stayed until
        # the end of the level (CENSUS: +2 a minute on a busy server). A player's object outlives his death, so
        # players rarely met this. In multiplayer it goes off; Explosion::DamageObjectsInSphere then counts the blast
        # itself as the damager, as for any blast without a shooter.
        ("botorphanblast",
         r"^\tif\(!expCS\.hFiredFrom\) return;\n",
         lambda m: "\t// @TAG: in multiplayer the blast of a shooter who is gone (a dead bot) still goes off\n"
                   "\tif(!expCS.hFiredFrom && !BotMgr_OrphanBlasts()) return;\n"),
    ])

    # A player's object outlives his death: a shot he had in the air is still his kill. A bot's goes when it dies, so each shot keeps
    # its bot's id and names it while it does its damage (bots.cfg ghostkills; BotShotOwner in BotMgr.h).
    print("Projectile.h, Projectile.cpp, PredDisk.cpp (the shots of a bot that is dead)")
    patch("ObjectDLL/Projectile.h", [
        ("shotowner", r"^(\t\tvoid\t\tSetDims\(const LTVector & new_dims\)[^\n]*\n)",
         lambda m: m.group(1) + "\t\tuint32\t\tm_nBotOwner;\t// @TAG: the bot that fired it (BotMgr_OwnerId), 0 = no bot\n"),
    ])
    patch("ObjectDLL/Projectile.cpp", [
        ("include", r'^(#include "Projectile\.h"[^\n]*\n)', lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("shotownerinit", r"^(\tm_pWeapon\t+= LTNULL;\n)", lambda m: m.group(1) + "\tm_nBotOwner\t\t\t\t= 0; // @TAG\n"),
        ("shotownerset", r"^(\tm_hFiredFrom\t+= info\.hFiredFrom;\n)(?=\tm_nWeaponId\t)",
         lambda m: m.group(1) + "\tm_nBotOwner\t\t\t= BotMgr_OwnerId(m_hFiredFrom); // @TAG\n"),
        ("shotownerforced", r"^(\tm_hFiredFrom\t+= info\.hFiredFrom;\n)(?=\tm_fDamageMultiplier )",
         lambda m: m.group(1) + "\tm_nBotOwner\t\t\t= BotMgr_OwnerId(m_hFiredFrom); // @TAG\n"),
        ("shotownerhit", r"^(\tDamageStruct damage;\n)(?=\n(?:#ifdef [^#]*#endif\n)?\tdamage\.hDamager = hDamager;\n)",
         lambda m: "\tBotShotOwner botOwner(m_hFiredFrom, m_nBotOwner); // @TAG: the bot that fired it is dead: still its hit\n" + m.group(1)),
        ("shotownerblast", r"^(\t\texplosion_struct\.hFiredFrom = m_hFiredFrom;\n)",
         lambda m: m.group(1) + "\t\tBotShotOwner botOwner(m_hFiredFrom, m_nBotOwner); // @TAG: the same for its blast\n"),
    ])
    patch("ObjectDLL/PredDisk.cpp", [
        ("shotownerdisc", r"^(\t\t)(damage\.DoDamage\(this, hObj\);\n)",
         lambda m: "\t\tBotShotOwner botOwner(m_hFiredFrom, m_nBotOwner); // @TAG: the bot that threw it is dead: still its hit\n" + m.group(0)),
    ])

    # server.dll walks an object list while a world model that turns pushes, and a pushed character's weapon can leave that list
    # under it: the whole server crashed or hung (dm_gangwar2). So PushGuard_Before (bots/PushGuard.cpp) before every RotateObject
    # of a world model. MoveObject needs none: there the engine collects the objects first and pushes them after the walk.
    print("RotatingDoor.cpp, KeyFramer.cpp (a push must not crash the server)")
    patch("ObjectDLL/RotatingDoor.cpp", [
        ("include", r'^(#include "RotatingDoor\.h"[^\n]*\n)', lambda m: m.group(1) + '#include "PushGuard.h" // @TAG\n'),
    ] + [
        (name, r"^(void RotatingDoor::" + func + r"\(\)\n\{\n(?:(?!\}).*\n)*?)(\tg_pServerDE->RotateObject\(m_hObject, &rRot\);)",
         lambda m: m.group(1) + "\tPushGuard_Before(m_hObject); // @TAG: a push must not crash the server\n" + m.group(2))
        for name, func in (("pushopening", "Opening"), ("pushclosing", "Closing"))
    ])
    patch("ObjectDLL/KeyFramer.cpp", [
        ("include", r'^(#include "KeyFramer\.h"[^\n]*\n)', lambda m: m.group(1) + '#include "PushGuard.h" // @TAG\n'),
        ("pushrotate", r"^([ \t]+)(g_pLTServer->RotateObject\(pLink->m_hObject, &rRot1\);\n)",
         lambda m: m.group(1) + "PushGuard_Before(pLink->m_hObject); // @TAG: a push must not crash the server\n" + m.group(1) + m.group(2)),
    ])

    print("AIActionMisc.cpp (a Predalien bot jumps crouched onto a ledge too low for it to stand on)")
    patch("ObjectDLL/AIActionMisc.cpp", [
        ("lowjump",
         r"^(void AIActionJumpTo::Start\(\)\n\{\n\tm_bDone = LTFALSE;\n)",
         lambda m: m.group(1) + "\tBotMgr_LowJump(GetAIPtr(), m_vDest, true); // @TAG: crouched, as a player with the crouch key down\n"),
        ("lowjump2",
         r"^(void AIActionJumpTo::Update\(\)\n\{\n(?:.*\n)*?)(\t\tGetAIPtr\(\)->StandUp\(\);\n)",
         lambda m: m.group(1) + "\t\tif( !BotMgr_LowJump(GetAIPtr(), m_vDest, false) ) // @TAG\n\t" + m.group(2)),
    ])

    print("AIActionMisc.cpp (a bot holds on to the wall its glide ends at)")
    patch("ObjectDLL/AIActionMisc.cpp", [
        ("glidehold",
         r"^(void AIActionWWJumpTo::Start\(\)\n\{\n\tm_bDone = LTFALSE;\n)",
         lambda m: m.group(1) + "\tif( BotMgr_GlideHold(GetAIPtr()) ) // @TAG: with the wall-walk key down, as UpdateWWCorrection\n\t\tGetAIPtr()->WallWalk();\n"),
        ("glidehold2",
         r"^(void AIActionWWJumpTo::Update\(\)\n\{\n)",
         lambda m: m.group(1) + "\tif( BotMgr_GlideHold(GetAIPtr()) ) // @TAG\n\t\tGetAIPtr()->WallWalk();\n"),
    ])

    print("AIActionMisc.cpp (a Predator bot's melee reach)")
    patch("ObjectDLL/AIActionMisc.cpp", [
        # AIActionFireMelee::Update: the AI strikes (StandFire, a standing animation) only within its ideal range (spear
        # 60-100) and runs again (RunF) as soon as the target is beyond it, which cancels a strike under way; a target
        # that backs away was never hit (players: "Predators with melee can't attack if you keep moving backward ...
        # they cancel as soon as you move out of their range ... they just follow you indefinitely")
        ("botmeleereach",
         r"^(\t\tif\( )(fTargetRangeSqr > weapon_butes\.fMaxIdealRange\*weapon_butes\.fMaxIdealRange) \)\n",
         lambda m: "\t\t// @TAG: a Predator bot strikes by its weapon's reach and the target's speed, and finishes a strike\n"
                   "\t\t// it began (BotMgr_MeleeReach: 1 chase, -1 strike, 0 the AI's ranges)\n"
                   "\t\tconst int nBotReach = BotMgr_MeleeReach(GetAIPtr(), fTargetRangeSqr);\n"
                   "\t\tif( nBotReach > 0 || (nBotReach == 0 && " + m.group(2) + ") )\n"),
        ("botmeleereach2",
         r"^(\t\telse if\( )(fTargetRangeSqr < weapon_butes\.fMinIdealRange\*weapon_butes\.fMinIdealRange \))\n",
         lambda m: m.group(1) + "nBotReach == 0 && " + m.group(2) + " // @TAG\n"),
        # after a blow on an alien a Predator bot steps out of its acid, back and to one side (bots.cfg meleedance)
        ("botmeleeout",
         r"^(\t\tconst int nBotReach = BotMgr_MeleeReach\(GetAIPtr\(\), fTargetRangeSqr\);\n)",
         lambda m: m.group(1) + "\t\t// @TAG: 2 = step out of an alien's acid after a blow (bots.cfg meleedance)\n"
                   "\t\tif( nBotReach == 2 )\n\t\t{\n"
                   "\t\t\tm_bHasAnim = GetAIPtr()->GetAnimation()->SetLayerReference(ANIMSTYLELAYER_ACTION, \"RunB\" );\n"
                   "\t\t\tGetAIPtr()->Reverse();\n"
                   "\t\t\tif( BotMgr_MeleeSide(GetAIPtr()) > 0 )\n\t\t\t\tGetAIPtr()->StrafeRight();\n"
                   "\t\t\telse\n\t\t\t\tGetAIPtr()->StrafeLeft();\n\t\t}\n\t\telse\n"),
        # an alien bot circles a stunned or netted victim while clawing it (bots.cfg clawclose)
        ("botclawcircle",
         r"^(\t\t// avp2bots:botmeleeout: [^\n]*\n)",
         lambda m: "\t\t// @TAG: 3 = an alien circling a stunned victim while it claws (bots.cfg clawclose)\n"
                   "\t\tif( nBotReach == 3 )\n\t\t{\n"
                   "\t\t\tm_bHasAnim = GetAIPtr()->GetAnimation()->SetLayerReference(ANIMSTYLELAYER_ACTION, \"RunF\" );\n"
                   "\t\t\tif( BotMgr_MeleeSide(GetAIPtr()) > 0 )\n\t\t\t\tGetAIPtr()->StrafeRight();\n"
                   "\t\t\telse\n\t\t\t\tGetAIPtr()->StrafeLeft();\n\t\t}\n\t\telse\n" + m.group(1)),
    ])

    print("AI.cpp/.h (a stunned bot can still turn and fire, as a stunned player)")
    patch("ObjectDLL/AI.cpp", [
        # CAI::HandleStunEffect starts AIActionStun: no aim, no fire, no turn (and it cannot be interrupted). A stunned
        # player cannot move but still turns (slowly) and fires (the client only blocks movement; the server's weapon
        # fire has no stun check). Players: "stunned characters can't fight back".
        ("botstun",
         r"^(void CAI::HandleStunEffect\(\)\n\{\n)",
         lambda m: m.group(1) + "\t// @TAG: a bot is stunned as a player is (CCharacter's: no movement), and turns and fires\n"
                   "\tif( BotMgr_StunFire(m_hObject) )\n\t{\n"
                   "\t\tCCharacter::HandleStunEffect();\n"
                   "\t\tif( !IsNetted() )\n\t\t\tm_cmMovement.AllowRotation(LTTRUE);\n"
                   "\t\treturn;\n\t}\n\n"),
        ("botstunupd",
         r"^(void CAI::UpdateStunEffect\(\) *\n\{\n)",
         lambda m: m.group(1) + "\t// @TAG: the end of a bot's stun (CCharacter's: when USRFLG_CHAR_STUNNED goes); the net\n"
                   "\t// keeps its own hold until it is gone\n"
                   "\tif( BotMgr_StunFire(m_hObject) )\n\t{\n"

                   "\t\tif( !IsNetted() )\n\t\t\tCCharacter::UpdateStunEffect();\n"

                   "\t\treturn;\n\t}\n\n"),

         # CAI::HandleEMPEffect started the same AIActionStun for 10 s (EMP_Grenades_Ammo_MP ProgDamageDuration) on a
        # Predator (EMPFlags 3); a Predator player gets CCharacter's (no movement, energy 0, cloak off) and still turns
        # and fires. Players: "EMP stunned preds can't attack", "pred can't melee me if I'm too close".
        ("botemp",
         r"^(void CAI::HandleEMPEffect\(\)\n\{\n)",
         lambda m: m.group(1) + "\t// @TAG: a bot under EMP is stunned as a player is (CCharacter's), and turns and fires\n"
                   "\tif( BotMgr_StunFire(m_hObject) )\n\t{\n"
                   "\t\tCCharacter::HandleEMPEffect();\n"
                   "\t\tif( !IsNetted() )\n\t\t\tm_cmMovement.AllowRotation(LTTRUE);\n"
                   "\t\treturn;\n\t}\n\n"),
        ("botempupd",
         r"^(void CAI::UpdateEMPEffect\(\) *\n\{\n)",
         lambda m: m.group(1) + "\t// @TAG: the end of a bot's EMP stun (CCharacter's: when USRFLG_CHAR_EMPEFFECT goes)\n"
                   "\tif( BotMgr_StunFire(m_hObject) )\n\t{\n"
                   "\t\tif( !IsNetted() )\n\t\t\tCCharacter::UpdateEMPEffect();\n"
                   "\t\treturn;\n\t}\n\n"),
        # The original stun ended the action under way; ours kept it, and a move (AIActionMoveTo cannot be
        # interrupted, it ends at its destination) then never ended: the bot sat in it for the whole effect (an EMP:
        # 10 s) and fired nothing, even with its target in range. Each update of the effect drops a move under way
        # (not a ladder or a jump), so the goal can aim and fire from where the bot stands.
        ("botrootmove",
         r"^(void CAI::UpdateStunEffect\(\) *\n\{\n(?:\t//[^\n]*\n)*\tif\( BotMgr_StunFire\(m_hObject\) \)\n\t\{\n)",
         lambda m: m.group(1) + ROOTMOVE),
        # The AI updates its goals (and so looks at who hurt it) only when it can take a new action, and a move or a
        # burst cannot be interrupted: a bot ran on, or fired at a far target, while an enemy clawed it to death
        # (players: "here he ignored my attack"). A hit it would turn for (BotMgr_HurtBreak) ends that action.
        ("bothurtbreak",
         r"^(\t\t\t// If we can do new actions, update the goals\.\n)",
         lambda m: "\t\t\t// @TAG: a hit the bot would turn for ends its move or burst (bots.cfg hurtbreak)\n"
                   "\t\t\tif( m_pCurrentAction && !m_pCurrentAction->IsDone() && !m_pCurrentAction->IsInterruptible()\n"
                   "\t\t\t\t&& ( dynamic_cast<AIActionMoveTo*>(m_pCurrentAction) || dynamic_cast<AIActionBezierTo*>(m_pCurrentAction)\n"
                   "\t\t\t\t\t|| dynamic_cast<AIActionMoveForward*>(m_pCurrentAction) || dynamic_cast<AIActionFireWeapon*>(m_pCurrentAction) )\n"
                   "\t\t\t\t&& BotMgr_HurtBreak(this) )\n"
                   "\t\t\t{\n\t\t\t\tm_pCurrentAction->End();\n\t\t\t\tm_pCurrentAction = LTNULL;\n\t\t\t}\n\n"
                   + m.group(1)),
        ("botrootmoveemp",
         r"^(void CAI::UpdateEMPEffect\(\) *\n\{\n(?:\t//[^\n]*\n)*\tif\( BotMgr_StunFire\(m_hObject\) \)\n\t\{\n)",
         lambda m: m.group(1) + ROOTMOVE),
    ])
    patch("ObjectDLL/AI.h", [
        ("botstunned",
         r"^\t\tvirtual LTBOOL\tIsStunned\(\) const \{ return \(GetCurrentAction\(\) && GetCurrentAction\(\) == m_aActions\[ACTION_STUN\]\); \}\n",
         lambda m: "\t\t// @TAG: a bot's stun is CCharacter's (its stun effect, set only for bots: BotMgr 'stunfire')\n"
                   "\t\tvirtual LTBOOL\tIsStunned() const { return (GetCurrentAction() && GetCurrentAction() == m_aActions[ACTION_STUN]) || CCharacter::IsStunned(); }\n"),
    ])

    # A stunned bot (a stun or an EMP, bots.cfg stunfire) kept the attack's "approach to the ideal range" when its
    # target stood beyond its ideal weapon's ideal range: it ran on the spot for the whole effect (an EMP: 10 s),
    # firing nothing. A player held in place fires from there: while rooted, the ideal range is the fire range.
    # CAI::UpdateAnimation sets the weapon pose to "None" while the AI has no valid weapon, which is every weapon
    # switch (0.15-0.3 s for a human bot, up to 1.1 s for a Predator): the model then holds its gun in one hand.
    # Players: "he held the minigun as if it was a pistol", "seen it with the smartgun too sometimes". A player's
    # pose stays his weapon's through a switch: a bot keeps the pose it had until the new weapon's is set.
    print("AI.cpp (a bot keeps its weapon pose through a switch)")
    patch("ObjectDLL/AI.cpp", [
        ("botkeeppose",
         r"^(\tif\(!bWeaponValid\)\n)(\t\tm_caAnimation\.SetLayerReference\(ANIMSTYLELAYER_WEAPON, \"None\"\);)",
         lambda m: "\t// @TAG: a bot keeps its weapon pose through a weapon switch, as a player (no one-handed \"None\")\n"
                   "\tif(!bWeaponValid && !BotMgr_KeepPose(m_hObject))\n" + m.group(2)),
    ])

    print("AIAttack.cpp (a rooted bot fights from where it stands)")
    patch("ObjectDLL/AIAttack.cpp", [
        ("botrooted",
         r"^(static bool WithinWeaponIdealRange\(const AIWBM_AIWeapon \* pWeaponButes, const LTVector & vRelativePos\)\n\{\n"
         r"\tif\( !pWeaponButes \)\n\t\treturn true;\n)",
         lambda m: "// @TAG: the AI whose attack is being updated, for WithinWeaponIdealRange (BotMgr_Rooted)\n"
                   "static CAI * s_pBotAttackAI = LTNULL;\n"
                   "struct BotAttackScope\n{\n"
                   "\tBotAttackScope(CAI * pAI) { s_pBotAttackAI = pAI; }\n"
                   "\t~BotAttackScope() { s_pBotAttackAI = LTNULL; }\n};\n\n"
                   + m.group(1) +
                   "\n\t// @TAG: a bot held in place (stunned, EMP) fights from where it stands: its fire range is its ideal range\n"
                   "\t// with the weapon in hand (the ideal one may be out of use: an EMP takes the plasma weapons)\n"
                   "\tif( s_pBotAttackAI && BotMgr_Rooted(s_pBotAttackAI) )\n\t{\n"
                   "\t\tconst AIWBM_AIWeapon * pHeld = s_pBotAttackAI->GetCurrentWeaponButesPtr();\n"
                   "\t\tif( pHeld )\n\t\t\tpWeaponButes = pHeld;\n"
                   "\t\treturn vRelativePos.MagSqr() < pWeaponButes->fMaxFireRange*pWeaponButes->fMaxFireRange;\n\t}\n"),
        ("botrootedscope",
         r"^(void AttackGoal::Update\(\)\n\{\n)",
         lambda m: m.group(1) + "\t// @TAG: WithinWeaponIdealRange knows whose attack this is (BotMgr_Rooted)\n"
                   "\tBotAttackScope botAttackScope(GetAIPtr());\n\n"),
    ])

    print("Character.cpp/.h (a bot's character FX carries its scoreboard row id)")
    patch("ObjectDLL/Character.cpp", [
        # CCharacter::CreateSpecialFX: the client keys a character's team (Smart Gun friend filter, SFXObjectFilterFn)
        # and its name under the crosshair (UpdateInfoString) on cs.nClientID, 0 for every AI: a Marine player's
        # Smart Gun locked on Marine bots and no bot showed a name. A bot gets its scoreboard row id (200+).
        ("botsfxid",
         r"^(\t\t\telse\n\t\t\t\tcs\.nClientID = m_nPreCreateClientID;\n\t\t\}\n\t\}\n)",
         lambda m: m.group(1) + "\t// @TAG: a bot's row id (the clients know it from MID_MPMGR_ADD_CLIENT)\n"
                   "\telse\n\t\tcs.nClientID = BotMgr_SfxClientId(m_hObject);\n"),
    ])
    patch("ObjectDLL/Character.h", [
        ("botsfx", r"^(\t\tvirtual void\tForceCloakOff\(LTBOOL bDelay=LTFALSE\);\n)",
         lambda m: m.group(1) + "\t\t// @TAG: BotMgr rewrites a new bot's FX message once its scoreboard row exists\n"
                   "\t\tvoid\t\t\tBotCreateSFX()\t\t\t\t{ CreateSpecialFX(); }\n"),
    ])

    print("AI.cpp, Character.cpp, PredDisk (reaction time, cloak cost, unlocked disc)")
    patch("ObjectDLL/AI.cpp", [
        ("botfirereact", r"^(\t// Idle \"action\" is used to force an interrupt\.  No class is actually instantiated\.\n)",
         lambda m: "\t// @TAG: a bot that still reacts to a new target holds its weapon on it (bots.cfg firereact)\n"
                   "\tif( eAction == ACTION_FIREWEAPON && BotMgr_IsBot(m_hObject) && !BotMgr_FireAction(m_hObject) )\n"
                   "\t\teAction = ACTION_AIM;\n\n" + m.group(1)),
    ])
    patch("ObjectDLL/AI.h", [
        ("botfullyaimed", r"^(\t\tAIAction \* SetNextAction\(ActionType eAction\);\n)",
         lambda m: m.group(1) + "\t\tbool BotFullyAimed() const { return m_bFullyAimed ? true : false; } // @TAG\n"),
    ])
    def cost(name, before):
        return (name, r"^(" + before + r"[^\n]*)\(uint32\)g_cvarCloakInitialCost\.GetFloat\(\)([^\n]*\n)",
                lambda m: m.group(1) + "(uint32)BotMgr_CloakCost(g_cvarCloakInitialCost.GetFloat())"
                          + m.group(2).rstrip("\n") + " // @TAG: bots.cfg cloakcost\n")
    patch("ObjectDLL/Character.cpp", [
        cost("cloakcost1", r"\t\t\tif\( GetPredatorEnergy\(\)"), cost("cloakcost2", r"\t\t\t\tDecrementPredatorEnergy\("),
        cost("cloakcost3", r"\t\t\tif\( GetPredatorEnergy\(\)"), cost("cloakcost4", r"\t\t\t\tDecrementPredatorEnergy\("),
    ])
    patch("ObjectDLL/PredDisk.h", [
        ("discfreeinit", r"^(\t\t\tm_nBounceCount\t= 0;\n)",
         lambda m: m.group(1) + "\t\t\tm_fSpeedMul\t\t= 1.0f;\t// @TAG\n"),
        ("discfreevar", r"^(\t\tuint8\t\tm_nBounceCount;\n)",
         lambda m: m.group(1) + "\t\tLTFLOAT\t\tm_fSpeedMul;\t// @TAG: bots.cfg discspeedfree, until the disc homes on something\n"),
    ])
    patch("ObjectDLL/PredDisk.cpp", [
        ("discfree", r"^\tg_pLTServer->SetVelocity\(m_hObject, &\(info\.vPath \* g_vtDiskSpeed\.GetFloat\(\)\)\);\n",
         lambda m: "\t// @TAG: a disc thrown without a lock (bots.cfg discspeedfree)\n"
                   "\tm_fSpeedMul = info.hTestObj ? 1.0f : BotMgr_DiscSpeedFree();\n"
                   "\tg_pLTServer->SetVelocity(m_hObject, &(info.vPath * (g_vtDiskSpeed.GetFloat() * m_fSpeedMul)));\n"),
        ("discfreecap", r"^\tif\(fVel > g_vtDiskSpeed\.GetFloat\(\) \* g_vtDiskSpeed\.GetFloat\(\)\)\n"
                        r"(\t\{\n\t\tvVel\.Norm\(\);\n\t\tvVel \*= )g_vtDiskSpeed\.GetFloat\(\);\n",
         lambda m: "\t// @TAG: the cap follows; a disc that homes (back to its owner, too) has the game's speed\n"
                   "\tif(m_hTarget.GetHOBJECT())\n\t\tm_fSpeedMul = 1.0f;\n"
                   "\tconst LTFLOAT fMaxSpeed = g_vtDiskSpeed.GetFloat() * m_fSpeedMul;\n"
                   "\tif(fVel > fMaxSpeed * fMaxSpeed)\n" + m.group(1) + "fMaxSpeed;\n"),
    ])
    patch("ObjectDLL/AIUtils.cpp", [
        ("discleadinc", r'^(#include "MsgIDs\.h"\n)', lambda m: m.group(1) + '#include "BotMgr.h" // @TAG\n'),
        ("disclead", r"\(fDiskSpeed > 1\.0f \? fDiskSpeed : 900\.0f\)\n",
         lambda m: "(fDiskSpeed > 1.0f ? fDiskSpeed : 900.0f) * BotMgr_DiscLeadSpeed(ai.m_hObject) // @TAG\n"),
    ])


def server_ext():
    """Hooks of the server extension points (bots/ServerExt.h; no-ops in the public build): joins, leaves, renames, chat,
    world starts, deaths, and a spectator camera client that never spawns."""
    print("MultiplayerMgr.cpp (server extensions)")
    patch("ObjectDLL/MultiplayerMgr.cpp", [
        ("srvinclude", r'^(#include "MspClient.h" // avp2bots:mspinclude\n)',
         lambda m: m.group(1) + '#include "ServerExt.h" // @TAG\n'),
        ("srvjoin", r'^([ \t]*)(LTBOOL bRenamed = CreateUniqueClientName\(hClient\);\n)',
         lambda m: m.group(1) + m.group(2) + m.group(1)
                   + "ServerExt_ClientAdded(hClient, m_ClientData[i].m_nClientID, m_ClientData[i].m_Data.m_szName); // @TAG\n"),
        ("srvleave", r"^(\t// Otherwise, get rid of his ass! He's been drinking all the beer!\n)",
         lambda m: "\tServerExt_ClientRemoved(hClient, m_ClientData[nIndex].m_nClientID, m_ClientData[nIndex].m_Data.m_szName); // @TAG\n\n"
                   + m.group(1)),
        ("srvchat", r'^([ \t]*)(ServerAppMessage\(szString, nIndex\);\n)',
         lambda m: m.group(1) + m.group(2) + m.group(1)
                   + "ServerExt_Chat(m_ClientData[nIndex].m_nClientID, m_ClientData[nIndex].m_Data.m_szName, szString); // @TAG\n"),
        ("srvnameold", r'^([ \t]*)(memset\(m_ClientData\[nIndex\]\.m_Data\.m_szName, 0, MAX_MP_CLIENT_NAME_LENGTH\);\n)',
         lambda m: m.group(1) + "char szSrvOld[MAX_MP_CLIENT_NAME_LENGTH]; // @TAG: old name, for the NAME event\n"
                   + m.group(1) + "memcpy(szSrvOld, m_ClientData[nIndex].m_Data.m_szName, sizeof(szSrvOld));\n"
                   + m.group(1) + "szSrvOld[sizeof(szSrvOld) - 1] = 0;\n" + m.group(1) + m.group(2)),
        ("srvnamesan", r'^([ \t]*)(strncpy\(m_ClientData\[nIndex\]\.m_Data\.m_szName, szString, 21\);\n)',
         lambda m: m.group(1) + m.group(2) + m.group(1)
                   + "Msp_SanitizeName(m_ClientData[nIndex].m_Data.m_szName); // @TAG: a renamed player must not freeze AvP2Serv.exe either\n"),
        ("srvname", r'^([ \t]*)(CreateUniqueClientName\(m_ClientData\[nIndex\]\.m_hClient\);\n[ \t]*SetUpdateGameServ\(\);\n)',
         lambda m: m.group(1) + m.group(2) + m.group(1)
                   + "ServerExt_ClientRenamed(m_ClientData[nIndex].m_nClientID, szSrvOld, m_ClientData[nIndex].m_Data.m_szName); // @TAG\n"),
        ("srvcamspawn", r'^(\t// Get the handle to this client\n\tHCLIENT hClient = pPlayer->GetClient\(\);\n\n\tif\(!hClient\)\n\t\treturn LTTRUE;\n)',
         lambda m: m.group(1) + "\n\t// @TAG: the kill-clip camera client never spawns, it stays an observer (BotCamera.cpp)\n"
                   "\tif(ServerExt_IsCameraClient(hClient))\n\t{\n\t\tif(pPlayer->GetState() != PS_OBSERVING)\n"
                   "\t\t\tpPlayer->SetObservePoint_Random();\n\t\treturn LTFALSE;\n\t}\n"),
        ("srvworld", r'^(void MultiplayerMgr::ServerAppPostStartWorld\( \)\n\{\n)',
         lambda m: m.group(1) + "\tServerExt_WorldStarted(); // @TAG: MAP event, camera reset (before the serverapp check)\n\n"),
    ])
    print("GameServerShell.cpp (server extensions)")
    patch("ObjectDLL/GameServerShell.cpp", [
        ("srvinclude", r'^(#include "BotMgr.h" // avp2bots:include\n)',
         lambda m: m.group(1) + '#include "ServerExt.h" // @TAG\n'),
        ("srvdisconnect", r'^(void CGameServerShell::OnRemoveClient\(HCLIENT hClient\)\n\{\n)',
         lambda m: m.group(1) + "\tServerExt_ClientDisconnected(hClient); // @TAG: LEAVE (world exits also happen at every map change)\n\n"),
    ])
    print("Destructible.cpp (server extensions)")
    patch("ObjectDLL/Destructible.cpp", [
        ("srvinclude", r'^(#include "BotMgr.h" // avp2bots:include\n)',
         lambda m: m.group(1) + '#include "ServerExt.h" // @TAG\n'),
        ("srvdeath", r'^(void CDestructible::HandleDestruction\(HOBJECT hDamager\)\n\{\n)',
         lambda m: m.group(1) + "\t// @TAG: KILL event (characters only)\n"
                   "\tif(dynamic_cast<CCharacter*>(g_pLTServer->HandleToObject(m_hObject)))\n"
                   "\t\tServerExt_Death(m_hObject, hDamager, (int)m_eLastDamageType);\n\n"),
    ])


if __name__ == "__main__":
    main()
    server_ext()
