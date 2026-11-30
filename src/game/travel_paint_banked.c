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
 * Performance: hot cell loops advance row pointers (s_dst++/s_buf++)
 * inline instead of recomputing 2D addresses per cell, and text writes
 * only touch VBK=1 when clearing a non-ASCII chrome/strip mark (>=0x80).
 */

#pragma bank 13

#define CHROME_CURSOR_CELL 0xFEu
#define TP_HEART_MARK      ((char)0xBFu)

/* File-static scratch (WRAM, never stack: AGENTS.md 52.14). */
static char s_line[21];
static uint8_t s_row_used[18];
static uint8_t s_n;
static volatile uint8_t *s_dst;
static char *s_buf;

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
    if (s_n < 20) s_line[s_n++] = ch;
}

static void tp_puts(const char *s)
{
    if (!s) return;
    while (*s != '\0' && s_n < 20) {
        s_line[s_n++] = *s++;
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

/* CRAM slot per chrome tile: 1 box/labels/icons, 2 floors, 3 brown markers, 4 grey. */
static uint8_t tp_chrome_slot(uint8_t idx)
{
    if (idx >= 36) return 4;
    if (idx >= 32) return 3;
    if (idx >= 29) return 2;
    return 1;
}

static void tp_blank_span(uint8_t x0, uint8_t x1, uint8_t y)
{
    uint8_t x;
    uint8_t old;
    s_row_used[y] = 1;
    VBK_REG = 0;
    s_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x0);
    s_buf = &g_ui_screen_buf[y][x0];
    for (x = x0; x < x1; x++) {
        old = (uint8_t)*s_buf;
        if (old != (uint8_t)' ') {
            tp_sync_write(s_dst, ui_font_tile_base);
            *s_buf = ' ';
            if (old >= 0x80u) {
                tp_attr_write(s_dst, 0);
            }
        }
        s_dst++;
        s_buf++;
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
        s_row_used[(uint8_t)(y0 + r)] = 1;
        VBK_REG = 0;
        s_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)(y0 + r) << 5) + x0);
        s_buf = &g_ui_screen_buf[(uint8_t)(y0 + r)][x0];
        for (c = 0; c < w; c++) {
            idx = *tiles++;
            if (idx == CHROME_CURSOR_CELL) {
                idx = selected ? 8u : 7u;
            }
            mark = (char)(0x80u + idx);
            if (*s_buf != mark) {
                tp_sync_write(s_dst, (uint8_t)(UI_TILE_TRAVEL_CHROME_BASE + idx));
                *s_buf = mark;
                tp_attr_write(s_dst, tp_chrome_slot(idx));
            }
            s_dst++;
            s_buf++;
        }
    }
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
    s_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)4 << 5) + 2);
    s_buf = &g_ui_screen_buf[4][2];
    f = 0;
    for (x = 2; x < 18; x++) {
        idx = (uint8_t)(TCHROME_FOREST_FLOOR_ICON_1 + f);
        mark = (char)(0x80u + idx);
        if (*s_buf != mark) {
            tp_sync_write(s_dst, (uint8_t)(UI_TILE_TRAVEL_CHROME_BASE + idx));
            *s_buf = mark;
            tp_attr_write(s_dst, 2);
        }
        s_dst++;
        s_buf++;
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
    s_row_used[5] = 1;
    VBK_REG = 0;
    s_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)5 << 5) + 2);
    s_buf = &g_ui_screen_buf[5][2];
    for (x = 2; x < 18; x++) {
        if (x == 2) {
            idx = TCHROME_START_MARKER_BROWN_TOP;
        } else if (x == 17) {
            idx = TCHROME_ENDING_FLAG_MARKER_BROWN_TOP;
        } else {
            idx = tp_marker_dot(x);
        }
        mark = (char)(0x80u + idx);
        if (*s_buf != mark) {
            tp_sync_write(s_dst, (uint8_t)(UI_TILE_TRAVEL_CHROME_BASE + idx));
            *s_buf = mark;
            tp_attr_write(s_dst, 3);
        }
        s_dst++;
        s_buf++;
    }
}

/* WRAM mirror of the current route's strip + staged strip count.
 * The bulk art lives in bank 14; banked bodies cannot banked_copy (it
 * restores home bank 1 mid-body, unmapping the caller), so fixed code
 * (travel_art_stage, travel.c) stages this mirror on LCD-off first
 * entry and the paint body only ever reads WRAM here.  Non-static so
 * fixed code can stage it.  Costs ~98 B of WRAM. */
TravelArtStrip g_travel_strip;
uint8_t g_travel_strip_n;

