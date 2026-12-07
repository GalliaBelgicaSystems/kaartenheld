#pragma bank 17

#include "game.h"
#include "game_ids.h"
#include "banked.h"
#include "travel.h"
#include "gear_logic_generated.h"

/* ── Travel simulation & camp logic (travel-demo ROM only, bank 17) ─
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

/* Signed provisions delta, saturated 0..99 like the display strip
 * (the status row caps at two digits, so stock and display agree). */
static void tb_add_prov(int8_t delta)
{
    int16_t v;
    if (delta == 0) return;
    v = (int16_t)(tb_get(VARIABLE_ID_PROVISIONS) + (int16_t)delta);
    if (v < 0) v = 0;
    if (v > 99) v = 99;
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

/* Gear tier for a TRAVEL_SLOT_*, clamped to the slot's generated
 * tier count so staged garbage can never index past a table (tier 0
 * is the legacy flat bit).  Packing comes from travel.h. */
static uint8_t tb_gear_tier(uint8_t slot)
{
    int16_t v;
    uint8_t max;
    uint8_t tier;
    if (slot == TRAVEL_SLOT_BOOTS) {
        v = tb_get(VARIABLE_ID_GEAR_BOOTS);
        max = GEAR_BOOTS_TIERS;
    } else if (slot == TRAVEL_SLOT_UMBRELLA) {
        v = tb_get(VARIABLE_ID_GEAR_UMBRELLA);
        max = GEAR_UMBRELLA_TIERS;
    } else {
        v = tb_get(VARIABLE_ID_TRAVEL_GEAR);
        max = GEAR_LANTERN_TIERS;
    }
    if (slot == TRAVEL_SLOT_LANTERN) {
        tier = TRAVEL_LANTERN_TIEROF(v);
    } else {
        tier = TRAVEL_GEAR_TIEROF(v);
    }
    if (tier > max) tier = max;
    return tier;
}

/* Gear durability (0-100) for a TRAVEL_SLOT_*: boots/umbrella pack it
 * in their variable's hi byte, lantern in the gear bitmask hi byte.
 * Negative staged values read as zero (spent, never a huge number). */
static uint8_t tb_gear_dur(uint8_t slot)
{
    int16_t v;
    if (slot == TRAVEL_SLOT_BOOTS) {
        v = tb_get(VARIABLE_ID_GEAR_BOOTS);
    } else if (slot == TRAVEL_SLOT_UMBRELLA) {
        v = tb_get(VARIABLE_ID_GEAR_UMBRELLA);
    } else {
        v = tb_get(VARIABLE_ID_TRAVEL_GEAR);
    }
    if (v < 0) return 0;
    return TRAVEL_GEAR_DUROF(v);
}

/* Pack a tiered slot back into its variable (wear path below). */
static void tb_gear_store(uint8_t slot, uint8_t tier, uint8_t dur)
{
    int16_t packed;
    if (slot == TRAVEL_SLOT_LANTERN) {
        packed = TRAVEL_LANTERN_PACK(tb_get(VARIABLE_ID_TRAVEL_GEAR),
                                     tier, dur);
        tb_set(VARIABLE_ID_TRAVEL_GEAR, packed);
        return;
    }
    packed = TRAVEL_GEAR_PACK(tier, dur);
    if (slot == TRAVEL_SLOT_BOOTS) {
        tb_set(VARIABLE_ID_GEAR_BOOTS, packed);
    } else {
        tb_set(VARIABLE_ID_GEAR_UMBRELLA, packed);
    }
}

/* Slot protects iff owned: the legacy tier-0 bit (full effect, never
 * wears -- debug staging only) or a tier with durability left.  0%
 * disables the slot entirely. */
static uint8_t tb_gear_active(uint8_t slot)
{
    uint8_t tier;
    tier = tb_gear_tier(slot);
    if (tier == TRAVEL_TIER_NONE) {
        if (slot == TRAVEL_SLOT_BOOTS) return tb_has_gear(TRAVEL_GEAR_BOOTS);
        if (slot == TRAVEL_SLOT_UMBRELLA) return tb_has_gear(TRAVEL_GEAR_UMBRELLA);
        return tb_has_gear(TRAVEL_GEAR_LANTERN);
    }
    return (uint8_t)(tb_gear_dur(slot) > 0);
}

/* Material wear rate for one burned travel day: indexed from the
 * generated per-slot table (see gear/).  No switches, no * / %
 * (AGENTS.md 52.11.3/52.18). */
static uint8_t tb_wear_rate(uint8_t slot, uint8_t tier)
{
    uint8_t i;
    i = (uint8_t)(tier - 1);
    if (slot == TRAVEL_SLOT_BOOTS) return GEAR_BOOTS_WEAR[i];
    if (slot == TRAVEL_SLOT_UMBRELLA) return GEAR_UMBRELLA_WEAR[i];
    return GEAR_LANTERN_WEAR[i];
}

/* One durability wear step (called once per burned travel day, never
 * outside travel): every tiered slot with durability left loses its
 * material rate, floored at zero.  Hitting zero breaks the item: the
 * tier clears through the shared store below and the ownership bit
 * clears here (the slot reads unowned), and the trip latches a
 * g_travel_broken bit for the arrival popup, so the next merchant
 * visit re-buys rather than FIXes.  Legacy tier-0 bits never wear. */
static void tb_wear_step(void)
{
    uint8_t slot;
    uint8_t tier;
    uint8_t dur;
    uint8_t rate;
    for (slot = 0; slot <= TRAVEL_SLOT_LANTERN; slot++) {
        tier = tb_gear_tier(slot);
        if (tier == TRAVEL_TIER_NONE) continue;
        dur = tb_gear_dur(slot);
        if (dur == 0) continue;
        rate = tb_wear_rate(slot, tier);
        if (dur > rate) {
            dur = (uint8_t)(dur - rate);
        } else {
            dur = 0;
        }
        if (dur == 0) {
            /* Broke: clear the tier (the shared store below zeroes the
             * slot) and the ownership bit, and latch the trip bit for
             * the arrival popup, so the next merchant visit re-buys
             * rather than FIXes.  Immediate AND-masks on the shared
             * TRAVEL_GEAR low byte (the int16 read-modify-write does
             * not fit bank 11); lantern clears tier bits too (0xE3
             * keeps bits 0,1,5,6,7). */
            tier = 0;
            if (slot == TRAVEL_SLOT_LANTERN) {
                *(uint8_t *)&g_game.state.variables.values[VARIABLE_ID_TRAVEL_GEAR - 1] &= 0xE3u;
                g_travel_broken = (uint8_t)(g_travel_broken | TRAVEL_BROKEN_LANTERN);
            } else if (slot == TRAVEL_SLOT_BOOTS) {
                *(uint8_t *)&g_game.state.variables.values[VARIABLE_ID_TRAVEL_GEAR - 1] &= 0xFEu;
                g_travel_broken = (uint8_t)(g_travel_broken | TRAVEL_BROKEN_BOOTS);
            } else {
                *(uint8_t *)&g_game.state.variables.values[VARIABLE_ID_TRAVEL_GEAR - 1] &= 0xFDu;
                g_travel_broken = (uint8_t)(g_travel_broken | TRAVEL_BROKEN_UMBRELLA);
            }
        }
        tb_gear_store(slot, tier, dur);
    }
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

/* Uniform range roll without % or /: masked rejection-sample under span.
 * span == 0 means a full 256-value range (lo == 0, hi == 255): any byte
 * goes, so step once and return the low byte. */
static uint8_t tb_roll(uint8_t lo, uint8_t hi)
{
    uint8_t span;
    uint8_t mask;
    uint8_t r;
    if (hi <= lo) return lo;
    span = (uint8_t)(hi - lo + 1);
    if (span == 0) {
        tb_rng_step();
        r = (uint8_t)g_travel_rng;
        return (uint8_t)(lo + r);
    }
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

/* Tick delay (event detour), defined beside the sleep/dawn bodies. */
static void tb_add_ticks(uint8_t delay);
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

/* Effective rations burned per travel day: route base plus today's
 * weather extra (floored at zero).  Umbrella tiers round their
 * weather's positive tax down (wooden ceil-halves it, so it still
 * pays the shipped +1 tax in full; cloth+ erase it); lantern tiers
 * erase fog's.  Single source of truth for the burn path below and
 * the HUD rate row (baked by the forecast peek every frame).
 * No * / % (AGENTS.md 52.11.3). */
static int16_t tb_step_rate(void)
{
    int16_t rate;
    uint8_t w;
    uint8_t tier;
    rate = (int16_t)s_route.provisions_per_day;
    w = g_travel_weather;
    if (w != TRAVEL_WEATHER_NONE) {
        int8_t wprov;
        wprov = s_route.weather_prov[w];
        if (wprov > 0) {
            if (w == TRAVEL_WEATHER_RAIN &&
                tb_gear_active(TRAVEL_SLOT_UMBRELLA)) {
                /* Ceil-half the tax (never below 1 while any tax
                 * remains): on the shipped +1 rain tax wooden pays
                 * in full, which is exactly why cloth is worth
                 * the upgrade.  Legacy tier-0 bits erase like cloth. */
                tier = tb_gear_tier(TRAVEL_SLOT_UMBRELLA);
                if (tier == TRAVEL_TIER_NONE ||
                    GEAR_UMBRELLA_TAXDIV[(uint8_t)(tier - 1)] == 0) {
                    wprov = 0;
                } else {
                    wprov = (int8_t)(((uint8_t)wprov + 1u) >> 1);
                }
            }
            if (w == TRAVEL_WEATHER_FOG &&
                tb_gear_active(TRAVEL_SLOT_LANTERN)) {
                wprov = 0;
            }
        }
        rate = (int16_t)(rate + (int16_t)wprov);
        if (rate < 0) rate = 0;
    }
    return rate;
}

/* Halve a non-positive penalty without ever improving past zero:
 * -10 -> -5, -5 -> -2.  Data-driven: smaller (or positive) table
 * values pass through untouched, so gear can never make a road worse. */
static int8_t tb_halve_penalty(int8_t v)
{
    if (v >= 0) return v;
    return (int8_t)(-((-(int16_t)v) >> 1));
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

/* ── Dedicated weather RNG stream ───────────────────────────────
 * Weather rolls (stay/decay/latch + weighted picks) run on their own
 * xorshift stream, seeded once per journey from the travel stream.
 * Camp actions, event picks and surprise rolls keep consuming the
 * travel stream, so forecasting (peek) and player actions can never
 * reshuffle the weather -- the peeked strip stays exact.  Byte-for-byte
 * mirrors of the travel-stream helpers above (duplicated, not
 * parameterized: one call per helper, no indirection in hot rolls). */

/* Inline xorshift step on the weather stream. */
static void tb_wx_step(void)
{
    g_travel_wxrng ^= (uint16_t)(g_travel_wxrng << 7);
    g_travel_wxrng ^= (uint16_t)(g_travel_wxrng >> 9);
    g_travel_wxrng ^= (uint16_t)(g_travel_wxrng << 8);
}

/* Uniform range roll without % or /: masked rejection-sample under span.
 * span == 0 means a full 256-value range (lo == 0, hi == 255): any byte
 * goes, so step once and return the low byte (mirrors tb_roll --
 * keep in sync: the weather rolls must behave identically). */
static uint8_t tb_wx_roll(uint8_t lo, uint8_t hi)
{
    uint8_t span;
    uint8_t mask;
    uint8_t r;
    if (hi <= lo) return lo;
    span = (uint8_t)(hi - lo + 1);
    if (span == 0) {
        tb_wx_step();
        r = (uint8_t)g_travel_wxrng;
        return (uint8_t)(lo + r);
    }
    mask = 1;
    while (mask < (uint8_t)(span - 1)) {
        mask = (uint8_t)((mask << 1) | 1);
    }
    do {
        tb_wx_step();
        r = (uint8_t)((uint8_t)g_travel_wxrng & mask);
    } while (r >= span);
    return (uint8_t)(lo + r);
}

/* Weighted index pick over uint8_t weights (compiler enforces sum <= 255).
 * Returns 0xFF when all weights are zero. */
static uint8_t tb_wx_pick_weighted(const uint8_t *weights, uint8_t count)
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
    r = tb_wx_roll(0, (uint8_t)(sum - 1));
    cum = 0;
    for (i = 0; i < count; i++) {
        cum = (uint8_t)(cum + weights[i]);
        if (r < cum) return i;
    }
    return 0;
}

/* Weighted index pick over uint8_t weights, skipping `except`
 * (the incumbent weather when re-rolling after a change).
 * Returns 0xFF when every other weight is zero. */
static uint8_t tb_wx_pick_weighted_except(const uint8_t *weights, uint8_t count,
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
    r = tb_wx_roll(0, (uint8_t)(sum - 1));
    cum = 0;
    for (i = 0; i < count; i++) {
        if (i == except) continue;
        cum = (uint8_t)(cum + weights[i]);
        if (r < cum) return i;
    }
    return 0;
}

/* Roll the ambient weather for a new day (weather stream).  The first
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
        w = tb_wx_pick_weighted(s_route.weather_weight, TRAVEL_WEATHER_COUNT);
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
    if (tb_wx_roll(1, 5) <= chance) {
        if (g_travel_weather_held < 255) g_travel_weather_held++;
        return;
    }
    if (g_travel_weather_shifts >= s_route.weather_max_shifts) {
        if (g_travel_weather_held < 255) g_travel_weather_held++;
        return;
    }
    w = tb_wx_pick_weighted_except(s_route.weather_weight, TRAVEL_WEATHER_COUNT,
                                   g_travel_weather);
    if (w == 0xFF) {
        if (g_travel_weather_held < 255) g_travel_weather_held++;
        return;
    }
    g_travel_weather = w;
    g_travel_weather_held = 0;
    if (g_travel_weather_shifts < 255) g_travel_weather_shifts++;
}

/* Burn Convergence days, route rations, starvation tallies, and flip
 * the Lord supreme at zero.  step_mode == 1 rolls today's weather first
 * and burns 2 days in SNOW (1 otherwise); step_mode == 2 burns the
 * explicit count with no weather roll (sleep burns at the current
 * rate, dawn owns the forecasted roll); step_mode == 0 rolls weather
 * per burned day (event/victory day tolls). */
static void tb_burn_days(uint8_t n, uint8_t step_mode)
{
    uint8_t i;
    int16_t prov;
    int16_t rate;
    if (step_mode == 1) {
        tb_weather_roll();
        n = (g_travel_weather == TRAVEL_WEATHER_SNOW || g_travel_slow) ? 2 : 1;
    }
    /* The trip tally counts up here; the global Convergence countdown
     * only moves at arrival (settle), never mid-trip. */
    if (n > 0) {
        if (g_travel_trip_days <= (uint8_t)(255 - n)) {
            g_travel_trip_days = (uint8_t)(g_travel_trip_days + n);
        } else {
            g_travel_trip_days = 255;
        }
    }
    for (i = 0; i < n; i++) {
        if (!step_mode) {
            tb_weather_roll();
        }
        prov = tb_get(VARIABLE_ID_PROVISIONS);
        rate = tb_step_rate();
        if (prov > rate) {
            tb_set(VARIABLE_ID_PROVISIONS, (int16_t)(prov - rate));
        } else if (prov > 0) {
            tb_set(VARIABLE_ID_PROVISIONS, 0);
        }
        /* Only days that begin at zero provisions count as starving:
         * eating the last ration exactly (or part of the day's need)
         * is not going hungry.  `prov` still holds the pre-burn
         * stock here (the writes above go straight to state). */
        tb_starve((uint8_t)(prov <= 0 && rate > 0));
        /* Gear wears one material step per burned day (travel only:
         * the shop never touches durability). */
        tb_wear_step();
    }
}

void travel_burn_banked(void)
{
    tb_burn_days(g_bk_byte_a, g_bk_byte_b);
}

/* Trip tally settle (bank 17): the counted days come off the global
 * Convergence countdown (floored at zero; hitting zero arms the
 * Lord's arrival).  Runs once, at the destination. */
void travel_arrive_settle_banked(void)
{
    int16_t day;
    if (g_travel_trip_days == 0) return;
    day = tb_get(VARIABLE_ID_DAY);
    if (day > 0) {
        if (day > (int16_t)g_travel_trip_days) {
            day = (int16_t)(day - (int16_t)g_travel_trip_days);
        } else {
            day = 0;
        }
        tb_set(VARIABLE_ID_DAY, day);
    }
    g_travel_trip_days = 0;
    if (day == 0 && tb_get(VARIABLE_ID_LORD_POWER) == 0) {
        tb_set(VARIABLE_ID_LORD_POWER, 1);
    }
}

/* Cursor cycle lives below (same bank, direct call); forward declare
 * so camp/morning update bodies above it compile warning-free. */
void travel_cycle_choice_banked(void);
/* Sleep runner lives below the night body; direct same-bank call. */
void travel_sleep_run_banked(void);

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
    uint8_t lantern;
    uint8_t slow_cut;
    uint8_t ltier;
    action = g_bk_byte_a;
    g_bk_byte_b = TRAVEL_CAMP_RES_MSG;
    g_bk_byte_c = SFX_CONFIRM;
    if (action == TRAVEL_CAMP_ACT_HUNT) {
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
            uint8_t utier;
            whunt = s_route.weather_hunt[g_travel_weather];
            /* Halved scouting penalties: rain with the umbrella, fog
             * with the lantern (never worse than base).  Mithril
             * erases a negative rain penalty outright (hunt mode 1).
             * Legacy tier-0 bits halve like the base tiers. */
            if (g_travel_weather == TRAVEL_WEATHER_RAIN &&
                tb_gear_active(TRAVEL_SLOT_UMBRELLA)) {
                utier = tb_gear_tier(TRAVEL_SLOT_UMBRELLA);
                if (utier != TRAVEL_TIER_NONE &&
                    GEAR_UMBRELLA_HUNTMODE[(uint8_t)(utier - 1)] == 1 &&
                    whunt < 0) {
                    whunt = 0;
                } else {
                    whunt = tb_halve_penalty(whunt);
                }
            }
            if (g_travel_weather == TRAVEL_WEATHER_FOG &&
                tb_gear_active(TRAVEL_SLOT_LANTERN)) {
                whunt = tb_halve_penalty(whunt);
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
    if (action == TRAVEL_CAMP_ACT_REST) {
        /* Snapshot the camp's protection BEFORE the burn: the weather
         * roll inside tb_burn_days advances the day, but the rest
         * happens under the weather the player saw when choosing, and
         * a candle at 4% or less still lights the rest that spends
         * it (durability falls after).  Roll order on the travel
         * stream stays main roll then blowout. */
        lantern = tb_gear_active(TRAVEL_SLOT_LANTERN);
        ltier = tb_gear_tier(TRAVEL_SLOT_LANTERN);
        roll = tb_roll(1, 100);
        /* Candles blow out in the rain (1/2): the camp sits unlit
         * and the night ambush roll applies.  Oil lamps burn on.
         * Legacy tier-0 bits never blow out. */
        if (lantern && ltier != TRAVEL_TIER_NONE &&
            GEAR_LANTERN_BLOWOUT[(uint8_t)(ltier - 1)] != 0 &&
            g_travel_weather == TRAVEL_WEATHER_RAIN &&
            tb_roll(1, 2) == 1) {
            lantern = 0;
        }
        if (!lantern && roll <= 20) {
            /* Night ambush (1/5 unlit; a lit camp stays hidden):
             * fixed side stages an act-appropriate road battle (whose
             * victory burns the day, matching HUNT ambushes). */
            g_bk_byte_b = TRAVEL_CAMP_RES_AMBUSH;
            return;
        }
        tb_burn_days(1, 0);
        if (g_game.state.party.members[0].hp == 0) return;
        /* Mosquito slowdown stays an absolute 1/4 either way: the
         * ambush eats rolls 1..20, so the unlit slow band is 21..45. */
        slow_cut = lantern ? 25 : 45;
        if (roll <= slow_cut) {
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
     * add lost ones, and never promises a shortcut.  Snapshot lantern
     * protection BEFORE the burn so a 2%/4% lantern cushions the
     * survey that spends its last durability. */
    lantern = tb_gear_active(TRAVEL_SLOT_LANTERN);
    ltier = tb_gear_tier(TRAVEL_SLOT_LANTERN);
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
        uint8_t cushion;
        extra = (uint8_t)(0 - net);
        /* Lantern: lost steps shrink by the tier cushion, floored at
         * zero.  Getting lost still happens (the survey day and its
         * 6 rations still burn), it just never costs steps.  A spent
         * (0%) lantern guides no one; legacy tier-0 bits cushion 2. */
        if (lantern) {
            cushion = (ltier == TRAVEL_TIER_NONE)
                ? 2 : GEAR_LANTERN_CUSHION[(uint8_t)(ltier - 1)];
            extra = (extra <= cushion) ? 0 : (uint8_t)(extra - cushion);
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
    /* Detours cost clock ticks (time passes, no progress); shortcuts
     * eat the remaining marker distance (zeroing it resolves the
     * marker on the next march tick: arrival or camp, never a day). */
    if (o->delay > 0) {
        tb_add_ticks((uint8_t)o->delay);
    }
    if (o->save > 0) {
        if ((uint8_t)o->save >= g_travel_mdist) {
            g_travel_mdist = 0;
        } else {
            g_travel_mdist = (uint8_t)(g_travel_mdist - (uint8_t)o->save);
        }
    }
    g_travel_msg = is_opt1 ? TRAVEL_MSG_HELPED : TRAVEL_MSG_IGNORED;
    g_bk_byte_c = (o->gold > 0) ? SFX_CASH : SFX_CONFIRM;
    g_bk_byte_a = TRAVEL_RES_MSG;
}

/* ── Camp dots (white step markers), bank 11 ─────────────────────
 * One dot per trip marker, evenly spaced across the strip by
 * Bresenham (pure add/subtract, no division).  Reaching a dot IS
 * the camp; the hero strides dot to dot. */

void travel_markers_gen_banked(void)
{
    uint8_t n;
    uint8_t k;
    uint8_t x;
    uint16_t acc;
    g_travel_mcount = 0;
    if (g_travel_total == 0) return;
    /* Seed the weather stream from one travel draw (event path only):
     * camp rolls, marker rolls and event picks keep consuming the
     * travel stream without ever reshuffling the weather (and the
     * shared-RNG stream that faint/risk rolls draw from is untouched).
     * Board-open journeys (g_bk_byte_a != 0) keep the previewed
     * stream: the board already rolled the first days from this seed,
     * so re-seeding here would desync the forecast. */
    if (!g_bk_byte_a) {
        tb_rng_step();
        g_travel_wxrng = g_travel_rng;
    }
    /* Camp dots: one per trip marker (capped), evenly spaced across
     * the 120px strip by Bresenham (no division).  Strip cols run
     * 2..17 for px 0..120. */
    n = g_travel_total;
    if (n > TRAVEL_DOT_MAX) n = TRAVEL_DOT_MAX;
    acc = 0;
    x = 0;
    for (k = 0; k < n; k++) {
        acc = (uint16_t)(acc + 120u);
        while (acc >= g_travel_total) {
            acc = (uint16_t)(acc - g_travel_total);
            x++;
        }
        g_travel_mpos[k] = (uint8_t)(2u + (uint8_t)(x >> 3));
    }
    g_travel_mcount = n;

    /* Schedule Eagle-dungeon ruins offer once per trip unless boss defeated:
     * guaranteed in TRAVEL_DEMO, 30% per trip in main game. */
    g_travel_ruins_step = 0;
#ifdef TRAVEL_DEMO
    {
        uint8_t fb = (uint8_t)(STORY_FLAG_ID_EAGLE_BOSS_DEFEATED - 1);
        uint8_t mask = (uint8_t)(1u << (fb & 7));
        if ((g_game.state.flags.bytes[(uint8_t)(fb >> 3)] & mask) == 0) {
            uint8_t hi = (g_travel_total > 1) ? (uint8_t)(g_travel_total - 1) : 1;
            g_travel_ruins_step = tb_roll(1, hi);
        }
    }
#else
    if (tb_roll(0, 99) < 30) {
        uint8_t hi = (g_travel_total > 1) ? (uint8_t)(g_travel_total - 1) : 1;
        g_travel_ruins_step = tb_roll(1, hi);
    }
#endif
}

/* Restore Eagle dungeon enemies, chests, and locked doors on exit without boss kill. */
void travel_restore_dungeon_banked(void)
{
    static const uint8_t kMasks[8] = { 1, 2, 4, 8, 16, 32, 64, 128 };
    static const uint8_t kResetFlags[12] = {
        STORY_FLAG_ID_DUNGEON_KEY_WEST,
        STORY_FLAG_ID_DUNGEON_KEY_EAST,
        STORY_FLAG_ID_DUNGEON_KEY_R5,
        STORY_FLAG_ID_DUNGEON_KEY_R10,
        STORY_FLAG_ID_DUNGEON_KEY_R11,
        STORY_FLAG_ID_DUNGEON_KEY_R15,
        STORY_FLAG_ID_DUNGEON_DOOR_1,
        STORY_FLAG_ID_DUNGEON_DOOR_2,
        STORY_FLAG_ID_DUNGEON_DOOR_3,
        STORY_FLAG_ID_DUNGEON_DOOR_4,
        STORY_FLAG_ID_DUNGEON_DOOR_5,
        STORY_FLAG_ID_DUNGEON_DOOR_6
    };
    uint8_t i;
    for (i = 0; i < ZONE_DEFEAT_BYTES; i++) {
        g_game.state.world.bits[i] = 0;
    }
    for (i = 0; i < 12; i++) {
        uint8_t f = (uint8_t)(kResetFlags[i] - 1);
        g_game.state.flags.bytes[(uint8_t)(f >> 3)] &= (uint8_t)~kMasks[f & 7];
    }
    /* Remove any leftover dungeon small keys from the collection. */
    {
        uint8_t n = g_game.state.cards.collection.count;
        uint8_t j = 0;
        for (i = 0; i < n; i++) {
            if (g_game.state.cards.collection.entries[i].id != CARD_SMALL_KEY) {
                if (j != i) {
                    g_game.state.cards.collection.entries[j].id =
                        g_game.state.cards.collection.entries[i].id;
                    g_game.state.cards.collection.entries[j].count =
                        g_game.state.cards.collection.entries[i].count;
                }
                j++;
            }
        }
        g_game.state.cards.collection.count = j;
    }
}

/* Forecast peek (WRAM history + future, rows 16-17): clones the weather
 * stream + latch, rolls four days ahead with the same
 * stay/decay/latch walk, parks them in g_travel_wx_future, then
 * restores the live state so looks never consume the live stream.
 * Camp hunts, marker rolls and event picks draw from the travel
 * stream, so the peeked strip stays exact across player actions.
 * Also bakes the effective ration rate (same helper as the burn path)
 * for the HUD row, so the display can never disagree with the burn.
 * Self-contained like the other bank-11 bodies (no fixed calls). */
void travel_wx_peek_banked(void)
{
    uint8_t sv_w;
    uint8_t sv_h;
    uint8_t sv_s;
    uint16_t sv_rng;
    uint8_t i;
    int16_t rate;
    sv_w = g_travel_weather;
    sv_h = g_travel_weather_held;
    sv_s = g_travel_weather_shifts;
    sv_rng = g_travel_wxrng;
    for (i = 0; i < 4; i++) {
        tb_weather_roll();
        g_travel_wx_future[i] = g_travel_weather;
    }
    g_travel_weather = sv_w;
    g_travel_weather_held = sv_h;
    g_travel_weather_shifts = sv_s;
    g_travel_wxrng = sv_rng;
    rate = tb_step_rate();
    g_travel_wrate = (uint8_t)(rate > 9 ? 9 : rate);
}

/* ── Journey hero stride (frame-interpolated, bank 17) ──────────
 * (Moved out of bank-13 paint: that bank is at the brim, and paint
 * only needs to READ the cached g_travel_hero_px.)  Runs once per
 * frame from the fixed wrapper while marching in a clean view;
 * strides freeze under menus.  Each burned tick measures its pixel
 * share (ceil of remaining px over remaining ticks, pure
 * add/subtract); the share walks one pixel per frame across the
 * tick's 16 frames, so every hour is visibly walked and a 10-tick
 * leg reads as 10 walked steps landing exactly on the dot the same
 * tick the camp opens — no teleports anywhere. */
static uint8_t s_hero_last; /* marker countdown at the last stride */
static uint8_t s_hero_step; /* this tick's pixel share */
static uint8_t s_hero_acc;  /* frame-fraction accumulator (px per 16) */

void travel_hero_step_banked(void)
{
    uint8_t target;
    if (!g_travel_marching || g_travel_event != TRAVEL_EVENT_NONE ||
        g_travel_msg != TRAVEL_MSG_NONE || g_travel_supply) {
        return;
    }
    if (g_travel_camp < g_travel_mcount) {
        target = (uint8_t)((uint8_t)(g_travel_mpos[g_travel_camp] - 2u) << 3);
    } else {
        target = 120u;
    }
    if (g_travel_mdist != s_hero_last) {
        s_hero_last = g_travel_mdist;
        s_hero_acc = 0;
        s_hero_step = 0;
        if (target > g_travel_hero_px && g_travel_mdist > 0) {
            uint8_t rem = (uint8_t)(target - g_travel_hero_px);
            uint8_t acc = 0;
            while (acc < rem) {
                acc = (uint8_t)(acc + g_travel_mdist);
                s_hero_step++;
            }
        }
    }
    if (g_travel_hero_px < target) {
        s_hero_acc = (uint8_t)(s_hero_acc + s_hero_step);
        while (s_hero_acc >= 16u && g_travel_hero_px < target) {
            s_hero_acc = (uint8_t)(s_hero_acc - 16u);
            g_travel_hero_px++;
        }
    }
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
    g_travel_wrate = 0;
    g_travel_faint = TRAVEL_FAINT_NONE;
    g_travel_seen = 0;
    g_travel_in_ruins = 0;
    g_travel_ruins_step = 0;
    g_travel_amount = 0;
    g_travel_extra = 0;
    g_travel_noprov = 0;
    g_travel_failed = 0;
    g_travel_weather = TRAVEL_WEATHER_NONE;
    g_travel_weather_held = 0;
    g_travel_weather_shifts = 0;
    g_travel_wxrng = 0;
    g_travel_mcount = 0;
    g_travel_warn = 0;
    g_travel_marching = 0;
    g_travel_march_tick = 0;
    g_travel_slow = 0;
    g_travel_broken = 0;
    g_travel_tick = 0;
    g_travel_mdist = 0;
    g_travel_day = 0;
    g_travel_trip_days = 0;
    g_travel_night = TRAVEL_NIGHT_NONE;
    g_travel_morning = 0;
    g_travel_merchant = 0;
    g_travel_camp = 0;
    g_travel_study_bank = 0;
    g_travel_hero_px = 0;
    s_hero_last = 0;
    s_hero_step = 0;
    s_hero_acc = 0;
    for (i = 0; i < TRAVEL_DOT_MAX; i++) {
        g_travel_mpos[i] = 0;
    }
    for (i = 0; i < 4; i++) {
        g_travel_wx_hist[i] = TRAVEL_WEATHER_NONE;
        g_travel_wx_future[i] = TRAVEL_WEATHER_NONE;
    }
}

/* Boots step shave (bank 11): tiered material shave from the
 * generated shift table (see gear/: shave_a always applies,
 * shave_b 0xFF means single shift).  Gated on the shared active
 * check (legacy tier-0 bits shave quarters, a 0%-worn pair shaves
 * nothing) so staged tiered gear without the ownership bit behaves
 * exactly like shop-bought kit.
 * In: g_bk_byte_a = method steps. Out: g_bk_byte_b = shave. */
void travel_boots_shave_banked(void)
{
    uint8_t steps;
    uint8_t tier;
    uint8_t shave;
    uint8_t i;
    uint8_t b;
    steps = g_bk_byte_a;
    shave = 0;
    if (tb_gear_active(TRAVEL_SLOT_BOOTS)) {
        tier = tb_gear_tier(TRAVEL_SLOT_BOOTS);
        if (tier == TRAVEL_TIER_NONE) {
            shave = (uint8_t)(steps >> 2);
        } else {
            i = (uint8_t)(tier - 1);
            shave = (uint8_t)(steps >> GEAR_BOOTS_SHAVE_A[i]);
            b = GEAR_BOOTS_SHAVE_B[i];
            if (b != 0xFF) {
                shave = (uint8_t)((uint8_t)shave + (uint8_t)(steps >> b));
            }
            if (steps > 0 && shave >= steps) {
                shave = (uint8_t)(steps - 1);
            }
        }
    }
    g_bk_byte_b = shave;
}

/* Tick delay (event detour): the clock jumps without progress.  The
 * next march tick re-checks nightfall, so a big delay can force a
 * rough sleep on its own. */
static void tb_add_ticks(uint8_t delay)
{
    uint8_t room;
    room = (uint8_t)(255 - g_travel_tick);
    if (delay > room) delay = room;
    g_travel_tick = (uint8_t)(g_travel_tick + delay);
}

/* Dawn: roll the forecasted day (one weather-stream draw per day, so
 * the board preview stays exact), reset the clock, count the day,
 * record it for the forecast strip, and roll the next marker if the
 * previous one was reached (mdist == 0: journey start or camp
 * sleep); after a forced rough sleep the remaining ticks carry over.
 * In: g_bk_byte_a = march-through (1 starts marching at once, as on
 * journey start; 0 opens the morning menu). */
void travel_dawn_banked(void)
{
    uint8_t roll;
    uint8_t shave;
    uint8_t march;
    march = g_bk_byte_a;
    tb_weather_roll();
    g_travel_tick = 0;
    if (g_travel_day < 255) g_travel_day++;
    g_travel_wx_hist[(uint8_t)((g_travel_day - 1) & 3)] = g_travel_weather;
    if (g_travel_mdist == 0) {
        roll = tb_roll(s_route.marker_min, s_route.marker_max);
        g_bk_byte_a = roll;
        travel_boots_shave_banked();
        shave = g_bk_byte_b;
        if (shave >= roll) {
            roll = 1;
        } else {
            roll = (uint8_t)(roll - shave);
        }
        if (roll < TRAVEL_MARKER_FLOOR) roll = TRAVEL_MARKER_FLOOR;
        /* Camp-study shortcut banked the previous evening: shave it
         * off the fresh roll (floored at zero, like the morning
         * study; the route was scouted, not the boots). */
        if (g_travel_study_bank != 0) {
            if (g_travel_study_bank >= roll) {
                roll = 0;
            } else {
                roll = (uint8_t)(roll - g_travel_study_bank);
            }
            g_travel_study_bank = 0;
        }
        g_travel_mdist = roll;
    }
    g_travel_choice = 0;
    g_travel_night = TRAVEL_NIGHT_NONE;
    if (march) {
        g_travel_morning = 0;
        g_travel_marching = 1;
    } else {
        g_travel_morning = 1;
        g_travel_marching = 0;
    }
    g_travel_march_tick = 0;
    /* Dawn always repaints: new weather, new clock, new menu. */
    g_game.render_cache.valid = false;
}

/* Press-on wrap (bank 17): the hero marched the whole clock round
 * (ticks 17-23 pressing on).  The night costs a full day with no
 * rest; then dawn owns the forecasted roll and the morning menu.
 * Out: g_bk_byte_a WRAPUI_* (faint skips the dawn roll, like the
 * sleep body, so a starving stream stays deterministic). */
void travel_wrap_dawn_banked(void)
{
    g_travel_night = TRAVEL_NIGHT_NONE;
    tb_burn_days(1, 2);
    if (g_game.state.party.members[0].hp == 0) {
        g_bk_byte_a = TRAVEL_WRAPUI_FAINT;
        return;
    }
    g_bk_byte_a = 0;
    travel_dawn_banked();
    g_bk_byte_a = TRAVEL_WRAPUI_WAKE;
}

/* SLEEP (in: g_bk_byte_a = rough).  Safe sleeps heal full and never
 * ambush; rough sleeps heal half of missing (rounded down) and an
 * unlit camp rolls the 1/5 night ambush BEFORE the burn (victory
 * burns the day, matching the old camp ambushes).  Both burn the
 * day's rations at today's rate (snow doubles) with no weather roll,
 * then dawn owns the forecasted roll.  Out: TRAVEL_CAMP_RES_MSG (a
 * dawned next day waits behind the message) or AMBUSH. */
void travel_sleep_banked(void)
{
    uint8_t rough;
    uint8_t lantern;
    uint8_t ltier;
    uint8_t roll;
    uint8_t old_hp;
    uint8_t max_hp;
    rough = g_bk_byte_a;
    g_bk_byte_b = TRAVEL_CAMP_RES_MSG;
    g_bk_byte_c = SFX_CONFIRM;
    /* Snapshot the camp's protection BEFORE the burn (same pattern as
     * the old REST: a candle at 4% or less still lights the sleep
     * that spends its last durability). */
    lantern = tb_gear_active(TRAVEL_SLOT_LANTERN);
    ltier = tb_gear_tier(TRAVEL_SLOT_LANTERN);
    if (lantern && ltier != TRAVEL_TIER_NONE &&
        GEAR_LANTERN_BLOWOUT[(uint8_t)(ltier - 1)] != 0 &&
        g_travel_weather == TRAVEL_WEATHER_RAIN &&
        tb_roll(1, 2) == 1) {
        lantern = 0;
    }
    if (rough && !lantern) {
        roll = tb_roll(1, 100);
        if (roll <= TRAVEL_CAMP_ROUGH_AMBUSH_CHANCE) {
            g_bk_byte_b = TRAVEL_CAMP_RES_AMBUSH;
            return;
        }
    }
    old_hp = g_game.state.party.members[0].hp;
    max_hp = g_game.state.party.members[0].max_hp;
    if (rough) {
        tb_apply_hp((int8_t)((uint8_t)(max_hp - old_hp) >> 1), 0);
    } else {
        g_game.state.party.members[0].hp = max_hp;
        g_game.world.player.hp = max_hp;
    }
    g_travel_amount = (uint8_t)(g_game.state.party.members[0].hp - old_hp);
    g_travel_extra = 0;
    tb_burn_days((g_travel_weather == TRAVEL_WEATHER_SNOW) ? 2 : 1, 2);
    if (g_game.state.party.members[0].hp == 0) return;
    /* Every dawn opens the morning menu (march-through only happens
     * on journey start, which dispatches dawn directly).  Re-pin the
     * result AFTER dawn: the marker roll stages its boots shave in
     * g_bk_byte_b, which would otherwise alias AMBUSH (2) whenever
     * the shave lands exactly there. */
    g_bk_byte_a = 0;
    travel_dawn_banked();
    g_bk_byte_b = TRAVEL_CAMP_RES_MSG;
    g_travel_msg = TRAVEL_MSG_WAKE;
}

/* Morning HUNT (bank 17): spend HUNT ticks, advance toward the marker,
 * forage provisions (jackpot logic mirrors the old camp hunt, minus
 * the day burn: ticks are the cost now).  Ticks past the day portion
 * fizzle into a forced rough sleep; unlit hunts may ambush and hurt
 * hunts injure, as before.  Out: MORNINGUI_MSG/AMBUSH, or
 * MORNINGUI_NIGHT when the clock runs out (fixed sleeps rough). */
void travel_morning_hunt_banked(void)
{
    uint8_t hungry;
    uint8_t ambush_cut;
    uint8_t hurt_cut;
    uint8_t roll;
    uint8_t found;
    int16_t chance;
    uint8_t dayticks;
    g_bk_byte_b = TRAVEL_MORNINGUI_MSG;
    g_bk_byte_c = SFX_CONFIRM;
    tb_add_ticks(TRAVEL_MORNING_HUNT_TICKS);
    dayticks = (g_travel_weather == TRAVEL_WEATHER_SNOW)
        ? TRAVEL_SNOW_DAY_TICKS : TRAVEL_DAY_TICKS;
    if (g_travel_tick > dayticks) {
        g_bk_byte_b = TRAVEL_MORNINGUI_NIGHT;
        return;
    }
    hungry = (uint8_t)(tb_get(VARIABLE_ID_PROVISIONS) <= 0);
    ambush_cut = hungry ? 14 : 10;
    hurt_cut = hungry ? 40 : 25;
    roll = tb_roll(1, 100);
    if (roll <= ambush_cut) {
        g_bk_byte_b = TRAVEL_MORNINGUI_AMBUSH;
        return;
    }
    if (roll <= hurt_cut) {
        tb_apply_hp(0, 2);
        if (g_game.state.party.members[0].hp == 0) return;
        g_travel_amount = 2;
        g_travel_extra = 0;
        g_travel_msg = TRAVEL_MSG_HUNT_HURT;
        g_bk_byte_c = SFX_BACK;
        return;
    }
    chance = (int16_t)s_route.hunt_jackpot_chance;
    if (g_travel_weather != TRAVEL_WEATHER_NONE) {
        int8_t whunt;
        uint8_t utier;
        whunt = s_route.weather_hunt[g_travel_weather];
        if (g_travel_weather == TRAVEL_WEATHER_RAIN &&
            tb_gear_active(TRAVEL_SLOT_UMBRELLA)) {
            utier = tb_gear_tier(TRAVEL_SLOT_UMBRELLA);
            if (utier != TRAVEL_TIER_NONE &&
                GEAR_UMBRELLA_HUNTMODE[(uint8_t)(utier - 1)] == 1 &&
                whunt < 0) {
                whunt = 0;
            } else {
                whunt = tb_halve_penalty(whunt);
            }
        }
        if (g_travel_weather == TRAVEL_WEATHER_FOG &&
            tb_gear_active(TRAVEL_SLOT_LANTERN)) {
            whunt = tb_halve_penalty(whunt);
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
        found = tb_roll(s_route.hunt_prov_min,
                        s_route.hunt_prov_max);
    }
    tb_add_prov((int8_t)found);
    tb_add_prov((int8_t)(0 - (int8_t)TRAVEL_MORNING_HUNT_PROV_COST));
    if (g_travel_mdist > TRAVEL_MORNING_HUNT_PROGRESS) {
        g_travel_mdist =
            (uint8_t)(g_travel_mdist - TRAVEL_MORNING_HUNT_PROGRESS);
    } else {
        g_travel_mdist = 0;
    }
    g_travel_amount = found;
    g_travel_extra = 0;
    g_travel_msg = TRAVEL_MSG_HUNTED;
    g_bk_byte_c = SFX_CASH;
}

/* Morning STUDY (bank 17): spend STUDY ticks, roll the route's
 * shortcut range off the remaining marker ticks (floored at zero;
 * zeroing the marker resolves arrival/camp on the next march).
 * Ticks past the day portion fizzle into a forced rough sleep.
 * Out: MORNINGUI_MSG, or MORNINGUI_NIGHT. */
void travel_morning_study_banked(void)
{
    uint8_t saved;
    uint8_t dayticks;
    g_bk_byte_b = TRAVEL_MORNINGUI_MSG;
    g_bk_byte_c = SFX_CONFIRM;
    tb_add_ticks(TRAVEL_MORNING_STUDY_TICKS);
    dayticks = (g_travel_weather == TRAVEL_WEATHER_SNOW)
        ? TRAVEL_SNOW_DAY_TICKS : TRAVEL_DAY_TICKS;
    if (g_travel_tick > dayticks) {
        g_bk_byte_b = TRAVEL_MORNINGUI_NIGHT;
        return;
    }
    saved = tb_roll(s_route.study_save_min, s_route.study_save_max);
    if (saved >= g_travel_mdist) {
        g_travel_mdist = 0;
    } else {
        g_travel_mdist = (uint8_t)(g_travel_mdist - saved);
    }
    g_travel_amount = saved;
    g_travel_extra = 0;
    g_travel_msg = TRAVEL_MSG_STUDIED;
}

/* Morning SLEEP (bank 17): pass one tick, nothing else (placeholder
 * for now).  Ticks past the day portion fizzle into a forced rough
 * sleep.  Out: MORNINGUI_MSG (silent, menu persists), or
 * MORNINGUI_NIGHT. */
void travel_morning_sleep_banked(void)
{
    uint8_t dayticks;
    g_bk_byte_b = TRAVEL_MORNINGUI_MSG;
    g_bk_byte_c = SFX_CONFIRM;
    g_travel_msg = TRAVEL_MSG_NONE;
    tb_add_ticks(TRAVEL_MORNING_SLEEP_TICKS);
    dayticks = (g_travel_weather == TRAVEL_WEATHER_SNOW)
        ? TRAVEL_SNOW_DAY_TICKS : TRAVEL_DAY_TICKS;
    if (g_travel_tick > dayticks) {
        g_bk_byte_b = TRAVEL_MORNINGUI_NIGHT;
    }
}

/* Morning menu input + action dispatch (bank 17).  Reads edges
 * directly (same-bank, no trampoline): UP/DOWN cycles 0..3, B marches
 * at once, A/START confirms (MARCH walks, otherwise the HUNT/STUDY/
 * SLEEP body runs inline and its outcome is forwarded).  MARCH is
 * handled inline (menu-flag clear, march resumes, SFX mailbox);
 * fixed code acts on MSG/AMBUSH/NIGHT only.  Out: g_bk_byte_a
 * MORNINGUI_*, g_bk_byte_c SFX. */
void travel_morning_update_banked(void)
{
    uint8_t edges;
    edges = (uint8_t)(g_inp_pad & (uint8_t)~g_inp_prev);
    g_bk_byte_a = TRAVEL_MORNINGUI_NONE;
    if (edges & (uint8_t)((1u << INPUT_UP) | (1u << INPUT_LEFT))) {
        g_travel_choice = (g_travel_choice == 0)
            ? TRAVEL_MORNING_MAX : (uint8_t)(g_travel_choice - 1);
        g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
        g_game.render_cache.valid = false;
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_DOWN) | (1u << INPUT_RIGHT))) {
        g_travel_choice = (g_travel_choice >= TRAVEL_MORNING_MAX)
            ? 0 : (uint8_t)(g_travel_choice + 1);
        g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
        g_game.render_cache.valid = false;
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_B)) {
        g_travel_morning = 0;
        g_travel_marching = 1;
        g_travel_march_tick = 0;
        g_travel_choice = 0;
        g_bk_sfx_req = (uint8_t)(SFX_CONFIRM + 1);
        g_game.render_cache.valid = false;
        g_bk_byte_a = TRAVEL_MORNINGUI_MARCH;
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) {
        if (g_travel_choice == TRAVEL_MORNING_MARCH) {
            g_travel_morning = 0;
            g_travel_marching = 1;
            g_travel_march_tick = 0;
            g_travel_choice = 0;
            g_bk_sfx_req = (uint8_t)(SFX_CONFIRM + 1);
            g_game.render_cache.valid = false;
            g_bk_byte_a = TRAVEL_MORNINGUI_MARCH;
            return;
        }
        if (g_travel_choice == TRAVEL_MORNING_HUNT) {
            travel_morning_hunt_banked();
        } else if (g_travel_choice == TRAVEL_MORNING_STUDY) {
            travel_morning_study_banked();
        } else {
            travel_morning_sleep_banked();
        }
        /* Inline actions report in g_bk_byte_b (camp-body convention);
         * translate to the update body's g_bk_byte_a contract. */
        g_bk_byte_a = g_bk_byte_b;
        return;
    }
}

/* Camp decision-menu clock (bank 17): day ticks under the current
 * weather (snow days are short).  Paint's row blanking duplicates
 * this 3-liner: banks cannot share code. */
static uint8_t tb_camp_dayticks(void)
{
    if (g_travel_weather == TRAVEL_WEATHER_SNOW) {
        return TRAVEL_SNOW_DAY_TICKS;
    }
    return TRAVEL_DAY_TICKS;
}

/* Camp HUNT excursion (bank 17): a 6-tick forage around a safe camp.
 * Same jackpot/yield tables and 1-provision effort cost as the morning
 * hunt, but no marker progress (the party comes back to the fire)
 * and no roadside ambush or injury (home ground).  The input body
 * gates availability (tick + 6 fits the day), so no night fizzle is
 * possible.  Out: CAMPUI_MSG + SFX. */
static void travel_camp_hunt_banked(void)
{
    uint8_t hungry;
    uint8_t found;
    int16_t chance;
    uint8_t dayticks;
    g_bk_byte_b = TRAVEL_CAMPUI_MSG;
    g_bk_byte_c = SFX_CASH;
    hungry = (uint8_t)(tb_get(VARIABLE_ID_PROVISIONS) <= 0);
    tb_add_ticks(TRAVEL_MORNING_HUNT_TICKS);
    chance = (int16_t)s_route.hunt_jackpot_chance;
    if (g_travel_weather != TRAVEL_WEATHER_NONE) {
        int8_t whunt;
        uint8_t utier;
        whunt = s_route.weather_hunt[g_travel_weather];
        if (g_travel_weather == TRAVEL_WEATHER_RAIN &&
            tb_gear_active(TRAVEL_SLOT_UMBRELLA)) {
            utier = tb_gear_tier(TRAVEL_SLOT_UMBRELLA);
            if (utier != TRAVEL_TIER_NONE &&
                GEAR_UMBRELLA_HUNTMODE[(uint8_t)(utier - 1)] == 1 &&
                whunt < 0) {
                whunt = 0;
            } else {
                whunt = tb_halve_penalty(whunt);
            }
        }
        if (g_travel_weather == TRAVEL_WEATHER_FOG &&
            tb_gear_active(TRAVEL_SLOT_LANTERN)) {
            whunt = tb_halve_penalty(whunt);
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
        found = tb_roll(s_route.hunt_prov_min,
                        s_route.hunt_prov_max);
    }
    tb_add_prov((int8_t)found);
    tb_add_prov((int8_t)(0 - (int8_t)TRAVEL_MORNING_HUNT_PROV_COST));
    g_travel_amount = found;
    g_travel_extra = 0;
    g_travel_msg = TRAVEL_MSG_HUNTED;
    /* The outing may have priced its own row out of the day: park
     * back on SLEEP so the cursor never sits on a hidden row. */
    dayticks = tb_camp_dayticks();
    if ((uint8_t)(g_travel_tick + TRAVEL_MORNING_HUNT_TICKS) > dayticks) {
        g_travel_choice = TRAVEL_CAMP_SLEEP;
    }
}

/* Camp STUDY (bank 17): 4 ticks poring over the route at the fire,
 * banking a shortcut off the NEXT dawn's marker roll (consumed in
 * travel_dawn_banked, floored at zero).  Gated like HUNT.  Out:
 * CAMPUI_MSG + SFX. */
static void travel_camp_study_banked(void)
{
    uint8_t saved;
    uint8_t dayticks;
    g_bk_byte_b = TRAVEL_CAMPUI_MSG;
    g_bk_byte_c = SFX_CONFIRM;
    tb_add_ticks(TRAVEL_MORNING_STUDY_TICKS);
    saved = tb_roll(s_route.study_save_min, s_route.study_save_max);
    g_travel_study_bank = (uint8_t)(g_travel_study_bank + saved);
    g_travel_amount = saved;
    g_travel_extra = 0;
    g_travel_msg = TRAVEL_MSG_STUDIED;
    dayticks = tb_camp_dayticks();
    if ((uint8_t)(g_travel_tick + TRAVEL_MORNING_STUDY_TICKS) > dayticks) {
        g_travel_choice = TRAVEL_CAMP_SLEEP;
    }
}

/* Camp march-on (bank 17): roll the next leg (same dawn roll +
 * boots shave + floor, but no day burned, no heal, no morning menu)
 * and resume marching on the same clock.  Out: CAMPUI_MARCH. */
static void travel_camp_march_banked(void)
{
    uint8_t roll;
    uint8_t shave;
    roll = tb_roll(s_route.marker_min, s_route.marker_max);
    g_bk_byte_a = roll;
    travel_boots_shave_banked();
    shave = g_bk_byte_b;
    if (shave >= roll) {
        roll = 1;
    } else {
        roll = (uint8_t)(roll - shave);
    }
    if (roll < TRAVEL_MARKER_FLOOR) roll = TRAVEL_MARKER_FLOOR;
    g_travel_mdist = roll;
    g_travel_choice = TRAVEL_CAMP_SLEEP;
    g_travel_marching = 1;
    g_travel_march_tick = 0;
    /* Report AFTER the boots-shave call above: it stages its own
     * result in g_bk_byte_b and would clobber an earlier write.
     * Confirm goes through the same-frame mailbox (fixed-side MARCH
     * returns without touching g_bk_byte_c), mirroring the morning
     * MARCH path. */
    g_bk_byte_b = TRAVEL_CAMPUI_MARCH;
    g_bk_sfx_req = (uint8_t)(SFX_CONFIRM + 1);
    g_game.render_cache.valid = false;
}

/* Camp cursor cycle (bank 17): step to the next available decision
 * row with wrap (SLEEP always; HUNT/STUDY while tick + cost fits the
 * day; PROV on trading posts; CONTINUE always).  Down/right move
 * forward. */
static void travel_camp_cycle_banked(uint8_t down, uint8_t dayticks)
{
    uint8_t i;
    for (i = 0; i < 5; i++) {
        if (down) {
            g_travel_choice = (g_travel_choice >= TRAVEL_CAMP_MAX)
                ? 0 : (uint8_t)(g_travel_choice + 1);
        } else {
            g_travel_choice = (g_travel_choice == 0)
                ? TRAVEL_CAMP_MAX : (uint8_t)(g_travel_choice - 1);
        }
        if (g_travel_choice == TRAVEL_CAMP_SLEEP) break;
        if (g_travel_choice == TRAVEL_CAMP_HUNT) {
            if ((uint8_t)(g_travel_tick + TRAVEL_MORNING_HUNT_TICKS) <= dayticks) break;
            continue;
        }
        if (g_travel_choice == TRAVEL_CAMP_STUDY) {
            if ((uint8_t)(g_travel_tick + TRAVEL_MORNING_STUDY_TICKS) <= dayticks) break;
            continue;
        }
        if (g_travel_choice == TRAVEL_CAMP_PROV) {
            if (g_travel_merchant) break;
            continue;
        }
        /* CONTINUE is always available (nightfall mid-leg opens the
         * night choice, so marching on is never a dead end). */
        break;
    }
    g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
    g_game.render_cache.valid = false;
}

/* Camp decision menu input + action dispatch (bank 17): UP/DOWN (or
 * LEFT/RIGHT off the PROV row) cycle the available rows; LEFT/RIGHT
 * on PROV adjusts the buy quantity; B sleeps (mandatory stop);
 * A/START runs the row (SLEEP sleeps, HUNT/STUDY forage/bank then
 * report, PROV buys, CONTINUE marches on at once).  Fixed side
 * sleeps, runs the bank-16 quantity/buy bodies, shows the result
 * message, or resumes marching.  Out: g_bk_byte_a CAMPUI_*,
 * g_bk_byte_b QTY direction (1 = up). */
void travel_camp_update_banked(void)
{
    uint8_t edges;
    uint8_t dayticks;
    edges = (uint8_t)(g_inp_pad & (uint8_t)~g_inp_prev);
    g_bk_byte_a = TRAVEL_CAMPUI_NONE;
    g_bk_byte_b = 0;
    dayticks = tb_camp_dayticks();
    if (edges & (uint8_t)((1u << INPUT_LEFT) | (1u << INPUT_RIGHT))) {
        if (g_travel_choice == TRAVEL_CAMP_PROV) {
            g_bk_byte_b = (uint8_t)((edges & (uint8_t)(1u << INPUT_RIGHT)) != 0);
            g_bk_byte_a = TRAVEL_CAMPUI_QTY;
        } else {
            travel_camp_cycle_banked((uint8_t)((edges & (uint8_t)(1u << INPUT_RIGHT)) != 0), dayticks);
            g_bk_byte_a = TRAVEL_CAMPUI_NONE;
        }
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_UP) | (1u << INPUT_DOWN))) {
        travel_camp_cycle_banked((uint8_t)((edges & (uint8_t)(1u << INPUT_DOWN)) != 0), dayticks);
        g_bk_byte_a = TRAVEL_CAMPUI_NONE;
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_B)) {
        g_bk_byte_a = TRAVEL_CAMPUI_SLEEP;
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) {
        if (g_travel_choice == TRAVEL_CAMP_HUNT) {
            travel_camp_hunt_banked();
            g_bk_byte_a = g_bk_byte_b;
        } else if (g_travel_choice == TRAVEL_CAMP_STUDY) {
            travel_camp_study_banked();
            g_bk_byte_a = g_bk_byte_b;
        } else if (g_travel_choice == TRAVEL_CAMP_PROV) {
            g_bk_byte_a = TRAVEL_CAMPUI_BUY;
        } else if (g_travel_choice == TRAVEL_CAMP_CONTINUE) {
            travel_camp_march_banked();
            g_bk_byte_a = g_bk_byte_b;
        } else {
            g_bk_byte_a = TRAVEL_CAMPUI_SLEEP;
        }
        return;
    }
}

/* Night menu input (bank 17): UP/DOWN cycles PRESS ON / MAKE CAMP,
 * A/START confirms, B makes camp (safe default).  PRESS resumes
 * marching inline (morning-MARCH pattern); CAMP runs the full sleep
 * inline and reports unified codes so the fixed side shares one
 * tail with the dawn/camp menus.  Out: g_bk_byte_a MENUUI_*,
 * g_bk_byte_c sfx. */
void travel_night_update_banked(void)
{
    uint8_t edges;
    uint8_t res;
    edges = (uint8_t)(g_inp_pad & (uint8_t)~g_inp_prev);
    g_bk_byte_a = TRAVEL_MENUUI_NONE;
    if (edges & (uint8_t)((1u << INPUT_UP) | (1u << INPUT_DOWN))) {
        g_bk_byte_a = TRAVEL_NIGHT_MAX;
        g_bk_byte_b = (uint8_t)((edges & (uint8_t)(1u << INPUT_DOWN)) != 0);
        travel_cycle_choice_banked();
        g_bk_byte_a = TRAVEL_MENUUI_NONE;
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_LEFT) | (1u << INPUT_RIGHT))) {
        g_bk_byte_a = TRAVEL_NIGHT_MAX;
        g_bk_byte_b = (uint8_t)((edges & (uint8_t)(1u << INPUT_RIGHT)) != 0);
        travel_cycle_choice_banked();
        g_bk_byte_a = TRAVEL_MENUUI_NONE;
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_B)) {
        g_travel_night = TRAVEL_NIGHT_NONE;
        g_bk_byte_a = 1;
        travel_sleep_run_banked();
        res = g_bk_byte_a;
        if (res == TRAVEL_RUNUI_AMBUSH) {
            g_bk_byte_a = TRAVEL_MENUUI_SLEEP_AMBUSH;
            return;
        }
        g_bk_byte_a = TRAVEL_MENUUI_MSG;
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) {
        if (g_travel_choice == TRAVEL_NIGHTOPT_PRESS) {
            g_travel_night = TRAVEL_NIGHT_PRESS;
            g_travel_marching = 1;
            g_travel_march_tick = 0;
            g_travel_choice = 0;
            g_bk_sfx_req = (uint8_t)(SFX_CONFIRM + 1);
            g_game.render_cache.valid = false;
            g_bk_byte_a = TRAVEL_MENUUI_NONE;
            return;
        }
        g_travel_night = TRAVEL_NIGHT_NONE;
        g_bk_byte_a = 1;
        travel_sleep_run_banked();
        res = g_bk_byte_a;
        if (res == TRAVEL_RUNUI_AMBUSH) {
            g_bk_byte_a = TRAVEL_MENUUI_SLEEP_AMBUSH;
            return;
        }
        g_bk_byte_a = TRAVEL_MENUUI_MSG;
        return;
    }
}

