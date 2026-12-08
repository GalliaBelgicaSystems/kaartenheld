#pragma bank 9
#pragma disable_warning 110

#include "ui.h"
#include "banked.h"
#include "screen.h"
#include "game.h"
#include "gfx/rpg_tile_lookup.h"
#include "gfx/menu_cursor_tiles.h"
#include <gb/gb.h>
#include <gb/cgb.h>

/* Bank-4 self-contained title/splash/intro render bodies (AGENTS.md
 * 52.11.1): the fixed _CODE/_HOME area is at its size limit (see make
 * memmap), so the entire title logo + menu draw lives here, writing VRAM
 * directly with bank-local helpers (a banked body must never call
 * fixed-bank functions -- see ui_battle_content.c for the same pattern).
 *
 * Staged inputs (set by the fixed wrapper in title_screen.c):
 *   g_bk_byte_a = title_menu_showing (0 = PRESS START, 1 = menu)
 *   g_bk_byte_b = title_menu_index  (0 = CONTINUE, 1 = NEW GAME, 2 = TUTORIAL,
 *   3 = CREDITS) */

extern char g_ui_screen_buf[18][21];
extern uint8_t ui_font_tile_base;

/* Generated title screen data (bank 9, read directly by the renderer) */
extern const char g_title_logo[][21];
extern uint8_t g_title_logo_x, g_title_logo_y, g_title_logo_count;
extern uint8_t const g_title_logo_image_enabled, g_title_logo_image_x,
    g_title_logo_image_y, g_title_logo_image_width, g_title_logo_image_height,
    g_title_logo_image_palette;
extern const char g_title_subtitle_text[21];
extern uint8_t const g_title_subtitle_x, g_title_subtitle_y;
extern const char g_title_graphic[5][21];
extern uint8_t const g_title_graphic_x, g_title_graphic_y, g_title_graphic_count, g_title_graphic_enabled;
extern const char g_title_prompt_text[21];
extern uint8_t g_title_prompt_x, g_title_prompt_y;
extern const char g_title_credits_text[21];
extern uint8_t const g_title_credits_x, g_title_credits_y, g_title_credits_enabled;
extern const char g_title_menu_options[4][21];
extern uint8_t g_title_menu_x, g_title_menu_caret_x, g_title_menu_first_row, g_title_menu_row_step, g_title_menu_count;

/* CGB calibration index (ui.c): palette programming is skipped on DMG. */
extern uint8_t g_is_cgb;

static void title_vram_sync_write(volatile uint8_t *dst, uint8_t tile)
{
    BANKED_VRAM_WRITE(dst, tile);
}

static void title_put_char(uint8_t x, uint8_t y, char ch)
{
    if (y < 18 && x < 20) {
        if (g_ui_screen_buf[y][x] != ch) {
            uint8_t tile = (uint8_t)(ui_font_tile_base + (uint8_t)(ch - ' '));
            volatile uint8_t *dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
            VBK_REG = 0;
            title_vram_sync_write(dst, tile);
            g_ui_screen_buf[y][x] = ch;
        }
    }
}

static void title_stamp_button(uint8_t x, uint8_t y, uint8_t tile)
{
    volatile uint8_t *dst;
    if (y >= 18 || x >= 20) return;
    VBK_REG = 0;
    dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
    title_vram_sync_write(dst, tile);
    g_ui_screen_buf[y][x] = ' ';
}

static void title_draw_text(uint8_t x, uint8_t y, const char *text, uint8_t max_chars)
{
    uint8_t i;
    char ch;
    volatile uint8_t *dst;
    char *buf;
    uint8_t ended;

    if (y >= 18) return;
    if ((uint8_t)(x + max_chars) > 20) max_chars = (uint8_t)(20 - x);

    VBK_REG = 0;
    ended = 0;
    dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
    buf = &g_ui_screen_buf[y][x];

    for (i = 0; i < max_chars; i++) {
        ch = text[i];
        if (ch == '\0') ended = 1;
        if (ended) ch = ' ';
        if (*buf != ch) {
            uint8_t tile = (uint8_t)(ui_font_tile_base + (uint8_t)(ch - ' '));
            title_vram_sync_write(dst, tile);
            *buf = ch;
        }
        dst++;
        buf++;
    }
}

static void title_draw_logo(void)
{
    uint8_t i;
    for (i = 0; i < g_title_logo_count; i++) {
        title_draw_text(0, (uint8_t)(i + 1), g_title_logo[i], 19);
    }
}

/* CGB BG palette ramp for the bitmap logo (title-red.png): white, light
 * pink, red, dark red -- must match the `title` ramp in
 * assets/palette.txt (the sheet encodes against it).  Slot
 * g_title_logo_image_palette (1) is rewritten here each title redraw;
 * other screens reload CRAM on entry. */
