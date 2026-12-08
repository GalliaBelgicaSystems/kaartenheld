/* Weather-interaction applicator and weather-gated pool pickers
 * (included at the bottom of src/game/travel_content.c, ROM bank 14,
 * next to the tables they read).
 *
 * Keeps the fixed bank clear (AGENTS.md 52.18): WRAM + same-bank reads
 * only, no fixed-bank calls, no di/ei, no * / %.
 */

static int8_t wx_clamp(int16_t v, int16_t lo, int16_t hi)
{
    if (v < lo) return (int8_t)lo;
    if (v > hi) return (int8_t)hi;
    return (int8_t)v;
}

static void wx_apply_outcome(TravelOutcome *o, const TravelWxMod *m)
{
    o->hurt = wx_clamp((int16_t)(o->hurt + m->hurt), 0, 30);
    if (o->battle == 0xFF) {
        o->delay = wx_clamp((int16_t)(o->delay + m->delay), 0, 10);
        o->save = wx_clamp((int16_t)(o->save + m->save), 0, 10);
        o->days = wx_clamp((int16_t)(o->days + m->days), 0, 10);
        o->prov = wx_clamp((int16_t)(o->prov + m->prov), -30, 30);
    }
}

void travel_wx_apply_banked(void)
{
    uint8_t i;
    const TravelWxMod *m;
    int16_t gear;
    uint8_t ltier;
    uint8_t ldur;
    uint8_t llit;
    if (g_travel_weather == TRAVEL_WEATHER_NONE) return;
    if (s_event.kind != TRAVEL_EVENT_CHOICE) return;
    /* Lit-lantern latch for the fog check below (legacy tier-0 bits
     * guide on ownership alone; tiered lanterns need durability).
     * Packing lives once in travel.h (macros). */
    gear = g_game.state.variables.values[VARIABLE_ID_TRAVEL_GEAR - 1];
    ltier = TRAVEL_LANTERN_TIEROF(gear);
    ldur = 0;
    if (gear >= 0) {
        ldur = TRAVEL_GEAR_DUROF(gear);
    }
    llit = (uint8_t)((ltier == 0) ? (((uint8_t)gear & TRAVEL_GEAR_LANTERN) != 0)
                                  : (ldur > 0));
    for (i = 0; i < g_travel_wxmod_count; i++) {
        m = &g_travel_wxmods[i];
        if (m->event != g_travel_event) continue;
        if (m->weather != g_travel_weather) continue;
        /* Lantern: fog stops twisting navigation (its delay/save
         * extras fall away; mixed mods still apply in full). */
        if (m->weather == TRAVEL_WEATHER_FOG &&
            llit &&
            (m->delay != 0 || m->save != 0) &&
            m->hurt == 0 && m->days == 0 && m->prov == 0) continue;
        if (m->option == 0) {
            wx_apply_outcome(&s_event.opt_ok[0], m);
            wx_apply_outcome(&s_event_fail.opt[0], m);
        } else if (m->option == 1) {
            wx_apply_outcome(&s_event.opt_ok[1], m);
            wx_apply_outcome(&s_event_fail.opt[1], m);
        }
    }
}

/* Weather-gated pickers (this bank): the open-road marker-pool pick
 * and the starving-party surprise-pool ambush pick.  Both read the
 * WRAM staged route copy (s_route).  Bodies stay tiny on purpose
 * (AGENTS.md 52.19: one loop per helper, no calls and no variable
 * shifts inside loops).
 * Pool pick in: g_bk_byte_a = method, g_bk_byte_b = rng.
 * Starve pick in: g_bk_byte_a = method, g_bk_byte_b = rng.
 * Out (both): g_bk_byte_a = event index or TRAVEL_EVENT_NONE. */

static void travel_wx_mode(uint8_t *wbit, uint8_t *strict)
{
    if (g_travel_weather == TRAVEL_WEATHER_NONE) {
        *wbit = 0;
        *strict = 1;
    } else if (g_travel_weather >= TRAVEL_WEATHER_COUNT) {
        *wbit = 0;
        *strict = 1;
    } else {
        *wbit = (uint8_t)(1 << g_travel_weather);
        *strict = 0;
    }
}

/* Masked rejection resample without % or / (AGENTS.md 52.18). */
static uint8_t travel_resample(uint8_t pick, uint8_t count)
{
    uint8_t mask;
    if (count <= 1) return 0;
    mask = 1;
    while (mask < (uint8_t)(count - 1)) {
        mask = (uint8_t)((mask << 1) | 1);
    }
    pick = (uint8_t)(pick & mask);
    if (pick >= count) {
        if (!g_travel_rng) {
            g_travel_rng = 0xACE1;
        }
        while (pick >= count) {
            g_travel_rng ^= (uint16_t)(g_travel_rng << 7);
            g_travel_rng ^= (uint16_t)(g_travel_rng >> 9);
            g_travel_rng ^= (uint16_t)(g_travel_rng << 8);
            pick = (uint8_t)((uint8_t)g_travel_rng & mask);
        }
    }
    return pick;
}

