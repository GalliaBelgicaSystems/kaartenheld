#include "travel.h"
#include "travel_paint_b16.h"
#include "game.h"
#include "screen.h"
#include "banked.h"
#include "ui.h"
#include "rpg/state.h"
#include "game_ids.h"

#include "gear_shop_generated.h"

#pragma bank 16

/* ── Voyage-board & roadside-shop paint (travel-demo ROM, bank 16) ──
 * Shares bank 16 with travel_paint_banked.c and calls its tp_*
 * primitives directly (no duplicated VRAM/text/chrome/strip code).
 * All input and buy mutations live in bank 17 (travel_logic_banked.c)
 * next to the shared GameState/gear helpers.
 *
 * Bank discipline (AGENTS.md 52.11.1/52.11.3): self-contained -- WRAM
 * reads + same-bank consts/helpers only.  No fixed-bank calls, no
 * di/ei, no * / %.
 */

/* Read-only gear display helpers (for sp_gear row labels). */
static uint8_t sp_gear_max(uint8_t slot)
{
    if (slot == TRAVEL_SLOT_LANTERN) return GEAR_LANTERN_TIERS;
    if (slot == TRAVEL_SLOT_UMBRELLA) return GEAR_UMBRELLA_TIERS;
    return GEAR_BOOTS_TIERS;
}

static uint8_t sp_gear_tier(uint8_t slot)
{
    int16_t v;
    uint8_t max;
    uint8_t tier;
    max = sp_gear_max(slot);
    if (slot == TRAVEL_SLOT_BOOTS) {
        v = g_game.state.variables.values[VARIABLE_ID_GEAR_BOOTS - 1];
        tier = TRAVEL_GEAR_TIEROF(v);
    } else if (slot == TRAVEL_SLOT_UMBRELLA) {
        v = g_game.state.variables.values[VARIABLE_ID_GEAR_UMBRELLA - 1];
        tier = TRAVEL_GEAR_TIEROF(v);
    } else {
        v = g_game.state.variables.values[VARIABLE_ID_TRAVEL_GEAR - 1];
        tier = TRAVEL_LANTERN_TIEROF(v);
    }
    if (tier > max) tier = max;
    return tier;
}

static uint8_t sp_gear_dur(uint8_t slot)
{
    int16_t v;
    if (slot == TRAVEL_SLOT_BOOTS) {
        v = g_game.state.variables.values[VARIABLE_ID_GEAR_BOOTS - 1];
    } else if (slot == TRAVEL_SLOT_UMBRELLA) {
        v = g_game.state.variables.values[VARIABLE_ID_GEAR_UMBRELLA - 1];
    } else {
        v = g_game.state.variables.values[VARIABLE_ID_TRAVEL_GEAR - 1];
    }
    if (v < 0) return 0;
    return TRAVEL_GEAR_DUROF(v);
}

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

/* Shared "> LABEL " row head (provisions + gear rows share one copy). */
static void sp_row_head(uint8_t idx, const char *label)
{
    g_tp_n = 0;
    tp_putc((idx == g_travel_choice) ? '>' : ' ');
    tp_putc(' ');
    tp_puts(label);
    tp_putc(' ');
}

/* One supply row: "> PROV 36 <5> 10G". */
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
    tp_put_u16((uint16_t)count);
    tp_putc(' ');
    tp_putc('<');
    tp_put_u16((uint16_t)qty);
    tp_putc('>');
    tp_putc(' ');
    tp_put_u16(total);
    tp_putc('G');
    tp_line_done(y);
}

/* One gear row: "> BOOTS 50G", "> BOOTS FIX 120G", or "> BOOTS MAX". */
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
        tp_puts("MAX");
    } else if (tier == stock) {
        tp_puts("FIX ");
        tp_put_u16((uint16_t)sp_gear_fix_price(slot, stock, dur));
        tp_putc('G');
    } else {
        tp_put_u16((uint16_t)sp_gear_price(slot, stock));
        tp_putc('G');
    }
    tp_line_done(y);
}

/* Non-ASCII diff-skip marks (>= 0x80, clear of chrome 0x80..0xD3 and
 * strip 0xE0..0xFD) for voyage-board special tiles. */
#define SP_MARK_ARROW   ((char)0xD4u)
#define SP_MARK_START_1 ((char)0xD5u)
#define SP_MARK_START_2 ((char)0xD6u)
#define SP_MARK_START_3 ((char)0xD7u)
#define SP_MARK_HEART   ((char)0xD8u)

/* Previewed method's step count, gold cost, frequency, and label
 * (constant indices: variable stride would need *, AGENTS.md 52.18). */
static uint8_t sp_preview_steps(void)
{
    return (g_travel_method == 0) ? s_route.methods[0].steps : s_route.methods[1].steps;
}