static void title_program_logo_palette(void)
{
    static const palette_color_t ramp[4] = {
        RGB8(255, 255, 255), RGB8(228, 180, 180),
        RGB8(202, 106, 106), RGB8(139, 27, 27)
    };
    const uint8_t *bytes = (const uint8_t *)ramp;
    uint8_t i;

    if (!g_is_cgb) return;
    BCPS_REG = (uint8_t)(0x80 | (g_title_logo_image_palette << 3));
    for (i = 0; i < 8; i++) {
        BCPD_REG = bytes[i];
    }
}

/* Bitmap logo: BG tile ids RPG_TILE_BASE_WORLD.. (+width*height) stamped
 * at (x,y) with CGB palette `palette`.  The tile bytes were streamed into
 * the same VRAM block by ui_title_logo_load_banked() (bank 5 debug / 2 release) before this
 * body runs.  Runs with the LCD off (full redraw), so the raw writes need
 * no PPU wait; the overworld reloads the block on entry. */
static void title_draw_logo_image(void)
{
    uint8_t x = g_title_logo_image_x;
    uint8_t y = g_title_logo_image_y;
    uint8_t w = g_title_logo_image_width;
    uint8_t h = g_title_logo_image_height;
    uint8_t tile = (uint8_t)RPG_TILE_BASE_WORLD;
    uint8_t row, col;
    volatile uint8_t *dst;

    if ((uint8_t)(y + h) > 18) h = (uint8_t)(18 - y);
    if ((uint8_t)(x + w) > 20) w = (uint8_t)(20 - x);

    /* Tile indices (row-major, no 8-bit multiply). */
    for (row = 0; row < h; row++) {
        VBK_REG = 0;
        dst = (volatile uint8_t *)(0x9800 + ((uint16_t)(y + row) << 5) + x);
        for (col = 0; col < w; col++) {
            title_vram_sync_write(&dst[col], tile);
            tile++;
        }
    }

    /* CGB BG-palette attribute per tile (DMG ignores VRAM bank 1). */
    VBK_REG = 1;
    for (row = 0; row < h; row++) {
        dst = (volatile uint8_t *)(0x9800 + ((uint16_t)(y + row) << 5) + x);
        for (col = 0; col < w; col++) {
            dst[col] = g_title_logo_image_palette;
        }
    }
    VBK_REG = 0;

    /* The screen is a bitmap, so expose the logo's text identity in the
     * semantic screen buffer for harness assertions (AGENTS.md 53.7). */
    if (g_title_logo_count > 0) {
        for (col = 0; col < 20; col++) {
            g_ui_screen_buf[y][col] = g_title_logo[0][col];
        }
    }
}

static void title_draw_graphic(void)
{
    uint8_t i;
    if (!g_title_graphic_enabled) return;
    for (i = 0; i < g_title_graphic_count; i++) {
        title_draw_text(g_title_graphic_x, (uint8_t)(g_title_graphic_y + i), g_title_graphic[i], 20);
    }
}

static void title_draw_menu(uint8_t index)
{
    title_draw_text(3, 9, index == 0 ? "> CONTINUE" : "  CONTINUE", 11);
    title_draw_text(3, 11, index == 1 ? "> NEW GAME" : "  NEW GAME", 11);
    title_draw_text(3, 13, index == 2 ? "> TUTORIAL" : "  TUTORIAL", 10);
    title_draw_text(3, 15, index == 3 ? "> CREDITS" : "  CREDITS", 10);
}

/* Menu cursor glyphs (assets/menu_cursor.png via make gfx: cell 0 = the
 * finger pointing right, cell 1 = the same art rotated 90 degrees left,
 * pointing up).  Pasted over the font's '>' (tile 30) and '^' (tile 62)
 * BG glyph bitmaps below, on the first screen of every boot: every menu
 * draws its cursor through the normal text writer, so this one patch
 * restyles the title menu, save/load, shop, quick screen, chuck-a-luck
 * and the overworld choice prompts.  The third paste mirrors cell 0
 * horizontally (bit-reversed bytes) over the font's '<' (tile 28): the
 * signpost method row's "< WALK" then shows a finger pointing left,
 * mirroring the finger pointing right of "CARRIAGE 250G >".  The travel
 * supply shop deliberately reuses the pair for its quantity lock-in
 * ("<5>": left finger, digits, right finger -- verified on the
 * travel-chrome-supply screenshot).  BG copies
 * only, never the 0x8000 sprite duplicate -- overworld '>' sprites (exit
 * markers, the staircase actor) keep the classic glyph.  The semantic
 * screen buffer keeps the plain '<' / '>' / '^'
 * characters the harness asserts on, and the tilemap keeps the same ids,
 * so no text or vram_row assertion can see the change: only the pixels
 * differ.  Lives in bank 9 (242 B free in the release layout) because
 * bank 5 is full to the brim (14 B free, AGENTS.md 52.18). */
static uint8_t title_mirror_byte(uint8_t b)
{
    uint8_t r;
    uint8_t k;
    r = 0;
    for (k = 0; k < 8; k++) {
        r = (uint8_t)((uint8_t)(r << 1) | (uint8_t)(b & 1u));
        b = (uint8_t)(b >> 1);
    }
    return r;
}

