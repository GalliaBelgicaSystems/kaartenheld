# Makefile for Game Boy ROM development with GBDK-4 and RGBDS

# Delete a target when its recipe fails: the link rules fail loudly on
# rgblink bank-overflow warnings (AGENTS.md 52.18) AFTER the linker has
# already written the ROM, so without this the corrupt .gb survives and
# the next make reports "up to date" and exits 0 on top of it.
.DELETE_ON_ERROR:

CC = lcc
RGBFIX = rgbfix

BUILD_DIR = build
SRC_DIR = src

TARGET = $(BUILD_DIR)/kaartenheld.gb
TARGET_DEBUG = $(BUILD_DIR)/kaartenheld_debug.gb
TARGET_TRAVEL = $(BUILD_DIR)/kaartenheld-travel-demo.gb

JOBS ?= auto

# sdldgb links entire archives; trimmed closures keep the non-bankable
# _HOME area below 0x8000 on MBC5 (see docs/roadmap.md state foundation).
GB_LITE = $(BUILD_DIR)/gb_lite.lib
SM83_LITE = $(BUILD_DIR)/sm83_lite.lib

GENERATED_MUSIC_DIR = generated/music
RGBASM_HUGE ?= $(shell command -v rgbasm-huge 2>/dev/null || echo rgbasm)
RGB2SDAS = python3 tools/rgb2sdas.py
UGE2SOURCE = uge2source

INCLUDES = -I$(SRC_DIR) -I$(SRC_DIR)/core -I$(SRC_DIR)/world -I$(SRC_DIR)/battle -I$(SRC_DIR)/input -I$(SRC_DIR)/audio -I$(SRC_DIR)/ui -I$(SRC_DIR)/debug -I$(SRC_DIR)/screens -I$(SRC_DIR)/game -Ilib/hUGEDriver/include -I$(GENERATED_MUSIC_DIR) -I$(GENERATED_SFX_DIR) -I$(GENERATED_TILES_DIR)

ALL_SRCS = $(wildcard $(SRC_DIR)/*.c) $(wildcard $(SRC_DIR)/*/*.c)
BANK5_EARLY_SRCS = $(SRC_DIR)/world/scene_load.c
SRCS = $(BANK5_EARLY_SRCS) $(filter-out $(BANK5_EARLY_SRCS),$(ALL_SRCS))
# Frozen harness-test content (tools/scenarios/fixtures/levels/, compiled
# with --bank 4 into src/game/*_content_test.c): compiled ONLY into the
# debug (harness) build so the scenario suite sees a stable world while
# real content (levels/) evolves freely.  The release build must never
# see these symbols (same g_scenes/g_actor_tables names).
TEST_CONTENT_SRCS = $(SRC_DIR)/game/scenes_content_test.c $(SRC_DIR)/game/actors_content_test.c
CONTENT_SRCS = $(SRC_DIR)/game/scenes_content.c $(SRC_DIR)/game/actors_content.c \
	$(SRC_DIR)/game/scenes_terrain_b6.c $(SRC_DIR)/game/scenes_terrain_b11.c $(SRC_DIR)/game/scenes_terrain_b9.c \
	$(SRC_DIR)/game/scenes_terrain_b12.c $(SRC_DIR)/game/scenes_terrain_b8.c $(SRC_DIR)/game/scenes_terrain_b15.c
# Travel-demo-only sources (new ROM, kaartenheld-travel-demo.gb): the
# journey slice (state, screen, generated tables).  Excluded from the
# main ROMs so journey content can never affect the main game or its
# memory budget; linked into OBJS_TRAVEL only.
TRAVEL_SRCS = $(SRC_DIR)/game/travel.c $(SRC_DIR)/game/travel_screen.c \
	$(SRC_DIR)/game/travel_content.c $(SRC_DIR)/game/travel_paint_banked.c \
	$(SRC_DIR)/game/travel_supply_banked.c \
	$(SRC_DIR)/game/travel_logic_banked.c $(SRC_DIR)/game/travel_art_content.c \
	$(SRC_DIR)/game/travel_chrome_content.c \
	$(SRC_DIR)/game/travel_gear_status_banked.c
SRCS := $(filter-out $(TEST_CONTENT_SRCS) $(TRAVEL_SRCS),$(SRCS))
# Release-only source: the title-logo data+loader must stay in bank 5 for
# the harness build (layout-pinned; AGENTS.md 52.19) but moves to bank 11 in
# release (pristine) to free the tight world/shop banks.  Excluded from
# the debug link (the debug copy lives in tiles_content.c).
RELEASE_ONLY_SRCS = $(SRC_DIR)/screens/title_logo_content.c

DEBUG_SRCS = $(filter-out $(CONTENT_SRCS) $(RELEASE_ONLY_SRCS),$(SRCS)) $(TEST_CONTENT_SRCS)

# Debug-harness-only sources excluded from the release ROM.
# telemetry.c (ring buffer + snapshot dispatch) is debug-only now: release
# builds compile telemetry calls out via no-op macros in telemetry.h, so the
# 670 B WRAM ring and all per-event CPU leave the release ROM.  The one
# telemetry arg with a gameplay side effect (loot-count read) is #ifdef'd at
# its call site in world.c.
# telemetry_snap.c is the banked extended-snapshot builder (debug-only).
DEBUG_ONLY_SRCS = $(SRC_DIR)/debug/scenarios.c $(SRC_DIR)/debug/telemetry.c $(SRC_DIR)/debug/telemetry_emit_banked.c $(SRC_DIR)/debug/telemetry_snap.c $(SRC_DIR)/debug/snapshot_banked.c $(SRC_DIR)/debug/dbg_action_banked.c $(SRC_DIR)/debug/scenario_load_banked.c $(SRC_DIR)/battle/battle_ff_defeat_banked.c
RELEASE_SRCS = $(filter-out $(DEBUG_ONLY_SRCS),$(SRCS))

MUSIC_SRCS = $(GENERATED_MUSIC_DIR)/battle.c $(GENERATED_MUSIC_DIR)/desolate_landscape.c $(GENERATED_MUSIC_DIR)/forest.c $(GENERATED_MUSIC_DIR)/boss_fight.c $(GENERATED_MUSIC_DIR)/village.c $(GENERATED_MUSIC_DIR)/castle.c $(GENERATED_MUSIC_DIR)/mimic.c $(GENERATED_MUSIC_DIR)/mimic_intro.c $(GENERATED_MUSIC_DIR)/title.c $(GENERATED_MUSIC_DIR)/victory.c $(GENERATED_MUSIC_DIR)/opening_more.c $(GENERATED_MUSIC_DIR)/chest_opening.c $(GENERATED_MUSIC_DIR)/game_over.c $(GENERATED_MUSIC_DIR)/ending.c $(GENERATED_MUSIC_DIR)/casino.c $(GENERATED_MUSIC_DIR)/underground.c
GENERATED_SFX_DIR = generated/sfx
# Explicit list (not wildcard): asset names contain spaces, which make
# would split. Escaped following the assets/music rules' convention.
SFX_UGE = assets/sfx/sfx\ accept.uge assets/sfx/sfx\ back.uge \
          assets/sfx/sfx\ block.uge assets/sfx/sfx\ cursor.uge \
          assets/sfx/sfx\ heal.uge assets/sfx/sfx\ hurt.uge \
          assets/sfx/sfx\ hit.uge assets/sfx/sfx\ hit2.uge \
          assets/sfx/alert.uge assets/sfx/explosion.uge \
          assets/sfx/cash_register.uge
# screens/sfx.json may map any SFX id to any .uge (assets/sfx or
# assets/music), so the tables depend on the registry plus both pools.
SFX_REGISTRY = screens/sfx.json
SFX_ALL_UGE = $(SFX_UGE) \
              assets/music/Battle\ BGM.uge assets/music/Boss\ fight.uge \
              assets/music/castle.uge assets/music/desolate_landscape.uge \
              assets/music/Forest.uge assets/music/Mimic.uge \
              assets/music/title\ long.uge assets/music/title\ short.uge \
              assets/music/Village.uge
# Both C files come from one transcriber run (plus sfx_tables.h); the
# recipe is deterministic, so a double invocation is a harmless no-op.
SFX_TABLES = $(GENERATED_SFX_DIR)/sfx_tables.c $(GENERATED_SFX_DIR)/sfx_index.c
MUSIC_OBJS = $(patsubst $(GENERATED_MUSIC_DIR)/%.c,$(BUILD_DIR)/music/%.o,$(MUSIC_SRCS))
MUSIC_OBJS_DEBUG = $(patsubst $(GENERATED_MUSIC_DIR)/%.c,$(BUILD_DIR)/debug/music/%.o,$(MUSIC_SRCS))

HUGEDRIVER_OBJ = $(BUILD_DIR)/lib/hUGEDriver.o
HUGEDRIVER_OBJ_DEBUG = $(BUILD_DIR)/debug/lib/hUGEDriver.o
# Second hUGE driver copy in bank 7 (renamed exports, see rules below) so
# the mimic song can live outside the full bank 6.  The driver reads song
# bytes through the mapped ROM window, so driver + song must share a bank.
HUGEDRIVER_B7_OBJ = $(BUILD_DIR)/lib/hUGEDriver_b7.o
HUGEDRIVER_B7_OBJ_DEBUG = $(BUILD_DIR)/debug/lib/hUGEDriver_b7.o
# Third hUGE driver copy in bank 9 (renamed exports) for the casino song:
# bank 7 has only ~640 B free in the release layout (the debug build has
# ~1.5 KB) and the casino track's data is ~3.3 KB, so the song moves to
# the pristine bank 9 (MBC5 low byte reaches 8-15 with the high byte 0)
# together with its own driver copy (~1.9 KB; driver + song must share a
# bank -- the driver reads song bytes through the mapped window).
HUGEDRIVER_B9_OBJ = $(BUILD_DIR)/lib/hUGEDriver_b9.o
HUGEDRIVER_B9_OBJ_DEBUG = $(BUILD_DIR)/debug/lib/hUGEDriver_b9.o

OBJS = $(patsubst $(SRC_DIR)/%.c,$(BUILD_DIR)/%.o,$(RELEASE_SRCS)) $(MUSIC_OBJS) $(SFX_OBJS) $(HUGEDRIVER_OBJ) $(HUGEDRIVER_B7_OBJ) $(HUGEDRIVER_B9_OBJ)
OBJS_DEBUG = $(patsubst $(SRC_DIR)/%.c,$(BUILD_DIR)/debug/%.o,$(DEBUG_SRCS)) $(MUSIC_OBJS_DEBUG) $(SFX_OBJS_DEBUG) $(HUGEDRIVER_OBJ_DEBUG) $(HUGEDRIVER_B7_OBJ_DEBUG) $(HUGEDRIVER_B9_OBJ_DEBUG)
# Travel-demo prototype ROM: same release content, separate objects with
# -DTRAVEL_DEMO (own build dir so the main ROMs never see the flag).
# Music/SFX/driver blobs carry no demo branches, so the release ones link.
OBJS_TRAVEL = $(patsubst $(SRC_DIR)/%.c,$(BUILD_DIR)/travel/%.o,$(RELEASE_SRCS)) $(patsubst $(SRC_DIR)/%.c,$(BUILD_DIR)/travel/%.o,$(TRAVEL_SRCS)) $(MUSIC_OBJS) $(SFX_OBJS) $(HUGEDRIVER_OBJ) $(HUGEDRIVER_B7_OBJ) $(HUGEDRIVER_B9_OBJ)

# Emulator detection
EMULATOR ?= $(shell command -v pyboy 2>/dev/null || command -v sameboy 2>/dev/null || command -v mgba-sdl 2>/dev/null || command -v mgba-qt 2>/dev/null || command -v mgba 2>/dev/null || echo "")

.PHONY: all release debug travel-demo run run-debug test test-harness test-scenario test-sentinels validate state roundtrip screenshot screenshots gifs manual verify-walkthrough parity lint lint-travel memmap stack-budget verify-oam verify-vram verify-scroll verify-music verify-endurance vram-check vram-text vram-dialogue gfx manifest palette-check ramp-check tiles tiles-check reload-boss-tiles reload-boss-tiles-check levels-test levels-test-check doctor music music-preview music-size sfx sfx-preview level levels levels-check screens screens-check dialogues dialogues-check shops shops-check journeys journeys-check travel-art travel-art-check gear gear-check gear-selftest spawns-check entities entities-check registry-check editor clean enemy-ranks card-costs economy-check

all: $(TARGET)

release: $(TARGET)

debug: $(TARGET_DEBUG)

travel-demo: $(TARGET_TRAVEL)

