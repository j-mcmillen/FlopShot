/*
 * FlopShot shot sequencer: the club flashes of a shot. Pure decisions, see club_logic.h.
 */
#include "club_logic.h"
#include "radar_speed.h"

static int64_t later(int64_t a, int64_t b)
{
    return a > b ? a : b;
}

/* a / b rounded up, b > 0. The division of C rounds a negative result up. */
static int64_t ceil_div(int64_t a, int64_t b)
{
    return a > 0 ? (a + b - 1) / b : a / b;
}

/* The planned start of the next club flash. It stays on the schedule, but R3 comes first. */
static int64_t next_flash_us(const club_plan_t *p)
{
    int64_t planned = p->first_us + (int64_t)p->given * p->period_us;
    return p->given == 0 ? planned : later(planned, p->last_end_us + STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US);
}

/*
 * 0.14.0: the next club flash of the radar curve. The times are k periods before the predicted impact, k = 1, 2, 3 ...,
 * and k is not more than the number of flashes that remain. A time that is a quarter of a period or less in the past
 * still counts (the task is some microseconds late). Two flashes are half a period apart or more: a prediction that moves
 * later must not give two flashes at almost the same position of the club. False: no more club flashes.
 */
static bool curve_flash_us(const club_plan_t *p, int64_t now_us, int64_t *t_us)
{
    int64_t from = later(now_us - p->period_us / 4, p->earliest_us);
    if (p->given > 0) {
        from = later(from, p->last_end_us + STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US);
        from = later(from, p->last_end_us - (int64_t)p->width_us + p->period_us / 2);
    }
    for (uint32_t k = p->count - p->given; k > 0; k--) {
        *t_us = p->impact_us - (int64_t)k * p->period_us;
        if (*t_us >= from) {
            return true;
        }
    }
    return false;
}

bool club_applies(const settings_t *s, trig_source_t trigger)
{
    return trigger == TRIG_RADAR && (s->club_flash_count > 0 || club_auto_applies(s));
}

bool club_auto_applies(const settings_t *s)
{
    return s->club_auto != 0 && s->radar_detector == 1;
}

bool club_curve_applies(const settings_t *s)
{
    return s->club_auto == 2 && club_auto_applies(s);
}

bool club_edge_early(const club_plan_t *p, int64_t edge_us)
{
    return p->curve && !p->fast && p->impact_us != INT64_MIN && edge_us <= p->est_us + CLUB_CURVE_STALE_US &&
           edge_us < p->impact_us - (int64_t)p->mic_early_us;
}

bool club_predicts(const settings_t *s)
{
    return s->ball_predict_us > 0 && s->ball_predict_us <= (int64_t)s->mic_wait_ms * 1000;
}

const char *club_wait_warning(const settings_t *s)
{
    if (club_curve_applies(s)) {
        int64_t latest_us = (int64_t)CLUB_CURVE_PASS_MAX_MS * 1000
                            + ceil_div((int64_t)s->impact_offset_mm * 100000, CLUB_CURVE_CMPS_MIN)
                            + (int64_t)s->impact_margin_us;
        if ((int64_t)s->mic_wait_ms * 1000 < latest_us) {
            return CLUB_TEXT_CURVE_WAIT;
        }
    } else if (club_auto_applies(s) &&
        (int64_t)s->mic_wait_ms * 1000 < (int64_t)CLUB_AUTO_WAIT_MS * 1000 + (int64_t)s->impact_margin_us) {
        return CLUB_TEXT_AUTO_WAIT;
    }
    if (s->club_flash_count == 0 || club_predicts(s)) {
        return NULL;
    }
    int64_t pattern_us = (int64_t)s->club_delay_us + (int64_t)(s->club_flash_count - 1) * s->club_flash_period_us
                         + s->flash_width_us;
    return (int64_t)s->mic_wait_ms * 1000 < pattern_us ? CLUB_TEXT_SHORT_WAIT : NULL;
}

