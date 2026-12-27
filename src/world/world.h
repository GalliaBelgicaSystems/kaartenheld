#ifndef WORLD_H
#define WORLD_H

#include "entity.h"
#include "rpg/state.h"
#include <stdbool.h>

/* Tileset art families for scene rendering.  Defined here (rather than
 * scene.h) so World can carry its loaded kind without a circular include;
 * scene.h picks it up through this header. */
typedef enum {
    WORLD_TILESET_FOREST   = 2,
    WORLD_TILESET_VILLAGE  = 12,
    WORLD_TILESET_DESOLATE = 14,
    WORLD_TILESET_CASTLE   = 15,
    WORLD_TILESET_UNDERGROUND = 16,
    /* Journey chrome (travel-demo ROM only): box/labels/markers/floors.
     * Never a map tileset; only the journey screen programs it. */
    WORLD_TILESET_TRAVEL   = 17,
    WORLD_TILESET_DUNGEON  = 18,
    /* Port City tileset (port_city_tile.png, 16x5).  Art lives in ROM
     * bank 13 (bank 10, home of the dungeon sheet, is full); the loader
     * populates the shared slot tables (see tiles_port_city_b13.c). */
    WORLD_TILESET_PORT_CITY = 19,
    /* Swamp tileset (swamp-tile.png, 20x2).  Art lives in ROM bank 13
     * (bank 13 also hosts the port-city sheet); the loader populates the
     * shared g_tile_slot_wram window (see tiles_swamp_b13.c). */
    WORLD_TILESET_SWAMP = 20,
    /* House interior tileset (house-tile.png, 16x3).  Art lives in ROM
     * bank 14 (bank 13 is tight); the loader populates the shared
     * g_tile_slot_wram + g_port_slot_hi windows (see tiles_house_b14.c). */
    WORLD_TILESET_HOUSE = 21
} WorldTilesetKind;

/* Hard caps for the tile buffer: a scene may be any size up to these.
 * The overworld camera windows a WORLD_VIEW_W x WORLD_VIEW_H view out of
 * the scene and scrolls it with the scroll offset.  The view is 20x17:
 * physical screen row 17 is owned by the Window-layer status-bar HUD
 * (see ow_hud_banked.c), so the world viewport stops above it and the
 * last map row scrolls into view instead of hiding under the bar.
 * The caps match the renderer + hardware limits: ui_draw_world_map()
 * draws a 32x32 window once at map load and the 32x32 BG tilemap ring
 * is 32 wide and 32 tall, so a wider or taller scene would wrap/clobber
 * VRAM instead of displaying.  The 32-wide stride also keeps every
 * map[y][x] lookup a shift, not a multiply, on the multiply-less SM83. */
#define WORLD_WIDTH  32
#define WORLD_HEIGHT 32

/* Overworld camera view window in tiles.  The camera (World.scroll_x/y)
 * keeps the player inside this window, scrolling as the player crosses its
 * edge and clamping at the scene bounds (world width/height). */
#define WORLD_VIEW_W 20
#define WORLD_VIEW_H 17

/* Maximum concurrent hostile actors in a scene (compile-time constant).
 * Raised 4 -> 7 for the south corridor overlap (south_ridge runs kobold
 * + bat + slime + 2 spiders + 2 slime knights; south_field runs 2
 * slimes + bat + spider + knight).  OAM still fits: worst case
 * 1 + 7*4 = 29 actor entries, markers live at fixed slots 30-37
 * (ui_world_sprite_banked.c).  The debug snapshot still reports only
 * the first MAX_SNAPSHOT_ACTORS actives (telemetry.h): bumping the
 * snapshot would rewrite the harness wire format for no fixture
 * benefit (fixtures never exceed 4). */
#define MAX_WORLD_ACTORS 7

/* Pursuit-alert display length (frames at 60 fps) after a chaser
 * (AI_CHASE / AI_CHASE_FAST) first spots the hero (actor.h
 * AI_CHASE_SIGHT).  Armed by the bank-8 marks sight scan, drained per
 * frame by the same refresh; the "!" OAM marks show while it runs. */
#define ALERT_TTL_FRAMES 150
#define NO_ACTOR_INDEX   0xFF

/* Frames to walk a single tile (1 px/frame of an 8px tile).  Movement is
 * animated: a tile commit happens MOVE_FRAMES frames after the move starts,
 * at which point PLAYER_MOVED / exits / encounters are resolved. */
#define MOVE_FRAMES 8

/* Post-flee encounter grace, in frames (2 seconds at 60fps).  Fleeing
 * leaves the hero next to a live hostile, so without this the next step
 * (or patrol tick) would restart the same fight instantly. */
#define WORLD_FLEE_GRACE_FRAMES 120

typedef enum {
    MOVE_STATE_IDLE   = 0,
    MOVE_STATE_MOVING = 1
} MoveState;

/* What the commit of a started move must resolve.  Set by world_try_begin_move
 * from the target tile's contents, consumed by world_update_move. */
typedef enum {
    MOVE_OUTCOME_NONE      = 0,
    MOVE_OUTCOME_NORMAL    = 1,
    MOVE_OUTCOME_EXIT      = 2,
    MOVE_OUTCOME_ENCOUNTER = 3,
    MOVE_OUTCOME_EDGE      = 4,
    MOVE_OUTCOME_RAID_EXIT = 5
} MoveOutcome;

typedef enum {
    MOVE_RESULT_NONE        = 0,
    MOVE_RESULT_BLOCKED     = 1,
    MOVE_RESULT_MOVED       = 2,
    MOVE_RESULT_MAP_CHANGED = 3,
    MOVE_RESULT_ENCOUNTER   = 4
} WorldMoveResult;

/* MapId is a plain uint8_t; its VALUES come from the generated
 * src/world/scene_ids_generated.h (single source of truth:
 * levels/registry.json, emitted by tools/level_compiler/compile.py).
 * Humans add levels in the editor — never hand-edit ids here. */
typedef uint8_t MapId;
#include "scene_ids_generated.h"

/* A single generic exit tile type; the scene definition owns the
 * destination/spawn/visual of each exit. */