static int16_t sp_preview_cost(void)
{
    int16_t c;
    c = (g_travel_method == 0) ? s_route.methods[0].cost_gold : s_route.methods[1].cost_gold;
    return (c < 0) ? 0 : c;
}

static uint8_t sp_preview_freq(void)
{
    return (g_travel_method == 0) ? s_route.methods[0].frequency : s_route.methods[1].frequency;
}

static const char *sp_preview_name(void)
{
    return (g_travel_method == 0) ? s_route.methods[0].name : s_route.methods[1].name;
}

/* Signpost chrome on the left edge (cols 0-3, rows 2-14). */
static void sp_board_signpost(void)
{
    uint8_t r;
    tp_blank_span(0, 1, 2);
    tp_cell(1, 2, TCHROME_SIGN_1);
    tp_cell(2, 2, TCHROME_SIGN_2);
    tp_cell(3, 2, TCHROME_SIGN_3);
    tp_blank_span(4, 20, 2);

    tp_blank_span(0, 1, 3);
    tp_cell(1, 3, TCHROME_SIGN_4);
    tp_cell(2, 3, TCHROME_SIGN_5);
    tp_cell(3, 3, TCHROME_SIGN_6);
    tp_blank_span(4, 5, 3);

    tp_blank_span(0, 2, 4);
    tp_cell(2, 4, TCHROME_SIGN_7);
    tp_cell(3, 4, TCHROME_SIGN_8);
    tp_blank_span(4, 5, 4);

    tp_cell(0, 5, TCHROME_SIGN_9);
    tp_cell(1, 5, TCHROME_SIGN_10);
    tp_cell(2, 5, TCHROME_SIGN_11);
    tp_cell(3, 5, TCHROME_SIGN_12);
    tp_blank_span(4, 20, 5);

    tp_blank_span(0, 1, 6);
    tp_cell(1, 6, TCHROME_SIGN_13);
    tp_cell(2, 6, TCHROME_SIGN_14);
    tp_cell(3, 6, TCHROME_SIGN_15);

    for (r = 7; r <= 13; r++) {
        tp_blank_span(0, 2, r);
        tp_cell(2, r, TCHROME_MID_POLE);
    }
    tp_blank_span(3, 20, 9);
    tp_blank_span(3, 20, 13);

    tp_blank_span(0, 2, 14);
    tp_cell(2, 14, TCHROME_BOTTOM_POLE);
    tp_blank_span(3, 20, 14);
}

/* Header row (row 1): "----TRAVEL----" over cols 5-18. */
static void sp_board_header(void)
{
    uint8_t x;
    tp_blank_span(0, 20, 0);
    tp_blank_span(0, 5, 1);
    for (x = 5; x < 9; x++) tp_cell(x, 1, TCHROME_BOX_T);
    tp_text(9, 1, "TRAVEL", 6);
    for (x = 15; x < 19; x++) tp_cell(x, 1, TCHROME_BOX_T);
    tp_blank_span(19, 20, 1);
}

/* Selector row (row 3 TO:, row 4 BY:): cursor at col 5, label at
 * cols 6-9, value at cols 10..(10+len-1), arrow triangle right after. */
static void sp_board_selector(uint8_t y, uint8_t selected,
                              const char *tag, const char *val)
{
    uint8_t len;
    uint8_t ax;
    tp_digit(5, y, selected ? '>' : ' ');
    tp_text(6, y, tag, 4);
    len = 0;
    while (len < 8 && val[len] != '\0') len++;
    if (len > 0) {
        tp_text(10, y, val, len);
    }
    ax = (uint8_t)(10 + len);
    tp_raw_tile(ax, y, UI_TILE_TRAVEL_ARROW, SP_MARK_ARROW, 1);
    tp_blank_span((uint8_t)(ax + 1), 20, y);
}

/* Trip details block (rows 6-8): DAYS + burn/DAY, data-driven FORECAST
 * icons, and DANGER skull icons.  Instant methods (steps == 0) show
 * INSTANT <cost>G and zero skulls instead of march details. */
