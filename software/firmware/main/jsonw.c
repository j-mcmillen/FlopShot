/*
 * FlopShot: JSON line writer and base64 encoder. Pure code, no hardware access.
 */
#include "jsonw.h"
#include <stdio.h>
#include <string.h>
#include <inttypes.h>

static void put(jsonw_t *w, const char *text, size_t n)
{
    if (w->overflow) {
        return;
    }
    if (w->len + n + 1 > w->cap) {
        w->overflow = true;
        return;
    }
    memcpy(w->buf + w->len, text, n);
    w->len += n;
    w->buf[w->len] = '\0';
}

static void put_char(jsonw_t *w, char c)
{
    put(w, &c, 1);
}

/* A comma before a value or a key, except after "{" or "[". */
static void sep(jsonw_t *w)
{
    if (w->need_comma) {
        put_char(w, ',');
    }
    w->need_comma = true;
}

void jsonw_init(jsonw_t *w, char *buf, size_t cap)
{
    w->buf = buf;
    w->cap = cap;
    w->len = 0;
    w->overflow = (cap == 0);
    w->need_comma = false;
    if (cap > 0) {
        buf[0] = '\0';
    }
}

void jsonw_raw(jsonw_t *w, const char *text)
{
    put(w, text, strlen(text));
}

void jsonw_begin_obj(jsonw_t *w)
{
    sep(w);
    put_char(w, '{');
    w->need_comma = false;
}

void jsonw_end_obj(jsonw_t *w)
{
    put_char(w, '}');
    w->need_comma = true;
}

void jsonw_begin_arr(jsonw_t *w)
{
    sep(w);
    put_char(w, '[');
    w->need_comma = false;
}

void jsonw_end_arr(jsonw_t *w)
{
    put_char(w, ']');
    w->need_comma = true;
}

void jsonw_key(jsonw_t *w, const char *key)
{
    sep(w);
    put_char(w, '"');
    jsonw_raw(w, key);
    put(w, "\":", 2);
    w->need_comma = false;   /* the value follows without a comma */
}

void jsonw_str(jsonw_t *w, const char *text)
{
    sep(w);
    put_char(w, '"');
    for (const char *p = text; p != NULL && *p != '\0'; p++) {
        unsigned char c = (unsigned char)*p;
        if (c == '"' || c == '\\') {
            char e[2] = { '\\', (char)c };
            put(w, e, 2);
        } else if (c < 0x20) {
            char e[8];
            int n = snprintf(e, sizeof(e), "\\u%04x", c);
            put(w, e, (size_t)n);
        } else {
            put_char(w, (char)c);
        }
    }
    put_char(w, '"');
}

void jsonw_i64(jsonw_t *w, int64_t v)
{
    char t[24];
    int n = snprintf(t, sizeof(t), "%" PRId64, v);
    sep(w);
    put(w, t, (size_t)n);
}

void jsonw_u32(jsonw_t *w, uint32_t v)
{
    char t[12];
    int n = snprintf(t, sizeof(t), "%" PRIu32, v);
    sep(w);
    put(w, t, (size_t)n);
}

void jsonw_bool(jsonw_t *w, bool v)
{
    sep(w);
    jsonw_raw(w, v ? "true" : "false");
}

void jsonw_null(jsonw_t *w)
{
    sep(w);
    jsonw_raw(w, "null");
}

void jsonw_time(jsonw_t *w, int64_t t_us)
{
    if (t_us == INT64_MIN) {
        jsonw_null(w);
    } else {
        jsonw_i64(w, t_us);
    }
}

void jsonw_str_cap(jsonw_t *w, const char *text, size_t max_chars)
{
    sep(w);
    put_char(w, '"');
    size_t used = 0;
    for (const char *p = text; p != NULL && *p != '\0'; p++) {
        unsigned char c = (unsigned char)*p;
        char e[8];
        size_t n;
        if (c == '"' || c == '\\') {
            e[0] = '\\';
            e[1] = (char)c;
            n = 2;
        } else if (c < 0x20) {
            n = (size_t)snprintf(e, sizeof(e), "\\u%04x", c);
        } else {
            e[0] = (char)c;
            n = 1;
        }
        if (used + n > max_chars) {
            break;
        }
        put(w, e, n);
        used += n;
    }
    put_char(w, '"');
}

/* Writes centi / 100 with two decimals, then removes one trailing zero: 600 -> "6.0", 125 -> "1.25". */
static void put_centi(jsonw_t *w, bool negative, uint32_t centi)
{
    char t[24];
    int n = snprintf(t, sizeof(t), "%s%" PRIu32 ".%02" PRIu32, negative ? "-" : "", centi / 100u, centi % 100u);
    if (n > 0 && t[n - 1] == '0') {
        n--;
    }
    sep(w);
    put(w, t, (size_t)n);
}

void jsonw_fixed2(jsonw_t *w, float v)
{
    double d = (double)v;
    bool neg = d < 0.0;
    if (neg) {
        d = -d;
    }
    if (!(d < 4.2e7)) {
        d = 4.2e7;   /* NaN or too large: the limit of the format (not used by the firmware) */
    }
    put_centi(w, neg, (uint32_t)(d * 100.0 + 0.5));
}

uint32_t jsonw_det_centi(float v)
{
    double d = (double)v;
    if (!(d > 0.0)) {
        return 0;   /* NaN, negative or zero */
    }
    if (d >= (double)JSONW_DET_MAX_CENTI / 100.0) {
        return JSONW_DET_MAX_CENTI;
    }
    uint32_t c = (uint32_t)(d * 100.0 + 0.5);
    return c > JSONW_DET_MAX_CENTI ? JSONW_DET_MAX_CENTI : c;
}

void jsonw_det(jsonw_t *w, float v)
{
    put_centi(w, false, jsonw_det_centi(v));
}

static const char B64[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

void jsonw_s24_b64(jsonw_t *w, const int32_t *samples, size_t n)
{
    sep(w);
    put_char(w, '"');
    for (size_t k = 0; k < n && !w->overflow; k++) {
        int32_t v = samples[k];
        if (v > 8388607) v = 8388607;
        if (v < -8388608) v = -8388608;
        uint32_t u = (uint32_t)v & 0xFFFFFFu;
        /* little-endian bytes b0 b1 b2; the base64 group is b0 b1 b2 in this order */
        uint32_t g = ((u & 0xFFu) << 16) | (u & 0xFF00u) | ((u >> 16) & 0xFFu);
        char e[4] = { B64[(g >> 18) & 63], B64[(g >> 12) & 63], B64[(g >> 6) & 63], B64[g & 63] };
        put(w, e, 4);
    }
    put_char(w, '"');
}