# Compile-to-assembly warning pass.  -Wall cannot be part of the normal
# build: sdcc's --use-stdout pipeline corrupts the .asm stream when warnings
# are enabled (they leak into stdout).  Compiling with -S surfaces the same
# warnings without invoking the assembler.
# sfx is a prerequisite: the banked sfx_step.c includes the transcribed
# generated/sfx/sfx_tables.h, which does not exist on a fresh clone
# (generated/ is untracked) -- without it the ABI guard below fails.
lint: gfx tiles sfx $(SRCS)
	@ok=1; \
	for f in $(SRCS); do \
		out=$$($(CC) -S -Wf-Wall $(INCLUDES) -o /dev/null "$$f" 2>&1 || true); \
		if echo "$$out" | grep -q "warning"; then \
			echo "=== $$f ==="; echo "$$out" | grep "warning"; ok=0; \
		fi; \
	done; \
	CC="$(CC)" INCLUDES="$(INCLUDES)" sh tools/check_banked_copies.sh || ok=0; \
	for f in $(SRCS); do \
		if grep -q "#pragma bank" "$$f"; then \
			hits=$$(sed -e 's|//.*$$||' -e 's|/\*.*\*/||g' "$$f" | grep -nE '^[[:space:]]*(di|ei)[[:space:]]*$$|__asm[[:space:]]+(di|ei)[[:space:]]+__endasm|__critical|\<CRITICAL\>|enable_interrupts|disable_interrupts|set_interrupts' | grep -vE '^[0-9]+:[[:space:]]*\*'); \
			if [ -n "$$hits" ]; then \
				echo "$$hits" | sed "s|^|$$f:|"; \
				echo "BANKED-DI-EI: $$f has $$(echo "$$hits" | wc -l) forbidden interrupt op(s) in a banked body (AGENTS.md 52.11.3)"; ok=0; \
			fi; \
		fi; \
	done; \
	for f in $(SRCS); do \
		case " $$f" in \
			*" src/ui/ui.c") continue;; \
			*" src/core/game.c") continue;; \
			*" src/screens/dialogue_screen.c") continue;; \
			*" src/screens/battle_screen.c") continue;; \
		esac; \
		if sed -e 's|//.*$$||' "$$f" | grep -nE "ui_lcd_off[[:space:]]*\(" | grep -vqE '^[0-9]+:[[:space:]]*\*'; then \
			echo "$$f: ui_lcd_off outside the render allowlist (ui.c, game.c, dialogue_screen.c, battle_screen.c)"; \
			echo "LCD-OFF: ui_lcd_off in update context hangs vsync() -- no VBlank while the LCD is off (see the despair-outro hang)"; ok=0; \
		fi; \
	done; \
	if [ "$$ok" = "1" ]; then echo "lint: no warnings"; else exit 1; fi

# Travel-demo lint pass: compile-to-assembly -Wf-Wall, banked-ABI,
# banked-di/ei, and LCD-off checks over TRAVEL_SRCS + -DTRAVEL_DEMO
# branches so travel-demo code never skips lint.
lint-travel: gfx tiles sfx journeys gear travel-art
	@ok=1; \
	for f in $(TRAVEL_SRCS) $(SRC_DIR)/game/events_content.c $(SRC_DIR)/game/slime_trio_spawn_banked.c $(SRC_DIR)/game/content.c $(SRC_DIR)/game/choice_nav_banked.c $(SRC_DIR)/game/scenes_content.c $(SRC_DIR)/game/title_data.c $(SRC_DIR)/battle/battle_undo_content.c $(SRC_DIR)/core/event.c $(SRC_DIR)/core/game.c $(SRC_DIR)/screens/battle_screen.c $(SRC_DIR)/screens/dialogue_screen.c $(SRC_DIR)/screens/item_screen.c $(SRC_DIR)/screens/item_status_banked.c $(SRC_DIR)/screens/overworld_screen.c $(SRC_DIR)/screens/screen.c $(SRC_DIR)/screens/save_load_screen.c $(SRC_DIR)/world/interaction.c; do \
		out=$$($(CC) -S -DTRAVEL_DEMO -Wf-Wall $(INCLUDES) -o /dev/null "$$f" 2>&1 || true); \
		if echo "$$out" | grep -q "warning"; then \
			echo "=== $$f (TRAVEL_DEMO) ==="; echo "$$out" | grep "warning"; ok=0; \
		fi; \
	done; \
	CC="$(CC)" INCLUDES="$(INCLUDES)" CHECK_TRAVEL=1 sh tools/check_banked_copies.sh || ok=0; \
	for f in $(TRAVEL_SRCS); do \
		if grep -q "#pragma bank" "$$f"; then \
			hits=$$(sed -e 's|//.*$$||' -e 's|/\*.*\*/||g' "$$f" | grep -nE '^[[:space:]]*(di|ei)[[:space:]]*$$|__asm[[:space:]]+(di|ei)[[:space:]]+__endasm|__critical|\<CRITICAL\>|enable_interrupts|disable_interrupts|set_interrupts' | grep -vE '^[0-9]+:[[:space:]]*\*'); \
			if [ -n "$$hits" ]; then \
				echo "$$hits" | sed "s|^|$$f:|"; \
				echo "BANKED-DI-EI: $$f has $$(echo "$$hits" | wc -l) forbidden interrupt op(s) in a banked body (AGENTS.md 52.11.3)"; ok=0; \
			fi; \
		fi; \
		if sed -e 's|//.*$$||' "$$f" | grep -nE "ui_lcd_off[[:space:]]*\(" | grep -vqE '^[0-9]+:[[:space:]]*\*'; then \
			echo "$$f: ui_lcd_off outside the render allowlist"; ok=0; \
		fi; \
	done; \
	if [ "$$ok" = "1" ]; then echo "lint-travel: no warnings"; else exit 1; fi

# Regenerate GB tile data headers from PNG assets (docs/graphics.md pipeline).
# Deterministic: rerunning produces byte-identical output.  Requires Pillow,
# which the Nix dev shell provides.
GFX_OUT_DIR = $(SRC_DIR)/gfx

