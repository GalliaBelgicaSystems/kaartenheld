#pragma bank 17

#include "game.h"
#include "game_ids.h"
#include "banked.h"
#include "travel.h"
#include "ui.h"
#include "gear_logic_generated.h"
#include "gear_shop_generated.h"

/* ── Travel simulation & camp logic (travel-demo ROM only, bank 17) ─
 * Keeps pure WRAM travel math out of the fixed bank (AGENTS.md 52.18):
 * day/ration burn, starvation, ambient weather, morning/camp/night
 * actions, choice outcome resolution, road-marker generation and
 * stride interpolation, state clear, and menu cursor cycling.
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
             * rather than FIXes. */
            int16_t gear = tb_get(VARIABLE_ID_TRAVEL_GEAR);
            tier = 0;
            if (slot == TRAVEL_SLOT_LANTERN) {
                tb_set(VARIABLE_ID_TRAVEL_GEAR, (int16_t)(gear & (int16_t)~TRAVEL_GEAR_LANTERN));
                g_travel_broken = (uint8_t)(g_travel_broken | TRAVEL_BROKEN_LANTERN);
            } else if (slot == TRAVEL_SLOT_BOOTS) {
                tb_set(VARIABLE_ID_TRAVEL_GEAR, (int16_t)(gear & (int16_t)~TRAVEL_GEAR_BOOTS));
                g_travel_broken = (uint8_t)(g_travel_broken | TRAVEL_BROKEN_BOOTS);
            } else {
                tb_set(VARIABLE_ID_TRAVEL_GEAR, (int16_t)(gear & (int16_t)~TRAVEL_GEAR_UMBRELLA));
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

/* Inline xorshift step on a 16-bit stream (nonzero seeds never hit 0). */
static void tb_xorshift(uint16_t *s)
{
    uint16_t v = *s;
    v ^= (uint16_t)(v << 7);
    v ^= (uint16_t)(v >> 9);
    v ^= (uint16_t)(v << 8);
    *s = v;
}

static void tb_rng_step(void)
{
    tb_xorshift(&g_travel_rng);
}

/* Uniform range roll without % or /: masked rejection-sample under span.
 * span == 0 means a full 256-value range (lo == 0, hi == 255). */
static uint8_t tb_roll_stream(uint16_t *s, uint8_t lo, uint8_t hi)
{
    uint8_t span;
    uint8_t mask;
    uint8_t r;
    if (hi <= lo) return lo;
    span = (uint8_t)(hi - lo + 1);
    if (span == 0) {
        tb_xorshift(s);
        r = (uint8_t)(*s);
        return (uint8_t)(lo + r);
    }
    mask = 1;
    while (mask < (uint8_t)(span - 1)) {
        mask = (uint8_t)((mask << 1) | 1);
    }
    do {
        tb_xorshift(s);
        r = (uint8_t)((uint8_t)(*s) & mask);
    } while (r >= span);
    return (uint8_t)(lo + r);
}

static uint8_t tb_roll(uint8_t lo, uint8_t hi)
{
    return tb_roll_stream(&g_travel_rng, lo, hi);
}

/* Tick delay (event detour), defined beside the sleep/dawn bodies. */
static void tb_add_ticks(uint8_t delay);

/* Effective rations for one day under weather w.  Umbrella tiers round
 * their weather's positive tax down (wooden ceil-halves it, so it
 * still pays the shipped +1 tax in full; cloth+ erase it); lantern
 * tiers erase fog's.  Single source of truth for the burn path, the
 * HUD rate row, and the voyage-board preview.  No * / % (52.11.3). */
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
            /* Ceil-half the tax (never below 1 while any tax remains):
             * on the shipped +1 rain tax wooden pays in full, which is
             * why cloth is worth the upgrade.  Legacy tier-0 bits
             * erase like cloth. */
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

static int16_t tb_step_rate(void)
{
    return tp_rate_for(g_travel_weather);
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

/* ── Dedicated weather RNG stream ───────────────────────────────
 * Weather rolls (stay/decay/latch + weighted picks) run on their own
 * xorshift stream, seeded once per journey from the travel stream.
 * Camp actions, event picks and surprise rolls keep consuming the
 * travel stream, so forecasting (peek) and player actions can never
 * reshuffle the weather -- the peeked strip stays exact. */
static uint8_t tb_wx_roll(uint8_t lo, uint8_t hi)
{
    return tb_roll_stream(&g_travel_wxrng, lo, hi);
}

/* Weighted index pick over uint8_t weights, skipping `except`
 * (0xFF skips nothing).  Returns 0xFF when all eligible weights are zero. */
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

static uint8_t tb_wx_pick_weighted(const uint8_t *weights, uint8_t count)
{
    return tb_wx_pick_weighted_except(weights, count, 0xFF);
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

/* Burn `n` travel days at today's rate (tallies g_travel_trip_days,
 * rations, starvation streak, and gear wear; dawn owns the single
 * daily weather roll so victories and detours never shift weather
 * mid-day). */
static void tb_burn_days(uint8_t n)
{
    uint8_t i;
    int16_t prov;
    int16_t rate;
    if (n > 0) {
        if (g_travel_trip_days <= (uint8_t)(255 - n)) {
            g_travel_trip_days = (uint8_t)(g_travel_trip_days + n);
        } else {
            g_travel_trip_days = 255;
        }
    }
    for (i = 0; i < n; i++) {
        prov = tb_get(VARIABLE_ID_PROVISIONS);
        rate = tb_step_rate();
        if (prov > rate) {
            tb_set(VARIABLE_ID_PROVISIONS, (int16_t)(prov - rate));
        } else if (prov > 0) {
            tb_set(VARIABLE_ID_PROVISIONS, 0);
        }
        /* Only days that begin at zero provisions count as starving:
         * eating the last ration exactly (or part of the day's need)
         * is not going hungry. */
        tb_starve((uint8_t)(prov <= 0 && rate > 0));
        tb_wear_step();
    }
}

void travel_burn_banked(void)
{
    tb_burn_days(g_bk_byte_a);
}

static uint8_t tb_day_burn_count(void)
{
    return (g_travel_weather == TRAVEL_WEATHER_SNOW) ? 2u : 1u;
}

static uint8_t tb_should_faint(void)
{
    uint8_t every;
    every = s_route.starve_prov_every;
    if (every == 0) every = 2u;
    return (uint8_t)(g_travel_noprov >= every ||
                     g_game.state.party.members[0].hp == 0);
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

/* Resolve the staged choice event (bank 17).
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
        tb_burn_days((uint8_t)o->days);
        if (tb_should_faint()) {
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

/* Clone the weather stream + latch, roll TRAVEL_WX_FORECAST_MAX days
 * ahead into g_travel_wx_future[], then restore the live state so
 * looks never consume the live stream. */
static void tb_wx_peek(void)
{
    uint8_t sv_w;
    uint8_t sv_h;
    uint8_t sv_s;
    uint16_t sv_rng;
    uint8_t i;
    sv_w = g_travel_weather;
    sv_h = g_travel_weather_held;
    sv_s = g_travel_weather_shifts;
    sv_rng = g_travel_wxrng;
    for (i = 0; i < TRAVEL_WX_FORECAST_MAX; i++) {
        tb_weather_roll();
        g_travel_wx_future[i] = g_travel_weather;
    }
    g_travel_weather = sv_w;
    g_travel_weather_held = sv_h;
    g_travel_weather_shifts = sv_s;
    g_travel_wxrng = sv_rng;
}

/* Forecast peek (WRAM history + future, rows 16-17): populates
 * g_travel_wx_future and bakes the effective ration rate for the HUD
 * row from the same helper as the burn path. */
void travel_wx_peek_banked(void)
{
    int16_t rate;
    tb_wx_peek();
    rate = tb_step_rate();
    g_travel_wrate = (uint8_t)(rate > 9 ? 9 : rate);
}

/* ── Journey hero stride + OAM placement (frame-interpolated, bank 17)
 * Runs once per frame from travel_screen_render() before paint.
 * Each burned tick measures its pixel share (ceil of remaining px over
 * remaining ticks, pure add/subtract); the share walks one pixel per
 * frame across the tick's 16 frames and updates shadow_OAM directly
 * every frame (even on render-cache hit frames!). */
static uint8_t s_hero_last; /* marker countdown at the last stride */
static uint8_t s_hero_step; /* this tick's pixel share */
static uint8_t s_hero_acc;  /* frame-fraction accumulator (px per 16) */

/* Compute vertical pixel offset (0..40) for the right-edge time-of-day
 * arrow beside the 6-tile track (rows 9-14, y=72..119): OAM y = 88 + px
 * puts the arrow at screen y=73..78 at dawn (just below the sun) and
 * y=113..118 at nightfall (just above the moon).  Smoothly interpolated
 * across TRAVEL_MARCH_FRAMES (16) while marching; pure shifts/adds. */
static uint8_t tb_clock_arrow_px(uint8_t marching)
{
    uint8_t dt;
    uint8_t t;
    uint8_t mt;
    uint16_t u;
    uint8_t px;
    dt = (g_travel_weather == TRAVEL_WEATHER_SNOW)
         ? TRAVEL_SNOW_DAY_TICKS : TRAVEL_DAY_TICKS;
    t = g_travel_tick;
    if (t >= dt) {
        return 40u;
    }
    mt = marching ? g_travel_march_tick : 0u;
    if (dt == TRAVEL_SNOW_DAY_TICKS) {
        u = (uint16_t)(((uint16_t)t << 5) + ((uint16_t)mt << 1));
    } else {
        u = (uint16_t)(((uint16_t)t << 4) + (uint16_t)mt);
    }
    /* (u * 40) / 256 == (u * 5) >> 5, zero multiply/divide. */
    px = (uint8_t)((uint16_t)(u + (uint16_t)(u << 2)) >> 5);
    if (px > 40u) px = 40u;
    return px;
}

void travel_hero_step_banked(void)
{
    uint8_t target;
    uint8_t marching;
    uint8_t show_clock;
    if (g_travel_phase <= TRAVEL_PHASE_SHOP) {
        shadow_OAM[PLAYER_SPRITE_NUM].x = 0;
        shadow_OAM[PLAYER_SPRITE_NUM].y = 0;
        shadow_OAM[TRAVEL_CLOCK_SPRITE_NUM].x = 0;
        shadow_OAM[TRAVEL_CLOCK_SPRITE_NUM].y = 0;
        return;
    }
    marching = (uint8_t)((g_travel_phase == TRAVEL_PHASE_MARCHING ||
                          g_travel_phase == TRAVEL_PHASE_NIGHT_PRESS) &&
                         g_travel_event == TRAVEL_EVENT_NONE &&
                         g_travel_msg == TRAVEL_MSG_NONE);
    if (g_travel_left == 0) {
        g_travel_hero_px = 120u;
    } else if (g_travel_phase == TRAVEL_PHASE_CAMP &&
               g_travel_camp > 0 && g_travel_camp <= g_travel_mcount) {
        /* Snap onto the reached camp dot immediately (on CAMPED popup
         * as well as the camp menu): a B-mash or shortcut can skip
         * spread frames. */
        g_travel_hero_px =
            (uint8_t)((uint8_t)(g_travel_mpos[(uint8_t)(g_travel_camp - 1u)] - 2u) << 3);
    } else if (marching) {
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
    shadow_OAM[PLAYER_SPRITE_NUM].prop = 0;
    shadow_OAM[PLAYER_SPRITE_NUM].x = (uint8_t)(24u + g_travel_hero_px);
    shadow_OAM[PLAYER_SPRITE_NUM].y = (uint8_t)(4u * 8u + 16u);
    if (marching) {
        shadow_OAM[PLAYER_SPRITE_NUM].tile =
            (uint8_t)(HERO_DESOLATE_SPRITE_TILE_ID + ((g_travel_march_tick >> 2) & 1u));
    } else {
        shadow_OAM[PLAYER_SPRITE_NUM].tile = HERO_IDLE_SPRITE_TILE_ID;
    }
    show_clock = (uint8_t)(g_travel_total > 0 &&
                           g_travel_event == TRAVEL_EVENT_NONE &&
                           g_travel_msg == TRAVEL_MSG_NONE);
    if (show_clock) {
        shadow_OAM[TRAVEL_CLOCK_SPRITE_NUM].tile = UI_TILE_TRAVEL_ARROW_OBJ;
        shadow_OAM[TRAVEL_CLOCK_SPRITE_NUM].prop = g_is_cgb ? TRAVEL_CLOCK_OBJ_PAL : 0u;
        shadow_OAM[TRAVEL_CLOCK_SPRITE_NUM].x = 156u;
        shadow_OAM[TRAVEL_CLOCK_SPRITE_NUM].y = (uint8_t)(88u + tb_clock_arrow_px(marching));
    } else {
        shadow_OAM[TRAVEL_CLOCK_SPRITE_NUM].x = 0;
        shadow_OAM[TRAVEL_CLOCK_SPRITE_NUM].y = 0;
    }
}

/* Journey state reset. */
void travel_clear_state_banked(void)
{
    uint8_t i;
    g_travel_phase = TRAVEL_PHASE_BOARD;
    g_travel_total = 0;
    g_travel_left = 0;
    g_travel_event = TRAVEL_EVENT_NONE;
    g_travel_msg = TRAVEL_MSG_NONE;
    g_travel_choice = 0;
    g_travel_qty = 1;
    g_travel_shop_msg = TRAVEL_SHOP_MSG_NONE;
    g_travel_wrate = 0;
    g_travel_faint = TRAVEL_FAINT_NONE;
    g_travel_in_ruins = TRAVEL_DETOUR_NONE;
    g_travel_ruins_step = 0;
    g_travel_amount = 0;
    g_travel_noprov = 0;
    g_travel_failed = 0;
    g_travel_weather = TRAVEL_WEATHER_NONE;
    g_travel_weather_held = 0;
    g_travel_weather_shifts = 0;
    g_travel_wxrng = 0;
    g_travel_mcount = 0;
    g_travel_warn = 0;
    g_travel_march_tick = 0;
    g_travel_broken = 0;
    g_travel_tick = 0;
    g_travel_mdist = 0;
    g_travel_day = 0;
    g_travel_trip_days = 0;
    g_travel_sleep_pending = 0;
    g_travel_merchant = 0;
    g_travel_camp = 0;
    g_travel_study_bank = 0;
    g_travel_hero_px = 0;
    s_hero_last = 0xFF;
    s_hero_step = 0;
    s_hero_acc = 0;
    for (i = 0; i < TRAVEL_DOT_MAX; i++) {
        g_travel_mpos[i] = 0;
    }
    for (i = 0; i < 4; i++) {
        g_travel_wx_hist[i] = TRAVEL_WEATHER_NONE;
    }
    for (i = 0; i < TRAVEL_WX_FORECAST_MAX; i++) {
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

/* Day ticks under current weather (snow days are half-length). */
static uint8_t tb_camp_dayticks(void)
{
    if (g_travel_weather == TRAVEL_WEATHER_SNOW) {
        return TRAVEL_SNOW_DAY_TICKS;
    }
    return TRAVEL_DAY_TICKS;
}

/* True while tick + cost still fits before nightfall (wrap-safe). */
static uint8_t tb_camp_fits(uint8_t cost)
{
    uint8_t dt;
    dt = tb_camp_dayticks();
    return (uint8_t)(g_travel_tick <= dt &&
                     (uint8_t)(dt - g_travel_tick) >= cost);
}

/* Roll the next marker leg: random range, boots shave, floor, then
 * consume any banked camp-study shortcut (floored at zero).  Resets
 * stride interpolation so a 1-tick shortcut leg still interpolates. */
static void tb_roll_next_leg(void)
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
    if (g_travel_study_bank != 0) {
        if (g_travel_study_bank >= roll) {
            roll = 0;
        } else {
            roll = (uint8_t)(roll - g_travel_study_bank);
        }
        g_travel_study_bank = 0;
    }
    g_travel_mdist = roll;
    s_hero_last = 0xFF;
    s_hero_step = 0;
    s_hero_acc = 0;
}

/* Dawn: roll the forecasted day (one weather-stream draw per day, so
 * the board preview stays exact), reset the clock, count the day,
 * record it for the forecast strip, and roll the next marker if the
 * previous one was reached (mdist == 0); after a rough sleep the
 * remaining ticks carry over.
 * In: g_bk_byte_a = march-through (1 starts marching at once, as on
 * journey start; 0 opens the morning menu). */
void travel_dawn_banked(void)
{
    uint8_t march;
    march = g_bk_byte_a;
    tb_weather_roll();
    g_travel_tick = 0;
    if (g_travel_day < 255) g_travel_day++;
    g_travel_wx_hist[(uint8_t)((g_travel_day - 1) & 3)] = g_travel_weather;
    if (g_travel_mdist == 0) {
        tb_roll_next_leg();
    }
    g_travel_choice = 0;
    g_travel_phase = march ? TRAVEL_PHASE_MARCHING : TRAVEL_PHASE_MORNING;
    g_travel_march_tick = 0;
    /* Dawn always repaints: new weather, new clock, new menu. */
    g_game.render_cache.valid = false;
}

/* Finish a quiet (or empty-pool ambush) sleep: heal (full if safe,
 * half of missing if rough), burn today's day(s), check faint, and
 * dawn into the morning menu.  Out: g_bk_byte_a MENUUI_*, g_bk_byte_c sfx. */
static void tb_sleep_complete(uint8_t rough)
{
    uint8_t old_hp;
    uint8_t max_hp;
    old_hp = g_game.state.party.members[0].hp;
    max_hp = g_game.state.party.members[0].max_hp;
    if (rough) {
        tb_apply_hp((int8_t)((uint8_t)(max_hp - old_hp) >> 1), 0);
    } else {
        g_game.state.party.members[0].hp = max_hp;
        g_game.world.player.hp = max_hp;
    }
    g_travel_amount = (uint8_t)(g_game.state.party.members[0].hp - old_hp);
    tb_burn_days(tb_day_burn_count());
    if (tb_should_faint()) {
        g_bk_byte_a = TRAVEL_MENUUI_FAINT;
        return;
    }
    g_bk_byte_a = 0;
    travel_dawn_banked();
    g_travel_msg = TRAVEL_MSG_WAKE;
    g_bk_byte_a = TRAVEL_MENUUI_MSG;
    g_bk_byte_c = SFX_CONFIRM;
}

void travel_sleep_complete_banked(void)
{
    tb_sleep_complete(g_bk_byte_a);
}

/* Sleep runner (bank 17): rolls the 1/5 unlit night ambush when rough
 * (unless a lit non-blown-out lantern hides the camp); on ambush
 * latches g_travel_sleep_pending and returns SLEEP_AMBUSH, otherwise
 * completes the sleep and dawns.  Out: g_bk_byte_a MENUUI_*, g_bk_byte_c sfx. */
static void tb_sleep_run(uint8_t rough)
{
    uint8_t lantern;
    uint8_t ltier;
    uint8_t roll;
    g_bk_byte_c = SFX_CONFIRM;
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
            g_travel_sleep_pending = 1;
            g_bk_byte_a = TRAVEL_MENUUI_SLEEP_AMBUSH;
            return;
        }
    }
    tb_sleep_complete(rough);
}

/* Resolve the night after winning a rough-sleep ambush (victory already
 * burned s_event.victory_days; top up if snow requires 2 days, check
 * faint, then dawn directly into the morning menu). */
void travel_sleep_after_ambush_banked(void)
{
    uint8_t want;
    want = tb_day_burn_count();
    if (want > s_event.victory_days) {
        tb_burn_days((uint8_t)(want - s_event.victory_days));
    }
    if (tb_should_faint()) {
        g_bk_byte_a = TRAVEL_MENUUI_FAINT;
        return;
    }
    g_bk_byte_a = 0;
    travel_dawn_banked();
    g_bk_byte_a = TRAVEL_MENUUI_NONE;
}

/* Press-on wrap (bank 17): the hero marched the whole clock round
 * (ticks 17-23 pressing on).  The night costs a full day (2 in snow)
 * with no rest; faint skips dawn so a starving stream stays deterministic.
 * Out: g_bk_byte_a MENUUI_FAINT or MENUUI_MSG (WAKE staged). */
void travel_wrap_dawn_banked(void)
{
    g_travel_phase = TRAVEL_PHASE_MORNING;
    tb_burn_days(tb_day_burn_count());
    if (tb_should_faint()) {
        g_bk_byte_a = TRAVEL_MENUUI_FAINT;
        return;
    }
    g_bk_byte_a = 0;
    travel_dawn_banked();
    g_travel_msg = TRAVEL_MSG_WAKE;
    g_bk_byte_a = TRAVEL_MENUUI_MSG;
}

/* Shared hunt forage (morning & camp): rolls jackpot or base yield
 * with weather + umbrella/lantern + hungry shifts, adds yield, and
 * deducts the 1-provision effort cost.  Returns found yield. */
static uint8_t tb_hunt_forage(uint8_t hungry)
{
    int16_t chance;
    uint8_t found;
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
    return found;
}

/* Morning HUNT: spend HUNT ticks, advance toward the marker, forage.
 * Ticks past the day portion fizzle into a rough sleep. */
static void tb_morning_hunt(void)
{
    uint8_t hungry;
    uint8_t ambush_cut;
    uint8_t hurt_cut;
    uint8_t roll;
    uint8_t found;
    g_bk_byte_c = SFX_CONFIRM;
    tb_add_ticks(TRAVEL_MORNING_HUNT_TICKS);
    if (g_travel_tick > tb_camp_dayticks()) {
        tb_sleep_run(1);
        return;
    }
    hungry = (uint8_t)(tb_get(VARIABLE_ID_PROVISIONS) <= 0);
    ambush_cut = hungry ? 14 : 10;
    hurt_cut = hungry ? 40 : 25;
    roll = tb_roll(1, 100);
    if (roll <= ambush_cut) {
        g_bk_byte_a = TRAVEL_MENUUI_AMBUSH;
        return;
    }
    if (roll <= hurt_cut) {
        tb_apply_hp(0, 2);
        if (g_game.state.party.members[0].hp == 0) {
            g_bk_byte_a = TRAVEL_MENUUI_FAINT;
            return;
        }
        g_travel_amount = 2;
        g_travel_msg = TRAVEL_MSG_HUNT_HURT;
        g_bk_byte_c = SFX_BACK;
        g_bk_byte_a = TRAVEL_MENUUI_MSG;
        return;
    }
    found = tb_hunt_forage(hungry);
    if (g_travel_mdist > TRAVEL_MORNING_HUNT_PROGRESS) {
        g_travel_mdist =
            (uint8_t)(g_travel_mdist - TRAVEL_MORNING_HUNT_PROGRESS);
    } else {
        g_travel_mdist = 0;
    }
    g_travel_amount = found;
    g_travel_msg = TRAVEL_MSG_HUNTED;
    g_bk_byte_c = SFX_CASH;
    g_bk_byte_a = TRAVEL_MENUUI_MSG;
}

/* Morning STUDY: spend STUDY ticks, roll shortcut off remaining marker
 * ticks.  Ticks past the day portion fizzle into a rough sleep. */
static void tb_morning_study(void)
{
    uint8_t saved;
    g_bk_byte_c = SFX_CONFIRM;
    tb_add_ticks(TRAVEL_MORNING_STUDY_TICKS);
    if (g_travel_tick > tb_camp_dayticks()) {
        tb_sleep_run(1);
        return;
    }
    saved = tb_roll(s_route.study_save_min, s_route.study_save_max);
    if (saved >= g_travel_mdist) {
        g_travel_mdist = 0;
    } else {
        g_travel_mdist = (uint8_t)(g_travel_mdist - saved);
    }
    g_travel_amount = saved;
    g_travel_msg = TRAVEL_MSG_STUDIED;
    g_bk_byte_a = TRAVEL_MENUUI_MSG;
}

/* Morning RAID: no tick cost -- suspend the journey into the
 * route's same-biome arena (the fixed tail performs the entry).
 * The raid costs exactly one day, burned on exit (after the 80%
 * gate).  An already-past-daylight menu still fizzles into a rough
 * sleep, like the other actions. */
static void tb_morning_raid(void)
{
    if (g_travel_tick > tb_camp_dayticks()) {
        tb_sleep_run(1);
        return;
    }
    /* Stage the ruins-like suspend here (banked WRAM writes, no fixed
     * cost): the fixed tail only performs the window-switching calls
     * (scene_load + music + screen_change).  The entry blip goes
     * through the same-frame SFX mailbox (52.28), not a fixed call. */
    g_travel_failed = 0;
    g_travel_msg = TRAVEL_MSG_NONE;
    g_travel_event = TRAVEL_EVENT_NONE;
    g_travel_choice = 0;
    g_travel_in_ruins = TRAVEL_DETOUR_RAID;
    g_travel_raid_max_left = s_route.raid_max_left;
    g_bk_sfx_req = (uint8_t)(SFX_CONFIRM + 1);
    g_bk_byte_a = TRAVEL_MENUUI_RAID;
}

static void tb_begin_march(uint8_t phase)
{
    g_travel_phase = phase;
    g_travel_march_tick = 0;
    g_travel_choice = 0;
    g_bk_sfx_req = (uint8_t)(SFX_CONFIRM + 1);
    g_game.render_cache.valid = false;
    g_bk_byte_a = TRAVEL_MENUUI_MARCH;
}

/* Camp/event/morning/night menu cursor cycle (SFX via mailbox, 52.28). */
static void tb_cycle_choice(uint8_t max, uint8_t down)
{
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

/* Morning menu input + action dispatch (bank 17).  Out: MENUUI_*, sfx. */
static void tb_morning_update(void)
{
    uint8_t edges;
    edges = (uint8_t)(g_inp_pad & (uint8_t)~g_inp_prev);
    g_bk_byte_a = TRAVEL_MENUUI_NONE;
    if (edges & (uint8_t)((1u << INPUT_UP) | (1u << INPUT_LEFT))) {
        tb_cycle_choice(TRAVEL_MORNING_MAX, 0);
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_DOWN) | (1u << INPUT_RIGHT))) {
        tb_cycle_choice(TRAVEL_MORNING_MAX, 1);
        return;
    }
    if ((edges & (uint8_t)(1u << INPUT_B)) ||
        ((edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) &&
         g_travel_choice == TRAVEL_MORNING_MARCH)) {
        tb_begin_march(TRAVEL_PHASE_MARCHING);
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) {
        if (g_travel_choice == TRAVEL_MORNING_HUNT) {
            tb_morning_hunt();
        } else if (g_travel_choice == TRAVEL_MORNING_STUDY) {
            tb_morning_study();
        } else {
            tb_morning_raid();
        }
    }
}

/* Camp HUNT excursion (bank 17): a 6-tick forage around a safe camp.
 * Same tables and 2-provision cost as morning hunt, but no marker
 * progress and no ambush/injury (home ground). */
static void tb_camp_hunt(void)
{
    uint8_t hungry;
    uint8_t found;
    hungry = (uint8_t)(tb_get(VARIABLE_ID_PROVISIONS) <= 0);
    tb_add_ticks(TRAVEL_MORNING_HUNT_TICKS);
    found = tb_hunt_forage(hungry);
    g_travel_amount = found;
    g_travel_msg = TRAVEL_MSG_HUNTED;
    g_bk_byte_c = SFX_CASH;
    g_bk_byte_a = TRAVEL_MENUUI_MSG;
    /* If the outing priced its own row out of the day, move cursor to SLEEP. */
    if (!tb_camp_fits(TRAVEL_MORNING_HUNT_TICKS)) {
        g_travel_choice = TRAVEL_CAMP_SLEEP;
    }
}

/* Camp STUDY (bank 17): 4 ticks poring over the route at the fire,
 * banking a shortcut off the NEXT leg roll. */
static void tb_camp_study(void)
{
    uint8_t saved;
    tb_add_ticks(TRAVEL_MORNING_STUDY_TICKS);
    saved = tb_roll(s_route.study_save_min, s_route.study_save_max);
    if ((uint16_t)g_travel_study_bank + saved > 255u) {
        g_travel_study_bank = 255u;
    } else {
        g_travel_study_bank = (uint8_t)(g_travel_study_bank + saved);
    }
    g_travel_amount = saved;
    g_travel_msg = TRAVEL_MSG_STUDIED;
    g_bk_byte_c = SFX_CONFIRM;
    g_bk_byte_a = TRAVEL_MENUUI_MSG;
    if (!tb_camp_fits(TRAVEL_MORNING_STUDY_TICKS)) {
        g_travel_choice = TRAVEL_CAMP_SLEEP;
    }
}

/* Camp march-on (bank 17): roll the next leg (including any banked
 * study shortcut) and resume marching on the same clock. */
static void tb_camp_march(void)
{
    tb_roll_next_leg();
    tb_begin_march(TRAVEL_PHASE_MARCHING);
}

/* Camp cursor cycle (bank 17): step to the next available decision
 * row with wrap.  Down/right move forward. */
static void tb_camp_cycle(uint8_t down)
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
            if (tb_camp_fits(TRAVEL_MORNING_HUNT_TICKS)) break;
            continue;
        }
        if (g_travel_choice == TRAVEL_CAMP_STUDY) {
            if (tb_camp_fits(TRAVEL_MORNING_STUDY_TICKS)) break;
            continue;
        }
        if (g_travel_choice == TRAVEL_CAMP_PROV) {
            if (g_travel_merchant) break;
            continue;
        }
        break;
    }
    g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
    g_game.render_cache.valid = false;
}

