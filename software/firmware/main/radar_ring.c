/*
 * FlopShot radar: ring buffer readers. Pure code. See radar_ring.h.
 */
#include "radar_ring.h"
#include <string.h>

int64_t rring_us_to_samples_floor(int64_t dt_us)
{
    int64_t a = dt_us * 6;
    return (a >= 0) ? a / 125 : -((-a + 124) / 125);
}

static inline const radar_block_t *blk(const radar_ring_t *r, unsigned idx)
{
    return &r->blocks[idx % r->n_blocks];
}

/* The oldest ring counter that a reader may use while the head is h. */
static unsigned oldest_usable(const radar_ring_t *r, unsigned h)
{
    unsigned keep = r->n_blocks - r->margin;
    unsigned avail = (h < keep) ? h : keep;
    return h - avail;
}

/* True if block idx was not overwritten up to now: the writer has not reached its slot again. */
static bool still_valid(const radar_ring_t *r, unsigned idx)
{
    return r->head(r->ctx) - idx < r->n_blocks;
}

/* The first counter in [lo, h) of a block that ends after sample n_target; h if none. n_first only grows. */
static unsigned first_block(const radar_ring_t *r, unsigned lo, unsigned h, int64_t n_target)
{
    unsigned a = 0, b = h - lo;   /* offsets from lo */
    while (a < b) {
        unsigned m = a + (b - a) / 2;
        if ((int64_t)blk(r, lo + m)->n_first + RADAR_BLOCK_FRAMES > n_target) {
            b = m;
        } else {
            a = m + 1;
        }
    }
    return lo + a;
}

/*
 * The samples of [from_us, to_us) in the running sample count. The newest block gives the relation between the
 * sample count and the time. *n_from can be negative (the window starts before the first sample).
 */
static void plan(const radar_ring_t *r, unsigned h, int64_t from_us, int64_t to_us, int64_t len_max,
                 int64_t *n_from, int64_t *len, int64_t *ref_t, int64_t *ref_n)
{
    const radar_block_t *nb = blk(r, h - 1);
    *ref_t = nb->t_us;
    *ref_n = (int64_t)nb->n_first;
    *n_from = *ref_n + rring_us_to_samples_floor(from_us - *ref_t);
    *len = rring_us_to_samples_floor(to_us - from_us);
    if (*len > len_max) *len = len_max;
}

static int64_t sample_time(int64_t n, int64_t ref_t, int64_t ref_n)
{
    return (n <= ref_n) ? ref_t - radar_sample_offset_us((uint64_t)(ref_n - n))
                        : ref_t + radar_sample_offset_us((uint64_t)(n - ref_n));
}

/*
 * Walks the blocks from 'first' (up to h) that overlap samples [n_from, n_from + len): copies the samples (if q
 * is not NULL), counts the samples found, and keeps the detector values of the blocks fully inside the range.
 * Returns the counter of the last block touched (or 'first' if none).
 */
static unsigned walk(const radar_ring_t *r, unsigned first, unsigned h, int64_t n_from, int64_t len, int32_t *q,
                     int32_t *i, int64_t *found, float *det, int64_t *det_t, uint32_t det_max, uint32_t *det_n)
{
    int64_t n_end = n_from + len;
    unsigned last = first;
    for (unsigned idx = first; idx != h; idx++) {
        const radar_block_t *b = blk(r, idx);
        int64_t b0 = (int64_t)b->n_first;
        if (b0 >= n_end) {
            break;
        }
        last = idx;
        int64_t a = b0 > n_from ? b0 : n_from;
        int64_t e = (b0 + RADAR_BLOCK_FRAMES < n_end) ? b0 + RADAR_BLOCK_FRAMES : n_end;
        if (e > a) {
            if (q != NULL) {
                memcpy(&q[a - n_from], &b->q[a - b0], (size_t)(e - a) * sizeof(int32_t));
                memcpy(&i[a - n_from], &b->i[a - b0], (size_t)(e - a) * sizeof(int32_t));
            }
            *found += e - a;
        }
        if (det != NULL && b0 >= n_from && b0 + RADAR_BLOCK_FRAMES <= n_end && *det_n < det_max) {
            det[*det_n] = b->det;
            det_t[*det_n] = b->t_us;
            (*det_n)++;
        }
    }
    return last;
}

