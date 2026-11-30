#pragma bank 11

#include "game.h"
#include "game_ids.h"
#include "banked.h"
#include "travel.h"

/* ── Travel simulation & camp logic (travel-demo ROM only, bank 11) ─
 * Keeps pure WRAM travel math out of the fixed bank (AGENTS.md 52.18):
 * day/ration burn, starvation, ambient weather, camp actions (hunt /
 * rest / study), choice outcome resolution, road-marker generation and
 * stepping, state clear, and menu cursor cycling.
 *
 * Bank discipline (AGENTS.md 52.11.1/52.11.3): self-contained -- WRAM
 * globals (g_game state, g_travel_* staging, s_route/s_event/s_event_fail)
 * plus same-bank consts only.  Never calls a fixed-bank function, never
 * touches di/ei, never uses * / % or struct assignment.  Local variable
 * and gold helpers mirror src/rpg/state.c and src/rpg/currency_banked.c
 * (no telemetry replica: travel-demo builds without DEBUG_BUILD).
 */

#define TB_GOLD_MAX 9999

static int16_t tb_get(VariableId v)
{
    if (v == 0 || v > MAX_STATE_VARIABLES) return 0;
    return g_game.state.variables.values[v - 1];
}

static void tb_set(VariableId v, int16_t value)
{
    if (v == 0 || v > MAX_STATE_VARIABLES) return;
    g_game.state.variables.values[v - 1] = value;
}

/* Signed provisions delta, floored at zero. */
static void tb_add_prov(int8_t delta)
{
    int16_t v;
    if (delta == 0) return;
    v = (int16_t)(tb_get(VARIABLE_ID_PROVISIONS) + (int16_t)delta);
    if (v < 0) v = 0;
    tb_set(VARIABLE_ID_PROVISIONS, v);
}

/* Signed gold delta, saturated at +/-9999 (negative gold is merchant
 * debt, repaid by later loot; matches currency_add_banked). */
static void tb_add_gold(int16_t delta)
{
    int16_t v;
    if (delta == 0) return;
    if (delta > TB_GOLD_MAX) delta = TB_GOLD_MAX;
    if (delta < (int16_t)(0 - TB_GOLD_MAX)) delta = (int16_t)(0 - TB_GOLD_MAX);
    v = (int16_t)(g_game.state.currency.amount[CURRENCY_ID_GOLD - 1] + delta);
    if (v > TB_GOLD_MAX) v = TB_GOLD_MAX;
    if (v < (int16_t)(0 - TB_GOLD_MAX)) v = (int16_t)(0 - TB_GOLD_MAX);
    g_game.state.currency.amount[CURRENCY_ID_GOLD - 1] = v;
}

/* Apply heal (capped at max_hp) then hurt (floored at 0) to the hero,
 * syncing party + overworld HP.  Returns the resulting HP. */
static uint8_t tb_apply_hp(int8_t heal, int8_t hurt)
{
    int16_t hp;
    int16_t max_hp;
    hp = (int16_t)g_game.state.party.members[0].hp;
    max_hp = (int16_t)g_game.state.party.members[0].max_hp;
    if (heal > 0) {
        hp = (int16_t)(hp + (int16_t)heal);
        if (hp > max_hp) hp = max_hp;
    }
    if (hurt > 0) {
        if (hp > (int16_t)hurt) {
            hp = (int16_t)(hp - (int16_t)hurt);
        } else {
            hp = 0;
        }
    }
    g_game.state.party.members[0].hp = (uint8_t)hp;
    g_game.world.player.hp = (uint8_t)hp;
    return (uint8_t)hp;
}

/* Inline xorshift step on the travel stream (seeded once per journey by
 * the fixed wrapper; nonzero seeds can never hit the zero fixed point). */
static void tb_rng_step(void)
{
    g_travel_rng ^= (uint16_t)(g_travel_rng << 7);
    g_travel_rng ^= (uint16_t)(g_travel_rng >> 9);
    g_travel_rng ^= (uint16_t)(g_travel_rng << 8);
}

