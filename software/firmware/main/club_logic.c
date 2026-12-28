/*
 * FlopShot shot sequencer: the club flashes of a shot. Pure decisions, see club_logic.h.
 */
#include "club_logic.h"
#include "radar_speed.h"

static int64_t later(int64_t a, int64_t b)
{
    return a > b ? a : b;
}

/* The planned start of the next club flash. It stays on the schedule, but R3 comes first. */
static int64_t next_flash_us(const club_plan_t *p)
{
    int64_t planned = p->first_us + (int64_t)p->given * p->period_us;
    return p->given == 0 ? planned : later(planned, p->last_end_us + STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US);
}

bool club_applies(const settings_t *s, trig_source_t trigger)
{
    return trigger == TRIG_RADAR && (s->club_flash_count > 0 || club_auto_applies(s));
}

bool club_auto_applies(const settings_t *s)
{
    return s->club_auto != 0 && s->radar_detector == 1;
}

bool club_predicts(const settings_t *s)
{
    return s->ball_predict_us > 0 && s->ball_predict_us <= (int64_t)s->mic_wait_ms * 1000;
}

const char *club_wait_warning(const settings_t *s)
{
    if (club_auto_applies(s) &&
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
        .speed_until_us = t_radar_us + CLUB_SPEED_WAIT_US,
        .impact_us = INT64_MIN,
        .ball_count = s->flash_count,
        .ball_period_us = s->flash_period_us,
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

club_act_t club_next(const club_plan_t *p, int64_t now_us, bool stop, bool edge, int64_t edge_us, int64_t *until_us)
{
    *until_us = now_us;
    if (stop) {
        return CLUB_STOP;
    }
    if (p->mic && edge && edge_us <= (p->predict && !p->speed_wait ? p->predict_us : p->deadline_us)) {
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
    if (!p->refused && p->given < p->count) {
        int64_t next = next_flash_us(p);
        if (next <= p->deadline_us && (!p->predict || next < p->predict_us) &&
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
    if (!p->mic) {
        return CLUB_END;   /* no edge can come: no wait after the last club flash */
    }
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

const char *club_end_text(const club_plan_t *p)
{
    return p->mic ? CLUB_TEXT_NO_EDGE : CLUB_TEXT_MIC_OFF;
}
