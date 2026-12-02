#pragma bank 13
#pragma disable_warning 110

#include <gb/gb.h>
#include <gb/cgb.h>
#include "game.h"
#include "travel.h"
#include "ui.h"
#include "banked.h"
#include "game_ids.h"

/* Blank-loop bound for the HERO filler rows (shared with the gear
 * block below): demo builds show gear on rows 11-14, main ROMs keep
 * the original single blank loop bit-identical. */
#ifdef TRAVEL_DEMO
#define ST_HERO_BLANK_TOP 11
#else
#define ST_HERO_BLANK_TOP 11
#endif

/* ── HERO-tab content, bank-13 body ────────────────────────────────
 * The hero/wallet summary + hero-status portrait moved out of
 * bank 2 (item_content_banked.c), which sits hard against 16 KB in the
 * debug build (AGENTS.md 52.18/55.5).  It reads no banked tables -- only
 * the staged Game*, always-mapped WRAM and UI tile ids -- so any bank
 * with room works; bank 13 (fresh for the QUEST/GEMS cluster) has it.
 * The bank-2 header/dispatch it left behind keeps DECK only.
 *
 * ABI: the fixed dispatch in item_screen.c sends TAB_DECK to bank 2 and
 * everything else to bank 13's item_gem_render_banked, which forwards
 * TAB_HERO here in-bank (same pattern as the QUEST forward).  Reads the
 * staged Game* (g_bk_ptr_a) and always-mapped WRAM; calls no
 * fixed-bank functions. */

/* Shared draw scratch owned by item_content_banked.c (same note as the
 * QUEST/GEMS bodies): the trampoline is non-reentrant and only one tab
 * renders at a time. */
extern char g_ui_screen_buf[18][21];
extern uint8_t ui_font_tile_base;
extern volatile uint8_t *s_ic_dst;
extern char *s_ic_buf;
extern uint8_t s_ic_txt_i;
extern uint8_t s_ic_arg_x;
extern uint8_t s_ic_arg_y;
extern uint8_t s_ic_arg_len;
extern const char *s_ic_arg_text;
#ifdef DEBUG_BUILD
extern uint8_t g_tilemap_mirror[32 * 32];
#endif

static void st_draw_text_fast(void)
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

#define ST_DRAW_TEXT(x, y, text, len) do { \
    s_ic_arg_x = (x); s_ic_arg_y = (y); s_ic_arg_text = (text); s_ic_arg_len = (len); \
    st_draw_text_fast(); \
} while(0)

/* Tab header: single source of truth is menu_tabs_snippet.h (compiled
 * per bank: banked bodies cannot call across banks, AGENTS.md 52.11.1).
 * HERO cursor col 11. */
#define MENU_NEED_ATTR_CLEAR
#define MENU_TAB_DRAW_TEXT ST_DRAW_TEXT
#include "menu_tabs_snippet.h"

/* Decimal formatter without division (same repeated-subtraction
 * pattern as the bank-2 original: banked bodies must not pull the SDCC
 * div/mod library, AGENTS.md 52.18). */
static void st_format_uint(uint16_t uval, char *out)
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

/* Forward declaration: defined with the number helpers below, used
 * by the gear rows (C89, one definition each). */
static void st_draw_rjust(uint8_t y, uint8_t start_col, uint8_t end_col,
                          uint16_t v);

/* Right-aligned number in [start_col..end_col], padding leading cells
 * with spaces in one left-to-right pass (6-byte stack scratch: no WRAM
 * growth, AGENTS.md 52.24). */
static void st_draw_rjust(uint8_t y, uint8_t start_col, uint8_t end_col, uint16_t v)
{
    char b[6];
    uint8_t len = 0;
    uint8_t num_col;
    st_format_uint(v, b);
    while (b[len] != (char)0) len++;
    if (len == 0) len = 1;
    num_col = (uint8_t)(end_col - len + 1);
    if (num_col > start_col)
        ST_DRAW_TEXT(start_col, y, NULL, (uint8_t)(num_col - start_col));
    ST_DRAW_TEXT(num_col, y, b, len);
}

/* Icon cell stamp (VRAM tile + buffer space, LCD-on safe). */
static void st_stamp_icon(uint8_t y, uint8_t x, uint8_t tile)
{
    s_ic_buf = &g_ui_screen_buf[y][x];
    *s_ic_buf = ' ';
    s_ic_dst = (volatile uint8_t *)(0x9800u + ((uint16_t)y << 5) + x);
    VBK_REG = 0;
    BANKED_VRAM_WRITE(s_ic_dst, tile);
}