typedef enum {
    TILE_FLOOR              = 0,
    TILE_WALL               = 1,
    TILE_EXIT               = 2,
    TILE_BUILDING           = 3,
    TILE_STUMP_TL           = 4,
    TILE_STUMP_TR           = 5,
    TILE_STUMP_BL           = 6,
    TILE_STUMP_BR           = 7,
    /* Forest Landscape tiles: 64 tiles in sheet scan order (0..63),
     * mapping 1:1 to the first 64 forest VRAM slots (RPG_TILE_BASE_WORLD). */
    TILE_FOREST_00 = 8,
    TILE_FOREST_01 = 9,
    TILE_FOREST_02 = 10,
    TILE_FOREST_03 = 11,
    TILE_FOREST_04 = 12,
    TILE_FOREST_05 = 13,
    TILE_FOREST_06 = 14,
    TILE_FOREST_07 = 15,
    TILE_FOREST_08 = 16,
    TILE_FOREST_09 = 17,
    TILE_FOREST_10 = 18,
    TILE_FOREST_11 = 19,
    TILE_FOREST_12 = 20,
    TILE_FOREST_13 = 21,
    TILE_FOREST_14 = 22,
    TILE_FOREST_15 = 23,
    TILE_FOREST_16 = 24,
    TILE_FOREST_17 = 25,
    TILE_FOREST_18 = 26,
    TILE_FOREST_19 = 27,
    TILE_FOREST_20 = 28,
    TILE_FOREST_21 = 29,
    TILE_FOREST_22 = 30,
    TILE_FOREST_23 = 31,
    TILE_FOREST_24 = 32,
    TILE_FOREST_25 = 33,
    TILE_FOREST_26 = 34,
    TILE_FOREST_27 = 35,
    TILE_FOREST_28 = 36,
    TILE_FOREST_29 = 37,
    TILE_FOREST_30 = 38,
    TILE_FOREST_31 = 39,
    TILE_FOREST_32 = 40,
    TILE_FOREST_33 = 41,
    TILE_FOREST_34 = 42,
    TILE_FOREST_35 = 43,
    TILE_FOREST_36 = 44,
    TILE_FOREST_37 = 45,
    TILE_FOREST_38 = 46,
    TILE_FOREST_39 = 47,
    TILE_FOREST_40 = 48,
    TILE_FOREST_41 = 49,
    TILE_FOREST_42 = 50,
    TILE_FOREST_43 = 51,
    TILE_FOREST_44 = 52,
    TILE_FOREST_45 = 53,
    TILE_FOREST_46 = 54,
    TILE_FOREST_47 = 55,
    TILE_FOREST_48 = 56,
    TILE_FOREST_49 = 57,
    TILE_FOREST_50 = 58,
    TILE_FOREST_51 = 59,
    TILE_FOREST_52 = 60,
    TILE_FOREST_53 = 61,
    TILE_FOREST_54 = 62,
    TILE_FOREST_55 = 63,
    TILE_FOREST_56 = 64,
    TILE_FOREST_57 = 65,
    TILE_FOREST_58 = 66,
    TILE_FOREST_59 = 67,
    TILE_FOREST_60 = 68,
    TILE_FOREST_61 = 69,
    TILE_FOREST_62 = 70,
    /* VRAM slot 63 = the water block's last cell (sheet (5,4)):
     * "water bottom right corner wall" (forest_water_bottom_right_corner_wall).
     * The sheet cell is remapped into this slot at encode time (Makefile
     * --tile-coords) because slots 69+ are unreachable from the forest
     * value range.  This value had no tile before the rewire. */
    TILE_FOREST_63 = 71,
    /* Forest row-4 extension (hut + mailbox, sheet slots 64..68): TileType
     * 0xFF is the empty-cell sentinel and the enum must stay <= 0xFE
     * (g_tiletype_fits_u8; 254 kept clear as buffer), so these live in
     * the free 136..140 gap, NOT contiguously after 71 (72+ belongs to
     * castle/village).  The renderer maps them with (value - 72), not
     * (value - TILE_FOREST_00): see ui_draw_terrain_cell.
     * value = 72 + VRAM slot.  (141..145 went to the castle exit +
     * extension, 251..253 to the rest of the castle extension.) */
    TILE_FOREST_64 = 136,
    TILE_FOREST_65 = 137,
    TILE_FOREST_66 = 138,
    TILE_FOREST_67 = 139,
    TILE_FOREST_68 = 140,

    /* Castle Landscape tiles: 45 tiles in sheet scan order (0..44),
     * mapping 1:1 to the 45 castle VRAM slots (RPG_TILE_BASE_WORLD):
     * TILE_CASTLE_<i> renders VRAM block slot i.  Suffixes stay scan
     * indices, NOT values.
     *
     * The base set 00..07 keeps 72..79; the exit keeps value 141 (gap
     * between FOREST_68 and the legacy desolate block).  Everything else
     * takes a contiguous freed block 142..156: the gap values plus
     * evicted legacy desolate WALL_00..WALL_10 (unreferenced by every
     * level; the legacy engine ranges in ui.c now start at WALL_11).
     * 251..253 (top of the u8 range, still <= 0xFE per g_tiletype_fits_u8)
     * stay with the chandelier/vase row as before.  The sheet's fifth
     * row takes the last free values 184..186 (ex-red-square/MERCHANT/
     * STAIRCASE) for the carpet corners + exit up; the row's remaining
     * empty cells share the black-emptiness value 156 under new
     * TILE_CASTLE_37..44 ids.  ui.c maps the 141..156 block through a
     * 16-byte slot table plus a 3-byte table for 184..186 (one range
     * check each instead of a branch ladder); the generated walk/glyph
     * tables absorb the values with no hand edits. */
    TILE_CASTLE_00 = 72,
    TILE_CASTLE_01 = 73,
    TILE_CASTLE_02 = 74,
    TILE_CASTLE_03 = 75,
    TILE_CASTLE_04 = 76,
    TILE_CASTLE_05 = 77,
    TILE_CASTLE_06 = 78,
    TILE_CASTLE_07 = 79,
    TILE_CASTLE_08 = 142,
    TILE_CASTLE_09 = 80,
    TILE_CASTLE_10 = 81,
    TILE_CASTLE_11 = 82,
    TILE_CASTLE_12 = 83,
    TILE_CASTLE_13 = 84,
    TILE_CASTLE_14 = 85,
    TILE_CASTLE_15 = 86,
    TILE_CASTLE_16 = 87,
    TILE_CASTLE_17 = 143,
    TILE_CASTLE_18 = 144,
    TILE_CASTLE_19 = 145,
    TILE_CASTLE_20 = 251,
    TILE_CASTLE_21 = 252,
    TILE_CASTLE_22 = 253,
    TILE_CASTLE_23 = 146,
    TILE_CASTLE_24 = 147,
    TILE_CASTLE_25 = 148,
    TILE_CASTLE_26 = 141,
    TILE_CASTLE_27 = 149,
    TILE_CASTLE_28 = 150,
    TILE_CASTLE_29 = 151,
    TILE_CASTLE_30 = 152,
    TILE_CASTLE_31 = 153,
    TILE_CASTLE_32 = 154,
    TILE_CASTLE_33 = 155,
    TILE_CASTLE_34 = 184,
    TILE_CASTLE_35 = 185,
    TILE_CASTLE_36 = 186,
    TILE_CASTLE_37 = 156,
    TILE_CASTLE_38 = 156,
    TILE_CASTLE_39 = 156,
    TILE_CASTLE_40 = 156,
    TILE_CASTLE_41 = 156,
    TILE_CASTLE_42 = 156,
    TILE_CASTLE_43 = 156,
    TILE_CASTLE_44 = 156,

    /* Village Landscape tiles: 48 tiles in sheet scan order (0..47),
     * mapping 1:1 to the 48-tile village VRAM block (RPG_TILE_BASE_WORLD).
     * TILE_VILLAGE_<i> renders VRAM block i. value = 88 + i. */
    TILE_VILLAGE_00 = 88,
    TILE_VILLAGE_01 = 89,
    TILE_VILLAGE_02 = 90,
    TILE_VILLAGE_03 = 91,
    TILE_VILLAGE_04 = 92,
    TILE_VILLAGE_05 = 93,
    TILE_VILLAGE_06 = 94,
    TILE_VILLAGE_07 = 95,
    TILE_VILLAGE_08 = 96,
    TILE_VILLAGE_09 = 97,
    TILE_VILLAGE_10 = 98,
    TILE_VILLAGE_11 = 99,
    TILE_VILLAGE_12 = 100,
    TILE_VILLAGE_13 = 101,
    TILE_VILLAGE_14 = 102,
    TILE_VILLAGE_15 = 103,
    TILE_VILLAGE_16 = 104,
    TILE_VILLAGE_17 = 105,
    TILE_VILLAGE_18 = 106,
    TILE_VILLAGE_19 = 107,
    TILE_VILLAGE_20 = 108,
    TILE_VILLAGE_21 = 109,
    TILE_VILLAGE_22 = 110,
    TILE_VILLAGE_23 = 111,
    TILE_VILLAGE_24 = 112,
    TILE_VILLAGE_25 = 113,
    TILE_VILLAGE_26 = 114,
    TILE_VILLAGE_27 = 115,
    TILE_VILLAGE_28 = 116,
    TILE_VILLAGE_29 = 117,
    TILE_VILLAGE_30 = 118,
    TILE_VILLAGE_31 = 119,
    TILE_VILLAGE_32 = 120,
    TILE_VILLAGE_33 = 121,
    TILE_VILLAGE_34 = 122,
    TILE_VILLAGE_35 = 123,
    TILE_VILLAGE_36 = 124,
    TILE_VILLAGE_37 = 125,
    TILE_VILLAGE_38 = 126,
    TILE_VILLAGE_39 = 127,
    TILE_VILLAGE_40 = 128,
    TILE_VILLAGE_41 = 129,
    TILE_VILLAGE_42 = 130,
    TILE_VILLAGE_43 = 131,
    TILE_VILLAGE_44 = 132,
    TILE_VILLAGE_45 = 133,
    TILE_VILLAGE_46 = 134,
    TILE_VILLAGE_47 = 135,
    /* Desolate landscape */
    /* Values 146..156 (ex-TILE_DESOLATE_WALL_00..WALL_10) are evicted:
     * reused as the TILE_CASTLE_23..34 extension block above.
     * Unreferenced by every level; the legacy engine ranges in ui.c
     * now start at TILE_DESOLATE_WALL_11. */
    TILE_DESOLATE_WALL_11    = 157,
    TILE_DESOLATE_TREE_TL    = 158,
    TILE_DESOLATE_TREE_TR    = 159,
    TILE_DESOLATE_ROCK_TL    = 160,
    TILE_DESOLATE_ROCK_TR    = 161,
    TILE_DESOLATE_WALL_12    = 162,
    TILE_DESOLATE_WALL_13    = 163,
    TILE_DESOLATE_WALL_14    = 164,
    TILE_DESOLATE_WALL_15    = 165,
    TILE_DESOLATE_WALL_16    = 166,
    TILE_DESOLATE_WALL_17    = 167,
    TILE_DESOLATE_FLOOR_00   = 168,
    TILE_DESOLATE_FLOOR_01   = 169,
    TILE_DESOLATE_FLOOR_02   = 170,
    TILE_DESOLATE_FLOOR_03   = 171,
    TILE_DESOLATE_WALL_18    = 172,
    TILE_DESOLATE_WALL_19    = 173,
    TILE_DESOLATE_TREE_BL    = 174,
    TILE_DESOLATE_TREE_BR    = 175,
    TILE_DESOLATE_ROCK_BL    = 176,
    TILE_DESOLATE_ROCK_BR    = 177,
    TILE_DESOLATE_FLOOR_PLAIN = 178,
    TILE_DESOLATE_HERO_01    = 179,
    TILE_DESOLATE_HERO_02    = 180,
    TILE_DESOLATE_KOBOLD_01  = 181,
    TILE_DESOLATE_KOBOLD_02  = 182,
    TILE_DESOLATE_FIRE_01    = 183,
    /* Value 184 (ex-TILE_DESOLATE_FIRE_02) is evicted: reused as
     * TILE_CASTLE_36 above.  The legacy engine ranges now end at
     * TILE_DESOLATE_FIRE_01. */
    /* Values 185..186 (ex-TILE_DESOLATE_MERCHANT/_STAIRCASE) are evicted:
     * reused as TILE_CASTLE_27/28 above.  The legacy engine ranges now
     * end at TILE_DESOLATE_FIRE_02. */
    /* Desolate Landscape (level-editor) tiles: 64 tiles in sheet scan order,
     * mapping 1:1 to the 64-tile desolate VRAM block (RPG_TILE_BASE_DESOLATE).
     * TILE_DESOLATE_LANDSCAPE_<i> renders VRAM block i. value = 187 + i. */
    TILE_DESOLATE_LANDSCAPE_00 = 187,
    TILE_DESOLATE_LANDSCAPE_01 = 188,
    TILE_DESOLATE_LANDSCAPE_02 = 189,
    TILE_DESOLATE_LANDSCAPE_03 = 190,
    TILE_DESOLATE_LANDSCAPE_04 = 191,
    TILE_DESOLATE_LANDSCAPE_05 = 192,
    TILE_DESOLATE_LANDSCAPE_06 = 193,
    TILE_DESOLATE_LANDSCAPE_07 = 194,
    TILE_DESOLATE_LANDSCAPE_08 = 195,
    TILE_DESOLATE_LANDSCAPE_09 = 196,
    TILE_DESOLATE_LANDSCAPE_10 = 197,
    TILE_DESOLATE_LANDSCAPE_11 = 198,
    TILE_DESOLATE_LANDSCAPE_12 = 199,
    TILE_DESOLATE_LANDSCAPE_13 = 200,
    TILE_DESOLATE_LANDSCAPE_14 = 201,
    TILE_DESOLATE_LANDSCAPE_15 = 202,
    TILE_DESOLATE_LANDSCAPE_16 = 203,
    TILE_DESOLATE_LANDSCAPE_17 = 204,
    TILE_DESOLATE_LANDSCAPE_18 = 205,
    TILE_DESOLATE_LANDSCAPE_19 = 206,
    TILE_DESOLATE_LANDSCAPE_20 = 207,
    TILE_DESOLATE_LANDSCAPE_21 = 208,
    TILE_DESOLATE_LANDSCAPE_22 = 209,
    TILE_DESOLATE_LANDSCAPE_23 = 210,
    TILE_DESOLATE_LANDSCAPE_24 = 211,
    TILE_DESOLATE_LANDSCAPE_25 = 212,
    TILE_DESOLATE_LANDSCAPE_26 = 213,
    TILE_DESOLATE_LANDSCAPE_27 = 214,
    TILE_DESOLATE_LANDSCAPE_28 = 215,
    TILE_DESOLATE_LANDSCAPE_29 = 216,
    TILE_DESOLATE_LANDSCAPE_30 = 217,
    TILE_DESOLATE_LANDSCAPE_31 = 218,
    TILE_DESOLATE_LANDSCAPE_32 = 219,
    TILE_DESOLATE_LANDSCAPE_33 = 220,
    TILE_DESOLATE_LANDSCAPE_34 = 221,
    TILE_DESOLATE_LANDSCAPE_35 = 222,
    TILE_DESOLATE_LANDSCAPE_36 = 223,
    TILE_DESOLATE_LANDSCAPE_37 = 224,
    TILE_DESOLATE_LANDSCAPE_38 = 225,
    TILE_DESOLATE_LANDSCAPE_39 = 226,
    TILE_DESOLATE_LANDSCAPE_40 = 227,
    TILE_DESOLATE_LANDSCAPE_41 = 228,
    TILE_DESOLATE_LANDSCAPE_42 = 229,
    TILE_DESOLATE_LANDSCAPE_43 = 230,
    TILE_DESOLATE_LANDSCAPE_44 = 231,
    TILE_DESOLATE_LANDSCAPE_45 = 232,
    TILE_DESOLATE_LANDSCAPE_46 = 233,
    TILE_DESOLATE_LANDSCAPE_47 = 234,
    TILE_DESOLATE_LANDSCAPE_48 = 235,
    TILE_DESOLATE_LANDSCAPE_49 = 236,
    TILE_DESOLATE_LANDSCAPE_50 = 237,
    TILE_DESOLATE_LANDSCAPE_51 = 238,
    TILE_DESOLATE_LANDSCAPE_52 = 239,
    TILE_DESOLATE_LANDSCAPE_53 = 240,
    TILE_DESOLATE_LANDSCAPE_54 = 241,
    TILE_DESOLATE_LANDSCAPE_55 = 242,
    TILE_DESOLATE_LANDSCAPE_56 = 243,
    TILE_DESOLATE_LANDSCAPE_57 = 244,
    TILE_DESOLATE_LANDSCAPE_58 = 245,
    TILE_DESOLATE_LANDSCAPE_59 = 246,
    TILE_DESOLATE_LANDSCAPE_60 = 247,
    TILE_DESOLATE_LANDSCAPE_61 = 248,
    TILE_DESOLATE_LANDSCAPE_62 = 249,
    TILE_DESOLATE_LANDSCAPE_63 = 250,
    /* Underground tiles: 31 defs in sheet scan order (vram slots 0..35;
     * slots 32..35 share one void def (slot-32 art), like castle 37..44).
     * The u8 TileType space is fully spent, so every tile ALIASES a live
     * value from a kind-gated range instead of taking a new one.
     * Aliasing is safe because every renderer branch except the
     * gateless castle runs (141..156, 184..186, 251..253 -- all avoided
     * here) is gated on tileset kind: a value shared with a forest /
     * village / desolate tile can never render as that tile while kind
     * is UNDERGROUND, and vice versa.  The aliasing contract (enforced
     * by tools/level_compiler/generate_tiles.py, which fails the build
     * on a mismatch): each TILE_UNDERGROUND_<i> must match the live
     * tile's (walkable, glyph) EXACTLY, or movement/palette/screen-buffer
     * behavior corrupts BOTH tilesets sharing the value.
   * Mapping (vram slot -> value -> donor):
   *   30 skeleton bone art    -> 254 (own art; the table in ui.c covers
   *                             208..254 with 251..253 void)
   *   31 skeleton no-bone art -> 254 shared (exact-match alias: same
   *                             walkable glyph as slot 30, so the
   *                             generate_tiles alias rule passes; the
   *                             bone-taken swap is a fixed-bank VRAM
   *                             content swap by game_after_tileset_load,
   *                             never a map-value change)
   *   00..19 walls            -> 228..247 (desolate solid '#')
     *   20,22,23,24 floors      -> 208..211 (desolate walkable ',')
     *   21 stairs (exit)         -> 227 (desolate exit, walkable '>')
     *   25..28 interior corners  -> 212..214 + 220 (desolate solid '#';
     *                             215/216 are treetrunk 't' art and are
     *                             never aliased)
     *   29 solid floor           -> 226 (desolate plain floor, walkable '.';
     *                             exact-match alias: the new floor derives
     *                             '.', same as the donor)
     *   32..35 void (one def)    -> 221 (desolate solid '#'; the manifest
     *                             forces glyph '#' over the object default
     *                             so the entry matches)
     * All values sit in one contiguous run (208..216, 220/221, 226/227,
     * 228..250)
   * plus the skeleton's own value 254,
     * so the renderer maps them through a single fixed-bank slot table
     * (s_ug_slot in ui.c; the fixed bank has room again after the
     * semantic-refill move-out).  A banked-table read was tried first,
     * but fixed-bank code itself executes from the switchable window
     * (ROM bank 1: ui.c links above 0x4000), so an inline bank select
     * would unmap the code mid-execution -- only the WRAM trampoline
     * may switch banks. */
    TILE_UNDERGROUND_00 = 228,
    TILE_UNDERGROUND_01 = 229,
    TILE_UNDERGROUND_02 = 230,
    TILE_UNDERGROUND_03 = 231,
    TILE_UNDERGROUND_04 = 232,
    TILE_UNDERGROUND_05 = 233,
    TILE_UNDERGROUND_06 = 234,
    TILE_UNDERGROUND_07 = 235,
    TILE_UNDERGROUND_08 = 236,
    TILE_UNDERGROUND_09 = 237,
    TILE_UNDERGROUND_10 = 238,
    TILE_UNDERGROUND_11 = 239,
    TILE_UNDERGROUND_12 = 240,
    TILE_UNDERGROUND_13 = 241,
    TILE_UNDERGROUND_14 = 242,
    TILE_UNDERGROUND_15 = 243,
    TILE_UNDERGROUND_16 = 244,
    TILE_UNDERGROUND_17 = 245,
    TILE_UNDERGROUND_18 = 246,
    TILE_UNDERGROUND_19 = 247,
    TILE_UNDERGROUND_20 = 208,
    TILE_UNDERGROUND_21 = 227,
    TILE_UNDERGROUND_22 = 209,
    TILE_UNDERGROUND_23 = 210,
    TILE_UNDERGROUND_24 = 211,
    TILE_UNDERGROUND_25 = 212,
    TILE_UNDERGROUND_26 = 213,
    TILE_UNDERGROUND_27 = 214,
    TILE_UNDERGROUND_28 = 220,
    TILE_UNDERGROUND_29 = 221,
    TILE_UNDERGROUND_FLOOR = 226,
    TILE_UNDERGROUND_1E = 254,
    /* Cryo mini-dungeon tiles (64-tile sheet, aliased like UNDERGROUND). */
    TILE_CRYOS_DUNGEON_FLOOR_PANEL_TOP_LEFT = 8,
    TILE_CRYOS_DUNGEON_FLOOR_PANEL_TOP = 9,
    TILE_CRYOS_DUNGEON_FLOOR_PANEL_TOP_RIGHT = 10,
    TILE_CRYOS_DUNGEON_GLOWING_PLATE_TOP_LEFT = 11,
    TILE_CRYOS_DUNGEON_GLOWING_PLATE_TOP_RIGHT = 12,
    TILE_CRYOS_DUNGEON_PILLAR_TOP = 13,
    TILE_CRYOS_DUNGEON_SMALL_CHEST_CLOSED = 40,
    TILE_CRYOS_DUNGEON_SMALL_CHEST_OPEN = 45,
    TILE_CRYOS_DUNGEON_FLOOR_PANEL_LEFT = 14,
    TILE_CRYOS_DUNGEON_FLOOR_PANEL_ORANGE_CENTER = 70,
    TILE_CRYOS_DUNGEON_FLOOR_PANEL_RIGHT = 15,
    TILE_CRYOS_DUNGEON_GLOWING_PLATE_BOTTOM_LEFT = 16,
    TILE_CRYOS_DUNGEON_GLOWING_PLATE_BOTTOM_RIGHT = 17,
    TILE_CRYOS_DUNGEON_PILLAR_MIDDLE = 18,
    TILE_CRYOS_DUNGEON_CHEST_CLOSED_LEFT = 46,
    TILE_CRYOS_DUNGEON_CHEST_CLOSED_RIGHT = 125,
    TILE_CRYOS_DUNGEON_FLOOR_PANEL_BOTTOM_LEFT = 19,
    TILE_CRYOS_DUNGEON_FLOOR_PANEL_BOTTOM = 24,
    TILE_CRYOS_DUNGEON_FLOOR_PANEL_BOTTOM_RIGHT = 25,
    TILE_CRYOS_DUNGEON_RED_GEM_BAND_TOP_LEFT = 26,
    TILE_CRYOS_DUNGEON_RED_GEM_BAND_TOP_RIGHT = 27,
    TILE_CRYOS_DUNGEON_PILLAR_BASE = 28,
    TILE_CRYOS_DUNGEON_CHEST_OPEN_LEFT = 126,
    TILE_CRYOS_DUNGEON_CHEST_OPEN_RIGHT = 219,
    TILE_CRYOS_DUNGEON_DARK_NICHE_TOP = 33,
    TILE_CRYOS_DUNGEON_ALCOVE_TOP_LEFT = 34,
    TILE_CRYOS_DUNGEON_ALCOVE_TOP_RIGHT = 35,
    TILE_CRYOS_DUNGEON_RED_GEM_BAND_BOTTOM_LEFT = 41,
    TILE_CRYOS_DUNGEON_RED_GEM_BAND_BOTTOM_RIGHT = 42,
    TILE_CRYOS_DUNGEON_DIRT_FLOOR = 86,
    TILE_CRYOS_DUNGEON_ORANGE_FLOOR_CIRCLE = 94,
    TILE_CRYOS_DUNGEON_DARK_FLOOR_SQUARE = 108,
    TILE_CRYOS_DUNGEON_DARK_NICHE_BOTTOM = 43,
    TILE_CRYOS_DUNGEON_ALCOVE_BOTTOM_LEFT = 44,
    TILE_CRYOS_DUNGEON_ORANGE_BLOCK_FRAME = 47,
    TILE_CRYOS_DUNGEON_RUBBLE_FLOOR_EDGE = 109,
    TILE_CRYOS_DUNGEON_DARK_PIT_CORNER = 49,
    TILE_CRYOS_DUNGEON_BLACK_EMPTYNESS = 123,
    TILE_CRYOS_DUNGEON_CHECKER_FLOOR_TILE = 124,
    TILE_CRYOS_DUNGEON_RUNE_FLOOR_TILE = 127,
    TILE_CRYOS_DUNGEON_WALL_LIGHT_GLOW = 50,
    TILE_CRYOS_DUNGEON_WOODEN_PLANK_LEFT = 51,
    TILE_CRYOS_DUNGEON_WOODEN_PLANK_MIDDLE = 52,
    TILE_CRYOS_DUNGEON_WOODEN_PLANK_RIGHT = 53,
    TILE_CRYOS_DUNGEON_STONE_FLOOR_TOP_LEFT = 131,
    TILE_CRYOS_DUNGEON_STONE_FLOOR_TOP_RIGHT = 226,
    TILE_CRYOS_DUNGEON_WOOD_FRAME_LEFT = 54,
    TILE_CRYOS_DUNGEON_WOOD_FRAME_CORNER = 55,
    TILE_CRYOS_DUNGEON_WALL_LEDGE_LEFT = 56,
    TILE_CRYOS_DUNGEON_WALL_LEDGE_MIDDLE = 57,
    TILE_CRYOS_DUNGEON_WALL_LEDGE_RIGHT = 58,
    TILE_CRYOS_DUNGEON_DARK_VOID_LEFT = 59,
    TILE_CRYOS_DUNGEON_DARK_VOID = 60,
    TILE_CRYOS_DUNGEON_DARK_VOID_RIGHT = 61,
    TILE_CRYOS_DUNGEON_DARK_PIT_FRAMED = 62,
    TILE_CRYOS_DUNGEON_METAL_GRATE_DOOR = 63,
    TILE_CRYOS_DUNGEON_BRICK_FLOOR = 29,
    TILE_CRYOS_DUNGEON_SOLID_64 = 64,
    TILE_CRYOS_DUNGEON_SOLID_65 = 65,
    TILE_CRYOS_DUNGEON_SOLID_66 = 66,
    TILE_CRYOS_DUNGEON_SOLID_67 = 67,
    TILE_CRYOS_DUNGEON_SOLID_68 = 68,
    TILE_CRYOS_DUNGEON_SOLID_69 = 69,
    TILE_CRYOS_DUNGEON_SOLID_71 = 71,
    TILE_CRYOS_DUNGEON_SOLID_72 = 72,
    TILE_CRYOS_DUNGEON_SOLID_73 = 73,
    TILE_CRYOS_DUNGEON_SOLID_74 = 74,
    /* Port City tiles (80-tile sheet, VRAM slots 0..79, aliased like
     * UNDERGROUND/DUNGEON: the u8 TileType space is spent, so each
     * TILE_PORT_CITY_<slot> reuses a live value whose tile matches
     * exactly (walkable + glyph; see generate_tiles.py).  Walkable
     * sand/puddle/deck-edge defs carry an explicit comma glyph to
     * reach the walkable-comma donor pool (the 19 walkable-dot values
     * are all spent).  Rendering maps values to VRAM slots through
     * g_tile_slot_wram (window 8..131) plus g_port_slot_hi (144,145
     * + 208..211); see ui_load_port_city_tileset_banked (bank 13).
     * Artist palette set (portcity1-6, assets/palette.txt). */
    TILE_PORT_CITY_00 = 70,
    TILE_PORT_CITY_03 = 29,
    TILE_PORT_CITY_04 = 8,
    TILE_PORT_CITY_05 = 86,
    TILE_PORT_CITY_06 = 9,
    TILE_PORT_CITY_07 = 30,
    TILE_PORT_CITY_08 = 40,
    TILE_PORT_CITY_09 = 45,
    TILE_PORT_CITY_10 = 94,
    TILE_PORT_CITY_11 = 108,
    TILE_PORT_CITY_12 = 31,
    TILE_PORT_CITY_13 = 32,
    TILE_PORT_CITY_14 = 109,
    TILE_PORT_CITY_15 = 123,
    TILE_PORT_CITY_16 = 124,
    TILE_PORT_CITY_17 = 10,
    TILE_PORT_CITY_18 = 11,
    TILE_PORT_CITY_19 = 12,
    TILE_PORT_CITY_20 = 127,
    TILE_PORT_CITY_21 = 131,
    TILE_PORT_CITY_22 = 13,
    TILE_PORT_CITY_23 = 14,
    TILE_PORT_CITY_24 = 208,
    TILE_PORT_CITY_25 = 15,
    TILE_PORT_CITY_26 = 144,
    TILE_PORT_CITY_27 = 16,
    TILE_PORT_CITY_28 = 128,
    TILE_PORT_CITY_29 = 17,
    TILE_PORT_CITY_30 = 145,
    TILE_PORT_CITY_31 = 18,
    TILE_PORT_CITY_32 = 19,
    TILE_PORT_CITY_33 = 24,
    TILE_PORT_CITY_34 = 25,
    TILE_PORT_CITY_35 = 26,
    TILE_PORT_CITY_36 = 27,
    TILE_PORT_CITY_37 = 28,
    TILE_PORT_CITY_38 = 33,
    TILE_PORT_CITY_39 = 34,
    TILE_PORT_CITY_40 = 35,
    TILE_PORT_CITY_41 = 41,
    TILE_PORT_CITY_42 = 209,
    TILE_PORT_CITY_43 = 210,
    TILE_PORT_CITY_44 = 211,
    TILE_PORT_CITY_45 = 42,
    TILE_PORT_CITY_46 = 43,
    TILE_PORT_CITY_47 = 44,
    TILE_PORT_CITY_48 = 47,
    TILE_PORT_CITY_49 = 49,
    TILE_PORT_CITY_50 = 50,
    TILE_PORT_CITY_51 = 51,
    TILE_PORT_CITY_52 = 52,
    TILE_PORT_CITY_53 = 53,
    TILE_PORT_CITY_54 = 54,
    /* Port City boat/sail variants (mirror + right/down/left rotations,
     * sheet slots 71..122): same alias rule as the base set -- each
     * reuses a live solid-terrain value with exact (walkable, glyph)
     * match.  62 donors sit in the 8..131 window (shared
     * g_tile_slot_wram); 6 ride the extended g_port_slot_hi windows
     * 142..147 + 206..211 (same shape as the base 144,145/208..211
     * pair, just wider -- no new fixed-bank branches). */
    TILE_PORT_CITY_55 = 55,
    TILE_PORT_CITY_56 = 56,
    TILE_PORT_CITY_57 = 57,
    TILE_PORT_CITY_58 = 58,
    TILE_PORT_CITY_59 = 59,
    TILE_PORT_CITY_60 = 60,
    TILE_PORT_CITY_61 = 61,
    TILE_PORT_CITY_62 = 62,
    TILE_PORT_CITY_63 = 63,
    TILE_PORT_CITY_64 = 64,
    TILE_PORT_CITY_65 = 65,
    TILE_PORT_CITY_66 = 66,
    TILE_PORT_CITY_67 = 67,
    TILE_PORT_CITY_68 = 68,
    TILE_PORT_CITY_69 = 69,
    TILE_PORT_CITY_70 = 71,
    TILE_PORT_CITY_71 = 72,
    TILE_PORT_CITY_72 = 73,
    TILE_PORT_CITY_73 = 74,
    TILE_PORT_CITY_74 = 75,
    TILE_PORT_CITY_75 = 76,
    TILE_PORT_CITY_76 = 77,
    TILE_PORT_CITY_77 = 78,
    TILE_PORT_CITY_78 = 79,
    TILE_PORT_CITY_79 = 80,
    TILE_PORT_CITY_80 = 81,
    TILE_PORT_CITY_81 = 82,
    TILE_PORT_CITY_82 = 83,
    TILE_PORT_CITY_83 = 84,
    TILE_PORT_CITY_84 = 85,
    TILE_PORT_CITY_85 = 87,
    TILE_PORT_CITY_86 = 88,
    TILE_PORT_CITY_87 = 89,
    TILE_PORT_CITY_88 = 90,
    TILE_PORT_CITY_89 = 91,
    TILE_PORT_CITY_90 = 92,
    TILE_PORT_CITY_91 = 93,
    TILE_PORT_CITY_92 = 95,
    TILE_PORT_CITY_93 = 96,
    TILE_PORT_CITY_94 = 98,
    TILE_PORT_CITY_95 = 99,
    TILE_PORT_CITY_96 = 100,
    TILE_PORT_CITY_97 = 101,
    TILE_PORT_CITY_98 = 102,
    TILE_PORT_CITY_99 = 103,
    TILE_PORT_CITY_100 = 104,
    TILE_PORT_CITY_101 = 105,
    TILE_PORT_CITY_102 = 106,
    TILE_PORT_CITY_103 = 107,
    TILE_PORT_CITY_104 = 110,
    TILE_PORT_CITY_105 = 111,
    TILE_PORT_CITY_106 = 112,
    TILE_PORT_CITY_107 = 114,
    TILE_PORT_CITY_108 = 115,
    TILE_PORT_CITY_109 = 116,
    TILE_PORT_CITY_110 = 117,
    TILE_PORT_CITY_111 = 118,
    TILE_PORT_CITY_112 = 119,
    TILE_PORT_CITY_113 = 121,
    TILE_PORT_CITY_114 = 122,
    TILE_PORT_CITY_115 = 129,
    TILE_PORT_CITY_116 = 130,
    TILE_PORT_CITY_117 = 142,
    TILE_PORT_CITY_118 = 143,
    TILE_PORT_CITY_119 = 146,
    TILE_PORT_CITY_120 = 147,
    TILE_PORT_CITY_121 = 206,
    TILE_PORT_CITY_122 = 207,
    /* Swamp tiles (40-tile sheet, VRAM slots 0..39, aliased like
     * UNDERGROUND/DUNGEON/PORT_CITY: the u8 TileType space is spent, so
     * each TILE_SWAMP_<slot> reuses a live value whose tile matches
     * exactly (walkable + glyph; see generate_tiles.py).  Every donor sits
     * in the shared 8..131 g_tile_slot_wram window, so the renderer's
     * slot-table branch needs no extra high-window handling.  Artist
     * palette set (swamp1/swamp2, assets/palette.txt). */
    TILE_SWAMP_00 = 8, /* water top left corner wall */
    TILE_SWAMP_01 = 9, /* water top wall */
    TILE_SWAMP_02 = 10, /* water top wall */
    TILE_SWAMP_03 = 11, /* water top wall */
    TILE_SWAMP_04 = 12, /* water top right corner wall */
    TILE_SWAMP_05 = 13, /* water left wall */
    TILE_SWAMP_06 = 14, /* water frame 1 */
    TILE_SWAMP_07 = 15, /* water frame 2 */
    TILE_SWAMP_08 = 16, /* plain water */
    TILE_SWAMP_09 = 17, /* water right wall */
    TILE_SWAMP_10 = 18, /* water left wall */
    TILE_SWAMP_11 = 19, /* water with stuff */
    TILE_SWAMP_12 = 24, /* water right wall */
    TILE_SWAMP_13 = 25, /* water left wall */
    TILE_SWAMP_14 = 26, /* water with stuff */
    TILE_SWAMP_15 = 27, /* water with stuff */
    TILE_SWAMP_16 = 28, /* water right wall */
    TILE_SWAMP_17 = 70, /* floor with stuff walkable */
    TILE_SWAMP_18 = 86, /* floor with puddle walkable */
    TILE_SWAMP_19 = 94, /* plain floor */
    TILE_SWAMP_20 = 33, /* water bottom left corner wall */
    TILE_SWAMP_21 = 34, /* water bottom wall */
    TILE_SWAMP_22 = 35, /* water bottom wall */
    TILE_SWAMP_23 = 41, /* water bottom wall */
    TILE_SWAMP_24 = 42, /* water bottom right corner wall */
    TILE_SWAMP_25 = 48, /* exit */
    TILE_SWAMP_26 = 108, /* floor with stuff walkable */
    TILE_SWAMP_27 = 43, /* rock */
    TILE_SWAMP_28 = 44, /* signpost */
    TILE_SWAMP_29 = 47, /* crumbled wall 1 */
    TILE_SWAMP_30 = 49, /* crumbled wall 2 */
    TILE_SWAMP_31 = 50, /* left log */
    TILE_SWAMP_32 = 51, /* right log */
    TILE_SWAMP_33 = 52, /* top left treetop */
    TILE_SWAMP_34 = 53, /* top right tree top */
    TILE_SWAMP_35 = 54, /* bottom left treetrunk */
    TILE_SWAMP_36 = 55, /* bottom right tree trunk */
    TILE_SWAMP_37 = 109, /* plain floor */
    TILE_SWAMP_38 = 123, /* plain floor */
    TILE_SWAMP_39 = 124, /* plain floor */
    /* House interior tiles (48-tile sheet, VRAM slots 0..47, aliased like
     * DUNGEON/PORT_CITY/SWAMP: each TILE_HOUSE_<slot> reuses a live value
     * whose (walkable, glyph) matches exactly; 44 donors sit in 8..131
     * (g_tile_slot_wram) and 4 walkable donors sit in 144..145 + 208..209
     * (g_port_slot_hi).  Artist palette set (house1/4/8/7/2/12/5). */
    TILE_HOUSE_00 = 8,   /* wall */
    TILE_HOUSE_01 = 9,   /* outside */
    TILE_HOUSE_02 = 70,  /* wooden floor staggered */
    TILE_HOUSE_03 = 86,  /* wooden floor horizontal */
    TILE_HOUSE_04 = 10,  /* fireplace frame 1 */
    TILE_HOUSE_05 = 11,  /* fireplace frame 2 */
    TILE_HOUSE_06 = 94,  /* floor light top horizontal */
    TILE_HOUSE_07 = 108, /* floor light top staggered */
    TILE_HOUSE_08 = 12,  /* wall sword and shield */
    TILE_HOUSE_09 = 13,  /* wall deer antlers */
    TILE_HOUSE_10 = 14,  /* soup cauldron */
    TILE_HOUSE_11 = 15,  /* window */
    TILE_HOUSE_12 = 109, /* window light top */
    TILE_HOUSE_13 = 16,  /* bookshelf top */
    TILE_HOUSE_14 = 17,  /* grandfather clock top */
    TILE_HOUSE_15 = 18,  /* wooden barrel */
    TILE_HOUSE_16 = 19,  /* cat on red rug */
    TILE_HOUSE_17 = 24,  /* chair facing right */
    TILE_HOUSE_18 = 25,  /* chair facing left */
    TILE_HOUSE_19 = 26,  /* table with plate 1 */
    TILE_HOUSE_20 = 27,  /* table with plate 2 */
    TILE_HOUSE_21 = 28,  /* table bottom left */
    TILE_HOUSE_22 = 33,  /* table bottom right */
    TILE_HOUSE_23 = 34,  /* table top empty */
    TILE_HOUSE_24 = 123, /* floor light diagonal left */
    TILE_HOUSE_25 = 124, /* floor light diagonal right */
    TILE_HOUSE_26 = 127, /* red rug top left corner */
    TILE_HOUSE_27 = 131, /* red rug top edge */
    TILE_HOUSE_28 = 144, /* red rug top right corner */
    TILE_HOUSE_29 = 35,  /* bookshelf bottom */
    TILE_HOUSE_30 = 41,  /* grandfather clock bottom */
    TILE_HOUSE_31 = 42,  /* potted flower */
    TILE_HOUSE_32 = 145, /* red rug left edge */
    TILE_HOUSE_33 = 29,  /* red rug center */
    TILE_HOUSE_34 = 30,  /* red rug right edge */
    TILE_HOUSE_35 = 31,  /* red rug bottom left corner */
    TILE_HOUSE_36 = 32,  /* red rug bottom edge */
    TILE_HOUSE_37 = 208, /* red rug bottom right corner */
    TILE_HOUSE_38 = 43,  /* wooden stool */
    TILE_HOUSE_39 = 48,  /* exit doorway light */
    TILE_HOUSE_40 = 209, /* doorway light top */
    TILE_HOUSE_41 = 44,  /* bed top left */
    TILE_HOUSE_42 = 47,  /* bed top right */
    TILE_HOUSE_43 = 49,  /* bed bottom left */
    TILE_HOUSE_44 = 50,  /* bed bottom right */
    TILE_HOUSE_45 = 51,  /* empty 1 */
    TILE_HOUSE_46 = 52,  /* empty 2 */
    TILE_HOUSE_47 = 53,  /* empty 3 */
} TileType;

