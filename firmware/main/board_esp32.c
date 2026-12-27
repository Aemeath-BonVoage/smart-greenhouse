// ESP32 开发板的联网部分：连接 Wi-Fi，断开后自动重连。网络状态不影响总线、校准和控制任务
#include <string.h>
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "app.h"
#include "board.h"

#define LONGEST 30                          // 重连间隔的上限，s。首次为 1 s，此后逐次加倍

static esp_timer_handle_t again;
static int tries;                           // 连续失败次数，仅由系统事件任务读写

static void retry(int s) { esp_timer_start_once(again, s * 1000000ULL); }

static void join(void *arg)
{
    (void)arg;
    if (esp_wifi_connect() != ESP_OK) retry(LONGEST);
}

static const char *hint(int reason)
{
    switch (reason) {
    case WIFI_REASON_NO_AP_FOUND:
    case WIFI_REASON_NO_AP_FOUND_IN_RSSI_THRESHOLD: return "未找到该网络，请核对名称，并确认路由器已开启 2.4 GHz 频段";
    case WIFI_REASON_NO_AP_FOUND_W_COMPATIBLE_SECURITY:
    case WIFI_REASON_NO_AP_FOUND_IN_AUTHMODE_THRESHOLD:
        return conf.key[0] ? "加密方式不匹配，请使用 WPA2 或 WPA3 个人版；网络未加密时，密码应留空" : "该网络需要密码";
    case WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT:
    case WIFI_REASON_HANDSHAKE_TIMEOUT:
    case WIFI_REASON_AUTH_FAIL: return "认证失败，请核对密码";
    case WIFI_REASON_BEACON_TIMEOUT: return "信号丢失";
    default: return "连接断开";
    }
}

static void on_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    if (base == IP_EVENT) {
        const ip_event_got_ip_t *e = data;
        wifi_ap_record_t ap = {0};
        esp_wifi_sta_get_ap_info(&ap);
        tries = 0;
        ESP_LOGI("wifi", "已连接 %s，信号强度 %d dBm，地址 " IPSTR, conf.ssid, ap.rssi, IP2STR(&e->ip_info.ip));
    } else if (id == WIFI_EVENT_STA_START) {
        join(NULL);
    } else if (id == WIFI_EVENT_STA_DISCONNECTED) {
        const int reason = ((const wifi_event_sta_disconnected_t *)data)->reason, s = tries < 5 ? 1 << tries++ : LONGEST;
        ESP_LOGW("wifi", "%s（原因码 %d），%d s 后重连", hint(reason), reason, s);
        retry(s);
    }
}

#ifdef DROP_AT                              // 仅用于断线重连测试，正式固件不编译此段
static void drop(void *arg)                 // 启动 DROP_AT 秒后断开 Wi-Fi，并将网络名称改为不存在的名称，相当于路由器断电；再经过 DROP_AT 秒后恢复
{
    wifi_config_t right, wrong;
    (void)arg;
    vTaskDelay(pdMS_TO_TICKS(DROP_AT * 1000));
    esp_wifi_get_config(WIFI_IF_STA, &right);
    wrong = right;
    strlcpy((char *)wrong.sta.ssid, "greenhouse-drop-test", sizeof wrong.sta.ssid);
    while (esp_wifi_set_config(WIFI_IF_STA, &wrong) != ESP_OK) vTaskDelay(pdMS_TO_TICKS(50));
    esp_wifi_disconnect();
    ESP_LOGW("wifi", "测试：网络中断");
    vTaskDelay(pdMS_TO_TICKS(DROP_AT * 1000));
    while (esp_wifi_set_config(WIFI_IF_STA, &right) != ESP_OK) vTaskDelay(pdMS_TO_TICKS(50));       // 正在连接时不能修改，重试直至成功
    ESP_LOGW("wifi", "测试：网络恢复");
    vTaskDelete(NULL);
}
#endif

void board_net_start(void)
{
    if (!conf.ssid[0]) {
        ESP_LOGE("wifi", "未配置 Wi-Fi，控制器离线运行。配置方法见 firmware/README.md");
        return;
    }
    const wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    const esp_timer_create_args_t timer = {.callback = join, .name = "wifi"};
    wifi_config_t to = {.sta = {
        .scan_method = WIFI_ALL_CHANNEL_SCAN, .sort_method = WIFI_CONNECT_AP_BY_SIGNAL,        // 同名网络有多个时，连接信号最强的一个
        .threshold.authmode = conf.key[0] ? WIFI_AUTH_WPA_PSK : WIFI_AUTH_OPEN, .pmf_cfg.capable = true, .sae_pwe_h2e = WPA3_SAE_PWE_BOTH}};
    memcpy(to.sta.ssid, conf.ssid, strlen(conf.ssid));             // 名称满 32 字节、密码满 64 字节时不含结束符
    memcpy(to.sta.password, conf.key, strlen(conf.key));
    esp_netif_t *sta = esp_netif_create_default_wifi_sta();
    char name[32];
    snprintf(name, sizeof name, "greenhouse-%s", conf.id);
    ESP_ERROR_CHECK(esp_netif_set_hostname(sta, name));
    ESP_ERROR_CHECK(esp_timer_create(&timer, &again));
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_event, NULL));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));       // 名称和密码保存于 config 分区，不另存副本
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &to));
    ESP_ERROR_CHECK(esp_wifi_set_country_code("CN", true));        // 2.4 GHz 的 1～13 信道
    ESP_ERROR_CHECK(esp_wifi_start());
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));                // 控制器由市电供电，关闭省电模式以减小延迟
#ifdef DROP_AT
    xTaskCreate(drop, "drop", 4096, NULL, 1, NULL);
#endif
}
