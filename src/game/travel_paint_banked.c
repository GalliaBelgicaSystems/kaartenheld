#include "travel.h"
#include "travel_paint_b16.h"
#include "game.h"
#include "screen.h"
#include "banked.h"
#include "ui.h"
#include "rpg/state.h"
#include "game_ids.h"

/* ── Travel-demo journey paint (travel-demo ROM only, bank 16) ─────
 * Owns the whole journey paint behind the thin wrapper in
 * travel_screen.c, sharing its bank-16 paint primitives with
 * travel_supply_banked.c (voyage board / roadside shop).  Bank
 * discipline (AGENTS.md 52.11.1/52.11.3): self-contained -- WRAM reads
 * + same-bank art tables, raw VRAM writes via BANKED_VRAM_WRITE.  No
 * fixed-bank calls, no di/ei, no * / %.
 * First entry (same_screen == 0, LCD off) clears VRAM + g_ui_screen_buf;
 * same-screen updates (same_screen == 1, LCD on) diff-skip against
 * g_ui_screen_buf so cursor moves and view switches have zero flash.
 *
 * Performance: hot cell loops advance row pointers (g_tp_dst++/g_tp_buf++)
 * inline instead of recomputing 2D addresses per cell, and text writes
 * only touch VBK=1 when clearing a non-ASCII chrome/strip mark (>=0x80).
 */

#pragma bank 16

#define CHROME_CURSOR_CELL 0xFEu
#define TP_HEART_MARK      ((char)0xD8u)

/* 84-tile journey chrome sheet + voyage-board arrow & START pill
 * (bank 16, freeing bank 14 for journey tables). */
static const uint8_t s_travel_chrome_tiles[1344] = {
#include "gfx/travel_chrome_tiles.inc"
};

static const uint8_t s_travel_arrow_tile[16] = {
#include "gfx/travel_arrow_tile.inc"
};

static const uint8_t s_travel_start_tiles[48] = {
#include "gfx/travel_start_tiles.inc"
};

/* sprites10 OBJ ramp (assets/palette.txt: transparent yellow, wood_dog,
 * boss_eyes_scepter, SPRITES/indicator #755930 at shade 3) programmed
 * into OBJ slot TRAVEL_CLOCK_OBJ_PAL (6) on journey entry for the
 * sliding time-of-day arrow.  Restored on overworld return by
 * ui_restore_ow_oam(). */
static const uint8_t s_travel_obj_pal[8] = {
    0xBE, 0x03, 0xD1, 0x25, 0x38, 0x0D, 0x6E, 0x19
};

static void tp_stream_tiles(uint8_t vram_base, const uint8_t *src, uint8_t count)
{
    uint8_t i;
    uint8_t n;
    volatile uint8_t *dst;
    dst = (volatile uint8_t *)(0x8000u + ((uint16_t)vram_base << 4));
    for (i = 0; i < count; i++) {
        for (n = 0; n < 16; n++) {
            BANKED_VRAM_WRITE(dst, *src);
            dst++;
            src++;
        }
    }
}

/* Stream the 1-bit shade-1 arrow tile as shade-3 (lo, lo) into OAM tile
 * UI_TILE_TRAVEL_ARROW_OBJ so it renders in shade 3 (#755930 indicator
 * on CGB sprites10, darkest ink on DMG). */
static void tp_stream_arrow_obj(void)
{
    uint8_t r;
    uint8_t lo;
    volatile uint8_t *dst;
    dst = (volatile uint8_t *)(0x8000u + ((uint16_t)UI_TILE_TRAVEL_ARROW_OBJ << 4));
    for (r = 0; r < 8; r++) {
        lo = s_travel_arrow_tile[(uint8_t)(r << 1)];
        BANKED_VRAM_WRITE(dst, lo);
        dst++;
        BANKED_VRAM_WRITE(dst, lo);
        dst++;
    }
}

void tp_chrome_tiles_load(void)
{
    uint8_t i;
    tp_stream_tiles(UI_TILE_TRAVEL_CHROME_BASE,
                    &s_travel_chrome_tiles[0],
                    UI_TILE_TRAVEL_CHROME_COUNT);
    tp_stream_tiles(UI_TILE_TRAVEL_LABEL_BASE,
                    &s_travel_chrome_tiles[(uint16_t)40u << 4],
                    UI_TILE_TRAVEL_LABEL_COUNT);
    tp_stream_tiles(UI_TILE_TRAVEL_BOARD_BASE,
                    &s_travel_chrome_tiles[(uint16_t)50u << 4],
                    UI_TILE_TRAVEL_BOARD_COUNT);
    tp_stream_tiles(UI_TILE_TRAVEL_SIGN_BASE,
                    &s_travel_chrome_tiles[(uint16_t)70u << 4],
                    UI_TILE_TRAVEL_SIGN_COUNT);
    tp_stream_tiles(UI_TILE_BUTTON_START_1, s_travel_start_tiles, 3u);
    tp_stream_tiles(UI_TILE_TRAVEL_ARROW, s_travel_arrow_tile, 1u);
    tp_stream_arrow_obj();
    if (g_is_cgb) {
        OCPS_REG = (uint8_t)(0x80u | (TRAVEL_CLOCK_OBJ_PAL << 3));
        for (i = 0; i < 8; i++) {
            BANKED_VRAM_WRITE(&OCPD_REG, s_travel_obj_pal[i]);
        }
    }
}

/* Shared paint scratch lives in travel.c (g_tp_*, one set for both
 * bank-16 paint TUs). */

/* Journey CRAM slots the scenery strips program (slots 3/4/5/6/7). */
const uint8_t g_tp_strip_slots[5] = { 3, 4, 5, 6, 7 };

