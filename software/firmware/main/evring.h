/*
 * FlopShot: a small ring of time-stamped events (0.4.0, controller-link.md section 7.5).
 * Pure code: no hardware access, no lock, no allocation. test/run_host_tests.sh tests it on a computer.
 *
 * Users: the microphone events (mic.c, written in the interrupt handler), the ignored triggers and the shot
 * starts (shot.c). The owner of each ring protects it with its own lock; readers copy the ring under that lock
 * and call evring_window() on the copy.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define EVRING_N   64u   /* events kept; a power of 2 */
_Static_assert((EVRING_N & (EVRING_N - 1u)) == 0, "EVRING_N must be a power of 2");

typedef struct {
    int64_t t_us[EVRING_N];   /* esp_timer time of each event */
    uint32_t tag[EVRING_N];   /* a value for each event: the source of a trigger, or a shot number */
    uint32_t head;            /* events written since start-up; the newest is at (head - 1) % EVRING_N */
} evring_t;

/* Adds one event; the oldest event is lost when the ring is full. Inline, so the interrupt handler can use it. */
static inline __attribute__((always_inline)) void evring_push(evring_t *r, int64_t t_us, uint32_t tag)
{
    uint32_t k = r->head & (EVRING_N - 1u);
    r->t_us[k] = t_us;
    r->tag[k] = tag;
    r->head = r->head + 1u;
}

/*
 * Copies the events with from_us <= t < to_us, oldest first, into t_out and tag_out (tag_out can be NULL).
 * If more than max events agree, it keeps the newest max events. Returns the number of events copied.
 * The events are in the order of evring_push(); times that go back are not sorted.
 */
uint32_t evring_window(const evring_t *r, int64_t from_us, int64_t to_us, int64_t *t_out, uint32_t *tag_out,
                       uint32_t max);

/*
 * 0.5.0 (review M4): sorts n events by time, the oldest first (insertion sort, stable; n is at most EVRING_N).
 * The pushes of the gated triggers come in the order of the decision, not of the event time.
 */
void evring_sort(int64_t *t, uint32_t *tag, uint32_t n);
