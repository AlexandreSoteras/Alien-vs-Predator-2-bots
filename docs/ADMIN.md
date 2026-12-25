# avp2bots: server-side bots for Aliens vs. Predator 2

avp2bots adds Alien, Predator and Marine bots to an AvP2 dedicated server. It aims to make a game against bots feel like a normal multiplayer game against people:

- Bots use the multiplayer classes: character set, model and skin, speed, health and armour.
- They carry each class's default weapons, taken from the game's own class weapon sets, and fire the players' multiplayer weapons.
- They follow the server's friendly-fire rule.

**Players install nothing.** They join with an unmodified game, such as the avpunknown.com all-in-one pack with the Master Server Patch 2.4.

## How it works

| Part | What it is |
|---|---|
| `object.lto` | The server game code, built from Monolith's 2002 source release plus the avp2bots code. It replaces the game code only on your server. |
| `botnav\<map>.nav` | A waypoint graph per map, generated automatically from the map file. **No nav file means no bots on that map.** |
| `botnav\bots.cfg` | Bot settings. |

The bots are the game's own AI characters, driven by the waypoint graph instead of the hand-placed AI volumes that only single-player maps have.

## Installation (dedicated server)

**Quick install (Windows):** unzip the release anywhere, close the server, and run `install.bat` (as administrator if the game is under `Program Files`). It finds the game folder or asks for it, copies `botmod\` and `botnav\` (an update keeps your `bots.cfg` and puts the new defaults in `bots.cfg.default`), and edits `customrez.txt` as in step 2 below, saving the original as `customrez.txt.before-avp2bots`. `uninstall.bat` restores that file and deletes `botmod\` and `botnav\`. Both also take the game folder as an argument: `install.bat "D:\Games\Aliens vs. Predator 2"`.

**Manual installation:**

1. Create a folder named `botmod` next to `AvP2Serv.exe` and put `object.lto` in it.
2. In `customrez.txt`, replace the line `Rez0="lithserver.rez"` with `Rez0="botmod"`:
   ```
   [Rez]
   Rez0="botmod"
   ```
   Keep `lithserver.rez` in the game folder: the server no longer loads it, but reads from it the Master Server Patch 2.4 constant it needs to understand MSP 2.4 players (their name, class and hardware ID). Without it, every MSP 2.4 player is called "NoName" (the bot log says `MSPKEY not found`). Putting the old line back removes the bots.

   This replaces the Master Server Patch server code (`lithserver.rez`), so the MSP server-only extras (voting, CTF/Domination, MSP admin system and anticheat) are not available on a bot server. The server still registers with the MSP master server (`master.avp2msp.com`, when it is an internet server) and answers queries with `mspatch = 2.4`, so MSP clients see it in their browser.
3. Copy the `botnav` folder (the `.nav` files and `bots.cfg`) next to `AvP2Serv.exe`.
4. Start the server as usual (`AvP2Serv.exe -config <name>`).

## `botnav\bots.cfg`

One `key = value` per line; `#` starts a comment.

