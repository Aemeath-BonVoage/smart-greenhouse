// 校准任务：比较模型与读数、报警、根据小车测量结果更新偏差估计、派车。算法见 gh_check.c
#include "esp_log.h"
#include "esp_task_wdt.h"
#include "app.h"

static gh_check k;
static gh_check_saved saved;

static void save(void)
{
    gh_check_save(&k, &saved);
    store_save("check", &saved, sizeof saved);
}

void check_task(void *arg)
{
    (void)arg;
    uint32_t was = 0, doubt = 0;
    gh_check_init(&k);
    if (store_load("check", &saved, sizeof saved) && gh_check_load(&k, &saved)) {
        if (log_time() > k.alive) k.alive = log_time();
        ESP_LOGI("check", "恢复偏差估计：%.1f %.1f %.1f %.1f %%RH", (double)k.b[0], (double)k.b[1], (double)k.b[2], (double)k.b[3]);
    }
    ESP_ERROR_CHECK(esp_task_wdt_add(NULL));
    for (;;) {
        reading r;
        gh_result result;
        gh_events e;
        gh_fix f;
        uint32_t asked = 0;
        esp_task_wdt_reset();
        if (closing(CHECK_SAVED)) {
            save();
            xEventGroupSetBits(g_close, CHECK_SAVED);
        }
        if (!xQueueReceive(q_check, &r, pdMS_TO_TICKS(500))) continue;
        if (xTaskNotifyWait(0, UINT32_MAX, &asked, 0)) k.asked |= asked;
        const bool back = xQueueReceive(q_result, &result, 0);
        if (k.started && r.s.t > k.t + 3) was |= r.s.ok;        // 总线整体中断 3 分钟以上后恢复，逐区上报通信恢复
        gh_check_step(&k, &r.s, r.u, back ? &result : NULL, net_car(), &e);
        gh_check_fix(&k, &f);
        xQueueOverwrite(q_fix, &f);
        gh_tell_events(net_keep, NULL, r.s.t, &e, was, r.lost);
        was = r.lost;
        if (e.checked >= 0 || e.doubt || f.doubt != doubt || e.go >= 0 || r.s.t % 60 == 0) save();     // 待核实的分区变化时立即保存，掉电重启后继续核实
        doubt = f.doubt;
    }
}
