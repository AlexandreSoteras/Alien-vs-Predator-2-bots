// BotMgr: server-side bots for AvP2 multiplayer (avp2bots).
//
// Bots are the game's own single-player AI characters (AIMarine, AIAlien, AIPredator) spawned at
// multiplayer start points. Stock multiplayer maps have no AIVolumes, so the AI's path finding is
// redirected to a waypoint graph generated offline (navgen/navbuild.py -> botnav\<map>.nav).
//
// Files read from the server's working directory:
//   botnav\<map>.nav   waypoint graph for the current map (no file = no bots on that map)
//   botnav\bots.cfg    key=value: marines, aliens, predators, respawn (seconds), log (0/1), ... (LoadConfig);
//                      alien kit: feed, headbite, tail (0/1, default 1)
// File written:
//   avp2bots_bots.log  spawns, deaths, periodic status and stuck reports (for offline analysis)
//
// Include after stdafx.h (uses engine types).

#ifndef AVP2BOTS_BOTMGR_H
#define AVP2BOTS_BOTMGR_H

class CAI;
class CAIPath;
class CCharacter;
struct DamageStruct;

namespace avp2bots { class BotNav; }

void BotMgr_PreStartWorld();
// The server app's first world load, on its window thread while its update thread runs the server (see BotMgr.cpp)
void BotMgr_FirstLoad(bool bLoading);
void BotMgr_FirstLoadGate();
// CharacterMovement::UpdateContainerPhysics: false for a bot's second movement update in the same tick
bool BotMgr_CurrentOnce(HOBJECT hChar, LTFLOAT fTime);
void BotMgr_PostStartWorld();
void BotMgr_Update();

// The loaded waypoint graph, or 0 when the current map has none.
avp2bots::BotNav* BotMgr_GetNav();
// Multiplayer map with a .nav: the map's leftover single-player AIVolumes are not loaded (CAIVolumeMgr::Init)
bool BotMgr_IgnoreAIVolumes();
// (hook bottouch, Trigger::ObjectTouch) a bot sets off this player trigger: it opens a door of the graph, or teleports
bool BotMgr_MayTouchTrigger(HOBJECT hTrigger, HOBJECT hBot);

// Appends a timestamped line to avp2bots_bots.log (when logging is on).
void BotMgr_Log(const char* fmt, ...);
bool BotMgr_Debug();
// Read-only accessors for the server extensions (ServerExt.h). BotInfo: 1 if hObj is one of our
// bots (alive or just killed), with its scoreboard name, species (0 marine, 1 alien, 2 predator) and slot
// (1..n per species, stable while the bot exists); BotCount/BotObject: transient index, LTNULL if dead.
int BotMgr_BotInfo(HOBJECT hObj, const char** display, int* species, int* slot);
int BotMgr_BotCount();
HOBJECT BotMgr_BotObject(int i);
bool BotMgr_PropGo(HOBJECT hSelf, HOBJECT hObstacle);   // may walk on past this prop or player (hook 'propgo')
bool BotMgr_IsBot(HOBJECT hObj);  // one of our bots (alive)
bool BotMgr_VolumeHurts(HOBJECT hObj);  // a volume that hurts only players hurts this one, too (a bot; hook volplayers)

// Pickups: a PlayerOnly pickup a bot may take as a player would (Marine bots: health and armor).
bool BotMgr_CanTakePickup(HOBJECT hObj, const char* szMessage);
// A health (or armor) pickup a hurt Marine bot should go for; false when none is needed or available.
bool BotMgr_PickupGoal(CAI* pAI, LTVector* pDest);
// Survivor (bots.cfg 'survgroup', 'survhunt'; used by BotRoam): true with *pHoldUntil > 0 = stand with the group until then;
// true with *pHoldUntil == 0 = go to *pDest (a survivor regrouping, a mutant going where a survivor was heard).
bool BotMgr_SurvivorDest(CAI* pAI, LTVector* pDest, LTFLOAT* pHoldUntil);
// Evac objectives (bots.cfg evactask): a bot holding at a lock, panel or switch works on it while it faces it; true = it must
// turn toward *pDir first.
bool BotMgr_TaskLook(CAI* pAI, LTVector* pDir);
// Ammunition like players (bots.cfg ammopickups): may this bot open an ammo box (HumanOnly box: Marines, else
// Predators; AmmoBox::SetupOpenState); one of the box's pickup messages for a bot that opened it (BotMgr counts the
// pools it uses); a PlayerOnly ammo pickup (spears stuck in walls) a bot takes: true = counted, the pickup goes.
bool BotMgr_CanOpenAmmoBox(HOBJECT hObj, bool humanBox);
void BotMgr_AmmoBoxPickup(HOBJECT hObj, const char* szMessage);
bool BotMgr_TakeAmmoPickup(HOBJECT hObj, const char* szMessage);
// A Stalker short of spears may run to a spear box in a fight when it is safe (BotRoamGoal bids over the attack);
// cancelled when the roam goal finds no way to a box.
bool BotMgr_AmmoRunWanted(CAI* pAI);
void BotMgr_AmmoRunCancel(CAI* pAI);

