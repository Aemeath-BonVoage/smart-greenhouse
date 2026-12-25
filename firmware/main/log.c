// 离线日志：每分钟的状态和事件先写入 Flash，再由通信任务逐条发送，收到服务器确认后标记完成。断网、掉电均不丢失，最多保存约 2.2 天。
//
// 分区按环形缓冲区使用：每条记录 512 字节，编号从 1 递增，存放于（编号 % 总条数）的位置。写入扇区的首条记录前先擦除该扇区，
// 即丢弃最早的 8 条。发送成功后将 sent 写为 0，Flash 的位由 1 改写为 0 无需擦除。每分钟写入一条，每个扇区约 2.2 天擦除一次，
// 按 10 万次擦写寿命计可使用数百年
#include <stddef.h>
#include <string.h>
#include "esp_log.h"
#include "esp_partition.h"
#include "esp_rom_crc.h"
#include "app.h"
#include "freertos/semphr.h"

#define SECTOR 4096
#define PER 8u                              // 每个扇区的记录数

_Static_assert(sizeof(record) * PER == SECTOR && sizeof(gh_minute) <= sizeof(((record *)0)->data), "单条记录须为 512 字节");

static const esp_partition_t *part;
static SemaphoreHandle_t lock;
static uint32_t total, head, tail;          // 总条数；下一条记录的编号；最早一条待发送记录的编号
static uint32_t newest, newest_t, told;     // 启动后最新一条分钟记录的编号和时间；最后一条按实时状态发送的记录编号
static uint32_t past_t;                     // 掉电前最后一条分钟记录的时间

static size_t place(uint32_t seq) { return seq % total * sizeof(record); }

static uint32_t crc_of(const record *r)
{
    return esp_rom_crc32_le(esp_rom_crc32_le(0, (const uint8_t *)r, offsetof(record, crc)), r->data, sizeof r->data);
}

uint32_t log_time(void) { return past_t; }

void log_init(void)
{
    const record *all;
    esp_partition_mmap_handle_t h;
    part = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, 0x40, "log");
    lock = xSemaphoreCreateMutex();
    configASSERT(part && lock);
    total = part->size / sizeof(record);
    ESP_ERROR_CHECK(esp_partition_mmap(part, 0, part->size, ESP_PARTITION_MMAP_DATA, (const void **)&all, &h));
    uint32_t last = 0;
    for (uint32_t i = 0; i < total; i++)    // 编号与存放位置相符的记录为有效记录
        if (all[i].seq != UINT32_MAX && all[i].seq % total == i && all[i].seq > last) last = all[i].seq;
    head = tail = last + 1;
    for (uint32_t i = 0; i < total; i++)
        if (all[i].seq % total == i && last - all[i].seq < total && all[i].sent && all[i].seq < tail) tail = all[i].seq;
    for (uint32_t s = last; s && last - s < 10 * PER && !past_t; s--) {
        const record *r = &all[s % total];
        if (r->seq == s && r->kind == LOG_MINUTE && r->crc == crc_of(r)) past_t = ((const gh_minute *)r->data)->s.t;
    }
    // 上次写入中途掉电时，该位置已无法重复写入，从下一个扇区开始
    const uint8_t *next = (const uint8_t *)&all[head % total];
    for (size_t i = 0; head % PER && i < sizeof(record); i++)
        if (next[i] != 0xFF) head += PER - head % PER;
    esp_partition_munmap(h);
    ESP_LOGI("log", "离线日志容量 %lu 条，待发送 %lu 条", (unsigned long)total, (unsigned long)(last + 1 - tail));
}

void log_put(uint32_t kind, const void *data, size_t n)
{
    static record r;
    if (n > sizeof r.data) return;
    xSemaphoreTake(lock, portMAX_DELAY);
    memset(&r, 0xFF, sizeof r);
    memcpy(r.data, data, n);
    r.seq = head;
    r.kind = kind;
    r.crc = crc_of(&r);
    esp_err_t e = ESP_OK;
    if (head % PER == 0) {
        e = esp_partition_erase_range(part, place(head), SECTOR);
        if (head >= total && tail < head - total + PER) tail = head - total + PER;
    }
    if (e == ESP_OK) e = esp_partition_write(part, place(head), &r, offsetof(record, sent));
    if (e != ESP_OK) ESP_LOGW("log", "写入失败：%s", esp_err_to_name(e));
    if (kind == LOG_MINUTE) newest = head, newest_t = ((const gh_minute *)data)->s.t;
    head++;
    xSemaphoreGive(lock);
    net_wake();
}

static bool get(uint32_t seq, record *r)
{
    return esp_partition_read(part, place(seq), r, sizeof *r) == ESP_OK && r->seq == seq && r->sent && r->crc == crc_of(r);
}

bool log_next(record *r, bool *live)
{
    bool found = false;
    xSemaphoreTake(lock, portMAX_DELAY);
    if (head - tail > PER && newest > told) found = get(newest, r);        // 积压较多时优先发送实时状态，历史记录随后续传
    while (!found && tail < head) {
        found = get(tail, r);
        if (!found) tail++;                                                // 已发送或已损坏
    }
    const uint32_t t = found && r->kind == LOG_MINUTE ? ((const gh_minute *)r->data)->s.t : 0;
    *live = t && newest && r->seq > told && newest_t - t <= PER;
    xSemaphoreGive(lock);
    return found;
}

void log_done(const record *r)
{
    const uint32_t zero = 0;
    xSemaphoreTake(lock, portMAX_DELAY);
    if (r->seq + total >= head + PER) esp_partition_write(part, place(r->seq) + offsetof(record, sent), &zero, sizeof zero);    // 该位置尚未被新记录覆盖
    if (r->seq == tail) tail++;
    if (r->kind == LOG_MINUTE && r->seq > told && newest_t - ((const gh_minute *)r->data)->s.t <= PER) told = r->seq;
    xSemaphoreGive(lock);
}