/* Compact 2D chrome button layouts (TCHROME_* indices, 1 byte/cell).
 * The morning menu stamps HUNT / STUDY / RAID (icon + R/AI/D letter
 * tiles: the sheet's old REST art now spells RAID) plus the wide
 * MARCH button; the cursor cell highlights the selected row's
 * button (tile 8) and rests as border (tile 7). */
static const uint8_t s_hunt_tiles[20] = {
     0,  1,  1,  1,  2,
     3,  4, 10,  4,  5,
     3, 14, 15, 16,  5,
     6,  7, CHROME_CURSOR_CELL, 7, 9
};

static const uint8_t s_raid_tiles[20] = {
     0,  1,  1,  1,  2,
     3,  4, 11,  4,  5,
     3, 17, 18, 19,  5,
     6,  7, CHROME_CURSOR_CELL, 7, 9
};

static const uint8_t s_study_tiles[24] = {
     0,  1,  1,  1,  1,  2,
     3,  4, 12, 13,  4,  5,
     3, 20, 21, 22, 23,  5,
     6,  7, CHROME_CURSOR_CELL, 7, 7, 9
};

static const uint8_t s_continue_tiles[24] = {
     0,  1,  1,  1,  1,  1,  1,  2,
     3, 24, 25, 26, 27, 28,  4,  5,
     6,  7,  7, CHROME_CURSOR_CELL,  7,  7,  7,  9
};

/* Decimal, subtraction only (no / or % in banked bodies). */
static uint8_t tp_u16(uint16_t v, char *dst)
{
    static const uint16_t places[] = { 10000, 1000, 100, 10, 1 };
    uint8_t n;
    uint8_t i;
    uint8_t started;
    uint8_t d;
    n = 0;
    started = 0;
    for (i = 0; i < 5; i++) {
        d = 0;
        while (v >= places[i]) {
            v = (uint16_t)(v - places[i]);
            d++;
        }
        if (d != 0 || started != 0 || i == 4) {
            dst[n++] = (char)('0' + d);
            started = 1;
        }
    }
    dst[n] = '\0';
    return n;
}

void tp_putc(char ch)
{
    if (g_tp_n < 20) g_tp_line[g_tp_n++] = ch;
}

void tp_puts(const char *s)
{
    if (!s) return;
    while (*s != '\0' && g_tp_n < 20) {
        g_tp_line[g_tp_n++] = *s++;
    }
}

void tp_put_u16(uint16_t v)
{
    char num[6];
    tp_u16(v, num);
    tp_puts(num);
}

void tp_sync_write(volatile uint8_t *dst, uint8_t tile)
{
    BANKED_VRAM_WRITE(dst, tile);
}

/* CGB-only VRAM bank-1 attribute write (on DMG VBK_REG is ignored and
 * writing to 0x9800+ would overwrite the tilemap itself). */
void tp_attr_write(volatile uint8_t *dst, uint8_t attr)
{
    if (!g_is_cgb) return;
    VBK_REG = 1;
    tp_sync_write(dst, attr);
    VBK_REG = 0;
}

/* CRAM slot per chrome tile: 0 box/labels/icons/supplies/weather
 * (shared with text), 1 floors, 2 markers (supplies/pointer/sun/rain/
 * labels are all travel1 brown-on-white, like the box chrome). */
static uint8_t tp_chrome_slot(uint8_t idx)
{
    if (idx >= 36) return 0;
    if (idx >= 32) return 2;
    if (idx >= 29) return 1;
    return 0;
}

void tp_blank_span(uint8_t x0, uint8_t x1, uint8_t y)
{
    uint8_t x;
    uint8_t old;
    g_tp_row_used[y] = 1;
    VBK_REG = 0;
    g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x0);
    g_tp_buf = &g_ui_screen_buf[y][x0];
    for (x = x0; x < x1; x++) {
        old = (uint8_t)*g_tp_buf;
        if (old != (uint8_t)' ') {
            tp_sync_write(g_tp_dst, ui_font_tile_base);
            *g_tp_buf = ' ';
            if (old >= 0x80u) {
                tp_attr_write(g_tp_dst, 0);
            }
        }
        g_tp_dst++;
        g_tp_buf++;
    }
}


/* Stamp a w x h grid of chrome indices via tp_cell (same marks,
 * attrs, and diff-skip; the cursor cell highlights when selected). */
static void tp_chrome_box(uint8_t x0, uint8_t y0, uint8_t w, uint8_t h,
                          const uint8_t *tiles, uint8_t selected)
{
    uint8_t r;
    uint8_t c;
    uint8_t idx;
    for (r = 0; r < h; r++) {
        for (c = 0; c < w; c++) {
            idx = *tiles++;
            if (idx == CHROME_CURSOR_CELL) {
                idx = selected ? 8u : 7u;
            }
            tp_cell((uint8_t)(x0 + c), (uint8_t)(y0 + r), idx);
        }
    }
}

/* Single chrome/label/board cell stamp (four VRAM windows: 0-39 at
 * 208-247, 40-49 at 198-207, 50-69 at 158-177, 70-83 at 181-194).
 * Mark 0x80+idx (0x80..0xD3) keeps diff-skip unique per tile. */
