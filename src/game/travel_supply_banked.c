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

/* Previewed method's step count and event frequency (constant indices:
 * variable stride would need *, AGENTS.md 52.18). */
static uint8_t sp_preview_steps(void)
{
    return (g_travel_method == 0) ? s_route.methods[0].steps : s_route.methods[1].steps;
}

static uint8_t sp_preview_freq(void)
{
    return (g_travel_method == 0) ? s_route.methods[0].frequency : s_route.methods[1].frequency;
}

/* One voyage row: "> CARRIAGE 250G" or "> WALK 10D". */
static void sp_voyage(uint8_t idx, uint8_t y, uint8_t method)
{
    int16_t cost;
    uint8_t steps;
    if (method == 0) {
        cost = s_route.methods[0].cost_gold;
        if (cost < 0) cost = 0;
        g_tp_n = 0;
        tp_putc((idx == g_travel_choice) ? '>' : ' ');
        tp_putc(' ');
        tp_puts(s_route.methods[0].name);
        tp_putc(' ');
        tp_put_u16((uint16_t)cost);
        tp_putc('G');
        tp_line_done(y);
        return;
    }
    steps = s_route.methods[1].steps;
    g_tp_n = 0;
    tp_putc((idx == g_travel_choice) ? '>' : ' ');
    tp_putc(' ');
    tp_puts(s_route.methods[1].name);
    tp_putc(' ');
    tp_put_u16((uint16_t)steps);
    tp_putc('D');
    tp_line_done(y);
}

/* Detail block for the previewed method (DAYS/NEED staged by bank 17). */
static void sp_detail(void)
{
    int16_t have;
    uint8_t freq;
    uint8_t i;
    uint8_t icon;
    have = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
    if (have < 0) have = 0;
    if (sp_preview_steps() == 0) {
        tp_text(0, 6, "INSTANT ARRIVAL", 20);
        tp_text(0, 7, "NO PROV NO EVENTS", 20);
        tp_text(0, 8, "", 20);
        tp_text(0, 9, "DANGER NONE", 20);
        return;
    }
    g_tp_n = 0;
    tp_puts("DAYS ~");
    tp_put_u16((uint16_t)s_route.est_days);
    tp_puts(" NEED ~");
    tp_put_u16((uint16_t)g_travel_left);
    tp_line_done(6);
    g_tp_n = 0;
    tp_puts("HAVE ");
    tp_put_u16((uint16_t)have);
    tp_puts(" BURN ");
    tp_put_u16((uint16_t)g_travel_wrate);
    tp_puts("/D");
    tp_line_done(7);
    tp_text(0, 8, "NEXT ", 5);
    for (i = 0; i < 4; i++) {
        icon = (i < s_route.est_days) ? tp_wx_icon(g_travel_wx_future[i]) : 0xFF;
        if (icon == 0xFF) {
            tp_blank_span((uint8_t)(5 + i), (uint8_t)(6 + i), 8);
        } else {
            tp_cell((uint8_t)(5 + i), 8, icon);
        }
    }
    tp_text(9, 8, "", 11);
    freq = sp_preview_freq();
    if (freq == 0) {
        tp_text(0, 9, "DANGER NONE", 20);
    } else if (freq <= 8) {
        tp_text(0, 9, "DANGER CALM", 20);
    } else {
        tp_text(0, 9, "DANGER ROUGH", 20);
    }
}

/* Centered one-line text (space-padded to 20 cols). */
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
        tp_sync_write(g_tp_dst, (uint8_t)(TP_STRIP_VRAM_BASE + tile));
        *g_tp_buf = mark;
        tp_attr_write(g_tp_dst, g_tp_strip_slots[pal]);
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
                tp_blank_span(x, (uint8_t)(x + 1), r);
            }
            i++;
        }
    }
    for (x = 2; x < 18; x++) {
        if (x == 2) {
            tp_cell(x, 12, TCHROME_START_MARKER_BROWN_TOP);
        } else if (x == 17) {
            tp_cell(x, 12, TCHROME_ENDING_FLAG_MARKER_BROWN_TOP);
        } else {
            dot = 0;
            if (sp_preview_steps() > 0) {
                for (k = 0; k < g_travel_mcount; k++) {
                    if (g_travel_mpos[k] == x) {
                        dot = 1;
                    }
                }
            }
            tp_cell(x, 12, dot ? TCHROME_STEP_MARKER_BROWN_TOP
                               : TCHROME_BLACK_EMPTY_BROWN_TOP);
        }
    }
}

/* Voyage board / merchant shop message row (row 17). */
static void sp_plan_msg(void)
{
    if (g_travel_shop_msg == TRAVEL_SHOP_MSG_BOUGHT) {
        tp_text(0, 17, "BOUGHT!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_POOR) {
        tp_text(0, 17, "NEED GOLD!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_OWNED) {
        tp_text(0, 17, "OWNED!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_FULL) {
        tp_text(0, 17, "FULL!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_NEEDPROV) {
        tp_text(0, 17, "NEED PROV!", 20);
    } else {
        tp_text(0, 17, "", 20);
    }
}

/* Shared board/shop header: centered title, road name, 20-dash rule, GOLD. */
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
    sp_plan_header("DESTINATION:", 12);
    sp_voyage(TRAVEL_PLAN_CARRIAGE, 4, 0);
    sp_voyage(TRAVEL_PLAN_WALK, 5, 1);
    sp_detail();
    sp_strip_preview();
    tp_text(0, 13, (g_travel_choice == TRAVEL_PLAN_LEAVE) ? "> LEAVE" : "  LEAVE", 20);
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
        tp_frame_clear();
        if (g_travel_phase == TRAVEL_PHASE_BOARD) {
            tp_strip_load();
        }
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
