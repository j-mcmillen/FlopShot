/*
 * Host test stub of the ESP-IDF header hal/rmt_types.h: only rmt_symbol_word_t, with the same layout as
 * ESP-IDF 5.5 (components/hal/include/hal/rmt_types.h).
 */
#pragma once
#include <stdint.h>

typedef union {
    struct {
        uint16_t duration0 : 15;
        uint16_t level0 : 1;
        uint16_t duration1 : 15;
        uint16_t level1 : 1;
    };
    uint32_t val;
} rmt_symbol_word_t;
