// 控制任务：执行指令，按校正后的读数计算 8 种设备的开度。算法见 gh_ctrl.c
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
        ESP_LOGI("control", "恢复设定值：%.1f ℃，%.0f %%RH", (double)c.T_set, (double)c.RH_set);
}

static bool obey(const reading *r)          // 执行队列中的全部指令，设定计划或手动状态有变更时返回 true
{
    char text[COMMAND_MAX];
    gh_ask ask = {.version = esp_app_get_description()->version, .deaf = r->s.t ? ~r->s.heard & ((1u << GH_Z) - 1) : 0};
    bool changed = false;
    while (xQueueReceive(q_command, text, 0)) {
        ask.busy = update_busy();
        changed |= gh_do_command(net_now, NULL, text, &c, &ask);
    }
    if (ask.zones) xTaskNotify(h_check, ask.zones, eSetBits);
    if (changed) save();
    if (ask.update) update_start(&ask);
    return changed;
}

static void put_out(const reading *r, const gh_fix *f)          // 下发当前开度，并将状态写入离线日志
{
    output out = {.t = r->s.t};
    gh_minute m;
    memcpy(out.u, c.u, sizeof out.u);
    xQueueOverwrite(q_output, &out);
    if (!r->ready) return;                  // 尚有分区从未读取到数据，不得以零值上报
    gh_minute_of(&m, &c, f, &r->s, r->lost);
    log_put(LOG_MINUTE, &m, sizeof m);
}

#ifdef HANG_AT
static void nothing(void *arg) { (void)arg; }

static void hang(void)                      // 另启动周期 1 ms 的定时器，使复位时刻必有中断挂起，见 board_qemu.c 的 quiet_lines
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
    reading r = {0};
    load();
    ESP_ERROR_CHECK(esp_task_wdt_add(NULL));
    for (;;) {
        esp_task_wdt_reset();
        const bool fresh = xQueueReceive(q_control, &r, pdMS_TO_TICKS(100)), changed = obey(&r);
        if (closing(CONTROL_SAVED)) {
            save();
            xEventGroupSetBits(g_close, CONTROL_SAVED);
        }
        if (!fresh) {
            if (changed && told) {          // 两次计算之间收到的指令立即生效并上报，不等待下一分钟
                gh_ctrl_manual(&c, r.s.heard);
                put_out(&r, &f);
            }
            continue;
        }
        if (!told) gh_tell_boot(net_keep, NULL, r.s.t, boot_why);
        told = true;

        // 等待校准任务完成本分钟的计算，最长 200 ms；超时则沿用上一次的偏差估计，控制不中断
        while (f.t != r.s.t && xQueueReceive(q_fix, &f, pdMS_TO_TICKS(200))) {}
        memcpy(c.u, r.u, sizeof c.u);       // 以设备的实际开度为准
        gh_ctrl_step(&c, &r.s, &f);
        put_out(&r, &f);

        if (r.s.t % 60 == 0) {
            save();
            if (r.ready) ESP_LOGI("control", "%02lu:00，湿度 %.1f %.1f %.1f %.1f %%RH", (unsigned long)(r.s.t % GH_DAY / 60),
                     (double)(r.s.zone[0].RH - f.b[0]), (double)(r.s.zone[1].RH - f.b[1]), (double)(r.s.zone[2].RH - f.b[2]), (double)(r.s.zone[3].RH - f.b[3]));
        }
#ifdef HANG_AT                              // 仅用于看门狗测试，正式固件不编译此段
        if (r.s.t % HANG_AT == HANG_AT - 1) hang();
#endif
    }
}
