// 通信任务，优先级最低：发布 MQTT 消息，并将收到的指令和小车测量结果转发给其他任务。断开后自动重连。
// 状态和事件在离线日志（log.c）中排队，逐条发送，收到服务器确认后再发送下一条
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include "esp_app_desc.h"
#include "esp_chip_info.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_task_wdt.h"
#include "mqtt_client.h"
#include "app.h"
#include "freertos/message_buffer.h"
#include "freertos/semphr.h"
#include "board.h"

#define AGAIN pdMS_TO_TICKS(5000)           // 等待确认的时限，超时后重发

static MessageBufferHandle_t box;           // 即时消息，每条格式为“主题 \0 内容”
static SemaphoreHandle_t lock;              // 校准与控制任务均会写入 box，须互斥
static QueueHandle_t acks;                  // 服务器已确认的消息编号
static TaskHandle_t h_net;
static esp_mqtt_client_handle_t client;
static atomic_bool up, car;
static char root[32];                       // greenhouse/棚号/

bool net_car(void) { return atomic_load(&up) && atomic_load(&car); }

void net_wake(void)
{
    if (h_net) xTaskNotifyGive(h_net);
}

void net_now(void *to, const char *topic, const char *json)
{
    static char text[512];
    (void)to;
    if (!atomic_load(&up)) return;
    xSemaphoreTake(lock, portMAX_DELAY);
    const int n = snprintf(text, sizeof text, "%s%c%s", topic, 0, json);
    if (n >= (int)sizeof text || !xMessageBufferSend(box, text, n, 0)) ESP_LOGW("net", "发送缓冲区已满，丢弃 %s", topic);
    xSemaphoreGive(lock);
    net_wake();
}

void net_keep(void *to, const char *topic, const char *json)
{
    if (strcmp(topic, "event")) net_now(to, topic, json);
    else log_put(LOG_EVENT, json, strlen(json) + 1);
}

static int publish(const char *topic, const char *json, bool keep)
{
    char full[64];
    snprintf(full, sizeof full, "%s%s", root, topic);
    return esp_mqtt_client_publish(client, full, json, 0, 1, keep);
}

static void hello(void)                     // 连接建立后上报固件版本、启动原因和在线状态
{
    char text[160];
    esp_chip_info_t chip;
    esp_netif_ip_info_t ip = {0};
    esp_chip_info(&chip);
    esp_netif_get_ip_info(esp_netif_get_default_netif(), &ip);
    snprintf(text, sizeof text, "{\"version\":\"%s\",\"chip\":\"ESP32 v%d.%d\",\"ip\":\"" IPSTR "\",\"boot\":\"%s\"}", esp_app_get_description()->version,
             chip.revision / 100, chip.revision % 100, IP2STR(&ip.ip), boot_why);
    publish("info", text, true);
    publish("online/esp32", "1", true);
}

static bool is(const esp_mqtt_event_t *e, const char *topic)
{
    const size_t n = strlen(root), m = strlen(topic);
    return (size_t)e->topic_len == n + m && !memcmp(e->topic, root, n) && !memcmp(e->topic + n, topic, m);
}

static void on_data(const esp_mqtt_event_t *e)
{
    char text[COMMAND_MAX];
    if (e->data_len != e->total_data_len || e->data_len >= (int)sizeof text) return;        // 超出正常消息的长度，丢弃
    memcpy(text, e->data, e->data_len);
    text[e->data_len] = 0;
    if (is(e, "command")) {
        xQueueSend(q_command, text, 0);     // 队列已满时丢弃，后端按响应超时处理
    } else if (is(e, "car/result")) {
        gh_result r;
        if (gh_read_result(text, &r)) xQueueOverwrite(q_result, &r);
    } else if (is(e, "online/car")) {
        atomic_store(&car, text[0] == '1');
    }
}

static void on_mqtt(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    const esp_mqtt_event_t *e = data;
    (void)arg, (void)base;
    if (id == MQTT_EVENT_CONNECTED) {
        static const char *const TOPICS[] = {"command", "car/result", "online/car"};
        ESP_LOGI("net", "已连接 MQTT 服务器");
        for (int i = 0; i < 3; i++) {
            char full[64];
            snprintf(full, sizeof full, "%s%s", root, TOPICS[i]);
            esp_mqtt_client_subscribe(client, full, 1);
        }
        hello();
        atomic_store(&up, true);
    } else if (id == MQTT_EVENT_DISCONNECTED) {
        atomic_store(&up, false);
        atomic_store(&car, false);
    } else if (id == MQTT_EVENT_PUBLISHED) {
        xQueueSend(acks, &e->msg_id, 0);
    } else if (id == MQTT_EVENT_DATA) {
        on_data(e);
    }
    net_wake();
}

void net_init(void)
{
    box = xMessageBufferCreate(2048);
    lock = xSemaphoreCreateMutex();
    acks = xQueueCreate(32, sizeof(int));
    configASSERT(box && lock && acks);
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
}

static int sent;                            // 最近一次发布的消息编号
static void send_state(void *to, const char *topic, const char *json)
{
    (void)to;
    sent = publish(topic, json, false);
}

static int send_record(const record *r, bool live)
{
    if (r->kind == LOG_EVENT) return publish("event", (const char *)r->data, false);
    gh_tell_state(send_state, NULL, live ? "state" : "past", (const gh_minute *)r->data);
    return sent;
}

void net_task(void *arg)
{
    static char will[64], name[32], text[512];
    static record r;
    int waiting = 0;                        // 已发送、待确认的消息编号，0 表示无
    TickType_t since = 0;
    (void)arg;
    h_net = xTaskGetCurrentTaskHandle();
    snprintf(root, sizeof root, "greenhouse/%s/", conf.id);
    snprintf(will, sizeof will, "%sonline/esp32", root);
    snprintf(name, sizeof name, "esp32-%s", conf.id);
    board_net_start();
    const esp_mqtt_client_config_t config = {
        .broker.address = {.hostname = conf.host, .port = conf.port, .transport = MQTT_TRANSPORT_OVER_TCP},
        .credentials = {.client_id = name, .username = conf.user[0] ? conf.user : NULL, .authentication.password = conf.password[0] ? conf.password : NULL},
        .session = {.keepalive = 10, .last_will = {.topic = will, .msg = "0", .msg_len = 1, .qos = 1, .retain = 1}},
        .network = {.reconnect_timeout_ms = 2000, .timeout_ms = 3000},
        .buffer.size = 2048,
    };
    client = esp_mqtt_client_init(&config);
    ESP_ERROR_CHECK(esp_mqtt_client_register_event(client, ESP_EVENT_ANY_ID, on_mqtt, NULL));
    ESP_ERROR_CHECK(esp_mqtt_client_start(client));
    ESP_ERROR_CHECK(esp_task_wdt_add(NULL));
    for (;;) {
        int id;
        size_t n;
        bool live;
        esp_task_wdt_reset();
        update_watch(atomic_load(&up));
        if (!atomic_load(&up)) {
            waiting = 0;
            ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(200));
            continue;
        }
        while ((n = xMessageBufferReceive(box, text, sizeof text - 1, 0))) {
            text[n] = 0;
            publish(text, text + strlen(text) + 1, false);
        }
        while (xQueueReceive(acks, &id, 0))
            if (waiting && id == waiting) log_done(&r), waiting = 0;
        if (waiting && xTaskGetTickCount() - since > AGAIN) waiting = 0;
        if (!waiting && log_next(&r, &live)) {
            waiting = send_record(&r, live);
            since = xTaskGetTickCount();
        }
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(waiting ? 200 : 1000));
    }
}
