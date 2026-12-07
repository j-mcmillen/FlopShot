/*
 * FlopShot: machine records to the computer (link protocol version 2).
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
 *
 * The missed-shot dump (dump.c) builds its lines in its own buffer, without the lock, and sends them with
 * link_send_bulk(), which has a longer write limit and reports a stall. After each line it calls
 * link_bulk_pause(), so that the other records do not wait behind a long transfer.
 */
#pragma once
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "esp_err.h"
#include "jsonw.h"
#include "link_fmt.h"
#include "shot_record.h"

#define LINK_LOCK_WAIT_MS   200
#define LINK_WRITE_MS       200
/* USB Serial/JTAG driver buffers (installed by link_init). */
#define LINK_TX_BUFFER      8192
#define LINK_RX_BUFFER      1024

/* Installs the USB Serial/JTAG driver and points the console streams to it. Call early, one time. */
esp_err_t link_init(void);
/* The random number of this start-up (hello field 'boot'). */
void link_set_boot(uint32_t boot);
uint32_t link_boot(void);

void link_hello(const char *fw_version);
void link_state_ready(const char *mode, uint32_t seconds);
/* 0.4.0: fault = true if a fault of the strobe caused the disarm; then reason is the fault message. */
void link_state_idle(const char *reason, bool fault);
void link_fault(const char *text);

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
