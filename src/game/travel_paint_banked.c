#include "travel.h"
#include "game.h"
#include "screen.h"
#include "banked.h"
#include "ui.h"
#include "rpg/state.h"
#include "game_ids.h"

/* ── Travel-demo journey paint (travel-demo ROM only, bank 13) ─────
 * Owns the whole journey paint behind the thin wrapper in
 * travel_screen.c.  Bank discipline (AGENTS.md 52.11.1/52.11.3):
 * self-contained -- WRAM reads + same-bank art tables, raw VRAM writes
 * via BANKED_VRAM_WRITE.  No fixed-bank calls, no di/ei, no * / %.
 * First entry (same_screen == 0, LCD off) clears VRAM + g_ui_screen_buf;
 * same-screen updates (same_screen == 1, LCD on) diff-skip against
 * g_ui_screen_buf so cursor moves and view switches have zero flash.
 *
 * Performance: hot cell loops advance row pointers (g_tp_dst++/g_tp_buf++)
 * inline instead of recomputing 2D addresses per cell, and text writes
 * only touch VBK=1 when clearing a non-ASCII chrome/strip mark (>=0x80).
 */

#pragma bank 17

#define CHROME_CURSOR_CELL 0xFEu
#define TP_HEART_MARK      ((char)0xBFu)

/* Shared paint scratch lives in travel.c (g_tp_*, one set for both
 * paint banks).  File-static below: only this TU's tables. */
/* Forecast-strip window (rows 16-17): window offset (= done count). */
static uint8_t s_wx_off;

/* Journey CRAM slots the scenery strips program (slots 4/6/7). */
static const uint8_t s_strip_slots[3] = { 4, 6, 7 };

/* Compact 2D chrome button layouts (TCHROME_* indices, 1 byte/cell). */
static const uint8_t s_hunt_tiles[20] = {
     0,  1,  1,  1,  2,
     3,  4, 10,  4,  5,
     3, 14, 15, 16,  5,
     6,  7, CHROME_CURSOR_CELL, 7, 9
};

static const uint8_t s_rest_tiles[20] = {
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
     6,  7,  7,  7,  7,  7,  7,  9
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

static void tp_putc(char ch)
{
    if (g_tp_n < 20) g_tp_line[g_tp_n++] = ch;
}

static void tp_puts(const char *s)
{
    if (!s) return;
    while (*s != '\0' && g_tp_n < 20) {
        g_tp_line[g_tp_n++] = *s++;
    }
}

static void tp_put_u16(uint16_t v)
{
    char num[6];
    tp_u16(v, num);
    tp_puts(num);
}

static void tp_sync_write(volatile uint8_t *dst, uint8_t tile)
{
    BANKED_VRAM_WRITE(dst, tile);
}

/* CGB-only VRAM bank-1 attribute write (on DMG VBK_REG is ignored and
 * writing to 0x9800+ would overwrite the tilemap itself). */
static void tp_attr_write(volatile uint8_t *dst, uint8_t attr)
{
    if (!g_is_cgb) return;
    VBK_REG = 1;
    tp_sync_write(dst, attr);
    VBK_REG = 0;
}

/* CRAM slot per chrome tile: 1 box/labels/icons/supplies/weather,
 * 2 floors, 3 markers (supplies/pointer/sun/rain/labels are all
 * travel1 brown-on-white, like the box chrome). */
static uint8_t tp_chrome_slot(uint8_t idx)
{
    if (idx >= 36) return 1;
    if (idx >= 32) return 3;
    if (idx >= 29) return 2;
    return 1;
}

static void tp_blank_span(uint8_t x0, uint8_t x1, uint8_t y)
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

/* Stamp a w x h grid of chrome indices (buffer mark 0x80+idx). */
static void tp_chrome_box(uint8_t x0, uint8_t y0, uint8_t w, uint8_t h,
                          const uint8_t *tiles, uint8_t selected)
{
    uint8_t r;
    uint8_t c;
    uint8_t idx;
    char mark;
    for (r = 0; r < h; r++) {
        g_tp_row_used[(uint8_t)(y0 + r)] = 1;
        VBK_REG = 0;
        g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)(y0 + r) << 5) + x0);
        g_tp_buf = &g_ui_screen_buf[(uint8_t)(y0 + r)][x0];
        for (c = 0; c < w; c++) {
            idx = *tiles++;
            if (idx == CHROME_CURSOR_CELL) {
                idx = selected ? 8u : 7u;
            }
            mark = (char)(0x80u + idx);
            if (*g_tp_buf != mark) {
                tp_sync_write(g_tp_dst, (uint8_t)(UI_TILE_TRAVEL_CHROME_BASE + idx));
                *g_tp_buf = mark;
                tp_attr_write(g_tp_dst, tp_chrome_slot(idx));
            }
            g_tp_dst++;
            g_tp_buf++;
        }
    }
}

