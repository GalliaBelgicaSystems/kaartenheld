#include "travel.h"
#include "game.h"
#include "screen.h"
#include "banked.h"
#include "ui.h"
#include "rpg/state.h"
#include "game_ids.h"

#include "gear_shop_generated.h"

#pragma bank 16

/* ── Travel-demo supply-shop paint (travel-demo ROM only, bank 8) ───
 * The MenuFrame-style shop (title, gold, goods, leave, message) lives
 * here instead of bank 13 with the journey paint: bank 13 is at the
 * brim (shared item-cluster bodies + travel paint).  The fixed wrapper
 * (travel_screen.c) dispatches here for the supply view and to bank 13
 * for every other view -- sequential dispatches, never nested.
 *
 * Bank discipline (AGENTS.md 52.11.1/52.11.3): self-contained -- WRAM
 * reads (g_game state, g_travel_* staging, s_route) plus same-bank
 * consts only.  Never calls a fixed-bank function, never touches
 * di/ei, never uses * / %.  The text helpers below mirror
 * travel_paint_banked.c's protocol (diff-skip against
 * g_ui_screen_buf, attr reset when overwriting chrome): a banked body
 * cannot call across banks, so sharing one copy is impossible -- but
 * the shop never stamps chrome/strip cells, so the buffer stays ASCII
 * and every write here stays single-write fast.  KEEP IN SYNC if that
 * protocol changes.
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
 * when overwriting a non-ASCII tile (>=0x80): the shop never stamps
 * chrome, so text-on-text updates stay single-write fast. */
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

/* Supply shop (main-shop layout, no map behind it): centered title,
 * gold row, one row per good, leave row, message row.  The journey map
 * painters never run for this view, so nothing can ghost through. */
static void sp_supply_shop(void)
{
    int16_t gold;
    uint8_t i;
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    if (gold < 0) gold = 0;
    sp_text(7, 0, "SUPPLY", 6);
    /* Separator drawn, not a 20-byte literal (keeps bank 8 lean). */
    g_tp_n = 0;
    for (i = 0; i < 20; i++) {
        sp_putc('-');
    }
    sp_line_done(1);
    g_tp_n = 0;
    sp_puts("  GOLD: ");
    sp_put_u16((uint16_t)gold);
    sp_line_done(3);
    sp_supply(TRAVEL_SUPPLY_PROV, 5, "PROV");
    sp_gear(TRAVEL_SUPPLY_BOOTS, 6, "BOOTS", TRAVEL_SLOT_BOOTS);
    sp_gear(TRAVEL_SUPPLY_UMBRELLA, 7, "UMBRELLA", TRAVEL_SLOT_UMBRELLA);
    sp_gear(TRAVEL_SUPPLY_LANTERN, 8, "LANTERN", TRAVEL_SLOT_LANTERN);
    sp_text(0, 9, (g_travel_choice == TRAVEL_SUPPLY_LEAVE) ? "> LEAVE" : "  LEAVE", 20);
    if (g_travel_shop_msg == TRAVEL_SHOP_MSG_BOUGHT) {
        sp_text(0, 17, "BOUGHT!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_POOR) {
        sp_text(0, 17, "NEED GOLD!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_OWNED) {
        sp_text(0, 17, "OWNED!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_FULL) {
        sp_text(0, 17, "FULL!", 20);
    } else {
        sp_text(0, 17, "", 20);
    }
    /* Journey hero parks offscreen: the shop shows no map.  The
     * overworld and journey paints reposition OAM on exit. */
    shadow_OAM[PLAYER_SPRITE_NUM].x = 0;
    shadow_OAM[PLAYER_SPRITE_NUM].y = 0;
}

/* No-arg dispatch body: reads same_screen in g_bk_byte_a and staged
 * travel state straight from WRAM. */
void travel_supply_paint_banked(void)
{
    uint8_t same_screen;
    uint8_t y;
    same_screen = g_bk_byte_a;
    for (y = 0; y < 18; y++) {
        g_tp_row_used[y] = 0;
    }
    if (!same_screen) {
        sp_frame_clear();
    }
    sp_supply_shop();
    if (same_screen) {
        for (y = 2; y < 18; y++) {
            if (!g_tp_row_used[y]) {
                sp_text(0, y, "", 20);
            }
        }
    }
}

/* ── Supply-shop logic (bank 8, with the shop paint above) ─────────
 * Moved out of bank 11 (travel_logic_banked.c), which sits exactly at
 * 16 KB: the shop bodies read only WRAM (GameState, g_travel_* staging,
 * s_route), never banked tables, so any bank works.  The tiny GameState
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

/* ── Tiered gear access (bank-8 mirror of the bank-11 helpers) ────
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

/* Bulk provisions buy (bank 8): buys the whole locked-in quantity in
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

/* Tiered gear buy (bank 8).  In: g_bk_byte_a = supply row
 * (TRAVEL_SUPPLY_BOOTS/UMBRELLA/LANTERN).  This road's merchant stocks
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
    if (choice == TRAVEL_SUPPLY_BOOTS) {
        slot = TRAVEL_SLOT_BOOTS;
        bit = TRAVEL_GEAR_BOOTS;
    } else if (choice == TRAVEL_SUPPLY_UMBRELLA) {
        slot = TRAVEL_SLOT_UMBRELLA;
        bit = TRAVEL_GEAR_UMBRELLA;
    } else if (choice == TRAVEL_SUPPLY_LANTERN) {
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
