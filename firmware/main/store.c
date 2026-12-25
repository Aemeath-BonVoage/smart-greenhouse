// 掉电保存：数据写入 Flash 的 NVS 分区，写入中途掉电时仍可读出上一份完整数据。出厂配置位于独立分区，清除运行数据时不受影响
#include "esp_log.h"
#include "nvs_flash.h"
#include "app.h"
#include "board.h"

config conf = {.id = "1", .host = MQTT_HOST, .port = 1883};
static nvs_handle_t h;

static void start(const char *part)
{
    esp_err_t e = nvs_flash_init_partition(part);
    if (e == ESP_ERR_NVS_NO_FREE_PAGES || e == ESP_ERR_NVS_NEW_VERSION_FOUND) {        // 分区已满或格式版本不符，擦除后重新初始化
        ESP_ERROR_CHECK(nvs_flash_erase_partition(part));
        e = nvs_flash_init_partition(part);
    }
    ESP_ERROR_CHECK(e);
}

static void text(nvs_handle_t from, const char *key, char *out, size_t size)
{
    nvs_get_str(from, key, out, &size);     // 键不存在时保留默认值
}

void store_init(void)
{
    nvs_handle_t f;
    start("nvs");
    ESP_ERROR_CHECK(nvs_open("greenhouse", NVS_READWRITE, &h));
    start("config");
    if (nvs_open_from_partition("config", "config", NVS_READONLY, &f) == ESP_OK) {
        text(f, "id", conf.id, sizeof conf.id);
        text(f, "host", conf.host, sizeof conf.host);
        text(f, "user", conf.user, sizeof conf.user);
        text(f, "password", conf.password, sizeof conf.password);
        nvs_get_u16(f, "port", &conf.port);
        text(f, "ssid", conf.ssid, sizeof conf.ssid);
        text(f, "key", conf.key, sizeof conf.key);
        nvs_close(f);
    }
    ESP_LOGI("store", "棚号 %s，服务器 %s:%u", conf.id, conf.host, conf.port);
}

bool store_load(const char *key, void *data, size_t n)
{
    size_t len = n;
    return nvs_get_blob(h, key, data, &len) == ESP_OK && len == n;
}

void store_save(const char *key, const void *data, size_t n)
{
    if (nvs_set_blob(h, key, data, n) != ESP_OK || nvs_commit(h) != ESP_OK) ESP_LOGW("store", "%s 保存失败", key);
}
