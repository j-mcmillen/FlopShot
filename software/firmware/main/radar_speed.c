/*
 * FlopShot radar: club speed, time to the impact and flash periods (issue #286). Pure code, no hardware access.
 * See radar_speed.h.
 * software/firmware/test/radar_speed_replay.py is a copy of the speed and of the time: change the two together.
 */
#include "radar_speed.h"
#include <math.h>
#include "radar_det_v1.h"
#include "strobe_logic.h"

#define BLOCK_US  ((uint64_t)RADAR_BLOCK_US)
#define K_MAX     (V1_FFT_N / 2 - 1)                              /* the largest positive bin */
#define BIN_MPS   (V1_BIN_HZ / RADAR_SPEED_HZ_PER_MPS)            /* 1.16 m/s */

void radar_speed_defaults(radar_speed_params_t *p)
{
    p->direction = -1.0f;
    p->min_mps = 4.0f;
    p->max_mps = 60.0f;
    p->from_us = 10000;
    p->to_us = 30000;
    p->min_ratio = 3.0f;
    p->min_blocks = 2;
}

void radar_speed_start(radar_speed_t *s)
{
    *s = (radar_speed_t){ 0 };
}

/* A bin with its centre in the band. */
static bool in_band(const radar_speed_params_t *p, size_t k)
{
    const float mps = (float)k * BIN_MPS;
    return mps >= p->min_mps && mps <= p->max_mps;
}

bool radar_speed_block(radar_speed_t *s, const radar_speed_params_t *p, const float *power, const float *floor,
                       bool blanked)
{
    const uint64_t start_us = (uint64_t)s->blocks * BLOCK_US;
    const uint64_t end_us = start_us + BLOCK_US;
    if (end_us > p->to_us) {
        return true;                                   /* the window was complete before this block */
    }
    s->blocks++;
    const bool done = end_us + BLOCK_US > p->to_us;    /* the next block does not fit in the window */
    const bool negative = p->direction <= -0.5f;
    if (blanked || power == NULL || floor == NULL || start_us < p->from_us ||
        !(negative || p->direction >= 0.5f)) {
        return done;
    }
    for (size_t k = 1; k <= K_MAX; k++) {
        if (!in_band(p, k)) {
            continue;
        }
        const size_t b = negative ? V1_FFT_N - k : k;
        s->power += power[b];
        s->floor += floor[b];
        s->moment += (power[b] - floor[b]) * (float)k;
    }
    s->used++;
    return done;
}

bool radar_speed_get(const radar_speed_t *s, const radar_speed_params_t *p, float *mps)
{
    *mps = 0.0f;
    if (((uint64_t)s->blocks + 1) * BLOCK_US <= p->to_us || s->used == 0 || s->used < p->min_blocks) {
        return false;
    }
    const float signal = s->power - s->floor;
    /* The comparisons are false for a value that is not a number. */
    if (!(s->power > p->min_ratio * s->floor) || !(signal > 0.0f)) {
        return false;
    }
    const float v = BIN_MPS * s->moment / signal;
    /* A strong signal outside the band has a part of its power in the first or the last bin of the band. */
    size_t first = 0, last = 0;
    for (size_t k = 1; k <= K_MAX; k++) {
        if (in_band(p, k)) {
            first = first == 0 ? k : first;
            last = k;
        }
    }
    if (!(v > ((float)first + 0.5f) * BIN_MPS && v < ((float)last - 0.5f) * BIN_MPS)) {
        return false;
    }
    *mps = v;
    return true;
}

void radar_impact_defaults(radar_impact_params_t *p)
{
    p->a_ms = 7.0f;
    p->b = 676.0f;
    p->min_mps = 4.0f;
    p->max_mps = 60.0f;
    p->min_ms = 30.0f;
    p->max_ms = 180.0f;
}

bool radar_impact_time(const radar_impact_params_t *p, float mps, uint32_t *t_us)
{
    *t_us = 0;
    if (!(mps > 0.0f) || !(mps >= p->min_mps && mps <= p->max_mps)) {
        return false;
    }
    const float ms = p->a_ms + p->b / mps;
    /* The limit of 1 000 000 ms keeps the result in 32 bits for all parameters. */
    if (!(ms >= 0.0f && ms <= 1e6f) || !(ms >= p->min_ms && ms <= p->max_ms)) {
        return false;
    }
    *t_us = (uint32_t)(ms * 1000.0f + 0.5f);
    return true;
}

/* First values. Ball, 0.15.1: a decision of the owner (issue #643). 3500 us comes from synthetic shots with a simple model
 * of the bounce on the mat, and the flight fit: at 2000 us, few images remain after the bounce of a slow ball. No real
 * record has 3500 us. The row of 4400 us keeps the 7 flashes of opt1-t3x4 (flash pattern study). Club: no study.
 * 0.16.0 (issues #690 and #643): the last row, 1500 us for a full swing (a ball of approximately 36 m/s or more). 1500 us is
 * the shortest period that the owner permits; the strobe rules permit it. The row of 2000 us is now only a step between a
 * chip and a full swing. No club speed has a longer club period than before. The club moves 88 mm or less between two club
 * flashes up to 58 m/s. */
const radar_flash_row_t radar_flash_table[RADAR_FLASH_ROWS] = {
    { 8.0f, 8, 8500, 5000 },
    { 10.0f, 7, 4400, 5000 },
    { 25.0f, 8, 3500, 3500 },
    { 30.0f, 8, 2000, 1750 },
    { 60.0f, 8, 1500, 1500 },
};

static bool sequence_ok(uint32_t count, uint32_t width_us, uint32_t period_us)
{
    return strobe_check_sequence(count, width_us, period_us) == NULL &&
           (uint64_t)count * period_us <= STROBE_SEQUENCE_MAX_US;
}

const radar_flash_row_t *radar_flash_select(float club_mps, uint32_t ball_width_us, uint32_t club_count,
                                            uint32_t club_width_us)
{
    if (!(club_mps > 0.0f && club_mps <= radar_flash_table[RADAR_FLASH_ROWS - 1].below_mps)) {
        return NULL;
    }
    size_t r = 0;
    while (r < RADAR_FLASH_ROWS - 1 && club_mps >= radar_flash_table[r].below_mps) {
        r++;
    }
    const radar_flash_row_t *row = &radar_flash_table[r];
    return sequence_ok(row->ball_count, ball_width_us, row->ball_period_us) &&
           (club_count == 0 || sequence_ok(club_count, club_width_us, row->club_period_us)) ? row : NULL;
}
