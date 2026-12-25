"""Assemble a server-ready avp2bots release: release/avp2bots-<date>/ and a .zip of it.

Layout (copy the contents next to AvP2Serv.exe):
  botmod/object.lto        our server game code
  botnav/<map>.nav         waypoint graphs (every nav/*.nav, test files excluded)
  botnav/bots.cfg          default settings, commented
  customrez.txt.example    loads botmod/ last
  ADMIN.md, README.md      documentation
  LICENSE                  MIT (our files)
  install.bat, uninstall.bat, avp2bots-setup.ps1   quick install into the game folder / removal

Usage: py -I tools/package.py [--lto server/out/object.lto] [--name avp2bots-test]
       py -I tools/package.py --docs <public tree>   README, ADMIN.md, LICENSE and setup files from that tree
"""
import argparse
import datetime
import os
import shutil
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))

DEFAULT_CFG = """# avp2bots settings: one "key = value" per line, '#' starts a comment.
# The server reads this file at every map start; '/botreload' re-reads it at once.
# Every key is described in ADMIN.md.

# Bots per species (used when fill = 0)
marines = 2
aliens = 2
predators = 2
# Corporates, the fourth species (humans like the Marines: Ivan, Dunya, Rykov, Dimitri)
corporates = 0
# Bots per class (optional): 'class = count' sets those bots' class for good, e.g.
#   smartgunner = 2
#   sniper = 1
# Classes: smartgunner, demolitions, sniper, gunner / drone, runner, predalien /
# maurauder, striker, stalker, bezerker / ivan, dunya, rykov, dimitri. The species' count becomes
# their sum (or stays higher if you also write marines = ... etc.; the extra bots mix the classes).

# Keep the server at this many players, bots making up the difference and balancing the teams (0 = off)
fill = 0
# fill also adds Corporates in Deathmatch and Team DM (where the server and the map allow Corporate players)
fillcorporates = 0
# bots also play in Hunt, Survivor, Evac and Overrun when one of the server's races is Corporate
corporateraces = 0
# bots play in Overrun (defenders against attackers with lives; needs the over_* maps' .nav files)
overrun = 0
# the grenade launcher reaches 1500 units and Ivan holds it first (0 = the single-player AI's 750,
# 1 = always, -1 = only when Corporate bots may play)
gllob = -1

# Seconds before a dead bot comes back
respawn = 4

# Multiplayer classes and weapons, like players (0 = single-player characters and AI weapons)
classes = 1
# Each spawn takes the class the species' other bots hold least, so every class gets played (0 = by slot)
classmix = 1
mpweapons = 1

# Multiplier on the class health and armour (1 = same as players)
health = 1.0

# Difficulty in one setting: skill 1 (easy) to 6. 3 = the default bots, 4 = a strong player,
# 5 = beyond a person (twice the sight speed, cloaked Predators noticed from much further and
# answered with a near-normal aim), 6 = more still (aim 0.95, cloaked Predators that move or fire
# noticed up to 2500 units away). 0 = off (the keys below decide). A key written here keeps its
# value: with skill 6 and accuracy 0.7 the bots keep level 6's awareness with a weaker aim.
skill = 0

# Difficulty: aim from 0 (wide spread and a large human aim error) to 1 (perfect aim),
# and damage multiplier (1 = same as players)
# accuracy = 0.5
damage = 1.0

# Movement: ladders (Marines, Predators), wall climbing (Aliens)
ladders = 1
wallwalk = 1

# Predator bots spawn cloaked
cloak = 1

# Play like players (each 1 = the players' rule, 0 = the single-player AI's; see ADMIN.md):
# bots see cloaked Predators as players do
seecloak = 1
# Predator bots: medicomp, sift and re-cloak like players; 9 spears and one disc; disc and cannon lock like players
predheal = 1
predammo = 1
predlock = 1
# Predator bots decloak by hand before a decloaking shot, a sift or the medicomp
cloakfire = 1
# Marine and Predator bots strafe while firing; alien bots zig-zag toward a target facing them
combatmove = 1
zigzag = 1
# Alien bots: heal on bodies, head bite, charged tail
feed = 1
headbite = 1
tail = 1
pouncestun = 1
clawspread = 1
# Alien bots claw from point-blank and circle a stunned victim
clawclose = 1
pounce = 1
pounceflight = 1
# Alien bots pounce ahead along their route over open ground
travelpounce = 1
# A Predalien's travel pounces may cut the corners of its route
longpounce = 1
wallapproach = 1
# Runner bots run along walls beside their way (2+: that many stretches of one route)
wallrun = 1
wallambush = 1
# Marine bots use the motion tracker (front half circle, as players)
tracker = 1
# Marine bots with a rocket or grenade launcher pre-fire where a tracker contact will come out
prefire = 1
# Bots take ammo boxes like players; Marine bots use the alternate ammo they picked up
ammopickups = 1
altfire = 1
# Bots hear footsteps like players and glance toward them
hearsteps = 1
# Bots hear a window or prop break
hearbreak = 1
# Bots hear gunfire and head for the fights they hear
hearshots = 1
# An enemy shot striking or flying close alerts a bot: it turns on the shooter (chance, set by skill)
# nearmiss = 0.6
# Alien lifecycle (server option Lifecycle): facehuggers hunt like players, chestbursters hide until they grow
huglike = 1
hugbody = 1
cbhide = 1
# Small targets (facehuggers, chestbursters, crouching players) are noticed more slowly
smallsight = 1
# Survivor: survivors stick together and hold, mutants go where survivors are heard
survgroup = 1
survhunt = 1
# Bots take burns, splash, friendly and acid damage like players, keep their limbs, always run
playerburn = 1
playerlimbs = 1
playerrecoil = 1
playerhits = 1
alwaysrun = 1
# No rocket, plasma bolt or grenade into a wall or character inside its own blast; a new weapon fires after a
# player's weapon-change time (seconds); aliens drop rather than climb down where both lead to the same place;
# tall bots (the Predalien) keep out of passages lower than they are
splashsafe = 1
switchtime = 0.7
preferdrops = 1
headroom = 1
# A Predalien crouches through passages lower than itself, as players do
crawl = 1
# A Predalien crouches and stands by turns as it closes in on a gun
stance = 1
# A badly hurt Predalien whose pounce missed a gunner facing it pounces away
pounceaway = 0
# An alien whose pounce missed strikes with an uncharged tail (a short stun) as it passes or lands
airtail = 1
# Marine and Predator bots fire from ladders
ladderfire = 1
# The Smart Gun's tracking needs this many seconds to lock a new target (before it, a person's aim)
smartlock = 0.6
# The end-of-level scoreboard and the pause between Evac rounds: bots stand still and nobody fights, as players
endpause = 1
# A bot's name under the crosshair, and the Smart Gun knows its team (needs scoreboard)
nametags = 1
# A netted bot cuts its way out (blades, claws, knife)
netescape = 1
# Smart Gun, SADAR and Minigun: walk, as players must
heavywalk = 1
# ...and with nobody around, run with a light weapon, the heavy one back at contact
travelswitch = 1
# A Predator bot cloaks again 1.5 s after a decloaking shot with a weapon that never decloaks
recloakquick = 1
# Jumps: Predators spring onto ledges (the .nav's sj links); human bots hop in fights (set by skill);
# a bot may jump again once it stands; alien wall climbs' path cost (lower = more climbs)
springjump = 1
springcost = 0.7
# A Predator stands up once its crouch or spring jump has landed
jumpstand = 1
rearmjump = 1
climbcost = 2
# Predators and aliens jump down from heights up to 900 units when that is shorter (the .nav's hd links)
highdrop = 1
# Try-out, off: hop again after this many strides on the floor (2.5 = a jump every 2-3 steps)
bunnyhop = 0
# Snipers keep the rail gun up close, lob grenades at Predators too (chance per target); human bots fire
# as far as their bullets fly
railclose = 1
pipepred = 0.5
longrange = 1
# Pulse rifle, Smart Gun and minigun bots open fire from afar instead of walking in first
farengage = 1
# The chance a cloaked Predator bot goes in with its blades on a human not facing it
predmelee = 0.5
# A stunned bot cannot move but still turns and fires
stunfire = 1
# A stunned bot plays the Stunned animation, aims worse, turns slower
stunlike = 1
stunaim = 3.0
stunturn = 0.25
# The pounce cry players hear from an alien's pounce
pouncecry = 1
# Marine bots back away from aliens and blades while they shoot
backpedal = 1
# Marine and Predator bots jump aside from a disc they see coming (strafe, then jump, in their own updates)
discdodge = 1
dodgejump = 1
dodgeheavy = 1
# ... on the way it already moves sideways, jumping once that strafe is fast (a jump keeps its take-off speed)
dodgewith = 1
dodgefast = 0.7
# Bots keep their speed through their path's waypoints (0 = the stock AI's stop at each one)
pathflow = 1
# ... but stops where the floor ends just past a waypoint (a walkway's corner, a ladder's shaft)
flowedge = 1
# An animation switch that waits longer than this (seconds) is forced
animwait = 0.25
# A bot left in the single-player "Combat" animation style (no animations for it in MP: it cannot move) goes back to standard
stylefix = 1
# A human or Predator bot whose move-to "pop" (the game's AIPopDist, 24) was stopped short by a step runs the rest
# (it stood there until its goal changed)
popwalk = 1
# Chance per second that a Predator or alien bot close to its target crouch-jumps
crouchjump = 0.3
# A bot running in place against something jumps
stuckjump = 1
# ... also when a wall stops it dead; pushing in place again, it takes another way
stuckpush = 1
# A waypoint well above a bot is reached only once it is up there (0 = the stock AI's rule)
reachlevel = 1
# Chance per second that a running Predator bot with an enemy jumps, as Predator players hop (0 = never)
predjump = 0.6
# Predator bots open fire from the players' ranges instead of closing in to the single-player AI's
predrange = 1
# Predator bots count their nets (3), net on purpose from up to 600 units and run up to a netted target
netplay = 1
# Striker and Stalker bots carry their 3 remote bombs: thrown at a target, set off by hand
hotbomb = 1
# A burning enemy is noticed faster, and seen through a cloak
seeburning = 1
# Seconds a bot keeps watching where a live enemy left its sight (0 = off)
# alert = 5
# A bot hit hard keeps aiming and firing (the single-player AI froze for up to 3 s)
nofear = 1
# A bot turns on the enemy that is hurting it
hurtswitch = 1
# A bot hit by a cloaked Predator from far away fires back at where the hit came from, with a wide aim
hitback = 1
# A bot's strafe and back-away steps keep away from other enemies it knows of
backsafe = 1
# Bots spawn protected like players (until they move 200 units, attack, or 15 s)
spawnprotect = 1
# Bots do not attack a player or bot that is still spawn-protected
spawnwatch = 1
# Aim error multiplier while a bot burns (1 = none)
burnaim = 2.0
# Bots ignore bodies, blood and death cries
nocorpselook = 1
# A bot whose target has just died moves on instead of waiting there
killmove = 1
# A Predator bot strikes by its weapon's reach and finishes a swing it began
meleereach = 1
# A Predator steps out of an alien's acid after each blow
meleedance = 1
# Chance per second that a bot in a fight jumps aside, as players do (0 = never)
# combatjump = 0.15
# Marine bots only set a strong target alight with the flame thrower, then take a stronger weapon
# (2: only a cloaked Predator, whom the fire shows, until he burns; a strong target or a Predator in plain view gets the pulse rifle)
flamemark = 2
# Sniper bots lob their grenade launcher's timed grenades at aliens and groups at mid range
launcher = 1
# A burst's first shot is not lost to rounding (on a slow server the Smart Gun bot stood firing without bullets)
burstfix = 1
# A bot's burst ends when its target has been out of sight a moment (it emptied it into a wall)
burstsight = 1
# Class weapons off on the server: bots spawn with the standard set and take the weapons of the map, as players
weaponpickups = 1
# The rocket or grenade of a bot killed before it landed still explodes
orphanblasts = 1
# Engine leak fix: an object created during another's creation no longer loses that one's property list
nestedcreate = 1
# Engine leak fix: no inaudible server sound while no client is connected (the engine kept every one)
emptysounds = 1
# Ask for the low-fragmentation heap at start
lfh = 1

# Follow the server's alien lifecycle option (facehugger -> chestburster -> adult)
lifecycle = 1

# Game types with bots (Overrun never has bots)
deathmatch = 1
teamdeathmatch = 1
survivor = 1
hunt = 1
evac = 1
# Evac with fill: the attackers' share of players + bots (0.5 = even teams; 0.56 with fill 9 = 4 defenders, 5 attackers)
evacattackers = 0.5

# Kills by and of bots count on the scores
score = 1

# Count bots as players in the server list (one slot always shows free); say "bots" in your server name
listbots = 0

# Bots on the players' scoreboard, with kill messages, their name under the crosshair and their team for the
# Smart Gun (1 on our live servers since 2026-11-12)
scoreboard = 0

# Logs (avp2bots_bots.log next to AvP2Serv.exe, about 70 MB a day with 12 bots); debug = very verbose.
# logmax: at this size in MB the log becomes avp2bots_bots.log.1 and starts again (0 = never)
log = 1
logmax = 20
debug = 0
"""