void tp_cell(uint8_t x, uint8_t y, uint8_t idx)
{
    uint8_t tile;
    char mark;
    if (y >= 18 || x >= 20) return;
    g_tp_row_used[y] = 1;
    mark = (char)(0x80u + idx);
    if (idx >= 70) {
        tile = (uint8_t)(UI_TILE_TRAVEL_SIGN_BASE + (uint8_t)(idx - 70));
    } else if (idx >= 50) {
        tile = (uint8_t)(UI_TILE_TRAVEL_BOARD_BASE + (uint8_t)(idx - 50));
    } else if (idx >= 40) {
        tile = (uint8_t)(UI_TILE_TRAVEL_LABEL_BASE + (uint8_t)(idx - 40));
    } else {
        tile = (uint8_t)(UI_TILE_TRAVEL_CHROME_BASE + idx);
    }
    VBK_REG = 0;
    g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
    g_tp_buf = &g_ui_screen_buf[y][x];
    if (*g_tp_buf != mark) {
        tp_sync_write(g_tp_dst, tile);
        *g_tp_buf = mark;
        tp_attr_write(g_tp_dst, tp_chrome_slot(idx));
    }
}

/* Stamp an arbitrary non-ASCII VRAM tile with explicit mark (>= 0x80)
 * and CGB palette slot (used for START pill, arrow, and heart). */
void tp_raw_tile(uint8_t x, uint8_t y, uint8_t vram_tile, char mark, uint8_t pal)
{
    if (y >= 18 || x >= 20) return;
    g_tp_row_used[y] = 1;
    VBK_REG = 0;
    g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
    g_tp_buf = &g_ui_screen_buf[y][x];
    if (*g_tp_buf != mark) {
        tp_sync_write(g_tp_dst, vram_tile);
        *g_tp_buf = mark;
        tp_attr_write(g_tp_dst, pal);
    }
}

/* Single font char cell with diff-skip (marks stay ASCII text). */
void tp_digit(uint8_t x, uint8_t y, char ch)
{
    uint8_t old;
    if (y >= 18 || x >= 20) return;
    g_tp_row_used[y] = 1;
    VBK_REG = 0;
    g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
    g_tp_buf = &g_ui_screen_buf[y][x];
    old = (uint8_t)*g_tp_buf;
    if (old != (uint8_t)ch) {
        tp_sync_write(g_tp_dst, (uint8_t)(ui_font_tile_base + (uint8_t)(ch - ' ')));
        *g_tp_buf = ch;
        if (old >= 0x80u) {
            tp_attr_write(g_tp_dst, 0);
        }
    }
}

/* Two zero-padded digits (cap 99, subtraction only, no / or %). */
static void tp_two_digits(uint8_t x, uint8_t y, uint8_t v)
{
    uint8_t tens;
    tens = 0;
    if (v > 99) v = 99;
    while (v >= 10) {
        v = (uint8_t)(v - 10);
        tens++;
    }
    tp_digit(x, y, (char)('0' + tens));
    tp_digit((uint8_t)(x + 1), y, (char)('0' + v));
}

/* Ground row (row 4): cols 2-17 forest-floor icons 29/30/31, outer cols blank. */
static void tp_wash_ground(void)
{
    uint8_t x;
    uint8_t f;
    uint8_t idx;
    char mark;
    tp_blank_span(0, 2, 4);
    VBK_REG = 0;
    g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)4 << 5) + 2);
    g_tp_buf = &g_ui_screen_buf[4][2];
    f = 0;
    for (x = 2; x < 18; x++) {
        idx = (uint8_t)(TCHROME_FOREST_FLOOR_ICON_1 + f);
        mark = (char)(0x80u + idx);
        if (*g_tp_buf != mark) {
            tp_sync_write(g_tp_dst, (uint8_t)(UI_TILE_TRAVEL_CHROME_BASE + idx));
            *g_tp_buf = mark;
            tp_attr_write(g_tp_dst, 1);
        }
        g_tp_dst++;
        g_tp_buf++;
        f = (f == 2) ? 0 : (uint8_t)(f + 1);
    }
    tp_blank_span(18, 20, 4);
}

/* Progress markers (row 5, cols 2-17): start dot, unconsumed white
 * checkpoints, end flag.  Consumed dots vanish (empty tile 33). */
static uint8_t tp_marker_dot(uint8_t x)
{
    uint8_t i;
    for (i = g_travel_camp; i < g_travel_mcount; i++) {
        if (g_travel_mpos[i] == x) return TCHROME_STEP_MARKER_BROWN_TOP;
    }
    return TCHROME_BLACK_EMPTY_BROWN_TOP;
}

static void tp_markers(void)
{
    uint8_t x;
    uint8_t idx;
    char mark;
    g_tp_row_used[5] = 1;
    VBK_REG = 0;
    g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)5 << 5) + 2);
    g_tp_buf = &g_ui_screen_buf[5][2];
    for (x = 2; x < 18; x++) {
        if (x == 2) {
            idx = TCHROME_START_MARKER_BROWN_TOP;
        } else if (x == 17) {
            idx = TCHROME_ENDING_FLAG_MARKER_BROWN_TOP;
        } else {
            idx = tp_marker_dot(x);
        }
        mark = (char)(0x80u + idx);
        if (*g_tp_buf != mark) {
            tp_sync_write(g_tp_dst, (uint8_t)(UI_TILE_TRAVEL_CHROME_BASE + idx));
            *g_tp_buf = mark;
            tp_attr_write(g_tp_dst, 2);
        }
        g_tp_dst++;
        g_tp_buf++;
    }
}

/* Route CRAM ramps from WRAM staging (first entry / battle return).
 * The shared tile pool is streamed by the bank-14 chrome loader
 * (same bank as the tables); only the active route's ramps live here. */
void tp_strip_load(void)
{
    uint8_t i;
    uint8_t c;
    if (!g_travel_strip_valid) return;
    for (i = 0; i < 5; i++) {
        BCPS_REG = (uint8_t)(0x80 | (g_tp_strip_slots[i] << 3));
        for (c = 0; c < 8; c++) {
            tp_sync_write(&BCPD_REG, g_travel_strip_ramps[(uint8_t)((uint8_t)(i << 3) + c)]);
        }
    }
}

