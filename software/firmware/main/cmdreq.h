/*
 * FlopShot: requests with a number and the text of the ack record (0.4.0, controller-link.md section 7.1).
 * Pure code: no hardware access, no lock, no allocation. test/run_host_tests.sh tests it on a computer.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Longest command line without the line end (section 7.1). */
#define CMDREQ_LINE_MAX      127u
/* Request numbers. */
#define CMDREQ_REQ_MIN       1u
#define CMDREQ_REQ_MAX       999999u
/* The field 'cmd' of the ack record: the first word, at most this many characters. */
#define CMDREQ_WORD_MAX      32u
/* The field 'text' of the ack record: at most this many characters (section 7.1) ... */
#define CMDREQ_TEXT_MAX      1000u
/* ... and at most this many characters after the JSON escapes, so that the line stays below 4000 characters. */
#define CMDREQ_TEXT_JSON_MAX 3000u

typedef enum {
    CMDREQ_PERSON = 0,   /* the line does not start with '@': a console command for persons */
    CMDREQ_OK,           /* '@<number> <command>' with a correct number; the command can be empty */
    CMDREQ_BAD,          /* the line starts with '@', but the number or the space is not correct */
} cmdreq_kind_t;

/*
 * Parses one line. For CMDREQ_OK: *req is the number (1 to 999999) and *cmd points into line, to the command
 * after the spaces. For CMDREQ_PERSON: *cmd is line and *req is 0. For CMDREQ_BAD: *req is 0 and *cmd is NULL.
 */
cmdreq_kind_t cmdreq_parse(const char *line, uint32_t *req, const char **cmd);

/*
 * The first word of a command for the field 'cmd': at most CMDREQ_WORD_MAX characters, printable ASCII only
 * (other bytes become '?'). out must have room for CMDREQ_WORD_MAX + 1 characters.
 */
void cmdreq_first_word(const char *cmd, char *out);

/*
 * The text of one ack record. Append the console answer; then cmdreq_text_finish() gives the text.
 * - Carriage returns are removed. Tabs become spaces. Line feeds stay (JSON: \u000a). Other control bytes and
 *   bytes above 126 become '?'.
 * - Trailing spaces and line feeds are removed.
 * - If the answer has more than CMDREQ_TEXT_MAX characters, or more than CMDREQ_TEXT_JSON_MAX characters after
 *   the JSON escapes, the text is cut and ends with "...". The result then obeys both limits.
 */
typedef struct {
    char buf[CMDREQ_TEXT_MAX + 1];
    size_t len;          /* characters in buf */
    size_t json;         /* JSON characters of buf (escapes included) */
    size_t mark;         /* longest prefix that leaves room for "..." in both limits */
    bool full;           /* a space or a line feed did not fit: only trailing spaces may follow */
    bool cut;
    bool off;            /* the command asked for an empty text (section 7.3) */
} cmdreq_text_t;

void cmdreq_text_reset(cmdreq_text_t *t);
void cmdreq_text_append(cmdreq_text_t *t, const char *s, size_t n);
const char *cmdreq_text_finish(cmdreq_text_t *t);
/* JSON characters of one byte after the sanitising above: 1, 2 for '"' and '\\', 6 for a line feed. */
size_t cmdreq_json_chars(char c);

/*
 * Escape sequences of a terminal (review F7), for example the arrow keys: ESC [ A, ESC [ 1 ; 5 C, ESC O A.
 * The console has no line editing, so it skips them. cmdreq_esc_skip() takes each received byte and returns true
 * if the byte belongs to an escape sequence. A control byte (CR, LF, Ctrl-C, backspace) inside a sequence ends
 * it and is not skipped. Start with a zeroed cmdreq_esc_t.
 */
typedef enum { CMDREQ_ESC_NONE = 0, CMDREQ_ESC_START, CMDREQ_ESC_SEQ } cmdreq_esc_state_t;
typedef struct {
    cmdreq_esc_state_t state;
} cmdreq_esc_t;

bool cmdreq_esc_skip(cmdreq_esc_t *e, char c);

