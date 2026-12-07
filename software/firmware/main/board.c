#include <stdio.h>
#include "board.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"

static void output_low(gpio_num_t pin)
{
    gpio_set_level(pin, 0);                       /* the level first: no high pulse when the pin becomes an output */
    gpio_set_direction(pin, GPIO_MODE_INPUT_OUTPUT);
    gpio_set_pull_mode(pin, GPIO_FLOATING);
    gpio_set_level(pin, 0);
}

static void input_no_pull(gpio_num_t pin)
{
    gpio_set_direction(pin, GPIO_MODE_INPUT);
    gpio_set_pull_mode(pin, GPIO_FLOATING);
}

void board_pins_safe(void)
{
    /* The flash command goes low before ARM. ARM must never go high while the flash command is high. */
    output_low(PIN_FLASH);
    output_low(PIN_ARM);
    output_low(PIN_FSIN_A);
    output_low(PIN_FSIN_B);
    output_low(PIN_I2S_BCLK);
    output_low(PIN_I2S_WS);
    output_low(PIN_I2S_MCLK);
    /* These pins must always be inputs. The board drives them. */
    input_no_pull(PIN_I2S_DIN);
    input_no_pull(PIN_MIC_TRIG_N);
    input_no_pull(PIN_STB_A);
    input_no_pull(PIN_STB_B);
    input_no_pull(PIN_DEBUG_12);
    input_no_pull(PIN_DEBUG_13);
    input_no_pull(PIN_DEBUG_14);
}

void board_print_pins(void)
{
    static const struct { gpio_num_t pin; const char *name; const char *dir; } pins[] = {
        { PIN_FLASH, "FLASH_MCU", "output" },   { PIN_ARM, "ARM_MCU", "output" },
        { PIN_FSIN_A, "FSIN_A_CMD", "output" }, { PIN_FSIN_B, "FSIN_B_CMD", "output" },
        { PIN_I2S_BCLK, "I2S_BCLK", "output" }, { PIN_I2S_WS, "I2S_WS", "output" },
        { PIN_I2S_MCLK, "MCLK_MCU", "output" }, { PIN_I2S_DIN, "I2S_DIN", "input" },
        { PIN_STB_A, "STB_A", "input" },        { PIN_STB_B, "STB_B", "input" },
        { PIN_MIC_TRIG_N, "MIC_TRIG_N", "input" },
        { PIN_DEBUG_12, "IO12", "input" },      { PIN_DEBUG_13, "IO13", "input" }, { PIN_DEBUG_14, "IO14", "input" },
    };
    printf("pin     signal       direction  level\n");
    for (size_t i = 0; i < sizeof(pins) / sizeof(pins[0]); i++) {
        printf("GPIO%-3d %-12s %-10s %d\n", pins[i].pin, pins[i].name, pins[i].dir, gpio_get_level(pins[i].pin));
    }
    printf("An input with no connection can show 0 or 1.\n");
}

esp_err_t board_read_vbank_pin_mv(int *millivolts)
{
    adc_oneshot_unit_handle_t unit;
    adc_oneshot_unit_init_cfg_t unit_cfg = { .unit_id = ADC_UNIT_1 };
    esp_err_t err = adc_oneshot_new_unit(&unit_cfg, &unit);
    if (err != ESP_OK) return err;
    adc_oneshot_chan_cfg_t chan_cfg = { .atten = ADC_ATTEN_DB_12, .bitwidth = ADC_BITWIDTH_DEFAULT };
    err = adc_oneshot_config_channel(unit, ADC_CHANNEL_9, &chan_cfg);
    adc_cali_handle_t cali = NULL;
    if (err == ESP_OK) {
        adc_cali_curve_fitting_config_t cali_cfg = { .unit_id = ADC_UNIT_1, .chan = ADC_CHANNEL_9,
                                                     .atten = ADC_ATTEN_DB_12, .bitwidth = ADC_BITWIDTH_DEFAULT };
        err = adc_cali_create_scheme_curve_fitting(&cali_cfg, &cali);
    }
    if (err == ESP_OK) {
        long sum = 0;
        const int samples = 64;
        for (int i = 0; i < samples && err == ESP_OK; i++) {
            int raw, mv;
            err = adc_oneshot_read(unit, ADC_CHANNEL_9, &raw);
            if (err == ESP_OK) err = adc_cali_raw_to_voltage(cali, raw, &mv);
            sum += mv;
        }
        if (err == ESP_OK) *millivolts = (int)(sum / samples);
    }
    if (cali) adc_cali_delete_scheme_curve_fitting(cali);
    adc_oneshot_del_unit(unit);
    return err;
}
