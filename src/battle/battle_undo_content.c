#pragma bank 11

#include "battle.h"
#include "banked.h"

/* Banked body of battle_card_undo (src/battle/battle.c, ROM bank 11:
 * bank 3 overflowed in release once the patrol chase grew it, and this
 * body is the clean mover -- self-contained, single trampoline
 * caller).  Reads/writes only Battle struct fields (WRAM)
 * and calls no fixed-bank functions.  For the flee path, it sets
 * the result fields directly; the fixed-bank wrapper emits telemetry
 * after the call returns. */

void battle_card_undo_banked(void)
{
    Battle *b = (Battle *)g_bk_ptr_a;
#ifdef TRAVEL_DEMO
    /* Road ambushes cannot be fled (the journey is one way): block the
     * empty-combo back-out while a journey is active outside ruins.
     * Engine bodies must not include game headers (AGENTS.md 55.1),
     * so the two WRAM flags are declared bare here (WRAM is always
     * mapped, no banked call needed).  Reports an unselect so the
     * fixed wrapper plays the back bloup instead of fleeing. */
    extern uint8_t g_travel_active;
    extern uint8_t g_travel_in_ruins;
#endif
    if (!b) return;
    g_bk_byte_c = 0;
    if (b->phase != BATTLE_PHASE_PLAYER_SELECT && b->phase != BATTLE_PHASE_PLAYER_DEFEND) {
        return;
    }

    if (b->combo_count > 0) {
        b->cursor_pos = b->selected_indices[--b->combo_count];
        /* BATTLE_DIRTY_HERO: the deck/AP line (row 7) shows the un-reserved
         * energy, so unselecting a card must redraw it too, or the AP badge
         * stays stale while the combo is being built. */
        b->dirty |= (BATTLE_DIRTY_COMBO | BATTLE_DIRTY_HAND | BATTLE_DIRTY_DESC | BATTLE_DIRTY_HERO);
        /* Report an actual unselect so the fixed wrapper plays the back
         * bloup only when a card left the combo (not on flee). */
        g_bk_byte_c = 1;
    } else if (b->phase == BATTLE_PHASE_PLAYER_SELECT) {
#ifdef TRAVEL_DEMO
        if (g_travel_active && !g_travel_in_ruins) {
            g_bk_byte_c = 1;
            return;
        }
#endif
        g_bk_byte_c = 0;
        b->result = BATTLE_RESULT_FLED;
        b->phase = BATTLE_PHASE_RESULT;
        b->turn = BATTLE_TURN_RESULT;
        b->battle_over = true;
        b->dirty = BATTLE_DIRTY_ALL;
    }
}
