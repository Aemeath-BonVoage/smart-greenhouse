// 智慧大棚控制器：创建队列并启动四个任务
#include "esp_system.h"
#include "app.h"

QueueHandle_t q_check, q_control, q_fix, q_output, q_result, q_command;
EventGroupHandle_t g_close;
TaskHandle_t h_check;
const char *boot_why;

static const char *reset_why(void)
{
    switch (esp_reset_reason()) {
    case ESP_RST_POWERON:
    case ESP_RST_BROWNOUT: return "power";
    case ESP_RST_TASK_WDT:
    case ESP_RST_INT_WDT:
    case ESP_RST_WDT: return "watchdog";
    default: return "software";
    }
}

void app_main(void)
{
    q_check = xQueueCreate(1, sizeof(reading));
    q_control = xQueueCreate(1, sizeof(reading));
    q_fix = xQueueCreate(1, sizeof(gh_fix));
    q_output = xQueueCreate(1, sizeof(output));
    q_result = xQueueCreate(1, sizeof(gh_result));
    q_command = xQueueCreate(8, COMMAND_MAX);
    g_close = xEventGroupCreate();
    configASSERT(q_check && q_control && q_fix && q_output && q_result && q_command && g_close);
    store_init();
    log_init();
    net_init();
#if CONFIG_GH_CLOCK_SNTP
    clock_init(log_time());                 // 须在 net_init 之后，对时依赖联网事件
#endif
    boot_why = update_boot();
    if (!boot_why) boot_why = reset_why();

    // 数值越大优先级越高。总线、校准、控制任务运行于 1 号核，通信任务运行于 0 号核。总线任务最后创建，确保首份读数发出时其他任务已就绪
    xTaskCreatePinnedToCore(net_task, "net", 7168, NULL, 2, NULL, 0);
    xTaskCreatePinnedToCore(control_task, "control", 7168, NULL, 6, NULL, 1);
    xTaskCreatePinnedToCore(check_task, "check", 6144, NULL, 7, &h_check, 1);
    xTaskCreatePinnedToCore(bus_task, "bus", 4096, NULL, 8, NULL, 1);
}
