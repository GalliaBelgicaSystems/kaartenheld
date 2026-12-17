#include "content.h"
#include "economy.h"
#include "game_ids.h"
#include "story.h"
#include "event.h"
#include "dialogue.h"
#include "actor.h"
#include "scene.h"
#include "rpg/party.h"
#include "rpg/deck.h"
#include "rpg/loot.h"
#include "core/game.h"
#include "banked.h"
#include "battle_data.h"
#include "audio.h"

#define HERO_START_HP    15
#define HERO_START_GOLD  20

/* ── Victory loot drop (docs/loot.md §17/§34.5) ─────────────────────
 * Thin fixed-bank wrapper: the whole decision (profile pick, roll,
 * encode) runs as ONE bank-9 body (loot_drop_banked.c); only this
 * staging call stays fixed.  Returns the derived CardId (always drops
 * -- quality varies, not presence). */
uint8_t game_loot_drop(uint8_t battle_type)
{
    g_bk_call_bank = 9;
    g_bk_call_target = (uint16_t)&game_loot_drop_banked;
    g_bk_byte_a = battle_type;
    banked_call_run();
    return g_loot_id;
}

void game_content_init(void)
{
    story_init(STORY_FLAG_ID_COUNT);
    game_events_register();
    game_dialogue_register();
    game_actors_register();
    game_cards_register();
}