/* Press-on night tick (bank 17): high ambush roll on the shared
 * stream (banked-safe direct read, never the trampoline rng_next).
 * A hit stages a road battle fixed-side (empty pool falls through
 * to the march).  Out: g_bk_byte_a = 1 on a hit, 0 quiet. */
void travel_press_tick_banked(void)
{
    g_bk_byte_a = 0;
    tb_rng_step();
    if ((uint8_t)(g_travel_rng >> 8) < TRAVEL_NIGHT_PRESS_AMBUSH_CHANCE) {
        g_bk_byte_a = 1;
    }
}

/* Full sleep run (bank 17): executes the sleep body, evaluates
 * the outcome.  WAKE stages inline on a dawn; AMBUSH/FAINT return
 * for fixed-side staging (shared-RNG determinism lives fixed-side).
 * In: g_bk_byte_a = rough.  Out: g_bk_byte_a RUNUI_*, g_bk_byte_c
 * sfx.  Faint never stages here: the fixed tail re-checks (the hero
 * is dead on arrival, so the check always fires). */
void travel_sleep_run_banked(void)
{
    uint8_t rough;
    rough = g_bk_byte_a;
    g_bk_byte_a = rough;
    travel_sleep_banked();
    if (g_bk_byte_b == TRAVEL_CAMP_RES_AMBUSH) {
        g_bk_byte_a = TRAVEL_RUNUI_AMBUSH;
        return;
    }
    if (g_game.state.party.members[0].hp == 0) {
        g_bk_byte_a = TRAVEL_RUNUI_FAINT;
        return;
    }
    g_bk_byte_a = TRAVEL_RUNUI_DONE;
}

