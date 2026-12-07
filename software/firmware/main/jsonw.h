/*
 * FlopShot: a small, bounds-checked JSON line writer and the base64 encoder for the radar samples.
 * Pure code: no hardware access, no allocation. A later version can test it on a computer.
 *
 * Every function appends to the buffer. If the text does not fit, the writer sets 'overflow' and writes nothing
 * more; the caller must then drop the line. The buffer always holds a terminating zero.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
    char *buf;
    size_t cap;        /* size of buf, including the terminating zero */
    size_t len;
    bool overflow;
    bool need_comma;   /* true after a value inside an object or an array */
} jsonw_t;

void jsonw_init(jsonw_t *w, char *buf, size_t cap);
void jsonw_raw(jsonw_t *w, const char *text);          /* appends text as it is */
void jsonw_begin_obj(jsonw_t *w);                      /* "{" */
void jsonw_end_obj(jsonw_t *w);                        /* "}" */
void jsonw_key(jsonw_t *w, const char *key);           /* ,"key": (key must need no escape) */
void jsonw_begin_arr(jsonw_t *w);                      /* "[" */
void jsonw_end_arr(jsonw_t *w);                        /* "]" */
void jsonw_str(jsonw_t *w, const char *text);          /* a string value, escaped; control characters as \uXXXX */
void jsonw_i64(jsonw_t *w, int64_t v);
void jsonw_u32(jsonw_t *w, uint32_t v);
void jsonw_bool(jsonw_t *w, bool v);
void jsonw_null(jsonw_t *w);
/* An esp_timer time, or null if t == INT64_MIN (the event did not occur). */
void jsonw_time(jsonw_t *w, int64_t t_us);

/*
 * A string value: base64 of the samples as little-endian signed 24-bit numbers (3 bytes each, 4 characters
 * each, no padding is necessary). Each sample is limited to the 24-bit range.
 */
void jsonw_s24_b64(jsonw_t *w, const int32_t *samples, size_t n);

/* Length of the base64 text of n samples: 4 characters per sample. */
#define JSONW_S24_B64_LEN(n)  ((n) * 4u)