void game_new_game(GameState *state)
{
    if (!state) return;
    game_state_zero(state);

    /* Cross-session outro state is NOT GameState (module WRAM) and would
     * otherwise leak across a LOAD/RESET mid-session (AGENTS.md §20):
     * a fresh game never starts completed, mid-despair, or
     * partway through the THANKS hold.  BSS zero covers boot; this
     * covers scenario_load_state() and every new-game path. */
    g_game_completed = 0;
    g_slime_despair = 0;

    /* Player start is compiled from the wake-grove spawn (the single source of
     * truth).  scene_spawn() runs the banked table read; the fallback for
     * bad map ids lives in that banked body, so this fixed-bank call site
     * stays branch-free (fixed-bank _CODE budget).  Harness builds start
     * in the frozen fixture field, never the real content. */
#ifdef TEST_LEVELS
    state->scene.scene_id = SCENE_TEST_FIELD;
    scene_spawn(MAP_TEST_FIELD);
#else
#ifdef TRAVEL_DEMO
    state->scene.scene_id = SCENE_ACT2_PORT_TOWN;
    scene_spawn(MAP_ACT2_PORT_TOWN);
#else
    state->scene.scene_id = SCENE_WAKE_GROVE;
    scene_spawn(MAP_WAKE_GROVE);
#endif
#endif
    state->scene.player_x = g_bk_byte_b;
    state->scene.player_y = g_bk_byte_c;
    state->scene.player_facing = g_bk_byte_d;
#ifdef TRAVEL_DEMO
    /* Demo starts in Port Town Harbor Plaza facing the street/signpost. */
    state->scene.player_x = 2;
    state->scene.player_y = 7;
    state->scene.player_facing = DIRECTION_RIGHT;
#endif

    state->party.count = 1;
    state->party.members[0].id = CHARACTER_HERO;
    state->party.members[0].hp = HERO_START_HP;
    state->party.members[0].max_hp = HERO_START_HP;

    state->variables.values[VARIABLE_ID_CHAPTER - 1] = 1;
    /* Base energy pool: every milestone (tutorial, chest, Monster Hunt,
     * mimic) grants a uniform ADD 1 from here, reaching 5 in any
     * completion order.
     * Initializing (not relying on the stager's < 1 fallback) keeps the
     * variable equal to the visible pool, so staged values, snapshots
     * and the debugger never disagree about what a fight will stage. */
    state->variables.values[VARIABLE_ID_ENERGY_POOL - 1] = 1;
    state->currency.amount[CURRENCY_ID_GOLD - 1] = HERO_START_GOLD;
    state->currency.amount[CURRENCY_ID_ARROWS - 1] = HERO_START_ARROWS;
#ifdef TRAVEL_DEMO
    /* Travel demo: testing-phase hero (5 AP + stronger cards).  The main
     * ROM keeps pool 1 and the plain starter deck (Act 1 untouched). */
    state->variables.values[VARIABLE_ID_ENERGY_POOL - 1] = 5;
    state->currency.amount[CURRENCY_ID_ARROWS - 1] = 20;
    /* Convergence countdown (travel-demo ROM): 180 days left.  Main-ROM
     * behavior unchanged (slots stay zero there). */
    state->variables.values[VARIABLE_ID_DAY - 1] = CONVERGENCE_DAYS;
    state->variables.values[VARIABLE_ID_LORD_POWER - 1] = 0;
    /* Road provisions for the travel demo (supplied by the field merchant).
     * Four rations sit BELOW the 8-provision walk gate on purpose: the
     * hero must stock up (8G/prov on the field road, 10G past town)
     * before the first march.  Burns run 4-5/day plus weather tax;
     * hunts and battle loot only partly refill, so arrival feels earned.
     * The demo hero starts with 100G so the carriage (250G) takes saving
     * while the first top-up stays affordable. */
    state->variables.values[VARIABLE_ID_PROVISIONS - 1] = 4;
    state->currency.amount[CURRENCY_ID_GOLD - 1] = 100;
#endif
    /* Neutral market at boot (game_state_zero leaves 0, which is outside
     * the valid 24-48 band; readers treat out-of-band as neutral, but a
     * new game states it explicitly). */
    state->economy.market_index = ECONOMY_INDEX_NEUTRAL;

    /* Starter deck (docs/deck-management.md §1), granted from the generated
     * hero table (screens/hero.json via battle_compile.py) so the editor
     * owns the contents: each entry is granted once to the collection and
     * once to the draw pile, preserving exact draw order.  The bank-2
     * table is staged one byte at a time (no large stack or WRAM scratch
     * needed); deck_add_card enforces the 5-per-identity deck limit. */
    {
        uint8_t n = 0;
        uint8_t i;
        CardId id = CARD_NONE;
        banked_copy(2, &n, &g_hero_starter_deck_count, 1);
        if (n > MAX_DECK_CARDS) n = MAX_DECK_CARDS;
        for (i = 0; i < n; i++) {
            banked_copy(2, &id, &g_hero_starter_deck_ids[i], 1);
            deck_collection_add(&state->cards, id, 1);
        }
        /* Ungated grant path: the ident gate skips its pool check on
         * d == 0, so the pre-decked starter survives a stale pool value
         * in the shared staging byte. */
        g_bk_byte_d = 0;
        for (i = 0; i < n; i++) {
            banked_copy(2, &id, &g_hero_starter_deck_ids[i], 1);
            deck_add_card(&state->cards, id);
        }
#ifdef TRAVEL_DEMO
        /* Testing-phase muscle: curated steel shield + iron ring plus
         * synthesized steel fire/ice bows and iron fire/ice daggers.
         * Loot ids encode material/effect/weapon (loot.h): steel fire
         * bow 0xD2, steel ice bow 0xDA, iron fire dagger 0xB3, iron
         * ice dagger 0xBB.  AP 3-4 each, playable at pool 5.  Each goes
         * to the collection and the draw pile through the real paths. */
        {
            static const uint8_t extra_ids[] = {
                CARD_STEEL_SHIELD, CARD_IRON_RING, 0xD2, 0xDA, 0xB3, 0xBB
            };
            for (i = 0; i < 6; i++) {
                deck_collection_add(&state->cards, (CardId)extra_ids[i], 1);
            }
            g_bk_byte_d = 0;
            for (i = 0; i < 6; i++) {
                deck_add_card(&state->cards, (CardId)extra_ids[i]);
            }
        }
#endif
    }
}

void game_on_level_up(GameState *state, ProgressionTarget target,
                      const ProgressionAddResult *result)
{
    CharacterState *hero;
    uint8_t gained;

    if (!state || !result || !result->crossed) return;
    gained = (uint8_t)(result->level_after - result->level_before);
    if (gained == 0) return;

    if (target.type == PROG_TYPE_HERO) {
        hero = party_get_member(&state->party, CHARACTER_HERO);
        if (hero) {
            hero->max_hp = (uint8_t)(hero->max_hp + (gained << 1));
            hero->hp = hero->max_hp;
        }
    }
}