/* Stream the strip CRAM ramps (first entry / battle return).  The tile
 * pool is streamed by fixed code (travel_art_stage); cells, pals and
 * ramps come from the WRAM strip mirror (st). */
static void tp_strip_load(const TravelArtStrip *st)
{
    uint8_t i;
    uint8_t c;
    if (st == 0) return;
    VBK_REG = 0;
    if (st == 0) return;
    for (i = 0; i < 3; i++) {
        BCPS_REG = (uint8_t)(0x80 | (s_strip_slots[i] << 3));
        for (c = 0; c < 8; c++) {
            tp_sync_write(&BCPD_REG, st->ramps[(uint8_t)((uint8_t)(i << 3) + c)]);
        }
    }
}

/* Stamp the route strip over rows 2-3 (cols 2-17); mark 0xC0+tile. */
static void tp_strip_cells(const TravelArtStrip *st)
{
    uint8_t r;
    uint8_t c;
    uint8_t i;
    uint8_t pal;
    uint8_t tile;
    char mark;
    if (st == 0) return;
    i = 0;
    for (r = 2; r < 4; r++) {
        s_row_used[r] = 1;
        VBK_REG = 0;
        s_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)r << 5) + 2);
        s_buf = &g_ui_screen_buf[r][2];
        for (c = 0; c < 16; c++) {
            pal = st->pals[i];
            if (pal <= 2) {
                tile = st->cells[i];
                mark = (char)(0xC0u + tile);
                if (*s_buf != mark) {
                    tp_sync_write(s_dst, (uint8_t)(TP_STRIP_VRAM_BASE + tile));
                    *s_buf = mark;
                    tp_attr_write(s_dst, s_strip_slots[pal]);
                }
            }
            s_dst++;
            s_buf++;
            i++;
        }
    }
}

/* Journey progress hero on OAM slot 38 over ground row 4: walk cycle in
 * IDLE, idle frame whenever an event/message/menu pauses the march. */
static void tp_progress_hero(uint8_t view)
{
    uint8_t total;
    uint8_t left;
    uint8_t done;
    uint16_t acc;
    uint8_t q;
    uint8_t col;
    total = g_travel_total;
    left = g_travel_left;
    done = 0;
    if (left >= total || total == 0) {
        col = 2;
    } else {
        done = (uint8_t)(total - left);
        acc = (uint16_t)(((uint16_t)done << 4) - (uint16_t)done);
        q = 0;
        while (q < 15 && acc >= total) {
            acc = (uint16_t)(acc - (uint16_t)total);
            q++;
        }
        col = (uint8_t)(2 + q);
    }
    if (view == TRAVEL_VIEW_MARCHING) {
        shadow_OAM[PLAYER_SPRITE_NUM].tile =
            (uint8_t)(HERO_DESOLATE_SPRITE_TILE_ID + (uint8_t)(done & 1u));
    } else {
        shadow_OAM[PLAYER_SPRITE_NUM].tile = HERO_IDLE_SPRITE_TILE_ID;
    }
    /* Clamp display at the next unconsumed white checkpoint (never boost). */
    if (g_travel_mdone < g_travel_mcount && col > g_travel_mpos[g_travel_mdone]) {
        col = g_travel_mpos[g_travel_mdone];
    }
    shadow_OAM[PLAYER_SPRITE_NUM].prop = 0;
    shadow_OAM[PLAYER_SPRITE_NUM].x = (uint8_t)((uint8_t)(col << 3) + 8u);
    shadow_OAM[PLAYER_SPRITE_NUM].y = (uint8_t)(4u * 8u + 16u);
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
    s_row_used[y] = 1;
    if ((uint8_t)(x + max_chars) > 20) max_chars = (uint8_t)(20 - x);
    VBK_REG = 0;
    ended = (text == NULL);
    s_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
    s_buf = &g_ui_screen_buf[y][x];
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
        old = (uint8_t)*s_buf;
        if (old != (uint8_t)ch) {
            tp_sync_write(s_dst, (uint8_t)(ui_font_tile_base + (uint8_t)(ch - ' ')));
            *s_buf = ch;
            if (old >= 0x80u) {
                tp_attr_write(s_dst, 0);
            }
        }
        s_dst++;
        s_buf++;
    }
}

