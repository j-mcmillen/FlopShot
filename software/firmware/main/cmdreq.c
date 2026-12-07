/*
 * FlopShot: requests with a number and the ack text. Pure code. See cmdreq.h.
 */
#include "cmdreq.h"
#include <string.h>

cmdreq_kind_t cmdreq_parse(const char *line, uint32_t *req, const char **cmd)
{
    *req = 0;
    *cmd = NULL;
    if (line[0] != '@') {
        *cmd = line;
        return CMDREQ_PERSON;
    }
    const char *p = line + 1;
    uint32_t v = 0;
    size_t digits = 0;
    while (*p >= '0' && *p <= '9') {
        if (digits == 6) {
            return CMDREQ_BAD;   /* more than 999999 */
        }
        v = v * 10u + (uint32_t)(*p - '0');
        digits++;
        p++;
    }
    if (digits == 0 || v < CMDREQ_REQ_MIN || v > CMDREQ_REQ_MAX) {
        return CMDREQ_BAD;
    }
    if (*p != ' ' && *p != '\0') {
        return CMDREQ_BAD;   /* the number must be followed by a space */
    }
    while (*p == ' ') {
        p++;
    }
    *req = v;
    *cmd = p;
    return CMDREQ_OK;
}

static char clean(char c)
{
    unsigned char u = (unsigned char)c;
    if (c == '\t') {
        return ' ';
    }
    if (c == '\n') {
        return '\n';
    }
    if (u < 0x20 || u > 0x7e) {
        return '?';
    }
    return c;
}

void cmdreq_first_word(const char *cmd, char *out)
{
    size_t n = 0;
    const char *p = cmd;
    while (*p == ' ') {
        p++;
    }
    while (*p != '\0' && *p != ' ' && n < CMDREQ_WORD_MAX) {
        char c = clean(*p);
        out[n++] = (c == '\n') ? '?' : c;
        p++;
    }
    out[n] = '\0';
}

size_t cmdreq_json_chars(char c)
{
    if (c == '"' || c == '\\') {
        return 2;
    }
    if (c == '\n') {
        return 6;   /* \u000a */
    }
    return 1;
}

void cmdreq_text_reset(cmdreq_text_t *t)
{
    t->buf[0] = '\0';
    t->len = 0;
    t->json = 0;
    t->mark = 0;
    t->full = false;
    t->cut = false;
    t->off = false;
}

static bool is_space(char c)
{
    return c == ' ' || c == '\n';
}

void cmdreq_text_append(cmdreq_text_t *t, const char *s, size_t n)
{
    for (size_t k = 0; k < n && !t->cut && !t->off; k++) {
        if (s[k] == '\r') {
            continue;
        }
        char c = clean(s[k]);
        size_t j = cmdreq_json_chars(c);
        if (!t->full && t->len + 1 <= CMDREQ_TEXT_MAX && t->json + j <= CMDREQ_TEXT_JSON_MAX) {
            t->buf[t->len++] = c;
            t->json += j;
            if (t->len + 3 <= CMDREQ_TEXT_MAX && t->json + 3 <= CMDREQ_TEXT_JSON_MAX) {
                t->mark = t->len;
            }
        } else if (is_space(c)) {
            t->full = true;   /* ignored: if only spaces follow, they are trailing */
        } else {
            /* The answer is longer than the limits: keep the longest prefix with room for "...". */
            t->len = t->mark;
            memcpy(t->buf + t->len, "...", 3);
            t->len += 3;
            t->cut = true;
        }
    }
    t->buf[t->len] = '\0';
}

const char *cmdreq_text_finish(cmdreq_text_t *t)
{
    if (t->off) {
        t->len = 0;
    } else if (!t->cut) {
        while (t->len > 0 && is_space(t->buf[t->len - 1])) {
            t->len--;
        }
    }
    t->buf[t->len] = '\0';
    return t->buf;
}
