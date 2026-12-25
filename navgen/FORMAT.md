# AvP2 world file (.DAT, version 70): what `dat70.py` parses

The `.nav` files the bots use are described in the last section.

All values little-endian. `vec3` = 3 x float32. `lstr` = u16 length + bytes, no terminator
(`ILTStream::ReadString`). `cstr` = zero-terminated.

Checked on `DM_Compound.DAT` and `DM_Verloc.DAT`: every world-model record ends exactly at its
stored `nextPos`, the last one ends at `objectDataPos`, and the object list ends exactly at
`renderDataPos`.

## References

| Tag | Source |
|---|---|
| **ENG** | `lemiur/AVP2-Reconstructed` (decompiled `lithtech.exe`): `src/world/de_mainworld.cpp`, `src/world/world_tree.cpp`, `src/world/de_objects.cpp`, `src/server/server_extradata.cpp`, `src/shared/genericprop_setup.cpp`, `include/de_world.h` |
| **TCM** | `thecanonmaster/LTWorldConverter` (Pascal, v70 only): `ltworldreader.pas`, `ltworlddata.pas`, `ltworldobject.pas` |
| **SDK** | `nolffan/avp2src`: `src/LT2/sdk/inc/ltbasedefs.h`, `src/AVP2/ObjectDLL/{GameStartPoint,VolumeBrush,VolumeBrushTypes}.cpp` |
| **DR** | `burmaraider/DAT-Reader` `Assets/Scripts/DATv70/WorldBsp.cs` (only skimmed; agrees with TCM). `pokewiz/DAT-Reader` does not exist (404). |

LithTools source was not found under haekb's GitHub account; TCM is the code it credits.

## 1. File header: ENG `w_ReadWorldHeader`, `MainWorld::Load`; TCM `ReadHeader`, `ReadPropertiesAndExtents`

| Type | Field |
|---|---|
| u32 | version = 70 |
| u32 | objectDataPos (absolute offset of section 4) |
| u32 | renderDataPos (absolute offset of light-anim/lightmap data, not parsed) |
| u32 x 8 | unused (zero) |
| u32 + bytes | world info string (length, then chars; e.g. `AmbientLight 20 30 45;`) |
| f32 | LMGridSize |
| vec3, vec3 | extents min, max |

## 2. World tree layout: ENG `WorldTree::LoadLayout`, `WorldTreeNode::LoadLayout`

`vec3 boxMin, vec3 boxMax, u32 numNodes, u32 terrainDepth`, then a bit stream (LSB first, a new
byte is fetched when 8 bits are used): one bit per node, depth-first; 1 = node has 4 children
that follow. Only skipped over.

## 3. World models: ENG `MainWorld::Load` loop + `w_LoadWorldBsp`; TCM `TLTWorldBsp.Load`

`u32 nWorldModels`, then per model `u32 nextPos` (absolute offset of the next record) and a WorldBsp:

