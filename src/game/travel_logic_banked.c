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

/* Travel-gear ownership (one GameState variable bitmask, the gems
 * pattern: generic storage, no struct growth).  Read live every time --
 * shop buys land mid-frame.  No * / % anywhere (AGENTS.md 52.11.3). */
static uint8_t tb_has_gear(uint8_t bit)
{
    int16_t v;
    v = tb_get(VARIABLE_ID_TRAVEL_GEAR);
    return (uint8_t)(((uint8_t)v & bit) != 0);
}

/* Signed gold delta, saturated to 0..9999 (matches currency_add_banked). */
static void tb_add_gold(int16_t delta)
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

/* Stay chance (fifths) for weather w held `held` consecutive days:
 * stay minus decay per held day, floored at zero.  Sunny spells run
 * stay 4 decay 0 (4/5 every day); rain runs stay 4 decay 1
 * (4/5 then 3/5 then 2/5 then 1/5, then it must change). */
static uint8_t tb_stay_chance(uint8_t w, uint8_t held)
{
    uint8_t c;
    uint8_t drop;
    uint8_t i;
    if (w >= TRAVEL_WEATHER_COUNT) return 0;
    c = s_route.weather_stay[w];
    drop = s_route.weather_decay[w];
    for (i = 0; i < held; i++) {
        if (c <= drop) return 0;
        c = (uint8_t)(c - drop);
    }
    return c;
}

/* Weighted index pick over uint8_t weights, skipping `except`
 * (the incumbent weather when re-rolling after a change).
 * Returns 0xFF when every other weight is zero. */
static uint8_t tb_pick_weighted_except(const uint8_t *weights, uint8_t count,
                                       uint8_t except)
{
    uint8_t i;
    uint8_t sum;
    uint8_t r;
    uint8_t cum;
    sum = 0;
    for (i = 0; i < count; i++) {
        if (i == except) continue;
        sum = (uint8_t)(sum + weights[i]);
    }
    if (sum == 0) return 0xFF;
    r = tb_roll(0, (uint8_t)(sum - 1));
    cum = 0;
    for (i = 0; i < count; i++) {
        if (i == except) continue;
        cum = (uint8_t)(cum + weights[i]);
        if (r < cum) return i;
    }
    return 0;
}

/* Roll the ambient weather for a new day (travel stream).  The first
 * roll of a trip is an open weighted pick; afterwards each day rolls
 * stay-vs-change on fifths (tb_stay_chance).  A change re-rolls the
 * weights minus the incumbent and trips the single-shift latch
 * (weather_max_shifts, default 1): a trip holds at most two
 * conditions, e.g. rainy then sunny, never sunny rainy sunny again.
 * No-op on climateless roads (all weights zero). */