| Key | Default | Meaning |
|---|---|---|
| `marines`, `aliens`, `predators` | 2, 2, 2 | Number of bots of each species (when `fill` is 0). |
| `smartgunner`, `demolitions`, `sniper`, `gunner`, `drone`, `runner`, `predalien`, `maurauder`, `striker`, `stalker`, `bezerker`, `ivan`, `dunya`, `rykov`, `dimitri` | not set | Number of bots that always play this class, e.g. `smartgunner = 2` and `sniper = 1` give two Smartgunners and a Sniper (plurals and the spellings `marauder`, `berserker` work too). The species' count becomes the sum of its classes; if you also write `marines` (etc.) and it is higher, the extra bots mix the classes as usual (`classmix`). Applied at each map start and by `/botreload`, when `fill` is 0 in Deathmatch and Team Deathmatch (Hunt and Survivor change the bots' species, so classes come from the game there). Needs `classes = 1`. |
| `corporates` | 0 | Number of Corporate bots (when `fill` is 0). Corporates are the game's fourth multiplayer species: humans with the Marines' weapons, pickups and motion tracker, their own team in Team Deathmatch, their own start points and four classes (Ivan: flame thrower, grenade launcher, shotgun; Dunya: rail gun, flame thrower, pistol; Rykov: pulse rifle, grenade launcher, shotgun; Dimitri: minigun, shotgun, pistol). Every key that speaks of Marine bots applies to them too. |
| `fillcorporates` | 0 | With `fill` in Deathmatch and Team Deathmatch, share the bots between four species instead of three. Only where a player could be a Corporate: the server's Corporate player limit (`MaxPlayers3` of the game type's section) is above 0 and the map has Corporate start points. `0` = no Corporate bot comes from `fill` (a player who picks Corporate still plays, alone in his team). |
| `corporateraces` | 0 | Bots also play in a Hunt, Survivor, Evac or Overrun game where one of the server's races is Corporate (`HunterRace`, `PreyRace`, `SurvivorRace`, `MutateRace`, `DefenderRace`, `AttackerRace` = 3). `0` = no bots in such a game, as before. |
| `gllob` | -1 | Bots fire the grenade launcher (Ivan, Rykov, the Sniper) at targets 564 to 1500 units away, and Ivan holds it first, then the shotgun and the flame thrower as the target gets closer. `-1` = on only when Corporate bots may play (`corporates` above 0, `fillcorporates` or `corporateraces`), so a server without them keeps the Sniper as before. `1` = always on. `0` = the single-player AI's 250-750 units, which the multiplayer grenade's 500-unit blast leaves almost no room for (1 shot in 4 maps; Ivan walked up to everyone with the flame thrower: 1 kill for 11 deaths). Read when the server starts. |
| `fill` | 0 | Keep the server at this many players: bots make up the difference with the connected players, and one leaves when a player joins. Each bot takes the species with the fewest players and bots, which balances the teams in Team Deathmatch (three species, four with `fillcorporates`). Overrides the species counts. Maximum 16. |
| `bigmapfill` | 0 | With `fill` above 0, Deathmatch and Team Deathmatch only: the most players (up to 16) to keep on maps where that few players seldom meet. It has an effect only when it is above `fill`. The number grows from `fill` to `bigmapfill` with the size of the map (8,000 to 14,000 waypoints), with the distances on it (`bigmapspread`) and with what the bots meet (`fillcalm`). `0` = `fill` on every map. |
| `bigmapspread` | 1 | With `bigmapfill`: a map also counts as large when `fill` players spread evenly over it would stand far apart, from `meetspan` units on (the full number at 700 units more). `0` = only the number of waypoints counts. |
| `fillcalm` | 33 | With `bigmapfill`: when the bots have an enemy for less than this percentage of the time, one more bot joins after a minute, two when it is less than two thirds of it, up to `bigmapfill`. The server remembers the number for the next round on that map, until it is restarted. This also adds bots on some of the game's own maps (1 to 4 on dm_verloc, dm_fury151 and dm_hanger with `fill = 8` and `bigmapfill = 14`). `0` = off. |
| `meet` | 0.8 | The share (0 to 1) of a bot's walks that lead into an enemy's area, 300 to 1000 units from him, instead of anywhere. The bot must still see or hear him itself to attack him. It works in Deathmatch and Team Deathmatch on sparse maps (see `meetspan`), and on every map for a bot that has been alone for a while (`meetcalm`); in Hunt and Survivor when nobody dies for a while (`meetquiet`). `0` = the whole rule off, `meetspawn`, `meetcalm` and `meetquiet` included. |
| `meetcalm` | 12 | Deathmatch and Team Deathmatch, on every map: a bot that has had no enemy for this many seconds goes toward one as with `meet`. `0` = only on sparse maps. |
| `meetquiet` | 40 | Hunt, and the mutants in Survivor: once nobody has died for this many seconds, the bots go toward an enemy as with `meet`, until somebody dies. Survivors keep their place. `0` = off. |
| `meetspan` | 1450 | A map is sparse when characters spread evenly over it would stand at least this many units apart (measured at the map's start for the number of bots and players of the server; a `MEET` line in the log gives the figure). `0` = every map counts as sparse. Of the stock maps, only dm_drydock is known to count as sparse. |
| `meetspawn` | 2000 | **Also moves human players' start points**, on sparse maps in Deathmatch and Team Deathmatch only. The game sends a character to the start point farthest from everybody. With this key every start point farther than this from everybody will do, and among them the less distant ones come up more often; a bot rather comes back near a player who has nobody around. Where no start point is that far, the game's rule applies. `0` = the game's rule. |
| `respawn` | 4 | Seconds before a dead bot comes back. |
| `classes` | 1 | Give bots the multiplayer classes (Smartgunner, Demolitions, Sniper, Gunner / Drone, Runner, Predalien / Maurauder, Striker, Stalker, Bezerker / Ivan, Dunya, Rykov, Dimitri). `0` = one basic character per species. |
| `classmix` | 1 | At each spawn a bot takes the class that the other bots of its species hold least (ties at random), so every class gets played, as players pick theirs. `0` = by slot: the first bot of a species is the first class and so on, so with few bots the last classes (Gunner, Stalker, Bezerker) never appear. |
| `mpweapons` | 1 | Bots fire the players' multiplayer weapons with their damage. `0` = the weaker single-player AI weapons. |
| `health` | 1.0 | Multiplier on the class health and armour (1 = same as players). |
| `damage` | 1.0 | Multiplier on the damage of the bots' weapons (1 = same as players). Without avp2bots the game's AI would do 0.75 (its medium difficulty factor). |
| `accuracy` | 0.5 | The bots' aim, the main difficulty setting. 1 = perfect aim and the narrowest weapon spread (a player standing still). Lower values widen the spread (0 = a player running) and add a human aim error: a few degrees at range plus a lag on moving targets (at 0.5: about 2 degrees plus 10 % of the target's speed). The Smart Gun has no aim error once its tracking has locked the target (`smartlock`), only its spread (it aims itself for players too), except on a cloaked Predator; a cloaked Predator doubles the error. Bots also notice enemies like a player: in 0.2 s up close, about 1 s at long range. |
| `firereact`, `awareness_fire_reaction_time` | 0.4 | Two names of one key. The reaction time before a Marine, Corporate or Predator bot's first shot at a player it has just found, in seconds (0 to 2). The bot turns first; the time starts once its weapon is on the target and varies by 25 % either way. It applies again after a change of target, or when the enemy has been out of sight for 1.5 s, not between bursts. The Smart Gun's lock (`smartlock`) runs during the reaction, not after it. Melee attacks, claws, tails and pounces are not delayed. `0` = fires as soon as the weapon is on the target. Set by `skill` unless written. Not used against other bots, and not for the disc (see `firereactbots`). |
| `firereactbots` | 0 | `1` = the reaction time also counts against other bots and for the disc. In matches between bots this weakens the Marines and helps the Predators. |
| `aimfar`, `aimfarerr` | 1750, 2 | From `aimfar` units on, the bots' aim gets worse whatever `accuracy` says, by `aimfarerr` degrees (0 to 10) per 1000 units beyond it. Locked weapons (Smart Gun, and the shoulder cannon and disc when they lock) are not affected, as for players. `aimfar = 0` = off. `skill` sets `aimfarerr` unless written. |
| `aimreturn` | 2.5 | Extra aim error, in degrees (0 to 10), when a bot answers a shot (a hit or a near miss) from an enemy it was not fighting. It fades over 2.5 s, and stays for a cloaked Predator beyond `cloakfar`, which only its shots give away. This error and the one of `aimfarerr` together never exceed 8 degrees. `0` = off. Set by `skill` unless written. |
| `cloakstill` | 0.6 | How well Marine, Corporate and Alien bots notice a cloaked Predator that crouches or stands still, from 0 (hardly) to 1 (as well as a running one). It scales the distance (`cloaknear`) and the speed at which they notice it: at 0.6, x0.77 crouched and moving, x0.46 standing still, x0.22 still and crouched. Walking upright gives no benefit. Neither does a Predator closer than 100 units, on fire, that has fired in the last 1.5 s, that hit the bot in the last 2 s, or that the bot saw moving in the last 1.5 s. Predator bots see cloaked Predators clearly, as players do. Set by `skill` unless written. |
| `cloak` | 1 | Predator bots spawn cloaked. |
| `skill` | 0 | One difficulty level for the bots, 1 (easy) to 6, that sets several keys at once; `0` = off, the keys decide. A key written in bots.cfg keeps its own value. Per level (1 / 2 / 3 / 4 / 5 / 6): `accuracy` 0.25 / 0.4 / 0.5 / 0.7 / 0.9 / 0.95; `seefactor` 0.6 / 0.8 / 1 / 1.4 / 2 / 2.5; `cloaknear` 250 / 300 / 300 / 400 / 500 / 700; `cloakfar` 600 / 700 / 800 / 1100 / 1500 / 2500; `cloakaim` 2.5 / 2.2 / 2 / 1.6 / 1.25 / 1.1; `cloakaimblind` 4 / 3.5 / 3 / 2.2 / 1.5 / 1.3; `alert` 3 / 4 / 5 / 7 / 10 / 12; `combatjump` 0.05 / 0.1 / 0.15 / 0.25 / 0.35 / 0.4; `humanjump` 0.1 / 0.2 / 0.3 / 0.45 / 0.6 / 0.7; `nearmiss` 0.3 / 0.45 / 0.6 / 0.75 / 0.9 / 1; `dodgechance` 0.2 / 0.35 / 0.5 / 0.75 / 1 / 1; `dodgereact` 0.25 except 0.15 at level 6; `dodgeearly` 0.35 except 0.5 at level 6; `firereact` 0.6 / 0.5 / 0.4 / 0.35 / 0.3 / 0.3; `aimfarerr` 3 / 2.4 / 2 / 1.8 / 1.6 / 1.5; `aimreturn` 3 / 2.5 / 2.5 / 2 / 1.75 / 1.5; `cloakstill` 0.5 / 0.55 / 0.6 / 0.65 / 0.65 / 0.7. Level 3 = the default bots. Levels 5 and 6 go beyond a person (players asked for an option "close to cheating"), mainly against cloaked Predators; level 6 notices a cloaked Predator that moves or fires up to 2500 units away (the rail gun's reach). A `bots.cfg` from an older release writes `accuracy`, `alert` and `combatjump`: put a `#` before these three lines, or the level does not change them. |
| `seefactor` | 1 | How fast the bots notice an enemy in view: 1 = 0.2 s up close, 1 s at 2000 units; 2 = twice as fast. |
| `cloakaim` | 2 | Aim error multiplier when a bot fires at a cloaked Predator it can see (its shimmer). |
| `cloakaimblind` | 3 | The same beyond `cloakfar`, where only the Predator's shots give it away (`hitback`). |
| `seecloak` | 1 | Bots see a cloaked Predator as a player does: up close (300 units, `cloaknear`) at half the normal speed, up to 800 units (`cloakfar`) when it runs (`cloakspeed`), has just fired or has just hit them; a still, silent Predator further away stays unseen. Only Predator bots see cloaked Predators clearly (the players' Predator vision does too). `0` = the single-player AI's eyes (a Marine bot was blind past 250 units, an Alien bot saw through the cloak). |
| `predheal` | 1 | Predator bots handle energy, health and the cloak as players do: the medicomp when below half health with no enemy around (30 energy, full health, 6 s without shooting and walking only, the cloak drops), the energy sift drops the cloak and is walk-only, and they cloak again 1.5 s after their last shot once the server's cloak delay is over. |
| `cloakfire` | 1 | a Predator bot turns its cloak off itself before a disc, plasma caster, shoulder cannon or spear shot, a sift or the medicomp, as players do: forced off by the shot, the cloak cannot come back for a few seconds and plays its loud overcharge sound; turned off by hand it does neither. It cloaks again after shooting (`predheal`). |
| `recloakquick` | 1 | With `cloakfire`: a Predator bot holding a weapon that never decloaks (wrist blades, combistick, spear gun, net gun, hotbomb) cloaks again 1.5 s after its last decloaking shot, even in a fight, as players keep their cloak with those weapons (after a disc throw they cloak again while the disc is out). `0` = the bot stays visible until the fight is over (4 s without a shot and no enemy in sight). |
| `predammo` | 1 | Predator bots have the players' ammunition: 9 spears per life, and one disc that comes back by itself or is recalled (5 or 10 energy) before it can be thrown again. A Stalker out of spears uses its disc. |
| `predlock` | 1 | The disc and shoulder cannon home only on what the players' auto-target would lock (the nearest visible character of the species the Predator's vision mode targets, in front of it, within 2236 units); a locked cannon shot goes for the upper torso, as a player's does. Like a player, a Predator bot locks only the species of its vision mode (heat: humans, electro: aliens, nav: Predators, normal: nothing), starts each life in normal vision and changes mode one key press at a time (0.25 s per press, then the game's 0.2 s transition). |
| `discspeedfree` | 1 | **Changes the game for human players too; off (1) by default.** Speed factor (0.5 to 3) of a Predator's disc thrown without a lock: `1.2` = 20 % faster. Locked discs and the flight back to the owner keep the game's speed. |
| `cloakcost` | 1 | **Changes the game for human players too; off (1) by default.** Factor (0 to 5) on the energy it costs to switch the cloak on (the game's: 5 of 54), rounded to a whole unit: `0.5` = 3, `0` = free. Staying cloaked costs little (0.1 a second). |
| `combatmove` | 1 | Marine and Predator bots strafe while they fire, in short checked side steps (they stood still for every burst). Predators also back away from a target that is too close. |
| `zigzag` | 1 | Alien bots zig-zag toward a target that is facing them. |
| `feed` | 1 | A hurt alien bot with no enemy in sight goes to a fresh body and heals on it as players do: a head bite (Drone, Runner) then claws (claw healing per hit: 5 on a Predator body, 1 on a Marine). |
| `headbite` | 1 | Drone and Runner bots head-bite a live target (an instant kill) when the players' auto-target would allow it (within 167 units, aimed at the head) and the victim is not facing them or is stunned or netted. |
| `tail` | 1 | Alien bots charge their tail (1.6 s) and strike with it up to 250 units, as players do. |
| `airtail` | 1 | an alien bot whose pounce missed a Marine or a Predator strikes it with an uncharged tail (the tail's first barrel: a light hit and a stun of about 2 s, up to 250 units) once the pounce's 750 ms are over (`switchtime`, counted from the launch): still in the air on a long pounce that has passed its target, else right after landing when the target is beyond its claws. Once per pounce, never on a victim already stunned. It then claws the stunned victim or pounces at it again, as players do. Needs `tail`. |
| `pouncestun` | 1 | An alien bot's pounce stuns its victim as a player's does (damage / the server's `PounceStunMod` seconds, by the game's own stun rule: Marines and Predators yes, aliens and exosuits no). |
| `pounce` | 1 | Alien bots pounce by the players' rule: at most every 2 s (the client's pounce delay), from the ground or a wall, when the target is beyond claw reach and within the class's level reach (Drone 720, Runner 605, Predalien 980 units), fully visible, with a clear line, after the bots' sight reaction. `0` = the single-player AI's 40 % die roll every 1-3 s. |
| `pounceflight` | 1 | A bot's pounce flies like a player's (launched along the aim with the client's lift, class pounce speed, half gravity, until it touches something) instead of the AI's arc that stopped at the predicted point; when a miss would land off the waypoints (a pit, a hazard) the bot keeps the AI's arc for that pounce. Its launch is a player's too: the ground it leaves does not end the pounce (the AI's did, on maps whose ground is made of world models such as Compound, where most bot pounces never left the ground). |
| `travelpounce` | 1 | an adult alien bot running along its route pounces ahead over open ground, as players cross maps, when its pounce is ready (2 s after the last one), the route runs straight and a player's flight launched along it lands on that route's floor, at least 320 units away. Never over a climb, a jump or a ladder; not with an enemy in sight within pounce reach (the attack pounce decides then). |
| `longpounce` | 1 | a Predalien bot's travel pounce may also cut the corners of its route: it flies straight to a point of the route about a pounce away when the route bends on its way there, provided it lands on the route's floor with a clear line onward, as Predalien players cross maps with the long pounce. Needs `travelpounce`. |
| `tracker` | 1 | Marine bots use the motion tracker as players do (front half circle, 1920 units, a sweep every 0.9 s, movers only): a new contact coming closer makes the bot turn toward it; it still has to see the enemy to shoot. `2` also re-faces at each sweep; `0` off. |
| `prefire` | 1 | a Marine bot holding the SADAR or the grenade launcher whose tracker shows an enemy coming closer out of sight fires at the floor where that enemy will come into view (the first point of its way that the bot can see), when that point is 300-1500 units away and its blast cannot reach the bot, as players do. At most once every 4 s. |
| `wallapproach` | 1 | Alien bots going for a target that faces them, 750 to 2500 units away, prefer routes over walls and ledges to the open floor in front of it. |
| `wallrun` | 1 | a Runner bot whose way runs straight for 256+ units beside a flat wall runs along that wall at 96 units above the floor instead of the floor (it climbs on, runs along, drops back at the stretch's end), as players keep their Runners on walls. A pounce at an enemy in reach can start from the wall. `2` or more: that many stretches of one route (1 = the first stretch only). |
| `wallambush` | 1 | Alien bots with nothing to fight sometimes wait 10-20 s on a wall above a busy route (found from the routes between start points and pickups and where people actually go), then drop or pounce. |
| `ammopickups` | 1 | Bots open the ammo boxes of their species like players and count the ammunition: Predator bots restock spears (9 at spawn, up to 27; boxes and spears stuck in walls), Marine bots collect the alternate ammunition players only get from boxes (pulse-rifle grenades, shotgun slugs, SADAR tracking rockets). |
| `altfire` | 1 | Marine bots use their alternate ammunition when they have it: pulse-rifle grenades at 300-1200 units, shotgun slugs from 300 units, SADAR tracking rockets after the client's 2 s lock on an enemy. |
| `hearsteps` | 1 | Bots hear footsteps, jumps and landings as players do (in multiplayer the game never told the AI; a player hears others' steps to 1000 units, through walls). A bot glances toward a clearly audible sound (0.3-0.6 s) and goes on, following it only if it keeps coming closer; no single-player 3-6 s search. Bots no longer speak single-player voice lines. |
| `hearshots` | 1 | bots hear gunfire as players do (each weapon's own sound radius; the game told only the single-player AI), and a bot with no enemy in sight heads for a fight it hears (at most every 6 s), as a player runs to gunfire. |
| `nearmiss` | 0.6 | an enemy's shot that strikes within 160 units of a bot, or flies past within 96, alerts it as a player hears spears or bullets strike around him and sees where they came from (the game told impacts only to the single-player AI). For 2 s the shooter counts as having hit the bot (a cloaked one is answered as with `hitback`), and a bot with no enemy in sight turns on the shooter and hunts it, with this chance (rolled at most once a second, so a second or third miss is likelier to be noticed). Set by `skill` unless written (0.3 / 0.45 / 0.6 / 0.75 / 0.9 / 1). `0` = off. |
| `hearbreak` | 1 | bots hear a window or prop break, as players hear its debris sound (radius 1000), and turn toward it if the one who broke it is their enemy. Few stock maps have breakable windows (Hanger, Outpost4, Alley, Depot, Bunker, the Evac versions, suk-stronghold_2). |
| `hearlevel` | 0.3 | How loud a sound must be to make a bot react (1 - distance / radius): 0.3 = steps within 700 units, jumps and landings within 420. |
| `huglike` | 1 | Facehugger bots hunt like facehugger players: the players' leap (500 units, 2 s apart, flying on until it touches something), victims chosen as a person would (stunned or netted first, then not looking at the hugger and alone), no head-on charge at a group. |
| `hugbody` | 1 | Keep a body awake while a facehugger bot is on it, so the chestburster comes out on time (the engine stops updating objects no player is near; with a human on the server the body froze and the bot fell back to a 30 s timer). |
| `cbhide` | 1 | Chestburster bots run and hide until they grow (out of enemies' sight, far from them and from start points, low traffic), as a 50-hit-point chestburster player does, and bite back only when cornered. |
| `smallsight` | 1 | Bots notice small targets more slowly, as a person does: chestbursters, facehuggers and crouching Marines or Predators (sight rate x the square root of their height / a Runner's, at least x0.5). Standing adults are not affected. |
| `survgroup` | 1 | Survivor: bot survivors stick together as survivor players do. One far (more than 500 units) from every other survivor, bot or player, goes to the nearest; one with another survivor close holds its ground and looks again every 5-10 s. Measured: rounds ending with every survivor mutated 78 -> 55 % (3-minute rounds, 12 bots). |
| `survhunt` | 1 | Survivor: a bot mutant with nothing to fight goes where a survivor was last heard (a shot in the last 8 s within 3000 units, or footsteps within 1000), give or take 200 units. |
| `huntgroup`, `hunttrack` | 0, 0 | Hunt: the same two behaviours for the prey (stick together and hold) and the hunters (go where prey are heard). Off: measured together, they slowed the game by a fifth (deaths per map 186 -> 155, role swaps 63 -> 50) with no change in who wins, and Hunt is about the action. |
| `clawspread` | 1 | Bot melee strikes (claws, combistick) keep their barrel's spread, as players' do; the single-player AI made all vectors converge on one point. |
| `clawclose` | 1 | an alien bot closes in to about half its claws' reach before clawing (the blows spread: only point-blank does the victim take them all), never swings at a target beyond its reach, and circles a stunned or netted victim, as players do. |
| `playerburn`, `playerlimbs`, `playerrecoil`, `playerhits`, `alwaysrun` | 1 | Remove single-player AI rules players do not have: napalm killed an AI outright (players burn over time); Drone bots lost legs and crawled; the AI waited for its recoil animation to fire; the AI was immune to its own splash, its teammates and alien acid pools; it walked while investigating. Each `0` brings the AI rule back. |
| `ladders` | 1 | Marines and Predators may climb ladders. Aliens never do. A bot whose route changes while it is on a ladder (a fight on the ladder, a new goal) climbs on to the end the new route needs. |
| `breakways` | 1 | Where players break a pane, a grate or a weak wall to go on, a bot stops, breaks it with what it has in hand and goes through. What nobody can get open is left alone until the next map. Broken things stay broken until the next map, as always. |
| `lifts` | 1 | Bots call, wait for and ride the lifts the generator found. |
| `liftcabin` | 1 | The same for lift cabins with a switch inside. |
| `swim` | 1 | Bots swim across deep water, at the surface, and climb out where players can. They do not dive. They keep out of water that hurts or carries people away. |
| `lowways` | 1 | Bots go crouched through vents, ducts and low doors (63 to 120 units high), on maps whose `.nav` has them. `0` = the lines are not read. `2` = a test aid: bots look for these places. |
| `ladderfire` | 1 | a Marine or Predator bot on a ladder aims and fires at an enemy in sight within its weapon's range and not more than 50 degrees above or below it, in bursts at its weapon's rhythm, and goes on climbing, as players shoot from ladders (the single-player AI never fires while it climbs: a bot attacked on a ladder did not answer). Not with a melee weapon in hand. |
| `wallwalk` | 1 | Alien bots climb walls to reach ledges and upper floors (like Alien players). |
| `deathmatch` | 1 | Bots play in Deathmatch. |
| `teamdeathmatch` | 1 | Bots play in Team Deathmatch (the teams are the species, as for players). |
| `lifecycle` | 1 | Follow the server's alien lifecycle option (Deathmatch and Team Deathmatch): with it on, alien bots spawn as facehuggers, a facehugger that gets a human or a Predator turns into a chestburster on the body, and the chestburster grows into a Drone (from a Marine), a Runner (from a Corporate) or a Predalien (from a Predator), as for players. Any death starts again as a facehugger. |
| `hunt` | 1 | Bots play in Hunt, with the server's hunter and prey races and ratio. The species counts add up to the number of bots; each bot takes its role by the players' join rule. |
| `survivor` | 1 | Bots play in Survivor, with the server's survivor and mutant races (Marine, Alien or Predator; Corporate with `corporateraces`). The species counts add up to the number of bots; they all start each round as survivors. |
| `overrun` | 0 | Bots play in Overrun, with the server's defender and attacker races and lives, by the players' rules: a round ends when a team has nobody with lives left (or at the time limit: the defenders win), each survivor of the winning team scores a point for himself and his team, kills give no frags. With `fill`, the bots fill the two teams as in Evac (`evacattackers`). The stock Overrun teams are Corporates (defenders) and Aliens: set `corporateraces = 1` too. The Overrun maps (`worlds\multi\overrun\over_*`) need their `.nav` files. |
| `evac` | 1 | Bots play in Evac, with the server's defender and attacker races and lives. With `fill`, the bots fill the two teams (players count in their team); with fixed counts, only the species of the two races play. |
| `evacattackers` | 0.5 | Evac with `fill`: the attackers' share of players and bots (0 to 1). `0.5` = even teams; a lower number gives the defenders more bots, for example 0.45 with `fill = 11`. |
| `evacbalance` | 1 | Evac and Overrun with `fill` of 6 or more: when a team has won two rounds in a row on a map, one bot changes sides (two at most, and each side keeps at least three). The result is kept per map in `botnav\evacbalance.txt`, so the map starts there next time; delete the file to start again from `evacattackers`. |
| `evacgate` | 1 | Evac: on maps where a switch opens the evacuation zone, the defender bots go and work it. |
| `evactask` | 1 | Evac: on maps where the way to the zone opens in several steps, the defender bots do them as players do: they fetch the hacking device or the blowtorch where it lies, hack the panel, cut the locks, enter the number code. |
| `splashsafe` | 1 | A bot does not fire a rocket, plasma bolt or grenade whose straight line meets a wall, door or character inside the blast radius around the bot (its own explosion would hurt it, as it would a player), and it keeps its splash weapons for targets beyond the blast + 64. Measured in Hunt: bots' self-explosion damage -65 %, kills unchanged. |
| `splashprops` | 1 | With `splashsafe`: solid props (model crates, railings, walkways) and bodies in front of the muzzle count too, and the bot does not fire while its muzzle is inside a wall or a teammate. Without it a SADAR bot could fire at a far target and have its rocket burst beside it (Survivor test: 6 SADAR suicides per 12 rounds without it, 0 with it). |
| `switchtime` | 0.7 | Seconds a weapon a bot has just taken needs before it fires, as a player's weapon change (the pulse rifle's grenades are its alternate fire: no delay). `0` = the AI's instant switch (a Predator threw its disc and fired its pistol in the same instant). An alien's pounce counts as one: after landing, its claws, tail and head bite wait this long, as a player's claws come back after the pounce weapon. |
| `smartlock` | 0.6 | Seconds the Smart Gun's tracking needs to lock a new target (or one it has not shot at for a second); until then the bot aims like a person, with the `accuracy` error. `0` = the lock is instant. |
| `crawl` | 1 | A Predalien bot (taller than many doorways) crouches through passages lower than itself, as a Predalien player does. It also climbs and jumps onto ledges too low for it to stand on (`crawlclimb`, `lowjump`). `0` = it avoids every low passage (with `headroom`). |
| `stance` | 1 | a Predalien bot in sight of an enemy with a gun, facing it and beyond its claws, goes from crouching to standing and back (half a second each) as it closes in, as players keep its weak head hard to hit. Crouched it is slower (260 against 350). |
| `flamemark` | 2 | A Marine bot with the flame thrower only sets a strong target alight (300+ health and armour: a Predalien, a heavy Predator) and then takes a stronger weapon, as players do, instead of burning it to death. `2` = and only when the fire buys something: a cloaked Predator (any class), whom it shows; once he burns the bot takes its stronger weapon. Against a strong target or a Predator of any class in plain view the bot keeps its pulse rifle (more damage per second than the flames, and no two weapon changes), with its grenades when it carries some. `1` = the mark on every strong target, cloaked or not (before 2026-12-10). `0` = the flame thrower on everything close. |
| `railclose` | 1 | a Sniper (or Dunya) bot keeps its rail gun up close instead of taking the pistol, as players do (a 400-damage slug against 35 a pistol bullet); the pistol stays for a target within 160 units and for an alien within 300 (one slug a second misses a fast alien). `0` = as before: the AI took the pistol from 250 to 750 units. |
| `pipepred` | 0.5 | with `launcher`: the chance (rolled once per target) that a Sniper bot also lobs its timed grenades at a lone Predator, at the launcher's ranges (564-1200 units, fully in view). `0` = only aliens and groups, as before. |
| `longrange` | 1 | human bots fire their guns as far as the multiplayer bullets fly (the barrels' Range: pulse rifle 3500, Smart Gun and minigun 3000, pistol 1500, rail gun up to 8000) instead of the single-player AI's 1000-3000; a Sniper bot holds its ground and shoots from that far instead of walking in to 2500. Far shots miss more by themselves (the aim error is an angle). The shotgun is left as it was. `0` = as before. The weapon ranges are set once per server process: a change takes effect after a server restart, not at the next map. |
| `farengage` | 1 | With `longrange`: pulse rifle, Smart Gun and minigun bots open fire from afar (up to 3000 units for the pulse rifle, 2500 for the others) instead of walking toward their target without firing until it is 2000 (pulse rifle) or 1500 units away; their strafing legs still bring them closer while they fire. `0` = as before 2026-12-19. As `longrange`: a change takes effect after a server restart. |
| `launcher` | 1 | A Sniper bot uses its grenade launcher (12 timed grenades at spawn, as a player; more from ammo boxes): it takes it instead of the rail gun for a target fully in view 564-1200 units away (outside its own 500-unit blast) that is an alien or stands within 300 units of another enemy, never with a friend inside the blast, and goes back to the rail gun a second after that stops being true. Each change takes `switchtime`. `0` = the launcher is never used (before 2026-12-10). |
| `pipeprimary` | 1 | Ivan's grenade launcher (his first weapon with `gllob`) stays in use while he has grenades, as for a player; `launcher` decides only for the Sniper and Rykov. `0` = the `launcher` rule for Ivan too (from 2026-12-10): he was left with the flame thrower and the shotgun and ran at far targets with them. |
| `burstfix` | 1 | A bot's burst starts a quarter of a shot interval early. Without it the first shot of a burst was refused by a rounding error at most times of a level; a server above 7.5 frames a second fired one frame later, a slower one never: the Smart Gun bot stood in its firing pose, its fire sound looping, with no bullet and no damage until its target was gone. `0` = the old timing. |
| `burstsight` | 1 | A bot's burst ends once its target has been out of sight for 0.3 s, as a player lets go of the trigger. Without it a burst ran to its end whatever happened (Smart Gun: 30-60 rounds, 2-4 s): the bot stood still emptying it into the wall its target had stepped behind, no damage done. `0` = the whole burst (before 2026-12-10). With `firereact` above 0, a burst also ends when the bot changes its target. |
| `weaponpickups` | 1 | Only when the server runs with class weapons off (`ClassWeapons = 0` in the server's `[Preferences]`, "Class weapons" in the Host menu): Marine and Predator bots spawn with the players' standard set (pistol and pulse rifle; shoulder cannon and wristblades), walk to the weapon pickups of the map when they have nobody to fight, take the weapons they lack and hold the best one their target is in range of. `0` = bots keep their class's weapons in that mode and ignore the pickups. No effect with class weapons on (there are no weapon pickups then). Not the same thing as `classes = 0`, which gives bots the single-player characters and their weaker weapons. |
| `pounceaway` | 0 | a Predalien bot at 40 % of its health or less whose pounce has just missed an enemy (not an alien) that faces it, beyond its claws and within 1500 units, leaves the fight for 6 s toward a place away from that enemy, pouncing along its way when it can (`travelpounce`), as players do with this slow class instead of walking into the gun. A victim it has stunned is fought, not left. Off by default: in tests the retreat seldom found a pounce and its route could pass the enemy. |
| `endpause` | 1 | During the end-of-level scoreboard and the pause between Evac rounds, bots stand still, are invulnerable and fight nobody, as players are then. `0` = bots keep playing behind the scoreboard. |
| `cloaknear`, `cloakfar`, `cloakspeed` | 300, 800, 250 | How bots see a cloaked Predator (`seecloak`): within `cloaknear` units always, within `cloakfar` when it moves faster than `cloakspeed` units/s, has just fired or has just hit them. |
| `evacguards` | 0 | Evac: the share of attacker bots that hold the evacuation zone itself instead of hunting. Measured at 0.4: defenders won more often (69 % of rounds instead of 52 %), the split hunters lose; kept for servers that want campers. |
| `evacgroup` | 0 | Evac: defender bots regroup before heading to the zone. Measured: no gain. |
| `nametags` | 1 | A bot carries its scoreboard row id as a player carries his client id: its name shows under the crosshair like a player's, and a Marine player's Smart Gun no longer locks on Marine bots (the client takes a character's team from that id). Needs `scoreboard`; a bot without a row (16-row limit) has neither. |
| `netescape` | 1 | A netted bot cuts its way out with its blades, claws or knife, as players do (the net breaks after 100 damage: aliens in 2-4 strikes, a Predator's wristblades in 2, a Marine's knife in about 20). `0` = it lies there for the whole net time (12 s). |
| `heavywalk` | 1 | A bot holding the Smart Gun, the SADAR or the Minigun walks, as a player must with them (no running, no wall walking, lower jumps). |
| `travelswitch` | 1 | With `heavywalk`: a bot holding the Smart Gun, the SADAR or the Minigun with nobody in sight, no motion-tracker contact and no hit for 4 s takes its best other weapon (shotgun, pistol) to run on its way, and the heavy weapon again when the tracker shows someone coming or an enemy shows beyond 400 units (a closer one is fought with what the bot holds); after taking it back it keeps it at least 12 s. As players do ("heavy humans have to switch to a lighter weapon from time to time to run faster"). `0` = the bot walks with its heavy weapon. |
| `stunfire` | 1 | A stunned bot cannot move but still turns and fires, as a stunned player; so does a Predator bot hit by an EMP grenade (10 s without moving, energy emptied, cloak off, as a Predator player). `0` = the single-player AI's stun (it does nothing until it ends: no aim, no fire, no turn). |
| `stunlike` | 1 | a stunned bot plays a stunned player's "Stunned" animation, aims worse (`stunaim`) and turns slower (`stunturn`), as a stunned player's client does (a wobbly view, a quarter of his mouse sensitivity). |
| `stunaim` | 3.0 | With `stunlike`: the aim error multiplier while stunned (my choice, for the players' wobbly view). |
| `stunturn` | 0.25 | With `stunlike`: the turn rate multiplier while stunned (a stunned player's mouse sensitivity). |
| `pouncecry` | 1 | An alien bot's pounce plays the pounce cry the players hear from a pouncing player. |
| `backpedal` | 1 | Marine bots back away while they shoot at an alien or a blade-wielding Predator closer than 600 units, as players make room. |
| `seeburning` | 1 | A burning enemy is noticed twice as fast, and a burning Predator is seen through its cloak (its flames give it away). |
| `alert` | 5 | Seconds a Marine or Predator bot keeps watching where a live enemy left its sight before it goes back to roaming. `0` = off. |
| `nofear` | 1 | A bot that takes a hard hit keeps aiming and firing. The single-player AI had a "damage fear": a hit worth a large share of its remaining health made it drop its aim and look for a retreat node for 0.75 to 3 s, and multiplayer maps have no such nodes, so the bot stood there and stared. `0` brings it back. |
| `hurtswitch` | 1 | A bot turns on the enemy that is hurting it, as a player does: when it has no target, when its target is out of sight, when its target has not hurt it for 3 s, or when the attacker is much closer than its target; at most one such change per second. `0` = the single-player AI's rule (a change at most every 5 s, and only to an attacker whose weapon is stronger than any that hurt it before). |
| `hurtbreak` | 1 | With `hurtswitch`: a hit that makes the bot turn on its attacker ends the move or the burst it was in. The AI only looks at who hurt it between actions, so a bot ran on, or finished a burst at a far target, while an enemy clawed it from behind. |
| `hitback` | 1 | A bot hit by a cloaked Predator beyond `cloakfar` turns to where the hit came from and fires back for 2 s after each hit, with three times its usual aim error (inside `cloakfar` it already did, with twice the error). It still needs a clear line to the Predator. `0` = a cloaked Predator beyond `cloakfar` is never fired at. |
| `backsafe` | 1 | The side and backward steps of a Marine or Predator bot in a fight (`combatmove`, `backpedal`) never end within 300 units of another enemy the bot knows of (one it sees, has heard in the last 2 s or was hurt by in the last 3 s) when that brings it closer to that enemy. |
| `spawnprotect` | 1 | Bots spawn with the players' spawn protection: invulnerable until they are 200 units from where they spawned (`InvulnerableLeash`), 15 s have passed (`InvulnerableTime`) or they attack or re-cloak (a player's fire or cloak key), with the players' sounds; shots pass through a protected bot as through a protected player. Not for a chestburster or an adult that appears in place. |
| `spawnwatch` | 1 | Bots do not go for a player or a bot that is still spawn-protected (it cannot be hurt yet): their eyes pass over it, and they notice it with their usual reaction time once the protection ends. |
| `burnaim` | 2.0 | The aim error multiplier while a bot burns (flames cover a burning player's screen; the factor is my choice). A locked Smart Gun aims itself. `1` = none. |
| `nocorpselook` | 1 | Bots ignore bodies, blood and death cries (the single-player AI turned to look at the body of the one it had just killed and walked over to it). |
| `killmove` | 1 | when a bot's target dies it moves on for 8 s instead of the AI's 5-12 s wait where its target fell (the bots "watching the body" players see). A new enemy still takes it into a fight. |
| `orphanblasts` | 1 | The rocket, grenade or plasma bolt of a bot killed before it landed still explodes. In the stock code the blast of a shooter who no longer exists never went off (and its object stayed until the end of the level); a player's object outlives his death, a bot's does not. |
| `nestedcreate` | 1 | Fixes an engine leak behind the servers' slow memory growth. When an object is created during another object's creation (a Marine or Predator bot's weapon and gear models are created while the bot itself is), the engine lost the first object's property list: about 1.1 KB per Marine and 1.8 KB per Predator bot spawn, never freed. Each creation now leaves the engine's list as it found it. It turns itself off, with a NESTEDCREATE line in the log, if the server's `server.dll` is not the 2002 one the fix was written for. A map start or `/botreload` applies a change. |
| `emptysounds` | 1 | Fixes a second engine leak. The engine keeps a server-side sound until it has been sent to every connected client, so with nobody connected it kept every sound forever (mostly the Predator disc hitting walls: about 0.6 KB per Predator bot spawn on a server with only bots). While no client is connected, sounds that nobody can hear and no code holds (no handle, no loop) are no longer handed to the engine. A map start or `/botreload` applies a change. |
| `lfh` | 1 | At start, the server asks every heap of its process for the low-fragmentation heap (Windows mostly has it already). It made no measurable difference to the memory growth on Wine: its causes were leaks, now fixed (see `nestedcreate` and `emptysounds`). |
| `census` | 0 | Diagnostics: every 60 s, the log counts the level's objects per class (CENSUS lines). |
| `meleereach` | 1 | A Predator bot strikes with its blades or combistick by the weapon's reach and the target's speed, and finishes a swing it began (the AI broke off each swing as soon as the target stepped back). |
| `meleedance` | 1 | after each blow on an alien a Predator bot backs off to one side for half a second, out of the acid the hit alien bleeds (150 units), as players do instead of trading blows. |
| `predmelee` | 0.5 | the chance (rolled once per target) that a cloaked Predator bot goes in with its blades or combistick on a Marine or Corporate that does not face it: it closes from 1200 units instead of firing while the human is not after it (not facing it, not targeting it), as Predator players stalk and strike, and from 350 units it goes in even at a human facing it. Once it has gone in it keeps at it up to 1400 units. Not on aliens (acid), not while netting or healing. `0` = the AI goes into melee only when a target comes close. |
| `listbots` | 0 | Count the bots as players in the server list (the master server and the in-game browser), named `[B] <class> <n>`. One slot always shows free while there is room for a person, so the server never looks full to someone who wants to join; when people alone fill it, the real count is shown. Consider saying "bots" in your server name. |
| `scoreboard` | 0 | Bots get a row on the players' scoreboard (`[B] <class> <n>`) with their frags and score, and "X killed Y" messages; with `nametags`, their name under the crosshair and their team for the Smart Gun. Players + bot rows stay under 16. On our live servers since 2026-11-12. |
| `combatjump` | 0.15 | the chance that a Marine or Predator bot jumps at the start of a strafe leg. |
| `jumpcontext` | 1 | With `combatjump`: the chance is doubled when the bot is shot at (hit in the last 1.5 s, or its target fired toward it in the last 0.6 s) and halved otherwise, then halved again when a wall is within 200 units on either side. Players jump when they are shot at and where there is room. Test: 27 % fewer jumps, 53 % of them under fire, 79 % in the open; balance unchanged. `0` = the flat chance. |
| `crouchjump` | 0.3 | the chance per second that a Predator or alien bot whose target is in sight 64-300 units away crouch-jumps (crouches a fifth of a second, then jumps: the spring jump, much higher), as players do close to someone to throw his aim. At most once every 3 s. 0.3 is a sensible value. |
| `stuckjump` | 1 | a bot that has run against something for a second without moving jumps, as a player does (a lip, a pipe, an edge its box catches). At most once every 2 s. |
| `stuckpush` | 1 | With `stuckjump`: a bot pushing in place on its path, its speed gone (a wall stops a body dead), jumps after 0.6 s; pushing in place again at the same spot, it leaves that link of its path for 60 s and finds another way, in a fight too (`STUCKPUSH` line). `0` = as before 2026-12-19: only a bot still running fast in place jumped, and one held by a wall in a fight pushed on until its path changed (1-20 s). |
| `reachlevel` | 1 | A bot's waypoint more than 48 units above it (a ledge's top, a spring jump's top, a walkway it fell from) counts as reached only once it is up there (its spring jump), or the bot finds a path from where it stands after 1.5 s (`REACHLEVEL` line). `0` = the stock AI's rule, made for its own single-level volumes: a point was reached from under it, seen from above, and so were all the points on the same line, and the bot ran on into the wall. |
| `stuckrepath` | 1 | a bot that has not moved for 6 s takes a new path from where it stands at once, around the waypoint link it was stuck on (that link is left out of its paths for 60 s), instead of pushing on until it is respawned 18 s later (`STUCKAVOID` / `STUCKREPATH` in the log). A bot waiting for the next round in Evac, or at the end-of-level scoreboard, no longer counts as stuck. `0` = only the respawn. |
| `keeppose` | 1 | A bot keeps its weapon pose through a weapon switch, as a player does. Without it the model had no weapon pose for 0.15 to 1 s at each switch and held its gun in one hand (players: "he held the minigun as if it was a pistol"). |
| `animfix` | 1 | The bots' multiplayer models lack some single-player animations the AI asks for (one of the two minigun and smart gun idles, the investigate idle, dodges). The model then kept its previous animation, after a weapon switch the old weapon's: a bot could hold its minigun in its pistol pose. A bot plays the same weapon's nearest animation instead. Missing transitions are never replaced: a stand-in would loop and the transition never end (a bot only aims during one). |
| `facemove` | 1 | A Marine, Corporate or Predator bot that walks its path with its target in view keeps facing the target and strafes along the path, as a player looks at his enemy while he moves. Without it the AI turns its whole body along the path and back to shoot (players: "turning too much around the pivot"). A path leg behind a bot that cannot run backward keeps the old turn. |
| `pathflow` | 1 | A bot running its path keeps its speed through each waypoint and turns onto the next leg at once. `0` = as the stock AI: it stopped dead at every waypoint and set off again at its next think (0.1 s later, from a standstill), which cut every run into short steps (players: "bots still stop for 1-2 seconds"). The end of a path and the legs before a jump, drop or ladder keep their stop: at a drop's edge the bot stops and turns to its landing before it runs off, as the stock AI. |
| `flowedge` | 1 | With `pathflow`: where the floor ends within a body past a waypoint along the bot's way in (a walkway's corner, a ladder's shaft), the bot keeps the stock stop there instead of carrying its speed over the edge while it turns. `0` = it flowed through every waypoint (2026-12-19 A/B: human falls 3.9 a match against 2.4 without pathflow). |
| `stylefix` | 1 | A bot whose animation style was set to the single-player "Combat" style (the stock attack and lurk code does it) goes back to the standard style at once: the MP characters have no animations in that style, and with none the bot cannot move (it stood still up to 16 s with a path; 2026-12-19 traces: 12 such stops of 5 s or more in 12 matches on dm_compound, prod too). Players' characters only have the standard style. `0` = off. |
| `popwalk` | 1 | A human or Predator bot within 24 units of its next waypoint (the game's AIPopDist) is moved onto it at once by the game; a step in the way stopped that short and the bot stood there, the move starting and ending at every update, until its goal changed (2026-12-19 traces: 2-8 s, 15 units from a point at the foot of steps on dm_dropzone). Now it runs the rest of the way, which climbs the step. `0` = off. |
| `animwait` | 0.25 | How long (seconds, 0.1 to 5) a bot's animation may wait to switch to its next set before the switch is forced. Some animations never send the break the switch waits for, and the bot stood in place with a path to follow. `1` = as before 2026-12-19. |
| `discdodge` | 1 | a Marine or Predator bot that sees a Predator's disc coming at it jumps aside at the last moment (`dodgeearly`: a third of a second before, half a second at skill 6), as players do; with a heavy weapon (Smart Gun, SADAR, Minigun) it walks aside and jumps lower, as an encumbered player (`dodgeheavy`). At most once every 1.5 s. |
| `dodgechance` | 1 | With `discdodge`: the chance a bot tries to dodge a disc it sees coming (rolled once per disc). Set by `skill`. About half the tries fail anyway (the disc homes): with 1, bots dodge about a quarter of the discs that would hit them. |
| `dodgereact` | 0.25 | With `discdodge`: how long (seconds) a disc must have flown before a bot can react to it. Set by `skill` (0.15 at level 6). |
| `dodgeearly` | 0.35 | With `discdodge`: a bot dodges a disc that will reach it within this many seconds (0.15 to 1). Set by `skill` (0.5 at level 6). |
| `dodgeheavy` | 1 | With `discdodge`: Smart Gun, SADAR and Minigun bots dodge discs too, walking aside and jumping lower as an encumbered player does. `0` = they never try (before 2026-12-19: half the disc hits on human bots). |
| `dodgewith` | 1 | With `discdodge`: a bot already moving sideways when it dodges goes on that way, as a player keeps his strafe and jumps. A bot that had to turn its strafe around took off with no sideways speed (2026-12-19 traces: 57 % of those dodges were hit, 17 % of the ones already under way). `0` = always away from the disc's line. |
| `dodgefast` | 0.7 | With `discdodge`: the dodge jumps once its sideways speed reaches this share of the run speed (at most 0.15 s later): a jump keeps the speed it took off with, and a homing disc lags only a body that crosses its path fast (2026-12-19 traces: 58 % of the dodges that took off under 100 units/s sideways were hit, 10 % of those at 300 or more). `0` = the jump 0.06 s after the strafe starts, as before. |
| `dodgelead` | 0 | With `discdodge` (try-out, no gain measured: 0.2 and 0.15 tried 2026-12-19): the dodge strafes at once and jumps only when the disc is this many seconds away (0.1 to 0.5); it needs 256 units of floor to the side, else the plain dodge. `0` = off. |
| `dodgehop` | 0 | With `discdodge` (try-out, no gain measured: 0.2 and 0.12 tried 2026-12-19, about half those hops were still hit): with no floor to either side, the bot jumps where it stands when the disc is this many seconds away (0.1 to 0.5). `0` = off. |
| `dodgejump` | 1 | With `discdodge`: the dodge is made in the bot's own updates: it strafes away from the disc's line at once, then jumps from that strafe and keeps strafing in the air until it lands. `0` = as before 2026-12-19, when the dodge was set from the disc's flight and the bot's next update cleared it: the bots almost never left the floor. |
| `predjump` | 0.6 | the chance per second that a running Predator bot jumps while it has an enemy, on its way to the fight and in the middle of a strafe (half of that while it roams with no enemy), as Predator players hop to be harder to hit. The run jump (half a second in the air), only where the floor goes on level for the jump and beyond and the path runs straight; never over a ladder, a drop or a jump. `0` = only `combatjump` and `crouchjump`. |
| `humanjump` | 0.3 | the same for Marine and Corporate bots: the chance per second that a running human bot jumps while it has an enemy, on its way to the fight and in a strafe (half of that while it roams with no enemy); a bot that walks with a heavy weapon hops in its strafes too. Set by `skill` unless written (0.1 / 0.2 / 0.3 / 0.45 / 0.6 / 0.7). `0` = off (human bots jumped only in their strafe legs, `combatjump`, before 2026-12-18; players: "jumps 30 % of the time while running and 70 % while engaging"). |
| `bunnyhop` | 0 | try-out, off by default: Marine, Corporate and Predator bots hop again as soon as they have run this many strides (1 to 8; a stride ~0.3 s) on the floor since their last landing, wherever a hop is safe (straight level way or strafe leg ahead, at a run), instead of the `humanjump`/`predjump` chances. `2.5` = one jump every 2-3 steps. `0` = off. |
| `springjump` | 1 | Predator bots spring-jump onto ledges 60 to 220 units up (hut roofs, the sides of ramps, crate stacks) where the map's `.nav` has the links (`sj` lines, made by `navbuild.py` since 2026-12-18): at the wall's foot the bot crouches a fifth of a second and jumps from the crouch, as a player, at most once every 2 s; a bot that lands below twice takes another way for 60 s. Old `.nav` files have no such links (the key then does nothing); older servers skip the lines. `0` = off. |
| `jumpstand` | 1 | A Predator bot stands up once its crouch jump (`crouchjump`) or spring jump (`springjump`) has landed, as a player lets the crouch key go. `0` = as before 2026-12-19: it stayed crouched, at crawl speed, most often until it died (7-9 % of all Predator time). |
| `springcost` | 0.7 | how much a Predator bot's spring jump costs in its path search, in times its old cost (1.5 times its length + 150; 0.2 to 3): lower = more spring jumps, taken whenever they save a little running. `1` = as on 2026-12-18 (about one spring jump every 5 minutes per Predator). |
| `highdrop` | 1 | Predator and alien bots jump down from heights of 260 to 900 units (320 to 900 in a `.nav` built with the present generator) where that is the shorter way (`hd` lines of the `.nav`, made by `navbuild.py` since 2026-12-19): Predators take no fall damage up to 1024 units (FallDistSafe), aliens none at all; human bots keep the ordinary drops (up to 260, or 320 with the present generator; they are hurt from 320). Navs from 2026-12-20 on give each `hd` line its landing past the edge and keep only openings an adult alien fits through (48 units): the bot walks to that landing (before, it headed for the lower waypoint, which can lie under the upper floor, and stood on the edge). Old `.nav` files have no such links (the key then does nothing); older servers skip the lines, and read only the first five fields of the new ones. `0` = off. |
| `climbcost` | 2 | how much an alien bot's wall climb costs in its path search, in times its length (0.5 to 4): 2 = the climbs are taken only when they save a lot of running; lower = aliens take the walls more often (shortcuts over walls and ledges). |
| `rearmjump` | 1 | a bot's jump is allowed again once it stands on the ground. The engine refuses a jump until the jump key is let go, which the client tells the server for players; for bots only the game's scripted nav jumps and wall walks did it, so a bot that had made one jump had its next jumps refused until then (4 in 10 of the bots' jumps, every species, before 2026-12-18). `0` = as before. |
| `predrange` | 1 | Predator bots fight from the players' ranges: they stop closing in and open fire once inside 1800 units with the disc or the shoulder cannon (both home on the players' auto-target up to 2236), 2200 with the spear gun (a spear flies at 20000 units/s), 1400 with the plasma pistol, and they throw the disc from 200 units on. `0` = the single-player AI's ranges: it ran to within 1000 units (spear gun 1275) of its target before its first shot. |
| `netplay` | 1 | Predator bots use the net gun as players do: 3 nets per life (more from ammo boxes, 6 at most); now and then they take it on purpose for a target in clear sight 150-600 units away; never at a target already lying in a net, and not again for 6-10 s; they take another weapon as soon as the net is out and run up to a netted target they can reach in a second and a half with their blade. `0` = endless nets, thrown only within 255 units when no other weapon suits the range. |
| `hotbomb` | 1 | Striker and Stalker bots carry their class's 3 remote bombs (no ammo box gives more, for players either). Now and then they throw one at a target in clear sight 314-1200 units away (it goes off on a direct hit and sticks to walls and floors), keep the detonator in hand a moment, and set their bombs off by hand when an enemy is within 175 units of one, the bot itself and its teammates out of the blast. `0` = no remote bombs. |
| `score` | 1 | Kills by and of bots count: a player who kills a bot gets the frag and the bot's class score; a player killed by a bot is not counted as a suicide; in Team Deathmatch bot kills count for their team. `0` = bots never change scores. |
| `log` | 1 | Write `avp2bots_bots.log` (spawns, deaths, status, stuck reports). About 70 MB a day with 12 bots. |
| `logmax` | 20 | Size in MB at which the log is renamed `avp2bots_bots.log.1` (replacing the previous one) and started again, so at most two files are kept. `0` = never. |
| `debug` | 0 | Very verbose movement and animation log. |
| `statusevery` | 2 | With `debug`: seconds between a bot's STATUS lines (0.1-0.2 to trace how one moves). |

### Keys to leave alone

These keys switch single rules of the bots on and off: `1` = on, `0` = the behaviour before the rule, unless the text says otherwise. They are there to find out which rule is to blame when something goes wrong. Leave them as they are, and out of your `bots.cfg`.

**Finding the way, stuck bots**

| Key | Default | Meaning |
|---|---|---|
| `roamcheck` | 1 | A bot walks only to places it can really get to. |
| `goalreach` | 1 | Bots go to a gunfight they hear, to health and to armour only where they can get to. |
| `roamout` | 1 | A bot in a small place that it can leave only by a drop goes on to the rest of the map. |
| `leavestart` | 1 | A bot in a start area with only a way out goes to the main area. |
| `spawnplaces` | 1 | Team Deathmatch, Hunt and Survivor: a bot whose start point is cut off from the map takes a place near its own race's start points. |
| `unreach` | 1 | An enemy no path leads to is shot at from a place that sees him, or else left alone for 10 s. |
| `nowayfast` | 1 | With `unreach`: such an enemy is given up at once when no way at all leads to him, also by bots with guns. |
| `passfar` | 1 | An enemy given up like that is fought again only from where the bot can shoot him. |
| `cornerstart` | 1 | A path does not begin in a dead corner when a better place is right beside the bot. |
| `startrail` | 1 | The way to the first point of a path is checked at every height of the body. A railing's bar stopped bots. |
| `skipclear` | 1 | The first points of a path are skipped only where the body gets straight to the next one. |
| `endwall` | 1 | A path ends at a point with a straight way to the place, not behind a wall from it. |
| `endroom` | 1 | A walk to a place where something was heard ends where the body has room. |
| `pointheld` | 1 | A point that a bot cannot reach by a few units, because its body is too wide, counts as reached. |
| `popagain` | 1 | A bot that stops short of the same point again and again finds a new way. |
| `lineback` | 1 | A bot held by a wall beside its way, or past the point it was going to, finds a new way at once. |
| `linejump` | 1 | With `lineback`: a Marine or Predator under a ledge it can jump up jumps first. |
| `cornerstep` | 1 | A bot held by a corner it overlaps by a few units steps aside. |
| `cornerslip` | 0 | The same for a bot held on one side only, before anything else is tried. Off: `cornerstep` does it earlier and better. |
| `ladderslide` | 1 | A bot that pushes against the corner of a ladder's frame goes round it. |
| `overpath` | 1 | A bot that landed on a floor above its path takes a new one. |
| `offedge` | 1 | A bot standing on something the graph does not have walks straight off it after 3 s (`OFFEDGE`). |
| `offwall` | 1 | `offedge` also on a ledge whose waypoints near by are all behind a wall. |
| `offfight` | 1 | A bot off the graph is not taken out of the match while it fights an enemy in sight, for 30 s at most. |
| `propgo` | 1 | A bot shut in by props or players walks straight on after half a second. |
| `wedgefree` | 1 | A bot caught inside a door or a wall is put beside it, 24 units away at most. |
| `slidehop` | 1 | A bot that slides on a bank too steep to walk up jumps. After two jumps it takes another way. |
| `linkbar` | 1 | A climb, drop or jump that stuck two bots is used for the rest of the map only where nothing else leads there (`LINKBAR`). |
| `learnkeep` | 1 | The spot where two bots got stuck is not removed from the graph if that would cut start points off from the main area or from the evac zone (`LEARNKEEP`). |
| `trapout` | 1 | Deathmatch, Team Deathmatch and Hunt: a bot in a small part of the map that leads nowhere respawns after 10 s (`TRAPOUT`). |
| `trapswim` | 1 | The same for a bot swimming in a basin with no way out, in every game type. |
| `traproom` | 1 | Bots do not enter a room whose door shuts by itself and opens only from outside. |
| `raisedwall` | 1 | A way is not used while a wall raised by a switch stands in it. |
| `wallup` | 0 | An older rule for such walls: a bot stuck at one leaves all ways through it. Off: `raisedwall` does it better. |
| `floorgone` | 1 | A way over a floor that is gone for now, such as a glass tile shot out, is not used until the floor is back. |
| `stuckfar` | 1 | `STUCK` is written only for a bot that stayed near its place for 6 s without an enemy, not for one that went away and came back. |
| `setfix` | 1 | A bot that has no animation for its pose, and so cannot move, gets one. |
| `windgo` | 1 | In a wind that carries people off, bots do not stop for a tracker contact, and they lean against the wind. |

**Doors, switches and things that break**

| Key | Default | Meaning |
|---|---|---|
| `touchdoor` | 1 | A bot beside the trigger of a shut door sets it off. |
| `touchside` | 1 | A shut door that its trigger opens from one side only is no way from the other side. |
| `doorbutton` | 1 | Buttons that the map maker built as small doors are pressed too. |
| `doorside` | 1 | A switch on the other side of a shut door is not pressed through the door. |
| `doorretry` | 1 | A door that does not answer just after it shut is tried again soon, before it counts as locked. |
| `doordeaf` | 1 | A door that stays deaf for a while after it shut: the bot takes another way, or waits in front of it. |
| `doorwake` | 1 | Keeps every moving door of the map working as if a player were near. The game lets doors rest when no player is about. |
| `idledoor` | 1 | A door with the Use key that leads nowhere is left alone. |
| `leafstep` | 1 | A bot waits a step clear of a door leaf that slides across its way. |
| `hatchlid` | 1 | Bots walk over a shut floor hatch. Only bots that want to go through it open it. |
| `doorcrush` | 1 | A bot takes no damage from a hinged door that swings into it; a player steps back. |
| `breakfloor` | 1 | A bot that stands on a pane or grate it has to go through breaks it under its feet. |
| `breaklong` | 1 | A bot goes on breaking a thing as long as the thing takes damage. |
| `gateagain` | 1 | Evac: a switch that already stands "on" is worked again when the zone has shut. The defenders choose their way again when the zone opens or shuts. |
| `pushguard` | 1 | Prevents a crash or a hang of the server program when a turning door or object pushes a character. It is a fault of the game itself. Leave it on. |

**Lifts**

| Key | Default | Meaning |
|---|---|---|
| `liftmid` | 1 | A bot starts a lift only with its whole body over the platform. |
| `liftwait` | 1 | A bot that waits for a lift stops where it waits, clear of the shaft. |
| `liftfoot` | 1 | A bot counts as on a lift only when the platform is under its feet. |
| `liftgate` | 1 | A bot waits for a lift's own doors, which open some time after the lift has stopped. |
| `liftleave` | 1 | A bot gets off as soon as the lift has arrived, also in a fight. |
| `liftfree` | 1 | A bot whose head holds a lift up between two levels steps to the middle of the platform. |

**Ladders**

| Key | Default | Meaning |
|---|---|---|
| `ladderhatch` | 1 | A bot opens a hatch across a ladder's shaft from the ladder, waits up to 8 s until it is open, and climbs on. |
| `ladderexits` | 1 | Use the ladder links found with the generator's wider rules (a ladder that starts above the floor, a landing a jump away). |
| `ladderjump` | 1 | A ladder that starts above a player's head is jumped onto, and let go of at its lower end. |
| `ladderstand` | 1 | A Predator bot lets go of the crouch key before it climbs (it hung on the ladder for good). |
| `ladderstraight` | 1 | A bot goes straight to its ladder, and round the ladder's panel when it gets no nearer. |
| `ladderround` | 1 | A bot that stands behind a ladder's panel goes round it. |
| `roundalt` | 1 | With `ladderround`: the second try goes round the other side. |
| `ladderturn` | 1 | A bot held on a ladder goes back to the end it came from. |
| `ladderlet` | 1 | On a ladder the graph does not know, a bot climbs up when its way goes on above, and lets go otherwise. |
| `ladderslant` | 1 | Leaning ladders are climbed along their slope. |
| `ladderupright` | 1 | A ladder whose top landing is far away, but which does not lean, is climbed upright. |
| `slantbox` | 1 | With `ladderslant`: a ladder that goes straight up where the bot climbs is known as such at once. |
| `laddergraph` | 1 | A bot on a long ladder does not count as lost. |
| `alienladder` | 0 | `0` = ladders never catch an Alien bot, which climbs walls. `1` = they can, as before. |

**Jumps, drops and falls**

| Key | Default | Meaning |
|---|---|---|
| `preferdrops` | 1 | An Alien jumps down rather than climbing down where both lead to the same place. |
| `dropclear` | 1 | A drop's landing point is moved where the whole body clears the floor it leaves. A bot that fell more than 120 units under its path takes a new one (`FELL`). |
| `dropdoor` | 1 | A door that is shut when the map loads does not close the drop behind it. |
| `dropexact` | 1 | A bot goes to the middle of its landing place and stays over it until it falls. |
| `dropturn` | 1 | A bot turns back under the ledge it left only once it has fallen below it. |
| `dropwatch` | 1 | A drop is judged only when the bot stands again, not while it is in the air. |
| `dropcrawl` | 1 | A crouched bot that crawled past the edge of its drop is noticed and finds a new way. |
| `dropbar` | 1 | A ledge whose only way on is a drop that does not work is no longer a goal. |
| `landback` | 1 | The landing place may be moved back towards the edge when the hole ends right behind it. |
| `landopen` | 1 | The landing place is looked for as if the panes and grates on the way were already broken. |
| `lowland` | 1 | A step down of less than 40 units ends where the body has room, not in the wall across. |
| `crawldrop` | 1 | A crouched Predalien keeps clear of the edge when it drops, like any other bot. |
| `brimlow` | 1 | A Predalien takes no drop over a rail under a ceiling too low for it. |
| `jumparc` | 1 | A jump flies its whole arc, also over the edge of a ledge. |
| `springhang` | 1 | A long jump onto a ledge that is open underneath starts clear of its lip. |
| `glidestop` | 1 | A jump or a climb ends without the speed of its last step. Bots flew on over the edge. |
| `airaccel` | 1 | A bot that runs off an edge gains no more speed in the air than a player does. |
| `airsteer` | 1 | A bot that falls towards a void steers back to a floor, as a player does with his keys. |
| `edgebrake` | 1 | A bot slows down or stops before an edge that its speed would carry it over into a void. |
| `faceedge` | 1 | A bot that faces its enemy while it walks does not side-step over an edge. |
| `pouncevoid` | 1 | No pounce that would end in a void if it missed. |
| `pouncewide` | 1 | A pounce on the way is taken only where the whole body fits. |

**Aliens on walls**

| Key | Default | Meaning |
|---|---|---|
| `climbkeep` | 1 | A new path found half way up a wall goes on with the climb instead of letting go. |
| `climbchase` | 1 | It then begins at the end of the climb nearer to the enemy. |
| `climbmerge` | 1 | An Alien goes up a shaft with openings one above the other in one climb, without a stop at each. |
| `crawlside` | 1 | A Predalien goes through the middle of a narrow opening, not along its post. |
| `footroom` | 1 | The walk to the foot of a climb ends where the body has room. |
| `wallstart` | 1 | At the foot of a climb an Alien takes the wall as soon as it touches it. |
| `glideroom` | 1 | Ways up and down a wall run where the body has room. |
| `glidehold` | 1 | An Alien holds on to the wall its leap ends at. |
| `leapwall` | 1 | A leap goes to the wall's real surface, also on slanted walls. |
| `wallflag` | 1 | No wall runs and no leaps onto walls where the map forbids climbing. |
| `wallhold` | 1 | An Alien lets go of a wall after 0.2 s without it, as a player does. |
| `wallturn` | 1 | An Alien on a wall is not turned round by things that are not solid, such as the area of a ladder. |
| `wallguard` | 1 | An Alien that was carried through a wall in one step is put back. |
| `wallspeed` | 1 | An Alien keeps to its top speed on walls: `1` = where the wall ends, `2` = everywhere, `0` = off. |
| `floorsnap` | 1 | A bot that changes its size on a wall or in the air stays there. It was put on the floor far below. |
| `swimclimb` | 1 | An Alien leaps out of the water onto a wall and climbs on. |
| `clipwet` | 1 | Such a leap ends on the wall, not swimming on it. |
| `ambushleap` | 1 | A wall ambush also uses walls that begin high above the floor. |

**Low places and small bodies**

| Key | Default | Meaning |
|---|---|---|
| `widebody` | 1 | Use the `.nav`'s room lines: paths keep an adult Alien's body off corners and out of passages too narrow for it. |
| `headroom` | 1 | Bots too tall for a low place (the Predalien) keep out of it, unless they can crouch through. |
| `headlearn` | 1 | A Predalien held at the head by a doorway crouches through it from then on. |
| `headrays` | 1 | With `headlearn`: the doorway is looked for at four heights. |
| `crawlreach` | 1 | A Predalien ends each crouched step where it leads, and keeps crouched up to the end of a low passage. |
| `crawlearly` | 1 | ... and crouches 60 units before it. |
| `crawlroom` | 1 | With `crawlearly`: only where it has room to stand. |
| `crawlmerge` | 1 | The crouched steps of a straight low passage are walked as one. |
| `crawlclimb` | 1 | A Predalien also climbs onto ledges too low for it to stand on. |
| `lowjump` | 1 | It jumps crouched onto such a ledge. |
| `lowduck` | 2 | How a Predalien crouches in low places: `2` = as a player does with the crouch key, `1` = that way only at drops and where there is little room, `0` = as before. |
| `smallstep` | 1 | Facehuggers and Chestbursters hop up steps that are too high for their small body. |

**Water**

| Key | Default | Meaning |
|---|---|---|
| `swimlift` | 1 | A swimming bot rises and sinks at the players' speed. `0` = with the AI's keys only, about 30 units a second. |
| `waterstart` | 1 | A bot in deep water starts its way in the water, also when it touches the ground. |
| `wetstart` | 1 | The same for one that bobs at the surface. |
| `bedstart` | 1 | A Predalien that stands on the bed of a pool starts its way in the pool, not on the deck above it. |
| `pullwater` | 1 | A bot stuck in water that pulls it down respawns at the first report. |
| `acidout` | 1 | Bots that fell into a liquid that hurts look for the way out. Needs a `.nav` with such ways, and `swim`. |

**Items and the map's creatures**

| Key | Default | Meaning |
|---|---|---|
| `itemlock` | 1 | An item seen only through a locked door is left alone. |
| `itemwall` | 1 | An item behind a wall is left alone. |
| `pickupban` | 1 | Health or armour that a bot stands at and cannot take is left alone for a minute. |
| `npcimmune` | 1 | Creatures of the map that cannot be hurt are no targets. |
| `npccage` | 1 | Nor are creatures behind glass or bars. |
| `npcstill` | 1 | A creature the bot cannot get at is given up after 6 s, not 16. |

**Fights and rules**

| Key | Default | Meaning |
|---|---|---|
| `ghostkills` | 1 | A kill by a bot that is dead itself (both struck at once, a shot still in the air, fire) counts for it, as for a player. |
| `volumehurt` | 1 | Areas of a map that hurt only players (lava, an electric fence, the ground under a map) hurt bots too. |
| `meleestale` | 1 | A blow whose target is gone ends at once. |
| `matenoise` | 1 | A mate that strikes or fires at nothing is no call for help. |
| `zonearound` | 1 | Evac: the attackers wait round the zone only in places they can get to. |
| `zonestand` | 1 | Evac: a bot that stands in the zone or waits for its group does not count as stuck. |
| `oversearch` | 1 | Overrun: an attacker that hears nobody looks for the defenders at their start points. |
| `meetwalk` | 1 | With `meet`: the enemy nearest on foot is meant, and the bot goes to a place on the way to him, not behind a wall. |

### Test aids

Never on a public server.

| Key | Default | Meaning |
|---|---|---|
| `meetdummy` | 0 | The first bot stands in for a player: `1` = it only walks about, `2` = it stands still. |
| `swimdebug` | 0 | A `SWIMDBG` line twice a second for every swimming bot. |
| `voidtrace` | 0 | More about falls in the log: `1` = the way through the air before a death in a void, `2` = every fall over 100 units, `3` = every frame. |
| `testsleepbody` | 0 | An old try-out: a body held by a Facehugger rests at once. |

## Commands

The same commands work from three places:

- **In game, as server controller.** First take control with `<serv> control <password>` (the `SCPassword` of your server config), then type for example `<serv> addbot marine sniper`.
- **In the dedicated server window.** Type the command with a leading slash, for example `/addbot alien`.
- **From a script.** Write commands, one per line, into `botnav\command.txt`. The server runs them within a second, logs the answers and deletes the file.

| Command | Effect |
|---|---|
| `addbot [marine\|alien\|predator\|corporate] [class]` | Add a bot. With no species, it fills the species with the fewest bots (Corporates only once there is a Corporate bot). `addbot sniper` also works. |
| `removebot [name\|species\|all]` | Remove the last bot, or one matching the name or species, or all of them (`kickbot` is an alias). |
| `bots` | List the bots and their classes (`botlist` is an alias). |
| `botcount <marines> <aliens> <predators> [corporates]` | Add or remove bots to reach these numbers (turns `fill` off). Without the fourth number, no Corporates. |
| `botfill <players>` | Keep the server at this many players with bots (see `fill`); `botfill 0` turns it off and keeps the current bots. `addbot`, `removebot` and `botcount` also turn it off. |
| `botreload` | Re-read `bots.cfg` and apply its counts. Some keys wait for the next map: see below. |
| `botlearnblock <x> <y> <z>` | Test aid: takes the spot around these coordinates (48 units each way) out of the bots' graph until the next map, as if two bots had got stuck there. Answers "kept open" when that would cut the map in two (`learnkeep`). |
| `bothelp` | One-line help. |

### When a change in `bots.cfg` takes effect

- **At once, with `botreload`:** the number of bots and most keys.
- **At the next map:** the keys that decide what is read from the `.nav` file or looked up when the map starts. `botreload` takes the new value, but the graph in use stays as it is: `lifts`, `liftcabin`, `lowways`, `lowjump`, `widebody`, `breakways`, `preferdrops`, `dropclear`, `dropdoor`, `ladderhatch`, `ladderexits`, `hatchlid`, `swimclimb`, `acidout`, `traproom`, `floorgone`, `doorbutton`, `itemwall`, `evacgate`, `evactask`, `zonearound`. The same goes for a new `.nav` file.
- **At the next start of the server:** `longrange`, `farengage`, `gllob`.

## Several servers on one Windows account

Give each server a `TEMP` folder of its own. At its start the game writes a file with a fixed name, `sres.dll`, to the `TEMP` folder and loads it. Two servers that start at the same moment spoil each other's file. One of them then shows the box "Unable to load the game binaries" and waits for a click: it runs, but nobody can join it. This is rare (we saw it once in about 1500 starts), and it is a fault of the game, with or without bots. A running server also keeps the file open, so later ones leave extra files in that folder that nobody deletes.

One `.bat` file per server:
```
set TEMP=C:\avp2temp\server1
set TMP=%TEMP%
if not exist "%TEMP%" mkdir "%TEMP%"
cd /d "C:\Games\Aliens vs. Predator 2"
start "" AvP2Serv.exe -config server1
```
Use a full path, and another folder in each file. If you cannot do that, start the servers some seconds apart.

## Maps

The nav generator builds the waypoint graph from the map file: walking, drops, jumps, ladders (Marines and Predators) and wall climbs (Aliens, up to 800 units). It then checks that every multiplayer start point leads into the main play area. See `docs/nav_report_dm.md` for the current list.

- Bots open the doors players open with the Use key, press the switch beside a door, walk into the triggers that open doors, use teleporters, ride lifts and break what is in the way. They only do so where the `.nav` file says so. The stock maps' files have none of these lines, except for doors.
- **Install the `.nav` files and `object.lto` of the same release.** An older `object.lto` skips the lines it does not know, but it takes swim waypoints for ordinary ones without a link, and its bots then fail their paths.
- On a map marked `check`, bots still play, but some areas are cut off from others. Typical causes are doors worked by a script, and places people cannot leave either.
- Start points that are cut off for a kind of bot (for example above a pit only an Alien can climb out of) are listed in the `.nav` file; bots of that kind do not spawn there. Players are not affected.
- A bot that stays stuck, or ends up somewhere the waypoints do not cover, is removed and respawned automatically.

### The Ultimate Mappack 3

The release page has a second download, `avp2bots-ump3-nav-<date>.zip`: the `.nav` files for the community [Ultimate Mappack 3](https://ump.avpunknown.com/downloads.html). The maps themselves are not in it.

1. Install the bots, and put the pack's `UMP3` folder into the game folder.
2. Make the server load both, `botmod` last, in `customrez.txt` (`install.bat` only writes the `botmod` line: edit the file after you ran it):
   ```
   [Rez]
   Rez0="UMP3"
   Rez1="botmod"
   ```
3. Copy the `.nav` files of your game type from the zip into `botnav\` (the files, not the folder):

   | Folder in the zip | Game types | Maps |
   |---|---|---|
   | `dm` | Deathmatch, Team Deathmatch, Hunt, Survivor | 515, and 8 more whose files are in the main download |
   | `evac` | Evac | 26 |
   | `overrun` | Overrun: set `overrun = 1` too, and `corporateraces = 1` if a team is Corporate | 13 |

   A few maps are in more than one folder, with the start points of that game type: take the file of the game type you play.
4. Put the maps in the server's rotation, for example `Map00 = "worlds\multi\dm\dm_outcast"`.

Many of these maps are large: `bigmapfill = 14` adds bots where they are needed. The pack's other Evac, Overrun and Survivor maps are not in the zip: bots do not play well enough there yet, or we have not tested them.

### Adding a custom map

You need Python 3, the `navgen` folder of the repository and the map's `.DAT` file (from the game's `Worlds\Multi\<type>` folder or, for a map packed in a `.rez` file, with `navgen\extract.py`).

1. **Export the map:**
   ```
   py -I navgen\dump_world.py maps\MYMAP.DAT
   ```
   Do this again for maps you exported with an older version. The export now marks the surfaces Aliens cannot climb and turns doors and other brushes as the game does.
2. **Build the graph:**
   ```
   py -I navgen\navbuild.py maps\out\MYMAP.obj --objects maps\out\MYMAP.objects.json --out nav --no-png
   ```
   Give the start points of the game type with `--start-prop`: `MP_DM` (the default), `MP_TeamDM`, `MP_Hunt`, `MP_Survivor`, `MP_Evac`, `MP_Overrun`. **Evac and Overrun need theirs**, otherwise the roles of the teams and the switches of the zone are not looked at. Most maps take one to a few minutes. A map with panes and grates is built several times and can take 20 minutes.
3. **Read the last lines of the output:**
   - `spawns inside 10/11`: start points in the main area. Close to all of them is good; under half, look at the map before using it.
   - `stranded spawn at ...`: a start point bots leave out. Human players still use it.
   - `final graph: ... waypoints`: a few hundred is a small map. Above 14,000 the bots seldom meet: see `bigmapfill` and `meet`.
4. **Copy `nav\<map>.nav` to `botnav\`** next to `AvP2Serv.exe`. The file must have the map's name; for a map in a sub-folder, its base name.
5. **Play one match with bots only** (`fill = 6`) and look at `avp2bots_bots.log`:
   - `NAV ...` lines at the map's start: what was read. `LIFTS 2 of 3`, `HATCHMISSING`, `BREAKMISSING` or `TASK ... not on this map` = the `.nav` names an object the map does not have: wrong version of the map.
   - `damaged file` in the line `WORLD ... nav=missing`: the `.nav` file was cut or changed by hand. The number of its `n` and `e` lines must match its head.
   - `STUCK` at the same place again and again, or many `PATHFAIL`: a fault of the graph there. One or two `STUCK` a match are normal.
   - `UNSTICK`, `TRAPOUT`, `NOSTART`: a bot was removed and respawned. Rare is fine.

**Options for one map.** Try without any first.

| Option | When |
|---|---|
| `--add-fix low` | Vents, ducts or doors lower than 120 units are the only way to a part of the map, or to pickups. It is off by default: it adds waypoints, and few maps gain from it. Compare `spawns inside` with and without. |
| `--code PAD,HANDLE,BUTTON,SHOWN,DIAL,PLACES,DIGITS` | Evac: a number lock is on the way to the zone. The seven words are the names of the map's objects (`{i}` = place, `{d}` = digit, `{w}` = digit as a word) and the two counts: see `--help` and the `wheel` lines in `navgen\FORMAT.md`. |
| `--start-prop NAME` | Another game type than Deathmatch (above). |
| `--max-climb`, `--max-drop`, `--max-slope`, `--jump` | The map has a wall higher than 800 units that Aliens must climb, or a drop, slope or step just past the limit. |
| `--lift REGEX` | A lift the generator does not recognise as one; the pattern matches the door's name. |
| `--closed-doors REGEX` | A door that looks open to the generator and never opens. |
| `--weak-floor REGEX` | Panes in a floor that break under a player's shots. |
| `--no-climb X0,Z0,X1,Z1` | Aliens try to climb something they cannot, in this rectangle. |
| `--hop "X,Y,Z>X,Y,Z"` | A jump the generator does not find, from the first point to the second. |
| `--slant` | A ladder leans under an overhang and gets no link. |
| `--no-fix NAME` | Switches one of the generator's rules off for a map it harms. The names are in the `FIX` list at the top of `navbuild.py`. |
| `--add-fix NAME` | Switches on a rule that is off by default (the list `OFF` below it). Besides `low`: `bigpocket` for a map where Aliens get into a large area and never come out again. |

### Lines of `avp2bots_bots.log`

`log = 1` writes these. Those with * need `debug = 1`.

| Line | Meaning |
|---|---|
| `WORLD`, `NAV` | The map, its `.nav` file and what was read from it. `nav=missing` with a reason = no bots on this map. |
| `STUCK`, `STUCKPUSH`, `PATHFAIL` | A bot that does not get on, one that pushes against something, one without a way to its goal. |
| `UNSTICK`, `TRAPOUT`, `NOSTART` | A bot that was taken out and respawns: stuck or off the graph, in a dead end, never moved from its start point. |
| `OFFEDGE`, `FELL`, `OVERPATH`, `SLIDEHOP`, `WEDGED` | A bot on something without a waypoint, one that fell off its path, one that landed above it, one that slid on a bank, one caught in a wall. Each finds a new way by itself. |
| `VOIDDEATH` | A bot fell to its death, with the place and what it was doing. |
| `LINKBAR`, `LEARNBLOCK`, `LEARNKEEP`, `HEADLEARN`, `DROPBAR` | What the server learned from bots in trouble, until the next map. |
| `UNREACH` | An enemy no path leads to. |
| `NPCIGNORE`, `NPCCAGE` | One of the map's own creatures that is left alone: it takes no damage, or it is behind glass or bars. |
| `ITEMWALL`, `ITEMLOCK`, `PICKUPBAN` | An item that bots leave alone. |
| `MEET` (at the map's start) | Whether the map counts as sparse. `MEET <bot> to ...`* = one walk toward an enemy. |
| `MEETQUIET`, `FILLCALM` | Nobody died for a while; bots were added because they met too few enemies. |
| `LIFTS`, `LIFTDONE`, `LIFTFAIL`, `LIFTGATE`, `CABINS`, `CABIN` | Lifts found, rides, failures (the link is avoided for 60 s), waits for a lift's doors. |
| `HATCH`, `HATCHOPEN`, `HATCHFAIL`, `LADDERUSE`, `LADDEREND`, `LADDERHANG` | Hatches and ladders. |
| `TRAPROOM`, `RAISEDWALL`, `DOORSIDE` | Doors that bots treat with care on this map: a room that shuts behind them, a wall a switch raises, a switch on one side only. |
| `BREAKWAYS`, `BREAKWAY`, `BREAKWAYFAIL`, `BREAKWAYOPEN`, `BREAKSTAT` | Panes and grates: found, broken, not broken. |
| `SWIMEND`, `SWIMDEAD`, `SWIMOUTFAIL`, `SWIMSTUCK`, `SWIMSTAT` | Swimming; `SWIMDEAD` = a bot died in the water. |
| `ACIDIN`, `ACIDOUT` | A bot fell into a liquid that hurts, and got out. |
| `EVACBALANCE` | A bot changed sides. |
| `GATES`, `GATE`, `GATEPRESS`, `TASKS`, `TASKITEM`, `TASKWORK`, `TASKDONE`, `TASKNOW`, `TASKNOWAY`, `TASKGOAL` | Objectives in Evac: `TASKNOW` = the step the defenders are at, `TASKNOWAY` = no path to it. |

`avp2bots_crash.txt` gets a note when the server loads its first map: `engine lock held` is the normal case. `engine lock busy, loading without it` or `engine lock not found, loading without it` = the protection against a crash of the game at that moment is not active; the server runs as before.

## Game types and teams

- **Deathmatch** is free-for-all, as for players: the game always allows friendly fire in Deathmatch, so every bot fights everyone, its own species included.
- **Team Deathmatch**: the teams are the species. Bots never target their teammates. With friendly fire off, bots and players of the same team cannot hurt each other (the game only checks this between two players; avp2bots applies the same rule to bots).
- **Survivor**: bots follow the players' rules. Everyone starts as a survivor; in the tag phase the first kill makes the first mutant; then mutants hunt survivors and every survivor killed (or killing himself) mutates; a round ends when no survivor is left or at the time limit, and everyone starts again as a survivor. Bots score like players (+10 per survivor killed as a mutant, +1 a second alive as a survivor), visible on their scoreboard rows when `scoreboard = 1`. Bots and players are invulnerable during the interlude and between rounds, as players are.
- **Hunt**: bots follow the players' rules. Roles are given by the hunter/prey ratio, a prey that kills a hunter swaps places with him (bots respawn as the other race after 2 seconds, as players do), hunters score frags, and when the balance needs someone to switch, a bot is moved before a player.
- **Evac**: bots follow the players' rules. The teams are the defender and attacker races (Marines and Aliens by default); every bot has the round's lives (`DefenderLives`, `AttackerLives`) and waits out of lives, or when added during a round, until the next round, as players do. A defender bot inside the evac zone counts like a player there (the evacuation countdown starts, 11.5 s). Defender bots head for the zone and hold it; attacker bots go where defenders are heard, wait on the defenders' way to the zone or around it, and rush the zone when the countdown starts. With nobody connected, the bots start the game themselves. Maps: they need a `.nav` (built with `--start-prop MP_Evac`); `evac_verloc`, `evac_colony`, `evac_auriga`, `evac_fury151` and `evac_gauntlet` are ready. `evac_alley` (the zone on a roof), `evac_hanger`, and the scripted `evac_moria` (lever, Balrog) and `evac_nostromo` (self-destruct sequence) are not.
- **Corporates** (`corporates`, `fillcorporates`, `corporateraces`): a fourth team in Team Deathmatch and one more species in Deathmatch; in Hunt, Survivor and Evac they play only when the server's settings name Corporate as one of the two races and `corporateraces = 1`. A facehugger that gets a Corporate grows into a Runner, as for players.
- **Overrun** (`overrun = 1`, off by default): bots follow the players' rules, shared with Evac: the teams are the defender and attacker races (Corporates and Aliens when the server names none; `corporateraces = 1` for Corporate bots), every bot has the round's lives and waits out of lives until the next round, a round starts with no player in after the game's 20 seconds, and at its end the winning team's bots with lives left score a point each, as its players do. There is no objective: bots roam and fight as in Team Deathmatch; with `huntgroup` and `hunttrack` set, the defenders stay together and the attackers go where they are heard, as in Hunt. With `overrun = 0` there are no bots; the server log says so at map start.

## Known limitations (planned work)

- By default bots have no row on the scoreboard and there is no "X killed Y" message for kills involving a bot; their kills still count (see `score`). `scoreboard = 1` adds both.
- Bots pick up ammunition (`ammopickups`), and weapons only on a server without class weapons (`weaponpickups`). Marine bots take health and armour when hurt. Predator bots have 9 spears per life and one disc (`predammo`).
- Predator bots use energy like players: 54 points, 6 per plasma pistol shot, 3 to 8 per shoulder cannon shot depending on the charge, 5 to cloak then 0.1 per second, 30 for the medicomp. When it runs out, or when it is below half with no enemy around, the bot uses the energy sift: 4.5 seconds without shooting, walking only, the cloak drops, then full energy (the players' sift animation). The medicomp and the re-cloak follow `predheal`.
- A bot stuck for 6 seconds takes another way (`stuckrepath`). When two bots get stuck at the same spot, that spot is removed from the bots' navigation until the next map (`LEARNBLOCK` in the log), unless that would cut the map in two (`learnkeep`). Bots stuck for about 18 seconds are respawned.
- Bots and players respawn by the players' rule: at the start point of their species whose nearest player or bot is farthest away. In the original game this rule only counts players, so a player could respawn next to a bot and the reverse. On sparse maps `meetspawn` changes this rule.
- Borrowed from the single-player AI or chosen for the bots, rather than copied from players:
  - a cloaked Predator is seen and draws the bots' fire within 300 units, or within 800 when it runs, has just fired or has just hit the bot (a player sees its shimmer or its shots); a still Predator further away stays unseen (`seecloak`);
  - the Smart Gun bot aims like the players' self-aiming Smart Gun (only the weapon spread once locked, `smartlock`), except at a cloaked Predator;
  - Predator bots fight in melee with their class's weapon: the combistick for the Maurauder and Bezerker, the wristblades for the Stalker and Striker (60 per hit for both);
  - the human habits: when a Predator bot heals or cloaks again, how long a strafe step lasts, when an alien bot feeds or tries a head bite (the single-player alien's alternate-weapon rhythm: a 30 % chance every 1 to 4 s).
- Bots fire at the players' rate (taken from the players' weapon animations: Smart Gun 15 shots/s, pulse rifle 8, flame thrower 6.4, rail gun and SADAR about 1), in bursts with short pauses. Alien bots strike with their class's claws (Drone 40, Runner 30, Predalien 60) and a charged tail, and pounce with their class's pounce damage (Runner 195, Drone 150, Predalien 175, as players); Predator bots use the combistick in melee (60, the damage of the multiplayer wristblades) and charge the shoulder cannon between shots.