/* Tile ids live in uint8_t map arrays with 0xFF reserved as a sentinel
 * (empty/unset cell), so the enum must never reach it -- 254 was the
 * last clear value past the castle extension (251..253) and now belongs
 * to the underground skeleton tiles (walkable bone art the tunnel
 * skeleton NPC stands on; with-bone and no-bone share 254 under the
 * exact-match alias rule).  The u8 TileType space is now fully spent:
 * any further tile needs an alias or a repurposed value (see
 * generate_tiles.py landscape_entries).  Enforced by g_tiletype_fits_u8
 * in world.c (kept out of this header so the 2 bytes are emitted once). */

/* Frames between autonomous patrol steps for hostile actors (~0.53 seconds). */
#define PATROL_STEP_INTERVAL 32

/* How a world actor is drawn in the overworld.  The choice is a
 * per-actor property selected by the level editor's object sprite
 * (overworld_sprite / animation_frames) and carried end-to-end from the
 * level JSON through compile.py into the ROM.  Defined here so both
 * WorldActorRuntime (this header) and WorldActorDefinition (actor.h, which
 * includes world.h) can use it without a circular include.  Values are
 * append-only: compiled rows store them numerically. */
typedef enum {
    SPRITE_KIND_ASCII = 0,  /* render the ASCII visual via the console font */
    SPRITE_KIND_KOBOLD = 1, /* 2-frame slime-as-kobold OBJ sprite */
    SPRITE_KIND_BAT = 2,    /* 2-frame per-map bat OBJ sprite */
    SPRITE_KIND_BOSS = 3,   /* 2x2 castle boss drawn as background tiles */
    SPRITE_KIND_CHEST = 4,  /* 1-frame pickup chest OBJ sprite (statics) */
    SPRITE_KIND_TILE = 5,   /* background-art actor: cell shows its tileset
                               map tile (NPC art), no OAM sprite */
    SPRITE_KIND_LOCK = 7,
    SPRITE_KIND_ENEMY = 6   /* per-enemy-type shared OAM sprite (append-only):
                               art comes from the enemy-type row named by
                               ow_type (0xFF = fall back to ASCII glyph) */
} ActorSpriteKind;

