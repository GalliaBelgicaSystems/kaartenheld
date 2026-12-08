#pragma bank 15
/* Warning 110 (optimizer rewrote a conditional) fires on the tier-clamp
 * compares below in this TU no matter the shape (ternary, if/else, or
 * helper -- tried all three); the clamps are required, so the file-wide
 * disable matches the ten other banked bodies carrying it. */
#pragma disable_warning 110

#include <gb/gb.h>
#include <gb/cgb.h>
#include "game.h"
#include "travel.h"
#include "ui.h"
#include "banked.h"
#include "game_ids.h"
#include "item_scratch.h"
#include "gear_names_generated.h"

/* ── Travel-demo HERO gear rows (travel-demo ROM only, bank 15) ─────
 * Rows 11-14 of the HERO tab: road-gear material + usage percent per
 * slot ("LEATHER 100": tiers map to the materials in the gear JSON
 * via gear_names_generated.h).  Split out of item_status_banked.c
 * (bank 13), which the material names overflowed: the base renderer
 * keeps rows 2-10 + 15-17 and leaves 11-14 to this body.  The fixed
 * dispatch in item_screen.c runs both sequentially behind one HERO
 * render (same pattern as the DECK view-build + render pair); only one
 * banked body runs at a time, so sharing the s_ic_* WRAM scratch
 * stays safe.
 *
 * Travel-demo only (TRAVEL_SRCS): main ROMs never link this file and
 * their HERO tab keeps the blank filler.  Bank discipline
 * (AGENTS.md 52.11.1/52.11.3): self-contained -- WRAM reads +
 * same-bank name blob, raw VRAM writes via BANKED_VRAM_WRITE.  No
 * fixed-bank calls, no di/ei, no * / %.  The tg_ text/number helpers
 * mirror the bank-13 status renderer above (same buffer-checked VRAM
 * protocol): a banked body cannot call across banks, so sharing one
 * copy is impossible -- but their WRAM scratch (s_ic_* globals owned
 * by item_content_banked.c) IS shared, since the trampoline is
 * non-reentrant and only one tab renders at a time. */

/* Shared WRAM draw scratch comes from item_scratch.h (owned by
 * item_content_banked.c).  g_ui_screen_buf and ui_font_tile_base
 * come from ui.h. */

static void tg_draw_text_fast(void)
{
    uint8_t ended;
    char ch;
    uint8_t max_chars = s_ic_arg_len;
    uint8_t x = s_ic_arg_x;
    uint8_t y = s_ic_arg_y;

    if (y >= 18) return;
    if ((uint8_t)(x + max_chars) > 20) max_chars = (uint8_t)(20 - x);

    VBK_REG = 0;
    ended = (s_ic_arg_text == NULL);
    s_ic_dst = (volatile uint8_t *)(0x9800 + ((uint16_t)y << 5) + x);
    s_ic_buf = &g_ui_screen_buf[y][x];

    for (s_ic_txt_i = 0; s_ic_txt_i < max_chars; s_ic_txt_i++) {
        if (!ended) {
            ch = s_ic_arg_text[s_ic_txt_i];
            if (ch == '\0') {
                ended = 1;
                ch = ' ';
            }
        } else {
            ch = ' ';
        }
        /* Unconditional VRAM write (no skip guard): icon/chrome tiles
         * carry space buffers, so a guarded paint would leave stale
         * art in VRAM while the buffer looks correct.  Row-local
         * blank+paint never shows a full-screen wipe (AGENTS.md 36). */
        {
            uint8_t tile = (uint8_t)(ui_font_tile_base + (uint8_t)(ch - ' '));
            BANKED_VRAM_WRITE(s_ic_dst, tile);
            *s_ic_buf = ch;
        }
        s_ic_dst++;
        s_ic_buf++;
    }
}

#define TG_DRAW_TEXT(x, y, text, len) do { \
    s_ic_arg_x = (x); s_ic_arg_y = (y); s_ic_arg_text = (text); s_ic_arg_len = (len); \
    tg_draw_text_fast(); \
} while(0)

/* Decimal formatter without division (same repeated-subtraction
 * pattern as the bank-2 original: banked bodies must not pull the SDCC
 * div/mod library, AGENTS.md 52.18). */
static void tg_format_uint(uint16_t uval, char *out)
{
    uint8_t i;
    uint8_t started = 0;
    uint16_t p;
    uint8_t d;
    for (i = 0; i < 4; i++) {
        if (i == 0) p = 10000;
        else if (i == 1) p = 1000;
        else if (i == 2) p = 100;
        else p = 10;
        d = 0;
        while (uval >= p) {
            uval -= p;
            d++;
        }
        if (d != 0 || started) {
            *out++ = (char)('0' + d);
            started = 1;
        }
    }
    *out++ = (char)('0' + (uint8_t)uval);
    *out = '\0';
}