static void tp_line_done(uint8_t y)
{
    s_line[s_n] = '\0';
    tp_text(0, y, s_line, 20);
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

/* Last row (row 17): blank, red heart, HP, signed gold + G, DAYS: remaining.
 * Negative gold is merchant debt (booked at 50% interest when broke), so
 * the row shows "-9G" instead of hiding the tab at zero. */
static void tp_lastrow(void)
{
    int16_t gold;
    int16_t day;
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    day = (g_travel_total == 0)
        ? g_game.state.variables.values[VARIABLE_ID_DAY - 1]
        : (int16_t)g_travel_left;
    /* No negative clamp: day is never negative (DAY counts 180->0 with a
     * >0 decrement guard; g_travel_left is uint8).  The bytes matter:
     * bank 13 sits ~6 B under its ceiling (see the debt note below). */
    s_row_used[17] = 1;
    VBK_REG = 0;
    s_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)17 << 5));
    s_buf = &g_ui_screen_buf[17][0];
    if (*s_buf != ' ') {
        tp_sync_write(s_dst, ui_font_tile_base);
        *s_buf = ' ';
        tp_attr_write(s_dst, 0);
    }
    s_dst++;
    s_buf++;
    if (*s_buf != TP_HEART_MARK) {
        tp_sync_write(s_dst, UI_TILE_TRAVEL_HEART);
        *s_buf = TP_HEART_MARK;
        tp_attr_write(s_dst, 5);
    }
    s_n = 0;
    tp_put_u16(g_game.state.party.members[0].hp);
    tp_puts("  ");
    if (gold < 0) {
        tp_putc('-');
        gold = (int16_t)-gold;
    }
    tp_put_u16((uint16_t)gold);
    tp_puts("G  DAYS:");
    tp_put_u16((uint16_t)day);
    s_line[s_n] = '\0';
    tp_text(2, 17, s_line, 18);
}

/* Supply stock (row 15): "  SUPPLIES: N", blinking red "0!" when empty. */
static void tp_supplies(void)
{
    int16_t prov;
    uint8_t warn;
    prov = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
    if (prov < 0) prov = 0;
    g_travel_warn = (prov == 0) ? 1 : 0;
    s_n = 0;
    tp_puts("  SUPPLIES: ");
    tp_put_u16((uint16_t)prov);
    if (prov == 0) tp_putc('!');
    tp_line_done(15);
    warn = (uint8_t)(prov == 0 && (((uint8_t)g_game.frame & 16u) != 0));
    tp_attr_write((volatile uint8_t *)(0x9800 + ((uint16_t)15 << 5) + 12),
                  (uint8_t)(warn ? 5 : 0));
    tp_attr_write((volatile uint8_t *)(0x9800 + ((uint16_t)15 << 5) + 13),
                  (uint8_t)(warn ? 5 : 0));
}

/* Next-leg supply estimate (row 16, shown at white checkpoints only):
 * "  NEXT: ~9P (3D)" or "  GOAL: ~6P (2D)" on the last checkpoint.
 * Tints the estimate red (slot 5) when current supplies fall short. */
static void tp_next_leg(void)
{
    uint8_t done;
    uint8_t next_idx;
    uint8_t steps;
    uint8_t days;
    uint8_t i;
    uint8_t est_end;
    uint8_t low;
    int16_t rate;
    int16_t prov;
    uint16_t est;
    if (g_travel_total == 0) return;
    done = (g_travel_left >= g_travel_total)
        ? 0 : (uint8_t)(g_travel_total - g_travel_left);
    next_idx = (uint8_t)(g_travel_mdone + 1);
    if (next_idx < g_travel_mcount) {
        steps = (g_travel_mthr[next_idx] > done)
            ? (uint8_t)(g_travel_mthr[next_idx] - done) : 1;
    } else {
        steps = (g_travel_left > 0) ? g_travel_left : 1;
    }
    days = (g_travel_weather == TRAVEL_WEATHER_SNOW)
        ? (uint8_t)(steps << 1) : steps;
    rate = (int16_t)s_route.provisions_per_day;
    if (g_travel_weather != TRAVEL_WEATHER_NONE) {
        rate = (int16_t)(rate + (int16_t)s_route.weather_prov[g_travel_weather]);
        if (rate < 0) rate = 0;
    }
    est = 0;
    for (i = 0; i < days; i++) {
        est = (uint16_t)(est + (uint16_t)rate);
    }
    prov = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
    if (prov < 0) prov = 0;
    low = (uint8_t)((uint16_t)prov < est);
    s_n = 0;
    tp_puts((next_idx < g_travel_mcount) ? "  NEXT: ~" : "  GOAL: ~");
    tp_put_u16(est);
    tp_putc('P');
    est_end = s_n;
    tp_puts(" (");
    tp_put_u16(days);
    tp_puts("D)");
    tp_line_done(16);
    for (i = 8; i < 16; i++) {
        tp_attr_write((volatile uint8_t *)(0x9800 + ((uint16_t)16 << 5) + i),
                      (uint8_t)((low && i < est_end) ? 5 : 0));
    }
}