// Feeding (bots.cfg 'feed'): a hurt alien bot with nothing to fight heals on bodies as alien players do (claws
// and head bite on a body heal the attacker, CProjectile::ImpactDamageObject). BotMgr_FeedWanted: it is hurt and
// a body is worth it (BotRoam then outbids the goals that follow a fight); BotMgr_FeedGoal claims that body and
// gives the floor point to walk to; BotMgr_Feed runs every update while feeding (walkDone: the path to the body
// has ended) and says what to do; BotMgr_FeedEnd stops feeding (unreachable: no path, do not try it again).
enum { BOTFEED_DONE = 0, BOTFEED_WALK = 1, BOTFEED_EAT = 2 };
bool BotMgr_FeedWanted(CAI* pAI);
bool BotMgr_FeedGoal(CAI* pAI, LTVector* pDest, HOBJECT* phBody);
int BotMgr_Feed(CAI* pAI, HOBJECT hBody, bool walkDone);
void BotMgr_FeedEnd(CAI* pAI, bool unreachable = false);
// Debug log of damage dealt and taken by bots (DMG, DMGIN); nType is the DamageType.
bool BotMgr_DoorCrushIgnored(HOBJECT hVictim, HOBJECT hDoor);   // hook 'doorcrush'
void BotMgr_OnDamage(HOBJECT hVictim, HOBJECT hDamager, LTFLOAT fDamage, int nType);
// A bot is about to fire: Predator energy (false = no shot), shoulder cannon charge level, SHOT line in debug.
bool BotMgr_OnFire(HOBJECT hShooter);
// Predator weapons as a player's (bots.cfg 'predammo', 'predlock'):
// A bot's shot is leaving (CAI::FireWeapon, after BotMgr_OnFire and the aim check): spends a spear, marks the
// disc as thrown and, for the disc and shoulder cannon, returns the object their projectile homes on: the
// players' client auto-target (nearest visible character of the target's species on screen), or 0; a cannon
// shot with one is turned toward it (vPath), as the client does. Other shots: hTarget unchanged.
HOBJECT BotMgr_FireCommit(HOBJECT hShooter, HOBJECT hTarget, const LTVector& vFirePos, LTVector& vPath);
// CAI's HasAmmo for a bot's AI weapon: false for a Predator bot's spear gun without spears and its disc
// while thrown (true for everything else, and for every non-bot).
bool BotMgr_WeaponUsable(HOBJECT hAI, const char* szWeapon);
// A Predator bot under 'predammo': keeps its ideal weapon while out of ammo (the disc comes back; the AI
// would drop it for good) and keeps a stuck disc in the wall until it recalls it (an AI's infinite disc pool
// made CPredDisk remove it at once).
bool BotMgr_PredAmmoBot(HOBJECT hAI);
// The melee weapon a bot switches to (AttackGoal::Melee); def = the AI template's.
const char* BotMgr_MeleeWeapon(HOBJECT hAI, const char* def);
// The squared distance at which a bot enters (bExit: leaves) its melee attack; fDist = the AI template's. Further for
// a Predator bot whose target lies in a net (bots.cfg netplay).
float BotMgr_MeleeDistSqr(HOBJECT hAI, float fDist, bool bExit);
// CAI::IsTargetVisibleFromWeapon: how far (squared) the AI looks for its target from its weapon; fRangeSqr = its
// barrel's. Further for a bot's net gun and remote bombs, whose projectiles fly beyond it (bots.cfg netplay, hotbomb).
float BotMgr_ProjRangeSqr(HOBJECT hAI, float fRangeSqr);
// FindStartPoint: adds the live bots' distances to a start point (as players count), returns how many.
// While a bot spawns, a start point cut off for its species gets a nearest distance of -1 (never picked
// when another point is available).
int BotMgr_StartPointDist(const LTVector& vPos, LTFLOAT& fFarDist, LTFLOAT& fNearDist);
// A bot's pounce damage: its multiplayer class's PounceWeaponDamage x bots.cfg damage (def = the AI's).
LTFLOAT BotMgr_PounceDamage(HOBJECT hAI, LTFLOAT def);
// A bot's pounce hits hTouched (hook 'botpouncehit'): what the server does for a player's pounce (CPlayerObj,
// CP_POUNCE_DAMAGE): the hit box resolved to its character, an upper-torso hit, the damage, then a stun of
// damage / PounceStunMod seconds (the victim's BaseStunChance decides, as for players; bots.cfg pouncestun).
void BotMgr_PounceHit(CCharacter* pBot, HOBJECT hTouched, DamageStruct& damage);
// A bot's melee strike (hook 'botmeleepath'): a unit path, as a player's, so the barrel spread applies (the AI's
// target-length path made all 6 claw vectors converge; bots.cfg clawspread).
void BotMgr_MeleePath(HOBJECT hAI, LTVector& vPath);
// bots.cfg nofear (hook 'botnofear'): true for a bot, which then never gets the single-player AI's damage fear.
bool BotMgr_NoFear(HOBJECT hAI);
// bots.cfg hurtswitch (hook 'bothurt', AICombatGoal::FindNewTarget): HurtSwitch = this is a bot and the players' rule
// replaces the AI's; HurtTarget = the enemy that has just hurt the bot when it should turn on it (with where it is),
// else LTNULL. Each hit is looked at once.
bool BotMgr_HurtSwitch(HOBJECT hAI);
HOBJECT BotMgr_HurtTarget(CAI* pAI, LTVector* pPos);
// bots.cfg spawnwatch (hook 'botspawnwatch'): true when a bot's sight must pass over hChar (spawn-protected).
bool BotMgr_SpawnWatch(HOBJECT hAI, HOBJECT hChar);
// a waypoint to roam to, checked with a directed search (bots.cfg roamcheck), out of sight of an enemy just passed over
int BotMgr_RoamPick(CAI* pAI, int from, int allowLadders, bool allowClimb);
bool BotMgr_RoamReach(CAI* pAI, int to);
// bots.cfg acidout: the waypoint of the liquid that hurts it is in, or -1; the ordinary waypoint its way out of there leads to, or -1
int BotMgr_AcidNode(CAI* pAI);
int BotMgr_AcidExit(CAI* pAI);
void BotMgr_RoamRule(CAI* pAI, const char* rule);
// May a bot fire at a cloaked target it does not fully see yet (AttackGoal::FireOnTarget)?
bool BotMgr_CanShootCloaked(HOBJECT hAI, HOBJECT hTarget);
// sight rate multiplier of a bot for a cloaked Predator (players' eyes); < 0 = keep the AI's own rule
LTFLOAT BotMgr_CloakSeeFactor(HOBJECT hAI, HOBJECT hStimulus, LTFLOAT fDistanceSqr);
// The sight rate factor for the target's size (bots.cfg 'smallsight', hook 'botseesize'): 1 for standing adults,
// down to 0.5 for small targets (chestburster, facehugger, a crouching human or Predator).
LTFLOAT BotMgr_SizeSeeFactor(HOBJECT hAI, HOBJECT hStimulus);
// a character fired a weapon (CWeapon::Fire): remembered for BotMgr_CloakSeeFactor
void BotMgr_NoteShot(HOBJECT hShooter);
// A bot's shot: the AI's aim point without its single-player lag, a unit path (so the barrel spread
// applies) and a person's drifting aim error (bots.cfg accuracy, distance, target speed).
// Returns false when the gun still points more than 6 degrees away from the target: no shot (a person does
// not fire a rail gun while still turning toward the target).
bool BotMgr_AimError(HOBJECT hShooter, HOBJECT hTarget, const LTVector& vFirePos, LTVector& vPath, bool bFullyAimed);
// A bot's splash shot (rocket, plasma bolt, grenade): false when its straight line meets a wall, a world model or a
// character closer to the bot than the ammo's blast radius (+ 32): no shot (hook 'botsplash'; log SPLASHHOLD).
bool BotMgr_SplashSafe(HOBJECT hShooter, const LTVector& vFirePos, const LTVector& vPath);
LTFLOAT BotMgr_DamageScale();  // bots.cfg 'damage': bots' weapon damage relative to players' (default 1)
// Shot intervals a new burst's first shot is behind (hook 'botburststart'; bots.cfg burstfix: 1.25, off: 1).
LTFLOAT BotMgr_BurstLead();
// False once a burst's target has been out of sight 0.3 s: the burst ends (hook 'botburstsight'; bots.cfg burstsight).
bool BotMgr_BurstSighted(HOBJECT hAI);
// bots.cfg firereact (hook 'botfirereact', CAI::SetNextAction): false while a bot still reacts to a new target: it aims.
bool BotMgr_FireAction(HOBJECT hAI);
// bots.cfg cloakcost (hook 'cloakcost'): the energy to switch the cloak on, players' too.
LTFLOAT BotMgr_CloakCost(LTFLOAT fStock);
// bots.cfg discspeedfree: the speed factor of a disc thrown without a lock (hook 'discfree'), and for a bot's lead.
LTFLOAT BotMgr_DiscSpeedFree();
LTFLOAT BotMgr_DiscLeadSpeed(HOBJECT hAI);
// a bot in a fire action without a target for 1.5 s: the action ends (hook botfirestale)
bool BotMgr_FireStale(HOBJECT hAI);
// A player's client claims a vector-weapon hit on hTarget, which it saw at vTargetPos (MID_WEAPON_HIT): true when
// hTarget is a live bot near that position, so the hit is applied as on a player (hook botweaponhit).
bool BotMgr_ValidateHit(HOBJECT hShooter, HOBJECT hTarget, const LTVector& vTargetPos, const LTVector& vFirePos);
LTFLOAT BotMgr_BotAccuracy(HOBJECT hBot); // that bot's accuracy: its server-extension skill, else bots.cfg 'accuracy'
LTFLOAT BotMgr_Accuracy();     // bots.cfg 'accuracy': 0 = widest spread .. 1 = narrowest (default 0.5)
bool BotMgr_AlienWallWalk();  // bots.cfg 'wallwalk': Alien bots climb walls
// Alien pounce on maps without AIVolumes: true when the target stands on the waypoint graph.
bool BotMgr_LungeTargetOK(const LTVector& vTarget);
// Alien pounce by the players' rule (hook 'botpouncerule', bots.cfg pounce): BotMgr_PounceRule says whether this AI
// follows it (an adult alien bot); BotMgr_PounceNow whether to pounce now (target within the class's pounce reach,
// a clear arc, on the ground or a wall, after a person's reaction time and the players' 2 s cooldown);
// BotMgr_PounceStarted starts the cooldown once the pounce action is set.
bool BotMgr_PounceRule(CAI* pAI);
bool BotMgr_PounceNow(CAI* pAI);
void BotMgr_PounceStarted(CAI* pAI);
// A bot's pounce flies like a player's (hook 'botpounceflight' in CharacterMovementState_Pouncing, bots.cfg
// pounceflight): true when BotMgr moved it this frame (the AI's own arc is skipped).
class CharacterMovement;
bool BotMgr_PounceFlight(CharacterMovement* pMovement);
bool BotMgr_NoLadder(HOBJECT hChar);
// Travel pounce (bots.cfg travelpounce): an alien bot running along its path pounces ahead over open ground, as
// players cross maps. BotMgr_TravelPounce (hook 'travelpounce', CAIStrategyFollowPath::UpdateMoveTo) decides and sets
// the pounce action, dropping the waypoints flown over (true: the caller drops the current one too);
// BotMgr_TravelPounceLaunch (hook 'travelpouncelaunch', AIActionPounce::Update) launches it toward that point.
// A bot's pounce keeps a player's launch (hook 'pouncelaunchtouch' in Touch_Notify_Pouncing): true = this contact
// does not end it (the ground it leaves, before its flight has begun).
class CollisionInfo;
bool BotMgr_PounceTouchIgnored(CharacterMovement* pMovement, CollisionInfo* pInfo);
class CAIPathWaypoint;
bool BotMgr_TravelPounce(CAI* pAI, const CAIPathWaypoint& current, CAIPath& path);
bool BotMgr_TravelPounceLaunch(CAI* pAI);
// A Predalien bot pouncing away from a fight it would lose (bots.cfg pounceaway): BotRoam outbids the attack
// (BotMgr_RetreatWanted) and goes to a place away from that enemy (BotMgr_RetreatDest).
bool BotMgr_RetreatWanted(CAI* pAI);
bool BotMgr_RetreatDest(CAI* pAI, LTVector* pDest);
// Fire from a ladder (bots.cfg ladderfire; hook 'ladderfire', AIActionLadderTo::Update): a Marine or Predator bot
// climbing a ladder aims and fires at its target in sight, as players do (the ladder action cannot be interrupted).
void BotMgr_LadderFire(CAI* pAI);
// Facehugger bots (bots.cfg huglike, hook 'bothugrule'): BotMgr_HugRule says whether this AI leaps by the players'
// rule (a bot facehugger), BotMgr_HugNow whether to leap now (as BotMgr_PounceNow), BotMgr_HugStarted starts the
// cooldown; BotMgr_HugRoam: a bot facehugger without a victim keeps moving (BotRoam outbids the attack's wait).
bool BotMgr_HugRule(CAI* pAI);
bool BotMgr_HugNow(CAI* pAI);
void BotMgr_HugStarted(CAI* pAI);
bool BotMgr_HugRoam(CAI* pAI);
// a bot whose target has just died moves on: BotRoam outbids the attack goal's wait (bots.cfg killmove)
bool BotMgr_KillMove(CAI* pAI);
// true once after one of the bot's path drops proved not to exist (FAKEDROP): BotRoam picks a new destination
bool BotMgr_TakeRepath(CAI* pAI);
// bots.cfg stuckpush: the Attack goal's approach (hooks approachrepath*) finds its path again now (once)
bool BotMgr_TakeFightRepath(CAI* pAI);
// bots.cfg reachlevel (hooks reachlevel*): a bot's move point this far above it is not reached from under it
bool BotMgr_DestAbove(CAI* pAI, const LTVector& vDest);
// bots.cfg lifts (hook lifthold, CAIStrategyMove::UpdateMoveTo): true while a bot waits for a lift or rides it
bool BotMgr_LiftHold(CAI* pAI, const LTVector& vDest);
bool BotMgr_TurnsBack(CAI* pAI, const LTVector& vDest, const LTVector& vNext);
// bots.cfg pointheld (hook pointheld, CAIStrategyMove::UpdateMoveTo): held a few units short of its point by its own width: reached
bool BotMgr_PointHeld(CAI* pAI, const LTVector& vDest);
// bots.cfg popwalk (hook popwalk): a bot's move-to "pop" (within AIPopDist) stopped short walks the rest; sets vStartDir
bool BotMgr_PopShort(CAI* pAI, const LTVector& vDest, LTVector& vStartDir);
// bots.cfg glidestop (hooks jumpstop, clipstop): a bot's jump or climb glide ends without the speed of its last step
bool BotMgr_GlideStop(HOBJECT hObj);
bool BotMgr_ClipWet(HOBJECT hObj, bool bWet);   // AI.cpp, the end of a glide (CharacterMovementState_AIClip)
// bots.cfg wallturn (hook wallplain, CharacterMovementState_WallWalking): the engine does not turn this bot for now
bool BotMgr_WallPlain(HOBJECT hObj);
// bots.cfg wallhold (hook wallhold, CharacterMovement::UpdateStandingOn): a wall-walking bot had the wall under its feet in the last 0.2 s
bool BotMgr_WallHeld(HOBJECT hObj);
// bots.cfg floorsnap (hook floorsnap, CharacterMovement::SetObjectDims): may a character that changed its size be put on the floor under it?
bool BotMgr_FloorSnap(HOBJECT hObj, float fOldHalf);
// bots.cfg lowjump (hooks lowjump, lowjump2, AIActionJumpTo): a jump onto a ledge too low for the bot to stand on: crouched from
// its start (vDest: where its middle goes) to the landing
bool BotMgr_LowJump(CAI* pAI, LTVector& vDest, bool bStart);
// bots.cfg glidehold (hook glidehold, AIActionWWJumpTo): a bot's glide ends with the wall-walk key down
bool BotMgr_GlideHold(CAI* pAI);
// (hook glidedims, CharacterMovementState_AIClip) and in the wall walker's size from the start
bool BotMgr_GlideDims(HOBJECT hObj);
// debug: which way BotRoamGoal::Update went (shown on the MOVE line)
void BotMgr_RoamTrace(CAI* pAI, int branch);
// AI side steps and step backs (dodge, backoff) on maps without AIVolumes: clear way and floor there.
bool BotMgr_MoveDestOK(CAI* pAI, const LTVector& vDest);
// Every frame after a bot's action (CAI::Update, hook 'firemove'): while a Marine or Predator bot fires at or
// aims at a visible target, it faces it and strafes along short checked legs, as players do (bots.cfg
// 'combatmove'). Also counts the debug CMOVE statistics for every bot.
void BotMgr_CombatMove(CAI* pAI);
// An alien bot's approach (CAIStrategyApproachTarget, hook 'zigzag'): when its target is in view and faces it,
// replaces vDest (the target's position) by a point ahead and to the side, alternating sides (bots.cfg
// 'zigzag'). Returns false (vDest unchanged) otherwise.
bool BotMgr_ZigZag(CAI* pAI, LTVector& vDest);
// Wall ambush of an alien bot with nothing to fight (bots.cfg 'wallambush', used by BotRoam): BotMgr_AmbushPick
// sometimes picks a point on a wall above a busy route and gives the destination to path to (BotMgr_FindPath then
// ends the path on the wall); BotMgr_AmbushUpdate runs every roam update (following: the path is still being
// followed; pathDone: it has ended) and says whether the bot is going there or waiting there (then the roam goal
// does nothing); BotMgr_AmbushEnd ends it (the roam goal ends, e.g. an enemy was seen).
enum { BOTAMB_NONE = 0, BOTAMB_GOING = 1, BOTAMB_WAITING = 2 };
bool BotMgr_AmbushPick(CAI* pAI, LTVector* pDest);
int BotMgr_AmbushUpdate(CAI* pAI, bool following, bool pathDone);
void BotMgr_AmbushEnd(CAI* pAI, const char* why);
// Chestburster bots hide until they grow (bots.cfg 'cbhide'; the roam goal asks every update). BOTCB_NONE: not a
// hiding chestburster (roam as usual); BOTCB_GO: run to *pDest; BOTCB_KEEP: keep following the current path;
// BOTCB_STAY: stand still (hidden, or biting back with the attack goal). BotMgr_CbHideFailed: no path to the spot.
enum { BOTCB_NONE = 0, BOTCB_KEEP = 1, BOTCB_GO = 2, BOTCB_STAY = 3 };
int BotMgr_CbHide(CAI* pAI, bool following, bool pathDone, LTVector* pDest);
void BotMgr_CbHideFailed(CAI* pAI);
// The class may wall-walk (CharacterButes CanWallWalk; a chestburster cannot) and bots.cfg 'wallwalk' is on.
bool BotMgr_CanWallWalk(CAI* pAI);
// Half the width a bot's paths need (BotNav::SetAgentWidth): an adult Alien's, 0 for the others and with widebody 0
float BotMgr_AgentWidth(CAI* pAI);