bool rring_copy_window(const radar_ring_t *r, int64_t from_us, int64_t to_us, uint32_t len_max, int32_t *q,
                       int32_t *i, uint32_t *n, int64_t *first_us, uint32_t *missing, float *det, int64_t *det_t,
                       uint32_t det_max, uint32_t *det_n)
{
    *n = 0;
    *missing = 0;
    *det_n = 0;
    if (to_us <= from_us) {
        return false;
    }
    unsigned h = r->head(r->ctx);
    if (h == 0) {
        return false;
    }
    int64_t n_from, len, ref_t, ref_n;
    plan(r, h, from_us, to_us, len_max, &n_from, &len, &ref_t, &ref_n);
    if (n_from < 0 || len <= 0) {
        return false;
    }
    memset(q, 0, (size_t)len * sizeof(int32_t));
    memset(i, 0, (size_t)len * sizeof(int32_t));
    unsigned first = first_block(r, oldest_usable(r, h), h, n_from);
    int64_t copied = 0;
    (void)walk(r, first, h, n_from, len, q, i, &copied, det, det_t, det_max, det_n);
    if (first != h && !still_valid(r, first)) {
        *det_n = 0;
        return false;   /* the writer reached blocks that were copied */
    }
    *n = (uint32_t)len;
    *missing = (uint32_t)(len - copied);
    *first_us = sample_time(n_from, ref_t, ref_n);
    return true;
}

bool rring_span_open(const radar_ring_t *r, int64_t from_us, int64_t to_us, uint32_t n_max, radar_span_t *sp,
                     float *det, int64_t *det_t, uint32_t det_max, uint32_t *det_n)
{
    memset(sp, 0, sizeof(*sp));
    sp->first_us = INT64_MIN;
    *det_n = 0;
    unsigned h = r->head(r->ctx);
    sp->h_end = h;
    sp->cursor = h;
    if (h == 0 || to_us <= from_us) {
        return true;   /* no data: an empty span */
    }
    int64_t n_from, len, ref_t, ref_n;
    plan(r, h, from_us, to_us, n_max, &n_from, &len, &ref_t, &ref_n);
    if (n_from < 0) {
        len += n_from;   /* the window starts before the first sample since start-up */
        n_from = 0;
    }
    if (len <= 0) {
        return true;
    }
    unsigned first = first_block(r, oldest_usable(r, h), h, n_from);
    int64_t found = 0;
    (void)walk(r, first, h, n_from, len, NULL, NULL, &found, det, det_t, det_max, det_n);
    if (first != h && !still_valid(r, first)) {
        *det_n = 0;
        return false;
    }
    sp->cursor = first;
    sp->n_from = (uint64_t)n_from;
    sp->n = (uint32_t)len;
    sp->first_us = sample_time(n_from, ref_t, ref_n);
    sp->missing = (uint32_t)(len - found);
    return true;
}

bool rring_span_read(const radar_ring_t *r, radar_span_t *sp, uint32_t offset, uint32_t cnt, int32_t *q,
                     int32_t *i)
{
    memset(q, 0, (size_t)cnt * sizeof(int32_t));
    memset(i, 0, (size_t)cnt * sizeof(int32_t));
    if (cnt == 0 || sp->n == 0) {
        return true;
    }
    unsigned start = sp->cursor;
    if (start != sp->h_end && r->head(r->ctx) - start > r->n_blocks - r->margin) {
        return false;   /* the writer is too near to the next block that the span needs */
    }
    int64_t found = 0;
    int64_t n0 = (int64_t)sp->n_from + offset;
    unsigned first = first_block(r, start, sp->h_end, n0);
    unsigned last = walk(r, first, sp->h_end, n0, cnt, q, i, &found, NULL, NULL, 0, NULL);
    if (first != sp->h_end && !still_valid(r, first)) {
        return false;
    }
    sp->cursor = last;   /* the next range can start in the same block */
    return true;
}