/* Append signed delta "+15G" / "-2P" with a unit char. */
static void tp_delta_part(int16_t v, char unit)
{
    uint16_t mag;
    if (v == 0) return;
    if (s_n != 0) tp_putc(' ');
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
    if (s_n != 0) tp_putc(' ');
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
    s_n = 0;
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
    s_n = 0;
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
    s_n = 0;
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

/* One supply row: "> PROV 6 20G" (stock count, 10-pack price). */
static void tp_supply(uint8_t idx, uint8_t y, const char *label)
{
    int16_t count;
    int16_t pack;
    uint8_t i;
    if (!label) return;
    count = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
    if (count < 0) count = 0;
    pack = 0;
    for (i = 0; i < TRAVEL_PROV_PACK; i++) {
        pack = (int16_t)(pack + (int16_t)s_route.provisions_price);
    }
    s_n = 0;
    tp_putc((idx == g_travel_choice) ? '>' : ' ');
    tp_putc(' ');
    tp_puts(label);
    tp_putc(' ');
    tp_put_u16((uint16_t)count);
    tp_putc(' ');
    tp_put_u16((uint16_t)pack);
    tp_putc('G');
    tp_line_done(y);
}

/* Credit row: "> CREDIT 10P 30G" (pack size, tab at 50% interest).
 * Terms are data-driven (pack x price); the row only ever grants at
 * exactly 0G/0P (see travel_buy_supply), otherwise it explains itself
 * with the refusal message. */
static void tp_supply_credit(uint8_t idx, uint8_t y)
{
    int16_t pack;
    int16_t tab;
    uint8_t i;
    pack = 0;
    for (i = 0; i < TRAVEL_PROV_PACK; i++) {
        pack = (int16_t)(pack + (int16_t)s_route.provisions_price);
    }
    tab = (int16_t)(pack + (pack >> 1) + (pack & 1));
    s_n = 0;
    tp_putc((idx == g_travel_choice) ? '>' : ' ');
    tp_putc(' ');
    tp_puts("CREDIT ");
    tp_put_u16((uint16_t)TRAVEL_PROV_PACK);
    tp_putc('P');
    tp_putc(' ');
    tp_put_u16((uint16_t)tab);
    tp_putc('G');
    tp_line_done(y);
}

static void tp_idle_buttons(void)
{
    uint8_t y;
    for (y = 7; y <= 10; y++) {
        tp_blank_span(0, 2, y);
        tp_blank_span(18, 20, y);
    }
    tp_chrome_box(2, 7, 5, 4, s_hunt_tiles,
                  (uint8_t)(g_travel_choice == TRAVEL_CAMP_HUNT));
    tp_chrome_box(7, 7, 5, 4, s_rest_tiles,
                  (uint8_t)(g_travel_choice == TRAVEL_CAMP_REST));
    tp_chrome_box(12, 7, 6, 4, s_study_tiles,
                  (uint8_t)(g_travel_choice == TRAVEL_CAMP_STUDY));
    for (y = 11; y <= 13; y++) {
        tp_blank_span(0, 6, y);
        tp_blank_span(14, 20, y);
    }
    tp_chrome_box(6, 11, 8, 3, s_continue_tiles, 0);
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
            s_n = 0;
            tp_delta_unit((int16_t)e->victory_days, " DAY");
            tp_line_done(11);
        }
    } else if (g_travel_msg == TRAVEL_MSG_HUNTED) {
        tp_text(0, 9, "YOU HUNT DEER.", 20);
        s_n = 0;
        tp_putc('+');
        tp_put_u16(g_travel_amount);
        tp_puts(" PROV");
        tp_line_done(11);
        if (g_travel_extra > 0) {
            s_n = 0;
            tp_delta_unit((int16_t)g_travel_extra, " STEP");
            tp_line_done(12);
        }
    } else if (g_travel_msg == TRAVEL_MSG_HUNT_HURT) {
        tp_text(0, 9, "INJURED WITH KNIFE!", 20);
        if (g_travel_amount > 0) {
            s_n = 0;
            tp_putc('-');
            tp_put_u16(g_travel_amount);
            tp_puts(" HP");
            tp_line_done(11);
        }
    } else if (g_travel_msg == TRAVEL_MSG_RESTED) {
        tp_text(0, 9, "YOU REST.", 20);
        if (g_travel_amount > 0) {
            s_n = 0;
            tp_putc('+');
            tp_put_u16(g_travel_amount);
            tp_puts(" HP");
            tp_line_done(11);
        } else {
            tp_text(0, 11, "FULL HP.", 20);
        }
        if (g_travel_extra > 0) {
            s_n = 0;
            tp_delta_unit((int16_t)g_travel_extra, " STEP");
            tp_line_done(12);
        }
    } else if (g_travel_msg == TRAVEL_MSG_REST_SLOW) {
        tp_text(0, 9, "EATEN BY MOSQUITOES", 20);
        tp_text(0, 11, "SLOWED TO NEXT STOP", 20);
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
            s_n = 0;
            tp_delta_unit((int16_t)(0 - (int16_t)g_travel_amount), " STEP");
            tp_line_done(11);
        }
    } else if (g_travel_msg == TRAVEL_MSG_LOST) {
        tp_text(0, 9, "YOU GET LOST.", 20);
        if (g_travel_extra > 0) {
            s_n = 0;
            tp_delta_unit((int16_t)g_travel_extra, " STEP");
            tp_line_done(12);
        }
    }
    tp_text(0, 13, "[A] CONTINUE", 20);
}