// Friendly-fire rule for bots: true when friendly fire is off and this damage is between a bot and a
// teammate (same species in team games), which the game only filters between two players.
bool BotMgr_TeamDamageBlocked(HOBJECT hVictim, HOBJECT hDamager);
// Single-player AI rules a player does not have. True when hObj is a bot and the rule's bots.cfg switch is on
// (default on): the hook then takes the player's path.
//   BOTRULE_NAPALM    hook 'botnapalm' (Destructible.cpp): napalm killed an AI at once; a player burns (playerburn)
//   BOTRULE_LIMBS     hook 'botlimbs' (Character.cpp): an alien AI could lose a limb while alive, and a lost leg
//                     made it crawl at InjuredSpeed; players keep their limbs (playerlimbs)
//   BOTRULE_RECOIL    hook 'botrecoil' (AIActionMisc.cpp): a recoiling AI could not start firing (playerrecoil)
//   BOTRULE_IMMUNITY  hook 'botimmune' (AI.cpp): an AI ignored damage from its allies, itself included, and from
//                     alien acid pools; players take it (friendly fire off still blocks teammates) (playerhits)
enum BotPlayerRule { BOTRULE_NAPALM, BOTRULE_LIMBS, BOTRULE_RECOIL, BOTRULE_IMMUNITY };
bool BotMgr_LikePlayer(HOBJECT hObj, int rule);
// Motion tracker (bots.cfg 'tracker', Marine bots): what a Marine player's HUD motion detector shows
// (ClientShellDLL MotionDetector.cpp): every 0.9 s, the moving solid characters within 1920 units (flat
// distance, through walls, cloaked ones too) in the half circle in front of him. A bot reacts to the nearest
// enemy blip that came closer since the last sweep, when it has no target: BotTrackerGoal turns it toward the
// blip and watches for one sweep ('tracker = 1': once per new contact; 'tracker = 2': again at each sweep that
// shows it coming). It still has to see the enemy to shoot. Returns the goal's bid (0 = nothing to do) and
// the blip's position.
LTFLOAT BotMgr_TrackerBid(CAI* pAI, LTVector* pBlip);
// Hearing (bots.cfg 'hearsteps'): what a player hears of the other characters, delivered to the bots' AI
// hearing (CAISenseHearEnemyFootstep, which the multiplayer game never fed: CCharacter::HandleFootstepKey
// notifies the AI in single player only). Called by hook 'hearsteps' for every footstep key of a character's
// animation (players and bots, as each client plays it: CharacterFX.cpp, radius 1000, full volume for every
// movement state), and by hooks 'hearjump', 'hearland', 'hearfirststep' for the jump, landing and first-step
// sounds a player's client sends (radius 600 for jump and landing: SoundButes [Jump] and [Land]).
enum BotHearKind { BOTHEAR_STEP, BOTHEAR_JUMP, BOTHEAR_LAND };
void BotMgr_HearStep(CCharacter* pSource, int nKind);
bool BotMgr_HearSteps();   // bots.cfg 'hearsteps'
bool BotMgr_HearShots();   // bots.cfg 'hearshots': bots hear gunfire in multiplayer (hook 'hearshots')
struct CharFireInfo;
void BotMgr_HeardShot(CCharacter* pShooter, const CharFireInfo& info);
// a heard fight to go to (BotRoam picks it as its next destination)
bool BotMgr_ShotDest(CAI* pAI, LTVector* pDest);
// bots.cfg meet: on a sparse map, a place near where an enemy is about (a player first), for BotRoam's next trip;
// MeetStale: nobody is about there any more, choose again
bool BotMgr_MeetDest(CAI* pAI, LTVector* pDest);
bool BotMgr_MeetStale(CAI* pAI);
bool BotMgr_MeetDrop(CAI* pAI);   // it goes somewhere else (true: nowhere, the test aid meetdummy 2)
bool BotMgr_HearImpacts();   // bots.cfg 'nearmiss': an enemy's shot passing close alerts a bot (hook 'nearmiss')
struct CharImpactInfo;
void BotMgr_HeardImpact(CCharacter* pShooter, const CharImpactInfo& info);
// a window or prop broke (hook 'hearbreak', CDestructibleModel's death): its breaker's enemies among the bots hear it
// (bots.cfg hearbreak)
void BotMgr_HearBreak(HOBJECT hBroken, HOBJECT hDamager);
// A bot's reaction in InvestigateGoal (hooks 'investglance', 'investnoanim', 'investnosearch'; with 'hearsteps'):
// a person who hears something glances toward it and goes on playing. QuickInvestigate: true for a bot (no
// investigate animation, no 3-5 s search). GlanceStart: the glance's length (turn, then 0.3-0.6 s, a head turn),
// or <= 0 for the stock behaviour. GlanceFollow at its end: go toward the stimulus (true) or resume (false); a
// footstep is followed only when its source was heard again, closer, during the glance.
bool BotMgr_QuickInvestigate(CAI* pAI);
LTFLOAT BotMgr_GlanceStart(CAI* pAI, HOBJECT hSource, bool bFootstep);
bool BotMgr_GlanceFollow(CAI* pAI, bool bFootstep);