/* Stamp the route strip over rows 2-3 (cols 2-17); mark 0xE0+tile. */
static void tp_strip_cells(void)
{
    uint8_t r;
    uint8_t c;
    uint8_t i;
    uint8_t pal;
    uint8_t tile;
    char mark;
    if (!g_travel_strip_valid) return;
    i = 0;
    for (r = 2; r < 4; r++) {
        g_tp_row_used[r] = 1;
        VBK_REG = 0;
        g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)r << 5) + 2);
        g_tp_buf = &g_ui_screen_buf[r][2];
        for (c = 0; c < 16; c++) {
            pal = g_travel_strip_pals[i];
            if (pal <= 4) {
                tile = g_travel_strip_cells[i];
                mark = (char)(0xE0u + tile);
                if (*g_tp_buf != mark) {
                    tp_sync_write(g_tp_dst, (uint8_t)(TP_STRIP_VRAM_BASE + tile));
                    *g_tp_buf = mark;
                    tp_attr_write(g_tp_dst, g_tp_strip_slots[pal]);
                }
            }
            g_tp_dst++;
            g_tp_buf++;
            i++;
        }
    }
}

/* Diff-skipping text row with space padding.  Only clears VBK=1 attr to 0
 * when overwriting a non-ASCII chrome/strip tile (>=0x80), keeping text-on-
 * text updates single-write fast while fixing palette bleed on view switch. */
void tp_text(uint8_t x, uint8_t y, const char *text, uint8_t max_chars)
{
    uint8_t i;
    char ch;
    uint8_t old;
    uint8_t ended;
    if (y >= 18 || x >= 20) return;
    g_tp_row_used[y] = 1;
    if ((uint8_t)(x + max_chars) > 20) max_chars = (uint8_t)(20 - x);
    VBK_REG = 0;
    ended = (text == NULL);
    g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
    g_tp_buf = &g_ui_screen_buf[y][x];
    for (i = 0; i < max_chars; i++) {
        if (!ended) {
            ch = text[i];
            if (ch == '\0') {
                ended = 1;
                ch = ' ';
            }
        } else {
            ch = ' ';
        }
        old = (uint8_t)*g_tp_buf;
        if (old != (uint8_t)ch) {
            tp_sync_write(g_tp_dst, (uint8_t)(ui_font_tile_base + (uint8_t)(ch - ' ')));
            *g_tp_buf = ch;
            if (old >= 0x80u) {
                tp_attr_write(g_tp_dst, 0);
            }
        }
        g_tp_dst++;
        g_tp_buf++;
    }
}

void tp_line_done(uint8_t y)
{
    g_tp_line[g_tp_n] = '\0';
    tp_text(0, y, g_tp_line, 20);
}

/* First-entry full clear (LCD off). */
void tp_frame_clear(void)
{
    uint8_t x;
    uint8_t y;
    volatile uint8_t *v;
    VBK_REG = 0;
    for (y = 0; y < 18; y++) {
        v = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5));
        for (x = 0; x < 20; x++) {
            tp_sync_write(&v[x], ui_font_tile_base);
            g_ui_screen_buf[y][x] = ' ';
        }
        g_ui_screen_buf[y][20] = '\0';
    }
}

/* First-entry full clear + centered title (LCD off). */
static void tp_frame_init(const char *title)
{
    uint8_t len;
    tp_frame_clear();
    len = 0;
    if (title) {
        while (title[len] != '\0' && len < 20) len++;
    }
    tp_text((uint8_t)((20 - len) >> 1), 0, title, 20);
}

/* Two-icon weather map (the sheet holds sun + rain only): CLEAR/HEAT
 * read as sun, everything else as rain, NONE as blank.  A new tile
 * batch (storm/heat/cold/wind/snow/fog) upgrades this table only. */
uint8_t tp_wx_icon(uint8_t w)
{
    if (w == TRAVEL_WEATHER_NONE || w >= TRAVEL_WEATHER_COUNT) return 0xFF;
    if (w == TRAVEL_WEATHER_CLEAR || w == TRAVEL_WEATHER_HEAT) {
        return TCHROME_WEATHER_SUN;
    }
    return TCHROME_WEATHER_RAIN;
}

/* 5-day forecast strip (last-row cols 15-19): today + 4 peeked days.
 * Fixed pointer on slot 0; always shows all 5 slots while travelling. */
static void tp_wx_strip(void)
{
    uint8_t k;
    uint8_t w;
    uint8_t icon;
    if (g_travel_total == 0) {
        tp_blank_span(15, 20, 17);
        return;
    }
    for (k = 0; k < 5; k++) {
        w = (k == 0) ? g_travel_weather : g_travel_wx_future[(uint8_t)(k - 1)];
        icon = tp_wx_icon(w);
        if (icon == 0xFF) {
            tp_blank_span((uint8_t)(15 + k), (uint8_t)(16 + k), 17);
        } else {
            tp_cell((uint8_t)(15 + k), 17, icon);
        }
    }
}

/* Last row (row 17): blank, red heart, HP, gold + G, then the 5-day
 * forecast strip on cols 15-19 (DAYS: moved to the row-6 strip). */
static void tp_lastrow(void)
{
    int16_t gold;
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    if (gold < 0) gold = 0;
    g_tp_row_used[17] = 1;
    VBK_REG = 0;
    g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)17 << 5));
    g_tp_buf = &g_ui_screen_buf[17][0];
    if (*g_tp_buf != ' ') {
        tp_sync_write(g_tp_dst, ui_font_tile_base);
        *g_tp_buf = ' ';
        tp_attr_write(g_tp_dst, 0);
    }
    g_tp_dst++;
    g_tp_buf++;
    if (*g_tp_buf != TP_HEART_MARK) {
        tp_sync_write(g_tp_dst, UI_TILE_TRAVEL_HEART);
        *g_tp_buf = TP_HEART_MARK;
        tp_attr_write(g_tp_dst, 2);
    }
    g_tp_n = 0;
    tp_put_u16(g_game.state.party.members[0].hp);
    tp_puts("  ");
    tp_put_u16((uint16_t)gold);
    tp_putc('G');
    g_tp_line[g_tp_n] = '\0';
    tp_text(2, 17, g_tp_line, 13);
    tp_wx_strip();
}