static void tb_weather_roll(void)
{
    uint8_t w;
    uint8_t chance;
    if (g_travel_weather == TRAVEL_WEATHER_NONE ||
        g_travel_weather >= TRAVEL_WEATHER_COUNT) {
        w = tb_pick_weighted(s_route.weather_weight, TRAVEL_WEATHER_COUNT);
        if (w == 0xFF) {
            g_travel_weather = TRAVEL_WEATHER_NONE;
            g_travel_weather_held = 0;
            g_travel_weather_shifts = 0;
            return;
        }
        g_travel_weather = w;
        g_travel_weather_held = 0;
        g_travel_weather_shifts = 0;
        return;
    }
    chance = tb_stay_chance(g_travel_weather, g_travel_weather_held);
    if (tb_roll(1, 5) <= chance) {
        if (g_travel_weather_held < 255) g_travel_weather_held++;
        return;
    }
    if (g_travel_weather_shifts >= s_route.weather_max_shifts) {
        if (g_travel_weather_held < 255) g_travel_weather_held++;
        return;
    }
    w = tb_pick_weighted_except(s_route.weather_weight, TRAVEL_WEATHER_COUNT,
                                g_travel_weather);
    if (w == 0xFF) {
        if (g_travel_weather_held < 255) g_travel_weather_held++;
        return;
    }
    g_travel_weather = w;
    g_travel_weather_held = 0;
    g_travel_weather_shifts++;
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
            int8_t wprov;
            wprov = s_route.weather_prov[w];
            /* Umbrella / lantern round their weather's ration tax to
             * zero (the +1 becomes +0; heavier taxes are untouched). */
            if (w == TRAVEL_WEATHER_RAIN &&
                tb_has_gear(TRAVEL_GEAR_UMBRELLA)) {
                wprov = 0;
            }
            if (w == TRAVEL_WEATHER_FOG &&
                tb_has_gear(TRAVEL_GEAR_LANTERN)) {
                wprov = 0;
            }
            rate = (int16_t)(rate + (int16_t)wprov);
            if (rate < 0) rate = 0;
        }
        if (prov > rate) {
            tb_set(VARIABLE_ID_PROVISIONS, (int16_t)(prov - rate));
        } else if (prov > 0) {
            tb_set(VARIABLE_ID_PROVISIONS, 0);
        }
        tb_starve((uint8_t)(tb_get(VARIABLE_ID_PROVISIONS) == 0 &&
                               rate > 0));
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
            int8_t whunt;
            whunt = s_route.weather_hunt[g_travel_weather];
            /* Halved scouting penalties: rain -10 -> -5 with the
             * umbrella, fog -5 -> -2 with the lantern. */
            if (g_travel_weather == TRAVEL_WEATHER_RAIN &&
                tb_has_gear(TRAVEL_GEAR_UMBRELLA)) {
                whunt = -5;
            }
            if (g_travel_weather == TRAVEL_WEATHER_FOG &&
                tb_has_gear(TRAVEL_GEAR_LANTERN)) {
                whunt = -2;
            }
            chance += (int16_t)whunt;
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
        uint8_t extra;
        extra = (uint8_t)(0 - net);
        /* Lantern: lost steps shrink by 2, floored at zero.  Getting
         * lost still happens (the survey day and its 6 rations still
         * burn), it just never costs steps. */
        if (tb_has_gear(TRAVEL_GEAR_LANTERN)) {
            extra = (extra <= 2) ? 0 : (uint8_t)(extra - 2);
        }
        tb_add_steps(extra);
        g_travel_amount = 0;
        g_travel_extra = extra;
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
    if (o->gold != 0) {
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
    uint8_t early_max;
    g_travel_mcount = 0;
    g_travel_mdone = 0;
    if (g_travel_total == 0) return;
    count = tb_roll(TRAVEL_MARKERS_MIN, TRAVEL_MARKERS_MAX);
    /* First checkpoint within five steps: thresholds grow with col, so
     * the earliest col whose reach exceeds 5 caps an early window; a
     * forced dot inside it keeps mthr[0] <= 5 on any trip. */
    early_max = TRAVEL_MARKER_COL_MIN;
    for (c = TRAVEL_MARKER_COL_MIN; c <= TRAVEL_MARKER_COL_MAX; c++) {
        if (tb_marker_threshold(c, g_travel_total) <= 5) {
            early_max = c;
        } else {
            break;
        }
    }
    /* Random pass: forced early dot first, then distinct cols. */
    n = 0;
    c = tb_roll(TRAVEL_MARKER_COL_MIN, early_max);
    g_travel_mpos[n++] = c;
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
    /* Belt and braces: even if a future route is so long that col 4
     * alone needs >5 done, the first stop still lands within 5 steps. */
    if (n > 0 && g_travel_mthr[0] > 5) {
        g_travel_mthr[0] = 5;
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

/* Forecast peek (WRAM history + future, rows 16-17): clones the travel
 * RNG + weather latch, rolls four days ahead with the same
 * stay/decay/latch walk, parks them in g_travel_wx_future, then
 * restores the live state so looks never consume the live stream.
 * Self-contained like the other bank-11 bodies (no fixed calls). */
void travel_wx_peek_banked(void)
{
    uint8_t sv_w;
    uint8_t sv_h;
    uint8_t sv_s;
    uint16_t sv_rng;
    uint8_t i;
    sv_w = g_travel_weather;
    sv_h = g_travel_weather_held;
    sv_s = g_travel_weather_shifts;
    sv_rng = g_travel_rng;
    for (i = 0; i < 4; i++) {
        tb_weather_roll();
        g_travel_wx_future[i] = g_travel_weather;
    }
    g_travel_weather = sv_w;
    g_travel_weather_held = sv_h;
    g_travel_weather_shifts = sv_s;
    g_travel_rng = sv_rng;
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
    g_travel_qty = 1;
    g_travel_shop_msg = TRAVEL_SHOP_MSG_NONE;
    g_travel_faint = TRAVEL_FAINT_NONE;
    g_travel_seen = 0;
    g_travel_in_ruins = 0;
    g_travel_amount = 0;
    g_travel_extra = 0;
    g_travel_noprov = 0;
    g_travel_failed = 0;
    g_travel_weather = TRAVEL_WEATHER_NONE;
    g_travel_weather_held = 0;
    g_travel_weather_shifts = 0;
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
    for (i = 0; i < 4; i++) {
        g_travel_wx_hist[i] = TRAVEL_WEATHER_NONE;
        g_travel_wx_future[i] = TRAVEL_WEATHER_NONE;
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

/* Supply-shop quantity nudge (bank 11).  In: g_bk_byte_a (0 = less,
 * 1 = more).  Clamps 1..99 and never above what the purse affords
 * (floored at 1 so a broke hero still sees <1> and bloups on buy).
 * Division-free: the affordable count is found by repeated subtraction. */
void travel_supply_qty_banked(void)
{
    uint8_t inc;
    uint8_t price;
    int16_t gold;
    int16_t rest;
    uint8_t afford;
    uint8_t max;
    uint8_t q;
    inc = g_bk_byte_a;
    price = s_route.provisions_price;
    if (price == 0) {
        max = 99;
    } else {
        gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
        rest = gold;
        afford = 0;
        while (rest >= (int16_t)price && afford < 99) {
            rest = (int16_t)(rest - (int16_t)price);
            afford++;
        }
        max = afford;
        if (max == 0) max = 1;
    }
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

/* Bulk provisions buy (bank 11): buys the whole locked-in quantity in
 * one go.  All-or-nothing (a short purse bloups, buys nothing).  The
 * total is summed, never multiplied (no * in banked bodies, 52.11.3). */
void travel_supply_buy_banked(void)
{
    uint8_t price;
    uint8_t q;
    uint8_t i;
    uint16_t total;
    int16_t gold;
    price = s_route.provisions_price;
    q = g_travel_qty;
    if (q < 1) q = 1;
    if (q > 99) q = 99;
    total = 0;
    for (i = 0; i < q; i++) {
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
        tb_add_gold((int16_t)(0 - (int16_t)total));
    }
    tb_add_prov((int8_t)q);
    g_travel_shop_msg = TRAVEL_SHOP_MSG_BOUGHT;
    g_bk_sfx_req = (uint8_t)(SFX_CASH + 1);
    g_game.render_cache.valid = false;
}

/* One-shot gear buy (bank 11).  In: g_bk_byte_a = supply row
 * (TRAVEL_SUPPLY_BOOTS/UMBRELLA/LANTERN).  Buy-once: re-presses
 * report OWNED and a short purse reports NEED GOLD, both on the
 * row-17 message line (main-shop style) with a back blip. */
void travel_supply_gear_banked(void)
{
    uint8_t choice;
    uint8_t price;
    uint8_t bit;
    int16_t gold;
    choice = g_bk_byte_a;
    if (choice == TRAVEL_SUPPLY_BOOTS) {
        price = TRAVEL_GEAR_BOOTS_PRICE;
        bit = TRAVEL_GEAR_BOOTS;
    } else if (choice == TRAVEL_SUPPLY_UMBRELLA) {
        price = TRAVEL_GEAR_UMBRELLA_PRICE;
        bit = TRAVEL_GEAR_UMBRELLA;
    } else if (choice == TRAVEL_SUPPLY_LANTERN) {
        price = TRAVEL_GEAR_LANTERN_PRICE;
        bit = TRAVEL_GEAR_LANTERN;
    } else {
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        return;
    }
    if (tb_has_gear(bit)) {
        g_travel_shop_msg = TRAVEL_SHOP_MSG_OWNED;
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        g_game.render_cache.valid = false;
        return;
    }
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    if (gold < (int16_t)price) {
        g_travel_shop_msg = TRAVEL_SHOP_MSG_POOR;
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        g_game.render_cache.valid = false;
        return;
    }
    tb_add_gold((int16_t)(0 - (int16_t)price));
    tb_set(VARIABLE_ID_TRAVEL_GEAR,
           (int16_t)(tb_get(VARIABLE_ID_TRAVEL_GEAR) | (int16_t)bit));
    g_travel_shop_msg = TRAVEL_SHOP_MSG_BOUGHT;
    g_bk_sfx_req = (uint8_t)(SFX_CASH + 1);
    g_game.render_cache.valid = false;
}
