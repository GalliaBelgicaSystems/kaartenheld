"""Compose assets/enemy_sprites.png (canonical shared overworld enemy sheet).

Reads the curated 8x8 enemy PNGs (transparent background: the sheet cell
background maps to GB shade 0, which OAM renders transparent on every
world) and lays out one row of cells.  New enemies append cells at the
end (blob offsets must stay stable, see battle_compile.py --ow-coords).

Deterministic: rerunning reproduces the sheet byte-identically.
"""
from PIL import Image

PUB = 'tools/level_editor/public/tiles/enemies'

# Town NPC portraits live in the actors tileset, not enemies/: guard,
# wizard, merchant, mayor render as OAM sprites (SPRITE_KIND_ENEMY path)
# with their exact OBJ ramps. NAME_TO_FILE maps blob cell names to the
# curated actor PNGs; everything else loads from PUB.
ACTORS_PUB = 'tools/level_editor/public/tiles/actors'
NPC_FILES = {
    'npc_guard': 'actors_guard',
    'npc_wizard': 'actors_wizard',
    'npc_wizard_walk': 'actors_wizard_walk',
    'npc_merchant': 'actors_merchant',
    'npc_mayor': 'actors_mayor',
}

# Pickup-chest art (closed/open OAM frames for SPRITE_KIND_CHEST statics,
# owned by screens/enemy_types/treasure_chest.json with the mimic-exact
# Pickup-chest art (closed/open OAM frames for SPRITE_KIND_CHEST statics,
# owned by screens/enemy_types/treasure_chest.json with the mimic-exact
# sprites5 OBJ ramp).  Curated from assets/sprites.png (chest cells);
# appended last so no existing blob offset moves.
CHEST_FILES = {
    'chest_closed': 'chest_closed',
    'chest_open': 'chest_open',
}

# Selected-card element riders (battle top-right OAM HUD): curated from
# assets/sprites.png via reload_boss_tiles.py RIDER_MAP, same as the NPC
# portraits above. Appended last so no existing blob offset moves.
RIDER_FILES = {
    'rider_fire': 'actors_rider_fire',
    'rider_ice': 'actors_rider_ice',
    'rider_poison': 'actors_rider_poison',
}

# AP-cost pips (battle top-left OAM HUD, one per hand card by energy
# cost): curated from assets/sprites.png via reload_boss_tiles.py
# AP_MAP, same as the riders above. Appended last so no existing blob
# offset moves.
AP_FILES = {
    'ap_1': 'actors_one_ap',
    'ap_2': 'actors_two_ap',
    'ap_3': 'actors_three_ap',
    'ap_4': 'actors_four_ap',
    'ap_5': 'actors_five_ap',
}

# Battle OAM mark glyphs (! and ?): curated from assets/sprites.png
# via reload_boss_tiles.py MARK_MAP. Appended last so no existing blob
# offset moves.
MARK_FILES = {
    'exclaim': 'actors_exclamation_point',
    'question': 'actors_question_mark',
}