/* Camp decision menu input + action dispatch (bank 17). */
static void tb_camp_update(void)
{
    uint8_t edges;
    edges = (uint8_t)(g_inp_pad & (uint8_t)~g_inp_prev);
    g_bk_byte_a = TRAVEL_MENUUI_NONE;
    g_bk_byte_b = 0;
    if (edges & (uint8_t)((1u << INPUT_LEFT) | (1u << INPUT_RIGHT))) {
        if (g_travel_choice == TRAVEL_CAMP_PROV) {
            g_bk_byte_b = (uint8_t)((edges & (uint8_t)(1u << INPUT_RIGHT)) != 0);
            g_bk_byte_a = TRAVEL_MENUUI_QTY;
        } else {
            tb_camp_cycle((uint8_t)((edges & (uint8_t)(1u << INPUT_RIGHT)) != 0));
        }
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_UP) | (1u << INPUT_DOWN))) {
        tb_camp_cycle((uint8_t)((edges & (uint8_t)(1u << INPUT_DOWN)) != 0));
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_B)) {
        tb_sleep_run(0);
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) {
        if (g_travel_choice == TRAVEL_CAMP_HUNT) {
            tb_camp_hunt();
        } else if (g_travel_choice == TRAVEL_CAMP_STUDY) {
            tb_camp_study();
        } else if (g_travel_choice == TRAVEL_CAMP_PROV) {
            g_bk_byte_a = TRAVEL_MENUUI_BUY;
        } else if (g_travel_choice == TRAVEL_CAMP_CONTINUE) {
            tb_camp_march();
        } else {
            tb_sleep_run(0);
        }
    }
}