/* Mutable runtime state for a spawned World Actor.  Static actor
 * configuration lives in WorldActorDefinition; hostile actors are spawned
 * into World.actors by actor_load_scene().  actor_id is the persistent
 * ActorId copied from the definition (0 for non-persistent). */
typedef struct {
    uint16_t actor_id;
    EntityId id;
    uint8_t active;
    uint8_t x;
    uint8_t y;
    uint8_t facing;
    uint8_t hp;
    uint8_t max_hp;
    uint8_t flags;               /* runtime state flags (future) */
    uint8_t gold_reward;         /* copied from the definition */
    uint8_t reward_currency;     /* copied from the definition */
    const char *display_name;    /* copied from the definition */
    uint8_t visual;              /* ASCII char: 'S', 'B', etc. */
    ActorSpriteKind sprite_kind; /* how this actor is drawn (from def) */
    uint8_t ow_type;             /* enemy-type OAM index for SPRITE_KIND_ENEMY
                                    (into g_enemy_types; 0xFF = ASCII fallback) */
    uint8_t spawn_x;             /* patrol anchor origin */
    uint8_t spawn_y;
    uint8_t ai_type;             /* ActorAiType */
    uint8_t ai_step;             /* step index in patrol cycle */
    uint8_t ai_timer;            /* countdown to next patrol step */
    uint8_t move_state;          /* 0 = idle, 1 = moving between tiles */
    uint8_t move_target_x;
    uint8_t move_target_y;
    uint8_t move_progress;       /* 0..7 sub-tile pixels */
    uint8_t battle_type;         /* BattleId */
    uint8_t solo;                /* copied from the definition: engage alone */
} WorldActorRuntime;