/* Status strip (row 6): SUPPLIES LEFT NN [crate] DAYS NN.
 * Zero-padded two-digit stock + trip DAYS elapsed (counts up all
 * trip, never the global Convergence counter; "--" before the trip
 * starts).  The stock digits blink red (slot 2) when empty. */
static void tp_status_icons(void)
{
    int16_t prov;
    int16_t day;
    uint8_t warn;
    prov = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
    if (prov < 0) prov = 0;
    if (prov > 99) prov = 99;
    day = (int16_t)g_travel_trip_days;
    if (day > 99) day = 99;
    g_travel_warn = (prov == 0) ? 1 : 0;
    tp_blank_span(0, 2, 6);
    tp_cell(2, 6, TCHROME_S_ICON);
    tp_cell(3, 6, TCHROME_UP_ICON);
    tp_cell(4, 6, TCHROME_PL_ICON);
    tp_cell(5, 6, TCHROME_IES_ICON);
    tp_cell(6, 6, TCHROME_LE_ICON);
    tp_cell(7, 6, TCHROME_FT_ICON);
    tp_two_digits(8, 6, (uint8_t)prov);
    tp_cell(10, 6, TCHROME_SUPPLIES_ICON);
    tp_blank_span(11, 12, 6);
    tp_cell(12, 6, TCHROME_DA_ICON);
    tp_cell(13, 6, TCHROME_YS_ICON);
    tp_blank_span(14, 16, 6);
    if (g_travel_total == 0) {
        tp_digit(16, 6, '-');
        tp_digit(17, 6, '-');
    } else {
        tp_two_digits(16, 6, (uint8_t)day);
    }
    tp_blank_span(18, 20, 6);
    warn = (uint8_t)(prov == 0 && (((uint8_t)g_game.frame & 16u) != 0));
    tp_attr_write((volatile uint8_t *)(0x9800 + ((uint16_t)6 << 5) + 8),
                  (uint8_t)(warn ? 2 : 0));
    tp_attr_write((volatile uint8_t *)(0x9800 + ((uint16_t)6 << 5) + 9),
                  (uint8_t)(warn ? 2 : 0));
}

/* Step cost (row 8): the effective per-day rate, baked by the
 * bank-11 forecast peek every frame from the same helper as the burn
 * path -- the row can never disagree with what steps actually burn.
 * When the right-edge time-of-day gauge is active, col 19 holds the
 * sun icon instead of a blank. */
static void tp_cost_rate(uint8_t show_gauge)
{
    int16_t rate;
    rate = (int16_t)g_travel_wrate;
    if (rate > 9) rate = 9;
    tp_blank_span(0, 8, 8);
    tp_digit(8, 8, (char)('0' + (uint8_t)rate));
    tp_cell(9, 8, TCHROME_SUPPLIES_ICON);
    tp_cell(10, 8, TCHROME_SLASH_D_ICON);
    tp_cell(11, 8, TCHROME_AY_ICON);
    tp_blank_span(12, show_gauge ? 19u : 20u, 8);
}

/* Right-edge vertical day/night time-of-day gauge (col 19, rows 8-15):
 * sun icon at top (dawn), 6-tile vertical track (TCHROME_BOX_L, 1px
 * centered at x=156), moon icon at bottom (nightfall).  The sliding
 * arrow sprite rides on shadow_OAM[TRAVEL_CLOCK_SPRITE_NUM] beside it. */
static void tp_clock_gauge(void)
{
    uint8_t r;
    tp_cell(19, 8, TCHROME_WEATHER_SUN);
    for (r = 9; r <= 14; r++) {
        tp_cell(19, r, TCHROME_BOX_L);
    }
    tp_cell(19, 15, TCHROME_MOON_ICON);
}

/* Forecast pointer (row 16): fixed on slot 0 (col 15) under today;
 * blank row before the trip starts (total == 0). */
static void tp_wx_pointer(void)
{
    uint8_t k;
    g_tp_row_used[16] = 1;
    if (g_travel_total == 0) {
        tp_text(0, 16, "", 20);
        return;
    }
    tp_blank_span(0, 15, 16);
    for (k = 0; k < 5; k++) {
        if (k == 0) {
            tp_cell((uint8_t)(15 + k), 16, TCHROME_WEATHER_POINTER);
        } else {
            tp_blank_span((uint8_t)(15 + k), (uint8_t)(16 + k), 16);
        }
    }
}

/* Append signed delta "+15G" / "-2P" with a unit char. */
static void tp_delta_part(int16_t v, char unit)
{
    uint16_t mag;
    if (v == 0) return;
    if (g_tp_n != 0) tp_putc(' ');
    if (v < 0) {
        tp_putc('-');
        mag = (uint16_t)(0 - v);
    } else {
        tp_putc('+');
        mag = (uint16_t)v;
    }
    tp_put_u16(mag);
    tp_putc(unit);
}

/* Append signed delta with pluralized word ("+1 STEP", "-2 STEPS", "+1 DAY"). */
static void tp_delta_unit(int16_t v, const char *word)
{
    uint16_t mag;
    if (v == 0) return;
    if (g_tp_n != 0) tp_putc(' ');
    if (v < 0) {
        tp_putc('-');
        mag = (uint16_t)(0 - v);
    } else {
        tp_putc('+');
        mag = (uint16_t)v;
    }
    tp_put_u16(mag);
    tp_puts(word);
    if (mag != 1) tp_putc('S');
}