/* Single chrome/label cell stamp (two VRAM windows: chrome 0-39 at
 * UI_TILE_TRAVEL_CHROME_BASE, label slices 40-49 at
 * UI_TILE_TRAVEL_LABEL_BASE).  Mark 0x80+idx keeps diff-skip unique
 * per tile. */
static void tp_cell(uint8_t x, uint8_t y, uint8_t idx)
{
    uint8_t tile;
    char mark;
    if (y >= 18 || x >= 20) return;
    g_tp_row_used[y] = 1;
    mark = (char)(0x80u + idx);
    if (idx >= 40) {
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

/* Single font char cell with diff-skip (marks stay ASCII text). */
static void tp_digit(uint8_t x, uint8_t y, char ch)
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
            tp_attr_write(g_tp_dst, 2);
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
    for (i = g_travel_mdone; i < g_travel_mcount; i++) {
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
            tp_attr_write(g_tp_dst, 3);
        }
        g_tp_dst++;
        g_tp_buf++;
    }
}

/* Route CRAM ramps from WRAM staging (first entry / battle return).
 * The shared tile pool is streamed by the bank-14 chrome loader
 * (same bank as the tables); only the active route's ramps live here. */
static void tp_strip_load(void)
{
    uint8_t i;
    uint8_t c;
    if (!g_travel_strip_valid) return;
    for (i = 0; i < 3; i++) {
        BCPS_REG = (uint8_t)(0x80 | (s_strip_slots[i] << 3));
        for (c = 0; c < 8; c++) {
            tp_sync_write(&BCPD_REG, g_travel_strip_ramps[(uint8_t)((uint8_t)(i << 3) + c)]);
        }
    }
}

/* Stamp the route strip over rows 2-3 (cols 2-17); mark 0xC0+tile. */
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
            if (pal <= 2) {
                tile = g_travel_strip_cells[i];
                mark = (char)(0xC0u + tile);
                if (*g_tp_buf != mark) {
                    tp_sync_write(g_tp_dst, (uint8_t)(TP_STRIP_VRAM_BASE + tile));
                    *g_tp_buf = mark;
                    tp_attr_write(g_tp_dst, s_strip_slots[pal]);
                }
            }
            g_tp_dst++;
            g_tp_buf++;
            i++;
        }
    }
}

static uint8_t s_hero_px;
static uint8_t s_step_from_px;
static uint8_t s_last_step;
static uint8_t s_last_left;

/* Journey progress hero: pixel-by-pixel glide across the whole trip in
 * micro-steps (day/night legs, docs/new-travel-experiment.md).  Trip
 * progress is done/total micro-steps via repeated addition (no *),
 * then the 120px target via repeated subtraction (no /).  Per-frame
 * smoothing toward the target keeps the walk continuous; idle pose
 * whenever paused at camp, ruins, or an event. */
