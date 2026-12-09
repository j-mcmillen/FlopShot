/*
 * FlopShot console: line reader, requests, ack records. See cmdline.h.
 */
#include "cmdline.h"
#include <stdio.h>
#include <stdarg.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "esp_console.h"
#include "esp_timer.h"
#include "driver/usb_serial_jtag.h"
#include "cmdreq.h"

#define TASK_STACK   6144
#define TASK_PRIO    4          /* above the dump task (2): 'stop' and 'disarm' run during a dump */
#define PRINTF_BUF   320

static TaskHandle_t s_task;
static StaticTask_t s_tcb;
static StackType_t s_stack[TASK_STACK];
static const char *s_prompt = "> ";

/* State of the running command. Console task only. */
static uint32_t s_req;
static int64_t s_line_us;
static bool s_capture;
static bool s_nl_pending;    /* a typed command runs before the line end is echoed (review F3) */
static cmdreq_text_t s_text;
static link_ack_fields_fn s_fields;
static void (*s_after)(void);

/*
 * 0.5.0: received bytes that the console did not process yet. The task reads the port into this buffer and feeds
 * the bytes one at a time. cmd_wait() (a command that waits, 'ball present') also reads into it and looks for
 * 'stop' and 'disarm' lines, so that they act during the wait. Console task only.
 */
#define IN_BUF   512
static char s_in[IN_BUF];
static size_t s_in_head;       /* the next byte to feed */
static size_t s_in_len;        /* bytes in s_in */
static void (*s_urgent)(cmdreq_urgent_t kind);

/* Line reader. Console task only. */
static char s_line[CMDREQ_LINE_MAX + 1];
static size_t s_len;
static bool s_too_long;
static bool s_echo;
static bool s_prev_cr;
static cmdreq_esc_t s_esc;

/*
 * Writes the echo of the line end of a typed command, if it is still due. Console task only.
 * Review F3: the console echo can wait for the stdout stream (a dump line holds it for up to 500 ms). The
 * typed command runs first, so 'stop' and 'disarm' disarm before this wait. The first console text of the
 * command writes the line end before it.
 */
static void nl_flush(void)
{
    if (s_nl_pending) {
        s_nl_pending = false;
        fputs("\n", stdout);
    }
}

int cmd_printf(const char *fmt, ...)
{
    char buf[PRINTF_BUF];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    if (n < 0) {
        return n;
    }
    if (xTaskGetCurrentTaskHandle() == s_task) {
        nl_flush();
    }
    if (n < (int)sizeof(buf)) {
        fputs(buf, stdout);
    } else {
        va_start(ap, fmt);   /* longer than the buffer: the console gets all of it */
        vprintf(fmt, ap);
        va_end(ap);
    }
    if (s_capture && xTaskGetCurrentTaskHandle() == s_task) {
        size_t len = (size_t)n < sizeof(buf) - 1 ? (size_t)n : sizeof(buf) - 1;
        cmdreq_text_append(&s_text, buf, len);
    }
    return n;
}

uint32_t cmd_request(void)
{
    return s_req;
}

int64_t cmd_line_us(void)
{
    return s_line_us;
}

void cmd_ack_fields(link_ack_fields_fn fn)
{
    s_fields = fn;
}

void cmd_ack_text_off(void)
{
    s_text.off = true;
}

void cmd_after_ack(void (*fn)(void))
{
    s_after = fn;
}

void cmd_set_urgent(void (*fn)(cmdreq_urgent_t kind))
{
    s_urgent = fn;
}

/* Reads the bytes that the port has now into s_in, without a wait. Moves the unfed bytes to the start first. */
static void in_read_now(size_t *scan)
{
    if (s_in_head > 0) {
        memmove(s_in, s_in + s_in_head, s_in_len - s_in_head);
        s_in_len -= s_in_head;
        *scan -= s_in_head;
        s_in_head = 0;
    }
    if (s_in_len < IN_BUF) {
        int n = usb_serial_jtag_read_bytes(s_in + s_in_len, IN_BUF - s_in_len, 0);
        if (n > 0) {
            s_in_len += (size_t)n;
        }
    }
}

bool cmd_wait(SemaphoreHandle_t sem, uint32_t ms)
{
    /* The bytes after the line of the running command start at s_in_head, at the start of a line. */
    static char acc[IN_BUF];
    size_t acc_n = 0;
    bool acc_over = false;     /* review F4: more raw bytes than acc holds: the line reader also refuses it */
    size_t scan = s_in_head;
    int64_t end = esp_timer_get_time() + (int64_t)ms * 1000;
    for (;;) {
        if (xSemaphoreTake(sem, pdMS_TO_TICKS(2)) == pdTRUE) {
            return true;
        }
        in_read_now(&scan);
        for (; scan < s_in_len; scan++) {
            char c = s_in[scan];
            if (c == '\r' || c == '\n') {
                cmdreq_urgent_t kind = acc_over ? CMDREQ_URGENT_NONE : cmdreq_urgent(acc, acc_n);
                if (kind != CMDREQ_URGENT_NONE && s_urgent != NULL) {
                    s_urgent(kind);   /* at once; the line itself runs later, as usual, with its ack */
                }
                acc_n = 0;
                acc_over = false;
            } else if (c == 0x03) {
                acc_n = 0;            /* review F4: Ctrl-C clears the line, as the line reader */
                acc_over = false;
            } else if (acc_n < sizeof(acc)) {
                acc[acc_n++] = c;
            } else {
                acc_over = true;
            }
        }
        if (esp_timer_get_time() >= end) {
            return xSemaphoreTake(sem, 0) == pdTRUE;
        }
    }
}