/* Format any choice outcome's non-zero numeric deltas on row 11. */
static void tp_outcome(const TravelOutcome *o)
{
    int16_t hp;
    int16_t steps;
    hp = (int16_t)((int16_t)o->heal - (int16_t)o->hurt);
    steps = (int16_t)((int16_t)o->delay - (int16_t)o->save);
    g_tp_n = 0;
    tp_delta_part(o->gold, 'G');
    tp_delta_part(o->prov, 'P');
    if (hp != 0) {
        tp_delta_part(hp, 'H');
        tp_putc('P');
    }
    tp_delta_unit(steps, " HOUR");
    tp_delta_unit(o->days, " DAY");
    tp_line_done(11);
}

/* "> HELP IGNORE" / "  HELP>IGNORE". */
static void tp_options(const TravelEvent *e)
{
    g_tp_n = 0;
    tp_putc((g_travel_choice == 0) ? '>' : ' ');
    tp_putc(' ');
    tp_puts(e->opt_label[0]);
    tp_putc((g_travel_choice == 0) ? ' ' : '>');
    tp_puts(e->opt_label[1]);
    tp_line_done(11);
}

/* "+8G LOOT!" / "+8G +3P LOOT!". */
static void tp_loot(const TravelEvent *e)
{
    g_tp_n = 0;
    tp_putc('+');
    tp_put_u16((uint16_t)e->victory_gold);
    tp_putc('G');
    if (e->victory_provisions > 0) {
        tp_puts(" +");
        tp_put_u16((uint16_t)e->victory_provisions);
        tp_putc('P');
    }
    tp_puts(" LOOT!");
    tp_line_done(9);
}

/* Flush g_tp_line to cols 0..18, leaving col 19 free for the right-edge
 * time-of-day gauge (no diff-skip flicker on col 19). */
static void tp_line_done_narrow(uint8_t y)
{
    g_tp_line[g_tp_n] = '\0';
    tp_text(0, y, g_tp_line, 19);
}

/* Camp decision-menu day ticks (duplicates the bank-17 helper:
 * banks cannot share code). */
static uint8_t tp_camp_dayticks(void)
{
    if (g_travel_weather == TRAVEL_WEATHER_SNOW) {
        return TRAVEL_SNOW_DAY_TICKS;
    }
    return TRAVEL_DAY_TICKS;
}

/* Outing availability: tick + cost fits before nightfall (wrap-safe). */
static uint8_t tp_camp_fits(uint8_t cost)
{
    uint8_t dt;
    dt = tp_camp_dayticks();
    return (uint8_t)(g_travel_tick <= dt &&
                     (uint8_t)(dt - g_travel_tick) >= cost);
}

static void tp_menu_row(uint8_t y, uint8_t selected, const char *label)
{
    g_tp_n = 0;
    tp_putc(selected ? '>' : ' ');
    tp_putc(' ');
    tp_puts(label);
    tp_line_done_narrow(y);
}

/* Marker camp decision menu: SLEEP (stay the night) always; HUNT and
 * STUDY rows appear while the clock fits them before nightfall;
 * trading posts add the PROV row (quantity via LEFT/RIGHT, bulk buy
 * at the route price); CONTINUE marches on at once.  Cols 0-18 only
 * so the right-edge time-of-day gauge stays on col 19; trader messages
 * share row 16's left half (clear of the forecast pointer at 15+). */
static void tp_camp_menu(void)
{
    uint8_t qty;
    uint8_t i;
    uint16_t total;
    tp_text(0, 9, g_travel_merchant ? "CAMP - TRADER" : "CAMP", 19);
    tp_menu_row(10, (uint8_t)(g_travel_choice == TRAVEL_CAMP_SLEEP), "SLEEP");
    if (tp_camp_fits(TRAVEL_MORNING_HUNT_TICKS)) {
        tp_menu_row(11, (uint8_t)(g_travel_choice == TRAVEL_CAMP_HUNT), "HUNT");
    } else {
        tp_text(0, 11, "", 19);
    }
    if (tp_camp_fits(TRAVEL_MORNING_STUDY_TICKS)) {
        tp_menu_row(12, (uint8_t)(g_travel_choice == TRAVEL_CAMP_STUDY), "STUDY");
    } else {
        tp_text(0, 12, "", 19);
    }
    if (g_travel_merchant) {
        qty = g_travel_qty;
        if (qty < 1) qty = 1;
        if (qty > 99) qty = 99;
        total = 0;
        for (i = 0; i < qty; i++) {
            total = (uint16_t)(total + (uint16_t)s_route.provisions_price);
        }
        g_tp_n = 0;
        tp_putc((g_travel_choice == TRAVEL_CAMP_PROV) ? '>' : ' ');
        tp_putc(' ');
        tp_puts("PROV x");
        tp_put_u16((uint16_t)qty);
        tp_putc(' ');
        tp_put_u16(total);
        tp_putc('G');
        tp_line_done_narrow(13);
    } else {
        tp_text(0, 13, "", 19);
    }
    tp_menu_row(14, (uint8_t)(g_travel_choice == TRAVEL_CAMP_CONTINUE), "CONTINUE");
    if (g_travel_merchant) {
        g_tp_n = 0;
        if (g_travel_shop_msg == TRAVEL_SHOP_MSG_BOUGHT) {
            tp_puts("BOUGHT!");
        } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_POOR) {
            tp_puts("NEED GOLD!");
        } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_FULL) {
            tp_puts("FULL!");
        } else {
            tp_put_u16((uint16_t)s_route.provisions_price);
            tp_puts("G EACH");
        }
        g_tp_line[g_tp_n] = '\0';
        tp_text(0, 16, g_tp_line, 13);
    } else {
        tp_text(0, 16, "", 13);
    }
}