static uint8_t tp_trip_target(void)
{
    uint8_t total_days;
    uint8_t done_days;
    uint8_t leg_total;
    uint16_t total_micro;
    uint16_t done_micro;
    uint8_t i;
    uint8_t target;
    total_days = g_travel_total;
    if (total_days == 0) return 0;
    leg_total = g_travel_leg_total;
    if (leg_total == 0) leg_total = 1;
    done_days = (g_travel_left >= total_days)
        ? 0 : (uint8_t)(total_days - g_travel_left);
    total_micro = 0;
    for (i = 0; i < total_days; i++) {
        total_micro = (uint16_t)(total_micro + leg_total);
    }
    if (total_micro == 0) return 0;
    done_micro = 0;
    for (i = 0; i < done_days; i++) {
        done_micro = (uint16_t)(done_micro + leg_total);
    }
    done_micro = (uint16_t)(done_micro + g_travel_leg_step);
    if (done_micro > total_micro) done_micro = total_micro;
    /* target = floor(120 * done_micro / total_micro): per-micro share
     * plus the leftover, all addition/subtraction (no * or /). */
    {
        uint8_t per;
        uint16_t rem;
        uint16_t tmp;
        uint16_t acc;
        uint16_t tacc;
        per = 0;
        rem = 120u;
        while (rem >= total_micro) {
            rem = (uint16_t)(rem - total_micro);
            per++;
        }
        tacc = 0;
        tmp = done_micro;
        while (tmp > 0) {
            tacc = (uint16_t)(tacc + per);
            tmp--;
        }
        acc = 0;
        tmp = done_micro;
        while (tmp > 0) {
            acc = (uint16_t)(acc + rem);
            if (acc >= total_micro) {
                acc = (uint16_t)(acc - total_micro);
                tacc++;
            }
            tmp--;
        }
        target = (tacc > 120u) ? 120u : (uint8_t)tacc;
    }
    return target;
}

/* Journey progress hero on OAM slot 38 over ground row 4: continuous
 * pixel-by-pixel glide across the whole trip in micro-steps (day/night
 * legs), idle pose whenever paused at camp, ruins, or an event. */
static void tp_progress_hero(uint8_t view, uint8_t fresh)
{
    uint8_t left;
    uint8_t step_target;
    left = g_travel_left;
    step_target = tp_trip_target();
    if (fresh && step_target == 0) {
        s_hero_px = 0;
        s_step_from_px = 0;
        s_last_step = g_travel_leg_step;
        s_last_left = left;
    }
    if (view == TRAVEL_VIEW_CHECKPOINT || view == TRAVEL_VIEW_CAMP) {
        s_hero_px = step_target;
        s_step_from_px = step_target;
        s_last_step = g_travel_leg_step;
        s_last_left = left;
        shadow_OAM[PLAYER_SPRITE_NUM].tile = HERO_IDLE_SPRITE_TILE_ID;
    } else if (view == TRAVEL_VIEW_MARCHING) {
        uint8_t dx;
        uint8_t tick = g_travel_march_tick;
        uint8_t shift = g_travel_slow ? 5u : 4u;
        uint16_t acc = 0;
        uint8_t i;
        if (fresh || g_travel_leg_step != s_last_step ||
            left != s_last_left || tick == 0) {
            s_step_from_px = s_hero_px;
            s_last_step = g_travel_leg_step;
            s_last_left = left;
        }
        if (step_target <= s_step_from_px) {
            s_hero_px = step_target;
            s_step_from_px = step_target;
        } else {
            dx = (uint8_t)(step_target - s_step_from_px);
            for (i = 0; i < dx; i++) {
                acc = (uint16_t)(acc + tick);
            }
            s_hero_px = (uint8_t)(s_step_from_px + (uint8_t)(acc >> shift));
            if (s_hero_px > step_target) s_hero_px = step_target;
        }
        shadow_OAM[PLAYER_SPRITE_NUM].tile =
            (uint8_t)(HERO_DESOLATE_SPRITE_TILE_ID + ((tick >> 2) & 1u));
    } else {
        s_step_from_px = s_hero_px;
        s_last_step = g_travel_leg_step;
        s_last_left = left;
        shadow_OAM[PLAYER_SPRITE_NUM].tile = HERO_IDLE_SPRITE_TILE_ID;
    }
    shadow_OAM[PLAYER_SPRITE_NUM].prop = 0;
    shadow_OAM[PLAYER_SPRITE_NUM].x = (uint8_t)(24u + s_hero_px);
    shadow_OAM[PLAYER_SPRITE_NUM].y = (uint8_t)(4u * 8u + 16u);
}

void travel_hero_step_banked(void)
{
    if (!g_travel_marching || g_travel_event != TRAVEL_EVENT_NONE ||
        g_travel_msg != TRAVEL_MSG_NONE || g_travel_supply) {
        return;
    }
    tp_progress_hero(TRAVEL_VIEW_MARCHING, 0);
}

/* Diff-skipping text row with space padding.  Only clears VBK=1 attr to 0
 * when overwriting a non-ASCII chrome/strip tile (>=0x80), keeping text-on-
 * text updates single-write fast while fixing palette bleed on view switch. */
