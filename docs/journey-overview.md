# Journey Overview (for artists)

How travelling works in the game, in plain language. The technical
contract lives in `docs/travel-system.md` and `docs/DEBUG_PROTOCOL.md`;
this file describes only what the player sees and how it behaves.

## The road

The journey is a side-view road the hero walks from left to right.

One long strip: grove/vista scenery on top, then the hero's walking
row, then a row of dots, then the camp buttons (HUNT / REST / STUDY),
supplies, and a last row showing health, gold, and DAYS left.

The dots are the trip's milestones: a start marker on the left, a flag
on the right, and 3-6 white dots scattered randomly between them. Each
dot hides one surprise event -- a fight, a stranger asking for help,
ruins on the horizon, a buried cache, that kind of thing.

## The hero

He walks the row above the dots, starting at the left. Every step he
takes moves him a little closer to the flag; the position is strictly
proportional to how much road he has covered. Walk into a detour
(helping someone costs an extra day) and he visibly slides backwards;
find a shortcut and he jumps forward. While marching he plays his walk
cycle; when an event stops him, he stands idle.

## Dots and events

Reaching a white dot triggers its event and pins the hero to that dot
until it is resolved -- then the dot disappears and he walks on from
where he stood. Besides the dots there are only rare surprises on the
open road: an occasional ambush, or a rare treasure find (berries, a
cache, a shrine). Nothing else interrupts the walk.

## Days and supplies

Every step eats one day off the DAYS counter (snow eats two) and burns
through provisions. Run out of food and the hero starts starving: he
will still keep walking, but every fourth hungry day something jumps
him (ambushes come on hunger days 1, 5, 9, ... -- never back to back).
The player can always hunt, rest, or study at camp to recover.

## Fights

Ambushes open as a solo battle. Winning pays out loot (gold and
provisions, shown right on the road, e.g. `+8G +3P LOOT!`). Fleeing a
road fight is impossible -- the journey only goes forward. Losing, or
starving to zero health, ends the trip for good.