/* Uniform range roll without % or /: masked rejection-sample under span. */
static uint8_t tb_roll(uint8_t lo, uint8_t hi)
{
    uint8_t span;
    uint8_t mask;
    uint8_t r;
    if (hi <= lo) return lo;
    span = (uint8_t)(hi - lo + 1);
    if (span == 0) return lo;
    mask = 1;
    while (mask < (uint8_t)(span - 1)) {
        mask = (uint8_t)((mask << 1) | 1);
    }
    do {
        tb_rng_step();
        r = (uint8_t)((uint8_t)g_travel_rng & mask);
    } while (r >= span);
    return (uint8_t)(lo + r);
}

/* Weighted index pick over uint8_t weights (compiler enforces sum <= 255).
 * Returns 0xFF when all weights are zero. */
static uint8_t tb_pick_weighted(const uint8_t *weights, uint8_t count)
{
    uint8_t i;
    uint8_t sum;
    uint8_t r;
    uint8_t cum;
    sum = 0;
    for (i = 0; i < count; i++) {
        sum = (uint8_t)(sum + weights[i]);
    }
    if (sum == 0) return 0xFF;
    r = tb_roll(0, (uint8_t)(sum - 1));
    cum = 0;
    for (i = 0; i < count; i++) {
        cum = (uint8_t)(cum + weights[i]);
        if (r < cum) return i;
    }
    return 0;
}

/* Grow both journey counters by the same clamped delta so
 * steps_done (total - left) stays invariant at the 255 ceiling. */
static void tb_add_steps(uint8_t delay)
{
    uint8_t room;
    room = (uint8_t)(255 - g_travel_total);
    if (delay > room) delay = room;
    g_travel_total = (uint8_t)(g_travel_total + delay);
    g_travel_left = (uint8_t)(g_travel_left + delay);
}

static void tb_starve(uint8_t at_zero)
{
    /* No HP damage on the road: consecutive turns at zero provisions
     * faint (fixed-side 5/45/35/15 roll), never a cold game over.  A
     * zero rate asks for nothing, so it never counts. */
    if (at_zero) {
        if (g_travel_noprov < 255) g_travel_noprov++;
    } else {
        g_travel_noprov = 0;
    }
}

/* Roll the ambient weather for a new day (travel stream).  No-op
 * while a condition is still in force or the road runs no climate. */
static void tb_weather_roll(void)
{
    uint8_t w;
    if (g_travel_weather != TRAVEL_WEATHER_NONE &&
        g_travel_weather_left > 0) return;
    w = tb_pick_weighted(s_route.weather_weight, TRAVEL_WEATHER_COUNT);
    if (w == 0xFF) {
        g_travel_weather = TRAVEL_WEATHER_NONE;
        g_travel_weather_left = 0;
        return;
    }
    g_travel_weather = w;
    g_travel_weather_left = tb_roll(s_route.weather_days_min[w],
                                    s_route.weather_days_max[w]);
}

/* Burn Convergence days, route rations, starvation tallies, and flip
 * the Lord supreme at zero.  step_mode == 1 rolls today's weather first
 * and burns 2 days in SNOW (1 otherwise); step_mode == 0 burns explicit n. */
static void tb_burn_days(uint8_t n, uint8_t step_mode)
{
    uint8_t i;
    int16_t day;
    int16_t prov;
    int16_t rate;
    uint8_t w;
    if (step_mode) {
        tb_weather_roll();
        n = (g_travel_weather == TRAVEL_WEATHER_SNOW || g_travel_slow) ? 2 : 1;
    }
    for (i = 0; i < n; i++) {
        if (!step_mode) {
            tb_weather_roll();
        }
        w = g_travel_weather;
        day = tb_get(VARIABLE_ID_DAY);
        if (day > 0) {
            tb_set(VARIABLE_ID_DAY, (int16_t)(day - 1));
        }
        prov = tb_get(VARIABLE_ID_PROVISIONS);
        rate = (int16_t)s_route.provisions_per_day;
        if (w != TRAVEL_WEATHER_NONE) {
            rate = (int16_t)(rate + (int16_t)s_route.weather_prov[w]);
            if (rate < 0) rate = 0;
        }
        if (prov > rate) {
            tb_set(VARIABLE_ID_PROVISIONS, (int16_t)(prov - rate));
        } else if (prov > 0) {
            tb_set(VARIABLE_ID_PROVISIONS, 0);
        }
        tb_starve((uint8_t)(tb_get(VARIABLE_ID_PROVISIONS) == 0 &&
                               rate > 0));
        if (w != TRAVEL_WEATHER_NONE && g_travel_weather_left > 0) {
            g_travel_weather_left--;
        }
    }
    day = tb_get(VARIABLE_ID_DAY);
    if (day == 0 && tb_get(VARIABLE_ID_LORD_POWER) == 0) {
        tb_set(VARIABLE_ID_LORD_POWER, 1);
    }
}