static void tp_text(uint8_t x, uint8_t y, const char *text, uint8_t max_chars)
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

static void tp_line_done(uint8_t y)
{
    g_tp_line[g_tp_n] = '\0';
    tp_text(0, y, g_tp_line, 20);
}

/* First-entry full clear + centered title (LCD off). */
static void tp_frame_init(const char *title)
{
    uint8_t x;
    uint8_t y;
    uint8_t len;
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
    len = 0;
    if (title) {
        while (title[len] != '\0' && len < 20) len++;
    }
    tp_text((uint8_t)((20 - len) >> 1), 0, title, 20);
}

/* Shared strip geometry: 5-day window over [0, len).  The pointer is
 * fixed on slot 0 (col 15): the strip always shows today plus the next
 * four forecast days, so icons scroll left each step and fall off the
 * left edge while fresh forecast enters from the right.  Slots past
 * the goal stay blank.  Trip extensions append future, shortcuts drop
 * the tail; the history ring is record-only and never displayed. */
static void tp_wx_window(void)
{
    uint8_t len;
    uint8_t d;
    len = g_travel_total;
    if (g_travel_left >= len) {
        d = 0;
    } else {
        d = (uint8_t)(len - g_travel_left);
        if (len > 0 && d >= len) d = (uint8_t)(len - 1);
    }
    s_wx_off = d;
}

/* Two-icon weather map (the sheet holds sun + rain only): CLEAR/HEAT
 * read as sun, everything else as rain, NONE as blank.  A new tile
 * batch (storm/heat/cold/wind/snow/fog) upgrades this table only. */
static uint8_t tp_wx_icon(uint8_t w)
{
    if (w == TRAVEL_WEATHER_NONE || w >= TRAVEL_WEATHER_COUNT) return 0xFF;
    if (w == TRAVEL_WEATHER_CLEAR || w == TRAVEL_WEATHER_HEAT) {
        return TCHROME_WEATHER_SUN;
    }
    return TCHROME_WEATHER_RAIN;
}

/* 5-day forecast strip (last-row cols 15-19): today + peeked future.
 * Fixed pointer on slot 0, icons scroll left and drop off. */
