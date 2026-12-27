/*
 * FlopShot shot sequencer: the club flashes of a shot. Pure decisions, see club_logic.h.
 */
#include "club_logic.h"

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
    return trigger == TRIG_RADAR && s->club_flash_count > 0;
}

bool club_predicts(const settings_t *s)
{
    return s->ball_predict_us > 0 && s->ball_predict_us <= (int64_t)s->mic_wait_ms * 1000;
}

const char *club_wait_warning(const settings_t *s)
{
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
    };
}

club_act_t club_next(const club_plan_t *p, int64_t now_us, bool stop, bool edge, int64_t edge_us, int64_t *until_us)
{
    *until_us = now_us;
    if (stop) {
        return CLUB_STOP;
    }
    if (p->mic && edge && edge_us <= (p->predict ? p->predict_us : p->deadline_us)) {
        return CLUB_BALL;
    }
    if (p->predict && now_us >= p->predict_us) {
        return CLUB_PREDICTED;
    }
    if (now_us > p->deadline_us) {
        return CLUB_END;
    }
    if (!p->refused && p->given < p->count) {
        int64_t next = next_flash_us(p);
        if (next <= p->deadline_us && (!p->predict || next < p->predict_us)) {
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