// A player (hVictim) died and hKiller is a bot: scores the kill for the bot's side (when 'score' is on) and
// returns true so the game does not count it as the player's suicide. False when hKiller is not a bot.
bool BotMgr_PlayerKilledByBot(HCLIENT hVictim, HOBJECT hKiller);

// The kill of a bot that is dead itself (bots.cfg ghostkills). A player's object outlives his death, so his rocket in the
// air, his fire and a blow traded with his killer stay his; a bot's object goes when it dies. A shot therefore keeps its
// bot's id (hooks 'shotowner...', CProjectile::m_nBotOwner: 0 = no bot's) and names it while it does its damage
// (BotShotOwner, only when the shooter's object is gone). PlayerKilledByGone (hook 'botkillgone'): as PlayerKilledByBot.
// GoneKiller: that bot, for the KILL event of a victim that is dying now (id = its slot).
uint32 BotMgr_OwnerId(HOBJECT hShooter);
struct BotShotOwner
{
    BotShotOwner(HOBJECT hShooter, uint32 nOwner);
    ~BotShotOwner();
    uint32 m_nBefore;
};
bool BotMgr_PlayerKilledByGone(HCLIENT hVictim, HOBJECT hPlayer, HOBJECT hKiller, int nType);
bool BotMgr_GoneKiller(HOBJECT hVictim, const char** ppDisplay, int* pRace, int* pSlot);