void travel_burn_banked(void)
{
    tb_burn_days(g_bk_byte_a, g_bk_byte_b);
}

/* Banked checkpoint-action body (bank 11).  Action id arrives in
 * g_bk_byte_a (0 hunt, 1 rest, 2 study); outcomes can be positive or
 * negative (injury, ambush, mosquito slowdown, getting lost).
 * Results land in WRAM with TRAVEL_CAMP_RES_* in g_bk_byte_b and sfx
 * id in g_bk_byte_c. */
void travel_camp_banked(void)
{
    uint8_t action;
    uint8_t roll;
    uint8_t found;
    uint8_t delay;
    uint8_t saved;
    uint8_t lost;
    uint8_t old_hp;
    uint8_t new_hp;
    int16_t net;
    int16_t chance;
    action = g_bk_byte_a;
    g_bk_byte_b = TRAVEL_CAMP_RES_MSG;
    g_bk_byte_c = SFX_CONFIRM;
    if (action == TRAVEL_CAMP_HUNT) {
        uint8_t hungry;
        uint8_t ambush_cut;
        uint8_t hurt_cut;
        hungry = (uint8_t)(tb_get(VARIABLE_ID_PROVISIONS) <= 0);
        ambush_cut = hungry ? 14 : 10;
        hurt_cut = hungry ? 40 : 25;
        roll = tb_roll(1, 100);
        if (roll <= ambush_cut) {
            /* Wildlife ambush (slightly riskier when weak and hungry):
             * fixed side picks an act-appropriate road battle. */
            g_bk_byte_b = TRAVEL_CAMP_RES_AMBUSH;
            return;
        }
        if (roll <= hurt_cut) {
            /* Negative hunt event: slip with knife (-2 HP, no haul). */
            tb_burn_days(1, 0);
            if (g_game.state.party.members[0].hp == 0) return;
            tb_apply_hp(0, 2);
            if (g_game.state.party.members[0].hp == 0) return;
            g_travel_amount = 2;
            g_travel_extra = 0;
            g_travel_msg = TRAVEL_MSG_HUNT_HURT;
            g_bk_byte_c = SFX_BACK;
            return;
        }
        /* Successful hunt: provisions added before day's burn so a
         * starving hero eats what they caught; jackpot shifted by weather
         * and weakened when hunting on an empty stomach. */
        chance = (int16_t)s_route.hunt_jackpot_chance;
        if (g_travel_weather != TRAVEL_WEATHER_NONE) {
            chance += (int16_t)s_route.weather_hunt[g_travel_weather];
        }
        if (hungry) {
            chance = (int16_t)(chance - 10);
        }
        if (chance < 0) chance = 0;
        if (chance > 100) chance = 100;
        if (tb_roll(1, 100) <= (uint8_t)chance) {
            found = tb_roll(s_route.hunt_jackpot_min,
                            s_route.hunt_jackpot_max);
        } else {
            found = tb_roll(s_route.hunt_prov_min, s_route.hunt_prov_max);
        }
        delay = tb_roll(s_route.hunt_delay_min, s_route.hunt_delay_max);
        tb_add_prov((int8_t)found);
        tb_burn_days(1, 0);
        if (g_game.state.party.members[0].hp == 0) return;
        tb_add_steps(delay);
        g_travel_amount = found;
        g_travel_extra = delay;
        g_travel_msg = TRAVEL_MSG_HUNTED;
        g_bk_byte_c = SFX_CASH;
        return;
    }
    if (action == TRAVEL_CAMP_REST) {
        roll = tb_roll(1, 100);
        tb_burn_days(1, 0);
        if (g_game.state.party.members[0].hp == 0) return;
        if (roll <= 25) {
            /* Negative rest event: mosquitoes slow travel until next stop. */
            g_travel_slow = 1;
            g_travel_amount = 0;
            g_travel_extra = 0;
            g_travel_msg = TRAVEL_MSG_REST_SLOW;
            g_bk_byte_c = SFX_BACK;
            return;
        }
        /* Successful rest: heals HP and adds rest_delay. */
        old_hp = g_game.state.party.members[0].hp;
        new_hp = tb_apply_hp((int8_t)s_route.rest_heal, 0);
        tb_add_steps(s_route.rest_delay);
        g_travel_slow = 0;
        g_travel_amount = (uint8_t)(new_hp - old_hp);
        g_travel_extra = s_route.rest_delay;
        g_travel_msg = TRAVEL_MSG_RESTED;
        return;
    }
    /* Study the map: survey costs extra rations, may shave steps or
     * add lost ones, and never promises a shortcut. */
    saved = tb_roll(s_route.study_save_min, s_route.study_save_max);
    lost = tb_roll(s_route.study_lost_min, s_route.study_lost_max);
    net = (int16_t)((int16_t)saved - (int16_t)lost);
    tb_burn_days(1, 0);
    if (g_game.state.party.members[0].hp == 0) return;
    tb_add_prov((int8_t)(0 - (int8_t)s_route.study_prov));
    if (net > 0) {
        g_travel_amount = (uint8_t)net;
        g_travel_extra = 0;
        if (net >= g_travel_left) {
            g_bk_byte_b = TRAVEL_CAMP_RES_ARRIVE;
            return;
        }
        g_travel_left = (uint8_t)((int16_t)g_travel_left - net);
        g_travel_total = (uint8_t)((int16_t)g_travel_total - net);
        g_travel_msg = TRAVEL_MSG_STUDIED;
        return;
    }
    if (net < 0) {
        tb_add_steps((uint8_t)(0 - net));
        g_travel_amount = 0;
        g_travel_extra = (uint8_t)(0 - net);
        g_travel_msg = TRAVEL_MSG_LOST;
        return;
    }
    g_travel_amount = 0;
    g_travel_extra = 0;
    g_travel_msg = TRAVEL_MSG_STUDIED;
}

