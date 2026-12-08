#include "travel.h"
#include "game.h"
#include "screen.h"
#include "banked.h"
#include "ui.h"
#include "rpg/state.h"
#include "game_ids.h"

#include "gear_shop_generated.h"

#pragma bank 16

/* ── Voyage-board paint (travel-demo ROM only, bank 16) ──────
 * The signpost's pre-commit screen: voyage rows (carriage instant,
 * walk slog) with a detail block (DAYS, dynamic PROV NEED, HAVE,
 * burn rate, 4-day forecast, DANGER) plus inline provisions/gear
 * stocking through the shared buy bodies below.  Lives here instead
 * of bank 13 with the journey paint: bank 13 is at the brim (shared
 * item-cluster bodies + travel paint).  The fixed wrapper
 * (travel_screen.c) runs the bank-17 preview before dispatching here,
 * so this paint only reads staged WRAM (never rolls).
 *
 * Bank discipline (AGENTS.md 52.11.1/52.11.3): self-contained -- WRAM
 * reads (g_game state, g_travel_* staging, s_route) plus same-bank
 * consts only.  Never calls a fixed-bank function, never touches
 * di/ei, never uses * / %.  The text helpers below mirror
 * travel_paint_banked.c's protocol (diff-skip against
 * g_ui_screen_buf, attr reset when overwriting chrome): a banked body
 * cannot call across banks, so sharing one copy is impossible.  Row 8
 * stamps weather chrome icons (0x80+idx, slot 1); sp_text clears VBK=1
 * attributes to 0 whenever text overwrites a chrome mark (e.g. toggling
 * WALK -> CARRIAGE).  KEEP IN SYNC if that protocol changes.
 */

/* Shared paint scratch lives in travel.c (g_tp_*, one set for both
 * paint banks).  No file-static data below: only code. */

/* Decimal, subtraction only (no / or % in banked bodies). */
static uint8_t sp_u16(uint16_t v, char *dst)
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

static void sp_putc(char ch)
{
    if (g_tp_n < 20) g_tp_line[g_tp_n++] = ch;
}

static void sp_puts(const char *s)
{
    if (!s) return;
    while (*s != '\0' && g_tp_n < 20) {
        g_tp_line[g_tp_n++] = *s++;
    }
}

static void sp_put_u16(uint16_t v)
{
    char num[6];
    sp_u16(v, num);
    sp_puts(num);
}

static void sp_sync_write(volatile uint8_t *dst, uint8_t tile)
{
    BANKED_VRAM_WRITE(dst, tile);
}

/* CGB-only VRAM bank-1 attribute write (on DMG VBK_REG is ignored and
 * writing to 0x9800+ would overwrite the tilemap itself). */
static void sp_attr_write(volatile uint8_t *dst, uint8_t attr)
{
    if (!g_is_cgb) return;
    VBK_REG = 1;
    sp_sync_write(dst, attr);
    VBK_REG = 0;
}

/* Diff-skipping text row with space padding.  Only clears VBK=1 attr to 0
 * when overwriting a non-ASCII chrome tile (>=0x80), keeping text-on-text
 * updates single-write fast while clearing row-8 weather icons cleanly. */
static void sp_text(uint8_t x, uint8_t y, const char *text, uint8_t max_chars)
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
            sp_sync_write(g_tp_dst, (uint8_t)(ui_font_tile_base + (uint8_t)(ch - ' ')));
            *g_tp_buf = ch;
            if (old >= 0x80u) {
                sp_attr_write(g_tp_dst, 0);
            }
        }
        g_tp_dst++;
        g_tp_buf++;
    }
}

static void sp_line_done(uint8_t y)
{
    g_tp_line[g_tp_n] = '\0';
    sp_text(0, y, g_tp_line, 20);
}

/* First-entry full clear (LCD off).  The title paints below every frame
 * through the normal diff-skip path. */
static void sp_frame_clear(void)
{
    uint8_t x;
    uint8_t y;
    volatile uint8_t *v;
    VBK_REG = 0;
    for (y = 0; y < 18; y++) {
        v = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5));
        for (x = 0; x < 20; x++) {
            sp_sync_write(&v[x], ui_font_tile_base);
            g_ui_screen_buf[y][x] = ' ';
        }
        g_ui_screen_buf[y][20] = '\0';
    }
}

/* Shared "> LABEL " row head (provisions + gear rows share one copy). */
static void sp_row_head(uint8_t idx, const char *label)
{
    g_tp_n = 0;
    sp_putc((idx == g_travel_choice) ? '>' : ' ');
    sp_putc(' ');
    sp_puts(label);
    sp_putc(' ');
}

/* One supply row: "> PROV 36 <5> 10G" (owned, <qty> selector with
 * left/right cursors, whole-quantity total).  The '<'/'>' pair is the
 * lock-in control: LEFT/RIGHT sizes the quantity, A buys it all at once. */
