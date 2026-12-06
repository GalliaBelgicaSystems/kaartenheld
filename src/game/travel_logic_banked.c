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
 * and burns 2 days in SNOW (1 otherwise); step_mode == 0 burns explicit n. */
static void tb_burn_days(uint8_t n, uint8_t step_mode)
{
    uint8_t i;
    int16_t day;
    int16_t prov;
    int16_t rate;
    if (step_mode) {
        tb_weather_roll();
        n = (g_travel_weather == TRAVEL_WEATHER_SNOW || g_travel_slow) ? 2 : 1;
    }
    for (i = 0; i < n; i++) {
        if (!step_mode) {
            tb_weather_roll();
        }
        day = tb_get(VARIABLE_ID_DAY);
        if (day > 0) {
            tb_set(VARIABLE_ID_DAY, (int16_t)(day - 1));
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
    uint8_t lantern;
    uint8_t slow_cut;
    uint8_t ltier;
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
    if (action == TRAVEL_CAMP_REST) {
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
    /* Daylight denomination (docs/new-travel-experiment.md §6):
     * delay/save price micro-steps (dusk sooner or later), never
     * Convergence days.  A shortcut that finishes the leg leaves the
     * dusk/camp decision to the fixed side (MSG + clamped step). */
    if (o->delay > 0) {
        uint8_t room;
        room = (uint8_t)(255 - g_travel_leg_total);
        if ((uint8_t)o->delay > room) {
            g_travel_leg_total = 255;
        } else {
            g_travel_leg_total = (uint8_t)(g_travel_leg_total + (uint8_t)o->delay);
        }
    }
    if (o->save > 0) {
        uint8_t remain;
        remain = (g_travel_leg_step >= g_travel_leg_total)
            ? 0 : (uint8_t)(g_travel_leg_total - g_travel_leg_step);
        if ((uint8_t)o->save >= remain) {
            g_travel_leg_step = g_travel_leg_total;
        } else {
            g_travel_leg_step = (uint8_t)(g_travel_leg_step + (uint8_t)o->save);
        }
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
    g_travel_daylight = 0;
    g_travel_night = 0;
    g_travel_day = 0;
    g_travel_leg_step = 0;
    g_travel_leg_total = 0;
    g_travel_camp = 0;
    g_travel_ambient_event = TRAVEL_EVENT_NONE;
    g_travel_ambient_step = 0xFF;
    g_travel_ambient_seen0 = 0;
    g_travel_ambient_seen1 = 0;
    g_travel_nightask = 0;
    g_travel_study_carry = 0;
    g_travel_mcount = 0;
    g_travel_mdone = 0;
    g_travel_mpending = TRAVEL_EVENT_NONE;
    g_travel_warn = 0;
    g_travel_marching = 0;
    g_travel_march_tick = 0;
    g_travel_slow = 0;
    g_travel_broken = 0;
    for (i = 0; i < TRAVEL_MARKERS_MAX; i++) {
        g_travel_mpos[i] = 0;
        g_travel_mthr[i] = 0;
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

/* ── Micro-step machine (docs/new-travel-experiment.md §2-§4) ──
 * One banked body owns the whole micro-step so the fixed bank stays
 * a thin dispatch switch (fixed bank is near its ceiling, AGENTS.md
 * 52.18).  All reads are WRAM + same-bank ROM (the ambient table
 * lives in this bank); audio goes through the SFX mailbox (52.28);
 * transitions (camp/arrive/stage) return outcome codes for the fixed
 * wrapper, which owns all screen/scene/bank-14 dispatches.  Rolls use
 * the travel stream (deterministic per trip; seeded tests pin pools). */

static uint8_t tb_ambient_ok(uint8_t i);
static void tb_ambient_pin(void);
void travel_daylight_tick_banked(void);

/* Stage the pinned ambient inline (same-bank table read, WRAM writes,
 * mailbox SFX): the fixed side does nothing for this outcome. */
static void tb_ambient_stage(void)
{
    uint8_t idx;
    uint8_t i;
    idx = g_travel_ambient_event;
    g_travel_ambient_event = TRAVEL_EVENT_NONE;
    g_travel_ambient_step = 0xFF;
    if (idx >= g_travel_ambient_count) {
        g_game.render_cache.valid = false;
        return;
    }
    /* A mid-leg victory burn may have changed the weather past the
     * pinned line's gate: skip (not dismiss) rather than stage wrong. */
    if (!tb_ambient_ok(idx)) {
        g_game.render_cache.valid = false;
        return;
    }
    s_event.kind = TRAVEL_EVENT_AMBIENT;
    for (i = 0; i < TRAVEL_TEXT_LEN; i++) {
        s_event.text[i] = g_travel_ambients[idx].text[i];
    }
    s_event.text[TRAVEL_TEXT_LEN] = 0;
    s_event.weather_mask = g_travel_ambients[idx].weather_mask;
    s_event.opt_label[0][0] = 0;
    s_event.opt_label[1][0] = 0;
    s_event.opt_risk[0] = 0;
    s_event.opt_risk[1] = 0;
    if (idx < 8) {
        g_travel_ambient_seen0 = (uint8_t)(g_travel_ambient_seen0 | (uint8_t)(1u << idx));
    } else {
        g_travel_ambient_seen1 = (uint8_t)(g_travel_ambient_seen1 | (uint8_t)(1u << (idx - 8)));
    }
    g_travel_event = TRAVEL_EVENT_AMBIENT_STAGED;
    g_travel_choice = 0;
    g_travel_seen = 1;
    g_travel_msg = TRAVEL_MSG_NONE;
    g_bk_sfx_req = (uint8_t)(SFX_ALERT + 1);
    g_game.render_cache.valid = false;
}

void travel_step_banked(void)
{
    uint8_t pool_count;
    uint8_t freq;
    uint8_t r;
    int16_t prov;
    int16_t gold;
    g_bk_byte_a = TRAVEL_STEP_NONE;
    g_bk_byte_b = 0;
    if (g_travel_left == 0) {
        g_bk_byte_a = TRAVEL_STEP_ARRIVE;
        return;
    }
    if (g_travel_ruins_step != 0 && g_travel_left == 1) {
        g_travel_ruins_step = 0;
        g_bk_byte_a = TRAVEL_STEP_FORCE;
        g_bk_byte_b = TRAVEL_STEP_FORCE_RUINS;
        return;
    }
    /* Daylight tick (auto OR B, identical cost): zero latches night.
     * Same-bank direct call (no trampoline): the target is already in
     * the mapped window, and g_bk_byte_b carries its nightfall flag. */
    travel_daylight_tick_banked();
    if (g_bk_byte_b) {
        g_bk_byte_b = 0;
        g_bk_byte_a = TRAVEL_STEP_NIGHTFALL;
        g_bk_sfx_req = (uint8_t)(SFX_ALERT + 1);
        g_game.render_cache.valid = false;
        return;
    }
    if (g_travel_leg_step < 255) g_travel_leg_step++;
    /* Night: ambush chance only (lit lantern halves it), then dusk. */
    if (g_travel_night) {
        r = tb_roll(0, 255);
        if (r < (tb_gear_active(TRAVEL_SLOT_LANTERN)
                 ? TRAVEL_NIGHT_AMBUSH_LIT : TRAVEL_NIGHT_AMBUSH_CHANCE)) {
            g_bk_byte_a = TRAVEL_STEP_NIGHT_AMBUSH;
            return;
        }
        if (g_travel_leg_step >= g_travel_leg_total) {
            g_bk_byte_a = (g_travel_left <= 1)
                ? TRAVEL_STEP_ARRIVE : TRAVEL_STEP_CAMP;
            return;
        }
        g_game.render_cache.valid = false;
        return;
    }
    /* Pinned ambient beat for this leg (never at night). */
    if (g_travel_ambient_event != TRAVEL_EVENT_NONE &&
        g_travel_leg_step == g_travel_ambient_step) {
        tb_ambient_stage();
        return;
    }
    /* Leg complete by day: camp (or arrive on the final day). */
    if (g_travel_leg_step >= g_travel_leg_total) {
        g_bk_byte_a = (g_travel_left <= 1)
            ? TRAVEL_STEP_ARRIVE : TRAVEL_STEP_CAMP;
        return;
    }
    /* Eagle-dungeon ruins sighting runs on the open road. */
    if (g_travel_ruins_step != 0 && g_travel_left <= g_travel_ruins_step) {
        g_travel_ruins_step = 0;
        g_bk_byte_a = TRAVEL_STEP_FORCE;
        g_bk_byte_b = TRAVEL_STEP_FORCE_RUINS;
        return;
    }
    /* Contextual open-road checks (travel stream, same odds as before):
     * starving ambushes, low-provision merchant, rare pool event. */
    prov = tb_get(VARIABLE_ID_PROVISIONS);
    if (prov <= 0) {
        r = tb_roll(0, 255);
        if (r < TRAVEL_STARVE_AMBUSH_CHANCE) {
            g_bk_byte_a = TRAVEL_STEP_STARVE;
            return;
        }
    }
    if (prov <= TRAVEL_MERCHANT_LOW_PROV) {
        gold = (int16_t)g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
        r = tb_roll(0, 255);
        if (gold >= 6 && r >= (uint8_t)(256u - TRAVEL_MERCHANT_CHANCE)) {
            g_bk_byte_a = TRAVEL_STEP_FORCE;
            g_bk_byte_b = TRAVEL_STEP_FORCE_MERCHANT;
            return;
        }
    }
    if (g_travel_method == 0) {
        pool_count = s_route.methods[0].pool_count;
        freq = s_route.methods[0].frequency;
    } else {
        pool_count = s_route.methods[1].pool_count;
        freq = s_route.methods[1].frequency;
    }
    if (pool_count > 0) {
        r = tb_roll(0, 255);
        if (r < freq) {
            g_bk_byte_a = TRAVEL_STEP_POOL;
            return;
        }
    }
    g_game.render_cache.valid = false;
}

/* Dusk-camp input (bank 17): UP/DOWN (or LEFT/RIGHT off the PROV row)
 * cycles SLEEP/PROV; LEFT/RIGHT on PROV sizes the quantity; START
 * always sleeps; A/B confirms the cursor row.  Qty math mirrors the
 * bank-16 supply ceiling (same-bank duplicate, AGENTS.md 52.11.1). */
static uint8_t tb_camp_qty_max(void)
{
    uint8_t price;
    int16_t gold;
    int16_t rest;
    uint8_t afford;
    uint8_t room;
    uint8_t max;
    int16_t count;
    price = s_route.provisions_price;
    if (price == 0) return 99;
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    rest = gold;
    afford = 0;
    while (rest >= (int16_t)price && afford < 99) {
        rest = (int16_t)(rest - (int16_t)price);
        afford++;
    }
    room = 99;
    count = tb_get(VARIABLE_ID_PROVISIONS);
    if (count >= 0 && count < 99) {
        room = (uint8_t)(99 - count);
    } else if (count >= 99) {
        room = 0;
    }
    max = (afford < room) ? afford : room;
    if (max == 0) max = 1;
    return max;
}

/* Dusk/dawn camp input (bank 17).  Dusk rows are SLEEP/PROV/STUDY
 * (max 2); dawn rows are STUDY/PROV (max 1, no SLEEP row).  A acts on
 * the cursor row; B confirms at dusk but marches at dawn; START
 * sleeps at dusk and marches at dawn.  Qty lives on PROV (1) in both. */
void travel_camp_update_banked(void)
{
    uint8_t edges;
    uint8_t max;
    uint8_t q;
    uint8_t dawn;
    edges = (uint8_t)(g_inp_pad & (uint8_t)~g_inp_prev);
    g_bk_byte_a = TRAVEL_CAMPUI_NONE;
    dawn = (uint8_t)(g_travel_camp == TRAVEL_CAMP_DAWN);
    max = dawn ? 1 : 2;
    if (edges & (uint8_t)((1u << INPUT_UP) | (1u << INPUT_DOWN))) {
        g_travel_choice = (g_travel_choice >= max) ? 0 : (uint8_t)(g_travel_choice + 1);
        g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
        g_game.render_cache.valid = false;
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_LEFT) | (1u << INPUT_RIGHT))) {
        if (g_travel_choice == TRAVEL_CAMP_PROV) {
            max = tb_camp_qty_max();
            q = g_travel_qty;
            if (q < 1) q = 1;
            if (q > 99) q = 99;
            if (edges & (uint8_t)(1u << INPUT_RIGHT)) {
                q = (q >= max) ? max : (uint8_t)(q + 1);
            } else {
                q = (q <= 1) ? 1 : (uint8_t)(q - 1);
            }
            g_travel_qty = q;
            g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
            g_game.render_cache.valid = false;
        } else if (!dawn) {
            g_travel_choice = (g_travel_choice >= 2) ? 0 : (uint8_t)(g_travel_choice + 1);
            g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
            g_game.render_cache.valid = false;
        } else {
            g_travel_choice = (g_travel_choice >= 1) ? 0 : 1;
            g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
            g_game.render_cache.valid = false;
        }
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_START)) {
        if (dawn) {
            g_travel_camp = TRAVEL_CAMP_NONE;
            g_travel_marching = 1;
            g_travel_march_tick = 0;
            g_bk_sfx_req = (uint8_t)(SFX_CONFIRM + 1);
            g_game.render_cache.valid = false;
            g_bk_byte_a = TRAVEL_CAMPUI_MARCH;
        } else {
            g_bk_byte_a = TRAVEL_CAMPUI_SLEEP;
        }
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_A)) {
        if (!dawn && g_travel_choice == TRAVEL_CAMP_SLEEP) {
            g_bk_byte_a = TRAVEL_CAMPUI_SLEEP;
        } else if (g_travel_choice == TRAVEL_CAMP_PROV) {
            g_bk_byte_a = TRAVEL_CAMPUI_BUY;
        } else {
            g_bk_byte_a = TRAVEL_CAMPUI_STUDY;
        }
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_B)) {
        if (dawn) {
            g_travel_camp = TRAVEL_CAMP_NONE;
            g_travel_marching = 1;
            g_travel_march_tick = 0;
            g_bk_sfx_req = (uint8_t)(SFX_CONFIRM + 1);
            g_game.render_cache.valid = false;
            g_bk_byte_a = TRAVEL_CAMPUI_MARCH;
            return;
        }
        if (g_travel_choice == TRAVEL_CAMP_SLEEP) {
            g_bk_byte_a = TRAVEL_CAMPUI_SLEEP;
        } else if (g_travel_choice == TRAVEL_CAMP_PROV) {
            g_bk_byte_a = TRAVEL_CAMPUI_BUY;
        } else {
            g_bk_byte_a = TRAVEL_CAMPUI_STUDY;
        }
        return;
    }
}

/* STUDY MAP (bank 17): scout the leg for a shortcut.  Costs the
 * route's study provisions up front (floored at zero, never a day
 * burn), then rolls saved vs lost with the lantern cushioning lost
 * steps.  At dawn it reshapes today's leg at once; at dusk it latches
 * the carry the next dawn applies.  Reports MSG (result line in
 * g_travel_amount/extra) with the SFX mailbox. */
void travel_camp_study_banked(void)
{
    uint8_t saved;
    uint8_t lost;
    uint8_t net;
    uint8_t extra;
    uint8_t cushion;
    uint8_t lantern;
    uint8_t ltier;
    g_bk_byte_b = TRAVEL_CAMP_RES_MSG;
    tb_add_prov((int8_t)(0 - (int8_t)s_route.study_prov));
    saved = tb_roll(s_route.study_save_min, s_route.study_save_max);
    lost = tb_roll(s_route.study_lost_min, s_route.study_lost_max);
    net = 0;
    extra = 0;
    if (saved >= lost) {
        net = (uint8_t)(saved - lost);
    } else {
        /* Getting lost still happens; a lit lantern cushions the
         * detour (never below zero, never a shortcut). */
        extra = (uint8_t)(lost - saved);
        lantern = tb_gear_active(TRAVEL_SLOT_LANTERN);
        if (lantern) {
            ltier = tb_gear_tier(TRAVEL_SLOT_LANTERN);
            cushion = (ltier == TRAVEL_TIER_NONE)
                ? 2 : GEAR_LANTERN_CUSHION[(uint8_t)(ltier - 1)];
            extra = (extra <= cushion) ? 0 : (uint8_t)(extra - cushion);
        }
    }
    if (net == 0 && extra == 0) {
        g_travel_amount = 0;
        g_travel_extra = 0;
        g_travel_msg = TRAVEL_MSG_STUDIED;
        g_bk_sfx_req = (uint8_t)(SFX_CONFIRM + 1);
        g_game.render_cache.valid = false;
        return;
    }
    if (net > 0) {
        g_travel_amount = net;
        g_travel_extra = 0;
        g_travel_msg = TRAVEL_MSG_STUDIED;
        if (g_travel_camp == TRAVEL_CAMP_DUSK) {
            g_travel_study_carry = (int8_t)(0 - (int8_t)net);
        } else if (g_travel_leg_total > net) {
            g_travel_leg_total = (uint8_t)(g_travel_leg_total - net);
        } else {
            g_travel_leg_total = 1;
        }
    } else {
        g_travel_amount = 0;
        g_travel_extra = extra;
        g_travel_msg = TRAVEL_MSG_LOST;
        if (g_travel_camp == TRAVEL_CAMP_DUSK) {
            g_travel_study_carry = (int8_t)extra;
        } else if ((uint8_t)(255 - g_travel_leg_total) > extra) {
            g_travel_leg_total = (uint8_t)(g_travel_leg_total + extra);
        } else {
            g_travel_leg_total = 255;
        }
    }
    g_bk_sfx_req = (uint8_t)(SFX_CONFIRM + 1);
    g_game.render_cache.valid = false;
}

/* Stage faint outcome + hero HP (in: g_bk_byte_a = RNG byte).  Fixed-bank
 * travel_do_faint still runs card robbery on TRAVEL_FAINT_ROBBED and shows
 * the message. */

/* ── Day/night leg bodies (docs/new-travel-experiment.md §3-§5) ───
 * One dawn per trip day: weather roll, daylight budget (8, snow 4),
 * leg counters reset, night cleared, study carry applied, ambient
 * pinned from this bank's table.  Micro-steps
 * burn daylight (auto OR B, identical); 0 latches night + slow.
 * Camp SLEEP burns the day (snow double), heals (safe full, rough
 * half rounded down), wears kit, and dawns the next leg or arrives.
 * All self-contained (AGENTS.md 52.11.1/52.11.3): WRAM + same-bank
 * consts only, no fixed calls, no di/ei, no * / %. */

/* Boots leg shave: no boots 6, cloth 5, rubber 4, leather 3.
 * Legacy tier-0 bits shave like cloth; 0%-worn shaves nothing. */
static uint8_t tb_leg_total(void)
{
    uint8_t tier;
    if (!tb_gear_active(TRAVEL_SLOT_BOOTS)) return TRAVEL_LEG_LEN;
    tier = tb_gear_tier(TRAVEL_SLOT_BOOTS);
    if (tier == TRAVEL_TIER_NONE) return (uint8_t)(TRAVEL_LEG_LEN - 1);
    if (tier >= 3) return (uint8_t)(TRAVEL_LEG_LEN - 3);
    if (tier == 2) return (uint8_t)(TRAVEL_LEG_LEN - 2);
    return (uint8_t)(TRAVEL_LEG_LEN - 1);
}

/* Admissible this leg: weather mask matches today's condition and
 * the road act is in the line's act set.  Table order is stable, so
 * the WRAM seen bits map 1:1 to table indices (without replacement;
 * all-shown resets). */
static uint8_t tb_ambient_ok(uint8_t i)
{
    uint8_t mask;
    uint16_t acts;
    uint16_t abit;
    uint8_t wbit;
    uint8_t act;
    if (i >= g_travel_ambient_count) return 0;
    mask = g_travel_ambients[i].weather_mask;
    if (mask == 0xFF) {
        /* Any weather (climateless NONE included). */
    } else {
        if (g_travel_weather == TRAVEL_WEATHER_NONE ||
            g_travel_weather >= TRAVEL_WEATHER_COUNT) {
            return 0;
        }
        wbit = (uint8_t)(1u << g_travel_weather);
        if ((uint8_t)(mask & wbit) == 0) return 0;
    }
    act = s_route.act;
    if (act < 1 || act > 9) return 0;
    abit = (uint16_t)(1u << (act - 1));
    acts = g_travel_ambients[i].act_mask;
    if ((uint16_t)(acts & abit) == 0) return 0;
    return 1;
}

/* Pin this leg's ambient: first unshown admissible table entry at or
 * after a travel-stream roll. */
static void tb_ambient_pin(void)
{
    uint8_t i;
    uint8_t n;
    uint8_t r;
    uint8_t seen;
    uint8_t adm;
    g_travel_ambient_event = TRAVEL_EVENT_NONE;
    g_travel_ambient_step = 0xFF;
    n = g_travel_ambient_count;
    if (n == 0 || n > 16) return;
    if (g_travel_leg_total < 3) return;
    adm = 0;
    for (i = 0; i < n; i++) {
        if (tb_ambient_ok(i)) adm++;
    }
    if (adm == 0) return;
    seen = 0;
    for (i = 0; i < n; i++) {
        if (!tb_ambient_ok(i)) continue;
        if (i < 8) {
            if (g_travel_ambient_seen0 & (uint8_t)(1u << i)) seen++;
        } else {
            if (g_travel_ambient_seen1 & (uint8_t)(1u << (i - 8))) seen++;
        }
    }
    if (seen >= adm) {
        g_travel_ambient_seen0 = 0;
        g_travel_ambient_seen1 = 0;
    }
    r = tb_roll(0, (uint8_t)(n - 1));
    for (i = 0; i < n; i++) {
        uint8_t idx;
        uint8_t bit;
        idx = (uint8_t)((r + i) & 0xFF);
        while (idx >= n) idx = (uint8_t)(idx - n);
        if (!tb_ambient_ok(idx)) continue;
        if (idx < 8) {
            bit = (uint8_t)(1u << idx);
            if (g_travel_ambient_seen0 & bit) continue;
        } else {
            bit = (uint8_t)(1u << (idx - 8));
            if (g_travel_ambient_seen1 & bit) continue;
        }
        g_travel_ambient_event = idx;
        break;
    }
    if (g_travel_ambient_event == TRAVEL_EVENT_NONE) return;
    g_travel_ambient_step = tb_roll(1, (uint8_t)(g_travel_leg_total - 1));
}

/* Dawn: next trip day, weather roll, daylight budget, leg reset,
 * night cleared, ambient pinned. Day counter starts at 1. */
void travel_dawn_banked(void)
{
    if (g_travel_day < 255) g_travel_day++;
    tb_weather_roll();
    /* Record the rolled day in the history ring (day-indexed, so the
     * board's peeked sequence stays comparable across sleeps). */
    g_travel_wx_hist[(uint8_t)((uint8_t)(g_travel_day - 1) & 3)] =
        g_travel_weather;
    if (g_travel_weather == TRAVEL_WEATHER_SNOW) {
        g_travel_daylight = TRAVEL_DAYLIGHT_SNOW;
    } else {
        g_travel_daylight = TRAVEL_DAYLIGHT;
    }
    g_travel_night = 0;
    g_travel_slow = 0;
    g_travel_leg_step = 0;
    g_travel_leg_total = tb_leg_total();
    if (g_travel_leg_total == 0) g_travel_leg_total = 1;
    /* A dusk study scouts tomorrow: apply the carry, then clear it. */
    if (g_travel_study_carry != 0) {
        int16_t total;
        total = (int16_t)((int16_t)g_travel_leg_total + (int16_t)g_travel_study_carry);
        if (total < 1) total = 1;
        if (total > 250) total = 250;
        g_travel_leg_total = (uint8_t)total;
        g_travel_study_carry = 0;
    }
    g_travel_camp = TRAVEL_CAMP_DAWN;
    g_travel_choice = 0;
    g_travel_marching = 0;
    g_travel_march_tick = 0;
    /* White dots are pure progress marks now (no menu stops): consume
     * them silently as trip days complete. */
    while (g_travel_mdone < g_travel_mcount &&
           g_travel_mthr[g_travel_mdone] <= (uint8_t)(g_travel_day - 1)) {
        g_travel_mdone++;
    }
    g_travel_mpending = TRAVEL_EVENT_NONE;
    tb_ambient_pin();
}

/* One micro-step of daylight (auto OR B, identical cost).  Zero
 * latches night + slow and reports it behind g_bk_byte_b = 1 (the
 * step body arms the NIGHTFALL choice); otherwise 0. */
void travel_daylight_tick_banked(void)
{
    g_bk_byte_b = 0;
    if (g_travel_night) return;
    if (g_travel_daylight > 0) {
        g_travel_daylight--;
    }
    if (g_travel_daylight == 0) {
        g_travel_night = 1;
        g_travel_slow = 1;
        g_bk_byte_b = 1;
    }
}

/* Burn one camp day without rolling weather (dawn owns the roll):
 * provisions at today's rate (snow double days), Convergence clock,
 * starvation tally, kit wear.  Rough (night) heals half rounded
 * down, safe heals full.  Out: g_bk_byte_b 0 = dawned next leg,
 * 1 = trip done (fixed arrives), 2 = night ambush (fixed stages). */
void travel_camp_sleep_banked(void)
{
    uint8_t rough;
    uint8_t lit;
    uint8_t roll;
    uint8_t days;
    uint8_t i;
    int16_t day;
    int16_t prov;
    int16_t rate;
    uint8_t hp;
    uint8_t max_hp;
    g_bk_byte_b = 0;
    rough = g_travel_night;
    /* Unlit rough camps roll the night ambush BEFORE the burn (same
     * 1/5 as the retired unlit rests; lit camps never do).  Snapshot
     * the lantern before the burn spends its last durability. */
    lit = tb_gear_active(TRAVEL_SLOT_LANTERN);
    roll = tb_roll(1, 100);
    if (rough && !lit && roll <= TRAVEL_CAMP_AMBUSH_CHANCE) {
        g_bk_byte_b = 2;
        return;
    }
    days = (g_travel_weather == TRAVEL_WEATHER_SNOW) ? 2 : 1;
    for (i = 0; i < days; i++) {
        day = tb_get(VARIABLE_ID_DAY);
        if (day > 0) {
            tb_set(VARIABLE_ID_DAY, (int16_t)(day - 1));
        }
        prov = tb_get(VARIABLE_ID_PROVISIONS);
        rate = tb_step_rate();
        if (prov > rate) {
            tb_set(VARIABLE_ID_PROVISIONS, (int16_t)(prov - rate));
        } else if (prov > 0) {
            tb_set(VARIABLE_ID_PROVISIONS, 0);
        }
        tb_starve((uint8_t)(prov <= 0 && rate > 0));
        tb_wear_step();
    }
    day = tb_get(VARIABLE_ID_DAY);
    if (day == 0 && tb_get(VARIABLE_ID_LORD_POWER) == 0) {
        tb_set(VARIABLE_ID_LORD_POWER, 1);
    }
    hp = g_game.state.party.members[0].hp;
    max_hp = g_game.state.party.members[0].max_hp;
    if (rough) {
        uint8_t half;
        half = (uint8_t)(max_hp >> 1);
        hp = (uint8_t)(hp + half);
        if (hp > max_hp) hp = max_hp;
    } else {
        hp = max_hp;
    }
    g_game.state.party.members[0].hp = hp;
    g_game.world.player.hp = hp;
    /* Faint beats arrival, even on the final night: the fixed side
     * used to check this after the body returned. */
    {
        uint8_t every;
        every = s_route.starve_prov_every;
        if (every == 0) every = 2;
        if (g_travel_noprov >= every || hp == 0) {
            g_bk_byte_b = TRAVEL_CAMP_RES_FAINT;
            return;
        }
    }
    if (g_travel_left > 0) {
        g_travel_left--;
    }
    g_travel_amount = 0;
    g_travel_extra = 0;
    if (g_travel_left == 0) {
        g_bk_byte_b = 1;
        return;
    }
    travel_dawn_banked();
}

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
    /* Trip length is days (boots shave leg micro-steps at dawn, not
     * the trip, docs/new-travel-experiment.md §3). */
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
    need = 0;
    k = (days < 4) ? days : 4;
    for (i = 0; i < k; i++) {
        need = (int16_t)(need + tp_need_for(g_travel_wx_future[i]));
    }
    for (i = k; i < days; i++) {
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
}

