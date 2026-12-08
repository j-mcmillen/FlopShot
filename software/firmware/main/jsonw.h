/*
 * FlopShot: a small, bounds-checked JSON line writer and the base64 encoder for the radar samples.
 * Pure code: no hardware access, no allocation. test/run_host_tests.sh tests it on a computer.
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
 * 0.4.0. A string value like jsonw_str(), but the escaped text between the quotes has at most max_chars
 * characters: the text stops before the first character that does not fit. For a bounded line length.
 */
void jsonw_str_cap(jsonw_t *w, const char *text, size_t max_chars);

/*
 * 0.4.0. A number with two decimals; trailing zeros are removed, but one decimal stays: 6.0, 1.5, 12.25.
 * For the setting radar_threshold and its range. |v| must be less than 4.2e7.
 */
void jsonw_fixed2(jsonw_t *w, float v);

/*
 * 0.4.0. A detector value (controller-link.md section 7.7): rounded to 0.01, limited to 0 ... 9999.99, written
 * like jsonw_fixed2(). NaN and negative values give 0.0; +infinity gives 9999.99.
 */
void jsonw_det(jsonw_t *w, float v);
/* The detector value in hundredths: 0 to JSONW_DET_MAX_CENTI. */
uint32_t jsonw_det_centi(float v);
#define JSONW_DET_MAX_CENTI   999999u
/* Most characters of one detector value in JSON: "9999.99". */
#define JSONW_DET_MAX_CHARS   7u
/* Most characters of one int64 number in JSON: "-9223372036854775808". */
#define JSONW_I64_MAX_CHARS   20u
/* Most characters of one uint32 number in JSON: "4294967295". */
#define JSONW_U32_MAX_CHARS   10u

/*
 * A string value: base64 of the samples as little-endian signed 24-bit numbers (3 bytes each, 4 characters
 * each, no padding is necessary). Each sample is limited to the 24-bit range.
 */
void jsonw_s24_b64(jsonw_t *w, const int32_t *samples, size_t n);

/* Length of the base64 text of n samples: 4 characters per sample. */
#define JSONW_S24_B64_LEN(n)  ((n) * 4u)