static void sp_supply(uint8_t idx, uint8_t y, const char *label)
{
    int16_t count;
    uint8_t qty;
    uint8_t i;
    uint16_t total;
    if (!label) return;
    count = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
    if (count < 0) count = 0;
    qty = g_travel_qty;
    if (qty < 1) qty = 1;
    if (qty > 99) qty = 99;
    total = 0;
    for (i = 0; i < qty; i++) {
        total = (uint16_t)(total + (uint16_t)s_route.provisions_price);
    }
    sp_row_head(idx, label);
    sp_put_u16((uint16_t)count);
    sp_putc(' ');
    sp_putc('<');
    sp_put_u16((uint16_t)qty);
    sp_putc('>');
    sp_putc(' ');
    sp_put_u16(total);
    sp_putc('G');
    sp_line_done(y);
}

/* Tier helpers live with the buy logic below; forward declarations
 * for the row paint (C89, one definition each). */
static uint8_t sp_gear_tier(uint8_t slot);
static uint8_t sp_gear_dur(uint8_t slot);
static uint8_t sp_gear_max(uint8_t slot);
static uint8_t sp_gear_price(uint8_t slot, uint8_t tier);
static uint8_t sp_gear_fix_price(uint8_t slot, uint8_t tier, uint8_t dur);

/* One gear row: "> BOOTS 50G" (buy this road's tier), "> BOOTS FIX
 * 120G" (re-buy a worn matching tier: full price under half
 * durability, half at half or better), "> BOOTS MAX" (topped and fresh
 * here, or holding a better tier from further down the road: nothing
 * to sell, re-press reports OWNED).  Each merchant stocks exactly one
 * tier per slot (s_route.gear_tier, lantern clamps to its 2-tier max):
 * buying a new tier replaces the old kit at full durability, and a
 * 0%-worn slot is removed outright (wear path), never FIXed.  The
 * price shown is always the next purchase; the owned tier +
 * durability live on the HERO tab.  Fits 20 cols by construction
 * (longest: "> UMBRELLA FIX 100G" at 19). */
static void sp_gear(uint8_t idx, uint8_t y, const char *label,
                    uint8_t slot)
{
    uint8_t tier;
    uint8_t dur;
    uint8_t max;
    uint8_t stock;
    tier = sp_gear_tier(slot);
    dur = sp_gear_dur(slot);
    max = sp_gear_max(slot);
    stock = s_route.gear_tier;
    if (stock < 1) stock = 1;
    if (stock > max) stock = max;
    sp_row_head(idx, label);
    if (tier > stock || (tier == stock && dur >= 100)) {
        sp_puts("MAX");
    } else if (tier == stock) {
        sp_puts("FIX ");
        sp_put_u16((uint16_t)sp_gear_fix_price(slot, stock, dur));
        sp_putc('G');
    } else {
        sp_put_u16((uint16_t)sp_gear_price(slot, stock));
        sp_putc('G');
    }
    sp_line_done(y);
}

/* Chrome slot per tile (mirror of the bank-13 journey paint: 1
 * box/labels/icons, 2 floors, 3 markers -- the weather icons are all
 * travel1 brown-on-white, slot 1). */
static uint8_t sp_chrome_slot(uint8_t idx)
{
    if (idx >= 36) return 1;
    if (idx >= 32) return 3;
    if (idx >= 29) return 2;
    return 1;
}

/* Single chrome cell stamp (buffer mark 0x80+idx, diff-skip). */
static void sp_cell(uint8_t x, uint8_t y, uint8_t idx)
{
    uint8_t tile;
    char mark;
    if (y >= 18 || x >= 20) return;
    g_tp_row_used[y] = 1;
    mark = (char)(0x80u + idx);
    tile = (uint8_t)(UI_TILE_TRAVEL_CHROME_BASE + idx);
    VBK_REG = 0;
    g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
    g_tp_buf = &g_ui_screen_buf[y][x];
    if ((uint8_t)*g_tp_buf != (uint8_t)mark) {
        sp_sync_write(g_tp_dst, tile);
        *g_tp_buf = mark;
        sp_attr_write(g_tp_dst, sp_chrome_slot(idx));
    }
}

/* Blank one cell back to space (attr reset when clearing chrome). */
static void sp_blank_cell(uint8_t x, uint8_t y)
{
    uint8_t old;
    if (y >= 18 || x >= 20) return;
    g_tp_row_used[y] = 1;
    VBK_REG = 0;
    g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
    g_tp_buf = &g_ui_screen_buf[y][x];
    old = (uint8_t)*g_tp_buf;
    if (old != (uint8_t)' ') {
        sp_sync_write(g_tp_dst, ui_font_tile_base);
        *g_tp_buf = ' ';
        if (old >= 0x80u) {
            sp_attr_write(g_tp_dst, 0);
        }
    }
}

/* Two-icon weather map (mirrors the journey strip: CLEAR/HEAT read
 * as sun, everything else as rain, NONE as blank). */
static uint8_t sp_wx_icon(uint8_t w)
{
    if (w == TRAVEL_WEATHER_NONE || w >= TRAVEL_WEATHER_COUNT) return 0xFF;
    if (w == TRAVEL_WEATHER_CLEAR || w == TRAVEL_WEATHER_HEAT) {
        return TCHROME_WEATHER_SUN;
    }
    return TCHROME_WEATHER_RAIN;
}

/* Previewed method's step count (constant indices: variable stride
 * would need *, AGENTS.md 52.18). */
