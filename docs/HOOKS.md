# Source hooks

`server/apply_bot_hooks.py` inserts these hooks into Monolith's 2002 server source (paths relative to `AVP2/`, or to the source root for `LT2/`). Each is small and marked `avp2bots:<tag>` in the code; the script documents each one next to its code.

| Tag | File | Why |
|---|---|---|
| include, prestart, poststart, update | GameServerShell.cpp | Call BotMgr. |
| findpath_pos, findpath_char | AIPathMgr.cpp | With no AIVolumes, path through our nav graph. |
| creategoal | AI.cpp | Register the `BotRoam` goal. |
| mpsets | AI.h | `GetCharacterSetName` keeps `*_MP` sets, so the AI can use MP classes and models. Otherwise it appends `_AI`. |
| ailayers | Character.cpp | In MP only players use the MPAnimLayers; AI keep their AI layers. Without this, Marine and Predator AI had no tracker set and never moved. |
| addweapon | AIButeMgr.h | Register AI weapons at runtime (for the bots' MP weapons). Attribute files are never edited, because the server CRC-checks the clients' files. |
| ladderalign | AIActionMoveTo.cpp | In MP, `AIActionLadderTo` first moves over the ladder spot, then climbs (it did both at once and bumped the head under the landing above on multi-level shafts: tds_dm_pod). With the generator's width-aware stand-point check, tds_dm_pod went from 6 ladder hangs / 18 stuck to 0 / 4. |
| ladderepsilon | AIActionMoveTo.cpp | In MP, the ladder action accepts 12 units of vertical tolerance instead of 0.5. |
| include, servercommand, consolecommand, mspatchkey | MultiplayerMgr.cpp | Bot admin commands; send `mspatch = 2.4` in status replies (MSP clients filter on it). |
| levelindex | MultiplayerMgr.h | `GetCurrentLevelIndex()` accessor. |
| friend | MultiplayerMgr.h | `friend struct BotScoreAccess` (BotMgr.cpp): bot kills update the existing client rows and team totals. |
| include, teamdamage | Destructible.cpp | With friendly fire off, the game only blocks damage between two players; also block it between a bot and a teammate (`BotMgr_TeamDamageBlocked`). |
| botkill | Destructible.cpp | `ProcessPlayerDeath`: a player killed by a bot is not a suicide (`BotMgr_PlayerKilledByBot` scores it). |
| wwnormal | AIStrategyFollowPath.cpp | `StartWallWalkTo` without a node uses the waypoint's normal (bots' wall climbs) instead of the AI's up vector. |
| include, pouncevolumes, facehugvolumes, lunge | AIAlienAttack.cpp | Alien pounce needed AIVolumes ("only pounce if we are in a volume"): on maps without volumes the target counts as reachable (normal pounce delay) and the lunge is allowed when the target stands on the waypoint graph (`BotMgr_LungeTargetOK`). |
| includemgr, botfire | AI.cpp | `CAI::FireWeapon`: bots use `damage` (default 1 = players' damage) instead of the difficulty factor (0.75 at medium: bots did 75 % of player damage) and `accuracy` (default 0.5) for the spread instead of the template Accuracy (0 = always the widest spread). |
| botskillfire | AI.cpp | `CAI::FireWeapon`: a bot that a server extension gave its own skill (`ServerExt_BotSkill`, 0..1, at each spawn) uses it as its accuracy for the spread. BotMgr uses the same skill for its aim error and multiplies its sight rate by 2^(2 x (skill - 0.5)). Without an extension (the public build) nothing changes. |
| botfirelog, botaim | AI.cpp | `CAI::FireWeapon`: `BotMgr_OnFire` may refuse the shot (a Predator sifting or out of energy), charges the shoulder cannon and logs SHOT in debug; `BotMgr_AimError(shooter, target, firePos, path, m_bFullyAimed)` keeps the AI's aim point (projectile lead, grenade arc) minus its single-player lag, makes the path a unit vector (so the barrel spread applies) and adds a person's drifting aim error; not fully aimed, the shot goes where the gun points. |
| botfirekey | AI.cpp | `CAI::HandleModelString`: bots ignore the animations' fire keys for ranged weapons (melee still strikes on them). The MP models either never send the key (rail gun, pulse rifle, flame thrower: 0 hits) or send it every frame (spear gun: ~100 shots/s, 784,000 damage per match). |
| spawndist | GameServerShell.cpp | MP `FindStartPoint` picks the start point whose nearest player is farthest; `BotMgr_StartPointDist` adds the live bots, so players and bots both spawn away from everyone (bots were ignored, and a bot spawning in a bot-only game got a random point: 29 % of deaths came within 5 s of a spawn). While a bot spawns, its species' cut-off start points get a distance of -1. |
| include, botrate | AIActionMisc.cpp | `AIActionFireWeapon::Update`: a bot fires several shots per frame when its weapon is faster than the server frames (one shot per frame capped the 15 shots/s Smart Gun at ~10). |
| botburststart | AIActionMisc.cpp | `AIActionFireWeapon::Update` (inside botrate): a new burst starts `BotMgr_BurstLead()` intervals back instead of exactly one. "now - (now - interval) >= interval" is false in float arithmetic whenever "now - interval" rounds up, and under 7.5 server frames a second the burst restarted every frame without ever firing (the Smart Gun). `burstfix`. |
| botburstsight | AIActionMisc.cpp | `AIActionFireWeapon::Update` (inside botrate): the burst ends when `BotMgr_BurstSighted` says its target has been out of sight 0.3 s (the AI only checks visibility before a burst). `burstsight`. |
| botfirestale | AIActionMisc.cpp | `AIActionFireWeapon::Update`: a bot's fire action ends once the bot has had no target for 1.5 s (`BotMgr_FireStale`). An animated fire action (melee, the combistick) ends with its animation only and its transition returns early every frame: a Predator bot stood 16 s in one after its target died. |
| discnan | PredDisk.cpp | `CPredDisk::Pursue` (stock bug): a homing disc at its target's node or standing still normalized a zero vector, flew on with a NaN velocity out of its owner's reach, and its Predator had no disc for the rest of its life (players too). It now stops homing. |
| discaimspeed, discaimarc | AIUtils.cpp | `TargetAimPoint` (stock bug): the AI aimed the Predator disc as a gravity projectile (its FX says Gravity 1, Velocity 1500, while `CPredDisk` flies straight at `DiskSpeed`, 900): the aim was NaN past about 1100 units (the disc came back at once) and about 330 units too high at 800. The disc is now aimed straight at `DiskSpeed`. |
| discaimfrom | AI.cpp | `CAI::FireWeapon`: the same gravity branch chose the disc's aim point from the projectile's arc; left out for the disc. |
| include, botpounce | Character.cpp | `Touch_Notify_Pouncing`: a bot's pounce does its MP class's PounceWeaponDamage (Runner 195, Drone 150, Predalien 175) instead of the AI's 30 x difficulty. |
| botcloak | AIAttack.cpp | `FireOnTarget`: the AI fires at a cloaked target only when it fully sees it; bots also fire at one within 1200 units (`BotMgr_CanShootCloaked`), as players shoot at the shimmer. |
| botmelee | AIAttack.cpp | `AttackGoal::Melee`: `BotMgr_MeleeWeapon` swaps the Predator template's AI spear (50) for `Spear_MP` (60). |
| dmglog | Destructible.cpp | `BotMgr_OnDamage(victim, damager, amount, type)` before damage is processed: DMG lines (hits by bots) and DMGIN lines (damage bots take from anything else) in debug. |
| gameinforows, gameinfowrite | MultiplayerMgr.cpp | `SendGameInfo`: the client count includes bot scoreboard rows (option `scoreboard`, at most 15 - players) and the rows are written after the clients in the same format. |
| dmlimits | MultiplayerMgr.cpp | `CheckEndConditions_DM`: with `scoreboard`, a bot row at the frag or score limit ends the round. |
| listnum, listplayers | MultiplayerMgr.cpp | Option `listbots`: `numplayers` = players + min(bots, maxplayers - 1 - players) so the server never looks full; the players reply lists them as `[B] <class> <n>` after the people. |
| sierraup, sierraupclose | LT2/lithshared_src/gamespymgr/GameSpyMgr.cpp | `InitSierraMultiplayer` read `SierraUp.cfg` without a NULL check: internet servers without the file died at the first update. |
| mspmaster | LT2/lithshared_src/gamespymgr/GameSpyMgr.cpp | Heartbeats go to `master.avp2msp.com` (MSP master) instead of `master%i.gamespy.com`. |
| include, botdoor | Door.cpp | `Door::Activate`: bots count as players (not AI), so they open exactly the doors players open with Use (`ActivateTrigger`), not the AI-only ones. BotMgr sends `ACTIVATE` to a closed plain/rotating/hinged door when a bot is within 64 units of it (not switches, breakables, hackables). The generator excludes upright, unlocked `ActivateTrigger` doors from collision so paths go through them and lists them in the .nav (`usedoor <name>`); bots press Use only on those (pressing it on any Door object moved the APC on Alley and raised its stuck count from ~8 to 23). |
| include, dodge, backoff | AIAttack.cpp | Side steps and step backs needed the destination inside an AIVolume: on maps without volumes `BotMgr_MoveDestOK` checks a clear segment and floor (at most 24 lower). Dodge probability is 0 in the AI attributes anyway ("no dodge animations"); backoff is 0.75. |
| mspinclude, mspclient, msplen | GameServerShell.cpp | `OnClientEnterWorld` first unscrambles an MSP 2.4 client's data (`Msp_DecodeClientData`, `bots/MspClient.cpp`); `CreatePlayer` accepts its 0x88 bytes (`>= sizeof(MPClientData)`). |
| mspinclude, msplen1-6, mspname | MultiplayerMgr.cpp | The six client data length checks accept 0x88 bytes; `AddClient` cleans every name (`Msp_SanitizeName`: printable, at most 24 characters, else "NoName") so no client can freeze AvP2Serv.exe. |
| include, botseecloak | AISenseSee.cpp | `CAISenseSeeEnemy::GetRateMultiplier`: `BotMgr_CloakSeeFactor` gives a bot a player's eyes on a cloaked Predator (option `seecloak`). |
| include, botshotnote | Weapon.cpp | `CWeapon::Fire`: every character's last shot (players too) for the cloak rule (a Predator that has just fired gives itself away). |
| botpredheal | Character.h | Public wrappers `BotMedicomp`, `BotEnergySiftKey`, `BotCloakDelayStart` around the protected medicomp/sift code (option `predheal`). |
| firemove | AI.cpp | `CAI::Update`, between the action update and the movement update: `BotMgr_CombatMove` strafes Marine and Predator bots while they fire (option `combatmove`). |
| include, zigzag | AIStrategyApproachTarget.cpp | `UpdateTargetVisible`: alien bots path to a point beside a target that faces them (option `zigzag`). |
| botnapalm | Destructible.cpp | No forced death at the first napalm tick for bots (option `playerburn`). |
| botlimbs | Character.cpp | `HandleAlienDamage` (limb loss, forced crawl) skipped for bots (option `playerlimbs`). |
| botrecoil | AIActionMisc.cpp | `AIActionFireWeapon::Start` does not wait for the recoil animation for bots (option `playerrecoil`). |
| botimmune | AI.cpp | `CAI::IgnoreDamageMsg`: bots take their own splash, teammates' damage (when friendly fire allows) and acid pools (option `playerhits`); their minimum fire range becomes the ammo's AreaDamageRadius. |
| botcommit, botammo, botkeepideal | AI.cpp | `FireWeapon` after the aim check: `BotMgr_FireCommit` spends energy, spears and the disc only for shots that really leave, and picks the players' auto-target for the disc and cannon; `HasAmmo` and `ChooseBestWeapon` follow the Predator bot's spears and disc (options `predammo`, `predlock`). |
| include, botdisc | PredDisk.cpp | The disc of a Predator bot comes back or is recalled like a player's instead of being deleted. |
| friend | BodyProp.h | `friend struct BotBodyAccess`: alien bots choose the bodies they feed on (option `feed`). |
| botpouncehit | Character.cpp | `Touch_Notify_Pouncing`: `BotMgr_PounceHit` does what a player's pounce does on the server (`CPlayerObj::OnMessage` CP_POUNCE_DAMAGE): class damage plus a stun of damage / `PounceStunMod` s through the game's stun test (option `pouncestun`). |
| botmeleepath | AI.cpp | Bot melee strikes fire on a unit path so the barrel spread applies (claws landed 4.9 of 6 vectors, now 3.7, like a moving player; the combistick 6 of 6, now 2.6) (option `clawspread`). |
| botpouncerule | AIAlienAttack.cpp | The AI's pounce decision for bots follows the players' rule (`BotMgr_PounceRule`, option `pounce`). |
| botpounceflight | Shared/CharacterMovement.cpp | `CharacterMovementState_Pouncing` (server build only): a bot's pounce flies like a player's pounce jump (option `pounceflight`). |
| creategoaltracker | AI.cpp | `CreateGoal`: the `BotTracker` goal (Marine bots' motion tracker reaction, option `tracker`). |
| friend, include, botammobox, botammoboxtake | AmmoBox.h / AmmoBox.cpp | Bots open the ammo boxes of their species like players; BotMgr counts what they take (option `ammopickups`). |
| botammopickup | PickupObject.cpp | Bots take spears stuck in walls, counted by BotMgr. |
| srv* (srvjoin, srvleave, srvchat, srvname*, srvcamspawn, srvworld, srvdisconnect, srvdeath) | MultiplayerMgr.cpp, GameServerShell.cpp, Destructible.cpp | Server extension points (`bots/ServerExt.h`): a client joins, leaves, is renamed or chats, a world starts, a character dies; a spectator camera client never spawns. In the public build they call no-ops (`bots/ServerExtStub.cpp`); a server can build its own add-ons behind them. `srvnamesan` also cleans names after a rename. |
| hearsteps, botquiet | Character.cpp | `HandleFootstepKey`: in multiplayer, footstep keys reach the bots' hearing (`BotMgr_HearStep`); bots do not play single-player voice lines (option `hearsteps`). |
| include, hearjump, hearland, hearfirststep | PlayerObj.cpp | A player's jump, landing and first step reach the bots' hearing. |
| include, investglance, investglanceend, investnoanim, investnosearch | AIInvestigate.cpp | A bot's investigation is a glance (turn + 0.3-0.6 s), followed only if the sound keeps coming closer; no investigate animation, no 3-5 s search. |
| bothugrule | AIAlienAttack.cpp | Facehugger bots leap by the players' rule (option `huglike`). |
| bothugflight | Shared/CharacterMovement.cpp | The facehug leap flies like a player's (with `botpounceflight`). |
| botgrow, botnochar | Character.cpp | `UpdateChestbursterCycle`: for a bot, the engine no longer `SetCharacter`s the AI (in MP that rebuilds the attachments and left CAI::m_pWeaponPosition dangling: an access violation in `HasAmmo` <- `ChooseBestWeapon`, 8 in 52 lifecycle runs); BotMgr spawns the adult in place. The `CHARACTER` trigger is ignored for bots. |
| bothugattach | BodyProp.cpp | The body a bot hugs and its host are passed to BotMgr, which keeps the body awake (option `hugbody`). |
| botseesize | AISenseSee.cpp | Bots notice small targets more slowly (`BotMgr_SizeSeeFactor`, option `smallsight`). |
| botweaponhit | PlayerObj.cpp | `CPlayerObj::HandleMessage_WeaponHit`: in multiplayer the client hit-tests a player's bullets (`MID_WEAPON_HIT`) and the server applied such a hit only to a player; hits on bots were dropped, so only explosions hurt them reliably. A hit on a bot now counts when the bot is within 600 units of where the client saw it (`BotMgr_ValidateHit`). |
| botmissionfail | Character.cpp | `CCharacter::CheckMissionFailed`: never in multiplayer. A player killing an AI character the game calls his ally (a Marine bot killed by a Marine player in Deathmatch) sent the single-player "Mission failed!" screen to every client; stock multiplayer never had AI characters. |
| botpause | AI.cpp | During the end-of-level scoreboard and the pause between rounds, bots stand still as players do (their goals kept walking them about). |
| botcburst, botcburstanim | BodyProp.cpp | A bot's facehugger victim bursts: BotMgr replaces the hugger with a chestburster bot on the body. |
| dangerweapon | AICombatGoal.cpp | A damager between weapons (or respawning) has no current weapon: use the last damage instead of reading a null weapon. |
| evaccount, evacstartcount, evacstart, evacround, evacbotstart, evacend, evacalive | MultiplayerMgr.cpp | Evac with bots: bots count as defenders and attackers, a round starts with no player in, a team of bots has not "quit", bots alive count for the round's end. |
| ovrcount, ovrbotstart, ovrround, ovralive, ovrscore, ovrend | MultiplayerMgr.cpp | Overrun with bots (bots.cfg `overrun`): the same in `Update_Overrun` and `CheckEndConditions_Overrun` (the start of the game is shared with Evac: `evacstartcount`, `evacstart`), and the winning team's bots with lives left score at a round's end. |
| survcount, survclients1, survclients2, survround, survlimits | MultiplayerMgr.cpp | Survivor with bots: bots count as survivors, mutants and participants in the round logic and its limits. |
| huntjoin, huntcount, huntdest, huntbalance, huntlimits | MultiplayerMgr.cpp | Hunt with bots: bots are hunters and prey, in the counts, the race changes, the team balance and the limits. |
| botstun, botstunupd, botstunned | AI.cpp, AI.h | A stunned bot cannot move but still turns and fires, as a stunned player (the AI's stun action froze aim, fire and turn). `stunfire`. |
| botstunanim, botstunturn | AI.cpp | A stunned bot plays a stunned player's "Stunned" animation and turns at a quarter speed. `stunlike`. |
| botweaponsync | AI.cpp | Before each update a bot's current weapon pointer is resynced with its weapon attachment (a stale one crashed in TargetAimPoint). |
| botsplash | AI.cpp | Bots do not fire an explosive whose blast would reach themselves. |
| botorphanblast | Explosion.cpp | The rocket, grenade or bolt of a shooter removed before it landed now explodes (it neither went off nor was removed). `orphanblasts`. |
| botmeleereach, botmeleereach2 | AIActionMisc.cpp | Predator bots time blade and combistick strikes against a target that backs away and finish a swing they started. `meleereach`. |
| botmeleeout | AIActionMisc.cpp | After a blow on an alien a Predator bot steps out of its acid, back and to one side. `meleedance`. |
| botclawcircle | AIActionMisc.cpp | An alien bot circles a stunned or netted victim while clawing it. `clawclose`. |
| botsfxid | Character.cpp | A bot's special FX carry a client id, so the client shows its name under the crosshair and its team for the Smart Gun's friend filter. `nametags`. |
| pouncelaunchtouch | Character.cpp | A bot's pounce no longer ends on the ground it leaves (the AI's pounce started with no velocity, so its touch rule ended it at once). `pounceflight`. |
| travelpounce, travelpouncelaunch | AIStrategyFollowPath.cpp, AIActionMisc.cpp | An alien bot running along its path may pounce ahead over open ground, toward a point of its path. `travelpounce`. |
| hearshots | Character.cpp | `CCharacter::SetLastFireInfo` told the AI about shots in single player only: in multiplayer bots now hear gunfire within each weapon's sound radius. `hearshots`. |
| nearmiss | Character.cpp | `CCharacter::SetLastImpactInfo` told the AI about impacts in single player only: in multiplayer an enemy's shot striking or flying close alerts a bot (it turns on the shooter, a cloaked one is answered as after a hit). `nearmiss`. |
| pathflow, botnextdest | AIActionMoveTo.cpp, AIStrategyMove.h | A move-to leg ended with `Stop()` when the next physics step would pass its point, and the next leg started at the AI's next think from a standstill: a stop at every waypoint. A bot whose path goes on with another move-to point keeps its speed and thinks on the next frame. `pathflow`. |
| animwaitlast | Shared/CharacterAnimation.h | The tracker set a waiting switch comes from, for the animation watchdog's debug line. `animwait`. |
| reachlevel, reachlevel2, reachlevel3 | AIStrategyMove.cpp | The move strategy counted a point reached from the AI's own height, and the path smoothing skipped every point on the AI's line seen from above: made for the AI's single-level volumes. A bot's point more than 48 units above it is reached only once it is up there. `reachlevel`. |
| popwalk | AIActionMoveTo.cpp | A move action started within the character's AIPopDist of its point (24 for humans, synthetics and Predators) moves the AI there with MoveObject and is done at once, while the move strategy counts the point reached only within 1 unit of it: a step that stops the pop short (MoveObject does not step up) left the AI popping again at every update until its goal changed. For a bot (BotMgr_PopShort, bots.cfg `popwalk`) a pop that stopped short goes on as an ordinary move. |
| approachrepath, approachrepathlast | AIStrategyApproachTarget.cpp | The Attack goal's approach kept its path until its repath timer or the path's end: a bot that cannot pass a link leaves it now in a fight too. `stuckpush`. |
| firstworldinc, firstworld | MultiplayerMgr.cpp | Stock race: the server program loads the first world on its window thread without the engine lock its update thread uses (crash or hang at start). `FirstWorldLock` (bots/FirstWorld.cpp) finds that lock and holds it during the load; not found or busy, it loads as before and says so in `avp2bots_crash.txt`. |
| weapontable, weapontableinc | AIButeMgr.h | AIs keep pointers into the weapon table, and `addweapon` made the `std::vector` move: a map's own AIs, there before the bots' weapons, then crashed the server. A `std::deque` never moves its entries. |
| turretloop | Turret.cpp | Stock bug: a turret marked `NeverDestroy` whose gun is shot off damaged itself without end in one tick, and the server froze. It no longer damages itself. |
| currentonce | Shared/CharacterMovement.cpp | An AI's movement is updated twice a tick, so a volume's Current pushed a bot twice as hard as a player (`BotMgr_CurrentOnce`). |
| turnsback | AIStrategyMove.cpp | Path smoothing keeps a point where the path turns back to another level (`BotMgr_TurnsBack`): it skipped it because the three points are on one line seen from above, and the bot pushed against the wall upstairs. Adds to the line of `reachlevel3`, so it must come after it. |
| crawlreach, crawlreach2 | AIStrategyMove.cpp | A Predalien's crouched steps are wall-walk steps, which the move strategy counted reached 105 units before their end: it stood up under the lintel. They end where they lead (`BotMgr_CrawlStep`). `crawlreach`. |
| botcrouchlock, botcrouchset | AI.h, Shared/CharacterAnimation.cpp | A bot held crouched in a low passage (`BotCrouchLock`). The AI's animation styles of people and Predators have no crouched walk: with no tracker set the bot stood still, so it takes the players' set for its weapon (`BotMgr_CrouchSet`). `lowways`. |
| lifthold | AIStrategyMove.cpp | `UpdateMoveTo`: a bot whose path takes a lift waits beside it, stands still on it and walks off at the other level (`BotMgr_LiftHold`). `lifts`, `liftcabin`. |
| liftflags | Door.h | `BotStateFlags()` accessor: a lift's door flags. `lifts`. |
| ladderfloor | AIActionMoveTo.cpp | `AIActionLadderTo::Update`, multiplayer: going down onto a slope, the box rests on the slope's high side above the target and the action never ended. Standing on something within 40 units of the target is down enough. |
| ladderhold | AIActionMoveTo.cpp | `AIActionLadderTo::Update` asks `BotMgr_LadderHold` each frame: wait under a hatch, jump onto a ladder that starts above the floor, let go of its lower end, or end a climb that does not move any more. `ladderhatch`, `ladderjump`, `ladderstand`. |
| ladderslide | AIActionMoveTo.cpp | The way to a ladder's spot goes round a corner of its frame: after 0.4 s without moving, one axis at a time (`BotMgr_LadderSlide`). `ladderslide`. |
| doorcrush | Destructible.cpp | A bot takes no damage from a hinged door that swings into it (`BotMgr_DoorCrushIgnored`). Must come after `dmglog`. `doorcrush`. |
| taskfriend | HackableLock.h, HackableWorldmodel.h, Trigger.h | Friend access for the Evac objectives: how many hits a lock still takes, whether a trigger is locked. `evactask`. |
| botfirereact, botfullyaimed | AI.cpp, AI.h | A bot that still reacts to a new target holds its weapon on it instead of firing (`BotMgr_FireAction`); accessor for whether the AI's aim has arrived, from where the time counts. `firereact`. |
| cloakcost1, cloakcost2, cloakcost3, cloakcost4 | Character.cpp | The energy to switch the cloak on, times `cloakcost`, for players and bots. |
| discfreeinit, discfreevar | PredDisk.h | A disc's own speed factor (1 for a locked one). |
| discfree, discfreecap | PredDisk.cpp | A disc thrown without a lock flies at its speed times `discspeedfree`, its speed limit too; as soon as it homes on something, its owner included, it has the game's speed. |
| discleadinc, disclead | AIUtils.cpp | The bots' lead with the disc uses the same speed. `discspeedfree`. |
| pointheld | AIStrategyMove.cpp | A path point counts as reached within 1 unit. A bot that the width of its body keeps a few units away pushed there for good (`BotMgr_PointHeld`). `pointheld`. |
| propgo | ObstacleMgr.cpp | A bot with no way round a prop or a player stood still for good. Like other AIs it goes on after half a second (`BotMgr_PropGo`). `propgo`. |
| laddereps2 | AIActionMoveTo.cpp | The 12 units of `ladderepsilon` become less under a low top (`BotMgr_LadderEps`), where a body 12 units too high hung under the lintel for good. A hook of its own: source trees that had the hooks before keep the text of `ladderepsilon`. |
| ladderslant | AIActionMoveTo.cpp | A ladder that leans along a steep stair is climbed along its slope, not upright over its foot (`BotMgr_LadderSlant`). `ladderslant`. |
| floorsnap | Shared/CharacterMovement.cpp | An AI whose body changes its size is put on the floor below it, however far that is. Not a bot on a wall or in the air (`BotMgr_FloorSnap`). `floorsnap`. |
| wallhold | Shared/CharacterMovement.cpp | A wall walker lets go after 0.2 s of updates without the wall under it. A player's wall is looked for every frame, a bot's twice in one moment every 0.12 s: now every frame too (`BotMgr_WallHeld`). `wallhold`. |
| wallplain | Shared/CharacterMovement.cpp | A bot that the engine turned to a ladder's volume goes on along its wall for a moment without the engine's turning (`BotMgr_WallPlain`). `wallturn`, `wallguard`. |
| alienladder | Shared/CharacterMovement.cpp | A ladder's volume does not take hold of an Alien bot (`BotMgr_NoLadder`). `alienladder`. |
| jumpstop, clipstop | AI.cpp | A bot's jump or climb glide ended with the speed of its last step (550 to 3000 units a second measured): it flew on, off the ledge or wall it had reached. It now ends without speed (`BotMgr_GlideStop`). `glidestop`. |
| glidedims | AI.cpp | A climb glide gave the body the wall walker's size only at its end, which pushed a bot off the wall. Now from the start (`BotMgr_GlideDims`). `glidestop`. |
| clipwet | AI.cpp | Whether a glide out of the water ends in water was read one frame too early (`BotMgr_ClipWet`). `clipwet`. |
| botkillgone | Destructible.cpp | A player killed by the shot or the fire of a bot that is dead itself is that bot's kill, not a suicide (`BotMgr_PlayerKilledByGone`). `ghostkills`. |
| shotowner, shotownerinit, shotownerset, shotownerforced, shotownerhit, shotownerblast, shotownerdisc | Projectile.h, Projectile.cpp, PredDisk.cpp | A projectile remembers the bot that fired it (`BotMgr_OwnerId`), also when that bot is dead or has respawned before it hits (`BotShotOwner`). `ghostkills`. |
| npckeepattach | Character.cpp | Stock bug in multiplayer: an AI of the map that changes its character (a chestburster that grows, a `CHARACTER` trigger) lost the attachments its weapon pointers lead to, and the server crashed. It keeps them, as in single player. |
| volplayers | VolumeBrush.cpp | Lava, electric fences and killing floors marked `DamagePlayersOnly` hurt a bot as they hurt a player (`BotMgr_VolumeHurts`). `volumehurt`. |
| pushopening, pushclosing, pushrotate | RotatingDoor.cpp, KeyFramer.cpp | Engine fault: while a world model turns, the engine walks an object list that a pushed character's weapon can leave. The server crashed or hung. `PushGuard_Before` (bots/PushGuard.cpp) puts the lists in a safe order before each turn. `pushguard`. |
| lowjump, lowjump2 | AIActionMisc.cpp | A Predalien bot jumps crouched onto a ledge too low for it to stand on, as a player with the crouch key down (`BotMgr_LowJump`). `lowjump`. |
| glidehold, glidehold2 | AIActionMisc.cpp | A bot's leap onto a wall keeps the wall-walk key down, so that it holds on where the leap ends (`BotMgr_GlideHold`). `glidehold`. |
| botmeleestale | AIActionMisc.cpp | A claw, spear or blade action whose target is gone ends (`BotMgr_MeleeStale`). It went on until its animation ended, and the bot stood still. `meleestale`. |
| bottouch | Trigger.cpp | A trigger that only players may set off also takes a bot when it opens a door the graph goes through, or teleports (`BotMgr_MayTouchTrigger`). |
| ignorevolumes, ignorevolumesadd | AIVolumeMgr.cpp | A multiplayer map with a bot graph does not load AIVolumes left over from a single-player map: with any of them the AI's own path search ran instead of the graph. |
| botfacemove, botfacemoveinc | AIActionMoveTo.cpp | A path move turned the whole body along the path; a player looks at his enemy as he walks to it. `facemove`. |
| botmovedest | AIStrategyMove.h | The point the move strategy steers to, for the debug log. |
| animwait | Shared/CharacterAnimation.h | A new tracker set waits for the old one's animation to break or end; some never do, and the bot stood in place. `animwait`. |
| animlayerleak | Shared/CharacterAnimation.cpp | Stock leak: every destroyed character left its 3 or 4 animation layers on the heap. |
| botanimsub, botanimsubinc | Shared/CharacterAnimation.cpp | A bot without the animation asked for plays the same weapon's nearest one, not the last weapon's. `animfix`. |
| botkeeppose | AI.cpp | A bot keeps its weapon pose through a weapon switch. `keeppose`. |
| hearbreak | DestructibleModel.cpp | Bots hear a window or prop break. `hearbreak`. |
| botspawnwatch | AISenseSee.cpp | A bot's sight passes over a spawn-protected player or bot. `spawnwatch`. |
| botmeleeenter, botmeleeexit | AIAttack.cpp | A Predator bot runs up to a target lying in a net with its blade, and stays on it (`BotMgr_MeleeDistSqr`). `netplay`. |
| botprojrange | AI.cpp | A bot's net and remote bombs are used beyond their barrel's Range of 300 (`BotMgr_ProjRangeSqr`). |
| ladderfire | AIActionMoveTo.cpp | A bot shoots from a ladder. `ladderfire`. |
| clipzero, jumpzero, jumpzerorot | AI.cpp | A climb or jump glide that ends where it starts divided 0 by 0: position and rotation were not numbers for a frame. |
| botpickup | PickupObject.cpp | Marine bots take the health and armour pickups meant for players only (`BotMgr_CanTakePickup`). |
| bothurt | AICombatGoal.cpp | A bot turns on the enemy that is hurting it. `hurtswitch`. |
| bothurtbreak | AI.cpp | ... also in the middle of a move or a burst. `hurtbreak`. |
| botnofear | AI.cpp | No single-player "fear" that drops the aim after a hard hit. `nofear`. |
| discdodge | PredDisk.cpp | Bots that see a disc coming may jump aside. `discdodge`. |
| botemp, botempupd | AI.cpp | An EMP keeps a Predator bot from moving, not from turning and firing, as a player. `stunfire`. |
| botrootmove, botrootmoveemp | AI.cpp | A move under way when a stun begins is ended. |
| botrooted, botrootedscope | AIAttack.cpp | A stunned bot fights from where it stands. |
| botsfx | Character.h | A bot's scoreboard row id as its client id: its name under the crosshair, its team for the Smart Gun. `nametags`. |
| (manual commit) | Destructible.cpp | Fix a `GetCanBeOnFire(-1)` out-of-bounds read (random crash at level load). |
