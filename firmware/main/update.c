// 远程升级：从后端下载新固件并写入备用固件分区，校验通过后切换并重启，原固件保留。
// 新固件须在 5 分钟内连接服务器、读取到总线数据并稳定运行满 1 分钟，方确认有效，否则回滚；试运行期间异常复位时，由引导程序回滚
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

#define STEADY 60                           // 试运行须达到的稳定运行时间，s
#define GIVE_UP 300                         // 试运行和下载的时限，s

static gh_ask job;
static atomic_bool busy;
static bool trial;                          // 升级后首次启动，处于试运行阶段
static char to[sizeof job.to];              // 试运行中或刚回滚的版本号，保存于 NVS，空串表示无
static char failed[96];                     // 回滚说明，取得系统时间后上报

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
    if (strcmp(to, version())) snprintf(failed, sizeof failed, "%s 版运行异常，已回滚至 %s 版", to, version());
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
        ESP_LOGE("update", "新固件 5 分钟内未正常运行，执行回滚");
        esp_ota_mark_app_invalid_rollback_and_reboot();
    }
}

bool update_busy(void) { return atomic_load(&busy) || trial; }

static const char *download(void)           // 成功时返回 NULL，否则返回失败原因
{
    char url[192];
    esp_app_desc_t d;
    esp_https_ota_handle_t h = NULL;
    snprintf(url, sizeof url, "http://%s:%lu/firmware/%s", conf.host, (unsigned long)job.port, job.file);
    const esp_http_client_config_t http = {.url = url, .timeout_ms = 10000, .buffer_size = 4096, .keep_alive_enable = true};     // 每次接收并写入一个 Flash 扇区
    const esp_https_ota_config_t ota = {.http_config = &http};
    if (esp_https_ota_begin(&ota, &h) != ESP_OK) return "固件下载失败";
    if (esp_https_ota_get_img_desc(h, &d) != ESP_OK || strcmp(d.project_name, esp_app_get_description()->project_name) || strcmp(d.version, job.to)) {
        esp_https_ota_abort(h);
        return "固件版本不符";
    }
    const int64_t end = esp_timer_get_time() + GIVE_UP * 1000000LL;
    esp_err_t e;
    while ((e = esp_https_ota_perform(h)) == ESP_ERR_HTTPS_OTA_IN_PROGRESS && esp_timer_get_time() < end)
        vTaskDelay(pdMS_TO_TICKS(10));      // 每接收一块后停顿 10 ms，避免空闲任务长时间得不到运行而触发看门狗
    if (e != ESP_OK || !esp_https_ota_is_complete_data_received(h)) {
        esp_https_ota_abort(h);
        return "固件下载中断，仍使用原版本";
    }
    return esp_https_ota_finish(h) == ESP_OK ? NULL : "固件校验失败，仍使用原版本";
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
    xEventGroupSetBits(g_close, CLOSING);   // 通知校准与控制任务保存状态，最长等待 3 s
    xEventGroupWaitBits(g_close, CHECK_SAVED | CONTROL_SAVED, pdFALSE, pdTRUE, pdMS_TO_TICKS(3000));
    esp_restart();
}

void update_start(const gh_ask *a)
{
    job = *a;
    atomic_store(&busy, true);
    if (xTaskCreatePinnedToCore(update_task, "update", 8192, NULL, 1, NULL, 0) != pdPASS) {
        atomic_store(&busy, false);
        gh_tell_update(net_keep, NULL, bus_now(), a->to, "控制器内存不足，请重启后重试");
    }
}