static uint8_t sp_preview_steps(void)
{
    if (g_travel_method == 0) return s_route.methods[0].steps;
    return s_route.methods[1].steps;
}

/* Previewed method's event frequency (DANGER source). */
static uint8_t sp_preview_freq(void)
{
    if (g_travel_method == 0) return s_route.methods[0].frequency;
    return s_route.methods[1].frequency;
}

/* One voyage row: "> CARRIAGE 250G" (cost from the table) or
 * "> WALK 10D" (steps from the table).  Names are data-driven. */
static void sp_voyage(uint8_t idx, uint8_t y, uint8_t method)
{
    int16_t cost;
    uint8_t steps;
    if (method == 0) {
        cost = s_route.methods[0].cost_gold;
        if (cost < 0) cost = 0;
        g_tp_n = 0;
        sp_putc((idx == g_travel_choice) ? '>' : ' ');
        sp_putc(' ');
        sp_puts(s_route.methods[0].name);
        sp_putc(' ');
        sp_put_u16((uint16_t)cost);
        sp_putc('G');
        sp_line_done(y);
        return;
    }
    steps = s_route.methods[1].steps;
    g_tp_n = 0;
    sp_putc((idx == g_travel_choice) ? '>' : ' ');
    sp_putc(' ');
    sp_puts(s_route.methods[1].name);
    sp_putc(' ');
    sp_put_u16((uint16_t)steps);
    sp_putc('D');
    sp_line_done(y);
}

/* Detail block for the previewed method (DAYS/NEED staged by the
 * bank-17 preview every frame): carriage shows its instant terms,
 * walk shows the forecast-driven numbers.  Never spoils event names:
 * DANGER is CALM/ROUGH from the method frequency only. */
static void sp_detail(void)
{
    int16_t have;
    uint8_t freq;
    uint8_t i;
    uint8_t icon;
    have = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
    if (have < 0) have = 0;
    if (sp_preview_steps() == 0) {
        sp_text(0, 6, "INSTANT ARRIVAL", 20);
        sp_text(0, 7, "NO PROV NO EVENTS", 20);
        sp_text(0, 8, "", 20);
        sp_text(0, 9, "DANGER NONE", 20);
        return;
    }
    g_tp_n = 0;
    sp_puts("DAYS ~");
    sp_put_u16((uint16_t)s_route.est_days);
    sp_puts(" NEED ~");
    sp_put_u16((uint16_t)g_travel_left);
    sp_line_done(6);
    g_tp_n = 0;
    sp_puts("HAVE ");
    sp_put_u16((uint16_t)have);
    sp_puts(" BURN ");
    sp_put_u16((uint16_t)g_travel_wrate);
    sp_puts("/D");
    sp_line_done(7);
    /* NEXT forecast: "NEXT " label plus up to 4 peeked days as journey
     * chrome icons (slots past g_travel_total stay blank, matching the
     * travel screen's strip). */
    sp_text(0, 8, "NEXT ", 5);
    for (i = 0; i < 4; i++) {
        icon = (i < g_travel_total) ? sp_wx_icon(g_travel_wx_future[i]) : 0xFF;
        if (icon == 0xFF) {
            sp_blank_cell((uint8_t)(5 + i), 8);
        } else {
            sp_cell((uint8_t)(5 + i), 8, icon);
        }
    }
    sp_text(9, 8, "", 11);
    freq = sp_preview_freq();
    if (freq == 0) {
        sp_text(0, 9, "DANGER NONE", 20);
    } else if (freq <= 8) {
        sp_text(0, 9, "DANGER CALM", 20);
    } else {
        sp_text(0, 9, "DANGER ROUGH", 20);
    }
}

/* Centered one-line text (space-padded to 20 cols so a longer
 * previous line clears fully). */
static void sp_centered(uint8_t y, const char *s, uint8_t maxlen)
{
    uint8_t len;
    uint8_t x;
    uint8_t i;
    len = 0;
    while (len < maxlen && s[len] != '\0') len++;
    x = (len >= 20) ? 0 : (uint8_t)(((uint8_t)(20 - len)) >> 1);
    g_tp_n = 0;
    for (i = 0; i < x; i++) {
        sp_putc(' ');
    }
    sp_puts(s);
    sp_line_done(y);
}

/* Route strip preview (board overview only): the 16x2 strip cells
 * the hero walks, stamped from the bank-14 art already resident in
 * VRAM (travel_chrome_load_banked streams it on entry), with the
 * journey per-cell palettes.  Row 12 carries the marker dots (start
 * dot, one per trip marker, end flag) mirroring the journey marker
 * row.  Cell/palette/ramps come from WRAM staging (travel_load_route
 * runs at open); dots come from the bank-17 preview's marker
 * placement.  Buffer marks mirror the journey paint (0xC0+tile
 * strip, 0x80+idx chrome) so the shared screen buffer diff-skips
 * cleanly. */
static const uint8_t s_sp_strip_slots[3] = { 4, 6, 7 }; /* keep in sync
 * with the bank-13 journey paint's s_strip_slots (banks cannot share) */