# OAM chroma-key: shade 0 of every OBJ ramp (SPRITES/background).
OAM_KEY = (241, 235, 3)
LAYOUT = [
    ['slime_f0', 'slime_f1', 'bat_f0', 'bat_f1'],
    ['boss_ow_tl', 'boss_ow_tr', 'boss_ow_bl', 'boss_ow_br'],
    ['kobold_f0', 'kobold_f1', 'spider_f0', 'spider_f1'],
    ['kobold_idle', 'mimic_f0', 'mimic_f1', None],
    # Friendly "real NPC" art (dogs): appends at the end — blob
    # offsets of earlier rows must never renumber (battle_compile.py
    # --ow-coords).  Rendered by static (non-hostile) actors through the
    # SPRITE_KIND_ENEMY path (sprite_tile_for reads g_enemy_types).
    # Fires are background tiles (animated fire_frame pairs, see
    # anim_pairs.h), never OAM sprites.
    ['dog_f0', 'dog_f1', None, None],
    # Town NPC portraits (mayor, guard, merchant, wizard): static OAM
    # townsfolk with exact OBJ ramps (sprites7/8/9).  Appended last so no
    # existing blob offset moves.
    ['npc_guard', 'npc_mayor', 'npc_merchant', 'npc_wizard'],
    # Selected-card element riders (battle top-right OAM HUD, owned by
    # screens/enemy_types/rider_*.json with sprites13/14 OBJ ramps).
    # Appended last so no existing blob offset moves.
    ['rider_fire', 'rider_ice', 'rider_poison', None],
    # Pickup chests (SPRITE_KIND_CHEST statics, closed then open frame).
    # Appended last so no existing blob offset moves.
    ['chest_closed', 'chest_open', None, None],
    # Slime-knight overworld frames (screens/enemy_types/slime_knight.json
    # with the sprites11 slime OBJ ramp).  Appended last so no existing
    # blob offset moves.
    ['slime_knight_frame1', 'slime_knight_frame2', None, None],
    # AP-cost pips (battle top-left OAM HUD, owned by screens/ap_icons.json
    # with the sprites5 OBJ ramp).  ap_4 fills the row's spare cell (no
    # coordinate moves); ap_5 rides a new LAST row after the idle row so
    # no existing cell shifts (sheet coords pin the ramp allowlist).
    ['ap_1', 'ap_2', 'ap_3', 'ap_4'],
    # Battle OAM mark glyphs (! and ?, owned by screens/mark_icons.json
    # with the wizard's sprites7 OBJ ramp: white bubble + dark
    # face-brown detailing on slot 5.  Battle scratch is slots 6/7 and
    # tileset loads restore 5-7, so slot 5 survives fights.  Appended
    # last so no existing blob offset moves.
    ['exclaim', 'question', None, None],
    # Slime-knight standing pose (idle_cells): after marks, so no
    # existing sheet coordinate moves when idle art lands.
    ['slime_knight_idle', None, None, None],
    # Fifth AP pip (screens/ap_icons.json ap_5, sprites5): appended very
    # last, after the idle row, so every existing coordinate above stays
    # put (ramp allowlist + shade map key on sheet coords).
    ['ap_5', 'npc_wizard_walk', None, None],
]

# Tile-name -> sheet (x, y): the single source of truth for enemy
# overworld cell addressing.  battle_compile.py imports this (no side
# effects) to resolve screens/enemy_types overworld.cells.
TILE_COORDS = {}
for _y, _row in enumerate(LAYOUT):
    for _x, _name in enumerate(_row):
        if _name is not None:
            TILE_COORDS[_name] = (_x, _y)


def main():
    # RGB sheet, byte-exact curated colors. Transparent pixels become the
    # OAM chroma-key yellow (241,235,3) = shade 0 of every OBJ ramp, which
    # OAM renders transparent. No quantization, no palette snapping: any
    # off-ramp opaque pixel is reported by palette_compiler, not hidden here.
    sheet = Image.new('RGB', (32, len(LAYOUT) * 8), OAM_KEY)
    for y, row in enumerate(LAYOUT):
        for x, name in enumerate(row):
            if name is None:
                continue
            if name in NPC_FILES:
                src = '%s/%s.png' % (ACTORS_PUB, NPC_FILES[name])
            elif name in RIDER_FILES:
                src = '%s/%s.png' % (ACTORS_PUB, RIDER_FILES[name])
            elif name in AP_FILES:
                src = '%s/%s.png' % (ACTORS_PUB, AP_FILES[name])
            elif name in MARK_FILES:
                src = '%s/%s.png' % (ACTORS_PUB, MARK_FILES[name])
            elif name in CHEST_FILES:
                src = '%s/%s.png' % (PUB, CHEST_FILES[name])
            else:
                src = '%s/%s.png' % (PUB, name)
            im = Image.open(src).convert('RGBA')
            im = Image.alpha_composite(Image.new('RGBA', im.size, OAM_KEY + (255,)), im)
            sheet.paste(im.convert('RGB'), (x * 8, y * 8))
    sheet.save('assets/enemy_sprites.png')
    print('wrote assets/enemy_sprites.png')


if __name__ == '__main__':
    main()
