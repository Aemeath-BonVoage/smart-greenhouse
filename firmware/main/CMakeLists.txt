idf_component_register(SRCS "main.c" "board.c" "bus.c" "check.c" "control.c" "log.c" "net.c" "store.c" "update.c" INCLUDE_DIRS "."
                       PRIV_REQUIRES gh_core app_update esp_app_format esp_driver_uart esp_eth esp_event esp_http_client esp_https_ota esp_netif
                                     esp_partition esp_rom esp_timer mqtt nvs_flash)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra)
if(HANG_AT)                                     # 仅用于看门狗测试：控制任务每隔 HANG_AT 个仿真分钟进入一次死循环
    target_compile_definitions(${COMPONENT_LIB} PRIVATE HANG_AT=${HANG_AT})
endif()