static void tp_wx_strip(void)
{
    uint8_t k;
    uint8_t s;
    uint8_t w;
    uint8_t icon;
    if (g_travel_total == 0) {
        tp_blank_span(15, 20, 17);
        return;
    }
    tp_wx_window();
    for (k = 0; k < 5; k++) {
        s = (uint8_t)(s_wx_off + k);
        if (s >= g_travel_total) {
            w = TRAVEL_WEATHER_NONE;
        } else if (k == 0) {
            w = g_travel_weather;
        } else {
            w = g_travel_wx_future[(uint8_t)(k - 1)];
        }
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
        tp_attr_write(g_tp_dst, 5);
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

/* Status strip (row 6): SUPPLIES LEFT NN [crate] DAYS LEFT NN.
 * Zero-padded two-digit stock + TRIP days left (never the global
 * Convergence counter; "--" before the trip starts).  The stock
 * digits blink red (slot 5) when empty.  Replaces the old row-15
 * text line. */
static void tp_status_icons(void)
{
    int16_t prov;
    int16_t day;
    uint8_t warn;
    prov = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
    if (prov < 0) prov = 0;
    if (prov > 99) prov = 99;
    day = (int16_t)g_travel_left;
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
    tp_cell(14, 6, TCHROME_LE_ICON);
    tp_cell(15, 6, TCHROME_FT_ICON);
    if (g_travel_total == 0) {
        tp_digit(16, 6, '-');
        tp_digit(17, 6, '-');
    } else {
        tp_two_digits(16, 6, (uint8_t)day);
    }
    tp_blank_span(18, 20, 6);
    warn = (uint8_t)(prov == 0 && (((uint8_t)g_game.frame & 16u) != 0));
    tp_attr_write((volatile uint8_t *)(0x9800 + ((uint16_t)6 << 5) + 8),
                  (uint8_t)(warn ? 5 : 0));
    tp_attr_write((volatile uint8_t *)(0x9800 + ((uint16_t)6 << 5) + 9),
                  (uint8_t)(warn ? 5 : 0));
}

/* Step cost (row 8): the effective per-day rate, baked by the
 * bank-11 forecast peek every frame from the same helper as the burn
 * path -- the row can never disagree with what steps actually burn. */
static void tp_cost_rate(void)
{
    int16_t rate;
    rate = (int16_t)g_travel_wrate;
    if (rate > 9) rate = 9;
    tp_blank_span(0, 8, 8);
    tp_digit(8, 8, (char)('0' + (uint8_t)rate));
    tp_cell(9, 8, TCHROME_SUPPLIES_ICON);
    tp_cell(10, 8, TCHROME_SLASH_D_ICON);
    tp_cell(11, 8, TCHROME_AY_ICON);
    tp_blank_span(12, 14, 8);
    if (g_travel_night) {
        tp_digit(14, 8, 'N');
        tp_digit(15, 8, 'I');
        tp_digit(16, 8, 'T');
        tp_digit(17, 8, 'E');
    } else {
        tp_digit(14, 8, 'D');
        tp_digit(15, 8, 'A');
        tp_digit(16, 8, 'Y');
        tp_digit(17, 8, ' ');
    }
    tp_two_digits(18, 8, g_travel_daylight);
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
    tp_delta_unit(steps, " STEP");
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

/* Dusk camp menu (docs/new-travel-experiment.md section 5): SLEEP ends
 * the day, PROV buys at the route price (closed at night). */
/* Dusk camp menu (SLEEP/PROV/STUDY) and dawn camp menu (STUDY/PROV:
 * no SLEEP row; B/START marches).  STUDY scouts the leg for a
 * shortcut (applied at once at dawn, carried to dawn at dusk). */
static void tp_camp_prov_row(uint8_t y)
{
    uint8_t qty;
    uint8_t i;
    uint16_t total;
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
    tp_puts("PROV ");
    tp_put_u16((uint16_t)qty);
    tp_putc(' ');
    tp_put_u16(total);
    tp_putc('G');
    tp_line_done(y);
}

static void tp_camp_study_row(uint8_t y, uint8_t selected)
{
    g_tp_n = 0;
    tp_putc(selected ? '>' : ' ');
    tp_putc(' ');
    tp_puts("STUDY MAP");
    tp_line_done(y);
}

static void tp_camp_menu(void)
{
    uint8_t y;
    uint8_t dawn;
    int16_t gold;
    dawn = (uint8_t)(g_travel_camp == TRAVEL_CAMP_DAWN);
    for (y = 9; y <= 12; y++) {
        tp_blank_span(0, 2, y);
        tp_blank_span(18, 20, y);
    }
    g_tp_n = 0;
    if (dawn) {
        tp_puts("DAWN CAMP");
    } else {
        tp_puts("DUSK CAMP");
        if (g_travel_night) {
            tp_puts(" NITE");
        } else {
            tp_puts(" DAY");
        }
    }
    tp_line_done(9);
    if (dawn) {
        tp_camp_study_row(10, (uint8_t)(g_travel_choice == 0));
        tp_camp_prov_row(11);
        tp_text(0, 12, "", 20);
    } else {
        g_tp_n = 0;
        tp_putc((g_travel_choice == TRAVEL_CAMP_SLEEP) ? '>' : ' ');
        tp_putc(' ');
        tp_puts("SLEEP");
        tp_line_done(10);
        tp_camp_prov_row(11);
        tp_camp_study_row(12, (uint8_t)(g_travel_choice == TRAVEL_CAMP_STUDY));
    }
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    if (gold < 0) gold = 0;
    g_tp_n = 0;
    tp_puts("GOLD ");
    tp_put_u16((uint16_t)gold);
    tp_line_done(13);
    if (g_travel_shop_msg == TRAVEL_SHOP_MSG_BOUGHT) {
        tp_text(0, 14, "BOUGHT!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_POOR) {
        tp_text(0, 14, "NEED GOLD!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_FULL) {
        tp_text(0, 14, "FULL!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_CLOSED) {
        tp_text(0, 14, "CLOSED AT NITE", 20);
    } else if (!dawn && g_travel_choice == TRAVEL_CAMP_SLEEP) {
        tp_text(0, 14, "SLEEP: NEXT DAY", 20);
    } else if (!dawn && g_travel_choice == TRAVEL_CAMP_PROV) {
        tp_text(0, 14, "BUY: NEVER SLEEPS", 20);
    } else if (dawn) {
        tp_text(0, 14, "B/START: MARCH", 20);
    } else {
        tp_text(0, 14, "STUDY: SCOUT LEG", 20);
    }
}

/* Nightfall choice: daylight ran out mid-leg.  MAKE CAMP sleeps
 * rough on the spot (half heal, unlit ambush risk, day burns);
 * MARCH ON keeps marching in the dark. */
static void tp_nightfall_view(void)
{
    tp_text(0, 9, "NIGHT FALLS.", 20);
    g_tp_n = 0;
    tp_putc((g_travel_choice == TRAVEL_NIGHT_MAKECAMP) ? '>' : ' ');
    tp_putc(' ');
    tp_puts("MAKE CAMP");
    tp_line_done(10);
    g_tp_n = 0;
    tp_putc((g_travel_choice == TRAVEL_NIGHT_MARCHON) ? '>' : ' ');
    tp_putc(' ');
    tp_puts("MARCH ON");
    tp_line_done(11);
    tp_text(0, 13, "A:OK", 20);
}

/* Ambient beat (docs/new-travel-experiment.md section 7): one flavor
 * line, dismissed, no costs, no rewards, no rolls. */
static void tp_ambient_view(const TravelEvent *e)
{
    tp_text(0, 9, e->text, 20);
    tp_text(0, 11, "[A] CONTINUE", 20);
}

static void tp_idle_buttons(void)
{
    uint8_t y;
    for (y = 9; y <= 12; y++) {
        tp_blank_span(0, 2, y);
        tp_blank_span(18, 20, y);
    }
    tp_chrome_box(2, 9, 5, 4, s_hunt_tiles,
                  (uint8_t)(g_travel_choice == TRAVEL_CAMP_HUNT));
    tp_chrome_box(7, 9, 5, 4, s_rest_tiles,
                  (uint8_t)(g_travel_choice == TRAVEL_CAMP_REST));
    tp_chrome_box(12, 9, 6, 4, s_study_tiles,
                  (uint8_t)(g_travel_choice == TRAVEL_CAMP_STUDY));
    for (y = 13; y <= 15; y++) {
        tp_blank_span(0, 6, y);
        tp_blank_span(14, 20, y);
    }
    tp_chrome_box(6, 13, 8, 3, s_continue_tiles, 0);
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
        if (g_travel_extra > 0) {
            g_tp_n = 0;
            tp_delta_unit((int16_t)g_travel_extra, " STEP");
            tp_line_done(12);
        }
    } else if (g_travel_msg == TRAVEL_MSG_HUNT_HURT) {
        tp_text(0, 9, "INJURED WITH KNIFE!", 20);
        if (g_travel_amount > 0) {
            g_tp_n = 0;
            tp_putc('-');
            tp_put_u16(g_travel_amount);
            tp_puts(" HP");
            tp_line_done(11);
        }
    } else if (g_travel_msg == TRAVEL_MSG_RESTED) {
        tp_text(0, 9, "YOU REST.", 20);
        if (g_travel_amount > 0) {
            g_tp_n = 0;
            tp_putc('+');
            tp_put_u16(g_travel_amount);
            tp_puts(" HP");
            tp_line_done(11);
        } else {
            tp_text(0, 11, "FULL HP.", 20);
        }
        if (g_travel_extra > 0) {
            g_tp_n = 0;
            tp_delta_unit((int16_t)g_travel_extra, " STEP");
            tp_line_done(12);
        }
    } else if (g_travel_msg == TRAVEL_MSG_REST_SLOW) {
        tp_text(0, 9, "EATEN BY MOSQUITOES", 20);
        tp_text(0, 11, "SLOWED TO NEXT STOP", 20);
    } else if (g_travel_msg == TRAVEL_MSG_NIGHTFALL) {
        tp_text(0, 9, "NIGHT FALLS.", 20);
        tp_text(0, 11, "SLOW MARCH...", 20);
    } else if (g_travel_msg == TRAVEL_MSG_CAMP_SAFE) {
        tp_text(0, 9, "YOU SLEEP SAFE.", 20);
        tp_text(0, 11, "FULL HP.", 20);
    } else if (g_travel_msg == TRAVEL_MSG_CAMP_ROUGH) {
        tp_text(0, 9, "ROUGH SLEEP.", 20);
        tp_text(0, 11, "HALF HEAL.", 20);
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
            tp_delta_unit((int16_t)(0 - (int16_t)g_travel_amount), " STEP");
            tp_line_done(11);
        }
    } else if (g_travel_msg == TRAVEL_MSG_LOST) {
        tp_text(0, 9, "YOU GET LOST.", 20);
        if (g_travel_extra > 0) {
            g_tp_n = 0;
            tp_delta_unit((int16_t)g_travel_extra, " STEP");
            tp_line_done(12);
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
    if (g_travel_supply) return TRAVEL_VIEW_SUPPLY;
    if (g_travel_nightask) return TRAVEL_VIEW_NIGHTFALL;
    if (g_travel_camp) return TRAVEL_VIEW_CAMP;
    if (g_travel_msg != TRAVEL_MSG_NONE) return TRAVEL_VIEW_MSG;
    if (g_travel_event == TRAVEL_EVENT_NONE) {
        return g_travel_marching ? TRAVEL_VIEW_MARCHING
                                 : TRAVEL_VIEW_CHECKPOINT;
    }
    if (e->kind == TRAVEL_EVENT_BATTLE) return TRAVEL_VIEW_AMBUSH;
    if (e->kind == TRAVEL_EVENT_RUINS) return TRAVEL_VIEW_RUINS;
    if (e->kind == TRAVEL_EVENT_AMBIENT) return TRAVEL_VIEW_AMBIENT;
    return TRAVEL_VIEW_HELP;
}

/* No-arg dispatch body: reads same_screen in g_bk_byte_a and staged
 * travel state straight from WRAM. */
void travel_paint_banked(void)
{
    const TravelEvent *e;
    uint8_t same_screen;
    uint8_t view;
    uint8_t y;
    same_screen = g_bk_byte_a;
    e = &s_event;
    for (y = 0; y < 18; y++) {
        g_tp_row_used[y] = 0;
    }
    view = tp_current_view(e);
    if (!same_screen) {
        tp_frame_init("TRAVELING...");
        tp_strip_load();
    } else {
        g_tp_row_used[0] = 1;
        g_tp_row_used[1] = 1;
    }
    /* The supply shop paints from bank 8 (this bank is at the brim):
     * the fixed wrapper dispatches there when g_travel_supply is set,
     * so this body never sees the supply view. */
    tp_strip_cells();
    tp_wash_ground();
    tp_markers();
    tp_status_icons();
    tp_lastrow();
    tp_progress_hero(view, (uint8_t)!same_screen);
    if (view == TRAVEL_VIEW_NIGHTFALL) {
        tp_nightfall_view();
        tp_cost_rate();
    } else if (view == TRAVEL_VIEW_CAMP) {
        tp_camp_menu();
        tp_cost_rate();
    } else if (view == TRAVEL_VIEW_AMBIENT) {
        tp_ambient_view(e);
        tp_cost_rate();
    } else if (view == TRAVEL_VIEW_CHECKPOINT) {
        tp_idle_buttons();
        tp_cost_rate();
    } else if (view == TRAVEL_VIEW_MARCHING) {
        if (g_travel_slow) {
            tp_text(0, 9, "  NIGHT MARCH...", 20);
        }
        tp_cost_rate();
    } else if (view == TRAVEL_VIEW_AMBUSH) {
        tp_text(0, 9, e->text, 20);
        tp_text(0, 11, "[A] FIGHT", 20);
        tp_cost_rate();
    } else if (view == TRAVEL_VIEW_HELP) {
        tp_text(0, 9, e->text, 20);
        tp_options(e);
        tp_cost_rate();
    } else if (view == TRAVEL_VIEW_RUINS) {
        tp_text(0, 9,  "You spot ruins in", 20);
        tp_text(0, 10, "the distance...", 20);
        tp_text(0, 11, "explore them?", 20);
        tp_text(0, 12, (g_travel_choice == 0) ? ">EXPLORE IGNORE" : " EXPLORE>IGNORE", 20);
        tp_cost_rate();
    } else {
        tp_message_view(e);
        tp_cost_rate();
    }
    tp_wx_pointer();
    if (same_screen) {
        for (y = 2; y < 18; y++) {
            if (!g_tp_row_used[y]) {
                tp_text(0, y, "", 20);
            }
        }
    }
}