typedef struct {
    uint8_t width;
    uint8_t height;
    MapId map_id;
    uint8_t encounter_actor_index;   /* slot in actors[], or NO_ACTOR_INDEX */
    bool map_changed;
    Entity player;
    WorldActorRuntime actors[MAX_WORLD_ACTORS];
    uint8_t map[WORLD_HEIGHT][WORLD_WIDTH];

    /* Overworld camera in PIXELS (top-left of the view window).  The camera
     * follows the player's pixel position smoothly (world_update_scroll);
     * SCX/SCY are set from these each frame and the tilemap window is drawn
     * around scroll_x/y (= camera_px/8).  Runtime only, never persistent. */
    uint8_t camera_px_x;
    uint8_t camera_px_y;

    /* Overworld camera tile origin (camera_px/8), the top-left tile of the
     * view window into the scene.  Derived by world_update_scroll and
     * exposed to the snapshot as scroll_x/scroll_y. */
    uint8_t scroll_x;
    uint8_t scroll_y;

    /* Movement animation state (runtime only, never persistent).  When
     * move_state == MOVE_STATE_MOVING, the player is animating from
     * player.position toward move_target over MOVE_FRAMES; the tile
     * position only commits at the end of the walk.  The renderer
     * derives the sub-tile pixel position from (position, target,
     * progress).  Diagonal wall-hug slides run at the same speed. */
    uint8_t move_state;      /* MoveState */
    uint8_t move_target_x;   /* target tile committed at the end of the walk */
    uint8_t move_target_y;
    uint8_t move_progress;   /* 0..MOVE_FRAMES, sub-tile pixel offset */
    uint8_t move_outcome;    /* MoveOutcome resolved at commit */

    /* Scene tileset kind, copied from the scene definition at load time.
     * Appended at the END of World (never mid-struct): the renderer reads
     * it per cell instead of the fragile static cache in scene.c, whose
     * map-0 line could poison once and misrender a whole map as generic
     * fallback art.  Runtime only, never persistent. */
    WorldTilesetKind tileset_kind;

    /* Edge-crossing target (MapId) for MOVE_OUTCOME_EDGE moves, staged by
     * world_try_begin_move and consumed by world_update_move.  Runtime
     * only, never persistent. */
    uint8_t move_param;
    /* Edge-crossing direction (NbrEdge) for MOVE_OUTCOME_EDGE moves: the
     * commit path must mirror the decide path exactly (corners belong to
     * two edges), so the direction is staged, never recomputed. */
    uint8_t move_dir;
    /* Point-exit destination, staged by world_try_begin_move on the
     * MOVE_OUTCOME_EXIT path and consumed at commit.  Kept separate from
     * move_target_x/y (which stays the STEPPED gate tile so the walk
     * animation is a normal one-tile step, not a slide toward the far
     * destination).  Runtime only, never persistent. */
    uint8_t move_exit_x;
    uint8_t move_exit_y;

    /* Post-flee encounter grace, in frames (WORLD_FLEE_GRACE_FRAMES at
     * flee time, ticked down once per overworld frame, cleared on scene
     * load).  While nonzero, both encounter sources -- stepping toward
     * a hostile and a patrol stepping onto the hero -- resolve as plain
     * bumps instead of fights, so no ENCOUNTER_STARTED fires.  Appended
     * at the END of World (never mid-struct).  Runtime only, never
     * persistent. */
    uint8_t encounter_cooldown;
} World;