void club_begin(club_plan_t *p, const settings_t *s, int64_t t_radar_us, int64_t earliest_us)
{
    *p = (club_plan_t){
        .count = s->club_flash_count,
        .width_us = s->flash_width_us,
        .period_us = s->club_flash_period_us,
        .mic = s->mic_enable != 0,
        .earliest_us = earliest_us,
        .first_us = later(t_radar_us + (int64_t)s->club_delay_us, earliest_us),
        .deadline_us = t_radar_us + (int64_t)s->mic_wait_ms * 1000,
        .predict = club_predicts(s),
        .predict_us = t_radar_us + (int64_t)s->ball_predict_us,
        .last_end_us = INT64_MIN,
        .t_radar_us = t_radar_us,
        .speed_wait = club_auto_applies(s),
        .speed_until_us = t_radar_us + (club_curve_applies(s) ? CLUB_CURVE_WAIT_US : CLUB_SPEED_WAIT_US),
        .impact_us = INT64_MIN,
        .ball_count = s->flash_count,
        .ball_period_us = s->flash_period_us,
        .curve = club_curve_applies(s),
        .mic_early_us = s->mic_early_us,
        .may_predict = s->ball_predict_us > 0,
        .pass_us = INT64_MIN,
        .flash_count = s->flash_count,
    };
}

void club_speed(club_plan_t *p, const settings_t *s, float mps, int64_t now_us)
{
    p->speed_wait = false;
    p->speed_mps = mps > 0.0f ? mps : 0.0f;
    /* The schedule starts now or later, so that the first two club flashes keep their period. */
    const int64_t earliest = later(p->earliest_us, now_us);
    p->first_us = later(p->first_us, earliest);
    radar_impact_params_t ip;
    uint32_t impact_us;
    radar_impact_defaults(&ip);
    if (!radar_impact_time(&ip, p->speed_mps, &impact_us)) {
        return;
    }
    /* The ratio is only for the table: radar_impact_time() uses the speed of the radar. */
    const float club_mps = RADAR_CLUB_RATIO * p->speed_mps;
    const radar_flash_row_t *row = radar_flash_select(club_mps, p->width_us, p->count, p->width_us);
    if (row == NULL) {
        return;
    }
    p->impact_us = p->t_radar_us + (int64_t)impact_us;
    p->period_us = row->club_period_us;
    p->first_us = later(p->impact_us - (int64_t)p->count * p->period_us, earliest);
    p->ball_count = row->ball_count < s->flash_count ? row->ball_count : s->flash_count;
    p->ball_period_us = row->ball_period_us;
    /* The margin moves only the start of the ball flashes, not the club flashes. As club_predicts(): 0 is off, and no
     * predicted start after the end of the wait. */
    p->predict_us = p->impact_us + (int64_t)s->impact_margin_us;
    p->predict = s->ball_predict_us > 0 && p->predict_us <= p->deadline_us;
}

void club_curve(club_plan_t *p, const settings_t *s, int64_t pass_us, float mps, int64_t now_us)
{
    /* NULL also for a speed that is 0, negative, not a number or too high. */
    const radar_flash_row_t *row = radar_flash_select(RADAR_CLUB_RATIO * mps, p->width_us, p->count, p->width_us);
    if (!p->curve || p->ball_started || row == NULL) {
        return;
    }
    /* 0.15.0: the shot is in the margin after a predicted impact. The edge can come at each moment. */
    p->impact_passed = p->impact_passed || (p->impact_us != INT64_MIN && now_us >= p->impact_us);
    p->speed_wait = false;
    p->speed_mps = mps;
    p->pass_us = pass_us;
    p->est_us = now_us;
    p->fast = mps >= CLUB_CURVE_FAST_CMPS / 100.0f;
    /* mm / (m/s) = ms. The limit prevents an overflow; the fit gives 3.68 m/s or more (CLUB_CURVE_CMPS_MIN). */
    const float offset_us = (float)s->impact_offset_mm * 1000.0f / (mps > 0.1f ? mps : 0.1f);
    p->impact_us = pass_us + (int64_t)(offset_us + (offset_us < 0.0f ? -0.5f : 0.5f));   /* to the nearest microsecond */
    p->period_us = row->club_period_us;
    p->ball_count = row->ball_count < s->flash_count ? row->ball_count : s->flash_count;
    p->ball_period_us = row->ball_period_us;
    p->predict_us = p->impact_us + (int64_t)s->impact_margin_us;
    p->predict = s->ball_predict_us > 0 && p->predict_us <= p->deadline_us;
}

