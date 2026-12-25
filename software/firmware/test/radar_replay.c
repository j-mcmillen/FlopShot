/*
 * FlopShot radar: runs the club detectors (radar_detector.h) on recorded or synthetic I/Q data, on a computer
 * (issue #413). It is the C side of the command flopshot-radar-bench (software/docs/radar-detector-bench.md):
 * software/host/src/flopshot/radarbench/replay.py compiles this file with radar_dsp.c, radar_detector.c and each
 * radar_det_*.c, and starts the program. It is not a part of the firmware.
 *
 *   radar_replay list    writes the list of the detectors and their parameters as JSON to the standard output
 *   radar_replay run     reads one request from the standard input and writes the answer to the standard output
 *
 * One request has the samples of ONE input and MANY runs (detector, parameters, block phase), so that a sweep reads
 * the samples one time. All numbers are little-endian (each computer that this program is for).
 *
 * Request:  replay_head_t; n_blank x double[2] (from_us, to_us); n_runs x replay_run_t;
 *           n_frames x int32[2] (Q, I)
 * Answer:   uint32 ANSWER_MAGIC, uint32 n_runs; then for each run: uint32 n_blocks, uint32 n_det,
 *           n_det x uint32 (index of the block that completes the detection) and, with FLAG_BLOCKS,
 *           n_blocks x replay_block_t
 *
 * Each run starts with a reset detector. Block k has the frames phase + k x 240 to phase + k x 240 + 239. Frames
 * after the last complete block are not used. A block that touches a blank interval is a blanked block: also when
 * only its end is the start of the interval or its start is the end of the interval (the rule of main/blank.c).
 *
 * The program also checks two rules of the interface: the state has a pattern (not zeros) before reset(), so that a
 * detector whose reset() is not complete gives wrong results here, and a detector must not write after its state_size.
 */
#include "radar_detector.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

#define REQUEST_MAGIC  0x51525346u   /* "FSRQ" */
#define ANSWER_MAGIC   0x41525346u   /* "FSRA" */
#define VERSION        1u
#define FLAG_BLOCKS    1u            /* the answer has the result of each block */
#define STATE_PATTERN  0xA5
#define FRAMES_MAX     100000000u    /* limits of a request: a damaged request must not allocate without end */
#define COUNT_MAX      10000000u

typedef struct {
    uint32_t magic, version, flags, n_frames, n_blank, n_runs;
    double first_us;     /* time of frame 0 */
    double fs;           /* sample rate (Hz) */
} replay_head_t;

typedef struct {
    uint32_t detector;   /* index in the list of the detectors */
    uint32_t phase;      /* frame of the start of the first block */
    uint32_t blocks;
    float threshold;
    float extra[RADAR_DET_EXTRA];
} replay_run_t;

typedef struct {
    uint32_t flags;      /* bit 0: detected; bit 1: blanked */
    float value, freq_hz, aux;
} replay_block_t;

_Static_assert(sizeof(replay_head_t) == 40, "the layout of replay.py");
_Static_assert(sizeof(replay_run_t) == 16 + 4 * RADAR_DET_EXTRA, "the layout of replay.py");
_Static_assert(sizeof(replay_block_t) == 16, "the layout of replay.py");

static void fail(const char *text)
{
    fprintf(stderr, "radar_replay: %s\n", text);
    exit(1);
}

static void *get_memory(size_t count, size_t size)
{
    void *p = calloc(count > 0 ? count : 1, size);
    if (p == NULL) {
        fail("not enough memory");
    }
    return p;
}

static void get(void *to, size_t size, size_t count)
{
    if (fread(to, size, count, stdin) != count) {
        fail("the request is too short");
    }
}

static void put(const void *from, size_t size, size_t count)
{
    if (fwrite(from, size, count, stdout) != count) {
        fail("cannot write the answer");
    }
}

static void put_text(const char *s)
{
    putchar('"');
    for (; s != NULL && *s != '\0'; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') {
            putchar('\\');
            putchar(c);
        } else if (c < 0x20) {
            printf("\\u%04x", c);
        } else {
            putchar(c);
        }
    }
    putchar('"');
}

static void list_detectors(void)
{
    printf("{\"block_frames\": %d, \"extra_max\": %d, \"detectors\": [", RADAR_BLOCK_FRAMES, RADAR_DET_EXTRA);
    for (size_t k = 0; k < radar_detector_count(); k++) {
        const radar_detector_t *d = radar_detector_get(k);
        printf("%s\n{\"name\": ", k > 0 ? "," : "");
        put_text(d->name);
        printf(", \"aux_name\": ");
        put_text(d->aux_name);
        printf(", \"state_size\": %lu, \"threshold\": %.9g, \"blocks\": %lu, \"warmup_blocks\": %lu, "
               "\"extra\": [",
               (unsigned long)d->state_size, (double)d->threshold_def, (unsigned long)d->blocks_def,
               (unsigned long)d->warmup_blocks);
        for (size_t e = 0; e < d->n_extra; e++) {
            const radar_det_extra_t *x = &d->extra[e];
            printf("%s\n {\"name\": ", e > 0 ? "," : "");
            put_text(x->name);
            printf(", \"unit\": ");
            put_text(x->unit);
            printf(", \"help\": ");
            put_text(x->help);
            printf(", \"default\": %.9g, \"min\": %.9g, \"max\": %.9g}", (double)x->def, (double)x->min,
                   (double)x->max);
        }
        printf("]}");
    }
    printf("\n]}\n");
}

