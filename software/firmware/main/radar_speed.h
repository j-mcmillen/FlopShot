/*
 * FlopShot radar: the club speed after a detection, the time to the impact and the flash periods (issue #286).
 * Pure code: no hardware access, no allocation, no lock.
 *
 * Since 0.13.0 the firmware uses it with the setting club_auto 1 (radar_run.c, club_logic.c). NOBODY RAN IT ON
 * HARDWARE. All values are FIRST VALUES. The values of the speed and of the time come from 19 ball hits of one person with short swings (software/docs/radar-detector-bench.md, section 10).
 *
 * Method of the speed:
 *  1. The input is the power spectrum P[k] of each 5 ms block and the noise floor F[k], as detector v1 makes them
 *     (radar_det_v1.h: 256 bins of 187.5 Hz; k > 128 are the negative frequencies). The block that completes the
 *     detection is block 0. It is not an input: the first input is the block after it.
 *  2. A block counts if it is complete in the window from_us to to_us after the end of block 0, and if it is not
 *     blanked. The first values give 4 blocks: 10 ms to 30 ms.
 *  3. In these blocks, for the bins of the approaching side from min_mps to max_mps:
 *     speed = sum of (P - F) x v / sum of (P - F). The noise floor is subtracted with its sign: with a weak
 *     signal, noise alone would move the mean to the middle of the band (32 m/s).
 *  4. There is no value if fewer than min_blocks blocks count, or if (sum of P) is not more than min_ratio x
 *     (sum of F), or if the result is in the first or the last bin of the band (less than half a bin from the
 *     centre of that bin, or outside it). A strong signal outside the band has a part of its power in these bins:
 *     without this rule a tone of 3.0 m/s gives 4.67 m/s. With the first values, the band has the bins 4 to 51, and
 *     the result is more than 5.24 m/s and less than 58.8 m/s.
 *
 * The speed is the speed along the line of sight of the radar, 10 ms to 30 ms after the detection. IT IS NOT THE
 * SPEED OF THE CLUB AT THE IMPACT: that speed is higher.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define RADAR_SPEED_HZ_PER_MPS   161.0f     /* 24.125 GHz: 161 Hz is 1 m/s along the line of sight */

typedef struct {
    float direction;       /* the sign of an approaching reflector, as in v1: -0.5 or less: the negative frequencies
                              (measured on the rev N board); 0.5 or more: the positive. Between them: no value. */
    float min_mps;         /* the band */
    float max_mps;
    uint32_t from_us;      /* the window, from the end of the block that completes the detection */
    uint32_t to_us;
    float min_ratio;       /* the smallest power, as a multiple of the noise floor in the same bins */
    uint32_t min_blocks;   /* the smallest number of blocks that count */
} radar_speed_params_t;

/* The state of one measurement. The caller owns it. */
typedef struct {
    uint32_t blocks;       /* blocks since the detection, also the blanked blocks */
    uint32_t used;         /* blocks that count */
    float power;           /* sum of P */
    float floor;           /* sum of F */
    float moment;          /* sum of (P - F) x bin number */
} radar_speed_t;

/* direction -1, 4 to 60 m/s, 10 ms to 30 ms, 3 x the floor, 2 blocks. */
void radar_speed_defaults(radar_speed_params_t *p);

/* Starts a new measurement. CALL IT ONLY AT THE FIRST DETECTION OF A SWING. Ignore the later detections of the same
 * swing until the shot ends. Detector v1 sets its count to 0 after a detection, thus it detects again each 15 ms in the
 * same swing (4 to 6 detections for each of the 19 hits), and the window needs 30 ms. With a new start at each
 * detection, the value comes 75 ms to 105 ms after the first detection. The impact is at 53 ms to 101 ms. */
void radar_speed_start(radar_speed_t *s);

/* The next block of 5 ms. power and floor have V1_FFT_N values. A blanked block, or a block with a NULL pointer,
 * takes its time in the window but does not count. Return: true when the window is complete. */
bool radar_speed_block(radar_speed_t *s, const radar_speed_params_t *p, const float *power, const float *floor,
                       bool blanked);

/* The speed in m/s. false: no value (also before the window is complete), and *mps is 0. */
bool radar_speed_get(const radar_speed_t *s, const radar_speed_params_t *p, float *mps);

/* The time from the detection to the impact: t = a + b / speed. */
typedef struct {
    float a_ms;                  /* a and b are not the fit of the method of this file: see section 10.2 of the */
    float b;                     /* bench document. b: ms x m/s */
    float min_mps, max_mps;      /* a speed outside these limits gives no value */
    float min_ms, max_ms;        /* a time outside these limits gives no value */
} radar_impact_params_t;

/* a 7, b 676, 4 to 60 m/s, 30 to 180 ms. The speed is known 30 ms after the detection: a time below 30 ms would be
 * in the past. Thus a speed of more than 29.4 m/s gives no value with these parameters. */
void radar_impact_defaults(radar_impact_params_t *p);

/* false: no value, and *t_us is 0. t_us starts at the end of the block that completes the detection. */
bool radar_impact_time(const radar_impact_params_t *p, float mps, uint32_t *t_us);

/*
 * 0.13.0: the speed of the club at the impact = this ratio x the value of radar_speed_get(). The flash table needs the
 * speed at the impact, and the speed of the radar is lower (radar-detector-bench.md, section 10.4). ROUGH FIRST VALUE,
 * NOT A MEASUREMENT: the normal swings of the bench had 13 m/s on the radar and balls of 25 to 29 m/s (rough, issue
 * #286). With a ball speed of 1.2 to 1.3 x the club speed, the club had 19 to 24 m/s: 1.5 to 1.9 x the radar speed. The
 * time to the impact does not use the ratio.
 */
#define RADAR_CLUB_RATIO   1.7f

/* One row of the flash table: for a club speed below below_mps (and not below the row before it). */
typedef struct {
    float below_mps;             /* the last row also includes its limit */
    uint32_t ball_count;
    uint32_t ball_period_us;
    uint32_t club_period_us;
} radar_flash_row_t;

#define RADAR_FLASH_ROWS 3
extern const radar_flash_row_t radar_flash_table[RADAR_FLASH_ROWS];

/*
 * The row for a club speed. club_mps is the speed of the CLUB AT THE IMPACT, as in the study of the table
 * (software/docs/vision-flash-pattern-study.md, opt1-t3x4), not the value of radar_speed_get().
 * NULL: no value. This is the result for a speed that is 0 or less, above the last limit or not a number, and
 * also if the ball flashes or the club flashes would not obey the limits of strobe_check_sequence() and
 * count x period <= 500 ms. The caller then uses its settings, never the slowest row.
 * club_count 0: no club flashes. The function then does not check the club flashes (club_width_us has no effect) and
 * gives the row for the ball flashes.
 */
const radar_flash_row_t *radar_flash_select(float club_mps, uint32_t ball_width_us, uint32_t club_count,
                                            uint32_t club_width_us);
