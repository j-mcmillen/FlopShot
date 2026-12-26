/*
 * FlopShot: machine records to the computer (link protocol version 3 since 0.5.0).
 * Specification: software/docs/controller-link.md. The record objects come from link_fmt.c (pure).
 *
 * Same USB port as the console. Each record is one line: CR LF, '@', one JSON object, CR LF. The CR LF before
 * the record puts the '@' at the start of a line also after a console prompt.
 * Every line is shorter than LINK_LINE_MAX characters (link_fmt.c has the static asserts).
 *
 * Writes (0.4.0): the line goes to the USB Serial/JTAG driver in pieces with usb_serial_jtag_write_bytes(), not
 * character by character through the VFS. While it writes, the module holds the lock of the stdout stream
 * (flockfile), so console text (printf of any task) cannot come inside a record line.
 *
 * Owner of the line buffer s_line: this module. Protection: one mutex (s_lock), taken for one line at a time.
 * Wait: the mutex is taken with a time-out (LINK_LOCK_WAIT_MS). If the time-out ends, the line is dropped and
 * counted. Thus a caller (for example the strobe monitor task) never waits for long.
 * Write time: at most LINK_WRITE_MS for one line. If the computer does not read the port, the line is dropped;
 * after one dropped line the next lines do not wait for space (as the VFS of ESP-IDF), until a line goes out.
 * The write time counts from the start of write_locked(), so it includes the wait for the stdout stream lock.
 *
 * The missed-shot dump (dump.c) builds its lines in its own buffer, without the lock, and sends them with
 * link_send_bulk(), which has a longer write limit (DUMP_STALL_MS) and reports a stall. After each line it calls
 * link_bulk_pause(), so that the other records do not wait behind a long transfer.
 *
 * 0.4.0 review F1: LINK_LOCK_WAIT_MS (600 ms) is longer than the longest time that one dump line can hold the
 * lock (DUMP_STALL_MS, 500 ms, plus one tick), so a record that waits behind a slow dump line is not dropped.
 * dump.c has the static assert. A dump line never sets the 'stalled' state of the normal records
 * (link_stalled_after() in link_fmt.h). Callers that wait on this lock: the console task (ack, hello,
 * the state record of an extension), the sequencer in SEND (the shot records) and before READY (the state
 * record, sent before the detectors listen), the sequencer after its disarm (state idle) and the strobe monitor
 * after its disarm (fault). 0.5.0: the sequencer also sends the 'watch' start and stop records and the 'state'
 * records of the ball gate, only while the gate is closed (no shot can start then); the bank task sends the
 * 'watch' tick records. 0.8.0: the sequencer sends the 'cal' and 'calframe' records, also only while the gate is
 * closed. No caller waits on it between a trigger and its flashes, and 'stop' and 'disarm'
 * disarm before they write any output. (A command that arrives while the console task sends an ack waits for that
 * ack: at most LINK_LOCK_WAIT_MS + LINK_WRITE_MS. A command that arrives while the console task does an extension of
 * the arm time ('ready', 'ready auto' or 'ready extend' in a normal arm) waits for the 'state' record and then for
 * the ack of the extension, each at most LINK_LOCK_WAIT_MS + LINK_WRITE_MS: 1.6 s together with the values below.
 * This includes a 'stop' or 'disarm' line: only cmd_wait() ('ball present') looks for an urgent 'stop'. The strobe
 * stays armed during this wait.)
 */
#pragma once
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "esp_err.h"
#include "jsonw.h"
#include "link_fmt.h"
#include "shot_record.h"

#define LINK_LOCK_WAIT_MS   600    /* > DUMP_STALL_MS + margin (review F1); static assert in dump.c */
#define LINK_WRITE_MS       200
/* USB Serial/JTAG driver buffers (installed by link_init). */
#define LINK_TX_BUFFER      8192
#define LINK_RX_BUFFER      1024

/* Installs the USB Serial/JTAG driver and points the console streams to it. Call early, one time. */
esp_err_t link_init(void);
/* The random number of this start-up (hello field 'boot'). */
void link_set_boot(uint32_t boot);
uint32_t link_boot(void);

/* 0.9.0: reset is the word of the last reset, failed the set of the parts that did not start (link_part_bit()). */
void link_hello(const char *fw_version, const char *reset, uint32_t failed);
/* 0.5.0: with the fields 'gate' and 'watch' (controller-link.md section 8.5). */
void link_state_ready(const char *mode, uint32_t seconds, link_gate_t gate, bool watch);
/* 0.4.0: fault = true if a fault of the strobe caused the disarm; then reason is the fault message. */
void link_state_idle(const char *reason, bool fault);
void link_fault(const char *text);
/* 0.5.0: the 'watch' records (section 8.5). */
void link_watch_start(int64_t start_us, uint32_t period_us, uint32_t flash_div, uint32_t width_us);
void link_watch_tick(const link_watch_counts_t *c);
void link_watch_stop(const link_watch_counts_t *c, const char *why);

/* 0.8.0: the 'cal' and 'calframe' records (section 11.4, link_fmt.h). */
void link_cal_start(uint32_t cal, uint32_t frames, int64_t start_us, uint32_t count, uint32_t width_us,
                    uint32_t period_us, uint32_t used);
void link_cal_end(uint32_t cal, uint32_t frames, uint32_t flashes, bool complete, const char *reason);
void link_calframe(uint32_t cal, uint32_t frame, uint32_t of, const shot_record_t *r);

/* Extra fields of an ack record (sections 7.2 and 7.3). Called while the line is made. */
typedef void (*link_ack_fields_fn)(jsonw_t *w);
void link_ack(uint32_t req, const char *cmd, bool ok, const char *text, link_ack_fields_fn extra);

/*
 * The shot record, the radar chunks, the detector chunks and the end record. q and i hold rec->radar_n samples
 * (can be NULL if 0). det and det_t hold n_det values and their block start times.
 */
void link_shot(const shot_record_t *rec, const int32_t *q, const int32_t *i, const float *det,
               const int64_t *det_t, uint32_t n_det);

/* Lines dropped because the lock was busy, the line was too long, or the port did not take it. */
uint32_t link_dropped(void);

/* ---- Bulk lines (dump.c) ---- */
typedef enum {
    LINK_SENT = 0,
    LINK_BUSY,      /* the lock stayed busy for lock_wait_ms */
    LINK_STALL,     /* the line took more than stall_ms, or no computer is connected */
    LINK_TOO_LONG,  /* the line did not fit in the buffer (it is not sent) */
} link_result_t;

/* Starts a line in buf (cap characters with the terminating zero): CR LF, '@', '{'. */
void link_line_start(jsonw_t *w, char *buf, size_t cap);
/* Ends the line: '}', CR LF. */
void link_line_finish(jsonw_t *w);
/* Sends a line that link_line_start() / link_line_finish() made. */
link_result_t link_send_bulk(const jsonw_t *w, uint32_t lock_wait_ms, uint32_t stall_ms);
/* Waits (at most max_ms) while other tasks wait for the link lock. */
void link_bulk_pause(uint32_t max_ms);