gfx: manifest
	@mkdir -p $(GFX_OUT_DIR)
	# ── Intrepid font ─────────────────────────────────────────────────────
	@python3 tools/png2gb.py assets/intrepid.png --name intrepid_font_tiles \
		--raw -o $(GFX_OUT_DIR)/intrepid_font_tiles.inc
	# ── Forest tileset (assets/forest-tile.png, 16 cols × 5 rows) ────────
	# Shade maps come from generated/tiles/shades/*.json (palette_compiler:
	# exact artist ramps per tile, no luminance guessing). Every rule below
	# takes --shade-map; off-ramp pixels use the nearest shade of the
	# tile's ramp and are listed in generated/tiles/ramp_mismatches.json.
	# Full 80-tile world sheet (g_tileset_forest).  --tile-coords remaps
	# ONE cell: sheet cell (5,4) is the artist's new "water bottom right
	# corner wall", which lands in VRAM slot 63 (TILE_FOREST_63 -- the last
	# water slot, previously an unreferenced plain-floor duplicate).  Sheet
	# order alone would put it at slot 69, which no TileType value can
	# address (8..71 -> slots 0..63, 136..140 -> 64..68).  Keep this list
	# in sync with tools/level_editor/tilesets/forest.json vram_block.
	@python3 tools/png2gb.py assets/forest-tile.png --name rpg_forest_world_tiles \
		--shade-map generated/tiles/shades/forest.json \
		--tile-coords "0,0 1,0 2,0 3,0 4,0 5,0 6,0 7,0 8,0 9,0 10,0 11,0 12,0 13,0 14,0 15,0 0,1 1,1 2,1 3,1 4,1 5,1 6,1 7,1 8,1 9,1 10,1 11,1 12,1 13,1 14,1 15,1 0,2 1,2 2,2 3,2 4,2 5,2 6,2 7,2 8,2 9,2 10,2 11,2 12,2 13,2 14,2 15,2 0,3 1,3 2,3 3,3 4,3 5,3 6,3 7,3 8,3 9,3 10,3 11,3 12,3 13,3 14,3 5,4 0,4 1,4 2,4 3,4 4,4 5,4 6,4 7,4 8,4 9,4 10,4 11,4 12,4 13,4 14,4 15,4" \
		--raw -o $(GFX_OUT_DIR)/rpg_forest_world_tiles.inc
	# ── Battle enemy art (assets/battle_sprites.png, 3 cols × N rows) ────
	# Cell order comes from screens/combat_art/*.json (set order, frame0
	# then frame1 per set); the compiler also emits per-set blob offsets
	# into battle_types.c, so the loader needs no fixed set size.
	# Sheet layout: see tools/compose_battle_sprites.py.
	# The coords subshell must not fail silently: an erroring compiler
	# prints to stderr but captures empty stdout, and png2gb would then
	# generate a sheet-order blob (every OAM sprite wrong art, all
	# tile-id assertions still green).  Fail loudly instead.
	@BATTLE_COORDS=$$(python3 tools/screen_compiler/battle_compile.py --gfx-coords) || { echo "FATAL: battle_compile --gfx-coords failed" >&2; exit 1; }; \
	[ -n "$$BATTLE_COORDS" ] || { echo "FATAL: battle_compile --gfx-coords produced no tiles" >&2; exit 1; }; \
	python3 tools/png2gb.py assets/battle_sprites.png --name battle_enemy_art \
		--shade-map generated/tiles/shades/battle.json --tile-coords "$$BATTLE_COORDS" \
		-o $(GFX_OUT_DIR)/battle_enemy_art.h
	# ── Shared overworld enemy sprites (assets/enemy_sprites.png) ──
	# One transparent-background sprite per enemy type, shared by every
	# world. Cell order comes from screens/enemy_types overworld.cells
	# (sorted enemy-id order); tiles load to OAM at ENEMY_OW_BASE (100).
	# Sheet layout: see tools/compose_enemy_sprites.py.
	# Same fail-loud rule as above (an over-budget blob once shipped a
	# sheet-order enemy_ow_tiles.h that scrambled every OAM sprite).
	@OW_COORDS=$$(python3 tools/screen_compiler/battle_compile.py --ow-coords) || { echo "FATAL: battle_compile --ow-coords failed" >&2; exit 1; }; \
	[ -n "$$OW_COORDS" ] || { echo "FATAL: battle_compile --ow-coords produced no tiles" >&2; exit 1; }; \
	python3 tools/png2gb.py assets/enemy_sprites.png --name enemy_ow_tiles \
		--shade-map generated/tiles/shades/enemy_ow.json --tile-coords "$$OW_COORDS" \
		-o $(GFX_OUT_DIR)/enemy_ow_tiles.h
	# ── Battle HUD OAM pips (AP cost 1-5 + !/? marks, assets/enemy_sprites.png) ──
	# Seven single-cell icons streamed on the first battle tick to fixed OAM
	# ids (AP_1/2 at 96/97 over hero idle, AP_3/4 at 98/99 over hero walk,
	# AP_5 at 122 over blob offset 22, EXCLAIM/QUESTION at 126/127; see
	# AP_TILE_IDS in battle_compile.py --ap-coords).  Cells are
	# enemy_sprites.png coords (compose_enemy_sprites.py TILE_COORDS); the
	# blob budget stays untouched (these ride their own stream, not the
	# enemy blob; overworld entry restores the time-shared art).
	@AP_COORDS=$$(python3 tools/screen_compiler/battle_compile.py --ap-coords) || { echo "FATAL: battle_compile --ap-coords failed" >&2; exit 1; }; \
	[ -n "$$AP_COORDS" ] || { echo "FATAL: battle_compile --ap-coords produced no tiles" >&2; exit 1; }; \
	python3 tools/png2gb.py assets/enemy_sprites.png --name ap_tiles \
		--shade-map generated/tiles/shades/enemy_ow.json --tile-coords "$$AP_COORDS" \
		-o $(GFX_OUT_DIR)/ap_tiles.h
	# ── Battle OAM rider icons (fire/ice/poison, assets/enemy_sprites.png) ──
	# Three single-cell icons streamed on the first battle tick to fixed OAM
	# ids 123-125 (RIDER_TILE_BASE in battle_compile.py --rider-coords),
	# time-sharing blob-tail ids with the last walk cell + idle rows
	# (restored on overworld entry).  Same own-stream pattern as ap_tiles.
	@RIDER_COORDS=$$(python3 tools/screen_compiler/battle_compile.py --rider-coords) || { echo "FATAL: battle_compile --rider-coords failed" >&2; exit 1; }; \
	[ -n "$$RIDER_COORDS" ] || { echo "FATAL: battle_compile --rider-coords produced no tiles" >&2; exit 1; }; \
	python3 tools/png2gb.py assets/enemy_sprites.png --name rider_tiles \
		--shade-map generated/tiles/shades/enemy_ow.json --tile-coords "$$RIDER_COORDS" \
		-o $(GFX_OUT_DIR)/rider_tiles.h
	# ── Wizard walk bob frame (assets/enemy_sprites.png cell npc_wizard_walk) ──
	# Second walk frame (assets/sprites.png cell 9,3, 1px-lower bobbing pose):
	# streamed to OAM tile 95 (WIZARD_WALK_SPRITE_TILE_ID, unused OAM copy of
	# font tile 95; BG tile 95 untouched), leaving the 26-tile enemy_ow_tiles
	# blob contract (OAM 100-125) intact.
	@WIZARD_WALK_COORD=$$(python3 -c 'import sys; sys.path.insert(0, "tools"); from compose_enemy_sprites import TILE_COORDS; x, y = TILE_COORDS["npc_wizard_walk"]; print(f"{x},{y}")') || { echo "FATAL: npc_wizard_walk coord lookup failed" >&2; exit 1; }; \
	python3 tools/png2gb.py assets/enemy_sprites.png --name wizard_walk_tile \
		--shade-map generated/tiles/shades/enemy_ow.json --tile-coords "$$WIZARD_WALK_COORD" \
		-o $(GFX_OUT_DIR)/wizard_walk_tile.h
	# ── Desolate landscape (assets/desolate-tile.png) ──
	# Full world sheet (g_tileset_desolate)
	@python3 tools/png2gb.py assets/desolate-tile.png --name rpg_desolate_world_tiles \
		--shade-map generated/tiles/shades/desolate_landscape.json \
		--raw -o $(GFX_OUT_DIR)/rpg_desolate_world_tiles.inc
	# Player sprite tiles from assets/hero_sprites.png (walk frames 1 & 2,
	# then idle frames 1 & 2 for the standing hero)
	@python3 tools/png2gb.py assets/hero_sprites.png --name hero_desolate_sprite_tile \
		--shade-map generated/tiles/shades/hero_ow.json \
		-o $(GFX_OUT_DIR)/hero_desolate_sprite_tile.h
	# ── Castle tileset (assets/castle-tile.png, 9 cols × 5 rows) ─────────
	# The full 45-tile sheet encodes in scan order, VRAM slot == scan
	# index (see world.h TILE_CASTLE_* and palette_compiler).  Sized by
	# the rule.
	@python3 tools/png2gb.py assets/castle-tile.png --name rpg_castle_tiles \
		--shade-map generated/tiles/shades/castle.json --tile-coords "0,0 1,0 2,0 3,0 4,0 5,0 6,0 7,0 8,0 0,1 1,1 2,1 3,1 4,1 5,1 6,1 7,1 8,1 0,2 1,2 2,2 3,2 4,2 5,2 6,2 7,2 8,2 0,3 1,3 2,3 3,3 4,3 5,3 6,3 7,3 8,3 0,4 1,4 2,4 3,4 4,4 5,4 6,4 7,4 8,4" --raw -o $(GFX_OUT_DIR)/rpg_castle_tiles.inc
	# ── Village tileset (assets/village-tile.png, 16 cols × 3 rows) ────────
	# Full 48-tile world sheet (g_tileset_village). Arranged in SheetIndex
	# order (the tileset JSON's vram_block section numbering = scanning order).
	@python3 tools/png2gb.py assets/village-tile.png --name rpg_village_world_tiles \
		--shade-map generated/tiles/shades/village.json \
		--raw -o $(GFX_OUT_DIR)/rpg_village_world_tiles.inc
	# ── Underground tileset (assets/underground.png, 12 cols × 3 rows) ───
	# Full 36-tile world sheet (g_tileset_underground), scan order like
	# village (VRAM slot == scan index, see world.h TILE_UNDERGROUND_*).
	@python3 tools/png2gb.py assets/underground.png --name rpg_underground_tiles \
		--shade-map generated/tiles/shades/underground.json \
		--raw -o $(GFX_OUT_DIR)/rpg_underground_tiles.inc
	# ── Cryo mini-dungeon tileset (assets/cryos-dungeon.png, 8 cols × 8 rows) ──
	@python3 tools/png2gb.py assets/cryos-dungeon.png --name rpg_cryos_dungeon_tiles \
		--shade-map generated/tiles/shades/cryos_dungeon.json \
		--raw -o $(GFX_OUT_DIR)/rpg_cryos_dungeon_tiles.inc
	# ── Port City tileset (assets/port_city_composed.png, 16 cols × 6 rows) ──
	# 96-tile composed sheet (g_tileset_port_city, bank 13) built from the
	# artist's 16x5 source assets/port_city_tile.png by
	# tools/compose_port_city_sheet.py: base 0..70, 6 new tiles 71..76,
	# ground spares 77..83 (80..83 reserved for UI_TILE_STATUS_* VRAM
	# 208..211), 7 mirrored boat/sail variants 84..90, ground spares 91..95.
	# VRAM slot == scan index; aliases live in world.h and the slot tables
	# in tiles_port_city_b13.c.  Artist palette set (portcity1-7).
	@python3 tools/png2gb.py assets/port_city_composed.png --name rpg_port_city_tiles \
		--shade-map generated/tiles/shades/port_city.json \
		--raw -o $(GFX_OUT_DIR)/rpg_port_city_tiles.inc
	# ── Swamp tileset (assets/swamp-tile.png, 20 cols × 3 rows) ──
	# Full 60-tile world sheet (g_tileset_swamp, bank 13): scan order,
	# VRAM slot == scan index; aliases live in world.h and the slot table
	# in tiles_swamp_b13.c.  Artist palette set (swamp1/swamp2).
	@python3 tools/png2gb.py assets/swamp-tile.png --name rpg_swamp_tiles \
		--shade-map generated/tiles/shades/swamp.json \
		--raw -o $(GFX_OUT_DIR)/rpg_swamp_tiles.inc
	# ── House interior tileset (assets/house-tile.png, 16 cols × 3 rows) ──
	# Full 48-tile world sheet (g_tileset_house, bank 14): scan order,
	# VRAM slot == scan index; aliases live in world.h and the slot tables
	# in tiles_house_b14.c.  Artist palette set (house1/4/8/7/2/12/5).
	@python3 tools/png2gb.py assets/house-tile.png --name rpg_house_tiles \
		--shade-map generated/tiles/shades/house.json \
		--raw -o $(GFX_OUT_DIR)/rpg_house_tiles.inc
	# ── Battle hand-card frame (assets/card_frames.png, 3 cols × 10 rows) ──
	# 9 border/background tiles for the boxed battle-hand cards (TL TM TR /
	# L C R / BL BM BR); loaded to VRAM at UI_TILE_CARD_FRAME_BASE (118).
	@python3 tools/png2gb.py assets/card_frames.png --name card_frame_tiles \
		--shade-map generated/tiles/shades/card_frames.json -o $(GFX_OUT_DIR)/card_frame_tiles.h
	# ── Battle poker-hand name tiles (assets/hand_names.png, 28x1) ──
	# Brown-on-white letter fragments for the row-10 hand names plus the
	# down arrow (dark up-arrow rotated 180 at compose time).  Composed by
	# the manifest prerequisite (compose_hand_names.py); the bank-9 hand
	# body streams the staged word on demand to UI_TILE_HAND_BASE
	# (247-255, the dice window battle never needs).
	@python3 tools/png2gb.py assets/hand_names.png --name hand_name_tiles \
		--shade-map generated/tiles/shades/hands.json -o $(GFX_OUT_DIR)/hand_name_tiles.h
	# ── Chuck-a-luck dice digits (assets/dice.png, 10x1, digit order 0-9) ──
	# The sheet is composed by the manifest prerequisite (compose_dice.py);
	# palette_compiler.py writes the shade map.  Only the encode belongs here.
	# Encoded with the wood ramp (brown on tan); streamed on demand by
	# the bank-8 dice body to UI_TILE_DICE_BASE (246-255).  Reusable
	# battle chrome, not gamble-only.
	@python3 tools/png2gb.py assets/dice.png --name dice_tiles \
		--shade-map generated/tiles/shades/dice.json -o $(GFX_OUT_DIR)/dice_tiles.h
	# ── Menu AP pip BG tiles (assets/ap_pips_bg.png, 5x1, cost order 1-5) ──
	# The sheet is composed by the manifest prerequisite (compose_ap_pips.py);
	# palette_compiler.py writes the shade map (fightspider: menu black-on-
	# white, base slot 6 = UI_COLOR_GOLD, the AP column color). Only the
	# encode belongs here. Encoded with
	# the fightspider ramp (white paper); streamed on demand by the bank-8 menu
	# body to UI_TILE_AP_PIP_BASE (236-240).
	@python3 tools/png2gb.py assets/ap_pips_bg.png --name ap_pip_tiles \
		--shade-map generated/tiles/shades/ap_pips.json -o $(GFX_OUT_DIR)/ap_pip_tiles.h
	# ── Card-menu rider icons (assets/menu_riders.png, 4x1) ──
	# Fire/ice/poison/health menu rider icons: BG tiles stamped over the
	# card's element cell, replacing the recycled sprite OAM art.  The
	# sheet is composed by the manifest prerequisite
	# (compose_menu_icons.py); palette_compiler writes the shade map
	# (per-cell element ramps).  Streamed by the bank-2 menu bodies to
	# UI_TILE_MENU_RIDER_BASE (228-231).
	@python3 tools/png2gb.py assets/menu_riders.png --name menu_rider_tiles \
		--shade-map generated/tiles/shades/menu_riders.json -o $(GFX_OUT_DIR)/menu_rider_tiles.h
	# ── Menu finger cursor (assets/menu_cursor.png, 2x1) ──
	# Cell 0 points right, cell 1 is the same art rotated 90 degrees left
	# (pointing up, the old '^' tab caret).  The title body (bank 9,
	# room to spare) patches the font's '>' and '^' BG glyph bitmaps
	# with them on the first screen of every boot, so every menu
	# cursor draws the finger (bank 5 is full to the brim in release,
	# AGENTS.md 52.18).
	@python3 tools/png2gb.py assets/menu_cursor.png --name menu_cursor_tiles \
		--shade-map generated/tiles/shades/menu_cursor.json -o $(GFX_OUT_DIR)/menu_cursor_tiles.h
	# ── Card-menu material OAM icons (assets/material_tiles.png, 4x1) ──
	# Bronze / iron (+steel) / mythril / wood icon art; each cell encodes
	# with its inventory ramp (obj aliases, no base slot).  Only the encode
	# belongs here.  Streamed on demand by the bank-8 menu body to fixed
	# OAM ids 118-121 (time-share blob offsets 18-21, restored on
	# overworld entry); OBJ slots come from the generated header.
	@python3 tools/png2gb.py assets/material_tiles.png --name material_tiles \
		--shade-map generated/tiles/shades/materials.json -o $(GFX_OUT_DIR)/material_tiles.h
	# ── Menu chrome (assets/menus-tile.png, 16 cols × 4 rows) ──
	# 12 single-cell UI icons (row 0, cols 0-11, CSV order) plus the 4x4
	# hero-status portrait (cols 12-15, rows 0-3, "hero status RC" sheet
	# order, blank transparent corners included) plus the 4 status-bar
	# icons (row 1, cols 0-3: full heart, half heart, AP, arrow)
	# plus the 10 button cells (row 1, cols 4-10: A, B, START 1-3,
	# dpad UD, dpad LR; row 2, cols 0-2: SELECT 1-3).
	# Sliced for the editor
	# by slice_menus_tile.py (public/tiles/menus/, tilesets/menus.json);
	# encoded with the card chrome ramp (fight1: brown ink on white).
	# Streamed with the rider icons (same one-shot flag) to 208-219
	# (singles, CSV order) + the hero slots below.
	# Appended last (header indices 28-31, order-stable for the chrome
	# streamer): the overworld status-bar icons (row 1, cols 0-3: full
	# heart, half heart, AP, arrows).  They time-share VRAM 208-211
	# with the chrome singles -- the bank-11 status body restreams
	# them on every overworld full redraw (see ow_hud).
	@python3 tools/png2gb.py assets/menus-tile.png --name menus_tile_tiles \
		--shade-map generated/tiles/shades/menus_tile.json \
		--tile-coords "0,0 1,0 2,0 3,0 4,0 5,0 6,0 7,0 8,0 9,0 10,0 11,0 12,0 13,0 14,0 15,0 12,1 13,1 14,1 15,1 12,2 13,2 14,2 15,2 12,3 13,3 14,3 15,3 0,1 1,1 2,1 3,1 4,1 5,1 6,1 7,1 8,1 9,1 10,1 0,2 1,2 2,2" -o $(GFX_OUT_DIR)/menus_tile_tiles.h
	@python3 tools/png2gb.py assets/menus-tile.png --name menus_button_tiles \
		--shade-map generated/tiles/shades/menus_tile.json \
		--tile-coords "4,1 5,1 6,1 7,1 8,1 9,1 10,1 0,2 1,2 2,2" -o $(GFX_OUT_DIR)/menus_button_tiles.h
	# ── Chuck-a-luck bank-8 art bundle (kobold + CRAM, codegen) ──
	# Regenerated every build from the live battle sources (never
	# hand-copied): kobold frame0 bytes + fightgoblin OBJ ramp + base
	# BG CRAM slots for the bank-8 gamble entry body.
	@python3 tools/gamble_art_compile.py
	# ── Title logo (assets/title-red.png, 16 cols × 3 rows) ──────────────
	# Full 48-tile logo sheet, loaded into the world BG block (ids 128-175)
	# with CGB palette 1 on the title screen.  The level-editor Title Studio
	# previews the exact same image, so a copy is published under
	# public/tiles/title/ (mirrors the ROM 1:1; the CI drift diff covers it).
	@python3 tools/png2gb.py assets/title-red.png --name title_logo_tiles \
		--shade-map generated/tiles/shades/title.json --raw \
		-o $(GFX_OUT_DIR)/title_logo_tiles.inc
	@mkdir -p tools/level_editor/public/tiles/title
	@cp assets/title-red.png tools/level_editor/public/tiles/title/logo.png
	@echo "Title logo: src/gfx/title_logo_tiles.inc + public/tiles/title/logo.png"
	# ── Travel chrome (assets/travel-tile.png, 20 cols × 5 rows) ────────
	# Ramps come from assets/palette.txt (TRAVEL set) via
	# tools/palette_compiler.py (make manifest): box/labels/signpost
	# travel1, floors travel2, brown markers travel3.
	# Sheet order is row-major = assets/travel-tileset.csv order =
	# TCHROME_* order.
	@python3 tools/png2gb.py assets/travel-tile.png --name travel_chrome_tiles \
		--shade-map generated/tiles/shades/travel_chrome.json --raw \
		-o $(GFX_OUT_DIR)/travel_chrome_tiles.tmp
	# Row-4 cols 4-19 are 16 blank sheet cells the loader never reads
	# (tiles 84-99).  The guard fails loudly if art ever lands there;
	# only the used 84 tiles reach the array.
	@python3 -c 'import re; p="$(GFX_OUT_DIR)/travel_chrome_tiles.tmp"; s=open(p).read(); blocks=re.split(r"/\* tile \d+ \*/", s); assert len(blocks) == 101, len(blocks); vals=[int(x,16) for x in re.findall(r"0x([0-9A-Fa-f]+)", "".join(blocks[85:]))]; assert len(vals) == 256 and all(v == 0 for v in vals), "travel chrome tiles 84-99 must stay blank"; s = s[:s.index("/* tile 84 */")]; s = s.replace("(100 tiles)", "(84 tiles, blanks trimmed)"); open("$(GFX_OUT_DIR)/travel_chrome_tiles.inc","w").write(s)'
	@rm $(GFX_OUT_DIR)/travel_chrome_tiles.tmp
	# Travel selector triangle ("arrow hour time", assets/sprites.png cell 8,3)
	# encoded as shade-3 (travel1 #755930 outlines on white paper) for the
	# voyage-board TO:/BY: rows (slot 0 shared with text).
	@python3 -c 'from PIL import Image; im=Image.open("assets/sprites.png").convert("RGB"); bs=[]; [bs.extend([r, r]) for y in range(8) for r in [sum(((0 if im.getpixel((64+x,24+y))==(241,235,3) else 1)<<(7-x)) for x in range(8))]]; assert any(bs), "arrow hour time blank"; open("$(GFX_OUT_DIR)/travel_arrow_tile.inc","w").write("/* Generated from assets/sprites.png (8,3) arrow hour time (1 tile). */\n    " + ", ".join(f"0x{b:02X}" for b in bs[:8]) + ",\n    " + ", ".join(f"0x{b:02X}" for b in bs[8:]) + "\n")'
	# Travel START button pill (tiles 34-36 of menus_tile_tiles.h, converted
	# to shade-3 for travel1 #755930 dark brown inside the voyage-board box).
	@python3 -c 'import re; s=open("$(GFX_OUT_DIR)/menus_tile_tiles.h").read(); blocks=re.split(r"/\* tile \d+ \*/", s); out=["/* Generated from menus_tile_tiles.h tiles 34-36 (START pill, travel1 shade 3). */"]; [out.append("    " + ", ".join(f"0x{int(h,16):02X}, 0x{int(h,16):02X}" for h in re.findall(r"0x([0-9A-Fa-f]+)", blocks[i+1])[::2]) + ",") for i in (34,35,36)]; open("$(GFX_OUT_DIR)/travel_start_tiles.inc","w").write("\n".join(out) + "\n")'
	# ── Studio splash logo (assets/gallia_belgica_systems.png, 13x5) ──────
	# Fixed global shade map -> one CGB palette [white, red, blue, black]
	# rendered by the bank-11 splash body.  LLM-only content (no editor view).
	@python3 tools/screen_compiler/splash_logo_compile.py \
		-o $(GFX_OUT_DIR)/splash_logo_tiles.h