/* Night menu input (bank 17): UP/DOWN/LEFT/RIGHT cycle PRESS ON /
 * MAKE CAMP, A on PRESS marches in the dark, B or A on CAMP sleeps
 * rough.  Out: g_bk_byte_a MENUUI_*, g_bk_byte_c sfx. */
void travel_night_update_banked(void)
{
    uint8_t edges;
    edges = (uint8_t)(g_inp_pad & (uint8_t)~g_inp_prev);
    g_bk_byte_a = TRAVEL_MENUUI_NONE;
    if (edges & (uint8_t)((1u << INPUT_UP) | (1u << INPUT_LEFT))) {
        tb_cycle_choice(TRAVEL_NIGHT_MAX, 0);
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_DOWN) | (1u << INPUT_RIGHT))) {
        tb_cycle_choice(TRAVEL_NIGHT_MAX, 1);
        return;
    }
    if ((edges & (uint8_t)(1u << INPUT_B)) ||
        ((edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) &&
         g_travel_choice != TRAVEL_NIGHTOPT_PRESS)) {
        g_travel_phase = TRAVEL_PHASE_CAMP;
        tb_sleep_run(1);
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) {
        tb_begin_march(TRAVEL_PHASE_NIGHT_PRESS);
    }
}

/* Press-on night tick (bank 17): high ambush roll on the travel
 * stream.  Out: g_bk_byte_a = 1 on a hit, 0 quiet. */