/* Neighbor edge indices (n,s,e,w), shared by the move decision (the staged
 * move_dir must match the decide path exactly: corners resolve N/S
 * before E/W). Edge entry itself is the destination's arrival-side named
 * entry (or its main spawn), never a mirror. */
typedef enum {
    NBR_N = 0,
    NBR_S = 1,
    NBR_E = 2,
    NBR_W = 3
} NbrEdge;

void world_init(World *w, GameState *state);
void world_load_map(World *w, MapId map_id, GameState *state);
void world_change_map(World *w, MapId map_id, uint8_t spawn_x, uint8_t spawn_y,
                      GameState *state);

/* Overworld camera: keep the player centred in the WORLD_VIEW_W x
 * WORLD_VIEW_H view, clamped at the scene bounds (scenes smaller than the
 * view never scroll; near a scene edge the player moves off-centre while
 * the camera stays at the boundary).  The vertical centre stays at
 * player_py - 72 (row 9 of the 17-row view, one below exact centre):
 * keeping the old offset leaves every above-bottom camera position
 * bit-identical and only the bottom clamp reveals one more row.  The
 * camera glides smoothly in pixels (SCX/SCY); scroll_x/y (= camera_px/8)
 * drive the tile window and the snapshot.  Called once per overworld
 * frame. */