/* Admissible marker-pool weight sum for one method. */
static uint8_t travel_pool_sum(uint8_t method, uint8_t wbit, uint8_t strict)
{
    uint8_t i;
    uint8_t ev;
    uint8_t sum;
    uint8_t wmask;
    const TravelMethod *m;
    if (method >= s_route.method_count) return 0;
    m = (method == 0) ? &s_route.methods[0] : &s_route.methods[1];
    sum = 0;
    for (i = 0; i < m->pool_count; i++) {
        ev = m->pool_event[i];
        if (ev >= g_travel_event_count) continue;
        if (g_travel_events[ev].kind == TRAVEL_EVENT_RUINS) continue;
        wmask = g_travel_events[ev].weather_mask;
        if (strict) {
            if (wmask != 0xFF) continue;
        } else if ((uint8_t)(wmask & wbit) == 0) {
            continue;
        }
        sum = (uint8_t)(sum + m->pool_weight[i]);
    }
    return sum;
}

/* k-th admissible marker-pool event by weight (r < sum). */
static void travel_pool_select(uint8_t method, uint8_t r,
                               uint8_t wbit, uint8_t strict)
{
    uint8_t i;
    uint8_t ev;
    uint8_t cum;
    uint8_t wmask;
    const TravelMethod *m;
    m = (method == 0) ? &s_route.methods[0] : &s_route.methods[1];
    cum = 0;
    for (i = 0; i < m->pool_count; i++) {
        ev = m->pool_event[i];
        if (ev >= g_travel_event_count) continue;
        if (g_travel_events[ev].kind == TRAVEL_EVENT_RUINS) continue;
        wmask = g_travel_events[ev].weather_mask;
        if (strict) {
            if (wmask != 0xFF) continue;
        } else if ((uint8_t)(wmask & wbit) == 0) {
            continue;
        }
        cum = (uint8_t)(cum + m->pool_weight[i]);
        if (r < cum) {
            g_bk_byte_a = ev;
            return;
        }
    }
}

void travel_pool_pick_banked(void)
{
    uint8_t method;
    uint8_t sum;
    uint8_t wbit;
    uint8_t strict;
    method = g_bk_byte_a;
    g_bk_byte_a = TRAVEL_EVENT_NONE;
    travel_wx_mode(&wbit, &strict);
    sum = travel_pool_sum(method, wbit, strict);
    if (sum == 0) return;
    travel_pool_select(method, travel_resample(g_bk_byte_b, sum),
                       wbit, strict);
}

/* Admissible surprise-pool battle count for one method. */
static uint8_t travel_surprise_count(uint8_t method,
                                     uint8_t wbit, uint8_t strict)
{
    uint8_t i;
    uint8_t ev;
    uint8_t count;
    uint8_t wmask;
    const TravelMethod *m;
    if (method >= s_route.method_count) return 0;
    m = (method == 0) ? &s_route.methods[0] : &s_route.methods[1];
    count = 0;
    for (i = 0; i < m->surprise_count; i++) {
        ev = m->surprise_event[i];
        if (ev >= g_travel_event_count) continue;
        if (g_travel_events[ev].kind != TRAVEL_EVENT_BATTLE) continue;
        wmask = g_travel_events[ev].weather_mask;
        if (strict) {
            if (wmask != 0xFF) continue;
        } else if ((uint8_t)(wmask & wbit) == 0) {
            continue;
        }
        count++;
    }
    return count;
}

/* k-th admissible surprise-pool battle. */
static void travel_surprise_select(uint8_t method, uint8_t pick,
                                   uint8_t wbit, uint8_t strict)
{
    uint8_t i;
    uint8_t ev;
    uint8_t wmask;
    const TravelMethod *m;
    m = (method == 0) ? &s_route.methods[0] : &s_route.methods[1];
    for (i = 0; i < m->surprise_count; i++) {
        ev = m->surprise_event[i];
        if (ev >= g_travel_event_count) continue;
        if (g_travel_events[ev].kind != TRAVEL_EVENT_BATTLE) continue;
        wmask = g_travel_events[ev].weather_mask;
        if (strict) {
            if (wmask != 0xFF) continue;
        } else if ((uint8_t)(wmask & wbit) == 0) {
            continue;
        }
        if (pick == 0) {
            g_bk_byte_a = ev;
            return;
        }
        pick--;
    }
}

void travel_starve_battle_banked(void)
{
    uint8_t method;
    uint8_t count;
    uint8_t wbit;
    uint8_t strict;
    method = g_bk_byte_a;
    g_bk_byte_a = TRAVEL_EVENT_NONE;
    travel_wx_mode(&wbit, &strict);
    count = travel_surprise_count(method, wbit, strict);
    if (count == 0) return;
    travel_surprise_select(method, travel_resample(g_bk_byte_b, count),
                           wbit, strict);
}
