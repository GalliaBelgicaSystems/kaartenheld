#pragma bank 12

#include "game.h"
#include "game_ids.h"
#include "banked.h"
#include "audio.h"
#include "travel.h"

/* Buy one unit of provisions if affordable (travel-demo ROM only, bank 12).
 * Self-contained banked body: WRAM globals only, SFX staged via g_bk_sfx_req
 * and consumed on the same frame by game_consume_sfx() (AGENTS.md 52.18). */
void travel_buy_supply_banked(void)
{
    int16_t price;
    int16_t gold;
    price = (int16_t)s_route.provisions_price;
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    if (gold < price) {
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        return;
    }
    if (price > 0) {
        g_game.state.currency.amount[CURRENCY_ID_GOLD - 1] =
            (int16_t)(gold - price);
    }
    g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1]++;
    g_bk_sfx_req = (uint8_t)(SFX_CASH + 1);
    g_game.render_cache.valid = false;
}