static uint8_t tp_current_view(const TravelEvent *e)
{
    if (g_travel_supply) return TRAVEL_VIEW_SUPPLY;
    if (g_travel_msg != TRAVEL_MSG_NONE) return TRAVEL_VIEW_MSG;
    if (g_travel_event == TRAVEL_EVENT_NONE) {
        return g_travel_marching ? TRAVEL_VIEW_MARCHING
                                 : TRAVEL_VIEW_CHECKPOINT;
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
    const TravelArtStrip *st;
    uint8_t same_screen;
    uint8_t view;
    uint8_t y;
    same_screen = g_bk_byte_a;
    e = &s_event;
    st = (const TravelArtStrip *)0;
    for (y = 0; y < 18; y++) {
        s_row_used[y] = 0;
    }
    view = tp_current_view(e);
    st = (const TravelArtStrip *)0;
    if (g_travel_route < g_travel_strip_n) {
        st = &g_travel_strip;
    }
    if (!same_screen) {
        tp_frame_init("TRAVELING...");
        tp_strip_load(st);
    } else {
        s_row_used[0] = 1;
        s_row_used[1] = 1;
    }
    tp_strip_cells(st);
    tp_wash_ground();
    tp_markers();
    tp_supplies();
    tp_lastrow();
    tp_progress_hero(view);
    if (view == TRAVEL_VIEW_CHECKPOINT) {
        tp_idle_buttons();
        tp_next_leg();
    } else if (view == TRAVEL_VIEW_MARCHING) {
        tp_text(0, 9, g_travel_slow ? "  SLOWED BY BITES..."
                                    : "  ON THE ROAD...", 20);
    } else if (view == TRAVEL_VIEW_SUPPLY) {
        if (g_travel_msg == TRAVEL_MSG_SUPPLY_REFUSED) {
            tp_text(0, 9, "ONLY AVAILABLE WHEN", 20);
            tp_text(0, 10, "YOU HAVE NO GOLD NOR", 20);
            tp_text(0, 11, "PROVISIONS!", 20);
            tp_text(0, 13, "[A] CONTINUE", 20);
        } else {
            tp_supply(0, 9, "PROV");
            tp_supply_credit(1, 11);
            tp_text(0, 13, (g_travel_choice == 2) ? "> LEAVE" : "  LEAVE", 20);
        }
    } else if (view == TRAVEL_VIEW_AMBUSH) {
        tp_text(0, 9, e->text, 20);
        tp_text(0, 11, "[A] FIGHT", 20);
    } else if (view == TRAVEL_VIEW_HELP) {
        tp_text(0, 9, e->text, 20);
        tp_options(e);
    } else if (view == TRAVEL_VIEW_RUINS) {
        tp_text(0, 9, e->text, 20);
        tp_text(0, 11, (g_travel_choice == 0) ? ">EXPLORE IGNORE" : " EXPLORE>IGNORE", 20);
    } else {
        tp_message_view(e);
    }
    if (same_screen) {
        for (y = 2; y < 18; y++) {
            if (!s_row_used[y]) {
                tp_text(0, y, "", 20);
                if (y == 16) {
                    for (view = 8; view < 16; view++) {
                        tp_attr_write((volatile uint8_t *)(0x9800 + ((uint16_t)16 << 5) + view), 0);
                    }
                }
            }
        }
    }
}