/* Resolve the staged choice event (bank 11).
 * In:  g_bk_byte_a = risk roll byte (from shared rng_next in fixed wrapper).
 * Out: g_bk_byte_a = TRAVEL_RES_* outcome, g_bk_byte_c = SFX id (for MSG). */
void travel_resolve_help_banked(void)
{
    uint8_t is_opt1;
    uint8_t failed;
    uint8_t refused;
    int16_t tab;
    int16_t have;
    int16_t mag;
    const TravelOutcome *o;
    is_opt1 = (uint8_t)(g_travel_choice == 0);
    failed = (uint8_t)(g_bk_byte_a <
        (is_opt1 ? s_event.opt_risk[0] : s_event.opt_risk[1]));
    g_travel_failed = failed;
    if (failed) {
        o = is_opt1 ? &s_event_fail.opt[0] : &s_event_fail.opt[1];
    } else {
        o = is_opt1 ? &s_event.opt_ok[0] : &s_event.opt_ok[1];
    }
    if (o->battle != 0xFF) {
        g_travel_event = o->battle;
        g_travel_choice = 0;
        if (o->hurt > 0 && tb_apply_hp(0, o->hurt) == 0) {
            g_bk_byte_a = TRAVEL_RES_FAINT;
            return;
        }
        g_bk_byte_a = TRAVEL_RES_BATTLE;
        return;
    }
    /* Merchant tab (single decision point, shared by charge and refusal):
     * affordable costs deduct normally; a cost that would take a
     * non-negative purse below zero books ceil(1.5x) instead; credit that
     * would push the tab below -TRAVEL_CREDIT_FLOOR refuses the whole
     * bargain (see below).  Positive grants never take credit.
     * No * / % (AGENTS.md 52.18): ceil(1.5 * mag) = mag + (mag >> 1)
     * + (mag & 1). */
    refused = 0;
    tab = 0;
    if (o->gold < 0) {
        have = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
        if ((int16_t)(have + o->gold) < 0) {
            mag = (int16_t)(0 - o->gold);
            tab = (int16_t)(mag + (mag >> 1) + (mag & 1));
            if ((int16_t)(have - tab) < (int16_t)(0 - TRAVEL_CREDIT_FLOOR)) {
                refused = 1;
            }
        }
    }
    /* Refused bargain (credit would breach the -30 floor): the merchant
     * will not deepen the tab, so the whole exchange is void -- no
     * charge, no goods, no paid heal, no detour time (the turn-away is
     * instant; none of today's gold options carry days anyway).  Goods
     * already owned can still be taken (prov < 0) and HP consequences
     * still apply. */
    if (refused) {
        if (o->prov < 0) {
            tb_add_prov(o->prov);
        }
        if (tb_apply_hp(0, o->hurt) == 0) {
            g_bk_byte_a = TRAVEL_RES_FAINT;
            return;
        }
        if (o->delay > 0) {
            tb_add_steps((uint8_t)o->delay);
        }
        if (o->save > 0) {
            if ((uint8_t)o->save >= g_travel_left) {
                g_bk_byte_a = TRAVEL_RES_ARRIVE;
                return;
            }
            g_travel_left = (uint8_t)(g_travel_left - (uint8_t)o->save);
            g_travel_total = (uint8_t)(g_travel_total - (uint8_t)o->save);
        }
        /* Turned away: the LEAVE line ("YOU WALK ON.") with a refusal
         * blip.  No new message paint needed (bank 13 is full). */
        g_travel_msg = TRAVEL_MSG_IGNORED;
        g_bk_byte_c = SFX_BACK;
        g_bk_byte_a = TRAVEL_RES_MSG;
        return;
    }
    /* Positive provisions apply before multi-day event burns so newly
     * shared meals feed the party instead of starving first. */
    if (o->prov > 0) {
        tb_add_prov(o->prov);
    }
    if (o->days > 0) {
        tb_burn_days((uint8_t)o->days, 0);
        if (g_game.state.party.members[0].hp == 0) {
            g_bk_byte_a = TRAVEL_RES_FAINT;
            return;
        }
    }
    if (o->gold < 0 && tab > 0) {
        tb_add_gold((int16_t)(0 - tab));
    } else if (o->gold != 0) {
        tb_add_gold(o->gold);
    }
    if (o->prov < 0) {
        tb_add_prov(o->prov);
    }
    if (tb_apply_hp(o->heal, o->hurt) == 0) {
        g_bk_byte_a = TRAVEL_RES_FAINT;
        return;
    }
    if (o->delay > 0) {
        tb_add_steps((uint8_t)o->delay);
    }
    if (o->save > 0) {
        if ((uint8_t)o->save >= g_travel_left) {
            g_bk_byte_a = TRAVEL_RES_ARRIVE;
            return;
        }
        g_travel_left = (uint8_t)(g_travel_left - (uint8_t)o->save);
        g_travel_total = (uint8_t)(g_travel_total - (uint8_t)o->save);
    }
    g_travel_msg = is_opt1 ? TRAVEL_MSG_HELPED : TRAVEL_MSG_IGNORED;
    g_bk_byte_c = (o->gold > 0) ? SFX_CASH : SFX_CONFIRM;
    g_bk_byte_a = TRAVEL_RES_MSG;
}