static void prompt(void)
{
    fputs(s_prompt, stdout);
    fflush(stdout);
}

/* Runs one command. req = 0: a command for persons. */
static void run(uint32_t req, const char *cmd)
{
    char word[CMDREQ_WORD_MAX + 1];
    cmdreq_first_word(cmd, word);
    s_req = req;
    s_fields = NULL;
    s_after = NULL;
    cmdreq_text_reset(&s_text);
    s_capture = (req != 0);
    int ret = 1;
    esp_err_t err = ESP_ERR_INVALID_ARG;
    if (word[0] == '\0') {
        if (req != 0) cmd_printf("Refused: The request has no command.\n");
    } else {
        if (strcmp(word, "help") == 0) {
            nl_flush();   /* the help command of esp_console writes with printf(), not cmd_printf() */
        }
        err = esp_console_run(cmd, &ret);
        if (err == ESP_ERR_NOT_FOUND) {
            cmd_printf("Refused: The command '%s' is not known. Type 'help'.\n", word);
        } else if (err != ESP_OK) {
            cmd_printf("Refused: The command could not run (error 0x%x).\n", (unsigned)err);
        }
    }
    s_capture = false;
    if (req != 0) {
        bool ok = (err == ESP_OK && ret == 0);
        if (ok && s_fields != NULL) {
            s_text.off = true;   /* extra fields: the text is empty (sections 7.2, 7.3; line length) */
        }
        link_ack(req, word, ok, cmdreq_text_finish(&s_text), ok ? s_fields : NULL);
    }
    if (s_after != NULL) {
        s_after();   /* after the ack record: for example the dump task starts here */
    }
    s_req = 0;
    s_fields = NULL;
    s_after = NULL;
}

/* A complete line arrived. */
static void line_done(void)
{
    s_line_us = esp_timer_get_time();
    s_line[s_len] = '\0';
    bool person = s_echo || s_len == 0;
    uint32_t req = 0;
    const char *cmd = NULL;
    cmdreq_kind_t kind = (s_len == 0) ? CMDREQ_PERSON : cmdreq_parse(s_line, &req, &cmd);
    if (person) {
        /* A typed command runs before the echo of the line end (review F3). Other lines get it now. */
        s_nl_pending = true;
        if (s_too_long || kind != CMDREQ_PERSON || s_len == 0) {
            nl_flush();
        }
    }
    if (s_too_long) {
        if (kind == CMDREQ_OK) {
            link_ack(req, "", false, "Refused: The line is longer than 127 characters.", NULL);
        } else {
            printf("Refused: The line is longer than 127 characters.\n");
        }
    } else if (kind == CMDREQ_BAD) {
        printf("Refused: A request must be '@<number> <command>' with a number from 1 to 999999.\n");
    } else if (kind == CMDREQ_OK) {
        run(req, cmd);
    } else if (s_len > 0) {
        run(0, cmd);
    }
    s_len = 0;
    s_too_long = false;
    s_echo = true;
    if (person) {
        nl_flush();   /* a command with no console text */
        prompt();
    } else {
        fflush(stdout);
    }
}

static void feed(char c)
{
    if (c == '\n' && s_prev_cr) {
        s_prev_cr = false;   /* CR LF: one line end */
        return;
    }
    s_prev_cr = (c == '\r');
    if (cmdreq_esc_skip(&s_esc, c)) {
        return;                     /* arrow keys and other escape sequences: no line editing (review F7) */
    }
    if (c == '\r' || c == '\n') {
        line_done();
        return;
    }
    if (c == 0x08 || c == 0x7f) {   /* backspace */
        if (s_len > 0 && !s_too_long) {
            s_len--;
            if (s_echo) {
                fputs("\b \b", stdout);
                fflush(stdout);
            }
        }
        return;
    }
    if (c == 0x03) {                /* Ctrl-C: forget the line */
        s_len = 0;
        s_too_long = false;
        s_echo = true;
        fputs("^C\n", stdout);
        prompt();
        return;
    }
    if ((unsigned char)c < 0x20 || (unsigned char)c > 0x7e) {
        return;                     /* other control bytes and non-ASCII bytes are ignored */
    }
    if (s_len == 0 && !s_too_long) {
        s_echo = (c != '@');        /* no echo for a request: console text never starts with '@' */
    }
    if (s_len < CMDREQ_LINE_MAX) {
        s_line[s_len++] = c;
        if (s_echo) {
            fputc(c, stdout);
            fflush(stdout);
        }
    } else {
        s_too_long = true;
    }
}

static void task(void *arg)
{
    prompt();
    for (;;) {
        if (s_in_head < s_in_len) {
            char c = s_in[s_in_head++];   /* advance first: a command that waits reads more bytes after this one */
            feed(c);
            continue;
        }
        s_in_head = 0;
        s_in_len = 0;
        int n = usb_serial_jtag_read_bytes(s_in, 64, portMAX_DELAY);
        if (n > 0) {
            s_in_len = (size_t)n;
        }
    }
}

esp_err_t cmdline_start(const char *prompt_text)
{
    if (s_task != NULL) {
        return ESP_ERR_INVALID_STATE;
    }
    s_prompt = prompt_text;
    s_echo = true;
    s_task = xTaskCreateStatic(task, "console", TASK_STACK, NULL, TASK_PRIO, s_stack, &s_tcb);
    return s_task != NULL ? ESP_OK : ESP_FAIL;
}
