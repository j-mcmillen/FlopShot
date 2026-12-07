/*
 * FlopShot timing and strobe board, revision N: controller pins.
 * Source: hardware/docs/specifications.md, section 3.7, and software/docs/hardware-interface.md, section 3.
 */
#pragma once
#include <stdbool.h>
#include "driver/gpio.h"
#include "esp_err.h"
#include "hal/adc_types.h"

/* Strobe. FLASH high commands a flash. ARM high lets the strobe flash. */
#define PIN_FLASH        GPIO_NUM_8
#define PIN_ARM          GPIO_NUM_9
/* Cameras. A change from low to high starts an image. */
#define PIN_FSIN_A       GPIO_NUM_17
#define PIN_FSIN_B       GPIO_NUM_11
/* Strobe signals from the cameras. Low while the shutter is open. The board has the pull-up resistors. */
#define PIN_STB_A        GPIO_NUM_15
#define PIN_STB_B        GPIO_NUM_16
/* Microphone trigger. Low when the sound is above the threshold. Always an input. */
#define PIN_MIC_TRIG_N   GPIO_NUM_18
/* Radar converter (I2S). DIN is always an input. */
#define PIN_I2S_DIN      GPIO_NUM_4
#define PIN_I2S_BCLK     GPIO_NUM_5
#define PIN_I2S_WS       GPIO_NUM_6
#define PIN_I2S_MCLK     GPIO_NUM_7
/* Bank voltage. ADC1 channel 9. The voltage at the pin is 0.130 times the bank voltage. */
#define PIN_VBANK_SNS    GPIO_NUM_10
#define VBANK_DIVIDER    0.130f
#define VBANK_ADC_CHANNEL ADC_CHANNEL_9
/* Debug header J12. */
#define PIN_DEBUG_12     GPIO_NUM_12
#define PIN_DEBUG_13     GPIO_NUM_13
#define PIN_DEBUG_14     GPIO_NUM_14

/*
 * Puts each board pin in its safe condition. Call this function first.
 * FLASH goes low before ARM goes low. Each output gets its level before it becomes an output.
 */
void board_pins_safe(void);

/* Prints the level of each board pin. */
void board_print_pins(void);

/*
 * Prepares the bank voltage measurement: ADC1 channel 9 (GPIO10), 12 dB attenuation, curve-fitting calibration.
 * The unit stays open for the life of the firmware. Call this function one time, after board_pins_safe().
 * If it fails, board_vbank_pin_mv_mean() gives an error, and the strobe module refuses to arm.
 */
esp_err_t board_adc_init(void);

/*
 * Measures the voltage at the bank voltage pin. Gives the mean of 'samples' calibrated readings in millivolts.
 * Preconditions: board_adc_init() succeeded; 1 <= samples <= 256. A mutex makes the function safe for
 * more than one task. One reading takes some tens of microseconds; the function does not wait between readings.
 */
esp_err_t board_vbank_pin_mv_mean(int samples, int *millivolts);
