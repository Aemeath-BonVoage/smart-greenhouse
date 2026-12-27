// 网络对时，用于实际大棚，编译选项为 GH_CLOCK_SNTP。联网后经 SNTP 校准系统时间，此后每小时校准一次。
// ESP32 的时钟掉电后丢失。启动 30 s 后仍未对时，则从离线日志中最后一条记录的时间继续，使断网时也能恢复控制，联网后再校准
#include <sys/time.h>
#include <time.h>
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_netif_sntp.h"
#include "esp_timer.h"
#include "app.h"

#define OFFSET (CONFIG_GH_UTC_OFFSET * 60)
#define VALID 1700000000                    // 早于该时刻（2023 年 11 月）表明尚未取得时间
#define PATIENCE 30                         // 启动后等待对时的时长，s

static time_t known;                        // 掉电前的时间，UTC

static void synced(struct timeval *now) { ESP_LOGI("clock", "已对时，UTC %lld", (long long)now->tv_sec); }

// 每次取得地址后重新开始对时。如在联网之前发出请求，失败后约 30 s 才会重试
static void online(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg, (void)base, (void)data;
    if (id == IP_EVENT_STA_GOT_IP || id == IP_EVENT_ETH_GOT_IP) esp_netif_sntp_start();
}

void clock_init(uint32_t last)
{
    known = (time_t)last * 60 - OFFSET;
    esp_sntp_config_t c = ESP_NETIF_SNTP_DEFAULT_CONFIG(CONFIG_GH_NTP_SERVER);
    c.wait_for_sync = c.start = false;
    c.sync_cb = synced;
    ESP_ERROR_CHECK(esp_netif_sntp_init(&c));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, ESP_EVENT_ANY_ID, online, NULL));
}

uint32_t clock_minute(void)
{
    static uint32_t last;
    time_t now = time(NULL);                                        // 软件复位后系统时间仍有效
    if (now < VALID && known > VALID && esp_timer_get_time() > PATIENCE * 1000000LL) {
        ESP_LOGW("clock", "暂时无法对时，从掉电前的时间继续");
        settimeofday(&(struct timeval){.tv_sec = now = known}, NULL);
    }
    if (now < VALID) return 0;
    const uint32_t t = (now + OFFSET) / 60;
    if (t >= last || last - t > 10) last = t;                       // 对时使时间回退不足 10 min 时保持不变，避免同一分钟重复计算
    return last;
}