ScreenId game_screen_after_victory(const Game *g)
{
    if (!g) return SCREEN_OVERWORLD;
#ifdef TRAVEL_DEMO
    /* Road ambush won: pay the data-driven gold and resume the journey.
     * Ruins fights are ordinary world battles (the journey is only
     * suspended), so they return to the overworld like any other.
     * travel_on_victory faints a starved/dropped victor in place, so
     * the journey screen always has a message waiting here. */
    if (game_travel_active() && !game_travel_in_ruins()) {
        travel_on_victory();
        return SCREEN_JOURNEY;
    }
#endif
    if (game_variable_get(&g->state, VARIABLE_ID_ENDING_SHOWN) != 0) {
        return SCREEN_ENDING;
    }
    return SCREEN_OVERWORLD;
}

bool game_on_battle_defeat(Game *g)
{
#ifdef TRAVEL_DEMO
    /* The road never kills: defeat means capture by kobolds (full
     * health, all cards, escape the camp).  Defeat inside the camp
     * itself re-captures so the camp can never become a game-over trap. */
    if (game_travel_active() || g->world.map_id == MAP_ACT2_KOBOLD_CAMP) {
        travel_capture(g);
        return true;
    }
#else
    (void)g;
#endif
    return false;
}

bool game_on_map_changed(Game *g)
{
#ifdef TRAVEL_DEMO
    if (game_travel_in_ruins() && g->world.map_id == MAP_ACT2_FIELD) {
        travel_resume_from_ruins();
        return true;
    }
#else
    (void)g;
#endif
    return false;
}

bool game_on_dialogue_choice(Game *g, uint8_t code)
{
    if (code == 13) {
        game_flag_set(&g->state, STORY_FLAG_ID_SMUGGLER_ACCEPTED);
        return false;
    }
#ifdef TRAVEL_DEMO
    if (code == 12) {
        dialogue_end(&g->dialogue);
        travel_resume_from_ruins();
        return true;
    }
#else
    (void)g;
    (void)code;
#endif
    return false;
}

void game_slime_despair_outro(void)
{
    /* The battle screen guarantees a live game; the single global Game
     * instance is always the battle owner (main.c drives everything from
     * &g_game).  After the desperation move and explosion sound, open the
     * Lord of Slimes defeat dialogue in the Throne Room. */
    g_slime_despair = 0;
    world_on_battle_end(&g_game, false);
    dialogue_start_def(&g_game.dialogue, (DialogueId)DIALOGUE_ID_SLIME_LORD_DEFEAT);
    screen_change(&g_game, SCREEN_DIALOGUE);
}

void game_slime_despair_wake(void)
{
    /* Fade to white, then wake the hero in the Act 2 opener backdrop
     * (SCENE_ACT2_WAKE_START) and play the strange wake dialogue. */
    g_slime_despair = 1;
    g_bk_call_bank = 10;
    g_bk_call_target = (uint16_t)&game_despair_fade_out_banked;
    banked_call_run();
#ifdef TEST_LEVELS
    scene_load(&g_game, SCENE_TEST_FOREST, 12, 10);
#else
    scene_load(&g_game, SCENE_ACT2_WAKE_START, 12, 10);
#endif
    /* scene_load leaves facing untouched, so route it explicitly to the
     * authored spawn facing (UP) instead of the engage direction.  Reset
     * the render cache explicitly (screen_change is a no-op here because
     * g_game.screen is already SCREEN_DIALOGUE; leaving prev_map_id on
     * the throne room would trigger an LCD-off full_redraw every frame
     * on the wake map). */
    g_game.world.player.facing = DIRECTION_UP;
    g_game.prev_screen = SCREEN_BATTLE;
    dialogue_start_def(&g_game.dialogue, (DialogueId)DIALOGUE_ID_STRANGE_WAKE);
    game_render_reset(&g_game);
}
