/*
 * The loop club_flashes() of the firmware (shot.c) with an ideal clock, for test_sim_club_plan.py (issue #546). shot.c
 * needs ESP-IDF, so this file repeats the order of its steps. All the decisions are those of club_logic.c. The task is
 * never late here, a flash starts at the time of its call, and the call ends with the flash.
 *
 * Each line of the input is one shot, all numbers separated by spaces. The radar detection is at time 0.
 */
#include <math.h>
#include <stdio.h>
#include "club_logic.h"

#define EDGES_MAX 48

static int64_t s_edges[EDGES_MAX];
static int s_n_edges;

/* The microphone: the first edge at 'from' or later. It stays until mic_after(). */
static bool mic_edge(int64_t now, int64_t *t)
{
    if (s_n_edges == 0 || s_edges[0] > now) return false;
    *t = s_edges[0];
    return true;
}

/* The edges before 'from' are lost. */
static void mic_after(int64_t from)
{
    int k = 0;
    while (k < s_n_edges && s_edges[k] < from) k++;
    for (int i = k; i < s_n_edges; i++) s_edges[i - k] = s_edges[i];
    s_n_edges -= k;
}

static void number(int64_t v)
{
    if (v == INT64_MIN) printf(" -");
    else printf(" %lld", (long long)v);
}

int main(int argc, char **argv)
{
    FILE *f = argc > 1 ? fopen(argv[1], "r") : NULL;
    if (f == NULL) return 2;
    settings_t s = { .camera_sync = 0 };
    long long earliest, speed_at;
    float speed;
    while (fscanf(f, "%u %u %u %u %u", &s.flash_count, &s.flash_width_us, &s.flash_period_us, &s.mic_enable,
                  &s.mic_wait_ms) == 5) {
        long long est_at[EDGES_MAX], est_pass[EDGES_MAX], edge;
        float est_mps[EDGES_MAX];
        int n_est;
        if (fscanf(f, "%u %u %u %u %u %u %d %u %u", &s.club_flash_count, &s.club_flash_period_us, &s.club_delay_us,
                   &s.ball_predict_us, &s.club_auto, &s.impact_margin_us, &s.impact_offset_mm, &s.mic_early_us,
                   &s.radar_detector) != 9) return 3;
        if (fscanf(f, "%lld %lld %f %d", &earliest, &speed_at, &speed, &n_est) != 4 || n_est > EDGES_MAX) return 4;
        for (int i = 0; i < n_est; i++) {
            if (fscanf(f, "%lld %lld %f", &est_at[i], &est_pass[i], &est_mps[i]) != 3) return 5;
        }
        if (fscanf(f, "%d", &s_n_edges) != 1 || s_n_edges > EDGES_MAX) return 6;
        for (int i = 0; i < s_n_edges; i++) {
            if (fscanf(f, "%lld", &edge) != 1) return 7;
            s_edges[i] = edge;
        }

        shot_record_t r = { .set = s };
        r.t_mic_us = r.t_mic_early_us = r.club_pass_us = r.impact_pred_us = INT64_MIN;
        club_plan_t p;
        club_begin(&p, &s, 0, earliest);
        int64_t now = earliest, ball = INT64_MIN, edge_us = INT64_MIN;
        int next_est = 0, start = 0;
        for (bool run = true; run;) {
            bool fresh = false;
            while (next_est < n_est && est_at[next_est] <= now) {
                next_est++;
                fresh = true;
            }
            bool is_edge = mic_edge(now, &edge_us);
            if (p.curve && fresh) {
                club_curve(&p, &s, est_pass[next_est - 1], est_mps[next_est - 1], now);
                club_record(&p, &r);
            }
            if (is_edge && club_edge_early(&p, edge_us)) {
                if (r.mic_early++ == 0) r.t_mic_early_us = edge_us;
                mic_after(now + CLUB_EARLY_HOLDOFF_US);
                continue;
            }
            if (p.curve) {
                if (p.speed_wait && !is_edge && now >= p.speed_until_us) club_speed(&p, &s, 0.0f, now);
            } else if (p.speed_wait && !is_edge) {
                bool known = now >= speed_at;
                if (known || now >= p.speed_until_us) {
                    club_speed(&p, &s, known ? speed : 0.0f, now);
                    club_record(&p, &r);
                }
            }
            int64_t until;
            switch (club_next(&p, now, false, is_edge, edge_us, &until)) {
            case CLUB_WAIT:
                if (next_est < n_est && est_at[next_est] < until) until = est_at[next_est];
                if (!p.curve && p.speed_wait && speed_at < until) until = speed_at;
                if (!is_edge && s_n_edges > 0 && s_edges[0] < until) until = s_edges[0];
                if (until <= now) return 8;   /* the loop would not end */
                now = until;
                break;
            case CLUB_FLASH:
                r.club_flash_us[r.n_club++] = now;
                club_flash_given(&p, now);
                now += s.flash_width_us;
                break;
            case CLUB_BALL:
                mic_after(edge_us + 1);
                r.t_mic_us = edge_us;
                start = 1;
                ball = club_ball_start(&p, now);
                if (p.fast) club_record(&p, &r);
                run = false;
                break;
            case CLUB_PREDICTED:
                start = 2;
                ball = club_ball_start(&p, now);
                run = false;
                break;
            default:
                run = false;
                break;
            }
        }
        /* The estimates that come later: they must not change the plan. */
        for (; start != 0 && next_est < n_est; next_est++) {
            club_curve(&p, &s, est_pass[next_est], est_mps[next_est], est_at[next_est]);
            club_record(&p, &r);
        }
        /* COLLECT: after a predicted start, the next edge until the end of mic_wait_ms. */
        if (start == 2 && s.mic_enable && s_n_edges > 0 && s_edges[0] <= (int64_t)s.mic_wait_ms * 1000) {
            r.t_mic_us = s_edges[0];
        }
        if (r.t_mic_us == INT64_MIN && r.mic_early > 0) r.t_mic_us = r.t_mic_early_us;
        printf("%d", start);
        number(ball);
        number(r.t_mic_us);
        printf(" %u", (unsigned)r.mic_early);
        if (r.club_speed_mps > 0.0f) printf(" %.3f", (double)r.club_speed_mps);
        else printf(" -");
        number(r.club_pass_us);
        number(r.impact_pred_us);
        printf(" %u %u %d", (unsigned)p.ball_count, (unsigned)p.ball_period_us, r.club_fast);
        for (uint32_t k = 0; k < r.n_club; k++) number(r.club_flash_us[k]);
        printf("\n");
    }
    fclose(f);
    return 0;
}
