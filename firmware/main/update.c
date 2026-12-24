// 远程升级：从后端下载新程序，写进另一块程序区，检查过没问题才切换过去重启。旧的一直留着。
// 新程序要在 5 分钟内连上服务器、管过大棚、稳稳当当跑满 1 分钟，才算数；不然就退回旧的。中途死机，引导程序也会退回旧的
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include "esp_app_desc.h"
#include "esp_https_ota.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "app.h"

#define STEADY 60                           // 秒
#define GIVE_UP 300

static gh_ask job;
static atomic_bool busy;
static bool trial;                          // 升级后第一次开机，还在试用
static char to[sizeof job.to];              // 正在试用或者刚失败的是哪一版，存在 NVS 里，空的就是没有
static char failed[96];                     // 退回来了，等有了时间再报告

static const char *version(void) { return esp_app_get_description()->version; }

static void remember(const char *v)
{
    memset(to, 0, sizeof to);
    strlcpy(to, v, sizeof to);
    store_save("update", to, sizeof to);
}

const char *update_boot(void)
{
    esp_ota_img_states_t state;
    trial = esp_ota_get_state_partition(esp_ota_get_running_partition(), &state) == ESP_OK && state == ESP_OTA_IMG_PENDING_VERIFY;
    if (!store_load("update", to, sizeof to) || !to[0]) return NULL;
    if (trial) return "update";
    if (strcmp(to, version())) snprintf(failed, sizeof failed, "%s 版没有正常工作，已经退回 %s 版", to, version());
    remember("");
    return failed[0] ? "rollback" : NULL;
}

void update_watch(bool up)
{
    const int64_t s = esp_timer_get_time() / 1000000;
    const uint32_t t = bus_now();
    if (failed[0] && t) {
        gh_tell_update(net_keep, NULL, t, NULL, failed);
        failed[0] = 0;
    }
    if (!trial) return;
    if (up && t && s >= STEADY) {
        ESP_ERROR_CHECK(esp_ota_mark_app_valid_cancel_rollback());
        trial = false;
        remember("");
        gh_tell_update(net_keep, NULL, t, version(), NULL);
    } else if (s > GIVE_UP) {
        ESP_LOGE("update", "新程序 5 分钟还没有正常工作，退回旧的");
        esp_ota_mark_app_invalid_rollback_and_reboot();
    }
}

bool update_busy(void) { return atomic_load(&busy) || trial; }

static const char *download(void)           // 成功返回 NULL，否则返回为什么没成
{
    char url[192];
    esp_app_desc_t d;
    esp_https_ota_handle_t h = NULL;
    snprintf(url, sizeof url, "http://%s:%lu/firmware/%s", conf.host, (unsigned long)job.port, job.file);
    const esp_http_client_config_t http = {.url = url, .timeout_ms = 10000, .keep_alive_enable = true};
    const esp_https_ota_config_t ota = {.http_config = &http};
    if (esp_https_ota_begin(&ota, &h) != ESP_OK) return "从后端下载不到新程序";
    if (esp_https_ota_get_img_desc(h, &d) != ESP_OK || strcmp(d.project_name, esp_app_get_description()->project_name) || strcmp(d.version, job.to)) {
        esp_https_ota_abort(h);
        return "下载到的不是要的那一版";
    }
    const int64_t end = esp_timer_get_time() + GIVE_UP * 1000000LL;
    esp_err_t e;
    while ((e = esp_https_ota_perform(h)) == ESP_ERR_HTTPS_OTA_IN_PROGRESS && esp_timer_get_time() < end)
        vTaskDelay(1);                      // 每下一小块就歇一下，不然这个核一直忙，看门狗会以为卡死了
    if (e != ESP_OK || !esp_https_ota_is_complete_data_received(h)) {
        esp_https_ota_abort(h);
        return "下载到一半断了，还是原来的版本";
    }
    return esp_https_ota_finish(h) == ESP_OK ? NULL : "新程序是坏的，还是原来的版本";
}

static void update_task(void *arg)
{
    (void)arg;
    ESP_LOGI("update", "从 %s 升级到 %s", version(), job.to);
    const char *why = download();
    if (why) {
        atomic_store(&busy, false);
        gh_tell_update(net_keep, NULL, bus_now(), job.to, why);
        vTaskDelete(NULL);
    }
    remember(job.to);
    xEventGroupSetBits(g_close, CLOSING);   // 让核对和控制把手上的存好，最多等 3 秒
    xEventGroupWaitBits(g_close, CHECK_SAVED | CONTROL_SAVED, pdFALSE, pdTRUE, pdMS_TO_TICKS(3000));
    esp_restart();
}

void update_start(const gh_ask *a)
{
    job = *a;
    atomic_store(&busy, true);
    if (xTaskCreatePinnedToCore(update_task, "update", 8192, NULL, 1, NULL, 0) != pdPASS) {
        atomic_store(&busy, false);
        gh_tell_update(net_keep, NULL, bus_now(), a->to, "控制器内存不够，请重启后再试");
    }
}