static void sp_strip_ramps(void)
{
    uint8_t i;
    uint8_t c;
    for (i = 0; i < 3; i++) {
        BCPS_REG = (uint8_t)(0x80 | (s_sp_strip_slots[i] << 3));
        for (c = 0; c < 8; c++) {
            sp_sync_write(&BCPD_REG,
                          g_travel_strip_ramps[(uint8_t)((uint8_t)(i << 3) + c)]);
        }
    }
}

static void sp_strip_cell(uint8_t x, uint8_t y, uint8_t tile, uint8_t pal)
{
    char mark;
    if (y >= 18 || x >= 20) return;
    g_tp_row_used[y] = 1;
    mark = (char)(0xC0u + tile);
    VBK_REG = 0;
    g_tp_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
    g_tp_buf = &g_ui_screen_buf[y][x];
    if (*g_tp_buf != mark) {
        sp_sync_write(g_tp_dst, (uint8_t)(TP_STRIP_VRAM_BASE + tile));
        *g_tp_buf = mark;
        sp_attr_write(g_tp_dst, s_sp_strip_slots[pal]);
    }
}

static void sp_strip_preview(void)
{
    uint8_t r;
    uint8_t c;
    uint8_t i;
    uint8_t pal;
    uint8_t tile;
    uint8_t x;
    uint8_t k;
    uint8_t dot;
    i = 0;
    for (r = 10; r < 12; r++) {
        for (c = 0; c < 16; c++) {
            x = (uint8_t)(c + 2);
            pal = g_travel_strip_pals[i];
            tile = g_travel_strip_cells[i];
            if (pal <= 2) {
                sp_strip_cell(x, r, tile, pal);
            } else {
                sp_blank_cell(x, r);
            }
            i++;
        }
    }
    /* Marker dots row (col 2 start, per-marker white dots, col 17
     * end flag); empty cells stay blank. */
    for (x = 2; x < 18; x++) {
        if (x == 2) {
            sp_cell(x, 12, TCHROME_START_MARKER_BROWN_TOP);
        } else if (x == 17) {
            sp_cell(x, 12, TCHROME_ENDING_FLAG_MARKER_BROWN_TOP);
        } else {
            dot = 0;
            for (k = 0; k < g_travel_mcount; k++) {
                if (g_travel_mpos[k] == x) {
                    dot = 1;
                }
            }
            if (dot) {
                sp_cell(x, 12, TCHROME_STEP_MARKER_BROWN_TOP);
            } else {
                sp_cell(x, 12, TCHROME_BLACK_EMPTY_BROWN_TOP);
            }
        }
    }
}

/* Voyage board (MenuFrame-style, no map behind it): destination title,
 * voyage rows, forecast detail, inline provisions/gear stocking,
 * leave row, message row.  The journey map painters never run for
 * this view, so nothing can ghost through. */
