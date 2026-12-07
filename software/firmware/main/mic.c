/*
 * FlopShot microphone trigger. See mic.h.
 */
#include "mic.h"
#include "esp_attr.h"
#include "esp_timer.h"
#include "driver/gpio.h"
#include "hal/gpio_ll.h"
#include "soc/gpio_struct.h"
#include "board.h"
#include "blank.h"

static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static bool s_enabled;
static int64_t s_edge_us = INT64_MIN;
static int64_t s_blank_until_us;
static TaskHandle_t s_task;
static uint32_t s_bit;
static mic_stats_t s_st;

/* Minimum work: read the time, check the blanking, keep the first edge, notify the sequencer. */
static void IRAM_ATTR mic_isr(void *arg)
{
    int64_t now = esp_timer_get_time();
    BaseType_t woken = pdFALSE;
    bool notify = false;
    portENTER_CRITICAL_ISR(&s_mux);
    s_st.edges++;
    if (!s_enabled) {
        gpio_ll_intr_disable(&GPIO, PIN_MIC_TRIG_N);
    } else if (now < s_blank_until_us || blank_overlaps(now, now)) {
        s_st.blanked++;
    } else {
        s_edge_us = now;
        s_enabled = false;
        s_st.captures++;
        gpio_ll_intr_disable(&GPIO, PIN_MIC_TRIG_N);   /* ignore the pin until mic_enable() */
        notify = (s_task != NULL);
    }
    TaskHandle_t task = s_task;
    uint32_t bit = s_bit;
    portEXIT_CRITICAL_ISR(&s_mux);
    if (notify) {
        xTaskNotifyFromISR(task, bit, eSetBits, &woken);
    }
    if (woken == pdTRUE) {
        portYIELD_FROM_ISR();
    }
}

esp_err_t mic_init(void)
{
    s_blank_until_us = esp_timer_get_time() + MIC_START_BLANK_US;
    /* No change of direction or pull: GPIO18 is an input with no pull (board_pins_safe). */
    esp_err_t err = gpio_install_isr_service(0);
    if (err == ESP_ERR_INVALID_STATE) err = ESP_OK;   /* already installed */
    if (err == ESP_OK) err = gpio_set_intr_type(PIN_MIC_TRIG_N, GPIO_INTR_NEGEDGE);
    if (err == ESP_OK) err = gpio_isr_handler_add(PIN_MIC_TRIG_N, mic_isr, NULL);
    if (err == ESP_OK) err = gpio_intr_disable(PIN_MIC_TRIG_N);   /* on with mic_enable() */
    return err;
}

void mic_set_notify(TaskHandle_t task, uint32_t bit)
{
    portENTER_CRITICAL(&s_mux);
    s_task = task;
    s_bit = bit;
    portEXIT_CRITICAL(&s_mux);
}

void mic_enable(void)
{
    portENTER_CRITICAL(&s_mux);
    s_edge_us = INT64_MIN;
    s_enabled = true;
    s_st.enabled = true;
    portEXIT_CRITICAL(&s_mux);
    gpio_intr_enable(PIN_MIC_TRIG_N);
}

void mic_disable(void)
{
    gpio_intr_disable(PIN_MIC_TRIG_N);
    portENTER_CRITICAL(&s_mux);
    s_enabled = false;
    s_st.enabled = false;
    portEXIT_CRITICAL(&s_mux);
}

int64_t mic_edge_us(void)
{
    portENTER_CRITICAL(&s_mux);
    int64_t t = s_edge_us;
    portEXIT_CRITICAL(&s_mux);
    return t;
}

void mic_get_stats(mic_stats_t *st)
{
    portENTER_CRITICAL(&s_mux);
    *st = s_st;
    st->enabled = s_enabled;
    portEXIT_CRITICAL(&s_mux);
}