/* The rule of blank_overlaps() in main/blank.c, with t0 and t1 = the start and the end of the block. */
static bool is_blanked(double t0, double t1, const double *blank, uint32_t n_blank)
{
    for (uint32_t k = 0; k < n_blank; k++) {
        if (t1 >= blank[2 * k] && t0 <= blank[2 * k + 1]) {
            return true;
        }
    }
    return false;
}

static void run_requests(void)
{
    replay_head_t h;
    get(&h, sizeof(h), 1);
    if (h.magic != REQUEST_MAGIC || h.version != VERSION) {
        fail("the request has a wrong format");
    }
    if (!(h.fs > 0.0)) {
        fail("the sample rate is not correct");
    }
    if (h.n_frames > FRAMES_MAX || h.n_blank > COUNT_MAX || h.n_runs > COUNT_MAX) {
        fail("the request is too large");
    }
    double *blank = get_memory(h.n_blank, 2 * sizeof(double));
    get(blank, 2 * sizeof(double), h.n_blank);
    replay_run_t *runs = get_memory(h.n_runs, sizeof(replay_run_t));
    get(runs, sizeof(replay_run_t), h.n_runs);
    int32_t *q = get_memory(h.n_frames, sizeof(int32_t));
    int32_t *i = get_memory(h.n_frames, sizeof(int32_t));
    for (uint32_t k = 0; k < h.n_frames; k++) {
        int32_t frame[2];
        get(frame, sizeof(frame), 1);
        q[k] = frame[0];
        i[k] = frame[1];
    }

    const uint32_t blocks_max = h.n_frames / RADAR_BLOCK_FRAMES;
    uint32_t *det = get_memory(blocks_max, sizeof(uint32_t));
    replay_block_t *out = get_memory(blocks_max, sizeof(replay_block_t));
    radar_det_state_t *state = get_memory(1, sizeof(radar_det_state_t));
    const uint32_t head[2] = { ANSWER_MAGIC, h.n_runs };
    put(head, sizeof(head), 1);

    for (uint32_t r = 0; r < h.n_runs; r++) {
        const replay_run_t *run = &runs[r];
        const radar_detector_t *d = radar_detector_get(run->detector);
        if (d == NULL || run->phase >= RADAR_BLOCK_FRAMES) {
            fail("a run has a wrong detector or a wrong block phase");
        }
        radar_det_params_t p;
        p.threshold = run->threshold;
        p.blocks = run->blocks;
        memcpy(p.extra, run->extra, sizeof(p.extra));
        memset(state, STATE_PATTERN, sizeof(*state));
        d->reset(state);
        uint32_t n_blocks = h.n_frames > run->phase ? (h.n_frames - run->phase) / RADAR_BLOCK_FRAMES : 0;
        uint32_t n_det = 0;
        for (uint32_t b = 0; b < n_blocks; b++) {
            const uint32_t f0 = run->phase + b * RADAR_BLOCK_FRAMES;
            /* First the product: a block edge at a whole microsecond is then exact. */
            const double t0 = h.first_us + (double)f0 * 1e6 / h.fs;
            const double t1 = h.first_us + (double)(f0 + RADAR_BLOCK_FRAMES) * 1e6 / h.fs;
            const bool blanked = is_blanked(t0, t1, blank, h.n_blank);
            radar_det_result_t res;
            d->step(state, &q[f0], &i[f0], RADAR_BLOCK_FRAMES, &p, blanked, &res);
            if (res.detected) {
                det[n_det++] = b;
            }
            out[b].flags = (res.detected ? 1u : 0u) | (blanked ? 2u : 0u);
            out[b].value = res.value;
            out[b].freq_hz = res.freq_hz;
            out[b].aux = res.aux;
        }
        for (size_t k = d->state_size; k < sizeof(*state); k++) {
            if (state->bytes[k] != STATE_PATTERN) {
                fail("a detector wrote after its state_size");
            }
        }
        const uint32_t counts[2] = { n_blocks, n_det };
        put(counts, sizeof(counts), 1);
        put(det, sizeof(uint32_t), n_det);
        if ((h.flags & FLAG_BLOCKS) != 0) {
            put(out, sizeof(replay_block_t), n_blocks);
        }
    }
    free(state);
    free(out);
    free(det);
    free(i);
    free(q);
    free(runs);
    free(blank);
}

int main(int argc, char **argv)
{
    if (argc == 2 && strcmp(argv[1], "list") == 0) {
        list_detectors();
    } else if (argc == 2 && strcmp(argv[1], "run") == 0) {
#ifdef _WIN32
        /* No change of the bytes 0x0A and 0x1A. */
        _setmode(_fileno(stdin), _O_BINARY);
        _setmode(_fileno(stdout), _O_BINARY);
#endif
        run_requests();
    } else {
        fail("use: radar_replay list | radar_replay run");
    }
    if (fflush(stdout) != 0) {
        fail("cannot write the answer");
    }
    return 0;
}