/* Night choice: the sun went down mid-leg.  Row 10 carries the
 * remaining marker hours (X = ticks left); row 12 toggles PRESS ON
 * (march through the dark) / MAKE CAMP (rough sleep on the spot). */
static void tp_night_menu(void)
{
    tp_text(0, 9, "THE SUN IS DOWN.", 19);
    g_tp_n = 0;
    tp_put_u16((uint16_t)g_travel_mdist);
    tp_puts((g_travel_mdist == 1) ? " MORE HOUR." : " MORE HOURS.");
    tp_line_done_narrow(10);
    g_tp_n = 0;
    tp_putc((g_travel_choice == TRAVEL_NIGHTOPT_PRESS) ? '>' : ' ');
    tp_puts("PRESS ON");
    tp_putc((g_travel_choice == TRAVEL_NIGHTOPT_PRESS) ? ' ' : '>');
    tp_puts("MAKE CAMP");
    tp_line_done_narrow(12);
}

/* Dawn menu: HUNT / STUDY / RAID chrome buttons (rows 9-12) plus
 * the wide MARCH button (rows 13-15); the cursor cell highlights
 * the selected button.  Col 19 stays free for the time-of-day gauge. */
static void tp_morning_menu(void)
{
    uint8_t y;
    for (y = 9; y <= 12; y++) {
        tp_blank_span(0, 2, y);
        tp_blank_span(18, 19, y);
    }
    tp_chrome_box(2, 9, 5, 4, s_hunt_tiles,
                  (uint8_t)(g_travel_choice == TRAVEL_MORNING_HUNT));
    tp_chrome_box(7, 9, 6, 4, s_study_tiles,
                  (uint8_t)(g_travel_choice == TRAVEL_MORNING_STUDY));
    tp_chrome_box(13, 9, 5, 4, s_raid_tiles,
                  (uint8_t)(g_travel_choice == TRAVEL_MORNING_RAID));
    for (y = 13; y <= 15; y++) {
        tp_blank_span(0, 6, y);
        tp_blank_span(14, 19, y);
    }
    tp_chrome_box(6, 13, 8, 3, s_continue_tiles,
                  (uint8_t)(g_travel_choice == TRAVEL_MORNING_MARCH));
}

static void tp_message_view(const TravelEvent *e)
{
    const TravelOutcome *o;
    uint8_t is_opt1;
    if (g_travel_msg == TRAVEL_MSG_HELPED || g_travel_msg == TRAVEL_MSG_IGNORED) {
        is_opt1 = (uint8_t)(g_travel_msg == TRAVEL_MSG_HELPED);
        if (g_travel_failed) {
            o = is_opt1 ? &s_event_fail.opt[0] : &s_event_fail.opt[1];
        } else {
            o = is_opt1 ? &e->opt_ok[0] : &e->opt_ok[1];
        }
        tp_text(0, 9, o->text, 20);
        tp_outcome(o);
    } else if (g_travel_msg == TRAVEL_MSG_WON) {
        tp_loot(e);
        if (e->victory_days > 0) {
            g_tp_n = 0;
            tp_delta_unit((int16_t)e->victory_days, " DAY");
            tp_line_done(11);
        }
    } else if (g_travel_msg == TRAVEL_MSG_HUNTED) {
        tp_text(0, 9, "YOU HUNT DEER.", 20);
        g_tp_n = 0;
        tp_putc('+');
        tp_put_u16(g_travel_amount);
        tp_puts(" PROV");
        tp_line_done(11);
    } else if (g_travel_msg == TRAVEL_MSG_HUNT_HURT) {
        tp_text(0, 9, "INJURED WITH KNIFE!", 20);
        if (g_travel_amount > 0) {
            g_tp_n = 0;
            tp_putc('-');
            tp_put_u16(g_travel_amount);
            tp_puts(" HP");
            tp_line_done(11);
        }
    } else if (g_travel_msg == TRAVEL_MSG_CAMPED) {
        tp_text(0, 9, "YOU REACHED A SAFE", 20);
        tp_text(0, 10, "CAMP.", 20);
    } else if (g_travel_msg == TRAVEL_MSG_WAKE) {
        tp_text(0, 9, "YOU WAKE UP.", 20);
        tp_text(0, 10, "WHAT WILL YOU DO?", 20);
    } else if (g_travel_msg == TRAVEL_MSG_FAINTED) {
        if (g_travel_faint == TRAVEL_FAINT_SAFE) {
            tp_text(0, 9, "YOU FAINT...", 20);
            tp_text(0, 11, "WOKE AT DEST. LUCKY!", 20);
        } else if (g_travel_faint == TRAVEL_FAINT_ROBBED) {
            tp_text(0, 9, "YOU FAINT...", 20);
            tp_text(0, 11, "ROBBED ON THE ROAD.", 20);
        } else if (g_travel_faint == TRAVEL_FAINT_ORIGIN) {
            tp_text(0, 9, "YOU FAINT...", 20);
            tp_text(0, 11, "DRAGGED BACK HOME.", 20);
        } else {
            tp_text(0, 9, "KOBOLDS TOOK YOU.", 20);
            tp_text(0, 11, "ESCAPE THE CAMP!", 20);
        }
    } else if (g_travel_msg == TRAVEL_MSG_STUDIED) {
        tp_text(0, 9, "YOU STUDY MAP.", 20);
        if (g_travel_amount == 0) {
            tp_text(0, 11, "NO SHORTCUT.", 20);
        } else {
            g_tp_n = 0;
            tp_delta_unit((int16_t)(0 - (int16_t)g_travel_amount), " HOUR");
            tp_line_done(11);
        }
    } else if (g_travel_msg == TRAVEL_MSG_BROKE) {
        /* Gear broke on the road (g_travel_broken bits, latched by the
         * wear step as items were removed): one line per lost slot so
         * the hero knows what to re-buy.  Slot labels, not materials:
         * the names blob lives in bank 15, unreadable from here.
         * Compacted onto consecutive rows from row 10; remaining rows
         * through 12 paint blank so diff-skip never leaves stale map
         * text behind. */
        uint8_t row = 10;
        tp_text(0, 9, "DESTINATION!", 20);
        if ((g_travel_broken & TRAVEL_BROKEN_BOOTS) != 0) {
            tp_text(0, row++, "YOUR BOOTS BROKE!", 20);
        }
        if ((g_travel_broken & TRAVEL_BROKEN_UMBRELLA) != 0) {
            tp_text(0, row++, "YOUR UMBRELLA BROKE!", 20);
        }
        if ((g_travel_broken & TRAVEL_BROKEN_LANTERN) != 0) {
            tp_text(0, row++, "YOUR LANTERN BROKE!", 20);
        }
        while (row <= 12) {
            tp_text(0, row++, "", 20);
        }
    }
    tp_text(0, 13, "[A] CONTINUE", 20);
}