| Type | Field |
|---|---|
| u32 x 8 | unused |
| u32 | worldInfoFlags (`WIF_*`, below) |
| u32 | maxTreeDepth |
| lstr | world name (`PhysicsBSP`, `VisBSP`, or the owning object's `Name`) |
| u32 x 12 | nPoints, nPlanes, nSurfaces, nPortals, nPolies, nLeafs, nVerts, visListSize, nLeafLists, nNodes, nLeafPolies, nPolyAnimRefs |
| vec3 x 3 | minBox, maxBox, worldTranslation (centre) |
| u32, u32 | textureNamesLen, nTextures |
| cstr x nTextures | texture names |
| (u8, u8) x nPolies | nBaseVerts, nExtraVerts per polygon |
| leaves x nLeafs | `u16 n`; if n == 0xFFFF: `u16 leafIndex` (shares lists); else n x (`u16 portalId, u16 size, size bytes`). Then `u32 nLeafPolies`, nLeafPolies x 4 bytes, `u32` unknown |
| planes x nPlanes | vec3 normal, f32 dist (`normal . p = dist`) |
| surfaces x nSurfaces | vec3 O, P, Q; u16 textureIndex; u32 flags (`SURF_*`); u8 unknown; u8 x 3 colour; u8 hasEffect; if hasEffect == 1: lstr effect, lstr param; u16 textureFlags |
| points x nPoints | vec3 |
| polies x nPolies | vec3 centre; u16 lmWidth, u16 lmHeight; u16 nAnimRefs; nAnimRefs x (u16, u16); u32 surfaceIndex; u32 planeIndex; vec3 O, P, Q; (nBase + nExtra) x (u16 pointIndex, u8 x 3 colour) |
| nodes x nNodes | u32 polyIndex; u16 leaf; i32 x 2 child (-1 = NODE_IN, -2 = NODE_OUT) |
| portals x nPortals | lstr name; u32, u32, u16 unknown; vec3 centre; vec3 dims |
| PBlockTable | u32 x 3 size; vec3 blockSize; vec3 origin; per block (size product): u16 nNodes, u16 root, nNodes x 6 bytes. ENG `PBlockTable::Load` |
| i32 | root node index |
| u32 | nTerrainSections, followed by the sections (**not parsed**, skipped via nextPos) |

Polygon vertices: the first `nBaseVerts` are the real convex polygon (used here, fan-triangulated).
The `nExtraVerts` that follow are a second ring with T-junction vertices that the renderer draws
instead (ENG: "Render the second ring if there is one").

Flags (ENG `de_world.h`): `WIF_MOVEABLE` 0x02, `WIF_MAINWORLD` 0x04, `WIF_TERRAIN` 0x08,
`WIF_PHYSICSBSP` 0x10, `WIF_VISBSP` 0x20. Observed: `PhysicsBSP` = 0x14, `VisBSP` = 0x20,
`Terrain` object = 0x08, every other brush object = 0x02.

Surface flags (SDK `ltbasedefs.h`): SOLID 0x1, NONEXISTANT 0x2, INVISIBLE 0x4, TRANSPARENT 0x8,
SKY 0x10, ..., PORTAL 0x2000, PANNINGSKY 0x8000, PHYSICSFIX 0x20000, NOTASTEP 0x400000,
NOWALLWALK 0x800000 (full table in `dat70.py`). ENG keeps only the low 29 bits (`Surface::SetFlags`).

### Which geometry collides

- `PhysicsBSP` is separate from `VisBSP` and is the one extracted. (In DM_Compound the VisBSP is
  just a 6-polygon box.)
- `WIF_TERRAIN` models (class `Terrain`) are static ground and are merged into the static
  collision mesh.
- Every other model belongs to the object whose `Name` equals the model name (ENG
  `w_FindWorldModel`). Points are stored in world space at the initial position. At runtime the
  object is placed at `worldTranslation`, not at its `Pos` property (ENG `se_InitWorldModel`,
  `obj_SetupWorldModelTransform`).
- Liquid / ladder / hazard are not surface flags: they come from the owning object's class
  (SDK `VolumeBrushTypes.cpp`: `Water`, `CorrosiveFluid`, `FreezingWater`, `Ladder`, `VolumeBrush`,
  `EndlessFall`, ...). Brush solidity is the object's `Solid` bool property.

## 4. Object list (at objectDataPos): ENG `w_AddStaticLights` (same record layout); TCM `ReadObject`, `ReadProperty`

`u32 nObjects`, then per object:

| Type | Field |
|---|---|
| u16 | dataLen (bytes after this field) |
| lstr | class name |
| u32 | nProps |
| props | lstr name; u8 type; u32 flags; u16 dataLen; data |

| Type id | Name | Data |
|---|---|---|
| 0 | string | lstr |
| 1 | vector | vec3 |
| 2 | color | vec3 (0..255) |
| 3 | real | f32 |
| 4 | flags | f32 holding an integer |
| 5 | bool | u8 |
| 6 | longint | f32 holding an integer |
| 7 | rotation | 16 bytes: Euler radians pitch(X), yaw(Y), roll(Z) + one unused f32 |

Rotation is Euler angles, not a quaternion (ENG `gr_GetEulerVectors` in `w_AddStaticLights`,
`gr_EulerToRotation` in `genericprop_setup.cpp`). `Pos` and `Rotation` are already world space.

## Coordinates

Left-handed, **+Y up**, X/Z ground plane, game units. Plane normals point out of solid.
`cross(v1 - v0, v2 - v0)` is parallel to the plane normal (verified on every polygon).
Yaw 0 faces +Z; forward = (sin yaw cos pitch, -sin pitch, cos yaw cos pitch). The yaw/pitch
convention is from DirLights (pitch +pi/2 points down); the matrix multiplication order for roll
was not verified against the engine.

## Not decoded

- Terrain sections inside a `WIF_TERRAIN` model (`TerrainSection::Load`: nodes, poly index list,
  PBlockTable, a `WTNodePath` whose loader is not in the reference, centre). They only
  re-partition polygons already read.
- Render data at renderDataPos (light animations, lightmaps).
- Leaf visibility lists and PBlockTable contents are skipped, not interpreted.
- Unknown fields: surface u8 after flags, leaf trailing u32, portal u32/u32/u16.
- Solid model props (`Prop` objects with .abc models) are not in the DAT geometry at all.

## The waypoint graph (`.nav`): what `navbuild.py` writes and `BotNav` reads

A text file, one record a line, cp1252, `\n`, 510 characters a line at most. The first line is `AVP2NAV 1`. **A loader skips the lines it does not know**, so new kinds of links get a line type of their own (an unknown kind on an `e` line would be read as a walk). One exception: waypoints in water are ordinary `n` lines. An `object.lto` from before them sees waypoints without links there, and its bots fail paths. Use the files and the `object.lto` of the same release.

The order matters: `n` lines first, then the `sn` lines, then the links; `nw`, `pw`, `we`, `cw` and `wc` come after the links they change; the `an` and `al` lines come last.

Points are three numbers, x y z, of a floor position (a character's feet). `a`, `b` are waypoint numbers. `-->` marks a tab. Names are the map's object names and may hold spaces. One-way links go from a to b.

### Head, waypoints, links

| Line | Meaning |
|---|---|
| `map <name>`, `params <k=v> ...` | Information only: the map and the numbers the generator worked with. |
| `nodes <count>`, `edges <count>` | The number of `n` lines and of `e` lines. **The loader counts them. When a number does not fit, the file is damaged and is not used: no bots on that map** ("damaged file" in the log). So whoever changes a file by hand has to change these numbers too. Not counted: waypoints on `ln` and `an` lines, and links on lines of their own. |
| `n <id> <x> <y> <z>` | A waypoint; the numbers go up from 0 without a gap. |
| `e <a> <b> <portal> walk` | A walk, both ways, through the portal (a point on the border of the two areas). |
| `e <a> <b> <portal> drop` or `jump` | One way: down a ledge, up a step or across a gap. |
| `e <a> <b> <climb point> ladder <foot> <top>` | A ladder, both ways: a is the foot. Climb at the climb point's x and z, stand at `foot` before, step off at `top`. |
| `e <a> <b> <wall point> climb <floor> <ledge> <nx> <nz>` | Aliens, one way: from the floor point up the wall (normal nx, nz) onto the ledge. |
| `e <a> <b> <wall point> climbdown <ledge> <floor> <nx> <nz>` | Aliens, the way back. |
| `sj <a> <b> <floor> <ledge> <nx> <nz>` | Predators, one way: a spring jump onto a ledge. |
| `hd <a> <b> <edge> [<landing>]` | Predators and Aliens, one way: a high drop. |
| `sc <height>--><a climb's e line>` | Aliens: a climb between two openings of a shaft, or onto a wall that begins high above the floor. The Alien leaps over to the wall at this height. It may begin in the water. |

### Room for the body

| Line | Meaning |
|---|---|
| `hn <id> <height>`, `he <a> <b> <height>` | Clear height at a waypoint, at a link's portal, where a Predalien (140 tall) may not fit. |
| `nw <id> <x> <z>`, `pw <a> <b> <x> <z>` | A waypoint, a walk's portal, moved off a corner. |
| `we <a> <b> <half-width>` | A walk narrower than an adult Alien. |
| `cw <a> <b> <x> <z>` | A wall climb moved along its wall (the floor point moves with it). |
| `wc <a> <b> <half-width> <0 to 3>` | A wall climb in a shaft too narrow for an adult Alien, or onto a ledge with no room for one. The last number: +1 = the drop a to b too, +2 = the jump a to b too. |

`nw`, `pw`, `we`, `cw`, `wc` are read with `widebody = 1`. `addroom.py` adds them to a file without changing anything else in it.

### Low passages (`lowways`)

| Line | Meaning |
|---|---|
| `ln <id> <x> <y> <z> <height>` | A waypoint 63 to 120 units high, gone through crouched. Numbered on from the last `n` line. |
| `lw <a> <b> <portal> <height> low` | A link at such a waypoint, both ways; `lowdrop` and `lowjump` one way. |

### Water (`swim`)

| Line | Meaning |
|---|---|
| `sn <id> <surface y> <0 or 1> <bed y>` | Waypoint `id` is in water deeper than a body wades through (72). Its y is a swimmer's feet: 72 under the surface, or lower under a ceiling. 1 = air above the surface. |
| `sw <a> <b> <portal> swim` | A swim, both ways. `swimdrop`: one way, a fall into the water. `swimout`: one way, out of it onto a floor above the feet. |

### Liquids that hurt (`acidout`)

Such a liquid is no place to go to. These waypoints and links only lead out of it, for bots that fell in. No link leads in.

| Line | Meaning |
|---|---|
| `an <k> <x> <y> <z> <surface y> <bed y>` | Waypoint k of the liquids, numbered from 0 on its own. The loader puts them after all others. |
| `al <k> <m> <portal> swim` | Both ways between two of them. |
| `al <k> <b> <point> <how>` | One way out, to the ordinary waypoint b. how: `out` = on foot, `swimout` = over the rim from the surface, `jump` = by a jump. |
| `al <k> <b> <wall point> climb <height> <foot> <top> <nx> <nz>` | Aliens: out by the wall. `swimclimb`: by a leap out of the liquid onto the wall at this height. |

### Ladders with something special

| Line | Meaning |
|---|---|
| `lx <a> <b> <climb point> <foot> <top> <side> <door or ->` | A ladder as above. side 0 = plain, 1 = found by the wider rules (starts above the floor, a landing a jump away), 2 = its lower end is above a player's head, who jumps onto it. `door` = the hatch across its shaft. |
| `lxpress <switch>--><door>` | The switch that opens that hatch. |
| `ld <a> <b> <climb point> <foot> <top>` | One way down (a = top): the ladder ends high above the floor, let go of there. |
| `hx <door>--><an e, sj or hd line>` | Another link through the hatch's hole; the hatch is opened as a bot comes to it. |
| `hl <door>--><an e line>` | A walk over the lid of a hatch, only while the hatch is shut. |

### Doors, triggers, teleporters, breakables

| Line | Meaning |
|---|---|
| `usedoor <door>` | A door the graph goes through: bots press Use on it, and on no other. |
| `touch <trigger>`, `touchdoor <trigger>--><door>` | A trigger bots may set off by walking into it; the door it opens. |
| `press <switch>--><door>` | A switch pressed by a bot at that door. |
| `tp <a> <b> <trigger's place> <where it sends>` | A teleporter, one way. |
| `bx all--><name>[--><name> ...]--><an e, hd or lw line>` | A link through things players break; it exists once they are gone. `aliens` instead of `all`: only an Alien's tear breaks them. `open`: no way at all before they are gone (nobody can break them from there). The link may be a walk, drop, jump, wall climb, ladder or high drop. |

### Lifts

| Line | Meaning |
|---|---|
| `lift <n> <x> <y0> <z> <y1> <x0> <z0> <x1> <z1> <how>--><door>` | Platform number n (from 0): its middle, its floor at rest (y0) and after its travel (y1), its rectangle. how: `use`, `touch` or `switch`. The loader adds two waypoints for it, after all those of the file. |
| `la <n> <level> <id> <x> <y> <z> <i, o or io>` | Waypoint `id` is beside lift n at level 0 (rest) or 1, with the floor point beside the platform; i = a way on, o = a way off. |
| `lb <n>--><switch>` | A switch that works lift n. |
| `liftspawn <x> <y> <z>` | A start point in an area behind a lift: closed while the server has few bots. |
| `lf <a> <b> <C or O> <0 or 1> <enter> <cabin> <exit> <floor offset> <switch>--><door>` | A cabin with a switch inside, one way. C / O: the door's state (closed / open) with the cabin at a. 1 = the switch is in reach from a. The offset is the cabin's floor above the bottom of the door object. |

### Start points

| Line | Meaning |
|---|---|
| `badspawn <x> <y> <z> <who>` | Bots do not start here. who: `all`, `aliens`, `walkers` (humans and Predators), `humans` (Marines, Corporates; older builds read it as `all`). Players are not affected. |
| `spawnpt <x> <y> <z>` | Where bots appear when no start point is usable. |
| `spawnpt <x> <y> <z> <races>` | A place near the start points of these races, for their bots whose own start point is cut off. races: letters out of `M` (Marines), `A` (Aliens), `P` (Predators), `C` (Corporates), without spaces. |
| `playarea <id>` | A waypoint of the main area. Bots in a start area with only a way out go there. |

### Evac objectives

| Line | Meaning |
|---|---|
| `gate <door>--><switch>[--><unlocker>]` | What the defenders must work before the zone can be entered. |
| `task <kind> <how>--><object>[--><until>]` | A step of a way that opens in several, in order. kind: `press`, `hack`, `cut`, `box`, `touch`, `pad`, `code`. how: what shows that it is done: `o` the object `until` is open, `u` unlocked, `s` visible, `-` the object itself. |
| `tb <min> <max>` | A box to work on the last `task` from; several when a switch has several buttons. |
| `taskgoal--><door>` | A door that ends the work once open. |
| `wheel--><button>--><code brushes>--><digit brushes>` | A place of a number lock; the brushes, separated by a vertical bar, one per digit: those that show the code, those of the dial. |