CUSTOMREZ = """[Rez]
Rez0="botmod"
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lto")
    ap.add_argument("--name")
    ap.add_argument("--docs", default=ROOT, help="tree to take README.md, docs/ADMIN.md, LICENSE and setup/ from")
    a = ap.parse_args()
    out_dir, prefix = "out", "avp2bots-"
    if not a.lto:
        a.lto = os.path.join(ROOT, "server", out_dir, "object.lto")
    if not a.name:
        a.name = prefix + datetime.date.today().strftime("%Y%m%d")

    out = os.path.join(ROOT, "release", a.name)
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(os.path.join(out, "botmod"))
    os.makedirs(os.path.join(out, "botnav"))
    shutil.copyfile(a.lto, os.path.join(out, "botmod", "object.lto"))
    navs = sorted(f for f in os.listdir(os.path.join(ROOT, "nav")) if f.endswith(".nav") and not f.startswith("test"))
    for f in navs:
        shutil.copyfile(os.path.join(ROOT, "nav", f), os.path.join(out, "botnav", f))
    with open(os.path.join(out, "botnav", "bots.cfg"), "w", newline="\r\n") as f:
        f.write(DEFAULT_CFG)
    with open(os.path.join(out, "customrez.txt.example"), "w", newline="\r\n") as f:
        f.write(CUSTOMREZ)
    shutil.copyfile(os.path.join(a.docs, "docs", "ADMIN.md"), os.path.join(out, "ADMIN.md"))
    shutil.copyfile(os.path.join(a.docs, "README.md"), os.path.join(out, "README.md"))
    shutil.copyfile(os.path.join(a.docs, "LICENSE"), os.path.join(out, "LICENSE"))
    for f in ("install.bat", "uninstall.bat", "avp2bots-setup.ps1"):  # quick install / uninstall
        shutil.copyfile(os.path.join(a.docs, "setup", f), os.path.join(out, f))

    zpath = out + ".zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for base, _, files in os.walk(out):
            for f in files:
                full = os.path.join(base, f)
                z.write(full, os.path.relpath(full, os.path.dirname(out)))
    size = os.path.getsize(zpath) / 1e6
    print(f"{out}: object.lto, {len(navs)} nav files, bots.cfg; {zpath} ({size:.1f} MB)")


if __name__ == "__main__":
    main()