/* Unified menu input (bank 17): morning HUNT/STUDY/SLEEP/MARCH,
 * camp STAY/HUNT/STUDY/PROV by state.  Cursor moves and MARCH resume
 * inline in the sub-bodies; SLEEP rows run the full sleep inline here
 * (safe camp = rough 0, morning fizzle = rough 1).  Fixed side
 * handles only QTY/BUY (bank-16 bodies), AMBUSH staging, and the
 * shared faint-check + sfx tail.  Out: g_bk_byte_a MENUUI_*,
 * g_bk_byte_b QTY dir, g_bk_byte_c sfx. */
void travel_menu_update_banked(void)
{
    uint8_t res;
    if (g_travel_morning) {
        travel_morning_update_banked();
        res = g_bk_byte_a;
        if (res == TRAVEL_MORNINGUI_NIGHT) {
            g_bk_byte_a = 1;
            travel_sleep_run_banked();
            res = g_bk_byte_a;
            if (res == TRAVEL_RUNUI_AMBUSH) {
                g_bk_byte_a = TRAVEL_MENUUI_SLEEP_AMBUSH;
                return;
            }
            g_bk_byte_a = TRAVEL_MENUUI_MSG;
            return;
        }
        if (res == TRAVEL_MORNINGUI_MARCH) {
            g_bk_byte_a = TRAVEL_MENUUI_MARCH;
            return;
        }
        if (res == TRAVEL_MORNINGUI_AMBUSH) {
            g_bk_byte_a = TRAVEL_MENUUI_AMBUSH;
            return;
        }
        if (res == TRAVEL_MORNINGUI_MSG) {
            g_bk_byte_a = TRAVEL_MENUUI_MSG;
            return;
        }
        g_bk_byte_a = TRAVEL_MENUUI_NONE;
        return;
    }
    /* Snap the hero onto the reached dot: the per-frame spread lands
     * exactly on its own, but a B-mash on the final tick can cut it
     * short (B advances instantly).  Paint reads the exact spot from
     * the first menu frame on. */
    if (g_travel_camp > 0 && g_travel_camp <= g_travel_mcount) {
        g_travel_hero_px = (uint8_t)((uint8_t)(g_travel_mpos[(uint8_t)(g_travel_camp - 1u)] - 2u) << 3);
    }
    travel_camp_update_banked();
    res = g_bk_byte_a;
    if (res == TRAVEL_CAMPUI_SLEEP) {
        g_bk_byte_a = 0;
        travel_sleep_run_banked();
        res = g_bk_byte_a;
        if (res == TRAVEL_RUNUI_AMBUSH) {
            g_bk_byte_a = TRAVEL_MENUUI_SLEEP_AMBUSH;
            return;
        }
        g_bk_byte_a = TRAVEL_MENUUI_MSG;
        return;
    }
    if (res == TRAVEL_CAMPUI_QTY) {
        g_bk_byte_a = TRAVEL_MENUUI_QTY;
        return;
    }
    if (res == TRAVEL_CAMPUI_BUY) {
        g_bk_byte_a = TRAVEL_MENUUI_BUY;
        return;
    }
    if (res == TRAVEL_CAMPUI_MARCH) {
        g_bk_byte_a = TRAVEL_MENUUI_MARCH;
        return;
    }
    if (res == TRAVEL_CAMPUI_MSG) {
        g_bk_byte_a = TRAVEL_MENUUI_MSG;
        return;
    }
    g_bk_byte_a = TRAVEL_MENUUI_NONE;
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

/* Stage faint outcome + hero HP (in: g_bk_byte_a = RNG byte).  Fixed-bank
 * travel_do_faint still runs card robbery on TRAVEL_FAINT_ROBBED and shows
 * the message. */
void travel_faint_stage_banked(void)
{
    uint8_t r;
    uint8_t hp;
    uint8_t max_hp;
    r = g_bk_byte_a;
    max_hp = g_game.state.party.members[0].max_hp;
    g_travel_noprov = 0;
    g_travel_broken = 0;
    if (r < TRAVEL_FAINT_SAFE_ROLL) {
        g_travel_faint = TRAVEL_FAINT_SAFE;
        hp = max_hp;
    } else if (r < TRAVEL_FAINT_ROBBED_ROLL) {
        g_travel_faint = TRAVEL_FAINT_ROBBED;
        hp = TRAVEL_FAINT_BAD_HP;
    } else if (r < TRAVEL_FAINT_ORIGIN_ROLL) {
        g_travel_faint = TRAVEL_FAINT_ORIGIN;
        hp = TRAVEL_FAINT_BAD_HP;
    } else {
        g_travel_faint = TRAVEL_FAINT_CAPTURE;
        hp = max_hp;
    }
    if (hp > max_hp) hp = max_hp;
    g_game.state.party.members[0].hp = hp;
    g_game.world.player.hp = hp;
}

/* ── Voyage-board preview (bank 17) ─────────────────────────────
 * Stages the previewed method's DAYS into g_travel_total, dynamic
 * PROV NEED into g_travel_left, the 4-day forecast into
 * g_travel_wx_future, and the first-day burn rate (capped like the
 * HUD row) into g_travel_wrate -- all read by the bank-16 board
 * paint.  Idempotent: clones and restores the weather stream +
 * latch, so looks never consume the live stream.
 *
 * NEED is forecast-driven, not a flat estimate: the first (up to) 4
 * days burn their peeked weather's step cost (snow burns two days per
 * step), remaining days burn the route's likeliest (max-weight)
 * weather's step cost.  Rates are gear-aware (same umbrella/fog
 * relief as the burn path), so buying kit visibly lowers NEED.
 * Camp/detour/loot effects stay out by design (the board shows the
 * march baseline; HUNT/REST/STUDY and events move it).  No * / %
 * anywhere (AGENTS.md 52.18). */

/* Effective rations for one day under weather w (mirror of
 * tb_step_rate with the weather parameterized instead of live). */
static int16_t tp_rate_for(uint8_t w)
{
    int16_t rate;
    uint8_t tier;
    int8_t wprov;
    rate = (int16_t)s_route.provisions_per_day;
    if (w == TRAVEL_WEATHER_NONE || w >= TRAVEL_WEATHER_COUNT) {
        return rate;
    }
    wprov = s_route.weather_prov[w];
    if (wprov > 0) {
        if (w == TRAVEL_WEATHER_RAIN &&
            tb_gear_active(TRAVEL_SLOT_UMBRELLA)) {
            tier = tb_gear_tier(TRAVEL_SLOT_UMBRELLA);
            if (tier == TRAVEL_TIER_NONE ||
                GEAR_UMBRELLA_TAXDIV[(uint8_t)(tier - 1)] == 0) {
                wprov = 0;
            } else {
                wprov = (int8_t)(((uint8_t)wprov + 1u) >> 1);
            }
        }
        if (w == TRAVEL_WEATHER_FOG &&
            tb_gear_active(TRAVEL_SLOT_LANTERN)) {
            wprov = 0;
        }
    }
    rate = (int16_t)(rate + (int16_t)wprov);
    if (rate < 0) rate = 0;
    return rate;
}

/* Rations one travel STEP costs under weather w: snow (like the
 * mosquito slowdown) burns two days per step.  Sums, never multiplies. */
static int16_t tp_need_for(uint8_t w)
{
    int16_t rate;
    rate = tp_rate_for(w);
    if (w == TRAVEL_WEATHER_SNOW) {
        rate = (int16_t)(rate + rate);
    }
    return rate;
}

/* Deterministic voyage-board weather seed (bank 17, no shared-RNG
 * draw): mixes origin scene, route, and Convergence day with one
 * xorshift round into g_travel_wxrng.  Reopening the board replays the
 * identical forecast until the hero moves to another area or a day
 * burns, while GO seeds g_travel_rng freshly from rng_next(). */
void travel_board_seed_banked(void)
{
    uint16_t s;
    int16_t day;
    s = (uint16_t)(((uint16_t)g_game.state.scene.scene_id << 8) |
                   (uint16_t)(g_travel_route + 1));
    day = tb_get(VARIABLE_ID_DAY);
    if (day < 0) day = 0;
    s ^= (uint16_t)day;
    s ^= (uint16_t)(s << 7);
    s ^= (uint16_t)(s >> 9);
    s ^= (uint16_t)(s << 8);
    if (!s) s = 0xACE1;
    g_travel_wxrng = s;
}

void travel_plan_preview_banked(void)
{
    uint8_t method;
    uint8_t steps;
    uint8_t days;
    uint8_t i;
    uint8_t k;
    uint8_t mode;
    uint8_t mode_w;
    uint8_t w;
    int16_t need;
    int16_t first;
    uint8_t sv_w;
    uint8_t sv_h;
    uint8_t sv_s;
    uint16_t sv_rng;
    method = g_travel_method;
    if (method >= s_route.method_count) {
        method = 1;
        if (method >= s_route.method_count) method = 0;
        g_travel_method = method;
    }
    /* Constant method indices: variable stride would need * (AGENTS.md
     * 52.18); TRAVEL_METHODS_MAX == 2 is asserted in travel.c. */
    if (method == 0) {
        steps = s_route.methods[0].steps;
    } else {
        steps = s_route.methods[1].steps;
    }
    /* DAYS preview: one marker per step.  Boots shave ticks off
     * each rolled marker, never the marker count, so the previewed
     * trip length is the raw step count (matches the real trip). */
    days = steps;
    /* Four-day forecast from a cloned weather stream (mirrors the
     * journey peek: same stay/decay/latch walk, live state restored). */
    sv_w = g_travel_weather;
    sv_h = g_travel_weather_held;
    sv_s = g_travel_weather_shifts;
    sv_rng = g_travel_wxrng;
    for (i = 0; i < 4; i++) {
        tb_weather_roll();
        g_travel_wx_future[i] = g_travel_weather;
    }
    g_travel_weather = sv_w;
    g_travel_weather_held = sv_h;
    g_travel_weather_shifts = sv_s;
    g_travel_wxrng = sv_rng;
    /* Likeliest weather (max weight, ties to the first; stays NONE on
     * climateless roads where all weights are 0): the burn rate for
     * days past the peeked window. */
    mode = TRAVEL_WEATHER_NONE;
    mode_w = 0;
    for (i = 0; i < TRAVEL_WEATHER_COUNT; i++) {
        w = s_route.weather_weight[i];
        if (w > mode_w) {
            mode_w = w;
            mode = i;
        }
    }
    /* NEED preview: provisions over the indicative authored days
     * (first 4 at the peeked forecast rates, the rest at the modal
     * rate), staged into the board's total/left scratch. */
    need = 0;
    k = (s_route.est_days < 4) ? s_route.est_days : 4;
    for (i = 0; i < k; i++) {
        need = (int16_t)(need + tp_need_for(g_travel_wx_future[i]));
    }
    for (i = k; i < s_route.est_days; i++) {
        need = (int16_t)(need + tp_need_for(mode));
    }
    if (need > 255) need = 255;
    if (need < 0) need = 0;
    g_travel_total = days;
    g_travel_left = (uint8_t)need;
    if (days == 0) {
        g_travel_wrate = 0;
    } else {
        first = tp_rate_for(g_travel_wx_future[0]);
        g_travel_wrate = (uint8_t)(first > 9 ? 9 : first);
    }
    /* Camp dots for the board's strip preview: the same Bresenham
     * placement the journey uses.  from_board skips the weather-stream
     * reseed; GO reseeds the travel stream anyway, so the peek draws
     * here (ruins scheduling) are discarded.  Runs once per board
     * open (mcount persists until the next clear). */
    if (days != 0 && g_travel_mcount == 0) {
        g_bk_byte_a = 1;
        travel_markers_gen_banked();
    }
}

