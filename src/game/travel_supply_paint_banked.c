#include "travel.h"
#include "game.h"
#include "screen.h"
#include "banked.h"
#include "ui.h"
#include "rpg/state.h"
#include "game_ids.h"

#pragma bank 8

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

/* File-static scratch (WRAM, never stack: AGENTS.md 52.14). */
static char s8_line[21];
static uint8_t s8_row_used[18];
static uint8_t s8_n;
static volatile uint8_t *s8_dst;
static char *s8_buf;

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
    if (s8_n < 20) s8_line[s8_n++] = ch;
}

static void sp_puts(const char *s)
{
    if (!s) return;
    while (*s != '\0' && s8_n < 20) {
        s8_line[s8_n++] = *s++;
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
    s8_row_used[y] = 1;
    if ((uint8_t)(x + max_chars) > 20) max_chars = (uint8_t)(20 - x);
    VBK_REG = 0;
    ended = (text == NULL);
    s8_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
    s8_buf = &g_ui_screen_buf[y][x];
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
        old = (uint8_t)*s8_buf;
        if (old != (uint8_t)ch) {
            sp_sync_write(s8_dst, (uint8_t)(ui_font_tile_base + (uint8_t)(ch - ' ')));
            *s8_buf = ch;
            if (old >= 0x80u) {
                sp_attr_write(s8_dst, 0);
            }
        }
        s8_dst++;
        s8_buf++;
    }
}

static void sp_line_done(uint8_t y)
{
    s8_line[s8_n] = '\0';
    sp_text(0, y, s8_line, 20);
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
    s8_n = 0;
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

/* One gear row: "> BOOTS 50G" or "  BOOTS OWNED".  Owned state is
 * read live from the gear bitmask so a purchase repaints at once. */
static void sp_gear(uint8_t idx, uint8_t y, const char *label,
                    uint8_t price, uint8_t bit)
{
    int16_t gear;
    uint8_t owned;
    gear = g_game.state.variables.values[VARIABLE_ID_TRAVEL_GEAR - 1];
    owned = (uint8_t)(((uint8_t)gear & bit) != 0);
    sp_row_head(idx, label);
    if (owned) {
        sp_puts("OWNED");
    } else {
        sp_put_u16((uint16_t)price);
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
    s8_n = 0;
    for (i = 0; i < 20; i++) {
        sp_putc('-');
    }
    sp_line_done(1);
    s8_n = 0;
    sp_puts("  GOLD: ");
    sp_put_u16((uint16_t)gold);
    sp_line_done(3);
    sp_supply(TRAVEL_SUPPLY_PROV, 5, "PROV");
    sp_gear(TRAVEL_SUPPLY_BOOTS, 6, "BOOTS",
            TRAVEL_GEAR_BOOTS_PRICE, TRAVEL_GEAR_BOOTS);
    sp_gear(TRAVEL_SUPPLY_UMBRELLA, 7, "UMBRELLA",
            TRAVEL_GEAR_UMBRELLA_PRICE, TRAVEL_GEAR_UMBRELLA);
    sp_gear(TRAVEL_SUPPLY_LANTERN, 8, "LANTERN",
            TRAVEL_GEAR_LANTERN_PRICE, TRAVEL_GEAR_LANTERN);
    sp_text(0, 9, (g_travel_choice == TRAVEL_SUPPLY_LEAVE) ? "> LEAVE" : "  LEAVE", 20);
    if (g_travel_shop_msg == TRAVEL_SHOP_MSG_BOUGHT) {
        sp_text(0, 17, "BOUGHT!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_POOR) {
        sp_text(0, 17, "NEED GOLD!", 20);
    } else if (g_travel_shop_msg == TRAVEL_SHOP_MSG_OWNED) {
        sp_text(0, 17, "OWNED!", 20);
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
        s8_row_used[y] = 0;
    }
    if (!same_screen) {
        sp_frame_clear();
    }
    sp_supply_shop();
    if (same_screen) {
        for (y = 2; y < 18; y++) {
            if (!s8_row_used[y]) {
                sp_text(0, y, "", 20);
            }
        }
    }
}