/*
 * 0.5.0: a line that arrives while a command waits ('ball present', controller-link.md section 8.4). The console
 * reads the received bytes during the wait and looks for 'stop' and 'disarm' (also as a request '@N stop'), so
 * that they act at once. raw: the bytes of one line without the line end. The filter is the filter of the line
 * reader (the same code, cmdreq_reader_t below): escape sequences are skipped, backspace removes one character,
 * Ctrl-C clears the line, other control bytes are ignored (also CR and LF in raw). A line longer than 127
 * characters gives NONE (the line reader refuses it).
 */
typedef enum { CMDREQ_URGENT_NONE = 0, CMDREQ_URGENT_STOP, CMDREQ_URGENT_DISARM } cmdreq_urgent_t;
cmdreq_urgent_t cmdreq_urgent(const char *raw, size_t n);

/*
 * The line reader of the console (cmdline.c), as a pure state machine. cmdline.c gives it each received byte and
 * writes what the result asks for. The rules, in this sequence:
 * - LF directly after CR is ignored (CR LF is one line end).
 * - Escape sequences are skipped (cmdreq_esc_skip()).
 * - CR or LF: the line is complete (CMDREQ_READ_LINE).
 * - Backspace (0x08 or 0x7F) removes the last character. It has no effect on an empty line and on a line that is
 *   too long. The echo is "\b \b" (only if the line is echoed and a character was removed).
 * - Ctrl-C (0x03) forgets the line, also a line that is too long. The console writes "^C\n" and the prompt.
 * - Other bytes below 0x20 and bytes above 0x7E are ignored.
 * - The first character of a line decides the echo: a line that starts with '@' (a request) has no echo.
 * - At most CMDREQ_LINE_MAX characters. One more character makes the line "too long": the console refuses it at
 *   its end. The characters after the limit are not kept.
 */
typedef struct {
    char line[CMDREQ_LINE_MAX + 1];   /* the characters; NUL-terminated when CMDREQ_READ_LINE is returned */
    size_t len;                       /* characters in line */
    bool too_long;                    /* more than CMDREQ_LINE_MAX characters arrived */
    bool echo;                        /* the line is echoed (it does not start with '@') */
    bool prev_cr;                     /* the byte before was CR */
    cmdreq_esc_t esc;
} cmdreq_reader_t;

typedef enum {
    CMDREQ_READ_NONE = 0,   /* nothing to write */
    CMDREQ_READ_ECHO,       /* write the received byte */
    CMDREQ_READ_ERASE,      /* write "\b \b" */
    CMDREQ_READ_CANCEL,     /* Ctrl-C: the line is forgotten; write "^C\n" and the prompt */
    CMDREQ_READ_LINE,       /* a line end: line, len, too_long and echo describe the line; then cmdreq_reader_next() */
} cmdreq_read_t;

/* The state at the start of the console: an empty line with echo. */
void cmdreq_reader_init(cmdreq_reader_t *r);
/* One received byte. */
cmdreq_read_t cmdreq_reader_feed(cmdreq_reader_t *r, char c);
/* After the console processed a line (CMDREQ_READ_LINE): a new empty line with echo. prev_cr and the escape state
 * stay. */
void cmdreq_reader_next(cmdreq_reader_t *r);

/*
 * The scan for 'stop' and 'disarm' while a command waits (cmd_wait() in cmdline.c). It takes the received bytes one
 * at a time and keeps the bytes of the current line. CR or LF ends the line: the result is cmdreq_urgent() of the
 * line. Ctrl-C forgets the line. Bytes after CMDREQ_SCAN_MAX in one line are not kept (cmdline.c holds at most
 * CMDREQ_SCAN_MAX unprocessed bytes, so this does not occur there). Start with cmdreq_scan_reset().
 */
#define CMDREQ_SCAN_MAX      512u
typedef struct {
    char acc[CMDREQ_SCAN_MAX];
    size_t n;
} cmdreq_scan_t;

void cmdreq_scan_reset(cmdreq_scan_t *s);
cmdreq_urgent_t cmdreq_scan_byte(cmdreq_scan_t *s, char c);
