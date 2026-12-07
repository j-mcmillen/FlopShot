idf_component_register(SRCS "main.c" "board.c" "strobe.c" "strobe_logic.c"
                       INCLUDE_DIRS "."
                       PRIV_REQUIRES esp_driver_gpio esp_driver_rmt esp_driver_mcpwm esp_adc console esp_psram
                                     spi_flash esp_hw_support esp_timer efuse)