// Scoreboard rows for bots ('scoreboard' option): MultiplayerMgr::SendGameInfo adds this many bot rows
// (at most maxRows) to a joining player's client list, then writes them in the same format as clients.
int BotMgr_ScoreRowsForJoiner(int maxRows);
// Deathmatch end condition with scoreboard rows: a bot row at the frag or score limit (-1 = not checked).
bool BotMgr_RowReachedLimit(int fragLimit, int scoreLimit);

// Survivor: bots counted by MultiplayerMgr::Update_Survivor (team 0 survivors, 1 mutants, dead ones
// included like players), and turned back into survivors when it starts a new round.
int BotMgr_SurvivorCount(int team);
// Survivor and Hunt: bots per role (0 survivor/hunter, 1 mutant/prey), a pending role change counting.
int BotMgr_RoleCount(int team);
// Hunt: rebalance hunters with a bot (surplus = hunters - wanted); false when no bot can move.
bool BotMgr_HuntBalance(int surplus);

// Alien lifecycle: a facehugger's chestburst on a body (BodyProp, hook 'botcburst'). When the hugger is one
// of our bots, it is replaced by a chestburster bot on the body and true is returned.
bool BotMgr_OnChestburst(HOBJECT hHugger, HOBJECT hBody, int nHostSet);
// Alien lifecycle (hook 'bothugattach', BodyProp.cpp): a facehugger was attached to the body of its victim (a
// player's hugger keeps that body awake by being a client next to it; BotMgr keeps a bot's awake: LithTech stops
// updating objects no client is near, and the body's chestburst timer and animation stopped with it).
void BotMgr_OnFacehugAttach(HOBJECT hHugger, HOBJECT hBody, int nHostSet);
// Hook 'botgrow' (CCharacter::UpdateChestbursterCycle): a bot chestburster is grown; true = BotMgr spawns the adult
// (character set nNewSet, chosen by the engine from the host) in its place and the engine must not SetCharacter it.
bool BotMgr_ChestbursterGrown(HOBJECT hObj, int nNewSet);
// A chestburster bot keeps away from the fight while it grows (BotRoamGoal; bots.cfg 'cbhide').
bool BotMgr_HideDest(CAI* pAI, LTVector* pDest);
// the end-of-level scoreboard or a pause between rounds: bots stand still like the players (bots.cfg endpause)
bool BotMgr_EndPause();
// the client id a character's FX carries (CCharacter::CreateSpecialFX): a bot's scoreboard row id, else 0
uint32 BotMgr_SfxClientId(HOBJECT hObj);
// a stunned bot only stops moving, as a stunned player (bots.cfg stunfire); false: the AI's stun action
bool BotMgr_StunFire(HOBJECT hObj);
// A bot held in place by a stun or an EMP (stunfire): AttackGoal fights from where it stands (hook botrooted)
bool BotMgr_Rooted(CAI* pAI);
// A bot keeps its weapon pose through a weapon switch instead of "None" (hook botkeeppose, bots.cfg keeppose)
bool BotMgr_KeepPose(HOBJECT hObj);
// A hit the bot would turn for ends its move or burst at once (hook bothurtbreak, bots.cfg hurtbreak)
bool BotMgr_HurtBreak(CAI* pAI);
// A bot walking its path with its target in view faces the target and strafes (hook botfacemove, bots.cfg facemove)
bool BotMgr_FaceMove(CAI* pAI, const LTVector& vDest, bool bReverse);
// A bot reaching a waypoint its path goes on from keeps its speed instead of stopping (hook pathflow, bots.cfg pathflow)
bool BotMgr_PathFlow(CAI* pAI);
// While it lives, the graph's searches (Nearest, FindPath, the random picks) also take the low passages this character fits
// in (.nav 'ln' / 'lw' lines, bots.cfg lowways); without it they know nothing of them.
struct BotLowScope
{
    explicit BotLowScope(CAI* pAI);
    ~BotLowScope();
private:
    float m_was[5];
};
// A wall-walk move to vDest is a step of a Predalien bot's crouched way through a low passage (bots.cfg crawlreach)
bool BotMgr_CrawlStep(CAI* pAI, const LTVector& vDest);
// A bot's model lacks a single-player animation the AI asks for: the same weapon's nearest one (hook botanimsub,
// bots.cfg animfix). Writes it to out and returns true when there is one to try (in and out may be the same buffer).
// The players' tracker set for a Marine, Corporate or Predator bot that moves crouched (hook botcrouchset): the AI's styles
// have none. 0 = not one of these
const char* BotMgr_CrouchSet(HOBJECT hObj, const char* weapon, const char* action);
bool BotMgr_AnimSubstitute(HOBJECT hObj, const char* in, char* out, int outSize);
// a bot's current weapon pointer was not its weapon attachment's any more (hook 'botweaponsync'): logged
void BotMgr_WeaponSync(HOBJECT hObj, bool hasWeapon);
// an AI's character set changes while it holds a weapon (hook 'npckeepattach'): logged
void BotMgr_NpcGrown(HOBJECT hObj, int nSet);
// bots.cfg stunlike: a stunned bot plays the players' Stunned action (hook 'botstunanim') and turns at a stunned
// player's rate (hook 'botstunturn': the turn rate multiplier, 1 when not stunned)
bool BotMgr_StunAnim(HOBJECT hObj);
LTFLOAT BotMgr_TurnScale(HOBJECT hObj);
// a Predator bot's melee action (AIActionFireMelee::Update): 1 run at the target, -1 strike now, 0 the AI's ranges
int BotMgr_MeleeReach(CAI* pAI, float fTargetRangeSqr);
// 2 from BotMgr_MeleeReach: step out after a blow on an alien (bots.cfg meleedance), back and to this side (1 right)
int BotMgr_MeleeSide(CAI* pAI);
// a Predator's disc in flight (hook 'discdodge', CPredDisk::Update): the bots that see it coming may jump aside
// (bots.cfg discdodge)
void BotMgr_DiscFlying(HOBJECT hDisc, HOBJECT hThrower, const LTVector& vPos, const LTVector& vVel);
// the blast of a projectile whose shooter is gone (a dead bot) goes off in multiplayer (bots.cfg orphanblasts)
bool BotMgr_OrphanBlasts();
void BotMgr_SurvivorNewRound(bool lastRound);
// Evac (MultiplayerMgr::Update_Evac, MID_MPMGR_START_GAME; hooks 'evaccount', 'evacstartcount', 'evacstart',
// 'evacround', 'evacalive', 'evaczone'): bots per team (0 defenders, 1 attackers), bots with lives left this round,
// live defender bots inside the evac zone, and the start of the game or of a new round (lives back, everyone respawns).
int BotMgr_EvacCount(int role);
int BotMgr_EvacAlive(int role);
int BotMgr_EvacInZone();
void BotMgr_EvacStart();
// Overrun shares the four above with Evac (hooks 'ovrcount', 'ovrbotstart', 'ovrround', 'ovralive', 'ovrend');
// at a round's end the winning team's bots with lives left score like its players (hook 'ovrscore').
void BotMgr_OverrunRoundEnd(bool defendersWin);

// Server list ('listbots' option): how many bots the GameSpy replies count as players (at most
// maxPlayers - 1 - humans, so the server never looks full to a person), and their names and races.
int BotMgr_ListedBots(int humans, int maxPlayers);
const char* BotMgr_ListedBotName(int i);
int BotMgr_ListedBotRace(int i);
void BotMgr_WriteScoreRows(HMESSAGEWRITE hWrite, int count);

// Path finding through the waypoint graph, used by CAIPathMgr when the level has no AIVolumes.
// Fills pPath with move-to waypoints ending at vDest (an AI-centre position).
LTBOOL BotMgr_FindPath(CAI* pAI, const LTVector& vDest, CAIPath* pPath);

// Admin commands (from the server controller's "<serv> ..." / "/..." or the dedicated server console):
// addbot, removebot (kickbot), bots (botlist), botcount, botreload, bothelp. Returns false when 'text' is
// not a bot command; otherwise fills 'reply' with a one-line answer for the sender.
bool BotMgr_Command(const char* text, char* reply, int replySize);

#endif