/* Right-aligned number in [start_col..end_col], padding leading cells
 * with spaces in one left-to-right pass (6-byte stack scratch: no WRAM
 * growth, AGENTS.md 52.24). */
static void tg_draw_rjust(uint8_t y, uint8_t start_col, uint8_t end_col, uint16_t v)
{
    char b[6];
    uint8_t len = 0;
    uint8_t num_col;
    tg_format_uint(v, b);
    while (b[len] != (char)0) len++;
    if (len == 0) len = 1;
    num_col = (uint8_t)(end_col - len + 1);
    if (num_col > start_col)
        TG_DRAW_TEXT(start_col, y, NULL, (uint8_t)(num_col - start_col));
    TG_DRAW_TEXT(num_col, y, b, len);
}

/* HERO value cells read the generated names blob
 * (gear_names_generated.h, compiled from the gear JSON -- the same
 * single source as the shop and logic tables).  Records are 8 bytes (7 name cells + NUL pad); the
 * value field draws the record at cols 9-16 (NULs render as blanks,
 * so no copy loop is needed) with durability right-aligned at 17-19.
 * Slot bases are cumulative record offsets emitted by the compiler, so
 * a tier reorder, addition or rename flows through with no hand copy. */

/* One gear value cell: material name + durability (no "%": row 11
 * already carries the GEAR % header).  Two inline draws reusing the
 * local helpers (no line buffer).  Tier is 1..max here (the NONE branch
 * handles 0 and the clamp below handles staged garbage), so
 * (tier - 1) cannot underflow. */
#define TG_GEAR_CELL(base, tier, dur, y) do { \
    TG_DRAW_TEXT(9, (y), &GEAR_NAMES_BLOB[(uint8_t)((base) + (uint8_t)((uint8_t)((tier) - 1) << 3))], 8); \
    tg_draw_rjust((y), 17, 19, (uint16_t)(dur)); \
} while (0)

/* Durability byte of a packed gear variable; a negative staged value
 * reads 0 (spent, never a 255% pair) -- same bit-test shape as the old
 * bank-13 st_gear_dur, which stays warning-110-clean. */
static uint8_t tg_gear_dur(int16_t v)
{
    uint8_t d;
    d = TRAVEL_GEAR_DUROF(v);
    return (d & 0x80u) ? 0 : d;
}

static void tg_draw_gear_row(uint8_t y, const char *label, uint8_t label_len,
                             uint8_t base, uint8_t tier, uint8_t max_tier,
                             uint8_t dur, uint8_t owned)
{
    if (tier > max_tier) tier = max_tier;
    TG_DRAW_TEXT(0, y, label, label_len);
    TG_DRAW_TEXT(label_len, y, NULL, (uint8_t)(9 - label_len));
    if (tier == TRAVEL_TIER_NONE) {
        TG_DRAW_TEXT(9, y, owned ? "OWNED" : "-----", 11);
    } else {
        TG_GEAR_CELL(base, tier, dur, y);
    }
}

void travel_gear_status_banked(void)
{
    Game *g = (Game *)g_bk_ptr_a;
    int16_t gear;
    int16_t bootv;
    int16_t umbv;
    if (!g) return;
    gear = g->state.variables.values[VARIABLE_ID_TRAVEL_GEAR - 1];
    bootv = g->state.variables.values[VARIABLE_ID_GEAR_BOOTS - 1];
    umbv = g->state.variables.values[VARIABLE_ID_GEAR_UMBRELLA - 1];
    TG_DRAW_TEXT(0, 11, "GEAR %", 6);
    TG_DRAW_TEXT(6, 11, NULL, 14);
    tg_draw_gear_row(12, "BOOTS", 5, GEAR_NAMES_BOOTS,
                     TRAVEL_GEAR_TIEROF(bootv), GEAR_BOOTS_TIERS,
                     tg_gear_dur(bootv),
                     (uint8_t)(((uint8_t)gear & TRAVEL_GEAR_BOOTS) != 0));
    tg_draw_gear_row(13, "UMBRELLA", 8, GEAR_NAMES_UMBRELLA,
                     TRAVEL_GEAR_TIEROF(umbv), GEAR_UMBRELLA_TIERS,
                     tg_gear_dur(umbv),
                     (uint8_t)(((uint8_t)gear & TRAVEL_GEAR_UMBRELLA) != 0));
    tg_draw_gear_row(14, "LANTERN", 7, GEAR_NAMES_LANTERN,
                     TRAVEL_LANTERN_TIEROF(gear), GEAR_LANTERN_TIERS,
                     tg_gear_dur(gear),
                     (uint8_t)(((uint8_t)gear & TRAVEL_GEAR_LANTERN) != 0));
}