static uint8_t tp_current_view(const TravelEvent *e)
{
    if (g_travel_phase <= TRAVEL_PHASE_SHOP) return TRAVEL_VIEW_SUPPLY;
    if (g_travel_msg != TRAVEL_MSG_NONE) return TRAVEL_VIEW_MSG;
    if (g_travel_event == TRAVEL_EVENT_NONE) {
        if (g_travel_phase == TRAVEL_PHASE_MARCHING ||
            g_travel_phase == TRAVEL_PHASE_NIGHT_PRESS) {
            return TRAVEL_VIEW_MARCHING;
        }
        if (g_travel_phase == TRAVEL_PHASE_NIGHT_CHOICE) return TRAVEL_VIEW_NIGHT;
        if (g_travel_phase == TRAVEL_PHASE_MORNING) return TRAVEL_VIEW_MORNING;
        return TRAVEL_VIEW_CAMP;
    }
    if (e->kind == TRAVEL_EVENT_BATTLE) return TRAVEL_VIEW_AMBUSH;
    if (e->kind == TRAVEL_EVENT_RUINS) return TRAVEL_VIEW_RUINS;
    return TRAVEL_VIEW_HELP;
}

/* No-arg dispatch body: reads same_screen in g_bk_byte_a and staged
 * travel state straight from WRAM. */
void travel_paint_banked(void)
{
    const TravelEvent *e;
    uint8_t same_screen;
    uint8_t view;
    uint8_t show_gauge;
    uint8_t y;
    same_screen = g_bk_byte_a;
    e = &s_event;
    for (y = 0; y < 18; y++) {
        g_tp_row_used[y] = 0;
    }
    view = tp_current_view(e);
    show_gauge = (uint8_t)(g_travel_total > 0 &&
                           (view == TRAVEL_VIEW_MORNING ||
                            view == TRAVEL_VIEW_MARCHING ||
                            view == TRAVEL_VIEW_CAMP ||
                            view == TRAVEL_VIEW_NIGHT));
    if (!same_screen) {
        tp_chrome_tiles_load();
        tp_frame_init("TRAVELING...");
        tp_strip_load();
    } else {
        g_tp_row_used[0] = 1;
        g_tp_row_used[1] = 1;
    }
    /* The supply shop paints from bank 16: the fixed wrapper dispatches
     * there when g_travel_phase <= TRAVEL_PHASE_SHOP. */
    tp_strip_cells();
    tp_wash_ground();
    tp_markers();
    tp_status_icons();
    tp_lastrow();
    /* Pointer row first: the camp message shares row 16's left half
     * (cols 0-12, clear of the pointer at 15+) and must stamp after
     * the row-16 blank.  All other views use disjoint rows. */
    tp_wx_pointer();
    tp_cost_rate(show_gauge);
    if (view == TRAVEL_VIEW_MORNING) {
        tp_morning_menu();
    } else if (view == TRAVEL_VIEW_NIGHT) {
        tp_night_menu();
    } else if (view == TRAVEL_VIEW_CAMP) {
        tp_camp_menu();
    } else if (view == TRAVEL_VIEW_MARCHING) {
        /* Open road: rows 9-15 stay blank on cols 0-18 beside the gauge. */
    } else if (view == TRAVEL_VIEW_AMBUSH) {
        tp_text(0, 9, e->text, 20);
        tp_text(0, 11, "[A] FIGHT", 20);
    } else if (view == TRAVEL_VIEW_HELP) {
        tp_text(0, 9, e->text, 20);
        tp_options(e);
    } else if (view == TRAVEL_VIEW_RUINS) {
        tp_text(0, 9,  "You spot ruins in", 20);
        tp_text(0, 10, "the distance...", 20);
        tp_text(0, 11, "explore them?", 20);
        tp_text(0, 12, (g_travel_choice == 0) ? ">EXPLORE IGNORE" : " EXPLORE>IGNORE", 20);
    } else {
        tp_message_view(e);
    }
    if (same_screen) {
        for (y = 2; y < 18; y++) {
            if (!g_tp_row_used[y]) {
                tp_text(0, y, "", (show_gauge && y >= 8 && y <= 15) ? 19u : 20u);
            }
        }
    }
    if (show_gauge) {
        tp_clock_gauge();
    }
}