# Level compiler targets (docs/level-editor.md)
LEVEL ?= forest
level:
	@python3 tools/level_compiler/validate.py levels/$(LEVEL).json
	@python3 tools/level_compiler/compile.py --all --actors-bank 4 -o src/game/scenes_content.c
	@echo "Compiled level: $(LEVEL)"

levels:
	@python3 tools/level_compiler/validate.py levels/*.json
	@python3 tools/level_compiler/compile.py --all --actors-bank 4 -o src/game/scenes_content.c
	@echo "All levels compiled to src/game/scenes_content.c"

# JSON is the source of truth: committed C must equal fresh compile (no
# hand edits to generated files). decompile.py is a recovery/forensics
# tool, not a gate (see docs/level-editor.md Phase 15).
levels-check:
	@python3 tools/level_compiler/validate.py levels/*.json
	@python3 tools/level_compiler/compile.py --all --actors-bank 4 -o src/game/scenes_content.c --check

src/game/scenes_content.c src/game/actors_content.c src/game/scenes_terrain_b6.c src/game/scenes_terrain_b9.c src/game/scenes_terrain_b11.c src/game/scenes_terrain_b12.c src/game/scenes_terrain_b8.c src/game/scenes_terrain_b15.c src/world/scene_ids_generated.h &: $(wildcard levels/*.json)
	@python3 tools/level_compiler/compile.py --all --actors-bank 4 -o src/game/scenes_content.c
# ^ Also (re)generates src/world/scene_ids_generated.h (MAP_*/SCENE_* values
# from levels/registry.json) as a side effect; the wildcard above includes
# registry.json so id assignments trigger a rebuild.  --check verifies it too.

# Frozen harness-test fixtures (tools/scenarios/fixtures/levels/): the
# debug (harness) ROM links ONLY these, so real content edits can never
# break the scenario suite.  Scenes compile with --bank 4
# (GAME_TEST_CONTENT_BANK) and actors with --actors-bank 9
# (GAME_TEST_ACTOR_BANK): debug bank 4 is full, while the loader body
# must share its tables' bank, so the actor tables (but not the chest
# resolver, which stays in the bank-4 scenes file via --chest-in-scenes
# for the sprite body's same-bank call) live in pristine bank 9.
# Committed C must equal fresh compile (no hand edits, same convention
# as the real content).
LEVELS_TEST_DIR = tools/scenarios/fixtures/levels