static void sp_board_details(void)
{
    uint8_t steps;
    uint8_t est;
    uint8_t rate;
    uint8_t tens;
    uint8_t ones;
    uint8_t i;
    uint8_t n;
    uint8_t icon;
    uint8_t freq;
    uint8_t skulls;
    steps = sp_preview_steps();
    if (steps == 0) {
        tp_blank_span(4, 8, 6);
        g_tp_n = 0;
        tp_puts("INSTANT ");
        tp_put_u16((uint16_t)sp_preview_cost());
        tp_putc('G');
        g_tp_line[g_tp_n] = '\0';
        tp_text(8, 6, g_tp_line, 12);
        tp_blank_span(3, 20, 7);
    } else {
        est = s_route.est_days;
        if (est > 99) est = 99;
        tens = 0;
        ones = est;
        while (ones >= 10) {
            ones = (uint8_t)(ones - 10);
            tens++;
        }
        if (tens > 0) {
            tp_blank_span(4, 7, 6);
            tp_digit(7, 6, (char)('0' + tens));
        } else {
            tp_blank_span(4, 8, 6);
        }
        tp_digit(8, 6, (char)('0' + ones));
        tp_cell(9, 6, TCHROME_DA_ICON);
        tp_cell(10, 6, TCHROME_YS_ICON);
        tp_blank_span(11, 12, 6);
        rate = g_travel_wrate;
        if (rate > 9) rate = 9;
        tp_digit(12, 6, (char)('0' + rate));
        tp_cell(13, 6, TCHROME_SUPPLIES_ICON);
        tp_cell(14, 6, TCHROME_SLASH_D_ICON);
        tp_cell(15, 6, TCHROME_AY_ICON);
        tp_blank_span(16, 20, 6);

        tp_blank_span(3, 8, 7);
        tp_cell(8, 7, TCHROME_FO_ICON);
        tp_cell(9, 7, TCHROME_RE_ICON);
        tp_cell(10, 7, TCHROME_CAS_ICON);
        tp_cell(11, 7, TCHROME_T_ICON);
        n = s_route.est_days;
        if (n > TRAVEL_WX_FORECAST_MAX) n = TRAVEL_WX_FORECAST_MAX;
        for (i = 0; i < TRAVEL_WX_FORECAST_MAX; i++) {
            icon = (i < n) ? tp_wx_icon(g_travel_wx_future[i]) : 0xFF;
            if (icon == 0xFF) {
                tp_blank_span((uint8_t)(12 + i), (uint8_t)(13 + i), 7);
            } else {
                tp_cell((uint8_t)(12 + i), 7, icon);
            }
        }
    }

    tp_blank_span(3, 8, 8);
    tp_cell(8, 8, TCHROME_DA_DANGER_ICON);
    tp_cell(9, 8, TCHROME_NG_ICON);
    tp_cell(10, 8, TCHROME_ER_ICON);
    tp_blank_span(11, 12, 8);
    freq = sp_preview_freq();
    if (freq == 0) {
        skulls = 0;
    } else if (freq <= 6) {
        skulls = 1;
    } else if (freq <= 12) {
        skulls = 2;
    } else {
        skulls = 3;
    }
    for (i = 0; i < 3; i++) {
        if (i < skulls) {
            tp_cell((uint8_t)(12 + i), 8, TCHROME_SKULL);
        } else {
            tp_blank_span((uint8_t)(12 + i), (uint8_t)(13 + i), 8);
        }
    }
    tp_blank_span(15, 20, 8);
}

/* Rounded confirm box (rows 10-12, cols 6-18): [START] TRAVEL. */
static void sp_board_start_box(void)
{
    uint8_t x;
    tp_blank_span(3, 6, 10);
    tp_cell(6, 10, TCHROME_BOX_TL);
    for (x = 7; x < 18; x++) tp_cell(x, 10, TCHROME_BOX_T);
    tp_cell(18, 10, TCHROME_BOX_TR);
    tp_blank_span(19, 20, 10);

    tp_blank_span(3, 5, 11);
    tp_digit(5, 11, (g_travel_choice == TRAVEL_PLAN_GO) ? '>' : ' ');
    tp_cell(6, 11, TCHROME_BOX_L);
    tp_raw_tile(7, 11, UI_TILE_BUTTON_START_1, SP_MARK_START_1, 1);
    tp_raw_tile(8, 11, UI_TILE_BUTTON_START_2, SP_MARK_START_2, 1);
    tp_raw_tile(9, 11, UI_TILE_BUTTON_START_3, SP_MARK_START_3, 1);
    tp_blank_span(10, 11, 11);
    tp_text(11, 11, "TRAVEL", 6);
    tp_blank_span(17, 18, 11);
    tp_cell(18, 11, TCHROME_BOX_R);
    tp_blank_span(19, 20, 11);

    tp_blank_span(3, 6, 12);
    tp_cell(6, 12, TCHROME_BOX_BL);
    for (x = 7; x < 18; x++) tp_cell(x, 12, TCHROME_BOX_B);
    tp_cell(18, 12, TCHROME_BOX_BR);
    tp_blank_span(19, 20, 12);
}

