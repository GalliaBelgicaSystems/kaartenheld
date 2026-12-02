/* GENERATED from the gear JSON files by tools/screen_compiler/gear_compile.py -- do not hand-edit.
 * Tier counts + per-tier usage and effect params for the bank-11 travel logic.
 * Included once (its own ROM copy); bank 8 reads the shop tables instead. */
#ifndef GEAR_LOGIC_GENERATED_H
#define GEAR_LOGIC_GENERATED_H

#include <stdint.h>

/* boots: CLOTH usage 4, RUBBER usage 2, LEATHER usage 1 */
#define GEAR_BOOTS_TIERS 3
static const uint8_t GEAR_BOOTS_WEAR[3] = {4, 2, 1};
static const uint8_t GEAR_BOOTS_SHAVE_A[3] = {3, 2, 2};
static const uint8_t GEAR_BOOTS_SHAVE_B[3] = {0xFF, 0xFF, 3};

/* umbrella: WOODEN usage 3, CLOTH usage 2, MITHRIL usage 1 */
#define GEAR_UMBRELLA_TIERS 3
static const uint8_t GEAR_UMBRELLA_WEAR[3] = {3, 2, 1};
static const uint8_t GEAR_UMBRELLA_TAXDIV[3] = {2, 0, 0};
static const uint8_t GEAR_UMBRELLA_HUNTMODE[3] = {0, 0, 1};

/* lantern: CANDLE usage 4, OIL usage 2 */
#define GEAR_LANTERN_TIERS 2
static const uint8_t GEAR_LANTERN_WEAR[2] = {4, 2};
static const uint8_t GEAR_LANTERN_BLOWOUT[2] = {1, 0};
static const uint8_t GEAR_LANTERN_CUSHION[2] = {2, 2};

#endif /* GEAR_LOGIC_GENERATED_H */
