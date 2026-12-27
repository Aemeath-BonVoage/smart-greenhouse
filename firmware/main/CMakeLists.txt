set(srcs "main.c" "bus.c" "check.c" "control.c" "log.c" "net.c" "store.c" "update.c")
if(CONFIG_GH_BOARD_ESP32)
    list(APPEND srcs "board_esp32.c")
else()
    list(APPEND srcs "board_qemu.c")
endif()
if(CONFIG_GH_CLOCK_SNTP)
    list(APPEND srcs "clock.c")
endif()
idf_component_register(SRCS ${srcs} INCLUDE_DIRS "."
                       PRIV_REQUIRES gh_core app_update esp_app_format esp_driver_gpio esp_driver_uart esp_eth esp_event esp_http_client esp_https_ota
                                     esp_netif esp_partition esp_rom esp_timer esp_wifi mqtt nvs_flash)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra)
if(HANG_AT)                                     # 仅用于看门狗测试：控制任务每隔 HANG_AT 个仿真分钟进入一次死循环
    target_compile_definitions(${COMPONENT_LIB} PRIVATE HANG_AT=${HANG_AT})
endif()
if(DROP_AT)                                     # 仅用于断线重连测试：启动 DROP_AT 秒后 Wi-Fi 中断 DROP_AT 秒
    target_compile_definitions(${COMPONENT_LIB} PRIVATE DROP_AT=${DROP_AT})
endif()
