/*
 * FlopShot radar: the interface of a club detector (issue #413). Pure code: no hardware access, no allocation,
 * no lock.
 *
 * A detector gets the radar data block by block and tells when it finds the club. Detection v0 (radar_dsp.h)
 * and each candidate detector have this interface, so that the test bench (software/docs/radar-detector-bench.md)
 * runs them with the same tool. Since 0.11.0 the firmware runs the detector that the setting radar_detector
 * selects through this interface (radar_run.h, radar.c).
 *
 * Rules for each detector:
 *  1. One call of step() is one block of RADAR_BLOCK_FRAMES frames (5 ms). The blocks come in sequence, with no
 *     gap. step() can be called with another n only in a test.
 *  2. The samples are 24-bit values (full scale = 2^23). q[] is the channel Q and i[] is the channel I.
 *     The complex signal is z = Q + jI. In the synthetic data, a reflector that comes nearer to the radar gives
 *     a positive frequency. On the rev N board the sign is the opposite: a club that comes nearer gives a NEGATIVE
 *     frequency (measured on 27 December 2026, issue #413). A detector that uses the direction has a parameter for
 *     the sign.
 *  3. A detection is the result of the block that completes it. Its time is the end of that block. After a
 *     detection the detector starts its count again (it can detect again in a later block).
 *  4. A blanked block (a flash, the start of the clocks) gives no detection. It does not change a noise floor,
 *     and it starts the count of consecutive blocks again.
 *  5. The state is in radar_det_state_t, which the caller owns. A detector does not use static data that
 *     changes. reset() makes the state the same as after power-on.
 *  6. The parameters can change between two blocks. A detector does not keep a copy of them.
 *  7. step() of a block must take much less than 5 ms on the controller (ESP32-S3, single-precision FPU).
 *     Use float, not double.
 *  8. The first blocks after reset() that are not blanked can make the noise floor. The descriptor tells their
 *     number (warmup_blocks). The detector cannot give a detection in these blocks, and it does not count them as
 *     over-blocks: the first possible detection after a reset is at block warmup_blocks + 'blocks', counted from 1.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "radar_dsp.h"

#define RADAR_DET_EXTRA      6       /* largest number of extra parameters of a detector */
#define RADAR_DET_STATE_MAX  8192    /* bytes: largest state of a detector */

/* The storage of the state of one detector. The caller gives it; a detector casts it to its own type. */
typedef union {
    max_align_t align;
    uint8_t bytes[RADAR_DET_STATE_MAX];
} radar_det_state_t;

/*
 * The parameters of one step. 'threshold' and 'blocks' are the firmware settings radar_threshold and
 * radar_blocks. Each detector tells what they mean for it; 'blocks' is always a number of consecutive 5 ms
 * blocks. extra[k] is the parameter that the detector describes in extra[k] of its descriptor.
 */
typedef struct {
    float threshold;
    uint32_t blocks;
    float extra[RADAR_DET_EXTRA];
} radar_det_params_t;

/* The description of one extra parameter. */
typedef struct {
    const char *name;    /* lower case, digits and '_': the name in the tool, for example "min_hz" */
    const char *unit;    /* "" if the parameter has no unit */
    const char *help;
    float def;           /* default (a first value) */
    float min;
    float max;
} radar_det_extra_t;

/* The result of one block. A detector sets each field in each call. */
typedef struct {
    bool detected;       /* true: this block completes a detection */
    float value;         /* the value that the detector compares with 'threshold'; 0 if it has none (blanked
                            block, or no noise floor yet) */
    float freq_hz;       /* the frequency that the detector found in this block, with its sign (positive: the
                            reflector comes nearer, in the convention of rule 2); 0 if it measures no frequency */
    float aux;           /* one more value for the reports; the descriptor tells its meaning; else 0 */
} radar_det_result_t;

typedef struct {
    const char *name;                 /* "v0", "v1" */
    const char *aux_name;             /* the meaning of radar_det_result_t.aux, "" if not used */
    size_t state_size;                /* bytes that the detector uses in radar_det_state_t */
    size_t n_extra;                   /* 0 to RADAR_DET_EXTRA */
    const radar_det_extra_t *extra;   /* n_extra entries; NULL if n_extra is 0 */
    float threshold_def;              /* default of 'threshold' for this detector (a first value) */
    uint32_t blocks_def;              /* default of 'blocks' for this detector (a first value) */
    uint32_t warmup_blocks;           /* blocks after reset() in which the detector cannot detect (rule 8) */
    void (*reset)(radar_det_state_t *s);
    void (*step)(radar_det_state_t *s, const int32_t *q, const int32_t *i, size_t n,
                 const radar_det_params_t *p, bool blanked, radar_det_result_t *out);
} radar_detector_t;

/* Sets threshold, blocks and each extra parameter to the defaults of the detector (unused extra: 0). */
void radar_detector_defaults(const radar_detector_t *det, radar_det_params_t *p);

/* The list of the detectors. radar_detector_get(0) is v0. */
size_t radar_detector_count(void);
const radar_detector_t *radar_detector_get(size_t k);      /* NULL if k is too large */
const radar_detector_t *radar_detector_find(const char *name);   /* NULL if no detector has this name */

/* Detection v0 of radar_dsp.h behind this interface: the same floating-point operations in the same sequence as
 * radar.c (radar_block_stats, radar_det_value, then radar_det_step). No extra parameter. */
extern const radar_detector_t radar_detector_v0;
