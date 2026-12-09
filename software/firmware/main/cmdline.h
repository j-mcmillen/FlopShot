/*
 * FlopShot console: the line reader, the requests with a number and the ack records (0.4.0,
 * controller-link.md section 7.1).
 *
 * Design
 * - One console task reads the USB Serial/JTAG driver byte by byte. It replaces the esp_console REPL (linenoise);
 *   the commands stay registered with esp_console and run through esp_console_run().
 * - A line that starts with '@' is a request: '@<number> <command>'. The reader does not echo it and prints no
 *   prompt for it. The command runs; then the console task sends one ack record (link_ack). A line without '@'
 *   is a console command for persons: echo, prompt, no ack record.
 * - Command handlers write their answer with cmd_printf(). It prints to the console as printf() does. While a
 *   request runs in the console task, it also appends the text to the ack text (cmdreq.h: at most 1000
 *   characters, cut with "..."). cmd_printf() from another task never goes into an ack.
 * - A handler can add fields to the ack record (cmd_ack_fields), ask for an empty text (cmd_ack_text_off), and
 *   give a function that runs after the ack record (cmd_after_ack; the dump starts there, section 7.6).
 * - ok in the ack: true if the handler returned 0. A refusal returns 1 with "Refused: <reason>".
 *
 * Only the console task calls the functions below, except cmd_printf() (any task).
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "link.h"
#include "cmdreq.h"

/* Starts the console task. Preconditions: link_init() succeeded; esp_console_init() and the commands are done. */
esp_err_t cmdline_start(const char *prompt);

/* printf() for command handlers. See above. */
int cmd_printf(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

/* The request number of the running command, or 0 if it has none. */
uint32_t cmd_request(void);
/* esp_timer time at the end of the received line of the running command. */
int64_t cmd_line_us(void);
/* Extra fields for the ack record of the running request. */
void cmd_ack_fields(link_ack_fields_fn fn);
/* The ack record of the running request gets an empty text. */
void cmd_ack_text_off(void);
/* fn runs in the console task after the ack record (or after the command, if it has no request number). */
void cmd_after_ack(void (*fn)(void));

/*
 * 0.5.0 (controller-link.md section 8.4): a command handler waits for sem, at most ms milliseconds. While it
 * waits, the console reads the received bytes and looks for a 'stop' or 'disarm' line (also '@N stop'). For each
 * one it calls the urgent function at once (cmd_set_urgent). The lines themselves run after the command, as
 * usual, with their ack records. Returns true if sem came. Console task only.
 */
bool cmd_wait(SemaphoreHandle_t sem, uint32_t ms);
/* The function for cmd_wait(): it must disarm at once and must not wait for the link. */
void cmd_set_urgent(void (*fn)(cmdreq_urgent_t kind));
