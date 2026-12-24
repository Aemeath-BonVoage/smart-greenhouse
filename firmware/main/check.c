// 核对任务：比较模型和读数，报警，用小车的结果修正读偏，派车。算法在 gh_check.c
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
    uint32_t was = 0;
    gh_check_init(&k);
    if (store_load("check", &saved, sizeof saved) && gh_check_load(&k, &saved))
        ESP_LOGI("check", "接着用上次的读偏：%.1f %.1f %.1f %.1f %%RH", (double)k.b[0], (double)k.b[1], (double)k.b[2], (double)k.b[3]);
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
        gh_check_step(&k, &r.s, r.u, back ? &result : NULL, net_car(), &e);
        gh_check_fix(&k, &f);
        xQueueOverwrite(q_fix, &f);
        gh_tell_events(net_keep, NULL, r.s.t, &e, was, r.lost);
        was = r.lost;
        if (e.checked >= 0 || r.s.t % 60 == 0) save();
    }
}
