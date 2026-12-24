// 控制任务：执行指令，按修正后的读数算 8 种设备的开度。算法在 gh_ctrl.c
#include <string.h>
#include "esp_app_desc.h"
#include "esp_log.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
#include "app.h"

static gh_ctrl c;

static void save(void)
{
    static gh_ctrl_saved saved;
    gh_ctrl_save(&c, &saved);
    store_save("control", &saved, sizeof saved);
}

static void load(void)
{
    static gh_ctrl_saved saved;
    gh_ctrl_init(&c);
    if (store_load("control", &saved, sizeof saved) && gh_ctrl_load(&c, &saved))
        ESP_LOGI("control", "接着用上次的设定，现在是 %.1f ℃，%.0f %%RH", (double)c.T_set, (double)c.RH_set);
}

static void obey(void)                      // 把排着的指令都执行掉
{
    char text[COMMAND_MAX];
    gh_ask ask = {.version = esp_app_get_description()->version};
    bool any = false;
    while (xQueueReceive(q_command, text, 0)) {
        ask.busy = update_busy();
        gh_do_command(net_now, NULL, text, &c, &ask);
        any = true;
    }
    if (ask.zones) xTaskNotify(h_check, ask.zones, eSetBits);
    if (any) save();
    if (ask.update) update_start(&ask);
}

#ifdef HANG_AT
static void nothing(void *arg) { (void)arg; }

static void hang(void)                      // 再开一个每毫秒响一次的定时器，重启那一刻一定有中断挂着，见 board.c 的 quiet_lines
{
    esp_timer_handle_t h;
    const esp_timer_create_args_t a = {.callback = nothing};
    ESP_ERROR_CHECK(esp_timer_create(&a, &h));
    ESP_ERROR_CHECK(esp_timer_start_periodic(h, 1000));
    for (;;) {}
}
#endif

void control_task(void *arg)
{
    (void)arg;
    bool told = false;
    gh_fix f = {0};
    load();
    ESP_ERROR_CHECK(esp_task_wdt_add(NULL));
    for (;;) {
        reading r;
        esp_task_wdt_reset();
        const bool fresh = xQueueReceive(q_control, &r, pdMS_TO_TICKS(100));
        obey();                             // 仿真暂停的时候也能答复
        if (closing(CONTROL_SAVED)) {
            save();
            xEventGroupSetBits(g_close, CONTROL_SAVED);
        }
        if (!fresh) continue;
        if (!told) gh_tell_boot(net_keep, NULL, r.s.t, boot_why);
        told = true;

        // 等核对算完这一分钟。最多等 200 ms，等不到就用上一次的读偏，控制不停
        while (f.t != r.s.t && xQueueReceive(q_fix, &f, pdMS_TO_TICKS(200))) {}
        memcpy(c.u, r.u, sizeof c.u);       // 以设备真正的开度为准
        gh_ctrl_step(&c, &r.s, &f);
        output out = {.t = r.s.t};
        memcpy(out.u, c.u, sizeof out.u);
        xQueueOverwrite(q_output, &out);
        gh_minute m;
        gh_minute_of(&m, &c, &f, &r.s, r.lost);
        log_put(LOG_MINUTE, &m, sizeof m);

        if (r.s.t % 60 == 0) {
            save();
            ESP_LOGI("control", "%02lu:00，湿度 %.1f %.1f %.1f %.1f %%RH", (unsigned long)(r.s.t % GH_DAY / 60),
                     (double)(r.s.zone[0].RH - f.b[0]), (double)(r.s.zone[1].RH - f.b[1]), (double)(r.s.zone[2].RH - f.b[2]), (double)(r.s.zone[3].RH - f.b[3]));
        }
#ifdef HANG_AT                              // 测试看门狗用，平时不编进去：每隔这么多分钟卡死一次
        if (r.s.t % HANG_AT == HANG_AT - 1) hang();
#endif
    }
}
