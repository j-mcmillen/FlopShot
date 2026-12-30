idf_component_register(SRCS "main.c" "board.c" "strobe.c" "strobe_logic.c"
                            "blank.c" "settings.c" "settings_logic.c" "jsonw.c" "link.c" "link_fmt.c"
                            "radar.c" "radar_dsp.c" "radar_detector.c" "radar_det_v1.c" "radar_run.c" "mic.c" "camera.c" "shot.c" "shot_logic.c"
                            "evring.c" "cmdreq.c" "cmdline.c" "dump.c" "radar_ring.c"
                            "watch_logic.c" "blank_logic.c" "cal_logic.c" "club_logic.c"
                            "radar_speed.c" "radar_curve.c"
                       INCLUDE_DIRS "."
                       PRIV_REQUIRES esp_driver_gpio esp_driver_rmt esp_driver_mcpwm esp_driver_i2s esp_adc console
                                     esp_psram spi_flash esp_hw_support esp_timer efuse vfs
                                     esp_driver_usb_serial_jtag)
