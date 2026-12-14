#ifndef TRAVEL_PAINT_B16_H
#define TRAVEL_PAINT_B16_H

/* Same-bank (ROM bank 16) paint primitives shared between
 * travel_paint_banked.c (journey screen) and travel_supply_banked.c
 * (voyage board / roadside merchant shop).  Both TUs live in bank 16
 * and call these directly with zero trampoline overhead. */

#include <stdint.h>

extern const uint8_t g_tp_strip_slots[3];

void tp_putc(char ch);
void tp_puts(const char *s);
void tp_put_u16(uint16_t v);
void tp_sync_write(volatile uint8_t *dst, uint8_t tile);
void tp_attr_write(volatile uint8_t *dst, uint8_t attr);
void tp_blank_span(uint8_t x0, uint8_t x1, uint8_t y);
void tp_cell(uint8_t x, uint8_t y, uint8_t idx);
void tp_digit(uint8_t x, uint8_t y, char ch);
void tp_raw_tile(uint8_t x, uint8_t y, uint8_t vram_tile, char mark, uint8_t pal);
void tp_chrome_tiles_load(void);
void tp_text(uint8_t x, uint8_t y, const char *text, uint8_t max_chars);
void tp_line_done(uint8_t y);
void tp_frame_clear(void);
uint8_t tp_wx_icon(uint8_t w);
void tp_strip_load(void);

#endif /* TRAVEL_PAINT_B16_H */