void world_update_scroll(World *w);

/* Animated movement: world_try_begin_move validates the target and starts
 * the MOVE_FRAMES animation (returns BLOCKED if the tile cannot be walked);
 * world_update_move advances it one frame and resolves the commit (tile
 * move, exit, or encounter).  Returns a WorldMoveResult for the caller.
 * The renderer derives the player's pixel position from the move state via
 * world_player_px/player_py. */
WorldMoveResult world_try_begin_move(World *w, int8_t dx, int8_t dy,
                                     const GameState *state);
WorldMoveResult world_update_move(World *w, GameState *state);

/* Advance autonomous patrol AI for all active hostile actors in the scene.
 * If an actor steps into the player, sets encounter_actor_index and returns
 * MOVE_RESULT_ENCOUNTER. */
WorldMoveResult world_update_actors(World *w);

/* Renderer pixel position (tile*8 plus the sub-tile walk progress) of the
 * player sprite.  Valid whenever the player is not animating a move. */
uint8_t world_player_px(const World *w);
uint8_t world_player_py(const World *w);

void world_on_battle_end(Game *g, bool victory);
void world_patrol_slot_banked(void);

/* End a battle by fleeing: the enemy stays on the map at the HP it had when
 * the hero ran (written back into the runtime actor); no reward, defeat or
 * quest progress is applied. */
void world_on_battle_fled(Game *g);

#endif /* WORLD_H */
