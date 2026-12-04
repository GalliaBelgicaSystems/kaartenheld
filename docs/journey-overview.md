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
on the right, and 4-6 white checkpoints scattered randomly between them.
Each white checkpoint stops the hero so the player can decide what to
do next (HUNT, REST, STUDY MAP, or press B to continue).

## The hero

He walks the row above the dots, starting at the left. Between white
checkpoints he marches automatically, playing his walk cycle; every
step moves him a little closer to the flag, strictly proportional to
how much road he has covered. Walk into a detour (helping someone or
getting lost costs an extra day) and he visibly slides backwards; find
a shortcut and he jumps forward. When a checkpoint or random road event
stops him, he stands idle until the player chooses.

## Checkpoints and events

Reaching a white checkpoint stops the hero indefinitely and opens the
camp buttons (HUNT / REST / STUDY MAP) plus [B] CONTINUE. Picking an
action triggers a positive or negative outcome (hunting can bring back
deer meat, slip with a knife for -2 HP, or trigger a wildlife ambush;
resting can heal HP, leave you bitten by mosquitoes and slowed until
the next checkpoint, or -- on an unlit 1/5 roll -- trigger a night
ambush (a lantern in the pack keeps the camp hidden); studying
the map can find a shortcut or get you lost) and consumes the dot, then the hero marches on to the next dot.
Pressing B skips camp at that checkpoint and marches straight to the
next dot. Between checkpoints, only rare random road events interrupt
the march (river crossing, torn pack, ambush, ruins, buried cache, etc.).

## Days and supplies

Every step eats one day off the DAYS counter (snow or mosquito bites eat
two) and burns through provisions. Run out of food and the hero starts
starving: he keeps marching to the next white checkpoint so you can hunt
(taking hunger damage every two dry days, with only a rare chance of a
roadside ambush). The player can always hunt, rest, or study at a white
checkpoint to recover.

## Fights

Ambushes open as a solo battle. Winning pays out loot (gold and
provisions, shown right on the road, e.g. `+8G +3P LOOT!`). Fleeing a
road fight is impossible -- the journey only goes forward. Losing, or
starving to zero health, ends the trip for good.