club_act_t club_next(const club_plan_t *p, int64_t now_us, bool stop, bool edge, int64_t edge_us, int64_t *until_us)
{
    *until_us = now_us;
    if (stop) {
        return CLUB_STOP;
    }
    if (p->mic && edge && !club_edge_early(p, edge_us) && edge_us <= (p->predict && !p->speed_wait ? p->predict_us : p->deadline_us)) {
        return CLUB_BALL;
    }
    if (p->speed_wait && now_us <= p->deadline_us) {
        *until_us = p->speed_until_us <= p->deadline_us ? p->speed_until_us : p->deadline_us + 1;
        return CLUB_WAIT;
    }
    if (p->predict && now_us >= p->predict_us) {
        return CLUB_PREDICTED;
    }
    if (now_us > p->deadline_us) {
        return CLUB_END;
    }
    if (!p->refused && !p->impact_passed && p->given < p->count) {
        int64_t next = 0;
        bool more = true;
        if (p->curve && p->impact_us != INT64_MIN) {
            more = curve_flash_us(p, now_us, &next);
        } else {
            next = next_flash_us(p);
        }
        if (more && next <= p->deadline_us && (!p->predict || next < p->predict_us) &&
            (p->impact_us == INT64_MIN || next < p->impact_us)) {
            if (now_us >= next) {
                return CLUB_FLASH;
            }
            *until_us = next;
            return CLUB_WAIT;
        }
    }
    if (p->predict) {
        *until_us = p->predict_us;
        return CLUB_WAIT;
    }
    if (!p->mic && !(p->curve && p->may_predict)) {
        return CLUB_END;   /* no edge can come: no wait after the last club flash */
    }
    /* 0.14.0: also without the microphone, a later estimate of the curve can still give a predicted start in time. */
    *until_us = p->deadline_us + 1;
    return CLUB_WAIT;
}

void club_flash_given(club_plan_t *p, int64_t start_us)
{
    p->given++;
    p->last_end_us = start_us + (int64_t)p->width_us;
}

void club_flash_refused(club_plan_t *p)
{
    p->refused = true;
}

int64_t club_ball_us(const club_plan_t *p, int64_t now_us)
{
    int64_t t = later(now_us, p->earliest_us);
    return p->given == 0 ? t : later(t, p->last_end_us + STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US);
}

int64_t club_ball_start(club_plan_t *p, int64_t now_us)
{
    p->ball_started = true;
    if (p->curve && p->impact_us != INT64_MIN && now_us < p->impact_us - (int64_t)p->mic_early_us && now_us > p->t_radar_us) {
        /* 0.16.0: the fit did not confirm the prediction (club_edge_early()), and the impact came much before it. */
        const float mps = CLUB_FAST_PATH_MM * 1000.0f / (float)(now_us - p->t_radar_us);
        /* A start less than 25.5 ms after the detection gives a speed above the table: then the last row. */
        const float top = radar_flash_table[RADAR_FLASH_ROWS - 1].below_mps, club = RADAR_CLUB_RATIO * mps;
        const radar_flash_row_t *row = radar_flash_select(club < top ? club : top, p->width_us, p->count, p->width_us);
        p->fast = true;
        if (row != NULL && mps > p->speed_mps) {
            p->ball_count = row->ball_count < p->flash_count ? row->ball_count : p->flash_count;
            p->ball_period_us = row->ball_period_us;
        }
    }
    return club_ball_us(p, now_us);
}

void club_record(const club_plan_t *p, shot_record_t *r)
{
    r->club_speed_mps = p->speed_mps;
    r->club_pass_us = p->pass_us;
    r->club_fast = p->fast;
    r->impact_pred_us = p->impact_us;
    if (p->impact_us != INT64_MIN) {
        r->auto_count = p->ball_count;
        r->auto_period_us = p->ball_period_us;
    }
}

const char *club_end_text(const club_plan_t *p)
{
    return p->mic ? CLUB_TEXT_NO_EDGE : CLUB_TEXT_MIC_OFF;
}
