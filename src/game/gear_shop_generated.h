/* GENERATED from the gear JSON files by tools/screen_compiler/gear_compile.py -- do not hand-edit.
 * Tier counts + per-tier prices for the bank-8 supply shop.
 * Included once (its own ROM copy); bank 11 reads the logic tables instead. */
#ifndef GEAR_SHOP_GENERATED_H
#define GEAR_SHOP_GENERATED_H

#include "gear_tiers_generated.h"

#include <stdint.h>

/* boots: CLOTH 50G, RUBBER 80G, LEATHER 120G */
static const uint8_t GEAR_BOOTS_PRICE[3] = {50, 80, 120};

/* umbrella: WOODEN 30G, CLOTH 60G, MITHRIL 100G */
static const uint8_t GEAR_UMBRELLA_PRICE[3] = {30, 60, 100};

/* lantern: CANDLE 30G, OIL 60G */
static const uint8_t GEAR_LANTERN_PRICE[2] = {30, 60};

#endif /* GEAR_SHOP_GENERATED_H */
