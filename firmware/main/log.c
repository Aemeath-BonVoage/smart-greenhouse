// 黑匣子：每分钟的情况和发生的事，先写进 Flash，联网任务再一条一条地发，服务器确认收到了才算完。断网、断电都不丢，最多攒两天多。
//
// 分区当成一个环来用：每条 512 字节，编号从 1 往上加，放在（编号 % 总条数）的位置。写到一个扇区的头上时先擦掉这个扇区，也就是丢掉
// 最老的 8 条。发成功就把 sent 写成 0，Flash 里的位从 1 改成 0 不用擦。每分钟写一条，一个扇区两天多才擦一次，十万次够用几百年
#include <stddef.h>
#include <string.h>
#include "esp_log.h"
#include "esp_partition.h"
#include "esp_rom_crc.h"
#include "app.h"
#include "freertos/semphr.h"

#define SECTOR 4096
#define PER 8u                              // 一个扇区放几条

_Static_assert(sizeof(record) * PER == SECTOR && sizeof(gh_minute) <= sizeof(((record *)0)->data), "一条要正好 512 字节");

static const esp_partition_t *part;
static SemaphoreHandle_t lock;
static uint32_t total, head, tail;          // 总条数；下一条的编号；最老的还没发成的
static uint32_t newest, newest_t, told;     // 开机后最新一分钟的编号和时间；当作“现在”发出去的最后一条

static size_t place(uint32_t seq) { return seq % total * sizeof(record); }

static uint32_t crc_of(const record *r)
{
    return esp_rom_crc32_le(esp_rom_crc32_le(0, (const uint8_t *)r, offsetof(record, crc)), r->data, sizeof r->data);
}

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
    for (uint32_t i = 0; i < total; i++)    // 位置对得上编号的才是我们写的
        if (all[i].seq != UINT32_MAX && all[i].seq % total == i && all[i].seq > last) last = all[i].seq;
    head = tail = last + 1;
    for (uint32_t i = 0; i < total; i++)
        if (all[i].seq % total == i && last - all[i].seq < total && all[i].sent && all[i].seq < tail) tail = all[i].seq;
    // 上次写到一半断电，那个位置就不能再写了，从下一个扇区开始
    const uint8_t *next = (const uint8_t *)&all[head % total];
    for (size_t i = 0; head % PER && i < sizeof(record); i++)
        if (next[i] != 0xFF) head += PER - head % PER;
    esp_partition_munmap(h);
    ESP_LOGI("log", "能存 %lu 条，还有 %lu 条没发", (unsigned long)total, (unsigned long)(last + 1 - tail));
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
    if (e != ESP_OK) ESP_LOGW("log", "没写进去：%s", esp_err_to_name(e));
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
    if (head - tail > PER && newest > told) found = get(newest, r);        // 攒了很多：先发现在的，网页马上能看到，旧的慢慢补
    while (!found && tail < head) {
        found = get(tail, r);
        if (!found) tail++;                                                // 发过了，或者写坏了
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
    if (r->seq + total >= head + PER) esp_partition_write(part, place(r->seq) + offsetof(record, sent), &zero, sizeof zero);    // 位置还没被新的占掉
    if (r->seq == tail) tail++;
    if (r->kind == LOG_MINUTE && r->seq > told && newest_t - ((const gh_minute *)r->data)->s.t <= PER) told = r->seq;
    xSemaphoreGive(lock);
}