/* Bottom status bar (row 17): [heart] HP  GOLDG  PROV[bag]. */
static void sp_board_status(void)
{
    int16_t gold;
    int16_t prov;
    uint8_t px;
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    if (gold < 0) gold = 0;
    prov = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
    if (prov < 0) prov = 0;
    if (prov > 99) prov = 99;
    tp_blank_span(0, 1, 17);
    tp_raw_tile(1, 17, UI_TILE_TRAVEL_HEART, SP_MARK_HEART, 5);
    g_tp_n = 0;
    tp_put_u16((uint16_t)g_game.state.party.members[0].hp);
    g_tp_line[g_tp_n] = '\0';
    tp_text(2, 17, g_tp_line, 3);
    g_tp_n = 0;
    tp_put_u16((uint16_t)gold);
    tp_putc('G');
    g_tp_line[g_tp_n] = '\0';
    tp_text(5, 17, g_tp_line, 6);
    g_tp_n = 0;
    tp_put_u16((uint16_t)prov);
    g_tp_line[g_tp_n] = '\0';
    px = (uint8_t)(11 + g_tp_n);
    tp_text(11, 17, g_tp_line, g_tp_n);
    tp_cell(px, 17, TCHROME_SUPPLIES_ICON);
    if ((uint8_t)(px + 1) < 20) {
        tp_blank_span((uint8_t)(px + 1), 20, 17);
    }
}

/* Centered one-line text (space-padded to 20 cols; merchant shop). */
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
        tp_putc(' ');
    }
    tp_puts(s);
    tp_line_done(y);
}

/* Message row: row 15 (cols 5-19) on the voyage board so the row-17
 * status bar stays intact; row 17 on the roadside merchant shop. */
static void sp_plan_msg(void)
{
    uint8_t y;
    uint8_t x;
    uint8_t w;
    const char *msg;
    if (g_travel_shop_msg == TRAVEL_SHOP_MSG_BOUGHT) {
        msg = "BOUGHT!";
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_POOR) {
        msg = "NEED GOLD!";
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_OWNED) {
        msg = "OWNED!";
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_FULL) {
        msg = "FULL!";
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_NEEDPROV) {
        msg = "NEED PROV!";
    } else {
        msg = "";
    }
    if (g_travel_phase == TRAVEL_PHASE_BOARD) {
        y = 15;
        x = 6;
        w = 14;
        tp_blank_span(0, 6, 15);
    } else {
        y = 17;
        x = 0;
        w = 20;
    }
    tp_text(x, y, msg, w);
}

/* Shared merchant-shop header: centered title, road name, rule, GOLD. */
static void sp_plan_header(const char *title, uint8_t maxlen)
{
    int16_t gold;
    uint8_t i;
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    if (gold < 0) gold = 0;
    sp_centered(0, title, maxlen);
    sp_centered(1, s_route.name, TRAVEL_TEXT_LEN);
    g_tp_n = 0;
    for (i = 0; i < 20; i++) {
        tp_putc('-');
    }
    tp_line_done(2);
    g_tp_n = 0;
    tp_puts("  GOLD: ");
    tp_put_u16((uint16_t)gold);
    tp_line_done(3);
}

static void sp_plan_voyage(void)
{
    sp_board_header();
    sp_board_signpost();
    sp_board_selector(3, (uint8_t)(g_travel_choice == TRAVEL_PLAN_DEST),
                      "TO: ", s_route.dest_name);
    sp_board_selector(4, (uint8_t)(g_travel_choice == TRAVEL_PLAN_METHOD),
                      "BY: ", sp_preview_name());
    sp_board_details();
    sp_board_start_box();
    tp_blank_span(0, 20, 16);
    sp_board_status();
}

static void sp_plan_shop(void)
{
    int16_t have;
    have = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
    if (have < 0) have = 0;
    sp_plan_header("SUPPLY", 6);
    g_tp_n = 0;
    tp_puts("  HAVE: ");
    tp_put_u16((uint16_t)have);
    tp_line_done(4);
    sp_supply(TRAVEL_PLAN_PROV, 5, "PROV");
    sp_gear(TRAVEL_PLAN_BOOTS, 6, "BOOTS", TRAVEL_SLOT_BOOTS);
    sp_gear(TRAVEL_PLAN_UMBRELLA, 7, "UMBRELLA", TRAVEL_SLOT_UMBRELLA);
    sp_gear(TRAVEL_PLAN_LANTERN, 8, "LANTERN", TRAVEL_SLOT_LANTERN);
    tp_text(0, 9, (g_travel_choice == TRAVEL_PLAN_LEAVE) ? "> LEAVE" : "  LEAVE", 20);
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
        tp_chrome_tiles_load();
        tp_frame_clear();
    }
    if (g_travel_phase == TRAVEL_PHASE_SHOP) {
        sp_plan_shop();
    } else {
        sp_plan_voyage();
    }
    sp_plan_msg();
    if (same_screen) {
        for (y = 2; y < 18; y++) {
            if (!g_tp_row_used[y]) {
                tp_text(0, y, "", 20);
            }
        }
    }
}
