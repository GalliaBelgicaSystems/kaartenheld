#ifndef ITEM_SCRATCH_H
#define ITEM_SCRATCH_H

/* Shared WRAM draw scratch owned by item_content_banked.c and shared
 * across the banked item-tab renderers (HERO/QUEST/GEMS/GEAR).  The
 * banked-call trampoline is non-reentrant and only one tab renders
 * at a time. */

#include <stdint.h>

extern volatile uint8_t *s_ic_dst;
extern char *s_ic_buf;
extern uint8_t s_ic_txt_i;
extern uint8_t s_ic_arg_x;
extern uint8_t s_ic_arg_y;
extern uint8_t s_ic_arg_len;
extern const char *s_ic_arg_text;

#endif /* ITEM_SCRATCH_H */
