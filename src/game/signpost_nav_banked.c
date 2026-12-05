#pragma bank 11

#include <gb/gb.h>
#include "game.h"
#include "game_ids.h"
#include "ui.h"
#include "banked.h"
#include "travel_routes_generated.h"

/* ── Signpost picker body (travel-demo ROM only, bank 11) ─────────
 * Handles SIGNPOST-kind dialogues on their last page: a single phase
 * showing the bare destination name; A opens the voyage board with
 * the mapped route (code 13, route in g_bk_byte_b), B backs out
 * (code 2).  Codes 0/1/2/5 match choice_nav_banked.
 *
 * The board (not this picker) owns method choice, provisions/gear
 * stocking, and the go/no-go info, so there is no CARRIAGE/WALK
 * toggle here.  The stale s_sp_* session is kept trivially (the
 * provisions-refusal reset entry still calls in).
 *
 * Self-contained per AGENTS.md 52.11.1/52.11.3: WRAM + same-bank
 * consts only, no fixed-bank calls, no di/ei, scroll-aware ring cell
 * writes.
 */

/* The board reads carriage fares from the route tables; the journey
 * compiler pins every route's carriage cost to this macro
 * (journey_compile.py), so keep them in sync (all routes use 250). */
#define SIGNPOST_CARRIAGE_COST 250

static void sp_put_char_ring(uint8_t x, uint8_t y, char ch, uint8_t ox, uint8_t oy)
{
    if (y >= 18 || x >= 20) return;
    if (g_ui_screen_buf[y][x] == ch) return;
    VBK_REG = 0;
    BANKED_VRAM_WRITE(
        &((volatile uint8_t *)0x9800)[((y + oy) & 31) * 32 + ((x + ox) & 31)],
        (uint8_t)(ui_font_tile_base + (uint8_t)(ch - ' ')));
    g_ui_screen_buf[y][x] = ch;
}

/* Paint s[start..end) space-padded across all 20 columns of row_y. */
static void sp_paint_slice(uint8_t row_y, const char *s, uint8_t start, uint8_t end)
{
    uint8_t x;
    uint8_t i;
    for (x = 0; x < 20; x++) {
        i = (uint8_t)(start + x);
        sp_put_char_ring(x, row_y, (i < end) ? s[i] : ' ',
                         g_game.world.scroll_x, g_game.world.scroll_y);
    }
}

static uint8_t sp_strlen(const char *s)
{
    uint8_t len;
    len = 0;
    while (s[len] != '\0') len++;
    return len;
}

/* Paint destination without static JSON "< ... >" placeholder brackets. */
static void sp_paint_dest(uint8_t row_y, const char *s)
{
    uint8_t len;
    uint8_t start;
    uint8_t end;
    len = sp_strlen(s);
    start = 0;
    end = len;
    if (len >= 4 && s[0] == '<' && s[1] == ' ' &&
        s[end - 1] == '>' && s[end - 2] == ' ') {
        start = 2;
        end = (uint8_t)(end - 2);
    }
    sp_paint_slice(row_y, s, start, end);
}

static uint8_t sp_route_for_dialogue(uint8_t id)
{
    if (id == DIALOGUE_ID_FIELD_SIGNPOST_TRAVEL) {
        if (g_game.state.variables.values[VARIABLE_ID_CHAPTER - 1] == 1) {
            return TRAVEL_ROUTE_FIELD_TO_VILLAGE_ACT1;
        }
        return TRAVEL_ROUTE_FIELD_TO_VILLAGE;
    }
    if (id == DIALOGUE_ID_VILLAGE_SIGNPOST_TRAVEL) {
        return TRAVEL_ROUTE_TOWN_TO_DESOLATE;
    }
    return TRAVEL_ROUTE_DESOLATE_TO_FIELD;
}

void signpost_nav_banked(void)
{
    uint8_t edges;
    uint8_t line;
    uint8_t row_y;
    uint8_t on_last_page;

    edges = (uint8_t)(g_inp_pad & (uint8_t)~g_inp_prev);
    on_last_page = ((uint8_t)(g_game.dialogue.current_line + 3) >= g_game.dialogue.line_count);
    if (!on_last_page || g_game.dialogue.choice_made) {
        g_bk_byte_a = (edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) ? 5 : 0;
        return;
    }
    line = (uint8_t)(g_game.dialogue.line_count - 1);
    row_y = (uint8_t)(15 + (uint8_t)(line - g_game.dialogue.current_line));
    sp_paint_dest(row_y, g_game.dialogue.lines[line]);
    if (edges & (uint8_t)(1u << INPUT_B)) {
        g_game.dialogue.choice_made = 1;
        g_bk_byte_a = 2;
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) {
        g_bk_byte_b = sp_route_for_dialogue(g_game.dialogue.id);
        g_game.dialogue.choice_made = 1;
        g_bk_byte_a = 13;
        return;
    }
    g_bk_byte_a = 0;
}

/* Clear a stale picker session (kept for the provisions-refusal entry;
 * single-phase needs no session, so this is a no-op). */
void signpost_nav_reset_banked(void)
{
}
