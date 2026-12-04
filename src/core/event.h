#ifndef RPG_EVENT_H
#define RPG_EVENT_H

#include <stdint.h>
#include <stdbool.h>
#include "entity.h"
#include "world.h"
#include "dialogue.h"
#include "story.h"
#include "actor.h"

/* Declarative scripted events connect existing systems (world actors,
 * interaction, dialogue, flags/variables, scenes) without embedding the
 * sequence in gameplay code.  INTERACT and MAP_ENTER resolve the first
 * match in table order (more specific conditions must be listed first);
 * ACTOR_DEFEATED runs EVERY matching event so a specific defeat handler
 * never suppresses the generic defeat bookkeeping. */

/* Stable event identifiers (telemetry + host EVENT_ID_MAP).  The engine
 * defines only the NONE sentinel and the start of the per-game content
 * range; the game names its events in src/game/game_ids.h. */
typedef uint8_t EventId;

#define EVENT_ID_NONE       0
#define EVENT_ID_FIRST_GAME 0x80

typedef enum {
    EVENT_TRIGGER_INTERACT = 1,      /* player engages a specific actor */
    EVENT_TRIGGER_MAP_ENTER = 2,     /* player enters a scene */
    EVENT_TRIGGER_ACTOR_DEFEATED = 3 /* a hostile actor was defeated in battle */
} EventTriggerType;

/* Generic event condition.  A FLAG cond requires flag is/not set; a
 * VARIABLE cond requires value >= threshold (at_least) or == threshold;
 * an ITEM_COUNT cond requires the inventory count of the item to be
 * >= threshold (at_least) or == threshold. */
typedef enum {
    EVENT_COND_NONE = 0,
    EVENT_COND_FLAG = 1,
    EVENT_COND_VARIABLE = 2,
    EVENT_COND_ITEM_COUNT = 3
} EventCondType;

typedef struct {
    EventCondType type;
    uint16_t id;        /* StoryFlagId / VariableId / ItemId */
    int16_t value;      /* variable threshold / item count */
    bool flag_set;      /* FLAG: required state */
    bool at_least;      /* VARIABLE / ITEM_COUNT: >= when true, == when false */
} EventCond;

#define MAX_EVENT_CONDS 2   /* capped at 2 (was 3) to fund dialogue rows
                             * in bank 2: no shipped event uses more than 2
                             * (quest state = one variable, merchant = item
                             * + variable).  A future 3-cond event must
                             * split into two ordered first-match events. */

typedef enum {
    EVENT_ACTION_NONE = 0,
    EVENT_ACTION_DIALOGUE = 1,
    EVENT_ACTION_SET_FLAG = 2,
    EVENT_ACTION_CLEAR_FLAG = 3,
    EVENT_ACTION_SET_VARIABLE = 4,
    EVENT_ACTION_ADD_VARIABLE = 5,
    EVENT_ACTION_SCENE_CHANGE = 6,
    EVENT_ACTION_ADD_ITEM = 7,
    EVENT_ACTION_ADD_CURRENCY = 8,
    EVENT_ACTION_REMOVE_ITEM = 9,
    /* Spawn the slime trio where the slime knight fell (slime-knight
     * armor split): reuses the knight's runtime slot in place, so no
     * scene rows and no actor cap are consumed.  arg0 = slime ow_type
     * byte (compiled into the event row; drift-checked by
     * validate.py --spawn-refs).  First spawn action; generalize when
     * a second need appears (roadmap YAGNI). */
    EVENT_ACTION_SPAWN_SLIME_TRIO = 10,
    /* Heal-full and play-music actions were retired with the Heal Mage
     * YES/NO rework (the choice resolve heals + jingles through the
     * bank-5 body and the fixed dialogue-screen wrapper instead); their
     * ids stay unassigned. */
    /* Stage an autosave: the game_update flush writes the active slot
     * once, on canonical state.  Content-owned (game rows name it);
     * the engine only stages the request (AGENTS.md §55.1). */
    EVENT_ACTION_AUTOSAVE = 11,
#ifdef TRAVEL_DEMO
    /* Start a journey route (travel-demo ROM): arg0 = route index
     * into g_travel_routes.  Handled by the game layer (travel.c);
     * the engine only forwards the id. */
    EVENT_ACTION_JOURNEY_START = 12,
    /* Open the route's supply merchant (travel-demo ROM): arg0 = route
     * index whose supply table prices provisions.  Game layer. */
    EVENT_ACTION_TRAVEL_SUPPLY = 13,
#endif
    /* Remove the engaged static actor from the live static table
     * (in-session despawn; arg0 unused).  The loader's spawn_flag /
     * defeat gates own cross-session absence; this owns the moment
     * the player watches it vanish (unlocked doors).  No-op when the
     * event was not triggered by a static (MAP_ENTER, ACTOR_DEFEATED).
     * Explicit value: identical in every ROM build. */
    EVENT_ACTION_DESPAWN_ACTOR = 14
} EventActionType;

typedef struct {
    EventActionType type;
    uint8_t arg0;   /* DialogueId / StoryFlagId / VariableId / SceneId / ItemId */
    int16_t arg1;   /* value / spawn x / delta / quantity */
    int16_t arg2;   /* spawn y */
} EventAction;

#define MAX_EVENT_ACTIONS 5   /* capped at 5: the AP/quest rows spend the
                              * fifth on AUTOSAVE (quest completes and
                              * pool grants save at once).  Rows stay far
                              * under the banked_copy byte limit. */

typedef struct {
    EventId id;
    EventTriggerType trigger;
    EntityId actor;             /* INTERACT: which actor (0 = any) */
    MapId map;                  /* MAP_ENTER: which map (0 = any) */
    uint8_t cond_count;
    EventCond conds[MAX_EVENT_CONDS];
    uint8_t action_count;
    EventAction actions[MAX_EVENT_ACTIONS];
} EventDefinition;

/* Sentinel meaning "any map" for a MAP_ENTER event target. */
#define EVENT_MAP_ANY 0xFF

/* Register the game's event table.  The engine is generic; the game layer
 * supplies its content table at boot (see src/game/events.c).  `bank`
 * names the MBC5 ROM bank the table lives in (0 = fixed bank 0); a non-zero
 * bank is read through a WRAM scratch copy via banked_copy(), so the banked
 * layout is invisible to callers. */
void event_init(const EventDefinition *table, uint8_t count, uint8_t bank);

/* Resolve the first matching INTERACT event for the given actor and run its
 * actions.  Returns the engage result the screen should act on:
 * ENGAGE_DIALOGUE if a dialogue was started, else ENGAGE_NONE. */
ActorEngageResult event_engage_actor(Game *g, const StaticActorDefinition *actor, MapId map);

/* Resolve the first matching MAP_ENTER event for the map and run it. */
void event_resolve_map_enter(Game *g, MapId to_map);

/* Resolve the first matching ACTOR_DEFEATED event for the defeated actor and
 * run its actions (e.g. quest progress counters, final-boss ending). */
void event_resolve_actor_defeated(Game *g, ActorId actor_id, EntityId entity_id);

#endif /* RPG_EVENT_H */
