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

bool cmdreq_esc_skip(cmdreq_esc_t *e, char c)
{
    unsigned char u = (unsigned char)c;
    switch (e->state) {
    case CMDREQ_ESC_NONE:
        if (u == 0x1b) {
            e->state = CMDREQ_ESC_START;
            return true;
        }
        return false;
    case CMDREQ_ESC_START:
        if (u == '[' || u == 'O') {
            e->state = CMDREQ_ESC_SEQ;      /* CSI (ESC [) or SS3 (ESC O): parameters, then a final byte */
            return true;
        }
        if (u == 0x1b) {
            return true;                    /* a new ESC */
        }
        e->state = CMDREQ_ESC_NONE;
        return u >= 0x20 && u <= 0x7e;      /* ESC and one character (for example Alt+x): both skipped */
    default:
        if (u >= 0x20 && u <= 0x3f) {
            return true;                    /* parameter and intermediate bytes, for example "1;5" */
        }
        if (u >= 0x40 && u <= 0x7e) {
            e->state = CMDREQ_ESC_NONE;     /* the final byte, for example 'A' of an arrow key */
            return true;
        }
        /* A control byte (CR, Ctrl-C, backspace) or a byte above 126 ends the sequence. ESC starts a new one. */
        e->state = (u == 0x1b) ? CMDREQ_ESC_START : CMDREQ_ESC_NONE;
        return u == 0x1b;
    }
}

/*
 * The rules of the line reader after the CR LF rule (cmdreq.h). CR and LF give CMDREQ_READ_LINE and do not change
 * the line. cmdreq_reader_feed() and cmdreq_urgent() use this one function, so the two filters cannot differ.
 */
static cmdreq_read_t edit(cmdreq_reader_t *r, char c)
{
    if (cmdreq_esc_skip(&r->esc, c)) {
        return CMDREQ_READ_NONE;           /* arrow keys and other escape sequences: no line editing (review F7) */
    }
    if (c == '\r' || c == '\n') {
        return CMDREQ_READ_LINE;
    }
    if (c == 0x08 || c == 0x7f) {          /* backspace */
        if (r->len > 0 && !r->too_long) {  /* no effect in a line that is too long */
            r->len--;
            return r->echo ? CMDREQ_READ_ERASE : CMDREQ_READ_NONE;
        }
        return CMDREQ_READ_NONE;
    }
    if (c == 0x03) {                       /* Ctrl-C: forget the line (review F4: also a line that is too long) */
        r->len = 0;
        r->too_long = false;
        r->echo = true;
        return CMDREQ_READ_CANCEL;
    }
    if ((unsigned char)c < 0x20 || (unsigned char)c > 0x7e) {
        return CMDREQ_READ_NONE;           /* other control bytes and non-ASCII bytes are ignored */
    }
    if (r->len == 0 && !r->too_long) {
        r->echo = (c != '@');              /* no echo for a request: console text never starts with '@' */
    }
    if (r->len < CMDREQ_LINE_MAX) {
        r->line[r->len++] = c;
        return r->echo ? CMDREQ_READ_ECHO : CMDREQ_READ_NONE;
    }
    r->too_long = true;                    /* the console refuses the line at its end, unless a Ctrl-C follows */
    return CMDREQ_READ_NONE;
}

void cmdreq_reader_init(cmdreq_reader_t *r)
{
    *r = (cmdreq_reader_t){ .echo = true };
}

cmdreq_read_t cmdreq_reader_feed(cmdreq_reader_t *r, char c)
{
    if (c == '\n' && r->prev_cr) {
        r->prev_cr = false;                /* CR LF: one line end */
        return CMDREQ_READ_NONE;
    }
    r->prev_cr = (c == '\r');
    cmdreq_read_t act = edit(r, c);
    if (act == CMDREQ_READ_LINE) {
        r->line[r->len] = '\0';
    }
    return act;
}

void cmdreq_reader_next(cmdreq_reader_t *r)
{
    r->len = 0;
    r->too_long = false;
    r->echo = true;
}

void cmdreq_scan_reset(cmdreq_scan_t *s)
{
    s->n = 0;
}

cmdreq_urgent_t cmdreq_scan_byte(cmdreq_scan_t *s, char c)
{
    if (c == '\r' || c == '\n') {
        cmdreq_urgent_t kind = cmdreq_urgent(s->acc, s->n);
        s->n = 0;
        return kind;
    }
    if (c == 0x03) {
        s->n = 0;                          /* review F4: Ctrl-C clears the line, as the line reader */
    } else if (s->n < sizeof(s->acc)) {
        s->acc[s->n++] = c;                /* a line over 127 characters gives NONE */
    }
    return CMDREQ_URGENT_NONE;
}

cmdreq_urgent_t cmdreq_urgent(const char *raw, size_t n)
{
    /* The filter of the line reader (edit()). CR and LF in raw are ignored: the line is already complete. */
    cmdreq_reader_t r;
    cmdreq_reader_init(&r);
    for (size_t k = 0; k < n; k++) {
        (void)edit(&r, raw[k]);
    }
    if (r.too_long) {
        return CMDREQ_URGENT_NONE;
    }
    r.line[r.len] = '\0';
    uint32_t req = 0;
    const char *cmd = NULL;
    if (cmdreq_parse(r.line, &req, &cmd) == CMDREQ_BAD || cmd == NULL) {
        return CMDREQ_URGENT_NONE;
    }
    char word[CMDREQ_WORD_MAX + 1];
    cmdreq_first_word(cmd, word);
    if (strcmp(word, "stop") == 0) {
        return CMDREQ_URGENT_STOP;
    }
    if (strcmp(word, "disarm") == 0) {
        return CMDREQ_URGENT_DISARM;
    }
    return CMDREQ_URGENT_NONE;
}