static void title_load_cursor_glyphs(void)
{
    uint8_t i, j;
    volatile uint8_t *dst;
    const uint8_t *src;
    uint8_t cell;
    uint8_t tile;
    uint8_t mirror;
    uint8_t v;

    for (i = 0; i < 3; i++) {
        if (i == 0) {
            cell = 0;
            tile = (uint8_t)('>' - ' ');
            mirror = 0;
        } else if (i == 1) {
            cell = 1;
            tile = (uint8_t)('^' - ' ');
            mirror = 0;
        } else {
            cell = 0;
            tile = (uint8_t)('<' - ' ');
            mirror = 1;
        }
        src = menu_cursor_tiles + ((uint16_t)cell << 4);
        dst = (volatile uint8_t *)(0x9000u + ((uint16_t)tile << 4));
        VBK_REG = 0;
        for (j = 0; j < 16; j++) {
            v = src[j];
            if (mirror) v = title_mirror_byte(v);
            BANKED_VRAM_WRITE(dst, v);
            dst++;
        }
    }
}

void title_content_render(void)
{
    uint8_t showing = g_bk_byte_a;
    uint8_t index = g_bk_byte_b;

    title_load_cursor_glyphs();

    if (g_title_logo_image_enabled) {
        title_program_logo_palette();
        title_draw_logo_image();
    } else {
        title_draw_logo();
    }

    if (g_title_subtitle_text[0] != ' ') {
        title_draw_text(g_title_subtitle_x, g_title_subtitle_y,
                        g_title_subtitle_text, 20);
    }

    if (!showing) {
        title_draw_graphic();
        title_draw_text(g_title_prompt_x, g_title_prompt_y, g_title_prompt_text, 6);
        title_draw_text((uint8_t)(g_title_prompt_x + 9), g_title_prompt_y, "", 11);
        title_stamp_button((uint8_t)(g_title_prompt_x + 6), g_title_prompt_y, UI_TILE_BUTTON_START_1);
        title_stamp_button((uint8_t)(g_title_prompt_x + 7), g_title_prompt_y, UI_TILE_BUTTON_START_2);
        title_stamp_button((uint8_t)(g_title_prompt_x + 8), g_title_prompt_y, UI_TILE_BUTTON_START_3);
        if (g_title_credits_enabled) {
            title_draw_text(g_title_credits_x, g_title_credits_y, g_title_credits_text, 20);
        }
    } else {
        title_draw_menu(index);
        if (g_title_credits_enabled && g_title_credits_y > 16) {
            title_draw_text(g_title_credits_x, g_title_credits_y, g_title_credits_text, 20);
        }
    }
}

/* Pure caret move for the title menu (AGENTS.md 36): computes the next
 * index from the direction (staged in g_bk_byte_b, 1 = DOWN) and the
 * current index, writes it back through the staged Game* (WRAM always
 * mapped), and repaints only the two '>' cells -- mirroring
 * g_ui_screen_buf so the render cache stays valid and no full redraw
 * flickers on navigation.  Rows are 9, 11, 13, 15 for indices 0..3. */
void title_menu_step_banked(void)
{
    Game *g = (Game *)g_bk_ptr_a;
    uint8_t index;
    uint8_t new_index;
    uint8_t old_row;
    uint8_t new_row;
    uint8_t max_idx = 3;

    if (!g) return;
    index = g->title_menu_index;
    if (g_bk_byte_b) {
        if (index == max_idx) new_index = 0;
        else new_index = (uint8_t)(index + 1);
    } else {
        if (index == 0) new_index = max_idx;
        else new_index = (uint8_t)(index - 1);
    }
    old_row = (uint8_t)(9 + (index << 1));
    new_row = (uint8_t)(9 + (new_index << 1));
    if (old_row != new_row) {
        title_put_char(3, old_row, ' ');
        title_put_char(3, new_row, '>');
    }
    g->title_menu_index = new_index;
}

/* ── Intro: data-driven ASCII slides ───────────────────────────────
 * Slides live in screens/intro.json (compiled to
 * intro_text_generated.h, included once below); each is centered by
 * the compiler in an 18-wide field (cols 1..18) and drawn here
 * vertically centered in rows 2..14.  A/START advances; the final
 * slide drops into a fresh playthrough. */
#include "intro_text_generated.h"

void intro_content_render(void)
{
    uint8_t slide = g_bk_byte_a;
    const char (*lines)[20];
    uint8_t count;
    uint8_t start;
    uint8_t i;

    if (slide >= INTRO_SLIDE_COUNT) slide = 0;
    lines = s_intro_slides[slide];
    count = s_intro_counts[slide];

    /* Vertically center the slide in rows 2..14 (13 rows): the A NEXT
     * footer stays at row 16.  /2 is a shift (no SDCC div library). */
    start = (uint8_t)(2u + (uint8_t)((uint8_t)(13u - count) >> 1));

    for (i = 0; i < count; i++) {
        title_draw_text(1, (uint8_t)(start + i), lines[i], 18);
    }
    title_stamp_button(5, 16, UI_TILE_BUTTON_A);
    title_draw_text(6, 16, "NEXT", 10);
}
