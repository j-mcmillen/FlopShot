/*
 * FlopShot: ring of time-stamped events. Pure code. See evring.h.
 */
#include "evring.h"

uint32_t evring_window(const evring_t *r, int64_t from_us, int64_t to_us, int64_t *t_out, uint32_t *tag_out,
                       uint32_t max)
{
    uint32_t avail = r->head < EVRING_N ? r->head : EVRING_N;
    uint32_t first = r->head - avail;   /* the oldest event still in the ring */
    /* Count from the newest event back, so that a cap keeps the newest events. */
    uint32_t take = 0;
    uint32_t start = r->head;           /* index of the oldest event that is copied */
    for (uint32_t k = r->head; k != first && take < max;) {
        k--;
        int64_t t = r->t_us[k & (EVRING_N - 1u)];
        if (t >= from_us && t < to_us) {
            take++;
            start = k;
        }
    }
    uint32_t n = 0;
    for (uint32_t k = start; k != r->head && n < take; k++) {
        uint32_t i = k & (EVRING_N - 1u);
        int64_t t = r->t_us[i];
        if (t >= from_us && t < to_us) {
            t_out[n] = t;
            if (tag_out != NULL) {
                tag_out[n] = r->tag[i];
            }
            n++;
        }
    }
    return n;
}

void evring_sort(int64_t *t, uint32_t *tag, uint32_t n)
{
    for (uint32_t i = 1; i < n; i++) {
        int64_t tv = t[i];
        uint32_t gv = tag != NULL ? tag[i] : 0;
        uint32_t j = i;
        while (j > 0 && t[j - 1] > tv) {
            t[j] = t[j - 1];
            if (tag != NULL) tag[j] = tag[j - 1];
            j--;
        }
        t[j] = tv;
        if (tag != NULL) tag[j] = gv;
    }
}

uint32_t evring_split(const int64_t *t, const uint32_t *tag, uint32_t n, int64_t *a_out, uint32_t a_max,
                      int64_t *b_out, uint32_t b_max, uint32_t *n_b)
{
    /* Count each kind, then skip the oldest events of a kind that has more than its maximum. */
    uint32_t na = 0, nb = 0;
    for (uint32_t k = 0; k < n; k++) {
        if (tag[k] == 0) na++; else nb++;
    }
    uint32_t skip_a = na > a_max ? na - a_max : 0;
    uint32_t skip_b = nb > b_max ? nb - b_max : 0;
    uint32_t ia = 0, ib = 0;
    for (uint32_t k = 0; k < n; k++) {
        if (tag[k] == 0) {
            if (skip_a > 0) skip_a--; else a_out[ia++] = t[k];
        } else {
            if (skip_b > 0) skip_b--; else b_out[ib++] = t[k];
        }
    }
    *n_b = ib;
    return ia;
}