/* ── Random road markers (white checkpoints), bank-11 ─────────────
 * Distinct track cols in TRAVEL_MARKER_COL_MIN..MAX, each pinning one
 * weighted marker-pool event.  Reach thresholds are distance-done
 * values (immune to detour/shortcut total wobble). */

/* First done value whose displayed col reaches c:
 * floor(15 * d / total) >= c - 2  <=>  d = ceil((c - 2) * total / 15).
 * Pure add/subtract (no * or /). */
static uint8_t tb_marker_threshold(uint8_t c, uint8_t total)
{
    uint16_t num;
    uint8_t i;
    uint8_t d;
    num = 14;
    for (i = 2; i < c; i++) {
        num = (uint16_t)(num + (uint16_t)total);
    }
    d = 0;
    while (num >= 15) {
        num = (uint16_t)(num - 15);
        d++;
    }
    return (d > total) ? total : d;
}

static uint8_t tb_has_marker_col(uint8_t n, uint8_t c)
{
    uint8_t i;
    for (i = 0; i < n; i++) {
        if (g_travel_mpos[i] == c) return 1;
    }
    return 0;
}

void travel_markers_gen_banked(void)
{
    uint8_t count;
    uint8_t n;
    uint8_t guard;
    uint8_t c;
    uint8_t i;
    uint8_t j;
    uint8_t tmp;
    g_travel_mcount = 0;
    g_travel_mdone = 0;
    if (g_travel_total == 0) return;
    count = tb_roll(TRAVEL_MARKERS_MIN, TRAVEL_MARKERS_MAX);
    /* Random pass: distinct cols. */
    n = 0;
    for (guard = 0; guard < 50 && n < count; guard++) {
        c = tb_roll(TRAVEL_MARKER_COL_MIN, TRAVEL_MARKER_COL_MAX);
        if (!tb_has_marker_col(n, c)) {
            g_travel_mpos[n++] = c;
        }
    }
    /* Deterministic fill: ascending first-fit always completes (12 slots). */
    for (c = TRAVEL_MARKER_COL_MIN; c <= TRAVEL_MARKER_COL_MAX && n < count; c++) {
        if (!tb_has_marker_col(n, c)) {
            g_travel_mpos[n++] = c;
        }
    }
    /* Insertion sort ascending (ordered prefix = consumed). */
    for (i = 1; i < n; i++) {
        tmp = g_travel_mpos[i];
        j = i;
        while (j > 0 && g_travel_mpos[j - 1] > tmp) {
            g_travel_mpos[j] = g_travel_mpos[j - 1];
            j--;
        }
        g_travel_mpos[j] = tmp;
    }
    /* Compute distance-done reach threshold per white checkpoint. */
    for (i = 0; i < n; i++) {
        g_travel_mthr[i] = tb_marker_threshold(g_travel_mpos[i], g_travel_total);
    }
    /* The first checkpoint always waits within TRAVEL_FIRST_MARKER_MAX
     * steps (order is ascending, so later thresholds are unaffected). */
    if (n > 0 && g_travel_mthr[0] > TRAVEL_FIRST_MARKER_MAX) {
        g_travel_mthr[0] = TRAVEL_FIRST_MARKER_MAX;
    }
    g_travel_mcount = n;
}

