#pragma bank 11

#include <gb/gb.h>
#include "game.h"
#include "game_ids.h"
#include "ui.h"
#include "banked.h"
#include "travel_routes_generated.h"

/* ── Signpost picker body (travel-demo ROM only, bank 11) ─────────
 * Handles SIGNPOST-kind dialogues on their last page: phase 0 shows the
 * bare destination name, phase 1 toggles CARRIAGE/WALK, A confirms with
 * code 13 (route in g_bk_byte_b, method in g_bk_byte_c); B backs out in
 * either phase (code 2).  Codes 0/1/2/5 match choice_nav_banked.
 *
 * Self-contained per AGENTS.md 52.11.1/52.11.3: WRAM + same-bank consts
 * only, no fixed-bank calls, no di/ei, scroll-aware ring cell writes.
 */

#define SIGNPOST_CARRIAGE_COST 250

static uint8_t s_sp_id;
static uint8_t s_sp_phase;
static uint8_t s_sp_method;

static const char s_sp_carriage[] = "CARRIAGE 250G >";
static const char s_sp_walk[] = "< WALK";
static const char s_sp_poor[] = "NEED 250G!";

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

static void sp_paint_row(uint8_t row_y, const char *s)
{
    sp_paint_slice(row_y, s, 0, sp_strlen(s));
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

/* One shared session reset: phase 0 with WALK selected.  All three
 * exits (B back-out, confirm, and the provisions-refusal reset below)
 * go through it so they can't drift apart. */
static void sp_reset(void)
{
    s_sp_id = 0;
    s_sp_phase = 0;
    s_sp_method = 1;
}

void signpost_nav_banked(void)
{
    uint8_t edges;
    uint8_t line;
    uint8_t row_y;
    int16_t gold;
    uint8_t on_last_page;

    edges = (uint8_t)(g_inp_pad & (uint8_t)~g_inp_prev);
    on_last_page = ((uint8_t)(g_game.dialogue.current_line + 3) >= g_game.dialogue.line_count);
    if (!on_last_page || g_game.dialogue.choice_made) {
        g_bk_byte_a = (edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) ? 5 : 0;
        return;
    }
    /* Fresh signpost session (both exit paths clear s_sp_id so revisiting
     * the same signpost always starts cleanly at phase 0 / WALK). */
    if (s_sp_id != g_game.dialogue.id) {
        s_sp_id = g_game.dialogue.id;
        s_sp_phase = 0;
        s_sp_method = 1;
    }
    line = (uint8_t)(g_game.dialogue.line_count - 1);
    row_y = (uint8_t)(15 + (uint8_t)(line - g_game.dialogue.current_line));
    if (s_sp_phase == 0) {
        sp_paint_dest(row_y, g_game.dialogue.lines[line]);
    }
    if (edges & (uint8_t)(1u << INPUT_B)) {
        sp_reset();
        g_game.dialogue.choice_made = 1;
        g_bk_byte_a = 2;
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_UP) | (1u << INPUT_DOWN) |
                          (1u << INPUT_LEFT) | (1u << INPUT_RIGHT))) {
        if (s_sp_phase == 1) {
            s_sp_method = (uint8_t)(s_sp_method ^ 1);
            sp_paint_row(row_y, (s_sp_method == 0) ? s_sp_carriage : s_sp_walk);
            g_bk_byte_a = 1;
            return;
        }
        g_bk_byte_a = 0;
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) {
        if (s_sp_phase == 0) {
            s_sp_phase = 1;
            sp_paint_row(row_y, (s_sp_method == 0) ? s_sp_carriage : s_sp_walk);
            g_bk_byte_a = 1;
            return;
        }
        if (s_sp_method == 0) {
            gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
            if (gold < SIGNPOST_CARRIAGE_COST) {
                sp_paint_row(row_y, s_sp_poor);
                g_bk_byte_a = 1;
                return;
            }
        }
        g_bk_byte_b = sp_route_for_dialogue(g_game.dialogue.id);
        g_bk_byte_c = s_sp_method;
        sp_reset();
        g_game.dialogue.choice_made = 1;
        g_bk_byte_a = 13;
        return;
    }
    g_bk_byte_a = 0;
}

/* Clear a stale picker session (the provisions refusal replaces the
 * signpost dialogue without going through either exit path, so a
 * revisit would otherwise resume mid-picker instead of at phase 0). */
void signpost_nav_reset_banked(void)
{
    sp_reset();
}