void travel_press_tick_banked(void)
{
    g_bk_byte_a = 0;
    tb_rng_step();
    if ((uint8_t)(g_travel_rng >> 8) < TRAVEL_NIGHT_PRESS_AMBUSH_CHANCE) {
        g_bk_byte_a = 1;
    }
}

/* Unified menu input (bank 17): dispatches morning or camp menu
 * according to g_travel_phase.  Out: g_bk_byte_a MENUUI_*,
 * g_bk_byte_b QTY dir, g_bk_byte_c sfx. */
void travel_menu_update_banked(void)
{
    if (g_travel_phase == TRAVEL_PHASE_MORNING) {
        tb_morning_update();
        return;
    }
    tb_camp_update();
}

/* Camp/event menu cursor cycle (SFX via same-frame mailbox, 52.28). */
void travel_cycle_choice_banked(void)
{
    tb_cycle_choice(g_bk_byte_a, g_bk_byte_b);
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

/* Rations one travel day costs under weather w (snow doubles). */
static int16_t tp_need_for(uint8_t w)
{
    int16_t rate;
    rate = tp_rate_for(w);
    if (w == TRAVEL_WEATHER_SNOW) {
        rate = (int16_t)(rate + rate);
    }
    return rate;
}

/* Voyage-board / shop init + deterministic weather seed (bank 17).
 * In g_bk_byte_a:
 *   0 = open voyage board (phase BOARD, default FOOT, cursor TO:,
 *       single-route list initialized for flexible signpost cycling,
 *       deterministic weather seed).
 *   1 = open roadside merchant shop (phase SHOP, cursor PROV).
 *   2 = destination cycled on voyage board (preserve route list,
 *       reset markers/message, reseed weather for the new route). */
void travel_board_seed_banked(void)
{
    uint16_t s;
    int16_t day;
    uint8_t mode;
    mode = g_bk_byte_a;
    if (mode == 1) {
        g_travel_method = 1;
        if (g_travel_method >= s_route.method_count) g_travel_method = 0;
        g_travel_phase = TRAVEL_PHASE_SHOP;
        g_travel_choice = TRAVEL_PLAN_PROV;
        return;
    }
    if (mode == 0) {
        g_travel_method = 1;
        if (g_travel_method >= s_route.method_count) g_travel_method = 0;
        g_travel_phase = TRAVEL_PHASE_BOARD;
        g_travel_choice = TRAVEL_PLAN_DEST;
        g_travel_board_routes[0] = g_travel_route;
        g_travel_board_route_count = 1;
        g_travel_board_route_idx = 0;
    } else {
        if (g_travel_method >= s_route.method_count) g_travel_method = 0;
        g_travel_mcount = 0;
        g_travel_shop_msg = TRAVEL_SHOP_MSG_NONE;
        g_game.render_cache.valid = false;
    }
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
    days = steps;
    tb_wx_peek();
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
     * (first TRAVEL_WX_FORECAST_MAX at the peeked forecast rates, the
     * rest at the modal rate), staged into the board's total/left scratch. */
    need = 0;
    k = (s_route.est_days < TRAVEL_WX_FORECAST_MAX)
        ? s_route.est_days : TRAVEL_WX_FORECAST_MAX;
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

/* ── Voyage-board & roadside-shop buy/input logic (bank 17) ───────
 * Shares tb_get/tb_set/tb_add_prov/tb_add_gold and tb_gear_* directly
 * with the journey simulation above (zero cross-bank duplication). */

static uint8_t tb_gear_max(uint8_t slot)
{
    if (slot == TRAVEL_SLOT_LANTERN) return GEAR_LANTERN_TIERS;
    if (slot == TRAVEL_SLOT_UMBRELLA) return GEAR_UMBRELLA_TIERS;
    return GEAR_BOOTS_TIERS;
}

static uint8_t tb_gear_price(uint8_t slot, uint8_t tier)
{
    uint8_t max;
    uint8_t i;
    max = tb_gear_max(slot);
    if (tier < 1) tier = 1;
    if (tier > max) tier = max;
    i = (uint8_t)(tier - 1);
    if (slot == TRAVEL_SLOT_BOOTS) return GEAR_BOOTS_PRICE[i];
    if (slot == TRAVEL_SLOT_UMBRELLA) return GEAR_UMBRELLA_PRICE[i];
    return GEAR_LANTERN_PRICE[i];
}

static uint8_t tb_gear_fix_price(uint8_t slot, uint8_t tier, uint8_t dur)
{
    uint8_t full;
    full = tb_gear_price(slot, tier);
    if (dur >= 50) {
        uint8_t half;
        half = (uint8_t)(full >> 1);
        return half ? half : 1;
    }
    return full;
}

static uint8_t tb_supply_max(void)
{
    uint8_t price;
    int16_t gold;
    int16_t rest;
    uint8_t afford;
    uint8_t room;
    uint8_t max;
    price = s_route.provisions_price;
    if (price == 0) {
        return 99;
    }
    gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
    rest = gold;
    afford = 0;
    while (rest >= (int16_t)price && afford < 99) {
        rest = (int16_t)(rest - (int16_t)price);
        afford++;
    }
    room = 99;
    {
        int16_t count;
        count = tb_get(VARIABLE_ID_PROVISIONS);
        if (count >= 0 && count < 99) {
            room = (uint8_t)(99 - count);
        } else if (count >= 99) {
            room = 0;
        }
    }
    max = (afford < room) ? afford : room;
    if (max == 0) max = 1;
    return max;
}

void travel_supply_qty_banked(void)
{
    uint8_t inc;
    uint8_t max;
    uint8_t q;
    inc = g_bk_byte_a;
    max = tb_supply_max();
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

static void tb_reclamp_qty(void)
{
    uint8_t max;
    max = tb_supply_max();
    if (g_travel_qty > max) {
        g_travel_qty = max;
    }
}

void travel_supply_buy_banked(void)
{
    uint8_t price;
    uint8_t q;
    uint8_t i;
    uint8_t eff;
    uint16_t total;
    int16_t gold;
    int16_t room;
    price = s_route.provisions_price;
    q = g_travel_qty;
    if (q < 1) q = 1;
    if (q > 99) q = 99;
    room = (int16_t)(99 - tb_get(VARIABLE_ID_PROVISIONS));
    if (room <= 0) {
        g_travel_shop_msg = TRAVEL_SHOP_MSG_FULL;
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        g_game.render_cache.valid = false;
        return;
    }
    eff = (q <= (uint8_t)room) ? q : (uint8_t)room;
    total = 0;
    for (i = 0; i < eff; i++) {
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
    tb_add_prov((int8_t)eff);
    tb_reclamp_qty();
    g_travel_shop_msg = TRAVEL_SHOP_MSG_BOUGHT;
    g_bk_sfx_req = (uint8_t)(SFX_CASH + 1);
    g_game.render_cache.valid = false;
}

void travel_supply_gear_banked(void)
{
    uint8_t choice;
    uint8_t slot;
    uint8_t tier;
    uint8_t dur;
    uint8_t max;
    uint8_t stock;
    uint8_t price;
    uint8_t bit;
    int16_t gold;
    choice = g_bk_byte_a;
    if (choice == TRAVEL_PLAN_BOOTS) {
        slot = TRAVEL_SLOT_BOOTS;
        bit = TRAVEL_GEAR_BOOTS;
    } else if (choice == TRAVEL_PLAN_UMBRELLA) {
        slot = TRAVEL_SLOT_UMBRELLA;
        bit = TRAVEL_GEAR_UMBRELLA;
    } else if (choice == TRAVEL_PLAN_LANTERN) {
        slot = TRAVEL_SLOT_LANTERN;
        bit = TRAVEL_GEAR_LANTERN;
    } else {
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        return;
    }
    tier = tb_gear_tier(slot);
    dur = tb_gear_dur(slot);
    max = tb_gear_max(slot);
    stock = s_route.gear_tier;
    if (stock < 1) stock = 1;
    if (stock > max) stock = max;
    if (tier > stock || (tier == stock && dur >= 100)) {
        g_travel_shop_msg = TRAVEL_SHOP_MSG_OWNED;
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        g_game.render_cache.valid = false;
        return;
    }
    if (tier == stock) {
        price = tb_gear_fix_price(slot, stock, dur);
    } else {
        price = tb_gear_price(slot, stock);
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
    tb_gear_store(slot, stock, 100);
    tb_reclamp_qty();
    g_travel_shop_msg = TRAVEL_SHOP_MSG_BOUGHT;
    g_bk_sfx_req = (uint8_t)(SFX_CASH + 1);
    g_game.render_cache.valid = false;
}

static void tb_plan_cycle(uint8_t down)
{
    uint8_t i;
    for (i = 0; i <= TRAVEL_PLAN_MAX; i++) {
        if (down) {
            g_travel_choice = (g_travel_choice >= TRAVEL_PLAN_MAX)
                ? 0 : (uint8_t)(g_travel_choice + 1);
        } else {
            g_travel_choice = (g_travel_choice == 0)
                ? TRAVEL_PLAN_MAX : (uint8_t)(g_travel_choice - 1);
        }
        if (g_travel_phase == TRAVEL_PHASE_BOARD) {
            if (g_travel_choice == TRAVEL_PLAN_DEST ||
                g_travel_choice == TRAVEL_PLAN_METHOD ||
                g_travel_choice == TRAVEL_PLAN_GO) break;
        } else {
            if (g_travel_choice >= TRAVEL_PLAN_PROV &&
                g_travel_choice <= TRAVEL_PLAN_LEAVE) break;
        }
    }
    g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
    g_game.render_cache.valid = false;
}

static void tb_plan_note(uint8_t msg)
{
    g_travel_shop_msg = msg;
    g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
    g_game.render_cache.valid = false;
}

/* Cycle destination on TO: when the signpost exposes >1 route. */
static uint8_t tb_board_cycle_dest(uint8_t next)
{
    uint8_t cnt;
    uint8_t idx;
    cnt = g_travel_board_route_count;
    if (cnt <= 1 || cnt > TRAVEL_BOARD_ROUTES_MAX) {
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        return 0;
    }
    idx = g_travel_board_route_idx;
    if (next) {
        idx = (uint8_t)(idx + 1);
        if (idx >= cnt) idx = 0;
    } else {
        idx = (idx == 0) ? (uint8_t)(cnt - 1) : (uint8_t)(idx - 1);
    }
    g_travel_board_route_idx = idx;
    g_travel_route = g_travel_board_routes[idx];
    g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
    return 1;
}

/* Cycle travel method on BY: (CARRIAGE <-> FOOT). */
static void tb_board_cycle_method(uint8_t next)
{
    if (s_route.method_count <= 1) {
        g_bk_sfx_req = (uint8_t)(SFX_BACK + 1);
        return;
    }
    if (next) {
        g_travel_method = (uint8_t)(g_travel_method + 1);
        if (g_travel_method >= s_route.method_count) g_travel_method = 0;
    } else {
        g_travel_method = (g_travel_method == 0)
            ? (uint8_t)(s_route.method_count - 1)
            : (uint8_t)(g_travel_method - 1);
    }
    g_travel_shop_msg = TRAVEL_SHOP_MSG_NONE;
    g_bk_sfx_req = (uint8_t)(SFX_CURSOR + 1);
    g_game.render_cache.valid = false;
}

/* Validate & launch the selected method from the voyage board. */
static void tb_board_try_start(void)
{
    uint8_t m;
    int16_t cost;
    uint8_t steps;
    int16_t gold;
    int16_t prov;
    m = g_travel_method;
    if (m >= s_route.method_count) m = 0;
    if (m == 0) {
        cost = s_route.methods[0].cost_gold;
        steps = s_route.methods[0].steps;
    } else {
        cost = s_route.methods[1].cost_gold;
        steps = s_route.methods[1].steps;
    }
    if (cost > 0) {
        gold = g_game.state.currency.amount[CURRENCY_ID_GOLD - 1];
        if (gold < cost) {
            tb_plan_note(TRAVEL_SHOP_MSG_POOR);
            return;
        }
    }
    if (steps > 0) {
        prov = g_game.state.variables.values[VARIABLE_ID_PROVISIONS - 1];
        if (prov < (int16_t)TRAVEL_MIN_PROVISIONS) {
            tb_plan_note(TRAVEL_SHOP_MSG_NEEDPROV);
            return;
        }
    }
    g_travel_method = m;
    g_bk_byte_a = TRAVEL_PLAN_RES_START;
    g_bk_byte_b = m;
}

void travel_plan_update_banked(void)
{
    uint8_t edges;
    uint8_t m;
    if (g_travel_phase == TRAVEL_PHASE_BOARD) {
        if (g_travel_choice != TRAVEL_PLAN_DEST &&
            g_travel_choice != TRAVEL_PLAN_METHOD &&
            g_travel_choice != TRAVEL_PLAN_GO) {
            g_travel_choice = TRAVEL_PLAN_DEST;
            g_game.render_cache.valid = false;
        }
    } else if (g_travel_choice < TRAVEL_PLAN_PROV ||
               g_travel_choice > TRAVEL_PLAN_LEAVE) {
        g_travel_choice = TRAVEL_PLAN_PROV;
        g_game.render_cache.valid = false;
    }
    edges = (uint8_t)(g_inp_pad & (uint8_t)~g_inp_prev);
    g_bk_byte_a = TRAVEL_PLAN_RES_NONE;
    if (edges & (uint8_t)(1u << INPUT_UP)) {
        tb_plan_cycle(0);
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_DOWN)) {
        tb_plan_cycle(1);
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_B)) {
        g_bk_byte_a = TRAVEL_PLAN_RES_EXIT;
        return;
    }
    if (g_travel_phase == TRAVEL_PHASE_BOARD) {
        if (edges & (uint8_t)(1u << INPUT_START)) {
            tb_board_try_start();
            return;
        }
        if (edges & (uint8_t)(1u << INPUT_LEFT)) {
            if (g_travel_choice == TRAVEL_PLAN_DEST) {
                if (tb_board_cycle_dest(0)) g_bk_byte_a = TRAVEL_PLAN_RES_ROUTE;
            } else if (g_travel_choice == TRAVEL_PLAN_METHOD) {
                tb_board_cycle_method(0);
            }
            return;
        }
        if (edges & (uint8_t)(1u << INPUT_RIGHT)) {
            if (g_travel_choice == TRAVEL_PLAN_DEST) {
                if (tb_board_cycle_dest(1)) g_bk_byte_a = TRAVEL_PLAN_RES_ROUTE;
            } else if (g_travel_choice == TRAVEL_PLAN_METHOD) {
                tb_board_cycle_method(1);
            }
            return;
        }
        if (edges & (uint8_t)(1u << INPUT_A)) {
            if (g_travel_choice == TRAVEL_PLAN_DEST) {
                if (tb_board_cycle_dest(1)) g_bk_byte_a = TRAVEL_PLAN_RES_ROUTE;
            } else if (g_travel_choice == TRAVEL_PLAN_METHOD) {
                tb_board_cycle_method(1);
            } else {
                tb_board_try_start();
            }
        }
        return;
    }
    /* Roadside merchant shop (TRAVEL_PHASE_SHOP). */
    if (edges & (uint8_t)(1u << INPUT_LEFT)) {
        if (g_travel_choice == TRAVEL_PLAN_PROV) {
            g_bk_byte_a = 0;
            travel_supply_qty_banked();
            g_bk_byte_a = TRAVEL_PLAN_RES_NONE;
        } else {
            tb_plan_cycle(0);
        }
        return;
    }
    if (edges & (uint8_t)(1u << INPUT_RIGHT)) {
        if (g_travel_choice == TRAVEL_PLAN_PROV) {
            g_bk_byte_a = 1;
            travel_supply_qty_banked();
            g_bk_byte_a = TRAVEL_PLAN_RES_NONE;
        } else {
            tb_plan_cycle(1);
        }
        return;
    }
    if (edges & (uint8_t)((1u << INPUT_A) | (1u << INPUT_START))) {
        m = g_travel_choice;
        if (m == TRAVEL_PLAN_LEAVE) {
            g_bk_byte_a = TRAVEL_PLAN_RES_EXIT;
            return;
        }
        if (m == TRAVEL_PLAN_PROV) {
            travel_supply_buy_banked();
            return;
        }
        g_bk_byte_a = m;
        travel_supply_gear_banked();
        g_bk_byte_a = TRAVEL_PLAN_RES_NONE;
    }
}