levels-test:
	@python3 tools/level_compiler/validate.py $(LEVELS_TEST_DIR)/*.json
	@python3 tools/level_compiler/compile.py $(LEVELS_TEST_DIR)/*.json --bank 4 --actors-bank 9 --chest-in-scenes \
		-o src/game/scenes_content_test.c --actors-output src/game/actors_content_test.c
	@echo "All test fixture levels compiled to src/game/scenes_content_test.c"

levels-test-check:
	@python3 tools/level_compiler/validate.py $(LEVELS_TEST_DIR)/*.json
	@python3 tools/level_compiler/compile.py $(LEVELS_TEST_DIR)/*.json --bank 4 --actors-bank 9 --chest-in-scenes \
		-o src/game/scenes_content_test.c --actors-output src/game/actors_content_test.c --check

src/game/scenes_content_test.c src/game/actors_content_test.c &: $(wildcard $(LEVELS_TEST_DIR)/*.json)
	@python3 tools/level_compiler/compile.py $(LEVELS_TEST_DIR)/*.json --bank 4 --actors-bank 9 --chest-in-scenes \
		-o src/game/scenes_content_test.c --actors-output src/game/actors_content_test.c

# Screen content compiler (docs/level-editor.md Phase 17): screens/*.json is
# the source of truth for title + battle mockup data, just as levels/*.json
# is for scenes.  Committed C must equal fresh compile (no hand edits).
screens:
	@python3 tools/screen_compiler/title_compile.py -o src/game/title_data.c screens/title.json
	@python3 tools/screen_compiler/battle_compile.py --all -o src/game/
	@python3 tools/screen_compiler/tutorial_compile.py --all -o src/screens/
	@python3 tools/screen_compiler/intro_compile.py --all -o src/screens/
	@echo "All screens compiled to src/game/{title_data,battle_screens,battle_types,enemy_ow_count,battle_obj_tables,battle_glow_content,card_skin,rider_tiles_generated}.c/h + src/screens/tutorial_*_generated.h + src/screens/intro_*_generated.h"

screens-check:
	@python3 tools/screen_compiler/title_compile.py --check
	@python3 tools/screen_compiler/battle_compile.py --all --check
	@python3 tools/screen_compiler/tutorial_compile.py --all --check
	@python3 tools/screen_compiler/intro_compile.py --all --check

# Dialogue content: screens/dialogue/*.json is the source of truth for the
# NPC dialogue table (ids assign by sorted filename) and
# screens/tutorial.json for the title-menu slides.  Text is authored in
# the editor; flags/events/scenarios stay LLM-authored.
dialogues:
	@python3 tools/screen_compiler/dialogue_compile.py --all -o src/game/
	@echo "All dialogue compiled to src/game/{dialogue_content.c,dialogue_ids_generated.h}"

dialogues-check:
	@python3 tools/screen_compiler/dialogue_compile.py --all -o src/game/ --check
	@python3 tools/level_compiler/validate.py --dialogue-refs

# Shop content: screens/shops/<id>.json is the source of truth for
# g_shops[] (id = filename stem; items are CARD_* symbols).  Referenced by
# each actor's `shop` property.  The editor's Shop view edits the same JSON.
shops:
	@python3 tools/screen_compiler/shops_compile.py --all -o src/game/shops_content.c
	@echo "All shops compiled to src/game/shops_content.c"

shops-check:
	@python3 tools/screen_compiler/shops_compile.py --all --check
	@python3 tools/level_compiler/validate.py --shop-refs

# Journey content: journeys/routes/*.json + journeys/events/*.json is the
# source of truth for the travel-demo ROM's road events (route table +
# event table in ROM bank 9).  Main ROMs never build it (TRAVEL_SRCS).
journeys:
	@python3 tools/screen_compiler/journey_compile.py --all -o src/game/travel_content.c
	@echo "All journeys compiled to src/game/travel_content.c"

journeys-check:
	@python3 tools/screen_compiler/journey_compile.py --all --check

journeys-selftest:
	@python3 tools/screen_compiler/journey_compile.py --self-test

# Travel strip art: assets/travels/<biome>.json (one layout per biome,
# see assets/travels/README.md) is the source of truth for the journey
# backdrop tiles.  The compiler resolves the named tileset tiles per
# route's origin_biome/destination_biome and emits a per-route strip
# table.  Main ROMs never build it (TRAVEL_SRCS).
travel-art:
	@python3 tools/screen_compiler/travel_art_compile.py --all -o src/game/travel_art_content.c
	@echo "All travel art compiled to src/game/travel_art_content.c"

travel-art-check:
	@python3 tools/screen_compiler/travel_art_compile.py --all --check

# Travel gear: gear/*.json is the source of truth for travel gear
# tuning (tiers, prices, wear, per-tier effect params).  The compiler
# emits per-bank tables (bank 8 shop + bank 11 logic read their own
# copy; banks cannot share ROM data).  Main ROMs never include the
# tables (TRAVEL_SRCS only).
gear:
	@python3 tools/screen_compiler/gear_compile.py --all -o src/game/
	@echo "All gear compiled to src/game/gear_*_generated.h"

gear-check:
	@python3 tools/screen_compiler/gear_compile.py --all --check

gear-selftest:
	@python3 tools/screen_compiler/gear_compile.py --self-test

# File-timestamp rule for gear tables so the three banked readers only
# recompile when gear JSONs or the compiler change.
src/game/gear_tiers_generated.h src/game/gear_shop_generated.h src/game/gear_logic_generated.h src/game/gear_names_generated.h &: gear/boots.json gear/umbrella.json gear/lantern.json tools/screen_compiler/gear_compile.py
	@python3 tools/screen_compiler/gear_compile.py --all -o src/game/

# Spawn actions: EVENT_ACTION_SPAWN_* rows in src/game/events_content.c
# carry compiled bytes (e.g. the slime ow_type); validate.py resolves
# the live values and fails loudly on drift (never hand-synced).
spawns-check:
	@python3 tools/level_compiler/validate.py --spawn-refs

# Entity types: screens/enemy_types/*.json + screens/entity_types/*.json are
# the single source of truth for the ENTITY_ID_* game range.  Adding a type
# in the editor regenerates src/game/entity_ids_generated.h with no C edit.
entities:
	@python3 tools/screen_compiler/entity_compile.py --all -o src/game/entity_ids_generated.h
	@echo "All entity types compiled to src/game/entity_ids_generated.h"

entities-check:
	@python3 tools/screen_compiler/entity_compile.py --all --check

# Registry invariants (levels/registry.json contract): versioning,
# append-only ids, never-reuse of retired ids, registry/file agreement.
# Locks the contract the editor's save/rename/delete operations satisfy.
registry-check:
	@python3 tools/test_registry.py

src/screens/tutorial_text_generated.h src/screens/tutorial_count_generated.h &: screens/tutorial.json
	@python3 tools/screen_compiler/tutorial_compile.py --all -o src/screens/

src/screens/intro_text_generated.h src/screens/intro_count_generated.h &: screens/intro.json
	@python3 tools/screen_compiler/intro_compile.py --all -o src/screens/

src/game/dialogue_content.c src/game/dialogue_ids_generated.h &: $(wildcard screens/dialogue/*.json)
	@python3 tools/screen_compiler/dialogue_compile.py --all -o src/game/

src/game/shops_content.c: $(wildcard screens/shops/*.json) tools/screen_compiler/shops_compile.py
	@python3 tools/screen_compiler/shops_compile.py --all -o src/game/shops_content.c

src/game/entity_ids_generated.h: $(wildcard screens/enemy_types/*.json) $(wildcard screens/entity_types/*.json) tools/screen_compiler/entity_compile.py tools/screen_compiler/entity_ids.py
	@python3 tools/screen_compiler/entity_compile.py --all -o src/game/entity_ids_generated.h

src/game/title_data.c: screens/title.json
	@python3 tools/screen_compiler/title_compile.py -o src/game/title_data.c screens/title.json

src/game/battle_screens.c src/game/battle_types.c src/game/enemy_ow_count.c src/game/card_skin.c src/game/battle_glow_content.c src/game/battle_obj_tables.c src/game/loot_rank_content.c: $(wildcard screens/battle/*.json) $(wildcard screens/combat_art/*.json) $(wildcard screens/enemy_types/*.json) screens/cards_skin.json
	@python3 tools/screen_compiler/battle_compile.py --all -o src/game/

# Extract tile images from source PNGs for the web editor (import_tileset.py)
extract-tiles:
	@python3 tools/level_editor/import_tileset.py \
		--sheet assets/forest-tile.png --csv assets/forest-tileset-description.csv \
		--tileset-id forest --label "Whispering Forest" \
		--gb-tileset-kind WORLD_TILESET_FOREST \
		--output-dir tools/level_editor/public/tiles/forest \
		--output-json tools/level_editor/tilesets/forest.json
	@python3 tools/level_editor/import_tileset.py \
		--sheet assets/desolate-tile.png --csv assets/desolate-description.csv \
		--tileset-id desolate_landscape --label "Desolate Landscape" \
		--gb-tileset-kind WORLD_TILESET_DESOLATE \
		--output-dir tools/level_editor/public/tiles/desolate_landscape \
		--output-json tools/level_editor/tilesets/desolate_landscape.json
	@python3 tools/level_editor/import_tileset.py \
		--sheet assets/castle-tile.png --csv assets/castle-tileset-description.csv \
		--tileset-id castle --label "Castle & Bastion" \
		--gb-tileset-kind WORLD_TILESET_CASTLE \
		--output-dir tools/level_editor/public/tiles/castle \
		--output-json tools/level_editor/tilesets/castle.json
	@python3 tools/level_editor/import_tileset.py \
		--sheet assets/village-tile.png --csv assets/village-tileset-description.csv \
		--tileset-id village --label "Oakhaven Village" \
		--gb-tileset-kind WORLD_TILESET_VILLAGE \
		--output-dir tools/level_editor/public/tiles/village \
		--output-json tools/level_editor/tilesets/village.json
	@python3 tools/level_editor/import_tileset.py \
		--sheet assets/port_city_tile.png --csv assets/port-city-tileset-description.csv \
		--tileset-id port_city --label "Port City" \
		--gb-tileset-kind WORLD_TILESET_PORT_CITY \
		--output-dir tools/level_editor/public/tiles/port_city \
		--output-json tools/level_editor/tilesets/port_city.json
	@python3 tools/level_editor/import_tileset.py \
		--sheet assets/swamp-tile.png --csv assets/swamp-tileset-description.csv \
		--tileset-id swamp --label "Swamp" \
		--gb-tileset-kind WORLD_TILESET_SWAMP \
		--output-dir tools/level_editor/public/tiles/swamp \
		--output-json tools/level_editor/tilesets/swamp.json
	@python3 tools/level_editor/import_tileset.py \
		--sheet assets/house-tile.png --csv assets/house-tileset-description.csv \
		--tileset-id house --label "House" \
		--gb-tileset-kind WORLD_TILESET_HOUSE \
		--output-dir tools/level_editor/public/tiles/house \
		--output-json tools/level_editor/tilesets/house.json
# NOTE: extract-tiles output is the RAW import (flat defs, slug constants).
# The committed port_city.json and swamp.json are curated on top of it
# (numeric positional TILE_PORT_CITY_<slot> / TILE_SWAMP_<slot> constants,
# vram_block, exit marking, palette tags, comma glyphs) -- see
# tools/level_editor/merge_tileset.py.  Re-running this stanza overwrites
# that curation; re-apply it or use merge instead.
# NOTE: no actors stanza: assets/actor-sprites.png was removed (commit
# "removed unneeded actors"); the actors tileset is curated-source now and
# its boss cells reload from assets/sprites.png via reload-boss-tiles below.

# Deterministic Boss-tile reload: source sheets + CSVs -> curated editor
# PNGs + color swatches (tools/level_editor/reload_boss_tiles.py). Reruns
# are byte-identical; --check fails loudly on drift (no hand edits to the
# reloaded PNGs). Covers all 12 combat Boss cells (9 live + 3 glow-eyes
# editor-only) and all 8 OW Boss cells (actors tileset) + 4 enemies aliases
# (boss_ow_*, the slime-lord OW sprite).
reload-boss-tiles:
	@python3 tools/level_editor/reload_boss_tiles.py

reload-boss-tiles-check:
	@python3 tools/level_editor/reload_boss_tiles.py --check

# NOTE: extract-tiles is intentionally NOT a dependency here.
# The tileset JSON files (tools/level_editor/tilesets/*.json) are the sole
# source of truth for tile definitions, vram_block layouts, and gb_constant
# values.  Run 'make extract-tiles' once manually when importing a new PNG
# sheet, then commit the resulting JSON.  Re-running it on every editor
# launch would overwrite hand-crafted fields (gb_constant, vram_block).
editor:
	@echo "Starting Game Boy RPG Level Editor..."
	@cd tools/level_editor && npm install --no-audit --no-fund && npm run dev

# Tileset manifest check: vram_block composition, exit marking, sheet bounds.
tiles-check:
	@python3 tools/level_editor/validate_tilesets.py tools/level_editor/tilesets/*.json

# Palette manifest generation: curated PNGs -> composed sheets ->
# generated/tiles/*.json + shades + C palette includes + mismatch report.
# Ramps always win (every tile gets an existing artist ramp); wrongness is
# reported in generated/tiles/ramp_mismatches.json, never a build failure.
# See tools/palette_compiler.py.
manifest: assets/port_city_tile.png tools/level_editor/tilesets/forest.json tools/level_editor/tilesets/castle.json tools/level_editor/tilesets/desolate_landscape.json tools/level_editor/tilesets/village.json tools/level_editor/tilesets/underground.json tools/level_editor/tilesets/cryos_dungeon.json tools/level_editor/tilesets/port_city.json tools/level_editor/tilesets/swamp.json tools/level_editor/tilesets/house.json tools/palette_parse.py tools/palette_compiler.py tools/palette_slots.json assets/palette.txt screens/combat_art/*.json screens/enemy_types/*.json screens/hero.json screens/cards_skin.json screens/battle_hud.json levels/*.json tools/scenarios/fixtures/levels/*.json | $(GENERATED_TILES_DIR)
	@python3 tools/compose_battle_sprites.py
	@python3 tools/compose_enemy_sprites.py
	@python3 tools/compose_hero_sprites.py
	@python3 tools/compose_card_frames.py
	@python3 tools/compose_hand_names.py
	@python3 tools/compose_dice.py
	@python3 tools/compose_ap_pips.py
	@python3 tools/compose_menu_icons.py
	@python3 tools/compose_material_tiles.py
	@python3 tools/compose_port_city_sheet.py
	@python3 tools/palette_compiler.py
	@python3 tools/verify_palette_manifest.py

# Mismatch report: tiles whose pixels don't exactly fit their ramp.
# Always exits green (ramps win); the JSON is the artist todo list. Also
# prints the advisory ramp-tag validity findings (unknown / wrong-set tags;
# see tools/verify_ramp_tags.py) -- advisory only, never fails.
palette-check: manifest
	@python3 -c "import json; m=json.load(open('generated/tiles/ramp_mismatches.json')); print('palette-check: %d reported tiles (see generated/tiles/ramp_mismatches.json)' % len(m)); [print('  %-14s %-7s declared=%-12s used=%-12s off=%s' % (r['sheet'], str(r['tile']), r['declared'], r['used_ramp'], ','.join(r['off_colors']))) for r in m]"
	@python3 tools/verify_ramp_tags.py

# Ramp-tag strict gate: every VRAM-block world tile carries an explicit
# palette tag, the committed palette_ramps.json export (+ public copy) is
# fresh, and every current mismatch is allowlisted (no new silent
# fallbacks). Fails loudly; wired into CI. Deliberately NOT a manifest
# prerequisite: it must check the committed tree as-is (regenerating first
# would make the freshness check vacuous). Requires a prior `make manifest`
# for generated/tiles/ramp_mismatches.json.
ramp-check:
	@python3 tools/verify_ramp_tags.py --strict

# Tile-trait generation: manifests -> generated/tiles/tile_traits.h
# (walk/glyph ranges + exit indices consumed by world.c, patrol_banked.c,
# ui.c). Deterministic: rerunning reproduces the header byte-identically.
GENERATED_TILES_DIR = generated/tiles
GENERATED_TILE_WALK = $(GENERATED_TILES_DIR)/tile_walk.h
GENERATED_TILE_GLYPH = $(GENERATED_TILES_DIR)/tile_glyph.h
GENERATED_TILE_PALETTE = $(GENERATED_TILES_DIR)/tile_palette.h
GENERATED_TILE_ANIM = $(GENERATED_TILES_DIR)/anim_pairs.h
tiles: manifest $(GENERATED_TILE_WALK) $(GENERATED_TILE_GLYPH) $(GENERATED_TILE_PALETTE) $(GENERATED_TILE_ANIM)

$(GENERATED_TILE_WALK) $(GENERATED_TILE_GLYPH) $(GENERATED_TILE_PALETTE) $(GENERATED_TILE_ANIM): manifest tools/level_editor/tilesets/desolate_landscape.json tools/level_editor/tilesets/forest.json tools/level_editor/tilesets/castle.json tools/level_editor/tilesets/village.json tools/level_editor/tilesets/underground.json tools/level_editor/tilesets/port_city.json tools/level_editor/tilesets/swamp.json tools/level_editor/tilesets/house.json tools/level_compiler/generate_tiles.py | $(GENERATED_TILES_DIR)
	python3 tools/level_compiler/generate_tiles.py --out "$(GENERATED_TILES_DIR)"

$(GENERATED_TILES_DIR):
	mkdir -p $(GENERATED_TILES_DIR)

# Consumers rebuild when the generated headers change (they are untracked).
# obj_map_overrides.inc is read by tiles_content.c (per-map OBJ slot
# overrides); tile_palette.h already forces that object every run, so this
# documents the true edge for a future non-phony manifest (review 3.3).
$(BUILD_DIR)/game/tiles_content.o $(BUILD_DIR)/debug/game/tiles_content.o: $(GENERATED_TILES_DIR)/obj_map_overrides.inc
$(BUILD_DIR)/world/world.o $(BUILD_DIR)/world/patrol_banked.o $(BUILD_DIR)/world/edge_banked.o $(BUILD_DIR)/debug/world/world.o $(BUILD_DIR)/debug/world/patrol_banked.o $(BUILD_DIR)/debug/world/edge_banked.o: $(GENERATED_TILE_WALK)
$(BUILD_DIR)/ui/ui.o $(BUILD_DIR)/debug/ui/ui.o: $(GENERATED_TILE_GLYPH)
$(BUILD_DIR)/game/tiles_content.o $(BUILD_DIR)/debug/game/tiles_content.o: $(GENERATED_TILE_PALETTE)
$(BUILD_DIR)/ui/ui_world_sprite_banked.o $(BUILD_DIR)/debug/ui/ui_world_sprite_banked.o: $(GENERATED_TILE_ANIM)
$(BUILD_DIR)/ui/anim_swap_banked.o $(BUILD_DIR)/debug/ui/anim_swap_banked.o: $(GENERATED_TILE_ANIM)

# Header-dependency safety net (AGENTS.md 52.2): the compile rules track
# only .c -> .o mtimes, so an object compiled against an older struct
# layout links SILENTLY against rebuilt neighbors -- field offsets shift,
# gameplay reads garbage (wrong HP/positions/hangs), and the symptom looks
# like a mysterious regression instead of a build bug.  Over-rebuild every
# object when ANY project header or gfx asset changes; the parallel build
# makes the full pass cheap (~10s).
PROJECT_HEADERS = $(wildcard $(SRC_DIR)/*.h $(SRC_DIR)/*/*.h) \
	$(wildcard $(GFX_OUT_DIR)/*.h $(GFX_OUT_DIR)/*.inc)
# NOTE: generated/tiles/tile_{walk,glyph,palette}.h are deliberately NOT
# here -- their rule depends on the phony `manifest`, so they remake (new
# mtime) on every make run and would force a full rebuild every time.
# Their consumers are wired explicitly above.
$(OBJS) $(OBJS_DEBUG) $(OBJS_TRAVEL): $(PROJECT_HEADERS)

# Toolchain self-check: every required native binary must not only resolve
# but EXECUTE (a broken file shadowing the real one fails at exec time with
# a cryptic OSError deep inside a build rule). Order-only prerequisite of
# the music/SFX conversion rules, so a broken toolchain fails here first
# with the fix command instead of mid-build.
doctor:
	@python3 tools/doctor.py

$(BUILD_DIR):
	mkdir -p $(BUILD_DIR)

# NOTE: deliberately NO global --max-allocs-per-node override.  SDCC 4.4.1
# (sm83) has a pointer-cache miscompile family across branch joins; the
# per-function volatile guards (battle_update vb, battle_screen vg,
# const-volatile Battle* render params, patrol_banked byte-pointer reads)
# are the fix -- verified by clean-tree A/B (commit history Aug 2026).
# Empirically, BOTH a lowered budget (12000) AND making the g_bk_* banked
# staging globals volatile change codegen in ways that break patrol stepping
# under otherwise-identical sources; default flags with the local guards is
# the only validated configuration.  If you touch optimization flags, run
# patrol_slime_cross / patrol_enemy_bumps_player / battle_multi_enemy_cycle_kill
# plus the full harness before trusting the build.

$(BUILD_DIR)/%.o: $(SRC_DIR)/%.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c $(INCLUDES) -o $@ $<

# File-timestamp rule for journey tables so travel_content.o only
# recompiles when journey JSONs change (not on every make invocation).
src/game/travel_content.c src/game/travel_routes_generated.h src/game/travel_layout.json &: $(wildcard journeys/routes/*.json) $(wildcard journeys/events/*.json) tools/screen_compiler/journey_compile.py
	@python3 tools/screen_compiler/journey_compile.py --all -o src/game/travel_content.c

# File-timestamp rule for travel strip art so travel_art_content.o only
# recompiles when routes, biome layouts or the compiler change.
src/game/travel_art_content.c &: $(wildcard journeys/routes/*.json) $(wildcard assets/travels/*.json) $(wildcard $(GFX_OUT_DIR)/rpg_*_world_tiles.inc) $(GFX_OUT_DIR)/rpg_swamp_tiles.inc $(wildcard $(GENERATED_TILES_DIR)/*.json) tools/screen_compiler/travel_art_compile.py
	@python3 tools/screen_compiler/travel_art_compile.py --all -o src/game/travel_art_content.c

$(BUILD_DIR)/travel/game/travel_content.o: src/game/travel_content.c src/game/travel_routes_generated.h src/game/travel_bank14_logic.inc
$(BUILD_DIR)/travel/game/events_content.o: src/game/travel_routes_generated.h
$(BUILD_DIR)/travel/game/travel_supply_banked.o: src/game/gear_shop_generated.h src/game/gear_tiers_generated.h src/game/travel_paint_b16.h
$(BUILD_DIR)/travel/game/travel_paint_banked.o: src/game/travel_paint_b16.h $(GFX_OUT_DIR)/travel_chrome_tiles.inc $(GFX_OUT_DIR)/travel_arrow_tile.inc $(GFX_OUT_DIR)/travel_start_tiles.inc
$(BUILD_DIR)/travel/game/travel_logic_banked.o: src/game/gear_logic_generated.h src/game/gear_shop_generated.h src/game/gear_tiers_generated.h
$(BUILD_DIR)/travel/game/travel_gear_status_banked.o: src/game/gear_names_generated.h src/game/gear_tiers_generated.h
$(BUILD_DIR)/travel/%.o: $(SRC_DIR)/%.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DTRAVEL_DEMO $(INCLUDES) -o $@ $<

build/travel/world/world.o: src/world/world.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DTRAVEL_DEMO -Wf--max-allocs-per-node500 $(INCLUDES) -o $@ $<

build/travel/world/patrol_banked.o: src/world/patrol_banked.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DTRAVEL_DEMO -Wf--max-allocs-per-node500 $(INCLUDES) -o $@ $<

build/travel/world/actor_load_banked.o: src/world/actor_load_banked.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DTRAVEL_DEMO -Wf--max-allocs-per-node500 $(INCLUDES) -o $@ $<

# Ensure UI modules rebuild when generated sprite headers change
$(BUILD_DIR)/ui/ui_world_sprite_banked.o $(BUILD_DIR)/debug/ui/ui_world_sprite_banked.o $(BUILD_DIR)/travel/ui/ui_world_sprite_banked.o: $(GFX_OUT_DIR)/enemy_ow_tiles.h
$(BUILD_DIR)/ui/ui.o $(BUILD_DIR)/debug/ui/ui.o $(BUILD_DIR)/travel/ui/ui.o: $(GFX_OUT_DIR)/hero_desolate_sprite_tile.h
$(BUILD_DIR)/game/marks_banked.o $(BUILD_DIR)/debug/game/marks_banked.o $(BUILD_DIR)/travel/game/marks_banked.o: $(GFX_OUT_DIR)/rider_tiles.h $(GFX_OUT_DIR)/ap_tiles.h $(GFX_OUT_DIR)/wizard_walk_tile.h
$(BUILD_DIR)/screens/menu_chrome_banked.o $(BUILD_DIR)/debug/screens/menu_chrome_banked.o $(BUILD_DIR)/travel/screens/menu_chrome_banked.o: $(GFX_OUT_DIR)/menus_tile_tiles.h
$(BUILD_DIR)/game/gamble_content.o $(BUILD_DIR)/debug/game/gamble_content.o $(BUILD_DIR)/travel/game/gamble_content.o: $(GFX_OUT_DIR)/menus_button_tiles.h

# Per-file alloc caps (see docs/roadmap.md post-mortem): the bank-3 patrol
# path needs a hard-capped budget in these units to keep its commit-path
# stores intact under SDCC 4.4.1; battle/UI keep their volatile guards with
# default flags (caps there re-expose the transition-render HP corruption).
build/debug/world/world.o: src/world/world.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DDEBUG_BUILD -Wf--max-allocs-per-node500 $(INCLUDES) -o $@ $<

build/debug/world/patrol_banked.o: src/world/patrol_banked.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DDEBUG_BUILD -Wf--max-allocs-per-node500 $(INCLUDES) -o $@ $<

build/world/world.o: src/world/world.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -Wf--max-allocs-per-node500 $(INCLUDES) -o $@ $<

build/world/patrol_banked.o: src/world/patrol_banked.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -Wf--max-allocs-per-node500 $(INCLUDES) -o $@ $<

$(BUILD_DIR)/debug/%.o: $(SRC_DIR)/%.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DDEBUG_BUILD $(INCLUDES) -o $@ $<

# -DTEST_LEVELS reaches ONLY the files that consume it (engine content
# selection + the content-reading banked bodies, which move to bank 4 in
# the test build).  Compiling it into every debug object shifts every
# banked body's layout; SDCC miscompiles are layout-sensitive
# (AGENTS.md 52.19) and the full-flag variant broke the patrol
# sentinels.  Explicit rules win over the generic pattern above (same
# mechanism as the 52.20 alloc-cap rules).
build/debug/world/scene.o: src/world/scene.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DDEBUG_BUILD -DTEST_LEVELS $(INCLUDES) -o $@ $<

build/debug/game/actors.o: src/game/actors.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DDEBUG_BUILD -DTEST_LEVELS $(INCLUDES) -o $@ $<

build/debug/world/scene_load.o: src/world/scene_load.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DDEBUG_BUILD -DTEST_LEVELS $(INCLUDES) -o $@ $<

build/debug/world/actor_load_banked.o: src/world/actor_load_banked.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DDEBUG_BUILD -DTEST_LEVELS -Wf--max-allocs-per-node500 $(INCLUDES) -o $@ $<

# Alloc cap (52.19): the MAX_STATIC_ACTORS growth re-exposed a latent
# pointer-cache miscompile when this unit compiled at default flags
# (hostile spawns silently skipped at cap >= 10).  Keep in sync with the
# release rule below.
build/world/actor_load_banked.o: src/world/actor_load_banked.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -Wf--max-allocs-per-node500 $(INCLUDES) -o $@ $<

build/debug/world/actor.o: src/world/actor.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DDEBUG_BUILD -DTEST_LEVELS $(INCLUDES) -o $@ $<

build/debug/game/content.o: src/game/content.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DDEBUG_BUILD -DTEST_LEVELS $(INCLUDES) -o $@ $<

# Carl's leave-the-field offer scans the TEST_FIELD fixture under the
# harness (MAP_TEST_FIELD only exists in fixture scenes): same explicit
# -DTEST_LEVELS routing as the content readers above (AGENTS.md 42.1).
# Verify the three sentinels after touching this (layout-sensitive
# codegen, AGENTS.md 52.19).
build/debug/game/carl_offer_banked.o: src/game/carl_offer_banked.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DDEBUG_BUILD -DTEST_LEVELS $(INCLUDES) -o $@ $<

music: $(MUSIC_SRCS) sfx

# Tracker SFX -> synth step tables (Path C transcription). Deterministic:
# rerunning reproduces generated/sfx/sfx_tables.c byte-identically.
sfx: $(SFX_TABLES)

$(SFX_TABLES) &: $(SFX_ALL_UGE) $(SFX_REGISTRY) tools/transcribe_sfx.py | $(GENERATED_SFX_DIR) doctor
	python3 tools/transcribe_sfx.py --out $(GENERATED_SFX_DIR)/sfx_tables.c

$(GENERATED_SFX_DIR):
	mkdir -p $(GENERATED_SFX_DIR)

SFX_OBJS = $(patsubst $(GENERATED_SFX_DIR)/%.c,$(BUILD_DIR)/sfx/%.o,$(SFX_TABLES))
SFX_OBJS_DEBUG = $(patsubst $(GENERATED_SFX_DIR)/%.c,$(BUILD_DIR)/debug/sfx/%.o,$(SFX_TABLES))

$(BUILD_DIR)/sfx/%.o: $(GENERATED_SFX_DIR)/%.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c $(INCLUDES) -o $@ $<

$(BUILD_DIR)/debug/sfx/%.o: $(GENERATED_SFX_DIR)/%.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DDEBUG_BUILD $(INCLUDES) -o $@ $<

# audio.c + sfx_step.c include generated/sfx/sfx_tables.h (side product of
# one transcriber run). Order the tables first: on a fresh clone
# generated/ is absent and parallel make otherwise compiles these objects
# before the header exists (fatal error: sfx_tables.h: No such file or
# directory). Normal prerequisites (not order-only) so regenerated tables
# also rebuild their consumers.
$(BUILD_DIR)/audio/audio.o $(BUILD_DIR)/audio/sfx_step.o \
$(BUILD_DIR)/debug/audio/audio.o $(BUILD_DIR)/debug/audio/sfx_step.o: $(SFX_TABLES)

# Battle BGM (bank 7: bank 6 — driver + six songs — is full, and the
# re-scored Battle BGM overflowed it. Bank 9 was next in line but is
# itself nearly full (loot/terrain bodies + driver + casino), while
# bank 7 has room; the song uses the second driver copy. See
# music_play_banked MUSIC_BATTLE.)
$(GENERATED_MUSIC_DIR)/battle.c: assets/music/Battle\ BGM.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 7 song_battle "$@"

$(GENERATED_MUSIC_DIR)/desolate_landscape.c: assets/music/desolate_landscape.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 6 song_desolate_landscape "$@"

$(GENERATED_MUSIC_DIR)/forest.c: assets/music/Forest.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 6 song_forest "$@"

$(GENERATED_MUSIC_DIR)/boss_fight.c: assets/music/Boss\ fight.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 6 song_boss_fight "$@"

$(GENERATED_MUSIC_DIR)/village.c: assets/music/Village.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 6 song_village "$@"

$(GENERATED_MUSIC_DIR)/castle.c: assets/music/castle.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 6 song_castle "$@"

# Mimic battle theme.  Bank 6 (driver + six songs) is full, so the song
# lives in bank 7 alongside a second driver copy (see hUGEDriver_b7
# rules).  huge_music.c switches to the song's bank around hUGE calls.
$(GENERATED_MUSIC_DIR)/mimic.c: assets/music/Mimic.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 7 song_mimic "$@"

# Mimic battle intro (short sting, ~0.9 s).  Played once on mimic combat entry,
# then audio_update() swaps in the looping song_mimic above (the ROM driver
# loops whole songs, so intro and loop must be separate songs).  Bank 7
# like the loop; both use the _b7 driver copy.
$(GENERATED_MUSIC_DIR)/mimic_intro.c: assets/music/Mimic_intro.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 7 song_mimic_intro "$@"

# Title theme.  Replaces the old hardcoded chiptune title table now that
# the legacy music engine is gone (docs/uge.md Phase 6).
$(GENERATED_MUSIC_DIR)/title.c: assets/music/title\ short.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 6 song_title "$@"

# Battle-victory jingle (one-shot source).  Replaces the old hardcoded
# 4-note victory table.  Bank 6 is nearly full, so it plays from bank 7.
$(GENERATED_MUSIC_DIR)/victory.c: assets/music/victory.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 7 song_victory "$@"

# Overworld theme (assets/music/opening more.uge, re-scored).  Wired to
# MUSIC_OVERWORLD, i.e. Wake Grove and Carl's field.  Bank 7 through the
# bank-7 driver copy.  It replaces the old assets/music/opening.uge (kept
# on disk, no longer linked): the new track is ~1.6 KB longer, so the
# village terrain moved out to bank 11 and the chest jingle to bank 6 to
# keep bank 7 inside its 16 KB budget.
$(GENERATED_MUSIC_DIR)/opening_more.c: assets/music/opening\ more.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 7 song_opening_more "$@"

# Chest-opening jingle (assets/music/chest opening.uge, one-shot).
# Played once per chest loot (MUSIC_CHEST); the overworld restores the
# scene track when it ends.  Bank 6 (home bank, its own driver copy): it
# moved off bank 7 to make room for the re-scored overworld theme.
$(GENERATED_MUSIC_DIR)/chest_opening.c: assets/music/chest\ opening.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 6 song_chest_opening "$@"

# Game-over theme (assets/music/game over.uge, loops).  Played the moment
# the hero falls (battle_set_result DEFEAT) so the VICTORY!/DEFEATED!
# result screen already carries it; it keeps playing over the game-over
# choice menu until a map load restores the scene track (world_init
# plays it on every map load).  Bank 7 like the other late songs.
$(GENERATED_MUSIC_DIR)/game_over.c: assets/music/game\ over.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 7 song_game_over "$@"

# End-credits theme (assets/music/ending.uge, loops).  Played when
# the final-boss victory exits to the ending screen (THE END).  Bank 7
# like the other late songs.
$(GENERATED_MUSIC_DIR)/ending.c: assets/music/ending.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 7 song_ending "$@"

# Chuck-a-luck table theme (assets/music/casino.uge, loops) for Nis's
# table.  Bank 7 has ~640 B free (release) and this track is ~3.3 KB, so it lives
# in the pristine bank 9 next to its own driver copy
# (hUGEDriver_b9.o): the driver reads song bytes through the mapped ROM
# window, so driver + song must share a bank.
$(GENERATED_MUSIC_DIR)/casino.c: assets/music/casino.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 9 song_casino "$@"

# Underground tunnel theme (assets/music/underground pass.uge, loops)
# for both underground tunnel maps.  Bank 7 has no room left for its
# ~1.3 KB, so it shares bank 9 with the casino song (one driver copy
# covers the whole bank: the driver reads song bytes through the mapped
# ROM window, so driver + songs only need to share a bank).
$(GENERATED_MUSIC_DIR)/underground.c: assets/music/underground\ pass.uge tools/compile_music.py | $(GENERATED_MUSIC_DIR) doctor
	python3 tools/compile_music.py "$<" 6 song_underground "$@"

# Game-over theme (assets/music/game over.uge, loops).  Played the moment
# the hero falls (battle_set_result DEFEAT) so the VICTORY!/DEFEATED!
# result screen already carries it; it keeps playing over the game-over
# choice menu until a map load restores the scene track (world_init
# plays it on every map load).  Bank 7 like the other late songs.

# WAV previews for the level editor's BGM toggle (Inspector Map Info).
# Rendered from the generated song C by tools/render_music_preview.py
# (driver-faithful approximation, not the ROM mix). Explicit target so
# song builds stay fast; re-run after changing any assets/music/*.uge.
MUSIC_PREVIEW_DIR = tools/level_editor/public/audio
MUSIC_PREVIEW_WAVS = $(MUSIC_PREVIEW_DIR)/battle.wav $(MUSIC_PREVIEW_DIR)/desolate_landscape.wav $(MUSIC_PREVIEW_DIR)/forest.wav $(MUSIC_PREVIEW_DIR)/boss_fight.wav $(MUSIC_PREVIEW_DIR)/village.wav $(MUSIC_PREVIEW_DIR)/castle.wav $(MUSIC_PREVIEW_DIR)/mimic.wav $(MUSIC_PREVIEW_DIR)/mimic_intro.wav $(MUSIC_PREVIEW_DIR)/opening_more.wav $(MUSIC_PREVIEW_DIR)/chest_opening.wav $(MUSIC_PREVIEW_DIR)/game_over.wav $(MUSIC_PREVIEW_DIR)/ending.wav $(MUSIC_PREVIEW_DIR)/underground.wav

music-preview: music $(MUSIC_PREVIEW_WAVS)
	@echo "Music previews up to date in $(MUSIC_PREVIEW_DIR)"

# Fast pre-link feedback for tracker songs: ROM bytes per song + playback
# length (tracker ticks, seconds, timer-ISR ticks) without a full build.
# Usage: make music-size [SONG=mimic_intro]
# A new song's bank fit and chaining-relevant duration are answered here,
# before the first compile+link iteration.
music-size: music
	CC="$(CC)" INCLUDES="$(INCLUDES)" python3 tools/music_size.py $(SONG)

$(MUSIC_PREVIEW_DIR)/%.wav: $(GENERATED_MUSIC_DIR)/%.c tools/render_music_preview.py | $(MUSIC_PREVIEW_DIR)
	python3 tools/render_music_preview.py $*

$(MUSIC_PREVIEW_DIR):
	mkdir -p $(MUSIC_PREVIEW_DIR)

# WAV previews for the level editor's sound-test modal (toolbar 🔊 SFX).
# Rendered from the transcribed tables by tools/render_sfx_preview.py.
# Explicit target; re-run after changing any assets/sfx/*.uge.
SFX_PREVIEW_DIR = tools/level_editor/public/audio/sfx
SFX_PREVIEW_WAVS = $(SFX_PREVIEW_DIR)/cursor.wav $(SFX_PREVIEW_DIR)/confirm.wav $(SFX_PREVIEW_DIR)/select.wav $(SFX_PREVIEW_DIR)/back.wav $(SFX_PREVIEW_DIR)/attack.wav $(SFX_PREVIEW_DIR)/hit.wav $(SFX_PREVIEW_DIR)/block.wav

sfx-preview: sfx $(SFX_PREVIEW_WAVS)
	@echo "SFX previews up to date in $(SFX_PREVIEW_DIR)"

$(SFX_PREVIEW_DIR)/%.wav: $(GENERATED_SFX_DIR)/sfx_tables.c tools/render_sfx_preview.py | $(SFX_PREVIEW_DIR)
	python3 tools/render_sfx_preview.py $*

$(SFX_PREVIEW_DIR):
	mkdir -p $(SFX_PREVIEW_DIR)

$(GENERATED_MUSIC_DIR):
	mkdir -p $(GENERATED_MUSIC_DIR)

$(BUILD_DIR)/music/%.o: $(GENERATED_MUSIC_DIR)/%.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c $(INCLUDES) -o $@ $<

$(BUILD_DIR)/debug/music/%.o: $(GENERATED_MUSIC_DIR)/%.c | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(CC) -c -DDEBUG_BUILD $(INCLUDES) -o $@ $<

$(HUGEDRIVER_OBJ): lib/hUGEDriver/src/hUGEDriver.asm tools/rgb2sdas.py | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(RGBASM_HUGE) -I lib/hUGEDriver/ -DGBDK -o $(BUILD_DIR)/lib/hUGEDriver.obj $<
	$(RGB2SDAS) -b 6 -o $@ $(BUILD_DIR)/lib/hUGEDriver.obj

$(HUGEDRIVER_OBJ_DEBUG): lib/hUGEDriver/src/hUGEDriver.asm tools/rgb2sdas.py | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(RGBASM_HUGE) -I lib/hUGEDriver/ -DGBDK -o $(BUILD_DIR)/debug/lib/hUGEDriver.obj $<
	$(RGB2SDAS) -b 6 -o $@ $(BUILD_DIR)/debug/lib/hUGEDriver.obj

# Second hUGE driver copy in bank 7 (renamed exports so the two copies
# coexist; internal driver references are section-relative and resolve
# within bank 7).  Paired with the mimic song data in bank 7.
$(HUGEDRIVER_B7_OBJ): lib/hUGEDriver/src/hUGEDriver.asm tools/rgb2sdas.py | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(RGBASM_HUGE) -I lib/hUGEDriver/ -DGBDK -o $(BUILD_DIR)/lib/hUGEDriver_b7.obj $<
	$(RGB2SDAS) -b 7 \
		-r hUGE_init=hUGE_init_b7 \
		-r _hUGE_init=_hUGE_init_b7 \
		-r hUGE_dosound=hUGE_dosound_b7 \
		-r _hUGE_dosound=_hUGE_dosound_b7 \
		-r hUGE_mute_channel=hUGE_mute_channel_b7 \
		-r _hUGE_mute_channel=_hUGE_mute_channel_b7 \
		-r hUGE_set_position=hUGE_set_position_b7 \
		-r _hUGE_set_position=_hUGE_set_position_b7 \
		-r hUGE_current_wave=hUGE_current_wave_b7 \
		-r _hUGE_current_wave=_hUGE_current_wave_b7 \
		-r hUGE_mute_mask=hUGE_mute_mask_b7 \
		-r _hUGE_mute_mask=_hUGE_mute_mask_b7 \
		-r hUGE_NO_WAVE=hUGE_NO_WAVE_B7 \
		-o $@ $(BUILD_DIR)/lib/hUGEDriver_b7.obj

$(HUGEDRIVER_B7_OBJ_DEBUG): lib/hUGEDriver/src/hUGEDriver.asm tools/rgb2sdas.py | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(RGBASM_HUGE) -I lib/hUGEDriver/ -DGBDK -o $(BUILD_DIR)/debug/lib/hUGEDriver_b7.obj $<
	$(RGB2SDAS) -b 7 \
		-r hUGE_init=hUGE_init_b7 \
		-r _hUGE_init=_hUGE_init_b7 \
		-r hUGE_dosound=hUGE_dosound_b7 \
		-r _hUGE_dosound=_hUGE_dosound_b7 \
		-r hUGE_mute_channel=hUGE_mute_channel_b7 \
		-r _hUGE_mute_channel=_hUGE_mute_channel_b7 \
		-r hUGE_set_position=hUGE_set_position_b7 \
		-r _hUGE_set_position=_hUGE_set_position_b7 \
		-r hUGE_current_wave=hUGE_current_wave_b7 \
		-r _hUGE_current_wave=_hUGE_current_wave_b7 \
		-r hUGE_mute_mask=hUGE_mute_mask_b7 \
		-r _hUGE_mute_mask=_hUGE_mute_mask_b7 \
		-r hUGE_NO_WAVE=hUGE_NO_WAVE_B7 \
		-o $@ $(BUILD_DIR)/debug/lib/hUGEDriver_b7.obj

# Third hUGE driver copy in bank 9 (renamed exports, same list as b7) for
# the casino song: driver + song must share a bank (see the casino.c rule).
$(HUGEDRIVER_B9_OBJ): lib/hUGEDriver/src/hUGEDriver.asm tools/rgb2sdas.py | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(RGBASM_HUGE) -I lib/hUGEDriver/ -DGBDK -o $(BUILD_DIR)/lib/hUGEDriver_b9.obj $<
	$(RGB2SDAS) -b 9 \
		-r hUGE_init=hUGE_init_b9 \
		-r _hUGE_init=_hUGE_init_b9 \
		-r hUGE_dosound=hUGE_dosound_b9 \
		-r _hUGE_dosound=_hUGE_dosound_b9 \
		-r hUGE_mute_channel=hUGE_mute_channel_b9 \
		-r _hUGE_mute_channel=_hUGE_mute_channel_b9 \
		-r hUGE_set_position=hUGE_set_position_b9 \
		-r _hUGE_set_position=_hUGE_set_position_b9 \
		-r hUGE_current_wave=hUGE_current_wave_b9 \
		-r _hUGE_current_wave=_hUGE_current_wave_b9 \
		-r hUGE_mute_mask=hUGE_mute_mask_b9 \
		-r _hUGE_mute_mask=_hUGE_mute_mask_b9 \
		-r hUGE_NO_WAVE=hUGE_NO_WAVE_B9 \
		-o $@ $(BUILD_DIR)/lib/hUGEDriver_b9.obj

$(HUGEDRIVER_B9_OBJ_DEBUG): lib/hUGEDriver/src/hUGEDriver.asm tools/rgb2sdas.py | $(BUILD_DIR)
	@mkdir -p $(dir $@)
	$(RGBASM_HUGE) -I lib/hUGEDriver/ -DGBDK -o $(BUILD_DIR)/debug/lib/hUGEDriver_b9.obj $<
	$(RGB2SDAS) -b 9 \
		-r hUGE_init=hUGE_init_b9 \
		-r _hUGE_init=_hUGE_init_b9 \
		-r hUGE_dosound=hUGE_dosound_b9 \
		-r _hUGE_dosound=_hUGE_dosound_b9 \
		-r hUGE_mute_channel=hUGE_mute_channel_b9 \
		-r _hUGE_mute_channel=_hUGE_mute_channel_b9 \
		-r hUGE_set_position=hUGE_set_position_b9 \
		-r _hUGE_set_position=_hUGE_set_position_b9 \
		-r hUGE_current_wave=hUGE_current_wave_b9 \
		-r _hUGE_current_wave=_hUGE_current_wave_b9 \
		-r hUGE_mute_mask=hUGE_mute_mask_b9 \
		-r _hUGE_mute_mask=_hUGE_mute_mask_b9 \
		-r hUGE_NO_WAVE=hUGE_NO_WAVE_B9 \
		-o $@ $(BUILD_DIR)/debug/lib/hUGEDriver_b9.obj

# Grouped targets (&:): the lite libs come from ONE make_lite_libs.py run.
# A plain multi-target rule runs its recipe once PER TARGET, which under
# `make debug release -j` (the editor's Compile ROM button) races the two
# runs on the script's temp file.  &: runs the recipe exactly once.
$(GB_LITE) $(SM83_LITE) &: $(OBJS) $(OBJS_DEBUG) | $(BUILD_DIR)
	python3 tools/make_lite_libs.py $(BUILD_DIR)

# The VBlank ISR is copied to WRAM 0xC900 by crt0.s.  sdldgb auto-places
# _DATA at 0xC0A0 (after shadow OAM) and ignores ABS .org reservations, so
# _DATA is pinned at 0xC940 to keep every C symbol above the reserved
# 0xC900-0xC93F ISR region.  Without this, g_boot_phase/g_harness_mode land
# at 0xC89A-C89B and get corrupted by the fixed-layout WRAM (blank screen).
LDFLAGS = -Wl-b_DATA=0xC940

$(TARGET): gfx tiles levels screens dialogues shops entities music $(OBJS) build/crt0.o $(GB_LITE) $(SM83_LITE) | $(BUILD_DIR)
	@$(CC) -no-crt -Wm-yc -Wl-yt0x19 -Wl-yo16 $(LDFLAGS) -Wl-m -Wl-j -o $@ build/crt0.o $(OBJS) $(GB_LITE) $(SM83_LITE) > $(BUILD_DIR)/link-release.log 2>&1; rc=$$?; cat $(BUILD_DIR)/link-release.log; test $$rc -eq 0
# Fixed-bank overflow is silent: rgblink warns ("Possible overflow ...
# bank 1 -> 2" / "spans into the next") but still overwrites the start of
# the next bank (AGENTS.md 52.18).  Fail loudly instead (see also
# tools/check_banked_copies.sh, wired into `make lint`).
	@if grep -Eq "Possible overflow|spans into the next" $(BUILD_DIR)/link-release.log; then echo "link: BANK OVERFLOW detected (see $(BUILD_DIR)/link-release.log)" >&2; exit 1; fi
	@python3 tools/make_sym.py $(BUILD_DIR)/kaartenheld.noi $(BUILD_DIR)/kaartenheld.sym
# NOTE: lcc already runs rgbfix once internally at link time, so this
# explicit second fix only (idempotently) stamps MBC/RAM/title fields.
# -W no-overwrite silences the resulting "overwrote a non-zero byte"
# noise (verified byte-identical via sha256 before/after).
	@$(RGBFIX) -v -C -m 0x1b -r 2 -t "KAARTENHELD" -W no-overwrite $@

$(TARGET_DEBUG): gfx tiles levels levels-test screens dialogues shops entities music $(OBJS_DEBUG) build/crt0.o $(GB_LITE) $(SM83_LITE) | $(BUILD_DIR)
	@$(CC) -no-crt -Wm-yc -Wl-yt0x19 -Wl-yo16 $(LDFLAGS) -Wl-m -Wl-j -Wl-y -o $@ build/crt0.o $(OBJS_DEBUG) $(GB_LITE) $(SM83_LITE) > $(BUILD_DIR)/link-debug.log 2>&1; rc=$$?; cat $(BUILD_DIR)/link-debug.log; test $$rc -eq 0
	@if grep -Eq "Possible overflow|spans into the next" $(BUILD_DIR)/link-debug.log; then echo "link: BANK OVERFLOW detected (see $(BUILD_DIR)/link-debug.log)" >&2; exit 1; fi
	@python3 tools/make_sym.py $(BUILD_DIR)/kaartenheld_debug.noi $(BUILD_DIR)/kaartenheld_debug.sym
	@$(RGBFIX) -v -C -m 0x1b -r 2 -t "KAARTENHELD" -W no-overwrite $@

$(TARGET_TRAVEL): gfx tiles levels screens dialogues shops src/game/travel_content.c entities music $(OBJS_TRAVEL) build/crt0.o $(GB_LITE) $(SM83_LITE) | $(BUILD_DIR)
	@$(CC) -no-crt -Wm-yc -Wl-yt0x19 -Wl-yo32 $(LDFLAGS) -Wl-m -Wl-j -o $@ build/crt0.o $(OBJS_TRAVEL) $(GB_LITE) $(SM83_LITE) > $(BUILD_DIR)/link-travel.log 2>&1; rc=$$?; cat $(BUILD_DIR)/link-travel.log; test $$rc -eq 0
	@if grep -Eq "Possible overflow|spans into the next" $(BUILD_DIR)/link-travel.log; then echo "link: BANK OVERFLOW detected (see $(BUILD_DIR)/link-travel.log)" >&2; exit 1; fi
	@python3 tools/make_sym.py $(BUILD_DIR)/kaartenheld-travel-demo.noi $(BUILD_DIR)/kaartenheld-travel-demo.sym
	@$(RGBFIX) -v -C -m 0x1b -r 2 -t "TRAVEL-DEMO" -W no-overwrite $@

build/crt0.o: src/crt0.s | $(BUILD_DIR)
	sdasgb -o $@ $<

run: $(TARGET)
	@if [ -z "$(EMULATOR)" ]; then \
		echo "Error: No suitable Game Boy emulator found in PATH." >&2; \
		exit 1; \
	fi; \
	echo "Launching ROM in emulator ($(EMULATOR))..."; \
	$(EMULATOR) $(TARGET)

run-debug: $(TARGET_DEBUG)
	@if [ -z "$(EMULATOR)" ]; then \
		echo "Error: No suitable Game Boy emulator found in PATH." >&2; \
		exit 1; \
	fi; \
	echo "Launching Debug ROM in emulator ($(EMULATOR))..."; \
	$(EMULATOR) $(TARGET_DEBUG)

test: $(TARGET)
	@echo "Validating Game Boy ROM header..."
	@if command -v $(RGBFIX) >/dev/null 2>&1; then \
		$(RGBFIX) -v -C -t "KAARTENHELD" -W no-overwrite $(TARGET); \
	else \
		test -s $(TARGET); \
	fi
	@echo "ROM validation successful: $(TARGET)"

test-harness: debug
	python3 tools/dev.py test --jobs $(JOBS)

# Card AP cost gate (docs/card-ap-cost-formula.md §9, required): recomputes
# the formula over all 37 legal combos from loot.h constants and fails on
# any gate/ordering/parity violation.  Host-side only, no ROM rebuild.
card-costs:
	python3 tools/card_costs.py

economy-check:
	python3 tools/check_economy.py

# Fast iteration gate: the three layout-sensitive sentinel scenarios
# (AGENTS.md 52.19).  Run these after any optimization-flag, volatile, or
# banked-body change BEFORE trusting the build; run the full suite at the end.
test-sentinels: debug
	python3 tools/dev.py scenario patrol_slime_cross
	python3 tools/dev.py scenario patrol_enemy_bumps_player
	python3 tools/dev.py scenario battle_multi_enemy_cycle_kill

# Enemy rank bands (docs/enemies_ranking.md §5, required): checks every
# enemy type's hp/gold against its rank band, every BattleId deck's
# swings/riders, the slime-knight split chain totals, the spawn constants
# and the solo-knight exception.  Host-side only, no ROM rebuild.
enemy-ranks:
	python3 tools/enemy_audit.py

# Full validation gate (AGENTS.md Step 6), in order, in one invocation so
# agent sessions pay a single `nix develop` entry.  $(MAKE) propagates -j.
validate: memmap lint
	$(MAKE) card-costs
	$(MAKE) economy-check
	$(MAKE) enemy-ranks
	$(MAKE) test-harness JOBS=$(JOBS)
	$(MAKE) test
	$(MAKE) verify-oam
	$(MAKE) stack-budget
	$(MAKE) verify-music
	$(MAKE) verify-walkthrough

test-scenario: debug
	@python3 tools/dev.py scenario $(SCENARIO)

state: debug
	@python3 tools/dev.py state $(SCENARIO)

roundtrip: debug
	@python3 tools/dev.py roundtrip $(SCENARIO)

screenshot: $(TARGET)
	@bash tools/screenshot.sh $(BUILD_DIR)/screenshot.png $(TARGET)

# Headless gameplay walkthrough screenshots for visual review without booting
# the ROM (see tools/capture_walkthrough.py and AGENTS.md §56).  Boots the
# real release ROM in headless PyBoy, walks deterministically to each
# milestone, and saves raw 160x144 PNGs into screenshots/.  Visual review
# only -- semantic telemetry stays authoritative.  Manual only; not part of
# the CI chain.
# WYSIWYG gate: the ROM must show what the level editor shows for the
# same levels/*.json (whole-map VRAM parity per map + animation frame-set
# parity).  Needs the debug ROM (runs the SameBoy harness like
# test-harness).  Manual only for now; not part of the CI chain.
parity: debug
	@python3 tools/parity_check.py

screenshots: $(TARGET)
	@python3 tools/capture_walkthrough.py

# Printed player's manual (manual/kaartenheld-manual.md): Markdown -> Typst
# -> a 105 mm square instruction booklet PDF, the traditional Game Boy
# format.  The intermediate .typ is written into build/ (one level below the
# repo root, like manual/) so the Markdown's ../screenshots image paths
# resolve there too; typst then compiles with the repo as its root so those
# same paths stay inside it.  Host-side only, never part of the ROM gate.
MANUAL_SRC = manual/kaartenheld-manual.md
MANUAL_TEMPLATE = manual/manual-template.typ
MANUAL_PDF = $(BUILD_DIR)/kaartenheld_manual.pdf
MANUAL_TYP = $(BUILD_DIR)/kaartenheld_manual.typ
MANUAL_IMAGES = $(wildcard screenshots/*.png screenshots/review/*.png) \
	assets/title-red.png assets/title-brun.png

manual: $(MANUAL_PDF)

$(MANUAL_PDF): $(MANUAL_SRC) $(MANUAL_TEMPLATE) $(MANUAL_IMAGES) | $(BUILD_DIR)
	@command -v pandoc >/dev/null || { echo "manual: pandoc not found (run inside nix develop)" >&2; exit 1; }
	@command -v typst >/dev/null || { echo "manual: typst not found (run inside nix develop)" >&2; exit 1; }
	pandoc $(MANUAL_SRC) --template=$(MANUAL_TEMPLATE) -t typst -o $(MANUAL_TYP)
	typst compile --root . $(MANUAL_TYP) $(MANUAL_PDF)
	@echo "manual: $(MANUAL_PDF)"

# README GIFs (host-side, never CI-gated): boot splash+title, a kobold
# battle, the Field -> Forest overworld walk, and the Lord of Slimes boss
# battle (glowing-eyes blink).  Committed under
# screenshots/ (the walkthrough --clean prune only removes *.png, so these
# survive).
gifs: $(TARGET)
	@python3 tools/capture_gifs.py

# Semantic real-content gate (docs/verify-walkthrough.md): drives the
# RELEASE ROM (real levels/ content) headlessly and asserts canonical
# gameplay state read from WRAM.  This is the counterweight to the
# two-tier fixture suite (AGENTS.md 42.1): engine regressions that only
# fire with working content are caught here.  Required on push (CI).
# The saved PNGs stay a non-gating visual aid (AGENTS.md 56.4).
verify-walkthrough: release
	@python3 tools/capture_walkthrough.py --clean

# Verify the player sprite's real-OAM transition-hide across screen changes
# and scene (map) changes via the mGBA debugger (see tools/verify_oam.py).
verify-oam: debug
	@python3 tools/verify_oam.py

# Verify the banked-call stack worst case stays within budget: static
# analysis over the debug .lst call graph (see tools/stack_budget.py).
# Ratchet: fails when worst-case depth exceeds the pinned baseline.
stack-budget: debug
	@python3 tools/stack_budget.py

# Verify real-boot VRAM writes land (vsync-before-render + LCD-off boot
# redraw): boots the debug ROM WITHOUT harness mode and compares the real
# background ring against the WRAM mirror (see tools/verify_vram.py).
verify-vram: debug
	@python3 tools/verify_vram.py

# Verify camera scrolling invariants (0 VRAM writes during scroll, 2 writes on
# tile commit, no blank floor cells, hero anchored, no LCD-off frames).
verify-scroll: debug
	@python3 tools/verify_scroll.py

# Verify autonomous enemy patrol AI.  The authoritative patrol regressions
# are the harness sentinel scenarios (telemetry-based; see AGENTS.md 52.19):
# patrol_slime_cross (cross stepping) and patrol_enemy_bumps_player
# (patrol -> collision -> encounter).  The old tools/verify_patrol.py used
# stale hardcoded WRAM offsets and was retired.
verify-patrol: debug
	@python3 tools/dev.py scenario patrol_slime_cross
	@python3 tools/dev.py scenario patrol_enemy_bumps_player

# Verify the music clock never stalls across screen/map transitions: boots the
# debug ROM WITHOUT harness mode (real interrupts) and walks FIELD -> TOWN and
# a guard dialogue round-trip, asserting g_audio_ticks advances every sampled
# frame (timer-driven clock; VBlank stalls 1-2 frames per LCD-off redraw).
verify-music: debug
	@python3 tools/verify_music.py

# Endurance stress test: 60 seconds (3600 frames) of continuous gameplay with
# real timer-driven audio and OAM DMA to assert long-running stability.
verify-endurance: release debug
	@python3 tools/verify_endurance.py

# Font/VRAM pixel ground truth via PyBoy (see tools/vram_check.py).  Boots the
# real release ROM headlessly and reads VRAM directly -- the one place a
# pixel-level check is the correct tool (the char->tile mapping has no
# semantic representation).  Manual only; not part of the CI chain.
vram-check: release
	@python3 tools/vram_check.py

# Text-layer ground truth via PyBoy (see tools/vram_text_check.py): asserts
# generic text lands on the always-displayed BACKGROUND (0x9800), not the
# overworld-only WINDOW (0x9C00), by opening the ITEM menu with START and
# reading real VRAM.  Manual only; not part of the CI chain.
vram-text: release
	@python3 tools/vram_text_check.py

# Dialogue-box placement ground truth via PyBoy (see
# tools/vram_dialogue_check.py): asserts the dialogue box renders in the
# BACKGROUND tilemap (0x9800) at screen rows 12-17, written into the
# scrolled ring at (12 + scroll_y)..(17 + scroll_y) so it cannot shift with
# the camera or pollute the map ("text from other scenes").  Manual only;
# not part of the CI chain.
vram-dialogue: release
	@python3 tools/vram_dialogue_check.py

# Print a reproducible memory budget (code/WRAM usage, _HOME headroom vs the
# 0x8000 ceiling).  Exits non-zero if a documented invariant is violated.
memmap: debug release travel-demo
	@python3 tools/memmap.py $(BUILD_DIR)/kaartenheld_debug.map
	@python3 tools/memmap.py $(BUILD_DIR)/kaartenheld.map
	@python3 tools/memmap.py $(BUILD_DIR)/kaartenheld-travel-demo.map

clean:
	@# Remove intermediate build artifacts but NEVER the tracked files in
	@# build/ (kaartenheld.gb, kaartenheld_debug.gb, both .sym, and the
	@# manual PDF): `rm -rf $(BUILD_DIR)` used to delete tracked content,
	@# so any `make clean` (routine per AGENTS.md 52.2) left the branch
	@# dirty with deletions.
	find $(BUILD_DIR) -mindepth 1 \
		! -name 'kaartenheld.gb' ! -name 'kaartenheld_debug.gb' \
		! -name 'kaartenheld-travel-demo.gb' \
		! -name 'kaartenheld.sym' ! -name 'kaartenheld_debug.sym' \
		! -name 'kaartenheld-travel-demo.sym' \
		! -name 'kaartenheld_manual.pdf' \
		-exec rm -rf {} + 2>/dev/null || true
	rm -rf $(GENERATED_MUSIC_DIR)