static void sp_plan_msg(void)
{
    if (g_travel_shop_msg == TRAVEL_SHOP_MSG_BOUGHT) {
        sp_text(0, 17, "BOUGHT!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_POOR) {
        sp_text(0, 17, "NEED GOLD!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_OWNED) {
        sp_text(0, 17, "OWNED!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_FULL) {
        sp_text(0, 17, "FULL!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_NEEDPROV) {
        sp_text(0, 17, "NEED PROV!", 20);
    } else {
        sp_text(0, 17, "", 20);
    }
    /* Journey hero parks offscreen: neither board view shows a map.
     * The overworld and journey paints reposition OAM on exit. */
    shadow_OAM[PLAYER_SPRITE_NUM].x = 0;
    shadow_OAM[PLAYER_SPRITE_NUM].y = 0;
}

/* Signpost voyage overview: destination, GO rows, forecast detail
 * (DAYS/NEED/HAVE/BURN/NEXT/DANGER), the route strip preview with
 * its marker dots, and LEAVE.  No shopping here. */
static void sp_plan_voyage(void)
{
    int16_t gold;
    uint8_t i;
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    if (gold < 0) gold = 0;
    sp_centered(0, "DESTINATION:", 12);
    sp_centered(1, s_route.name, TRAVEL_TEXT_LEN);
    /* Separator drawn, not a 20-byte literal (keeps bank 16 lean). */
    g_tp_n = 0;
    for (i = 0; i < 20; i++) {
        sp_putc('-');
    }
    sp_line_done(2);
    g_tp_n = 0;
    sp_puts("  GOLD: ");
    sp_put_u16((uint16_t)gold);
    sp_line_done(3);
    sp_voyage(TRAVEL_PLAN_CARRIAGE, 4, 0);
    sp_voyage(TRAVEL_PLAN_WALK, 5, 1);
    sp_detail();
    sp_strip_preview();
    sp_text(0, 13, (g_travel_choice == TRAVEL_PLAN_LEAVE) ? "> LEAVE" : "  LEAVE", 20);
}

/* Roadside merchant shop: SUPPLY title, the road whose prices apply,
 * owned gold and provisions, the PROV row plus one gear row per
 * slot, LEAVE.  No forecast or GO rows here.  Cursor ids match the
 * board (PROV 2 .. LEAVE 6) so the input cycle and buy bodies are
 * shared. */
static void sp_plan_shop(void)
{
    int16_t gold;
    int16_t have;
    uint8_t i;
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    if (gold < 0) gold = 0;
    have = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
    if (have < 0) have = 0;
    sp_centered(0, "SUPPLY", 6);
    sp_centered(1, s_route.name, TRAVEL_TEXT_LEN);
    g_tp_n = 0;
    for (i = 0; i < 20; i++) {
        sp_putc('-');
    }
    sp_line_done(2);
    g_tp_n = 0;
    sp_puts("  GOLD: ");
    sp_put_u16((uint16_t)gold);
    sp_line_done(3);
    g_tp_n = 0;
    sp_puts("  HAVE: ");
    sp_put_u16((uint16_t)have);
    sp_line_done(4);
    sp_supply(TRAVEL_PLAN_PROV, 5, "PROV");
    sp_gear(TRAVEL_PLAN_BOOTS, 6, "BOOTS", TRAVEL_SLOT_BOOTS);
    sp_gear(TRAVEL_PLAN_UMBRELLA, 7, "UMBRELLA", TRAVEL_SLOT_UMBRELLA);
    sp_gear(TRAVEL_PLAN_LANTERN, 8, "LANTERN", TRAVEL_SLOT_LANTERN);
    sp_text(0, 9, (g_travel_choice == TRAVEL_PLAN_LEAVE) ? "> LEAVE" : "  LEAVE", 20);
}

static void sp_plan_board(void)
{
    if (g_travel_shop) {
        sp_plan_shop();
    } else {
        sp_plan_voyage();
    }
    sp_plan_msg();
}

/* No-arg dispatch body: reads same_screen in g_bk_byte_a and staged
 * travel state straight from WRAM. */
void travel_plan_paint_banked(void)
{
    uint8_t same_screen;
    uint8_t y;
    same_screen = g_bk_byte_a;
    for (y = 0; y < 18; y++) {
        g_tp_row_used[y] = 0;
    }
    if (!same_screen) {
        sp_frame_clear();
        /* Board overview entry: program the strip palette ramps (LCD
         * off here) so the preview matches the journey.  The shop
         * view has no strip rows. */
        if (!g_travel_shop) {
            sp_strip_ramps();
        }
    }
    sp_plan_board();
    if (same_screen) {
        for (y = 2; y < 18; y++) {
            if (!g_tp_row_used[y]) {
                sp_text(0, y, "", 20);
            }
        }
    }
}

/* ── Voyage-board shared buy logic (bank 16) ───────────────────
 * Moved here with the board paint: the bodies read only WRAM
 * (GameState, g_travel_* staging, s_route), never banked tables.  The tiny GameState
 * helpers below duplicate the bank-11 originals (a banked body cannot
 * call across banks, AGENTS.md 52.11.1): KEEP IN SYNC. */
#define TB_GOLD_MAX 9999 /* keep in sync with travel_logic_banked.c */

static int16_t sp_tb_get(VariableId v)
{
    if (v == 0 || v > MAX_STATE_VARIABLES) return 0;
    return g_game.state.variables.values[v - 1];
}

static void sp_tb_set(VariableId v, int16_t value)
{
    if (v == 0 || v > MAX_STATE_VARIABLES) return;
    g_game.state.variables.values[v - 1] = value;
}

/* Signed provisions delta, saturated 0..99 like the display strip. */
static void sp_tb_add_prov(int8_t delta)
{
    int16_t v;
    if (delta == 0) return;
    v = (int16_t)(sp_tb_get(VARIABLE_ID_PROVISIONS) + (int16_t)delta);
    if (v < 0) v = 0;
    if (v > 99) v = 99;
    sp_tb_set(VARIABLE_ID_PROVISIONS, v);
}

/* Signed gold delta, saturated to 0..9999 (matches currency_add_banked). */
static void sp_tb_add_gold(int16_t delta)
{
    int16_t v;
    if (delta == 0) return;
    if (delta > TB_GOLD_MAX) delta = TB_GOLD_MAX;
    if (delta < (int16_t)(0 - TB_GOLD_MAX)) delta = (int16_t)(0 - TB_GOLD_MAX);
    v = (int16_t)(g_game.state.currency.amount[CURRENCY_ID_GOLD - 1] + delta);
    if (v > TB_GOLD_MAX) v = TB_GOLD_MAX;
    if (v < 0) v = 0;
    g_game.state.currency.amount[CURRENCY_ID_GOLD - 1] = v;
}

/* ── Tiered gear access (bank-16 mirror of the bank-17 helpers) ───
 * Packing lives once in travel.h (TRAVEL_GEAR_*OF/PACK macros);
 * these thin wrappers only bind it to sp_tb_get/sp_tb_set.
 * Duplicated per bank because a banked body cannot call across
 * banks (AGENTS.md 52.11.1): KEEP IN SYNC. */
static uint8_t sp_gear_tier(uint8_t slot)
{
    int16_t v;
    uint8_t max;
    uint8_t tier;
    max = sp_gear_max(slot);
    if (slot == TRAVEL_SLOT_BOOTS) {
        v = sp_tb_get(VARIABLE_ID_GEAR_BOOTS);
        tier = TRAVEL_GEAR_TIEROF(v);
    } else if (slot == TRAVEL_SLOT_UMBRELLA) {
        v = sp_tb_get(VARIABLE_ID_GEAR_UMBRELLA);
        tier = TRAVEL_GEAR_TIEROF(v);
    } else {
        v = sp_tb_get(VARIABLE_ID_TRAVEL_GEAR);
        tier = TRAVEL_LANTERN_TIEROF(v);
    }
    if (tier > max) tier = max;
    return tier;
}

static uint8_t sp_gear_dur(uint8_t slot)
{
    int16_t v;
    if (slot == TRAVEL_SLOT_BOOTS) {
        v = sp_tb_get(VARIABLE_ID_GEAR_BOOTS);
    } else if (slot == TRAVEL_SLOT_UMBRELLA) {
        v = sp_tb_get(VARIABLE_ID_GEAR_UMBRELLA);
    } else {
        v = sp_tb_get(VARIABLE_ID_TRAVEL_GEAR);
    }
    if (v < 0) return 0;
    return TRAVEL_GEAR_DUROF(v);
}

static void sp_gear_store(uint8_t slot, uint8_t tier, uint8_t dur)
{
    int16_t packed;
    if (slot == TRAVEL_SLOT_LANTERN) {
        packed = TRAVEL_LANTERN_PACK(sp_tb_get(VARIABLE_ID_TRAVEL_GEAR),
                                     tier, dur);
        sp_tb_set(VARIABLE_ID_TRAVEL_GEAR, packed);
        return;
    }
    packed = TRAVEL_GEAR_PACK(tier, dur);
    if (slot == TRAVEL_SLOT_BOOTS) {
        sp_tb_set(VARIABLE_ID_GEAR_BOOTS, packed);
    } else {
        sp_tb_set(VARIABLE_ID_GEAR_UMBRELLA, packed);
    }
}

/* Top tier per slot, from the generated tuning (see gear/). */
static uint8_t sp_gear_max(uint8_t slot)
{
    if (slot == TRAVEL_SLOT_LANTERN) return GEAR_LANTERN_TIERS;
    if (slot == TRAVEL_SLOT_UMBRELLA) return GEAR_UMBRELLA_TIERS;
    return GEAR_BOOTS_TIERS;
}

/* Restore price for a matching worn tier: half the tier price while at
 * least half the durability remains (shifts only), full price below
 * that (1..49%; 0% breaks on the road and re-buys at full price). */
static uint8_t sp_gear_fix_price(uint8_t slot, uint8_t tier, uint8_t dur)
{
    uint8_t full;
    full = sp_gear_price(slot, tier);
    if (dur >= 50) {
        uint8_t half;
        half = (uint8_t)(full >> 1);
        return half ? half : 1;
    }
    return full;
}

/* Price OF a tier (1..max): indexed from the generated tuning
 * (see gear/); clamped so staged garbage can never index past a
 * table.  No * (AGENTS.md 52.18). */
static uint8_t sp_gear_price(uint8_t slot, uint8_t tier)
{
    uint8_t max;
    uint8_t i;
    max = sp_gear_max(slot);
    if (tier < 1) tier = 1;
    if (tier > max) tier = max;
    i = (uint8_t)(tier - 1);
    if (slot == TRAVEL_SLOT_BOOTS) return GEAR_BOOTS_PRICE[i];
    if (slot == TRAVEL_SLOT_UMBRELLA) return GEAR_UMBRELLA_PRICE[i];
    return GEAR_LANTERN_PRICE[i];
}

/* Affordable-and-fitting quantity ceiling: what the purse covers
 * AND what fits under the 99-stock cap, floored at 1 so a broke or
 * full hero still sees <1> (the buy then explains itself). */
static uint8_t sp_tb_supply_max(void)
{
    uint8_t price;
    int16_t gold;
    int16_t rest;
    uint8_t afford;
    uint8_t room;
    uint8_t max;
    price = s_route.provisions_price;
    if (price == 0) {
        return 99;
    }
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    rest = gold;
    afford = 0;
    while (rest >= (int16_t)price && afford < 99) {
        rest = (int16_t)(rest - (int16_t)price);
        afford++;
    }
    room = 99;
    {
        int16_t count;
        count = sp_tb_get(VARIABLE_ID_PROVISIONS);
        if (count >= 0 && count < 99) {
            room = (uint8_t)(99 - count);
        } else if (count >= 99) {
            room = 0;
        }
    }
    max = (afford < room) ? afford : room;
    if (max == 0) max = 1;
    return max;
}
void travel_supply_qty_banked(void)
{
    uint8_t inc;
    uint8_t max;
    uint8_t q;
    inc = g_bk_byte_a;
    max = sp_tb_supply_max();
    q = g_travel_qty;
    if (q < 1) q = 1;
    if (q > 99) q = 99;
    if (inc) {
        q = (q >= max) ? max : (uint8_t)(q + 1);
    } else {
        q = (q <= 1) ? 1 : (uint8_t)(q - 1);
    }
    g_travel_qty = q;
    g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
    g_game.render_cache.valid = false;
}

/* Re-clamp the selector to the new purse so it never offers more than
 * the next press can actually buy. */
static void sp_reclamp_qty(void)
{
    uint8_t max;
    max = sp_tb_supply_max();
    if (g_travel_qty > max) {
        g_travel_qty = max;
    }
}

/* Bulk provisions buy (bank 16): buys the whole locked-in quantity in
 * one go.  You pay for what fits: the quantity is capped by remaining
 * stock room (99-stock cap), and a short purse or a full stockroom
 * bloups with NEED GOLD / FULL instead of charging for rations you
 * never receive.  Sums, never multiplies (no * in banked bodies). */
void travel_supply_buy_banked(void)
{
    uint8_t price;
    uint8_t q;
    uint8_t i;
    uint8_t eff;
    uint16_t total;
    int16_t gold;
    int16_t room;
    price = s_route.provisions_price;
    q = g_travel_qty;
    if (q < 1) q = 1;
    if (q > 99) q = 99;
    room = (int16_t)(99 - sp_tb_get(VARIABLE_ID_PROVISIONS));
    if (room <= 0) {
        g_travel_shop_msg = TRAVEL_SHOP_MSG_FULL;
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        g_game.render_cache.valid = false;
        return;
    }
    eff = (q <= (uint8_t)room) ? q : (uint8_t)room;
    total = 0;
    for (i = 0; i < eff; i++) {
        total = (uint16_t)(total + (uint16_t)price);
    }
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    if (gold < (int16_t)total) {
        g_travel_shop_msg = TRAVEL_SHOP_MSG_POOR;
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        g_game.render_cache.valid = false;
        return;
    }
    if (total > 0) {
        sp_tb_add_gold((int16_t)(0 - (int16_t)total));
    }
    sp_tb_add_prov((int8_t)eff);
    sp_reclamp_qty();
    g_travel_shop_msg = TRAVEL_SHOP_MSG_BOUGHT;
    g_bk_sfx_req = (uint8_t)(SFX_CASH + 1);
    g_game.render_cache.valid = false;
}

/* Tiered gear buy (bank 16).  In: g_bk_byte_a = plan row
 * (TRAVEL_PLAN_BOOTS/UMBRELLA/LANTERN).  This road's board stocks
 * exactly s_route.gear_tier per slot (lantern clamps to its max): A
 * buys that tier at its price, replacing whatever is worn, back to
 * 100.  A matching worn tier re-buys (FIX pricing: half at/above half
 * durability, full below); a topped-or-better slot reports OWNED.  A
 * short purse reports NEED GOLD, all on the row-17 message line
 * (main-shop style) with a back blip. */
void travel_supply_gear_banked(void)
{
    uint8_t choice;
    uint8_t slot;
    uint8_t tier;
    uint8_t dur;
    uint8_t max;
    uint8_t stock;
    uint8_t price;
    uint8_t bit;
    int16_t gold;
    choice = g_bk_byte_a;
    if (choice == TRAVEL_PLAN_BOOTS) {
        slot = TRAVEL_SLOT_BOOTS;
        bit = TRAVEL_GEAR_BOOTS;
    } else if (choice == TRAVEL_PLAN_UMBRELLA) {
        slot = TRAVEL_SLOT_UMBRELLA;
        bit = TRAVEL_GEAR_UMBRELLA;
    } else if (choice == TRAVEL_PLAN_LANTERN) {
        slot = TRAVEL_SLOT_LANTERN;
        bit = TRAVEL_GEAR_LANTERN;
    } else {
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        return;
    }
    tier = sp_gear_tier(slot);
    dur = sp_gear_dur(slot);
    max = sp_gear_max(slot);
    stock = s_route.gear_tier;
    if (stock < 1) stock = 1;
    if (stock > max) stock = max;
    if (tier > stock || (tier == stock && dur >= 100)) {
        g_travel_shop_msg = TRAVEL_SHOP_MSG_OWNED;
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        g_game.render_cache.valid = false;
        return;
    }
    if (tier == stock) {
        price = sp_gear_fix_price(slot, stock, dur);
    } else {
        price = sp_gear_price(slot, stock);
    }
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    if (gold < (int16_t)price) {
        g_travel_shop_msg = TRAVEL_SHOP_MSG_POOR;
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        g_game.render_cache.valid = false;
        return;
    }
    sp_tb_add_gold((int16_t)(0 - (int16_t)price));
    sp_tb_set(VARIABLE_ID_TRAVEL_GEAR,
           (int16_t)(sp_tb_get(VARIABLE_ID_TRAVEL_GEAR) | (int16_t)bit));
    sp_gear_store(slot, stock, 100);
    sp_reclamp_qty();
    g_travel_shop_msg = TRAVEL_SHOP_MSG_BOUGHT;
    g_bk_sfx_req = (uint8_t)(SFX_CASH + 1);
    g_game.render_cache.valid = false;
}

/* ── Voyage-board update (bank 16) ─────────────────────────────
 * All board input runs here (same bank as the buy bodies, so buys
 * are direct calls, never cross-bank).  Reports TRAVEL_PLAN_RES_*
 * in g_bk_byte_a (method in g_bk_byte_b for START); the fixed
 * wrapper acts on START/EXIT only.  Cursor moves and buys repaint
 * via render_cache + the SFX mailbox (AGENTS.md 52.28). */

/* Cycle the 0..TRAVEL_PLAN_MAX cursor; landing on a voyage row also
 * moves the preview there so the detail block follows. */
static void sp_plan_cycle(uint8_t down)
{
    uint8_t i;
    for (i = 0; i < 7; i++) {
        if (down) {
            g_travel_choice = (g_travel_choice >= TRAVEL_PLAN_MAX)
                ? 0 : (uint8_t)(g_travel_choice + 1);
        } else {
            g_travel_choice = (g_travel_choice == 0)
                ? TRAVEL_PLAN_MAX : (uint8_t)(g_travel_choice - 1);
        }
        if (!g_travel_shop) {
            /* Voyage overview: GO rows + LEAVE only. */
            if (g_travel_choice <= TRAVEL_PLAN_WALK ||
                g_travel_choice == TRAVEL_PLAN_LEAVE) break;
        } else {
            /* Merchant shop: stock rows + LEAVE only. */
            if (g_travel_choice >= TRAVEL_PLAN_PROV) break;
        }
    }
    if (g_travel_choice <= TRAVEL_PLAN_WALK) {
        g_travel_method = g_travel_choice;
    }
    g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
    g_game.render_cache.valid = false;
}

/* Stage a board message with a back blip (failed GO / failed buy). */
static void sp_plan_note(uint8_t msg)
{
    g_travel_shop_msg = msg;
    g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
    g_game.render_cache.valid = false;
}

void travel_plan_update_banked(void)
{
    uint8_t edges;
    uint8_t m;
    int16_t cost;
    uint8_t steps;
    int16_t gold;
    int16_t prov;
    /* Clamp a stale cursor when switching views: the board shows the
     * GO rows + LEAVE, the merchant shop the stock rows + LEAVE.
     * (The event executor opens one or the other; nothing else
     * writes the choice.) */
    if (!g_travel_shop) {
        if (g_travel_choice != TRAVEL_PLAN_CARRIAGE &&
            g_travel_choice != TRAVEL_PLAN_WALK &&
            g_travel_choice != TRAVEL_PLAN_LEAVE) {
            g_travel_choice = TRAVEL_PLAN_WALK;
            g_game.render_cache.valid = false;
        }
    } else if (g_travel_choice < TRAVEL_PLAN_PROV) {
        g_travel_choice = TRAVEL_PLAN_PROV;
        g_game.render_cache.valid = false;
    }
    edges = (uint8_t)(g_inp_pad & (uint8_t)~g_inp_prev);
    g_bk_byte_a = TRAVEL_PLAN_RES_NONE;
    if (edges & (uint8_t)(1u << INPUT_UP)) {
        sp_plan_cycle(0);
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_DOWN)) {
        sp_plan_cycle(1);
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_LEFT)) {
        if (g_travel_choice == TRAVEL_PLAN_PROV) {
            g_bk_byte_a = 0;
            travel_supply_qty_banked();
            g_bk_byte_a = TRAVEL_PLAN_RES_NONE;
        } else {
            sp_plan_cycle(0);
        }
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_RIGHT)) {
        if (g_travel_choice == TRAVEL_PLAN_PROV) {
            g_bk_byte_a = 1;
            travel_supply_qty_banked();
            g_bk_byte_a = TRAVEL_PLAN_RES_NONE;
        } else {
            sp_plan_cycle(1);
        }
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_B)) {
        g_bk_byte_a = TRAVEL_PLAN_RES_EXIT;
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) {
        m = g_travel_choice;
        if (m <= TRAVEL_PLAN_WALK) {
            /* Pre-commit checks with board feedback (matching
             * travel_start_loaded's gold/provisions guards using
             * constant method indices, AGENTS.md 52.18). */
            if (m == 0) {
                cost = s_route.methods[0].cost_gold;
                steps = s_route.methods[0].steps;
            } else {
                cost = s_route.methods[1].cost_gold;
                steps = s_route.methods[1].steps;
            }
            if (cost > 0) {
                gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
                if (gold < cost) {
                    sp_plan_note(TRAVEL_SHOP_MSG_POOR);
                    return;
                }
            }
            if (steps > 0) {
                prov = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
                if (prov < (int16_t)TRAVEL_MIN_PROVISIONS) {
                    sp_plan_note(TRAVEL_SHOP_MSG_NEEDPROV);
                    return;
                }
            }
            g_travel_method = m;
            g_bk_byte_a = TRAVEL_PLAN_RES_START;
            g_bk_byte_b = m;
            return;
        }
        if (m == TRAVEL_PLAN_LEAVE) {
            g_bk_byte_a = TRAVEL_PLAN_RES_EXIT;
            return;
        }
        if (m == TRAVEL_PLAN_PROV) {
            travel_supply_buy_banked();
            return;
        }
        /* Gear rows share the buy body (choice in g_bk_byte_a); the
         * outcome byte doubles as the gear row id, so reset it after:
         * TRAVEL_PLAN_BOOTS collides with TRAVEL_PLAN_RES_START. */
        g_bk_byte_a = m;
        travel_supply_gear_banked();
        g_bk_byte_a = TRAVEL_PLAN_RES_NONE;
    }
}