/* Hero-status portrait slot table (bank-13 copy of the bank-11 stream
 * table s_menus_hero_slots: 16 cells, header order row-major from
 * sheet (12,0).  KEEP IN SYNC -- banked bodies cannot share tables
 * across banks (AGENTS.md 52.11.1). */
static const uint8_t s_st_hero_slots[16] = {
    220u, 221u, 222u, 223u, 224u, 225u, 226u, 227u,
    232u, 233u, 234u, 235u, 242u, 243u, 244u, 246u
};

/* OAM sweep for the HERO tab (entries 1-34): the DECK list paints
 * element icons over per-row cells, so entering this tab must hide
 * them (same as the QUEST/GEMS tabs).  WRAM shadow OAM only. */
static void st_actor_hide(uint8_t entry)
{
    volatile uint8_t *re;
    re = (volatile uint8_t *)(0xC000u + ((uint16_t)entry << 2));
    re[0] = 0;
    re[2] = 0;
}

void item_status_render_banked(void)
{
    Game *g = (Game *)g_bk_ptr_a;
    uint8_t e;
    uint8_t hx;
    uint8_t hy;
    if (!g) return;

    menu_clear_content_attrs();

    /* Hide any card art OAM inherited from the DECK list. */
    for (e = 1; e <= 34; e++) {
        st_actor_hide(e);
    }

    menu_draw_tabs(11);

    /* Strict top-to-bottom single-pass paint (rows 2..17), every cell
     * written once. */
    ST_DRAW_TEXT(0, 2, NULL, 20);

    {
        uint8_t hp = g->state.party.members[0].hp;
        uint8_t max_hp = g->state.party.members[0].max_hp;
        if (hp >= 100 || max_hp >= 100) {
            ST_DRAW_TEXT(0, 3, "HP ", 3);
            st_draw_rjust(3, 3, 5, (uint16_t)hp);
            ST_DRAW_TEXT(6, 3, "/", 1);
            st_draw_rjust(3, 7, 9, (uint16_t)max_hp);
            st_stamp_icon(3, 10, UI_TILE_MENUS_HP_ICON);
            ST_DRAW_TEXT(11, 3, NULL, 2);
        } else {
            ST_DRAW_TEXT(0, 3, "HP  ", 4);
            st_draw_rjust(3, 4, 5, (uint16_t)hp);
            ST_DRAW_TEXT(6, 3, "/", 1);
            st_draw_rjust(3, 7, 8, (uint16_t)max_hp);
            st_stamp_icon(3, 9, UI_TILE_MENUS_HP_ICON);
            ST_DRAW_TEXT(10, 3, NULL, 3);
        }
    }
    ST_DRAW_TEXT(0, 4, "AP ", 3);
    st_draw_rjust(4, 3, 8,
        (uint16_t)g->state.variables.values[VARIABLE_ID_ENERGY_POOL - 1]);
    st_stamp_icon(4, 9, UI_TILE_MENUS_AP_ICON);
    ST_DRAW_TEXT(10, 4, NULL, 3);

    ST_DRAW_TEXT(0, 5, "GOLD", 4);
    st_draw_rjust(5, 4, 8, (uint16_t)g->state.currency.amount[0]);
    ST_DRAW_TEXT(9, 5, "G", 4);

    ST_DRAW_TEXT(0, 6, "DECK", 4);
    st_draw_rjust(6, 4, 8, (uint16_t)g->state.cards.deck.count);
    st_stamp_icon(6, 9, UI_TILE_DECK_ICON);
    ST_DRAW_TEXT(10, 6, NULL, 3);

    /* Hero-status portrait ("hero status RC", sheet cols 12-15): 4x4
     * at cols 13-16, rows 3-6, plus cols 17-19 tail spaces. */
    for (hy = 0; hy < 4; hy++) {
        for (hx = 0; hx < 4; hx++)
            st_stamp_icon((uint8_t)(3 + hy), (uint8_t)(13 + hx),
                s_st_hero_slots[(uint8_t)((uint8_t)(hy << 2) + hx)]);
        ST_DRAW_TEXT(17, (uint8_t)(3 + hy), NULL, 3);
    }

    {
        int16_t arrows =
            g->state.currency.amount[CURRENCY_ID_ARROWS - 1];
        ST_DRAW_TEXT(0, 7, "ARROWS", 6);
        st_draw_rjust(7, 6, 8,
            (uint16_t)(arrows < 0 ? 0 : arrows));
        st_stamp_icon(7, 9, UI_TILE_MENUS_STATUS_ARROW);
#ifdef DEBUG_BUILD
        /* ITEM painters do not maintain the tile mirror; pin this one
         * cell (same pattern as the battle quiver) so the harness can
         * assert the arrow icon id. */
        g_tilemap_mirror[7 * 32 + 9] = UI_TILE_MENUS_STATUS_ARROW;
#endif
        ST_DRAW_TEXT(10, 7, NULL, 10);
    }

    for (hy = 8; hy <= 10; hy++)
        ST_DRAW_TEXT(0, hy, NULL, 20);

#ifdef TRAVEL_DEMO
    /* Travel-demo road gear (bought in the supply shop): tier digit +
     * wear percentage per slot (" 2      85" = tier 2 at 85%; tiers
     * 1/2/3 map to the materials in travel.h), legacy flat bits
     * ("OWNED", debug staging only) or "-----".  Rows 11-14 sit under
     * the blank filler, above the row-15 border.  Main ROMs keep the
     * single blank loop below bit-identical (bound macro).  Display
     * follows the shared active rule (tier > 0 shows numbers with or
     * without the ownership bit); reads are live every paint so wear
     * and shop buys repaint at once. */
    {
        int16_t gear;
        int16_t bootv;
        int16_t umbv;
        uint8_t btier;
        uint8_t bdur;
        uint8_t utier;
        uint8_t udur;
        uint8_t ltier;
        uint8_t ldur;
        gear =
            g->state.variables.values[VARIABLE_ID_TRAVEL_GEAR - 1];
        bootv =
            g->state.variables.values[VARIABLE_ID_GEAR_BOOTS - 1];
        umbv =
            g->state.variables.values[VARIABLE_ID_GEAR_UMBRELLA - 1];
        btier = (uint8_t)((uint8_t)bootv & 3u);
        bdur = (uint8_t)((uint16_t)bootv >> 8);
        utier = (uint8_t)((uint8_t)umbv & 3u);
        udur = (uint8_t)((uint16_t)umbv >> 8);
        ltier = (uint8_t)(((uint8_t)gear >> TRAVEL_GEAR_LANTERN_TIER_SHIFT) &
                          TRAVEL_GEAR_LANTERN_TIER_MASK);
        ldur = (uint8_t)((uint16_t)gear >> 8);
        ST_DRAW_TEXT(0, 11, "GEAR %", 6);
        ST_DRAW_TEXT(6, 11, NULL, 14);
        ST_DRAW_TEXT(0, 12, "BOOTS", 5);
        ST_DRAW_TEXT(5, 12, NULL, 4);
        if (btier == TRAVEL_TIER_NONE) {
            ST_DRAW_TEXT(9, 12, (((uint8_t)gear & TRAVEL_GEAR_BOOTS) != 0) ? "OWNED" : "-----", 11);
        } else {
            st_draw_rjust(12, 9, 10, (uint16_t)btier);
            st_draw_rjust(12, 11, 19, (uint16_t)bdur);
        }
        ST_DRAW_TEXT(0, 13, "UMBRELLA", 8);
        ST_DRAW_TEXT(8, 13, NULL, 1);
        if (utier == TRAVEL_TIER_NONE) {
            ST_DRAW_TEXT(9, 13, (((uint8_t)gear & TRAVEL_GEAR_UMBRELLA) != 0) ? "OWNED" : "-----", 11);
        } else {
            st_draw_rjust(13, 9, 10, (uint16_t)utier);
            st_draw_rjust(13, 11, 19, (uint16_t)udur);
        }
        ST_DRAW_TEXT(0, 14, "LANTERN", 7);
        ST_DRAW_TEXT(7, 14, NULL, 2);
        if (ltier == TRAVEL_TIER_NONE) {
            ST_DRAW_TEXT(9, 14, (((uint8_t)gear & TRAVEL_GEAR_LANTERN) != 0) ? "OWNED" : "-----", 11);
        } else {
            st_draw_rjust(14, 9, 10, (uint16_t)ltier);
            st_draw_rjust(14, 11, 19, (uint16_t)ldur);
        }
    }
#else
    for (hy = ST_HERO_BLANK_TOP; hy <= 14; hy++)
        ST_DRAW_TEXT(0, hy, NULL, 20);
#endif

    for (hx = 0; hx < 20; hx++)
        menu_stamp_chrome(15, hx, UI_TILE_MENUS_BOTTOM_BORDER);
    ST_DRAW_TEXT(0, 16, NULL, 20);
    menu_stamp_chrome(16, 0, UI_TILE_BUTTON_B);
    ST_DRAW_TEXT(1, 16, "BACK", 19);
    ST_DRAW_TEXT(0, 17, NULL, 20);
}