/* Per-step checkpoint reach check: distance done vs next white dot's
 * threshold.  On arrival, stops the auto-march, clears any prior slow
 * debuff, activates the checkpoint decision menu, and reports 1. */
void travel_marker_step_banked(void)
{
    uint8_t done;
    g_bk_byte_b = 0;
    if (g_travel_mdone >= g_travel_mcount) return;
    done = (uint8_t)(g_travel_total - g_travel_left);
    if (done < g_travel_mthr[g_travel_mdone]) return;
    g_travel_marching = 0;
    g_travel_march_tick = 0;
    g_travel_slow = 0;
    g_travel_mpending = g_travel_mdone;
    g_travel_choice = 0;
    g_bk_byte_b = 1;
}

/* Journey state reset (checkpoints zero with the rest). */
void travel_clear_state_banked(void)
{
    uint8_t i;
    g_travel_total = 0;
    g_travel_left = 0;
    g_travel_event = TRAVEL_EVENT_NONE;
    g_travel_msg = TRAVEL_MSG_NONE;
    g_travel_choice = 0;
    g_travel_faint = TRAVEL_FAINT_NONE;
    g_travel_seen = 0;
    g_travel_in_ruins = 0;
    g_travel_amount = 0;
    g_travel_extra = 0;
    g_travel_noprov = 0;
    g_travel_failed = 0;
    g_travel_weather = TRAVEL_WEATHER_NONE;
    g_travel_weather_left = 0;
    g_travel_mcount = 0;
    g_travel_mdone = 0;
    g_travel_mpending = TRAVEL_EVENT_NONE;
    g_travel_warn = 0;
    g_travel_marching = 0;
    g_travel_march_tick = 0;
    g_travel_slow = 0;
    for (i = 0; i < TRAVEL_MARKERS_MAX; i++) {
        g_travel_mpos[i] = 0;
        g_travel_mthr[i] = 0;
    }
}

/* Camp/event menu cursor cycle (SFX via same-frame mailbox, 52.28). */
void travel_cycle_choice_banked(void)
{
    uint8_t max;
    uint8_t down;
    max = g_bk_byte_a;
    down = g_bk_byte_b;
    if (down) {
        g_travel_choice = (g_travel_choice >= max)
            ? 0 : (uint8_t)(g_travel_choice + 1);
    } else {
        g_travel_choice = (g_travel_choice == 0)
            ? max : (uint8_t)(g_travel_choice - 1);
    }
    g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
    g_game.render_cache.valid = false;
}
